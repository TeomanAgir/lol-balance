"""Pencerenin SAF görünüm mantığı (UI CHANGES madde 7) — tkinter YOK, ekransız test edilir.

Burada yalnız "ne gösterilecek" kararları vardır: sayfa yönlendirmesi, durum başlığı, maç
kartı metinleri/renk tonları, durum çipleri, grup listesi, bağlantı satırları ve kurulum
formunun doğrulaması. Widget'ları `gui_views.py` kurar, olayları `gui.CollectorApp` işler.

Kurulum formunun alan kuralları (LoL klasörü, sunucu adresi, cihaz adı) ve `.env` yazımı
`wizard.py`'dedir; CLI sihirbazı ve form AYNI fonksiyonları çağırır.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Optional, Sequence

from .history import (
    RESULT_LOSS,
    RESULT_WIN,
    STATUS_APPROVED,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_REFUSED,
    STATUS_REJECTED,
    HistoryEntry,
)
from .i18n import get_language, msg
from .wizard import check_lol_dir, client_id_or_default, normalize_backend_url

# --- sayfalar ---------------------------------------------------------------- #

PAGE_HOME = "home"
PAGE_MATCHES = "matches"
PAGE_LOG = "log"
PAGE_SETUP = "setup"
#: Üst çubuktaki sekmeler (sıra = görünüm sırası).
TABS = (PAGE_HOME, PAGE_MATCHES, PAGE_LOG)

#: Kurulum sayfasının kipleri.
SETUP_FIRST = "first"  # ayar dosyası yok: "Vazgeç" yok
SETUP_SETTINGS = "settings"  # Ayarlar düğmesiyle (ya da giriş yokken) açıldı
SETUP_RELOGIN = "relogin"  # iş koşarken oturum düştü: YALNIZ hesap alanları açık

#: Ana sayfada gösterilen son maç sayısı.
RECENT_COUNT = 3

# --- renk tonları (gui_theme bunları palete çevirir) ---
TONE_TEXT = "text"
TONE_MUTED = "muted"
TONE_BRASS = "brass"
TONE_BLUE = "blue"
TONE_RED = "red"
TONE_GREEN = "green"

# --- sunucu durumu ---
SERVER_UNKNOWN = "unknown"
SERVER_OK = "ok"
SERVER_DOWN = "down"


def initial_page(*, configured: bool, signed_in: bool) -> str:
    """İlk açılış: ayar ya da giriş yoksa kurulum sayfası, yoksa ana sayfa."""
    return PAGE_HOME if configured and signed_in else PAGE_SETUP


def setup_mode_for(*, configured: bool, busy: bool) -> str:
    if not configured:
        return SETUP_FIRST
    return SETUP_RELOGIN if busy else SETUP_SETTINGS


def display_upper(text: str, language: Optional[str] = None) -> str:
    """Başlık/düğme biçimi BÜYÜK HARF; Türkçe'de i→İ, ı→I (str.upper bunu bilmez)."""
    if (language or get_language()) == "tr":
        text = text.replace("i", "İ").replace("ı", "I")
    return text.upper()


# --- durum başlığı ------------------------------------------------------------ #


@dataclass(frozen=True)
class Headline:
    key: str  # gui.status.<key> (başlık) + gui.desc.<key> (açıklama)
    tone: str
    #: Başlığın altında eylem düğmesi (Ayarlar'a götürür) gösterilsin mi?
    settings_action: bool = False

    @property
    def title(self) -> str:
        return display_upper(msg(f"gui.status.{self.key}"))

    @property
    def description(self) -> str:
        return msg(f"gui.desc.{self.key}")


#: Canlı/iş durumları — renk tonu.
_LIVE_KEYS = {"live", "connected", "catchup"}


def headline(
    status_key: str,
    *,
    configured: bool,
    signed_in: bool,
    expired: bool,
    has_groups: bool,
) -> Headline:
    """Ana sayfanın büyük başlığı. Hesap sorunları (giriş yok/düştü) iş durumundan önce gelir:
    kullanıcıya YAPMASI GEREKENİ söyler."""
    if not configured:
        return Headline("need_setup", TONE_RED, settings_action=True)
    if not signed_in:
        return Headline("need_login", TONE_RED, settings_action=True)
    if expired:
        return Headline("expired", TONE_RED, settings_action=True)
    if not has_groups:
        return Headline("no_groups", TONE_BRASS)
    if status_key in _LIVE_KEYS:
        return Headline(status_key, TONE_GREEN)
    if status_key == "reconnecting":
        return Headline(status_key, TONE_RED)
    return Headline(status_key, TONE_TEXT)


