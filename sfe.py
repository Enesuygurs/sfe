import time
import threading
import queue
import os
import cv2
import numpy as np
import mss
import pytesseract
import deepl
import googletrans
import keyboard
import pystray
from PIL import Image
import re
from difflib import SequenceMatcher
from collections import deque
from config_manager import SETTINGS as AYARLAR, get_lang, get_resource_path, load_interface_language
from gui import GuiManager

gui_queue = queue.Queue()
is_paused = False
last_text = ""
context_buffer = deque()  # Bağlamlı çeviri için son kaynak satırları (DeepL context)
tray_icon = None
icon_running = None
icon_stopped = None
ocr_allowed = None

def filter_ocr_text(text):
    # Temizleme: Sadece harf, sayı, boşluk ve temel noktalama işaretlerini tut
    cleaned = re.sub(r'[^a-zA-Z0-9\s\.\!\?\,\'\"]', '', text)
    # Tekrarlayan karakterleri azalt (3+ aynı karakteri 2'ye düşür)
    cleaned = re.sub(r'(.)\1{2,}', r'\1\1', cleaned)
    cleaned = cleaned.strip()
    # Başındaki rakamları ve takip eden boşlukları kaldır
    cleaned = re.sub(r'^\d+\s*', '', cleaned)
    if not cleaned:
        return None
    
    # Kelime sayısı kontrolü kaldırıldı - kısa anlamlı metinlere izin ver
    
    # Özel karakter oranı kontrolü (kısa metinler için daha toleranslı)
    special_chars = sum(1 for c in cleaned if not c.isalnum() and not c.isspace())
    threshold = 0.5 if len(cleaned) < 10 else 0.3  # Kısa metinler için %50'ye kadar izin ver
    if len(cleaned) > 0 and special_chars / len(cleaned) > threshold:
        return None
    
    return cleaned

def register_hotkeys():
    keyboard.unhook_all()
    keyboard.add_hotkey(AYARLAR['durdur_devam_et'], toggle_pause)
    keyboard.add_hotkey(AYARLAR['programi_kapat'], quit_program)
    keyboard.add_hotkey(AYARLAR['alan_sec'], select_area_and_save)

def toggle_pause(*args):
    global is_paused
    is_paused = not is_paused
    if not is_paused:
        context_buffer.clear()  # Devam ettirildiğinde önceki bağlam geçersiz sayılır
    print(f"\n--- Çeviri {'DURDURULDU' if is_paused else 'BAŞLATILDI'} ---")
    gui_queue.put({'type': 'set_overlay', 'visible': not is_paused})
    update_tray_menu()

def quit_program(*args):
    if tray_icon: tray_icon.stop()
    gui_queue.put({'type': 'quit'})

def select_area_and_save():
    context_buffer.clear()  # Yeni alan seçildiğinde bağlam sıfırlanır
    should_resume_after = not is_paused
    if should_resume_after: toggle_pause()
    gui_queue.put({'type': 'open_selector', 'should_resume': should_resume_after})

def open_settings_window():
    gui_queue.put({'type': 'open_settings'})

def update_tray_menu():
    global tray_icon
    if not tray_icon: return
    if icon_stopped and icon_running:
        tray_icon.icon = icon_stopped if is_paused else icon_running
    pause_text = get_lang('menu_resume') if is_paused else get_lang('menu_pause')
    new_menu = pystray.Menu(
        pystray.MenuItem(pause_text, toggle_pause),
        pystray.MenuItem(get_lang('menu_select_area'), select_area_and_save),
        pystray.MenuItem(get_lang('menu_settings'), open_settings_window),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(get_lang('menu_exit'), quit_program)
    )
    tray_icon.title = get_lang('app_title')
    tray_icon.menu = new_menu

