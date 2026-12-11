"""ReviewService 契约测试。负责人：E（测试 / 运维，兼评价模块）。"""
from __future__ import annotations

import pytest

from campus_eats.model import CampusError, ErrorCode, seed

COMPONENT = "reviews"
DAY_MS = 24 * 60 * 60 * 1000


def test_initial_summary(system):
    summary = system.reviews.summary("ms_east_tomato_egg")
    assert summary.count == 1
    assert summary.average == 5.0
    assert summary.histogram == {1: 0, 2: 0, 3: 0, 4: 0, 5: 1}


def test_add_review_and_summary(system):
    review = system.reviews.add_review("ms_east_tomato_egg", 3, "有点咸",
                                       "新同学")
    assert review.review_id > 0
    assert review.created_at == system.clock.now_ms()
    summary = system.reviews.summary("ms_east_tomato_egg")
    assert summary.count == 2
    assert summary.average == 4.0
    assert summary.histogram[3] == 1


@pytest.mark.parametrize("rating", [0, 6, -1, True, "5", 4.5])
def test_invalid_rating(system, rating):
    with pytest.raises(CampusError) as exc:
        system.reviews.add_review("ms_east_tomato_egg", rating, "", "测试同学")
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


@pytest.mark.parametrize("author", ["", "   ", "超" * (seed.REVIEW_MAX_AUTHOR + 1)])
def test_invalid_author(system, author):
    with pytest.raises(CampusError) as exc:
        system.reviews.add_review("ms_east_tomato_egg", 5, "", author)
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_comment_too_long(system):
    with pytest.raises(CampusError) as exc:
        system.reviews.add_review("ms_east_tomato_egg", 5,
                                  "长" * (seed.REVIEW_MAX_COMMENT + 1), "测试同学")
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_same_author_same_dish_same_day_is_limited(system):
    system.reviews.add_review("ms_east_tomato_egg", 5, "第一次", "重复同学")
    with pytest.raises(CampusError) as exc:
        system.reviews.add_review("ms_east_tomato_egg", 4, "第二次", "重复同学")
    assert exc.value.code == ErrorCode.RATE_LIMITED
    # 隔一天就可以再评
    system.clock.advance(DAY_MS)
    again = system.reviews.add_review("ms_east_tomato_egg", 4, "第二天", "重复同学")
    assert again.rating == 4


def test_different_dish_same_day_is_allowed(system):
    system.reviews.add_review("ms_east_tomato_egg", 5, "好吃", "多菜同学")
    second = system.reviews.add_review("ms_east_braised_chicken", 4, "也行",
                                       "多菜同学")
    assert second.dish_id == "ms_east_braised_chicken"


def test_list_reviews_and_recent(system):
    rows = system.reviews.list_reviews("ms_east_tomato_egg")
    assert len(rows) == 1
    assert rows[0].dish_id == "ms_east_tomato_egg"
    system.reviews.add_review("nh_main_sour_noodle", 4, "够酸", "测试同学")
    assert system.reviews.list_recent(limit=1)[0].dish_id == "nh_main_sour_noodle"
    with pytest.raises(CampusError) as exc:
        system.reviews.list_reviews("nope")
    assert exc.value.code == ErrorCode.NOT_FOUND


def test_delete_review(system):
    review = system.reviews.add_review("nh_main_sour_noodle", 5, "待删除",
                                       "测试同学")
    deleted = system.reviews.delete_review(review.review_id, "管理员")
    assert deleted.review_id == review.review_id
    assert all(r.review_id != review.review_id
               for r in system.reviews.list_recent(limit=100))
    with pytest.raises(CampusError) as exc:
        system.reviews.delete_review(review.review_id, "管理员")
    assert exc.value.code == ErrorCode.NOT_FOUND
    with pytest.raises(CampusError) as exc:
        system.reviews.delete_review(1, " ")
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_summary_for_unreviewed_dish(system):
    summary = system.reviews.summary("nh_takeout_burger")
    assert summary.count == 0
    assert summary.average == 0.0
    assert summary.histogram == {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}


# ---------------------------------------------------------------- E 补充用例
# 04 §1.3 / 03 §6 里写明、但原有用例没覆盖的边界：limit 范围、平均分舍入、
# 昵称与评论的 strip、同一时间戳的排序、删除参数类型、长度边界。

