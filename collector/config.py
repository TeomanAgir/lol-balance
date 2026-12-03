"""Config: .env dosyası + ortam değişkenlerinden yüklenir (ortam değişkeni öncelikli).

Kalıcı dosyaların (`.env`, `raw_archive/`, `outbox/`, `seed_roster.json`) kök dizini
`app_dir()` ile belirlenir:

- Kaynaktan çalışırken (``python -m collector``): paket dizini (`collector/`) — eski davranış.
- PyInstaller onefile exe'sinde (`sys.frozen`): exe'nin YANINDAKİ dizin.
  Bu şart: onefile'da paket dosyaları her çalıştırmada silinen geçici `sys._MEIPASS`
  dizinine açılır, oraya yazılan arşiv/outbox kaybolur (bkz. docs/CHANGE_REQUESTS.md GÖREV 5).
"""

from __future__ import annotations

import os
import socket
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

PACKAGE_DIR = Path(__file__).resolve().parent

#: Zorunlu ayarlar: hiçbiri yoksa (ne `.env` ne ortam değişkeni) sihirbaz çalışır.
REQUIRED_ENV_KEYS = ("LOL_DIR", "BACKEND_URL", "API_KEY")
#: Hesapla girişte (GÖREV 39) anahtar gerekmez.
ACCOUNT_REQUIRED_ENV_KEYS = ("LOL_DIR", "BACKEND_URL")

#: Cihaz kimliği üst sınırı (docs/api_contract.md §6, docs/ingest_contract.md "client_id").
CLIENT_ID_MAX_LEN = 64

#: Hostname hiç okunamazsa kullanılan son çare (kimliksiz kalmaktansa sabit bir ad).
FALLBACK_CLIENT_ID = "unknown-host"


def is_frozen() -> bool:
    """PyInstaller ile paketlenmiş exe içinde miyiz?"""
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Kalıcı dosyaların kök dizini: frozen'da exe'nin yanı, kaynakta paket dizini."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return PACKAGE_DIR


def env_candidates() -> list[Path]:
    """`.env` arama sırası: önce uygulama dizini, sonra çalışma dizini."""
    candidates = [app_dir() / ".env"]
    cwd_env = Path.cwd() / ".env"
    if cwd_env not in candidates:
        candidates.append(cwd_env)
    return candidates


def find_env_file() -> Path | None:
    """Var olan ilk `.env`; hiçbiri yoksa None (ilk açılış sihirbazı buna bakar)."""
    for candidate in env_candidates():
        if candidate.is_file():
            return candidate
    return None


def _load_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.is_file():
        return data
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip().strip('"').strip("'")
    return data


# --------------------------------------------------------------------------- #
# Cihaz kimliği (GÖREV 13)
# --------------------------------------------------------------------------- #


def normalize_client_id(value: str | None) -> str:
    """Contract sınırı: trim + en fazla `CLIENT_ID_MAX_LEN` karakter."""
    return (value or "").strip()[:CLIENT_ID_MAX_LEN].strip()


def hostname_client_id() -> str:
    """`.env`'de CLIENT_ID yoksa (eski kurulum) kullanılan varsayılan: hostname."""
    try:
        name = socket.gethostname()
    except Exception:  # noqa: BLE001 — kimlik yüzünden collector durmaz
        name = ""
    return normalize_client_id(name) or FALLBACK_CLIENT_ID


def resolve_client_id(value: str | None) -> str:
    """Öncelik: verilen değer (CLIENT_ID) > hostname. Sihirbaz YENİDEN koşmaz."""
    return normalize_client_id(value) or hostname_client_id()


