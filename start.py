"""ボードのサーバーを起動して、ブラウザで開く（すでに起動していれば、開くだけ）。どの OS でも同じ。

  python start.py            起動して開く
  python start.py --no-open  起動だけ
"""
import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hook  # noqa: E402
import osdep  # noqa: E402


def listening():
    try:
        socket.create_connection(("127.0.0.1", hook.BOARD_PORT), timeout=0.3).close()
        return True
    except OSError:
        return False


def main(argv):
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    url = f"http://127.0.0.1:{hook.BOARD_PORT}/"
    hook.ensure_server()
    end = time.time() + 10
    while not listening() and time.time() < end:
        time.sleep(0.2)
    if not listening():
        print("起動を確かめられませんでした。~/.claude/status/server.log を見てください。")
        return 1
    print(f"セッションボード: {url}")
    if "--no-open" not in argv:
        osdep.open_url(url)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
