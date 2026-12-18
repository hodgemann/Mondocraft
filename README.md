# Mondocraft

One configurable interface for artistic exploration with image, video and 3D models. The same prompt box, reference slots and results history work across different APIs, keeping the tools familiar as the ideas and models change.

![The prompt box, model settings and Generate beside image results found by a history search](docs/screenshots/console.png)

An idea can develop through a series of variations, take a different direction with another model, or begin with something found in earlier work. Prompts, references and results stay together through that process. Each batch keeps its prompt and settings, so an earlier direction remains available to revisit and develop.

Prompt remixing offers a creative spark drawn from the saved catalog. It brings subjects, descriptions and scenes into new combinations, producing a draft to develop, remix again or set aside. Saved prompts become material for further exploration as well as a record of earlier ideas.

## References as creative material

Reference images carry a visual idea into another generation. An image from an earlier batch can become the starting point for a new direction; a video can supply a particular expression, composition or moment.

Dropping a video onto an image reference slot opens a frame picker. Any frame can become a reference for the next generation, not just the first or last, making footage available as source material within the same flow of work.

References can be rearranged as the idea develops. Moving an image also updates its numbered tags in the prompt, keeping the visual references and the wording aligned.

![Dragging the first reference onto the third slot; the other two move up one place](docs/animation/reorder-reference-items.gif)

The [references guide](docs/usage.md#references-and-reopening) covers clipboard pasting, video frames and reopening earlier settings.

## A configurable working environment

The interface is adaptable to the user's needs. Each model can have saved defaults and a preferred order for aspect ratios. Reference slots collapse to leave more space, and colour themes and language are selectable.

![Dragging the 16:9 aspect-ratio button to the first position](docs/animation/reorder-aspect-ratios.gif)

Workspaces keep separate collections of prompts and results for different projects or lines of exploration. Each has its own history, remix rejections, save location and colour theme. Returning to a workspace brings its collection back into view.

The 3D viewer provides space to explore form, materials, lighting and stereo views with generated or local models. Loaded models and edits remain available when the viewer is closed and reopened during the page session.

## Generation and costs

The app provides a bare metal API experience, with no middle-man between the prompt and the selected model. Numbered reference tags are translated into the model’s syntax. The inputs and settings follow the selected model, while the surrounding interface stays consistent.

Generation runs through the selected provider’s API and is billed to the account there. Mondocraft currently supports **184 models from four API providers**: WaveSpeed, Black Forest Labs, fal and Venice. The MCP knows how to add new providers.

The price is visible before generating and is calculated from the selected settings and generation count. When the same model costs less from another provider, the user has a visual notification and a one-click switch loads that version. Hourly checks announce new models and discounts. The [models and providers guide](docs/models.md) explains model selection, reference modes, pricing and balances.

Generated files are saved on the computer running the app. Downloaded outputs keep the provider’s original image and video data; image C2PA metadata is removed, leaving the compressed image data identical. See [Results and history](docs/usage.md#results-and-history) for output handling and resuming a failed download.

## Installation

Download the [Windows x64 installer (1.149.0)](https://github.com/hodgemann/Mondocraft/releases/download/v1.149.0/Mondocraft-1.149.0-windows-x64-setup.exe) or its [SHA-256 checksum](https://github.com/hodgemann/Mondocraft/releases/download/v1.149.0/Mondocraft-1.149.0-windows-x64-setup.exe.sha256).
It bundles the runtime and dependencies. Choose an
installation folder, then open **Mondocraft** from the Start menu. See
[Windows installer](docs/windows-installer.md) for requirements, uninstall support
and the build recipe.

For a source installation, use the [latest source release](https://github.com/hodgemann/Mondocraft/releases/latest).

Install Python 3.10 or newer, then clone the repository or unpack the program folder. From that folder:

Linux, macOS or WSL:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./start.sh
```

Windows PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.\start.ps1
```

Open the address printed by the launcher. In **Options → API keys**, save a key for each provider you use; the rows include **Get a key** links. Set the **Download folder**, then choose a model and write a prompt. Outputs go into `downloads/` in the program folder until another location is chosen.

Video-frame references require ffmpeg. The [setup guide](docs/setup.md) covers dependencies, platform-specific installation, key storage, encryption and access from other devices.

## Further reading

- [Setup and local files](docs/setup.md): installation, keys, encryption and network pairing.
- [Working with saved work](docs/usage.md): remix styles, references, workspaces, backups, languages and the 3D viewer. Includes importing prompts with [mondo-harvest](https://github.com/hodgemann/mondo-harvest).
- [Models and providers](docs/models.md): model selection, inputs, prices and balances.
- [Development and agent integration](docs/development.md): code layout, checks, developer mode and MCP.
- [Changelog](CHANGELOG.md): versions and release history.

## Author and contributors

1. **[hodgemann](https://github.com/hodgemann)** — creator and project lead.
2. **[hellonearthis](https://github.com/hellonearthis)** — early testing and code/security reviews that informed the fixes, including the security updates in 1.124.10.
3. **[sabrinaaquino](https://github.com/sabrinaaquino)** (Sabrina Aquino) — the Venice provider: image generation, editing and video (1.149.0), and the fix that keeps encrypted workspace export and import working on cryptography 51 (1.148.2).
4. **Codex (OpenAI)** — AI development assistant.
5. **Claude (Anthropic)** — AI development assistant.
6. **Qwen Code (Alibaba)** — AI development assistant.
7. **Grok Build (xAI)** — AI development assistant.

## License

Mondocraft is licensed under [Apache License 2.0](LICENSE). Bundled third-party components retain their own licenses and copyright notices.
