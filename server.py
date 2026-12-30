"""セッションボードのローカルサーバー（http://127.0.0.1:4777）。標準ライブラリのみで動く。

  GET  /                    ボード画面（board.html）
  GET  /board.css, /js/<名前>.js  画面の部品（board.html が読み込む。出せる名前は BOARD_FILES）
  GET  /api/state           現在の状態（JSON）。?since=<tag> で前回と同じなら {unchanged: true} だけ返す（パネルの5秒ごとの確認を軽くする）
                            ?view=panel で、パネルが出す分だけに絞ったもの（panel_view）
  GET  /api/stream          変化があるたびに状態を送る（Server-Sent Events）
  GET  /api/queue           席を離れているときに見る「短い列」の文（shortlist.py。スマホから /board と打つと、パネルがこれを返す）
  POST /api/tasks           {text, session_id|null} ネクストタスクを追加
  PATCH /api/tasks/<id>     {done?, text?, session_id?, important? (星 0〜3), later?, position? (小さいほど上), spare? (⚡), model? ("fable"＝Fable 待ち、null で外す), send? (▶)}
  POST  /api/usage           アプリの使用量（パネルが1分ごとに送る）
  POST  /api/usage/claim     使用量を読む番か（55秒に1つのパネルだけ go: true。全セッションが読まないように）
  POST  /api/sessions/<id>/app {app_id, link}  アプリ側のセッションID（▶ の送り先）
  POST  /api/app-titles       [{app_id, title}] アプリ側のセッション名（パネルが5分ごとに送る）
  POST  /api/sends/claim     ▶ で送る依頼を引き取る（パネルが送る）
  POST  /api/tasks/<id>/sent {ok, error?}  送った結果（文中の「今日」「12/4」などは期限として読む）
  DELETE /api/tasks/<id>
  POST /api/sessions/<id>/hide  {hidden: true|false}
  POST /api/sessions/<id>/star  {level: 0〜3}  星マーク（重要度。0 で外す）
  POST /api/sessions/<id>/ack   {acked: true|false}  確認済み（完了した応答を見た印。次の指示・応答で外れる）
  POST /api/acks                {session_ids: [...], acked: true|false}  まとめて確認済み（日・案件ごと）
  POST /api/summaries/claim     応答の1行要約を1件引き取る（パネルが小さいモデルに聞く。summarize.py）
  POST /api/sessions/<id>/summary {stamp, reply | error}  モデルの答えを返す
  POST /api/sessions/<id>/need  {need: "ask"|"read"|null}  分け方を手で直す（返事・作業が必要／読むだけ／自動に戻す）
"""
import hashlib
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
import time
from datetime import datetime
from urllib.parse import parse_qs, urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import autotasks  # noqa: E402
import db  # noqa: E402
import lang  # noqa: E402
import notifier  # noqa: E402
import osdep  # noqa: E402
import placing  # noqa: E402
import remote_push  # noqa: E402
import shortlist  # noqa: E402
import summarize  # noqa: E402
import triage  # noqa: E402
from lang import T  # noqa: E402

PORT = int(os.environ.get("SESSION_BOARD_PORT", 4777))
DEMO = bool(os.environ.get("SESSION_BOARD_DEMO"))  # 見本のボード（tools/demo.py）：作りもののデータを見せる
DEV = DEMO or bool(os.environ.get("SESSION_BOARD_DEV"))  # 試し用のボード（dev-board.cmd）：通知とバックアップをしない
PID_PATH = os.path.join(db.STATUS_DIR, "server.pid")  # 入れ直し（restart.py）が、止める相手を知るため
INFER_WINDOW = 12 * 3600      # フック導入前のセッションを、ログの更新日時から推定表示する範囲
INFER_RUNNING = 90            # ログの更新がこの秒数以内なら実行中と推定する
STALE_END = 24 * 3600         # 実行中のままこれだけ更新がなければ終了扱いにする
STOP_CHECK_AFTER = 20         # 実行中のままこれだけ更新がなければ、ログを見て上限・エラーで止まっていないか調べる
KEEP_WINDOW = 7 * 24 * 3600   # これより古く、未完了タスクも無いセッションは送らない
# 整理タブの「元に戻す」で戻せる列
RESTORE = ("session_id", "text", "done", "done_at", "dropped", "later", "model", "touched_at", "kept_at", "kept_kind")
DONE_TASK_WINDOW = 24 * 3600  # 完了したタスクを表示しておく時間
HINT_HEAD = 300               # 「片付いた」側のセッションで配信する応答の文の長さ（配信の約6割がここの全文だった）
# 入口の確認（Handler.guard）：このボード自身の名前で来た要求だけを受ける。
# ほかのサイトのページからの書き込みと、外のドメインを 127.0.0.1 に向け直す手口（DNS リバインディング）での読み書きを断る
ALLOWED_HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
ALLOWED_ORIGINS = {f"http://{h}" for h in ALLOWED_HOSTS}



_board_cache = {}  # 名前 → (コミットの印, 中身)
# 画面として出してよいファイル。ここに合わない名前は、フォルダにあっても出さない
BOARD_FILES = re.compile(r"^(board\.html|board\.css|js/[a-z]+\.js)$")
BOARD_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}


def board_file(name="board.html"):
    """ボードの画面（board.html）と、その部品（board.css・js/*.js）。出せない名前・無いファイルは None。
    本物のボードは、コミット済みのものを出す（編集の途中のものが、動いているボードに出ないように。
    コミットの前には check.py が文法を確かめる）。試し用のボード（DEV）と、git から読めないときは、フォルダのファイルをそのまま出す。"""
    if not BOARD_FILES.match(name):
        return None
    if not DEV:
        try:
            key = os.path.getmtime(os.path.join(HERE, ".git", "logs", "HEAD"))  # コミットのたびに変わる
            got = _board_cache.get(name)
            if not got or got[0] != key:
                r = subprocess.run(["git", "-C", HERE, "show", "HEAD:" + name], capture_output=True, timeout=10,
                                   creationflags=osdep.NO_WINDOW)
                if r.returncode != 0 or not r.stdout:
                    raise OSError("git show failed")
                _board_cache[name] = got = (key, r.stdout)
            return got[1]
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        with open(os.path.join(HERE, *name.split("/")), "rb") as f:
            return f.read()
    except OSError:
        return None


def stars_of(v):
    """タスクの星（重要度）0〜3。true/false で来たときは 1/0 とみなす。"""
    if isinstance(v, bool):
        return 1 if v else 0
    try:
        return max(0, min(3, int(v or 0)))
    except (TypeError, ValueError):
        return 0

