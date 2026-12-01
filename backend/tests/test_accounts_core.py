"""GÖREV 39 dilim A — çekirdek: control.db, yapılandırma, scrypt, token
özetleri, log gizliliği, e-posta göndericisi (auth_contract §2/§3/§9)."""
from __future__ import annotations

import hashlib
import logging
import smtplib
import sqlite3
import subprocess
import sys

import pytest
from acct_helpers import *  # noqa: F401,F403

from app.db import CONTROL_MIGRATIONS_DIR

CONTROL_TABLES = {"accounts", "account_links", "invites", "sessions",
                  "password_resets", "profile_showcase"}


def _tables(path) -> set[str]:
    conn = sqlite3.connect(path)
    try:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()


# ── §2 depolama ────────────────────────────────────────────────────────────

def test_control_db_created_next_to_db_path_with_own_migrations(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path, extra={"GROUP_G2_API_KEY": G2_KEY}) as c:
        # Hesap özelliği hiç kullanılmadıysa dosya yok (GÖREV 35 dizin beklentisi).
        assert not (data_dir(tmp_path) / "control.db").exists()
        assert c.get("/api/v1/auth/me").status_code == 401  # ilk hesap isteği
    d = data_dir(tmp_path)
    control = _tables(d / "control.db")
    assert CONTROL_TABLES <= control
    assert "players" not in control  # grup migration'ları control.db'ye girmez
    for group_db in ("main.db", "group_g2.db"):
        tables = _tables(d / group_db)
        assert "players" in tables
        assert not (CONTROL_TABLES & tables)  # grup DB'sine hesap tablosu EKLENMEZ
    applied = control_rows(tmp_path, "SELECT filename FROM schema_migrations ORDER BY 1")
    assert [r[0] for r in applied] == sorted(p.name for p in CONTROL_MIGRATIONS_DIR.glob("*.sql"))


def test_control_migration_is_idempotent_on_restart(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c)
    with account_app(monkeypatch, tmp_path):
        pass
    assert control_rows(tmp_path, "SELECT COUNT(*) FROM accounts") == [(1,)]


def test_existing_control_db_is_migrated_at_startup(monkeypatch, tmp_path):
    """Dosya VARSA migration'lar açılışta uygulanır (ilk istek beklenmez)."""
    from app import auth_deps

    path = data_dir(tmp_path) / "control.db"
    path.parent.mkdir(parents=True)
    sqlite3.connect(path).close()  # boş dosya
    auth_deps._control_ready.discard(str(path))
    with account_app(monkeypatch, tmp_path):
        assert CONTROL_TABLES <= _tables(path)


def test_control_db_recreated_if_deleted_while_running(monkeypatch, tmp_path):
    """control.db silinirse yalnız hesaplar kaybolur; süreç şemayı yeniden kurar."""
    with account_app(monkeypatch, tmp_path) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c)
        for suffix in ("", "-wal", "-shm"):
            p = data_dir(tmp_path) / f"control.db{suffix}"
            if p.exists():
                p.unlink()
        assert c.get("/api/v1/auth/me").status_code == 401
        assert c.get("/api/v1/players", headers={"X-API-Key": API_KEY}).status_code == 200
        assert CONTROL_TABLES <= _tables(data_dir(tmp_path) / "control.db")


def test_group_named_control_refuses_to_start(monkeypatch, tmp_path):
    with pytest.raises(RuntimeError, match="control"):
        with account_app(monkeypatch, tmp_path, extra={"GROUP_CONTROL_API_KEY": "x-key"}):
            pass


def test_db_path_named_control_db_refuses_to_start(monkeypatch, tmp_path):
    from app.config import get_settings

    with account_app(monkeypatch, tmp_path):
        pass
    monkeypatch.setenv("DB_PATH", str(tmp_path / "x" / "control.db"))
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="control.db"):
            get_settings()
    finally:
        get_settings.cache_clear()


def test_group_labels_from_env_default_to_name(monkeypatch, tmp_path):
    extra = {"GROUP_G2_API_KEY": G2_KEY, "MAIN_GROUP_LABEL": "Ana Ekip",
             "GROUP_G3_API_KEY": "g3-key"}
    with account_app(monkeypatch, tmp_path, extra=extra) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c)
        groups = c.get("/api/v1/sys/groups").json()
    assert [(g["name"], g["label"]) for g in groups] == [
        ("main", "Ana Ekip"), ("g2", "g2"), ("g3", "g3")]


