let materialsCatalog = [];
let materialFamilies = []; // Raggruppamento delle rarità in un'unica voce per famiglia!
let matIdToFamilyId = {};
let allCharacters = [];
let aggregatedMaterials = [];
let officialCharactersList = [];
let officialWeaponsList = [];
let captureRunning = true;
let displayLang = "bilingual";
let inventoryTrackedOnly = false;

// Stato del Modal Visual Builder
let modalEntryKind = "character"; // 'character' | 'weapon'
let modalMatCat = "all";
let modalSelectedFamilyIds = new Set(); // Famiglie selezionate (es. 1 famiglia mob = tutte e 3 le rarità!)
let modalSelectedGoals = []; // Array calcolato di { material_id, current_qty, target_qty }
let ws = null;

const FALLBACK_ICON =
  "data:image/svg+xml;utf8," +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64"><rect width="64" height="64" rx="12" fill="#171d2b"/><text x="50%" y="55%" dominant-baseline="middle" text-anchor="middle" fill="#d3bc8e" font-size="28">✦</text></svg>'
  );

const CATEGORY_LABELS = {
  gem: "Gemme Elementali",
  local_specialty: "Specialità Locale",
  mob_drop: "Drop Mob / Elite",
  boss: "Boss PG",
  weapon_material: "Dominio Armi",
  talent: "Talenti",
  custom: "Custom",
};

/* =========================================================================
   TABELLE DI SCALING UFFICIALI DI GENSHIN IMPACT (LIVELLO & TALENTI)
   ========================================================================= */

// Ascensione Personaggio per fase (0..6) cumulativa:
const CHAR_ASC_CUMULATIVE = {
  0: { specialty: 0, boss: 0, mob: [0, 0, 0], gem: [0, 0, 0, 0] },
  1: { specialty: 3, boss: 0, mob: [3, 0, 0], gem: [1, 0, 0, 0] },
  2: { specialty: 13, boss: 2, mob: [18, 0, 0], gem: [1, 3, 0, 0] },
  3: { specialty: 33, boss: 6, mob: [18, 12, 0], gem: [1, 9, 0, 0] },
  4: { specialty: 63, boss: 14, mob: [18, 30, 0], gem: [1, 9, 3, 0] },
  5: { specialty: 108, boss: 26, mob: [18, 30, 12], gem: [1, 9, 9, 0] },
  6: { specialty: 168, boss: 46, mob: [18, 30, 36], gem: [1, 9, 9, 6] },
};

// Costo per SINGOLO Talento da Liv. startLvl (1..10) a Liv. targetLvl (1..10):
function getSingleTalentCost(targetLvl, startLvl = 1) {
  const books = [0, 0, 0]; // [2★, 3★, 4★]
  const mob = [0, 0, 0]; // [1★, 2★, 3★]
  let weekly = 0;
  let crown = 0;

  const steps = {
    2: { b: [0, 3], m: [0, 6], w: 0, c: 0 },
    3: { b: [1, 2], m: [1, 3], w: 0, c: 0 },
    4: { b: [1, 4], m: [1, 4], w: 0, c: 0 },
    5: { b: [1, 6], m: [1, 6], w: 0, c: 0 },
    6: { b: [1, 9], m: [1, 9], w: 0, c: 0 },
    7: { b: [2, 4], m: [2, 4], w: 1, c: 0 },
    8: { b: [2, 6], m: [2, 6], w: 1, c: 0 },
    9: { b: [2, 12], m: [2, 9], w: 2, c: 0 },
    10: { b: [2, 16], m: [2, 12], w: 2, c: 1 },
  };

  const fromLv = Math.max(2, (startLvl || 1) + 1);
  for (let lv = fromLv; lv <= targetLvl; lv++) {
    const s = steps[lv];
    if (s) {
      books[s.b[0]] += s.b[1];
      mob[s.m[0]] += s.m[1];
      weekly += s.w;
      crown += s.c;
    }
  }
  return { books, mob, weekly, crown };
}

// Ascensione Arma 5★ per fase (0..6) cumulativa:
const WEAPON_5_ASC_CUMULATIVE = {
  0: { domain: [0, 0, 0, 0], elite: [0, 0, 0], common: [0, 0, 0] },
  1: { domain: [5, 0, 0, 0], elite: [5, 0, 0], common: [3, 0, 0] },
  2: { domain: [5, 5, 0, 0], elite: [23, 0, 0], common: [15, 0, 0] },
  3: { domain: [5, 14, 0, 0], elite: [23, 9, 0], common: [15, 9, 0] },
  4: { domain: [5, 14, 5, 0], elite: [23, 27, 0], common: [15, 23, 0] },
  5: { domain: [5, 14, 14, 0], elite: [23, 27, 14], common: [15, 23, 9] },
  6: { domain: [5, 14, 14, 6], elite: [23, 27, 41], common: [15, 23, 27] },
};

/* =========================================================================
   COSTRUZIONE AUTOMATICA DELLE FAMIGLIE DI MATERIALI (1 ICONA PER GRUPPO!)
   ========================================================================= */

function buildMaterialFamilies() {
  materialFamilies = [];
  matIdToFamilyId = {};

  const sorted = [...materialsCatalog].sort((a, b) => (a.item_id || 999999) - (b.item_id || 999999));

  // 1. Local Specialties (singoli)
  sorted
    .filter((m) => m.category === "local_specialty")
    .forEach((m) => {
      const famId = `fam_${m.id}`;
      matIdToFamilyId[m.id] = famId;
      materialFamilies.push({
        family_id: famId,
        type: "local_specialty",
        filter_cat: "local_specialty",
        tiers: [m.id],
        rep: m,
        badge: "Specialità (fino a 168x)",
      });
    });

  // 2. Boss Materials (4★ = World Boss Ascensione, 5★ = Weekly Boss Talenti)
  sorted
    .filter((m) => m.category === "boss")
    .forEach((m) => {
      const famId = `fam_${m.id}`;
      const isWeekly = (m.rarity || 4) >= 5;
      matIdToFamilyId[m.id] = famId;
      materialFamilies.push({
        family_id: famId,
        type: isWeekly ? "boss_weekly" : "boss_world",
        filter_cat: isWeekly ? "boss_weekly" : "boss_world",
        tiers: [m.id],
        rep: m,
        badge: isWeekly ? "Boss Settimanale (Talenti)" : "Boss Ascensione (fino a 46x)",
      });
    });

  // 3. Mob Drops (gruppi consecutivi da 3 rarità: [1★, 2★, 3★] Comuni oppure [2★, 3★, 4★] Elite)
  const mobs = sorted.filter((m) => m.category === "mob_drop");
  for (let i = 0; i < mobs.length; i += 3) {
    const grp = mobs.slice(i, i + 3);
    if (grp.length === 3) {
      const rep = grp[2]; // Mostra l'icona di rarità più alta del set
      const famId = `fam_mob_${grp[0].id}`;
      const isElite = (grp[0].rarity || 1) >= 2;
      grp.forEach((x) => (matIdToFamilyId[x.id] = famId));
      materialFamilies.push({
        family_id: famId,
        type: isElite ? "mob_elite" : "mob_common",
        filter_cat: "mob_drop",
        tiers: grp.map((x) => x.id),
        rep,
        search_blob: grp.map((x) => `${x.name_en} ${x.name_it}`).join(" ").toLowerCase(),
        badge: isElite ? "Set Elite 2★-4★ (Armi)" : "Set Mob 1★-3★ (PG & Armi)",
      });
    }
  }

  // 4. Talent Books (gruppi consecutivi da 3 rarità: [2★, 3★, 4★], esclusa Corona 104319 che viene aggiunta in automatico al liv. 10)
  const tals = sorted.filter((m) => m.category === "talent" && m.item_id !== 104319);
  for (let i = 0; i < tals.length; i += 3) {
    const grp = tals.slice(i, i + 3);
    if (grp.length === 3) {
      const rep = grp[2]; // Philosophies (4★)
      const famId = `fam_tal_${grp[0].id}`;
      grp.forEach((x) => (matIdToFamilyId[x.id] = famId));
      materialFamilies.push({
        family_id: famId,
        type: "talent_books",
        filter_cat: "talent",
        tiers: grp.map((x) => x.id),
        rep,
        search_blob: grp.map((x) => `${x.name_en} ${x.name_it}`).join(" ").toLowerCase(),
        badge: "Set Libri Talenti (2★-4★)",
      });
    }
  }

  // 5. Weapon Ascension Domain Materials (gruppi consecutivi da 4 rarità: [2★, 3★, 4★, 5★])
  const weaps = sorted.filter((m) => m.category === "weapon_material");
  for (let i = 0; i < weaps.length; i += 4) {
    const grp = weaps.slice(i, i + 4);
    if (grp.length === 4) {
      const rep = grp[3]; // 5★ icon
      const famId = `fam_wp_${grp[0].id}`;
      grp.forEach((x) => (matIdToFamilyId[x.id] = famId));
      materialFamilies.push({
        family_id: famId,
        type: "weapon_domain",
        filter_cat: "weapon_material",
        tiers: grp.map((x) => x.id),
        rep,
        search_blob: grp.map((x) => `${x.name_en} ${x.name_it}`).join(" ").toLowerCase(),
        badge: "Set Dominio Armi (2★-5★)",
      });
    }
  }

  // 5b. Elemental Ascension Gems (gruppi consecutivi da 4 rarità: [2★ Sliver, 3★ Fragment, 4★ Chunk, 5★ Gemstone])
  const gems = sorted.filter((m) => m.category === "gem");
  for (let i = 0; i < gems.length; i += 4) {
    const grp = gems.slice(i, i + 4);
    if (grp.length === 4) {
      const rep = grp[3]; // 5★ Gemstone icon
      const famId = `fam_gem_${grp[0].id}`;
      grp.forEach((x) => (matIdToFamilyId[x.id] = famId));
      materialFamilies.push({
        family_id: famId,
        type: "elemental_gem",
        filter_cat: "gem",
        tiers: grp.map((x) => x.id),
        rep,
        search_blob: grp.map((x) => `${x.name_en} ${x.name_it}`).join(" ").toLowerCase(),
        badge: "Set Gemme Elementali (2★-5★)",
      });
    }
  }

  // 6. Eventuali materiali Custom
  sorted
    .filter((m) => m.category === "custom")
    .forEach((m) => {
      const famId = `fam_${m.id}`;
      matIdToFamilyId[m.id] = famId;
      materialFamilies.push({
        family_id: famId,
        type: "custom",
        filter_cat: "all",
        tiers: [m.id],
        rep: m,
        badge: "Custom",
      });
    });
}