class AppSessions:
    """アプリが持つセッションごとのファイル（アプリのデータのフォルダ/claude-code-sessions/**/local_*.json）から、
    Claude Code のセッションID → アプリのセッション名を読む。パネルを開いていないセッションの名前も分かる。
    自動タスクが始めたセッション（scheduledTaskId が付く）は、実行の記録としても覚える（autotasks.py が使う）。
    ファイルは更新日時が変わったものだけ読み直し、一覧は20秒に1回だけ作り直す。"""

    PATTERN = "local_*.json"   # 置き場は OS ごとに違う（osdep.app_data_roots）

    def __init__(self):
        self.files = {}   # path -> (mtime, app_id, cli_id, last_cli_id, title, run, web, prior_cli_ids, remote)
        self.names = {}
        self.app_ids = {}
        self.web = {}     # Claude Code のセッションID -> Remote Control のページの番地
        self.remote = {}  # Claude Code のセッションID -> 動かすと Remote Control が入るか（True・False。分からないものは無い）
        self.task_sids = set()  # 自動タスクが始めたセッションの ID
        self.task_runs = {}  # 自動タスクのID -> 実行の list（新しい順）
        self.at = 0
        self.lock = threading.Lock()

    def titles(self):
        with self.lock:
            if time.time() - self.at < 20:
                return self.names
            seen = set()
            for p in osdep.app_files(self.PATTERN):
                seen.add(p)
                try:
                    m = os.path.getmtime(p)
                except OSError:
                    continue
                if self.files.get(p, (None,))[0] == m:
                    continue
                try:
                    with open(p, encoding="utf-8") as f:
                        d = json.load(f)
                except (OSError, ValueError):
                    continue
                run = None
                if d.get("scheduledTaskId"):
                    pts = d.get("postTurnSummary") if isinstance(d.get("postTurnSummary"), dict) else {}
                    wrap = d.get("turnWrapUp") if isinstance(d.get("turnWrapUp"), dict) else {}
                    run = {"task": str(d["scheduledTaskId"]), "cli": d.get("cliSessionId"), "last_cli": d.get("lastAssistantCliSessionId"),
                           "at": (d.get("createdAt") or 0) / 1000, "category": pts.get("status_category"),
                           "detail": pts.get("status_detail"), "needs": pts.get("needs_action"), "wrap": wrap.get("description")}
                self.files[p] = (m, d.get("sessionId"), d.get("cliSessionId"), d.get("lastAssistantCliSessionId"),
                                 str(d.get("title") or "").strip(), run, shortlist.web_url(d),
                                 tuple(x for x in d.get("priorCliSessionIds") or [] if isinstance(x, str)),
                                 "archived" if d.get("isArchived") else shortlist.remote_on(d))
            for p in [p for p in self.files if p not in seen]:
                del self.files[p]
            names, app_ids = {}, {}
            web = {}
            for entry in self.files.values():  # 前の ID → 最後に応答した ID → 本来の ID の順に、後のものを優先する
                if entry[6]:
                    for sid in entry[7]:
                        web.setdefault(sid, entry[6])
            for entry in self.files.values():
                if entry[6] and entry[3]:
                    web[entry[3]] = entry[6]
            for entry in self.files.values():
                if entry[6] and entry[2]:
                    web[entry[2]] = entry[6]
            # 動かすと Remote Control が入るか。入るセッションが 1 つも無い PC（Remote Control を使っていない・アプリがこの項目を
            # 書かない）では、印を出さない。1 つでもあれば、項目の無いファイル（古いセッション）は「入らない」と読む
            remote = {}
            if any(entry[8] is True for entry in self.files.values()):
                for pick in (lambda e: e[7], lambda e: (e[3],), lambda e: (e[2],)):   # 番地と同じ順（後のものを優先）
                    for entry in self.files.values():
                        if entry[8] != "archived":
                            for sid in pick(entry):
                                if sid:
                                    remote[sid] = bool(entry[8])
            for _, app_id, _, last, title, *_ in self.files.values():
                if last:
                    if title:
                        names[last] = title
                    if app_id:
                        app_ids[last] = app_id
            for _, app_id, cli, _, title, *_ in self.files.values():  # 本来の ID を優先する
                if cli:
                    if title:
                        names[cli] = title
                    if app_id:
                        app_ids[cli] = app_id
            runs = {}
            for entry in self.files.values():
                if entry[5]:
                    runs.setdefault(entry[5]["task"], []).append(entry[5])
            for lst in runs.values():
                lst.sort(key=lambda r: r["at"], reverse=True)
            self.task_sids = {sid for entry in self.files.values() if entry[5] for sid in (entry[2], entry[3]) if sid}
            self.names, self.app_ids, self.task_runs, self.web, self.remote, self.at = names, app_ids, runs, web, remote, time.time()
            return names

    def web_links(self):
        """Claude Code のセッションID → Remote Control のページの番地（アーカイブ済みと、つながったことのないものは無い）"""
        self.titles()
        return self.web

    def remote_on(self, sid):
        """Claude Code のセッションID → 動かすと Remote Control が入るか（True・False）。分からないものは None"""
        self.titles()
        return self.remote.get(sid)

    def runs(self):
        """自動タスクのID → そのタスクが始めたセッション（新しい順）"""
        self.titles()
        return self.task_runs

    def app_id(self, sid):
        """Claude Code のセッションID → アプリのセッションID（local_…）。▶ の送り先に使う"""
        self.titles()
        return self.app_ids.get(sid)


app_sessions = AppSessions()
usage_claim = {"at": 0.0, "lock": threading.Lock()}
hits = {}  # 調査用：要求の種類ごとの最後の時刻と回数（GET /api/debug/hits）


def hit(kind):
    h = hits.setdefault(kind, [0, 0.0])
    h[0] += 1
    h[1] = time.time()


class TranscriptInfo:
    """トランスクリプトからタイトルと作業フォルダを読む。前回の続きから読むので大きなファイルでも軽い。"""

    def __init__(self):
        self.cache = {}
        self.lock = threading.Lock()

    def get(self, path):
        if not path:
            return {}
        try:
            size = os.path.getsize(db.long_path(path))
        except OSError:
            return {}
        with self.lock:
            ent = self.cache.get(path)
            if ent is None or size < ent["off"]:
                ent = {"off": 0, "custom": None, "ai": None, "cwd": None}
            if size > ent["off"]:
                with open(db.long_path(path), "rb") as f:
                    f.seek(ent["off"])
                    while True:
                        buf = f.read(1 << 20)  # 1MB ずつ（メモリが足りないときに落ちにくくする）
                        if not buf:
                            break
                        cut = buf.rfind(b"\n") + 1
                        if cut == 0:
                            break  # 書きかけの行は次回に読む
                        self._scan(buf[:cut], ent)
                        ent["off"] += cut
                        f.seek(ent["off"])
            self.cache[path] = ent
            return ent

    @staticmethod
    def _scan(buf, ent):
        for raw in buf.splitlines():
            if b'-title"' in raw:
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue
                if rec.get("type") == "custom-title":
                    ent["custom"] = rec.get("customTitle") or ent["custom"]
                elif rec.get("type") == "ai-title":
                    ent["ai"] = rec.get("aiTitle") or ent["ai"]
            elif ent["cwd"] is None and b'"cwd"' in raw:
                try:
                    ent["cwd"] = json.loads(raw).get("cwd")
                except ValueError:
                    pass


transcripts = TranscriptInfo()


def _iso(ts):
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()  # 末尾の Z は、Python 3.10 までは読めない
    except (TypeError, ValueError):
        return None


class LastActivity:
    """トランスクリプトの末尾から、最後の会話の時刻・起動元・API エラーを読む（ファイルが変わったときだけ）。

    アプリはタイトルなどの情報を古いログにも書き足すので、ファイルの更新日時は「動いた時刻」にならない。
    """

    def __init__(self):
        self.cache = {}
        self.lock = threading.Lock()

    def get(self, path):
        try:
            st = os.stat(db.long_path(path))
        except OSError:
            return None
        key = (st.st_size, st.st_mtime)
        with self.lock:
            hit = self.cache.get(path)
            if hit and hit[0] == key:
                return hit[1]
        info = self._read(path, st.st_size)
        with self.lock:
            self.cache[path] = (key, info)
        return info

    @staticmethod
    def _read(path, size):
        info = {"ts": None, "entrypoint": None, "error": None, "child": False}
        # ほかのセッションが内部で起動したもの（試し打ちなど）は、ログの先頭に親のセッションが書いてある（via: subprocess）。
        # フックを通らないので「フックの記録なし」の行になってしまう。推定の一覧から外すために印を付ける
        try:
            with open(db.long_path(path), "rb") as f:
                for raw in f.read(8192).splitlines()[:6]:
                    if b'"derived-from"' in raw:
                        info["child"] = any(s.get("via") == "subprocess" for s in json.loads(raw).get("sessions") or [])
                        break
        except (OSError, ValueError, AttributeError):
            pass
        for span in (262144, 4 << 20):
            with open(db.long_path(path), "rb") as f:
                f.seek(max(0, size - span))
                lines = f.read().splitlines()
            for raw in reversed(lines):
                if b'"timestamp"' not in raw or (b'"type":"user"' not in raw and b'"type":"assistant"' not in raw):
                    continue
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue
                if rec.get("type") not in ("user", "assistant"):
                    continue
                info["ts"] = _iso(rec.get("timestamp"))
                info["entrypoint"] = rec.get("entrypoint")
                if rec.get("isApiErrorMessage"):
                    content = (rec.get("message") or {}).get("content") or []
                    text = " ".join(c.get("text", "") for c in content if isinstance(c, dict)).strip()
                    info["error"] = text or str(rec.get("error") or T("API エラー"))
                return info
            if span >= size:
                break
        return info


activity = LastActivity()


def _recent_jsonl(now):
    """INFER_WINDOW 以内に更新された .jsonl。os.scandir は一覧と一緒に更新日時が取れるので、
    ファイルごとに stat するより速い（1,700件で 0.5秒 → 数十ミリ秒）。"""
    root = db.long_path(db.PROJECTS_DIR)
    try:
        dirs = [e.path for e in os.scandir(root) if e.is_dir()]
    except OSError:
        return []
    out = []
    for d in dirs:
        try:
            for e in os.scandir(d):
                if e.name.endswith(".jsonl") and now - e.stat().st_mtime <= INFER_WINDOW:
                    out.append(e.path)
        except OSError:
            continue
    return out


_fp_cache = {"at": 0.0, "fp": None, "lock": threading.Lock()}


def cached_fingerprint(con):
    """fingerprint は1秒に1回だけ計算し直す（ボードの配信もパネルの確認も、同じ計算結果を使う）。
    ただし大きい変化（rev。タスクの追加や「済み」、応答の完了など）があったら、すぐ計算し直す。
    1秒待たせると、パネルで「済み」やチェックを押した直後の読み直しが「変化なし」になり、反映が次の確認（5秒後）まで遅れる。"""
    rev = db.rev(con)
    with _fp_cache["lock"]:
        if _fp_cache["fp"] is None or _fp_cache.get("rev") != rev or time.time() - _fp_cache["at"] >= 1:
            _fp_cache["fp"], _fp_cache["at"], _fp_cache["rev"] = fingerprint(con), time.time(), rev
        return _fp_cache["fp"]