def test_group_label_env(monkeypatch, tmp_path):
    from app.config import get_settings

    with account_app(monkeypatch, tmp_path,
                     extra={"GROUP_G2_API_KEY": G2_KEY, "GROUP_G2_LABEL": "Cuma Ekibi"}):
        settings = get_settings()
        assert settings.group_by_name("g2").display_label == "Cuma Ekibi"
        assert settings.group_by_name("main").display_label == "main"
        assert settings.group_by_name("control") is None


# ── §3 scrypt ──────────────────────────────────────────────────────────────

def test_scrypt_real_parameters_format_and_verify(monkeypatch):
    """GERÇEK parametreler (N=2^15, r=8, p=3, 16 bayt tuz, 32 bayt çıktı):
    hashlib'in varsayılan maxmem'i (32 MiB) bunlara yetmez — sınır açıkça
    verildiği için çalışmalı."""
    from app.services import passwords

    monkeypatch.setattr(passwords, "SCRYPT_LOG2_N", 15)
    monkeypatch.setattr(passwords, "SCRYPT_P", 3)
    stored = passwords.hash_password("parola-12345")
    prefix, log2n, r, p, salt_b64, hash_b64 = stored.split("$")
    assert (prefix, log2n, r, p) == ("scrypt", "15", "8", "3")
    import base64

    salt, digest = base64.b64decode(salt_b64), base64.b64decode(hash_b64)
    assert len(salt) == 16 and len(digest) == 32
    expected = hashlib.scrypt(b"parola-12345", salt=salt, n=2**15, r=8, p=3, dklen=32,
                              maxmem=64 * 1024 * 1024)
    assert digest == expected
    assert passwords.verify_password("parola-12345", stored) == (True, False)
    assert passwords.verify_password("parola-12346", stored) == (False, False)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="/proc/self/status yalnız Linux")
def test_scrypt_memory_fits_pod_limit():
    """Pod limiti 512 MiB: tek özet ~32 MiB, eşzamanlılık semaforu 4 →
    tepe ≈ 4 × 32 MiB. Ayrı süreçte TEK özetin tepe bellek (VmHWM) artışı
    ölçülür (ru_maxrss exec'te ebeveynin tepesini taşıdığı için kullanılmaz)."""
    code = (
        "import sys;sys.path.insert(0,'.');"
        "from app.services import passwords as p;"
        "hwm=lambda:int([l for l in open('/proc/self/status')"
        " if l.startswith('VmHWM')][0].split()[1]);"
        "b=hwm();p.hash_password('x'*12);a=hwm();"
        "print((a-b)//1024, p.MAX_CONCURRENT)"
    )
    from pathlib import Path

    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=Path(__file__).resolve().parent.parent, check=True)
    delta_mib, slots = map(int, out.stdout.split())
    assert 16 <= delta_mib <= 48, delta_mib  # ~32 MiB
    assert slots * 48 + 160 < 512  # semafor tepesi + uygulama tabanı limitin altında


def test_scrypt_concurrency_is_bounded(monkeypatch):
    """Aynı anda en çok MAX_CONCURRENT scrypt koşar (bellek tepesi sınırlı)."""
    import threading
    import time

    from app.services import passwords

    active = 0
    peak = 0
    lock = threading.Lock()
    real = hashlib.scrypt

    def slow_scrypt(*a, **kw):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return real(*a, **kw)

    monkeypatch.setattr(passwords.hashlib, "scrypt", slow_scrypt)
    threads = [threading.Thread(target=passwords.hash_password, args=("parola-123",))
               for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak <= passwords.MAX_CONCURRENT


def test_unusable_and_malformed_hashes_never_verify():
    from app.services import passwords

    for stored in (passwords.UNUSABLE_PASSWORD, "", None, "scrypt$99$8$1$AA==$AA==",
                   "bcrypt$x", "scrypt$4$8$1$!!$!!"):
        assert passwords.verify_password("herhangi-bir", stored) == (False, False)


def test_scrypt_parameter_migration_on_login(monkeypatch, tmp_path):
    """Parametreler özet metninde taşınır; değişirse eski özet girişte yenilenir."""
    from app.services import passwords

    with account_app(monkeypatch, tmp_path) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c)  # log2N=4, p=1 ile özetlendi (fixture)
        old = control_rows(tmp_path, "SELECT password_hash FROM accounts")[0][0]
        assert old.startswith("scrypt$4$8$1$")
        monkeypatch.setattr(passwords, "SCRYPT_LOG2_N", 5)
        monkeypatch.setattr(passwords, "SCRYPT_P", 2)
        login(c, "admin@example.test")
        new = control_rows(tmp_path, "SELECT password_hash FROM accounts")[0][0]
        assert new.startswith("scrypt$5$8$2$") and new != old
        login(c, "admin@example.test")  # yeni özetle de doğrulanır
        assert control_rows(tmp_path, "SELECT password_hash FROM accounts")[0][0] == new


