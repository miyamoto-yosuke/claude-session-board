"""セッションの状態変化を Windows の通知で知らせる（server.py がバックグラウンドで動かす）。

  - 要対応になった瞬間：許可待ち・上限などで停止・応答なし?
  - 完了した瞬間：実行中 → 完了
  - 催促：要対応のまま remind_minutes（既定 10分・30分）たったとき
  - 日付つきタスク：文の先頭に日付を書いたタスク（「12/10 〇〇」）を、その日の task_notify_hour 時に（1つのタスクにつき1回）
  - 自動タスクの未実行：予定の時刻に動いていないとき（1つの予定につき1回）。
    実行が許可待ち・エラーで止まったときは、ふつうのセッションと同じく「要対応」として通知される

設定は ~/.claude/status/config.json（無ければ既定値で作る）。サーバーを起動した時点の状態は通知しない。
"""
import json
import os
import threading
import time

import db
import notify
from lang import T
from placing import PARK, STALL, permission_label, permission_text, stop_label  # 判定の基準は placing.py の1か所

CONFIG_PATH = os.path.join(db.STATUS_DIR, "config.json")
DEFAULTS = {
    "notify_attention": True,   # 許可待ち・停止・応答なし? を通知する
    "notify_completed": True,   # 完了を通知する
    "remind_minutes": [10, 30],  # 要対応のまま、この分数がたつごとに催促する
    "complete_delay_seconds": 120,  # 完了の通知は、この秒数待ってからまとめて出す
    "notify_spare": True,       # 使い残しそうなとき「今が投げどき」と余力タスク（⚡）を知らせる（1つの枠につき1回）
    "notify_fable": True,       # Fable の残りが戻ったとき、Fable 待ちのタスクがあれば知らせる（戻るたびに1回。task_notify_hour 時以降）
    "notify_auto": True,        # 自動タスクが予定の時刻に動いていないときに知らせる（1つの予定につき1回）
    "notify_tasks": True,       # 文の先頭に日付を書いたタスクを、その日に知らせる（1つのタスクにつき1回）
    "task_notify_hour": 9,      # 日付つきタスクを知らせる時刻（時）。その時刻に PC が止まっていたら、動き出したときに知らせる
}
TICK = 5
AUTO_GRACE = 5 * 60  # 未実行を見つけてから通知するまで待つ時間（アプリは起動や復帰のあと、飛ばした回をすぐ実行し直すことがある）
ATTENTION = {"permission", "stopped", "stalled"}