function getMaterialById(matId) {
  return materialsCatalog.find((m) => m.id === matId) || null;
}

function getFamilyById(famId) {
  return materialFamilies.find((f) => f.family_id === famId) || null;
}

function getIconUrl(itemOrId) {
  if (!itemOrId) return FALLBACK_ICON;
  if (typeof itemOrId === "object") {
    if (itemOrId.icon_url) return itemOrId.icon_url;
    const found = getMaterialById(itemOrId.material_id || itemOrId.id);
    return found && found.icon_url ? found.icon_url : FALLBACK_ICON;
  }
  const found = getMaterialById(itemOrId);
  return found && found.icon_url ? found.icon_url : FALLBACK_ICON;
}

function formatMaterialName(item) {
  if (!item) return "";
  if (displayLang === "en") return item.name_en;
  if (displayLang === "it") return item.name_it;
  if ((item.name_en || "").toLowerCase() === (item.name_it || "").toLowerCase()) return item.name_en;
  return `${item.name_en} / ${item.name_it}`;
}

function setDisplayLang(lang) {
  displayLang = lang;
  renderCharacters();
  renderInventory();
}

function switchTab(tabId) {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabId);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === tabId);
  });
  if (tabId === "tab-logs") {
    loadRecentLoot();
  }
}

function initTalentDropdowns() {
  const pairs = [
    ["cur-talent-na-select", "NA"],
    ["cur-talent-e-select", "E"],
    ["cur-talent-q-select", "Q"],
    ["talent-na-select", "NA"],
    ["talent-e-select", "E"],
    ["talent-q-select", "Q"],
  ];
  pairs.forEach(([id, prefix]) => {
    const sel = document.getElementById(id);
    if (!sel) return;
    sel.innerHTML = Array.from({ length: 10 }, (_, i) => i + 1)
      .map((lv) => `<option value="${lv}">${prefix}: Liv. ${lv}</option>`)
      .join("");
    sel.value = "1";
  });
}

async function fetchInitialData() {
  const [matsRes, charsRes, trackerRes, offCharsRes, offWeapsRes] = await Promise.all([
    fetch("/api/materials"),
    fetch("/api/characters"),
    fetch("/api/tracker/active"),
    fetch("/api/official-characters"),
    fetch("/api/official-weapons"),
  ]);
  materialsCatalog = await matsRes.json();
  buildMaterialFamilies();
  allCharacters = await charsRes.json();
  const tracker = await trackerRes.json();
  aggregatedMaterials = tracker.aggregated_materials || [];
  officialCharactersList = await offCharsRes.json();
  officialWeaponsList = await offWeapsRes.json();
  captureRunning = tracker.capture_running;
  syncHudControls(tracker.hud_config);

  updateCaptureButton();
  renderAggregatedSummary();
  renderCharacters();
  renderInventory();
  loadRecentLoot();
}

let currentHudConfig = {
  mode: "always",
  anchor: "top-center",
  autohide_sec: 6,
  orientation: "horizontal",
  grouping: "family",
  max_per_row: 8,
  scale: 100,
  bg_opacity: 82,
  offset_x: 0,
  offset_y: 8,
  show_names: false,
  show_bars: true,
  show_alchemy: true,
  show_completed: false,
};

function syncHudControls(hudCfg) {
  if (!hudCfg) return;
  currentHudConfig = { ...currentHudConfig, ...hudCfg };

  const modeSel = document.getElementById("hud-mode-select");
  const anchorSel = document.getElementById("hud-anchor-select");
  if (modeSel && currentHudConfig.mode) modeSel.value = currentHudConfig.mode;
  if (anchorSel && currentHudConfig.anchor) anchorSel.value = currentHudConfig.anchor;

  const setVal = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.value = val;
  };
  const setChk = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.checked = Boolean(val);
  };
  const setTxt = (id, txt) => {
    const el = document.getElementById(id);
    if (el) el.textContent = txt;
  };

  setVal("hc-anchor", currentHudConfig.anchor);
  setVal("hc-mode", currentHudConfig.mode);
  setVal("hc-autohide-sec", currentHudConfig.autohide_sec);
  setVal("hc-offset-x", currentHudConfig.offset_x);
  setTxt("hc-offset-x-val", `${currentHudConfig.offset_x} px`);
  setVal("hc-offset-y", currentHudConfig.offset_y);
  setTxt("hc-offset-y-val", `${currentHudConfig.offset_y} px`);
  setVal("hc-scale", currentHudConfig.scale);
  setTxt("hc-scale-val", `${currentHudConfig.scale}%`);
  setVal("hc-opacity", currentHudConfig.bg_opacity);
  setTxt("hc-opacity-val", `${currentHudConfig.bg_opacity}%`);
  setVal("hc-orientation", currentHudConfig.orientation);
  setVal("hc-grouping", currentHudConfig.grouping);
  setVal("hc-max-row", currentHudConfig.max_per_row);
  setChk("hc-show-names", currentHudConfig.show_names);
  setChk("hc-show-bars", currentHudConfig.show_bars);
  setChk("hc-show-alchemy", currentHudConfig.show_alchemy);
  setChk("hc-show-completed", currentHudConfig.show_completed);
}

async function updateHudConfigFromUI() {
  const modeSel = document.getElementById("hud-mode-select");
  const anchorSel = document.getElementById("hud-anchor-select");
  const mode = modeSel ? modeSel.value : currentHudConfig.mode;
  const anchor = anchorSel ? anchorSel.value : currentHudConfig.anchor;
  const nextCfg = { ...currentHudConfig, mode, anchor };
  syncHudControls(nextCfg);
  await fetch("/api/hud/config", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(nextCfg),
  });
}

function openHudCustomizerModal() {
  syncHudControls(currentHudConfig);
  const modal = document.getElementById("hud-customizer-modal");
  if (modal) modal.classList.remove("hidden");
}

function closeHudCustomizerModal() {
  const modal = document.getElementById("hud-customizer-modal");
  if (modal) modal.classList.add("hidden");
}

let _hudSaveTimer = null;
function saveHudCustomConfig() {
  const getVal = (id, def) => {
    const el = document.getElementById(id);
    return el ? el.value : def;
  };
  const getChk = (id, def) => {
    const el = document.getElementById(id);
    return el ? Boolean(el.checked) : def;
  };

  const payload = {
    anchor: getVal("hc-anchor", "top-center"),
    mode: getVal("hc-mode", "always"),
    autohide_sec: Math.max(2, Math.min(30, parseInt(getVal("hc-autohide-sec", "6"), 10) || 6)),
    offset_x: Math.max(0, parseInt(getVal("hc-offset-x", "0"), 10) || 0),
    offset_y: Math.max(0, parseInt(getVal("hc-offset-y", "8"), 10) || 0),
    scale: Math.max(60, Math.min(180, parseInt(getVal("hc-scale", "100"), 10) || 100)),
    bg_opacity: Math.max(0, Math.min(100, parseInt(getVal("hc-opacity", "82"), 10))),
    orientation: getVal("hc-orientation", "horizontal"),
    grouping: getVal("hc-grouping", "family"),
    max_per_row: Math.max(1, Math.min(16, parseInt(getVal("hc-max-row", "8"), 10) || 8)),
    show_names: getChk("hc-show-names", false),
    show_bars: getChk("hc-show-bars", true),
    show_alchemy: getChk("hc-show-alchemy", true),
    show_completed: getChk("hc-show-completed", false),
  };

  currentHudConfig = { ...currentHudConfig, ...payload };
  const modeSel = document.getElementById("hud-mode-select");
  const anchorSel = document.getElementById("hud-anchor-select");
  if (modeSel) modeSel.value = payload.mode;
  if (anchorSel) anchorSel.value = payload.anchor;

  clearTimeout(_hudSaveTimer);
  _hudSaveTimer = setTimeout(async () => {
    await fetch("/api/hud/config", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
  }, 60);
}

async function resetHudCustomConfig() {
  const defaults = {
    mode: "always",
    anchor: "top-center",
    autohide_sec: 6,
    orientation: "horizontal",
    grouping: "family",
    max_per_row: 8,
    scale: 100,
    bg_opacity: 82,
    offset_x: 0,
    offset_y: 8,
    show_names: false,
    show_bars: true,
    show_alchemy: true,
    show_completed: false,
  };
  syncHudControls(defaults);
  await fetch("/api/hud/config", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(defaults),
  });
}

