"""ARYA 6.1 — Grafik motoru (ek kütüphane gerektirmez).

* SVG: sütun (gruplu, gerektiğinde yatay), çizgi, pasta. Türkçe sayı biçimi, değer etiketleri, lejant.
* PNG: SVG, bilgisayardaki Edge (Linux testlerinde ARYA_TARAYICI) ile başsız ekran görüntüsü alınarak PNG'ye çevrilir;
  Word ve PDF'e bu PNG girer. Tarayıcı yoksa saf Python ile yazısız yedek PNG üretilir ve bu durum açıkça belirtilir.
* Grafikteki her sayı çağıranın verdiği veriden gelir; ARYA değer üretmez, eksik değeri tahmin etmez."""

import html
import logging
import math
import os
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

log = logging.getLogger("arya.grafik")
RENKLER = ["#5b4bd6", "#1f9d8f", "#e08a1e", "#d64b6a", "#3b82c4", "#7a9a2f", "#9b59b6", "#c0392b", "#16a085", "#7f8c8d"]


def sayi_tr(x, ondalik=None):
    if x is None:
        return "—"
    from decimal import ROUND_HALF_UP, Decimal
    if isinstance(x, Decimal):  # 6.2: para değerleri float'a çevrilmeden, kuruşu kaybetmeden yazılır
        n = 2 if ondalik is None else ondalik
        s = f"{x.quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP):,.{n}f}"
        return s.replace(",", "§").replace(".", ",").replace("§", ".")
    try:
        x = float(x)
    except (TypeError, ValueError):
        return str(x)
    if ondalik is None:  # 6.2 (B10): ≥100 değerlerde kuruş atılıyordu (149,90 → 150); tam sayı değilse 2 hane
        ondalik = 0 if float(x).is_integer() else 2
    s = f"{x:,.{ondalik}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def _kisa(m, n=18):
    m = str(m)
    return m if len(m) <= n else m[: n - 1] + "…"


