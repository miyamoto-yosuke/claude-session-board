"""セッションボードの写しを、Cloudflare の Worker に送る（README の「Cloudflare に置く」）。

- PC から外へ送るだけ。外から PC への入口は作らない（ボードは 127.0.0.1 のまま）。
- 設定のファイル（CONFIG）が無ければ、何もしない。サーバー（server.py）が、起動したときにスレッドで動かす。
- 変わったときだけ送る（MIN_GAP 秒より詰めない）。変わらなくても HEARTBEAT 秒ごとに送る（ページが「PC は動いている」と分かるように）。
- Claude は使わない（トークンは 0）。載せる中身は、写し（snapshot/build.py）と同じ：載せる項目を先に決める・値に見える形を伏せ字にする・
  伏せる一覧（exclude）のものは文を伏せる。置く前の読み通しは無い（読むのは、Access のログインをした本人だけ）。
- 秘密の値（key）は、表示も記録もしない。

手で1回送る： python remote_push.py --once
"""
import hashlib
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

from snapshot import build

STATUS = os.path.join(os.path.expanduser("~"), ".claude", "status")
CONFIG = os.path.join(STATUS, "board_remote.json")   # {"url": "https://…/push", "key": "…"}。git に入れない
LOG = os.path.join(STATUS, "remote_push.log")
CHECK_EVERY = 30                          # 変わったかを見る間隔（秒）
MIN_GAP = 120                             # 送る間隔の下限（秒）。動いているセッションがあると状態は数秒ごとに変わるので、ここで抑える（1日 720 回まで）
HEARTBEAT = build.LIVE_HEARTBEAT * 60     # 変わらなくても送る間隔（秒）
VOLATILE = ("now", "rev", "tag", "usage")  # 見るたびに変わる項目（変わったかどうかの判定から外す）


def load_config(path=CONFIG):
    """→ {"url", "key", "min_gap"}。無い・形が違うときは None（送らない）"""
    try:
        with open(path, encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(c, dict):
        return None
    url, key = c.get("url"), c.get("key")
    if not (isinstance(url, str) and url.startswith("https://") and url.endswith("/push") and isinstance(key, str) and len(key) >= 32):
        return None
    gap = c.get("min_gap")
    return {"url": url, "key": key, "min_gap": gap if isinstance(gap, (int, float)) and gap >= 30 else MIN_GAP}


def stable(state):
    """状態の指紋：見るたびに変わる項目を除いて、変わったかどうかを見る"""
    core = {k: v for k, v in state.items() if k not in VOLATILE}
    core["usage_percent"] = (state.get("usage") or {}).get("percent_used")
    return hashlib.sha256(json.dumps(core, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def log(text):
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 200_000:  # 大きくなったら、作り直す
            os.remove(LOG)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass


def http_send(config, payload):
    body = json.dumps({"files": payload}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(config["url"], data=body, method="PUT", headers={
        "Authorization": "Bearer " + config["key"], "Content-Type": "application/json; charset=utf-8", "User-Agent": "session-board-push"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


class Pusher:
    def __init__(self, config, send=http_send, get_state=None, assemble=None):
        self.config = config
        self.send = send
        self.get_state = get_state or (lambda: build.get("/api/state"))
        self.assemble = assemble or (lambda state: build.assemble(True, live=True, state=state))
        self.sent = {}          # 名前 → 送ってある中身のハッシュ
        self.last_push = 0.0
        self.last_stable = None

    def due(self, mark, now):
        if now - self.last_push >= HEARTBEAT:
            return True
        return mark != self.last_stable and now - self.last_push >= self.config["min_gap"]

    def step(self, now=None):
        """1回分。送ったら、送ったファイルの名前の一覧。送らなかったら None"""
        now = time.time() if now is None else now
        state = self.get_state()
        mark = stable(state)
        if not self.due(mark, now):
            return None
        files, _info, _state = self.assemble(state)
        payload, marks = {}, {}
        for name, data in files.items():
            text = data.decode("utf-8") if isinstance(data, bytes) else data
            marks[name] = digest(text)
            if self.sent.get(name) != marks[name]:
                payload[name] = {"body": text, "etag": marks[name][:32]}
        self.send(self.config, payload)
        self.sent.update({name: marks[name] for name in payload})
        self.last_push, self.last_stable = now, mark
        return sorted(payload)

    def run(self):
        wait, failed = CHECK_EVERY, False
        while True:
            try:
                sent = self.step()
                if failed or (sent and len(sent) > 2):  # ふだんの回（state.json だけ）は書かない
                    log("送りました: " + ", ".join(sent) if sent else "つながりました")
                wait, failed = CHECK_EVERY, False
            except urllib.error.HTTPError as err:
                log(f"送れませんでした（HTTP {err.code}）")
                wait, failed = min(wait * 2, 600), True
            except Exception as err:  # ネットワークが切れている・ボードが読めない など。止めずに、間をあけてやり直す
                log(f"送れませんでした（{type(err).__name__}）")
                wait, failed = min(wait * 2, 600), True
            time.sleep(wait)


def start():
    """設定があれば、送るスレッドを始める。→ 始めたか"""
    config = load_config()
    if not config:
        return False
    threading.Thread(target=Pusher(config).run, name="remote-push", daemon=True).start()
    log("始めました")
    return True


if __name__ == "__main__":
    cfg = load_config()
    if not cfg:
        print("設定がありません（または形が違います）:", CONFIG)
        sys.exit(1)
    if "--once" in sys.argv:
        try:
            names = Pusher(cfg).step()
        except urllib.error.HTTPError as err:
            print(f"送れませんでした（HTTP {err.code}）")
            sys.exit(1)
        print("送りました:", ", ".join(names))
    else:
        Pusher(cfg).run()