# --- maç kartları ------------------------------------------------------------- #

#: Gönderim durumu → (çip metni anahtarı, ton).
_CHIPS = {
    STATUS_PENDING: ("gui.chip.pending", TONE_BRASS),
    STATUS_APPROVED: ("gui.chip.approved", TONE_GREEN),
    STATUS_REJECTED: ("gui.chip.rejected", TONE_RED),
    STATUS_REFUSED: ("gui.chip.rejected", TONE_RED),
    STATUS_FAILED: ("gui.chip.failed", TONE_RED),
}
_SENT_CHIP = ("gui.chip.sent", TONE_MUTED)


def chip_for(status: Optional[str]) -> tuple[str, str]:
    """`(metin, ton)` — ONAY BEKLİYOR / ONAYLANDI / REDDEDİLDİ / GÖNDERİLEMEDİ /
    (durumsuz eski backend) GÖNDERİLDİ."""
    key, tone = _CHIPS.get(status or "", _SENT_CHIP)
    return display_upper(msg(key)), tone


def result_for(result: Optional[str]) -> tuple[str, str]:
    if result == RESULT_WIN:
        return display_upper(msg("gui.card.win")), TONE_BLUE
    if result == RESULT_LOSS:
        return display_upper(msg("gui.card.loss")), TONE_RED
    return display_upper(msg("gui.card.unknown")), TONE_MUTED


