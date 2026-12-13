"""
Backend Demone (FastAPI + SQLite + WebSocket + Thread di Cattura OCR su Wayland) — Aggiornato a Genshin 7.2.

Espone:
  - GET  /api/tracker/active              -> Personaggi/Armi attivi e progressi materiali
  - GET  /api/characters                  -> Tutti i Personaggi e Armi 5★ tracciati
  - POST /api/characters                  -> Crea o aggiorna un PG o Arma 5★ (ufficiale o custom)
  - PATCH /api/characters/{id}/toggle     -> Attiva/disattiva visualizzazione su HUD
  - DELETE /api/characters/{id}           -> Rimuove un PG o Arma
  - PATCH /api/goals/{goal_id}            -> Aggiorna progresso di un singolo materiale
  - GET  /api/official-characters         -> Lista completa PG rilasciati fino alla 7.2
  - GET  /api/official-characters/{query} -> Template materiali e avatar per PG ufficiale 7.2
  - GET  /api/official-weapons            -> Lista completa Armi 5★ rilasciate fino alla 7.2
  - GET  /api/official-weapons/{query}    -> Template materiali e icona per Arma 5★ ufficiale 7.2
  - GET  /api/materials                   -> Catalogo 483 materiali potenziamento PG/Armi (v7.2)
  - POST /api/materials                   -> Aggiunge un materiale custom/ufficiale
  - PUT  /api/inventory/{mat_id}          -> Imposta manualmente la quantità posseduta
  - POST /api/loot                        -> Registra o simula un drop
  - GET  /api/loot/recent                 -> Ultimi drop registrati
  - POST /api/capture/toggle              -> Attiva/mette in pausa lo screen capture OCR
  - WS   /ws/live                         -> Stream tempo reale per HUD Overlay e WebApp
"""
import argparse
import asyncio
import json
import os
import queue
import re
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional, Set

# Limita i thread di OpenMP/ONNX/OpenCV per non sottrarre mai core a Genshin Impact
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "2")

import cv2
import numpy as np
import uvicorn

cv2.setNumThreads(1)
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from rapidocr_onnxruntime import RapidOCR

from calibrate_roi import CONFIG_PATH, has_frame_changed, load_saved_roi, preprocess_for_ocr
from capture_adapter import create_platform_capture, interactive_select_roi_and_save
from database import TrackerDatabase
from materials_db import CATALOG_JSON_PATH, BilingualMaterialMatcher

db = TrackerDatabase()


def load_v72_catalog() -> Dict[str, Any]:
    if os.path.exists(CATALOG_JSON_PATH):
        with open(CATALOG_JSON_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"version": "7.2", "materials": {}, "id_to_slug": {}, "characters": [], "weapons_5": []}


V72_CATALOG = load_v72_catalog()


class GoalInput(BaseModel):
    material_id: str
    target_qty: int = Field(default=168, ge=1)
    current_qty: int = Field(default=0, ge=0)


class CharacterPresetInput(BaseModel):
    name: str
    entry_type: str = "character"  # 'character' | 'weapon'
    is_custom: bool = True
    active: bool = True
    avatar_url: str = ""
    goals: List[GoalInput]


class GoalUpdateInput(BaseModel):
    current_qty: int = Field(ge=0)
    target_qty: Optional[int] = Field(default=None, ge=1)


class LootInput(BaseModel):
    material_id: str
    amount: int = Field(default=1, ge=1)
    raw_ocr: str = "manual"


class InventoryUpdateInput(BaseModel):
    quantity: int = Field(ge=0)
    sync_goals: bool = True


class MaterialInput(BaseModel):
    id: str
    name_en: str
    name_it: str
    category: str = "local_specialty"
    rarity: int = 1
    inventory_qty: int = 0
    icon_url: str = ""


class HudConfigInput(BaseModel):
    mode: str = "always"  # 'always' | 'autohide' | 'hidden'
    anchor: str = "top-center"  # 'top-center' | 'top-left' | 'top-right' | 'bottom-center' | 'bottom-left' | 'bottom-right' | 'center-left' | 'center-right'
    autohide_sec: int = Field(default=6, ge=2, le=30)
    orientation: str = "horizontal"  # 'horizontal' | 'vertical'
    grouping: str = "family"  # 'family' | 'individual'
    max_per_row: int = Field(default=8, ge=1, le=16)
    scale: int = Field(default=100, ge=60, le=180)
    bg_opacity: int = Field(default=82, ge=0, le=100)
    offset_x: int = Field(default=0, ge=0, le=1500)
    offset_y: int = Field(default=8, ge=0, le=1000)
    show_names: bool = False
    show_bars: bool = True
    show_alchemy: bool = True
    show_completed: bool = False


class AlchemyStepInput(BaseModel):
    lower_id: str
    higher_id: str
    count: int = Field(default=1, ge=1)


class AlchemyFamilyInput(BaseModel):
    tier_ids: List[str]
    reserve_by_mat: Optional[Dict[str, int]] = None


class ConsumeGoalInput(BaseModel):
    amount: Optional[int] = None


class ConsumeCharacterInput(BaseModel):
    mode: str = "completed"  # 'completed' | 'all' | 'custom'
    spend_map: Optional[Dict[str, int]] = None


def get_hud_config() -> Dict[str, Any]:
    saved = load_saved_roi()
    return {
        "mode": saved.get("hud_mode", "always"),
        "anchor": saved.get("hud_anchor", "top-center"),
        "autohide_sec": int(saved.get("hud_autohide_sec", 6)),
        "orientation": saved.get("hud_orientation", "horizontal"),
        "grouping": saved.get("hud_grouping", "family"),
        "max_per_row": int(saved.get("hud_max_per_row", 8)),
        "scale": int(saved.get("hud_scale", 100)),
        "bg_opacity": int(saved.get("hud_bg_opacity", 82)),
        "offset_x": int(saved.get("hud_offset_x", 0)),
        "offset_y": int(saved.get("hud_offset_y", 8)),
        "show_names": bool(saved.get("hud_show_names", False)),
        "show_bars": bool(saved.get("hud_show_bars", True)),
        "show_alchemy": bool(saved.get("hud_show_alchemy", True)),
        "show_completed": bool(saved.get("hud_show_completed", False)),
    }


def save_hud_config(body: HudConfigInput) -> Dict[str, Any]:
    saved = load_saved_roi()
    saved["hud_mode"] = body.mode
    saved["hud_anchor"] = body.anchor
    saved["hud_autohide_sec"] = int(body.autohide_sec)
    saved["hud_orientation"] = body.orientation
    saved["hud_grouping"] = body.grouping
    saved["hud_max_per_row"] = int(body.max_per_row)
    saved["hud_scale"] = int(body.scale)
    saved["hud_bg_opacity"] = int(body.bg_opacity)
    saved["hud_offset_x"] = int(body.offset_x)
    saved["hud_offset_y"] = int(body.offset_y)
    saved["hud_show_names"] = bool(body.show_names)
    saved["hud_show_bars"] = bool(body.show_bars)
    saved["hud_show_alchemy"] = bool(body.show_alchemy)
    saved["hud_show_completed"] = bool(body.show_completed)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(saved, f, indent=2)
    return get_hud_config()


def download_ui_icon(ui_icon_name: str, local_filename: str) -> str:
    """Scarica un'icona UI di Genshin (materiale, avatar o arma) in static/icons/{local_filename}."""
    if not ui_icon_name:
        return ""
    icons_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons")
    os.makedirs(icons_dir, exist_ok=True)
    local_path = os.path.join(icons_dir, local_filename)
    url_path = f"/static/icons/{local_filename}"
    if os.path.exists(local_path) and os.path.getsize(local_path) > 500:
        return url_path

    for cdn in [
        f"https://gi.yatta.moe/assets/UI/{ui_icon_name}.png",
        f"https://enka.network/ui/{ui_icon_name}.png",
    ]:
        try:
            ireq = urllib.request.Request(cdn, headers={"User-Agent": "Mozilla/5.0"})
            img_bytes = urllib.request.urlopen(ireq, timeout=6).read()
            if len(img_bytes) > 500:
                with open(local_path, "wb") as f:
                    f.write(img_bytes)
                return url_path
        except Exception:
            continue
    return ""


def ensure_material_local_icon(mat_slug: str) -> str:
    """Garantisce che l'icona del materiale sia salvata localmente in static/icons/{mat_slug}.png (anche per l'HUD)."""
    mat_info = V72_CATALOG.get("materials", {}).get(mat_slug)
    ui_icon = mat_info.get("ui_icon", "") if mat_info else ""
    if ui_icon:
        local_url = download_ui_icon(ui_icon, f"{mat_slug}.png")
        if local_url:
            with db._connect() as conn:
                conn.execute("UPDATE materials SET icon_url = ? WHERE id = ?", (local_url, mat_slug))
            return local_url
    return ""


