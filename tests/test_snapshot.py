"""写し（snapshot/build.py・snapshot/src/）のテスト。ボードにも、アプリのファイルにも触らない（入力 → 答えの関数だけ）。"""
import glob
import os
import re
import unittest

from snapshot import build

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return f.read()


class Page(unittest.TestCase):
    def test_page(self):
        """今の board.html から、写しのページを組み立てられる（board.html の形を変えたら、ここで分かる）"""
        html = build.page(read("board.html"))
        self.assertTrue(html.startswith("<!DOCTYPE html>"))
        self.assertIn('<meta name="claude:search"', html)
        self.assertIn('id="snap-note"', html)
        self.assertNotIn("/api/open-external", html)
        order = re.findall(r'<script src="js/([a-z]+)\.js">', html)
        self.assertEqual(order[0], "snapshot")
        self.assertEqual(order[-1], "readonly")
        self.assertEqual([f"js/{n}.js" for n in order[1:-1]], [p for p in build.PARTS if p.startswith("js/")])
        self.assertNotIn("<script>", html)  # じかに書いたスクリプトは残さない

    def test_parts_are_the_board_parts(self):
        """写しに入れる部品は、board.html が読み込むものと同じ"""
        html = read("board.html")
        want = re.findall(r'<link rel="stylesheet" href="([^"]+)">', html) + re.findall(r'<script src="([^"]+)">', html)
        self.assertEqual(build.PARTS, want)

    def test_page_refuses_changed_shape(self):
        with self.assertRaises(ValueError):
            build.page("<html><head><title>別の題名</title></head></html>")

    def test_dark_blocks(self):
        css = read("board.css")
        out = build.dark_blocks(css)
        self.assertEqual(out.count(':root[data-theme="dark"]'), css.count("@media (prefers-color-scheme: dark)"))
        self.assertNotIn(":not(", out)
        self.assertIn("--bg:", out)
        self.assertEqual(out.count("{"), out.count("}"))