# ── §3 token'lar yalnız özet ───────────────────────────────────────────────

def _all_control_text(tmp_path) -> str:
    conn = sqlite3.connect(data_dir(tmp_path) / "control.db")
    try:
        parts = []
        for (t,) in conn.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            for row in conn.execute(f"SELECT * FROM {t}"):
                parts.extend(str(v) for v in row)
        return "\n".join(parts)
    finally:
        conn.close()


def test_tokens_stored_only_as_sha256(monkeypatch, tmp_path):
    mailer = FakeMailer()
    with account_app(monkeypatch, tmp_path, mailer=mailer) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c)
        web_token = c.cookies.get("lb_session")
        inv = make_invite(c, 2)
        inv_token = invite_token(inv)
        dev = c.post("/api/v1/auth/device-login",
                     json={"email": "admin@example.test", "password": PW, "label": "PC"}).json()
        c.post("/api/v1/auth/password/reset-request", json={"email": "admin@example.test"})
        reset_token = mailer.token("sifirla")
        link = c.post(f"/api/v1/sys/accounts/1/reset-link", headers=XRW).json()
        manual_reset = link["url"].split("#sifirla=", 1)[1]

        text = _all_control_text(tmp_path)
        for tok in (web_token, inv_token, dev["token"], reset_token, manual_reset):
            assert tok and len(tok) >= 43  # token_urlsafe(32)
            assert tok not in text
        sha = lambda t: hashlib.sha256(t.encode()).hexdigest()  # noqa: E731
        assert control_rows(tmp_path, "SELECT 1 FROM sessions WHERE token_hash=?",
                            (sha(web_token),))
        assert control_rows(tmp_path, "SELECT 1 FROM sessions WHERE token_hash=?",
                            (sha(dev["token"]),))
        assert control_rows(tmp_path, "SELECT 1 FROM invites WHERE token_hash=?",
                            (sha(inv_token),))
        assert control_rows(tmp_path, "SELECT 1 FROM password_resets WHERE token_hash=?",
                            (sha(reset_token),))
        # Şifre de düz metin olarak hiçbir yerde yok.
        assert PW not in text


# ── Log gizliliği ──────────────────────────────────────────────────────────

def test_logs_never_contain_tokens_passwords_or_emails(monkeypatch, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    mailer = FakeMailer(raises=True)  # hata yolu da log'lar
    with account_app(monkeypatch, tmp_path, mailer=mailer) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c)
        inv = make_invite(c, 2, email="oyuncu2@example.test")
        assert inv["email_sent"] is False
        c2 = second_client(c)
        r = c2.post(f"/api/v1/auth/invite/{invite_token(inv)}/accept",
                    json={"password": "oyuncu-sifre-1"})
        assert r.status_code == 201
        c2.post("/api/v1/auth/login", json={"email": "yok@example.test", "password": "yanlis-1"})
        c.post("/api/v1/auth/password/reset-request", json={"email": "admin@example.test"})
        c.post("/api/v1/auth/password/reset", json={"token": "uydurma", "new_password": "x" * 9})
        secrets_seen = [PW, "oyuncu-sifre-1", "admin@example.test", "oyuncu2@example.test",
                        "yok@example.test", invite_token(inv), c.cookies.get("lb_session"),
                        c2.cookies.get("lb_session")]
    # Yalnız uygulamanın/sunucunun log'ları: httpx test istemcisinin kendi
    # istek log'u URL'yi yazar ama o, sunucunun log'u değildir.
    logged = "\n".join(rec.getMessage() for rec in caplog.records
                       if rec.name.split(".")[0] in ("app", "uvicorn", "fastapi", "starlette"))
    assert "E-mail send failed" in logged  # filtre gerçekten uygulama log'unu görüyor
    for s in secrets_seen:
        assert s and s not in logged


def test_access_log_masks_invite_token_paths():
    from app.main import _RedactTokenPaths

    rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1,
                            '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4:5", "GET", "/api/v1/auth/invite/SECRETTOKEN123/accept",
                             "1.1", 204), None)
    _RedactTokenPaths().filter(rec)
    msg = rec.getMessage()
    assert "SECRETTOKEN123" not in msg
    assert "/api/v1/auth/invite/***/accept" in msg


