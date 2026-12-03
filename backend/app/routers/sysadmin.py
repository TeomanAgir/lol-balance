"""Sistem yönetimi uçları `/sys/*` (auth_contract §5.2, GÖREV 39 dilim A;
admin_contract §6/§7, GÖREV 41 — süper yönetici paneli).

Yalnız `is_sysadmin` hesap (aksi 403; oturumsuz 401). `X-API-Key` İSTEMEZ.
Grup DB'leri yalnız OKUNUR (davet koşulu, oyuncu listeleri, sayımlar); yazılan
tek dosya control.db'dir. Hesap e-postası yalnız bu uçlarda ve `/auth/me`'de
döner. Yazan her uç denetim günlüğüne (services/audit) satır düşer.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from ..auth_deps import AuthSession, get_control_db, get_mailer, require_sysadmin
from ..config import Group, Settings, get_settings
from ..db import connect
from ..schemas import (
    BanCreateIn,
    BanRequestAcceptIn,
    BulkInviteIn,
    GroupSettingsIn,
    InviteCreateIn,
)
from ..services import accounts, audit, membership
from ..services import admin as admin_svc
from .admin import validate_ban_kind, validate_reason
from ..services.mailer import Mailer, invite_message, safe_send

router = APIRouter(dependencies=[Depends(require_sysadmin)])

GROUP_NOT_FOUND = "Grup bulunamadı."


def _group_or_404(settings: Settings, name: str) -> Group:
    group = settings.group_by_name(name)
    if group is None:
        raise HTTPException(status_code=404, detail=GROUP_NOT_FOUND)
    return group


def _player_states(conn: sqlite3.Connection, group: Group):
    """Grubun oyuncuları + her birinin bağlı hesabı (varsa)."""
    players = membership.group_players(group)
    linked = accounts.accounts_by_puuid(conn, [p.puuid for p in players if p.puuid])
    return players, linked


@router.get("/sys/groups")
def sys_groups(conn: sqlite3.Connection = Depends(get_control_db),
               settings: Settings = Depends(get_settings)) -> list[dict]:
    out = []
    for group in settings.groups:
        players, linked = _player_states(conn, group)
        out.append({
            "name": group.public_name,
            "label": group.display_label,
            "players": len(players),
            "eligible": sum(
                1 for p in players
                if membership.ineligible_reason(p, p.puuid in linked) is None
            ),
            "registered": sum(1 for p in players if p.puuid and p.puuid in linked),
        })
    return out


@router.get("/sys/groups/{name}/players")
def sys_group_players(name: str,
                      conn: sqlite3.Connection = Depends(get_control_db),
                      settings: Settings = Depends(get_settings)) -> list[dict]:
    group = _group_or_404(settings, name)
    players, linked = _player_states(conn, group)
    out = []
    for p in players:
        acct = linked.get(p.puuid) if p.puuid else None
        reason = membership.ineligible_reason(p, acct is not None)
        invite = accounts.active_invite_for_puuid(conn, p.puuid) if p.puuid else None
        out.append({
            "player_id": p.player_id,
            "display_name": p.display_name,
            "riot_id": p.riot_id,
            "matches_played": p.matches_played,
            "eligible": reason is None,
            "ineligible_reason": reason,
            "account": (
                {"profile_id": acct["account_id"], "email": acct["email"]}
                if acct is not None else None
            ),
            "invite": (
                {
                    "id": invite["id"],
                    "email": invite["email"],
                    "created_at": accounts.api_time(invite["created_at"]),
                    "expires_at": accounts.api_time(invite["expires_at"]),
                }
                if invite is not None else None
            ),
        })
    return out


@router.post("/sys/invites", status_code=201)
def sys_create_invite(
    body: InviteCreateIn,
    session: AuthSession = Depends(require_sysadmin),
    conn: sqlite3.Connection = Depends(get_control_db),
    settings: Settings = Depends(get_settings),
    mailer: Optional[Mailer] = Depends(get_mailer),
) -> dict:
    group = _group_or_404(settings, body.group)
    email = None
    if body.email is not None and body.email.strip():
        email = accounts.normalize_email(body.email)
        if email is None:
            raise HTTPException(status_code=422, detail="Geçerli bir e-posta adresi gerekli.")
    player = membership.group_player(group, body.player_id)
    if player is None:
        raise HTTPException(status_code=404, detail="Oyuncu bulunamadı.")
    linked = bool(player.puuid) and bool(accounts.accounts_by_puuid(conn, [player.puuid]))
    reason = membership.ineligible_reason(player, linked)
    if reason is not None:
        raise HTTPException(status_code=422, detail=reason)
    with conn:
        invite_id, token, expires = accounts.create_invite(
            conn, puuid=player.puuid, group_name=group.public_name,
            display_name=player.display_name, riot_id=player.riot_id, email=email,
            created_by=session.account_id,
        )
    url = accounts.invite_url(settings, token)
    # Günlüğe e-posta YAZILMAZ (admin_contract §8): yalnız kilitli olup olmadığı.
    audit.record(settings, "invite.create", actor_id=session.account_id,
                 group=group.public_name, target=f"player:{player.player_id}",
                 detail={"invite_id": invite_id, "email_locked": email is not None})
    email_sent = False
    if email is not None and mailer is not None:
        # §5.2: e-posta hatası isteği BAŞARISIZ YAPMAZ; bağlantı her durumda döner.
        # `email_sent` gönderimin sonucu olduğu için bu gönderim senkron yapılır
        # (zaman aşımı SMTP_TIMEOUT_S). Ad, davet satırına yazılan ANLIK
        # GÖRÜNTÜNÜN aynısıdır (§5.1).
        subject, text = invite_message(url, player.display_name, group.display_label)
        email_sent = safe_send(mailer, email, subject, text)
    return {
        "id": invite_id,
        "url": url,
        "expires_at": accounts.api_time(expires),
        "email_sent": email_sent,
    }


@router.post("/sys/invites/bulk", status_code=201)
def sys_bulk_invites(
    body: BulkInviteIn,
    session: AuthSession = Depends(require_sysadmin),
    conn: sqlite3.Connection = Depends(get_control_db),
    settings: Settings = Depends(get_settings),
) -> list[dict]:
    """Uygun + kayıtsız + etkin daveti olmayan HERKES için davet (tek transaction)."""
    group = _group_or_404(settings, body.group)
    players, linked = _player_states(conn, group)
    out = []
    with conn:
        for p in players:
            if membership.ineligible_reason(p, p.puuid in linked if p.puuid else False):
                continue
            if accounts.active_invite_for_puuid(conn, p.puuid) is not None:
                continue
            invite_id, token, expires = accounts.create_invite(
                conn, puuid=p.puuid, group_name=group.public_name,
                display_name=p.display_name, riot_id=p.riot_id, email=None,
                created_by=session.account_id,
            )
            out.append({
                "player_id": p.player_id,
                "display_name": p.display_name,
                "id": invite_id,
                "url": accounts.invite_url(settings, token),
                "expires_at": accounts.api_time(expires),
            })
    audit.record(settings, "invite.bulk", actor_id=session.account_id,
                 group=group.public_name,
                 detail={"count": len(out), "invite_ids": [i["id"] for i in out]})
    return out


@router.delete("/sys/invites/{invite_id}", status_code=204)
def sys_revoke_invite(invite_id: int,
                      session: AuthSession = Depends(require_sysadmin),
                      conn: sqlite3.Connection = Depends(get_control_db),
                      settings: Settings = Depends(get_settings)) -> None:
    """İptal. Var olan davette idempotenttir (kullanılmış/iptal edilmiş davet
    değişmez, yine 204); olmayan id 404. Günlüğe yalnız gerçekten iptal
    edildiyse düşer."""
    with conn:
        row = conn.execute("SELECT group_name FROM invites WHERE id = ?",
                           (invite_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Davet bulunamadı.")
        changed = conn.execute(
            "UPDATE invites SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL"
            " AND used_at IS NULL",
            (accounts.now_db(), invite_id),
        ).rowcount
    if changed:
        audit.record(settings, "invite.revoke", actor_id=session.account_id,
                     group=row["group_name"], target=f"invite:{invite_id}")


@router.post("/sys/accounts/{profile_id}/reset-link")
def sys_reset_link(profile_id: int,
                   session: AuthSession = Depends(require_sysadmin),
                   conn: sqlite3.Connection = Depends(get_control_db),
                   settings: Settings = Depends(get_settings)) -> dict:
    """Elle şifre sıfırlama bağlantısı (§5.1 "E-posta doğrulaması YOKTUR")."""
    _account_or_404(conn, profile_id)
    with conn:
        token, expires = accounts.create_reset(conn, profile_id)
    audit.record(settings, "account.reset_link", actor_id=session.account_id,
                 target=f"account:{profile_id}")
    return {"url": accounts.reset_url(settings, token), "expires_at": accounts.api_time(expires)}


# ── GÖREV 41: süper yönetici paneli (admin_contract §6/§7) ────────────────

ACCOUNT_NOT_FOUND = "Hesap bulunamadı."
BAN_REQUEST_STATUSES = ("open", "accepted", "dismissed")
AUDIT_DEFAULT_LIMIT = 20
AUDIT_MAX_LIMIT = 100


class _Conflict(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _account_or_404(conn: sqlite3.Connection, profile_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT id, is_sysadmin FROM accounts WHERE id = ?",
                       (profile_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=ACCOUNT_NOT_FOUND)
    return row


def _group_stats(group: Group, linked: set[str]) -> dict:
    """Grubun sayımları (salt-okur). `pending`/`rejected` gönderim tablosundan
    (migration 0008) gelir."""
    gconn = connect(group.db_path)
    try:
        players = gconn.execute("SELECT COUNT(*) FROM players").fetchone()[0]
        registered = sum(1 for (puuid,) in gconn.execute(
            "SELECT puuid FROM players WHERE puuid IS NOT NULL") if puuid in linked)
        by_status = dict(gconn.execute(
            "SELECT status, COUNT(*) FROM matches GROUP BY status").fetchall())
        by_state = dict(gconn.execute(
            "SELECT state, COUNT(*) FROM submissions GROUP BY state").fetchall())
        # Herhangi bir durumdaki en yeni maç (grubun son etkinliği).
        last = gconn.execute("SELECT MAX(played_at) FROM matches").fetchone()[0]
    finally:
        gconn.close()
    return {
        "players": players,
        "registered": registered,
        "matches": {k: by_status.get(k, 0) for k in ("valid", "void", "roulette")},
        "pending": by_state.get("pending", 0),
        "rejected": by_state.get("rejected", 0),
        "last_match_at": last,
    }


@router.get("/sys/overview")
def sys_overview(conn: sqlite3.Connection = Depends(get_control_db),
                 settings: Settings = Depends(get_settings)) -> dict:
    linked = {r["puuid"] for r in conn.execute("SELECT puuid FROM account_links")}
    group_settings = admin_svc.group_settings(conn)
    groups = []
    for group in settings.groups:
        name = group.public_name
        admin_ids = admin_svc.group_admin_ids(conn, name)
        names = admin_svc.display_names(settings, conn, admin_ids, prefer_group=name)
        groups.append({
            "name": name,
            "label": group.display_label,
            **_group_stats(group, linked),
            "key_ingest_open":
                group_settings.get((name, admin_svc.KEY_INGEST_OPEN), "1") != "0",
            "admins": [{"profile_id": i, "display_name": names.get(i)} for i in admin_ids],
        })

    def count(sql: str) -> int:
        return conn.execute(sql).fetchone()[0]

    return {
        "groups": groups,
        "totals": {
            "accounts": count("SELECT COUNT(*) FROM accounts"),
            "active_bans": count("SELECT COUNT(*) FROM bans WHERE lifted_at IS NULL"),
            "open_ban_requests": count(
                "SELECT COUNT(*) FROM ban_requests WHERE status = 'open'"),
        },
    }


@router.get("/sys/accounts")
def sys_accounts(conn: sqlite3.Connection = Depends(get_control_db),
                 settings: Settings = Depends(get_settings)) -> list[dict]:
    """Bütün hesaplar (id artan). Grup DB'leri grup başına TEK sorguyla okunur."""
    accts = conn.execute(
        "SELECT id, email, is_sysadmin, created_at, last_login_at FROM accounts ORDER BY id"
    ).fetchall()
    links: dict[int, list[str]] = {}
    owner: dict[str, int] = {}
    for r in conn.execute("SELECT account_id, puuid FROM account_links ORDER BY id"):
        links.setdefault(r["account_id"], []).append(r["puuid"])
        owner[r["puuid"]] = r["account_id"]
    riot = membership.riot_ids(settings, list(owner))
    # (grup adı, hesap) → oyuncu satırları (id sırasıyla)
    players: dict[tuple[str, int], list[sqlite3.Row]] = {}
    for group in settings.groups:
        for row in membership.players_by_puuids(group, list(owner)):
            players.setdefault((group.public_name, owner[row["puuid"]]), []).append(row)
    admins: set[tuple[str, int]] = {
        (r["group_name"], r["account_id"])
        for r in conn.execute("SELECT group_name, account_id FROM group_admins")}
    bans: dict[int, list[dict]] = {}
    for r in conn.execute("SELECT id, account_id, kind, reason, created_at FROM bans"
                          " WHERE lifted_at IS NULL ORDER BY id"):
        bans.setdefault(r["account_id"], []).append({
            "id": r["id"], "kind": r["kind"], "reason": r["reason"],
            "created_at": accounts.api_time(r["created_at"])})
    live: dict[tuple[int, str], int] = {
        (r["account_id"], r["kind"]): r["n"] for r in conn.execute(
            "SELECT s.account_id, s.kind, COUNT(*) AS n FROM sessions s"
            f" WHERE {accounts.LIVE_SESSION_SQL} GROUP BY s.account_id, s.kind",
            accounts.live_session_params())}

    out = []
    for a in accts:
        aid, is_sys = a["id"], bool(a["is_sysadmin"])
        groups = []
        for group in settings.groups:
            name = group.public_name
            is_admin = is_sys or (name, aid) in admins
            rows = players.get((name, aid), [])
            for row in rows:
                groups.append({"name": name, "label": group.display_label,
                               "player_id": row["id"], "display_name": row["display_name"],
                               "is_admin": is_admin})
            if not rows and is_sys:
                # /auth/me ile aynı kural: süper yönetici her grubun üyesidir.
                groups.append({"name": name, "label": group.display_label,
                               "player_id": None, "display_name": None, "is_admin": True})
        out.append({
            "profile_id": aid,
            "email": a["email"],
            "is_sysadmin": is_sys,
            "created_at": accounts.api_time(a["created_at"]),
            "last_login_at": accounts.api_time(a["last_login_at"]),
            "links": [{"puuid": p, "riot_id": riot.get(p)} for p in links.get(aid, [])],
            "groups": groups,
            "bans": bans.get(aid, []),
            "active_sessions": {"web": live.get((aid, "web"), 0),
                                "device": live.get((aid, "device"), 0)},
        })
    return out


