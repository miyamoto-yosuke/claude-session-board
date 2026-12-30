"""言葉（日本語・英語）のテスト。足し忘れを見つけるのが主な役目。

  画面（js）  : 画面に出る日本語は tr("…")・tr`…` で囲んであるか。囲んだ文は js/en.js にあるか。js/en.js に使っていない文が無いか
  サーバー側  : 同じことを、T("…") と lang_en.py で
  どちらも    : 英語の文に、式の入れ忘れ・日本語の残り・画面を壊す記号が無いか
新しく文を足して、ここで止まったとき：画面に出る文なら囲んで英語を足す。出ない文（正規表現・内部の印）なら、下の一覧に足す。
"""
import ast
import json
import os
import re
import string
import tempfile
import unittest
from html.parser import HTMLParser

import lang
import lang_en
import osdep
from tests import strings

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 画面のスクリプト。board.html が読み込むものと、スマホ用の写しの部品
SNAPSHOT_JS = ["snapshot/src/snapshot.js", "snapshot/src/readonly.js"]
# 囲まなくてよい日本語（画面のスクリプト）
JS_ALLOW = {"js/lang.js": ["・"]}   # 箇条書きの頭。英語のときは別の記号にするので、辞書を通さない
# 英語にしていない画面（手元だけで使う、コネクターのページ）
NOT_TRANSLATED_JS = ["snapshot/src/connector.js"]

# サーバー側で、利用者に見える文を出すファイル
PY_FILES = ["placing.py", "autotasks.py", "triage.py", "summarize.py", "hook.py", "notifier.py", "notify.py", "server.py", "db.py",
            "nexttask.py", "install.py", "start.py", "restart.py", "dev_board.py", "snapshot/build.py", "remote/setup_key.py"]
# 囲まなくてよい日本語（文の頭）。画面にも通知にも、そのままでは出ないもの
PY_ALLOW = {
    "placing.py": ["スマホ可", "停止中", "スマホ未接続",             # PHONE_TEXT：画面の言葉と合っているかを見るためだけの写し
                   "\\s*[(（]"],                                   # セッション名から「(fork」より後ろを除く正規表現
    "triage.py": ["(?<![", ],                                      # タスクの文から日付を読む正規表現
    "summarize.py": ["あなたは、", "\n\nLanguage:", "「」。、"],     # モデルに渡す文面（英語のときは、末尾に英語の一言を足す）と、名前から取り除く記号
    "notify.py": ["セッションボード"],                              # 窓の名前（画面には出ない）
    "db.py": ["\nCREATE TABLE", "^[\\s【", "今日", "本日", "明日", "明後日"],   # 表の定義と、タスクの文から日付を読む決まり
    "snapshot/build.py": ["暗い色の決まり", "名前を伏せられるのは", "当たるものがありません", "写しで、文を伏せるもの", "(?i)((?:passw",
                          "board.html ", "<!DOCTYPE html>", "<script>\n// ", "\n/* 暗い色", "写しのページの形が", "<title>セッションボード</title>"],   # 作る側の誤りの知らせ・正規表現・部品の目印
}


