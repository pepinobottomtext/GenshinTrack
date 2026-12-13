use rusqlite::{params, Connection, Result};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Material {
    pub id: String,
    pub name_en: String,
    pub name_it: String,
    pub category: String,
    pub rarity: i32,
    pub inventory_qty: i32,
    pub icon_url: String,
    #[serde(default)]
    pub item_id: i64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrackingGoal {
    pub id: i64,
    pub character_id: i64,
    pub material_id: String,
    pub name_en: String,
    pub name_it: String,
    pub category: String,
    pub rarity: i32,
    pub target_qty: i32,
    pub current_qty: i32,
    pub craftable_add: i32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TrackedEntry {
    pub id: i64,
    pub name: String,
    pub entry_type: String, // "character" | "weapon"
    pub is_custom: bool,
    pub active: bool,
    pub avatar_url: String,
    pub goals: Vec<TrackingGoal>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LootEvent {
    pub id: i64,
    pub timestamp: String,
    pub material_id: String,
    pub name_en: String,
    pub name_it: String,
    pub rarity: i32,
    pub amount: i32,
    pub raw_ocr: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HudTierInfo {
    pub material_id: String,
    pub name_en: String,
    pub name_it: String,
    pub rarity: i32,
    pub current_qty: i32,
    pub target_qty: i32,
    pub craftable_add: i32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HudFamilyGroup {
    pub family_id: String,
    pub icon_id: String,
    pub name_en: String,
    pub name_it: String,
    pub tiers: Vec<HudTierInfo>,
    pub all_tier_ids: Vec<String>,
    pub craft_completes_family: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct OfficialEntry {
    pub id: String,
    pub name_en: String,
    pub name_it: String,
    pub rarity: i32,
    pub element: String,
    pub weapon_type: String,
    pub ui_icon: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HudConfig {
    pub x: i32,
    pub y: i32,
    pub width: i32,
    pub height: i32,
    pub monitor: String,
    pub threshold: i32,
    pub hud_mode: String,
    pub hud_anchor: String,
    pub hud_autohide_sec: i32,
    pub hud_orientation: String,
    pub hud_grouping: String,
    pub hud_max_per_row: usize,
    pub hud_scale: i32,
    pub hud_bg_opacity: i32,
    pub hud_offset_x: i32,
    pub hud_offset_y: i32,
    pub hud_show_names: bool,
    pub hud_show_bars: bool,
    pub hud_show_alchemy: bool,
    pub hud_show_completed: bool,
}

impl Default for HudConfig {
    fn default() -> Self {
        Self {
            x: 2887,
            y: 630,
            width: 858,
            height: 725,
            monitor: "DP-3".to_string(),
            threshold: 210,
            hud_mode: "always".to_string(),
            hud_anchor: "top-center".to_string(),
            hud_autohide_sec: 6,
            hud_orientation: "horizontal".to_string(),
            hud_grouping: "family".to_string(),
            hud_max_per_row: 8,
            hud_scale: 110,
            hud_bg_opacity: 82,
            hud_offset_x: 0,
            hud_offset_y: 12,
            hud_show_names: false,
            hud_show_bars: true,
            hud_show_alchemy: true,
            hud_show_completed: false,
        }
    }
}

impl HudConfig {
    pub fn load_from(path: &Path) -> Self {
        if let Ok(txt) = fs::read_to_string(path) {
            if let Ok(v) = serde_json::from_str::<serde_json::Value>(&txt) {
                let d = Self::default();
                return Self {
                    x: v.get("x").and_then(|x| x.as_i64()).unwrap_or(d.x as i64) as i32,
                    y: v.get("y").and_then(|x| x.as_i64()).unwrap_or(d.y as i64) as i32,
                    width: v.get("width").and_then(|x| x.as_i64()).unwrap_or(d.width as i64) as i32,
                    height: v.get("height").and_then(|x| x.as_i64()).unwrap_or(d.height as i64) as i32,
                    monitor: v.get("monitor").and_then(|x| x.as_str()).unwrap_or(&d.monitor).to_string(),
                    threshold: v.get("threshold").and_then(|x| x.as_i64()).unwrap_or(d.threshold as i64) as i32,
                    hud_mode: v.get("hud_mode").and_then(|x| x.as_str()).unwrap_or(&d.hud_mode).to_string(),
                    hud_anchor: v.get("hud_anchor").and_then(|x| x.as_str()).unwrap_or(&d.hud_anchor).to_string(),
                    hud_autohide_sec: v.get("hud_autohide_sec").and_then(|x| x.as_i64()).unwrap_or(d.hud_autohide_sec as i64) as i32,
                    hud_orientation: v.get("hud_orientation").and_then(|x| x.as_str()).unwrap_or(&d.hud_orientation).to_string(),
                    hud_grouping: v.get("hud_grouping").and_then(|x| x.as_str()).unwrap_or(&d.hud_grouping).to_string(),
                    hud_max_per_row: v.get("hud_max_per_row").and_then(|x| x.as_u64()).unwrap_or(d.hud_max_per_row as u64) as usize,
                    hud_scale: v.get("hud_scale").and_then(|x| x.as_i64()).unwrap_or(d.hud_scale as i64) as i32,
                    hud_bg_opacity: v.get("hud_bg_opacity").and_then(|x| x.as_i64()).unwrap_or(d.hud_bg_opacity as i64) as i32,
                    hud_offset_x: v.get("hud_offset_x").and_then(|x| x.as_i64()).unwrap_or(d.hud_offset_x as i64) as i32,
                    hud_offset_y: v.get("hud_offset_y").and_then(|x| x.as_i64()).unwrap_or(d.hud_offset_y as i64) as i32,
                    hud_show_names: v.get("hud_show_names").and_then(|x| x.as_bool()).unwrap_or(d.hud_show_names),
                    hud_show_bars: v.get("hud_show_bars").and_then(|x| x.as_bool()).unwrap_or(d.hud_show_bars),
                    hud_show_alchemy: v.get("hud_show_alchemy").and_then(|x| x.as_bool()).unwrap_or(d.hud_show_alchemy),
                    hud_show_completed: v.get("hud_show_completed").and_then(|x| x.as_bool()).unwrap_or(d.hud_show_completed),
                };
            }
        }
        Self::default()
    }

    pub fn save_to(&self, path: &Path) {
        if let Ok(txt) = serde_json::to_string_pretty(self) {
            let _ = fs::write(path, txt);
        }
    }
}

#[derive(Clone, Debug)]
pub struct FamilyMeta {
    pub family_id: String,
    pub rep_id: String,
    pub rep_name_en: String,
    pub rep_name_it: String,
    pub category: String,
    pub tier_index: usize,
    pub all_tier_ids: Vec<String>,
    pub rarity: i32,
}

pub struct TrackerDb {
    pub db_path: PathBuf,
    pub catalog_path: PathBuf,
    pub icons_dir: PathBuf,
    pub config_path: PathBuf,
    pub family_lookup: HashMap<String, FamilyMeta>,
    pub item_id_map: HashMap<String, i64>,
    pub official_characters: Vec<OfficialEntry>,
    pub official_weapons: Vec<OfficialEntry>,
}

impl TrackerDb {
    pub fn new(app_dir: &Path, data_dir: &Path) -> Self {
        let _ = fs::create_dir_all(data_dir);
        let db_path = data_dir.join("genshin_tracker.db");
        let config_path = data_dir.join("roi_config.json");
        let icons_dir = app_dir.join("static").join("icons");

        let bundled_catalog = app_dir.join("genshin_7_2_catalog.json");
        let data_catalog = data_dir.join("genshin_7_2_catalog.json");
        let catalog_path = if data_dir != app_dir && bundled_catalog.exists() {
            let should_copy = if !data_catalog.exists() {
                true
            } else {
                let b_meta = fs::metadata(&bundled_catalog).ok();
                let d_meta = fs::metadata(&data_catalog).ok();
                match (b_meta, d_meta) {
                    (Some(bm), Some(dm)) => {
                        bm.len() > dm.len()
                            || bm.modified().ok() > dm.modified().ok()
                    }
                    _ => false,
                }
            };
            if should_copy {
                let _ = fs::copy(&bundled_catalog, &data_catalog);
            }
            if data_catalog.exists() {
                data_catalog
            } else {
                bundled_catalog
            }
        } else {
            bundled_catalog
        };

        let mut db = Self {
            db_path,
            catalog_path,
            icons_dir,
            config_path,
            family_lookup: HashMap::new(),
            item_id_map: HashMap::new(),
            official_characters: Vec::new(),
            official_weapons: Vec::new(),
        };
        let _ = db.init_schema();
        db.load_catalog_metadata();
        db
    }

    fn connect(&self) -> Result<Connection> {
        let conn = Connection::open(&self.db_path)?;
        let _ = conn.execute("PRAGMA foreign_keys = ON;", []);
        Ok(conn)
    }

    fn init_schema(&self) -> Result<()> {
        let conn = self.connect()?;
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS materials (
                id TEXT PRIMARY KEY,
                name_en TEXT NOT NULL,
                name_it TEXT NOT NULL,
                category TEXT DEFAULT 'local_specialty',
                rarity INTEGER DEFAULT 1,
                inventory_qty INTEGER DEFAULT 0,
                icon_url TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS characters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                entry_type TEXT DEFAULT 'character',
                is_custom INTEGER DEFAULT 1,
                active INTEGER DEFAULT 1,
                avatar_url TEXT DEFAULT '',
                created_at TEXT DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS tracking_goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                character_id INTEGER NOT NULL,
                material_id TEXT NOT NULL,
                target_qty INTEGER NOT NULL DEFAULT 168,
                current_qty INTEGER NOT NULL DEFAULT 0,
                UNIQUE(character_id, material_id),
                FOREIGN KEY(character_id) REFERENCES characters(id) ON DELETE CASCADE,
                FOREIGN KEY(material_id) REFERENCES materials(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS loot_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                material_id TEXT NOT NULL,
                amount INTEGER NOT NULL DEFAULT 1,
                raw_ocr TEXT DEFAULT '',
                FOREIGN KEY(material_id) REFERENCES materials(id) ON DELETE CASCADE
            );",
        )?;
        Ok(())
    }

    pub fn load_catalog_metadata(&mut self) {
        let Ok(txt) = fs::read_to_string(&self.catalog_path) else {
            return;
        };
        let Ok(val) = serde_json::from_str::<serde_json::Value>(&txt) else {
            return;
        };

        let mut sorted_items: Vec<(String, i64, String, String, String, i32)> = Vec::new();
        if let Some(mats) = val.get("materials").and_then(|m| m.as_object()) {
            let conn_opt = self.connect().ok();
            for (slug, info) in mats {
                let item_id = info.get("item_id").and_then(|x| x.as_i64()).unwrap_or(999_999);
                let en = info.get("en").and_then(|x| x.as_str()).unwrap_or(slug).to_string();
                let it = info.get("it").and_then(|x| x.as_str()).unwrap_or(&en).to_string();
                let cat = info.get("category").and_then(|x| x.as_str()).unwrap_or("local_specialty").to_string();
                let rar = info.get("rarity").and_then(|x| x.as_i64()).unwrap_or(1) as i32;
                self.item_id_map.insert(slug.clone(), item_id);
                sorted_items.push((slug.clone(), item_id, en.clone(), it.clone(), cat.clone(), rar));

                if let Some(ref conn) = conn_opt {
                    let icon_url = format!("/static/icons/{}.png", slug);
                    let _ = conn.execute(
                        "INSERT OR IGNORE INTO materials (id, name_en, name_it, category, rarity, inventory_qty, icon_url)
                         VALUES (?1, ?2, ?3, ?4, ?5, 0, ?6)",
                        params![slug, en, it, cat, rar, icon_url],
                    );
                }
            }
        }

        sorted_items.sort_by_key(|x| x.1);

        // Build multi-rarity family lookup (mob_drop 3x, talent 3x, weapon_material 4x, gem 4x)
        for (cat_name, step) in [("mob_drop", 3usize), ("talent", 3usize), ("weapon_material", 4usize), ("gem", 4usize)] {
            let sub: Vec<_> = sorted_items
                .iter()
                .filter(|x| x.4 == cat_name && x.1 != 104319)
                .cloned()
                .collect();
            for grp in sub.chunks(step) {
                if grp.is_empty() {
                    continue;
                }
                let fam_id = format!("fam_{}_{}", cat_name, grp[0].0);
                let last = &grp[grp.len() - 1];
                let all_tids: Vec<String> = grp.iter().map(|g| g.0.clone()).collect();
                for (idx, g) in grp.iter().enumerate() {
                    self.family_lookup.insert(
                        g.0.clone(),
                        FamilyMeta {
                            family_id: fam_id.clone(),
                            rep_id: last.0.clone(),
                            rep_name_en: last.2.clone(),
                            rep_name_it: last.3.clone(),
                            category: cat_name.to_string(),
                            tier_index: idx,
                            all_tier_ids: all_tids.clone(),
                            rarity: g.5,
                        },
                    );
                }
            }
        }

        for g in &sorted_items {
            self.family_lookup.entry(g.0.clone()).or_insert_with(|| FamilyMeta {
                family_id: format!("fam_{}", g.0),
                rep_id: g.0.clone(),
                rep_name_en: g.2.clone(),
                rep_name_it: g.3.clone(),
                category: g.4.clone(),
                tier_index: 0,
                all_tier_ids: vec![g.0.clone()],
                rarity: g.5,
            });
        }

        // Load official characters & weapons
        if let Some(chars) = val.get("characters").and_then(|c| c.as_array()) {
            self.official_characters = chars
                .iter()
                .filter_map(|c| {
                    let yid = c.get("yatta_id").or_else(|| c.get("id"))?.as_str()?.to_string();
                    let name_en = c.get("name").or_else(|| c.get("en"))?.as_str()?.to_string();
                    let name_it = c.get("name_it").or_else(|| c.get("it")).and_then(|x| x.as_str()).unwrap_or(&name_en).to_string();
                    Some(OfficialEntry {
                        id: yid,
                        name_en,
                        name_it,
                        rarity: c.get("rarity").and_then(|x| x.as_i64()).unwrap_or(5) as i32,
                        element: c.get("element").and_then(|x| x.as_str()).unwrap_or("").to_string(),
                        weapon_type: c.get("weapon_type").and_then(|x| x.as_str()).unwrap_or("").to_string(),
                        ui_icon: c.get("ui_icon").and_then(|x| x.as_str()).unwrap_or("").to_string(),
                    })
                })
                .collect();
        }

        if let Some(weps) = val.get("weapons_5").and_then(|c| c.as_array()) {
            self.official_weapons = weps
                .iter()
                .filter_map(|w| {
                    let yid = w.get("yatta_id").or_else(|| w.get("id"))?.as_str()?.to_string();
                    let name_en = w.get("name").or_else(|| w.get("en"))?.as_str()?.to_string();
                    let name_it = w.get("name_it").or_else(|| w.get("it")).and_then(|x| x.as_str()).unwrap_or(&name_en).to_string();
                    Some(OfficialEntry {
                        id: yid,
                        name_en,
                        name_it,
                        rarity: w.get("rarity").and_then(|x| x.as_i64()).unwrap_or(5) as i32,
                        element: String::new(),
                        weapon_type: w.get("weapon_type").and_then(|x| x.as_str()).unwrap_or("").to_string(),
                        ui_icon: w.get("ui_icon").and_then(|x| x.as_str()).unwrap_or("").to_string(),
                    })
                })
                .collect();
        }
    }

    pub fn get_all_materials(&self) -> Vec<Material> {
        let Ok(conn) = self.connect() else {
            return Vec::new();
        };
        let Ok(mut stmt) = conn.prepare(
            "SELECT id, name_en, name_it, category, COALESCE(rarity, 1), inventory_qty, COALESCE(icon_url, '')
             FROM materials ORDER BY category, rarity, name_en",
        ) else {
            return Vec::new();
        };
        let rows = stmt
            .query_map([], |row| {
                let id: String = row.get(0)?;
                let item_id = *self.item_id_map.get(&id).unwrap_or(&999_999);
                Ok(Material {
                    id,
                    name_en: row.get(1)?,
                    name_it: row.get(2)?,
                    category: row.get(3)?,
                    rarity: row.get(4)?,
                    inventory_qty: row.get(5)?,
                    icon_url: row.get(6)?,
                    item_id,
                })
            })
            .ok();

        match rows {
            Some(iter) => iter.filter_map(|r| r.ok()).collect(),
            None => Vec::new(),
        }
    }

    pub fn get_all_entries(&self) -> Vec<TrackedEntry> {
        let Ok(conn) = self.connect() else {
            return Vec::new();
        };
        let inv_map: HashMap<String, i32> = self
            .get_all_materials()
            .into_iter()
            .map(|m| (m.id, m.inventory_qty))
            .collect();

        let Ok(mut stmt) = conn.prepare(
            "SELECT id, name, COALESCE(entry_type, 'character'), is_custom, active, COALESCE(avatar_url, '')
             FROM characters ORDER BY active DESC, id ASC",
        ) else {
            return Vec::new();
        };

        let entries_iter = stmt
            .query_map([], |row| {
                Ok(TrackedEntry {
                    id: row.get(0)?,
                    name: row.get(1)?,
                    entry_type: row.get(2)?,
                    is_custom: row.get::<_, i32>(3)? != 0,
                    active: row.get::<_, i32>(4)? != 0,
                    avatar_url: row.get(5)?,
                    goals: Vec::new(),
                })
            })
            .ok();

        let mut entries: Vec<TrackedEntry> = match entries_iter {
            Some(it) => it.filter_map(|r| r.ok()).collect(),
            None => Vec::new(),
        };

        // Precompute aggregated active target per material for alchemy 3->1 calculation
        let mut active_targets: HashMap<String, i32> = HashMap::new();
        if let Ok(mut g_stmt) = conn.prepare(
            "SELECT g.material_id, SUM(g.target_qty)
             FROM tracking_goals g
             JOIN characters c ON c.id = g.character_id
             WHERE c.active = 1
             GROUP BY g.material_id",
        ) {
            if let Ok(rows) = g_stmt.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i32>(1)?))) {
                for r in rows.flatten() {
                    active_targets.insert(r.0, r.1);
                }
            }
        }

        let craftable_map = self.compute_alchemy_craftable(&inv_map, &active_targets);

        for entry in &mut entries {
            if let Ok(mut g_stmt) = conn.prepare(
                "SELECT g.id, g.character_id, g.material_id, m.name_en, m.name_it, m.category,
                        COALESCE(m.rarity, 1), g.target_qty, m.inventory_qty
                 FROM tracking_goals g
                 JOIN materials m ON m.id = g.material_id
                 WHERE g.character_id = ?1
                 ORDER BY m.category, m.rarity, m.id",
            ) {
                if let Ok(rows) = g_stmt.query_map([entry.id], |row| {
                    let mid: String = row.get(2)?;
                    let c_add = *craftable_map.get(&mid).unwrap_or(&0);
                    Ok(TrackingGoal {
                        id: row.get(0)?,
                        character_id: row.get(1)?,
                        material_id: mid,
                        name_en: row.get(3)?,
                        name_it: row.get(4)?,
                        category: row.get(5)?,
                        rarity: row.get(6)?,
                        target_qty: row.get(7)?,
                        current_qty: row.get(8)?,
                        craftable_add: c_add,
                    })
                }) {
                    entry.goals = rows.flatten().collect();
                }
            }
        }
        entries
    }

    pub fn compute_alchemy_craftable(
        &self,
        inv_map: &HashMap<String, i32>,
        target_map: &HashMap<String, i32>,
    ) -> HashMap<String, i32> {
        let mut craftable: HashMap<String, i32> = HashMap::new();
        let mut processed_fams: std::collections::HashSet<String> = std::collections::HashSet::new();

        for meta in self.family_lookup.values() {
            if meta.all_tier_ids.len() <= 1 || processed_fams.contains(&meta.family_id) {
                continue;
            }
            processed_fams.insert(meta.family_id.clone());

            let mut carry = 0i32;
            for (idx, tid) in meta.all_tier_ids.iter().enumerate() {
                let cur = *inv_map.get(tid).unwrap_or(&0);
                let tgt = *target_map.get(tid).unwrap_or(&0);
                if idx > 0 && carry > 0 {
                    craftable.insert(tid.clone(), carry);
                }
                let effective = cur + carry;
                let surplus = (effective - tgt).max(0);
                carry = surplus / 3;
            }
        }
        craftable
    }

    pub fn build_hud_families(&self, show_completed: bool) -> Vec<HudFamilyGroup> {
        let inv_map: HashMap<String, i32> = self
            .get_all_materials()
            .into_iter()
            .map(|m| (m.id.clone(), m.inventory_qty))
            .collect();
        let mat_meta: HashMap<String, Material> = self
            .get_all_materials()
            .into_iter()
            .map(|m| (m.id.clone(), m))
            .collect();

        let mut active_targets: HashMap<String, i32> = HashMap::new();
        let mut ordered_mids: Vec<String> = Vec::new();
        if let Ok(conn) = self.connect() {
            if let Ok(mut stmt) = conn.prepare(
                "SELECT g.material_id, SUM(g.target_qty)
                 FROM tracking_goals g
                 JOIN characters c ON c.id = g.character_id
                 WHERE c.active = 1
                 GROUP BY g.material_id
                 ORDER BY g.id ASC",
            ) {
                if let Ok(rows) = stmt.query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, i32>(1)?))) {
                    for (mid, tgt) in rows.flatten() {
                        active_targets.insert(mid.clone(), tgt);
                        ordered_mids.push(mid);
                    }
                }
            }
        }

        let craftable_map = self.compute_alchemy_craftable(&inv_map, &active_targets);
        let mut fam_groups: Vec<HudFamilyGroup> = Vec::new();
        let mut seen_fams: HashMap<String, usize> = HashMap::new();

        for mid in ordered_mids {
            let tgt = *active_targets.get(&mid).unwrap_or(&0);
            let cur = *inv_map.get(&mid).unwrap_or(&0);
            if !show_completed && cur >= tgt {
                continue;
            }
            let Some(m) = mat_meta.get(&mid) else {
                continue;
            };
            let fmeta = self.family_lookup.get(&mid);
            let fam_id = fmeta.map(|f| f.family_id.clone()).unwrap_or_else(|| format!("fam_{}", mid));
            let rep_id = fmeta.map(|f| f.rep_id.clone()).unwrap_or_else(|| mid.clone());
            let rep_en = fmeta.map(|f| f.rep_name_en.clone()).unwrap_or_else(|| m.name_en.clone());
            let rep_it = fmeta.map(|f| f.rep_name_it.clone()).unwrap_or_else(|| m.name_it.clone());
            let all_tids = fmeta.map(|f| f.all_tier_ids.clone()).unwrap_or_else(|| vec![mid.clone()]);
            let c_add = *craftable_map.get(&mid).unwrap_or(&0);

            let tier = HudTierInfo {
                material_id: mid.clone(),
                name_en: m.name_en.clone(),
                name_it: m.name_it.clone(),
                rarity: m.rarity,
                current_qty: cur,
                target_qty: tgt,
                craftable_add: c_add,
            };

            if let Some(&idx) = seen_fams.get(&fam_id) {
                fam_groups[idx].tiers.push(tier);
            } else {
                seen_fams.insert(fam_id.clone(), fam_groups.len());
                fam_groups.push(HudFamilyGroup {
                    family_id: fam_id,
                    icon_id: rep_id,
                    name_en: rep_en,
                    name_it: rep_it,
                    tiers: vec![tier],
                    all_tier_ids: all_tids,
                    craft_completes_family: false,
                });
            }
        }

        for fg in &mut fam_groups {
            fg.tiers.sort_by_key(|t| t.rarity);
            if let Some(highest) = fg.tiers.last() {
                fg.icon_id = highest.material_id.clone();
            }
            fg.craft_completes_family = fg.tiers.iter().any(|t| t.craftable_add > 0)
                && fg.tiers.iter().all(|t| t.current_qty + t.craftable_add >= t.target_qty);
        }
        fam_groups
    }

    pub fn set_inventory_qty(&self, material_id: &str, new_qty: i32) {
        let clamped = new_qty.max(0);
        if let Ok(conn) = self.connect() {
            let _ = conn.execute(
                "UPDATE materials SET inventory_qty = ?1 WHERE id = ?2",
                params![clamped, material_id],
            );
            let _ = conn.execute(
                "UPDATE tracking_goals SET current_qty = ?1 WHERE material_id = ?2",
                params![clamped, material_id],
            );
        }
    }

    pub fn record_loot(&self, material_id: &str, amount: i32, raw_ocr: &str) -> Option<LootEvent> {
        let conn = self.connect().ok()?;
        let (name_en, name_it, rarity, cur_inv): (String, String, i32, i32) = conn
            .query_row(
                "SELECT name_en, name_it, COALESCE(rarity, 1), inventory_qty FROM materials WHERE id = ?1",
                params![material_id],
                |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
            )
            .ok()?;

        let new_inv = (cur_inv + amount).max(0);
        let now_str = chrono::Utc::now().to_rfc3339();
        let _ = conn.execute(
            "UPDATE materials SET inventory_qty = ?1 WHERE id = ?2",
            params![new_inv, material_id],
        );
        let _ = conn.execute(
            "UPDATE tracking_goals SET current_qty = ?1 WHERE material_id = ?2",
            params![new_inv, material_id],
        );
        let _ = conn.execute(
            "INSERT INTO loot_events (timestamp, material_id, amount, raw_ocr) VALUES (?1, ?2, ?3, ?4)",
            params![now_str, material_id, amount, raw_ocr],
        );
        let id = conn.last_insert_rowid();
        Some(LootEvent {
            id,
            timestamp: now_str,
            material_id: material_id.to_string(),
            name_en,
            name_it,
            rarity,
            amount,
            raw_ocr: raw_ocr.to_string(),
        })
    }

    pub fn craft_family_cascade(&self, target_material_id: &str) -> i32 {
        let Some(meta) = self.family_lookup.get(target_material_id) else {
            return 0;
        };
        if meta.all_tier_ids.len() <= 1 {
            return 0;
        }
        let Ok(conn) = self.connect() else {
            return 0;
        };

        let mut total_crafted = 0;
        for i in 0..(meta.all_tier_ids.len() - 1) {
            let low_id = &meta.all_tier_ids[i];
            let high_id = &meta.all_tier_ids[i + 1];

            let low_inv: i32 = conn
                .query_row("SELECT inventory_qty FROM materials WHERE id = ?1", [low_id], |r| r.get(0))
                .unwrap_or(0);
            let low_tgt: i32 = conn
                .query_row(
                    "SELECT COALESCE(SUM(g.target_qty), 0) FROM tracking_goals g JOIN characters c ON c.id = g.character_id WHERE c.active = 1 AND g.material_id = ?1",
                    [low_id],
                    |r| r.get(0),
                )
                .unwrap_or(0);

            let surplus = (low_inv - low_tgt).max(0);
            let craft_cnt = surplus / 3;
            if craft_cnt > 0 {
                let high_inv: i32 = conn
                    .query_row("SELECT inventory_qty FROM materials WHERE id = ?1", [high_id], |r| r.get(0))
                    .unwrap_or(0);
                self.set_inventory_qty(low_id, low_inv - craft_cnt * 3);
                self.set_inventory_qty(high_id, high_inv + craft_cnt);
                total_crafted += craft_cnt;
            }
            if high_id == target_material_id {
                break;
            }
        }
        total_crafted
    }

    pub fn consume_goal(&self, goal_id: i64) {
        let Ok(conn) = self.connect() else {
            return;
        };
        if let Ok((mid, tgt)) = conn.query_row(
            "SELECT material_id, target_qty FROM tracking_goals WHERE id = ?1",
            [goal_id],
            |r| Ok((r.get::<_, String>(0)?, r.get::<_, i32>(1)?)),
        ) {
            let cur: i32 = conn
                .query_row("SELECT inventory_qty FROM materials WHERE id = ?1", [&mid], |r| r.get(0))
                .unwrap_or(0);
            self.set_inventory_qty(&mid, (cur - tgt).max(0));
            let _ = conn.execute("DELETE FROM tracking_goals WHERE id = ?1", [goal_id]);
        }
    }

    pub fn consume_entry_materials(&self, char_id: i64, only_completed: bool) {
        let Ok(conn) = self.connect() else {
            return;
        };
        let Ok(mut stmt) = conn.prepare(
            "SELECT g.id, g.material_id, g.target_qty, m.inventory_qty
             FROM tracking_goals g JOIN materials m ON m.id = g.material_id
             WHERE g.character_id = ?1",
        ) else {
            return;
        };
        let rows: Vec<(i64, String, i32, i32)> = stmt
            .query_map([char_id], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)))
            .ok()
            .into_iter()
            .flatten()
            .flatten()
            .collect();

        for (gid, mid, tgt, cur) in rows {
            if !only_completed || cur >= tgt {
                self.set_inventory_qty(&mid, (cur - tgt).max(0));
                let _ = conn.execute("DELETE FROM tracking_goals WHERE id = ?1", [gid]);
            }
        }
    }

    pub fn toggle_entry_active(&self, char_id: i64, active: bool) {
        if let Ok(conn) = self.connect() {
            let _ = conn.execute(
                "UPDATE characters SET active = ?1 WHERE id = ?2",
                params![if active { 1 } else { 0 }, char_id],
            );
        }
    }

    pub fn delete_entry(&self, char_id: i64) {
        if let Ok(conn) = self.connect() {
            let _ = conn.execute("DELETE FROM tracking_goals WHERE character_id = ?1", [char_id]);
            let _ = conn.execute("DELETE FROM characters WHERE id = ?1", [char_id]);
        }
    }

    pub fn save_entry(
        &self,
        name: &str,
        entry_type: &str,
        is_custom: bool,
        active: bool,
        avatar_url: &str,
        goals: &[(String, i32, i32)], // (material_id, current_qty, target_qty)
    ) {
        let Ok(conn) = self.connect() else {
            return;
        };
        let now_str = chrono::Utc::now().to_rfc3339();
        let _ = conn.execute(
            "INSERT INTO characters (name, entry_type, is_custom, active, avatar_url, created_at)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6)
             ON CONFLICT(name) DO UPDATE SET
               entry_type = excluded.entry_type,
               is_custom = excluded.is_custom,
               active = excluded.active,
               avatar_url = CASE WHEN excluded.avatar_url != '' THEN excluded.avatar_url ELSE characters.avatar_url END",
            params![name, entry_type, if is_custom { 1 } else { 0 }, if active { 1 } else { 0 }, avatar_url, now_str],
        );

        let Ok(char_id) = conn.query_row("SELECT id FROM characters WHERE name = ?1", [name], |r| r.get::<_, i64>(0)) else {
            return;
        };

        let _ = conn.execute("DELETE FROM tracking_goals WHERE character_id = ?1", [char_id]);
        for (mid, cur_q, tgt_q) in goals {
            if *tgt_q <= 0 {
                continue;
            }
            self.set_inventory_qty(mid, *cur_q);
            let _ = conn.execute(
                "INSERT OR REPLACE INTO tracking_goals (character_id, material_id, target_qty, current_qty)
                 VALUES (?1, ?2, ?3, ?4)",
                params![char_id, mid, tgt_q, cur_q],
            );
        }
    }

    pub fn add_custom_material(
        &self,
        name_en: &str,
        name_it: &str,
        category: &str,
        rarity: i32,
        initial_qty: i32,
    ) -> Option<String> {
        let slug: String = name_en
            .trim()
            .to_lowercase()
            .chars()
            .map(|c| if c.is_alphanumeric() { c } else { '_' })
            .collect::<String>()
            .split('_')
            .filter(|s| !s.is_empty())
            .collect::<Vec<_>>()
            .join("_");
        if slug.is_empty() {
            return None;
        }
        let it_val = if name_it.trim().is_empty() { name_en.trim() } else { name_it.trim() };
        let icon_url = format!("/static/icons/{}.png", slug);
        let conn = self.connect().ok()?;
        let _ = conn.execute(
            "INSERT INTO materials (id, name_en, name_it, category, rarity, inventory_qty, icon_url)
             VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)
             ON CONFLICT(id) DO UPDATE SET
               name_en = excluded.name_en,
               name_it = excluded.name_it,
               category = excluded.category,
               rarity = excluded.rarity,
               inventory_qty = excluded.inventory_qty",
            params![slug, name_en.trim(), it_val, category, rarity.clamp(1, 5), initial_qty.max(0), icon_url],
        );
        Some(slug)
    }

    pub fn get_recent_loot(&self, limit: usize) -> Vec<LootEvent> {
        let Ok(conn) = self.connect() else {
            return Vec::new();
        };
        let Ok(mut stmt) = conn.prepare(
            "SELECT l.id, l.timestamp, l.material_id, m.name_en, m.name_it, COALESCE(m.rarity, 1), l.amount, COALESCE(l.raw_ocr, '')
             FROM loot_events l
             JOIN materials m ON m.id = l.material_id
             ORDER BY l.id DESC LIMIT ?1",
        ) else {
            return Vec::new();
        };
        let rows = stmt
            .query_map([limit as i64], |r| {
                Ok(LootEvent {
                    id: r.get(0)?,
                    timestamp: r.get(1)?,
                    material_id: r.get(2)?,
                    name_en: r.get(3)?,
                    name_it: r.get(4)?,
                    rarity: r.get(5)?,
                    amount: r.get(6)?,
                    raw_ocr: r.get(7)?,
                })
            })
            .ok();
        match rows {
            Some(it) => it.flatten().collect(),
            None => Vec::new(),
        }
    }

    pub fn undo_loot_events(&self, event_ids: &[i64]) {
        if event_ids.is_empty() {
            return;
        }
        let Ok(conn) = self.connect() else {
            return;
        };
        for &eid in event_ids {
            if let Ok((mid, amt)) = conn.query_row(
                "SELECT material_id, amount FROM loot_events WHERE id = ?1",
                [eid],
                |r| Ok((r.get::<_, String>(0)?, r.get::<_, i32>(1)?)),
            ) {
                let cur: i32 = conn
                    .query_row("SELECT inventory_qty FROM materials WHERE id = ?1", [&mid], |r| r.get(0))
                    .unwrap_or(0);
                self.set_inventory_qty(&mid, (cur - amt).max(0));
                let _ = conn.execute("DELETE FROM loot_events WHERE id = ?1", [eid]);
            }
        }
    }
}
