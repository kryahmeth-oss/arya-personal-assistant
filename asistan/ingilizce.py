"""English language layer (ARYA Community Edition).

ARYA's command engine was built for Turkish. In English mode this layer:

1. rewrites common English commands into the canonical Turkish command sentences the engine already understands
   (time/date, reminders, timers, notes, tasks, ideas, weather, files, apps, music, volume, calculator, briefing,
   microphone, panel, confirmations);
2. translates the engine's replies for these commands into English (pattern table, see YANITLAR);
3. lets everything else continue to the engine unchanged — if a free AI provider is configured, the AI understanding
   layer maps other English sentences to ARYA's commands; otherwise ARYA says it didn't understand and points to "help".

Only what is listed in HELP_EN is promised to work in English. Turkish has the full command set.
"""
import logging
import re

from .dil import ingilizce

log = logging.getLogger("arya.ingilizce")

AY = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
MONTH = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
         "December"]
GUN = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
DAY = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
AY_EN = {m.lower(): t for m, t in zip(MONTH, AY)} | {m[:3].lower(): t for m, t in zip(MONTH, AY)}
GUN_EN = {d.lower(): g.lower() for d, g in zip(DAY, GUN)}

HELP_EN = (
    "In English I can: tell the time and date; set reminders (“remind me in 10 minutes to call mom”, “remind me tomorrow "
    "at 9 am about the meeting”); set timers (“set a timer for 5 minutes”); list or cancel reminders; take notes "
    "(“note: buy bread”) and read them; add and list tasks; save ideas; give you a daily briefing (“what's on today”); "
    "tell the weather (“what's the weather in London tomorrow”); open apps and files (“open notepad”, “find budget”); "
    "play music on YouTube (“play jazz”), pause, skip and change the volume; calculate (“what is 12 times 7”, "
    "“15 percent of 200”); count days (“how many days until new year”); look things up on Wikipedia (“who is Ada "
    "Lovelace”); turn the microphone on or off; open the panel. With your own free AI provider key (panel → AI page) I understand "
    "more freely worded requests. Turkish has the full command set."
)
NOT_UNDERSTOOD = "Sorry, I didn't understand that. Say or type “help” to see what I can do in English."


# ------------------------------------------------------------------ yardımcılar
def _ek(sayi_metni, ek_tipi="da"):
    """Türkçe bulunma (-da/-de/-ta/-te) ya da yönelme ('a/'e/'ya/'ye) eki — sayının okunuşuna göre."""
    s = re.sub(r"\D", "", str(sayi_metni)) or "0"
    son = s[-2:] if len(s) >= 2 and s[-1] == "0" else s[-1]
    okunus = {"0": "sıfır", "1": "bir", "2": "iki", "3": "üç", "4": "dört", "5": "beş", "6": "altı", "7": "yedi",
              "8": "sekiz", "9": "dokuz", "10": "on", "20": "yirmi", "30": "otuz", "40": "kırk", "50": "elli",
              "60": "altmış", "70": "yetmiş", "80": "seksen", "90": "doksan", "00": "sıfır"}.get(son, "bir")
    unlu = [c for c in okunus if c in "aeıioöuü"][-1]
    kalin = unlu in "aıou"
    sert = okunus[-1] in "çfhkpsşt"
    if ek_tipi == "da":
        return ("t" if sert else "d") + ("a" if kalin else "e")
    son_unlu = okunus[-1] in "aeıioöuü"
    return ("y" if son_unlu else "") + ("a" if kalin else "e")


def _saat(h, m=None, ampm=None):
    h = int(h)
    m = int(m) if m not in (None, "") else None
    if ampm:
        ampm = ampm.replace(".", "").lower()
        if ampm.startswith("p") and h < 12:
            h += 12
        if ampm.startswith("a") and h == 12:
            h = 0
    if m is None:
        return f"saat {h}'{_ek(h)}"
    return f"saat {h}:{m:02d}'{_ek(m if m else h)}"


_SURE = {"second": "saniye", "sec": "saniye", "minute": "dakika", "min": "dakika", "hour": "saat", "hr": "saat",
         "day": "gün", "week": "hafta"}
_SAYI = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
         "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60}
_N = r"(\d+|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|forty-five|sixty)"
_BIRIM = r"(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?)"


def _sayi(x):
    return int(x) if str(x).isdigit() else _SAYI.get(str(x).lower(), 1)


def _birim(b):
    b = b.lower().rstrip("s")
    return _SURE.get(b, _SURE.get(b[:3], "dakika"))


