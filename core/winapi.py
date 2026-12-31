"""Windows'a özgü küçük yardımcılar. Diğer sistemlerde zararsızca başarısız olurlar."""
import base64
import ctypes
import logging
import os
import sys
from ctypes import wintypes

log = logging.getLogger('sfe.win')
IS_WINDOWS = sys.platform == 'win32'

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20
WS_EX_TOOLWINDOW = 0x80
WS_EX_LAYERED = 0x80000
WS_EX_NOACTIVATE = 0x08000000
WDA_NONE = 0x0
WDA_EXCLUDEFROMCAPTURE = 0x11  # Windows 10 2004 ve sonrası

if IS_WINDOWS:
    _user32 = ctypes.WinDLL('user32', use_last_error=True)
    _kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    _kernel32.CreateMutexW.restype = wintypes.HANDLE
    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]


def set_overlay_style(hwnd, click_through):
    """Katmanı odak almaz yapar; istenirse fare tıklamalarını alttaki pencereye geçirir."""
    if not IS_WINDOWS:
        return
    style = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) | WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
    style = style | WS_EX_TRANSPARENT if click_through else style & ~WS_EX_TRANSPARENT
    _user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)


def exclude_from_capture(hwnd, excluded=True):
    """Pencereyi ekran yakalamalarının dışında tutar. Başarılıysa True.

    Windows bunu piksel piksel saydam pencerelerde desteklemez; düz ya da bütünüyle yarı saydam pencerede çalışır.
    """
    if not IS_WINDOWS:
        return False
    return bool(_user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if excluded else WDA_NONE))


_mutex = None


def acquire_single_instance(name='SFE_SubtitlesForEveryone'):
    """Program zaten açıksa False döndürür."""
    global _mutex
    if not IS_WINDOWS:
        return True
    _mutex = _kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


# --- API anahtarını Windows kullanıcı hesabına bağlı şifreleme (DPAPI) ---

class _Blob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_char))]


def _dpapi(func_name, data):
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.create_string_buffer(data, len(data))
    src, dst = _Blob(len(data), buf), _Blob()
    if not getattr(crypt32, func_name)(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise OSError(func_name)
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        kernel32.LocalFree(dst.data)


def dpapi_protect(text):
    if not IS_WINDOWS:
        return None
    try:
        return base64.b64encode(_dpapi('CryptProtectData', text.encode('utf-8'))).decode('ascii')
    except OSError:
        log.warning('Anahtar şifrelenemedi')
        return None


def dpapi_unprotect(token):
    if not IS_WINDOWS:
        return None
    try:
        return _dpapi('CryptUnprotectData', base64.b64decode(token)).decode('utf-8')
    except (OSError, ValueError):
        log.warning('Şifreli anahtar bu Windows hesabında açılamadı')
        return None


def find_tesseract():
    """tesseract.exe'yi PATH, kayıt defteri ve bilinen klasörlerde arar; bulamazsa ''."""
    import shutil
    candidates = [shutil.which('tesseract')]
    if IS_WINDOWS:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                with winreg.OpenKey(root, r'SOFTWARE\Tesseract-OCR') as key:
                    candidates.append(os.path.join(winreg.QueryValueEx(key, 'InstallDir')[0], 'tesseract.exe'))
            except OSError:
                pass
        for env, sub in (('ProgramFiles', ''), ('ProgramFiles(x86)', ''), ('LOCALAPPDATA', 'Programs')):
            if os.environ.get(env):
                candidates.append(os.path.join(os.environ[env], sub, 'Tesseract-OCR', 'tesseract.exe'))
    return next((os.path.normpath(c) for c in candidates if c and os.path.isfile(c)), '')
