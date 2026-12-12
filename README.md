# 今天吃什么 · 校园决策助手（SDD 版）

> 课程《软件工程》小组项目：面向本校两个校区（马房山、南湖）的**吃饭决策助手**。网页 + Python（Flask）+ SQLite：输入校区、时段、预算和口味，转盘 / 抽签决定吃什么；支持评分评论、群体投票、后台维护与数据看板。
>
> 本文是项目 README。**新文档集在 [`docs/`](docs/README.md)**，按课程 `SDD.pdf` 的九个模块重组并精简了旧 `archive/docs/01–10`；答辩、评审与新提交以 `README.md` + `docs/` 为准。

## 仓库状态（2026-12-12）

| 项 | 状态 |
|---|---|
| 全量测试 | ✅ `pytest` 全绿（0 failed / 0 error）；`pytest -k reference` 全绿 |
| A · HTTP 接口层 / `/api/admin/*` | ✅ `tests/api/test_api.py` 22 项全绿；v0.3 `client_id` / `weight_mode` / 平票路由已接；待组织最终验收 |
| B · 决策 / 投票正式实现 | ✅ 已合并；real 29/29，集成 real 2/2；v0.3 纯随机 / 匿名历史 / 平票后续完成 |
| C · SQLite Repository / Catalog / Stats | ✅ 已合并；real 34/34；`client_id` 与平票结果持久化完成 |
| D · 抽签 / 投票页面 | ✅ 已合并；v0.3 界面已接；待 V-01～V-11 与 DEF-03 回归 |
| E · 评价 / 测试运维 | ✅ 已合并；real 53/53；待 SQLite 版 NFR-02 重测、双设备投票验证 |
| F · 后台 / UI / 文档 | ✅ 后台、`theme.css`、`docs/` 文档集已合并；待同步 `docs/02`、`docs/05` RTM、`docs/09` 与截图归档 |
| v0.3 教师反馈增补 | ✅ 代码已实现（FR-06～FR-08、FR-16）；🟡 `docs/09 §3.4` 的 V-01～V-11 手工验收未执行 |

> 当前所有正式实现均已合并，`python run.py --real all --open` 可直接启动。v0.3 代码已完成，但 V-01～V-11 尚未验收，答辩时不要把“已实现”说成“已验收”。

## 快速开始

> 需要 Python 3.10+。如果 `python` 是 2.x（本机 Miniconda 就是），把命令里的 `python` 换成 `py -3`。

```bash
python -m venv .venv
.venv\Scripts\activate             # Windows；macOS / Linux: source .venv/bin/activate
pip install -r requirements-dev.txt

python run.py --open               # http://127.0.0.1:3200，自动打开首页
python run.py --lan                # 手机同 Wi-Fi 可打开投票链接
pytest -k reference                # 提交前必须全绿
pytest                             # 全量 + 各负责人进度表
```

Windows 也可双击 `start.bat`。最终演示用全部正式实现：

```bash
python run.py --real all --open
```

常用参数：

```bash
python run.py --real catalog,stats   # 只把某些组件换成正式实现
python run.py --real decision        # 只换决策 / 投票
python run.py --db data/demo.db      # 指定 SQLite 文件
python run.py --port 3300            # 换端口
```

组件名：`repository`、`catalog`、`reviews`、`decision`、`vote`、`stats`。没写完的组件自动用参考实现顶上，**谁都不用等别人**。

## 功能

- **抽签 / 转盘**：按校区、时段、预算、分类、口味筛选；排除“不吃辣”、最近 7 天抽到过的、指定不要的菜；按评分与近 30 天热度加权随机，返回最多 2 个备选。
- **评分与评论**：1–5 星、昵称、≤200 字；同一人同一道菜每天一条；平均分与分布进入抽签权重。
- **群体投票**：6 位分享码，2–8 个候选地点，一人一票、可改票、到点自动截止；平票明确提示；v0.3 已实现延长 / 并列项新一轮 / 随机裁决。
- **管理后台**：菜品 / 窗口新增与修改、上下架、评价管理、数据看板（抽签次数、评价、评分、投票参与、热门菜 Top5）。
- **多校区 + 真实调研**：马房山、南湖；演示数据标 `DEMO`，调研数据按 10 §3 导入并显示来源。
- **v0.3（已实现，待验收）**：匿名 `client_id` 隔离历史与“最近抽到过”；加权 / 纯随机；文案口径；平票后续；对应 V-01～V-11 手工验收待执行。

## 六个人怎么分工

| 角色 | 代号 | 负责代码 / 交付 |
|---|---|---|
| 项目 / 产品负责人 | A | `web/api.py`（含 `/api/admin/*`）、`tests/api/`；需求与进度、验收组织 |
| 技术负责人（兼后端） | B | `decision/**`、`wiring.py`；决策 / 投票、集成、代码审查 |
| 后端开发 | C | `model/**`、`catalog/**`、`schema.sql`；Repository、查询、统计 |
| 前端开发 | D | `index.html`、`vote.html`、`app.js`、`vote.js`、`api.js`、`app.css` |
| 测试 / 运维（兼评价） | E | `review/**`、`tests/**`、`tools/import_survey.py`、启动与环境 |
| UI 设计 & 文档管理 | F | `admin.html`、`admin.js`、`theme.css`、`docs/**` |

