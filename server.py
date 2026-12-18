#!/usr/bin/env python3
"""mondocraft — a small dark-theme browser GUI for WaveSpeed image and video models.

Run:  python3 server.py [--port 8765]     then open http://127.0.0.1:8765
Needs: Python 3.10+ and the `cryptography` package (requirements.txt) for the encrypted API keys.
Everything else is the standard library.
"""
from __future__ import annotations

import argparse
import base64
import difflib
import functools
import hashlib
import io
import json
import math
import mimetypes
import os
import random
import re
import ipaddress
import statistics
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter, deque
from collections.abc import Iterable
from contextlib import ExitStack, contextmanager
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse, unquote

from c2pa_strip import strip_c2pa
import prompt_nlp
import prompt_remix
import ref_tags
import dev_notes
import video_frame
import private_files
import outbound_http
from outbound_http import validate_api_url
import network_boundary
import lan_tls
import backup
import archive_stream
import providers
from providers import wavespeed as provider

mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("video/quicktime", ".mov")
mimetypes.add_type("video/webm", ".webm")
mimetypes.add_type('model/gltf-binary', '.glb')
mimetypes.add_type('model/gltf+json', '.gltf')
# Pinned so the Windows registry cannot change them: answers carry nosniff, so the type must be right.
for _mime, _ext in (("image/png", ".png"), ("image/jpeg", ".jpg"), ("image/jpeg", ".jpeg"), ("image/webp", ".webp"),
                    ("image/avif", ".avif"), ("image/gif", ".gif"), ("image/svg+xml", ".svg"), ("model/obj", ".obj"),
                    ("model/stl", ".stl")):
    mimetypes.add_type(_mime, _ext)
MODEL_EXT = {'.glb', '.gltf', '.obj', '.fbx', '.stl'}
RESOURCES = Path(__file__).resolve().parent
APP = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else RESOURCES
STARTUP_ID = uuid.uuid4().hex


def app_version() -> str:
    """Mondocraft's version from the VERSION file (CHANGELOG.md lists every version)."""
    try:
        return (RESOURCES / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def page_html() -> bytes:
    """index.html with the version written into its label in the lower left of the creation panel."""
    page = (RESOURCES / "index.html").read_text(encoding="utf-8")
    version = app_version()
    label = (f'<small id="version" class="offline-ok" data-tooltip="Mondocraft version">'
             f'<a href="https://github.com/hodgemann/Mondocraft" target="_blank" '
             f'rel="noopener noreferrer">Mondocraft v{version}</a></small>') if version else '<small id="version" class="offline-ok"></small>'
    page = page.replace('<script src="/themes.js"></script>',
                        f'<script src="/themes.js" data-startup="{STARTUP_ID}"></script>', 1)
    return page.replace('<small id="version" class="offline-ok"></small>', label, 1).encode("utf-8")
CONFIG = APP / "config.json"
HISTORY = APP / "history.jsonl"
PROMPTS = APP / "prompts.json"   # the one master prompt file
TODO = APP / "TODO.md"   # developer mode notes are added here
PROMPT_REJECTIONS = APP / "prompt_rejections.json"  # rejection counts; keys are hashes, not prompt text
REMIX_REJECTIONS = APP / "remix_rejections.json"   # remix drafts the user rejected, per kind; never suggested again
REFURLS = APP / provider.REFURLS_FILE  # hosted URLs we know for images
MODEL_UPDATES_FILE = APP / "model_updates.json"
VIDEO_EXT = (".mp4", ".mov", ".webm")
AUDIO_EXT = (".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac")
PROMPT_KINDS = ("image", "video", "3d", "audio")

# Every provider in CATALOG_PROVIDERS contributes its models; each model carries its provider's KEY_NAME and
# requests for it go to that provider. Overrides never mutate a built-in catalog.
BASE = provider.BASE
MAX_PARALLEL = provider.MAX_PARALLEL
POLL_SECONDS = provider.POLL_SECONDS
JOB_TIMEOUT = provider.JOB_TIMEOUT
VIDEO_TIMEOUT = provider.VIDEO_TIMEOUT
# The provider list comes from the modules in providers/ (WaveSpeed first): a new module needs no edit here.
CATALOG_PROVIDERS = tuple(providers.discover(first=provider))
PROVIDERS = {mod.KEY_NAME: mod for mod in CATALOG_PROVIDERS}
# Balances reported in credits; Options holds each one's dollars-per-credit rate.
CREDIT_PROVIDERS = tuple(mod for mod in CATALOG_PROVIDERS if getattr(mod, "BALANCE_UNIT", "usd") == "credits")


def provider_catalog(mod) -> dict:
    """The model list for one provider: its own catalog plus its own override file, and nothing from any other
    provider. Spicy models exist only in the catalogs that define them (today, WaveSpeed's)."""
    models = deepcopy(mod.MODELS)
    override = APP / mod.MODEL_OVERRIDES_FILE
    if override.exists():
        try:
            for k, v in json.loads(override.read_text()).items():
                models.setdefault(k, {}).update(v)
        except Exception as e:  # a broken override must not stop the app
            print(f"{override.name} ignored:", e, file=sys.stderr)
    return models


def use_catalog(*mods) -> None:
    """Make these providers' catalogs, merged, the model list the app serves: picker, Options, prices and default
    menu. Each model is tagged with its provider's KEY_NAME."""
    global MODELS, PRICES, DEFAULT_DISCOUNTS, DEFAULT_VISIBLE_MODELS, NSFW_GROUP
    MODELS, DEFAULT_DISCOUNTS, NSFW_GROUP = {}, {}, None
    for mod in mods:
        catalog = provider_catalog(mod)
        for m in catalog.values():
            m.setdefault("provider", getattr(mod, "KEY_NAME", "other"))
        MODELS.update(catalog)
        DEFAULT_DISCOUNTS.update(mod.DEFAULT_DISCOUNTS)
        # Models that allow NSFW output (nsfw=True) get their own menu group, named the provider's way
        # (WaveSpeed: "Spicy"). A catalog without such models has no group.
        if NSFW_GROUP is None and any(m.get("nsfw") for m in catalog.values()):
            NSFW_GROUP = getattr(mod, "NSFW_GROUP", "NSFW")
    PRICES = {k: m["price"] for k, m in MODELS.items() if "price" in m}
    DEFAULT_VISIBLE_MODELS = tuple(k for k, m in MODELS.items() if m.get("default_visible", not m.get("remote_price")))


use_catalog(*CATALOG_PROVIDERS)


def model_provider(model) :
    """The provider module that serves a model (a model id or a model dict)."""
    m = MODELS.get(model, {}) if isinstance(model, str) else model
    return PROVIDERS.get(m.get("provider"), provider)


def provider_access(mod) -> tuple[str, str]:
    """(API address, API key) for a provider. WaveSpeed uses its own unlocked key; the others use the saved
    API entry in Options whose address is on one of their hosts."""
    if mod is provider:
        return BASE, get_key()
    entry = provider_connection(mod)
    if not entry:
        raise RuntimeError(f"No API key for {mod.DISPLAY_NAME}: open Options and paste it under API keys.")
    return entry["base_url"], entry["key"]


def provider_connection(mod) -> dict | None:
    """The saved API entry whose address is on one of this provider's hosts."""
    return next((e for e in _api_connections() if urlparse(e["base_url"]).hostname in mod.API_HOSTS), None)


def family_prices(models: dict | None = None, discounts: dict | None = None) -> dict[str, list[tuple[float, str]]]:
    """Each family that more than one provider serves: its members as (default-settings price, model id), cheapest
    first."""
    models = MODELS if models is None else models
    discounts = get_discounts() if discounts is None else discounts
    families: dict[str, list[tuple[float, str]]] = {}
    for k, m in models.items():
        if not m.get("family"):
            continue
        price = default_price(k, m, discounts)
        if price is not None:
            families.setdefault(m["family"], []).append((price, k))
    return {f: sorted(members) for f, members in families.items()
            if len({models[k].get("provider") for _, k in members}) > 1}


def money_bag_models(models: dict | None = None, discounts: dict | None = None) -> list[str]:
    """Models that share a family with a model from another provider and cost less than every other member at
    default settings. A tie earns no bag."""
    return [members[0][1] for members in family_prices(models, discounts).values() if members[0][0] < members[1][0]]


def cheaper_versions(models: dict | None = None, discounts: dict | None = None) -> dict[str, dict]:
    """For each model that another provider serves for less, the cheapest such version at default settings:
    {model id: {"model": cheaper model id, "price": its price, "current_price": this model's price}} in US dollars."""
    models = MODELS if models is None else models
    out = {}
    for members in family_prices(models, discounts).values():
        for price, k in members:
            cheaper = next(((p, c) for p, c in members
                            if p < price and models[c].get("provider") != models[k].get("provider")), None)
            if cheaper:
                out[k] = {"model": cheaper[1], "price": round(cheaper[0], 6), "current_price": round(price, 6)}
    return out


def default_price(model_id: str, m: dict, discounts: dict) -> float | None:
    """US dollars for one generation at the model's default settings, without reference images, after the
    provider's current discount."""
    mod = model_provider(m)
    if hasattr(mod, "unit_price"):
        p = dict(model=model_id, aspect=m.get("default_aspect"), resolution=m.get("default_resolution"),
                 options={o["key"]: o["default"] for o in m.get("options", [])})
        return mod.unit_price(m, p, 0)
    if "base_price" in m:  # WaveSpeed's list price at default settings, from its model list
        return m["base_price"] * (1 - float(discounts.get(model_id, 0)) / 100)
    return None


# --------------------------------------------------------------------------
# Config + encrypted API key
# --------------------------------------------------------------------------
_lock = threading.RLock()
_session_key: str | None = None  # decrypted key, memory only


def get_discounts() -> dict:
    return {**DEFAULT_DISCOUNTS, **load_config().get("discounts", {})}


DEFAULT_MAX_GENERATIONS = 8


def max_generations() -> int:
    """Size of the generation picker; older config files default to eight."""
    value = load_config().get("max_generations", DEFAULT_MAX_GENERATIONS)
    return value if type(value) is int and value >= 1 else DEFAULT_MAX_GENERATIONS


# Display currency. Providers bill in US dollars; the page converts their USD prices and balances
# with the European Central Bank's daily reference rates, read from Frankfurter (free, no key).
CURRENCIES = {
    "USD": "US dollar", "EUR": "Euro", "GBP": "British pound", "NZD": "New Zealand dollar",
    "AUD": "Australian dollar", "CAD": "Canadian dollar", "CNY": "Chinese yuan", "JPY": "Japanese yen",
    "CHF": "Swiss franc", "HKD": "Hong Kong dollar", "SGD": "Singapore dollar", "KRW": "South Korean won",
    "INR": "Indian rupee", "SEK": "Swedish krona", "NOK": "Norwegian krone", "DKK": "Danish krone",
    "PLN": "Polish złoty", "MXN": "Mexican peso", "BRL": "Brazilian real", "ZAR": "South African rand",
}
AUTO_CURRENCY = "auto"  # the page picks the currency of the browser's language region
DEFAULT_CURRENCY = AUTO_CURRENCY
RATES_URL = "https://api.frankfurter.dev/v1/latest?base=USD&symbols=" + ",".join(c for c in CURRENCIES if c != "USD")
RATES_MAX_AGE = 12 * 3600  # seconds; the ECB publishes once each working day
_rates_lock = threading.Lock()


def refresh_rates(force: bool = False) -> None:
    """Read today's USD exchange rates into config.json. Keeps the saved rates when the read fails."""
    with _rates_lock:
        saved = load_config().get("exchange_rates") or {}
        if not force and time.time() - saved.get("fetched", 0) < RATES_MAX_AGE:
            return
        try:
            with urllib.request.urlopen(urllib.request.Request(RATES_URL, headers={"User-Agent": "mondocraft/1.0"}),
                                        timeout=15) as r:
                data = json.load(r)
            rates = {k: float(v) for k, v in data["rates"].items() if k in CURRENCIES and float(v) > 0}
            date = str(data["date"])
        except Exception as e:
            print(f"Exchange rates unavailable: {e}")
            return
        with _lock:
            cfg = load_config()
            cfg["exchange_rates"] = {"date": date, "fetched": time.time(), "rates": rates}
            save_config(cfg)


def _rates_loop() -> None:
    while True:
        refresh_rates()
        time.sleep(3600)


def currency_state(cfg: dict | None = None) -> dict:
    """The saved currency choice (a code or "auto") with the saved USD rates and their date."""
    cfg = cfg or load_config()
    choice = cfg.get("currency")
    saved = cfg.get("exchange_rates") or {}
    return {"choice": choice if choice in CURRENCIES or choice == AUTO_CURRENCY else DEFAULT_CURRENCY,
            "rates": {**(saved.get("rates") or {}), "USD": 1.0}, "date": saved.get("date"),
            "choices": [{"code": c, "name": n} for c, n in CURRENCIES.items()]}


# Page language. The page is written in US English; each other language is a file locales/<code>.json mapping
# the English text to its translation, with "_meta": {"name": its own name, "english": its English name, "dir": "ltr"/"rtl"}.
LOCALES = RESOURCES / "locales"
AUTO_LANGUAGE = "auto"  # the page picks the language closest to the browser's languages
SOURCE_LANGUAGE = {"code": "en-US", "name": "English (US)", "english": "English (US)", "dir": "ltr"}
LANGUAGE_CODE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
_languages_cache: dict = {}


def languages() -> list[dict]:
    """The languages the page can show: US English, then every locales/*.json, read once per change to the folder."""
    files = sorted(LOCALES.glob("*.json")) if LOCALES.is_dir() else []
    stamp = tuple((f.name, f.stat().st_mtime_ns) for f in files)
    if _languages_cache.get("stamp") != stamp:
        found = [SOURCE_LANGUAGE]
        for f in files:
            if not LANGUAGE_CODE.match(f.stem):
                continue
            try:
                meta = json.loads(f.read_text(encoding="utf-8")).get("_meta") or {}
            except (OSError, ValueError) as e:
                print(f"Language file {f.name} skipped: {e}")
                continue
            found.append({"code": f.stem, "name": str(meta.get("name") or f.stem),
                          "english": str(meta.get("english") or f.stem), "dir": "rtl" if meta.get("dir") == "rtl" else "ltr"})
        _languages_cache.update(stamp=stamp, list=found)
    return _languages_cache["list"]


def language_state(cfg: dict | None = None) -> dict:
    """The saved language choice (a code or "auto") and the languages to choose from."""
    cfg = cfg or load_config()
    choices = languages()
    choice = cfg.get("language")
    return {"choice": choice if choice == AUTO_LANGUAGE or any(c["code"] == choice for c in choices) else AUTO_LANGUAGE,
            "choices": choices}


def visible_models() -> list[str]:
    saved = load_config().get("visible_models")
    if not isinstance(saved, list):
        return list(DEFAULT_VISIBLE_MODELS)
    shown = [k for k in saved if isinstance(k, str) and k in MODELS]
    return shown or list(DEFAULT_VISIBLE_MODELS)


# The panel settings a user saved as a model's defaults: everything but the prompt and reference images.
MODEL_DEFAULT_FIELDS = {"ref_mode": str, "aspect": str, "aspect_order": list, "resolution": str, "format": str, "duration": (int, float, str),
                        "count": (int, str), "negative": str, "seed": (int, str), "options": dict, "api_inputs": dict}


def model_defaults() -> dict:
    saved = load_config().get("model_defaults")
    return {k: v for k, v in saved.items() if k in MODELS and isinstance(v, dict)} if isinstance(saved, dict) else {}


def set_model_defaults(model: str, values: dict | None) -> dict:
    """Save (or, with values None, remove) a model's saved defaults; returns them all."""
    if type(model) is not str or model not in MODELS:
        raise ValueError("Unknown model.")
    if values is not None:
        if not isinstance(values, dict) or set(values) - set(MODEL_DEFAULT_FIELDS):
            raise ValueError("Unknown model setting.")
        for key, value in values.items():
            if value is not None and (type(value) is bool or not isinstance(value, MODEL_DEFAULT_FIELDS[key])):
                raise ValueError(f"Bad value for {key}.")
        if not all(type(a) is str for a in values.get("aspect_order") or []):
            raise ValueError("Bad value for aspect_order.")
        if len(json.dumps(values)) > 20_000:
            raise ValueError("Those settings are too large to save.")
    with _lock:
        cfg = load_config()
        saved = {k: v for k, v in (cfg.get("model_defaults") or {}).items() if k in MODELS}
        if values is None:
            saved.pop(model, None)
        else:
            saved[model] = values
        cfg["model_defaults"] = saved
        save_config(cfg)
    return model_defaults()


def model_max_generations(model: dict) -> int:
    return model.get("max_count", 15) if model.get("sequential") else max_generations()


def checked_count(model: dict, count) -> int:
    try:
        n = int(count)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Generations must be a whole number.") from None
    if isinstance(count, bool) or str(count).strip() != str(n):
        raise ValueError("Generations must be a whole number.")
    if n < 1:
        raise ValueError("Generations must be at least 1.")
    if model.get("sequential") and n > model["max_count"]:
        raise ValueError(f"{model['label']} accepts at most {model['max_count']} images in one request.")
    return n


def load_config() -> dict:
    cfg = {"download_dir": str(APP / "downloads"), "listen_port": 8765, "lan_https_port": 9443,
           "provider_options": {name: {key: spec["default"] for key, spec in mod.ADVANCED_OPTIONS.items()}
                                for name, mod in PROVIDERS.items()}}
    try:
        saved = json.loads(CONFIG.read_text())
        cfg.update({key: value for key, value in saved.items() if key != "provider_options"})
        for name, values in saved.get("provider_options", {}).items():
            if name in cfg["provider_options"] and isinstance(values, dict):
                cfg["provider_options"][name].update(values)
    except FileNotFoundError:
        pass
    return cfg


def add_dev_note(body: dict) -> dict:
    """Developer mode: add the page's note about one element to TODO.md, with the code lines that serve it."""
    note, target, page = body.get("note"), body.get("target"), body.get("page")
    if not isinstance(note, str) or not note.strip():
        raise ValueError("Write a note first.")
    if not isinstance(target, dict) or not isinstance(page, dict):
        raise ValueError("The note has no element.")
    page = {str(k): v for k, v in page.items() if isinstance(v, (str, int, float))}
    refs = dev_notes.code_refs(target, [RESOURCES / "index.html", RESOURCES / "ui_core.js"], RESOURCES)
    line = dev_notes.note_line(note, target, page, refs)
    with _lock:
        dev_notes.append_todo(TODO, line)
    return {"line": line}


def log_page_error(body: dict) -> None:
    """Developer mode: write a JavaScript error from the page into the program's log (mondocraft.log)."""
    where = ":".join(str(body.get(k)) for k in ("source", "line", "column") if body.get(k) not in (None, ""))
    text = dev_notes.one_line(body.get("message"), 500)
    stack = "\n    ".join(str(body.get("stack") or "").splitlines()[:8])
    print(f"[page error] {text}" + (f" at {where}" if where else "") + (f"\n    {stack}" if stack else ""), flush=True)


def advanced_state(cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    return {"listen_port": cfg["listen_port"], "lan_https_port": cfg["lan_https_port"],
            "providers": {name: {"label": mod.DISPLAY_NAME, "options": mod.ADVANCED_OPTIONS,
                                 "values": cfg["provider_options"][name]}
                          for name, mod in PROVIDERS.items()}}


def save_config(cfg: dict) -> None:
    with _lock:
        tmp = CONFIG.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2))
        os.chmod(tmp, 0o600)
        tmp.replace(CONFIG)


# --------------------------------------------------------------------------
# Workspaces (Options → Workspace): separate sets of saved prompts, each with its own remix rejections, prompt
# rejection counts, history (results and success counts) and save location. The main workspace keeps the files in
# the program folder and saves into the Download folder. Every other one keeps its files in its own folder
# (default: workspaces/<name>) and saves into its save location, or the Download folder when that is blank.
# config.json holds {"workspace": active id, "workspaces": [{id, name, folder, save_dir, theme}], "main_workspace_name",
# "main_workspace_theme"}. A workspace's theme is the colour theme the page applies when switching to it ("" = none);
# being in config.json, it travels with the rest of the workspace's information in a backup and its restore.
# Paths inside the program folder are stored relative to it, so the program folder can move.
# --------------------------------------------------------------------------
WORKSPACES_DIR = APP / "workspaces"
MAIN_WORKSPACE = "main"
WORKSPACE_FILES = {"prompts": "prompts.json", "remix_rejections": "remix_rejections.json",
                   "prompt_rejections": "prompt_rejections.json", "history": "history.jsonl"}
ACTIVE_WORKSPACE = MAIN_WORKSPACE
# MONDOCRAFT_DATA_FOLDER, read once at startup by apply_data_folder_env() from main() and the MCP entry, stands in
# for the main workspace's private files. A throwaway process (tools/ui_check.js, the MCP stdio smoke test) then never
# reads or writes the user's prompts, rejections or history, and /api/state stays small however large the user's own
# history grows. A workspace with a folder of its own keeps that folder's files: the override only stands in for the
# program folder's.
DATA_FOLDER: Path | None = None


@functools.lru_cache(maxsize=1)
def theme_choices() -> tuple[str, ...]:
    """The colour theme ids themes.js offers."""
    m = re.search(r"const choices = \[([^\]]*)\]", (Path(__file__).resolve().parent / "themes.js").read_text(encoding="utf-8"))
    return tuple(re.findall(r"'([a-z0-9-]+)'", m.group(1))) if m else ()


def _ws_theme(value) -> str:
    """A stored workspace theme: a theme themes.js offers, else "" (none)."""
    return value if isinstance(value, str) and value in theme_choices() else ""


def _ws_path(text: str) -> Path:
    """A stored workspace path as an absolute path; relative paths are inside the program folder."""
    p = Path(text).expanduser()
    return p if p.is_absolute() else APP / p


def _ws_store(p: Path) -> str:
    p = Path(os.path.abspath(p))
    try:
        return p.relative_to(APP).as_posix()
    except ValueError:
        return str(p)


def workspaces(cfg: dict | None = None) -> list[dict]:
    """Every workspace, the main one first: {id, name, folder (absolute), save_dir (absolute or ""), theme (a colour
    theme id or ""), main}."""
    cfg = cfg or load_config()
    out = [dict(id=MAIN_WORKSPACE, name=cfg.get("main_workspace_name") or "Main", folder=str(APP), save_dir="",
                theme=_ws_theme(cfg.get("main_workspace_theme")), main=True)]
    for w in cfg.get("workspaces") or []:
        if isinstance(w, dict) and isinstance(w.get("id"), str) and w["id"] != MAIN_WORKSPACE and w.get("folder"):
            out.append(dict(id=w["id"], name=str(w.get("name") or w["id"]), folder=str(_ws_path(w["folder"])),
                            save_dir=str(_ws_path(w["save_dir"])) if w.get("save_dir") else "",
                            theme=_ws_theme(w.get("theme")), main=False))
    return out


