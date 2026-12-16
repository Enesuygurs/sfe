import tkinter as tk
from tkinter import ttk, messagebox, filedialog, colorchooser, font
from ttkthemes import ThemedTk
import queue
import keyboard
import time
import threading
import ctypes
import os
import sys
from config_manager import (SETTINGS as AYARLAR, get_lang, save_settings, load_interface_language,
                           get_key_from_value, SUPPORTED_TARGET_LANGUAGES as DESTEKLENEN_HEDEF_DILLER,
                           SUPPORTED_INTERFACE_LANGUAGES as DESTEKLENEN_ARAYUZ_DILLERI, get_resource_path)
from ocr_tester import OCRDetectionTool

class CaptureOverlay(tk.Toplevel):
    """Semi-transparent overlay that darkens the OCR capture region without blocking clicks."""

    def __init__(self, master):
        super().__init__(master)
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg="#000000")
        self.attributes("-topmost", True)
        self._current_opacity = None
        self._clickthrough_enabled = False
        self._desired_visible = False
        # Transparent color aynı arka plan rengine ayarla (tüm pixeller geçirgen)
        try:
            self.attributes("-transparentcolor", "#000000")
        except tk.TclError:
            pass
        self.after(0, self._initialize_window)

    def _initialize_window(self):
        self.update_idletasks()
        self._apply_clickthrough()
        self.update_region()

    def _apply_clickthrough(self):
        if self._clickthrough_enabled or os.name != "nt":
            return
        try:
            self.update_idletasks()
            hwnd = self.winfo_id()
            if not hwnd:
                print("Click-through: hwnd alınamadı")
                return
            
            GWL_EXSTYLE = -20
            WS_EX_LAYERED = 0x00080000
            WS_EX_TRANSPARENT = 0x00000020
            
            current_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            new_style = current_style | WS_EX_LAYERED | WS_EX_TRANSPARENT
            result = ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
            
            if result == 0:
                error_code = ctypes.get_last_error()
                print(f"SetWindowLongW başarısız (error: {error_code})")
                return
            
            self._clickthrough_enabled = True
            print(f"Click-through etkinleştirildi: hwnd={hwnd}")
        except Exception as exc:
            print(f"Overlay click-through ayarlanamadı: {type(exc).__name__}: {exc}")

    def _apply_opacity(self):
        opacity = max(0.0, min(1.0, AYARLAR.get('tarama_arkaplan_opaklik', 0.55)))
        if opacity == self._current_opacity:
            return
        self._current_opacity = opacity
        self.attributes("-alpha", opacity)
        if os.name == 'nt':
            try:
                self.update_idletasks()
                hwnd = self.winfo_id()
                if not hwnd:
                    return
                
                LWA_ALPHA = 0x00000002
                alpha_value = int(opacity * 255)
                result = ctypes.windll.user32.SetLayeredWindowAttributes(hwnd, 0, alpha_value, LWA_ALPHA)
                if result:
                    print(f"Layered window alpha ayarlandı: {alpha_value}")
            except Exception as exc:
                print(f"Opacity ayarlanamadı: {type(exc).__name__}: {exc}")

    def update_region(self):
        self._apply_clickthrough()
        self._apply_opacity()
        width = AYARLAR.get('width', 0)
        height = AYARLAR.get('height', 0)
        left = AYARLAR.get('left', 0)
        top = AYARLAR.get('top', 0)
        if width < 10 or height < 10:
            self.withdraw()
            return
        if not self._desired_visible:
            self.withdraw()
            return
        self.geometry(f"{width}x{height}+{left}+{top}")
        self.deiconify()
        self.lift()

    def hide(self):
        self._desired_visible = False
        self.withdraw()

    def set_active(self, is_active):
        self._desired_visible = bool(is_active)
        if not self._desired_visible:
            self.withdraw()
            return
        self.update_region()

    def is_active(self):
        return self._desired_visible