function connectWebSocket() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  ws = new WebSocket(`${proto}//${location.host}/ws/live`);

  ws.onopen = () => {
    const badge = document.getElementById("ws-badge");
    badge.textContent = "● Live WebSocket";
    badge.className = "badge badge-ok";
  };

  ws.onmessage = async (event) => {
    const data = JSON.parse(event.data);
    captureRunning = Boolean(data.capture_running);
    if (typeof data.bag_live_running === "boolean") {
      bagLiveRunning = data.bag_live_running;
      updateBagLiveUI();
    }
    if (typeof data.bag_auto_click_running === "boolean") {
      bagAutoClickRunning = data.bag_auto_click_running;
      updateBagLiveUI();
    }
    if (Array.isArray(data.aggregated_materials)) {
      aggregatedMaterials = data.aggregated_materials;
    }
    if (data.hud_config) {
      syncHudControls(data.hud_config);
    }
    updateCaptureButton();

    if (data.type === "loot" && data.loot_event) {
      showToast(data.loot_event);
    }

    const [matsRes, charsRes, offCharsRes, offWeapsRes] = await Promise.all([
      fetch("/api/materials"),
      fetch("/api/characters"),
      fetch("/api/official-characters"),
      fetch("/api/official-weapons"),
    ]);
    materialsCatalog = await matsRes.json();
    buildMaterialFamilies();
    allCharacters = await charsRes.json();
    officialCharactersList = await offCharsRes.json();
    officialWeaponsList = await offWeapsRes.json();

    // Non sovrascrivere i campi input numerici se l'utente ci sta digitando dentro!
    const activeTag = document.activeElement ? document.activeElement.tagName : "";
    if (activeTag !== "INPUT") {
      renderAggregatedSummary();
      renderCharacters();
      renderInventory();
    }
    loadRecentLoot();
  };

  ws.onclose = () => {
    const badge = document.getElementById("ws-badge");
    badge.textContent = "● Riconnessione...";
    badge.className = "badge badge-warn";
    setTimeout(connectWebSocket, 2000);
  };
}

function updateCaptureButton() {
  const btn = document.getElementById("btn-toggle-capture");
  btn.textContent = captureRunning ? "OCR: ATTIVO" : "OCR: IN PAUSA";
}

async function toggleCapture() {
  const next = !captureRunning;
  await fetch(`/api/capture/toggle?enabled=${next}`, { method: "POST" });
}

async function calibrateRoiFromUI() {
  try {
    const res = await fetch("/api/roi/calibrate", { method: "POST" });
    if (res.ok) {
      const cfg = await res.json();
      alert(`Area Loot (ROI) aggiornata: ${cfg.width}x${cfg.height} a (${cfg.x}, ${cfg.y})`);
    }
  } catch (e) {
    // Annullato dall'utente
  }
}

async function syncCatalogFromUI() {
  const btn = document.getElementById("btn-sync-catalog");
  const prevText = btn ? btn.textContent : "🔄 Aggiorna DB";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ Sync in corso...";
  }
  try {
    const res = await fetch("/api/catalog/sync", { method: "POST" });
    if (res.ok) {
      const info = await res.json();
      await fetchInitialData();
      const el = document.getElementById("live-toast");
      if (el) {
        const added = (info.new_characters || 0) + (info.new_weapons || 0) + (info.new_materials || 0);
        const msg =
          added > 0
            ? `✦ DB Aggiornato: +${info.new_characters} PG, +${info.new_weapons} Armi 5★, +${info.new_materials} Materiali!`
            : `✦ DB già all'ultima patch (${info.total_characters} PG, ${info.total_weapons} Armi 5★, ${info.total_materials} Materiali)`;
        el.innerHTML = `<div style="display:flex; align-items:center; gap:10px;"><span>${msg}</span></div>`;
        el.classList.remove("hidden");
        clearTimeout(el._timer);
        el._timer = setTimeout(() => el.classList.add("hidden"), 4500);
      }
    }
  } catch (e) {
    console.error("Errore sync catalogo:", e);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = prevText;
    }
  }
}

async function minimizeToTrayFromUI() {
  await fetch("/api/app/window?action=hide", { method: "POST" });
}

function showToast(lootEvent) {
  const el = document.getElementById("live-toast");
  const icon = getIconUrl(lootEvent);
  const name = formatMaterialName(lootEvent);
  const label = lootEvent.bag_sync
    ? `🎒 Zaino Sync: ${name} → <strong>${lootEvent.amount}</strong>`
    : `▲ +${lootEvent.amount} ${name}`;
  el.innerHTML = `
    <div style="display:flex; align-items:center; gap:10px;">
      <img src="${icon}" class="mat-icon-sm" alt="" onerror="this.src='${FALLBACK_ICON}'" />
      <span>${label}</span>
    </div>
  `;
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), 4000);
}

/* =========================================================================
   SCANNER AUTOMATICO ZAINO / INVENTARIO ('B') — 3 MODALITÀ COMBINATE
   ========================================================================= */

let bagLiveRunning = false;
let bagAutoClickRunning = false;
let lastScannedBagItems = [];

function updateBagLiveUI() {
  const btn = document.getElementById("btn-toggle-bag-live");
  const status = document.getElementById("bag-live-status");
  const topBtn = document.getElementById("btn-bag-scanner");
  const startAutoBtn = document.getElementById("btn-start-bag-autoclick");
  const stopAutoBtn = document.getElementById("btn-stop-bag-autoclick");

  if (btn) {
    btn.textContent = bagLiveRunning ? "⏹ Ferma Ascolto" : "▶ Ascolto Click Manuali";
    btn.className = bagLiveRunning ? "btn btn-gold btn-sm" : "btn btn-outline btn-sm";
  }
  if (status) {
    status.style.display = bagLiveRunning ? "block" : "none";
  }
  if (startAutoBtn) {
    startAutoBtn.disabled = bagAutoClickRunning;
    if (bagAutoClickRunning) {
      startAutoBtn.textContent = "🤖 Auto-Click in corso...";
    } else if (!startAutoBtn.textContent.startsWith("⏳")) {
      startAutoBtn.textContent = "🤖 Avvia Auto-Click Zaino (dopo 2.5s)";
    }
  }
  if (stopAutoBtn) {
    stopAutoBtn.style.display = bagAutoClickRunning ? "inline-flex" : "none";
  }
  if (topBtn) {
    topBtn.textContent =
      bagAutoClickRunning || bagLiveRunning ? "🎒 Scanner Zaino (ATTIVO)" : "🎒 Scanner Zaino";
  }
}

function openBagScannerModal() {
  updateBagLiveUI();
  const modal = document.getElementById("bag-scanner-modal");
  if (modal) modal.classList.remove("hidden");
}

function closeBagScannerModal() {
  const modal = document.getElementById("bag-scanner-modal");
  if (modal) modal.classList.add("hidden");
}

async function toggleBagLiveScanner() {
  const next = !bagLiveRunning;
  const res = await fetch(`/api/inventory/scanner/live?enabled=${next}`, { method: "POST" });
  if (res.ok) {
    const data = await res.json();
    bagLiveRunning = Boolean(data.bag_live_running);
    updateBagLiveUI();
  }
}

async function startBagAutoClickFromUI() {
  const startBtn = document.getElementById("btn-start-bag-autoclick");
  const stopBtn = document.getElementById("btn-stop-bag-autoclick");
  const statusEl = document.getElementById("bag-autoclick-status");
  const scopeSel = document.getElementById("bag-autoclick-scope");
  const pagesSel = document.getElementById("bag-autoclick-pages");
  const scope = scopeSel ? scopeSel.value : "tracked";
  const maxPages = pagesSel ? parseInt(pagesSel.value || "1", 10) : 1;

  if (statusEl) {
    statusEl.style.display = "block";
    statusEl.style.color = "#f4c96b";
  }

  // Conto alla rovescia di 2.5s per lasciare il mouse fermo con Genshin aperto sullo Zaino ('B')
  const steps = ["2.5s", "1.5s", "0.5s"];
  for (const label of steps) {
    if (startBtn) {
      startBtn.disabled = true;
      startBtn.textContent = `⏳ Lascia il mouse (${label})...`;
    }
    if (statusEl) {
      statusEl.textContent = `⏳ Avvio tra ${label}: tieni aperto lo Zaino (B) su Genshin Impact e non muovere il mouse...`;
    }
    await new Promise((r) => setTimeout(r, 830));
  }

  bagAutoClickRunning = true;
  updateBagLiveUI();
  if (stopBtn) stopBtn.style.display = "inline-flex";
  if (statusEl) {
    statusEl.style.color = "#7cd992";
    statusEl.textContent =
      "🤖 Auto-Click ATTIVO: sto cliccando sulle card dello Zaino e sincronizzando il DB in diretta (muovi il mouse per fermare)...";
  }

  try {
    const res = await fetch(
      `/api/inventory/scanner/auto-click?scope=${encodeURIComponent(scope)}&max_pages=${maxPages}`,
      { method: "POST" }
    );
    if (!res.ok) return;
    const data = await res.json();
    const syncedCount = data.synced_count || 0;
    const clickedCount = data.clicked_cards || 0;
    const aborted = data.status === "aborted_by_mouse";

    if (statusEl) {
      statusEl.style.display = "block";
      statusEl.style.color = aborted ? "#f4c96b" : "#7cd992";
      statusEl.textContent = aborted
        ? `⏹ Auto-Click interrotto dal movimento manuale del mouse: ${syncedCount} materiali sincronizzati (${clickedCount} card cliccate).`
        : `✓ Auto-Click completato! ${syncedCount} materiali allineati nel Database su ${clickedCount} card cliccate.`;
    }

    if (Array.isArray(data.items) && data.items.length > 0) {
      lastScannedBagItems = data.items;
      const box = document.getElementById("bag-scan-results-box");
      const summary = document.getElementById("bag-scan-summary");
      const list = document.getElementById("bag-scan-items-list");
      if (box) box.style.display = "block";
      if (summary) {
        summary.textContent = `✓ ${data.items.length} materiali cliccati e sincronizzati direttamente nel DB:`;
      }
      if (list) {
        list.innerHTML = data.items
          .map((it, idx) => {
            const diff = it.new_qty - it.old_qty;
            const diffStr = diff > 0 ? `+${diff}` : `${diff}`;
            const diffCol = diff === 0 ? "var(--muted)" : diff > 0 ? "#7cd992" : "#f4c96b";
            return `
              <div style="display:flex; align-items:center; justify-content:space-between; gap:8px; background:rgba(255,255,255,0.04); border:1px solid var(--border); border-radius:8px; padding:6px 10px;">
                <div style="display:flex; align-items:center; gap:8px; min-width:0;">
                  <img src="${it.icon_url}" style="width:32px; height:32px; border-radius:6px;" onerror="this.src='${FALLBACK_ICON}'" />
                  <div style="min-width:0;">
                    <div style="font-size:0.84rem; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${formatMaterialName(it)}</div>
                    <div style="font-size:0.76rem; color:var(--muted);">DB: ${it.old_qty} → <strong style="color:#fff;">${it.new_qty}</strong> <span style="color:${diffCol};">(${diffStr})</span></div>
                  </div>
                </div>
                <input type="number" class="input-text" style="width:68px; padding:4px 6px;" value="${it.new_qty}" min="0" onchange="lastScannedBagItems[${idx}].new_qty = parseInt(this.value || '0', 10)" />
              </div>
            `;
          })
          .join("");
      }
    }
  } finally {
    bagAutoClickRunning = false;
    if (startBtn) {
      startBtn.disabled = false;
      startBtn.textContent = "🤖 Avvia Auto-Click Zaino (dopo 2.5s)";
    }
    updateBagLiveUI();
  }
}

