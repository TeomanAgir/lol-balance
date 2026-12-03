"""Collector sağlığı uçları (api_contract §6 "Collector sağlığı (GÖREV 13)").

Salt izleme: rating'e etkisi yoktur, `ingest_events` ve maç verisi değişmez.
Grup çözümlemesi main.py'deki global `require_group` ile yapılır (oturum +
`X-Group`, auth_contract §4). `POST /health/heartbeat` collector'ın altı
ucundan biridir: her üye (oturum/cihaz token'ı) ve geçiş döneminde `X-API-Key`
tek başına geçerlidir. `GET /health/collectors` grup admini rolü ister
(`deps.require_group_admin`, admin_contract §3; [Teoman, 2026-12-04]): o grubun
admini ya da süper yönetici 200, normal üye 403, anahtar tek başına 401.
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends

from ..deps import AdminContext, get_db, require_group_admin
from ..schemas import CollectorHealthOut, HeartbeatIn, HeartbeatResponse
from ..services.health import list_collectors, record_heartbeat, require_client_id

router = APIRouter()


@router.post("/health/heartbeat")
def post_heartbeat(
    body: HeartbeatIn,
    conn: sqlite3.Connection = Depends(get_db),
) -> HeartbeatResponse:
    # last_seen gövdeden ALINMAZ; sunucu saatiyle atanır (api_contract §6).
    client_id = require_client_id(body.client_id)
    record_heartbeat(conn, client_id, body.version, body.outbox_pending)
    return HeartbeatResponse(ok=True)


@router.get("/health/collectors")
def get_collectors(
    _admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[CollectorHealthOut]:
    return [CollectorHealthOut(**row) for row in list_collectors(conn)]
