"""セッションボードの写し（読むだけのページ）を組み立てる。claude.ai のアーティファクトに置いて、Mac やスマホから見るためのもの。

  python snapshot/build.py              snapshot/site/ に組み立てる
  python snapshot/build.py --out <dir>  別のフォルダーに組み立てる

- 画面の部品は、コミット済みのもの（動いているボードと同じ）をそのまま使う。js/snapshot.js がサーバーの代わりをし、js/readonly.js が読むだけにする。
- データは、動いているボード（127.0.0.1:4777）の今の状態。**載せる項目を先に決めてあり（SESSION_KEEP など）、それだけを入れる**。
  フォルダーの場所・アプリのリンク・動いているセッションの今の作業は入れない。応答の文は入れる（--no-hints で外せる）。
  応答の全文は hints.json（頭だけ配られているセッションの分。ページは「全文」を押したときに読む）。
- 置く前に、置く Claude が state.json と hints.json を最初から最後まで読む（どちらも1件1行で書き出すので、行ごとに読める）。
- 読んで「外に置かないほうがよい」と判断したものは、python snapshot/build.py --out <同じフォルダー> --exclude <ID…> で**文を伏せる**。
  行は残す（セッションごと消すと、スマホで待ちに気づけない）。名前も伏せるときは --hide-name <ID…>。
  組み立てた state.json・hints.json の中でその分だけを伏せ（ボードからは読み直さない＝残りは、読んだ中身のまま）、
  手元の一覧（LOCAL_EXCLUDE）にも足す（次の回から、最初から伏せる）。
- 鍵やパスワードの値に見える文字列は、伏せ字にする（言葉として出てくるだけの文は、そのまま）。
- 載せないもの：snapshot/exclude.json に挙げたセッションとタスク（置く前の読み通しで、外に置かないと決めたもの）。
- 「開く」のリンク：アプリが持つセッションごとのファイルから、Remote Control のページの番地を引く。
決まりは README の「写し」。
"""
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)
import osdep  # noqa: E402
import lang  # noqa: E402
from lang import T  # noqa: E402
BOARD = "http://127.0.0.1:" + os.environ.get("SESSION_BOARD_PORT", "4777")
# 更新の予定（アプリの予定 session-board-snapshot と合わせる。予定の時刻を変えたら、ここも直す）。ページの帯に「次はいつか」を出すのに使う
EVERY_MIN = 60   # 間隔（分）
QUIET = (1, 5)   # 更新しない時間帯（この時から、この時まで。0 時の回のあと、6 時の回まで休み）
# Cloudflare に送る形（remote_push.py。「live」）：PC が、変わったときに送る。ページは LIVE_POLL 秒ごとに取りに行く
LIVE_POLL = 60        # ページが新しい状態を取りに行く間隔（秒）
LIVE_HEARTBEAT = 10   # 変わっていなくても、この分数ごとに送る（ページが「PC は動いている」と分かるように）
LOCAL_EXCLUDE = os.path.join(os.path.expanduser("~"), ".claude", "status", "snapshot_exclude.json")  # 載せないもの（手元の分。git に入れない）
PARTS = ["board.css", "js/en.js", "js/lang.js", "js/base.js", "js/rows.js", "js/tidy.js", "js/render.js", "js/tasks.js", "js/actions.js", "js/dnd.js", "js/live.js"]
OWN = {"snapshot.css": "snapshot/src/snapshot.css", "js/snapshot.js": "snapshot/src/snapshot.js", "js/readonly.js": "snapshot/src/readonly.js"}
# コネクターから読むページ（アーティファクト用）：snapshot.js の代わりに connector.js を読み込む。状態は入れない
CONNECTOR_SRC = "snapshot/src/connector.js"
CONNECTOR_NAME = "Session Board"   # claude.ai に登録するコネクターの名前。connector.js の SERVER・ページの宣言と同じにする
CONNECTOR_TOOLS = ["board_read"]   # ページが使う道具（宣言に書く）
APP_FILES = "local_*.json"   # アプリのセッションごとのファイル。置き場は OS ごとに違う（osdep.app_data_roots）
SEARCH = T("Claude Code のセッションの状態と、やることのタスクを一覧するセッションボードの、ある時点の写し。読むだけのページで、検索、タブの切り替え、"
           "行の開け閉めができる。左にセッションの一覧、右にタスクの列がある、明るい色と暗い色の両方に対応した一覧画面。")


