"""Kendi kendini güncelleme (CHANGE_REQUESTS 2026-12-04) — saf modül testleri.

Ağ sahte (`FakeHttp`), exe sahte (tmp_path'te bir dosya), süreç başlatma sahte: testler gerçek
ağa çıkmaz, gerçek exe'yi değiştirmez.
"""

from __future__ import annotations

import ast
import hashlib
import io
import threading
from pathlib import Path

import pytest

from collector import __main__ as cli
from collector import selfupdate as su
from collector.selfupdate import Paths, Response, UpdateError

EXE_BYTES = b"MZ" + b"new-collector-build" * 1000
GOOD_SHA = hashlib.sha256(EXE_BYTES).hexdigest()
EXE_URL = "https://github.com/TeomanAgir/lol-balance/releases/download/v0.6.0/LoLBalanceCollector.exe"
SHA_URL = EXE_URL + ".sha256"
CDN = "https://release-assets.githubusercontent.com/github-production-release-asset/1/abc?sig=x"


class Stream(io.BytesIO):
    """Parça parça okunan gövde; `fail_after` baytından sonra bağlantı kopar."""

    def __init__(self, data: bytes, fail_after: int | None = None):
        super().__init__(data)
        self.fail_after = fail_after

    def read(self, size: int = -1) -> bytes:  # type: ignore[override]
        if self.fail_after is not None and self.tell() >= self.fail_after:
            raise ConnectionResetError("koptu")
        return super().read(size)


def ok(data: bytes, *, length: bool = True, **kw) -> Response:
    headers = {"Content-Length": str(len(data))} if length else {}
    return Response(200, headers, Stream(data, **kw))


def redirect(location: str, status: int = 302) -> Response:
    return Response(status, {"Location": location})


class FakeHttp:
    """url → yanıt (ya da yanıt üreten fonksiyon). İstenen adresler kaydedilir."""

    def __init__(self, routes: dict):
        self.routes = routes
        self.calls: list[str] = []

    def __call__(self, url: str, timeout: float) -> Response:
        self.calls.append(url)
        if url not in self.routes:
            raise AssertionError(f"beklenmeyen istek: {url}")
        route = self.routes[url]
        return route() if callable(route) else route


def good_routes(exe: bytes = EXE_BYTES, sha: bytes | None = None) -> dict:
    sha = sha if sha is not None else (hashlib.sha256(exe).hexdigest() + "\n").encode()
    return {
        SHA_URL: lambda: redirect(CDN + "&f=sha"),
        CDN + "&f=sha": lambda: ok(sha),
        EXE_URL: lambda: redirect(CDN + "&f=exe"),
        CDN + "&f=exe": lambda: ok(exe),
    }


@pytest.fixture
def exe(tmp_path: Path) -> Path:
    folder = tmp_path / "Collector"
    folder.mkdir()
    path = folder / "LoLBalanceCollector.exe"
    path.write_bytes(b"MZ-old-running-build")
    (folder / ".env").write_text("LOL_DIR=x\n", encoding="utf-8")
    (folder / "account.dat").write_bytes(b"secret")
    (folder / "history.json").write_text("[]", encoding="utf-8")
    (folder / "outbox").mkdir()
    (folder / "outbox" / "1.json").write_text("{}", encoding="utf-8")
    return path


def _untouched(folder: Path) -> None:
    """Ayar/giriş/outbox/geçmiş dosyalarına dokunulmadı."""
    assert (folder / ".env").read_text(encoding="utf-8") == "LOL_DIR=x\n"
    assert (folder / "account.dat").read_bytes() == b"secret"
    assert (folder / "history.json").read_text(encoding="utf-8") == "[]"
    assert (folder / "outbox" / "1.json").exists()


# --------------------------------------------------------------------------- #
# 1. Sürüm biçimi + adres üretimi
# --------------------------------------------------------------------------- #


