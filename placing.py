"""セッションをどの区画に出すかの判定。ここ1か所で決め、ボード・パネル・通知はこの結果を使う。

区画（lane）は「誰の番か」：
  you    … あなたの番（許可待ち・停止・応答なし?・完了してまだ確認していないもの）
  claude … Claude の番（実行中・裏で作業中）
  done   … 片付いた（済み・やり残し・保留・終了）

種類（kind）は色と細かい並びに使う：
  attention / idle / running / acked / leftover / parked / ended
"""
import os
import re
import time

from lang import T

STALL = 10 * 60          # 実行中のまま更新が無ければ「応答なし?」
PARK = 8 * 3600          # 完了からこれだけたったものは「保留」（確認していなくても下へ）
RECENT = 7 * 24 * 3600   # これより古いものは、やり残しか星付きだけ出す

LANE = {"attention": "you", "idle": "you", "running": "claude",
        "acked": "done", "leftover": "done", "parked": "done", "ended": "done"}


def stop_label(detail):
    """使用上限・ログイン切れ・API エラーで止まったときの見出し（detail にエラーの文面が入る）"""
    d = (detail or "").lower()
    if any(w in d for w in ("limit", "usage credits", "spend")):
        return T("上限で停止")
    if any(w in d for w in ("authenticat", "oauth", "login", "log in")):
        return T("ログイン切れで停止")
    return T("エラーで停止")


QUESTION_TOOL = re.compile(r"permission to use (?:\S+__)?AskUserQuestion\b", re.I)


QUESTION_DETAIL = "質問に答えてください。"   # 質問のカードを待っているときに、カードと通知に出す文（出すときは T を通す）


def is_question(detail):
    """質問のカード（AskUserQuestion）の知らせか。届いたままの文と、hook.py が置き換えたあとの文のどちらでも分かる。"""
    return detail in (QUESTION_DETAIL, T(QUESTION_DETAIL)) or bool(QUESTION_TOOL.search(detail or ""))


def permission_label(detail):
    """「許可待ち」の見出し。Claude が質問のカード（AskUserQuestion）を出したときも、知らせの文は
    「Claude needs your permission to use AskUserQuestion」で届く。待っているのは許可ではなく答えなので、「質問」と出す。"""
    return T("質問") if is_question(detail) else T("許可待ち")


def permission_text(detail):
    """許可待ちのときに出す文。質問のカードなら、「許可」の文ではなく QUESTION_DETAIL にする。"""
    return T(QUESTION_DETAIL) if is_question(detail) else (detail or "")


def _place(s, has_open, now, acked, need=None):
    age = now - (s.get("updated_at") or 0)
    state = s.get("state")
    stars = s.get("stars") or 0
    if state == "stopped":
        return "attention", stop_label(s.get("detail")), False
    # 返事・作業が必要な応答（質問・お願い・確認）は、返事をするか「済み」にするまで「あなたの番」から消さない。
    # セッションが終了になっても、8時間たっても残す（終了はアプリを閉じただけでも起き、片付いたことを意味しないため）
    if need == "ask" and not acked and state in ("idle", "ended") and age < RECENT:
        return "idle", T("完了"), False
    if s.get("inferred"):
        if state == "running":
            return "running", (T("実行中（自動）") if s.get("automated") else T("実行中（推定）")), False
        if s.get("automated"):
            return None  # 自動実行は、終わったものは出さない
        if age < PARK:
            return ("acked", T("済み"), False) if acked else ("idle", T("完了（推定）"), False)
        if age < RECENT:
            return "parked", T("保留（推定）"), False
        if has_open:
            return "leftover", T("やり残し"), False
        return ("parked", T("保留（推定）"), False) if stars > 0 else None
    if state == "permission":
        return "attention", permission_label(s.get("detail")), False
    if state == "running":
        return ("attention", T("応答なし?"), True) if age > STALL else ("running", T("実行中"), False)
    if state == "background":  # 応答は終わったが、裏で動かした作業が終わっていない
        return "running", T("裏で作業中"), False
    if state == "idle":
        if age < PARK:
            return ("acked", T("済み"), False) if acked else ("idle", T("完了"), False)
        if age < RECENT:
            return "parked", T("保留"), False
        if has_open:
            return "leftover", T("やり残し"), False
        return ("parked", T("保留"), False) if stars > 0 else None
    if state == "ended":
        if has_open:
            return "leftover", T("やり残し"), False
        if age < RECENT:
            return "ended", T("終了"), False
        return ("parked", T("終了"), False) if stars > 0 else None
    return None