async function stopBagAutoClickFromUI() {
  await fetch("/api/inventory/scanner/auto-click/stop", { method: "POST" });
}

async function scanBagScreenFromUI(autoApply = false) {
  const btn = document.getElementById("btn-scan-bag-page");
  const scopeSel = document.getElementById("bag-scan-scope");
  const scope = scopeSel ? scopeSel.value : "tracked";
  const prevTxt = btn ? btn.textContent : "📸 Scansiona Schermata Zaino (dopo 2s)";

  // Dà 2 secondi all'utente per portare in primo piano la finestra di Genshin Impact con lo Zaino ('B') aperto
  for (let s = 2; s >= 1; s--) {
    if (btn) {
      btn.disabled = true;
      btn.textContent = `⏳ Passa a Genshin (${s}s)...`;
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  if (btn) btn.textContent = "🔍 Analisi Griglia in corso...";

  try {
    const res = await fetch(`/api/inventory/scanner/scan-screen?scope=${scope}&auto_apply=${autoApply}`, {
      method: "POST",
    });
    if (!res.ok) return;
    const data = await res.json();
    lastScannedBagItems = data.items || [];

    const box = document.getElementById("bag-scan-results-box");
    const summary = document.getElementById("bag-scan-summary");
    const list = document.getElementById("bag-scan-items-list");
    if (box) box.style.display = "block";
    if (summary) {
      summary.textContent = autoApply
        ? `✓ ${lastScannedBagItems.length} materiali rilevati e applicati al DB (${data.cards_found} card viste a schermo)`
        : `Trovati ${lastScannedBagItems.length} materiali su ${data.cards_found} card nella griglia:`;
    }
    if (list) {
      if (lastScannedBagItems.length === 0) {
        list.innerHTML = `<div class="muted" style="grid-column: 1 / -1;">Nessuna card riconosciuta. Assicurati che lo Zaino ('B') di Genshin sia visibile sul monitor di gioco.</div>`;
      } else {
        list.innerHTML = lastScannedBagItems
          .map((it, idx) => {
            const diff = it.new_qty - it.old_qty;
            const diffStr = diff > 0 ? `+${diff}` : `${diff}`;
            const diffCol = diff === 0 ? "var(--muted)" : diff > 0 ? "#7cd992" : "#f4c96b";
            return `
              <div style="display:flex; align-items:center; justify-content:space-between; gap:8px; background:rgba(255,255,255,0.04); border:1px solid var(--border); border-radius:8px; padding:6px 10px;">
                <div style="display:flex; align-items:center; gap:8px; min-width:0;">
                  <img src="${it.icon_url}" style="width:32px; height:32px; border-radius:6px;" onerror="this.src='${FALLBACK_ICON}'" />
                  <div style="min-width:0;">
                    <div style="font-size:0.84rem; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${formatMaterialName(it)}</div>
                    <div style="font-size:0.76rem; color:var(--muted);">DB: ${it.old_qty} → <strong style="color:#fff;">${it.new_qty}</strong> <span style="color:${diffCol};">(${diffStr})</span></div>
                  </div>
                </div>
                <input type="number" class="input-text" style="width:68px; padding:4px 6px;" value="${it.new_qty}" min="0" onchange="lastScannedBagItems[${idx}].new_qty = parseInt(this.value || '0', 10)" />
              </div>
            `;
          })
          .join("");
      }
    }
    if (autoApply) {
      await fetchInitialData();
    }
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = prevTxt;
    }
  }
}

async function applyScannedBagItems() {
  if (!lastScannedBagItems.length) return;
  const updates = lastScannedBagItems.map((it) => ({
    material_id: it.material_id,
    quantity: Math.max(0, parseInt(it.new_qty, 10) || 0),
  }));
  const res = await fetch("/api/inventory/batch-sync", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ updates }),
  });
  if (res.ok) {
    const info = await res.json();
    const summary = document.getElementById("bag-scan-summary");
    if (summary) summary.textContent = `✅ Allineati con successo ${info.applied} materiali nel Database!`;
    await fetchInitialData();
  }
}

async function handleBagJsonImport(event) {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  const statusEl = document.getElementById("bag-json-status");
  try {
    const text = await file.text();
    const json = JSON.parse(text);
    const res = await fetch("/api/inventory/import-json", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(json),
    });
    if (res.ok) {
      const info = await res.json();
      if (statusEl) statusEl.textContent = `✅ Importati e allineati ${info.applied} materiali da ${file.name}!`;
      await fetchInitialData();
    }
  } catch (e) {
    if (statusEl) statusEl.textContent = `❌ File JSON non valido.`;
  } finally {
    event.target.value = "";
  }
}

