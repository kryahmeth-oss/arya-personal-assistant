# ARYA Community Edition

**Your computer. Your assistant. Your control.**

A free, open-source personal assistant for Windows — voice and text, English and Turkish, running on your own computer.

[Download v1.0.0](https://github.com/kryahmeth-oss/arya-personal-assistant/releases/latest) · [Türkçe README](README_TR.md) · [User guide](docs/USER_GUIDE.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)

ARYA listens for “Hey ARYA”, answers with a female voice, keeps your reminders, notes, tasks and projects in a local database, searches your files, and has a local web panel for everything else. No account, no subscription, no paid service.

## Features

- **Voice and text assistant** — wake word (“Hey ARYA”), click-to-talk orb, typing window (Ctrl+Alt+A) and a text console mode.
- **Female voice only** — Jenny (English) / Emel (Turkish) via Microsoft Edge online voices; offline a Windows English female voice or the optional local Turkish female voice. A male voice is never selected automatically.
- **English and Turkish** — English is the default interface language; Turkish is one click away. Turkish has the full command set; English covers the core commands listed in the user guide.
- **Reminders, timers, calendar and tasks** — natural-language reminders (“remind me tomorrow at 9 am about the meeting”), task priorities, daily briefing.
- **Projects, notes, ideas, decisions** — a local “second brain” with a modern panel.
- **File search and management** — indexes only the folders you choose; open, find and protect files.
- **Local computer tools** — open apps, volume and media keys, battery, microphone on/off, calculator, day counter.
- **Optional AI providers** — bring your own key for free tiers (Groq, Google Gemini free quota, OpenRouter free models, NVIDIA trial, Cloudflare Workers AI free plan). Free tiers are subject to each provider's rate limits, quotas and terms, which can change. ARYA never calls paid endpoints. ARYA works fully without AI.
- **Optional [Smart Project Vault Community Edition](https://github.com/kryahmeth-oss/smart-project-vault) connection** — ask about your projects and backups by voice.
- **Local and private** — data stays in the ARYA folder; the panel listens only on 127.0.0.1; logs do not contain raw conversations; raw audio is not recorded by default.

## Requirements

- Windows 10/11, 64-bit
- About 2 GB of free disk space (Python environment and speech models)
- A microphone (optional — typing works too)
- Internet for the first setup; afterwards most features work offline (online voice, weather, Wikipedia, YouTube and AI providers need the internet)

## Install

1. Download `arya-personal-assistant-v1.0.0.zip` from the [latest release](https://github.com/kryahmeth-oss/arya-personal-assistant/releases/latest) and unzip it to a folder you own (for example `Documents\ARYA`).
2. Run **KURULUM.bat**. It installs Python 3.12 if needed, creates `.venv`, installs the packages from PyPI and downloads the speech models from their official sources.
3. ARYA starts and the panel opens a short setup wizard (language, name, city, replies, optional AI, optional SPV).

Then use **BASLAT.bat** (start), **KAPAT.bat** (close) or the “ARYA Community” desktop shortcut. **KALDIR.bat** removes the shortcuts without touching your data. More helpers are in `araclar\` (tools). See the [user guide](docs/USER_GUIDE.md).

## Try it

Say “Hey ARYA”, wait for “Yes?”, then for example:

- “what time is it” · “remind me in 10 minutes to call mom” · “set a timer for 5 minutes”
- “add task: finish the report” · “show my tasks” · “note: buy bread” · “good morning”
- “what's the weather in London tomorrow” · “play jazz” · “what is 12 times 7” · “help”

## Folder layout

- `arya.py`, `asistan\` — the program
- `KURULUM.bat`, `BASLAT.bat`, `KAPAT.bat`, `KALDIR.bat`, `kur.ps1` — install, start, close, remove shortcuts
- `araclar\` — optional tools (typing window, restart, microphone setup, console, local AI, offline Turkish voice)
- `docs\` — user guide (English and Turkish)
- `gunluk.json`, `ozel_gunler.json`, `rutinler.json` — editable habit reminders, special days and routines
- Created on first run, never committed: `.venv\`, `veri\`, `kayitlar\`, `yedekler\`, `modeller\`, `onbellek\`, `ayarlar.json`, `durum.json`

## Release testing (v1.0.0)

- Accepted by the maintainer on a real Windows PC: clean install with KURULUM.bat, English interface, English typed and voice commands, Turkish interface, Turkish typed and voice commands.
- Automated checks before release: clean install into a fresh virtual environment, text-mode start, core English/Turkish commands, panel language switch and setup wizard, Smart Project Vault CE bridge with fictional sample data, and a scan for personal data and secrets.

## Honest limits

- ARYA's command engine was originally built for Turkish. In English the core commands are reliable; other wording may need an AI provider, and some less common replies can still appear in Turkish.
- Built and used on Windows. The text console runs on Linux for development, but voice, media keys and the Windows voice are Windows-only.
- Edge online voices are Microsoft's read-aloud service used through the community `edge-tts` package, not an official API; availability can change.
- The optional local AI and offline Turkish voice are large downloads and are slow on modest hardware.

## Privacy and safety

- Your data never leaves your computer unless you use an online feature. Sensitive content is read with the local voice only.
- API keys are stored encrypted (Windows DPAPI) and never written to logs or code.
- ARYA asks for explicit confirmation before deleting files, overwriting approved files, sending messages or anything irreversible, and never runs AI-generated text as a system command.
- See [SECURITY.md](SECURITY.md).

## License

MIT — see [LICENSE](LICENSE). Third-party packages and models are installed or downloaded from their official sources and keep their own licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