@dataclass
class Config:
    lol_dir: Path
    backend_url: str  # sondaki / olmadan, ör. http://127.0.0.1:8000
    api_key: str
    min_known: int = 6
    poll_interval_s: float = 2.5
    #: Canlı modda açılışta koşan oto-yetişme penceresi (gün); 0 = kapalı.
    catchup_days: int = 14
    #: Cihaz kimliği (GÖREV 13): ingest gövdesine ve heartbeat'e girer.
    client_id: str = field(default_factory=hostname_client_id)
    #: Canlı modda heartbeat aralığı (dakika); 0 = kapalı.
    heartbeat_minutes: float = 5.0
    raw_archive_dir: Path = field(default_factory=lambda: app_dir() / "raw_archive")
    outbox_dir: Path = field(default_factory=lambda: app_dir() / "outbox")
    seed_roster_path: Path = field(default_factory=lambda: app_dir() / "seed_roster.json")
    #: GÖREV 36: ek grup profilleri + etiketler + seçili grup (bkz. groups.py).
    groups_path: Path = field(default_factory=lambda: app_dir() / "groups.json")
    #: UI CHANGES 7.c: pencerenin "Son maçlar" kaynağı (kimlik bilgisi içermez; history.py).
    history_path: Path = field(default_factory=lambda: app_dir() / "history.json")
    #: GÖREV 39: hesapla giriş. `auth` doluysa (hesap modu) TÜM backend istekleri
    #: `Authorization: Bearer` + `X-Group: <group_name>` ile atılır, `X-API-Key` HİÇ
    #: gönderilmez. `auth` paylaşılan, değişebilir bir oturum nesnesidir (account.AuthState):
    #: `dataclasses.replace` kopyaları aynı nesneyi taşır, yeniden giriş hepsine yansır.
    auth: Optional[Any] = field(default=None, repr=False, compare=False)
    group_name: Optional[str] = None


def is_account_mode(config: Config) -> bool:
    return getattr(config, "auth", None) is not None


def backend_headers(config: Config) -> dict[str, str]:
    """Backend'e giden kimlik başlıkları — iki modun TEK tanımı.

    - Anahtar modu (eski kurulum): `{"X-API-Key": ...}` (bugünkü davranış).
    - Hesap modu: `Authorization: Bearer <token>` + `X-Group` (grup varsa); anahtar YOK.
    """
    if not is_account_mode(config):
        return {"X-API-Key": config.api_key}
    headers = {"Authorization": f"Bearer {config.auth.token}"}
    if config.group_name:
        headers["X-Group"] = config.group_name
    return headers


def load_config(env_file: Path | None = None, *, require_api_key: bool = True) -> Config:
    """`<app_dir>/.env` → `./.env` sırasıyla ilk bulunan dosyayı okur; os.environ her zaman ezer.

    `require_api_key=False` (GÖREV 39, hesap modu): `API_KEY` zorunlu değildir; yoksa boş kalır.
    """
    file_env: dict[str, str] = {}
    candidates = [env_file] if env_file else env_candidates()
    for candidate in candidates:
        if candidate and candidate.is_file():
            file_env = _load_env_file(candidate)
            break
    merged = {**file_env, **os.environ}

    required = REQUIRED_ENV_KEYS if require_api_key else ACCOUNT_REQUIRED_ENV_KEYS
    missing = [k for k in required if not merged.get(k)]
    if missing:
        # Geç import: i18n bu modülden find_env_file/_load_env_file alır (döngü kırılır).
        from .i18n import msg

        raise SystemExit(
            msg("config.missing", keys=", ".join(missing), path=app_dir() / ".env")
        )

    return Config(
        lol_dir=Path(merged["LOL_DIR"]),
        backend_url=merged["BACKEND_URL"].rstrip("/"),
        api_key=merged.get("API_KEY") or "",
        min_known=int(merged.get("MIN_KNOWN", "6")),
        poll_interval_s=float(merged.get("POLL_INTERVAL_S", "2.5")),
        catchup_days=int(merged.get("CATCHUP_DAYS", "14")),
        # CLIENT_ID yoksa (i18n/GÖREV 13 öncesi kurulum) sessizce hostname'e düşülür;
        # sihirbaz bu yüzden yeniden koşmaz.
        client_id=resolve_client_id(merged.get("CLIENT_ID")),
        heartbeat_minutes=float(merged.get("HEARTBEAT_MINUTES", "5")),
    )
