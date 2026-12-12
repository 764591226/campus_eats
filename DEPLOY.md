# 部署说明 · 本机与局域网

> 负责人：E（测试 / 运维）。对应需求 **CR-04**（`docs/02` §CR-04、`docs/05` RTM）与 **NFR-01**（`docs/04`）。
> 适用范围：课程演示、答辩现场、同班同学本地复现。**公网部署不在项目范围内**，理由与追加条件见 §10。

## 1. 部署形态

单机单进程：Flask（werkzeug 内置服务器）+ SQLite 单文件。

- 没有消息队列、缓存、Redis、Node 构建链，也没有 Docker 依赖；
- 前后端同源，静态资源由 Flask 直接托管，不需要单独的前端服务；
- 运行时**不访问外网**（见 §8 第 3 行实测）；
- 数据全部落在一个 SQLite 文件里，拷走这个文件就等于拷走了全部数据。

## 2. 环境要求

| 项 | 要求 | 实测环境 |
|---|---|---|
| 操作系统 | Windows 10/11、macOS、Linux 任一 | Windows 11 |
| Python | 3.12 及以上 | 3.13.14 |
| 磁盘 | 约 200 MB（依赖 + 数据库） | — |
| 网络 | 仅首次安装依赖需要；启动与运行不需要 | — |
| 其他 | 不需要 Node / npm、不需要数据库服务、不需要管理员权限 | — |

## 3. 三步部署

```bash
python -m venv .venv
.venv\Scripts\activate                      # macOS / Linux：source .venv/bin/activate
pip install --require-hashes -r requirements.lock
python run.py --real all
```

浏览器打开 `http://127.0.0.1:3200`。Windows 也可以直接双击 `start.bat`（等价于 `python run.py --open`）。

两点说明：

- 用 `requirements.lock` 而不是 `requirements.txt`：锁文件把 7 个运行时包钉死在精确版本，并带 163 条 sha256；`--require-hashes` 会让**任何被替换或篡改的包在安装阶段直接失败**。这是检查项「开源组件可追溯」的落地方式。
- 装开发/测试环境用 `requirements-dev.lock`（含 pytest、pytest-cov、ruff、pip-audit）。

耗时参考（本机实测，见 §8）：装依赖约 7 秒；空库冷启动到首页可访问约 0.59 秒。

## 4. 启动参数

| 参数 | 默认值 | 作用 |
|---|---|---|
| `--real` | 空（全参考实现） | 指定用正式实现的组件，逗号分隔或 `all`。组件名：`repository` `catalog` `reviews` `decision` `vote` `stats` |
| `--db` | `data/campus_eats.db` | SQLite 文件路径，不存在则自动建库 |
| `--port` | `3200` | 监听端口，被占用时换一个 |
| `--lan` | 关 | 监听 `0.0.0.0`，手机可访问投票链接 |
| `--open` | 关 | 启动后用 Edge 应用模式（或默认浏览器）打开首页 |

启动时会逐行打印每个组件是「正式实现」还是「参考实现」并标注负责人。**答辩必须看到 6 行全是「正式实现」**，否则说明某个模块还没合并进来。

```text
组件来源：
  repository  正式实现    (C 后端)
  catalog     正式实现    (C 后端)
  reviews     正式实现    (E 测试/运维)
  decision    正式实现    (B 技术负责人)
  vote        正式实现    (B 技术负责人)
  stats       正式实现    (C 后端)
```

## 5. 导入调研数据

仓库 `surveys/` 下有两类文件：

| 文件 | 用途 | 是否进 git |
|---|---|---|
| `survey-template.csv` | 字段模板，3 行示例 | 是 |
| `ms-west-canteen-2026-12.csv` | 马房山西院食堂真实调研数据，342 道菜 / 22 个窗口 | 是（只有公开菜单与价格，不含个人信息，见 §9） |

```bash
python tools/import_survey.py surveys/ms-west-canteen-2026-12.csv --dry-run   # 只校验，不写库
python tools/import_survey.py surveys/ms-west-canteen-2026-12.csv             # 写入 data/campus_eats.db
python run.py --real all --open
```

导入规则（详见 `docs/10` §3）：

- 同一 `venue_id` 只建一个窗口；同一 `dish_id` 后者覆盖 → **重复导入幂等**，不会产生重复菜；
- 未知 `campus_id` 整体拒绝，要先在 `campus_eats/model/seed.py` 补校区（改动需全组同意）；
- 价格必须是 0–100000 的整数分；分类、时段、来源枚举必须合法；
- **正式导入后库里只有 SURVEY 菜品**：导入前会自动清掉 `DEMO` / `TAKEOUT` 演示菜（连同其评价、空出来的演示窗口），导入后再校验一次，仍有非 SURVEY 菜品就非零退出。所以「先起过服务、库里已有演示数据」也可以直接导入，不用先删库；
- 人工导入的 SURVEY 菜品不会被删，只覆盖同一个 `dish_id`。要彻底推倒重来才删数据库文件（见 §8）。