@pytest.mark.parametrize("limit", [0, 101, -1, True, "20"])
def test_limit_out_of_range(system, limit):
    with pytest.raises(CampusError) as exc:
        system.reviews.list_reviews("ms_east_tomato_egg", limit=limit)
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT
    with pytest.raises(CampusError) as exc:
        system.reviews.list_recent(limit=limit)
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_summary_average_rounds_to_one_decimal(system):
    # 种子已有 1 条 5 星；再加两条 4 星 → 13/3 = 4.333… → 4.3
    system.reviews.add_review("ms_east_tomato_egg", 4, "", "舍入甲")
    system.reviews.add_review("ms_east_tomato_egg", 4, "", "舍入乙")
    summary = system.reviews.summary("ms_east_tomato_egg")
    assert summary.count == 3
    assert summary.average == 4.3
    assert summary.histogram == {1: 0, 2: 0, 3: 0, 4: 2, 5: 1}


def test_author_and_comment_are_stripped(system):
    review = system.reviews.add_review("ms_east_tomato_egg", 5, "  好吃  ", "  小明  ")
    assert review.author == "小明"
    assert review.comment == "好吃"
    # strip 后同名 → 视为同一作者，同日同菜仍然限流
    with pytest.raises(CampusError) as exc:
        system.reviews.add_review("ms_east_tomato_egg", 4, "", "小明")
    assert exc.value.code == ErrorCode.RATE_LIMITED


def test_length_boundaries_are_inclusive(system):
    author = "名" * seed.REVIEW_MAX_AUTHOR
    comment = "好" * seed.REVIEW_MAX_COMMENT
    review = system.reviews.add_review("ms_east_tomato_egg", 5, comment, author)
    assert review.author == author
    assert len(review.comment) == seed.REVIEW_MAX_COMMENT


def test_reviews_are_newest_first_for_same_timestamp(system):
    # 不推进 FakeClock，两条 created_at 相同 → 按 review_id 降序
    first = system.reviews.add_review("ms_east_tomato_egg", 5, "先写的", "排序甲")
    second = system.reviews.add_review("ms_east_tomato_egg", 4, "后写的", "排序乙")
    assert first.created_at == second.created_at
    ids = [r.review_id for r in system.reviews.list_reviews("ms_east_tomato_egg")]
    assert ids.index(second.review_id) < ids.index(first.review_id)


@pytest.mark.parametrize("bad_id", [True, "1", 1.0])
def test_delete_review_requires_int_id(system, bad_id):
    with pytest.raises(CampusError) as exc:
        system.reviews.delete_review(bad_id, "管理员")
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_delete_review_requires_operator(system):
    review = system.reviews.add_review("nh_main_sour_noodle", 4, "", "待删同学")
    for operator in ("", "   ", None):
        with pytest.raises(CampusError) as exc:
            system.reviews.delete_review(review.review_id, operator)
        assert exc.value.code == ErrorCode.INVALID_ARGUMENT
    # 校验失败不能真的删掉
    assert system.reviews.summary("nh_main_sour_noodle").count == 1


@pytest.mark.parametrize("bad_author", [123, None, 3.5, b"bytes"])
def test_add_review_rejects_non_string_author(system, bad_author):
    """昵称必须是字符串：数字 / None / 浮点 / bytes 都拒绝，不能靠隐式转换。"""
    with pytest.raises(CampusError) as exc:
        system.reviews.add_review("nh_main_sour_noodle", 4, "", bad_author)
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT
    assert system.reviews.summary("nh_main_sour_noodle").count == 0


def test_add_review_treats_none_comment_as_empty(system):
    """评论可以不填（None），落库时统一成空串，不能存成字符串 "None"。"""
    review = system.reviews.add_review("nh_main_sour_noodle", 4, None, "空评论同学")
    assert review.comment == ""
    stored = system.reviews.list_reviews("nh_main_sour_noodle", 1)[0]
    assert stored.comment == ""


@pytest.mark.parametrize("bad_comment", [123, 3.5, ["好吃"], b"ok"])
def test_add_review_rejects_non_string_comment(system, bad_comment):
    """评论非字符串时拒绝：避免列表接口把 dict/list 直接序列化给前端。"""
    with pytest.raises(CampusError) as exc:
        system.reviews.add_review("nh_main_sour_noodle", 4, bad_comment, "类型同学")
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT
    assert system.reviews.summary("nh_main_sour_noodle").count == 0
