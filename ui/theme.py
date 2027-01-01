"""Tasarım değerleri: renkler, yazı tipleri ve ortak stil sayfası.

Renkler tek yerdedir; elle çizilen bileşenler `C.accent` gibi okur, böylece tema değişince birlikte değişirler.
Vurgu rengi uygulama simgesinden gelir ve yalnızca çalışan/seçili/odaktaki/birincil öğelerde kullanılır.
Kenarlık yoktur: yüzeyler zemin tonuyla ayrılır, odak zemin rengiyle belli olur.
"""
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication

DARK = dict(bg='#17191C', side='#111315', surface='#1F2226', raised='#2A2E33', hover='#343940', line2='#434950',
            selected='#292D32', hovered='#1B1E21', chosen='#434950', well='#0D0F10', text='#F2F4F5', muted='#A0A8B0', faint='#757D86',
            accent='#BDEB3D', accent_hover='#CDF562', accent_ink='#172007', accent_text='#BDEB3D', accent_soft='#2F3A1A',
            warn='#F2B84B', warn_soft='#352B17', danger='#FF8372', danger_soft='#3A211E')
LIGHT = dict(bg='#F1F3EF', side='#E7EAE4', surface='#FFFFFF', raised='#E8EBE5', hover='#DDE1D9', line2='#C6CCC0',
             selected='#FFFFFF', hovered='#EFF1ED', chosen='#FFFFFF', well='#22262A', text='#1A1D1A', muted='#586058', faint='#737B72',
             accent='#A9DF22', accent_hover='#9CD014', accent_ink='#172007', accent_text='#3F6A00', accent_soft='#E0F1B8',
             warn='#8F5600', warn_soft='#FCF0D9', danger='#B93425', danger_soft='#FBE6E2')
C = SimpleNamespace(**DARK)
# Gövde ve başlık yazı tipi; bilgisayarda yüklü olan ilk çift kullanılır
FAMILIES = [('SF Pro Text', 'SF Pro Display'), ('Segoe UI Variable Text', 'Segoe UI Variable Display'), ('Segoe UI', 'Segoe UI')]
_family = list(FAMILIES[-1])
FALLBACK = ['Yu Gothic UI', 'Malgun Gothic', 'Microsoft YaHei UI']  # Japonca, Korece ve Çince yazılar


def is_dark(choice):
    if choice == 'sistem':
        return QGuiApplication.styleHints().colorScheme() != Qt.ColorScheme.Light
    return choice != 'acik'


def font(px=14, weight=400, display=False):
    result = QFont()
    result.setFamilies([_family[1 if display else 0], *FALLBACK])
    result.setPixelSize(px)
    result.setWeight(QFont.Weight(weight))
    result.setHintingPreference(QFont.HintingPreference.PreferNoHinting)  # harf biçimleri ve aralıkları bozulmaz
    return result


def apply_theme(app, choice):
    hints = QGuiApplication.styleHints()
    if choice == 'sistem':
        hints.unsetColorScheme()
    dark = is_dark(choice)
    if choice != 'sistem':
        hints.setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)  # dosya pencereleri de uyar
    C.__dict__.update(DARK if dark else LIGHT)
    families = set(QFontDatabase.families())
    _family[:] = next((pair for pair in FAMILIES if families.issuperset(pair)), FAMILIES[-1])
    if app.style().name() != 'fusion':
        app.setStyle('Fusion')
    app.setFont(font())
    app.setStyleSheet(STYLE % C.__dict__)


