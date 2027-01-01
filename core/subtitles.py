"""Altyazı dosyası (SRT, VTT) çevirme. Zamanlar ve dosyanın geri kalanı olduğu gibi kalır, yalnızca sözler değişir."""
import logging
import math
import os
import re
import textwrap
import threading
from dataclasses import dataclass, field

from .languages import SOURCE_LANGUAGES, same_language
from .speakers import shown_name, split_speakers
from .textutil import apply_rules, parse_rules
from .translate import TranslationError, Translator

log = logging.getLogger('sfe.dosya')
EXTENSIONS = ('.srt', '.vtt')
MAX_SIZE = 10_000_000
BATCH = 25             # DeepL'e bir istekte giden satır
LINE = 42              # bir altyazı satırının alışılmış en uzun hâli
RETRYABLE = ('ag', 'hiz', 'servis')
MAX_TRIES = 5
_TIMING = re.compile(r'^\s*(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3}\s*-->\s*(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3}')
_TAG = r'(?:</?[a-zA-Z][^<>]*>|\{\\[^}]*\})'
_LEAD, _TRAIL, _TAGS = re.compile(rf'^(?:{_TAG}\s*)+'), re.compile(rf'(?:\s*{_TAG})+$'), re.compile(_TAG)
_DASH = re.compile(r'^([-–—]\s*)(?=\S)')
# Dosyada hangi harflerin kullanıldığını söylemeyen eski kodlamalar
_LEGACY = {'tur': 'cp1254', 'rus': 'cp1251', 'ukr': 'cp1251', 'pol': 'cp1250', 'ara': 'cp1256', 'jpn': 'cp932', 'kor': 'cp949',
           'chi_sim': 'gb18030', 'chi_tra': 'big5'}


class SubtitleError(Exception):
    """kind: okunamadi | bos"""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


@dataclass
class Piece:
    """Çevrilecek bir söz. before: önüne yazılacak çizgi ve ad."""
    text: str
    before: str = ''


@dataclass
class Cue:
    first: int            # metnin dosyadaki satır aralığı
    last: int
    lines: list
    lead: str = ''
    trail: str = ''
    pieces: list = field(default_factory=list)


def decode(data, lang='eng'):
    for mark, name in ((b'\xef\xbb\xbf', 'utf-8-sig'), (b'\xff\xfe', 'utf-16'), (b'\xfe\xff', 'utf-16')):
        if data.startswith(mark):
            return data.decode(name, 'replace')
    for name in ('utf-8', _LEGACY.get(lang, 'cp1252')):
        try:
            return data.decode(name)
        except UnicodeDecodeError:
            pass
    return data.decode('latin-1')


class SubtitleFile:
    def __init__(self, text, vtt=False):
        self.lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
        self.cues = []
        timings = [i for i, line in enumerate(self.lines) if _TIMING.match(line)]
        for at, following in zip(timings, timings[1:] + [None]):
            end = len(self.lines) if following is None else following
            if following is not None and not vtt and self.lines[following - 1].strip().isdigit():
                end -= 1  # sıradaki altyazının numarası
            if vtt:
                end = next((i for i in range(at + 1, end) if not self.lines[i].strip()), end)
            while end > at + 1 and not self.lines[end - 1].strip():
                end -= 1
            lines = [line.strip() for line in self.lines[at + 1:end] if line.strip()]
            if any(c.isalpha() for c in _TAGS.sub('', ' '.join(lines))):
                self.cues.append(Cue(at + 1, end, lines))

    @classmethod
    def read(cls, path, lang='eng'):
        try:
            if os.path.getsize(path) > MAX_SIZE:
                raise SubtitleError('okunamadi')
            with open(path, 'rb') as f:
                text = decode(f.read(), lang)
        except OSError as e:
            raise SubtitleError('okunamadi') from e
        result = cls(text, path.lower().endswith('.vtt'))
        if not result.cues:
            raise SubtitleError('bos')
        return result

    def prepare(self, s):
        """Her altyazıyı çevrilecek sözlere ayırır: biçim işaretleri, konuşma çizgileri ve adlar dışarıda kalır."""
        rules = parse_rules(s['kaynak_duzeltmeleri'])
        for cue in self.cues:
            text = '\n'.join(cue.lines)
            lead, trail = _LEAD.match(text), _TRAIL.search(text)
            cue.lead, cue.trail = lead.group().strip() if lead else '', trail.group().strip() if trail else ''
            lines = [x for line in text.split('\n') if (x := _TAGS.sub('', line).strip())]
            if sum(bool(_DASH.match(x)) for x in lines) < 2:
                lines = [' '.join(lines)]
            cue.pieces = []
            for line in lines:
                dash = _DASH.match(line)
                line = line[dash.end():] if dash else line
                before = dash.group(1) if dash else ''
                for name, body in split_speakers(line) if s['konusani_ayir'] else [(None, line)]:
                    cue.pieces.append(Piece(apply_rules(body, rules), before + (shown_name(name, s) + ': ' if name else '')))
                    before = ''

    def pieces(self):
        return [p for cue in self.cues for p in cue.pieces]

    @property
    def characters(self):
        return sum(len(p.text) for p in self.pieces())

    def render(self, translations, keep_source=False):
        """translations: pieces() ile aynı sırada çeviriler."""
        out, at, answers = [], 0, iter(translations)
        for cue in self.cues:
            out += self.lines[at:cue.first]
            lines = [line for p in cue.pieces for line in wrap(p.before + next(answers))]
            lines[0] = cue.lead + lines[0]
            lines[-1] += cue.trail
            out += lines + (cue.lines if keep_source else [])
            at = cue.last
        return '\n'.join(out + self.lines[at:])


