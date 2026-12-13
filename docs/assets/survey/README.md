# 调研数据索引

> 负责人 **F**（归档）· 数据规范：`docs/10 §1–§4` · 导入工具：`tools/import_survey.py`
> 这里只放**脱敏 CSV 的索引**；原始照片、现场记录、含个人信息的访谈材料放共享盘，不进 git（`01 §2.4`、`07 §1`）。

## 1. 数据集

`dry-run` 结果由 `python tools/import_survey.py <csv> --dry-run` 实测（2026-12-13）。

| 文件 | 校区 | 就餐点 | 菜品 | dry-run | 状态 |
|---|---|---|---|---|---|
| `surveys/ms-west-canteen-2026-12.csv` | 马房山（西院食堂） | 22 | 342 | 通过 | **已导入验证**（E，12-12：342 菜 / 22 窗口，二次导入幂等） |
| `surveys/马房山东院临桂苑-固定价导入.csv` | 马房山（东院临桂苑） | 14 | 277 | 通过 | 待导入 |
| `surveys/马房山东院莘子苑-固定价导入.csv` | 马房山（东院莘子苑） | 6 | 127 | 通过 | 待导入 |
| `surveys/nh-survey-template.csv` | **南湖（越苑食堂）** | 53 | 130 | 通过（178 条标签提示，不阻断） | 待导入；文件名仍是 `template`，内容是真实数据 |

**合计 876 道菜 / 95 个就餐点，覆盖 2 个校区**，已达 `10 §4` 的最低验收线（2 校区 × 每校区 2 就餐点 × 每点 3 菜）。

> 注意：`nh-survey-template.csv` 名字带 `template` 但内容是南湖越苑食堂的真实菜单，容易被误当成空模板。
> 建议由 E / A 决定是否改名为 `nh-yueyuan-2026-12.csv`（重命名涉及 E 的文件，F 不擅自改）。

## 2. 导入方式

```powershell
# 起服务（正式数据模式：不播种演示数据）
python run.py --real all --db data/campus_eats.db

# 另开窗口逐份导入（工具会先清掉非 SURVEY 的演示数据）
python tools\import_survey.py surveys\ms-west-canteen-2026-12.csv --db data/campus_eats.db
python tools\import_survey.py "surveys\马房山东院临桂苑-固定价导入.csv" --db data/campus_eats.db
python tools\import_survey.py "surveys\马房山东院莘子苑-固定价导入.csv" --db data/campus_eats.db
python tools\import_survey.py surveys\nh-survey-template.csv --db data/campus_eats.db
```

导入后应满足：`source` 全部为 `SURVEY`、`venue_id` / `dish_id` 全局唯一、页面可按校区与窗口筛选到新数据。

## 3. 照片与现场记录索引（待补）

`10 §4` 第 1 项要求「每行能追溯到一张照片或一次现场记录」。目前**照片目录与现场记录清单尚未提供**（缺陷 `DEF-E-11`），所以这一项目前只能记「未执行」。

补录时按下面格式追加，**照片本体放共享盘，这里只写路径与说明**：

| 数据集 | 采集日期 | 采集人 | 现场照片（共享盘路径） | 备注 |
|---|---|---|---|---|
| 马房山西院食堂 | 待补 | 待补 | `<共享盘>/survey/2026-12/ms-west/` | 菜单板 + 窗口照 |
| 马房山东院临桂苑 | 待补 | 待补 | 待补 | |
| 马房山东院莘子苑 | 待补 | 待补 | 待补 | |
| 南湖越苑食堂 | 待补 | 待补 | 待补 | 标签需按 `10 §3` 词表确认 |

## 4. 已知问题

| 编号 | 问题 | 处理 |
|---|---|---|
| DEF-E-10 | 曾判「南湖无真实数据」 | 已更新：南湖数据文件在库，130 菜 / 53 窗口，待导入（12-13 核实） |
| DEF-E-11 | 无照片目录与现场记录清单 | 待调研同学提供，F 汇总上表 |
| DEF-E-05 | 标签词表外的词（米线 / 牛肉 / 麻辣 / 红烧…） | 12-13 已扩充 `10 §3` 词表；导入工具对词表外标签只提示不阻断 |
