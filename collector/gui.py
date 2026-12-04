"""tkinter arayüzü — collector'ın çift tıklanan yüzü (GÖREV 16 Faz C; UI CHANGES madde 7).

Pencere ("Client" maketi, site paleti): üst çubuk (eğik kenarlı CANLI BAŞLAT/DURDUR · sekmeler
ANA SAYFA / MAÇLAR / GÜNLÜK · dil TR⇄EN · Ayarlar · hesap kutusu) · gövde (sayfa) · sağ panel
(GRUPLAR · BAĞLANTI · Çıkış yap). Kurulum/Ayarlar pencere İÇİNDE tek sayfalık formdur
(popup/diyalog zinciri yok); ilk açılışta (ayar ya da giriş yokken) o sayfa gelir.

Dosyalar: bu modül = denetleyici (olaylar, işler, hesap) + saf parçalar; `gui_model.py` = saf
görünüm kararları; `gui_views.py` = widget kurulumu; `gui_theme.py` = palet/yazı tipi/çizim.

Davranış (GÖREV 36/39/41'den, DEĞİŞMEDİ):
- Hesapla giriş TEK çalışma yoludur; token DPAPI'li dosyada, şifre SAKLANMAZ (alan okunur
  okunmaz temizlenir, log'a yazılmaz). Oturum düşerse (401) ana sayfada belirgin "yeniden giriş"
  durumu; koşan canlı iş varken bile yalnız hesap alanlarıyla yeniden giriş yapılabilir, token
  YERİNDE değişir ve canlı iş bekleyenleri kendisi gönderir.
- Canlı / Maçları Tara / İlk Kurulum Taraması / Yeni grup kurulumu (anahtarla) akışları ve iş
  parçacığı modeli (`post`/`pump`, `UiState`) aynıdır. İlk kurulum taraması seçici penceresi
  "listele → işaretle → onayla → gönder" akışını korur (yalnız yeni temaya boyandı).
- İş çalışırken Ayarlar kilitlidir; kapanışta koşan iş varsa onay sorulur.

Mimari kurallar (bilinçli sınırlar):
1. **tkinter YALNIZ `gui*.py` modüllerindedir** ve hiçbirinde modül düzeyinde İMPORT
   EDİLMEZ — import fonksiyon gövdelerindedir (AST testiyle kilitli). Böylece
   `import collector.gui` ekransız/tkinter'sız bir CI'da bile çalışır.
2. **İş mantığı burada yoktur.** Canlı döngü ve backfill `commands.py`'den, kurulum alan
   kuralları + `.env` yazımı `wizard.py`'den (CLI sihirbazıyla ORTAK) çağrılır.
3. **İşler arka plan thread'inde**, aynı anda TEK iş. Worker thread'ler widget'a DOKUNMAZ:
   log satırları ve geri çağrılar kuyruklara yazılır, `root.after` ile tüketilir.
"""

from __future__ import annotations

import copy
import dataclasses
import logging
import os
import queue
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from . import __version__
from . import account as account_mod
from . import dpi
from . import gui_model as model
from . import history
from . import selfupdate
from .account import (
    AccountContext,
    AccountError,
    AccountSession,
    AccountStore,
    AuthState,
    ProtectorUnavailable,
)
from .backfill import BackfillStats, SetupCandidate, SetupScanResult, first_setup_days
from .commands import (
    run_backfill_command,
    run_first_setup_scan_command,
    run_first_setup_send_command,
    run_key_setup_scan_command,
    run_key_setup_send_command,
    run_live_command,
)
from .config import (
    ACCOUNT_REQUIRED_ENV_KEYS,
    Config,
    app_dir,
    find_env_file,
    is_frozen,
    load_config,
)
from .groups import (
    GroupError,
    GroupRouter,
    GroupSettings,
    account_outbox_root,
    account_settings,
    legacy_outbox_count,
    orphan_outbox_counts,
)
from .i18n import get_language, msg, persist_language, set_language
from .keysetup import KeySetupError
from .lockfile import LockfileNotFound
from .updates import RELEASES_PAGE_URL, UpdateInfo, check_for_update
from .wizard import (
    DEFAULT_BACKEND_URL,
    check_lol_dir,
    detect_lol_dir,
    existing_settings,
    hostname_client_id,
    save_settings,
)

log = logging.getLogger("collector.gui")

#: Log kuyruğu üst sınırı — dolarsa satır DÜŞÜRÜLÜR (collector asla beklemez).
LOG_QUEUE_SIZE = 5000
#: Text widget'ında tutulan azami satır (üstten kırpılır).
MAX_LOG_LINES = 1500
#: Kuyruk tüketim aralığı (ms) ve tek turda alınacak azami satır.
PUMP_INTERVAL_MS = 150
PUMP_BATCH = 400
#: Kaç pompa turunda bir (≈1.2 sn) client/outbox/geçmiş durumu yoklanır.
PERIODIC_EVERY = 8

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
LOG_DATEFMT = "%H:%M:%S"

# --- iş kimlikleri (düğme durumları ve i18n anahtarları bunlara bağlı) ---
JOB_LIVE = "live"
JOB_BACKFILL = "backfill"
JOB_SETTINGS = "settings"
JOB_FIRST_SETUP = "first_setup"
#: GÖREV 41: "Yeni grup kurulumu (anahtarla)" — gelişmiş seçenek (Ayarlar sayfasının altında).
JOB_KEY_SETUP = "key_setup"
JOBS = (JOB_LIVE, JOB_BACKFILL, JOB_FIRST_SETUP, JOB_KEY_SETUP, JOB_SETTINGS)
#: GÖREV 39: düğmesi olmayan kısa işler (giriş sonrası outbox gönderimi, çıkış).
JOB_SYNC = "sync"
JOB_LOGOUT = "logout"
#: Kendi kendini güncelleme (CHANGE_REQUESTS 2026-12-04): indirme sürerken diğer işler kilitli.
JOB_UPDATE = "update"
#: Güncelleme indirmesinin ilerlemesi en sık bu kadar baytta bir arayüze gönderilir.
UPDATE_PROGRESS_STEP = 256 * 1024
#: "Yeniden başlatılıyor" görünür kalsın diye pencere bu kadar sonra kapanır (ms).
UPDATE_RESTART_DELAY_MS = 900


# --------------------------------------------------------------------------- #
# Saf parçalar (tkinter YOK — testler bunları ekransız koşturur)
# --------------------------------------------------------------------------- #


class QueueLogHandler(logging.Handler):
    """Logging kayıtlarını thread-safe kuyruğa yazar; arayüz kuyruğu tüketir.

    Kuyruk dolarsa satır sessizce düşürülür: log yazımı HİÇBİR koşulda
    collector'ın iş thread'ini bloklamaz ya da hata fırlatmaz.
    """

    def __init__(self, sink: "queue.Queue[str]", level: int = logging.INFO):
        super().__init__(level)
        self.sink = sink
        self.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=LOG_DATEFMT))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.sink.put_nowait(self.format(record))
        except Exception:  # noqa: BLE001 — queue.Full dahil her şey yutulur
            pass


def drain_queue(source: "queue.Queue[Any]", limit: int = PUMP_BATCH) -> list[Any]:
    """Kuyruktan en fazla `limit` öğe alır (boşsa boş liste; asla bloklamaz)."""
    items: list[Any] = []
    for _ in range(max(0, limit)):
        try:
            items.append(source.get_nowait())
        except queue.Empty:
            break
    return items


def excess_lines(total: int, maximum: int = MAX_LOG_LINES) -> int:
    """Log alanında `maximum` satırı aşan (üstten silinecek) satır sayısı."""
    return max(0, total - maximum)


class UiState:
    """Düğme durumlarının tek kaynağı: aynı anda TEK iş çalışır.

    Canlı mod tek istisnadır — koşarken kendi düğmesi "Durdur" olarak AÇIK
    kalır (durdurma isteği gönderildikten sonra o da kilitlenir), diğer tüm
    düğmeler kilitlidir. Ayarlar sayfası açıkken (`JOB_SETTINGS`) de işler kilitlidir.
    """

    def __init__(self) -> None:
        self.active: Optional[str] = None
        self.stopping = False

    @property
    def busy(self) -> bool:
        return self.active is not None

    def can_start(self, job: str) -> bool:
        return self.active is None

    def start(self, job: str) -> None:
        if self.active is not None:
            raise RuntimeError(f"already running: {self.active}")
        self.active = job
        self.stopping = False

    def finish(self) -> None:
        self.active = None
        self.stopping = False

    def request_stop(self) -> bool:
        """Canlı mod koşuyorsa durdurma isteğini işaretler; işaretlediyse True."""
        if self.active != JOB_LIVE or self.stopping:
            return False
        self.stopping = True
        return True

    def button_enabled(self, job: str) -> bool:
        if self.active is None:
            return True
        return job == JOB_LIVE and self.active == JOB_LIVE and not self.stopping

    def button_states(self) -> dict[str, bool]:
        return {job: self.button_enabled(job) for job in JOBS}

    def live_button_key(self) -> str:
        return "gui.btn.live_stop" if self.active == JOB_LIVE else "gui.btn.live_start"

    def groups_enabled(self) -> bool:
        """Grup seçimi yalnız boştayken açıktır: koşan iş (canlı dahil) kendi grup anlık
        görüntüsüyle çalışır, yarıda değişen profil listesi görmez."""
        return self.active is None