def committed(name):
    """コミット済みの中身（動いているボードが出しているものと同じ）。git が使えないときは、フォルダーのファイル"""
    try:
        return subprocess.run(["git", "-C", REPO, "show", "HEAD:" + name], capture_output=True, check=True,
                              creationflags=0x08000000 if os.name == "nt" else 0).stdout
    except (OSError, subprocess.CalledProcessError):
        with open(os.path.join(REPO, *name.split("/")), "rb") as f:
            return f.read()


def get(path):
    with urllib.request.urlopen(BOARD + path, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def dark_blocks(css):
    """@media (prefers-color-scheme: dark) の中身を、表示する側が data-theme="dark" を付けたときにも効くように写す"""
    out, key = [], "@media (prefers-color-scheme: dark)"
    i = css.find(key)
    while i >= 0:
        a = css.index("{", i)
        depth, j = 1, a + 1
        while depth:
            depth += {"{": 1, "}": -1}.get(css[j], 0)
            j += 1
        inner = css[a + 1:j - 1].strip()
        if ':root:not([data-theme="light"])' not in inner:
            raise ValueError("暗い色の決まりの書き方が変わっています: " + inner[:60])
        out.append(inner.replace(':root:not([data-theme="light"])', ':root[data-theme="dark"]'))
        i = css.find(key, j)
    return "\n".join(out)


def base(p):
    return re.split(r"[\\/]", (p or "").rstrip("\\/"))[-1]


# 載せる項目を、先に決めておく（ここに無い項目は、ボードに足されても写しには入らない）。
# 応答の文（hint）は、載せる（費用は小さいと分かったので、載せる）。--no-hints を付けると、載せずに断り書きにする
TOP_KEEP = ("rev", "now", "tz_offset", "usage", "fable", "pending_summaries", "tag")
SESSION_KEEP = ("session_id", "state", "kind", "label", "lane", "need", "ask_kind", "stars", "acked", "can_send", "stalled", "carried", "inferred", "phone", "task_run",
                "automated", "auto_count", "forced", "updated_at", "prompt_at", "asked_at",
                "title", "project", "case", "topic", "ask", "asks", "prompt")
HINT_KEEP = ("hint", "hint_more")
TASK_KEEP = ("id", "session_id", "text", "done", "created_at", "done_at", "important", "due", "later", "position", "spare", "model",
             "touched_at", "kept_at", "kept_kind", "dropped", "day", "triage")
AUTOTASK_KEEP = ("id", "title", "case", "project", "description", "enabled", "once", "schedule", "next_at", "last_at", "status", "label", "note",
                 "session_id", "run_count", "runs")
RUN_KEEP = ("status", "label", "text", "session_id", "at")
NO_HINT = T("応答の文は載せていません（「開く」で読めます）")
MASKED = T("内容に配慮して、このセッションの文は載せていません（「開く」で読めます）")
MASKED_SHORT = T("（文は載せていません）")
MASKED_NAME = T("（名前を伏せたセッション）")
ZERO_OK = ("stars", "done", "later", "important", "dropped", "spare", "auto_count")  # 0 のとき、項目ごと省いてよいもの（画面は「無い」と同じに扱う）


def slim(state, hints=True):
    """ボードの状態 → 写しに載せるものだけ。hints=False で、応答の文を載せない"""
    out = {k: state[k] for k in TOP_KEEP if k in state}
    out["dev"] = False
    out["sessions"] = []
    for s in state.get("sessions") or []:
        t = {k: s[k] for k in SESSION_KEEP if k in s}
        if not t.get("title"):
            t["title"] = base(s.get("cwd"))  # 画面は、名前がないときにフォルダー名を出す
        # 動いているセッションの「今の作業」は、コマンドやファイル名なので載せない。止まっているときの状態の言葉（応答完了・許可待ちなど）は載せる
        t["detail"] = "" if s.get("state") in ("running", "background") else (s.get("detail") or "")
        if hints:
            t.update({k: s[k] for k in HINT_KEEP if k in s})
        else:
            # 画面は、応答の文があるセッションにだけ、カードに要約（ask）を出す。要約があるセッションには、断り書きを入れておく
            t["hint"] = NO_HINT if s.get("ask") else ""
        out["sessions"].append(t)
    out["tasks"] = [{k: t[k] for k in TASK_KEEP if k in t} for t in state.get("tasks") or []]
    out["autotasks"] = []
    for a in state.get("autotasks") or []:
        t = {k: a[k] for k in AUTOTASK_KEEP if k in a}
        t["runs"] = [{k: r[k] for k in RUN_KEEP if k in r} for r in a.get("runs") or []]
        out["autotasks"].append(t)
    return out


def short_ids(state, hints=None):
    """セッションID（36字）を頭の8字にする（読む量を減らす）。頭が重なるときは、そのままにする。hints（{ID: 全文}）の ID も同じに直す"""
    ids = {s["session_id"] for s in state["sessions"]} | {t.get("session_id") for t in state["tasks"]} | set(hints or ())
    for a in state["autotasks"]:
        ids |= {a.get("session_id")} | {r.get("session_id") for r in a.get("runs") or []}
    ids = {i for i in ids if isinstance(i, str) and i}
    if len({i[:8] for i in ids}) != len(ids):
        return state
    for x in state["sessions"] + state["tasks"] + state["autotasks"] + [r for a in state["autotasks"] for r in a.get("runs") or []]:
        if isinstance(x.get("session_id"), str):
            x["session_id"] = x["session_id"][:8]
    for sid in list(hints or ()):
        hints[sid[:8]] = hints.pop(sid)
    return state


def drop_empty(state):
    """空の値（None・False・""・[]・{}、印の 0）の項目を省く。画面は、無い項目を空と同じに扱う（読む量を約2割減らす）"""
    def clean(x):
        return {k: v for k, v in x.items() if not (v is None or v is False or v == "" or v == [] or v == {} or (v == 0 and k in ZERO_OK))}
    for name in ("sessions", "tasks", "autotasks"):
        state[name] = [clean(x) for x in state[name]]
    for a in state["autotasks"]:
        if a.get("runs"):
            a["runs"] = [clean(r) for r in a["runs"]]
    return state


def round_times(v, key=""):
    """時刻は秒まで（小数は画面で使わない）"""
    if isinstance(v, float) and (key.endswith("_at") or key in ("now", "at")):
        return int(v)
    if isinstance(v, list):
        return [round_times(x, key) for x in v]
    if isinstance(v, dict):
        return {k: round_times(x, k) for k, x in v.items()}
    return v


def dump_state(state):
    """1件1行で書き出す（置く前に読む Claude が、行ごとに読めるように。中身は同じ JSON）"""
    one = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    parts = []
    for k, v in state.items():
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            parts.append(one(k) + ":[\n" + ",\n".join(one(x) for x in v) + "\n]")
        else:
            parts.append(one(k) + ":" + one(v))
    return "{\n" + ",\n".join(parts) + "\n}\n"


def dump_hints(hints):
    """応答の全文も、1件1行で書き出す"""
    one = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return "{\n" + ",\n".join(one(k) + ":" + one(v) for k, v in hints.items()) + "\n}\n" if hints else "{}\n"


def read_exclude(path):
    """→ (セッション, タスク, 自動タスク, 名前も伏せるセッション)"""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return set(), set(), set(), set()
    return set(d.get("sessions") or []), set(d.get("tasks") or []), set(d.get("autotasks") or []), set(d.get("names") or [])


def load_exclude(paths=None):
    """伏せるもの：リポジトリの exclude.json と、手元の一覧（LOCAL_EXCLUDE。定期の更新が、読んで見つけたものを足す）を合わせる"""
    out = (set(), set(), set(), set())
    for p in paths or (os.path.join(HERE, "exclude.json"), LOCAL_EXCLUDE):
        for have, more in zip(out, read_exclude(p)):
            have |= more
    return out


def add_exclude(tokens, state, path=LOCAL_EXCLUDE, names=False):
    """読み通しで「伏せる」と決めたものを、手元の一覧に足す。tokens は、写しに出ている ID（セッションは頭の8字でもよい・タスクは番号・
    自動タスクは ID）。names=True は、セッションの名前も伏せる。→ 足したものの一覧。どれにも当たらない語があれば、何も書かずに ValueError"""
    sessions, tasks, autotasks, hidden_names = read_exclude(path)
    added = []
    for t in tokens:
        hit = [s["session_id"] for s in state.get("sessions") or [] if s["session_id"] == t or (len(t) >= 8 and s["session_id"].startswith(t))]
        if len(hit) == 1:
            sessions.add(hit[0]); added.append(("name" if names else "session", hit[0]))
            if names:
                hidden_names.add(hit[0])
        elif names:
            raise ValueError(f"名前を伏せられるのは、セッションだけです: {t}")
        elif t.isdigit() and any(x.get("id") == int(t) for x in state.get("tasks") or []):
            tasks.add(int(t)); added.append(("task", int(t)))
        elif any(a.get("id") == t for a in state.get("autotasks") or []):
            autotasks.add(t); added.append(("autotask", t))
        else:
            raise ValueError(f"当たるものがありません（または、2つ以上に当たります）: {t}")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"note": "写しで、文を伏せるもの（手元の分。行は残る）。置く前の読み通しで足す。理由は書かない。snapshot/build.py --exclude で足す。names は、名前も伏せるセッション",
                   "sessions": sorted(sessions), "names": sorted(hidden_names), "tasks": sorted(tasks), "autotasks": sorted(autotasks)}, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return added


