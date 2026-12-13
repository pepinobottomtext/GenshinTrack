mod db;

use db::{
    FamilyMeta, HudConfig, HudFamilyGroup, HudTierInfo, LootEvent, Material, TrackedEntry,
    TrackerDb,
};
use eframe::egui::{
    self, Align2, Color32, FontData, FontDefinitions, FontFamily, FontId, Margin, Pos2, Rect,
    RichText, Rounding, Sense, Stroke, TextureHandle, Vec2,
};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::time::{Duration, Instant};

// Palette identica a style.css
const BG_DARK: Color32 = Color32::from_rgb(13, 17, 26);
const PANEL_BG: Color32 = Color32::from_rgb(19, 25, 38);
const CARD_BG: Color32 = Color32::from_rgb(24, 31, 46);
const CARD_INNER_BG: Color32 = Color32::from_rgb(16, 21, 32);
const CARD_BORDER: Color32 = Color32::from_rgb(48, 59, 84);
const GOLD_ACCENT: Color32 = Color32::from_rgb(211, 188, 142);
const GOLD_BRIGHT: Color32 = Color32::from_rgb(255, 215, 110);
const GOLD_DARK_BG: Color32 = Color32::from_rgb(48, 39, 23);
const EMERALD_ALCHEMY: Color32 = Color32::from_rgb(102, 242, 194);
const EMERALD_DARK_BG: Color32 = Color32::from_rgb(18, 48, 40);
const DANGER_RED: Color32 = Color32::from_rgb(248, 113, 113);
const TEXT_MAIN: Color32 = Color32::from_rgb(235, 240, 248);
const TEXT_MUTED: Color32 = Color32::from_rgb(148, 163, 184);

fn rarity_color(rarity: i32) -> Color32 {
    match rarity {
        2 => Color32::from_rgb(124, 217, 146),
        3 => Color32::from_rgb(102, 178, 255),
        4 => Color32::from_rgb(208, 168, 255),
        5 => Color32::from_rgb(255, 212, 107),
        _ => Color32::from_rgb(226, 232, 240),
    }
}

#[derive(PartialEq, Eq, Clone, Copy)]
enum ActiveTab {
    Tracker,
    Inventory,
    History,
    HudSettings,
}

#[derive(PartialEq, Eq, Clone, Copy)]
enum FilterType {
    All,
    CharactersOnly,
    WeaponsOnly,
}

#[derive(PartialEq, Eq, Clone, Copy)]
enum ButtonKind {
    GoldPrimary,
    BluePrimary,
    EmeraldOutline,
    GoldOutline,
    Outline,
    DangerOutline,
    Subtle,
}

fn genshin_button(ui: &mut egui::Ui, label: &str, kind: ButtonKind, size: Vec2) -> egui::Response {
    let (bg_normal, bg_hover, fg_col, border_col) = match kind {
        ButtonKind::GoldPrimary => (
            GOLD_ACCENT,
            GOLD_BRIGHT,
            Color32::from_rgb(18, 22, 32),
            GOLD_BRIGHT,
        ),
        ButtonKind::BluePrimary => (
            Color32::from_rgb(88, 166, 248),
            Color32::from_rgb(122, 188, 255),
            Color32::from_rgb(14, 19, 28),
            Color32::from_rgb(145, 202, 255),
        ),
        ButtonKind::EmeraldOutline => (
            EMERALD_DARK_BG,
            Color32::from_rgb(26, 68, 56),
            EMERALD_ALCHEMY,
            EMERALD_ALCHEMY,
        ),
        ButtonKind::GoldOutline => (
            GOLD_DARK_BG,
            Color32::from_rgb(68, 55, 30),
            GOLD_BRIGHT,
            GOLD_ACCENT,
        ),
        ButtonKind::DangerOutline => (
            Color32::from_rgb(46, 22, 28),
            Color32::from_rgb(72, 30, 38),
            DANGER_RED,
            Color32::from_rgb(150, 58, 68),
        ),
        ButtonKind::Outline => (
            Color32::from_rgb(27, 35, 52),
            Color32::from_rgb(38, 49, 72),
            TEXT_MAIN,
            Color32::from_rgb(68, 82, 114),
        ),
        ButtonKind::Subtle => (
            Color32::from_rgb(30, 38, 56),
            Color32::from_rgb(46, 58, 84),
            TEXT_MAIN,
            CARD_BORDER,
        ),
    };

    let font_id = FontId::new(12.8, FontFamily::Proportional);
    let galley = ui.painter().layout_no_wrap(label.to_string(), font_id.clone(), fg_col);
    let desired = Vec2::new(
        size.x.max(galley.size().x + 20.0),
        size.y.max(galley.size().y + 10.0),
    );

    let (rect, resp) = ui.allocate_exact_size(desired, Sense::click());
    if ui.is_rect_visible(rect) {
        let hovered = resp.hovered();
        let active = resp.is_pointer_button_down_on();
        let fill = if active {
            bg_hover
        } else if hovered {
            bg_hover
        } else {
            bg_normal
        };
        let stroke_col = if hovered { GOLD_BRIGHT } else { border_col };
        let stroke_w = if hovered { 1.4 } else { 1.0 };

        ui.painter().rect(
            rect,
            Rounding::same(7.0),
            fill,
            Stroke::new(stroke_w, stroke_col),
        );
        ui.painter().text(
            rect.center(),
            Align2::CENTER_CENTER,
            label,
            font_id,
            fg_col,
        );
    }
    if resp.hovered() {
        ui.ctx().set_cursor_icon(egui::CursorIcon::PointingHand);
    }
    resp
}

struct BuilderModalState {
    open: bool,
    entry_type: String,
    is_custom: bool,
    picker_tab: String, // "official" | "families"
    name: String,
    avatar_url: String,
    search_official: String,
    search_family: String,
    cat_filter: String,
    from_stage: usize, // 0..6
    to_stage: usize,   // 0..6
    cur_t_na: usize,   // 1..10
    cur_t_e: usize,    // 1..10
    cur_t_q: usize,    // 1..10
    tgt_t_na: usize,   // 1..10
    tgt_t_e: usize,    // 1..10
    tgt_t_q: usize,    // 1..10
    selected_family_ids: Vec<String>,
    selected_goals: Vec<(String, i32, i32)>,
}

impl Default for BuilderModalState {
    fn default() -> Self {
        Self {
            open: false,
            entry_type: "character".to_string(),
            is_custom: false,
            picker_tab: "official".to_string(),
            name: String::new(),
            avatar_url: String::new(),
            search_official: String::new(),
            search_family: String::new(),
            cat_filter: "all".to_string(),
            from_stage: 0,
            to_stage: 6,
            cur_t_na: 1,
            cur_t_e: 1,
            cur_t_q: 1,
            tgt_t_na: 1,
            tgt_t_e: 8,
            tgt_t_q: 8,
            selected_family_ids: Vec::new(),
            selected_goals: Vec::new(),
        }
    }
}

#[derive(Default)]
struct NewMaterialModalState {
    open: bool,
    name_en: String,
    name_it: String,
    category: String,
    rarity: i32,
    initial_qty: i32,
}

fn compute_single_talent_cost(from_lv: usize, to_lv: usize) -> ([i32; 3], [i32; 3], i32, i32) {
    let mut books = [0i32; 3];
    let mut mob = [0i32; 3];
    let mut weekly = 0i32;
    let mut crown = 0i32;
    // (book_tier, book_cnt, mob_tier, mob_cnt, weekly, crown) for levels 2..=10
    let steps: [(usize, i32, usize, i32, i32, i32); 11] = [
        (0, 0, 0, 0, 0, 0), // 0
        (0, 0, 0, 0, 0, 0), // 1
        (0, 3, 0, 6, 0, 0), // 2
        (1, 2, 1, 3, 0, 0), // 3
        (1, 4, 1, 4, 0, 0), // 4
        (1, 6, 1, 6, 0, 0), // 5
        (1, 9, 1, 9, 0, 0), // 6
        (2, 4, 2, 4, 1, 0), // 7
        (2, 6, 2, 6, 1, 0), // 8
        (2, 12, 2, 9, 2, 0), // 9
        (2, 16, 2, 12, 2, 1), // 10
    ];
    let start = (from_lv.max(1) + 1).min(11);
    let end = to_lv.clamp(1, 10);
    if start <= end {
        for lv in start..=end {
            let (bt, bc, mt, mc, w, c) = steps[lv];
            books[bt] += bc;
            mob[mt] += mc;
            weekly += w;
            crown += c;
        }
    }
    (books, mob, weekly, crown)
}

fn compute_char_stage_range(from_s: usize, to_s: usize) -> (i32, i32, [i32; 3], [i32; 4]) {
    let cum_spec = [0, 3, 13, 33, 63, 108, 168];
    let cum_boss = [0, 0, 2, 6, 14, 26, 46];
    let cum_mob = [
        [0, 0, 0],
        [3, 0, 0],
        [18, 0, 0],
        [18, 12, 0],
        [18, 30, 0],
        [18, 30, 12],
        [18, 30, 36],
    ];
    let cum_gem = [
        [0, 0, 0, 0],
        [1, 0, 0, 0],
        [1, 3, 0, 0],
        [1, 9, 0, 0],
        [1, 9, 3, 0],
        [1, 9, 9, 0],
        [1, 9, 9, 6],
    ];
    let f = from_s.min(6);
    let t = to_s.min(6).max(f);
    (
        cum_spec[t] - cum_spec[f],
        cum_boss[t] - cum_boss[f],
        [
            cum_mob[t][0] - cum_mob[f][0],
            cum_mob[t][1] - cum_mob[f][1],
            cum_mob[t][2] - cum_mob[f][2],
        ],
        [
            cum_gem[t][0] - cum_gem[f][0],
            cum_gem[t][1] - cum_gem[f][1],
            cum_gem[t][2] - cum_gem[f][2],
            cum_gem[t][3] - cum_gem[f][3],
        ],
    )
}

fn compute_weapon5_stage_range(from_s: usize, to_s: usize) -> ([i32; 4], [i32; 3], [i32; 3]) {
    let dom = [
        [0, 0, 0, 0],
        [5, 0, 0, 0],
        [5, 5, 0, 0],
        [5, 14, 0, 0],
        [5, 14, 5, 0],
        [5, 14, 14, 0],
        [5, 14, 14, 6],
    ];
    let eli = [
        [0, 0, 0],
        [5, 0, 0],
        [23, 0, 0],
        [23, 9, 0],
        [23, 27, 0],
        [23, 27, 14],
        [23, 27, 41],
    ];
    let com = [
        [0, 0, 0],
        [3, 0, 0],
        [15, 0, 0],
        [15, 9, 0],
        [15, 23, 0],
        [15, 23, 9],
        [15, 23, 27],
    ];
    let f = from_s.min(6);
    let t = to_s.min(6).max(f);
    (
        [
            dom[t][0] - dom[f][0],
            dom[t][1] - dom[f][1],
            dom[t][2] - dom[f][2],
            dom[t][3] - dom[f][3],
        ],
        [
            eli[t][0] - eli[f][0],
            eli[t][1] - eli[f][1],
            eli[t][2] - eli[f][2],
        ],
        [
            com[t][0] - com[f][0],
            com[t][1] - com[f][1],
            com[t][2] - com[f][2],
        ],
    )
}

pub struct GenshinTrackRustApp {
    base_dir: PathBuf,
    db: TrackerDb,
    hud_cfg: HudConfig,
    tab: ActiveTab,
    filter_type: FilterType,
    inv_search: String,
    inv_cat_filter: String,
    inv_only_tracked: bool,

    entries: Vec<TrackedEntry>,
    materials: Vec<Material>,
    hud_families: Vec<HudFamilyGroup>,
    recent_loot: Vec<LootEvent>,
    last_db_refresh: Instant,
    last_seen_loot_id: i64,
    toast_banner: Option<(String, Instant)>,

    textures: HashMap<String, TextureHandle>,
    failed_textures: std::collections::HashSet<String>,
    downloading_icons: std::sync::Arc<std::sync::Mutex<std::collections::HashSet<String>>>,

    builder: BuilderModalState,
    new_mat_modal: NewMaterialModalState,
    scanner_modal_open: bool,
    bag_live_mode: bool,
    bag_scope: String,
    bag_pages: i32,
    uid_input: String,
    status_message: Option<(String, Instant)>,
    goal_input_bufs: HashMap<String, String>,
    card_heights: HashMap<i64, f32>,
    history_show_raw_ocr: bool,
    history_group_consecutive: bool,
    ocr_enabled: bool,
    last_window_focused: Option<bool>,

    ocr_daemon_child: Option<Child>,
    hud_overlay_child: Option<Child>,
}

impl GenshinTrackRustApp {
    pub fn new(cc: &eframe::CreationContext<'_>, base_dir: PathBuf, data_dir: PathBuf) -> Self {
        egui_extras::install_image_loaders(&cc.egui_ctx);
        Self::install_custom_fonts(&cc.egui_ctx);
        Self::configure_genshin_theme(&cc.egui_ctx);

        let db = TrackerDb::new(&base_dir, &data_dir);
        let hud_cfg = HudConfig::load_from(&db.config_path);

        let mut app = Self {
            base_dir,
            db,
            hud_cfg,
            tab: ActiveTab::Tracker,
            filter_type: FilterType::All,
            inv_search: String::new(),
            inv_cat_filter: "all".to_string(),
            inv_only_tracked: true,
            entries: Vec::new(),
            materials: Vec::new(),
            hud_families: Vec::new(),
            recent_loot: Vec::new(),
            last_db_refresh: Instant::now() - Duration::from_secs(10),
            last_seen_loot_id: 0,
            toast_banner: None,
            textures: HashMap::new(),
            failed_textures: std::collections::HashSet::new(),
            downloading_icons: std::sync::Arc::new(std::sync::Mutex::new(std::collections::HashSet::new())),
            builder: BuilderModalState::default(),
            new_mat_modal: NewMaterialModalState {
                open: false,
                name_en: String::new(),
                name_it: String::new(),
                category: "local_specialty".to_string(),
                rarity: 1,
                initial_qty: 0,
            },
            scanner_modal_open: false,
            bag_live_mode: false,
            bag_scope: "tracked".to_string(),
            bag_pages: 2,
            uid_input: "704430113".to_string(),
            status_message: None,
            goal_input_bufs: HashMap::new(),
            card_heights: HashMap::new(),
            history_show_raw_ocr: false,
            history_group_consecutive: true,
            ocr_enabled: true,
            last_window_focused: None,
            ocr_daemon_child: None,
            hud_overlay_child: None,
        };
        app.refresh_data();
        if let Some(first) = app.recent_loot.first() {
            app.last_seen_loot_id = first.id;
        }
        app.ensure_background_workers();
        app
    }

    fn install_custom_fonts(ctx: &egui::Context) {
        let mut fonts = FontDefinitions::default();

        for font_candidate in [
            "/usr/share/fonts/noto/NotoSans-SemiBold.ttf",
            "/usr/share/fonts/noto/NotoSans-Medium.ttf",
            "/usr/share/fonts/noto/NotoSans-Regular.ttf",
            "/usr/share/fonts/TTF/DejaVuSans.ttf",
        ] {
            if let Ok(bytes) = std::fs::read(font_candidate) {
                fonts.font_data.insert(
                    "genshin_sans".to_owned(),
                    FontData::from_owned(bytes),
                );
                if let Some(fam) = fonts.families.get_mut(&FontFamily::Proportional) {
                    fam.insert(0, "genshin_sans".to_owned());
                }
                break;
            }
        }

        // Aggiunge i font di fallback completi per frecce (→), simboli alchemici (⚗), spade (⚔), icone e Unicode
        for (idx, sym_font) in [
            "/usr/share/fonts/TTF/DejaVuSans.ttf",
            "/usr/share/fonts/noto/NotoSansSymbols-Regular.ttf",
            "/usr/share/fonts/noto/NotoSansSymbols2-Regular.ttf",
        ]
        .iter()
        .enumerate()
        {
            if let Ok(bytes) = std::fs::read(sym_font) {
                let key = format!("genshin_sym_{}", idx);
                fonts.font_data.insert(key.clone(), FontData::from_owned(bytes));
                if let Some(fam) = fonts.families.get_mut(&FontFamily::Proportional) {
                    fam.push(key.clone());
                }
                if let Some(mfam) = fonts.families.get_mut(&FontFamily::Monospace) {
                    mfam.push(key);
                }
            }
        }

        for serif_candidate in [
            "/usr/share/fonts/noto/NotoSerif-Bold.ttf",
            "/usr/share/fonts/noto/NotoSerif-Medium.ttf",
            "/usr/share/fonts/TTF/DejaVuSerif-Bold.ttf",
        ] {
            if let Ok(bytes) = std::fs::read(serif_candidate) {
                fonts.font_data.insert(
                    "genshin_serif".to_owned(),
                    FontData::from_owned(bytes),
                );
                let mut vec_f = vec!["genshin_serif".to_owned(), "genshin_sans".to_owned()];
                for idx in 0..3 {
                    let k = format!("genshin_sym_{}", idx);
                    if fonts.font_data.contains_key(&k) {
                        vec_f.push(k);
                    }
                }
                fonts.families.insert(FontFamily::Name("genshin_serif".into()), vec_f);
                break;
            }
        }

        ctx.set_fonts(fonts);
    }

