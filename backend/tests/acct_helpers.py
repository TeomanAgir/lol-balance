"""GÖREV 39 hesap testlerinin ortak altyapısı (auth_contract).

Test modülleri `from acct_helpers import *` ile alır; autouse fixture da
böylece o modüllerde etkin olur. E-posta göndericisi sahtedir — testler
gerçek ağa/SMTP'ye ÇIKMAZ. scrypt testlerde küçük N ile koşar; GERÇEK
parametreler test_accounts_core.py'de ayrıca sınanır.
"""
from __future__ import annotations

import io
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import ADMIN_KEY, API_KEY, make_payload

__all__ = [
    "PW", "XRW", "G2_KEY", "PUBLIC_URL", "FakeMailer", "account_app", "group_headers",
    "preview", "accept",
    "seed_main", "seed_g2", "bootstrap_sysadmin", "login", "make_invite",
    "invite_token", "second_client", "control_rows", "group_dump", "Clock",
    "API_KEY", "ADMIN_KEY", "data_dir",
]

PW = "dogru-sifre-123"
XRW = {"X-Requested-With": "lol-balance"}
G2_KEY = "g2-test-key"
PUBLIC_URL = "https://lol.example.test"
BASE_URL = "https://testserver"  # Secure çerez httpx'te yalnız https'te geri gönderilir


class FakeMailer:
    def __init__(self, ok: bool = True, raises: bool = False) -> None:
        self.ok = ok
        self.raises = raises
        self.sent: list[tuple[str, str, str]] = []

    def send(self, to: str, subject: str, body: str) -> bool:
        self.sent.append((to, subject, body))
        if self.raises:
            raise RuntimeError("smtp down")
        return self.ok

    def token(self, fragment: str, index: int = -1) -> str:
        return re.search(rf"#{fragment}=(\S+)", self.sent[index][2]).group(1)


class Clock:
    """accounts.utcnow'u ileri saran saat."""

    def __init__(self, monkeypatch) -> None:
        from app.services import accounts

        real = accounts.utcnow
        self.offset = timedelta(0)
        monkeypatch.setattr(accounts, "utcnow", lambda: real() + self.offset)

    def advance(self, **kw) -> None:
        self.offset += timedelta(**kw)


def data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"


def _clear_env(monkeypatch) -> None:
    for key in list(os.environ):
        up = key.upper()
        if up.startswith("GROUP_") or up.startswith("SMTP_") or up in (
            "MAIL_FROM", "PUBLIC_URL", "MAIN_GROUP_LABEL"
        ):
            monkeypatch.delenv(key, raising=False)


@contextmanager
def account_app(monkeypatch, tmp_path, extra=None, mailer=None, public_url=PUBLIC_URL):
    from fastapi.testclient import TestClient

    from app.auth_deps import get_mailer
    from app.config import get_settings

    _clear_env(monkeypatch)
    monkeypatch.setenv("API_KEY", API_KEY)
    monkeypatch.setenv("ADMIN_KEY", ADMIN_KEY)
    monkeypatch.setenv("DB_PATH", str(data_dir(tmp_path) / "main.db"))
    monkeypatch.setenv("WEBUI_DIR", str(tmp_path / "_no_webui_"))
    if public_url:
        monkeypatch.setenv("PUBLIC_URL", public_url)
    for k, v in (extra or {}).items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    try:
        # app.main İLK içe aktarımda modül seviyesinde create_app() çalıştırır
        # (uvicorn'un `app.main:app` hedefi) → ortam KURULDUKTAN sonra alınır;
        # aksi hâlde .env'siz ortamda (CI) "API_KEY tanımlı değil" ile düşer.
        from app.main import create_app

        app = create_app()
        app.dependency_overrides[get_mailer] = lambda: mailer
        with TestClient(app, base_url=BASE_URL) as c:
            yield c
    finally:
        get_settings.cache_clear()


def second_client(c):
    """Aynı uygulamaya ayrı çerez kavanozlu ikinci istemci (ikinci kullanıcı)."""
    from fastapi.testclient import TestClient

    return TestClient(c.app, base_url=BASE_URL)


def seed_main(c, tmp_path) -> None:
    """Ana grup: 10 oyuncu (id 1..10, puuid'li, maçlı) + id 11 (puuid YOK,
    manuel) + id 12 (puuid VAR, maç YOK)."""
    r = c.post("/api/v1/ingest/match", json=make_payload("g39-1"),
               headers={"X-API-Key": API_KEY})
    assert r.status_code in (200, 201), r.text
    conn = sqlite3.connect(data_dir(tmp_path) / "main.db")
    with conn:
        # Manuel eklenmiş (puuid'siz) oyuncu — POST /players artık oturum ister;
        # tohumda hesap sayısını değiştirmemek için doğrudan yazılır.
        conn.execute("INSERT INTO players (id, display_name) VALUES (11, 'Manuel')")
        conn.execute("INSERT INTO players (id, puuid, riot_id, display_name)"
                     " VALUES (12, 'puuid-nomatch', 'NoMatch#TR1', 'NoMatch')")
    conn.close()


def seed_g2(c) -> None:
    """g2 grubu: puuid-01 (ana grupta id 2) burada da oynamış."""
    payload = make_payload("g39-g2")
    r = c.post("/api/v1/ingest/match", json=payload, headers={"X-API-Key": G2_KEY})
    assert r.status_code in (200, 201), r.text


def bootstrap_sysadmin(c, email="admin@example.test", group="main", player_id=1,
                       password=PW) -> int:
    """create-sysadmin → bağlantıdaki token ile şifre belirle → giriş (çerez c'de)."""
    from app.cli import create_sysadmin

    buf = io.StringIO()
    account_id = create_sysadmin(email, group, player_id, out=buf)
    token = re.search(r"#sifirla=(\S+)", buf.getvalue()).group(1)
    r = c.post("/api/v1/auth/password/reset", json={"token": token, "new_password": password})
    assert r.status_code == 204, r.text
    login(c, email, password)
    return account_id


def login(c, email, password=PW):
    r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 204, r.text
    return r


def make_invite(c, player_id, group="main", email=None):
    body = {"group": group, "player_id": player_id}
    if email is not None:
        body["email"] = email
    r = c.post("/api/v1/sys/invites", json=body, headers=XRW)
    assert r.status_code == 201, r.text
    return r.json()


def preview(client, token):
    return client.post("/api/v1/auth/invite/preview", json={"token": token})


def accept(client, token, headers=None, **body):
    return client.post("/api/v1/auth/invite/accept", json={"token": token, **body},
                       headers=headers)


def group_headers(group="main", **extra):
    """Çerezli oturumla grup ucu çağrısı için başlıklar."""
    return {"X-Group": group, **XRW, **extra}


def invite_token(invite: dict) -> str:
    return invite["url"].split("#davet=", 1)[1]


def control_rows(tmp_path, sql, params=()):
    conn = sqlite3.connect(data_dir(tmp_path) / "control.db")
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def group_dump(path: Path) -> list:
    """Grup DB'sinin tüm tablolarının içeriği (karşılaştırma için)."""
    conn = sqlite3.connect(path)
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return [(t, conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()) for t in tables]
    finally:
        conn.close()
