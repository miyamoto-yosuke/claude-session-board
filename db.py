"""セッションボードの共有ストレージ（SQLite）。hook.py / server.py / nexttask.py から使う。"""
import json
import os
import re
import time
import sqlite3

from lang import T

HOME = os.path.expanduser("~")
STATUS_DIR = os.environ.get("SESSION_BOARD_DIR") or os.path.join(HOME, ".claude", "status")
DB_PATH = os.path.join(STATUS_DIR, "board.db")
PROJECTS_DIR = os.path.join(HOME, ".claude", "projects")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  session_id TEXT PRIMARY KEY,
  cwd TEXT,
  transcript_path TEXT,
  state TEXT NOT NULL,            -- running / permission / idle / ended
  detail TEXT,                    -- いま何をしているか（ツール名、通知の文面など）
  first_prompt TEXT,              -- タイトルがまだ無いときの代わり
  hint TEXT,                      -- 応答完了時の最後の応答の末尾
  started_at REAL,
  updated_at REAL,
  prompt_at REAL,                 -- 直近の指示を受けた時刻（実行時間の起点）
  ended_at REAL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT,
  event TEXT,
  detail TEXT,
  ts REAL
);
CREATE INDEX IF NOT EXISTS events_session ON events(session_id, ts);
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id TEXT,                -- NULL = 受信箱
  text TEXT NOT NULL,
  done INTEGER NOT NULL DEFAULT 0,
  created_at REAL,
  done_at REAL
);
CREATE TABLE IF NOT EXISTS hidden_sessions (session_id TEXT PRIMARY KEY, ts REAL);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v INTEGER);
INSERT OR IGNORE INTO meta VALUES ('rev', 0);
"""


def long_path(p):
    """Windows の 260 文字制限を超えるパス（デスクトップアプリのセッションに多い）も開けるようにする。"""
    if os.name != "nt" or not p:
        return p
    p = os.path.abspath(p)
    return p if p.startswith("\\\\?\\") else "\\\\?\\" + p


def connect():
    os.makedirs(STATUS_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=5, isolation_level=None)
    con.row_factory = sqlite3.Row
    version = con.execute("PRAGMA user_version").fetchone()[0]
    if version == 0:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        version = 1
        con.execute("PRAGMA user_version=1")
    if version < 2:
        # 星マーク（重要なセッション）
        con.execute("CREATE TABLE IF NOT EXISTS starred (session_id TEXT PRIMARY KEY, ts REAL)")
        con.execute("PRAGMA user_version=2")
    if version < 3:
        # 星は 1〜3 の段階
        cols = [r[1] for r in con.execute("PRAGMA table_info(starred)")]
        if "level" not in cols:
            con.execute("ALTER TABLE starred ADD COLUMN level INTEGER NOT NULL DEFAULT 1")
        con.execute("PRAGMA user_version=3")
    if version < 4:
        # タスクの重要（★）と期限（YYYY-MM-DD）
        cols = [r[1] for r in con.execute("PRAGMA table_info(tasks)")]
        if "important" not in cols:
            con.execute("ALTER TABLE tasks ADD COLUMN important INTEGER NOT NULL DEFAULT 0")
        if "due" not in cols:
            con.execute("ALTER TABLE tasks ADD COLUMN due TEXT")
        con.execute("PRAGMA user_version=4")
    if version < 5:
        # 「あとで」（バックログ）。それまでの受信箱（セッションに付いていない未完了のメモ）は「あとで」に移す
        cols = [r[1] for r in con.execute("PRAGMA table_info(tasks)")]
        if "later" not in cols:
            con.execute("ALTER TABLE tasks ADD COLUMN later INTEGER NOT NULL DEFAULT 0")
            con.execute("UPDATE tasks SET later = 1 WHERE session_id IS NULL AND done = 0")
        con.execute("PRAGMA user_version=5")
    if version < 6:
        # 手で決める並び順（小さいほど上）。同じ星の数の中だけで使う。今あるものは新しい順にしておく
        cols = [r[1] for r in con.execute("PRAGMA table_info(tasks)")]
        if "position" not in cols:
            con.execute("ALTER TABLE tasks ADD COLUMN position REAL")
            con.execute("UPDATE tasks SET position = -created_at")
        con.execute("PRAGMA user_version=6")
    if version < 7:
        # 余力タスク（⚡）と、▶ でセッションへ送った記録。アプリのセッションID（送り先）と使用量の置き場所
        cols = [r[1] for r in con.execute("PRAGMA table_info(tasks)")]
        for name, decl in (("spare", "INTEGER NOT NULL DEFAULT 0"), ("send_state", "TEXT"),
                           ("sent_at", "REAL"), ("send_error", "TEXT")):
            if name not in cols:
                con.execute(f"ALTER TABLE tasks ADD COLUMN {name} {decl}")
        con.execute("CREATE TABLE IF NOT EXISTS app_sessions (session_id TEXT PRIMARY KEY, app_id TEXT, link TEXT, ts REAL)")
        con.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT, ts REAL)")
        con.execute("PRAGMA user_version=7")
    if version < 8:
        # 送り先の表に、セッションの名前とフォルダ（まだ一度も動いていないセッションをボードに出すため）
        cols = [r[1] for r in con.execute("PRAGMA table_info(app_sessions)")]
        for name in ("title", "cwd"):
            if name not in cols:
                con.execute(f"ALTER TABLE app_sessions ADD COLUMN {name} TEXT")
        con.execute("PRAGMA user_version=8")
    if version < 9:
        # アプリ側のセッション名（パネルがアプリの一覧から読んで送る）。フォーク後に付けた名前はログに残らないため
        con.execute("CREATE TABLE IF NOT EXISTS app_titles(app_id TEXT PRIMARY KEY, title TEXT, ts REAL)")
        con.execute("PRAGMA user_version=9")
    if version < 10:
        # 裏で動かしている作業（run_in_background のコマンドやエージェント）。終わると会話ログに <task-id> の通知が入る
        con.execute("CREATE TABLE IF NOT EXISTS bg_tasks(session_id TEXT, task_id TEXT, label TEXT, started_at REAL,"
                    " log_offset INTEGER, done_at REAL, PRIMARY KEY(session_id, task_id))")
        con.execute("PRAGMA user_version=10")
    if version < 11:
        # 「確認済み」（完了した応答を見た印）。次の指示や次の応答が来たら消す
        con.execute("CREATE TABLE IF NOT EXISTS acks(session_id TEXT PRIMARY KEY, ts REAL)")
        con.execute("PRAGMA user_version=11")
    if version < 12:
        # 最後の応答の1行要約（summarize.py）。state: pending（まだ）→ done（済み）/ error（3回試して読めなかった）
        con.execute("CREATE TABLE IF NOT EXISTS summaries(session_id TEXT PRIMARY KEY, stamp REAL, text TEXT, state TEXT,"
                    " kind TEXT, ask TEXT, asks TEXT, claimed_at REAL, tries INTEGER NOT NULL DEFAULT 0, done_at REAL, error TEXT)")
        con.execute("PRAGMA user_version=12")
    if version < 13:
        # 分け方を手で直した印（'ask'＝返事・作業が必要へ、'read'＝読むだけへ）。次の応答で要約ごと作り直される
        cols = [r[1] for r in con.execute("PRAGMA table_info(summaries)")]
        if "forced" not in cols:
            con.execute("ALTER TABLE summaries ADD COLUMN forced TEXT")
        con.execute("PRAGMA user_version=13")
    if version < 14:
        # ▶ で送った ⚡ タスクは「済み」にする（送ったあとも未完了のまま残り、セッションが「やり残し」に見えていた）。
        # 今日チェックした扱いにして、タスク欄の「済みにしたもの」から24時間は元に戻せるようにする
        con.execute("UPDATE tasks SET done = 1, done_at = ? WHERE send_state = 'sent' AND done = 0", (time.time(),))
        con.execute("PRAGMA user_version=14")
    if version < 15:
        # Fable 待ち：使えるようになったら取り掛かるタスク（model = 'fable'）。ほかのモデルにも使えるよう、印ではなく名前で持つ
        cols = [r[1] for r in con.execute("PRAGMA table_info(tasks)")]
        if "model" not in cols:
            con.execute("ALTER TABLE tasks ADD COLUMN model TEXT")
        con.execute("PRAGMA user_version=15")
    if version < 16:
        # 作業名（そのセッションが何の作業か。summarize.py）。要約と違い、次の指示を出しても消さない
        con.execute("CREATE TABLE IF NOT EXISTS topics(session_id TEXT PRIMARY KEY, topic TEXT, ts REAL,"
                    " claimed_at REAL, tries INTEGER NOT NULL DEFAULT 0)")
        con.execute("PRAGMA user_version=16")
    if version < 17:
        # 整理タブ（triage.py）：最後に動かした時刻、「このまま」などと決めた時刻とそのときの理由、「やめる」で閉じた印
        cols = [r[1] for r in con.execute("PRAGMA table_info(tasks)")]
        for name, decl in (("touched_at", "REAL"), ("kept_at", "REAL"), ("kept_kind", "TEXT"),
                           ("dropped", "INTEGER NOT NULL DEFAULT 0")):
            if name not in cols:
                con.execute(f"ALTER TABLE tasks ADD COLUMN {name} {decl}")
        con.execute("PRAGMA user_version=17")
    return con


BG_MAX_AGE = 12 * 3600  # これより長く終わりの知らせが無い裏の作業は、終わったものとみなす


def bg_pending(con, sid, transcript_path, now=None):
    """まだ終わっていない裏の作業の一覧（label のリスト）。会話ログに終わりの通知（<task-id>ID</task-id>）が
    入ったものは done_at を付ける。呼び出し側でトランザクションを持つこと。"""
    now = now or time.time()
    rows = con.execute("SELECT task_id, label, started_at, log_offset FROM bg_tasks WHERE session_id = ? AND done_at IS NULL",
                       (sid,)).fetchall()
    if not rows:
        return []
    text = b""
    if transcript_path:
        try:
            with open(long_path(transcript_path), "rb") as f:
                f.seek(min((r[3] or 0) for r in rows))
                text = f.read()
        except OSError:
            pass
    pending = []
    for task_id, label, started, _ in rows:
        if f"<task-id>{task_id}</task-id>".encode() in text or now - (started or now) > BG_MAX_AGE:
            con.execute("UPDATE bg_tasks SET done_at = ? WHERE session_id = ? AND task_id = ?", (now, sid, task_id))
        else:
            pending.append(label or task_id)
    return pending


def kv_get(con, k):
    row = con.execute("SELECT v, ts FROM kv WHERE k = ?", (k,)).fetchone()
    return (row[0], row[1]) if row else (None, None)


def kv_set(con, k, v):
    import time
    con.execute("INSERT OR REPLACE INTO kv(k, v, ts) VALUES (?, ?, ?)", (k, v, time.time()))


USAGE_STALE = 15 * 60  # これより古い使用量は「投げどき」の判断に使わない


def usage_pace(con, now=None):
    """アプリから届いた使用量（週の上限など）から、残量と「今が投げどきか」を計算する。無ければ None。

    投げどき＝リセットが近い（週は24時間以内、5時間枠は2時間以内）のに、
    今の使い方のままだと使い残しそう（見込み85%以下）で、まだ15%以上残っているとき。
    """
    import json
    import time
    from datetime import datetime

    now = now or time.time()
    raw, ts = kv_get(con, "usage")
    if not raw:
        return None
    try:
        plan = json.loads(raw)
    except ValueError:
        return None
    windows = [w for w in (plan.get("windows") or []) if w.get("resetsAt") and w.get("percentUsed") is not None]
    if not windows:
        return None
    w = next((x for x in windows if "all models" in str(x.get("label", "")).lower()), windows[0])
    label = str(w.get("label", ""))
    length = 5 * 3600 if "5" in label and "hour" in label.lower() else 7 * 86400
    try:
        resets = datetime.fromisoformat(str(w["resetsAt"]).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
    used = float(w["percentUsed"])
    left = max(0.0, resets - now)
    elapsed = max(3600.0, length - left)
    projected = min(100.0, used + used / elapsed * left)
    soon = left <= (24 * 3600 if length > 6 * 3600 else 2 * 3600)
    fresh = now - (ts or 0) < USAGE_STALE
    return {
        "label": T("週") if length > 6 * 3600 else T("5時間"),
        "percent_used": round(used),
        "remaining": max(0, round(100 - used)),
        "resets_at": resets,
        "seconds_left": left,
        "projected": round(projected),
        "good_time": bool(fresh and soon and used <= 85 and projected <= 85),
        "fresh": fresh,
        "received_at": ts,
    }


FABLE_READY = 20  # 残りがこの%以上なら「使える」とみなす（少しだけ残っていても、大きい作業の途中で止まるため）


def fable_state(con, now=None):
    """Fable が今使えるか。使用量が届いていない・Fable の枠が無いときは None。

    state: ready（使える）/ low（残りわずか）/ out（使い切った）。
    Fable の枠と、全モデル共通の週の枠のうち、残りの少ないほうで決める（どちらが尽きても使えないため）。
    リセットの時刻を過ぎていれば、新しい使用量がまだ届いていなくても「使える」とする。
    """
    from datetime import datetime

    now = now or time.time()
    raw, _ = kv_get(con, "usage")
    try:
        windows = (json.loads(raw or "{}") or {}).get("windows") or []
    except ValueError:
        return None
    found = {}
    for w in windows:
        label = str(w.get("label", "")).lower()
        key = "fable" if "fable" in label else "all" if "all models" in label else None
        if not key or w.get("percentUsed") is None or not w.get("resetsAt"):
            continue
        try:
            resets = datetime.fromisoformat(str(w["resetsAt"]).replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        left = 100.0 if resets <= now else max(0.0, 100 - float(w["percentUsed"]))
        found[key] = (left, resets)
    if "fable" not in found:
        return None
    limit = min(found, key=lambda k: (found[k][0], k != "fable"))
    left, resets = found[limit]
    return {
        "state": "ready" if left >= FABLE_READY else "low" if left >= 1 else "out",
        "remaining": round(left),
        "resets_at": resets if resets > now else None,
        "limited_by": limit,  # 'fable' か 'all'（全モデル共通の枠が先に尽きた）
    }


def top_position(con):
    """新しいタスクを一番上に置くための並び順の値。"""
    return con.execute("SELECT COALESCE(MIN(position), 0) - 1 FROM tasks").fetchone()[0]


# ---- 日付つきタスク：文の先頭に書いた日付が「その作業をする日」 ----
_DAY = re.compile(r"^[\s【\[(（「★☆⭐🔥■]*(?:(今日|本日|明日|明後日)|(\d{1,2})\s*(?:[/／]|月)\s*(\d{1,2})(?!\d))")
_WORD_DAYS = {"今日": 0, "本日": 0, "明日": 1, "明後日": 2}


def task_day(text, created_at):
    """タスクの文の先頭の日付（「12/10 〇〇」「12月10日 〇〇」「【12/4】〇〇」「明日 〇〇」）→ 'YYYY-MM-DD'。無ければ None。
    見るのは先頭だけ（文の途中の日付は、その作業の日とは限らないため。以前は途中の日付も期限として読み、使われなかった）。
    年は書かないので、登録した日から見ていちばん近い日付にする（登録した日より60日以上前になるなら翌年）。"""
    from datetime import date, timedelta

    m = _DAY.match(text or "")
    if not m:
        return None
    base = date.fromtimestamp(created_at or time.time())
    if m.group(1):
        return (base + timedelta(days=_WORD_DAYS[m.group(1)])).isoformat()
    try:
        d = date(base.year, int(m.group(2)), int(m.group(3)))
        if (base - d).days > 60:
            d = d.replace(year=base.year + 1)
    except ValueError:
        return None
    return d.isoformat()


# 先頭の日付の部分（範囲「12/4〜12/9：」と、括弧・区切りも含む）。日付を付け直すときに取り除く
_DAY_HEAD = re.compile(r"^[\s【\[(（「]*(?:今日|本日|明日|明後日|\d{1,2}\s*(?:[/／]|月)\s*\d{1,2}日?)"
                       r"(?:\s*[〜～~\-–]\s*\d{1,2}\s*(?:[/／]|月)\s*\d{1,2}日?)?[\s】\])）」：:]*")


def with_day(text, day, created_at):
    """文の先頭の日付を day（'YYYY-MM-DD'）にした文。その日付として読めない（登録から遠すぎる）ときは None。"""
    from datetime import date

    d = date.fromisoformat(day)
    body = _DAY_HEAD.sub("", text, count=1) if task_day(text, created_at) else text.lstrip()
    new = body if task_day(body, created_at) == day else f"{d.month}/{d.day} {body}"  # 「12/4〜12/9：12/18の〇〇」→「12/18の〇〇」
    return new if task_day(new, created_at) == day else None


def forget_day(con, task_id):
    """日付を付け直したタスクを、もう一度「今やる」へ上げ、通知できるようにする（どちらも1つのタスクにつき1回の記録がある）。"""
    for key in ("task_promoted", "task_day_notified"):
        try:
            ids = json.loads(kv_get(con, key)[0] or "[]")
        except ValueError:
            continue
        if task_id in ids:
            kv_set(con, key, json.dumps([i for i in ids if i != task_id]))


def mark_promoted(con, task_id):
    """手で「あとで」へ移したとき：日付がもう来ているタスクを、すぐ「今やる」へ上げ直さない。"""
    r = con.execute("SELECT text, created_at FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if not r or (task_day(r["text"], r["created_at"]) or "9999") > time.strftime("%Y-%m-%d"):
        return
    try:
        ids = set(json.loads(kv_get(con, "task_promoted")[0] or "[]"))
    except ValueError:
        ids = set()
    kv_set(con, "task_promoted", json.dumps(sorted(ids | {task_id})))


def promote_dated(con, now=None):
    """日付が今日以前になった「あとで」のタスクを、「今やる」の一番上へ移す。移したものがあれば True。
    1つのタスクにつき1回だけ（手で「あとで」に戻したものは、もう上げない）。"""
    today = time.strftime("%Y-%m-%d", time.localtime(now or time.time()))
    rows = con.execute("SELECT id, text, created_at FROM tasks WHERE later = 1 AND done = 0").fetchall()
    due = [r["id"] for r in rows if (task_day(r["text"], r["created_at"]) or "9999") <= today]
    if not due:
        return False
    try:
        moved = set(json.loads(kv_get(con, "task_promoted")[0] or "[]"))
    except ValueError:
        moved = set()
    todo = [i for i in due if i not in moved]
    if not todo:
        return False
    for i in todo:
        con.execute("UPDATE tasks SET later = 0, position = ? WHERE id = ?", (top_position(con), i))
    live = {r[0] for r in con.execute("SELECT id FROM tasks WHERE done = 0")}
    kv_set(con, "task_promoted", json.dumps(sorted((moved | set(todo)) & live)))
    bump(con)
    return True


def bump(con):
    """変更があったことをサーバーに知らせる（rev が変わるとボードへ配信される）。"""
    con.execute("UPDATE meta SET v = v + 1 WHERE k = 'rev'")


def rev(con):
    return con.execute("SELECT v FROM meta WHERE k = 'rev'").fetchone()[0]


def bump_minor(con):
    """細かい変化（動いているセッションが次のツールを呼んだ、など）。ブラウザのボードには配信するが、
    パネルの5秒ごとの確認では「変化なし」として扱う（変化の9割以上がこれで、全パネルが毎回全体を読み直していたため）。"""
    con.execute("INSERT INTO meta(k, v) VALUES ('minor', 1) ON CONFLICT(k) DO UPDATE SET v = v + 1")


def minor(con):
    r = con.execute("SELECT v FROM meta WHERE k = 'minor'").fetchone()
    return r[0] if r else 0


KEEP_EVENTS = 14 * 86400  # フックの履歴（events）を残す期間。画面では使わず、調べもの用
KEEP_BACKUPS = 7          # board.db の写しを残す日数


def backup(con):
    """1日に1回、board.db の写しを status/backup/board-YYYYMMDD.db に残す（タスクは、この DB にしか無いため）。
    その日の写しがもうあれば何もしない。作ったときは、そのパスを返す。古い写しは KEEP_BACKUPS 個を残して消す。
    戻すとき：サーバーを止めて、写しを board.db に上書きする（board.db-wal と board.db-shm は消す）。"""
    d = os.path.join(STATUS_DIR, "backup")
    dest = os.path.join(d, time.strftime("board-%Y%m%d.db"))
    if os.path.exists(dest):
        return None
    os.makedirs(d, exist_ok=True)
    tmp = dest + ".tmp"
    out = sqlite3.connect(tmp)
    try:
        con.backup(out)  # 書き込み中でも、つじつまの合った写しになる
    finally:
        out.close()
    os.replace(tmp, dest)
    for name in sorted(f for f in os.listdir(d) if re.fullmatch(r"board-\d{8}\.db", f))[:-KEEP_BACKUPS]:
        try:
            os.remove(os.path.join(d, name))
        except OSError:
            pass
    return dest


def maintain(con, vacuum=False):
    """古い記録を消す（サーバーが起動時と1時間ごとに呼ぶ）。消した数を返す。"""
    now = time.time()
    n = con.execute("DELETE FROM events WHERE ts < ?", (now - KEEP_EVENTS,)).rowcount
    con.execute("DELETE FROM bg_tasks WHERE done_at IS NOT NULL AND done_at < ?", (now - 7 * 86400,))
    con.execute("DELETE FROM summaries WHERE stamp < ?", (now - 14 * 86400,))
    con.execute("DELETE FROM acks WHERE ts < ?", (now - 14 * 86400,))
    con.execute("DELETE FROM topics WHERE ts < ?", (now - 60 * 86400,))
    if vacuum and con.execute("PRAGMA freelist_count").fetchone()[0] > 1000:
        con.execute("VACUUM")  # 空いた分をファイルから返す（消した量が多いときだけ）
    return n