def test_asset_urls_come_from_the_fixed_pattern_and_the_same_tag():
    exe_url, sha_url = su.asset_urls("0.6.0")
    assert exe_url == EXE_URL and sha_url == SHA_URL
    assert exe_url.rsplit("/", 1)[0] == sha_url.rsplit("/", 1)[0]  # aynı etiket


@pytest.mark.parametrize("bad", [
    "v0.6.0", "0.6.0 ", " 0.6.0", "0.6.0/../../evil", "0.6.0?x=1", "0.6.0#x", "0..6", ".6",
    "6.", "0.6.0-beta", "0.6.0%2f", "1.2.3.4.5", "12345.0", "", None, 6, "٠.٦",
    "0.6.0\n", "0.6.0/LoLBalanceCollector.exe",
])
def test_version_text_is_strictly_checked_before_any_url(bad):
    with pytest.raises(UpdateError) as err:
        su.asset_urls(bad)
    assert err.value.code == su.E_BAD_VERSION


def test_check_url_and_host_allow_list():
    assert su.check_url(EXE_URL, first=True) == EXE_URL
    assert su.check_url(CDN) == CDN
    assert su.check_url("https://objects.githubusercontent.com/x")
    for bad in (
        "http://github.com/x",  # şema
        "https://evil.example/x",
        "https://github.com.evil.example/x",
        "https://githubusercontent.com.evil.example/x",
        "https://evilgithubusercontent.com/x",  # nokta yok: sonek eşleşmez
        "https://user@github.com/x",  # kullanıcı bilgisi
        "https://github.com:8443/x",  # özel port
        "file:///C:/x.exe",
        "ftp://github.com/x",
        "https://github.com:bad/x",
    ):
        with pytest.raises(UpdateError) as err:
            su.check_url(bad)
        assert err.value.code == su.E_BAD_SOURCE, bad
    with pytest.raises(UpdateError):  # ilk istek yalnız github.com'a
        su.check_url(CDN, first=True)


# --------------------------------------------------------------------------- #
# 2. .sha256 ayrıştırma
# --------------------------------------------------------------------------- #


def test_checksum_parsing_is_strict():
    assert su.parse_checksum((GOOD_SHA + "\n").encode()) == GOOD_SHA
    assert su.parse_checksum(GOOD_SHA.encode()) == GOOD_SHA
    assert su.parse_checksum((GOOD_SHA.upper() + "\r\n").encode()) == GOOD_SHA
    for bad in (
        (GOOD_SHA + "  LoLBalanceCollector.exe\n").encode(),  # fazlası reddedilir
        (GOOD_SHA + "\n\n").encode(),
        (" " + GOOD_SHA).encode(),
        GOOD_SHA[:-1].encode(),
        (GOOD_SHA + "0").encode(),
        ("g" + GOOD_SHA[1:]).encode(),
        b"\xef\xbb\xbf" + GOOD_SHA.encode(),
        b"",
    ):
        with pytest.raises(UpdateError) as err:
            su.parse_checksum(bad)
        assert err.value.code == su.E_BAD_CHECKSUM


def test_oversized_checksum_body_is_refused():
    http = FakeHttp({SHA_URL: lambda: ok(b"a" * 5000, length=False)})
    with pytest.raises(UpdateError) as err:
        su.fetch_checksum(SHA_URL, http)
    assert err.value.code == su.E_BAD_CHECKSUM


# --------------------------------------------------------------------------- #
# 3. İndirme: yönlendirme, boyut, eşleşme, iptal
# --------------------------------------------------------------------------- #


def _paths(exe: Path) -> Paths:
    return Paths(exe)


def test_download_follows_allowed_redirects_and_verifies(exe):
    paths = _paths(exe)
    seen = []
    http = FakeHttp(good_routes())
    result = su.download_verified("0.6.0", paths, http, progress=lambda d, t: seen.append((d, t)))
    assert result == paths.part and result.read_bytes() == EXE_BYTES
    assert result.parent == exe.parent  # exe'nin YANINA iner
    assert http.calls[0] == SHA_URL and http.calls[2] == EXE_URL  # önce .sha256
    assert seen[0] == (0, len(EXE_BYTES)) and seen[-1] == (len(EXE_BYTES), len(EXE_BYTES))
    assert exe.read_bytes() == b"MZ-old-running-build"  # henüz kurulmadı
    _untouched(exe.parent)