def _build_family_lookup() -> Dict[str, Dict[str, Any]]:
    """
    Costruisce una mappa {material_id: {family_id, rep_id, tier_index, rarity, item_id}}
    raggruppando i set multi-rarità (Mob Drops 3x, Libri Talenti 3x, Dominio Armi 4x).
    """
    mats_dict = V72_CATALOG.get("materials", {})
    sorted_items = sorted(
        [(slug, info) for slug, info in mats_dict.items()],
        key=lambda kv: int(kv[1].get("item_id", 999999)),
    )
    lookup: Dict[str, Dict[str, Any]] = {}

    # 1. Categorie a set multi-rarità (Mob 3x, Talenti 3x, Dominio Armi 4x, Gemme Elementali 4x)
    for cat, step in (("mob_drop", 3), ("talent", 3), ("weapon_material", 4), ("gem", 4)):
        sub = [
            (slug, info)
            for slug, info in sorted_items
            if info.get("category") == cat and int(info.get("item_id", 0)) != 104319
        ]
        for i in range(0, len(sub), step):
            grp = sub[i : i + step]
            if not grp:
                continue
            fam_id = f"fam_{cat}_{grp[0][0]}"
            rep_slug = grp[-1][0]
            rep_info = grp[-1][1]
            all_tids = [s for s, _ in grp]
            for idx, (slug, info) in enumerate(grp):
                lookup[slug] = {
                    "family_id": fam_id,
                    "rep_id": rep_slug,
                    "rep_name_en": rep_info.get("en", slug),
                    "rep_name_it": rep_info.get("it", slug),
                    "category": cat,
                    "tier_index": idx,
                    "total_tiers": len(grp),
                    "all_tier_ids": all_tids,
                    "rarity": int(info.get("rarity", idx + 1)),
                    "item_id": int(info.get("item_id", 999999)),
                }

    # 2. Tutti gli altri materiali (local_specialty, boss, crown_of_insight, custom)
    for slug, info in sorted_items:
        if slug not in lookup:
            lookup[slug] = {
                "family_id": f"fam_{slug}",
                "rep_id": slug,
                "rep_name_en": info.get("en", slug),
                "rep_name_it": info.get("it", slug),
                "category": info.get("category", "custom"),
                "tier_index": 0,
                "total_tiers": 1,
                "all_tier_ids": [slug],
                "rarity": int(info.get("rarity", 1)),
                "item_id": int(info.get("item_id", 999999)),
            }
    return lookup


MAT_FAMILY_LOOKUP = _build_family_lookup()


def sync_catalog_with_yatta() -> Dict[str, Any]:
    """
    Sincronizza automaticamente il catalogo locale con l'API live di Project Amber / Yatta (EN + IT):
      - Aggiunge eventuali nuovi Personaggi usciti nelle nuove patch
      - Aggiunge eventuali nuove Armi 5★
      - Aggiunge eventuali nuovi Materiali (Specialità, Boss, Mob Drop, Talenti, Armi) nel catalogo, nel DB SQLite e nel motore OCR.
    """
    global MAT_FAMILY_LOOKUP

    def _fetch_items(lang: str, endpoint: str) -> Dict[str, Any]:
        url = f"https://gi.yatta.moe/api/v2/{lang}/{endpoint}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        raw = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8"))
        return (raw.get("data") or {}).get("items") or {}

    new_chars = 0
    new_weapons = 0
    new_mats = 0

    try:
        av_en = _fetch_items("EN", "avatar")
        av_it = _fetch_items("IT", "avatar")
        wp_en = _fetch_items("EN", "weapon")
        wp_it = _fetch_items("IT", "weapon")
        mt_en = _fetch_items("EN", "material")
        mt_it = _fetch_items("IT", "material")
    except Exception as e:
        print(f"[AUTO-SYNC] Impossibile contattare Yatta API (modalità offline): {e}")
        return {"status": "offline", "new_characters": 0, "new_weapons": 0, "new_materials": 0}

    # 1. Sincronizza Personaggi (unione EN + IT così se un PG esce prima su un endpoint viene comunque incluso)
    existing_char_ids = {str(c.get("yatta_id")) for c in V72_CATALOG.get("characters", [])}
    all_av_ids = list(dict.fromkeys(list(av_en.keys()) + list(av_it.keys())))
    for yid in all_av_ids:
        yid_str = str(yid)
        if yid_str in existing_char_ids:
            continue
        info = av_en.get(yid_str) or av_it.get(yid_str) or {}
        it_info = av_it.get(yid_str) or info
        name_en = (info.get("name") or info.get("route") or "").strip()
        if not name_en or "Manekin" in name_en or "Traveler" in name_en or yid_str.startswith("10000005") or yid_str.startswith("10000007"):
            continue
        name_it = (it_info.get("name") or name_en).strip()
        ui_icon = info.get("icon") or ""
        V72_CATALOG.setdefault("characters", []).append(
            {
                "yatta_id": yid_str,
                "name": name_en,
                "name_it": name_it,
                "rarity": int(info.get("rank") or 5),
                "element": info.get("element") or "",
                "weapon_type": info.get("weaponType") or "",
                "ui_icon": ui_icon,
                "avatar_url": f"https://gi.yatta.moe/assets/UI/{ui_icon}.png" if ui_icon else "",
            }
        )
        existing_char_ids.add(yid_str)
        new_chars += 1

    if new_chars > 0:
        V72_CATALOG["characters"].sort(key=lambda c: c.get("name", ""))

    # 2. Sincronizza Armi 5★
    existing_wp_ids = {str(w.get("yatta_id")) for w in V72_CATALOG.get("weapons_5", [])}
    for yid, info in wp_en.items():
        yid_str = str(yid)
        if yid_str in existing_wp_ids or int(info.get("rank") or 0) != 5:
            continue
        name_en = (info.get("name") or "").strip()
        if not name_en:
            continue
        it_info = wp_it.get(yid_str) or {}
        name_it = (it_info.get("name") or name_en).strip()
        ui_icon = info.get("icon") or ""
        V72_CATALOG.setdefault("weapons_5", []).append(
            {
                "yatta_id": yid_str,
                "name": name_en,
                "name_it": name_it,
                "rarity": 5,
                "weapon_type": info.get("type") or "",
                "ui_icon": ui_icon,
                "avatar_url": f"https://gi.yatta.moe/assets/UI/{ui_icon}.png" if ui_icon else "",
            }
        )
        existing_wp_ids.add(yid_str)
        new_weapons += 1

    if new_weapons > 0:
        V72_CATALOG["weapons_5"].sort(key=lambda w: w.get("name", ""))

    # 3. Sincronizza Materiali
    id_to_slug = V72_CATALOG.setdefault("id_to_slug", {})
    materials_dict = V72_CATALOG.setdefault("materials", {})
    existing_db_mats = {m["id"]: m for m in db.get_all_materials()}

    for iid_str, info in mt_en.items():
        if str(iid_str) in id_to_slug:
            continue
        ytype = str(info.get("type") or "")
        if str(iid_str).startswith("1041") and not str(iid_str).startswith("10410"):
            cat = "gem"
        elif ytype.startswith("localSpecialty"):
            cat = "local_specialty"
        elif ytype == "characterTalentMaterial":
            cat = "talent"
        elif ytype == "characterandWeaponEnhancementMaterial":
            cat = "mob_drop"
        elif ytype == "characterLevelUpMaterial":
            cat = "boss"
        elif ytype == "weaponAscensionMaterial":
            cat = "weapon_material"
        elif ytype == "characterAscensionMaterial" and not str(iid_str).startswith("10410"):
            cat = "gem"
        else:
            continue

        name_en = (info.get("name") or "").strip()
        if not name_en:
            continue
        slug = re.sub(r"[^a-z0-9]+", "_", name_en.lower()).strip("_")
        if not slug:
            continue
        if slug in materials_dict and str(materials_dict[slug].get("item_id")) != str(iid_str):
            slug = f"{slug}_{iid_str}"

        it_info = mt_it.get(str(iid_str)) or {}
        name_it = (it_info.get("name") or name_en).strip()
        rarity = int(info.get("rank") or 1)
        ui_icon = info.get("icon") or f"UI_ItemIcon_{iid_str}"
        icon_url = f"https://gi.yatta.moe/assets/UI/{ui_icon}.png"

        materials_dict[slug] = {
            "id": slug,
            "item_id": int(iid_str) if str(iid_str).isdigit() else 999999,
            "en": name_en,
            "it": name_it,
            "category": cat,
            "rarity": rarity,
            "ui_icon": ui_icon,
            "icon_url": icon_url,
        }
        id_to_slug[str(iid_str)] = slug

        if slug not in existing_db_mats:
            db.upsert_material(
                mat_id=slug,
                name_en=name_en,
                name_it=name_it,
                category=cat,
                rarity=rarity,
                inventory_qty=0,
                icon_url=icon_url,
            )
        new_mats += 1

    if new_chars > 0 or new_weapons > 0 or new_mats > 0:
        try:
            with open(CATALOG_JSON_PATH, "w", encoding="utf-8") as f:
                json.dump(V72_CATALOG, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"[AUTO-SYNC] Errore salvataggio {CATALOG_JSON_PATH}: {e}")
        MAT_FAMILY_LOOKUP = _build_family_lookup()
        if capture_worker:
            capture_worker.refresh_catalog()
        print(
            f"[AUTO-SYNC] Catalogo aggiornato da Yatta API: +{new_chars} PG, +{new_weapons} Armi 5★, +{new_mats} Materiali!"
        )
    else:
        print(
            f"[AUTO-SYNC] Catalogo già allineato all'ultima versione disponibile ({len(V72_CATALOG.get('characters', []))} PG, "
            f"{len(V72_CATALOG.get('weapons_5', []))} Armi 5★, {len(V72_CATALOG.get('materials', {}))} Materiali)."
        )

    return {
        "status": "ok",
        "new_characters": new_chars,
        "new_weapons": new_weapons,
        "new_materials": new_mats,
        "total_characters": len(V72_CATALOG.get("characters", [])),
        "total_weapons": len(V72_CATALOG.get("weapons_5", [])),
        "total_materials": len(V72_CATALOG.get("materials", {})),
    }


