# test_key_change_reload_g37.py — GOREV 37 kurali, GOREV 39 modeliyle yeniden yazildi:
# secili GRUP degisince tam yeniden yukleme (API anahtari modali kalkti).
#
# Oyuncu/mac id'leri gruplar arasinda cakisir; bellekteki durum (state, modul
# onbellekleri, yoldaki yanitlar) yeni gruba tasinamaz. Grup secimi sol paneldeki
# degistiriciden gelir, localStorage'da YALNIZ grup ADI olarak durur. Node yok:
# kanit app.js kaynagi uzerinde yapisal dogrulama.

import re
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app.js"


def app_text():
    return APP.read_text(encoding="utf-8")


def fn_body(text, sig):
    i = text.index(sig)
    return text[i:text.index("\n  }\n", i)]


def change_handler(text):
    i = text.index('$("#ac-group").addEventListener("change"')
    j = text.index("\n  });\n", i)
    return text[i:j]


def test_group_change_detected_against_current_group():
    h = change_handler(app_text())
    # yeni secim, bellekteki secili grupla karsilastirilir
    assert "e.target.value !== state.group" in h
    assert "reloadForGroupChange(e.target.value)" in h


def test_changed_group_is_persisted_as_name_then_page_reloaded():
    body = fn_body(app_text(), "function reloadForGroupChange(name, hash)")
    store = body.index("localStorage.setItem(AC_GROUP_STORE, name)")
    reload_call = body.index("location.reload()")
    assert store < reload_call
    assert 'const AC_GROUP_STORE = "lolbalance.group";' in app_text()


def test_same_group_does_not_reload():
    h = change_handler(app_text())
    # ayni grup (ya da bos deger) secilirse yeniden yukleme dali calismaz
    assert re.search(r"if \(e\.target\.value && e\.target\.value !== state\.group\) reloadForGroupChange", h)


def test_reload_helper_reloads_and_clears_foreign_hash():
    body = fn_body(app_text(), "function reloadForGroupChange(name, hash)")
    assert "location.reload()" in body
    assert "FAQ_HASH_RE.test(location.hash)" in body
    assert "history.replaceState" in body


def test_401_flow_opens_login_screen_not_a_key_modal():
    t = app_text()
    assert re.search(r"res\.status === 401 && !authFlow\) \{\s*acSessionLost\(\);", t)
    assert "openKeyModal" not in t and "key-modal" not in t