@pytest.mark.parametrize("target", [
    "https://evil.example/LoLBalanceCollector.exe",
    "http://release-assets.githubusercontent.com/x",
    "https://github.com.evil.example/x",
])
def test_redirect_to_a_foreign_host_aborts(exe, target):
    routes = good_routes()
    routes[EXE_URL] = lambda: redirect(target)
    http = FakeHttp(routes)
    with pytest.raises(UpdateError) as err:
        su.download_verified("0.6.0", _paths(exe), http)
    assert err.value.code == su.E_BAD_SOURCE
    assert target not in http.calls  # oraya HİÇ istek atılmadı
    assert not _paths(exe).part.exists()


def test_relative_redirect_is_resolved_against_the_current_host(exe):
    routes = good_routes()
    routes[EXE_URL] = lambda: redirect("/TeomanAgir/lol-balance/asset2")
    routes["https://github.com/TeomanAgir/lol-balance/asset2"] = lambda: ok(EXE_BYTES)
    assert su.download_verified("0.6.0", _paths(exe), FakeHttp(routes)).is_file()


def test_redirect_loop_is_bounded(exe):
    routes = good_routes()
    routes[EXE_URL] = lambda: redirect(EXE_URL)
    with pytest.raises(UpdateError) as err:
        su.download_verified("0.6.0", _paths(exe), FakeHttp(routes))
    assert err.value.code == su.E_NETWORK


def test_http_error_and_network_failure(exe):
    routes = good_routes()
    routes[EXE_URL] = lambda: Response(404, {})
    with pytest.raises(UpdateError) as err:
        su.download_verified("0.6.0", _paths(exe), FakeHttp(routes))
    assert err.value.code == su.E_NETWORK

    def boom():
        raise OSError("dns")

    routes = good_routes()
    routes[SHA_URL] = boom
    with pytest.raises(UpdateError) as err:
        su.download_verified("0.6.0", _paths(exe), FakeHttp(routes))
    assert err.value.code == su.E_NETWORK


def test_declared_size_over_the_limit_is_refused_before_writing(exe):
    big = Response(200, {"Content-Length": str(su.MAX_EXE_BYTES + 1)}, Stream(b""))
    routes = good_routes()
    routes[CDN + "&f=exe"] = lambda: big
    with pytest.raises(UpdateError) as err:
        su.download_verified("0.6.0", _paths(exe), FakeHttp(routes))
    assert err.value.code == su.E_TOO_LARGE
    assert not _paths(exe).part.exists()


def test_streamed_size_over_the_limit_is_refused(exe):
    data = b"x" * 5000
    routes = {EXE_URL: lambda: ok(data, length=False)}
    with pytest.raises(UpdateError) as err:
        su.download_to(EXE_URL, _paths(exe).part, FakeHttp(routes),
                       expected_sha256=hashlib.sha256(data).hexdigest(), max_bytes=4096)
    assert err.value.code == su.E_TOO_LARGE
    assert not _paths(exe).part.exists()


def test_checksum_mismatch_deletes_the_download(exe):
    other = hashlib.sha256(b"baska").hexdigest()
    http = FakeHttp(good_routes(sha=(other + "\n").encode()))
    with pytest.raises(UpdateError) as err:
        su.download_verified("0.6.0", _paths(exe), http)
    assert err.value.code == su.E_MISMATCH
    assert not _paths(exe).part.exists()
    assert exe.read_bytes() == b"MZ-old-running-build"