def build_grouped_hud_families(aggregated_mats: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Raggruppa i materiali attivi incompleti (current_qty < target_qty) per famiglia,
    includendo il calcolo della conversione alchemica 3->1 dal surplus dei tier inferiori
    (anche se i tier inferiori sono già completati!).
    """
    families_map: Dict[str, Dict[str, Any]] = {}
    icons_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons")

    all_mats_inv = {m["id"]: int(m.get("inventory_qty") or 0) for m in db.get_all_materials()}
    active_targets = {m["material_id"]: int(m.get("target_qty") or 0) for m in aggregated_mats}

    show_completed = bool(get_hud_config().get("show_completed", False))
    for m in aggregated_mats:
        cur_q = int(m.get("current_qty", 0))
        tgt_q = int(m.get("target_qty", 1))
        if cur_q >= tgt_q and not show_completed:
            continue

        mat_id = m["material_id"]
        f_info = MAT_FAMILY_LOOKUP.get(
            mat_id,
            {
                "family_id": f"fam_{mat_id}",
                "rep_id": mat_id,
                "rep_name_en": m.get("name_en", mat_id),
                "rep_name_it": m.get("name_it", mat_id),
                "category": m.get("category", "custom"),
                "tier_index": 0,
                "total_tiers": 1,
                "all_tier_ids": [mat_id],
                "rarity": int(m.get("rarity", 1)),
                "item_id": 999999,
            },
        )
        fam_id = f_info["family_id"]
        rep_id = f_info["rep_id"]

        # Se l'icona del rappresentante o del tier non è ancora su disco, avvia il download in background
        rep_icon_file = os.path.join(icons_dir, f"{rep_id}.png")
        if not os.path.exists(rep_icon_file):
            threading.Thread(target=ensure_material_local_icon, args=(rep_id,), daemon=True).start()
        mat_icon_file = os.path.join(icons_dir, f"{mat_id}.png")
        if not os.path.exists(mat_icon_file):
            threading.Thread(target=ensure_material_local_icon, args=(mat_id,), daemon=True).start()

        # Usa l'icona del rappresentante se presente su disco, altrimenti quella del tier corrente
        display_icon_id = rep_id if os.path.exists(rep_icon_file) else mat_id

        if fam_id not in families_map:
            # Calcola il surplus alchemico 3->1 lungo tutti i tier della famiglia
            all_tids = f_info.get("all_tier_ids", [mat_id])
            craftable_map: Dict[str, int] = {}
            carry = 0
            for tid in all_tids:
                inv_t = all_mats_inv.get(tid, 0)
                req_t = active_targets.get(tid, 0)
                craftable_map[tid] = carry
                eff_t = inv_t + carry
                surplus_t = max(0, eff_t - req_t)
                carry = surplus_t // 3

            families_map[fam_id] = {
                "family_id": fam_id,
                "rep_id": rep_id,
                "icon_id": display_icon_id,
                "name_en": f_info["rep_name_en"],
                "name_it": f_info["rep_name_it"],
                "category": f_info["category"],
                "all_tier_ids": all_tids,
                "_craftable_map": craftable_map,
                "tiers": [],
            }
        else:
            if os.path.exists(rep_icon_file):
                families_map[fam_id]["icon_id"] = rep_id

        c_add = families_map[fam_id]["_craftable_map"].get(mat_id, 0)
        families_map[fam_id]["tiers"].append(
            {
                "material_id": mat_id,
                "name_en": m.get("name_en", mat_id),
                "name_it": m.get("name_it", mat_id),
                "rarity": f_info["rarity"],
                "tier_index": f_info["tier_index"],
                "item_id": f_info["item_id"],
                "current_qty": cur_q,
                "target_qty": tgt_q,
                "craftable_add": c_add,
                "effective_qty": cur_q + c_add,
            }
        )

    result = list(families_map.values())
    for fam in result:
        fam.pop("_craftable_map", None)
        fam["tiers"].sort(key=lambda t: (t["tier_index"], t["rarity"], t["item_id"]))
        fam["can_craft_now"] = any(t.get("craftable_add", 0) > 0 for t in fam["tiers"])
        fam["craft_completes_family"] = all(
            int(t.get("effective_qty", 0)) >= int(t.get("target_qty", 1)) for t in fam["tiers"]
        )
    return result


def fetch_yatta_upgrade_template(kind: str, query_str: str) -> Dict[str, Any]:
    """
    Recupera i materiali di ascensione da Yatta API v2 (Genshin 7.2) per:
      - kind == 'character' (Avatar)
      - kind == 'weapon' (Arma 5★)
    Converte gli item_id nei corrispondenti material_id del nostro DB, scarica le icone
    localmente e restituisce il preset pronto.
    """
    list_key = "characters" if kind == "character" else "weapons_5"
    entries = V72_CATALOG.get(list_key, [])
    q_low = query_str.strip().lower()

    matched_entry = None
    for e in entries:
        if (
            str(e.get("yatta_id", "")).lower() == q_low
            or e.get("name", "").lower() == q_low
            or e.get("name_it", "").lower() == q_low
        ):
            matched_entry = e
            break

    if not matched_entry:
        raise ValueError(f"{kind} '{query_str}' non trovato nel catalogo 7.2")

    yatta_id = matched_entry["yatta_id"]
    endpoint = "avatar" if kind == "character" else "weapon"
    detail: Dict[str, Any] = {}
    for lang_code in ("EN", "IT", "en"):
        try:
            url_lang = f"https://gi.yatta.moe/api/v2/{lang_code}/{endpoint}/{yatta_id}"
            req = urllib.request.Request(url_lang, headers={"User-Agent": "Mozilla/5.0"})
            detail = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8")).get("data", {})
            if detail:
                break
        except Exception:
            continue

    slug = re.sub(r"[^a-z0-9]+", "_", matched_entry["name"].lower()).strip("_")
    prefix = "char" if kind == "character" else "wp"
    ui_icon = matched_entry.get("ui_icon", "")
    local_avatar = download_ui_icon(ui_icon, f"{prefix}_{slug}.png") or matched_entry.get("avatar_url", "")

    # Somma costItems da promote[1..6] (include anche le Gemme Elementali 10411x..10417x, esclude solo Diamante Viaggiatore 10410x)
    totals_by_item_id: Dict[str, int] = {}
    promote_list = (detail.get("upgrade") or {}).get("promote") or []
    for p in promote_list:
        cost_items = p.get("costItems") or {}
        for item_id_str, cnt in cost_items.items():
            if item_id_str.startswith("10410"):
                continue
            totals_by_item_id[item_id_str] = totals_by_item_id.get(item_id_str, 0) + int(cnt)

    id_to_slug = V72_CATALOG.get("id_to_slug", {})
    existing_mats = {m["id"]: m for m in db.get_all_materials()}
    goals: List[Dict[str, Any]] = []

    # Per i personaggi, estrai anche i materiali dei talenti (Libri Talenti + Boss Settimanale 5★)
    talent_item_ids: Set[str] = set()
    if kind == "character":
        talent_dict = detail.get("talent") or {}
        first_talent = talent_dict.get("0") or (next(iter(talent_dict.values()), {}) if talent_dict else {})
        for p in (first_talent.get("promote") or {}).values():
            if p and p.get("costItems"):
                for k in p["costItems"].keys():
                    talent_item_ids.add(str(k))

    for item_id_str, target_qty in totals_by_item_id.items():
        mat_slug = id_to_slug.get(str(item_id_str))
        if not mat_slug:
            continue
        ensure_material_local_icon(mat_slug)
        mat_row = existing_mats.get(mat_slug)
        if not mat_row:
            continue
        goals.append(
            {
                "material_id": mat_slug,
                "name_en": mat_row["name_en"],
                "name_it": mat_row["name_it"],
                "category": mat_row["category"],
                "icon_url": f"/static/icons/{mat_slug}.png",
                "target_qty": target_qty,
                "current_qty": mat_row.get("inventory_qty", 0),
            }
        )

    talent_materials: List[str] = []
    for item_id_str in sorted(talent_item_ids, key=lambda x: int(x) if x.isdigit() else 0):
        mat_slug = id_to_slug.get(str(item_id_str))
        if mat_slug and mat_slug in existing_mats:
            cat = existing_mats[mat_slug]["category"]
            if cat in ("talent", "boss"):
                ensure_material_local_icon(mat_slug)
                talent_materials.append(mat_slug)

    return {
        "yatta_id": yatta_id,
        "name": matched_entry["name"],
        "name_it": matched_entry.get("name_it", matched_entry["name"]),
        "entry_type": kind,
        "is_custom": False,
        "avatar_url": local_avatar,
        "rarity": matched_entry.get("rarity", 5),
        "element": matched_entry.get("element", ""),
        "weapon_type": matched_entry.get("weapon_type", ""),
        "goals": goals,
        "talent_materials": talent_materials,
    }


class ConnectionManager:
    def __init__(self) -> None:
        self.active_connections: Set[WebSocket] = set()
        self.loop: Optional[asyncio.AbstractEventLoop] = None

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.add(websocket)
        await websocket.send_json(self.build_state_payload(msg_type="init"))

    def disconnect(self, websocket: WebSocket) -> None:
        self.active_connections.discard(websocket)

    def build_state_payload(
        self,
        msg_type: str = "update",
        loot_event: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        agg = db.get_aggregated_active_materials()
        return {
            "type": msg_type,
            "capture_running": capture_worker.enabled if capture_worker else False,
            "bag_live_running": capture_worker.bag_live_mode if capture_worker else False,
            "bag_auto_click_running": capture_worker.bag_auto_click_running if capture_worker else False,
            "active_characters": db.get_characters(only_active=True),
            "aggregated_materials": agg,
            "hud_families": build_grouped_hud_families(agg),
            "hud_config": get_hud_config(),
            "loot_event": loot_event,
        }

    async def broadcast(self, payload: Dict[str, Any]) -> None:
        dead: List[WebSocket] = []
        for ws in list(self.active_connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    def broadcast_from_thread(self, payload: Dict[str, Any]) -> None:
        if self.loop and self.loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(payload), self.loop)


ws_manager = ConnectionManager()


class ScreenCaptureOCRWorker:
    """
    Worker OCR ultra-leggero ottimizzato per non causare lag in gioco:
      1. Thread a priorità SCHED_BATCH + nice 15 e un solo thread ONNX (il gioco ha sempre la precedenza).
      2. Segmentazione righe morfologica in OpenCV (0.2 ms) PRIMA dell'OCR.
      3. Tracking spaziale delle righe: le righe già riconosciute mentre scorrono vengono seguite
         SENZA richiamare la rete neurale OCR.
      4. Cache OCR per impronta (hash) della riga: righe identiche (es. 5x "Fairy Wormwood") vengono
         riconosciute con un solo passaggio OCR.
      5. Frame-rate adattivo: ~5 fps a riposo, ~14 fps quando ci sono notifiche a schermo (tracking
         più preciso quando si spamma F).
      6. Scrittura DB + broadcast WebSocket/HUD spostati in un thread separato e raggruppati
         (max 1 aggiornamento HUD ogni 350 ms anche raccogliendo 20 oggetti di fila).
      7. Scanner del popup centrale delle ricompense di Domini / Boss Settimanali.
    """

    IDLE_SLEEP = 0.09
    ACTIVE_SLEEP = 0.028
    DOMAIN_INTERVAL = 0.25
    BROADCAST_COALESCE = 0.30

    def __init__(self, enabled: bool = True, monitor: str = "DP-3") -> None:
        self.enabled = enabled
        self.monitor = monitor
        self.stop_event = threading.Event()
        self.thread: Optional[threading.Thread] = None
        # Tracce attive di materiali riconosciuti:
        # [{"mat_id": str, "y": float, "qty": int, "first_seen": float, "last_seen": float, "matched": bool}]
        self.active_contours: List[Dict[str, Any]] = []
        self.row_expire_sec = 4.80
        self.row_max_life_sec = 8.50
        self._last_any_row_seen: float = 0.0
        self._config_mtime: float = 0.0
        # Cache visiva basata su maschera d'inchiostro normalizzata: [(ink_bool_flat, width, result_tuple)]
        self._ink_cache: List[tuple] = []
        self._loot_queue: "queue.Queue[tuple]" = queue.Queue()
        self._dispatcher: Optional[threading.Thread] = None
        self.domain_enabled = os.environ.get("GENSHIN_DOMAIN_SCAN", "1") != "0"
        self.bag_live_mode: bool = False
        self.bag_auto_click_running: bool = False
        self.bag_auto_click_stop = threading.Event()
        self.bag_cap: Optional[Any] = None
        self.inventory_scanner: Optional[Any] = None
        self._ocr_lock = threading.Lock()
        self._last_focus_check: float = 0.0
        self._self_window_focused: bool = False
        self.refresh_catalog()

    def refresh_catalog(self) -> None:
        self.matcher = BilingualMaterialMatcher(
            catalog={
                m["id"]: {"en": m["name_en"], "it": m["name_it"], "category": m["category"]}
                for m in db.get_all_materials()
            }
        )
        self._ink_cache.clear()

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self._dispatcher = threading.Thread(target=self._dispatch_loop, daemon=True, name="Loot-Dispatcher")
        self._dispatcher.start()
        self.thread = threading.Thread(target=self._run_loop, daemon=True, name="OCR-Capture-Worker")
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=1.5)

    # ------------------------------------------------------------------ dispatcher (DB + HUD)
    def _queue_loot(self, mat_id: str, qty: int, raw_text: str) -> None:
        self._loot_queue.put((mat_id, qty, raw_text))

    def _dispatch_loot_now(self, mat_id: str, qty: int, raw_text: str) -> Optional[Dict[str, Any]]:
        icon_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons", f"{mat_id}.png")
        if not os.path.exists(icon_file):
            threading.Thread(target=ensure_material_local_icon, args=(mat_id,), daemon=True).start()
        event = db.record_loot(mat_id, amount=qty, raw_ocr=raw_text)
        if event:
            print(f"[OCR DROP] +{qty} {event['name_en']} / {event['name_it']} (raw='{raw_text}')")
        return event

    def _dispatch_loop(self) -> None:
        """Scrive i drop nel DB subito, ma invia al massimo 1 aggiornamento HUD ogni 350 ms."""
        try:
            os.nice(5)
        except Exception:
            pass
        while not self.stop_event.is_set():
            try:
                first = self._loot_queue.get(timeout=0.5)
            except queue.Empty:
                continue
            last_event = self._dispatch_loot_now(*first)
            deadline = time.time() + self.BROADCAST_COALESCE
            while True:
                remaining = deadline - time.time()
                if remaining <= 0:
                    break
                try:
                    item = self._loot_queue.get(timeout=remaining)
                except queue.Empty:
                    break
                ev = self._dispatch_loot_now(*item)
                if ev:
                    last_event = ev
            if last_event:
                try:
                    payload = ws_manager.build_state_payload(msg_type="loot", loot_event=last_event)
                    ws_manager.broadcast_from_thread(payload)
                except Exception as e:
                    print(f"[DISPATCH] Errore broadcast: {e}")

    # ------------------------------------------------------------------ capture
    def _build_capture(self) -> tuple[Any, int]:
        if os.path.exists(CONFIG_PATH):
            self._config_mtime = os.path.getmtime(CONFIG_PATH)
        saved = load_saved_roi()
        threshold_val = int(saved.get("threshold", 215))
        if all(k in saved for k in ("x", "y", "width", "height")):
            cap = create_platform_capture(
                x=saved["x"],
                y=saved["y"],
                width=saved["width"],
                height=saved["height"],
                monitor=saved.get("monitor", self.monitor),
                relative_to_monitor=False,
            )
        else:
            cap = create_platform_capture(monitor=self.monitor)
        return cap, threshold_val

    def _resolve_game_surface(self, loot_cap: Any, saved: Dict[str, Any]) -> Dict[str, int]:
        """
        Determina con certezza il monitor di gioco (es. DP-3 2880,0 2560x1440) che contiene la ROI dei drop,
        evitando che finestre del browser o del tracker su altri monitor ingannino la cattura.
        """
        roi_x = saved.get("x")
        roi_y = saved.get("y")
        mon_name = saved.get("monitor", self.monitor)

        try:
            from grim_capture import get_hyprland_monitors

            monitors = get_hyprland_monitors()
            if monitors:
                if isinstance(roi_x, int) and isinstance(roi_y, int):
                    for m in monitors:
                        scale = float(m.get("scale") or 1.0)
                        mx, my = int(m["x"]), int(m["y"])
                        mw = int(round(m["width"] / scale))
                        mh = int(round(m["height"] / scale))
                        if mx <= roi_x < mx + mw and my <= roi_y < my + mh:
                            return {"x": mx, "y": my, "width": mw, "height": mh}
                for m in monitors:
                    if m.get("name") == mon_name:
                        scale = float(m.get("scale") or 1.0)
                        return {
                            "x": int(m["x"]),
                            "y": int(m["y"]),
                            "width": int(round(m["width"] / scale)),
                            "height": int(round(m["height"] / scale)),
                        }
        except Exception:
            pass

        surface = getattr(loot_cap, "surface", None)
        if isinstance(surface, dict) and surface.get("width", 0) >= 1920:
            if not isinstance(roi_x, int) or (surface["x"] <= roi_x < surface["x"] + surface["width"]):
                return surface

        if (isinstance(roi_x, int) and roi_x >= 2880) or mon_name == "DP-3":
            return {"x": 2880, "y": 0, "width": 2560, "height": 1440}

        from capture_adapter import get_primary_screen_geometry

        return get_primary_screen_geometry()

    def _build_domain_capture(self, loot_cap: Any) -> Optional[Any]:
        """Area centrale dello schermo dove compare il popup delle ricompense di Domini / Boss."""
        saved = load_saved_roi()
        dr = saved.get("domain_roi")
        try:
            if isinstance(dr, dict) and all(k in dr for k in ("x", "y", "width", "height")):
                return create_platform_capture(
                    x=dr["x"], y=dr["y"], width=dr["width"], height=dr["height"],
                    monitor=saved.get("monitor", self.monitor), relative_to_monitor=False,
                )
            surface = self._resolve_game_surface(loot_cap, saved)
            sx, sy, sw, sh = surface["x"], surface["y"], surface["width"], surface["height"]
            return create_platform_capture(
                x=sx + int(sw * 0.10), y=sy + int(sh * 0.14),
                width=int(sw * 0.80), height=int(sh * 0.72),
                monitor=saved.get("monitor", self.monitor), relative_to_monitor=False,
            )
        except Exception as e:
            print(f"[DOMAIN SCAN] Impossibile creare la cattura centrale: {e}")
            return None

    def _domain_candidates(self) -> List[Dict[str, Any]]:
        return [
            m for m in db.get_all_materials()
            if m.get("category") in ("talent", "boss", "weapon_material", "gem")
        ]

    def _build_full_screen_capture(self, loot_cap: Any) -> Optional[Any]:
        """Cattura l'intero monitor di gioco (es. 2560x1440 su DP-3) per lo Scanner Zaino ('B')."""
        saved = load_saved_roi()
        try:
            surface = self._resolve_game_surface(loot_cap, saved)
            return create_platform_capture(
                x=surface["x"],
                y=surface["y"],
                width=surface["width"],
                height=surface["height"],
                monitor=saved.get("monitor", self.monitor),
                relative_to_monitor=False,
            )
        except Exception as e:
            print(f"[BAG SCAN] Impossibile creare la cattura schermo intero: {e}")
            return None

    def _build_bag_header_capture(self, bag_cap: Any) -> Optional[Any]:
        """Cattura solo il box del titolo in alto a destra dello Zaino ('B') per lettura ultra-rapida (~1.5ms)."""
        if not bag_cap:
            return None
        try:
            saved = load_saved_roi()
            sx = int(getattr(bag_cap, "x", 0))
            sy = int(getattr(bag_cap, "y", 0))
            sw = int(getattr(bag_cap, "width", 2560))
            sh = int(getattr(bag_cap, "height", 1440))
            return create_platform_capture(
                x=sx + int(sw * 0.67),
                y=sy + int(sh * 0.08),
                width=int(sw * 0.29),
                height=int(sh * 0.14),
                monitor=saved.get("monitor", self.monitor),
                relative_to_monitor=False,
            )
        except Exception:
            return None

    def run_bag_auto_click(self, scope: str = "tracked", max_pages: int = 1) -> Dict[str, Any]:
        """
        Prende il controllo del mouse e clicca autonomamente su ogni card dello Zaino ('B'),
        leggendo il nome esatto dal pannello destro e la quantità sotto la card e sincronizzando DB + HUD.
        """
        self.bag_cap = self._build_full_screen_capture(self.bag_cap) or self.bag_cap
        if not self.inventory_scanner or not self.bag_cap:
            return {"status": "error", "clicked_cards": 0, "synced_count": 0, "synced_items": {}}
        if self.bag_auto_click_running:
            return {"status": "already_running", "clicked_cards": 0, "synced_count": 0, "synced_items": {}}

        allowed_ids: Optional[List[str]] = None
        if scope == "tracked":
            agg = db.get_aggregated_active_materials()
            tracked_set: Set[str] = set()
            for m in agg:
                mid = m["material_id"]
                tracked_set.add(mid)
                f_info = MAT_FAMILY_LOOKUP.get(mid)
                if f_info:
                    tracked_set.update(f_info.get("all_tier_ids", []))
            if tracked_set:
                allowed_ids = list(tracked_set)

        self.bag_auto_click_stop.clear()
        self.bag_auto_click_running = True
        ws_manager.broadcast_from_thread(ws_manager.build_state_payload(msg_type="update"))

        header_cap = self._build_bag_header_capture(self.bag_cap)
        detailed_items: List[Dict[str, Any]] = []
        mat_lookup = {m["id"]: m for m in db.get_all_materials()}

        def _on_item_synced(mat_id: str, qty: int, matched_alias: str) -> None:
            old_m = mat_lookup.get(mat_id)
            old_q = int(old_m.get("inventory_qty") or 0) if old_m else 0
            updated = db.set_inventory_qty(mat_id, int(qty), sync_goals=True)
            if updated:
                if old_m is not None:
                    old_m["inventory_qty"] = int(qty)
                detailed_items.append(
                    {
                        "material_id": mat_id,
                        "name_en": updated["name_en"],
                        "name_it": updated["name_it"],
                        "rarity": updated["rarity"],
                        "icon_url": updated["icon_url"],
                        "old_qty": old_q,
                        "new_qty": int(qty),
                    }
                )
                print(
                    f"[AUTO-CLICK ZAINO] {updated['name_en']} / {updated['name_it']} -> {qty} (era {old_q})"
                )
                payload = ws_manager.build_state_payload(
                    msg_type="loot",
                    loot_event={
                        "material_id": mat_id,
                        "name_en": updated["name_en"],
                        "name_it": updated["name_it"],
                        "amount": int(qty),
                        "inventory_qty": int(qty),
                        "icon_url": updated["icon_url"],
                        "bag_sync": True,
                    },
                )
                ws_manager.broadcast_from_thread(payload)

        try:
            with self._ocr_lock:
                res = self.inventory_scanner.run_auto_click_scan(
                    bag_cap=self.bag_cap,
                    header_cap=header_cap,
                    stop_event=self.bag_auto_click_stop,
                    scope=scope,
                    allowed_mat_ids=allowed_ids,
                    max_pages=max_pages,
                    on_item_synced=_on_item_synced,
                )
            res["items"] = detailed_items
            return res
        finally:
            self.bag_auto_click_running = False
            ws_manager.broadcast_from_thread(ws_manager.build_state_payload(msg_type="update"))

    def scan_bag_grid_now(self, scope: str = "tracked", auto_apply: bool = False) -> Dict[str, Any]:
        """Esegue una scansione 1-Click dell'intera griglia dello Zaino attualmente aperta a schermo."""
        self.bag_cap = self._build_full_screen_capture(self.bag_cap) or self.bag_cap
        if not self.inventory_scanner or not self.bag_cap:
            return {"cards_found": 0, "items": [], "applied": 0}
        allowed_ids: Optional[List[str]] = None
        if scope == "tracked":
            agg = db.get_aggregated_active_materials()
            # Include anche tutti i tier delle famiglie dei materiali tracciati (per l'alchimia 3->1!)
            tracked_set: Set[str] = set()
            for m in agg:
                mid = m["material_id"]
                tracked_set.add(mid)
                f_info = MAT_FAMILY_LOOKUP.get(mid)
                if f_info:
                    tracked_set.update(f_info.get("all_tier_ids", []))
            if tracked_set:
                allowed_ids = list(tracked_set)

        frame = self.bag_cap.capture_roi()
        with self._ocr_lock:
            res = self.inventory_scanner.scan_full_grid(frame, allowed_mat_ids=allowed_ids)

        applied_count = 0
        if auto_apply and res.get("items"):
            for item in res["items"]:
                db.set_inventory_qty(item["material_id"], int(item["new_qty"]), sync_goals=True)
                applied_count += 1
        res["applied"] = applied_count
        return res

    # ------------------------------------------------------------------ OCR helpers
    @staticmethod
    def _extract_ink_mask(crop: np.ndarray) -> Optional[tuple[np.ndarray, np.ndarray]]:
        """
        Ritaglia strettamente i pixel bianchi del testo e restituisce:
          - full_mask (80x16 = 1280 bit) dell'intera riga
          - digit_mask (20x20 = 400 bit) della sola cifra finale a destra
        Così 'Ethereal Glimmershard × 2' e 'Ethereal Glimmershard × 3' (identici al 98% sul testo
        ma diversi sulla cifra finale!) non collidono MAI in cache!
        """
        ys, xs = np.nonzero(crop)
        if len(ys) < 16:
            return None
        tight = crop[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
        th, tw = tight.shape[:2]
        if th < 6 or tw < 16:
            return None
        small = cv2.resize(tight, (80, 16), interpolation=cv2.INTER_AREA)
        digit_w = max(8, min(tw, int(th * 1.15)))
        digit_crop = tight[:, tw - digit_w :]
        digit_small = cv2.resize(digit_crop, (20, 20), interpolation=cv2.INTER_AREA)
        return (small > 88).ravel(), (digit_small > 88).ravel()

    def _recognize_row(self, ocr_engine: Any, crop: np.ndarray, h: int, w: int) -> Optional[tuple]:
        masks = self._extract_ink_mask(crop)
        if masks is not None:
            full_mask, digit_mask = masks
            for idx, (c_full, c_digit, c_w, c_res) in enumerate(self._ink_cache):
                if abs(c_w - w) <= 12:
                    if (
                        int(np.count_nonzero(digit_mask == c_digit)) >= 376
                        and int(np.count_nonzero(full_mask == c_full)) >= 1210
                    ):
                        if idx > 0:
                            entry = self._ink_cache.pop(idx)
                            self._ink_cache.insert(0, entry)
                        return c_res

        # crop è già una singola riga orizzontale segmentata: use_det=False legge sempre
        # Nome + Quantità insieme in ~8ms senza mai separare la cifra finale in un box a parte!
        ocr_res, _ = ocr_engine(crop, use_det=False, use_cls=False)
        raw_lines = [r[0] for r in (ocr_res or []) if r and len(r) >= 1]
        result = None
        for raw_text in raw_lines:
            m = self.matcher.match_line(raw_text)
            if m:
                has_digit = bool(re.search(r"\d\s*[^A-Za-z0-9]*$", raw_text.strip()))
                result = (m[0], m[1], m[2], m[3], raw_text, has_digit)
                break
        if result and masks is not None:
            self._ink_cache.insert(0, (masks[0], masks[1], w, result))
            if len(self._ink_cache) > 48:
                self._ink_cache.pop()
        return result

    # ------------------------------------------------------------------ per-material row tracking
    def _update_material_tracks(
        self,
        mat_id: str,
        rows: List[tuple[float, int, str, bool]],
        now: float,
    ) -> None:
        """
        Tracker cinematico basato sul comportamento reale della pila di notifiche di Genshin Impact:
          1. In Genshin Impact ogni NUOVO drop raccolto entra SEMPRE dal basso (a quota Y maggiore o uguale
             a quella delle righe precedenti, oppure fa ripartire la pila dopo che è sparita).
          2. Una riga che si sposta verso l'ALTO (Y più piccola di una traccia attiva esistente, `ry < tr['y']`)
             NON è MAI un nuovo drop: è sempre una riga già contata che sta risalendo perché le righe sopra
             di lei sono scadute dopo ~2.5s!
          3. Quindi:
             - Accoppiamo le righe visibili dall'alto verso il basso (`ry` crescente) alle tracce attive
               (`tr['y']` crescente) permettendo a una traccia attiva di risalire di qualsiasi quantità
               (`-22 <= tr['y'] - ry <= 340`) finché la pila è attiva;
             - Se rimangono righe non accoppiate (es. sono visibili più righe contemporaneamente di quante
               ne avevamo tracciate, oppure è comparsa una nuova riga più in basso / allo stesso slot dopo
               che la precedente è salita), vengono contate come nuovi drop!
        """
        rows_sorted = sorted(rows, key=lambda r: r[0])
        merged_rows: List[tuple[float, int, str, bool]] = []
        for ry, rqty, rraw, rdig in rows_sorted:
            if merged_rows and abs(ry - merged_rows[-1][0]) < 28.0:
                py, pqty, praw, pdig = merged_rows[-1]
                if rqty > pqty or (rdig and not pdig):
                    merged_rows[-1] = ((py + ry) * 0.5, rqty, rraw, rdig or pdig)
            else:
                merged_rows.append((ry, rqty, rraw, rdig))

        mat_tracks = [tr for tr in self.active_contours if tr.get("mat_id") == mat_id]
        mat_tracks.sort(key=lambda tr: tr["y"])

        # Se tutte le righe visibili di questo materiale erano scomparse da >= 2.25s (o se una traccia
        # non si vede da >= 3.8s), la pila precedente è ormai sparita: azzerala per il prossimo mob!
        mat_tracks = [tr for tr in mat_tracks if (now - float(tr.get("last_seen", 0.0))) < 3.80]
        if mat_tracks and all((now - float(tr.get("last_seen", 0.0))) >= 2.25 for tr in mat_tracks):
            self.active_contours = [tr for tr in self.active_contours if tr.get("mat_id") != mat_id]
            mat_tracks = []
        else:
            self.active_contours = [
                tr for tr in self.active_contours if tr.get("mat_id") != mat_id
            ] + mat_tracks

        # Accoppiamento monotono dall'alto verso il basso:
        # Ogni riga `r_idx` può agganciarsi a una traccia `t_idx` che si trovava alla stessa quota o più in basso
        # (`tr['y'] >= ry - 22`), dando priorità allo spostamento coerente più piccolo.
        # IMPORTANTE: se una traccia NON viene vista in questo frame (es. occultata per 0.2s da un effetto),
        # NON può essere "rubata" da un NUOVO drop che compare in basso mentre lei stava salendo:
        # una traccia vista da > 0.35s a quota più alta NON può scendere, e una traccia che non si vede da > 0.22s
        # non può fare un salto verso l'alto > 68px se compare solo 1 riga isolata dopo una pausa!
        used_t: Set[int] = set()
        best_pairs: List[tuple[int, int]] = []

        for r_idx, (ry, rqty, _, rdig) in enumerate(merged_rows):
            best_t = None
            best_cost = 1e9
            for t_idx, tr in enumerate(mat_tracks):
                if t_idx in used_t:
                    continue
                dt = max(0.0, now - float(tr.get("last_seen", now)))
                age = max(0.0, now - float(tr.get("first_seen", now)))
                raw_shift = float(tr["y"]) - ry  # positivo = la riga è salita verso l'alto
                # Una riga può oscillare verso il basso al massimo di 14px (stesso slot); se ry è > 14px più in basso
                # della traccia (raw_shift < -14), è SEMPRE una NUOVA riga entrata nello slot inferiore!
                if raw_shift < -14.0 or raw_shift > 340.0:
                    continue
                # Se la traccia si trova nello STESSO slot (|raw_shift| <= 24px), ma era già nata da >= 1.15s
                # e c'è stato uno stacco di lettura (dt >= 0.28s, cioè il vecchio banner si è chiuso e un NUOVO
                # mob/drop è comparso nello stesso slot y=186 o y=314!), NON riciclare la vecchia traccia!
                if abs(raw_shift) <= 26.0 and age >= 1.15 and dt >= 0.28:
                    continue
                # Se la vecchia traccia NON veniva più vista da > 0.35s (perché era già salita/scaduta)
                # non permetterle di saltare in alto e mangiarsi il nuovo drop!
                if dt > 0.35 and raw_shift > 36.0:
                    continue
                cost = abs(raw_shift)
                if cost < best_cost:
                    best_cost = cost
                    best_t = t_idx
            if best_t is not None:
                best_pairs.append((r_idx, best_t))
                used_t.add(best_t)

        matched_r_indices = {r_idx for r_idx, _ in best_pairs}
        for r_idx, t_idx in best_pairs:
            ry, rqty, rraw, rdig = merged_rows[r_idx]
            tr = mat_tracks[t_idx]
            tr["y"] = ry
            tr["last_seen"] = now
            # Correzione quantità (+corr):
            # 1) Se nel primissimo frame la riga non aveva ancora la cifra e poi compare (1..9);
            # 2) Oppure se nel primo frame di fade-in un '2' o '3' sbiadito è stato letto come '1'
            #    e entro 0.65s viene letto nitidamente come 2..8 (`rqty > tr['qty']` con `tr['qty'] == 1`).
            if (
                rdig
                and 2 <= rqty <= 8
                and (not tr.get("has_digit", False) or int(tr.get("qty", 1)) == 1)
                and rqty > int(tr.get("qty", 1))
                and (now - float(tr.get("first_seen", now))) <= 0.65
            ):
                diff_qty = rqty - int(tr.get("qty", 1))
                tr["qty"] = rqty
                tr["has_digit"] = True
                self._queue_loot(mat_id, diff_qty, f"{rraw} [+{diff_qty} corr y={ry:.0f}]")

        for r_idx, (ry, rqty, rraw, rdig) in enumerate(merged_rows):
            if r_idx in matched_r_indices:
                continue
            self.active_contours.append(
                {
                    "mat_id": mat_id,
                    "y": ry,
                    "qty": rqty,
                    "has_digit": rdig,
                    "first_seen": now,
                    "last_seen": now,
                    "matched": True,
                }
            )
            self._queue_loot(mat_id, rqty, f"{rraw} [y={ry:.0f}]")

    # ------------------------------------------------------------------ main loop
    def _run_loop(self) -> None:
        # Priorità minima per questo thread: il gioco vince sempre la contesa della CPU
        try:
            if hasattr(os, "sched_setscheduler") and hasattr(os, "SCHED_BATCH"):
                os.sched_setscheduler(0, os.SCHED_BATCH, os.sched_param(0))
        except Exception:
            pass
        try:
            os.nice(15)
        except Exception:
            pass

        cap, threshold_val = self._build_capture()
        domain_cap = self._build_domain_capture(cap) if self.domain_enabled else None
        ocr_engine = RapidOCR(
            intra_op_num_threads=1,
            inter_op_num_threads=1,
            use_angle_cls=False,
        )
        dummy = np.zeros((32, 160), dtype=np.uint8)
        ocr_engine(dummy, use_det=False, use_cls=False)

        domain_scanner = None
        if domain_cap is not None:
            from domain_scanner import DomainRewardScanner

            domain_scanner = DomainRewardScanner(
                ocr_engine,
                self._domain_candidates,
                name_matcher=lambda txt: (lambda r: r[0] if r else None)(
                    self.matcher.match_line(txt, require_qty=False)
                ),
            )
            print(f"[DOMAIN SCAN] Attivo su area centrale {domain_cap.geometry}")
        last_domain_check = 0.0

        from inventory_scanner import InventoryScanner

        self.bag_cap = self._build_full_screen_capture(cap)
        self.inventory_scanner = InventoryScanner(ocr_engine, self.matcher, db.get_all_materials)
        last_bag_check = 0.0
        if self.bag_cap is not None:
            print(f"[BAG SCAN] Attivo su monitor di gioco {self.bag_cap.geometry}")

        line_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (48, 1))
        dom_mod_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "domain_scanner.py")
        dom_mtime = os.path.getmtime(dom_mod_path) if os.path.exists(dom_mod_path) else 0.0
        print(f"[CAPTURE WORKER] Avviato (Low-CPU Mode) su ROI {cap.geometry} (attivo={self.enabled})")

        while not self.stop_event.is_set():
            if self.bag_auto_click_running:
                # Mentre l'Auto-Click dello Zaino è in esecuzione, sospende l'OCR dei drop per non interferire
                self.active_contours.clear()
                time.sleep(0.20)
                continue

            if not self.enabled and not self.bag_live_mode:
                time.sleep(0.25)
                continue

            if os.path.exists(dom_mod_path):
                cur_dom_mtime = os.path.getmtime(dom_mod_path)
                if cur_dom_mtime > dom_mtime:
                    dom_mtime = cur_dom_mtime
                    try:
                        import importlib
                        import domain_scanner as dom_mod

                        importlib.reload(dom_mod)
                        domain_scanner = dom_mod.DomainRewardScanner(
                            ocr_engine,
                            self._domain_candidates,
                            name_matcher=lambda txt: (lambda r: r[0] if r else None)(
                                self.matcher.match_line(txt, require_qty=False)
                            ),
                        )
                        print("[DOMAIN SCAN] Hot-reload domain_scanner.py completato.")
                    except Exception as e:
                        print(f"[DOMAIN SCAN] Errore hot-reload: {e}")

            if os.path.exists(CONFIG_PATH):
                mtime = os.path.getmtime(CONFIG_PATH)
                if mtime > self._config_mtime:
                    old_geom = cap.geometry
                    cap, threshold_val = self._build_capture()
                    if cap.geometry != old_geom:
                        self.active_contours.clear()
                        print(f"[CAPTURE WORKER] Ricaricata nuova ROI da roi_config.json: {cap.geometry}")
                        if self.domain_enabled:
                            domain_cap = self._build_domain_capture(cap)
                        self.bag_cap = self._build_full_screen_capture(cap)

            now = time.time()

            # --- Scanner Live Zaino ('B'): quando attivato dall'utente, legge pannello destro + quantità card
            bag_screen_open = False
            if self.bag_live_mode and self.inventory_scanner is not None and self.bag_cap is not None and (now - last_bag_check) >= 0.42:
                last_bag_check = now
                try:
                    bag_frame = self.bag_cap.capture_roi()
                    with self._ocr_lock:
                        bag_hit = self.inventory_scanner.scan_selected_item_live(bag_frame)
                    if bag_hit:
                        bag_screen_open = True
                        mid = bag_hit["material_id"]
                        new_q = int(bag_hit["quantity"])
                        updated = db.set_inventory_qty(mid, new_q, sync_goals=True)
                        if updated:
                            print(
                                f"[BAG LIVE SYNC] {updated['name_en']} / {updated['name_it']} -> {new_q}"
                            )
                            ev = {
                                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "material_id": mid,
                                "name_en": updated["name_en"],
                                "name_it": updated["name_it"],
                                "icon_url": updated.get("icon_url", f"/static/icons/{mid}.png"),
                                "amount": new_q,
                                "inventory_qty": new_q,
                                "raw_ocr": "bag_live_sync",
                                "bag_sync": True,
                            }
                            payload = ws_manager.build_state_payload(msg_type="loot", loot_event=ev)
                            ws_manager.broadcast_from_thread(payload)
                except Exception as e:
                    print(f"[BAG LIVE SCAN] Errore: {e}")

            if not self.enabled or self.bag_auto_click_running or bag_screen_open:
                time.sleep(0.18)
                continue

            # Protezione anti-auto-scansione: se la finestra attualmente attiva/in primo piano è
            # GenshinTrack stesso (es. l'utente sta guardando la tab Obiettivi, Inventario o Storico Drop
            # sopra la ROI del monitor di gioco), sospende la lettura OCR così non legge i propri stessi testi!
            if (now - self._last_focus_check) >= 0.25:
                self._last_focus_check = now
                try:
                    from grim_capture import is_genshin_track_active_window

                    self._self_window_focused = is_genshin_track_active_window()
                except Exception:
                    self._self_window_focused = False

            if self._self_window_focused:
                self.active_contours.clear()
                time.sleep(0.25)
                continue

            frame = cap.capture_roi()
            if frame is None:
                time.sleep(self.IDLE_SLEEP)
                continue

            now = time.time()
            self.active_contours = [
                c
                for c in self.active_contours
                if (now - c["last_seen"]) < self.row_expire_sec
                and (now - c.get("first_seen", now)) < self.row_max_life_sec
            ]

            # Controlla SEMPRE il popup centrale dei Domini ogni DOMAIN_INTERVAL (0.25s),
            # indipendentemente da eventuali tracce o falsi positivi residui nella ROI sinistra!
            if domain_scanner is not None and domain_cap is not None and (now - last_domain_check) >= self.DOMAIN_INTERVAL:
                last_domain_check = now
                try:
                    with self._ocr_lock:
                        dom_items = domain_scanner.process(domain_cap.capture_roi())
                    for mat_id, qty, score in dom_items:
                        print(f"[DOMAIN DROP] {mat_id} x{qty} (score={score:.1f})")
                        self._queue_loot(mat_id, qty, f"domain_popup score={score:.1f}")
                except Exception as e:
                    print(f"[DOMAIN SCAN] Errore: {e}")

            processed = preprocess_for_ocr(frame, threshold_val=threshold_val)
            bright_ratio = np.count_nonzero(processed) / float(processed.size)
            if bright_ratio < 0.0012 or bright_ratio > 0.45:
                time.sleep(self.IDLE_SLEEP if not self.active_contours else self.ACTIVE_SLEEP)
                continue

            dilated = cv2.dilate(processed, line_kernel, iterations=1)
            contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

            raw_boxes: List[tuple[int, int, int, int, float]] = []
            for cnt in contours:
                x, y, w, h = cv2.boundingRect(cnt)
                if w >= 5 and 9 <= h <= 68 and x < 760:
                    raw_boxes.append((x, y, x + w, y + h, y + h / 2.0))

            # Unisce i frammenti (icona, nome, '× 1') sulla STESSA riga orizzontale
            raw_boxes.sort(key=lambda b: b[4])
            line_boxes: List[tuple[int, int, int, int, float]] = []
            for rx1, ry1, rx2, ry2, ryc in raw_boxes:
                if line_boxes and abs(ryc - line_boxes[-1][4]) < 26.0:
                    px, py, pw, ph, _ = line_boxes[-1]
                    nx1, ny1 = min(px, rx1), min(py, ry1)
                    nx2, ny2 = max(px + pw, rx2), max(py + ph, ry2)
                    nh = ny2 - ny1
                    line_boxes[-1] = (nx1, ny1, nx2 - nx1, nh, ny1 + nh / 2.0)
                else:
                    line_boxes.append((rx1, ry1, rx2 - rx1, ry2 - ry1, ryc))

            line_boxes = [b for b in line_boxes if b[2] >= 34 and 10 <= b[3] <= 72]

            # Riconosce tutte le righe visibili (0.03 ms per le righe già in cache d'inchiostro, ~8 ms solo per le nuove)
            detected_by_mat: Dict[str, List[tuple[float, int, str, bool]]] = {}
            for x, y, w, h, y_curr in line_boxes:
                if x > 320:
                    continue
                pad = 6
                y1 = max(0, y - pad)
                y2 = min(processed.shape[0], y + h + pad)
                x1 = max(0, x - pad)
                x2 = min(processed.shape[1], x + w + pad)
                crop = processed[y1:y2, x1:x2]

                with self._ocr_lock:
                    recognized = self._recognize_row(ocr_engine, crop, h, w)
                if not recognized:
                    continue
                mat_id, _alias, qty, _score, raw_text, has_digit = recognized
                if mat_id in ("ethereal_glimmershard", "shattered_stability_anchor"):
                    try:
                        dbg_base = os.environ.get("GENSHINTRACK_DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
                        dbg_dir = os.path.join(dbg_base, "debug_domain")
                        os.makedirs(dbg_dir, exist_ok=True)
                        cv2.imwrite(os.path.join(dbg_dir, "last_glimmershard_raw.png"), frame[y1:y2, :])
                        cv2.imwrite(os.path.join(dbg_dir, "last_glimmershard_crop.png"), crop)
                    except Exception:
                        pass
                detected_by_mat.setdefault(mat_id, []).append((y_curr, qty, raw_text, has_digit))

            for mat_id, mat_rows in detected_by_mat.items():
                self._update_material_tracks(mat_id, mat_rows, now)

            if detected_by_mat:
                self._last_any_row_seen = now
            elif self.active_contours and (now - self._last_any_row_seen) >= 2.25:
                self.active_contours.clear()

            time.sleep(self.ACTIVE_SLEEP if (self.active_contours or line_boxes) else self.IDLE_SLEEP)


capture_worker: Optional[ScreenCaptureOCRWorker] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global capture_worker
    ws_manager.loop = asyncio.get_running_loop()
    enable_cap = os.environ.get("GENSHIN_CAPTURE", "1") != "0"
    monitor = os.environ.get("GENSHIN_MONITOR", "DP-3")
    capture_worker = ScreenCaptureOCRWorker(enabled=enable_cap, monitor=monitor)
    capture_worker.start()
    # Avvia controllo automatico nuove patch / nuovi PG e Armi in background senza rallentare l'avvio
    threading.Thread(target=sync_catalog_with_yatta, daemon=True, name="Yatta-AutoSync").start()

    # Pre-scarica le icone di Libri Talenti / Boss / Materiali Armi / Gemme Elementali (servono allo scanner Domini/Zaino)
    def _prefetch_domain_icons() -> None:
        icons_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "icons")
        for m in db.get_all_materials():
            if m.get("category") in ("talent", "boss", "weapon_material", "gem"):
                if not os.path.exists(os.path.join(icons_dir, f"{m['id']}.png")):
                    try:
                        ensure_material_local_icon(m["id"])
                    except Exception:
                        pass

    threading.Thread(target=_prefetch_domain_icons, daemon=True, name="Icon-Prefetch").start()
    yield
    if capture_worker:
        capture_worker.stop()


