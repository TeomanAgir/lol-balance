"""Pydantic request/response modelleri (docs/api_contract.md + ingest_contract.md)."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Position = Literal["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]


class ParticipantStats(BaseModel):
    model_config = ConfigDict(extra="ignore")

    kills: Optional[int] = None
    deaths: Optional[int] = None
    assists: Optional[int] = None
    gold: Optional[int] = None
    cs: Optional[int] = None
    damage_to_champs: Optional[int] = None
    vision_score: Optional[int] = None


class IngestParticipant(BaseModel):
    model_config = ConfigDict(extra="ignore")

    puuid: Optional[str] = None
    player_id: Optional[int] = None
    riot_id: Optional[str] = None
    team: Literal[100, 200]
    position: Optional[Position] = None
    champion: Optional[str] = None
    stats: Optional[ParticipantStats] = None
    # GÖREV 14 (ingest_contract "items"): maç sonu envanteri, OPSİYONEL —
    # eski exe'ler alanı hiç göndermez (alan yok/None → NULL "bilinmiyor").
    # 0-7 eleman + int kuralının tanımı services/items.validate_items'tadır
    # (detail Türkçe ve tek-string olsun diye pydantic'e bırakılmaz).
    items: Optional[Any] = None


class IngestMatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    source: Literal["lcu_eog", "manual"]
    source_game_id: str = Field(min_length=1)
    played_at: str = Field(min_length=1)  # UTC ISO8601
    duration_s: Optional[int] = None
    winner_team: Literal[100, 200]
    participants: list[IngestParticipant]
    # GÖREV 13 (ingest_contract "client_id"): gönderen cihazın kimliği.
    # OPSİYONEL — eski exe'ler alanı hiç göndermez. Trim/uzunluk kuralı
    # services/health.normalize_optional_client_id'dedir.
    client_id: Optional[str] = None


class IngestResponse(BaseModel):
    match_id: int
    duplicate: bool


class PlayerCreate(BaseModel):
    display_name: str = Field(min_length=1)
    riot_id: Optional[str] = None


class PlayerPatch(BaseModel):
    display_name: Optional[str] = Field(default=None, min_length=1)


class RatingOut(BaseModel):
    # mu/sigma/ordinal: W/L çekirdeğinin ham değerleri. perf_avg/score harman
    # engine alanlarıdır (api_contract §2): harman olmayan version'da
    # perf_avg=None, score=ordinal; alanlar her zaman mevcut.
    mu: float
    sigma: float
    ordinal: float
    perf_avg: Optional[float]
    score: float


class RoleRatingOut(BaseModel):
    # Rol evreni (api_contract §2): 5 rolün her biri HER ZAMAN döner.
    # Hiç oynanmamış rol: mu=25, sigma=25/3, perf_avg=1.0, score=0.0, matches=0.
    # Harman olmayan version'da perf_avg=None, score = mu - 3*sigma.
    mu: float
    sigma: float
    perf_avg: Optional[float]
    score: float
    matches: int


class PlayerOut(BaseModel):
    id: int
    display_name: str
    riot_id: Optional[str]
    puuid: Optional[str]
    matches_played: int
    rating: RatingOut
    role_ratings: dict[str, RoleRatingOut]
    # auth_contract §5.3 (GÖREV 39): bağlı hesabın sistem profili; null = henüz
    # kayıt olmadı. Okuma anında control.db'den çözülür, grup DB'sine yazılmaz.
    profile_id: Optional[int] = None


class LeaderboardPlayerOut(PlayerOut):
    # api_contract §5 "Sıra değişimi": `rank_delta` YALNIZ /leaderboard'da döner
    # (GET /players şekli değişmez). Salt-okur türetilmiştir, DB'ye yazılmaz.
    # Pozitif = yükseldi, negatif = düştü, 0 = değişmedi, None = karşılaştırılamaz.
    rank_delta: Optional[int]


class StatsPlayerOut(BaseModel):
    id: int
    display_name: str
    riot_id: Optional[str]


class StatsTotalsOut(BaseModel):
    # api_contract §2: maçsız oyuncuda matches=0, wins=0, losses=0, winrate=None.
    matches: int
    wins: int
    losses: int
    winrate: Optional[float]


class StatsKdaOut(BaseModel):
    # Yalnız kills/deaths/assists üçü de dolu valid maçlardan; hiç yoksa
    # PlayerStatsOut.kda tamamen None olur.
    kills_avg: float
    deaths_avg: float
    assists_avg: float
    ratio: float


class FavoriteChampionOut(BaseModel):
    # api_contract §2 [REVİZE 2026-08-15]: seçim ölçütü galibiyet SAYISI;
    # `wins` bu yüzden yanıtta açıkça döner (winrate tek başına yetmez).
    champion: str
    matches: int
    wins: int
    winrate: float


class FavoriteRoleOut(BaseModel):
    role: Position
    matches: int


class SynergyOut(BaseModel):
    # api_contract §2 `synergy` [YENİDEN TANIMLANDI — GÖREV 22, 2026-08-19]:
    # aynı takımda ≥4 ortak valid maç + POZİTİF lift skoru; yalnız GÖSTERİM
    # (rating'e girmez). W/L alanları KORUNUR — UI hem skoru hem ham sayıları
    # gösterir (dürüst gösterim kararı).
    player_id: int
    display_name: str
    matches_together: int
    wins_together: int
    winrate: float
    # Lift skoru (winrate + perf harmanı, shrinkage'lı) ve ortalama perf farkı.
    score: float
    perf_delta: float


class TopItemOut(BaseModel):
    # api_contract §2 `top_items` (GÖREV 14): yalnız SAYIM taşınır — eşya adı /
    # ikonu / tags backend'de TUTULMAZ, "favori eşya" seçimi web UI'dadır.
    item_id: int
    matches: int


class PlayerStatsOut(BaseModel):
    # api_contract §2 "Oyuncu profili (GÖREV 1)". kda / favorite_* alanları
    # veri yoksa null; synergy uygun kimse yoksa [].
    player: StatsPlayerOut
    totals: StatsTotalsOut
    kda: Optional[StatsKdaOut]
    favorite_champion: Optional[FavoriteChampionOut]
    favorite_role: Optional[FavoriteRoleOut]
    synergy: list[SynergyOut]
    top_items: list[TopItemOut]
    # auth_contract §5.3 (GÖREV 39): `player` bloğunun sahibinin profili (null =
    # kayıt olmadı). Yanıtın üst seviyesindedir; `player` şekli değişmez.
    profile_id: Optional[int] = None


class RatingHistoryStatsOut(BaseModel):
    # api_contract §2 "Rating tarihçesi": k/d/a nullable; ÜÇÜ DE null ise
    # RatingHistoryPointOut.stats tamamen None olur.
    kills: Optional[int]
    deaths: Optional[int]
    assists: Optional[int]


class RatingHistoryPointOut(BaseModel):
    # score_after = o maç SONRASI efektif score (leaderboard `score` tanımı),
    # o ana kadarki kümülatif P_avg ile; 2 ondalığa yuvarlanmış.
    match_id: int
    played_at: str
    win: bool
    champion: Optional[str]
    position: Optional[Position]
    score_after: float
    stats: Optional[RatingHistoryStatsOut]


class RatingHistoryOut(BaseModel):
    # Tam tarihçe döner: zaman aralığı filtresi SUNUCUDA YOKTUR (api_contract §2).
    player_id: int
    engine_version: str
    points: list[RatingHistoryPointOut]


class BadgeProgressOut(BaseModel):
    # api_contract §2: yalnız ilerlemesi tanımlı sınıflarda (kilometre, kimlik,
    # ilişkisel, blok, gambler). `current` hedefi AŞABİLİR (22/20 gibi).
    current: int
    target: int


class StellarQuestOut(BaseModel):
    # api_contract §2 "Kademe — ALTI SEVİYE" (Teoman revizyonu, 2026-08-19):
    # `stellar` orana değil GÖREVE bağlıdır — o rozette kariyerdeki EN UZUN
    # ardışık kazanım serisi (`best`) >= `target` (3) olmalı. Kademesiz
    # rozetlerde bu alanın kendisi (BadgeOut.stellar_quest) null'dur.
    target: int
    best: int
    met: bool


class BadgeOut(BaseModel):
    # api_contract §2 "Rozetler": yalnız `key` taşınır — rozet adı/açıklaması
    # backend'de TUTULMAZ, çeviri web UI i18n sözlüklerindedir.
    # last_match_id: rozeti son kazandıran maç (blok rozetinde bloğun son maçı,
    # eşik rozetinde eşiği tamamlayan maç); count=0 kayıtlarda null.
    # best_match_id/best_value: yalnız ölçülebilir sınıflar (record/role/personal).
    # tier/rate/next_tier_count/stellar_quest: yalnız kademeli 7 rozet (GÖREV 24
    # + perfect_quad revizyonu). Kademe KÜMÜLATİF SAYAÇLADIR (`count`) ve ASLA
    # DÜŞMEZ — `rate` SALT BİLGİDİR, kademe hesabına GİRMEZ (Teoman, 2026-08-19).
    key: str
    count: int
    last_match_id: Optional[int]
    best_match_id: Optional[int]
    best_value: Optional[float]
    tier: Optional[
        Literal["bronze", "silver", "gold", "platinum", "diamond", "stellar"]
    ]
    rate: Optional[float]
    next_tier_count: Optional[int]
    progress: Optional[BadgeProgressOut]
    stellar_quest: Optional[StellarQuestOut]


class PlayerBadgesOut(BaseModel):
    # Varsayılan (include_locked=false): yalnız count > 0 rozetler, SABİT katalog
    # sırasında; rozetsiz oyuncuda []. include_locked=true → 28 anahtarın hepsi.
    player_id: int
    matches_played: int
    badges: list[BadgeOut]


class BadgeCatalogEntryOut(BaseModel):
    # api_contract §2 "Rozet kataloğu ucu": `class` Python anahtar sözcüğü
    # olduğu için alan adı badge_class, JSON'da alias ile `class` çıkar.
    model_config = ConfigDict(populate_by_name=True)

    id: int
    key: str
    badge_class: str = Field(alias="class")
    source: str
    tiered: bool
    # yalnız tiered=true iken dolu ("standard" | "rare"); kademesizlerde null.
    tier_scale: Optional[Literal["standard", "rare"]]
    one_time: bool
    holders: int
    # roster boşken oran tanımsızdır → null.
    holders_pct: Optional[float]


class BadgeCatalogOut(BaseModel):
    # roster_size = en az 1 VALID maçı olan oyuncu sayısı.
    roster_size: int
    badges: list[BadgeCatalogEntryOut]


class HighlightsWindowOut(BaseModel):
    # api_contract §2 "Haftanın enleri": UTC ISO8601, `start < played_at <= end`.
    # fallback=True → pencere boştu, end en son valid maça çapalandı.
    start: str
    end: str
    fallback: bool


class HighlightPlayerOut(BaseModel):
    # best_player ve best_by_role kartları: GÜNCEL score + pencere maç sayısı.
    player_id: int
    display_name: str
    score: float
    matches_in_window: int


class HighlightRisingStarOut(BaseModel):
    # "Yıldız rukisi": pencere içi ordinal (mu−3σ) artışı; negatif olabilir.
    player_id: int
    display_name: str
    delta: float
    matches_in_window: int


class WeeklyHighlightsOut(BaseModel):
    # api_contract §2 "Haftanın enleri (GÖREV 2)". best_by_role 5 rolün
    # tamamını içerir; o rolde pencerede kimse oynamadıysa değeri null.
    window: HighlightsWindowOut
    best_player: Optional[HighlightPlayerOut]
    rising_star: Optional[HighlightRisingStarOut]
    best_by_role: dict[str, Optional[HighlightPlayerOut]]


class NemesisPlayerOut(BaseModel):
    # api_contract §2 "Nemesis": pair.players HER ZAMAN küçük player_id önce.
    player_id: int
    display_name: str
    wins: int


class NemesisPairOut(BaseModel):
    # Aday birim (çift, rol) üçlüsüdür: `encounters` yalnız BU roldeki
    # karşılaşmaları sayar. closeness = 1 - 2*|wins[0]/encounters - 0.5|.
    role: Position
    players: list[NemesisPlayerOut]
    encounters: int
    closeness: float


class NemesisOut(BaseModel):
    # active: maç önerisinin kullanacağı çift — weekly > all_time > null.
    all_time: Optional[NemesisPairOut]
    weekly: Optional[NemesisPairOut]
    active: Optional[Literal["weekly", "all_time"]]


class NemesisMatchOut(BaseModel):
    # POST /balance/nemesis yanıtındaki `nemesis` nesnesi; player_ids küçük
    # id önce (pair.players ile aynı sıra).
    source: Literal["weekly", "all_time"]
    role: Position
    player_ids: list[int]


class PositionsUpdate(BaseModel):
    # api_contract §3: anahtarlar bu maçın player_id'leri (JSON nesne anahtarı
    # olduğu için string), değerler rol adı veya null. Kısmi güncelleme serbest.
    # Anahtar/rol doğrulaması router'da yapılır (Türkçe detail üretebilmek için).
    positions: dict[str, Optional[str]]


class PositionsUpdateResponse(BaseModel):
    updated: int
    role_matches_replayed: int


class ItemsUpdate(BaseModel):
    # api_contract §3 (GÖREV 14): anahtarlar bu maçın player_id'leri (JSON
    # nesne anahtarı olduğu için string), değerler 0-7 elemanlı int dizisi
    # (`[]` = "bilgi var, envanter boş"). Kısmi güncelleme serbest; mevcut
    # değerin ÜZERİNE yazar. Doğrulama router + services/items'tadır
    # (Türkçe detail üretebilmek için).
    items: dict[str, Any]


class ItemsUpdateResponse(BaseModel):
    # Rating'e etkisi YOK: replay alanı bilinçli olarak yoktur.
    updated: int


class RouletteAssignmentIn(BaseModel):
    # api_contract §4.5 (GÖREV 23): tip/enum kontrolü burada; sayısal/küme
    # kuralları (10 kayıt, 5/5 takım, rol/champion benzersizliği, item_ids
    # tam 2 farklı pozitif int) services/roulette.validate_assignments'tadır
    # (detail Türkçe ve tek-string olsun diye pydantic'e bırakılmaz).
    model_config = ConfigDict(extra="ignore")

    player_id: int
    team: Literal[100, 200]
    position: Position
    champion: str
    item_ids: Any = None


class RouletteCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    assignments: list[RouletteAssignmentIn]


class RouletteCreateResponse(BaseModel):
    session_id: int
    created_at: str


class RouletteAssignmentOut(BaseModel):
    # GET /roulette/current: POST gövdesindeki 10 kayıt aynen döner.
    player_id: int
    team: Literal[100, 200]
    position: Position
    champion: str
    item_ids: list[int]


class RouletteSessionOut(BaseModel):
    session_id: int
    created_at: str
    assignments: list[RouletteAssignmentOut]


class RouletteCurrentResponse(BaseModel):
    # Açık oturum yoksa {"session": null} (api_contract §4.5).
    session: Optional[RouletteSessionOut]


class RouletteUnlinkResponse(BaseModel):
    # api_contract §4.5: başarıda maç valid olur ve HER İKİ evren replay koşar.
    status: Literal["valid"]
    matches_replayed: int
    role_matches_replayed: int


class RouletteClearResponse(BaseModel):
    # api_contract §4.5 (Teoman, 2026-08-19): silinen (match_id IS NULL) oturum sayısı.
    deleted: int


class BalanceRequest(BaseModel):
    player_ids: list[int]
    top_n: int = 3


class TeamSlotOut(BaseModel):
    player_id: int
    position: Position


class BalanceSuggestionOut(BaseModel):
    # Dengeleme HER ZAMAN rol bazlıdır (api_contract §4): takımlar oyuncu id'si
    # değil, (player_id, position) çiftleri döner.
    team_100: list[TeamSlotOut]
    team_200: list[TeamSlotOut]
    p_win_team_100: float
    quality: float


class BalanceResponse(BaseModel):
    engine_version: str
    suggestions: list[BalanceSuggestionOut]


class NemesisBalanceResponse(BalanceResponse):
    # api_contract §4 "Nemesis maçı": /balance yanıtının aynısı + `nemesis`.
    nemesis: NemesisMatchOut


class ReplayResponse(BaseModel):
    matches_replayed: int
    role_matches_replayed: int
    engine_version: str


class HeartbeatIn(BaseModel):
    # api_contract §6: client_id zorunlu (trim sonrası boş olamaz, ≤64) — bu
    # kontrol router'da yapılır ki detail Türkçe ve tek-string olsun.
    # version/outbox_pending opsiyonel/nullable.
    model_config = ConfigDict(extra="ignore")

    client_id: Optional[str] = None
    version: Optional[str] = None
    outbox_pending: Optional[int] = None


class HeartbeatResponse(BaseModel):
    ok: bool


class CollectorHealthOut(BaseModel):
    # api_contract §6. last_seen SUNUCUDA atanır (UTC Z). last_ingest_* o
    # cihazın `matches.client_id` izinden son maçı; iz yoksa null (void dahil).
    client_id: str
    last_seen: str
    version: Optional[str]
    outbox_pending: Optional[int]
    last_ingest_at: Optional[str]
    last_ingest_game_id: Optional[str]


# ── GÖREV 34: META/counter verisi (api_contract §8 "Meta verisi") ─────────


class MetaTiersOut(BaseModel):
    """`GET /meta/tiers`: tiers belgesi + {origin, snapshot_id}."""

    model_config = ConfigDict(extra="ignore")

    patch: Any = None
    updated: Any = None
    source: Any = None
    # lane -> {S|A|B: [{name, win_rate, pick_rate}]}; tohum dosyada eski düz
    # string biçimi de bulunabilir (web UI onu da okur) → eleman tipi serbest.
    tiers: dict[str, dict[str, list[Any]]]
    origin: Literal["snapshot", "seed"]
    snapshot_id: Optional[int] = None


class MetaCountersOut(BaseModel):
    """`GET /meta/counters`: counters belgesi + {origin, snapshot_id}."""

    model_config = ConfigDict(extra="ignore")

    patch: Any = None
    updated: Any = None
    source: Any = None
    counters: dict[str, dict[str, list[Any]]]
    origin: Literal["snapshot", "seed"]
    snapshot_id: Optional[int] = None


class MetaActiveOut(BaseModel):
    origin: Literal["snapshot", "seed"]
    snapshot_id: Optional[int] = None
    patch: Optional[str] = None
    updated: Optional[str] = None
    source: Optional[str] = None
    created_at: Optional[str] = None
    trigger: Optional[str] = None
    tiers_entries: int
    counters_anchors: int
    counters_rows: int


class MetaDDragonOut(BaseModel):
    vendored: Optional[str] = None
    latest: Optional[str] = None


class MetaStatusOut(BaseModel):
    active: Optional[MetaActiveOut] = None
    ddragon: MetaDDragonOut
    age_days: Optional[int] = None
    state: Literal["up_to_date", "update_available", "empty", "unknown"]
    running: bool


class MetaRefreshIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    dry_run: bool = False
    force: bool = False
    region: str = Field(default="global", min_length=1, max_length=32,
                        pattern=r"^[A-Za-z0-9_\-]+$")
    tier: str = Field(default="platinum_plus", min_length=1, max_length=32,
                      pattern=r"^[A-Za-z0-9_\-]+$")


class MetaBeforeOut(BaseModel):
    origin: Literal["snapshot", "seed"]
    snapshot_id: Optional[int] = None
    patch: Optional[str] = None
    updated: Optional[str] = None
    tiers_entries: int
    counters_anchors: int
    counters_rows: int


class MetaAfterOut(BaseModel):
    patch: str
    updated: str
    source: str
    dd_version: str
    tiers_entries: int
    counters_anchors: int
    counters_rows: int


class MetaDiffSummaryOut(BaseModel):
    tiers_added: int
    tiers_removed: int
    tiers_moved: int
    counters_added: int
    counters_removed: int
    counters_changed: int


class MetaDiffOut(BaseModel):
    # lane -> {added: [[name, tier]], removed: [[name, tier]],
    #          moved: [[name, from, to]], counts: {S, A, B}}
    tiers: dict[str, dict[str, Any]]
    # lane -> {added: [name], removed: [name], changed: [name], anchors: int}
    counters: dict[str, dict[str, Any]]
    summary: MetaDiffSummaryOut


class MetaGuardOut(BaseModel):
    ok: bool
    loss_ratio: float
    empty_lanes: list[str]
    reasons: list[str]


class MetaRefreshOut(BaseModel):
    written: bool
    dry_run: bool
    snapshot_id: Optional[int] = None
    reason: Optional[Literal["already_current", "guard_rejected"]] = None
    before: Optional[MetaBeforeOut] = None
    after: MetaAfterOut
    ddragon: MetaDDragonOut
    diff: MetaDiffOut
    guard: MetaGuardOut
    warnings: list[str]
    duration_ms: int


class MetaHistoryItemOut(BaseModel):
    id: int
    created_at: str
    trigger: str
    patch: str
    updated: Optional[str] = None
    source: str
    dd_version: str
    is_active: bool
    tiers_entries: int
    counters_anchors: int
    counters_rows: int
    summary: MetaDiffSummaryOut
    warnings_count: int


class MetaHistoryOut(BaseModel):
    active_id: Optional[int] = None
    items: list[MetaHistoryItemOut]


class MetaActivateOut(BaseModel):
    active_id: int
    patch: str


# ── GÖREV 39: hesap uçları (auth_contract §5.1/§5.2) ─────────────────────
# Şifre kuralı 8–128 karakter (§3). Giriş/silme/değiştirmede MEVCUT şifre
# uzunlukla sınanmaz (yanlış şifre tek tip yanıt alsın); üst sınır yalnız
# aşırı gövdeleri keser.


class LoginIn(BaseModel):
    email: str = Field(max_length=1024)
    password: str = Field(max_length=1024)


class DeviceLoginIn(LoginIn):
    label: str = Field(min_length=1, max_length=64)


class DeviceLoginOut(BaseModel):
    token: str
    expires_at: str


class InvitePreviewIn(BaseModel):
    # auth_contract §5.1: token HİÇBİR uçta URL'de taşınmaz; hep gövdededir.
    token: str = Field(max_length=1024)


class InviteAcceptIn(BaseModel):
    token: str = Field(max_length=1024)
    email: Optional[str] = Field(default=None, max_length=1024)
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str = Field(min_length=8, max_length=128)


class ResetRequestIn(BaseModel):
    email: str = Field(max_length=1024)


class ResetIn(BaseModel):
    token: str = Field(max_length=1024)
    new_password: str = Field(min_length=8, max_length=128)


class AccountDeleteIn(BaseModel):
    password: str = Field(max_length=1024)


class InviteCreateIn(BaseModel):
    group: str = Field(max_length=64)
    player_id: int
    email: Optional[str] = Field(default=None, max_length=1024)


class BulkInviteIn(BaseModel):
    group: str = Field(max_length=64)


# ── GÖREV 39: sistem profili vitrini (auth_contract §6) ───────────────────
class ShowcaseBadgeIn(BaseModel):
    group: str = Field(max_length=64)
    badge: str = Field(max_length=64)


class ShowcasePinIn(BaseModel):
    group: str = Field(max_length=64)
    match_id: int


class ShowcaseIn(BaseModel):
    # En çok 6 rozet kuralı router'da (Türkçe detail); burada yalnız aşırı
    # gövde kesilir.
    badges: list[ShowcaseBadgeIn] = Field(default_factory=list, max_length=64)
    pinned_match: Optional[ShowcasePinIn] = None


# ── GÖREV 41: yönetim (admin_contract §5/§6/§7) ───────────────────────────
# Tür ve gerekçe kuralları router'da (Türkçe detail) doğrulanır; burada yalnız
# aşırı gövde kesilir. Tür serbest metin (genişlemeye açık; v1 kümesi
# services/admin.BAN_KINDS).
class BanCreateIn(BaseModel):
    profile_id: int
    kind: str = Field(max_length=32)
    reason: str = Field(max_length=2000)


class BanRequestCreateIn(BaseModel):
    profile_id: int
    kind: str = Field(max_length=32)
    reason: str = Field(max_length=2000)


class BanRequestAcceptIn(BaseModel):
    kind: Optional[str] = Field(default=None, max_length=32)


class GroupSettingsIn(BaseModel):
    # Yeni ayar = yeni alan (grup ayarları anahtar-değerdir). En az bir alan
    # verilmelidir (router'da 422).
    key_ingest_open: Optional[bool] = None