_snap_cache = {"fp": None, "at": 0.0, "snap": None, "json": None, "light": None, "panel": None, "lock": threading.Lock()}
MINOR_FULL_EVERY = 60  # 細かい変化だけが続いても、これだけたったら全体を配り直す（残量の表示などが古くならないように）


def lighten(snap):
    """ブラウザのボード（/api/stream）に配る分。応答の文（hint）は、どのセッションも頭の HINT_HEAD 字だけにする
    （配信の約半分がこの全文で、行を開くまで使わない。開いたときにボードが GET /api/sessions/<id>/hint で取りに来る）。
    パネル（/api/state）には、これまでどおり全文を渡す（パネルの「全文を表示」は、配信された文をそのまま出すため）。"""
    out = dict(snap, sessions=[])
    for s in snap["sessions"]:
        h = s.get("hint")
        if h and not s.get("hint_more") and len(h) > HINT_HEAD + 20:
            s = dict(s, hint=h[:HINT_HEAD].rstrip() + "…", hint_more=True)
        out["sessions"].append(s)
    return out


# アプリの中でそのセッションを開くリンク。Claude のアプリが自分で出す形（get_session の link。パネルが知らせてくる）で、
# 外のブラウザーで押しても、アプリがそのセッションに切り替わる（2026-12-30 に確かめた。Windows のアプリ 19.56994）。
# パネルが知らせていないセッションは、アプリのセッションID（local_…）から同じ形に組み立てる。
# 形はアプリが決めるもので、変わりうる：切り替わらなくなったら、パネルが知らせてくる link の形（app_sessions 表）と見比べる
APP_OPEN = "claude://claude.ai/epitaxy/"
_APP_LINK = re.compile(r"^claude://claude\.ai/[a-z]+/local_[0-9a-f-]{36}$")
_APP_ID = re.compile(r"^local_[0-9a-f-]{36}$")


def app_open(reported, app_id):
    """アプリの中でそのセッションを開くリンク。知らせてきたリンクがあればそれ、無ければアプリのセッションIDから組み立てる。どちらも無ければ None"""
    if reported and _APP_LINK.match(reported):
        return reported
    if app_id and _APP_ID.match(app_id):
        return APP_OPEN + app_id
    return None


PANEL_PAST = 12  # パネルが「これまでの応答」に並べるのは8件。済みを押して次が上がる分を見込んで、少し多めに文を残す
_PANEL_MOVING = ("attention", "running")
_PANEL_UNUSED = ("case", "app_link", "lane", "started_at", "ended_at", "auto_count")  # パネルが読まない項目
_PANEL_COUNTED = ("session_id", "kind", "state", "label", "stars", "acked", "stalled", "updated_at", "prompt_at", "asked_at")  # 件数に数えるだけのものに残す項目
_PANEL_TASK_UNUSED = ("triage", "touched_at", "kept_at", "kept_kind", "sent_at", "dropped", "due")


def panel_view(snap):
    """パネル（/api/state?view=panel）に配る分。パネルは変化のたびに全体を取り直す（開いているセッションの数だけ）ので、出す分だけに絞る。
    - 文（応答・1行要約・今の作業・指示）を残すのは、動いているものと、「これまでの応答」の新しい PANEL_PAST 件だけ。
      ほかは件数に数えるだけなので、区画と時刻だけにする（_PANEL_COUNTED。並びはパネルと同じ：最後の応答が終わった時刻の新しい順）
    - 応答の文は頭の HINT_HEAD 字だけ。パネルの「全文を表示」は、押したときに GET /api/sessions/<id>/hint で取りに来る
    - 自動タスクは、要確認の件数（auto_alerts）だけ。一覧はボードで見る"""
    def last(s):
        return s.get("asked_at") or (s.get("state") == "ended" and s.get("prompt_at")) or s.get("updated_at") or 0
    past = sorted((s for s in snap["sessions"] if s.get("kind") and s["kind"] not in _PANEL_MOVING), key=last, reverse=True)
    shown = {s["session_id"] for s in past[:PANEL_PAST]}
    sessions = []
    for s in snap["sessions"]:
        s = {k: v for k, v in s.items() if k not in _PANEL_UNUSED}
        if s.get("kind") in _PANEL_MOVING:
            for k in ("hint", "hint_more", "ask", "asks"):  # 動いているものは、今の作業と指示だけを出す
                s.pop(k, None)
        elif s["session_id"] in shown:
            h = s.get("hint")
            if h and not s.get("hint_more") and len(h) > HINT_HEAD + 20:
                s.update(hint=h[:HINT_HEAD].rstrip() + "…", hint_more=True)
        else:
            s = {k: s[k] for k in _PANEL_COUNTED if k in s}
        sessions.append(s)
    out = {k: v for k, v in snap.items() if k != "autotasks"}
    out["sessions"] = sessions
    out["tasks"] = [{k: v for k, v in t.items() if k not in _PANEL_TASK_UNUSED} for t in snap["tasks"]]
    out["auto_alerts"] = sum(1 for a in snap.get("autotasks") or [] if a.get("status") == "attention")
    return out


def minor_delta(con):
    """細かい変化（動いているセッションが次のツールを呼んだ）のときに、ボードへ配る分。
    変わるのは「今の作業」と最終更新だけなので、全体（約170KB）ではなく、動いているセッションのその2つだけを送る。"""
    now = time.time()
    rows = con.execute("SELECT session_id, detail, updated_at FROM sessions WHERE state = 'running' AND updated_at > ?",
                       (now - 600,)).fetchall()
    return json.dumps({"now": now, "sessions": [{"session_id": r[0], "detail": r[1], "updated_at": r[2]} for r in rows]},
                      ensure_ascii=False)


def cached_snapshot(con, fp):
    """同じ状態（fp）なら、作ってある中身を使い回す（作るのに約0.1秒かかる。開いているボードとパネルの数だけ作っていた）。
    30秒たったら作り直す（残量の「リセットまで」などが古くならないように）。→ (dict, JSON 文字列, ボード用の軽い JSON 文字列, パネル用の dict)"""
    with _snap_cache["lock"]:
        if _snap_cache["fp"] != fp or time.time() - _snap_cache["at"] >= 30:
            snap = snapshot(con)
            _snap_cache.update(fp=fp, at=time.time(), snap=snap, json=json.dumps(snap, ensure_ascii=False),
                               light=json.dumps(lighten(snap), ensure_ascii=False), panel=panel_view(snap))
        return _snap_cache["snap"], _snap_cache["json"], _snap_cache["light"], _snap_cache["panel"]


def recent_transcripts():
    """最後の会話が INFER_WINDOW 以内のトランスクリプト（セッションID → (パス, 最後の会話の時刻, 情報)）。"""
    now = time.time()
    out = {}
    for path in _recent_jsonl(now):
        info = activity.get(path)
        if info and info["ts"] and now - info["ts"] <= INFER_WINDOW and not info.get("child"):
            out[os.path.splitext(os.path.basename(path))[0]] = (path, info["ts"], info)
    return out


def inferred_state(ts, info, now):
    if info.get("error"):
        return "stopped"
    return "running" if now - ts < INFER_RUNNING else "idle"


_last_check = 0.0


def check_stopped(con):
    """実行中のまま止まっているセッションのログを見て、使用上限・ログイン切れ・API エラーで止まったものを
    「stopped」にする（15秒に1回）。止まると Stop フックが来ないため、ログで判断する。"""
    global _last_check
    now = time.time()
    if now - _last_check < 15:
        return
    _last_check = now
    rows = con.execute(
        "SELECT session_id, transcript_path FROM sessions WHERE state IN ('running', 'permission') AND updated_at < ?",
        (now - STOP_CHECK_AFTER,),
    ).fetchall()
    stopped = []
    for r in rows:
        info = activity.get(r["transcript_path"]) if r["transcript_path"] else None
        if info and info["error"]:
            stopped.append((info["error"][:300], r["session_id"]))
    if not stopped:
        return
    con.execute("BEGIN IMMEDIATE")
    try:
        for detail, sid in stopped:
            con.execute("UPDATE sessions SET state = 'stopped', detail = ? WHERE session_id = ?", (detail, sid))
            con.execute(
                "INSERT INTO events(session_id, event, detail, ts) VALUES (?, 'Stopped', ?, ?)", (sid, detail, now)
            )
        db.bump(con)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


_last_bg = 0.0


def check_background(con):
    """「裏で作業中」のセッションの作業が終わったかを、会話ログで確かめる（15秒に1回）。
    ふつうは終わると Claude が続きを報告し、フックが状態を変える。これは知らせが来なかったときの予備。"""
    global _last_bg
    now = time.time()
    if now - _last_bg < 15:
        return
    _last_bg = now
    rows = con.execute("SELECT session_id, transcript_path FROM sessions WHERE state = 'background'").fetchall()
    if not rows:
        return
    con.execute("BEGIN IMMEDIATE")
    try:
        changed = False
        for r in rows:
            pending = db.bg_pending(con, r["session_id"], r["transcript_path"], now)
            if pending:
                detail = T("裏で作業中（{n}件）: {first}", n=len(pending), first=pending[0])
                con.execute("UPDATE sessions SET detail = ? WHERE session_id = ? AND detail != ?",
                            (detail, r["session_id"], detail))
            else:
                con.execute("UPDATE sessions SET state = 'idle', detail = ? WHERE session_id = ?",
                            (T("応答完了（裏の作業も終了）"), r["session_id"]))
                changed = True
        if changed:
            db.bump(con)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


