"""送る側の秘密の値（PUSH_KEY）を作って、PC の設定と Worker の両方に入れる。値は、画面にもログにも出さない。

使い方（自分のターミナルで。先に Worker を1回 deploy しておく）:
    python remote/setup_key.py https://session-board.<アカウント>.workers.dev/push

- PC の側：~/.claude/status/board_remote.json に {"url", "key"} を書く（git の外）
- Worker の側：`npx wrangler secret put PUSH_KEY` に、標準入力で渡す
- やり直すと、新しい値に入れ替わる（前の値は使えなくなる）
"""
import json
import os
import secrets
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from lang import T  # noqa: E402
CONFIG = os.path.join(os.path.expanduser("~"), ".claude", "status", "board_remote.json")


def main():
    if len(sys.argv) != 2 or not (sys.argv[1].startswith("https://") and sys.argv[1].endswith("/push")):
        print(__doc__)
        return 1
    key = secrets.token_urlsafe(48)
    done = subprocess.run("npx wrangler secret put PUSH_KEY", input=key, text=True, shell=True, cwd=os.path.join(HERE, "worker"))
    if done.returncode != 0:
        print(T("Worker に登録できませんでした。PC の設定は書いていません。"))
        return 1
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"url": sys.argv[1], "key": key}, f, indent=2)
        f.write("\n")
    try:
        os.chmod(CONFIG, 0o600)   # 鍵が入るので、自分だけが読めるようにする（macOS・Linux。Windows では効かない）
    except OSError:
        pass
    print(T("登録しました。PC の設定:"), CONFIG)
    print(T("ボードを再起動すると、送り始めます（python restart.py）。"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
