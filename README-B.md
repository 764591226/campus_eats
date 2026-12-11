# B 模块交付说明

本分支交付「今天吃什么」的抽签服务、群体投票服务和组件组装。项目概况见 [项目 README](README.md)。

## 功能

| 模块 | 行为 |
| --- | --- |
| 抽签 | 按校区、地点、用餐时段、预算、菜品分类和标签筛选，支持排除指定菜品。默认跳过最近抽到过的菜，全部候选都曾抽到时会从原候选继续抽取。每次抽签记录主结果，并返回最多两个不重复的备选。 |
| 随机模式 | `WEIGHTED` 默认按评分和全站近 30 天抽中次数加权。传入 `UNIFORM` 时，主结果和备选均从当时剩余的候选中等概率抽取。 |
| 匿名历史 | 传入 8–64 个字符的 `client_id` 后，历史查询和最近抽到记录按客户端隔离。省略参数时使用全站记录。 |
| 群体投票 | 每个房间有一个六位分享码，可设置 2–8 个选项。同一个投票凭证可改票。到点后自动截止，也可手动结束。 |
| 平票处理 | 延期可选 10 或 30 分钟并保留选票。重投只带入并列选项，新房间开放 30 分钟并从零票开始。随机裁决从并列选项中选出一项，保留原始票数。 |

延期以原截止时间和操作时间中较晚的一个为起点。平票处理结果记录操作人和操作时间。

## 本地运行

在仓库根目录使用 Python 3.10 或更高版本。建议先激活项目虚拟环境。

```bash
python -m pip install -r requirements-dev.txt
python run.py --real decision,vote
```

打开 [本地首页](http://127.0.0.1:3200/)，即可试用抽签、创建投票和改票。`--real decision` 或 `--real vote` 可单独启用一个正式服务。上述启动方式使用内存仓库，进程重启后会重新加载种子数据。

匿名历史、纯随机和平票后续可以从 Python 服务调用。下面的例子会抽签一次并读取同一客户端的历史。

```python
from campus_eats.model import DecisionFilters
from campus_eats.wiring import build

system = build(real={"decision", "vote"})
result = system.decision.decide(
    DecisionFilters(campus_id="nh"),
    client_id="demo-client-01",
    weight_mode="UNIFORM",
)
print(result.winner.dish.name, result.reason)
print(system.decision.history(limit=3, client_id="demo-client-01"))
```

投票结束且平票时，可从同一个 `system.vote` 调用 `extend_room(code, operator, minutes)`、`rematch(code, operator)` 或 `tiebreak(code, operator)`。在返回的平票处理结果中，`resolution.new_room_code` 是新房间的分享码，`resolution.decided_option_id` 是随机裁决选中的选项。

## 测试

```bash
python -m pytest tests/contract/test_decision.py tests/contract/test_vote.py tests/integration/test_flow.py -k "not test_full_flow or reference"
python -m pytest -k reference
python -m pytest tests/api/test_api.py
```

在 Python 3.11 下，上述命令分别通过 51、67 和 12 项测试。目前全量正式联调会在 `SqliteRepository.initialize` 处报 `NotImplementedError`。[SQLite 仓库](campus_eats/model/repository.py)

## 代码入口与联调

| 文件 | 内容 |
| --- | --- |
| [decision_service.py](campus_eats/decision/decision_service.py) | 筛选、抽签、历史、投票和计票 |
| [interfaces.py](campus_eats/decision/interfaces.py) | 服务接口、匿名决策记录及平票处理的存储约定 |
| [wiring.py](campus_eats/wiring.py) | 正式组件选择和内存仓库组装 |
| [test_decision.py](tests/contract/test_decision.py)、[test_vote.py](tests/contract/test_vote.py)、[test_flow.py](tests/integration/test_flow.py) | 抽签与投票契约、现有 HTTP 接口联调和全量集成 |

- C 接入 `client_id` 持久化和按客户端查询，并实现平票操作记录的事务存储。[存储约定](campus_eats/decision/interfaces.py)
- A 接入 v0.3 请求字段和路由，并联调平票结果的 `resolution` 序列化。[接口契约第 6 节](docs/04-接口契约.md#6-教师反馈增补接口v02-草案待实现)
- D 接入随机模式、匿名历史和平票操作界面，并将抽签页相关文案统一为「最近抽到过」。[抽签页脚本](campus_eats/web/static/js/app.js)