## 6. 局域网访问（手机演示）

```bash
python run.py --real all --lan
```

启动日志会打印一个可直接输入手机的地址，例如：

```text
手机访问用 http://10.79.135.142:3200（和电脑连同一个 Wi-Fi；Windows 首次运行可能要允许防火墙）
```

三步确认：

1. 手机与电脑连**同一个 Wi-Fi**（连到热点也算，但要能互访）；
2. Windows 首次运行会弹防火墙提示，选「允许访问」；若之前点过取消，需要手动放行 Python 的专用网络入站；
3. 手机浏览器打开该地址 → 抽签页；发起投票后把 `/vote/<code>` 链接发给同学。

排查：电脑自己能开、手机打不开，99% 是防火墙拦了入站，而不是代码问题。

## 7. 数据与备份

- 数据库文件 `data/*.db` 被 `.gitignore` 忽略（`data/`、`*.db`、`*.db-wal`、`*.db-shm`），**不会误提交**；
- 备份：停服务后直接复制 `data/campus_eats.db`；
- 迁移：把 `.db` 放到新机器的同一路径，启动即用，无需重新导入；
- 清空：删除 `data/campus_eats.db` 后重启，会按 `seed.py` 重建演示数据（导入的调研数据随之清空）；想回到「只有调研数据」的状态，删库后重跑一次导入即可，导入工具会清掉刚播种的演示菜。

## 8. 部署验收（本机实测）

| 项 | 方法 | 结果 |
|---|---|---|
| 干净环境装运行时依赖 | 全新 venv + `pip install --require-hashes -r requirements.lock` | 通过，7 个包按哈希装成功，约 7 秒 |
| 冷启动耗时（NFR-01，阈值 ≤10 秒） | 空库 + `--real all`，3 次 | 592 / 586 / 587 ms，3/3 成功 |
| 不依赖外网 | 代理指向死端口 `127.0.0.1:1` 后启动 | 577 ms 可访问，通过 |
| 本机访问 | `GET http://127.0.0.1:3313/` | 200 |
| 局域网访问 | `GET http://10.79.135.142:3313/` 与 `/api/campuses` | 200 / 200 |
| 全部组件走正式实现 | `--real all` 启动日志 | 6 个组件均为「正式实现」 |
| 导入后可查可抽 | 真实数据入库后调 `/api/venues`、`/api/dishes`、`/api/decisions` | 24 个 ms 窗口、抽签抽到真实菜品 |

数据来源与完整记录：`tests/reports/2026-12-11-E部署与真实数据导入验收.md`。

## 9. 数据合规

调研 CSV 只包含食堂窗口**公开张贴**的菜单名称与价格，不含姓名、学号、手机号、定位、人脸；`voter_token` / `client_id` 为随机串，不关联身份。原始照片与访谈记录按 `docs/01` §2.4.3 放共享盘，不进仓库。页面按 `source` 字段区分 `DEMO` / `SURVEY` / `TAKEOUT` 并显示来源，不把演示数据说成调研结果。

## 10. 公网部署（明确不做）

项目是「本机 / 局域网」形态（`docs/01` §2.3、`docs/04` §3），不提供公网部署。**如果**后续要放到公网，下面四件事缺一不可，否则不满足 NFR-03：

1. 反向代理 + HTTPS（TLS 1.2 以上），不要把 werkzeug 开发服务器直接暴露；
2. 管理后台与投票发起加鉴权——目前后台无登录，仅演示环境可信（`docs/06` §无账号）；
3. SQLite 改多连接或换服务型数据库，并关掉 `synchronous=FULL`，否则并发下 p95 会超 NFR-02；
4. 补限流与日志留存，防止投票接口被批量刷。

## 11. 已知限制

- `docs/04` 的 NFR-02（p95 ≤500 ms）在当前 SQLite 单连接 + `synchronous=FULL` 下不达标（实测 p95 1005 ms），瓶颈在数据访问层，不是部署方式；
- werkzeug 内置服务器不保持长连接，压测时客户端需主动断连（见 `tests/perf/loadtest.py` 注释）；
- 手机端实测依赖同一 Wi-Fi，本轮无第二台设备，仅以局域网 IP 从本机环回验证绑定成功。

## 12. 变更记录

| 版本 | 日期 | 责任人 | 变更 |
|---|---|---|---|
| v1.0 | 2026-12-11 | E | 首版：补 CR-04 要求的部署说明（形态、三步部署、参数、局域网、备份、实测数据、公网条款） |