def _local_moment(played_at: str) -> Optional[datetime]:
    try:
        moment = datetime.fromisoformat(str(played_at).replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment


def when_text(played_at: str, today: Optional[date] = None) -> str:
    """Bugün → `22:58`; dün → `dün`; bu yıl → `29 Kas`; daha eski → `29 Kas 2025`."""
    moment = _local_moment(played_at)
    if moment is None:
        return "?"
    today = today or date.today()
    day = moment.date()
    if day == today:
        return moment.strftime("%H:%M")
    if day == today - timedelta(days=1):
        return msg("gui.card.yesterday")
    months = msg("gui.months").split()
    month = months[day.month - 1] if len(months) == 12 else str(day.month)
    text = f"{day.day} {month}"
    return text if day.year == today.year else f"{text} {day.year}"


def duration_text(seconds: int) -> str:
    minutes, secs = divmod(max(0, int(seconds or 0)), 60)
    return f"{minutes}:{secs:02d}"


@dataclass(frozen=True)
class CardView:
    result: str
    result_tone: str
    meta: str  # "34:12 · 22:58"
    title: str
    group: str
    chip: str
    chip_tone: str


def card_view(entry: HistoryEntry, today: Optional[date] = None) -> CardView:
    result, tone = result_for(entry.result)
    chip, chip_tone = chip_for(entry.status)
    return CardView(
        result=result,
        result_tone=tone,
        meta=f"{duration_text(entry.duration_s)} · {when_text(entry.played_at, today)}",
        title=msg("gui.card.title"),
        group=entry.group_label or entry.group,
        chip=chip,
        chip_tone=chip_tone,
    )


# --- hesap / gruplar ---------------------------------------------------------- #


def account_name(session: Any) -> str:
    """Üst çubuktaki ad: seçili gruptaki oyuncu adı → herhangi bir oyuncu adı → e-postanın
    @ öncesi. Giriş yoksa boş."""
    if session is None:
        return ""
    groups = list(getattr(session, "groups", None) or [])
    selected = getattr(session, "selected", None)
    ordered = sorted(groups, key=lambda g: g.name != selected)
    for group in ordered:
        if group.players:
            return group.players[0]
    email = getattr(session, "email", "") or ""
    return email.split("@", 1)[0]


def account_initial(name: str) -> str:
    text = (name or "").strip()
    return display_upper(text[0]) if text else "?"


@dataclass(frozen=True)
class GroupItem:
    id: str
    label: str
    subtitle: str
    selected: bool


def group_items(settings: Any, session: Any = None) -> list[GroupItem]:
    """GRUPLAR listesi: etiket + "oyuncu · yönetici" alt satırı; seçili olan işaretli."""
    if settings is None or not getattr(settings, "profiles", None):
        return []
    admin = {
        g.name for g in (getattr(session, "groups", None) or []) if getattr(g, "is_admin", False)
    }
    items = []
    for profile in settings.profiles:
        parts = [", ".join(profile.players) if profile.players else msg("account.no_player")]
        if (profile.group or profile.id) in admin:
            parts.append(msg("gui.groups.admin"))
        items.append(GroupItem(
            id=profile.id,
            label=profile.label,
            subtitle=" · ".join(parts),
            selected=profile.id == settings.selected_id,
        ))
    return items


# --- bağlantı ----------------------------------------------------------------- #


@dataclass(frozen=True)
class ConnectionRow:
    label: str
    value: str
    tone: str


def connection_rows(
    *,
    client_open: Optional[bool],
    server: str,
    expired: bool,
    pending: int,
    version: str,
    update_version: Optional[str],
    update_checked: bool,
) -> list[ConnectionRow]:
    if client_open is None:
        client = ConnectionRow(msg("gui.conn.client"), "—", TONE_MUTED)
    elif client_open:
        client = ConnectionRow(msg("gui.conn.client"), msg("gui.conn.open"), TONE_GREEN)
    else:
        client = ConnectionRow(msg("gui.conn.client"), msg("gui.conn.closed"), TONE_MUTED)
    if expired:
        server_row = ConnectionRow(msg("gui.conn.server"), msg("gui.conn.need_login"), TONE_RED)
    elif server == SERVER_OK:
        server_row = ConnectionRow(msg("gui.conn.server"), msg("gui.conn.reachable"), TONE_GREEN)
    elif server == SERVER_DOWN:
        server_row = ConnectionRow(msg("gui.conn.server"), msg("gui.conn.unreachable"), TONE_RED)
    else:
        server_row = ConnectionRow(msg("gui.conn.server"), "—", TONE_MUTED)
    pending_row = ConnectionRow(
        msg("gui.conn.pending"), msg("gui.conn.pending_count", count=pending),
        TONE_BRASS if pending else TONE_MUTED,
    )
    if update_version:
        # yeni sürüm: satır yalnız bilgi verir; eylem altındaki güncelleme panelindedir
        version_row = ConnectionRow(
            msg("gui.conn.version"), msg("gui.conn.new_version", version=update_version),
            TONE_BRASS,
        )
    elif update_checked:
        version_row = ConnectionRow(
            msg("gui.conn.version"), msg("gui.conn.up_to_date", version=version), TONE_MUTED
        )
    else:
        version_row = ConnectionRow(msg("gui.conn.version"), version, TONE_MUTED)
    return [client, server_row, pending_row, version_row]


# --- kendi kendini güncelleme paneli (CHANGE_REQUESTS 2026-12-04) ------------------------ #

UPDATE_NONE = "none"  # yeni sürüm yok: panel gizli
UPDATE_OFFER = "offer"  # "Yeni sürüm X — Güncelle" düğmesi
UPDATE_CONFIRM = "confirm"  # sayfa içi kısa onay (yerel popup YOK)
UPDATE_DOWNLOADING = "downloading"  # ilerleme + İptal
UPDATE_RESTARTING = "restarting"  # kuruldu, pencere kapanıyor
UPDATE_ERROR = "error"  # kısa mesaj + "Elle indir"

#: `selfupdate` hata kodu → metin anahtarı (anahtarlar düz metin: ölü anahtar testi görür).
UPDATE_ERROR_KEYS = {
    "bad_version": "gui.update.error.bad_version",
    "not_newer": "gui.update.error.not_newer",
    "not_frozen": "gui.update.error.not_frozen",
    "no_permission": "gui.update.error.no_permission",
    "network": "gui.update.error.network",
    "bad_source": "gui.update.error.bad_source",
    "too_large": "gui.update.error.too_large",
    "bad_checksum": "gui.update.error.bad_checksum",
    "mismatch": "gui.update.error.mismatch",
    "cancelled": "gui.update.cancelled",
    "replace": "gui.update.error.replace",
    "launch": "gui.update.error.launch",
}
#: Panelde düğmenin üstünde gösterilen notlar (iş çalışırken / iptal sonrası).
UPDATE_NOTE_KEYS = {
    "busy_live": "gui.update.busy_live",
    "busy_job": "gui.update.busy_job",
    "cancelled": "gui.update.cancelled",
}

_MB = 1024 * 1024


@dataclass(frozen=True)
class UpdatePanel:
    visible: bool
    text: str = ""  # açıklama/ilerleme/hata (boş = gizli)
    tone: str = TONE_MUTED
    primary: str = ""  # ana düğme metni (boş = yok)
    secondary: str = ""  # ikincil düğme (Vazgeç / İptal / Kapat)
    manual_link: bool = False  # "Elle indir" bağlantısı
    progress: Optional[float] = None  # 0..1 ilerleme çubuğu (None = yok)


def update_error_text(code: Optional[str]) -> str:
    return msg(UPDATE_ERROR_KEYS.get(code or "", "gui.update.error.network"))


def update_progress_text(done: int, total: Optional[int]) -> tuple[str, Optional[float]]:
    """`İndiriliyor… %42 (6.3 / 15.0 MB)`; toplam bilinmiyorsa yalnız MB."""
    done_mb = f"{max(0, done) / _MB:.1f}"
    if total and total > 0:
        fraction = min(1.0, max(0.0, done / total))
        return msg("gui.update.progress", percent=int(fraction * 100), done=done_mb,
                   total=f"{total / _MB:.1f}"), fraction
    return msg("gui.update.progress_unknown", done=done_mb), None


def update_panel(
    phase: str,
    *,
    version: Optional[str],
    frozen: bool,
    note: Optional[str] = None,
    error: Optional[str] = None,
    done: int = 0,
    total: Optional[int] = None,
) -> UpdatePanel:
    """BAĞLANTI bölümündeki güncelleme panelinin ne göstereceği (saf)."""
    if not version or phase == UPDATE_NONE:
        return UpdatePanel(visible=False)
    if phase == UPDATE_CONFIRM:
        return UpdatePanel(True, msg("gui.update.confirm", version=version), TONE_TEXT,
                           primary=msg("gui.update.confirm_yes"),
                           secondary=msg("gui.update.confirm_no"))
    if phase == UPDATE_DOWNLOADING:
        text, fraction = update_progress_text(done, total)
        return UpdatePanel(True, text, TONE_TEXT, secondary=msg("gui.update.cancel"),
                           progress=fraction if fraction is not None else 0.0)
    if phase == UPDATE_RESTARTING:
        return UpdatePanel(True, msg("gui.update.restarting"), TONE_GREEN, progress=1.0)
    if phase == UPDATE_ERROR:
        return UpdatePanel(True, update_error_text(error), TONE_RED,
                           secondary=msg("gui.update.dismiss"), manual_link=True)
    # UPDATE_OFFER: kaynaktan çalışırken düğme yalnız sürüm sayfasını açar
    label = msg("gui.update.offer" if frozen else "gui.update.offer_page", version=version)
    note_text = msg(UPDATE_NOTE_KEYS[note]) if note in UPDATE_NOTE_KEYS else ""
    tone = TONE_BRASS if note in ("busy_live", "busy_job") else TONE_MUTED
    return UpdatePanel(True, note_text, tone, primary=label)


def client_running(lol_dir: Optional[Path]) -> Optional[bool]:
    """LoL client açık mı? (`lockfile` yalnız client açıkken vardır.) Klasör bilinmiyorsa None."""
    if lol_dir is None:
        return None
    try:
        return (Path(lol_dir) / "lockfile").is_file()
    except OSError:
        return False


# --- kurulum formu ------------------------------------------------------------ #

FIELD_LOL_DIR = "lol_dir"
FIELD_CLIENT_ID = "client_id"
FIELD_EMAIL = "email"
FIELD_PASSWORD = "password"
FIELD_BACKEND = "backend_url"
FORM_FIELDS = (FIELD_LOL_DIR, FIELD_CLIENT_ID, FIELD_EMAIL, FIELD_PASSWORD, FIELD_BACKEND)


@dataclass
class FormResult:
    """Doğrulama sonucu: `errors` alan → metin (boşsa form geçerli); `cleaned` yazılacak
    değerler; `warnings` alan → kabul edilen ama uyarılan durum metni."""

    errors: dict[str, str] = field(default_factory=dict)
    warnings: dict[str, str] = field(default_factory=dict)
    cleaned: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def validate_setup_form(
    values: dict[str, str],
    *,
    need_login: bool,
    signed_in_backend: Optional[str] = None,
) -> FormResult:
    """Pencere içi kurulum formu. Alan kuralları `wizard.py`'den (CLI ile ortak).

    - `need_login`: giriş yok ya da oturum düştü → e-posta + şifre zorunlu.
    - `signed_in_backend`: giriş varken sunucu adresi DEĞİŞEMEZ (token o sunucuya ait) —
      önce çıkış yapılmalı.
    """
    result = FormResult()
    lol = check_lol_dir(values.get(FIELD_LOL_DIR))
    if lol.error:
        # CLI metni girintilidir; alanın altında girintisiz gösterilir
        result.errors[FIELD_LOL_DIR] = msg(lol.error, path=lol.path).strip()
    else:
        result.cleaned[FIELD_LOL_DIR] = str(lol.path)
        if lol.warning:
            result.warnings[FIELD_LOL_DIR] = msg("gui.setup.lol_no_marker")
    result.cleaned[FIELD_CLIENT_ID] = client_id_or_default(values.get(FIELD_CLIENT_ID))
    url, _ = normalize_backend_url(values.get(FIELD_BACKEND))
    if signed_in_backend and url.rstrip("/").casefold() != signed_in_backend.rstrip("/").casefold():
        result.errors[FIELD_BACKEND] = msg("gui.setup.error.url_signed_in")
    result.cleaned[FIELD_BACKEND] = url
    if need_login:
        email = (values.get(FIELD_EMAIL) or "").strip()
        if not email:
            result.errors[FIELD_EMAIL] = msg("gui.setup.error.email_empty")
        elif "@" not in email:
            result.errors[FIELD_EMAIL] = msg("gui.setup.error.email_invalid")
        if not values.get(FIELD_PASSWORD):
            result.errors[FIELD_PASSWORD] = msg("gui.setup.error.password_empty")
        result.cleaned[FIELD_EMAIL] = email
    return result


def relogin_only_fields() -> Sequence[str]:
    """`SETUP_RELOGIN` kipinde düzenlenebilir alanlar (iş koşarken ayarlar kilitli)."""
    return (FIELD_EMAIL, FIELD_PASSWORD)


# --- adımlı kurulum (Teoman, 2026-12-04: tek sayfa form → 3 adım + ilerleme çubuğu) ---------- #

STEP_LOL_DIR = 0
STEP_DEVICE = 1
STEP_ACCOUNT = 2
STEPS = (STEP_LOL_DIR, STEP_DEVICE, STEP_ACCOUNT)
#: Adımın i18n adı: `gui.step.<ad>` (başlık) ve `gui.setup.intro.<ad>` (açıklama).
STEP_NAMES = {STEP_LOL_DIR: "lol_dir", STEP_DEVICE: "device", STEP_ACCOUNT: "account"}
#: Her adımın alanları (doğrulama hatası yalnız o adımın alanlarından okunur).
STEP_FIELDS = {
    STEP_LOL_DIR: (FIELD_LOL_DIR,),
    STEP_DEVICE: (FIELD_CLIENT_ID, FIELD_BACKEND),
    STEP_ACCOUNT: (FIELD_EMAIL, FIELD_PASSWORD),
}

#: İlerleme çubuğu bölme durumları.
STATE_DONE = "done"
STATE_ACTIVE = "active"
STATE_TODO = "todo"


def step_title(step: int) -> str:
    return {
        STEP_LOL_DIR: msg("gui.step.lol_dir"),
        STEP_DEVICE: msg("gui.step.device"),
        STEP_ACCOUNT: msg("gui.step.account"),
    }[step]


def step_counter(step: int) -> str:
    """`Adım 2 / 3`."""
    return msg("gui.step.counter", n=step + 1, total=len(STEPS))


def start_step(mode: str, *, explicit: bool) -> int:
    """Akışın açıldığı adım.

    - İlk açılış (ayar yok) ve Ayarlar düğmesi (`explicit`) → 1. adım.
    - Ayar var ama giriş yok (açılışta/çıkışta kendiliğinden) → doğrudan 3. adım (1-2 tamamlanmış
      görünür, geri dönülebilir).
    - Yeniden giriş (oturum düştü) → 3. adım, yalnız hesap alanları.
    """
    if mode == SETUP_RELOGIN:
        return STEP_ACCOUNT
    if mode == SETUP_FIRST or explicit:
        return STEP_LOL_DIR
    return STEP_ACCOUNT


@dataclass(frozen=True)
class StepState:
    step: int
    number: int  # 1-tabanlı
    title: str
    state: str  # STATE_DONE / STATE_ACTIVE / STATE_TODO
    clickable: bool


def step_states(current: int, *, mode: str) -> list[StepState]:
    """İlerleme çubuğunun bölmeleri: öncekiler tamamlanmış (tıklanınca o adıma dönülür), şimdiki
    etkin, sonrakiler soluk ve TIKLANAMAZ. Yeniden giriş kipinde geri dönülmez (ayarlar kilitli)."""
    states = []
    for step in STEPS:
        if step < current:
            state = STATE_DONE
        elif step == current:
            state = STATE_ACTIVE
        else:
            state = STATE_TODO
        states.append(StepState(
            step=step, number=step + 1, title=display_upper(step_title(step)), state=state,
            clickable=state == STATE_DONE and mode != SETUP_RELOGIN,
        ))
    return states


@dataclass(frozen=True)
class StepButtons:
    back: bool
    next: bool
    #: Son adımın bitir düğmesi metninin anahtarı (son adım değilse None).
    finish_key: Optional[str]
    cancel: bool


def finish_key(mode: str, *, need_login: bool) -> str:
    if mode == SETUP_RELOGIN:
        return "gui.setup.login"
    return "gui.setup.finish_login" if need_login else "gui.setup.save"


@dataclass
class SetupFlow:
    """Adımlı kurulumun durumu (alan DEĞERLERİ widget'larda durur; burada yalnız kip + adım)."""

    mode: str = SETUP_SETTINGS
    step: int = STEP_LOL_DIR

    @classmethod
    def open(cls, mode: str, *, explicit: bool) -> "SetupFlow":
        return cls(mode=mode, step=start_step(mode, explicit=explicit))

    @property
    def is_last(self) -> bool:
        return self.step == STEPS[-1]

    def can_go_to(self, step: int) -> bool:
        """Yalnız tamamlanmış (önceki) adıma dönülür; yeniden giriş kipinde hiç."""
        return self.mode != SETUP_RELOGIN and step in STEPS and step < self.step

    def go_to(self, step: int) -> bool:
        if not self.can_go_to(step):
            return False
        self.step = step
        return True

    def back(self) -> bool:
        return self.go_to(self.step - 1)

    def advance(self) -> bool:
        if self.is_last:
            return False
        self.step += 1
        return True

    def editable_fields(self) -> Sequence[str]:
        return relogin_only_fields() if self.mode == SETUP_RELOGIN else FORM_FIELDS

    def buttons(self, *, need_login: bool) -> StepButtons:
        return StepButtons(
            back=self.can_go_to(self.step - 1),
            next=not self.is_last,
            finish_key=finish_key(self.mode, need_login=need_login) if self.is_last else None,
            cancel=self.mode != SETUP_FIRST,
        )

    def states(self) -> list[StepState]:
        return step_states(self.step, mode=self.mode)


def step_result(result: FormResult, step: int) -> FormResult:
    """Tüm-form sonucunu tek adımın alanlarına süzer (`cleaned` olduğu gibi kalır)."""
    fields = STEP_FIELDS[step]
    return FormResult(
        errors={k: v for k, v in result.errors.items() if k in fields},
        warnings={k: v for k, v in result.warnings.items() if k in fields},
        cleaned=dict(result.cleaned),
    )


def validate_step(
    step: int,
    values: dict[str, str],
    *,
    need_login: bool,
    signed_in_backend: Optional[str] = None,
) -> FormResult:
    """İleri'ye basınca YALNIZ o adımın doğrulaması (kurallar `validate_setup_form`'la aynı)."""
    whole = validate_setup_form(values, need_login=need_login,
                                signed_in_backend=signed_in_backend)
    return step_result(whole, step)


def first_invalid_step(errors: dict[str, str]) -> Optional[int]:
    """Bitirirken hatalı alanı olan ilk adım (hepsi geçerliyse None)."""
    for step in STEPS:
        if any(name in errors for name in STEP_FIELDS[step]):
            return step
    return None
