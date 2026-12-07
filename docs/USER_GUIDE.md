# ARYA Community Edition — User Guide

ARYA is a free, open-source personal assistant for Windows. It listens for “Hey ARYA”, answers with a female voice, and runs on your own computer. All your notes, tasks, reminders and settings stay in the `veri` folder inside the ARYA folder.

## Install

- Requirements: Windows 10 or 11 (64-bit), a microphone (optional — ARYA also works by typing), an internet connection for the first setup.
- Unzip the ARYA folder anywhere you like, for example in your Documents folder.
- Double-click **KURULUM.bat** (KURULUM means “setup”). It installs Python 3.12 if needed, creates ARYA's own Python environment (`.venv`), installs the packages from PyPI and downloads the speech models (Vosk wake-word models for English and Turkish, ~40 MB each, and the Whisper “small” speech recognition model, ~500 MB, from Hugging Face).
- At the end you are asked whether ARYA should start with Windows and whether to test the microphone.
- On the first start the panel opens with a short setup wizard: language, how ARYA should address you, your city for the weather, voice/text replies, an optional AI provider and an optional Smart Project Vault connection.

## Start, stop, uninstall

- **BASLAT.bat** starts ARYA (or use the “ARYA Community” desktop shortcut). Starting it again brings the running ARYA to the front.
- **KAPAT.bat** closes the ARYA that runs from this folder (and only its own helper processes).
- **KALDIR.bat** removes the shortcuts. It does not delete your data; delete the folder yourself if you want to remove ARYA completely (back up `veri` first if you need it).
- The `araclar` (tools) folder has extra helpers: typing window, safe restart, microphone setup, text-only console mode, Windows check, optional local AI and optional offline Turkish voice.

## Talking to ARYA

- Say “Hey ARYA” (or just “ARYA”) and then your request, or click the orb in the corner of the screen.
- Press Ctrl+Alt+A or use “Type to ARYA” in the orb menu to type instead of speaking.
- Right-click the orb for the menu: listen now, daily briefing, quiet mode, open panel, restart, quit.
- Type or say “help” to see the English commands.

## What works in English

- Time and date: “what time is it”, “what's the date today”.
- Reminders: “remind me in 10 minutes to call mom”, “remind me tomorrow at 9 am about the team meeting”, “remind me on Monday at 10 to call the dentist”, “show my reminders”, “cancel the last reminder”.
- Timers: “set a timer for 5 minutes”, “cancel the timer”.
- Notes: “note: buy bread”, “show my notes”.
- Tasks: “add task: finish the report”, “show my tasks”.
- Ideas: “I have an idea: …” (saved to the Idea Vault).
- Daily briefing: “good morning”, “what's on today”.
- Weather: “what's the weather”, “what's the weather in London tomorrow”, “will it rain tomorrow”.
- Apps and files: “open notepad”, “find budget” (searches only the folders you add in Settings).
- Music on YouTube: “play jazz”, “pause”, “next song”, “volume up”, “set volume to 50”.
- Calculator: “what is 12 times 7”, “15% of 200”.
- Day counter: “how many days until new year”, “how many days until December 25”.
- Wikipedia: “who is Ada Lovelace”, “what is photosynthesis” (internet needed).
- Microphone: “turn off the microphone”, “turn on the microphone”. Panel: “open the panel”.
- With a free AI provider key (panel → AI) ARYA understands more freely worded requests too.
- Honest limits: ARYA's command engine was built in Turkish. The commands above are translated reliably; other requests may not be understood in English without an AI provider, and a few less common replies may still appear in Turkish. Turkish has the full command set.

## Voice

- Female voice only: Jenny (English) and Emel (Turkish) are Microsoft Edge online voices and need the internet. ARYA never switches to a male voice by itself.
- Offline: English uses a Windows English female voice if one is installed (for example Microsoft Zira); Turkish uses the optional local female voice (`araclar\YEREL_TURKCE_SES_KURULUM.bat`). Otherwise the reply is shown as text.
- Privacy: by default only general content (time, weather, music, chat) is read by the online voice; reminders, notes, tasks and other categories use the local voice (or are shown as text) until you allow them in Settings → Privacy and voice. Sensitive content (passwords, IBANs and similar) is read with the local voice (on by default).
- Raw audio is not recorded by default.

## The panel

- Open it from the orb menu, by saying “open the panel”, or from the link the text console prints. It only runs on this computer (127.0.0.1) and needs ARYA's own key.
- Pages: Home, Chat with ARYA, Tasks, Calendar, Meeting Prep, Projects, Notes, Ideas, File Search, Document Desk, Knowledge Library, Decision Log, Memory, Daily Reports, AI, Settings and more.
- The 🌐 EN/TR chip at the top switches the language. The voice language changes after ARYA restarts.

## AI providers (optional)

- ARYA works without any AI service. You can add your own key for a free provider (Groq, Google Gemini free quota, OpenRouter free models, NVIDIA trial, Cloudflare Workers AI free plan) on the AI page.
- Keys are stored encrypted on this computer (Windows DPAPI) and are never written to logs.
- ARYA never calls a paid endpoint, never switches to a paid model and never buys credits. Read each provider's terms; some free tiers may use your requests for training (shown on the AI page).
- Private documents, passwords and your memory are not sent to AI services automatically.

## Smart Project Vault (optional)

- If you use Smart Project Vault Community Edition (https://github.com/kryahmeth-oss/smart-project-vault), enter its folder in Settings or in the setup wizard. ARYA then answers project and backup questions (“where did I leave off”, “back up my projects”) through SPV's local bridge.
- ARYA works fully without SPV. Only the Community Edition is supported.

## Your data

- Everything is stored in the `veri` folder (SQLite database), `kayitlar` (logs, without raw conversations), `yedekler` (automatic backups) and `ayarlar.json` (settings).
- Nothing is uploaded unless you use an online feature (voice, weather, Wikipedia, YouTube, AI provider).
- Settings → “Data locations and backups” shows the folders and lets you back up or export your data.

## Troubleshooting

- ARYA does not hear you: run `araclar\MIKROFON_AYARI.bat` and pick your microphone.
- Nothing happens on start: run `araclar\KONSOL.bat` to see messages, or look at `kayitlar\arya.log`.
- Speech models missing: run KURULUM.bat again (it skips what is already installed).
