"""Secrets the user gives SPA: MCP server keys, headers and sign-in tokens (ADR-0031).

They never go into ``config.json``, the audit log, events or error texts. On Windows they are
kept in one file encrypted with DPAPI, which only the same Windows user can decrypt; the file
sits in SPA's data folder, which no tool may read (ADR-0027 note). Other systems get a store
that refuses to keep secrets until they have one of their own (ADR-0005).

Keys are paths such as ``mcp/<server id>/env/API_KEY``. The secret of the user's own app for a
server is ``mcp/<server id>/app/secret`` (ADR-0078).
"""

from __future__ import annotations

import base64
import json
import re
import sys
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, quote_plus

from spa_core.config import replace_file

MASK = "•••"
MIN_MASKED = 4  # shorter values would hide ordinary words in error texts
_BASIC = re.compile(r"Basic ([A-Za-z0-9+/]{8,}={0,2})")  # a client ID and secret in a header


class SecretsUnavailable(RuntimeError):
    """This system has no secret store SPA can use yet."""


class SecretStore:
    """Secrets in memory: the base for the stores below, and used as is in tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._values: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._values.get(key)

    def set(self, key: str, value: str) -> None:
        with self._lock:
            self._values[key] = value
            self._save()

    def delete(self, key: str) -> None:
        with self._lock:
            if self._values.pop(key, None) is not None:
                self._save()

    def delete_prefix(self, prefix: str) -> None:
        with self._lock:
            gone = [k for k in self._values if k.startswith(prefix)]
            for k in gone:
                del self._values[k]
            if gone:
                self._save()

    def replace_if(self, expected: dict[str, str | None], updates: dict[str, str | None]) -> bool:
        """Writes ``updates`` (None removes) only while every key in ``expected`` still holds
        the value given, so work that started earlier can't write over what came after."""
        with self._lock:
            if any(self._values.get(k) != v for k, v in expected.items()):
                return False
            before = self._values
            after = {k: v for k, v in before.items() if k not in updates}
            after.update({k: v for k, v in updates.items() if v is not None})
            self._values = after
            try:
                self._save()
            except BaseException:
                self._values = before
                raise
            return True

    def names(self, prefix: str) -> list[str]:
        """The keys under ``prefix``, without it: what is set, never the values."""
        with self._lock:
            return sorted(k[len(prefix) :] for k in self._values if k.startswith(prefix))

    def commit_mcp(
        self,
        server_id: str,
        credentials: dict[str, str],
        *,
        reconnect: bool,
        save_settings: Callable[[], None] | None = None,
        oauth_only: bool = False,
        keep_app_secret: bool = True,
    ) -> None:
        """Publish a verified connection under the same lock as credential readers.

        Credentials are relative to one server. Persist one encrypted image and restore
        the old image if the settings file cannot be replaced. A manual OAuth sign-in
        keeps the server's custom headers and environment. The secret of the user's own app
        stays unless the server's address or client ID changed. No grants change here.
        """
        prefix = f"mcp/{server_id}/"
        replaced = prefix + "oauth/" if oauth_only else prefix
        with self._lock:
            before = self._values
            kept = (prefix + "app/",) if keep_app_secret else ()
            after = {
                k: v for k, v in before.items() if not k.startswith(replaced) or k.startswith(kept)
            }
            after.update({prefix + k: v for k, v in credentials.items()})
            if reconnect:
                after[f"mcp-poll/{server_id}"] = uuid.uuid4().hex
            changed = before != after
            self._values = after
            try:
                if changed:
                    self._save()
            except BaseException:
                self._values = before
                raise
            try:
                if save_settings is not None:
                    save_settings()
            except BaseException:
                self._values = before
                if changed:
                    self._save()
                raise

    def mask(self, text: str) -> str:
        """``text`` with every secret value in it replaced, for errors and logs."""
        with self._lock:
            values = set(self._values.values())
            for key, value in self._values.items():
                if "/oauth/" not in key or not key.endswith(("/tokens", "/client")):
                    continue
                try:
                    tokens = json.loads(value)
                except ValueError:
                    continue
                if isinstance(tokens, dict):
                    for name in ("access_token", "refresh_token", "id_token", "client_secret"):
                        if isinstance(token := tokens.get(name), str):
                            values.add(token)
        forms = {form for v in values if len(v) >= MIN_MASKED for form in _written(v)}
        text = _BASIC.sub(lambda m: f"Basic {MASK}" if _carries(m[1], forms) else m[0], text)
        for v in sorted(forms, key=len, reverse=True):
            text = text.replace(v, MASK)
        return text

    def _save(self) -> None:
        """Keeps the values (called with the lock held); memory only here."""


def _written(value: str) -> set[str]:
    """``value`` as it can show up: plain, inside JSON, or in an address or a form."""
    return {value, json.dumps(value)[1:-1], quote(value, safe=""), quote_plus(value)}


def _carries(encoded: str, forms: set[str]) -> bool:
    try:
        decoded = base64.b64decode(encoded, validate=True).decode()
    except ValueError:  # not base64, or not text
        return False
    return any(form in decoded for form in forms)


class DpapiSecretStore(SecretStore):
    """Secrets in a file encrypted for the current Windows user (CryptProtectData)."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self._path = path
        if path.exists():
            data = json.loads(unprotect(path.read_bytes()).decode("utf-8"))
            self._values = {str(k): str(v) for k, v in data.items()}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        blob = protect(json.dumps(self._values).encode("utf-8"))
        tmp = self._path.with_suffix(".tmp")
        tmp.write_bytes(blob)
        replace_file(tmp, self._path)


class NoSecretStore(SecretStore):
    """Systems without a secret store yet: nothing is kept, and setting a secret says why."""

    def set(self, key: str, value: str) -> None:
        raise SecretsUnavailable("SPA can keep keys and sign-ins only on Windows for now.")

    def _save(self) -> None:
        if any(key.startswith("mcp/") for key in self._values):
            raise SecretsUnavailable("SPA can keep keys and sign-ins only on Windows for now.")


def open_secret_store(folder: Path) -> SecretStore:
    return DpapiSecretStore(folder / "secrets.bin") if sys.platform == "win32" else NoSecretStore()


ENTROPY = b"SPA secrets v1"

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _UI_FORBIDDEN = 0x1

    def _call(fn: str, data: bytes, extra: bytes) -> bytes:
        source = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)),
                                              ctypes.POINTER(ctypes.c_char)))  # fmt: skip
        entropy = _Blob(len(extra), ctypes.cast(ctypes.create_string_buffer(extra),
                                                ctypes.POINTER(ctypes.c_char)))  # fmt: skip
        out = _Blob()
        args = (ctypes.byref(source), None, ctypes.byref(entropy), None, None, _UI_FORBIDDEN)
        ok = getattr(_crypt32, fn)(*args, ctypes.byref(out))
        if not ok:
            raise OSError(ctypes.get_last_error(), f"{fn} failed")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(out.pbData)

    def protect(data: bytes, entropy: bytes = ENTROPY) -> bytes:
        """``data`` encrypted for the current Windows user. A file of its own ``entropy`` can't
        be opened as another one of SPA's files."""
        return _call("CryptProtectData", data, entropy)

    def unprotect(data: bytes, entropy: bytes = ENTROPY) -> bytes:
        return _call("CryptUnprotectData", data, entropy)

else:

    def protect(data: bytes, entropy: bytes = ENTROPY) -> bytes:
        raise SecretsUnavailable("no secret store on this system")

    def unprotect(data: bytes, entropy: bytes = ENTROPY) -> bytes:
        raise SecretsUnavailable("no secret store on this system")
