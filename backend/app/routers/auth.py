"""Hesap uçları `/auth/*` (auth_contract §5.1, GÖREV 39 dilim A).

Bu uçlar `X-API-Key` İSTEMEZ (main.py onları API anahtarı dependency'si
olmadan bağlar); kimlik oturumdan (çerez ya da Bearer) gelir. Yalnız
control.db'ye yazılır; grup DB'leri `membership` ile salt-okunur.

Bilgi sızdırmama (§3): yanlış giriş tek tip yanıt; sıfırlama isteği her zaman
204; geçersiz/süresi dolmuş/kullanılmış davet ve sıfırlama token'ları tek tip
404. E-posta yalnız sahibine `GET /auth/me`'de ve (davet bir e-postaya
kilitliyse) token sahibine `POST /auth/invite/preview`'de döner.

Hız sınırı (§3, GÖREV 40): her kimlik sınaması `auth_attempt` bağlam
yöneticisiyle sarılır — kontrol + yer ayırma atomik, başarısızlık
`attempt.fail()` ile işaretlenir, ayırma her çıkış yolunda bırakılır.
"""
from __future__ import annotations

import sqlite3
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response

from ..auth_deps import (
    AuthSession,
    auth_attempt,
    clear_session_cookie,
    device_scope_error,
    get_control_db,
    get_mailer,
    optional_session,
    require_session,
    set_session_cookie,
)
from .. import errors
from ..config import Settings, get_settings
from ..errors import CodedHTTPException
from ..deps import AttemptOutcome
from ..schemas import (
    AccountDeleteIn,
    DeviceLoginIn,
    DeviceLoginOut,
    InviteAcceptIn,
    InvitePreviewIn,
    LoginIn,
    PasswordChangeIn,
    ResetIn,
    ResetRequestIn,
)
from ..services import accounts, membership
from ..services import admin as admin_svc
from ..services.mailer import Mailer, reset_message, safe_send
from ..services.passwords import PasswordHashBusy, hash_password, verify_password

router = APIRouter()

LOGIN_FAILED = "E-posta veya şifre hatalı."
TOKEN_NOT_FOUND = "Bağlantı geçersiz, süresi dolmuş ya da daha önce kullanılmış."
EMAIL_TAKEN = "Bu e-postayla hesap var; giriş yapıp bağlantıyı tekrar aç."
WRONG_PASSWORD = "Şifre hatalı."
INVALID_EMAIL = "Geçerli bir e-posta adresi gerekli."
WEB_LABEL_MAX = 120


class _Gone(Exception):
    """Davet/sıfırlama yarışta tükendi ya da puuid bu arada bağlandı → 404."""


class _EmailTaken(Exception):
    pass


def _web_label(request: Request) -> Optional[str]:
    """Web oturumu etiketi: tarayıcı özeti (User-Agent'ın kırpılmış hâli)."""
    ua = (request.headers.get("user-agent") or "").strip()
    return ua[:WEB_LABEL_MAX] or None


def _authenticate(conn: sqlite3.Connection, email: str, password: str
                  ) -> Optional[sqlite3.Row]:
    """E-posta + şifre → hesap ya da None. Hesap yoksa da scrypt koşar."""
    row = conn.execute(
        "SELECT id, password_hash FROM accounts WHERE email = ?", (email.strip(),)
    ).fetchone()
    ok, needs_rehash = verify_password(password, row["password_hash"] if row else None)
    if row is None or not ok:
        return None
    if needs_rehash:
        # auth_contract §3: parametreler değiştiyse eski özet girişte yenilenir.
        # En-iyi-çaba (GÖREV 40 dilim 2): özet kuyruğu doluysa yükseltme
        # ATLANIR, giriş yine başarılıdır; eski özet bir sonraki girişte yenilenir.
        try:
            new_hash = hash_password(password)
        except PasswordHashBusy:
            return row
        with conn:
            conn.execute("UPDATE accounts SET password_hash = ? WHERE id = ?",
                         (new_hash, row["id"]))
    return row


