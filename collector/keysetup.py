"""Yeni grup kurulumu (anahtarla) — GÖREV 41, admin_contract §5 / §10.

0.5.0'dan itibaren collector HESAPLA çalışır; API anahtarı normal işleyişte KULLANILMAZ.
Tek istisna, henüz kimsenin hesabı olmayan YENİ bir grubu başlatmaktır (Teoman: "yeni grup
ekleme kısmını API key ile yapıyorduk, şu an öyle durabilir"). Bu modül o gelişmiş yolun
gönderim tarafıdır; pencere akışı: anahtar girilir → `check_setup_key` → "İlk Kurulum
Taraması" (listeleme, gönderim YOK) → işaretlenenler `send_first_setup_with_key` ile.

Bilinçli sınırlar:
- Anahtar hiçbir dosyaya YAZILMAZ (`.env`/`groups.json`'a eklenmez), log'a girmez; yalnız
  bu işin süresince bellekte yaşar. Hesapla giriş YAPILMAMIŞ kurulumda da çalışır.
- Anahtarla giden maçlar backend'de HER ZAMAN onay bekler ve "gönderen bilinmiyor" görünür
  (`via_key`); kullanıcıya bu söylenir.
- Outbox KULLANILMAZ: anahtar saklanmadığı için sonradan yeniden denenemez. Gönderilemeyen
  maç sayılır ve raporlanır; tarama tekrarlanabilir (backend `source_game_id` ile idempotent).
- 401 (anahtar hatalı / grupta anahtar kapalı) gönderimi HEMEN durdurur — sonsuz deneme yok.
"""

from __future__ import annotations

import dataclasses
import logging
from typing import Optional, Sequence

import httpx

from .archive import archive_raw
from .backfill import BackfillStats, SetupCandidate, record_result
from .config import Config
from .i18n import msg
from .errors import rejection_code
from .sender import Sender, SendOutcome, key_rejection_key

log = logging.getLogger("collector.keysetup")

PLAYERS_PATH = "/api/v1/players"


class KeySetupError(Exception):
    """Kullanıcıya gösterilecek hata; `key` i18n anahtarıdır."""

    def __init__(self, key: str, **params: object):
        self.key = key
        self.params = params
        super().__init__(key)

    def message(self) -> str:
        return msg(self.key, **self.params)


def key_config(config: Config, api_key: str) -> Config:
    """Anahtarla istek atan config kopyası (hesap oturumu taşınmaz → `X-API-Key`)."""
    return dataclasses.replace(config, api_key=api_key.strip(), auth=None, group_name=None)


def check_setup_key(
    config: Config,
    api_key: str,
    *,
    transport: Optional[httpx.BaseTransport] = None,
    timeout: float = 15.0,
) -> int:
    """Anahtarı `GET /players` ile doğrular (tarama başlamadan). Gruptaki oyuncu sayısını
    döner; hata = `KeySetupError` (anahtar hatalı / grupta kapalı / sunucuya ulaşılamıyor)."""
    key = (api_key or "").strip()
    if not key:
        raise KeySetupError("groups.error.key_empty")
    try:
        with httpx.Client(
            base_url=config.backend_url, headers={"X-API-Key": key}, timeout=timeout,
            transport=transport, follow_redirects=True,
        ) as client:
            response = client.get(PLAYERS_PATH)
    except httpx.HTTPError as exc:
        raise KeySetupError(
            "account.error.unreachable", url=config.backend_url, error=type(exc).__name__
        ) from None
    status = response.status_code
    if status in (401, 403):
        raise KeySetupError(key_rejection_key(rejection_code(response)))
    if not 200 <= status < 300:
        raise KeySetupError("account.error.unexpected", status=status)
    try:
        return len(response.json() or [])
    except ValueError:
        raise KeySetupError("account.error.unexpected", status=status) from None


def send_first_setup_with_key(
    config: Config,
    api_key: str,
    candidates: Sequence[SetupCandidate],
    *,
    transport: Optional[httpx.BaseTransport] = None,
) -> BackfillStats:
    """İŞARETLENEN adayları kronolojik sırayla anahtarla gönderir (outbox YOK).

    401 → `KeySetupError` (kalan maçlar gönderilmez); diğer başarısızlıklar `stats.errors`'a.
    """
    cfg = key_config(config, api_key)
    stats = BackfillStats()
    sender = Sender(cfg, transport=transport)
    try:
        for candidate in sorted(candidates, key=lambda c: c.played_at):
            archive_raw(cfg, candidate.game_id, candidate.raw)
            outcome = sender.send(sender.with_client_id(dict(candidate.payload)))
            if outcome is SendOutcome.REJECTED and sender.last_http_status == 401:
                raise KeySetupError(key_rejection_key(sender.last_code))
            record_result(stats, sender, outcome)
            if outcome is SendOutcome.OK:
                stats.sent += 1
            else:
                stats.errors.append(f"{candidate.game_id}: {sender.last_reason or outcome.value}")
    finally:
        sender.close()
    log.info("New group setup (API key): %d matches sent, %d not sent",
             stats.sent, len(stats.errors))
    return stats