class GuiManager:
    def __init__(self, gui_queue, hotkey_callbacks, ocr_event):
        self.gui_queue = gui_queue
        self.hotkey_callbacks = hotkey_callbacks
        self.ocr_event = ocr_event
        self.root = ThemedTk(theme="arc")
        self.root.withdraw()
        self.capture_overlay = CaptureOverlay(self.root)
        self.overlay = OverlayGUI(self.root)
        self.settings_window = None
        self.overlay_visible = False
        self.root.after(200, self.capture_overlay.update_region)
        self.root.after(100, self.process_queue)
        self.root.mainloop()

    def process_queue(self):
        try:
            message = self.gui_queue.get(0)
            msg_type = message.get('type')
            if msg_type == 'update_text':
                self.overlay.add_translation(message.get('text'))
            elif msg_type == 'open_settings':
                self.open_settings_window()
            elif msg_type == 'open_selector':
                should_resume = message.get('should_resume', False)
                if self.capture_overlay: self.capture_overlay.hide()
                selector = AreaSelector(self.root)
                self.root.wait_window(selector)
                if self.capture_overlay: self.capture_overlay.set_active(self.overlay_visible)
                if should_resume:
                    self.hotkey_callbacks['toggle']()
            elif msg_type == 'set_overlay':
                self.overlay_visible = bool(message.get('visible', False))
                if self.capture_overlay: self.capture_overlay.set_active(self.overlay_visible)
            elif msg_type == 'show_message_info':
                messagebox.showinfo(message.get('title'), message.get('body'))
            elif msg_type == 'show_message_error':
                messagebox.showerror(message.get('title'), message.get('body'))
            elif msg_type == 'quit':
                self.root.quit()
                self.root.destroy()
                return
        except queue.Empty:
            pass
        self.root.after(100, self.process_queue)

    def open_settings_window(self):
        if self.settings_window and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        self.settings_window = SettingsWindow(self.root, self.overlay, self.capture_overlay, self.hotkey_callbacks, self.ocr_event)
        self.root.wait_window(self.settings_window)
        self.settings_window = None

