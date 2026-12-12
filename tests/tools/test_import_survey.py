"""调研导入工具的校验测试。负责人：E（测试 / 运维）。

对应需求与文档：
- FR-19 调研 CSV 导入（按 venue_id 去重、按 dish_id 覆盖、校验枚举与价格）
- NFR-10 数据质量（ID 唯一、source 标注、价格整数分）
- docs/10 §3 CSV 字段规则、§4 数据质量检查；docs/09 §5 导入检查

只测工具的纯函数部分（读行 → 校验 → 转实体），不写数据库：
正式写库依赖 C 的 SqliteRepository，未实现前不在此断言。
"""
from __future__ import annotations

import csv
import importlib.util
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
OWNER = "E 测试/运维"


def _load_tool():
    spec = importlib.util.spec_from_file_location(
        "import_survey_under_test", ROOT / "tools" / "import_survey.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = _load_tool()


def template_rows() -> list[dict]:
    with (ROOT / "surveys" / "survey-template.csv").open(encoding="utf-8-sig",
                                                         newline="") as fh:
        return [row for row in csv.DictReader(fh) if any((v or "").strip()
                                                         for v in row.values())]


def test_template_is_clean() -> None:
    """官方模板本身要过校验：3 行 → 2 个窗口 3 道菜，且没有提示。"""
    rows = template_rows()
    venues, dishes, warnings = tool.build_entities(rows)
    assert (len(venues), len(dishes)) == (2, 3)
    assert warnings == []
    assert all(d.source.value == "SURVEY" for d in dishes)
    assert all(isinstance(d.price_fen, int) for d in dishes)
    tool.validate_campuses(venues, {"ms", "nh"})


def test_import_writes_updated_at() -> None:
    """导入要写维护时间（09 §5）：否则后台看不出这条菜是哪次调研录入的。"""
    rows = template_rows()
    _, dishes, _ = tool.build_entities(rows, now_ms=1_763_000_000_000)
    assert {d.updated_at for d in dishes} == {1_763_000_000_000}

    _, fresh, _ = tool.build_entities(rows)          # 不传则取当前时间
    assert all(d.updated_at > 1_700_000_000_000 for d in fresh)


def test_unknown_campus_is_rejected() -> None:
    rows = template_rows()
    for row in rows:            # 整份文件都换校区，避免先触发“同窗口字段不一致”
        row["campus_id"] = "zz"
    venues, _, _ = tool.build_entities(rows)
    with pytest.raises(SystemExit) as exc:
        tool.validate_campuses(venues, {"ms", "nh"})
    assert "zz" in str(exc.value)


def test_duplicate_dish_id_overwrites_instead_of_duplicating() -> None:
    """重复导入幂等（09 §5）：同一个 dish_id 只留一条，后出现的覆盖先出现的。"""
    rows = template_rows()
    rows[1]["dish_id"] = rows[0]["dish_id"]
    rows[1]["dish_name"] = "番茄炒蛋盖饭（改价）"
    rows[1]["price_fen"] = "1300"
    _, dishes, warnings = tool.build_entities(rows)
    assert len(dishes) == 2
    kept = next(d for d in dishes if d.id == rows[0]["dish_id"])
    assert (kept.name, kept.price_fen) == ("番茄炒蛋盖饭（改价）", 1300)
    assert any("覆盖" in w for w in warnings)


def test_same_venue_with_conflicting_fields_is_rejected() -> None:
    """同一个 venue_id 的名称 / 位置 / 时段必须一致（10 §4），否则说明复制粘贴错行。"""
    rows = template_rows()
    rows[1]["venue_name"] = "南湖食堂二楼"
    with pytest.raises(SystemExit) as exc:
        tool.build_entities(rows)
    assert "venue_name" in str(exc.value)
    assert "不一致" in str(exc.value)


def test_tags_outside_vocabulary_only_warn() -> None:
    """词表外的标签只提示不拦截：新词要先在群里确认（10 §3）。"""
    rows = template_rows()
    rows[0]["dish_tags"] = "素;清淡;网红新品"
    _, dishes, warnings = tool.build_entities(rows)
    assert any("网红新品" in w for w in warnings)
    assert dishes[0].tags == ("素", "清淡", "网红新品")


@pytest.mark.parametrize("price", ["-1", "100001", "12元"])
def test_invalid_price_is_rejected(price: str) -> None:
    rows = template_rows()
    rows[0]["price_fen"] = price
    with pytest.raises(SystemExit):
        tool.build_entities(rows)


@pytest.mark.parametrize("column", ["venue_id", "dish_id", "price_fen", "source"])
def test_missing_column_is_rejected(tmp_path, column: str) -> None:
    path = tmp_path / "bad.csv"
    rows = template_rows()
    fieldnames = [f for f in rows[0] if f != column]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(SystemExit) as exc:
        tool.read_rows(path)
    assert column in str(exc.value)


def test_blank_rows_are_ignored(tmp_path) -> None:
    path = tmp_path / "with_blank.csv"
    path.write_text((ROOT / "surveys" / "survey-template.csv").read_text(encoding="utf-8")
                    + "\n,,,,,,,,,,,,,,\n", encoding="utf-8")
    assert len(tool.read_rows(path)) == 3


def test_cli_import_does_not_seed_demo(tmp_path) -> None:
    """导入不播种 DEMO / TAKEOUT（08 §5.2 数据模式）。

    否则 `--real all` 起来后库里混着演示菜，首页就分不清哪些是调研结果了。
    这里真跑一次命令行，再读库核对来源分布。
    """
    import sqlite3
    import subprocess

    db = tmp_path / "fresh.db"
    result = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "import_survey.py"),
         str(ROOT / "surveys" / "survey-template.csv"), "--db", str(db)],
        capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr

    conn = sqlite3.connect(db)
    try:
        rows = dict(conn.execute("SELECT source, COUNT(*) FROM dishes GROUP BY source"))
        dishes = conn.execute("SELECT COUNT(*) FROM dishes").fetchone()[0]
        campuses = {r[0] for r in conn.execute("SELECT id FROM campuses")}
    finally:
        conn.close()

    assert dishes == 3, "模板 3 行应导入 3 道菜"
    assert rows == {"SURVEY": 3}, f"不应出现 DEMO / TAKEOUT，实际 {rows}"
    assert campuses == {"ms", "nh"}, "校区是结构性数据，必须建好（否则导入的菜无归属）"
    assert "python run.py --real all" in result.stdout, "导入后要给出启动命令"