ZAMAN_DESENLERI = [  # (desen, Türkçe karşılık üreten işlev)
    (rf"\bin half an hour\b", lambda m: "yarım saat sonra"),
    (rf"\bin an hour and a half\b", lambda m: "1,5 saat sonra"),
    (rf"\bin {_N} {_BIRIM}(?: and {_N} {_BIRIM})?\b",
     lambda m: f"{_sayi(m[1])} {_birim(m[2])}" + (f" {_sayi(m[3])} {_birim(m[4])}" if m[3] else "") + " sonra"),
    (r"\b(tomorrow|today|tonight)?\s*(?:at\s+)?noon\b", lambda m: f"{_gun_tr(m[1])} saat 12'de".strip()),
    (r"\b(tomorrow|today|tonight|on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
     r"next (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
     r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))?\s*(morning|afternoon|evening)?\s*"
     r"at (\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?(?=\W|$)",
     lambda m: " ".join(x for x in (_gun_tr(m[1]), _bolum_tr(m[2]), _saat(m[3], m[4], m[5] or _ampm(m[2]))) if x)),
    (r"\b(tomorrow|tonight|on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
     r"next (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\s*(morning|afternoon|evening)?\b",
     lambda m: " ".join(x for x in (_gun_tr(m[1]), _bolum_tr(m[2])) if x)),
]


def _ampm(bolum):
    return "pm" if bolum in ("afternoon", "evening") else None


def _gun_tr(g):
    if not g:
        return ""
    g = g.lower().replace("on ", "")
    if g == "tomorrow":
        return "yarın"
    if g == "today":
        return "bugün"
    if g == "tonight":
        return "bu akşam"
    if g.startswith("next "):
        return "haftaya " + GUN_EN.get(g[5:], g[5:])
    return GUN_EN.get(g, g)


def _bolum_tr(b):
    return {"morning": "sabah", "afternoon": "öğleden sonra", "evening": "akşam"}.get((b or "").lower(), "")


def zaman_ayikla(metin):
    """(Türkçe zaman ifadesi, kalan metin)."""
    for desen, uret in ZAMAN_DESENLERI:
        m = re.search(desen, metin, re.I)
        if m and m.group(0).strip():
            kalan = (metin[:m.start()] + " " + metin[m.end():]).strip()
            return uret(m), re.sub(r"\s{2,}", " ", kalan)
    return "", metin


def _temiz(m):
    return re.sub(r"\s+", " ", m or "").strip(" .,!?;:")


# ------------------------------------------------------------------ İngilizce komut → Türkçe kalıp
def _hatirlatma(m):
    govde = _temiz(m["govde"])
    zaman, icerik = zaman_ayikla(govde)
    icerik = _temiz(re.sub(r"^(?:me\s+)?(?:to|about|that|of)\s+", "", icerik, flags=re.I))
    icerik = re.sub(r"\b(?:to|about)$", "", icerik).strip()
    return _temiz(f"{zaman} {icerik} hatırlat") if (zaman or icerik) else "hatırlatma kur"


def _hesap(m):
    ifade = m["ifade"].lower()
    ifade = re.sub(r"(\d)\s*[x×*]\s*(\d)", r"\1 çarpı \2", ifade)
    for en, tr_ in (("multiplied by", "çarpı"), ("times", "çarpı"), ("divided by", "bölü"), ("over", "bölü"),
                    ("plus", "artı"), ("minus", "eksi"), ("+", " artı "), ("-", " eksi "), ("/", " bölü ")):
        ifade = ifade.replace(en, tr_)
    return _temiz(ifade) + " kaç"


def _yuzde(m):
    return f"{m['n']} sayısının yüzde {m['p']}'{'i' if True else ''} kaç"


def _kac_gun(m):
    hedef = m["hedef"].lower().strip()
    if hedef in ("new year", "new year's", "new years", "new year's day"):
        return "yılbaşına kaç gün kaldı"
    if hedef in ("christmas", "xmas"):
        return "25 Aralık'a kaç gün kaldı"
    t = re.match(r"(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]+)|([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?", hedef)
    if t:
        gun, ay = (t[1], t[2]) if t[1] else (t[4], t[3])
        ay_tr = AY_EN.get((ay or "").lower())
        if ay_tr:
            return f"{int(gun)} {ay_tr}'{_ek(gun, 'a')} kaç gün kaldı"
    return None


def _ac(m):
    hedef = _temiz(m["hedef"])
    if re.fullmatch(r"(?:the\s+)?(?:arya\s+)?(?:panel|settings|dashboard)", hedef, re.I):
        return "paneli aç"
    return f"{hedef} aç"


