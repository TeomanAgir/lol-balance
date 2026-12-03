"""İlk açılış sihirbazı (GÖREV 5) + backend erişim doğrulaması.

`.env` yoksa (frozen'da exe'nin yanında) şunlar sorulur (dil SORULMAZ — i18n contract §1
REVİZE 2026-12-04: config'deki `LANGUAGE`, yoksa `tr`; `.env`'e o yazılır):

1. BACKEND_URL — varsayılan canlı adres, Enter = kabul.
2. API_KEY — zorunlu, boş geçilemez.
3. LOL_DIR — önce otomatik aranır (kayıt defteri → Riot metadata → bilinen yollar),
   bulunursa onaylatılır (Enter = evet), bulunamazsa sorulur.
4. CLIENT_ID (GÖREV 13) — cihaz adı; varsayılan öneri hostname, Enter = kabul.

Sonuç `.env`'e yazılır ve backend'e hızlı bir doğrulama isteği atılır; anahtar/adres
hatası ilk dakikada seçilen dilde raporlanır.

GÖREV 39: `ask_api_key=False` (pencerenin ilk açılışı, hesap modu) API anahtarını SORMAZ;
`.env`'de önceden bir anahtar varsa korunur (anahtar moduna dönüş bozulmaz). Doğrulama
yerine hesapla giriş önerilir.

Tüm G/Ç enjekte edilebilir (`input_fn`, `print_fn`, `check`), böylece sihirbaz
mock'lanmış girdilerle test edilebilir.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

import httpx

from .config import app_dir, hostname_client_id, normalize_client_id
from .i18n import (
    DEFAULT_LANGUAGE,
    LANGUAGE_KEY,
    get_language,
    language_from_env_file,
    msg,
    set_language,
)

DEFAULT_BACKEND_URL = "https://lol.teomanagir.com"

PLAYERS_PATH = "/api/v1/players"

#: Cihaz kimliğinin `.env` anahtarı (GÖREV 13).
CLIENT_ID_KEY = "CLIENT_ID"

#: LoL kurulum dizinini işaret eden dosya/dizinler (biri yeterli).
LOL_DIR_MARKERS = (
    "lockfile",  # client açıkken oluşur — collector'ın asıl beklediği dosya
    "LeagueClient.exe",
    "LeagueClientUx.exe",
    "League of Legends.exe",
    "Game",
    "Config",
)

#: Kayıt defteri adayları: (hive adı, alt anahtar, değer adı)
REGISTRY_CANDIDATES = (
    ("HKLM", r"SOFTWARE\WOW6432Node\Riot Games, Inc\League of Legends", "Location"),
    ("HKLM", r"SOFTWARE\Riot Games, Inc\League of Legends", "Location"),
    ("HKLM", r"SOFTWARE\WOW6432Node\Riot Games\League of Legends", "Location"),
    ("HKLM", r"SOFTWARE\Riot Games\League of Legends", "Location"),
    ("HKCU", r"Software\Riot Games\League of Legends", "Location"),
    (
        "HKLM",
        r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"
        r"\Riot Game league_of_legends.live",
        "InstallLocation",
    ),
    (
        "HKLM",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
        r"\Riot Game league_of_legends.live",
        "InstallLocation",
    ),
)

#: Sürücü köküne göre denenen bilinen kurulum yolları.
KNOWN_SUBPATHS = (
    r"Riot Games\League of Legends",
    r"Program Files\Riot Games\League of Legends",
    r"Program Files (x86)\Riot Games\League of Legends",
    r"Games\Riot Games\League of Legends",
    r"Oyunlar\Riot Games\League of Legends",
)

RIOT_METADATA_PATHS = (
    r"C:\ProgramData\Riot Games\Metadata\league_of_legends.live"
    r"\league_of_legends.live.product_settings.yaml",
)


# --------------------------------------------------------------------------- #
# LOL_DIR tespiti
# --------------------------------------------------------------------------- #


def looks_like_lol_dir(path: Path) -> bool:
    """Dizin var ve içinde LoL kurulumuna ait bir işaret var mı?"""
    try:
        if not path.is_dir():
            return False
        return any((path / marker).exists() for marker in LOL_DIR_MARKERS)
    except OSError:
        return False


def _logical_drive_roots() -> list[Path]:
    """Windows'ta takılı (çıkarılabilir olmayan) sürücü kökleri; hata olursa makul varsayılan."""
    roots: list[Path] = []
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        mask = kernel32.GetLogicalDrives()
        for index in range(26):
            if not mask & (1 << index):
                continue
            letter = chr(ord("A") + index)
            root = f"{letter}:\\"
            # 2 = DRIVE_REMOVABLE, 5 = DRIVE_CDROM → taramaya değmez / yavaş
            if kernel32.GetDriveTypeW(root) in (2, 5):
                continue
            roots.append(Path(root))
    except Exception:
        roots = [Path("C:\\"), Path("D:\\")]
    return roots


