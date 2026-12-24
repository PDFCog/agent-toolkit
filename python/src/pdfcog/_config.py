"""Where the pdfcog command keeps a saved API key, and how it shows one without revealing it.

The key lives in one file that only the user can read (mode 0600), one entry per API address,
so a key saved for one server is never sent to another. PDFCOG_API_KEY, when set, wins over the file.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

ENV_KEY = "PDFCOG_API_KEY"
ENV_CONFIG_DIR = "PDFCOG_CONFIG_DIR"
FILE_NAME = "credentials.json"


def config_dir() -> Path:
    if os.environ.get(ENV_CONFIG_DIR):
        return Path(os.environ[ENV_CONFIG_DIR]).expanduser()
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "pdfcog"
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base).expanduser() if base else Path.home() / ".config") / "pdfcog"


def credentials_path() -> Path:
    return config_dir() / FILE_NAME


def _host_key(base_url: str) -> str:
    return base_url.rstrip("/").lower()


def _read() -> Dict[str, Any]:
    try:
        data = json.loads(credentials_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    if not isinstance(data.get("hosts"), dict):
        data["hosts"] = {}
    return data


def saved_key(base_url: str) -> Optional[str]:
    entry = (_read().get("hosts") or {}).get(_host_key(base_url))
    key = entry.get("apiKey") if isinstance(entry, dict) else None
    return key if isinstance(key, str) and key else None


def resolve_key(base_url: str) -> Tuple[Optional[str], Optional[str]]:
    """(key, where it came from): the environment first, then the saved file."""
    env = (os.environ.get(ENV_KEY) or "").strip()
    if env:
        return env, "environment"
    key = saved_key(base_url)
    return (key, "saved") if key else (None, None)


def _write(data: Dict[str, Any]) -> Path:
    folder = config_dir()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    path = folder / FILE_NAME
    tmp = folder / f".{FILE_NAME}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
            handle.write("\n")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return path


def save_key(base_url: str, key: str) -> Path:
    data = _read()
    hosts = data.get("hosts") if isinstance(data.get("hosts"), dict) else {}
    hosts[_host_key(base_url)] = {"apiKey": key}
    data["hosts"] = hosts
    return _write(data)


def delete_key(base_url: str) -> bool:
    data = _read()
    hosts = data.get("hosts") if isinstance(data.get("hosts"), dict) else {}
    if _host_key(base_url) not in hosts:
        return False
    del hosts[_host_key(base_url)]
    data["hosts"] = hosts
    if hosts:
        _write(data)
    else:
        try:
            credentials_path().unlink()
        except OSError:
            pass
    return True


def mask(key: Optional[str]) -> str:
    """A key as it may be shown: its prefix and last four characters."""
    if not key:
        return ""
    prefix = "pdfcog_live_" if key.startswith("pdfcog_live_") else ""
    tail = key[-4:] if len(key) - len(prefix) >= 12 else ""
    return f"{prefix}...{tail}"


def redact(text: str, *secrets: Optional[str]) -> str:
    """Text with every given secret replaced by its masked form."""
    for secret in secrets:
        if secret and len(secret) >= 4 and secret in text:
            text = text.replace(secret, mask(secret) if secret.startswith("pdfcog_") else "***")
    return text