KOMUTLAR = [
    (r"^(?:what(?:'s| is) the time|what time is it|time please|tell me the time|current time)$", "saat kaç"),
    (r"^(?:what(?:'s| is) (?:the date|today's date|the day)(?: today)?|what day is (?:it|today)|today's date|"
     r"what(?:'s| is) today)$", "bugün günlerden ne"),
    (r"^(?:good morning|morning briefing|daily briefing|briefing|what(?:'s| is) on (?:today|my agenda|for today)|"
     r"(?:how does )?my day(?: look)?|summary of (?:the|my) day|what do i have today)$", "günün özeti"),
    (r"^(?:hi|hello|hey|hey there|hello there)$", "merhaba"),
    (r"^(?:thanks|thank you|thank you very much|thx|cheers)$", "teşekkürler"),
    (r"^(?:yes|yeah|yep|sure|ok|okay|confirm|do it|go ahead)(?:,? please)?$", "evet"),
    (r"^(?:yes|yeah|ok|okay)?,?\s*delete(?: it)?$", "evet, sil"),
    (r"^(?:yes|yeah|ok|okay)?,?\s*archive(?: it)?$", "evet, arşivle"),
    (r"^(?:yes|yeah|ok|okay)?,?\s*(?:mark (?:it )?as )?(?:done|completed)$", "evet, tamamlandı"),
    (r"^(?:no|nope|no thanks|don't|do not)$", "hayır"),
    (r"^(?:cancel|never ?mind|forget it|cancel that)$", "vazgeç"),
    (r"^(?:set (?:a |an )?)?timer (?:for )?(?P<n>\d+) ?(?P<b>seconds?|secs?|minutes?|mins?|hours?)$",
     lambda m: f"{m['n']} {_birim(m['b'])}lık zamanlayıcı kur"),
    (r"^(?:set (?:a |an )?)?(?P<n>\d+)[ -](?P<b>second|minute|hour) timer$",
     lambda m: f"{m['n']} {_birim(m['b'])}lık zamanlayıcı kur"),
    (r"^(?:cancel|stop) (?:the |my )?timers?$", "zamanlayıcıyı iptal et"),
    (r"^(?:show|list|read|what are|tell me) (?:me )?(?:all )?(?:my |the )?reminders$|^my reminders$|^reminders$",
     "hatırlatmaları göster"),
    (r"^(?:cancel|delete|remove) (?:the )?(?:last|latest) reminder$", "son hatırlatmayı iptal et"),
    (r"^(?:cancel|delete|remove) (?:all )?(?:my |the )?reminders$", "hatırlatmaları sil"),
    (r"^(?:please )?remind me(?P<govde>.*)$", _hatirlatma),
    (r"^(?:set (?:a |an )?)?reminder(?: for| to)?(?P<govde>.*)$", _hatirlatma),
    (r"^(?:take a note|make a note|note|write down|note down|remember)(?: that)?[: ,]+(?P<x>.+)$",
     lambda m: "not al: " + _temiz(m["x"])),
    (r"^(?:show|read|list|what are) (?:me )?(?:my )?notes$|^my notes$", "notlarımı göster"),
    (r"^(?:add (?:a )?(?:new )?task|new task|task|add to (?:my )?(?:tasks|to-?do(?: list)?))[: ,]+(?P<x>.+)$",
     lambda m: "görev ekle: " + _temiz(m["x"])),
    (r"^add (?P<x>.+?) to (?:my )?(?:tasks|to-?do(?: list)?)$", lambda m: "görev ekle: " + _temiz(m["x"])),
    (r"^(?:show|list|what are) (?:me )?(?:my )?(?:tasks|to-?dos?|to-?do list)$|^my tasks$|"
     r"^what should i do (?:first|today|next)$", "görevlerimi göster"),
    (r"^(?:i have an idea|new idea|idea|save (?:this |an )?idea)[: ,]+(?P<x>.+)$",
     lambda m: "aklıma bir fikir geldi: " + _temiz(m["x"])),
    (r"^(?:what(?:'s| is) the |how(?:'s| is) the )?weather(?: like)?(?P<gun> tomorrow| today)?(?: in (?P<yer>[^?]+?))?"
     r"(?P<gun2> tomorrow| today)?$",
     lambda m: _temiz(("yarın " if "tomorrow" in ((m["gun"] or "") + (m["gun2"] or "")) else "")
                      + (f"{_temiz(m['yer'])} " if m["yer"] else "") + "hava durumu")),
    (r"^(?:will it rain|is it going to rain)(?P<gun> tomorrow| today)?$",
     lambda m: ("yarın " if m["gun"] and "tomorrow" in m["gun"] else "") + "yağmur yağacak mı"),
    (r"^(?:how many days|how long) (?:is it )?(?:until|till|to|left until) (?P<hedef>.+)$", _kac_gun),
    (r"^(?:what(?:'s| is) |calculate |compute )?(?P<p>\d+(?:[.,]\d+)?) ?(?:%|percent) of (?P<n>\d+(?:[.,]\d+)?)$", _yuzde),
    (r"^(?:what(?:'s| is) |calculate |compute |how much is )(?P<ifade>[\d.,\s]+(?:plus|minus|times|multiplied by|divided by|over|[x×*+\-/])[\d.,\s]+)$",
     _hesap),
    (r"^(?P<ifade>\d[\d.,]*\s*(?:plus|minus|times|multiplied by|divided by|[x×*+\-/])\s*\d[\d.,]*)$", _hesap),
    (r"^(?:play|put on) (?:some )?music$", "müzik aç"),
    (r"^(?:play|put on) (?P<x>.+?)(?: on youtube)?$", lambda m: _temiz(m["x"]) + " çal"),
    (r"^(?:pause|stop)(?: the)?(?: music| song| playback)?$", "müziği durdur"),
    (r"^(?:resume|continue)(?: the)?(?: music| song| playback)?$", "müziğe devam et"),
    (r"^(?:next|skip)(?: song| track)?$", "sonraki şarkı"),
    (r"^(?:previous|go back)(?: song| track)?$", "önceki şarkı"),
    (r"^(?:volume up|turn (?:it|the volume) up|louder|increase (?:the )?volume|unmute)$", "sesi aç"),
    (r"^(?:volume down|turn (?:it|the volume) down|quieter|lower (?:the )?volume|decrease (?:the )?volume)$", "sesi kıs"),
    (r"^(?:mute|mute (?:the )?(?:sound|volume))$", "sesi kapat"),
    (r"^(?:set )?(?:the )?volume (?:to )?(?P<n>\d{1,3})(?: ?%| percent)?$", lambda m: f"sesi yüzde {m['n']} yap"),
    (r"^(?:what(?:'s| is) the )?volume(?: level)?$", "ses kaç"),
    (r"^(?:turn off|mute|disable|switch off) (?:the )?(?:microphone|mic)$", "mikrofonu kapat"),
    (r"^(?:turn on|unmute|enable|switch on) (?:the )?(?:microphone|mic)$", "mikrofonu aç"),
    (r"^(?:battery|battery level|battery status|how much battery(?: is left)?)$", "pil kaç"),
    (r"^(?:put the computer to )?sleep(?: mode)?$|^(?:put|send) (?:the )?(?:computer|pc) to sleep$", "bilgisayarı uyut"),
    (r"^(?:what(?:'s| is) the )?(?P<k>dollar|usd|euro|eur)(?: rate| exchange rate)?$|^how much is (?:the |one |a )?(?P<k2>dollar|euro)$",
     lambda m: ("dolar" if (m["k"] or m["k2"] or "").lower() in ("dollar", "usd") else "euro") + " kaç"),
    (r"^(?:who (?:is|was) |what (?:is|are) |tell me about )(?P<x>[^?]+)$",
     lambda m: _temiz(m["x"]) + (" kimdir" if m.group(0).lower().startswith("who") else " nedir")),
    (r"^(?:open|show|launch|start|run) (?P<hedef>.+)$", _ac),
    (r"^(?:close|quit|exit) (?P<x>.+)$", lambda m: _temiz(m["x"]) + " kapat"),
    (r"^(?:find|search for|search|look for|locate) (?:the |my |a )?(?:file |document )?(?P<x>.+?)(?: file| document)?$",
     lambda m: _temiz(m["x"]) + " dosyasını bul"),
    (r"^(?:type|write|dictate)[: ,]+(?P<x>.+)$", lambda m: "yaz: " + _temiz(m["x"])),
]
_DERLI = [(re.compile(d, re.I), k) for d, k in KOMUTLAR]
_CAGRI = re.compile(r"^\s*(?:(?:hey|ok|okay|hi)\s+)?(?:aria|arya|area|ariya)\b[\s,:!.]*", re.I)


