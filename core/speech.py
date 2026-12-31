"""Çevirileri Windows'un sesleriyle okuma (SAPI). Windows 10/11'e sonradan eklenen sesler (OneCore) de kullanılır."""
import logging
import threading
import time

log = logging.getLogger('sfe.ses')
ROOTS = (r'SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens', r'SOFTWARE\Microsoft\Speech\Voices\Tokens')
ASYNC, PURGE = 1, 2
LATE = 4.0   # yeni satır geldiğinde önceki okuma en çok bu kadar daha sürebilir (s)
# DeepL dil kodu -> Windows dil numarasının alt 10 biti
_PRIMARY = {'AR': 0x01, 'BG': 0x02, 'ZH': 0x04, 'CS': 0x05, 'DA': 0x06, 'DE': 0x07, 'EL': 0x08, 'EN': 0x09, 'ES': 0x0A, 'FI': 0x0B,
            'FR': 0x0C, 'HU': 0x0E, 'IT': 0x10, 'JA': 0x11, 'KO': 0x12, 'NL': 0x13, 'NB': 0x14, 'PL': 0x15, 'PT': 0x16, 'RO': 0x18,
            'RU': 0x19, 'SK': 0x1B, 'SV': 0x1D, 'TR': 0x1F, 'ID': 0x21, 'UK': 0x22, 'SL': 0x24, 'ET': 0x25, 'LV': 0x26, 'LT': 0x27}


def voices():
    """Kurulu sesler: {kimlik: (ad, dil numarası)}"""
    import winreg
    result = {}
    for root in ROOTS:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as key:
                names = [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
                for name in names:
                    with winreg.OpenKey(key, name) as token, winreg.OpenKey(token, 'Attributes') as attributes:
                        language = int(winreg.QueryValueEx(attributes, 'Language')[0].split(';')[0], 16)
                        result[f'HKEY_LOCAL_MACHINE\\{root}\\{name}'] = (winreg.QueryValueEx(token, '')[0], language)
        except (OSError, ValueError):
            continue
    return result


def pick_voice(wanted, target, installed):
    """Seçilen ses; seçilmemişse hedef dilin sesi. Uygun ses yoksa ''."""
    if wanted in installed:
        return wanted
    primary = _PRIMARY.get(target.split('-')[0].upper())
    return next((k for k, (_, language) in installed.items() if language & 0x3FF == primary), '')


class Speaker:
    """Kendi iş parçacığında okur. Yetişemezse aradaki satırları atlar, en yenisini okur."""

    def __init__(self):
        self._ready = threading.Condition()
        self._next = None
        self._thread = None
        self._quiet_at = 0.0

    @property
    def speaking(self):
        """Okuma sürüyor ya da yeni bitti (sesten çeviri kendi sesini duymasın)."""
        return time.monotonic() < self._quiet_at

    def say(self, text, s):
        with self._ready:
            self._next = (text, s['ses_adi'], s['hedef_dil'], s['ses_hizi'], s['ses_duzeyi'])
            self._ready.notify()
            if not self._thread:
                self._thread = threading.Thread(target=self._run, daemon=True, name='ses')
                self._thread.start()

    def silence(self):
        with self._ready:
            self._next = ('',) + ('',) * 4
            self._ready.notify()

    def _run(self):
        try:
            import comtypes
            import comtypes.client
            comtypes.CoInitialize()
            voice = comtypes.client.CreateObject('SAPI.SpVoice', dynamic=True)
        except Exception as e:
            log.error('Ses açılamadı: %s', type(e).__name__)
            return
        current = None
        while True:
            with self._ready:
                while self._next is None:
                    self._ready.wait()
                (text, wanted, target, rate, volume), self._next = self._next, None
            try:
                if not text:
                    voice.Speak('', ASYNC | PURGE)
                    continue
                token = pick_voice(wanted, target, voices())
                if not token:
                    continue
                if token != current:
                    chosen = comtypes.client.CreateObject('SAPI.SpObjectToken', dynamic=True)
                    chosen.SetId(token)
                    voice.Voice = chosen
                    current = token
                voice.Rate, voice.Volume = rate, volume
                voice.Speak(text, ASYNC | PURGE)
                started_waiting = None
                while not voice.WaitUntilDone(60):
                    self._quiet_at = time.monotonic() + 0.5
                    if self._next is not None:
                        started_waiting = started_waiting or time.monotonic()
                        if not self._next[0] or time.monotonic() - started_waiting > LATE:
                            break
            except Exception as e:
                log.warning('Okunamadı: %s', type(e).__name__)
                current = None