@router.put("/sys/groups/{name}/admins/{profile_id}", status_code=204)
def sys_grant_group_admin(name: str, profile_id: int,
                          session: AuthSession = Depends(require_sysadmin),
                          conn: sqlite3.Connection = Depends(get_control_db),
                          settings: Settings = Depends(get_settings)) -> None:
    """Bir hesap yalnız ÜYESİ olduğu grubun admini yapılabilir (422).
    İdempotent: zaten adminse 204 (günlüğe yalnız gerçek değişiklik düşer)."""
    group = _group_or_404(settings, name)
    acct = _account_or_404(conn, profile_id)
    if not acct["is_sysadmin"] and not admin_svc.is_registered_member(conn, group, acct["id"]):
        raise HTTPException(status_code=422, detail="Hesap bu grubun üyesi değil.")
    with conn:
        changed = conn.execute(
            "INSERT OR IGNORE INTO group_admins (group_name, account_id, granted_by, created_at)"
            " VALUES (?, ?, ?, ?)",
            (group.public_name, acct["id"], session.account_id, accounts.now_db()),
        ).rowcount
    if changed:
        audit.record(settings, "group.admin_grant", actor_id=session.account_id,
                     group=group.public_name, target=f"account:{acct['id']}")


@router.delete("/sys/groups/{name}/admins/{profile_id}", status_code=204)
def sys_revoke_group_admin(name: str, profile_id: int,
                           session: AuthSession = Depends(require_sysadmin),
                           conn: sqlite3.Connection = Depends(get_control_db),
                           settings: Settings = Depends(get_settings)) -> None:
    """İdempotent: admin değilse de 204."""
    group = _group_or_404(settings, name)
    acct = _account_or_404(conn, profile_id)
    with conn:
        changed = conn.execute(
            "DELETE FROM group_admins WHERE group_name = ? AND account_id = ?",
            (group.public_name, acct["id"]),
        ).rowcount
    if changed:
        audit.record(settings, "group.admin_revoke", actor_id=session.account_id,
                     group=group.public_name, target=f"account:{acct['id']}")