# --- iş özetleri (dry-run onayında ve bitişte gösterilir) ------------------- #


#: GÖREV 41: gönderim sonuçlarının gösterim sırası (`BackfillStats.results` anahtarları).
RESULT_ORDER = ("pending", "approved", "rejected", "sent", "refused", "queued")


def format_results(results: dict[str, int]) -> str:
    """`3 onay bekliyor, 1 işlendi` — boşsa boş metin."""
    parts = [
        msg(f"gui.result.{key}", count=results[key])
        for key in RESULT_ORDER
        if results.get(key)
    ]
    return ", ".join(parts)


def format_backfill_summary(stats: BackfillStats) -> str:
    text = msg(
        "gui.summary.backfill",
        scanned=stats.scanned,
        customs=stats.customs,
        sent=stats.sent,
        errors=len(stats.errors),
    )
    results = format_results(stats.results)
    return f"{text} ({results})" if results else text


def format_duration(seconds: int) -> str:
    return model.duration_text(seconds)


def format_played_at(played_at: str, *, local: bool = True) -> str:
    """`2026-11-08T18:14:00Z` → `2026-11-08 21:14` (varsayılan: bilgisayarın saat dilimi)."""
    try:
        moment = datetime.fromisoformat(str(played_at).replace("Z", "+00:00"))
    except ValueError:
        return str(played_at)
    if local:
        moment = moment.astimezone()
    return moment.strftime("%Y-%m-%d %H:%M")


def format_setup_row(candidate: SetupCandidate, *, local: bool = True) -> str:
    """İlk kurulum listesinin bir satırı: tarih · süre · oyuncu adları (takım takım)."""
    return msg(
        "gui.first_setup.row",
        date=format_played_at(candidate.played_at, local=local),
        duration=format_duration(candidate.duration_s),
        team1=", ".join(name for team, name in candidate.players if team == 100),
        team2=", ".join(name for team, name in candidate.players if team != 100),
    )


def pick_candidates(
    candidates: Sequence[SetupCandidate], ticked: Sequence[bool]
) -> list[SetupCandidate]:
    """Yalnız İŞARETLENEN adaylar (gönderim sırası `send_first_setup`'ta kronolojiktir)."""
    return [candidate for candidate, flag in zip(candidates, ticked) if flag]


def make_sender(config: Config, groups: GroupSettings) -> Any:
    """Hesap modunda her zaman `GroupRouter` (grup listesinin anlık görüntüsüyle)."""
    return GroupRouter(config, copy.deepcopy(groups))


def is_configured() -> bool:
    """Ayar var mı? (`.env` ya da zorunlu ortam değişkenleri.) Yoksa ilk açılış formu."""
    return find_env_file() is not None or all(
        os.environ.get(key) for key in ACCOUNT_REQUIRED_ENV_KEYS
    )


def tkinter_available() -> bool:
    """tkinter import edilebiliyor mu? (Windows exe'de her zaman evet.)"""
    try:
        import tkinter  # noqa: F401
    except Exception:  # noqa: BLE001 — ImportError + egzotik kurulum hataları
        return False
    return True


# --------------------------------------------------------------------------- #
# Pencere
# --------------------------------------------------------------------------- #