def test_access_log_filter_installed_once(monkeypatch, tmp_path):
    from app.main import _RedactTokenPaths

    with account_app(monkeypatch, tmp_path):
        pass
    with account_app(monkeypatch, tmp_path):
        pass
    access = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, _RedactTokenPaths) for f in access.filters) == 1


# ── §9 e-posta ─────────────────────────────────────────────────────────────

def test_mail_unconfigured_means_no_mailer(monkeypatch, tmp_path):
    from app.auth_deps import get_mailer
    from app.config import get_settings

    with account_app(monkeypatch, tmp_path):
        assert get_settings().mail is None
        assert get_mailer(get_settings()) is None
    with account_app(monkeypatch, tmp_path, extra={"SMTP_HOST": "smtp.example.test"}):
        assert get_settings().mail is None  # MAIL_FROM yoksa yapılandırılmamış
    with account_app(monkeypatch, tmp_path, extra={
        "SMTP_HOST": "smtp.example.test", "MAIL_FROM": "noreply@example.test",
        "SMTP_PORT": "abc",
    }):
        assert get_settings().mail is None


class _FakeSMTP:
    instances: list = []
    fail = False

    def __init__(self, host, port, timeout=None, **kw):
        self.host, self.port, self.timeout = host, port, timeout
        self.calls = []
        _FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(("login", user))

    def send_message(self, msg):
        if _FakeSMTP.fail:
            raise smtplib.SMTPRecipientsRefused({msg["To"]: (550, b"no")})
        self.calls.append(("send", msg["To"], msg["Subject"]))


def test_smtp_mailer_uses_starttls_and_login(monkeypatch, caplog):
    from app.config import MailConfig
    from app.services import mailer as mailer_mod

    _FakeSMTP.instances, _FakeSMTP.fail = [], False
    monkeypatch.setattr(mailer_mod.smtplib, "SMTP", _FakeSMTP)
    m = mailer_mod.SmtpMailer(MailConfig("smtp.example.test", 587, "user", "pw",
                                         "noreply@example.test"))
    assert m.send("alici@example.test", "Konu", "gövde") is True
    smtp = _FakeSMTP.instances[-1]
    assert smtp.calls[0] == "starttls"
    assert ("login", "user") in smtp.calls
    assert smtp.calls[-1][:2] == ("send", "alici@example.test")
    assert smtp.timeout == mailer_mod.SMTP_TIMEOUT_S

    caplog.set_level(logging.DEBUG)
    _FakeSMTP.fail = True
    assert m.send("alici@example.test", "Konu", "gövde") is False
    assert "alici@example.test" not in caplog.text
    assert "MailConfig" not in caplog.text


def test_mail_config_repr_hides_password():
    from app.config import MailConfig

    assert "s3cret" not in repr(MailConfig("h", 587, "u", "s3cret", "f@example.test"))


def test_mail_templates_bilingual():
    from app.services.mailer import invite_message, reset_message

    subj, body = invite_message("https://x/#davet=T", "Ali", "Ana")
    assert "https://x/#davet=T" in body and "Merhaba" in body and "Hi Ali" in body
    subj, body = reset_message("https://x/#sifirla=T")
    assert "https://x/#sifirla=T" in body and "Merhaba" in body and "Hello" in body


# ── Mevcut uçların kimlik doğrulaması bu dilimde DEĞİŞMEZ ─────────────────

def test_existing_endpoints_still_require_api_key_not_session(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path) as c:
        seed_main(c, tmp_path)
        bootstrap_sysadmin(c)
        assert c.get("/api/v1/players").status_code == 401  # oturum tek başına yetmez
        assert c.get("/api/v1/players", headers={"X-API-Key": API_KEY}).status_code == 200


def test_auth_endpoints_do_not_require_api_key(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path) as c:
        r = c.post("/api/v1/auth/login", json={"email": "a@example.test", "password": "x"})
        assert r.status_code == 401
        assert r.json()["detail"] == "E-posta veya şifre hatalı."
        assert c.get("/api/v1/auth/me").status_code == 401
        assert c.get("/api/v1/sys/groups").status_code == 401


def test_auth_responses_are_no_store(monkeypatch, tmp_path):
    with account_app(monkeypatch, tmp_path) as c:
        r = c.get("/api/v1/auth/me")
        assert r.headers["cache-control"] == "no-store"
