"""フックの記録（hook.record）のテスト。ツールの前後のフックは裏で動く（async）ので、書き込む順番が前後しても
状態が戻らないことを確かめる。DB は一時フォルダ（tests/__init__.py と check.py が SESSION_BOARD_DIR を向ける）。"""
import itertools
import unittest

import db
import hook

_n = itertools.count(1)


class Order(unittest.TestCase):
    def setUp(self):
        self.sid = f"test-hook-{next(_n)}"

    def send(self, event, at, **more):
        hook.record(dict({"hook_event_name": event, "session_id": self.sid, "cwd": "C:/x"}, **more), at)

    def row(self):
        con = db.connect()
        try:
            return tuple(con.execute("SELECT state, detail, updated_at FROM sessions WHERE session_id = ?", (self.sid,)).fetchone())
        finally:
            con.close()

    def tool(self, event, at, name="Read", **more):
        self.send(event, at, tool_name=name, tool_input={"file_path": f"C:/x/{name}.txt"}, **more)

    def test_in_order(self):
        self.send("UserPromptSubmit", 100.0, prompt="やって")
        self.tool("PreToolUse", 101.0)
        self.assertEqual(self.row(), ("running", "Read: Read.txt", 101.0))
        self.tool("PostToolUse", 102.0)
        self.assertEqual(self.row()[::2], ("running", 102.0))
        self.send("Stop", 103.0)
        self.assertEqual(self.row()[::2], ("idle", 103.0))

    def test_late_tool_event_after_stop(self):
        # 応答の完了（103）のあとに、その前のツールの知らせ（102）が遅れて書かれても、「実行中」に戻さない
        self.send("UserPromptSubmit", 100.0, prompt="やって")
        self.send("Stop", 103.0)
        self.tool("PostToolUse", 102.0)
        self.tool("PreToolUse", 101.0)
        self.assertEqual(self.row(), ("idle", "応答完了", 103.0))

    def test_late_tool_event_after_permission(self):
        # 許可待ち（102）のあとに、その前の PreToolUse（101）が遅れて書かれても、「許可待ち」のまま
        self.send("UserPromptSubmit", 100.0, prompt="やって")
        self.send("Notification", 102.0, message="Claude needs your permission to use Bash", notification_type="permission_prompt")
        self.tool("PreToolUse", 101.0, name="Bash")
        self.assertEqual(self.row()[0], "permission")
        # 許可したあとの PostToolUse（105）は新しいので、「実行中」に戻る
        self.tool("PostToolUse", 105.0, name="Bash")
        self.assertEqual(self.row()[::2], ("running", 105.0))

    def test_question_card_is_not_a_permission_text(self):
        # 質問のカードの知らせは「許可」の文で届く。記録するのは「質問に答えてください。」（状態は permission のまま）
        self.send("UserPromptSubmit", 100.0, prompt="やって")
        self.send("Notification", 102.0, message="Claude needs your permission to use AskUserQuestion", notification_type="permission_prompt")
        self.assertEqual(self.row(), ("permission", "質問に答えてください。", 102.0))
        # ふつうの許可は、届いた文のまま
        self.send("Notification", 104.0, message="Claude needs your permission to use Bash", notification_type="permission_prompt")
        self.assertEqual(self.row(), ("permission", "Claude needs your permission to use Bash", 104.0))

    def test_pre_and_post_swapped(self):
        self.send("UserPromptSubmit", 100.0, prompt="やって")
        self.tool("PreToolUse", 101.0, name="Grep")
        self.tool("PostToolUse", 103.0, name="Edit")
        self.tool("PreToolUse", 102.0, name="Edit")   # 遅れて届いた
        self.assertEqual(self.row()[::2], ("running", 103.0))  # 時刻は戻らない

    def test_late_background_start_after_stop(self):
        # 裏で始めた作業の知らせが、応答の完了より遅れて書かれた：「裏で作業中」に直す
        self.send("UserPromptSubmit", 100.0, prompt="やって")
        self.send("Stop", 103.0)
        self.send("PostToolUse", 102.0, tool_name="Bash", tool_input={"command": "long", "run_in_background": True},
                  tool_response="Command running in background with ID: abc123")
        self.assertEqual(self.row()[0], "background")

    def test_late_background_start_after_end(self):
        self.send("UserPromptSubmit", 100.0, prompt="やって")
        self.send("SessionEnd", 103.0, reason="other")
        self.send("PostToolUse", 102.0, tool_name="Bash", tool_input={"command": "long", "run_in_background": True},
                  tool_response="Command running in background with ID: abc124")
        self.assertEqual(self.row()[0], "ended")
        con = db.connect()
        left = con.execute("SELECT COUNT(*) FROM bg_tasks WHERE session_id = ? AND done_at IS NULL", (self.sid,)).fetchone()[0]
        con.close()
        self.assertEqual(left, 0)