    fn configure_genshin_theme(ctx: &egui::Context) {
        let mut style = (*ctx.style()).clone();
        style.spacing.item_spacing = Vec2::new(8.0, 8.0);
        style.spacing.button_padding = Vec2::new(11.0, 6.0);
        style.spacing.window_margin = Margin::same(14.0);

        let mut visuals = egui::Visuals::dark();
        visuals.panel_fill = BG_DARK;
        visuals.window_fill = PANEL_BG;
        visuals.window_rounding = Rounding::same(12.0);
        visuals.window_stroke = Stroke::new(1.2, GOLD_ACCENT);
        visuals.faint_bg_color = CARD_BG;
        visuals.extreme_bg_color = CARD_INNER_BG;

        visuals.widgets.noninteractive.bg_fill = CARD_BG;
        visuals.widgets.noninteractive.rounding = Rounding::same(8.0);
        visuals.widgets.noninteractive.bg_stroke = Stroke::new(1.0, CARD_BORDER);
        visuals.widgets.noninteractive.fg_stroke = Stroke::new(1.0, TEXT_MAIN);

        visuals.widgets.inactive.bg_fill = Color32::from_rgb(30, 39, 58);
        visuals.widgets.inactive.rounding = Rounding::same(7.0);
        visuals.widgets.inactive.bg_stroke = Stroke::new(1.0, Color32::from_rgb(60, 74, 106));
        visuals.widgets.inactive.fg_stroke = Stroke::new(1.0, TEXT_MAIN);

        visuals.widgets.hovered.bg_fill = Color32::from_rgb(44, 56, 84);
        visuals.widgets.hovered.rounding = Rounding::same(7.0);
        visuals.widgets.hovered.bg_stroke = Stroke::new(1.3, GOLD_ACCENT);
        visuals.widgets.hovered.fg_stroke = Stroke::new(1.0, GOLD_BRIGHT);

        visuals.widgets.active.bg_fill = Color32::from_rgb(56, 70, 104);
        visuals.widgets.active.rounding = Rounding::same(7.0);
        visuals.widgets.active.bg_stroke = Stroke::new(1.5, GOLD_BRIGHT);

        visuals.selection.bg_fill = Color32::from_rgba_premultiplied(211, 188, 142, 60);
        visuals.selection.stroke = Stroke::new(1.2, GOLD_BRIGHT);

        style.visuals = visuals;
        ctx.set_style(style);
    }

    fn resolve_python_bin(&self) -> Option<PathBuf> {
        if let Ok(env_py) = std::env::var("GENSHINTRACK_PYTHON") {
            let p = PathBuf::from(env_py);
            if p.exists() {
                return Some(p);
            }
        }
        let venv_py = self.base_dir.join(".venv").join("bin").join("python");
        if venv_py.exists() {
            return Some(venv_py);
        }
        if let Some(parent) = self.base_dir.parent() {
            let bundled_py = parent.join("python").join("bin").join("python3");
            if bundled_py.exists() {
                return Some(bundled_py);
            }
        }
        Some(PathBuf::from("python3"))
    }

    fn ensure_background_workers(&mut self) {
        let backend_alive = std::net::TcpStream::connect_timeout(
            &"127.0.0.1:8000".parse().unwrap(),
            Duration::from_millis(180),
        )
        .is_ok();

        let Some(py_bin) = self.resolve_python_bin() else {
            return;
        };
        if !backend_alive {
            if let Ok(child) = Command::new(&py_bin)
                .arg("-u")
                .arg(self.base_dir.join("backend.py"))
                .current_dir(&self.base_dir)
                .spawn()
            {
                self.ocr_daemon_child = Some(child);
            }
        }

        // Avvia anche l'Overlay HUD In-Game (Wayland GtkLayerShell / CrossPlatformHudWindow) se non è già attivo
        if self.hud_overlay_child.is_none() {
            let hud_alive = Command::new("pgrep")
                .args(["-f", "overlay_adapter.py"])
                .output()
                .map(|o| o.status.success())
                .unwrap_or(false);
            if !hud_alive {
                if let Ok(child) = Command::new(&py_bin)
                    .arg("-u")
                    .arg(self.base_dir.join("overlay_adapter.py"))
                    .current_dir(&self.base_dir)
                    .spawn()
                {
                    self.hud_overlay_child = Some(child);
                }
            }
        }
    }

    pub fn refresh_data(&mut self) {
        self.entries = self.db.get_all_entries();
        self.materials = self.db.get_all_materials();
        self.hud_families = self.db.build_hud_families(self.hud_cfg.hud_show_completed);
        self.recent_loot = self.db.get_recent_loot(60);
        self.last_db_refresh = Instant::now();

        if let Some(latest) = self.recent_loot.first() {
            if self.last_seen_loot_id > 0 && latest.id > self.last_seen_loot_id {
                self.toast_banner = Some((
                    format!("▲ +{} {} ({})", latest.amount, latest.name_en, latest.name_it),
                    Instant::now(),
                ));
            }
            self.last_seen_loot_id = latest.id;
        }
    }

    fn resolve_image_disk_path(&self, icon_name: &str) -> Option<PathBuf> {
        let trimmed = icon_name.trim();
        if trimmed.is_empty() {
            return None;
        }
        // 1. Direct relative path under base_dir (e.g. "/static/app_icon.png" or "/static/icons/foo.png")
        let rel = trimmed.trim_start_matches('/');
        let direct = self.base_dir.join(rel);
        if direct.exists() {
            return Some(direct);
        }
        // 2. Under static/icons/{slug}.png
        let slug = trimmed
            .trim_start_matches("/static/icons/")
            .trim_start_matches("static/icons/")
            .trim_end_matches(".png");
        let icon_file = self.db.icons_dir.join(format!("{}.png", slug));
        if icon_file.exists() {
            return Some(icon_file);
        }
        // 3. Character or weapon prefix fallback
        for prefix in ["char_", "weapon_"] {
            let p = self.db.icons_dir.join(format!("{}{}.png", prefix, slug.to_lowercase()));
            if p.exists() {
                return Some(p);
            }
        }
        None
    }

    fn load_icon_texture(&mut self, ctx: &egui::Context, icon_name: &str) -> Option<TextureHandle> {
        if icon_name.is_empty() {
            return None;
        }
        if let Some(tex) = self.textures.get(icon_name) {
            return Some(tex.clone());
        }

        let Some(path) = self.resolve_image_disk_path(icon_name) else {
            return None;
        };

        if let Ok(bytes) = std::fs::read(&path) {
            if let Ok(img) = image::load_from_memory(&bytes) {
                let rgba = img.to_rgba8();
                let size = [rgba.width() as usize, rgba.height() as usize];
                let pixels = rgba.as_flat_samples();
                let color_img = egui::ColorImage::from_rgba_unmultiplied(size, pixels.as_slice());
                let handle = ctx.load_texture(
                    format!("tex_{}", icon_name),
                    color_img,
                    egui::TextureOptions::LINEAR,
                );
                self.textures.insert(icon_name.to_string(), handle.clone());
                self.failed_textures.remove(icon_name);
                return Some(handle);
            }
        }
        None
    }

    fn request_icon_download_if_missing(&self, local_key: &str, ui_icon: &str) {
        if ui_icon.is_empty() {
            return;
        }
        let clean = local_key
            .trim_start_matches("/static/icons/")
            .trim_start_matches("static/icons/")
            .trim_end_matches(".png");
        let dest_path = self.db.icons_dir.join(format!("{}.png", clean));
        if dest_path.exists() {
            return;
        }
        if let Ok(mut guard) = self.downloading_icons.lock() {
            if !guard.insert(clean.to_string()) {
                return;
            }
        }
        let ui_icon_owned = ui_icon.to_string();
        let icons_dir = self.db.icons_dir.clone();
        let _ = std::fs::create_dir_all(&icons_dir);
        std::thread::spawn(move || {
            for url in [
                format!("https://gi.yatta.moe/assets/UI/{}.png", ui_icon_owned),
                format!("https://enka.network/ui/{}.png", ui_icon_owned),
            ] {
                if let Ok(resp) = ureq::get(&url).timeout(Duration::from_secs(6)).call() {
                    let mut buf = Vec::new();
                    if std::io::Read::read_to_end(&mut resp.into_reader(), &mut buf).is_ok() && buf.len() > 500 {
                        let _ = std::fs::write(&dest_path, &buf);
                        break;
                    }
                }
            }
        });
    }

    /// Disegna l'avatar ufficiale del PG/Arma oppure un elegante placeholder in stile Genshin Impact
    /// (medaglione celestiale con doppia cornice dorata, bussola stellare e monogramma tipografico).
    fn draw_styled_avatar(
        &mut self,
        ui: &mut egui::Ui,
        ctx: &egui::Context,
        icon_key: &str,
        fallback_name: &str,
        is_weapon: bool,
        size: f32,
    ) {
        let slug: String = fallback_name
            .to_lowercase()
            .chars()
            .map(|c| if c.is_alphanumeric() { c } else { '_' })
            .collect::<String>()
            .split('_')
            .filter(|s| !s.is_empty())
            .collect::<Vec<_>>()
            .join("_");

        let candidate_key = if !icon_key.trim().is_empty() {
            icon_key.to_string()
        } else {
            format!("{}_{}", if is_weapon { "wp" } else { "char" }, slug)
        };

        // Se l'immagine non è ancora su disco ma appartiene a un PG/Arma ufficiale del catalogo 7.2,
        // avvia il download automatico in background dalla CDN di Yatta/Enka!
        if self.resolve_image_disk_path(&candidate_key).is_none() && !fallback_name.trim().is_empty() {
            let list = if is_weapon {
                &self.db.official_weapons
            } else {
                &self.db.official_characters
            };
            if let Some(off) = list.iter().find(|e| {
                e.name_en.eq_ignore_ascii_case(fallback_name.trim())
                    || e.name_it.eq_ignore_ascii_case(fallback_name.trim())
            }) {
                self.request_icon_download_if_missing(&candidate_key, &off.ui_icon);
            }
        }

        let (rect, _) = ui.allocate_exact_size(Vec2::splat(size), Sense::hover());
        let rounding = Rounding::same((size * 0.22).clamp(6.0, 12.0));

        if let Some(tex) = self.load_icon_texture(ctx, &candidate_key) {
            ui.painter().rect(
                rect,
                rounding,
                Color32::from_rgb(28, 36, 54),
                Stroke::new(1.4, GOLD_ACCENT),
            );
            let inner = rect.shrink(2.0);
            ui.painter().image(
                tex.id(),
                inner,
                Rect::from_min_max(Pos2::ZERO, Pos2::new(1.0, 1.0)),
                Color32::WHITE,
            );
        } else {
            // Elegante Placeholder Medaglione Celestiale per PG / Armi Custom
            let bg_outer = if is_weapon {
                Color32::from_rgb(22, 32, 52)
            } else {
                Color32::from_rgb(28, 25, 44)
            };
            let accent = if is_weapon {
                Color32::from_rgb(112, 188, 255)
            } else {
                GOLD_ACCENT
            };
            let bright = if is_weapon {
                Color32::from_rgb(175, 222, 255)
            } else {
                GOLD_BRIGHT
            };

            ui.painter().rect(rect, rounding, bg_outer, Stroke::new(1.4, accent));

            let inner_rect = rect.shrink(3.5);
            ui.painter().rect_stroke(
                inner_rect,
                Rounding::same((size * 0.16).clamp(4.0, 9.0)),
                Stroke::new(0.8, Color32::from_rgba_premultiplied(accent.r(), accent.g(), accent.b(), 90)),
            );

            let c = rect.center();
            let rad = size * 0.34;
            // Halo ring + 4 cardinal diamond points
            ui.painter().circle_filled(
                c,
                rad,
                Color32::from_rgba_premultiplied(accent.r(), accent.g(), accent.b(), 28),
            );
            ui.painter().circle_stroke(c, rad, Stroke::new(1.0, accent));

            for angle_deg in [0.0_f32, 90.0, 180.0, 270.0] {
                let a = angle_deg.to_radians();
                let p = Pos2::new(c.x + rad * a.cos(), c.y + rad * a.sin());
                ui.painter().circle_filled(p, (size * 0.038).max(1.6), bright);
            }

            // Monogramma 1-2 lettere (es. "AN" per Anastasia, "AW" per Anastasia weapon)
            let words: Vec<&str> = fallback_name.split_whitespace().filter(|w| !w.is_empty()).collect();
            let monogram = if words.len() >= 2 {
                let c1 = words[0].chars().next().unwrap_or('G').to_uppercase();
                let c2 = words[1].chars().next().unwrap_or('T').to_uppercase();
                format!("{}{}", c1, c2)
            } else {
                fallback_name
                    .chars()
                    .filter(|ch| ch.is_alphanumeric())
                    .take(2)
                    .collect::<String>()
                    .to_uppercase()
            };
            let label_txt = if monogram.is_empty() {
                "✦".to_string()
            } else {
                monogram
            };

            let font_fam = if ctx.fonts(|f| f.families().contains(&FontFamily::Name("genshin_serif".into()))) {
                FontFamily::Name("genshin_serif".into())
            } else {
                FontFamily::Proportional
            };
            ui.painter().text(
                c,
                Align2::CENTER_CENTER,
                label_txt,
                FontId::new(size * 0.32, font_fam),
                bright,
            );
        }
    }

    fn draw_material_icon(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, mat_id: &str, rarity: i32, size: f32) {
        self.draw_material_icon_tinted(ui, ctx, mat_id, rarity, size, false);
    }

    fn draw_material_icon_tinted(&mut self, ui: &mut egui::Ui, ctx: &egui::Context, mat_id: &str, rarity: i32, size: f32, muted: bool) {
        let (rect, _) = ui.allocate_exact_size(Vec2::splat(size), Sense::hover());
        let base_col = rarity_color(rarity);
        let col = if muted {
            Color32::from_rgba_unmultiplied(base_col.r(), base_col.g(), base_col.b(), 95)
        } else {
            base_col
        };
        let bg = match rarity {
            5 => Color32::from_rgb(62, 46, 22),
            4 => Color32::from_rgb(46, 32, 66),
            3 => Color32::from_rgb(24, 44, 68),
            2 => Color32::from_rgb(22, 50, 38),
            _ => Color32::from_rgb(32, 38, 52),
        };
        let bg_fill = if muted {
            Color32::from_rgba_unmultiplied(bg.r(), bg.g(), bg.b(), 100)
        } else {
            bg
        };
        ui.painter().rect(
            rect,
            Rounding::same(6.0),
            bg_fill,
            Stroke::new(1.0, col),
        );

        if let Some(tex) = self.load_icon_texture(ctx, mat_id) {
            let inner = rect.shrink(1.5);
            let img_tint = if muted {
                Color32::from_rgba_unmultiplied(180, 185, 198, 105)
            } else {
                Color32::WHITE
            };
            ui.painter().image(
                tex.id(),
                inner,
                Rect::from_min_max(Pos2::ZERO, Pos2::new(1.0, 1.0)),
                img_tint,
            );
        } else {
            ui.painter().text(
                rect.center(),
                Align2::CENTER_CENTER,
                "✦",
                FontId::new(size * 0.45, FontFamily::Proportional),
                col,
            );
        }
    }

