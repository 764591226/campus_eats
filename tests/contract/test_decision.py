"""DecisionService 契约测试。负责人：B（技术负责人，兼后端开发）。"""
from __future__ import annotations

from dataclasses import replace

import pytest

from campus_eats.model import (CampusError, DecisionFilters, DecisionMode,
                               DishCategory, ErrorCode, MealPeriod)

COMPONENT = "decision"

SINGLE_MILK_TEA = DecisionFilters(campus_id="nh", venue_ids=("nh_takeout",),
                                  categories=(DishCategory.DRINK,))


def test_candidates_respect_filters(system):
    options = system.decision.candidates(DecisionFilters(campus_id="nh"))
    assert options
    assert all(o.venue.campus_id == "nh" and o.campus.id == "nh" for o in options)


def test_candidates_respect_price_and_tags(system):
    cheap = system.decision.candidates(DecisionFilters(max_price_fen=1000))
    assert cheap and all(o.dish.price_fen <= 1000 for o in cheap)

    no_spicy = system.decision.candidates(DecisionFilters(exclude_tags=("辣",)))
    assert no_spicy
    assert all("辣" not in o.dish.tags for o in no_spicy)

    veggie = system.decision.candidates(DecisionFilters(include_tags=("素",)))
    assert veggie and all({"素"} <= set(o.dish.tags) for o in veggie)


def test_candidates_respect_meal_period(system):
    options = system.decision.candidates(
        DecisionFilters(campus_id="nh", meal_period=MealPeriod.BREAKFAST))
    assert {o.venue.id for o in options} == {"nh_main"}


def test_no_candidate(system):
    with pytest.raises(CampusError) as exc:
        system.decision.candidates(DecisionFilters(include_tags=("不存在的标签",)))
    assert exc.value.code == ErrorCode.NO_CANDIDATE


def test_decide_and_history(system):
    filters = DecisionFilters(campus_id="ms")
    candidates = system.decision.candidates(filters)
    result = system.decision.decide(filters)

    assert result.winner in candidates
    assert result.decision.dish_id == result.winner.dish.id
    assert result.decision.venue_id == result.winner.venue.id
    assert len(result.alternatives) == 2
    assert len({o.dish.id for o in result.alternatives}) == 2
    assert result.winner.dish.id not in {o.dish.id for o in result.alternatives}
    assert result.reason

    history = system.decision.history(limit=10)
    assert history[0].decision.decision_id == result.decision.decision_id
    assert history[0].dish.name == result.winner.dish.name


def test_fallback_when_everything_is_recent(system, impl):
    first = system.decision.decide(SINGLE_MILK_TEA)
    assert first.winner.dish.id == "nh_takeout_milk_tea"

    for _ in range(2):
        again = system.decision.decide(SINGLE_MILK_TEA)
        assert again.winner.dish.id == "nh_takeout_milk_tea"
        if impl == "reference":
            assert "最近都吃过了" in again.reason
        else:
            assert "最近都抽到过" in again.reason
            assert "全站抽签记录" in again.reason


def test_exclude_recent_can_be_turned_off(system):
    system.decision.decide(SINGLE_MILK_TEA)
    options = system.decision.candidates(
        DecisionFilters(campus_id="nh", venue_ids=("nh_takeout",),
                        categories=(DishCategory.DRINK,), exclude_recent=False))
    assert len(options) == 1 and options[0].recent is True


def test_exclude_specific_dish(system):
    filters = DecisionFilters(campus_id="nh", venue_ids=("nh_takeout",),
                              categories=(DishCategory.DRINK,),
                              exclude_dish_ids=("nh_takeout_milk_tea",))
    with pytest.raises(CampusError) as exc:
        system.decision.decide(filters)
    assert exc.value.code == ErrorCode.NO_CANDIDATE


def test_mode_is_persisted(system):
    filters = DecisionFilters(campus_id="ms", venue_ids=("ms_west",))
    result = system.decision.decide(filters, mode=DecisionMode.LOTTERY)
    assert result.decision.mode == DecisionMode.LOTTERY
    assert system.decision.history(limit=1)[0].decision.mode == DecisionMode.LOTTERY


def test_history_limit_validation(system):
    with pytest.raises(CampusError) as exc:
        system.decision.history(limit=0)
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_unknown_campus(system):
    with pytest.raises(CampusError) as exc:
        system.decision.candidates(DecisionFilters(campus_id="nope"))
    assert exc.value.code == ErrorCode.INVALID_FILTER


@pytest.mark.parametrize("impl", ["real"])
def test_history_and_recent_are_scoped_by_client(system):
    client_a, client_b = "client-aaaa", "client-bbbb"
    first = system.decision.decide(SINGLE_MILK_TEA, client_id=client_a)
    assert first.decision.client_id == client_a
    assert system.decision.history(client_id=client_b) == []
    assert system.decision.candidates(SINGLE_MILK_TEA, client_id=client_a)[0].recent
    assert not system.decision.candidates(SINGLE_MILK_TEA, client_id=client_b)[0].recent
    assert system.decision.candidates(SINGLE_MILK_TEA)[0].recent

    system.clock.advance(1)
    second = system.decision.decide(SINGLE_MILK_TEA, client_id=client_b)
    assert [e.decision for e in system.decision.history(client_id=client_a)] == [
        first.decision]
    assert [e.decision for e in system.decision.history(limit=1, client_id=client_b)] == [
        second.decision]
    assert [e.decision for e in system.decision.history()] == [
        second.decision, first.decision]


@pytest.mark.parametrize("impl", ["real"])
def test_uniform_draw_uses_equal_weights_for_winner_and_alternatives(system, monkeypatch):
    filters = replace(DecisionFilters(campus_id="ms"), recent_days=0)
    decision = system.decision
    calls = []
    original_list_decisions = system.repo.list_decisions

    def list_decisions(**kwargs):
        if kwargs.get("since_ms") == system.clock.now_ms() - 30 * 86_400_000:
            pytest.fail("纯随机不应读取 30 天热度")
        return original_list_decisions(**kwargs)

    def pick(population, weights=None, *, k=1):
        calls.append((len(population), weights))
        return [population[0]]

    monkeypatch.setattr(system.repo, "list_decisions", list_decisions)
    monkeypatch.setattr(decision.rng, "choices", pick)
    result = decision.decide(filters, weight_mode="UNIFORM")
    assert len(calls) == 3
    assert all(weights is None or len(set(weights)) == 1 for _, weights in calls)
    assert [count for count, _ in calls] == list(range(calls[0][0], calls[0][0] - 3, -1))
    assert "本次为纯随机，未使用评分 / 热度" in result.reason


@pytest.mark.parametrize("impl", ["real"])
def test_invalid_client_id_and_weight_mode(system):
    with pytest.raises(CampusError) as short_id:
        system.decision.history(client_id="short")
    assert short_id.value.code == ErrorCode.INVALID_ARGUMENT
    with pytest.raises(CampusError) as bad_mode:
        system.decision.decide(SINGLE_MILK_TEA, weight_mode="OTHER")
    assert bad_mode.value.code == ErrorCode.INVALID_ARGUMENT


@pytest.mark.parametrize("impl", ["real"])
def test_latest_draw_appears_first_when_draw_times_match(system):
    first = system.decision.decide(SINGLE_MILK_TEA)
    second = system.decision.decide(SINGLE_MILK_TEA)
    assert [e.decision for e in system.decision.history()] == [
        second.decision, first.decision]
