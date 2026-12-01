"""VoteService 契约测试。负责人：B（技术负责人，兼后端开发）。"""
from __future__ import annotations

import pytest

from campus_eats.decision.decision_service import VoteServiceImpl
from campus_eats.model import CampusError, ErrorCode, VoteOption, VoteStatus
from tests.helpers import options

COMPONENT = "vote"
MINUTE = 60_000


def make_room(system, closes_in_ms=30 * MINUTE):
    return system.vote.create_room(
        "周五聚餐去哪", options(("a", "一食堂"), ("b", "二食堂"), ("c", "外卖")),
        closes_in_ms, "发起人")


def test_create_and_get_room(system):
    room = make_room(system)
    assert len(room.code) == 6
    assert room.status == VoteStatus.OPEN
    state = system.vote.get_room(room.code)
    assert state.total_votes == 0
    assert state.winners == () and state.tie is False
    assert [t.count for t in state.tallies] == [0, 0, 0]
    assert [t.label for t in state.tallies] == ["一食堂", "二食堂", "外卖"]


def test_cast_vote_and_change_vote(system):
    room = make_room(system)
    first = system.vote.cast_vote(room.code, "token-aaaa", "a")
    assert first.total_votes == 1
    assert first.tallies[0].count == 1

    changed = system.vote.cast_vote(room.code, "token-aaaa", "b")
    assert changed.total_votes == 1
    assert changed.tallies[0].count == 0
    assert changed.tallies[1].count == 1


def test_tie(system):
    room = make_room(system)
    system.vote.cast_vote(room.code, "token-aaaa", "a")
    state = system.vote.cast_vote(room.code, "token-bbbb", "b")
    assert state.total_votes == 2
    assert state.tie is True
    assert set(state.winners) == {"a", "b"}


def test_manual_close(system):
    room = make_room(system)
    state = system.vote.close_room(room.code, "管理员")
    assert state.room.status == VoteStatus.CLOSED
    with pytest.raises(CampusError) as exc:
        system.vote.cast_vote(room.code, "token-aaaa", "a")
    assert exc.value.code == ErrorCode.INVALID_STATE
    with pytest.raises(CampusError) as exc:
        system.vote.close_room(room.code, "管理员")
    assert exc.value.code == ErrorCode.INVALID_STATE


def test_auto_close(system):
    room = make_room(system, closes_in_ms=MINUTE)
    system.clock.advance(MINUTE)
    state = system.vote.get_room(room.code)
    assert state.room.status == VoteStatus.CLOSED
    with pytest.raises(CampusError) as exc:
        system.vote.cast_vote(room.code, "token-aaaa", "a")
    assert exc.value.code == ErrorCode.INVALID_STATE


def test_validation(system):
    cases = [
        ("", options(("a", "A"), ("b", "B")), 1000, "发起人"),
        ("标题", options(("a", "A")), 1000, "发起人"),
        ("标题", options(("a", "A"), ("a", "B")), 1000, "发起人"),
        ("标题", options(("a", "A"), ("b", "B")), 0, "发起人"),
        ("标题", options(("a", "A"), ("b", "B")), 8 * 24 * 60 * MINUTE, "发起人"),
        ("标题", options(("a", "A"), ("b", "B")), 1000, ""),
    ]
    for title, opts, closes, creator in cases:
        with pytest.raises(CampusError) as exc:
            system.vote.create_room(title, opts, closes, creator)
        assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_invalid_token_and_option(system):
    room = make_room(system)
    with pytest.raises(CampusError) as exc:
        system.vote.cast_vote(room.code, "short", "a")
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT
    with pytest.raises(CampusError) as exc:
        system.vote.cast_vote(room.code, "token-aaaa", "nope")
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_unknown_room(system):
    with pytest.raises(CampusError) as exc:
        system.vote.get_room("NOPE22")
    assert exc.value.code == ErrorCode.NOT_FOUND


def test_list_rooms(system):
    room = make_room(system)
    rooms = system.vote.list_rooms(limit=5)
    assert [r.code for r in rooms] == [room.code]