@router.put("/sys/groups/{name}/settings", status_code=204)
def sys_group_settings(name: str, body: GroupSettingsIn,
                       session: AuthSession = Depends(require_sysadmin),
                       conn: sqlite3.Connection = Depends(get_control_db),
                       settings: Settings = Depends(get_settings)) -> None:
    group = _group_or_404(settings, name)
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(status_code=422, detail="En az bir ayar verilmelidir.")
    with conn:
        if "key_ingest_open" in changes:
            admin_svc.set_group_setting(conn, group.public_name, admin_svc.KEY_INGEST_OPEN,
                                        "1" if changes["key_ingest_open"] else "0")
    audit.record(settings, "group.settings", actor_id=session.account_id,
                 group=group.public_name, detail=changes)


# ── Engeller ───────────────────────────────────────────────────────────────

@router.get("/sys/bans")
def sys_list_bans(active: Optional[bool] = Query(default=None),
                  conn: sqlite3.Connection = Depends(get_control_db),
                  settings: Settings = Depends(get_settings)) -> list[dict]:
    """`active=1` yalnız etkin, `active=0` yalnız kaldırılmış; parametresiz
    hepsi. Yeniden eskiye (id azalan)."""
    where = "" if active is None else (
        " WHERE b.lifted_at IS NULL" if active else " WHERE b.lifted_at IS NOT NULL")
    rows = conn.execute(
        "SELECT b.id, b.account_id, a.email, b.kind, b.reason, b.created_at, b.lifted_at"
        f" FROM bans b JOIN accounts a ON a.id = b.account_id{where} ORDER BY b.id DESC"
    ).fetchall()
    names = admin_svc.display_names(settings, conn, (r["account_id"] for r in rows))
    return [
        {
            "id": r["id"],
            "profile_id": r["account_id"],
            "display_name": names.get(r["account_id"]),
            "email": r["email"],
            "kind": r["kind"],
            "reason": r["reason"],
            "created_at": accounts.api_time(r["created_at"]),
            "lifted_at": accounts.api_time(r["lifted_at"]),
        }
        for r in rows
    ]


