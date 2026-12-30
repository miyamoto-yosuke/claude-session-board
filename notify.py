"""通知を出す。Windows では、タスクバーの通知領域にアイコンを置き、そこから通知を出す。
macOS・Linux では、OS のコマンドで通知だけを出す（osdep.notify。アイコンと件数の表示は無い）。

以下は Windows の話。

PowerShell は使わない（別のプログラムを起動せずに出すため）。
Python から Windows の Shell_NotifyIconW を直接呼ぶ、一般的なアプリと同じ通知の出し方。

  - アイコンにマウスを乗せると件数（要対応・実行中・完了）、要対応があると警告マークになる
  - アイコンか通知を押すと、ブラウザでボードが開く

  python notify.py "タイトル" "本文"     試し打ち（通知を1件出して10秒後に終了）
"""
import ctypes
import os
import queue
import sys
import threading
import time
import webbrowser

import osdep
from lang import T

BOARD_URL = "http://localhost:" + os.environ.get("SESSION_BOARD_PORT", "4777") + "/"

WM_DESTROY = 0x0002
WM_LBUTTONUP = 0x0202
WM_APP = 0x8000
CALLBACK = WM_APP + 1  # アイコンからの知らせ
WAKE = WM_APP + 2      # ほかのスレッドから「キューを見て」
NIN_SELECT = 0x0400
NIN_KEYSELECT = 0x0401
NIN_BALLOONUSERCLICK = 0x0405
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO, NIF_SHOWTIP = 0x01, 0x02, 0x04, 0x10, 0x80
NIIF_INFO, NIIF_WARNING = 0x01, 0x02
NOTIFYICON_VERSION_4 = 4
IDI_INFORMATION, IDI_WARNING = 32516, 32515

if os.name == "nt":
    import ctypes.wintypes as w

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
            ("hInstance", w.HINSTANCE), ("hIcon", w.HICON), ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH),
            ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR),
        ]

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", w.DWORD), ("Data2", w.WORD), ("Data3", w.WORD), ("Data4", w.BYTE * 8)]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT),
            ("uCallbackMessage", w.UINT), ("hIcon", w.HICON), ("szTip", w.WCHAR * 128),
            ("dwState", w.DWORD), ("dwStateMask", w.DWORD), ("szInfo", w.WCHAR * 256),
            ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
            ("guidItem", GUID), ("hBalloonIcon", w.HICON),
        ]

    user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
    user32.CreateWindowExW.restype = w.HWND
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.LoadIconW.argtypes = [w.HINSTANCE, ctypes.c_void_p]
    user32.LoadIconW.restype = w.HICON
    user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user32.GetMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(w.MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(w.MSG)]
    user32.RegisterWindowMessageW.argtypes = [w.LPCWSTR]
    user32.DestroyWindow.argtypes = [w.HWND]
    shell32.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    kernel32.GetModuleHandleW.argtypes = [w.LPCWSTR]
    kernel32.GetModuleHandleW.restype = w.HMODULE


class Tray:
    """通知領域のアイコン1つ。専用のスレッドで Windows のメッセージを受け、ほかのスレッドからはキューで頼む。"""

    def __init__(self):
        self.q = queue.Queue()
        self.hwnd = None
        self.ready = threading.Event()
        self.tip = T("セッションボード")
        self.attention = False

    def start(self):
        threading.Thread(target=self._run, name="tray", daemon=True).start()
        return self.ready.wait(5) and self.hwnd is not None

    def balloon(self, title, body, warn=False):
        self._post(("balloon", title, body, warn))

    def status(self, tip, attention):
        self._post(("status", tip, attention))

    def clear(self):
        self._post(("clear",))

    def stop(self):
        self._post(("quit",))

    def _post(self, item):
        self.q.put(item)
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WAKE, 0, 0)

    def _nid(self, flags):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = CALLBACK
        nid.hIcon = user32.LoadIconW(None, ctypes.c_void_p(IDI_WARNING if self.attention else IDI_INFORMATION))
        nid.szTip = self.tip[:127]
        return nid

    def _add(self):
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid(NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP)))
        nid = self._nid(0)
        nid.uVersion = NOTIFYICON_VERSION_4
        shell32.Shell_NotifyIconW(NIM_SETVERSION, ctypes.byref(nid))

    def _drain(self):
        while True:
            try:
                item = self.q.get_nowait()
            except queue.Empty:
                return
            if item[0] == "balloon":
                _, title, body, warn = item
                nid = self._nid(NIF_INFO)
                nid.szInfoTitle = title[:63]
                nid.szInfo = (body or " ")[:255]
                nid.dwInfoFlags = NIIF_WARNING if warn else NIIF_INFO
                shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
            elif item[0] == "clear":
                # 本文を空にすると、画面に出ている通知が引っ込む（通知センターの履歴は消せない）
                shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._nid(NIF_INFO)))
            elif item[0] == "status":
                _, tip, attention = item
                if tip != self.tip or attention != self.attention:
                    self.tip, self.attention = tip, attention
                    shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._nid(NIF_ICON | NIF_TIP | NIF_SHOWTIP)))
            elif item[0] == "quit":
                user32.DestroyWindow(self.hwnd)

    def _run(self):
        taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")

        def proc(hwnd, msg, wparam, lparam):
            if msg == CALLBACK:
                event = lparam & 0xFFFF
                if event in (NIN_SELECT, NIN_KEYSELECT, NIN_BALLOONUSERCLICK, WM_LBUTTONUP):
                    threading.Thread(target=webbrowser.open, args=(BOARD_URL,), daemon=True).start()
                return 0
            if msg == WAKE:
                self._drain()
                return 0
            if msg == taskbar_created:  # エクスプローラーが再起動したらアイコンを置き直す
                self._add()
                return 0
            if msg == WM_DESTROY:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid(0)))
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._proc = WNDPROC(proc)  # 参照を持っておかないと回収されて落ちる
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = "SessionBoardTray"
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(0, "SessionBoardTray", "セッションボード", 0, 0, 0, 0, 0,
                                           None, None, hinst, None)
        if not self.hwnd:
            self.ready.set()
            return
        self._add()
        self.ready.set()
        self._drain()
        msg = w.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))


_tray = None
_lock = threading.Lock()


def _get_tray():
    global _tray
    if os.name != "nt":
        return None
    with _lock:
        if _tray is None:
            t = Tray()
            if t.start():
                _tray = t
        return _tray


def toast(title, body, tag="board", warn=False):
    """通知を1件出す。アイコンか通知を押すとボードが開く。失敗しても例外は出さない。"""
    try:
        if not osdep.WINDOWS:
            return osdep.notify(title, body)
        tray = _get_tray()
        if tray:
            tray.balloon(title, body, warn)
            return True
    except Exception:
        pass
    return False


def clear():
    """画面に出ている通知を引っ込める。"""
    try:
        tray = _get_tray()
        if tray:
            tray.clear()
    except Exception:
        pass


def status(tip, attention):
    """アイコンにマウスを乗せたときの文字と、警告マークにするかどうか。"""
    try:
        tray = _get_tray()
        if tray:
            tray.status(tip, attention)
    except Exception:
        pass


if __name__ == "__main__":
    ok = toast(sys.argv[1] if len(sys.argv) > 1 else T("セッションボード"),
               sys.argv[2] if len(sys.argv) > 2 else T("通知のテストです"), warn=True)
    print("shown" if ok else "failed")
    time.sleep(10)
    if _tray:
        _tray.stop()
        time.sleep(0.5)