async function exportBagJsonFromUI() {
  const res = await fetch("/api/inventory/export-json");
  if (!res.ok) return;
  const data = await res.json();
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `genshintrack_inventory_${new Date().toISOString().slice(0, 10)}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

async function syncFromEnkaUid() {
  const inp = document.getElementById("enka-uid-input");
  const statusEl = document.getElementById("enka-uid-status");
  const btn = document.getElementById("btn-sync-uid");
  const uid = inp ? inp.value.trim() : "";
  if (!uid) return;
  if (btn) btn.disabled = true;
  if (statusEl) statusEl.textContent = "⏳ Connessione a Enka.Network...";
  try {
    const res = await fetch(`/api/inventory/sync-uid/${encodeURIComponent(uid)}`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) {
      if (statusEl) statusEl.textContent = `❌ ${data.detail || "Errore UID"}`;
      return;
    }
    if (statusEl) statusEl.textContent = `✅ ${data.message}`;
    await fetchInitialData();
  } catch (e) {
    if (statusEl) statusEl.textContent = "❌ Errore di rete.";
  } finally {
    if (btn) btn.disabled = false;
  }
}

/* =========================================================================
   CALCOLO ALCHIMIA 3->1 & CONSUMO MATERIALI (ASCENSIONE / POTENZIAMENTO)
   ========================================================================= */

function computeAlchemyCraftableMap(reserveByMat = null) {
  const invMap = {};
  materialsCatalog.forEach((m) => {
    invMap[m.id] = parseInt(m.inventory_qty || 0, 10);
  });

  const reqMap = reserveByMat || {};
  if (!reserveByMat) {
    (aggregatedMaterials || []).forEach((m) => {
      reqMap[m.material_id] = parseInt(m.target_qty || 0, 10);
    });
  }

  const craftableAddByMatId = {};
  const canCraftFamilyById = {};

  materialFamilies.forEach((fam) => {
    if (!fam.tiers || fam.tiers.length < 2) return;
    let carry = 0;
    let anyCraftable = false;
    fam.tiers.forEach((tid) => {
      const inv = invMap[tid] || 0;
      const req = reqMap[tid] || 0;
      craftableAddByMatId[tid] = carry;
      if (carry > 0 && inv < req) {
        anyCraftable = true;
      }
      const eff = inv + carry;
      const surplus = Math.max(0, eff - req);
      carry = Math.floor(surplus / 3);
    });
    if (anyCraftable) {
      canCraftFamilyById[fam.family_id] = true;
    }
  });

  return { craftableAddByMatId, canCraftFamilyById };
}

async function craftFamilySurplus(famId, customReserves = null) {
  const fam = getFamilyById(famId);
  if (!fam || !fam.tiers || fam.tiers.length < 2) return;
  await fetch("/api/alchemy/craft-family", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      tier_ids: fam.tiers,
      reserve_by_mat: customReserves,
    }),
  });
}

async function craftSingleStep(lowerId, higherId, count = 1) {
  await fetch("/api/alchemy/craft-step", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lower_id: lowerId, higher_id: higherId, count }),
  });
}

async function consumeSingleGoal(goalId) {
  await fetch(`/api/goals/${goalId}/consume`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ amount: null }),
  });
}

async function consumeCharacterGoals(charId, mode = "completed") {
  const msg =
    mode === "all"
      ? "Consumare dall'inventario TUTTI i materiali di questo PG/Arma e rimuoverli dagli obiettivi?"
      : "Consumare dall'inventario tutti i materiali già completati di questo PG/Arma e rimuoverli dalla scheda?";
  if (!confirm(msg)) return;
  await fetch(`/api/characters/${charId}/consume`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode }),
  });
}

/* CHARACTERS & 5* WEAPONS RENDERING + AGGREGATED HUD SUMMARY */
function renderAggregatedSummary() {
  const box = document.getElementById("aggregated-summary-box");
  if (!box) return;
  const incomplete = (aggregatedMaterials || []).filter((m) => m.current_qty < m.target_qty);
  if (!aggregatedMaterials || !aggregatedMaterials.length) {
    box.classList.add("hidden");
    return;
  }

  box.classList.remove("hidden");
  if (!incomplete.length) {
    box.innerHTML = `
      <div class="agg-header">
        <h3>✦ Riepilogo Globale HUD (Tutti i PG / Armi Attivi)</h3>
        <span class="badge badge-ok">✓ Tutti i materiali completati!</span>
      </div>
    `;
    return;
  }

  const { craftableAddByMatId } = computeAlchemyCraftableMap();

  const pillsHtml = incomplete
    .map((m) => {
      const iconUrl = getIconUrl(m);
      const cAdd = craftableAddByMatId[m.material_id] || 0;
      const famId = matIdToFamilyId[m.material_id] || "";
      const craftBadge =
        cAdd > 0
          ? `<button type="button" class="btn btn-sm btn-outline" style="border-color:#66f2c2;color:#66f2c2;padding:2px 6px;font-size:11px;" onclick="craftFamilySurplus('${famId}')" title="Converti il surplus dei tier inferiori al Banco dell'Alchimia (3→1)">⚗️ +${cAdd} Crafta</button>`
          : "";
      return `
        <div class="agg-mat-pill">
          <div class="goal-mat-info">
            <img src="${iconUrl}" class="mat-icon-sm" alt="" onerror="this.src='${FALLBACK_ICON}'" />
            <span class="goal-name" style="font-size:12px;">${formatMaterialName(m)}</span>
          </div>
          <div style="display:flex;align-items:center;gap:6px;">
            ${craftBadge}
            <span class="goal-count">${m.current_qty} / ${m.target_qty}</span>
          </div>
        </div>
      `;
    })
    .join("");

  box.innerHTML = `
    <div class="agg-header">
      <h3>✦ Riepilogo Unificato HUD — Materiali Mancanti (${incomplete.length})</h3>
      <span class="muted">I materiali completati vengono rimossi dall'HUD • Clicca "⚗️ Crafta" per convertire 3→1 i tier inferiori</span>
    </div>
    <div class="agg-pills-grid">${pillsHtml}</div>
  `;
}

function renderCharacters() {
  const grid = document.getElementById("characters-grid");
  const typeFilter = (document.getElementById("entry-type-filter") || {}).value || "all";
  const filteredEntries = allCharacters.filter((ch) => {
    const et = ch.entry_type || "character";
    return typeFilter === "all" || et === typeFilter;
  });

  if (!filteredEntries.length) {
    grid.innerHTML = `<p class="muted">Nessun elemento configurato. Clicca su "+ Nuovo PG" o "+ Nuova Arma 5★" in alto a destra.</p>`;
    return;
  }

  const { craftableAddByMatId } = computeAlchemyCraftableMap();

  grid.innerHTML = filteredEntries
    .map((ch) => {
      const avatarSrc = ch.avatar_url || FALLBACK_ICON;
      const isWeapon = ch.entry_type === "weapon";
      const badgeLabel = isWeapon
        ? ch.is_custom
          ? "⚔️ Arma 5★ Custom"
          : "⚔️ Arma 5★ Ufficiale"
        : ch.is_custom
        ? "👤 PG Custom"
        : "👤 PG Ufficiale";

      const hasCompletedGoals = (ch.goals || []).some((g) => g.current_qty >= g.target_qty);
      const hasAnyGoals = (ch.goals || []).length > 0;

      const goalsHtml = (ch.goals || [])
        .map((g) => {
          const cAdd = craftableAddByMatId[g.material_id] || 0;
          const effQty = g.current_qty + cAdd;
          const done = g.current_qty >= g.target_qty;
          const craftDone = !done && effQty >= g.target_qty;
          const pct = Math.min(100, Math.round((effQty / Math.max(1, g.target_qty)) * 100));
          const iconUrl = getIconUrl(g);
          const famId = matIdToFamilyId[g.material_id] || "";

          const craftBtnHtml =
            cAdd > 0 && !done
              ? `<button class="btn btn-sm btn-outline" style="border-color:#66f2c2;color:#66f2c2;padding:2px 6px;font-size:11px;" onclick="craftFamilySurplus('${famId}')" title="Alchimia 3→1: converti il surplus dei tier inferiori in +${cAdd} di questo materiale">⚗️ +${cAdd}</button>`
              : "";

          return `
            <div class="goal-item">
              <div class="goal-top">
                <div class="goal-mat-info">
                  <img src="${iconUrl}" class="mat-icon-sm" alt="${g.name_en}" onerror="this.src='${FALLBACK_ICON}'" />
                  <span class="goal-name">${formatMaterialName(g)}</span>
                </div>
                <div class="goal-controls">
                  ${craftBtnHtml}
                  <button class="btn btn-sm btn-outline" onclick="adjustGoal(${g.goal_id}, ${g.current_qty - 1}, ${g.target_qty})">-</button>
                  <input
                    type="number"
                    class="goal-inline-input ${done ? "done" : ""}"
                    value="${g.current_qty}"
                    min="0"
                    onchange="adjustGoal(${g.goal_id}, parseInt(this.value || '0', 10), ${g.target_qty})"
                    onkeydown="if(event.key==='Enter') this.blur()"
                  />
                  <span class="goal-target-lbl">/ ${g.target_qty}</span>
                  <button class="btn btn-sm btn-outline" onclick="adjustGoal(${g.goal_id}, ${g.current_qty + 1}, ${g.target_qty})">+</button>
                  <button class="btn btn-sm btn-outline" style="padding:2px 6px;font-size:11px;" onclick="consumeSingleGoal(${g.goal_id})" title="Segna come USATO in gioco: sottrae ${g.target_qty} dall'inventario e rimuove questo obiettivo">⚡</button>
                </div>
              </div>
              <div class="progress-track">
                <div class="progress-fill ${done || craftDone ? "done" : ""}" style="width: ${pct}%"></div>
              </div>
            </div>
          `;
        })
        .join("");

      const consumeBarHtml = hasAnyGoals
        ? `
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
            ${
              hasCompletedGoals
                ? `<button class="btn btn-sm btn-outline" style="border-color:var(--green);color:var(--green);font-size:11px;" onclick="consumeCharacterGoals(${ch.id}, 'completed')" title="Sottrae dall'inventario tutti i materiali già completati e li rimuove dalla scheda">⚡ Consuma Completati</button>`
                : ""
            }
            <button class="btn btn-sm btn-outline" style="font-size:11px;" onclick="consumeCharacterGoals(${ch.id}, 'all')" title="Usa e sottrae dall'inventario tutti i materiali richiesti da questo PG/Arma">⚡ Consuma Tutto</button>
          </div>
        `
        : "";

      return `
        <div class="char-card ${ch.active ? "" : "inactive"}">
          <div class="char-card-top">
            <div class="char-header-left">
              <img src="${avatarSrc}" class="char-avatar" alt="${ch.name}" onerror="this.src='${FALLBACK_ICON}'" />
              <div class="char-title-group">
                <h3>${ch.name}</h3>
                <span class="tag">${badgeLabel}</span>
              </div>
            </div>
            <div class="char-actions">
              <button class="btn btn-sm btn-outline" onclick="toggleCharActive(${ch.id}, ${!ch.active})">
                ${ch.active ? "👁 HUD: ON" : "HUD: OFF"}
              </button>
              <button class="btn btn-sm btn-outline" onclick="editCharacter(${ch.id})">Modifica</button>
              <button class="btn btn-sm btn-danger" onclick="deleteCharacter(${ch.id})">✕</button>
            </div>
          </div>
          ${consumeBarHtml}
          <div class="char-goals-list">
            ${goalsHtml || `<p class="muted">✓ Tutti i materiali per questo elemento sono stati consumati / completati!</p>`}
          </div>
        </div>
      `;
    })
    .join("");
}

async function adjustGoal(goalId, newCurrent, targetQty) {
  const clamped = Math.max(0, newCurrent);
  await fetch(`/api/goals/${goalId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ current_qty: clamped, target_qty: targetQty }),
  });
}

async function toggleCharActive(charId, active) {
  await fetch(`/api/characters/${charId}/toggle?active=${active}`, { method: "PATCH" });
}

async function deleteCharacter(charId) {
  if (!confirm("Eliminare questo elemento dal tracker?")) return;
  await fetch(`/api/characters/${charId}`, { method: "DELETE" });
}

/* =========================================================================
   VISUAL MODAL BUILDER CON RAGGRUPPAMENTO FAMIGLIE E SCALING LIVELLI/TALENTI
   ========================================================================= */

function openTrackerModal(charObj = null, defaultKind = "character") {
  document.getElementById("char-modal").classList.remove("hidden");
  const nameInput = document.getElementById("char-name-input");
  const avatarInput = document.getElementById("char-avatar-input");
  const customInput = document.getElementById("char-custom-input");
  const activeInput = document.getElementById("char-active-input");

  document.getElementById("official-char-filter").value = "";
  document.getElementById("modal-mat-search").value = "";
  document.getElementById("current-asc-select").value = "0";
  document.getElementById("target-asc-select").value = "6";
  setCurrentTalentLevels(1, 1, 1, false);
  setTalentLevels(1, 1, 1, false);
  modalMatCat = "all";
  updateMatCatPills();

  modalSelectedFamilyIds = new Set();

  if (charObj) {
    modalEntryKind = charObj.entry_type || "character";
    nameInput.value = charObj.name;
    avatarInput.value = charObj.avatar_url || "";
    customInput.checked = Boolean(charObj.is_custom);
    activeInput.checked = Boolean(charObj.active);
    modalSelectedGoals = (charObj.goals || []).map((g) => ({
      material_id: g.material_id,
      current_qty: g.current_qty,
      target_qty: g.target_qty,
    }));
    // Ricava le famiglie già selezionate
    modalSelectedGoals.forEach((g) => {
      const famId = matIdToFamilyId[g.material_id];
      if (famId) modalSelectedFamilyIds.add(famId);
    });
    setModalEntryKind(modalEntryKind, false);
    setPickerTab("materials");
  } else {
    modalEntryKind = defaultKind;
    nameInput.value = "";
    avatarInput.value = "";
    customInput.checked = false;
    activeInput.checked = true;
    modalSelectedGoals = [];
    setModalEntryKind(modalEntryKind, false);
    setPickerTab("official");
  }

  updateAvatarPreviewFromInput();
  renderOfficialVisualGrid();
  renderModalMaterialCatalog();
  renderSelectedGoalsList();
}