def find_lol_dir_from_registry() -> Optional[Path]:
    try:
        import winreg  # type: ignore
    except ImportError:
        return None

    hives = {"HKLM": winreg.HKEY_LOCAL_MACHINE, "HKCU": winreg.HKEY_CURRENT_USER}
    for hive_name, subkey, value_name in REGISTRY_CANDIDATES:
        hive = hives.get(hive_name)
        if hive is None:
            continue
        try:
            with winreg.OpenKey(hive, subkey) as key:
                value, _ = winreg.QueryValueEx(key, value_name)
        except OSError:
            continue
        if not value:
            continue
        candidate = Path(str(value).strip().strip('"'))
        if looks_like_lol_dir(candidate):
            return candidate
    return None


def find_lol_dir_from_riot_metadata() -> Optional[Path]:
    """Riot'un product_settings.yaml'ındaki `product_install_full_path` alanı."""
    for raw_path in RIOT_METADATA_PATHS:
        path = Path(raw_path)
        try:
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if "product_install_full_path" not in line:
                continue
            _, _, value = line.partition(":")
            candidate = Path(value.strip().strip('"').strip("'"))
            if str(candidate) and looks_like_lol_dir(candidate):
                return candidate
    return None


def find_lol_dir_from_known_paths() -> Optional[Path]:
    for root in _logical_drive_roots():
        for subpath in KNOWN_SUBPATHS:
            candidate = root / subpath
            if looks_like_lol_dir(candidate):
                return candidate
    return None


#: Arama sırası — brief'teki öncelik (kayıt defteri önce, bilinen yollar sonra).
LOL_DIR_SOURCES: tuple[tuple[str, Callable[[], Optional[Path]]], ...] = (
    ("kayıt defteri", find_lol_dir_from_registry),
    ("Riot metadata", find_lol_dir_from_riot_metadata),
    ("bilinen yollar", find_lol_dir_from_known_paths),
)

#: Kaynak kimliği → sözlük anahtarı (gösterim dili için; kimlikler sabit kalır).
_SOURCE_LABEL_KEYS = {
    "kayıt defteri": "wizard.source.registry",
    "Riot metadata": "wizard.source.riot_metadata",
    "bilinen yollar": "wizard.source.known_paths",
}


def _source_label(name: str) -> str:
    key = _SOURCE_LABEL_KEYS.get(name)
    return msg(key) if key else name


def detect_lol_dir(
    sources: Iterable[tuple[str, Callable[[], Optional[Path]]]] | None = None,
) -> tuple[Optional[Path], Optional[str]]:
    """İlk sonuç veren kaynağın (yol, kaynak adı) çiftini döner."""
    for name, source in sources or LOL_DIR_SOURCES:
        try:
            found = source()
        except Exception:
            found = None
        if found is not None:
            return found, name
    return None, None


# --------------------------------------------------------------------------- #
# Backend doğrulaması
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class BackendCheck:
    ok: bool
    message: str