def _create_ban(conn: sqlite3.Connection, account_id: int, kind: str, reason: str,
                created_by: int) -> int:
    """Süper yönetici engellenemez (422); aynı türde etkin engel varken 409.
    Çağıran bir yazma transaction'ı İÇİNDE çağırır (denetim + ekleme atomik)."""
    acct = conn.execute("SELECT is_sysadmin FROM accounts WHERE id = ?",
                        (account_id,)).fetchone()
    if acct is None:
        raise HTTPException(status_code=404, detail=ACCOUNT_NOT_FOUND)
    if acct["is_sysadmin"]:
        raise HTTPException(status_code=422, detail="Süper yönetici engellenemez.")
    if admin_svc.active_ban(conn, account_id, kind) is not None:
        raise _Conflict("Bu hesabın bu türde etkin bir engeli zaten var.")
    return admin_svc.insert_ban(conn, account_id, kind, reason, created_by)


@router.post("/sys/bans", status_code=201)
def sys_create_ban(body: BanCreateIn,
                   session: AuthSession = Depends(require_sysadmin),
                   conn: sqlite3.Connection = Depends(get_control_db),
                   settings: Settings = Depends(get_settings)) -> dict:
    kind = validate_ban_kind(body.kind)
    reason = validate_reason(body.reason)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            ban_id = _create_ban(conn, body.profile_id, kind, reason, session.account_id)
    except _Conflict as exc:
        raise HTTPException(status_code=409, detail=exc.detail)
    audit.record(settings, "ban.create", actor_id=session.account_id,
                 target=f"account:{body.profile_id}",
                 detail={"ban_id": ban_id, "kind": kind, "reason": reason})
    return {"id": ban_id}


