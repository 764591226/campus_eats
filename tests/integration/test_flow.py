"""端到端集成测试。负责人：B（技术负责人）。

[reference] 参考实现全流程；
[real]      全组正式实现 —— 最终演示前必须全绿。
"""
from __future__ import annotations

import sys
from dataclasses import replace

import pytest
from flask import Flask

import run
from campus_eats.model import DecisionFilters, DishSource, MealPeriod, demo_seed
from campus_eats.web.api import create_app
from campus_eats.wiring import COMPONENTS, build
from tests.helpers import options

ALL_REAL = True
OWNER = "B 技术负责人（集成）"


def test_full_flow(system):
    # 1. 抽签
    result = system.decision.decide(
        DecisionFilters(campus_id="nh", meal_period=MealPeriod.LUNCH))
    dish_id = result.winner.dish.id
    assert result.winner.campus.id == "nh"

    # 2. 评价这道菜
    review = system.reviews.add_review(dish_id, 5, "集成测试好吃", "集成同学")
    assert review.dish_id == dish_id
    assert system.reviews.summary(dish_id).count >= 1

    # 3. 发起投票并投票
    room = system.vote.create_room(
        "周五聚餐", options(("a", "一食堂"), ("b", "二食堂")),
        30 * 60_000, "集成同学")
    state = system.vote.cast_vote(room.code, "integration-token", "a")
    assert state.total_votes == 1
    assert state.winners == ("a",)

    # 4. 看板
    system.clock.advance(1)
    summary = system.stats.summary()
    assert summary.decision_count >= 1
    assert summary.vote_room_count == 1
    assert summary.ballot_count == 1
    assert summary.review_count >= 1
    assert any(row.dish_id == dish_id for row in summary.top_dishes)


def test_b_services_integrate_with_existing_http_api(clock):
    system = build({"decision", "vote"}, clock=clock)
    client = create_app(system).test_client()

    draw = client.post("/api/decisions", json={"filters": {"campus_id": "nh"}})
    assert draw.status_code == 201
    dish_id = draw.json["decision"]["dish_id"]
    assert draw.json["decision"]["client_id"] is None
    history = client.get("/api/decisions")
    assert history.status_code == 200
    assert history.json[0]["decision"]["dish_id"] == dish_id

    room = client.post("/api/votes", json={
        "title": "周五聚餐",
        "creator": "集成同学",
        "options": [{"option_id": "a", "label": "一食堂"},
                    {"option_id": "b", "label": "二食堂"}],
    })
    assert room.status_code == 201
    vote_url = f"/api/votes/{room.json['code']}"
    ballot = client.post(f"{vote_url}/ballots",
                         json={"voter_token": "integration-token", "option_id": "a"})
    assert ballot.status_code == 200
    assert ballot.json["winners"] == ["a"]
    closed = client.post(f"{vote_url}/close", json={"operator": "集成同学"})
    assert closed.status_code == 200
    assert closed.json["room"]["status"] == "CLOSED"

    clock.advance(1)
    summary = client.get("/api/admin/summary")
    assert summary.status_code == 200
    assert summary.json["decision_count"] == 1
    assert summary.json["vote_room_count"] == 1
    assert summary.json["ballot_count"] == 1


def test_build_without_demo_data_preserves_imported_records(tmp_path):
    db_path = str(tmp_path / "survey.db")
    system = build(COMPONENTS, db_path=db_path, seed_demo=False)
    assert [campus.id for campus in system.repo.list_campuses()] == ["ms", "nh"]
    assert system.repo.list_venues() == []
    assert system.repo.list_dishes() == []
    assert system.repo.list_reviews() == []

    venue = replace(demo_seed.VENUES[0], id="ms_survey_window")
    dish = replace(demo_seed.DISHES[0], id="ms_survey_dish", venue_id=venue.id,
                   source=DishSource.SURVEY)
    system.repo.save_venue(venue)
    system.repo.save_dish(dish)
    restarted = build(COMPONENTS, db_path=db_path, seed_demo=False)
    client = create_app(restarted).test_client()
    assert [item["id"] for item in client.get("/api/dishes").json] == [dish.id]
    assert restarted.repo.list_dishes() == [dish]
    draw = client.post("/api/decisions", json={"filters": {"campus_id": "ms"}})
    assert draw.status_code == 201
    assert draw.json["winner"]["dish"]["source"] == "SURVEY"


@pytest.mark.parametrize("mode", ["", "decision,vote", "repository", "all"])
def test_cli_startup_chooses_the_documented_data_mode(mode, tmp_path, monkeypatch, capsys):
    db_path = str(tmp_path / "new survey.db")
    argv = ["run.py", "--db", db_path]
    if mode:
        argv += ["--real", mode]
    monkeypatch.setattr(sys, "argv", argv)

    def verify_startup(app, **kwargs):
        client = app.test_client()
        dishes = client.get("/api/dishes").json
        if mode == "all":
            assert dishes == []
            decision = client.post("/api/decisions", json={"filters": {"campus_id": "ms"}})
            assert decision.status_code == 409
            assert "导入调研 CSV" in decision.json["error"]["message"]
        else:
            assert {dish["source"] for dish in dishes} == {"DEMO", "TAKEOUT"}

    monkeypatch.setattr(Flask, "run", verify_startup)
    run.main()
    stdout = capsys.readouterr().out
    if mode == "all":
        for survey_path in (
            "surveys/ms-west-canteen-2026-12.csv",
            "surveys/马房山东院临桂苑-固定价导入.csv",
            "surveys/马房山东院莘子苑-固定价导入.csv",
        ):
            assert (run.ROOT / survey_path).is_file()
            assert f'python tools/import_survey.py "{survey_path}" --db "{db_path}"' in stdout
    else:
        assert "tools/import_survey.py" not in stdout
