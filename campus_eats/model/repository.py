"""数据访问接口。负责人：C（后端 / 数据结构）。

其他模块不直接写 SQL，只通过 Repository 读写数据。
Repository 只负责“存取”，不做业务判断（例如“价格是否合法”由 CatalogService 判断）。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from abc import ABC, abstractmethod
from collections.abc import Iterable
from pathlib import Path

from .entities import (Campus, Decision, Dish, Review, Venue, VoteBallot,
                       VoteOption, VoteRoom)
from .enums import (DecisionMode, DishCategory, DishSource, MealPeriod,
                    VenueKind, VoteStatus)


class Repository(ABC):

    # ----- 初始化 -----
    @abstractmethod
    def initialize(self, campuses: Iterable[Campus] = (),
                   venues: Iterable[Venue] = (),
                   dishes: Iterable[Dish] = (),
                   reviews: Iterable[Review] = ()) -> None:
        """建表并按需写初始数据；不传数据时只建表。可重复调用（幂等）。"""

    # ----- 校区 / 就餐点 / 菜品 -----
    @abstractmethod
    def list_campuses(self) -> list[Campus]:
        """按初始化顺序返回。"""

    @abstractmethod
    def get_campus(self, campus_id: str) -> Campus | None: ...

    @abstractmethod
    def list_venues(self, *, campus_id: str | None = None) -> list[Venue]:
        """按初始化顺序返回；campus_id 为 None 表示全部。"""

    @abstractmethod
    def get_venue(self, venue_id: str) -> Venue | None: ...

    @abstractmethod
    def save_venue(self, venue: Venue) -> None:
        """按 id 插入或覆盖。"""

    @abstractmethod
    def list_dishes(self, *, venue_id: str | None = None) -> list[Dish]:
        """按初始化顺序返回；venue_id 为 None 表示全部。"""

    @abstractmethod
    def get_dish(self, dish_id: str) -> Dish | None: ...

    @abstractmethod
    def save_dish(self, dish: Dish) -> None:
        """按 id 插入或覆盖。"""

    # ----- 评价 -----
    @abstractmethod
    def add_review(self, dish_id: str, rating: int, comment: str, author: str,
                   created_at: int) -> Review:
        """新增评价；review_id 从 1 开始自增。"""

    @abstractmethod
    def list_reviews(self, *, dish_id: str | None = None,
                     limit: int | None = None) -> list[Review]:
        """按 created_at 降序；时间相同按 review_id 降序。None 表示全部。"""

    @abstractmethod
    def get_review(self, review_id: int) -> Review | None: ...

    @abstractmethod
    def delete_review(self, review_id: int) -> None:
        """不存在时什么也不做。"""

    # ----- 决策历史 -----
    @abstractmethod
    def save_decision(self, decision: Decision) -> None: ...

    @abstractmethod
    def list_decisions(self, *, since_ms: int | None = None,
                       limit: int | None = None,
                       client_id: str | None = None) -> list[Decision]:
        """按 created_at 降序；client_id 为 None 时返回全站历史。"""

    # ----- 投票 -----
    @abstractmethod
    def save_vote_room(self, room: VoteRoom) -> None:
        """按 code 插入或覆盖。"""

    @abstractmethod
    def get_vote_room(self, code: str) -> VoteRoom | None: ...

    @abstractmethod
    def list_vote_rooms(self, limit: int = 50) -> list[VoteRoom]:
        """按 created_at 降序。"""

    @abstractmethod
    def save_ballot(self, ballot: VoteBallot) -> None:
        """按 (room_code, voter_token) 插入或覆盖——同一个 token 改票时覆盖。"""

    @abstractmethod
    def list_ballots(self, room_code: str) -> list[VoteBallot]:
        """按 created_at 升序。"""


class SqliteRepository(Repository):
    """正式实现：SQLite。负责人：C（后端）。

    建表语句见 schema.sql。实现约定：
    - 用标准库 sqlite3；check_same_thread=False，并用一把 threading.Lock 保护写操作（Flask 多线程）。
    - tags / open_periods / options 这类嵌套字段可以存 JSON 字符串（见 serialize.py），
      读回时必须还原成 tuple / 枚举，保证读回对象与存入对象完全相等。
    - 数据文件路径由 wiring.build >> run.py --db 决定，默认 data/campus_eats.db。
    - reviews 的 review_id 用 INTEGER PRIMARY KEY AUTOINCREMENT；
      vote_ballots 用 (room_code, voter_token) 复合主键。
    """

    def __init__(self, db_path: str):
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA busy_timeout = 5000")

    @staticmethod
    def _json(values) -> str:
        return json.dumps(values, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _campus(row) -> Campus:
        return Campus(row["id"], row["name"], tuple(json.loads(row["aliases"])))

    @staticmethod
    def _venue(row) -> Venue:
        return Venue(
            id=row["id"],
            campus_id=row["campus_id"],
            name=row["name"],
            kind=VenueKind(row["kind"]),
            location=row["location"],
            open_periods=tuple(MealPeriod(value)
                               for value in json.loads(row["open_periods"])),
            tags=tuple(json.loads(row["tags"])),
            available=bool(row["available"]),
        )

    @staticmethod
    def _dish(row) -> Dish:
        return Dish(
            id=row["id"],
            venue_id=row["venue_id"],
            name=row["name"],
            category=DishCategory(row["category"]),
            price_fen=row["price_fen"],
            tags=tuple(json.loads(row["tags"])),
            description=row["description"],
            available=bool(row["available"]),
            source=DishSource(row["source"]),
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _review(row) -> Review:
        return Review(row["review_id"], row["dish_id"], row["rating"],
                      row["comment"], row["author"], row["created_at"])

    @staticmethod
    def _decision(row) -> Decision:
        # 局部导入避免 decision.interfaces -> campus_eats.model 的循环导入。
        from campus_eats.decision.interfaces import ClientDecision

        return ClientDecision(row["decision_id"], row["dish_id"], row["venue_id"],
                              DecisionMode(row["mode"]), row["created_at"],
                              row["client_id"])

    @staticmethod
    def _vote_room(row) -> VoteRoom:
        options = tuple(VoteOption(item["option_id"], item["label"])
                        for item in json.loads(row["options"]))
        return VoteRoom(row["code"], row["title"], options, row["creator"],
                        row["created_at"], row["closes_at"],
                        VoteStatus(row["status"]))

    @staticmethod
    def _ballot(row) -> VoteBallot:
        return VoteBallot(row["room_code"], row["voter_token"],
                          row["option_id"], row["created_at"])

    def initialize(self, campuses=(), venues=(), dishes=(), reviews=()):
        campuses = tuple(campuses)
        venues = tuple(venues)
        dishes = tuple(dishes)
        reviews = tuple(reviews)
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        with self._lock:
            # 旧库的 decisions 可能还没有 client_id；须先补列，避免 schema.sql
            # 中的复合索引在 executescript 阶段因列不存在而失败。
            self._migrate_schema()
            self._conn.executescript(schema)
            self._migrate_schema()
            if self._conn.execute("SELECT 1 FROM campuses LIMIT 1").fetchone():
                return
            with self._conn:
                self._conn.executemany(
                    "INSERT INTO campuses (id, name, aliases) VALUES (?, ?, ?)",
                    ((campus.id, campus.name, self._json(campus.aliases))
                     for campus in campuses),
                )
                self._conn.executemany(
                    """INSERT INTO venues
                       (id, campus_id, name, kind, location, open_periods, tags, available)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    ((venue.id, venue.campus_id, venue.name, venue.kind.value,
                      venue.location,
                      self._json([period.value for period in venue.open_periods]),
                      self._json(venue.tags), int(venue.available))
                     for venue in venues),
                )
                self._conn.executemany(
                    """INSERT INTO dishes
                       (id, venue_id, name, category, price_fen, tags, description,
                        available, source, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    ((dish.id, dish.venue_id, dish.name, dish.category.value,
                      dish.price_fen, self._json(dish.tags), dish.description,
                      int(dish.available), dish.source.value, dish.updated_at)
                     for dish in dishes),
                )
                self._conn.executemany(
                    """INSERT INTO reviews
                       (review_id, dish_id, rating, comment, author, created_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    ((review.review_id, review.dish_id, review.rating,
                      review.comment, review.author, review.created_at)
                     for review in reviews),
                )

    def _migrate_schema(self) -> None:
        """升级已有数据库；不能因种子数据已存在而跳过。"""
        exists = self._conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'decisions'"
        ).fetchone()
        if exists is None:
            return
        columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(decisions)").fetchall()
        }
        with self._conn:
            if "client_id" not in columns:
                self._conn.execute("ALTER TABLE decisions ADD COLUMN client_id TEXT")
            self._conn.execute(
                """CREATE INDEX IF NOT EXISTS idx_decisions_client_time
                   ON decisions(client_id, created_at DESC)"""
            )

    def list_campuses(self):
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM campuses ORDER BY rowid"
            ).fetchall()
        return [self._campus(row) for row in rows]

    def get_campus(self, campus_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM campuses WHERE id = ?", (campus_id,)
            ).fetchone()
        return self._campus(row) if row is not None else None

    def list_venues(self, *, campus_id=None):
        sql = "SELECT * FROM venues"
        params = ()
        if campus_id is not None:
            sql += " WHERE campus_id = ?"
            params = (campus_id,)
        sql += " ORDER BY rowid"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._venue(row) for row in rows]

    def get_venue(self, venue_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM venues WHERE id = ?", (venue_id,)
            ).fetchone()
        return self._venue(row) if row is not None else None

    def save_venue(self, venue):
        values = (
            venue.id, venue.campus_id, venue.name, venue.kind.value,
            venue.location,
            self._json([period.value for period in venue.open_periods]),
            self._json(venue.tags), int(venue.available),
        )
        with self._lock, self._conn:
            self._conn.execute(
                """INSERT INTO venues
                   (id, campus_id, name, kind, location, open_periods, tags, available)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     campus_id=excluded.campus_id, name=excluded.name,
                     kind=excluded.kind, location=excluded.location,
                     open_periods=excluded.open_periods, tags=excluded.tags,
                     available=excluded.available""",
                values,
            )

    def list_dishes(self, *, venue_id=None):
        sql = "SELECT * FROM dishes"
        params = ()
        if venue_id is not None:
            sql += " WHERE venue_id = ?"
            params = (venue_id,)
        sql += " ORDER BY rowid"
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._dish(row) for row in rows]

    def get_dish(self, dish_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM dishes WHERE id = ?", (dish_id,)
            ).fetchone()
        return self._dish(row) if row is not None else None

    def save_dish(self, dish):
        values = (
            dish.id, dish.venue_id, dish.name, dish.category.value,
            dish.price_fen, self._json(dish.tags), dish.description,
            int(dish.available), dish.source.value, dish.updated_at,
        )
        with self._lock, self._conn:
            self._conn.execute(
                """INSERT INTO dishes
                   (id, venue_id, name, category, price_fen, tags, description,
                    available, source, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     venue_id=excluded.venue_id, name=excluded.name,
                     category=excluded.category, price_fen=excluded.price_fen,
                     tags=excluded.tags, description=excluded.description,
                     available=excluded.available, source=excluded.source,
                     updated_at=excluded.updated_at""",
                values,
            )

    def add_review(self, dish_id, rating, comment, author, created_at):
        with self._lock, self._conn:
            cursor = self._conn.execute(
                """INSERT INTO reviews
                   (dish_id, rating, comment, author, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (dish_id, rating, comment, author, created_at),
            )
            review_id = int(cursor.lastrowid)
        return Review(review_id, dish_id, rating, comment, author, created_at)

    def list_reviews(self, *, dish_id=None, limit=None):
        sql = "SELECT * FROM reviews"
        params = []
        if dish_id is not None:
            sql += " WHERE dish_id = ?"
            params.append(dish_id)
        sql += " ORDER BY created_at DESC, review_id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._review(row) for row in rows]

    def get_review(self, review_id):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM reviews WHERE review_id = ?", (review_id,)
            ).fetchone()
        return self._review(row) if row is not None else None

    def delete_review(self, review_id):
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM reviews WHERE review_id = ?", (review_id,))

    def save_decision(self, decision):
        with self._lock, self._conn:
            self._conn.execute(
                """INSERT INTO decisions
                   (decision_id, dish_id, venue_id, mode, created_at, client_id)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(decision_id) DO UPDATE SET
                     dish_id=excluded.dish_id, venue_id=excluded.venue_id,
                     mode=excluded.mode, created_at=excluded.created_at,
                     client_id=excluded.client_id""",
                (decision.decision_id, decision.dish_id, decision.venue_id,
                 decision.mode.value, decision.created_at,
                 getattr(decision, "client_id", None)),
            )

    def list_decisions(self, *, since_ms=None, limit=None, client_id=None):
        sql = "SELECT * FROM decisions"
        params = []
        conditions = []
        if since_ms is not None:
            conditions.append("created_at >= ?")
            params.append(since_ms)
        if client_id is not None:
            conditions.append("client_id = ?")
            params.append(client_id)
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY created_at DESC, rowid DESC"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [self._decision(row) for row in rows]

    def save_vote_room(self, room):
        with self._lock, self._conn:
            self._save_vote_room_in_transaction(room)

    def _save_vote_room_in_transaction(self, room):
        options = self._json([
            {"option_id": option.option_id, "label": option.label}
            for option in room.options
        ])
        self._conn.execute(
            """INSERT INTO vote_rooms
               (code, title, options, creator, created_at, closes_at, status)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(code) DO UPDATE SET
                 title=excluded.title, options=excluded.options,
                 creator=excluded.creator, created_at=excluded.created_at,
                 closes_at=excluded.closes_at, status=excluded.status""",
            (room.code, room.title, options, room.creator, room.created_at,
             room.closes_at, room.status.value),
        )

    def get_vote_room(self, code):
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM vote_rooms WHERE code = ?", (code,)
            ).fetchone()
        return self._vote_room(row) if row is not None else None

    def list_vote_rooms(self, limit=50):
        with self._lock:
            rows = self._conn.execute(
                """SELECT * FROM vote_rooms
                   ORDER BY created_at DESC, rowid DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [self._vote_room(row) for row in rows]

    def save_ballot(self, ballot):
        with self._lock, self._conn:
            self._conn.execute(
                """INSERT INTO vote_ballots
                   (room_code, voter_token, option_id, created_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(room_code, voter_token) DO UPDATE SET
                     option_id=excluded.option_id, created_at=excluded.created_at""",
                (ballot.room_code, ballot.voter_token, ballot.option_id,
                 ballot.created_at),
            )

    def list_ballots(self, room_code):
        with self._lock:
            rows = self._conn.execute(
                """SELECT * FROM vote_ballots WHERE room_code = ?
                   ORDER BY created_at, voter_token""",
                (room_code,),
            ).fetchall()
        return [self._ballot(row) for row in rows]

    def get_vote_resolution(self, code):
        from campus_eats.decision.interfaces import VoteResolution

        with self._lock:
            row = self._conn.execute(
                """SELECT * FROM vote_resolutions WHERE room_code = ?
                   ORDER BY at DESC, resolution_id DESC LIMIT 1""",
                (code,),
            ).fetchone()
        if row is None:
            return None
        return VoteResolution(row["method"], row["operator"], row["at"],
                              row["decided_option_id"], row["new_room_code"])

    def save_vote_resolution(self, room, resolution, *, new_room=None):
        """原房间、新房间和处理记录必须全部成功或全部回滚。"""
        with self._lock, self._conn:
            if new_room is not None:
                self._save_vote_room_in_transaction(new_room)
            self._save_vote_room_in_transaction(room)
            self._conn.execute(
                """INSERT INTO vote_resolutions
                   (room_code, method, operator, at, decided_option_id, new_room_code)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (room.code, resolution.method, resolution.operator, resolution.at,
                 resolution.decided_option_id, resolution.new_room_code),
            )