_last_sweep = 0.0
_last_maintain = time.time()  # 起動時に main() で1回やるので、次は1時間後


def sweep_stale(con):
    """実行中・許可待ちのまま STALE_END 秒以上更新がないセッションを終了扱いにする（1分に1回）。
    次の指示が来ればフックが「実行中」に戻すので、まだ生きていたセッションも困らない。"""
    global _last_sweep
    now = time.time()
    if now - _last_sweep < 60:
        return
    _last_sweep = now
    db.promote_dated(con, now)  # 日付が今日になった「あとで」のタスクを「今やる」へ
    global _last_maintain
    if now - _last_maintain >= 3600:
        _last_maintain = now
        try:
            db.maintain(con)  # 古い履歴などを消す
            if not DEV:
                db.backup(con)  # 1日1回の写し
        except Exception:
            pass
    limit = now - STALE_END
    q = "FROM sessions WHERE state IN ('running', 'permission') AND updated_at < ?"
    if con.execute("SELECT 1 " + q + " LIMIT 1", (limit,)).fetchone() is None:
        return
    con.execute("BEGIN IMMEDIATE")
    try:
        con.execute(
            "UPDATE sessions SET state = 'ended', detail = ?, ended_at = ? "
            "WHERE state IN ('running', 'permission') AND updated_at < ?",
            (T("自動終了（24時間更新なし）"), now, limit),
        )
        db.bump(con)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise


def fingerprint(con):
    check_stopped(con)
    check_background(con)
    sweep_stale(con)
    # 推定セッションは状態が変わったときだけ配信する（ログは書き込みのたびに更新されるため）
    now = time.time()
    recent = recent_transcripts()
    try:
        names = tuple(sorted(app_sessions.titles().items()))  # アプリで名前を変えたときも配信する
    except Exception:
        names = ()
    try:
        auto = autotasks.signature(now)  # 自動タスクの次の予定が進んだ・予定の時刻を過ぎて「未実行」になった
    except Exception:
        auto = ()
    return (db.rev(con), tuple(sorted((k, inferred_state(v[1], v[2], now)) for k, v in recent.items())), names,
            placing_signature(con, recent, now), time.localtime(now).tm_yday, auto,
            (db.fable_state(con, now) or {}).get("state"),  # リセットの時刻を過ぎて Fable が使えるようになった
            db.minor(con))