    fn render_top_bar(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        ui.horizontal(|ui| {
            ui.spacing_mut().item_spacing.x = 10.0;

            // Vero logo static/app_icon.png
            self.draw_styled_avatar(ui, ctx, "/static/app_icon.png", "G", false, 36.0);

            ui.vertical(|ui| {
                ui.spacing_mut().item_spacing.y = 1.0;
                ui.horizontal(|ui| {
                    let title_font = if ctx.fonts(|f| f.families().contains(&FontFamily::Name("genshin_serif".into()))) {
                        FontId::new(19.0, FontFamily::Name("genshin_serif".into()))
                    } else {
                        FontId::new(19.0, FontFamily::Proportional)
                    };
                    ui.label(RichText::new("GenshinTrack").font(title_font).strong().color(GOLD_BRIGHT));

                    egui::Frame::none()
                        .fill(GOLD_DARK_BG)
                        .stroke(Stroke::new(1.0, GOLD_ACCENT))
                        .rounding(5.0)
                        .inner_margin(Margin::symmetric(6.0, 2.0))
                        .show(ui, |ui| {
                            ui.label(RichText::new("v7.2 • Native Rust").size(11.0).strong().color(GOLD_BRIGHT));
                        });
                });
                ui.label(RichText::new("Real-Time OCR Farming Tracker & In-Game HUD Overlay").size(11.0).color(TEXT_MUTED));
            });

            ui.add_space(6.0);

            let ocr_running = std::net::TcpStream::connect_timeout(
                &"127.0.0.1:8000".parse().unwrap(),
                Duration::from_millis(15),
            )
            .is_ok();
            let is_focused = ctx.input(|i| i.viewport().focused.unwrap_or(false));
            let (badge_txt, badge_kind) = if !ocr_running {
                ("● DB Standalone", ButtonKind::GoldOutline)
            } else if !self.ocr_enabled {
                ("⏸ OCR in Pausa (Clic per attivare)", ButtonKind::Outline)
            } else if is_focused {
                ("⏸ OCR Auto-Pausa (Finestra Attiva)", ButtonKind::GoldOutline)
            } else {
                ("● OCR 35Hz Attivo", ButtonKind::EmeraldOutline)
            };
            if genshin_button(ui, badge_txt, badge_kind, Vec2::new(if is_focused || !self.ocr_enabled { 215.0 } else { 138.0 }, 27.0))
                .on_hover_text("Clicca per attivare/mettere in pausa manualmente l'OCR. Quando la finestra GenshinTrack è in primo piano, l'OCR va automaticamente in pausa per non leggere i nomi nella GUI.")
                .clicked()
            {
                self.ocr_enabled = !self.ocr_enabled;
                let en = self.ocr_enabled && !is_focused;
                std::thread::spawn(move || {
                    let _ = ureq::post(&format!("http://127.0.0.1:8000/api/capture/toggle?enabled={}", en))
                        .timeout(Duration::from_millis(400))
                        .call();
                });
            }

            if let Some((msg, ts)) = &self.toast_banner {
                if ts.elapsed() < Duration::from_secs(4) {
                    egui::Frame::none()
                        .fill(GOLD_DARK_BG)
                        .stroke(Stroke::new(1.2, GOLD_BRIGHT))
                        .rounding(8.0)
                        .inner_margin(Margin::symmetric(10.0, 4.0))
                        .show(ui, |ui| {
                            ui.label(RichText::new(msg).size(12.5).strong().color(GOLD_BRIGHT));
                        });
                }
            }

            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                ui.spacing_mut().item_spacing.x = 8.0;

                // Menu compatto "⚙ Strumenti ▾" per le azioni tecniche / di debug
                egui::Frame::none()
                    .fill(Color32::from_rgb(27, 35, 52))
                    .stroke(Stroke::new(1.0, Color32::from_rgb(68, 82, 114)))
                    .rounding(7.0)
                    .inner_margin(Margin::symmetric(10.0, 5.0))
                    .show(ui, |ui| {
                        ui.menu_button(
                            RichText::new("⚙ Strumenti ▾").size(12.8).strong().color(TEXT_MAIN),
                            |ui| {
                                ui.set_min_width(185.0);
                                ui.spacing_mut().item_spacing.y = 6.0;

                                if genshin_button(ui, "◎ Calibra Area Loot (ROI)", ButtonKind::Outline, Vec2::new(180.0, 28.0))
                                    .on_hover_text("Seleziona col mouse il rettangolo dei drop a schermo")
                                    .clicked()
                                {
                                    if let Some(py) = self.resolve_python_bin() {
                                        let _ = Command::new(py)
                                            .arg("-c")
                                            .arg("from capture_adapter import interactive_select_roi_and_save; interactive_select_roi_and_save()")
                                            .current_dir(&self.base_dir)
                                            .spawn();
                                    }
                                    ui.close_menu();
                                }

                                if genshin_button(ui, "↻ Aggiorna DB (Yatta API)", ButtonKind::Outline, Vec2::new(180.0, 28.0))
                                    .on_hover_text("Sincronizza Personaggi, Armi 5★ e Materiali con l'ultima patch")
                                    .clicked()
                                {
                                    let _ = std::thread::spawn(|| {
                                        let _ = ureq::post("http://127.0.0.1:8000/api/catalog/sync")
                                            .timeout(Duration::from_secs(12))
                                            .call();
                                    });
                                    self.status_message = Some(("↻ Sincronizzazione catalogo Yatta avviata in background...".to_string(), Instant::now()));
                                    ui.close_menu();
                                }

                                ui.separator();

                                if genshin_button(ui, "⚡ +1 Drop Test (Debug)", ButtonKind::GoldOutline, Vec2::new(180.0, 28.0))
                                    .on_hover_text("Simula la raccolta di +1 materiale per testare HUD e DB")
                                    .clicked()
                                {
                                    let test_mid = self
                                        .hud_families
                                        .first()
                                        .and_then(|f| f.tiers.first())
                                        .map(|t| t.material_id.clone())
                                        .unwrap_or_else(|| "chimeric_core".to_string());
                                    if let Some(ev) = self.db.record_loot(&test_mid, 1, "rust_gui_test") {
                                        self.toast_banner = Some((format!("▲ +1 {}", ev.name_en), Instant::now()));
                                        self.refresh_data();
                                        self.notify_ws_broadcast();
                                    }
                                    ui.close_menu();
                                }
                            },
                        );
                    });

                // Azioni principali di utilizzo quotidiano sempre in primo piano
                if genshin_button(ui, "✦ Scanner Zaino", ButtonKind::Outline, Vec2::new(124.0, 31.0)).clicked() {
                    self.scanner_modal_open = true;
                }

                if genshin_button(ui, "+ Nuova Arma 5★", ButtonKind::BluePrimary, Vec2::new(128.0, 31.0)).clicked() {
                    self.open_builder("weapon");
                }

                if genshin_button(ui, "+ Nuovo PG", ButtonKind::GoldPrimary, Vec2::new(105.0, 31.0)).clicked() {
                    self.open_builder("character");
                }
            });
        });
    }

    fn notify_ws_broadcast(&self) {
        let cfg = self.hud_cfg.clone();
        std::thread::spawn(move || {
            let _ = ureq::request("PATCH", "http://127.0.0.1:8000/api/hud/config")
                .timeout(Duration::from_millis(500))
                .send_json(serde_json::json!({
                    "mode": cfg.hud_mode,
                    "anchor": cfg.hud_anchor,
                    "autohide_sec": cfg.hud_autohide_sec,
                    "orientation": cfg.hud_orientation,
                    "grouping": cfg.hud_grouping,
                    "max_per_row": cfg.hud_max_per_row,
                    "scale": cfg.hud_scale,
                    "bg_opacity": cfg.hud_bg_opacity,
                    "offset_x": cfg.hud_offset_x,
                    "offset_y": cfg.hud_offset_y,
                    "show_names": cfg.hud_show_names,
                    "show_bars": cfg.hud_show_bars,
                    "show_alchemy": cfg.hud_show_alchemy,
                    "show_completed": cfg.hud_show_completed,
                }));
        });
    }

    fn render_hud_preview_bar(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        egui::Frame::none()
            .fill(CARD_INNER_BG)
            .stroke(Stroke::new(1.0, CARD_BORDER))
            .rounding(10.0)
            .inner_margin(Margin::symmetric(12.0, 8.0))
            .show(ui, |ui| {
                ui.set_width(ui.available_width());
                ui.with_layout(egui::Layout::left_to_right(egui::Align::Center), |ui| {
                    ui.spacing_mut().item_spacing.x = 10.0;
                    ui.label(
                        RichText::new("✦ RIEPILOGO UNIFICATO HUD:")
                            .size(11.5)
                            .strong()
                            .color(GOLD_ACCENT),
                    );

                    if self.hud_families.is_empty() {
                        ui.label(
                            RichText::new("✓ Tutti i materiali attivi hanno raggiunto il 100%!")
                                .size(12.5)
                                .strong()
                                .color(EMERALD_ALCHEMY),
                        );
                        return;
                    }

                    egui::ScrollArea::horizontal()
                        .id_salt("hud_preview_horiz_scroll")
                        .show(ui, |ui| {
                            ui.with_layout(egui::Layout::left_to_right(egui::Align::Center), |ui| {
                                ui.spacing_mut().item_spacing.x = 8.0;
                                for fam in self.hud_families.clone() {
                                    let border_col = if fam.craft_completes_family {
                                        EMERALD_ALCHEMY
                                    } else {
                                        Color32::from_rgb(56, 70, 100)
                                    };
                                    let highest_rar = fam.tiers.last().map(|t| t.rarity).unwrap_or(1);
                                    egui::Frame::none()
                                        .fill(Color32::from_rgb(22, 29, 44))
                                        .stroke(Stroke::new(1.2, border_col))
                                        .rounding(8.0)
                                        .inner_margin(Margin::symmetric(9.0, 5.0))
                                        .show(ui, |ui| {
                                            ui.with_layout(egui::Layout::left_to_right(egui::Align::Center), |ui| {
                                                ui.spacing_mut().item_spacing.x = 6.0;
                                                self.draw_material_icon(ui, ctx, &fam.icon_id, highest_rar, 26.0);
                                                for t in &fam.tiers {
                                                    let col = rarity_color(t.rarity);
                                                    ui.label(
                                                        RichText::new(format!("{}/{}", t.current_qty, t.target_qty))
                                                            .size(13.0)
                                                            .strong()
                                                            .color(col),
                                                    );
                                                    if t.craftable_add > 0 && self.hud_cfg.hud_show_alchemy {
                                                        if genshin_button(
                                                            ui,
                                                            &format!("⚗+{}", t.craftable_add),
                                                            ButtonKind::EmeraldOutline,
                                                            Vec2::new(46.0, 23.0),
                                                        )
                                                        .on_hover_text("Converti il surplus dei tier inferiori (3→1)")
                                                        .clicked()
                                                        {
                                                            self.db.craft_family_cascade(&t.material_id);
                                                            self.refresh_data();
                                                            self.notify_ws_broadcast();
                                                        }
                                                    }
                                                }
                                            });
                                        });
                                }
                            });
                        });
                });
            });
    }

    fn render_tracker_tab(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        ui.horizontal(|ui| {
            ui.label(RichText::new("Mostra:").size(12.5).color(TEXT_MUTED));
            for (ft, lbl) in [
                (FilterType::All, "✦ Tutti"),
                (FilterType::CharactersOnly, "✦ Solo Personaggi"),
                (FilterType::WeaponsOnly, "⚔ Solo Armi 5★"),
            ] {
                let kind = if self.filter_type == ft {
                    ButtonKind::GoldOutline
                } else {
                    ButtonKind::Subtle
                };
                if genshin_button(ui, lbl, kind, Vec2::new(110.0, 27.0)).clicked() {
                    self.filter_type = ft;
                }
            }

            if let Some((msg, ts)) = &self.status_message {
                if ts.elapsed() < Duration::from_secs(5) {
                    ui.separator();
                    ui.label(RichText::new(msg).color(EMERALD_ALCHEMY).strong());
                }
            }
        });

        ui.add_space(8.0);

        let filtered: Vec<TrackedEntry> = self
            .entries
            .iter()
            .filter(|e| match self.filter_type {
                FilterType::All => true,
                FilterType::CharactersOnly => e.entry_type != "weapon",
                FilterType::WeaponsOnly => e.entry_type == "weapon",
            })
            .cloned()
            .collect();

        egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
            // Renderizza le card a coppie (2 colonne per riga) sincronizzando l'altezza esterna tra le 2 card affiancate
            for pair in filtered.chunks(2) {
                let row_min_h = if pair.len() == 2 {
                    let h0 = self.card_heights.get(&pair[0].id).copied().unwrap_or(0.0);
                    let h1 = self.card_heights.get(&pair[1].id).copied().unwrap_or(0.0);
                    h0.max(h1)
                } else {
                    0.0
                };

                ui.columns(2, |cols| {
                    let h_left = self.render_entry_card(&mut cols[0], ctx, &pair[0], row_min_h);
                    self.card_heights.insert(pair[0].id, h_left);

                    if pair.len() > 1 {
                        let h_right = self.render_entry_card(&mut cols[1], ctx, &pair[1], row_min_h);
                        self.card_heights.insert(pair[1].id, h_right);
                    }
                });
                ui.add_space(12.0);
            }
        });
    }

    fn render_entry_card(
        &mut self,
        ui: &mut egui::Ui,
        ctx: &egui::Context,
        entry: &TrackedEntry,
        min_outer_height: f32,
    ) -> f32 {
        let border_col = if entry.active {
            GOLD_ACCENT
        } else {
            Color32::from_rgb(46, 56, 78)
        };
        let is_weapon = entry.entry_type == "weapon";
        let mut natural_content_h = 0.0_f32;

        egui::Frame::none()
            .fill(CARD_BG)
            .stroke(Stroke::new(1.3, border_col))
            .rounding(12.0)
            .inner_margin(Margin::same(14.0))
            .show(ui, |ui| {
                ui.set_width(ui.available_width());
                let top_y = ui.cursor().min.y;

                // 5. Header delle card ordinato e sicuro:
                // Sinistra: Avatar + Titolo/Badge + HUD: ON + Consuma Completati
                // Estrema Destra (right_to_left con spacing maggiorato): [✕] [⚡ Consuma Tutto] [✎ Modifica]
                ui.horizontal(|ui| {
                    self.draw_styled_avatar(ui, ctx, &entry.avatar_url, &entry.name, is_weapon, 52.0);
                    ui.add_space(4.0);

                    ui.vertical(|ui| {
                        ui.horizontal(|ui| {
                            ui.label(RichText::new(&entry.name).size(16.5).strong().color(GOLD_BRIGHT));

                            let badge_txt = if is_weapon {
                                if entry.is_custom { "⚔ Arma 5★ Custom" } else { "⚔ Arma 5★" }
                            } else if entry.is_custom {
                                "✦ PG Custom"
                            } else {
                                "✦ PG Ufficiale"
                            };
                            egui::Frame::none()
                                .fill(Color32::from_rgb(34, 43, 64))
                                .stroke(Stroke::new(1.0, CARD_BORDER))
                                .rounding(5.0)
                                .inner_margin(Margin::symmetric(6.0, 2.0))
                                .show(ui, |ui| {
                                    ui.label(RichText::new(badge_txt).size(11.0).color(GOLD_ACCENT));
                                });
                        });

                        ui.add_space(4.0);
                        ui.horizontal(|ui| {
                            ui.spacing_mut().item_spacing.x = 6.0;
                            let (hud_lbl, hud_kind) = if entry.active {
                                ("● HUD: ON", ButtonKind::EmeraldOutline)
                            } else {
                                ("● HUD: OFF", ButtonKind::Subtle)
                            };
                            if genshin_button(ui, hud_lbl, hud_kind, Vec2::new(86.0, 25.0)).clicked() {
                                self.db.toggle_entry_active(entry.id, !entry.active);
                                self.refresh_data();
                                self.notify_ws_broadcast();
                            }

                            if genshin_button(ui, "⚡ Consuma Completati", ButtonKind::GoldOutline, Vec2::new(148.0, 25.0))
                                .on_hover_text("Sottrae dall'inventario e rimuove i materiali completati al 100%")
                                .clicked()
                            {
                                self.db.consume_entry_materials(entry.id, true);
                                self.refresh_data();
                                self.notify_ws_broadcast();
                            }

                            // Azioni secondarie / distruttive spinte all'estrema destra con spacing sicuro
                            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                                ui.spacing_mut().item_spacing.x = 8.0;

                                if genshin_button(ui, "✕", ButtonKind::DangerOutline, Vec2::new(30.0, 25.0))
                                    .on_hover_text("Elimina intera scheda dal tracker")
                                    .clicked()
                                {
                                    self.db.delete_entry(entry.id);
                                    self.refresh_data();
                                    self.notify_ws_broadcast();
                                }

                                if genshin_button(ui, "⚡ Consuma Tutto", ButtonKind::Outline, Vec2::new(118.0, 25.0))
                                    .on_hover_text("Sottrae dall'inventario TUTTI i materiali richiesti da questa scheda")
                                    .clicked()
                                {
                                    self.db.consume_entry_materials(entry.id, false);
                                    self.refresh_data();
                                    self.notify_ws_broadcast();
                                }

                                if genshin_button(ui, "✎ Modifica", ButtonKind::Outline, Vec2::new(82.0, 25.0)).clicked() {
                                    self.open_builder_for_edit(entry);
                                }
                            });
                        });
                    });
                });

                ui.add_space(6.0);
                ui.separator();
                ui.add_space(4.0);

                // Goals list
                for g in &entry.goals {
                    let base_col = rarity_color(g.rarity);
                    let eff_qty = g.current_qty + g.craftable_add;
                    let pct = (eff_qty as f32 / g.target_qty.max(1) as f32).clamp(0.0, 1.0);
                    let is_done = g.current_qty >= g.target_qty;

                    // 2. Gerarchia visiva: materiali completati molto più tenui e desaturati;
                    // materiali incompleti vibranti e ad alto contrasto.
                    let row_bg = if is_done {
                        Color32::from_rgba_unmultiplied(14, 18, 28, 130)
                    } else {
                        CARD_INNER_BG
                    };
                    let row_border = if is_done {
                        Color32::from_rgba_unmultiplied(36, 54, 48, 95)
                    } else {
                        Color32::from_rgb(40, 52, 76)
                    };
                    let primary_name_col = if is_done {
                        Color32::from_rgba_unmultiplied(base_col.r(), base_col.g(), base_col.b(), 105)
                    } else {
                        base_col
                    };
                    let secondary_name_col = if is_done {
                        Color32::from_rgba_unmultiplied(115, 125, 140, 85)
                    } else {
                        Color32::from_rgb(132, 145, 166)
                    };

                    egui::Frame::none()
                        .fill(row_bg)
                        .stroke(Stroke::new(1.0, row_border))
                        .rounding(8.0)
                        .inner_margin(Margin::symmetric(10.0, 7.0))
                        .show(ui, |ui| {
                            ui.set_width(ui.available_width());
                            ui.horizontal(|ui| {
                                self.draw_material_icon(ui, ctx, &g.material_id, g.rarity, 32.0);
                                ui.add_space(4.0);

                                let right_col_w = ui.available_width();
                                ui.vertical(|ui| {
                                    ui.set_width(right_col_w);

                                    // 3. Allineamento verticale fisso a destra:
                                    // Usiamo Layout::right_to_left su una riga a larghezza fissa (`right_col_w`),
                                    // disegnando prima i controlli numerici ancorati al bordo destro e poi
                                    // il nome del materiale ancorato a sinistra nello spazio rimanente.
                                    ui.allocate_ui_with_layout(
                                        Vec2::new(right_col_w, 23.0),
                                        egui::Layout::right_to_left(egui::Align::Center),
                                        |ui| {
                                            ui.spacing_mut().item_spacing.x = 4.0;

                                            if genshin_button(ui, "⚡", ButtonKind::Outline, Vec2::new(26.0, 22.0))
                                                .on_hover_text("Consuma dall'inventario e rimuovi obiettivo")
                                                .clicked()
                                            {
                                                self.db.consume_goal(g.id);
                                                self.refresh_data();
                                                self.notify_ws_broadcast();
                                            }

                                            if genshin_button(ui, "+", ButtonKind::Subtle, Vec2::new(23.0, 22.0)).clicked() {
                                                self.db.set_inventory_qty(&g.material_id, g.current_qty + 1);
                                                self.refresh_data();
                                                self.notify_ws_broadcast();
                                            }

                                            // Target fisso monospace (es. "/ 168")
                                            ui.add_sized(
                                                [42.0, 22.0],
                                                egui::Label::new(
                                                    RichText::new(format!("/{:>3}", g.target_qty))
                                                        .size(12.5)
                                                        .monospace()
                                                        .strong()
                                                        .color(if is_done { secondary_name_col } else { TEXT_MUTED }),
                                                ),
                                            );

                                            let mut cur_val = g.current_qty;
                                            let drag_resp = ui.add_sized(
                                                [44.0, 22.0],
                                                egui::DragValue::new(&mut cur_val)
                                                    .range(0..=9999)
                                                    .speed(1.0),
                                            );
                                            if drag_resp.changed() && cur_val != g.current_qty {
                                                self.db.set_inventory_qty(&g.material_id, cur_val);
                                                self.refresh_data();
                                                self.notify_ws_broadcast();
                                            }

                                            if genshin_button(ui, "-", ButtonKind::Subtle, Vec2::new(23.0, 22.0)).clicked() {
                                                self.db.set_inventory_qty(&g.material_id, (g.current_qty - 1).max(0));
                                                self.refresh_data();
                                                self.notify_ws_broadcast();
                                            }

                                            if g.craftable_add > 0 && !is_done {
                                                if genshin_button(
                                                    ui,
                                                    &format!("⚗+{}", g.craftable_add),
                                                    ButtonKind::EmeraldOutline,
                                                    Vec2::new(48.0, 22.0),
                                                )
                                                .on_hover_text("Alchimia 3→1: converti il surplus dei tier inferiori")
                                                .clicked()
                                                {
                                                    self.db.craft_family_cascade(&g.material_id);
                                                    self.refresh_data();
                                                    self.notify_ws_broadcast();
                                                }
                                            }

                                            // 4. Pulizia nomi bilingue: occupa esattamente tutto lo spazio rimanente a sinistra
                                            let rem_w = ui.available_width().max(40.0);
                                            ui.allocate_ui_with_layout(
                                                Vec2::new(rem_w, 23.0),
                                                egui::Layout::left_to_right(egui::Align::Center),
                                                |ui| {
                                                    ui.set_max_width(rem_w);
                                                    ui.spacing_mut().item_spacing.x = 5.0;
                                                    let main_lbl = ui.add(
                                                        egui::Label::new(
                                                            RichText::new(&g.name_en)
                                                                .size(13.0)
                                                                .strong()
                                                                .color(primary_name_col),
                                                        )
                                                        .truncate(),
                                                    );
                                                    if !g.name_it.is_empty() && !g.name_it.eq_ignore_ascii_case(&g.name_en) {
                                                        ui.add(
                                                            egui::Label::new(
                                                                RichText::new(format!("· {}", g.name_it))
                                                                    .size(11.0)
                                                                    .color(secondary_name_col),
                                                            )
                                                            .truncate(),
                                                        )
                                                        .on_hover_text(format!("{} / {}", g.name_en, g.name_it));
                                                    }
                                                    if is_done {
                                                        main_lbl.on_hover_text(format!("✓ Completato: {} / {}", g.name_en, g.name_it));
                                                    } else {
                                                        main_lbl.on_hover_text(format!("{} / {}", g.name_en, g.name_it));
                                                    }
                                                },
                                            );
                                        },
                                    );

                                    ui.add_space(4.0);
                                    // Tutte le barre di progresso occupano esattamente `right_col_w`, quindi iniziano
                                    // e finiscono sulla stessa identica linea verticale dritta!
                                    let (bar_rect, _) = ui.allocate_exact_size(Vec2::new(right_col_w, 6.0), Sense::hover());
                                    let track_bg = if is_done {
                                        Color32::from_rgba_unmultiplied(10, 13, 20, 110)
                                    } else {
                                        Color32::from_rgb(10, 13, 20)
                                    };
                                    ui.painter().rect_filled(bar_rect, 3.0, track_bg);
                                    if pct > 0.0 {
                                        let mut fill_rect = bar_rect;
                                        fill_rect.set_width((bar_rect.width() * pct).max(4.0));
                                        let bar_col = if is_done {
                                            // Completato: verde smeraldo molto tenue e desaturato (basso rumore visivo)
                                            Color32::from_rgba_unmultiplied(54, 128, 102, 95)
                                        } else if eff_qty >= g.target_qty {
                                            // Completabile tramite Alchimia 3->1: verde smeraldo brillante
                                            EMERALD_ALCHEMY
                                        } else {
                                            // Incompleto: colore rarità vibrante ad alto contrasto
                                            base_col
                                        };
                                        ui.painter().rect_filled(fill_rect, 3.0, bar_col);
                                    }
                                });
                            });
                        });
                    ui.add_space(5.0);
                }

                // 1. Altezza uniforme delle card sulla stessa riga:
                // Misura l'altezza naturale di questa card e, se la card affiancata è più alta,
                // aggiunge lo spazio mancante dentro il Frame così i bordi inferiori combaciano al pixel.
                natural_content_h = (ui.cursor().min.y - top_y).max(0.0);
                if min_outer_height > natural_content_h + 1.0 {
                    ui.add_space(min_outer_height - natural_content_h);
                }
            });

        natural_content_h
    }

    fn render_inventory_tab(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        ui.horizontal_wrapped(|ui| {
            ui.label(RichText::new("⌕ Cerca:").color(TEXT_MUTED));
            ui.add(
                egui::TextEdit::singleline(&mut self.inv_search)
                    .hint_text("Nome Inglese o Italiano...")
                    .desired_width(210.0),
            );

            ui.checkbox(&mut self.inv_only_tracked, "★ Solo Tracciati / Posseduti");
            ui.separator();

            for (code, lbl) in [
                ("all", "Tutti"),
                ("gem", "Gemme"),
                ("local_specialty", "Specialità"),
                ("boss", "Boss"),
                ("mob_drop", "Mob/Elite"),
                ("weapon_material", "Dominio Armi"),
                ("talent", "Talenti"),
            ] {
                let kind = if self.inv_cat_filter == code {
                    ButtonKind::GoldOutline
                } else {
                    ButtonKind::Subtle
                };
                if genshin_button(ui, lbl, kind, Vec2::new(78.0, 26.0)).clicked() {
                    self.inv_cat_filter = code.to_string();
                }
            }

            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                // 4. Bilanciamento visivo: stile ghost/outline anziché giallo pieno
                if genshin_button(ui, "+ Aggiungi Materiale", ButtonKind::GoldOutline, Vec2::new(150.0, 27.0)).clicked() {
                    self.new_mat_modal.open = true;
                }
            });
        });

        ui.add_space(8.0);

        let tracked_ids: std::collections::HashSet<String> = self
            .entries
            .iter()
            .flat_map(|e| e.goals.iter().map(|g| g.material_id.clone()))
            .collect();

        let q = self.inv_search.trim().to_lowercase();
        let filtered: Vec<Material> = self
            .materials
            .iter()
            .filter(|m| {
                if self.inv_only_tracked && m.inventory_qty == 0 && !tracked_ids.contains(&m.id) {
                    return false;
                }
                if self.inv_cat_filter != "all" && m.category != self.inv_cat_filter {
                    return false;
                }
                if !q.is_empty()
                    && !m.name_en.to_lowercase().contains(&q)
                    && !m.name_it.to_lowercase().contains(&q)
                {
                    return false;
                }
                true
            })
            .cloned()
            .collect();

        egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
            ui.columns(3, |cols| {
                for (i, mat) in filtered.iter().enumerate() {
                    let col_ui = &mut cols[i % 3];
                    let base_col = rarity_color(mat.rarity);
                    let is_zero = mat.inventory_qty <= 0;

                    // 1. Gerarchia visiva per i materiali a zero (0):
                    // riduci opacità/contrasto dello sfondo, del bordo, del testo e dell'icona
                    let card_fill = if is_zero {
                        Color32::from_rgba_unmultiplied(15, 19, 30, 115)
                    } else {
                        CARD_BG
                    };
                    // 2. Indicatore visivo della rarità: bordo card tinto con il colore rarità + barra verticale a sinistra
                    let card_border = if is_zero {
                        Color32::from_rgba_unmultiplied(base_col.r(), base_col.g(), base_col.b(), 42)
                    } else {
                        Color32::from_rgba_unmultiplied(base_col.r(), base_col.g(), base_col.b(), 115)
                    };
                    let rarity_strip_col = if is_zero {
                        Color32::from_rgba_unmultiplied(base_col.r(), base_col.g(), base_col.b(), 75)
                    } else {
                        base_col
                    };
                    let name_en_col = if is_zero {
                        Color32::from_rgba_unmultiplied(base_col.r(), base_col.g(), base_col.b(), 105)
                    } else {
                        base_col
                    };
                    let name_it_col = if is_zero {
                        Color32::from_rgba_unmultiplied(116, 128, 148, 85)
                    } else {
                        TEXT_MUTED
                    };

                    let frame_resp = egui::Frame::none()
                        .fill(card_fill)
                        .stroke(Stroke::new(1.0, card_border))
                        .rounding(9.0)
                        .inner_margin(Margin {
                            left: 13.0,
                            right: 10.0,
                            top: 9.0,
                            bottom: 9.0,
                        })
                        .show(col_ui, |ui| {
                            let row_w = ui.available_width();
                            ui.set_width(row_w);
                            ui.horizontal(|ui| {
                                self.draw_material_icon_tinted(ui, ctx, &mat.id, mat.rarity, 40.0, is_zero);
                                ui.add_space(4.0);

                                // Usiamo Layout::right_to_left per ancorare i controlli numerici al bordo destro
                                // e lasciare al testo tutto lo spazio rimanente a sinistra
                                let rem_row_w = ui.available_width();
                                ui.allocate_ui_with_layout(
                                    Vec2::new(rem_row_w, 40.0),
                                    egui::Layout::right_to_left(egui::Align::Center),
                                    |ui| {
                                        ui.spacing_mut().item_spacing.x = 4.0;

                                        if genshin_button(
                                            ui,
                                            "+10",
                                            if is_zero { ButtonKind::Outline } else { ButtonKind::GoldOutline },
                                            Vec2::new(34.0, 24.0),
                                        )
                                        .on_hover_text("Aggiungi +10 all'inventario")
                                        .clicked()
                                        {
                                            self.db.set_inventory_qty(&mat.id, mat.inventory_qty + 10);
                                            self.refresh_data();
                                            self.notify_ws_broadcast();
                                        }

                                        if genshin_button(ui, "+", ButtonKind::Subtle, Vec2::new(24.0, 24.0))
                                            .on_hover_text("Aggiungi +1")
                                            .clicked()
                                        {
                                            self.db.set_inventory_qty(&mat.id, mat.inventory_qty + 1);
                                            self.refresh_data();
                                            self.notify_ws_broadcast();
                                        }

                                        // 3. Input diretto della quantità: DragValue stilizzato dentro un riquadro evidente
                                        // (clic per digitare da tastiera, trascinamento o rotellina del mouse per cambiare valore)
                                        let mut inv_val = mat.inventory_qty;
                                        let qty_box_bg = if is_zero {
                                            Color32::from_rgba_unmultiplied(12, 16, 26, 120)
                                        } else {
                                            Color32::from_rgb(13, 18, 30)
                                        };
                                        let qty_box_border = if is_zero {
                                            Color32::from_rgba_unmultiplied(52, 64, 90, 90)
                                        } else {
                                            Color32::from_rgba_unmultiplied(base_col.r(), base_col.g(), base_col.b(), 130)
                                        };
                                        egui::Frame::none()
                                            .fill(qty_box_bg)
                                            .stroke(Stroke::new(1.0, qty_box_border))
                                            .rounding(5.0)
                                            .inner_margin(Margin::symmetric(3.0, 1.0))
                                            .show(ui, |ui| {
                                                if is_zero {
                                                    ui.visuals_mut().override_text_color =
                                                        Some(Color32::from_rgba_unmultiplied(140, 152, 174, 125));
                                                } else {
                                                    ui.visuals_mut().override_text_color = Some(GOLD_BRIGHT);
                                                }
                                                let drag_resp = ui
                                                    .add_sized(
                                                        [48.0, 22.0],
                                                        egui::DragValue::new(&mut inv_val)
                                                            .range(0..=9999)
                                                            .speed(1.0),
                                                    )
                                                    .on_hover_text("Clicca per digitare la quantità esatta o trascina");
                                                if drag_resp.changed() && inv_val != mat.inventory_qty {
                                                    self.db.set_inventory_qty(&mat.id, inv_val);
                                                    self.refresh_data();
                                                    self.notify_ws_broadcast();
                                                }
                                            });

                                        if genshin_button(ui, "-", ButtonKind::Subtle, Vec2::new(24.0, 24.0))
                                            .on_hover_text("Sottrai -1")
                                            .clicked()
                                        {
                                            self.db.set_inventory_qty(&mat.id, (mat.inventory_qty - 1).max(0));
                                            self.refresh_data();
                                            self.notify_ws_broadcast();
                                        }

                                        let text_w = ui.available_width().max(40.0);
                                        ui.allocate_ui_with_layout(
                                            Vec2::new(text_w, 40.0),
                                            egui::Layout::top_down(egui::Align::Min),
                                            |ui| {
                                                ui.set_max_width(text_w);
                                                ui.add_space(2.0);
                                                ui.add(
                                                    egui::Label::new(
                                                        RichText::new(&mat.name_en)
                                                            .size(12.8)
                                                            .strong()
                                                            .color(name_en_col),
                                                    )
                                                    .truncate(),
                                                )
                                                .on_hover_text(format!("{} ({}★)", mat.name_en, mat.rarity));
                                                ui.add(
                                                    egui::Label::new(
                                                        RichText::new(&mat.name_it)
                                                            .size(11.2)
                                                            .color(name_it_col),
                                                    )
                                                    .truncate(),
                                                )
                                                .on_hover_text(format!("{} / {}", mat.name_en, mat.name_it));
                                            },
                                        );
                                    },
                                );
                            });
                        });

                    // 2. Barra verticale colorata sul bordo sinistro della card in base alla rarità (1★..5★)
                    let card_rect = frame_resp.response.rect;
                    let strip_rect = Rect::from_min_max(
                        Pos2::new(card_rect.left() + 1.5, card_rect.top() + 6.0),
                        Pos2::new(card_rect.left() + 5.0, card_rect.bottom() - 6.0),
                    );
                    col_ui.painter().rect_filled(strip_rect, 2.0, rarity_strip_col);

                    col_ui.add_space(6.0);
                }
            });
        });
    }

    fn parse_loot_timestamp(ts: &str) -> Option<chrono::DateTime<chrono::Local>> {
        if let Ok(dt) = chrono::DateTime::parse_from_rfc3339(ts) {
            return Some(dt.with_timezone(&chrono::Local));
        }
        None
    }

    fn format_loot_time(ts: &str) -> (String, String) {
        if let Some(local_dt) = Self::parse_loot_timestamp(ts) {
            let now = chrono::Local::now();
            let diff_secs = (now - local_dt).num_seconds().max(0);
            let rel = if diff_secs < 10 {
                "adesso".to_string()
            } else if diff_secs < 60 {
                format!("{}s fa", diff_secs)
            } else if diff_secs < 3600 {
                format!("{}m fa", diff_secs / 60)
            } else if diff_secs < 86400 {
                let h = diff_secs / 3600;
                let m = (diff_secs % 3600) / 60;
                if m > 0 {
                    format!("{}h {}m fa", h, m)
                } else {
                    format!("{}h fa", h)
                }
            } else {
                format!("{}g fa", diff_secs / 86400)
            };

            let clock = if local_dt.date_naive() == now.date_naive() {
                local_dt.format("%H:%M:%S").to_string()
            } else {
                local_dt.format("%d/%m %H:%M").to_string()
            };
            (rel, clock)
        } else {
            ("".to_string(), ts.chars().take(19).collect())
        }
    }

    fn render_history_tab(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        // Header della schermata con controlli di raggruppamento e toggle "Mostra log raw OCR"
        ui.horizontal(|ui| {
            ui.label(
                RichText::new(format!("≡ Storico Drop OCR ({} eventi recenti)", self.recent_loot.len()))
                    .size(15.5)
                    .strong()
                    .color(GOLD_BRIGHT),
            );

            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                ui.spacing_mut().item_spacing.x = 12.0;
                ui.checkbox(&mut self.history_show_raw_ocr, "Mostra log raw OCR")
                    .on_hover_text("Mostra/nascondi la stringa grezza letta dal motore OCR o dal popup dominio");
                ui.checkbox(&mut self.history_group_consecutive, "Raggruppa drop consecutivi")
                    .on_hover_text("Unisce i drop consecutivi dello stesso materiale raccolti a pochi secondi di distanza");
            });
        });
        ui.add_space(6.0);

        if self.recent_loot.is_empty() {
            egui::Frame::none()
                .fill(CARD_BG)
                .stroke(Stroke::new(1.0, CARD_BORDER))
                .rounding(9.0)
                .inner_margin(Margin::same(18.0))
                .show(ui, |ui| {
                    ui.label(
                        RichText::new("Nessun drop OCR registrato di recente. Raccogli materiali in gioco o usa '+1 Drop Test' nel menu Strumenti.")
                            .size(13.0)
                            .color(TEXT_MUTED),
                    );
                });
            return;
        }

        // 2. Raggruppamento drop consecutivi identici avvenuti entro 45 secondi
        struct GroupedLootRow {
            event_ids: Vec<i64>,
            latest_timestamp: String,
            material_id: String,
            name_en: String,
            name_it: String,
            rarity: i32,
            total_amount: i32,
            raw_samples: Vec<String>,
        }

        let mut rows: Vec<GroupedLootRow> = Vec::new();
        for ev in &self.recent_loot {
            let can_merge = if self.history_group_consecutive {
                if let Some(last) = rows.last() {
                    if last.material_id == ev.material_id {
                        match (
                            Self::parse_loot_timestamp(&last.latest_timestamp),
                            Self::parse_loot_timestamp(&ev.timestamp),
                        ) {
                            (Some(t1), Some(t2)) => (t1 - t2).num_seconds().abs() <= 45,
                            _ => true,
                        }
                    } else {
                        false
                    }
                } else {
                    false
                }
            } else {
                false
            };

            if can_merge {
                if let Some(last) = rows.last_mut() {
                    last.event_ids.push(ev.id);
                    last.total_amount += ev.amount;
                    if !ev.raw_ocr.is_empty() && last.raw_samples.len() < 3 {
                        last.raw_samples.push(ev.raw_ocr.clone());
                    }
                }
            } else {
                rows.push(GroupedLootRow {
                    event_ids: vec![ev.id],
                    latest_timestamp: ev.timestamp.clone(),
                    material_id: ev.material_id.clone(),
                    name_en: ev.name_en.clone(),
                    name_it: ev.name_it.clone(),
                    rarity: ev.rarity,
                    total_amount: ev.amount,
                    raw_samples: if ev.raw_ocr.is_empty() {
                        Vec::new()
                    } else {
                        vec![ev.raw_ocr.clone()]
                    },
                });
            }
        }

        egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
            for row in rows {
                let base_col = rarity_color(row.rarity);
                let is_multi_drop = row.event_ids.len() > 1;
                let (rel_time, clock_time) = Self::format_loot_time(&row.latest_timestamp);

                let frame_resp = egui::Frame::none()
                    .fill(CARD_BG)
                    .stroke(Stroke::new(
                        1.0,
                        Color32::from_rgba_unmultiplied(base_col.r(), base_col.g(), base_col.b(), 80),
                    ))
                    .rounding(8.0)
                    .inner_margin(Margin {
                        left: 13.0,
                        right: 10.0,
                        top: 7.0,
                        bottom: 7.0,
                    })
                    .show(ui, |ui| {
                        let full_w = ui.available_width();
                        ui.set_width(full_w);

                        // Usiamo Layout::right_to_left per ancorare a destra:
                        // [↺ Annulla] [orario + tempo relativo] [eventuale log raw OCR]
                        // e a sinistra: [+N pill badge] [icona] [nome bilingue] [badge xN raccolte]
                        ui.allocate_ui_with_layout(
                            Vec2::new(full_w, 30.0),
                            egui::Layout::right_to_left(egui::Align::Center),
                            |ui| {
                                ui.spacing_mut().item_spacing.x = 8.0;

                                // 3. Pulsante rapido di annullamento/storno su ogni riga
                                let undo_label = if is_multi_drop {
                                    format!("↺ Storna (-{})", row.total_amount)
                                } else {
                                    "↺ Storna".to_string()
                                };
                                let undo_w = if is_multi_drop { 96.0 } else { 76.0 };
                                if genshin_button(ui, &undo_label, ButtonKind::DangerOutline, Vec2::new(undo_w, 24.0))
                                    .on_hover_text(format!(
                                        "Rimuovi dallo storico e sottrai -{} '{}' dall'inventario SQLite (falso positivo OCR)",
                                        row.total_amount, row.name_en
                                    ))
                                    .clicked()
                                {
                                    let last_id = *row.event_ids.first().unwrap_or(&0);
                                    self.db.undo_loot_events(&row.event_ids);
                                    self.refresh_data();
                                    self.notify_ws_broadcast();
                                    self.status_message = Some((
                                        format!(
                                            "↺ Stornato drop #{}: -{} {} dall'inventario",
                                            last_id, row.total_amount, row.name_en
                                        ),
                                        Instant::now(),
                                    ));
                                }

                                // 2. Timestamp + Tempo relativo compatto ("2m fa", "15m fa")
                                egui::Frame::none()
                                    .fill(Color32::from_rgb(15, 20, 32))
                                    .stroke(Stroke::new(1.0, Color32::from_rgb(38, 49, 72)))
                                    .rounding(6.0)
                                    .inner_margin(Margin::symmetric(8.0, 3.0))
                                    .show(ui, |ui| {
                                        ui.spacing_mut().item_spacing.x = 6.0;
                                        ui.label(
                                            RichText::new(&clock_time)
                                                .size(11.0)
                                                .monospace()
                                                .color(Color32::from_rgb(118, 130, 152)),
                                        );
                                        if !rel_time.is_empty() {
                                            ui.label(
                                                RichText::new(format!("• {}", rel_time))
                                                    .size(11.5)
                                                    .strong()
                                                    .color(GOLD_ACCENT),
                                            );
                                        }
                                    })
                                    .response
                                    .on_hover_text(format!("Timestamp ISO: {}", row.latest_timestamp));

                                // 4. Gestione pulita dei dati tecnici (`raw: [...]`): visibile solo col toggle attivo
                                if self.history_show_raw_ocr && !row.raw_samples.is_empty() {
                                    let raw_preview = row.raw_samples.join(" | ");
                                    egui::Frame::none()
                                        .fill(Color32::from_rgba_unmultiplied(10, 13, 20, 160))
                                        .stroke(Stroke::new(1.0, Color32::from_rgb(32, 40, 58)))
                                        .rounding(5.0)
                                        .inner_margin(Margin::symmetric(7.0, 2.0))
                                        .show(ui, |ui| {
                                            ui.set_max_width(240.0);
                                            ui.add(
                                                egui::Label::new(
                                                    RichText::new(format!("raw: {}", raw_preview))
                                                        .size(10.2)
                                                        .monospace()
                                                        .color(Color32::from_rgb(102, 114, 136)),
                                                )
                                                .truncate(),
                                            )
                                            .on_hover_text(format!("Log OCR grezzo:\n{}", row.raw_samples.join("\n")));
                                        });
                                }

                                // Blocco sinistro: [+N badge] [icona] [nome bilingue] [eventuale badge xN raccolte]
                                let left_w = ui.available_width().max(120.0);
                                ui.allocate_ui_with_layout(
                                    Vec2::new(left_w, 30.0),
                                    egui::Layout::left_to_right(egui::Align::Center),
                                    |ui| {
                                        ui.set_max_width(left_w);
                                        ui.spacing_mut().item_spacing.x = 8.0;

                                        // 1. Badge colorato (pillola verde/oro stile HUD superiore) per la quantità droppata
                                        let is_big_drop = row.total_amount >= 4;
                                        let pill_bg = if is_big_drop {
                                            Color32::from_rgb(56, 44, 18)
                                        } else {
                                            Color32::from_rgb(16, 48, 36)
                                        };
                                        let pill_border = if is_big_drop {
                                            GOLD_ACCENT
                                        } else {
                                            EMERALD_ALCHEMY
                                        };
                                        let pill_fg = if is_big_drop {
                                            GOLD_BRIGHT
                                        } else {
                                            Color32::from_rgb(110, 242, 188)
                                        };

                                        let (pill_rect, _) = ui.allocate_exact_size(Vec2::new(44.0, 24.0), Sense::hover());
                                        ui.painter().rect(
                                            pill_rect,
                                            Rounding::same(6.0),
                                            pill_bg,
                                            Stroke::new(1.2, pill_border),
                                        );
                                        ui.painter().text(
                                            pill_rect.center(),
                                            Align2::CENTER_CENTER,
                                            format!("+{}", row.total_amount),
                                            FontId::new(13.2, FontFamily::Monospace),
                                            pill_fg,
                                        );

                                        self.draw_material_icon(ui, ctx, &row.material_id, row.rarity, 28.0);

                                        // Nome materiale primario + nome secondario attenuato
                                        ui.add(
                                            egui::Label::new(
                                                RichText::new(&row.name_en)
                                                    .size(13.2)
                                                    .strong()
                                                    .color(base_col),
                                            )
                                            .truncate(),
                                        )
                                        .on_hover_text(format!("{} / {}", row.name_en, row.name_it));

                                        if !row.name_it.is_empty() && !row.name_it.eq_ignore_ascii_case(&row.name_en) {
                                            ui.add(
                                                egui::Label::new(
                                                    RichText::new(format!("· {}", row.name_it))
                                                        .size(11.5)
                                                        .color(TEXT_MUTED),
                                                )
                                                .truncate(),
                                            );
                                        }

                                        // Indicatore discreto di raggruppamento se sono più drop consecutivi
                                        if is_multi_drop {
                                            egui::Frame::none()
                                                .fill(Color32::from_rgb(24, 34, 54))
                                                .stroke(Stroke::new(1.0, Color32::from_rgb(64, 92, 140)))
                                                .rounding(10.0)
                                                .inner_margin(Margin::symmetric(7.0, 2.0))
                                                .show(ui, |ui| {
                                                    ui.label(
                                                        RichText::new(format!("×{} raccolte consecutive", row.event_ids.len()))
                                                            .size(10.5)
                                                            .strong()
                                                            .color(Color32::from_rgb(155, 195, 255)),
                                                    );
                                                })
                                                .response
                                                .on_hover_text(format!(
                                                    "Raggruppati {} drop consecutivi ravvicinati (ID: {:?})",
                                                    row.event_ids.len(),
                                                    row.event_ids
                                                ));
                                        }
                                    },
                                );
                            },
                        );
                    });

                // Sottile barra verticale della rarità sul bordo sinistro della riga storico
                let card_rect = frame_resp.response.rect;
                let strip_rect = Rect::from_min_max(
                    Pos2::new(card_rect.left() + 1.5, card_rect.top() + 5.0),
                    Pos2::new(card_rect.left() + 4.5, card_rect.bottom() - 5.0),
                );
                ui.painter().rect_filled(strip_rect, 2.0, base_col);

                ui.add_space(5.0);
            }
        });
    }

    fn render_hud_settings_tab(&mut self, ui: &mut egui::Ui, ctx: &egui::Context) {
        ui.horizontal(|ui| {
            ui.vertical(|ui| {
                ui.label(
                    RichText::new("⚙ Personalizzazione Live In-Game HUD Overlay")
                        .size(16.0)
                        .strong()
                        .color(GOLD_BRIGHT),
                );
                ui.label(
                    RichText::new(
                        "Qualsiasi modifica viene salvata istantaneamente in roi_config.json e applicata in tempo reale all'HUD Overlay.",
                    )
                    .size(12.0)
                    .color(TEXT_MUTED),
                );
            });

            if let Some((msg, ts)) = &self.status_message {
                if ts.elapsed() < Duration::from_secs(4) {
                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        egui::Frame::none()
                            .fill(EMERALD_DARK_BG)
                            .stroke(Stroke::new(1.0, EMERALD_ALCHEMY))
                            .rounding(7.0)
                            .inner_margin(Margin::symmetric(10.0, 4.0))
                            .show(ui, |ui| {
                                ui.label(RichText::new(msg).size(12.0).strong().color(EMERALD_ALCHEMY));
                            });
                    });
                }
            }
        });
        ui.add_space(10.0);

        let mut changed = false;

        // Layout a 2 colonne affiancate:
        // Colonna SX: Controlli di configurazione + Griglia 3x3 ancoraggio + Ripristina Default
        // Colonna DX: Riquadro "Anteprima Live HUD" con schermo simulato 16:9 che reagisce in tempo reale
        ui.columns(2, |cols| {
            // ================= COLONNA SINISTRA: CONTROLLI =================
            let left_ui = &mut cols[0];
            egui::Frame::none()
                .fill(CARD_BG)
                .stroke(Stroke::new(1.0, CARD_BORDER))
                .rounding(10.0)
                .inner_margin(Margin::same(14.0))
                .show(left_ui, |ui| {
                    ui.set_width(ui.available_width());

                    // 1. Modalità Visibilità
                    ui.label(RichText::new("Modalità Visibilità Overlay").size(13.0).strong().color(GOLD_BRIGHT));
                    ui.add_space(4.0);
                    ui.horizontal_wrapped(|ui| {
                        ui.spacing_mut().item_spacing.x = 6.0;
                        for (code, lbl) in [
                            ("always", "● Sempre Visibile"),
                            ("autohide", "◷ Auto-Hide alla Raccolta"),
                            ("hidden", "✕ Nascosto"),
                        ] {
                            let kind = if self.hud_cfg.hud_mode == code {
                                ButtonKind::GoldOutline
                            } else {
                                ButtonKind::Subtle
                            };
                            if genshin_button(ui, lbl, kind, Vec2::new(152.0, 28.0)).clicked() {
                                self.hud_cfg.hud_mode = code.to_string();
                                changed = true;
                            }
                        }
                    });

                    ui.add_space(10.0);
                    ui.separator();
                    ui.add_space(8.0);

                    // 2. Selettore visivo 3x3 per Posizione / Ancoraggio + Slider Margini X/Y affiancati
                    ui.horizontal(|ui| {
                        // Blocco griglia 3x3 schermo
                        ui.vertical(|ui| {
                            ui.label(
                                RichText::new("Posizione / Ancoraggio (Schermo 3×3)")
                                    .size(13.0)
                                    .strong()
                                    .color(GOLD_BRIGHT),
                            );
                            ui.add_space(4.0);

                            egui::Frame::none()
                                .fill(Color32::from_rgb(13, 17, 27))
                                .stroke(Stroke::new(1.2, Color32::from_rgb(54, 68, 98)))
                                .rounding(8.0)
                                .inner_margin(Margin::same(8.0))
                                .show(ui, |ui| {
                                    let grid_cells: [[(&str, &str, &str); 3]; 3] = [
                                        [
                                            ("top-left", "↖ Alto SX", "Ancora in alto a sinistra"),
                                            ("top-center", "↑ Alto C.", "Ancora in alto al centro"),
                                            ("top-right", "↗ Alto DX", "Ancora in alto a destra"),
                                        ],
                                        [
                                            ("center-left", "← Lato SX", "Ancora a metà sul lato sinistro"),
                                            ("", "✦ Schermo", "Centro schermo (riservato al mirino di gioco)"),
                                            ("center-right", "→ Lato DX", "Ancora a metà sul lato destro"),
                                        ],
                                        [
                                            ("bottom-left", "↙ Basso SX", "Ancora in basso a sinistra"),
                                            ("bottom-center", "↓ Basso C.", "Ancora in basso al centro"),
                                            ("bottom-right", "↘ Basso DX", "Ancora in basso a destra"),
                                        ],
                                    ];

                                    ui.spacing_mut().item_spacing = Vec2::new(5.0, 5.0);
                                    for row in &grid_cells {
                                        ui.horizontal(|ui| {
                                            for &(code, label, tip) in row {
                                                if code.is_empty() {
                                                    // Cella centrale disabilitata (rappresenta il centro del monitor di gioco)
                                                    let (rect, resp) =
                                                        ui.allocate_exact_size(Vec2::new(78.0, 30.0), Sense::hover());
                                                    ui.painter().rect(
                                                        rect,
                                                        Rounding::same(5.0),
                                                        Color32::from_rgba_unmultiplied(20, 26, 38, 120),
                                                        Stroke::new(1.0, Color32::from_rgb(36, 44, 62)),
                                                    );
                                                    ui.painter().text(
                                                        rect.center(),
                                                        Align2::CENTER_CENTER,
                                                        label,
                                                        FontId::new(11.0, FontFamily::Proportional),
                                                        Color32::from_rgb(95, 108, 130),
                                                    );
                                                    resp.on_hover_text(tip);
                                                } else {
                                                    let active = self.hud_cfg.hud_anchor == code;
                                                    let kind = if active {
                                                        ButtonKind::GoldOutline
                                                    } else {
                                                        ButtonKind::Subtle
                                                    };
                                                    if genshin_button(ui, label, kind, Vec2::new(78.0, 30.0))
                                                        .on_hover_text(tip)
                                                        .clicked()
                                                    {
                                                        self.hud_cfg.hud_anchor = code.to_string();
                                                        changed = true;
                                                    }
                                                }
                                            }
                                        });
                                    }
                                });
                        });

                        ui.add_space(12.0);

                        // Blocco slider Margini e Dimensione/Opacità accanto alla griglia 3x3
                        ui.vertical(|ui| {
                            ui.label(
                                RichText::new("Offset & Stile Visivo")
                                    .size(13.0)
                                    .strong()
                                    .color(GOLD_BRIGHT),
                            );
                            ui.add_space(6.0);

                            ui.label(RichText::new("Margine Orizzontale X (px):").size(12.0).color(TEXT_MUTED));
                            changed |= ui
                                .add(egui::Slider::new(&mut self.hud_cfg.hud_offset_x, 0..=900).suffix(" px"))
                                .changed();

                            ui.add_space(4.0);
                            ui.label(RichText::new("Margine Verticale Y (px):").size(12.0).color(TEXT_MUTED));
                            changed |= ui
                                .add(egui::Slider::new(&mut self.hud_cfg.hud_offset_y, 0..=600).suffix(" px"))
                                .changed();

                            ui.add_space(4.0);
                            ui.label(RichText::new("Scala Dimensione HUD (%):").size(12.0).color(TEXT_MUTED));
                            changed |= ui
                                .add(egui::Slider::new(&mut self.hud_cfg.hud_scale, 65..=165).suffix("%"))
                                .changed();

                            ui.add_space(4.0);
                            ui.label(RichText::new("Opacità Sfondo (%):").size(12.0).color(TEXT_MUTED));
                            changed |= ui
                                .add(egui::Slider::new(&mut self.hud_cfg.hud_bg_opacity, 0..=100).suffix("%"))
                                .changed();
                        });
                    });

                    ui.add_space(10.0);
                    ui.separator();
                    ui.add_space(8.0);

                    // Opzioni Contenuto Pillole HUD
                    ui.label(
                        RichText::new("Elementi Mostrati nell'Overlay")
                            .size(13.0)
                            .strong()
                            .color(GOLD_BRIGHT),
                    );
                    ui.add_space(4.0);
                    ui.columns(2, |chk_cols| {
                        changed |= chk_cols[0]
                            .checkbox(
                                &mut self.hud_cfg.hud_show_alchemy,
                                "Mostra Bonus Alchimia 3→1 (⚗+N)",
                            )
                            .changed();
                        changed |= chk_cols[0]
                            .checkbox(&mut self.hud_cfg.hud_show_bars, "Mostra Barre di Progresso")
                            .changed();
                        changed |= chk_cols[1]
                            .checkbox(&mut self.hud_cfg.hud_show_names, "Mostra Nomi Materiali")
                            .changed();
                        changed |= chk_cols[1]
                            .checkbox(
                                &mut self.hud_cfg.hud_show_completed,
                                "Mostra anche Completati (100%)",
                            )
                            .changed();
                    });

                    ui.add_space(12.0);
                    ui.separator();
                    ui.add_space(8.0);

                    // 3. Pulsante "Ripristina Default" in fondo al pannello controlli
                    ui.horizontal(|ui| {
                        if genshin_button(
                            ui,
                            "↺ Ripristina Default",
                            ButtonKind::Outline,
                            Vec2::new(156.0, 29.0),
                        )
                        .on_hover_text(
                            "Riporta Posizione (Alto Centro), Margini X/Y (0, 12), Scala (110%), Opacità (82%) e Opzioni ai valori predefiniti",
                        )
                        .clicked()
                        {
                            let def = HudConfig::default();
                            self.hud_cfg.hud_mode = def.hud_mode;
                            self.hud_cfg.hud_anchor = def.hud_anchor;
                            self.hud_cfg.hud_offset_x = def.hud_offset_x;
                            self.hud_cfg.hud_offset_y = def.hud_offset_y;
                            self.hud_cfg.hud_scale = def.hud_scale;
                            self.hud_cfg.hud_bg_opacity = def.hud_bg_opacity;
                            self.hud_cfg.hud_show_alchemy = def.hud_show_alchemy;
                            self.hud_cfg.hud_show_bars = def.hud_show_bars;
                            self.hud_cfg.hud_show_names = def.hud_show_names;
                            self.hud_cfg.hud_show_completed = def.hud_show_completed;
                            changed = true;
                            self.status_message = Some((
                                "✓ Impostazioni HUD ripristinate ai valori predefiniti".to_string(),
                                Instant::now(),
                            ));
                        }

                        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                            ui.label(
                                RichText::new(format!(
                                    "Ancoraggio: {}  •  Offset: ({}px, {}px)  •  Scala: {}%",
                                    self.hud_cfg.hud_anchor,
                                    self.hud_cfg.hud_offset_x,
                                    self.hud_cfg.hud_offset_y,
                                    self.hud_cfg.hud_scale
                                ))
                                .size(11.2)
                                .color(TEXT_MUTED),
                            );
                        });
                    });
                });

            // ================= COLONNA DESTRA: ANTEPRIMA LIVE HUD =================
            let right_ui = &mut cols[1];
            egui::Frame::none()
                .fill(CARD_BG)
                .stroke(Stroke::new(1.0, CARD_BORDER))
                .rounding(10.0)
                .inner_margin(Margin::same(14.0))
                .show(right_ui, |ui| {
                    ui.set_width(ui.available_width());
                    ui.horizontal(|ui| {
                        ui.label(
                            RichText::new("▣ Anteprima Live HUD (Simulazione Schermo 16:9)")
                                .size(13.5)
                                .strong()
                                .color(GOLD_BRIGHT),
                        );
                        ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                            let mode_badge = match self.hud_cfg.hud_mode.as_str() {
                                "hidden" => ("✕ HUD Nascosto in gioco", Color32::from_rgb(235, 110, 110)),
                                "autohide" => ("◷ Auto-Hide (appare ai drop)", GOLD_BRIGHT),
                                _ => ("● Sempre Visibile in gioco", EMERALD_ALCHEMY),
                            };
                            ui.label(RichText::new(mode_badge.0).size(11.5).strong().color(mode_badge.1));
                        });
                    });
                    ui.add_space(6.0);

                    // Area schermo simulato 16:9
                    let avail_w = ui.available_width().max(260.0);
                    let screen_h = (avail_w * 9.0 / 16.0).clamp(220.0, 340.0);
                    let (screen_rect, _) = ui.allocate_exact_size(Vec2::new(avail_w, screen_h), Sense::hover());
                    let painter = ui.painter_at(screen_rect);

                    // Sfondo notturno/cielo di Teyvat simulato con cornice monitor
                    painter.rect(
                        screen_rect,
                        Rounding::same(10.0),
                        Color32::from_rgb(18, 26, 42),
                        Stroke::new(1.5, Color32::from_rgb(64, 80, 115)),
                    );

                    // Elementi simulati dell'interfaccia di Genshin Impact (minimappa in alto a SX, party a DX, barra HP in basso)
                    let map_center = Pos2::new(screen_rect.left() + 34.0, screen_rect.top() + 34.0);
                    painter.circle(
                        map_center,
                        22.0,
                        Color32::from_rgba_unmultiplied(32, 48, 72, 130),
                        Stroke::new(1.0, Color32::from_rgba_unmultiplied(120, 145, 185, 90)),
                    );
                    painter.text(
                        map_center,
                        Align2::CENTER_CENTER,
                        "MAP",
                        FontId::new(8.5, FontFamily::Proportional),
                        Color32::from_rgba_unmultiplied(150, 170, 205, 110),
                    );

                    // Barre HP / Party simulate per dare contesto spaziale agli offset X/Y
                    let hp_rect = Rect::from_center_size(
                        Pos2::new(screen_rect.center().x, screen_rect.bottom() - 16.0),
                        Vec2::new(96.0, 6.0),
                    );
                    painter.rect_filled(
                        hp_rect,
                        3.0,
                        Color32::from_rgba_unmultiplied(110, 210, 130, 85),
                    );

                    // Prepariamo fino a 3 famiglie reali (o di esempio se non ci sono obiettivi) per l'anteprima
                    let preview_fams: Vec<HudFamilyGroup> = if !self.hud_families.is_empty() {
                        self.hud_families.iter().take(3).cloned().collect()
                    } else {
                        vec![
                            HudFamilyGroup {
                                family_id: "demo_1".to_string(),
                                icon_id: "chimeric_core".to_string(),
                                name_en: "Chimeric Core".to_string(),
                                name_it: "Nucleo chimerico".to_string(),
                                tiers: vec![HudTierInfo {
                                    material_id: "chimeric_core".to_string(),
                                    name_en: "Chimeric Core".to_string(),
                                    name_it: "Nucleo chimerico".to_string(),
                                    rarity: 4,
                                    current_qty: 28,
                                    target_qty: 46,
                                    craftable_add: 0,
                                }],
                                all_tier_ids: vec!["chimeric_core".to_string()],
                                craft_completes_family: false,
                            },
                            HudFamilyGroup {
                                family_id: "demo_2".to_string(),
                                icon_id: "philosophies_of_charity".to_string(),
                                name_en: "Philosophies of Charity".to_string(),
                                name_it: "Filosofie della carità".to_string(),
                                tiers: vec![
                                    HudTierInfo {
                                        material_id: "guide_to_charity".to_string(),
                                        name_en: "Guide to Charity".to_string(),
                                        name_it: "Guida alla carità".to_string(),
                                        rarity: 3,
                                        current_qty: 63,
                                        target_qty: 63,
                                        craftable_add: 0,
                                    },
                                    HudTierInfo {
                                        material_id: "philosophies_of_charity".to_string(),
                                        name_en: "Philosophies of Charity".to_string(),
                                        name_it: "Filosofie della carità".to_string(),
                                        rarity: 4,
                                        current_qty: 82,
                                        target_qty: 114,
                                        craftable_add: 12,
                                    },
                                ],
                                all_tier_ids: vec![],
                                craft_completes_family: false,
                            },
                        ]
                    };

                    // Calcolo dimensioni scalate della barra HUD simulata dentro il monitor 16:9
                    let scale_factor = (self.hud_cfg.hud_scale as f32 / 100.0).clamp(0.65, 1.65) * 0.78;
                    let pill_h = (if self.hud_cfg.hud_show_bars { 36.0 } else { 29.0 }) * scale_factor;
                    let mut pill_widths: Vec<f32> = Vec::new();
                    for fam in &preview_fams {
                        let mut w = 32.0 * scale_factor; // icona + padding
                        for t in &fam.tiers {
                            w += 46.0 * scale_factor;
                            if t.craftable_add > 0 && self.hud_cfg.hud_show_alchemy {
                                w += 34.0 * scale_factor;
                            }
                        }
                        if self.hud_cfg.hud_show_names {
                            w += (fam.name_en.len().min(14) as f32 * 5.8 + 10.0) * scale_factor;
                        }
                        pill_widths.push(w);
                    }
                    let spacing_x = 6.0 * scale_factor;
                    let total_hud_w = (pill_widths.iter().sum::<f32>()
                        + spacing_x * (pill_widths.len().saturating_sub(1) as f32)
                        + 18.0 * scale_factor)
                        .min(screen_rect.width() - 16.0);
                    let total_hud_h = pill_h + 12.0 * scale_factor;

                    // Scala i margini X (0..900 -> 2560) e Y (0..600 -> 1440) alle proporzioni del box preview
                    let off_x = (self.hud_cfg.hud_offset_x as f32 / 2560.0) * screen_rect.width();
                    let off_y = (self.hud_cfg.hud_offset_y as f32 / 1440.0) * screen_rect.height();
                    let pad = 8.0;

                    let hud_min_x = match self.hud_cfg.hud_anchor.as_str() {
                        "top-left" | "bottom-left" | "center-left" => screen_rect.left() + pad + off_x,
                        "top-right" | "bottom-right" | "center-right" => {
                            screen_rect.right() - pad - total_hud_w - off_x
                        }
                        _ => screen_rect.center().x - total_hud_w * 0.5 + off_x,
                    }
                    .clamp(
                        screen_rect.left() + 4.0,
                        (screen_rect.right() - total_hud_w - 4.0).max(screen_rect.left() + 4.0),
                    );

                    let hud_min_y = match self.hud_cfg.hud_anchor.as_str() {
                        "bottom-left" | "bottom-center" | "bottom-right" => {
                            screen_rect.bottom() - pad - total_hud_h - off_y
                        }
                        "center-left" | "center-right" => {
                            screen_rect.center().y - total_hud_h * 0.5 + off_y
                        }
                        _ => screen_rect.top() + pad + off_y,
                    }
                    .clamp(
                        screen_rect.top() + 4.0,
                        (screen_rect.bottom() - total_hud_h - 4.0).max(screen_rect.top() + 4.0),
                    );

                    let hud_rect = Rect::from_min_size(Pos2::new(hud_min_x, hud_min_y), Vec2::new(total_hud_w, total_hud_h));

                    // Opacità sfondo configurata dall'utente (0..100%)
                    let is_hidden_mode = self.hud_cfg.hud_mode == "hidden";
                    let bg_alpha = ((self.hud_cfg.hud_bg_opacity.clamp(0, 100) as f32 / 100.0) * 240.0) as u8;
                    let container_fill = if is_hidden_mode {
                        Color32::from_rgba_unmultiplied(12, 16, 26, bg_alpha / 3)
                    } else {
                        Color32::from_rgba_unmultiplied(11, 15, 24, bg_alpha)
                    };
                    let container_border = if is_hidden_mode {
                        Color32::from_rgba_unmultiplied(210, 90, 90, 110)
                    } else {
                        Color32::from_rgba_unmultiplied(211, 179, 115, 170)
                    };

                    painter.rect(
                        hud_rect,
                        Rounding::same(8.0 * scale_factor),
                        container_fill,
                        Stroke::new(1.2, container_border),
                    );

                    // Disegna le pillole interne dell'HUD dentro hud_rect
                    let mut cur_x = hud_rect.left() + 9.0 * scale_factor;
                    let cy = hud_rect.center().y;
                    let content_alpha: u8 = if is_hidden_mode { 95 } else { 255 };

                    for (idx, fam) in preview_fams.iter().enumerate() {
                        let pw = pill_widths[idx];
                        if cur_x + pw > hud_rect.right() - 4.0 {
                            break;
                        }
                        let pill_rect = Rect::from_min_size(
                            Pos2::new(cur_x, cy - pill_h * 0.5),
                            Vec2::new(pw, pill_h),
                        );
                        let pill_alpha = ((bg_alpha as u16 * 9) / 10).min(230) as u8;
                        painter.rect(
                            pill_rect,
                            Rounding::same(6.0 * scale_factor),
                            Color32::from_rgba_unmultiplied(22, 29, 44, if is_hidden_mode { pill_alpha / 2 } else { pill_alpha }),
                            Stroke::new(
                                1.0,
                                Color32::from_rgba_unmultiplied(64, 82, 118, content_alpha),
                            ),
                        );

                        // Icona materiale nella pillola preview
                        let icon_sz = (20.0 * scale_factor).clamp(12.0, 32.0);
                        let icon_rect = Rect::from_min_size(
                            Pos2::new(pill_rect.left() + 5.0 * scale_factor, pill_rect.center().y - icon_sz * 0.5),
                            Vec2::splat(icon_sz),
                        );
                        let highest_rar = fam.tiers.last().map(|t| t.rarity).unwrap_or(4);
                        let rar_col = rarity_color(highest_rar);
                        painter.rect(
                            icon_rect,
                            Rounding::same(4.0 * scale_factor),
                            Color32::from_rgba_unmultiplied(36, 44, 64, content_alpha),
                            Stroke::new(0.9, Color32::from_rgba_unmultiplied(rar_col.r(), rar_col.g(), rar_col.b(), content_alpha)),
                        );
                        if let Some(tex) = self.load_icon_texture(ctx, &fam.icon_id) {
                            painter.image(
                                tex.id(),
                                icon_rect.shrink(1.0),
                                Rect::from_min_max(Pos2::ZERO, Pos2::new(1.0, 1.0)),
                                Color32::from_rgba_unmultiplied(255, 255, 255, content_alpha),
                            );
                        } else {
                            painter.text(
                                icon_rect.center(),
                                Align2::CENTER_CENTER,
                                "✦",
                                FontId::new(10.0 * scale_factor, FontFamily::Proportional),
                                Color32::from_rgba_unmultiplied(rar_col.r(), rar_col.g(), rar_col.b(), content_alpha),
                            );
                        }

                        let mut tx = icon_rect.right() + 5.0 * scale_factor;
                        let text_y = if self.hud_cfg.hud_show_bars {
                            pill_rect.center().y - 3.5 * scale_factor
                        } else {
                            pill_rect.center().y
                        };

                        if self.hud_cfg.hud_show_names {
                            let short_name: String = fam.name_en.chars().take(12).collect();
                            let galley = painter.layout_no_wrap(
                                short_name,
                                FontId::new((10.5 * scale_factor).max(8.0), FontFamily::Proportional),
                                Color32::from_rgba_unmultiplied(220, 226, 238, content_alpha),
                            );
                            let gw = galley.size().x;
                            painter.galley(Pos2::new(tx, text_y - galley.size().y * 0.5), galley, Color32::WHITE);
                            tx += gw + 5.0 * scale_factor;
                        }

                        for t in &fam.tiers {
                            let tc = rarity_color(t.rarity);
                            let galley = painter.layout_no_wrap(
                                format!("{}/{}", t.current_qty, t.target_qty),
                                FontId::new((11.5 * scale_factor).max(8.5), FontFamily::Monospace),
                                Color32::from_rgba_unmultiplied(tc.r(), tc.g(), tc.b(), content_alpha),
                            );
                            let gw = galley.size().x;
                            painter.galley(Pos2::new(tx, text_y - galley.size().y * 0.5), galley, Color32::WHITE);
                            tx += gw + 4.0 * scale_factor;

                            if t.craftable_add > 0 && self.hud_cfg.hud_show_alchemy {
                                let badge_galley = painter.layout_no_wrap(
                                    format!("+{}", t.craftable_add),
                                    FontId::new((10.0 * scale_factor).max(7.5), FontFamily::Monospace),
                                    Color32::from_rgba_unmultiplied(68, 224, 168, content_alpha),
                                );
                                let bw = badge_galley.size().x;
                                painter.galley(
                                    Pos2::new(tx, text_y - badge_galley.size().y * 0.5),
                                    badge_galley,
                                    Color32::WHITE,
                                );
                                tx += bw + 4.0 * scale_factor;
                            }
                        }

                        // Barra di progresso interna alla pillola se `hud_show_bars == true`
                        if self.hud_cfg.hud_show_bars {
                            if let Some(last_t) = fam.tiers.last() {
                                let pct = ((last_t.current_qty + last_t.craftable_add) as f32
                                    / last_t.target_qty.max(1) as f32)
                                    .clamp(0.0, 1.0);
                                let bar_rect = Rect::from_min_max(
                                    Pos2::new(icon_rect.right() + 5.0 * scale_factor, pill_rect.bottom() - 6.0 * scale_factor),
                                    Pos2::new(pill_rect.right() - 6.0 * scale_factor, pill_rect.bottom() - 2.5 * scale_factor),
                                );
                                painter.rect_filled(
                                    bar_rect,
                                    2.0,
                                    Color32::from_rgba_unmultiplied(10, 14, 22, content_alpha),
                                );
                                let mut fill_r = bar_rect;
                                fill_r.set_width((bar_rect.width() * pct).max(3.0));
                                painter.rect_filled(
                                    fill_r,
                                    2.0,
                                    Color32::from_rgba_unmultiplied(rar_col.r(), rar_col.g(), rar_col.b(), content_alpha),
                                );
                            }
                        }

                        cur_x += pw + spacing_x;
                    }

                    ui.add_space(6.0);
                    ui.label(
                        RichText::new(
                            "💡 L'anteprima mostra in scala reale la posizione sul monitor 16:9, la trasparenza dello sfondo e gli elementi attivi.",
                        )
                        .size(11.2)
                        .color(TEXT_MUTED),
                    );
                });
        });

        if changed {
            self.hud_cfg.save_to(&self.db.config_path);
            self.refresh_data();
            self.notify_ws_broadcast();
        }
    }

    fn open_builder(&mut self, entry_type: &str) {
        self.builder = BuilderModalState {
            open: true,
            entry_type: entry_type.to_string(),
            is_custom: false,
            picker_tab: "official".to_string(),
            ..Default::default()
        };
    }

    fn open_builder_for_edit(&mut self, entry: &TrackedEntry) {
        let mut fam_ids: Vec<String> = Vec::new();
        for g in &entry.goals {
            if let Some(fm) = self.db.family_lookup.get(&g.material_id) {
                if !fam_ids.contains(&fm.family_id) {
                    fam_ids.push(fm.family_id.clone());
                }
            }
        }
        self.builder = BuilderModalState {
            open: true,
            entry_type: entry.entry_type.clone(),
            is_custom: entry.is_custom,
            picker_tab: "families".to_string(),
            name: entry.name.clone(),
            avatar_url: entry.avatar_url.clone(),
            selected_family_ids: fam_ids,
            selected_goals: entry
                .goals
                .iter()
                .map(|g| (g.material_id.clone(), g.current_qty, g.target_qty))
                .collect(),
            ..Default::default()
        };
    }

    fn recalculate_builder_scaling(&mut self) {
        let inv_map: HashMap<String, i32> = self
            .materials
            .iter()
            .map(|m| (m.id.clone(), m.inventory_qty))
            .collect();

        let is_wep = self.builder.entry_type == "weapon";
        let (spec_req, boss_req, char_mob_req, char_gem_req) =
            compute_char_stage_range(self.builder.from_stage, self.builder.to_stage);
        let (b1, m1, w1, c1) = compute_single_talent_cost(self.builder.cur_t_na, self.builder.tgt_t_na);
        let (b2, m2, w2, c2) = compute_single_talent_cost(self.builder.cur_t_e, self.builder.tgt_t_e);
        let (b3, m3, w3, c3) = compute_single_talent_cost(self.builder.cur_t_q, self.builder.tgt_t_q);
        let tot_books = [b1[0] + b2[0] + b3[0], b1[1] + b2[1] + b3[1], b1[2] + b2[2] + b3[2]];
        let tot_mob = [
            char_mob_req[0] + m1[0] + m2[0] + m3[0],
            char_mob_req[1] + m1[1] + m2[1] + m3[1],
            char_mob_req[2] + m1[2] + m2[2] + m3[2],
        ];
        let tot_weekly = w1 + w2 + w3;
        let tot_crown = c1 + c2 + c3;

        let (wep_dom, wep_eli, wep_com) =
            compute_weapon5_stage_range(self.builder.from_stage, self.builder.to_stage);

        let mut new_goals: Vec<(String, i32, i32)> = Vec::new();
        let mut mob_fam_count = 0usize;

        for fam_id in &self.builder.selected_family_ids {
            let Some(fm) = self
                .db
                .family_lookup
                .values()
                .find(|f| &f.family_id == fam_id)
                .cloned()
            else {
                continue;
            };

            let targets: Vec<i32> = match fm.category.as_str() {
                "local_specialty" => vec![spec_req],
                "boss" => {
                    if fm.rarity == 5 {
                        vec![tot_weekly]
                    } else {
                        vec![boss_req]
                    }
                }
                "mob_drop" => {
                    mob_fam_count += 1;
                    if is_wep {
                        if mob_fam_count == 1 {
                            wep_eli.to_vec()
                        } else {
                            wep_com.to_vec()
                        }
                    } else {
                        tot_mob.to_vec()
                    }
                }
                "talent" => tot_books.to_vec(),
                "weapon_material" => wep_dom.to_vec(),
                "gem" => char_gem_req.to_vec(),
                _ => vec![1],
            };

            for (idx, tid) in fm.all_tier_ids.iter().enumerate() {
                let tgt = *targets.get(idx).unwrap_or(&0);
                if tgt <= 0 {
                    continue;
                }
                let cur = *inv_map.get(tid).unwrap_or(&0);
                if let Some(ex) = new_goals.iter_mut().find(|g| &g.0 == tid) {
                    ex.2 = tgt;
                } else {
                    new_goals.push((tid.clone(), cur, tgt));
                }
            }
        }

        if !is_wep && tot_crown > 0 {
            let crown_id = "crown_of_insight".to_string();
            let cur = *inv_map.get(&crown_id).unwrap_or(&0);
            if let Some(ex) = new_goals.iter_mut().find(|g| g.0 == crown_id) {
                ex.2 = tot_crown;
            } else {
                new_goals.push((crown_id, cur, tot_crown));
            }
        }

        self.builder.selected_goals = new_goals;
    }

    fn toggle_family_in_builder(&mut self, fam: &FamilyMeta) {
        if let Some(pos) = self
            .builder
            .selected_family_ids
            .iter()
            .position(|x| x == &fam.family_id)
        {
            self.builder.selected_family_ids.remove(pos);
        } else {
            self.builder.selected_family_ids.push(fam.family_id.clone());
        }
        self.recalculate_builder_scaling();
    }

    fn select_official_template(&mut self, query_name: &str, entry_type: &str) {
        self.builder.name = query_name.to_string();
        self.builder.is_custom = false;
        let endpoint = if entry_type == "weapon" {
            format!("http://127.0.0.1:8000/api/official-weapons/{}", query_name)
        } else {
            format!("http://127.0.0.1:8000/api/official-characters/{}", query_name)
        };
        if let Ok(resp) = ureq::get(&endpoint).timeout(Duration::from_secs(6)).call() {
            if let Ok(val) = resp.into_json::<serde_json::Value>() {
                if let Some(av) = val.get("avatar_url").and_then(|x| x.as_str()) {
                    self.builder.avatar_url = av.to_string();
                }
                if let Some(goals) = val.get("goals").and_then(|x| x.as_array()) {
                    self.builder.selected_family_ids.clear();
                    self.builder.selected_goals.clear();
                    for g in goals {
                        if let Some(mid) = g.get("material_id").and_then(|x| x.as_str()) {
                            let cur = g.get("current_qty").and_then(|x| x.as_i64()).unwrap_or(0) as i32;
                            let tgt = g.get("target_qty").and_then(|x| x.as_i64()).unwrap_or(1) as i32;
                            self.builder.selected_goals.push((mid.to_string(), cur, tgt));
                            if let Some(fm) = self.db.family_lookup.get(mid) {
                                if !self.builder.selected_family_ids.contains(&fm.family_id) {
                                    self.builder.selected_family_ids.push(fm.family_id.clone());
                                }
                            }
                        }
                    }
                    self.recalculate_builder_scaling();
                }
            }
        }
    }

    fn render_builder_modal(&mut self, ctx: &egui::Context) {
        if !self.builder.open {
            return;
        }
        let mut open = self.builder.open;
        let is_wep = self.builder.entry_type == "weapon";
        egui::Window::new(format!(
            "✦ Visual Builder — {}",
            if is_wep {
                "Arma 5★ (Ufficiale v7.2 / Custom)"
            } else {
                "Personaggio (Ufficiale v7.2 / Custom)"
            }
        ))
        .open(&mut open)
        .default_size([1100.0, 680.0])
        .resizable(true)
        .show(ctx, |ui| {
            // Top Mode Tabs inside Builder: Official 7.2 Picker vs Custom Family Picker
            ui.horizontal(|ui| {
                let off_lbl = if is_wep {
                    format!("✦ Scegli Arma 5★ Ufficiale ({})", self.db.official_weapons.len())
                } else {
                    format!("✦ Scegli PG Ufficiale 7.2 ({})", self.db.official_characters.len())
                };
                let k1 = if self.builder.picker_tab == "official" {
                    ButtonKind::GoldOutline
                } else {
                    ButtonKind::Subtle
                };
                if genshin_button(ui, &off_lbl, k1, Vec2::new(220.0, 28.0)).clicked() {
                    self.builder.picker_tab = "official".to_string();
                }

                let k2 = if self.builder.picker_tab == "families" {
                    ButtonKind::GoldOutline
                } else {
                    ButtonKind::Subtle
                };
                if genshin_button(ui, "✦ Scegli Famiglie Materiali (Custom / Manuale)", k2, Vec2::new(280.0, 28.0)).clicked() {
                    self.builder.picker_tab = "families".to_string();
                    self.builder.is_custom = true;
                }
            });
            ui.separator();

            ui.columns(2, |cols| {
                let left = &mut cols[0];
                if self.builder.picker_tab == "official" {
                    left.horizontal(|ui| {
                        ui.label("⌕ Cerca:");
                        ui.add(
                            egui::TextEdit::singleline(&mut self.builder.search_official)
                                .hint_text("Nome PG o Arma (EN / IT)...")
                                .desired_width(260.0),
                        );
                    });
                    left.add_space(4.0);

                    let oq = self.builder.search_official.trim().to_lowercase();
                    let list: Vec<db::OfficialEntry> = if is_wep {
                        self.db.official_weapons.clone()
                    } else {
                        self.db.official_characters.clone()
                    }
                    .into_iter()
                    .filter(|e| {
                        oq.is_empty()
                            || e.name_en.to_lowercase().contains(&oq)
                            || e.name_it.to_lowercase().contains(&oq)
                    })
                    .collect();

                    let mut clicked_official: Option<String> = None;
                    egui::ScrollArea::vertical()
                        .id_salt("builder_official_scroll")
                        .max_height(520.0)
                        .show(left, |ui| {
                            ui.columns(2, |ocols| {
                                for (i, entry) in list.iter().enumerate() {
                                    let oui = &mut ocols[i % 2];
                                    let is_cur = self.builder.name.eq_ignore_ascii_case(&entry.name_en);
                                    let slug = entry
                                        .name_en
                                        .to_lowercase()
                                        .chars()
                                        .map(|c| if c.is_alphanumeric() { c } else { '_' })
                                        .collect::<String>();
                                    let icon_key = format!(
                                        "{}_{}",
                                        if is_wep { "wp" } else { "char" },
                                        slug
                                    );
                                    egui::Frame::none()
                                        .fill(if is_cur { GOLD_DARK_BG } else { CARD_BG })
                                        .stroke(Stroke::new(1.0, if is_cur { GOLD_BRIGHT } else { CARD_BORDER }))
                                        .rounding(8.0)
                                        .inner_margin(Margin::same(7.0))
                                        .show(oui, |ui| {
                                            ui.horizontal(|ui| {
                                                self.draw_styled_avatar(ui, ctx, &icon_key, &entry.name_en, is_wep, 36.0);
                                                ui.vertical(|ui| {
                                                    ui.label(
                                                        RichText::new(&entry.name_en)
                                                            .size(12.2)
                                                            .strong()
                                                            .color(rarity_color(entry.rarity)),
                                                    );
                                                    if genshin_button(ui, "Seleziona", ButtonKind::Outline, Vec2::new(72.0, 22.0)).clicked() {
                                                        clicked_official = Some(entry.name_en.clone());
                                                    }
                                                });
                                            });
                                        });
                                    oui.add_space(4.0);
                                }
                            });
                        });

                    if let Some(qname) = clicked_official {
                        let et = self.builder.entry_type.clone();
                        self.select_official_template(&qname, &et);
                    }
                } else {
                    left.label(
                        RichText::new("✦ Clicca una Famiglia di Materiali (1 click = tutte le rarità scalate):")
                            .strong()
                            .color(GOLD_BRIGHT),
                    );
                    left.horizontal_wrapped(|ui| {
                        ui.add(
                            egui::TextEdit::singleline(&mut self.builder.search_family)
                                .hint_text("Cerca famiglia (EN/IT)...")
                                .desired_width(165.0),
                        );
                        for (code, lbl) in [
                            ("all", "Tutti"),
                            ("gem", "Gemme"),
                            ("local_specialty", "Specialità"),
                            ("boss", "Boss"),
                            ("mob_drop", "Mob"),
                            ("talent", "Talenti"),
                            ("weapon_material", "Armi"),
                        ] {
                            let kind = if self.builder.cat_filter == code {
                                ButtonKind::GoldOutline
                            } else {
                                ButtonKind::Subtle
                            };
                            if genshin_button(ui, lbl, kind, Vec2::new(62.0, 24.0)).clicked() {
                                self.builder.cat_filter = code.to_string();
                            }
                        }
                    });
                    left.add_space(4.0);

                    let mut fams: Vec<FamilyMeta> = Vec::new();
                    let mut seen: std::collections::HashSet<String> = std::collections::HashSet::new();
                    for m in &self.materials {
                        if let Some(fm) = self.db.family_lookup.get(&m.id) {
                            if seen.insert(fm.family_id.clone()) {
                                fams.push(fm.clone());
                            }
                        }
                    }

                    let fq = self.builder.search_family.trim().to_lowercase();
                    fams.retain(|f| {
                        if self.builder.cat_filter != "all" && f.category != self.builder.cat_filter {
                            return false;
                        }
                        if !fq.is_empty()
                            && !f.rep_name_en.to_lowercase().contains(&fq)
                            && !f.rep_name_it.to_lowercase().contains(&fq)
                        {
                            return false;
                        }
                        true
                    });

                    egui::ScrollArea::vertical()
                        .id_salt("builder_fam_scroll")
                        .max_height(500.0)
                        .show(left, |ui| {
                            for fam in fams {
                                let is_sel = self.builder.selected_family_ids.contains(&fam.family_id);
                                let bg = if is_sel { EMERALD_DARK_BG } else { CARD_BG };
                                let border = if is_sel { EMERALD_ALCHEMY } else { CARD_BORDER };

                                egui::Frame::none()
                                    .fill(bg)
                                    .stroke(Stroke::new(1.0, border))
                                    .rounding(8.0)
                                    .inner_margin(Margin::symmetric(8.0, 5.0))
                                    .show(ui, |ui| {
                                        ui.horizontal(|ui| {
                                            self.draw_material_icon(ui, ctx, &fam.rep_id, fam.rarity, 32.0);
                                            ui.vertical(|ui| {
                                                ui.label(RichText::new(&fam.rep_name_en).size(12.5).strong());
                                                ui.label(
                                                    RichText::new(format!("{} ({} rarità)", fam.rep_name_it, fam.all_tier_ids.len()))
                                                        .size(11.0)
                                                        .color(TEXT_MUTED),
                                                );
                                            });
                                            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                                                let btn_lbl = if is_sel { "✓ Rimuovi" } else { "+ Aggiungi" };
                                                let btn_k = if is_sel {
                                                    ButtonKind::EmeraldOutline
                                                } else {
                                                    ButtonKind::Outline
                                                };
                                                if genshin_button(ui, btn_lbl, btn_k, Vec2::new(78.0, 24.0)).clicked() {
                                                    self.toggle_family_in_builder(&fam);
                                                }
                                            });
                                        });
                                    });
                                ui.add_space(4.0);
                            }
                        });
                }

                // RIGHT COLUMN: Scaling Calculator (From Level/Talents -> To Target) & Selected Goals
                let right = &mut cols[1];
                right.horizontal(|ui| {
                    let av_url = self.builder.avatar_url.clone();
                    let av_name = self.builder.name.clone();
                    self.draw_styled_avatar(ui, ctx, &av_url, &av_name, is_wep, 46.0);
                    ui.vertical(|ui| {
                        ui.label(RichText::new("Nome Personaggio / Arma 5★:").size(12.0).color(TEXT_MUTED));
                        ui.add(
                            egui::TextEdit::singleline(&mut self.builder.name)
                                .hint_text("Es. Anastasia, Mitya, Arma Custom...")
                                .desired_width(280.0),
                        );
                    });
                });

                right.add_space(6.0);

                // Level & Talent Scaling Panel
                let mut scale_changed = false;
                let stage_labels = [
                    "Liv. 1/20 (0 Asc)",
                    "Liv. 20+/40 (Asc 1)",
                    "Liv. 40+/50 (Asc 2)",
                    "Liv. 50+/60 (Asc 3)",
                    "Liv. 60+/70 (Asc 4)",
                    "Liv. 70+/80 (Asc 5)",
                    "Liv. 80+/90 (Asc 6 Max)",
                ];

                egui::Frame::none()
                    .fill(CARD_INNER_BG)
                    .stroke(Stroke::new(1.0, CARD_BORDER))
                    .rounding(8.0)
                    .inner_margin(Margin::same(10.0))
                    .show(right, |ui| {
                        ui.label(RichText::new("◈ Calcolatore Automatico Livello & Talenti (Da Attuale → A Obiettivo)").size(12.2).strong().color(GOLD_BRIGHT));
                        ui.horizontal(|ui| {
                            ui.label("Da Livello:");
                            egui::ComboBox::from_id_salt("from_stage_cb")
                                .selected_text(stage_labels[self.builder.from_stage])
                                .show_ui(ui, |ui| {
                                    for (idx, lbl) in stage_labels.iter().enumerate() {
                                        if ui.selectable_value(&mut self.builder.from_stage, idx, *lbl).clicked() {
                                            if self.builder.to_stage < self.builder.from_stage {
                                                self.builder.to_stage = self.builder.from_stage;
                                            }
                                            scale_changed = true;
                                        }
                                    }
                                });

                            ui.label("→ A Obiettivo:");
                            egui::ComboBox::from_id_salt("to_stage_cb")
                                .selected_text(stage_labels[self.builder.to_stage])
                                .show_ui(ui, |ui| {
                                    for (idx, lbl) in stage_labels.iter().enumerate() {
                                        if ui.selectable_value(&mut self.builder.to_stage, idx, *lbl).clicked() {
                                            scale_changed = true;
                                        }
                                    }
                                });
                        });

                        if !is_wep {
                            ui.add_space(4.0);
                            ui.horizontal(|ui| {
                                ui.label("Talenti Attuali (NA/E/Q):");
                                scale_changed |= ui.add(egui::DragValue::new(&mut self.builder.cur_t_na).range(1..=10).prefix("NA: ")).changed();
                                scale_changed |= ui.add(egui::DragValue::new(&mut self.builder.cur_t_e).range(1..=10).prefix("E: ")).changed();
                                scale_changed |= ui.add(egui::DragValue::new(&mut self.builder.cur_t_q).range(1..=10).prefix("Q: ")).changed();
                                ui.label("→ Target:");
                                scale_changed |= ui.add(egui::DragValue::new(&mut self.builder.tgt_t_na).range(1..=10).prefix("NA: ")).changed();
                                scale_changed |= ui.add(egui::DragValue::new(&mut self.builder.tgt_t_e).range(1..=10).prefix("E: ")).changed();
                                scale_changed |= ui.add(egui::DragValue::new(&mut self.builder.tgt_t_q).range(1..=10).prefix("Q: ")).changed();
                            });

                            ui.horizontal_wrapped(|ui| {
                                ui.label(RichText::new("Preset Rapidi Talenti:").size(11.0).color(TEXT_MUTED));
                                for (lbl, na, e, q) in [
                                    ("1-1-1 (No Talenti)", 1, 1, 1),
                                    ("1-8-8", 1, 8, 8),
                                    ("6-8-8", 6, 8, 8),
                                    ("8-8-8", 8, 8, 8),
                                    ("9-9-9", 9, 9, 9),
                                    ("10-10-10 (Max)", 10, 10, 10),
                                ] {
                                    if genshin_button(ui, lbl, ButtonKind::Subtle, Vec2::new(72.0, 22.0)).clicked() {
                                        self.builder.tgt_t_na = na;
                                        self.builder.tgt_t_e = e;
                                        self.builder.tgt_t_q = q;
                                        scale_changed = true;
                                    }
                                }
                            });
                        }
                    });

                if scale_changed {
                    self.recalculate_builder_scaling();
                }

                right.add_space(6.0);
                let mat_map: HashMap<String, Material> = self.materials.iter().map(|m| (m.id.clone(), m.clone())).collect();

                egui::ScrollArea::vertical().id_salt("builder_goals_scroll").max_height(290.0).show(right, |ui| {
                    let mut to_remove: Option<usize> = None;
                    let goals_len = self.builder.selected_goals.len();
                    for idx in 0..goals_len {
                        let (mid, mut cur_q, mut tgt_q) = self.builder.selected_goals[idx].clone();
                        let m_name = mat_map.get(&mid).map(|m| format!("{} / {}", m.name_en, m.name_it)).unwrap_or_else(|| mid.clone());
                        let rar = mat_map.get(&mid).map(|x| x.rarity).unwrap_or(1);

                        egui::Frame::none()
                            .fill(CARD_BG)
                            .stroke(Stroke::new(1.0, CARD_BORDER))
                            .rounding(8.0)
                            .inner_margin(Margin::symmetric(8.0, 5.0))
                            .show(ui, |ui| {
                                ui.horizontal(|ui| {
                                    self.draw_material_icon(ui, ctx, &mid, rar, 28.0);
                                    ui.add_space(2.0);
                                    ui.label(RichText::new(m_name).size(12.2).strong().color(rarity_color(rar)));
                                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                                        if genshin_button(ui, "✕", ButtonKind::DangerOutline, Vec2::new(24.0, 22.0)).clicked() {
                                            to_remove = Some(idx);
                                        }
                                        if ui.add(egui::DragValue::new(&mut tgt_q).range(1..=999).prefix("Target: ")).changed() {
                                            self.builder.selected_goals[idx].2 = tgt_q;
                                        }
                                        if ui.add(egui::DragValue::new(&mut cur_q).range(0..=9999).prefix("Attuali: ")).changed() {
                                            self.builder.selected_goals[idx].1 = cur_q;
                                        }
                                    });
                                });
                            });
                        ui.add_space(3.0);
                    }
                    if let Some(r_idx) = to_remove {
                        self.builder.selected_goals.remove(r_idx);
                    }
                });

                right.add_space(8.0);
                right.horizontal(|ui| {
                    if genshin_button(ui, "✓ Salva nel Database", ButtonKind::GoldPrimary, Vec2::new(175.0, 32.0)).clicked() {
                        if self.builder.name.trim().is_empty() {
                            self.status_message = Some(("⚠ Inserisci un nome per il Personaggio / Arma prima di salvare!".to_string(), Instant::now()));
                        } else if self.builder.selected_goals.is_empty() {
                            self.status_message = Some(("⚠ Seleziona almeno un materiale prima di salvare!".to_string(), Instant::now()));
                        } else {
                            self.db.save_entry(
                                self.builder.name.trim(),
                                &self.builder.entry_type,
                                self.builder.is_custom,
                                true,
                                &self.builder.avatar_url,
                                &self.builder.selected_goals,
                            );
                            self.builder.open = false;
                            self.refresh_data();
                            self.notify_ws_broadcast();
                            self.status_message = Some((format!("✓ Salvato '{}' nel database!", self.builder.name.trim()), Instant::now()));
                        }
                    }
                });
            });
        });
        if !open {
            self.builder.open = false;
        }
    }

    fn render_new_material_modal(&mut self, ctx: &egui::Context) {
        if !self.new_mat_modal.open {
            return;
        }
        let mut open = self.new_mat_modal.open;
        egui::Window::new("✦ Aggiungi Nuovo Materiale Bilingue (EN + IT)")
            .open(&mut open)
            .default_size([440.0, 280.0])
            .resizable(false)
            .show(ctx, |ui| {
                ui.label("Il nuovo materiale verrà immediatamente aggiunto al database SQLite e riconosciuto dall'OCR bilingue:");
                ui.add_space(6.0);
                ui.horizontal(|ui| {
                    ui.label("Nome Inglese (EN):");
                    ui.add(egui::TextEdit::singleline(&mut self.new_mat_modal.name_en).desired_width(220.0));
                });
                ui.horizontal(|ui| {
                    ui.label("Nome Italiano (IT):");
                    ui.add(egui::TextEdit::singleline(&mut self.new_mat_modal.name_it).desired_width(220.0));
                });
                ui.horizontal(|ui| {
                    ui.label("Categoria:");
                    for (code, lbl) in [
                        ("gem", "Gemme"),
                        ("local_specialty", "Specialità"),
                        ("boss", "Boss"),
                        ("mob_drop", "Mob"),
                        ("talent", "Talenti"),
                        ("weapon_material", "Armi"),
                    ] {
                        let k = if self.new_mat_modal.category == code {
                            ButtonKind::GoldOutline
                        } else {
                            ButtonKind::Subtle
                        };
                        if genshin_button(ui, lbl, k, Vec2::new(66.0, 24.0)).clicked() {
                            self.new_mat_modal.category = code.to_string();
                        }
                    }
                });
                ui.horizontal(|ui| {
                    ui.label("Rarità (1★..5★):");
                    ui.add(egui::Slider::new(&mut self.new_mat_modal.rarity, 1..=5));
                    ui.separator();
                    ui.label("Quantità Iniziale:");
                    ui.add(egui::DragValue::new(&mut self.new_mat_modal.initial_qty).range(0..=9999));
                });
                ui.add_space(8.0);
                if genshin_button(ui, "✓ Salva Materiale", ButtonKind::GoldPrimary, Vec2::new(160.0, 30.0)).clicked() {
                    if let Some(slug) = self.db.add_custom_material(
                        &self.new_mat_modal.name_en,
                        &self.new_mat_modal.name_it,
                        &self.new_mat_modal.category,
                        self.new_mat_modal.rarity,
                        self.new_mat_modal.initial_qty,
                    ) {
                        self.status_message = Some((format!("✓ Aggiunto materiale '{}' al catalogo!", slug), Instant::now()));
                        self.new_mat_modal.open = false;
                        self.refresh_data();
                    }
                }
            });
        self.new_mat_modal.open = open;
    }

    fn render_scanner_modal(&mut self, ctx: &egui::Context) {
        if !self.scanner_modal_open {
            return;
        }
        let mut open = self.scanner_modal_open;
        egui::Window::new("✦ Scanner Automatico Zaino (B) & Allineamento Inventario")
            .open(&mut open)
            .default_size([620.0, 460.0])
            .resizable(false)
            .show(ctx, |ui| {
                ui.label(
                    RichText::new("Tutte e 4 le modalità di allineamento automatico dell'inventario di Genshin Impact:")
                        .color(TEXT_MUTED),
                );
                ui.add_space(6.0);

                // 1. Auto-Click + Manual Click Listener
                egui::Frame::none()
                    .fill(CARD_BG)
                    .stroke(Stroke::new(1.0, CARD_BORDER))
                    .rounding(8.0)
                    .inner_margin(Margin::same(10.0))
                    .show(ui, |ui| {
                        ui.horizontal(|ui| {
                            ui.label(RichText::new("★ 1. Auto-Click Zaino & Ascolto Click Manuali").strong().color(GOLD_BRIGHT));
                            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                                let live_lbl = if self.bag_live_mode {
                                    "⏹ Ferma Ascolto Click"
                                } else {
                                    "▶ Ascolto Click Manuali"
                                };
                                let live_k = if self.bag_live_mode {
                                    ButtonKind::EmeraldOutline
                                } else {
                                    ButtonKind::Outline
                                };
                                if genshin_button(ui, live_lbl, live_k, Vec2::new(165.0, 26.0)).clicked() {
                                    self.bag_live_mode = !self.bag_live_mode;
                                    let en = self.bag_live_mode;
                                    let _ = std::thread::spawn(move || {
                                        let _ = ureq::post(&format!("http://127.0.0.1:8000/api/inventory/live-scan?enabled={}", en)).call();
                                    });
                                }
                            });
                        });

                        ui.add_space(4.0);
                        ui.horizontal(|ui| {
                            ui.label("Pagine da scorrere:");
                            for p in [1, 2, 4, 8] {
                                let k = if self.bag_pages == p { ButtonKind::GoldOutline } else { ButtonKind::Subtle };
                                if genshin_button(ui, &format!("{} Pag.", p), k, Vec2::new(56.0, 24.0)).clicked() {
                                    self.bag_pages = p;
                                }
                            }
                            ui.separator();
                            if genshin_button(ui, "★ Avvia Auto-Click Zaino (dopo 2.5s)", ButtonKind::GoldPrimary, Vec2::new(230.0, 28.0)).clicked() {
                                let pages = self.bag_pages;
                                let _ = std::thread::spawn(move || {
                                    let _ = ureq::post("http://127.0.0.1:8000/api/inventory/auto-click-scan")
                                        .send_json(serde_json::json!({
                                            "delay_sec": 2.5,
                                            "scope": "tracked",
                                            "max_pages": pages
                                        }));
                                });
                                self.status_message = Some(("★ Auto-Click Zaino avviato! Passa alla finestra di Genshin Impact...".to_string(), Instant::now()));
                            }
                        });
                    });

                ui.add_space(6.0);

                // 2. 1-Click Grid Snapshot
                egui::Frame::none()
                    .fill(CARD_BG)
                    .stroke(Stroke::new(1.0, CARD_BORDER))
                    .rounding(8.0)
                    .inner_margin(Margin::same(10.0))
                    .show(ui, |ui| {
                        ui.label(RichText::new("◈ 2. Scansione Istantanea Pagina Griglia (1-Click Multi-Card)").strong().color(GOLD_BRIGHT));
                        ui.horizontal(|ui| {
                            if genshin_button(ui, "⚡ Scansiona Schermata Zaino & Applica (dopo 2s)", ButtonKind::GoldOutline, Vec2::new(310.0, 28.0)).clicked() {
                                let _ = std::thread::spawn(|| {
                                    let _ = ureq::post("http://127.0.0.1:8000/api/inventory/scan-grid")
                                        .send_json(serde_json::json!({
                                            "delay_sec": 2.0,
                                            "scope": "tracked",
                                            "auto_apply": true
                                        }));
                                });
                                self.status_message = Some(("◈ Scansione Griglia tra 2 secondi! Passa allo Zaino (B)...".to_string(), Instant::now()));
                            }
                        });
                    });

                ui.add_space(6.0);

                // 3. UID Showcase Import & GOOD JSON Backup
                egui::Frame::none()
                    .fill(CARD_BG)
                    .stroke(Stroke::new(1.0, CARD_BORDER))
                    .rounding(8.0)
                    .inner_margin(Margin::same(10.0))
                    .show(ui, |ui| {
                        ui.label(RichText::new("◆ 3. Importa Vetrina da UID (Enka.Network) & Backup JSON (GOOD)").strong().color(GOLD_BRIGHT));
                        ui.horizontal(|ui| {
                            ui.label("UID Genshin:");
                            ui.add(egui::TextEdit::singleline(&mut self.uid_input).desired_width(130.0));
                            if genshin_button(ui, "⌕ Importa Vetrina da UID", ButtonKind::Outline, Vec2::new(175.0, 27.0)).clicked() {
                                let uid = self.uid_input.trim().to_string();
                                let _ = std::thread::spawn(move || {
                                    let _ = ureq::post(&format!("http://127.0.0.1:8000/api/inventory/sync-uid/{}", uid)).call();
                                });
                                self.status_message = Some((format!("⌕ Sincronizzazione Vetrina UID {} avviata...", self.uid_input), Instant::now()));
                            }

                            if genshin_button(ui, "↗ Esporta JSON Backup", ButtonKind::Subtle, Vec2::new(155.0, 27.0)).clicked() {
                                let out_file = self.base_dir.join("genshintrack_inventory_backup.json");
                                let inv_map: HashMap<String, i32> = self
                                    .materials
                                    .iter()
                                    .filter(|m| m.inventory_qty > 0)
                                    .map(|m| (m.id.clone(), m.inventory_qty))
                                    .collect();
                                let payload = serde_json::json!({
                                    "format": "GOOD",
                                    "version": 2,
                                    "source": "GenshinTrack-Rust",
                                    "inventory": inv_map
                                });
                                if let Ok(txt) = serde_json::to_string_pretty(&payload) {
                                    let _ = std::fs::write(&out_file, txt);
                                    self.status_message = Some((format!("↗ Backup salvato in {}", out_file.display()), Instant::now()));
                                }
                            }
                        });
                    });
            });
        self.scanner_modal_open = open;
    }
}

