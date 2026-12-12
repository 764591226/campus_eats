"""数据管理 + 统计的正式实现。负责人：C（后端 / 数据结构）。

契约见 docs/04-接口契约.md，验收标准是 tests/contract/test_catalog.py、test_stats.py。
也可以对照 campus_eats/testing/reference.py 里的参考实现——它只差“数据存 SQLite”。
"""
from __future__ import annotations

import dataclasses
from collections import Counter
from collections.abc import Mapping
from typing import Any

from campus_eats.catalog.interfaces import CatalogService, StatsService
from campus_eats.model import (Campus, CampusError, Dish, DishCategory,
                               DishDetail, ErrorCode, MealPeriod, StatsSummary,
                               TopDish, Venue, VenueKind)


class CatalogServiceImpl(CatalogService):

    def __init__(self, repo, reviews, clock):
        self.repo = repo
        self.reviews = reviews
        self.clock = clock

    def _campus(self, campus_id: str) -> Campus:
        campus = self.repo.get_campus(campus_id)
        if campus is None:
            raise CampusError(ErrorCode.INVALID_FILTER, f"没有这个校区：{campus_id}")
        return campus

    def _venue(self, venue_id: str) -> Venue:
        venue = self.repo.get_venue(venue_id)
        if venue is None:
            raise CampusError(ErrorCode.NOT_FOUND, f"没有这个就餐点：{venue_id}")
        return venue

    def _dish(self, dish_id: str) -> Dish:
        dish = self.repo.get_dish(dish_id)
        if dish is None:
            raise CampusError(ErrorCode.NOT_FOUND, f"没有这道菜：{dish_id}")
        return dish

    def list_campuses(self) -> list[Campus]:
        return self.repo.list_campuses()

    def list_venues(self, campus_id: str | None = None,
                    kinds: tuple[VenueKind, ...] | None = None,
                    meal_period: MealPeriod | None = None) -> list[Venue]:
        if campus_id is not None:
            self._campus(campus_id)
        if meal_period is not None and not isinstance(meal_period, MealPeriod):
            raise CampusError(ErrorCode.INVALID_FILTER, "meal_period 取值不正确")
        kinds = tuple(kinds or ())
        result = []
        for venue in self.repo.list_venues(campus_id=campus_id):
            if not venue.available:
                continue
            if kinds and venue.kind not in kinds:
                continue
            if meal_period is not None and meal_period not in venue.open_periods:
                continue
            result.append(venue)
        return result

    def get_venue(self, venue_id: str) -> Venue:
        return self._venue(venue_id)

    def list_dishes(self, venue_id: str | None = None,
                    category: DishCategory | None = None,
                    keyword: str | None = None,
                    include_unavailable: bool = False) -> list[Dish]:
        if venue_id is not None and self.repo.get_venue(venue_id) is None:
            raise CampusError(ErrorCode.INVALID_FILTER, f"没有这个就餐点：{venue_id}")
        if category is not None and not isinstance(category, DishCategory):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "category 取值不正确")
        needle = keyword.strip().lower() if isinstance(keyword, str) else ""
        result = []
        for dish in self.repo.list_dishes(venue_id=venue_id):
            if not include_unavailable and not dish.available:
                continue
            if category is not None and dish.category != category:
                continue
            if needle:
                haystack = " ".join((dish.name, dish.description) + dish.tags).lower()
                if needle not in haystack:
                    continue
            result.append(dish)
        return result

    def get_dish(self, dish_id: str) -> Dish:
        return self._dish(dish_id)

    def dish_detail(self, dish_id: str) -> DishDetail:
        dish = self._dish(dish_id)
        venue = self._venue(dish.venue_id)
        campus = self.repo.get_campus(venue.campus_id)
        if campus is None:
            raise CampusError(ErrorCode.NOT_FOUND, "这道菜所在的校区不存在")
        return DishDetail(dish, venue, campus, self.reviews.summary(dish_id),
                          tuple(self.reviews.list_reviews(dish_id, limit=10)))

    def upsert_venue(self, data: Mapping[str, Any]) -> Venue:
        required = ("id", "campus_id", "name", "kind")
        missing = [key for key in required if not data.get(key)]
        if missing:
            raise CampusError(ErrorCode.INVALID_ARGUMENT,
                              "缺少字段：" + "、".join(missing))
        campus_id = data["campus_id"]
        if self.repo.get_campus(campus_id) is None:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, f"没有这个校区：{campus_id}")
        periods = tuple(data.get("open_periods") or ())
        if not periods:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "至少选择一个营业时段")
        kind = data["kind"]
        if not isinstance(kind, VenueKind):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "kind 取值不正确")
        venue = Venue(
            id=str(data["id"]).strip(),
            campus_id=campus_id,
            name=str(data["name"]).strip(),
            kind=kind,
            location=str(data.get("location") or "").strip(),
            open_periods=periods,
            tags=tuple(data.get("tags") or ()),
            available=bool(data.get("available", True)),
        )
        if not venue.id or not venue.name:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "id 和 name 不能为空")
        self.repo.save_venue(venue)
        return venue

    def upsert_dish(self, dish: Dish) -> Dish:
        if not isinstance(dish, Dish):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "dish 类型不正确")
        if not dish.id or not dish.name:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "id 和菜名不能为空")
        if self.repo.get_venue(dish.venue_id) is None:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, f"没有这个就餐点：{dish.venue_id}")
        if not isinstance(dish.category, DishCategory):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "category 取值不正确")
        if not 0 <= dish.price_fen <= 100_000:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "价格需要在 0–1000 元之间")
        if not isinstance(dish.available, bool):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "available 必须是布尔值")
        saved = dataclasses.replace(dish, updated_at=self.clock.now_ms())
        self.repo.save_dish(saved)
        return saved

    def set_dish_availability(self, dish_id: str, available: bool,
                              operator: str) -> Dish:
        if not isinstance(operator, str) or not operator.strip():
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "请填写操作人")
        if not isinstance(available, bool):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "available 必须是布尔值")
        dish = dataclasses.replace(self._dish(dish_id), available=available,
                                   updated_at=self.clock.now_ms())
        self.repo.save_dish(dish)
        return dish


