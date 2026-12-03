"""GÖREV 6: i18n sözlük bütünlüğü (contract §4) + dil çözümü (contract §1/§3)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from collector import i18n
from collector.i18n import (
    DEFAULT_LANGUAGE,
    MESSAGES,
    SUPPORTED_LANGUAGES,
    language_from_env_file,
    msg,
    persist_language,
    resolve_language,
    set_language,
)

TURKISH_CHARS = re.compile(r"[çğıöşüÇĞİÖŞÜ]")


# --------------------------------------------------------------------------- #
# 1. Sözlük bütünlüğü (contract §4/1-2)
# --------------------------------------------------------------------------- #


def test_supported_languages_and_default():
    assert set(MESSAGES) == set(SUPPORTED_LANGUAGES) == {"tr", "en"}
    assert DEFAULT_LANGUAGE == "tr"


def test_key_sets_are_identical():
    assert set(MESSAGES["tr"]) == set(MESSAGES["en"])


def test_no_empty_values():
    for lang, table in MESSAGES.items():
        for key, value in table.items():
            assert isinstance(value, str) and value, f"{lang}:{key} boş"


def test_en_values_have_no_turkish_characters():
    for key, value in MESSAGES["en"].items():
        assert not TURKISH_CHARS.search(value), f"en:{key} Türkçe karakter içeriyor: {value!r}"


def test_language_prompt_is_gone():
    """Contract §1 REVİZE (2026-12-04): dil sorusu ve metni kalktı."""
    assert not hasattr(i18n, "LANGUAGE_PROMPT") and not hasattr(i18n, "prompt_language")
    for table in MESSAGES.values():
        assert "lang.prompt" not in table
        assert not any("Select language" in value for value in table.values())


# --------------------------------------------------------------------------- #
# 2. msg()
# --------------------------------------------------------------------------- #


def test_msg_returns_language_specific_text_with_params():
    set_language("tr")
    assert "Çalışma klasörü" in msg("cli.workdir", path="X")
    set_language("en")
    assert msg("cli.workdir", path="X") == "Working folder: X"


def test_msg_missing_key_returns_key_never_empty():
    assert msg("no.such.key") == "no.such.key"


# --------------------------------------------------------------------------- #
# 3. Dil çözümü (contract §1/§3)
# --------------------------------------------------------------------------- #


class FakeInput:
    """input() sahtesi: verilen yanıtları sırayla döner, sorulan prompt'ları kaydeder."""

    def __init__(self, answers: list[str] | None = None):
        self._answers = list(answers or [])
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self._answers:
            raise AssertionError("beklenmeyen input() çağrısı (soru sorulmamalıydı)")
        return self._answers.pop(0)


def _write_env(path: Path, extra: str = "") -> Path:
    path.write_text(
        "LOL_DIR=C:\\Riot Games\\League of Legends\n"
        "BACKEND_URL=https://lol.example.com\n"
        "API_KEY=k\n" + extra,
        encoding="utf-8",
    )
    return path


def test_config_with_language_is_used_silently(tmp_path: Path, monkeypatch):
    """Config'de dil varsa o kullanılır; soru SORULMAZ (input çağrısı asserte düşer)."""
    env = _write_env(tmp_path / ".env", "LANGUAGE=en\n")
    monkeypatch.setattr("builtins.input", FakeInput())  # emniyet: global input yasak

    assert resolve_language(env) == "en"
    assert i18n.get_language() == "en"


def test_missing_language_is_turkish_without_asking(tmp_path: Path, monkeypatch):
    """Contract §1 REVİZE (2026-12-04): ayarda dil yoksa `tr`; soru yok, dosyaya yazım yok."""
    env = _write_env(tmp_path / ".env")
    before = env.read_text(encoding="utf-8")
    monkeypatch.setattr("builtins.input", FakeInput())
    set_language("en")  # önceki durum ne olursa olsun

    assert resolve_language(env) == "tr"
    assert env.read_text(encoding="utf-8") == before


def test_persisted_language_respected_on_next_resolution(tmp_path: Path):
    """Pencerenin TR/EN düğmesi `persist_language` ile yazar; sonraki açılış onu kullanır."""
    env = _write_env(tmp_path / ".env")
    persist_language("en", env)
    i18n.reset_language()
    assert resolve_language(env) == "en"


def test_persist_adds_field_alongside_existing_ones(tmp_path: Path):
    """Dil alanı mevcut config'e EKLENİR; diğer alanlar aynen korunur."""
    env = _write_env(tmp_path / ".env")
    before = dict(
        line.split("=", 1) for line in env.read_text(encoding="utf-8").splitlines() if "=" in line
    )

    persist_language("en", env)

    text = env.read_text(encoding="utf-8")
    after = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    assert after.pop("LANGUAGE") == "en"
    assert after == before  # mevcut alanlar yeniden yapılandırılmadı

    persist_language("tr", env)  # var olan satır yerinde güncellenir, çoğalmaz
    assert env.read_text(encoding="utf-8").count("LANGUAGE=") == 1
    assert language_from_env_file(env) == "tr"


