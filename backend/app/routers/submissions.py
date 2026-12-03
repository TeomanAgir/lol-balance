"""Gönderim uçları (admin_contract §4.4/§4.6, GÖREV 41).

- `GET /submissions/{id}`: pending → grubun her üyesi; rejected → yalnız admin
  (diğerlerine 404); approved → {state, match_id}. `senders` yalnız adminlere
  dolar (diğerlerinde null).
- `/admin/submissions*`: grup admini (`require_group_admin`).
Grup DB'sinde yalnız `submissions`/`submission_senders` okunur/yazılır; onay
`services/submissions.approve` (TEK işleme yolu).
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from ..auth_deps import AuthSession, optional_session
from ..config import Group, Settings, get_settings
from ..deps import AdminContext, get_db, require_group, require_group_admin, session_is_group_admin
from ..schemas import PositionsUpdate
from ..services import accounts, audit, submissions

router = APIRouter()


def _detail(conn: sqlite3.Connection, settings: Settings, sub: sqlite3.Row,
            is_admin: bool) -> dict:
    out = submissions.render(sub, conn)
    out["senders"] = submissions.senders(conn, settings, sub) if is_admin else None
    return out


@router.get("/submissions/{submission_id}")
def get_submission(
    submission_id: int,
    group: Group = Depends(require_group),
    session: Optional[AuthSession] = Depends(optional_session),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    sub = submissions.get(conn, submission_id)
    is_admin = session_is_group_admin(session, group, settings)
    if sub["state"] == "approved":
        return {"state": "approved", "match_id": sub["match_id"]}
    if sub["state"] == "rejected" and not is_admin:
        raise HTTPException(status_code=404, detail=submissions.NOT_FOUND)
    return _detail(conn, settings, sub, is_admin)


@router.get("/admin/submissions")
def list_submissions(
    state: str = Query(default="pending"),
    _admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[dict]:
    """played_at azalan (eşitlikte gönderim id azalan)."""
    if state not in ("pending", "rejected"):
        raise HTTPException(status_code=422,
                            detail=f"Geçersiz durum: {state!r}. Geçerli: pending, rejected.")
    return [
        {
            "submission_id": sub["id"],
            "state": sub["state"],
            "played_at": sub["played_at"],
            "created_at": accounts.api_time(sub["created_at"]),
            "decided_at": accounts.api_time(sub["decided_at"]),
            "via_key": bool(sub["via_key"]),
            "auto_approved": bool(sub["auto_approved"]),
            "senders": submissions.senders(conn, settings, sub),
            "new_players": submissions.new_players(sub),
            "preview": submissions.render(sub, conn),
        }
        for sub in submissions.list_by_state(conn, state)
    ]


def _conflict(exc: submissions.Conflict) -> HTTPException:
    return HTTPException(status_code=409, detail=exc.detail)


@router.put("/admin/submissions/{submission_id}/positions")
def put_submission_positions(
    submission_id: int,
    body: PositionsUpdate,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Gövde `PUT /matches/{id}/positions` ile AYNI; anahtar katılımcının mevcut
    oyuncu id'si ya da puuid'i. Yalnız pending/rejected; yeni önizlemeyi döner."""
    try:
        sub = submissions.update_positions(conn, settings, submission_id, body.positions)
    except submissions.Conflict as exc:
        raise _conflict(exc)
    audit.record(settings, "submission.positions", actor_id=admin.actor_id,
                 group=admin.group_name, target=f"submission:{submission_id}",
                 detail={"positions": body.positions})
    return _detail(conn, settings, sub, True)


@router.post("/admin/submissions/{submission_id}/approve")
def approve_submission(
    submission_id: int,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    try:
        match_id = submissions.approve(conn, settings, submission_id)
    except submissions.Conflict as exc:
        raise _conflict(exc)
    audit.record(settings, "submission.approve", actor_id=admin.actor_id,
                 group=admin.group_name, target=f"submission:{submission_id}",
                 detail={"match_id": match_id})
    return {"match_id": match_id, "status": "approved"}


@router.post("/admin/submissions/{submission_id}/reject", status_code=204)
def reject_submission(
    submission_id: int,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    try:
        submissions.reject(conn, submission_id)
    except submissions.Conflict as exc:
        raise _conflict(exc)
    audit.record(settings, "submission.reject", actor_id=admin.actor_id,
                 group=admin.group_name, target=f"submission:{submission_id}")
    return Response(status_code=204)
