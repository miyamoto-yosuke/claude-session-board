"""コミットの前に動かす検査。1つでもだめなら終了コード 1（git の pre-commit から呼ぶと、コミットが止まる）。

  python check.py            ぜんぶ確かめる
  python check.py --install  git のコミット前に自動で動くようにする（.git/hooks/pre-commit を書く）

確かめること：
  1. Python の文法（このフォルダと tests/・snapshot/ の *.py）
  2. ボードのスクリプト（board.html が読み込む js/*.js と、じかに書いたもの）の文法（node --check）。
     1つずつと、つなげたものの両方（ファイルをまたいだ名前の重なりで、画面が真っ白になるのを止める）
  3. ボードの部品：board.html が指す CSS・JS が、サーバーの出せる名前で、git に入っているか
  4. 画面のテスト（tests/board_test.js。node で動かす）
  5. 写しのスクリプト（snapshot/src/*.js）の文法。1つずつと、写しのページが読み込む順にボードのスクリプトとつなげたもの
  6. テスト（tests/test_*.py。本物の board.db には触らない）
"""
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def python_files():
    out = []
    for d in (HERE, os.path.join(HERE, "tests"), os.path.join(HERE, "snapshot")):
        if os.path.isdir(d):
            out += [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".py")]
    return out


def check_python():
    bad = []
    with tempfile.TemporaryDirectory() as tmp:
        for p in python_files():
            try:
                py_compile.compile(p, cfile=os.path.join(tmp, "x.pyc"), doraise=True)
            except py_compile.PyCompileError as err:
                bad.append(f"{os.path.relpath(p, HERE)}: {err.msg.strip()}")
    return bad


def node_command():
    """node の呼び方。PATH に無ければ mise 経由。どちらも無ければ None"""
    if shutil.which("node"):
        return ["node"]
    if shutil.which("mise"):
        return ["mise", "exec", "--", "node"]
    return None


def board_parts(html):
    """board.html が読み込むスクリプトを、読み込む順に → [(名前, 中身, 行のずれ)]。
    src 付きはそのファイル（無ければ中身は None）。じかに書いたものは、行番号が board.html の行と合うように、ずれを持つ"""
    out = []
    for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I):
        src = re.search(r'\bsrc="([^"]+)"', m.group(1))
        if not src:
            out.append(("board.html", m.group(2), html.count("\n", 0, m.start(2))))
            continue
        try:
            with open(os.path.join(HERE, *src.group(1).split("/")), encoding="utf-8") as f:
                out.append((src.group(1), f.read(), 0))
        except OSError:
            out.append((src.group(1), None, 0))
    return out


def node_check(node, tmp, src):
    """文法の誤り → (行, 文)。無ければ None"""
    path = os.path.join(tmp, "board-check.js")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(src)
    r = subprocess.run(node + ["--check", path], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=NO_WINDOW)
    if r.returncode == 0:
        return None
    msg = [ln for ln in (r.stderr or r.stdout).splitlines() if ln.strip()]
    where = re.search(r":(\d+)\s*$", msg[0]) if msg else None
    err = next((ln for ln in msg if "Error" in ln), msg[-1] if msg else "文法の誤り")
    return (int(where.group(1)) if where else 0, err.strip())


def check_board_js():
    node = node_command()
    if not node:
        return None  # 確かめられない
    with open(os.path.join(HERE, "board.html"), encoding="utf-8") as f:
        parts = board_parts(f.read())
    bad = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, src, off in parts:
            if src is None:
                bad.append(f"{name}: ファイルがありません")
                continue
            e = node_check(node, tmp, src)
            if e:
                bad.append(f"{name}{f' {e[0] + off}行目' if e[0] else ''}: {e[1]}")
        if not bad:
            # ブラウザでは、どのスクリプトも同じ名前の置き場に入る。つなげて確かめると、ファイルをまたいだ名前の重なりが分かる
            # （重なると、あとのファイルが丸ごと動かず、画面が真っ白になる）
            joined, starts = "", []
            for name, src, off in parts:
                starts.append((joined.count("\n"), name, off))
                joined += src if src.endswith("\n") else src + "\n"
            e = node_check(node, tmp, joined)
            if e:
                at, name, off = next(x for x in reversed(starts) if x[0] < max(e[0], 1))
                bad.append(f"{name}{f' {e[0] - at + off}行目' if e[0] else ''}: {e[1]}（ほかのファイルと名前が重なっていないか）")
    return bad


BOARD_PART = re.compile(r"^(board\.css|js/[a-z]+\.js)$")  # server.py の BOARD_FILES と同じ決まり


