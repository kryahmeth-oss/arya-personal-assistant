# Security Policy

## Reporting a vulnerability

Please report security problems privately through GitHub's “Report a vulnerability” (Security Advisories) on this repository instead of opening a public issue. Do not include personal data or real API keys in the report.

## Security model

- **Local panel.** The panel listens on 127.0.0.1 only, checks the Host header and requires a random per-start key (`X-Arya-Anahtar`).
- **Keys and secrets.** AI provider keys are stored encrypted with Windows DPAPI (`veri\bulut_anahtarlar.aryasifre`) and are never written to logs, code or settings files. Passwords are not kept in general memory.
- **Logs.** Logs do not contain raw conversations; diagnostic mode records only intent types and safe parameters.
- **Audio.** Raw audio is not recorded by default.
- **Online voice.** Only the content categories you allow are sent to the online voice; sensitive content (passwords, IBANs and similar) is read with the local voice.
- **AI providers.** Optional, bring-your-own-key, free tiers only. ARYA never calls paid endpoints, never switches to a paid model, never buys credits, and does not send private documents, passwords or memory automatically.
- **No command execution of model output.** Text produced by AI models is never executed as a system command.
- **Confirmation.** Deleting user files, overwriting approved files, sending messages on your behalf, publishing and other irreversible actions require explicit confirmation.
- **Offline mode.** In local (offline) mode ARYA does not reach the network.

## Supported versions

| Version | Supported |
|---------|-----------|
| 1.0.x   | ✅        |
