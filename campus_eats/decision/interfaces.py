"""决策与投票的接口。负责人：B（技术负责人，兼后端开发）。

改动任何方法签名或行为约定，必须先在组里讨论，并同步修改 docs/08-实现计划.md §2 和契约测试。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from campus_eats.model import (Decision, DecisionFilters, DecisionMode, DecisionResult,
                               DishOption, HistoryEntry, VoteOption, VoteResult,
                               VoteRoom)


@dataclass(frozen=True)
class ClientDecision(Decision):
    """匿名决策记录。存储须保留 client_id，并支持按该字段查询。"""

    client_id: str | None = None


@dataclass(frozen=True)
class VoteResolution:
    method: str
    operator: str
    at: int
    decided_option_id: str | None = None
    new_room_code: str | None = None


@dataclass(frozen=True)
class ResolvedVoteResult(VoteResult):
    resolution: VoteResolution


@runtime_checkable
class VoteResolutionRepository(Protocol):
    """投票平票后续所需的 Repository 扩展。"""

    def get_vote_resolution(self, code: str) -> VoteResolution | None:
        """返回该房间最新的后续操作记录。"""

    def save_vote_resolution(self, room: VoteRoom, resolution: VoteResolution,
                             *, new_room: VoteRoom | None = None) -> None:
        """在同一事务中更新原房间、保存操作记录，并按需新建房间。"""


class DecisionService(ABC):
    """“今天吃什么”：筛选候选 → 加权随机 → 记录历史。"""

    @abstractmethod
    def candidates(self, filters: DecisionFilters, *,
                   client_id: str | None = None) -> list[DishOption]:
        """按 filters 返回候选（已排除不可售 / 不符合条件 / 最近抽到过的）。
        filters.exclude_recent=True 时 recent=True 的候选会被排除；
        排除后为空但本来有候选 → 不报错，返回全部候选（由 decide() 做兜底）。
        完全没有候选 → NO_CANDIDATE。
        正式实现按 client_id 判断最近记录，省略时使用全站记录。
        """

    @abstractmethod
    def decide(self, filters: DecisionFilters,
               mode: DecisionMode = DecisionMode.WHEEL, *, client_id: str | None = None,
               weight_mode: str = "WEIGHTED") -> DecisionResult:
        """随机抽一个，返回 winner + 最多 2 个备选，并写入决策历史。

        正式实现支持 WEIGHTED（默认）和 UNIFORM。
        加权模式的权重为 20 + round(平均评分 × 10) + min(近 30 天被抽中次数, 30)。
        无评分按 0 算，纯随机模式候选等权。备选从剩余候选里重抽。
        client_id 用于保存匿名历史和隔离最近抽到的记录。
        如果候选全部是“最近抽到过”的，则忽略 recent 限制兜底，并在 reason 里说明。
        """

    @abstractmethod
    def history(self, limit: int = 20, *, client_id: str | None = None) -> list[HistoryEntry]:
        """正式实现按 client_id 查询历史，省略时返回全站历史。

        最新在前，跳过菜品或地点已删除的记录。
        """


class VoteService(ABC):
    """群体投票：发起房间 → 分享 6 位码 → 每人一票（可改票）→ 结果。"""

    @abstractmethod
    def create_room(self, title: str, options: tuple[VoteOption, ...],
                    closes_in_ms: int, creator: str) -> VoteRoom:
        """校验：title 1–40 字；options 2–8 个且 option_id 不重复、label 1–30 字；
        closes_in_ms 在 1 分钟到 7 天之间；creator 1–20 字。
        生成不与已有房间重复的 6 位分享码。"""

    @abstractmethod
    def get_room(self, code: str) -> VoteResult:
        """查询房间和实时结果。房间不存在 → NOT_FOUND；
        超过 closes_at 自动置为 CLOSED。"""

    @abstractmethod
    def cast_vote(self, code: str, voter_token: str, option_id: str) -> VoteResult:
        """投票。voter_token 8–64 字；同一 token 再投是“改票”，覆盖旧选择。
        房间已截止 → INVALID_STATE；选项不存在 → INVALID_ARGUMENT。"""

    @abstractmethod
    def close_room(self, code: str, operator: str) -> VoteResult:
        """手动结束投票。operator 不能为空；已结束 → INVALID_STATE。"""

    @abstractmethod
    def list_rooms(self, limit: int = 20) -> list[VoteRoom]:
        """最近的房间（管理后台 / 首页入口用）。"""

    @abstractmethod
    def extend_room(self, code: str, operator: str, minutes: int) -> ResolvedVoteResult:
        """将已结束的平票房间重新开放 10 或 30 分钟，保留原票。"""

    @abstractmethod
    def rematch(self, code: str, operator: str) -> ResolvedVoteResult:
        """用已结束房间的并列选项发起一轮空白投票，并返回新分享码。"""

    @abstractmethod
    def tiebreak(self, code: str, operator: str,
                 method: str = "RANDOM") -> ResolvedVoteResult:
        """从已结束房间的并列选项中随机裁决，原始票数保留。"""