function editCharacter(charId) {
  const ch = allCharacters.find((c) => c.id === charId);
  if (ch) openTrackerModal(ch, ch.entry_type || "character");
}

function closeCharacterModal() {
  document.getElementById("char-modal").classList.add("hidden");
}

function setModalEntryKind(kind, resetIfEmpty = true) {
  modalEntryKind = kind === "weapon" ? "weapon" : "character";
  document.getElementById("kind-btn-character").classList.toggle("active", modalEntryKind === "character");
  document.getElementById("kind-btn-weapon").classList.toggle("active", modalEntryKind === "weapon");
  document.getElementById("picker-tab-official").textContent =
    modalEntryKind === "weapon" ? "✦ Scegli Arma 5★ (7.2)" : "✦ Scegli Personaggio (7.2)";

  // Mostra i selettori dei talenti solo se è un Personaggio
  document.getElementById("talent-scaler-section").classList.toggle("hidden", modalEntryKind === "weapon");

  if (resetIfEmpty) {
    renderOfficialVisualGrid();
    recalculateGoalsFromFamilies();
  }
}

function setPickerTab(tab) {
  const isOfficial = tab === "official";
  document.getElementById("picker-tab-official").classList.toggle("active", isOfficial);
  document.getElementById("picker-tab-materials").classList.toggle("active", !isOfficial);
  document.getElementById("picker-pane-official").classList.toggle("hidden", !isOfficial);
  document.getElementById("picker-pane-materials").classList.toggle("hidden", isOfficial);
  if (!isOfficial) {
    renderModalMaterialCatalog();
  } else {
    renderOfficialVisualGrid();
  }
}

function setCurrentTalentLevels(na, e, q, triggerRecalc = true) {
  const sNa = document.getElementById("cur-talent-na-select");
  const sE = document.getElementById("cur-talent-e-select");
  const sQ = document.getElementById("cur-talent-q-select");
  if (sNa) sNa.value = String(na);
  if (sE) sE.value = String(e);
  if (sQ) sQ.value = String(q);
  if (triggerRecalc) {
    onScalingParamsChanged();
  }
}

function setTalentLevels(na, e, q, triggerRecalc = true) {
  document.getElementById("talent-na-select").value = String(na);
  document.getElementById("talent-e-select").value = String(e);
  document.getElementById("talent-q-select").value = String(q);
  if (triggerRecalc) {
    onScalingParamsChanged();
  }
}

function onScalingParamsChanged() {
  recalculateGoalsFromFamilies();
}

/**
 * Calcola la mappa {material_id: qty} richiesta per andare da (fromAsc, fromTalents) a (toAsc, toTalents).
 */
function computeStageRangeCosts(fromAsc, toAsc, fromTal, toTal) {
  const newGoalsMap = new Map();
  const addQty = (matId, qty) => {
    if (!matId || qty <= 0) return;
    const prev = newGoalsMap.get(matId) || 0;
    newGoalsMap.set(matId, prev + qty);
  };

  const curAsc = Math.max(0, Math.min(6, fromAsc));
  const tgtAsc = Math.max(curAsc, Math.min(6, toAsc));

  if (modalEntryKind === "character") {
    const ascTarget = CHAR_ASC_CUMULATIVE[tgtAsc] || CHAR_ASC_CUMULATIVE[6];
    const ascStart = CHAR_ASC_CUMULATIVE[curAsc] || CHAR_ASC_CUMULATIVE[0];

    const diffSpecialty = Math.max(0, ascTarget.specialty - ascStart.specialty);
    const diffBoss = Math.max(0, ascTarget.boss - ascStart.boss);
    const diffAscMob = [
      Math.max(0, ascTarget.mob[0] - ascStart.mob[0]),
      Math.max(0, ascTarget.mob[1] - ascStart.mob[1]),
      Math.max(0, ascTarget.mob[2] - ascStart.mob[2]),
    ];
    const diffGem = [
      Math.max(0, (ascTarget.gem ? ascTarget.gem[0] : 0) - (ascStart.gem ? ascStart.gem[0] : 0)),
      Math.max(0, (ascTarget.gem ? ascTarget.gem[1] : 0) - (ascStart.gem ? ascStart.gem[1] : 0)),
      Math.max(0, (ascTarget.gem ? ascTarget.gem[2] : 0) - (ascStart.gem ? ascStart.gem[2] : 0)),
      Math.max(0, (ascTarget.gem ? ascTarget.gem[3] : 0) - (ascStart.gem ? ascStart.gem[3] : 0)),
    ];

    const t1 = getSingleTalentCost(toTal[0], fromTal[0]);
    const t2 = getSingleTalentCost(toTal[1], fromTal[1]);
    const t3 = getSingleTalentCost(toTal[2], fromTal[2]);

    const totalBooks = [
      t1.books[0] + t2.books[0] + t3.books[0],
      t1.books[1] + t2.books[1] + t3.books[1],
      t1.books[2] + t2.books[2] + t3.books[2],
    ];
    const totalTalentMob = [
      t1.mob[0] + t2.mob[0] + t3.mob[0],
      t1.mob[1] + t2.mob[1] + t3.mob[1],
      t1.mob[2] + t2.mob[2] + t3.mob[2],
    ];
    const totalWeeklyBoss = t1.weekly + t2.weekly + t3.weekly;
    const totalCrowns = t1.crown + t2.crown + t3.crown;

    modalSelectedFamilyIds.forEach((famId) => {
      const fam = getFamilyById(famId);
      if (!fam) return;

      if (fam.type === "local_specialty") {
        addQty(fam.tiers[0], diffSpecialty);
      } else if (fam.type === "boss_world") {
        addQty(fam.tiers[0], diffBoss);
      } else if (fam.type === "mob_common" || fam.type === "mob_elite") {
        addQty(fam.tiers[0], diffAscMob[0] + totalTalentMob[0]);
        addQty(fam.tiers[1], diffAscMob[1] + totalTalentMob[1]);
        addQty(fam.tiers[2], diffAscMob[2] + totalTalentMob[2]);
      } else if (fam.type === "talent_books") {
        addQty(fam.tiers[0], totalBooks[0]);
        addQty(fam.tiers[1], totalBooks[1]);
        addQty(fam.tiers[2], totalBooks[2]);
      } else if (fam.type === "boss_weekly") {
        addQty(fam.tiers[0], totalWeeklyBoss);
      } else if (fam.type === "elemental_gem") {
        addQty(fam.tiers[0], diffGem[0]);
        addQty(fam.tiers[1], diffGem[1]);
        addQty(fam.tiers[2], diffGem[2]);
        addQty(fam.tiers[3], diffGem[3]);
      } else {
        fam.tiers.forEach((tid) => addQty(tid, 100));
      }
    });

    if (totalCrowns > 0 && getMaterialById("crown_of_insight")) {
      addQty("crown_of_insight", totalCrowns);
    }
  } else {
    const wpTarget = WEAPON_5_ASC_CUMULATIVE[tgtAsc] || WEAPON_5_ASC_CUMULATIVE[6];
    const wpStart = WEAPON_5_ASC_CUMULATIVE[curAsc] || WEAPON_5_ASC_CUMULATIVE[0];

    modalSelectedFamilyIds.forEach((famId) => {
      const fam = getFamilyById(famId);
      if (!fam) return;

      if (fam.type === "weapon_domain") {
        addQty(fam.tiers[0], Math.max(0, wpTarget.domain[0] - wpStart.domain[0]));
        addQty(fam.tiers[1], Math.max(0, wpTarget.domain[1] - wpStart.domain[1]));
        addQty(fam.tiers[2], Math.max(0, wpTarget.domain[2] - wpStart.domain[2]));
        addQty(fam.tiers[3], Math.max(0, wpTarget.domain[3] - wpStart.domain[3]));
      } else if (fam.type === "mob_elite") {
        addQty(fam.tiers[0], Math.max(0, wpTarget.elite[0] - wpStart.elite[0]));
        addQty(fam.tiers[1], Math.max(0, wpTarget.elite[1] - wpStart.elite[1]));
        addQty(fam.tiers[2], Math.max(0, wpTarget.elite[2] - wpStart.elite[2]));
      } else if (fam.type === "mob_common") {
        addQty(fam.tiers[0], Math.max(0, wpTarget.common[0] - wpStart.common[0]));
        addQty(fam.tiers[1], Math.max(0, wpTarget.common[1] - wpStart.common[1]));
        addQty(fam.tiers[2], Math.max(0, wpTarget.common[2] - wpStart.common[2]));
      } else {
        fam.tiers.forEach((tid) => addQty(tid, 50));
      }
    });
  }
  return newGoalsMap;
}

/**
 * Ricalcola in automatico tutti i materiali e tutte le rarità (1★, 2★, 3★, 4★, 5★)
 * a partire dalle famiglie selezionate, in base a:
 *  - Da Livello Attuale (0..6) -> A Livello Obiettivo (0..6)
 *  - Da Talenti Attuali (1..10) -> A Talenti Obiettivo (1..10)
 */