class CollectorApp:
    """Ana pencere denetleyicisi. Widget'ları `gui_views` kurar; olaylar burada işlenir."""

    JOB_LIVE = JOB_LIVE
    JOB_BACKFILL = JOB_BACKFILL
    JOB_FIRST_SETUP = JOB_FIRST_SETUP
    JOB_KEY_SETUP = JOB_KEY_SETUP
    JOB_SETTINGS = JOB_SETTINGS

    def __init__(
        self,
        root: Any = None,
        *,
        update_checker: Callable[..., Optional[UpdateInfo]] = check_for_update,
        open_url: Callable[[str], Any] = webbrowser.open,
        account_store: Optional[AccountStore] = None,
        account_transport: Any = None,
        lol_dir_detector: Callable[[], tuple[Optional[Path], Optional[str]]] = detect_lol_dir,
        ask_directory: Optional[Callable[[str], str]] = None,
        frozen: Callable[[], bool] = is_frozen,
        update_http: Optional[selfupdate.HttpGet] = None,
        update_launcher: Optional[selfupdate.Launcher] = None,
        update_exe: Optional[Path] = None,
    ):
        import tkinter as tk

        from . import gui_theme

        self._update_checker = update_checker
        self._open_url = open_url
        self._detect_lol_dir = lol_dir_detector
        self._ask_directory = ask_directory
        # --- kendi kendini güncelleme (enjekte edilebilir: testler ağa/gerçek exe'ye dokunmaz) ---
        self._frozen = frozen
        self._update_http = update_http or selfupdate.urllib_get
        self._update_launcher = update_launcher or selfupdate.default_launcher
        self._update_exe = update_exe
        self.update_phase = model.UPDATE_NONE
        self._update_note: Optional[str] = None
        self._update_error: Optional[str] = None
        self._update_progress: tuple[int, Optional[int]] = (0, None)
        self._update_cancel: Optional[threading.Event] = None
        # --- GÖREV 39: hesap durumu ---
        self.store = account_store if account_store is not None else AccountStore()
        self._account_transport = account_transport  # testler: httpx.MockTransport
        self.session: Optional[AccountSession] = None
        self.auth: Optional[AuthState] = None
        #: Hesap/anahtar eklenmemiş ham config (hesap modunda `self.config` = bu + auth).
        self.base_config: Optional[Config] = None
        self._login_busy = False

        self.log_queue: "queue.Queue[str]" = queue.Queue(maxsize=LOG_QUEUE_SIZE)
        self.ui_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.state = UiState()
        self.stop_event = threading.Event()
        self.config: Optional[Config] = None
        self.groups: Optional[GroupSettings] = None
        self._status_key = "idle"
        self._last_match: Optional[str] = None

        # --- görünüm durumu ---
        self.page = model.PAGE_HOME
        #: Adımlı kurulumun kipi + etkin adımı (değerler widget'larda; `gui_model.SetupFlow`).
        self.flow = model.SetupFlow()
        self.form_errors: dict[str, str] = {}
        self.form_warnings: dict[str, str] = {}
        self.form_message = ""
        self.login_note = ""
        self.server = model.SERVER_UNKNOWN
        self.update_info: Optional[UpdateInfo] = None
        self.update_checked = False
        self._pending = 0
        self._tick = 0
        self._history: list[history.HistoryEntry] = []
        self._history_mark: Any = None

        self.root = root if root is not None else tk.Tk()
        self.root.title(msg("gui.title", version=__version__))
        # DPI: ölçek kökten BİR KEZ okunur; bütün piksel ölçüleri `gui_theme.px` ile çarpılır.
        # Pencere ekrandan büyük açılmaz (ölçeklenmiş hedef ile kullanılabilir alanın küçüğü).
        factor = gui_theme.install_scale(self.root)
        size, minimum = gui_theme.window_geometry(factor, dpi.work_area() or self._screen_area())
        self.root.geometry("{}x{}".format(*size))
        self.root.minsize(*minimum)
        self.root.configure(bg=gui_theme.BG)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        # Enter = kurulumda İleri / bitir (yalnız ana pencerenin widget'larında; seçici
        # penceresi ayrı bir Toplevel olduğu için etkilenmez)
        self.root.bind("<Return>", self.on_setup_enter)
        self.fonts = gui_theme.Fonts(self.root)
        self.container: Any = None
        self._build()

        self.log_handler = QueueLogHandler(self.log_queue)
        logging.getLogger().addHandler(self.log_handler)
        self.render()

    def _screen_area(self) -> Optional[tuple[int, int]]:
        """Windows dışı yedek: ekran boyutu (görev çubuğu payı düşülerek)."""
        from . import gui_theme

        try:
            return (int(self.root.winfo_screenwidth()),
                    int(self.root.winfo_screenheight()) - gui_theme.px(48))
        except Exception:  # noqa: BLE001
            return None

    @property
    def setup_mode(self) -> str:
        return self.flow.mode

    # ------------------------------------------------------------------ #
    # Kurulum / yeniden kurulum (dil değişince)
    # ------------------------------------------------------------------ #

    def _build(self) -> None:
        import tkinter as tk

        from . import gui_theme, gui_views

        self.container = tk.Frame(self.root, bg=gui_theme.BG)
        self.container.pack(fill="both", expand=True)
        self.views = gui_views.build(self, self.container)
        pages = self.views["pages"]
        self.log_text = pages[model.PAGE_LOG].text
        self.setup_view = pages[model.PAGE_SETUP]
        top, home = self.views["top"], pages[model.PAGE_HOME]
        self.buttons: dict[str, Any] = {
            JOB_LIVE: top.live,
            JOB_BACKFILL: home.backfill,
            JOB_FIRST_SETUP: home.first_setup,
            JOB_KEY_SETUP: self.setup_view.key_setup,
            JOB_SETTINGS: top.settings,
        }

    def _rebuild(self) -> None:
        """Bütün metinleri yeni dilde yeniden kurar; log, girilen değerler (şifre dahil — yalnız
        bu yerel değişkende, bellekte) ve kurulumun etkin adımı (`self.flow`) korunur."""
        try:
            log_content = self.log_text.get("1.0", "end-1c")
            form = self.setup_view.values()
        except Exception:  # noqa: BLE001
            log_content, form = "", {}
        try:
            self.container.destroy()
        except Exception:  # noqa: BLE001
            pass
        # eski görünümler (widget'lar + döngüleri) burada, arayüz iş parçacığında bırakılır
        self.views = self.buttons = self.log_text = self.setup_view = self.container = None
        _collect_on_main_thread()
        self._build()
        if log_content:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", log_content + "\n")
            self.log_text.configure(state="disabled")
            self.log_text.see("end")
        for name, value in form.items():
            self.setup_view.set_value(name, value)
        form = {}
        if self.page == model.PAGE_SETUP and not form.get(model.FIELD_LOL_DIR):
            self.form_warnings[model.FIELD_LOL_DIR] = msg("gui.setup.lol_not_found")
        self.render()

    # ------------------------------------------------------------------ #
    # Görünüm için sorgular (gui_views bunları okur)
    # ------------------------------------------------------------------ #

    @property
    def signed_in(self) -> bool:
        return self.session is not None and self.auth is not None

    @property
    def expired(self) -> bool:
        return bool(self.auth is not None and self.auth.expired)

    @property
    def login_busy(self) -> bool:
        return self._login_busy

    def needs_login(self) -> bool:
        return not self.signed_in or self.expired

    def current_headline(self) -> model.Headline:
        return model.headline(
            self._status_key,
            configured=self.base_config is not None,
            signed_in=self.signed_in,
            expired=self.expired,
            has_groups=bool(self.groups and self.groups.profiles),
        )

    def settings_enabled(self) -> bool:
        return self.state.button_enabled(JOB_SETTINGS) and self.page != model.PAGE_SETUP

    def status_action_enabled(self) -> bool:
        """Durum başlığının "Ayarlara git / Yeniden giriş yap" düğmesi: iş koşarken yalnız
        yeniden giriş (hesap alanları) açılabilir."""
        return not self.state.busy or self.expired

    def job_button_enabled(self, job: str) -> bool:
        return self.state.button_enabled(job) and self.page != model.PAGE_SETUP

    def groups_selectable(self) -> bool:
        return self.state.groups_enabled() and self.page != model.PAGE_SETUP

    def logout_enabled(self) -> bool:
        return self.session is not None and self.state.active in (None, JOB_SETTINGS) \
            and not self._login_busy

    def key_setup_enabled(self) -> bool:
        return (self.base_config is not None and self.state.active in (None, JOB_SETTINGS)
                and self.setup_mode == model.SETUP_SETTINGS and not self._login_busy)

    def history_path(self) -> Path:
        base = self.base_config
        return base.history_path if base is not None else app_dir() / history.HISTORY_FILE_NAME

    def _ensure_history(self) -> None:
        path = self.history_path()
        try:
            mtime = path.stat().st_mtime_ns if path.exists() else None
        except OSError:
            mtime = None
        mark = (str(path), mtime, history.revision())
        if mark != self._history_mark:
            self._history_mark = mark
            self._history = history.load(path)

    def card_views(self, *, limit: Optional[int]) -> list[model.CardView]:
        self._ensure_history()
        entries = self._history if limit is None else self._history[:limit]
        return [model.card_view(entry) for entry in entries]

    def connection_rows(self) -> list[model.ConnectionRow]:
        return model.connection_rows(
            client_open=model.client_running(self.base_config.lol_dir if self.base_config
                                             else None),
            server=self.server,
            expired=self.expired,
            pending=self._pending,
            version=__version__,
            update_version=self.update_info.version if self.update_info else None,
            update_checked=self.update_checked,
        )

    # ------------------------------------------------------------------ #
    # Çizim
    # ------------------------------------------------------------------ #

    def render(self) -> None:
        """Görünen her şeyi güncel durumdan yeniden çizer (yalnız arayüz thread'i)."""
        from . import gui_views

        try:
            gui_views.show_page(self.views, self.page)
            self.views["top"].render()
            self.views["sidebar"].render()
            for view in self.views["pages"].values():  # gizli sayfalar da güncel kalır
                view.render()
        except Exception:  # noqa: BLE001 — pencere kapanırken widget yok olabilir
            log.debug("render failed", exc_info=True)

    # eski adlar (iş akışları bunları çağırır)
    def refresh_buttons(self) -> None:
        self.render()

    def refresh_groups(self) -> None:
        self.render()

    def render_account_area(self) -> None:
        self.render()

    def _refresh_counts(self) -> None:
        pending = self._account_pending_count()
        if self.base_config is not None:
            try:
                pending += legacy_outbox_count(self.base_config)
            except Exception:  # noqa: BLE001
                pass
        self._pending = pending

    # ------------------------------------------------------------------ #
    # Gezinme
    # ------------------------------------------------------------------ #

    def on_tab(self, page: str) -> None:
        if self.page == model.PAGE_SETUP or page not in model.TABS:
            return
        self.page = page
        self.render()

    def on_toggle_language(self) -> None:
        """TR ⇄ EN: anında yeniden çizim; seçim `.env`'e (varsa) kalıcı yazılır — yoksa
        bellekte kalır ve kurulum formu kaydedilince `.env`'e girer."""
        new = "en" if get_language() == "tr" else "tr"
        set_language(new)
        env = find_env_file()
        if env is not None:
            try:
                persist_language(new, env)
            except OSError as exc:
                log.warning("Could not save the language: %s", type(exc).__name__)
        try:
            self.root.title(msg("gui.title", version=__version__))
        except Exception:  # noqa: BLE001
            pass
        self.form_errors, self.form_warnings = {}, {}
        self.form_message = ""
        self.login_note = ""
        self._rebuild()

    def on_settings(self) -> None:
        """Üst çubuktaki Ayarlar: iş koşarken kilitli; akış dolu alanlarla 1. adımdan açılır."""
        if not self.settings_enabled():
            return
        self.open_setup(explicit=True)

    def on_settings_from_status(self) -> None:
        """Durum başlığındaki düğme. Oturum düşmüşse "Yeniden giriş yap" doğrudan 3. adımı
        (yalnız hesap alanları) açar — iş koşarken de. Diğer durumlarda (ayar/giriş yok) akış
        kendiliğinden doğru adımda açılır."""
        if self.expired:
            self.open_setup(relogin=True)
        elif not self.state.busy:
            self.open_setup()

    def open_setup(self, *, relogin: bool = False, explicit: bool = False) -> bool:
        """Adımlı kurulumu açar. `explicit` = Ayarlar düğmesi (1. adımdan); değilse ayar varken
        doğrudan hesap adımı (bkz. `gui_model.start_step`)."""
        if self.page == model.PAGE_SETUP:
            return False
        if relogin:
            if not (self.signed_in and self.expired):
                return False
            mode = model.SETUP_RELOGIN
        else:
            if not self.state.can_start(JOB_SETTINGS):
                return False
            self.state.start(JOB_SETTINGS)
            mode = model.setup_mode_for(configured=self.base_config is not None, busy=False)
        self.flow = model.SetupFlow.open(mode, explicit=explicit)
        self.form_errors, self.form_warnings = {}, {}
        self.form_message = ""
        self._fill_setup_form()
        self.page = model.PAGE_SETUP
        self.render()
        self._focus_step()
        return True

    def _focus_step(self) -> None:
        try:
            self.setup_view.focus_step()
        except Exception:  # noqa: BLE001
            pass

    # --- adımlar arası gezinme ---

    def _signed_backend(self) -> Optional[str]:
        return (self.session.backend_url or None) if self.signed_in else None

    def on_setup_primary(self) -> None:
        """Alttaki ana düğme: son adımda bitir, öncekilerde İleri."""
        if self.flow.is_last:
            self.on_setup_save()
        else:
            self.on_setup_next()

    def on_setup_enter(self, _event: Any = None) -> None:
        if self.page == model.PAGE_SETUP and not self._login_busy:
            self.on_setup_primary()

    def on_setup_next(self) -> bool:
        """İleri: YALNIZ etkin adımın doğrulaması; hata varsa alanın altında yazar ve adım
        değişmez. Girilen değerler widget'larda kalır (geri dönünce kaybolmaz)."""
        if self._login_busy or self.page != model.PAGE_SETUP or self.flow.is_last:
            return False
        step = self.flow.step
        result = model.validate_step(step, self.setup_view.values(),
                                     need_login=self.needs_login(),
                                     signed_in_backend=self._signed_backend())
        fields = model.STEP_FIELDS[step]
        self.form_errors = dict(result.errors)
        self.form_warnings = {k: v for k, v in self.form_warnings.items() if k not in fields}
        self.form_warnings.update(result.warnings)
        self.form_message = ""
        if result.errors:
            self.render()
            return False
        self.flow.advance()
        self.render()
        self._focus_step()
        return True

    def on_setup_back(self) -> None:
        if self._login_busy or not self.flow.back():
            return
        self.form_errors, self.form_message = {}, ""
        self.render()
        self._focus_step()

    def on_setup_step(self, step: int) -> None:
        """İlerleme çubuğunda tamamlanmış bölmeye tıklama (ileri adıma gidilemez)."""
        if self._login_busy or not self.flow.go_to(step):
            return
        self.form_errors, self.form_message = {}, ""
        self.render()
        self._focus_step()

    def close_setup(self) -> None:
        if self.page != model.PAGE_SETUP:
            return
        if self.state.active == JOB_SETTINGS:
            self.state.finish()
        try:
            self.setup_view.clear_password()
        except Exception:  # noqa: BLE001
            pass
        self.form_errors, self.form_warnings = {}, {}
        self.form_message = ""
        self.page = model.PAGE_HOME
        self.render()

    def _fill_setup_form(self) -> None:
        """Form ön-doldurma: geçerli ayar → `.env` → varsayılanlar; LoL klasörü yoksa
        otomatik aranır (bulunamazsa alanın altında açık uyarı)."""
        base = self.base_config
        existing = existing_settings(find_env_file())
        lol_dir = str(base.lol_dir) if base is not None else (existing.get("LOL_DIR") or "")
        if not lol_dir:
            try:
                detected, _source = self._detect_lol_dir()
            except Exception:  # noqa: BLE001 — arama asla formu düşürmez
                detected = None
            if detected is not None:
                lol_dir = str(detected)
            else:
                self.form_warnings[model.FIELD_LOL_DIR] = msg("gui.setup.lol_not_found")
        client_id = (base.client_id if base is not None else existing.get("CLIENT_ID")) \
            or hostname_client_id()
        backend = (base.backend_url if base is not None else existing.get("BACKEND_URL")) \
            or DEFAULT_BACKEND_URL
        view = self.setup_view
        view.set_value(model.FIELD_LOL_DIR, lol_dir)
        view.set_value(model.FIELD_CLIENT_ID, client_id)
        view.set_value(model.FIELD_BACKEND, backend)
        if not view.values().get(model.FIELD_EMAIL) and self.session is not None:
            view.set_value(model.FIELD_EMAIL, self.session.email)
        view.clear_password()

    def on_setup_cancel(self) -> None:
        if self._login_busy or self.setup_mode == model.SETUP_FIRST:
            return
        self.close_setup()

    def on_browse(self) -> None:
        current = self.setup_view.values().get(model.FIELD_LOL_DIR, "")
        ask = self._ask_directory
        if ask is None:
            from tkinter import filedialog

            def ask(initial: str) -> str:
                return filedialog.askdirectory(parent=self.root, initialdir=initial or None,
                                               mustexist=True) or ""

        chosen = ask(current)
        if not chosen:
            return
        chosen = os.path.normpath(chosen)
        self.setup_view.set_value(model.FIELD_LOL_DIR, chosen)
        checked = check_lol_dir(chosen)
        self.form_errors.pop(model.FIELD_LOL_DIR, None)
        self.form_warnings.pop(model.FIELD_LOL_DIR, None)
        if checked.error:
            self.form_errors[model.FIELD_LOL_DIR] = msg(checked.error,
                                                        path=checked.path).strip()
        elif checked.warning:
            self.form_warnings[model.FIELD_LOL_DIR] = msg("gui.setup.lol_no_marker")
        self.render()

    def on_setup_save(self) -> None:
        """Son adımın bitir düğmesi (GİRİŞ YAP VE BİTİR / KAYDET / GİRİŞ YAP): bütün adımları
        doğrula (hatalı adım varsa ona dönülür) → `.env` yaz (wizard.save_settings, CLI ile
        ortak) → gerekiyorsa arka planda giriş. Şifre alanı HEMEN temizlenir, log'a yazılmaz."""
        if self._login_busy or self.page != model.PAGE_SETUP:
            return
        values = self.setup_view.values()
        password = values.get(model.FIELD_PASSWORD, "")
        self.setup_view.clear_password()
        need_login = self.needs_login()
        relogin = self.setup_mode == model.SETUP_RELOGIN
        result = model.validate_setup_form(values, need_login=need_login,
                                           signed_in_backend=self._signed_backend())
        errors = result.errors
        if relogin:
            errors = {k: v for k, v in errors.items() if k in model.relogin_only_fields()}
        self.form_errors = errors
        self.form_warnings = {} if relogin else result.warnings
        self.form_message = ""
        if errors:
            invalid = model.first_invalid_step(errors)
            if invalid is not None and invalid != self.flow.step:
                self.flow.step = invalid  # hatalı adım gösterilir (ileri atlama yok: < bitiş)
            self.render()
            return
        if not relogin:
            target = find_env_file() or (app_dir() / ".env")
            try:
                save_settings(
                    target,
                    backend_url=result.cleaned[model.FIELD_BACKEND],
                    lol_dir=result.cleaned[model.FIELD_LOL_DIR],
                    client_id=result.cleaned[model.FIELD_CLIENT_ID],
                )
            except OSError as exc:
                self.form_message = msg("gui.setup.error.save", error=type(exc).__name__)
                self.render()
                return
            self.append_log(msg("gui.setup.saved", path=target))
            self.reload_config(check_backend=False)
            if self.base_config is None:
                self.form_message = msg("gui.need_setup")
                self.render()
                return
        if need_login:
            label = result.cleaned.get(model.FIELD_CLIENT_ID) or (
                self.base_config.client_id if self.base_config else "")
            self._start_login(result.cleaned[model.FIELD_EMAIL], password, label)
        else:
            self.close_setup()

    # ------------------------------------------------------------------ #
    # Hesap (GÖREV 39/41)
    # ------------------------------------------------------------------ #

    def _start_login(self, email: str, password: str, label: str) -> None:
        """Giriş: ağ çağrısı arka planda. Şifre yalnız bu çağrının yerel değişkenindedir."""
        base = self.base_config
        if base is None:
            return
        self._login_busy = True
        self.login_note = msg("gui.login.working")
        self.render()
        previous = self.session
        store = self.store
        transport = self._account_transport

        def work() -> None:
            try:
                session, info = account_mod.login(
                    base.backend_url, email, password, label,
                    store=store, previous=previous, transport=transport,
                )
            except AccountError as exc:
                text = exc.message()
                self.post(lambda: self._login_failed(text))
                return
            except ProtectorUnavailable:
                self.post(lambda: self._login_failed(msg("account.error.storage")))
                return
            except Exception as exc:  # noqa: BLE001 — beklenmeyen: tür adı yeter (gövde yok)
                log.error("Sign-in failed: %s", type(exc).__name__)
                name = type(exc).__name__
                self.post(lambda: self._login_failed(msg("account.error.unexpected", status=name)))
                return
            self.post(lambda: self._login_succeeded(session, info is not None))

        threading.Thread(target=work, daemon=True, name="collector-login").start()

    def _login_failed(self, text: str) -> None:
        self._login_busy = False
        self.login_note = ""
        self.form_message = text
        self.append_log(text)
        self.render()

    def _login_succeeded(self, session: AccountSession, groups_fresh: bool) -> None:
        self._login_busy = False
        self.server = model.SERVER_OK
        if self.page == model.PAGE_SETUP:
            self.close_setup()
        self.signed_in_with(session, groups_fresh)

    def _new_auth(self, session: AccountSession) -> AuthState:
        auth = AuthState(session.token, store=self.store)
        auth.linked_puuids = frozenset(session.puuids)
        auth.add_listener(lambda: self.post(self.on_session_expired))
        return auth

    def signed_in_with(self, session: AccountSession, groups_fresh: bool = True) -> None:
        """Başarılı girişten sonra (arayüz thread'i). Oturum varsa token YERİNDE değişir:
        koşan canlı iş yeni token'ı hemen kullanır ve bekleyenleri kendisi gönderir."""
        self._login_busy = False
        was_account = self.auth is not None
        self.session = session
        if self.auth is not None:
            self.auth.replace_token(session.token)
            self.auth.linked_puuids = frozenset(session.puuids)
        else:
            self.auth = self._new_auth(session)
        if self.base_config is not None:
            self.config = dataclasses.replace(self.base_config, auth=self.auth)
        self.groups = account_settings(session.groups, session.selected)
        self.login_note = ""
        self.append_log(msg("gui.account.signed_in", email=session.email))
        if not groups_fresh:
            self.append_log(msg("gui.account.offline", problem="auth/me"))
        self.render()
        self._warn_account_outbox()
        if self.state.busy:
            if not was_account:
                self.append_log(msg("gui.account.restart_job"))
            return  # koşan canlı iş outbox'ı kendi turunda boşaltır
        self.flush_pending()

    def flush_pending(self) -> None:
        """Girişten sonra bekleyen kayıtları hemen gönderir: hesap outbox'ı + (GÖREV 41)
        anahtar modundan kalanlar (hesabın grupları üzerinden yönlendirilerek)."""
        config = self.config
        if config is None or self.groups is None or not self.groups.profiles:
            return
        if not any(account_outbox_root(config).glob("*/*.json")) and not legacy_outbox_count(
            config
        ):
            return
        self.start_job(
            JOB_SYNC, lambda: self._with_sender(config, lambda sender: sender.flush_outbox())
        )

    def on_session_expired(self) -> None:
        """401 alındı (arayüz thread'i): ana sayfada belirgin "yeniden giriş" durumu; işler sürer."""
        self.append_log(msg("gui.account.expired"))
        self.login_note = msg("gui.account.expired")
        self.render()

    def refresh_account_async(self) -> None:
        """Kayıtlı girişle `auth/me` (arka planda); gruplar gelince liste güncellenir."""
        session, auth, base = self.session, self.auth, self.base_config
        if session is None or auth is None or base is None:
            return
        transport = self._account_transport

        def work() -> None:
            context = AccountContext(session=session, auth=auth)
            try:
                context.info = account_mod.fetch_me(base.backend_url, auth.token,
                                                    transport=transport)
            except account_mod.SessionExpired:
                self.post(lambda: self._set_server(model.SERVER_OK))
                auth.mark_expired()  # dinleyici "yeniden giriş" durumunu açar
                return
            except AccountError as exc:
                problem = exc.message()
                self.post(lambda: self._set_server(model.SERVER_DOWN))
                self.post(lambda: self.append_log(msg("gui.account.offline", problem=problem)))
                return
            self.post(lambda: self._account_refreshed(context))

        threading.Thread(target=work, daemon=True, name="collector-account").start()

    def _set_server(self, value: str) -> None:
        self.server = value
        self.render()

    def _account_refreshed(self, context: AccountContext) -> None:
        self.server = model.SERVER_OK
        if self.session is not context.session or context.info is None:
            return  # bu arada çıkış/yeniden giriş yapıldı
        account_mod.apply_info(self.session, context.info)
        if self.auth is not None:
            self.auth.linked_puuids = frozenset(self.session.puuids)
        try:
            self.store.save(self.session)
        except Exception as exc:  # noqa: BLE001 — önbellek yazılamasa da akış sürer
            log.debug("Could not update the saved account groups: %s", type(exc).__name__)
        if self.state.groups_enabled():
            self.groups = account_settings(self.session.groups, self.session.selected)
        self.render()

    def _warn_account_outbox(self) -> None:
        if self.base_config is None:
            return
        pending = legacy_outbox_count(self.base_config)
        if pending:
            self.append_log(msg("gui.account.legacy_outbox", count=pending))

    def _account_pending_count(self) -> int:
        if self.base_config is None:
            return 0
        try:
            return sum(1 for p in account_outbox_root(self.base_config).glob("*/*.json"))
        except OSError:
            return 0

    def on_logout(self) -> None:
        if self.session is None:
            return
        if not self.logout_enabled():
            self.append_log(msg("gui.account.busy"))
            return
        question = msg("gui.account.logout_question", email=self.session.email)
        pending = self._account_pending_count()
        if pending:
            question += msg("gui.account.logout_pending", count=pending)
        if not self._ask_yes_no(msg("gui.account.logout_title"), question):
            return
        self.close_setup()
        store, transport = self.store, self._account_transport

        def done(_result: Any) -> None:
            self.session = None
            self.auth = None
            self.groups = None
            self.server = model.SERVER_UNKNOWN
            self.append_log(msg("gui.account.logged_out"))
            self.reload_config()
            self.open_setup()

        self.start_job(
            JOB_LOGOUT, lambda: account_mod.logout(store, transport=transport), on_done=done
        )

    # ------------------------------------------------------------------ #
    # Arayüz yardımcıları (yalnız arayüz thread'inden çağrılır)
    # ------------------------------------------------------------------ #

    def append_log(self, line: str) -> None:
        try:
            self.log_text.configure(state="normal")
            self.log_text.insert("end", line.rstrip("\n") + "\n")
            total = int(self.log_text.index("end-1c").split(".")[0])
            extra = excess_lines(total)
            if extra:
                self.log_text.delete("1.0", f"{extra + 1}.0")
            self.log_text.configure(state="disabled")
            self.log_text.see("end")
        except Exception:  # noqa: BLE001 — pencere kapanırken widget yok olabilir
            pass

    def set_status(self, status_key: str) -> None:
        self._status_key = status_key
        self.render()

    def set_last_match(self, game_id: str) -> None:
        """Canlı modda maç işlendi: kartlar geçmiş dosyasından yeniden çizilir."""
        self._last_match = game_id
        self.render()

    def post(self, action: Callable[[], None]) -> None:
        """Worker thread'den arayüz thread'ine iş gönderir (widget'a dokunmadan)."""
        self.ui_queue.put(action)

    def pump(self) -> None:
        """Kuyrukları tüketir; `root.after` ile kendini yeniden zamanlar."""
        for line in drain_queue(self.log_queue):
            self.append_log(line)
        for action in drain_queue(self.ui_queue, limit=64):
            try:
                action()
            except Exception:  # noqa: BLE001 — tek bir geri çağrı arayüzü düşürmez
                log.exception("GUI callback failed")
        self._tick += 1
        if self._tick % PERIODIC_EVERY == 0:
            self._refresh_counts()
            self.render()  # client açık/kapalı, bekleyen sayısı, yeni geçmiş kayıtları
        try:
            self.root.after(PUMP_INTERVAL_MS, self.pump)
        except Exception:  # noqa: BLE001 — pencere kapandı
            pass

    # ------------------------------------------------------------------ #
    # Diyaloglar (onay soruları + anahtar sorusu; kurulum ARTIK diyalogla değil)
    # ------------------------------------------------------------------ #

    def _ask_yes_no(self, title: str, question: str) -> bool:
        from tkinter import messagebox

        return bool(messagebox.askyesno(title, question, parent=self.root))

    def _ask_text(self, prompt: str, *, initial: str = "", secret: bool = False) -> Optional[str]:
        from tkinter import simpledialog

        options: dict[str, Any] = {"parent": self.root, "initialvalue": initial}
        if secret:
            options["show"] = "*"
        return simpledialog.askstring(msg("gui.key_setup.title"), prompt, **options)

    # ------------------------------------------------------------------ #
    # Açılış
    # ------------------------------------------------------------------ #

    def bootstrap(self) -> None:
        """Pencere açıldıktan sonra: kayıtlı giriş, config, sürüm kontrolü. Ayar ya da giriş
        yoksa kurulum sayfası; varsa ana sayfa."""
        self.append_log(msg("gui.banner", version=__version__))
        if self.session is None and self.store.exists():
            self.session = self.store.load()  # okunamazsa None: kurulum sayfası
        configured = is_configured()
        if configured:
            self.reload_config(check_backend=True)
        else:
            self.append_log(msg("gui.first_run"))
        self._refresh_counts()
        page = model.initial_page(configured=self.base_config is not None,
                                  signed_in=self.signed_in)
        if page == model.PAGE_SETUP:
            self.open_setup()
        else:
            self.page = page
            self.render()
        self.start_update_check()

    def reload_config(self, *, check_backend: bool = False) -> Optional[Config]:
        """`.env` → config. Kayıtlı giriş varsa hesap modu; yoksa işler başlamaz (GÖREV 41)."""
        try:
            base = load_config(require_api_key=False)
        except SystemExit as exc:  # eksik alan → kurulum formu gerekiyor
            self.config = self.base_config = None
            self.append_log(str(exc.code))
            self.render()
            return None
        except Exception as exc:  # noqa: BLE001
            self.config = self.base_config = None
            self.append_log(msg("gui.config_error", error=exc))
            self.render()
            return None
        self.base_config = base
        if self.session is not None and not account_mod.session_matches_backend(
            self.session, base.backend_url
        ):
            log.warning("The saved sign-in belongs to another server (%s); ignoring it",
                        self.session.backend_url)
            self.session = None
            self.auth = None
        if self.session is not None:
            # Hesap modu: X-API-Key hiçbir istekte yok; gruplar önce önbellekten, sonra auth/me.
            if self.auth is None:
                self.auth = self._new_auth(self.session)
            self.config = dataclasses.replace(base, auth=self.auth)
            self.groups = account_settings(self.session.groups, self.session.selected)
            self.render()
            self._warn_orphan_outbox()
            self._warn_account_outbox()
            if check_backend:
                self.refresh_account_async()
            return self.config
        # GÖREV 41: giriş yoksa — `.env`'de eski bir anahtar olsa bile — anahtar modunda
        # SESSİZCE çalışılmaz (işler girişten sonra açılır). Eski `.env` / `groups.json` /
        # outbox'a DOKUNULMAZ.
        self.auth = None
        self.config = base
        self.groups = None
        if base.api_key:
            note = msg("gui.account.key_migration", count=legacy_outbox_count(base))
            self.login_note = note
            self.append_log(note)
        else:
            self.append_log(msg("gui.account.need_login"))
        self.render()
        return self.config

    def start_update_check(self) -> None:
        """Açılışta TEK istek; her hata `check_for_update` içinde yutulur."""

        def work() -> None:
            info = self._update_checker(__version__)
            if info is not None:
                self.post(lambda: self.show_update(info))
            else:
                self.post(self._update_up_to_date)

        threading.Thread(target=work, daemon=True, name="collector-update").start()

    def _update_up_to_date(self) -> None:
        self.update_checked = True
        self.render()

    def show_update(self, info: UpdateInfo) -> None:
        """Yeni sürüm: BAĞLANTI bölümünde sürüm satırı + "Yeni sürüm X — Güncelle" düğmesi.
        Kullanıcı basmadan HİÇBİR şey indirilmez."""
        self.update_info = info
        self.update_checked = True
        if self.update_phase == model.UPDATE_NONE:
            self.update_phase = model.UPDATE_OFFER
        self.render()
        self.append_log(msg("gui.update.banner", version=info.version))

    # --- kendi kendini güncelleme (CHANGE_REQUESTS 2026-12-04) ---

    def update_panel(self) -> model.UpdatePanel:
        done, total = self._update_progress
        return model.update_panel(
            self.update_phase,
            version=self.update_info.version if self.update_info else None,
            frozen=self._frozen(),
            note=self._update_note,
            error=self._update_error,
            done=done,
            total=total,
        )

    def _busy_note(self) -> Optional[str]:
        """İş çalışırken güncelleme BAŞLAMAZ (canlı mod kendiliğinden durdurulmaz)."""
        if not self.state.busy:
            return None
        return "busy_live" if self.state.active == JOB_LIVE else "busy_job"

    def on_update_primary(self) -> None:
        """Ana düğme: teklif → (kaynakta: sürüm sayfası | iş varsa: not | yoksa: onay);
        onayda → indirmeyi başlat."""
        if self.update_info is None:
            return
        if self.update_phase == model.UPDATE_OFFER:
            if not self._frozen():
                self.open_releases()  # kaynaktan çalışırken yalnız bağlantı
                return
            self._update_note = self._busy_note()
            if self._update_note is None:
                self.update_phase = model.UPDATE_CONFIRM
            self.render()
        elif self.update_phase == model.UPDATE_CONFIRM:
            self.start_self_update()

    def on_update_secondary(self) -> None:
        """Vazgeç (onay) · İptal (indirme) · Kapat (hata)."""
        if self.update_phase == model.UPDATE_CONFIRM:
            self.update_phase = model.UPDATE_OFFER
        elif self.update_phase == model.UPDATE_DOWNLOADING:
            if self._update_cancel is not None:
                self._update_cancel.set()  # iş parçacığı bir sonraki parçada durur, dosyayı siler
            return
        elif self.update_phase == model.UPDATE_ERROR:
            self.update_phase = model.UPDATE_OFFER
            self._update_error = None
        self._update_note = None
        self.render()

    def start_self_update(self) -> bool:
        """Onaydan sonra: denetimler (sürüm biçimi, daha yeni mi, yazma izni) İNDİRMEDEN önce;
        indirme + doğrulama iş parçacığında; kurulum ana iş parçacığında (`_update_downloaded`)."""
        info = self.update_info
        if info is None or self.update_phase not in (model.UPDATE_OFFER, model.UPDATE_CONFIRM):
            return False
        if not self._frozen():
            self.update_phase = model.UPDATE_OFFER
            self.open_releases()
            return False
        note = self._busy_note()
        if note is not None:
            self.update_phase, self._update_note = model.UPDATE_OFFER, note
            self.render()
            return False
        try:
            paths = selfupdate.prepare(info.version, frozen=True, exe=self._update_exe)
        except selfupdate.UpdateError as exc:
            self._update_failed(exc.code)
            return False
        cancel = threading.Event()
        self._update_cancel = cancel
        self._update_note = self._update_error = None
        self._update_progress = (0, None)
        self.update_phase = model.UPDATE_DOWNLOADING
        self.state.start(JOB_UPDATE)  # indirme sürerken canlı/tarama/ayarlar kilitli
        self.append_log(msg("gui.update.log_start", version=info.version))
        self.render()
        http, version = self._update_http, info.version
        last = [-UPDATE_PROGRESS_STEP]

        def progress(done: int, total: Optional[int]) -> None:
            if done - last[0] >= UPDATE_PROGRESS_STEP or (total is not None and done >= total):
                last[0] = done
                self.post(lambda d=done, t=total: self._update_progressed(d, t))

        def work() -> None:
            try:
                verified = selfupdate.download_verified(version, paths, http, cancel=cancel,
                                                        progress=progress)
            except selfupdate.UpdateError as exc:
                code = exc.code
                self.post(lambda: self._update_failed(code))
                return
            except Exception as exc:  # noqa: BLE001 — beklenmeyen: eski sürüm sürer
                log.debug("self-update download failed: %s", type(exc).__name__)
                self.post(lambda: self._update_failed(selfupdate.E_NETWORK))
                return
            self.post(lambda: self._update_downloaded(paths, verified, cancel))

        threading.Thread(target=work, daemon=True, name="collector-selfupdate").start()
        return True

    def _update_progressed(self, done: int, total: Optional[int]) -> None:
        if self.update_phase == model.UPDATE_DOWNLOADING:
            self._update_progress = (done, total)
            self.render()

    def _update_downloaded(self, paths: "selfupdate.Paths", verified: Path,
                           cancel: threading.Event) -> None:
        """Ana iş parçacığı: doğrulanmış dosyayı yerine koy, yeni exe'yi başlat, kapan. Pencere
        kapandıysa bu geri çağrı hiç koşmaz (kuyruk tüketilmez) → kurulum olmaz."""
        if cancel.is_set():
            selfupdate.cleanup_leftovers(paths)
            self._update_failed(selfupdate.E_CANCELLED)
            return
        try:
            selfupdate.install(verified, paths, launcher=self._update_launcher)
        except selfupdate.UpdateError as exc:
            self._update_failed(exc.code)
            return
        self.update_phase = model.UPDATE_RESTARTING
        self._update_cancel = None
        version = self.update_info.version if self.update_info else "?"
        self.append_log(msg("gui.update.log_installed", version=version))
        self.render()
        try:
            self.root.after(UPDATE_RESTART_DELAY_MS, self._restart_exit)
        except Exception:  # noqa: BLE001
            self._restart_exit()

    def _restart_exit(self) -> None:
        """Eski süreç temiz kapanır (yeni süreç bunu bekliyor). İş yok: soru sorulmaz."""
        if self.root is not None:
            self.shutdown()

    def _update_failed(self, code: str) -> None:
        if self.state.active == JOB_UPDATE:
            self.state.finish()
        self._update_cancel = None
        self._update_progress = (0, None)
        if code == selfupdate.E_CANCELLED:
            self.update_phase, self._update_note, self._update_error = (
                model.UPDATE_OFFER, "cancelled", None)
        else:
            self.update_phase, self._update_error = model.UPDATE_ERROR, code
        self.append_log(msg("gui.update.log_failed", code=code))
        self.render()

    def open_releases(self) -> None:
        try:
            self._open_url(RELEASES_PAGE_URL)
        except Exception as exc:  # noqa: BLE001 — tarayıcı açılamazsa adresi log'a yaz
            self.append_log(msg("gui.update.open_failed", url=RELEASES_PAGE_URL, error=exc))

    # ------------------------------------------------------------------ #
    # İş yürütme
    # ------------------------------------------------------------------ #

    def require_config(self) -> Optional[Config]:
        if self.config is None:
            self.reload_config()
        if self.config is None:
            self.append_log(msg("gui.need_setup"))
            return None
        # GÖREV 41: işler YALNIZ hesap modunda çalışır (en az bir grupla).
        if self.config.auth is None:
            self.append_log(msg("gui.account.need_login"))
            return None
        if self.config.auth is not None and not (self.groups and self.groups.profiles):
            self.append_log(msg("gui.account.no_groups"))
            return None
        return self.config

    def start_job(
        self,
        job: str,
        work: Callable[[], Any],
        *,
        status_key: Optional[str] = None,
        on_done: Optional[Callable[[Any], None]] = None,
    ) -> bool:
        """İşi arka plan thread'inde başlatır. Meşgulken çağrı yok sayılır."""
        if not self.state.can_start(job):
            return False
        self.state.start(job)
        self.set_status(status_key or job)
        self.append_log(msg("gui.job.started", job=msg(f"gui.job.name.{job}")))

        def target() -> None:
            try:
                result = work()
            except Exception as exc:  # noqa: BLE001 — hata arayüzde raporlanır
                log.exception("Job failed: %s", job)
                self.post(lambda: self._job_failed(job, exc))
                return
            self.post(lambda: self._job_finished(job, result, on_done))

        threading.Thread(target=target, daemon=True, name=f"collector-{job}").start()
        return True

    def _job_failed(self, job: str, error: BaseException) -> None:
        self.state.finish()
        self.set_status("idle")
        self.append_log(msg("gui.job.failed", job=msg(f"gui.job.name.{job}"), error=error))

    def _job_finished(
        self, job: str, result: Any, on_done: Optional[Callable[[Any], None]]
    ) -> None:
        self.state.finish()
        self.set_status("idle")
        self.append_log(msg("gui.job.done", job=msg(f"gui.job.name.{job}")))
        if on_done is not None:
            on_done(result)

    def _current_groups(self, config: Config) -> GroupSettings:
        """Hesabın grupları (hesap modunda `require_config` bunların varlığını garanti eder)."""
        if self.groups is None:
            self.groups = account_settings([])
        return self.groups

    def _with_sender(self, config: Config, work: Callable[[Any], Any]) -> Any:
        """GroupRouter (otomatik yönlendirme; anahtar modundan kalan kayıtlar dahil)."""
        sender = make_sender(config, self._current_groups(config))
        try:
            return work(sender)
        finally:
            sender.close()

    def _warn_orphan_outbox(self) -> None:
        if self.config is None or self.groups is None:
            return
        for group_id, count in orphan_outbox_counts(self.config, self.groups).items():
            self.append_log(msg("gui.groups.orphan_outbox", group_id=group_id, count=count))

    # --- Canlı ---

    def on_live(self) -> None:
        if self.state.active == JOB_LIVE:
            if self.state.request_stop():
                self.stop_event.set()
                self.set_status("stopping")
                self.append_log(msg("gui.live.stopping"))
            return
        if self.page == model.PAGE_SETUP:
            return
        config = self.require_config()
        if config is None:
            return
        self.stop_event.clear()

        def work() -> None:
            self._with_sender(
                config,
                lambda sender: run_live_command(
                    config,
                    sender,
                    stop=self.stop_event,
                    on_status=lambda key: self.post(lambda k=key: self.set_status(k)),
                    on_match=lambda game_id: self.post(
                        lambda gid=game_id: self.set_last_match(gid)
                    ),
                ),
            )

        self.start_job(JOB_LIVE, work, status_key="waiting_client")

    # --- Maçları Tara (match history backfill) ---

    def on_backfill(self) -> None:
        config = self.require_config()
        if config is None:
            return

        def work() -> BackfillStats:
            try:
                return self._with_sender(
                    config, lambda sender: run_backfill_command(config, sender)
                )
            except LockfileNotFound as exc:
                # Client kapalıysa yığın izi yerine eyleme dönük mesaj göster.
                raise RuntimeError(msg("gui.backfill.no_lockfile", path=config.lol_dir)) from exc

        self.start_job(
            JOB_BACKFILL,
            work,
            on_done=lambda stats: self.append_log(format_backfill_summary(stats)),
        )

    # --- İlk kurulum taraması (GÖREV 36): listele → işaretle → onayla → gönder ---

    def on_first_setup(self) -> None:
        config = self.require_config()
        if config is None:
            return
        self.append_log(msg("gui.first_setup.intro", days=first_setup_days(config)))

        def work() -> SetupScanResult:
            try:
                return run_first_setup_scan_command(config)  # gönderim YOK
            except LockfileNotFound as exc:
                raise RuntimeError(msg("gui.backfill.no_lockfile", path=config.lol_dir)) from exc

        def picked(result: SetupScanResult) -> None:
            groups = self._current_groups(config)
            target = groups.selected
            snapshot = copy.deepcopy(groups)

            def make_work(chosen: list[SetupCandidate]) -> Callable[[], BackfillStats]:
                def send() -> BackfillStats:
                    router = GroupRouter(config, snapshot)
                    try:
                        return run_first_setup_send_command(config, router, chosen, target.id)
                    finally:
                        router.close()

                return send

            self._show_first_setup_picker(
                result,
                job=JOB_FIRST_SETUP,
                heading=msg("gui.first_setup.target", label=target.label),
                confirm=lambda count: msg(
                    "gui.first_setup.confirm", count=count, label=target.label
                ),
                make_work=make_work,
                done=lambda stats: msg(
                    "gui.first_setup.done", sent=stats.sent, label=target.label
                ) + self._results_suffix(stats),
            )

        self.start_job(JOB_FIRST_SETUP, work, on_done=picked)

    # --- Yeni grup kurulumu (anahtarla) — GÖREV 41 gelişmiş seçeneği (Ayarlar > Gelişmiş) ---

    def _base_config_for_key_setup(self) -> Optional[Config]:
        """Anahtar yolu hesap İSTEMEZ: yalnız `.env`'deki adres + LoL klasörü gerekir."""
        if self.base_config is None:
            self.reload_config()
        if self.base_config is None:
            self.append_log(msg("gui.need_setup"))
        return self.base_config

    def on_key_setup_from_settings(self) -> None:
        """Ayarlar'ın "Gelişmiş" bölümünden: sayfa kapanır, GÜNLÜK açılır, akış başlar."""
        if not self.key_setup_enabled():
            return
        self.close_setup()
        self.page = model.PAGE_LOG
        self.render()
        self.on_key_setup()

    def on_key_setup(self) -> None:
        """Henüz kimsenin hesabı olmayan YENİ bir grubu başlatmak için: anahtar girilir,
        ilk kurulum taraması o gruba anahtarla gönderir. Anahtar SAKLANMAZ."""
        if not self.state.can_start(JOB_KEY_SETUP):
            return
        base = self._base_config_for_key_setup()
        if base is None:
            return
        if not self._ask_yes_no(msg("gui.key_setup.title"), msg("gui.key_setup.explain")):
            return
        api_key = self._ask_text(msg("gui.key_setup.ask_key"), secret=True)
        if api_key is None or not api_key.strip():
            self.append_log(msg("gui.dry_run.cancelled"))
            return
        api_key = api_key.strip()
        self.append_log(msg("gui.first_setup.intro", days=first_setup_days(base)))

        def work() -> SetupScanResult:
            try:
                return run_key_setup_scan_command(base, api_key)  # önce anahtar, gönderim YOK
            except KeySetupError as exc:
                raise RuntimeError(exc.message()) from None
            except LockfileNotFound as exc:
                raise RuntimeError(msg("gui.backfill.no_lockfile", path=base.lol_dir)) from exc

        def picked(result: SetupScanResult) -> None:
            def make_work(chosen: list[SetupCandidate]) -> Callable[[], BackfillStats]:
                def send() -> BackfillStats:
                    try:
                        return run_key_setup_send_command(base, api_key, chosen)
                    except KeySetupError as exc:
                        raise RuntimeError(exc.message()) from None

                return send

            self._show_first_setup_picker(
                result,
                job=JOB_KEY_SETUP,
                heading=msg("gui.key_setup.target"),
                confirm=lambda count: msg("gui.key_setup.confirm", count=count),
                make_work=make_work,
                done=lambda stats: msg(
                    "gui.key_setup.done", sent=stats.sent, failed=len(stats.errors)
                ) + self._results_suffix(stats),
            )

        self.start_job(JOB_KEY_SETUP, work, on_done=picked)

    @staticmethod
    def _results_suffix(stats: BackfillStats) -> str:
        results = format_results(stats.results)
        return f" ({results})" if results else ""

    def _show_first_setup_picker(
        self,
        result: SetupScanResult,
        *,
        job: str,
        heading: str,
        confirm: Callable[[int], str],
        make_work: Callable[[list[SetupCandidate]], Callable[[], BackfillStats]],
        done: Callable[[BackfillStats], str],
    ) -> None:
        """Aday listesi (varsayılan hiçbiri işaretli değil) → onay → `make_work` ile gönderim.
        Hesap grubu ve anahtar yolu aynı listeyi paylaşır; yalnız hedef/gönderim farklıdır."""
        import tkinter as tk

        from . import gui_theme as theme

        candidates = list(result.candidates)
        self.append_log(
            msg("gui.first_setup.listed", count=len(candidates), scanned=result.stats.scanned)
        )
        if not candidates:
            self.append_log(msg("gui.first_setup.empty"))
            return

        fonts = self.fonts
        dialog = tk.Toplevel(self.root, bg=theme.BG)
        dialog.title(msg("gui.first_setup.title"))
        dialog.transient(self.root)
        dialog.minsize(theme.px(680), theme.px(400))
        tk.Label(dialog, text=heading, anchor="w", justify="left", padx=theme.px(16),
                 pady=theme.px(12), wraplength=theme.px(720), bg=theme.BG, fg=theme.TEXT,
                 font=fonts.body).pack(fill="x")

        scroll = theme.Scrollable(dialog, bg=theme.BG)
        scroll.outer.pack(fill="both", expand=True, padx=theme.px(16))
        # İşaret durumu Python listesinde tutulur — `tkinter.BooleanVar` YOK: Variable'ın
        # `__del__`'i Tcl'e dokunur ve iş parçacığında çöp toplanırsa süreci düşürür.
        ticks: list[bool] = [False] * len(candidates)  # varsayılan: hiçbiri işaretli DEĞİL
        boxes: list[Any] = []

        def toggle(index: int) -> None:
            ticks[index] = not ticks[index]

        for index, candidate in enumerate(candidates):
            box = tk.Checkbutton(
                scroll.inner, text=format_setup_row(candidate), anchor="w",
                justify="left", wraplength=theme.px(700), bg=theme.BG, fg=theme.TEXT,
                activebackground=theme.BG, activeforeground=theme.TEXT,
                selectcolor=theme.SURFACE_2, font=fonts.body, highlightthickness=0,
                command=lambda i=index: toggle(i),
            )
            box.deselect()
            box.pack(fill="x", anchor="w", pady=theme.px(1))
            boxes.append(box)

        def set_all(value: bool) -> None:
            for index, box in enumerate(boxes):
                ticks[index] = value
                box.select() if value else box.deselect()

        def cancel() -> None:
            dialog.destroy()
            _collect_on_main_thread()
            self.append_log(msg("gui.dry_run.cancelled"))

        def send() -> None:
            chosen = pick_candidates(candidates, list(ticks))
            if not chosen:
                dialog.destroy()
                _collect_on_main_thread()
                self.append_log(msg("gui.first_setup.none_selected"))
                return
            if not self._ask_yes_no(msg("gui.first_setup.confirm_title"), confirm(len(chosen))):
                return  # liste açık kalır; kullanıcı düzeltebilir ya da vazgeçebilir
            dialog.destroy()
            _collect_on_main_thread()
            self.start_job(
                job, make_work(chosen), on_done=lambda stats: self.append_log(done(stats))
            )

        buttons = tk.Frame(dialog, padx=theme.px(16), pady=theme.px(12), bg=theme.BG)
        buttons.pack(fill="x")
        theme.flat_button(buttons, msg("gui.first_setup.select_all"), lambda: set_all(True),
                          fonts, bg=theme.BG, pady=6).pack(side="left", padx=(0, theme.px(8)))
        theme.flat_button(buttons, msg("gui.first_setup.select_none"), lambda: set_all(False),
                          fonts, bg=theme.BG, pady=6).pack(side="left")
        theme.flat_button(buttons, msg("gui.first_setup.cancel"), cancel, fonts,
                          variant=theme.VARIANT_GHOST, bg=theme.BG, pady=6).pack(side="right")
        theme.flat_button(buttons, msg("gui.first_setup.send"), send, fonts,
                          variant=theme.VARIANT_PRIMARY, bg=theme.BG, pady=6
                          ).pack(side="right", padx=(0, theme.px(8)))
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        try:
            dialog.grab_set()  # liste açıkken ana pencerede başka iş başlatılmasın
        except Exception:  # noqa: BLE001
            pass

    # --- Grup seçimi (hesabın grupları; sağ paneldeki listeden tıklanır) ---

    def _save_groups(self) -> None:
        """GÖREV 39: yalnız seçili grup saklanır (şifreli hesap kaydında)."""
        assert self.groups is not None
        try:
            if self.session is not None:
                self.session.selected = self.groups.selected_id
                self.store.save(self.session)
        except Exception as exc:  # noqa: BLE001 — seçim bellekte geçerli kalır
            self.append_log(msg("gui.groups.save_failed", error=type(exc).__name__))
        finally:
            self.render()

    def _groups_ready(self) -> bool:
        return self.groups_selectable() and self.require_config() is not None

    def on_select_group(self, profile_id: str) -> None:
        if not self._groups_ready():
            self.render()
            return
        groups = self._current_groups(self.config)
        try:
            profile = groups.select(profile_id)
        except GroupError as exc:
            self.append_log(exc.message())
            return
        self._save_groups()
        self.append_log(msg("gui.groups.selected", label=profile.label))

    # ------------------------------------------------------------------ #
    # Kapanış
    # ------------------------------------------------------------------ #

    def on_close(self) -> None:
        if self.update_phase == model.UPDATE_RESTARTING:
            self.shutdown()  # yeni sürüm başlatıldı: soru yok
            return
        if self.state.busy and self.state.active != JOB_SETTINGS:
            job_name = msg(f"gui.job.name.{self.state.active}")
            if not self._ask_yes_no(
                msg("gui.close.title"), msg("gui.close.question", job=job_name)
            ):
                return
            self.stop_event.set()
            if self._update_cancel is not None:
                self._update_cancel.set()  # indirme yarıda: dosya silinir, kurulum OLMAZ
        self.shutdown()

    #: Tk'ye (dolayısıyla Tcl yorumlayıcısına) referans tutan öznitelikler.
    TK_ATTRS = ("views", "buttons", "log_text", "setup_view", "container", "fonts", "root")

    def shutdown(self) -> None:
        """Pencereyi kapatır ve Tk'ye tutulan BÜTÜN referansları ANA iş parçacığında bırakır.

        Neden: görünümler ↔ denetleyici ↔ widget'lar referans döngüsüdür; döngüler çöp
        toplayıcıya kalırsa toplama herhangi bir iş parçacığında (ör. koşan tarama işi)
        tetiklenebilir. Tcl yorumlayıcısı (ve Tcl'e dokunan `__del__`'ler) yaratıldığı
        iş parçacığının dışında serbest bırakılırsa Tcl süreci düşürür
        ("Windows fatal exception: code 0x80000003"). Bu yüzden: destroy → öznitelikleri
        boşalt → `gc.collect()` burada, ana iş parçacığında. Ardından arka planda kalan
        iş parçacıkları (app'i tutan kapanışlar) yalnız Tk'siz bir kabuk tutar.
        """
        logging.getLogger().removeHandler(self.log_handler)
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass
        self.release_tk()

    def release_tk(self) -> None:
        for name in self.TK_ATTRS:
            setattr(self, name, None)
        _collect_on_main_thread()

    def run(self) -> None:
        self.root.after(0, self.bootstrap)
        self.root.after(PUMP_INTERVAL_MS, self.pump)
        self.root.mainloop()


def _collect_on_main_thread() -> None:
    """Atılan Tk nesnelerinin döngülerini ŞİMDİ (arayüz/ana iş parçacığında) topla.

    Bu bir "susturma" değildir: çöp toplama kapatılmaz; yalnız Tk'ye dokunan döngülerin
    toplanma ANININ ve İŞ PARÇACIĞININ belirleyici olmasını sağlar."""
    import gc

    if threading.current_thread() is threading.main_thread():
        gc.collect()


def run_gui() -> int:
    """Argümansız çalıştırmanın giriş noktası. tkinter yoksa `tkinter_available` False'tur.

    Süreç Tk kökü kurulmadan ÖNCE DPI-farkında yapılır (yoksa Windows %125+ ölçekte pencereyi
    bit eşlem olarak büyütür → bulanık yazı). Her hata yutulur; Windows dışında no-op."""
    dpi.enable_dpi_awareness()
    app = CollectorApp()
    app.run()
    return 0