def komuta_cevir(metin):
    """İngilizce komutu ARYA'nın Türkçe kalıbına çevirir; tanımazsa None."""
    if not metin:
        return None
    m0 = _CAGRI.sub("", metin.strip())
    m0 = re.sub(r"^(?:please|can you|could you|would you|will you|i want you to|i'd like you to)\s+", "", m0, flags=re.I)
    m0 = re.sub(r"\s+(?:please|for me)\s*[.!?]*$", "", m0, flags=re.I)
    m0 = _temiz(m0.replace("’", "'"))
    for d, k in _DERLI:
        m = d.match(m0)
        if m:
            try:
                return k(m) if callable(k) else k
            except Exception:  # noqa: BLE001
                log.debug("İngilizce kalıp çevrilemedi", exc_info=True)
                return None
    zaman, kalan = zaman_ayikla(m0)          # yalnız zaman ifadesi (ör. bir soruya yanıt: "in 10 minutes", "at 9 am")
    if zaman and not _temiz(re.sub(r"^(?:to|about|at|on)\b", "", kalan, flags=re.I)):
        return zaman
    if re.fullmatch(r"(?:at )?(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?|o'?clock)?", m0, re.I):
        t = re.fullmatch(r"(?:at )?(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?|o'?clock)?", m0, re.I)
        return _saat(t[1], t[2], t[3] if t[3] and "m" in t[3].lower() else None)
    t = re.fullmatch(r"(?:to|about) (.+)", m0, re.I)     # bir soruya yanıt: "to call mom" → "call mom"
    if t:
        return t[1]
    return None


