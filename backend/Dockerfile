# Tek container: backend + webui statik dosyaları (api_contract §7).
# Build context REPO KÖKÜ olmalıdır (webui/ da imaja girer):
#   docker build -f backend/Dockerfile -t lol-balance .
FROM python:3.12-slim

WORKDIR /app

COPY backend/rating/ ./rating/
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app/ ./app/
COPY backend/migrations/ ./migrations/
# GÖREV 39: control.db (hesaplar) kendi migration dizinini kullanır.
COPY backend/migrations_control/ ./migrations_control/
COPY webui/ ./webui/

# GÖREV 14: Data Dragon varlıkları imaj kurulumunda indirilir (build-time
# vendoring, api_contract §8) — canlıda tarayıcı dışarı istek atmaz.
COPY deploy/fetch_ddragon.py ./fetch_ddragon.py
RUN python fetch_ddragon.py && rm fetch_ddragon.py

ENV DB_PATH=/data/lol_balance.db \
    WEBUI_DIR=/app/webui

# SQLite dosyası volume'da yaşar: docker run -v lol-balance-data:/data ...
VOLUME /data

EXPOSE 8000
# --no-proxy-headers: X-Forwarded-For uygulama içindeki ProxyHeadersMiddleware'de
# (FORWARDED_ALLOW_IPS) TEK noktada işlenir; uvicorn'un sunucu katmanı aynı
# env'i okuyup başlığı ikinci kez uygulamasın (GÖREV 30b).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