def _eksen_ust(azami):
    if azami <= 0:
        return 1
    us = 10 ** math.floor(math.log10(azami))
    for k in (1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if k * us >= azami:
            return k * us
    return 10 * us


def _svg_bas(g, y, baslik, alt=None):
    e = html.escape
    return [f'<svg xmlns="http://www.w3.org/2000/svg" width="{g}" height="{y}" viewBox="0 0 {g} {y}" font-family="Segoe UI, Calibri, Arial, sans-serif">',
            f'<rect width="{g}" height="{y}" fill="#ffffff"/>',
            f'<text x="{g / 2}" y="34" text-anchor="middle" font-size="22" font-weight="600" fill="#2f3b52">{e(_kisa(baslik, 80))}</text>'] + \
        ([f'<text x="{g / 2}" y="58" text-anchor="middle" font-size="14" fill="#6b778c">{e(_kisa(alt, 110))}</text>'] if alt else [])


def _lejant(seriler, g, y0):
    e = html.escape
    p, x = [], 70
    for i, (ad, _) in enumerate(seriler):
        r = RENKLER[i % len(RENKLER)]
        p.append(f'<rect x="{x}" y="{y0 - 11}" width="14" height="14" rx="3" fill="{r}"/>')
        p.append(f'<text x="{x + 20}" y="{y0}" font-size="14" fill="#2f3b52">{e(_kisa(ad, 30))}</text>')
        x += 40 + 8 * min(len(str(ad)), 30)
    return p


def cubuk_svg(kategoriler, seriler, baslik, birim=None, alt=None, g=1200, y=680):
    """seriler: [(ad, [değer…])]. Kategori çoksa ya da adlar uzunsa yatay sütun."""
    e = html.escape
    kategoriler = [str(k) for k in kategoriler]
    tum = [v for _, d in seriler for v in d if v is not None]
    if not kategoriler or not tum:
        raise ValueError("grafik için veri yok")
    yatay = len(kategoriler) > 10 or max(len(k) for k in kategoriler) > 14
    enaz = min(0, min(tum))
    ust = _eksen_ust(max(tum)) if max(tum) > 0 else 1
    s = _svg_bas(g, y, baslik, alt)
    if len(seriler) > 1:
        s += _lejant(seriler, g, y - 18)
    if not yatay:
        sol, sag, ust_k, alt_k = 110, 40, 80, 110 if len(seriler) > 1 else 90
        w, h = g - sol - sag, y - ust_k - alt_k
        for i in range(6):
            v = enaz + (ust - enaz) * i / 5
            yy = ust_k + h - h * (v - enaz) / (ust - enaz)
            s.append(f'<line x1="{sol}" y1="{yy:.1f}" x2="{g - sag}" y2="{yy:.1f}" stroke="#e3e7ee"/>')
            s.append(f'<text x="{sol - 10}" y="{yy + 5:.1f}" text-anchor="end" font-size="13" fill="#6b778c">{sayi_tr(v)}</text>')
        grup = w / len(kategoriler)
        bw = min(70, grup * 0.8 / len(seriler))
        for ki, k in enumerate(kategoriler):
            x0 = sol + ki * grup + (grup - bw * len(seriler)) / 2
            for si, (_, d) in enumerate(seriler):
                v = d[ki] if ki < len(d) else None
                if v is None:
                    continue
                yy0 = ust_k + h - h * (0 - enaz) / (ust - enaz)
                yy = ust_k + h - h * (v - enaz) / (ust - enaz)
                ytop, yh = min(yy, yy0), abs(yy0 - yy)
                s.append(f'<rect x="{x0 + si * bw:.1f}" y="{ytop:.1f}" width="{bw - 3:.1f}" height="{max(yh, 1):.1f}" rx="3" fill="{RENKLER[si % len(RENKLER)]}"/>')
                if len(kategoriler) * len(seriler) <= 24:
                    s.append(f'<text x="{x0 + si * bw + (bw - 3) / 2:.1f}" y="{ytop - 6:.1f}" text-anchor="middle" font-size="12" fill="#2f3b52">{sayi_tr(v)}</text>')
            s.append(f'<text x="{sol + ki * grup + grup / 2:.1f}" y="{ust_k + h + 22}" text-anchor="middle" font-size="13" fill="#2f3b52">{e(_kisa(k, 16))}</text>')
    else:
        kategoriler = kategoriler[:25]
        sol, sag, ust_k, alt_k = 260, 110, 80, 60 if len(seriler) > 1 else 30
        w, h = g - sol - sag, y - ust_k - alt_k
        satir = h / len(kategoriler)
        bh = min(28, satir * 0.8 / len(seriler))
        for ki, k in enumerate(kategoriler):
            y0 = ust_k + ki * satir + (satir - bh * len(seriler)) / 2
            s.append(f'<text x="{sol - 10}" y="{y0 + bh * len(seriler) / 2 + 5:.1f}" text-anchor="end" font-size="13" fill="#2f3b52">{e(_kisa(k, 32))}</text>')
            for si, (_, d) in enumerate(seriler):
                v = d[ki] if ki < len(d) else None
                if v is None:
                    continue
                x0 = sol + w * (0 - enaz) / (ust - enaz)
                x1 = sol + w * (v - enaz) / (ust - enaz)
                s.append(f'<rect x="{min(x0, x1):.1f}" y="{y0 + si * bh:.1f}" width="{max(abs(x1 - x0), 1):.1f}" height="{bh - 3:.1f}" rx="3" fill="{RENKLER[si % len(RENKLER)]}"/>')
                s.append(f'<text x="{max(x0, x1) + 6:.1f}" y="{y0 + si * bh + bh / 2 + 3:.1f}" font-size="12" fill="#2f3b52">{sayi_tr(v)}</text>')
    if birim:
        s.append(f'<text x="20" y="{y - 8 if not len(seriler) > 1 else 60}" font-size="12" fill="#6b778c">Birim: {e(str(birim))}</text>')
    s.append("</svg>")
    return "".join(s)


def cizgi_svg(kategoriler, seriler, baslik, birim=None, alt=None, g=1200, y=640):
    e = html.escape
    kategoriler = [str(k) for k in kategoriler]
    tum = [v for _, d in seriler for v in d if v is not None]
    if len(kategoriler) < 2 or not tum:
        raise ValueError("çizgi grafiği için en az iki nokta gerekli")
    enaz = min(0, min(tum))
    ust = _eksen_ust(max(tum)) if max(tum) > 0 else 1
    sol, sag, ust_k, alt_k = 110, 40, 80, 110
    w, h = g - sol - sag, y - ust_k - alt_k
    s = _svg_bas(g, y, baslik, alt)
    for i in range(6):
        v = enaz + (ust - enaz) * i / 5
        yy = ust_k + h - h * (v - enaz) / (ust - enaz)
        s.append(f'<line x1="{sol}" y1="{yy:.1f}" x2="{g - sag}" y2="{yy:.1f}" stroke="#e3e7ee"/>')
        s.append(f'<text x="{sol - 10}" y="{yy + 5:.1f}" text-anchor="end" font-size="13" fill="#6b778c">{sayi_tr(v)}</text>')
    adim = w / (len(kategoriler) - 1)
    her = max(1, len(kategoriler) // 12)
    for ki, k in enumerate(kategoriler):
        if ki % her == 0:
            s.append(f'<text x="{sol + ki * adim:.1f}" y="{ust_k + h + 22}" text-anchor="middle" font-size="12" fill="#2f3b52">{e(_kisa(k, 12))}</text>')
    for si, (_, d) in enumerate(seriler):
        r = RENKLER[si % len(RENKLER)]
        nok = [(sol + ki * adim, ust_k + h - h * (v - enaz) / (ust - enaz)) for ki, v in enumerate(d[: len(kategoriler)]) if v is not None]
        if len(nok) > 1:
            s.append(f'<polyline fill="none" stroke="{r}" stroke-width="3" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in nok)}"/>')
        for a, b in nok:
            s.append(f'<circle cx="{a:.1f}" cy="{b:.1f}" r="4" fill="{r}"/>')
    s += _lejant(seriler, g, y - 18) if len(seriler) > 1 else []
    if birim:
        s.append(f'<text x="20" y="60" font-size="12" fill="#6b778c">Birim: {e(str(birim))}</text>')
    s.append("</svg>")
    return "".join(s)


def pasta_svg(kategoriler, degerler, baslik, alt=None, g=1200, y=680):
    e = html.escape
    ciftler = [(str(k), float(v)) for k, v in zip(kategoriler, degerler) if v is not None and float(v) > 0]
    if not ciftler:
        raise ValueError("pasta grafiği için pozitif değer yok")
    ciftler.sort(key=lambda c: c[1], reverse=True)
    if len(ciftler) > 8:
        ciftler = ciftler[:7] + [("Diğer", sum(v for _, v in ciftler[7:]))]
    top = sum(v for _, v in ciftler)
    s = _svg_bas(g, y, baslik, alt)
    cx, cy, r = 380, y / 2 + 30, min(250, y / 2 - 70)
    a0 = -math.pi / 2
    for i, (k, v) in enumerate(ciftler):
        a1 = a0 + 2 * math.pi * v / top
        buyuk = 1 if a1 - a0 > math.pi else 0
        x0, y0, x1, y1 = cx + r * math.cos(a0), cy + r * math.sin(a0), cx + r * math.cos(a1), cy + r * math.sin(a1)
        yol = f"M{cx},{cy} L{x0:.1f},{y0:.1f} A{r},{r} 0 {buyuk} 1 {x1:.1f},{y1:.1f} Z" if len(ciftler) > 1 else ""
        if yol:
            s.append(f'<path d="{yol}" fill="{RENKLER[i % len(RENKLER)]}" stroke="#fff" stroke-width="2"/>')
        else:
            s.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{RENKLER[0]}"/>')
        ly = 120 + i * 40
        s.append(f'<rect x="720" y="{ly - 14}" width="18" height="18" rx="3" fill="{RENKLER[i % len(RENKLER)]}"/>')
        s.append(f'<text x="748" y="{ly}" font-size="15" fill="#2f3b52">{e(_kisa(k, 26))} — %{sayi_tr(100 * v / top, 1)} ({sayi_tr(v)})</text>')
        a0 = a1
    s.append("</svg>")
    return "".join(s)


# ---------------------------------------------------------------- PNG
def tarayici_yolu():
    from .belge_yaz import tarayici_yolu as t
    return t()


def svg_png(svg, png_yol, g=1200, y=680, olcek=2, zaman_asimi=60):
    """SVG'yi tarayıcının başsız ekran görüntüsüyle PNG'ye çevirir. Döner: Path ya da None."""
    tarayici = tarayici_yolu()
    if not tarayici:
        return None
    png_yol = Path(png_yol)
    png_yol.parent.mkdir(parents=True, exist_ok=True)
    gecici = Path(tempfile.mkdtemp(prefix="arya_grafik_"))
    html_yol = gecici / "g.html"
    html_yol.write_text(f'<!doctype html><html><head><meta charset="utf-8"><style>html,body{{margin:0;padding:0;background:#fff;'
                        f'overflow:hidden}}</style></head><body>{svg}</body></html>', encoding="utf-8")
    komut = [str(tarayici), "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions", "--hide-scrollbars",
             f"--user-data-dir={gecici / 'profil'}", f"--window-size={g},{y}", f"--force-device-scale-factor={olcek}",
             f"--screenshot={png_yol}", html_yol.resolve().as_uri()]
    if os.name != "nt":
        komut.insert(1, "--no-sandbox")
    try:
        from .belge_yaz import PENCERESIZ
        subprocess.run(komut, capture_output=True, timeout=zaman_asimi, creationflags=PENCERESIZ)
    except Exception as ex:
        log.warning("Grafik PNG üretilemedi: %s", type(ex).__name__)
        return None
    finally:
        import shutil
        shutil.rmtree(gecici, ignore_errors=True)
    if png_yol.exists() and png_yol.stat().st_size > 1000 and png_yol.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n":
        return png_yol
    return None


def yedek_png(png_yol, kategoriler, degerler, g=900, y=500):
    """Tarayıcı yoksa: saf Python, yazısız basit sütun grafiği (etiketler belgedeki tabloda)."""
    piks = bytearray(b"\xff" * (g * y * 3))
    deger = [float(v) if v is not None else 0.0 for v in degerler][:40]
    ust = max([abs(v) for v in deger] + [1e-9])
    n = len(deger) or 1
    bw = max(2, int((g - 80) / n * 0.75))
    r, gg, b = 0x5b, 0x4b, 0xd6
    for i, v in enumerate(deger):
        x0 = 40 + int((g - 80) * i / n)
        hh = int((y - 60) * abs(v) / ust)
        for yy in range(y - 30 - hh, y - 30):
            for xx in range(x0, min(g, x0 + bw)):
                k = (yy * g + xx) * 3
                piks[k:k + 3] = bytes((r, gg, b))
    for xx in range(30, g - 30):  # taban çizgisi
        k = ((y - 30) * g + xx) * 3
        piks[k:k + 3] = b"\x55\x55\x55"
    ham = b"".join(b"\x00" + bytes(piks[s * g * 3:(s + 1) * g * 3]) for s in range(y))

    def parca(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    Path(png_yol).write_bytes(b"\x89PNG\r\n\x1a\n" + parca(b"IHDR", struct.pack(">IIBBBBB", g, y, 8, 2, 0, 0, 0)) +
                              parca(b"IDAT", zlib.compress(ham, 6)) + parca(b"IEND", b""))
    return Path(png_yol)


def grafik_uret(tur, kategoriler, seriler, baslik, klasor, ad, birim=None, alt=None):
    """Döner: {"tur", "baslik", "svg", "png", "png_yontemi", "kategoriler", "seriler"}."""
    seriler = [(a, [None if v is None else float(v) for v in d]) for a, d in seriler]  # Decimal/int → çizim için float
    if tur == "pasta":
        svg = pasta_svg(kategoriler, seriler[0][1], baslik, alt)
        g, y = 1200, 680
    elif tur == "cizgi":
        svg = cizgi_svg(kategoriler, seriler, baslik, birim, alt)
        g, y = 1200, 640
    else:
        svg = cubuk_svg(kategoriler, seriler, baslik, birim, alt)
        g, y = 1200, 680
    klasor = Path(klasor)
    klasor.mkdir(parents=True, exist_ok=True)
    (klasor / f"{ad}.svg").write_text(svg, encoding="utf-8")
    png = svg_png(svg, klasor / f"{ad}.png", g, y)
    yontem = "tarayıcı (Edge) ile çizildi"
    if not png:
        png = yedek_png(klasor / f"{ad}.png", kategoriler, seriler[0][1])
        yontem = "yedek: yazısız basit PNG (tarayıcı bulunamadı; değerler tabloda)"
    return {"tur": tur, "baslik": baslik, "svg": svg, "svg_yol": str(klasor / f"{ad}.svg"), "png": str(png) if png else None,
            "png_yontemi": yontem, "kategoriler": [str(k) for k in kategoriler],
            "seriler": [[a, [None if v is None else float(v) for v in d]] for a, d in seriler], "birim": birim}
