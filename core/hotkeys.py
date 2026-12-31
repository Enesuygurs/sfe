"""Genel (her pencerede çalışan) klavye kısayolları."""
import logging

import keyboard

from config_manager import HOTKEY_KEYS, SETTINGS

log = logging.getLogger('sfe.kisayol')

# Windows sanal tuş kodu -> `keyboard` kütüphanesindeki ad
_NAMES = {0x20: 'space', 0x0D: 'enter', 0x09: 'tab', 0x21: 'page up', 0x22: 'page down', 0x23: 'end', 0x24: 'home', 0x25: 'left',
          0x26: 'up', 0x27: 'right', 0x28: 'down', 0x2D: 'insert', 0x2C: 'print screen', 0x91: 'scroll lock', 0x13: 'pause',
          0x90: 'num lock', 0x14: 'caps lock', **{0x70 + i: f'f{i + 1}' for i in range(24)},
          **{code: chr(code).lower() for code in (*range(0x30, 0x3A), *range(0x41, 0x5B))}}
_MODIFIERS = {0x10, 0x11, 0x12, 0x5B, 0x5C, *range(0xA0, 0xA6)}


def is_valid(hotkey):
    try:
        keyboard.parse_hotkey(hotkey)
        return bool(hotkey.strip())
    except ValueError:
        return False


def from_key_event(code, text, ctrl, alt, shift):
    """Tuş olayını 'ctrl+shift+f8' biçimine çevirir. Yalnız Ctrl/Shift/Alt basıldıysa ya da tuş tanınmıyorsa ''."""
    if code in _MODIFIERS:
        return ''
    name = _NAMES.get(code) or text.strip().lower()
    parts = [label for on, label in ((ctrl, 'ctrl'), (alt, 'alt'), (shift, 'shift')) if on]
    hotkey = '+'.join(parts + [name])
    return hotkey if name and is_valid(hotkey) else ''


class Hotkeys:
    def __init__(self, actions):
        self._actions = actions  # ayar anahtarı -> işlev
        self._handles = []

    def register(self):
        """Ayarlardaki kısayolları kaydeder; kaydedilemeyenlerin listesini döndürür."""
        self.unregister()
        failed = []
        for key in HOTKEY_KEYS:
            hotkey = SETTINGS[key].strip()
            if not hotkey:
                continue
            try:
                self._handles.append(keyboard.add_hotkey(hotkey, self._actions[key]))
            except (ValueError, OSError, ImportError) as e:
                log.warning('Kısayol kaydedilemedi: %s (%s)', hotkey, e)
                failed.append(hotkey)
        return failed

    def unregister(self):
        for handle in self._handles:
            try:
                keyboard.remove_hotkey(handle)
            except (KeyError, ValueError):
                pass
        self._handles = []
