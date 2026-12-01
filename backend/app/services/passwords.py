"""Şifre özeti — stdlib `hashlib.scrypt` (auth_contract §3, GÖREV 39).

Biçim: "scrypt$<log2N>$<r>$<p>$<salt_b64>$<hash_b64>" — parametreler özet
metninde taşınır; güncel parametrelerden farklı bir özet girişte doğrulanınca
`needs_rehash=True` döner ve çağıran yeniden üretir.

Bellek: scrypt ~128·r·N bayt kullanır (N=2^15, r=8 → 32 MiB). Pod limiti
512 MiB olduğu için eşzamanlı özet sayısı bir semaforla sınırlanır
(MAX_CONCURRENT × ~32 MiB). `hashlib.scrypt`'in varsayılan `maxmem`'i
(32 MiB) bu parametrelere YETMEZ; sınır açıkça verilir.

Şifre, tuz ve özet LOG'A YAZILMAZ.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
from typing import Optional

# Güncel parametreler (auth_contract §3). Modül seviyesindedir: testler küçük
# N ile hızlı koşabilsin diye monkeypatch'lenebilir; üretim değerleri değişmez.
SCRYPT_LOG2_N = 15
SCRYPT_R = 8
SCRYPT_P = 3
SALT_BYTES = 16
DKLEN = 32

# Eşzamanlı scrypt üst sınırı: 4 × ~32 MiB ≈ 128 MiB tepe (512 MiB pod limiti).
MAX_CONCURRENT = 4
_slots = threading.BoundedSemaphore(MAX_CONCURRENT)

# Şifresiz hesap (create-sysadmin, auth_contract §5.2) için özet yerine konan
# işaret: hiçbir şifreyle doğrulanmaz; şifre sıfırlama bağlantısıyla belirlenir.
UNUSABLE_PASSWORD = "!"

PREFIX = "scrypt"
# DB'deki özetten okunan parametrelerin makul sınırları (bozuk/aşırı değerle
# bellek tüketimi tetiklenmesin).
_MAX_LOG2_N = 20
_MAX_R = 32
_MAX_P = 16


def _maxmem(log2n: int, r: int, p: int) -> int:
    # OpenSSL'in gerçek ihtiyacı ~128·r·(N + p + 2); iki katı + 1 MiB pay yalnız
    # SINIRDIR, ayrılan bellek değildir.
    return 2 * 128 * r * ((1 << log2n) + p + 2) + (1 << 20)


def _derive(password: str, salt: bytes, log2n: int, r: int, p: int, dklen: int) -> bytes:
    with _slots:
        return hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=1 << log2n,
            r=r,
            p=p,
            dklen=dklen,
            maxmem=_maxmem(log2n, r, p),
        )


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def hash_password(password: str) -> str:
    """Güncel parametrelerle yeni tuzlu özet üretir."""
    log2n, r, p = SCRYPT_LOG2_N, SCRYPT_R, SCRYPT_P
    salt = secrets.token_bytes(SALT_BYTES)
    digest = _derive(password, salt, log2n, r, p, DKLEN)
    return f"{PREFIX}${log2n}${r}${p}${_b64(salt)}${_b64(digest)}"


def _parse(stored: str) -> Optional[tuple[int, int, int, bytes, bytes]]:
    parts = stored.split("$")
    if len(parts) != 6 or parts[0] != PREFIX:
        return None
    try:
        log2n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = base64.b64decode(parts[4], validate=True)
        digest = base64.b64decode(parts[5], validate=True)
    except (ValueError, TypeError):
        return None
    if not (1 <= log2n <= _MAX_LOG2_N and 1 <= r <= _MAX_R and 1 <= p <= _MAX_P):
        return None
    if not salt or not digest:
        return None
    return log2n, r, p, salt, digest


_dummy_lock = threading.Lock()
_dummy_hash: Optional[str] = None


def _dummy() -> str:
    """Hesap bulunmadığında/özet kullanılamadığında AYNI maliyette iş yapmak
    için güncel parametreli sabit bir özet (zamanlama farkı sızmasın)."""
    global _dummy_hash
    with _dummy_lock:
        current = (SCRYPT_LOG2_N, SCRYPT_R, SCRYPT_P)
        if _dummy_hash is None or _parse(_dummy_hash)[:3] != current:
            _dummy_hash = hash_password(secrets.token_urlsafe(16))
        return _dummy_hash


def verify_password(password: str, stored: Optional[str]) -> tuple[bool, bool]:
    """(doğru_mu, yeniden_özetlenmeli_mi).

    `stored` None (hesap yok) ya da çözümlenemez (şifresiz hesap) olsa bile bir
    scrypt hesabı yapılır ve False döner — yanıt süresi hesabın varlığını ele
    vermesin. Karşılaştırma sabit zamanlıdır (hmac.compare_digest).
    """
    parsed = _parse(stored) if stored else None
    if parsed is None:
        log2n, r, p, salt, digest = _parse(_dummy())
        _derive(password, salt, log2n, r, p, len(digest))
        return False, False
    log2n, r, p, salt, digest = parsed
    candidate = _derive(password, salt, log2n, r, p, len(digest))
    if not hmac.compare_digest(candidate, digest):
        return False, False
    needs_rehash = (log2n, r, p, len(salt), len(digest)) != (
        SCRYPT_LOG2_N, SCRYPT_R, SCRYPT_P, SALT_BYTES, DKLEN
    )
    return True, needs_rehash