def mask_session(s, name=False):
    """行は残して、文だけ伏せる（名前・案件・状態・時刻・「開く」は残る）。name=True で、名前と案件も伏せる"""
    for k in ("topic", "asks", "prompt", "hint_more"):
        s.pop(k, None)
    s["ask"] = MASKED_SHORT
    s["hint"] = MASKED
    if name:
        s["title"] = MASKED_NAME
        for k in ("case", "project"):
            s.pop(k, None)


def apply_exclude(state, sessions, tasks, autotasks=(), names=()):
    """伏せるもの：**行は残して、文だけ伏せる**（セッションごと消えると、スマホで待ちに気づけないため）。
    セッションは、作業名・要約・確認事項・指示・応答の文を伏せる（names にもあれば、名前と案件も）。そのセッションの自動実行の要約も伏せる。
    タスクは文を、自動タスクは説明と実行の要約を伏せる。そのセッションに付いたタスクは、そのまま残す（文が問題なら、番号で伏せる）。
    → 伏せてあるセッションの数（state["snapshot_masked"] にも入れる。画面の注意書きに出す）"""
    sessions = set(sessions) | set(names)
    for s in state["sessions"]:
        if s["session_id"] in sessions:
            mask_session(s, s["session_id"] in names)
    for t in state["tasks"]:
        if t["id"] in tasks:
            t["text"] = MASKED_SHORT
            t.pop("triage", None)
    for a in state["autotasks"]:
        whole = a.get("id") in autotasks
        if whole:
            a["description"] = ""
        if whole or a.get("session_id") in sessions:  # いちばん新しい実行が伏せるものなら、その要約も出さない
            a["note"] = ""
        for r in a.get("runs") or []:
            if whole or r.get("session_id") in sessions:
                r["text"] = MASKED_SHORT
    state["snapshot_masked"] = sum(1 for s in state["sessions"] if s.get("ask") == MASKED_SHORT)
    return state["snapshot_masked"]


