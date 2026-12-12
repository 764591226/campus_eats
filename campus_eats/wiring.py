"""组装：决定每个组件用正式实现还是参考实现。负责人：B（技术负责人）。

    build(real={"catalog", "stats"})   # 只有数据管理和统计用正式实现，其余用参考实现

每个人都可以“只把自己的模块换成正式实现”，在完整程序里看效果：
    python run.py --real decision
"""
from __future__ import annotations

from dataclasses import dataclass

from campus_eats.decision.interfaces import DecisionService, VoteResolution, VoteService
from campus_eats.model import (Clock, Decision, Repository, SystemClock, VoteRoom,
                               demo_seed, seed)
from campus_eats.testing import reference as ref

COMPONENTS = ("repository", "catalog", "reviews", "decision", "vote", "stats")
OWNERS = {
    "repository": "C 后端",
    "catalog": "C 后端",
    "stats": "C 后端",
    "reviews": "E 测试/运维",
    "decision": "B 技术负责人",
    "vote": "B 技术负责人",
}


class _DecisionVoteMemoryRepository(ref.MemoryRepository):
    """为 B 的正式服务补充内存存储，供团队在 SQLite 扩展就绪前联调。"""

    def __init__(self):
        super().__init__()
        self._vote_resolutions: dict[str, list[VoteResolution]] = {}

    def list_decisions(self, *, since_ms: int | None = None, limit: int | None = None,
                       client_id: str | None = None) -> list[Decision]:
        decisions = super().list_decisions(since_ms=since_ms)
        if client_id is not None:
            decisions = [decision for decision in decisions
                         if getattr(decision, "client_id", None) == client_id]
        # 参考仓库对相同时间戳保留插入顺序，历史优先显示刚保存的记录。
        decisions.reverse()
        decisions.sort(key=lambda decision: decision.created_at, reverse=True)
        return decisions[:limit]

    def get_vote_resolution(self, code: str) -> VoteResolution | None:
        with self._lock:
            resolutions = self._vote_resolutions.get(code)
            return resolutions[-1] if resolutions else None

    def save_vote_resolution(self, room: VoteRoom, resolution: VoteResolution,
                             *, new_room: VoteRoom | None = None) -> None:
        with self._lock:
            if new_room is not None:
                self.save_vote_room(new_room)
            self.save_vote_room(room)
            self._vote_resolutions.setdefault(room.code, []).append(resolution)


@dataclass
class System:
    clock: Clock
    repo: Repository
    reviews: object
    catalog: object
    decision: DecisionService
    vote: VoteService
    stats: object
    real: frozenset[str]


def build(real=frozenset(), *, db_path: str = "data/campus_eats.db",
          seed_demo: bool = True, clock: Clock | None = None, rng=None) -> System:
    """组装指定组件。正式启动关闭演示种子时，仅初始化基础校区。"""
    from campus_eats.catalog.catalog_service import CatalogServiceImpl, StatsServiceImpl
    from campus_eats.decision.decision_service import (DecisionServiceImpl,
                                                       VoteServiceImpl)
    from campus_eats.model.repository import SqliteRepository
    from campus_eats.review.review_service import ReviewServiceImpl

    real = frozenset(real)
    unknown = real - set(COMPONENTS)
    if unknown:
        raise ValueError(f"未知组件：{', '.join(sorted(unknown))}；可选 {', '.join(COMPONENTS)}")

    clock = clock or SystemClock()

    if "repository" in real:
        repo = SqliteRepository(db_path)
    elif real.intersection(("decision", "vote")):
        repo = _DecisionVoteMemoryRepository()
    else:
        repo = ref.MemoryRepository()
    if seed_demo:
        repo.initialize(
            seed.CAMPUSES,
            demo_seed.VENUES,
            demo_seed.DISHES,
            demo_seed.REVIEWS,
        )
    else:
        repo.initialize(seed.CAMPUSES)

    reviews = (ReviewServiceImpl if "reviews" in real else ref.RefReviewService)(repo, clock)
    catalog = (CatalogServiceImpl if "catalog" in real else ref.RefCatalogService)(
        repo, reviews, clock)
    decision = (DecisionServiceImpl if "decision" in real else ref.RefDecisionService)(
        repo, catalog, clock, rng)
    vote = (VoteServiceImpl if "vote" in real else ref.RefVoteService)(
        repo, clock, rng)
    stats = (StatsServiceImpl if "stats" in real else ref.RefStatsService)(
        repo, catalog, clock)
    return System(clock, repo, reviews, catalog, decision, vote, stats, real)
