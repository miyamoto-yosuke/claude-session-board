"""フックの登録と解除（install.py）：このボードのフックだけを見分けて外す。"""
import os
import unittest

import install


class Ours(unittest.TestCase):
    def test_このフォルダの_hook_を呼ぶものは_自分のもの(self):
        here = install.HERE.replace(os.sep, "/")
        self.assertTrue(install.ours(f'"/usr/bin/python3" "{here}/hook.py"'))
        self.assertTrue(install.ours(install.command()))

    def test_前からの印にも合う(self):
        self.assertTrue(install.ours('"python.exe" "D:/somewhere/session-board/hook.py"'))
        self.assertTrue(install.ours('"python.exe" "D:\\\\somewhere\\\\session-board\\\\hook.py"'.replace("\\\\", "\\")))

    def test_ほかのフックは_自分のものではない(self):
        self.assertFalse(install.ours("python3 /opt/other-tool/hook.py"))
        self.assertFalse(install.ours("echo done"))

    def test_strip_は_自分のフックだけを外す(self):
        hooks = {"Stop": [{"hooks": [{"type": "command", "command": install.command()},
                                     {"type": "command", "command": "echo done"}]}],
                 "SessionEnd": [{"hooks": [{"type": "command", "command": install.command()}]}]}
        install.strip(hooks)
        self.assertEqual(hooks, {"Stop": [{"hooks": [{"type": "command", "command": "echo done"}]}]})


class PythonPath(unittest.TestCase):
    """フックに書く Python の場所：版を上げても残る場所を選ぶ。"""
    VERSIONED = "/opt/homebrew/opt/python@3.14/bin/python3.14"
    REAL = "/opt/homebrew/Cellar/python@3.14/3.14.6/Frameworks/Python.framework/Versions/3.14/bin/python3.14"

    def pick(self, exe, on_path, real):
        return install.python_path(exe, which=lambda name: on_path.get(name), real=lambda p: real.get(p, p), windows=False)

    def test_PATH_の_python3_が同じものなら_そちらを書く(self):
        got = self.pick(self.VERSIONED, {"python3": "/opt/homebrew/bin/python3"},
                        {self.VERSIONED: self.REAL, "/opt/homebrew/bin/python3": self.REAL})
        self.assertEqual(got, "/opt/homebrew/bin/python3")

    def test_PATH_の_python3_が別のものなら_動かした_Python_を書く(self):
        got = self.pick(self.VERSIONED, {"python3": "/usr/bin/python3"}, {self.VERSIONED: self.REAL})
        self.assertEqual(got, self.VERSIONED)

    def test_PATH_に無ければ_動かした_Python_を書く(self):
        self.assertEqual(self.pick("/usr/bin/python3", {}, {}), "/usr/bin/python3")
        self.assertEqual(self.pick("/usr/bin/python3", {"python3": "/usr/bin/python3"}, {}), "/usr/bin/python3")

    def test_Windows_は_窓の出ない_pythonw_ではなく_python_を書く(self):
        got = install.python_path(os.path.join("C:", "Py", "pythonw.exe"), which=lambda name: None, windows=True)
        self.assertEqual(os.path.basename(got), "python.exe")


if __name__ == "__main__":
    unittest.main()
