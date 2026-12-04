"""Kendi kendini güncelleme (CHANGE_REQUESTS 2026-12-04) — SAF modül, tkinter YOK.

Akış (pencere yalnız kullanıcı "Güncelle"ye basıp onaylayınca çağırır; CLI HİÇ çağırmaz):

1. `prepare(version)` — sürüm metni KATI denetlenir (yalnız rakam ve nokta), çalışandan yeni
   olmalıdır (`updates.is_newer`), exe klasörüne yazma izni İNDİRMEDEN ÖNCE sınanır.
2. `download_verified(...)` — `.sha256` ve exe AYNI sürüm etiketinden, koda gömülü SABİT
   kalıpla üretilen adreslerden indirilir (API yanıtındaki hiçbir adres kullanılmaz). Yalnız
   HTTPS; yönlendirmeler elle izlenir ve HER adımda host beyaz listesi denetlenir. Exe akışla
   diske (exe'nin YANINA, sabit geçici adla) yazılır, SHA-256 akış sırasında hesaplanır; boyut
   sınırı ve iptal her parçada denetlenir. Eşleşmezse dosya silinir.
3. `install(...)` — çalışan exe `<ad>.old.exe` olur → doğrulanmış dosya asıl ada taşınır →
   yeni exe DOĞRUDAN (argüman listesiyle, kabuksuz) `--updated-from <pid>` ile başlatılır.
   Herhangi bir adım başarısızsa geri alınır: asıl ad HEP çalışır bir exe gösterir.
4. Yeni süreç açılışta `wait_for_previous` ile eski süreç(ler) tamamen kapanana kadar bekler
   (PyInstaller onefile'da iki süreç vardır: önyükleyici + Python; ikisi de exe dosyasını tutar,
   bu yüzden "eski exe silinebildi" = ikisi de bitti), sonra `cleanup_leftovers` artıkları siler.

Ayar (`.env`), `account.dat`, outbox, `history.json`, `raw_archive`'a DOKUNULMAZ: bu modül
yalnız aşağıdaki üç dosya adına yazar/siler (exe klasöründe): asıl exe, `<ad>.old.exe`,
`<ad>.update.part` (+ yazma sınaması için `<ad>.update.probe`).

Ağ (`HttpGet`), süreç başlatma (`Launcher`) ve dosya sistemi yolları enjekte edilir; testler
gerçek ağa çıkmaz, gerçek exe'yi değiştirmez.

Bilinen sınır: imza yok — SHA-256 bozuk/yarım indirmeyi yakalar, GitHub hesabının ele
geçirilmesine karşı koruma DEĞİLDİR (CHANGE_REQUESTS 2026-12-04 kural 3).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence
from urllib.parse import urljoin, urlsplit

from . import __version__
from .updates import is_newer

log = logging.getLogger("collector.selfupdate")

# --------------------------------------------------------------------------- #
# Sabitler — kaynak koda gömülüdür, dış veriden GELMEZ
# --------------------------------------------------------------------------- #

#: Sürüm dosyalarının TEK kaynağı. `v<sürüm>` etiketi sonuna eklenir.
DOWNLOAD_BASE = "https://github.com/TeomanAgir/lol-balance/releases/download/"
#: Sürümdeki dosya adları (release workflow ile aynı).
ASSET_NAME = "LoLBalanceCollector.exe"
CHECKSUM_NAME = ASSET_NAME + ".sha256"

#: İlk istek yalnız buraya gider; yönlendirmeler yalnız GitHub'ın dağıtım alanlarına.
START_HOST = "github.com"
ALLOWED_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})
#: GitHub'ın sürüm dosyaları için kullandığı alt alanlar (`*.githubusercontent.com`).
ALLOWED_HOST_SUFFIX = ".githubusercontent.com"

#: Exe ~15 MB; bunun üstü bozuk/yanlış dosya sayılır.
MAX_EXE_BYTES = 60 * 1024 * 1024
#: `.sha256` dosyası 65 bayttır; pay bırakılır ama büyük gövde okunmaz.
MAX_CHECKSUM_BYTES = 1024
MAX_REDIRECTS = 5
#: Tek ağ işleminin (bağlantı / okuma) zaman aşımı ve bütün indirmenin üst sınırı.
SOCKET_TIMEOUT_S = 30.0
TOTAL_TIMEOUT_S = 15 * 60.0
CHUNK_BYTES = 64 * 1024

#: Yeni sürecin "önceki süreç bitene kadar bekle" bayrağı (yalnız `install` verir).
WAIT_FLAG = "--updated-from"
#: Yeni sürecin eski süreci bekleme üst sınırı (sonra yine de açılır).
WAIT_TIMEOUT_S = 30.0

OLD_SUFFIX = ".old.exe"
PART_SUFFIX = ".update.part"
PROBE_SUFFIX = ".update.probe"

#: Sürüm metni: yalnız rakam ve nokta (en fazla 4 bölüm, her biri en fazla 4 hane). `fullmatch`
#: ile kullanılır — `$` sondaki satır sonunu kabul ederdi.
_VERSION_STRICT = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){0,3}")
_SHA_STRICT = re.compile(rb"[0-9a-fA-F]{64}")

# --- hata kodları (pencere bunları `gui.update.error.*` metinlerine çevirir) ---
E_BAD_VERSION = "bad_version"
E_NOT_NEWER = "not_newer"
E_NOT_FROZEN = "not_frozen"
E_NO_PERMISSION = "no_permission"
E_NETWORK = "network"
E_BAD_SOURCE = "bad_source"
E_TOO_LARGE = "too_large"
E_BAD_CHECKSUM = "bad_checksum"
E_MISMATCH = "mismatch"
E_CANCELLED = "cancelled"
E_REPLACE = "replace"
E_LAUNCH = "launch"
ERROR_CODES = (
    E_BAD_VERSION, E_NOT_NEWER, E_NOT_FROZEN, E_NO_PERMISSION, E_NETWORK, E_BAD_SOURCE,
    E_TOO_LARGE, E_BAD_CHECKSUM, E_MISMATCH, E_CANCELLED, E_REPLACE, E_LAUNCH,
)


class UpdateError(Exception):
    """Güncelleme durdu; `code` = hata türü (`ERROR_CODES`). Eski sürüm aynen çalışır."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