# 値そのものに見える形だけを伏せる。「パスワードを変えた」のような文は残す
HIDDEN = T("（伏せ字）")
SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)", re.S),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)(?<=\bbearer )[A-Za-z0-9._~+/=-]{16,}"),
    # 「password: xxxx」「パスワード＝xxxx」のような、名前のすぐ後の半角の値（かっこで始まる説明は除く）
    re.compile(r"(?i)((?:passw(?:or)?d|パスワード|secret|token|api[_-]?key)\s*[:=：＝]\s*)(?![（(「『<\[{`'\"])[!-~]{6,}"),
]


def redact(text):
    """→ (伏せたあとの文, 伏せた数)"""
    n = 0
    for i, pat in enumerate(SECRETS):
        if i == len(SECRETS) - 1:
            text, k = pat.subn(lambda m: m.group(1) + HIDDEN, text)
        else:
            text, k = pat.subn(HIDDEN, text)
        n += k
    return text, n


def redact_all(v, count):
    if isinstance(v, str):
        v, n = redact(v)
        count[0] += n
        return v
    if isinstance(v, list):
        return [redact_all(x, count) for x in v]
    if isinstance(v, dict):
        return {k: redact_all(x, count) for k, x in v.items()}
    return v


def prune(out, tokens, names=False):
    """組み立て済みの state.json・hints.json の中で、tokens（写しに出ている ID。セッションは頭の8字・タスクは番号・自動タスクは ID）の分の
    文を伏せる（names=True で、セッションの名前も）。ボードからは読み直さない（残りは、読み通した中身のまま）。
    → 伏せた数 {"sessions", "tasks", "autotasks"}"""
    with open(os.path.join(out, "state.json"), encoding="utf-8") as f:
        state = json.load(f)
    try:
        with open(os.path.join(out, "hints.json"), encoding="utf-8") as f:
            hints = json.load(f)
    except OSError:
        hints = None
    sessions = {s["session_id"] for s in state["sessions"] if s["session_id"] in tokens}
    tasks = {t["id"] for t in state["tasks"] if str(t.get("id")) in tokens}
    autotasks = {a["id"] for a in state["autotasks"] if a.get("id") in tokens}
    apply_exclude(state, sessions, tasks, autotasks, sessions if names else ())
    for sid in sessions:
        if hints:
            hints.pop(sid, None)
    state = drop_empty(state)
    with open(os.path.join(out, "state.json"), "w", encoding="utf-8", newline="") as f:
        f.write(dump_state(state))
    if hints is not None:
        with open(os.path.join(out, "hints.json"), "w", encoding="utf-8", newline="") as f:
            f.write(dump_hints(hints))
    return {"sessions": len(sessions), "tasks": len(tasks), "autotasks": len(autotasks)}