@router.delete("/sys/bans/{ban_id}", status_code=204)
def sys_lift_ban(ban_id: int,
                 session: AuthSession = Depends(require_sysadmin),
                 conn: sqlite3.Connection = Depends(get_control_db),
                 settings: Settings = Depends(get_settings)) -> None:
    """Engeli kaldırır. Bilinmeyen id 404; zaten kaldırılmışsa idempotent 204
    (günlüğe yalnız gerçek kaldırma düşer). `access` engeli kalkınca hesabın
    süresi dolmamış oturumları yeniden geçerlidir."""
    with conn:
        row = conn.execute("SELECT account_id, kind FROM bans WHERE id = ?",
                           (ban_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Engel bulunamadı.")
        changed = conn.execute(
            "UPDATE bans SET lifted_at = ?, lifted_by = ? WHERE id = ? AND lifted_at IS NULL",
            (accounts.now_db(), session.account_id, ban_id),
        ).rowcount
    if changed:
        audit.record(settings, "ban.lift", actor_id=session.account_id,
                     target=f"account:{row['account_id']}",
                     detail={"ban_id": ban_id, "kind": row["kind"]})


# ── Engelleme başvuruları ──────────────────────────────────────────────────

@router.get("/sys/ban-requests")
def sys_list_ban_requests(status: Optional[str] = Query(default=None, max_length=16),
                          conn: sqlite3.Connection = Depends(get_control_db),
                          settings: Settings = Depends(get_settings)) -> list[dict]:
    """`status` verilirse yalnız o durumdakiler; parametresiz hepsi. Yeniden
    eskiye (id azalan). Adlar başvurunun grubundaki oyuncu adıdır (yoksa
    profil adı)."""
    if status is not None and status not in BAN_REQUEST_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=f"Geçersiz durum: {status!r}. Geçerli: {', '.join(BAN_REQUEST_STATUSES)}.")
    rows = conn.execute(
        "SELECT r.id, r.group_name, r.account_id, a.email, r.requested_by, r.kind, r.reason,"
        " r.status, r.created_at, r.decided_at FROM ban_requests r"
        " JOIN accounts a ON a.id = r.account_id"
        + ("" if status is None else " WHERE r.status = ?") + " ORDER BY r.id DESC",
        () if status is None else (status,),
    ).fetchall()
    names: dict[str, dict[int, Optional[str]]] = {}
    for group_name in {r["group_name"] for r in rows}:
        ids = [i for r in rows if r["group_name"] == group_name
               for i in (r["account_id"], r["requested_by"])]
        names[group_name] = admin_svc.display_names(settings, conn, ids,
                                                    prefer_group=group_name)
    out = []
    for r in rows:
        g = names[r["group_name"]]
        out.append({
            "id": r["id"],
            "group": r["group_name"],
            "kind": r["kind"],
            "reason": r["reason"],
            "status": r["status"],
            "created_at": accounts.api_time(r["created_at"]),
            # GÖREV 41 dilim C: sonuçlanma anı (açık başvuruda null).
            "decided_at": accounts.api_time(r["decided_at"]),
            "target": {"profile_id": r["account_id"], "display_name": g.get(r["account_id"]),
                       "email": r["email"]},
            "requested_by": (
                None if r["requested_by"] is None
                else {"profile_id": r["requested_by"],
                      "display_name": g.get(r["requested_by"])}),
        })
    return out


def _open_request_or_error(conn: sqlite3.Connection, request_id: int) -> sqlite3.Row:
    req = conn.execute("SELECT * FROM ban_requests WHERE id = ?", (request_id,)).fetchone()
    if req is None:
        raise HTTPException(status_code=404, detail="Başvuru bulunamadı.")
    if req["status"] != "open":
        raise _Conflict(f"Başvuru zaten sonuçlanmış (durum: {req['status']}).")
    return req


@router.post("/sys/ban-requests/{request_id}/accept", status_code=201)
def sys_accept_ban_request(request_id: int,
                           body: Optional[BanRequestAcceptIn] = None,
                           session: AuthSession = Depends(require_sysadmin),
                           conn: sqlite3.Connection = Depends(get_control_db),
                           settings: Settings = Depends(get_settings)) -> dict:
    """Başvuruyu kabul eder → engel oluşur (tür verilmezse başvurudaki tür;
    gerekçe başvurununki). Engelin ön koşulları `POST /sys/bans`'inkiyle aynı
    (süper yönetici 422, aynı türde etkin engel 409 — başvuru o zaman açık
    kalır). Sonuçlanmış başvuru 409."""
    kind_override = (validate_ban_kind(body.kind)
                     if body is not None and body.kind is not None else None)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            req = _open_request_or_error(conn, request_id)
            kind = kind_override or req["kind"]
            ban_id = _create_ban(conn, req["account_id"], kind, req["reason"],
                                 session.account_id)
            conn.execute(
                "UPDATE ban_requests SET status = 'accepted', decided_at = ?, decided_by = ?,"
                " ban_id = ? WHERE id = ?",
                (accounts.now_db(), session.account_id, ban_id, request_id),
            )
    except _Conflict as exc:
        raise HTTPException(status_code=409, detail=exc.detail)
    target = f"account:{req['account_id']}"
    audit.record(settings, "ban.create", actor_id=session.account_id, target=target,
                 detail={"ban_id": ban_id, "kind": kind, "reason": req["reason"],
                         "request_id": request_id})
    audit.record(settings, "ban_request.accept", actor_id=session.account_id,
                 group=req["group_name"], target=target,
                 detail={"request_id": request_id, "ban_id": ban_id, "kind": kind})
    return {"ban_id": ban_id}


@router.post("/sys/ban-requests/{request_id}/dismiss", status_code=204)
def sys_dismiss_ban_request(request_id: int,
                            session: AuthSession = Depends(require_sysadmin),
                            conn: sqlite3.Connection = Depends(get_control_db),
                            settings: Settings = Depends(get_settings)) -> None:
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            req = _open_request_or_error(conn, request_id)
            conn.execute(
                "UPDATE ban_requests SET status = 'dismissed', decided_at = ?, decided_by = ?"
                " WHERE id = ?",
                (accounts.now_db(), session.account_id, request_id),
            )
    except _Conflict as exc:
        raise HTTPException(status_code=409, detail=exc.detail)
    audit.record(settings, "ban_request.dismiss", actor_id=session.account_id,
                 group=req["group_name"], target=f"account:{req['account_id']}",
                 detail={"request_id": request_id})


# ── Denetim günlüğü ────────────────────────────────────────────────────────

@router.get("/sys/audit")
def sys_audit(group: Optional[str] = Query(default=None, max_length=64),
              action: Optional[str] = Query(default=None, max_length=64),
              limit: int = Query(default=AUDIT_DEFAULT_LIMIT, ge=1, le=AUDIT_MAX_LIMIT),
              before: Optional[int] = Query(default=None, ge=1),
              conn: sqlite3.Connection = Depends(get_control_db),
              settings: Settings = Depends(get_settings)) -> list[dict]:
    """Yeniden eskiye (id azalan). `group`/`action` tam eşleşme süzgecidir;
    `before` imleci bir satır id'sidir (o id'den KÜÇÜK satırlar → sonraki
    sayfa için son öğenin `id`'si verilir)."""
    conds, params = [], []
    if group is not None:
        conds.append("group_name = ?")
        params.append(group)
    if action is not None:
        conds.append("action = ?")
        params.append(action)
    if before is not None:
        conds.append("id < ?")
        params.append(before)
    where = (" WHERE " + " AND ".join(conds)) if conds else ""
    rows = conn.execute(
        "SELECT id, at, actor_id, group_name, action, target, detail_json FROM audit_log"
        f"{where} ORDER BY id DESC LIMIT ?",
        (*params, limit),
    ).fetchall()
    names = admin_svc.display_names(settings, conn, (r["actor_id"] for r in rows))
    out = []
    for r in rows:
        try:
            detail = json.loads(r["detail_json"]) if r["detail_json"] is not None else None
        except ValueError:
            detail = None
        out.append({
            "id": r["id"],
            "at": accounts.api_time(r["at"]),
            "group": r["group_name"],
            "action": r["action"],
            "target": r["target"],
            "detail": detail,
            "actor": (None if r["actor_id"] is None
                      else {"profile_id": r["actor_id"],
                            "display_name": names.get(r["actor_id"])}),
        })
    return out