# --------------------------------------------------------------------------- #
# Sürüm + adresler (saf)
# --------------------------------------------------------------------------- #


def check_version(version: Any) -> str:
    """Sürüm metnini KATI denetler; geçerliyse aynen döner, değilse `bad_version`.

    Baştaki `v`, boşluk, `/`, `..`, `%`, `?`, `#`, harf… hiçbiri kabul edilmez: adres ve
    yol üretimine girecek metin yalnız `0.6.0` biçimindedir."""
    if not isinstance(version, str) or not _VERSION_STRICT.fullmatch(version):
        raise UpdateError(E_BAD_VERSION, repr(version)[:40])
    return version


def asset_urls(version: str) -> tuple[str, str]:
    """`(exe adresi, .sha256 adresi)` — İKİSİ de aynı `v<sürüm>` etiketinden, sabit kalıpla."""
    tag = "v" + check_version(version)
    base = f"{DOWNLOAD_BASE}{tag}/"
    return base + ASSET_NAME, base + CHECKSUM_NAME


def host_allowed(host: str) -> bool:
    host = (host or "").lower()
    if host in ALLOWED_HOSTS:
        return True
    if host.endswith(ALLOWED_HOST_SUFFIX):
        label = host[: -len(ALLOWED_HOST_SUFFIX)]
        return bool(label) and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*", label) is not None
    return False