def check_backend(
    backend_url: str,
    api_key: str,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 10.0,
) -> BackendCheck:
    """`GET /api/v1/players` ile adres+anahtarı doğrular. Seçili dilde, eyleme dönük mesaj döner."""
    url = backend_url.rstrip("/")
    try:
        with httpx.Client(
            base_url=url,
            headers={"X-API-Key": api_key},
            timeout=timeout,
            transport=transport,
            follow_redirects=True,
        ) as client:
            response = client.get(PLAYERS_PATH)
    except httpx.HTTPError as exc:
        return BackendCheck(False, msg("check.unreachable", url=url, error=exc))

    status = response.status_code
    if 200 <= status < 300:
        try:
            count = len(response.json() or [])
        except ValueError:
            return BackendCheck(False, msg("check.not_json", status=status, url=url))
        return BackendCheck(True, msg("check.ok", url=url, count=count))

    if status in (401, 403):
        return BackendCheck(False, msg("check.key_rejected", status=status))
    if status == 404:
        return BackendCheck(False, msg("check.not_found", url=url, path=PLAYERS_PATH))
    return BackendCheck(False, msg("check.unexpected", status=status, body=response.text[:200]))


# --------------------------------------------------------------------------- #
# Sihirbaz
# --------------------------------------------------------------------------- #

Printer = Callable[[str], None]
Reader = Callable[[str], str]


def _ask(prompt: str, input_fn: Reader) -> str:
    try:
        return input_fn(prompt).strip()
    except EOFError:
        return ""


# --------------------------------------------------------------------------- #
# Ortak doğrulama + kaydetme (UI CHANGES 7.b): CLI sihirbazı VE pencere içi kurulum formu
# aynı fonksiyonları çağırır — kural tek yerdedir.
# --------------------------------------------------------------------------- #


def normalize_backend_url(raw: Optional[str]) -> tuple[str, bool]:
    """Boş → varsayılan adres; sondaki `/` atılır; şema yoksa `https://` eklenir.
    `(adres, şema_eklendi_mi)` döner."""
    url = (raw or "").strip().rstrip("/") or DEFAULT_BACKEND_URL
    if not url.startswith(("http://", "https://")):
        return "https://" + url, True
    return url, False


@dataclass(frozen=True)
class LolDirCheck:
    """LoL klasörü doğrulaması. `error` doluysa değer KABUL EDİLMEZ; `warning` doluysa
    kabul edilir ama kullanıcı uyarılır (klasör var, işaret dosyası yok)."""

    path: Optional[Path]
    error: Optional[str] = None  # i18n anahtarı
    warning: Optional[str] = None  # i18n anahtarı

    @property
    def ok(self) -> bool:
        return self.error is None


def check_lol_dir(raw: Optional[str]) -> LolDirCheck:
    text = (raw or "").strip().strip('"')
    if not text:
        return LolDirCheck(None, error="wizard.lol_dir_empty")
    candidate = Path(text)
    if looks_like_lol_dir(candidate):
        return LolDirCheck(candidate)
    if candidate.is_dir():
        return LolDirCheck(candidate, warning="wizard.lol_dir_no_marker")
    return LolDirCheck(candidate, error="wizard.lol_dir_missing")


def client_id_or_default(raw: Optional[str]) -> str:
    """Cihaz kimliği: trim + 64'e kırpma; boşsa hostname (GÖREV 13)."""
    return normalize_client_id(raw) or hostname_client_id()


def existing_settings(env_path: Optional[Path]) -> dict[str, str]:
    """Var olan `.env` değerleri (form ön-doldurma); dosya yoksa boş sözlük."""
    if env_path is None:
        return {}
    from .config import _load_env_file  # döngüsüz: config i18n'i yalnız geç import eder

    return _load_env_file(env_path)