def active_workspace(cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    spaces = workspaces(cfg)
    return next((w for w in spaces if w["id"] == cfg.get("workspace")), spaces[0])


def workspace_paths(ws: dict) -> dict[str, Path]:
    folder = APP if ws["main"] else Path(ws["folder"])
    return {key: folder / name for key, name in WORKSPACE_FILES.items()}


def workspace_save_dir(ws: dict, cfg: dict | None = None) -> str:
    """Where the workspace's generations are saved: its save location, else the Download folder."""
    return ws["save_dir"] or (cfg or load_config())["download_dir"]


# --------------------------------------------------------------------------
# Portable history paths. history.jsonl names its files relative to a named root, written with "/":
# "{save}/harbor.png" (the workspace's save location), "{downloads}/…" (the Download folder), "{workspace}/…" (the
# workspace folder, where imported outputs go) or "{app}/…" (the program folder). On reading, each resolves against
# this computer's folders, so a workspace copied to another computer or system finds its files there. An entry
# also keeps the folders it was written with ("roots"), so outputs stay found after the save location changes.
# Older absolute entries are read as they are; one whose root does not exist here (another computer's drive or
# home folder) is matched against the local roots on read, without rewriting the file.
# --------------------------------------------------------------------------
HISTORY_ROOTS = ("save", "downloads", "app", "workspace")
_ROOTED = re.compile(r"^\{(" + "|".join(HISTORY_ROOTS) + r")\}/(.+)$", re.S)
_PROSE_KEYS = frozenset({"prompt", "negative_prompt", "text"})   # prompt text is never a path


def history_roots(ws: dict, cfg: dict | None = None) -> dict[str, Path]:
    """The workspace's named roots on this computer, in order of preference when two are the same folder."""
    cfg = cfg or load_config()
    download = cfg.get("download_dir") or str(APP / "downloads")
    return {"save": Path(os.path.abspath(Path(ws.get("save_dir") or download).expanduser())),
            "downloads": Path(os.path.abspath(Path(download).expanduser())),
            "app": APP, "workspace": Path(os.path.abspath(APP if ws["main"] else Path(ws["folder"])))}


def _history_file_roots(path: Path | None = None) -> dict[str, Path]:
    """The roots of the workspace whose history file is `path` (default: the active workspace's)."""
    cfg = load_config()
    path = path or HISTORY
    for ws, paths in zip(workspaces(cfg), all_workspace_paths()):
        if paths["history"] == path:
            return history_roots(ws, cfg)
    return history_roots(active_workspace(cfg), cfg)


def _walk_paths(value, fn, key=None):
    """`value` with `fn` applied to every string (a "file:" prefix kept), at any depth, except prompt text."""
    if isinstance(value, str):
        if key in _PROSE_KEYS:
            return value
        prefix, rest = ("file:", value[5:]) if value.startswith("file:") else ("", value)
        new = fn(rest)
        return value if new is None else prefix + new
    if isinstance(value, dict):
        return {k: _walk_paths(v, fn, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_walk_paths(v, fn, key) for v in value]
    return value


def _rooted(path: str, roots: dict[str, Path]) -> tuple[str, str] | None:
    """(root name, "/"-relative path) of a local absolute path inside one of the roots (the deepest one wins)."""
    if not _ABS_PATH.match(path):
        return None
    p, best = Path(os.path.abspath(path)), None
    for name, root in roots.items():
        try:
            rel = p.relative_to(root)
        except ValueError:
            continue
        if rel.parts and (best is None or len(root.parts) > len(roots[best[0]].parts)):
            best = (name, rel.as_posix())
    return best


def stored_history_entry(entry: dict, roots: dict[str, Path]) -> dict:
    """The entry as history.jsonl keeps it: local paths inside a root written "{root}/rel", plus the folders used."""
    used: dict[str, str] = {}

    def store(s):
        hit = _rooted(s, roots)
        if hit is None:
            return None
        used[hit[0]] = str(roots[hit[0]])
        return f"{{{hit[0]}}}/{hit[1]}"
    out = _walk_paths({k: v for k, v in entry.items() if k != "roots"}, store)
    if used:
        out["roots"] = used
    return out


@functools.lru_cache(maxsize=64)
def _root_missing(head: str) -> bool:
    return not os.path.exists(head)


def _foreign_root(path: str) -> bool:
    """True when an absolute path's root cannot be on this computer: a Windows drive or share on Linux/macOS, a
    "/" path on Windows, a drive this computer lacks, or a /home/<name> (any first two folders) that does not exist."""
    windows = re.match(r"^(?:[A-Za-z]:[\\/]|\\\\)", path)
    if os.name == "nt":
        return not windows or (path[1] == ":" and _root_missing(path[:3]))
    if windows:
        return True
    return _root_missing("/".join(path.split("/")[:3]) or "/")


def _found_here(path: str, roots: dict[str, Path]) -> str | None:
    """A foreign absolute path's file under one of the local roots: the longest matching tail of its folders."""
    parts = [p for p in re.split(r"[\\/]", path) if p and not p.endswith(":")]
    for n in range(len(parts) - 1, 0, -1):
        for root in roots.values():
            cand = root.joinpath(*parts[-n:])
            if cand.is_file():
                return str(cand)
    return None


def local_history_entry(entry: dict, roots: dict[str, Path]) -> dict:
    """The entry with every path resolved on this computer (absolute, as the program uses them)."""
    recorded = entry.get("roots") if isinstance(entry.get("roots"), dict) else {}
    others = list(roots.values())

    def local(s):
        m = _ROOTED.match(s)
        if m:
            rel = [p for p in m.group(2).split("/") if p not in ("", ".", "..")]
            first = roots[m.group(1)].joinpath(*rel)
            cands = [first]
            if isinstance(recorded.get(m.group(1)), str) and _ABS_PATH.match(recorded[m.group(1)]) \
                    and not _foreign_root(recorded[m.group(1)]):
                cands.append(Path(recorded[m.group(1)]).joinpath(*rel))
            cands += [r.joinpath(*rel) for r in others]
            return str(next((c for c in cands if c.exists()), first))
        if s.startswith(WORKSPACE_ZIP_DOWNLOADS + "/") and _ZIP_OUTPUT_NAME.match(s[len(WORKSPACE_ZIP_DOWNLOADS) + 1:]):
            name = s[len(WORKSPACE_ZIP_DOWNLOADS) + 1:]   # left by an earlier import without its outputs
            cands = [roots["workspace"] / WORKSPACE_ZIP_DOWNLOADS / name, roots["save"] / name, roots["downloads"] / name]
            return next((str(c) for c in cands if c.is_file()), None)
        if _ABS_PATH.match(s) and _foreign_root(s):
            return _found_here(s, roots)
        return None
    return _walk_paths({k: v for k, v in entry.items() if k != "roots"}, local)


def iter_history_entries(path: Path | None = None, strict: bool = False):
    """A history file's entries (default: the active workspace's) with their paths resolved on this computer."""
    roots = _history_file_roots(path)
    for line in iter_history_lines(strict=strict, path=path):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield local_history_entry(entry, roots)


def history_entries(path: Path | None = None, strict: bool = False) -> list[dict]:
    return list(iter_history_entries(path, strict))


def save_dir() -> str:
    """Where new generations are saved now: the active workspace's save location."""
    return workspace_save_dir(active_workspace())


def workspace_state(cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    return {"active": active_workspace(cfg)["id"], "list": workspaces(cfg), "download_dir": cfg["download_dir"]}


def apply_data_folder_env() -> None:
    """Read MONDOCRAFT_DATA_FOLDER into DATA_FOLDER. Startup only: main() and the MCP entry call this once before
    use_workspace(); nothing else may reset the file globals from configuration."""
    global DATA_FOLDER
    folder = os.environ.get("MONDOCRAFT_DATA_FOLDER")
    if folder:
        DATA_FOLDER = Path(os.path.abspath(Path(folder).expanduser()))
        DATA_FOLDER.mkdir(parents=True, exist_ok=True)


def use_workspace(cfg: dict | None = None) -> None:
    """Point the prompt, rejection and history files at the active workspace (no history reload)."""
    global PROMPTS, HISTORY, REMIX_REJECTIONS, PROMPT_REJECTIONS, ACTIVE_WORKSPACE
    ws = active_workspace(cfg)
    paths = workspace_paths(ws)
    if DATA_FOLDER is not None and ws["main"]:
        paths = {key: DATA_FOLDER / name for key, name in WORKSPACE_FILES.items()}
    if not ws["main"]:
        Path(ws["folder"]).mkdir(parents=True, exist_ok=True)
    with _lock:
        PROMPTS, HISTORY = paths["prompts"], paths["history"]
        REMIX_REJECTIONS, PROMPT_REJECTIONS = paths["remix_rejections"], paths["prompt_rejections"]
        ACTIVE_WORKSPACE = ws["id"]
        _recent_remixes.clear()


def reload_workspace() -> None:
    """After a switch: use the active workspace's files and show its results. Batches still running stay listed and
    finish into the workspace they started in."""
    use_workspace()
    with _lock:
        for bid in [bid for bid, b in BATCHES.items()
                    if all(JOBS.get(j, {}).get("status") in ("done", "failed") for j in b["jobs"])]:
            for j in BATCHES.pop(bid)["jobs"]:
                JOBS.pop(j, None)
        load_history()
    threading.Thread(target=warm_remix, daemon=True).start()


def sync_workspace() -> None:
    """For a second process (the MCP server): follow the workspace chosen in the page. Only a different workspace id
    switches, so files a caller set on purpose (tests point them at temporary files) are never replaced."""
    if active_workspace()["id"] != ACTIVE_WORKSPACE:
        reload_workspace()


def _check_ws_folder(path: str, what: str, others: list[Path]) -> Path:
    if not isinstance(path, str) or not path.strip():
        raise ValueError(f"Choose a {what}.")
    p = Path(os.path.abspath(_ws_path(path.strip())))
    if any(p == Path(os.path.abspath(o)) for o in others):
        raise ValueError("Another workspace already uses that folder.")
    p.mkdir(parents=True, exist_ok=True)
    if not os.access(p, os.W_OK):
        raise ValueError("That folder is not writable.")
    return p


def _clean_ws_name(name) -> str:
    name = " ".join(str(name or "").split())
    if not name:
        raise ValueError("Give the workspace a name.")
    if len(name) > 60:
        raise ValueError("Workspace names are at most 60 characters.")
    return name


def _ws_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "workspace"


def new_workspace(name: str | None = None, folder: str | None = None) -> dict:
    """Add a workspace and switch to it. Without a folder it gets workspaces/<name>; a folder that already holds a
    workspace's files (for example one an agent filled) opens them as they are."""
    with _lock:
        cfg = load_config()
        spaces = workspaces(cfg)
        names = {w["name"].lower() for w in spaces}
        if name is None:
            n = len(spaces)
            while f"workspace {n}" in names:
                n += 1
            name = f"Workspace {n}"
        name = _clean_ws_name(name)
        if name.lower() in names:
            raise ValueError("A workspace already has that name.")
        taken = [Path(w["folder"]) for w in spaces]
        if not folder:
            base = slug = _ws_slug(name)
            n = 2
            while (WORKSPACES_DIR / slug).exists() or WORKSPACES_DIR / slug in taken:
                slug, n = f"{base}-{n}", n + 1
            folder = str(WORKSPACES_DIR / slug)
        p = _check_ws_folder(folder, "folder for the workspace's prompts", taken)
        ids = {w["id"] for w in spaces}
        wid = uuid.uuid4().hex[:8]
        while wid in ids:
            wid = uuid.uuid4().hex[:8]
        cfg["workspaces"] = [w for w in cfg.get("workspaces") or [] if isinstance(w, dict)] + \
            [dict(id=wid, name=name, folder=_ws_store(p), save_dir="")]
        cfg["workspace"] = wid
        save_config(cfg)
    reload_workspace()
    return workspace_state()


def select_workspace(wid: str) -> dict:
    with _lock:
        cfg = load_config()
        if not any(w["id"] == wid for w in workspaces(cfg)):
            raise ValueError("No such workspace.")
        cfg["workspace"] = wid
        save_config(cfg)
    reload_workspace()
    return workspace_state()


def update_workspace(wid: str, body: dict) -> dict:
    """Rename a workspace, or change its folder, save location (a blank save location uses the Download folder) or
    default colour theme ("" for none)."""
    with _lock:
        cfg = load_config()
        spaces = workspaces(cfg)
        ws = next((w for w in spaces if w["id"] == wid), None)
        if ws is None:
            raise ValueError("No such workspace.")
        if "name" in body:
            name = _clean_ws_name(body["name"])
            if any(w["name"].lower() == name.lower() and w["id"] != wid for w in spaces):
                raise ValueError("A workspace already has that name.")
            if ws["main"]:
                cfg["main_workspace_name"] = name
        if "theme" in body:
            theme = body["theme"] or ""
            if theme and _ws_theme(theme) != theme:
                raise ValueError("No such colour theme.")
            if ws["main"]:
                cfg["main_workspace_theme"] = theme
        stored = next((w for w in cfg.get("workspaces") or [] if isinstance(w, dict) and w.get("id") == wid), None)
        if ws["main"] and ("folder" in body or "save_dir" in body):
            raise ValueError("The main workspace uses the program folder and the Download folder.")
        if stored is not None:
            if "name" in body:
                stored["name"] = name
            if "theme" in body:
                stored["theme"] = theme
            if "folder" in body:
                others = [Path(w["folder"]) for w in spaces if w["id"] != wid]
                stored["folder"] = _ws_store(_check_ws_folder(body["folder"], "folder for the workspace's prompts", others))
            if "save_dir" in body:
                d = str(body["save_dir"] or "").strip()
                if d:
                    p = _ws_path(d)
                    p.mkdir(parents=True, exist_ok=True)
                    if not os.access(p, os.W_OK):
                        raise ValueError("That folder is not writable.")
                    d = _ws_store(p)
                stored["save_dir"] = d
        save_config(cfg)
    if "folder" in body and wid == ACTIVE_WORKSPACE:
        reload_workspace()
    return workspace_state()


def remove_workspace(wid: str) -> dict:
    """Take a workspace off the list. Its folder and files stay where they are; choosing the folder again in a new
    workspace brings them back."""
    if wid == MAIN_WORKSPACE:
        raise ValueError("The main workspace cannot be removed.")
    with _lock:
        cfg = load_config()
        if not any(w["id"] == wid for w in workspaces(cfg)):
            raise ValueError("No such workspace.")
        cfg["workspaces"] = [w for w in cfg.get("workspaces") or [] if not (isinstance(w, dict) and w.get("id") == wid)]
        active = cfg.get("workspace") == wid
        if active:
            cfg["workspace"] = MAIN_WORKSPACE
        save_config(cfg)
    if active:
        reload_workspace()
    return workspace_state()


def all_workspace_paths() -> list[dict[str, Path]]:
    """The files of every workspace, for prompt encryption, which covers all of them. The active one's are the files
    in use now."""
    active = dict(prompts=PROMPTS, remix_rejections=REMIX_REJECTIONS, prompt_rejections=PROMPT_REJECTIONS,
                  history=HISTORY)
    return [active if w["id"] == ACTIVE_WORKSPACE else workspace_paths(w) for w in workspaces()]


KEYFILE = APP / "secrets" / f"{provider.KEY_NAME}.enc"   # format: b"MGL1" + 16-byte salt + Fernet token
MAGIC, SALT_BYTES, ITERATIONS = b"MGL1", 16, 480_000
# "Remember on this machine": the key is also stored encrypted under a random machine key kept
# beside it (0600). Convenient, but anyone who can read this folder can decrypt it.
MACHINE_KEY = APP / "secrets" / provider.MACHINE_KEY_FILE
AUTOFILE = APP / "secrets" / f"{provider.KEY_NAME}.auto"
API_CONNECTIONS = APP / "secrets" / "apis.enc"
API_CONNECTION_KEY = APP / "secrets" / "apis.key"


def _write_private(path: Path, data: bytes) -> None:
    private_files.atomic_write(path, data, _secrets_dir() if path.parent == _secrets_dir() else None)


def _api_cipher():
    """Encrypt saved API entries with a key separate from WaveSpeed's remember setting."""
    from cryptography.fernet import Fernet
    if not API_CONNECTION_KEY.exists():
        _write_private(API_CONNECTION_KEY, Fernet.generate_key())
    return Fernet(API_CONNECTION_KEY.read_bytes())


def _api_connections() -> list[dict]:
    from cryptography.fernet import InvalidToken
    if not API_CONNECTIONS.exists():
        return []
    try:
        items = json.loads(_api_cipher().decrypt(API_CONNECTIONS.read_bytes()))
        if not isinstance(items, list):
            raise ValueError("Saved API entries have an invalid format.")
        return items
    except (InvalidToken, ValueError) as e:
        raise ValueError("Saved API entries could not be read.") from e


def list_api_connections() -> list[dict]:
    return [{"id": e["id"], "name": e["name"], "base_url": e["base_url"]} for e in _api_connections()]



def add_api_connection(name: str, base_url: str, api_key: str) -> list[dict]:
    name, api_key = name.strip(), api_key.strip()
    if not name or len(name) > 80:
        raise ValueError("Enter an API name of at most 80 characters.")
    base_url = validate_api_url(base_url)
    if not api_key:
        raise ValueError("Enter an API key.")
    with _lock:
        items = _api_connections()
        if any(e["name"].casefold() == name.casefold() for e in items):
            raise ValueError("An API with that name is already saved.")
        items.append({"id": uuid.uuid4().hex, "name": name, "base_url": base_url, "key": api_key})
        _write_private(API_CONNECTIONS, _api_cipher().encrypt(json.dumps(items).encode()))
        return list_api_connections()


def delete_api_connection(connection_id: str) -> list[dict]:
    with _lock:
        items = _api_connections()
        kept = [e for e in items if e["id"] != connection_id]
        if len(kept) == len(items):
            raise ValueError("Unknown API entry.")
        _write_private(API_CONNECTIONS, _api_cipher().encrypt(json.dumps(kept).encode()))
        return list_api_connections()


# Optional prompt-file encryption (Options → "Encrypt prompt files", off by default). When on, prompts.json and
# remix_rejections.json are written as PROMPT_MAGIC + one Fernet token, and each history.jsonl line as
# PROMPT_MAGIC + a token for that line, all under a random local key file in secrets/. Reads detect the magic, so
# plain and encrypted files and lines can be mixed; switching the option rewrites every file in the new form.
PROMPT_KEY = APP / "secrets" / "prompts.key"
PROMPT_MAGIC = b"MCPE1:"


class PromptFileError(RuntimeError):
    """An encrypted prompt file that the local key cannot open. Never treated as an empty file, so nothing
    overwrites it."""


def prompts_encrypted() -> bool:
    return load_config().get("encrypt_prompts") is True


def _prompt_file_key(create: bool = False) -> bytes:
    """The Fernet key that encrypts the prompt files, created on first use when nothing is encrypted yet."""
    from cryptography.fernet import Fernet
    if not PROMPT_KEY.exists():
        if not create or _has_encrypted_prompt_data():  # a new key would leave the old data unreadable
            raise PromptFileError("The prompt files are encrypted, and secrets/prompts.key is missing.")
        _write_private(PROMPT_KEY, Fernet.generate_key())
    return PROMPT_KEY.read_bytes()


def _prompt_cipher(create: bool = False):
    from cryptography.fernet import Fernet
    return Fernet(_prompt_file_key(create))


def _has_encrypted_prompt_data() -> bool:
    for paths in all_workspace_paths():
        for key in ('prompts', 'remix_rejections', 'history'):
            try:
                with paths[key].open('rb') as stream:
                    tail = b''
                    first = True
                    while True:
                        part = stream.read(backup.CHUNK)
                        if not part:
                            break
                        data = tail + part
                        if (first and data.startswith(PROMPT_MAGIC)) or b'\n' + PROMPT_MAGIC in data:
                            return True
                        tail, first = data[-len(PROMPT_MAGIC):], False
            except FileNotFoundError:
                continue
    return False


def _decode_prompt_data(data: bytes, name: str, cipher=None) -> str:
    if not data.startswith(PROMPT_MAGIC):
        return data.decode()
    from cryptography.fernet import InvalidToken
    try:
        return (cipher or _prompt_cipher()).decrypt(data[len(PROMPT_MAGIC):]).decode()
    except InvalidToken:
        raise PromptFileError(f"{name} does not match secrets/prompts.key.") from None


def _encode_prompt_data(text: str, encrypt: bool, cipher=None) -> bytes:
    if not encrypt:
        return text.encode()
    return PROMPT_MAGIC + (cipher or _prompt_cipher(create=True)).encrypt(text.encode())


def read_prompt_file(path: Path) -> str:
    """The text of prompts.json or remix_rejections.json, decrypted when encrypted. FileNotFoundError when absent."""
    return _decode_prompt_data(path.read_bytes(), path.name)


def write_prompt_file(path: Path, text: str) -> None:
    _write_private(path, _encode_prompt_data(text, prompts_encrypted()))


def iter_history_lines(strict: bool = True, path: Path | None = None):
    path = path or HISTORY
    if not path.exists():
        return
    cipher = None
    with path.open('rb') as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                if line.startswith(PROMPT_MAGIC) and cipher is None:
                    cipher = _prompt_cipher()
                yield _decode_prompt_data(line.rstrip(b'\r\n'), path.name, cipher)
            except PromptFileError:
                if strict:
                    raise


def read_history_lines(strict: bool = True, path: Path | None = None) -> list[str]:
    return list(iter_history_lines(strict, path))


def history_line(entry: dict) -> str:
    return _encode_prompt_data(json.dumps(entry), prompts_encrypted()).decode()


def prompt_encryption_state() -> dict:
    """{"on": the saved option, "error": why the prompt files cannot be read, or None}."""
    try:
        for path in (PROMPTS, REMIX_REJECTIONS):
            if path.exists():
                read_prompt_file(path)
        read_history_lines()
        error = None
    except PromptFileError as e:
        error = str(e)
    return {"on": prompts_encrypted(), "error": error}


def set_prompt_encryption(on: bool) -> dict:
    """Save the option and rewrite the prompt files and every history line of every workspace encrypted (on) or as
    plain text (off)."""
    if type(on) is not bool:
        raise ValueError("Prompt encryption must be on or off.")
    with _lock:
        spaces = all_workspace_paths()
        files = {path: read_prompt_file(path) for ws in spaces
                 for path in (ws["prompts"], ws["remix_rejections"]) if path.exists()}
        histories = {ws["history"]: read_history_lines(path=ws["history"]) for ws in spaces if ws["history"].exists()}
        cipher = _prompt_cipher(create=True) if on else None
        for path, text in files.items():
            _write_private(path, _encode_prompt_data(text, on, cipher))
        for path, history in histories.items():
            _write_private(path, b"".join(_encode_prompt_data(line, on, cipher) + b"\n" for line in history))
        cfg = load_config()
        cfg["encrypt_prompts"] = on
        save_config(cfg)
    return prompt_encryption_state()


def remember_key(api_key: str) -> None:
    from cryptography.fernet import Fernet
    if not MACHINE_KEY.exists():
        _write_private(MACHINE_KEY, Fernet.generate_key())
    _write_private(AUTOFILE, Fernet(MACHINE_KEY.read_bytes()).encrypt(api_key.encode()))


def unremember_key() -> None:
    AUTOFILE.unlink(missing_ok=True)
    MACHINE_KEY.unlink(missing_ok=True)


def auto_unlock() -> None:
    """Called at startup: use the remembered copy if there is one."""
    global _session_key
    try:
        from cryptography.fernet import Fernet
        _session_key = Fernet(MACHINE_KEY.read_bytes()).decrypt(AUTOFILE.read_bytes()).decode()
    except Exception:
        pass  # nothing remembered (or unreadable) — fall back to the passphrase prompt


def remembered() -> bool:
    return AUTOFILE.exists() and MACHINE_KEY.exists()


def _fernet(passphrase: str, salt: bytes):
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS)
    return Fernet(base64.urlsafe_b64encode(kdf.derive(passphrase.encode())))


def store_key(api_key: str, passphrase: str, remember: bool = False) -> None:
    global _session_key
    salt = os.urandom(SALT_BYTES)
    blob = MAGIC + salt + _fernet(passphrase, salt).encrypt(api_key.encode())
    with _lock:
        KEYFILE.parent.mkdir(mode=0o700, exist_ok=True)
        _write_private(KEYFILE, blob)
        _session_key = api_key
        if remember:
            remember_key(api_key)


def unlock_key(passphrase: str, remember: bool = False) -> None:
    global _session_key
    from cryptography.fernet import InvalidToken
    if not KEYFILE.exists():
        raise ValueError("No saved key to unlock.")
    blob = KEYFILE.read_bytes()
    if not blob.startswith(MAGIC):
        raise ValueError("Saved key file has an unrecognised format.")
    salt, token = blob[4:4 + SALT_BYTES], blob[4 + SALT_BYTES:]
    try:
        _session_key = _fernet(passphrase, salt).decrypt(token).decode()
    except InvalidToken:
        raise ValueError("Wrong passphrase.") from None
    if remember:
        remember_key(_session_key)


def forget_key() -> None:
    global _session_key
    with _lock:
        KEYFILE.unlink(missing_ok=True)
        unremember_key()
        _session_key = None


def key_status() -> str:
    if _session_key or os.environ.get(provider.KEY_ENV):
        return "ready"
    return "locked" if KEYFILE.exists() else "missing"


# --------------------------------------------------------------------------
# One-step provider setup: paste a key, and that provider's models are ready
# --------------------------------------------------------------------------
def provider_key_status(mod) -> str:
    """'ready', 'locked' (WaveSpeed's passphrase-protected key, not unlocked) or 'missing'."""
    if mod is provider:
        return key_status()
    try:
        return "ready" if provider_connection(mod) else "missing"
    except ValueError:  # saved entries unreadable
        return "missing"


def provider_setup() -> list[dict]:
    """One row per provider module that can take a key in Options: its name, key state and model count."""
    return [{"name": mod.KEY_NAME, "label": mod.DISPLAY_NAME, "key": provider_key_status(mod),
             "models": sum(m.get("provider") == mod.KEY_NAME for m in MODELS.values()),
             "key_page": getattr(mod, "KEY_PAGE", None)}
            for mod in CATALOG_PROVIDERS if mod is provider or (hasattr(mod, "BASE") and hasattr(mod, "API_HOSTS"))]


def _show_provider_models(mod) -> list[str]:
    """Put a provider's models in the picker when none of them are there yet: its starting set (models shown by
    default), or every one of its models when it has no starting set. Returns the models added."""
    mine = [k for k, m in MODELS.items() if m.get("provider") == mod.KEY_NAME]
    with _lock:
        shown = visible_models()
        if any(k in shown for k in mine):
            return []
        added = [k for k in mine if k in DEFAULT_VISIBLE_MODELS] or mine
        cfg = load_config()
        cfg["visible_models"] = shown + added
        save_config(cfg)
    return added


def save_provider_key(name: str, api_key: str) -> dict:
    """Save a pasted key for a provider so every model it serves works with no other setup. WaveSpeed's key is
    stored the way "Remember on this machine" stores it (encrypted with a local key file); the others become the
    saved API entry for the provider's own address. The key is then checked by reading the account balance."""
    mod, api_key = PROVIDERS.get(name), api_key.strip()
    if mod is None or not any(row["name"] == name for row in provider_setup()):
        raise ValueError("Unknown provider.")
    if not api_key or any(c.isspace() for c in api_key):
        raise ValueError(f"Paste your {mod.DISPLAY_NAME} API key.")
    global _session_key
    with _lock:
        if mod is provider:
            KEYFILE.unlink(missing_ok=True)  # a passphrase copy would hold the previous key
            remember_key(api_key)
            _session_key = api_key
        else:
            items = [e for e in _api_connections() if urlparse(e["base_url"]).hostname not in mod.API_HOSTS]
            label = mod.DISPLAY_NAME
            if any(e["name"].casefold() == label.casefold() for e in items):
                label = f"{mod.DISPLAY_NAME} ({urlparse(mod.BASE).hostname})"
            items.append({"id": uuid.uuid4().hex, "name": label, "base_url": mod.BASE.rstrip("/"), "key": api_key})
            _write_private(API_CONNECTIONS, _api_cipher().encrypt(json.dumps(items).encode()))
    added = _show_provider_models(mod)
    if mod is provider:
        start_discount_sync()
    result = {"provider": mod.DISPLAY_NAME, "added_models": added}
    try:
        base, key = provider_access(mod)
        if hasattr(mod, "check_key"):
            mod.check_key(http, base, key)
        amount = mod.account_balance(http, base, key)
        if amount is None:
            result["balance_unavailable"] = True
        elif getattr(mod, "BALANCE_UNIT", "usd") == "credits":
            rate = load_config()["provider_options"][mod.KEY_NAME]["usd_per_credit"]
            result.update(credits=amount, usd_per_credit=rate, balance_usd=amount * rate)
        else:
            result["balance_usd"] = amount
    except Exception as e:
        result["check_error"] = str(e)
    return result


def remove_provider_key(name: str) -> None:
    mod = PROVIDERS.get(name)
    if mod is None:
        raise ValueError("Unknown provider.")
    if mod is provider:
        forget_key()
        return
    with _lock:
        items = _api_connections()
        _write_private(API_CONNECTIONS, _api_cipher().encrypt(json.dumps(
            [e for e in items if urlparse(e["base_url"]).hostname not in mod.API_HOSTS]).encode()))


def prompt_kind(model: str) -> str:
    """Saved prompts are kept apart for image and video models."""
    return MODELS.get(model, {}).get('kind') or 'image'


def _prompt_key(model: str, text: str) -> str:
    kind = model if model in PROMPT_KINDS else prompt_kind(model)
    return hashlib.sha256(f"{kind}\0{text.strip()}".encode()).hexdigest()


def _read_rejections(path: Path | None = None) -> dict:
    try:
        counts = json.loads((path or PROMPT_REJECTIONS).read_text())
        return counts if isinstance(counts, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def record_prompt_rejection(model: str, text: str, path: Path | None = None) -> None:
    """Count a rejection in prompt_rejections.json (default: the active workspace's)."""
    with _lock:
        counts = _read_rejections(path)
        key = _prompt_key(model, text)
        counts[key] = counts.get(key, 0) + 1
        _write_private(path or PROMPT_REJECTIONS, json.dumps(counts).encode())


def _stored_prompts() -> list[dict]:
    try:
        items = json.loads(read_prompt_file(PROMPTS))
    except (FileNotFoundError, ValueError):  # a file the key cannot open raises PromptFileError instead
        items = []
    for p in items:
        p.setdefault("kind", prompt_kind(p.get("model", "")))
    return items


def _workspace_catalog(wid: str) -> tuple[Path, list[dict]]:
    """Read a transfer catalog strictly: damaged or locked files must never become empty destinations.
    Honour caller-set active paths, without changing any of the workspace globals.
    """
    ws = next((w for w in workspaces() if w["id"] == wid), None)
    if ws is None:
        raise ValueError("No such workspace.")
    path = PROMPTS if wid == ACTIVE_WORKSPACE else workspace_paths(ws)["prompts"]
    try:
        items = json.loads(read_prompt_file(path))
    except FileNotFoundError:
        items = []
    except (ValueError, UnicodeError):
        raise ValueError("That workspace's prompt catalog is damaged.") from None
    if not isinstance(items, list) or any(
        not isinstance(p, dict) or not isinstance(p.get("text"), str) or
        p.get("kind", prompt_kind(p.get("model", ""))) not in PROMPT_KINDS for p in items
    ):
        raise ValueError("That workspace's prompt catalog is damaged.")
    return path, items


def workspace_prompt_choices(wid: str) -> list[dict]:
    """Content keys identify even older saved prompts without an id, and detect edits before transfer."""
    with _lock:
        _, items = _workspace_catalog(wid)
        choices = {}
        for p in items:
            kind = p.get("kind", prompt_kind(p.get("model", "")))
            key = _prompt_key(kind, p["text"])
            choices.setdefault(key, dict(key=key, text=p["text"], kind=kind))
        return list(choices.values())


def transfer_workspace_prompts(source: str, destination: str, keys: list[str], mode: str = "copy") -> dict:
    """Copy or move selected prompts, preserving all saved fields. Existing destination prompts win;
    duplicates stay in the source on a move. Write the destination first so a failed move never loses a prompt.
    """
    if mode not in ("copy", "move"):
        raise ValueError("Choose Copy or Move.")
    if not isinstance(keys, list) or not keys or any(not isinstance(k, str) for k in keys):
        raise ValueError("Select prompts to transfer.")
    with _lock:
        src, items = _workspace_catalog(source)
        dst, target = _workspace_catalog(destination)
        if src.resolve() == dst.resolve() or (src.exists() and dst.exists() and os.path.samefile(src, dst)):
            raise ValueError("Choose two different workspace catalogs.")
        def key(p):
            return _prompt_key(p.get("kind", prompt_kind(p.get("model", ""))), p["text"])
        selected = set(keys)
        if not selected <= {key(p) for p in items}:
            raise ValueError("The source catalog changed. Load it again before transferring.")
        existing = {key(p) for p in target}
        transferred = set()
        ids = {p.get("id") for p in target}
        for p in items:
            k = key(p)
            if k not in selected or k in existing:
                continue
            entry = dict(p)
            if not entry.get("id") or entry["id"] in ids:
                entry["id"] = uuid.uuid4().hex
                while entry["id"] in ids:
                    entry["id"] = uuid.uuid4().hex
            ids.add(entry["id"])
            entry.setdefault("kind", prompt_kind(entry.get("model", "")))
            target.append(entry)
            existing.add(k)
            transferred.add(k)
        if transferred:
            write_prompt_file(dst, json.dumps(target, indent=1))
            if mode == "move":
                try:
                    write_prompt_file(src, json.dumps([p for p in items if key(p) not in transferred], indent=1))
                except OSError:
                    raise ValueError("Prompts were copied, but could not be removed from the source.") from None
        return {"transferred": len(transferred), "skipped": len(selected - transferred), "mode": mode}


def _prompt_is_t2i(p: dict) -> bool:
    """Whether a saved image prompt is a text-to-image prompt, for the remix to draw on.
    A prompt counts once it was saved from, or generated, a request with no reference images. Prompts saved before
    this was recorded count unless history shows them only with reference images."""
    uses = IMAGE_PROMPT_USES.get(_prompt_key("image", p["text"]), set())
    return p.get("t2i") is True or "t2i" in uses or (p.get("t2i") is None and "i2i" not in uses)


def list_prompts(kind: str | None = None) -> list[dict]:
    """Newest-used first, with success/rejection counts for the saved prompt's image or video kind.
    Image prompts also carry t2i: whether the remix uses them."""
    rejects = _read_rejections()
    items = ({**p, "successes": PROMPT_SUCCESSES.get(_prompt_key(p["kind"], p["text"]), 0),
              "rejections": rejects.get(_prompt_key(p["kind"], p["text"]), 0),
              **({"t2i": _prompt_is_t2i(p)} if p["kind"] == "image" else {})}
             for p in _stored_prompts() if kind in (None, p["kind"]))
    return sorted(items, key=lambda p: -p.get("last_used", 0))


def save_prompt(text: str, model: str, t2i: bool | None = None, kind: str | None = None) -> None:
    """Add to the master file unless the identical prompt is already saved for this kind of model (then just bump it).
    The same text can be saved once as an image prompt and once as a video prompt.
    For image prompts, t2i records whether the request had no reference images; once true it stays true.
    kind ("image", "video", "3d" or "audio") overrides the model's kind, for prompts pasted in without a model."""
    text = text.strip()
    if not text:
        return
    if kind is not None and kind not in PROMPT_KINDS:
        raise ValueError("Prompt kind must be image, video, 3d or audio.")
    kind = kind or prompt_kind(model)
    with _lock:
        items = _stored_prompts()
        for p in items:
            if p["text"].strip() == text and p["kind"] == kind:
                p["last_used"] = time.time()
                if kind == "image" and t2i is not None:
                    p["t2i"] = bool(p.get("t2i")) or t2i
                break
        else:
            items.append(dict(id=uuid.uuid4().hex[:8], text=text, model=model, kind=kind,
                              created=time.time(), last_used=time.time(),
                              **({"t2i": t2i} if kind == "image" and t2i is not None else {})))
        write_prompt_file(PROMPTS, json.dumps(items, indent=1))


def delete_prompt(pid: str) -> None:
    with _lock:
        write_prompt_file(PROMPTS, json.dumps([p for p in _stored_prompts() if p["id"] != pid], indent=1))


def edit_prompt(pid: str, text: str) -> None:
    """Replace a saved prompt's text as written (only the ends trimmed, as saving does). Every other key stays as it
    is, including keys this program does not know, such as mondo-harvest's "harvest" (or the older "comfyui")."""
    text = str(text or "").strip()
    if not text:
        raise ValueError("Enter a prompt to save.")
    with _lock:
        items = _stored_prompts()
        p = next((p for p in items if p.get("id") == pid), None)
        if p is None:
            raise ValueError("That saved prompt is no longer there.")
        if any(o is not p and o["kind"] == p["kind"] and o.get("text", "").strip() == text for o in items):
            raise ValueError("That prompt is already saved.")
        p["text"] = text
        write_prompt_file(PROMPTS, json.dumps(items, indent=1))


def prompt_find_pattern(find: str) -> re.Pattern | None:
    """The viewer's search text as a literal pattern: case is ignored and any run of white space matches any other,
    as the search does (promptFindPattern in ui_core.js). None for an empty search."""
    words = str(find or "").split()
    return re.compile(r"\s+".join(map(re.escape, words)), re.IGNORECASE) if words else None


def replace_in_prompts(kind: str, find: str, replace: str, ids: list[str]) -> dict:
    """Replace the search text in the chosen saved prompts of one kind, in one write. Only "text" changes (ends
    trimmed, as saving does); every other key stays. A prompt whose result would be empty, or would match another
    saved prompt of the same kind, is removed: nothing is left of it, or the other prompt already holds that text.
    Returns {"changed": [{"id", "old", "new"}]}; a removed prompt's entry also carries "removed" (the whole prompt)
    and "index" (its place in the file). "changed" is what Undo needs."""
    pattern = prompt_find_pattern(find)
    if pattern is None:
        raise ValueError("Enter the text to replace.")
    replace, wanted = str(replace or ""), set(ids or [])
    changed, kept = [], []
    with _lock:
        items = _stored_prompts()
        taken = {p.get("text", "").strip() for p in items if p["kind"] == kind}
        for i, p in enumerate(items):
            if p["kind"] != kind or p.get("id") not in wanted:
                kept.append(p)
                continue
            old = p.get("text", "")
            new = pattern.sub(lambda m: replace, old).strip()
            if new == old.strip():
                kept.append(p)
                continue
            taken.discard(old.strip())
            if not new or new in taken:
                changed.append({"id": p["id"], "old": old, "new": new, "removed": dict(p), "index": i})
                continue
            taken.add(new)
            p["text"] = new
            kept.append(p)
            changed.append({"id": p["id"], "old": old, "new": new})
        if changed:
            write_prompt_file(PROMPTS, json.dumps(kept, indent=1))
    return {"changed": changed}


def undo_prompt_replace(changed: list[dict]) -> None:
    """Put back the texts of the last replacement, in one write: each prompt that still reads what the replacement
    made gets its old text again, and each prompt it removed comes back in its old place, unless that text is now
    saved elsewhere under the same kind."""
    with _lock:
        items = _stored_prompts()
        by_id = {p.get("id"): p for p in items}
        done = False

        def saved_elsewhere(p, text):
            return any(o is not p and o["kind"] == p["kind"] and o.get("text", "").strip() == text.strip() for o in items)

        for c in changed or []:
            removed = c.get("removed")
            if isinstance(removed, dict):
                old = str(removed.get("text", ""))
                if (removed.get("id") in by_id or not old.strip() or removed.get("kind") not in PROMPT_KINDS
                        or saved_elsewhere(removed, old)):
                    continue
                index = c.get("index")
                items.insert(min(index, len(items)) if isinstance(index, int) and index >= 0 else len(items), removed)
                by_id[removed.get("id")] = removed
                done = True
                continue
            p = by_id.get(c.get("id"))
            old = str(c.get("old", ""))
            if p is None or p.get("text") != c.get("new") or not old.strip() or saved_elsewhere(p, old):
                continue
            p["text"] = old
            done = True
        if done:
            write_prompt_file(PROMPTS, json.dumps(items, indent=1))


# Text helpers live in prompt_remix so its worker processes do not import the server.
_prompt_words = prompt_remix.prompt_words
_prompt_features = prompt_remix.prompt_features
_near_features = prompt_remix.near_features
_near_prompt = prompt_remix.near_prompt
_prompt_families = prompt_remix.prompt_families
_weighted_order = prompt_remix.weighted_order

# Recent live remixes per kind: drafts and source prompts, to steer the next click elsewhere.
_REMIX_MEMORY = 48
_REMIX_OPENING_WORDS = 6   # drafts that start with the same words look alike in the prompt box
_recent_remixes: dict[str, deque] = {}


REMIX_STYLES = ("splice",) + prompt_nlp.STYLES + ("surprise",)


def remix_styles() -> list[str]:
    """The styles the Remix menu offers: Splice always; the natural language styles when spaCy and a model are
    installed; and Surprise me when there is more than one style to choose from."""
    nlp_styles = prompt_nlp.styles()
    return ["splice", *nlp_styles, "surprise"] if nlp_styles else ["splice"]


def _remix_sources(kind: str) -> tuple[list[str], list[int]]:
    """The saved prompts a remix of this kind draws on, one per distinct text, with each one's success count.
    In the order they were first saved (then by text), so using a prompt (a last_used bump) leaves the order, and
    the remix caches keyed on it, as they were."""
    if kind not in PROMPT_KINDS:
        raise ValueError("Choose an image or video model.")
    saved, created = {}, {}
    for p in list_prompts(kind):
        if kind == "image" and not p["t2i"]:
            continue   # image remixes draw on text-to-image prompts only, not image-edit prompts
        if isinstance(p.get("text"), str) and p["text"].strip() and not prompt_remix.names_reference_image(p["text"]):
            text = prompt_remix.tidy(p["text"])   # the whole prompt, wrapped lines joined
            saved[text] = max(saved.get(text, 0), p.get("successes", 0))
            when = p.get("created")
            when = when if isinstance(when, (int, float)) else 0
            created[text] = min(created.get(text, when), when)
    order = sorted(saved, key=lambda t: (created[t], t))
    return order, [saved[t] for t in order]


REMIX_ANCHOR_WORDS = 12   # the prompt box's text takes part in a remix from this many words, like saved prompts


def remix_prompt(kind: str, rng: random.Random | None = None, style: str = "splice", anchor: str | None = None) -> str:
    return remix_draft(kind, rng, style, anchor)[0]


def remix_draft(kind: str, rng: random.Random | None = None, style: str = "splice",
                anchor: str | None = None) -> tuple[str, str, bool]:
    """A new draft from two prompts of different families, the style that made it, and whether it used anchor.
    splice joins them at shared wording; the prompt_nlp styles edit one prompt's ideas phrase by phrase;
    surprise tries the offered styles in random order. anchor is the prompt box's text: with 12 words or more it is
    one of the two prompts in every draft (saved or not, and it may name reference images); shorter, the remix
    uses two saved prompts. Live calls (no rng) skip recent drafts and favor source prompts not used lately.
    A seeded rng returns the same draft for the same seed."""
    if style not in REMIX_STYLES:
        raise ValueError("Unknown remix style.")
    if style != "splice" and style not in remix_styles():
        raise ValueError("This remix style needs spaCy and its English model: pip install -r requirements.txt")
    sources, hits = _remix_sources(kind)
    _retain_remix_sources(kind, sources)
    saved, fixed = len(sources), None
    text = prompt_remix.tidy(anchor) if isinstance(anchor, str) else ""
    if len(_prompt_words(text)) >= REMIX_ANCHOR_WORDS:
        if text not in sources:
            sources, hits = sources + [text], hits + [0]
        fixed = sources.index(text)
    seeded = rng is not None
    rng = rng if seeded else random.SystemRandom()
    if style != "surprise":
        return _remix_in_style(kind, sources, hits, rng, seeded, style, fixed, saved), style, fixed is not None
    order = [s for s in remix_styles() if s != "surprise"]
    rng.shuffle(order)
    errors = []
    for each in order:
        try:
            return _remix_in_style(kind, sources, hits, rng, seeded, each, fixed, saved), each, fixed is not None
        except ValueError as e:
            errors.append(e)
    raise errors[0]


def _remix_in_style(kind, sources, hits, rng, seeded, style, anchor=None, saved=None) -> str:
    rejected = _rejected_remixes(kind)   # the search also skips near copies of these
    if style == "splice":
        return _splice(kind, sources, hits, rng, seeded, rejected, anchor)
    words = [_prompt_words(s) for s in sources]
    eligible = [i for i, w in enumerate(words) if len(w) >= 12]
    if len(eligible) < 2:
        raise ValueError(f"Save at least two {kind} prompts with 12 words each to remix them.")
    families = _prompt_families(words)
    if len({families[i] for i in eligible}) < 2:
        raise ValueError(f"Save {kind} prompts with different ideas to remix them.")
    cp = prompt_nlp.corpus(sources, families, saved)   # only saved prompts decide what is frame
    none = (f"The prompt in the box and the saved {kind} prompts have no ideas this remix style can combine."
            if anchor is not None else f"These {kind} prompts have no ideas this remix style can combine.")
    if seeded:
        candidates = prompt_nlp.search(cp, style, hits, rng, 3, avoid=rejected, eligible=eligible, anchor=anchor)
        if not candidates:
            raise ValueError(none)
        return rng.choice(candidates)[0]
    recent = _recent_remixes.setdefault(kind, deque(maxlen=_REMIX_MEMORY))
    candidates = prompt_nlp.search(cp, style, hits, rng, 8, [r[0] for r in recent], rejected, eligible, anchor=anchor)
    if not candidates and recent:
        candidates = prompt_nlp.search(cp, style, hits, rng, 8, [], rejected, eligible, anchor=anchor)
    if not candidates:
        raise ValueError(none)
    draft, used = rng.choice(_freshest_remixes(candidates, sources, recent))
    recent.append((draft, used))
    return draft


def _splice(kind, sources, hits, rng, seeded, rejected, anchor=None) -> str:
    pairs, group_weight = prompt_remix.plan(sources, hits, kind)
    if anchor is not None:   # only splices of the prompt in the box with a saved prompt
        pairs = {group: kept for group, members in pairs.items() if (kept := {p for p in members if anchor in p})}
        if not pairs:
            raise ValueError(f"The prompt in the box shares no wording with saved {kind} prompts of other families.")
    if seeded:
        groups = _weighted_order(sorted(pairs), group_weight, rng)
        candidates = prompt_remix.search(sources, hits, groups, pairs, rng, 3, avoid=rejected)
        if not candidates:
            raise ValueError(f"These {kind} prompt families cannot produce a distinct remix with shared wording.")
        return rng.choice(candidates)[0]
    recent = _recent_remixes.setdefault(kind, deque(maxlen=_REMIX_MEMORY))
    groups = _weighted_order(sorted(pairs), group_weight, rng)
    candidates = prompt_remix.parallel_search(sources, hits, groups, pairs, [r[0] for r in recent], rejected)
    if not candidates and recent:
        recent.clear()  # Every viable draft was used recently; start the rotation over.
        candidates = prompt_remix.parallel_search(sources, hits, groups, pairs, [], rejected)
    if not candidates:
        raise ValueError(f"The prompt in the box and the saved {kind} prompts cannot produce a distinct remix with "
                         "shared wording." if anchor is not None else
                         f"These {kind} prompt families cannot produce a distinct remix with shared wording.")
    candidates = _splices_with_new_ideas(candidates, sources)
    draft, used = rng.choice(_freshest_remixes(candidates, sources, recent))
    recent.append((draft, used))
    return draft


def _splices_with_new_ideas(candidates, sources):
    """Leave out splices whose ideas all come from one saved prompt (a different frame around the same idea),
    when the language model is already loaded and at least one splice brings ideas together."""
    if not prompt_nlp.ready():
        return candidates
    try:
        cp = prompt_nlp.corpus(sources, _prompt_families([_prompt_words(s) for s in sources]))
        new = [c for c in candidates if cp.is_new(c[0])]
    except Exception:  # the check only narrows the choice; a splice is still a valid draft without it
        return candidates
    return new or candidates


_retained_sources: dict[str, list[str]] = {}


def _retain_remix_sources(kind: str, sources: list[str]) -> None:
    """Keep a kind's current sources parsed and compared while other kinds or anchors come and go."""
    if _retained_sources.get(kind) == sources:
        return
    _retained_sources[kind] = list(sources)
    words = [_prompt_words(s) for s in sources]
    prompt_remix.retain_families(kind, words)
    prompt_nlp.retain(kind, sources)


_remix_warmups = 0
_remix_warm_generation = 0
_remix_warmups_lock = threading.Lock()


def remix_warming() -> bool:
    """True while warm_remix is still preparing; the page shows the Remix button warming up meanwhile."""
    return _remix_warmups > 0


def warm_remix() -> None:
    """Coalesce reload warm-ups into one runner and one latest-state rerun.

    Sequential archive imports must not accumulate background catalog/corpus
    copies after the archive gate is released.
    """
    global _remix_warmups, _remix_warm_generation
    with _remix_warmups_lock:
        _remix_warm_generation += 1
        if _remix_warmups:
            return
        _remix_warmups = 1
    try:
        while True:
            with _remix_warmups_lock:
                generation = _remix_warm_generation
            _warm_remix()
            with _remix_warmups_lock:
                if generation == _remix_warm_generation:
                    _remix_warmups = 0
                    return
    except BaseException:
        with _remix_warmups_lock:
            _remix_warmups = 0
        raise


def _warm_remix() -> None:
    try:
        sources = {kind: _remix_sources(kind)[0] for kind in PROMPT_KINDS}
        for kind, texts in sources.items():
            _retain_remix_sources(kind, texts)
        for kind, texts in sources.items():
            families = _prompt_families([_prompt_words(s) for s in texts])
            if prompt_nlp.styles() and texts:
                prompt_nlp.corpus(texts, families, len(texts))
    except Exception as e:
        print(f"Remix styles could not load the language model: {e}", file=sys.stderr, flush=True)


def _rejected_remixes(kind: str) -> list[str]:
    try:
        data = json.loads(read_prompt_file(REMIX_REJECTIONS))
        drafts = data.get(kind, []) if isinstance(data, dict) else []
        return [d for d in drafts if isinstance(d, str)]
    except (FileNotFoundError, ValueError):
        return []


def reject_remix(kind: str, draft: str) -> None:
    """Keep this remix draft, and near copies of it, out of future remixes of this kind."""
    if kind not in PROMPT_KINDS:
        raise ValueError("Choose an image or video model.")
    draft = " ".join(str(draft).split())
    if not draft:
        return
    with _lock:
        try:
            data = json.loads(read_prompt_file(REMIX_REJECTIONS))
            data = data if isinstance(data, dict) else {}
        except (FileNotFoundError, ValueError):
            data = {}
        drafts = data.setdefault(kind, [])
        if draft not in drafts:
            drafts.append(draft)
        write_prompt_file(REMIX_REJECTIONS, json.dumps(data, indent=1))


def _remix_opening(draft: str) -> tuple[str, ...]:
    return tuple(_prompt_words(draft)[:_REMIX_OPENING_WORDS])


def _freshest_remixes(candidates, sources, recent):
    """The candidates whose look the user saw longest ago: their source families and opening words.
    Near copies of a prompt read as the same prompt, so a different saved copy of a family does not count as new.
    Ranks rather than filters, so it works for any number of saved prompts and families."""
    family = dict(zip(sources, _prompt_families([_prompt_words(s) for s in sources])))
    last_seen: dict = {}
    for age, (draft, used) in enumerate(reversed(recent)):
        for key in [("open", _remix_opening(draft))] + [("fam", family[s]) for s in used if s in family]:
            last_seen.setdefault(key, age)

    def staleness(candidate):
        draft, used = candidate
        keys = [("open", _remix_opening(draft))] + [("fam", family[s]) for s in used]
        ages = sorted(last_seen.get(k, len(recent)) for k in keys)
        return ages   # most recently seen part first; never-seen parts rank as oldest

    best = max(staleness(c) for c in candidates)
    return [c for c in candidates if staleness(c) == best]


# --------------------------------------------------------------------------
# Hosted-URL registry. Keep each provider's retention period with its URL so switching
# providers cannot silently extend or shorten a previously recorded URL's lifetime.
#   keys: "file:<path>" / "sha:<hex>" -> latest url     urls: url -> {key, ts, ttl, provider}
# --------------------------------------------------------------------------
def _refurls() -> dict:
    try:
        d = json.loads(REFURLS.read_text())
    except (FileNotFoundError, ValueError):
        d = {}
    d.setdefault("keys", {})
    d.setdefault("urls", {})
    return d


def remember_url(key: str, url: str, ts: float | None = None) -> None:
    with _lock:
        d = _refurls()
        ts = time.time() if ts is None else ts
        d["keys"][key] = url
        d["urls"][url] = {"key": key, "ts": ts, "ttl": provider.URL_TTL, "provider": provider.KEY_NAME}
        for u in [u for u, v in d["urls"].items() if ts - v["ts"] > 30 * 24 * 3600 and _url_expired(v, ts)]:
            d["urls"].pop(u)
            d["keys"] = {k: v for k, v in d["keys"].items() if v != u}
        _write_private(REFURLS, json.dumps(d).encode())


def _url_expired(entry: dict, at: float | None = None) -> bool:
    ttl = entry.get("ttl", PROVIDERS["wavespeed"].URL_TTL)  # old registry entries came from WaveSpeed
    return ttl is not None and (time.time() if at is None else at) - entry["ts"] >= ttl


def url_alive(url: str) -> bool | None:
    """True/False if we know this URL and whether its provider's lifetime has passed; None if unknown."""
    e = _refurls()["urls"].get(url)
    return None if e is None else not _url_expired(e)


def cached_url(key: str) -> str | None:
    """A still-valid hosted URL for this image, if we have one."""
    url = _refurls()["keys"].get(key)
    return url if url and url_alive(url) else None


def live_ref(ref: str) -> str:
    """For a saved reference (URL or file path): a URL that is still valid is kept; an expired one whose source
    image is still on disk becomes that file path (it will be uploaded afresh); anything else is left alone."""
    if not ref.startswith(("http://", "https://")):
        return ref
    e = _refurls()["urls"].get(ref)
    if e and _url_expired(e) and e["key"].startswith("file:"):
        path = e["key"][5:]
        if path in ALLOWED_FILES and Path(path).is_file():
            return path
    return ref


def get_key() -> str:
    k = _session_key or os.environ.get(provider.KEY_ENV)
    if not k:
        raise RuntimeError("No API key available — open Options and unlock or save your WaveSpeed key.")
    return k


def account_balance_for_model(model: str) -> dict:
    """The balance of the account that pays for this model, in US dollars (and credits, for credit providers)."""
    if model not in MODELS:
        raise ValueError("Unknown model.")
    mod = model_provider(model)
    base, key = provider_access(mod)
    amount = mod.account_balance(http, base, key)
    if amount is None:
        return {"provider": mod.DISPLAY_NAME, "balance_unavailable": True}
    if getattr(mod, "BALANCE_UNIT", "usd") == "credits":
        rate = load_config()["provider_options"][mod.KEY_NAME]["usd_per_credit"]
        return {"provider": mod.DISPLAY_NAME, "credits": amount, "usd_per_credit": rate, "balance_usd": amount * rate}
    return {"provider": mod.DISPLAY_NAME, "balance_usd": amount}


def credit_balances() -> list[dict]:
    """Balances of credit-based providers that have a saved API entry, in credits and US dollars."""
    cfg = load_config()
    out = []
    for mod in CREDIT_PROVIDERS:
        entry = provider_connection(mod)
        if not entry:
            continue
        rate = cfg["provider_options"][mod.KEY_NAME]["usd_per_credit"]
        try:
            credits = mod.account_balance(http, entry["base_url"], entry["key"])
            out.append({"provider": mod.DISPLAY_NAME, "credits": credits, "usd_per_credit": rate,
                        "balance_usd": credits * rate})
        except Exception as e:
            out.append({"provider": mod.DISPLAY_NAME, "error": str(e)})
    return out


# --------------------------------------------------------------------------
# HTTP transport shared with the active provider
# --------------------------------------------------------------------------
WSError = provider.ProviderError


def http(method: str, url: str, *, key: str | None = None, body: dict | None = None,
         raw: bytes | Iterable[bytes] | None = None, ctype: str | None = None, timeout: float = 60,
         headers: dict | None = None, response_headers: dict | None = None) -> tuple[int, bytes]:
    """(status, body) of one request. A `response_headers` dict receives the answer's headers, names in lower case,
    for providers that report a result's state only in a header."""
    protected = bool(key or headers)
    headers = {"User-Agent": "mondocraft/1.0", **(headers or {})}
    data = None
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    elif raw is not None:
        data = raw
        headers["Content-Type"] = ctype or "application/octet-stream"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with outbound_http.open_request(req, timeout=timeout, protected=protected) as r:
            if response_headers is not None:
                response_headers.update((k.lower(), v) for k, v in r.headers.items())
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        if response_headers is not None and e.headers is not None:
            response_headers.update((k.lower(), v) for k, v in e.headers.items())
        return e.code, e.read()
    except urllib.error.URLError as e:
        raise WSError(f"Network error reaching {url}: {e.reason}") from None


def upload_bytes(blob: bytes, name: str, mime: str, key: str) -> str:
    return provider.upload_bytes(http, BASE, blob, name, mime, key)


def pixel_size(aspect: str, tier: str) -> str:
    return provider.pixel_size(aspect, tier)


def is_video(m: dict) -> bool:
    return provider.is_video(m)


def ref_mode(p: dict) -> str:
    return provider.ref_mode(p, MODELS)


def video_aspects(m: dict, p: dict, n_refs: int) -> list[str]:
    return provider.video_aspects(m, p, n_refs, MODELS)


def clamp_duration(m: dict, d) -> int:
    return provider.clamp_duration(m, d)


def sent_prompt(p: dict) -> str:
    """The prompt as the model receives it: `@image N` tags in the model's own wording."""
    m = MODELS.get(p.get("model"), {})
    return ref_tags.convert(p.get("prompt") or "", m.get("ref_tag"), ref_tags.sent_slots(p.get("refs"), m.get("max_refs")))


def build_payload(p: dict, refs: list[str], job_index: int) -> tuple[str, dict]:
    if p.get("prompt"):
        p = {**p, "prompt": sent_prompt(p)}
    return model_provider(p["model"]).build_payload(p, refs, job_index, MODELS)


# Request fields that carry reference images (URLs or image data); history never stores them.
REF_FIELDS = tuple(dict.fromkeys(f for mod in CATALOG_PROVIDERS for f in mod.REF_FIELDS))
REF_CACHE = APP / "ref_cache"  # pasted references for providers that take image data instead of an upload


def inline_ref(ref: str, what: str = "image") -> str:
    """A reference for a provider without uploads: URLs as they are, local images or videos as base64 data."""
    if ref.startswith(("http://", "https://")):
        return ref
    real = Path(ref)
    if ref not in ALLOWED_FILES or not real.is_file() or real.is_symlink() or (
            (what == "video") != (real.suffix.lower() in VIDEO_EXT)):
        raise WSError(f"That {what} is no longer available as a reference.")
    return base64.b64encode(real.read_bytes()).decode()


def inline_source_video(p: dict, mod) -> dict:
    """Without uploads, a source video that is a local result file goes to the provider as base64 data."""
    video = (p.get("api_inputs") or {}).get("video")
    if hasattr(mod, "upload_bytes") or not isinstance(video, str) or not video.strip():
        return p
    return {**p, "api_inputs": {**p["api_inputs"], "video": inline_ref(video.strip(), "video")}}


def upload_merger_media(stream, size: int, name: str, kind: str, result: str = "") -> str:
    """Host a selected input on WaveSpeed without buffering a video in memory."""
    if kind not in ("video", "audio") or (result and (kind != "video" or size)):
        raise ValueError("Choose a video or audio file.")
    if result:
        real = safe_image_path(result)
        if not real or real.suffix.lower() not in VIDEO_EXT:
            raise ValueError("That video is no longer available.")
        if url := cached_url("file:" + result):
            return url
        with real.open("rb") as source:
            url = _upload_merger_stream(source, os.fstat(source.fileno()).st_size, real.name, kind)
        remember_url("file:" + result, url)
        return url
    if not size:
        raise ValueError("The media upload was empty.")
    key = get_key()
    with tempfile.TemporaryFile() as source:
        copy_body(stream, size, source)
        source.seek(0)
        return _upload_merger_stream(source, size, name, kind, key=key)


def _upload_merger_stream(source, size, name, kind, *, key=None):
    ext = Path(name).suffix.lower()
    mime = mimetypes.guess_type(name)[0]
    # Use only a safe suffix in the multipart header. The provider validates the media itself.
    suffix = ext if re.fullmatch(r"\.[a-z0-9]+", ext) else ""
    return provider.upload_media_stream(http, BASE, source, size, "input" + suffix,
                                        mime if mime and mime.startswith(kind + "/") else None,
                                        key or get_key())


def mesh_source(p: dict, *, upload=False) -> dict:
    """Resolve an N1 model file without changing its bytes; price quotes use a URL placeholder."""
    if MODELS.get(p.get('model'), {}).get('kind') != '3d':
        return p
    source = (p.get('api_inputs') or {}).get('model')
    if not source:
        return p
    if not isinstance(source, str):
        raise ValueError('Choose a 3D model file or paste its URL.')
    if urlparse(source).scheme in ('http', 'https'):
        return p
    real = safe_image_path(source)
    if not real or real.suffix.lower() not in MODEL_EXT:
        raise ValueError('That 3D model file is no longer available.')
    url = cached_url('file:' + source)
    if not url and upload:
        mod = model_provider(p['model'])
        base, key = provider_access(mod)
        url = mod.upload_bytes(http, base, real.read_bytes(), real.name, 'application/octet-stream', key)
        remember_url('file:' + source, url)
    return {**p, 'api_inputs': {**p['api_inputs'], 'model': url or 'https://example.com/model.glb'}}


def store_model_source(stream, size: int, name: str) -> str:
    """Store a local model selected in the browser, byte for byte."""
    ext = Path(name).suffix.lower()
    if ext not in MODEL_EXT or not 0 < size <= MODEL_SOURCE_LIMIT:
        raise ValueError('Choose a GLB, glTF, FBX, OBJ or STL file up to 400 MB.')
    blob = read_body(stream, size)
    REF_CACHE.mkdir(parents=True, exist_ok=True)
    dest = REF_CACHE / (hashlib.sha256(blob).hexdigest() + ext)
    dest.write_bytes(blob)
    ALLOWED_FILES.add(str(dest))
    return str(dest)


# --------------------------------------------------------------------------
# Jobs: one batch per Generate click; one job per API call in the batch.
# --------------------------------------------------------------------------
BATCHES: dict[str, dict] = {}
JOBS: dict[str, dict] = {}
ALLOWED_FILES: set[str] = set()
PROMPT_SUCCESSES: dict[str, int] = {}
# Image prompt key -> {"t2i", "i2i"}: whether successful generations used it without or with reference images.
IMAGE_PROMPT_USES: dict[str, set] = {}
RECORDED_JOBS: set[str] = set()
POOL = ThreadPoolExecutor(max_workers=MAX_PARALLEL, thread_name_prefix="job")


def now() -> float:
    return time.time()


def _record_history(entry: dict, path: Path | None = None) -> None:
    """Add the entry to history.jsonl: `path`, the workspace the batch started in (default: the active one). Its
    success counts only while that workspace is the active one; switching back reads them from the file."""
    path = path or HISTORY
    roots = _history_file_roots(path)
    with _lock:
        try:
            line = history_line(stored_history_entry(entry, roots))
        except PromptFileError as e:  # never write the prompt in plain text when encryption is on
            print("history.jsonl entry not saved:", e, file=sys.stderr)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a") as f:
                f.write(line + "\n")
        ALLOWED_FILES.add(entry["path"])
        if path == HISTORY:
            _count_prompt_success(entry)


def _count_prompt_success(entry: dict) -> None:
    if entry["job"] not in RECORDED_JOBS:
        RECORDED_JOBS.add(entry["job"])
        key = _prompt_key(entry["model"], entry["prompt"])
        PROMPT_SUCCESSES[key] = PROMPT_SUCCESSES.get(key, 0) + 1
        if prompt_kind(entry['model']) == 'image':
            IMAGE_PROMPT_USES.setdefault(key, set()).add("t2i" if _entry_is_t2i(entry) else "i2i")


def _entry_is_t2i(entry: dict) -> bool:
    if entry.get("draft"):
        return not entry["draft"].get("refs")
    sent = entry.get("params") or {}   # older entry: look at the request that was sent
    return not any(k in sent for k in ("image", "images", "reference_images"))


def timing_settings(batch: dict) -> dict:
    """Settings shared by recorded timings and countdown lookup, for every provider/model."""
    p = batch["params"]
    m = MODELS.get(p["model"], {})
    settings = dict(resolution=p.get("resolution"), aspect=p.get("aspect"), options=dict(p.get("options") or {}),
                    refs=len(batch.get("ref_urls") or []))
    if is_video(m):
        settings["duration"] = p.get("duration")
        settings["ref_mode"] = p.get("ref_mode")
    elif m.get("kind") == "audio":
        settings["duration"] = p.get("duration")
    if m.get("sequential"):
        settings["requested_outputs"] = p.get("count", 1)
    return settings


def timing_fields(batch: dict, job: dict, outputs: int) -> dict:
    """How long the generation took and the settings that drive that time, for each history line: `started` is the
    Generate click, `submitted` when the provider accepted the request, `completed` when it reported done (before
    the download). Lines written before these fields existed have none of them."""
    settings = dict(timing_settings(batch), outputs=outputs)
    return dict(started=batch["created"], submitted=job.get("submitted"), completed=job.get("completed"),
                settings=settings)


ARRIVAL_RUNS = 20  # the arrival countdown takes the median of this many latest matching generations


def _time_key(settings: dict) -> tuple:
    """The settings besides the reference count that drive how long a generation takes."""
    # Include every option: quality, variant, complexity, steps, prompt optimization,
    # audio and future provider controls. Never silently pool a new speed control.
    options = json.dumps(settings.get("options") or {}, sort_keys=True, separators=(",", ":"))
    return (settings.get("duration"), settings.get("resolution"), options,
            settings.get("ref_mode"), settings.get("requested_outputs", 1))


def expected_seconds(model: str, settings: dict, entries: list[dict]) -> float | None:
    """How long a generation of `model` with `settings` takes at the provider (submitted to completed): the median of
    the latest ARRIVAL_RUNS recorded runs with the same settings, else with the same settings and the nearest reference
    count, preferring the same aspect within that group, else of the model alone. All provider options, video modes
    and sequential output counts are part of the matching settings. None without timed model history.
    `entries` are history lines in file order; the outputs of one job count once."""
    runs, seen = [], set()
    for e in entries:
        s, c = e.get("submitted"), e.get("completed")
        if e.get("model") != model or not isinstance(s, (int, float)) or not isinstance(c, (int, float)) or c < s:
            continue
        job = (e.get("batch"), e.get("job"))
        if job in seen:
            continue
        seen.add(job)
        runs.append((e.get("settings") or {}, c - s))
    if not runs:
        return None
    key, refs = _time_key(settings), settings.get("refs") or 0
    alike = [(st, t) for st, t in runs if _time_key(st) == key]
    if not alike:
        # Older timings did not record mode or requested output count. Use their
        # matching resolution/options before falling back to the whole model.
        added = ("ref_mode", "requested_outputs")
        alike = [(st, t) for st, t in runs
                 if any(k in settings and k not in st for k in added)
                 and _time_key(dict(st, **{k: settings[k] for k in added if k in settings and k not in st})) == key]
    selected = [(st, t) for st, t in alike if (st.get("refs") or 0) == refs]
    if not selected and alike:
        nearest = min(abs((st.get("refs") or 0) - refs) for st, _ in alike)
        selected = [(st, t) for st, t in alike if abs((st.get("refs") or 0) - refs) == nearest]
    # Aspect can change the pixel count within a resolution tier. Prefer it when
    # available without discarding same-resolution evidence for a new aspect.
    same_aspect = [t for st, t in selected if st.get("aspect") == settings.get("aspect")]
    picked = same_aspect or [t for _, t in selected] or [t for _, t in runs]
    return statistics.median(picked[-ARRIVAL_RUNS:])


def job_expectation(batch: dict) -> float | None:
    """expected_seconds for the batch, read from its workspace's history lines when its job starts. Never fails a job."""
    p = batch["params"]
    settings = timing_settings(batch)
    try:
        entries = [json.loads(line) for line in read_history_lines(strict=False, path=batch.get("history"))]
        return expected_seconds(p["model"], settings, [e for e in entries if isinstance(e, dict)])
    except Exception as e:  # a damaged history line must not stop the generation
        print("arrival estimate skipped:", e, file=sys.stderr)
        return None


def run_job(job: dict) -> None:
    batch = BATCHES[job["batch"]]
    p = batch["params"]
    prompt_rejected = False
    try:
        job.update(status="queued", error=None)
        mod = model_provider(p["model"])
        base, key = provider_access(mod)
        refs = batch["ref_urls"] if hasattr(mod, "upload_bytes") else [inline_ref(r) for r in batch["ref_urls"]]
        path, payload = build_payload(mesh_source(inline_source_video(p, mod), upload=True), refs, job["index"])
        if job.get("resumable") and job.get("request_id"):
            # Already submitted (and paid for) but we lost track while waiting: keep waiting on that same
            # request instead of submitting, and paying for, a second one.
            rid = job["request_id"]
            job["status"] = "running"
        else:
            job.update(status="submitting", request_id=None, resumable=False)
            try:
                rid = mod.submit(http, base, path, payload, key)
            except WSError as e:
                prompt_rejected = e.rejected
                raise
            job.update(request_id=rid, status="running", resumable=True, submitted=now(), completed=None)
        job["expect"] = job_expectation(batch)
        video = is_video(MODELS[p["model"]])
        mesh = MODELS[p['model']].get('kind') == '3d'
        audio = MODELS[p['model']].get('kind') == 'audio'
        deadline = time.monotonic() + (VIDEO_TIMEOUT if video or mesh or audio else JOB_TIMEOUT)
        outputs, errors = [], 0
        while True:
            if time.monotonic() > deadline:
                job["resumable"] = True  # outcome unknown: a retry resumes this request, it does not resubmit
                raise WSError(f"Timed out waiting on {rid}; it may still finish. Check the {mod.DISPLAY_NAME} dashboard.")
            time.sleep(POLL_SECONDS * (2 if video or audio else 1))
            try:
                state, result = mod.poll(http, base, rid, key)
            except WSError as e:
                if e.rejected:
                    prompt_rejected = True
                    job["resumable"] = False  # the provider definitively failed this request
                    raise
                if getattr(e, "resubmit", False):
                    job["resumable"] = False  # the request is gone: a retry submits a new one
                    raise
                errors += 1
                if errors > 5:
                    job["resumable"] = True
                    raise
                continue
            errors = 0
            if state == "completed":
                outputs = result
                job["completed"] = now()  # before the download, so the timing is the provider's alone
                take_draft = getattr(mod, "take_draft", None)
                if take_draft:
                    draft_id = take_draft(rid)
                    if isinstance(draft_id, str) and draft_id:
                        job["draft_id"] = draft_id
                break
        if not outputs:
            what = "3D outputs" if mesh else "video" if video else "audio" if audio else "images"
            raise WSError(f"Completed but returned no {what}.")
        timing = timing_fields(batch, job, len(outputs))
        job["status"] = "downloading"
        out_dir = Path(batch.get("save_dir") or save_dir()).expanduser()
        out_dir.mkdir(parents=True, exist_ok=True)
        files = []
        downloaded = job.setdefault("downloaded", {})
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(batch["created"]))
        if mesh:
            # Keep source names together so glTF/OBJ companion links still resolve.
            out_dir = out_dir / f"{stamp}_{p['model']}_{batch['id']}-{job['index'] + 1}"
            out_dir.mkdir(parents=True, exist_ok=True)
        for i, url in enumerate(outputs):
            previous = downloaded.get(i)
            if previous and previous["url"] == url and Path(previous["path"]).is_file():
                files.append(previous["path"])
                job["files"] = files.copy()
                continue
            ext = Path(urlparse(url).path).suffix.lower() or ('.glb' if mesh else '.mp3' if audio else ".mp4" if video else "." + (p.get("format") or "png").replace("jpeg", "jpg"))
            dest = out_dir / f"{stamp}_{p['model']}_{batch['id'][:4]}-{job['index'] + 1}" \
                             f"{'' if len(outputs) == 1 else f'-{i + 1}'}{ext}"
            if mesh:
                name = unquote(urlparse(url).path).rsplit('/', 1)[-1]
                name = re.sub(r'[\\/:\x00-\x1f]', '_', name)
                dest = out_dir / (name if name not in ('', '.', '..') and Path(name).suffix else f'output-{i + 1}{ext}')
            n = 1
            while dest.exists():
                dest = dest.with_name(f"{dest.stem}_{n}{dest.suffix}")
                n += 1
            for attempt in range(3):
                if hasattr(mod, "fetch_output"):   # results the provider delivers itself, not as download URLs
                    st, blob = mod.fetch_output(http, base, url, key, timeout=900 if video or audio else 300)
                else:
                    st, blob = http("GET", url, timeout=900 if video or audio else 300)
                if st == 200:
                    break
                time.sleep(2)
            else:
                noun = "3D output" if mesh else "Video" if video else "Audio" if audio else "Image"
                raise WSError(f"{noun} download failed (HTTP {st}).")
            if not video and not mesh and not audio:  # some viewers show C2PA's embedded preview instead of the image
                blob = strip_c2pa(blob)
            dest.write_bytes(blob)
            files.append(str(dest))
            if mod.URL_TTL:  # a hosted URL that later batches can reuse as a reference
                remember_url("file:" + str(dest), url)
            record = dict(path=str(dest), batch=batch["id"], job=job["id"], model=p["model"],
                          prompt=p["prompt"], created=now(), params={k: v for k, v in payload.items() if k not in REF_FIELDS},
                          draft=draft_of(batch), **timing)
            if mesh:
                record["kind"] = "3d"
            elif audio:
                record["kind"] = "audio"
            if job.get("draft_id"):
                record["draft_id"] = job["draft_id"]
            _record_history(record, batch.get("history"))
            downloaded[i] = {"url": url, "path": str(dest)}
            job["files"] = files.copy()
        job.update(status="done", files=files, resumable=False)
    except Exception as e:
        if getattr(e, "resubmit", False):  # e.g. a result lost before it was saved: a retry submits a new request
            job["resumable"] = False
        if prompt_rejected:
            try:
                record_prompt_rejection(p["model"], p["prompt"], batch.get("prompt_rejections"))
            except OSError as err:
                print(f"Could not save prompt rejection count: {err}", file=sys.stderr)
        job.update(status="failed", error=str(e))


def start_batch(p: dict) -> dict:
    m = MODELS.get(p.get("model"))
    if not m:
        raise ValueError("Unknown model.")
    if m.get("prompt_optional") and "prompt" not in p:
        p = {**p, "prompt": ""}
    if m.get("catalog_endpoints"):
        mode = ref_mode(p)
        limit = provider.mode_image_limit(m, mode)
        if len(p.get("refs") or []) > limit:
            raise ValueError(f"{m['label']} takes no images in {provider.MODE_NAMES[mode]} mode." if not limit else
                             f"{m['label']} accepts at most {limit} images in {provider.MODE_NAMES[mode]} mode.")
        if m.get("explicit_modes") and mode == "frames" and 0 not in ref_tags.sent_slots(p.get("refs"), limit):
            raise ValueError("Add a source image in reference slot 1.")
    # Kling frames compact occupied slots, so a picture in slot 2 with slot 1 empty would be sent as the start.
    if m.get("video_style") == "kling45" and ref_mode(p) == "frames" and 0 not in ref_tags.sent_slots(p.get("refs"), m["max_refs"]):
        raise ValueError("Add a source image in reference slot 1.")
    if m.get("needs_image"):
        if not any((r.get("url") or "").strip() or r.get("file") or r.get("data") for r in p.get("refs") or []):
            place = "first-frame image" if is_video(m) else "source image"
            raise ValueError(f"{m['label']} needs a {place}: put one in the first reference slot.")
        if not is_video(m) and len(p.get("refs") or []) > m["max_refs"]:
            if m["max_refs"] == 1:
                raise ValueError(f"{m['label']} accepts exactly one source image.")
            raise ValueError(f"{m['label']} accepts at most {m['max_refs']} reference images.")
    requires_prompt = not m.get("needs_image") or m.get("image_style") == "ideogram46" or m.get("prompt_required")
    if requires_prompt and not m.get("prompt_optional") and not (p.get("prompt") or "").strip():
        raise ValueError("Prompt is required.")
    missing = ref_tags.missing_tags(p.get("prompt") or "", ref_tags.sent_slots(p.get("refs"), m["max_refs"]))
    if missing:
        join = lambda xs: ", ".join(xs[:-1]) + " and " + xs[-1] if len(xs) > 1 else xs[0]
        raise ValueError(f"The prompt names {join([f'@image {n}' for n in missing])}, but reference slot"
                         f"{'s' if len(missing) > 1 else ''} {join([str(n) for n in missing])} "
                         f"{'have' if len(missing) > 1 else 'has'} no image.")
    n = checked_count(m, p.get("count", 1))
    if (m.get('kind') == '3d' or m.get('no_prompt') or m.get("prompt_required") or m.get("default_mode")
            or m.get("image_style") in ("kling-long", "ideogram46", "nb3")):
        # Validate before uploads, queueing and any paid request.
        placeholder_refs = ["https://example.com/reference.png"] * len(p.get("refs") or [])
        build_payload(mesh_source(p), placeholder_refs, 0)
        if m.get("explicit_modes") and n > 1 and p.get("seed") not in (None, "", -1, "-1"):
            build_payload(p, placeholder_refs, n - 1)
    provider_access(model_provider(m))
    bid = uuid.uuid4().hex[:8]
    n_jobs = 1 if m.get("sequential") else n
    batch = dict(id=bid, created=now(), params=p, ref_urls=[], uploaded=[], jobs=[], model=p["model"],
                 prompt=p["prompt"], accepted_generations=n,
                 # the workspace it started in: its results and files stay there if the user switches meanwhile
                 history=HISTORY, prompt_rejections=PROMPT_REJECTIONS, save_dir=save_dir())
    BATCHES[bid] = batch
    for i in range(n_jobs):
        job = dict(id=f"{bid}-{i + 1}", batch=bid, index=i, status="preparing", error=None, files=[], request_id=None)
        batch["jobs"].append(job["id"])
        JOBS[job["id"]] = job

    def go():
        if not resolve_refs(batch):
            return
        for jid in batch["jobs"]:
            JOBS[jid]["status"] = "queued"  # references ready; waiting for a free worker slot
            POOL.submit(run_job, JOBS[jid])

    threading.Thread(target=go, daemon=True).start()
    return batch


_BATCH_LOCKS: dict[str, threading.Lock] = {}


# ---- Options → Download folder → Browse: the system's own folder dialog ----
# The browser cannot hand the page a folder path, so the server opens the dialog. It opens on the download folder,
# or on the program folder when that folder is missing (a fresh install, or a disconnected drive).

_WINDOWS_FOLDER_DIALOG = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Windows.Forms
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class MondoFolderDialog {
  [ComImport, Guid("DC1C5A9C-E88A-4dde-A5A1-60F82A20AEF7")] class FileOpenDialog {}
  [ComImport, Guid("42f85136-db7e-439c-85f1-e4075d135fc8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IFileDialog {
    [PreserveSig] int Show(IntPtr parent);
    void SetFileTypes(uint count, IntPtr specs);
    void SetFileTypeIndex(uint index);
    void GetFileTypeIndex(out uint index);
    void Advise(IntPtr events, out uint cookie);
    void Unadvise(uint cookie);
    void SetOptions(uint options);
    void GetOptions(out uint options);
    void SetDefaultFolder(IShellItem item);
    void SetFolder(IShellItem item);
    void GetFolder(out IShellItem item);
    void GetCurrentSelection(out IShellItem item);
    void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string name);
    void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string name);
    void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string title);
    void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string text);
    void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string label);
    void GetResult(out IShellItem item);
  }
  [ComImport, Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellItem {
    void BindToHandler(IntPtr pbc, ref Guid bhid, ref Guid riid, out IntPtr ppv);
    void GetParent(out IShellItem item);
    void GetDisplayName(uint sigdn, [MarshalAs(UnmanagedType.LPWStr)] out string name);
  }
  [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
  static extern void SHCreateItemFromParsingName(string path, IntPtr pbc, ref Guid riid, out IShellItem item);
  public static string Pick(IntPtr owner, string start, string title) {
    IFileDialog d = (IFileDialog)new FileOpenDialog();
    d.SetOptions(0x20 | 0x40);  // pick folders, file-system folders only
    d.SetTitle(title);
    try { Guid iid = typeof(IShellItem).GUID; IShellItem s; SHCreateItemFromParsingName(start, IntPtr.Zero, ref iid, out s); d.SetFolder(s); } catch {}
    if (d.Show(owner) != 0) return "";
    IShellItem r; d.GetResult(out r); string path; r.GetDisplayName(0x80058000, out path); return path;
  }
}
'@
$owner = New-Object System.Windows.Forms.Form -Property @{TopMost = $true; ShowInTaskbar = $false; Opacity = 0; Width = 1; Height = 1; StartPosition = 'CenterScreen'}
$owner.Show(); $owner.Activate()
$picked = [MondoFolderDialog]::Pick($owner.Handle, __START__, __TITLE__)
$owner.Close()
[Console]::Out.Write($picked)
"""


def _ps_quote(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def folder_dialog_start(path: str = "") -> Path:
    """Where the folder dialog opens: `path` (default: the saved download folder) when it exists, else the program
    folder. Never anywhere else, so the dialog does not open on a folder the user did not choose."""
    p = Path(path or load_config()["download_dir"]).expanduser()
    return p if p.is_absolute() and p.is_dir() else APP


def _is_wsl() -> bool:
    import platform
    return sys.platform.startswith("linux") and "microsoft" in platform.uname().release.lower()


def folder_dialog_command(start: Path, title: str, system: str, has=None) -> list[str] | None:
    """The command that shows the folder dialog on `system` ("windows", "wsl", "mac", "linux") and prints the chosen
    folder, or None when this computer has no folder dialog. `start` is already in the system's own path form
    (a Windows path on WSL). `has(name)` says whether a program is installed."""
    import shutil
    has = has or shutil.which
    if system in ("windows", "wsl"):
        script = _WINDOWS_FOLDER_DIALOG.replace("__START__", _ps_quote(str(start))).replace("__TITLE__", _ps_quote(title))
        encoded = base64.b64encode(script.encode("utf-16-le")).decode()
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-EncodedCommand", encoded]
    if system == "mac":
        return ["osascript", "-e", "on run argv",
                "-e", "return POSIX path of (choose folder with prompt (item 2 of argv) default location (POSIX file (item 1 of argv)))",
                "-e", "end run", str(start), title]
    if has("zenity"):
        return ["zenity", "--file-selection", "--directory", "--title", title, "--filename", str(start).rstrip("/") + "/"]
    if has("kdialog"):
        return ["kdialog", "--title", title, "--getexistingdirectory", str(start)]
    return None


_folder_dialog_lock = threading.Lock()


def choose_folder(path: str = "", title: str = "Choose a download folder") -> str | None:
    """Show the system's folder dialog and return the chosen folder, or None when the user cancels.
    Raises ValueError when a dialog is already open or this computer has none."""
    import subprocess
    title = " ".join(str(title).split())[:120] or "Choose a download folder"
    system = "windows" if sys.platform == "win32" else "mac" if sys.platform == "darwin" else "wsl" if _is_wsl() else "linux"
    start = folder_dialog_start(path)
    if system == "wsl":
        start = subprocess.run(["wslpath", "-w", str(start)], capture_output=True, text=True, check=True).stdout.strip()
    cmd = folder_dialog_command(start, title, system)
    if not cmd:
        raise ValueError("This computer has no folder dialog. Install zenity, or type the folder.")
    if not _folder_dialog_lock.acquire(blocking=False):
        raise ValueError("The folder dialog is already open.")
    try:
        run = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    finally:
        _folder_dialog_lock.release()
    if run.returncode and system in ("windows", "wsl"):  # the other dialogs exit 1 on Cancel
        raise ValueError("The folder dialog failed to open.")
    out = run.stdout.strip()
    if not out:
        return None
    if system == "wsl":
        out = subprocess.run(["wslpath", "-u", out], capture_output=True, text=True, check=True).stdout.strip()
    return out.rstrip("/") if len(out) > 1 else out


def list_folders(path: str = "") -> dict:
    """The folders inside `path` (default: the download folder, else the home folder), for Browse on another device,
    where the system dialog would open on this computer instead. A path that does not exist yet lists its nearest
    existing parent. Hidden folders and ones that cannot be read are left out.
    Returns {path, parent (None at the top), folders: [{name, path}] sorted by name}."""
    p = Path(path or load_config()["download_dir"] or "~").expanduser()
    p = p if p.is_absolute() else Path.home() / p
    p = Path(os.path.abspath(p))
    while not p.is_dir() and p != p.parent:
        p = p.parent
    folders = []
    try:
        for e in os.scandir(p):
            try:
                if not e.name.startswith(".") and e.is_dir() and os.access(e.path, os.R_OK | os.X_OK):
                    folders.append({"name": e.name, "path": str(p / e.name)})
            except OSError:
                pass
    except OSError:
        pass
    folders.sort(key=lambda f: f["name"].casefold())
    return {"path": str(p), "parent": None if p == p.parent else str(p.parent), "folders": folders}


# --------------------------------------------------------------------------
# The folder button on a result tile: opens this computer's folder window on the output, with the file selected.
# Windows and WSL go through explorer's /select switch, both through the same base64-encoded PowerShell script the
# folder dialog uses, so the path never passes through a shell's quoting or cmd's %NAME% expansion.
# --------------------------------------------------------------------------
_REVEAL_PS = """$p = __PATH__
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = 'explorer.exe'
$psi.Arguments = ('/select,"{0}"' -f $p)
[void][System.Diagnostics.Process]::Start($psi)"""


def _reveal_ps(path: str) -> list[str]:
    """powershell.exe running the explorer /select script for a Windows path, base64-encoded so no shell quotes it."""
    script = _REVEAL_PS.replace("__PATH__", _ps_quote(path))
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
            base64.b64encode(script.encode("utf-16-le")).decode()]


def reveal_command(file: str, system: str | None = None, has=None) -> tuple[list[str], bool] | None:
    """The command that shows `file` in this computer's folder window with it selected, as (command, shell), or None
    when this computer has no folder window. `system` is "windows", "wsl", "mac" or "linux" (default: detected here);
    `has(name)` says whether a program is installed (default: shutil.which)."""
    import shutil
    import subprocess
    system = system or ("windows" if sys.platform == "win32" else "mac" if sys.platform == "darwin"
                        else "wsl" if _is_wsl() else "linux")
    has = has or shutil.which
    path = Path(file)
    if system == "windows":
        return _reveal_ps(str(path)), False
    if system == "wsl":
        win = subprocess.run(["wslpath", "-w", str(path)], capture_output=True, text=True, check=True).stdout.strip()
        return _reveal_ps(win), False
    if system == "mac":
        return ["open", "-R", str(path)], False
    for exe, args in (("nautilus", ["--select", str(path)]), ("dolphin", ["--select", str(path)]),
                      ("caja", ["--select", path.as_uri()])):   # caja selects from 1.26 on, with a file URI
        if has(exe):
            return [exe, *args], False
    for exe in ("thunar", "nemo", "pcmanfm", "xdg-open"):   # these open the folder; none of them selects a file
        if has(exe):
            return [exe, str(path.parent)], False
    return None


def reveal_file(file: str) -> None:
    """Open this computer's folder window on `file`, with the file selected. Raises ValueError when `file` is not one
    of the generated outputs or this computer has no folder window."""
    with _lock:
        job = next((j for j in JOBS.values() if file in j["files"]), None)
        if not job or not safe_image_path(file):
            raise ValueError("That file is not one of the generated images or videos.")
    cmd = reveal_command(file)
    if cmd is None:
        raise ValueError("This computer has no folder window to open.")
    command, shell = cmd
    import subprocess
    proc = subprocess.Popen(command, shell=shell, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if proc.wait():   # the helper's own exit: a failed start is reported to the page instead of a silent ok
        raise ValueError("The folder window did not open on this computer.")


# --------------------------------------------------------------------------
# Backup and restore (Options → Backup): one zip of the user's own files, never the generated images and videos.
# The zip holds config.json, the main workspace's prompt, rejection and history files, refurls.json,
# model_updates.json, every file in secrets/, and each other workspace's four files under workspace-files/<id>/.
# A password protects it with AES-256 (backup.py). Restore checks the whole zip before changing anything, sets the
# current files aside while it puts the new ones in place, and puts them back if any step fails.
# --------------------------------------------------------------------------
BACKUP_MANIFEST = "mondocraft-backup.json"
BACKUP_WS_DIR = "workspace-files"
_SECRET_NAME = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}$")
_WS_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_SCRATCH_SUFFIXES = (".tmp", ".restore-new", ".restore-old")


def _backup_main_files() -> dict[str, Path]:
    """Zip name → path of the files outside secrets/ that belong to the program folder."""
    main = workspace_paths(workspaces()[0])
    return {"config.json": CONFIG, **{p.name: p for p in main.values()},
            "refurls.json": REFURLS, "model_updates.json": MODEL_UPDATES_FILE}


def _secrets_dir() -> Path:
    return APP / "secrets"


def _secret_files() -> dict[str, Path]:
    d = _secrets_dir()
    if not d.is_dir():
        return {}
    return {f"secrets/{p.name}": p for p in sorted(d.iterdir())
            if p.is_file() and _SECRET_NAME.match(p.name) and not p.name.endswith(_SCRATCH_SUFFIXES)}


def backup_files() -> dict[str, bytes]:
    """Every file a backup holds, zip name → bytes, the manifest first. Files that do not exist are left out."""
    with _lock:
        files: dict[str, bytes] = {}
        paths = {**_backup_main_files(), **_secret_files()}
        for w in workspaces()[1:]:
            if _WS_ID.match(w["id"]):
                paths.update({f"{BACKUP_WS_DIR}/{w['id']}/{p.name}": p for p in workspace_paths(w).values()})
        for name, p in paths.items():
            try:
                files[name] = p.read_bytes()
            except FileNotFoundError:
                pass
    manifest = {"app": "Mondocraft", "format": 1, "version": app_version(),
                "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "files": sorted(files)}
    return {BACKUP_MANIFEST: json.dumps(manifest, indent=2).encode(), **files}


def make_backup(password: str | None = None) -> dict:
    """Write the backup zip into the Download folder, or the program folder when the Download folder cannot be
    written. Returns {"path": the zip's path}."""
    import backup
    if password is not None and not isinstance(password, str):
        raise ValueError("The password must be text.")
    data = backup.write_zip(backup_files(), password or None)
    name = f"mondocraft-backup-{time.strftime('%Y-%m-%d_%H%M%S')}.zip"
    for folder in (Path(load_config()["download_dir"]).expanduser(), APP):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            out = folder / name
            _write_private(out, data)
            return {"path": str(out)}
        except OSError:
            continue
    raise ValueError("The backup could not be written.")


# --------------------------------------------------------------------------
# Workspace ZIP export (Options → Prompt catalog → Workspace → Export): one workspace and its saved prompts, for
# sending to co-workers. Never API keys, secrets, global settings or other workspaces. Prompt files go in as plain
# text (an encrypted workspace's key is not exported). History paths become relative ("downloads/<name>"), so no
# absolute local path leaves the computer; the outputs themselves go in byte for byte only with "Include downloads".
# --------------------------------------------------------------------------
WORKSPACE_ZIP_MANIFEST = "mondocraft-workspace.json"
WORKSPACE_ZIP_FORMAT = 1
WORKSPACE_ZIP_DOWNLOADS = "downloads"
_ABS_PATH = re.compile(r"^(?:/|[A-Za-z]:[\\/]|\\\\)")


def _workspace_files_now(wid: str) -> tuple[dict, dict[str, Path]]:
    """The workspace and its four files; the active one's are the files in use now."""
    ws = next((w for w in workspaces() if w["id"] == wid), None)
    if ws is None:
        raise ValueError("No such workspace.")
    return ws, next(p for w, p in zip(workspaces(), all_workspace_paths()) if w["id"] == wid)


def _zip_output_names(paths: list[str]) -> dict[str, str]:
    """Absolute output path → its name inside the zip's downloads folder, kept unique."""
    out, used = {}, set()
    for p in paths:
        if p in out:
            continue
        name = re.split(r"[\\/]", p)[-1] or "file"
        stem, dot, ext = name.rpartition(".")
        stem, ext = (stem, dot + ext) if dot and stem else (name, "")
        n, cand = 1, name
        while cand.casefold() in used:
            n += 1
            cand = f"{stem} ({n}){ext}"
        used.add(cand.casefold())
        out[p] = f"{WORKSPACE_ZIP_DOWNLOADS}/{cand}"
    return out


def _portable_entry(entry: dict, inside: dict[str, str], roots: dict[str, Path]) -> dict:
    """A resolved history entry as the zip holds it: an output in the zip by its zip name ("downloads/<name>"), any
    other path inside a root as "{root}/rel", anything else by its file name. No absolute local path is kept."""
    def portable(s):
        if not _ABS_PATH.match(s):
            return None
        if s in inside:
            return inside[s]
        hit = _rooted(s, roots)
        return f"{{{hit[0]}}}/{hit[1]}" if hit else re.split(r"[\\/]", s)[-1]
    return _walk_paths({k: v for k, v in entry.items() if k != "roots"}, portable)


def workspace_export_files(wid: str, include_downloads: bool = False) -> tuple[dict[str, bytes], dict[str, Path]]:
    """The zip's text files (name → bytes, the manifest first) and, with `include_downloads`, its outputs (zip name →
    path on disk). Prompt files are decrypted; files the workspace does not have are left out."""
    with _lock:
        ws, paths = _workspace_files_now(wid)
        texts: dict[str, bytes] = {}
        for key in ("prompts", "remix_rejections", "prompt_rejections"):
            try:
                texts[WORKSPACE_FILES[key]] = read_prompt_file(paths[key]).encode()
            except FileNotFoundError:
                pass
        entries = history_entries(paths["history"], strict=True)
        roots = history_roots(ws)
    outputs = [e["path"] for e in entries if isinstance(e.get("path"), str) and _ABS_PATH.match(e["path"])]
    names = _zip_output_names(outputs)
    files = {}
    if include_downloads:
        files = {zname: Path(p) for p, zname in names.items() if Path(p).is_file()}
    inside = {p: zname for p, zname in names.items() if zname in files}
    if entries:
        texts[WORKSPACE_FILES["history"]] = "".join(
            json.dumps(_portable_entry(e, inside, roots)) + "\n" for e in entries).encode()
    manifest = {"app": "Mondocraft", "kind": "workspace", "format": WORKSPACE_ZIP_FORMAT, "version": app_version(),
                "created": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "workspace": {"name": ws["name"], "theme": ws["theme"]},
                "downloads": bool(include_downloads), "files": sorted([*texts, *files]),
                # where each output in the zip sits relative to a root, for an import that leaves the outputs out
                "paths": {zname: f"{{{hit[0]}}}/{hit[1]}" for p, zname in inside.items()
                          if (hit := _rooted(p, roots))}}
    return {WORKSPACE_ZIP_MANIFEST: json.dumps(manifest, indent=2).encode(), **texts}, files


def _zip_file_stem(name: str) -> str:
    return re.sub(r"[^\w-]+", "-", name, flags=re.UNICODE).strip("-")[:40] or "workspace"


def export_workspace(wid, include_downloads=False) -> dict:
    """Write the workspace zip into the Download folder, or the program folder when the Download folder cannot be
    written. Outputs are stored unchanged (no recompression). Returns {"path": the zip's path}."""
    import zipfile
    if not isinstance(wid, str):
        raise ValueError("No such workspace.")
    texts, outputs = workspace_export_files(wid, include_downloads is True)
    ws, _ = _workspace_files_now(wid)
    name = f"mondocraft-workspace-{_zip_file_stem(ws['name'])}-{time.strftime('%Y-%m-%d_%H%M%S')}.zip"
    stamp = time.localtime()[:6]
    for folder in (Path(load_config()["download_dir"]).expanduser(), APP):
        out = folder / name
        tmp = out.with_suffix(".zip.tmp")
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(tmp, "w") as z:
                for zname, data in texts.items():
                    info = zipfile.ZipInfo(zname, stamp)
                    info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o100600 << 16
                    z.writestr(info, data, compresslevel=9)
                for zname, src in outputs.items():
                    z.write(src, zname, compress_type=zipfile.ZIP_STORED)
            os.chmod(tmp, 0o600)
            tmp.replace(out)
            return {"path": str(out)}
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            continue
    raise ValueError("The workspace could not be exported.")


# --------------------------------------------------------------------------
# Workspace ZIP import (Options → Prompt catalog → Workspace → Import). The whole zip is checked before any file is
# written. "new" adds it as a new workspace and switches to it; "replace" puts its files in place of a chosen
# workspace's; "update" merges it into a chosen workspace, adding only what that workspace lacks. Prompt files are written encrypted when prompt
# encryption is on. Outputs go byte for byte into the workspace folder's downloads subfolder, never over an existing
# file, and the history's "downloads/<name>" paths point at them.
# --------------------------------------------------------------------------
WORKSPACE_IMPORT_MODES = ("new", "replace", "update")
_ZIP_OUTPUT_NAME = re.compile(r'^[^\\/:*?"<>|\x00-\x1f]{1,255}$')


def read_workspace_zip(data: bytes, staged=None) -> dict:
    """Validate a workspace completely, keeping text, history and indexes on disk."""
    files = staged if staged is not None else backup.read_zip(data)
    store = staged.store if staged is not None else None
    outputs = store.mapping() if store else {}
    paths = store.mapping() if store else {}
    history = store.sequence() if store else []
    texts, manifest, count = {}, {}, 0
    raw_manifest = files.get(WORKSPACE_ZIP_MANIFEST, b'')
    if isinstance(raw_manifest, bytes):
        raw_manifest = raw_manifest.decode()
    try:
        with archive_stream.text_stream(raw_manifest) as stream:
            reader = archive_stream.JSONReader(stream)
            for key in reader.fields():
                if key in ('app', 'kind', 'format'):
                    manifest[key] = reader.value()
                elif key == 'workspace':
                    ws_info = {}
                    if reader.peek() == '{':
                        for field in reader.fields():
                            if field in ('name', 'theme'):
                                ws_info[field] = reader.value()
                            else:
                                reader.skip()
                    else:
                        reader.skip()
                    manifest[key] = ws_info
                elif key == 'paths':
                    paths = store.mapping() if store else {}
                    if reader.peek() == '{':
                        for name in reader.fields():
                            root = reader.value()
                            if isinstance(root, str) and _ROOTED.match(root):
                                paths[name] = root
                    else:
                        reader.skip()
                else:
                    reader.skip()
            reader.finish()
    except (ValueError, UnicodeError):
        raise ValueError("The file is not a Mondocraft workspace zip.") from None
    if manifest.get('app') != 'Mondocraft' or manifest.get('kind') != 'workspace':
        raise ValueError("The file is not a Mondocraft workspace zip.")
    if not isinstance(manifest.get('format'), int) or manifest['format'] > WORKSPACE_ZIP_FORMAT:
        raise ValueError("The zip comes from a newer Mondocraft. Update Mondocraft, then import it.")
    for name, raw in files.items():
        if name == WORKSPACE_ZIP_MANIFEST:
            continue
        head, _, tail = name.partition('/')
        if head == WORKSPACE_ZIP_DOWNLOADS and _ZIP_OUTPUT_NAME.match(tail) and tail.strip('. ') and not tail.startswith(' '):
            outputs[name] = raw
            continue
        if name not in WORKSPACE_FILES.values():
            raise ValueError(f"The zip holds a file Mondocraft does not import: {name}")
        value = raw.decode() if isinstance(raw, bytes) else raw
        try:
            if name == WORKSPACE_FILES['history']:
                with archive_stream.text_stream(value) as stream:
                    for line in stream:
                        if line.strip():
                            entry = json.loads(line)
                            if not isinstance(entry, dict):
                                raise ValueError
                            history.append(entry)
            elif name == WORKSPACE_FILES['prompts']:
                count = sum(1 for _ in archive_stream.json_array(value))
            else:
                archive_stream.validate(value)
        except (ValueError, UnicodeError):
            raise ValueError(f"The zip's {name} cannot be read.") from None
        texts[name] = value
    filtered = store.mapping() if store else {}
    for name, root in paths.items():
        if name in outputs:
            filtered[name] = root
    paths = filtered
    ws = manifest.get('workspace') if isinstance(manifest.get('workspace'), dict) else {}
    return {'workspace': {'name': ws.get('name'), 'theme': _ws_theme(ws.get('theme'))},
            'texts': texts, 'history': history, 'outputs': outputs, 'paths': paths,
            'prompt_count': count, 'store': store,
            'directory': next(iter(files.values())).parent if store else None}


def _archive_temp(checked, label):
    path = checked['directory'] / (label + '-' + uuid.uuid4().hex)
    private_files.stage(path, b'', checked['directory'])
    return path


def _archive_plain(path, checked):
    """Read an existing encrypted catalog into a private, disk-backed plaintext stage."""
    with path.open('rb') as stream:
        encrypted = stream.read(len(PROMPT_MAGIC)) == PROMPT_MAGIC
    if not encrypted:
        return path
    target = _archive_temp(checked, 'plain')
    try:
        archive_stream.fernet_decrypt_file(path, target, _prompt_file_key(), PROMPT_MAGIC)
    except Exception as exc:
        from cryptography.fernet import InvalidToken
        if isinstance(exc, InvalidToken):
            raise PromptFileError(f"{path.name} does not match secrets/prompts.key.") from None
        raise
    return target


def _write_archive_text(path, value, encrypt=True):
    if not isinstance(value, Path):
        return write_prompt_file(path, value) if encrypt else _write_private(path, value.encode())
    if encrypt and prompts_encrypted():
        target = value.with_name('encrypted-' + uuid.uuid4().hex)
        private_files.stage(target, b'', value.parent)
        try:
            archive_stream.fernet_encrypt_file(value, target, _prompt_file_key(create=True), PROMPT_MAGIC)
            _write_private(path, target)
        finally:
            target.unlink(missing_ok=True)
    else:
        _write_private(path, value)


def _free_ws_name(name, spaces: list[dict]) -> str:
    """The zip's workspace name, or "Name (2)" and so on when a workspace already has it."""
    try:
        base = _clean_ws_name(name)
    except ValueError:
        base = "Imported workspace"
    names = {w["name"].lower() for w in spaces}
    cand, n = base, 2
    while cand.lower() in names:
        suffix = f" ({n})"
        cand, n = base[:60 - len(suffix)].rstrip() + suffix, n + 1
    return cand


def _free_ws_folder(folder: str | None, name: str, spaces: list[dict]) -> Path:
    """The chosen folder (blank: workspaces/<name>), or "<folder>-2" and so on when another workspace uses it or it
    already holds a workspace's files."""
    base = Path(os.path.abspath(_ws_path(folder.strip()))) if folder and folder.strip() else WORKSPACES_DIR / _ws_slug(name)
    taken = {Path(os.path.abspath(w["folder"])) for w in spaces}
    cand, n = base, 2
    while cand in taken or any((cand / f).exists() for f in WORKSPACE_FILES.values()):
        cand, n = base.with_name(f"{base.name}-{n}"), n + 1
    return cand


def _free_file(folder: Path, name: str, used: set[Path]) -> Path:
    stem, dot, ext = name.rpartition(".")
    stem, ext = (stem, dot + ext) if dot and stem else (name, "")
    cand, n = folder / name, 2
    while cand.exists() or cand in used:
        cand, n = folder / f"{stem} ({n}){ext}", n + 1
    return cand


def _imported_entry(entry: dict, places: dict[str, str], where: dict[str, str]) -> dict:
    """A zip history entry with each output in the zip ("downloads/<name>", also after "file:") pointing at its
    imported file, or, when it was left out, at its place relative to a root ("{save}/<name>") so the output is found
    once it is there."""
    return _walk_paths(entry, lambda s: places.get(s) or where.get(s))


def _new_workspace_roots(folder: Path) -> dict[str, Path]:
    return history_roots({"main": os.path.abspath(folder) == str(APP), "folder": str(folder), "save_dir": ""})


def _write_workspace_files(folder: Path, checked: dict, files: dict[str, Path] | None = None,
                           keep_history: list[dict] = (), roots: dict[str, Path] | None = None) -> list[Path]:
    """Write the zip's prompt files and history (to `files`, default the four files in `folder`) and its outputs
    (into `folder`'s downloads subfolder); returns every file written. `keep_history` entries go first in the history,
    unchanged. Any failure removes the files written so far."""
    files = files or {key: folder / name for key, name in WORKSPACE_FILES.items()}
    store = checked.get('store')
    written = store.sequence() if store else []
    try:
        places = store.mapping() if store else {}
        if checked["outputs"]:
            out_dir = folder / WORKSPACE_ZIP_DOWNLOADS
            out_dir.mkdir(parents=True, exist_ok=True)
            for zname, raw in checked["outputs"].items():
                dest = _free_file(out_dir, zname.partition("/")[2], ())
                with open(dest, "xb") as f:   # never over an existing file
                    written.append(dest)
                    backup.copy_value(raw, f)
                places[zname] = str(dest)
        for key in ("prompts", "remix_rejections", "prompt_rejections"):
            text = checked["texts"].get(WORKSPACE_FILES[key])
            if text is None:
                continue
            path = files[key]
            written.append(path)
            if key == "prompt_rejections":   # counts keyed by hashes: always plain, as the program writes it
                _write_archive_text(path, text, encrypt=False)
            else:
                _write_archive_text(path, text)
        if checked["history"]:
            path = files["history"]
            written.append(path)
            roots = roots or _new_workspace_roots(folder)
            staged_history = _archive_temp(checked, 'history')
            try:
                with staged_history.open('w', encoding='utf-8') as out:
                    for e in keep_history:
                        out.write(history_line(e) + '\n')
                    for e in checked['history']:
                        out.write(history_line(stored_history_entry(
                            _imported_entry(e, places, checked.get('paths') or {}), roots)) + '\n')
                _write_private(path, staged_history)
            finally:
                staged_history.unlink(missing_ok=True)
    except Exception:
        for p in written:
            p.unlink(missing_ok=True)
        raise
    return written


def _replace_workspace(checked: dict, target) -> str:
    """The zip's saved prompts, rejection records and history take the place of the target workspace's (a file the
    zip lacks is removed); the target keeps its name, colour theme and folders. Outputs go into the target folder's
    downloads subfolder. Any failure puts the target's files back as they were. Returns the target's name."""
    with _lock, ExitStack() as rollback:
        ws, files = _workspace_files_now(target if isinstance(target, str) else "")
        folder = APP if ws["main"] else Path(ws["folder"])
        old = rollback.enter_context(_workspace_rollback(files.values()))
        try:
            written = _write_workspace_files(folder, checked, files, roots=history_roots(ws))
        except Exception:
            _put_back(old)
            raise
        try:
            for key, path in files.items():
                if path not in written and path.exists():
                    path.unlink()
        except Exception:
            for p in written:
                p.unlink(missing_ok=True)
            _put_back(old)
            raise
    if ws["id"] == ACTIVE_WORKSPACE:
        reload_workspace()
    return ws["name"]


_COPY_SUFFIX = re.compile(r" \(\d+\)(?=\.[^.]*$|$)")


def _history_identity(value):
    """A history entry with its file paths reduced to bare file names (" (2)" copy suffixes dropped), so the same
    entry matches whether it points into a zip ("downloads/<name>") or at an imported file on disk."""
    if isinstance(value, str):
        prefix, rest = ("file:", value[5:]) if value.startswith("file:") else ("", value)
        if _ABS_PATH.match(rest) or rest.startswith(WORKSPACE_ZIP_DOWNLOADS + "/") or _ROOTED.match(rest):
            return prefix + _COPY_SUFFIX.sub("", re.split(r"[\\/]", rest)[-1])
        return value
    if isinstance(value, dict):
        return {k: _history_identity(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_history_identity(v) for v in value]
    return value


def _merge_rejections(old, new):
    """Remix rejections (kind → drafts, or a plain list) with the zip's records the target lacks; None: nothing new."""
    if isinstance(old, dict) and isinstance(new, dict):
        merged, changed = {k: list(v) if isinstance(v, list) else v for k, v in old.items()}, False
        for kind, drafts in new.items():
            have = merged.setdefault(kind, [])
            if not isinstance(have, list) or not isinstance(drafts, list):
                continue
            for d in drafts:
                if d not in have:
                    have.append(d)
                    changed = True
        return merged if changed else None
    if isinstance(old, list) and isinstance(new, list):
        extra = [d for i, d in enumerate(new) if d not in old and d not in new[:i]]
        return old + extra if extra else None
    return None


def _update_workspace(checked: dict, target) -> dict:
    """Merge catalogs/history/outputs with temporary disk-backed records and indexes."""
    from itertools import chain
    store = checked['store']
    with _lock, ExitStack() as rollback:
        ws, files = _workspace_files_now(target if isinstance(target, str) else '')
        folder = APP if ws['main'] else Path(ws['folder'])
        texts = checked['texts']
        items, added = store.sequence(), store.sequence()
        existing, ids = store.mapping(), store.mapping()
        skipped = 0
        def key(entry):
            return _prompt_key(entry.get('kind', prompt_kind(entry.get('model', ''))), entry['text'])
        if files['prompts'].exists():
            try:
                plain = _archive_plain(files['prompts'], checked)
                for entry in archive_stream.json_array(plain):
                    if not isinstance(entry, dict) or not isinstance(entry.get('text'), str) or \
                            entry.get('kind', prompt_kind(entry.get('model', ''))) not in PROMPT_KINDS:
                        raise ValueError
                    items.append(entry)
                    existing[key(entry)] = True
                    ids[json.dumps(entry.get('id'))] = True
            except (ValueError, UnicodeError):
                raise ValueError("That workspace's prompt catalog is damaged.") from None
        for entry in archive_stream.json_array(texts.get(WORKSPACE_FILES['prompts'], '[]')):
            if not isinstance(entry, dict) or not isinstance(entry.get('text'), str) or \
                    entry.get('kind', prompt_kind(entry.get('model', ''))) not in PROMPT_KINDS:
                continue
            ident = key(entry)
            if ident in existing:
                skipped += 1
                continue
            entry = dict(entry)
            while not entry.get('id') or json.dumps(entry['id']) in ids:
                entry['id'] = uuid.uuid4().hex
            ids[json.dumps(entry['id'])] = True
            entry.setdefault('kind', prompt_kind(entry.get('model', '')))
            existing[ident] = True
            added.append(entry)
        merged = {}
        if added:
            stage = _archive_temp(checked, 'prompts')
            archive_stream.write_array(stage, chain(items, added))
            merged[WORKSPACE_FILES['prompts']] = stage
        name = WORKSPACE_FILES['remix_rejections']
        if name in texts:
            plain = _archive_plain(files['remix_rejections'], checked) if files['remix_rejections'].exists() else None
            stage = _archive_temp(checked, 'rejections')
            combined = archive_stream.merge_rejections(plain, texts[name], stage, store)
            if combined is not None:
                merged[name] = combined
        name = WORKSPACE_FILES['prompt_rejections']
        if name in texts:
            counts = store.mapping()
            if files['prompt_rejections'].exists():
                try:
                    for k, v in archive_stream.json_object(files['prompt_rejections']):
                        counts[k] = v
                except (ValueError, UnicodeError):
                    counts = store.mapping()
            extra = False
            with archive_stream.text_stream(texts[name]) as inp:
                if archive_stream.JSONReader(inp).peek() == '{':
                    for k, v in archive_stream.json_object(texts[name]):
                        if k not in counts:
                            counts[k], extra = v, True
            if extra:
                stage = _archive_temp(checked, 'counts')
                archive_stream.write_object(stage, counts.items())
                merged[name] = stage
        roots = history_roots(ws)
        stored, history, pairs = store.sequence(), store.sequence(), store.sequence()
        seen = store.mapping()
        # Candidate output paths are indexed once, instead of rebuilding a list
        # of every history string for every imported output.
        store.db.execute('CREATE TABLE candidates (name TEXT, path TEXT, PRIMARY KEY(name,path))')
        def candidate(path):
            p = Path(path)
            store.db.execute('INSERT OR IGNORE INTO candidates VALUES (?,?)', (_COPY_SUFFIX.sub('', p.name), str(p)))
        out_dir = folder / WORKSPACE_ZIP_DOWNLOADS
        if out_dir.is_dir():
            for p in out_dir.iterdir():
                if p.is_file():
                    candidate(p)
        for line in iter_history_lines(path=files['history']):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict):
                continue
            local = local_history_entry(entry, roots)
            ident = json.dumps(_history_identity(local), sort_keys=True)
            seen[ident] = len(stored)
            stored.append(entry)
            for text in _strings(local):
                if _ABS_PATH.match(text):
                    candidate(text)
        for entry in checked['history']:
            ident = json.dumps(_history_identity(entry), sort_keys=True)
            if ident in seen:
                if seen[ident] is not None:
                    pairs.append((seen[ident], entry))
                continue
            seen[ident] = None
            history.append(entry)
        old_files = rollback.enter_context(_workspace_rollback(files.values()))
        copied, places = store.sequence(), store.mapping()
        try:
            for zname, raw in checked['outputs'].items():
                have = None
                want = _COPY_SUFFIX.sub('', zname.partition('/')[2])
                size = raw.stat().st_size
                for (text,) in store.db.execute('SELECT path FROM candidates WHERE name=?', (want,)):
                    p = Path(text)
                    try:
                        if p.is_file() and p.stat().st_size == size and _same_archive_bytes(p, raw):
                            have = str(p)
                            break
                    except OSError:
                        continue
                if have is None:
                    out_dir.mkdir(parents=True, exist_ok=True)
                    dest = _free_file(out_dir, zname.partition('/')[2], ())
                    with dest.open('xb') as out:
                        copied.append(dest)
                        backup.copy_value(raw, out)
                    have = str(dest)
                    candidate(dest)
                places[zname] = have
            relinked = False
            for i, entry in pairs:
                old = local_history_entry(stored[i], roots)
                fixed = _relink(old, {z: places[z] for z in set(_strings(entry)) if z in places})
                if fixed != old:
                    relinked = True
                    stored[i] = stored_history_entry(fixed, roots)
            if merged:
                _write_workspace_files(folder, {'texts': merged, 'history': [], 'outputs': {}}, files)
            if history or relinked:
                stage = _archive_temp(checked, 'merged-history')
                with stage.open('w', encoding='utf-8') as out:
                    for entry in stored:
                        out.write(history_line(entry) + '\n')
                    for entry in history:
                        out.write(history_line(stored_history_entry(
                            _imported_entry(entry, places, checked['paths']), roots)) + '\n')
                _write_private(files['history'], stage)
        except Exception:
            for p in copied:
                p.unlink(missing_ok=True)
            _put_back(old_files)
            raise
    if ws['id'] == ACTIVE_WORKSPACE and (merged or history or relinked or copied):
        reload_workspace()
    return {'name': ws['name'], 'added': len(added), 'skipped': skipped, 'outputs': len(copied)}


def _same_file(out_dir: Path, zname: str, raw: bytes | Path, entries: list[dict]) -> str | None:
    """The path of a file the workspace already has with exactly these bytes and this output's name (or a " (2)"
    copy of it): in its downloads subfolder or named in its history. None when it has none."""
    name = zname.partition("/")[2]
    want = _COPY_SUFFIX.sub("", name)
    size = raw.stat().st_size if isinstance(raw, Path) else len(raw)
    cands = [p for p in out_dir.iterdir() if p.is_file()] if out_dir.is_dir() else []
    cands += [Path(t) for e in entries for t in _strings(e) if _ABS_PATH.match(t)]
    for p in cands:
        try:
            if _COPY_SUFFIX.sub("", p.name) == want and p.is_file() and p.stat().st_size == size \
                    and _same_archive_bytes(p, raw):
                return str(p)
        except OSError:
            continue
    return None


def _same_archive_bytes(path, raw):
    with path.open('rb') as left, (raw.open('rb') if isinstance(raw, Path) else io.BytesIO(raw)) as right:
        while True:
            a, b = left.read(backup.CHUNK), right.read(backup.CHUNK)
            if a != b:
                return False
            if not a:
                return True


def _relink(value, places: dict[str, str]):
    """`value` (a history entry already in the workspace) with each path to an output it lacks pointing at the copy:
    a zip path ("downloads/<name>") left by an import without downloads, or a missing file of the same name."""
    names = {_history_identity(z): p for z, p in places.items()}
    if isinstance(value, str):
        prefix, rest = ("file:", value[5:]) if value.startswith("file:") else ("", value)
        target = names.get(_history_identity(rest))
        if target and rest != target and (rest in places or (_ABS_PATH.match(rest) and not Path(rest).is_file())):
            return prefix + target
        return value
    if isinstance(value, dict):
        return {k: _relink(v, places) for k, v in value.items()}
    if isinstance(value, list):
        return [_relink(v, places) for v in value]
    return value


def _strings(value):
    """Every string in `value` (at any depth), with a "file:" prefix also yielded without it."""
    if isinstance(value, str):
        yield value
        if value.startswith("file:"):
            yield value[5:]
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


@contextmanager
def _workspace_rollback(paths):
    with tempfile.TemporaryDirectory(prefix="mondocraft-rollback-") as tmp:
        directory = Path(tmp)
        with private_files.secret_directory(directory):
            old = {}
            for index, path in enumerate(paths):
                old[path] = None
                if path.is_file():
                    dest = directory / str(index)
                    private_files.stage(dest, path, directory)
                    old[path] = dest
            yield old


def _put_back(old: dict[Path, bytes | None]) -> None:
    for p, data in old.items():
        if data is None:
            p.unlink(missing_ok=True)
        else:
            _write_private(p, data)


def import_workspace(data: bytes, mode: str = "new", folder: str | None = None, target: str | None = None,
                     downloads: bool = True) -> dict:
    """Import a workspace zip. "new": add it as a new workspace (its name and colour theme, renamed when the name is
    taken) in `folder` (blank: workspaces/<name>; renamed when taken) and switch to it. "replace": its files take the
    place of the `target` workspace's (any workspace, the main one included); the active workspace stays as it is.
    "update": merge it into the `target` workspace (see `_update_workspace`). Without `downloads` ("Include
    downloads" unticked) the zip's outputs are left out. Returns the workspace state plus
    {"imported": {"name", "prompts", "outputs", "mode"}}; "update" reports "added" and "skipped" in place of "prompts"."""
    if mode not in WORKSPACE_IMPORT_MODES:
        raise ValueError("Choose how to import the workspace.")
    if not data:
        raise ValueError("Choose a workspace zip.")
    try:
        with archive_operation(), backup.staged_zip(data) as staged:
            return _import_workspace_checked(read_workspace_zip(data, staged), mode, folder, target, downloads)
    except backup.PasswordNeeded:
        raise ValueError("The file is not a Mondocraft workspace zip.") from None


def _import_workspace_checked(checked, mode, folder, target, downloads):
    if not downloads:
        checked["outputs"] = {}
    prompt_count = checked["prompt_count"]
    if mode == "update":
        done = _update_workspace(checked, target)
        return {**workspace_state(), "imported": {**done, "mode": mode}}
    if mode == "replace":
        name = _replace_workspace(checked, target)
        return {**workspace_state(), "imported": {"name": name, "prompts": prompt_count,
                                                  "outputs": len(checked["outputs"]), "mode": mode}}
    with _lock:
        cfg = load_config()
        spaces = workspaces(cfg)
        name = _free_ws_name(checked["workspace"]["name"], spaces)
        p = _check_ws_folder(str(_free_ws_folder(folder, name, spaces)), "folder for the workspace's prompts",
                             [Path(w["folder"]) for w in spaces])
        written = _write_workspace_files(p, checked)
        ids = {w["id"] for w in spaces}
        wid = uuid.uuid4().hex[:8]
        while wid in ids:
            wid = uuid.uuid4().hex[:8]
        cfg["workspaces"] = [w for w in cfg.get("workspaces") or [] if isinstance(w, dict)] + \
            [dict(id=wid, name=name, folder=_ws_store(p), save_dir="", theme=checked["workspace"]["theme"])]
        cfg["workspace"] = wid
        try:
            save_config(cfg)
        except Exception:
            for f in written:
                f.unlink(missing_ok=True)
            raise
    reload_workspace()
    return {**workspace_state(), "imported": {"name": name, "prompts": prompt_count, "outputs": len(checked["outputs"]),
                                              "mode": mode}}


def _backup_workspace_records(fields):
    value = fields.get('workspaces')
    if value is not None:
        with archive_stream.text_stream(value) as stream:
            if archive_stream.JSONReader(stream).peek() == '[':
                yield from archive_stream.json_array(value)


def _restore_plan(files):
    """Validate destinations without retaining the backup manifest/config/workspaces."""
    store = files.store
    manifest = {}
    try:
        with archive_stream.text_stream(files.get(BACKUP_MANIFEST, '')) as stream:
            reader = archive_stream.JSONReader(stream)
            for key in reader.fields():
                if key in ('app', 'format'):
                    manifest[key] = reader.value()
                else:
                    reader.skip()
            reader.finish()
        config = files['config.json']
        config_fields = archive_stream.field_files(config, store, config.parent)
        stored = store.mapping()
        for ws in _backup_workspace_records(config_fields):
            if isinstance(ws, dict) and isinstance(ws.get('id'), str) and _WS_ID.match(ws['id']) and \
                    ws['id'] != MAIN_WORKSPACE and ws.get('folder'):
                stored[ws['id']] = ws
    except (ValueError, KeyError, UnicodeError):
        raise ValueError("The file is not a Mondocraft backup.") from None
    if manifest.get('app') != 'Mondocraft':
        raise ValueError("The file is not a Mondocraft backup.")
    if not isinstance(manifest.get('format'), int) or manifest['format'] > 1:
        raise ValueError("The backup comes from a newer Mondocraft. Update Mondocraft, then restore it.")
    main = _backup_main_files()
    plan = archive_stream.FilePlan(store)
    plan.config_fields = config_fields
    for p in main.values():
        plan[p] = None
    for p in _secret_files().values():
        plan[p] = None
    ws_names, ws_folders = set(WORKSPACE_FILES.values()), store.mapping()
    for name, data in files.items():
        parts = name.split('/')
        if name == BACKUP_MANIFEST:
            continue
        if name in main:
            plan[main[name]] = data
        elif len(parts) == 2 and parts[0] == 'secrets' and _SECRET_NAME.match(parts[1]) and \
                not parts[1].endswith(_SCRATCH_SUFFIXES):
            plan[_secrets_dir() / parts[1]] = data
        elif len(parts) == 3 and parts[0] == BACKUP_WS_DIR and parts[1] in stored and parts[2] in ws_names:
            if parts[1] not in ws_folders:
                ws_folders[parts[1]] = _ws_path(stored[parts[1]]['folder'])
                for n in ws_names:
                    plan[ws_folders[parts[1]] / n] = None
            plan[ws_folders[parts[1]] / parts[2]] = data
        else:
            raise ValueError(f"The backup holds a file Mondocraft does not restore: {name}")
    return plan


def _usable_folder(folder: Path, wid: str) -> Path:
    """A restored workspace's folder, or workspaces/<id> when that folder cannot be made on this computer."""
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if os.access(folder, os.W_OK):
            return folder
    except OSError:
        pass
    return WORKSPACES_DIR / wid


def _relocate_workspaces(plan):
    """Stream config relocation and workspace destinations into another disk plan."""
    config = next(data for p, data in plan if p == CONFIG)
    moved = plan.store.mapping()
    rewritten = config.with_name('relocated-' + uuid.uuid4().hex)
    private_files.stage(rewritten, b'', config.parent)
    with rewritten.open('w', encoding='utf-8') as out:
        out.write('{')
        sep = ''
        for key, value in plan.config_fields.items():
            out.write(sep + json.dumps(key) + ':')
            sep = ','
            with archive_stream.text_stream(value) as source:
                reader = archive_stream.JSONReader(source)
                if key == 'workspaces' and reader.peek() == '[':
                    out.write('[')
                    comma = ''
                    for ws in reader.array():
                        if isinstance(ws, dict) and isinstance(ws.get('id'), str) and _WS_ID.match(ws['id']) and ws.get('folder'):
                            old = _ws_path(ws['folder'])
                            new = _usable_folder(old, ws['id'])
                            if new != old:
                                moved[str(old)] = new
                                ws['folder'] = _ws_store(new)
                        out.write(comma)
                        json.dump(ws, out)
                        comma = ','
                    out.write(']')
                else:
                    reader.copy(out)
                reader.finish()
        out.write('}')
    if not moved:
        rewritten.unlink()
        return plan
    result = archive_stream.FilePlan(plan.store)
    for path, data in plan:
        if path == CONFIG:
            data = rewritten
        elif str(path.parent) in moved:
            path = moved[str(path.parent)] / path.name
        result[path] = data
    return result


def _apply_plan(plan: list[tuple[Path, bytes | None]], activate=None) -> None:
    """Write the new files beside the old ones, set the old ones aside, move the new ones in, then drop the old ones.
    Any failure puts every old file back and removes the new ones."""
    store = getattr(plan, 'store', None)
    staged = store.sequence() if store else []
    swapped = store.sequence() if store else []
    with ExitStack() as permissions:
        secret_dir = _secrets_dir()
        if any(p.parent == secret_dir for p, _ in plan):
            permissions.enter_context(private_files.secret_directory(secret_dir))
        try:
            for p, data in plan:
                if p.parent == secret_dir:
                    private_files.protect_existing(p, secret_dir)
                # Never overwrite a leftover rollback file from another attempt.
                old = p.with_name(p.name + ".restore-old")
                if old.exists() or old.is_symlink():
                    raise FileExistsError(f"Restore rollback file already exists: {old}")
                if data is not None:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    tmp = p.with_name(p.name + ".restore-new")
                    private_files.stage(tmp, data, secret_dir if p.parent == secret_dir else None)
                    staged.append(tmp)
            for p, data in plan:
                old = p.with_name(p.name + ".restore-old")
                had = p.exists()
                if had:
                    p.replace(old)
                swapped.append((p, old if had else None))
                if data is not None:
                    p.with_name(p.name + ".restore-new").replace(p)
            if activate:
                activate()
        except Exception:
            for p, old in reversed(swapped):
                p.unlink(missing_ok=True)
                if old is not None:
                    old.replace(p)
            for tmp in staged:
                tmp.unlink(missing_ok=True)
            raise
        for p, old in swapped:
            if old is not None:
                try:
                    old.unlink(missing_ok=True)
                except OSError:
                    # Activation committed. Keep protected recovery bytes rather
                    # than report a failed restore after discarding other backups.
                    pass


def restore_backup(data: bytes, password: str | None = None) -> dict:
    """Put a backup zip's files back in their places and start using them. Returns {"restored": file count,
    "unreadable": the saved API keys that cannot be read here (enter them again in Options)}."""
    import backup
    with archive_operation(), backup.staged_zip(data, password or None) as files:
        return _restore_backup_staged(files)


def _restore_backup_staged(files):
    # Lock ordering matches certificate reset/refresh: lifecycle, then private configuration.
    with _tls_lock:
        identity_bytes = files.get("secrets/" + lan_tls.IDENTITY)
        if identity_bytes is not None:
            identity_bytes = backup.text_bytes(identity_bytes)
            lan_tls.Identity.decode(identity_bytes)  # reject malformed keys before changing any files
        with _lock:
            plan = _relocate_workspaces(_restore_plan(files))
            if identity_bytes is not None:
                plan.append((_secrets_dir().parent / lan_tls.PUBLIC_CA,
                             lan_tls.Identity.decode(identity_bytes).ca_pem))
            def activate():
                _reload_after_restore()
                if LISTENER.get("srv") is not None:
                    refresh_lan(force=True, rollback_on_error=True)
            old_pairing = dict(_pairing)
            try:
                _apply_plan(plan, activate=activate)
            except Exception:
                _pairing.update(old_pairing)
                _reload_after_restore()
                raise
    return {"restored": sum(d is not None for _, d in plan), "unreadable": _unreadable_keys(files)}


def _reload_after_restore() -> None:
    """Use the restored files as a fresh start would: the workspace, its history, the providers' addresses and the
    remembered WaveSpeed key."""
    global BASE, SITE, _session_key
    wave = load_config()["provider_options"][provider.KEY_NAME]
    BASE = os.environ.get("WAVESPEED_BASE_URL", wave["base_url"]).rstrip("/")
    SITE = os.environ.get("MONDOCRAFT_SITE", wave["site_url"]).rstrip("/")
    _session_key = None
    auto_unlock()
    reload_workspace()


def _unreadable_keys(files: dict[str, bytes]) -> list[str]:
    """Provider names whose key the backup held but this computer cannot read."""
    out = []
    if f"secrets/{AUTOFILE.name}" in files and not _session_key and not os.environ.get(provider.KEY_ENV):
        out.append(provider.DISPLAY_NAME)
    if f"secrets/{API_CONNECTIONS.name}" in files:
        try:
            _api_connections()
        except ValueError:
            out.append("API connections")
    return out


# ---- network access: other devices on the home network open Mondocraft after pairing with a code ----
DEVICE_COOKIE = "__Host-mondocraft_device"
PAIR_TRIES = 5                     # wrong codes before the code is replaced, so it cannot be guessed
WSL_VM_CREATOR = "{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}"   # WSL's Hyper-V firewall ID
_pairing = {"code": "", "wrong": 0}
LISTENER: dict = {"srv": None, "tls": None, "thread": None, "error": "", "identity": None,
                  "hosts": frozenset(), "lan_port": None}
_tls_lock = threading.RLock()  # lifecycle only; never held while joining a local-control request
_tls_stop = threading.Event()


def lan_enabled(cfg: dict | None = None) -> bool:
    return bool((cfg or load_config()).get("lan_access"))


def lan_address() -> str:
    """This computer's address on its network (the one its default route uses), or "" without a network."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # a documentation address: nothing is sent
            return s.getsockname()[0]
        except OSError:
            return ""


def local_server(address, handler):
    """Create the explicitly labelled loopback control listener; no wildcard HTTP."""
    if address[0] != "127.0.0.1":
        raise ValueError("Local control must bind to 127.0.0.1.")
    return network_boundary.configure(ThreadingHTTPServer(address, handler), "local", "http",
                                      {"127.0.0.1", "localhost"})


def https_port(cfg=None, local_port=None):
    cfg = cfg or load_config()
    port = cfg.get("lan_https_port", 9443)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("HTTPS port must be a whole number from 1 to 65535.")
    if local_port is None:
        local_port = LISTENER["srv"].server_port if LISTENER["srv"] else cfg["listen_port"]
    if port == local_port:
        raise ValueError("HTTPS port must differ from the local app port.")
    return port


def migrate_https_pairing():
    """Reject legacy HTTP tokens once, durably; toggles and renewal retain HTTPS pairs."""
    with _lock:
        cfg = load_config()
        if not cfg.get("lan_https_migrated"):
            cfg.update(lan_devices=[], lan_https_migrated=True)
            save_config(cfg)
            pairing_code(new=True)


def _stop_tls():
    srv, worker = LISTENER.get("tls"), LISTENER.get("thread")
    LISTENER.update(tls=None, thread=None, identity=None, hosts=frozenset(), announced="")
    if srv:
        srv.shutdown()
        srv.server_close()
    if worker:
        worker.join(timeout=10)


def _tls_address(port, refresh=False):
    windows = windows_setup_state(port, refresh)
    address = windows["address"] if windows and windows["mode"] != "mirrored" else lan_address()
    if not address:
        raise ValueError("This computer is not connected to a network.")
    return str(ipaddress.IPv4Address(address)), windows


def _log_lan_url():
    # Logging cannot turn a committed listener swap into a failed transaction.
    try:
        url = network_state()['url']
        if url and url != LISTENER.get('announced'):
            print(f'mondocraft LAN on {url}', flush=True)
        LISTENER['announced'] = url
    except Exception:
        pass


def refresh_lan(force=False, rollback_on_error=False):
    """Reconcile only the TLS listener. Local control remains available on every failure.

    Main pins the configured HTTPS port until restart, matching the local port setting.
    A bounded worker also checks certificate expiry and changed client-facing addresses.
    """
    with _tls_lock:
        cfg = load_config()
        if not lan_enabled(cfg):
            _stop_tls()
            LISTENER["error"] = ""
            return
        try:
            port_cfg = dict(cfg)
            if LISTENER.get("lan_port") is not None:
                port_cfg["lan_https_port"] = LISTENER["lan_port"]
            port = https_port(port_cfg)
            address, _ = _tls_address(port, force)
            hosts = frozenset({address, "127.0.0.1"})
            identity = lan_tls.prepare(_secrets_dir(), hosts)
            migrate_https_pairing()
            srv = LISTENER.get("tls")
            context = None
            current = LISTENER.get("identity")
            if force or current is None or current.encode() != identity.encode():
                context = lan_tls.context_from_identity(_secrets_dir(), identity)
            if srv and srv.server_port == port:
                if context:
                    srv.context = context
                srv.listener_hosts = hosts
                LISTENER.update(identity=identity, hosts=hosts, error="")
                _log_lan_url()
                return
            context = context or lan_tls.context_from_identity(_secrets_dir(), identity)
            # Bind the replacement before retiring an old listener on a different port.
            new = network_boundary.configure(lan_tls.TLSServer(("0.0.0.0", port), Handler, context),
                                              "lan", "https", hosts)
            worker = threading.Thread(target=new.serve_forever, name="lan-https", daemon=True)
            try:
                worker.start()
            except Exception:
                new.server_close()
                raise
            _stop_tls()
            LISTENER.update(tls=new, thread=worker, identity=identity, hosts=hosts, error="")
            _log_lan_url()
        except Exception as e:
            if rollback_on_error:
                raise
            _stop_tls()
            LISTENER["error"] = f"Network access could not start: {e}"


def _tls_loop():
    while not _tls_stop.wait(60):
        refresh_lan()


def reset_lan_certificate():
    """Prepare before committing; a failed reset leaves the previous identity and listener intact."""
    with _tls_lock:
        cfg = load_config()
        port = LISTENER["tls"].server_port if LISTENER.get("tls") else https_port(cfg)
        try:
            address, _ = _tls_address(port)
        except ValueError:
            address = "127.0.0.1"
        hosts = frozenset({address, "127.0.0.1"})
        identity = lan_tls.create(hosts)
        lan_tls.context_from_identity(_secrets_dir(), identity)
        with _lock:
            cfg = load_config()
            cfg.update(lan_devices=[], lan_https_migrated=True)
            def activate():
                if lan_enabled(cfg):
                    refresh_lan(force=True, rollback_on_error=True)
            _apply_plan([(_secrets_dir() / lan_tls.IDENTITY, identity.encode()),
                         (_secrets_dir().parent / lan_tls.PUBLIC_CA, identity.ca_pem),
                         (CONFIG, json.dumps(cfg, indent=2).encode())], activate=activate)
            pairing_code(new=True)


def pairing_code(new: bool = False) -> str:
    """The six-digit code another device enters once to pair. Replaced after each pairing and after PAIR_TRIES wrong codes."""
    with _lock:
        if new or not _pairing["code"]:
            _pairing.update(code=f"{random.SystemRandom().randrange(10 ** 6):06d}", wrong=0)
        return _pairing["code"]


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def device_label(user_agent: str) -> str:
    """A short name for a browser from its User-Agent, such as "iPhone · Safari"."""
    ua = user_agent or ""
    system = next((name for pattern, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                                              ("CrOS", "ChromeOS"), ("Windows", "Windows"), ("Macintosh", "Mac"),
                                              ("Linux", "Linux")) if pattern in ua), "")
    browser = next((name for pattern, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"),
                                               ("FxiOS/", "Firefox"), ("CriOS/", "Chrome"), ("SamsungBrowser/", "Samsung Internet"),
                                               ("Chrome/", "Chrome"), ("Safari/", "Safari")) if pattern in ua), "")
    return " · ".join(x for x in (system, browser) if x) or "Browser"


def pair_device(code: str, user_agent: str) -> str | None:
    """A new device token when `code` is the current pairing code, else None (and a wrong try is counted)."""
    import hmac
    with _lock:
        current = pairing_code()
        if not hmac.compare_digest(str(code).strip().encode(), current.encode()):
            _pairing["wrong"] += 1
            if _pairing["wrong"] >= PAIR_TRIES:
                pairing_code(new=True)
            return None
        token = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
        cfg = load_config()
        cfg["lan_devices"] = list(cfg.get("lan_devices") or []) + [
            {"id": uuid.uuid4().hex[:12], "hash": _token_hash(token), "name": device_label(user_agent), "paired": time.time()}]
        save_config(cfg)
        pairing_code(new=True)
        return token


def device_paired(token: str) -> bool:
    if not token:
        return False
    h = _token_hash(token)
    return any(d.get("hash") == h for d in load_config().get("lan_devices") or [])


def remove_device(device_id: str) -> None:
    with _lock:
        cfg = load_config()
        cfg["lan_devices"] = [d for d in cfg.get("lan_devices") or [] if d.get("id") != device_id]
        save_config(cfg)


def qr_svg(text: str) -> str:
    """`text` as a QR code in SVG: dark modules on white with the standard four-module quiet zone."""
    from qrcodegen import QrCode
    qr = QrCode.encode_text(text, QrCode.Ecc.MEDIUM)
    n, border = qr.get_size(), 4
    path = "".join(f"M{x + border},{y + border}h1v1h-1z" for y in range(n) for x in range(n) if qr.get_module(x, y))
    size = n + 2 * border
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" shape-rendering="crispEdges">'
            f'<rect width="100%" height="100%" fill="#fff"/><path d="{path}" fill="#000"/></svg>')


def _powershell(script: str, timeout: float = 60) -> "subprocess.CompletedProcess":
    import subprocess
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def port_forwards(netsh_output: str, port: int) -> list[tuple[str, str]]:
    """From `netsh interface portproxy show v4tov4`: (listen address, connect address) of each forward of `port` to
    the same port, the shape Set up Windows adds."""
    found = []
    for line in netsh_output.splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[1] == parts[3] == str(port) and re.match(r"^[\d.]+$", parts[0] + parts[2]):
            found.append((parts[0], parts[2]))
    return found


# New rules carry exact forward ownership. A legacy name alone never owns a portproxy.
_WINDOWS_OWNERSHIP = r"""$ErrorActionPreference = 'Stop'
function OwnedRule($r) {
  $f = $r | Get-NetFirewallPortFilter
  $a = $r | Get-NetFirewallAddressFilter
  $app = $r | Get-NetFirewallApplicationFilter
  $svc = $r | Get-NetFirewallServiceFilter
  return ($r.Name -match '^Mondocraft-[0-9]+$' -and
    $r.DisplayName -eq "Mondocraft (TCP $($f.LocalPort))" -and
    $r.Name -eq "Mondocraft-$($f.LocalPort)" -and
    $r.Direction -eq 'Inbound' -and $r.Action -eq 'Allow' -and
    [int]$r.Profile -eq 3 -and "$($f.Protocol)" -in @('TCP','6') -and
    "$($f.RemotePort)" -eq 'Any' -and "$($a.LocalAddress)" -eq 'Any' -and
    "$($a.RemoteAddress)" -eq 'Any' -and $app.Program -eq 'Any' -and $svc.Service -eq 'Any' -and
    (!$r.Description -or $r.Description -like 'Mondocraft TLS v1;*'))
}
function ProxyRows {
  netsh interface portproxy show v4tov4 | ForEach-Object {
    if ($_ -match '^\s*([0-9.]+)\s+([0-9]+)\s+([0-9.]+)\s+([0-9]+)\s*$') {
      "$($Matches[1]);$($Matches[2]);$($Matches[3]);$($Matches[4])"
    }
  }
}
$rows = @(ProxyRows)
Get-NetFirewallRule -ErrorAction SilentlyContinue | Where-Object { OwnedRule $_ } | ForEach-Object {
  # Only the stored four-tuple, still present unchanged, proves forward ownership.
  if ($_.Description -match '^Mondocraft TLS v1;([0-9.]+);([0-9]+);([0-9.]+);([0-9]+)$') {
    $tuple = "$($Matches[1]);$($Matches[2]);$($Matches[3]);$($Matches[4])"
    if ($rows -contains $tuple) {
      netsh interface portproxy delete v4tov4 listenaddress=$($Matches[1]) listenport=$($Matches[2]) | Out-Null
      if ($LASTEXITCODE) { throw 'Could not remove owned Mondocraft forward.' }
    }
  }
  $_ | Remove-NetFirewallRule
}
# Hyper-V legacy rules also require the exact creator, port, direction and profile.
try {
  Get-NetFirewallHyperVRule -ErrorAction Stop | Where-Object {
    $_.Name -match '^Mondocraft-[0-9]+$' -and $_.Name -eq "Mondocraft-$($_.LocalPorts)" -and
    $_.DisplayName -eq "Mondocraft (TCP $($_.LocalPorts))" -and
    $_.VMCreatorId -eq '__CREATOR__' -and $_.Direction -eq 'Inbound' -and
    $_.Action -eq 'Allow' -and "$($_.Protocol)" -in @('TCP','6') -and
    [int]$_.Profiles -eq 3
  } | Remove-NetFirewallHyperVRule
} catch { if (Get-Command Get-NetFirewallHyperVRule -ErrorAction SilentlyContinue) { throw } }
""".replace('__CREATOR__', WSL_VM_CREATOR)


def forward_script(port: int, windows_ip: str, wsl_ip: str, old: list[tuple[str, str]]) -> str:
    """Elevated, user-triggered NAT setup; never take ownership from row shape/name alone."""
    windows_ip, wsl_ip = str(ipaddress.IPv4Address(windows_ip)), str(ipaddress.IPv4Address(wsl_ip))
    port = int(port)
    return _WINDOWS_OWNERSHIP + f"""
if (@(ProxyRows | Where-Object {{ $_ -like '{windows_ip};{port};*' -or $_ -like '0.0.0.0;{port};*' }}).Count) {{
  throw 'An unowned port forward already uses this HTTPS port. Review it in Windows before retrying.'
}}
netsh interface portproxy add v4tov4 listenport={port} listenaddress={windows_ip} connectport={port} connectaddress={wsl_ip}
if ($LASTEXITCODE) {{ throw 'Could not add Mondocraft forward.' }}
New-NetFirewallRule -Name 'Mondocraft-{port}' -DisplayName 'Mondocraft (TCP {port})' -Description 'Mondocraft TLS v1;{windows_ip};{port};{wsl_ip};{port}' -Direction Inbound -Protocol TCP -LocalPort {port} -Action Allow -Profile Private,Domain | Out-Null
"""


def firewall_script(port: int, native=False) -> str:
    """User-triggered native Windows or mirrored WSL HTTPS firewall setup."""
    port = int(port)
    if native:
        return _WINDOWS_OWNERSHIP + (f"New-NetFirewallRule -Name 'Mondocraft-{port}' -DisplayName 'Mondocraft (TCP {port})' "
            f"-Description 'Mondocraft TLS v1;native' -Direction Inbound -Protocol TCP -LocalPort {port} -Action Allow -Profile Private,Domain | Out-Null\n")
    return _WINDOWS_OWNERSHIP + (f"New-NetFirewallHyperVRule -Name 'Mondocraft-{port}' -DisplayName 'Mondocraft (TCP {port})' -Direction Inbound "
            f"-VMCreatorId '{WSL_VM_CREATOR}' -Protocol TCP -LocalPorts {port} -Action Allow -Profiles Private,Domain | Out-Null\n")


_WINDOWS_STATE_SCRIPT = """$p = __PORT__
if (Get-NetFirewallRule -Name "Mondocraft-$p" -ErrorAction SilentlyContinue | Where-Object {
  $f = $_ | Get-NetFirewallPortFilter
  $_.Enabled -eq 'True' -and $_.Direction -eq 'Inbound' -and $_.Action -eq 'Allow' -and
  $_.DisplayName -eq "Mondocraft (TCP $p)" -and "$($f.LocalPort)" -eq "$p" -and "$($f.Protocol)" -eq 'TCP'
}) { 'rule' }
if ('__MODE__' -eq 'mirrored') { try {
  if (Get-NetFirewallHyperVRule -Name "Mondocraft-$p" -ErrorAction Stop | Where-Object {
    $_.DisplayName -eq "Mondocraft (TCP $p)" -and $_.VMCreatorId -eq '__CREATOR__' -and
    $_.Direction -eq 'Inbound' -and $_.Action -eq 'Allow' -and $_.Enabled -eq 'True' -and
    "$($_.LocalPorts)" -eq "$p" -and "$($_.Protocol)" -in @('TCP','6') -and [int]$_.Profiles -eq 3
  }) { 'hvrule' }
} catch {} }
if (Get-NetConnectionProfile | Where-Object NetworkCategory -eq 'Public') { 'public' }
$r = Get-NetRoute -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue |
  Sort-Object { $_.RouteMetric + (Get-NetIPInterface -InterfaceIndex $_.InterfaceIndex -AddressFamily IPv4).InterfaceMetric } |
  Select-Object -First 1
if ($r) { $a = Get-NetIPAddress -InterfaceIndex $r.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($a) { "address=" + $a.IPAddress } }
netsh interface portproxy show v4tov4 | ForEach-Object { "proxy " + $_.Trim() }
""".replace("__CREATOR__", WSL_VM_CREATOR)

_windows_state: dict = {}


def windows_setup_state(port: int, refresh: bool = False) -> dict | None:
    """Windows/WSL HTTPS reachability, or None on other operating systems.
    {mode: WSL's networking mode, address: Windows' address on its network, forward: Windows passes `port` on that
    address to WSL's current address, stale: a forward of `port` exists but points elsewhere (WSL's address changes
    when WSL restarts), firewall: the firewall rule for `port` exists, public: Windows treats the network as public
    (the rule covers private networks), old: the existing forwards of `port`}. Under mirrored networking WSL shares
    Windows' address, so no forward is needed and the firewall rule is a Hyper-V rule."""
    import subprocess
    wsl = _is_wsl()
    if not wsl and sys.platform != "win32":
        return None
    if refresh or _windows_state.get("port") != port or time.time() - _windows_state.get("at", 0) > 60:
        try:
            mode = subprocess.run(["wslinfo", "--networking-mode"], capture_output=True, text=True, timeout=10).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            mode = ""
        mode = (mode or "nat") if wsl else "native"
        try:
            out = _powershell(_WINDOWS_STATE_SCRIPT.replace("__PORT__", str(int(port))).replace("__MODE__", mode), 30).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        words = out.split()
        address = next((w.split("=", 1)[1] for w in words if w.startswith("address=")), "")
        old = port_forwards("\n".join(line[6:] for line in out.splitlines() if line.startswith("proxy ")), port)
        mirrored = mode == "mirrored"
        forward = mirrored or mode == "native" or (bool(address) and (address, lan_address()) in old)
        _windows_state.clear()
        _windows_state.update(port=port, at=time.time(), mode=mode, address="" if mirrored else address,
                              forward=forward, stale=not forward and bool(old),
                              firewall=("hvrule" if mirrored else "rule") in words, public="public" in words, old=old)
    return {k: v for k, v in _windows_state.items() if k not in ("port", "at")}


def set_up_windows(port: int) -> dict:
    """Add the port forward and firewall rule (or, under mirrored networking, the Hyper-V firewall rule) through
    Windows' administrator prompt."""
    import subprocess
    state = windows_setup_state(port, refresh=True)
    if state is None:
        raise ValueError("Set up Windows requires Windows or WSL.")
    if state["mode"] in ("mirrored", "native"):
        script = firewall_script(port, native=state["mode"] == "native")
    else:
        wsl_ip = lan_address()
        if not state["address"] or not wsl_ip:
            raise ValueError("Windows is not connected to a network.")
        script = forward_script(port, state["address"], wsl_ip, state["old"])
    elevated = base64.b64encode(script.encode("utf-16-le")).decode()
    try:
        _powershell("Start-Process powershell.exe -Verb RunAs -Wait -WindowStyle Hidden "
                    f"-ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','{elevated}'", 300)
    except (OSError, subprocess.SubprocessError):
        pass
    state = windows_setup_state(port, refresh=True)
    if not (state["forward"] and state["firewall"]):
        raise ValueError("Windows was not set up. Press Set up Windows again and choose Yes in the Windows prompt.")
    return state


def network_state(cfg: dict | None = None, refresh: bool = False) -> dict:
    """Local-only public TLS metadata; no signing/private keys leave the host."""
    cfg = cfg or load_config()
    on = lan_enabled(cfg)
    srv = LISTENER.get("tls")
    port = srv.server_port if srv else cfg.get("lan_https_port", 9443)
    valid_port = type(port) is int and 1 <= port <= 65535
    windows = windows_setup_state(port, refresh) if on and valid_port else None
    address = ""
    if srv and on:
        address = next((h for h in LISTENER["hosts"] if h != "127.0.0.1"), "")
        if windows and windows["mode"] != "mirrored" and not (windows["forward"] and windows["firewall"]):
            address = ""
    url = f"https://{address}:{port}" if address else ""
    identity = LISTENER.get("identity")
    if identity is None and (_secrets_dir() / lan_tls.IDENTITY).exists():
        try:
            identity = lan_tls.read(_secrets_dir())
        except Exception:
            pass  # The lifecycle error/reset control handles invalid identities.
    if identity is not None:
        lan_tls.export_ca(_secrets_dir(), identity)
    return {"on": on, "url": url, "code": pairing_code() if on else "",
            "qr": qr_svg(f"{url}/?pair={pairing_code()}") if url else "",
            "certificate": {"fingerprint": identity.fingerprint, "download": "/api/network/certificate"} if identity else None,
            "windows": windows and {k: v for k, v in windows.items() if k != "old"}, "error": LISTENER["error"],
            "devices": [{"id": d["id"], "name": d.get("name", ""), "paired": d.get("paired", 0)}
                        for d in cfg.get("lan_devices") or []]}


def set_lan_access(on: bool) -> None:
    if type(on) is not bool:
        raise ValueError("Network access must be on or off.")
    with _lock:
        cfg = load_config()
        cfg["lan_access"] = on
        save_config(cfg)
    refresh_lan(force=True)


def safe_image_path(path: str) -> Path | None:
    """A registered generated image, as a real file (symlinks are never followed)."""
    p = Path(path)
    return p if path in ALLOWED_FILES and p.is_file() and not p.is_symlink() else None


# --------------------------------------------------------------------------
# Incoming request bodies: checked before reading, read with a bound.
# --------------------------------------------------------------------------
JSON_BODY_LIMIT = 10 * 1024 * 1024
# A Generate request carries its reference images as data URLs: up to 16 full-size images, base64-encoded.
GENERATE_BODY_LIMIT = 512 * 1024 * 1024
# A video dropped into the frame picker streams to disk; a few minutes of 4K phone video fit.
FRAME_SOURCE_LIMIT = 2 * 1024 * 1024 * 1024
MODEL_SOURCE_LIMIT = 400 * 1024 * 1024
BODY_TIMEOUT = 60  # seconds a client may stall mid-request before the connection is dropped


_archive_lock = threading.RLock()


class ArchiveBusy(ValueError):
    pass


@contextmanager
def archive_operation():
    if not _archive_lock.acquire(blocking=False):
        raise ArchiveBusy("Another archive restore or import is running. Try again when it finishes.")
    try:
        yield
    finally:
        _archive_lock.release()


class BodyError(Exception):
    """A request body the server will not read; `code` is the HTTP status to answer with."""
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def body_limit(path: str) -> int | None:
    return {"/api/frame-source": FRAME_SOURCE_LIMIT, "/api/model-source": MODEL_SOURCE_LIMIT,
            "/api/generate": GENERATE_BODY_LIMIT, "/api/backup/restore": None,
            "/api/workspaces/import": None, "/api/merger-media": None}.get(path, JSON_BODY_LIMIT)


def content_length(headers, limit: int | None) -> int:
    """The body size a request announces, checked against `limit` before anything is read."""
    if headers.get("Transfer-Encoding"):
        raise BodyError(501, "Chunked or encoded request bodies are not supported; send Content-Length.")
    values = {v.strip() for v in headers.get_all("Content-Length") or []}
    if not values:
        return 0
    value = values.pop()
    if values or not re.fullmatch(r"[0-9]{1,19}", value):
        raise BodyError(400, "Content-Length must be one whole number of bytes.")
    size = int(value)
    if limit is not None and size > limit:
        raise BodyError(413, f"The request is too large: {limit // (1024 * 1024)} MB at most.")
    return size


def copy_body(stream, size: int, out) -> None:
    """Copy exactly `size` bytes from the request to `out`, in pieces; a short or stalled upload raises BodyError."""
    left = size
    try:
        while left > 0:
            chunk = stream.read(min(left, 1 << 20))
            if not chunk:
                raise BodyError(400, "The upload was incomplete.")
            out.write(chunk)
            left -= len(chunk)
    except (TimeoutError, ConnectionError) as e:
        raise BodyError(408, "The upload stopped before it finished.") from e


def read_body(stream, size: int) -> bytes:
    buf = io.BytesIO()
    copy_body(stream, size, buf)
    return buf.getvalue()


# Videos dropped into the frame picker, uploaded once so ffmpeg can grab frames from them; the newest few are kept.
FRAME_SOURCES: dict[str, Path] = {}
FRAME_SOURCES_KEEP = 3
_FRAME_LOCK = threading.Lock()


def store_frame_source(stream, size: int) -> str:
    folder = Path(tempfile.gettempdir()) / "mondocraft-frames"
    folder.mkdir(exist_ok=True)
    src = uuid.uuid4().hex
    path = folder / src
    try:
        with open(path, "wb") as f:
            copy_body(stream, size, f)
    except BaseException:
        path.unlink(missing_ok=True)  # never keep half a video
        raise
    with _FRAME_LOCK:
        FRAME_SOURCES[src] = path
        while len(FRAME_SOURCES) > FRAME_SOURCES_KEEP:
            old = FRAME_SOURCES.pop(next(iter(FRAME_SOURCES)))
            old.unlink(missing_ok=True)
    return src


def resolve_refs(batch: dict, awaiting: list[str] | None = None) -> bool:
    """Turn the batch's reference entries into URLs (uploading local data/files). A reference is one of
    {url}, {data: data-URL}, or {file: path of an image this app generated}. One resolution at a time per batch;
    a later caller finds the references already resolved. On failure only the jobs in `awaiting` (default: all
    unfinished jobs) are marked failed. Returns False if an upload failed."""
    p = batch["params"]
    m = MODELS[p["model"]]
    lock = _BATCH_LOCKS.setdefault(batch["id"], threading.Lock())
    with lock:
        if batch["ref_urls"] or not p.get("refs"):
            return True
        try:
            mod = model_provider(m)
            uploads = hasattr(mod, "upload_bytes")  # otherwise local images stay local and are sent as data
            key = provider_access(mod)[1]
            urls = []
            batch["uploaded"] = []
            for r in p.get("refs", [])[: m["max_refs"]]:
                if r.get("url", "").strip():  # a URL (typed, or a storage URL from an earlier upload) wins
                    urls.append(r["url"].strip())
                    continue
                if r.get("file"):
                    real = safe_image_path(r["file"])
                    if not real or real.suffix.lower() in VIDEO_EXT:
                        raise WSError("That image is no longer available as a reference.")
                    if not uploads:
                        urls.append(r["file"])
                        continue
                    ckey = "file:" + r["file"]
                    url = cached_url(ckey)  # already hosted by WaveSpeed and still valid: no upload
                    if not url:
                        blob = real.read_bytes()
                        name, mime = real.name, mimetypes.guess_type(real.name)[0] or "image/png"
                elif r.get("data"):
                    head, _, b64 = r["data"].partition(",")
                    blob, name, mime = base64.b64decode(b64), r.get("name") or "ref.png", head[5:].split(";")[0] or "image/png"
                    ckey = "sha:" + hashlib.sha256(blob).hexdigest()
                    if not uploads:  # keep a copy so the job, a retry and Reopen settings can find it
                        dest = REF_CACHE / (ckey[4:] + (mimetypes.guess_extension(mime) or ".png"))
                        if not dest.exists():
                            _write_private(dest, blob)
                        with _lock:
                            ALLOWED_FILES.add(str(dest))
                        urls.append(str(dest))
                        continue
                    url = cached_url(ckey)
                else:
                    continue
                if not url:
                    url = upload_bytes(blob, name, mime, key)
                    remember_url(ckey, url)
                urls.append(url)
                batch["uploaded"].append({"slot": r.get("slot"), "url": url})
            batch["ref_urls"] = urls
            return True
        except Exception as e:
            for jid in (awaiting if awaiting is not None else batch["jobs"]):
                if JOBS[jid]["status"] in ("preparing", "queued", "failed"):  # never clobber finished jobs
                    JOBS[jid].update(status="failed", error=f"Reference upload: {e}")
            return False


def retry_job(job: dict) -> None:
    """Re-run one failed job; if the batch's references never uploaded, upload them first."""
    batch = BATCHES[job["batch"]]
    if not batch.get("params", {}).get("model"):
        raise ValueError("This older image has no saved settings to retry from — use Reopen settings.")
    job.update(status="queued", error=None)
    def go():
        if resolve_refs(batch, [job["id"]]):
            run_job(job)

    threading.Thread(target=go, daemon=True).start()


def draft_of(b: dict) -> dict:
    """The settings of a batch as the GUI/MCP can reload them (no image bytes, references as URLs)."""
    d = saved_draft(b)
    return {**d, "refs": [live_ref(r) for r in d.get("refs") or []]}


def saved_draft(b: dict) -> dict:
    """draft_of without checking whether the reference URLs are still valid (cheap enough to run over the whole history)."""
    if b.get("draft"):
        return b["draft"]
    p = b.get("params") or {}
    refs = list(b.get("ref_urls") or [])
    if not refs and p.get("refs"):  # uploads never finished: keep what the user intended (URLs, or generated-image paths)
        up = {u["slot"]: u["url"] for u in b.get("uploaded", [])}
        for r in p["refs"]:
            if (r.get("url") or "").strip():
                refs.append(r["url"].strip())
            elif r.get("slot") in up:
                refs.append(up[r["slot"]])
            elif r.get("file"):
                refs.append(r["file"])
    m = MODELS.get(b["model"], {})
    if refs and m.get("view_fields"):
        # Named views keep their slot across Reopen: an empty slot stays empty instead of shifting the
        # next view into another view's place. Empty strings render as empty slots in the page.
        entries = p.get("refs") or []
        if len(entries) == len(refs) and all(isinstance(r.get("slot"), int) and 0 <= r["slot"] < m["max_refs"] for r in entries):
            aligned = [""] * m["max_refs"]
            for r, url in zip(entries, refs):
                aligned[r["slot"]] = url
            refs = aligned
    d = dict(model=b["model"], prompt=b["prompt"], aspect=p.get("aspect"), resolution=p.get("resolution"),
             format=p.get("format"), options=p.get("options") or {}, api_inputs=p.get("api_inputs") or {}, seed=p.get("seed"),
             count=p.get("count") or 1, refs=refs)
    if is_video(MODELS.get(b["model"], {})):
        d.update(duration=p.get("duration"), ref_mode=ref_mode(p))
    elif MODELS.get(b["model"], {}).get("kind") == "audio":
        d["duration"] = p.get("duration")
    return d


def estimate_cost(model: str, resolution: str | None, options: dict, n_refs: int, count: int, duration=None,
                  *, aspect: str | None = None, output_format: str | None = None, negative: str = "",
                  ref_mode: str | None = None, api_inputs: dict | None = None) -> dict:
    """List price (and the user's current discount) for a job; mirrors the Generate button in the GUI."""
    m = MODELS[model]
    n = checked_count(m, count)
    mod = model_provider(m)
    if hasattr(mod, "estimate_cost"):
        base, key = provider_access(mod)
        # Reference lists ride along: PixVerse bills reference-video seconds on top of this output quote.
        return mod.estimate_cost(http, base, key, m,
                                 dict(model=model, resolution=resolution, aspect=aspect, options=options or {},
                                      duration=duration, ref_mode=ref_mode, format=output_format,
                                      api_inputs=dict(api_inputs or {})), n_refs, n)
    if hasattr(mod, "unit_price"):  # the provider publishes a price list: no quote request needed
        video = is_video(m)
        mode = provider.ref_mode({"model": model, "ref_mode": ref_mode}, MODELS) if video else None
        max_refs = provider.mode_image_limit(m, mode) if video else m["max_refs"]
        if n_refs < 0 or n_refs > max_refs:
            raise ValueError(f"{m['label']} accepts at most {max_refs} reference images.")
        aspect = aspect or m["default_aspect"]
        aspects = (video_aspects(m, {"model": model, "ref_mode": mode}, n_refs) if video
                   else m.get("aspects_edit", m["aspects"]) if n_refs else m["aspects"])
        if (aspect not in aspects or (m["resolutions"] and resolution not in m["resolutions"])
                or (not m["resolutions"] and resolution not in (None, ""))):
            raise ValueError("Choose an aspect ratio and resolution offered by this model.")
        if output_format and output_format not in m["formats"]:
            raise ValueError("Choose a file format offered by this model.")
        p = dict(model=model, aspect=aspect, resolution=resolution, options=options or {}, ref_mode=mode,
                 duration=duration, api_inputs=dict(api_inputs or {}))
        unit = mod.unit_price(m, p, n_refs)
        quote = dict(unit_list_usd=round(unit, 6), count=n, total_list_usd=round(unit * n, 6), discount_pct=0,
                     total_after_discount_usd=round(unit * n, 6), note=f"{mod.DISPLAY_NAME} list price for the selected settings.")
        if video:  # billed per second of output
            secs = mod.video_seconds(m, p)
            quote.update(seconds=secs, per_second_usd=round(unit / secs, 6),
                         note=f"{mod.DISPLAY_NAME} list price per second of video.")
        return quote
    if m.get("remote_price"):
        mode = provider.ref_mode({"model": model, "ref_mode": ref_mode}, MODELS) if is_video(m) else None
        max_refs = provider.mode_image_limit(m, mode) if is_video(m) else m["max_refs"]
        if n_refs < 0 or n_refs > max_refs:
            raise ValueError(f"{m['label']} accepts at most {max_refs} reference images.")
        if m.get("needs_image") and not n_refs:
            raise ValueError(f"Add a source image in reference slot 1 to see the price for {m['label']}.")
        aspects = (video_aspects(m, {"model": model, "ref_mode": mode}, n_refs) if is_video(m)
                   else m.get("aspects_edit", m["aspects"]) if n_refs else m["aspects"])
        aspect = aspect or (m["default_aspect"] if m["default_aspect"] in aspects else aspects[0])
        hides_resolution = n_refs and "resolution" in m.get("edit_omit", ())
        if (aspect not in aspects or (m["resolutions"] and resolution not in m["resolutions"]
                                      and not (hides_resolution and resolution in (None, "")))
                or (not m["resolutions"] and resolution not in (None, ""))):
            raise ValueError("Choose an aspect ratio and resolution offered by this model.")
        if output_format and output_format not in m["formats"]:
            raise ValueError("Choose a file format offered by this model.")
        p = dict(model=model, prompt="Price quote", aspect=aspect, resolution=resolution or m["default_resolution"],
                 format=output_format or m.get("default_format"), options=options or {}, negative=negative,
                 duration=duration, ref_mode=mode, api_inputs=dict(api_inputs or {}))
        required = (m.get("catalog_endpoints") or {}).get(mode, {}).get("required", []) if mode in provider.SOURCE_MODES else []
        if "video" in required and not p["api_inputs"].get("video"):
            raise ValueError("Add a source video to see the price.")   # WaveSpeed prices these by the source length
        if "audio" in required and not p["api_inputs"].get("audio"):
            raise ValueError("Add an audio URL to see the price.")
        if "image" in required and not n_refs:
            raise ValueError("Add an image in slot 1 to see the price.")
        # The price API needs the same count of references; it does not generate or download them.
        refs = ["https://example.com/reference.png"] * n_refs
        path, payload = build_payload(mesh_source(p), refs, 0)
        unit, discounted = provider.quote_price(http, BASE, path, payload, get_key())
        return dict(unit_list_usd=round(unit, 6), count=n, total_list_usd=round(unit * n, 6),
                    discount_pct=round(100 * (1 - discounted / unit), 4) if unit else 0,
                    total_after_discount_usd=round(discounted * n, 6),
                    note="WaveSpeed price quote for the selected settings.")
    p = PRICES[model]
    if "per_second" in p:
        if resolution not in p["per_second"]:
            raise ValueError(f"No price known for {model} at {resolution}.")
        secs = clamp_duration(MODELS[model], duration)
        disc = float(get_discounts().get(model, 0))
        total = p["per_second"][resolution] * secs * n
        return dict(unit_list_usd=round(p["per_second"][resolution] * secs, 6), per_second_usd=p["per_second"][resolution],
                    seconds=secs, count=n, total_list_usd=round(total, 6), discount_pct=disc,
                    total_after_discount_usd=round(total * (1 - disc / 100), 6),
                    note="List price per second of video from WaveSpeed's model pages, less WaveSpeed's current discount.")
    edit = n_refs > 0
    t = p["edit" if edit else "t2i"]
    try:
        if p["key"]:
            t = t[(options or {}).get(p["key"]) or next(o["default"] for o in MODELS[model]["options"] if o["key"] == p["key"])]
        unit = t[resolution]
    except (KeyError, StopIteration):
        raise ValueError(f"No price known for {model} at {resolution} with {options}.") from None
    if edit and n_refs > p["free_refs"]:
        unit += (n_refs - p["free_refs"]) * p["extra_ref"]
    disc = float(get_discounts().get(model, 0))
    total = unit * n
    return dict(unit_list_usd=round(unit, 6), count=n, total_list_usd=round(total, 6),
                discount_pct=disc, total_after_discount_usd=round(total * (1 - disc / 100), 6),
                note="List prices from WaveSpeed's docs, less WaveSpeed's current discount.")


def first_output(b: dict) -> str | None:
    """The batch's first saved file: job 1's first output, else the earliest one that exists."""
    for jid in sorted(b["jobs"], key=lambda j: JOBS[j]["index"]):
        for f in JOBS[jid]["files"]:
            if safe_image_path(f):
                return f
    return None


def batch_info_text(b: dict) -> str:
    """A header with the model and its settings, then a blank line and the prompt."""
    d = draft_of(b)
    m = MODELS.get(d["model"], {})
    lines = [f"Model: {m.get('label', d['model'])} ({d['model']})"]
    labels = {o["key"]: o.get("label", o["key"]) for o in m.get("options", [])}
    for key, value in (d.get("options") or {}).items():
        if key == "enable_content_filter":  # a request control, not a look the reader needs to reproduce
            continue
        if isinstance(value, bool):
            value = "on" if value else "off"
        lines.append(f"{labels.get(key, key)}: {value}")
    if d.get("resolution"):
        size = (m.get("resolution_sizes") or {}).get(d.get("aspect"), {}).get(d["resolution"])
        lines.append(f"Resolution: {size or d['resolution']}")
    if d.get("aspect"):
        lines.append(f"Aspect ratio: {d['aspect']}")
    if d.get("duration"):
        lines.append(f"Duration: {d['duration']}s")
    if d.get("seed") not in (None, "", -1):
        lines.append(f"Seed: {d['seed']}")
    return "\n".join(lines) + "\n\n" + (d.get("prompt") or "") + "\n"


def export_batch_info(bid: str, file: str | None = None) -> str:
    """Write the batch's settings and prompt to a .txt in its output folder: named after `file` when given (one of the
    batch's outputs, the result the Export button was dropped on), else after the batch's first output."""
    b = BATCHES.get(bid)
    if not b:
        raise ValueError("Unknown batch.")
    if file:
        if not any(file in JOBS[j]["files"] for j in b["jobs"]) or not safe_image_path(file):
            raise ValueError("That file is not one of this batch's outputs.")
        name = file
    else:
        name = first_output(b)
    if not name:
        raise ValueError("This batch has no saved output to name the text file after.")
    dest = Path(name).with_suffix(".txt")
    dest.write_text(batch_info_text(b), encoding="utf-8")
    return str(dest)


# A fave is recorded on its history.jsonl line ("fave": true), so the program knows its faves whatever their names. The
# star can also add a mark to the file name before the extension ("cat 1 +++.png"), set in Options (default " +++",
# blank for none); the line keeps the mark it added ("fave_mark"), so unstarring removes that mark even after the
# setting has changed. The file's bytes are never touched.
DEFAULT_FAVE_MARK = " +++"
_BAD_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def fave_mark(cfg: dict | None = None) -> str:
    mark = (cfg or load_config()).get("fave_mark", DEFAULT_FAVE_MARK)
    return mark if isinstance(mark, str) else DEFAULT_FAVE_MARK


def clean_fave_mark(mark) -> str:
    """The mark as saved: blank when it holds only spaces. Refuses characters a file name cannot hold."""
    if type(mark) is not str:
        raise ValueError("The fave mark must be text.")
    if not mark.strip():
        return ""
    if len(mark) > 40 or _BAD_NAME_CHARS.search(mark) or mark.rstrip().endswith("."):
        raise ValueError('The fave mark cannot hold < > : " / \\ | ? * or end in a dot, and has at most 40 characters.')
    return mark


def fave_name(path: str, mark: str, on: bool) -> str:
    """`path` with `mark` added before the extension (on), or taken off the end of the name when it is there (off)."""
    p = Path(path)
    if not mark:
        return path
    if on:
        return str(p.with_name(p.stem + mark + p.suffix))
    return str(p.with_name(p.stem[:-len(mark)] + p.suffix)) if p.stem.endswith(mark) and p.stem != mark else path


def _swap_path(value, old: str, new: str):
    """`value` with every string equal to `old` (at any depth) replaced by `new`."""
    if value == old:
        return new
    if isinstance(value, dict):
        return {k: _swap_path(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_swap_path(v, old, new) for v in value]
    return value


def _fave_in_history(old: str, new: str, mark: str | None) -> None:
    """Rewrite the history lines that name `old` to name `new`; the line for that output gets its fave flag and mark
    (`mark` None: no longer a fave). Each line stays plain or encrypted as it was; lines the key cannot open are kept
    as they are."""
    if not HISTORY.exists():
        return
    roots = _history_file_roots(HISTORY)
    out, changed = [], False
    for raw in HISTORY.read_bytes().splitlines():
        if not raw.strip():
            continue
        try:
            text = _decode_prompt_data(raw, HISTORY.name)
            entry = local_history_entry(json.loads(text), roots)
        except (PromptFileError, ValueError, AttributeError):
            out.append(raw)
            continue
        swapped = _swap_path(entry, old, new)
        if entry.get("path") == old:
            swapped.pop("fave", None)
            swapped.pop("fave_mark", None)
            if mark is not None:
                swapped["fave"] = True
                if mark:
                    swapped["fave_mark"] = mark
        if swapped != entry:
            changed = True
            raw = _encode_prompt_data(json.dumps(stored_history_entry(swapped, roots)), raw.startswith(PROMPT_MAGIC))
        out.append(raw)
    if changed:
        _write_private(HISTORY, b"".join(line + b"\n" for line in out))


def _rename_in_refurls(old: str, new: str) -> None:
    d = _refurls()
    url = d["keys"].pop("file:" + old, None)
    if url is None:
        return
    d["keys"]["file:" + new] = url
    if url in d["urls"]:
        d["urls"][url]["key"] = "file:" + new
    _write_private(REFURLS, json.dumps(d).encode())


def set_fave(file: str, on: bool) -> str:
    """Mark (or unmark) a generated image or video as a fave; returns its path, new when the fave mark renamed it. Its
    Export .txt, when there is one beside it, is renamed with it."""
    if type(on) is not bool:
        raise ValueError("Fave must be on or off.")
    with _lock:
        job = next((j for j in JOBS.values() if file in j["files"]), None)
        if not job or not safe_image_path(file):
            raise ValueError("That file is not one of the generated images or videos.")
        faves = job.setdefault("faves", {})
        if on == (file in faves):
            return file
        mark = fave_mark() if on else faves[file]
        new = fave_name(file, mark, on)
        if new != file:
            if Path(new).exists():
                raise ValueError(f"{Path(new).name} already exists in that folder.")
            os.rename(file, new)
            txt_old, txt_new = Path(file).with_suffix(".txt"), Path(new).with_suffix(".txt")
            if txt_old.is_file() and not txt_new.exists():
                os.rename(txt_old, txt_new)
            for j in JOBS.values():
                j["files"] = [new if f == file else f for f in j["files"]]
            for b in BATCHES.values():
                for key in ("draft", "params"):
                    if key in b:
                        b[key] = _swap_path(b[key], file, new)
            ALLOWED_FILES.discard(file)
            ALLOWED_FILES.add(new)
            _rename_in_refurls(file, new)
        faves.pop(file, None)
        if on:
            faves[new] = mark if new != file else ""
        _fave_in_history(file, new, faves.get(new) if on else None)
    return new


def job_due(job: dict) -> float | None:
    """When a running job's output is expected (epoch seconds), for the countdown on its tile; None without history."""
    if job.get("status") != "running" or job.get("expect") is None or not job.get("submitted"):
        return None
    return round(job["submitted"] + job["expect"], 1)


def public_batch(b: dict) -> dict:
    d = saved_draft(b)
    settings = {k: d[k] for k in ("options", "format", "duration", "seed") if d.get(k) is not None}
    return dict(settings=settings, id=b["id"], created=b["created"], model=b["model"], prompt=b["prompt"], kind=batch_kind(b),
                accepted_generations=b.get("accepted_generations", (b.get("draft") or {}).get("count") or len(b["jobs"])),
                **batch_look(b), uploaded=b.get("uploaded", []),
                jobs=[{**{k: JOBS[j][k] for k in ("id", "index", "status", "error", "files", "request_id")},
                       **({"draft_id": JOBS[j]["draft_id"]} if JOBS[j].get("draft_id") else {}),
                       "resumable": bool(JOBS[j].get("resumable")), "faves": dict(JOBS[j].get("faves") or {}),
                       "due": job_due(JOBS[j])}
                      for j in b["jobs"]])


# The page shows the results a page of RESULTS_SHOWN batches at a time, newest first (page 0 is the newest). A set filter
# or search reaches the whole history first, so an older match is not lost behind newer batches; the page sends them and
# the page number as /api/batches query fields (Core.batchQuery), and the X-Mondocraft-Older header says whether an older page follows.
RESULTS_SHOWN = 200
_VIDEO_FILE = re.compile(r"\.(mp4|mov|webm)$", re.I)
_AUDIO_FILE = re.compile(r"\.(mp3|wav|flac|m4a|ogg|aac)$", re.I)


def batch_kind(b: dict) -> str:
    """Image, video, music or 3D: the model, persisted kind, or files of a removed model."""
    m = MODELS.get(b["model"])
    if m:
        return m.get('kind') or 'image'
    if b.get('kind') == '3d':
        return '3d'
    if b.get('kind') == 'audio':
        return 'audio'
    if any(Path(f).suffix.lower() in MODEL_EXT for j in b['jobs'] for f in JOBS[j]['files']):
        return '3d'
    files = [f for j in b["jobs"] for f in JOBS[j]["files"]]
    if any(_VIDEO_FILE.search(f) for f in files):
        return "video"
    if any(_AUDIO_FILE.search(f) for f in files):
        return "audio"
    return "image"


def batch_look(b: dict) -> dict:
    """A batch's aspect ratio, resolution and reference image count, for the results and their filters."""
    d = saved_draft(b)
    return dict(aspect=d.get("aspect") or None, resolution=d.get("resolution") or None, refs=len(d.get("refs") or []))


def aspect_shape(aspect) -> str:
    """'landscape', 'portrait' or 'square' for a 'W:H' aspect ratio; '' when it has none (Auto, or no aspect)."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)", str(aspect or ""))
    if not m or not float(m[2]):
        return ""
    w, h = float(m[1]), float(m[2])
    return "landscape" if w > h else "portrait" if w < h else "square"


def prompt_key(text) -> str:
    """A prompt with its runs of white space made single and its ends trimmed, to compare two prompts (Core.promptKey)."""
    return " ".join(str(text or "").split())


def batch_matches(b: dict, f: dict) -> bool:
    """Whether a batch passes the page's search words and filters (the same rules as Core.filterBatches)."""
    prompt = str(b.get("prompt") or "").lower()
    if not all(w in prompt for w in f.get("words") or []):
        return False
    if f.get("prompt") and prompt_key(b.get("prompt")) != f["prompt"]:
        return False
    if f.get("models") and b["model"] not in f["models"]:
        return False
    if f.get("providers") and MODELS.get(b["model"], {}).get("provider", "") not in f["providers"]:
        return False
    if f.get("type") and batch_kind(b) != f["type"]:
        return False
    if f.get("aspects") or f.get("shape") or f.get("resolutions") or f.get("refs"):
        look = batch_look(b)
        if f.get("aspects") and look["aspect"] not in f["aspects"]:
            return False
        if f.get("shape") and aspect_shape(look["aspect"]) != f["shape"]:
            return False
        if f.get("resolutions") and look["resolution"] not in f["resolutions"]:
            return False
        if f.get("refs") and (look["refs"] > 0) != (f["refs"] == "with"):
            return False
    if f.get("fave") and not any(JOBS.get(j, {}).get("faves") for j in b["jobs"]):
        return False
    if f.get("after") is not None and b["created"] < f["after"]:
        return False
    return f.get("before") is None or b["created"] < f["before"]


def batch_filter(q: dict) -> dict:
    """The filter fields of an /api/batches query (q from parse_qs)."""
    def num(key):
        try:
            return float(q[key][0])
        except (KeyError, IndexError, ValueError):
            return None
    return {"words": " ".join(q.get("q") or []).lower().split(), "models": set(q.get("model") or []),
            "providers": set(q.get("provider") or []), "type": (q.get("type") or [""])[0], "after": num("after"), "before": num("before"),
            "aspects": set(q.get("aspect") or []), "shape": (q.get("shape") or [""])[0],
            "resolutions": set(q.get("resolution") or []), "refs": (q.get("refs") or [""])[0], "fave": (q.get("fave") or [""])[0],
            "prompt": prompt_key((q.get("prompt") or [""])[0])}


def matching_batches(f: dict | None = None) -> list[dict]:
    """Every batch that passes the filter (all batches without one), newest first."""
    batches = sorted(BATCHES.values(), key=lambda b: -b["created"])
    return [b for b in batches if batch_matches(b, f)] if f else batches


def results_page(q: dict) -> int:
    """The page number of an /api/batches query (0, the newest, when it has none or a broken one)."""
    try:
        return max(0, int((q.get("page") or ["0"])[0]))
    except ValueError:
        return 0


def shown_batches(f: dict | None = None, page: int = 0) -> list[dict]:
    """One page of RESULTS_SHOWN batches that pass the filter, newest first; page 0 is the newest."""
    return matching_batches(f)[page * RESULTS_SHOWN:(page + 1) * RESULTS_SHOWN]


def history_models() -> list[str]:
    """Every model the history holds a batch of, for the results filter's model list."""
    return sorted({b["model"] for b in BATCHES.values()})


def history_looks() -> dict:
    """Every aspect ratio and resolution the history holds a batch of, for the results filter's lists."""
    looks = [batch_look(b) for b in BATCHES.values()]
    return {"aspects": sorted({x["aspect"] for x in looks if x["aspect"]}),
            "resolutions": sorted({x["resolution"] for x in looks if x["resolution"]})}


def load_history() -> None:
    PROMPT_SUCCESSES.clear()
    IMAGE_PROMPT_USES.clear()
    RECORDED_JOBS.clear()
    if REF_CACHE.is_dir():
        ALLOWED_FILES.update(str(f) for f in REF_CACHE.iterdir() if f.is_file() and not f.is_symlink())
    batches: dict[str, dict] = {}
    for e in iter_history_entries():  # not strict: Options names lines the key cannot open
        _count_prompt_success(e)
        if not Path(e["path"]).exists():
            continue
        ALLOWED_FILES.add(e["path"])
        b = batches.setdefault(e["batch"], dict(id=e["batch"], created=e.get("started") or e["created"], params={}, ref_urls=[],
                                                jobs=[], model=e["model"], prompt=e["prompt"], kind=e.get("kind")))
        if e.get("draft"):
            b["draft"] = e["draft"]
            b["params"] = {k: e["draft"].get(k) for k in ("aspect",)}
        elif "draft" not in b and e.get("params") is not None:  # older entry: rebuild from the request that was sent
            pr, mm = e["params"], MODELS.get(e["model"], {})
            b["draft"] = dict(model=e["model"], prompt=e["prompt"], aspect=pr.get("aspect_ratio"),
                              resolution=pr.get("resolution"), format=pr.get("output_format"),
                              options={o["key"]: pr[o["key"]] for o in mm.get("options", []) if o["key"] in pr},
                              seed=pr.get("seed"), count=1, refs=[])
            b["params"] = {"aspect": pr.get("aspect_ratio")}
            b["_derived"] = True
        if e["job"] not in JOBS:
            JOBS[e["job"]] = dict(id=e["job"], batch=e["batch"], index=0, status="done", error=None,
                                  files=[], request_id=None)
            b["jobs"].append(e["job"])
        JOBS[e["job"]]["files"].append(e["path"])
        if e.get("draft_id"):
            JOBS[e["job"]]["draft_id"] = e["draft_id"]
        if e.get("fave") is True:
            JOBS[e["job"]].setdefault("faves", {})[e["path"]] = e.get("fave_mark") or ""
    for b in batches.values():  # how many generations the old batch had
        if b.pop("_derived", False):
            seq = MODELS.get(b["model"], {}).get("sequential")
            b["draft"]["count"] = max(1, sum(len(JOBS[j]["files"]) for j in b["jobs"]) if seq else len(b["jobs"]))
    BATCHES.update(batches)


# --------------------------------------------------------------------------
# Startup watch for models WaveSpeed has not released yet. Reads the public model pages (free, no API key):
# a missing page is a 404, and a live page embeds the model's request schema including the resolution list.
# start.sh asks /api/upcoming and prints any note, so the user can ask the agent to add the new options.
# --------------------------------------------------------------------------
SITE = provider.SITE
UPCOMING: dict = {"done": False, "notes": [], "unknown": []}
MODEL_UPDATES: dict = {"checking": False, "error": ""}


def model_updates_state() -> dict:
    try:
        saved = json.loads(MODEL_UPDATES_FILE.read_text())
    except (FileNotFoundError, ValueError):
        saved = {}
    return {"checking": MODEL_UPDATES["checking"], "error": MODEL_UPDATES["error"],
            "initialized": isinstance(saved.get("known"), list),
            "pending": saved.get("pending", []) if isinstance(saved.get("pending"), list) else []}


def check_model_updates() -> dict:
    """Compare successful WaveSpeed catalog responses; the first one establishes a baseline."""
    status, raw = http("GET", f"{BASE}/models", key=get_key(), timeout=60)
    if status != 200:
        raise WSError(f"WaveSpeed model list returned HTTP {status}.")
    result = json.loads(raw)
    if result.get("code") != 200 or not isinstance(result.get("data"), list):
        raise WSError("WaveSpeed returned an invalid model list.")
    catalog = {}
    for item in result["data"]:
        if not isinstance(item, dict):
            continue
        model_id = item.get("model_id")
        if isinstance(model_id, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", model_id):
            catalog[model_id] = {"id": model_id, "name": str(item.get("name") or model_id),
                                 "type": str(item.get("type") or "")}
    if not catalog:
        raise WSError("WaveSpeed returned an empty model list.")
    with _lock:
        saved = _read_model_updates()
        known = set(saved.get("known", [])) if isinstance(saved.get("known"), list) else None
        pending = saved.get("pending", []) if isinstance(saved.get("pending"), list) else []
        if known is not None:
            pending_ids = {item.get("id") for item in pending if isinstance(item, dict)}
            pending += [item for model_id, item in catalog.items() if model_id not in known and model_id not in pending_ids]
        saved.update(known=sorted(set(catalog) | (known or set())), pending=pending)  # keeps other providers' records
        _write_model_updates(saved)
    return model_updates_state()


def _model_updates_thread() -> None:
    try:
        check_model_updates()
        MODEL_UPDATES["error"] = ""
    except Exception as e:
        MODEL_UPDATES["error"] = str(e)
    finally:
        MODEL_UPDATES["checking"] = False


def start_model_updates_check() -> dict:
    with _lock:
        if not MODEL_UPDATES["checking"]:
            if not key_status() == "ready":
                raise ValueError("Unlock or save your WaveSpeed API key to check models.")
            MODEL_UPDATES.update(checking=True, error="")
            threading.Thread(target=_model_updates_thread, daemon=True).start()
    return model_updates_state()


def dismiss_model_updates() -> dict:
    with _lock:
        try:
            saved = json.loads(MODEL_UPDATES_FILE.read_text())
        except (FileNotFoundError, ValueError):
            saved = {}
        saved["pending"] = []
        tmp = MODEL_UPDATES_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(saved, indent=2))
        os.chmod(tmp, 0o600)
        tmp.replace(MODEL_UPDATES_FILE)
    return model_updates_state()


DISCOUNT_SYNC: dict = {"checking": False, "error": ""}
DISCOUNT_SYNC_INTERVAL = 86400  # seconds between automatic discount checks: once a day, across restarts too


def discount_sync_state() -> dict:
    cfg = load_config()
    changes = cfg.get("discount_changes") if isinstance(cfg.get("discount_changes"), list) else []
    return {"checking": DISCOUNT_SYNC["checking"], "error": DISCOUNT_SYNC["error"],
            "checked": cfg.get("discounts_checked"), "changes": changes}


def _discount_quote_params(model_id: str, m: dict) -> tuple[dict, list[str]]:
    """Default settings for one free price quote; image-only video models get a placeholder first frame."""
    n_refs = max(1 if m.get("needs_image") else 0, m.get("min_refs", 0))
    refs = ["https://example.com/frame.png"] * n_refs
    params = dict(model=model_id, prompt="Price quote", aspect=m.get("default_aspect"),
                  resolution=m.get("default_resolution"), format=m.get("default_format"),
                  duration=m.get("default_duration"), ref_mode="frames" if refs else None,
                  options={o["key"]: o["default"] for o in m["options"]})
    if m.get('api_fields', {}).get('model'):
        params['api_inputs'] = {'model': 'https://example.com/model.glb'}
    if m.get("media_clip_range"):
        params["api_inputs"] = {"videos": [provider.MERGER_QUOTE_CLIP] * 2}
    return params, refs


def discount_models() -> list[str]:
    """Every WaveSpeed model: the Options model list tags each discounted one, picked or not."""
    return [k for k, m in MODELS.items() if model_provider(m) is provider]


def discount_alert_models() -> set[str]:
    """List-priced models (their discount feeds the cost) plus the picker's models: the ones whose failed checks and
    every discount change are reported. Other models are announced only when their discount is new or grows."""
    shown = set(visible_models())
    return {k for k in discount_models() if k in PRICES or k in shown}


DISCOUNT_SYNC_WORKERS = 4  # parallel free price quotes, so checking every model stays quick


def sync_discounts() -> dict:
    """Read WaveSpeed's current discount for every WaveSpeed model from its free price API.
    Models priced by WaveSpeed quotes already include the discount; their figure is for display only."""
    key = get_key()
    alert = discount_alert_models()
    found, errors = {}, []

    def quote(model_id: str) -> tuple[float, float]:
        params, refs = _discount_quote_params(model_id, MODELS[model_id])
        path, payload = build_payload(params, refs, 0)
        return provider.quote_price(http, BASE, path, payload, key)

    models = discount_models()
    with ThreadPoolExecutor(max_workers=DISCOUNT_SYNC_WORKERS) as pool:
        futures = [pool.submit(quote, k) for k in models]
    for model_id, fut in zip(models, futures):
        try:
            unit, discounted = fut.result()
        except Exception as e:
            if model_id in alert:
                errors.append(f"{MODELS[model_id]['label']}: {e}")
            continue
        if unit > 0:
            found[model_id] = round(max(0.0, min(100.0, 100 * (1 - discounted / unit))), 4)
    with _lock:
        cfg = load_config()
        previous = {**DEFAULT_DISCOUNTS, **cfg.get("discounts", {})}
        # Unseen changes since the user last dismissed them; a model keeps its oldest unseen value as "from".
        pending = {c["model"]: c for c in cfg.get("discount_changes", []) if isinstance(c, dict) and c.get("model") in MODELS}
        for model_id, pct in found.items():
            if model_id not in alert and model_id not in previous:
                continue  # first check of a model outside the picker: recorded quietly, not announced
            before = float(pending[model_id]["from"]) if model_id in pending else float(previous.get(model_id, 0))
            if abs(before - pct) < 1e-6 or (model_id not in alert and pct < before):
                pending.pop(model_id, None)  # outside the picker only new or bigger discounts are announced
            else:
                pending[model_id] = {"model": model_id, "label": MODELS[model_id]["label"], "from": before, "to": pct,
                                     "in_picker": model_id in alert}
        cfg["discount_changes"] = [pending[k] for k in MODELS if k in pending]
        cfg["discounts"] = {**cfg.get("discounts", {}), **found}
        if found:
            cfg["discounts_checked"] = time.time()
        save_config(cfg)
    if errors:
        raise WSError("Discount check failed for " + "; ".join(errors))
    return discount_sync_state()


def dismiss_discount_changes() -> dict:
    with _lock:
        cfg = load_config()
        cfg["discount_changes"] = []
        save_config(cfg)
    return discount_sync_state()


def _discount_sync_thread() -> None:
    try:
        sync_discounts()
        DISCOUNT_SYNC["error"] = ""
    except Exception as e:
        DISCOUNT_SYNC["error"] = str(e)
    finally:
        DISCOUNT_SYNC["checking"] = False


def start_discount_sync() -> dict:
    with _lock:
        if not DISCOUNT_SYNC["checking"]:
            if key_status() != "ready":
                raise ValueError("Unlock or save your WaveSpeed API key to check discounts.")
            DISCOUNT_SYNC.update(checking=True, error="")
            threading.Thread(target=_discount_sync_thread, daemon=True).start()
    return discount_sync_state()


def _read_model_updates() -> dict:
    try:
        saved = json.loads(MODEL_UPDATES_FILE.read_text())
    except (FileNotFoundError, ValueError):
        saved = {}
    return saved if isinstance(saved, dict) else {}


def _write_model_updates(data: dict) -> None:
    tmp = MODEL_UPDATES_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    os.chmod(tmp, 0o600)
    tmp.replace(MODEL_UPDATES_FILE)


PROVIDER_KNOWN_LIMIT = 500  # newest model IDs remembered per provider; older ones are past every recent page


def check_provider_new_models(mod, base: str, key: str) -> None:
    """Announce models a provider published since its first check (the first check records quietly)."""
    recent = mod.recent_models(http, base, key)
    with _lock:
        saved = _read_model_updates()
        mine = saved.get(mod.KEY_NAME) if isinstance(saved.get(mod.KEY_NAME), dict) else None
        ids = [m["id"] for m in recent]
        newest = max((m["date"] for m in recent if m["date"]), default="")
        if mine is None:
            saved[mod.KEY_NAME] = {"known": ids, "since": newest}
        else:
            known, since = set(mine.get("known") or []), str(mine.get("since") or "")
            pending = saved.get("pending", []) if isinstance(saved.get("pending"), list) else []
            listed = {(x.get("provider"), x.get("id")) for x in pending if isinstance(x, dict)}
            pending += [m for m in recent if m["id"] not in known and m["date"] >= since
                        and (mod.KEY_NAME, m["id"]) not in listed]
            saved["pending"] = pending
            saved[mod.KEY_NAME] = {"known": (ids + [k for k in mine.get("known") or [] if k not in ids])[:PROVIDER_KNOWN_LIMIT],
                                   "since": max(since, newest)}
        _write_model_updates(saved)


def provider_price_endpoints(mod) -> dict[str, str]:
    """Each of a provider's models and the endpoint whose live price stands for it."""
    return {k: m["endpoint"] for k, m in MODELS.items() if model_provider(m) is mod and m.get("endpoint")}


def check_provider_price_drops(mod, base: str, key: str) -> None:
    """Record each model's live base price; announce a drop in the price-changes popup (rises are recorded quietly)."""
    endpoints = provider_price_endpoints(mod)
    found = {}
    if hasattr(mod, "live_unit_prices"):  # one request for many models instead of one per model
        live = mod.live_unit_prices(http, base, key, endpoints.values())
        found = {model_id: live[e] for model_id, e in endpoints.items() if e in live}
    else:
        for model_id, endpoint in endpoints.items():
            try:
                found[model_id] = mod.live_unit_price(http, base, key, endpoint)
            except Exception as e:
                print(f"{mod.DISPLAY_NAME} price check failed for {model_id}: {e}", flush=True)
    with _lock:
        cfg = load_config()
        prices = cfg.get("provider_prices") if isinstance(cfg.get("provider_prices"), dict) else {}
        before = prices.get(mod.KEY_NAME) if isinstance(prices.get(mod.KEY_NAME), dict) else {}
        changes = [c for c in cfg.get("discount_changes", []) if isinstance(c, dict)]
        listed = {c["model"]: c for c in changes if "from_price" in c}
        for model_id, (price, unit) in found.items():
            old = before.get(model_id)
            if not isinstance(old, dict) or old.get("unit") != unit or price >= float(old.get("price", 0)) - 1e-9:
                continue
            if model_id in listed:  # dropped again before the popup was dismissed: keep the first price as "from"
                listed[model_id]["to_price"] = price
            else:
                changes.append({"model": model_id, "label": MODELS[model_id]["label"], "provider": mod.DISPLAY_NAME,
                                "from_price": float(old["price"]), "to_price": price, "unit": unit})
        prices[mod.KEY_NAME] = {**before, **{k: {"price": p, "unit": u} for k, (p, u) in found.items()}}
        cfg["provider_prices"] = prices
        if hasattr(mod, "price_lists"):  # whole price lists (every size and quality), for quotes after a restart
            lists = cfg.get("provider_price_lists") if isinstance(cfg.get("provider_price_lists"), dict) else {}
            cfg["provider_price_lists"] = {**lists, mod.KEY_NAME: mod.price_lists()}
        cfg["discount_changes"] = changes
        save_config(cfg)


PRICE_CHECK_INTERVAL = 86400  # seconds between price checks of each provider: once a day, across restarts too


def _price_check_due(mod) -> bool:
    """Whether a day has passed since the provider's last price check; if not, reuse the saved prices."""
    cfg = load_config()
    checked = cfg.get("provider_prices_checked") if isinstance(cfg.get("provider_prices_checked"), dict) else {}
    last = checked.get(mod.KEY_NAME)
    if isinstance(last, (int, float)) and time.time() - last < PRICE_CHECK_INTERVAL:
        if hasattr(mod, "remember_prices"):
            saved = (cfg.get("provider_prices") or {}).get(mod.KEY_NAME) or {}
            endpoints = provider_price_endpoints(mod)
            extra = {}
            if hasattr(mod, "price_lists"):
                lists = cfg.get("provider_price_lists") if isinstance(cfg.get("provider_price_lists"), dict) else {}
                extra["lists"] = lists.get(mod.KEY_NAME) if isinstance(lists.get(mod.KEY_NAME), dict) else {}
            mod.remember_prices({endpoints[k]: (float(v["price"]), str(v.get("unit") or "")) for k, v in saved.items()
                                 if k in endpoints and isinstance(v, dict) and "price" in v}, float(last), **extra)
        return False
    return True


def _price_checked(mod) -> None:
    with _lock:
        cfg = load_config()
        checked = cfg.get("provider_prices_checked") if isinstance(cfg.get("provider_prices_checked"), dict) else {}
        cfg["provider_prices_checked"] = {**checked, mod.KEY_NAME: time.time()}
        save_config(cfg)


def check_provider_updates() -> None:
    """Free reads for providers other than WaveSpeed: the new-model list hourly (one request) and live prices once a
    day (one request per 50 models on fal). A failed price check also waits a day, so a refusal is not retried."""
    for mod in CATALOG_PROVIDERS:
        if mod is provider or not provider_connection(mod):
            continue
        base, key = provider_access(mod)
        if hasattr(mod, "recent_models"):
            try:
                check_provider_new_models(mod, base, key)
            except Exception as e:
                print(f"{mod.DISPLAY_NAME} recent models check failed: {e}", flush=True)
        if (hasattr(mod, "live_unit_prices") or hasattr(mod, "live_unit_price")) and _price_check_due(mod):
            try:
                check_provider_price_drops(mod, base, key)
            except Exception as e:
                print(f"{mod.DISPLAY_NAME} price check failed: {e}", flush=True)
            finally:
                _price_checked(mod)


def _provider_updates_loop() -> None:
    while True:
        check_provider_updates()
        time.sleep(MODEL_UPDATES_INTERVAL)


MODEL_UPDATES_INTERVAL = 3600  # seconds between automatic new-model checks while the app runs


def _model_updates_loop() -> None:
    while True:
        if key_status() == "ready":
            try:
                start_model_updates_check()
            except ValueError:
                pass
        time.sleep(MODEL_UPDATES_INTERVAL)


def _discount_sync_loop() -> None:
    while True:
        cfg = load_config()
        last = max((t for t in (cfg.get("discounts_checked"), cfg.get("discounts_attempted"))
                    if isinstance(t, (int, float))), default=0)
        wait = last + DISCOUNT_SYNC_INTERVAL - time.time()
        if wait > 0:  # checked within the day, perhaps before a restart: wait out the rest of the day
            time.sleep(min(wait, 3600))
            continue
        if key_status() == "ready":
            try:
                start_discount_sync()
                with _lock:  # a failed check also waits a day, so a refusal is not retried hourly
                    cfg = load_config()
                    cfg["discounts_attempted"] = time.time()
                    save_config(cfg)
            except ValueError:
                pass
        time.sleep(3600)


def page_resolutions(html: str) -> list[str]:
    return provider.page_resolutions(html)


def check_upcoming() -> dict:
    return provider.check_upcoming(http, SITE)


def _watch_thread() -> None:
    global UPCOMING
    try:
        UPCOMING = check_upcoming()
    except Exception as e:  # a failed look-ahead must never bother the app
        UPCOMING = {"done": True, "notes": [], "unknown": [f"check failed: {e}"]}
    for n in UPCOMING["notes"]:
        print("NOTE:", n, flush=True)


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "mondocraft"
    timeout = BODY_TIMEOUT  # socket timeout: a stalled or truncated upload cannot hold a request open forever

    def log_message(self, *a):  # quiet
        pass

    # Sent with every answer. Framing stays open to this app's own pages: the 3D viewer is an iframe of the page.
    SECURITY_HEADERS = {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "X-Frame-Options": "SAMEORIGIN",
        "Content-Security-Policy": "frame-ancestors 'self'",
    }

    def end_headers(self):
        for k, v in self.SECURITY_HEADERS.items():
            self.send_header(k, v)
        super().end_headers()

    def _send(self, code: int, body: bytes, ctype: str = "application/json", extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, real: Path, mime: str):
        """Whole file, or one byte range of it (video players seek with Range requests)."""
        size = real.stat().st_size
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", "").strip())
        start, end = 0, size - 1
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            else:  # suffix range: the last N bytes
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                return self._send(416, b"", mime, {"Content-Range": f"bytes */{size}"})
        partial = bool(m and (m.group(1) or m.group(2)))
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "max-age=3600")
        self.send_header("Content-Disposition", "inline; filename*=UTF-8''" + quote(real.name))
        if mime == "image/svg+xml":
            # A generated SVG (Nano Banana 3 SVG Layering) opened on its own must not run script in this origin.
            self.send_header("Content-Security-Policy", "sandbox")   # no allow-scripts: script never runs
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with real.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):  # the player moved on, or paused
                pass

    def _json(self, obj, code: int = 200, headers: dict | None = None):
        self._send(code, json.dumps(obj).encode(), extra={"X-Mondocraft-Startup": STARTUP_ID, **(headers or {})})

    def _origin_ok(self) -> bool:
        return network_boundary.origin_ok(self.server, self.client_address[0], self.headers)

    def _local(self) -> bool:
        return network_boundary.local(self.server, self.client_address[0])

    def _device_token(self) -> str:
        if getattr(self.server, "listener_role", None) != "lan":
            return ""
        from http.cookies import CookieError, SimpleCookie
        try:
            jar = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        return jar[DEVICE_COOKIE].value if DEVICE_COOKIE in jar else ""

    def _allowed(self, path: str) -> bool:
        """This computer may do everything; another device needs Network access on and a paired cookie.
        The page and its text load without pairing, so the page can ask for the code."""
        if self._local():
            return True
        if getattr(self.server, "listener_role", None) != "lan" or not lan_enabled():
            return False
        return path in ("/", "/index.html", "/favicon.ico", "/ui_core.js", "/tooltips.js", "/themes.js", "/themes.css", "/api/pair") or path.startswith("/locales/") \
            or device_paired(self._device_token())

    def _refuse_unpaired(self):
        return self._json({"error": "Pair this device with the code shown in Options on the Mondocraft computer.",
                           "pair": True, "language": language_state()}, 401)

    def do_GET(self):
        if not self._origin_ok():
            return self._json({"error": "forbidden"}, 403)
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if not self._allowed(u.path):
            return self._refuse_unpaired()
        if u.path == "/docs/setup.md":
            return self._send(200, (RESOURCES / "docs" / "setup.md").read_bytes(), "text/plain; charset=utf-8")
        if u.path == "/api/network/certificate":
            if not self._local():
                return self._json({"error": "This works on the Mondocraft computer only."}, 403)
            try:
                identity = lan_tls.read(_secrets_dir())
                return self._send(200, identity.ca_pem, "application/x-pem-file", extra={
                    "Content-Disposition": 'attachment; filename="mondocraft-ca.crt"', "Cache-Control": "no-store"})
            except Exception as e:
                return self._json({"error": str(e)}, 400)
        if u.path == "/api/network":  # Options → Network access, on this computer only
            if not self._local():
                return self._json({"error": "Network access is set on the Mondocraft computer."}, 403)
            return self._json(network_state(refresh=bool(q.get("refresh"))))
        if u.path == "/api/folders":  # Browse on another device: the folders on the Mondocraft computer
            return self._json(list_folders((q.get("path") or [""])[0]))
        if u.path in ("/", "/index.html"):
            return self._send(200, page_html(), "text/html; charset=utf-8")
        if u.path == "/favicon.ico":
            return self._send(200, (RESOURCES / "favicon.ico").read_bytes(), "image/vnd.microsoft.icon")
        if u.path == "/viewer3d.html":  # Stereo Bench, opened on demand in its own document
            return self._send(200, (RESOURCES / "viewer3d.html").read_bytes(), "text/html; charset=utf-8")
        if u.path == "/themes.css":
            return self._send(200, (RESOURCES / "themes.css").read_bytes(), "text/css; charset=utf-8")
        if u.path in ("/ui_core.js", "/tooltips.js", "/themes.js"):  # shared page behavior
            return self._send(200, (RESOURCES / u.path[1:]).read_bytes(), "text/javascript; charset=utf-8")
        if u.path.startswith("/locales/") and u.path.endswith(".json"):  # one language's page text
            code = u.path[len("/locales/"):-len(".json")]
            if code == SOURCE_LANGUAGE["code"] or not any(c["code"] == code for c in languages()):
                return self._json({"error": "No such language."}, 404)
            return self._send(200, (LOCALES / f"{code}.json").read_bytes(), "application/json; charset=utf-8")
        if u.path == "/api/state":
            cfg = load_config()
            batches = shown_batches()
            try:
                prompts = list_prompts()
            except PromptFileError:  # Options shows the reason beside the encryption switch
                prompts = []
            return self._json(dict(models=MODELS, prompts=prompts, discounts=get_discounts(),
                                   prompt_encryption=prompt_encryption_state(),
                                   discount_sync=discount_sync_state(), max_generations=max_generations(),
                                   currency=currency_state(cfg), language=language_state(cfg),
                                   visible_models=visible_models(), model_defaults=model_defaults(),
                                   key=key_status(), remembered=remembered(), provider_label=provider.DISPLAY_NAME, nsfw_group=NSFW_GROUP,
                                   provider_labels={name: mod.DISPLAY_NAME for name, mod in PROVIDERS.items()},
                                   money_bag=money_bag_models(), cheaper=cheaper_versions(), remix_styles=remix_styles(),
                                   download_dir=cfg["download_dir"], workspaces=workspace_state(cfg), fave_mark=fave_mark(cfg), dev_mode=bool(cfg.get("dev_mode")),
                                   advanced=advanced_state(cfg), client={"local": self._local()},
                                   api_connections=list_api_connections(), providers=provider_setup(),
                                   history_models=history_models(), history_looks=history_looks(), batches=[public_batch(b) for b in batches]))
        if u.path == "/api/providers":
            return self._json(provider_setup())
        if u.path == "/api/connections":
            return self._json(list_api_connections())
        if u.path == "/api/draft":
            b = BATCHES.get((q.get("batch") or [""])[0])
            return self._json(draft_of(b)) if b else self._json({"error": "unknown batch"}, 404)
        if u.path == "/api/upcoming":
            return self._json(UPCOMING)
        if u.path == "/api/model-updates":
            return self._json(model_updates_state())
        if u.path == "/api/discounts":
            return self._json(dict(discounts=get_discounts(), discount_sync=discount_sync_state(),
                                   money_bag=money_bag_models(), cheaper=cheaper_versions()))
        if u.path == "/api/refurl":  # the still-valid provider URL of a generated image or video
            p = (q.get("p") or [""])[0]
            kind = (q.get("kind") or ["image"])[0]
            real = safe_image_path(p)
            matches = real and ((kind == "video") == (real.suffix.lower() in VIDEO_EXT)) and kind in ("image", "video")
            return self._json({"url": cached_url("file:" + p) if matches else None})
        if u.path == "/api/frame":  # one video frame as a PNG, grabbed by ffmpeg: a result video or a dropped one
            p, src = (q.get("p") or [""])[0], (q.get("src") or [""])[0]
            real = FRAME_SOURCES.get(src) if src else safe_image_path(p)
            if not real or (not src and real.suffix.lower() not in VIDEO_EXT):
                return self._json({"error": "That video is no longer available."}, 404)
            try:
                return self._send(200, video_frame.grab(real, float((q.get("t") or ["0"])[0])), "image/png")
            except (video_frame.FrameError, ValueError) as e:
                return self._json({"error": str(e)}, 400)
        if u.path == "/api/prompts":
            return self._json(list_prompts())
        if u.path == "/api/workspaces/prompts":
            try:
                return self._json(workspace_prompt_choices((q.get("id") or [""])[0]))
            except (ValueError, OSError, PromptFileError) as e:
                return self._json({"error": str(e)}, 400)
        if u.path == "/api/prompts/remix/warming":
            return self._json({"warming": remix_warming()})
        if u.path == "/api/balance/credits":
            try:
                return self._json(credit_balances())
            except Exception as e:
                return self._json({"error": str(e)}, 400)
        if u.path == "/api/balance":
            try:
                return self._json(account_balance_for_model((q.get("model") or [""])[0]))
            except Exception as e:
                return self._json({"error": str(e)}, 400)
        if u.path == "/api/batches":
            matched, page = matching_batches(batch_filter(q)), results_page(q)
            shown = matched[page * RESULTS_SHOWN:(page + 1) * RESULTS_SHOWN]
            older = "1" if len(matched) > (page + 1) * RESULTS_SHOWN else "0"
            return self._json([public_batch(b) for b in shown], headers={"X-Mondocraft-Older": older})
        if u.path == "/file" or u.path.startswith("/file/"):
            # /file/<name>?p=… ends the URL path in the real file name, so a result dragged out of the
            # browser (Firefox names the dropped file after the URL path) keeps its name
            p = (q.get("p") or [""])[0]
            real = safe_image_path(p)
            if not real:
                return self._json({"error": "not found"}, 404)
            mime = mimetypes.guess_type(p)[0] or "application/octet-stream"
            return self._send_file(real, mime)
        self._json({"error": "not found"}, 404)

    @staticmethod
    def _archive_result(payload, code=200):
        return payload, code

    def _restore_result(self, raw):
        import backup
        if not raw:
            return self._archive_result({"error": "Choose a backup zip."}, 400)
        try:
            return self._archive_result(restore_backup(raw, unquote(self.headers.get("X-Backup-Password", ""))))
        except backup.PasswordNeeded as e:
            return self._archive_result({"error": str(e), "password": "needed"}, 400)
        except backup.WrongPassword as e:
            return self._archive_result({"error": str(e), "password": "wrong"}, 400)
        except ValueError as e:
            return self._archive_result({"error": str(e)}, 400)
        except OSError as e:
            return self._archive_result({"error": f"The backup could not be restored: {e.strerror or e}. Nothing was changed."},
                              500)

    def _import_workspace_result(self, raw):
        q = parse_qs(urlparse(self.path).query)
        try:
            return self._archive_result(import_workspace(raw, (q.get("mode") or ["new"])[0], (q.get("folder") or [""])[0],
                                               (q.get("target") or [""])[0], (q.get("downloads") or ["1"])[0] != "0"))
        except ValueError as e:
            return self._archive_result({"error": str(e)}, 400)
        except OSError as e:
            return self._archive_result({"error": f"The workspace could not be imported: {e.strerror or e}."}, 500)

    def do_POST(self):
        # Every answer sent before the body is read in full closes the connection, so unread bytes are never
        # taken for the next request.
        self.close_connection = True
        if not self._origin_ok():
            return self._json({"error": "forbidden"}, 403)
        path = urlparse(self.path).path
        if not self._allowed(path):
            return self._refuse_unpaired()
        try:
            n = content_length(self.headers, body_limit(path))
            if path == "/api/frame-source":  # the raw bytes of a video dropped into the frame picker
                if not n:
                    raise BodyError(400, "The video upload was empty.")
                return self._json({"src": store_frame_source(self.rfile, n)})
            if path == '/api/model-source':
                try:
                    return self._json({'file': store_model_source(self.rfile, n, unquote(self.headers.get('X-File-Name', '')))})
                except ValueError as e:
                    return self._json({'error': str(e)}, 400)
            if path == "/api/merger-media":
                try:
                    url = upload_merger_media(self.rfile, n, unquote(self.headers.get("X-File-Name", "")),
                                              self.headers.get("X-Media-Kind", ""),
                                              unquote(self.headers.get("X-Result-Path", "")))
                    return self._json({"url": url})
                except (ValueError, WSError, RuntimeError) as e:
                    return self._json({"error": str(e)}, 400)
            if path in ("/api/backup/restore", "/api/workspaces/import"):
                try:
                    with archive_operation(), tempfile.TemporaryDirectory(prefix="mondocraft-upload-") as tmp:
                        directory = Path(tmp)
                        with private_files.secret_directory(directory):
                            upload = directory / "archive"
                            private_files.stage(upload, b"", directory)
                            with upload.open("w+b") as stream:
                                copy_body(self.rfile, n, stream)
                                stream.seek(0)
                                if not n:
                                    result = ({"error": "Choose a backup zip." if path == "/api/backup/restore" else "Choose a workspace zip."}, 400)
                                else:
                                    result = self._restore_result(stream) if path == "/api/backup/restore" else self._import_workspace_result(stream)
                    self.close_connection = False
                    return self._json(*result)
                except ArchiveBusy as e:
                    return self._json({"error": str(e)}, 409)
                except OSError as e:
                    return self._json({"error": f"The archive could not be staged: {e.strerror or e}."}, 500)
            raw = read_body(self.rfile, n)
        except BodyError as e:
            return self._json({"error": str(e)}, e.code)
        self.close_connection = False
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return self._json({"error": "bad json"}, 400)
        if path == "/api/pair":
            if getattr(self.server, "listener_role", None) != "lan":
                return self._json({"error": "Pairing requires HTTPS."}, 403)
            token = pair_device(str(body.get("code", "")), self.headers.get("User-Agent", ""))
            if not token:
                return self._json({"error": "wrong code", "wrong_code": True}, 403)
            return self._send(200, b'{"ok": true}', extra={
                "Set-Cookie": f"{DEVICE_COOKIE}={token}; Max-Age=315360000; Path=/; Secure; HttpOnly; SameSite=Strict"})
        if (path.startswith("/api/network") or path in ("/api/browse-folder", "/api/reveal")) and not self._local():
            return self._json({"error": "This works on the Mondocraft computer only."}, 403)
        try:
            if path == "/api/network":
                set_lan_access(body.get("on"))
                return self._json(network_state(refresh=True))
            if path == "/api/network/code":
                pairing_code(new=True)
                return self._json(network_state())
            if path == "/api/network/remove":
                remove_device(str(body.get("id", "")))
                return self._json(network_state())
            if path == "/api/network/certificate/reset":
                reset_lan_certificate()
                return self._json(network_state())
            if path == "/api/network/windows":
                port = LISTENER["tls"].server_port if LISTENER.get("tls") else https_port()
                set_up_windows(port)
                refresh_lan(force=True)
                return self._json(network_state())
            if path == "/api/generate":
                batch = start_batch(body)
                if body.get("save_prompt"):
                    save_prompt(body["prompt"], body["model"],
                                t2i=not body.get("refs") if prompt_kind(body["model"]) == "image" else None)
                return self._json(public_batch(batch))
            if path == "/api/estimate":
                model = body.get("model")
                if model not in MODELS:
                    raise ValueError("Unknown model.")
                return self._json(estimate_cost(model, body.get("resolution"), body.get("options") or {},
                                                int(body.get("reference_count") or 0), body.get("count", 1),
                                                body.get("duration"), aspect=body.get("aspect"),
                                                output_format=body.get("format"), negative=body.get("negative", ""),
                                                ref_mode=body.get("ref_mode"), api_inputs=body.get("api_inputs")))
            if path == "/api/prompts/add":
                if not str(body.get("text", "")).strip():
                    raise ValueError("Enter a prompt to save.")
                save_prompt(body.get("text", ""), body.get("model", ""),
                            t2i=body.get("t2i") if type(body.get("t2i")) is bool else None,
                            kind=body.get("kind") or None)
                return self._json(list_prompts())
            if path == "/api/prompts/delete":
                delete_prompt(body.get("id", ""))
                return self._json(list_prompts())
            if path == "/api/prompts/edit":
                edit_prompt(body.get("id", ""), body.get("text", ""))
                return self._json(list_prompts())
            if path == "/api/prompts/replace":
                ids = body.get("ids")
                if body.get("kind") not in PROMPT_KINDS or not isinstance(ids, list):
                    raise ValueError("Choose the prompts to change.")
                result = replace_in_prompts(body["kind"], body.get("find", ""), body.get("replace", ""),
                                            [str(i) for i in ids])
                return self._json({**result, "prompts": list_prompts()})
            if path == "/api/prompts/replace/undo":
                changed = body.get("changed")
                undo_prompt_replace(changed if isinstance(changed, list) else [])
                return self._json(list_prompts())
            if path == "/api/prompts/remix":
                draft, style, anchored = remix_draft(body.get("kind", ""), style=body.get("style") or "splice",
                                                     anchor=body.get("anchor"))
                return self._json({"prompt": draft, "style": style, "anchored": anchored})
            if path == "/api/prompts/remix/reject":
                reject_remix(body.get("kind", ""), body.get("prompt", ""))
                return self._json({"ok": True})
            if path == "/api/export-info":
                return self._json({"path": export_batch_info(body.get("batch", ""), body.get("file") or None)})
            if path == "/api/fave":
                return self._json({"path": set_fave(body.get("file", ""), body.get("on"))})
            if path == "/api/reveal":
                reveal_file(str(body.get("file", "")))
                return self._json({"ok": True})
            if path == "/api/retry":
                job = JOBS.get(body.get("job", ""))
                if not job or job["status"] != "failed":
                    raise ValueError("Only failed jobs can be retried.")
                retry_job(job)
                return self._json({"ok": True})
            if path == "/api/connections/add":
                return self._json(add_api_connection(body.get("name", ""), body.get("base_url", ""), body.get("key", "")))
            if path == "/api/connections/delete":
                return self._json(delete_api_connection(body.get("id", "")))
            if path == "/api/providers/key":
                result = save_provider_key(str(body.get("provider", "")), str(body.get("key", "")))
                return self._json(dict(result, providers=provider_setup(), key=key_status(), remembered=remembered(),
                                       api_connections=list_api_connections(), visible_models=visible_models()))
            if path == "/api/providers/remove":
                remove_provider_key(str(body.get("provider", "")))
                return self._json(dict(providers=provider_setup(), key=key_status(), remembered=remembered(),
                                       api_connections=list_api_connections()))
            if path == "/api/model-updates/check":
                return self._json(start_model_updates_check())
            if path == "/api/discounts/check":
                return self._json(start_discount_sync())
            if path == "/api/discounts/dismiss":
                return self._json(dismiss_discount_changes())
            if path == "/api/model-updates/dismiss":
                return self._json(dismiss_model_updates())
            if path == "/api/model-defaults":
                return self._json(set_model_defaults(body.get("model"), body.get("values")))
            if path == "/api/browse-folder":  # Options → Download folder → Browse
                return self._json({"path": choose_folder(str(body.get("path") or ""), str(body.get("title") or ""))})
            if path in ("/api/dev/note", "/api/dev/error"):
                if not load_config().get("dev_mode"):
                    raise ValueError("Developer mode is off.")
                if path == "/api/dev/note":
                    return self._json(add_dev_note(body))
                log_page_error(body)
                return self._json({"ok": True})
            if path == "/api/backup":
                return self._json(make_backup(body.get("password")))
            if path == "/api/workspaces/export":
                return self._json(export_workspace(body.get("id"), body.get("downloads") is True))
            if path == "/api/workspaces/new":
                return self._json(new_workspace(body.get("name"), body.get("folder")))
            if path == "/api/workspaces/transfer":
                return self._json(transfer_workspace_prompts(body.get("source"), body.get("destination"),
                                                           body.get("keys"), body.get("mode", "copy")))
            if path == "/api/workspaces/select":
                return self._json(select_workspace(body.get("id")))
            if path == "/api/workspaces/update":
                return self._json(update_workspace(body.get("id"), body))
            if path == "/api/workspaces/remove":
                return self._json(remove_workspace(body.get("id")))
            if path == "/api/options":
                if "advanced" in body:
                    value = body["advanced"]
                    if not isinstance(value, dict):
                        raise ValueError("Advanced options must be an object.")
                    clean = {}
                    for field in ("listen_port", "lan_https_port"):
                        if field in value:
                            port = value[field]
                            if type(port) is not int or not 1 <= port <= 65535:
                                raise ValueError("Port must be a whole number from 1 to 65535.")
                            clean[field] = port
                    if set(value) - {"listen_port", "lan_https_port", "providers"}:
                        raise ValueError("Unknown advanced option.")
                    provider_values = value.get("providers", {})
                    if not isinstance(provider_values, dict) or set(provider_values) - set(PROVIDERS):
                        raise ValueError("Unknown provider settings.")
                    clean_providers = {}
                    for name, values in provider_values.items():
                        if not isinstance(values, dict) or set(values) - set(PROVIDERS[name].ADVANCED_OPTIONS):
                            raise ValueError("Unknown provider setting.")
                        clean_providers[name] = {}
                        for field, item in values.items():
                            spec = PROVIDERS[name].ADVANCED_OPTIONS[field]
                            if spec["type"] == "bool":
                                if type(item) is not bool:
                                    raise ValueError(f"{spec['label']} must be on or off.")
                                clean_providers[name][field] = item
                            elif spec["type"] == "url":
                                if spec.get("api_destination"):
                                    url = validate_api_url(item, allow_remote_http=True)
                                else:  # Human model pages have no API-destination restriction.
                                    url = item.strip() if isinstance(item, str) else ""
                                    parsed = urlparse(url)
                                    if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
                                        raise ValueError(f"{spec['label']} must be an HTTP(S) URL without credentials, query or fragment.")
                                clean_providers[name][field] = url.rstrip("/")
                            elif spec["type"] == "number":
                                if type(item) not in (int, float) or not math.isfinite(item) \
                                        or item < spec.get("minimum", -math.inf):
                                    raise ValueError(f"{spec['label']} must be a number of at least {spec.get('minimum', 0)}.")
                                clean_providers[name][field] = item
                    with _lock:
                        cfg = load_config()
                        proposed = {**cfg, **clean}
                        https_port(proposed, proposed["listen_port"])
                        https_port(proposed)  # includes the effective --port override
                        cfg.update(clean)
                        for name, values in clean_providers.items():
                            cfg["provider_options"][name].update(values)
                        save_config(cfg)
                if "visible_models" in body:
                    value = body["visible_models"]
                    if (not isinstance(value, list) or not value
                            or any(type(k) is not str or k not in MODELS for k in value)
                            or len(value) != len(set(value))):
                        raise ValueError("Choose at least one available model.")
                    with _lock:
                        cfg = load_config()
                        cfg["visible_models"] = value
                        save_config(cfg)
                    if key_status() == "ready":
                        start_discount_sync()  # newly shown models get their discount
                if "encrypt_prompts" in body:
                    set_prompt_encryption(body["encrypt_prompts"])
                if "dev_mode" in body:
                    if type(body["dev_mode"]) is not bool:
                        raise ValueError("Developer mode must be on or off.")
                    with _lock:
                        cfg = load_config()
                        cfg["dev_mode"] = body["dev_mode"]
                        save_config(cfg)
                if "max_generations" in body:
                    value = body["max_generations"]
                    if type(value) is not int or value < 1:
                        raise ValueError("Max generations must be a positive whole number.")
                    with _lock:
                        cfg = load_config()
                        cfg["max_generations"] = value
                        save_config(cfg)
                if "language" in body:
                    if body["language"] != AUTO_LANGUAGE and not any(c["code"] == body["language"] for c in languages()):
                        raise ValueError("Choose a language from the list.")
                    with _lock:
                        cfg = load_config()
                        cfg["language"] = body["language"]
                        save_config(cfg)
                if "currency" in body:
                    if body["currency"] not in CURRENCIES and body["currency"] != AUTO_CURRENCY:
                        raise ValueError("Choose a currency from the list.")
                    with _lock:
                        cfg = load_config()
                        cfg["currency"] = body["currency"]
                        save_config(cfg)
                    if len(currency_state()["rates"]) == 1:  # only USD saved: read the rates now
                        refresh_rates(force=True)
                if "fave_mark" in body:
                    mark = clean_fave_mark(body["fave_mark"])
                    with _lock:
                        cfg = load_config()
                        cfg["fave_mark"] = mark
                        save_config(cfg)
                if body.get("download_dir"):
                    d = Path(body["download_dir"]).expanduser()
                    d.mkdir(parents=True, exist_ok=True)
                    if not os.access(d, os.W_OK):
                        raise ValueError("That folder is not writable.")
                    with _lock:
                        cfg = load_config()
                        cfg["download_dir"] = str(d)
                        save_config(cfg)
                if "discounts" in body:
                    clean = {}
                    for k, v in body["discounts"].items():
                        if k in MODELS:
                            v = float(v or 0)
                            if not 0 <= v <= 100:
                                raise ValueError("Discounts must be between 0 and 100.")
                            clean[k] = v
                    with _lock:
                        cfg = load_config()
                        cfg["discounts"] = {**cfg.get("discounts", {}), **clean}
                        save_config(cfg)
                return self._json({"download_dir": load_config()["download_dir"], "key": key_status(),
                                   "discounts": get_discounts(), "max_generations": max_generations(),
                                   "currency": currency_state(), "language": language_state(),
                                   "visible_models": visible_models(),
                                   "prompt_encryption": prompt_encryption_state(),
                                   "advanced": advanced_state(), "dev_mode": bool(load_config().get("dev_mode")),
                                   "fave_mark": fave_mark()})
            if path == "/api/key/save":
                if not body.get("key", "").strip() or len(body.get("passphrase", "")) < 4:
                    raise ValueError("Enter the API key and a passphrase of at least 4 characters.")
                store_key(body["key"].strip(), body["passphrase"], bool(body.get("remember")))
                start_discount_sync()
                return self._json({"key": key_status(), "remembered": remembered()})
            if path == "/api/key/unlock":
                unlock_key(body.get("passphrase", ""), bool(body.get("remember")))
                start_discount_sync()
                return self._json({"key": key_status(), "remembered": remembered()})
            if path == "/api/key/unremember":
                unremember_key()
                return self._json({"key": key_status(), "remembered": remembered()})
            if path == "/api/key/forget":
                forget_key()
                return self._json({"key": key_status(), "remembered": remembered()})
            self._json({"error": "not found"}, 404)
        except Exception as e:
            self._json({"error": str(e)}, 400)


