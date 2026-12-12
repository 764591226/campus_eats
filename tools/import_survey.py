"""线下调研数据导入工具。负责人：E（测试 / 运维，兼评价模块开发）。

用法：
    python tools/import_survey.py surveys/南湖校区.csv --dry-run
    python tools/import_survey.py surveys/南湖校区.csv

CSV 一行对应一道菜；同一窗口的多道菜重复填写窗口字段即可（按 venue_id 去重）。
模板见 surveys/survey-template.csv。导入只建表、写校区和 CSV 里的窗口 / 菜品，
**不播种** seed 的 DEMO / TAKEOUT；库里若已有演示数据（先起过服务再导入就会这样），
会在导入前清掉，因此 `--real all` 起来看到的就是调研数据本身。

校验项（对应 docs/10 §3 字段规则、§4 数据质量检查、docs/09 §5 导入检查）：

1. 列齐全、枚举合法、价格是 0–100000 的整数分；
2. `campus_id` 必须已存在，未知校区整体拒绝——避免导入出看不见的“孤儿菜品”；
3. 同一 `venue_id` 的窗口字段（校区 / 名称 / 类型 / 位置 / 时段）必须一致，
   不一致说明复制粘贴错行，整体拒绝；
4. 同一 `dish_id` 重复出现按“后者覆盖”处理并提示——重复导入幂等，不产生重复菜；
5. 标签不在词表内只提示不拦截（新词要先在群里确认，见 docs/10 §3）。

`--dry-run` 只校验并打印统计，不写数据库。导入不删除已有 SURVEY 数据；
演示数据（DEMO / TAKEOUT）与其空出来的演示窗口会被清理，重复导入幂等。

直接用 C 的 `SqliteRepository` 写库，不经过 `wiring.build`——避开 build 里的种子数据，
也避免把“上架 / 售罄”等后台状态误改。导入后会校验库内只剩 SURVEY 菜品，并打印来源分布
与 `--real all` 启动命令。
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from campus_eats.model import (
    CampusError,
    Dish,
    DishCategory,
    DishSource,
    MealPeriod,
    Venue,
    VenueKind,
    seed,
)
from campus_eats.model.serialize import _enum, _int, _str

REQUIRED = ["venue_id", "campus_id", "venue_name", "venue_kind", "location",
            "open_periods", "venue_tags", "dish_id", "dish_name", "category",
            "price_fen", "dish_tags", "description", "source", "available"]

# docs/10 §3 的标签词表。不在表内只提示，不拦截：新词要先在群里确认再补进词表。
TAG_VOCAB = frozenset({
    "辣", "微辣", "酸辣", "清淡", "甜", "咸香",
    "肉", "素", "高蛋白", "海鲜",
    "招牌", "便宜", "实惠", "套餐", "早餐", "夜宵", "热乎", "解辣",
    "外卖", "轻食", "快餐",
})

SURVEY = DishSource.SURVEY.value


def read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        missing = [name for name in REQUIRED if name not in (reader.fieldnames or [])]
        if missing:
            raise SystemExit(f"CSV 缺少列：{', '.join(missing)}")
        return [row for row in reader if any((v or "").strip() for v in row.values())]


def parse_bool(raw: str) -> bool:
    return (raw or "").strip().lower() in ("1", "true", "yes", "y", "是", "在售")


def split(raw: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in (raw or "").replace("；", ";").replace("、", ",")
                 .replace(";", ",").split(",") if x.strip())


def build_entities(rows: list[dict], now_ms: int | None = None) -> tuple[list[Venue], list[Dish], list[str]]:
    """把 CSV 行转成实体。返回 (窗口, 菜品, 提示信息)。

    同一个 venue_id 的窗口字段必须一致；同一个 dish_id 以后出现的为准（幂等覆盖）。
    `updated_at` 写本次导入的时间（docs/09 §5 要求导入后来源与维护时间可核对）。
    """
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    venues: dict[str, Venue] = {}
    venue_first_line: dict[str, int] = {}
    dishes: dict[str, Dish] = {}
    replaced: list[str] = []
    warnings: list[str] = []

    for line_no, row in enumerate(rows, start=2):
        try:
            venue_id = _str(row["venue_id"], "venue_id", limit=64)
            campus_id = _str(row["campus_id"], "campus_id", limit=64)
            venue_name = _str(row["venue_name"], "venue_name", limit=40)
            venue_kind = _enum(VenueKind, row["venue_kind"], "venue_kind")
            location = _str(row["location"], "location", required=False, limit=60)
            periods = tuple(_enum(MealPeriod, x, "open_periods")
                            for x in split(row["open_periods"]))
            if venue_id not in venues:
                venues[venue_id] = Venue(id=venue_id, campus_id=campus_id, name=venue_name,
                                         kind=venue_kind, location=location,
                                         open_periods=periods,
                                         tags=split(row["venue_tags"]), available=True)
                venue_first_line[venue_id] = line_no
                warnings.extend(_tag_warnings(split(row["venue_tags"]), line_no, "venue_tags"))
            else:
                first = venues[venue_id]
                differs = [
                    name for name, a, b in (
                        ("campus_id", first.campus_id, campus_id),
                        ("venue_name", first.name, venue_name),
                        ("venue_kind", first.kind, venue_kind),
                        ("location", first.location, location),
                        ("open_periods", first.open_periods, periods),
                    ) if a != b
                ]
                if differs:
                    raise SystemExit(
                        f"第 {line_no} 行：venue_id {venue_id} 与第 {venue_first_line[venue_id]} 行"
                        f"的 {'、'.join(differs)} 不一致。同一个窗口在各行必须填一样的"
                        "校区 / 名称 / 类型 / 位置 / 时段，请检查是否复制粘贴错行。")

            dish_id = _str(row["dish_id"], "dish_id", limit=64)
            dish = Dish(
                id=dish_id,
                venue_id=venue_id,
                name=_str(row["dish_name"], "dish_name", limit=40),
                category=_enum(DishCategory, row["category"], "category"),
                price_fen=_int(int(row["price_fen"] or 0), "price_fen",
                               minimum=0, maximum=100_000),
                tags=split(row["dish_tags"]),
                description=_str(row["description"], "description", required=False, limit=120),
                available=parse_bool(row["available"]),
                source=_enum(DishSource, row["source"] or DishSource.SURVEY.value, "source"),
                updated_at=now_ms,
            )
            if dish_id in dishes:
                replaced.append(f"{dish_id}（第 {line_no} 行覆盖前一条）")
            dishes[dish_id] = dish
            warnings.extend(_tag_warnings(dish.tags, line_no, "dish_tags"))
        except (KeyError, ValueError, CampusError) as exc:
            raise SystemExit(f"第 {line_no} 行有问题：{exc}") from None

    if replaced:
        warnings.append(f"重复 dish_id {len(replaced)} 个，按后者覆盖：{'；'.join(replaced)}")
    return list(venues.values()), list(dishes.values()), warnings


def _tag_warnings(tags: tuple[str, ...], line_no: int, column: str) -> list[str]:
    unknown = [t for t in tags if t not in TAG_VOCAB]
    if not unknown:
        return []
    joined = "、".join(unknown)
    return [f"第 {line_no} 行 {column} 有词表外的标签：{joined}（先确认再补进 docs/10 §3 词表）"]


def validate_campuses(venues: list[Venue], known_ids: set[str]) -> None:
    """校区必须先存在：未知 campus_id 整体拒绝，避免导入出看不见的“孤儿菜品”。"""
    unknown = sorted({v.campus_id for v in venues if v.campus_id not in known_ids})
    if unknown:
        raise SystemExit(
            f"拒绝导入：campus_id {', '.join(unknown)} 还没有定义。"
            f"现有校区：{', '.join(sorted(known_ids))}。"
            "请先补校区定义（seed.CAMPUSES 或管理后台），再重新导入。")


def purge_demo_data(repo) -> tuple[int, int, int]:
    """清掉库内非 SURVEY 的菜品，返回（菜品, 评价, 就餐点）删除条数。

    为什么要清：`run.py` 起服务时 `wiring.build` 会无条件播种 seed 的 DEMO / TAKEOUT，
    只要先启动过一次再导入，库里就会残留演示菜，首页分不清哪些是调研结果。
    导入工具的目标状态是“只有 SURVEY 菜品”，所以这里主动清理，而不是让用户删库重来。

    只删 `source <> SURVEY` 的行和因此空出来的 seed 演示窗口（`seed.VENUES` 里、
    已无任何菜品引用的）。人工导入的 SURVEY 菜品、自建窗口、评价历史都不动。
    先删评价是满足 `reviews.dish_id -> dishes(id)` 的外键约束（该外键没有级联）。
    """
    conn = repo._conn
    seed_venue_ids = [venue.id for venue in seed.VENUES]
    with repo._lock, conn:
        removed_reviews = conn.execute(
            "DELETE FROM reviews WHERE dish_id IN "
            "(SELECT id FROM dishes WHERE source <> ?)", (SURVEY,)).rowcount
        removed_dishes = conn.execute(
            "DELETE FROM dishes WHERE source <> ?", (SURVEY,)).rowcount
        removed_venues = 0
        if seed_venue_ids:
            placeholders = ",".join("?" * len(seed_venue_ids))
            removed_venues = conn.execute(
                f"""DELETE FROM venues WHERE id IN ({placeholders})
                    AND NOT EXISTS (SELECT 1 FROM dishes WHERE venue_id = venues.id)""",
                seed_venue_ids).rowcount
    return removed_dishes, removed_reviews, removed_venues


def ensure_survey_only(repo) -> None:
    """兜底断言：正式导入后库里不能有非 SURVEY 菜品，否则以非零码退出。"""
    counts = Counter(dish.source.value for dish in repo.list_dishes())
    leftovers = {source: n for source, n in counts.items() if source != SURVEY}
    if leftovers:
        detail = "、".join(f"{source} {n}" for source, n in sorted(leftovers.items()))
        raise SystemExit(
            f"导入后库里仍有非 SURVEY 菜品（{detail}）。"
            "请确认没有其它进程在写这个库，或手动清理后重新导入。")
    if not counts:
        raise SystemExit("导入后库里没有任何菜品，请检查 CSV 是否为空。")


def _report_db(repo, db_path: str) -> None:
    """打印库内来源分布与启动方式。"""
    counts = Counter(dish.source.value for dish in repo.list_dishes())
    survey = counts.get(SURVEY, 0)
    demo = counts.get(DishSource.DEMO.value, 0)
    takeout = counts.get(DishSource.TAKEOUT.value, 0)
    print(f"库内现有 {sum(counts.values())} 道菜 / {len(repo.list_venues())} 个就餐点："
          f"SURVEY {survey}、DEMO {demo}、TAKEOUT {takeout}")
    print(f"启动：python run.py --real all --db {db_path}")
    print("（--real all 只读 SQLite，不补演示数据；首页与管理后台见到的就是库里这些菜。）")


def main() -> None:
    parser = argparse.ArgumentParser(description="导入线下调研 CSV")
    parser.add_argument("csv_path", type=Path)
    parser.add_argument("--db", default="data/campus_eats.db")
    parser.add_argument("--dry-run", action="store_true", help="只校验并打印统计，不写数据库")
    args = parser.parse_args()

    if not args.csv_path.exists():
        raise SystemExit(f"找不到文件：{args.csv_path}")
    rows = read_rows(args.csv_path)
    venues, dishes, warnings = build_entities(rows)
    _print_warnings(warnings)

    if args.dry_run:
        validate_campuses(venues, {c.id for c in seed.CAMPUSES})
        print(f"读取 {len(rows)} 行：{len(venues)} 个就餐点，{len(dishes)} 道菜")
        for venue in venues:
            print(f"  {venue.campus_id} · {venue.name}（{venue.kind.value}）"
                  f" 营业时段 {', '.join(p.value for p in venue.open_periods)}")
        print("dry-run：只校验，未写数据库。")
        return

    from campus_eats.model.repository import SqliteRepository

    # 只建表 + 写校区，不播种 seed 的 DEMO / TAKEOUT：
    # 08 §5.2 的数据模式要求 `--real all` 只读 SQLite、CSV 由人工导入，
    # 库里混进演示菜就分不清哪些是调研结果了。
    repo = SqliteRepository(args.db)
    repo.initialize(seed.CAMPUSES, (), (), ())
    validate_campuses(venues, {c.id for c in repo.list_campuses()})

    # 所有校验通过后才动数据：清早了一旦 CSV 有问题就白删。
    removed_dishes, removed_reviews, removed_venues = purge_demo_data(repo)
    if removed_dishes or removed_venues:
        print(f"清理演示数据：{removed_dishes} 道菜、{removed_reviews} 条评价、"
              f"{removed_venues} 个空出来的演示窗口（seed 的 DEMO / TAKEOUT）")

    print(f"读取 {len(rows)} 行：{len(venues)} 个就餐点，{len(dishes)} 道菜")
    for venue in venues:
        repo.save_venue(venue)
    for dish in dishes:
        repo.save_dish(dish)
    ensure_survey_only(repo)
    print(f"已写入 {args.db}。同一个 dish_id 是覆盖写，重复导入不会产生重复菜；"
          "启动后可在管理后台看到。")
    _report_db(repo, args.db)


def _print_warnings(warnings: list[str]) -> None:
    if not warnings:
        return
    print(f"提示 {len(warnings)} 条（不阻断导入）：")
    for line in warnings:
        print(f"  ! {line}")


if __name__ == "__main__":
    main()