def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return {**DEFAULTS, **json.load(f)}
    except FileNotFoundError:
        try:
            os.makedirs(db.STATUS_DIR, exist_ok=True)
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(DEFAULTS, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    except (OSError, ValueError):
        pass
    return dict(DEFAULTS)


def kind_of(row, now):
    state = row["state"]
    if state == "running" and now - (row["updated_at"] or 0) > STALL:
        return "stalled"
    return state


def label_of(kind, row):
    return {
        "permission": permission_label(row["detail"]),
        "stopped": stop_label(row["detail"]),
        "stalled": T("応答なし?"),
        "idle": T("完了"),
    }.get(kind, kind)


class Notifier:
    def __init__(self, title_of, before_tick=None, auto_missed=None):
        self.title_of = title_of          # row → 表示名
        self.before_tick = before_tick    # 毎回の確認の前に呼ぶ（停止の検出など）
        self.auto_missed = auto_missed    # now → 予定の時刻に動いていない自動タスクの list（autotasks.missed）
        self.auto_seen = {}               # (タスクID, 予定の時刻) → 未実行を最初に見つけた時刻
        self.seen = {}                    # session_id → {"kind", "since", "reminded"}
        self.started = False
        self.pending_done = {}            # 完了の通知待ち：session_id → 完了を見つけた時刻
        self.last_sid = None              # 最後に通知したセッション（解消したら引っ込めるため）

    def start(self):
        threading.Thread(target=self._loop, name="notifier", daemon=True).start()

    def _loop(self):
        con = db.connect()
        while True:
            try:
                if self.before_tick:
                    self.before_tick(con)
                self.tick(con)
            except Exception as err:  # 通知の失敗でサーバーを止めない
                try:
                    with open(os.path.join(db.STATUS_DIR, "notifier-errors.log"), "a", encoding="utf-8") as f:
                        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + repr(err) + "\n")
                except OSError:
                    pass
            time.sleep(TICK)

    def tick(self, con):
        now = time.time()
        cfg = load_config()
        hidden = {r[0] for r in con.execute("SELECT session_id FROM hidden_sessions")}
        rows = [r for r in con.execute("SELECT * FROM sessions WHERE updated_at > ?", (now - 7 * 86400,))
                if r["session_id"] not in hidden]
        messages = []
        current = {}
        for r in rows:
            sid = r["session_id"]
            kind = kind_of(r, now)
            prev = self.seen.get(sid)
            if prev and prev["kind"] == kind:
                ent = prev
            else:
                # 要対応になった時刻：応答なし? は最後の更新から10分後、ほかは状態が変わった時刻
                since = (r["updated_at"] or now) + STALL if kind == "stalled" else (r["updated_at"] or now)
                ent = {"kind": kind, "since": since, "reminded": 0}
                if not self.started:
                    # 起動時の状態は通知しない。すでに過ぎた催促も出さない
                    ent["reminded"] = sum(1 for m in cfg["remind_minutes"] if now - since >= m * 60)
                elif kind in ATTENTION and cfg["notify_attention"]:
                    messages.append((sid, f"{label_of(kind, r)}: {self.title_of(r)}", self._body(kind, r)))
                elif kind == "idle" and prev and prev["kind"] in ("running", "background", "permission", "stalled") \
                        and cfg["notify_completed"]:
                    # 完了はすぐ知らせず、少し待ってまとめる（作業中の割り込みを減らす）
                    self.pending_done[sid] = now
                # 要対応が解消したら、画面に出ている自分の通知を引っ込める
                if self.started and prev and prev["kind"] in ATTENTION and kind not in ATTENTION \
                        and self.last_sid == sid:
                    notify.clear()
                    self.last_sid = None
            if kind in ATTENTION and cfg["notify_attention"] and self.started:
                due = [m for m in cfg["remind_minutes"] if now - ent["since"] >= m * 60]
                if len(due) > ent["reminded"]:
                    ent["reminded"] = len(due)
                    mins = int((now - ent["since"]) // 60)
                    messages.append((sid, T("まだ{label}です（{mins}分）: {title}", label=label_of(kind, r), mins=mins, title=self.title_of(r)),
                                     self._body(kind, r)))
            current[sid] = ent
        self.seen = current
        self.started = True
        messages += self._due_completions(now, current, {r["session_id"]: r for r in rows}, cfg)
        if cfg.get("notify_spare", True):
            messages += self._spare_time(con, now)
        if cfg.get("notify_fable", True):
            messages += self._fable_back(con, now, cfg)
        auto_messages, n_auto = self._auto_missed(con, now, cfg)
        messages += auto_messages
        messages += self._dated_tasks(con, now, cfg)
        self._send(messages)
        # 通知領域のアイコン：マウスを乗せると件数、要対応があれば警告マーク（保留は数えない）
        n_attention = sum(1 for e in current.values() if e["kind"] in ATTENTION)
        n_running = sum(1 for e in current.values() if e["kind"] in ("running", "background"))
        n_idle = sum(1 for r in rows if current[r["session_id"]]["kind"] == "idle" and now - (r["updated_at"] or 0) < PARK)
        notify.status(T("セッションボード\n要対応 {a}・実行中 {r}・完了 {i}", a=n_attention, r=n_running, i=n_idle)
                      + (T("\n自動タスクの未実行 {n}", n=n_auto) if n_auto else ""), n_attention + n_auto > 0)

    @staticmethod
    def _body(kind, r):
        if kind == "permission":
            return permission_text(r["detail"]) or T("許可を待っています。")
        if kind == "stopped":
            return (r["detail"] or "")[:200]
        if kind == "stalled":
            return T("10分以上、動きがありません。止まっていないか確認してください。")
        return ""

    def _due_completions(self, now, current, rows_by_id, cfg):
        """完了から COMPLETE_DELAY 秒たったものを1件の通知にまとめる。その間に次の指示を出したものは知らせない。"""
        if not self.pending_done or now - min(self.pending_done.values()) < cfg["complete_delay_seconds"]:
            return []
        done = [sid for sid in self.pending_done if current.get(sid, {}).get("kind") == "idle"]
        self.pending_done = {}
        if not done:
            return []
        titles = [self.title_of(rows_by_id[sid]) for sid in done]
        if len(done) == 1:
            return [(done[0], T("完了: {title}", title=titles[0]), T("次の指示を待っています。"))]
        return [("done", T("{n}件のセッションが完了しました", n=len(done)), T("、").join(titles[:5]))]

    def _auto_missed(self, con, now, cfg):
        """予定の時刻に動いていない自動タスクを、1つの予定につき1回だけ知らせる。→ (通知の list, 未実行の数)
        見つけてから AUTO_GRACE は待つ（その間に実行が始まれば知らせない）。知らせた予定は kv に覚え、サーバーを再起動しても重ねて出さない。"""
        if not self.auto_missed:
            return [], 0
        missed = self.auto_missed(now)
        keys = {(m["id"], m["due"]) for m in missed}
        self.auto_seen = {k: v for k, v in self.auto_seen.items() if k in keys}
        if not cfg.get("notify_auto", True):
            return [], len(missed)
        try:
            told = json.loads(db.kv_get(con, "auto_missed_notified")[0] or "{}")
        except ValueError:
            told = {}
        out = []
        for m in missed:
            first = self.auto_seen.setdefault((m["id"], m["due"]), now)
            if now - first < AUTO_GRACE or told.get(m["id"]) == m["due"]:
                continue
            told[m["id"]] = m["due"]
            out.append(("auto-" + m["id"], T("自動タスクが動いていません: {title}", title=m["title"][:50]),
                        T("{when} の予定で実行されていません。アプリが開いているか、ボードの「自動タスク」で確かめてください。", when=m["when"])))
        if out:
            db.kv_set(con, "auto_missed_notified", json.dumps(told))
        return out, len(missed)

    def _dated_tasks(self, con, now, cfg):
        """日付つきタスク（文の先頭に「12/10」など。db.task_day）を、その日の task_notify_hour 時に知らせる。1つのタスクにつき1回。
        その時刻に PC やサーバーが止まっていたら、動き出したときに知らせる（日をまたいでいたら「日付を過ぎたタスク」として）。
        今日の通知の時刻より後に書いた今日のタスクは、知らせない（書いた本人が知っている。残っていれば次の朝に知らせる）。"""
        if not cfg.get("notify_tasks", True):
            return []
        lt = time.localtime(now)
        hour = int(cfg.get("task_notify_hour", 9))
        if lt.tm_hour < hour:
            return []
        today = time.strftime("%Y-%m-%d", lt)
        start = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hour, 0, 0, 0, 0, -1))
        try:
            told = set(json.loads(db.kv_get(con, "task_day_notified")[0] or "[]"))
        except ValueError:
            told = set()
        live, due = set(), []
        for r in con.execute("SELECT id, text, created_at FROM tasks WHERE done = 0 ORDER BY id"):
            live.add(r["id"])
            day = db.task_day(r["text"], r["created_at"])
            if not day or day > today or r["id"] in told or (r["created_at"] or 0) >= start:
                continue
            line = next((x.strip() for x in r["text"].split("\n") if x.strip()), "")
            due.append((r["id"], day, line))
        if not due:
            return []
        db.kv_set(con, "task_day_notified", json.dumps(sorted((told | {d[0] for d in due}) & live)))
        late = [d for d in due if d[1] < today]
        if len(due) == 1:
            _, day, line = due[0]
            head = T("日付を過ぎたタスク（{m}/{d}）", m=int(day[5:7]), d=int(day[8:10])) if late else T("今日のタスク")
            return [("tasks", f"{head}: {line[:60]}", T("ボードのタスク欄（今やる）に出ています。"))]
        head = T("今日のタスク") if not late else T("日付を過ぎたタスク") if len(late) == len(due) else T("今日のタスクと、日付を過ぎたタスク")
        return [("tasks", T("{head} {n}件", head=head, n=len(due)), T("、").join(d[2][:40] for d in due[:5]))]

    def _spare_time(self, con, now):
        """使い残しそうで、⚡ の余力タスクがあるとき、1つの枠（リセットまで）につき1回だけ知らせる。"""
        pace = db.usage_pace(con, now)
        if not pace or not pace["good_time"]:
            return []
        n = con.execute("SELECT COUNT(*) FROM tasks WHERE spare = 1 AND done = 0 "
                        "AND COALESCE(send_state, '') NOT IN ('sent', 'sending', 'requested')").fetchone()[0]
        if not n:
            return []
        key = str(int(pace["resets_at"]))
        if db.kv_get(con, "spare_notified")[0] == key:
            return []
        db.kv_set(con, "spare_notified", key)
        h = int(pace["seconds_left"] // 3600)
        m = int(pace["seconds_left"] % 3600 // 60)
        left = T("{h}時間{m}分", h=h, m=m) if h else T("{m}分", m=m)
        return [("spare", T("今が投げどき：余力タスク {n}件", n=n),
                 T("{label}の上限 残り{remaining}%・リセットまで{left}。⚡ の付いたタスクを送れます。",
                   label=pace["label"], remaining=pace["remaining"], left=left))]

    def _fable_back(self, con, now, cfg):
        """Fable が「使えない → 使える」に変わったとき、Fable 待ちのタスクがあれば1回だけ知らせる。
        リセットは夜中（日曜 0 時など）に来るので、朝の task_notify_hour 時まで待つ。"""
        fable = db.fable_state(con, now)
        if not fable:
            return []
        waiting = db.kv_get(con, "fable_waiting")[0] == "1"
        if fable["state"] != "ready":
            if not waiting:
                db.kv_set(con, "fable_waiting", "1")
            return []
        if not waiting or time.localtime(now).tm_hour < int(cfg.get("task_notify_hour", 9)):
            return []
        db.kv_set(con, "fable_waiting", "0")
        rows = con.execute("SELECT text FROM tasks WHERE model = 'fable' AND done = 0 "
                           "ORDER BY important DESC, position LIMIT 100").fetchall()
        if not rows:
            return []
        lines = [next((x.strip() for x in r["text"].split("\n") if x.strip()), "")[:40] for r in rows]
        return [("fable", T("Fable が使えます：待っているタスク {n}件", n=len(rows)), T("、").join(lines[:3]))]

    def _send(self, messages):
        if not messages:
            return
        if len(messages) > 3:  # 一度にたくさん来たら1件にまとめる
            titles = T("、").join(m[1] for m in messages[:5])
            messages = [("bundle", T("{n}件のセッションに動きがありました", n=len(messages)), titles)]
        for i, (sid, title, body) in enumerate(messages):
            # 完了の知らせ（1件は「完了: 名前」、まとめは sid が done）と、急がない知らせは、警告の印を付けない
            warn = T("完了") not in title.split(":")[0] and sid not in ("spare", "tasks", "fable", "done")
            # 通知は前のものを置き換えるので、続けて出すときは少し間を空ける
            threading.Timer(i * 6, notify.toast, args=(title, body, sid[:40], warn)).start()
        self.last_sid = messages[-1][0]
