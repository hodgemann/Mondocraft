# Installation and setup

[Back to the README](../README.md)

## Setup on a new computer

On Windows, the `Mondocraft-VERSION-windows-x64-setup.exe` installer from the
[latest release](https://github.com/hodgemann/Mondocraft/releases/latest) includes
the runtime and dependencies. Choose its installation folder, then open
**Mondocraft** from the Start menu. See [Windows installer](windows-installer.md)
for compatibility, uninstall behavior and the local build recipe.

For a source installation:

1. Clone the repository or unpack the program folder. Install Python 3.10+, then make a virtual environment in the mondocraft folder and install `requirements.txt` into it:

   - Linux / macOS / WSL:  `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
   - Windows:  `py -m venv .venv` then `.venv\Scripts\pip install -r requirements.txt`

   The dependencies include `cryptography`, spaCy and the large English model `en_core_web_lg` (a 382 MB download). The grammar-based [remix styles](usage.md#prompt-remixing) use spaCy; a minimal installation with `cryptography` offers Splice alone.
   Install ffmpeg as well (Debian or Ubuntu: `sudo apt install ffmpeg`; macOS: `brew install ffmpeg`; Windows:
   `winget install ffmpeg`): it grabs video frames for reference images (**⧉ Frame** and the frame picker).

2. Start it:

   - Linux / macOS / WSL:  `./start.sh`  (prints the URL; `./stop.sh` stops it; uses `.venv` when it exists)
   - Windows PowerShell 5.1:  `.\start.ps1` (prints the URL; `.\stop.ps1` stops it).
     Use `.\start.ps1 -Port 9000` for an explicit port, or `$env:PORT = "9000"`; otherwise it uses the port saved in Options.
     If your execution policy blocks local scripts, run `powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1`
     (and the same command with `stop.ps1` to stop); this changes policy only for that process.
     Startup waits up to 30 seconds; `-TimeoutSeconds 60` allows longer. Logs go to `mondocraft.log` and `mondocraft.err.log`. Use the PowerShell start/stop pair together.

3. Open the ⚙ Options panel and paste your key for each provider you use under **API keys**, then press Save.
   Set your download folder there too, by typing it or pressing **Browse** to pick it in your system's folder dialog (on Linux this needs `zenity` or `kdialog`); it saves when you leave the field, press Enter or pick a folder. Keys pasted there are encrypted with a local key file in `secrets/`, so the
   app opens ready to generate; anyone who can read this folder can decrypt them. To protect the WaveSpeed key with
   a passphrase instead, use **WaveSpeed key with a passphrase** in Options.
   (`WAVESPEED_API_KEY` in the environment works for WaveSpeed.)

### Provider keys and the model picker

Each provider row in **API keys** has a **Get a key** link. Saving checks the key and enables that provider’s integrated models. If none are in the picker, saving adds a starting selection. **Options → Models in the picker** lets you change that selection afterward. The provider name distinguishes matching models served by different providers.

### On macOS

- Install Python 3.10+ from python.org or with Homebrew: `brew install python`. The launcher uses the virtual environment created in step 1.
- `start.sh` and `stop.sh` need macOS 12.3 (Monterey) or newer. On older versions, run `.venv/bin/python server.py` and
  open http://127.0.0.1:8765.
- If `./start.sh` answers "permission denied", run `chmod +x start.sh stop.sh` once.
- **Browse** opens the system folder dialog.

## Local files and encryption

Created on first use and kept out of git: `secrets/` (encrypted API keys and local encryption keys), `config.json`
(download folder, discounts, model menu, generation picker limit, advanced options), `history.jsonl` (generation history), `prompts.json` (saved
prompts), `remix_rejections.json` (rejected remix hashes), `prompt_rejections.json` (rejection counts), `model_updates.json` (model list snapshot and unread additions), `refurls.json` (cached provider URLs), `workspaces/`, `mondocraft.log` and `downloads/`. Use [Backup and restore](usage.md#backup-and-restore) to transfer saved work and settings.

**Encrypt prompt files** in Options (off by default) encrypts `prompts.json`, `history.jsonl` and
`remix_rejections.json` using the local key file `secrets/prompts.key`. Turning it off rewrites them as plain text. Copy `secrets/prompts.key` along with encrypted prompt
files: they are unreadable without it. `prompt_rejections.json` holds only hashes and stays plain. **⤓ Export .txt**
writes plain text.

## Other devices on your network

Turn on **Options → Network access** to open Mondocraft from phones, tablets and other computers on the same Wi-Fi.
The panel shows the address and a six-digit pairing code, with a QR code holding both: scan it with a phone's
camera, or open the address on the other device and type the code. Each code pairs one device and is then replaced
(also after five wrong tries, and whenever you press **New code**); a paired device stays paired
until you press **Remove** beside it. Paired devices use everything except Network access itself, and their
**Browse** lists the Mondocraft computer’s folders in the page.
Other devices connect using the displayed IP address.

Under WSL, Windows has to pass the connections on. After Windows' administrator prompt, **Set up Windows** adds a
port forward (`netsh interface portproxy`) from Windows' network address to WSL and a Windows Firewall rule
`Mondocraft-<port>` for private networks. After WSL restarts, use the button again to update the forwarded address. With
WSL set to mirrored networking, the button adds a Hyper-V firewall rule instead. On Windows and macOS without WSL, the system asks whether to allow the connection the first time.

## Advanced options

Open **Options → Advanced options** to set the local app port and provider-specific settings, including startup model checks and connection addresses. Changes take effect after restarting the app.

The startup model check is on by default. The `--port` argument and `PORT` environment variable override the saved port. Environment overrides for model checks and provider addresses take precedence over the corresponding saved settings.