def test_corrupt_or_truncated_download_is_refused(exe):
    corrupt = bytearray(EXE_BYTES)
    corrupt[100] ^= 0xFF
    routes = good_routes()
    routes[CDN + "&f=exe"] = lambda: ok(bytes(corrupt))
    with pytest.raises(UpdateError) as err:
        su.download_verified("0.6.0", _paths(exe), FakeHttp(routes))
    assert err.value.code == su.E_MISMATCH

    big = EXE_BYTES * 10
    routes = good_routes(exe=big)  # bağlantı yarıda koptu
    routes[CDN + "&f=exe"] = lambda: ok(big, fail_after=su.CHUNK_BYTES)
    with pytest.raises(UpdateError) as err:
        su.download_verified("0.6.0", _paths(exe), FakeHttp(routes))
    assert err.value.code == su.E_NETWORK
    assert not _paths(exe).part.exists()

    short = Response(200, {"Content-Length": str(len(EXE_BYTES) + 10)}, Stream(EXE_BYTES))
    routes = good_routes()
    routes[CDN + "&f=exe"] = lambda: short
    with pytest.raises(UpdateError) as err:
        su.download_verified("0.6.0", _paths(exe), FakeHttp(routes))
    assert err.value.code == su.E_NETWORK
    assert not _paths(exe).part.exists()


def test_cancel_stops_the_download_and_removes_the_file(exe):
    cancel = threading.Event()
    big = EXE_BYTES * 20

    def progress(done, total):
        if done > 0:
            cancel.set()

    with pytest.raises(UpdateError) as err:
        su.download_verified("0.6.0", _paths(exe), FakeHttp(good_routes(exe=big)),
                             cancel=cancel, progress=progress)
    assert err.value.code == su.E_CANCELLED
    assert not _paths(exe).part.exists()


def test_total_deadline_aborts(exe):
    ticks = iter([0.0] + [su.TOTAL_TIMEOUT_S + 1] * 100)
    with pytest.raises(UpdateError) as err:
        su.download_to(EXE_URL, _paths(exe).part, FakeHttp({EXE_URL: lambda: ok(EXE_BYTES)}),
                       expected_sha256=GOOD_SHA, clock=lambda: next(ticks))
    assert err.value.code == su.E_NETWORK
    assert not _paths(exe).part.exists()


def test_stale_partial_file_is_replaced_not_appended(exe):
    _paths(exe).part.write_bytes(b"eski yarim indirme")
    su.download_verified("0.6.0", _paths(exe), FakeHttp(good_routes()))
    assert _paths(exe).part.read_bytes() == EXE_BYTES


# --------------------------------------------------------------------------- #
# 4. Hazırlık: daha yeni mi, frozen mı, yazma izni
# --------------------------------------------------------------------------- #


def test_prepare_refuses_not_newer_versions(exe):
    for version in ("0.5.0", "0.4.9", "0.5"):
        with pytest.raises(UpdateError) as err:
            su.prepare(version, current="0.5.0", frozen=True, exe=exe)
        assert err.value.code == su.E_NOT_NEWER
    assert su.prepare("0.5.1", current="0.5.0", frozen=True, exe=exe).exe == exe


def test_prepare_refuses_source_runs_and_bad_versions(exe):
    with pytest.raises(UpdateError) as err:
        su.prepare("9.0.0", current="0.5.0", frozen=False, exe=exe)
    assert err.value.code == su.E_NOT_FROZEN
    with pytest.raises(UpdateError) as err:
        su.prepare("v9.0.0", current="0.5.0", frozen=True, exe=exe)
    assert err.value.code == su.E_BAD_VERSION


def test_prepare_detects_a_read_only_folder_before_downloading(exe, monkeypatch):
    real_open = su.os.open

    def deny(path, *a, **k):
        if str(path).endswith(su.PROBE_SUFFIX):
            raise PermissionError("Program Files")
        return real_open(path, *a, **k)

    monkeypatch.setattr(su.os, "open", deny)
    with pytest.raises(UpdateError) as err:
        su.prepare("9.0.0", current="0.5.0", frozen=True, exe=exe)
    assert err.value.code == su.E_NO_PERMISSION
    assert not Paths(exe).probe.exists()


def test_can_write_leaves_no_probe(exe):
    assert su.can_write(exe.parent, Paths(exe).probe)
    assert not Paths(exe).probe.exists()


