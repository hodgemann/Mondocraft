"""Developer mode: notes taken on the page (Ctrl+Shift+Alt+click) become to-do items in TODO.md.

Each note line carries what an agent needs to find the code at once: the element (tag, id, classes,
visible label), its CSS path, the page state, and the code lines in index.html and ui_core.js that
refer to the element or its nearest ancestors, each with the function or handler that holds it.
The page never sends prompt text: it leaves the label out for elements that show prompts.
"""
from __future__ import annotations

import re
from pathlib import Path

MAX_NOTE = 2000
MAX_REFS = 6
# Top-level code lines that name what follows: functions, constants and handlers assigned to an element.
_HEAD = [
    (re.compile(r"^(?:async\s+)?function\s+(\w+)"), "{0}()"),
    (re.compile(r"^\$\('([\w-]+)'\)\.(on\w+)\s*="), "$('{0}').{1}"),
    (re.compile(r"^\$\('([\w-]+)'\)\.addEventListener\('(\w+)'"), "$('{0}') {1} listener"),
    (re.compile(r"^document\.addEventListener\('(\w+)'"), "document {0} listener"),
    (re.compile(r"^(?:const|let)\s+(\w+)\s*="), "{0}"),
]


def one_line(text, limit: int) -> str:
    """Collapse whitespace (line breaks included) and cut to limit characters."""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= limit else s[:limit - 1] + "…"


def enclosing(lines: list[str], i: int) -> str:
    """The name of the top-level function or handler that holds line i (0-based), or ''."""
    for j in range(i, -1, -1):
        line = lines[j]
        if not line or line[0] in " \t}/*" or line.startswith(("<", ")")):
            continue
        for rx, fmt in _HEAD:
            m = rx.match(line)
            if m:
                return fmt.format(*m.groups())
        return ""
    return ""


def _patterns(target: dict) -> list[tuple[str, re.Pattern]]:
    """What to look for, most specific first: the element's own id, the data attributes on it and its near
    ancestors (delegated handlers find them with closest), the ancestors' ids, then the element's classes."""
    def by_id(i):
        return f"#{i}", re.compile(rf"\$\('{re.escape(i)}'\)|['\"]#{re.escape(i)}\b|\bid=\"{re.escape(i)}\"")
    ids = [i for i in target.get("ids") or [] if re.fullmatch(r"[\w-]+", i)]
    own = target.get("id") if target.get("id") in ids else None
    out = [by_id(own)] if own else []
    for a in target.get("data") or []:
        if re.fullmatch(r"[\w-]+", a):
            camel = re.sub(r"-(\w)", lambda m: m.group(1).upper(), a)
            out.append((f"[data-{a}]", re.compile(rf"data-{re.escape(a)}\b|\.dataset\.{re.escape(camel)}\b")))
    out += [by_id(i) for i in ids if i != own]
    for c in target.get("classes") or []:
        if re.fullmatch(r"[\w-]+", c):
            out.append((f".{c}", re.compile(rf"['\"(]\.{re.escape(c)}\b|class=\"(?:[^\"]* )?{re.escape(c)}[ \"]")))
    return out


def code_refs(target: dict, files: list[Path], root: Path) -> list[str]:
    """Up to MAX_REFS 'file:line (holder)' entries for the code that refers to the element, most specific first."""
    texts = {}
    for f in files:
        try:
            texts[f] = f.read_text(encoding="utf-8").split("\n")
        except OSError:
            pass
    refs, seen = [], set()
    for _name, rx in _patterns(target):
        for f, lines in texts.items():
            in_style = False
            for i, line in enumerate(lines):
                if "<style" in line:
                    in_style = True
                if "</style>" in line:
                    in_style = False
                    continue
                if in_style or (f, i) in seen or not rx.search(line):
                    continue
                seen.add((f, i))
                holder = "markup" if line.lstrip().startswith("<") else enclosing(lines, i)
                rel = f.relative_to(root).as_posix() if f.is_relative_to(root) else f.name
                refs.append(f"{rel}:{i + 1}" + (f" ({holder})" if holder else ""))
                if len(refs) >= MAX_REFS:
                    return refs
        if refs and _name.startswith("#"):
            return refs  # the element's own id, or the nearest ancestor id with code, is precise enough
    return refs


def describe(target: dict) -> str:
    """tag#id.class "label" for the element itself."""
    tag = one_line(target.get("tag"), 20).lower() or "element"
    ident = f"#{target['id']}" if target.get("id") else ""
    classes = "".join(f".{c}" for c in (target.get("classes") or [])[:4])
    label = one_line(target.get("label"), 80)
    return f"`{tag}{ident}{classes}`" + (f' "{label}"' if label else "")


def note_line(note: str, target: dict, page: dict, refs: list[str]) -> str:
    """The to-do line for one note."""
    parts = [f"on {describe(target)}"]
    if target.get("path"):
        parts.append(f"CSS path `{one_line(target['path'], 300)}`")
    if target.get("handler"):
        parts.append(f"handler `{one_line(target['handler'], 160)}`")
    state = ", ".join(f"{k} {one_line(v, 60)}" for k, v in page.items() if v not in (None, "", False))
    if state:
        parts.append(f"page: {state}")
    if refs:
        parts.append("code: " + ", ".join(refs))
    return f"- [ ] Dev note: {one_line(note, MAX_NOTE)} — " + "; ".join(parts) + "."


def append_todo(todo: Path, line: str) -> None:
    """Add a line at the end of the to-do list (created when missing)."""
    text = todo.read_text(encoding="utf-8") if todo.exists() else "# To-do\n\n"
    if not text.endswith("\n"):
        text += "\n"
    todo.write_text(text + line + "\n", encoding="utf-8")
