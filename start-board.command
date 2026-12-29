#!/bin/sh
# セッションボードのサーバーを起動して、ブラウザで開く（macOS では、このファイルをダブルクリックでも動く）
cd "$(dirname "$0")" && exec python3 start.py
