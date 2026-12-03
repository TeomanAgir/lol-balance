"""tkinter arayüzü (GÖREV 16 Faz C) — collector'ın çift tıklanan yüzü.

Pencere: durum bandı (bağlantı/canlı durum + son işlenen maç ve gönderim durumu) · hesap
bandı · grup bandı (hesabın grupları arasından kalıcı "seçili grup") · GÖMÜLÜ log alanı ·
düğmeler (Canlı Başlat/Durdur · Maçları Tara · İlk Kurulum Taraması · Ayarlar · sağda
gelişmiş "Yeni grup kurulumu (anahtarla)") · yeni sürüm çıktıysa sarı bilgi bandı.

İlk kurulum taraması "dry-run → Uygula" desenini izler: önce filtresiz LİSTELEME (sıfır
gönderim), sonra işaretli liste + onay, sonra işaretlenenlerin gönderimi (seçili hesap
grubuna ya da — anahtar yolunda — anahtarla).

GÖREV 39 — hesap bandı (durum bandının altında):
- Giriş yoksa GİRİŞ PANELİ: e-posta + şifre + cihaz adı.
  Şifre alanı girişten hemen sonra temizlenir; şifre saklanmaz, log'a yazılmaz.
- Giriş varsa HESAP PANELİ: e-posta, gruplar ve her grupta oyuncu adı, "Çıkış". Grup
  seçici hesabın gruplarını listeler (ekle/adlandır/sil gizlenir); işler seçili/otomatik
  grupla çalışır. Oturum düşerse (401) giriş paneli e-posta dolu olarak yeniden açılır;
  yeniden giriş aynı oturum nesnesini günceller, koşan canlı iş bekleyenleri kendisi gönderir.

GÖREV 41 (admin_contract §10, sürüm 0.5.0) — hesap-öncelikli:
- Hesapla giriş TEK çalışma yoludur. Giriş yoksa yalnız giriş paneli açılır; işler girişten
  sonra başlar. Eski anahtarlı kurulum (0.4.0) anahtarla SESSİZCE ÇALIŞMAZ: giriş paneli bir
  geçiş notuyla açılır; `.env`/`groups.json` silinmez, yalnız kullanılmaz. Anahtar
  profillerini yöneten "Grup Ekle / Yeniden Adlandır / Grubu Sil" düğmeleri kalktı.
- "Yeni grup kurulumu (anahtarla)" GELİŞMİŞ düğmesi: henüz kimsenin hesabı olmayan yeni bir
  grubu başlatmanın tek yolu. Hesapsız da çalışır; anahtar yalnız bellekte yaşar
  (`keysetup.py`); maçlar onay bekler ve "gönderen bilinmiyor" görünür (kullanıcıya söylenir).
- "Eşyaları Doldur" / "Rolleri Doldur" düğmeleri KALKTI (uçlar admin rolüne geçti); CLI
  komutları duruyor.
- Gönderim durumu ("onay bekliyor" / "işlendi" / "reddedilmiş") log'da ve durum bandındaki
  son maç satırında görünür.

Mimari kurallar (bunlar bilinçli sınırlardır, "iyileştirme" ile bozulmaz):

1. **tkinter YALNIZ bu modüldedir** ve modül düzeyinde İMPORT EDİLMEZ — import
   fonksiyon gövdelerindedir. Böylece `import collector.gui` ekransız/tkinter'sız
   bir CI'da bile çalışır ve pytest bu dosyayı toplayabilir.
2. **İş mantığı burada yoktur.** Canlı döngü ve match-history backfill'i
   `commands.py`'den, eşya/rol backfill'leri kendi modüllerinden, kurulum
   sihirbazı `wizard.py`'den ÇAĞRILIR. Soru akışı/doğrulama tek kopyadır:
   sihirbazın `input_fn`/`print_fn` uçları `DialogConsole` ile tkinter
   diyaloglarına bağlanır.
3. **Saf parçalar test edilebilir**: `QueueLogHandler`, `drain_queue`,
   `excess_lines`, `UiState`, `DialogConsole`, `format_*_summary`. Bunların
   hiçbiri tkinter'a dokunmaz.
4. **İşler arka plan thread'inde**, arayüz donmaz; aynı anda TEK iş çalışır.
   Worker thread'ler widget'a DOKUNMAZ: log satırları ve bitiş geri çağrıları
   kuyruklara yazılır, `root.after` ile arayüz thread'inde tüketilir.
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
from typing import Any, Callable, Optional, Sequence

from . import __version__
from .backfill import BackfillStats, SetupCandidate, SetupScanResult, first_setup_days
from .commands import (
    run_backfill_command,
    run_first_setup_scan_command,
    run_first_setup_send_command,
    run_key_setup_scan_command,
    run_key_setup_send_command,
    run_live_command,
)
from .keysetup import KeySetupError
from . import account as account_mod
from .account import (
    AccountContext,
    AccountError,
    AccountSession,
    AccountStore,
    AuthState,
    ProtectorUnavailable,
)
from .config import ACCOUNT_REQUIRED_ENV_KEYS, Config, find_env_file, load_config
from .groups import (
    GroupError,
    GroupRouter,
    GroupSettings,
    account_outbox_root,
    account_settings,
    legacy_outbox_count,
    orphan_outbox_counts,
)
from .i18n import msg
from .lockfile import LockfileNotFound
from .updates import RELEASES_PAGE_URL, UpdateInfo, check_for_update
from .wizard import run_wizard

log = logging.getLogger("collector.gui")

#: Log kuyruğu üst sınırı — dolarsa satır DÜŞÜRÜLÜR (collector asla beklemez).
LOG_QUEUE_SIZE = 5000
#: Text widget'ında tutulan azami satır (üstten kırpılır).
MAX_LOG_LINES = 1500
#: Kuyruk tüketim aralığı (ms) ve tek turda alınacak azami satır.
PUMP_INTERVAL_MS = 150
PUMP_BATCH = 400

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
LOG_DATEFMT = "%H:%M:%S"

# --- iş kimlikleri (düğme durumları ve i18n anahtarları bunlara bağlı) ---
JOB_LIVE = "live"
JOB_BACKFILL = "backfill"
JOB_SETTINGS = "settings"
JOB_FIRST_SETUP = "first_setup"
#: GÖREV 41: "Yeni grup kurulumu (anahtarla)" — gelişmiş seçenek, hesapsız da çalışır.
JOB_KEY_SETUP = "key_setup"
#: GÖREV 41: "Eşyaları/Rolleri Doldur" düğmeleri KALKTI (uçlar grup admini rolüne geçti).
JOBS = (JOB_LIVE, JOB_BACKFILL, JOB_FIRST_SETUP, JOB_KEY_SETUP, JOB_SETTINGS)
#: GÖREV 39: düğmesi olmayan kısa işler (giriş sonrası outbox gönderimi, çıkış).
JOB_SYNC = "sync"
JOB_LOGOUT = "logout"

#: Hesap bandının görünüm durumları (`account_view`).
VIEW_LOGIN = "login"  # giriş paneli (giriş yok ya da oturum düştü)
VIEW_ACCOUNT = "account"  # hesap paneli

#: Sihirbazın evet/hayır sorusuna verilecek dilden bağımsız yanıtlar (wizard.py
#: hem "y/yes" hem "e/evet" kabul eder; "y"/"n" iki dilde de doğru çalışır).
YES_ANSWER = "y"
NO_ANSWER = "n"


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
    düğmeler kilitlidir.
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
        """Grup seçici/yönetimi yalnız boştayken açıktır: koşan iş (canlı dahil) kendi
        grup anlık görüntüsüyle çalışır, yarıda değişen profil listesi görmez."""
        return self.active is None


class WizardCancelled(Exception):
    """Kullanıcı sihirbaz diyaloglarından birini iptal etti (hata değildir)."""


def is_yes_no_prompt(prompt: str) -> bool:
    """Sihirbazın tek evet/hayır sorusu (LoL klasörü onayı) mu?

    Eşleşmezse metin kutusu kullanılır — yani i18n metni değişse bile akış
    bozulmaz, yalnızca diyalog tipi değişir.
    """
    return prompt.strip() == msg("wizard.lol_dir_confirm").strip()


class DialogConsole:
    """`wizard.run_wizard`'ın input/print uçlarını diyaloglara bağlayan adaptör.

    Sihirbaz mantığı (soru sırası, doğrulama, `.env` yazımı, backend kontrolü)
    KOPYALANMAZ; yalnızca G/Ç değişir. `ask(prompt, context)` iptalde `None`
    döndürürse akış `WizardCancelled` ile kesilir.

    Sihirbazın yazdığı bilgi satırları (uyarılar, "boş olamaz" gibi) bir sonraki
    sorunun diyalog metnine bağlam olarak taşınır; kalanlar `flush()` ile tek
    bilgi kutusunda gösterilir. Kullanıcının VERDİĞİ yanıtlar (API anahtarı!)
    asla log'a yazılmaz.
    """

    def __init__(
        self,
        ask: Callable[[str, str], Optional[str]],
        show: Callable[[str], None],
        echo: Optional[Callable[[str], None]] = None,
    ):
        self._ask = ask
        self._show = show
        self._echo = echo or (lambda text: None)
        self._pending: list[str] = []

    def read(self, prompt: str) -> str:
        context = "\n".join(self._pending).strip()
        self._pending.clear()
        answer = self._ask(prompt, context)
        if answer is None:
            raise WizardCancelled()
        return answer

    def write(self, text: str = "") -> None:
        line = str(text)
        self._echo(line)
        if line.strip():
            self._pending.append(line)

    def flush(self) -> None:
        """Kalan çıktıyı (özet + backend doğrulaması) tek kutuda gösterir."""
        if not self._pending:
            return
        text = "\n".join(self._pending)
        self._pending.clear()
        self._show(text)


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


def status_text(status_key: str, last_match: Optional[str] = None) -> str:
    """Durum bandı metni: `<durum> · Son maç: <id>`."""
    state = msg(f"gui.status.{status_key}")
    match = last_match or msg("gui.last_match_none")
    return msg("gui.status_line", state=state, match=match)


def format_duration(seconds: int) -> str:
    minutes, secs = divmod(max(0, int(seconds or 0)), 60)
    return f"{minutes}:{secs:02d}"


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


def account_view(*, signed_in: bool, expired: bool) -> tuple[str, ...]:
    """Hesap bandında görünen paneller (saf; testlenir).

    - Giriş varsa hesap paneli; oturum düştüyse ek olarak giriş paneli (yeniden giriş).
    - Giriş yoksa yalnız giriş paneli — `.env`'de eski bir anahtar olsa bile (GÖREV 41).
    """
    if signed_in:
        return (VIEW_ACCOUNT, VIEW_LOGIN) if expired else (VIEW_ACCOUNT,)
    return (VIEW_LOGIN,)


def format_account_panel(session: AccountSession) -> str:
    """Hesap paneli metni: e-posta + her grup satırı (oyuncu adlarıyla)."""
    lines = [msg("gui.account.heading", email=session.email)]
    group_lines = account_mod.describe_groups(session.groups)
    lines += ["  " + line for line in group_lines] or ["  " + msg("gui.account.groups_none")]
    return "\n".join(lines)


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
    """Ana pencere. Tüm tkinter kullanımı bu sınıfın içindedir."""

    def __init__(
        self,
        root: Any = None,
        *,
        update_checker: Callable[..., Optional[UpdateInfo]] = check_for_update,
        open_url: Callable[[str], Any] = webbrowser.open,
        account_store: Optional[AccountStore] = None,
        account_transport: Any = None,
    ):
        import tkinter as tk
        from tkinter import scrolledtext

        self._update_checker = update_checker
        self._open_url = open_url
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
        self._status_key = "idle"
        self._last_match: Optional[str] = None

        self.root = root if root is not None else tk.Tk()
        self.root.title(msg("gui.title", version=__version__))
        self.root.minsize(760, 480)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # --- sarı güncelleme bandı (başta gizli) ---
        self.update_bar = tk.Frame(self.root, bg="#f7e08a", padx=8, pady=5)
        self.update_label = tk.Label(self.update_bar, text="", bg="#f7e08a", anchor="w")
        self.update_label.pack(side="left", fill="x", expand=True)
        self.update_button = tk.Button(
            self.update_bar, text=msg("gui.update.button"), command=self._open_releases
        )
        self.update_button.pack(side="right")

        # --- durum bandı ---
        self.status_var = tk.StringVar(value=status_text(self._status_key))
        self.status_label = tk.Label(
            self.root, textvariable=self.status_var, anchor="w", padx=8, pady=6
        )
        self.status_label.pack(fill="x")

        # --- hesap bandı (GÖREV 39): giriş paneli / hesap paneli / anahtar modu önerisi ---
        self.account_area = tk.Frame(self.root, padx=8)
        self.account_area.pack(fill="x")
        self._build_account_area(tk)

        # --- grup bandı: hesabın grupları arasından seçili grup (GÖREV 36/39) ---
        # GÖREV 41: anahtar profillerini yöneten ekle/adlandır/sil düğmeleri kalktı.
        self.groups: Optional[GroupSettings] = None
        group_bar = tk.Frame(self.root, padx=8)
        group_bar.pack(fill="x")
        tk.Label(group_bar, text=msg("gui.groups.label")).pack(side="left")
        self.group_var = tk.StringVar(value="")
        self.group_menu = tk.OptionMenu(group_bar, self.group_var, "")
        self.group_menu.configure(width=24)
        self.group_menu.pack(side="left", padx=(4, 8))

        # --- gömülü log alanı ---
        self.log_text = scrolledtext.ScrolledText(
            self.root, height=18, wrap="word", state="disabled"
        )
        self.log_text.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        # --- düğmeler ---
        bar = tk.Frame(self.root, padx=8, pady=8)
        bar.pack(fill="x")
        self.buttons: dict[str, Any] = {
            JOB_LIVE: tk.Button(bar, text=msg("gui.btn.live_start"), command=self.on_live),
            JOB_BACKFILL: tk.Button(bar, text=msg("gui.btn.backfill"), command=self.on_backfill),
            JOB_FIRST_SETUP: tk.Button(
                bar, text=msg("gui.btn.first_setup"), command=self.on_first_setup
            ),
            JOB_KEY_SETUP: tk.Button(
                bar, text=msg("gui.btn.key_setup"), command=self.on_key_setup
            ),
            JOB_SETTINGS: tk.Button(bar, text=msg("gui.btn.settings"), command=self.on_settings),
        }
        for job in JOBS:
            # Gelişmiş seçenek (anahtarla yeni grup) ana işlerden ayrık, sağda durur.
            side = "right" if job == JOB_KEY_SETUP else "left"
            self.buttons[job].pack(side=side, padx=(0, 6))

        self.log_handler = QueueLogHandler(self.log_queue)
        logging.getLogger().addHandler(self.log_handler)
        self.refresh_groups()  # ayarlar yüklenene kadar grup denetimleri kapalı
        self.render_account_area()

    def _build_account_area(self, tk: Any) -> None:
        """Üç panel kurulur; hangilerinin görüneceğini `render_account_area` seçer."""
        # Giriş paneli
        self.login_frame = tk.Frame(self.account_area, pady=4)
        self.login_note_var = tk.StringVar(value=msg("gui.login.heading"))
        tk.Label(self.login_frame, textvariable=self.login_note_var, anchor="w",
                 justify="left", wraplength=720).grid(row=0, column=0, columnspan=4, sticky="w")
        tk.Label(self.login_frame, text=msg("gui.login.email")).grid(row=1, column=0, sticky="w")
        self.login_email = tk.Entry(self.login_frame, width=30)
        self.login_email.grid(row=1, column=1, sticky="w", padx=(4, 12))
        tk.Label(self.login_frame, text=msg("gui.login.password")).grid(row=1, column=2, sticky="w")
        self.login_password = tk.Entry(self.login_frame, width=22, show="*")
        self.login_password.grid(row=1, column=3, sticky="w", padx=(4, 0))
        tk.Label(self.login_frame, text=msg("gui.login.label")).grid(row=2, column=0, sticky="w")
        self.login_label = tk.Entry(self.login_frame, width=30)
        self.login_label.grid(row=2, column=1, sticky="w", padx=(4, 12), pady=(2, 0))
        login_buttons = tk.Frame(self.login_frame)
        login_buttons.grid(row=2, column=2, columnspan=2, sticky="w", pady=(2, 0))
        self.login_button = tk.Button(
            login_buttons, text=msg("gui.login.button"), command=self.on_login
        )
        self.login_button.pack(side="left", padx=(0, 6))
        self.login_password.bind("<Return>", lambda _e: self.on_login())

        # Hesap paneli
        self.account_frame = tk.Frame(self.account_area, pady=4)
        self.account_var = tk.StringVar(value="")
        tk.Label(self.account_frame, textvariable=self.account_var, anchor="w",
                 justify="left").pack(side="left", fill="x", expand=True)
        self.logout_button = tk.Button(
            self.account_frame, text=msg("gui.account.logout"), command=self.on_logout
        )
        self.logout_button.pack(side="right")

    # ------------------------------------------------------------------ #
    # Hesap bandı (GÖREV 39)
    # ------------------------------------------------------------------ #

    @property
    def signed_in(self) -> bool:
        return self.session is not None and self.auth is not None

    def current_view(self) -> tuple[str, ...]:
        return account_view(
            signed_in=self.signed_in,
            expired=bool(self.auth is not None and self.auth.expired),
        )

    def render_account_area(self) -> None:
        view = self.current_view()
        frames = {
            VIEW_ACCOUNT: self.account_frame,
            VIEW_LOGIN: self.login_frame,
        }
        try:
            for frame in frames.values():
                frame.pack_forget()
            for name in view:
                frames[name].pack(fill="x")
            if self.session is not None:
                self.account_var.set(format_account_panel(self.session))
            if VIEW_LOGIN in view:
                if self.session is not None and not self.login_email.get():
                    self.login_email.insert(0, self.session.email)
                if not self.login_label.get():
                    label = (self.session.label if self.session is not None else "") or (
                        self.base_config.client_id if self.base_config is not None else ""
                    )
                    self.login_label.insert(0, label)
            self.login_button.configure(state="disabled" if self._login_busy else "normal")
        except Exception:  # noqa: BLE001 — pencere kapanırken widget yok olabilir
            pass

    def _set_login_note(self, text: str) -> None:
        try:
            self.login_note_var.set(text)
        except Exception:  # noqa: BLE001
            pass

    def on_login(self) -> None:
        """Giriş: ağ çağrısı arka planda; şifre alanı HEMEN temizlenir, şifre log'a yazılmaz."""
        if self._login_busy:
            return
        base = self.base_config
        if base is None:
            self.reload_config()
            base = self.base_config
        if base is None:
            self.append_log(msg("gui.need_setup"))
            return
        email = self.login_email.get().strip()
        password = self.login_password.get()
        label = self.login_label.get().strip() or base.client_id
        self.login_password.delete(0, "end")
        if not email or not password:
            self._set_login_note(msg("account.error.missing_fields"))
            return
        self._login_busy = True
        self._set_login_note(msg("gui.login.working"))
        self.render_account_area()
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
                self.post(lambda: self._login_failed(
                    msg("account.error.unexpected", status=type(exc).__name__)))
                return
            self.post(lambda: self.signed_in_with(session, info is not None))

        threading.Thread(target=work, daemon=True, name="collector-login").start()

    def _login_failed(self, text: str) -> None:
        self._login_busy = False
        self._set_login_note(text)
        self.append_log(text)
        self.render_account_area()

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
        self._set_login_note(msg("gui.login.heading"))
        self.append_log(msg("gui.account.signed_in", email=session.email))
        if not groups_fresh:
            self.append_log(msg("gui.account.offline", problem="auth/me"))
        self.refresh_groups()
        self.render_account_area()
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
        """401 alındı (arayüz thread'i): giriş paneli e-posta dolu açılır; işler sürer."""
        self.append_log(msg("gui.account.expired"))
        self._set_login_note(msg("gui.account.expired"))
        self.render_account_area()

    def refresh_account_async(self) -> None:
        """Kayıtlı girişle `auth/me` (arka planda); gruplar gelince seçici güncellenir."""
        session, auth, base = self.session, self.auth, self.base_config
        if session is None or auth is None or base is None:
            return
        store, transport = self.store, self._account_transport

        def work() -> None:
            context = AccountContext(session=session, auth=auth)
            try:
                context.info = account_mod.fetch_me(base.backend_url, auth.token, transport=transport)
            except account_mod.SessionExpired:
                auth.mark_expired()  # dinleyici giriş panelini açar
                return
            except AccountError as exc:
                problem = exc.message()
                self.post(lambda: self.append_log(msg("gui.account.offline", problem=problem)))
                return
            self.post(lambda: self._account_refreshed(context))

        threading.Thread(target=work, daemon=True, name="collector-account").start()

    def _account_refreshed(self, context: AccountContext) -> None:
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
            self.refresh_groups()
        self.render_account_area()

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
        if self.state.busy:
            self.append_log(msg("gui.account.busy"))
            return
        question = msg("gui.account.logout_question", email=self.session.email)
        pending = self._account_pending_count()
        if pending:
            question += msg("gui.account.logout_pending", count=pending)
        if not self._ask_yes_no(msg("gui.account.logout_title"), question):
            return
        store, transport = self.store, self._account_transport

        def done(_result: Any) -> None:
            self.session = None
            self.auth = None
            self.groups = None
            self.append_log(msg("gui.account.logged_out"))
            self.reload_config()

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
        self._refresh_status()

    def set_last_match(self, game_id: str) -> None:
        self._last_match = game_id
        self._refresh_status()

    def _refresh_status(self) -> None:
        try:
            self.status_var.set(status_text(self._status_key, self._last_match))
        except Exception:  # noqa: BLE001
            pass

    def refresh_buttons(self) -> None:
        states = self.state.button_states()
        for job, enabled in states.items():
            try:
                self.buttons[job].configure(state="normal" if enabled else "disabled")
            except Exception:  # noqa: BLE001
                pass
        try:
            self.buttons[JOB_LIVE].configure(text=msg(self.state.live_button_key()))
        except Exception:  # noqa: BLE001
            pass
        self._refresh_group_controls()

    def _refresh_group_controls(self) -> None:
        has_groups = self.groups is not None and bool(self.groups.profiles)
        enabled = self.state.groups_enabled() and has_groups
        try:
            self.group_menu.configure(state="normal" if enabled else "disabled")
        except Exception:  # noqa: BLE001
            pass

    def refresh_groups(self) -> None:
        """Seçici menüsünü profil listesinden yeniden kurar (etiketler; anahtar ASLA)."""
        try:
            menu = self.group_menu["menu"]
            menu.delete(0, "end")
            if self.groups is not None and self.groups.profiles:
                for profile in self.groups.profiles:
                    menu.add_command(
                        label=profile.label,
                        command=lambda pid=profile.id: self.on_select_group(pid),
                    )
                self.group_var.set(self.groups.selected.label)
            else:
                self.group_var.set("")
        except Exception:  # noqa: BLE001
            pass
        self._refresh_group_controls()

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
        try:
            self.root.after(PUMP_INTERVAL_MS, self.pump)
        except Exception:  # noqa: BLE001 — pencere kapandı
            pass

    # ------------------------------------------------------------------ #
    # Diyaloglar
    # ------------------------------------------------------------------ #

    def _ask_wizard(self, prompt: str, context: str) -> Optional[str]:
        from tkinter import messagebox, simpledialog

        title = msg("gui.wizard.title")
        text = f"{context}\n\n{prompt}".strip() if context else prompt.strip()
        if is_yes_no_prompt(prompt):
            answer = messagebox.askyesnocancel(title, text, parent=self.root)
            if answer is None:
                return None
            return YES_ANSWER if answer else NO_ANSWER
        return simpledialog.askstring(title, text, parent=self.root)

    def _show_info(self, text: str) -> None:
        from tkinter import messagebox

        messagebox.showinfo(msg("gui.wizard.title"), text, parent=self.root)

    def _ask_yes_no(self, title: str, question: str) -> bool:
        from tkinter import messagebox

        return bool(messagebox.askyesno(title, question, parent=self.root))

    # ------------------------------------------------------------------ #
    # Açılış
    # ------------------------------------------------------------------ #

    def bootstrap(self) -> None:
        """Pencere açıldıktan sonra: ayar yoksa sihirbaz (anahtar SORMAZ), config, kayıtlı
        giriş, sürüm kontrolü. Giriş de anahtar da yoksa giriş paneli açık kalır."""
        self.append_log(msg("gui.banner", version=__version__))
        if self.session is None and self.store.exists():
            self.session = self.store.load()  # okunamazsa None: giriş paneli
        if find_env_file() is None and not all(
            os.environ.get(k) for k in ACCOUNT_REQUIRED_ENV_KEYS
        ):
            self.append_log(msg("gui.first_run"))
            self.on_settings()
        else:
            self.reload_config(check_backend=True)
        self.start_update_check()

    def reload_config(self, *, check_backend: bool = False) -> Optional[Config]:
        """`.env` → config. GÖREV 39: anahtar artık zorunlu değil; mod = kayıtlı giriş varsa
        hesap, yoksa (anahtar varsa) anahtar modu, ikisi de yoksa giriş paneli."""
        try:
            base = load_config(require_api_key=False)
        except SystemExit as exc:  # eksik alan → sihirbaz gerekiyor
            self.config = self.base_config = None
            self.append_log(str(exc.code))
            self.render_account_area()
            return None
        except Exception as exc:  # noqa: BLE001
            self.config = self.base_config = None
            self.append_log(msg("gui.config_error", error=exc))
            self.render_account_area()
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
            self.refresh_groups()
            self.render_account_area()
            self._warn_orphan_outbox()
            self._warn_account_outbox()
            if check_backend:
                self.refresh_account_async()
            return self.config
        # GÖREV 41: giriş yoksa yalnız giriş paneli — `.env`'de eski bir anahtar olsa bile
        # anahtar modunda SESSİZCE çalışılmaz (işler girişten sonra açılır). Eski `.env` /
        # `groups.json` / outbox'a DOKUNULMAZ.
        self.auth = None
        self.config = base
        self.groups = None
        self.refresh_groups()
        if base.api_key:
            note = msg("gui.account.key_migration", count=legacy_outbox_count(base))
            self._set_login_note(note)
            self.append_log(note)
        else:
            self.append_log(msg("gui.account.need_login"))
        self.render_account_area()
        return self.config

    def start_update_check(self) -> None:
        """Açılışta TEK istek; her hata `check_for_update` içinde yutulur."""

        def work() -> None:
            info = self._update_checker(__version__)
            if info is not None:
                self.post(lambda: self.show_update(info))

        threading.Thread(target=work, daemon=True, name="collector-update").start()

    def show_update(self, info: UpdateInfo) -> None:
        try:
            self.update_label.configure(text=msg("gui.update.banner", version=info.version))
            self.update_bar.pack(fill="x", before=self.status_label)
        except Exception:  # noqa: BLE001
            pass
        self.append_log(msg("gui.update.banner", version=info.version))

    def _open_releases(self) -> None:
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
        self.refresh_buttons()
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
        self.refresh_buttons()
        self.set_status("idle")
        self.append_log(msg("gui.job.failed", job=msg(f"gui.job.name.{job}"), error=error))

    def _job_finished(
        self, job: str, result: Any, on_done: Optional[Callable[[Any], None]]
    ) -> None:
        self.state.finish()
        self.refresh_buttons()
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
                self.refresh_buttons()
                self.append_log(msg("gui.live.stopping"))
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

    # --- Yeni grup kurulumu (anahtarla) — GÖREV 41 gelişmiş seçeneği ---

    def _base_config_for_key_setup(self) -> Optional[Config]:
        """Anahtar yolu hesap İSTEMEZ: yalnız `.env`'deki adres + LoL klasörü gerekir."""
        if self.base_config is None:
            self.reload_config()
        if self.base_config is None:
            self.append_log(msg("gui.need_setup"))
        return self.base_config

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

        candidates = list(result.candidates)
        self.append_log(
            msg("gui.first_setup.listed", count=len(candidates), scanned=result.stats.scanned)
        )
        if not candidates:
            self.append_log(msg("gui.first_setup.empty"))
            return

        dialog = tk.Toplevel(self.root)
        dialog.title(msg("gui.first_setup.title"))
        dialog.transient(self.root)
        dialog.minsize(640, 360)
        tk.Label(dialog, text=heading, anchor="w", justify="left", padx=8, pady=6,
                 wraplength=760).pack(fill="x")

        # Kaydırılabilir onay kutusu listesi (Canvas + iç Frame)
        holder = tk.Frame(dialog)
        holder.pack(fill="both", expand=True, padx=8)
        canvas = tk.Canvas(holder, highlightthickness=0)
        scrollbar = tk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas)
        inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        ticks: list[Any] = []
        for candidate in candidates:  # varsayılan: hiçbiri işaretli DEĞİL
            var = tk.BooleanVar(value=False)
            ticks.append(var)
            tk.Checkbutton(
                inner, text=format_setup_row(candidate), variable=var, anchor="w",
                justify="left", wraplength=720,
            ).pack(fill="x", anchor="w")

        def set_all(value: bool) -> None:
            for var in ticks:
                var.set(value)

        def cancel() -> None:
            dialog.destroy()
            self.append_log(msg("gui.dry_run.cancelled"))

        def send() -> None:
            chosen = pick_candidates(candidates, [bool(var.get()) for var in ticks])
            if not chosen:
                dialog.destroy()
                self.append_log(msg("gui.first_setup.none_selected"))
                return
            if not self._ask_yes_no(msg("gui.first_setup.confirm_title"), confirm(len(chosen))):
                return  # liste açık kalır; kullanıcı düzeltebilir ya da vazgeçebilir
            dialog.destroy()
            self.start_job(
                job, make_work(chosen), on_done=lambda stats: self.append_log(done(stats))
            )

        buttons = tk.Frame(dialog, padx=8, pady=8)
        buttons.pack(fill="x")
        tk.Button(buttons, text=msg("gui.first_setup.select_all"),
                  command=lambda: set_all(True)).pack(side="left", padx=(0, 6))
        tk.Button(buttons, text=msg("gui.first_setup.select_none"),
                  command=lambda: set_all(False)).pack(side="left", padx=(0, 6))
        tk.Button(buttons, text=msg("gui.first_setup.cancel"), command=cancel).pack(side="right")
        tk.Button(buttons, text=msg("gui.first_setup.send"), command=send).pack(
            side="right", padx=(0, 6)
        )
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        try:
            dialog.grab_set()  # liste açıkken ana pencerede başka iş başlatılmasın
        except Exception:  # noqa: BLE001
            pass

    # --- Grup seçimi (hesabın grupları) ---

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
            self.refresh_groups()

    def _groups_ready(self) -> bool:
        return self.state.groups_enabled() and self.require_config() is not None

    def on_select_group(self, profile_id: str) -> None:
        if not self._groups_ready():
            self.refresh_groups()
            return
        groups = self._current_groups(self.config)
        try:
            profile = groups.select(profile_id)
        except GroupError as exc:
            self.append_log(exc.message())
            return
        self._save_groups()
        self.append_log(msg("gui.groups.selected", label=profile.label))

    def _ask_text(self, prompt: str, *, initial: str = "", secret: bool = False) -> Optional[str]:
        from tkinter import simpledialog

        options: dict[str, Any] = {"parent": self.root, "initialvalue": initial}
        if secret:
            options["show"] = "*"
        return simpledialog.askstring(msg("gui.key_setup.title"), prompt, **options)

    # --- Ayarlar (sihirbaz; diyaloglar arayüz thread'inde koşmalıdır) ---

    def on_settings(self) -> None:
        if not self.state.can_start(JOB_SETTINGS):
            return
        self.state.start(JOB_SETTINGS)
        self.refresh_buttons()
        self.set_status(JOB_SETTINGS)
        console = DialogConsole(
            ask=self._ask_wizard, show=self._show_info, echo=self.append_log
        )
        # GÖREV 41: anahtar HİÇ sorulmaz (hesapla giriş tek yol; varsa eski anahtar korunur).
        try:
            run_wizard(input_fn=console.read, print_fn=console.write, ask_api_key=False)
            console.flush()
            self.reload_config(check_backend=self.session is not None)
        except WizardCancelled:
            self.append_log(msg("gui.wizard.cancelled"))
        except SystemExit as exc:  # sihirbazın kontrollü iptali (ör. anahtar girilmedi)
            self.append_log(str(exc.code))
        except Exception as exc:  # noqa: BLE001
            log.exception("Wizard failed")
            self.append_log(msg("gui.job.failed", job=msg("gui.job.name.settings"), error=exc))
        finally:
            self.state.finish()
            self.refresh_buttons()
            self.set_status("idle")

    # ------------------------------------------------------------------ #
    # Kapanış
    # ------------------------------------------------------------------ #

    def on_close(self) -> None:
        if self.state.busy:
            job_name = msg(f"gui.job.name.{self.state.active}")
            if not self._ask_yes_no(
                msg("gui.close.title"), msg("gui.close.question", job=job_name)
            ):
                return
            self.stop_event.set()
        self.shutdown()

    def shutdown(self) -> None:
        logging.getLogger().removeHandler(self.log_handler)
        try:
            self.root.destroy()
        except Exception:  # noqa: BLE001
            pass

    def run(self) -> None:
        self.root.after(0, self.bootstrap)
        self.root.after(PUMP_INTERVAL_MS, self.pump)
        self.root.mainloop()


def run_gui() -> int:
    """Argümansız çalıştırmanın giriş noktası. tkinter yoksa `tkinter_available` False'tur."""
    app = CollectorApp()
    app.run()
    return 0
