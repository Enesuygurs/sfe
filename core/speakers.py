"""Altyazıda konuşan kişinin adını ayırma: "Mira: Nereye gidiyoruz?" -> ad çevrilmez, yalnızca söz çevrilir."""
import re
from dataclasses import dataclass, field

from .languages import same_language
from .textutil import parse_terms

MAX_NAME, MAX_WORDS = 28, 4
_TITLE = r'(?:(?:Mr|Mrs|Ms|Dr|St|Sgt|Lt|Capt|Prof)\.\s)?'
# Satır başında ya da biten bir cümleden sonra: "Ad: söz". Saat (10:30) ve adres (http://) boşluk istendiği için elenir.
_MARK = re.compile(r'(?:^|(?<=[.!?…。！？"”’」』)])\s*)(%s[^:：.!?…。！？,;"“”]{1,%d}?)\s*(?::(?=\s)|：)\s*(?=\S)' % (_TITLE, MAX_NAME))
_SMALL = {'of', 'the', 'and', 'de', 'del', 'la', 'le', 'du', 'da', 'do', 'di', 'von', 'van', 'der', 'den', 'ibn', 'bin', 'al', 've', 'y', 'e', 'et', 'und'}
# İki noktadan önce gelen ama kişi olmayan sık kelimeler: bunlar cümleyle birlikte çevrilir
_NOT_NAMES = set('''quest|quests|mission|objective|objectives|goal|task|note|notes|warning|caution|attention|danger|tip|tips|hint|remember|listen|look|
today|tomorrow|tonight|yesterday|now|later|chapter|episode|part|act|scene|time|date|score|level|error|loading|reward|location|important|reminder|
rule|question|answer|example|result|subject|title|summary|p.s|ps|one thing|first|second|third|finally|again|yes|no|ok|okay|so|and|but|translation|
subtitles|subtitles by|previously|controls|press|hold|status|health|ammo|items|inventory|cost|price|total|
görev|amaç|hedef|dikkat|uyarı|not|ipucu|bölüm|hatırla|ziel|aufgabe|hinweis|achtung|warnung|kapitel|tipp|merke|
mission|objectif|remarque|avertissement|astuce|chapitre|misión|objetivo|nota|aviso|advertencia|atención|consejo|capítulo|
missione|obiettivo|attenzione|avviso|suggerimento|capitolo|missão|atenção|dica|opdracht|doel|let op|waarschuwing|hoofdstuk|
zadanie|cel|uwaga|ostrzeżenie|rozdział|задание|задача|цель|внимание|предупреждение|примечание|совет|глава|завдання|мета|увага|
注意|警告|目標|目的|任務|任务|目标|提示|第一章|章|ヒント|クエスト|ミッション|목표|임무|주의|경고|힌트|퀘스트|هدف|مهمة|تحذير|ملاحظة'''.replace('\n', '').split('|'))


def is_name(text):
    """Kısa ve her kelimesi büyük harfle başlayan ("Guard 2", "Lady of the Lake"); büyük harfi olmayan yazılarda kısa olması yeter."""
    words = text.split()
    if not words or len(words) > MAX_WORDS or not words[0][0].isalpha():
        return False
    if re.sub(r'[\s\d]+$', '', text).casefold() in _NOT_NAMES:
        return False
    for i, word in enumerate(words):
        first = word.lstrip('(\'’"')[:1]
        if first.islower() and not (i and word.casefold() in _SMALL):
            return False
    cased = any(c.isupper() for c in text)
    return cased or (len(words) <= 2 and len(text) <= 12)


def split_speakers(text):
    """Metni [(ad ya da None, söz)] parçalarına ayırır; ad yoksa tek parça döner."""
    marks = [m for m in _MARK.finditer(text) if is_name(m.group(1).strip())]
    if not marks:
        return [(None, text)]
    parts = []
    if text[:marks[0].start()].strip():
        parts.append((None, text[:marks[0].start()].strip()))
    for mark, following in zip(marks, marks[1:] + [None]):
        parts.append((mark.group(1).strip(), text[mark.end():following.start() if following else len(text)].strip()))
    return parts


@dataclass
class Spoken:
    text: str                 # "Mira: çeviri"; her konuşan ayrı satırda
    plain: str                # adlar olmadan (sesli okuma için)
    names: list = field(default_factory=list)
    service: str = ''
    cached: bool = False
    ms: float = 0.0


def shown_name(name, settings):
    """Sözlükte karşılığı olan ad öyle yazılır ("Guard => Muhafız")."""
    return parse_terms(settings['sozluk']).get(name, name)


def translate_spoken(translator, text, s, context=None, finish=lambda t: t):
    """Adları ayırarak çevirir. finish: çevrilen söze uygulanacak son işlem (düzeltme kuralları)."""
    parts = split_speakers(text) if s['konusani_ayir'] else [(None, text)]
    out = Spoken('', '')
    lines, plain, cached = [], [], []
    for name, body in parts:
        if same_language(s['kaynak_dil'], s['hedef_dil']):
            result = body
        else:
            answer = translator.translate(body, s, context)
            result, out.service = answer.text, answer.service
            out.ms += answer.ms
            cached.append(answer.cached)
        result = finish(result)
        plain.append(result)
        if name:
            name = shown_name(name, s)
            out.names.append(name)
            result = f'{name}: {result}'
        lines.append(result)
    out.text, out.plain, out.cached = '\n'.join(lines), '\n'.join(plain), bool(cached) and all(cached)
    return out


def name_length(line, names):
    """Satır bir adla başlıyorsa iki nokta dahil uzunluğu, yoksa 0."""
    return next((len(n) + 1 for n in sorted(names or (), key=len, reverse=True) if line.startswith(n + ':')), 0)
