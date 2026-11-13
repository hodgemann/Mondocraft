"""Model-agnostic reference image tags.

In a prompt the user names reference images as `@image 1`, `@image 2`, ... (the number is the reference slot,
counted from 1), the same way for every model. Saved prompts, history and drafts keep these tags. Only the
prompt actually sent to a model has them converted to that model's own wording, given by the model's
`ref_tag` template: `{n}` is the image's position among the images sent, counted from 1, and `{i}` the same
position counted from 0. Empty slots are not sent, so a tag can point at a later position than its slot number.
"""
from __future__ import annotations

import re

DEFAULT_TEMPLATE = "image {n}"
# `@image 2`, `@Image2`; not part of an e-mail address or a longer word.
TAG = re.compile(r"(?<![\w@])@image ?(\d+)(?![\w])", re.IGNORECASE)


def _occupied(ref: dict) -> bool:
    return bool((ref.get("url") or "").strip() or ref.get("file") or ref.get("data"))


def sent_slots(refs: list[dict] | None, limit: int | None = None) -> list[int]:
    """The slot (counted from 0) of each image that is sent, in sending order. A reference without a slot
    number (an MCP call) takes its place in the list."""
    refs = list(refs or [])[:limit] if limit is not None else list(refs or [])
    return [r.get("slot", i) if isinstance(r.get("slot", i), int) else i for i, r in enumerate(refs) if _occupied(r)]


def tag_numbers(text: str) -> list[int]:
    """The slot numbers the prompt's tags name, in order of appearance, without repeats."""
    return list(dict.fromkeys(int(m.group(1)) for m in TAG.finditer(text or "")))


def missing_tags(text: str, slots: list[int]) -> list[int]:
    """Tag numbers whose slot sends no image."""
    return [n for n in tag_numbers(text) if n - 1 not in slots]


def convert(text: str, template: str | None, slots: list[int]) -> str:
    """The prompt with each tag in the model's wording. A tag whose slot sends no image stays as typed."""
    template = template or DEFAULT_TEMPLATE

    def one(m: re.Match) -> str:
        slot = int(m.group(1)) - 1
        if slot not in slots:
            return m.group(0)
        pos = slots.index(slot)
        return template.format(n=pos + 1, i=pos)

    return TAG.sub(one, text or "")
