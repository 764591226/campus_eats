"""HTTP 接口测试。负责人：A（项目 / 产品负责人）。

v0.1 用例用参考实现，v0.3 用例用正式服务；另有一条全正式实现（SQLite）冒烟。
验证 URL、请求 / 响应 JSON、错误映射；界面交互见 docs/09 §3。
"""
from __future__ import annotations

import random

import pytest

from campus_eats.web.api import create_app
from campus_eats.wiring import COMPONENTS, build

OWNER = "A 项目/产品"


@pytest.fixture
def client(ref_system):
    app = create_app(ref_system)
    app.testing = True
    return app.test_client()


@pytest.fixture
def v03_client(clock):
    """v0.3 接口用 B 的正式服务 + 内存仓库，不依赖 C 的 SqliteRepository。"""
    system = build({"decision", "vote"}, clock=clock, rng=random.Random(1234))
    app = create_app(system)
    app.testing = True
    return app.test_client()


@pytest.fixture
def real_client(clock):
    """全正式实现（C 的 SQLite + B 的服务），验证 HTTP 层与最终装配的兼容性。"""
    system = build(set(COMPONENTS), db_path=":memory:", clock=clock,
                   rng=random.Random(1234))
    app = create_app(system)
    app.testing = True
    return app.test_client()


def error_code(resp):
    return resp.get_json()["error"]["code"]


def test_meta(client):
    data = client.get("/api/meta").get_json()
    assert [c["id"] for c in data["campuses"]] == ["ms", "nh"]
    assert "辣" in data["tags"]
    assert "WHEEL" in [m for m in ("WHEEL", "LOTTERY")]
    assert data["meal_periods"] == ["BREAKFAST", "LUNCH", "DINNER", "LATE_NIGHT"]


def test_venues_and_filters(client):
    data = client.get("/api/venues?campus_id=nh").get_json()
    assert len(data) == 2
    data = client.get("/api/venues?kinds=TAKEOUT").get_json()
    assert [v["id"] for v in data] == ["nh_takeout"]
    data = client.get("/api/venues?meal_period=BREAKFAST").get_json()
    assert [v["id"] for v in data] == ["ms_east", "nh_main"]


def test_dishes_and_detail(client):
    data = client.get("/api/dishes?q=辣").get_json()
    assert data and all(any("辣" in tag for tag in d["tags"]) for d in data)
    detail = client.get("/api/dishes/ms_east_tomato_egg").get_json()
    assert detail["dish"]["name"] == "番茄炒蛋盖饭"
    assert detail["rating"]["count"] == 1
    assert detail["venue"]["name"] == "东院食堂"
    assert client.get("/api/dishes/nope").status_code == 404


def test_decide(client):
    resp = client.post("/api/decisions", json={
        "filters": {"campus_id": "nh", "categories": ["DRINK"]},
        "mode": "WHEEL",
    })
    assert resp.status_code == 201
    data = resp.get_json()
    assert data["winner"]["dish"]["id"] == "nh_takeout_milk_tea"
    assert data["decision"]["mode"] == "WHEEL"
    assert data["reason"]
    history = client.get("/api/decisions?limit=5").get_json()
    assert history[0]["decision"]["decision_id"] == data["decision"]["decision_id"]


def test_decide_errors(client):
    resp = client.post("/api/decisions", json={"filters": {"campus_id": "nope"}})
    assert resp.status_code == 400
    assert error_code(resp) == "INVALID_FILTER"
    resp = client.post("/api/decisions", json={"filters": {"include_tags": ["没有"]}})
    assert resp.status_code == 409
    assert error_code(resp) == "NO_CANDIDATE"
    resp = client.post("/api/decisions", json={"filters": {}, "mode": "NOPE"})
    assert resp.status_code == 400


