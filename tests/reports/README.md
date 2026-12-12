# tests/reports —— E 的测试与验收材料

> 负责人：E（测试 / 运维）。这里放**过程与结果材料**，不放代码。
> 为什么不在 `docs/`：`docs/**` 归 F，E 不改他人文件；这些材料由 F 汇总进
> `docs/09`（验收记录 / 缺陷登记）与 `docs/07 §3`（AI 参与记录）后再对外。

| 文件 | 内容 | 对应文档 |
|---|---|---|
| `2026-12-08-E验收与质量报告.md` | 本轮自动化结果、NFR-01/02/03/09 实测、09 §5 导入检查、09 §6.1 演示前检查 | `docs/09 §5–§6`、`docs/04 §2` |
| `2026-12-11-E启动环境与数据验收.md` | 环境声明与锁文件、NFR-01 冷启动 3 次、断网 / `--lan` 启动、09 §5 导入检查逐项结论（含 `updated_at` 修复） | `docs/09 §5–§6`、`docs/04 NFR-01`、`docs/05 CR-01/CR-04` |
| `2026-12-11-E部署与真实数据导入验收.md` | CR-04 部署说明落地（`DEPLOY.md`）、干净环境部署演练 7 项、真实调研数据（342 菜 / 22 窗口）导入验收、09 §5 与 10 §4 双清单结论、DEF-E-10～12 | `docs/05 CR-04`、`docs/09 §5`、`docs/10 §4`、`docs/04 NFR-01/NFR-10` |
| `2026-12-12-E-R3验收与投票验证.md` | 导入不播种 DEMO 的改动与验收、NFR-02 在 `--real all` 下重跑（p95 285.7ms 达标）、V-01～V-11 逐项结论、双端投票 | `docs/08 §5.2`、`docs/09 §3.4`、`docs/04 NFR-02` |
| `2026-12-08-缺陷与缺口登记.md` | E 范围的缺陷与缺口（DEF-E-01～13）+ 回归记录 | `docs/09 §4` |
| `2026-12-08-AI使用记录-E.md` | E 的 AI 参与记录 + 答辩自查口径 | `docs/07 §3` |
| `nfr02-loadtest-2026-12-08.json` | NFR-02 压测原始数据（参考实现基线） | `docs/04 §2 NFR-02` |
| `nfr02-loadtest-2026-12-12.json` | NFR-02 压测原始数据（`--real all`，p95 285.7ms / p99 315.6ms / 0 错误） | `docs/04 §2 NFR-02` |

## 复现方式

```bash
pytest -k reference                                          # 提交前必须全绿
pytest tests/tools/test_import_survey.py                     # 导入工具 15 项
python tools/import_survey.py surveys/survey-template.csv --dry-run
python tests/perf/loadtest.py --real all --seconds 60 --clients 10 \
       --json tests/reports/nfr02-loadtest-$(date +%F).json
```

- 压测两种口径要分开存：不带 `--real` 是参考实现（内存）基线，`--real all` 才是交付形态，**不能混着报**。
- 报告里的“未执行 / 未达标”是结论的一部分，不要为了好看改成“通过”。