PHONE_TEXT = {"on": "スマホ可", "sleep": "停止中", "off": "スマホ未接続"}   # カードに出す言葉（js/rows.js と合わせる）


def phone(s, remote, app_started=None):
    """スマホ（Remote Control）から使えるか → "on"・"sleep"・"off"。印を出さないものは None。
      on    … 動いていて、Remote Control が入っている（スマホから開ける）
      sleep … Remote Control は入るが、PC で止まっている（指示を送ると起きて、スマホからも開ける）
      off   … Remote Control が入らない（スマホから開けない。メモリが足りないとき、アプリに止められやすい）
    remote は shortlist.remote_on の答え（None は、アプリのファイルが無い・項目が無い）。
    app_started はアプリが起動した時刻。それより前から更新のないセッションは、状態が何であっても動いていない。
    自動実行と、フックの記録がないものには出さない（動いているかを確かめられない）。"""
    if remote is None or s.get("automated") or s.get("inferred"):
        return None
    if not remote:
        return "off"
    alive = s.get("state") != "ended" and not s.get("unstarted")
    if alive and app_started and (s.get("updated_at") or 0) < app_started:
        alive = False
    return "on" if alive else "sleep"


def classify(s, has_open, now, acked=False, need=None):
    """s（session の dict）→ {"kind", "label", "lane", "stalled", "carried"}。出さないものは None。
    need は最後の応答の種類（"ask"＝返事・作業が必要、"read"＝読むだけ、None＝まだ分からない）。
    carried は「持ち越し」：返事・作業が必要なまま、日をまたいだもの。"""
    p = _place(s, has_open, now, acked, need)
    if p is None:
        return None
    kind, label, stalled = p
    # 応答が終わった時刻（asked_at）で数える。updated_at は、セッションの終了などでも進むため
    carried = kind == "idle" and need == "ask" and _day(s.get("asked_at") or s.get("updated_at") or now) < _day(now)
    return {"kind": kind, "label": label, "lane": LANE[kind], "stalled": stalled, "carried": carried}


def _day(ts):
    t = time.localtime(ts)
    return (t.tm_year, t.tm_yday)


def project_of(cwd):
    """フォルダのパスから、カードに出すフォルダ名。アプリが作った仮のフォルダは「フォルダなし」。
    projects の下の深いフォルダは「親/最後」（例：my-app/board。最後の名前だけでは何の作業か分からないため）"""
    if not cwd:
        return ""
    p = str(cwd).replace("\\", "/").rstrip("/")
    if "/scratch-workspaces/" in p:
        return T("フォルダなし")
    leaf = os.path.basename(p) or p
    parts = p.split("/")
    low = [x.lower() for x in parts]
    if "projects" in low:
        i = low.index("projects")
        if len(parts) > i + 2:
            return f"{parts[i + 1]}/{leaf}"
    return leaf


_MARKS = "★☆■□●○◆◇◎⭐🔥✅⚡ \u3000"
_FORK = re.compile(r"\s*[(（]\s*(?:fork|f\s*→).*$", re.I | re.S)
_MODEL = re.compile(r"[\s_＿-]+(?:opus|fable|sonnet|haiku)\s*$", re.I)


def case_of(title, cwd):
    """案件名：同じ仕事のセッション（フォークしたもの・毎日の定期実行など）をまとめる名前。
    セッション名から、先頭の記号（★ ■ 🔥 など）、「(fork」より後ろ、末尾のモデル名（_Opus など）を除いたもの。
    例：「★サンプル案件 (fork 2)_fable」→「サンプル案件」。名前の無いセッションはフォルダ名。
    フォルダではなく名前で決めるのは、同じ案件のフォークが別のフォルダで動くことが多いため。"""
    t = (title or "").strip().lstrip(_MARKS)
    t = _MODEL.sub("", _FORK.sub("", t)).strip(" \u3000_")
    return t[:60] or project_of(cwd)
