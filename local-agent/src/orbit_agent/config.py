from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

_DPAPI_PREFIX = b"ORBIT-DPAPI-v1\x00"


def _dpapi(data: bytes, *, decrypt: bool) -> bytes:
    """Protect agent credentials using the current Windows user's DPAPI key."""
    import ctypes
    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    source_buffer = ctypes.create_string_buffer(data)
    source = DataBlob(len(data), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_ubyte)))
    output = DataBlob()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [ctypes.POINTER(DataBlob), wintypes.LPCWSTR, ctypes.POINTER(DataBlob), wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(DataBlob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(DataBlob), wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    if decrypt:
        ok = crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0x1, ctypes.byref(output))
    else:
        ok = crypt32.CryptProtectData(ctypes.byref(source), "ORBIT Local Agent credential", None, None, None, 0x1, ctypes.byref(output))
    if not ok:
        raise OSError("Windows could not protect or read the ORBIT agent credential with DPAPI")
    try:
        return ctypes.string_at(output.pbData, output.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(output.pbData, ctypes.c_void_p))


def config_dir() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return root / "ORBIT" / "agent"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "orbit-agent"


def config_path() -> Path:
    return config_dir() / "config.json"


def load_config() -> dict[str, Any]:
    path = config_path()
    if not path.is_file():
        return {}
    try:
        raw = path.read_bytes()
        if os.name == "nt":
            if not raw.startswith(_DPAPI_PREFIX):
                raise RuntimeError("Agent config on Windows is not DPAPI-protected; re-register this agent to secure its credential")
            raw = _dpapi(raw[len(_DPAPI_PREFIX):], decrypt=True)
        value = json.loads(raw.decode("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read agent configuration at {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise RuntimeError("Agent configuration must be a JSON object")
    return value


def save_config(config: dict[str, Any]) -> Path:
    folder = config_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = config_path()
    temporary = path.with_suffix(".tmp")
    raw = json.dumps(config, indent=2).encode("utf-8")
    if os.name == "nt":
        raw = _DPAPI_PREFIX + _dpapi(raw, decrypt=False)
    temporary.write_bytes(raw)
    if os.name != "nt":
        temporary.chmod(0o600)
    temporary.replace(path)
    if os.name != "nt":
        folder.chmod(0o700)
    return path


def clear_config() -> None:
    path = config_path()
    if path.exists():
        path.unlink()
