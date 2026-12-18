"""The app document: what the shell's frame loads (mini-apps/isolation).

The service builds it from the version's HTML, with the SDK and the libraries
the version names inlined right after its `<head>` tag. Inlined, because the
document runs with an opaque origin: its own requests count as cross-site, so
the browser would send no Access cookie and Access would refuse any file it
asked for. The policy below gives it scripts and styles only inline, no
connection, no form target, and no way out of its frame but navigating the
frame itself, which no policy can stop (docs/mini-apps.md#security-model)."""

from __future__ import annotations

import os
import re
from importlib import resources

from .config import LIBRARIES

# Sent with every app document. `sandbox` without allow-same-origin gives it an
# opaque origin, whoever frames it; the shell's iframe carries the same sandbox.
def document_csp(origin: str) -> str:
    return (
        "sandbox allow-scripts allow-forms; default-src 'none'; script-src 'unsafe-inline'; "
        "style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:; "
        f"connect-src 'none'; form-action 'none'; frame-ancestors {origin}; base-uri 'none'; "
        "object-src 'none'; worker-src 'none'; manifest-src 'none'; frame-src 'none'"
    )


PERMISSIONS = (
    "accelerometer=(), camera=(), display-capture=(), geolocation=(), gyroscope=(), hid=(), magnetometer=(), "
    "microphone=(), midi=(), payment=(), publickey-credentials-get=(), serial=(), usb=(), xr-spatial-tracking=()"
)

_HEAD = re.compile(r"<head\b[^>]*>", re.IGNORECASE)
_HTML = re.compile(r"<html\b[^>]*>", re.IGNORECASE)
_DOCTYPE = re.compile(r"<!doctype\b[^>]*>", re.IGNORECASE)
# What would end an inline script early, or change how the parser reads it.
_UNSAFE = ("</script", "<!--")


class Libraries:
    """The SDK and the libraries, read once at start and checked to be safe to
    inline."""

    def __init__(self, libs_dir: str):
        self.sdk = (resources.files("lollo_mini_apps") / "static" / "sdk.js").read_text()
        self.code: dict[str, str] = {}
        for name, (file, _global) in LIBRARIES.items():
            path = os.path.join(libs_dir, file)
            with open(path, encoding="utf-8") as f:
                self.code[name] = f.read()
        for name, code in {"sdk": self.sdk, **self.code}.items():
            low = code.lower()
            if any(u in low for u in _UNSAFE):
                raise ValueError(f"the {name} script holds a sequence that would break an inline script")

    def block(self, libraries: list[str]) -> str:
        parts = [f"<script>{self.sdk}</script>"]
        parts += [f"<script>{self.code[n]}</script>" for n in libraries if n in self.code]
        return "".join(parts)


def build(html: str, libraries: list[str], libs: Libraries) -> str:
    """The version's HTML with the scripts inlined after its <head> (or where a
    head would start)."""
    block = libs.block(libraries)
    for pattern in (_HEAD, _HTML, _DOCTYPE):
        m = pattern.search(html)
        if m:
            if pattern is _HEAD:
                return html[: m.end()] + block + html[m.end() :]
            return html[: m.end()] + "<head>" + block + "</head>" + html[m.end() :]
    return "<!doctype html><head>" + block + "</head>" + html
