"""OS ごとの違い（osdep.py）。この PC が Windows でも、macOS・Linux の分岐を確かめられるように、
OS の名前と環境を引数で渡して調べる。"""
import os
import tempfile
import unittest

import osdep


class AppData(unittest.TestCase):
    def test_windows_は_ストア版とインストーラー版の両方を見る(self):
        env = {"LOCALAPPDATA": r"C:\Users\u\AppData\Local", "APPDATA": r"C:\Users\u\AppData\Roaming"}
        roots = osdep.app_data_roots("win32", env, r"C:\Users\u")
        self.assertEqual(roots, [os.path.join(env["LOCALAPPDATA"], "Claude-Data", "*"), os.path.join(env["APPDATA"], "Claude")])

    def test_macos(self):
        self.assertEqual(osdep.app_data_roots("darwin", {}, "/Users/u"),
                         [os.path.join("/Users/u", "Library", "Application Support", "Claude")])

    def test_linux_は_XDG_CONFIG_HOME_を先に見る(self):
        self.assertEqual(osdep.app_data_roots("linux", {}, "/home/u"), [os.path.join("/home/u", ".config", "Claude")])
        self.assertEqual(osdep.app_data_roots("linux", {"XDG_CONFIG_HOME": "/x"}, "/home/u"), [os.path.join("/x", "Claude")])

    def test_環境変数があれば_それだけを使う(self):
        env = {"SESSION_BOARD_APP_DATA": os.pathsep.join(["/a", "/b"]), "LOCALAPPDATA": "/l"}
        for platform in ("win32", "darwin", "linux"):
            self.assertEqual(osdep.app_data_roots(platform, env, "/home/u"), ["/a", "/b"])

    def test_app_started_は_lockfile_の更新日時(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(osdep.app_started([d]))
            p = os.path.join(d, "lockfile")
            open(p, "w").close()
            os.utime(p, (1000, 1000))
            self.assertEqual(osdep.app_started([d, os.path.join(d, "none")]), 1000)

    def test_app_files_は_候補のフォルダから集め_重ねない(self):
        with tempfile.TemporaryDirectory() as d:
            for root, name in (("one", "local_a.json"), ("two", "local_b.json"), ("two", "scheduled-tasks.json")):
                folder = os.path.join(d, root, "claude-code-sessions", "acct", "org")
                os.makedirs(folder, exist_ok=True)
                open(os.path.join(folder, name), "w").close()
            roots = [os.path.join(d, "one"), os.path.join(d, "*"), os.path.join(d, "none")]
            got = sorted(os.path.basename(p) for p in osdep.app_files("local_*.json", roots))
            self.assertEqual(got, ["local_a.json", "local_b.json"])
            self.assertEqual(len(osdep.app_files("scheduled-tasks.json", roots)), 1)


class Processes(unittest.TestCase):
    def test_netstat_から_待ち受けの番号を読む(self):
        out = ("  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1234\n"
               "  TCP    127.0.0.1:4777         0.0.0.0:0              LISTENING       53288\n"
               "  TCP    127.0.0.1:4777         127.0.0.1:50000        ESTABLISHED     53288\n")
        self.assertEqual(osdep.parse_netstat(out, 4777), 53288)
        self.assertIsNone(osdep.parse_netstat(out, 4778))

    def test_lsof_から_番号を読む(self):
        self.assertEqual(osdep.parse_lsof("812\n"), 812)
        self.assertEqual(osdep.parse_lsof("812\n813\n"), 812)
        self.assertIsNone(osdep.parse_lsof(""))

    def test_python_の名前(self):
        for name in ('"pythonw.exe"', "python.exe", "/usr/bin/python3", "python3.12\n",
                     "/Library/Frameworks/Python.framework/Versions/3.12/Resources/Python.app/Contents/MacOS/Python"):
            self.assertTrue(osdep.is_python_name(name), name)
        for name in ("node", "", "INFO: No tasks are running", "/usr/bin/ruby"):
            self.assertFalse(osdep.is_python_name(name), name)


class OpenUrl(unittest.TestCase):
    def test_macos_は_open_に渡す(self):
        """claude:// のリンクも http も /usr/bin/open（webbrowser だと、claude:// がふだんのブラウザーに行ってしまう）"""
        link = "claude://claude.ai/epitaxy/local_01234567-89ab-cdef-0123-456789abcdef"
        self.assertEqual(osdep.open_command(link, "darwin"), ["/usr/bin/open", link])
        self.assertEqual(osdep.open_command("http://127.0.0.1:4777/", "darwin"), ["/usr/bin/open", "http://127.0.0.1:4777/"])

    def test_linux_は_http_でないものだけ_xdg_open(self):
        link = "claude://claude.ai/epitaxy/local_01234567-89ab-cdef-0123-456789abcdef"
        self.assertEqual(osdep.open_command(link, "linux", which=lambda n: "/usr/bin/" + n), ["xdg-open", link])
        self.assertIsNone(osdep.open_command(link, "linux", which=lambda n: None))
        self.assertIsNone(osdep.open_command("http://127.0.0.1:4777/", "linux", which=lambda n: "/usr/bin/" + n))

    def test_windows_は_標準の開き方(self):
        self.assertIsNone(osdep.open_command("claude://claude.ai/epitaxy/local_x", "win32"))


class Notify(unittest.TestCase):
    def test_macos_は_文を引数で渡す(self):
        cmd = osdep.notify_command('題"名', "本文 `x` $(y)", "darwin")
        self.assertEqual(cmd[0], "osascript")
        self.assertEqual(cmd[-2:], ['題"名', "本文 `x` $(y)"])          # 命令の文字列には埋め込まない
        self.assertFalse(any("題" in a or "本文" in a for a in cmd[:-2]))

    def test_linux_は_notify_send_があるときだけ(self):
        self.assertEqual(osdep.notify_command("t", "b", "linux", which=lambda n: "/usr/bin/" + n), ["notify-send", "--", "t", "b"])
        self.assertIsNone(osdep.notify_command("t", "b", "linux", which=lambda n: None))

    def test_ほかの_OS_は_出さない(self):
        self.assertIsNone(osdep.notify_command("t", "b", "win32"))


if __name__ == "__main__":
    unittest.main()