def _reject_suspended(conn: sqlite3.Connection, account_id: int) -> None:
    """admin_contract §6 (`access` engeli): şifre DOĞRU girildikten SONRA 403.
    Yanlış şifre bugünkü 401'i alır (hesabın varlığı/engeli sızmaz). Kimlik
    doğru olduğu için bu 403 başarısız deneme SAYILMAZ (çağıran `attempt`
    bloğunun DIŞINDA çağırır); oturum oluşturulmaz, son giriş yazılmaz."""
    if admin_svc.has_access_ban(conn, account_id):
        raise CodedHTTPException(403, admin_svc.SUSPENDED, errors.ACCOUNT_SUSPENDED)


@router.post("/auth/login", status_code=204)
def login(body: LoginIn, request: Request, response: Response,
          conn: sqlite3.Connection = Depends(get_control_db)) -> None:
    with auth_attempt(request) as attempt:
        acct = _authenticate(conn, body.email, body.password)
        if acct is None:
            attempt.fail()
            raise HTTPException(status_code=401, detail=LOGIN_FAILED)
    _reject_suspended(conn, acct["id"])
    with conn:
        conn.execute("UPDATE accounts SET last_login_at = ? WHERE id = ?",
                     (accounts.now_db(), acct["id"]))
        token, _ = accounts.create_session(conn, acct["id"], "web", _web_label(request))
    set_session_cookie(response, token)


@router.post("/auth/logout", status_code=204)
def logout(response: Response,
           session: Optional[AuthSession] = Depends(optional_session),
           conn: sqlite3.Connection = Depends(get_control_db)) -> None:
    if session is not None:
        with conn:
            conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (accounts.now_db(), session.session_id),
            )
    clear_session_cookie(response)


@router.get("/auth/me")
def me(session: AuthSession = Depends(require_session),
       conn: sqlite3.Connection = Depends(get_control_db),
       settings: Settings = Depends(get_settings)) -> dict:
    acct = conn.execute("SELECT id, email, is_sysadmin FROM accounts WHERE id = ?",
                        (session.account_id,)).fetchone()
    puuids = accounts.linked_puuids(conn, session.account_id)
    riot = membership.riot_ids(settings, puuids)
    return {
        "profile_id": acct["id"],
        "email": acct["email"],
        "is_sysadmin": bool(acct["is_sysadmin"]),
        "links": [{"puuid": p, "riot_id": riot.get(p)} for p in puuids],
        # admin_contract §3: groups[].is_admin (süper yönetici için hep true).
        "groups": membership.account_groups(
            settings, puuids, bool(acct["is_sysadmin"]),
            admin_svc.admin_groups(conn, session.account_id)),
    }


def _invite_or_404(conn: sqlite3.Connection, token: str,
                   attempt: AttemptOutcome) -> sqlite3.Row:
    invite = accounts.find_valid_invite(conn, token)
    if invite is None:
        attempt.fail()
        raise HTTPException(status_code=404, detail=TOKEN_NOT_FOUND)
    return invite


@router.post("/auth/invite/preview")
def invite_preview(body: InvitePreviewIn, request: Request,
                   conn: sqlite3.Connection = Depends(get_control_db),
                   settings: Settings = Depends(get_settings)) -> dict:
    """Kayıt ekranının "Bu sen misin?" bilgisi. Token gövdededir (§5.1).

    ANLIK GÖRÜNTÜ (GÖREV 40 dilim 2): `display_name` ve `riot_id` davet
    satırından — davetin kesildiği andaki değerler; canlı grup verisi
    OKUNMAZ. Yalnız anlık görüntüsü olmayan eski davette (migration 0002
    öncesi, `riot_id` NULL) güncel `riot_id`'ye düşülür."""
    with auth_attempt(request) as attempt:
        invite = _invite_or_404(conn, body.token, attempt)
    group = settings.group_by_name(invite["group_name"])
    riot_id = invite["riot_id"]
    if riot_id is None and group is not None:
        rows = membership.players_by_puuids(group, [invite["puuid"]])
        riot_id = rows[0]["riot_id"] if rows else None
    return {
        "display_name": invite["display_name"],
        "riot_id": riot_id,
        "group_label": group.display_label if group is not None else invite["group_name"],
        "email": invite["email"],
    }


@router.post("/auth/invite/accept", status_code=201)
def invite_accept(
    body: InviteAcceptIn,
    request: Request,
    response: Response,
    session: Optional[AuthSession] = Depends(optional_session),
    conn: sqlite3.Connection = Depends(get_control_db),
):
    with auth_attempt(request) as attempt:
        return _invite_accept(body, request, response, session, conn, attempt)