def check_url(url: str, *, first: bool = False) -> str:
    """Yalnız `https://<izinli host>/...`; kullanıcı bilgisi, özel port, başka şema → iptal.
    İlk istek yalnız `github.com`'a gidebilir."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UpdateError(E_BAD_SOURCE, "unparsable url") from exc
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or "@" in parts.netloc or port not in (None, 443):
        raise UpdateError(E_BAD_SOURCE, f"scheme/netloc refused: {parts.scheme}://{host}")
    if first and host != START_HOST:
        raise UpdateError(E_BAD_SOURCE, f"start host refused: {host}")
    if not host_allowed(host):
        raise UpdateError(E_BAD_SOURCE, f"host refused: {host}")
    return url


def parse_checksum(raw: bytes) -> str:
    """`.sha256` içeriği: tam 64 hex + (isteğe bağlı) TEK satır sonu. Başka her şey reddedilir
    (dosya adı eki, boşluk, ikinci satır, BOM…). Küçük harfe çevrilmiş özet döner."""
    body = raw
    if body.endswith(b"\r\n"):
        body = body[:-2]
    elif body.endswith(b"\n"):
        body = body[:-1]
    if not _SHA_STRICT.fullmatch(body):
        raise UpdateError(E_BAD_CHECKSUM, f"{len(raw)} bytes")
    return body.decode("ascii").lower()


# --------------------------------------------------------------------------- #
# Ağ (enjekte edilebilir)
# --------------------------------------------------------------------------- #


class Response:
    """`HttpGet`'in döndürdüğü yanıt: durum, başlıklar (küçük harf anahtar), akış."""

    def __init__(self, status: int, headers: dict[str, str], stream: Any = None):
        self.status = int(status)
        self.headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        self._stream = stream

    def read(self, size: int) -> bytes:
        if self._stream is None:
            return b""
        return self._stream.read(size)

    def close(self) -> None:
        try:
            if self._stream is not None:
                self._stream.close()
        except Exception:  # noqa: BLE001
            pass


#: `http_get(url, timeout)` → `Response`. YÖNLENDİRMEYİ İZLEMEZ (3xx'i aynen döner).
HttpGet = Callable[[str, float], Response]


def urllib_get(url: str, timeout: float) -> Response:
    """Gerçek istek: urllib, yönlendirme KAPALI (her adım `download` içinde denetlenir)."""
    import urllib.error
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: D401
            return None  # 3xx → HTTPError; adres burada denetlenmeden izlenmez

    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(
        url, headers={"User-Agent": f"lol-balance-collector/{__version__}",
                      "Accept": "application/octet-stream"})
    try:
        handle = opener.open(request, timeout=timeout)  # noqa: S310 — check_url'den geçti
    except urllib.error.HTTPError as exc:
        return Response(exc.code, dict(exc.headers or {}), exc)
    except Exception as exc:  # noqa: BLE001 — DNS, TLS, zaman aşımı…
        raise UpdateError(E_NETWORK, type(exc).__name__) from exc
    return Response(handle.status, dict(handle.headers or {}), handle)


def _open_followed(url: str, http_get: HttpGet, timeout: float) -> Response:
    """Yönlendirmeleri ELLE izler; her adım `check_url`'den geçer. 200 dışı → hata."""
    current = check_url(url, first=True)
    for _ in range(MAX_REDIRECTS + 1):
        try:
            response = http_get(current, timeout)
        except UpdateError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise UpdateError(E_NETWORK, type(exc).__name__) from exc
        if response.status in (301, 302, 303, 307, 308):
            location = response.headers.get("location", "")
            response.close()
            if not location:
                raise UpdateError(E_NETWORK, "redirect without location")
            current = check_url(urljoin(current, location))
            continue
        if response.status != 200:
            response.close()
            raise UpdateError(E_NETWORK, f"HTTP {response.status}")
        return response
    raise UpdateError(E_NETWORK, "too many redirects")


def _declared_length(response: Response) -> Optional[int]:
    try:
        value = int(response.headers.get("content-length", ""))
    except ValueError:
        return None
    return value if value >= 0 else None


def _check_cancel(cancel: Optional[threading.Event], deadline: float, clock: Callable[[], float]
                  ) -> None:
    if cancel is not None and cancel.is_set():
        raise UpdateError(E_CANCELLED)
    if clock() > deadline:
        raise UpdateError(E_NETWORK, "timeout")


