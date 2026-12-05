# Installation and setup

[Back to the README](../README.md)

## Setup on a new computer

On Windows, the [1.135.4 Windows x64 installer](https://github.com/hodgemann/Mondocraft/releases/download/v1.135.4/Mondocraft-1.135.4-windows-x64-setup.exe) includes
the runtime and dependencies. A [SHA-256 checksum](https://github.com/hodgemann/Mondocraft/releases/download/v1.135.4/Mondocraft-1.135.4-windows-x64-setup.exe.sha256) is available. Choose its installation folder, then open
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
     Startup waits while the server loads its history, which takes longer with many results; it reports a failure only
     when the server exits. Logs go to `mondocraft.log` and `mondocraft.err.log`. Use the PowerShell start/stop pair together.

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

On Windows, saving or restoring secrets applies a protected access list allowing only the running
user, SYSTEM and built-in Administrators. Since 1.123.5, both the web server and MCP server also
protect an existing `secrets/` directory and every immediate regular file at startup, including
leftover staging and rollback files. Already-correct access lists are left alone. This startup step
does not create an absent directory, traverse subdirectories, read or rewrite secret contents,
change keys or change the portable encryption format. Links and reparse points are rejected;
inaccessible files stop startup with a permission error rather than taking ownership. A failed
pass preserves file contents; the next start retries the remaining files. Native Windows Python
3.10 checks cover inherited broad access, unchanged bytes and modification times, an idempotent
second pass and Win32 permission failures. POSIX startup does not migrate file permissions;
new private directories and files use modes 0700 and 0600. Windows access lists restrict other
ordinary users, not administrators or processes running as the same user.

This protection covers `secrets/`, not every saved prompt, history file, download or
copy of a backup elsewhere. Prompt encryption and the portable key files do not
isolate data from someone who can read both the encrypted files and their keys.
Full backups carry those keys; see [Backup and restore](usage.md#backup-and-restore).

## Other devices on your network

Mondocraft keeps local control at `http://127.0.0.1:<local-port>` and serves other devices through a separate **HTTPS** listener (port **9443** by default). Network access off closes that listener. Provider API HTTPS is separate from this browser connection.

On the Mondocraft computer, open the local page and turn on **Options → Network access**. Mondocraft automatically saves the public `mondocraft-ca.crt` in its home folder, beside `secrets/`, and keeps it aligned with the current CA after certificate reset. Transfer that file through a channel you already trust, such as a cable or an authenticated file transfer. The **Download CA certificate** link remains available; the browser controls where that download is saved. Compare its **SHA-256 certificate fingerprint** with the one shown on the host, using the client's certificate viewer before granting trust. Where OpenSSL is installed, `openssl x509 -in mondocraft-ca.crt -noout -fingerprint -sha256` displays the certificate fingerprint; hashing the PEM file itself gives a different value. Never obtain the initial root from the old unauthenticated LAN page.

Importing this root grants **certificate-signing trust**, not just permission to open one page. Only transfer the public `.crt`; keep `secrets/tls-identity.pem`, which contains the CA signing key and server key, private. Mondocraft never installs trust automatically. Do not bypass a browser certificate warning: check the fingerprint, import, address and device clock instead.

Client trust paths below were checked against vendor documentation on 2026-11-14. Menu names depend on OS version. Actual imports and Firefox behavior on the user's devices remain manual checks.

- **Windows:** open `certmgr.msc` for your user, select **Trusted Root Certification Authorities → Certificates → All Tasks → Import**, and import the verified public CA. To manage computer-wide trust, use MMC's Certificates snap-in for **Computer account → Local computer**, requiring administrator approval. See [Microsoft's certificate-store instructions](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/trusted-root-certification-authorities-certificate-store).
- **macOS:** add the verified certificate to Keychain Access, open it, expand **Trust**, and grant SSL trust. Authenticate when asked. Apple's [certificate import](https://support.apple.com/en-ca/guide/keychain-access/kyca2431/mac) and [trust settings](https://support.apple.com/en-ca/guide/keychain-access/kyca11871/mac) describe the standard controls.
- **Linux:** for Ubuntu/Debian system trust, place the verified PEM `.crt` in `/usr/local/share/ca-certificates/` and run `sudo update-ca-certificates`. On RHEL, use `/etc/pki/ca-trust/source/anchors/` and `sudo update-ca-trust`. Browser stores can be separate; use the Firefox path below when needed. See [Ubuntu](https://ubuntu.com/server/docs/how-to/security/install-a-root-ca-certificate-in-the-trust-store/) and [Red Hat](https://docs.redhat.com/en/documentation/red_hat_enterprise_linux/10/html/securing_networks/using-shared-system-certificates).
- **iPhone/iPad:** install the transferred certificate profile through Settings, then open **Settings → General → About → Certificate Trust Settings** and enable full trust for that root. Installing the profile alone does not grant SSL trust. See [Apple's manual certificate trust instructions](https://support.apple.com/en-us/102390).
- **Android:** open **Settings → Security & privacy → More security settings → Encryption & credentials → Install a certificate**, then choose **CA certificate**, select the verified file and approve the system trust request. Manufacturer labels vary; choose the CA/root option rather than a Wi-Fi or client identity. [Google's credential settings](https://support.google.com/pixelphone/answer/2844832?hl=en) locate certificate management; [Android's CA-installation code](https://android.googlesource.com/platform/packages/apps/Settings/+/ca593c59ba50236a0035759a43fb6a790e8f0831/src/com/android/settings/security/InstallCaCertificateWarning.java) defines the separate CA trust approval. Managed devices can restrict imports.
- **Firefox:** desktop **Settings → Privacy & Security → Certificates → View Certificates → Authorities → Import** imports the verified CA; enable trust for identifying websites. Firefox also supports OS roots on Windows, macOS and Android; check its third-party-root trust setting if the OS import is not recognized. Linux browser trust needs separate attention. See [Mozilla's certificate import](https://wiki.mozilla.org/CA/Changing_Trust_Settings) and [private CA documentation](https://support.mozilla.org/en-US/kb/setting-certificate-authorities-firefox).

Copying the file alone does not grant trust: import it on each client. Once imported, the browser or operating system retains its own copy, so the transferred file does not need to remain in Downloads or a program folder. Keep the host’s automatic public copy available for setting up further devices.

After import, open the panel's exact `https://<IP>:<HTTPS-port>` address on the other device. The certificate covers that IPv4 address; substituting a machine name is unsupported. The QR code includes the address and pairing code. Each code pairs one browser and is replaced after use, five wrong attempts, or **New code**. Trusting the CA does not pair a browser. **Remove** revokes the listed browser. Paired browsers retain full administrative and folder access, apart from Network access itself and the operating system's folder dialog.

Pair only devices and users you trust with the whole installation. A paired browser can
change settings and provider credentials, manage API connections, create/import/remove
workspaces, and export or restore full backups, including secrets and decryption keys.
HTTPS protects the connection; pairing grants this administrative access without separate
permission levels. Network setup, pairing management and certificate controls remain local-only.

**Browse** on another device lists readable, non-hidden folders on the Mondocraft
computer, including external disks and other Windows drives. It does not browse the
client device or restrict navigation to the download or workspace folders. Local
**Browse** uses the operating system's folder dialog.

For an existing HTTP LAN installation, **copy any unsent prompt first**. Open the new HTTPS address after importing the verified CA, then pair again. HTTP cookies and origin storage cannot transfer automatically to HTTPS; old device tokens are invalidated once. No plaintext LAN fallback or redirect is provided. An already-open HTTPS tab resumes polling after restart, Network access off/on and ordinary certificate renewal, preserving its prompt, settings and loaded viewer.

Under **WSL NAT**, **Set up Windows** asks for administrator approval to forward only the HTTPS port from Windows' network address to WSL and open it on Private/Domain networks. The certificate uses Windows' client-facing IP even before forwarding is ready. After WSL's IP changes, run setup again. Mirrored WSL uses a Hyper-V firewall rule instead; native Windows uses an ordinary inbound HTTPS firewall rule. Setup never exposes the local HTTP control port. Set a trusted home network to Private in Windows Settings if Windows reports it as Public.

Setup removes only firewall rules matching Mondocraft's complete expected settings. New port forwards have an exact ownership record, allowing safe cleanup after address/port changes. Legacy portproxy rows lack that record and remain for manual review in Windows, even if their port matches; remove only entries you have confirmed belong to the old installation. An unowned forward occupying the chosen HTTPS port stops setup rather than being overwritten. The old local port now binds only loopback in Mondocraft, so a stale old LAN forward cannot reach it. Native Windows and WSL NAT/mirrored host configuration still require target-machine verification; tests mock administrator operations and do not change the host firewall.

The host retains its CA across restarts, toggles, IP changes and leaf renewal. Leaves last 90 days and renew when fewer than 30 days remain; CA expiry bounds their lifetime. Address changes renew the leaf with the same CA. Neither case requires pairing or reimporting trust, but changing the address/port requires opening that new origin. The CA lasts ten years. An expired or damaged CA closes LAN access until explicit recovery. **Reset certificate** on the local computer prepares a new identity, clears paired browsers and rotates the code only on success. Download and verify the new CA, remove the old trusted root from each client, import the replacement and pair again. Reset also works with Network access off.

A **full backup includes the CA signing key** and device-token hashes; protect it, preferably with backup encryption. Restoring it restores that trust identity, and successful restore reloads the live TLS context. Failed activation rolls back files and retains the old context. Restoring an older/different CA requires clients to trust that restored CA after fingerprint verification. Workspace exports contain no TLS identity. A failed or interrupted private write never authorizes an automatic replacement root; retained restore staging/rollback files stop a later conflicting restore for explicit recovery.

## Advanced options

Open **Options → Advanced options** to set the local app port, separate Network HTTPS port and provider-specific settings, including startup model checks and connection addresses. Changes take effect after restarting the app.

The startup model check is on by default. The `--port` argument and `PORT` environment variable override the saved port. Environment overrides for model checks and provider addresses take precedence over the corresponding saved settings.

Saving an API connection or advanced provider address checks URL syntax, authority and
port, rejects embedded credentials, query strings and fragments, and rejects literal
link-local addresses and ambiguous numeric hosts. Each save path keeps its existing
HTTP policy: API connections require HTTPS except HTTP on localhost; advanced provider
addresses also accept remote HTTP. HTTP sends the request and its credential without
transport encryption. Choose an endpoint you trust with the supplied credential and data.

Provider requests and generated-output downloads connect directly, ignoring system and environment HTTP proxies. Every connection checks all resolved addresses, refuses the entire DNS answer if any address is blocked, and connects to a checked address without resolving the hostname again. TLS still verifies the original hostname. These checks also apply to addresses from restored settings, edited configuration and environment overrides.

Blocked destinations are IPv4/IPv6 link-local addresses, IPv4-mapped equivalents, unspecified and multicast addresses, the limited broadcast address, and the specific cloud metadata addresses `100.100.100.200` and `fd00:ec2::254`. Ordinary loopback, private-network and other CGNAT endpoints remain available. The two metadata exceptions follow the [Alibaba Cloud](https://www.alibabacloud.com/help/en/ecs/user-guide/view-instance-metadata/) and [AWS](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/instancedata-data-retrieval.html) documentation.

Redirects receive the same destination checks. Requests carrying API credentials, custom headers or a body cannot redirect to another origin (scheme, hostname or effective port). Same-origin API redirects and public cross-origin download redirects work; HTTPS redirects cannot downgrade to HTTP. A provider requiring an authenticated cross-origin redirect must instead be configured with its final trusted API address.

Custom API addresses remain trusted credential destinations: the selected endpoint receives its supplied key. These checks do not restrict trusted paired administrators, block ordinary local services, or prevent a deliberately configured intermediary on an allowed address from forwarding requests elsewhere. This is destination hardening, not a complete isolation boundary for server-side requests.

The [security audit disposition](security-audit.md) records the completed fixes,
remaining resource limitation and outstanding target-device checks.
