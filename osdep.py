"""OS ごとに違うところを、この1か所に集める（Windows・macOS・Linux）。

ほかのファイルは、os.name や sys.platform を自分で見ない。ここの関数を呼ぶ。
  - アプリ（Claude のデスクトップアプリ）がセッションの情報を置くフォルダ
  - ブラウザで開く・裏でプログラムを起動する
  - ポートで待ち受けているプロセスを調べる
  - 通知（Windows は notify.py のアイコン。macOS・Linux は OS のコマンド）
どの関数も、失敗しても例外を出さない（ボードの本体を止めないため）。
"""
import glob
import os
import shutil
import subprocess
import sys

WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"
NO_WINDOW = 0x08000000 if WINDOWS else 0   # 子プロセスの黒い窓を出さない（Windows だけ）


# ---- アプリのデータの置き場 ----
def app_data_roots(platform=None, env=None, home=None):
    """アプリがデータを置くフォルダの候補（glob の形）。この下の claude-code-sessions を読む。
    環境変数 SESSION_BOARD_APP_DATA があれば、それだけを使う（区切りは os.pathsep）。
      Windows : %LOCALAPPDATA%\\Claude-Data\\*（ストア版）と %APPDATA%\\Claude（インストーラー版）
      macOS   : ~/Library/Application Support/Claude
      Linux   : $XDG_CONFIG_HOME/Claude（無ければ ~/.config/Claude）"""
    platform = platform or ("win32" if WINDOWS else sys.platform)
    env = os.environ if env is None else env
    home = home or os.path.expanduser("~")
    given = env.get("SESSION_BOARD_APP_DATA")
    if given:
        return [p for p in given.split(os.pathsep) if p]
    if platform == "win32":
        roots = []
        if env.get("LOCALAPPDATA"):
            roots.append(os.path.join(env["LOCALAPPDATA"], "Claude-Data", "*"))
        if env.get("APPDATA"):
            roots.append(os.path.join(env["APPDATA"], "Claude"))
        return roots
    if platform == "darwin":
        return [os.path.join(home, "Library", "Application Support", "Claude")]
    return [os.path.join(env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "Claude")]


def app_files(name, roots=None):
    """アプリのセッションごとのフォルダにある name（glob の形。例 local_*.json）を、全部の候補から集める。"""
    seen, out = set(), []
    for root in (app_data_roots() if roots is None else roots):
        for p in glob.glob(os.path.join(root, "claude-code-sessions", "*", "*", name)):
            if p not in seen:
                seen.add(p)
                out.append(p)
    return out


def app_started(roots=None):
    """アプリが起動した時刻（データのフォルダの lockfile の更新日時。いちばん新しいもの）。分からなければ None。
    アプリを閉じると、セッションを動かしている処理も全部止まる。これより前から音沙汰のないセッションは、動いていない。"""
    best = None
    for root in (app_data_roots() if roots is None else roots):
        for p in glob.glob(os.path.join(root, "lockfile")):
            try:
                m = os.path.getmtime(p)
            except OSError:
                continue
            best = m if best is None else max(best, m)
    return best


# ---- OS の表示の言葉 ----
def ui_lang(platform=None, env=None, home=None):
    """OS の表示の言葉（"ja-JP"・"en-US" など）。分からなければ ""。lang.py が、ボードの言葉を決めるのに使う。
      Windows : 利用者の表示言語（GetUserDefaultUILanguage）
      macOS   : 「言語と地域」の優先する言語の先頭（~/Library/Preferences/.GlobalPreferences.plist の AppleLanguages）。
                アプリから起動したプログラムには LANG が渡らないことがあるので、環境変数より先に見る
      Linux   : LC_ALL → LC_MESSAGES → LANG"""
    platform = platform or ("win32" if WINDOWS else sys.platform)
    env = os.environ if env is None else env
    try:
        if platform == "win32":
            import ctypes
            import locale
            return locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "").replace("_", "-")
        if platform == "darwin":
            import plistlib
            home = home or os.path.expanduser("~")
            with open(os.path.join(home, "Library", "Preferences", ".GlobalPreferences.plist"), "rb") as f:
                langs = plistlib.load(f).get("AppleLanguages") or []
            if langs:
                return str(langs[0])
    except Exception:
        pass
    for k in ("LC_ALL", "LC_MESSAGES", "LANG"):
        v = env.get(k) or ""
        if v and v not in ("C", "POSIX") and not v.startswith("C."):
            return v.split(".")[0].replace("_", "-")
    return ""