def test_reviews_endpoint(client):
    resp = client.post("/api/reviews", json={
        "dish_id": "nh_takeout_milk_tea", "rating": 5, "comment": "三分糖好喝",
        "author": "接口测试同学",
    })
    assert resp.status_code == 201
    review = resp.get_json()
    assert review["rating"] == 5
    rating = client.get("/api/dishes/nh_takeout_milk_tea/rating").get_json()
    assert rating["count"] == 1 and rating["average"] == 5.0
    again = client.post("/api/reviews", json={
        "dish_id": "nh_takeout_milk_tea", "rating": 4, "author": "接口测试同学"})
    assert again.status_code == 429
    assert error_code(again) == "RATE_LIMITED"


def test_vote_flow(client):
    resp = client.post("/api/votes", json={
        "title": "周五聚餐",
        "options": [{"option_id": "a", "label": "一食堂"},
                    {"option_id": "b", "label": "二食堂"}],
        "minutes": 30, "creator": "接口测试同学",
    })
    assert resp.status_code == 201
    code = resp.get_json()["code"]
    assert len(code) == 6

    state = client.get(f"/api/votes/{code}").get_json()
    assert state["total_votes"] == 0

    resp = client.post(f"/api/votes/{code}/ballots", json={
        "voter_token": "token-aaaa", "option_id": "a"})
    assert resp.get_json()["total_votes"] == 1

    resp = client.post(f"/api/votes/{code}/close", json={"operator": "接口测试同学"})
    assert resp.get_json()["room"]["status"] == "CLOSED"

    resp = client.post(f"/api/votes/{code}/ballots", json={
        "voter_token": "token-bbbb", "option_id": "b"})
    assert resp.status_code == 409
    assert client.get("/api/votes/ZZZZZZ").status_code == 404


def test_admin_endpoints(client):
    dish = {
        "id": "api_new_dish", "venue_id": "ms_east", "name": "接口新菜",
        "category": "RICE", "price_fen": 1234, "tags": ["测试"],
        "description": "管理后台新增", "source": "SURVEY",
    }
    resp = client.post("/api/admin/dishes", json=dish)
    assert resp.status_code == 201
    assert resp.get_json()["updated_at"] > 0

    resp = client.post("/api/admin/dishes/api_new_dish/availability",
                       json={"available": False, "operator": "管理员"})
    assert resp.get_json()["available"] is False
    public_ids = [d["id"] for d in client.get("/api/dishes?venue_id=ms_east").get_json()]
    assert "api_new_dish" not in public_ids
    all_ids = [d["id"] for d in client.get(
        "/api/dishes?venue_id=ms_east&include_unavailable=1").get_json()]
    assert "api_new_dish" in all_ids

    resp = client.post("/api/admin/venues", json={
        "id": "api_venue", "campus_id": "nh", "name": "接口窗口",
        "kind": "WINDOW", "location": "南湖·五楼",
        "open_periods": ["LUNCH"], "tags": ["测试"],
    })
    assert resp.status_code == 201

    summary = client.get("/api/admin/summary").get_json()
    assert summary["review_count"] == 5
    assert client.get("/api/admin/popular").status_code == 200


def test_admin_summary_filters(client, clock):
    resp = client.post("/api/decisions", json={
        "filters": {"campus_id": "nh", "categories": ["DRINK"]},
    })
    assert resp.status_code == 201

    nh = client.get("/api/admin/summary?campus_id=nh").get_json()
    assert nh["decision_count"] == 1
    ms = client.get("/api/admin/summary?campus_id=ms").get_json()
    assert ms["decision_count"] == 0
    future = clock.now_ms() + 1
    after = client.get(f"/api/admin/summary?since_ms={future}").get_json()
    assert after["decision_count"] == 0
    assert client.get("/api/admin/summary?campus_id=nope").status_code == 400