app = FastAPI(title="GenshinTrack Backend API (v7.2)", version="7.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/api/catalog/sync")
async def trigger_catalog_sync():
    res = await asyncio.to_thread(sync_catalog_with_yatta)
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.get("/api/tracker/active")
async def get_active_tracker():
    agg = db.get_aggregated_active_materials()
    return {
        "capture_running": capture_worker.enabled if capture_worker else False,
        "active_characters": db.get_characters(only_active=True),
        "aggregated_materials": agg,
        "hud_families": build_grouped_hud_families(agg),
        "hud_config": get_hud_config(),
    }


@app.patch("/api/hud/config")
async def update_hud_config(body: HudConfigInput):
    cfg = save_hud_config(body)
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="hud_config"))
    return cfg


@app.post("/api/roi/calibrate")
async def trigger_roi_calibration():
    res = await asyncio.to_thread(interactive_select_roi_and_save)
    if not res:
        raise HTTPException(status_code=400, detail="Calibrazione annullata")
    return res


@app.get("/api/official-characters")
async def list_official_characters():
    return V72_CATALOG.get("characters", [])


@app.get("/api/official-characters/{query}")
async def get_official_character_details(query: str):
    try:
        return await asyncio.to_thread(fetch_yatta_upgrade_template, "character", query)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/official-weapons")