def main_translation_loop():
    global last_text
    with mss.mss() as sct:
        while True:
            try:
                if not ocr_allowed.is_set():
                    time.sleep(0.2)
                    continue

                if not is_paused:
                    print("-" * 30)
                    if not os.path.exists(AYARLAR['tesseract_yolu']):
                        if not is_paused: toggle_pause()
                        gui_queue.put({'type': 'show_message_error', 'title': get_lang('error_tesseract_path_title'), 'body': get_lang('error_tesseract_path_body')})
                        gui_queue.put({'type': 'open_settings'})
                        time.sleep(5)
                        continue

                    bolge = {'top': AYARLAR['top'], 'left': AYARLAR['left'], 'width': AYARLAR['width'], 'height': AYARLAR['height']}
                    if bolge['width'] < 10 or bolge['height'] < 10:
                        print("Tarama alanı seçilmemiş, bekleniyor...")
                        time.sleep(1)
                        continue

                    img = np.array(sct.grab(bolge))
                    isleme_modu = AYARLAR.get('isleme_modu', 'gri_esik')
                    print(f"Mod: {isleme_modu}")

                    if isleme_modu == 'renk_filtresi':
                        hsv_img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
                        hsv_img = cv2.cvtColor(hsv_img, cv2.COLOR_BGR2HSV)
                        lower_bound = np.array([AYARLAR['renk_alt_sinir_h'], AYARLAR['renk_alt_sinir_s'], AYARLAR['renk_alt_sinir_v']])
                        upper_bound = np.array([AYARLAR['renk_ust_sinir_h'], AYARLAR['renk_ust_sinir_s'], AYARLAR['renk_ust_sinir_v']])
                        mask = cv2.inRange(hsv_img, lower_bound, upper_bound)
                        islenmis_img = cv2.bitwise_not(mask)
                        print("İşlem: Renk filtresi uygulandı ve Tesseract için ters çevrildi.")
                    else:
                        gri_img = cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
                        ters_cevir = False
                        if AYARLAR['otomatik_ters_cevirme']:
                            h, w = gri_img.shape
                            kose_boyutu = min(h, w) // 4
                            kose_ortalamasi = np.mean([
                                gri_img[0:kose_boyutu, 0:kose_boyutu],
                                gri_img[0:kose_boyutu, w-kose_boyutu:w],
                                gri_img[h-kose_boyutu:h, 0:kose_boyutu],
                                gri_img[h-kose_boyutu:h, w-kose_boyutu:w]
                            ])
                            parlaklik_esigi = AYARLAR['otomatik_ters_cevirme_esigi']
                            print(f"Otomatik Ters Çevirme: Köşe parlaklığı = {kose_ortalamasi:.2f} (Eşik: {parlaklik_esigi})")
                            if kose_ortalamasi > parlaklik_esigi:
                                ters_cevir = True
                                print("İşlem: Açık zemin tespit edildi, Tesseract için ters çevirme (BINARY) uygulanacak.")
                            else:
                                print("İşlem: Koyu zemin tespit edildi, Tesseract için normal (BINARY_INV) uygulanacak.")
                        else:
                            print("İşlem: Otomatik ters çevirme kapalı.")

                        if isleme_modu == 'adaptif_esik':
                            # Uyarlamalı eşik düz zemini her zaman beyaza çeker; koyu zeminde açık yazıyı
                            # koyu yazıya çevirmek için gri görüntü önce tersine çevrilir (Tesseract: koyu yazı, açık zemin).
                            kaynak_img = gri_img if ters_cevir else cv2.bitwise_not(gri_img)
                            islenmis_img = cv2.adaptiveThreshold(kaynak_img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 11, 2)
                        else:
                            binary_type = cv2.THRESH_BINARY if ters_cevir else cv2.THRESH_BINARY_INV
                            _, islenmis_img = cv2.threshold(gri_img, AYARLAR['esik_degeri'], 255, binary_type)

                    # OCR ile metin çıkarımı ve güven kontrolü
                    data = pytesseract.image_to_data(islenmis_img, lang='eng', output_type=pytesseract.Output.DICT)
                    texts = data['text']
                    confidences = data['conf']
                    
                    # Geçerli güven skorlarını al (boşluklar -1, anlamlı metinler >0)
                    valid_confidences = [c for c in confidences if c > 0]
                    if valid_confidences:
                        avg_conf = sum(valid_confidences) / len(valid_confidences)
                        print(f"OCR Güven: {avg_conf:.1f}%")
                        if avg_conf < 70:
                            print("Filtre: OCR güven düşük, metin atlanıyor.")
                            time.sleep(AYARLAR['kontrol_araligi'])
                            continue
                    else:
                        print("Filtre: Geçerli OCR metni bulunamadı.")
                        time.sleep(AYARLAR['kontrol_araligi'])
                        continue
                    
                    okunan_metin = ' '.join([t for t in texts if t.strip()])
                    temiz_metin = okunan_metin.strip().replace('\n', ' ')
                    print(f"OCR Ham Sonuç: '{temiz_metin}'")

                    # Ek filtreleme: Gürültülü metinleri temizle ve doğrula
                    filtered_text = filter_ocr_text(temiz_metin)
                    if not filtered_text:
                        print("Filtre: Metin filtreden geçemedi, atlanıyor.")
                        time.sleep(AYARLAR['kontrol_araligi'])
                        continue
                    temiz_metin = filtered_text
                    print(f"OCR Filtrelenmiş Sonuç: '{temiz_metin}'")

                    if temiz_metin and len(temiz_metin) >= AYARLAR['kaynak_metin_min_uzunluk']:
                        print(f"Filtre: Minimum uzunluk ({AYARLAR['kaynak_metin_min_uzunluk']}) geçildi.")

                        benzerlik = SequenceMatcher(None, temiz_metin, last_text).ratio()
                        print(f"Benzerlik: {benzerlik:.2f} (Eşik: {AYARLAR['kaynak_metin_benzerlik_esigi']})")

                        if benzerlik < AYARLAR['kaynak_metin_benzerlik_esigi']:
                            print(">>> KARAR: YENİ METİN! Çeviriye gönderiliyor...")
                            last_text = temiz_metin
                            try:
                                if not is_paused:
                                    print(f"API'ye Gönderiliyor: '{temiz_metin}'")
                                    if AYARLAR['ceviri_servis'] == 'deepl':
                                        # DeepL için translator oluştur
                                        temp_translator = deepl.Translator(AYARLAR['api_anahtari'])
                                        baglam_k = max(0, int(AYARLAR.get('baglam_satir_sayisi', 2)))
                                        if baglam_k > 0 and context_buffer:
                                            # Önceki satırlar bağlam olarak gönderilir; bağlam çevrilmez ve ücretlendirilmez
                                            baglam = "\n".join(context_buffer)
                                            print(f"Bağlam ({len(context_buffer)} satır): '{baglam}'")
                                            cevirilmis = temp_translator.translate_text(temiz_metin, target_lang=AYARLAR['hedef_dil'], context=baglam)
                                        else:
                                            cevirilmis = temp_translator.translate_text(temiz_metin, target_lang=AYARLAR['hedef_dil'])
                                        ceviri_sonucu = cevirilmis.text
                                        # Başarılı çeviriden sonra kaynak satır tampona eklenir; en fazla k satır tutulur
                                        if baglam_k > 0:
                                            context_buffer.append(temiz_metin)
                                            while len(context_buffer) > baglam_k:
                                                context_buffer.popleft()
                                        else:
                                            context_buffer.clear()
                                    elif AYARLAR['ceviri_servis'] == 'google':
                                        # Google Translate için translator oluştur
                                        temp_translator = googletrans.Translator()
                                        hedef_dil_iso = AYARLAR['hedef_dil'].lower()
                                        cevirilmis = temp_translator.translate(temiz_metin, dest=hedef_dil_iso)
                                        ceviri_sonucu = cevirilmis.text
                                    else:
                                        ceviri_sonucu = temiz_metin  # fallback
                                    print(f"ÇEVİRİ SONUCU: '{ceviri_sonucu}'")
                                    if not is_paused:
                                        gui_queue.put({'type': 'update_text', 'text': ceviri_sonucu})
                            except Exception as e:
                                print(f"Çeviri hatası: {e}")
                                if not is_paused:
                                    gui_queue.put({'type': 'update_text', 'text': f"[{get_lang('error_translation')}]"})
                        else:
                            print(">>> KARAR: Benzer metin, çeviri atlanıyor.")

                time.sleep(AYARLAR['kontrol_araligi'])
            except Exception as e:
                print(f"Ana döngüde beklenmedik hata: {type(e).__name__} - {e}")
                time.sleep(2)