def coarse_tag(fp):
    """パネルの5秒ごとの確認（/api/state?since=）に使う印。細かい変化（動いているセッションのツール呼び出し）では変えない。
    代わりに、動いているセッションがある間は1分ごとに変える（「今の作業」の表示が古くなりすぎないように）。"""
    running = any(x[1] == "running" for x in fp[3])
    return state_tag(fp[:-1] + (int(time.time() // 60) if running else 0,))


def model_of(v):
    """タスクの「このモデルが使えるまで待つ」。今は fable だけ。"""
    return "fable" if str(v or "").lower() == "fable" else None


def placing_signature(con, recent, now):
    """時間がたつだけで変わる区画（実行中 → 応答なし?、完了 → 保留 など）の印。
    星・未完了タスク・確認済みが変わるときは rev が進むので、ここでは見ない。"""
    sig = []
    known = set()
    for r in con.execute("SELECT session_id, state, updated_at, detail FROM sessions WHERE updated_at > ?",
                         (now - KEEP_WINDOW - 3600,)):
        known.add(r["session_id"])
        c = placing.classify(dict(r), False, now)
        sig.append((r["session_id"], c["kind"] if c else None, c["label"] if c else None))
    for sid, (path, ts, info) in recent.items():
        if sid not in known:
            c = placing.classify({"state": inferred_state(ts, info, now), "updated_at": ts, "inferred": True,
                                  "automated": info.get("entrypoint") == "sdk-cli"}, False, now)
            sig.append((sid, c["kind"] if c else None, c["label"] if c else None))
    return tuple(sorted(sig, key=lambda x: x[0]))


def state_tag(fp):
    return hashlib.md5(repr(fp).encode("utf-8")).hexdigest()[:16]


def group_automated(con, sessions, now, hidden):
    """プログラムが Claude を何度も呼ぶ自動実行（SDK）は1回ずつ別のセッションになるので、フォルダごとに1枚にまとめる。

    まとめたカードは最新の1件を代表にし、動いている件数と直近1時間の回数を detail に出す。
    カードの ID はフォルダから作る（auto-…）ので、「非表示」は代表が入れ替わっても効く。
    非表示はその処理が動いている間だけ。止まったら解除し、次に動き出したときはまた出す。
    """
    import hashlib

    groups = {}
    rest = []
    for s in sessions:
        if s.get("automated") and s.get("stars", 0) == 0:
            groups.setdefault(s.get("cwd") or "", []).append(s)
        else:
            rest.append(s)
    for cwd, items in groups.items():
        key = "auto-" + hashlib.md5(cwd.encode("utf-8")).hexdigest()[:12]
        running = sum(1 for s in items if s.get("state") == "running")
        if key in hidden:
            if not running:
                con.execute("DELETE FROM hidden_sessions WHERE session_id = ?", (key,))
                con.commit()
            continue
        if len(items) == 1:
            rest.append(items[0])
            continue
        items.sort(key=lambda s: s.get("updated_at") or 0, reverse=True)
        lead = dict(items[0])
        lead["session_id"] = key
        hour = sum(1 for s in items if now - (s.get("updated_at") or 0) < 3600)
        if running:
            lead["state"] = "running"
        lead["auto_count"] = len(items)
        lead["detail"] = (T("自動実行（SDK）：{running}件が動作中・直近1時間に{hour}回", running=running, hour=hour) if running
                          else T("自動実行（SDK）：直近1時間に{hour}回", hour=hour))
        rest.append(lead)
    return rest


def snapshot(con):
    now = time.time()
    sessions = [dict(r) for r in con.execute("SELECT * FROM sessions")]
    hidden = {r[0] for r in con.execute("SELECT session_id FROM hidden_sessions")}
    starred = {r[0]: r[1] for r in con.execute("SELECT session_id, level FROM starred WHERE level > 0")}
    tasks = [
        dict(r)
        for r in con.execute(
            "SELECT * FROM tasks WHERE done = 0 OR done_at > ? ORDER BY done, id", (now - DONE_TASK_WINDOW,)
        )
    ]
    open_sids = {t["session_id"] for t in tasks if not t["done"] and t["session_id"]}
    # 「やり残し」の判断に使う。Fable 待ちは、わざと待たせているものなので数えない
    leftover_sids = {t["session_id"] for t in tasks if not t["done"] and t["session_id"] and not t["model"]}
    for t in tasks:
        t["day"] = db.task_day(t["text"], t["created_at"])  # 文の先頭に書いた日付（その作業をする日）

    ended = {s["session_id"]: s["ended_at"] or s["updated_at"] or 0 for s in sessions if s["state"] == "ended"}
    found = triage.pick([t for t in tasks if not t["done"]], ended, now)
    for t in tasks:
        t["triage"] = found.get(t["id"])  # 整理タブに出す理由（無ければ None）

    known = {s["session_id"] for s in sessions}
    for sid, (path, ts, info) in recent_transcripts().items():
        if sid not in known:
            automated = info.get("entrypoint") == "sdk-cli"
            sessions.append({
                "session_id": sid, "transcript_path": path, "inferred": True, "automated": automated,
                "state": inferred_state(ts, info, now), "updated_at": ts, "prompt_at": None,
                "detail": info.get("error")
                or (T("自動実行（SDK。フックの記録なし）") if automated else T("フックの記録なし（ログから推定）")),
            })

    app_ids = {r[0]: r[1] for r in con.execute("SELECT session_id, app_id FROM app_sessions")}
    app_titles = {r[0]: r[1] for r in con.execute("SELECT app_id, title FROM app_titles")}
    try:
        app_files = app_sessions.titles()  # アプリのセッションファイルの名前を最優先（いつも最新）
    except Exception:
        app_files = {}
    out = []
    for s in sessions:
        sid = s["session_id"]
        if sid in hidden:
            continue
        if now - (s.get("updated_at") or 0) > KEEP_WINDOW and sid not in open_sids and sid not in starred:
            continue
        s["stars"] = starred.get(sid, 0)
        info = transcripts.get(s.get("transcript_path"))
        s["cwd"] = s.get("cwd") or info.get("cwd")
        s["title"] = (app_files.get(sid) or app_titles.get(app_ids.get(sid) or f"local_{sid}")
                      or info.get("custom") or info.get("ai") or s.get("first_prompt"))
        out.append(s)
    out = group_automated(con, out, now, hidden)
    app = {r[0]: r[1] for r in con.execute("SELECT session_id, link FROM app_sessions")}
    shown = {s["session_id"] for s in out}
    for r in con.execute("SELECT session_id, title, cwd, ts FROM app_sessions"):
        if r[0] in open_sids and r[0] not in shown and r[0] not in hidden:
            out.append({
                "session_id": r[0], "state": "idle", "title": r[1] or r[0][:8], "cwd": r[2],
                "updated_at": r[3], "prompt_at": None, "stars": starred.get(r[0], 0),
                "detail": T("まだ動いていないセッション（最初の指示で記録が始まります）"), "unstarted": True,
            })
    acks = {r[0]: r[1] for r in con.execute("SELECT session_id, ts FROM acks")}
    sums = {r["session_id"]: r for r in con.execute(
        "SELECT session_id, kind, ask, asks, forced, stamp FROM summaries WHERE state = 'done'")}
    topics = {r["session_id"]: r for r in con.execute("SELECT * FROM topics")}
    cases, missing = {}, []
    started = osdep.app_started()
    web = app_sessions.web_links()
    for s in out:
        s["can_send"] = s["session_id"] in app or bool(app_sessions.app_id(s["session_id"]))
        s["app_link"] = app_open(app.get(s["session_id"]), app_sessions.app_id(s["session_id"]))   # 画面の「開く」（手元のボードだけ。写しには配らない）
        if web.get(s["session_id"]):
            s["web_link"] = web[s["session_id"]]   # claude.ai（Remote Control）のページ。画面の「開く」（js/rows.js の openLink）
        s["phone"] = placing.phone(s, app_sessions.remote_on(s["session_id"]), started)   # スマホから使えるか（カードの印）
        if s["session_id"] in app_sessions.task_sids:
            s["task_run"] = True   # 自動タスクが始めたセッション（終わると止まるのがふつうなので、画面は「停止中」の印を出さない）
        # どの区画に出すか（placing.py の1か所で決める。ボードとパネルはこの結果を描くだけ）
        ack = acks.get(s["session_id"])
        # フックの記録がないセッションは、確認したあとにログが動いたら「確認済み」を外す
        s["acked"] = bool(ack) and (not s.get("inferred") or ack >= (s.get("updated_at") or 0))
        # 最後の応答の種類（summarize.py）。手で直してあれば、そちらを使う
        sm = sums.get(s["session_id"])
        need = (sm["forced"] or summarize.need(sm["kind"])) if sm else None
        s["asked_at"] = sm["stamp"] if sm else None    # 最後の応答が終わった時刻
        c = placing.classify(s, s["session_id"] in leftover_sids, now, s["acked"], need)
        s["kind"] = c["kind"] if c else None
        s["label"] = c["label"] if c else None
        s["lane"] = c["lane"] if c else None
        s["stalled"] = bool(c and c["stalled"])
        s["project"] = placing.project_of(s.get("cwd"))
        s["case"] = placing.case_of(s.get("title"), s.get("cwd"))  # 案件名（同じ仕事のセッションをまとめる）
        # 作業名（何の作業か）。動いている間は、直近の指示も付ける（ツール名だけでは何をしているか分からないため）
        t = topics.get(s["session_id"])
        s["topic"] = t["topic"] if t else None
        if c and c["kind"] == "running":
            s["prompt"] = (recent_prompts(con, s["session_id"], 1) or [None])[0]
        if c and needs_topic(con, s, t):
            missing.append((s.get("prompt_at") or 0, s["session_id"]))
        cases[s["session_id"]] = s["case"] or ""
        s.pop("transcript_path", None)
        s.pop("first_prompt", None)
        if c and c["lane"] == "done" and s.get("hint") and len(s["hint"]) > HINT_HEAD + 20:
            s["hint"] = s["hint"][:HINT_HEAD].rstrip() + "…"
            s["hint_more"] = True  # 全文は GET /api/sessions/<id>/hint
        # 最後の応答の1行要約（summarize.py）。まだ無いものは need が None で、応答の頭の数行を出す
        if not c or c["kind"] in ("running", "attention"):
            sm, need = None, None
        s["ask"] = sm["ask"] if sm else None
        s["asks"] = json.loads(sm["asks"] or "[]") if sm else []
        s["need"] = need
        s["ask_kind"] = sm["kind"] if sm else None     # question / request / review / report
        s["forced"] = sm["forced"] if sm else None      # 手で直した印
        s["carried"] = bool(c and c["carried"])        # 持ち越し（返事・作業が必要なまま、日をまたいだ）
        if sm and c["kind"] == "idle":
            # 手で「返事・作業が必要」へ移した報告は「確認」と出す
            s["label"] = T("確認") if need == "ask" and sm["kind"] == "report" else summarize.label(sm["kind"], len(s["asks"]))
    topic_material.update(case=cases, missing=sorted(missing, reverse=True))
    tz_offset = datetime.now().astimezone().utcoffset().total_seconds()  # 日時表示用（パネルは UTC で動くことがある）
    try:
        # 自動タスク（アプリのスケジュール実行）：予定と、前回の実行の状態（autotasks.py）
        auto = autotasks.build(now, app_sessions.runs(), {s["session_id"]: s for s in out})
    except Exception as err:
        print(T("自動タスクの一覧を作れませんでした: {err}", err=repr(err)), file=sys.stderr)
        auto = []
    return {"rev": db.rev(con), "now": now, "tz_offset": tz_offset, "dev": DEV, "demo": DEMO, "sessions": out, "tasks": tasks, "autotasks": auto,
            "usage": db.usage_pace(con, now), "fable": db.fable_state(con, now), "pending_summaries": pending_summaries(con, now)}


def pending_summaries(con, now):
    """まだ1行にまとめていない応答と、作業名がまだ無いセッションの数（パネルはこれが 0 でないときだけ引き取りに来る）"""
    return con.execute("SELECT COUNT(*) FROM summaries WHERE state = 'pending' AND tries < ? AND stamp > ?",
                       (summarize.MAX_TRIES, now - summarize.WINDOW)).fetchone()[0] + len(topic_material["missing"])


# 作業名（topic）の材料。配信する中身を作るたびに更新する
# case：案件の名前、missing：作業名を付ける（付け直す）セッションと、その直近の指示の時刻。新しい順
topic_material = {"case": {}, "missing": []}


def shown_prompt(detail):
    """フックの記録（「指示: …」。hook.prompt_of）から、画面に出す指示の文。利用者の指示でないもの
    （サブエージェントの報告で続きが始まった、など）は None。
    2026-12-24 より前の記録は、内部の書式がそのまま入っているので、ここで読み替える（記録は14日で消える）。"""
    head, _, text = (detail or "").partition(": ")
    text = text.strip()
    # 見出しは、記録したときの言葉で入っている（日本語か英語）。どちらでも読めるようにする
    if not text or not head.startswith(("指示", "自動タスク", T("指示"), T("自動タスク"))):
        return None
    if head in ("自動タスク", T("自動タスク")):
        return T("自動タスク") + " " + text
    m = re.match(r'<scheduled-task\b[^>]*\bname="([^"]*)"', text)
    if m:
        return T("自動タスク") + " " + m.group(1)
    if text.startswith(("<agent-message", "<side-sessions-event", "<ci-monitor-event")):
        return None
    text = re.sub(r"<(widget_context_hint|artifact-view-context)\b.*", " ", text, flags=re.S)  # 120字で切れていて、閉じは無い
    text = re.sub(r"</?pasted_content\b[^>]*>|<artifact-content-authored-by-others\s*/>", " ", text)
    return " ".join(text.split()) or None


def recent_prompts(con, sid, n=8, since=0):
    """直近の指示（古い順。頭の120字）。フックの記録から取る。利用者の指示だけ（shown_prompt）。"""
    rows = con.execute("SELECT detail FROM events WHERE session_id = ? AND event = 'UserPromptSubmit' AND ts > ?"
                       " ORDER BY ts DESC LIMIT ?", (sid, since, n * 4 + 8)).fetchall()
    return [p for p in (shown_prompt(r[0]) for r in rows) if p][:n][::-1]


def needs_topic(con, s, t):
    """作業名を付ける（付け直す）か。s＝セッション、t＝topics の行（無ければ None）。"""
    sid, asked = s["session_id"], s.get("prompt_at") or 0
    if s.get("inferred") or sid.startswith("auto-") or not (s.get("hint") or s.get("first_prompt")):
        return False
    if t and t["tries"] >= summarize.MAX_TRIES and (t["claimed_at"] or 0) >= asked:
        return False  # 3回試してだめなら、次の指示が来るまで待つ
    if not t or not t["topic"]:
        return True
    # 付けたあとに、中身のある指示が来ていたら見直す
    return asked > t["ts"] and any(len(p) >= summarize.TOPIC_MIN_PROMPT for p in recent_prompts(con, sid, 8, t["ts"]))


def claim_topic(con, now):
    """作業名を付ける依頼を1件返す。無ければ None。stamp 0 が作業名の印（答えは /summary で受け取る）。"""
    for asked, sid in topic_material["missing"]:
        t = con.execute("SELECT topic, claimed_at FROM topics WHERE session_id = ?", (sid,)).fetchone()
        claimed = (t["claimed_at"] if t else 0) or 0
        if claimed > now - summarize.CLAIM_TIMEOUT and claimed >= asked:
            continue
        prompts = recent_prompts(con, sid)
        row = con.execute("SELECT hint, first_prompt FROM sessions WHERE session_id = ?", (sid,)).fetchone()
        if row is None:
            continue
        # 指示が新しく来たら、試した回数を数え直す
        con.execute("INSERT INTO topics(session_id, ts, claimed_at, tries) VALUES (?, 0, ?, 1)"
                    " ON CONFLICT(session_id) DO UPDATE SET tries = CASE WHEN COALESCE(claimed_at, 0) < ? THEN 1 ELSE tries + 1 END,"
                    " claimed_at = excluded.claimed_at", (sid, now, asked))
        return {"session_id": sid, "stamp": 0, "model": summarize.MODEL, "max_tokens": summarize.TOPIC_MAX_TOKENS,
                "system": summarize.topic_system(),
                "prompt": summarize.topic_prompt(prompts or [row["first_prompt"] or ""], topic_material["case"].get(sid, ""),
                                                 (t and t["topic"]) or "", row["hint"] or "")}
    return None


def save_topic(con, sid, topic):
    # ts は引き取った時刻。聞いている間に来た指示を、見落とさないため
    con.execute("UPDATE topics SET topic = ?, ts = COALESCE(claimed_at, ?), tries = 0 WHERE session_id = ?", (topic, time.time(), sid))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    def parts(self):
        return [p for p in self.path.split("?")[0].split("/") if p]

    def guard(self):
        """入口の確認。通してよければ True。だめなら 403 を返して False。
        - Host がこのボードの名前でないもの（DNS リバインディング）は断る
        - Origin が付いていて、このボードでないもの（ほかのサイトのページ）は断る。Origin の無い要求（パネル・コマンド）は通す
        - 本文つきの書き込みは JSON だけ（ほかのサイトのフォームからは JSON の種類では送れない）"""
        host = (self.headers.get("Host") or "").strip().lower()
        origin = self.headers.get("Origin")
        ctype = (self.headers.get("Content-Type") or "").lower()
        why = None
        if host not in ALLOWED_HOSTS:
            why = "host"
        elif origin is not None and origin.strip().lower() not in ALLOWED_ORIGINS:
            why = "origin"
        elif self.command in ("POST", "PATCH") and int(self.headers.get("Content-Length") or 0) and not ctype.startswith("application/json"):
            why = "type"
        if why is None:
            return True
        hit("refused:" + why)
        # 本文は読み捨ててから断る（読まずに閉じると、Windows では相手に 403 が届く前に接続が切れることがある）
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if 0 < n <= 1 << 20:
            self.rfile.read(n)
        self.close_connection = True
        self.send_json({"error": "forbidden"}, 403)
        return False

    def do_GET(self):
        if not self.guard():
            return
        p = self.parts()
        if not p or BOARD_FILES.match("/".join(p)):
            name = "/".join(p) or "board.html"
            body = board_file(name)
            if body is None:
                return self.send_json({"error": "not found"}, 404)
            if name == "board.html":
                body = lang.page(body)   # 画面の言葉（js/lang.js が <html lang> を見る）
            self.send_response(200)
            self.send_header("Content-Type", BOARD_TYPES[os.path.splitext(name)[1]])
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif p == ["mock"]:
            # 新しい画面の見本（動かない画面案）。検討が終わったら消してよい
            try:
                with open(os.path.join(HERE, "mock", "board-next.html"), "rb") as f:
                    body = f.read()
            except OSError:
                return self.send_json({"error": "not found"}, 404)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        elif p == ["api", "state"]:
            con = db.connect()
            try:
                fp = cached_fingerprint(con)  # 停止の検出と24時間の自動終了もここで回る
                tag = coarse_tag(fp)
                q = parse_qs(urlsplit(self.path).query)
                panel = q.get("view", [""])[0] == "panel"
                if q.get("since", [""])[0] == tag:
                    hit("state?since:panel" if panel else "state?since")
                    self.send_json({"unchanged": True, "tag": tag})
                else:
                    hit("state:panel" if panel else "state")
                    self.send_json(dict(cached_snapshot(con, fp)[3 if panel else 0], tag=tag, now=time.time()))
            finally:
                con.close()
        elif len(p) == 4 and p[:2] == ["api", "sessions"] and p[3] == "hint":
            # 応答の文の全文（「片付いた」側は頭だけ配信しているので、行を開いたときにボードが取りに来る）
            con = db.connect()
            try:
                r = con.execute("SELECT hint FROM sessions WHERE session_id = ?", (p[2],)).fetchone()
                self.send_json({"hint": r["hint"] if r else None})
            finally:
                con.close()
        elif p == ["api", "queue"]:
            con = db.connect()
            try:
                snap = cached_snapshot(con, cached_fingerprint(con))[0]
            finally:
                con.close()
            hit("queue")
            now = time.time()
            text, picked = shortlist.render(snap["sessions"], now, snap.get("tz_offset") or 0, app_sessions.web_links())
            self.send_json({"text": text, "attention": len(picked["attention"]), "asks": len(picked["asks"]), "rest": picked["rest"], "now": now})
        elif p == ["api", "stream"]:
            self.stream()
        elif p == ["api", "debug", "hits"]:
            self.send_json({k: {"count": v[0], "last": datetime.fromtimestamp(v[1]).strftime("%H:%M:%S")} for k, v in hits.items()})
        else:
            self.send_json({"error": "not found"}, 404)

    def stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.close_connection = True
        con = db.connect()
        last, beat, full_at = None, time.time(), 0.0
        try:
            while True:
                fp = cached_fingerprint(con)
                if fp != last:
                    if last is not None and fp[:-1] == last[:-1] and time.time() - full_at < MINOR_FULL_EVERY:
                        # 細かい変化だけ（fp の最後が db.minor）：動いているセッションの「今の作業」だけを送る
                        self.wfile.write(f"event: minor\ndata: {minor_delta(con)}\n\n".encode("utf-8"))
                    else:
                        self.wfile.write(f"data: {cached_snapshot(con, fp)[2]}\n\n".encode("utf-8"))
                        full_at = time.time()
                    self.wfile.flush()
                    last, beat = fp, time.time()
                elif time.time() - beat > 15:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    beat = time.time()
                time.sleep(1)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            con.close()

    def do_POST(self):
        if not self.guard():
            return
        p = self.parts()
        body = self.read_json()
        con = db.connect()
        try:
            if p == ["api", "open-external"]:
                # ボードを、ふだんのブラウザ（既定のブラウザ）で開く。開くのはこのボードの URL だけ
                # （アプリの内蔵ブラウザはアプリの中から動かせないため。外のブラウザなら別の画面に置ける）
                osdep.open_url(f"http://127.0.0.1:{PORT}/")
                self.send_json({"ok": True})
            elif p == ["api", "tasks"]:
                text = str(body.get("text") or "").strip()
                if not text:
                    return self.send_json({"error": "text is required"}, 400)
                cur = con.execute(
                    "INSERT INTO tasks(session_id, text, created_at, important, later, position, model) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (body.get("session_id") or None, text, time.time(),
                     stars_of(body.get("important")), 1 if body.get("later") else 0, db.top_position(con),
                     model_of(body.get("model"))),
                )
                db.bump(con)
                self.send_json({"id": cur.lastrowid})
            elif len(p) == 4 and p[:2] == ["api", "sessions"] and p[3] == "open":
                # 「開く」：Claude のアプリを、そのセッションに切り替える。この PC のサーバーが、アプリのリンク（app_open）を OS に渡す。
                # リンクを画面でそのまま押す形だと、アプリの中のブラウザー欄では何も起きない（2026-12-30 に確かめた）。
                # 開くのは、サーバーが自分で組み立てた claude:// のリンクだけ（画面から番地は受け取らない）
                row = con.execute("SELECT link, app_id FROM app_sessions WHERE session_id = ?", (p[2],)).fetchone()
                link = app_open(row[0] if row else None, (row[1] if row else None) or app_sessions.app_id(p[2]))
                if link and osdep.open_url(link):
                    self.send_json({"ok": True})
                else:
                    self.send_json({"error": "no app link"}, 404)
            elif len(p) == 4 and p[:2] == ["api", "sessions"] and p[3] == "ack":
                # 「確認済み」：完了した応答を見た印。次の指示・次の応答で外れる（hook.py）
                if body.get("acked", True):
                    con.execute("INSERT OR REPLACE INTO acks(session_id, ts) VALUES (?, ?)", (p[2], time.time()))
                else:
                    con.execute("DELETE FROM acks WHERE session_id = ?", (p[2],))
                db.bump(con)
                self.send_json({"ok": True})
            elif p == ["api", "acks"]:
                # まとめて「済み」（日・案件ごと）・その取り消し。1回の変化として配る
                sids = [str(x) for x in (body.get("session_ids") or []) if x][:500]
                now = time.time()
                if body.get("acked", True):
                    con.executemany("INSERT OR REPLACE INTO acks(session_id, ts) VALUES (?, ?)", [(x, now) for x in sids])
                else:
                    con.executemany("DELETE FROM acks WHERE session_id = ?", [(x,) for x in sids])
                db.bump(con)
                self.send_json({"ok": True, "n": len(sids)})
            elif len(p) == 4 and p[:2] == ["api", "sessions"] and p[3] == "star":
                level = max(0, min(3, int(body.get("level", 0))))
                if level:
                    con.execute("INSERT OR REPLACE INTO starred(session_id, ts, level) VALUES (?, ?, ?)",
                                (p[2], time.time(), level))
                else:
                    con.execute("DELETE FROM starred WHERE session_id = ?", (p[2],))
                db.bump(con)
                self.send_json({"ok": True})
            elif p == ["api", "usage"]:
                # パネル（拡張機能）がアプリから読んだ使用量を、1分ごとに送ってくる
                raw = json.dumps(body, ensure_ascii=False, sort_keys=True)
                before, fable = db.usage_pace(con), db.fable_state(con)
                db.kv_set(con, "usage", raw)
                after = db.usage_pace(con)
                keys = ("percent_used", "resets_at", "good_time", "fresh")
                if not before or fable != db.fable_state(con) or any(before.get(k) != after.get(k) for k in keys):
                    db.bump(con)
                self.send_json({"ok": True})
            elif len(p) == 4 and p[:2] == ["api", "sessions"] and p[3] == "app":
                hit("app:" + p[2][:8])
                # 各セッションのパネルが、自分のアプリ側のID（▶ の送り先）を知らせてくる
                app_id = str(body.get("app_id") or "")
                if app_id:
                    row = con.execute("SELECT app_id FROM app_sessions WHERE session_id = ?", (p[2],)).fetchone()
                    con.execute("INSERT OR REPLACE INTO app_sessions(session_id, app_id, link, ts, title, cwd) "
                                "VALUES (?, ?, ?, ?, ?, ?)",
                                (p[2], app_id, body.get("link"), time.time(), body.get("title"), body.get("cwd")))
                    title = str(body.get("title") or "").strip()
                    t_old = con.execute("SELECT title FROM app_titles WHERE app_id = ?", (app_id,)).fetchone()
                    if title and (not t_old or t_old[0] != title):
                        con.execute("INSERT OR REPLACE INTO app_titles(app_id, title, ts) VALUES (?, ?, ?)",
                                    (app_id, title, time.time()))
                        row = None  # 名前が変わったので配信する
                    if not row or row[0] != app_id:
                        db.bump(con)
                self.send_json({"ok": True})
            elif p == ["api", "app-titles"]:
                hit("app-titles")
                # パネルがアプリのセッション一覧から読んだ名前。変わったものだけ書いて、変わったときだけ配信する
                now = time.time()
                old = {r[0]: r[1] for r in con.execute("SELECT app_id, title FROM app_titles")}
                changed = False
                for it in body.get("sessions") or []:
                    app_id, title = str(it.get("app_id") or ""), str(it.get("title") or "").strip()
                    if app_id and title and old.get(app_id) != title:
                        con.execute("INSERT OR REPLACE INTO app_titles(app_id, title, ts) VALUES (?, ?, ?)", (app_id, title, now))
                        changed = True
                if changed:
                    db.bump(con)
                self.send_json({"ok": True, "changed": changed})
            elif p == ["api", "usage", "claim"]:
                hit("usage/claim")
                with usage_claim["lock"]:
                    go = time.time() - usage_claim["at"] > 55
                    if go:
                        usage_claim["at"] = time.time()
                self.send_json({"go": go})
            elif p == ["api", "summaries", "claim"]:
                # 応答の1行要約を1件引き取る。複数のパネルが同時に来ても、1件を2つに渡さない
                now = time.time()
                con.execute("BEGIN IMMEDIATE")
                try:
                    r = con.execute(
                        "SELECT session_id, stamp, text FROM summaries WHERE state = 'pending' AND tries < ? AND stamp > ?"
                        " AND (claimed_at IS NULL OR claimed_at < ?) ORDER BY stamp DESC LIMIT 1",
                        (summarize.MAX_TRIES, now - summarize.WINDOW, now - summarize.CLAIM_TIMEOUT)).fetchone()
                    if r:
                        con.execute("UPDATE summaries SET claimed_at = ?, tries = tries + 1 WHERE session_id = ?",
                                    (now, r["session_id"]))
                    item = None if r else claim_topic(con, now)  # 要約が無いときは、作業名を付けるものを1件
                    con.execute("COMMIT")
                except Exception:
                    con.execute("ROLLBACK")
                    raise
                if r:
                    item = {"session_id": r["session_id"], "stamp": r["stamp"], "model": summarize.MODEL,
                            "max_tokens": summarize.MAX_TOKENS, "system": summarize.system(),
                            "prompt": summarize.prompt_for(r["text"])}
                self.send_json({"item": item})
            elif len(p) == 4 and p[:2] == ["api", "sessions"] and p[3] == "need":
                # 分け方を手で直す：{need: "ask"}＝返事・作業が必要へ、{need: "read"}＝読むだけへ、{need: null}＝自動に戻す
                v = body.get("need")
                con.execute("UPDATE summaries SET forced = ? WHERE session_id = ?", (v if v in ("ask", "read") else None, p[2]))
                db.bump(con)
                self.send_json({"ok": True})
            elif len(p) == 4 and p[:2] == ["api", "sessions"] and p[3] == "summary":
                # パネルが返したモデルの答えを読み取って保存する。応答が次のものに替わっていたら捨てる
                now = time.time()
                if not body.get("stamp"):  # 作業名の依頼（claim_topic）の答え
                    topic = summarize.parse_topic(body.get("reply"))
                    if topic:
                        save_topic(con, p[2], topic)
                        db.bump(con)
                    return self.send_json({"ok": bool(topic)})
                row = con.execute("SELECT stamp, tries FROM summaries WHERE session_id = ? AND state = 'pending'",
                                  (p[2],)).fetchone()
                if row is None or abs(row["stamp"] - float(body.get("stamp") or 0)) > 0.001:
                    return self.send_json({"ok": False, "error": "stale"})
                got = summarize.parse(body.get("reply"))
                if got:
                    con.execute("UPDATE summaries SET state = 'done', kind = ?, ask = ?, asks = ?, done_at = ?, error = NULL"
                                " WHERE session_id = ?",
                                (got["kind"], got["ask"], json.dumps(got["asks"], ensure_ascii=False), now, p[2]))
                    db.bump(con)
                else:
                    err = str(body.get("error") or T("答えを読み取れませんでした"))[:200]
                    state = "error" if row["tries"] >= summarize.MAX_TRIES else "pending"
                    con.execute("UPDATE summaries SET state = ?, claimed_at = NULL, error = ? WHERE session_id = ?",
                                (state, err, p[2]))
                self.send_json({"ok": bool(got)})
            elif p == ["api", "sends", "claim"]:
                # ▶ で「送る」と頼まれたタスクを、パネルが1件ずつ引き取って送る（二重に送らないよう、引き取った印を付ける）
                now = time.time()
                changed = False
                con.execute("BEGIN IMMEDIATE")  # 複数のセッションのパネルが同時に引き取っても、1件を2回渡さない
                # 引き取ったまま2分たったもの：送れたか分からないので、そう表示する
                n = con.execute("UPDATE tasks SET send_state = 'error', send_error = ? "
                                "WHERE send_state = 'sending' AND sent_at < ?", (T("送れたか確認できませんでした"), now - 120)).rowcount
                changed = changed or n > 0
                out = []
                for t in con.execute("SELECT id, session_id, text FROM tasks WHERE send_state = 'requested' AND done = 0").fetchall():
                    row = con.execute("SELECT app_id FROM app_sessions WHERE session_id = ?", (t["session_id"],)).fetchone() \
                        if t["session_id"] else None
                    if not row and t["session_id"] and app_sessions.app_id(t["session_id"]):
                        row = (app_sessions.app_id(t["session_id"]),)  # パネルが知らせていなくても、アプリのファイルから分かる
                    if not row:
                        con.execute("UPDATE tasks SET send_state = 'error', send_error = ?, sent_at = ? WHERE id = ?",
                                    (T("送り先のセッションが分かりません（そのセッションを一度開くと送れるようになります）"), now, t["id"]))
                    else:
                        con.execute("UPDATE tasks SET send_state = 'sending', send_error = NULL, sent_at = ? WHERE id = ?", (now, t["id"]))
                        out.append({"task_id": t["id"], "app_id": row[0], "session_id": t["session_id"], "text": t["text"]})
                    changed = True
                if changed:
                    db.bump(con)
                con.execute("COMMIT")
                self.send_json({"sends": out})
            elif len(p) == 4 and p[:2] == ["api", "tasks"] and p[3] == "sent":
                ok = bool(body.get("ok"))
                con.execute("UPDATE tasks SET send_state = ?, send_error = ?, sent_at = ? WHERE id = ?",
                            ("sent" if ok else "error", None if ok else str(body.get("error") or T("送れませんでした"))[:300],
                             time.time(), p[2]))
                if ok:
                    # 送った指示は、そのセッションの仕事になった。タスクとしては済みにする（結果は、そのセッションの応答として
                    # 「あなたの番」に出る）。未完了のまま残すと、セッションが「やり残し」に見え続ける
                    con.execute("UPDATE tasks SET done = 1, done_at = ? WHERE id = ? AND done = 0", (time.time(), p[2]))
                db.bump(con)
                self.send_json({"ok": True})
            elif len(p) == 4 and p[:2] == ["api", "sessions"] and p[3] == "hide":
                if body.get("hidden", True):
                    con.execute("INSERT OR REPLACE INTO hidden_sessions VALUES (?, ?)", (p[2], time.time()))
                else:
                    con.execute("DELETE FROM hidden_sessions WHERE session_id = ?", (p[2],))
                db.bump(con)
                self.send_json({"ok": True})
            else:
                self.send_json({"error": "not found"}, 404)
        finally:
            con.close()

    def do_PATCH(self):
        if not self.guard():
            return
        p = self.parts()
        if len(p) != 3 or p[:2] != ["api", "tasks"]:
            return self.send_json({"error": "not found"}, 404)
        body = self.read_json()
        con = db.connect()
        try:
            if "done" in body:
                done = 1 if body["done"] else 0
                con.execute(
                    "UPDATE tasks SET done = ?, done_at = ?, dropped = ? WHERE id = ?",
                    (done, time.time() if done else None, 1 if done and body.get("dropped") else 0, p[2]),
                )
            if body.get("day"):
                # 日付を付ける：文の先頭に書く（日付は文から読む決まり。db.task_day）。先の日付なら、その日まで「あとで」に置く
                row = con.execute("SELECT text, created_at, session_id FROM tasks WHERE id = ?", (p[2],)).fetchone()
                try:
                    text = row and db.with_day(row["text"], str(body["day"]), row["created_at"])
                except ValueError:
                    text = None
                if not text:
                    return self.send_json({"error": T("その日付は付けられません")}, 400)
                con.execute("UPDATE tasks SET text = ? WHERE id = ?", (text, p[2]))
                db.forget_day(con, int(p[2]))
                if not row["session_id"]:
                    ahead = str(body["day"]) > time.strftime("%Y-%m-%d")
                    con.execute("UPDATE tasks SET later = ? WHERE id = ?", (1 if ahead else 0, p[2]))
            if "text" in body and str(body["text"]).strip():
                con.execute("UPDATE tasks SET text = ? WHERE id = ?", (str(body["text"]).strip(), p[2]))
            if "important" in body:
                con.execute("UPDATE tasks SET important = ? WHERE id = ?", (stars_of(body["important"]), p[2]))
            if "later" in body:
                con.execute("UPDATE tasks SET later = ? WHERE id = ?", (1 if body["later"] else 0, p[2]))
                if body["later"]:
                    db.mark_promoted(con, int(p[2]))
            if "session_id" in body:
                con.execute("UPDATE tasks SET session_id = ? WHERE id = ?", (body["session_id"] or None, p[2]))
            if "spare" in body:
                con.execute("UPDATE tasks SET spare = ? WHERE id = ?", (1 if body["spare"] else 0, p[2]))
                if body["spare"]:
                    con.execute("UPDATE tasks SET model = NULL WHERE id = ?", (p[2],))
            if "model" in body:
                # Fable 待ち。⚡（今のモデルの余りで送る）とは両立しないので、付けたら ⚡ を外す（逆も同じ）
                model = model_of(body["model"])
                con.execute("UPDATE tasks SET model = ? WHERE id = ?", (model, p[2]))
                if model:
                    con.execute("UPDATE tasks SET spare = 0 WHERE id = ?", (p[2],))
            if "send" in body:
                # ▶：送る依頼（パネルが引き取って送る）。false で依頼を取り消す／送った印を外す
                if body["send"]:
                    con.execute("UPDATE tasks SET send_state = 'requested', send_error = NULL, sent_at = ? WHERE id = ?",
                                (time.time(), p[2]))
                else:
                    con.execute("UPDATE tasks SET send_state = NULL, send_error = NULL, sent_at = NULL WHERE id = ? "
                                "AND send_state != 'sending'", (p[2],))
            if "position" in body:
                # 並び替え：画面が前後のタスクの間の値を計算して送ってくる
                con.execute("UPDATE tasks SET position = ? WHERE id = ?", (float(body["position"]), p[2]))
            if any(k in body for k in ("text", "important", "later", "session_id", "model", "position", "day")):
                con.execute("UPDATE tasks SET touched_at = ? WHERE id = ?", (time.time(), p[2]))
            if body.get("keep") in triage.RANK:
                # 整理タブで決めた：しばらく聞かない。keep はそのときの理由（より急ぐ理由ができたら、また出す）
                con.execute("UPDATE tasks SET kept_at = ?, kept_kind = ? WHERE id = ?", (time.time(), body["keep"], p[2]))
            if isinstance(body.get("restore"), dict):
                # 整理タブの「元に戻す」：押す前の値に戻す
                back = {k: v for k, v in body["restore"].items() if k in RESTORE}
                if back:
                    con.execute(f"UPDATE tasks SET {', '.join(k + ' = ?' for k in back)} WHERE id = ?", (*back.values(), p[2]))
            db.bump(con)
            self.send_json({"ok": True})
        finally:
            con.close()

    def do_DELETE(self):
        if not self.guard():
            return
        p = self.parts()
        if len(p) != 3 or p[:2] != ["api", "tasks"]:
            return self.send_json({"error": "not found"}, 404)
        con = db.connect()
        try:
            con.execute("DELETE FROM tasks WHERE id = ?", (p[2],))
            db.bump(con)
            self.send_json({"ok": True})
        finally:
            con.close()


class QuietServer(ThreadingHTTPServer):
    """ブラウザやパネルが途中で接続を切ったときのエラーは、ログに書かない（server.log の中身がほぼこれだけで 5MB になっていた）。"""

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            return
        super().handle_error(request, client_address)

    def server_bind(self):
        """標準の HTTPServer.server_bind は、ここで socket.getfqdn(host) を呼ぶ（127.0.0.1 の名前を DNS に問い合わせる）。
        その名前は使っていない。macOS では、この問い合わせが「ローカルネットワーク」の許可の表示を出し、押されるまで
        待ち受けが始まらなかった（2026-12-29、実機）。問い合わせをやめ、名前はアドレスのままにする。"""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def main():
    if sys.stdout:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    con = db.connect()
    try:
        db.maintain(con, vacuum=True)  # 古い履歴を消し、空いた分をファイルから返す
        if not DEV:
            db.backup(con)  # 1日1回の写し（タスクは、この DB にしか無い）
    except Exception as err:
        print(T("掃除に失敗しました: {err}", err=repr(err)), file=sys.stderr)
    con.close()
    # Windows では SO_REUSEADDR があると同じポートに二重に起動できてしまい、古いサーバーが応答し続ける
    ThreadingHTTPServer.allow_reuse_address = not osdep.WINDOWS
    try:
        server = QuietServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print(T("ポート {port} は使用中です（すでに起動している可能性があります）。", port=PORT), file=sys.stderr)
        return
    server.daemon_threads = True
    try:
        with open(PID_PATH, "w", encoding="ascii") as f:
            f.write(str(os.getpid()))
    except OSError:
        pass

    def title_of(row):
        info = transcripts.get(row["transcript_path"])
        name = app_sessions.titles().get(row["session_id"]) or info.get("custom") or info.get("ai") or row["first_prompt"]
        name = name or os.path.basename((row["cwd"] or "").rstrip("\\/")) or row["session_id"][:8]
        # 同じ名前のセッションが多いので、通知にも作業名を添える
        con = db.connect()
        try:
            t = con.execute("SELECT topic FROM topics WHERE session_id = ?", (row["session_id"],)).fetchone()
        finally:
            con.close()
        return f"{name[:30]}｜{t['topic']}" if t and t["topic"] else name[:60]

    def before_tick(con):
        # ボードを誰も開いていなくても、停止の検出と24時間の自動終了を回す
        check_stopped(con)
        check_background(con)
        sweep_stale(con)

    if not DEV:  # 試し用のボードからは、通知を出さない（本物と二重になる）
        notifier.Notifier(title_of, before_tick, lambda now: autotasks.missed(now, app_sessions.runs())).start()
        remote_push.start()  # 設定があるときだけ、写しを Cloudflare に送る（README「Cloudflare に置く」）
    print(T("セッションボード: {url}", url=f"http://127.0.0.1:{PORT}/"), flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
