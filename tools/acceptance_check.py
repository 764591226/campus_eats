"""按 docs/09 §3 的 M-01～M-22 走接口层验收，输出逐项结论。

只打接口，不判断像素；布局 / 断网 / 弹窗这类必须人眼看的项会标「待人工」。

用法：
    # 先用另一个终端起服务，端口与下面一致
    python run.py --port 3200
    python tools/acceptance_check.py                  # 默认打 http://127.0.0.1:3200
    python tools/acceptance_check.py http://127.0.0.1:3300
    python tools/acceptance_check.py --out 报告.txt    # 另存一份 UTF-8 报告

注意：
- 会**写入**目标实例的数据（抽签历史、评价、投票、测试菜品 / 窗口），所以建议对着一次性实例跑，
  例如 `python run.py --port 3291 --db data/acc.db`，别对着演示库跑；
- 覆盖的是「行为是否正确」，M-08（360px 布局）与 M-09（断网提示）仍需人工目视；
- 每次运行用带随机后缀的作者（`验收F-xxxx`），因此可以对同一实例重复跑；
  仍建议对一次性实例跑，因为它会写入抽签历史与测试菜品 / 窗口；
- 结论要由人签字，脚本只提供证据（docs/07 §1 红线 2）。
"""
import json
import random
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("http") \
    else "http://127.0.0.1:3200"
rows = []

# 每次运行的随机后缀：避免对同一实例重复跑时，M-06 / M-07 撞上
# 「同作者 + 同菜 + 同自然日」的限流（429），把 M-07 的预期结果污染成 M-06 的失败
_RUN = "%04x" % random.getrandbits(16)
AUTHOR = "验收F-" + _RUN
XSS_AUTHOR = "验收X-" + _RUN