def _invite_accept(body: InviteAcceptIn, request: Request, response: Response,
                   session: Optional[AuthSession], conn: sqlite3.Connection,
                   attempt: AttemptOutcome):
    invite = _invite_or_404(conn, body.token, attempt)

    if session is not None:
        # Oturum açıkken: puuid mevcut hesaba eklenir (ikinci Riot hesabı) → 204.
        own_email = conn.execute("SELECT email FROM accounts WHERE id = ?",
                                 (session.account_id,)).fetchone()["email"]
        if invite["email"] and not accounts.emails_equal(invite["email"], own_email):
            # Davet bir e-postaya kilitliyse başka hesap onu sahiplenemez.
            raise HTTPException(
                status_code=403,
                detail="Bu davet başka bir e-posta adresi için kesilmiş.",
            )
        try:
            with conn:
                if not accounts.claim_invite(conn, invite["id"]):
                    raise _Gone
                conn.execute("INSERT INTO account_links (account_id, puuid) VALUES (?, ?)",
                             (session.account_id, invite["puuid"]))
                conn.execute("UPDATE invites SET account_id = ? WHERE id = ?",
                             (session.account_id, invite["id"]))
        except (_Gone, sqlite3.IntegrityError):
            attempt.fail()
            raise HTTPException(status_code=404, detail=TOKEN_NOT_FOUND)
        response.status_code = 204
        return None

    if body.password is None:
        raise HTTPException(status_code=422, detail="Şema ihlali — password: şifre gerekli")
    # Davette e-posta varsa gövdedeki yok sayılır (kayıt o adrese kilitli).
    email = invite["email"] or accounts.normalize_email(body.email)
    if email is None:
        raise HTTPException(status_code=422, detail=INVALID_EMAIL)
    # Yavaş iş transaction DIŞINDA: kuyruk doluysa (PasswordHashBusy → 503)
    # davet tüketilmeden, hiçbir şey yazılmadan çıkılır.
    password_hash = hash_password(body.password)
    try:
        with conn:
            # Atomik (§5.1): davet kullanımı + hesap + bağ + oturum tek transaction.
            if not accounts.claim_invite(conn, invite["id"]):
                raise _Gone
            try:
                cur = conn.execute(
                    "INSERT INTO accounts (email, password_hash, last_login_at)"
                    " VALUES (?, ?, ?)",
                    (email, password_hash, accounts.now_db()),
                )
            except sqlite3.IntegrityError:
                raise _EmailTaken from None
            account_id = cur.lastrowid
            conn.execute("INSERT INTO account_links (account_id, puuid) VALUES (?, ?)",
                         (account_id, invite["puuid"]))
            conn.execute("UPDATE invites SET account_id = ? WHERE id = ?",
                         (account_id, invite["id"]))
            session_token, _ = accounts.create_session(conn, account_id, "web",
                                                       _web_label(request))
    except _EmailTaken:
        attempt.fail()
        raise HTTPException(status_code=409, detail=EMAIL_TAKEN)
    except (_Gone, sqlite3.IntegrityError):
        attempt.fail()
        raise HTTPException(status_code=404, detail=TOKEN_NOT_FOUND)
    created = Response(status_code=201)
    set_session_cookie(created, session_token)
    return created


@router.post("/auth/password/change", status_code=204)
def password_change(body: PasswordChangeIn, request: Request,
                    session: AuthSession = Depends(require_session),
                    conn: sqlite3.Connection = Depends(get_control_db)) -> None:
    with auth_attempt(request) as attempt:
        row = conn.execute("SELECT password_hash FROM accounts WHERE id = ?",
                           (session.account_id,)).fetchone()
        ok, _ = verify_password(body.current_password, row["password_hash"])
        if not ok:
            attempt.fail()
            raise HTTPException(status_code=403, detail="Mevcut şifre hatalı.")
    # Yeni özet yazımdan ÖNCE: kuyruk doluysa (503) hiçbir şey yazılmaz.
    new_hash = hash_password(body.new_password)
    with conn:
        conn.execute("UPDATE accounts SET password_hash = ? WHERE id = ?",
                     (new_hash, session.account_id))
        # §3 (Teoman, 2026-12-03): bekleyen sıfırlama bağlantıları AYNI
        # transaction'da geçersizleşir; diğer oturumlar iptal EDİLMEZ.
        accounts.invalidate_pending_resets(conn, session.account_id)


