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


# --- Öndeki pencere: oyuna göre profil ve tam ekran uyarısı ---

def _exe_of(hwnd):
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    if not pid.value or pid.value == os.getpid():
        return ''
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = _kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ''
    try:
        name, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        ok = _kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, name, ctypes.byref(size))
        return os.path.basename(name.value).lower() if ok else ''
    finally:
        _kernel32.CloseHandle(wintypes.HANDLE(handle))


def foreground_exe():
    """Öndeki pencerenin program adı (küçük harfle, örneğin 'oyun.exe'); SFE'nin kendisi ya da bilinmiyorsa ''."""
    if not IS_WINDOWS:
        return ''
    _user32.GetForegroundWindow.restype = wintypes.HWND
    hwnd = _user32.GetForegroundWindow()
    return _exe_of(hwnd) if hwnd else ''


# --- Altyazı aranacak pencere ---

GW_HWNDNEXT, GW_CHILD = 2, 5
SKIP_CLASSES = {'Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd', 'Windows.UI.Core.CoreWindow'}
MIN_WINDOW = (480, 270)


def _visible(hwnd):
    """Görünür, küçültülmemiş ve başka bir sanal masaüstünde olmayan pencere."""
    if not _user32.IsWindowVisible(wintypes.HWND(hwnd)) or _user32.IsIconic(wintypes.HWND(hwnd)):
        return False
    cloaked = ctypes.c_int()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), 4)
    return not cloaked.value


def _own(hwnd):
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return pid.value == os.getpid()


def _stacked():
    """Üstten alta pencereler."""
    _user32.GetTopWindow.restype = _user32.GetWindow.restype = wintypes.HWND
    hwnd, count = _user32.GetTopWindow(None), 0
    while hwnd and count < 2000:
        yield hwnd
        hwnd, count = _user32.GetWindow(wintypes.HWND(hwnd), GW_HWNDNEXT), count + 1


def _outer(hwnd):
    """Pencerenin gölgesiz dış sınırı: (sol, üst, genişlik, yükseklik)"""
    r = wintypes.RECT()
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)):
        _user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


class _MonitorInfo(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT), ('work', wintypes.RECT), ('flags', wintypes.DWORD)]


def window_area(hwnd):
    """Pencere içeriğinin ekrandaki yeri (sol, üst, genişlik, yükseklik), ekranla sınırlı; görünmüyorsa None."""
    if not _visible(hwnd):
        return None
    r, origin = wintypes.RECT(), wintypes.POINT()
    if not _user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(r)) or not _user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(origin)):
        return None
    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    info = _MonitorInfo(ctypes.sizeof(_MonitorInfo))
    _user32.GetMonitorInfoW(wintypes.HMONITOR(_user32.MonitorFromWindow(wintypes.HWND(hwnd), 2)), ctypes.byref(info))
    m = info.monitor
    left, top = max(origin.x, m.left), max(origin.y, m.top)
    right, bottom = min(origin.x + r.right, m.right), min(origin.y + r.bottom, m.bottom)
    if right - left < MIN_WINDOW[0] or bottom - top < MIN_WINDOW[1]:
        return None
    return left, top, right - left, bottom - top


def is_open(hwnd):
    return bool(_user32.IsWindow(wintypes.HWND(hwnd)))


def program_of(hwnd):
    return _exe_of(hwnd)


def _searchable(hwnd):
    if _own(hwnd) or _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & (WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW):
        return False
    name = ctypes.create_unicode_buffer(128)
    _user32.GetClassNameW(wintypes.HWND(hwnd), name, 128)
    return name.value not in SKIP_CLASSES and window_area(hwnd) is not None


def target_window(current=None):
    """Altyazı aranacak pencere: öndeki; öndeki SFE'nin kendisiyse izlenen ya da onun altındaki pencere."""
    if not IS_WINDOWS:
        return None
    _user32.GetForegroundWindow.restype = wintypes.HWND
    front = _user32.GetForegroundWindow()
    if front and not _own(front):
        return front if _searchable(front) else None
    if current and is_open(current):
        return current
    return next((hwnd for hwnd in _stacked() if _searchable(hwnd)), None)


def covered(hwnd, region):
    """Bölgenin üçte birinden fazlası başka bir pencereyle örtülü mü?"""
    size = region['width'] * region['height']
    for other in _stacked():
        if other == hwnd:
            return False
        style = _user32.GetWindowLongPtrW(other, GWL_EXSTYLE)
        if style & WS_EX_TRANSPARENT or _own(other) and style & WS_EX_NOACTIVATE or not _visible(other):  # çeviri kutumuz örtmüş sayılmaz
            continue
        x, y, w, h = _outer(other)
        wide = min(x + w, region['left'] + region['width']) - max(x, region['left'])
        high = min(y + h, region['top'] + region['height']) - max(y, region['top'])
        if wide > 0 and high > 0 and wide * high > size / 3:
            return True
    return True


def own_areas():
    """SFE'nin ekranda görünen pencereleri: yakalanan görüntüde bunların yazıları sayılmaz."""
    result = []
    for hwnd in _stacked():
        if _own(hwnd) and _visible(hwnd):
            affinity = wintypes.DWORD()
            _user32.GetWindowDisplayAffinity(wintypes.HWND(hwnd), ctypes.byref(affinity))
            if affinity.value != WDA_EXCLUDEFROMCAPTURE:
                result.append(_outer(hwnd))
    return result


def open_programs():
    """Başlıklı ve görünür penceresi olan programlar: {program adı: pencere başlığı}"""
    result = {}
    if not IS_WINDOWS:
        return result

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        length = _user32.GetWindowTextLengthW(wintypes.HWND(hwnd))
        if length and _user32.IsWindowVisible(wintypes.HWND(hwnd)) and not _user32.GetWindow(wintypes.HWND(hwnd), 4):
            title = ctypes.create_unicode_buffer(length + 1)
            _user32.GetWindowTextW(wintypes.HWND(hwnd), title, length + 1)
            exe = _exe_of(hwnd)
            if exe and exe not in ('explorer.exe', 'textinputhost.exe', 'applicationframehost.exe'):
                result.setdefault(exe, title.value)
        return True
    _user32.EnumWindows(visit, 0)
    return result


def exclusive_fullscreen():
    """Bir oyun ekranı tek başına kullanıyor mu? Öyleyse Windows başka pencereyi üstte göstermeyebilir."""
    if not IS_WINDOWS:
        return False
    state = ctypes.c_int()
    return ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value == 3


# --- Windows ile başlama (yalnızca bu kullanıcı için) ---

RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_NAME = 'SFE'


def autostart_command():
    if getattr(sys, 'frozen', False):
        return f'"{sys.executable}" --tepsi'
    python = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'sfe.py')
    return f'"{python}" "{script}" --tepsi'


def autostart_enabled():
    if not IS_WINDOWS:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_NAME)[0] == autostart_command()
    except OSError:
        return False


def set_autostart(on):
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


def find_tesseract():
    """tesseract.exe'yi paketin içinde, PATH'te, kayıt defterinde ve bilinen klasörlerde arar; bulamazsa ''."""
    import shutil
    candidates = [os.path.join(getattr(sys, '_MEIPASS', ''), 'tesseract', 'tesseract.exe') if getattr(sys, 'frozen', False) else None,
                  shutil.which('tesseract')]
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