WEB_ID = re.compile(r"^session_[A-Za-z0-9]{10,}$")


def links_from(records):
    """アプリのセッションのファイルの中身 → {Claude Code のセッションID: Remote Control のページの番地}。
    アーカイブ済みと、番地のないものは入れない。今のセッションIDを持つファイルを、前のIDより優先する"""
    out, prior = {}, {}
    for d in records:
        ids = [b for b in d.get("bridgeSessionIds") or [] if isinstance(b, str) and WEB_ID.match(b)]
        if d.get("isArchived") or not ids:
            continue
        url = "https://claude.ai/code/" + ids[-1]
        for sid in (d.get("cliSessionId"), d.get("lastAssistantCliSessionId")):
            if sid:
                out[sid] = url
        for sid in d.get("priorCliSessionIds") or []:
            prior.setdefault(sid, url)
    return {**prior, **out}


def app_records():
    out = []
    for p in osdep.app_files(APP_FILES):
        try:
            with open(p, encoding="utf-8") as f:
                out.append(json.load(f))
        except (OSError, ValueError):
            pass
    return out


def page(html):
    """board.html → 写しの index.html：題名・検索用の説明・写しの部品を足し、「外部ブラウザで開く」のスクリプトを読むだけの部品に替える"""
    head, sep, rest = html.partition("<html")
    if not sep:
        raise ValueError("board.html に <html がありません")
    html = ("<!DOCTYPE html>\n<!-- セッションボードの写し（読むだけ）。snapshot/build.py が、ボードのコミット済みの部品と今の状態から組み立てる。"
            "js/snapshot.js がサーバーの代わりをし、js/readonly.js が読むだけにする -->\n<html" + rest)

    def sub(old, new):
        nonlocal html
        if html.count(old) != 1:
            raise ValueError("board.html の形が変わっています（1か所だけあるはず）: " + old)
        html = html.replace(old, new)

    sub("<title>セッションボード</title>", f'<title>{T("セッションボードの写し")}</title>\n<meta name="claude:search" content="{SEARCH}">')
    sub('<link rel="stylesheet" href="board.css">', '<link rel="stylesheet" href="board.css">\n<link rel="stylesheet" href="snapshot.css">')
    # 帯の文。時刻（snap-at）の入る場所が言葉で違うので、文ごと持つ
    note = T('<b><span id="snap-at">…</span> 時点の写し</b>です。読むだけで、ここからは変更できません。'
             '「開く」を押すと、そのセッションを claude.ai で開きます。')
    sub("</header>\n", f'</header>\n<div id="snap-note">{note}</div>\n')
    first = re.search(r'<script src="js/[a-z]+\.js"></script>', html)   # ボードの最初のスクリプトの前に、サーバーの代わり（snapshot.js）を置く
    if not first:
        raise ValueError("board.html が js を読み込んでいません")
    html = html[:first.start()] + '<script src="js/snapshot.js"></script>\n' + html[first.start():]
    a = html.find("<script>\n// 「外部ブラウザで開く」")
    if a < 0:
        raise ValueError("board.html の「外部ブラウザで開く」のスクリプトが見つかりません")
    b = html.index("</script>", a) + len("</script>")
    return lang.page(html[:a] + '<script src="js/readonly.js"></script>' + html[b:])