def make_tie(system):
    room = make_room(system)
    system.vote.cast_vote(room.code, "token-aaaa", "a")
    system.vote.cast_vote(room.code, "token-bbbb", "b")
    return room


@pytest.mark.parametrize("impl", ["real"])
def test_extend_keeps_ballots_and_can_open_a_room_after_expiry(system):
    room = make_tie(system)
    system.clock.advance(room.closes_at - system.clock.now_ms())
    extended = system.vote.extend_room(room.code, "发起人", 10)
    assert extended.room.status == VoteStatus.OPEN
    assert extended.room.closes_at == room.closes_at + 10 * MINUTE
    assert extended.total_votes == 2
    assert extended.resolution.method == "EXTEND"
    assert extended.resolution.operator == "发起人"
    assert extended.resolution.at == system.clock.now_ms()
    changed = system.vote.cast_vote(room.code, "token-bbbb", "a")
    assert changed.total_votes == 2 and changed.winners == ("a",)


@pytest.mark.parametrize("impl", ["real"])
def test_extending_a_long_expired_room_gives_voters_the_full_window(system):
    room = make_tie(system)
    system.clock.advance(90 * MINUTE)
    extended = system.vote.extend_room(room.code, "发起人", 10)
    assert extended.room.closes_at == system.clock.now_ms() + 10 * MINUTE
    assert system.vote.get_room(room.code).room.status == VoteStatus.OPEN


@pytest.mark.parametrize("impl", ["real"])
def test_rematch_starts_empty_room_with_tied_options_and_records_link(system):
    room = make_tie(system)
    system.vote.close_room(room.code, "发起人")
    previous = system.vote.rematch(room.code, "发起人")
    assert previous.room.status == VoteStatus.CLOSED and previous.total_votes == 2
    assert previous.resolution.method == "REMATCH"
    assert previous.resolution.new_room_code != room.code
    fresh = VoteServiceImpl(system.repo, system.clock)
    assert fresh.get_room(room.code) == previous
    following = fresh.get_room(previous.resolution.new_room_code)
    assert following.room.status == VoteStatus.OPEN
    assert tuple(t.option_id for t in following.tallies) == ("a", "b")
    assert following.total_votes == 0


@pytest.mark.parametrize("impl", ["real"])
def test_random_tiebreak_records_result_and_rejects_repeat_without_changing_votes(system):
    room = make_tie(system)
    closed = system.vote.close_room(room.code, "发起人")
    result = system.vote.tiebreak(room.code, "发起人", method="RANDOM")
    assert result.tallies == closed.tallies and result.total_votes == closed.total_votes
    assert result.winners == closed.winners and result.tie
    assert result.resolution.method == "RANDOM"
    assert result.resolution.decided_option_id in closed.winners
    fresh = VoteServiceImpl(system.repo, system.clock)
    assert fresh.get_room(room.code) == result
    with pytest.raises(CampusError) as exc:
        fresh.rematch(room.code, "发起人")
    assert exc.value.code == ErrorCode.INVALID_STATE


@pytest.mark.parametrize("impl", ["real"])
def test_tie_actions_require_closed_tie_and_valid_arguments(system):
    room = make_tie(system)
    with pytest.raises(CampusError) as still_open:
        system.vote.tiebreak(room.code, "发起人")
    assert still_open.value.code == ErrorCode.INVALID_STATE

    system.vote.close_room(room.code, "发起人")
    with pytest.raises(CampusError) as bad_duration:
        system.vote.extend_room(room.code, "发起人", 3)
    assert bad_duration.value.code == ErrorCode.INVALID_ARGUMENT
    with pytest.raises(CampusError) as missing_operator:
        system.vote.rematch(room.code, " ")
    assert missing_operator.value.code == ErrorCode.INVALID_ARGUMENT

    empty = make_room(system)
    system.vote.close_room(empty.code, "发起人")
    with pytest.raises(CampusError) as no_tie:
        system.vote.rematch(empty.code, "发起人")
    assert no_tie.value.code == ErrorCode.INVALID_STATE