async def list_official_weapons():
    return V72_CATALOG.get("weapons_5", [])


@app.get("/api/official-weapons/{query}")
async def get_official_weapon_details(query: str):
    try:
        return await asyncio.to_thread(fetch_yatta_upgrade_template, "weapon", query)
    except Exception as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.get("/api/characters")
async def list_characters():
    return db.get_characters(only_active=False)


@app.post("/api/characters")
async def save_character(preset: CharacterPresetInput):
    # Scarica in locale le icone dei materiali selezionati per l'HUD Wayland
    for g in preset.goals:
        await asyncio.to_thread(ensure_material_local_icon, g.material_id)

    saved = db.save_character_preset(
        name=preset.name,
        goals=[g.model_dump() for g in preset.goals],
        entry_type=preset.entry_type,
        is_custom=preset.is_custom,
        active=preset.active,
        avatar_url=preset.avatar_url,
    )
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return saved


@app.patch("/api/characters/{char_id}/toggle")
async def toggle_character(char_id: int, active: bool = True):
    ok = db.toggle_character(char_id, active)
    if not ok:
        raise HTTPException(status_code=404, detail="Entry not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"id": char_id, "active": active}


@app.patch("/api/goals/{goal_id}")
async def update_goal_progress(goal_id: int, body: GoalUpdateInput):
    ok = db.update_goal_qty(goal_id, body.current_qty, body.target_qty)
    if not ok:
        raise HTTPException(status_code=404, detail="Goal not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"goal_id": goal_id, "current_qty": body.current_qty, "target_qty": body.target_qty}


@app.delete("/api/characters/{char_id}")
async def delete_character(char_id: int):
    ok = db.delete_character(char_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Entry not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"deleted": char_id}


@app.post("/api/alchemy/craft-step")
async def craft_alchemy_step(body: AlchemyStepInput):
    res = db.craft_three_to_one(body.lower_id, body.higher_id, body.count)
    if res is None:
        raise HTTPException(status_code=404, detail="Material not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.post("/api/alchemy/craft-family")
async def craft_alchemy_family(body: AlchemyFamilyInput):
    reserve = body.reserve_by_mat
    if reserve is None:
        agg = db.get_aggregated_active_materials()
        reserve = {m["material_id"]: int(m.get("target_qty", 0)) for m in agg}
    res = db.craft_family_cascade(body.tier_ids, reserve_by_mat=reserve)
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.post("/api/goals/{goal_id}/consume")
async def consume_single_goal(goal_id: int, body: ConsumeGoalInput):
    res = db.consume_goal(goal_id, amount=body.amount)
    if res is None:
        raise HTTPException(status_code=404, detail="Goal not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.post("/api/characters/{char_id}/consume")
async def consume_character_goals(char_id: int, body: ConsumeCharacterInput):
    res = db.consume_character_materials(char_id, mode=body.mode, spend_map=body.spend_map)
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.get("/api/materials")
async def list_materials():
    rows = db.get_all_materials()
    v72_mats = V72_CATALOG.get("materials", {})
    for r in rows:
        info = v72_mats.get(r["id"])
        r["item_id"] = int(info["item_id"]) if info and "item_id" in info else 999999
    return rows


@app.post("/api/materials")
async def add_or_update_material(mat: MaterialInput):
    saved = db.upsert_material(
        mat_id=mat.id,
        name_en=mat.name_en,
        name_it=mat.name_it,
        category=mat.category,
        rarity=mat.rarity,
        inventory_qty=mat.inventory_qty,
        icon_url=mat.icon_url.strip(),
    )
    if capture_worker:
        capture_worker.refresh_catalog()
    return saved


@app.put("/api/inventory/{material_id}")
async def update_inventory(material_id: str, body: InventoryUpdateInput):
    updated = db.set_inventory_qty(material_id, body.quantity, sync_goals=body.sync_goals)
    if not updated:
        raise HTTPException(status_code=404, detail="Material not found")
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return updated


class BatchInventoryItem(BaseModel):
    material_id: str
    quantity: int = Field(ge=0)


class BatchInventoryInput(BaseModel):
    updates: List[BatchInventoryItem]


@app.post("/api/inventory/scanner/live")
async def toggle_bag_live_scanner(enabled: bool = True):
    if capture_worker:
        capture_worker.bag_live_mode = enabled
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"bag_live_running": capture_worker.bag_live_mode if capture_worker else False}


@app.post("/api/inventory/scanner/auto-click")
async def start_bag_auto_click_scanner(scope: str = "tracked", max_pages: int = 1):
    if not capture_worker:
        raise HTTPException(status_code=503, detail="Capture worker non attivo")
    res = await asyncio.to_thread(capture_worker.run_bag_auto_click, scope, max_pages)
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.post("/api/inventory/scanner/auto-click/stop")
async def stop_bag_auto_click_scanner():
    if capture_worker:
        capture_worker.bag_auto_click_stop.set()
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"status": "stopping"}


@app.post("/api/inventory/scanner/scan-screen")
async def scan_bag_screen_now(scope: str = "tracked", auto_apply: bool = False):
    if not capture_worker:
        raise HTTPException(status_code=503, detail="Capture worker non attivo")
    res = await asyncio.to_thread(capture_worker.scan_bag_grid_now, scope, auto_apply)
    if auto_apply and res.get("applied", 0) > 0:
        await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.post("/api/inventory/batch-sync")
async def batch_sync_inventory(body: BatchInventoryInput):
    applied = 0
    for item in body.updates:
        if db.set_inventory_qty(item.material_id, item.quantity, sync_goals=True):
            applied += 1
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"status": "ok", "applied": applied}


@app.post("/api/inventory/import-json")
async def import_inventory_json(payload: Dict[str, Any]):
    from inventory_scanner import parse_good_or_custom_inventory_json

    updates = parse_good_or_custom_inventory_json(payload, db.get_all_materials())
    applied = 0
    for mid, qty in updates:
        if db.set_inventory_qty(mid, qty, sync_goals=True):
            applied += 1
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"status": "ok", "applied": applied}