class SettingsWindow(tk.Toplevel):
    def __init__(self, master, overlay_ref, capture_overlay, hotkey_callbacks, ocr_event):
        super().__init__(master)
        self.overlay = overlay_ref
        self.capture_overlay = capture_overlay
        self.hotkey_callbacks = hotkey_callbacks
        self.ocr_event = ocr_event
        
        # Pencereyi geçici olarak şeffaf yap
        self.attributes("-alpha", 0)
        
        self.title(get_lang('settings_window_title'))
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.transient(master)
        self.grab_set()
        try:
            icon_path = get_resource_path('images/icon.png')
            self.iconphoto(False, tk.PhotoImage(file=icon_path))
        except Exception as e: print(f"HATA: icon.png yüklenemedi: {e}")

        self.var_tesseract = tk.StringVar(self, value=AYARLAR['tesseract_yolu'])
        self.var_api_key = tk.StringVar(self, value=AYARLAR['api_anahtari'])
        self.var_hedef_dil = tk.StringVar(self, value=get_key_from_value(DESTEKLENEN_HEDEF_DILLER, AYARLAR['hedef_dil']))
        self.var_arayuz_dili = tk.StringVar(self, value=DESTEKLENEN_ARAYUZ_DILLERI.get(AYARLAR['arayuz_dili']))
        self.var_baslangicta_baslat = tk.BooleanVar(self, value=AYARLAR['baslangicta_baslat'])
        self.var_ceviri_servis = tk.StringVar(self, value=AYARLAR['ceviri_servis'])
        self.var_font_ailesi = tk.StringVar(self, value=AYARLAR['font_ailesi'])
        self.var_font_boyutu = tk.StringVar(self, value=str(AYARLAR['font_boyutu']))
        self.var_font_kalin = tk.BooleanVar(self, value=AYARLAR['font_kalin'])
        self.var_font_italik = tk.BooleanVar(self, value=AYARLAR['font_italik'])
        self.var_font_alti_cizili = tk.BooleanVar(self, value=AYARLAR['font_alti_cizili'])
        self.var_font_rengi = tk.StringVar(self, value=AYARLAR['font_rengi'])
        self.var_bg_rengi = tk.StringVar(self, value=AYARLAR['arka_plan_rengi'])
        self.var_seffaflik = tk.StringVar(self, value=str(AYARLAR['seffaflik']))
        self.var_ust_bosluk = tk.StringVar(self, value=str(AYARLAR['ekran_ust_bosluk']))
        self.var_kontrol_araligi = tk.StringVar(self, value=str(AYARLAR['kontrol_araligi']))
        self.var_ceviri_omru = tk.StringVar(self, value=str(AYARLAR['ceviri_omru']))
        self.var_kaynak_benzerlik_esigi = tk.StringVar(self, value=str(AYARLAR['kaynak_metin_benzerlik_esigi']))
        self.var_kaynak_min_uzunluk = tk.StringVar(self, value=str(AYARLAR['kaynak_metin_min_uzunluk']))
        self.var_baglam_satir = tk.StringVar(self, value=str(AYARLAR.get('baglam_satir_sayisi', 2)))
        self.var_isleme_modu = tk.StringVar(self, value=AYARLAR['isleme_modu'])
        self.var_esik_degeri = tk.StringVar(self, value=str(AYARLAR['esik_degeri']))
        self.var_otomatik_ters_cevirme = tk.BooleanVar(self, value=AYARLAR['otomatik_ters_cevirme'])
        self.var_otomatik_ters_cevirme_esigi = tk.StringVar(self, value=str(AYARLAR['otomatik_ters_cevirme_esigi']))
        self.var_h_min = tk.StringVar(self, value=str(AYARLAR['renk_alt_sinir_h']))
        self.var_s_min = tk.StringVar(self, value=str(AYARLAR['renk_alt_sinir_s']))
        self.var_v_min = tk.StringVar(self, value=str(AYARLAR['renk_alt_sinir_v']))
        self.var_h_max = tk.StringVar(self, value=str(AYARLAR['renk_ust_sinir_h']))
        self.var_s_max = tk.StringVar(self, value=str(AYARLAR['renk_ust_sinir_s']))
        self.var_v_max = tk.StringVar(self, value=str(AYARLAR['renk_ust_sinir_v']))
        self.var_alan_sec = tk.StringVar(self, value=AYARLAR['alan_sec'])
        self.var_durdur_devam = tk.StringVar(self, value=AYARLAR['durdur_devam_et'])
        self.var_kapat = tk.StringVar(self, value=AYARLAR['programi_kapat'])

        self.setup_ui()

    def setup_ui(self):
        self.validate_integer = (self.register(lambda P: P.isdigit() or P == ""), '%P')
        self.validate_float = (self.register(self.sadece_ondalikli), '%P')
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(pady=10, padx=10, expand=True, fill="both")

        self.populate_general_tab(self.create_tab('settings_tab_general'))
        self.populate_ocr_tab(self.create_tab('settings_tab_ocr'))
        self.populate_interface_tab(self.create_tab('settings_tab_interface'))
        self.populate_hotkeys_tab(self.create_tab('settings_tab_hotkeys'))

        button_frame = ttk.Frame(self)
        button_frame.pack(padx=10, pady=(0, 10), fill='x')
        ttk.Button(button_frame, text=get_lang('settings_button_export'), command=self.export_settings).pack(side='left', padx=5)
        ttk.Button(button_frame, text=get_lang('settings_button_import'), command=self.import_settings).pack(side='left', padx=5)
        ttk.Button(button_frame, text=get_lang('settings_button_reset'), command=self.reset_settings).pack(side='left', padx=5)
        ttk.Button(button_frame, text=get_lang('settings_button_save'), command=self.kaydet).pack(side='right', padx=5)
        ttk.Button(button_frame, text=get_lang('settings_button_cancel'), command=self.destroy).pack(side='right')

        # Pencereyi ekranın ortasında konumlandır
        self.update_idletasks()
        self.update()
        width = self.winfo_width()
        height = self.winfo_height()
        x = (self.winfo_screenwidth() // 2) - (width // 2)
        y = (self.winfo_screenheight() // 2) - (height // 2)
        self.geometry(f'{width}x{height}+{x}+{y}')
        
        # Pencereyi görünür yap
        self.attributes("-alpha", 1)

    def sadece_ondalikli(self, val):
        if val == "" or val == ".": return True
        try: float(val); return True
        except ValueError: return False

    def create_tab(self, lang_key):
        frame = ttk.Frame(self.notebook, padding="10"); self.notebook.add(frame, text=get_lang(lang_key)); return frame

    def populate_general_tab(self, frame):
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text=get_lang('settings_tesseract_path')).grid(row=0, column=0, sticky='w', padx=5, pady=5)
        ttk.Entry(frame, textvariable=self.var_tesseract).grid(row=0, column=1, sticky='ew', padx=5, pady=5)
        ttk.Button(frame, text=get_lang('settings_button_browse'), command=lambda: self.dosya_sec(self.var_tesseract)).grid(row=0, column=2, sticky='ew', padx=5, pady=5)

        ttk.Label(frame, text=get_lang('settings_deepl_api_key')).grid(row=1, column=0, sticky='w', padx=5, pady=5)
        ttk.Entry(frame, textvariable=self.var_api_key, show="*").grid(row=1, column=1, columnspan=2, sticky='ew', padx=5, pady=5)

        ttk.Label(frame, text=get_lang('settings_translation_service')).grid(row=2, column=0, sticky='w', padx=5, pady=5)
        ttk.Combobox(frame, textvariable=self.var_ceviri_servis, values=['deepl', 'google'], state="readonly").grid(row=2, column=1, columnspan=2, sticky='ew', padx=5, pady=5)

        ttk.Label(frame, text=get_lang('settings_target_language')).grid(row=3, column=0, sticky='w', padx=5, pady=5)
        ttk.Combobox(frame, textvariable=self.var_hedef_dil, values=list(DESTEKLENEN_HEDEF_DILLER.keys()), state="readonly").grid(row=3, column=1, columnspan=2, sticky='ew', padx=5, pady=5)

        ttk.Label(frame, text=get_lang('settings_interface_language')).grid(row=4, column=0, sticky='w', padx=5, pady=5)
        ttk.Combobox(frame, textvariable=self.var_arayuz_dili, values=list(DESTEKLENEN_ARAYUZ_DILLERI.values()), state="readonly").grid(row=4, column=1, columnspan=2, sticky='ew', padx=5, pady=5)

        ttk.Label(frame, text=get_lang('settings_scan_interval')).grid(row=5, column=0, sticky='w', padx=5, pady=5)
        ttk.Entry(frame, textvariable=self.var_kontrol_araligi, validate="key", validatecommand=self.validate_float).grid(row=5, column=1, columnspan=2, sticky='ew', padx=5, pady=5)

        ttk.Label(frame, text=get_lang('settings_source_similarity_threshold')).grid(row=6, column=0, sticky='w', padx=5, pady=5)
        ttk.Entry(frame, textvariable=self.var_kaynak_benzerlik_esigi, validate="key", validatecommand=self.validate_float).grid(row=6, column=1, columnspan=2, sticky='ew', padx=5, pady=5)

        ttk.Label(frame, text=get_lang('settings_source_min_length')).grid(row=7, column=0, sticky='w', padx=5, pady=5)
        ttk.Entry(frame, textvariable=self.var_kaynak_min_uzunluk, validate="key", validatecommand=self.validate_integer).grid(row=7, column=1, columnspan=2, sticky='ew', padx=5, pady=5)

        ttk.Label(frame, text=get_lang('settings_context_lines')).grid(row=8, column=0, sticky='w', padx=5, pady=5)
        ttk.Entry(frame, textvariable=self.var_baglam_satir, validate="key", validatecommand=self.validate_integer).grid(row=8, column=1, columnspan=2, sticky='ew', padx=5, pady=5)

        ttk.Checkbutton(frame, text=get_lang('settings_start_on_launch'), variable=self.var_baslangicta_baslat).grid(row=9, column=0, columnspan=3, sticky='w', padx=5, pady=10)

    def populate_ocr_tab(self, frame):
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text=get_lang('settings_ocr_mode')).grid(row=0, column=0, sticky='w', pady=5, padx=5)
        modlar = ["gri_esik", "adaptif_esik", "renk_filtresi"]
        ttk.Combobox(frame, textvariable=self.var_isleme_modu, values=modlar, state="readonly").grid(row=0, column=1, sticky='ew', columnspan=2, pady=5, padx=5)

        lf_gri = ttk.LabelFrame(frame, text=get_lang('settings_ocr_grayscale_threshold'))
        lf_gri.grid(row=1, column=0, columnspan=3, sticky='ew', padx=5, pady=(10,5))
        ttk.Checkbutton(lf_gri, text=get_lang('settings_ocr_auto_invert'), variable=self.var_otomatik_ters_cevirme).pack(side='left', padx=5)

        invert_threshold_frame = ttk.Frame(lf_gri)
        invert_threshold_frame.pack(side='left', fill='x', expand=True, padx=5)
        ttk.Label(invert_threshold_frame, text=get_lang('settings_ocr_auto_invert_threshold')).pack(side='left')
        ttk.Scale(invert_threshold_frame, from_=0, to=255, orient='horizontal', variable=self.var_otomatik_ters_cevirme_esigi).pack(side='left', fill='x', expand=True, padx=5)
        ttk.Label(invert_threshold_frame, textvariable=self.var_otomatik_ters_cevirme_esigi, width=3).pack(side='left')

        ttk.Label(lf_gri, text=get_lang('settings_ocr_threshold_value')).pack(side='left', padx=(10,5), pady=5)
        ttk.Entry(lf_gri, textvariable=self.var_esik_degeri, width=5, validate="key", validatecommand=self.validate_integer).pack(side='left', padx=5, pady=5)

        lf_renk = ttk.LabelFrame(frame, text=get_lang('settings_ocr_color_filter'))
        lf_renk.grid(row=2, column=0, columnspan=3, sticky='ew', padx=5, pady=5)
        ttk.Label(lf_renk, text=get_lang('settings_ocr_hsv_guide')).pack(fill='x', padx=5, pady=(0,5))

        hsv_frame = ttk.Frame(lf_renk)
        hsv_frame.pack(fill='x', expand=True, padx=5, pady=5)

        hsv_frame.columnconfigure(1, weight=1)
        hsv_frame.columnconfigure(2, weight=1)
        hsv_frame.columnconfigure(3, weight=1)

        ttk.Label(hsv_frame, text="").grid(row=0, column=0)
        ttk.Label(hsv_frame, text="H (Renk)").grid(row=0, column=1)
        ttk.Label(hsv_frame, text="S (Doygunluk)").grid(row=0, column=2)
        ttk.Label(hsv_frame, text="V (Parlaklık)").grid(row=0, column=3)

        ttk.Label(hsv_frame, text=get_lang('settings_ocr_lower_bound')).grid(row=1, column=0, sticky='w')
        ttk.Entry(hsv_frame, textvariable=self.var_h_min, width=5, validate="key", validatecommand=self.validate_integer).grid(row=1, column=1, sticky='ew')
        ttk.Entry(hsv_frame, textvariable=self.var_s_min, width=5, validate="key", validatecommand=self.validate_integer).grid(row=1, column=2, sticky='ew', padx=5)
        ttk.Entry(hsv_frame, textvariable=self.var_v_min, width=5, validate="key", validatecommand=self.validate_integer).grid(row=1, column=3, sticky='ew')

        ttk.Label(hsv_frame, text=get_lang('settings_ocr_upper_bound')).grid(row=2, column=0, sticky='w')
        ttk.Entry(hsv_frame, textvariable=self.var_h_max, width=5, validate="key", validatecommand=self.validate_integer).grid(row=2, column=1, sticky='ew')
        ttk.Entry(hsv_frame, textvariable=self.var_s_max, width=5, validate="key", validatecommand=self.validate_integer).grid(row=2, column=2, sticky='ew', padx=5)
        ttk.Entry(hsv_frame, textvariable=self.var_v_max, width=5, validate="key", validatecommand=self.validate_integer).grid(row=2, column=3, sticky='ew')

        ttk.Button(frame, text=get_lang('settings_ocr_live_preview'), command=self.canli_onizleme_baslat).grid(row=3, column=0, columnspan=3, pady=(10,0), sticky='ew', padx=5)

    def populate_interface_tab(self, frame):
        frame.columnconfigure(1, weight=1)

        ttk.Label(frame, text=get_lang('settings_font_family')).grid(row=0, column=0, sticky='w', padx=5, pady=5)
        font_combo = ttk.Combobox(frame, textvariable=self.var_font_ailesi, values=sorted(font.families()), state='readonly')
        font_combo.grid(row=0, column=1, columnspan=2, sticky='ew', padx=5, pady=5)

        font_style_frame = ttk.Frame(frame)
        font_style_frame.grid(row=1, column=0, columnspan=3, sticky='w', padx=5, pady=5)

        ttk.Label(font_style_frame, text=get_lang('settings_font_size')).pack(side='left', padx=(0,5))
        ttk.Entry(font_style_frame, textvariable=self.var_font_boyutu, width=5, validate="key", validatecommand=self.validate_integer).pack(side='left')

        style_container = ttk.Frame(font_style_frame)
        style_container.pack(side='left', padx=(20,0))
        ttk.Checkbutton(style_container, text=get_lang('settings_font_bold'), variable=self.var_font_kalin).pack(side='left', padx=5)
        ttk.Checkbutton(style_container, text=get_lang('settings_font_italic'), variable=self.var_font_italik).pack(side='left', padx=5)
        ttk.Checkbutton(style_container, text=get_lang('settings_font_underline'), variable=self.var_font_alti_cizili).pack(side='left', padx=5)

        ttk.Label(frame, text=get_lang('settings_font_color')).grid(row=2, column=0, sticky='w', padx=5, pady=5); ttk.Entry(frame, textvariable=self.var_font_rengi).grid(row=2, column=1, sticky='ew', padx=5, pady=5); ttk.Button(frame, text="...", command=lambda v=self.var_font_rengi: self.renk_sec(v), width=3).grid(row=2, column=2, sticky='ew', padx=(0,5), pady=5)
        ttk.Label(frame, text=get_lang('settings_bg_color')).grid(row=3, column=0, sticky='w', padx=5, pady=5); ttk.Entry(frame, textvariable=self.var_bg_rengi).grid(row=3, column=1, sticky='ew', padx=5, pady=5); ttk.Button(frame, text="...", command=lambda v=self.var_bg_rengi: self.renk_sec(v), width=3).grid(row=3, column=2, sticky='ew', padx=(0,5), pady=5)
        ttk.Label(frame, text=get_lang('settings_opacity')).grid(row=4, column=0, sticky='w', padx=5, pady=5); ttk.Entry(frame, textvariable=self.var_seffaflik, validate="key", validatecommand=self.validate_float).grid(row=4, column=1, columnspan=2, sticky='ew', padx=5, pady=5)
        ttk.Label(frame, text=get_lang('settings_top_margin')).grid(row=5, column=0, sticky='w', padx=5, pady=5); ttk.Entry(frame, textvariable=self.var_ust_bosluk, validate="key", validatecommand=self.validate_integer).grid(row=5, column=1, columnspan=2, sticky='ew', padx=5, pady=5)
        ttk.Label(frame, text=get_lang('settings_translation_lifespan')).grid(row=6, column=0, sticky='w', padx=5, pady=5); ttk.Entry(frame, textvariable=self.var_ceviri_omru, validate="key", validatecommand=self.validate_float).grid(row=6, column=1, columnspan=2, sticky='ew', padx=5, pady=5)

    def populate_hotkeys_tab(self, frame):
        self.create_hotkey_entry(frame, 'settings_hotkey_select', self.var_alan_sec, 0); self.create_hotkey_entry(frame, 'settings_hotkey_pause', self.var_durdur_devam, 1); self.create_hotkey_entry(frame, 'settings_hotkey_exit', self.var_kapat, 2)
        ttk.Label(frame, text=get_lang('settings_hotkey_info')).grid(row=3, column=0, columnspan=3, sticky='w', padx=5, pady=10)

    def create_hotkey_entry(self, parent, lang_key, var, row):
        parent.columnconfigure(1, weight=1)
        ttk.Label(parent, text=get_lang(lang_key)).grid(row=row, column=0, sticky='w', padx=5, pady=5)
        entry = ttk.Entry(parent, textvariable=var, state="readonly", justify='center')
        entry.grid(row=row, column=1, sticky='ew', pady=5, padx=5)
        entry.bind("<Button-1>", lambda e, v=var: self.dinlemeyi_baslat(v))

    def dinlemeyi_baslat(self, var):
        var.set("..."); self.update_idletasks()
        try:
            event = keyboard.read_event(suppress=True)
            if event.event_type == keyboard.KEY_DOWN: var.set(event.name)
        except: pass

    def dosya_sec(self, var):
        filepath = filedialog.askopenfilename(title="Tesseract.exe Seç", filetypes=[("Executable", "*.exe")]);
        if filepath: var.set(filepath)

    def renk_sec(self, var):
        try: self.winfo_rgb(var.get())
        except tk.TclError: var.set("#ffffff")
        renk = colorchooser.askcolor(title=get_lang('settings_color_picker_title'), initialcolor=var.get())
        if renk and renk[1]: var.set(renk[1])

    def canli_onizleme_baslat(self):
        bolge = {'top': AYARLAR['top'], 'left': AYARLAR['left'], 'width': AYARLAR['width'], 'height': AYARLAR['height']}
        if bolge['width'] < 10 or bolge['height'] < 10:
            messagebox.showwarning(get_lang('warning_title_no_area'), get_lang('warning_body_no_area_preview'), parent=self)
            return

        self.withdraw()
        self.ocr_event.clear()
        self.master.after(150, lambda: self.launch_preview_thread(bolge))

    def launch_preview_thread(self, bolge):
        arac = OCRDetectionTool(bolge)
        preview_thread = threading.Thread(target=arac.run, daemon=True)
        preview_thread.start()
        self.master.after(200, self.check_preview_thread, preview_thread)

    def check_preview_thread(self, thread):
        if thread.is_alive():
            self.master.after(200, self.check_preview_thread, thread)
        else:
            self.ocr_event.set()
            self.deiconify()
            self.lift()
            self.focus_force()

    def export_settings(self):
        from config_manager import export_settings
        file_path = filedialog.asksaveasfilename(
            title=get_lang('settings_export_title'),
            defaultextension=".json",
            filetypes=[(get_lang('settings_export_file_filter'), "*.json")]
        )
        if file_path:
            success, error = export_settings(file_path)
            if success:
                messagebox.showinfo(get_lang('app_title'), get_lang('settings_export_success'), parent=self)
            else:
                messagebox.showerror(get_lang('app_title'), get_lang('settings_export_error', error=error), parent=self)

    def import_settings(self):
        from config_manager import import_settings
        file_path = filedialog.askopenfilename(
            title=get_lang('settings_import_title'),
            filetypes=[(get_lang('settings_import_file_filter'), "*.json")]
        )
        if file_path:
            success, error = import_settings(file_path)
            if success:
                messagebox.showinfo(get_lang('app_title'), get_lang('settings_import_success'), parent=self)
                # Otomatik yeniden başlatma
                self.restart_application()
            else:
                messagebox.showerror(get_lang('app_title'), get_lang('settings_import_error', error=error), parent=self)

    def reset_settings(self):
        from config_manager import reset_to_defaults
        # Onay iste
        if not messagebox.askyesno(get_lang('settings_reset_title'), get_lang('settings_reset_confirm'), parent=self):
            return
        
        success, error = reset_to_defaults()
        if success:
            messagebox.showinfo(get_lang('app_title'), get_lang('settings_reset_success'), parent=self)
            # Otomatik yeniden başlatma
            self.restart_application()
        else:
            messagebox.showerror(get_lang('app_title'), get_lang('settings_reset_error', error=error), parent=self)

    def restart_application(self):
        """Uygulamayı yeniden başlatır"""
        try:
            # Mevcut süreci yeniden başlat
            os.execl(sys.executable, sys.executable, *sys.argv)
        except Exception as e:
            print(f"Yeniden başlatma hatası: {e}")
            # Fallback: Sadece pencereyi kapat
            self.destroy()

    def kaydet(self):
        hotkeys = [self.var_alan_sec.get(), self.var_durdur_devam.get(), self.var_kapat.get()]
        if len(hotkeys) != len(set(hotkeys)):
            messagebox.showerror(get_lang("error_title_hotkey_conflict"), get_lang("error_body_hotkey_conflict"), parent=self)
            return
        try:
            seffaflik_degeri = float(self.var_seffaflik.get())
            if not (0.1 <= seffaflik_degeri <= 1.0):
                messagebox.showerror(get_lang("error_title_invalid_value"), get_lang("error_body_opacity_range"), parent=self); return
        except ValueError:
            messagebox.showerror(get_lang("error_title_invalid_value"), get_lang("error_body_opacity_invalid"), parent=self); return
        yeni_font_rengi, yeni_bg_rengi = self.var_font_rengi.get(), self.var_bg_rengi.get()
        try: self.winfo_rgb(yeni_font_rengi)
        except tk.TclError: messagebox.showerror(get_lang("error_title_invalid_value"), get_lang("error_body_font_color_invalid", color=yeni_font_rengi), parent=self); return
        try: self.winfo_rgb(yeni_bg_rengi)
        except tk.TclError: messagebox.showerror(get_lang("error_title_invalid_value"), get_lang("error_body_bg_color_invalid", color=yeni_bg_rengi), parent=self); return
        try:
            benzerlik_esigi = float(self.var_kaynak_benzerlik_esigi.get())
            if not (0.1 <= benzerlik_esigi <= 1.0):
                messagebox.showerror(get_lang("error_title_invalid_value"), get_lang("error_body_similarity_range"), parent=self); return
        except ValueError:
            messagebox.showerror(get_lang("error_title_invalid_value"), get_lang("error_body_similarity_invalid"), parent=self); return

        eski_ayarlar = AYARLAR.copy()
        yeni_ayarlar = {
            'baslangicta_baslat': self.var_baslangicta_baslat.get(), 'tesseract_yolu': self.var_tesseract.get(), 'api_anahtari': self.var_api_key.get(),
            'hedef_dil': DESTEKLENEN_HEDEF_DILLER.get(self.var_hedef_dil.get()), 'arayuz_dili': get_key_from_value(DESTEKLENEN_ARAYUZ_DILLERI, self.var_arayuz_dili.get()),
            'ceviri_servis': self.var_ceviri_servis.get(),
            'font_ailesi': self.var_font_ailesi.get(),
            'font_boyutu': int(self.var_font_boyutu.get()),
            'font_kalin': self.var_font_kalin.get(),
            'font_italik': self.var_font_italik.get(),
            'font_alti_cizili': self.var_font_alti_cizili.get(),
            'font_rengi': yeni_font_rengi, 'arka_plan_rengi': yeni_bg_rengi,
            'seffaflik': float(self.var_seffaflik.get()), 'ekran_ust_bosluk': int(self.var_ust_bosluk.get()), 'kontrol_araligi': float(self.var_kontrol_araligi.get()),
            'ceviri_omru': float(self.var_ceviri_omru.get()), 'kaynak_metin_benzerlik_esigi': float(self.var_kaynak_benzerlik_esigi.get()), 'kaynak_metin_min_uzunluk': int(self.var_kaynak_min_uzunluk.get()),
            'baglam_satir_sayisi': min(5, max(0, int(self.var_baglam_satir.get() or 0))),
            'isleme_modu': self.var_isleme_modu.get(), 'esik_degeri': int(self.var_esik_degeri.get()),
            'otomatik_ters_cevirme': self.var_otomatik_ters_cevirme.get(), 'otomatik_ters_cevirme_esigi': int(float(self.var_otomatik_ters_cevirme_esigi.get())),
            'renk_alt_sinir_h': int(self.var_h_min.get()), 'renk_alt_sinir_s': int(self.var_s_min.get()), 'renk_alt_sinir_v': int(self.var_v_min.get()),
            'renk_ust_sinir_h': int(self.var_h_max.get()), 'renk_ust_sinir_s': int(self.var_s_max.get()), 'renk_ust_sinir_v': int(self.var_v_max.get()),
            'alan_sec': self.var_alan_sec.get(), 'durdur_devam_et': self.var_durdur_devam.get(), 'programi_kapat': self.var_kapat.get()
        }
        AYARLAR.update(yeni_ayarlar)
        save_settings()
        if self.overlay.winfo_exists(): self.overlay.apply_settings()
        if self.capture_overlay: self.capture_overlay.set_active(self.capture_overlay.is_active())
        yeni_kisayollar = (AYARLAR['durdur_devam_et'], AYARLAR['programi_kapat'], AYARLAR['alan_sec'])
        eski_kisayollar = (eski_ayarlar['durdur_devam_et'], eski_ayarlar['programi_kapat'], eski_ayarlar['alan_sec'])
        if yeni_kisayollar != eski_kisayollar: self.hotkey_callbacks['register']()
        if eski_ayarlar['arayuz_dili'] != AYARLAR['arayuz_dili']:
            load_interface_language(AYARLAR['arayuz_dili']); self.hotkey_callbacks['update_tray']()
        messagebox.showinfo(get_lang('app_title'), get_lang('info_settings_saved_body'), parent=self); self.destroy()

