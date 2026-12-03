"""POST /ingest/match — bkz. docs/ingest_contract.md + admin_contract §4.1 (GÖREV 41).

Maç artık doğrudan işlenmez: `ingest_events` + `submissions(pending)` +
gönderen satırı TEK transaction'da yazılır; gönderen grubun admini ya da süper
yöneticiyse aynı istek içinde onaylanır (services/submissions).

İki kimlik yolu:
- Oturum (çerez ya da Bearer + X-Group + üyelik): etkin `submit`/`access`
  engeli 403; gönderen maçta olmalı (403; istisna yok).
- API anahtarı (oturumsuz; grubun şalteri açıkken): `via_key = 1`, gönderen
  bilinmez, HER ZAMAN pending.
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from .. import errors
from ..errors import CodedHTTPException
from ..auth_deps import AuthSession, optional_session
from ..config import Group, Settings, get_settings
from ..db import connect
from ..deps import get_db, require_group, session_is_group_admin
from ..schemas import IngestMatch
from ..services import admin as admin_svc
from ..services import audit, submissions

router = APIRouter()


def _sender(session: Optional[AuthSession], group: Group,
            settings: Settings) -> Optional[submissions.Sender]:
    if session is None:
        return None
    conn = connect(settings.control_db_path)  # oturum var → control.db var
    try:
        blocked = admin_svc.has_submit_block(conn, session.account_id)
    finally:
        conn.close()
    if blocked:
        raise CodedHTTPException(403, submissions.SUBMIT_BLOCKED, errors.SUBMIT_BANNED)
    return submissions.Sender(
        account_id=session.account_id,
        puuids=session.puuids,
        is_admin=session_is_group_admin(session, group, settings),
    )


@router.post("/ingest/match")
async def post_ingest_match(
    body: IngestMatch,
    request: Request,
    group: Group = Depends(require_group),
    session: Optional[AuthSession] = Depends(optional_session),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    # Ham gövde ingest_events'e AYNEN yazılır (db_schema ilke 1).
    raw_payload = (await request.body()).decode("utf-8")
    sender = _sender(session, group, settings)
    result = submissions.submit(conn, body, raw_payload, settings=settings, sender=sender)
    actor = session.account_id if session is not None else None
    for action, target, detail in result.events:
        audit.record(settings, action, actor_id=actor, group=group.public_name,
                     target=target, detail=detail)
    return JSONResponse(status_code=200 if result.duplicate else 201, content=result.body())
