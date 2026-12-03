// advisor.js — Eşleşme ekranının (GÖREV 21-FIX, app.js "mo-") SAF veri
// yardımcıları. DOM'suz ve metinsiz: meta belgelerini (GET /meta/tiers,
// /meta/counters — api_contract §8) ayrıştırır, görünen metni app.js kurar.
//
// Tarihçe: dosya GÖREV 21'in "Seçim" danışmanının analiz motoruydu (analyze,
// buildGroupIndex, kompozisyon/tempo sezgiselleri). Seçim sekmesi 2026-12-04'te
// kaldırıldı (Teoman kararı); yalnız Eşleşme ekranının kullandığı üç saf
// yardımcı kaldı. Global ad (window.PickAdvisor) uyumluluk için korunur.
//
// Veri belgelerinin HERHANGİ biri yoksa/şema dışıysa boş sonuç döner; hiçbir
// girişte throw edilmez (ekran KIRILMAZ kuralı).
(function () {
  "use strict";

  const TIERS = ["S", "A", "B"];

  const isStr = (x) => typeof x === "string" && x.trim() !== "";
  const isNum = (x) => typeof x === "number" && isFinite(x);

  // ── Tier verisi ──────────────────────────────────────────────
  // Tek girdiyi normalize eder: eski şema düz string, yeni şema {name, win_rate,
  // pick_rate}. Şema dışı değer null döner ve sessizce elenir.
  function normTierEntry(x) {
    if (isStr(x)) return { name: x.trim(), win_rate: null, pick_rate: null };
    if (x && typeof x === "object" && isStr(x.name)) {
      return {
        name: x.name.trim(),
        win_rate: isNum(x.win_rate) ? x.win_rate : null,
        pick_rate: isNum(x.pick_rate) ? x.pick_rate : null,
      };
    }
    return null;
  }

  // tiers.tiers[roleKey] → Map(ad → {tier, win_rate, pick_rate}). Aynı ad iki
  // kademede geçerse İYİ olan kazanır (dosya sırası deterministik).
  function tierIndex(tiers, roleKey) {
    const out = new Map();
    const cell = tiers && typeof tiers === "object" ? tiers[roleKey] : null;
    if (!cell || typeof cell !== "object") return out;
    TIERS.forEach(tier => {
      const arr = Array.isArray(cell[tier]) ? cell[tier] : [];
      arr.forEach(raw => {
        const e = normTierEntry(raw);
        if (!e) return;
        if (!out.has(e.name)) out.set(e.name, { tier, win_rate: e.win_rate, pick_rate: e.pick_rate });
      });
    });
    return out;
  }

  // ── Counter verisi ───────────────────────────────────────────
  // counters[roleKey][rakip] → [{champion, games, win_rate_against}] (kayıttaki
  // şampiyonun RAKİBE karşı winrate'i; yüksek = iyi counter).
  function counterRecords(counters, roleKey, enemyName) {
    const cell = counters && typeof counters === "object" ? counters[roleKey] : null;
    const arr = cell && typeof cell === "object" && Array.isArray(cell[enemyName])
      ? cell[enemyName] : [];
    return arr.filter(r => r && isStr(r.champion) && isNum(r.win_rate_against));
  }

  // TERS YÖN: rakip E, K'nin counter listesinde DÜŞÜK winrate ile geçiyorsa
  // (E, K'ye karşı kötü) → K, E'ye karşı iyidir; pct = 1 - win_rate_against.
  function reverseCounterRecords(counters, roleKey, enemyName) {
    const cell = counters && typeof counters === "object" ? counters[roleKey] : null;
    if (!cell || typeof cell !== "object") return [];
    const out = [];
    Object.keys(cell).forEach(key => {
      if (key === enemyName || !Array.isArray(cell[key])) return;
      cell[key].forEach(r => {
        if (r && r.champion === enemyName && isNum(r.win_rate_against) && r.win_rate_against < 0.5) {
          out.push({ champion: key, win_rate_against: 1 - r.win_rate_against });
        }
      });
    });
    return out;
  }

  window.PickAdvisor = { tierIndex, counterRecords, reverseCounterRecords };
})();
