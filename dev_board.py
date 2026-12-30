"""試し用のボード（http://127.0.0.1:4778/）。画面やサーバーを直している途中の確認に使う。

  python dev_board.py     起動する（止めるときは Ctrl+C。Claude から動かすときは、裏で動かして、終わったら止める）

本物のボード（4777）との違い：
  - 画面（board.html・board.css・js/*.js）は、フォルダにある編集中のファイルをそのまま出す（本物は、コミット済みのものを出す）
  - データは、起動したときの board.db の写し（~/.claude/status-dev/）。何を押しても、本物のタスクやセッションは変わらない。
    写しなので、起動したあとのセッションの動きは入ってこない
  - Windows の通知とバックアップはしない。見出しに「試し用」と出る
"""
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = os.environ.get("SESSION_BOARD_DEV_PORT", "4778")
REAL = os.path.join(os.path.expanduser("~"), ".claude", "status", "board.db")
DEV_DIR = os.path.join(os.path.expanduser("~"), ".claude", "status-dev")


def copy_db():
    os.makedirs(DEV_DIR, exist_ok=True)
    dest = os.path.join(DEV_DIR, "board.db")
    for name in ("board.db", "board.db-wal", "board.db-shm"):
        try:
            os.remove(os.path.join(DEV_DIR, name))
        except OSError:
            pass
    if not os.path.exists(REAL):
        return
    src = sqlite3.connect(f"file:{REAL.replace(os.sep, '/')}?mode=ro", uri=True)
    out = sqlite3.connect(dest)
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()


def main():
    copy_db()
    # db.py・server.py を読み込む前に決める（読み込んだときの値が使われるため）
    os.environ.update(SESSION_BOARD_DIR=DEV_DIR, SESSION_BOARD_PORT=PORT, SESSION_BOARD_DEV="1")
    sys.path.insert(0, HERE)
    import server

    from lang import T
    print(T("試し用のボード: {url} （データは board.db の写し。止めるときは Ctrl+C）", url=f"http://127.0.0.1:{PORT}/"), flush=True)
    try:
        server.main()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