def fetch_checksum(url: str, http_get: HttpGet, *, cancel: Optional[threading.Event] = None,
                   timeout: float = SOCKET_TIMEOUT_S,
                   clock: Callable[[], float] = time.monotonic) -> str:
    """`.sha256` dosyasını (en fazla `MAX_CHECKSUM_BYTES`) okuyup katı ayrıştırır."""
    deadline = clock() + TOTAL_TIMEOUT_S
    _check_cancel(cancel, deadline, clock)
    response = _open_followed(url, http_get, timeout)
    try:
        declared = _declared_length(response)
        if declared is not None and declared > MAX_CHECKSUM_BYTES:
            raise UpdateError(E_BAD_CHECKSUM, "too large")
        data = b""
        while True:
            _check_cancel(cancel, deadline, clock)
            chunk = response.read(MAX_CHECKSUM_BYTES + 1 - len(data))
            if not chunk:
                break
            data += chunk
            if len(data) > MAX_CHECKSUM_BYTES:
                raise UpdateError(E_BAD_CHECKSUM, "too large")
    except UpdateError:
        raise
    except Exception as exc:  # noqa: BLE001 — okuma sırasında bağlantı koptu
        raise UpdateError(E_NETWORK, type(exc).__name__) from exc
    finally:
        response.close()
    return parse_checksum(data)


def _remove_quiet(path: Path) -> bool:
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def download_to(url: str, target: Path, http_get: HttpGet, *, expected_sha256: str,
                cancel: Optional[threading.Event] = None,
                progress: Optional[Callable[[int, Optional[int]], None]] = None,
                max_bytes: int = MAX_EXE_BYTES, timeout: float = SOCKET_TIMEOUT_S,
                clock: Callable[[], float] = time.monotonic) -> Path:
    """Akışla `target`'a yazar (belleğe almaz), SHA-256'yı yazarken hesaplar. Herhangi bir
    hata/iptal/eşleşmezlikte `target` silinir ve `UpdateError` fırlar."""
    deadline = clock() + TOTAL_TIMEOUT_S
    _check_cancel(cancel, deadline, clock)
    response = _open_followed(url, http_get, timeout)
    digest = hashlib.sha256()
    done = 0
    created = False
    try:
        total = _declared_length(response)
        if total is not None and total > max_bytes:
            raise UpdateError(E_TOO_LARGE, str(total))
        # Sabit adlı artık varsa önce kaldırılır; sonra YALNIZ yeni dosya yaratılır (O_EXCL):
        # var olan bir dosyanın/bağlantının üzerine yazılmaz.
        _remove_quiet(target)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        try:
            fd = os.open(str(target), flags, 0o600)
        except OSError as exc:
            raise UpdateError(E_NO_PERMISSION, type(exc).__name__) from exc
        created = True
        with os.fdopen(fd, "wb") as handle:
            if progress is not None:
                progress(0, total)
            while True:
                _check_cancel(cancel, deadline, clock)
                try:
                    chunk = response.read(CHUNK_BYTES)
                except Exception as exc:  # noqa: BLE001
                    raise UpdateError(E_NETWORK, type(exc).__name__) from exc
                if not chunk:
                    break
                done += len(chunk)
                if done > max_bytes:
                    raise UpdateError(E_TOO_LARGE, str(done))
                digest.update(chunk)
                handle.write(chunk)
                if progress is not None:
                    progress(done, total)
            handle.flush()
            os.fsync(handle.fileno())
        if total is not None and done != total:
            raise UpdateError(E_NETWORK, f"short read {done}/{total}")
        if not hmac.compare_digest(digest.hexdigest(), expected_sha256):
            raise UpdateError(E_MISMATCH)
        return target
    except BaseException as exc:
        if created:
            _remove_quiet(target)
        if isinstance(exc, (UpdateError, KeyboardInterrupt, SystemExit)):
            raise
        raise UpdateError(E_NETWORK, type(exc).__name__) from exc
    finally:
        response.close()


# --------------------------------------------------------------------------- #
# Dosya adları + hazırlık
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Paths:
    """Güncellemenin dokunduğu dosyalar — HEPSİ exe'nin klasöründe, sabit adlarla."""

    exe: Path

    @property
    def folder(self) -> Path:
        return self.exe.parent

    @property
    def old(self) -> Path:
        return self.folder / (self.exe.stem + OLD_SUFFIX)

    @property
    def part(self) -> Path:
        return self.folder / (self.exe.stem + PART_SUFFIX)

    @property
    def probe(self) -> Path:
        return self.folder / (self.exe.stem + PROBE_SUFFIX)


def running_exe() -> Path:
    return Path(sys.executable).resolve()