仓库与文档只用 A–F 代号，不记录姓名；代号可在组内互换，角色职责不变。详细职责、工时与里程碑见 [08 §5](docs/08-实现计划.md#5-分工进度与里程碑)。

## 文档

新文档集（SDD）：

| 文档 | 内容 |
|---|---|
| [docs/README](docs/README.md) | SDD 任务对照、精简策略、版本记录 |
| [01 目标与范围](docs/01-目标与范围.md) | 问题—目标—验证标准、范围 / 非目标 / 依赖 / 合规 |
| [02 需求规格与优先级](docs/02-需求规格与优先级.md) | FR / NFR / CR、四项属性、混合拆分、MoSCoW |
| [03 用户故事与验收场景](docs/03-用户故事与验收场景.md) | US、Given-When-Then、双向追溯 |
| [04 质量需求量化](docs/04-质量需求量化.md) | 统一句式、性能 / 安全 / 可用性阈值、裁剪 |
| [05 追溯矩阵与验证](docs/05-追溯矩阵与验证.md) | 四列 RTM、需求验证、版本记录 |
| [06 核心规约](docs/06-核心规约.md) | 一页纸合同：目标范围 / 规则质量 / 验收版本 |
| [07 AI 使用边界](docs/07-AI使用边界.md) | 四条红线、留档模板、AI 专项适用性判定 |
| [08 实现计划](docs/08-实现计划.md) | ADR、接口契约、设计模式、重构计划、分工 / 里程碑 |
| [09 测试验收与运行](docs/09-测试验收与运行.md) | 测试分层、5 分钟演示、M/V 验收清单、缺陷 / 运行手册 |
| [10 数据与界面规范](docs/10-数据与界面规范.md) | 调研 CSV、导入检查、UI token、页面状态、文案口径 |

旧版 `archive/docs/01–10` 保留为历史依据与详细版；会议记录、验收截图、调研照片索引仍在 `archive/docs/09`、`archive/docs/10`、`archive/docs/assets/`。两处冲突时以 `docs/` 为准。

## 怎么开工

1. 读 [02 需求](docs/02-需求规格与优先级.md) 里你的需求编号，和 [08 §5](docs/08-实现计划.md#5-分工进度与里程碑) 里你的职责；
2. 打开你负责的文件，把 `raise NotImplementedError  # TODO` 换成实现；
3. 跑 `pytest -k "real and <你的模块>"`，直到全绿；
4. `python run.py --real <你的组件>` 在完整程序里看效果；
5. 合并前跑 `pytest -k reference`，别把别人的测试改坏；
6. v0.3 按 [08 §5.3](docs/08-实现计划.md#53-五周里程碑) 的依赖顺序推进，未完成不写成完成。

## 仓库结构

```
campus-eats/
├─ run.py / start.bat / requirements*.txt / pytest.ini
├─ README.md
├─ archive/docs/              旧版 01–10（归档）
├─ docs/                       SDD 文档集（新）
├─ surveys/survey-template.csv
├─ tools/import_survey.py
├─ campus_eats/
│  ├─ model/                  实体、枚举、错误、Clock、Repository、初始数据
│  ├─ catalog/                CatalogService、StatsService（C）
│  ├─ review/                 ReviewService（E）
│  ├─ decision/               DecisionService、VoteService（B）
│  ├─ web/                    api.py（A）+ static/（D / F）
│  ├─ testing/reference.py    参考实现（内存版）
│  └─ wiring.py               组装
├─ tests/
│  ├─ contract/               契约测试（reference / real 各跑一遍）
│  ├─ api/                    HTTP 接口测试
│  ├─ integration/            全流程集成
│  ├─ conftest.py             夹具 + 进度看板
│  └─ helpers.py
└─ data/                      SQLite（.gitignore）
```

## 测试进度

```bash
pytest -k reference    # 提交前必须全绿
pytest                 # 看所有人的进度表
pytest -k real         # 只看正式实现
```

当前基线：`pytest` 全绿（0 failed / 0 error）；`pytest -k reference` 全绿；`tests/api/test_api.py` 22 项通过。v0.3 代码已实现，V-01～V-11 与 F 的 UI / 文档走 [09 §3](docs/09-测试验收与运行.md#3-手工验收清单) 手工验收，不计入自动进度表。界面验收清单在 09 §3；调研导入检查在 09 §5。

## Git 协作

- 每人一个分支：`feat/api-a`、`feat/decision-b`、`feat/data-c`、`feat/frontend-d`、`feat/qa-e`、`feat/ui-docs-f`；
- 合并到 `main` 前：`pytest -k reference` 全绿 + 至少 1 人 review；
- 改接口：走 [08 §2.4](docs/08-实现计划.md#24-错误码与变更流程)，同时改文档、`interfaces.py` 文档字符串、契约测试；
- 不提交 `data/`、`*.db`、含个人信息的调研原始材料；仓库只放脱敏 CSV 与模板；
- AI 使用遵守 [07](docs/07-AI使用边界.md)，提交前自己读懂每一段，并留档提示词与人工修改点。

## 数据说明

仓库里的食堂、窗口、菜品、评价都是**演示数据**（`source=DEMO` / `TAKEOUT`），不代表学校真实菜单。真实数据按 [10 §3](docs/10-数据与界面规范.md#3-csv-字段与导入) 线下调研后导入，并在页面显示来源。不爬取任何外卖平台；外卖只做手工录入样例。不收集姓名、学号、手机号、定位。