def save_settings(
    target: Path,
    *,
    backend_url: str,
    lol_dir: str,
    client_id: str,
    api_key: Optional[str] = None,
) -> Path:
    """`.env`'i yazar. `api_key=None` → dosyadaki mevcut anahtar KORUNUR (hesap modu;
    anahtar sorulmaz). Dil satırı geçerli dildir."""
    if api_key is None:
        api_key = (existing_settings(target).get("API_KEY") or "").strip()
    values = {
        "BACKEND_URL": backend_url,
        "API_KEY": api_key,
        "LOL_DIR": lol_dir,
        CLIENT_ID_KEY: client_id,
        LANGUAGE_KEY: get_language(),
    }
    return write_env(target, values)


def _ask_backend_url(input_fn: Reader, print_fn: Printer) -> str:
    answer = _ask(msg("wizard.ask_backend_url", default=DEFAULT_BACKEND_URL), input_fn)
    url, scheme_added = normalize_backend_url(answer)
    if scheme_added:
        print_fn(msg("wizard.scheme_added", url=url))
    return url


def _ask_api_key(input_fn: Reader, print_fn: Printer, max_tries: int = 5) -> str:
    for _ in range(max_tries):
        key = _ask(msg("wizard.ask_api_key"), input_fn)
        if key:
            return key
        print_fn(msg("wizard.api_key_empty"))
    raise SystemExit(msg("wizard.api_key_aborted"))


def _ask_lol_dir(input_fn: Reader, print_fn: Printer, max_tries: int = 5) -> str:
    detected, source = detect_lol_dir()
    if detected is not None:
        print_fn(msg("wizard.lol_dir_found", source=_source_label(source), path=detected))
        answer = _ask(msg("wizard.lol_dir_confirm"), input_fn).lower()
        if answer in ("", "e", "evet", "y", "yes"):
            return str(detected)
        if answer not in ("h", "hayir", "hayır", "n", "no"):
            # Anlaşılmayan cevap: güvenli taraf = bulunanı kullan
            print_fn(msg("wizard.lol_dir_unclear"))
            return str(detected)
        print_fn(msg("wizard.lol_dir_manual"))
    else:
        print_fn(msg("wizard.lol_dir_not_found"))

    for _ in range(max_tries):
        checked = check_lol_dir(_ask(msg("wizard.ask_lol_dir"), input_fn))
        if checked.error:
            print_fn(msg(checked.error, path=checked.path))
            continue
        if checked.warning:
            print_fn(msg(checked.warning))
        return str(checked.path)
    raise SystemExit(msg("wizard.lol_dir_aborted"))


def _ask_client_id(input_fn: Reader, print_fn: Printer) -> str:
    """Cihaz kimliği (GÖREV 13): varsayılan öneri hostname, Enter = kabul.

    Boş/yalnız-boşluk yanıt hostname'e düşer; değer trim'lenip 64'e kırpılır.
    """
    default = hostname_client_id()
    return client_id_or_default(_ask(msg("wizard.ask_client_id", default=default), input_fn))


def render_env(values: dict[str, str]) -> str:
    """`.env` içeriği. `LANGUAGE` yalnızca values'ta varsa yazılır — böylece
    dil alanı mevcut alanların YANINA eklenir, dosya yapısı değişmez."""
    lines = [msg("env.header"), ""]
    if LANGUAGE_KEY in values:
        lines += [msg("env.comment_language"), f"{LANGUAGE_KEY}={values[LANGUAGE_KEY]}", ""]
    lines += [
        msg("env.comment_lol_dir"),
        f"LOL_DIR={values['LOL_DIR']}",
        "",
        msg("env.comment_backend"),
        f"BACKEND_URL={values['BACKEND_URL']}",
    ]
    # GÖREV 39: hesapla girişte anahtar yoktur; satır yalnız değer verildiyse yazılır.
    if values.get("API_KEY"):
        lines.append(f"API_KEY={values['API_KEY']}")
    lines.append("")
    # Kimlik alanı da dile bağlı değil ve yalnız verildiyse yazılır (LANGUAGE gibi):
    # eski çağrılar (ör. testlerdeki roundtrip) dosya yapısını değiştirmeden çalışır.
    if CLIENT_ID_KEY in values:
        lines += [msg("env.comment_client_id"), f"{CLIENT_ID_KEY}={values[CLIENT_ID_KEY]}", ""]
    lines += [
        msg("env.comment_optional"),
        "#MIN_KNOWN=6",
        "#POLL_INTERVAL_S=2.5",
    ]
    return "\n".join(lines) + "\n"


