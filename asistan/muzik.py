"""YouTube'da şarkı/video bulup tarayıcıda açar (API anahtarı gerekmez)."""

import json
import logging
import re
import urllib.parse
import urllib.request

log = logging.getLogger("arya.muzik")

TARAYICI = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) " \
           "Chrome/130.0 Safari/537.36"


class _SessizKayit:
    def debug(self, m): pass
    def info(self, m): pass
    def warning(self, m): pass
    def error(self, m): log.debug("yt-dlp: %s", m)


def youtube_ara(sorgu):
    """(video_id, başlık) döner; bulamazsa None. Yerel modda AgKapali fırlatır."""
    from . import ag
    ag.kontrol("YouTube araması")
    try:
        from yt_dlp import YoutubeDL

        ayar = {"quiet": True, "no_warnings": True, "skip_download": True,
                "extract_flat": "in_playlist", "logger": _SessizKayit()}
        with YoutubeDL(ayar) as y:
            bilgi = y.extract_info(f"ytsearch6:{sorgu}", download=False)
        adaylar = []
        for e in (bilgi or {}).get("entries") or []:
            vid = e.get("id") or ""
            if len(vid) != 11:
                continue
            sure = e.get("duration") or 0
            kisa = "/shorts/" in (e.get("url") or "") or (0 < sure < 61)
            adaylar.append((kisa, vid, e.get("title") or sorgu))
        if adaylar:
            adaylar.sort(key=lambda a: a[0])  # Shorts videoları sona
            return adaylar[0][1], adaylar[0][2]
    except Exception:
        log.exception("yt-dlp araması başarısız, yedek yöntem deneniyor")
    try:
        adres = "https://www.youtube.com/results?" + urllib.parse.urlencode(
            {"search_query": sorgu, "hl": "tr", "gl": "TR"})
        istek = urllib.request.Request(adres, headers={
            "User-Agent": TARAYICI, "Accept-Language": "tr-TR,tr;q=0.9",
            "Cookie": "CONSENT=YES+1; SOCS=CAI"})
        html = urllib.request.urlopen(istek, timeout=8).read().decode("utf-8", "ignore")
        m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})".*?"title":\{"runs":\[\{"text":"(.*?)"\}', html)
        if m:
            try:
                baslik = json.loads(f'"{m.group(2)}"')
            except Exception:
                baslik = sorgu
            return m.group(1), baslik
        m = re.search(r'"videoId":"([\w-]{11})"', html)
        if m:
            return m.group(1), sorgu
    except Exception:
        log.exception("YouTube yedek araması başarısız")
    return None


_GURULTU = re.compile(
    r"\b(official( music)? video|official audio|lyric(s)? video|lyrics|audio|video ?klip|klip|"
    r"resmi video|hd|4k|hq|remastered|official)\b", re.I)


def baslik_temizle(baslik):
    b = re.sub(r"[\(\[\{].*?[\)\]\}]", " ", baslik or "")
    b = _GURULTU.sub(" ", b)
    b = re.sub(r"[|#].*$", " ", b)
    b = re.sub(r"\s+", " ", b).strip(" -–—:")
    if len(b) > 70:
        b = b[:70].rsplit(" ", 1)[0]
    return b or baslik


def youtube_ac(video_id, karisik):
    adres = f"https://www.youtube.com/watch?v={video_id}"
    if karisik:
        adres += f"&list=RD{video_id}"
    from . import ag
    ag.tarayici_ac(adres, "YouTube")
    return adres
