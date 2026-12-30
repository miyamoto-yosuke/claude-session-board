"""画面のスクリプト（js）から、文字列を拾う。言葉の足し忘れを見つけるテスト（test_lang.py）が使う。

  keys(src)    … tr("…") と tr`…` で囲んだ文（英語の辞書 js/en.js の見出しになる形）
  bare(src)    … 囲んでいない、日本語の入った文字列（画面に出るなら囲む。出ないものは test_lang.py の一覧に書く）

コメントと正規表現の中は見ない。テンプレート（`…${式}…`）は、式の中まで見る。
"""
import re

# 訳が要る文字：かな・漢字と、全角の記号（英語の画面に全角の括弧や中点が残らないように）
JA = re.compile(r"[ぁ-んァ-ヶ一-龠（）「」・：、。]")

_REGEX_AFTER = set("(,=:[!&|?{};+-*%<>~^}")
_REGEX_WORDS = {"return", "typeof", "case", "in", "of", "void", "delete", "do", "else"}
_T_CALL = re.compile(r"(?:^|[^\w$.])tr\(\s*$")
_T_TAG = re.compile(r"(?:^|[^\w$.])tr$")
_ESC = re.compile(r"\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|x[0-9a-fA-F]{2}|\r?\n|.)", re.S)
_SIMPLE = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f", "v": "\v", "0": "\0"}


class Str:
    """文字列（"…" か '…'）。a・b は引用符を含む範囲。in_t は tr("…") の引数か"""
    def __init__(self, a, b, in_t):
        self.a, self.b, self.in_t = a, b, in_t


class Tpl:
    """テンプレート（`…`）。parts は ("q", a, b)＝地の文 と ("e", a, b, 中の文字列)＝${式} の並び。tagged は tr`…` か"""
    def __init__(self, a, b, parts, tagged):
        self.a, self.b, self.parts, self.tagged = a, b, parts, tagged


def cook(raw):
    """ソースに書いた形（\\n など）→ 実際の文字"""
    def one(m):
        x = m.group(1)
        if x[0] == "u":
            return chr(int(x[2:-1] if x[1] == "{" else x[1:], 16))
        if x[0] == "x" and len(x) == 3:
            return chr(int(x[1:], 16))
        if x in ("\n", "\r\n"):
            return ""
        return _SIMPLE.get(x, x)
    return _ESC.sub(one, raw)


def _template(src, i, tagged):
    a = i
    i += 1
    parts, q0 = [], i
    while True:
        c = src[i]
        if c == "\\":
            i += 2
        elif c == "`":
            parts.append(("q", q0, i))
            return Tpl(a, i + 1, parts, tagged), i + 1
        elif c == "$" and src[i + 1] == "{":
            parts.append(("q", q0, i))
            toks, j = scan(src, i + 2, nested=True)
            parts.append(("e", i + 2, j, toks))
            i = q0 = j + 1
        else:
            i += 1


def scan(src, i=0, nested=False):
    """ソース → (文字列とテンプレートの並び, 止まった位置)。nested は ${ } の中（対応する } で止まる）"""
    end = len(src)
    out, depth = [], 0
    prev, word = "", ""   # 直前の意味のある文字と語（/ が正規表現か割り算かを見分ける）
    while i < end:
        c = src[i]
        if c in " \t\r\n":
            i += 1
        elif src.startswith("//", i):
            j = src.find("\n", i)
            i = end if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = end if j < 0 else j + 2
        elif c in "\"'":
            j = i + 1
            while src[j] != c:
                j += 2 if src[j] == "\\" else 1
            out.append(Str(i, j + 1, bool(_T_CALL.search(src[max(0, i - 24):i]))))
            prev, word, i = '"', "", j + 1
        elif c == "`":
            tok, i = _template(src, i, bool(_T_TAG.search(src[max(0, i - 4):i])))
            out.append(tok)
            prev, word = "`", ""
        elif c == "/" and (prev == "" or prev in _REGEX_AFTER or (prev == "w" and word in _REGEX_WORDS)):
            j, in_class = i + 1, False
            while True:
                ch = src[j]
                if ch == "\\":
                    j += 2
                    continue
                if ch == "\n":
                    raise ValueError(f"正規表現が閉じていません（{src.count(chr(10), 0, i) + 1} 行目）")
                if ch == "[":
                    in_class = True
                elif ch == "]":
                    in_class = False
                elif ch == "/" and not in_class:
                    break
                j += 1
            j += 1
            while j < end and src[j].isalpha():
                j += 1
            prev, word, i = ")", "", j
        elif c.isalnum() or c in "_$":
            j = i
            while j < end and (src[j].isalnum() or src[j] in "_$"):
                j += 1
            prev, word, i = "w", src[i:j], j
        else:
            if nested and c == "{":
                depth += 1
            elif nested and c == "}":
                if depth == 0:
                    return out, i
                depth -= 1
            prev, word = c, ""
            i += 1
    return out, i


def walk(toks):
    """並びの中の文字列とテンプレートを、式の中まで全部"""
    for t in toks:
        yield t
        if isinstance(t, Tpl):
            for p in t.parts:
                if p[0] == "e":
                    yield from walk(p[3])


def quasi(src, t):
    """テンプレートの地の文（式を除いたもの）の list"""
    return [src[p[1]:p[2]] for p in t.parts if p[0] == "q"]


def keys(src):
    """tr("…")・tr`…` の文 → 辞書の見出しの list（式のところは {}）"""
    out = []
    for t in walk(scan(src)[0]):
        if isinstance(t, Str) and t.in_t:
            out.append(cook(src[t.a + 1:t.b - 1]))
        elif isinstance(t, Tpl) and t.tagged:
            out.append("{}".join(cook(q) for q in quasi(src, t)))
    return out


def bare(src):
    """囲んでいない、日本語の入った文字列 → [(行, 文)]"""
    out = []
    for t in walk(scan(src)[0]):
        if isinstance(t, Str) and not t.in_t:
            text = src[t.a + 1:t.b - 1]
        elif isinstance(t, Tpl) and not t.tagged:
            text = "{}".join(quasi(src, t))
        else:
            continue
        if JA.search(text):
            out.append((src.count("\n", 0, t.a) + 1, cook(text)))
    return out