class StatsServiceImpl(StatsService):

    def __init__(self, repo, catalog, clock):
        self.repo = repo
        self.catalog = catalog
        self.clock = clock

    def _check_campus(self, campus_id: str | None) -> None:
        if campus_id is not None and self.repo.get_campus(campus_id) is None:
            raise CampusError(ErrorCode.INVALID_FILTER, f"没有这个校区：{campus_id}")

    @staticmethod
    def _in_range(value: int, since: int, until: int) -> bool:
        return since <= value < until

    def summary(self, campus_id: str | None = None, since_ms: int | None = None,
                until_ms: int | None = None) -> StatsSummary:
        self._check_campus(campus_id)
        since = 0 if since_ms is None else since_ms
        until = self.clock.now_ms() + 1 if until_ms is None else until_ms
        if since > until:
            raise CampusError(ErrorCode.INVALID_FILTER, "开始时间不能晚于结束时间")

        decisions = [decision for decision in self.repo.list_decisions()
                     if self._in_range(decision.created_at, since, until)]
        by_campus = Counter()
        by_category = Counter()
        dish_counter = Counter()
        labels = {}
        for decision in decisions:
            dish = self.repo.get_dish(decision.dish_id)
            venue = self.repo.get_venue(decision.venue_id)
            if dish is None or venue is None:
                continue
            if campus_id is not None and venue.campus_id != campus_id:
                continue
            by_campus[venue.campus_id] += 1
            by_category[dish.category.value] += 1
            dish_counter[dish.id] += 1
            labels[dish.id] = f"{dish.name} · {venue.name}"

        top = [TopDish(dish_id, labels[dish_id], count)
               for dish_id, count in dish_counter.items()]
        top.sort(key=lambda row: (-row.count, row.label))

        reviews = [review for review in self.repo.list_reviews()
                   if self._in_range(review.created_at, since, until)]
        if campus_id is not None:
            filtered_reviews = []
            for review in reviews:
                dish = self.repo.get_dish(review.dish_id)
                venue = self.repo.get_venue(dish.venue_id) if dish else None
                if venue is not None and venue.campus_id == campus_id:
                    filtered_reviews.append(review)
            reviews = filtered_reviews

        rooms = [room for room in self.repo.list_vote_rooms(limit=100_000)
                 if self._in_range(room.created_at, since, until)]
        ballot_count = sum(
            1
            for room in rooms
            for ballot in self.repo.list_ballots(room.code)
            if self._in_range(ballot.created_at, since, until)
        )
        average = (round(sum(review.rating for review in reviews) / len(reviews), 1)
                   if reviews else 0.0)
        return StatsSummary(
            campus_id=campus_id,
            since_ms=since,
            until_ms=until,
            decision_count=sum(by_campus.values()),
            vote_room_count=len(rooms),
            ballot_count=ballot_count,
            top_dishes=tuple(top[:5]),
            by_campus=dict(sorted(by_campus.items())),
            by_category=dict(sorted(by_category.items())),
            avg_rating=average,
            review_count=len(reviews),
        )

    def popular_dishes(self, limit: int = 10,
                       campus_id: str | None = None) -> list[TopDish]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "limit 需要是 1–50 的整数")
        self._check_campus(campus_id)
        counts = Counter()
        labels = {}
        for decision in self.repo.list_decisions():
            dish = self.repo.get_dish(decision.dish_id)
            venue = self.repo.get_venue(decision.venue_id)
            if dish is None or venue is None:
                continue
            if campus_id is not None and venue.campus_id != campus_id:
                continue
            counts[dish.id] += 1
            labels[dish.id] = f"{dish.name} · {venue.name}"
        rows = [TopDish(dish_id, labels[dish_id], count)
                for dish_id, count in counts.items()]
        rows.sort(key=lambda row: (-row.count, row.label))
        return rows[:limit]