def can_write(folder: Path, probe: Path) -> bool:
    """Klasöre dosya yaratıp silebiliyor muyuz? (Program Files gibi yerler: hayır.)"""
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        _remove_quiet(probe)
        fd = os.open(str(probe), flags, 0o600)
        os.close(fd)
    except OSError:
        return False
    return _remove_quiet(probe)


def prepare(version: str, *, current: str = __version__, frozen: bool,
            exe: Optional[Path] = None) -> Paths:
    """İndirmeden ÖNCE: biçim, "daha yeni mi", frozen mı, yazma izni. Hata → `UpdateError`."""
    check_version(version)
    if not is_newer(version, current):
        raise UpdateError(E_NOT_NEWER, f"{version} <= {current}")
    if not frozen:
        raise UpdateError(E_NOT_FROZEN)
    paths = Paths(exe if exe is not None else running_exe())
    if not can_write(paths.folder, paths.probe):
        raise UpdateError(E_NO_PERMISSION, "folder not writable")
    return paths


def download_verified(version: str, paths: Paths, http_get: HttpGet = urllib_get, *,
                      cancel: Optional[threading.Event] = None,
                      progress: Optional[Callable[[int, Optional[int]], None]] = None,
                      clock: Callable[[], float] = time.monotonic) -> Path:
    """Önce `.sha256` (aynı etiket), sonra exe `paths.part`'a; doğrulanmış yolu döner."""
    exe_url, sha_url = asset_urls(version)
    expected = fetch_checksum(sha_url, http_get, cancel=cancel, clock=clock)
    return download_to(exe_url, paths.part, http_get, expected_sha256=expected, cancel=cancel,
                       progress=progress, clock=clock)


# --------------------------------------------------------------------------- #
# Kurulum (yer değiştirme + yeniden başlatma) — geri alınabilir
# --------------------------------------------------------------------------- #

#: `launcher(argv)` — yeni süreci başlatır (kabuk YOK). Başlatamazsa istisna.
Launcher = Callable[[Sequence[str]], Any]


