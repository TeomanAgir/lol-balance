"""Denetim günlüğü (admin_contract §8, GÖREV 41) — TEK yazım noktası.

`record` hesap düzeyinde kim-ne-yaptı satırını control.db'nin `audit_log`
tablosuna yazar. Yazım EN-İYİ-ÇABADIR: hata asıl isteği BOZMAZ (yutulur +
uyarı log'u; log'a yalnız eylem adı ve hata sınıfı yazılır). Çağıran, asıl
işlem başarıyla bittikten SONRA çağırır (başarısız istek günlüğe düşmez).

Günlüğe e-posta, şifre, token YAZILMAZ — `detail`'e yalnız kimlik numaraları,
adlar ve işlem parametreleri konur. v1'de satırlar silinmez.

`target` biçimi: "<tür>:<id>" — `match:42`, `player:7`, `account:5`,
`invite:3`, `meta_snapshot:9` (eylemin konusu olan varlık).
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Optional

from ..config import Settings
from ..db import connect
from . import accounts

logger = logging.getLogger(__name__)


def _write(path: str, action: str, actor_id: Optional[int], group: Optional[str],
           target: Optional[str], detail: Optional[dict[str, Any]]) -> None:
    conn = connect(path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO audit_log (at, actor_id, group_name, action, target, detail_json)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (accounts.now_db(), actor_id, group, action, target,
                 None if detail is None
                 else json.dumps(detail, ensure_ascii=False, sort_keys=True)),
            )
    finally:
        conn.close()


def record(settings: Settings, action: str, *, actor_id: Optional[int],
           group: Optional[str] = None, target: Optional[str] = None,
           detail: Optional[dict[str, Any]] = None) -> None:
    """Bir denetim satırı yazar; hiçbir koşulda istisna FIRLATMAZ.

    control.db yoksa (hesap kullanılmayan kurulum) satır yazılmaz ve dosya
    OLUŞTURULMAZ — günlüğe düşen bütün eylemler oturum ister, oturum varsa
    dosya da vardır."""
    try:
        path = settings.control_db_path
        if not os.path.exists(path):
            return
        _write(path, action, actor_id, group, target, detail)
    except Exception as exc:  # noqa: BLE001 — günlük yazımı isteği bozmaz
        logger.warning("Audit log write skipped (action=%s): %s", action, type(exc).__name__)
