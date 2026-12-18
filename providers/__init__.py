"""API provider definitions and adapters for mondocraft."""

# Shared by the WaveSpeed and fal Ideogram 4.6 adapters.
IDEOGRAM_QUALITY = ("very_low", "low", "medium", "high")
IDEOGRAM_ASPECTS = ["1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16"]
IDEOGRAM_EDIT_OPTIONS = [
    dict(key="edit_precision", label="Edit precision (edit)", type="select", choices=["regular", "high"], default="regular"),
    dict(key="mask_url", label="Mask image URL (edit)", type="text", default=""),
]


class ProviderError(Exception):
    """A provider refused or failed a request. rejected=True: the provider definitively refused this request
    (bad input or moderation), so it counts against the prompt and must not be resumed. resubmit=True: the request
    is gone or failed for good without counting against the prompt, so a retry submits a new one."""

    def __init__(self, message: str, *, rejected: bool = False, resubmit: bool = False):
        super().__init__(message)
        self.rejected = rejected
        self.resubmit = resubmit


def discover(first=None) -> list:
    """Every provider module in this package, imported: a module counts as a provider when it names itself
    (KEY_NAME, DISPLAY_NAME) and has a model catalog (MODELS). `first` (a module) leads the list; the rest follow
    in module-name order. Adding a provider means adding its module here, with no list to edit elsewhere."""
    import importlib
    import pkgutil
    found = []
    for info in sorted(pkgutil.iter_modules(__path__), key=lambda i: i.name):
        if info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__name__}.{info.name}")
        if all(hasattr(mod, attr) for attr in ("KEY_NAME", "DISPLAY_NAME", "MODELS")):
            found.append(mod)
    if first is not None and first in found:
        found.remove(first)
        found.insert(0, first)
    return found