STYLE = '''
* { outline: 0; }
QWidget { color: %(text)s; }
QToolTip { background: %(raised)s; color: %(text)s; border: 0; padding: 5px 8px; }
#window, #page, #column { background: %(bg)s; }
#side { background: %(side)s; }
QScrollArea { background: transparent; border: 0; }
QLabel { background: transparent; }
QLabel[tone="muted"] { color: %(muted)s; }
QLabel[tone="faint"] { color: %(faint)s; }
QLabel[tone="accent"] { color: %(accent_text)s; }
QLabel[tone="danger"] { color: %(danger)s; }
#card { background: %(surface)s; border: 0; border-radius: 12px; }

QPushButton { background: %(raised)s; border: 0; border-radius: 8px; padding: 0 15px; min-height: 34px; }
QPushButton:hover { background: %(hover)s; }
QPushButton:pressed { background: %(line2)s; }
QPushButton:focus { background: %(accent_soft)s; }
QPushButton:disabled { color: %(faint)s; }
QPushButton[kind="primary"] { background: %(accent)s; color: %(accent_ink)s; font-weight: 600; }
QPushButton[kind="primary"]:hover { background: %(accent_hover)s; }
QPushButton[kind="primary"]:focus { background: %(accent_hover)s; }
QPushButton[kind="ghost"] { background: transparent; color: %(muted)s; }
QPushButton[kind="ghost"]:hover { background: %(raised)s; color: %(text)s; }
QPushButton[kind="ghost"]:focus { background: %(accent_soft)s; }
QPushButton[kind="danger"] { background: %(danger_soft)s; color: %(danger)s; font-weight: 600; }
QPushButton[kind="danger"]:hover, QPushButton[kind="danger"]:focus { background: %(danger)s; color: %(surface)s; }
QPushButton[square="true"] { padding: 0; min-width: 32px; max-width: 32px; }

QLineEdit { background: %(raised)s; border: 0; border-radius: 8px; padding: 0 11px; min-height: 34px;
            selection-background-color: %(accent)s; selection-color: %(accent_ink)s; }
QLineEdit:hover { background: %(hover)s; }
QLineEdit:focus { background: %(accent_soft)s; }
QPlainTextEdit { background: %(raised)s; border: 0; border-radius: 8px; padding: 6px 7px; color: %(text)s;
    selection-background-color: %(accent)s; selection-color: %(accent_ink)s; }
QPlainTextEdit:hover { background: %(hover)s; }
QPlainTextEdit:focus { background: %(accent_soft)s; }
QLineEdit[bare="true"], QLineEdit[bare="true"]:focus { background: transparent; border: 0; padding: 0; }

QComboBox { combobox-popup: 0; background: %(raised)s; border: 0; border-radius: 8px; padding: 0 31px 0 13px; min-height: 34px; }
QComboBox:hover { background: %(hover)s; }
QComboBox:focus, QComboBox:on { background: %(accent_soft)s; }
QComboBox::drop-down { border: 0; width: 0; }
QComboBox::down-arrow { image: none; }
QListView#popup { font-size: 14px; background: %(raised)s; border: 0; border-radius: 10px; padding: 5px; }
QListView#popup::item { min-height: 30px; padding: 0 9px; border-radius: 6px; color: %(text)s; }
QListView#popup::item:hover, QListView#popup::item:selected { background: %(hover)s; }

QMenu { font-size: 14px; background: %(raised)s; border: 0; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 7px 26px 7px 12px; border-radius: 6px; }
QMenu::item:selected { background: %(hover)s; }
QMenu::item:disabled { color: %(faint)s; }
QMenu::separator { height: 1px; background: transparent; margin: 5px 8px; }
QMenu::icon { padding-left: 8px; }
QMenu::indicator { width: 16px; height: 16px; left: 7px; }

#stepper { background: %(raised)s; border-radius: 8px; }
#stepper QPushButton { background: transparent; }
#stepper QPushButton:hover { background: %(hover)s; }
#stepper QPushButton:focus { background: %(accent_soft)s; }
QAbstractSpinBox { background: transparent; border: 0; min-height: 32px; selection-background-color: %(accent)s; selection-color: %(accent_ink)s; }

#segments { background: %(raised)s; border-radius: 9px; }
#segments QPushButton { background: transparent; border: 0; border-radius: 7px; min-height: 28px; padding: 0 14px; color: %(muted)s; }
#segments QPushButton:hover { color: %(text)s; }
#segments QPushButton:checked { background: %(chosen)s; color: %(text)s; }
#segments QPushButton:focus { background: %(accent_soft)s; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 2px; }
QScrollBar::handle:vertical { background: %(line2)s; border-radius: 4px; min-height: 36px; }
QScrollBar::handle:vertical:hover { background: %(faint)s; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: transparent; height: 0; }

QListView#history { background: transparent; border: 0; }
#banner { background: %(warn_soft)s; border-radius: 10px; }
#banner QLabel { color: %(warn)s; }
#toast { background: %(text)s; border-radius: 10px; }
#toast QLabel { color: %(bg)s; }
#popover { background: %(raised)s; border: 0; border-radius: 12px; }
#popover QLineEdit { background: %(bg)s; }
'''
