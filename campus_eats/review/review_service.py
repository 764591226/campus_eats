"""评价系统的正式实现。负责人：E（测试 / 运维，兼评价模块开发）。

契约见 docs/04-接口契约.md §1.3，规则细则见 docs/03-详细设计.md §6，
验收标准是 tests/contract/test_review.py。

设计要点：
- 只通过 Repository 存取数据，不写 SQL、不 import 参考实现，
  因此换成 SqliteRepository 后行为不变、重启不丢；
- 所有校验失败统一抛 CampusError，由 web 层按 code 映射成 HTTP 状态码；
- “同一作者 + 同一道菜 + 同一北京时间自然日只能评一次”是查重后写入，
  两步之间存在并发窗口，所以用一把实例锁保护（Flask 多线程下一个进程内有效）；
- 平均分用 round(x, 1)，histogram 固定生成 1–5 五个键。
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

from campus_eats.model import (CampusError, Dish, ErrorCode, RatingSummary,
                               Review, seed)
from campus_eats.review.interfaces import ReviewService

_TZ = timezone(timedelta(hours=seed.TZ_OFFSET_HOURS))
_HISTOGRAM_KEYS = range(seed.RATING_MIN, seed.RATING_MAX + 1)


class ReviewServiceImpl(ReviewService):

    def __init__(self, repo, clock):
        self.repo = repo
        self.clock = clock
        # 保护 add_review 里“按日查重 → 写入”的原子性，避免并发下写出两条同日评价。
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 内部工具

    @staticmethod
    def _local_date(ms: int):
        """epoch 毫秒 → 北京时间自然日。限流按自然日算，不看 24 小时窗口。"""
        return datetime.fromtimestamp(ms / 1000, _TZ).date()

    def _need_dish(self, dish_id: str) -> Dish:
        dish = self.repo.get_dish(dish_id) if isinstance(dish_id, str) else None
        if dish is None:
            raise CampusError(ErrorCode.NOT_FOUND, f"没有这道菜：{dish_id}")
        return dish

    @staticmethod
    def _check_limit(limit) -> int:
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or not 1 <= limit <= 100:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "limit 需要是 1–100 的整数")
        return limit

    # ------------------------------------------------------------ 对外接口

    def add_review(self, dish_id: str, rating: int, comment: str,
                   author: str) -> Review:
        self._need_dish(dish_id)

        # 评分：必须是整数 1–5。bool 是 int 的子类，"5"、4.5 都不接受。
        if isinstance(rating, bool) or not isinstance(rating, int):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "评分必须是 1–5 的整数")
        if not seed.RATING_MIN <= rating <= seed.RATING_MAX:
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "评分必须是 1–5 的整数")

        # 昵称：去掉首尾空格后 1–20 字，不做账号体系。
        if not isinstance(author, str):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "昵称必须是文字")
        author = author.strip()
        if not author or len(author) > seed.REVIEW_MAX_AUTHOR:
            raise CampusError(
                ErrorCode.INVALID_ARGUMENT,
                f"昵称需要 1–{seed.REVIEW_MAX_AUTHOR} 个字")

        # 评论：可以为空，去掉首尾空格后不超过 200 字。
        if comment is None:
            comment = ""
        if not isinstance(comment, str):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "评论必须是文字")
        comment = comment.strip()
        if len(comment) > seed.REVIEW_MAX_COMMENT:
            raise CampusError(
                ErrorCode.INVALID_ARGUMENT,
                f"评论不能超过 {seed.REVIEW_MAX_COMMENT} 个字")

        now = self.clock.now_ms()
        with self._lock:
            today = self._local_date(now)
            for old in self.repo.list_reviews(dish_id=dish_id):
                if old.author == author and self._local_date(old.created_at) == today:
                    raise CampusError(
                        ErrorCode.RATE_LIMITED,
                        "今天已经评价过这道菜了，明天再来吧",
                        dish_id=dish_id)
            return self.repo.add_review(dish_id, rating, comment, author, now)

    def list_reviews(self, dish_id: str, limit: int = 20) -> list[Review]:
        self._need_dish(dish_id)
        return self.repo.list_reviews(dish_id=dish_id, limit=self._check_limit(limit))

    def list_recent(self, limit: int = 20) -> list[Review]:
        return self.repo.list_reviews(limit=self._check_limit(limit))

    def summary(self, dish_id: str) -> RatingSummary:
        self._need_dish(dish_id)
        reviews = self.repo.list_reviews(dish_id=dish_id)
        histogram = {key: 0 for key in _HISTOGRAM_KEYS}
        for review in reviews:
            histogram[review.rating] += 1
        average = round(sum(r.rating for r in reviews) / len(reviews), 1) \
            if reviews else 0.0
        return RatingSummary(dish_id, len(reviews), average, histogram)

    def delete_review(self, review_id: int, operator: str) -> Review:
        if isinstance(review_id, bool) or not isinstance(review_id, int):
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "review_id 必须是整数")
        if not isinstance(operator, str) or not operator.strip():
            raise CampusError(ErrorCode.INVALID_ARGUMENT, "请填写操作人")
        review = self.repo.get_review(review_id)
        if review is None:
            raise CampusError(ErrorCode.NOT_FOUND, f"没有这条评价：{review_id}")
        self.repo.delete_review(review_id)
        return review
