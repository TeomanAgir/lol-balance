"""Grup admini uçları: `GET /admin/ping`, `POST /admin/replay` (api_contract §5),
`/admin/ban-requests` (admin_contract §6, GÖREV 41).

GÖREV 41 (admin_contract §3): yetki grup admini ROLÜNDEN gelir
(`deps.require_group_admin`: oturum + `X-Group` + üyelik + `group_admins`
satırı ya da süper yönetici); `X-Admin-Key` yok sayılır. `X-API-Key` bu
uçlarda tek başına geçmez (yalnız `deps.API_KEY_ROUTES`'taki dört collector
ucunda).

Grup admini hiçbir yanıtta e-posta GÖRMEZ.
"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Response

from ..auth_deps import get_control_db
from ..config import Settings, get_settings
from ..deps import AdminContext, get_db, require_group_admin
from ..schemas import BanRequestCreateIn, ReplayResponse
from ..services import accounts, audit
from ..services import admin as admin_svc
from ..services.ratings import replay
from ..services.role_ratings import replay_roles

router = APIRouter()


@router.get("/admin/ping", status_code=204)
def admin_ping(_admin: AdminContext = Depends(require_group_admin)) -> Response:
    """Rol doğrulama ucu: 204, YAN ETKİSİZ (DB'ye dokunmaz)."""
    return Response(status_code=204)


@router.post("/admin/replay")
def admin_replay(
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ReplayResponse:
    # api_contract §5: HER İKİ evren yeniden kurulur (ana + rol).
    count = replay(conn, settings.engine_version)
    role_count = replay_roles(conn, settings.engine_version)
    audit.record(settings, "admin.replay", actor_id=admin.actor_id, group=admin.group_name,
                 detail={"matches_replayed": count, "role_matches_replayed": role_count})
    return ReplayResponse(
        matches_replayed=count,
        role_matches_replayed=role_count,
        engine_version=settings.engine_version,
    )


# ── Engelleme başvurusu (admin_contract §6) ────────────────────────────────

def validate_ban_kind(kind: str) -> str:
    kind = kind.strip()
    if kind not in admin_svc.BAN_KINDS:
        raise HTTPException(
            status_code=422,
            detail=f"Geçersiz engel türü: {kind!r}. Geçerli türler: "
                   f"{', '.join(admin_svc.BAN_KINDS)}.",
        )
    return kind


def validate_reason(reason: str) -> str:
    reason = reason.strip()
    if not reason:
        raise HTTPException(status_code=422, detail="Gerekçe boş olamaz.")
    if len(reason) > admin_svc.REASON_MAX_LEN:
        raise HTTPException(
            status_code=422,
            detail=f"Gerekçe en çok {admin_svc.REASON_MAX_LEN} karakter olabilir.",
        )
    return reason


class _Conflict(Exception):
    pass


@router.post("/admin/ban-requests", status_code=201)
def create_ban_request(
    body: BanRequestCreateIn,
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_control_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Grup admini → süper yönetici engelleme başvurusu. Hedef o grubun KAYITLI
    üyesi olmalı (422); süper yönetici hedef olamaz (422); aynı hedef için o
    grupta açık başvuru varken 409."""
    kind = validate_ban_kind(body.kind)
    reason = validate_reason(body.reason)
    target = conn.execute("SELECT id, is_sysadmin FROM accounts WHERE id = ?",
                          (body.profile_id,)).fetchone()
    if target is None or not admin_svc.is_registered_member(conn, admin.group, target["id"]):
        raise HTTPException(status_code=422, detail="Hedef bu grubun kayıtlı üyesi değil.")
    if target["is_sysadmin"]:
        raise HTTPException(status_code=422, detail="Süper yönetici engellenemez.")
    try:
        with conn:
            # Denetim + ekleme tek yazma kilidi altında: eşzamanlı iki başvuru
            # "açık başvuru varken 409" kuralını yarışla aşamasın.
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute(
                "SELECT 1 FROM ban_requests WHERE group_name = ? AND account_id = ?"
                " AND status = 'open'",
                (admin.group_name, target["id"]),
            ).fetchone() is not None:
                raise _Conflict
            request_id = conn.execute(
                "INSERT INTO ban_requests (group_name, account_id, requested_by, kind, reason,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (admin.group_name, target["id"], admin.actor_id, kind, reason,
                 accounts.now_db()),
            ).lastrowid
    except _Conflict:
        raise HTTPException(status_code=409,
                            detail="Bu hesap için bu grupta açık bir başvuru zaten var.")
    audit.record(settings, "ban_request.create", actor_id=admin.actor_id,
                 group=admin.group_name, target=f"account:{target['id']}",
                 detail={"request_id": request_id, "kind": kind, "reason": reason})
    return {"id": request_id}


@router.get("/admin/ban-requests")
def list_ban_requests(
    admin: AdminContext = Depends(require_group_admin),
    conn: sqlite3.Connection = Depends(get_control_db),
    settings: Settings = Depends(get_settings),
) -> list[dict]:
    """Yalnız isteğin grubunun başvuruları, yeniden eskiye (id azalan).
    E-posta YOK; hedefin adı bu gruptaki oyuncu adıdır (yoksa profil adı)."""
    rows = conn.execute(
        "SELECT id, account_id, kind, reason, status, created_at, decided_at"
        " FROM ban_requests WHERE group_name = ? ORDER BY id DESC",
        (admin.group_name,),
    ).fetchall()
    names = admin_svc.display_names(settings, conn, (r["account_id"] for r in rows),
                                    prefer_group=admin.group_name)
    return [
        {
            "id": r["id"],
            "target": {"profile_id": r["account_id"],
                       "display_name": names.get(r["account_id"])},
            "kind": r["kind"],
            "reason": r["reason"],
            "status": r["status"],
            "created_at": accounts.api_time(r["created_at"]),
            "decided_at": accounts.api_time(r["decided_at"]),
        }
        for r in rows
    ]