def yardim_mi(metin):
    m0 = _temiz(_CAGRI.sub("", metin or "")).lower()
    return m0 in ("help", "help me", "what can you do", "what can you do for me", "commands", "what do you do",
                  "how do i use you", "what are your commands")


def tarih_en(t):
    """dt.date → 'Monday, December 7, 2026'."""
    return f"{DAY[t.weekday()]}, {MONTH[t.month - 1]} {t.day}, {t.year}"


# ------------------------------------------------------------------ Türkçe yanıt → İngilizce
def _tarih_en(s):
    """'8 Aralık Salı (yarın)' → 'Tuesday, December 8 (tomorrow)'; 'saat 09.00' → '09:00'; tek tek kelimeler."""
    s = re.sub(r"\b(\d{1,2}) (" + "|".join(AY) + r")(?: (\d{4}))? (" + "|".join(GUN) + r")\b",
               lambda m: f"{DAY[GUN.index(m[4])]}, {MONTH[AY.index(m[2])]} {m[1]}" + (f", {m[3]}" if m[3] else ""), s)
    s = re.sub(r"\b(\d{1,2}) (" + "|".join(AY) + r")(?: (\d{4}))?\b",
               lambda m: f"{MONTH[AY.index(m[2])]} {m[1]}" + (f", {m[3]}" if m[3] else ""), s)
    s = re.sub(r"\bsaat (\d{1,2})[.:](\d{2})\b", r"at \1:\2", s)
    s = re.sub(r"\bsaat (\d{1,2})\b", r"at \1:00", s)
    for tr_, en in (("(yarın)", "(tomorrow)"), ("(bugün)", "(today)"), ("bugün", "today"), ("yarın", "tomorrow"),
                    ("öbür gün", "the day after tomorrow"), ("bu akşam", "this evening"), ("haftaya", "next")):
        s = s.replace(tr_, en)
    for g, d in zip(GUN, DAY):
        s = re.sub(rf"\b{g}\b", d, s)
    return s


def _sure_en(s):
    s = s.replace("yarım saat", "half an hour")
    s = re.sub(r"(\d+(?:,\d+)?) saniye", lambda m: m[1] + (" second" if m[1] == "1" else " seconds"), s)
    s = re.sub(r"(\d+(?:,\d+)?) dakika", lambda m: m[1] + (" minute" if m[1] == "1" else " minutes"), s)
    s = re.sub(r"(\d+(?:,\d+)?) saat", lambda m: m[1] + (" hour" if m[1] == "1" else " hours"), s)
    s = re.sub(r"(\d+) gün", lambda m: m[1] + (" day" if m[1] == "1" else " days"), s)
    s = re.sub(r"(\d+) hafta", lambda m: m[1] + (" week" if m[1] == "1" else " weeks"), s)
    return s.replace(" ve ", " and ")


def _islem_en(s):
    for tr_, en in (("çarpı", "times"), ("bölü", "divided by"), ("artı", "plus"), ("eksi", "minus"), ("eşittir", "equals")):
        s = s.replace(tr_, en)
    return s