@app.get("/api/inventory/export-json")
async def export_inventory_json():
    all_mats = db.get_all_materials()
    good_materials: Dict[str, int] = {}
    raw_inventory: Dict[str, int] = {}
    for m in all_mats:
        qty = int(m.get("inventory_qty") or 0)
        if qty > 0:
            raw_inventory[m["id"]] = qty
            pascal_key = "".join(w.capitalize() for w in re.split(r"[^a-zA-Z0-9]+", m.get("name_en", m["id"])) if w)
            if pascal_key:
                good_materials[pascal_key] = qty
    return {
        "format": "GOOD",
        "version": 2,
        "source": "GenshinTrack v7.2",
        "materials": good_materials,
        "inventory": raw_inventory,
    }


def _sync_characters_from_enka_uid(uid: str) -> Dict[str, Any]:
    """
    Interroga Enka.Network (https://enka.network/api/uid/{uid}) usando solo l'UID:
    legge i personaggi nella Vetrina in gioco (livello, ascensione e talenti attuali)
    e aggiorna/crea automaticamente i tracker calcolando solo i materiali mancanti fino al Lv. 90!
    Nota: i server HoYoverse non espongono i materiali dello Zaino tramite il solo UID pubblico.
    """
    clean_uid = re.sub(r"[^0-9]", "", uid.strip())
    if len(clean_uid) < 6:
        raise ValueError("UID non valido")

    url = f"https://enka.network/api/uid/{clean_uid}"
    req = urllib.request.Request(url, headers={"User-Agent": "GenshinTrack/7.2"})
    try:
        raw = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8"))
    except Exception as e:
        raise ValueError(f"Impossibile leggere l'UID da Enka.Network ({e})")

    player_info = raw.get("playerInfo") or {}
    nickname = player_info.get("nickname", clean_uid)
    avatar_list = raw.get("avatarInfoList") or []
    if not avatar_list:
        return {
            "status": "empty_showcase",
            "nickname": nickname,
            "synced_characters": [],
            "message": f"Profilo '{nickname}' trovato, ma la Vetrina Personaggi è vuota o nascosta nelle impostazioni di gioco.",
        }

    char_by_yid = {str(c.get("yatta_id")): c for c in V72_CATALOG.get("characters", [])}
    synced_names: List[str] = []

    for av in avatar_list:
        aid = str(av.get("avatarId", ""))
        c_entry = char_by_yid.get(aid)
        if not c_entry:
            continue
        prop_map = av.get("propMap") or {}
        promote_lv = int((prop_map.get("1002") or {}).get("val") or 0)
        cur_level = int((prop_map.get("4001") or {}).get("val") or 1)

        try:
            tpl = fetch_yatta_upgrade_template("character", aid)
        except Exception:
            continue

        # Scala i target sottraendo i materiali già spesi fino alla fase promote_lv (0..6)
        asc_spent_spec = {0: 0, 1: 3, 2: 13, 3: 33, 4: 63, 5: 108, 6: 168}.get(promote_lv, 0)
        asc_spent_boss = {0: 0, 1: 0, 2: 2, 3: 6, 4: 14, 5: 26, 6: 46}.get(promote_lv, 0)
        asc_spent_gem = {
            0: (0, 0, 0, 0),
            1: (1, 0, 0, 0),
            2: (1, 3, 0, 0),
            3: (1, 9, 0, 0),
            4: (1, 9, 3, 0),
            5: (1, 9, 9, 0),
            6: (1, 9, 9, 6),
        }.get(promote_lv, (0, 0, 0, 0))

        scaled_goals: List[Dict[str, Any]] = []
        for g in tpl.get("goals", []):
            tgt = int(g["target_qty"])
            cat = g.get("category", "")
            if cat == "local_specialty":
                rem = max(0, tgt - asc_spent_spec)
            elif cat == "boss":
                rem = max(0, tgt - asc_spent_boss)
            elif cat == "gem":
                f_meta = MAT_FAMILY_LOOKUP.get(g["material_id"])
                t_idx = int(f_meta["tier_index"]) if f_meta else 0
                spent_g = asc_spent_gem[t_idx] if 0 <= t_idx < 4 else 0
                rem = max(0, tgt - spent_g)
            else:
                rem = tgt
            if rem > 0:
                g_copy = dict(g)
                g_copy["target_qty"] = rem
                scaled_goals.append(g_copy)

        if scaled_goals:
            db.save_character_preset(
                name=tpl["name"],
                goals=scaled_goals,
                entry_type="character",
                is_custom=False,
                active=True,
                avatar_url=tpl.get("avatar_url", ""),
            )
            synced_names.append(f"{tpl['name']} (Lv.{cur_level}, Asc.{promote_lv}/6)")

    return {
        "status": "ok",
        "nickname": nickname,
        "synced_characters": synced_names,
        "message": f"Sincronizzati {len(synced_names)} personaggi dalla Vetrina di {nickname}!",
    }


