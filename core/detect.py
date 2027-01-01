"""Altyazının dilini tanıma.

Yalnızca Latin harfli diller tanınır: öbürlerinde harfleri okumak için dili önceden bilmek gerekir. Kararsız kalınca
hiçbir şey değişmez; art arda iki farklı ve yeterince uzun satır aynı dili göstermelidir.
"""
import logging
import threading

from .languages import SOURCE_LANGUAGES, same_language
from .textutil import is_growing, is_same

log = logging.getLogger('sfe.dil')
LATIN = ('eng', 'tur', 'deu', 'fra', 'spa', 'ita', 'por', 'nld', 'pol')
LETTERS = 14     # daha kısa satırlar (ünlem, isim) yanıltır
SURE = 0.9
LINES = 2

_model, _model_lock = None, threading.Lock()


def guess(text):
    """(Tesseract dil kodu, 0-1 olasılık)"""
    global _model
    codes = {entry[2].split('-')[0]: lang for lang, entry in reversed(SOURCE_LANGUAGES.items())}
    with _model_lock:
        if _model is None:
            from py3langid.langid import MODEL_DIR, MODEL_FILE, LanguageIdentifier
            _model = LanguageIdentifier.from_modelpath(MODEL_DIR / MODEL_FILE, norm_probs=True)
            _model.set_languages(sorted(codes))
        code, probability = _model.classify(text)
    return codes[code], float(probability)


class LanguageWatcher:
    def __init__(self):
        self._lines = []       # (metin, dil)
        self.rejected = set()  # kullanıcının geri çevirdiği diller bu oturumda yeniden önerilmez

    def add(self, text, current, target):
        """Yeni okunan satır. Ekrandaki dil seçili olandan kesin olarak farklıysa kodunu verir, yoksa None."""
        if sum(c.isalpha() for c in text) < LETTERS:
            return None
        if self._lines and (is_growing(text, self._lines[-1][0]) or is_same(text, self._lines[-1][0], 0.8)):
            self._lines.pop()  # aynı satırın devamı ya da yeniden okunması
        lang, probability = guess(text)
        self._lines = [*self._lines, (text, lang if probability >= SURE else None)][-LINES:]
        found = {lang for _, lang in self._lines}
        if len(self._lines) < LINES or len(found) != 1 or lang not in LATIN or lang in self.rejected | {current}:
            return None
        if None in found or same_language(lang, target):
            return None
        self._lines = []
        log.info('Altyazı dili: %s -> %s', current, lang)
        return lang
