"""Kelime defteri: altyazılardan kaydedilen kelimeler ve Anki için dışa aktarma."""
import html
import json
import os
import threading
import time
from dataclasses import asdict, dataclass


@dataclass
class Word:
    start: float
    source: str           # kelime
    translation: str      # anlamı
    sentence: str = ''
    meaning: str = ''     # cümlenin çevirisi


class WordBook:
    def __init__(self, path):
        self._path, self._lock = path, threading.Lock()
        try:
            with open(path, encoding='utf-8') as f:
                self._items = [Word(**item) for item in json.load(f)]
        except FileNotFoundError:
            self._items = []
        except (OSError, ValueError, TypeError):
            os.replace(path, path + '.bozuk')  # silinmez, yanına alınır
            self._items = []

    def _save(self):
        temp = self._path + '.tmp'
        with open(temp, 'w', encoding='utf-8') as f:
            json.dump([asdict(w) for w in self._items], f, ensure_ascii=False, indent=1)
        os.replace(temp, self._path)

    def add(self, word, translation, sentence='', meaning=''):
        """Aynı kelime yeniden kaydedilirse son cümlesiyle güncellenir."""
        with self._lock:
            self._items = [w for w in self._items if w.source.casefold() != word.casefold()]
            self._items.append(Word(time.time(), word, translation, sentence, meaning))
            self._save()

    def entries(self):
        with self._lock:
            return list(self._items)

    def remove(self, words):
        chosen = {id(w) for w in words}
        with self._lock:
            self._items = [w for w in self._items if id(w) not in chosen]
            self._save()

    def export(self, path):
        """Anki'nin doğrudan içe aktardığı metin dosyası: ön yüz kelime, arka yüz anlamı ve cümle."""
        cell = lambda text: html.escape(text, quote=False).replace('\t', ' ').replace('\n', '<br>')
        entries = self.entries()
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write('#separator:tab\n#html:true\n#tags:SFE\n')
            for w in entries:
                back = f'<b>{cell(w.translation)}</b>'
                if w.sentence:
                    back += f'<br><br>{cell(w.sentence)}<br><i>{cell(w.meaning)}</i>'
                f.write(f'{cell(w.source)}\t{back}\n')
        return len(entries)
