"""自動タスク（アプリのスケジュールで動くタスク）の一覧と状態。アプリのファイルを読むだけで、書かない。

情報源（どちらもアプリが書くファイル）：
  （アプリのデータ）/claude-code-sessions/*/*/scheduled-tasks.json … 予定（cron か1回の日時・有効かどうか・前回の実行）
  （アプリのデータ）/claude-code-sessions/*/*/local_*.json         … 実行1回ごとのセッション（scheduledTaskId が付く。server.AppSessions が読む）

状態（status）：
  attention … 要確認（予定の時刻に動いていない／実行が許可待ち・エラーで止まっている）
  ask       … 前回の実行が、返事や作業を待っている
  running   … 実行中
  ok        … 前回の実行が終わった
  waiting   … まだ一度も動いていない（次の予定を待っている）
  paused    … 止めてある（くり返しのタスクを無効にしてある）
  finished  … 1回きりのタスクで、実行済み
クラウドで動くタスクと、OS のスケジューラ（Windows のタスクスケジューラ・launchd・cron）は、ここには出ない（アプリのファイルに無いため）。
"""
import json
import os
import threading
import time
from datetime import datetime, timedelta

import osdep
import placing
from lang import T

PATTERN = "scheduled-tasks.json"   # 置き場は OS ごとに違う（osdep.app_data_roots）
LATE = 20 * 60   # 予定の時刻からこれだけたっても実行が無ければ「未実行」（アプリは数分ずらして始めるので、すぐには決めつけない）
RUNS = 5         # 動いているタスクで配信する、最近の実行の数
TEXT = 140       # 結果の1行の長さ
RANK = {"attention": 0, "ask": 1, "running": 2, "ok": 3, "waiting": 4, "paused": 5, "finished": 6}


# ---- cron（分 時 日 月 曜日）。アプリと同じく PC の時刻で読む ----
def _field(expr, lo, hi):
    out = set()
    for part in expr.split(","):
        step = 1
        if "/" in part:
            part, st = part.split("/", 1)
            step = int(st)
        if part in ("*", "?"):
            a, b = lo, hi
        elif "-" in part:
            a, b = (int(x) for x in part.split("-", 1))
        else:
            a = b = int(part)
        out.update(range(a, b + 1, step))
    return out


def parse_cron(expr):
    """→ {"m", "h", "dom", "mon", "dow", "dom_any", "dow_any"}。読めなければ None。"""
    try:
        m, h, dom, mon, dow = str(expr).split()
        c = {"m": sorted(_field(m, 0, 59)), "h": sorted(_field(h, 0, 23)), "dom": _field(dom, 1, 31), "mon": _field(mon, 1, 12),
             "dow": {x % 7 for x in _field(dow, 0, 7)}, "dom_any": dom in ("*", "?"), "dow_any": dow in ("*", "?"),
             "raw": (m, h, dom, mon, dow)}
        return c if c["m"] and c["h"] else None
    except (ValueError, AttributeError):
        return None


def _day_ok(c, d):
    if d.month not in c["mon"]:
        return False
    dom = d.day in c["dom"]
    dow = (d.weekday() + 1) % 7 in c["dow"]   # cron の曜日は 0＝日曜
    if c["dom_any"] or c["dow_any"]:
        return dom and dow
    return dom or dow                           # 日と曜日の両方を指定したときは、どちらかに合えば動く（cron の決まり）


def _scan(expr, ts, forward):
    c = parse_cron(expr)
    if not c:
        return None
    start = datetime.fromtimestamp(ts)
    times = [(h, m) for h in c["h"] for m in c["m"]]
    if not forward:
        times.reverse()
    for i in range(0, 800):
        d = start + timedelta(days=i if forward else -i)
        if not _day_ok(c, d):
            continue
        for h, m in times:
            t = datetime(d.year, d.month, d.day, h, m).timestamp()
            if (t > ts) if forward else (t <= ts):
                return t
    return None


def cron_next(expr, after):
    """after より後の、最初の予定の時刻"""
    return _scan(expr, after, True)


def cron_prev(expr, before):
    """before 以前の、いちばん近い予定の時刻"""
    return _scan(expr, before, False)




