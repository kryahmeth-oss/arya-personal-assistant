# Changelog

## 1.0.0 — 2026-12-07 — first public release

First Community Edition, based on the working ARYA 6.2 architecture and prepared for general use.

- Accepted on a real Windows PC: clean install, English and Turkish interface, English and Turkish typed and voice commands.

- English interface (default) and Turkish; language switch in the panel (🌐 EN/TR) and in the setup wizard.
- English command layer: core commands (time, date, reminders, timers, notes, tasks, ideas, briefing, weather, apps, files, music, volume, calculator, day counter, Wikipedia, microphone, panel) are mapped to ARYA's engine and replies are translated. `help` lists them.
- English voice: Whisper in English, English Vosk wake-word model, Jenny female voice online; Windows English female voice offline when available. No male voice is ever selected automatically.
- First-run setup wizard in the panel: language, name, city, replies, optional AI provider, optional Smart Project Vault.
- Optional [Smart Project Vault Community Edition](https://github.com/kryahmeth-oss/smart-project-vault) connection (folder set in Settings / wizard).
- New launchers: KURULUM.bat, BASLAT.bat, KAPAT.bat (closes only the ARYA in this folder), KALDIR.bat; helpers in `araclar\`.
- Installer downloads both English and Turkish wake-word models so the language can be switched later.
- Removed: personal integrations, personal paths, personal data, measurement tools of the personal edition, the company-specific technical document checker.
- Witty half-hour reminders are included but off by default (`gunluk.json` → `esprili_hatirlatmalar.acik`).
