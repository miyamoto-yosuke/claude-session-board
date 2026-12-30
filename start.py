"""ボードのサーバーを起動して、ブラウザで開く（すでに起動していれば、開くだけ）。どの OS でも同じ。

  python start.py            起動して開く
  python start.py --no-open  起動だけ
"""
import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WAIT = 60        # 起動を待つ長さ（秒）
HINT_AFTER = 5   # これだけ待っても起動しなければ、許可の表示に触れる一言を出す
sys.path.insert(0, HERE)
import hook  # noqa: E402
import osdep  # noqa: E402
from lang import T  # noqa: E402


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
    # はじめての起動では、OS が許可を求める表示を出して、押されるまで起動が止まることがある（macOS で実際にあった）。
    # 短く待って「失敗」と出すと、実際はそのあと起動していて迷うので、長めに待ち、途中で一言出す
    start, hinted = time.time(), False
    while not listening() and time.time() - start < WAIT:
        if not hinted and time.time() - start > HINT_AFTER:
            print(T("起動を待っています。OS が許可を求める表示を出していたら、許可してください。"), flush=True)
            hinted = True
        time.sleep(0.2)
    if not listening():
        print(T("起動を確かめられませんでした。OS の許可の表示が出たままになっていないかを確かめて、もう一度試してください。"
                "記録は ~/.claude/status/server.log にあります。"))
        return 1
    print(T("セッションボード: {url}", url=url))
    if "--no-open" not in argv:
        osdep.open_url(url)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
