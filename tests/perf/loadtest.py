"""读路径并发压测脚本（NFR-02）。负责人：E（测试 / 运维）。

对应 docs/04 §3.1 的性能上下文：
- 部署形态：单机单进程 Flask，本机回环；
- 数据规模：2 校区、4 就餐点、12 道菜、1000 条决策、500 条评价、100 个投票房间；
- 并发量：10 个客户端，每个循环“抽签 → 查历史 → 查评分”，持续 60 秒；
- 指标：p95 ≤ 500ms，p99 ≤ 1000ms，错误率 < 1%。

用法：

    python tests/perf/loadtest.py                     # 默认 10 并发 60 秒
    python tests/perf/loadtest.py --seconds 20        # 先短跑一轮看机器吃得消不
    python tests/perf/loadtest.py --real repository   # 用正式 Repository（C 交付后）
    python tests/perf/loadtest.py --json out.json     # 原始数据留档

注意：
1. 这是脚本，不是 pytest 用例（文件名不以 test_ 开头），不会拖慢 `pytest`。
2. `--real` 为空时所有组件用参考实现（内存），结果代表“框架 + 服务层”的开销；
   换成 `--real repository,catalog,stats` 才包含 SQLite 的真实代价。两者不能混着报。
3. 抽签接口是写操作，压测期间决策数会增长，属预期。
"""
from __future__ import annotations

import argparse
import http.client
import json
import logging
import math
import os
import platform
import random
import socket
import struct
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from werkzeug.serving import WSGIRequestHandler, make_server

from campus_eats.model import Decision, DecisionMode, VoteOption, VoteRoom, seed
from campus_eats.web.api import create_app
from campus_eats.wiring import COMPONENTS, build

DISH_IDS = [d.id for d in seed.DISHES]
HOUR_MS = 3_600_000


class KeepAliveHandler(WSGIRequestHandler):
    """werkzeug 默认按 HTTP/1.0 应答，每个请求都关连接。

    压测时这会变成“建连 → 关连接”的抖动，60 秒内把 Windows 的临时端口
    （WinError 10048）耗尽，测到的是端口回收速度而不是接口性能。
    改成 HTTP/1.1 让连接复用，才谈得上 p95 / p99。
    """

    protocol_version = "HTTP/1.1"


def seed_data(system, decisions: int, reviews: int, rooms: int) -> None:
    now = system.clock.now_ms()
    by_id = {d.id: d for d in seed.DISHES}
    for i in range(decisions):
        dish = seed.DISHES[i % len(seed.DISHES)]
        system.repo.save_decision(Decision(
            decision_id=f"P{i:05d}", dish_id=dish.id, venue_id=dish.venue_id,
            mode=DecisionMode.WHEEL, created_at=now - i * HOUR_MS))
    for i in range(reviews):
        dish = seed.DISHES[i % len(seed.DISHES)]
        system.repo.add_review(dish.id, 1 + i % 5, "", f"压测{i}",
                               now - i * 60_000)
    for i in range(rooms):
        system.repo.save_vote_room(VoteRoom(
            code=f"R{i:05d}", title=f"压测投票{i}", creator="压测",
            options=(VoteOption("a", "选项 A"), VoteOption("b", "选项 B")),
            created_at=now - i * HOUR_MS, closes_at=now + HOUR_MS))
    assert by_id  # 保持对 seed 的引用，避免静态检查误判


def percentile(values: list[float], p: float) -> float:
    """最近秩法：p95 表示 95% 的请求都不慢于该值。"""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


class FastCloseConnection(http.client.HTTPConnection):
    """werkzeug 开发服务器不保持连接，每个请求都会新建 TCP 连接。

    Windows 的临时端口（默认 16384 个）+ TIME_WAIT 120 秒，跑满 60 秒会把端口耗尽
    （WinError 10048，测到的其实是端口回收速度）。这里给客户端 socket 设
    SO_LINGER(0)，关闭时直接 RST，不占 TIME_WAIT，让压测测到的是接口本身。
    """

    def connect(self) -> None:
        super().connect()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                             struct.pack("ii", 1, 0))


class Client:
    def __init__(self, host: str, port: int, rng: random.Random) -> None:
        self.host = host
        self.port = port
        self.rng = rng
        self.conn = FastCloseConnection(host, port, timeout=10)

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, float]:
        payload = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"} if payload else {}
        start = time.perf_counter()
        try:
            self.conn.request(method, path, body=payload, headers=headers)
            resp = self.conn.getresponse()
            resp.read()
            return resp.status, (time.perf_counter() - start) * 1000
        except Exception:
            self.conn.close()
            self.conn = FastCloseConnection(self.host, self.port, timeout=10)
            raise


