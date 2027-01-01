import configparser
import json
import sys

import pytest

import config_manager as cfg

# main dalındaki sürümün yazdığı dosyanın birebir yapısı (anahtar uydurmadır)
OLD_CONFIG = """[Genel]
tesseract_yolu = C:/Program Files/Tesseract-OCR/tesseract.exe
api_anahtari = ornek-anahtar:fx
arayuz_dili = DE
hedef_dil = FR
baslangicta_baslat = False
ceviri_servis = deepl

[Bolge]
top = 1027
left = 687
width = 1153
height = 122

[OCR]
isleme_modu = renk_filtresi
esik_degeri = 150
otomatik_ters_cevirme = True
renk_alt_sinir_v = 84
renk_ust_sinir_s = 9

[Arayuz]
seffaflik = 0.7
ekran_ust_bosluk = 335
kontrol_araligi = 0.25
ceviri_omru = 4.0
kaynak_metin_benzerlik_esigi = 0.8
kaynak_metin_min_uzunluk = 1

[Kisayollar]
alan_sec = f8
durdur_devam_et = f9
programi_kapat = f10
"""


def test_defaults_from_report_are_unchanged():
    d = cfg.DEFAULTS
    assert (d['kaynak_metin_benzerlik_esigi'], d['kontrol_araligi']) == (0.8, 0.25)
    assert (d['alan_sec'], d['durdur_devam_et'], d['programi_kapat']) == ('f8', 'f9', 'f10')


def test_old_config_is_read_and_completed(config_dir):
    (config_dir / 'config.ini').write_text(OLD_CONFIG, encoding='utf-8')
    assert cfg.load_settings() is False
    s = cfg.SETTINGS
    assert (s['top'], s['left'], s['width'], s['height']) == (1027, 687, 1153, 122)
    assert s['api_anahtari'] == 'ornek-anahtar:fx' and s['hedef_dil'] == 'FR' and s['baslangicta_baslat'] is False
    assert s['renk_alt_sinir_v'] == 84 and s['ceviri_omru'] == 4.0
    assert s['kaynak_dil'] == 'eng' and s['anlik_ceviri'] == ''  # yeni anahtarlar varsayılan


def test_saved_file_is_readable_by_old_version(config_dir):
    """Dosya eski sürümün okuduğu bölüm/anahtar adlarını korur (main'e geri dönülebilir)."""
    (config_dir / 'config.ini').write_text(OLD_CONFIG, encoding='utf-8')
    cfg.load_settings()
    cfg.save_settings()
    old = configparser.ConfigParser()
    old.read(config_dir / 'config.ini', encoding='utf-8')
    assert old.get('Genel', 'api_anahtari') == 'ornek-anahtar:fx'
    assert old.getint('Bolge', 'top') == 1027 and old.getfloat('Arayuz', 'seffaflik') == 0.7
    assert old.getboolean('Genel', 'baslangicta_baslat') is False


def test_invalid_values_fall_back(config_dir):
    (config_dir / 'config.ini').write_text(
        '[Genel]\nceviri_servis = yok_boyle\n[OCR]\nesik_degeri = abc\nrenk_ust_sinir_v = 999\n[Arayuz]\nseffaflik = 0,5\n',
        encoding='utf-8')
    cfg.load_settings()
    assert cfg.SETTINGS['ceviri_servis'] == 'deepl' and cfg.SETTINGS['esik_degeri'] == 150
    assert cfg.SETTINGS['renk_ust_sinir_v'] == 255 and cfg.SETTINGS['seffaflik'] == 0.5


def test_corrupt_file_is_kept_aside(config_dir):
    (config_dir / 'config.ini').write_text('bu bir ini dosyasi degil', encoding='utf-8')
    assert cfg.load_settings() is True
    assert (config_dir / 'config.ini.bozuk').exists() and cfg.SETTINGS['hedef_dil'] == 'TR'


def test_settings_object_identity_is_stable(config_dir):
    ref = cfg.SETTINGS
    cfg.load_settings()
    cfg.reset_to_defaults()
    assert cfg.SETTINGS is ref


def test_multiline_and_percent_round_trip(config_dir):
    rules = 'a\\n => b\n# yorum\n%50 => yüzde 50'
    cfg.SETTINGS['kaynak_duzeltmeleri'] = rules
    cfg.save_settings()
    cfg.load_settings()
    assert cfg.SETTINGS['kaynak_duzeltmeleri'] == rules


