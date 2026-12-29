"""Cloudflare に送る側（remote_push.py）：設定の読み方、変わったときだけ送ること、送る中身"""
import json
import os
import tempfile
import unittest

import remote_push


def state(n=1, now=100.0, **over):
    return {"now": now, "rev": int(now), "tag": str(now), "usage": {"percent_used": 19, "seconds_left": 1000 - now},
            "sessions": [{"session_id": "a", "title": f"名前{n}"}], "tasks": [], "autotasks": [], **over}


class Config(unittest.TestCase):
    def test_load(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.json")
            self.assertIsNone(remote_push.load_config(p))  # 無ければ、送らない
            for bad in ({"url": "http://x.example/push", "key": "k" * 40}, {"url": "https://x.example/other", "key": "k" * 40},
                        {"url": "https://x.example/push", "key": "short"}, {"url": "https://x.example/push"}, ["x"]):
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(bad, f)
                self.assertIsNone(remote_push.load_config(p), bad)
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"url": "https://x.example/push", "key": "k" * 40}, f)
            self.assertEqual(remote_push.load_config(p), {"url": "https://x.example/push", "key": "k" * 40, "min_gap": remote_push.MIN_GAP})
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"url": "https://x.example/push", "key": "k" * 40, "min_gap": 300}, f)
            self.assertEqual(remote_push.load_config(p)["min_gap"], 300)

    def test_stable(self):
        self.assertEqual(remote_push.stable(state(now=100)), remote_push.stable(state(now=999)))  # 時刻だけの違いは、変わったことにしない
        self.assertNotEqual(remote_push.stable(state(1)), remote_push.stable(state(2)))
        self.assertNotEqual(remote_push.stable(state()), remote_push.stable(state(usage={"percent_used": 20})))


class Push(unittest.TestCase):
    def make(self):
        self.now_state = state()
        self.sent = []
        self.fail = False

        def send(config, payload):
            if self.fail:
                raise OSError("down")
            self.sent.append(payload)

        def assemble(st):
            return ({"index.html": b"<html>", "js/base.js": b"1", "state.json": json.dumps(st, ensure_ascii=False), "hints.json": "{}\n"}, {}, st)

        return remote_push.Pusher({"url": "https://x.example/push", "key": "k" * 40, "min_gap": 120}, send, lambda: self.now_state, assemble)

    def test_steps(self):
        p = self.make()
        self.assertEqual(p.step(1000), ["hints.json", "index.html", "js/base.js", "state.json"])  # 最初は、ぜんぶ送る
        self.assertEqual(self.sent[0]["index.html"]["body"], "<html>")
        self.assertRegex(self.sent[0]["index.html"]["etag"], r"^[0-9a-f]{32}$")
        self.assertIsNone(p.step(1030))                    # 変わっていない
        self.now_state = state(2, now=1040)
        self.assertIsNone(p.step(1040))                    # 変わったが、間隔の下限の中
        self.assertEqual(p.step(1121), ["state.json"])     # 下限を過ぎたら、変わったファイルだけ
        self.now_state = state(2, now=1200)
        self.assertIsNone(p.step(1300))                    # 時刻だけの違いでは送らない
        self.assertEqual(p.step(1121 + remote_push.HEARTBEAT), ["state.json"])  # 変わらなくても、ときどき送る（PC が動いている印）
        self.assertEqual(len(self.sent), 3)

    def test_failure_keeps_pending(self):
        p = self.make()
        self.fail = True
        with self.assertRaises(OSError):
            p.step(1000)
        self.assertEqual((p.sent, p.last_push), ({}, 0.0))  # 送れなかった分は、送ったことにしない
        self.fail = False
        self.assertEqual(len(p.step(1001)), 4)


if __name__ == "__main__":
    unittest.main()
