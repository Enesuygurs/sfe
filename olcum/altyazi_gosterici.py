# -*- coding: utf-8 -*-
"""
Uygulama ölçümü için ekranın sabit bir bölgesinde değişen İngilizce altyazı gösterir.

Siyah zemin üzerinde beyaz yazı (HSV renk filtresinin varsayılan aralığına uygun) her
`--sure` saniyede bir sonraki cümleye geçer. Pencere her zaman üsttedir ve DPI farkındadır;
böylece koordinatlar ekran yakalamadaki (mss) fiziksel piksellerle aynıdır.

Kullanım:  python altyazi_gosterici.py --x 410 --y 950 --w 1100 --h 70 --sure 3
"""
import argparse, ctypes, sys, tkinter as tk

sys.path.insert(0, __import__("os").path.dirname(__file__))
from sfe_olcum_betigi import SENTENCES

ap = argparse.ArgumentParser()
for k, v in (("x", 410), ("y", 950), ("w", 1100), ("h", 70)):
    ap.add_argument("--" + k, type=int, default=v)
ap.add_argument("--sure", type=float, default=3.0)
a = ap.parse_args()

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

root = tk.Tk()
root.overrideredirect(True)
root.attributes("-topmost", True)
root.geometry(f"{a.w}x{a.h}+{a.x}+{a.y}")
root.configure(bg="black")
lbl = tk.Label(root, text="", fg="white", bg="black", font=("Arial", -int(a.h * 0.55)))
lbl.pack(expand=True)
i = 0


def sonraki():
    global i
    lbl.config(text=SENTENCES[i % len(SENTENCES)])
    i += 1
    root.after(int(a.sure * 1000), sonraki)


sonraki()
root.mainloop()