def write_env(path: Path, values: dict[str, str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_env(values), encoding="utf-8")
    return path


def run_wizard(
    env_path: Path | None = None,
    input_fn: Reader = input,
    print_fn: Printer = print,
    check: Callable[[str, str], BackendCheck] = check_backend,
    *,
    ask_api_key: bool = True,
) -> Path:
    """İnteraktif kurulum; `.env`'i yazar ve yolunu döner.

    `ask_api_key=False` (GÖREV 39): anahtar sorulmaz, varsa mevcut anahtar korunur.
    """
    target = env_path or (app_dir() / ".env")
    from .config import _load_env_file  # döngüsüz: config i18n'i yalnız geç import eder

    kept_api_key = "" if ask_api_key else (_load_env_file(target).get("API_KEY") or "").strip()

    # Contract §1 (REVİZE 2026-12-04): dil SORULMAZ — hedef config'deki LANGUAGE, yoksa tr.
    existing_lang = language_from_env_file(target) if target.is_file() else None
    set_language(existing_lang or DEFAULT_LANGUAGE)

    print_fn("")
    print_fn("=" * 62)
    print_fn(msg("wizard.title"))
    print_fn("=" * 62)
    print_fn(msg("wizard.target", path=target))
    print_fn(msg("wizard.enter_hint"))
    print_fn("")

    backend_url = _ask_backend_url(input_fn, print_fn)
    api_key = _ask_api_key(input_fn, print_fn) if ask_api_key else kept_api_key
    lol_dir = _ask_lol_dir(input_fn, print_fn)
    client_id = _ask_client_id(input_fn, print_fn)

    save_settings(
        target, backend_url=backend_url, lol_dir=lol_dir, client_id=client_id, api_key=api_key
    )

    masked = api_key[:3] + "*" * max(0, len(api_key) - 3)
    print_fn("")
    print_fn(msg("wizard.saved"))
    print_fn(msg("wizard.saved_file", path=target))
    print_fn(msg("wizard.saved_language", lang=get_language()))
    print_fn(msg("wizard.saved_backend", url=backend_url))
    if api_key:
        print_fn(msg("wizard.saved_api_key", masked=masked))
    print_fn(msg("wizard.saved_lol_dir", path=lol_dir))
    print_fn(msg("wizard.saved_client_id", client_id=client_id))
    print_fn("")

    if not ask_api_key:
        # Hesap modu: anahtarla doğrulama yapılmaz; sıradaki adım hesapla giriştir.
        print_fn(msg("wizard.account_next"))
        print_fn("")
        return target

    result = check(backend_url, api_key)
    print_fn((msg("check.ok_prefix") if result.ok else msg("check.fail_prefix")) + result.message)
    if not result.ok:
        print_fn(msg("wizard.fix_hint"))
    print_fn("")
    return target


def report_backend_check(
    backend_url: str,
    api_key: str,
    print_fn: Printer = print,
    check: Callable[[str, str], BackendCheck] = check_backend,
) -> BackendCheck:
    """Normal başlangıçtaki hızlı doğrulama — bloklamaz, yalnız raporlar."""
    result = check(backend_url, api_key)
    print_fn((msg("check.ok_prefix") if result.ok else msg("check.fail_prefix")) + result.message)
    return result


def stdin_is_interactive() -> bool:
    """Sihirbaz sorabilir mi? (borulanmış girdi de kabul edilir; kapalı stdin edilmez)"""
    if os.environ.get("COLLECTOR_NO_WIZARD"):
        return False
    return sys.stdin is not None and not sys.stdin.closed
