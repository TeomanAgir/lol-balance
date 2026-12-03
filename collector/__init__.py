"""LCU Collector — biten custom maçları LCU API'den toplayıp backend'e gönderir."""

# Sürüm damgası heartbeat'le panele gider; her exe dağıtımından önce yükseltilir.
# Yayın: `git tag v<bu değer>` — .github/workflows/release.yml etiket/sürüm eşitliğini
# doğrular ve uyuşmazsa derlemeyi kırar.
# 0.2.0 — GÖREV 13 (kimlik+heartbeat) + GÖREV 14 (items) dağıtımı.
# 0.3.0 — GÖREV 16: tkinter arayüzü, güncelleme bildirimi, --windowed exe.
# 0.4.0 — GÖREV 36: çoklu grup profilleri, otomatik yönlendirme, ilk kurulum taraması.
# 0.5.0 — GÖREV 39: hesapla giriş (cihaz token'ı, DPAPI), gruplar hesaptan.
#         GÖREV 41: hesapla giriş TEK yol (anahtar yalnız "yeni grup kurulumu"), maçlar onaya
#         düşer (durum gösterilir), 403 kalıcı ret, eski outbox hesapla gönderilir.
__version__ = "0.5.0"
