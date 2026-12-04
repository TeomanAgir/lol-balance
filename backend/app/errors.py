"""Makine-okur hata kodları (admin_contract §4.8, GÖREV 41 dilim E).

İstemcinin (collector) ayırt etmesi gereken retler `detail`'in YANINDA sabit bir
`code` alanı taşır: `{"detail": "…", "code": "<kod>"}`. Tek mekanizma:
`CodedHTTPException` + `main.py`'deki handler'ı. HTTP durum kodu, `detail` metni
ve başlıklar değişmez; diğer hata yanıtlarına `code` EKLENMEZ.
"""
from __future__ import annotations

from typing import Optional

from fastapi import HTTPException

NOT_PARTICIPANT = "not_participant"        # 403 — gönderen maçın oyuncusu değil (§4.1)
SUBMIT_BANNED = "submit_banned"            # 403 — hesabın maç göndermesi engelli (§6)
ACCOUNT_SUSPENDED = "account_suspended"    # 403 — giriş: hesap askıya alınmış (§6)
NOT_GROUP_MEMBER = "not_group_member"      # 403 — oturum var, grubun üyesi değil
NOT_GROUP_ADMIN = "not_group_admin"        # 403 — grup admini rolü gerekli (§3)
KEY_CLOSED = "key_closed"                  # 401 — grupta API anahtarı kapalı (§5)
DEVICE_SCOPE = "device_scope"              # 403 — cihaz oturumu bu uçta geçerli değil (auth_contract §3)


class CodedHTTPException(HTTPException):
    """`code` alanı taşıyan HTTPException (yanıt: {"detail", "code"})."""

    def __init__(self, status_code: int, detail: str, code: str,
                 headers: Optional[dict[str, str]] = None) -> None:
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.code = code
