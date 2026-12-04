"""FastAPI uygulaması: /api/v1 API + webui/ statik servis (api_contract §7)."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from starlette.concurrency import run_in_threadpool
from starlette.responses import Response
from starlette.types import Scope
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from .config import get_settings
from .auth_deps import (
    device_scope_guard,
    ensure_control_db,
    has_bearer,
    maybe_cleanup,
    optional_session,
)
from .db import run_migrations
from .deps import require_group
from .errors import DEVICE_SCOPE, CodedHTTPException
from .services import passwords
from .routers import (
    admin,
    auth,
    badges,
    balance,
    health,
    highlights,
    ingest,
    matches,
    meta,
    nemesis,
    players,
    profiles,
    roulette,
    submissions,
    sysadmin,
)

class NoCacheStaticFiles(StaticFiles):
    """Statik yanıtlara `Cache-Control: no-cache` ekler.

    Amaç: deploy sonrası tarayıcının eski CSS/JS'i taze index.html ile
    karıştırmasını önlemek. no-store DEĞİL: ETag/If-None-Match revalidasyonu
    (304) çalışmaya devam eder; sadece "revalidate etmeden kullanma" denir.
    Yalnız webui mount'unu etkiler, /api/v1 yanıtlarına dokunmaz.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


class ApiCacheHeadersMiddleware:
    """`/api/v1/*` yanıtlarına önbellek yalıtım başlıkları (GÖREV 37).

    Aynı URL farklı kimlik/grup başlığıyla farklı verisi döndürür:
    (a) `Vary: Cookie, Authorization, X-Group, X-API-Key` (auth_contract §3,
    GÖREV 39) HER API yanıtına eklenir; var olan Vary birleştirilir, eksik
    olan başlıklar sırayla eklenir;
    (b) uç kendi Cache-Control'ünü koymadıysa `no-store` eklenir (meta uçlarının
    `no-cache`'ine dokunulmaz). Hata yanıtları dahil — ASGI seviyesinde, yanıt
    başlangıcında uygulandığı için handler/exception ayrımı yoktur. Statik
    webui mount'u (/api/v1 dışı) etkilenmez.
    """

    PREFIX = "/api/v1"
    VARY = ("Cookie", "Authorization", "X-Group", "X-API-Key")

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if not (path == self.PREFIX or path.startswith(self.PREFIX + "/")):
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                names = [k.lower() for k, _ in headers]
                vary_idx = names.index(b"vary") if b"vary" in names else None
                if vary_idx is None:
                    headers.append((b"vary", ", ".join(self.VARY).encode("latin-1")))
                else:
                    existing = headers[vary_idx][1].decode("latin-1")
                    tokens = [t.strip().lower() for t in existing.split(",")]
                    missing = [v for v in self.VARY if v.lower() not in tokens]
                    if "*" not in tokens and missing:
                        headers[vary_idx] = (
                            headers[vary_idx][0],
                            ", ".join([existing, *missing]).encode("latin-1"),
                        )
                if b"cache-control" not in names:
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)


def _validation_detail(exc: RequestValidationError) -> str:
    """Pydantic hatalarını contract'ın tek-string Türkçe detail formatına çevirir."""
    parts = []
    for err in exc.errors()[:5]:
        loc = ".".join(str(x) for x in err["loc"] if x != "body")
        parts.append(f"{loc}: {err['msg']}" if loc else err["msg"])
    return "Şema ihlali — " + "; ".join(parts)