# --------------------------------------------------------------------------- #
# 5. Kurulum: yer değiştirme + geri alma
# --------------------------------------------------------------------------- #


def _verified(exe: Path) -> Path:
    part = Paths(exe).part
    part.write_bytes(EXE_BYTES)
    return part


def test_install_swaps_and_launches_directly_with_an_argument_list(exe):
    launched = []
    paths = Paths(exe)
    su.install(_verified(exe), paths, pid=4242, launcher=launched.append)
    assert exe.read_bytes() == EXE_BYTES
    assert paths.old.read_bytes() == b"MZ-old-running-build"
    assert paths.old.name == "LoLBalanceCollector.old.exe"
    assert not paths.part.exists()
    assert launched == [[str(exe), su.WAIT_FLAG, "4242"]]  # liste: kabuk yok
    _untouched(exe.parent)


class FlakyRename:
    """N'inci yeniden adlandırma çağrısında hata verir."""

    def __init__(self, fail_on: int):
        self.fail_on = fail_on
        self.count = 0

    def __call__(self, src, dst):
        self.count += 1
        if self.count == self.fail_on:
            raise PermissionError("kilitli")
        su.os.rename(src, dst)


@pytest.mark.parametrize("fail_on,code", [(1, su.E_REPLACE), (2, su.E_REPLACE)])
def test_install_rolls_back_when_a_rename_fails(exe, fail_on, code):
    paths = Paths(exe)
    with pytest.raises(UpdateError) as err:
        su.install(_verified(exe), paths, pid=1, launcher=lambda argv: pytest.fail("başlatılmamalı"),
                   rename=FlakyRename(fail_on))
    assert err.value.code == code
    assert exe.read_bytes() == b"MZ-old-running-build"  # asıl ad hep çalışan exe
    assert not paths.old.exists() and not paths.part.exists()
    _untouched(exe.parent)


def test_install_rolls_back_when_launch_fails(exe):
    paths = Paths(exe)

    def fail(argv):
        raise OSError("başlatılamadı")

    with pytest.raises(UpdateError) as err:
        su.install(_verified(exe), paths, pid=1, launcher=fail)
    assert err.value.code == su.E_LAUNCH
    assert exe.read_bytes() == b"MZ-old-running-build"
    assert not paths.old.exists() and not paths.part.exists()


def test_install_refuses_a_missing_or_foreign_file(exe, tmp_path):
    paths = Paths(exe)
    with pytest.raises(UpdateError) as err:
        su.install(paths.part, paths, pid=1, launcher=lambda a: pytest.fail("x"))
    assert err.value.code == su.E_REPLACE
    other = tmp_path / "baska.exe"
    other.write_bytes(EXE_BYTES)
    with pytest.raises(UpdateError):
        su.install(other, paths, pid=1, launcher=lambda a: pytest.fail("x"))
    assert exe.read_bytes() == b"MZ-old-running-build" and other.exists()


def test_install_clears_a_stale_old_exe_first(exe):
    paths = Paths(exe)
    paths.old.write_bytes(b"cok eski")
    su.install(_verified(exe), paths, pid=1, launcher=lambda a: None)
    assert paths.old.read_bytes() == b"MZ-old-running-build"


