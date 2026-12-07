"""Ekranın köşesinde yüzen, Arya'nın durumunu gösteren parlayan küre."""

import math
import os
import queue
import threading
import time
import tkinter as tk

from .dil import cevir, tr
from .yollar import durum_oku, durum_yaz

SAYDAM = "#010203"
ARKA = "#0b0b16"
RENKLER = {
    "uyku": "#7c6cff",
    "dinliyor": "#22d3ee",
    "dusunuyor": "#fbbf24",
    "konusuyor": "#e879f9",
    "hata": "#f43f5e",
    "sessiz": "#64748b",
    "yukleniyor": "#94a3b8",
}


def _hex(r):
    r = r.lstrip("#")
    return tuple(int(r[i:i + 2], 16) for i in (0, 2, 4))


def _karistir(a, b, t):
    a, b = _hex(a), _hex(b)
    c = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
    s = "#%02x%02x%02x" % c
    return "#020304" if s == SAYDAM else s


class Arayuz:
    def __init__(self, olaylar, goster=True):
        """olaylar: {'uyandir','brifing','sessiz_degistir','klasor','cikis'} -> fonksiyon"""
        self.olaylar = olaylar
        if os.name == "nt":
            try:
                import ctypes
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                pass
        self.root = tk.Tk()
        self.root.title("Arya")
        self.root.overrideredirect(True)
        self.root.protocol("WM_DELETE_WINDOW", lambda: self.olaylar["cikis"]())  # dışarıdan kapatma iletisi: düzgün kapan
        self.root.attributes("-topmost", True)
        try:
            self.root.attributes("-transparentcolor", SAYDAM)
        except tk.TclError:
            pass
        self.root.configure(bg=SAYDAM)
        o = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        self.o = o
        self.G, self.Y = int(360 * o), int(130 * o)
        self.c = tk.Canvas(self.root, width=self.G, height=self.Y, bg=SAYDAM, highlightthickness=0)
        self.c.pack()
        self.kuyruk = queue.Queue()
        self.durum_ad = "yukleniyor"
        self.yazi = tr("Arya hazırlanıyor…")
        self.yazi_zamani = time.time()
        self.sessiz_mod = False
        self._surukle = None
        self._suruklendi = False
        self.cx, self.cy, self.r = self.G - 62 * o, self.Y / 2, 24 * o

        konum = durum_oku().get("kure_konum")
        ew, eh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if konum and -self.G // 2 <= konum[0] < ew - 50 and -self.Y // 2 <= konum[1] < eh - 50:
            x, y = konum
        else:
            x, y = ew - self.G - int(16 * o), eh - self.Y - int(60 * o)
        self.root.geometry(f"{self.G}x{self.Y}+{int(x)}+{int(y)}")

        self.menu = tk.Menu(self.root, tearoff=0, font=("Segoe UI", 10))
        self.menu.add_command(label=tr("🎙  Şimdi dinle"), command=lambda: self.olaylar["uyandir"]())
        if "yazili_komut" in self.olaylar:
            kisayol = self.olaylar.get("kisayol_adi", lambda: "")() if callable(self.olaylar.get("kisayol_adi")) else ""
            self.menu.add_command(label=tr("⌨  Yazarak konuş") + (f"   ({kisayol})" if kisayol else ""),
                                  command=self.hizli_ac)
        self.menu.add_command(label=tr("☀  Günün özeti"), command=lambda: self.olaylar["brifing"]())
        if "panel" in self.olaylar:
            self.menu.add_command(label=tr("▦  Paneli aç"), command=lambda: self.olaylar["panel"]())
        self.menu.add_command(label=tr("🔕  Sessiz mod (aç/kapat)"), command=self._sessiz)
        self.menu.add_separator()
        self.menu.add_command(label=tr("📁  Arya klasörünü aç"), command=lambda: self.olaylar["klasor"]())
        self.menu.add_command(label=tr("↺  Konumu sıfırla"), command=self._konum_sifirla)
        self.menu.add_separator()
        if "yeniden" in self.olaylar:
            self.menu.add_command(label=tr("⟳  Yeniden başlat"), command=lambda: self.olaylar["yeniden"]())
        self.menu.add_command(label=tr("✕  Arya'yı kapat"), command=lambda: self.olaylar["cikis"]())

        self.c.bind("<ButtonPress-1>", self._bas)
        self.c.bind("<B1-Motion>", self._tasi)
        self.c.bind("<ButtonRelease-1>", self._birak)
        self.c.bind("<Button-3>", self._menu_ac)
        self._goster = goster
        if not goster:
            self.root.withdraw()
        self._hwnd = None
        self._odak_almasin()
        self._t0 = time.time()
        self._ciz()

    def _odak_almasin(self):
        """Küreye tıklayınca odak açık pencereden çalınmasın (dikte doğru yere yazsın)."""
        if os.name != "nt":
            return
        try:
            import ctypes
            self.root.update_idletasks()
            u = ctypes.windll.user32
            hwnd = int(self.root.wm_frame(), 16) or u.GetParent(self.root.winfo_id())
            stil = u.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
            u.SetWindowLongW(hwnd, -20, stil | 0x08000000 | 0x00000080)  # NOACTIVATE | TOOLWINDOW
            self._hwnd = hwnd
        except Exception:
            pass

    def _menu_ac(self, e):
        if self._hwnd and os.name == "nt":
            try:
                import ctypes
                ctypes.windll.user32.SetForegroundWindow(self._hwnd)
            except Exception:
                pass
        self.menu.tk_popup(e.x_root, e.y_root)

    # ---- İş parçacıklarından güvenli çağrılar ----
    def durum(self, ad, yazi=None):
        self.kuyruk.put((ad, cevir(yazi)))

    def kapat(self):
        self.kuyruk.put(("__kapat__", None))

    def calistir(self):
        self.root.mainloop()

    # ---- Fare ----
    def _bas(self, e):
        self._surukle = (e.x_root, e.y_root, self.root.winfo_x(), self.root.winfo_y())
        self._suruklendi = False

    def _tasi(self, e):
        if not self._surukle:
            return
        dx, dy = e.x_root - self._surukle[0], e.y_root - self._surukle[1]
        if abs(dx) + abs(dy) > 4:
            self._suruklendi = True
        if self._suruklendi:
            self.root.geometry(f"+{self._surukle[2] + dx}+{self._surukle[3] + dy}")

    def _birak(self, e):
        if self._suruklendi:
            durum_yaz(kure_konum=[self.root.winfo_x(), self.root.winfo_y()])
        elif math.hypot(e.x - self.cx, e.y - self.cy) <= self.r * 1.8:
            self.olaylar["uyandir"]()
        else:
            self.yazi = ""
        self._surukle = None

    def _sessiz(self):
        self.sessiz_mod = not self.sessiz_mod
        self.olaylar["sessiz_degistir"](self.sessiz_mod)
        self.durum("uyku", "Sessiz mod: 'Hey Arya' dinlenmiyor. Küreye tıklayarak konuşabilirsin."
                   if self.sessiz_mod else "Sessiz mod kapandı. 'Hey Arya' de.")

    def _konum_sifirla(self):
        ew, eh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = ew - self.G - int(16 * self.o), eh - self.Y - int(60 * self.o)
        self.root.geometry(f"+{x}+{y}")
        durum_yaz(kure_konum=[x, y])

    # ---- Çizim ----
    def _ciz(self):
        try:
            while True:
                ad, yazi = self.kuyruk.get_nowait()
                if ad == "__kapat__":
                    self.root.destroy()
                    return
                if ad == "__hizli__":
                    self._kure_gorunur_yap()
                    self.hizli_ac()
                    continue
                if ad == "__hizli_mesaj__":
                    self.hizli_ac(bildirim=yazi)
                    continue
                if ad == "__hizli_ekle__":  # ARYA 6.2: yazışma penceresi açıksa kendiliğinden mesajı ekle (açık değilse açma)
                    p_ = getattr(self, "_hizli", None)
                    try:
                        if p_ is not None and p_.winfo_exists():
                            self._hizli_yaz("arya", yazi)
                            if p_.state() == "iconic":
                                p_.deiconify()
                            p_.lift()
                    except Exception:
                        pass
                    continue
                self.durum_ad = ad
                if yazi is not None:
                    self.yazi = yazi
                    self.yazi_zamani = time.time()
        except queue.Empty:
            pass

        t = time.time() - self._t0
        o, c = self.o, self.c
        c.delete("all")
        ad = "sessiz" if (self.sessiz_mod and self.durum_ad == "uyku") else self.durum_ad
        renk = RENKLER.get(ad, RENKLER["uyku"])
        r = self.r

        if ad in ("uyku", "sessiz", "yukleniyor"):
            nefes = 0.5 + 0.5 * math.sin(t * 2 * math.pi / 4.0)
            olcek, parilti, guc = 1.0 + 0.03 * nefes, r * (0.55 + 0.25 * nefes), 0.55 + 0.25 * nefes
        elif ad == "dinliyor":
            nabiz = 0.5 + 0.5 * math.sin(t * 2 * math.pi / 0.9)
            olcek, parilti, guc = 1.06 + 0.06 * nabiz, r * (0.9 + 0.35 * nabiz), 1.0
        elif ad == "konusuyor":
            dalga = abs(math.sin(t * 9.0)) * 0.6 + abs(math.sin(t * 23.0)) * 0.4
            olcek, parilti, guc = 1.0 + 0.12 * dalga, r * (0.8 + 0.4 * dalga), 1.0
        else:
            olcek, parilti, guc = 1.03, r * 0.8, 0.9

        cx, cy = self.cx, self.cy
        # Dış parıltı
        adim = 9
        for i in range(adim, 0, -1):
            rr = r * olcek + parilti * i / adim
            renk_i = _karistir(renk, ARKA, min(1.0, (i / adim) ** 0.7 + (1 - guc) * 0.4))
            c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=renk_i, outline="")
        # Dinlerken dalga halkaları
        if ad == "dinliyor":
            for k in range(2):
                f = ((t * 0.9) + k * 0.5) % 1.0
                rr = r * (1.1 + 1.3 * f)
                c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr,
                              outline=_karistir(renk, ARKA, f), width=max(1, int(2 * o)))
        # Çekirdek
        rc = r * olcek
        c.create_oval(cx - rc, cy - rc, cx + rc, cy + rc, fill=_karistir(renk, "#ffffff", 0.08), outline="")
        ic = rc * 0.72
        c.create_oval(cx - ic, cy - ic, cx + ic, cy + ic, fill=_karistir(renk, "#ffffff", 0.35), outline="")
        # Cam parlaması
        c.create_oval(cx - rc * 0.55, cy - rc * 0.70, cx - rc * 0.05, cy - rc * 0.30,
                      fill=_karistir(renk, "#ffffff", 0.75), outline="")
        # Düşünürken dönen yay
        if ad in ("dusunuyor", "yukleniyor"):
            ry = rc * 1.35
            c.create_arc(cx - ry, cy - ry, cx + ry, cy + ry, start=(-t * 300) % 360, extent=100,
                         style="arc", outline=_karistir(renk, "#ffffff", 0.3), width=max(2, int(3 * o)))

        # Yazı balonu
        gorunur = self.yazi and (ad not in ("uyku", "sessiz") or time.time() - self.yazi_zamani < 8)
        if gorunur:
            sol, sag = 8 * o, cx - r - 26 * o
            metin = self.yazi if len(self.yazi) <= 110 else self.yazi[:107] + "…"
            gecici = c.create_text(0, 0, text=metin, font=("Segoe UI", 10), width=int(sag - sol - 24 * o),
                                   anchor="nw")
            x1, y1, x2, y2 = c.bbox(gecici)
            c.delete(gecici)
            yuk = (y2 - y1) + 20 * o
            ust, alt = cy - yuk / 2, cy + yuk / 2
            gen = (x2 - x1) + 28 * o
            sol = sag - gen
            self._yuvarlak(sol, ust, sag, alt, 14 * o, fill="#12121f", outline=_karistir(renk, ARKA, 0.35))
            c.create_text(sol + 14 * o, cy, text=metin, font=("Segoe UI", 10), fill="#f1f5f9",
                          width=int(gen - 24 * o), anchor="w")
        self.root.after(33, self._ciz)

    def _yuvarlak(self, x1, y1, x2, y2, r, **kw):
        n = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
             x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.c.create_polygon(n, smooth=True, **kw)


    # ---- Yazarak konuş: küçük, hızlı komut penceresi ----
    def _kure_gorunur_yap(self):
        """02.12: kısayola tekrar tıklanınca küre gizlenmiş ya da ekran dışında kalmışsa görünür köşeye getirir."""
        try:
            if self.root.state() == "withdrawn" and getattr(self, "_goster", True):
                self.root.deiconify()
            ew, eh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
            x, y = self.root.winfo_x(), self.root.winfo_y()
            if not (-self.G // 2 <= x < ew - 50 and -self.Y // 2 <= y < eh - 50):
                o = self.o
                self.root.geometry(f"+{int(ew - self.G - 16 * o)}+{int(eh - self.Y - 60 * o)}")
            self.root.lift()
            self.root.attributes("-topmost", True)
        except Exception:
            pass

    def hizli_ac(self, bildirim=None):
        """Küre menüsünden ya da kısayoldan açılır. Yazılan cümle sesli komutlarla AYNI motordan geçer."""
        isit = self.olaylar.get("yz_isit")
        if callable(isit):  # yazarken yerel model arka planda açılsın (ilk cevap 11 sn beklemesin)
            try:
                isit()
            except Exception:
                pass
        p = getattr(self, "_hizli", None)
        if p is not None and p.winfo_exists():
            p.deiconify()
            p.lift()
            p.attributes("-topmost", True)
            if bildirim:
                self._hizli_yaz("arya", bildirim)
            self._one_getir(p)
            self._hizli_girdi.focus_force()
            return
        o = self.o
        p = tk.Toplevel(self.root)
        self._hizli = p
        p.title(tr("ARYA — Yazarak konuş"))
        p.configure(bg="#0b0b16")
        p.attributes("-topmost", True)
        gen, yuk = int(560 * o), int(380 * o)
        ew, eh = p.winfo_screenwidth(), p.winfo_screenheight()
        p.geometry(f"{gen}x{yuk}+{(ew - gen) // 2}+{int(eh * 0.22)}")
        p.minsize(int(420 * o), int(240 * o))
        ust = tk.Frame(p, bg="#0b0b16")
        ust.pack(fill="x", padx=14, pady=(12, 4))
        tk.Label(ust, text="●", fg="#7c6cff", bg="#0b0b16", font=("Segoe UI", 12)).pack(side="left")
        tk.Label(ust, text=" ARYA", fg="#e2e8f0", bg="#0b0b16", font=("Segoe UI Semibold", 11)).pack(side="left")
        self._hizli_ses = tk.BooleanVar(value=bool(self.olaylar.get("sesli_mi", lambda: False)()))
        tk.Checkbutton(ust, text=tr("Sesli oku"), variable=self._hizli_ses, fg="#94a3b8", bg="#0b0b16",
                       selectcolor="#12121f", activebackground="#0b0b16", activeforeground="#e2e8f0",
                       font=("Segoe UI", 9), bd=0, highlightthickness=0).pack(side="right")
        if "panel" in self.olaylar:
            tk.Button(ust, text=tr("Panel ↗"), command=lambda: self.olaylar["panel"](), fg="#c4b5fd", bg="#12121f",
                      activebackground="#1c1c30", activeforeground="#fff", bd=0, padx=8,
                      font=("Segoe UI", 9)).pack(side="right", padx=8)
        govde = tk.Frame(p, bg="#0b0b16")
        govde.pack(fill="both", expand=True, padx=14, pady=4)
        self._hizli_metin = tk.Text(govde, bg="#0f0f1c", fg="#e2e8f0", insertbackground="#e2e8f0", wrap="word",
                                    font=("Segoe UI", 10), relief="flat", padx=10, pady=8, height=8, cursor="arrow")
        self._hizli_metin.tag_configure("sen", foreground="#a5b4fc", spacing1=6)
        self._hizli_metin.tag_configure("arya", foreground="#f1f5f9", spacing1=4, spacing3=6, lmargin1=8, lmargin2=8)
        self._hizli_metin.tag_configure("motor", foreground="#64748b", font=("Segoe UI", 8))
        self._hizli_metin.pack(fill="both", expand=True)
        self._hizli_metin.configure(state="disabled")
        alt = tk.Frame(p, bg="#0b0b16")
        alt.pack(fill="x", padx=14, pady=(4, 12))
        self._hizli_girdi = tk.Entry(alt, bg="#12121f", fg="#f8fafc", insertbackground="#f8fafc", relief="flat",
                                     font=("Segoe UI", 11), highlightthickness=1, highlightbackground="#2a2a40",
                                     highlightcolor="#7c6cff")
        self._hizli_girdi.pack(side="left", fill="x", expand=True, ipady=7)
        tk.Button(alt, text=tr("Gönder"), command=self._hizli_gonder, fg="#fff", bg="#5b4fe0", activebackground="#6d62ff",
                  activeforeground="#fff", bd=0, padx=14, font=("Segoe UI Semibold", 10)).pack(side="left", padx=(8, 0),
                                                                                             ipady=5)
        self._hizli_girdi.bind("<Return>", lambda e: self._hizli_gonder())
        p.bind("<Escape>", lambda e: p.withdraw())
        p.protocol("WM_DELETE_WINDOW", p.withdraw)
        self._hizli_kuyruk = queue.Queue()
        self._hizli_yaz("arya", bildirim or "Yaz, aynı sesli komutlar gibi çalışır. Örn: “Yarın saat 10'da toplantıyı "
                                            "hatırlat”, “ürün föyünü bul”, “Bugün neler var?”")
        p.after(100, self._hizli_dinle)
        self._one_getir(p)
        p.focus_force()
        self._hizli_girdi.focus_force()

    def _one_getir(self, p):
        """Yazma penceresini öne getirir (kısayol ya da araclar\\YAZMA_PENCERESI.bat ile açılınca klavye odağı burada olsun)."""
        if os.name != "nt":
            return
        try:
            import ctypes
            p.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(p.winfo_id()) or p.winfo_id()
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def _hizli_yaz(self, kim, metin, motor=None):
        t = self._hizli_metin
        t.configure(state="normal")
        if kim == "sen":
            t.insert("end", tr("Sen: ") + metin + "\n", "sen")
        else:
            t.insert("end", cevir(metin) + "\n", "arya")
            if motor:
                t.insert("end", tr(motor) + "\n", "motor")
        t.see("end")
        t.configure(state="disabled")

    def _hizli_gonder(self):
        metin = self._hizli_girdi.get().strip()
        if not metin:
            return
        self._hizli_girdi.delete(0, "end")
        self._hizli_yaz("sen", metin)
        self._hizli_girdi.configure(state="disabled")
        sesli = self._hizli_ses.get()

        def is_():
            try:
                sonuc = self.olaylar["yazili_komut"](metin, sesli)
            except Exception as e:
                sonuc = {"cevap": tr("Bir sorun oldu: ") + type(e).__name__, "motor": None}
            self._hizli_kuyruk.put(sonuc)
        threading.Thread(target=is_, daemon=True, name="hizli-komut").start()

    def _hizli_dinle(self):
        p = getattr(self, "_hizli", None)
        if p is None or not p.winfo_exists():
            return
        try:
            while True:
                s = self._hizli_kuyruk.get_nowait()
                self._hizli_yaz("arya", s.get("cevap") or tr("(cevap yok)"), s.get("motor"))
                onay = (s.get("ek") or {}).get("onay")
                ornek = (onay or {}).get("ornek")
                if onay and ornek and ornek.lower() not in (s.get("cevap") or "").lower():
                    from .dil import ingilizce
                    if ingilizce():
                        ornek_en = {"evet, sil": "yes, delete", "evet, arşivle": "yes, archive",
                                    "evet, tamamlandı": "yes, done"}.get(ornek.lower(), "yes")
                        self._hizli_yaz("arya", f"To confirm, type “{ornek_en}”; to cancel, type “no”.")
                    else:
                        self._hizli_yaz("arya", f"Onaylamak için “{ornek}” yaz; vazgeçmek için “hayır”.")
                self._hizli_girdi.configure(state="normal")
                self._hizli_girdi.focus_force()
        except queue.Empty:
            pass
        p.after(120, self._hizli_dinle)
