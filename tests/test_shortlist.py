"""席を離れているときに見る「短い列」（shortlist.py）のテスト"""
import unittest

import shortlist

NOW = 1_800_000_000
H = 3600


def sess(sid, **kw):
    base = {"session_id": sid, "title": sid, "lane": "you", "kind": "idle", "ask_kind": "question", "ask": f"{sid} の質問", "updated_at": NOW - H}
    base.update(kw)
    return base


class Pick(unittest.TestCase):
    def test_order_and_limits(self):
        ss = [sess("old", updated_at=NOW - 4 * 86400),                       # 3日より前 → 残りに数える
              sess("review", ask_kind="review"),                              # 確認 → 残りに数える
              sess("q1", updated_at=NOW - 2 * H), sess("q2", ask_kind="request", updated_at=NOW - H),
              sess("asked", updated_at=NOW - 10, asked_at=NOW - 5 * H),       # 並びは、応答が終わった時刻
              sess("stop", kind="attention", lane="you", ask_kind=None, ask=None, label="上限で停止", detail="上限に達しました"),
              sess("run", kind="running", lane="claude", ask_kind=None),
              sess("done", lane="done", kind="ended")]
        p = shortlist.pick(ss, NOW)
        self.assertEqual([s["session_id"] for s in p["attention"]], ["stop"])
        self.assertEqual([s["session_id"] for s in p["asks"]], ["q2", "q1", "asked"])
        self.assertEqual((p["rest"], p["running"]), (2, 1))
        many = [sess(f"s{i:02d}", updated_at=NOW - i * 60) for i in range(20)]
        p = shortlist.pick(many, NOW)
        self.assertEqual((len(p["asks"]), p["rest"]), (shortlist.LIMIT, 5))

    def test_render(self):
        ss = [sess("q1", title="★サンプル業務", stars=2, ask="公開して\nよいですか", updated_at=NOW - 2 * H),
              sess("nolink", title="", cwd="C:\\projects\\sample\\", ask=None, topic="集計の見直し", ask_kind="request", updated_at=NOW - 2 * 86400),
              sess("stop", kind="attention", ask_kind=None, ask=None, label="許可待ち", detail="Bash の許可を待っています", updated_at=NOW - 120)]
        text, p = shortlist.render(ss, NOW, 32400, {"q1": "https://claude.ai/code/session_01AAAAAAAAAAAAAAAAAAAAAAAA"})
        lines = text.splitlines()
        self.assertRegex(lines[0], r"^セッションボード：待ちの列（\d+/\d+ \d+:\d\d 時点）$")
        self.assertIn("■ 要対応 1 件", lines)
        self.assertIn("1. stop（許可待ち・2分前）", lines)
        self.assertIn("   Bash の許可を待っています", lines)
        self.assertIn("■ 質問・依頼 2 件（3 日以内、新しい順）", lines)
        i = lines.index("2. ★★★サンプル業務（質問・2時間前）")
        self.assertEqual(lines[i + 1:i + 3], ["   公開して", "   https://claude.ai/code/session_01AAAAAAAAAAAAAAAAAAAAAAAA"])
        j = lines.index("3. sample（依頼・2日前）")
        self.assertEqual(lines[j + 1:j + 3], ["   集計の見直し", "   （開く番地なし）"])
        self.assertEqual(lines[-1], "ほかに、あなたの番 0 件・動いているもの 0 件。全体は、机のボードで見ます。")
        self.assertNotIn("よいですか", text)  # 1行だけ

    def test_empty(self):
        text, p = shortlist.render([], NOW)
        self.assertIn("■ 要対応 0 件", text)
        self.assertIn("■ 質問・依頼 0 件", text)

    def test_web_url(self):
        ok = "session_01BBBBBBBBBBBBBBBBBBBBBBBB"
        self.assertEqual(shortlist.web_url({"bridgeSessionIds": ["session_01OLDOLDOLDOLD", ok]}), "https://claude.ai/code/" + ok)
        self.assertIsNone(shortlist.web_url({"bridgeSessionIds": [ok], "isArchived": True}))
        self.assertIsNone(shortlist.web_url({"bridgeSessionIds": ["../evil", 5]}))
        self.assertIsNone(shortlist.web_url({}))

    def test_remote_on(self):
        self.assertIsNone(shortlist.remote_on({}))                                   # 項目を書いていないファイル
        self.assertTrue(shortlist.remote_on({"remoteControlAutoEligible": True}))    # 新しいセッションに自動で入る
        self.assertFalse(shortlist.remote_on({"remoteControlAutoEligible": False}))
        self.assertTrue(shortlist.remote_on({"remoteControlAutoEligible": False, "remoteControlUserEnabled": True}))   # 自分で入れた
        self.assertFalse(shortlist.remote_on({"remoteControlAutoEligible": True, "remoteControlUserEnabled": False}))  # 自分で切った
        self.assertTrue(shortlist.remote_on({"remoteControlUserEnabled": True}))

    def test_small_things(self):
        self.assertEqual([shortlist.ago(x) for x in (0, 59, 61 * 60, 25 * H, 3 * 86400)], ["1分前", "1分前", "1時間前", "1日前", "3日前"])
        self.assertEqual(shortlist.one_line("\n  ## 見出し   です\n次"), "## 見出し です")
        self.assertEqual(len(shortlist.one_line("あ" * 200)), 90)


if __name__ == "__main__":
    unittest.main()