def describe(expr):
    """cron を言葉に（よくある形だけ。それ以外は cron のまま）"""
    c = parse_cron(expr)
    if not c:
        return str(expr or "")
    m, h, dom, mon, dow = c["raw"]
    if len(c["h"]) != 1 or len(c["m"]) != 1 or mon != "*":
        return str(expr)
    at = f"{c['h'][0]}:{c['m'][0]:02d}"
    if c["dom_any"] and c["dow_any"]:
        return T("毎日 {at}", at=at)
    if c["dom_any"]:
        days = sorted(c["dow"])
        if days == [1, 2, 3, 4, 5]:
            return T("平日 {at}", at=at)
        youbi = T("日,月,火,水,木,金,土").split(",")
        return T("毎週{days}曜 {at}", days=T("・").join(youbi[d] for d in days), at=at)
    if c["dow_any"]:
        return T("毎月{dom}日 {at}", dom=dom.replace("-", T("〜")).replace(",", T("・")), at=at)
    return str(expr)


# ---- 予定のファイル ----
def _iso(s):
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


_cache = {"at": 0.0, "tasks": [], "mtimes": (), "lock": threading.Lock()}
_desc = {}  # SKILL.md のパス → (更新日時, 説明)


def _description(path):
    """SKILL.md の先頭（frontmatter）の description"""
    try:
        m = os.path.getmtime(path)
    except (OSError, TypeError):
        return ""
    if _desc.get(path, (None,))[0] != m:
        text = ""
        try:
            with open(path, encoding="utf-8") as f:
                for i, line in enumerate(f):
                    if i > 12:
                        break
                    if line.startswith("description:"):
                        text = line.split(":", 1)[1].strip().strip("\"'")
                        break
        except OSError:
            pass
        _desc[path] = (m, text)
    return _desc[path][1]


def load():
    """予定の一覧（20秒に1回だけ読み直す）。→ (タスクの list, ファイルの更新日時の tuple)"""
    with _cache["lock"]:
        if time.time() - _cache["at"] < 20:
            return _cache["tasks"], _cache["mtimes"]
        tasks, mtimes = [], []
        for p in sorted(osdep.app_files(PATTERN)):
            try:
                mtimes.append(os.path.getmtime(p))
                with open(p, encoding="utf-8") as f:
                    rows = json.load(f).get("scheduledTasks") or []
            except (OSError, ValueError, AttributeError):
                continue
            for r in rows:
                if not isinstance(r, dict) or not r.get("id"):
                    continue
                fire = r.get("fireAt")
                tasks.append({
                    "id": str(r["id"]), "title": str(r.get("displayName") or r["id"]), "enabled": bool(r.get("enabled")),
                    "cron": r.get("cronExpression") or None, "fire_at": fire / 1000 if isinstance(fire, (int, float)) else None,
                    "created_at": (r.get("createdAt") or 0) / 1000, "last_at": _iso(r.get("lastRunAt")),
                    "cwd": r.get("cwd") or "", "path": r.get("filePath") or "",
                })
        _cache.update(at=time.time(), tasks=tasks, mtimes=tuple(mtimes))
        return tasks, _cache["mtimes"]


def _due(t, now):
    """→ (いちばん近い過去の予定, 次の予定)。無効なタスクは次の予定なし"""
    if t["cron"]:
        return cron_prev(t["cron"], now), (cron_next(t["cron"], now) if t["enabled"] else None)
    f = t["fire_at"]
    if f is None:
        return None, None
    return (f, None) if f <= now else (None, f if t["enabled"] else None)


def signature(now):
    """時間がたつだけで変わること（次の予定が進む・予定の時刻を過ぎて「未実行」になる）の印。実行の状態はセッションの変化として届く"""
    tasks, mtimes = load()
    sig = []
    for t in tasks:
        if t["enabled"]:
            prev, nxt = _due(t, now)
            sig.append((t["id"], nxt, bool(prev and now - prev > LATE)))
    return mtimes, tuple(sig)


# ---- 状態 ----
def _last_at(t, runs):
    """最後に実行が始まった時刻（実行のセッションと、予定のファイルの記録の新しいほう）"""
    return max([r["at"] for r in runs[:1]] + [t["last_at"] or 0]) or None


def _is_missed(t, last_at, prev, now):
    """予定の時刻（prev）から LATE 以上たっても、それより後に始まった実行が無い。タスクを作る前の予定は数えない"""
    return bool(t["enabled"] and prev and now - prev > LATE and (last_at or 0) < prev - 60 and t["created_at"] < prev)