function recalculateGoalsFromFamilies() {
  if (!modalSelectedFamilyIds.size) {
    renderSelectedGoalsList();
    renderModalMaterialCatalog();
    return;
  }

  const curAscStage = parseInt((document.getElementById("current-asc-select") || {}).value || "0", 10);
  const ascStage = parseInt((document.getElementById("target-asc-select") || {}).value || "6", 10);

  const curNa = parseInt((document.getElementById("cur-talent-na-select") || {}).value || "1", 10);
  const curE = parseInt((document.getElementById("cur-talent-e-select") || {}).value || "1", 10);
  const curQ = parseInt((document.getElementById("cur-talent-q-select") || {}).value || "1", 10);

  const naLvl = parseInt((document.getElementById("talent-na-select") || {}).value || "1", 10);
  const eLvl = parseInt((document.getElementById("talent-e-select") || {}).value || "1", 10);
  const qLvl = parseInt((document.getElementById("talent-q-select") || {}).value || "1", 10);

  const existingCurMap = {};
  modalSelectedGoals.forEach((g) => {
    existingCurMap[g.material_id] = g.current_qty;
  });

  const newGoalsMap = computeStageRangeCosts(
    curAscStage,
    ascStage,
    [curNa, curE, curQ],
    [naLvl, eLvl, qLvl]
  );

  modalSelectedGoals = Array.from(newGoalsMap.entries()).map(([matId, targetQty]) => {
    const mat = getMaterialById(matId);
    const cur =
      existingCurMap[matId] !== undefined ? existingCurMap[matId] : mat ? mat.inventory_qty || 0 : 0;
    return {
      material_id: matId,
      current_qty: cur,
      target_qty: targetQty,
    };
  });

  renderSelectedGoalsList();
  renderModalMaterialCatalog();
}

/**
 * Quando l'utente sale di livello/talenti in gioco fino ai valori impostati in "Da:",
 * sottrae automaticamente dall'inventario i materiali spesi da (0, 1/1/1) fino a (curAsc, curTalents)
 * e ricalcola gli obiettivi restanti da (curAsc, curTalents) a (targetAsc, targetTalents)!
 */
async function consumeCurrentProgressStepFromModal() {
  if (!modalSelectedFamilyIds.size) {
    alert("Seleziona prima un PG/Arma o le famiglie di materiali.");
    return;
  }
  const curAscStage = parseInt((document.getElementById("current-asc-select") || {}).value || "0", 10);
  const curNa = parseInt((document.getElementById("cur-talent-na-select") || {}).value || "1", 10);
  const curE = parseInt((document.getElementById("cur-talent-e-select") || {}).value || "1", 10);
  const curQ = parseInt((document.getElementById("cur-talent-q-select") || {}).value || "1", 10);

  if (curAscStage === 0 && curNa === 1 && curE === 1 && curQ === 1) {
    alert(
      "Seleziona prima nel menu 'Da:' il livello di Ascensione o dei Talenti a cui hai appena portato il PG/Arma in gioco!"
    );
    return;
  }

  const spentMap = computeStageRangeCosts(0, curAscStage, [1, 1, 1], [curNa, curE, curQ]);
  if (!spentMap.size) {
    alert("Nessun materiale da sottrarre per questo step.");
    return;
  }

  // Sottrai dall'inventario ciascun materiale speso
  for (const [matId, spentQty] of spentMap.entries()) {
    const mat = getMaterialById(matId);
    const oldInv = mat ? parseInt(mat.inventory_qty || 0, 10) : 0;
    const newInv = Math.max(0, oldInv - spentQty);
    await fetch(`/api/inventory/${matId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ quantity: newInv, sync_goals: true }),
    });
    if (mat) mat.inventory_qty = newInv;
  }

  // Aggiorna le current_qty e ricalcola i target restanti da 'Da' a 'A'!
  modalSelectedGoals = [];
  recalculateGoalsFromFamilies();
}

function updateAvatarPreviewFromInput() {
  const val = document.getElementById("char-avatar-input").value.trim();
  const img = document.getElementById("modal-avatar-preview");
  img.src = val || FALLBACK_ICON;
  img.onerror = () => {
    img.src = FALLBACK_ICON;
  };
}

function renderOfficialVisualGrid() {
  const grid = document.getElementById("official-visual-grid");
  const q = (document.getElementById("official-char-filter").value || "").toLowerCase().trim();
  const sourceList = modalEntryKind === "weapon" ? officialWeaponsList : officialCharactersList;

  const filtered = sourceList.filter((item) => {
    if (!q) return true;
    return (
      (item.name || "").toLowerCase().includes(q) ||
      (item.name_it || "").toLowerCase().includes(q)
    );
  });

  grid.innerHTML = filtered
    .map((item) => {
      const sub =
        item.name_it && item.name_it.toLowerCase() !== item.name.toLowerCase()
          ? item.name_it
          : modalEntryKind === "weapon"
          ? "Arma 5★"
          : `${item.rarity}★`;
      return `
        <div class="visual-card" onclick="selectOfficialEntryCard('${item.yatta_id}')">
          <img src="${item.avatar_url}" alt="${item.name}" loading="lazy" onerror="this.src='${FALLBACK_ICON}'" />
          <div class="visual-card-title">${item.name}</div>
          <div class="visual-card-sub">${sub}</div>
        </div>
      `;
    })
    .join("");
}

async function selectOfficialEntryCard(yattaId) {
  if (!yattaId) return;
  const endpoint =
    modalEntryKind === "weapon"
      ? `/api/official-weapons/${encodeURIComponent(yattaId)}`
      : `/api/official-characters/${encodeURIComponent(yattaId)}`;

  document.getElementById("char-name-input").value = "Caricamento...";
  try {
    const res = await fetch(endpoint);
    if (!res.ok) throw new Error("Non trovato");
    const tpl = await res.json();

    document.getElementById("char-name-input").value = tpl.name;
    document.getElementById("char-avatar-input").value = tpl.avatar_url || "";
    document.getElementById("char-custom-input").checked = false;
    updateAvatarPreviewFromInput();

    // Popola le famiglie selezionate a partire dai materiali del personaggio/arma (inclusi i materiali talenti!)
    modalSelectedFamilyIds.clear();
    (tpl.goals || []).forEach((g) => {
      const famId = matIdToFamilyId[g.material_id];
      if (famId) modalSelectedFamilyIds.add(famId);
    });
    (tpl.talent_materials || []).forEach((matId) => {
      const famId = matIdToFamilyId[matId];
      if (famId) modalSelectedFamilyIds.add(famId);
    });

    recalculateGoalsFromFamilies();
  } catch (err) {
    document.getElementById("char-name-input").value = "";
    alert("Errore nel caricamento dei materiali ufficiali.");
  }
}

function setModalMatCat(cat) {
  modalMatCat = cat;
  updateMatCatPills();
  renderModalMaterialCatalog();
}

function updateMatCatPills() {
  document.querySelectorAll(".cat-pill[data-cat]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.cat === modalMatCat);
  });
}

function renderModalMaterialCatalog() {
  const grid = document.getElementById("modal-mat-visual-grid");
  const q = (document.getElementById("modal-mat-search").value || "").toLowerCase().trim();

  const filtered = materialFamilies.filter((fam) => {
    if (modalMatCat !== "all" && fam.filter_cat !== modalMatCat) return false;
    if (!q) return true;
    if (fam.search_blob && fam.search_blob.includes(q)) return true;
    return (
      fam.rep.name_en.toLowerCase().includes(q) ||
      fam.rep.name_it.toLowerCase().includes(q)
    );
  });

  grid.innerHTML = filtered
    .map((fam) => {
      const isSel = modalSelectedFamilyIds.has(fam.family_id);
      const iconUrl = getIconUrl(fam.rep);
      return `
        <div class="visual-card ${isSel ? "selected" : ""}" onclick="toggleMaterialFamilyInModal('${fam.family_id}')" title="${fam.badge}">
          <img src="${iconUrl}" alt="${fam.rep.name_en}" loading="lazy" onerror="this.src='${FALLBACK_ICON}'" />
          <div class="visual-card-title">${fam.rep.name_en}</div>
          <div class="visual-card-sub">${fam.rep.name_it}</div>
        </div>
      `;
    })
    .join("");
}

function toggleMaterialFamilyInModal(famId) {
  if (modalSelectedFamilyIds.has(famId)) {
    modalSelectedFamilyIds.delete(famId);
  } else {
    modalSelectedFamilyIds.add(famId);
    // Se l'utente clicca un Set Libri Talenti o un Boss Settimanale mentre i talenti sono ancora a 1-1-1,
    // imposta automaticamente i talenti a 8-8-8 (o 10-10-10) così vede subito i libri apparire nella lista!
    const fam = getFamilyById(famId);
    if (fam && (fam.type === "talent_books" || fam.type === "boss_weekly")) {
      const na = parseInt(document.getElementById("talent-na-select").value || "1", 10);
      const e = parseInt(document.getElementById("talent-e-select").value || "1", 10);
      const q = parseInt(document.getElementById("talent-q-select").value || "1", 10);
      if (na === 1 && e === 1 && q === 1) {
        setTalentLevels(8, 8, 8, false);
      }
    }
  }
  recalculateGoalsFromFamilies();
}

function updateSelectedGoalValue(matId, field, value) {
  const item = modalSelectedGoals.find((g) => g.material_id === matId);
  if (!item) return;
  const parsed = parseInt(value || "0", 10);
  if (field === "current_qty") {
    item.current_qty = Math.max(0, parsed);
  } else if (field === "target_qty") {
    item.target_qty = Math.max(1, parsed);
  }
}

function removeSelectedGoal(matId) {
  modalSelectedGoals = modalSelectedGoals.filter((g) => g.material_id !== matId);
  // Se nessun altro tier della stessa famiglia è rimasto in modalSelectedGoals, deseleziona la famiglia
  const famId = matIdToFamilyId[matId];
  if (famId) {
    const fam = getFamilyById(famId);
    if (fam) {
      const anyLeft = fam.tiers.some((tid) => modalSelectedGoals.some((g) => g.material_id === tid));
      if (!anyLeft) modalSelectedFamilyIds.delete(famId);
    }
  }
  renderSelectedGoalsList();
  renderModalMaterialCatalog();
}

function renderSelectedGoalsList() {
  const list = document.getElementById("modal-goals-list");
  document.getElementById("selected-goals-count").textContent = String(modalSelectedGoals.length);

  if (!modalSelectedGoals.length) {
    list.innerHTML = `
      <p class="muted" style="padding: 16px; text-align:center; border: 1px dashed rgba(255,255,255,0.12); border-radius:10px;">
        Nessun materiale selezionato.<br/>
        Clicca su un <strong>Personaggio / Arma 5★</strong> a sinistra, oppure apri <strong>"🎒 Scegli Materiali (Famiglie)"</strong>: cliccando un solo oggetto calcolerà in automatico tutte le rarità in base al Livello e ai Talenti!
      </p>
    `;
    return;
  }

  list.innerHTML = modalSelectedGoals
    .map((g) => {
      const mat = getMaterialById(g.material_id) || {
        name_en: g.material_id,
        name_it: g.material_id,
        category: "custom",
        rarity: 1,
      };
      const iconUrl = getIconUrl(mat);
      const stars = "★".repeat(Math.max(1, mat.rarity || 1));

      return `
        <div class="selected-goal-card">
          <div class="selected-goal-left">
            <img src="${iconUrl}" class="mat-icon-sm" alt="" onerror="this.src='${FALLBACK_ICON}'" />
            <div class="selected-goal-names">
              <strong>${mat.name_en} <span style="color:var(--gold); font-size:11px;">${stars}</span></strong>
              <span>IT: ${mat.name_it}</span>
            </div>
          </div>
          <div class="selected-goal-right">
            <div class="qty-box">
              <small>Attuali</small>
              <input
                type="number"
                class="input-text qty-input-compact"
                value="${g.current_qty}"
                min="0"
                oninput="updateSelectedGoalValue('${g.material_id}', 'current_qty', this.value)"
              />
            </div>
            <div class="qty-box">
              <small>Target</small>
              <input
                type="number"
                class="input-text qty-input-compact"
                value="${g.target_qty}"
                min="1"
                oninput="updateSelectedGoalValue('${g.material_id}', 'target_qty', this.value)"
              />
            </div>
            <button type="button" class="btn btn-sm btn-danger" onclick="removeSelectedGoal('${g.material_id}')">✕</button>
          </div>
        </div>
      `;
    })
    .join("");
}

async function saveCharacterFromModal() {
  const name = document.getElementById("char-name-input").value.trim();
  if (!name) {
    alert("Seleziona un PG / Arma 5★ a sinistra oppure inserisci un nome nella casella in alto a destra.");
    return;
  }
  const isCustom = document.getElementById("char-custom-input").checked;
  const active = document.getElementById("char-active-input").checked;
  const avatarUrl = document.getElementById("char-avatar-input").value.trim();

  await fetch("/api/characters", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name,
      entry_type: modalEntryKind,
      is_custom: isCustom,
      active,
      avatar_url: avatarUrl,
      goals: modalSelectedGoals,
    }),
  });
  closeCharacterModal();
}

/* INVENTORY RENDERING & MATERIAL MODAL */
function toggleInventoryTrackedOnly() {
  inventoryTrackedOnly = !inventoryTrackedOnly;
  const btn = document.getElementById("btn-inv-tracked-only");
  if (btn) {
    btn.textContent = inventoryTrackedOnly
      ? "★ Solo Tracciati / Posseduti: ON"
      : "★ Solo Tracciati / Posseduti: OFF";
    btn.classList.toggle("btn-gold", inventoryTrackedOnly);
    btn.classList.toggle("btn-outline", !inventoryTrackedOnly);
  }
  renderInventory();
}

function renderInventory() {
  const grid = document.getElementById("inventory-grid");
  const q = (document.getElementById("inv-search").value || "").toLowerCase().trim();
  const cat = document.getElementById("inv-category").value;

  const trackedMatIds = new Set();
  allCharacters.forEach((ch) => {
    (ch.goals || []).forEach((g) => trackedMatIds.add(g.material_id));
  });

  const filtered = materialsCatalog.filter((m) => {
    if (inventoryTrackedOnly && !trackedMatIds.has(m.id) && (m.inventory_qty || 0) <= 0) {
      return false;
    }
    if (cat !== "all" && m.category !== cat) return false;
    if (!q) return true;
    return m.name_en.toLowerCase().includes(q) || m.name_it.toLowerCase().includes(q) || m.id.includes(q);
  });

  grid.innerHTML = filtered
    .map((m) => {
      const iconUrl = getIconUrl(m);
      const catLabel = CATEGORY_LABELS[m.category] || m.category;
      const qty = m.inventory_qty || 0;

      // Verifica se questo materiale può essere craftato 3->1 dal tier immediatamente inferiore
      let manualCraftBtn = "";
      const famId = matIdToFamilyId[m.id];
      const fam = famId ? getFamilyById(famId) : null;
      if (fam && fam.tiers && fam.tiers.length > 1) {
        const tIdx = fam.tiers.indexOf(m.id);
        if (tIdx > 0) {
          const lowerId = fam.tiers[tIdx - 1];
          const lowerMat = getMaterialById(lowerId);
          const lowerQty = lowerMat ? parseInt(lowerMat.inventory_qty || 0, 10) : 0;
          if (lowerQty >= 3) {
            manualCraftBtn = `<button type="button" class="btn btn-sm btn-outline" style="border-color:#66f2c2;color:#66f2c2;" onclick="craftSingleStep('${lowerId}', '${m.id}', 1)" title="Banco Alchimia: spendi 3× ${lowerMat.name_en} per creare +1 ${m.name_en}">⚗️+1</button>`;
          }
        }
      }

      return `
      <div class="inv-card">
        <div class="inv-header-row">
          <img src="${iconUrl}" class="mat-icon-lg" alt="${m.name_en}" loading="lazy" onerror="this.src='${FALLBACK_ICON}'" />
          <div class="inv-names">
            <strong>${m.name_en}</strong>
            <span>IT: ${m.name_it}</span>
          </div>
        </div>
        <div class="inv-controls">
          <span class="tag">${catLabel}</span>
          <div class="inv-stepper">
            ${manualCraftBtn}
            <button type="button" class="btn btn-sm btn-outline" onclick="updateInventoryQty('${m.id}', ${qty - 1})">-</button>
            <input
              type="number"
              class="input-text inv-qty-input"
              value="${qty}"
              min="0"
              onchange="updateInventoryQty('${m.id}', this.value)"
              onkeydown="if(event.key==='Enter') this.blur()"
            />
            <button type="button" class="btn btn-sm btn-outline" onclick="updateInventoryQty('${m.id}', ${qty + 1})">+</button>
            <button type="button" class="btn btn-sm btn-outline" onclick="updateInventoryQty('${m.id}', ${qty + 10})" title="Aggiungi 10">+10</button>
          </div>
        </div>
      </div>
    `;
    })
    .join("");
}

async function updateInventoryQty(matId, val) {
  const qty = Math.max(0, parseInt(val || "0", 10));
  await fetch(`/api/inventory/${matId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ quantity: qty, sync_goals: true }),
  });
}

