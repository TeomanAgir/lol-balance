"""Backend ret kodları — TEK sınıflandırma noktası (admin_contract §4.8, GÖREV 41).

Backend, istemcinin ayırt etmesi gereken retlerde `detail` metninin yanında sabit bir
`code` alanı döndürür. Collector ÖNCE ona bakar. `code` alanı yoksa (GÖREV 41 öncesi
backend) Türkçe `detail` metnindeki ayırt edici parçaya bakılır — bu YEDEK yol yalnız
burada yaşar; başka hiçbir modül `in detail` kontrolü yapmaz.

Tanınmayan kod ya da kodsuz ve tanınmayan metin → `None`. Çağıranlar `None`'ı GÜVENLİ
taraf olarak işler (kayıt outbox'ta kalır, kalıcı ret sayılmaz).
"""

from __future__ import annotations

from typing import Optional

import httpx

NOT_PARTICIPANT = "not_participant"  # 403 — gönderen maçın oyuncusu değil (§4.1)
SUBMIT_BANNED = "submit_banned"  # 403 — hesabın maç göndermesi engelli (§6)
ACCOUNT_SUSPENDED = "account_suspended"  # 403 — giriş: hesap askıya alınmış (§6)
NOT_GROUP_MEMBER = "not_group_member"  # 403 — oturum var ama grubun üyesi değil
NOT_GROUP_ADMIN = "not_group_admin"  # 403 — grup admini rolü gerekli (§3)
KEY_CLOSED = "key_closed"  # 401 — o grupta API anahtarı kapalı (§5)

KNOWN_CODES = frozenset({
    NOT_PARTICIPANT, SUBMIT_BANNED, ACCOUNT_SUSPENDED, NOT_GROUP_MEMBER, NOT_GROUP_ADMIN,
    KEY_CLOSED,
})

#: Kalıcı ret sayılan gönderim kodları (kayıt rejected/'a taşınır, yeniden denenmez).
PERMANENT_SUBMIT_CODES = frozenset({NOT_PARTICIPANT, SUBMIT_BANNED})

#: YEDEK (kodsuz eski backend): `detail` metninin ayırt edici parçası → kod. Sıra önemlidir.
_LEGACY_TEXT = (
    ("kendi oynad", NOT_PARTICIPANT),  # "Yalnız kendi oynadığın maçı gönderebilirsin."
    ("engellendi", SUBMIT_BANNED),  # "Bu hesabın maç göndermesi engellendi."
    ("askıya", ACCOUNT_SUSPENDED),  # "Bu hesap askıya alındı."
    ("üyesi değil", NOT_GROUP_MEMBER),  # "Bu grubun üyesi değilsiniz."
    ("yöneticisine özel", NOT_GROUP_ADMIN),  # "Bu işlem grup yöneticisine özeldir."
    ("kapal", KEY_CLOSED),  # "Bu grupta API anahtarı kapalı; ..."
)


def _body(response: httpx.Response) -> dict:
    try:
        data = response.json()
    except Exception:  # noqa: BLE001 — JSON olmayan gövde
        return {}
    return data if isinstance(data, dict) else {}


def response_detail(response: httpx.Response) -> str:
    """Hata yanıtının `detail` metni (JSON değilse gövdenin başı) — insan için."""
    detail = _body(response).get("detail")
    return str(detail)[:300] if detail is not None else response.text[:300]


def code_from_text(detail: str) -> Optional[str]:
    """Kodsuz eski yanıt için metin yedeği; tanınmazsa None."""
    text = (detail or "").casefold()
    for needle, code in _LEGACY_TEXT:
        if needle in text:
            return code
    return None


def rejection_code(response: httpx.Response) -> Optional[str]:
    """Retin kodu: önce `code` alanı (bilinmeyen kod → None), yoksa metin yedeği."""
    body = _body(response)
    if "code" in body and body["code"] is not None:
        code = str(body["code"])
        return code if code in KNOWN_CODES else None
    detail = body.get("detail")
    return code_from_text(str(detail) if detail is not None else response.text)
