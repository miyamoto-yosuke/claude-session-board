"""見本のボード（tools/demo.py）：作りもののデータが、ねらった区画に出ること。
ほかのテストの DB に見本を混ぜないよう、別のプロセス・別の置き場で入れて、結果だけを受け取る。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CODE = r"""
import importlib.util, json, os, sys, time
sys.path.insert(0, os.getcwd())
spec = importlib.util.spec_from_file_location("demo", os.path.join("tools", "demo.py"))
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)
demo.seed(sys.argv[1], time.time())
import db, server
con = db.connect()
s = server.snapshot(con)
print(json.dumps({"sessions": [[x["session_id"], x.get("lane"), x.get("label"), x.get("title"), x.get("topic")] for x in s["sessions"]],
                  "tasks": [[t["text"], t.get("session_id"), t.get("day")] for t in s["tasks"]],
                  "usage": s.get("usage"), "want": [len(demo.SESSIONS), len(demo.TASKS)]}))
"""


class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, HOME=home, USERPROFILE=home, SESSION_BOARD_DIR=os.path.join(home, "status"),
                       SESSION_BOARD_APP_DATA=os.path.join(home, "app"), SESSION_BOARD_DEMO="1", PYTHONIOENCODING="utf-8")
            r = subprocess.run([sys.executable, "-c", CODE, home], cwd=REPO, env=env, capture_output=True, timeout=120)
        if r.returncode:
            raise AssertionError(r.stderr.decode("utf-8", "replace")[-2000:])
        cls.got = json.loads(r.stdout.decode("utf-8").strip().splitlines()[-1])

    def test_見本のセッションだけが_名前つきで出る(self):
        sessions = self.got["sessions"]
        self.assertEqual(len(sessions), self.got["want"][0])
        self.assertTrue(all(sid.startswith("demo-") and title for sid, _lane, _label, title, _topic in sessions))

    def test_どの区画にも出る(self):
        labels = [label for _sid, _lane, label, _title, _topic in self.got["sessions"]]
        for want in ("許可待ち", "実行中", "質問", "報告", "済み", "保留", "やり残し"):
            self.assertIn(want, labels)
        self.assertTrue(any(str(x).startswith("お願い") for x in labels))
        self.assertEqual({lane for _sid, lane, *_ in self.got["sessions"]}, {"you", "claude", "done"})

    def test_タスクと使用量(self):
        tasks = self.got["tasks"]
        self.assertEqual(len(tasks), self.got["want"][1])
        self.assertTrue(any(day for _text, _sid, day in tasks))            # 日付つき
        self.assertTrue(any(sid for _text, sid, _day in tasks))            # セッションに付いたもの
        self.assertEqual(self.got["usage"]["percent_used"], 41)


if __name__ == "__main__":
    unittest.main()