class AreaSelector(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.attributes("-fullscreen", True)
        self.attributes("-alpha", 0.3)
        self.configure(bg='grey')
        self.attributes("-topmost", True)
        self.focus_force()
        self.bind("<Button-1>", self.on_mouse_press)
        self.bind("<B1-Motion>", self.on_mouse_drag)
        self.bind("<ButtonRelease-1>", self.on_mouse_release)
        self.bind("<Escape>", lambda e: self.destroy())
        self.canvas = tk.Canvas(self, cursor="cross", bg="grey", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.rect = None
        self.start_x = None
        self.start_y = None

    def on_mouse_press(self, event):
        self.start_x = self.canvas.canvasx(event.x)
        self.start_y = self.canvas.canvasy(event.y)
        self.rect = self.canvas.create_rectangle(self.start_x, self.start_y, self.start_x, self.start_y, outline='red', width=2)

    def on_mouse_drag(self, event):
        self.canvas.coords(self.rect, self.start_x, self.start_y, self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))

    def on_mouse_release(self, event):
        if not self.start_x:
            self.destroy()
            return
        x1, y1 = int(min(self.start_x, event.x)), int(min(self.start_y, event.y))
        x2, y2 = int(max(self.start_x, event.x)), int(max(self.start_y, event.y))
        if (x2 - x1) > 10 and (y2 - y1) > 10:
            AYARLAR.update({'top': y1, 'left': x1, 'width': (x2 - x1), 'height': (y2 - y1)})
            save_settings()
        self.destroy()

class OverlayGUI(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.overrideredirect(True)
        self.wm_attributes("-topmost", True)
        self.wm_attributes("-transparentcolor", "gray15")
        self.config(bg="gray15")
        self.screen_width = self.winfo_screenwidth()

        self.container = tk.Frame(self, bg='gray15')
        self.container.pack()

        self.active_translations = []
        self.translation_labels = []
        self.font_obj = font.Font()

        self._drag_start_y = 0
        self.current_x = 0
        self.current_y = AYARLAR['ekran_ust_bosluk']

        self.container.bind("<ButtonPress-1>", self.on_drag_start)
        self.container.bind("<B1-Motion>", self.on_drag_motion)
        self.container.bind("<ButtonRelease-1>", self.on_drag_stop)

        self.apply_settings()
        self.withdraw()
        self.after(100, self.update_display_loop)

    def apply_settings(self):
        self.wm_attributes("-alpha", AYARLAR['seffaflik'])
        self.font_obj.configure(
            family=AYARLAR['font_ailesi'],
            size=AYARLAR['font_boyutu'],
            weight='bold' if AYARLAR['font_kalin'] else 'normal',
            slant='italic' if AYARLAR['font_italik'] else 'roman',
            underline=AYARLAR['font_alti_cizili']
        )
        self.current_y = AYARLAR['ekran_ust_bosluk']

    def add_translation(self, text):
        if not text:
            self.active_translations.clear()
            return
        self.active_translations.insert(0, {'text': text, 'death_time': time.time() + AYARLAR['ceviri_omru']})

    def on_drag_start(self, event):
        self._drag_start_y = event.y_root

    def on_drag_motion(self, event):
        delta_y = event.y_root - self._drag_start_y
        new_y = self.winfo_y() + delta_y

        new_y = max(0, min(new_y, self.winfo_screenheight() - self.winfo_height()))

        self.geometry(f"+{self.winfo_x()}+{new_y}")
        self._drag_start_y = event.y_root

    def on_drag_stop(self, event):
        self.current_y = self.winfo_y()
        AYARLAR['ekran_ust_bosluk'] = self.current_y
        save_settings()
        print(f"Yeni dikey konum kaydedildi: {self.current_y}")

    def update_display_loop(self):
        current_time = time.time()
        self.active_translations = [t for t in self.active_translations if t['death_time'] > current_time]

        current_label_texts = [label.cget("text") for label in self.translation_labels]
        new_translation_texts = [t['text'] for t in self.active_translations]

        if current_label_texts != new_translation_texts:
            for label in self.translation_labels:
                label.destroy()
            self.translation_labels.clear()

            if not self.active_translations:
                self.withdraw()
            else:
                self.deiconify()
                for translation in self.active_translations:
                    label = tk.Label(self.container, text=translation['text'],
                                    font=self.font_obj,
                                    fg=AYARLAR['font_rengi'], bg=AYARLAR['arka_plan_rengi'],
                                    wraplength=self.screen_width * 0.8, justify="center",
                                    padx=15, pady=5
                                   )
                    label.pack(pady=2)
                    label.bind("<ButtonPress-1>", self.on_drag_start)
                    label.bind("<B1-Motion>", self.on_drag_motion)
                    label.bind("<ButtonRelease-1>", self.on_drag_stop)
                    self.translation_labels.append(label)

                self.update_idletasks()
                width = self.container.winfo_reqwidth()
                height = self.container.winfo_reqheight()
                self.current_x = (self.screen_width - width) // 2
                self.geometry(f"{width}x{height}+{self.current_x}+{self.current_y}")

        self.after(100, self.update_display_loop)