def check_board_files():
    """board.html が指す部品（CSS・JS）が、サーバーの出せる名前で、git に入っているか。
    本物のボードはコミット済みのものしか出さないので、git に入れ忘れたファイルは、動いているボードでは読み込めない"""
    with open(os.path.join(HERE, "board.html"), encoding="utf-8") as f:
        html = f.read()
    names = re.findall(r'<script\b[^>]*\bsrc="([^"]+)"', html) + re.findall(r'<link\b[^>]*\bhref="([^"]+)"', html)
    bad = []
    for n in names:
        if not BOARD_PART.match(n):
            bad.append(f"{n}: サーバーが出さない名前です（board.css か js/<英小文字>.js）")
        elif not os.path.isfile(os.path.join(HERE, *n.split("/"))):
            bad.append(f"{n}: ファイルがありません")
    if bad or not names or not os.path.isdir(os.path.join(HERE, ".git")):
        return bad
    try:
        r = subprocess.run(["git", "-C", HERE, "ls-files", "--"] + names, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=20, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return bad
    if r.returncode == 0:
        known = set(r.stdout.split())
        bad += [f"{n}: git に入っていません（git add {n} をしてから）" for n in names if n not in known]
    return bad


def check_board_tests():
    """画面の関数のテスト（tests/board_test.js）。node が無ければ確かめられない"""
    node = node_command()
    path = os.path.join(HERE, "tests", "board_test.js")
    if not os.path.isfile(path):
        return []
    if not node:
        return None
    r = subprocess.run(node + [path], cwd=HERE, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=NO_WINDOW)
    if r.returncode == 0:
        return []
    return [ln for ln in (r.stdout + r.stderr).strip().splitlines()[-30:]]


def check_snapshot_js():
    """写し（snapshot/）のスクリプト。写しのページは、snapshot.js → ボードのスクリプト → readonly.js の順に読み込む。
    つなげて確かめると、ボードの側に同じ名前が足されたとき（写しが真っ白になる）に分かる"""
    d = os.path.join(HERE, "snapshot", "src")
    if not os.path.isdir(d):
        return []
    node = node_command()
    if not node:
        return None
    own = {}
    for name in ("snapshot.js", "connector.js", "readonly.js"):
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                own[name] = f.read()
        except OSError:
            return [f"snapshot/src/{name}: ファイルがありません"]
    with open(os.path.join(HERE, "board.html"), encoding="utf-8") as f:
        board = [src for name, src, off in board_parts(f.read()) if name != "board.html" and src is not None]
    bad = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, src in own.items():
            e = node_check(node, tmp, src)
            if e:
                bad.append(f"snapshot/src/{name}{f' {e[0]}行目' if e[0] else ''}: {e[1]}")
        if not bad:
            for first in ("snapshot.js", "connector.js"):   # 写しのページと、コネクターから読むページ
                e = node_check(node, tmp, "\n".join([own[first]] + board + [own["readonly.js"]]))
                if e:
                    bad.append(f"つなげたもの（{first}）: {e[1]}（ボードのスクリプトと名前が重なっていないか）")
    return bad


def check_tests():
    """テストは別のプロセスで動かす（本物の board.db に触らないよう、置き場所を一時フォルダに向ける）"""
    if not os.path.isdir(os.path.join(HERE, "tests")):
        return []
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, SESSION_BOARD_DIR=tmp, SESSION_BOARD_DEV="1", PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "-X", "utf8", "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                           cwd=HERE, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           creationflags=NO_WINDOW)
    if r.returncode == 0:
        return []
    tail = (r.stderr or r.stdout).strip().splitlines()
    return ["テストが通りません:"] + ["  " + ln for ln in tail[-25:]]


def install():
    """git のコミット前に、この検査を動かす。python は、このスクリプトを動かしたものを使う"""
    hooks = os.path.join(HERE, ".git", "hooks")
    if not os.path.isdir(hooks):
        print("ここは git の管理下ではありません。")
        return 1
    py = sys.executable.replace("\\", "/")
    path = os.path.join(hooks, "pre-commit")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("#!/bin/sh\n# セッションボード：コミットの前に検査する（check.py --install が書いた）\n"
                f'exec "{py}" -X utf8 "$(git rev-parse --show-toplevel)/check.py"\n')
    try:
        os.chmod(path, 0o755)
    except OSError:
        pass
    print("コミットの前に check.py が動くようにしました:", path)
    return 0


def main():
    if sys.stdout:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if "--install" in sys.argv:
        return install()
    failed = False
    for name, result in (("Python の文法", check_python()), ("ボードのスクリプト", check_board_js()),
                         ("ボードの部品", check_board_files()), ("画面のテスト", check_board_tests()), ("写しのスクリプト", check_snapshot_js()), ("テスト", check_tests())):
        if result is None:
            print(f"？ {name}: node が見つからないので、確かめていません")
        elif result:
            failed = True
            print(f"× {name}")
            for line in result:
                print("   " + line)
        else:
            print(f"○ {name}")
    if failed:
        print("\n検査が通らないので、コミットを止めました。直してから、もう一度コミットしてください。")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
