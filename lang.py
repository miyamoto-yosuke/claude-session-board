"""画面と通知の言葉（日本語・英語）。ここ1か所で、どちらの言葉で出すかを決める。

決め方（上から順に、最初に決まったもの）：
  1. 環境変数 SESSION_BOARD_LANG（ja か en）
  2. ~/.claude/status/board_lang（中身は ja か en の1語）
  3. OS の表示の言葉（日本語なら ja、ほかは en）
1台の PC では、ボード・通知・スマホ用の写しのどれも同じ言葉になる（サーバーが作る文と画面の文が、別々の言葉にならないように）。

使い方：
  from lang import T
  T("完了")                       # 英語のときは lang_en.EN から引く。無ければ日本語のまま
  T("まだ{label}です（{mins}分）", label=…, mins=…)   # {名前} は str.format で入れる

コードには日本語をそのまま書く（日本語が正本）。英語は lang_en.py に足す。足し忘れは tests/test_lang.py が見つける。
画面（js/*.js）の文は、同じ形の tr("…")・tr`…`（js/lang.js）と js/en.js。
"""
import os

LANGS = ("ja", "en")
_lang = None


def _status_dir():
    return os.environ.get("SESSION_BOARD_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "status")


def decide(env=None, path=None, os_lang=None):
    """どちらの言葉か → "ja" か "en"。引数はテスト用（省くと、本物の環境変数・ファイル・OS を見る）。"""
    env = os.environ if env is None else env
    v = (env.get("SESSION_BOARD_LANG") or "").strip().lower()
    if v in LANGS:
        return v
    try:
        # PowerShell の「echo en > ファイル」は UTF-16 で書くことがある。どの書き方でも読めるように、字だけを拾う
        with open(path or os.path.join(_status_dir(), "board_lang"), "rb") as f:
            v = "".join(chr(b) for b in f.read(64) if 0x40 < b < 0x7b).lower()
    except OSError:
        v = ""
    if v in LANGS:
        return v
    if os_lang is None:
        import osdep
        os_lang = osdep.ui_lang()
    return "ja" if (os_lang or "").lower().startswith("ja") else "en"


def lang():
    global _lang
    if _lang is None:
        _lang = decide()
    return _lang


def use(v):
    """言葉を決め直す（テスト用。None で、次に聞かれたときに決め直す）。"""
    global _lang
    _lang = v


def page(html):
    """board.html（bytes か str）の <html lang="ja"> を、いまの言葉に書き替える。画面のスクリプト（js/lang.js）は、これを見て言葉を決める。"""
    if lang() == "ja":
        return html
    if isinstance(html, bytes):
        return html.replace(b'<html lang="ja">', b'<html lang="' + lang().encode() + b'">', 1)
    return html.replace('<html lang="ja">', f'<html lang="{lang()}">', 1)


def T(s, **kw):
    """日本語の文 → いまの言葉の文。{名前} があれば入れる。"""
    if lang() == "en":
        from lang_en import EN
        s = EN.get(s, s)
    return s.format(**kw) if kw else s