# ---- 開く・起動する ----
def open_command(url, platform=None, which=shutil.which):
    """URL を OS に渡して開くコマンド。None のときは、Python の標準の開き方（Windows は os.startfile、ほかは webbrowser）を使う。
    - macOS は /usr/bin/open：claude:// のリンクは Claude のアプリへ、http はふだんのブラウザへ行く
      （webbrowser.open は、claude:// もふだんのブラウザーに渡してしまい、アプリが切り替わらなかった。Mac で確認、2026-12-30）
    - Linux は、http でないリンクを xdg-open に渡す（あるときだけ）"""
    platform = platform or sys.platform
    if platform == "darwin":
        return ["/usr/bin/open", url]
    if platform.startswith("linux") and not url.lower().startswith(("http://", "https://")) and which("xdg-open"):
        return ["xdg-open", url]
    return None


def open_url(url):
    """OS に渡して開く：ボードの URL は、ふだんのブラウザで。claude:// のリンクは、Claude のアプリで（そのセッションに切り替わる）。
    開けたら True（コマンドで開いたときは、終了コードが 0 のときだけ）。"""
    try:
        cmd = open_command(url)
        if cmd:
            return subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=15).returncode == 0   # noqa: S603（開くのは、呼ぶ側が決めたものだけ。下も同じ）
        if WINDOWS:
            os.startfile(url)  # noqa: S606（開くのは、呼ぶ側が決めたもの：ボードの URL と、サーバーが組み立てたアプリのリンクだけ）
        else:
            import webbrowser
            webbrowser.open(url)
        return True
    except Exception:
        return False


def background_python(exe=None):
    """裏で動かすときの Python。Windows は、窓の出ない pythonw.exe があればそれを使う。"""
    exe = exe or sys.executable
    if WINDOWS:
        w = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(w):
            return w
    return exe


def spawn_detached(args, log):
    """呼んだ側が終わっても動き続ける形で起動する。出力は log（開いたファイル）へ。"""
    kw = dict(stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True)
    if WINDOWS:
        detached = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        try:
            return subprocess.Popen(args, creationflags=detached | 0x01000000, **kw)  # + CREATE_BREAKAWAY_FROM_JOB
        except OSError:
            return subprocess.Popen(args, creationflags=detached, **kw)
    return subprocess.Popen(args, start_new_session=True, **kw)


# ---- ポートとプロセス ----
def parse_netstat(out, port):
    """Windows の `netstat -ano -p tcp` から、127.0.0.1:port で待ち受けているプロセスの番号。"""
    for line in out.splitlines():
        p = line.split()
        if len(p) >= 5 and p[1] == f"127.0.0.1:{port}" and p[3].upper() == "LISTENING" and p[4].isdigit():
            return int(p[4])
    return None


def parse_lsof(out):
    """`lsof -t` の出力（1行に1つの番号）から、最初の番号。"""
    for line in out.split():
        if line.isdigit():
            return int(line)
    return None


def _run(args):
    try:
        return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=10,
                              creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def pid_listening(port):
    """port で待ち受けているプロセスの番号。分からなければ None。"""
    if WINDOWS:
        return parse_netstat(_run(["netstat", "-ano", "-p", "tcp"]), port)
    return parse_lsof(_run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"]))


def is_python_name(name):
    """プロセスの名前が python か（python.exe・pythonw.exe・python3.12・macOS の Python）。"""
    return os.path.basename(name.strip().strip('"')).lower().startswith("python")


def is_python(pid):
    if WINDOWS:
        out = _run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"])
        return is_python_name(out.split(",")[0]) if out.strip() else False
    return is_python_name(_run(["ps", "-p", str(pid), "-o", "comm="]))


# ---- 通知（Windows 以外） ----
def notify_command(title, body, platform=None, which=shutil.which):
    """通知を出すコマンド。出せない環境は None。文は引数で渡す（命令の文字列に埋め込まない）。"""
    platform = platform or sys.platform
    if platform == "darwin":
        return ["osascript", "-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
                "-e", "end run", title, body]
    if platform.startswith("linux") and which("notify-send"):
        return ["notify-send", "--", title, body]
    return None


def notify(title, body):
    """macOS・Linux で通知を1件出す。出せたら True。"""
    cmd = notify_command(title, body)
    if not cmd:
        return False
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False