def page_files():
    """画面の部品（コミット済みのボードの部品と、写しの部品）。状態は入れない"""
    files = {"index.html": page(committed("board.html").decode("utf-8"))}
    for name in PARTS:
        files[name] = committed(name)
    css = committed("board.css").decode("utf-8")
    for name, src in OWN.items():
        files[name] = committed(src)
    files["snapshot.css"] = (files["snapshot.css"].decode("utf-8") + '\n/* 暗い色（表示する側が data-theme="dark" を付けたとき。board.css の暗い色と同じ値） */\n'
                             + dark_blocks(css) + "\n")
    return files


def assemble(with_hints=True, live=False, state=None):
    """ボードの今の状態 → 写しのファイル一式 {名前: 中身}。→ (files, info, 状態)。live=True は、Cloudflare に送る形（帯の予定の出し方が違う）"""
    state = state or get("/api/state")
    hidden = apply_exclude(state, *load_exclude())   # 伏せるのは、絞る前（IDが元の長さのうち）
    hints = {}
    if with_hints:  # 頭だけ配られているセッションの全文（ページは「全文」を押したときに hints.json から読む）
        for s in state["sessions"]:
            if s.get("hint_more"):
                full = get(f"/api/sessions/{urllib.parse.quote(s['session_id'])}/hint").get("hint")
                if full:
                    hints[s["session_id"]] = full
    count = [0]
    state = redact_all(slim(state, with_hints), count)
    hints = redact_all(hints, count)
    state["snapshot_masked"] = hidden
    if live:
        state["snapshot_live"] = LIVE_POLL
        state["snapshot_every"] = LIVE_HEARTBEAT
    else:
        state["snapshot_every"] = EVERY_MIN
        state["snapshot_quiet"] = list(QUIET)
    if not with_hints:
        state["snapshot_no_hints"] = True
    links = links_from(app_records())
    linked = 0
    for s in state["sessions"]:
        if links.get(s["session_id"]):
            s["web_link"] = links[s["session_id"]]
            linked += 1
    state = drop_empty(round_times(short_ids(state, hints)))

    files = page_files()
    files["state.json"] = dump_state(state)
    files["hints.json"] = dump_hints(hints)
    info = {"sessions": len(state["sessions"]), "tasks": len(state["tasks"]), "autotasks": len(state["autotasks"]),
            "links": linked, "redacted": count[0], "masked": hidden, "full_hints": len(hints),
            "chars": len(files["state.json"]) + len(files["hints.json"]), "lines": {n: files[n].count("\n") for n in ("state.json", "hints.json")},
            "at": state.get("now")}
    return files, info, state


