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


if __name__ == "__main__":
    unittest.main()
