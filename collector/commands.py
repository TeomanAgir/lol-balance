"""CLI ve arayüzün PAYLAŞTIĞI üst seviye komutlar (GÖREV 16 Faz C).

Bu modül, daha önce `__main__.py` içinde gömülü olan iki akışı tek kaynağa taşır:

- `run_backfill_command` — lockfile oku → LCU'ya bağlan → `backfill.run_backfill`.
- `run_live_command`     — client'i bekle → bağlan → yetişme → canlı döngü → yeniden bağlan.
- `run_first_setup_scan_command` / `run_first_setup_send_command` (GÖREV 36) — ilk
  kurulum taraması: önce filtresiz LİSTELE (sıfır gönderim), sonra işaretlenenleri gönder.

`sender` parametreleri düz `Sender` ya da çoklu grup `GroupRouter`'ı kabul eder
(CLI ve arayüz router verir; tek profilde davranış aynıdır).

Böylece tkinter arayüzü (`gui.py`) canlı döngüyü/backfill'i KOPYALAMAZ, aynı
fonksiyonları çağırır. Fark yalnızca kesme (`stop`) ve durum bildirimi
(`on_status`, `on_match`) parametrelerindedir; CLI bunları vermez ve davranış
GÖREV 16 öncesiyle birebir aynıdır.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date
from typing import Callable, Optional, Sequence

from .backfill import (
    AnySender,
    BackfillStats,
    SetupCandidate,
    SetupScanResult,
    first_setup_days,
    run_backfill,
    scan_first_setup,
    send_first_setup,
)
from .catchup import catchup_since, run_catchup
from .config import Config, is_account_mode
from .groups import GroupRouter
from .i18n import msg
from .keysetup import check_setup_key, send_first_setup_with_key
from .lcu import HttpLcuClient, LcuClient
from .live import LcuConnectionLost, LiveRunner
from .lockfile import LockfileNotFound, read_lockfile

log = logging.getLogger("collector.commands")

LOCKFILE_WAIT_S = 10.0
RECONNECT_WAIT_S = 5.0

#: `on_status` ile bildirilen durum anahtarları (arayüz `gui.status.<anahtar>` ile çevirir).
STATUS_WAITING_CLIENT = "waiting_client"
STATUS_CONNECTED = "connected"
STATUS_CATCHUP = "catchup"
STATUS_LIVE = "live"
STATUS_RECONNECTING = "reconnecting"
STATUS_STOPPED = "stopped"

StatusCallback = Callable[[str], None]
MatchCallback = Callable[[str], None]


def _sleeper(stop: Optional[threading.Event]) -> Callable[[float], None]:
    """Kesilebilir uyku: `stop` verildiyse olay set edilir edilmez uyanır."""
    if stop is None:
        return time.sleep

    def sleep(seconds: float) -> None:
        stop.wait(seconds)

    return sleep


def check_linked_summoner(config: Config, lcu: LcuClient) -> Optional[bool]:
    """GÖREV 41 ön uyarı: LoL client'ta açık Riot hesabı, site hesabına BAĞLI mı?

    Backend, oturumla gönderilen maçta hesabın bağlı puuid'lerinden biri yoksa 403 verir
    ("Yalnız kendi oynadığın maçı gönderebilirsin."). Açık hesap bağlı değilse gönderim
    denenmeden önce uyarılır. Bilinmiyorsa (anahtar kurulumu, puuid listesi yok, LCU
    yanıt vermedi) None — uyarı yok. Hata akışı DURDURMAZ.
    """
    if not is_account_mode(config):
        return None
    linked = getattr(config.auth, "linked_puuids", None)
    if not linked:
        return None
    try:
        summoner = lcu.get_current_summoner() or {}
    except Exception as exc:  # noqa: BLE001 — uyarı yalnız yardımcıdır
        log.debug("Could not read the current summoner for the link check: %s", exc)
        return None
    puuid = summoner.get("puuid")
    if not puuid:
        return None
    if puuid in linked:
        return True
    name = summoner.get("gameName") or summoner.get("displayName") or "?"
    tag = summoner.get("tagLine")
    log.warning(msg("account.unlinked_summoner", riot_id=f"{name}#{tag}" if tag else name))
    return False


def run_backfill_command(
    config: Config,
    sender: AnySender,
    *,
    since: Optional[date] = None,
) -> BackfillStats:
    """`--backfill` / arayüzdeki "Maçları Tara".

    `LockfileNotFound` YUKARI FIRLATILIR: hata mesajını (client kapalı mı,
    LOL_DIR doğru mu) çağıran taraf kendi ortamına uygun biçimde gösterir.
    """
    info = read_lockfile(config.lol_dir)
    lcu = HttpLcuClient(info)
    try:
        check_linked_summoner(config, lcu)
        sender.send_heartbeat("lcu-connected")
        sender.flush_outbox()
        stats = run_backfill(config, lcu, sender, since=since)
        sender.send_heartbeat("backfill-done")
        return stats
    finally:
        lcu.close()


def run_first_setup_scan_command(
    config: Config,
    *,
    since: Optional[date] = None,
    today: Optional[date] = None,
) -> SetupScanResult:
    """İlk kurulum taramasının LİSTELEME adımı (GÖREV 36): hiçbir şey göndermez.

    Varsayılan pencere `backfill.first_setup_days` (yetişme penceresinden dar
    olmayan, en az 30 gün). `LockfileNotFound` yukarı fırlatılır.
    """
    if since is None:
        since = catchup_since(first_setup_days(config), today)
    info = read_lockfile(config.lol_dir)
    lcu = HttpLcuClient(info)
    try:
        return scan_first_setup(config, lcu, since=since)
    finally:
        lcu.close()


def run_first_setup_send_command(
    config: Config,
    router: GroupRouter,
    candidates: Sequence[SetupCandidate],
    group_id: str,
) -> BackfillStats:
    """Onay adımı: İŞARETLENEN adaylar kronolojik sırayla `group_id` grubuna (LCU gerekmez)."""
    stats = send_first_setup(config, router, candidates, group_id)
    router.send_heartbeat("first-setup-done")
    return stats


def run_key_setup_scan_command(
    config: Config,
    api_key: str,
    *,
    since: Optional[date] = None,
    today: Optional[date] = None,
) -> SetupScanResult:
    """"Yeni grup kurulumu (anahtarla)" — GÖREV 41. Önce anahtar doğrulanır (hatalı ya da
    grupta kapalıysa `KeySetupError`, LCU'ya hiç dokunulmaz), sonra ilk kurulum taramasının
    LİSTELEME adımı (gönderim YOK). Hesapla giriş gerektirmez."""
    check_setup_key(config, api_key)
    return run_first_setup_scan_command(config, since=since, today=today)


def run_key_setup_send_command(
    config: Config, api_key: str, candidates: Sequence[SetupCandidate]
) -> BackfillStats:
    """İşaretlenenleri anahtarla gönderir (outbox yok; 401 → `KeySetupError`)."""
    return send_first_setup_with_key(config, api_key, candidates)


def run_live_command(
    config: Config,
    sender: AnySender,
    *,
    stop: Optional[threading.Event] = None,
    on_status: Optional[StatusCallback] = None,
    on_match: Optional[MatchCallback] = None,
) -> None:
    """Canlı mod: client kapalıysa bekle, bağlantı koparsa yeniden bağlan.

    `stop` verilmezse döngü sonsuzdur (CLI davranışı; `KeyboardInterrupt` ile
    kesilir). Verildiğinde hem uyku hem canlı döngü kesilebilir olur — arayüzün
    "Durdur" düğmesi bunu kullanır.
    """
    sleep = _sleeper(stop)
    stopped: Callable[[], bool] = stop.is_set if stop is not None else (lambda: False)
    notify: StatusCallback = on_status or (lambda key: None)

    log.info("Live mode started (poll interval %.1fs)", config.poll_interval_s)
    lockfile_warned = False
    while not stopped():
        try:
            info = read_lockfile(config.lol_dir)
        except LockfileNotFound:
            if not lockfile_warned:
                log.info("LoL client appears closed (no lockfile), waiting...")
                lockfile_warned = True
            notify(STATUS_WAITING_CLIENT)
            sleep(LOCKFILE_WAIT_S)
            continue
        lockfile_warned = False

        lcu = HttpLcuClient(info)
        runner = LiveRunner(
            config, lcu, sender, sleep=sleep, should_stop=stopped, on_match=on_match
        )
        try:
            # GÖREV 13: bağlantı kurulur kurulmaz haber ver (yetişme uzun sürebilir;
            # panelde cihaz "ayakta" görünsün). Hata yutulur.
            notify(STATUS_CONNECTED)
            check_linked_summoner(config, lcu)
            sender.send_heartbeat("lcu-connected")
            # Her bağlantıda (ilk + yeniden) canlı döngüden ÖNCE sınırlı yetişme;
            # hata yutulur, canlı mod engellenmez (catchup.py).
            notify(STATUS_CATCHUP)
            run_catchup(config, lcu, sender)
            notify(STATUS_LIVE)
            runner.poll_forever()
        except LcuConnectionLost:
            log.info("LCU connection lost, will reconnect...")
            notify(STATUS_RECONNECTING)
            sleep(RECONNECT_WAIT_S)
        finally:
            lcu.close()

    log.info("Live mode stopped.")
    notify(STATUS_STOPPED)
