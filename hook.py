"""Claude Code フック：セッションの状態変化を board.db に記録する。

settings.json の各フック（SessionStart / UserPromptSubmit / PreToolUse / PostToolUse /
Notification / Stop / SessionEnd）から呼ばれる。標準出力には何も書かず、
どんなエラーでも終了コード 0 で抜ける（Claude の動作を妨げないため）。
"""
import json
import os
import re
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import db  # noqa: E402
import summarize  # noqa: E402
from lang import T  # noqa: E402

BOARD_PORT = int(os.environ.get("SESSION_BOARD_PORT", 4777))

# アプリのパネル（mod）が裏で呼ぶツール。使用量の読み取り（1分ごと）やブラウザを開く操作など。
# これらは状態の記録に使わない（待機中・許可待ちのセッションが「実行中」に変わり、最終更新も動いてしまうため）。
PANEL_TOOLS = {"get_usage", "get_session", "list_sessions", "send_message", "tabs_context", "tabs_select", "preview_start", "show_pane"}


def tool_summary(name, inp):
    inp = inp if isinstance(inp, dict) else {}
    if name in ("Bash", "PowerShell"):
        s = inp.get("command", "")
    elif name in ("Read", "Edit", "Write", "MultiEdit", "NotebookEdit"):
        s = os.path.basename(inp.get("file_path") or inp.get("notebook_path") or "")
    elif name in ("Grep", "Glob"):
        s = inp.get("pattern", "")
    elif name == "WebFetch":
        s = inp.get("url", "")
    elif name == "WebSearch":
        s = inp.get("query", "")
    elif name in ("Agent", "Task"):
        s = inp.get("description", "")
    else:
        s = ""
    if name.startswith("mcp__"):
        name = name.split("__")[-1]
    s = " ".join(str(s).split())
    return f"{name}: {s[:90]}" if s else name


def background_id(data):
    """run_in_background で始めたコマンド・エージェントの ID（終わりの通知の <task-id> と同じ）。違えば None"""
    inp = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    if not inp.get("run_in_background"):
        return None
    resp = data.get("tool_response")
    text = resp if isinstance(resp, str) else json.dumps(resp, ensure_ascii=False)
    m = re.search(r'"(?:backgroundTaskId|taskId|task_id|agentId)"\s*:\s*"([\w-]+)"', text)         or re.search(r"(?:background with ID|agentId|task ID|Task ID)[:\s]+([\w-]+)", text)
    return m.group(1) if m else None


def last_assistant_text(path, limit=2000):
    """トランスクリプトの末尾から、最後のアシスタント応答の文章を取り出す（長いものは頭と末尾を残して詰める）。"""
    return summarize.clip(last_text(path), limit)