@app.post("/api/inventory/sync-uid/{uid}")
async def sync_from_uid_endpoint(uid: str):
    try:
        res = await asyncio.to_thread(_sync_characters_from_enka_uid, uid)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return res


@app.post("/api/loot")
async def trigger_loot(body: LootInput):
    await asyncio.to_thread(ensure_material_local_icon, body.material_id)
    event = db.record_loot(body.material_id, amount=body.amount, raw_ocr=body.raw_ocr)
    if not event:
        raise HTTPException(status_code=404, detail=f"Material '{body.material_id}' not found")
    payload = ws_manager.build_state_payload(msg_type="loot", loot_event=event)
    await ws_manager.broadcast(payload)
    return payload


@app.get("/api/loot/recent")
async def recent_loot(limit: int = 25):
    return db.get_recent_loot(limit=limit)


window_action_callback: Optional[ Any ] = None


@app.post("/api/app/window")
async def control_app_window(action: str = "toggle"):
    if window_action_callback:
        window_action_callback(action)
        return {"status": "ok", "action": action}
    return {"status": "no_desktop_window", "action": action}


@app.post("/api/capture/toggle")
async def toggle_capture(enabled: bool):
    if capture_worker:
        capture_worker.enabled = enabled
    await ws_manager.broadcast(ws_manager.build_state_payload(msg_type="update"))
    return {"capture_running": capture_worker.enabled if capture_worker else False}


@app.websocket("/ws/live")
async def websocket_live(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
async def serve_webapp():
    index_file = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_file):
        return FileResponse(index_file)
    return {"message": "GenshinTrack Backend Running. Static WebApp not found."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="GenshinTrack FastAPI + OCR Daemon")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--monitor", default="DP-3")
    parser.add_argument("--no-capture", action="store_true", help="Avvia senza il loop di screen capture OCR")
    args = parser.parse_args()

    os.environ["GENSHIN_CAPTURE"] = "0" if args.no_capture else "1"
    os.environ["GENSHIN_MONITOR"] = args.monitor
    uvicorn.run(app, host=args.host, port=args.port)