impl Drop for GenshinTrackRustApp {
    fn drop(&mut self) {
        if let Some(mut c) = self.ocr_daemon_child.take() {
            let _ = c.kill();
        }
        if let Some(mut c) = self.hud_overlay_child.take() {
            let _ = c.kill();
        }
    }
}

impl eframe::App for GenshinTrackRustApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        // Auto-pausa OCR quando la finestra della GUI Rust è in primo piano (focused):
        // evita che lo scanner catturi i nomi dei materiali mostrati nella dashboard o nello storico!
        let is_focused = ctx.input(|i| i.viewport().focused.unwrap_or(false));
        if self.last_window_focused != Some(is_focused) {
            self.last_window_focused = Some(is_focused);
            let should_enable = self.ocr_enabled && !is_focused;
            std::thread::spawn(move || {
                let _ = ureq::post(&format!(
                    "http://127.0.0.1:8000/api/capture/toggle?enabled={}",
                    should_enable
                ))
                .timeout(Duration::from_millis(400))
                .call();
            });
        }

        if self.last_db_refresh.elapsed() >= Duration::from_millis(400) {
            self.refresh_data();
        }
        ctx.request_repaint_after(Duration::from_millis(400));

        egui::TopBottomPanel::top("top_header_panel")
            .frame(
                egui::Frame::none()
                    .fill(PANEL_BG)
                    .stroke(Stroke::new(1.0, CARD_BORDER))
                    .inner_margin(Margin::symmetric(16.0, 10.0)),
            )
            .show(ctx, |ui| {
                self.render_top_bar(ui, ctx);
                ui.add_space(8.0);
                self.render_hud_preview_bar(ui, ctx);
            });

        egui::SidePanel::left("left_nav_panel")
            .resizable(false)
            .exact_width(236.0)
            .frame(
                egui::Frame::none()
                    .fill(PANEL_BG)
                    .stroke(Stroke::new(1.0, CARD_BORDER))
                    .inner_margin(Margin::same(12.0)),
            )
            .show(ctx, |ui| {
                ui.label(RichText::new("NAVIGAZIONE").size(11.0).strong().color(TEXT_MUTED));
                ui.add_space(6.0);

                for (tab, label) in [
                    (ActiveTab::Tracker, format!("✦ Obiettivi Attivi ({})", self.entries.len())),
                    (ActiveTab::Inventory, format!("✦ Inventario 7.2 ({})", self.materials.len())),
                    (ActiveTab::History, "≡ Storico Drop OCR".to_string()),
                    (ActiveTab::HudSettings, "⚙ Personalizza HUD".to_string()),
                ] {
                    let selected = self.tab == tab;
                    let kind = if selected {
                        ButtonKind::GoldOutline
                    } else {
                        ButtonKind::Subtle
                    };
                    if genshin_button(ui, &label, kind, Vec2::new(210.0, 34.0)).clicked() {
                        self.tab = tab;
                    }
                    ui.add_space(4.0);
                }

                ui.with_layout(egui::Layout::bottom_up(egui::Align::LEFT), |ui| {
                    egui::Frame::none()
                        .fill(CARD_INNER_BG)
                        .stroke(Stroke::new(1.0, CARD_BORDER))
                        .rounding(8.0)
                        .inner_margin(Margin::same(10.0))
                        .show(ui, |ui| {
                            ui.label(RichText::new("⚡ Motore Zero-Miss Attivo").size(11.5).strong().color(EMERALD_ALCHEMY));
                            ui.label(RichText::new("• Filtro Top-Hat 17×17 + HSV 1★-5★").size(11.0).color(TEXT_MUTED));
                            ui.label(RichText::new("• SQLite Diretto: genshin_tracker.db").size(11.0).color(TEXT_MUTED));
                            ui.label(RichText::new("• GUI Nativa Rust GPU (eframe)").size(11.0).color(GOLD_ACCENT));
                        });
                });
            });

        egui::CentralPanel::default()
            .frame(egui::Frame::none().fill(BG_DARK).inner_margin(Margin::same(14.0)))
            .show(ctx, |ui| match self.tab {
                ActiveTab::Tracker => self.render_tracker_tab(ui, ctx),
                ActiveTab::Inventory => self.render_inventory_tab(ui, ctx),
                ActiveTab::History => self.render_history_tab(ui, ctx),
                ActiveTab::HudSettings => self.render_hud_settings_tab(ui, ctx),
            });

        self.render_builder_modal(ctx);
        self.render_new_material_modal(ctx);
        self.render_scanner_modal(ctx);
    }
}