function openMaterialModal() {
  document.getElementById("mat-modal").classList.remove("hidden");
}

function closeMaterialModal() {
  document.getElementById("mat-modal").classList.add("hidden");
}

async function saveNewMaterial() {
  const nameEn = document.getElementById("mat-en-input").value.trim();
  const nameIt = document.getElementById("mat-it-input").value.trim();
  const category = document.getElementById("mat-cat-input").value;
  const qty = parseInt(document.getElementById("mat-qty-input").value || "0", 10);
  const iconInput = document.getElementById("mat-icon-input");
  const iconUrl = iconInput ? iconInput.value.trim() : "";

  if (!nameEn || !nameIt) {
    alert("Inserisci il nome sia in Inglese che in Italiano per il riconoscimento OCR.");
    return;
  }
  const id = nameEn.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "");

  await fetch("/api/materials", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      id,
      name_en: nameEn,
      name_it: nameIt,
      category,
      inventory_qty: qty,
      icon_url: iconUrl,
    }),
  });

  document.getElementById("mat-en-input").value = "";
  document.getElementById("mat-it-input").value = "";
  if (iconInput) iconInput.value = "";
  closeMaterialModal();
  await fetchInitialData();
}

/* RECENT LOOT LOGS */
async function loadRecentLoot() {
  const res = await fetch("/api/loot/recent?limit=30");
  const rows = await res.json();
  const tbody = document.getElementById("logs-tbody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="4" class="muted">Nessun drop ancora registrato.</td></tr>`;
    return;
  }
  tbody.innerHTML = rows
    .map((r) => {
      const timeStr = new Date(r.timestamp).toLocaleTimeString("it-IT");
      const iconUrl = getIconUrl(r);
      return `
        <tr>
          <td>${timeStr}</td>
          <td>
            <div style="display:flex; align-items:center; gap:10px;">
              <img src="${iconUrl}" class="mat-icon-sm" alt="" onerror="this.src='${FALLBACK_ICON}'" />
              <span><strong>${r.name_en}</strong> / ${r.name_it}</span>
            </div>
          </td>
          <td style="color: var(--gold); font-weight:700;">+${r.amount}</td>
          <td class="muted">${r.raw_ocr || "-"}</td>
        </tr>
      `;
    })
    .join("");
}

window.addEventListener("DOMContentLoaded", () => {
  initTalentDropdowns();
  fetchInitialData();
  connectWebSocket();
});