YANITLAR = [
    (r"^Saat (\d{1,2})[ .:](\d{2})\.?$", lambda m: f"It's {int(m[1])}:{m[2]}."),
    (r"^Bugün (\d{1,2}) (\S+) (\d{4}) (\S+)\.$",
     lambda m: f"Today is {DAY[GUN.index(m[4])]}, {MONTH[AY.index(m[2])]} {m[1]}, {m[3]}." if m[2] in AY and m[4] in GUN else None),
    (r"^Tamam, (.+?) sonra (?:sana )?(.*?)\s*hatırlatacağım(?:: (.+))?\.$",
     lambda m: f"Okay, I'll remind you in {_sure_en(m[1])}" + (f": {m[3] or m[2]}." if (m[3] or m[2]) else ".")),
    (r"^Tamam, (.+?) saat (\S+) sana (.+?) hatırlatacağım\.$",
     lambda m: f"Okay, I'll remind you {_tarih_en(m[1])} at {m[2].replace('.', ':')}: {m[3]}."),
    (r"^(.+?), saat (\d{1,2})\.(\d{2}) için (.+?) hatırlatmasını oluşturdum\.$",
     lambda m: f"Reminder set for {_tarih_en(m[1])} at {m[2]}:{m[3]}: {m[4]}."),
    (r"^(.+?), saat (\d{1,2})\.(\d{2}) için hatırlatmayı oluşturdum\.$",
     lambda m: f"Reminder set for {_tarih_en(m[1])} at {m[2]}:{m[3]}."),
    (r"^(.+?) için zamanlayıcı kuruldu\.$", lambda m: f"Timer set for {_sure_en(m[1].lower())}."),
    (r"^(\d+) (?:bekleyen )?hatırlatman var: (.+)$",
     lambda m: f"You have {m[1]} pending reminder{'s' if m[1] != '1' else ''}: {_tarih_en(m[2])}"),
    (r"^Tam emin değilim: (.+)$", lambda m: f"I'm not completely sure: {_tarih_en(m[1])}"),
    (r"^Bir (?:bekleyen )?hatırlatman var: (.+)$", lambda m: f"You have one reminder: {_tarih_en(m[1])}"),
    (r"^Sana (.+) hatırlatıyorum\.$", lambda m: f"Reminder: {m[1]}."),
    (r"^Hatırlatma: (.+)\.$", lambda m: f"Reminder: {m[1]}."),
    (r"^İptal ettim: (.+)\.$", lambda m: f"Cancelled: {_tarih_en(m[1])}."),
    (r"^Şu hatırlatmayı sileyim mi: (.+)\? Onaylıyorsan 'evet, sil' de\.$",
     lambda m: f"Shall I delete this reminder: {_tarih_en(m[1])}? If so, say “yes, delete”."),
    (r"^Hangisini sileyim\? (.+?)\. Konusunu ya da saatini söyle\.$",
     lambda m: f"Which one should I delete? {_tarih_en(m[1])}. Tell me its subject or time."),
    (r"^Tamam, az önce kurduğum (.+?) hatırlatmasını iptal ettim\.$", lambda m: f"Okay, I cancelled the reminder I just set: {m[1]}."),
    (r"^(\d+) zamanlayıcıyı iptal ettim\.$", lambda m: f"I cancelled {m[1]} timers."),
    (r"^(?:Önce şunlara odaklanmanı öneririm|Bugünün önceliği bence şunlar|Sırayla şunları öneririm): (.+?)"
     r"(?: (\d+) iş daha bekliyor, onları sonraya bırakabiliriz\.)?$",
     lambda m: f"I'd suggest focusing on these first: {m[1]}" + (f" {m[2]} more can wait until later." if m[2] else "")),
    (r"^(.+) geliyor\.$", lambda m: f"Playing {m[1]}."),
    (r"^Bilgisayarında bulamadım, YouTube'da açıyorum\. (.+) geliyor\.$", lambda m: f"I couldn't find it on your computer, playing {m[1]} on YouTube."),
    (r"^Bilgisayarında (.+) kurulu görünmüyor\.$", lambda m: f"{m[1]} doesn't seem to be installed on your computer."),
    (r"^(.+) bu bilgisayarda kurulu değil\..*$", lambda m: f"{m[1]} is not installed on this computer."),
    (r"^Açık bir (.+?) bulamadım\. Hangi programı kapatayım\?$", lambda m: f"I couldn't find an open {m[1]}. Which program should I close?"),
    (r"^(.+) çarpı (.+) eşittir (.+)\.$", lambda m: f"{m[1]} times {m[2]} equals {m[3]}."),
    (r"^(.+) (artı|eksi|bölü) (.+) eşittir (.+)\.$", lambda m: _islem_en(m[0])),
    (r"^(.+) sayısının yüzde (\S+?)'\S* (.+)\.$", lambda m: f"{m[2]}% of {m[1]} is {m[3]}."),
    (r"^Ses yüzde (\d+)\.$", lambda m: f"Volume is at {m[1]}%."),
    (r"^Ses şu an yüzde (\d+)\.$", lambda m: f"The volume is now at {m[1]}%."),
    (r"^Pil yüzde (\d+), şarja takılı\.(.*)$", lambda m: f"Battery is at {m[1]}%, charging."),
    (r"^Pil yüzde (\d+), şarjda değil\.(.*)$",
     lambda m: f"Battery is at {m[1]}%, not charging." + (" I suggest plugging it in." if m[2].strip() else "")),
    (r"^(.+) için (\d+) gün kaldı, yani (.+): (.+)\.$",
     lambda m: f"{m[2]} days left until {_tarih_en(m[1]).replace('Yılbaşı', 'New Year')} ({_sure_en(m[3])}): {_tarih_en(m[4])}."),
    (r"^(.+) için (\d+) gün kaldı: (.+)\.$", lambda m: f"{m[2]} days left until {_tarih_en(m[1]).replace('Yılbaşı', 'New Year')}: {_tarih_en(m[3])}."),
    (r"^Fikir Kasası'na ekledim\..*$", lambda m: "Added to the Idea Vault."),
    (r"^Vikipedi'de (.+) bulamadım\..*$", lambda m: f"I couldn't find {m[1]} on Wikipedia."),
    (r"^(.+) diye bir yer bulamadım\..*$", lambda m: f"I couldn't find a place called {m[1]}. Could you say the city differently?"),
    (r"^Tamam\.$", "Okay."), (r"^Tamam!$", "Okay!"),
    (r"^(?:Not ettim|Tamam, aklımda|Tamam, unutmam|Aklımın bir köşesine yazdım)\.$", "Noted."),
    (r"^(?:Ne demek, her zaman|Rica ederim, başka bir şey olursa buradayım)\.$", "You're welcome."),
    (r"^Peki, vazgeçtim\. Hiçbir şeyi değiştirmedim\.$", "Okay, never mind. I didn't change anything."),
    (r"^Peki, silmedim\.$", "Okay, I didn't delete it."), (r"^Peki, bir şey yapmadım\.$", "Okay, I didn't do anything."),
    (r"^Peki, hatırlatma kurmadım\..*$", "Okay, I didn't set a reminder. What would you like me to do?"),
    (r"^Kayıtlı açık bir görevin yok\..*$", "You have no open tasks. Say “add task: …” to add one."), (r"^Kaydettim\.$", "Saved."), (r"^Görevlere ekledim\.$", "Added to your tasks."),
    (r"^Açıyorum\.$", "Opening."), (r"^Merhaba!?$", "Hello!"), (r"^Rica ederim\.?$", "You're welcome."),
    (r"^Ses açıldı\.$", "Sound is on."), (r"^Sesi ayarlayamadım\.$", "I couldn't change the volume."),
    (r"^Ses seviyesini okuyamadım\.$", "I couldn't read the volume level."),
    (r"^Mikrofonu kapattım, artık seni duyamam\..*$",
     "I turned the microphone off, I can't hear you now. To turn it back on, click the orb or press Ctrl+Alt+A."),
    (r"^Mikrofon açık\.$", "The microphone is on."), (r"^Mikrofonu açtım\..*$", "I turned the microphone on."),
    (r"^Paneli şu an açamadım\.$", "I couldn't open the panel right now."), (r"^Paneli açıyorum\.?$", "Opening the panel."),
    (r"^Kurulu bir hatırlatma yok\.$", "There are no reminders set."),
    (r"^Kurulu bir hatırlatma ya da zamanlayıcı yok\.$", "There are no reminders or timers set."),
    (r"^Kurulu bir zamanlayıcı yok\..*$", "There is no timer set."),
    (r"^Zamanlayıcıyı iptal ettim\.$", "I cancelled the timer."),
    (r"^Alarm!$", "Alarm!"), (r"^Alarm! Saat (\d{1,2})\.(\d{2})\.$", lambda m: f"Alarm! It's {m[1]}:{m[2]}."), (r"^Süre doldu!$", "Time's up!"),
    (r"^Kayıtlı proje bulamadım\.$", "I couldn't find any saved projects."),
    (r"^Bilgisayarı uyku moduna alayım mı\?$", "Shall I put the computer to sleep?"),
    (r"^Bu bilgisayarda pil bilgisi yok.*$", "There's no battery information on this computer; it may be a desktop PC."),
    (r"^Kapatılacak bir pencere bulamadım\.$", "I couldn't find a window to close."),
    (r"^Bunun cevabını bilmiyorum\..*$", "I don't know the answer to that."),
    (r"^Dosya dizinini hâlâ hazırlıyorum.*$", "I'm still building the file index; the first scan may take a few minutes. Could you try again shortly?"),
    (r"^(?:Bunu tam anlayamadım|Anlayamadım|Bunu anlayamadım).*$", NOT_UNDERSTOOD),
    (r"^Güncel kura şu an ulaşamadım.*$", "I can't reach the current exchange rate right now."),
    (r"^Çevrimdışı moddayım.*$", "I'm in offline mode."),
    (r"^Efendim\?$", "Yes?"), (r"^Efendim (.+)\.$", lambda m: f"Yes, {m[1]}?"),
    (r"^Hangi şarkıyı açayım\?$", "Which song should I play?"), (r"^Hangi videoyu açayım\?$", "Which video should I play?"),
    (r"^Tekrar söyler misin\?$", "Could you say that again?"),
    (r"^Ne zaman hatırlatayım\?$", "When should I remind you?"), (r"^Saat kaçta\?$", "At what time?"),
    (r"^(?:Neyi hatırlatayım|Tamam\. Neyi hatırlatayım|Tabii, neyi hatırlatayım|Olur\. Neyi hatırlatayım|"
     r"Tabii\. Ne için hatırlatma kuralım)\?$", "What should I remind you about?"),
    (r"^Neyi hatırlatayım\? Örneğin .*$", "What should I remind you about? For example: “to call John”."),
    (r"^Saat kaçta hatırlatayım\?$", "At what time should I remind you?"),
    (r"^(.+?) saat kaçta hatırlatayım\?$", lambda m: f"At what time should I remind you ({_tarih_en(m[1].lower())})?"),
    (r"^(.+?) ne zaman hatırlatayım\?$", lambda m: f"When should I remind you ({_tarih_en(m[1].lower())})?"),
    (r"^Tabii, (.+?)(?: için)? neyi hatırlatayım\?$", lambda m: f"Sure, what should I remind you about {_tarih_en(m[1])}?"),
]
_YANIT_DERLI = [(re.compile(d), k) for d, k in YANITLAR]

