"""Çeviri geçmişi ve dışa aktarma (SRT, TXT, CSV)."""
import csv
import threading
import time
from collections import deque
from dataclasses import dataclass


@dataclass
class Entry:
    start: float
    source: str
    translation: str
    service: str = ''
    end: float = 0.0
    channel: int = 0  # hangi alandan geldi (0: asıl altyazı)


def _srt_time(seconds):
    ms = max(0, int(round(seconds * 1000)))
    return f'{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}'


class History:
    def __init__(self, size=500):
        self._lock = threading.Lock()
        self._items = deque(maxlen=size)

    def resize(self, size):
        with self._lock:
            if size != self._items.maxlen:
                self._items = deque(self._items, maxlen=size)

    def add(self, source, translation, service='', start=None, replace=False, channel=0):
        """replace: harf harf yazılan metnin son hâli, yarım kalan kaydın yerine geçer."""
        start = start or time.time()
        with self._lock:
            last = self._last(channel)
            if last and last.source == source and (not last.end or start - last.end < 5):  # hâlâ ekranda ya da yeni kayboldu
                last.end, last.translation = 0.0, translation
                return
            if last and replace:
                self._items = deque((e for e in self._items if e is not last), maxlen=self._items.maxlen)
                start = last.start
            elif last and not last.end:
                last.end = start
            self._items.append(Entry(start, source, translation, service, channel=channel))

    def _last(self, channel):
        return next((e for e in reversed(self._items) if e.channel == channel), None)

    def close_last(self, when=None, channel=0):
        """Kaynak metin ekrandan kaybolunca kaydın bitiş zamanını yazar."""
        with self._lock:
            last = self._last(channel)
            if last and not last.end:
                last.end = when or time.time()

    def entries(self):
        with self._lock:
            return list(self._items)

    def clear(self):
        with self._lock:
            self._items.clear()

    def export(self, path, default_duration=3.0, max_duration=10.0):
        entries = self.entries()
        kind = path.rsplit('.', 1)[-1].lower()
        if kind == 'csv':
            with open(path, 'w', encoding='utf-8-sig', newline='') as f:
                writer = csv.writer(f)
                writer.writerow(['zaman', 'kaynak', 'ceviri', 'servis'])
                for e in entries:
                    stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(e.start))
                    writer.writerow([stamp, _csv_safe(e.source), _csv_safe(e.translation), e.service])
        elif kind == 'srt':
            with open(path, 'w', encoding='utf-8') as f:
                origin = entries[0].start if entries else 0
                for i, e in enumerate(entries, 1):
                    end = min(e.end or e.start + default_duration, e.start + max_duration)
                    if i < len(entries):
                        end = min(end, entries[i].start)
                    end = max(end, e.start + 0.2)
                    f.write(f'{i}\n{_srt_time(e.start - origin)} --> {_srt_time(end - origin)}\n{e.translation}\n\n')
        else:
            with open(path, 'w', encoding='utf-8') as f:
                for e in entries:
                    f.write(f"[{time.strftime('%H:%M:%S', time.localtime(e.start))}] {e.source}\n    {e.translation}\n")
        return len(entries)


def _csv_safe(text):
    """Ekrandan okunan metin tablo programında formül olarak çalışmasın."""
    return "'" + text if text[:1] in '=+-@' else text