@router.post("/auth/password/reset-request", status_code=204)
def password_reset_request(
    body: ResetRequestIn,
    request: Request,
    background: BackgroundTasks,
    conn: sqlite3.Connection = Depends(get_control_db),
    settings: Settings = Depends(get_settings),
    mailer: Optional[Mailer] = Depends(get_mailer),
) -> None:
    """Adres kayıtlı olsun olmasın 204 (§3). Her istek hız sınırı sayacına
    yazılır ve aynı sabit gecikmeyi alır — yanıt süresi kaydı ele vermesin.
    Posta gönderimi yanıttan SONRA (arka planda) yapılır, isteği bloklamaz.

    Bekleme süresi (§3, Teoman 2026-12-03): hesabın son
    `accounts.RESET_REQUEST_COOLDOWN` içinde üretilmiş kullanılmamış kaydı
    varsa yenisi üretilmez, posta gönderilmez — yanıt, sayaç ve gecikme aynı."""
    with auth_attempt(request) as attempt:
        # Her çağrı sayaca yazılır (§3) — sonuç ne olursa olsun.
        attempt.fail()
        email = accounts.normalize_email(body.email)
        if email is not None and mailer is not None:
            acct = conn.execute("SELECT id, email FROM accounts WHERE email = ?",
                                (email,)).fetchone()
            if acct is not None:
                token = None
                with conn:
                    # Denetim + üretim tek yazma kilidi altında: eşzamanlı iki
                    # istek beklemeyi yarışla aşıp iki posta üretemesin.
                    conn.execute("BEGIN IMMEDIATE")
                    if not accounts.reset_recently_issued(conn, acct["id"]):
                        token, _ = accounts.create_reset(conn, acct["id"])
                if token is not None:
                    subject, text = reset_message(accounts.reset_url(settings, token))
                    background.add_task(safe_send, mailer, acct["email"], subject, text)


@router.post("/auth/password/reset", status_code=204)
def password_reset(body: ResetIn, request: Request,
                   conn: sqlite3.Connection = Depends(get_control_db)) -> None:
    with auth_attempt(request) as attempt:
        _password_reset(body, conn, attempt)


def _password_reset(body: ResetIn, conn: sqlite3.Connection,
                    attempt: AttemptOutcome) -> None:
    reset = accounts.find_valid_reset(conn, body.token)
    if reset is None:
        attempt.fail()
        raise HTTPException(status_code=404, detail=TOKEN_NOT_FOUND)
    # Özet transaction DIŞINDA ve ÖNCE: kuyruk doluysa (503) token tüketilmez.
    new_hash = hash_password(body.new_password)
    now = accounts.now_db()
    try:
        with conn:
            claimed = conn.execute(
                "UPDATE password_resets SET used_at = ?"
                " WHERE id = ? AND used_at IS NULL AND expires_at > ?",
                (now, reset["id"], now),
            ).rowcount
            if claimed != 1:
                raise _Gone
            conn.execute("UPDATE accounts SET password_hash = ? WHERE id = ?",
                         (new_hash, reset["account_id"]))
            # Hesabın diğer bekleyen sıfırlama bağlantıları da geçersizleşir.
            conn.execute(
                "UPDATE password_resets SET used_at = ? WHERE account_id = ? AND used_at IS NULL",
                (now, reset["account_id"]),
            )
            # §5.1: sıfırlama TÜM oturumları (web + cihaz) iptal eder.
            accounts.revoke_all_sessions(conn, reset["account_id"])
    except _Gone:
        attempt.fail()
        raise HTTPException(status_code=404, detail=TOKEN_NOT_FOUND)


@router.post("/auth/device-login")
def device_login(body: DeviceLoginIn, request: Request,
                 conn: sqlite3.Connection = Depends(get_control_db)) -> DeviceLoginOut:
    with auth_attempt(request) as attempt:
        label = body.label.strip()
        if not label:
            raise HTTPException(status_code=422, detail="Şema ihlali — label: boş olamaz")
        acct = _authenticate(conn, body.email, body.password)
        if acct is None:
            attempt.fail()
            raise HTTPException(status_code=401, detail=LOGIN_FAILED)
    _reject_suspended(conn, acct["id"])
    with conn:
        conn.execute("UPDATE accounts SET last_login_at = ? WHERE id = ?",
                     (accounts.now_db(), acct["id"]))
        token, expires = accounts.create_session(conn, acct["id"], "device", label)
    return DeviceLoginOut(token=token, expires_at=accounts.api_time(expires))


