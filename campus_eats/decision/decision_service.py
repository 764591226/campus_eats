"""抽签与群体投票的正式服务。"""
from __future__ import annotations

import random
import secrets
from collections import Counter
from dataclasses import replace
from threading import Lock

from campus_eats.catalog.interfaces import CatalogService
from campus_eats.decision.interfaces import (ClientDecision, DecisionService,
                                             ResolvedVoteResult,
                                             VoteResolution,
                                             VoteResolutionRepository,
                                             VoteService)
from campus_eats.model import (CampusError, Clock, Decision, DecisionFilters,
                               DecisionMode, DecisionResult, DishOption,
                               ErrorCode, HistoryEntry, Repository, VoteBallot,
                               VoteOption, VoteResult, VoteRoom, VoteStatus,
                               VoteTally, seed)

_MINUTE_MS = 60_000
_DAY_MS = 24 * 60 * _MINUTE_MS
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _validate_limit(limit: int) -> None:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise CampusError(ErrorCode.INVALID_ARGUMENT, "limit 需要是 1–100 的整数")


class DecisionServiceImpl(DecisionService):

    def __init__(self, repo: Repository, catalog: CatalogService, clock: Clock,
                 rng: random.Random | None = None):
        self.repo = repo
        self.catalog = catalog
        self.clock = clock
        self.rng = rng if rng is not None else random.SystemRandom()
        self._draw_lock = Lock()

    @staticmethod
    def _validate_client_id(client_id: str | None) -> None:
        if client_id is not None and (
                not isinstance(client_id, str) or not 8 <= len(client_id) <= 64):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "client_id 需要是 8–64 个字符")

    def _decisions(self, client_id: str | None = None, *,
                   since_ms: int | None = None) -> list[Decision]:
        if client_id is None:
            return self.repo.list_decisions(since_ms=since_ms)
        return self.repo.list_decisions(since_ms=since_ms, client_id=client_id)

    def candidates(self, filters: DecisionFilters, *,
                   client_id: str | None = None) -> list[DishOption]:
        """按匿名客户端记录标记最近抽到过的菜。省略标识时使用全站记录。"""
        return self._candidates(filters, client_id, self.clock.now_ms())

    def _candidates(self, filters: DecisionFilters, client_id: str | None,
                    now: int) -> list[DishOption]:
        if not isinstance(filters, DecisionFilters):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "filters 类型不正确")
        if type(filters.recent_days) is not int or not 0 <= filters.recent_days <= 60:
            raise CampusError(ErrorCode.INVALID_FILTER, "recent_days 需要在 0–60 之间")
        budget = filters.max_price_fen
        if budget is not None and (type(budget) is not int or budget < 0):
            raise CampusError(ErrorCode.INVALID_FILTER, "预算需要是非负整数")
        self._validate_client_id(client_id)

        venues = self.catalog.list_venues(
            campus_id=filters.campus_id, kinds=filters.kinds or None,
            meal_period=filters.meal_period)
        allowed_venues = set(filters.venue_ids)
        excluded_dishes = set(filters.exclude_dish_ids)
        required_tags = set(filters.include_tags)
        excluded_tags = set(filters.exclude_tags)
        recent_ids = set()
        if filters.recent_days:
            since = now - filters.recent_days * _DAY_MS
            recent_ids = {row.dish_id for row in self._decisions(client_id, since_ms=since)}

        options = []
        for venue in venues:
            if not venue.available or (allowed_venues and venue.id not in allowed_venues):
                continue
            campus = self.repo.get_campus(venue.campus_id)
            if campus is None:
                continue
            for dish in self.catalog.list_dishes(venue_id=venue.id):
                if not dish.available or dish.id in excluded_dishes:
                    continue
                if budget is not None and dish.price_fen > budget:
                    continue
                if filters.categories and dish.category not in filters.categories:
                    continue
                tags = set(dish.tags)
                if not required_tags <= tags or tags & excluded_tags:
                    continue
                rating = self.catalog.dish_detail(dish.id).rating
                options.append(DishOption(dish, venue, campus, rating,
                                          recent=dish.id in recent_ids))

        if not options:
            if not self.repo.list_dishes():
                raise CampusError(ErrorCode.NO_CANDIDATE, "暂无菜品数据，请先导入调研 CSV")
            raise CampusError(ErrorCode.NO_CANDIDATE, "没有符合条件的菜，放宽一个筛选条件试试")
        options.sort(key=lambda option: option.dish.id)
        if filters.exclude_recent:
            return [option for option in options if not option.recent] or options
        return options

    def decide(self, filters: DecisionFilters, mode: DecisionMode = DecisionMode.WHEEL,
               *, client_id: str | None = None,
               weight_mode: str = "WEIGHTED") -> DecisionResult:
        """从候选中抽出结果和备选，按需使用评分与全站热度。"""
        if not isinstance(mode, DecisionMode):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "mode 取值不正确")
        if weight_mode not in ("WEIGHTED", "UNIFORM"):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "weight_mode 只能是 WEIGHTED 或 UNIFORM")

        with self._draw_lock:
            now = self.clock.now_ms()
            options = self._candidates(filters, client_id, now)
            reason = []
            if filters.exclude_recent and filters.recent_days:
                scope = "全站抽签记录" if client_id is None else "本客户端抽签记录"
                if all(option.recent for option in options):
                    reason.append(f"最近都抽到过，这次从全部候选里抽（{scope}）")
                else:
                    reason.append(f"最近抽到过的菜按{scope}去重")

            weights = None
            if weight_mode == "WEIGHTED":
                popularity = Counter(row.dish_id for row in self._decisions(
                    since_ms=now - 30 * _DAY_MS))
                weights = [20 + round(option.rating.average * 10)
                           + min(popularity[option.dish.id], 30) for option in options]

            selected = []
            for _ in range(min(3, len(options))):
                index = self.rng.choices(range(len(options)), weights=weights, k=1)[0]
                selected.append(options.pop(index))
                if weights is not None:
                    weights.pop(index)
            winner, *alternatives = selected

            if weight_mode == "UNIFORM":
                reason.append("本次为纯随机，未使用评分 / 热度")
            else:
                rating = winner.rating
                rating_text = (f"评分 {rating.average:.1f}（{rating.count} 条评价）"
                               if rating.count else "暂无评分")
                reason.append(f"加权抽签：{rating_text}，"
                              f"全站近 30 天被抽中 {popularity[winner.dish.id]} 次")

            existing_ids = {row.decision_id for row in self._decisions(since_ms=now)
                            if row.created_at == now}
            decision_id = f"D{now}-{secrets.token_hex(2).upper()}"
            while decision_id in existing_ids:
                decision_id = f"D{now}-{secrets.token_hex(2).upper()}"
            decision = ClientDecision(decision_id, winner.dish.id, winner.venue.id,
                                      mode, now, client_id)
            self.repo.save_decision(decision)
        return DecisionResult(decision, winner, tuple(alternatives), " · ".join(reason))

    def history(self, limit: int = 20, *,
                client_id: str | None = None) -> list[HistoryEntry]:
        """读取指定匿名客户端的历史。省略标识时读取全站历史。"""
        _validate_limit(limit)
        self._validate_client_id(client_id)
        entries = []
        for decision in self._decisions(client_id):
            dish = self.repo.get_dish(decision.dish_id)
            venue = self.repo.get_venue(decision.venue_id)
            campus = self.repo.get_campus(venue.campus_id) if venue else None
            if dish is None or venue is None or campus is None:
                continue
            entries.append(HistoryEntry(decision, dish, venue, campus))
            if len(entries) == limit:
                break
        return entries


