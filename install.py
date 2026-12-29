"""~/.claude/settings.json にセッションボードのフックを登録／解除する。

  python install.py              登録（変更前の settings.json をバックアップしてから追記）
  python install.py --uninstall  解除（このボードのフックだけを取り除く）
"""
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(os.path.expanduser("~"), ".claude", "settings.json")
EVENTS = ["SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "Notification", "Stop", "SessionEnd"]
MARK = "session-board/hook.py"
# ツールの前後のフックは、Claude を待たせずに裏で動かす（1回に約0.3秒かかり、ツールを呼ぶたびに2回動くため。
# 7日間で約3万回あった）。このフックは許可・拒否を決めないので、裏で動かしても結果は変わらない。
# 順番が大事なもの（指示・許可待ち・応答の完了・開始・終了。全体の約5%）は、これまでどおり待つ。
# 裏で動くと書き込みの順番が前後することがあるので、hook.py の record が古い知らせを見分ける（stale）
ASYNC = ("PreToolUse", "PostToolUse")


def command():
    py = sys.executable
    if os.path.basename(py).lower() == "pythonw.exe":
        py = os.path.join(os.path.dirname(py), "python.exe")
    hook = os.path.join(HERE, "hook.py")
    return f'"{py.replace(os.sep, "/")}" "{hook.replace(os.sep, "/")}"'


def ours(cmd):
    """このボードのフックか。このフォルダの hook.py を呼ぶもの（フォルダの名前が session-board でなくても見分ける）と、
    前からの印（session-board/hook.py）に合うもの。"""
    cmd = cmd.replace("\\", "/")
    return MARK in cmd or (HERE.replace(os.sep, "/") + "/hook.py") in cmd


def strip(hooks):
    for ev in list(hooks):
        kept = []
        for entry in hooks[ev]:
            entry["hooks"] = [h for h in entry.get("hooks", []) if not ours(h.get("command", ""))]
            if entry["hooks"]:
                kept.append(entry)
        if kept:
            hooks[ev] = kept
        else:
            del hooks[ev]


def main():
    uninstall = "--uninstall" in sys.argv
    settings = {}
    if os.path.exists(SETTINGS):
        with open(SETTINGS, encoding="utf-8") as f:
            settings = json.load(f)
        backup = SETTINGS + time.strftime(".bak-%Y%m%d-%H%M%S")
        shutil.copy2(SETTINGS, backup)
        print("バックアップ:", backup)

    hooks = settings.setdefault("hooks", {})
    strip(hooks)
    if not uninstall:
        for ev in EVENTS:
            hook = {"type": "command", "command": command(), "timeout": 10}
            entry = {"hooks": [hook]}
            if ev in ASYNC:
                hook["async"] = True
                entry = {"matcher": "*", **entry}
            hooks.setdefault(ev, []).append(entry)
    if not hooks:
        del settings["hooks"]

    with open(SETTINGS, "w", encoding="utf-8") as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("フックを解除しました。" if uninstall else f"フックを登録しました（{', '.join(EVENTS)}）。")


if __name__ == "__main__":
    main()
