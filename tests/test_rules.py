"""決まり（区画の判定・案件名・日付つきタスク・整理の理由・cron・要約の読み取り）のテスト。
どれも「入力 → 答え」だけの関数なので、DB もサーバーも使わない。README に書いてある決まりを、そのまま試す。"""
import unittest
from datetime import datetime

import autotasks
import db
import placing
import summarize
import triage

NOW = datetime(2026, 12, 24, 12, 0).timestamp()  # 木曜
HOUR, DAY = 3600, 86400


def sess(state, age, **more):
    return dict({"state": state, "updated_at": NOW - age}, **more)


class Placing(unittest.TestCase):
    def place(self, s, has_open=False, acked=False, need=None):
        return placing._place(s, has_open, NOW, acked, need)

    def test_attention(self):
        self.assertEqual(self.place(sess("permission", 60)), ("attention", "許可待ち", False))
        self.assertEqual(self.place(sess("permission", 60, detail="Claude needs your permission to use Bash")), ("attention", "許可待ち", False))
        # 質問のカード（AskUserQuestion）も「許可」の知らせで届く。待っているのは答えなので、「質問」と出す
        self.assertEqual(self.place(sess("permission", 60, detail="Claude needs your permission to use AskUserQuestion")),
                         ("attention", "質問", False))
        self.assertEqual(self.place(sess("permission", 60, detail="Claude needs your permission to use mcp__x__AskUserQuestion")),
                         ("attention", "質問", False))
        self.assertEqual(self.place(sess("permission", 60, detail=placing.QUESTION_DETAIL)), ("attention", "質問", False))

    def test_許可待ちのときに出す文(self):
        self.assertEqual(placing.permission_text("Claude needs your permission to use AskUserQuestion"), placing.QUESTION_DETAIL)
        self.assertEqual(placing.permission_text(placing.QUESTION_DETAIL), placing.QUESTION_DETAIL)
        self.assertEqual(placing.permission_text("Claude needs your permission to use Bash"), "Claude needs your permission to use Bash")
        self.assertEqual(placing.permission_text(None), "")
        self.assertEqual(self.place(sess("stopped", 60, detail="Usage limit reached")), ("attention", "上限で停止", False))
        self.assertEqual(self.place(sess("stopped", 60, detail="OAuth token expired")), ("attention", "ログイン切れで停止", False))
        self.assertEqual(self.place(sess("stopped", 60, detail="500")), ("attention", "エラーで停止", False))

    def test_running(self):
        self.assertEqual(self.place(sess("running", 5 * 60)), ("running", "実行中", False))
        self.assertEqual(self.place(sess("running", 11 * 60)), ("attention", "応答なし?", True))
        # 裏で作業中は、10分たっても「応答なし?」にしない
        self.assertEqual(self.place(sess("background", 30 * 60)), ("running", "裏で作業中", False))

    def test_idle(self):
        self.assertEqual(self.place(sess("idle", HOUR)), ("idle", "完了", False))
        self.assertEqual(self.place(sess("idle", HOUR), acked=True), ("acked", "済み", False))
        self.assertEqual(self.place(sess("idle", 9 * HOUR)), ("parked", "保留", False))

    def test_older_than_a_week(self):
        old = sess("idle", 8 * DAY)
        self.assertIsNone(self.place(old))
        self.assertEqual(self.place(old, has_open=True), ("leftover", "やり残し", False))
        self.assertEqual(self.place(dict(old, stars=1)), ("parked", "保留", False))

    def test_ended(self):
        self.assertEqual(self.place(sess("ended", DAY)), ("ended", "終了", False))
        self.assertEqual(self.place(sess("ended", DAY), has_open=True), ("leftover", "やり残し", False))

    def test_needs_reply_stays(self):
        # 返事・作業が必要な応答は、終了しても・8時間たっても「完了」のまま残す。「済み」で外れる
        self.assertEqual(self.place(sess("ended", 2 * DAY), need="ask"), ("idle", "完了", False))
        self.assertEqual(self.place(sess("idle", 2 * DAY), need="ask"), ("idle", "完了", False))
        self.assertEqual(self.place(sess("idle", 2 * DAY), need="ask", acked=True), ("parked", "保留", False))

    def test_inferred(self):
        self.assertEqual(self.place(sess("running", 10, inferred=True)), ("running", "実行中（推定）", False))
        self.assertEqual(self.place(sess("running", 10, inferred=True, automated=True)), ("running", "実行中（自動）", False))
        self.assertIsNone(self.place(sess("idle", HOUR, inferred=True, automated=True)))  # 自動実行は、終わったら出さない

    def test_classify(self):
        c = placing.classify(sess("running", 60), False, NOW)
        self.assertEqual((c["kind"], c["lane"], c["stalled"]), ("running", "claude", False))
        self.assertIsNone(placing.classify(sess("idle", 8 * DAY), False, NOW))
        # 持ち越し：返事が必要なまま、日をまたいだ
        c = placing.classify(sess("idle", 30 * HOUR, asked_at=NOW - 30 * HOUR), False, NOW, need="ask")
        self.assertTrue(c["carried"])


