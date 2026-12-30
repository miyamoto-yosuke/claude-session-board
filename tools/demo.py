"""見本のボードを立てる。自分のセッションは出さず、作りもののセッションとタスクだけを入れる。

はじめて見る人が画面を確かめるためのもの（README の画像もこれで撮る）。
本物のボードとは、ポートも置き場も別（置き場は一時フォルダの session-board-demo で、止めるときに消す）。フックの登録は要らない。

  python tools/demo.py              立てて、ブラウザーで開く（Ctrl+C で止める）
  python tools/demo.py --no-open    開かない
  python tools/demo.py --port 4780  ポートを変える（既定 4778）
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timezone

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
MIN, HOUR, DAY = 60, 3600, 86400

# 名前, フォルダ, 最初の指示, 進み方（下の seed が読む）
SESSIONS = [
    dict(key="pdf", title="請求書の PDF 出力を直す", folder="invoice-app", prompt="請求書の PDF で、合計の欄がずれるのを直して",
         ago=2 * MIN, end="permission", note="Claude needs your permission to use Bash"),
    dict(key="search", title="検索が遅い原因を調べる", folder="shop-api", prompt="商品一覧の検索が遅い原因を調べて",
         ago=6 * MIN, end="running", topic="検索の速度の調査"),
    dict(key="tests", title="注文の取り消しのテストを足す", folder="shop-api", prompt="注文の取り消しのテストを足して",
         ago=14 * MIN, end="running", topic="取り消しのテスト"),
    dict(key="report", title="月次レポートの自動化", folder="reports", prompt="月次の売上レポートを自動で作れるようにして",
         ago=9 * MIN, end="stop", stars=2, topic="月次レポートの自動化",
         reply="集計の処理を書き、先月のデータで試しました。数字は手作業のレポートと合っています。\n\n残っているのは締め日の決め方です。",
         summary=("question", "集計の締め日は、月末と 25 日のどちらにしますか？", [])),
    dict(key="login", title="ログイン画面のデザイン変更", folder="web-front", prompt="ログイン画面を新しいデザインに合わせて",
         ago=25 * MIN, end="stop", topic="ログイン画面の作り直し",
         reply="新しいデザインに合わせて、ログイン画面を作り直しました。\n\n手元では表示を確かめてあります。",
         summary=("request", "検証環境で表示を確かめる", ["検証環境で表示を確かめる", "本番に出す日を決める"])),
    dict(key="deps", title="依存ライブラリの更新", folder="shop-api", prompt="古くなったライブラリを更新して",
         ago=45 * MIN, end="stop", topic="ライブラリの更新",
         reply="12 個のライブラリを更新しました。テストはすべて通っています。\n\n大きな版の変更は 1 つだけで、変更点はまとめてあります。",
         summary=("report", "12 個のライブラリを更新し、テストはすべて通りました", [])),
    dict(key="backup", title="バックアップの手順書", folder="docs", prompt="バックアップから戻す手順を文書にして",
         ago=3 * HOUR, end="stop", acked=True, topic="戻す手順の文書",
         reply="戻す手順を docs/restore.md に書きました。実際に 1 回戻して、手順どおりに進むことを確かめてあります。",
         summary=("report", "戻す手順を文書にし、1 回試して確かめました", [])),
    dict(key="csv", title="CSV 取り込みの文字化け", folder="invoice-app", prompt="CSV を取り込むと文字化けするのを直して",
         ago=5 * HOUR, end="stop", acked=True, topic="文字化けの修正",
         reply="文字コードを自動で見分けるようにしました。手元の 3 種類のファイルで確かめてあります。",
         summary=("report", "文字コードを自動で見分けるようにしました", [])),
    dict(key="migrate", title="データ移行の下調べ", folder="shop-api", prompt="新しい DB へ移すときの注意点を調べて",
         ago=26 * HOUR, end="stop", topic="移行の下調べ",
         reply="移すときの注意点を 5 つにまとめました。いちばん大きいのは、日付の型の違いです。",
         summary=("report", "移行の注意点を 5 つにまとめました", [])),
    dict(key="mail", title="お知らせメールの文面", folder="docs", prompt="メンテナンスのお知らせの文面を作って",
         ago=30 * HOUR, end="ended", topic="お知らせの文面"),
]

# 文, 付けるセッション（None は受信箱）, 重要度, あとで, 何日後の日付を付けるか（"fable" は、そのモデルが使えるまで待つもの）
TASKS = [
    ("検証環境で表示を確かめる", "login", 2, False, None),
    ("本番に出す日を決める", "login", 0, False, None),
    ("締め日を経理に確かめる", "report", 1, False, None),
    ("送る前に、文面をもう一度読む", "mail", 0, False, None),
    ("証明書を更新する", None, 3, False, 12),
    ("障害のふりかえりを書く", None, 1, False, None),
    ("週次の定例の資料をまとめる", None, 0, False, None),
    ("設計の見直しを相談する", "fable", 0, False, None),
    ("古いブランチを片付ける", None, 0, True, None),
    ("監視の通知先を見直す", None, 0, True, None),
    ("新しい人向けの手引きを書く", None, 0, True, 30),
]

# 英語の見本（言葉が英語の PC で立てたとき。lang.py）。上の文と、この道具が出す文 → 英語。
# 足し忘れと使っていないものは tests/test_lang.py が見つける
EN = {
    "請求書の PDF 出力を直す": "Fix invoice PDF output",
    "請求書の PDF で、合計の欄がずれるのを直して": "Fix the misaligned total field in the invoice PDF",
    "検索が遅い原因を調べる": "Find out why search is slow",
    "商品一覧の検索が遅い原因を調べて": "Find out why searching the product list is slow",
    "検索の速度の調査": "Search speed investigation",
    "注文の取り消しのテストを足す": "Add tests for order cancellation",
    "注文の取り消しのテストを足して": "Add tests for cancelling an order",
    "取り消しのテスト": "Cancellation tests",
    "月次レポートの自動化": "Automate the monthly report",
    "月次の売上レポートを自動で作れるようにして": "Make the monthly sales report build automatically",
    "集計の処理を書き、先月のデータで試しました。数字は手作業のレポートと合っています。\n\n残っているのは締め日の決め方です。":
        "I wrote the aggregation and tried it on last month's data. The numbers match the hand-made report.\n\nWhat remains is deciding the cut-off date.",
    "集計の締め日は、月末と 25 日のどちらにしますか？": "Should the cut-off date be the end of the month or the 25th?",
    "ログイン画面のデザイン変更": "Redesign the login screen",
    "ログイン画面を新しいデザインに合わせて": "Bring the login screen in line with the new design",
    "ログイン画面の作り直し": "Login screen rebuild",
    "新しいデザインに合わせて、ログイン画面を作り直しました。\n\n手元では表示を確かめてあります。":
        "I rebuilt the login screen to match the new design.\n\nI have checked how it looks locally.",
    "検証環境で表示を確かめる": "Check how it looks on staging",
    "本番に出す日を決める": "Decide the release date",
    "依存ライブラリの更新": "Update dependencies",
    "古くなったライブラリを更新して": "Update the outdated libraries",
    "ライブラリの更新": "Library updates",
    "12 個のライブラリを更新しました。テストはすべて通っています。\n\n大きな版の変更は 1 つだけで、変更点はまとめてあります。":
        "I updated 12 libraries. All tests pass.\n\nOnly one was a major version change, and I have summarized what changed.",
    "12 個のライブラリを更新し、テストはすべて通りました": "Updated 12 libraries; all tests pass",
    "バックアップの手順書": "Backup runbook",
    "バックアップから戻す手順を文書にして": "Write up the steps for restoring from a backup",
    "戻す手順の文書": "Restore procedure doc",
    "戻す手順を docs/restore.md に書きました。実際に 1 回戻して、手順どおりに進むことを確かめてあります。":
        "I wrote the restore steps in docs/restore.md. I ran one real restore and confirmed that the steps work as written.",
    "戻す手順を文書にし、1 回試して確かめました": "Documented the restore steps and verified them with one test run",
    "CSV 取り込みの文字化け": "Garbled text in CSV import",
    "CSV を取り込むと文字化けするのを直して": "Fix the garbled text when importing a CSV",
    "文字化けの修正": "Encoding fix",
    "文字コードを自動で見分けるようにしました。手元の 3 種類のファイルで確かめてあります。":
        "The import now detects the text encoding automatically. I checked it with three kinds of files locally.",
    "文字コードを自動で見分けるようにしました": "The import now detects the encoding automatically",
    "データ移行の下調べ": "Data migration groundwork",
    "新しい DB へ移すときの注意点を調べて": "Look into what to watch out for when moving to the new database",
    "移行の下調べ": "Migration groundwork",
    "移すときの注意点を 5 つにまとめました。いちばん大きいのは、日付の型の違いです。":
        "I summarized five things to watch out for in the move. The biggest is the difference in date types.",
    "移行の注意点を 5 つにまとめました": "Summarized five things to watch out for in the migration",
    "お知らせメールの文面": "Announcement email wording",
    "メンテナンスのお知らせの文面を作って": "Draft the maintenance announcement",
    "お知らせの文面": "Announcement wording",
    "締め日を経理に確かめる": "Confirm the cut-off date with accounting",
    "送る前に、文面をもう一度読む": "Read the wording once more before sending",
    "証明書を更新する": "Renew the certificate",
    "障害のふりかえりを書く": "Write the incident retrospective",
    "週次の定例の資料をまとめる": "Prepare the notes for the weekly meeting",
    "設計の見直しを相談する": "Discuss the design review",
    "古いブランチを片付ける": "Clean up old branches",
    "監視の通知先を見直す": "Review who gets the monitoring alerts",
    "新しい人向けの手引きを書く": "Write a guide for new team members",
    "見本のボードを立てる（作りもののデータ。自分のセッションは出さない）": "Run a demo board (made-up data; your own sessions are not shown)",
    "ブラウザーで開かない": "do not open the browser",
    "ボードを立てられませんでした（ポート {port} が使われていないか、確かめてください）": "Could not start the board (check that port {port} is not in use)",
    "ボードが応答しません": "The board is not responding",
    "見本のボード: {url}  （Ctrl+C で止めます）": "Demo board: {url}  (press Ctrl+C to stop)",
    "止めました": "Stopped",
}


def tx(s):
    """見本の文を、いまの言葉にする"""
    import lang
    return EN.get(s, s) if lang.lang() == "en" else s


# 動いているセッションが、時間とともに進んで見えるようにするための作業（順に回す）
BEATS = {
    "search": [("Bash", {"command": "npm test -- search"}), ("Read", {"file_path": "src/search/query.ts"}),
               ("Grep", {"pattern": "createIndex"}), ("Edit", {"file_path": "src/search/query.ts"})],
    "tests": [("Edit", {"file_path": "test/cancel.test.ts"}), ("Bash", {"command": "npm test -- cancel"}),
              ("Read", {"file_path": "src/orders/cancel.ts"})],
}


def sid_of(key):
    return f"demo-{key}"


def seed(home, now):
    """作りもののセッションとタスクを、ふだんと同じ入口（hook.record）から入れる。"""
    import db
    import hook

    def fire(s, event, at, **kw):
        hook.record({"hook_event_name": event, "session_id": sid_of(s["key"]),
                     "cwd": os.path.join(home, "projects", s["folder"]), "transcript_path": s["log"], **kw}, at)

    os.makedirs(os.path.join(home, "logs"), exist_ok=True)
    for s in SESSIONS:
        s["log"] = os.path.join(home, "logs", sid_of(s["key"]) + ".jsonl")
        lines = [{"type": "custom-title", "customTitle": tx(s["title"])}]
        if s.get("reply"):
            lines.append({"type": "assistant", "message": {"content": [{"type": "text", "text": tx(s["reply"])}]}})
        with open(s["log"], "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines))
        last = now - s["ago"]
        fire(s, "SessionStart", last - 20 * MIN, source="startup")
        fire(s, "UserPromptSubmit", last - 8 * MIN, prompt=tx(s["prompt"]))
        fire(s, "PreToolUse", last - 7 * MIN, tool_name="Read", tool_input={"file_path": "README.md"})
        if s["end"] == "permission":
            fire(s, "Notification", last, message=s["note"], notification_type="permission_prompt")
        elif s["end"] == "running":
            tool, inp = BEATS[s["key"]][0]
            fire(s, "PreToolUse", now - 20, tool_name=tool, tool_input=inp)
        elif s["end"] == "stop":
            fire(s, "Stop", last)
        elif s["end"] == "ended":
            fire(s, "Stop", last - MIN)
            fire(s, "SessionEnd", last, reason="exit")

    con = db.connect()
    try:
        for s in SESSIONS:
            sid, last = sid_of(s["key"]), now - s["ago"]
            if s.get("summary"):  # ふだんは、応答を小さいモデルが 1 行にまとめる。見本では、まとめた結果を直接入れる
                kind, ask, asks = s["summary"]
                con.execute("INSERT OR REPLACE INTO summaries(session_id, stamp, text, state, kind, ask, asks, tries, done_at)"
                            " VALUES (?, ?, ?, 'done', ?, ?, ?, 0, ?)",
                            (sid, last, tx(s["reply"]), kind, tx(ask), json.dumps([tx(a) for a in asks], ensure_ascii=False), last))
            if s.get("topic"):
                con.execute("INSERT OR REPLACE INTO topics(session_id, topic, ts, tries) VALUES (?, ?, ?, 0)", (sid, tx(s["topic"]), now))
            if s.get("acked"):
                con.execute("INSERT OR REPLACE INTO acks(session_id, ts) VALUES (?, ?)", (sid, last + MIN))
            if s.get("stars"):
                con.execute("INSERT OR REPLACE INTO starred(session_id, ts, level) VALUES (?, ?, ?)", (sid, now, s["stars"]))
        for i, (text, key, important, later, days) in enumerate(reversed(TASKS)):
            at = now - (len(TASKS) - i) * HOUR
            text = tx(text)
            if days is not None:
                text = db.with_day(text, datetime.fromtimestamp(now + days * DAY).strftime("%Y-%m-%d"), at) or text
            model = "fable" if key == "fable" else None
            con.execute("INSERT INTO tasks(session_id, text, created_at, important, later, position, model) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (sid_of(key) if key and not model else None, text, at, important, 1 if later else 0, db.top_position(con), model))
        usage(con, now)
        db.bump(con)
        con.commit()
    finally:
        con.close()


def usage(con, now):
    """使用量の見本（ふだんは、アプリのパネルが 1 分ごとに送ってくる）。"""
    import db
    iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    db.kv_set(con, "usage", json.dumps({"windows": [
        {"label": "All models", "percentUsed": 41, "resetsAt": iso(now + 3 * DAY)},
        {"label": "Fable", "percentUsed": 36, "resetsAt": iso(now + 3 * DAY)},
        {"label": "5-hour limit", "percentUsed": 23, "resetsAt": iso(now + 2 * HOUR)},
    ]}))


def beat(n):
    """動いているセッションの「いまの作業」を 1 つ進める（しばらく何も届かないと「応答なし?」になるため）。"""
    import db
    import hook
    for s in SESSIONS:
        if s["end"] == "running":
            tool, inp = BEATS[s["key"]][n % len(BEATS[s["key"]])]
            hook.record({"hook_event_name": "PreToolUse", "session_id": sid_of(s["key"]), "tool_name": tool, "tool_input": inp})
    con = db.connect()
    try:
        usage(con, time.time())
        con.commit()
    finally:
        con.close()


def main():
    ap = argparse.ArgumentParser(description=tx("見本のボードを立てる（作りもののデータ。自分のセッションは出さない）"))
    ap.add_argument("--port", type=int, default=4778)
    ap.add_argument("--no-open", action="store_true", help=tx("ブラウザーで開かない"))
    args = ap.parse_args()

    # 置き場は決まった名前の一時フォルダ（前の回が途中で止められて残っていても、ここで作り直すので増えない）
    home = os.path.join(tempfile.gettempdir(), "session-board-demo")
    shutil.rmtree(home, ignore_errors=True)
    os.makedirs(home)
    # 記録の置き場とポートを、見本用に向ける（この道具が入れる分と、立てるボードの両方）
    os.environ.update({"SESSION_BOARD_DIR": os.path.join(home, "status"), "SESSION_BOARD_PORT": str(args.port)})
    # 立てるボードは、ホームも一時フォルダにする（自分のセッションの記録・アプリの記録を読ませない）
    env = dict(os.environ, HOME=home, USERPROFILE=home, SESSION_BOARD_APP_DATA=os.path.join(home, "app"), SESSION_BOARD_DEMO="1")
    url = f"http://127.0.0.1:{args.port}/"
    server = None
    try:
        seed(home, time.time())
        server = subprocess.Popen([sys.executable, os.path.join(REPO, "server.py")], cwd=REPO, env=env)
        for _ in range(50):
            try:
                urllib.request.urlopen(url + "api/state", timeout=2).close()
                break
            except OSError:
                if server.poll() is not None:
                    sys.exit(tx("ボードを立てられませんでした（ポート {port} が使われていないか、確かめてください）").format(port=args.port))
                time.sleep(0.2)
        else:
            sys.exit(tx("ボードが応答しません"))
        print(tx("見本のボード: {url}  （Ctrl+C で止めます）").format(url=url), flush=True)
        if not args.no_open:
            import osdep
            osdep.open_url(url)
        n = 0
        while server.poll() is None:
            time.sleep(15)
            n += 1
            beat(n)
    except KeyboardInterrupt:
        pass
    finally:
        if server and server.poll() is None:
            server.terminate()
            try:
                server.wait(5)
            except subprocess.TimeoutExpired:
                server.kill()
        shutil.rmtree(home, ignore_errors=True)
        print(tx("止めました"), flush=True)


if __name__ == "__main__":
    main()
