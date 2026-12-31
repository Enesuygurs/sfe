"""Kaynak (OCR) dilleri, hizmet dil kodları ve Tesseract dil verisi yönetimi."""
import os
import shutil

import requests

# Tesseract kodu -> (ad, DeepL kaynak kodu, Google/LibreTranslate kodu)
SOURCE_LANGUAGES = {
    'eng': ('English', 'EN', 'en'),
    'tur': ('Türkçe', 'TR', 'tr'),
    'deu': ('Deutsch', 'DE', 'de'),
    'fra': ('Français', 'FR', 'fr'),
    'spa': ('Español', 'ES', 'es'),
    'ita': ('Italiano', 'IT', 'it'),
    'por': ('Português', 'PT', 'pt'),
    'nld': ('Nederlands', 'NL', 'nl'),
    'pol': ('Polski', 'PL', 'pl'),
    'rus': ('Русский', 'RU', 'ru'),
    'ukr': ('Українська', 'UK', 'uk'),
    'ara': ('العربية', 'AR', 'ar'),
    'jpn': ('日本語', 'JA', 'ja'),
    'kor': ('한국어', 'KO', 'ko'),
    'chi_sim': ('中文 (简体)', 'ZH', 'zh-CN'),
    'chi_tra': ('中文 (繁體)', 'ZH', 'zh-TW'),
}
_GOOGLE_TARGET = {'ZH-HANS': 'zh-CN', 'ZH-HANT': 'zh-TW', 'EN-US': 'en', 'EN-GB': 'en', 'PT-BR': 'pt', 'PT-PT': 'pt-PT',
                  'NB': 'no', 'HE': 'iw'}
_LIBRE_TARGET = {'ZH-HANS': 'zh-Hans', 'ZH-HANT': 'zh-Hant', 'EN-US': 'en', 'EN-GB': 'en', 'PT-BR': 'pt-BR', 'PT-PT': 'pt'}
_SYSTEM_TESSDATA = os.environ.get('TESSDATA_PREFIX')  # program değiştirmeden önceki değer
TESSDATA_URL = 'https://github.com/tesseract-ocr/tessdata_fast/raw/main/{lang}.traineddata'


def google_target(code):
    return _GOOGLE_TARGET.get(code, code.lower())


def libre_target(code):
    return _LIBRE_TARGET.get(code, code.lower())


def same_language(source, target):
    entry = SOURCE_LANGUAGES.get(source)
    return bool(entry) and entry[1] == target.split('-')[0] and entry[1] != 'ZH'


def tessdata_dirs(tesseract_path, data_dir):
    dirs = [os.path.join(data_dir, 'tessdata'), os.path.join(os.path.dirname(tesseract_path or ''), 'tessdata')]
    if _SYSTEM_TESSDATA:
        dirs.append(_SYSTEM_TESSDATA)
    return [d for d in dirs if os.path.isdir(d)]


def find_tessdata(lang, tesseract_path, data_dir):
    """Dil verisinin bulunduğu klasör; yoksa None."""
    return next((d for d in tessdata_dirs(tesseract_path, data_dir)
                 if os.path.isfile(os.path.join(d, lang + '.traineddata'))), None)


def installed_languages(tesseract_path, data_dir):
    return [lang for lang in SOURCE_LANGUAGES if find_tessdata(lang, tesseract_path, data_dir)]


def download_language(lang, data_dir, url=TESSDATA_URL, progress=None):
    """Dil verisini kullanıcının veri klasörüne indirir. Yarım inen dosya yerine konmaz."""
    if lang not in SOURCE_LANGUAGES:
        raise ValueError(lang)
    folder = os.path.join(data_dir, 'tessdata')
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, lang + '.traineddata')
    temp = path + '.part'
    try:
        with requests.get(url.format(lang=lang), stream=True, timeout=15) as response:
            response.raise_for_status()
            total = int(response.headers.get('Content-Length') or 0)
            done = 0
            with open(temp, 'wb') as f:
                for chunk in response.iter_content(1 << 16):
                    f.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        if done < 10_000 or (total and done != total):
            raise OSError('eksik dosya')
        shutil.move(temp, path)
        return path
    finally:
        if os.path.exists(temp):
            os.remove(temp)