BRIFING_CUMLE = [  # günün özeti cümle cümle
    (r"^(Günaydın|İyi günler|İyi akşamlar|İyi geceler)(?: (.+?))?!$",
     lambda m: {"Günaydın": "Good morning", "İyi günler": "Good afternoon", "İyi akşamlar": "Good evening",
                "İyi geceler": "Good night"}[m[1]] + (f", {m[2]}!" if m[2] else "!")),
    (r"^Bugün (\d{1,2}) (\S+) (\S+)\.$",
     lambda m: f"Today is {DAY[GUN.index(m[3])]}, {MONTH[AY.index(m[2])]} {m[1]}." if m[2] in AY and m[3] in GUN else None),
    (r"^Bugün (\d+) hatırlatman var\.$", lambda m: f"You have {m[1]} reminder{'s' if m[1] != '1' else ''} today."),
    (r"^Bugün bir hatırlatman var\.$", "You have one reminder today."),
    (r"^İlki saat (\d{1,2}:\d{2}): (.+)\.$", lambda m: f"The first one is at {m[1]}: {m[2]}."),
    (r"^(\d+) açık işin var\.$", lambda m: f"You have {m[1]} open task{'s' if m[1] != '1' else ''}."),
    (r"^Bir açık işin var\.$", "You have one open task."),
    (r"^(?:Bence güne|İstersen önce) (.+) ile (?:başlayabiliriz|başlayalım)\.$", lambda m: f"I suggest starting the day with: {m[1]}."),
    (r"^Hatırlatayım, .*$", ""),     # Türkiye'nin resmî/dinî günleri İngilizce özette okunmaz
    (r"^Hava (-?\d+) derece\.$", lambda m: f"It's {m[1]} degrees."),
]
_BRIFING_DERLI = [(re.compile(d), k) for d, k in BRIFING_CUMLE]


