"""Windows integration: DPAPI key encryption and opt-in per-user startup."""
import ctypes
import os
import subprocess
import sys
from pathlib import Path
from ctypes import wintypes


class Blob(ctypes.Structure):
    _fields_ = [('length', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, decrypt=False):
    if os.name != 'nt':
        raise OSError('Windows에서만 키를 저장할 수 있습니다')
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    if decrypt:
        fn = crypt.CryptUnprotectData
        fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        ok = fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
    else:
        fn = crypt.CryptProtectData
        fn.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        ok = fn(ctypes.byref(source), 'ContestPilot', None, None, None, 1, ctypes.byref(target))
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(target.data, target.length)
    finally:
        free = ctypes.WinDLL('kernel32', use_last_error=True).LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(target.data, ctypes.c_void_p))


def save_key(root, key, provider='openai'):
    path = Path(root) / ('gemini-credentials.bin' if provider == 'gemini' else 'credentials.bin')
    temp = path.with_suffix('.tmp')
    temp.write_bytes(protect(key.encode('utf-8')))
    temp.replace(path)


def load_key(root, provider='openai'):
    try:
        filename = 'gemini-credentials.bin' if provider == 'gemini' else 'credentials.bin'
        return protect((Path(root) / filename).read_bytes(), decrypt=True).decode('utf-8')
    except (OSError, UnicodeError):
        return ''


def startup_command():
    if getattr(sys, 'frozen', False):
        return subprocess.list2cmdline([sys.executable, '--background'])
    pythonw = Path(sys.executable).with_name('pythonw.exe')
    return subprocess.list2cmdline([str(pythonw), str(Path(__file__).resolve().parents[1] / 'desktop.py'), '--background'])


def set_autostart(enabled):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Run') as key:
        if enabled:
            winreg.SetValueEx(key, 'ContestPilot', 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, 'ContestPilot')
            except FileNotFoundError:
                pass


def single_instance(directory):
    """Hold a local file lock for this portable installation's lifetime."""
    import msvcrt
    file = (Path(directory) / 'app.lock').open('a+b')
    file.seek(0)
    file.write(b'0')
    file.flush()
    file.seek(0)
    try:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        file.close()
        return None
    return file
