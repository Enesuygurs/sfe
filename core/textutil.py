"""OCR metnini temizleme, benzerlik kararı ve kullanıcı düzeltmeleri."""
import re
from difflib import SequenceMatcher

_NOISE = re.compile(r'[^\w\s.!?,\'"\-–—:;%&/()$€£+*…¿¡’‘“”„«»。、，！？：；「」『』・ー～]|_')
_CJK = re.compile(r'[\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]')
_CJK_SPACE = re.compile(r'(?<=[\u3040-\u30ff\u3400-\u9fff、。！？])\s+(?=[\u3040-\u30ff\u3400-\u9fff、。！？])')
_END = re.compile(r'[.!?…。！？]["\'”’»」』)]*$')


def clean_text(text, lang='eng'):
    """OCR çıktısındaki gürültüyü ayıklar. Anlamlı metin kalmazsa None."""
    if lang.startswith('eng'):
        text = re.sub(r'(?<!\S)[|](?=\s|\'|$)', 'I', text)  # tek başına '|' neredeyse her zaman 'I' harfidir
    text = _NOISE.sub('', text)
    text = re.sub(r'([^\W\d])\1{2,}', r'\1\1', text)  # yalnızca harfler: 1000 gibi sayılar bozulmaz
    text = re.sub(r'\.{3,}', '...', text)
    text = re.sub(r'\s+', ' ', text).strip()
    text = _CJK_SPACE.sub('', text)
    letters = sum(c.isalpha() for c in text)
    if not letters:
        return None
    special = sum(not c.isalnum() and not c.isspace() for c in text)
    if special / len(text) > (0.5 if len(text) < 10 else 0.3):
        return None
    return text


def long_enough(text, minimum):
    """Çince/Japonca bir karakter bir kelime olabildiği için en kısa uzunluk orada uygulanmaz."""
    return len(text) >= minimum or bool(_CJK.search(text))


def looks_complete(text):
    """Metin cümle sonu işaretiyle bitiyor mu? (harf harf yazılan metinleri ayırmak için)"""
    return bool(_END.search(text))


def similarity(a, b):
    return SequenceMatcher(None, a, b).ratio()


def _words(text):
    return re.findall(r'\w+', text.lower())


def is_same(new, old, threshold, smart=True):
    """Yeni okuma, önceki metnin aynısı mı (OCR oynaması) yoksa yeni bir metin mi?

    Karakter oranı tek başına "It is over." ile "It is not over." cümlelerini aynı sayar. `smart`
    açıkken kelimeler hizalanır: bütün bir kelime eklenmiş, silinmiş ya da ilgisiz bir kelimeyle
    değişmişse metin yeni kabul edilir; harf düzeyindeki OCR farkları yine aynı sayılır.
    """
    if not old:
        return False
    if new == old:
        return True
    if similarity(new, old) < threshold:
        return False
    if not smart:
        return True
    a, b = _words(new), _words(old)
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        left, right = ''.join(a[i1:i2]), ''.join(b[j1:j2])
        if tag == 'replace':
            # rakamları farklı ya da birbirine benzemeyen kelimeler gerçek değişikliktir
            if re.sub(r'\D', '', left) != re.sub(r'\D', '', right) and left.isdigit() and right.isdigit():
                return False
            if max(len(left), len(right)) >= 3 and similarity(left, right) < 0.5:
                return False
        elif len(left or right) >= 3:
            return False
    return True


def is_growing(new, old):
    """Metin harf harf yazılıyorsa yeni okuma eskisinin devamıdır."""
    return bool(old) and len(new) > len(old) and similarity(new[:len(old)], old) >= 0.9


def parse_rules(text):
    """'eski => yeni' satırlarını (desen, karşılık) listesine çevirir. '#' ile başlayan satır açıklamadır."""
    rules = []
    for line in (text or '').splitlines():
        if line.lstrip().startswith('#') or '=>' not in line:
            continue
        old, new = (part.strip() for part in line.split('=>', 1))
        if old:
            left = r'(?<!\w)' if old[0].isalnum() else ''
            right = r'(?!\w)' if old[-1].isalnum() else ''
            rules.append((re.compile(left + re.escape(old) + right), new))
    return rules


def parse_terms(text):
    """Sözlük: 'terim => karşılık' satırlarından {terim: karşılık}"""
    pairs = (line.split('=>', 1) for line in (text or '').splitlines() if '=>' in line and not line.lstrip().startswith('#'))
    return {old.strip(): new.strip() for old, new in pairs if old.strip() and new.strip()}


def apply_rules(text, rules):
    for pattern, new in rules:
        text = pattern.sub(lambda _m, new=new: new, text)
    return text