def test_admin_delete_review(client):
    resp = client.post("/api/reviews", json={
        "dish_id": "nh_main_sour_noodle", "rating": 3, "comment": "待删",
        "author": "待删同学"})
    review_id = resp.get_json()["review_id"]
    resp = client.post(f"/api/admin/reviews/{review_id}/delete",
                       json={"operator": "管理员"})
    assert resp.status_code == 200
    assert resp.get_json()["review_id"] == review_id
    assert client.post(f"/api/admin/reviews/{review_id}/delete",
                       json={"operator": "管理员"}).status_code == 404


def test_json_errors(client):
    assert client.get("/api/nope").status_code == 404
    assert client.post("/api/decisions", data="not json",
                       content_type="application/json").status_code == 400


def test_pages_are_served(client):
    for path in ("/", "/admin", "/vote/ABC234"):
        resp = client.get(path)
        assert resp.status_code == 200
        assert "text/html" in resp.content_type


# ---------------------------------------------------------------- v0.3

def _tied_room(client):
    """建一个已截止且 1:1 平票的房间，返回 (code, 关闭后的 JSON)。"""
    resp = client.post("/api/votes", json={
        "title": "平票测试",
        "options": [{"option_id": "a", "label": "一食堂"},
                    {"option_id": "b", "label": "二食堂"}],
        "minutes": 30, "creator": "发起人",
    })
    code = resp.get_json()["code"]
    client.post(f"/api/votes/{code}/ballots",
                json={"voter_token": "token-aaaa", "option_id": "a"})
    client.post(f"/api/votes/{code}/ballots",
                json={"voter_token": "token-bbbb", "option_id": "b"})
    closed = client.post(f"/api/votes/{code}/close",
                         json={"operator": "发起人"}).get_json()
    assert closed["tie"] is True and closed["total_votes"] == 2
    return code, closed


def test_decide_v03_client_scope_and_weight_mode(v03_client):
    resp = v03_client.post("/api/decisions", json={
        "client_id": "client-aaaa-0001",
        "weight_mode": "UNIFORM",
        "filters": {"campus_id": "nh"},
        "mode": "WHEEL",
    })
    assert resp.status_code == 201
    data = resp.get_json()
    assert data["decision"]["client_id"] == "client-aaaa-0001"
    assert "纯随机" in data["reason"]

    mine = v03_client.get("/api/decisions?client_id=client-aaaa-0001").get_json()
    assert [row["decision"]["decision_id"] for row in mine] == [
        data["decision"]["decision_id"]]
    assert v03_client.get(
        "/api/decisions?client_id=client-bbbb-0002").get_json() == []
    global_history = v03_client.get("/api/decisions").get_json()
    assert any(row["decision"]["decision_id"] == data["decision"]["decision_id"]
               for row in global_history)


def test_decide_v03_rejects_bad_values(v03_client):
    short = v03_client.post("/api/decisions", json={
        "client_id": "short", "filters": {"campus_id": "nh"}})
    assert short.status_code == 400
    assert error_code(short) == "INVALID_ARGUMENT"

    bad_mode = v03_client.post("/api/decisions", json={
        "weight_mode": "NOPE", "filters": {"campus_id": "nh"}})
    assert bad_mode.status_code == 400
    assert error_code(bad_mode) == "INVALID_ARGUMENT"

    assert v03_client.get("/api/decisions?client_id=short").status_code == 400


def test_decide_v03_fields_are_compatible_with_reference(client):
    """默认参考实现还没实现 v0.3，多传字段时应降级为 v0.1 而不是 500。"""
    resp = client.post("/api/decisions", json={
        "client_id": "client-cccc-0003",
        "weight_mode": "UNIFORM",
        "filters": {"campus_id": "nh"},
    })
    assert resp.status_code == 201


def test_vote_extend_tie(v03_client):
    code, closed = _tied_room(v03_client)
    deadline = closed["room"]["closes_at"]
    resp = v03_client.post(f"/api/votes/{code}/extend",
                           json={"operator": "发起人", "minutes": 10})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["room"]["status"] == "OPEN"
    assert data["room"]["closes_at"] == deadline + 10 * 60_000
    assert data["total_votes"] == 2
    assert data["resolution"]["method"] == "EXTEND"
    assert data["resolution"]["operator"] == "发起人"
    assert data["resolution"]["decided_option_id"] is None
    assert data["resolution"]["new_room_code"] is None


