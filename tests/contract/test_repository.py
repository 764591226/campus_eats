"""Repository 契约测试。负责人：C（后端 / 数据结构）。

参考实现（内存）和正式实现（SQLite）都要通过；正式实现从 NotImplementedError 开始。
"""
from __future__ import annotations

import random
import sqlite3
from dataclasses import replace

import pytest

from campus_eats.decision.interfaces import ClientDecision, VoteResolution
from campus_eats.model import (
    Decision,
    DecisionMode,
    Dish,
    DishCategory,
    VoteBallot,
    VoteOption,
    VoteRoom,
    VoteStatus,
    seed,
)
from campus_eats.model.repository import SqliteRepository
from campus_eats.wiring import build

COMPONENT = "repository"
FULL_STACK = {"repository", "catalog", "reviews", "decision", "vote", "stats"}


def test_seed_catalog(system):
    repo = system.repo
    assert [c.id for c in repo.list_campuses()] == ["ms", "nh"]
    assert len(repo.list_venues()) == 4
    assert len(repo.list_venues(campus_id="nh")) == 2
    assert len(repo.list_dishes()) == 12
    assert repo.get_dish("ms_east_tomato_egg").name == "番茄炒蛋盖饭"
    assert repo.get_dish("no_such_dish") is None


@pytest.mark.parametrize("impl", ["real"])
def test_initialize_can_create_empty_schema_without_demo_data(tmp_path, impl):
    """正式运行可只建表，或只写基础校区，不应隐式写 DEMO / TAKEOUT。"""
    empty = SqliteRepository(str(tmp_path / "empty.db"))
    empty.initialize()
    assert empty.list_campuses() == []
    assert empty.list_venues() == []
    assert empty.list_dishes() == []
    tables = {
        row["name"]
        for row in empty._conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    assert {"campuses", "venues", "dishes", "reviews", "decisions"} <= tables
    indexes = empty._conn.execute("PRAGMA index_list(decisions)").fetchall()
    assert "idx_decisions_client_time" in {row["name"] for row in indexes}

    base_only = SqliteRepository(str(tmp_path / "base-only.db"))
    base_only.initialize(campuses=seed.CAMPUSES)
    assert [campus.id for campus in base_only.list_campuses()] == ["ms", "nh"]
    assert base_only.list_venues() == []
    assert base_only.list_dishes() == []
    assert base_only.list_reviews() == []

    # 已初始化的正式库不能在后续调用中被演示夹具污染。
    base_only.initialize(seed.CAMPUSES, seed.VENUES, seed.DISHES, seed.REVIEWS)
    assert base_only.list_venues() == []
    assert base_only.list_dishes() == []


def test_save_and_get_dish(system):
    repo = system.repo
    dish = Dish("tmp_dish", "nh_main", "临时菜", DishCategory.RICE, 1111,
                ("测试",), "只在测试里存在")
    repo.save_dish(dish)
    assert repo.get_dish("tmp_dish") == dish
    assert repo.get_dish("tmp_dish") in repo.list_dishes(venue_id="nh_main")


def test_reviews_are_newest_first(system):
    repo = system.repo
    first = repo.list_reviews(dish_id="ms_east_tomato_egg")
    assert len(first) == 1 and first[0].review_id == 1
    newer = repo.add_review("ms_east_tomato_egg", 3, "一般", "测试同学", 1_762_000_999_000)
    assert newer.review_id > 1
    rows = repo.list_reviews(dish_id="ms_east_tomato_egg")
    assert next(r.review_id for r in rows) == newer.review_id
    assert len(repo.list_reviews(dish_id="ms_east_tomato_egg", limit=1)) == 1
    assert repo.get_review(newer.review_id) == newer
    repo.delete_review(newer.review_id)
    assert repo.get_review(newer.review_id) is None


def test_review_equal_roundtrip(system):
    repo = system.repo
    review = repo.add_review("nh_main_sour_noodle", 4, "酸辣够劲", "回锅同学",
                             1_762_000_888_000)
    assert repo.get_review(review.review_id) == review


def test_decisions_are_newest_first(system):
    repo = system.repo
    repo.save_decision(Decision("D1", "nh_main_sour_noodle", "nh_main",
                                DecisionMode.WHEEL, 1000))
    repo.save_decision(Decision("D2", "ms_east_tomato_egg", "ms_east",
                                DecisionMode.LOTTERY, 2000))
    rows = repo.list_decisions()
    assert [d.decision_id for d in rows] == ["D2", "D1"]
    assert [d.decision_id for d in repo.list_decisions(since_ms=1500)] == ["D2"]
    assert len(repo.list_decisions(limit=1)) == 1


def test_vote_room_and_ballot_upsert(system):
    repo = system.repo
    room = VoteRoom("ABC234", "聚餐", (VoteOption("a", "一食堂"),
                                       VoteOption("b", "二食堂")),
                    "发起人", 1000, 2000, VoteStatus.OPEN)
    repo.save_vote_room(room)
    assert repo.get_vote_room("ABC234") == room
    assert repo.get_vote_room("NOPE") is None
    repo.save_ballot(VoteBallot("ABC234", "token-aaaa", "a", 1100))
    repo.save_ballot(VoteBallot("ABC234", "token-aaaa", "b", 1200))
    ballots = repo.list_ballots("ABC234")
    assert len(ballots) == 1
    assert ballots[0].option_id == "b"
    assert repo.list_vote_rooms() == [room]


def test_data_survives_restart(tmp_path, clock):
    """正式实现专用：同一个 SQLite 文件重新 build 后数据还在。"""
    db = str(tmp_path / "persist.db")
    first = build({"repository"}, db_path=db, clock=clock)
    first.repo.save_dish(Dish("persist_dish", "ms_east", "持久菜",
                              DishCategory.OTHER, 500))
    first.repo.add_review("persist_dish", 5, "重启后还在", "持久同学", clock.now_ms())
    second = build({"repository"}, db_path=db, clock=clock)
    assert second.repo.get_dish("persist_dish").name == "持久菜"
    assert second.repo.list_reviews(dish_id="persist_dish")[0].rating == 5


def test_client_decisions_are_isolated_and_survive_restart(tmp_path, clock):
    db = str(tmp_path / "client-decisions.db")
    first = build({"repository"}, db_path=db, clock=clock)
    client_a = "client-aaaaaaaa"
    client_b = "client-bbbbbbbb"
    decision_a = ClientDecision("DA", "nh_main_sour_noodle", "nh_main",
                                DecisionMode.WHEEL, 1000, client_a)
    decision_b = ClientDecision("DB", "ms_east_tomato_egg", "ms_east",
                                DecisionMode.LOTTERY, 2000, client_b)
    first.repo.save_decision(decision_a)
    first.repo.save_decision(decision_b)

    second = build({"repository"}, db_path=db, clock=clock)
    assert second.repo.list_decisions(client_id=client_a) == [decision_a]
    assert second.repo.list_decisions(client_id=client_b) == [decision_b]
    assert second.repo.list_decisions() == [decision_b, decision_a]


def test_existing_database_migrates_client_id_before_seed_shortcut(tmp_path, clock):
    db = tmp_path / "legacy.db"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TABLE campuses (id TEXT PRIMARY KEY, name TEXT NOT NULL, aliases TEXT NOT NULL)"
        )
        conn.execute("INSERT INTO campuses VALUES ('legacy', '旧校区', '[]')")
        conn.execute(
            """CREATE TABLE decisions (
                   decision_id TEXT PRIMARY KEY,
                   dish_id TEXT NOT NULL,
                   venue_id TEXT NOT NULL,
                   mode TEXT NOT NULL,
                   created_at INTEGER NOT NULL
               )"""
        )
        conn.execute(
            "INSERT INTO decisions VALUES ('OLD1', 'dish', 'venue', 'WHEEL', 1234)"
        )

    system = build({"repository"}, db_path=str(db), clock=clock)
    migrated = system.repo.list_decisions()
    assert len(migrated) == 1 and migrated[0].client_id is None
    columns = system.repo._conn.execute("PRAGMA table_info(decisions)").fetchall()
    indexes = system.repo._conn.execute("PRAGMA index_list(decisions)").fetchall()
    assert "client_id" in {row["name"] for row in columns}
    assert "idx_decisions_client_time" in {row["name"] for row in indexes}


