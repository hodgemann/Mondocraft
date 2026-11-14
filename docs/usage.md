# Working with saved work

[Back to the README](../README.md)

## Prompt remixing

Search saved prompts from the menu above the prompt box; it shows the matching count as you type. **Remix prompt** drafts a new prompt from saved prompts of the selected image or video type. The draft stays in the box to edit and generate. Remixing runs locally without spending credits or saving the draft.

The **Splice** style joins wording from two saved prompts where they share a phrase. It groups near copies and skips drafts that closely match a saved prompt. More distinct saved prompts give it more combinations; prompts with successful generations are chosen more often.

With spaCy installed ([setup](setup.md)), the style menu also offers remixes that distinguish a prompt’s recurring *frame*—an era, camera angle, medium or “no text” list—from its *ideas*. These styles keep the frame and change ideas:

- **Cast swap** replaces the subject with another prompt’s subject.
- **Crossover** brings another prompt’s subject into the same scene.
- **Restage** moves up to three ideas into another prompt’s scene and style.
- **Mutate** takes descriptive words from another prompt.
- **Kindred** replaces one or two things with related things from other saved prompts. It uses the word vectors in the large English model installed during setup.

The dream styles transform subjects and scenes:

- **Metamorphosis** shows the subject turning into something from another prompt.
- **Chimera** fuses things from two prompts into one hybrid.
- **Fractal** builds the subject from tiny copies of something in another prompt.
- **Portal** opens a place or thing to reveal something from another prompt.
- **Kaleidoscope** replaces up to four ideas, each drawn from a different saved prompt.
- **Fever dream** combines two or three styles in one draft.
- **Surprise me** chooses a style at random, including dream styles.

Hover over a style in the menu for its description. The menu remembers the last selection.

**Remix from this prompt**, below the prompt box, uses the current draft as the starting prompt. The styles change its ideas; Restage moves those ideas into another scene. With fewer than 12 words in the box, Remix uses two saved prompts instead. The starting prompt can be unsaved and can include `@image N` tags, which remain intact.

Remixes preserve contradictions, negative constraints, bracketed weights, titles, hyphenated words and whole emoji. They join lines that continue a phrase and preserve other line breaks and labels such as “Style:”. Each model’s prompt-length limit applies when generating. The grammar-based styles read English prompts.

**Reject remix** excludes the draft’s ideas from later remixes.

## Results and history

Each result batch shows **✕ Remove prompt** beside **↺ Reopen settings** while its prompt is saved; it deletes the
prompt from your saved prompts, and the saved prompts menu offers an undo.

The generation picker shows 1–8 by default; set its maximum in Options. Sequential models use their own image range. The batch header shows the accepted count.
While generations run, the results header shows how many are in progress.
Hover over a prompt above the result thumbnails, or focus it with the keyboard, to read its full text.

Saved prompts with model rejections and no successful generations appear gray. The rate counts
model failures and request validation rejections, excluding connection and file-transfer errors.
The menu shows each prompt's observed success rate and count, or `—` before its first recorded outcome.

Use **Clear failed** above the results to hide failed and rejected generations. Completed results
stay visible, including completed generations in the same batch.

If a request succeeds but downloading its output fails, **Resume** continues the existing provider request
without submitting a new paid generation. Any files already downloaded remain visible and are reused.

Downloaded images keep their original compressed image data, with C2PA content credentials removed so viewers display the full image. Videos are saved unchanged. `python3 tools/strip_c2pa.py FILE…` removes that metadata from older images.

## Workspaces

Options → **Workspace** switches between separate sets of saved prompts. Each workspace has its own saved prompts,
remix rejections, prompt rejection counts and history, so the results, success counts and remixes all come from the
workspace in use. The main workspace keeps its files in the program folder and saves generations into the Download
folder. **New** adds a workspace with its files in `workspaces/<name>/` (git-ignored); its **Prompt folder** can point
at any folder, and a folder that already holds a workspace's files (`prompts.json`, `history.jsonl` and the others)
opens them as they are. Its **Save location** overrides the Download folder; left blank, it saves into the Download
folder. **Remove** takes a workspace off the list and leaves its folder and files on disk. A generation that is
running when you switch finishes into the workspace it started in. A workspace's **Colour theme** (None keeps the
browser's own choice) is applied when you switch to it, and a backup carries it. Prompt encryption covers every workspace.

## Harvesting prompts from old outputs

