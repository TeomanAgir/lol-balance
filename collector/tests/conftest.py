from __future__ import annotations

import json
from pathlib import Path

import pytest

from collector import config as config_module
from collector import i18n
from collector.config import Config

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.fixture(autouse=True)
def _isolated_app_dir(tmp_path_factory, monkeypatch):
    """Testler geliştiricinin GERÇEK collector/.env'ini asla okumasın/yazmasın.

    Kaynak modda `app_dir()` paket dizinini (PACKAGE_DIR) döner ve
    `env_candidates()` buna ek olarak cwd'ye bakar — repo checkout'unda gerçek
    bir `.env` varsa, `main()`/`load_config()` çağıran her test ona ulaşır
    (LANGUAGE'sız gerçek .env'de dil çözümü stdin'den soru sormaya kalkar:
    "reading from stdin while output is captured"). İkisi de teste özel boş
    bir geçici dizine yönlendirilir; `.env` görmesi gereken testler kendi
    dosyalarını zaten açıkça yazar (ör. test_packaging'in frozen fixture'ı).
    """
    isolated = tmp_path_factory.mktemp("isolated_app_dir")
    monkeypatch.setattr(config_module, "PACKAGE_DIR", isolated)
    monkeypatch.chdir(isolated)
    yield isolated


@pytest.fixture(autouse=True)
def _reset_language():
    """Dil, süreç-genel durumdur: her test varsayılan (tr) ile başlasın."""
    i18n.reset_language()
    yield
    i18n.reset_language()


class CliFakeProtector:
    """Platformdan bağımsız sahte DPAPI (CLI testleri; gerçek DPAPI yalnız Windows'ta)."""

    PREFIX = b"FAKE-DPAPI:"

    def protect(self, data: bytes) -> bytes:
        return self.PREFIX + bytes(b ^ 0x5A for b in data)

    def unprotect(self, data: bytes) -> bytes:
        if not data.startswith(self.PREFIX):
            raise OSError("cannot decrypt")
        return bytes(b ^ 0x5A for b in data[len(self.PREFIX):])


@pytest.fixture
def signed_in(monkeypatch):
    """GÖREV 41: CLI artık YALNIZ hesapla çalışır. Kayıtlı bir giriş (izole app_dir'de,
    sahte şifrelemeyle) + çevrimdışı `auth/me` (önbellekteki gruplar: `main`)."""
    from collector import account as account_mod

    monkeypatch.setattr(account_mod, "default_protector", CliFakeProtector)

    def offline(*args, **kwargs):
        raise account_mod.AccountError("account.error.unreachable", url="test", error="offline")

    monkeypatch.setattr(account_mod, "fetch_me", offline)
    session = account_mod.AccountSession(
        token="cli-test-token",
        email="cli@example.test",
        selected="main",
        groups=[account_mod.AccountGroup(name="main", label="Ana grup", players=["Ali"])],
    )
    account_mod.AccountStore().save(session)
    return session


def load_fixture(name: str):
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture
def eog_custom():
    return load_fixture("eog_custom.json")


@pytest.fixture
def mh_game_custom():
    return load_fixture("mh_game_custom.json")


@pytest.fixture
def mh_list_page():
    return load_fixture("mh_list_page.json")


@pytest.fixture
def champion_summary():
    return load_fixture("champion_summary.json")


@pytest.fixture
def config(tmp_path: Path) -> Config:
    return Config(
        lol_dir=tmp_path / "lol",
        backend_url="http://backend.test",
        api_key="test-key",
        min_known=6,
        poll_interval_s=0.0,
        client_id="test-client",
        raw_archive_dir=tmp_path / "raw_archive",
        outbox_dir=tmp_path / "outbox",
        seed_roster_path=tmp_path / "seed_roster.json",
    )