async def _device_scope_response(request: Request) -> Optional[JSONResponse]:
    """Bearer taşıyan istekte `optional_session`'ı (kapsam denetimi dahil)
    koşar; kapsam dışı cihaz oturumu ise 403 `device_scope` yanıtı, değilse None."""
    if request.scope.get("route") is None or not has_bearer(request):
        return None
    settings_dep = request.app.dependency_overrides.get(get_settings, get_settings)
    try:
        await run_in_threadpool(optional_session, request, Response(), settings_dep())
    except CodedHTTPException as exc:
        if exc.code != DEVICE_SCOPE:
            raise
        return JSONResponse(status_code=exc.status_code,
                            content={"detail": exc.detail, "code": exc.code})
    return None


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # GÖREV 35: her grubun dosyasına (yoksa oluşturularak) migration koşar.
        for group in settings.groups:
            run_migrations(group.db_path)
        # GÖREV 39 (auth_contract §2): hesap DB'si kendi migration dizinini alır.
        # Dosya varsa açılışta uygulanır; yoksa ilk hesap isteğinde oluşur
        # (auth_deps.ensure_control_db).
        if Path(settings.control_db_path).exists():
            ensure_control_db(settings.control_db_path)
            # auth_contract §3 "Kayıt temizliği": açılışta bir kez (sonrası
            # istek içinde en fazla günde bir; hata açılışı bozmaz).
            maybe_cleanup(settings.control_db_path, force=True)
        yield

    # auth_contract §4 (GÖREV 40): otomatik API belgeleri varsayılan KAPALI
    # (oturumsuz ziyaretçi yalnız giriş/davet/sıfırlama görür); API_DOCS=1 açar.
    docs_on = settings.api_docs
    app = FastAPI(
        title="lol-balance backend",
        lifespan=lifespan,
        # auth_contract §3 "Cihaz oturumunun kapsamı": her uca (bugün var olan
        # ve ileride eklenecek) bağlanır, diğer dependency'lerden ÖNCE koşar.
        # Denetimin kendisi auth_deps.optional_session'dadır.
        dependencies=[Depends(device_scope_guard)],
        docs_url="/docs" if docs_on else None,
        redoc_url="/redoc" if docs_on else None,
        openapi_url="/openapi.json" if docs_on else None,
    )

    # İstemci IP'si (GÖREV 30b): canlıda pod nginx ingress arkasındadır; bu
    # middleware olmadan `request.client.host` her istek için ingress IP'si
    # olur ve admin hız sınırı (deps._client_ip, api_contract "Hız sınırı")
    # herkes için TEK sayaca düşerdi. Header'a güvenme kararı YALNIZ burada
    # verilir: güvenilen proxy'den gelen isteğin `client`'ı X-Forwarded-For'daki
    # istemciyle değiştirilir; `_client_ip` header okumaz. Güvenilen liste
    # FORWARDED_ALLOW_IPS'ten gelir (varsayılan "*" — gerekçe/uyarı config.py).
    # Dockerfile uvicorn'u `--no-proxy-headers` ile başlatır: başlık TEK
    # noktada işlenir (sunucu katmanı da işlerse çift uygulanırdı).
    app.add_middleware(
        ProxyHeadersMiddleware,
        trusted_hosts=list(settings.forwarded_allow_ips),
    )

    # GÖREV 37: önbellek yalıtım başlıkları (api_contract "İstemci tarafı yalıtım").
    app.add_middleware(ApiCacheHeadersMiddleware)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        # Sözdizimi bozuk JSON gövdesi dependency'lerden ÖNCE reddedilir; cihaz
        # oturumunun kapsam yanıtı (403 device_scope) gövde doğrulamasından önce
        # gelsin diye aynı denetim burada da koşar (auth_contract §3).
        scoped = await _device_scope_response(request)
        if scoped is not None:
            return scoped
        return JSONResponse(
            status_code=422, content={"detail": _validation_detail(exc)}
        )

    @app.exception_handler(CodedHTTPException)
    async def coded_http_handler(request: Request, exc: CodedHTTPException):
        # admin_contract §4.8: detail + sabit code; durum ve başlıklar aynen.
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail, "code": exc.code},
            headers=exc.headers,
        )

    @app.exception_handler(passwords.PasswordHashBusy)
    async def password_busy_handler(request: Request, exc: passwords.PasswordHashBusy):
        # auth_contract §3 "Şifre özeti kuyruğu": bekletilmez, 503 + Retry-After.
        # Hız sınırı ayırması (auth_attempt) istisna yolunda bırakılmış olur;
        # başarısız deneme SAYILMAZ.
        return JSONResponse(
            status_code=503,
            content={"detail": passwords.BUSY_DETAIL},
            headers={"Retry-After": str(passwords.BUSY_RETRY_AFTER_S)},
        )

    api_deps = [Depends(require_group)]
    for router in (ingest.router, players.router, matches.router,
                   balance.router, admin.router, highlights.router,
                   nemesis.router, health.router, roulette.router,
                   badges.router, meta.router, submissions.router):
        app.include_router(router, prefix="/api/v1", dependencies=api_deps)

    # GÖREV 39 (auth_contract §5.1/§5.2): hesap uçları X-API-Key İSTEMEZ;
    # kimlik oturumdan gelir (auth_deps). Mevcut uçların doğrulaması değişmez.
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(sysadmin.router, prefix="/api/v1")
    # GÖREV 39 dilim C (auth_contract §6): oturum ister, X-Group İSTEMEZ.
    app.include_router(profiles.router, prefix="/api/v1")

    webui = Path(settings.webui_dir)
    if webui.is_dir():
        app.mount("/", NoCacheStaticFiles(directory=webui, html=True), name="webui")

    return app


app = create_app()