The separate [mondo-harvest](https://github.com/hodgemann/mondo-harvest) program collects prompts from existing outputs. It scans folders of ComfyUI
outputs and other AI images and videos, then merges the prompts into a workspace’s saved prompts. Source metadata,
including models, LoRAs, negative prompts, settings and seeds, stays with each harvested prompt. Its README covers setup and use.

## Backup and restore

Options → **Back up** saves one zip, `mondocraft-backup-<date>_<time>.zip`, into the Download folder (the program
folder when the Download folder cannot be written). It holds `config.json` (settings and the model menu), the saved
prompts, rejections and history of every workspace, `refurls.json`, `model_updates.json` and everything in
`secrets/`. Generated images and videos are never in it. Before saving, you can set a password: the zip is then
encrypted with AES-256 (the WinZip AES format, which 7-Zip also opens; Windows Explorer's built-in zip support does
not). The zip holds the key files together with the keys they encrypt, so anyone who has an unprotected backup can
read your API keys and encrypted saved prompts. It also includes the TLS identity in
`secrets/tls-identity.pem`: the CA signing key, server key and certificates. Protect a
full backup as you protect the installation's secrets; use the password option when
storing or transferring it. The password is optional and is not supplied automatically.

**Restore** opens a backup zip in the browser's file dialog and asks for its password when it has one. The whole zip
is checked before any file changes; the current files are set aside while the new ones go in and are put back if
anything fails. Files the backup did not have (for example a key saved after it was made) are removed, so the
restored set matches the backup. A workspace whose folder cannot be made on this computer is restored into
`workspaces/<id>/`. Restoring on another computer brings the API keys along, since their key files are in the zip;
any saved key that cannot be read there is named, to be entered again.

Restoring a full backup restores its TLS signing identity and paired-device records.
Clients need to trust the restored CA after checking its fingerprint if it differs from
their current CA; see [network setup](setup.md#other-devices-on-your-network).
Workspace exports omit provider secrets, encryption keys and TLS identity. Their saved
prompts and history are exported as plain text even when prompt encryption is on;
protect that content when sharing an export.

Trusted paired browsers can make and restore full backups, as well as change settings,
credentials and workspaces. Only pair users and devices you trust with that access.
Archive uploads and unpacked files stream into private temporary files. One restore
or workspace import runs at a time; a concurrent request is refused before its upload
is read, and can be retried after the operation finishes. Temporary files are removed
after success or failure. Generated outputs stream byte for byte without decoding.
The existing ZIP and AES-256 formats are unchanged. Staging requires temporary disk
space for the upload and unpacked files; workspace rollback also copies the
destination's original text files to temporary disk.

Versions 1.124.5–1.124.6 remove the archive upload, unpacked-size, text,
entry-count and ZIP-directory cutoffs. Archives are never truncated and outputs are
never silently omitted. ZIP64 archives are supported. ZIP indexes, catalog/history
merge records and restore journals live in a private temporary SQLite database;
JSON catalogs and history are processed one record at a time. Encrypted workspace
text keeps the existing Fernet format and also streams through private files.
Repeated workspace reloads coalesce their remix warm-ups into one worker.

Archive working memory follows I/O chunks and the current JSON/history record,
rather than the total archive or catalog size. The normal active workspace and its
remix corpus still use application memory. Temporary disk space must accommodate the
archive, extracted files, indexes and rollback copies; filesystem errors stop the
operation and retain rollback behavior. Complete validation finishes before
workspace files are changed, and temporary files are removed after the operation.

## API connections

Provider credentials and custom API addresses are managed in Options. A custom endpoint
receives the credential and request data supplied to that connection. Trusted paired
browsers can change these connections. Use an address you trust with those secrets.
The save-time URL checks and runtime DNS, redirect and destination restrictions are
described in [Advanced options](setup.md#advanced-options), including supported local
services and direct connections without system or environment proxies.

## References and reopening

- **Ctrl+V** (**Cmd+V** on macOS) pastes supported clipboard images, including screenshots, into the next free reference slots. In a text field, clipboard text takes precedence over images.
- Click **⧉ Ref** on a result or dragging that image onto a reference slot uses its hosted image while the provider URL is available. After expiry, generation uploads the local copy. **⎘ Copy** copies the prompt.
- Drag a paused result video onto an image reference slot to use the visible frame. Drag it onto a model's
  **reference videos** input to add its hosted video URL. Drag a video file from your file manager onto an image
  reference slot to open a frame picker; scrub to the frame you want, step one frame back or forward with the
  buttons beside the timeline (or the `,` and `.` keys), and click **Use this frame**. The frame is saved as a
  PNG at the video’s own resolution. **⧉ Frame** on a paused result also adds its visible frame to a reference slot.
- Drag a filled reference slot onto another slot (its thumbnail or URL box) to change the order: the image takes
  that place and the slots between shift over. The prompt's `@image N` tags are renumbered to follow their images.
- **↺ Reopen settings** on a batch reloads its prompt, model, aspect, resolution, options, seed, count and
  references into the panel for another generation.
- **Save as this model's defaults**, below **Generate**, saves the selected model's current settings (everything
  but the prompt and reference images) as the settings it opens with. **Use built-in defaults** removes them.

## Languages

The interface comes in 57 languages. Open **Options → Language** to choose one. **Automatic** matches
your browser's languages and falls back to English (US). The language also sets the format of numbers, dates and
prices. Provider messages stay in the language returned by the provider. Right-to-left languages (Arabic, Hebrew, Persian,
Urdu) lay out the page right to left. The text for each language is in `locales/<code>.json`.

| Language | Name in the language | Code |
|---|---|---|
| Afrikaans | Afrikaans | `af` |
| Amharic | አማርኛ | `am` |
| Arabic | العربية | `ar` |
| Bengali | বাংলা | `bn` |
| Chinese (Simplified) | 中文（简体） | `zh-Hans` |
| Chinese (Traditional) | 中文（繁體） | `zh-Hant` |
| Czech | Čeština | `cs` |
| Danish | Dansk | `da` |
| Dutch | Nederlands | `nl` |
| English (UK) | English (UK) | `en-GB` |
| English (US) | English (US) | `en-US` |
| Filipino | Filipino | `fil` |
| Finnish | Suomi | `fi` |
| French | Français | `fr` |
| German | Deutsch | `de` |
| Greek | Ελληνικά | `el` |
| Hausa | Hausa | `ha` |
| Hebrew | עברית | `he` |
| Hindi | हिन्दी | `hi` |
| Hungarian | Magyar | `hu` |
| Igbo | Igbo | `ig` |
| Indonesian | Bahasa Indonesia | `id` |
| Italian | Italiano | `it` |
| Japanese | 日本語 | `ja` |
| Kinyarwanda | Ikinyarwanda | `rw` |
| Korean | 한국어 | `ko` |
| Lingala | Lingála | `ln` |
| Malagasy | Malagasy | `mg` |
| Malay | Bahasa Melayu | `ms` |
| Māori | Te Reo Māori | `mi` |
| Norwegian Bokmål | Norsk bokmål | `nb` |
| Oromo | Afaan Oromoo | `om` |
| Persian | فارسی | `fa` |
| Polish | Polski | `pl` |
| Portuguese (Brazil) | Português (Brasil) | `pt-BR` |
| Portuguese (Portugal) | Português (Portugal) | `pt-PT` |
| Romanian | Română | `ro` |
| Russian | Русский | `ru` |
| Shona | chiShona | `sn` |
| Somali | Soomaali | `so` |
| Southern Sotho | Sesotho | `st` |
| Spanish | Español | `es` |
| Swahili | Kiswahili | `sw` |
| Swedish | Svenska | `sv` |
| Tamil | தமிழ் | `ta` |
| Thai | ไทย | `th` |
| Tigrinya | ትግርኛ | `ti` |
| Tswana | Setswana | `tn` |
| Turkish | Türkçe | `tr` |
| Twi (Akan) | Twi | `ak` |
| Ukrainian | Українська | `uk` |
| Urdu | اردو | `ur` |
| Vietnamese | Tiếng Việt | `vi` |
| Wolof | Wolof | `wo` |
| Xhosa | isiXhosa | `xh` |
| Yoruba | Èdè Yorùbá | `yo` |
| Zulu | isiZulu | `zu` |

## 3D viewer and editor

Click **3D viewer** in the results bar to open Stereo Bench. Choose or drop local GLB, glTF, FBX or OBJ files together with their materials,
binary files and textures. It includes object transforms, material and map adjustments, texture painting with
PNG export, decals and baking, lighting, shadows, animation playback, side-by-side stereo and red/cyan stereo.
**Close** returns to Mondocraft; reopening keeps the loaded models and edits for this page session. Rendering
pauses while closed or in a background tab. Refreshing the page clears loaded models and painting. **Save** and
**Load** exchange setup JSON files containing settings, without model files, textures or painted maps; export
painted maps separately. Original model files and generated outputs stay unchanged. The renderer and editor libraries are bundled; Draco and KTX2 compressed
assets fetch their decoders from Google's and jsDelivr's CDNs. The editor requires WebGL 2.