@router.get("/auth/sessions")
def list_sessions(session: AuthSession = Depends(require_session),
                  conn: sqlite3.Connection = Depends(get_control_db)) -> list[dict]:
    # auth_contract §3 "Cihaz oturumunun kapsamı": cihaz oturumu yalnız KENDİ
    # kaydını görür (tek öğe, current: true).
    own_only = " AND s.id = ?" if session.kind == "device" else ""
    own_param = (session.session_id,) if own_only else ()
    rows = conn.execute(
        "SELECT s.id, s.kind, s.label, s.created_at, s.last_seen_at FROM sessions s"
        f" WHERE s.account_id = ? AND {accounts.LIVE_SESSION_SQL}{own_only} ORDER BY s.id",
        (session.account_id, *accounts.live_session_params(), *own_param),
    ).fetchall()
    return [
        {
            "id": r["id"],
            "kind": r["kind"],
            "label": r["label"],
            "created_at": accounts.api_time(r["created_at"]),
            "last_seen_at": accounts.api_time(r["last_seen_at"]),
            "current": r["id"] == session.session_id,
        }
        for r in rows
    ]


@router.delete("/auth/sessions/{session_id}", status_code=204)
def revoke_session(session_id: int,
                   session: AuthSession = Depends(require_session),
                   conn: sqlite3.Connection = Depends(get_control_db)) -> None:
    # auth_contract §3: cihaz oturumu yalnız kendi oturumunu siler; başka id
    # (var olmayan dahil) → 403 device_scope.
    if session.kind == "device" and session_id != session.session_id:
        raise device_scope_error()
    now, web_cutoff = accounts.live_session_params()
    with conn:
        changed = conn.execute(
            "UPDATE sessions AS s SET revoked_at = ? WHERE s.id = ? AND s.account_id = ?"
            f" AND {accounts.LIVE_SESSION_SQL}",
            (now, session_id, session.account_id, now, web_cutoff),
        ).rowcount
    if changed != 1:
        # Başka hesabın oturumu da "bulunamadı" — varlığı sızmaz.
        raise HTTPException(status_code=404, detail="Oturum bulunamadı.")


class _LastSysadmin(Exception):
    pass


@router.delete("/auth/account", status_code=204)
def delete_account(request: Request, response: Response, body: AccountDeleteIn,
                   session: AuthSession = Depends(require_session),
                   conn: sqlite3.Connection = Depends(get_control_db)) -> None:
    """Hesap, bağlar, oturumlar, sıfırlamalar, vitrin silinir. Grup verisine
    DOKUNULMAZ (oyuncu yeniden "kayıt olmamış" görünür). Son sistem yöneticisi
    kendini silemez (409)."""
    with auth_attempt(request) as attempt:
        row = conn.execute("SELECT password_hash FROM accounts WHERE id = ?",
                           (session.account_id,)).fetchone()
        ok, _ = verify_password(body.password, row["password_hash"])
        if not ok:
            attempt.fail()
            raise HTTPException(status_code=403, detail=WRONG_PASSWORD)
    try:
        with conn:
            # Yazma kilidi önce alınır: iki sistem yöneticisinin eşzamanlı
            # silmesi "son yönetici" denetimini yarışla aşamasın.
            conn.execute("BEGIN IMMEDIATE")
            acct = conn.execute("SELECT is_sysadmin FROM accounts WHERE id = ?",
                                (session.account_id,)).fetchone()
            if acct["is_sysadmin"]:
                admins = conn.execute(
                    "SELECT COUNT(*) FROM accounts WHERE is_sysadmin = 1").fetchone()[0]
                if admins <= 1:
                    raise _LastSysadmin
            # invites.created_by ON DELETE kuralı taşımaz (auth_contract §2); hesabın
            # kestiği davetler hesapla birlikte silinir (rapor edildi).
            conn.execute("DELETE FROM invites WHERE created_by = ?", (session.account_id,))
            conn.execute("DELETE FROM accounts WHERE id = ?", (session.account_id,))
    except _LastSysadmin:
        raise HTTPException(status_code=409,
                            detail="Son sistem yöneticisi hesabını silemez.")
    clear_session_cookie(response)
