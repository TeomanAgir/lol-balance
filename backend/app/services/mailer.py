"""E-posta gönderimi (auth_contract §9, GÖREV 39) — stdlib `smtplib`, TLS.

- SMTP yapılandırılmamışsa (`Settings.mail is None`) gönderici YOKTUR; çağıran
  sessizce atlar (`email_sent: false`, sıfırlama isteği yine 204).
- Gönderici `auth_deps.get_mailer` dependency'siyle enjekte edilir; testler onu
  sahte bir göndericiyle değiştirir, gerçek ağa/SMTP'ye ÇIKMAZ.
- Gönderim hatası istisna fırlatmaz: `send` False döner. Log'a alıcı adresi,
  bağlantı/token veya SMTP kimlik bilgisi YAZILMAZ (yalnız hata türü).
"""
from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage
from typing import Protocol

from ..config import MailConfig

logger = logging.getLogger(__name__)

SMTP_TIMEOUT_S = 10.0


class Mailer(Protocol):
    def send(self, to: str, subject: str, body: str) -> bool: ...


class SmtpMailer:
    """Port 465 → doğrudan TLS (SMTPS); diğer portlar → STARTTLS ZORUNLU."""

    def __init__(self, config: MailConfig) -> None:
        self._config = config

    def send(self, to: str, subject: str, body: str) -> bool:
        cfg = self._config
        msg = EmailMessage()
        msg["From"] = cfg.mail_from
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)
        context = ssl.create_default_context()
        try:
            if cfg.port == 465:
                smtp = smtplib.SMTP_SSL(cfg.host, cfg.port, timeout=SMTP_TIMEOUT_S,
                                        context=context)
            else:
                smtp = smtplib.SMTP(cfg.host, cfg.port, timeout=SMTP_TIMEOUT_S)
            with smtp:
                if cfg.port != 465:
                    smtp.starttls(context=context)
                if cfg.user:
                    smtp.login(cfg.user, cfg.password or "")
                smtp.send_message(msg)
            return True
        except Exception as exc:  # noqa: BLE001 — gönderim hatası isteği bozmaz
            logger.warning("E-mail send failed (%s)", type(exc).__name__)
            return False


def safe_send(mailer: Mailer, to: str, subject: str, body: str) -> bool:
    """Gönderim hatası (enjekte edilmiş göndericide istisna dahil) isteği
    BOZMAZ (auth_contract §5.2/§9): sonuç bool, log'da yalnız hata türü."""
    try:
        return bool(mailer.send(to, subject, body))
    except Exception as exc:  # noqa: BLE001
        logger.warning("E-mail send failed (%s)", type(exc).__name__)
        return False


def invite_message(url: str, display_name: str, group_label: str) -> tuple[str, str]:
    """Davet şablonu (tr + en tek gövdede)."""
    subject = "lol-balance daveti / invitation"
    body = (
        f"Merhaba {display_name},\n\n"
        f"\"{group_label}\" grubundaki oyuncu kaydın için lol-balance'a davet edildin.\n"
        f"Hesabını oluşturmak için bağlantıyı aç (14 gün geçerli, tek kullanımlık):\n\n"
        f"{url}\n\n"
        "Bu daveti beklemiyorsan e-postayı yok sayabilirsin.\n\n"
        "---\n\n"
        f"Hi {display_name},\n\n"
        f"You have been invited to lol-balance for your player in the \"{group_label}\" group.\n"
        "Open the link to create your account (valid for 14 days, single use):\n\n"
        f"{url}\n\n"
        "If you did not expect this invitation, you can ignore this e-mail.\n"
    )
    return subject, body


def reset_message(url: str) -> tuple[str, str]:
    """Şifre sıfırlama şablonu (tr + en tek gövdede)."""
    subject = "lol-balance şifre sıfırlama / password reset"
    body = (
        "Merhaba,\n\n"
        "lol-balance hesabın için şifre sıfırlama istendi. Yeni şifreni belirlemek için "
        "bağlantıyı aç (tek kullanımlık):\n\n"
        f"{url}\n\n"
        "Bu isteği sen yapmadıysan e-postayı yok sayabilirsin; şifren değişmez.\n\n"
        "---\n\n"
        "Hello,\n\n"
        "A password reset was requested for your lol-balance account. Open the link to set "
        "a new password (single use):\n\n"
        f"{url}\n\n"
        "If you did not request this, you can ignore this e-mail; your password stays the same.\n"
    )
    return subject, body
