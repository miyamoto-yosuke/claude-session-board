"""サーバーの入口の確認（Handler.guard）のテスト。空いている番号で本物のサーバーを立てて、要求を送る。
DB は一時フォルダ（tests/__init__.py と check.py が SESSION_BOARD_DIR を向ける）。"""
import http.client
import json
import os
import re
import threading
import unittest
from datetime import date, timedelta

import server


class Guard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.QuietServer(("127.0.0.1", 0), server.Handler)
        cls.httpd.daemon_threads = True
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.me = f"127.0.0.1:{server.PORT}"  # ボードの名前（入口の確認が見るのは、この名前）

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def ask(self, method, path, host=None, origin=None, ctype="application/json", body="{}"):
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        con.putrequest(method, path, skip_host=True)
        con.putheader("Host", host or self.me)
        if origin:
            con.putheader("Origin", origin)
        data = body.encode("utf-8") if method != "GET" else b""
        if data and ctype:
            con.putheader("Content-Type", ctype)
        con.putheader("Content-Length", str(len(data)))
        con.endheaders(data)
        r = con.getresponse()
        out = (r.status, json.loads(r.read().decode("utf-8") or "{}"))
        con.close()
        return out

    def test_board_itself(self):
        self.assertEqual(self.ask("GET", "/api/debug/hits")[0], 200)
        self.assertEqual(self.ask("GET", "/api/debug/hits", host=f"localhost:{server.PORT}")[0], 200)
        # ボードの画面からの書き込み（Origin はボード自身）
        self.assertEqual(self.ask("POST", "/api/usage/claim", origin=f"http://{self.me}")[0], 200)

    def test_panel_and_commands(self):
        # パネル・コマンドは Origin を付けない
        self.assertEqual(self.ask("POST", "/api/usage/claim")[0], 200)

    def test_open_in_app(self):
        """「開く」：サーバーが組み立てたアプリのリンクだけを OS に渡す。アプリが知らないセッションは 404 で、何も開かない"""
        opened, real = [], server.osdep.open_url
        server.osdep.open_url = lambda url: opened.append(url) or True
        try:
            aid = "local_01234567-89ab-cdef-0123-456789abcdef"
            self.assertEqual(self.ask("POST", "/api/sessions/open-none/open")[0], 404)
            self.ask("POST", "/api/sessions/open-a/app", body=json.dumps({"app_id": aid, "link": "https://evil.example/x"}))
            self.assertEqual(self.ask("POST", "/api/sessions/open-a/open")[0], 200)   # 形の違うリンクは使わず、IDから組み立てる
            self.ask("POST", "/api/sessions/open-b/app", body=json.dumps({"app_id": aid, "link": "claude://claude.ai/other/" + aid}))
            self.assertEqual(self.ask("POST", "/api/sessions/open-b/open")[0], 200)
            self.assertEqual(opened, ["claude://claude.ai/epitaxy/" + aid, "claude://claude.ai/other/" + aid])
            self.assertEqual(self.ask("POST", "/api/sessions/open-a/open", origin="https://evil.example")[0], 403)
            self.assertEqual(len(opened), 2)
        finally:
            server.osdep.open_url = real

    def test_queue(self):
        """席を離れているときの「短い列」：文で返る。入口の確認は、ほかの口と同じ"""
        status, out = self.ask("GET", "/api/queue")
        self.assertEqual(status, 200)
        self.assertTrue(out["text"].startswith("セッションボード：待ちの列（"))
        self.assertIn("■ 要対応", out["text"])
        self.assertEqual(set(out) >= {"text", "attention", "asks", "rest", "now"}, True)
        self.assertEqual(self.ask("GET", "/api/queue", host="evil.example")[0], 403)

    def test_other_host_is_refused(self):
        # 外のドメインを 127.0.0.1 に向け直す手口：Host がボードの名前でない
        self.assertEqual(self.ask("GET", "/api/debug/hits", host=f"evil.example:{server.PORT}")[0], 403)
        self.assertEqual(self.ask("GET", "/api/state", host="evil.example")[0], 403)

    def test_other_site_is_refused(self):
        self.assertEqual(self.ask("POST", "/api/usage/claim", origin="http://evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/usage/claim", origin="null")[0], 403)
        self.assertEqual(self.ask("GET", "/api/debug/hits", origin="https://evil.example")[0], 403)
        self.assertEqual(self.ask("DELETE", "/api/tasks/999999", origin="http://evil.example")[0], 403)

    def test_form_post_is_refused(self):
        # ほかのサイトのフォームが送れる種類（text/plain など）の本文は受け取らない
        self.assertEqual(self.ask("POST", "/api/tasks", ctype="text/plain", body='{"text": "x"}')[0], 403)
        self.assertEqual(self.ask("PATCH", "/api/tasks/999999", ctype="application/x-www-form-urlencoded", body="a=1")[0], 403)

    def test_bulk_ack(self):
        # まとめて済み・その取り消し
        sids = ["test-ack-1", "test-ack-2", "test-ack-3"]
        self.assertEqual(self.ask("POST", "/api/acks", body=json.dumps({"session_ids": sids, "acked": True})), (200, {"ok": True, "n": 3}))
        con = server.db.connect()
        count = lambda: con.execute("SELECT COUNT(*) FROM acks WHERE session_id LIKE 'test-ack-%'").fetchone()[0]
        self.assertEqual(count(), 3)
        self.ask("POST", "/api/acks", body=json.dumps({"session_ids": sids[:2], "acked": False}))
        self.assertEqual(count(), 1)
        con.close()

    def test_refusals_are_counted(self):
        self.ask("GET", "/api/debug/hits", host="evil.example")
        hits = self.ask("GET", "/api/debug/hits")[1]
        self.assertIn("refused:host", hits)

    def raw(self, path, host=None):
        """GET → (状態, Content-Type, 中身)"""
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        con.putrequest("GET", path, skip_host=True)
        con.putheader("Host", host or self.me)
        con.endheaders()
        r = con.getresponse()
        out = (r.status, r.getheader("Content-Type") or "", r.read())
        con.close()
        return out

    def test_board_parts(self):
        # 画面と、画面が読み込む部品（board.css・js/*.js）。画面が指すものは、ぜんぶ取れる
        status, ctype, body = self.raw("/")
        self.assertEqual((status, ctype), (200, "text/html; charset=utf-8"))
        html = body.decode("utf-8")
        names = re.findall(r'<script\b[^>]*\bsrc="([^"]+)"', html) + re.findall(r'<link\b[^>]*\bhref="([^"]+)"', html)
        self.assertIn("board.css", names)
        self.assertIn("js/base.js", names)
        here = os.path.dirname(os.path.abspath(server.__file__))
        for n in names:
            status, ctype, body = self.raw("/" + n)
            self.assertEqual(status, 200, n)
            self.assertEqual(ctype, "text/css; charset=utf-8" if n.endswith(".css") else "text/javascript; charset=utf-8", n)
            with open(os.path.join(here, *n.split("/")), "rb") as f:
                self.assertEqual(body, f.read(), n)
        # 決めた名前のほかは、フォルダにあっても出さない
        for bad in ("/server.py", "/js/../server.py", "/js/%2e%2e/server.py", "/js/Base.js", "/js/base.js.bak", "/js/nope.js",
                    "/board.db", "/tests/board_test.js", "/README.md", "/js/", "/js/x/base.js"):
            self.assertEqual(self.raw(bad)[0], 404, bad)
        # 部品も、ほかの名前（Host）で来たものには出さない
        self.assertEqual(self.raw("/board.css", host="evil.example")[0], 403)
        self.assertEqual(self.raw("/js/base.js", host="evil.example")[0], 403)

    def task(self, tid):
        return next((t for t in self.ask("GET", "/api/state")[1]["tasks"] if t["id"] == tid), None)

    def test_task_round_trip(self):
        # 足す → 変える → 済み → 元に戻す → 消す
        self.assertEqual(self.ask("POST", "/api/tasks", body=json.dumps({"text": "  "}))[0], 400)
        status, made = self.ask("POST", "/api/tasks", body=json.dumps({"text": " テストのタスク ", "important": True}))
        self.assertEqual(status, 200)
        tid = made["id"]
        t = self.task(tid)
        self.assertEqual((t["text"], t["important"], bool(t["later"]), bool(t["done"]), t["session_id"]), ("テストのタスク", 1, False, False, None))

        self.ask("PATCH", f"/api/tasks/{tid}", body=json.dumps({"text": " 直した文 ", "important": 9, "later": True}))
        t = self.task(tid)
        self.assertEqual((t["text"], t["important"], bool(t["later"])), ("直した文", 3, True))  # 星は 0〜3 に丸める
        self.ask("PATCH", f"/api/tasks/{tid}", body=json.dumps({"text": "   "}))
        self.assertEqual(self.task(tid)["text"], "直した文")  # 空の文では上書きしない

        self.ask("PATCH", f"/api/tasks/{tid}", body=json.dumps({"done": True}))
        self.assertTrue(self.task(tid)["done"])
        self.ask("PATCH", f"/api/tasks/{tid}", body=json.dumps({"restore": {"done": 0, "done_at": None, "text": "戻した文", "id": 999}}))
        t = self.task(tid)
        self.assertEqual((bool(t["done"]), t["text"], t["id"]), (False, "戻した文", tid))  # 戻せる項目だけを戻す

        self.assertEqual(self.ask("DELETE", f"/api/tasks/{tid}")[0], 200)
        self.assertIsNone(self.task(tid))

    def test_task_day(self):
        # 日付を付ける：文の先頭に書く。先の日付なら「あとで」へ、今日なら「今やる」へ（受信箱のタスクだけ）
        tid = self.ask("POST", "/api/tasks", body=json.dumps({"text": "見積を送る"}))[1]["id"]
        ahead, today = date.today() + timedelta(days=7), date.today()
        self.assertEqual(self.ask("PATCH", f"/api/tasks/{tid}", body=json.dumps({"day": ahead.isoformat()}))[0], 200)
        t = self.task(tid)
        self.assertEqual((t["text"], t["day"], bool(t["later"])), (f"{ahead.month}/{ahead.day} 見積を送る", ahead.isoformat(), True))
        # 付け直す：前の日付は残さない
        self.ask("PATCH", f"/api/tasks/{tid}", body=json.dumps({"day": today.isoformat()}))
        t = self.task(tid)
        self.assertEqual((t["text"], t["day"], bool(t["later"])), (f"{today.month}/{today.day} 見積を送る", today.isoformat(), False))
        # 読めない日付は断り、文は変えない
        self.assertEqual(self.ask("PATCH", f"/api/tasks/{tid}", body=json.dumps({"day": "あした"}))[0], 400)
        self.assertEqual(self.task(tid)["text"], f"{today.month}/{today.day} 見積を送る")
        self.ask("DELETE", f"/api/tasks/{tid}")


