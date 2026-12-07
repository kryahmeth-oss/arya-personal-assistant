"""ARYA'nın kendi başlattığı yardımcı süreçler (yerel model sunucusu, Piper, yazgı) ARYA kapanınca
— düzgün kapanış, çökme ya da zorla kapatma fark etmeksizin — kendiliğinden kapansın diye
Windows iş nesnesine (Job Object, KILL_ON_JOB_CLOSE) bağlanır.

Yalnızca açıkça bağlanan süreçler gruba girer: kullanıcı için açılan dosyalar, tarayıcı ya da
panel penceresi ARYA kapanınca KAPANMAZ. Windows dışında ya da hata olursa eski davranış sürer."""
import logging
import os

log = logging.getLogger("arya.surec")
_grup = None  # None: henüz denenmedi, 0: kullanılamıyor, int: tutamaç (süreç boyunca açık kalır)


def _grup_tutamaci():
    global _grup
    if _grup is not None or os.name != "nt":
        return _grup or 0
    try:
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.SetInformationJobObject.restype = wintypes.BOOL

        class Temel(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class GirdiCikti(ctypes.Structure):
            _fields_ = [(ad, ctypes.c_uint64) for ad in ("Read", "Write", "Other", "ReadT", "WriteT", "OtherT")]

        class Genis(ctypes.Structure):
            _fields_ = [("Temel", Temel), ("GC", GirdiCikti), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        h = k.CreateJobObjectW(None, None)
        if not h:
            _grup = 0
            return 0
        bilgi = Genis()
        bilgi.Temel.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k.SetInformationJobObject(h, 9, ctypes.byref(bilgi), ctypes.sizeof(bilgi)):  # 9: Extended limit
            k.CloseHandle(h)
            _grup = 0
            return 0
        _grup = h
    except Exception:
        log.debug("Süreç grubu kurulamadı", exc_info=True)
        _grup = 0
    return _grup


def bagla(surec):
    """subprocess.Popen nesnesini ARYA ile birlikte kapanacak gruba ekler. Başarılıysa True."""
    if os.name != "nt" or surec is None:
        return False
    try:
        h = _grup_tutamaci()
        if not h:
            return False
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.AssignProcessToJobObject.restype = wintypes.BOOL
        ok = bool(k.AssignProcessToJobObject(h, int(surec._handle)))
        if not ok:
            log.debug("Süreç gruba eklenemedi (hata %s)", ctypes.get_last_error())
        return ok
    except Exception:
        log.debug("Süreç gruba eklenemedi", exc_info=True)
        return False