def worker(client: Client, deadline: float, latencies: list[float],
           statuses: list[int], errors: list[str], stop: threading.Event) -> None:
    filters = {"campus_id": "nh", "meal_period": "LUNCH", "exclude_tags": ["辣"]}
    while time.perf_counter() < deadline and not stop.is_set():
        dish_id = client.rng.choice(DISH_IDS)
        for method, path, body in (
            ("POST", "/api/decisions", {"filters": filters, "mode": "WHEEL"}),
            ("GET", "/api/decisions?limit=20", None),
            ("GET", f"/api/dishes/{dish_id}/rating", None),
        ):
            try:
                status, ms = client.request(method, path, body)
            except Exception as exc:  # noqa: BLE001 - 压测要把任何连接层异常都计为错误
                errors.append(f"{method} {path}: {type(exc).__name__}: {exc}")
                continue
            latencies.append(ms)
            statuses.append(status)


def main() -> None:
    parser = argparse.ArgumentParser(description="NFR-02 并发压测")
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--clients", type=int, default=10)
    parser.add_argument("--port", type=int, default=3311)
    parser.add_argument("--real", default="", help="逗号分隔的正式实现组件，留空=全参考实现")
    parser.add_argument("--decisions", type=int, default=1000)
    parser.add_argument("--reviews", type=int, default=500)
    parser.add_argument("--rooms", type=int, default=100)
    parser.add_argument("--json", type=Path, default=None, help="把原始统计写到这个文件")
    args = parser.parse_args()

    real = set() if not args.real else ({c.strip() for c in args.real.split(",")
                                         if c.strip()})
    if "all" in real:                       # 与 run.py --real all 保持一致
        real = set(COMPONENTS)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)   # 别让访问日志刷屏
    rng = random.Random(2026)
    system = build(real, db_path=str(ROOT / "data" / "_perf.db"), rng=rng)
    seed_data(system, args.decisions, args.reviews, args.rooms)

    app = create_app(system)
    server = make_server("127.0.0.1", args.port, app, threaded=True,
                         request_handler=KeepAliveHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.5)

    print(f"服务：http://127.0.0.1:{args.port}｜组件："
          f"{'、'.join(sorted(real)) if real else '全部参考实现'}")
    print(f"数据：{args.decisions} 条决策 / {args.reviews} 条评价 / {args.rooms} 个投票房间")
    print(f"规模：{args.clients} 并发 × {args.seconds:g} 秒")

    warm = Client("127.0.0.1", args.port, random.Random(7))
    for _ in range(20):                                   # 预热：排除首请求建连抖动
        warm.request("POST", "/api/decisions", {"filters": {}, "mode": "WHEEL"})
        warm.request("GET", "/api/decisions?limit=20")

    latencies: list[float] = []
    statuses: list[int] = []
    errors: list[str] = []
    stop = threading.Event()
    deadline = time.perf_counter() + args.seconds
    started = time.time()

    with ThreadPoolExecutor(max_workers=args.clients) as pool:
        futures = [pool.submit(worker, Client("127.0.0.1", args.port,
                                              random.Random(100 + i)),
                               deadline, latencies, statuses, errors, stop)
                   for i in range(args.clients)]
        for future in futures:
            future.result()

    server.shutdown()
    elapsed = time.time() - started
    total = len(statuses)
    error_count = sum(1 for s in statuses if s >= 500) + len(errors)
    error_rate = error_count / total * 100 if total else 0.0

    p50, p95, p99 = (percentile(latencies, 50), percentile(latencies, 95),
                     percentile(latencies, 99))
    print("\n===== 结果 =====")
    print(f"请求总数 {total}｜耗时 {elapsed:.1f}s｜吞吐 {total / elapsed:.1f} req/s")
    print(f"延迟 p50 {p50:.1f}ms｜p95 {p95:.1f}ms｜p99 {p99:.1f}ms｜"
          f"最大 {max(latencies) if latencies else 0:.1f}ms")
    print(f"错误 {error_count} 次（{error_rate:.2f}%）")
    if errors:
        for line in errors[:5]:
            print(f"  ! {line}")
    verdict = p95 <= 500 and p99 <= 1000 and error_rate < 1
    print(f"判定：p95 ≤500ms / p99 ≤1000ms / 错误率 <1% → {'达标' if verdict else '未达标'}")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({
            "collected_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "components": sorted(real) or ["reference"],
            "machine": {
                "os": platform.platform(),
                "cpu_count": os.cpu_count(),
                "python": platform.python_version(),
            },
            "scale": {"clients": args.clients, "seconds": args.seconds,
                      "decisions": args.decisions, "reviews": args.reviews,
                      "rooms": args.rooms},
            "requests": total,
            "throughput_rps": round(total / elapsed, 1),
            "latency_ms": {"p50": round(p50, 1), "p95": round(p95, 1),
                           "p99": round(p99, 1),
                           "max": round(max(latencies), 1) if latencies else 0},
            "errors": error_count,
            "error_rate_pct": round(error_rate, 2),
            "verdict": "pass" if verdict else "fail",
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"原始统计已写入 {args.json}")


if __name__ == "__main__":
    main()