def wrap(text):
    """Uzun sözü birbirine yakın uzunlukta satırlara böler."""
    text = ' '.join(text.split())
    if len(text) <= LINE:
        return [text]
    count = math.ceil(len(text) / LINE)
    return textwrap.wrap(text, max(len(text) // count + 6, 20), break_long_words=False, break_on_hyphens=False)


def target_path(path, target):
    """film.en.srt -> film.tr.srt; var olan dosyanın üzerine yazılmaz."""
    stem, extension = os.path.splitext(path)
    codes = {c.lower() for _, deepl, google in SOURCE_LANGUAGES.values() for c in (deepl, google)} | set(SOURCE_LANGUAGES)
    base, dot, last = stem.rpartition('.')
    if dot and last.lower() in codes:
        stem = base
    stem += '.' + target.split('-')[0].lower()
    result, n = stem + extension, 2
    while os.path.exists(result):
        result, n = f'{stem} ({n}){extension}', n + 1
    return result


class SubtitleJob:
    """Dosyayı arka planda çevirir. Yarıda kalırsa `start` kaldığı yerden sürdürür.

    state: hazir | calisiyor | bekliyor | durdu | hata | bitti
    """

    def __init__(self, path, settings, translator=None):
        self.path = path
        self.file = SubtitleFile.read(path, settings['kaynak_dil'])
        self.translator = translator or Translator()  # canlı altyazının önbelleği ve beklemeleri etkilenmez
        self.state, self.error, self.output = 'hazir', '', ''
        self.keep_source = False
        self._stop = threading.Event()
        self._results = []
        self.configure(settings)

    def configure(self, settings):
        """Dil ya da ayar değişince: çevirisi başlamamış dosya yeniden hazırlanır."""
        self.settings = dict(settings)
        self.file.prepare(self.settings)
        self.texts = [p.text for p in self.file.pieces()]
        self._results, self.state, self.error, self.output = [], 'hazir', '', ''

    @property
    def done(self):
        return len(self._results)

    @property
    def total(self):
        return len(self.texts)

    @property
    def running(self):
        return self.state in ('calisiyor', 'bekliyor')

    def start(self):
        if self.running:
            return
        self._stop = threading.Event()
        self.state, self.error = 'calisiyor', ''
        threading.Thread(target=self._run, args=(self._stop,), name='altyazi_dosyasi', daemon=True).start()

    def stop(self):
        self._stop.set()

    def _run(self, stop):
        try:
            self._translate(stop)
            if self.done < self.total:
                self.state = 'durdu'
                return
            self.save()
            self.state = 'bitti'
        except TranslationError as e:
            self.error, self.state = e.kind, 'hata'
        except OSError as e:
            log.error('Altyazı dosyası yazılamadı: %s', type(e).__name__)
            self.error, self.state = 'yazma', 'hata'
        except Exception:
            log.exception('Altyazı dosyası çevrilemedi')
            self.error, self.state = 'servis', 'hata'

    def _translate(self, stop):
        s, tries = self.settings, 0
        rules = parse_rules(s['ceviri_duzeltmeleri'])
        size = BATCH if s['ceviri_servis'] == 'deepl' else 1
        while self.done < self.total and not stop.is_set():
            at = self.done
            lines = s['baglam_satir_sayisi']
            context = '\n'.join(self.texts[max(0, at - lines):at]) if lines else ''
            batch = self.texts[at:at + size]
            try:
                if same_language(s['kaynak_dil'], s['hedef_dil']):
                    answers = batch
                else:
                    answers = self.translator.translate_many(batch, s, context or None)
            except TranslationError as e:
                tries += 1
                if e.kind not in RETRYABLE or tries >= MAX_TRIES:
                    raise
                self.state = 'bekliyor'
                stop.wait(Translator.COOLDOWN[e.kind] + 0.1)
                self.state = 'calisiyor'
                continue
            tries = 0
            self._results += [apply_rules(t, rules) for t in answers]

    def save(self):
        text = self.file.render(self._results, self.keep_source)
        self.output = target_path(self.path, self.settings['hedef_dil'])
        temp = self.output + '.part'
        try:
            # Windows'taki oynatıcılar harfleri doğru tanısın diye SRT işaretli UTF-8 yazılır
            with open(temp, 'w', encoding='utf-8' if self.output.lower().endswith('.vtt') else 'utf-8-sig') as f:
                f.write(text)
            os.replace(temp, self.output)
        finally:
            if os.path.exists(temp):
                os.remove(temp)
