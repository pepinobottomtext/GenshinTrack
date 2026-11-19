"""
Gestione Database SQLite per GenshinTrack (v7.2):
- Materiali (solo materiali di potenziamento PG e Armi, bilingue EN/IT + inventario totale)
- Personaggi e Armi 5★ (ufficiali e custom, distinti da entry_type = 'character' | 'weapon')
- Obiettivi di farming (tracking_goals)
- Storico drop raccolti (loot_events)
"""
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from materials_db import MATERIALS_CATALOG

_DATA_DIR = os.environ.get("GENSHINTRACK_DATA_DIR") or os.path.dirname(os.path.abspath(__file__))
os.makedirs(_DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(_DATA_DIR, "genshin_tracker.db")

# Materiali superflui (cibo/minerali grezzi) da rimuovere se presenti da versioni precedenti
SUPERFLUOUS_MATERIAL_IDS = (
    "sweet_flower",
    "mint",
    "berry",
    "sunsettia",
    "apple",
    "iron_chunk",
    "white_iron_chunk",
    "crystal_chunk",
)


class TrackerDatabase:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_db()
        self._cleanup_superfluous_materials()
        self._seed_materials()
        self._seed_default_preset_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS materials (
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
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tracking_goals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    character_id INTEGER NOT NULL,
                    material_id TEXT NOT NULL,
                    target_qty INTEGER NOT NULL DEFAULT 168,
                    current_qty INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY (character_id) REFERENCES characters(id) ON DELETE CASCADE,
                    FOREIGN KEY (material_id) REFERENCES materials(id) ON DELETE CASCADE,
                    UNIQUE(character_id, material_id)
                );

                CREATE TABLE IF NOT EXISTS loot_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    material_id TEXT NOT NULL,
                    amount INTEGER NOT NULL DEFAULT 1,
                    raw_ocr TEXT DEFAULT '',
                    FOREIGN KEY (material_id) REFERENCES materials(id) ON DELETE CASCADE
                );
                """
            )
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(characters)").fetchall()]
            if "avatar_url" not in cols:
                conn.execute("ALTER TABLE characters ADD COLUMN avatar_url TEXT DEFAULT '';")
            if "entry_type" not in cols:
                conn.execute("ALTER TABLE characters ADD COLUMN entry_type TEXT DEFAULT 'character';")

    def _cleanup_superfluous_materials(self) -> None:
        with self._connect() as conn:
            placeholders = ",".join("?" for _ in SUPERFLUOUS_MATERIAL_IDS)
            conn.execute(f"DELETE FROM tracking_goals WHERE material_id IN ({placeholders})", SUPERFLUOUS_MATERIAL_IDS)
            conn.execute(f"DELETE FROM loot_events WHERE material_id IN ({placeholders})", SUPERFLUOUS_MATERIAL_IDS)
            conn.execute(f"DELETE FROM materials WHERE id IN ({placeholders})", SUPERFLUOUS_MATERIAL_IDS)

    def _seed_materials(self) -> None:
        icons_dir = os.path.join(os.path.dirname(__file__), "static", "icons")
        with self._connect() as conn:
            for mat_id, info in MATERIALS_CATALOG.items():
                local_icon = os.path.join(icons_dir, f"{mat_id}.png")
                if os.path.exists(local_icon) and os.path.getsize(local_icon) > 500:
                    default_icon_url = f"/static/icons/{mat_id}.png"
                else:
                    default_icon_url = info.get("icon_url", "")

                conn.execute(
                    """
                    INSERT INTO materials (id, name_en, name_it, category, rarity, icon_url)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name_en = excluded.name_en,
                        name_it = excluded.name_it,
                        category = excluded.category,
                        rarity = excluded.rarity,
                        icon_url = CASE
                            WHEN materials.icon_url IS NULL OR materials.icon_url = '' THEN excluded.icon_url
                            ELSE materials.icon_url
                        END;
                    """,
                    (
                        mat_id,
                        info["en"].strip(),
                        info["it"].strip(),
                        info.get("category", "local_specialty"),
                        int(info.get("rarity", 1)),
                        default_icon_url,
                    ),
                )

    def _seed_default_preset_if_empty(self) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM characters").fetchone()
            if row and row["cnt"] == 0:
                now = datetime.now(timezone.utc).isoformat()
                cur = conn.execute(
                    """
                    INSERT INTO characters (name, entry_type, is_custom, active, avatar_url, created_at)
                    VALUES (?, 'character', 0, 1, 'https://gi.yatta.moe/assets/UI/UI_AvatarIcon_Zhongli.png', ?)
                    """,
                    ("Zhongli", now),
                )
                char_id = cur.lastrowid
                demo_goals = [
                    ("cor_lapis", 168, 0),
                    ("basalt_pillar", 46, 0),
                    ("slime_condensate", 18, 0),
                ]
                for mat_id, target, current in demo_goals:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO tracking_goals (character_id, material_id, target_qty, current_qty)
                        VALUES (?, ?, ?, ?)
                        """,
                        (char_id, mat_id, target, current),
                    )

    def get_all_materials(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, name_en, name_it, category, rarity, inventory_qty, icon_url FROM materials ORDER BY category, name_en"
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_material(
        self,
        mat_id: str,
        name_en: str,
        name_it: str,
        category: str = "custom",
        rarity: int = 1,
        inventory_qty: int = 0,
        icon_url: str = "",
    ) -> Dict[str, Any]:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO materials (id, name_en, name_it, category, rarity, inventory_qty, icon_url)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name_en = excluded.name_en,
                    name_it = excluded.name_it,
                    category = excluded.category,
                    rarity = excluded.rarity,
                    inventory_qty = excluded.inventory_qty,
                    icon_url = CASE
                        WHEN excluded.icon_url != '' THEN excluded.icon_url
                        ELSE materials.icon_url
                    END;
                """,
                (mat_id, name_en.strip(), name_it.strip(), category, int(rarity), inventory_qty, icon_url.strip()),
            )
            row = conn.execute("SELECT * FROM materials WHERE id = ?", (mat_id,)).fetchone()
            return dict(row)

    def set_inventory_qty(self, material_id: str, quantity: int, sync_goals: bool = True) -> Optional[Dict[str, Any]]:
        qty = max(0, int(quantity))
        with self._connect() as conn:
            cur = conn.execute("UPDATE materials SET inventory_qty = ? WHERE id = ?", (qty, material_id))
            if cur.rowcount == 0:
                return None
            if sync_goals:
                conn.execute(
                    "UPDATE tracking_goals SET current_qty = ? WHERE material_id = ?",
                    (qty, material_id),
                )
            row = conn.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone()
            return dict(row)

    def get_characters(self, only_active: bool = False) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            query = "SELECT * FROM characters"
            if only_active:
                query += " WHERE active = 1"
            query += " ORDER BY id ASC"
            chars = [dict(r) for r in conn.execute(query).fetchall()]

            for ch in chars:
                if not ch.get("entry_type"):
                    ch["entry_type"] = "character"
                goals = conn.execute(
                    """
                    SELECT
                        tg.id AS goal_id,
                        tg.material_id,
                        tg.target_qty,
                        tg.current_qty,
                        m.name_en,
                        m.name_it,
                        m.category,
                        m.rarity,
                        m.inventory_qty,
                        m.icon_url
                    FROM tracking_goals tg
                    JOIN materials m ON m.id = tg.material_id
                    WHERE tg.character_id = ?
                    ORDER BY m.category ASC, m.name_en ASC
                    """,
                    (ch["id"],),
                ).fetchall()
                goal_list = []
                for g in goals:
                    gd = dict(g)
                    target = max(1, gd["target_qty"])
                    gd["percent"] = round(min(100.0, (gd["current_qty"] / target) * 100.0), 1)
                    goal_list.append(gd)
                ch["goals"] = goal_list
            return chars

    def save_character_preset(
        self,
        name: str,
        goals: List[Dict[str, Any]],
        entry_type: str = "character",
        is_custom: bool = True,
        active: bool = True,
        avatar_url: str = "",
    ) -> Dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        etype = "weapon" if entry_type == "weapon" else "character"
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO characters (name, entry_type, is_custom, active, avatar_url, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    entry_type = excluded.entry_type,
                    is_custom = excluded.is_custom,
                    active = excluded.active,
                    avatar_url = CASE
                        WHEN excluded.avatar_url != '' THEN excluded.avatar_url
                        ELSE characters.avatar_url
                    END;
                """,
                (name.strip(), etype, 1 if is_custom else 0, 1 if active else 0, avatar_url.strip(), now),
            )
            row = conn.execute("SELECT id FROM characters WHERE name = ?", (name.strip(),)).fetchone()
            char_id = row["id"]

            conn.execute("DELETE FROM tracking_goals WHERE character_id = ?", (char_id,))
            for g in goals:
                mat_id = g["material_id"]
                target_qty = max(1, int(g.get("target_qty", 168)))
                current_qty = max(0, int(g.get("current_qty", 0)))
                conn.execute(
                    """
                    INSERT INTO tracking_goals (character_id, material_id, target_qty, current_qty)
                    VALUES (?, ?, ?, ?)
                    """,
                    (char_id, mat_id, target_qty, current_qty),
                )
                conn.execute(
                    "UPDATE materials SET inventory_qty = ? WHERE id = ?",
                    (current_qty, mat_id),
                )
                conn.execute(
                    "UPDATE tracking_goals SET current_qty = ? WHERE material_id = ?",
                    (current_qty, mat_id),
                )

        chars = [c for c in self.get_characters() if c["id"] == char_id]
        return chars[0]

    def toggle_character(self, char_id: int, active: bool) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE characters SET active = ? WHERE id = ?",
                (1 if active else 0, char_id),
            )
            return cur.rowcount > 0

    def delete_character(self, char_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM characters WHERE id = ?", (char_id,))
            return cur.rowcount > 0

    def update_goal_qty(self, goal_id: int, current_qty: int, target_qty: Optional[int] = None) -> bool:
        cur_val = max(0, int(current_qty))
        with self._connect() as conn:
            row = conn.execute("SELECT material_id FROM tracking_goals WHERE id = ?", (goal_id,)).fetchone()
            if not row:
                return False
            mat_id = row["material_id"]

            if target_qty is not None:
                tgt_val = max(1, int(target_qty))
                conn.execute(
                    "UPDATE tracking_goals SET current_qty = ?, target_qty = ? WHERE id = ?",
                    (cur_val, tgt_val, goal_id),
                )
            # Sincronizza la quantità posseduta nell'inventario globale e negli altri PG che usano lo stesso materiale
            conn.execute("UPDATE materials SET inventory_qty = ? WHERE id = ?", (cur_val, mat_id))
            conn.execute("UPDATE tracking_goals SET current_qty = ? WHERE material_id = ?", (cur_val, mat_id))
            return True

    def craft_three_to_one(
        self, lower_mat_id: str, higher_mat_id: str, craft_count: int = 1
    ) -> Optional[Dict[str, Any]]:
        """
        Converte 3x del materiale di rarità inferiore in 1x del materiale di rarità superiore
        (Banco dell'Alchimia di Genshin Impact).
        """
        req_count = max(1, int(craft_count))
        with self._connect() as conn:
            low_row = conn.execute("SELECT inventory_qty FROM materials WHERE id = ?", (lower_mat_id,)).fetchone()
            high_row = conn.execute("SELECT inventory_qty FROM materials WHERE id = ?", (higher_mat_id,)).fetchone()
            if not low_row or not high_row:
                return None

            low_inv = int(low_row["inventory_qty"] or 0)
            high_inv = int(high_row["inventory_qty"] or 0)
            actual_craft = min(req_count, low_inv // 3)
            if actual_craft <= 0:
                return {"crafted": 0, "lower_id": lower_mat_id, "higher_id": higher_mat_id}

            new_low = low_inv - (actual_craft * 3)
            new_high = high_inv + actual_craft

            conn.execute("UPDATE materials SET inventory_qty = ? WHERE id = ?", (new_low, lower_mat_id))
            conn.execute("UPDATE tracking_goals SET current_qty = ? WHERE material_id = ?", (new_low, lower_mat_id))

            conn.execute("UPDATE materials SET inventory_qty = ? WHERE id = ?", (new_high, higher_mat_id))
            conn.execute("UPDATE tracking_goals SET current_qty = ? WHERE material_id = ?", (new_high, higher_mat_id))

            return {
                "crafted": actual_craft,
                "lower_id": lower_mat_id,
                "higher_id": higher_mat_id,
                "lower_qty": new_low,
                "higher_qty": new_high,
            }

    def craft_family_cascade(
        self, tier_ids: List[str], reserve_by_mat: Optional[Dict[str, int]] = None
    ) -> Dict[str, Any]:
        """
        Esegue la conversione alchemica 3->1 a cascata su tutti i tier di una famiglia:
          - Mantiene intatta la quantità richiesta per ciascun tier inferiore (reserve_by_mat).
          - Converte il surplus 3->1 esattamente fino a coprire il fabbisogno dei tier superiori
            (o tutto il surplus se i tier superiori non hanno limiti o se non ci sono riserve).
        """
        if len(tier_ids) < 2:
            return {"steps": [], "total_crafted": 0}

        reserves = reserve_by_mat or {}
        steps_done: List[Dict[str, Any]] = []
        total_crafted = 0

        with self._connect() as conn:
            invs: List[int] = []
            reqs: List[int] = []
            for tid in tier_ids:
                row = conn.execute("SELECT inventory_qty FROM materials WHERE id = ?", (tid,)).fetchone()
                invs.append(int(row["inventory_qty"] or 0) if row else 0)
                reqs.append(max(0, int(reserves.get(tid, 0))))

            k = len(tier_ids)
            for i in range(k - 1):
                # Calcola quanto serve complessivamente ai tier da (i+1) fino a (k-1), espresso in unità di (i+1)
                need_above = 0
                for m in range(k - 1, i, -1):
                    need_above = max(0, (reqs[m] - invs[m]) + 3 * need_above)

                surplus_i = max(0, invs[i] - reqs[i])
                max_from_surplus = surplus_i // 3
                if max_from_surplus <= 0:
                    continue

                # Se i tier superiori hanno ancora un deficit (need_above > 0), converti fino a coprirlo;
                # se sono già coperti ma l'utente ha premuto Crafta sulla famiglia, converti il surplus disponibile.
                to_craft = min(max_from_surplus, need_above) if need_above > 0 else max_from_surplus
                if to_craft <= 0:
                    continue

                invs[i] -= to_craft * 3
                invs[i + 1] += to_craft
                total_crafted += to_craft

                conn.execute("UPDATE materials SET inventory_qty = ? WHERE id = ?", (invs[i], tier_ids[i]))
                conn.execute("UPDATE tracking_goals SET current_qty = ? WHERE material_id = ?", (invs[i], tier_ids[i]))
                conn.execute("UPDATE materials SET inventory_qty = ? WHERE id = ?", (invs[i + 1], tier_ids[i + 1]))
                conn.execute(
                    "UPDATE tracking_goals SET current_qty = ? WHERE material_id = ?", (invs[i + 1], tier_ids[i + 1])
                )

                steps_done.append(
                    {
                        "from_id": tier_ids[i],
                        "to_id": tier_ids[i + 1],
                        "crafted": to_craft,
                        "from_qty": invs[i],
                        "to_qty": invs[i + 1],
                    }
                )

        return {"steps": steps_done, "total_crafted": total_crafted}

    def consume_goal(self, goal_id: int, amount: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """
        Consuma i materiali di un singolo obiettivo (quando usati in gioco per ascendere/potenziare):
          1. Sottrae la quantità spesa dall'inventario globale (materials.inventory_qty).
          2. Riduce la target_qty dell'obiettivo (o rimuove l'obiettivo se completato/azzerato).
          3. Sincronizza current_qty su tutti gli altri obiettivi che usano lo stesso materiale.
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, character_id, material_id, target_qty, current_qty FROM tracking_goals WHERE id = ?",
                (goal_id,),
            ).fetchone()
            if not row:
                return None

            mat_id = row["material_id"]
            tgt_qty = int(row["target_qty"] or 0)
            mat_row = conn.execute("SELECT inventory_qty FROM materials WHERE id = ?", (mat_id,)).fetchone()
            inv_qty = int(mat_row["inventory_qty"] or 0) if mat_row else int(row["current_qty"] or 0)

            spend = tgt_qty if amount is None else max(1, int(amount))
            new_inv = max(0, inv_qty - spend)
            new_tgt = tgt_qty - spend

            conn.execute("UPDATE materials SET inventory_qty = ? WHERE id = ?", (new_inv, mat_id))
            if new_tgt <= 0:
                conn.execute("DELETE FROM tracking_goals WHERE id = ?", (goal_id,))
            else:
                conn.execute(
                    "UPDATE tracking_goals SET target_qty = ?, current_qty = ? WHERE id = ?",
                    (new_tgt, new_inv, goal_id),
                )
            conn.execute("UPDATE tracking_goals SET current_qty = ? WHERE material_id = ?", (new_inv, mat_id))

            return {
                "goal_id": goal_id,
                "material_id": mat_id,
                "consumed": spend,
                "new_inventory_qty": new_inv,
                "remaining_target_qty": max(0, new_tgt),
            }

    def consume_character_materials(
        self,
        char_id: int,
        mode: str = "completed",
        spend_map: Optional[Dict[str, int]] = None,
    ) -> Dict[str, Any]:
        """
        Consuma i materiali per un Personaggio o Arma 5★:
          - mode == 'completed': consuma dall'inventario e rimuove tutti gli obiettivi del PG/Arma
            che hanno già raggiunto current_qty >= target_qty.
          - mode == 'all': consuma dall'inventario tutti gli obiettivi del PG/Arma e li rimuove.
          - mode == 'custom' (con spend_map): sottrae spend_map[mat_id] dall'inventario e scala
            target_qty di conseguenza (utile quando si sale di livello/ascensione parziale).
        """
        consumed_items: List[Dict[str, Any]] = []
        with self._connect() as conn:
            goals = conn.execute(
                "SELECT id, material_id, target_qty, current_qty FROM tracking_goals WHERE character_id = ?",
                (char_id,),
            ).fetchall()

            for g in goals:
                gid = g["id"]
                mat_id = g["material_id"]
                tgt_q = int(g["target_qty"] or 0)
                mat_row = conn.execute("SELECT inventory_qty FROM materials WHERE id = ?", (mat_id,)).fetchone()
                inv_q = int(mat_row["inventory_qty"] or 0) if mat_row else int(g["current_qty"] or 0)

                if mode == "completed":
                    if inv_q < tgt_q:
                        continue
                    spend = tgt_q
                elif mode == "all":
                    spend = tgt_q
                elif mode == "custom" and spend_map:
                    spend = int(spend_map.get(mat_id, 0))
                    if spend <= 0:
                        continue
                else:
                    continue

                new_inv = max(0, inv_q - spend)
                new_tgt = tgt_q - spend

                conn.execute("UPDATE materials SET inventory_qty = ? WHERE id = ?", (new_inv, mat_id))
                if new_tgt <= 0:
                    conn.execute("DELETE FROM tracking_goals WHERE id = ?", (gid,))
                else:
                    conn.execute(
                        "UPDATE tracking_goals SET target_qty = ?, current_qty = ? WHERE id = ?",
                        (new_tgt, new_inv, gid),
                    )
                conn.execute("UPDATE tracking_goals SET current_qty = ? WHERE material_id = ?", (new_inv, mat_id))

                consumed_items.append(
                    {
                        "material_id": mat_id,
                        "consumed": spend,
                        "new_inventory_qty": new_inv,
                        "remaining_target_qty": max(0, new_tgt),
                    }
                )

        return {"character_id": char_id, "mode": mode, "consumed_items": consumed_items}

    def get_aggregated_active_materials(self) -> List[Dict[str, Any]]:
        """
        Restituisce la lista unificata di tutti i materiali richiesti tra tutti i
        Personaggi e le Armi 5★ attualmente attivi, sommando le target_qty condivise.
        """
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    m.id AS material_id,
                    m.name_en,
                    m.name_it,
                    m.category,
                    m.rarity,
                    m.icon_url,
                    m.inventory_qty,
                    MAX(tg.current_qty) AS max_goal_current,
                    SUM(tg.target_qty) AS total_target_qty,
                    GROUP_CONCAT(c.name, ', ') AS used_by
                FROM tracking_goals tg
                JOIN characters c ON c.id = tg.character_id
                JOIN materials m ON m.id = tg.material_id
                WHERE c.active = 1
                GROUP BY m.id
                ORDER BY m.category ASC, m.rarity ASC, m.name_en ASC
                """
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                cur_q = max(int(d.get("inventory_qty") or 0), int(d.get("max_goal_current") or 0))
                tgt_q = max(1, int(d.get("total_target_qty") or 1))
                d["current_qty"] = cur_q
                d["target_qty"] = tgt_q
                d["completed"] = cur_q >= tgt_q
                d["percent"] = round(min(100.0, (cur_q / tgt_q) * 100.0), 1)
                result.append(d)
            return result

    def record_loot(self, material_id: str, amount: int = 1, raw_ocr: str = "") -> Optional[Dict[str, Any]]:
        amt = max(1, int(amount))
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            mat = conn.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone()
            if not mat:
                return None

            conn.execute(
                "UPDATE materials SET inventory_qty = inventory_qty + ? WHERE id = ?",
                (amt, material_id),
            )
            conn.execute(
                """
                UPDATE tracking_goals
                SET current_qty = current_qty + ?
                WHERE material_id = ?
                """,
                (amt, material_id),
            )
            conn.execute(
                "INSERT INTO loot_events (timestamp, material_id, amount, raw_ocr) VALUES (?, ?, ?, ?)",
                (now, material_id, amt, raw_ocr),
            )

            updated_mat = dict(conn.execute("SELECT * FROM materials WHERE id = ?", (material_id,)).fetchone())
            return {
                "timestamp": now,
                "material_id": material_id,
                "name_en": updated_mat["name_en"],
                "name_it": updated_mat["name_it"],
                "icon_url": updated_mat.get("icon_url", ""),
                "amount": amt,
                "inventory_qty": updated_mat["inventory_qty"],
                "raw_ocr": raw_ocr,
            }

    def get_recent_loot(self, limit: int = 25) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT le.id, le.timestamp, le.material_id, le.amount, le.raw_ocr, m.name_en, m.name_it, m.icon_url
                FROM loot_events le
                JOIN materials m ON m.id = le.material_id
                ORDER BY le.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]