def test_export_and_profile_never_contain_the_key(config_dir):
    cfg.SETTINGS['api_anahtari'] = 'cok-gizli-anahtar'
    target = config_dir / 'ayar.json'
    assert cfg.export_settings(str(target)) == (True, None)
    cfg.save_profile('Oyun: 1')
    for path in [target, *(config_dir / 'profiller').iterdir()]:
        assert 'cok-gizli-anahtar' not in path.read_text(encoding='utf-8')


def test_import_ignores_unknown_and_keeps_key(config_dir):
    cfg.SETTINGS['api_anahtari'] = 'eski'
    path = config_dir / 'x.json'
    path.write_text(json.dumps({'font_boyutu': 33, 'bilinmeyen': 1, 'seffaflik': 'xx', 'api_anahtari': ''}), encoding='utf-8')
    assert cfg.import_settings(str(path))[0]
    assert cfg.SETTINGS['font_boyutu'] == 33 and cfg.SETTINGS['api_anahtari'] == 'eski' and 'bilinmeyen' not in cfg.SETTINGS
    path.write_text('[1, 2]', encoding='utf-8')
    assert cfg.import_settings(str(path))[0] is False


def test_profiles(config_dir):
    cfg.SETTINGS.update(otomatik_alan=False, top=10, width=300, height=50, alan_sec='f2')
    name = cfg.save_profile('Oyun/1')
    assert cfg.list_profiles() == [name]
    cfg.SETTINGS.update(top=99, alan_sec='f8')
    cfg.load_profile(name)
    assert cfg.SETTINGS['top'] == 10 and cfg.SETTINGS['alan_sec'] == 'f8'  # kısayollar profile girmez
    cfg.delete_profile(name)
    assert cfg.list_profiles() == []
    with pytest.raises(ValueError):
        cfg.save_profile(' .. ')


@pytest.mark.skipif(sys.platform != 'win32', reason='DPAPI yalnızca Windows')
def test_protected_key(config_dir):
    cfg.SETTINGS.update(api_anahtari='gizli-anahtar-123', anahtari_koru=True)
    cfg.save_settings()
    assert 'gizli-anahtar-123' not in (config_dir / 'config.ini').read_text(encoding='utf-8')
    cfg.load_settings()
    assert cfg.SETTINGS['api_anahtari'] == 'gizli-anahtar-123'
    cfg.SETTINGS['anahtari_koru'] = False
    cfg.save_settings()
    text = (config_dir / 'config.ini').read_text(encoding='utf-8')
    assert 'gizli-anahtar-123' in text and cfg.PROTECTED_KEY not in text


def test_extra_regions_and_new_hotkey(config_dir):
    assert cfg.extra_regions('1,2,300,40;bozuk;5,6,7,8;-9,0,50,50') == [
        {'left': 1, 'top': 2, 'width': 300, 'height': 40}, {'left': -9, 'top': 0, 'width': 50, 'height': 50}]
    assert cfg.pack_regions(cfg.extra_regions('1,2,300,40')) == '1,2,300,40'
    with open(cfg.CONFIG_FILE, 'w', encoding='utf-8') as f:
        f.write('[Kisayollar]\nalan_sec = f7\n')
    cfg.load_settings()  # yeni kısayolun varsayılan tuşu, kullanıcının seçtiği tuşu ezmez
    assert cfg.SETTINGS['alan_sec'] == 'f7' and cfg.SETTINGS['alan_cevir'] == ''


def test_retired_settings_leave_no_secret_behind(config_dir):
    with open(cfg.CONFIG_FILE, 'w', encoding='utf-8') as f:
        f.write('[Genel]\nceviri_servis = libretranslate\nlibretranslate_adresi = http://x\nllm_anahtari = cok-gizli\nllm_anahtari_korumali = cok-gizli\nhedef_dil = DE\n')
    cfg.load_settings()
    assert cfg.SETTINGS['ceviri_servis'] == 'deepl' and cfg.SETTINGS['hedef_dil'] == 'DE'
    cfg.save_settings()
    text = open(cfg.CONFIG_FILE, encoding='utf-8').read()
    assert 'cok-gizli' not in text and 'libretranslate' not in text


def test_area_choice_of_older_settings():
    old = cfg.settle_area({'left': 5, 'top': 6, 'width': 300, 'height': 40})
    assert old['otomatik_alan'] is False and old['width'] == 300
    assert cfg.settle_area({'otomatik_alan': True, 'left': 5, 'top': 6, 'width': 300, 'height': 40})['width'] == 0
    assert 'otomatik_alan' not in cfg.settle_area({'width': 0, 'height': 0})
