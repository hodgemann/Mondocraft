"""API provider definitions and adapters for mondocraft."""


class ProviderError(Exception):
    """A provider refused or failed a request. rejected=True: the provider definitively refused this request
    (bad input or moderation), so it counts against the prompt and must not be resumed."""

    def __init__(self, message: str, *, rejected: bool = False):
        super().__init__(message)
        self.rejected = rejected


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