class Data(unittest.TestCase):
    def test_slim(self):
        st = {"dev": True, "now": 1.5, "rev": 3, "secret_top": "x",
              "sessions": [
                  {"session_id": "a", "title": "", "cwd": "C:\\projects\\sample\\", "app_link": "claude://x", "state": "idle", "detail": "応答完了",
                   "hint": "長い応答の文", "hint_more": True, "ask": "確かめてください", "asks": ["1", "2"], "topic": "作業名", "new_field": "足された項目"},
                  {"session_id": "b", "title": "名前", "cwd": "/home/x/y", "state": "running", "detail": "Bash: cat secret.txt", "prompt": "指示", "hint": "文"},
                  {"session_id": "c", "title": "名前", "state": "permission", "detail": "許可待ち", "hint": "", "ask": ""}],
              "tasks": [{"id": 1, "session_id": "a", "text": "やること", "done": 0, "send_error": "x", "new_field": 1}],
              "autotasks": [{"id": "t", "cwd": "C:\\x", "path": "C:\\x\\SKILL.md", "title": "題", "runs": [{"text": "結果", "session_id": "a", "at": 1.5, "extra": 1}]}]}
        out = build.slim(st, hints=False)
        self.assertEqual(set(out), {"dev", "now", "rev", "sessions", "tasks", "autotasks"})
        self.assertFalse(out["dev"])
        a, b, c = out["sessions"]
        self.assertEqual(a, {"session_id": "a", "title": "sample", "state": "idle", "detail": "応答完了", "hint": build.NO_HINT,
                             "ask": "確かめてください", "asks": ["1", "2"], "topic": "作業名"})
        self.assertEqual(b, {"session_id": "b", "title": "名前", "state": "running", "detail": "", "prompt": "指示", "hint": ""})  # 今の作業は載せない
        self.assertEqual(c, {"session_id": "c", "title": "名前", "state": "permission", "detail": "許可待ち", "hint": "", "ask": ""})
        self.assertEqual(out["tasks"], [{"id": 1, "session_id": "a", "text": "やること", "done": 0}])
        self.assertEqual(out["autotasks"], [{"id": "t", "title": "題", "runs": [{"text": "結果", "session_id": "a", "at": 1.5}]}])
        self.assertNotIn("長い応答の文", str(out))
        self.assertNotIn("secret", str(out))
        # 応答の文を載せる形（既定）：文と「続きあり」の印だけが増える。ほかは同じ
        full = build.slim(st)
        a2, b2, c2 = full["sessions"]
        self.assertEqual(a2, dict(a, hint="長い応答の文", hint_more=True))
        self.assertEqual(b2, dict(b, hint="文"))
        self.assertEqual(c2, c)
        self.assertNotIn("secret", str(full))

    def test_short_ids_and_times(self):
        full = ["11111111-aaaa", "22222222-bbbb", "33333333-cccc"]
        st = {"now": 10.7, "sessions": [{"session_id": full[0], "updated_at": 5.9}, {"session_id": full[1], "updated_at": None}],
              "tasks": [{"id": 1, "session_id": full[0], "position": -5.5, "created_at": 2.2}, {"id": 2, "session_id": None}],
              "autotasks": [{"id": "t", "session_id": full[2], "next_at": 9.9, "runs": [{"session_id": full[1], "at": 3.3}]}]}
        hints = {full[0]: "全文1", full[1]: "全文2"}
        out = build.round_times(build.short_ids(st, hints))
        self.assertEqual(hints, {"11111111": "全文1", "22222222": "全文2"})  # 応答の全文の ID も同じに直る
        self.assertEqual([s["session_id"] for s in out["sessions"]], ["11111111", "22222222"])
        self.assertEqual([t["session_id"] for t in out["tasks"]], ["11111111", None])
        self.assertEqual(out["autotasks"][0]["session_id"], "33333333")
        self.assertEqual(out["autotasks"][0]["runs"][0], {"session_id": "22222222", "at": 3})
        self.assertEqual((out["now"], out["sessions"][0]["updated_at"], out["tasks"][0]["created_at"], out["autotasks"][0]["next_at"]), (10, 5, 2, 9))
        self.assertEqual(out["tasks"][0]["position"], -5.5)  # 並び順は、そのまま
        # 頭の8字が重なるときは、短くしない
        clash = {"sessions": [{"session_id": "11111111-aaaa"}, {"session_id": "11111111-bbbb"}], "tasks": [], "autotasks": []}
        kept = {"11111111-aaaa": "全文"}
        self.assertEqual([s["session_id"] for s in build.short_ids(clash, kept)["sessions"]], ["11111111-aaaa", "11111111-bbbb"])
        self.assertEqual(kept, {"11111111-aaaa": "全文"})

    def test_drop_empty(self):
        st = {"sessions": [{"session_id": "a", "stars": 0, "acked": False, "hint": "", "asks": [], "forced": None, "title": "名前", "updated_at": 5}],
              "tasks": [{"id": 1, "done": 0, "position": 0.0, "session_id": None, "triage": {}, "text": "x"}],
              "autotasks": [{"id": "t", "run_count": 0, "enabled": False, "runs": [{"text": "", "at": 3}]}, {"id": "u", "runs": []}]}
        out = build.drop_empty(st)
        self.assertEqual(out["sessions"], [{"session_id": "a", "title": "名前", "updated_at": 5}])
        self.assertEqual(out["tasks"], [{"id": 1, "position": 0.0, "text": "x"}])              # 並び順の 0 は残す
        self.assertEqual(out["autotasks"], [{"id": "t", "run_count": 0, "runs": [{"at": 3}]}, {"id": "u"}])  # 回数の 0 は残す

    def test_dump_state(self):
        import json
        st = {"now": 1, "sessions": [{"session_id": "a", "title": "改行\nあり"}, {"session_id": "b"}], "tasks": [], "usage": {"x": 1}}
        text = build.dump_state(st)
        self.assertEqual(json.loads(text), st)
        self.assertEqual(text.count("\n"), len(text.splitlines()))
        self.assertIn('{"session_id":"a","title":"改行\\nあり"},\n{"session_id":"b"}', text)  # 1件1行

    def test_exclude(self):
        """伏せる：行は残して、文だけ伏せる（セッションごと消すと、スマホで待ちに気づけない）"""
        M, S = build.MASKED, build.MASKED_SHORT
        st = {"sessions": [{"session_id": "keep", "title": "残す", "ask": "要約", "hint": "文"},
                           {"session_id": "mask", "title": "名前は残る", "case": "案件", "project": "p", "state": "idle", "lane": "you", "ask_kind": "question",
                            "updated_at": 5, "topic": "作業名", "ask": "要約", "asks": ["1"], "prompt": "指示", "hint": "応答の文", "hint_more": True},
                           {"session_id": "name", "title": "名前も伏せる", "case": "案件", "project": "p", "state": "idle", "hint": "文"}],
              "tasks": [{"id": 1, "session_id": "keep", "text": "a"}, {"id": 2, "session_id": "mask", "text": "付いたタスクは残る"},
                        {"id": 4, "session_id": "keep", "text": "番号で伏せる", "done": 0, "triage": {"reasons": ["理由"]}}],
              "autotasks": [{"id": "a", "session_id": "mask", "note": "要約", "description": "説明", "runs": [{"session_id": "mask", "text": "x", "at": 1}, {"session_id": "keep", "text": "y"}]},
                            {"id": "b", "session_id": "keep", "note": "残す", "runs": []},
                            {"id": "whole", "title": "題は残る", "session_id": "keep", "note": "x", "description": "説明", "runs": [{"session_id": "keep", "text": "z"}]}]}
        self.assertEqual(build.apply_exclude(st, {"mask"}, {4}, {"whole"}, {"name"}), 2)
        self.assertEqual(st["sessions"][0], {"session_id": "keep", "title": "残す", "ask": "要約", "hint": "文"})
        self.assertEqual(st["sessions"][1], {"session_id": "mask", "title": "名前は残る", "case": "案件", "project": "p", "state": "idle", "lane": "you",
                                             "ask_kind": "question", "updated_at": 5, "ask": S, "hint": M})
        self.assertEqual(st["sessions"][2], {"session_id": "name", "title": build.MASKED_NAME, "state": "idle", "ask": S, "hint": M})
        self.assertEqual([t["text"] for t in st["tasks"]], ["a", "付いたタスクは残る", S])
        self.assertEqual(st["tasks"][2], {"id": 4, "session_id": "keep", "text": S, "done": 0})
        self.assertEqual(st["autotasks"][0], {"id": "a", "session_id": "mask", "note": "", "description": "説明",
                                              "runs": [{"session_id": "mask", "text": S, "at": 1}, {"session_id": "keep", "text": "y"}]})
        self.assertEqual(st["autotasks"][1]["note"], "残す")
        self.assertEqual(st["autotasks"][2], {"id": "whole", "title": "題は残る", "session_id": "keep", "note": "", "description": "", "runs": [{"session_id": "keep", "text": S}]})
        self.assertEqual(st["snapshot_masked"], 2)
        self.assertEqual(build.apply_exclude(st, {"mask"}, (), ()), 2)  # 2回かけても同じ。伏せてある数は、全体で数える
        for gone in ("応答の文", "指示", "作業名", "名前も伏せる", "番号で伏せる", "理由"):
            self.assertNotIn(gone, str(st))
        # 絞ったあとも、伏せた行は画面に要るものを持っている（応答の文を載せない形でも）
        for hints in (True, False):
            row = build.slim({"sessions": [dict(st["sessions"][1])], "tasks": [], "autotasks": []}, hints)["sessions"][0]
            self.assertEqual((row["title"], row["ask"], row["state"]), ("名前は残る", S, "idle"))
            self.assertTrue(row["hint"])

    def test_dump_hints(self):
        import json
        hints = {"a": "1行目\n2行目", "b": "x"}
        text = build.dump_hints(hints)
        self.assertEqual(json.loads(text), hints)
        self.assertEqual(text.splitlines()[1], '"a":"1行目\\n2行目",')  # 1件1行
        self.assertEqual(json.loads(build.dump_hints({})), {})

    def test_local_exclude(self):
        """手元の一覧：読み通しで決めたものを足せる。リポジトリの一覧と合わせて使う"""
        import json
        import tempfile
        st = {"sessions": [{"session_id": "11111111-aaaa-bbbb"}, {"session_id": "22222222-aaaa-bbbb"}, {"session_id": "22222222-cccc-dddd"}],
              "tasks": [{"id": 7}], "autotasks": [{"id": "daily-check"}]}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "x.json")
            self.assertEqual(build.add_exclude(["11111111", "7", "daily-check"], st, path),
                             [("session", "11111111-aaaa-bbbb"), ("task", 7), ("autotask", "daily-check")])
            self.assertEqual(build.add_exclude(["22222222-cccc-dddd"], st, path, names=True), [("name", "22222222-cccc-dddd")])  # 前の分は残る
            self.assertEqual(build.read_exclude(path), ({"11111111-aaaa-bbbb", "22222222-cccc-dddd"}, {7}, {"daily-check"}, {"22222222-cccc-dddd"}))
            for bad in ("22222222", "99", "nothing", "1111"):  # 2つに当たる・無い・短すぎる → 何も書かない
                with self.assertRaises(ValueError):
                    build.add_exclude(["7", bad], st, path)
            with self.assertRaises(ValueError):  # 名前を伏せられるのは、セッションだけ
                build.add_exclude(["7"], st, path, names=True)
            self.assertEqual(build.read_exclude(path)[1], {7})
            repo = os.path.join(d, "repo.json")
            with open(repo, "w", encoding="utf-8") as f:
                json.dump({"sessions": ["33333333-aaaa"], "tasks": [1]}, f)
            self.assertEqual(build.load_exclude([repo, path]),
                             ({"33333333-aaaa", "11111111-aaaa-bbbb", "22222222-cccc-dddd"}, {1, 7}, {"daily-check"}, {"22222222-cccc-dddd"}))
            self.assertEqual(build.load_exclude([os.path.join(d, "none.json")]), (set(), set(), set(), set()))

    def test_prune(self):
        """読み通しのあと、組み立て済みのファイルの中で、その分の文だけを伏せる（行と、ほかの中身は、そのまま）"""
        import json
        import tempfile
        M, S = build.MASKED, build.MASKED_SHORT
        st = {"now": 5, "snapshot_masked": 1,
              "sessions": [{"session_id": "aaaaaaaa", "title": "残す", "hint": "文"}, {"session_id": "bbbbbbbb", "title": "名前", "ask": "消える要約", "hint": "消える文", "hint_more": True},
                           {"session_id": "cccccccc", "title": "前から伏せてある", "ask": S, "hint": M}, {"session_id": "dddddddd", "title": "消える名前", "hint": "消える文"}],
              "tasks": [{"id": 1, "session_id": "aaaaaaaa", "text": "残す"}, {"id": 2, "session_id": "bbbbbbbb", "text": "付いているタスクは残る"}, {"id": 3, "text": "消えるタスク"}],
              "autotasks": [{"id": "keep", "title": "残す", "runs": [{"session_id": "bbbbbbbb", "text": "消える要約"}, {"session_id": "aaaaaaaa", "text": "残る"}]},
                            {"id": "mask-me", "title": "題", "description": "消える説明"}, {"id": "plain", "title": "実行なし"}]}
        hints = {"aaaaaaaa": "全文A", "bbbbbbbb": "消える全文"}
        with tempfile.TemporaryDirectory() as d:
            def save():
                with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
                    f.write(build.dump_state(st))
                with open(os.path.join(d, "hints.json"), "w", encoding="utf-8") as f:
                    f.write(build.dump_hints(hints))
            def load():
                with open(os.path.join(d, "state.json"), encoding="utf-8") as f:
                    out = json.load(f)
                with open(os.path.join(d, "hints.json"), encoding="utf-8") as f:
                    return out, json.load(f)
            save()
            self.assertEqual(build.prune(d, ["bbbbbbbb", "3", "mask-me"]), {"sessions": 1, "tasks": 1, "autotasks": 1})
            out, left = load()
            self.assertEqual(left, {"aaaaaaaa": "全文A"})
            self.assertEqual([s["title"] for s in out["sessions"]], ["残す", "名前", "前から伏せてある", "消える名前"])
            self.assertEqual(out["sessions"][1], {"session_id": "bbbbbbbb", "title": "名前", "ask": S, "hint": M})
            self.assertEqual([t["text"] for t in out["tasks"]], ["残す", "付いているタスクは残る", S])
            self.assertEqual(out["autotasks"], [{"id": "keep", "title": "残す", "runs": [{"session_id": "bbbbbbbb", "text": S}, {"session_id": "aaaaaaaa", "text": "残る"}]},
                                                {"id": "mask-me", "title": "題"}, {"id": "plain", "title": "実行なし"}])
            self.assertEqual((out["snapshot_masked"], out["now"]), (2, 5))
            self.assertEqual(build.prune(d, ["dddddddd"], names=True), {"sessions": 1, "tasks": 0, "autotasks": 0})
            out, left = load()
            self.assertEqual(out["sessions"][3], {"session_id": "dddddddd", "title": build.MASKED_NAME, "ask": S, "hint": M})
            self.assertEqual(out["snapshot_masked"], 3)
        self.assertNotIn("消える", json.dumps(out, ensure_ascii=False))

    def test_exclude_file(self):
        """exclude.json は読める形で、セッションは ID の形、タスクは番号"""
        sessions, tasks, autotasks, names = build.read_exclude(os.path.join(os.path.dirname(build.__file__), "exclude.json"))
        self.assertLessEqual(names, sessions | names)
        for a in autotasks:
            self.assertIsInstance(a, str)
        for sid in sessions:
            self.assertRegex(sid, r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
        for t in tasks:
            self.assertIsInstance(t, int)

    def test_redact_values(self):
        for text in ("鍵は sk-abcdefghijklmnop1234 です", "AKIAABCDEFGHIJKLMNOP", "xoxb-1234567890-abcdef", "ghp_abcdefghijklmnopqrstuv",
                     "Authorization: Bearer abcdefghijklmnop.qrstuv", "password: hunter2hunter", "パスワード＝Abc12345!", "API_KEY=abcdef123456",
                     "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"):
            out, n = build.redact(text)
            self.assertGreaterEqual(n, 1, text)
            self.assertIn(build.HIDDEN, out)
            for secret in ("abcdefghijklmnop", "hunter2", "Abc12345", "abcdef123456", "MIIabc", "1234567890-abcdef"):
                self.assertNotIn(secret, out)

    def test_redact_keeps_prose(self):
        for text in ("あるサイトは毎月 13 日ごろにパスワードの変更を求めてきます", "パスワードは、私からは読むことも入れることもしません。",
                     "EXAMPLE_PASSWORD=（本番のパスワード）", "パスワード：変更が必要です", "npx wrangler secret put EXAMPLE_TOKEN。更新するまで",
                     "トークンが期限切れ（2027/1/31）", "https://claude.ai/" + "artifact/AAAAAAAAAAAAAAAAAAAAAA"):
            self.assertEqual(build.redact(text), (text, 0))

    def test_redact_all(self):
        count = [0]
        out = build.redact_all({"a": ["password: hunter2hunter", 3, None], "b": {"c": "そのまま"}}, count)
        self.assertEqual(out, {"a": ["password: " + build.HIDDEN, 3, None], "b": {"c": "そのまま"}})
        self.assertEqual(count, [1])

    def test_links(self):
        recs = [
            {"cliSessionId": "now", "priorCliSessionIds": ["old"], "bridgeSessionIds": ["session_01AAAAAAAAAAAA", "session_01BBBBBBBBBBBB"]},
            {"cliSessionId": "old", "bridgeSessionIds": ["session_01CCCCCCCCCCCC"]},        # 今のIDを持つファイルが勝つ
            {"cliSessionId": "arch", "bridgeSessionIds": ["session_01DDDDDDDDDDDD"], "isArchived": True},
            {"cliSessionId": "none", "bridgeSessionIds": []},
            {"cliSessionId": "bad", "bridgeSessionIds": ["javascript:alert(1)", "session_01/../x"]},
            {"cliSessionId": "last", "lastAssistantCliSessionId": "last2", "bridgeSessionIds": ["session_01EEEEEEEEEEEE"]},
        ]
        self.assertEqual(build.links_from(recs), {
            "now": "https://claude.ai/code/session_01BBBBBBBBBBBB", "old": "https://claude.ai/code/session_01CCCCCCCCCCCC",
            "last": "https://claude.ai/code/session_01EEEEEEEEEEEE", "last2": "https://claude.ai/code/session_01EEEEEEEEEEEE"})


class ReadOnly(unittest.TestCase):
    def test_every_action_is_sorted(self):
        """ボードの data-act は、どれも「変える」か「読む」かに分けてある（足したのに分け忘れると、写しでは止まるが、ここでも分かる）"""
        src = read("snapshot", "src", "readonly.js")
        sets = {}
        for name in ("WRITE_ACTS", "READ_ACTS"):
            m = re.search(name + r" = new Set\(\[(.*?)\]\)", src, re.S)
            sets[name] = set(re.findall(r'"([a-z]+)"', m.group(1)))
        self.assertFalse(sets["WRITE_ACTS"] & sets["READ_ACTS"])
        used = set()
        for p in glob.glob(os.path.join(HERE, "js", "*.js")) + [os.path.join(HERE, "board.html")]:
            with open(p, encoding="utf-8") as f:
                used |= set(re.findall(r'data-act="([a-z]+)"', f.read()))
        self.assertTrue(used)
        self.assertEqual(used - sets["WRITE_ACTS"] - sets["READ_ACTS"], set())

    def test_link_pattern_matches_builder(self):
        """画面（js/rows.js の openLink）が通すリンクの形は、build.py とサーバー（shortlist.web_url）が作る形と同じ"""
        src = read("js", "rows.js")
        self.assertIn(r"/^https:\/\/claude\.ai\/code\/session_[A-Za-z0-9]+$/", src)
        url = build.links_from([{"cliSessionId": "a", "bridgeSessionIds": ["session_01AAAAAAAAAAAA"]}])["a"]
        self.assertRegex(url, r"^https://claude\.ai/code/session_[A-Za-z0-9]+$")
        import shortlist
        self.assertEqual(shortlist.web_url({"bridgeSessionIds": ["session_01AAAAAAAAAAAA"]}), url)


class Connector(unittest.TestCase):
    """コネクターから読むページ（アーティファクト用）"""

    def test_names_agree(self):
        """コネクターの名前と道具の名前は、ページの部品・組み立て・Worker で同じ"""
        src = read("snapshot", "src", "connector.js")
        self.assertIn(f'const SERVER = "{build.CONNECTOR_NAME}", TOOL = "{build.CONNECTOR_TOOLS[0]}"', src)
        worker = read("remote", "worker", "src", "mcp.js")
        for tool in build.CONNECTOR_TOOLS:
            self.assertIn(f'name: "{tool}"', worker)

    def test_files(self):
        """状態は入れない。snapshot.js の代わりに connector.js を、ボードのスクリプトより先に読み込む"""
        files = build.connector_files()
        self.assertNotIn("state.json", files)
        self.assertNotIn("hints.json", files)
        self.assertNotIn("js/snapshot.js", files)
        html = files["index.html"]
        self.assertNotIn("js/snapshot.js", html)
        self.assertLess(html.index('src="js/connector.js"'), html.index('src="js/base.js"'))
        self.assertLess(html.index('src="js/live.js"'), html.index('src="js/readonly.js"'))
        for m in re.finditer(r'(?:src|href)="([^"]+\.(?:js|css))"', html):
            self.assertIn(m.group(1), files)

    def test_denied_codes_have_words(self):
        """見てはいけなくなったときの知らせは、理由ごとに文がある（ひとまとめの文にしない）"""
        src = read("snapshot", "src", "connector.js")
        denied = set(re.findall(r'"([a-z_]+)"', re.search(r"const DENIED = new Set\(\[(.*?)\]\)", src, re.S).group(1)))
        words = set(re.findall(r"^    ([a-z_]+): ", src, re.M))
        self.assertEqual(denied - words - {"held_export", "user_changed"}, set())


if __name__ == "__main__":
    unittest.main()