def read(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return f.read()


def board_js():
    """board.html が読み込むスクリプト（読み込む順）"""
    return re.findall(r'<script src="([^"]+)">', read("board.html"))


def en_js():
    src = read("js", "en.js")
    assert src.startswith("const EN = {") and src.rstrip().endswith("};"), "js/en.js は「const EN = {…};」の形（中身は JSON）"
    return json.loads(src[len("const EN = "):].rstrip().rstrip(";"))


class Static(HTMLParser):
    """board.html にじかに書いてある文（js/lang.js の trPage が替えるもの）"""
    def __init__(self):
        super().__init__()
        self.texts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style")
        self.texts += [v.strip() for a, v in attrs if a in ("title", "placeholder", "aria-label") and v and strings.JA.search(v)]

    def handle_endtag(self, tag):
        self.skip -= tag in ("script", "style")

    def handle_data(self, data):
        if not self.skip and strings.JA.search(data):
            self.texts.append(data.strip())


def page_strings():
    """board.html の → (じかに書いた文, じかに書いたスクリプトの中身)"""
    html = read("board.html")
    p = Static()
    p.feed(html)
    return p.texts, re.findall(r"<script>(.*?)</script>", html, re.S)


class Screen(unittest.TestCase):
    def sources(self):
        out = {n: read(*n.split("/")) for n in board_js() + SNAPSHOT_JS if n != "js/en.js"}
        for i, src in enumerate(page_strings()[1]):
            out[f"board.html のスクリプト {i + 1}"] = src
        return out

    def test_画面に出る日本語は_囲んである(self):
        for name, src in self.sources().items():
            left = [(ln, s) for ln, s in strings.bare(src) if s not in JS_ALLOW.get(name, [])]
            self.assertEqual(left, [], f"{name}：画面に出る文は tr(\"…\") か tr`…` で囲み、js/en.js に英語を足す")

    def test_囲んだ文は_英語の辞書にある(self):
        en = en_js()
        for name, src in self.sources().items():
            missing = [k for k in strings.keys(src) if k not in en]
            self.assertEqual(missing, [], f"{name}：js/en.js に英語が無い")
        missing = [k for k in page_strings()[0] if k not in en]
        self.assertEqual(missing, [], "board.html にじかに書いた文の英語が、js/en.js に無い")

    def test_英語の辞書に_使っていない文が無い(self):
        used = set(page_strings()[0])
        for src in self.sources().values():
            used.update(strings.keys(src))
        self.assertEqual([k for k in en_js() if k not in used], [])

    def test_英語の文の形(self):
        for k, v in en_js().items():
            n = k.count("{}")
            self.assertEqual(set(map(int, re.findall(r"\{(\d+)\}", v))), set(range(n)), f"式の数が合わない: {k} → {v}")
            self.assertIsNone(re.search(r'[<>"&]', v), f"画面を壊す記号がある（引用は “ ” を使う）: {v}")
            self.assertIsNone(strings.JA.search(v), f"日本語が残っている: {v}")

    def test_tr_という名前を_ほかに使っていない(self):
        """t はタスクの変数にあちこちで使っている。tr を変数にすると、その中で文を出せなくなる"""
        for name, src in self.sources().items():
            found = re.findall(r"\b(?:const|let|var|function)\s+tr\b|[(,]\s*tr\s*[,)=]\s*(?:=>|\{)?", src)
            self.assertEqual(len(found), 1 if name == "js/lang.js" else 0, name)

    def test_英語にしていない画面は_囲んでいない(self):
        for name in NOT_TRANSLATED_JS:
            self.assertEqual(strings.keys(read(*name.split("/"))), [], name)

    def test_スタイルの中の言葉に_英語の決まりがある(self):
        """content: "…" に書いた日本語は、html[lang="en"] の同じ相手に、英語の content を持つ"""
        for name in (("board.css",), ("snapshot", "src", "snapshot.css")):
            css = read(*name)
            for sel, _ in re.findall(r'^([^{}\n/]+?)\s*\{[^{}]*content:\s*"([^"]*)"', css, re.M):
                body = re.search(re.escape(sel) + r'\s*\{[^{}]*content:\s*"([^"]*)"', css).group(1)
                if strings.JA.search(body) and not sel.startswith("html[lang="):
                    self.assertRegex(css, r'html\[lang="en"\] ' + re.escape(sel) + r'\s*\{[^{}]*content:\s*"[^"]+"', f"{name[-1]}：{sel}")

    def test_写しに入れる部品に_言葉の部品がある(self):
        import sys
        sys.path.insert(0, os.path.join(HERE, "snapshot"))
        import build
        self.assertIn("js/en.js", build.PARTS)
        self.assertIn("js/lang.js", build.PARTS)


class Scanner(unittest.TestCase):
    def test_文字列とテンプレートを拾う(self):
        src = 'const a = tr("済み"), b = "そのまま"; // "コメント"\nconst re = /["`]日本語/g;\nconst c = tr`ほか ${n} 件`, d = `<b>${tr("中")}</b>${x ? "外" : ""}`;'
        self.assertEqual(strings.keys(src), ["済み", "ほか {} 件", "中"])
        self.assertEqual(strings.bare(src), [(1, "そのまま"), (3, "外")])

    def test_書いた形を_実際の文字にする(self):
        self.assertEqual(strings.keys(r'tr("a\nb\u3042")'), ["a\nbあ"])


def t_calls(src):
    """→ (T("…") の文, 囲んでいない日本語の文字列 [(行, 文)])。説明の文（docstring）は見ない"""
    tree = ast.parse(src)
    doc, inside = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
            doc.add(id(n.body[0].value))
    keys = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "T" and n.args \
                and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
            keys.append(n.args[0].value)
            inside.add(id(n.args[0]))
    bare = [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and strings.JA.search(n.value)
            and id(n) not in doc and id(n) not in inside]
    return keys, bare


class Server(unittest.TestCase):
    def scan(self):
        return {n: t_calls(read(*n.split("/"))) for n in PY_FILES}

    def test_囲んだ文は_英語の辞書にある(self):
        for name, (keys, _) in self.scan().items():
            self.assertEqual([k for k in keys if k not in lang_en.EN], [], f"{name}：lang_en.py に英語が無い")

    def test_囲んでいない日本語は_英語があるか_一覧にある(self):
        """T(変数) で出す文は、囲んでいなくても lang_en.py に英語があればよい"""
        for name, (_, bare) in self.scan().items():
            allow = PY_ALLOW.get(name, [])
            left = [(ln, s[:40]) for ln, s in bare if s not in lang_en.EN and not any(s.startswith(a) for a in allow)]
            self.assertEqual(left, [], f"{name}：利用者に見える文なら T(\"…\") で囲む。見えない文なら tests/test_lang.py の PY_ALLOW に足す")

    def test_T_に渡す名前が_文の名前と合う(self):
        """T("…{n}件", n=3) の {名前} と、渡す名前が同じ（違うと、その文を出すときに止まる）"""
        for name in PY_FILES:
            for n in ast.walk(ast.parse(read(*name.split("/")))):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "T" and n.args \
                        and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                    want = {f for _, f, _, _ in string.Formatter().parse(n.args[0].value) if f}
                    got = {k.arg for k in n.keywords}
                    if got or want:
                        self.assertEqual(got, want, f"{name}:{n.lineno} {n.args[0].value[:30]}")

    def test_英語の辞書に_使っていない文が無い(self):
        used = set()
        for keys, bare in self.scan().values():
            used.update(keys)
            used.update(s for _, s in bare)
        self.assertEqual([k for k in lang_en.EN if k not in used], [])

    def test_英語の文の形(self):
        names = lambda s: {f for _, f, _, _ in string.Formatter().parse(s) if f}   # noqa: E731
        for k, v in lang_en.EN.items():
            self.assertEqual(names(k), names(v), f"{{名前}} が合わない: {k} → {v}")
            self.assertIsNone(strings.JA.search(v), f"日本語が残っている: {v}")


class Demo(unittest.TestCase):
    """見本のボード（tools/demo.py）の文は、その中の EN に英語を持つ"""
    def test_見本の文に_英語がある(self):
        tree = ast.parse(read("tools", "demo.py"))
        table = next(n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "EN")
        en = ast.literal_eval(table.value)
        own = {id(n) for n in ast.walk(table)}
        doc = {id(n.body[0].value) for n in ast.walk(tree)
               if isinstance(n, (ast.Module, ast.FunctionDef)) and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        used = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and strings.JA.search(n.value) and id(n) not in own and id(n) not in doc}
        self.assertEqual(sorted(used - set(en)), [], "tools/demo.py の EN に英語が無い")
        self.assertEqual(sorted(set(en) - used), [], "tools/demo.py の EN に、使っていない文がある")
        for k, v in en.items():
            self.assertIsNone(strings.JA.search(v), v)
            self.assertEqual(re.findall(r"\{\w+\}", k), re.findall(r"\{\w+\}", v), k)


class Decide(unittest.TestCase):
    def test_環境変数_ファイル_OS_の順(self):
        with tempfile.TemporaryDirectory() as tmp:
            none, path = os.path.join(tmp, "none"), os.path.join(tmp, "board_lang")
            self.assertEqual(lang.decide({"SESSION_BOARD_LANG": "en"}, none, "ja-JP"), "en")
            self.assertEqual(lang.decide({"SESSION_BOARD_LANG": "JA "}, none, "en-US"), "ja")
            self.assertEqual(lang.decide({"SESSION_BOARD_LANG": "fr"}, none, "ja-JP"), "ja")   # 知らない値は見ない
            self.assertEqual(lang.decide({}, none, "ja-JP"), "ja")
            self.assertEqual(lang.decide({}, none, "en-US"), "en")
            self.assertEqual(lang.decide({}, none, "fr-FR"), "en")
            self.assertEqual(lang.decide({}, none, ""), "en")
            with open(path, "w", encoding="utf-8") as f:
                f.write("en\n")
            self.assertEqual(lang.decide({}, path, "ja-JP"), "en")
            self.assertEqual(lang.decide({"SESSION_BOARD_LANG": "ja"}, path, "en-US"), "ja")
            for enc in ("utf-16", "utf-8-sig"):   # PowerShell の「echo en > ファイル」の書き方
                with open(path, "w", encoding=enc) as f:
                    f.write("EN\r\n")
                self.assertEqual(lang.decide({}, path, "ja-JP"), "en", enc)
            with open(path, "w", encoding="utf-8") as f:
                f.write("english please\n")   # 知らない中身は見ない
            self.assertEqual(lang.decide({}, path, "ja-JP"), "ja")

    def test_OS_の言葉(self):
        self.assertEqual(osdep.ui_lang("linux", {"LANG": "ja_JP.UTF-8"}), "ja-JP")
        self.assertEqual(osdep.ui_lang("linux", {"LC_ALL": "en_US.UTF-8", "LANG": "ja_JP.UTF-8"}), "en-US")
        self.assertEqual(osdep.ui_lang("linux", {"LANG": "C.UTF-8"}), "")
        self.assertEqual(osdep.ui_lang("linux", {}), "")

    def test_mac_は_言語と地域の設定を読む(self):
        import plistlib
        with tempfile.TemporaryDirectory() as home:
            os.makedirs(os.path.join(home, "Library", "Preferences"))
            with open(os.path.join(home, "Library", "Preferences", ".GlobalPreferences.plist"), "wb") as f:
                plistlib.dump({"AppleLanguages": ["ja-JP", "en-JP"]}, f, fmt=plistlib.FMT_BINARY)
            self.assertEqual(osdep.ui_lang("darwin", {"LANG": "en_US.UTF-8"}, home), "ja-JP")
        with tempfile.TemporaryDirectory() as home:   # 設定が読めなければ、環境変数
            self.assertEqual(osdep.ui_lang("darwin", {"LANG": "en_US.UTF-8"}, home), "en-US")


class English(unittest.TestCase):
    """英語にしたときも、文を目印にしている所が動く"""
    def setUp(self):
        lang.use("en")
        self.addCleanup(lang.use, "ja")

    def test_T(self):
        self.assertEqual(lang.T("完了"), "Finished")
        self.assertEqual(lang.T("裏で作業中（{n}件）: {first}", n=2, first="npm test"), "Background work (2): npm test")
        self.assertEqual(lang.T("辞書に無い文 {x}", x=1), "辞書に無い文 1")
        lang.use("ja")
        self.assertEqual(lang.T("完了"), "完了")
        self.assertEqual(lang.T("裏で作業中（{n}件）: {first}", n=2, first="npm test"), "裏で作業中（2件）: npm test")

    def test_ページの言葉(self):
        self.assertEqual(lang.page(b'<!doctype html>\n<html lang="ja">\n'), b'<!doctype html>\n<html lang="en">\n')
        self.assertEqual(lang.page('<html lang="ja">'), '<html lang="en">')
        lang.use("ja")
        self.assertEqual(lang.page(b'<html lang="ja">'), b'<html lang="ja">')

    def test_質問のカード(self):
        import placing
        self.assertEqual(placing.permission_text("Claude needs your permission to use AskUserQuestion"), "Please answer the question.")
        self.assertTrue(placing.is_question("Please answer the question."))
        self.assertTrue(placing.is_question("質問に答えてください。"))   # 日本語のときに記録したもの
        self.assertEqual(placing.permission_label("Please answer the question."), "Question")
        self.assertEqual(placing.permission_label("Claude needs your permission to use Bash"), "Needs permission")

    def test_カードの見出し(self):
        import placing
        now = 1_800_000_000
        c = placing.classify({"state": "idle", "updated_at": now - 60}, False, now)
        self.assertEqual((c["kind"], c["label"]), ("idle", "Finished"))
        self.assertEqual(placing.project_of("C:/x/scratch-workspaces/a/b"), "No folder")

    def test_指示の記録(self):
        import hook
        import server
        self.assertEqual(hook.prompt_of("fix the bug"), ("Prompt", "fix the bug"))
        self.assertEqual(hook.prompt_of('<scheduled-task name="daily check">x</scheduled-task>'), ("Scheduled task", "daily check"))
        self.assertEqual(hook.prompt_of("<agent-message>x</agent-message>"), ("Continued (subagent report)", ""))
        self.assertEqual(server.shown_prompt("Prompt: fix the bug"), "fix the bug")
        self.assertEqual(server.shown_prompt("指示: 直して"), "直して")                      # 日本語のときに記録したもの
        self.assertEqual(server.shown_prompt("Scheduled task: daily check"), "Scheduled task daily check")
        self.assertIsNone(server.shown_prompt("Continued (subagent report)"))

    def test_自動タスクの予定(self):
        import autotasks
        self.assertEqual(autotasks.describe("0 9 * * *"), "Daily 9:00")
        self.assertEqual(autotasks.describe("30 8 * * 1-5"), "Weekdays 8:30")
        self.assertEqual(autotasks.describe("0 9 * * 1,3"), "Weekly Mon, Wed 9:00")
        self.assertEqual(autotasks.describe("0 9 1,15 * *"), "Monthly on day 1, 15, 9:00")

    def test_整理の理由(self):
        import triage
        from datetime import date
        self.assertEqual(triage.md(date(2026, 12, 30)), "12/30 (Wed)")
        self.assertEqual(triage.when(date(2026, 12, 31), date(2026, 12, 30)), "tomorrow")
        self.assertEqual(triage.when(date(2027, 1, 4), date(2026, 12, 30)), "in 5 days")

    def test_要約の文面(self):
        import summarize
        self.assertIn("in English", summarize.system())
        self.assertIn("in English", summarize.topic_system())
        self.assertEqual(summarize.label("request", 2), "Request ×2")
        lang.use("ja")
        self.assertEqual(summarize.system(), summarize.SYSTEM)
        self.assertEqual(summarize.label("request", 2), "お願い 2件")


if __name__ == "__main__":
    unittest.main()
