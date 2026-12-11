"""端到端集成测试。负责人：B（技术负责人）。

[reference] 参考实现全流程；
[real]      全组正式实现 —— 最终演示前必须全绿。
"""
from __future__ import annotations

from campus_eats.model import DecisionFilters, MealPeriod
from campus_eats.web.api import create_app
from campus_eats.wiring import build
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