# ------------------------------------------------------------------ 库内只剩 SURVEY
#
# 背景：`run.py` 起服务时 `wiring.build` 会无条件播种 seed，只要先启动过一次再导入，
# 库里就混进 DEMO / TAKEOUT。导入工具必须自己把库收拾干净，而不是提示用户删库。

def _seed_like_build(db) -> None:
    """按 `wiring.build` 的方式播种：12 道演示菜 + 4 个演示窗口 + 若干评价。"""
    from campus_eats.model import seed
    from campus_eats.model.repository import SqliteRepository

    SqliteRepository(str(db)).initialize(
        seed.CAMPUSES, seed.VENUES, seed.DISHES, seed.REVIEWS)


def _run_cli(db, *extra: str, csv_path=None):
    import subprocess

    return subprocess.run(
        [sys.executable, str(ROOT / "tools" / "import_survey.py"),
         str(csv_path or ROOT / "surveys" / "survey-template.csv"), "--db", str(db),
         *extra],
        capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT), timeout=120,
        check=False,
    )


def test_import_purges_demo_data_left_by_build(tmp_path) -> None:
    """先起过服务（库里有演示数据）再导入，结果必须只有 SURVEY 菜品。"""
    import sqlite3

    db = tmp_path / "mixed.db"
    _seed_like_build(db)

    result = _run_cli(db)
    assert result.returncode == 0, result.stderr
    assert "清理演示数据" in result.stdout, "要明确告诉运维清掉了多少演示数据"

    conn = sqlite3.connect(db)
    try:
        rows = dict(conn.execute("SELECT source, COUNT(*) FROM dishes GROUP BY source"))
        reviews = conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]
        seed_venues = conn.execute(
            "SELECT COUNT(*) FROM venues WHERE id IN (?,?,?,?)",
            ("ms_east", "ms_west", "nh_main", "nh_takeout")).fetchone()[0]
    finally:
        conn.close()

    assert rows == {"SURVEY": 3}, f"正式导入后库内只能有 SURVEY，实际 {rows}"
    assert reviews == 0, "演示菜的评价要一起清掉，否则留下指向已删菜品的孤儿评价"
    assert seed_venues == 0, "空出来的演示窗口也要清掉，否则首页出现 0 道菜的空窗口"


def test_import_is_idempotent_on_second_run(tmp_path) -> None:
    """第二次导入没有演示数据可清，也不能把已导入的 SURVEY 菜删掉。"""
    import sqlite3

    db = tmp_path / "twice.db"
    _seed_like_build(db)
    assert _run_cli(db).returncode == 0

    second = _run_cli(db)
    assert second.returncode == 0, second.stderr
    assert "清理演示数据" not in second.stdout, "第二次不应再报告清理"

    conn = sqlite3.connect(db)
    try:
        rows = dict(conn.execute("SELECT source, COUNT(*) FROM dishes GROUP BY source"))
    finally:
        conn.close()
    assert rows == {"SURVEY": 3}


def test_dry_run_keeps_the_database_untouched(tmp_path) -> None:
    """`--dry-run` 只校验：不能顺手把演示数据删了。"""
    import sqlite3

    db = tmp_path / "dry.db"
    _seed_like_build(db)

    result = _run_cli(db, "--dry-run")
    assert result.returncode == 0, result.stderr

    conn = sqlite3.connect(db)
    try:
        rows = dict(conn.execute("SELECT source, COUNT(*) FROM dishes GROUP BY source"))
    finally:
        conn.close()
    assert rows.get("DEMO") == 9 and rows.get("TAKEOUT") == 3, "dry-run 不得改动库"
    assert "dry-run" in result.stdout