class Prompt(unittest.TestCase):
    """指示の文面の読み取り（hook.prompt_of）と、画面に出す指示（server.shown_prompt）"""

    def test_plain(self):
        self.assertEqual(hook.prompt_of("在庫の数を  確かめて\nください"), ("指示", "在庫の数を 確かめて ください"))

    def test_app_noise_is_removed(self):
        raw = "直して<system-reminder>内部の注意</system-reminder> <widget_context_hint>(Written by the app)</widget_context_hint>"
        self.assertEqual(hook.prompt_of(raw), ("指示", "直して"))
        self.assertEqual(hook.prompt_of("以下です <pasted_content id=\"5d35\">本文</pasted_content>"), ("指示", "以下です 本文"))

    def test_continuations_are_not_instructions(self):
        self.assertEqual(hook.prompt_of('<agent-message from="aebf92">[Subagent hand-back] 報告…</agent-message>'),
                         ("続き（サブエージェントの報告）", ""))
        self.assertEqual(hook.prompt_of("<side-sessions-event>None of the sessions…</side-sessions-event>"),
                         ("続き（ほかのセッションの知らせ）", ""))
        self.assertEqual(hook.prompt_of("<task-notification><task-id>abc</task-id></task-notification>"),
                         ("続き（アプリからの知らせ）", ""))
        self.assertEqual(hook.prompt_of('<agent-message from="x">閉じが無い'), ("続き（サブエージェントの報告）", ""))

    def test_user_words_win_over_continuation(self):
        raw = '<agent-message from="x">報告</agent-message>\nそれなら B 案で進めて'
        self.assertEqual(hook.prompt_of(raw), ("指示", "それなら B 案で進めて"))

    def test_scheduled_and_relayed(self):
        self.assertEqual(hook.prompt_of('<scheduled-task name="daily-patrol" file="C:\\x\\SKILL.md">本文</scheduled-task>'),
                         ("自動タスク", "daily-patrol"))
        self.assertEqual(hook.prompt_of('<cross-session-message from="a">棚卸しを始めて</cross-session-message>'),
                         ("指示（ほかのセッションから）", "棚卸しを始めて"))

    def test_shown_prompt(self):
        import server
        self.assertEqual(server.shown_prompt("指示: 直して"), "直して")
        self.assertEqual(server.shown_prompt("指示（ほかのセッションから）: 棚卸しを始めて"), "棚卸しを始めて")
        self.assertEqual(server.shown_prompt("自動タスク: daily-patrol"), "自動タスク daily-patrol")
        self.assertIsNone(server.shown_prompt("続き（サブエージェントの報告）"))
        self.assertIsNone(server.shown_prompt("指示: "))
        # 前の書式の記録（内部の書式がそのまま入っている）
        self.assertIsNone(server.shown_prompt('指示: <agent-message from="aebf92"> [Subagent hand-back] The text below'))
        self.assertEqual(server.shown_prompt('指示: <scheduled-task name="patrol" file="C:\\x'), "自動タスク patrol")
        self.assertEqual(server.shown_prompt("指示: 改善したほうがよいでしょうか？ <widget_context_hint>(Written by the"), "改善したほうがよいでしょうか？")

    def test_running_row_shows_last_real_instruction(self):
        # 指示 → サブエージェントの報告で続き：ボードの「指示：」は、利用者の指示のまま
        import server
        sid = f"test-prompt-{next(_n)}"
        hook.record({"hook_event_name": "UserPromptSubmit", "session_id": sid, "prompt": "在庫を確かめて"}, 100.0)
        hook.record({"hook_event_name": "UserPromptSubmit", "session_id": sid,
                     "prompt": '<agent-message from="x">報告</agent-message>'}, 200.0)
        con = db.connect()
        try:
            self.assertEqual(server.recent_prompts(con, sid, 1), ["在庫を確かめて"])
            self.assertEqual(con.execute("SELECT detail, first_prompt FROM sessions WHERE session_id = ?", (sid,)).fetchone()[:],
                             ("続き（サブエージェントの報告）", "在庫を確かめて"))
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