def test_vote_rematch_tie(v03_client):
    code, _ = _tied_room(v03_client)
    resp = v03_client.post(f"/api/votes/{code}/rematch",
                           json={"operator": "发起人"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["room"]["status"] == "CLOSED"
    assert data["resolution"]["method"] == "REMATCH"
    new_code = data["resolution"]["new_room_code"]
    assert new_code and new_code != code

    fresh = v03_client.get(f"/api/votes/{new_code}").get_json()
    assert fresh["room"]["status"] == "OPEN"
    assert fresh["total_votes"] == 0
    assert {t["option_id"] for t in fresh["tallies"]} == {"a", "b"}


def test_vote_tiebreak_keeps_original_votes(v03_client):
    code, closed = _tied_room(v03_client)
    resp = v03_client.post(f"/api/votes/{code}/tiebreak",
                           json={"operator": "发起人", "method": "RANDOM"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["resolution"]["method"] == "RANDOM"
    assert data["resolution"]["decided_option_id"] in closed["winners"]
    assert data["total_votes"] == closed["total_votes"]
    assert data["tie"] is True


def test_vote_tie_actions_validate_state_and_args(v03_client):
    code, _ = _tied_room(v03_client)
    assert v03_client.post(
        f"/api/votes/{code}/extend",
        json={"operator": "发起人", "minutes": 3}).status_code == 400
    assert v03_client.post(
        f"/api/votes/{code}/extend",
        json={"operator": "", "minutes": 10}).status_code == 400
    assert v03_client.post(
        f"/api/votes/{code}/tiebreak",
        json={"operator": "发起人", "method": "NOPE"}).status_code == 400

    resp = v03_client.post("/api/votes", json={
        "title": "还没结束",
        "options": [{"option_id": "a", "label": "一食堂"},
                    {"option_id": "b", "label": "二食堂"}],
        "minutes": 30, "creator": "发起人",
    })
    open_code = resp.get_json()["code"]
    resp = v03_client.post(f"/api/votes/{open_code}/rematch",
                           json={"operator": "发起人"})
    assert resp.status_code == 409
    assert error_code(resp) == "INVALID_STATE"


def test_vote_tie_actions_graceful_on_reference(client):
    code, _ = _tied_room(client)
    resp = client.post(f"/api/votes/{code}/extend",
                       json={"operator": "发起人", "minutes": 10})
    assert resp.status_code == 409
    assert error_code(resp) == "INVALID_STATE"


def test_decide_v03_works_on_full_real_stack(real_client):
    resp = real_client.post("/api/decisions", json={
        "client_id": "client-real-0001",
        "weight_mode": "UNIFORM",
        "filters": {"campus_id": "nh"},
        "mode": "WHEEL",
    })
    assert resp.status_code == 201
    data = resp.get_json()
    assert data["decision"]["client_id"] == "client-real-0001"
    assert "纯随机" in data["reason"]

    mine = real_client.get(
        "/api/decisions?client_id=client-real-0001").get_json()
    assert [row["decision"]["decision_id"] for row in mine] == [
        data["decision"]["decision_id"]]
    assert real_client.get(
        "/api/decisions?client_id=client-real-0002").get_json() == []


def test_vote_extend_resolution_on_full_real_stack(real_client):
    code, closed = _tied_room(real_client)
    resp = real_client.post(f"/api/votes/{code}/extend",
                            json={"operator": "发起人", "minutes": 10})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["room"]["status"] == "OPEN"
    assert data["total_votes"] == 2
    assert data["room"]["closes_at"] == closed["room"]["closes_at"] + 10 * 60_000
    assert data["resolution"]["method"] == "EXTEND"
