"""
The FaceProof icon next to the Windows clock: open the app, or quit it.

Plain Win32 calls through ctypes, because the usual tray libraries bring an imaging library with them.
The icon needs its own window and message loop, which run on one background thread.
"""

from __future__ import annotations

import sys

assert sys.platform == "win32"

import ctypes  # noqa: E402
import logging  # noqa: E402
import threading  # noqa: E402
from collections.abc import Callable  # noqa: E402
from ctypes import wintypes  # noqa: E402

__all__ = ["Tray", "show_error"]

log = logging.getLogger("faceproof.tray")

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

WM_DESTROY, WM_CLOSE, WM_LBUTTONUP, WM_RBUTTONUP = 0x0002, 0x0010, 0x0202, 0x0205
WM_ICON = 0x8001  # WM_APP + 1: what the icon sends to our window
NIN_BALLOONUSERCLICK = 0x0405
NIM_ADD, NIM_DELETE = 0, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x01, 0x02, 0x04, 0x10
MF_STRING, MF_SEPARATOR = 0x0000, 0x0800
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x0002, 0x0100
MB_ICONERROR, MB_SETFOREGROUND = 0x10, 0x10000
IDI_APPLICATION = 32512
OPEN, QUIT = 1, 2


class WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", wintypes.HICON),
    ]


# Handles are 64-bit; without these declarations ctypes would cut them to 32.
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.DWORD,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.HMENU,
    wintypes.HINSTANCE,
    wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPVOID]
user32.LoadIconW.restype = wintypes.HICON
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.TrackPopupMenu.argtypes = [
    wintypes.HMENU,
    wintypes.UINT,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HWND,
    wintypes.LPVOID,
]
user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATA)]
shell32.ExtractIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT]
shell32.ExtractIconW.restype = wintypes.HICON
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE


def show_error(text: str) -> None:
    """A message box, for a failure before there is a page to show it on."""
    user32.MessageBoxW(None, text, "FaceProof", MB_ICONERROR | MB_SETFOREGROUND)


class Tray:
    """``start`` shows the icon and returns; ``stop`` removes it. The callbacks run on the icon's thread."""

    def __init__(self, on_open: Callable[[], None], on_quit: Callable[[], None]) -> None:
        self._on_open = on_open
        self._on_quit = on_quit
        self._window: int | None = None
        self._ready = threading.Event()
        self._procedure = WNDPROC(self._handle)  # kept: Windows calls it for as long as the window lives
        self._thread = threading.Thread(target=self._run, name="faceproof-tray", daemon=True)

    def start(self) -> bool:
        """False when Windows gave us no icon (no taskbar, for example); the app works without it."""
        self._thread.start()
        self._ready.wait(5)
        return self._window is not None

    def stop(self) -> None:
        if self._window is not None:
            user32.PostMessageW(self._window, WM_CLOSE, 0, 0)
            self._thread.join(3)

    # -- on the icon's own thread -------------------------------------------------

    def _run(self) -> None:
        try:
            self._create()
        except OSError:
            log.warning("could not show the icon next to the clock", exc_info=True)
            return
        finally:
            self._ready.set()
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(message))
            user32.DispatchMessageW(ctypes.byref(message))

    def _create(self) -> None:
        instance = kernel32.GetModuleHandleW(None)
        # Explorer announces a new taskbar (after it crashed and restarted), and icons must be added again.
        self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        window_class = WNDCLASS(lpfnWndProc=self._procedure, hInstance=instance, lpszClassName="FaceProofTray")
        if not user32.RegisterClassW(ctypes.byref(window_class)):
            raise ctypes.WinError(ctypes.get_last_error())
        # An ordinary window that is never shown: message-only windows are not told about a new taskbar.
        window = user32.CreateWindowExW(0, "FaceProofTray", "FaceProof", 0, 0, 0, 0, 0, None, None, instance, None)
        if not window:
            raise ctypes.WinError(ctypes.get_last_error())
        icon = shell32.ExtractIconW(instance, sys.executable, 0)
        self._icon = icon if icon and icon != 1 else user32.LoadIconW(None, IDI_APPLICATION)
        if not self._add(window, announce=True):
            user32.DestroyWindow(window)
            raise OSError("Shell_NotifyIcon refused the icon")
        self._window = window

    def _data(self, window: int) -> NOTIFYICONDATA:
        data = NOTIFYICONDATA(hWnd=window, uID=1)
        data.cbSize = ctypes.sizeof(NOTIFYICONDATA)
        return data

    def _add(self, window: int, *, announce: bool) -> bool:
        data = self._data(window)
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage = WM_ICON
        data.hIcon = self._icon
        data.szTip = "FaceProof is running"
        if announce:
            data.uFlags |= NIF_INFO
            data.szInfoTitle = "FaceProof is running"
            data.szInfo = "It is open in your browser. To quit, use “Quit FaceProof” there or right-click this icon."
        return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data)))

    def _handle(self, window: int, message: int, wparam: int, lparam: int) -> int:
        if message == WM_ICON:
            if lparam in (WM_LBUTTONUP, NIN_BALLOONUSERCLICK):
                self._on_open()
            elif lparam == WM_RBUTTONUP:
                self._menu(window)
            return 0
        if message == WM_DESTROY:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._data(window)))
            user32.PostQuitMessage(0)
            return 0
        if message == self._taskbar_created:
            self._add(window, announce=False)
        return user32.DefWindowProcW(window, message, wparam, lparam)

    def _menu(self, window: int) -> None:
        menu = user32.CreatePopupMenu()
        user32.AppendMenuW(menu, MF_STRING, OPEN, "Open FaceProof")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, QUIT, "Quit FaceProof")
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        user32.SetForegroundWindow(window)  # or the menu stays open when the user clicks elsewhere
        choice = user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD, point.x, point.y, 0, window, None)
        user32.DestroyMenu(menu)
        if choice == OPEN:
            self._on_open()
        elif choice == QUIT:
            self._on_quit()