def configure_output_streams():
    """Keep startup and worker output writable in Windows consoles and redirected logs."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, OSError, TypeError, ValueError):
                # Embedded runners and closed/captured streams can reject reconfiguration.
                pass


def main():
    configure_output_streams()
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, help="Listening port; overrides the port saved in Options")
    a = ap.parse_args()
    private_files.harden_existing(_secrets_dir())
    cfg = load_config()
    global BASE, SITE
    wave = cfg["provider_options"][provider.KEY_NAME]
    BASE = os.environ.get("WAVESPEED_BASE_URL", wave["base_url"]).rstrip("/")
    SITE = os.environ.get("MONDOCRAFT_SITE", wave["site_url"]).rstrip("/")
    apply_data_folder_env()
    use_workspace()
    load_history()
    auto_unlock()
    threading.Thread(target=warm_remix, daemon=True).start()
    port = a.port if a.port is not None else cfg["listen_port"]
    if wave["startup_check_enabled"] and not os.environ.get("MONDOCRAFT_NO_CHECK"):
        threading.Thread(target=_watch_thread, daemon=True).start()
        threading.Thread(target=_model_updates_loop, daemon=True).start()
    if not os.environ.get("MONDOCRAFT_NO_CHECK"):
        threading.Thread(target=_discount_sync_loop, daemon=True).start()
        threading.Thread(target=_rates_loop, daemon=True).start()
        threading.Thread(target=_provider_updates_loop, daemon=True).start()
    else:
        UPCOMING["done"] = True
    print(f"mondocraft on http://127.0.0.1:{port}  (workspace {active_workspace()['name']}, downloads → {save_dir()}"
          + (f", data → {DATA_FOLDER})" if DATA_FOLDER else ")"), flush=True)
    try:
        srv = local_server(("127.0.0.1", port), Handler)
    except OSError as e:
        print(f"mondocraft could not use port {port}: {e}", file=sys.stderr, flush=True)
        os._exit(1)
    LISTENER["srv"] = srv
    LISTENER["lan_port"] = cfg.get("lan_https_port", 9443)
    _tls_stop.clear()
    # TLS setup runs independently: even a slow certificate/Windows check cannot delay local control.
    def start_tls():
        refresh_lan(force=True)
        _tls_loop()
    worker = threading.Thread(target=start_tls, name="lan-lifecycle", daemon=True)
    worker.start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        _tls_stop.set()
        worker.join(timeout=65)
        with _tls_lock:
            _stop_tls()
        srv.server_close()
        LISTENER["srv"] = None



if __name__ == "__main__":
    main()