def _uygula(derli, s):
    for d, k in derli:
        m = d.match(s)
        if m:
            r = k(m) if callable(k) else k
            if r is not None:
                return r
    return None


def yanit_cevir(metin):
    """ARYA'nın Türkçe yanıtını İngilizceye çevirir (tanınan kalıplar). Tanınmayan metin olduğu gibi kalır."""
    if not metin or not ingilizce():
        return metin
    s = metin.strip()
    r = _uygula(_YANIT_DERLI, s)
    if r is not None:
        return r
    cumleler = re.split(r"(?<=[.!?])\s+", s)
    if len(cumleler) > 1:
        ceviri = [_uygula(_BRIFING_DERLI, c) for c in cumleler]
        if any(c is not None for c in ceviri):
            parca = [(c if c is not None else (_uygula(_YANIT_DERLI, k) or k)) for c, k in zip(ceviri, cumleler)]
            return " ".join(p for p in parca if p)
    r = _uygula(_BRIFING_DERLI, s)
    return r if r is not None else metin


# ------------------------------------------------------------------ Yonetici bağlantısı
def bagla(Yonetici, Yanit):
    """Yonetici.metni_isle önüne İngilizce katmanını ekler (yalnız İngilizce modda etkin)."""
    if getattr(Yonetici, "_ingilizce_bagli", False):
        return
    asil = Yonetici.metni_isle

    def metni_isle(self, metin, kanal="ses"):
        if not ingilizce():
            return asil(self, metin, kanal)
        if yardim_mi(metin):
            return Yanit(HELP_EN, kategori="genel", motor="Command engine")
        try:
            from . import spv_arac
            if spv_arac.yapilandirma(getattr(self, "ayar", None)) and spv_arac.ILGILI.search(spv_arac._sade(metin)):
                return asil(self, metin, kanal)      # SPV Community Edition İngilizce yanıt verir
        except Exception:  # noqa: BLE001
            pass
        kalip = komuta_cevir(metin)
        if kalip:
            log.info("İngilizce komut Türkçe kalıba çevrildi")
        y = asil(self, kalip or metin, kanal)
        if y is not None:
            if getattr(y, "metin", None):
                y.metin = yanit_cevir(y.metin)
            if getattr(y, "icerik", None) and isinstance(y.icerik, str):
                y.icerik = yanit_cevir(y.icerik)
        return y

    Yonetici.metni_isle = metni_isle
    Yonetici._ingilizce_bagli = True