def last_text(path):
    """最後のアシスタント応答の全文。"""
    if not path:
        return None
    try:
        with open(db.long_path(path), "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 262144))
            lines = f.read().splitlines()
    except OSError:
        return None
    for raw in reversed(lines):
        if b'"assistant"' not in raw:
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if rec.get("type") != "assistant":
            continue
        content = (rec.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        text = "\n".join(
            c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"
        ).strip()
        if text:
            return text
    return None


def queue_summary(con, sid, full, now):
    """最後の応答を、1行にまとめる順番待ちに入れる（まとめるのはパネル経由の小さいモデル。summarize.py）。
    短い1行の応答は、モデルに聞かずにそのまま使う。"""
    if not full:
        con.execute("DELETE FROM summaries WHERE session_id = ?", (sid,))
        return
    q = summarize.quick(full)
    if q:
        con.execute("INSERT OR REPLACE INTO summaries(session_id, stamp, text, state, kind, ask, asks, tries, done_at)"
                    " VALUES (?, ?, ?, 'done', ?, ?, '[]', 0, ?)", (sid, now, full, q["kind"], q["ask"], now))
    else:
        con.execute("INSERT OR REPLACE INTO summaries(session_id, stamp, text, state, tries) VALUES (?, ?, ?, 'pending', 0)",
                    (sid, now, summarize.clip(full, summarize.TEXT_LIMIT)))


# 指示の文面に、アプリが付け足す部分（利用者の言葉ではないので、表示に使わない）
_NOISE = re.compile(r"<(system-reminder|task-notification|widget_context_hint|artifact-view-context)\b[^>]*>.*?</\1>", re.S)
# 利用者の指示ではなく、アプリが続きを始めさせた知らせ（その文面は出さず、「続き（…）」とだけ記録する）
_AUTO = (("agent-message", "サブエージェントの報告"), ("side-sessions-event", "ほかのセッションの知らせ"),
         ("ci-monitor-event", "CI の知らせ"))


def prompt_of(raw):
    """指示の文面 → (見出し, 文)。記録は「見出し: 文」（文が無ければ見出しだけ）。ボードの「指示：」には、見出しが
    「指示」「自動タスク」で始まるものだけを出す（server.shown_prompt）。
    - アプリが付け足す <system-reminder> などは除く
    - サブエージェントの報告などで続きが始まっただけのものは「続き（…）」。利用者の言葉が一緒にあれば、そちらを指示にする
    - 予定の実行（<scheduled-task name="…">）は「自動タスク: 名前」
    - ほかのセッションから届いた指示（⚡ の ▶ など）は、内部の書式を外して「指示（ほかのセッションから）」"""
    text = _NOISE.sub(" ", str(raw or ""))
    text = re.sub(r"<artifact-content-authored-by-others\s*/>", " ", text)
    m = re.match(r'\s*<scheduled-task\b[^>]*\bname="([^"]*)"', text)
    if m:
        return T("自動タスク"), " ".join(m.group(1).split())[:120]
    auto = None
    for tag, name in _AUTO:
        text, n = re.subn(rf"<{tag}\b[^>]*>.*?</{tag}>", " ", text, flags=re.S)
        if not n and text.lstrip().startswith(f"<{tag}"):
            text, n = "", 1  # 閉じが無い（途中で切れている）
        auto = auto or (T(name) if n else None)
    relayed = "<cross-session-message" in text
    text = re.sub(r"</?(cross-session-message|pasted_content)\b[^>]*>", " ", text)
    prompt = " ".join(text.split())[:120]
    if not prompt:
        return T("続き（{what}）", what=auto or T("アプリからの知らせ")), ""
    return (T("指示（ほかのセッションから）") if relayed else T("指示")), prompt


def ensure_server():
    """ボードのサーバーが動いていなければ、バックグラウンドで起動する。"""
    import socket

    try:
        socket.create_connection(("127.0.0.1", BOARD_PORT), timeout=0.3).close()
        return
    except OSError:
        pass
    import osdep

    log_path = os.path.join(db.STATUS_DIR, "server.log")
    try:
        if os.path.getsize(log_path) > 1_000_000:  # 大きくなったら、1世代だけ残して作り直す
            os.replace(log_path, log_path + ".1")
    except OSError:
        pass
    log = open(log_path, "ab")
    osdep.spawn_detached([osdep.background_python(), os.path.join(HERE, "server.py")], log)


def record(data, now=None):
    """now は、フックが動き始めた時刻。ツールの前後のフック（PreToolUse・PostToolUse）は、Claude を待たせないよう裏で動かす
    （settings.json の async。install.py）。裏で動くものは、書き込む順番が前後することがあるので、
    「自分が動き始めたあとに、もう別の記録が入っている」ときは古い知らせとして扱い、状態を書き換えない（stale）。
    例：許可待ちの知らせのあとに、その前の PreToolUse が遅れて届いても、「実行中」に戻さない。"""
    ev = data.get("hook_event_name") or ""
    sid = data.get("session_id")
    if not sid:
        return ev
    if ev in ("PreToolUse", "PostToolUse") and str(data.get("tool_name") or "").split("__")[-1] in PANEL_TOOLS:
        return ev
    now = now or time.time()
    con = db.connect()
    con.execute("BEGIN IMMEDIATE")
    try:
        before = con.execute("SELECT state, updated_at FROM sessions WHERE session_id = ?", (sid,)).fetchone()
        prev_state = before[0] if before else None
        stale = ev in ("PreToolUse", "PostToolUse") and before is not None and (before[1] or 0) > now
        if before is None:
            con.execute(
                "INSERT INTO sessions(session_id, state, started_at, updated_at) VALUES (?, 'idle', ?, ?)",
                (sid, now, now),
            )
        con.execute(
            "UPDATE sessions SET cwd = COALESCE(?, cwd), transcript_path = COALESCE(?, transcript_path),"
            " updated_at = MAX(COALESCE(updated_at, 0), ?) WHERE session_id = ?",
            (data.get("cwd"), data.get("transcript_path"), now, sid),
        )

        def update(**cols):
            sets = ", ".join(f"{k} = ?" for k in cols)
            con.execute(f"UPDATE sessions SET {sets} WHERE session_id = ?", (*cols.values(), sid))

        detail = None
        bg = None
        if ev == "SessionStart":
            source = data.get("source") or ""
            detail = T("開始（{source}）", source=source) if source else T("開始")
            if source != "compact":  # 自動要約での再開は状態を変えない
                update(state="idle", detail=detail, ended_at=None)
                con.execute("DELETE FROM hidden_sessions WHERE session_id = ?", (sid,))
        elif ev == "UserPromptSubmit":
            label, prompt = prompt_of(data.get("prompt"))
            detail = f"{label}: {prompt}" if prompt else label
            update(state="running", detail=detail, prompt_at=now, hint=None, ended_at=None)
            if prompt:
                con.execute(
                    "UPDATE sessions SET first_prompt = COALESCE(first_prompt, ?) WHERE session_id = ?",
                    (prompt, sid),
                )
            con.execute("DELETE FROM hidden_sessions WHERE session_id = ?", (sid,))
            con.execute("DELETE FROM acks WHERE session_id = ?", (sid,))  # 次の指示を出したら「確認済み」を外す
            con.execute("DELETE FROM summaries WHERE session_id = ?", (sid,))  # 前の応答の要約も消す
        elif ev == "PreToolUse":
            detail = tool_summary(data.get("tool_name") or "", data.get("tool_input"))
            if not stale:
                update(state="running", detail=detail)
        elif ev == "PostToolUse":
            if not stale:
                update(state="running")  # 許可待ちが解けたことをここで拾う
            bg = background_id(data)
            if bg:
                # 裏で動かし始めた作業。応答が終わっても、これが終わるまでは「裏で作業中」と出す
                try:
                    offset = os.path.getsize(db.long_path(data.get("transcript_path") or ""))
                except OSError:
                    offset = 0
                con.execute("INSERT OR REPLACE INTO bg_tasks(session_id, task_id, label, started_at, log_offset, done_at)"
                            " VALUES (?, ?, ?, ?, ?, ?)",
                            (sid, bg, tool_summary(data.get("tool_name") or "", data.get("tool_input")), now, offset,
                             now if prev_state == "ended" else None))  # 終了のあとに届いたものは、残さない
                if stale and prev_state == "idle":
                    # 応答の完了（Stop）のほうが先に書かれた：裏の作業が残っているので「裏で作業中」に直す
                    update(state="background",
                           detail=T("裏で作業中（{n}件）: {first}", n=1, first=tool_summary(data.get("tool_name") or "", data.get("tool_input"))))
        elif ev == "Notification":
            detail = str(data.get("message") or "")
            ntype = str(data.get("notification_type") or "")
            if "permission" in ntype or "permission" in detail.lower():
                import placing  # 質問のカードの知らせは、「許可」の文のまま出さない（カード・通知・写しのどこでも同じ文になるよう、ここで替える）
                detail = placing.permission_text(detail)
                update(state="permission", detail=detail)
        elif ev == "Stop":
            detail = T("応答完了")
            con.execute("DELETE FROM acks WHERE session_id = ?", (sid,))  # 新しい応答は、まだ確認していない
            pending = db.bg_pending(con, sid, data.get("transcript_path"), now)
            full = last_text(data.get("transcript_path"))
            hint = summarize.clip(full, 2000)
            if pending:
                # 応答は終わったが、裏の作業がまだ動いている（終わると Claude が続きを報告する）
                detail = T("裏で作業中（{n}件）: {first}", n=len(pending), first=pending[0])
                update(state="background", detail=detail, hint=hint)
            else:
                update(state="idle", detail=detail, hint=hint)
            queue_summary(con, sid, full, now)
        elif ev == "SessionEnd":
            reason = data.get("reason") or ""
            detail = T("終了（{reason}）", reason=reason) if reason else T("終了")
            update(state="ended", detail=detail, ended_at=now)
            con.execute("UPDATE bg_tasks SET done_at = ? WHERE session_id = ? AND done_at IS NULL", (now, sid))

        con.execute(
            "INSERT INTO events(session_id, event, detail, ts) VALUES (?, ?, ?, ?)", (sid, ev, detail, now)
        )
        if ev in ("PreToolUse", "PostToolUse") and (prev_state == "running" or stale) and not bg:
            db.bump_minor(con)  # 動いている最中のツール呼び出し：区画は変わらず、今の作業の表示だけが変わる
        else:
            db.bump(con)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    finally:
        con.close()
    return ev


def main():
    ev = ""
    started = time.time()  # 動き始めた時刻（書き込みの順番が前後したときに、古い知らせを見分ける）
    if os.environ.get("SESSION_BOARD_SKIP"):
        return  # ボードに記録しない呼び出し（試し・自動の内部処理）
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", "replace")
        ev = record(json.loads(raw) if raw.strip() else {}, started)
    except Exception:
        try:
            os.makedirs(db.STATUS_DIR, exist_ok=True)
            with open(os.path.join(db.STATUS_DIR, "hook-errors.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
        except Exception:
            pass
    if ev == "SessionStart":
        try:
            ensure_server()
        except Exception:
            pass


if __name__ == "__main__":
    main()
    sys.exit(0)