if __name__ == "__main__":
    ocr_allowed = threading.Event()
    ocr_allowed.set()

    pytesseract.pytesseract.tesseract_cmd = AYARLAR['tesseract_yolu']
    is_paused = not AYARLAR['baslangicta_baslat'] or AYARLAR['width'] < 10 or AYARLAR['height'] < 10

    hotkey_callbacks = {'register': register_hotkeys, 'update_tray': update_tray_menu, 'toggle': toggle_pause}

    gui_manager_thread = threading.Thread(target=lambda: GuiManager(gui_queue, hotkey_callbacks, ocr_allowed))
    gui_manager_thread.start()

    translation_thread = threading.Thread(target=main_translation_loop, daemon=True)
    translation_thread.start()

    gui_queue.put({'type': 'set_overlay', 'visible': not is_paused})

    register_hotkeys()

    try:
        icon_running = Image.open(get_resource_path("images/icon.png"))
        icon_stopped = Image.open(get_resource_path("images/stop.png"))
    except FileNotFoundError:
        print("HATA: İkon dosyaları bulunamadı!")
        icon_running = Image.new('RGB', (64, 64), color='red')
        icon_stopped = icon_running

    initial_icon = icon_stopped if is_paused else icon_running
    tray_icon = pystray.Icon(get_lang("app_title"), initial_icon, menu=pystray.Menu())

    update_tray_menu()

    print("Uygulama başlatıldı. Sistem tepsisi ikonunu kontrol edin.")
    tray_icon.run()

    os._exit(0)