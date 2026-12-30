"""席を離れているときに見る「短い列」。スマホから /board と打つと、パネル（mod）がこの文をそのまま返す。

- 机のボードを写すのではなく、離席中に要るものだけを出す：要対応 → 質問・依頼（新しい順、DAYS 日以内、LIMIT 件まで）→ 残りは件数だけ。
- 1件は3行：名前と種類と経過、何を求めているかの1行、そのセッションを開く番地（Remote Control のページ）。
- 応答の文は出さない（開けば読める）。
- 番地は、アプリのセッションごとのファイルの bridgeSessionIds から作る（アプリの内部のデータなので、アプリの更新で変わることがある）。
"""
import os
import re
from datetime import datetime, timedelta, timezone

LIMIT = 15
DAYS = 3
WEB_ID = re.compile(r"^session_[A-Za-z0-9]{10,}$")
KIND = {"question": "質問", "request": "依頼"}


def web_url(d):
    """アプリのセッションのファイルの中身 → Remote Control のページの番地。アーカイブ済みと、番地のないものは None"""
    ids = [b for b in d.get("bridgeSessionIds") or [] if isinstance(b, str) and WEB_ID.match(b)]
    if d.get("isArchived") or not ids:
        return None
    return "https://claude.ai/code/" + ids[-1]


def remote_on(d):
    """アプリのセッションのファイルの中身 → そのセッションを動かすと Remote Control が入るか（True・False）。
    アプリがこの項目を書いていないファイルは None（分からない）。
    自分で入れた・切った（remoteControlUserEnabled）を先に見て、無ければ、新しいセッションに自動で入る対象か
    （remoteControlAutoEligible）で決める。アプリの内部のデータなので、アプリの更新で変わることがある。"""
    user, auto = d.get("remoteControlUserEnabled"), d.get("remoteControlAutoEligible")
    if user is None and auto is None:
        return None
    if isinstance(user, bool):
        return user
    return auto is True


def ago(sec):
    if sec < 3600:
        return f"{max(1, int(sec // 60))}分前"
    if sec < 86400:
        return f"{int(sec // 3600)}時間前"
    return f"{int(sec // 86400)}日前"


def one_line(text, n=90):
    for line in str(text or "").splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            return line if len(line) <= n else line[: n - 1].rstrip() + "…"
    return ""


def name_of(s):
    return one_line(s.get("title"), 40) or os.path.basename(str(s.get("cwd") or "").replace("\\", "/").rstrip("/")) or "（名前なし）"


def when(s):
    return s.get("asked_at") or s.get("updated_at") or 0


def pick(sessions, now, limit=LIMIT, days=DAYS):
    """→ {"attention": [...], "asks": [...], "rest": あなたの番の残り, "running": 動いている数}"""
    attention = sorted((s for s in sessions if s.get("kind") == "attention"), key=when, reverse=True)
    you = [s for s in sessions if s.get("lane") == "you" and s.get("kind") != "attention"]
    asks = sorted((s for s in you if s.get("ask_kind") in KIND and now - when(s) <= days * 86400), key=when, reverse=True)[:limit]
    return {"attention": attention, "asks": asks, "rest": len(you) - len(asks),
            "running": sum(1 for s in sessions if s.get("kind") == "running")}


def render(sessions, now, tz_offset=0, links=None, limit=LIMIT, days=DAYS):
    """→ (文, 選んだもの)。links は {セッションID: 番地}"""
    links = links or {}
    p = pick(sessions, now, limit, days)
    at = datetime.fromtimestamp(now, timezone(timedelta(seconds=tz_offset or 0)))
    out = [f"セッションボード：待ちの列（{at.month}/{at.day} {at.hour}:{at.minute:02d} 時点）"]
    n = 0

    def item(s, kind, body):
        nonlocal n
        n += 1
        stars = "★" * int(s.get("stars") or 0)
        out.append(f"{n}. {stars}{name_of(s)}（{kind}・{ago(max(0, now - when(s)))}）")
        if body:
            out.append(f"   {body}")
        out.append(f"   {links.get(s.get('session_id')) or '（開く番地なし）'}")

    out += ["", f"■ 要対応 {len(p['attention'])} 件"]
    for s in p["attention"]:
        item(s, one_line(s.get("label"), 20) or "要対応", one_line(s.get("detail")))
    out += ["", f"■ 質問・依頼 {len(p['asks'])} 件（{days} 日以内、新しい順）"]
    for s in p["asks"]:
        item(s, KIND[s["ask_kind"]], one_line(s.get("ask")) or one_line(s.get("topic")))
    out += ["", f"ほかに、あなたの番 {p['rest']} 件・動いているもの {p['running']} 件。全体は、机のボードで見ます。"]
    return "\n".join(out), p