def connector_files():
    """コネクターから読むページのファイル一式。状態は入れない（開いた人のコネクターから、その場で読む）。ボードの画面を変えたときだけ、作り直す"""
    files = page_files()
    html = files["index.html"]
    if html.count('<script src="js/snapshot.js"></script>') != 1:
        raise ValueError("写しのページの形が変わっています（js/snapshot.js の読み込みが 1 か所だけあるはず）")
    files["index.html"] = html.replace("js/snapshot.js", "js/connector.js")   # 読み込みと、先頭の説明の両方
    del files["js/snapshot.js"]
    files["js/connector.js"] = committed(CONNECTOR_SRC)
    return files


def write_files(out, files):
    listing = []
    for name, data in files.items():
        p = os.path.join(out, *name.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        listing.append({"as": name, "path": os.path.abspath(p)})
    return listing


def build(out, with_hints=True):
    files, info, _ = assemble(with_hints)
    return write_files(out, files), info


def main():
    if sys.stdout:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    out = os.path.join(HERE, "site")
    if "--out" in sys.argv:
        out = os.path.abspath(sys.argv[sys.argv.index("--out") + 1])
    for flag in ("--exclude", "--hide-name"):
        if flag in sys.argv:
            # 読み通しのあと：組み立て済みのファイルの中でその分の文を伏せ、手元の一覧にも足す。--hide-name は、セッションの名前も伏せる
            tokens = []
            for a in sys.argv[sys.argv.index(flag) + 1:]:
                if a.startswith("--"):
                    break
                tokens.append(a)
            try:
                masked = prune(out, tokens, flag == "--hide-name")
                added = add_exclude(tokens, get("/api/state"), names=flag == "--hide-name")
            except (OSError, ValueError, KeyError) as err:
                print(T("伏せられませんでした:"), err)
                return 1
            print(json.dumps({"masked": masked, "excluded": added, "file": LOCAL_EXCLUDE}, ensure_ascii=False))
            return 0
    if "--connector" in sys.argv:   # コネクターから読むページ（状態なし）
        try:
            listing = write_files(out, connector_files())
        except (OSError, ValueError) as err:
            print(T("ページを作れませんでした:"), err)
            return 1
        print(json.dumps({"connector": CONNECTOR_NAME, "tools": CONNECTOR_TOOLS, "files": listing}, ensure_ascii=False, indent=1))
        return 0
    try:
        listing, info = build(out, "--no-hints" not in sys.argv)
    except OSError as err:
        print(T("写しを作れませんでした（ボードが動いていないか、読めないファイルがあります）:"), err)
        return 1
    print(json.dumps({"info": info, "files": listing}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