class VoteServiceImpl(VoteService):

    def __init__(self, repo: Repository, clock: Clock, rng: random.Random | None = None):
        self.repo = repo
        self.resolutions = repo if isinstance(repo, VoteResolutionRepository) else None
        self.clock = clock
        self.rng = rng if rng is not None else random.SystemRandom()
        self._lock = Lock()

    def _new_code(self) -> str:
        while True:
            code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(seed.VOTE_CODE_LENGTH))
            if self.repo.get_vote_room(code) is None:
                return code

    def _load(self, code: str, now: int) -> VoteRoom:
        room = self.repo.get_vote_room(code)
        if room is None:
            raise CampusError(ErrorCode.NOT_FOUND, f"没有这个投票：{code}")
        return self._auto_close(room, now)

    def _auto_close(self, room: VoteRoom, now: int) -> VoteRoom:
        if room.status == VoteStatus.OPEN and now >= room.closes_at:
            room = replace(room, status=VoteStatus.CLOSED)
            self.repo.save_vote_room(room)
        return room

    def _result(self, room: VoteRoom) -> VoteResult:
        ballots = self.repo.list_ballots(room.code)
        counts = Counter(ballot.option_id for ballot in ballots)
        tallies = tuple(VoteTally(option.option_id, option.label, counts[option.option_id])
                        for option in room.options)
        top = max((tally.count for tally in tallies), default=0)
        winners = tuple(tally.option_id for tally in tallies if top > 0 and tally.count == top)
        fields = (room, tallies, len(ballots), winners, len(winners) > 1)
        resolution = self.resolutions.get_vote_resolution(room.code) if self.resolutions else None
        return VoteResult(*fields) if resolution is None else ResolvedVoteResult(*fields, resolution)

    @staticmethod
    def _text(value: str, name: str, maximum: int) -> str:
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, f"{name}需要 1–{maximum} 个字")
        return value.strip()

    def create_room(self, title: str, options: tuple[VoteOption, ...],
                    closes_in_ms: int, creator: str) -> VoteRoom:
        title = self._text(title, "投票标题", 40)
        creator = self._text(creator, "发起人昵称", 20)
        if not isinstance(options, tuple) or not (
                seed.VOTE_MIN_OPTIONS <= len(options) <= seed.VOTE_MAX_OPTIONS):
            raise CampusError(ErrorCode.INVALID_ARGUMENT,
                              f"选项需要 {seed.VOTE_MIN_OPTIONS}–{seed.VOTE_MAX_OPTIONS} 个")
        seen = set()
        for option in options:
            if not isinstance(option, VoteOption):
                raise CampusError(ErrorCode.INVALID_ARGUMENT, "选项类型不正确")
            self._text(option.option_id, "选项 ID", 64)
            self._text(option.label, "选项名称", 30)
            if option.option_id in seen:
                raise CampusError(ErrorCode.INVALID_ARGUMENT, "选项 ID 不能重复")
            seen.add(option.option_id)
        if type(closes_in_ms) is not int or not (
                seed.VOTE_MIN_DURATION_MS <= closes_in_ms <= seed.VOTE_MAX_DURATION_MS):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "投票时长需要在 1 分钟到 7 天之间")

        with self._lock:
            now = self.clock.now_ms()
            room = VoteRoom(self._new_code(), title, options, creator, now, now + closes_in_ms)
            self.repo.save_vote_room(room)
        return room

    def get_room(self, code: str) -> VoteResult:
        with self._lock:
            return self._result(self._load(code, self.clock.now_ms()))

    def cast_vote(self, code: str, voter_token: str, option_id: str) -> VoteResult:
        if not isinstance(voter_token, str) or not 8 <= len(voter_token) <= 64:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "投票凭证格式不正确")
        with self._lock:
            now = self.clock.now_ms()
            room = self._load(code, now)
            if room.status != VoteStatus.OPEN:
                raise CampusError(ErrorCode.INVALID_STATE, "投票已经结束了")
            if not any(option.option_id == option_id for option in room.options):
                raise CampusError(ErrorCode.INVALID_ARGUMENT, "没有这个选项")
            self.repo.save_ballot(VoteBallot(room.code, voter_token, option_id, now))
            return self._result(room)

    def close_room(self, code: str, operator: str) -> VoteResult:
        self._text(operator, "操作人", 20)
        with self._lock:
            room = self._load(code, self.clock.now_ms())
            if room.status != VoteStatus.OPEN:
                raise CampusError(ErrorCode.INVALID_STATE, "投票已经结束了")
            room = replace(room, status=VoteStatus.CLOSED)
            self.repo.save_vote_room(room)
            return self._result(room)

    def list_rooms(self, limit: int = 20) -> list[VoteRoom]:
        _validate_limit(limit)
        with self._lock:
            now = self.clock.now_ms()
            return [self._auto_close(room, now) for room in self.repo.list_vote_rooms(limit=limit)]

    def _closed_tie(self, code: str, now: int) -> VoteResult:
        state = self._result(self._load(code, now))
        if state.room.status != VoteStatus.CLOSED or not state.tie:
            raise CampusError(ErrorCode.INVALID_STATE, "只有已结束且平票的房间可以继续处理")
        if isinstance(state, ResolvedVoteResult) and state.resolution.method != "EXTEND":
            raise CampusError(ErrorCode.INVALID_STATE, "本轮平票已处理")
        return state

    def _save_resolution(self, state: VoteResult, resolution: VoteResolution,
                         *, new_room: VoteRoom | None = None) -> ResolvedVoteResult:
        if self.resolutions is None:
            raise RuntimeError("当前 Repository 尚未支持保存平票后续操作")
        self.resolutions.save_vote_resolution(state.room, resolution, new_room=new_room)
        return ResolvedVoteResult(state.room, state.tallies, state.total_votes,
                                  state.winners, state.tie, resolution)

    def extend_room(self, code: str, operator: str, minutes: int) -> ResolvedVoteResult:
        """重新开放已结束的平票房间，保留此房间的选票。"""
        operator = self._text(operator, "操作人", 20)
        if type(minutes) is not int or minutes not in (10, 30):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "投票只可延长 10 或 30 分钟")
        with self._lock:
            now = self.clock.now_ms()
            state = self._closed_tie(code, now)
            closes_at = max(state.room.closes_at, now) + minutes * _MINUTE_MS
            room = replace(state.room, status=VoteStatus.OPEN, closes_at=closes_at)
            return self._save_resolution(replace(state, room=room),
                                         VoteResolution("EXTEND", operator, now))

    def rematch(self, code: str, operator: str) -> ResolvedVoteResult:
        """用并列选项创建一个空白房间，并在原结果中返回新分享码。"""
        operator = self._text(operator, "操作人", 20)
        with self._lock:
            now = self.clock.now_ms()
            state = self._closed_tie(code, now)
            options = tuple(option for option in state.room.options
                            if option.option_id in state.winners)
            room = VoteRoom(self._new_code(), state.room.title, options, operator,
                            now, now + 30 * _MINUTE_MS)
            resolution = VoteResolution("REMATCH", operator, now, new_room_code=room.code)
            return self._save_resolution(state, resolution, new_room=room)

    def tiebreak(self, code: str, operator: str,
                 method: str = "RANDOM") -> ResolvedVoteResult:
        """在并列的选项中随机裁决，结果的 tallies 保留原始票数。"""
        operator = self._text(operator, "操作人", 20)
        if method != "RANDOM":
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "裁决方式只能是 RANDOM")
        with self._lock:
            now = self.clock.now_ms()
            state = self._closed_tie(code, now)
            resolution = VoteResolution("RANDOM", operator, now,
                                        decided_option_id=self.rng.choice(state.winners))
            return self._save_resolution(state, resolution)