class Phone(unittest.TestCase):
    """スマホ（Remote Control）から使えるかの印"""

    def test_動いていて_Remote_Control_が入るものは_on(self):
        self.assertEqual(placing.phone({"state": "idle", "updated_at": 200}, True, 100), "on")
        self.assertEqual(placing.phone({"state": "running", "updated_at": 200}, True), "on")

    def test_止まっているものは_sleep(self):
        self.assertEqual(placing.phone({"state": "ended", "updated_at": 200}, True, 100), "sleep")
        self.assertEqual(placing.phone({"state": "idle", "unstarted": True}, True), "sleep")

    def test_アプリの起動より前から更新のないものは_状態が何でも_sleep(self):
        self.assertEqual(placing.phone({"state": "idle", "updated_at": 50}, True, 100), "sleep")
        self.assertEqual(placing.phone({"state": "idle", "updated_at": 50}, True, None), "on")   # 起動の時刻が分からなければ、状態で決める

    def test_Remote_Control_が入らないものは_off(self):
        self.assertEqual(placing.phone({"state": "idle", "updated_at": 200}, False, 100), "off")
        self.assertEqual(placing.phone({"state": "ended"}, False), "off")

    def test_分からないもの_自動実行_記録のないものには出さない(self):
        self.assertIsNone(placing.phone({"state": "idle"}, None))
        self.assertIsNone(placing.phone({"state": "idle", "automated": True}, True))
        self.assertIsNone(placing.phone({"state": "idle", "inferred": True}, True))

    def test_カードの言葉は_画面のスクリプトと同じ(self):
        import os
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "js", "rows.js"), encoding="utf-8") as f:
            js = f.read()
        for key, word in placing.PHONE_TEXT.items():
            self.assertIn(f'{key}: [tr("{word}")', js)


class Names(unittest.TestCase):
    def test_case_of(self):
        self.assertEqual(placing.case_of("★サンプル案件 (fork 2)_fable", None), "サンプル案件")
        self.assertEqual(placing.case_of("■■■☆☆イベント対応 (fork)_Opus", None), "イベント対応")
        self.assertEqual(placing.case_of("メール管理_Opus", None), "メール管理")
        self.assertEqual(placing.case_of("", r"C:\projects\my-app\board"), "my-app/board")

    def test_project_of(self):
        self.assertEqual(placing.project_of(r"C:\projects\sample"), "sample")
        self.assertEqual(placing.project_of(r"C:\Users\x\AppData\Local\Claude-Data\a\scratch-workspaces\b\c"), "フォルダなし")
        self.assertEqual(placing.project_of(None), "")


class TaskDay(unittest.TestCase):
    MADE = datetime(2026, 12, 3, 12, 0).timestamp()

    def day(self, text):
        return db.task_day(text, self.MADE)

    def test_head_date(self):
        self.assertEqual(self.day("12/10 〇〇"), "2026-12-10")
        self.assertEqual(self.day("12月10日 〇〇"), "2026-12-10")
        self.assertEqual(self.day("【12/4】〇〇"), "2026-12-04")
        self.assertEqual(self.day("12/4〜12/9：〇〇"), "2026-12-04")  # 範囲は始まりの日
        self.assertEqual(self.day("明日 〇〇"), "2026-12-04")

    def test_next_year(self):
        self.assertEqual(self.day("1/7 〇〇"), "2027-01-07")  # 12月に「1/7」と書けば来年

    def test_not_a_date(self):
        self.assertIsNone(self.day("〇〇を 12/10 までに"))  # 見るのは先頭だけ
        self.assertIsNone(self.day("13/40 〇〇"))
        self.assertIsNone(self.day(""))

    def test_with_day(self):
        self.assertEqual(db.with_day("〇〇", "2026-12-18", self.MADE), "12/18 〇〇")
        self.assertEqual(db.with_day("12/4〜12/9：〇〇", "2026-12-18", self.MADE), "12/18 〇〇")