def default_launcher(argv: Sequence[str]) -> Any:
    import subprocess

    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0)
    return subprocess.Popen(  # noqa: S603 — argüman listesi, shell=False
        list(argv), shell=False, close_fds=True, creationflags=flags,
        cwd=str(Path(argv[0]).parent), stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def install(verified: Path, paths: Paths, *, pid: Optional[int] = None,
            launcher: Launcher = default_launcher,
            rename: Callable[[Path, Path], None] = os.rename) -> None:
    """Doğrulanmış dosyayı asıl ada koyar ve yeni exe'yi başlatır. Başarısızsa GERİ ALIR:
    asıl ad eski (çalışan) exe'yi gösterir, geçici dosya silinir, `UpdateError` fırlar.

    Başarılı dönüşte çağıran (pencere) süreci TEMİZ kapatmalıdır; yeni süreç bizi bekler."""
    pid = os.getpid() if pid is None else int(pid)
    if verified != paths.part or not verified.is_file():
        raise UpdateError(E_REPLACE, "verified file missing")
    # Önceki güncellemeden kalan eski exe (normalde açılışta silinir).
    if paths.old.exists() and not _remove_quiet(paths.old):
        _remove_quiet(verified)
        raise UpdateError(E_REPLACE, "old file locked")
    # 1) çalışan exe → .old.exe (Windows çalışan exe'nin yeniden adlandırılmasına izin verir)
    try:
        rename(paths.exe, paths.old)
    except OSError as exc:
        _remove_quiet(verified)
        raise UpdateError(E_REPLACE, type(exc).__name__) from exc
    # 2) doğrulanmış dosya → asıl ad
    try:
        rename(verified, paths.exe)
    except OSError as exc:
        _rollback(paths, rename, new_in_place=False)
        raise UpdateError(E_REPLACE, type(exc).__name__) from exc
    # 3) yeni exe — kabuksuz, argüman listesiyle; eski süreç bitene kadar bekleyecek
    try:
        launcher([str(paths.exe), WAIT_FLAG, str(pid)])
    except Exception as exc:  # noqa: BLE001
        _rollback(paths, rename, new_in_place=True)
        raise UpdateError(E_LAUNCH, type(exc).__name__) from exc


def _rollback(paths: Paths, rename: Callable[[Path, Path], None], *, new_in_place: bool) -> None:
    """Eski exe'yi asıl ada geri koyar. Yeni dosya asıl addaysa önce geçici ada çekilir (ve
    silinir) — çalışmayan/başlamamış yeni exe asıl adda KALMAZ."""
    if new_in_place:
        try:
            rename(paths.exe, paths.part)
        except OSError:
            log.warning("Rollback: could not move the new file aside")
    try:
        rename(paths.old, paths.exe)
    except OSError:
        log.error("Rollback failed: %s could not be restored", paths.exe.name)
    _remove_quiet(paths.part)


# --------------------------------------------------------------------------- #
# Yeni sürecin açılışı: bayrak, bekleme, artık temizliği
# --------------------------------------------------------------------------- #


def pop_wait_flag(argv: Sequence[str]) -> tuple[list[str], Optional[int]]:
    """`[--updated-from, <pid>, ...]` → (`[...]`, pid). Bayrak yalnız ilk sırada ve geçerli bir
    PID ile tanınır; yoksa argümanlar aynen döner."""
    args = list(argv)
    if len(args) >= 2 and args[0] == WAIT_FLAG and re.fullmatch(r"[0-9]{1,10}", args[1]):
        pid = int(args[1])
        if 0 < pid < 2 ** 32:
            return args[2:], pid
    return args, None


def _process_gone_windows(pid: int, timeout_s: float) -> bool:
    import ctypes

    synchronize = 0x00100000
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    handle = kernel32.OpenProcess(synchronize, False, pid)
    if not handle:
        return True  # süreç yok (ya da erişim yok: beklenecek bir şey kalmadı)
    try:
        return kernel32.WaitForSingleObject(handle, int(timeout_s * 1000)) == 0
    finally:
        kernel32.CloseHandle(handle)


def wait_for_pid(pid: int, timeout_s: float) -> bool:
    """Süreç bitene kadar (en fazla `timeout_s`) bekler; bittiyse True."""
    try:
        if os.name == "nt":
            return _process_gone_windows(pid, timeout_s)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except OSError:
                return True
            time.sleep(0.1)
        return False
    except Exception:  # noqa: BLE001 — bekleme açılışı asla düşürmez
        return True


def wait_for_previous(pid: int, paths: Paths, *, timeout_s: float = WAIT_TIMEOUT_S,
                      wait_pid: Callable[[int, float], bool] = wait_for_pid,
                      clock: Callable[[], float] = time.monotonic,
                      sleep: Callable[[float], None] = time.sleep) -> bool:
    """Yeni süreç: eski Python sürecinin bitmesini, ardından eski exe dosyasının serbest
    kalmasını (onefile önyükleyicisi de çıktı) bekler. Süre dolarsa yine de açılır."""
    deadline = clock() + timeout_s
    wait_pid(pid, max(0.0, deadline - clock()))
    while True:
        if _remove_quiet(paths.old):
            return True
        if clock() >= deadline:
            log.warning("Previous instance still holds %s; continuing", paths.old.name)
            return False
        sleep(0.2)


def cleanup_leftovers(paths: Paths) -> None:
    """Açılışta sessiz temizlik: eski exe + yarım indirme + yazma sınaması. Silinemeyen
    (kilitli) dosya yutulur; yalnız bu sabit adlara dokunulur."""
    for leftover in (paths.old, paths.part, paths.probe):
        try:
            if leftover.exists():
                _remove_quiet(leftover)
        except OSError:
            pass


def startup(argv: Sequence[str], *, frozen: bool, exe: Optional[Path] = None,
            wait: Callable[..., bool] = wait_for_previous) -> list[str]:
    """`__main__` girişi: bayrağı ayıklar; frozen'da önceki süreci bekler ve artıkları siler.
    Kalan argümanları döner (bayrak dışında argüman yoksa pencere açılır). Hiç fırlatmaz."""
    rest, pid = pop_wait_flag(argv)
    if not frozen:
        return rest
    try:
        paths = Paths(exe if exe is not None else running_exe())
        if pid is not None:
            wait(pid, paths)
        cleanup_leftovers(paths)
    except Exception:  # noqa: BLE001 — temizlik açılışı asla engellemez
        log.debug("self-update startup cleanup failed", exc_info=True)
    return rest