fn resolve_app_dir() -> PathBuf {
    if let Ok(d) = std::env::var("GENSHINTRACK_APP_DIR") {
        let p = PathBuf::from(d);
        if p.join("genshin_7_2_catalog.json").exists() || p.join("backend.py").exists() {
            return p;
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        // Layout AppImage: <bundle>/bin/genshintrack-rs -> <bundle>/app
        if let Some(bin_dir) = exe.parent() {
            if let Some(bundle_dir) = bin_dir.parent() {
                let app_p = bundle_dir.join("app");
                if app_p.join("genshin_7_2_catalog.json").exists() {
                    return app_p;
                }
            }
        }
    }
    let cwd = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    if cwd.join("genshin_7_2_catalog.json").exists() {
        return cwd;
    }
    if let Some(parent) = cwd.parent() {
        if parent.join("genshin_7_2_catalog.json").exists() {
            return parent.to_path_buf();
        }
    }
    PathBuf::from("/home/marcop/Scaricati/GenshinTrack")
}

fn resolve_data_dir(app_dir: &Path) -> PathBuf {
    if let Ok(d) = std::env::var("GENSHINTRACK_DATA_DIR") {
        let trimmed = d.trim();
        if !trimmed.is_empty() {
            return PathBuf::from(trimmed);
        }
    }
    app_dir.to_path_buf()
}

fn load_window_icon(base_dir: &Path) -> Option<egui::IconData> {
    let icon_path = base_dir.join("static").join("app_icon.png");
    let bytes = std::fs::read(icon_path).ok()?;
    let img = image::load_from_memory(&bytes).ok()?.into_rgba8();
    let (w, h) = img.dimensions();
    Some(egui::IconData {
        rgba: img.into_raw(),
        width: w,
        height: h,
    })
}

fn main() -> eframe::Result<()> {
    let app_dir = resolve_app_dir();
    let data_dir = resolve_data_dir(&app_dir);
    let mut viewport = egui::ViewportBuilder::default()
        .with_inner_size([1360.0, 840.0])
        .with_min_inner_size([960.0, 600.0])
        .with_title("GenshinTrack — Native Rust Farming Tracker (v7.3)");

    if let Some(icon) = load_window_icon(&app_dir) {
        viewport = viewport.with_icon(std::sync::Arc::new(icon));
    }

    let options = eframe::NativeOptions {
        viewport,
        ..Default::default()
    };

    eframe::run_native(
        "GenshinTrack",
        options,
        Box::new(move |cc| Ok(Box::new(GenshinTrackRustApp::new(cc, app_dir, data_dir)))),
    )
}