class Triage(unittest.TestCase):
    def task(self, id, text, made_days_ago, **more):
        made = NOW - made_days_ago * DAY
        t = {"id": id, "text": text, "created_at": made, "model": None, "session_id": None, "later": 0,
             "touched_at": None, "kept_at": None, "kept_kind": None}
        t.update(more)
        t["day"] = db.task_day(text, made)
        return t

    def kinds(self, tasks, ended=None):
        return {i: [r["kind"] for r in v["reasons"]] for i, v in triage.pick(tasks, ended or {}, NOW).items()}

    def test_reasons(self):
        got = self.kinds([
            self.task(1, "12/20 資料の共有", 14),          # 先頭の日付が過ぎた
            self.task(2, "書類を 12/26 に出す", 4),          # 文の途中に日付
            self.task(3, "きのう足したタスク", 1),            # 理由なし
            self.task(4, "ずっと置いてあるタスク", 23),       # 2週間そのまま
            self.task(5, "セッションの続き", 1, session_id="s1"),
            self.task(6, "同じ文", 1), self.task(7, "同じ文", 1),
        ], ended={"s1": NOW - 3 * DAY})
        self.assertEqual(got[1][0], "over")
        self.assertEqual(got[2], ["nodate"])
        self.assertNotIn(3, got)
        self.assertEqual(got[4], ["stale"])
        self.assertEqual(got[5], ["ended"])
        self.assertEqual(got[6], ["dup"])

    def test_suggest(self):
        got = triage.pick([self.task(2, "書類を 12/26 に出す", 4)], {}, NOW)
        self.assertEqual(got[2]["suggest"], "2026-12-26")

    def test_kept(self):
        # 「このまま」にしたものは、2週間出さない
        t = self.task(4, "ずっと置いてあるタスク", 23, kept_at=NOW - DAY, kept_kind="stale")
        self.assertEqual(self.kinds([t]), {})

    def test_fable_waits_on_purpose(self):
        # Fable 待ちは、わざと待たせているので「2週間」では出さない
        self.assertEqual(self.kinds([self.task(8, "Fable でやる作業", 30, model="fable")]), {})


class Cron(unittest.TestCase):
    def at(self, *a):
        return datetime(*a).timestamp()

    def test_daily(self):
        self.assertEqual(autotasks.cron_next("30 8 * * *", self.at(2026, 12, 24, 9, 0)), self.at(2026, 12, 25, 8, 30))
        self.assertEqual(autotasks.cron_prev("30 8 * * *", self.at(2026, 12, 24, 9, 0)), self.at(2026, 12, 24, 8, 30))

    def test_weekdays(self):
        # 金曜の予定のあとは、月曜
        self.assertEqual(autotasks.cron_next("45 9 * * 1-5", self.at(2026, 12, 25, 10, 0)), self.at(2026, 12, 28, 9, 45))

    def test_describe(self):
        self.assertEqual(autotasks.describe("30 8 * * *"), "毎日 8:30")
        self.assertEqual(autotasks.describe("45 9 * * 1-5"), "平日 9:45")
        self.assertEqual(autotasks.describe("30 10 2-10,20 * *"), "毎月2〜10・20日 10:30")

    def test_unreadable(self):
        self.assertIsNone(autotasks.parse_cron("毎日"))
        self.assertIsNone(autotasks.cron_next("毎日", NOW))


class Summarize(unittest.TestCase):
    def test_quick(self):
        self.assertEqual(summarize.quick("できました。")["kind"], "report")
        self.assertEqual(summarize.quick("このまま進めますか？")["kind"], "question")
        self.assertIsNone(summarize.quick("1行目\n2行目"))
        self.assertIsNone(summarize.quick("あ" * 81))

    def test_parse_kind_follows_content(self):
        # 種類は、モデルの答えた kind より、残っていることの中身で決める
        got = summarize.parse('{"kind": "report", "ask": "A を押してください", "todo": ["A を押す"], "check": []}')
        self.assertEqual(got["kind"], "request")
        got = summarize.parse('{"kind": "report", "ask": "画面を作りました", "todo": [], "check": ["画面を見る"]}')
        self.assertEqual(got["kind"], "review")
        got = summarize.parse('{"kind": "question", "ask": "終わりました", "todo": [], "check": []}')
        self.assertEqual(got["kind"], "report")

    def test_parse_items(self):
        got = summarize.parse('前置き {"kind": "request", "ask": "2つお願いします", "todo": ["A を押す", "B を送る"], "check": []} 後書き')
        self.assertEqual(got["asks"], ["A を押す", "B を送る"])

    def test_parse_unreadable(self):
        self.assertIsNone(summarize.parse("JSON ではない答え"))
        self.assertIsNone(summarize.parse('{"kind": "その他", "ask": "x"}'))
        self.assertIsNone(summarize.parse(None))

    def test_label_and_need(self):
        self.assertEqual(summarize.label("request", 2), "お願い 2件")
        self.assertEqual(summarize.label("question", 3), "質問")
        self.assertEqual(summarize.label("report", 0), "報告")
        self.assertEqual(summarize.need("report"), "read")
        self.assertEqual(summarize.need("review"), "ask")


if __name__ == "__main__":
    unittest.main()