class Stream(unittest.TestCase):
    """ボードへの配信（/api/stream）：応答の文は頭だけ、細かい変化は差分だけ"""

    @classmethod
    def setUpClass(cls):
        # この PC で動いている本物のセッションの記録を読ませない。読ませると、テストの途中で本物のセッションの
        # 状態が変わったときに「差分」の代わりに「全体」が届いて、ときどき落ちる（2026-12-25）
        from unittest import mock
        cls.patches = [mock.patch.object(server, "recent_transcripts", lambda: {}),
                       mock.patch.object(server.autotasks, "signature", lambda now: ())]
        for x in cls.patches:
            x.start()
        cls.httpd = server.QuietServer(("127.0.0.1", 0), server.Handler)
        cls.httpd.daemon_threads = True
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        for x in cls.patches:
            x.stop()

    def events(self, r):
        """SSE を1件ずつ読む → (種類, データ)。ping は飛ばす"""
        kind, data = "message", []
        while True:
            line = r.readline().decode("utf-8").rstrip("\r\n")
            if line.startswith("event:"):
                kind = line[6:].strip()
            elif line.startswith("data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                yield kind, json.loads("\n".join(data))
                kind, data = "message", []

    def test_light_then_minor(self):
        import time
        import hook
        now = time.time()
        long_text = "## 結果\n" + "あ" * 3000
        hook.record({"hook_event_name": "UserPromptSubmit", "session_id": "test-stream-done", "prompt": "まとめて"}, now - 60)
        con = server.db.connect()
        con.execute("UPDATE sessions SET state = 'idle', hint = ? WHERE session_id = 'test-stream-done'", (long_text,))
        con.close()
        hook.record({"hook_event_name": "UserPromptSubmit", "session_id": "test-stream-run", "prompt": "動かして"}, now - 30)
        hook.record({"hook_event_name": "PreToolUse", "session_id": "test-stream-run", "tool_name": "Read",
                     "tool_input": {"file_path": "C:/x/a.txt"}}, now - 20)

        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        con.request("GET", "/api/stream", headers={"Host": f"127.0.0.1:{server.PORT}"})
        r = con.getresponse()
        ev = self.events(r)
        kind, full = next(ev)
        self.assertEqual(kind, "message")
        by = {s["session_id"]: s for s in full["sessions"]}
        done = by["test-stream-done"]
        self.assertTrue(done["hint_more"])
        self.assertLessEqual(len(done["hint"]), server.HINT_HEAD + 1)
        self.assertEqual(by["test-stream-run"]["detail"], "Read: a.txt")

        # 動いているセッションが次のツールを呼ぶ → 差分だけが届く
        hook.record({"hook_event_name": "PreToolUse", "session_id": "test-stream-run", "tool_name": "Grep",
                     "tool_input": {"pattern": "needle"}}, time.time())
        kind, delta = next(ev)
        self.assertEqual(kind, "minor")
        self.assertEqual(set(delta), {"now", "sessions"})
        got = {s["session_id"]: s for s in delta["sessions"]}
        self.assertEqual(got["test-stream-run"]["detail"], "Grep: needle")
        self.assertNotIn("test-stream-done", got)
        con.close()

        # パネル（/api/state）には、これまでどおり全文
        con = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        con.request("GET", "/api/state", headers={"Host": f"127.0.0.1:{server.PORT}"})
        state = json.loads(con.getresponse().read().decode("utf-8"))
        con.close()
        self.assertEqual({s["session_id"]: s for s in state["sessions"]}["test-stream-done"]["hint"], long_text)

    def test_panel_view(self):
        """パネル向け（?view=panel）：出す分だけ文を残す。件数に数えるだけのものは、区画と時刻だけ"""
        import time
        import hook
        now = time.time()
        con = server.db.connect()
        for i in range(server.PANEL_PAST + 3):  # 新しい順に 0, 1, 2, …
            sid = f"test-panel-{i:02d}"
            hook.record({"hook_event_name": "UserPromptSubmit", "session_id": sid, "prompt": "まとめて"}, now - 3000 - i * 60)
            con.execute("UPDATE sessions SET state = 'idle', hint = ?, updated_at = ? WHERE session_id = ?",
                        ("## 結果\n" + "あ" * 2000, now - 3000 - i * 60, sid))
        con.close()
        hook.record({"hook_event_name": "UserPromptSubmit", "session_id": "test-panel-run", "prompt": "動かして"}, now - 5)

        def get(path):
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            c.request("GET", path, headers={"Host": f"127.0.0.1:{server.PORT}"})
            r = c.getresponse()
            raw = r.read()
            c.close()
            return json.loads(raw), len(raw)

        panel, n_panel = get("/api/state?view=panel")
        full, n_full = get("/api/state")
        self.assertLess(n_panel, n_full)
        self.assertNotIn("autotasks", panel)
        self.assertIn("auto_alerts", panel)
        self.assertEqual(len(panel["sessions"]), len(full["sessions"]))  # 件数は変えない
        by = {s["session_id"]: s for s in panel["sessions"]}
        mine = sorted(k for k in by if k.startswith("test-panel-0") or k.startswith("test-panel-1"))
        with_text = [k for k in mine if by[k].get("hint")]
        self.assertTrue(by["test-panel-00"]["hint_more"])
        self.assertLessEqual(len(by["test-panel-00"]["hint"]), server.HINT_HEAD + 1)
        self.assertLessEqual(len(with_text), server.PANEL_PAST)
        last = by[f"test-panel-{server.PANEL_PAST + 2:02d}"]  # いちばん古いもの：文は無いが、区画と時刻はある
        self.assertNotIn("hint", last)
        self.assertNotIn("title", last)
        self.assertNotIn("cwd", last)
        self.assertTrue(last["kind"])
        self.assertTrue(last["updated_at"])
        self.assertEqual(by["test-panel-run"]["kind"], "running")
        self.assertNotIn("hint", by["test-panel-run"])
        self.assertIn("detail", by["test-panel-run"])
        # 前回と同じ印なら、パネル向けでも {unchanged} だけ
        same, _ = get(f"/api/state?view=panel&since={panel['tag']}")
        self.assertTrue(same.get("unchanged"))
        # 全文は、押したときに取りに来る
        hint, _ = get("/api/sessions/test-panel-00/hint")
        self.assertGreater(len(hint["hint"]), 2000)



class Bind(unittest.TestCase):
    """起動のとき、名前の問い合わせ（DNS）をしない。macOS で、許可の表示が出て待ち受けが止まった。"""

    def test_起動で_getfqdn_を呼ばない(self):
        import socket
        real = socket.getfqdn

        def never(*a):
            raise AssertionError("getfqdn を呼んだ")
        socket.getfqdn = never
        try:
            httpd = server.QuietServer(("127.0.0.1", 0), server.Handler)
        finally:
            socket.getfqdn = real
        try:
            self.assertEqual(httpd.server_name, "127.0.0.1")
            self.assertEqual(httpd.server_port, httpd.server_address[1])
            self.assertGreater(httpd.server_port, 0)
        finally:
            httpd.server_close()


class AppOpen(unittest.TestCase):
    def test_アプリの中で開くリンク(self):
        """知らせてきたリンクがあればそれ。無ければアプリのセッションIDから組み立てる。形の違うものは使わない"""
        aid = "local_01234567-89ab-cdef-0123-456789abcdef"
        self.assertEqual(server.app_open(None, aid), "claude://claude.ai/epitaxy/" + aid)
        self.assertEqual(server.app_open("claude://claude.ai/other/" + aid, aid), "claude://claude.ai/other/" + aid)
        self.assertEqual(server.app_open("javascript:alert(1)", aid), "claude://claude.ai/epitaxy/" + aid)
        self.assertEqual(server.app_open("https://example.com/" + aid, None), None)
        self.assertIsNone(server.app_open(None, "local_../x"))
        self.assertIsNone(server.app_open(None, None))


class IsoTime(unittest.TestCase):
    def test_末尾が_Z_の時刻も読める(self):
        """会話ログの時刻は Z で終わる。Python 3.10 までの fromisoformat は Z を読めないので、置き換えてから読む"""
        self.assertEqual(server._iso("2026-12-29T00:00:00.000Z"), server._iso("2026-12-29T00:00:00.000+00:00"))
        self.assertIsNotNone(server._iso("2026-12-29T00:00:00Z"))
        self.assertIsNone(server._iso(None))
        self.assertIsNone(server._iso("x"))


if __name__ == "__main__":
    unittest.main()
