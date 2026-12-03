"""Sistem yönetimi uçları `/sys/*` (auth_contract §5.2, GÖREV 39 dilim A).

Yalnız `is_sysadmin` hesap (aksi 403; oturumsuz 401). `X-API-Key` İSTEMEZ.
Grup DB'leri yalnız OKUNUR (davet koşulu, oyuncu listeleri); yazılan tek dosya
control.db'dir. Hesap e-postası yalnız bu uçlarda ve `/auth/me`'de döner.
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from ..auth_deps import AuthSession, get_control_db, get_mailer, require_sysadmin
from ..config import Group, Settings, get_settings
from ..schemas import BulkInviteIn, InviteCreateIn
from ..services import accounts, membership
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
    return out


@router.delete("/sys/invites/{invite_id}", status_code=204)
def sys_revoke_invite(invite_id: int,
                      conn: sqlite3.Connection = Depends(get_control_db)) -> None:
    """İptal. Var olan davette idempotenttir (kullanılmış/iptal edilmiş davet
    değişmez, yine 204); olmayan id 404."""
    with conn:
        exists = conn.execute("SELECT 1 FROM invites WHERE id = ?", (invite_id,)).fetchone()
        if exists is None:
            raise HTTPException(status_code=404, detail="Davet bulunamadı.")
        conn.execute(
            "UPDATE invites SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL"
            " AND used_at IS NULL",
            (accounts.now_db(), invite_id),
        )


@router.post("/sys/accounts/{profile_id}/reset-link")
def sys_reset_link(profile_id: int,
                   conn: sqlite3.Connection = Depends(get_control_db),
                   settings: Settings = Depends(get_settings)) -> dict:
    """Elle şifre sıfırlama bağlantısı (§5.1 "E-posta doğrulaması YOKTUR")."""
    exists = conn.execute("SELECT 1 FROM accounts WHERE id = ?", (profile_id,)).fetchone()
    if exists is None:
        raise HTTPException(status_code=404, detail="Hesap bulunamadı.")
    with conn:
        token, expires = accounts.create_reset(conn, profile_id)
    return {"url": accounts.reset_url(settings, token), "expires_at": accounts.api_time(expires)}