def missed(now, runs_by_task):
    """予定の時刻に動いていない自動タスク（通知用）。→ [{"id", "title", "due", "when"}]"""
    out = []
    for t in load()[0]:
        prev = _due(t, now)[0]
        if _is_missed(t, _last_at(t, runs_by_task.get(t["id"]) or []), prev, now):
            out.append({"id": t["id"], "title": t["title"], "due": prev, "when": _fmt(prev, now)})
    return out


def _clip(text):
    line = next((x.strip() for x in str(text or "").split("\n") if x.strip()), "")
    return line if len(line) <= TEXT else line[:TEXT - 1] + "…"


def _run_status(run, board):
    """実行1回の状態 → (status, 見出し, 結果の1行, ボードに出ているセッションのID)"""
    s = board.get(run["cli"]) or board.get(run.get("last_cli"))
    fallback = _clip(run.get("wrap") or run.get("detail"))
    if s and s.get("kind"):
        sid = s["session_id"]
        if s["kind"] == "attention":
            return "attention", s.get("label") or T("要対応"), _clip(s.get("detail")), sid
        if s["kind"] == "running":
            return "running", s.get("label") or T("実行中"), _clip(s.get("detail")), sid
        text = _clip(s.get("ask")) or fallback or _clip(s.get("hint"))
        if s["kind"] == "idle" and s.get("need") == "ask":
            return "ask", s.get("label") or T("返事が必要"), text, sid
        return "ok", T("完了"), text, sid
    # ボードに出ていない（古い・非表示）実行は、アプリが付けた要約から
    if run.get("category") == "blocked":
        return "ask", T("対応待ち"), _clip(run.get("needs")) or fallback, None
    return "ok", T("完了"), fallback, None


def build(now, runs_by_task, board):
    """配信する自動タスクの一覧。runs_by_task＝タスクID → 実行（新しい順）、board＝セッションID → ボードのセッション"""
    out = []
    for t in load()[0]:
        runs = runs_by_task.get(t["id"]) or []
        seen = [dict(zip(("status", "label", "text", "session_id"), _run_status(r, board)), at=r["at"]) for r in runs[:RUNS]]
        prev, nxt = _due(t, now)
        last_at = _last_at(t, runs)
        once = not t["cron"]
        latest = seen[0] if seen else None
        if not t["enabled"]:
            status, label = ("finished", T("実行済み")) if once and last_at else ("paused", T("停止中"))
            note = latest["text"] if latest else ""
        else:
            if latest and latest["status"] in ("attention", "running"):
                status, label, note = latest["status"], latest["label"], latest["text"]
            elif _is_missed(t, last_at, prev, now):
                status, label = "attention", T("未実行")
                note = T("{when} の予定で動いていません（PC の休止・アプリの終了・タスクの読み込み失敗など）", when=_fmt(prev, now))
            elif latest:
                status, label, note = latest["status"], latest["label"], latest["text"]
            else:
                status, label, note = "waiting", T("待機中"), T("まだ一度も動いていません")
        active = status not in ("paused", "finished")
        out.append({
            "id": t["id"], "title": t["title"], "case": placing.case_of(t["title"], t["cwd"]), "project": placing.project_of(t["cwd"]),
            "cwd": t["cwd"], "path": t["path"], "description": _description(t["path"]), "enabled": t["enabled"], "once": once,
            "schedule": describe(t["cron"]) if t["cron"] else T("1回"),
            "next_at": nxt, "last_at": last_at, "status": status, "label": label, "note": note,
            "session_id": latest["session_id"] if latest else None, "run_count": len(runs),
            "runs": seen if active else seen[:1],
        })
    out.sort(key=lambda a: (RANK.get(a["status"], 9),
                            (a["next_at"] or 9e12) if RANK.get(a["status"], 9) < 5 else -(a["last_at"] or 0), a["title"]))
    return out


def _fmt(ts, now):
    d, n = datetime.fromtimestamp(ts), datetime.fromtimestamp(now)
    days = (n.date() - d.date()).days
    day = T("今日") if days == 0 else T("昨日") if days == 1 else f"{d.month}/{d.day}"
    return f"{day} {d.hour}:{d.minute:02d}"
