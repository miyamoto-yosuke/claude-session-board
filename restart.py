"""ボードのサーバー（4777）を入れ直す。server.py などの Python を直したあとに使う（画面の board.html・board.css・js/*.js は、コミットすれば出る）。

  python restart.py

止める相手は、4777番で待ち受けている python だけ（Windows は netstat、macOS・Linux は lsof で確かめる。分からなければ server.pid）。
起動は hook.ensure_server と同じ形（裏で動き、~/.claude/status/server.log に書く）。
"""
import os
import signal
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import db  # noqa: E402
import hook  # noqa: E402
import osdep  # noqa: E402
from lang import T  # noqa: E402

PORT = hook.BOARD_PORT


def listening():
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=0.3).close()
        return True
    except OSError:
        return False


def pid_listening():
    """4777番で待ち受けているプロセスの番号。分からなければ None"""
    return osdep.pid_listening(PORT)


def pid_from_file():
    try:
        with open(os.path.join(db.STATUS_DIR, "server.pid"), encoding="ascii") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def is_python(pid):
    return osdep.is_python(pid)


def wait(want, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if listening() == want:
            return True
        time.sleep(0.2)
    return listening() == want


def main():
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
    if listening():
        pid = pid_listening() or pid_from_file()
        if not pid or not is_python(pid):
            print(T("{port}番で待ち受けているのが、ボードのサーバー（python）か確かめられませんでした（PID {pid}）。止めずに終わります。", port=PORT, pid=pid))
            return 1
        os.kill(pid, signal.SIGTERM)
        if not wait(False, 5):
            print(T("サーバー（PID {pid}）が止まりませんでした。", pid=pid))
            return 1
        print(T("止めました（PID {pid}）。", pid=pid))
    hook.ensure_server()
    if not wait(True, 10):
        print(T("起動を確かめられませんでした。~/.claude/status/server.log を見てください。"))
        return 1
    print(T("起動しました: {url} （PID {pid}）", url=f"http://127.0.0.1:{PORT}/", pid=pid_listening()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
