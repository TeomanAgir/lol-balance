"""Maç geçmişi süzme + sıralama kurallarının TEK tanımı (auth_contract §6
"Süzme ve sıralama"; api_contract §2 "Oyuncunun maç geçmişi" aynı anlamı alır).

İki uç kullanır: sistem profili geçmişi (`GET /profiles/{id}/matches`) ve grup
içi oyuncu geçmişi (`GET /players/{id}/matches`). KDA oranı ifadesi, süzgeçlerin
SQL'i, sıralama adları, imleç bağlama/doğrulama kuralları ve hata metinleri
burada durur; uçlar yalnız kendi eşitlik kırılımlarını (`_TIEBREAK`) verir.

SQL ifadeleri `m` (matches) ve `mp` (yoldaki oyuncunun/sahibin
match_participants satırı) takma adlarını bekler.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
from dataclasses import dataclass
from typing import Literal, Optional

from fastapi import HTTPException

# KDA oranının TEK tanımı: (kills + assists) / max(1, deaths). K/D/A'dan biri
# NULL ise ifade NULL'dır (SQLite'ta aritmetik ve çok argümanlı MAX NULL'ı
# yayar) → `min_kda` ile eşleşmez, KDA sıralarında sona düşer. Süzgeç de sıra
# da YALNIZ bu ifadeyi kullanır; oran Python'da yeniden hesaplanmaz.
KDA_RATIO_SQL = "((mp.kills + mp.assists) * 1.0 / MAX(1, mp.deaths))"

HISTORY_SORTS = ("newest", "oldest", "kda_desc", "kda_asc", "duration_desc", "duration_asc")
HistorySort = Literal["newest", "oldest", "kda_desc", "kda_asc", "duration_desc",
                      "duration_asc"]
HistoryPosition = Literal["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]
HistoryResult = Literal["win", "loss"]
CURSOR_INVALID = "Geçersiz imleç."
CURSOR_MISMATCH = "İmleç bu süzgeç ve sıralamaya ait değil."
MIN_KDA_NOT_FINITE = "min_kda sonlu bir sayı olmalı."


@dataclass(frozen=True)
class SortKey:
    """Sıra anahtarının bir bileşeni. `expr` None → grup adı (sorgu başına
    sabit, SQL sütunu değil; karşılaştırması Python'da kurulur). `kind`
    imleç doğrulaması içindir: str | int | flag (0/1) | num."""
    expr: Optional[str]
    desc: bool
    kind: str


def _nulls_last(expr: str, desc: bool) -> tuple[SortKey, ...]:
    # Önce "NULL mu" bayrağı (0 önce), sonra değerin kendisi; NULL satırların
    # COALESCE değeri hepsinde aynı olduğu için kırılım eşitlik kırılımına kalır.
    return (SortKey(f"({expr} IS NULL)", False, "flag"),
            SortKey(f"COALESCE({expr}, 0)", desc, "num"))


def build_sort_keys(tiebreak: tuple[SortKey, ...]) -> dict[str, tuple[SortKey, ...]]:
    """Altı sıralamanın anahtarları; her birinin sonunda uç'un eşitlik
    kırılımı (ilk bileşeni `played_at` azalan olmalı — `newest` onun kendisidir)."""
    keys = {
        "newest": tiebreak,
        "oldest": (SortKey("m.played_at", False, "str"),) + tiebreak,
        "kda_desc": _nulls_last(KDA_RATIO_SQL, True) + tiebreak,
        "kda_asc": _nulls_last(KDA_RATIO_SQL, False) + tiebreak,
        # duration_s NULL olabilir (ingest'te isteğe bağlı); KDA kuralıyla aynı: sona.
        "duration_desc": _nulls_last("m.duration_s", True) + tiebreak,
        "duration_asc": _nulls_last("m.duration_s", False) + tiebreak,
    }
    assert set(keys) == set(HISTORY_SORTS)
    return keys


def check_min_kda(min_kda: Optional[float]) -> None:
    """`ge=0` sorgu doğrulamasının tamamlayıcısı: nan/inf → 422."""
    if min_kda is not None and not math.isfinite(min_kda):
        raise HTTPException(status_code=422, detail=MIN_KDA_NOT_FINITE)


@dataclass(frozen=True)
class HistoryFilters:
    champion: Optional[str] = None
    result: Optional[str] = None
    position: Optional[str] = None
    min_kda: Optional[float] = None

    def is_empty(self) -> bool:
        return self == HistoryFilters()

    def digest(self) -> str:
        """İmlecin bağlandığı süzgeç kimliği. Şampiyon SQL'deki NOCASE ile aynı
        biçimde (yalnız ASCII) küçültülür: "Ahri" ile "ahri" aynı süzgeçtir."""
        champ = self.champion
        if champ is not None:
            champ = "".join(ch.lower() if ch.isascii() else ch for ch in champ)
        raw = json.dumps([champ, self.result, self.position, self.min_kda],
                         separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def sql(self) -> tuple[str, list]:
        """` AND ...` parçaları (boş süzgeçte boş metin) + parametreleri."""
        parts: list[str] = []
        params: list = []
        if self.champion is not None:
            parts.append("mp.champion = ? COLLATE NOCASE")
            params.append(self.champion)
        if self.result == "win":
            parts.append("mp.team = m.winner_team")
        elif self.result == "loss":
            parts.append("mp.team != m.winner_team")
        if self.position is not None:
            parts.append("mp.position = ?")  # NULL koridor hiç eşleşmez
            params.append(self.position)
        if self.min_kda is not None:
            parts.append(f"{KDA_RATIO_SQL} >= ?")  # NULL oran eşleşmez
            params.append(self.min_kda)
        return "".join(f" AND {p}" for p in parts), params


def is_legacy(sort: str, filters: HistoryFilters) -> bool:
    """Parametresiz istek: imleç uç'un bugünkü biçiminde (yalın anahtar listesi)
    üretilir ve okunur — `next` değeri de geriye uyumludur."""
    return sort == "newest" and filters.is_empty()


def encode_cursor(sort: str, filters: HistoryFilters, key: list) -> str:
    body = (list(key) if is_legacy(sort, filters)
            else {"s": sort, "f": filters.digest(), "k": list(key)})
    raw = json.dumps(body, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _valid_key_value(kind: str, value) -> bool:
    if kind == "str":
        return isinstance(value, str)
    if isinstance(value, bool):
        return False
    if kind == "int":
        return isinstance(value, int)
    if kind == "flag":
        return value in (0, 1) and isinstance(value, int)
    return isinstance(value, (int, float)) and math.isfinite(value)  # num


def decode_cursor(cursor: str, sort: str, filters: HistoryFilters,
                  specs: tuple[SortKey, ...]) -> list:
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        body = json.loads(raw)
    except (ValueError, TypeError, binascii.Error, UnicodeDecodeError):
        raise HTTPException(status_code=422, detail=CURSOR_INVALID) from None
    if isinstance(body, list):
        # Eski biçim yalnız parametresiz istekte (newest, süzgeçsiz) üretilir.
        if not is_legacy(sort, filters):
            raise HTTPException(status_code=422, detail=CURSOR_MISMATCH)
        key = body
    elif isinstance(body, dict) and set(body) == {"s", "f", "k"}:
        if body["s"] != sort or body["f"] != filters.digest():
            raise HTTPException(status_code=422, detail=CURSOR_MISMATCH)
        key = body["k"]
    else:
        raise HTTPException(status_code=422, detail=CURSOR_INVALID)
    if not (isinstance(key, list) and len(key) == len(specs)
            and all(_valid_key_value(s.kind, v) for s, v in zip(specs, key))):
        raise HTTPException(status_code=422, detail=CURSOR_INVALID)
    return key


def key_columns(specs: tuple[SortKey, ...]) -> str:
    """Sayfa sorgusuna eklenecek `, <ifade> AS k<i>` sütunları (imleç anahtarı)."""
    return "".join(f", {s.expr} AS k{i}" for i, s in enumerate(specs)
                   if s.expr is not None)


def order_by(specs: tuple[SortKey, ...]) -> str:
    return ", ".join(f"{s.expr} {'DESC' if s.desc else 'ASC'}" for s in specs
                     if s.expr is not None)


def row_key(specs: tuple[SortKey, ...], row, group_name: Optional[str] = None) -> list:
    """Sayfa satırının imleç anahtarı (`key_columns` ile seçilmiş sütunlardan)."""
    return [group_name if s.expr is None else row[f"k{i}"] for i, s in enumerate(specs)]


def after_sql(specs: tuple[SortKey, ...], key: list,
              group_name: Optional[str] = None) -> tuple[str, list]:
    """Sıra anahtarında imleçten KESİN sonra gelen satırlar (sözlük sırası).
    Grup bileşeni sorgu başına sabit olduğundan Python'da doğru/yanlışa iner."""
    cond, params = "0", []
    for spec, value in reversed(list(zip(specs, key))):
        if spec.expr is None:
            if group_name == value:
                continue
            after = group_name < value if spec.desc else group_name > value
            cond, params = ("1" if after else "0"), []
            continue
        op = "<" if spec.desc else ">"
        if cond == "0":
            cond, params = f"{spec.expr} {op} ?", [value]
        elif cond == "1":
            cond, params = f"{spec.expr} {op}= ?", [value]
        else:
            cond, params = (f"({spec.expr} {op} ? OR ({spec.expr} = ? AND {cond}))",
                            [value, value, *params])
    return cond, params


def compare_keys(specs: tuple[SortKey, ...], a: list, b: list) -> int:
    """SQL ORDER BY'ın Python ikizi (gruplar arası birleştirme için). TEXT
    karşılaştırması SQLite BINARY = UTF-8 bayt sırası = Python kod noktası sırası."""
    for spec, x, y in zip(specs, a, b):
        if x == y:
            continue
        before = x > y if spec.desc else x < y
        return -1 if before else 1
    return 0
