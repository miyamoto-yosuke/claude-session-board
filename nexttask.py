"""ネクストタスクをコマンドから操作する（Claude がセッション中に書き込むため）。

  python nexttask.py add "テキスト" [--session ID | --inbox] [--later | --fable]
  python nexttask.py list [--all]
  python nexttask.py done <番号>

--session を省くと、今いるフォルダで直近に動いたセッション（＝呼び出したセッション自身）に付く。
見つからなければ受信箱に入る。
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import db  # noqa: E402
from lang import T  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def norm(p):
    return os.path.normcase(os.path.abspath(p)).rstrip("\\/") if p else ""


def current_session(con):
    sid = os.environ.get("CLAUDE_SESSION_ID")
    if sid:
        return sid
    here = norm(os.getcwd())
    for r in con.execute(
        "SELECT session_id, cwd FROM sessions WHERE state != 'ended' AND cwd IS NOT NULL ORDER BY updated_at DESC"
    ):
        if norm(r["cwd"]) == here:
            return r["session_id"]
    return None


def label(con, sid):
    if not sid:
        return T("タスク欄（セッションなし）")
    r = con.execute("SELECT cwd, first_prompt FROM sessions WHERE session_id = ?", (sid,)).fetchone()
    name = (r and (r["first_prompt"] or os.path.basename(r["cwd"] or ""))) or sid[:8]
    return T("セッション「{name}」", name=name[:40])


def main():
    ap = argparse.ArgumentParser(prog="nexttask")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("text")
    g = a.add_mutually_exclusive_group()
    g.add_argument("--session")
    g.add_argument("--inbox", action="store_true", help=T("セッションに付けない"))
    a.add_argument("--later", action="store_true", help=T("「あとで」（バックログ）に入れる"))
    a.add_argument("--fable", action="store_true", help=T("「Fable 待ち」に入れる（Fable が使えるようになったら取り掛かる）"))
    ls = sub.add_parser("list")
    ls.add_argument("--all", action="store_true", help=T("完了したものも表示"))
    d = sub.add_parser("done")
    d.add_argument("id", type=int)
    args = ap.parse_args()

    con = db.connect()
    if args.cmd == "add":
        sid = None if args.inbox else (args.session or current_session(con))
        cur = con.execute(
            "INSERT INTO tasks(session_id, text, created_at, later, position, model) VALUES (?, ?, ?, ?, ?, ?)",
            (sid, args.text.strip(), time.time(), 1 if args.later else 0, db.top_position(con), "fable" if args.fable else None)
        )
        db.bump(con)
        where = label(con, sid) + (T("の「Fable 待ち」") if args.fable else T("の「あとで」") if args.later else "")
        print(T("#{id} を{where}に追加しました: {text}", id=cur.lastrowid, where=where, text=args.text.strip()))
    elif args.cmd == "list":
        where = "" if args.all else "WHERE done = 0"
        rows = con.execute(f"SELECT * FROM tasks {where} ORDER BY session_id, id").fetchall()
        if not rows:
            print(T("ネクストタスクはありません。"))
        for r in rows:
            mark = "x" if r["done"] else " "
            print(f"[{mark}] #{r['id']} {T('[Fable 待ち] ') if r['model'] == 'fable' else ''}{r['text']}  " + T("（{where}）", where=label(con, r["session_id"])))
    elif args.cmd == "done":
        n = con.execute("UPDATE tasks SET done = 1, done_at = ? WHERE id = ?", (time.time(), args.id)).rowcount
        db.bump(con)
        print(T("#{id} を完了にしました。", id=args.id) if n else T("#{id} は見つかりません。", id=args.id))


if __name__ == "__main__":
    main()