@pytest.mark.parametrize("impl", ["real"])
def test_vote_resolution_transaction_rolls_back_on_failure(system):
    room = VoteRoom("ROLL22", "回滚测试", (VoteOption("a", "A"), VoteOption("b", "B")),
                    "发起人", 1000, 2000, VoteStatus.OPEN)
    system.repo.save_vote_room(room)
    closed = replace(room, status=VoteStatus.CLOSED)
    invalid = VoteResolution("REMATCH", "发起人", 2000, new_room_code="NOPE22")

    with pytest.raises(sqlite3.IntegrityError):
        system.repo.save_vote_resolution(closed, invalid)

    assert system.repo.get_vote_room(room.code) == room
    assert system.repo.get_vote_resolution(room.code) is None


def _closed_tie(system, title):
    room = system.vote.create_room(
        title, (VoteOption("a", "一食堂"), VoteOption("b", "二食堂")),
        60_000, "发起人")
    system.vote.cast_vote(room.code, "token-aaaa", "a")
    system.vote.cast_vote(room.code, "token-bbbb", "b")
    system.vote.close_room(room.code, "发起人")
    return room


def test_vote_resolutions_survive_full_sqlite_restart(tmp_path, clock):
    db = str(tmp_path / "vote-resolutions.db")
    first = build(FULL_STACK, db_path=db, clock=clock, rng=random.Random(1234))

    extended_room = _closed_tie(first, "延长")
    extended = first.vote.extend_room(extended_room.code, "发起人", 10)

    rematched_room = _closed_tie(first, "重投")
    rematched = first.vote.rematch(rematched_room.code, "发起人")

    decided_room = _closed_tie(first, "随机裁决")
    decided = first.vote.tiebreak(decided_room.code, "发起人")

    second = build(FULL_STACK, db_path=db, clock=clock, rng=random.Random(1234))
    assert second.vote.get_room(extended_room.code) == extended
    assert second.vote.get_room(rematched_room.code) == rematched
    assert second.vote.get_room(rematched.resolution.new_room_code).total_votes == 0
    assert second.vote.get_room(decided_room.code) == decided


def test_missing_campus_is_none(system):
    assert system.repo.get_campus("nope") is None
    assert system.repo.get_venue("nope") is None


def test_get_missing_review_is_none(system):
    assert system.repo.get_review(99999) is None