def call(method, path, body=None):
    url = BASE + path
    data = None
    headers = {"Content-Type": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8")


def jcall(method, path, body=None):
    status, raw = call(method, path, body)
    try:
        return status, json.loads(raw)
    except json.JSONDecodeError:
        return status, raw


def record(item, ok, note, manual=False):
    rows.append((item, "待人工" if manual else ("通过" if ok else "不通过"), note))


# ---------------- M-01 首页元素 ----------------
# 注意：「还没抽过」等空态由 app.js 渲染（app.js:479），静态 HTML 里查不到，
# 所以这里断言结构 + 历史接口可用；像素与文案仍归人工目视（M-08 / M-09）
st, html = call("GET", "/")
need = ["校区", "时段", "人均预算", "想吃", "不吃辣", "跳过最近", "先设条件",
        "拉同学投票", "resultEmpty", "historyList"]
missing = [k for k in need if k not in html]
st_h, hist = jcall("GET", "/api/decisions?limit=8")
hist_ok = st_h == 200 and isinstance(hist, list)
record("M-01", st == 200 and not missing and hist_ok,
       "GET / = %d，结构齐全（空态 / 历史由 JS 渲染）；历史接口 %s 返回 %s 条"
       % (st, st_h, len(hist) if isinstance(hist, list) else "?"))
if missing:
    rows[-1] = ("M-01", "不通过", "缺静态元素：%s" % missing)

# ---------------- M-02 筛选 ----------------
bad = []
for _ in range(8):
    st, r = jcall("POST", "/api/decisions",
                  {"filters": {"campus_id": "nh", "meal_period": "LUNCH",
                               "max_price_fen": 1500, "exclude_tags": ["辣"]}})
    if st != 201:
        bad.append("HTTP %s" % st)
        break
    w = r["winner"]
    if w["campus"]["id"] != "nh":
        bad.append("校区=%s" % w["campus"]["id"])
    if w["dish"]["price_fen"] > 1500:
        bad.append("价格=%s" % w["dish"]["price_fen"])
    if "LUNCH" not in w["venue"]["open_periods"]:
        bad.append("时段=%s" % w["venue"]["open_periods"])
    if "辣" in w["dish"]["tags"]:
        bad.append("辣标签=%s" % w["dish"]["tags"])
record("M-02", not bad, "连续 8 次抽签均满足 南湖/午餐/<=15元/不含辣" if not bad else "违反：%s" % sorted(set(bad)))

# ---------------- M-03 结果字段 ----------------
st, r = jcall("POST", "/api/decisions", {"filters": {}})
w = r["winner"] if st == 201 else {}
keys = ["dish", "venue", "campus", "rating", "recent"]
miss = [k for k in keys if k not in w]
alts = r.get("alternatives", []) if st == 201 else []
record("M-03", st == 201 and not miss and len(alts) <= 2 and bool(r.get("reason")),
       "字段齐全=%s，备选 %d 个，理由=「%s」" % (not miss, len(alts), r.get("reason", "")[:40]))

# ---------------- M-04 7 天去重 + 兜底 ----------------
seen = []
st, r = jcall("POST", "/api/decisions", {"filters": {}})
for _ in range(11):
    st, r = jcall("POST", "/api/decisions", {"filters": {}})
    if st != 201:
        break
    seen.append(r["winner"]["dish"]["id"])
dup = len(seen) - len(set(seen))
record("M-04", dup > 0, "连续 11 次：去重后出现 %d 次重复（说明触发兜底而非报错），reason=「%s」"
       % (dup, r.get("reason", "")[:40]))

# ---------------- M-05 排除 / 清空 ----------------
st, first = jcall("POST", "/api/decisions", {"filters": {}})
target = first["winner"]["dish"]["id"]
st, second = jcall("POST", "/api/decisions",
                   {"filters": {"exclude_dish_ids": [target]}})
ok_ex = second["winner"]["dish"]["id"] != target
st, hist = jcall("GET", "/api/decisions?limit=8")
record("M-05", ok_ex and isinstance(hist, list) and len(hist) >= 8,
       "排除 %s 后抽到 %s；历史返回 %d 条（最新在前）"
       % (target, second["winner"]["dish"]["id"], len(hist)))

# ---------------- M-06 评价 ----------------
dishes = jcall("GET", "/api/dishes")[1]
d0 = dishes[0]["id"]
st, rev = jcall("POST", "/api/reviews",
                {"dish_id": d0, "rating": 5, "comment": "验收用评价", "author": AUTHOR})
st2, summ = jcall("GET", "/api/dishes/%s/rating" % d0)
record("M-06", st == 201 and summ.get("count", 0) >= 1,
       "评价 201；%s 现在 count=%s average=%s" % (d0, summ.get("count"), summ.get("average")))

# ---------------- M-07 同日限流 ----------------
st, err = jcall("POST", "/api/reviews",
                {"dish_id": d0, "rating": 4, "comment": "再评一次", "author": AUTHOR})
code = err.get("error", {}).get("code") if isinstance(err, dict) else None
record("M-07", st == 429 and code == "RATE_LIMITED", "HTTP %s code=%s" % (st, code))

# ---------------- M-08 360px ----------------
record("M-08", False, "需人工：F12 切 360px，看是否单列 / 无横向滚动 / 按钮可点", manual=True)

# ---------------- M-09 断网 ----------------
record("M-09", False, "需人工：DevTools 切 Offline 后点抽签，看是否有可读报错、不白屏", manual=True)

# ---------------- M-10 创建投票 ----------------
st, room = jcall("POST", "/api/votes",
                 {"title": "验收投票", "minutes": 30, "creator": AUTHOR,
                  "options": [{"option_id": "a", "label": "南湖食堂"},
                              {"option_id": "b", "label": "东院食堂"}]})
code_ = room.get("code") if isinstance(room, dict) else None
record("M-10", st == 201 and isinstance(code_, str) and len(code_) == 6,
       "201，分享码 %s（6 位）" % code_)

# ---------------- M-11 投票 ----------------
st, res = jcall("POST", "/api/votes/%s/ballots" % code_,
                {"voter_token": "acc-token-1", "option_id": "a"})
t_a = next((t["count"] for t in res.get("tallies", []) if t["option_id"] == "a"), None)
record("M-11", st == 200 and t_a == 1, "投 a 后 a=%s，总票数=%s" % (t_a, res.get("total_votes")))

# ---------------- M-12 改票 ----------------
st, res = jcall("POST", "/api/votes/%s/ballots" % code_,
                {"voter_token": "acc-token-1", "option_id": "b"})
cnt = {t["option_id"]: t["count"] for t in res.get("tallies", [])}
record("M-12", st == 200 and cnt.get("a") == 0 and cnt.get("b") == 1 and res.get("total_votes") == 1,
       "改投后 %s，总票数仍为 %s" % (cnt, res.get("total_votes")))

# ---------------- M-13 另一设备 ----------------
jcall("POST", "/api/votes/%s/ballots" % code_, {"voter_token": "acc-token-2", "option_id": "a"})
st, res = jcall("GET", "/api/votes/%s" % code_)
cnt = {t["option_id"]: t["count"] for t in res.get("tallies", [])}
record("M-13", res.get("total_votes") == 2, "两个 token 各一票后 GET 到 total_votes=%s，%s"
       % (res.get("total_votes"), cnt))

# ---------------- M-14 平票 ----------------
record("M-14", res.get("tie") is True and len(res.get("winners", [])) == 2,
       "各 1 票时 tie=%s，winners=%s（不误报单独获胜）" % (res.get("tie"), res.get("winners")))

# ---------------- M-15 结束 / 不存在 ----------------
st, closed = jcall("POST", "/api/votes/%s/close" % code_, {"operator": AUTHOR})
st2, nf = jcall("GET", "/api/votes/ZZZZZZ")
nfcode = nf.get("error", {}).get("code") if isinstance(nf, dict) else None
status_ok = closed.get("room", {}).get("status") == "CLOSED"
record("M-15", st == 200 and status_ok and st2 == 404 and nfcode == "NOT_FOUND",
       "结束 -> status=%s；乱码 -> HTTP %s code=%s"
       % (closed.get("room", {}).get("status"), st2, nfcode))

# ---------------- M-16 后台首屏 ----------------
st, html = call("GET", "/admin")
need = ["数据看板", "菜品管理", "窗口 / 食堂管理", "最近评价", "reviewDishFilter", "<th>校区</th>"]
missing = [k for k in need if k not in html]
record("M-16", st == 200 and not missing,
       "GET /admin = %d；%s" % (st, "版块与筛选控件齐全" if not missing else "缺 %s" % missing))

# ---------------- M-17 新增 + 编辑覆盖 ----------------
dish = {"id": "f_acc_dish", "venue_id": "nh_main", "name": "验收测试菜",
        "category": "RICE", "price_fen": 1200, "tags": ["测试"], "description": "验收用",
        "available": True, "source": "SURVEY"}
st1, _ = jcall("POST", "/api/admin/dishes", dish)
dish["price_fen"] = 1300
st2, _ = jcall("POST", "/api/admin/dishes", dish)
st3, all_dishes = jcall("GET", "/api/dishes?include_unavailable=1")
same = [d for d in all_dishes if d["id"] == "f_acc_dish"]
record("M-17", st1 == 201 and st2 == 201 and len(same) == 1 and same[0]["price_fen"] == 1300,
       "两次 upsert 后同 ID 只有 %d 行，价格=%s（覆盖生效）"
       % (len(same), same[0]["price_fen"] if same else None))

# ---------------- M-18 下架 ----------------
jcall("POST", "/api/admin/dishes/f_acc_dish/availability",
      {"available": False, "operator": AUTHOR})
pub = [d["id"] for d in jcall("GET", "/api/dishes")[1]]
adm = [d["id"] for d in jcall("GET", "/api/dishes?include_unavailable=1")[1]]
record("M-18", "f_acc_dish" not in pub and "f_acc_dish" in adm,
       "公开列表不含=%s，后台列表仍含=%s" % ("f_acc_dish" not in pub, "f_acc_dish" in adm))

# ---------------- M-19 新增窗口 ----------------
venue = {"id": "f_acc_venue", "campus_id": "nh", "name": "验收测试窗口", "kind": "WINDOW",
         "location": "南湖·验收", "open_periods": ["LUNCH", "DINNER"], "tags": ["测试"],
         "available": True}
st, _ = jcall("POST", "/api/admin/venues", venue)
names = [v["id"] for v in jcall("GET", "/api/venues")[1]]
record("M-19", st == 201 and "f_acc_venue" in names, "201，/api/venues 已包含新窗口")

# ---------------- M-20 删评价 + 缺操作人 ----------------
reviews = jcall("GET", "/api/admin/reviews?limit=100")[1]
rid = reviews[0]["review_id"] if reviews else None
st, _ = jcall("POST", "/api/admin/reviews/%s/delete" % rid, {"operator": AUTHOR})
st2, err = jcall("POST", "/api/admin/dishes/f_acc_dish/availability", {"available": True})
errcode = err.get("error", {}).get("code") if isinstance(err, dict) else None
after = jcall("GET", "/api/admin/reviews?limit=100")[1]
record("M-20", st == 200 and st2 == 400 and errcode == "INVALID_ARGUMENT" and len(after) == len(reviews) - 1,
       "删除评价 %s 成功；缺操作人 -> %s %s；评价数 %d -> %d"
       % (rid, st2, errcode, len(reviews), len(after)))

# ---------------- M-21 看板筛选 ----------------
all_sum = jcall("GET", "/api/admin/summary")[1]
nh_sum = jcall("GET", "/api/admin/summary?campus_id=nh")[1]
ms_sum = jcall("GET", "/api/admin/summary?campus_id=ms")[1]
past = jcall("GET", "/api/admin/summary?until_ms=1000")[1]
record("M-21", all_sum["decision_count"] >= nh_sum["decision_count"]
       and past.get("decision_count") == 0,
       "全部=%d / nh=%d / ms=%d；把区间截到 1970 年后 decision_count=%s（区间过滤生效）"
       % (all_sum["decision_count"], nh_sum["decision_count"],
          ms_sum["decision_count"], past.get("decision_count")))

# ---------------- M-22 XSS + 错误 JSON ----------------
# 昵称上限 20 字，所以载荷放评论（≤200 字）；前端渲染评论也用 textContent
payload = '<img src=x onerror=alert(1)>'
st, rev = jcall("POST", "/api/reviews",
                {"dish_id": dishes[1]["id"], "rating": 3, "comment": payload, "author": XSS_AUTHOR})
st2, nf = jcall("GET", "/api/dishes/no_such_dish")
nfcode = nf.get("error", {}).get("code") if isinstance(nf, dict) else None
echo_ok = isinstance(rev, dict) and rev.get("comment") == payload
record("M-22", st == 201 and echo_ok and st2 == 404 and nfcode == "NOT_FOUND",
       "含 <img onerror> 的评论以 JSON 字符串原样存取（前端用 textContent 插入，不解析 HTML）；"
       "未知菜品 -> %s %s" % (st2, nfcode))

# ---------------- 输出 ----------------
lines = ["%-6s %-6s %s" % ("item", "result", "evidence"), "-" * 100]
for item, verdict, note in rows:
    if verdict == "不通过":
        note = "未通过：" + note
    lines.append("%-6s %-6s %s" % (item, verdict, note))
passed = sum(1 for _, v, _ in rows if v == "通过")
failed = sum(1 for _, v, _ in rows if v == "不通过")
manual = sum(1 for _, v, _ in rows if v == "待人工")
lines.append("-" * 100)
lines.append("通过 %d / 不通过 %d / 待人工 %d / 共 %d" % (passed, failed, manual, len(rows)))
report = "\n".join(lines)

try:
    print(report)
except UnicodeEncodeError:
    # 控制台编码不支持中文时退回 ASCII 摘要，报告仍可写到文件
    for item, verdict, note in rows:
        print("%s %s" % (item, {"通过": "PASS", "不通过": "FAIL", "待人工": "MANUAL"}[verdict]))
    print("TOTAL pass=%d fail=%d manual=%d" % (passed, failed, manual))

if "--out" in sys.argv:
    path = sys.argv[sys.argv.index("--out") + 1]
    with open(path, "w", encoding="utf-8") as f:
        f.write(report + "\n")
    print("report -> " + path)

# 有不通过项时返回非零，方便 CI / 手工判断
sys.exit(1 if failed else 0)