def test_default_launcher_never_uses_a_shell():
    tree = ast.parse(Path(su.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "shell":
            assert isinstance(node.value, ast.Constant) and node.value.value is False
    source = Path(su.__file__).read_text(encoding="utf-8")
    assert "os.system" not in source and "startfile" not in source


# --------------------------------------------------------------------------- #
# 6. Yeni sürecin açılışı: bayrak, bekleme, artık temizliği
# --------------------------------------------------------------------------- #


def test_pop_wait_flag():
    assert su.pop_wait_flag(["--updated-from", "123"]) == ([], 123)
    assert su.pop_wait_flag(["--updated-from", "123", "backfill"]) == (["backfill"], 123)
    assert su.pop_wait_flag(["backfill", "--updated-from", "1"]) == (
        ["backfill", "--updated-from", "1"], None)
    assert su.pop_wait_flag(["--updated-from", "abc"]) == (["--updated-from", "abc"], None)
    assert su.pop_wait_flag(["--updated-from", "0"]) == (["--updated-from", "0"], None)
    assert su.pop_wait_flag([]) == ([], None)


def test_cleanup_removes_only_our_leftovers(exe):
    paths = Paths(exe)
    for leftover in (paths.old, paths.part, paths.probe):
        leftover.write_bytes(b"x")
    unrelated = exe.parent / "Baska.old.exe"
    unrelated.write_bytes(b"kullanicinin dosyasi")
    su.cleanup_leftovers(paths)
    assert not paths.old.exists() and not paths.part.exists() and not paths.probe.exists()
    assert unrelated.exists() and exe.exists()
    _untouched(exe.parent)


def test_cleanup_swallows_locked_files(exe, monkeypatch):
    paths = Paths(exe)
    paths.old.write_bytes(b"x")
    monkeypatch.setattr(su, "_remove_quiet", lambda p: (_ for _ in ()).throw(OSError("kilit")))
    su.cleanup_leftovers(paths)  # fırlatmaz
    assert paths.old.exists()


def test_wait_for_previous_waits_for_the_pid_then_the_old_file(exe, monkeypatch):
    paths = Paths(exe)
    paths.old.write_bytes(b"x")
    order = []
    now = [0.0]
    attempts = [0]
    real_remove = su._remove_quiet

    def waited(pid, timeout):
        order.append(("pid", pid))
        return True

    def remove(path):
        attempts[0] += 1
        if attempts[0] < 3:  # onefile önyükleyicisi dosyayı hâlâ tutuyor
            return False
        return real_remove(path)

    monkeypatch.setattr(su, "_remove_quiet", remove)
    assert su.wait_for_previous(77, paths, wait_pid=waited, clock=lambda: now[0],
                                sleep=lambda s: now.__setitem__(0, now[0] + s))
    assert order == [("pid", 77)] and attempts[0] == 3 and not paths.old.exists()


def test_wait_for_previous_gives_up_after_the_timeout(exe, monkeypatch):
    paths = Paths(exe)
    now = [0.0]
    monkeypatch.setattr(su, "_remove_quiet", lambda p: False)
    assert not su.wait_for_previous(1, paths, timeout_s=1.0, wait_pid=lambda p, t: False,
                                    clock=lambda: now[0],
                                    sleep=lambda s: now.__setitem__(0, now[0] + s))


def test_startup_only_acts_when_frozen(exe):
    paths = Paths(exe)
    paths.part.write_bytes(b"x")
    calls = []
    assert su.startup(["--updated-from", "5"], frozen=False, exe=exe,
                      wait=lambda *a: calls.append(a)) == []
    assert calls == [] and paths.part.exists()  # kaynakta dosyalara dokunulmaz
    assert su.startup(["--updated-from", "5"], frozen=True, exe=exe,
                      wait=lambda pid, p: calls.append(pid)) == []
    assert calls == [5] and not paths.part.exists()
    assert su.startup(["backfill"], frozen=True, exe=exe,
                      wait=lambda *a: pytest.fail("bayraksız beklenmez")) == ["backfill"]


def test_main_strips_the_flag_so_the_window_opens(monkeypatch):
    opened = []
    monkeypatch.setattr(cli, "_maybe_run_gui", lambda: opened.append(True) or 0)
    monkeypatch.setattr(cli, "is_frozen", lambda: False)
    assert cli.main(["--updated-from", "1234"]) == 0
    assert opened == [True]


def test_cli_has_no_automatic_install():
    """`--console`/CLI yolu yalnız açılış temizliğini çağırır; indirme/kurulum YOK."""
    source = Path(cli.__file__).read_text(encoding="utf-8")
    assert "selfupdate.startup" in source
    for name in ("download_verified", "install(", "prepare("):
        assert name not in source


# --------------------------------------------------------------------------- #
# 7. Panel modeli (saf) + i18n
# --------------------------------------------------------------------------- #

from collector import gui_model as model  # noqa: E402
from collector import i18n  # noqa: E402


def test_panel_states_in_turkish():
    i18n.set_language("tr")
    assert not model.update_panel(model.UPDATE_OFFER, version=None, frozen=True).visible
    assert not model.update_panel(model.UPDATE_NONE, version="0.6.0", frozen=True).visible
    offer = model.update_panel(model.UPDATE_OFFER, version="0.6.0", frozen=True)
    assert offer.primary == "Yeni sürüm 0.6.0 — Güncelle" and not offer.text
    page = model.update_panel(model.UPDATE_OFFER, version="0.6.0", frozen=False)
    assert page.primary == "Yeni sürüm 0.6.0 — İndir"  # kaynaktan: yalnız bağlantı
    busy = model.update_panel(model.UPDATE_OFFER, version="0.6.0", frozen=True, note="busy_live")
    assert busy.text == "Güncellemek için önce canlı modu durdur." and busy.primary
    confirm = model.update_panel(model.UPDATE_CONFIRM, version="0.6.0", frozen=True)
    assert "0.6.0" in confirm.text and confirm.primary == "Güncelle"
    assert confirm.secondary == "Vazgeç"
    down = model.update_panel(model.UPDATE_DOWNLOADING, version="0.6.0", frozen=True,
                              done=6 * 1024 * 1024, total=15 * 1024 * 1024)
    assert down.text == "İndiriliyor… %40 (6.0 / 15.0 MB)" and down.progress == 0.4
    assert down.secondary == "İptal" and not down.primary
    unknown = model.update_panel(model.UPDATE_DOWNLOADING, version="0.6.0", frozen=True,
                                 done=3 * 1024 * 1024)
    assert unknown.text == "İndiriliyor… 3.0 MB"
    restarting = model.update_panel(model.UPDATE_RESTARTING, version="0.6.0", frozen=True)
    assert "yeniden başlatılıyor" in restarting.text and not restarting.primary
    error = model.update_panel(model.UPDATE_ERROR, version="0.6.0", frozen=True,
                               error="mismatch")
    assert "SHA-256" in error.text and error.manual_link and error.secondary == "Kapat"
    assert error.tone == model.TONE_RED


def test_panel_in_english():
    i18n.set_language("en")
    assert model.update_panel(model.UPDATE_OFFER, version="0.6.0", frozen=True).primary \
        == "New version 0.6.0 - Update"
    assert model.update_panel(model.UPDATE_DOWNLOADING, version="0.6.0", frozen=True, done=512,
                              total=1024).text.startswith("Downloading... 50%")


def test_every_error_code_has_a_text():
    assert set(model.UPDATE_ERROR_KEYS) == set(su.ERROR_CODES)
    for language in ("tr", "en"):
        for key in list(model.UPDATE_ERROR_KEYS.values()) + list(model.UPDATE_NOTE_KEYS.values()):
            assert key in i18n.MESSAGES[language], key


def test_every_update_key_is_used():
    """Ölü anahtar yok: `gui.update.*` anahtarlarının hepsi kaynakta düz metin olarak geçer."""
    package = Path(su.__file__).resolve().parent
    source = "\n".join(p.read_text(encoding="utf-8") for p in package.glob("*.py")
                       if p.name != "i18n.py")
    keys = [k for k in i18n.MESSAGES["tr"] if k.startswith("gui.update.")] + [
        "gui.conn.new_version", "gui.job.name.update"]
    assert [k for k in keys if f'"{k}"' not in source and k != "gui.job.name.update"] == []


def test_spec_lists_the_new_module():
    spec = (Path(su.__file__).resolve().parent / "packaging" / "collector.spec").read_text(
        encoding="utf-8")
    assert '"collector.selfupdate"' in spec


def test_selfupdate_is_headless():
    tree = ast.parse(Path(su.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0])
    assert "tkinter" not in names
