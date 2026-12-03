# lol-balance backend

FastAPI servisi: maç ingest, oyuncu/maç yönetimi, 5v5 dengeleme (`/balance`) ve
rating orkestrasyonu. Rating matematiği bu pakette DEĞİLDİR — `rating/` paketi
(OpenSkill Plackett-Luce) çağrılır. Contract'lar: `docs/api_contract.md`,
`docs/ingest_contract.md`, `docs/db_schema.md`.

## Lokal çalıştırma

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env      # API_KEY değerini düzenleyin
.\.venv\Scripts\uvicorn app.main:app --reload
```

- API: `http://localhost:8000/api/v1/...` (tüm isteklerde `X-API-Key` header'ı zorunlu)
- `webui/` dizini repo kökünde mevcutsa `http://localhost:8000/` altından servis edilir.
- Migration'lar (`migrations/*.sql`) uygulama açılışında otomatik uygulanır.
- Not: `rating` paketi requirements üzerinden normal (editable olmayan) kurulur;
  `backend/rating/` güncellenirse `pip install -r requirements.txt` tekrar çalıştırın.

Testler:

```powershell
.\.venv\Scripts\python -m pytest tests
```

## Docker

Build context repo köküdür (webui de imaja girdiği için):

```bash
docker build -f backend/Dockerfile -t lol-balance .
docker run -d -p 8000:8000 \
  -e API_KEY=<secret> \
  -v lol-balance-data:/data \
  lol-balance
```

SQLite dosyası `/data/lol_balance.db` yolunda, `lol-balance-data` volume'unda kalıcıdır.

## .env alanları

| Alan | Zorunlu | Varsayılan | Açıklama |
|---|---|---|---|
| `API_KEY` | evet | — | Tüm `/api/v1` isteklerinde beklenen `X-API-Key` değeri |
| `DB_PATH` | hayır | `backend/data/lol_balance.db` | SQLite dosya yolu |
| `ENGINE_VERSION` | hayır | `openskill-pl-blend25-v1` | Aktif rating engine versiyonu |
| `WEBUI_DIR` | hayır | `../webui` | Statik servis edilecek dizin |
| `GROUP_<AD>_API_KEY` | hayır | — | Ek arkadaş grubu tanımlar (GÖREV 35, api_contract "Çoklu grup"). `<AD>` = `[A-Z0-9]{1,32}` (alt çizgi/küçük harf YOK; uymayan değişken grup sayılmaz, uyarı log'u). Grubun DB'si `DB_PATH` ile aynı dizinde `group_<ad küçük harf>.db` (yoksa açılışta oluşturulur, migration'lar uygulanır). Boş değer grubu tanımlamaz (uyarı log'u). İki grubun API anahtarı aynıysa (ana grup dahil) uygulama başlamaz |

### Çoklu grup (GÖREV 35)

Tek süreç birden fazla gruba hizmet eder; isteğin grubunu yalnız `X-API-Key` belirler ve
her uç yalnız o grubun SQLite dosyasını açar (oyuncular, maçlar, idempotency, rating
evrenleri, replay, rulet, collector sağlığı grup başınadır). **Tek istisna meta verisidir:**
`/meta/*` ve `/admin/meta/*` hangi gruptan çağrılırsa çağrılsın ANA grubun DB'sindeki
`meta_snapshots`'ı kullanır (admin rolü çağıranın kendi grubunda denetlenir).
Yeni grup = secret'a `GROUP_<AD>_API_KEY` ekle + yeniden başlat.
Anahtar değerleri yalnız k8s secret'ında / yerel `.env`'de yaşar, repoya yazılmaz.

## Tasarım notları

- **Incremental vs replay:** Normal ingest akışı yalnızca son rating'lerin üstüne tek
  maç uygular. `POST /admin/replay` (ve `POST /matches/{id}/void` sonrası otomatik
  tetiklenen replay) aktif `ENGINE_VERSION`'ın `rating_history` satırlarını silip valid
  maçları `played_at` sırasıyla baştan işler. Diğer engine versiyonlarının satırlarına
  dokunulmaz (db_schema ilke 3: versiyonlar yan yana yaşayabilir).
- **Ham veri immutable:** ingest gövdesi `ingest_events.payload_json`'a byte'ı byte'ına
  yazılır; rating tabloları her an bu kayıtlardan yeniden üretilebilir.
- **Idempotency:** `source_game_id` UNIQUE; aynı payload ikinci kez `200 {duplicate: true}`.
- **Kısa maç:** `duration_s < 300` otomatik `void` — veri saklanır, rating'e girmez.
- **void ⇄ unvoid (fix-2):** `POST /matches/{id}/unvoid` void'un simetriğidir; maç
  `valid` olur ve her iki evren replay edilir. Rating türetilmiş veri olduğu için
  sonuç, maç hiç void edilmemiş gibi bit-bit aynıdır. İkisi de grup admini rolü ister.
  Durum kuralları simetriktir: zaten `void` maça void → `422`, `void` olmayan maça
  unvoid → `409`, `roulette` maça ikisi de reddedilir; hiçbirinde replay koşmaz.
- **Durum değişimi + replay atomiktir (fix-3):** `void`, `unvoid` ve `roulette/unlink`
  uçlarında `matches.status` yazımı ile her iki evrenin replay'i TEK transaction'dadır
  (`services/tx.maybe_transaction` + `replay(..., join_transaction=True)`). Replay
  patlarsa durum yazımı da geri alınır — istemci `500` görür, veri tutarlı kalır.
- **Grup admini rolü (GÖREV 41, admin_contract §3):** idari uçlar (`/admin/*`,
  void/unvoid/unlink, `POST|PATCH /players`, `PUT /matches/{id}/positions|items`)
  `deps.require_group_admin` ister: oturum + `X-Group` + üyelik + (grupta
  `group_admins` satırı ya da süper yönetici). `X-Admin-Key` ve `ADMIN_KEY` env'leri
  yok sayılır. `X-API-Key` yalnız dört collector ucunda ve grubun şalteri
  (`group_settings.key_ingest_open`, satır yoksa açık) açıkken geçer. Yönetim
  eylemleri `control.db`'deki `audit_log`'a en-iyi-çaba yazılır (`services/audit.py`).
- **Hesap hız sınırı + eşzamanlılık (GÖREV 39/40, auth_contract §3):** hesap uçları
  `deps.FailureLimiter` sayacını kullanır (`AUTH_FAIL_*`; başarı sayacı sıfırlamaz).
  Kontrol + yer ayırma atomiktir (`deps.limited_attempt`, uçlarda
  `auth_deps.auth_attempt`): süren denemeler pencereye sayılır, aynı IP'nin eşzamanlı
  istekleri sınırı aşamaz; ayırma her çıkış yolunda bırakılır. Sayaç belleği sınırlıdır
  (boşalan kayıt silinir, `RATE_LIMIT_MAX_KEYS`). Şifre özeti kuyruğu da sınırlıdır
  (`services/passwords.py` `MAX_QUEUE`, `QUEUE_TIMEOUT_S`): dolunca `503` +
  `Retry-After`, deneme sayılmaz.
- **API belgeleri:** `/docs`, `/redoc`, `/openapi.json` varsayılan kapalıdır (404);
  yerelde `API_DOCS=1` ile açılır.
