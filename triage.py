"""「整理」タブに出すタスクを選ぶ。判断が要る理由のあるものだけを、決まった規則で選ぶ（モデルは使わない・何も書き換えない）。

理由（急ぐ順）：
  over   先頭の日付が過ぎている
  soon   日付が近い（今日〜2日後）のに、「今やる」に出ていない
  nodate 文の途中に日付があるのに、先頭に無いので通知が出ない
  ended  終わったセッションに付いたまま
  dup    同じ文のタスクがほかにもある
  stale  2週間、動かしていない

整理タブで「このまま・今やる・あとで」を押したものは、KEEP の間は出さない（tasks.kept_at / kept_kind）。
ただし、その間に「より急ぐ理由」ができたら出す（例：「日付が近い」で残したものが、過ぎた）。
"""
import re
import time
import unicodedata
from datetime import date, timedelta

from lang import T

KINDS = ("over", "soon", "nodate", "ended", "dup", "stale")
RANK = {k: i for i, k in enumerate(KINDS)}
KEEP = 14 * 86400        # 「このまま」にしたものを、次に聞くまで
STALE = 14 * 86400       # これだけ動かしていなければ聞く
SOON = 2                 # 日付が何日先までなら「近い」か
ENDED_AFTER = 86400      # 終わってすぐのセッションは、続きをすることがあるので待つ

# 文の途中の日付。「23日」は、日数（7日間・7日以内・7日の待機 など）を除く
_IN_TEXT = re.compile(
    r"(?<![\d/／.,\-])(?:(\d{4})[/／年\-])?(\d{1,2})(?:[/／月]|(?<=-\d\d)-)(\d{1,2})(?![\d/／,.%％])")
_DAY_ONLY = re.compile(r"(?<![\d/／月.,])(\d{1,2})日(?!間|以|前|後|目|分|ごと|おき|たっ|経|の待|の猶)")


def md(d):
    return T("{m}/{d}（{w}）", m=d.month, d=d.day, w=T("月,火,水,木,金,土,日").split(",")[d.weekday()])


def when(d, today):
    n = (d - today).days
    return (T("今日"), T("明日"), T("あさって"))[n] if n <= 2 else T(" {n} 日後", n=n)


def text_days(text, base):
    """文の途中にある日付のうち、登録した日（base）以降のもの。早い順。"""
    out = set()
    for y, m, d in _IN_TEXT.findall(text):
        try:
            got = date(int(y) if y else base.year, int(m), int(d))
            if not y and (base - got).days > 60:
                got = got.replace(year=base.year + 1)
        except ValueError:
            continue
        out.add(got)
    for d in _DAY_ONLY.findall(text):
        y, m = base.year, base.month
        for _ in range(3):  # 登録した日から見て、次に来る「23日」
            try:
                got = date(y, m, int(d))
                if got >= base:
                    out.add(got)
                    break
            except ValueError:
                pass
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return sorted(x for x in out if x >= base and (x - base).days <= 300)


def same_key(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "")).lower()


def pick(tasks, ended, now=None):
    """{タスクの番号: {"reasons": [{"kind", "text"}], "suggest": 'YYYY-MM-DD' か None}}。

    tasks: 未完了のタスク（day は db.task_day の答え）。ended: {session_id: 終わった時刻}。"""
    now = now or time.time()
    today = date.fromtimestamp(now)
    same = {}
    for t in tasks:
        same.setdefault(same_key(t["text"]), []).append(t["id"])
    out = {}
    for t in tasks:
        made = t["created_at"] or now
        fable = t["model"] == "fable"
        day = date.fromisoformat(t["day"]) if t["day"] else None
        in_now = not t["session_id"] and not t["later"] and not fable  # 「今やる」はいつも全部出ていて、日付の印も付く
        why, suggest = [], None
        if day and day < today:
            ahead = [x for x in text_days(t["text"], date.fromtimestamp(made)) if x >= today]  # 「12/4〜12/9：12/18の…」の 12/18
            near = T("。文の中の {day} は{when}です", day=md(ahead[0]), when=when(ahead[0], today)) if ahead else ""
            suggest = ahead[0].isoformat() if ahead else None
            why.append(("over", T("{day}を {n} 日過ぎています{near}", day=md(day), n=(today - day).days, near=near)))
        elif day and (day - today).days <= SOON and not in_now:
            why.append(("soon", T("{day}は{when}です", day=md(day), when=when(day, today))))
        if not day:
            days = text_days(t["text"], date.fromtimestamp(made))
            if days:
                ahead = [x for x in days if x >= today]
                hit = ahead[0] if ahead else days[-1]
                suggest = hit.isoformat() if ahead else None
                why.append(("nodate", T("文の中に {day} とありますが、通知は出ません", day=md(hit)) if ahead
                            else T("文の中の {day} を過ぎています", day=md(hit))))
        end = ended.get(t["session_id"]) if t["session_id"] and not fable else None
        if end is not None and now - end >= ENDED_AFTER:
            why.append(("ended", T("セッションが{day}に終わっています", day=md(date.fromtimestamp(end))) if end else T("セッションの記録がありません")))
        twins = len(same[same_key(t["text"])]) - 1
        if twins:
            why.append(("dup", T("同じ文がほかに {n} 件あります", n=twins)))
        idle = now - max(made, t["touched_at"] or 0, t["kept_at"] or 0)
        if idle >= STALE and not fable and not (day and day >= today):
            why.append(("stale", T("{n} 日動かしていません", n=int(idle // 86400))))
        if not why:
            continue
        if t["kept_at"] and now - t["kept_at"] < KEEP and RANK[why[0][0]] >= RANK.get(t["kept_kind"], 0):
            continue
        out[t["id"]] = {"reasons": [{"kind": k, "text": x} for k, x in why], "suggest": suggest}
    return out