def test_no_env_file_is_turkish(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("builtins.input", FakeInput())
    set_language("en")
    assert resolve_language(tmp_path / "yok.env") == DEFAULT_LANGUAGE == "tr"


def test_invalid_language_value_in_config_treated_as_missing(tmp_path: Path):
    env = _write_env(tmp_path / ".env", "LANGUAGE=de\n")
    assert language_from_env_file(env) is None
    assert resolve_language(env) == "tr"


# --------------------------------------------------------------------------- #
# 4. Sihirbaz + CLI (contract §1 REVİZE 2026-12-04: dil HİÇ sorulmaz)
# --------------------------------------------------------------------------- #


def _console(answers: list[str]):
    from .test_packaging import Console

    return Console(answers)


def _lol(tmp_path: Path) -> Path:
    lol_dir = tmp_path / "lol"
    lol_dir.mkdir()
    (lol_dir / "lockfile").write_text("", encoding="utf-8")
    return lol_dir


def test_wizard_does_not_ask_language_and_writes_turkish(tmp_path: Path, monkeypatch):
    from collector import wizard as wiz

    lol_dir = _lol(tmp_path)
    monkeypatch.setattr(wiz, "detect_lol_dir", lambda *a, **k: (lol_dir, "x"))
    target = tmp_path / ".env"
    set_language("en")  # süreçteki önceki dil sihirbazı etkilemez: ayar yoksa tr

    console = _console(["", "key-1", ""])  # URL, anahtar, klasör onayı — dil cevabı YOK
    wiz.run_wizard(
        target,
        input_fn=console.read,
        print_fn=console.write,
        check=lambda url, key: wiz.BackendCheck(True, "ok"),
    )

    assert not any("Select language" in p or "Dil sec" in p for p in console.prompts)
    assert "Backend adresi" in console.prompts[0]  # ilk soru artık sunucu adresi (tr)
    assert language_from_env_file(target) == "tr"
    assert "Kaydedildi:" in console.text


def test_wizard_keeps_the_configured_language(tmp_path: Path, monkeypatch):
    from collector import wizard as wiz

    lol_dir = _lol(tmp_path)
    monkeypatch.setattr(wiz, "detect_lol_dir", lambda *a, **k: (lol_dir, "x"))
    target = _write_env(tmp_path / ".env", "LANGUAGE=en\n")

    console = _console(["", "key-1", ""])
    wiz.run_wizard(
        target,
        input_fn=console.read,
        print_fn=console.write,
        check=lambda url, key: wiz.BackendCheck(True, "ok"),
    )

    assert "Backend address" in console.prompts[0]  # sihirbaz ayardaki dilde
    assert language_from_env_file(target) == "en"  # --setup sonrası da korunur


def test_cli_never_asks_language_for_pre_i18n_env(
    _isolated_app_dir: Path, monkeypatch, capsys, signed_in
):
    """Regresyon (eski kural tersine döndü): i18n öncesi kurulum (.env var, LANGUAGE yok) +
    CLI çağrısı → soru YOK, dil `tr`, `.env`'e dokunulmaz."""
    from collector import __main__ as cli

    for key in ("LOL_DIR", "BACKEND_URL", "API_KEY", "COLLECTOR_NO_WIZARD"):
        monkeypatch.delenv(key, raising=False)
    env = _write_env(_isolated_app_dir / ".env")  # LANGUAGE satırı yok
    before = env.read_text(encoding="utf-8")
    monkeypatch.setattr("builtins.input", FakeInput())  # çağrılırsa test düşer
    monkeypatch.setattr(
        cli,
        "run_position_backfill",
        lambda cfg, *, dry_run: type("S", (), {"errors": []})(),
    )

    assert cli.main(["backfill-positions", "--dry-run"]) == 0
    assert i18n.get_language() == "tr"
    assert env.read_text(encoding="utf-8") == before
    assert "rol backfill (dry-run)" in capsys.readouterr().out


def test_window_setup_form_has_no_language_field():
    """Pencere formu da dil sormaz: alanlar yalnız klasör/cihaz/hesap/sunucu (dil = TR/EN düğmesi)."""
    from collector import gui_model

    assert gui_model.FORM_FIELDS == ("lol_dir", "client_id", "email", "password", "backend_url")
    assert not any("lang" in field for field in gui_model.FORM_FIELDS)
