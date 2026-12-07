# Third-party components

ARYA Community Edition's own code is MIT-licensed. **No third-party package or model is bundled in this repository or in the release ZIP.** Packages are installed from PyPI by `KURULUM.bat`, and models are downloaded from their official sources on your computer. Each keeps its own license; the list below is a convenience summary — the license shipped with each component is authoritative.

## Python packages (requirements.txt)

| Package | Used for | License |
|---|---|---|
| faster-whisper | speech recognition | MIT |
| vosk | wake word | Apache-2.0 |
| sounddevice | microphone / audio | MIT |
| numpy | audio processing | BSD-3-Clause |
| miniaudio | audio playback | MIT |
| edge-tts | online female voices (Microsoft Edge read-aloud service) | LGPL-3.0 (earlier releases GPL-3.0) |
| yt-dlp | finding music on YouTube | Unlicense |
| psutil | system information, process handling | BSD-3-Clause |
| pypdf | reading PDFs | BSD-3-Clause |
| pycaw (Windows) | volume control | MIT |
| comtypes (Windows) | Windows voice, audio APIs | MIT |
| winrt-* (Windows) | media keys / now playing | MIT |

Optional (`requirements-opsiyonel.txt`): python-docx (MIT), openpyxl (MIT), av / PyAV (BSD-3-Clause).

## Models and services downloaded or used at runtime

- **Vosk small models** (`vosk-model-small-en-us-0.15`, `vosk-model-small-tr-0.3`) — downloaded from alphacephei.com; Apache-2.0 (see the Vosk models page).
- **Whisper “small”** (CTranslate2 conversion used by faster-whisper) — downloaded from Hugging Face; MIT (OpenAI Whisper).
- **Microsoft Edge online voices** (Jenny, Emel) — Microsoft's online read-aloud service, used through `edge-tts`; not an official API, subject to Microsoft's terms and availability.
- **Open-Meteo** — weather and geocoding (no key); data under CC BY 4.0, see open-meteo.com.
- **Wikipedia** — summaries via the public API; content CC BY-SA.
- **Central Bank of the Republic of Türkiye (TCMB)** — public daily exchange-rate XML, used only for the Turkish currency commands.
- **YouTube** — opened in your browser; subject to YouTube's terms.
- **AI providers** (optional, your own key) — Groq, Google Gemini, OpenRouter, NVIDIA, Cloudflare; each provider's terms apply. The AI page shows whether a free tier may use requests for training.

## Optional tools (araclar\)

- **Local AI** (`YEREL_YZ_KURULUM.bat`) — llama.cpp (MIT) from its GitHub releases and a small open model from Hugging Face; check the model card for its license.
- **Offline Turkish female voice** (`YEREL_TURKCE_SES_KURULUM.bat`) — yazgı-tts from Hugging Face with PyTorch CPU; the code is noted as Apache-2.0, **check the model weights' license yourself before use**.

## Smart Project Vault Community Edition

Optional, separate project (MIT): [https://github.com/kryahmeth-oss/smart-project-vault](https://github.com/kryahmeth-oss/smart-project-vault). ARYA only calls its local bridge (`spv_bridge.py`) when you set its folder. `asistan/spv_arac.py` is based on the integration file shipped with SPV CE (MIT).
