"""yazgı-tts kadın sesi için küçük yerel sunucu (yalnızca 127.0.0.1). ARYA'nın ayrı ses ortamında çalışır:
    yz\\ses\\yazgi_venv\\Scripts\\python.exe yazgi_sunucu.py <port>
Kurulum bu dosyayı yz\\ses\\ klasörüne kopyalar.

ARYA 5:
  * İş parçacığı sayısı 6 (bu bilgisayarda ölçülen en hızlı değer; YAZGI_IS_PARCACIGI ile değiştirilebilir).
  * /akis: ses üretilirken parça parça gönderilir (ham 16 bit PCM, 24 kHz, tek kanal). İstemci ilk parçalar gelir
    gelmez çalmaya başlar; ilk ses gecikmesi kısalır.
Metin günlüğe yazılmaz; yalnız hata türü yazılır."""
import io
import json
import os
import sys
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import torch
from yazgi_tts import RATE, YazgiTTS

torch.set_num_threads(int(os.environ.get("YAZGI_IS_PARCACIGI", "6")))
TTS = YazgiTTS()
import threading  # noqa: E402

KILIT = threading.Lock()  # tek model: aynı anda tek üretim (stream() paylaşılan tampon kullanır)


def _pcm(dizi):
    dizi = np.asarray(dizi, dtype=np.float32).reshape(-1)
    return (np.clip(dizi, -1, 1) * 32767).astype(np.int16).tobytes()


class Isleyici(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == "/saglik" else 404)
        self.end_headers()

    def _govde(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _izinli(self):
        """6.2 (B31): yalnız ARYA'nın kendi isteği. Tarayıcıdaki bir site Origin gönderir ve application/json gövdeyi
        ön-kontrolsüz yollayamaz; Host 127.0.0.1/localhost değilse (DNS yeniden bağlama) reddedilir."""
        host = (self.headers.get("Host") or "").split(":")[0]
        if host not in ("127.0.0.1", "localhost"):
            return False
        if self.headers.get("Origin") or self.headers.get("Referer"):
            return False
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            return False
        return int(self.headers.get("Content-Length") or 0) <= 64_000

    def do_POST(self):
        if self.path not in ("/tts", "/akis"):
            self.send_response(404)
            self.end_headers()
            return
        if not self._izinli():
            self.send_response(403)
            self.end_headers()
            return
        g = self._govde()
        metin, ses = g.get("text") or "", g.get("voice") or "female-01"
        if self.path == "/akis":
            self.send_response(200)
            self.send_header("Content-Type", "audio/L16")
            self.send_header("X-Ornek-Hizi", str(int(RATE)))
            self.end_headers()
            try:
                with KILIT:
                    for parca in TTS.stream(metin, voice=ses):
                        self.wfile.write(_pcm(parca))
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as e:
                print("yazgi akis hatasi:", type(e).__name__, file=sys.stderr, flush=True)
            self.close_connection = True
            return
        try:
            with KILIT:
                dizi = TTS.say(metin, voice=ses)
        except Exception as e:  # metni günlüğe yazma; yalnız hata türü
            print("yazgi sentez hatasi:", type(e).__name__, file=sys.stderr, flush=True)
            self.send_response(500)
            self.end_headers()
            return
        tampon = io.BytesIO()
        with wave.open(tampon, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(int(RATE))
            w.writeframes(_pcm(dizi))
        veri = tampon.getvalue()
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(veri)))
        self.end_headers()
        self.wfile.write(veri)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Isleyici).serve_forever()
