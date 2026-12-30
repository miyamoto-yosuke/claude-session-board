"""セッションボードのテスト。`python check.py` から動かす（本物の board.db には触らない）。"""
import os
import tempfile

# check.py を通さずに動かしたときも、本物の board.db を開かないようにする（db.py を読み込む前に決める）
os.environ.setdefault("SESSION_BOARD_DIR", tempfile.mkdtemp(prefix="board-test-"))
os.environ.setdefault("SESSION_BOARD_DEV", "1")
os.environ["SESSION_BOARD_LANG"] = "ja"   # テストは日本語で動かす（英語の OS でも同じ答えになるように。lang.py）
