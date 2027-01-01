"""Kelime kelime akan altyazı (canlı yayın, YouTube'un otomatik altyazısı).

Ekrandaki satır sürekli uzar, dolunca yukarı kayar. Her kelimede yeniden çevirmek yerine yalnızca yeni kelimeler biriktirilir
ve öbek öbek verilir.
"""
from .textutil import similarity

GROWTHS = 3      # art arda bu kadar uzama görülünce akan altyazı sayılır
STEP = 5         # iki okuma arasında en çok bu kadar yeni kelime
LINK = 3         # önceki okumayla bağ bu kadar kelimeyle kurulur
CHUNK = 9        # bu kadar kelime birikince çevrilir
PAUSE = 0.9      # bu süre yeni kelime gelmezse biriken çevrilir
MISSES = 3       # bu kadar okumada bağ kurulamazsa altyazı değişmiştir


def _words(text):
    return [w for w in text.split() if any(c.isalnum() for c in w)]


def news(old, new):
    """new içinde old'dan sonra gelen kelimeler; iki okuma arasında bağ yoksa None."""
    for skip in (0, 1, 2):  # son kelime yanlış ya da yarım okunmuş olabilir
        end = len(old) - skip
        size = min(LINK, end)
        if size < 2:
            break
        tail = ' '.join(old[end - size:end])
        scores = [(similarity(' '.join(new[at:at + size]), tail), at) for at in range(len(new) - size + 1)]
        best, at = max(scores, default=(0, 0))  # komşu yerler de benzer çıkar; en iyisi, eşitlikte sondaki
        if best >= 0.8:
            return new[at + size + skip:]
    return None


class RollingCaption:
    def __init__(self):
        self.reset()

    def reset(self):
        self.active = False
        self._seen, self._pending = [], []
        self._growths = self._misses = 0
        self._changed = 0.0

    def feed(self, text, now):
        """(akan altyazı mı, çevrilecek öbek ya da '')"""
        words = _words(text)
        added = news(self._seen, words) if self._seen else None
        if not self.active:
            if added:
                self._growths = self._growths + 1 if len(added) <= STEP and now - self._changed < 2 else 0
            elif added is None:
                self._growths = 0
            if added or added is None:
                self._seen, self._changed = words, now
            self.active = self._growths >= GROWTHS
            return self.active, ''
        if added is None:
            self._misses += 1
            if self._misses < MISSES:
                return True, ''
            chunk = self.flush()
            self.reset()
            return False, chunk
        self._misses = 0
        if added:
            self._seen = [*self._seen, *added][-40:]
            self._pending += added
            self._changed = now
        full = len(self._pending) >= CHUNK or self._pending and self._pending[-1][-1] in '.?!'
        return True, self.flush() if full or now - self._changed > PAUSE else ''

    def flush(self):
        chunk, self._pending = ' '.join(self._pending), []
        return chunk
