"""Build ACHIEVED_Data_Items from CMaNGOS classic-db (GPL-3.0): a gear database and where every item comes from.

    .venv\\Scripts\\python -I achieved_build_items.py <ClassicDB_*.sql.gz> [out_dir] [--commit <classic-db commit>] [--classic-only]
        [--fdbapi]   ForeverDB's API answers too (achieved_fdbapi_merge.py): only into out/fdbapi_build/ for now

Gear records get Forever's server values from data/forever_items.json when it's there (see forever_overlay; written by
achieved_items_compare.py --snapshot after `/achieved probe items stats` in game); --classic-only leaves them out.

Source: https://github.com/cmangos/classic-db (Full_DB/ClassicDB_1_12_1_*.sql.gz). The output addon is GPL-3.0 like its
source and ships this script and achieved_build_loot.py (tools/; the loot rules live there) and classic-db's LICENSE.md.
Its values are Classic's; Forever may differ, and ACHIEVED labels them "Classic data". Separate from ACHIEVED_Data_Loot
so item tooltips and the Gear page don't load the full loot tables.

Output (two data domains in one Data.lua, format 1, fields joined by "|", empty field = nil):
  gear[itemID]    = class | subclass | slot | quality | ilvl | req | classes | races | bonding | set | armor | dps | speed | stats
                    | forever | name
                    forever: 1 when the values are Forever's server's (forever_overlay); name: only for items new in
                    Forever (Classic's names come from the client or QuestieDB).
                    weapons (class 2) and armor (class 4) with an equip slot only. classes/races: the bit masks, empty when
                    any may use it. dps in tenths, speed in ms. stats: "type=value,..." in decimal (values may be negative).
  itemsrc[itemID] = drops | dropN | world | vendors | quests | objects | objectN | containers | pickpocket | starts
                    | dropsBy | rep | zones
                    drops/objects: the TOP_N best sources as "gap=chance" (ids ascending, base 36, chance in thousandths
                    of a percent like ACHIEVED_Data_Loot); dropN/objectN: how many there are in all. world: 1 when the
                    item is in a shared loot list used by more than SHARED creature tables (a world drop).
                    vendors/quests/containers/pickpocket: IdSet bodies (no "1:" prefix) of npcs, quests (rewards, incl.
                    choices), container items and creatures you can pick it from. starts: the quest the item starts.
  classic         no records; indexes.ids = { creature = IdSet, item = IdSet, quest = IdSet }: every id Classic has, so
                  ACHIEVED can mark what's new in Forever (an id missing from these sets). Also companion = IdSet:
                  items that may be companion pets (see companion_candidates); the game says which are; and
                  unobtainable = IdSet: gear no player can have (see unobtainable_gear).
  tame[npcID]     = family | minLevel | maxLevel | rank | name: beasts a hunter can tame (CreatureTypeFlags 1).
  cooking[spellID] = item | skill | source | reagents | name: every Classic cooking recipe by its craft spell (the id
                    the profession window and UNIT_SPELLCAST_SUCCEEDED use). item: the food it makes; skill: the
                    cooking skill it needs; source: 0 = a trainer teaches it, else the recipe item; reagents:
                    "itemID:count,..." in decimal; name: the spell's (English) name. From npc_trainer(_template) rows
                    of skill 185 and recipe items (class 9, subclass 5): their spell teaches (effect 36) the craft
                    spell, which creates (effect 24) the item.
  recipe[spellID] = skill | req | source | item | name: the other professions' recipes (alchemy, blacksmithing,
                    enchanting, engineering, leatherworking, tailoring, first aid, smelting) the same way: skill = the
                    profession's skill line id, req the skill it needs, source 0 = trainer else the recipe item, item
                    the item made (0 for an enchant, effect 53), name the spell's English name. What the game says
                    you know (IsPlayerSpell on the craft spell) backfills ACHIEVED's recipe lists.
                    Since 2026-11-18 (the Cooking page's design for every profession) also reagents | kind | slot |
                    spec | focus | tools | level | quality: reagents as for cooking; kind = the profession's own type
                    (recipe_kind: potion/elixir/flask..., plate/mail/axe..., weapon/bracer... for enchants); slot =
                    the made item's InventoryType (gear); spec = the specialization spell it needs (the recipe item's
                    requiredspell or the trainer row's ReqAbility: Armorsmith, Dragonscale, Gnomish ...); focus = the
                    spell focus it is made at (RequiresSpellFocus: 1 Anvil, 3 Forge, 663 Alchemy Lab ...); tools =
                    the tool items it needs (Totem1/2); level and quality = the made item's required level and
                    quality. Cooking's records got focus and tools the same day.
"""
import pathlib
import json
import re
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import achieved_build_loot as loot  # noqa: E402
import achieved_schema as schema  # noqa: E402  (every domain's field list)
from achieved_build_data import pack_ids, unpack_ids  # noqa: E402

TABLES = ("creature_template", "creature_loot_template", "reference_loot_template", "item_template", "npc_vendor",
          "npc_vendor_template",
          "quest_template", "gameobject_template", "gameobject_loot_template", "item_loot_template",
          "pickpocketing_loot_template", "spell_template", "npc_trainer", "npc_trainer_template", "creature",
          "creature_questrelation", "creature_involvedrelation", "pet_familystats", "areatrigger_teleport",
          "game_event", "game_event_creature", "game_event_quest",
          # (2026-12-10, npcroam) patrol paths, spawns shared by several creatures, spawn pools
          "creature_movement", "creature_movement_template", "creature_spawn_entry", "pool_creature",
          "pool_creature_template", "pool_template",
          # (2026-12-11, data_implementation.md 2.7) what an item disenchants into; items quests send in the mail
          "disenchant_loot_template", "mail_loot_template",
          # (2026-12-12, 2.9) reputation for kills, on the Database's creature pages
          "creature_onkill_reputation")
TOP_N = 5
SHARED = 10  # a reference used by more loot tables than this is a world-drop list, not one creature's loot
# A drop's own zones (2026-11-19, the user's ask: Current Zone and zone mode listed every drop of a zone's creatures,
# world drops and trade goods that drop everywhere included; devenv/achieved_zone_drops_audit.py measured it against
# AllTheThings' curated ZONE_DROPS): the zones its creatures live in when there are at most ZONE_MAX, else only the
# zones holding at least ZONE_SHARE of them. 8,757 zone drops -> 2,072, ATT's recall 67 % -> 63 % (build 1.60.1.70959).
ZONE_MAX, ZONE_SHARE = 3, 0.3
ZONE_BUILD = "1.60.1.70959"  # the client tables the zone rectangles come from (wago.tools, cached in out/wago)
MAX_DEPTH = 3
CHEST_TYPES = {3, 25}  # gameobject types whose data1 is a loot id: chests (also ore and herb nodes), fishing holes
STAT_COLUMNS = [(f"stat_type{i}", f"stat_value{i}") for i in range(1, 11)]
RES = {"holy_res": 101, "fire_res": 102, "nature_res": 103, "frost_res": 104, "shadow_res": 105, "arcane_res": 106}


def read_dump(path: pathlib.Path) -> dict:
    loot_tables = loot.TABLES
    loot.TABLES = TABLES
    try:
        return loot.read_dump(path)
    finally:
        loot.TABLES = loot_tables


def rows_as_dicts(table):
    cols, rows = table
    for r in rows:
        yield dict(zip(cols, r))


def num(v) -> int:
    return int(float(v))


# ------------------------------------------------------------------------------------------- gear
# On-equip spell auras -> our stat codes (200+; the item's own stat_type ids stay below 200). Classic keeps spell damage,
# healing, attack power, crit, hit, mp5 and defense on equip spells, not in stat_type columns.
SPELL_ALL = 126  # school mask of every magic school (127 with physical)
EQUIP_AURAS = {13: 200, 135: 201, 99: 202, 124: 203, 52: 204, 57: 205, 71: 205, 54: 206, 55: 207, 85: 208, 49: 210, 47: 211,
               51: 212}
DEFENSE_SKILL = 95  # aura 30 (skill) on the defense skill -> 209


def equip_effects(data) -> dict:
    """spell id -> {stat code: value} for the auras gear uses. Aura 13 on one school only -> 214 (school damage)."""
    out = {}
    cols_rows = data.get("spell_template")
    if not cols_rows:
        return out
    for r in rows_as_dicts(cols_rows):
        eff = {}
        for i in (1, 2, 3):
            aura = num(r.get(f"EffectApplyAuraName{i}") or 0)
            value = num(r.get(f"EffectBasePoints{i}") or 0) + 1
            misc = num(r.get(f"EffectMiscValue{i}") or 0)
            code = EQUIP_AURAS.get(aura)
            if aura == 13 and misc not in (SPELL_ALL, SPELL_ALL + 1):
                code = 214 if misc else None
            if aura == 85 and misc != 0:
                code = None  # regen of rage/energy, not mana
            if aura == 30:
                code = 209 if misc == DEFENSE_SKILL else None
            if code and value > 0:
                eff[code] = eff.get(code, 0) + value
        if eff:
            out[num(r["Id"])] = eff
    return out


def gear_records(data) -> dict:
    out = {}
    effects = equip_effects(data)
    for r in rows_as_dicts(data["item_template"]):
        cls, slot = num(r["class"]), num(r["InventoryType"])
        if cls not in (2, 4) or slot <= 0:
            continue
        stats = {}
        for t, v in STAT_COLUMNS:
            st, sv = num(r[t]), num(r[v])
            if sv:
                stats[st] = stats.get(st, 0) + sv
        for col, code in RES.items():
            if num(r[col]):
                stats[code] = num(r[col])
        for i in range(1, 6):  # on-equip spells (trigger 1)
            if num(r.get(f"spelltrigger_{i}") or 0) == 1:
                for code, v in effects.get(num(r.get(f"spellid_{i}") or 0), {}).items():
                    stats[code] = stats.get(code, 0) + v
        delay = num(r["delay"])
        dps = ""
        if cls == 2 and delay > 0:
            dmg = sum((float(r[f"dmg_min{i}"]) + float(r[f"dmg_max{i}"])) / 2 for i in range(1, 6))
            dps = str(round(dmg / (delay / 1000) * 10)) if dmg else ""
        mask = lambda v: "" if num(v) in (-1, 0) else str(num(v))  # noqa: E731
        fields = [str(cls), str(num(r["subclass"])), str(slot), str(num(r["Quality"])), str(num(r["ItemLevel"])),
                  str(num(r["RequiredLevel"])) if num(r["RequiredLevel"]) else "", mask(r["AllowableClass"]),
                  mask(r["AllowableRace"]), str(num(r["bonding"])) if num(r["bonding"]) else "",
                  str(num(r["itemset"])) if num(r["itemset"]) else "", str(num(r["armor"])) if num(r["armor"]) else "",
                  dps, str(delay) if cls == 2 and delay else "",
                  ",".join(f"{k}={v}" for k, v in sorted(stats.items()))]
        while fields and fields[-1] == "":
            fields.pop()
        out[num(r["entry"])] = "|".join(fields)
    return out


# ------------------------------------------------------------------------------------------- sources
def fold(table: dict, refs: dict, ref_users: dict, p0: float = 1.0, depth: int = 1, out=None, world=None):
    """One resolved loot table -> ({item: chance 0..1}, {items in shared lists}). Private references are folded in
    like ACHIEVED's Loot.lua does; shared ones (world-drop lists) only mark their items as world drops."""
    out = {} if out is None else out
    world = set() if world is None else world
    for bucket in ("drops", "quest"):
        for item, chance in table[bucket].items():
            out[item] = max(out.get(item, 0), p0 * chance / 100)
    if depth > MAX_DEPTH:
        return out, world
    for ref, chance in table["refs"].items():
        sub = refs.get(ref)
        if not sub:
            continue
        if ref_users.get(ref, 0) > SHARED:
            mark_world(ref, refs, world, depth)
            continue
        rolls = table["rolls"].get(ref, 1)
        p = p0 * chance / 100
        inner, _ = fold(sub, refs, ref_users, 1.0, depth + 1, {}, world)
        for item, q in inner.items():
            out[item] = max(out.get(item, 0), p * (1 - (1 - q) ** rolls))
    return out, world


def mark_world(ref, refs, world, depth):
    sub = refs.get(ref)
    if not sub or depth > MAX_DEPTH + 1:
        return
    world.update(sub["drops"]), world.update(sub["quest"])
    for inner in sub["refs"]:
        mark_world(inner, refs, world, depth + 1)


def vendor_pairs(data):
    """(creature entry, item) for everything a vendor sells: its own npc_vendor rows and the npc_vendor_template its
    creature_template points to (VendorTemplateId). 2026-11-18, the user's recorder: Kharanos' Kreg Bilmn and Golorn
    Frostbeard sell from templates, and their goods had no vendor here (118 vendors, 164 template rows)."""
    for r in rows_as_dicts(data["npc_vendor"]):
        yield num(r["entry"]), num(r["item"])
    by_template = {}
    for r in rows_as_dicts(data.get("npc_vendor_template") or ([], [])):
        by_template.setdefault(num(r["entry"]), []).append(num(r["item"]))
    if by_template:
        for r in rows_as_dicts(data["creature_template"]):
            for item in by_template.get(num(r.get("VendorTemplateId") or 0), ()):
                yield num(r["Entry"]), item


def faction_ids(build: str) -> dict:
    """{faction name: id} from the client's Faction table (ForeverDB names its reputation rewards' factions); {} offline"""
    import achieved_dbcache as dbcache
    try:
        table = dbcache.shipped("Faction", build)
    except Exception as e:
        print(f"No Faction table for {build} ({e}): ForeverDB's reputation rewards stay out", file=sys.stderr)
        return {}
    out = {}
    for k, r in sorted(table.items(), key=lambda x: int(x[0])):
        out.setdefault(r.get("Name_lang"), int(k))
    return out


def fdb_counts() -> dict:
    return {"vendors": 0, "rep": 0, "drops": 0, "dropsBy": 0, "containers": 0, "objects": 0, "ambiguous": 0,
            "unknown": 0, "rareDrops": 0, "bossLoot": 0, "questDropsBy": 0, "questObjects": 0, "recipeDropsBy": 0,
            "recipeDropKnown": 0, "recipeDropNone": 0, "recipeDropMany": 0}


RECIPE_DROP_CHANCE = re.compile(r"\s+\d+(\.\d+)?%$")  # "Bazzalan 0.04%" -> "Bazzalan"
RECIPE_DROP_NPC = re.compile(r"NPC (\d+)")
FDB_SOURCE_COUNTS = fdb_counts()  # what ForeverDB's item facts added on the last build (printed by build())


def zone_rects(build: str) -> list:
    """[(map, x0, x1, y0, y1, uiMap)] of the client's zone-type UiMaps (UiMap.Type 3) in world coordinates, smallest
    first (a spawn goes to the smallest zone around it). [] without the tables (offline, not cached)."""
    import achieved_dbcache as dbcache
    try:
        kinds = {k: num(r["Type"]) for k, r in dbcache.shipped("UiMap", build).items()}
        rows = dbcache.shipped("UiMapAssignment", build)
    except Exception as e:  # offline, not cached
        print(f"No UiMap tables for {build} ({e}): drops get no zones", file=sys.stderr)
        return []
    rects = []
    for r in rows.values():
        ui = num(r["UiMapID"])
        if kinds.get(ui) != 3 or str(r["OrderIndex"]) != "0" or str(r["WMOGroupID"]) != "0":
            continue
        x0, y0, x1, y1 = (float(r[k]) for k in ("Region_0", "Region_1", "Region_3", "Region_4"))
        rects.append((num(r["MapID"]), min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1), ui,
                      abs(x1 - x0) * abs(y1 - y0)))
    rects.sort(key=lambda z: z[6])
    return [z[:6] for z in rects]


# (2026-12-10) the client's terrain (achieved_terrain.py): which zone a point is in where zone rectangles overlap (the
# self test put Gruff Swiftbite, on Elwynn's border with Westfall, in Westfall). Off until a build's main() turns it
# on, so tests and other callers stay offline: None = by rectangles only, smallest first, as before.
TERRAIN = [None]
_RECTS = []
HINT_COUNTS = {"spots": 0, "hinted": 0}


def use_terrain() -> bool:
    """Read the client's terrain for this run (out/terrain caches it per client build); False when it can't be read"""
    import achieved_terrain
    TERRAIN[0] = achieved_terrain.load(ZONE_BUILD)
    if TERRAIN[0] is not None:
        print(f"Zones by the client's terrain: {', '.join(f'map {m} {len(g)} tiles' for m, g in TERRAIN[0].grids.items())}")
    return TERRAIN[0] is not None


def _zone_rects() -> list:
    if not _RECTS:
        _RECTS.append(zone_rects(ZONE_BUILD))
    return _RECTS[0]


def zone_at(rects: list, m: int, x: float, y: float):
    """The zone uiMap a world point is in: the terrain's answer, else the smallest zone rectangle holding it, else None"""
    t = TERRAIN[0]
    ui = t.zone(m, x, y) if t is not None else None
    if ui:
        return ui
    for z in rects:
        if z[0] == m and z[1] <= x <= z[2] and z[3] <= y <= z[4]:
            return z[5]
    return None


def spawn_hint(m: int, x: float, y: float) -> str:
    """"@uiMap" for a spot that lies in two or more zone rectangles (ACHIEVED's Where.Place can't tell which zone it
    is then; the terrain can), "" otherwise or without the terrain"""
    t = TERRAIN[0]
    if t is None:
        return ""
    over = [z[5] for z in _zone_rects() if z[0] == m and z[1] <= x <= z[2] and z[3] <= y <= z[4]]
    if len(over) < 2:
        return ""
    ui = t.zone(m, x, y)
    return f"@{ui}" if ui in over else ""


def hint_spots(text: str) -> str:
    """A spawn or spot list ("0:-1234:567;-1240:580;1:...", the map written or carried over from the spot before) with
    spawn_hint after each spot: "0:-9931:573@1429". Unchanged without the terrain."""
    if TERRAIN[0] is None or not text:
        return text
    out, last = [], None
    for tok in text.split(";"):
        p = tok.split(":")
        try:
            if len(p) == 3:
                last = int(p[0])
                m, x, y = last, int(p[1]), int(p[2])
            elif len(p) == 2 and last is not None:
                m, x, y = last, int(p[0]), int(p[1])
            else:
                out.append(tok)
                continue
        except ValueError:
            out.append(tok)
            continue
        hint = spawn_hint(m, x, y)
        HINT_COUNTS["spots"] += 1
        HINT_COUNTS["hinted"] += bool(hint)
        out.append(tok + hint)
    return ";".join(out)


def creature_zones(data, rects: list) -> dict:
    """{creature: {uiMap}} from every spawn in classic-db's `creature` table (zone_at: by the terrain when it's on)"""
    out = {}
    for r in rows_as_dicts(data["creature"]):
        ui = zone_at(rects, num(r["map"]), float(r["position_x"]), float(r["position_y"]))
        if ui:
            out.setdefault(num(r["id"]), set()).add(ui)
    return out


def drop_zones(creatures, zones_of: dict) -> set:
    """The zones a drop belongs to: every zone its creatures live in when there are at most ZONE_MAX, else the zones
    holding at least ZONE_SHARE of its placed creatures."""
    per, placed = {}, 0
    for c in creatures:
        zs = zones_of.get(c)
        if zs:
            placed += 1
            for z in zs:
                per[z] = per.get(z, 0) + 1
    if len(per) <= ZONE_MAX:
        return set(per)
    return {z for z, n in per.items() if n / placed >= ZONE_SHARE}


ONLY_COUNT = [0]  # items with an `only` zone in the last build (printed)


def mail_ways(data) -> dict:
    """{item: {"mailq:<quest>", ...} or {"mail"}} from mail_loot_template (2026-12-11, 2.7): a mail template a quest
    sends names that quest; one no quest sends is "mail"."""
    if not (data.get("mail_loot_template") or ([],))[0]:  # (a dump without the table: no columns)
        return {}
    senders = {}
    for r in rows_as_dicts(data["quest_template"]):
        tpl = num(r.get("RewMailTemplateId") or 0)
        if tpl:
            senders.setdefault(tpl, set()).add(num(r["entry"]))
    out = {}
    for tpl, item, _chance, _group, minref, _maxcount in loot.numeric_rows(data["mail_loot_template"]):
        if minref < 0 or item <= 0:
            continue
        codes = out.setdefault(item, set())
        codes.update(f"mailq:{q}" for q in senders.get(tpl, ())) if tpl in senders else codes.add("mail")
    return out


def disenchant_records(data) -> tuple[dict, dict]:
    """(2026-12-11, data_implementation.md 2.7) ({disenchant table: "item:chance:min:max,..."}, {item: table}).
    Chances in hundredths of a percent (resolve's group rules: a group's 0 shares what's left); counts from the rows."""
    rows = list(loot.numeric_rows(data["disenchant_loot_template"]))         if (data.get("disenchant_loot_template") or ([],))[0] else []
    counts = {(e, i): (max(1, mr), max(1, mx, mr)) for e, i, _c, _g, mr, mx in rows if mr >= 0}
    tables = {}
    for entry, t in loot.resolve(rows).items():
        parts = []
        for item, chance in sorted(t["drops"].items(), key=lambda kv: (-kv[1], kv[0])):
            lo, hi = counts.get((entry, item), (1, 1))
            parts.append(f"{item}:{round(chance * 100)}:{lo}:{hi}")
        if parts:
            tables[entry] = ",".join(parts)
    items = {}
    for r in rows_as_dicts(data["item_template"]):
        de = num(r.get("DisenchantID") or 0)
        if de and de in tables:
            items[num(r["entry"])] = de
    return tables, items
def suffix_records(client: dict | None) -> tuple[dict, dict, dict]:
    """(2026-12-12, data_implementation.md 2.7) Random suffixes from Forever's client (achieved_dbcache.random_suffixes,
    in forever_client_items.json's "suffixes"): ({pool: list ids as an IdSet body}, {list: "name|stats|de"},
    {item: pool}). Items with the same lists share a pool, numbered by the lowest item id that has it (stable while
    that item keeps its lists). stats = "stat:share,..." (the share of the item's stat budget, in 1/10000)."""
    s = (client or {}).get("suffixes") or {}
    pools_of = {int(i): tuple(v) for i, v in (s.get("pools") or {}).items()}
    key_of = {}
    for item in sorted(pools_of):
        key_of.setdefault(pools_of[item], item)
    pools = {key: pack_ids(lists)[2:] for lists, key in key_of.items()}
    lists = {}
    for lid, e in (s.get("lists") or {}).items():
        stats = ",".join(f"{st}:{share}" for st, share in e.get("stats") or ())
        lists[int(lid)] = "|".join((e["name"].replace("|", "/"), stats, (e.get("de") or "").replace("|", "/"))).rstrip("|")
    return pools, lists, {item: key_of[p] for item, p in pools_of.items()}


# itemsrc's `ways` (2026-12-09): the closed set of codes achieved_att_read.way_of writes; anything else stays out, so
# no free text can ride along into a shipped file
# (2026-12-11, 2.7) classic-db's mailed items: "mailq:<quest>" (the quest that sends it), "mail" (another sender)
WAY_CODE = re.compile(r"^(?:bm|promo:[A-Z0-9_?]+|mail:[A-Z0-9_]+|event:[A-Z0-9_]+|reward:\d+|mailq:\d+|mail)$")
# collect's `past` (2026-12-09): the codes made from ATT's Classic data (achieved_att_classic.py), nothing else
PAST_CODE = re.compile(r"^(?:nyi|removed:\d+\.\d+\.\d+|added:\d+\.\d+\.\d+)$")
ATT_CLASSIC = HERE / "data" / "att_classic.json"
HOWTO = HERE / "data" / "howto_notes.json"  # (2026-12-09) hand-written notes, our own text: achieved_howto.py


def collect_past(collect: dict, sources: dict, crafted: set, classic: dict) -> int:
    """(2026-12-09) For a mount or companion record nobody names a source for (ForeverDB's collect, our item sources, a
    profession), ATT's Classic history of its item as collect's 5th field `past`: removed in a patch, added after
    Classic, else never implemented. In place; the count of records that got one."""
    nyi = set(classic.get("nyi") or [])
    removed, added = classic.get("removed") or {}, classic.get("added") or {}
    n = 0
    for spell, packed in collect.items():
        f = packed.split("|")
        item = int(f[1]) if f[1].isdigit() else None
        if f[2] or not item or item in crafted or (sources.get(item) or "").strip("|"):
            continue
        code = (f"removed:{removed[str(item)]}" if str(item) in removed else
                f"added:{added[str(item)]}" if str(item) in added else "nyi" if item in nyi else None)
        if code and PAST_CODE.match(code):
            collect[spell] = "|".join((f + [""] * 4)[:4] + [code])
            n += 1
    return n


def only_zone(creatures, zones_of: dict, att_places: dict) -> int | None:
    """A zone's own drop (2026-11-22, the user's ask: "zone drops" = items several creatures drop, all of them in this
    zone): the one uiMap every creature dropping it lives in, when there are at least two creatures and each is placed
    (a Classic spawn, else ATT's coordinates). A creature inside an instance has no zone: such an item has none."""
    if len(creatures) < 2:
        return None
    found = set()
    for c in creatures:
        zs = zones_of.get(c) or att_places.get(c)
        if not zs:
            return None
        found |= zs
        if len(found) > 1:
            return None
    return next(iter(found)) if found else None


# (2026-12-12, data_implementation.md 2.9) {object: {item: chance}}: every object's items, kept by source_records before
# itemsrc keeps only each item's TOP_N objects (achieved_npc_use.object_use)
OBJECT_ITEMS = {}


def source_records(data, att: dict | None = None, fdb: dict | None = None, factions: dict | None = None,
                   client: dict | None = None, wiki: dict | None = None) -> dict:
    gear = loot.gear_ids(data)  # (the rows classic-db lists wrongly: achieved_build_loot.plausible)
    refs = loot.resolve(loot.plausible(loot.numeric_rows(data["reference_loot_template"]), gear)[0])
    creature_loot = loot.resolve(loot.plausible((r for r in loot.numeric_rows(data["creature_loot_template"]) if r[0] != 0),
                                                gear)[0])
    object_loot = loot.resolve(loot.numeric_rows(data["gameobject_loot_template"]))
    item_loot = loot.resolve(loot.numeric_rows(data["item_loot_template"]))
    pick_loot = loot.resolve(loot.numeric_rows(data["pickpocketing_loot_template"]))
    ref_users = {}
    for tables in (creature_loot, object_loot, item_loot, pick_loot, refs):
        for t in tables.values():
            for ref in t["refs"]:
                ref_users[ref] = ref_users.get(ref, 0) + 1

    src = {}
    OBJECT_ITEMS.clear()

    def entry(item):
        return src.setdefault(item, {"drops": {}, "objects": {}, "vendors": set(), "quests": set(), "containers": set(),
                                     "pickpocket": set(), "world": False, "starts": 0,
                                     "dropsBy": set(), "rep": {}, "ways": set()})

    folded = {}
    for lid, t in creature_loot.items():
        folded[lid] = fold(t, refs, ref_users)
    for r in rows_as_dicts(data["creature_template"]):
        creature, lid, pid = num(r["Entry"]), num(r["LootId"]), num(r["PickpocketLootId"])
        if lid and lid in folded:
            chances, world = folded[lid]
            for item, c in chances.items():
                e = entry(item)
                e["drops"][creature] = max(e["drops"].get(creature, 0), c)
            for item in world:
                entry(item)["world"] = True
        if pid and pid in pick_loot:
            chances, _ = fold(pick_loot[pid], refs, ref_users)
            for item in chances:
                entry(item)["pickpocket"].add(creature)
    for r in rows_as_dicts(data["gameobject_template"]):
        if num(r["type"]) not in CHEST_TYPES:
            continue
        lid = num(r["data1"])
        if lid and lid in object_loot:
            chances, world = fold(object_loot[lid], refs, ref_users)
            for item, c in chances.items():
                e = entry(item)
                e["objects"][num(r["entry"])] = max(e["objects"].get(num(r["entry"]), 0), c)
            for item in world:
                entry(item)["world"] = True
    for container, t in item_loot.items():
        chances, _ = fold(t, refs, ref_users)
        for item in chances:
            entry(item)["containers"].add(container)
    for npc, item in vendor_pairs(data):
        entry(item)["vendors"].add(npc)
    reward_cols = [f"RewChoiceItemId{i}" for i in range(1, 7)] + [f"RewItemId{i}" for i in range(1, 5)]
    for r in rows_as_dicts(data["quest_template"]):
        for col in reward_cols:
            item = num(r[col])
            if item:
                entry(item)["quests"].add(num(r["entry"]))
    # AllTheThings' Forever data: what its vendors sell and what its quests reward (no drop chances: its drops stay
    # out, a chance-less drop would read as 0 %)
    for npc, items in (att or {}).get("vendors", {}).items():
        for item in items:
            entry(int(item))["vendors"].add(int(npc))
    for quest, items in (att or {}).get("rewards", {}).items():
        for item in items:
            entry(int(item))["quests"].add(int(quest))
    # (2026-12-09) ATT's other ways (the Black Market, promotions, a holiday's rewards and mail, an instance's rewards):
    # codes only, the addon words them (achieved_att_read.way_of)
    for item, codes in (att or {}).get("ways", {}).items():
        entry(int(item))["ways"].update(c for c in codes if WAY_CODE.match(c))
    # (2026-12-11, data_implementation.md 2.7) items sent in the mail: by a quest (quest_template.RewMailTemplateId),
    # else by something classic-db doesn't name here (events, scripts)
    for item, codes in mail_ways(data).items():
        entry(item)["ways"].update(c for c in codes if WAY_CODE.match(c))
    # drops without a chance (PLAN.md item 6): ATT's creatures' items, ForeverDB's bosses' items its players saw drop
    # but didn't count; only where no chance is known for that creature
    for table in ((att or {}).get("drops") or {}, (fdb or {}).get("seenBy") or {}):
        for npc, items in table.items():
            for item in items:
                e = entry(int(item))
                if int(npc) not in e["drops"]:
                    e["dropsBy"].add(int(npc))
    for r in rows_as_dicts(data["item_template"]):
        if num(r["startquest"]):
            entry(num(r["entry"]))["starts"] = num(r["startquest"])
    fdb_item_sources(data, att, fdb, factions or {}, src, entry, client)
    # (2026-12-09) warcraft.wiki.gg, last: its creatures' drops (no chance), its vendors' goods, the item that starts a
    # quest; only where the other sources didn't already say so (achieved_wiki_apply.item_sources)
    if wiki:
        import achieved_wiki_apply as wiki_of
        names = {num(r["entry"]): r.get("name") or "" for r in rows_as_dicts(data["item_template"])}
        ws = wiki_of.item_sources(wiki, names)
        for npc, items in ws["drops"].items():
            for item in items:
                e = entry(item)
                if npc not in e["drops"] and npc not in e["dropsBy"]:
                    e["dropsBy"].add(npc)
                    WIKI_COUNTS["drops"] += 1
        for npc, items in ws["sells"].items():
            for item in items:
                e = entry(item)
                if npc not in e["vendors"]:
                    e["vendors"].add(npc)
                    WIKI_COUNTS["vendors"] += 1
        for item, quest in ws["starts"].items():
            e = entry(item)
            if not e["starts"]:
                e["starts"] = quest
                WIKI_COUNTS["starts"] += 1

    out = {}
    zones_of = creature_zones(data, zone_rects(ZONE_BUILD)) if "creature" in data else {}
    # creatures ATT places (Forever's own, without a Classic spawn): their uiMap (2026-11-22, `only`)
    att_places = {int(n): {c[2]} for n, c in ((att or {}).get("npcs") or {}).items() if len(c) > 2 and c[2]}
    recipe_items = {num(r["entry"]) for r in rows_as_dicts(data["item_template"]) if num(r["class"]) == 9}
    # gear (2026-11-14, the Gear page's recommendations): its vendors and its quest givers get places too
    gear_items = {num(r["entry"]) for r in rows_as_dicts(data["item_template"])
                  if num(r["class"]) in (2, 4) and num(r["InventoryType"]) > 0}
    recipe_items_or_gear = recipe_items | gear_items
    for item in recipe_items:
        e = src.get(item)
        if e:
            DROPPERS.update(k for k, _ in sorted(e["drops"].items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_N])
    for item, e in src.items():
        for obj, c in e["objects"].items():  # (2026-12-12, 2.9: what each object holds, all of it, for objuse)
            OBJECT_ITEMS.setdefault(obj, {})[item] = c

        def top(d):
            best = sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_N]
            return loot.pack_values({k: loot.thousandths(v * 100) for k, v in best})

        def ids(s):
            return pack_ids(s)[2:] if s else ""

        fields = [top(e["drops"]), str(len(e["drops"])) if len(e["drops"]) > TOP_N else "", "1" if e["world"] else "",
                  ids(e["vendors"]), ids(e["quests"]), top(e["objects"]),
                  str(len(e["objects"])) if len(e["objects"]) > TOP_N else "", ids(e["containers"]),
                  ids(e["pickpocket"]), str(e["starts"]) if e["starts"] else "", ids(e["dropsBy"]),
                  ",".join(f"{f}:{r}" for f, r in sorted(e["rep"].items())),
                  ids(drop_zones(e["drops"], zones_of)) if e["drops"] and not e["world"] else ""]
        only = only_zone(set(e["drops"]) | e["dropsBy"], zones_of, att_places) if not e["world"] else None
        fields.append(str(only) if only else "")
        if only:
            ONLY_COUNT[0] += 1
        fields.append(",".join(sorted(e["ways"])))
        while fields and fields[-1] == "":
            fields.pop()
        if fields:
            out[item] = "|".join(fields)
    return out


# Where ForeverDB's named drop matches several creatures and ForeverDB's team told us which one they mean (item ->
# creature). 2026-12-11, by mail: Sand Crawler Meat's "Shore Crawler" is Forever's 256807, not Classic's 1216.
FDB_DROP_PICK = {268345: 256807}


def fdb_item_sources(data, att, fdb, factions: dict, src: dict, entry, client: dict | None = None) -> None:
    """ForeverDB's item facts (PLAN.md F1, 2026-11-19; achieved_fdb_read: "sold", "itemFacts"), into src in place:
    - its vendors (NPCs.lua: Forever's vendors too) join the item's vendors;
    - reputation rewards: e["rep"][faction id] = the rank (4 Neutral .. 8 Exalted), the faction by the client's name;
    - a drop it names (its likeliest source, by name) where we list no drop at all: the name matched to a creature
      (classic-db's, ATT's and ForeverDB's names; only when the name means one creature), with ForeverDB's chance
      when it has one, else as "chance unknown" (dropsBy); a name that is no creature: a container item (the client's
      item names: Lockboxes, Box of Supplies ...) or a chest with ForeverDB's chance. Ambiguous names stay out.
    - a name that is neither (ForeverDB's "a creature in Forever"; 2026-12-04: 0.84.0 relabelled 262889 so and its only
      source went): the creatures ForeverDB's boss counts (Loot.lua, `loot`) saw drop it, as "chance unknown"."""
    counts = FDB_SOURCE_COUNTS
    counts.update(fdb_counts())
    if not fdb:
        return
    for item, npcs in (fdb.get("sold") or {}).items():
        e = entry(int(item))
        for npc in npcs:
            if int(npc) not in e["vendors"]:
                e["vendors"].add(int(npc))
                counts["vendors"] += 1
    by_name = {}
    for r in rows_as_dicts(data["creature_template"]):
        by_name.setdefault(str(r.get("Name") or ""), set()).add(num(r["Entry"]))
    for npc, n in (att or {}).get("names", {}).items():
        by_name.setdefault(str(n[0]), set()).add(int(npc))
    for npc, name in (fdb.get("names") or {}).items():
        by_name.setdefault(str(name), set()).add(int(npc))
    # (the leftovers, 2026-11-19) what players saw a rare drop in Forever (Rares.lua), with its chance; only where we list
    # no chance for that rare
    for npc, r in (fdb.get("rares") or {}).items():
        for item, pct in (r.get("loot") or {}).items():
            e = entry(int(item))
            if int(npc) in e["drops"]:
                continue
            if float(pct) > 0:
                e["drops"][int(npc)] = float(pct) / 100
                counts["rareDrops"] += 1
            elif int(npc) not in e["dropsBy"]:
                e["dropsBy"].add(int(npc))
                counts["rareDrops"] += 1
    counted_by = {}  # item -> the creatures ForeverDB's boss counts saw drop it
    for npc, items in (fdb.get("loot") or {}).items():
        for it in items:
            counted_by.setdefault(int(it), set()).add(int(npc))
    item_names, object_names = {}, {}
    for r in rows_as_dicts(data["item_template"]):
        item_names.setdefault(str(r.get("name") or ""), set()).add(num(r["entry"]))
    for iid, c in (client or {}).get("items", {}).items():
        if c.get("name"):
            item_names.setdefault(str(c["name"]), set()).add(int(iid))
    for r in rows_as_dicts(data["gameobject_template"]):
        if num(r["type"]) in CHEST_TYPES:
            object_names.setdefault(str(r.get("name") or ""), set()).add(num(r["entry"]))
    for item, facts in (fdb.get("itemFacts") or {}).items():
        item = int(item)
        for name, rank in facts.get("rep") or []:
            fid = factions.get(name)
            if fid:
                e = entry(item)
                e["rep"][fid] = min(e["rep"].get(fid, 9), int(rank))
                counts["rep"] += 1
        drop = facts.get("drop")
        if not drop:
            continue
        have = src.get(item)
        if have and (have["drops"] or have["dropsBy"] or have["world"]):
            continue
        ids = by_name.get(drop[0], set())
        if not ids and counted_by.get(item):  # (no creature by that name: the ones its boss counts saw drop it)
            entry(item)["dropsBy"].update(counted_by[item])
            counts["bossLoot"] += 1
            continue
        if not ids:  # not a creature: a container item (Lockbox, Box of Supplies ...) or a chest by its name
            box, chest = item_names.get(drop[0], set()), object_names.get(drop[0], set())
            if len(box) == 1:
                entry(item)["containers"].add(next(iter(box)))
                counts["containers"] += 1
            elif len(chest) == 1 and drop[1] > 0:
                entry(item)["objects"][next(iter(chest))] = drop[1] / 10000
                counts["objects"] += 1
            else:
                counts["ambiguous" if box or chest else "unknown"] += 1
            continue
        if len(ids) > 1 and FDB_DROP_PICK.get(item) in ids:
            ids = {FDB_DROP_PICK[item]}
        if len(ids) != 1:
            counts["ambiguous"] += 1
            continue
        npc = next(iter(ids))
        e = entry(item)
        if drop[1] > 0:
            e["drops"][npc] = drop[1] / 10000
            counts["drops"] += 1
        else:
            e["dropsBy"].add(npc)
            counts["dropsBy"] += 1
    # (2026-12-11, data_implementation.md step 3) where players looted the items that start a quest (QuestForever.lua
    # qfItemSrc): a creature we don't list for the item joins its droppers without a chance (the number is its share of
    # the item's loots, not a chance per kill). An object needs a chance to be shown, which this doesn't give: counted
    # (questObjects) when we lack it, not added.
    for item, by in (fdb.get("questItemSrc") or {}).items():
        e = entry(int(item))
        for key in by:
            kind, i = key[0], int(key[1:])
            if kind == "n" and i not in e["drops"] and i not in e["dropsBy"]:
                e["dropsBy"].add(i)
                counts["questDropsBy"] += 1
            elif kind == "o" and i not in e["objects"]:
                counts["questObjects"] += 1
    # (2026-12-11, step 4) Recipes.lua's recipeInfo `dr`: up to three of a recipe item's droppers by name (ForeverDB
    # calls them Classic data), parts like "Bazzalan 0.04%" (a chance, not kept) or "world drop (level 11-37
    # creatures)" (skipped). Only for a recipe item we know no drop of at all: it summarizes the Classic data we read
    # whole from classic-db, and for a world drop it names three creatures of hundreds (measured 2026-12-11: every
    # recipe item it would have changed had a drop source already, and 470 such names would have pinned world drops
    # to a few creatures). A name that means one creature joins the item's droppers, chance unknown; the build prints
    # how many names matched none (an object, or a renamed creature) or several. A jump there: ForeverDB renamed
    # creatures or changed the field (DAILY.md step 2).
    for f in (fdb.get("recipes") or {}).values():
        learned = str(f.get("learned") or "")
        if learned[:1] != "i" or not learned[1:].isdigit() or not f.get("drops"):
            continue
        have = src.get(int(learned[1:]))
        if have and (have["drops"] or have["dropsBy"] or have["world"]):
            counts["recipeDropKnown"] += 1
            continue
        e = entry(int(learned[1:]))
        for part in str(f["drops"]).split(", "):
            name = RECIPE_DROP_CHANCE.sub("", part).strip()
            if not name or name.startswith("world drop"):
                continue
            bare = RECIPE_DROP_NPC.fullmatch(name)  # ("NPC 247248": ForeverDB's stand-in for a creature it can't name)
            ids = {int(bare.group(1))} if bare else by_name.get(name, set())
            if len(ids) != 1:
                counts["recipeDropNone" if not ids else "recipeDropMany"] += 1
                continue
            npc = next(iter(ids))
            if npc in e["drops"] or npc in e["dropsBy"]:
                counts["recipeDropKnown"] += 1
            else:
                e["dropsBy"].add(npc)
                counts["recipeDropsBy"] += 1


# ------------------------------------------------------------------------------------------- output
def classic_ids(data) -> dict:
    """Every creature, item and quest id in Classic, as IdSet strings."""
    def ids(table, col):
        return pack_ids(num(r[col]) for r in rows_as_dicts(data[table]))
    return {"creature": ids("creature_template", "Entry"), "item": ids("item_template", "entry"),
            "quest": ids("quest_template", "entry"), "companion": companion_candidates(data),
            "unobtainable": unobtainable_gear(data)}


# Gear no player can have (2026-11-15: "[PH] Brilliant Dawn Hat", item level 100, showed in Gear's Browse): the
# designers' placeholders ([PH]), NPC-only weapons ("Monster - Axe"), test, retired and debug items, and anything that
# asks for a level above the cap. Gear lists these only under "Unobtainable". Checked against the c33f90b dump: 1,107
# items, every one a placeholder, NPC weapon, test or retired item ("^old" was dropped: Old Greatsword is real).
# 2026-11-15 (the user saw "90 Epic Rogue Neck" in Browse, no model): Blizzard's numbered test kits ("90 Epic Warrior
# Helm", "63 Green Warrior Axe"), 118 items; every other gear name starting with a digit already says "Test".
NOT_GEAR = re.compile(r"^\s*\[|^ph\b|^monster\s*-|\btest\b|\bqa\b|deprecated|unused|\bdnd\b|\bdebug\b|^zz"
                      r"|^\d+ (epic|green|blue|rare|purple|white|gr[ae]y|common|uncommon)\b", re.I)
MAX_LEVEL = 60
# 2026-12-03: the client renamed retired items "OLDRecruit's Belt", "(OLD)Medium Throwing Knife" (and "... DEPRECATED",
# NOT_GEAR's): case-sensitive, so "Old Greatsword" stays gear
RETIRED = re.compile(r"^\(?OLD(?![a-z])")


def named_unobtainable(gear: dict, client: dict | None = None) -> set:
    """Gear whose current name (the client's, else Classic's) says no player can have it. 2026-12-03: NOT_GEAR only
    saw Classic's names and new items' names, so 204 rows ForeverDB's API calls retired, unused, test or Season of
    Discovery leftovers showed in Gear: the client's renames ("OLD...", "UNUSED - ...", "... test copy") are here."""
    out = set()
    names = (client or {}).get("items") or {}
    for iid, rec in gear.items():
        f = rec.split("|")
        name = (names.get(str(iid)) or {}).get("name") or (f[15] if len(f) > 15 else "")
        if NOT_GEAR.search(name) or RETIRED.search(name):
            out.add(iid)
    return out


def unobtainable_gear(data) -> str:
    return pack_ids(unobtainable_ids(data))


def unobtainable_ids(data) -> list:
    out = []
    for r in rows_as_dicts(data["item_template"]):
        if num(r["class"]) not in (2, 4) or num(r["InventoryType"]) <= 0:
            continue
        if NOT_GEAR.search(str(r.get("name") or "")) or num(r["RequiredLevel"]) > MAX_LEVEL:
            out.append(num(r["entry"]))
    return out


# ------------------------------------------------------------------------------------------- Forever's server values
# 2026-11-15: many items are only an id, icon and slot in Forever's client; levels, stats and effects come from the
# server once something asks (wowforever.wclbox.com/en/yincang). `/achieved probe items stats` asked for every Classic
# weapon and armor piece and the named new ones; `achieved_items_compare.py --snapshot` keeps the answers in
# data/forever_items.json. 2,462 of 9,710 Classic items read differently there (client 1.60.1.70959). forever_overlay lays those values over
# Classic's records and adds the new items, so Gear shows what the game shows.
#
# The client's GetItemStats keys (ITEM_MOD_ and _SHORT dropped) -> our stat codes. Found from that run: ratings stand
# for Classic's percentages at a fixed rate (crit 14 per 1 %, hit 10, dodge 12, parry 15, block 5) and the client
# doesn't tell spell crit or hit from melee; SPELL_POWER is "damage and healing by up to X" (200 and 201 both X);
# ATTACK_POWER is melee and ranged (202 and 203 both X, as Classic writes it with two auras). Resistances come twice
# (RESISTANCE2 and FIRE_RESISTANCE): the named copy is skipped. ACHIEVED's Items.ClientStats mirrors this table.
CLIENT_CODES = {"AGILITY": (3,), "STRENGTH": (4,), "INTELLECT": (5,), "SPIRIT": (6,), "STAMINA": (7,),
                "RESISTANCE1": (101,), "RESISTANCE2": (102,), "RESISTANCE3": (103,), "RESISTANCE4": (104,),
                "RESISTANCE5": (105,), "RESISTANCE6": (106,), "SPELL_POWER": (200, 201), "SPELL_DAMAGE_DONE": (200,),
                "SPELL_HEALING_DONE": (201,), "ATTACK_POWER": (202, 203), "RANGED_ATTACK_POWER": (203,),
                "CRIT_RATING": (204,), "HIT_RATING": (206,), "MANA_REGENERATION": (208,),
                "DEFENSE_SKILL_RATING": (209,), "DODGE_RATING": (210,), "PARRY_RATING": (211,), "BLOCK_RATING": (212,)}
for _school in ("HOLY", "FIRE", "NATURE", "FROST", "SHADOW", "ARCANE"):
    CLIENT_CODES[f"{_school}_DAMAGE_DONE"] = (214,)
RATING = {"CRIT_RATING": 14, "HIT_RATING": 10, "DODGE_RATING": 12, "PARRY_RATING": 15, "BLOCK_RATING": 5}
NOT_STATS = {"RESISTANCE0", "DAMAGE_PER_SECOND", "HOLY_RESISTANCE", "FIRE_RESISTANCE", "NATURE_RESISTANCE",
             "FROST_RESISTANCE", "SHADOW_RESISTANCE", "ARCANE_RESISTANCE"}
EQUIP = {"INVTYPE_HEAD": 1, "INVTYPE_NECK": 2, "INVTYPE_SHOULDER": 3, "INVTYPE_BODY": 4, "INVTYPE_CHEST": 5,
         "INVTYPE_WAIST": 6, "INVTYPE_LEGS": 7, "INVTYPE_FEET": 8, "INVTYPE_WRIST": 9, "INVTYPE_HAND": 10,
         "INVTYPE_FINGER": 11, "INVTYPE_TRINKET": 12, "INVTYPE_WEAPON": 13, "INVTYPE_SHIELD": 14, "INVTYPE_RANGED": 15,
         "INVTYPE_CLOAK": 16, "INVTYPE_2HWEAPON": 17, "INVTYPE_BAG": 18, "INVTYPE_TABARD": 19, "INVTYPE_ROBE": 20,
         "INVTYPE_WEAPONMAINHAND": 21, "INVTYPE_WEAPONOFFHAND": 22, "INVTYPE_HOLDABLE": 23, "INVTYPE_AMMO": 24,
         "INVTYPE_THROWN": 25, "INVTYPE_RANGEDRIGHT": 26, "INVTYPE_QUIVER": 27, "INVTYPE_RELIC": 28}
CLASS_BITS = {"Warrior": 1, "Paladin": 2, "Hunter": 4, "Rogue": 8, "Priest": 16, "Shaman": 64, "Mage": 128,
              "Warlock": 256, "Druid": 1024}
RACE_BITS = {"Human": 1, "Orc": 2, "Dwarf": 4, "Night Elf": 8, "Undead": 16, "Tauren": 32, "Gnome": 64, "Troll": 128}
SNAPSHOT = HERE / "data" / "forever_items.json"
ATT_FILE = HERE / "data" / "att_forever.json"  # achieved_att_read.py: AllTheThings' Forever data (MIT)


def client_codes(st: dict) -> tuple[dict, list]:
    """GetItemStats (keys shortened) -> ({code: value}, [keys we have no code for])."""
    out, unknown = {}, []
    for k, v in st.items():
        if k in NOT_STATS:
            continue
        codes = CLIENT_CODES.get(k)
        if codes is None:
            unknown.append(f"{k}={v:g}")
            continue
        v = round(v / RATING[k], 2) if k in RATING else v
        for code in codes:
            out[code] = out.get(code, 0) + v
    return out, unknown


def stats_text(stats: dict) -> str:
    return ",".join(f"{k}={v:g}" for k, v in sorted(stats.items()) if v)


def mask(names, bits) -> str:
    """"" (anyone) unless every name is known."""
    if not names or any(n not in bits for n in names):
        return ""
    return str(sum(bits[n] for n in set(names)))


def forever_overlay(gear: dict, snap: dict) -> tuple[dict, list]:
    """Classic's gear records with the server's values laid over them, plus the new items -> (gear, new unobtainable
    ids). Kept from Classic: class and race limits (the tooltip says them only for new items), the item set, weapon
    speed when the tooltip had none, and spell crit/hit where Classic had them (the client folds them into crit/hit)."""
    out, unob = dict(gear), []
    for key, s in snap["items"].items():
        iid = int(key)
        old = gear.get(iid)
        f = old.split("|") + [""] * schema.width("gear") if old else [""] * schema.width("gear")
        f = f[:16]
        classic_stats = {}
        for part in f[13].split(","):
            k, _, v = part.partition("=")
            if k.isdigit():
                classic_stats[int(k)] = float(v)
        stats, _ = client_codes(s["stats"])
        for spell, melee in ((205, 204), (207, 206)):
            if spell in classic_stats and melee not in classic_stats and melee in stats:
                stats[spell] = stats.pop(melee)
        slot = EQUIP.get(s["equip"], 0)
        if old and slot == 5 and f[2] == "20":
            slot = 20
        dps = s["stats"].get("DAMAGE_PER_SECOND")
        armor = int(s["stats"].get("RESISTANCE0", 0))
        f[0], f[1], f[2] = str(s["class"]), str(s["sub"]), str(slot or f[2])
        f[3] = str(s["quality"]) if s.get("quality") is not None else f[3]
        f[4] = str(s["ilvl"]) if s.get("ilvl") is not None else f[4]
        f[5] = str(s["req"]) if s.get("req") else ""
        f[8] = str(s["bind"]) if s.get("bind") else ""
        f[10] = str(armor) if armor else ""
        f[11] = str(round(dps * 10)) if dps else ""
        f[12] = str(s["speed"]) if s.get("speed") else (f[12] if s["class"] == 2 else "")
        f[13] = stats_text(stats)
        f[14] = "1"  # forever: the server's values (Gear doesn't tag the row "Unconfirmed")
        if not old:
            f[15] = (s.get("name") or "").replace("|", "/")  # the client has no name before it has seen the item
            f[6], f[7] = mask(s.get("classes"), CLASS_BITS), mask(s.get("races"), RACE_BITS)
            if NOT_GEAR.search(s.get("name") or "") or (s.get("req") or 0) > MAX_LEVEL or not slot:
                unob.append(iid)
        while f and f[-1] == "":
            f.pop()
        out[iid] = "|".join(f)
    return out, unob


# 2026-11-18: the client's own item tables with the server's hotfixes laid over them (achieved_dbcache.py --items,
# data/forever_client_items.json). They agree with the probe's answers on 13,142 items except 9 values; where they
# differ, the table is the newer one (the hotfix cache is written after the scan). They add names the probe didn't see
# and the few weapons and armor pieces the probe never asked for (levels, no stats: those rows stay "Unconfirmed").
CLIENT = HERE / "data" / "forever_client_items.json"
ALL_CLASSES, ALL_RACES = sum(CLASS_BITS.values()), sum(RACE_BITS.values())


def client_mask(value, every: int) -> str:
    """A Blizzard class or race mask -> our field ("" = everyone)."""
    if value is None or value == -1 or (value & every) == every:
        return ""
    return str(value & every)


def client_overlay(gear: dict, client: dict, classic: set) -> tuple[dict, dict]:
    """Gear records with the client tables' names and levels -> (gear, counts)."""
    out = dict(gear)
    counts = {"named": 0, "levels": 0, "added": 0}
    for key, c in client["items"].items():
        iid = int(key)
        rec = out.get(iid)
        if rec is None:
            slot = c.get("inv") or 0
            if c.get("class") not in (2, 4) or not slot or iid in classic or (c.get("req") or 0) > MAX_LEVEL:
                continue
            if NOT_GEAR.search(c.get("name") or "") or (c["class"] == 4 and c.get("sub") == 5) or (c.get("ilvl") or 0) <= 1:
                continue  # creature weapons, cosmetic armor (armor subclass 5) and item level 1 cosmetics: not gear for stats
            f = [str(c["class"]), str(c.get("sub") or 0), str(slot), str(c.get("quality") or 0), str(c.get("ilvl") or ""),
                 str(c.get("req") or ""), client_mask(c.get("classes"), ALL_CLASSES),
                 client_mask((c.get("races") or [None])[0], ALL_RACES), str(c.get("bind") or ""), str(c.get("set") or ""),
                 "", "", "", "", "", (c.get("name") or "").replace("|", "/")]
            counts["added"] += 1
        else:
            f = (rec.split("|") + [""] * schema.width("gear"))[:schema.width("gear")]
            if f[14] != "1":
                continue  # Classic's record the server never confirmed: Classic's values stay
            new = [str(c.get("quality") if c.get("quality") is not None else f[3]), str(c.get("ilvl") or f[4]),
                   str(c.get("req") or ""), str(c.get("bind") or "")]
            if [f[3], f[4], f[5], f[8]] != new:
                f[3], f[4], f[5], f[8] = new
                counts["levels"] += 1
            if iid not in classic and not f[15] and c.get("name"):
                f[15] = c["name"].replace("|", "/")
                counts["named"] += 1
        while f and f[-1] == "":
            f.pop()
        out[iid] = "|".join(f)
    return out, counts


def companion_candidates(data) -> str:
    """Items that may be companion pets: miscellaneous items (class 15) and devices (class 7 subclass 3) with a use
    spell. classic-db doesn't mark companions (a Cat Carrier is class 15 subclass 0 with its own summon spell), so
    ACHIEVED asks the game which of these are (C_PetJournal.GetPetInfoByItemID)."""
    out = []
    for r in rows_as_dicts(data["item_template"]):
        cls, sub = num(r["class"]), num(r["subclass"])
        if (cls == 15 or (cls == 7 and sub == 3)) and num(r.get("spellid_1", 0)) > 0 and num(r.get("spelltrigger_1", 1)) == 0:
            out.append(num(r["entry"]))
    return pack_ids(out)


TAMEABLE = 1  # CreatureTypeFlags: a hunter can tame it


# classic-db keeps developers' test and retired creatures: "TEST WOLF", "[UNUSED] ...", "Twain Test Prop"
NOT_REAL = re.compile(r"\[|\btest\b|unused|\bdnd\b|^zz", re.I)


def tame_records(data) -> dict:
    """Beasts a hunter can tame: tame[npcID] = family | minLevel | maxLevel | rank | name (no test creatures)."""
    out = {}
    for r in rows_as_dicts(data["creature_template"]):
        if num(r.get("CreatureTypeFlags", 0)) & TAMEABLE and num(r.get("Family", 0)) > 0 and not NOT_REAL.search(str(r["Name"])):
            name = str(r["Name"]).replace("|", "/")
            out[num(r["Entry"])] = "|".join([str(num(r["Family"])), str(num(r["MinLevel"])), str(num(r["MaxLevel"])),
                                             str(num(r.get("Rank", 0))), name])
    return out


def beast_displays(data, tame: dict, untame: dict) -> dict:
    """(2026-12-10, the user's report: Hunter pets' models sometimes empty) each beast's display id as the last field
    of its tame / untame record, in place: the first non-zero DisplayId1-4 (ModelId1-4 in the bare release) of its
    classic-db creature_template. Beasts only ATT or ForeverDB know have none (the page asks the server for those)."""
    shown = {}
    for r in rows_as_dicts(data["creature_template"]):
        for i in (1, 2, 3, 4):
            d = num(r.get(f"DisplayId{i}") or r.get(f"ModelId{i}") or 0)
            if d > 0:
                shown[num(r["Entry"])] = d
                break
    counts = {"tame": 0, "untame": 0, "none": 0}
    for name, recs in (("tame", tame), ("untame", untame)):
        width = schema.width(name)
        for npc, rec in recs.items():
            d = shown.get(int(npc))
            if not d:
                counts["none"] += 1
                continue
            f = (rec.split("|") + [""] * width)[:width]
            f[schema.index(name, "display")] = str(d)
            recs[npc] = "|".join(f)
            counts[name] += 1
    return counts


def trainer_displays(data, teach: dict, trainers: dict) -> int:
    """(2026-12-11, the user's ask: a profession trainer's face beside its profession icon in Current Zone and the mini
    list) each profession trainer's display id as teach's `display`, in place: the first non-zero DisplayId1-4 of its
    classic-db creature_template, as beast_displays. A trainer of trainer_records with no recipe list gets a record of
    its display alone (spells empty: read as nil). Returns how many got one."""
    shown = {}
    for r in rows_as_dicts(data["creature_template"]):
        for i in (1, 2, 3, 4):
            d = num(r.get(f"DisplayId{i}") or r.get(f"ModelId{i}") or 0)
            if d > 0:
                shown[num(r["Entry"])] = d
                break
    width, at = schema.width("teach"), schema.index("teach", "display")
    npcs = set(teach) | {n for s in trainers.values() for n in s}
    n = 0
    for npc in npcs:
        d = shown.get(int(npc))
        if not d:
            continue
        f = ((teach.get(npc) or "").split("|") + [""] * width)[:width]
        f[at] = str(d)
        teach[npc] = "|".join(f)
        n += 1
    return n


HUNTER_FAMILIES = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 20, 21, 24, 25, 26, 27, 312, 319}  # (312 Core Hound, 319 Fox: Forever's)


def untame_records(data, tame: dict) -> dict:
    """Beasts of a hunter family that can't be tamed (2026-11-20, the Hunter pets page's "Untameable" filter):
    untame[npcID] = family | minLevel | maxLevel | rank | name; none that `tame` holds, no test creatures."""
    spawned = {num(r["id"]) for r in rows_as_dicts(data["creature"])}
    out = {}
    for r in rows_as_dicts(data["creature_template"]):
        npc, fam = num(r["Entry"]), num(r.get("Family", 0))
        # a beast in the world: no druid forms, trainers' display pets or GM markers (no spawn, or a "(...)" name)
        if fam in HUNTER_FAMILIES and npc not in tame and not num(r.get("CreatureTypeFlags", 0)) & TAMEABLE \
                and num(r.get("CreatureType", 0)) == 1 and npc in spawned and "(" not in str(r["Name"]) \
                and not NOT_REAL.search(str(r["Name"])):
            out[npc] = "|".join([str(fam), str(num(r["MinLevel"])), str(num(r["MaxLevel"])), str(num(r.get("Rank", 0))),
                                 str(r["Name"]).replace("|", "/")])
    return out


# The abilities a tamed beast knows (2026-11-20): classic-db's creature_template.PetSpellDataId points into the client's
# CreatureSpellData table, which Forever's client no longer has; Classic Era's (build PET_SPELL_BUILD, wago.tools' CSV
# export, Blizzard's game data like the map overlays) stands in. Classic values: Forever renamed or replaced some
# abilities (ACHIEVED says so).
PET_SPELL_DATA = HERE / "data" / "classic_creaturespelldata.csv"
PET_SPELL_BUILD = "1.15.9.70576"


def tame_teaches(data, tame: dict, path: pathlib.Path = PET_SPELL_DATA) -> int:
    """tame[npc]'s `teaches` field (the 7th) = the spell ids it knows when tamed, in place; returns how many got one."""
    import csv
    if not path.exists():
        return 0
    sets = {}
    with path.open(newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            spells = [int(r[f"Spells_{i}"]) for i in range(4) if int(r.get(f"Spells_{i}") or 0) > 0]
            if spells:
                sets[int(r["ID"])] = spells
    width, n = schema.width("tame"), 0
    for r in rows_as_dicts(data["creature_template"]):
        npc = num(r["Entry"])
        spells = sets.get(num(r.get("PetSpellDataId", 0))) if npc in tame else None
        if spells:
            fields = (tame[npc].split("|") + [""] * width)[:width]
            fields[6] = ",".join(str(s) for s in spells)
            tame[npc] = "|".join(fields).rstrip("|")
            n += 1
    return n


# Forever's Beast Training from AllTheThings (2026-11-20, the user found Mystmane missing: beasts new in Forever that
# neither classic-db nor ForeverDB's pet list has): achieved_att_read's "beasts", ATT's family names -> family ids
ATT_FAMILY = {"Wolf": 1, "Cat": 2, "Spider": 3, "Bear": 4, "Boar": 5, "Crocolisk": 6, "Carrion Bird": 7, "Crab": 8,
              "Gorilla": 9, "Raptor": 11, "Tallstrider": 12, "Scorpid": 20, "Turtle": 21, "Bat": 24, "Hyena": 25,
              "Owl": 26, "Bird of Prey": 26, "Wind Serpent": 27, "Core Hound": 312, "Fox": 319}


# Forever's own word on a creature (2026-11-20): the client's creature cache, read by achieved_wdb.py, holds the
# server's CreatureTypeFlags for every creature the player met; bit 0 = a hunter can tame it
CREATURES = HERE / "data" / "forever_creatures.json"
CACHE_RANK = {0: "0", 1: "1", 2: "2", 3: "3", 4: "4"}  # classification = classic-db's rank numbers
NOT_A_BEAST = re.compile(r"\bhunter pet\b", re.I)  # ("Generic Hunter Pet": the server's template, nothing to tame)


def cache_beasts(tame: dict, places: dict, cache: dict | None, levels: dict | None = None) -> dict:
    """In place: a creature the cache calls tameable, of a hunter family, that `tame` lacks joins it
    (family|lo|hi|rank|name; levels from npcpos, else ForeverDB's creature levels). Beasts in `tame` the cache says
    can't be tamed are only counted (reported by the build). Returns counts."""
    counts = {"added": 0, "confirmed": 0, "notTameable": 0}
    for key, (name, tameable, _type, family, rank) in sorted(((cache or {}).get("creatures") or {}).items(),
                                                             key=lambda kv: int(kv[0])):
        npc = int(key)
        if npc in tame:
            counts["confirmed" if tameable else "notTameable"] += 1
            continue
        if not tameable or family not in HUNTER_FAMILIES or NOT_A_BEAST.search(name) or NOT_REAL.search(name):
            continue
        lo = hi = ""
        if npc in places:
            lv = (places[npc].split("|") + [""] * 6)[5]
            lo, _, hi = lv.partition("-")
        if not lo and str(npc) in (levels or {}):
            lo, hi = (str(v) for v in levels[str(npc)][:2])
        tame[npc] = "|".join([str(family), lo, hi or lo, CACHE_RANK.get(rank, "0"), name.replace("|", "/")])
        counts["added"] += 1
    return counts


def zone_ids(build: str) -> dict:
    """{zone name: uiMap id} of the client's zone maps (UiMap Type 3; the lowest id when a name repeats)"""
    import achieved_dbcache as dbcache
    out = {}
    try:
        rows = dbcache.shipped("UiMap", build)
    except Exception as e:  # noqa: BLE001 (no cached tables: beasts keep no zone)
        print(f"No UiMap table for {build} ({e}): ATT's beasts get no zone", file=sys.stderr)
        return out
    for key, r in sorted(rows.items(), key=lambda kv: num(kv[0])):
        if str(r.get("Type")) == "3" and r.get("Name_lang"):
            out.setdefault(r["Name_lang"], num(key))
    return out


def att_beasts(tame: dict, places: dict, att: dict | None, zones: dict | None = None) -> dict:
    """In place: a beast ATT lists that `tame` lacks joins it (family|lo|hi|rank|name; the rank from npcpos when it
    has one), every beast ATT lists gets `teaches` from ATT (Forever's abilities, over Classic's CreatureSpellData) and
    `zone` (ATT's zone name -> uiMap via `zones`; its first when it names several), the place of a beast without a
    known spawn; returns counts."""
    counts = {"added": 0, "teaches": 0, "zone": 0, "family?": 0}
    width = schema.width("tame")
    for npc, b in sorted((int(k), v) for k, v in ((att or {}).get("beasts") or {}).items()):
        family = ATT_FAMILY.get(b.get("family"))
        if not family:
            counts["family?"] += 1
            continue
        if npc not in tame:
            rank = (places[npc].split("|") + [""] * 5)[4] if npc in places else ""
            lo, hi = (b.get("levels") or [0, 0])[:2]
            tame[npc] = "|".join([str(family), str(lo or ""), str(hi or lo or ""), rank or "0",
                                  str(b.get("name") or "").replace("|", "/")])
            counts["added"] += 1
        fields = (tame[npc].split("|") + [""] * width)[:width]
        if b.get("teaches"):
            fields[6] = ",".join(str(s) for s in b["teaches"])
            counts["teaches"] += 1
        zone = (zones or {}).get(str(b.get("zone") or "").split(" / ")[0].strip())
        if zone:
            fields[7] = str(zone)
            counts["zone"] += 1
        tame[npc] = "|".join(fields).rstrip("|")
    return counts


# A family's role (2026-11-20, the Hunter pets page's Specialization): Forever has no pet talent trees; the grouping
# follows the family's stat modifiers (classic-db pet_familystats): damage +5 % or more = offense, more health or armor
# +10 % = defense, else general. That reproduces the usual Offense / General / Defense split of the 17 Classic families;
# Forever's two new ones have no modifiers in Classic's data and take the role later games gave them.
FOREVER_SPEC = {312: "offense", 319: "general"}  # Core Hound, Fox


def family_mods(data) -> dict:
    """{family: (health, armor, damage)} from pet_familystats. classic-db's column names are off: what it calls
    damageModifier is the armor factor and armorModifier the damage one (Turtle: armor 1.13, damage 0.90; Cat: damage
    1.10), so the values are read by position."""
    out = {}
    for row in data.get("pet_familystats", ((), ()))[1]:
        fam, health, second, third = (float(v) for v in row[:4])
        if int(fam) > 0:
            out[int(fam)] = (health, second, third)
    return out


def family_spec(fam: int, mods: tuple | None) -> str:
    if fam in FOREVER_SPEC or not mods:
        return FOREVER_SPEC.get(fam, "")
    health, armor, damage = mods
    if damage >= 1.05:
        return "offense"
    if health > 1.0 or armor >= 1.10:
        return "defense"
    return "general"


def fmt_mod(v: float) -> str:
    return ("%.2f" % v).rstrip("0").rstrip(".")


COOKING = 185  # the skill line
LEARN, CREATE = 36, 24  # spell effects
STARTERS = (2538, 2540)  # Charred Wolf Meat, Roasted Boar Meat: every cook knows them


ENCHANT = 53  # SPELL_EFFECT_ENCHANT_ITEM: an enchanting recipe makes no item
# Recipes that come with the profession (no trainer row, no recipe item: the client's skill data teaches them). Only
# what a profession window on Forever confirmed (2026-11-13, a leatherworker: IsPlayerSpell and the open window agreed on
# 11 recipes, 6 of them these). Other professions' starters are unconfirmed and left out.
OTHER_STARTERS = ([(165, c) for c in (2149, 2152, 2881, 7126, 9058, 9059)]  # Handstitched Leather Boots, Light Armor Kit, Light Leather, Handstitched Leather Vest, Cloak, Bracers
                  # (2026-11-16 self test, known in game and taught by no trainer: spells.unlisted) Tailoring: Linen
                  # Cloak, Bolt of Linen Cloth; Enchanting: Enchant Bracer - Minor Health, Runed Copper Rod
                  + [(197, 2387), (197, 2963), (333, 7418), (333, 7421)])
# profession skill line -> the subclass of its recipe items (class 9); mining's smelting has trainers only
PROFESSIONS = {171: 6, 164: 4, 333: 8, 202: 3, 165: 1, 197: 2, 129: 7, 186: None}


def craft_spells(data, skills, effects, starters=()):
    """The craft spells of some professions: {craft spell: (skill line, skill needed, source)}; source 0 = a trainer
    teaches it, else the recipe item. skills: {skill line: recipe item subclass or None}."""
    spells = {num(r["Id"]): r for r in rows_as_dicts(data["spell_template"])}

    def craft(spell_id):
        """A teaching spell -> the craft spell it teaches (or the spell itself when it creates an item)."""
        s = spells.get(spell_id)
        if not s:
            return None
        for i in (1, 2, 3):
            if num(s.get(f"Effect{i}")) in effects:
                return spell_id
        for i in (1, 2, 3):
            if num(s.get(f"Effect{i}")) == LEARN and num(s.get(f"EffectTriggerSpell{i}")):
                return craft(num(s[f"EffectTriggerSpell{i}"]))
        return None

    found = {}
    for skill, c in starters:  # learned with the skill itself (client data, not in the dump)
        if craft(c) == c:
            found[c] = (skill, 1, 0)
    for r in list(rows_as_dicts(data["npc_trainer"])) + list(rows_as_dicts(data["npc_trainer_template"])):
        skill = num(r["reqskill"])
        if skill not in skills:
            continue
        c = craft(num(r["spell"]))
        if c and (c not in found or found[c][2] != 0):
            found[c] = (skill, num(r["reqskillvalue"]), 0)
    by_subclass = {sub: skill for skill, sub in skills.items() if sub is not None}
    for r in rows_as_dicts(data["item_template"]):
        if num(r["class"]) != 9 or num(r["subclass"]) not in by_subclass:
            continue
        for key in ("spellid_1", "spellid_2"):
            c = craft(num(r[key]))
            if c:
                if c not in found:
                    found[c] = (by_subclass[num(r["subclass"])], num(r["RequiredSkillRank"]), num(r["entry"]))
                break
    return found, spells


def made_item(s):
    return next((num(s[f"EffectItemType{i}"]) for i in (1, 2, 3) if num(s.get(f"Effect{i}")) == CREATE), 0)


def tool_list(s):
    """The tool items a craft needs (Totem1/2: Blacksmith Hammer, Philosopher's Stone, a Runed Rod ...)."""
    return ",".join(str(num(s.get(f"Totem{i}"))) for i in (1, 2) if num(s.get(f"Totem{i}") or 0) > 0)


def reagent_list(s):
    return ",".join(f"{num(s[f'Reagent{i}'])}:{max(1, num(s.get(f'ReagentCount{i}')))}" for i in range(1, 9)
                    if num(s.get(f"Reagent{i}")) > 0)


STAT_KEYS = {0: "str", 1: "agi", 2: "sta", 3: "int", 4: "spi"}
AURA_KEYS = {85: "mp5", 161: "hp5", 20: "hp5", 13: "sp"}  # power regen, health regen, spell damage


def food_bonus(item, items, spells) -> str:
    """The lasting buff a dish gives ("sta:3,spi:3"): its food spell triggers a Well Fed spell whose auras raise a stat
    (aura 29, misc = stat index) or regen; "" when it only restores health."""
    r = items.get(item)
    food = spells.get(num(r["spellid_1"])) if r else None
    if not food:
        return ""
    out = []
    for i in (1, 2, 3):
        buff = spells.get(num(food.get(f"EffectTriggerSpell{i}") or 0))
        if not buff:
            continue
        for j in (1, 2, 3):
            aura, value = num(buff.get(f"EffectApplyAuraName{j}") or 0), num(buff.get(f"EffectBasePoints{j}") or 0) + 1
            if aura == 29:
                key = STAT_KEYS.get(num(buff.get(f"EffectMiscValue{j}") or 0))
            else:
                key = AURA_KEYS.get(aura)
            if key and value > 0:
                out.append(f"{key}:{value}")
            elif aura:
                out.append("other:0")
    return ",".join(dict.fromkeys(out))


def cooking_records(data) -> dict:
    found, spells = craft_spells(data, {COOKING: 5}, {CREATE}, [(COOKING, c) for c in STARTERS])
    items = {num(r["entry"]): r for r in rows_as_dicts(data["item_template"])}
    out = {}
    for c, (_, skill, source) in found.items():
        s = spells[c]
        name = (s.get("SpellName") or "").replace("|", "/")
        made = made_item(s)
        level = num(items[made]["RequiredLevel"]) if made in items else 0
        out[c] = (f"{made}|{skill}|{source}|{reagent_list(s)}|{name}|{level}|{food_bonus(made, items, spells)}"
                  f"|{num(s.get('RequiresSpellFocus') or 0) or ''}|{tool_list(s)}")
    return out


MAX_SPAWNS = 3


def trainer_records(data, fdb: dict | None = None) -> dict:
    """Profession trainers by skill line: {skill line: set of creature entries}. A trainer teaches the spells of its own
    npc_trainer rows or of the npc_trainer_template its creature_template points to. (2026-12-11, data_implementation.md
    step 1) ForeverDB's profTrainers join them per line: Herbalism's and Skinning's trainers (classic-db's rows for
    them name no skill line) and Forever's own trainers (not in classic-db at all)."""
    lines = set(PROFESSIONS) | {COOKING, 356, 129}  # + cooking, fishing, first aid
    by_entry, by_template = {}, {}
    for r in rows_as_dicts(data["npc_trainer"]):
        if num(r["reqskill"]) in lines:
            by_entry.setdefault(num(r["entry"]), set()).add(num(r["reqskill"]))
    for r in rows_as_dicts(data["npc_trainer_template"]):
        if num(r["reqskill"]) in lines:
            by_template.setdefault(num(r["entry"]), set()).add(num(r["reqskill"]))
    out = {}
    for r in rows_as_dicts(data["creature_template"]):
        entry = num(r["Entry"])
        skills = by_entry.get(entry, set()) | by_template.get(num(r.get("TrainerTemplateId") or 0), set())
        for line in skills:
            out.setdefault(line, set()).add(entry)
    added = 0
    for line, npcs in ((fdb or {}).get("profTrainers") or {}).items():
        have = out.setdefault(int(line), set())
        added += len(set(npcs) - have)
        have.update(int(n) for n in npcs)
    TRAINER_COUNTS["fdb"] = added
    return out


TRAINER_COUNTS = {"fdb": 0}  # trainers ForeverDB's profTrainers added (the build prints it)


ERA_BUILD = "1.15.9.70576"  # Classic Era's client tables (wago.tools), as PET_SPELL_BUILD


def entrance_records(data, att: dict | None, build: str = ZONE_BUILD) -> dict:
    """{instance Map id: "name|uiMaps|spots"} (2026-11-22, the user's ask: Current Zone shows the instances whose
    entrance is in the zone, Westfall -> The Deadmines; the game's GetDungeonEntrancesForMap answers nothing on Forever).
    uiMaps: ATT's instance coordinates (its zone text's area -> the area's Map), exact. spots: classic-db's
    areatrigger_teleport triggers on a continent, their world position from the client's AreaTrigger table
    ("continent:x:y"); the addon places them with the game's own map lookup (Where.Place), since the zone rectangles
    here overlap too much near entrances (Wailing Caverns fell in Durotar, Dire Maul in Mulgore).
    Dungeons and raids only (Map.InstanceType 1, 2); names: the client's Map table (English)."""
    import achieved_dbcache as dbcache
    try:
        trig, areas = dbcache.shipped("AreaTrigger", build), dbcache.shipped("AreaTable", build)
        maps = dbcache.shipped("Map", build)
        # Forever's table lacks most of Classic's triggers (333 rows): Classic Era's places them (same world)
        trig = {**dbcache.shipped("AreaTrigger", ERA_BUILD), **trig}
    except Exception as e:  # offline, not cached
        print(f"No AreaTrigger/Map tables for {build} ({e}): no instance entrances", file=sys.stderr)
        return {}

    def get(t, k):
        return t.get(k) or t.get(str(k))

    def instance(mid):
        m = get(maps, mid)
        return m if m and num(m.get("InstanceType") or 0) in (1, 2) else None
    zones, spots = {}, {}
    cols = data.get("areatrigger_teleport", ([], []))[0]
    for r in (rows_as_dicts(data["areatrigger_teleport"]) if cols else []):
        target, t = num(r["target_map"]), get(trig, num(r["id"]))
        if not t or not instance(target) or num(t["ContinentID"]) not in (0, 1):
            continue
        spot = f"{num(t['ContinentID'])}:{round(float(t['Pos_0']))}:{round(float(t['Pos_1']))}"
        if spot not in spots.setdefault(target, []):
            spots[target].append(spot)
    for e in ((att or {}).get("entrances") or {}).values():
        # "areas" since 2026-12-08 (ATT's zoneTextAreaIDs: the zone's own area and the instance's), "area" before
        found = [get(areas, x) for x in (e.get("areas") or [e.get("area")]) if x]
        target = next((num(a["ContinentID"]) for a in found if a and instance(num(a["ContinentID"]))), 0)
        if instance(target):
            zones.setdefault(target, set()).update(m for m in e.get("maps") or [] if m)
    out = {}
    for mid in sorted(set(zones) | set(spots)):
        fields = [instance(mid)["MapName_lang"].replace("|", "/"), ",".join(str(z) for z in sorted(zones.get(mid, ()))),
                  ";".join(spots.get(mid, []))]
        out[mid] = "|".join(fields).rstrip("|")
    return out


def teach_records(data, known: set) -> dict:
    """{trainer creature: IdSet body of the craft spells it teaches} (2026-11-22, the user's ask: Current Zone lists a
    profession's recipes under the trainer who teaches them, the way AllTheThings does; ATT files a trainer's list by
    its rank, classic-db has each trainer's own rows, which we take). A row's spell is the craft spell or a spell that
    teaches it (effect 36, followed up to three steps); known: the craft spells of the recipe and cooking domains."""
    spells = {num(r["Id"]): r for r in rows_as_dicts(data["spell_template"])}

    def craft(sid, depth=0):
        if sid in known:
            return sid
        s = spells.get(sid)
        if not s or depth > 3:
            return None
        for i in (1, 2, 3):
            if num(s.get(f"Effect{i}")) == LEARN and num(s.get(f"EffectTriggerSpell{i}")):
                return craft(num(s[f"EffectTriggerSpell{i}"]), depth + 1)
        return None

    by_entry, by_template = {}, {}
    for table, into in (("npc_trainer", by_entry), ("npc_trainer_template", by_template)):
        for r in rows_as_dicts(data[table]):
            c = craft(num(r["spell"]))
            if c:
                into.setdefault(num(r["entry"]), set()).add(c)
    out = {}
    for r in rows_as_dicts(data["creature_template"]):
        entry = num(r["Entry"])
        s = by_entry.get(entry, set()) | by_template.get(num(r.get("TrainerTemplateId") or 0), set())
        if s:
            out[entry] = pack_ids(s)[2:]
    return out


# A profession's rank and what comes with it (2026-12-15, the Elwynn self test: ATT lists, under a zone's trainers, the
# profession ranks they teach and the recipes and abilities you get with the rank: Handstitched Leather Boots, Find
# Herbs, Smelting ..., 81 things classic-db's trainer rows don't hold). What comes with a rank: the client's
# SkillLineAbility rows with AcquireMethod 1 ("learned with the skill line"), kept in data/skill_starters.json
# (skill_starters_extract, from the newest out/wago/1.60.1.* holding the table). Forever's own skill spells named after
# the profession ("Engineering", "Mining", "Herb Gathering" 1235xxx) are left out: they are the rank, not a thing of it.
SKILL_STARTERS = HERE / "data" / "skill_starters.json"
PROF_LINE = {"Alchemy": 171, "Blacksmithing": 164, "Leatherworking": 165, "Engineering": 202, "Tailoring": 197,
             "Enchanting": 333, "First Aid": 129, "Cooking": 185, "Fishing": 356, "Herb Gathering": 182,
             "Herbalism": 182, "Mining": 186, "Skinning": 393}


def skill_starters_extract(wago: pathlib.Path = HERE / "out" / "wago", out: pathlib.Path = SKILL_STARTERS) -> dict:
    """{skill line: [spell, ...]} of the professions in PROF_LINE from the newest client build's SkillLineAbility
    (AcquireMethod 1), written to `out`; {} when no build holds the table."""
    import csv
    import json
    builds = sorted((p for p in wago.glob("1.60.1.*") if (p / "SkillLineAbility.csv").exists()),
                    key=lambda p: [int(x) for x in p.name.split(".")])
    if not builds:
        return {}
    folder = builds[-1]
    with (folder / "SpellName.csv").open(encoding="utf-8") as f:
        names = {int(r["ID"]): r["Name_lang"] for r in csv.DictReader(f)}
    lines = set(PROF_LINE.values())
    got = {}
    with (folder / "SkillLineAbility.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            line, spell = int(r["SkillLine"]), int(r["Spell"])
            if line in lines and r["AcquireMethod"] == "1" and names.get(spell) not in PROF_LINE:
                got.setdefault(line, set()).add(spell)
    data = {"build": folder.name, "starters": {str(k): sorted(v) for k, v in sorted(got.items())}}
    out.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return data


# Beast Training (2026-12-17, the user's ask: a Progress tab with the pet abilities a hunter has learned, their ranks in
# the zone lists). The hunter learns a rank as a spell of its own (the Beast Training skill line, 261: "Bite" 17254),
# whose effect 36 teaches the pet's ability (17253); AllTheThings counts a rank by that spell (its teachSpellID). From
# the client's tables (the newest out/wago/1.60.1.* holding them), kept in data/beast_training.json:
#   the teaching spells of skill line 261, and for a pet ability no 261 row teaches (Forever's Sonic Blast) the spell
#   whose effect 36 teaches it to the pet (ImplicitTarget 5), the lowest id;
#   the pet abilities: every spell of the pet family skill lines (the lines holding a 261 row's ability);
#   rank: the chain of SupercedesSpell on those lines; cost: training points (CharacterPoints_1, the highest);
#   start: the 261 row's AcquireMethod 1 (comes with Beast Training: Growl 1 and 2).
BEAST_TRAINING = HERE / "data" / "beast_training.json"
BEAST_LINE = 261
PET_TARGET = "5"


def beast_training_extract(wago: pathlib.Path = HERE / "out" / "wago", out: pathlib.Path = BEAST_TRAINING) -> dict:
    """{"build", "ranks": {teach spell: [pet ability spell, its name, rank, training points, 1 when it comes with Beast
    Training else 0, 1 when skill line 261 holds the teaching spell else 0]}} from the newest client build holding the
    tables, written to `out`; {} when none does."""
    import csv
    import json
    need = ("SkillLineAbility.csv", "SpellEffect.csv", "SpellName.csv")
    builds = sorted((p for p in wago.glob("1.60.1.*") if all((p / n).exists() for n in need)),
                    key=lambda p: [int(x) for x in p.name.split(".")])
    if not builds:
        return {}
    folder = builds[-1]
    with (folder / "SpellName.csv").open(encoding="utf-8") as f:
        names = {int(r["ID"]): r["Name_lang"] for r in csv.DictReader(f)}
    learns, taught_by = {}, {}  # spell -> the spell its effect 36 teaches; pet ability -> [teaching spells to the pet]
    with (folder / "SpellEffect.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["Effect"] == str(LEARN) and int(r["EffectTriggerSpell"] or 0):
                sid, to = int(r["SpellID"]), int(r["EffectTriggerSpell"])
                learns[sid] = to
                if r["ImplicitTarget_0"] == PET_TARGET:
                    taught_by.setdefault(to, []).append(sid)
    with (folder / "SkillLineAbility.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    teach = {int(r["Spell"]): r for r in rows if int(r["SkillLine"]) == BEAST_LINE and int(r["Spell"]) in learns}
    first = {learns[s] for s in teach}
    lines = {int(r["SkillLine"]) for r in rows if int(r["Spell"]) in first and int(r["SkillLine"]) != BEAST_LINE}
    prev, cost = {}, {}
    for r in rows:
        if int(r["SkillLine"]) in lines:
            sid = int(r["Spell"])
            cost[sid] = max(cost.get(sid, 0), int(r["CharacterPoints_1"] or 0))
            if int(r["SupercedesSpell"] or 0):
                prev[sid] = int(r["SupercedesSpell"])
    by_pet = {learns[s]: s for s in sorted(teach, reverse=True)}  # (the lowest teaching spell of a pet ability)
    for pet in cost:
        if pet not in by_pet and taught_by.get(pet):
            by_pet[pet] = min(taught_by[pet])

    def rank(pet, depth=0):
        return 1 if pet not in prev or depth > 20 else 1 + rank(prev[pet], depth + 1)
    ranks = {}
    for pet, sid in sorted(by_pet.items(), key=lambda x: x[1]):
        row = teach.get(sid)
        ranks[str(sid)] = [pet, names.get(pet, ""), rank(pet), cost.get(pet, 0),
                           1 if row is not None and row["AcquireMethod"] == "1" else 0, 1 if row is not None else 0]
    data = {"build": folder.name, "ranks": ranks}
    out.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    return data


def beast_training(path: pathlib.Path = BEAST_TRAINING, wago: pathlib.Path = HERE / "out" / "wago") -> dict:
    """{teach spell: [pet spell, name, rank, cost, start]}: read anew from the newest client tables when out/wago has
    them, else data/beast_training.json as kept."""
    import json
    data = beast_training_extract(wago, path) or (json.loads(path.read_text(encoding="utf-8")) if path.exists() else {})
    return {int(k): v for k, v in ((data or {}).get("ranks") or {}).items()}


BEAST_COUNTS = {"ranks": 0, "trainer": 0, "start": 0, "tame": 0, "left out": []}


def beasttrain_records(ranks: dict, trainspells: dict, tame: dict, families: dict) -> dict:
    """{teach spell: "name|rank|spell|level|cost|how"}: each Beast Training rank a hunter can learn in Forever. how: "start"
    (comes with Beast Training), "trainer" (a pet trainer teaches it: trainspell's kind "pet", by the teaching spell or the
    pet's), "tame" (a tamed beast knowing it teaches it). level: the pet's level the rank needs (the trainer row's, else
    the lowest a family's ranks give: petfamily, ForeverDB). A rank nobody teaches (no trainer, no beast in `tame` and
    no family's ranks: Harass, Cobra Reflexes) is left out (BEAST_COUNTS["left out"]), and so is one whose teaching
    spell isn't on skill line 261 unless a beast teaches it (Forever's Sonic Blast stays; the pet trainers' Pet
    Aggression, Hardiness, Recovery and Resistance from before Classic's release go). Ranks of one ability that the
    client's chain leaves alike (Sonic Blast's five, Charge's sixth) are numbered by the pet level they need."""
    BEAST_COUNTS.update({"ranks": 0, "trainer": 0, "start": 0, "tame": 0, "left out": []})
    tw, fw = schema.width("tame"), schema.width("petfamily")
    taught = set()
    for rec in tame.values():
        f = (rec.split("|") + [""] * tw)[:tw]
        taught |= {int(s) for s in f[6].split(",") if s.isdigit()}
    fam_level = {}
    for rec in families.values():
        for part in ((rec.split("|") + [""] * fw)[:fw][5] or "").split(";"):
            for m in re.finditer(r"(\d+)@(\d+)", part):
                s, lv = int(m.group(1)), int(m.group(2))
                fam_level[s] = min(fam_level.get(s, lv), lv)
    tsw = schema.width("trainspell")

    def trainer(*ids):
        for i in ids:
            rec = trainspells.get(i)
            if rec:
                f = (rec.split("|") + [""] * tsw)[:tsw]
                if f[0] == "pet":
                    return f
        return None
    kept, beastly = [], set()  # (beastly: the abilities a beast in `tame` teaches some rank of)
    for sid, (pet, name, rnk, cost, start, *rest) in sorted(ranks.items()):
        on_line = (rest[0] if rest else 1) == 1
        t = trainer(sid, pet)
        how = "start" if start else "trainer" if t else "tame" if pet in taught or pet in fam_level else None
        if pet in taught:
            beastly.add(name)
        if not how and not on_line:
            how = "tame"  # (decided below: kept only when a beast teaches a rank of the ability)
        if not how:
            BEAST_COUNTS["left out"].append(f"{name} {rnk}")
            continue
        level = (t[3] if t and t[3] else "") or (str(fam_level[pet]) if pet in fam_level else "")
        kept.append([sid, name, rnk, pet, level, cost, how, on_line])
    for k in [k for k in kept if not k[7] and k[1] not in beastly]:
        BEAST_COUNTS["left out"].append(f"{k[1]} {k[2]}")
        kept.remove(k)
    by_name = {}
    for k in kept:
        by_name.setdefault(k[1], []).append(k)
    for same in by_name.values():
        if len({k[2] for k in same}) < len(same):  # (ranks alike: numbered by level, then the old rank, then the id)
            same.sort(key=lambda k: (int(k[4] or 0), k[2], k[3]))  # (a rank without a level: its pet spell's id)
            for i, k in enumerate(same, 1):
                k[2] = i
    out = {}
    for sid, name, rnk, pet, level, cost, how, _ in kept:
        out[sid] = "|".join([name.replace("|", "/"), str(rnk), str(pet), level, str(cost or ""), how])
        BEAST_COUNTS["ranks"] += 1
        BEAST_COUNTS[how] += 1
    return out


def skill_starters(path: pathlib.Path = SKILL_STARTERS, wago: pathlib.Path = HERE / "out" / "wago") -> dict:
    """{skill line: set of spells}: read anew from the newest client tables when out/wago has them (a patch may add
    some), else data/skill_starters.json as kept."""
    import json
    data = skill_starters_extract(wago, path) or (json.loads(path.read_text(encoding="utf-8")) if path.exists() else {})
    return {int(k): set(v) for k, v in ((data or {}).get("starters") or {}).items()}


def add_rank_teach(teach: dict, trainspells: dict, starters: dict, ranks: dict | None = None) -> int:
    """Each trainer's list (`teach`, IdSet bodies) gets the profession ranks it teaches (trainspell's records of kind
    "profession"), where it teaches the Apprentice rank what comes with that profession, and (2026-12-16) what ATT says
    a trainer of each of its ranks teaches (`ranks`, att_forever.json: Forever's own trainer recipes). In place; returns
    how many trainers' lists grew."""
    grow = {}
    for sid, rec in trainspells.items():
        f = rec.split("|")
        if len(f) < 7 or f[0] != "profession":
            continue
        line = PROF_LINE.get(f[4].strip())
        if not line:
            continue
        for npc in unpack_ids("1:" + f[6]):
            s = grow.setdefault(npc, set())
            s.add(sid)
            s |= set((ranks or {}).get(str(sid)) or (ranks or {}).get(sid) or [])
            if f[5].strip() == "Apprentice":
                s |= starters.get(line, set())
    n = 0
    for npc, more in grow.items():
        had = unpack_ids("1:" + teach[npc]) if teach.get(npc) else set()
        if more - had:
            teach[npc] = pack_ids(sorted(had | more))[2:]
            n += 1
    return n


# The weapon skills (2026-11-25, the user's ask: Current Zone and the mini list list weapon masters): the skill spells
# a weapon master's trainer rows teach (each row's spell learns one of these, effect 36)
WEAPON_SKILLS = {196, 197, 198, 199, 200, 201, 202, 227, 264, 266, 1180, 2567, 5011, 15590}


def weapon_records(data) -> dict:
    """{trainer creature: "skill:cost,..."}: the weapon skills a weapon master teaches (npc_trainer + its template;
    skill = the weapon skill spell, cost in copper), skill ids ascending."""
    spells = {num(r["Id"]): r for r in rows_as_dicts(data["spell_template"])}

    def skill(sid):
        if sid in WEAPON_SKILLS:
            return sid
        s = spells.get(sid) or {}
        for i in (1, 2, 3):
            t = num(s.get(f"EffectTriggerSpell{i}"))
            if num(s.get(f"Effect{i}")) == LEARN and t in WEAPON_SKILLS:
                return t
        return None

    by_entry, by_template = {}, {}
    for table, into in (("npc_trainer", by_entry), ("npc_trainer_template", by_template)):
        for r in rows_as_dicts(data[table]):
            k = skill(num(r["spell"]))
            if k:
                into.setdefault(num(r["entry"]), {})[k] = num(r.get("spellcost") or 0)
    out = {}
    for r in rows_as_dicts(data["creature_template"]):
        entry = num(r["Entry"])
        s = dict(by_template.get(num(r.get("TrainerTemplateId") or 0), {}))
        s.update(by_entry.get(entry, {}))
        if s:
            out[entry] = ",".join(f"{k}:{s[k]}" for k in sorted(s))
    return out


# Warlock Grimoires (2026-12-08, the user's ask: Stormwind's mini list missed the 59 Grimoires AllTheThings lists).
# Each one's use spell learns (effect 36) a demon's spell; its name says which demon. Two teach the warlock a spell of
# its own (Inferno, Ritual of Doom): demon "warlock". Collected: the demon knows it (ACHIEVED reads the demon's
# spellbook while it is summoned) or the warlock does.
GRIMOIRE_DEMON = {
    "Firebolt": "imp", "Blood Pact": "imp", "Fire Shield": "imp", "Phase Shift": "imp",
    "Torment": "voidwalker", "Sacrifice": "voidwalker", "Consume Shadows": "voidwalker", "Suffering": "voidwalker",
    "Lash of Pain": "succubus", "Seduction": "succubus", "Soothing Kiss": "succubus", "Lesser Invisibility": "succubus",
    "Devour Magic": "felhunter", "Spell Lock": "felhunter", "Tainted Blood": "felhunter", "Paranoia": "felhunter",
    "Inferno": "warlock", "Ritual of Doom": "warlock",
}


def grimoire_records(data) -> dict:
    """{Grimoire item: "spell|demon|name|rank"}: the spell it teaches, the demon that learns it (imp, voidwalker,
    succubus, felhunter; warlock = the warlock's own), the spell's name and rank number (0 without one)."""
    spells = {num(r["Id"]): r for r in rows_as_dicts(data["spell_template"])}
    out = {}
    for r in rows_as_dicts(data["item_template"]):
        if num(r["class"]) != 9 or not str(r["name"]).startswith("Grimoire"):
            continue
        use = spells.get(num(r["spellid_1"])) or {}
        taught = next((num(use.get(f"EffectTriggerSpell{i}")) for i in (1, 2, 3)
                       if num(use.get(f"Effect{i}")) == LEARN and num(use.get(f"EffectTriggerSpell{i}"))), 0)
        t = spells.get(taught) or {}
        name = str(t.get("SpellName") or "")
        demon = GRIMOIRE_DEMON.get(name)
        if not demon:
            continue
        m = re.match(r"Rank (\d+)", str(t.get("Rank1") or ""))
        out[num(r["entry"])] = f"{taught}|{demon}|{name}|{m.group(1) if m else 0}"
    return out


# What trainers teach besides recipes and weapon skills (2026-12-08, the user's call: profession ranks, poisons and
# class spells don't count as collectibles, but the data stays at hand for other uses). Per learned spell: the kind of
# trainer (class, riding, profession, pet: creature_template.TrainerType 0-3), the trainer's class (UnitClass ids, class
# and pet trainers), the skill line a row needs (profession ranks), the level a row needs, the spell's name and rank,
# and every trainer teaching it. A row's spell is followed once through effect 36 to what it learns.
TRAINER_KIND = {0: "class", 1: "riding", 2: "profession", 3: "pet"}


def trainspell_records(data, crafts: set) -> dict:
    spells = {num(r["Id"]): r for r in rows_as_dicts(data["spell_template"])}

    def learned(sid):
        s = spells.get(sid) or {}
        for i in (1, 2, 3):
            if num(s.get(f"Effect{i}")) == LEARN and num(s.get(f"EffectTriggerSpell{i}")):
                return num(s[f"EffectTriggerSpell{i}"])
        return sid

    rows_by = {"npc_trainer": {}, "npc_trainer_template": {}}
    for table, into in rows_by.items():
        for r in rows_as_dicts(data[table]):
            into.setdefault(num(r["entry"]), []).append(r)
    found = {}
    for c in rows_as_dicts(data["creature_template"]):
        entry = num(c["Entry"])
        rows = rows_by["npc_trainer"].get(entry, []) + rows_by["npc_trainer_template"].get(num(c.get("TrainerTemplateId") or 0), [])
        if not rows:
            continue
        kind = TRAINER_KIND.get(num(c.get("TrainerType") or 0), "class")
        cls = num(c.get("TrainerClass") or 0) if kind in ("class", "pet") else 0
        for r in rows:
            sid = learned(num(r["spell"]))
            if sid in crafts or sid in WEAPON_SKILLS or sid not in spells:
                continue
            e = found.setdefault(sid, {"kind": kind, "class": cls, "skill": 0, "level": 0, "trainers": set()})
            e["trainers"].add(entry)
            e["skill"] = e["skill"] or num(r.get("reqskill") or 0)
            lv = num(r.get("reqlevel") or 0)
            e["level"] = min(e["level"], lv) if e["level"] and lv else (e["level"] or lv)
    out = {}
    for sid, e in found.items():
        sp = spells[sid]
        name = str(sp.get("SpellName") or "").replace("|", "/")
        rank = str(sp.get("Rank1") or "").replace("|", "/")
        out[sid] = "|".join([e["kind"], str(e["class"] or ""), str(e["skill"] or ""), str(e["level"] or ""), name, rank,
                             pack_ids(sorted(e["trainers"]))[2:]])
    return out


def forever_class_trainers(trainspells: dict, fdb: dict | None, data: dict | None = None) -> int:
    """ForeverDB's classTrainers (Forever's own, which classic-db's npc_trainer lacks) as trainers of every class spell
    of their class (`trainspell` records of kind "class"), in place. Only trainers classic-db lists for no spell at all:
    its own trainers keep the spells it gives them (a Classic trainer ForeverDB names may not teach every rank), and
    with `data` none classic-db says aren't trainers of that class (npc_use.fdb_class_trainers). Returns how many
    trainers were new."""
    from achieved_npc_use import fdb_class_trainers
    width = schema.width("trainspell")
    new = set()
    known = set()
    for rec in trainspells.values():
        body = (rec.split("|") + [""] * width)[6]
        known |= set(unpack_ids("1:" + body)) if body else set()
    by_class = {c: npcs - known for c, npcs in fdb_class_trainers(data, fdb).items()}
    for sid, rec in trainspells.items():
        f = (rec.split("|") + [""] * width)[:width]
        cls = int(f[1]) if f[0] == "class" and f[1].isdigit() else 0
        if cls not in by_class:
            continue
        have = set(unpack_ids("1:" + f[6])) if f[6] else set()
        add = by_class[cls] - have
        if add:
            new |= add
            f[6] = pack_ids(have | add)[2:]
            trainspells[sid] = "|".join(f).rstrip("|")
    return len(new)


# World events and holidays (2026-11-25, the user's ask: an Events category in Current Zone and the mini list, each
# event with its quests, vendors and drops, kept out of the zone's other lists). classic-db's game_event entries,
# grouped into the events a player knows (its several Darkmoon Faire, Scourge Invasion, AQ War Effort ... entries are
# one each); the technical ones (day and night, bells, fishing seasons, Edge of Madness' rotation, build stages
# before the Faire opens) stay out. Record number = the event's place in this list; key = ACHIEVED's own name for it.
EVENTS = (
    ("lunar", (7,)), ("love", (8,)), ("noblegarden", (9,)), ("children", (10,)), ("midsummer", (1,)),
    ("harvest", (33,)), ("hallows", (12, 24, 25)), ("winterveil", (2, 21)), ("newyear", (6,)),
    ("darkmoon", (4, 5)), ("fishing", (14, 15, 34)), ("calltoarms", (18, 19, 20)),
    ("elemental", (11, 13, 38, 39)), ("scourge", (17,) + tuple(range(89, 100))),
    ("aq", (22,) + tuple(range(120, 128)) + tuple(range(131, 136))),
)
# holiday quest sorts (QuestSort, the quest's ZoneOrSort below 0) -> event key
EVENT_SORTS = {-366: "lunar", -376: "love", -1002: "children", -369: "midsummer", -1005: "harvest", -1003: "hallows",
               -364: "darkmoon", -1006: "newyear"}


def event_records(data) -> dict:
    """{n: "key|npcs|quests"}: per event (EVENTS order, from 1) the creatures that spawn only during it (every spawn of
    theirs is one of the event's game_event_creature rows) and its quests: game_event_quest's, the holiday quest sorts',
    and the quests those creatures give. npcs/quests: IdSet bodies (no "1:")."""
    if "game_event_creature" not in data:
        return {}
    group = {e: key for key, entries in EVENTS for e in entries}
    spawns, event_guid = {}, {}
    for r in rows_as_dicts(data["creature"]):
        spawns.setdefault(num(r["id"]), set()).add(num(r["guid"]))
    for r in rows_as_dicts(data["game_event_creature"]):
        e = num(r["event"])
        if e > 0 and e in group:
            event_guid[num(r["guid"])] = group[e]
    npcs = {}
    for npc, guids in spawns.items():
        keys = {event_guid.get(g) for g in guids}
        if len(keys) == 1 and None not in keys:  # (every spawn is this event's)
            npcs.setdefault(keys.pop(), set()).add(npc)
    quests = {}
    for r in rows_as_dicts(data["game_event_quest"]):
        key = group.get(num(r["event"]))
        if key:
            quests.setdefault(key, set()).add(num(r["quest"]))
    for r in rows_as_dicts(data["quest_template"]):
        key = EVENT_SORTS.get(num(r.get("ZoneOrSort") or 0))
        if key:
            quests.setdefault(key, set()).add(num(r["entry"]))
    npc_event = {n: key for key, s in npcs.items() for n in s}
    for r in rows_as_dicts(data["creature_questrelation"]):
        key = npc_event.get(num(r["id"]))
        if key:
            quests.setdefault(key, set()).add(num(r["quest"]))
    out = {}
    for i, (key, _) in enumerate(EVENTS, 1):
        n, q = npcs.get(key, set()), quests.get(key, set())
        if n or q:
            out[i] = "|".join([key, pack_ids(n)[2:] if n else "", pack_ids(q)[2:] if q else ""]).rstrip("|")
    return out


ALLIANCE_RACES, HORDE_RACES = 77, 178  # human, dwarf, night elf, gnome / orc, undead, tauren, troll


def creature_sides(data) -> dict:
    """A creature's side from classic-db alone (the dump has no faction templates): the quests that creatures of its
    faction template give or take. Ten times more one side's race-locked quests than the other's (and at least 3) =
    that side ("A" / "H"); race-locked quests of both = "N" (Booty Bay, Gadgetzan); no evidence = no entry."""
    races = {num(r["entry"]): num(r.get("RequiredRaces") or 0) for r in rows_as_dicts(data["quest_template"])}
    faction = {num(r["Entry"]): num(r.get("Faction") or 0) for r in rows_as_dicts(data["creature_template"])}
    tally = {}
    for table in ("creature_questrelation", "creature_involvedrelation"):
        for r in rows_as_dicts(data.get(table) or ((), ())):
            f, mask = faction.get(num(r["id"])), races.get(num(r["quest"]), 0)
            if f is None or not mask:
                continue
            t = tally.setdefault(f, [0, 0])
            if mask & ALLIANCE_RACES and not mask & HORDE_RACES:
                t[0] += 1
            elif mask & HORDE_RACES and not mask & ALLIANCE_RACES:
                t[1] += 1
    side_of = {}
    for f, (a, h) in tally.items():
        if a >= 3 and a >= 10 * h:
            side_of[f] = "A"
        elif h >= 3 and h >= 10 * a:
            side_of[f] = "H"
        elif a and h:
            side_of[f] = "N"
    return {entry: side_of[f] for entry, f in faction.items() if f in side_of}


# Creature types left out of the zone list (This zone page, 2026-11-15): critters, "not specified" (triggers, bunnies)
# and totems. Everything else with a spawn gets a place, so the page can tell which creatures live in a zone.
NOT_CREATURES = {8, 10, 11}
ZONE_SPAWNS = 2  # spawns kept for a creature only the zone list needs (its zone is judged from them)


def map_to_world(build: str):
    """(uiMap, x %, y %) -> "map:x:y" in the server's world coordinates, from the client's UiMapAssignment (the zone's
    rectangle on the world). Checked 2026-11-18 on 1,144 NPCs ForeverDB and classic-db both place: 3 yards apart
    (median), 5.5 at the 90th percentile. nil for a map without an assignment (an instance)."""
    import achieved_dbcache as dbcache
    try:
        rows = dbcache.shipped("UiMapAssignment", build)
    except Exception as e:  # offline, not cached
        print(f"No UiMapAssignment for {build} ({e}): Forever's NPCs get no spawns", file=sys.stderr)
        return lambda ui, x, y: None
    by = {}
    for r in rows.values():
        if r["OrderIndex"] == "0" and r["WMOGroupID"] == "0":
            by.setdefault(int(r["UiMapID"]), r)

    def convert(ui, x, y):
        a = by.get(ui)
        if not a:
            return None
        f = lambda k: float(a[k])  # noqa: E731
        u = (x / 100 - f("UiMin_0")) / (f("UiMax_0") - f("UiMin_0"))
        v = (y / 100 - f("UiMin_1")) / (f("UiMax_1") - f("UiMin_1"))
        wx = f("Region_3") - v * (f("Region_3") - f("Region_0"))  # map down = world x falling
        wy = f("Region_4") - u * (f("Region_4") - f("Region_1"))  # map right = world y falling
        return f"{int(a['MapID'])}:{round(wx)}:{round(wy)}"
    return convert


WIKI_COUNTS = {"drops": 0, "vendors": 0, "starts": 0, "places": 0}  # (what warcraft.wiki.gg added to the item sources)


def forever_places(att: dict | None, fdb: dict | None, build: str, wiki: dict | None = None) -> dict:
    """{npc: (name, ["map:x:y"], side)} for the NPCs ForeverDB's players saw in Forever (vendors, trainers) and the
    ones ATT places (vendors, quest givers); ForeverDB first (seen in the game). Last, warcraft.wiki.gg's creatures
    (2026-12-09; achieved_wiki_apply.places: its {{co|x|y|zone}} by the client's zone maps)."""
    convert = map_to_world(build)
    out = {}
    for npc, (name, _title, ui, x, y, side) in ((fdb or {}).get("vendors") or {}).items():
        spot = convert(int(ui), float(x), float(y)) if ui and x is not None else None
        out[int(npc)] = (str(name), [spot] if spot else [], side if side in ("A", "H") else "")
    names = (att or {}).get("names") or {}
    for npc, c in ((att or {}).get("npcs") or {}).items():
        if int(npc) in out or not names.get(npc) or len(c) < 3 or not c[2]:
            continue
        spot = convert(int(c[2]), float(c[0]), float(c[1]))
        out[int(npc)] = (names[npc][0], [spot] if spot else [], "")
    # a quest's coordinate in ATT is where its giver stands (one giver only: else it can't be told whose)
    for q in ((att or {}).get("quests") or {}).values():
        givers, cs = q.get("giver") or [], q.get("coords") or []
        if len(givers) != 1 or not cs or len(cs[0]) < 3 or not cs[0][2] or givers[0] in out:
            continue
        name = names.get(str(givers[0]))
        spot = convert(int(cs[0][2]), float(cs[0][0]), float(cs[0][1]))
        if name and spot:
            out[givers[0]] = (name[0], [spot], "")
    if wiki:
        import achieved_wiki_apply as wiki_of
        for npc, place in wiki_of.places(wiki, zone_ids(build), convert).items():
            out.setdefault(npc, place)
    return out


FDB_RARE_COUNTS = {"added": 0, "rank": 0, "respawn": 0}
FDB_PET_COUNTS = {"tame": 0, "places": 0, "families": 0, "speed": 0}


NON_LATIN = re.compile(r"[^\x00-\u024f\u2000-\u206f]")  # beyond Latin script and general punctuation


def english_names(fdb: dict, data: dict, cache_file: pathlib.Path | None = None) -> dict:
    """ForeverDB 0.76.1 ships some beasts' names in Russian (Pets.lua: 521 Lupos, 1194 Mountain Buzzard, 1225 Ol' Sooty;
    2026-11-26), which then landed in npcpos and tame. In place: a non-Latin name in ForeverDB's `pets` or `rares` takes
    classic-db's creature name, else the client's creature cache's (achieved_wdb.py); with neither the record is dropped.
    Returns counts."""
    counts = {"fixed": 0, "dropped": 0}
    english = None
    for section in ("pets", "rares"):
        records = fdb.get(section) or {}
        for npc in list(records):
            name = (records[npc] or {}).get("name") or ""
            if not NON_LATIN.search(name):
                continue
            if english is None:
                english = {num(r["Entry"]): str(r.get("Name") or "") for r in rows_as_dicts(data["creature_template"])}
                cache = cache_file or CREATURES
                if cache.exists():
                    for k, v in (json.loads(cache.read_text(encoding="utf-8")).get("creatures") or {}).items():
                        english.setdefault(int(k), v[0] if v else "")
            good = english.get(int(npc)) or ""
            if good and not NON_LATIN.search(good):
                records[npc]["name"] = good
                counts["fixed"] += 1
            else:
                del records[npc]
                counts["dropped"] += 1
    return counts


def fdb_pets(tame: dict, places: dict, fdb: dict | None, build: str) -> dict:
    """ForeverDB's tameable beasts and families (PLAN.md F5, 2026-11-19; Pets.lua): beasts `tame` lacks join it
    ("family|min|max|rank|name") and npcpos (their spots, seen in Forever first); returns the `petfamily` records
    (family -> "name|diet|abilities": food types and each ability's first-rank spell id)."""
    FDB_PET_COUNTS.update({k: 0 for k in FDB_PET_COUNTS})
    pets = (fdb or {}).get("pets") or {}
    convert = map_to_world(build) if pets else None
    for npc, b in sorted((int(k), v) for k, v in pets.items()):
        if npc in tame and b.get("speed"):  # (the leftovers: attack speed, the 6th field)
            f = (tame[npc].split("|") + [""] * schema.width("tame"))[:schema.width("tame")]
            f[5] = ("%.1f" % b["speed"]).rstrip("0").rstrip(".")
            tame[npc] = "|".join(f).rstrip("|")  # (no empty trailing fields)
            FDB_PET_COUNTS["speed"] += 1
        if npc not in tame:
            lo, hi = (b.get("levels") or [0, 0])[:2]
            tame[npc] = "|".join([str(b["family"]), str(lo or ""), str(hi or lo or ""), str(b.get("rank") or 0),
                                  b["name"].replace("|", "/")] + ([("%.1f" % b["speed"]).rstrip("0").rstrip(".")]
                                                                  if b.get("speed") else []))
            FDB_PET_COUNTS["tame"] += 1
        if npc not in places:
            spawns = [s for s in (convert(ui, x, y) for ui, x, y in b.get("spots") or []) if s][:MAX_SPAWNS]
            if spawns:
                places[npc] = "|".join([b["name"].replace("|", "/"), ",".join(spawns), "", "", str(b.get("rank") or "")])
                FDB_PET_COUNTS["places"] += 1
    out = {}
    for fam, f in sorted((int(k), v) for k, v in ((fdb or {}).get("petFamilies") or {}).items()):
        # (2026-11-20) spec, mods "health,armor,damage" and every rank: "Name=spell@level,...;Name=..." in the order of
        # abilities; spec and mods are filled by the caller (family_mods, family_spec)
        ranks = ";".join(name.replace("|", "/").replace(";", ",").replace("=", "-") + "="
                         + ",".join(f"{sid}@{lv}" for sid, lv in rk) for name, rk in f.get("ranks") or [])
        out[fam] = "|".join([f["name"].replace("|", "/"), ",".join(f.get("diet") or []),
                             ",".join(str(a) for a in f.get("abilities") or []), "", "", ranks]).rstrip("|")
    FDB_PET_COUNTS["families"] = len(out)
    return out





def fdb_rares(places: dict, fdb: dict | None, build: str) -> None:
    """ForeverDB's rares (PLAN.md F4, 2026-11-19; Rares.lua via achieved_fdb_read "rares") into npcpos, in place: a rare
    npcpos lacks joins with up to MAX_SPAWNS of its spots (seen in Forever first) as world coordinates; an empty rank
    or level is filled; `respawn` = "lo-hi" in seconds (the 7th field)."""
    FDB_RARE_COUNTS.update({k: 0 for k in FDB_RARE_COUNTS})
    rares = (fdb or {}).get("rares") or {}
    if not rares:
        return
    convert = map_to_world(build)
    for npc, r in sorted((int(k), v) for k, v in rares.items()):
        lv = r.get("levels") or [0, 0]
        level = (str(lv[0]) if lv[0] == lv[1] else f"{lv[0]}-{lv[1]}") if lv[0] else ""
        if npc not in places:
            spawns = [s for s in (convert(ui, x, y) for ui, x, y in r.get("spots") or []) if s][:MAX_SPAWNS]
            if not spawns:
                continue
            places[npc] = "|".join([r["name"].replace("|", "/"), ",".join(spawns), "", "", str(r.get("rank") or ""),
                                    level])
            FDB_RARE_COUNTS["added"] += 1
        f = (places[npc].split("|") + [""] * schema.width("npcpos"))[:schema.width("npcpos")]
        if f[4] in ("", "0") and r.get("rank"):
            f[4] = str(r["rank"])
            FDB_RARE_COUNTS["rank"] += 1
        if not f[5] and level:
            f[5] = level
        lo, hi = (r.get("respawn") or [0, 0])[:2]
        if lo:
            f[6] = f"{lo}-{hi or lo}"
            FDB_RARE_COUNTS["respawn"] += 1
        while f and f[-1] == "":
            f.pop()
        places[npc] = "|".join(f)


# (2026-12-10, the user's ask: where every creature roams, not only rares) npcroam: see achieved_schema.py
ROAM_NEAR = 8  # yards: a spawn this close to one already kept adds nothing a zone map can show (4 px at full zoom)
ROAM_WANDER_MIN = 3  # yards: classic-db's default spawndist (5) on a standing creature is noise below this
ROAM_PATH_TOL = 3  # yards: a patrol point this close to the straight line between its neighbours is dropped
ROAM_COUNTS = {"creatures": 0, "more": 0, "wander": 0, "paths": 0, "points": 0, "seen": 0, "pool": 0}


def simplify(pts: list, tol: float) -> list:
    """Douglas-Peucker on [(x, y)]: the points that keep the line within `tol` of the original"""
    if len(pts) < 3:
        return list(pts)
    (ax, ay), (bx, by) = pts[0], pts[-1]
    dx, dy = bx - ax, by - ay
    length = (dx * dx + dy * dy) ** 0.5
    best, at = -1.0, 0
    for i in range(1, len(pts) - 1):
        px, py = pts[i]
        d = (((px - ax) ** 2 + (py - ay) ** 2) ** 0.5 if length == 0
             else abs(dy * px - dx * py + bx * ay - by * ax) / length)
        if d > best:
            best, at = d, i
    if best <= tol:
        return [pts[0], pts[-1]]
    return simplify(pts[:at + 1], tol)[:-1] + simplify(pts[at:], tol)


def spot_list(spots: list) -> str:
    """[(map, x, y)] -> "0:-1234:567;-1240:580;1:..." : the map is written when it changes, else only "x:y"
    (Core/Where.lua's Roam reads it; a record's spots are almost always on one map)"""
    out, last = [], None
    for m, x, y in spots:
        out.append(f"{x}:{y}" if m == last else f"{m}:{x}:{y}")
        last = m
    return ";".join(out)


def npc_roam(data, places: dict, fdb: dict | None = None, build: str | None = None) -> dict:
    """{npc: npcroam record} for every real creature classic-db spawns (critters, totems and NOT_REAL names left out)
    and every creature npcpos lists: the spawns npcpos leaves out, how far it wanders, its patrol paths, the spots
    ForeverDB's players saw it at in Forever, how many spots hold it at once. Only creatures where one of these says
    something get a record."""
    ROAM_COUNTS.update({k: 0 for k in ROAM_COUNTS})
    templates = {num(r["Entry"]): r for r in rows_as_dicts(data["creature_template"])}

    def real(npc):
        if npc in places:
            return True
        r = templates.get(npc)
        return (r is not None and not NOT_REAL.search(r.get("Name") or "")
                and num(r.get("CreatureType") or 0) not in NOT_CREATURES)

    # a spawn with id 0 is one of several creatures (creature_spawn_entry): each of them may stand there
    alt = {}
    for r in rows_as_dicts(data.get("creature_spawn_entry") or ([], [])):
        alt.setdefault(num(r["guid"]), []).append(num(r["entry"]))
    guid_path, entry_path = {}, {}
    for r in rows_as_dicts(data.get("creature_movement") or ([], [])):
        guid_path.setdefault(num(r["Id"]), []).append((num(r["Point"]), float(r["PositionX"]), float(r["PositionY"])))
    for r in rows_as_dicts(data.get("creature_movement_template") or ([], [])):
        if num(r["PathId"]) == 0:  # (other path ids are walked only when a script says so)
            entry_path.setdefault(num(r["Entry"]), []).append(
                (num(r["Point"]), float(r["PositionX"]), float(r["PositionY"])))
    limit = {num(r["entry"]): num(r["max_limit"]) for r in rows_as_dicts(data.get("pool_template") or ([], []))}
    guid_pool = {num(r["guid"]): num(r["pool_entry"]) for r in rows_as_dicts(data.get("pool_creature") or ([], []))}
    entry_pool = {num(r["id"]): num(r["pool_entry"])
                  for r in rows_as_dicts(data.get("pool_creature_template") or ([], []))}
    spawns = {}
    for r in rows_as_dicts(data["creature"]):
        guid, npc = num(r["guid"]), num(r["id"])
        for e in ([npc] if npc else alt.get(guid, [])):
            if real(e):
                spawns.setdefault(e, []).append(r)

    def near(kept, m, x, y):
        return any(k[0] == m and (k[1] - x) ** 2 + (k[2] - y) ** 2 <= ROAM_NEAR * ROAM_NEAR for k in kept)

    def parse(text):
        out = []
        for tok in (text or "").split(";"):
            p = tok.split(":")
            if len(p) == 3:
                out.append((int(p[0]), int(p[1]), int(p[2])))
        return out

    rares = {int(k): v for k, v in ((fdb or {}).get("rares") or {}).items()}
    convert = map_to_world(build) if rares and build else None
    out = {}
    for npc in sorted(set(spawns) | {n for n, r in rares.items() if r.get("seen")}):
        mine = spawns.get(npc, [])
        base = parse((places.get(npc, "").split("|") + [""])[1])
        kept, more = list(base), []
        for r in mine:
            m, x, y = num(r["map"]), round(float(r["position_x"])), round(float(r["position_y"]))
            if not near(kept, m, x, y):
                kept.append((m, x, y))
                more.append((m, x, y))
        wander = 0
        strays = sorted(float(r["spawndist"]) for r in mine if num(r["MovementType"]) == 1)
        if strays and 2 * len(strays) >= len(mine):
            mid = strays[len(strays) // 2]
            wander = round(mid) if mid >= ROAM_WANDER_MIN else 0
        paths, seen_paths = [], set()
        for r in mine:
            pts = guid_path.get(num(r["guid"]))
            if not pts and num(r["MovementType"]) == 2:
                pts = entry_path.get(npc)
            if not pts:
                continue
            line = [(round(x), round(y)) for _, x, y in sorted(pts)]
            line = simplify(line, ROAM_PATH_TOL)
            key = tuple(line)
            if len(line) < 2 or key in seen_paths:
                continue
            seen_paths.add(key)
            paths.append(f"{num(r['map'])}:" + " ".join(f"{x},{y}" for x, y in line))
            ROAM_COUNTS["points"] += len(line)
        seen = []
        rare = rares.get(npc) or {}
        if rare.get("seen") and convert:
            got = []
            for ui, x, y in rare.get("spots") or []:
                s = convert(int(ui), float(x), float(y))
                if s:
                    m, wx, wy = (int(v) for v in s.split(":"))
                    if not near(got, m, wx, wy):
                        got.append((m, wx, wy))
                        seen.append((m, wx, wy))
        pool = rare.get("pool") or 0
        if not pool and mine:
            pools = {guid_pool.get(num(r["guid"]), entry_pool.get(npc)) for r in mine}
            if None not in pools and all(limit.get(p) for p in pools):
                total = sum(limit[p] for p in pools)
                pool = total if total < len(mine) else 0
        if not (more or wander or paths or seen or pool):
            continue
        f = [spot_list(more), str(wander or ""), ";".join(paths), spot_list(seen), str(pool or "")]
        while f and f[-1] == "":
            f.pop()
        out[npc] = "|".join(f)
        ROAM_COUNTS["creatures"] += 1
        ROAM_COUNTS["more"] += len(more)
        ROAM_COUNTS["wander"] += bool(wander)
        ROAM_COUNTS["paths"] += len(paths)
        ROAM_COUNTS["seen"] += bool(seen)
        ROAM_COUNTS["pool"] += bool(pool)
    return out


def npc_places(data, wanted: set, more_names: dict | None = None, more: dict | None = None) -> dict:
    """Name, up to MAX_SPAWNS spawns ("map:x:y", world coordinates as the server has them), side, creature type, rank
    and level range of the creatures ACHIEVED shows on a map (recipe and reagent vendors, profession trainers, recipe
    quest givers, recipe droppers) and, with ZONE_SPAWNS spawns, of every other creature the This zone page lists:
    real (NOT_REAL), not a critter, trigger or totem, and on no side (a side = a faction's townsfolk)."""
    templates = {num(r["Entry"]): r for r in rows_as_dicts(data["creature_template"])}
    names = {e: (r.get("Name") or "").replace("|", "/") for e, r in templates.items()}
    for npc, name in (more_names or {}).items():  # (Forever's own vendors: AllTheThings' names)
        names.setdefault(npc, name.replace("|", "/"))
    sides = creature_sides(data) if "quest_template" in data else {}

    def listed(npc):
        if npc in wanted:
            return MAX_SPAWNS
        r = templates.get(npc)
        if r is None or npc in sides or NOT_REAL.search(names.get(npc, "")):
            return 0
        if num(r.get("CreatureType") or 0) in NOT_CREATURES:
            return 0
        return ZONE_SPAWNS

    spawns, keep = {}, {}
    for r in rows_as_dicts(data["creature"]):
        npc = num(r["id"])
        if npc not in keep:
            keep[npc] = listed(npc)
        if keep[npc]:
            lst = spawns.setdefault(npc, [])
            if len(lst) < keep[npc]:
                lst.append(f"{num(r['map'])}:{round(float(r['position_x']))}:{round(float(r['position_y']))}")

    def extra(npc):
        r = templates.get(npc) or {}
        lo, hi = num(r.get("MinLevel") or 0), num(r.get("MaxLevel") or 0)
        level = "" if not lo else (str(lo) if hi in (0, lo) else f"{lo}-{hi}")
        return f"{num(r.get('CreatureType') or 0)}|{num(r.get('Rank') or 0)}|{level}"

    # (a creature without a spawn still gets its name: sellers and droppers spawned by scripts showed as "#id")
    # Forever's own NPCs (forever_places: ForeverDB's seen-in-Forever spots, ATT's): a spawn where classic-db has none
    for npc, (name, lst, side) in (more or {}).items():
        if npc not in spawns and lst:
            spawns[npc] = lst[:MAX_SPAWNS]
        names.setdefault(npc, name.replace("|", "/"))
        if side and npc not in sides:
            sides[npc] = side
    ids = {npc for npc in wanted if npc in spawns or names.get(npc)} | set(spawns)
    return {npc: f"{names.get(npc, '')}|{';'.join(spawns.get(npc, []))}|{sides.get(npc, '')}|{extra(npc)}" for npc in ids}


DROPPERS = set()  # creatures that drop a recipe item (top drops), filled by source_records


def wanted_npcs(data, trainers: dict, cooking: dict, recipes: dict | None = None) -> set:
    recipe_items = {num(r["entry"]) for r in rows_as_dicts(data["item_template"]) if num(r["class"]) == 9}
    # gear (2026-11-14, the Gear page's recommendations): its vendors and its quest givers get places too
    gear_items = {num(r["entry"]) for r in rows_as_dicts(data["item_template"])
                  if num(r["class"]) in (2, 4) and num(r["InventoryType"]) > 0}
    recipe_items_or_gear = recipe_items | gear_items
    reagents = set()
    for rec in cooking.values():
        for part in rec.split("|")[3].split(","):
            if part:
                reagents.add(int(part.split(":")[0]))
    for rec in (recipes or {}).values():  # (2026-11-18: every profession's reagents get their vendors' places)
        f = rec.split("|")
        for part in (f[5] if len(f) > 5 else "").split(","):
            if part:
                reagents.add(int(part.split(":")[0]))
    want = set(DROPPERS)
    for npc, item in vendor_pairs(data):
        if item in recipe_items_or_gear or item in reagents:
            want.add(npc)
    for npcs in trainers.values():
        want |= npcs
    # every quest giver (2026-11-22; before: the givers of quests rewarding gear or recipes): Current Zone files a
    # quest under the zone its giver stands in, placed in game (the zone rectangles here put Nesingwary's camp in
    # Westfall)
    for r in rows_as_dicts(data["creature_questrelation"]):
        want.add(num(r["id"]))
    return want


# The specialization spells (2026-11-18): Blacksmithing's Armorsmith, Weaponsmith and its three masters,
# Leatherworking's Dragonscale, Elemental and Tribal, Engineering's Gnomish and Goblin.
SPECS = {9788, 9787, 17039, 17040, 17041, 10656, 10658, 10660, 20219, 20222}
WEAPON_KIND = {0: "axe", 1: "axe", 4: "mace", 5: "mace", 7: "sword", 8: "sword", 15: "dagger", 6: "polearm", 13: "fist",
               3: "gun", 2: "bow", 18: "crossbow", 19: "wand", 10: "staff", 14: "misc"}
ENCHANT_TARGETS = (("2H Weapon", "2hweapon"), ("Weapon", "weapon"), ("Bracer", "bracer"), ("Chest", "chest"),
                   ("Cloak", "cloak"), ("Gloves", "gloves"), ("Boots", "boots"), ("Shield", "shield"))


def recipe_kind(line: int, name: str, item) -> str:
    """The profession's own type of a recipe (the Type/Target filter of its page; the taxonomy of 2026-11-18, from the
    professions' recipe lists and guides). item: the made item's item_template row, None for an enchant."""
    cls, sub_, slot = (num(item["class"]), num(item["subclass"]), num(item["InventoryType"])) if item else (-1, -1, 0)
    low = name.lower()
    if line == 333:  # enchanting: the slot it enchants, or an item (rods, wands, oils)
        if item is None:
            for word, key in ENCHANT_TARGETS:
                if low.startswith("enchant " + word.lower()):
                    return key
            return "other"
        return "item"
    if line == 171:  # alchemy
        if low.startswith("transmute"):
            return "transmute"
        for word in ("flask", "elixir", "potion"):
            if word in low:
                return word
        if " oil" in low or low.startswith("oil "):
            return "oil"
        return "other"
    if line == 129:  # first aid
        if "bandage" in low:
            return "bandage"
        return "antivenom" if "venom" in low else "other"
    if line == 186:
        return "bar"
    if cls == 4:  # armour
        if line == 202:
            return "goggles" if slot == 1 else ("device" if slot == 12 else "armor")
        if slot == 16 and line in (165, 197):
            return "cloak"
        if sub_ == 6:
            return "shield"
        if line == 197:
            return "cloth" if sub_ == 1 else ("shirt" if sub_ == 0 else "armor")
        if slot == 12:
            return "other"
        return {1: "cloth", 2: "leather", 3: "mail", 4: "plate"}.get(sub_, "armor")
    if cls == 2:  # weapons
        return WEAPON_KIND.get(sub_, "weapon")
    if cls in (1, 11):
        return "bag"
    if cls == 6:
        return "ammo"
    if line == 202:
        if cls == 7:
            return {1: "part", 2: "explosive", 3: "device"}.get(sub_, "other")
        if cls == 0:
            return "firework" if ("firework" in low or "flare" in low or "rocket cluster" in low) else "device"
        return "other"
    if line == 164 and ("sharpening" in low or "weightstone" in low or "grinding" in low):
        return "stone"
    if line == 165 and cls == 0:
        return "kit"
    if cls == 7:
        return "material"
    return "other"


def recipe_specs(data, spells) -> dict:
    """{craft spell: specialization spell} from the trainer rows' ReqAbility (a row's spell may be the teaching spell:
    its craft spell is mapped too)."""
    out = {}
    for r in list(rows_as_dicts(data["npc_trainer"])) + list(rows_as_dicts(data["npc_trainer_template"])):
        for i in (1, 2, 3):
            raw = r.get(f"ReqAbility{i}")
            spec = num(raw) if raw not in (None, "", "NULL") else 0
            if spec in SPECS:
                sid = num(r["spell"])
                out[sid] = spec
                s = spells.get(sid)
                for j in (1, 2, 3):
                    if s and num(s.get(f"Effect{j}")) == LEARN and num(s.get(f"EffectTriggerSpell{j}") or 0):
                        out[num(s[f"EffectTriggerSpell{j}"])] = spec
    return out


def recipe_records(data) -> dict:
    """Every other profession's recipes by craft spell: the profession's skill line, the skill needed, the source (0 =
    trainer, else the recipe item), the item made (0 for an enchant), the spell's English name; then reagents, kind,
    slot, spec, focus, tools, level and quality (see the docstring at the top)."""
    found, spells = craft_spells(data, PROFESSIONS, {CREATE, ENCHANT}, OTHER_STARTERS)
    items = {num(r["entry"]): r for r in rows_as_dicts(data["item_template"])}
    trainer_spec = recipe_specs(data, spells)
    out = {}
    for c, (line, skill, source) in found.items():
        s = spells[c]
        name = (s.get("SpellName") or "").replace("|", "/")
        made = made_item(s)
        item = items.get(made) if made else None
        spec = num(items[source].get("requiredspell") or 0) if source in items else 0
        if spec not in SPECS:
            spec = trainer_spec.get(c, 0)
        slot = num(item["InventoryType"]) if item and num(item["class"]) in (2, 4) else 0
        level = num(item["RequiredLevel"]) if item else 0
        quality = num(item["Quality"]) if item else ""
        out[c] = "|".join(str(v) for v in (
            line, skill, source, made, name, reagent_list(s), recipe_kind(line, name, item), slot or "", spec or "",
            num(s.get("RequiresSpellFocus") or 0) or "", tool_list(s), level or "", quality))
    return out


# ForeverDB's profession table (2026-11-19, Recipes.lua via achieved_fdb_read): Forever's recipes, ranks, reagents and
# skill-up points. Profession name -> skill line; Skinning, Herbalism and Fishing only have camp crafts (no page)
FDB_LINES = {"Alchemy": 171, "Blacksmithing": 164, "Enchanting": 333, "Engineering": 202, "Leatherworking": 165,
             "Tailoring": 197, "First Aid": 129, "Mining": 186, "Cooking": COOKING}


def focus_ids(build: str) -> dict:
    """{place name: spell focus id} from the client's SpellFocusObject table (Forever's new stations: Loom, Sewing
    Machine, Tanning Rack ...); {} offline. A name used twice keeps its lowest id."""
    import achieved_dbcache as dbcache
    try:
        table = dbcache.shipped("SpellFocusObject", build)
    except Exception as e:
        print(f"No SpellFocusObject for {build} ({e}): ForeverDB's places stay unnamed", file=sys.stderr)
        return {}
    out = {}
    for k, r in sorted(table.items(), key=lambda x: int(x[0])):
        out.setdefault(r.get("Name_lang"), int(k))
    return out


def item_names(data, client: dict | None) -> tuple[dict, dict]:
    """(2026-12-11, data_implementation.md 2.2) ({item: English name}, {item: German name where it differs}): the
    client's item table with hotfixes (forever_client_items.json: name, de), else classic-db's item_template name.
    Placeholder and test names stay: the search's own filter decides what to show."""
    en, de = {}, {}
    for r in rows_as_dicts(data["item_template"]):
        if r.get("name"):
            en[num(r["entry"])] = str(r["name"]).replace("|", "/")
    for iid, c in ((client or {}).get("items") or {}).items():
        if c.get("name"):
            en[int(iid)] = str(c["name"]).replace("|", "/")
        if c.get("de"):
            de[int(iid)] = str(c["de"]).replace("|", "/")
    return en, de


def recipe_yield(f: dict) -> str:
    """ForeverDB's count of a recipe as the `yield` field: "" for one, "3", or "2-4" when it makes a random count
    (fewest and most given; count is then their average). 2026-12-11."""
    lo, hi = int(f.get("fewest") or 0), int(f.get("most") or 0)
    if hi and lo and hi != lo:
        return f"{lo}-{hi}"
    n = int(f.get("count") or 1)
    return str(n) if n > 1 else ""


def fdb_recipes(fdb: dict, data, client: dict | None, cooking: dict, recipes: dict, build: str) -> dict:
    """Lay ForeverDB's profession table over classic-db's recipes, in place; returns counts.
    New recipes join (their made item's kind, slot, level and quality from classic-db or the client's item table);
    shared ones take ForeverDB's rank (unless it marks it as Classic trainer data), reagents, made item and where it's
    learned (when it knows: "i<item>" a recipe item, "t"/"a" a trainer or automatic = 0). Every recipe it knows gets
    yellow | green | grey (the skill where it turns yellow, green, grey) as three fields at the end.
    A new recipe nobody knows the source of gets source -1 ("not known"), never "trainer"; a rank ForeverDB gives as 0
    (it does for ranks it doesn't know: Smelt Azerothium 0, yellow at 275) stays empty."""
    rows = {num(r["entry"]): r for r in rows_as_dicts(data["item_template"])}
    items = (client or {}).get("items", {})
    names = {}
    for iid, r in sorted(rows.items(), reverse=True):  # lowest id wins
        names[str(r.get("name") or "")] = iid
    focus = focus_ids(build)

    def item_row(iid):
        if iid in rows:
            return rows[iid]
        c = items.get(str(iid))
        if not c:
            return None
        return {"class": c["class"], "subclass": c["sub"], "InventoryType": c["inv"], "RequiredLevel": c.get("req") or 0,
                "Quality": c.get("quality") or 0}

    counts = {"new": 0, "changed": 0, "colours": 0, "skipped": 0, "yield": 0, "cost": 0}
    for sid, f in sorted(fdb.get("recipes", {}).items(), key=lambda x: int(x[0])):
        sid = int(sid)
        line = FDB_LINES.get(f["prof"])
        if not line:
            counts["skipped"] += 1
            continue
        table = cooking if line == COOKING else recipes
        old = table.get(sid)
        n = 9 if line == COOKING else 13
        fields = (old.split("|") + [""] * n)[:n] if old else None
        learned = f.get("learned") or ""
        source = (int(learned[1:]) if learned[:1] == "i" and learned[1:].isdigit() else
                  0 if learned in ("t", "a") else None)
        req = f["skill"] if f["skill"] > 0 and not f.get("classicSkill") else None
        reagents = f.get("reagents") or ""
        made = f.get("item") or 0
        place = focus.get(f.get("focus")) if f.get("focus") else None
        tools = ",".join(str(names[t]) for t in f.get("tools") or [] if t in names)
        if fields is None:  # new
            row = item_row(made) if made else None
            level = num(row["RequiredLevel"]) if row else 0
            if line == COOKING:
                fields = [str(made), str(req or f["skill"] or ""), str(-1 if source is None else source), reagents,
                          f["name"].replace("|", "/"), str(level or ""), "", str(place or ""), tools]
            else:
                kind = recipe_kind(line, f["name"], row)
                slot = num(row["InventoryType"]) if row and num(row["class"]) in (2, 4) else 0
                fields = [str(line), str(req or f["skill"] or ""), str(-1 if source is None else source), str(made),
                          f["name"].replace("|", "/"), reagents, kind, str(slot or ""), "", str(place or ""), tools,
                          str(level or ""), str(num(row["Quality"])) if row else ""]
            counts["new"] += 1
        else:
            before = list(fields)
            r_i, s_i, it_i, re_i = (1, 2, 0, 3) if line == COOKING else (1, 2, 3, 5)
            if req is not None:
                fields[r_i] = str(req)
            if source is not None:
                fields[s_i] = str(source)
            if made and line != 333:
                fields[it_i] = str(made)
            if reagents:
                fields[re_i] = reagents
            if fields != before:
                counts["changed"] += 1
        if f.get("camp") and line != COOKING:  # (PLAN.md F8: Forever's camp crafts, their own type on the page)
            fields[6] = "camp"
        fields += [str(f["yellow"] or ""), str(f["green"] or ""), str(f["grey"] or "")]
        counts["colours"] += 1
        # (2026-12-11, data_implementation.md step 4) how many it makes ("2", or "2-4" when random) and the trainer's
        # cost in copper, as two more fields, only when either is known (records stay as they were otherwise)
        made_n = recipe_yield(f)
        cost = int(f.get("cost") or 0)
        if made_n or cost:
            fields += [made_n, str(cost) if cost else ""]
            counts["yield"] += 1 if made_n else 0
            counts["cost"] += 1 if cost else 0
        table[sid] = "|".join(fields)
    return counts


# every profession's skill line by ForeverDB's name (the camp page lists all of them, 2026-11-19)
ALL_LINES = dict(FDB_LINES, Skinning=393, Herbalism=182, Fishing=356)


def fdb_camp(fdb: dict, client: dict | None) -> dict:
    """Forever's camp features (2026-11-19, the user's ask: a camp page; Recipes.lua's camp tier + Camp.lua): {craft
    spell: the recipe domain's 16 fields + tier | effect | kit (1: a campfire kit)}, every profession's (Skinning,
    Herbalism and Fishing included: they have no page of their own)."""
    items = (client or {}).get("items", {})
    info = fdb.get("camp") or {}
    out = {}
    for sid, f in (fdb.get("recipes") or {}).items():
        if not f.get("camp"):
            continue
        line = ALL_LINES.get(f["prof"])
        made = f.get("item") or 0
        c = info.get(str(made)) or info.get(made) or {}
        if not line:
            continue
        learned = f.get("learned") or ""
        source = (int(learned[1:]) if learned[:1] == "i" and learned[1:].isdigit() else 0 if learned in ("t", "a") else -1)
        row = items.get(str(made)) or {}
        req = c.get("skill") or f.get("skill") or 0
        out[int(sid)] = "|".join(str(v) for v in (
            line, req, source, made, f["name"].replace("|", "/"), c.get("reagents") or f.get("reagents") or "", "camp",
            "", "", "", "", row.get("req") or "", row.get("quality") if row.get("quality") is not None else "",
            f.get("yellow") or "", f.get("green") or "", f.get("grey") or "", c.get("tier") or f["camp"],
            " ".join((c.get("fx") or "").replace("|", "/").split()), c.get("kit") or ""))
    return out


def fdb_favor(fdb: dict, client: dict | None) -> tuple:
    """Merchant's Favor (2026-11-19, the user's ask: a page): ({vendor npc: name | side | skill line (0: the Azeroth
    Commerce Authority's own goods) | "item:price:rank,..."}, {crate item: Favor | "item:count,..." | level}).
    Record 0 holds the currency and the reputations: "cur=3402,A=2586,H=2587"."""
    f = fdb.get("favor") or {}
    if not f:
        return {}, {}
    items = (client or {}).get("items", {})
    ranks = {int(k): v for k, v in (f.get("ranks") or {}).items()}
    vendors = {0: "|||" + ",".join([f"cur={f.get('currency') or 0}"] + [f"{k}={v}" for k, v in sorted((f.get("rep") or {}).items())])}
    for npc, (name, side, prof) in (f.get("vendors") or {}).items():
        offers = (f.get("offers") or {}).get(npc) or (f.get("offers") or {}).get(str(npc)) or {}
        goods = ",".join(f"{i}:{p}" + (f":{ranks[int(i)]}" if int(i) in ranks else "")
                         for i, p in sorted(offers.items(), key=lambda x: (int(x[1]), int(x[0]))))
        vendors[int(npc)] = "|".join([name.replace("|", "/"), side, str(ALL_LINES.get(prof, 0)), goods])
    crates = {}
    for item, favor, fill in f.get("crates") or []:
        crates[int(item)] = f"{favor}|{fill}|{(items.get(str(item)) or {}).get('req') or ''}"
    return vendors, crates


# AllTheThings' zone tree (2026-11-20, the user's ask: Current Zone's Completion view "like All The Things": what ATT
# lists per zone, read by achieved_att_read.zone_tree) as the `zone` domain, one record per uiMap. Every list is
# tokens; a token is an id followed by its flags: H / A (one side only), c<mask> (these classes only, the gear
# record's bits), f<faction>:<standing> (needs that standing with the faction, 4 neutral .. 8 exalted), p (PvP: bought
# with honor or marks), r (a recipe's craft spell, not an item), e<encounter> (a boss: its journal encounter).
#   quests, drops, ach, explore, fp, factions, trainers: tokens joined by ","
#   vendors, rares, bosses, treasures, other: holders joined by ";", each "<holder token>=<item tokens joined by '.'>"
#   (other: items under any other header; holder 0 when they sit under no creature or object)
#   names: ATT's names of the zone's flight paths and chests (the client can't name either by id): "f<id>=<name>" and
#   "o<id>=<name>" joined by "^"
#   visits (2026-12-03, the user: "All The Things lists more remote quests in Darkshore"): quests filed under another
#   map and given there whose own `maps` name this one (they send you here: Business in Auberdine, Stormwind ->
#   Darkshore). ATT's mini list shows a quest in each of those maps. Tokens as quests; events' quests and Library
#   Books stay out (their own categories). A quest ATT places here by a coordinate is given here: the givers find it.
ZONE_BUCKETS = ("quests", "vendors", "rares", "bosses", "treasures", "drops", "other", "trainers", "ach", "explore", "fp",
                "factions")
ZONE_COUNTS: dict = {}


FACTION_ALIASES = {"GNOMEREGAN": "GNOMEREGAN_EXILES"}  # ATT's constant -> the client's name


def faction_key(name: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", name.upper().replace("'", "")).strip("_")


def zone_records(att: dict | None, factions: dict) -> dict:
    """{uiMap: record} from att_forever.json's "zones"; factions: {client faction name: id}"""
    zones = (att or {}).get("zones") or {}
    fp_names = ((att or {}).get("nodeNames") or {}).get("fp") or {}
    obj_names = ((att or {}).get("nodeNames") or {}).get("o") or {}
    by_key = {faction_key(n): i for n, i in factions.items() if n}
    missing = set()

    def faction(v):
        if isinstance(v, int):
            return v
        name = str(v).removeprefix("FACTION_")
        for k in (name, name.removeprefix("FOREVER_"), FACTION_ALIASES.get(name, "")):
            if k in by_key:
                return by_key[k]
        missing.add(str(v))
        return None

    def token(e) -> str:
        t = str(e["id"]) + e.get("side", "")
        if e.get("cls"):
            t += f"c{e['cls']}"
        if e.get("rep"):
            fac = faction(e["rep"][0])
            if fac:
                t += f"f{fac}:{e['rep'][1]}"
        if e.get("pvp"):
            t += "p"
        if e.get("spell"):
            t += "r"
        if e.get("enc"):
            t += f"e{e['enc']}"
        return t

    def holders(list_) -> str:
        seen, out = set(), []
        for h in list_:
            key = (h["id"], h.get("enc"))
            if key in seen:
                continue
            seen.add(key)
            out.append(token(h) + "=" + ".".join(token(i) for i in h.get("items", [])))
        return ";".join(out)

    def tokens(list_) -> str:
        seen, out = set(), []
        for e in list_:
            if not isinstance(e, dict):
                e = {"id": e}
            if e["id"] in seen:
                continue
            seen.add(e["id"])
            out.append(token(e))
        return ",".join(out)

    visits: dict = {}
    for qid, q in sorted(((att or {}).get("quests") or {}).items(), key=lambda x: int(x[0])):
        cat = q.get("cat") or ""
        if cat.startswith("event:") or cat == "header:Library Books":
            continue
        here = {c[2] for c in q.get("coords") or [] if len(c) > 2 and c[2]}
        for m in q.get("ownMaps") or []:
            if m != q.get("map") and m not in here and m not in (q.get("maps") or []):
                side = {"ALLIANCE_ONLY": "A", "HORDE_ONLY": "H"}.get(q.get("races") or "", "")
                visits.setdefault(str(m), []).append(str(qid) + side)

    out = {}
    for ui in sorted(set(zones) | set(visits), key=int):
        f = []
        z = dict(zones.get(ui) or {})
        if z.get("loose"):
            z["other"] = list(z.get("other", [])) + [{"id": 0, "items": z["loose"]}]
        z["factions"] = [dict(e, id=faction(e["id"])) for e in z.get("factions", [])]
        z["factions"] = [e for e in z["factions"] if e["id"]]
        for b in ZONE_BUCKETS:
            v = z.get(b) or []
            f.append(holders(v) if b in ("vendors", "rares", "bosses", "treasures", "other") else tokens(v))
            ZONE_COUNTS[b] = ZONE_COUNTS.get(b, 0) + len(v)
        named = [("f", e["id"], fp_names.get(str(e["id"]))) for e in z.get("fp", [])]
        named += [("o", h["id"], obj_names.get(str(h["id"]))) for h in z.get("treasures", []) if h["id"]]
        f.append("^".join(f"{k}{i}={re.sub(r'[|^=]', '/', n)}" for k, i, n in named if n))
        own = {str(e["id"] if isinstance(e, dict) else e) for e in z.get("quests", [])}
        mine = [v for v in dict.fromkeys(visits.get(ui, [])) if v.rstrip("AH") not in own]
        f.append(",".join(mine))
        ZONE_COUNTS["visits"] = ZONE_COUNTS.get("visits", 0) + len(mine)
        if any(f):
            out[int(ui)] = "|".join(f).rstrip("|")
    if missing:
        print(f"ATT's zone tree: {len(missing)} factions the client's table doesn't name: {sorted(missing)[:12]}")
    return out


def secret_records(att: dict | None) -> dict:
    """{n: record} for the `secret` domain from att_forever.json's "secrets" (achieved_att_read.secrets, 2026-12-03:
    Current Zone's and the mini list's Secrets). Text loses the separators it would break (| ^ ~)."""
    def clean(s) -> str:
        return re.sub(r"[|^~\r\n]+", " ", str(s or "")).strip()
    out = {}
    for n, s in ((att or {}).get("secrets") or {}).items():
        steps = "^".join("~".join((f"{st['k']}{st['id']}", ",".join(str(z) for z in st["zones"]),
                                   ",".join(str(i) for i in st["items"]), st.get("side") or "", clean(st.get("name")),
                                   clean(st.get("desc")))) for st in s["steps"])
        out[int(n)] = "|".join((clean(s["name"]), str(s.get("icon") or ""), clean(s.get("desc")), steps))
    return out


def build(dump: pathlib.Path, out_dir: pathlib.Path, commit: str = "unknown", forever: pathlib.Path | None = None,
          att_file: pathlib.Path | None = None, fdb_file: pathlib.Path | None = None, fdbapi: dict | None = None,
          wiki_file: pathlib.Path | None = None) -> dict:
    """forever: a snapshot of the server's values (data/forever_items.json) to lay over Classic's gear.
    fdbapi: achieved_fdbapi_merge.load()'s answers (--fdbapi; local builds only, see that module).
    fdb_file: data/fdb_forever.json (ForeverDB's addon data, GPL-3.0 + credit): where Forever's vendors stand.
    wiki_file: data/wiki_forever.json (warcraft.wiki.gg, CC BY-SA 4.0; 2026-12-09): drops, goods, quest starters and
    places where the other sources have none."""
    data = read_dump(dump)
    # AllTheThings' Forever data (achieved_att_read.py, MIT; with the Forever build only): vendors' goods and quest
    # rewards join the item sources, its vendors get their names (2026-11-18, ACHIEVED/docs/PLAN.md step 3)
    att = None
    if att_file:  # (the command line passes data/att_forever.json with the Forever build)
        import json
        att = json.loads(att_file.read_text(encoding="utf-8"))
    fdb = None
    if fdb_file:
        import json
        fdb = json.loads(fdb_file.read_text(encoding="utf-8"))
        print(f"ForeverDB names in English: {english_names(fdb, data)}")
    factions =faction_ids(str(fdb.get("build") or "1.60.1.70959")) if fdb and forever else {}
    client_items = None
    if forever and forever.with_name(CLIENT.name).exists():
        import json
        client_items = json.loads(forever.with_name(CLIENT.name).read_text(encoding="utf-8"))
    import achieved_wiki_apply as wiki_of
    wiki = wiki_of.load(wiki_file) if wiki_file else None
    gear, sources, classic, tame = (gear_records(data), source_records(data, att, fdb, factions, client_items, wiki),
                                    classic_ids(data), tame_records(data))
    if fdb:
        print(f"ForeverDB's item facts: {FDB_SOURCE_COUNTS}")
    if wiki:
        print(f"warcraft.wiki.gg's item facts: {WIKI_COUNTS}")
    snap_build, client, leftover = None, None, set()
    if forever:
        import json
        snap = json.loads(forever.read_text(encoding="utf-8"))
        gear, extra = forever_overlay(gear, snap)
        client_file = forever.with_name(CLIENT.name)
        if client_file.exists():
            client = json.loads(client_file.read_text(encoding="utf-8"))
            classic_set = {num(r["entry"]) for r in rows_as_dicts(data["item_template"])}
            gear, counts = client_overlay(gear, client, classic_set)
            print(f"Client tables {client.get('build')} (hotfixes laid over): {counts}")
            if client.get("quests"):  # Forever's quest ids, for /achieved probe quests (classic ids: "quest")
                classic["clientquest"] = pack_ids(client["quests"])
            # Classic items the server said it has no row for (achieved_dbcache.absent; 2026-11-18: 989, T2, ZG, AQ,
            # Naxx): not in the game yet. ACHIEVED's Items.Unobtainable says "server" for them.
            if client.get("absent"):
                classic["notserved"] = pack_ids(sorted(set(client["absent"]) & classic_set))
        # Classic gear the server never answered for has no name in the client either ("#12767" in Gear): Classic's
        names = {num(r["entry"]): str(r.get("name") or "") for r in rows_as_dicts(data["item_template"])}
        for iid, rec in gear.items():
            if str(iid) not in snap["items"] and names.get(iid):
                f = (rec.split("|") + [""] * schema.width("gear"))[:schema.width("gear")]
                f[15] = names[iid].replace("|", "/")
                gear[iid] = "|".join(f)
        unob = set(unobtainable_ids(data)) | set(extra) | named_unobtainable(gear, client)
        # (2026-12-14, the user's ask) Season of Discovery's items nothing in Forever uses (achieved_leftovers.py)
        if client:
            import achieved_leftovers as left_of
            leftover = left_of.leftovers(forever.parent, client, classic_set, sources, att, fdb, wiki,
                                         HERE.parent / "ACHIEVED_Data_Quests" / "Data.lua")
            old = sorted(leftover & set(gear))
            if old:
                classic["leftover"] = pack_ids(old)
                unob |= set(old)
            print(f"Season of Discovery's leftovers: {len(leftover):,} items, {len(old)} of them gear")
        classic["unobtainable"] = pack_ids(sorted(unob))
        snap_build = snap.get("build", "?")
    api_counts = None
    if fdbapi and fdbapi.get("items"):  # (2026-11-28) ForeverDB's API: gear the client lacks, stats for bare rows
        import achieved_fdbapi_merge as fm
        api_ids = set()
        api_counts = fm.gear_merge(gear, fdbapi["items"], schema.width("gear"), client_codes, NOT_GEAR, MAX_LEVEL,
                                   api_ids)
        if api_ids:  # (2026-12-03) the rows ForeverDB's API made or filled: Gear's Data section credits it there
            classic["fdbapi"] = pack_ids(sorted(api_ids))
        # its availability warnings (Season of Discovery leftovers, retired names, the beta send-off's loot): only in
        # --fdbapi builds, which stay out of the data addons while SHIP_OK is off (2026-12-03)
        if forever:
            flagged = fm.speculative(fdbapi["items"]) & set(gear)
            unob |= flagged
            classic["unobtainable"] = pack_ids(sorted(unob))
            api_counts["unobtainable"] = len(flagged)
        print(f"ForeverDB API {fdbapi['build']}: {api_counts}")
    cooking, recipes = cooking_records(data), recipe_records(data)
    untame = untame_records(data, tame)
    fdb_counts = None
    if fdb and snap_build and fdb.get("recipes"):  # Forever's profession table over Classic's (with the Forever build)
        fdb_counts = fdb_recipes(fdb, data, client, cooking, recipes, snap_build)
        print(f"ForeverDB's recipes: {fdb_counts}")
    trainers = trainer_records(data, fdb)
    print(f"Profession trainers: {sum(len(v) for v in trainers.values()):,}, {TRAINER_COUNTS['fdb']} of them from ForeverDB")
    teach = teach_records(data, {int(k) for k in recipes} | {int(k) for k in cooking})
    print(f"Trainers' recipe lists: {len(teach)}, zone-only drops: {ONLY_COUNT[0]}")
    # (2026-12-15) the ranks each trainer teaches and what comes with a profession (trainspell, made here early)
    rank_spells = trainspell_records(data, {int(k) for k in recipes} | {int(k) for k in cooking})
    print(f"Trainers given their profession ranks and what comes with them: {add_rank_teach(teach, rank_spells, skill_starters(), (att or {}).get('ranks'))}")
    print(f"Trainers' display ids: {trainer_displays(data, teach, trainers)}")
    entrances = entrance_records(data, att)
    print(f"Instance entrances: {len(entrances)}")
    weapons = weapon_records(data)
    print(f"Weapon masters: {len(weapons)}")
    grimoires = grimoire_records(data)
    trainspells = trainspell_records(data, {int(k) for k in recipes} | {int(k) for k in cooking})
    # (2026-12-12, 2.9) Forever's own class trainers (ForeverDB's classTrainers) teach their class's spells too
    print(f"Forever's class trainers joined to trainspell: {forever_class_trainers(trainspells, fdb, data)} trainers")
    print(f"Grimoires: {len(grimoires)}, trainer spells (not recipes or weapon skills): {len(trainspells)}")
    events = event_records(data)
    print(f"Events: {len(events)}")
    from achieved_vendor_types import vendor_records
    vendors = vendor_records(data, att, fdb, client_items)
    print(f"Vendor kinds: {len(vendors)}")
    att_vendors = {int(n) for n in (att or {}).get("vendors", {})}
    att_names = {int(n): v[0] for n, v in (att or {}).get("names", {}).items() if int(n) in att_vendors}
    more = forever_places(att, fdb, snap_build or "1.60.1.70959") if (att or fdb) else {}
    fdb_vendors = {int(n) for npcs in ((fdb or {}).get("sold") or {}).values() for n in npcs}  # (F1: ForeverDB's vendors)
    places = npc_places(data, wanted_npcs(data, trainers, cooking, recipes) | att_vendors | fdb_vendors | set(more)
                        | set(weapons), att_names, more)  # (+ the weapon masters, 2026-11-25)
    families, collect, titles, camp, favor, crates = {}, {}, {}, {}, {}, {}
    if fdb:  # (PLAN.md F6: mounts' and pets' Forever sources, how to earn a title)
        coll = fdb.get("collections") or {}
        titles_file = HERE / "data" / "forever_quests.json"  # (ForeverDB 0.67.1 names one source "Quest #94971")
        quest_titles = json.loads(titles_file.read_text(encoding="utf-8")).get("titles", {}) if titles_file.exists() else {}

        def quest_title(m):
            return quest_titles.get(m.group(1)) or m.group(0)
        for kind, key in (("m", "mounts"), ("p", "pets")):
            for spell, (item, source, why) in (coll.get(key) or {}).items():
                source = re.sub(r"(?<=~)Quest #(\d+)(?=~)", quest_title, source)
                collect[int(spell)] = "|".join([kind, str(item or ""), source.replace("|", "/"), why.replace("|", "/")])
        # (beside this run's att_forever.json when the watch made one, else devenv/data's)
        classic_file = att_file.with_name(ATT_CLASSIC.name) if att_file and att_file.with_name(ATT_CLASSIC.name).exists()             else ATT_CLASSIC
        if classic_file.exists():
            crafted = ({int(p.split("|")[3]) for p in recipes.values() if len(p.split("|")) > 3 and p.split("|")[3].isdigit()}
                       | {int(p.split("|")[0]) for p in cooking.values() if p.split("|")[0].isdigit()})
            n = collect_past(collect, sources, crafted, json.loads(classic_file.read_text(encoding="utf-8")))
            print(f"ATT's Classic history for mounts and companions without a source: {n}")
        for i, (name, how) in enumerate(sorted((coll.get("titles") or {}).items()), 1):
            titles[i] = name.replace("|", "/") + "|" + how.replace("|", "/")
        fdb_rares(places, fdb, snap_build or "1.60.1.70959")
        print(f"ForeverDB's rares: {FDB_RARE_COUNTS}")
        families = fdb_pets(tame, places, fdb, snap_build or "1.60.1.70959")
        mods = family_mods(data)
        for fam, rec in families.items():
            f = (rec.split("|") + [""] * schema.width("petfamily"))[:schema.width("petfamily")]
            f[3] = family_spec(fam, mods.get(fam))
            f[4] = ",".join(fmt_mod(v) for v in mods[fam]) if fam in mods else ""
            families[fam] = "|".join(f).rstrip("|")
        camp = fdb_camp(fdb, client)
        favor, crates = fdb_favor(fdb, client)
        print(f"ForeverDB's camp crafts: {len(camp)}, Merchant's Favor: {len(favor) - 1} vendors, {len(crates)} crates")
        print(f"ForeverDB's pets: {FDB_PET_COUNTS}")
    taught = tame_teaches(data, tame)
    from_att = att_beasts(tame, places, att, zone_ids(ZONE_BUILD) if att else None)  # (after Classic's: ATT's win)
    cache = json.loads(CREATURES.read_text(encoding="utf-8")) if forever and CREATURES.exists() else None
    from_cache = cache_beasts(tame, places, cache, (fdb or {}).get("creatureLevels"))
    print(f"Creature cache (achieved_wdb.py): {from_cache}")
    # (2026-12-17) Beast Training's ranks: the client's tables, who teaches each (after tame's teaches are final)
    beasttrain = beasttrain_records(beast_training(), trainspells, tame, families)
    print(f"Beast Training: {dict((k, v) for k, v in BEAST_COUNTS.items() if k != 'left out')}, left out: "
          f"{len(BEAST_COUNTS['left out'])} ({', '.join(sorted(set(n.rsplit(' ', 1)[0] for n in BEAST_COUNTS['left out'])))})")
    untame = {k: v for k, v in untame.items() if k not in tame}  # (ForeverDB's and ATT's beasts joined tame)
    print(f"Beasts' display ids: {beast_displays(data, tame, untame)}")
    zones = zone_records(att, factions or (faction_ids(snap_build) if snap_build and att else {}))
    secrets = secret_records(att)
    if att:
        print(f"ATT's zone tree: {len(zones)} maps, {ZONE_COUNTS}")
    # (2026-12-09) hand-written "How to get it" notes (data/howto_notes.json): refused unless every note names its facts
    # and our data has each of them (achieved_howto.load_notes raises ValueError)
    howto = {}
    if HOWTO.exists():
        import achieved_howto
        howto = achieved_howto.load_notes(HOWTO, achieved_howto.known_facts(data))
        print(f"How to get it notes: {len(howto)}")
    print(f"Pets: {taught} beasts with abilities on tame (CreatureSpellData {PET_SPELL_BUILD}), ATT's Beast Training "
          f"{from_att}, {len(untame)} untameable")
    name = "ACHIEVED_Data_Items"
    folder = out_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.toc").write_text(
        "## Interface: 16001\n"
        + schema.toc_title("items (" + ("Classic + Forever" if snap_build else "Classic") + ")")
        + ("## Notes: Gear database, item sources (drops, vendors, quests, chests) and tameable beasts from CMaNGOS classic-db (Classic values).\n"
           if not snap_build else
           f"## Notes: Gear database (CMaNGOS classic-db, with Forever's server values from client {snap_build} laid over it), item sources (drops, vendors, quests, chests) and tameable beasts (Classic values).\n")
        + "## X-ACHIEVED-Forever: " + (snap_build or "") + "\n"
        + ("## Author: EmberCatz (data: CMaNGOS classic-db contributors"
           + (", AllTheThings contributors" if att else "") + (", ForeverDB.net players" if fdb else "") + ")\n")
        + "## LoadOnDemand: 1\n"
        "## Dependencies: ACHIEVED\n"
        "## X-ACHIEVED-Data: gear, itemsrc, classic, tame, cooking, recipe, npcpos, trainer, petfamily, collect, titlehow, camp, favor, favorcrate, untame, zone, teach, entrance, vendor, weapon, event, secret, grimoire, trainspell, howto, npcroam, price, itemuse, iname, inamede, disenchant, suffixpool, suffix, npcuse, objuse, cname, repkill, beasttrain\n"
        "## X-License: GPL-3.0\n"
        f"## X-Source: https://github.com/cmangos/classic-db @ {commit}\n"
        + (f"## X-Source-Forever: https://github.com/ATTWoWAddon/AllTheThings @ {att.get('commit', '?')} (vendors and "
           "quest rewards of Forever's items, the zone tree; MIT, see ATT-LICENSE.txt)\n" if att else "")
        + ("## X-Credits: Data from ForeverDB.net (https://foreverdb.net): where Forever's vendors and trainers stand, "
           "Forever's recipes, ranks, reagents and skill-up points, items' vendors, reputation rewards and drops, "
           "where rares were seen and how often they spawn "
           f"(ForeverDB {fdb.get('version', '?')}; GPL-3.0 with an attribution term, see FDB-NOTICE.txt and FDB-LICENSE.txt)\n"
           if fdb else "")
        + (f"## X-Credits-API: Data from ForeverDB.net (https://foreverdb.net): gear the client lacks and stats of bare "
           f"rows (ForeverDB API, build {fdbapi['build']}; GPL-3.0 with an attribution term)\n" if api_counts else "")
        + (f"## X-Credits-Wiki: Data from {wiki_of.CREDIT}: creatures' drops, vendors' goods, items that start quests "
           "and where Forever's creatures stand, where the other sources had none (CC BY-SA 4.0, see WIKI-NOTICE.txt)\n"
           if wiki else "")
        + "\nData.lua\nNames_deDE.lua\n", encoding="utf-8")
    q = loot.lua_string
    lines = ["-- Generated by tools/achieved_build_items.py from CMaNGOS classic-db"
             + (f" and Forever's server values (client {snap_build}, data/forever_items.json)" if snap_build else ""),
             f"-- (https://github.com/cmangos/classic-db, commit {commit}). GPL-3.0, see LICENSE.md. Don't edit; rebuild."]
    if fdb:
        from achieved_fdb_read import notice_line
        lines.append(notice_line(fdb))
    if wiki:
        lines.append(f"-- Data from {wiki_of.CREDIT}, CC BY-SA 4.0 (WIKI-NOTICE.txt): what the other sources left empty.")
    # (2026-12-11, 2.7) gear's last field `de`: the disenchant table, once every overlay above is done
    disenchant, de_of = disenchant_records(data)
    width = schema.width("gear")
    for iid, de in de_of.items():
        if iid in gear:
            f = (gear[iid].split("|") + [""] * width)[:width]
            f[schema.index("gear", "de")] = str(de)
            gear[iid] = "|".join(f)
    # (2026-12-12, 2.7) gear's last field `rand`: the random suffixes it can roll (a `suffixpool` record)
    suffix_pools, suffixes, pool_of = suffix_records(client)
    for iid, key in pool_of.items():
        if iid in gear:
            f = (gear[iid].split("|") + [""] * width)[:width]
            f[schema.index("gear", "rand")] = str(key)
            gear[iid] = "|".join(f)
    print(f"Random suffixes: {len(suffixes)} lists in {len(suffix_pools)} pools, "
          f"{sum(1 for i in pool_of if i in gear):,} of {len(pool_of):,} items in gear")
    for iid, rec in gear.items():  # (no trailing empty fields: the overlays pad records to the full width)
        gear[iid] = rec.rstrip("|")
    print(f"Disenchanting: {len(disenchant)} tables, {sum(1 for i in de_of if i in gear):,} gear items")
    lines += schema.head("gear")
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(gear.items())]
    lines += ["\t},", "})", *schema.head("itemsrc")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(sources.items())]
    lines += ["\t},", "})", 'ACHIEVED:AddData("classic", {', "\tformat = 1,", schema.fields_line("classic"), "\trecords = {},",
              "\tindexes = { ids = {"]
    lines += [f"\t\t{kind} = {q(v)}," for kind, v in classic.items()]
    lines += ["\t} },", "})", *schema.head("tame")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(tame.items())]
    lines += ["\t},", "})", *schema.head("cooking")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(cooking.items())]
    lines += ["\t},", "})", *schema.head("recipe")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(recipes.items())]
    if wiki:  # (2026-12-09) warcraft.wiki.gg's places last: a name and spots only where no other source gave them
        width = schema.width("npcpos")
        for npc, (name, spots, _side) in forever_places(None, None, snap_build or "1.60.1.70959", wiki).items():
            f = (places.get(npc, "").split("|") + [""] * width)[:width]
            if f[1]:
                continue
            f[0] = f[0] or name.replace("|", "/")
            f[1] = ";".join(spots[:MAX_SPAWNS])
            places[npc] = "|".join(f).rstrip("|")
            WIKI_COUNTS["places"] += 1
        # its droppers and sellers without a place still get their name (else the panel says "#id")
        for npc, f in (wiki.get("npcs") or {}).items():
            if int(npc) not in places and f.get("name") and (f.get("drops") or f.get("dropNames") or f.get("sells")
                                                              or f.get("sellNames")):
                places[int(npc)] = f["name"].replace("|", "/")
                WIKI_COUNTS["names"] = WIKI_COUNTS.get("names", 0) + 1
    roam = npc_roam(data, places, fdb, snap_build or "1.60.1.70959")  # (2026-12-10, after every place is known)
    print(f"Where creatures roam (npcroam): {ROAM_COUNTS}")
    # (2026-12-10) a spot in two or more zone rectangles carries its zone, by the client's terrain ("@uiMap")
    for npc, rec in places.items():
        f = rec.split("|")
        if len(f) > 1 and f[1]:
            f[1] = hint_spots(f[1])
            places[npc] = "|".join(f)
    for npc, rec in roam.items():
        f = rec.split("|")
        for i in (0, 3):  # more, seen
            if len(f) > i and f[i]:
                f[i] = hint_spots(f[i])
        roam[npc] = "|".join(f)
    if TERRAIN[0] is not None:
        print(f"Spots on a zone border, given their zone: {HINT_COUNTS['hinted']:,} of {HINT_COUNTS['spots']:,}")
    lines += ["\t},", "})", *schema.head("npcpos")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(places.items())]
    lines += ["\t},", "})", *schema.head("npcroam")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(roam.items())]
    lines += ["\t},", "})", *schema.head("trainer")]
    lines += [f"\t\t[{k}] = {q(','.join(str(n) for n in sorted(v)))}," for k, v in sorted(trainers.items())]
    lines += ["\t},", "})", *schema.head("petfamily")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(families.items())]
    lines += ["\t},", "})", *schema.head("collect")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(collect.items())]
    lines += ["\t},", "})", *schema.head("titlehow")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(titles.items())]
    lines += ["\t},", "})", *schema.head("camp")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(camp.items())]
    lines += ["\t},", "})", *schema.head("favor")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(favor.items())]
    lines += ["\t},", "})", *schema.head("favorcrate")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(crates.items())]
    lines += ["\t},", "})", *schema.head("untame")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(untame.items())]
    lines += ["\t},", "})", *schema.head("zone")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(zones.items())]
    lines += ["\t},", "})", *schema.head("teach")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(teach.items())]
    lines += ["\t},", "})", *schema.head("entrance")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(entrances.items())]
    lines += ["\t},", "})", *schema.head("vendor")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(vendors.items())]
    lines += ["\t},", "})", *schema.head("weapon")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(weapons.items())]
    lines += ["\t},", "})", *schema.head("event")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(events.items())]
    lines += ["\t},", "})", *schema.head("secret")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(secrets.items())]
    lines += ["\t},", "})", *schema.head("grimoire")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(grimoires.items())]
    lines += ["\t},", "})", *schema.head("trainspell")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(trainspells.items())]
    lines += ["\t},", "})", *schema.head("beasttrain")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(beasttrain.items())]
    lines += ["\t},", "})", *schema.head("howto")]
    lines += [f"\t\t[{k}] = {q(en + '|' + de)}," for k, (en, de) in sorted(howto.items())]
    prices = price_records(client, sources)
    print(f"Prices: {len(prices):,} items, {sum(1 for v in prices.values() if '|' in v):,} with a vendor's price")
    lines += ["\t},", "})", *schema.head("price")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(prices.items())]
    # (2026-12-11, data_implementation.md 2.1) what each item is used for, from the domains above
    import achieved_item_use as item_use
    uses = item_use.item_use(recipes, cooking, camp, crates, sources)
    print(f"Item uses (itemuse): {len(uses):,} items")
    lines += ["\t},", "})", *schema.head("disenchant")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(disenchant.items())]
    # (2026-12-12, data_implementation.md 2.9) the Database's creature and object pages: what each sells, holds, gives
    import achieved_npc_use as npc_use
    trains = npc_use.class_trainers(data, fdb)
    killrep = npc_use.kill_reputation(data)
    npcuse = npc_use.npc_use(sources, killrep, trains)
    repkill = npc_use.faction_kills(killrep)
    objuse = npc_use.object_use(OBJECT_ITEMS)
    cnames = npc_use.creature_names(data, places, json.loads(CREATURES.read_text(encoding="utf-8"))
                                    if forever and CREATURES.exists() else None, NOT_REAL)
    print(f"Creature and object uses: npcuse {len(npcuse):,} creatures ({sum(1 for v in trains.values() if v):,} class "
          f"trainers), objuse {len(objuse):,} objects, cname {len(cnames):,} names npcpos lacks")
    lines += ["\t},", "})", *schema.head("npcuse")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(npcuse.items())]
    lines += ["\t},", "})", *schema.head("objuse")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(objuse.items())]
    lines += ["\t},", "})", *schema.head("cname")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(cnames.items())]
    lines += ["\t},", "})", *schema.head("repkill")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(repkill.items())]
    lines += ["\t},", "})", *schema.head("suffixpool")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(suffix_pools.items())]
    lines += ["\t},", "})", *schema.head("suffix")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(suffixes.items())]
    lines += ["\t},", "})", *schema.head("itemuse")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(uses.items())]
    # (2026-12-11, data_implementation.md 2.2) names for the search: English here, German in Names_deDE.lua
    names, german = item_names(data, client)
    names, german = ({i: n for i, n in d.items() if i not in leftover} for d in (names, german))
    print(f"Item names: {len(names):,} English, {len(german):,} German where it differs")
    lines += ["\t},", "})", *schema.head("iname")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(names.items())]
    lines += ["\t},", "})", ""]
    de = ["-- Generated by tools/achieved_build_items.py: German item names from the game client's own item table",
          "-- (ItemSparse in deDE, wago.tools; Blizzard's game data), where they differ from the English ones, for ACHIEVED's",
          "-- search. Only a German ACHIEVED (its language setting, else the client's) keeps them; others stop here.",
          'local lang = ACHIEVED and ACHIEVED.Locale and ACHIEVED:Locale() or GetLocale()',
          'if lang ~= "deDE" then return end', *schema.head("inamede")]
    de += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(german.items())]
    de += ["\t},", "})", ""]
    (folder / "Names_deDE.lua").write_text("\n".join(de), encoding="utf-8")
    if api_counts:
        import achieved_fdbapi_merge as fm
        lines.insert(2, f"-- {fm.CREDIT}: gear rows from its API (build {fdbapi['build']}), {api_counts}.")
        fm.assert_clean("\n".join(lines), "Data.lua")
    (folder / "Data.lua").write_text("\n".join(lines), encoding="utf-8")
    tools = folder / "tools"
    tools.mkdir(exist_ok=True)
    for script in (pathlib.Path(__file__), HERE / "achieved_build_loot.py", HERE / "achieved_build_data.py",
                   HERE / "achieved_schema.py", HERE / "achieved_vendor_types.py", PET_SPELL_DATA, HERE / "achieved_wdb.py",
                   CREATURES if forever else HERE / "-", HOWTO, HERE / "achieved_howto.py",
                   HERE / "achieved_classicdb.py",  # (2026-12-10: makes the input dump)
                   HERE / "achieved_terrain.py",  # (2026-12-10: the zone of a spot on a zone border)
                   HERE / "achieved_item_use.py",  # (2026-12-11: itemuse)
                   HERE / "achieved_npc_use.py",  # (2026-12-12: npcuse, objuse, cname)
                   HERE / "achieved_leftovers.py"):  # (2026-12-14: Season of Discovery's items)
        if script.exists():
            shutil.copy2(script, tools / script.name)
    if forever:
        (folder / "tools").mkdir(exist_ok=True)
        shutil.copy2(forever, folder / "tools" / forever.name)
        if forever.with_name(CLIENT.name).exists():
            shutil.copy2(forever.with_name(CLIENT.name), folder / "tools" / CLIENT.name)
    if att:  # MIT: the notice travels with the data
        shutil.copy2(att_file, folder / "tools" / att_file.name)
        shutil.copy2(HERE / "achieved_att_read.py", folder / "tools" / "achieved_att_read.py")
        classic_file = att_file.with_name(ATT_CLASSIC.name) if att_file.with_name(ATT_CLASSIC.name).exists() else ATT_CLASSIC
        if fdb and classic_file.exists():  # (2026-12-09: collect's `past` came from it)
            shutil.copy2(classic_file, folder / "tools" / ATT_CLASSIC.name)
            shutil.copy2(HERE / "achieved_att_classic.py", folder / "tools" / "achieved_att_classic.py")
    if fdb:  # GPL-3.0 7(b): ForeverDB's notices travel with the data
        from achieved_fdb_read import copy_fdb_notices
        shutil.copy2(fdb_file, folder / "tools" / fdb_file.name)
        shutil.copy2(HERE / "achieved_fdb_read.py", folder / "tools" / "achieved_fdb_read.py")
        copy_fdb_notices(folder)
        lic = HERE / "out" / "att" / "repo" / "LICENSE"
        if lic.exists():
            shutil.copy2(lic, folder / "ATT-LICENSE.txt")
    if api_counts:
        shutil.copy2(HERE / "achieved_fdbapi_merge.py", folder / "tools" / "achieved_fdbapi_merge.py")
    if wiki:  # CC BY-SA 4.0: the notice and the scripts travel with the data
        wiki_of.notice(folder)
        shutil.copy2(wiki_file, folder / "tools" / wiki_file.name)
    return {"folder": folder, "wiki": dict(WIKI_COUNTS) if wiki else None, "forever": snap_build, "fdbapi": api_counts, "gear": len(gear), "sources": len(sources), "tame": len(tame), "cooking": len(cooking), "recipe": len(recipes), "npcpos": len(places), "npcroam": len(roam), "bytes": (folder / "Data.lua").stat().st_size}


def price_records(client, sources) -> dict:
    """(2026-12-10, the user's ask: vendor prices) item -> "sell|buy|count" from the client's item table
    (data/forever_client_items.json, ItemSparse with Forever's hotfixes): copper a vendor pays for one, and for items
    some vendor sells (itemsrc `vendors`) the copper it charges for `count` of them (count 1 left out). Items that are
    worth nothing to a vendor and sold by none get no record. Without the client table (a Classic-only build): none."""
    if not client:
        return {}
    vendors_at = schema.index("itemsrc", "vendors")
    sold = set()
    for iid, rec in sources.items():
        f = rec.split("|")
        if len(f) > vendors_at and f[vendors_at]:
            sold.add(int(iid))
    out = {}
    for key, it in client.get("items", {}).items():
        iid = int(key)
        sell, buy, count = int(it.get("sell") or 0), int(it.get("buy") or 0), int(it.get("buyCount") or 1)
        if iid not in sold:
            buy = 0
        if not sell and not buy:
            continue
        f = [str(sell) if sell else "", str(buy) if buy else "", str(count) if buy and count > 1 else ""]
        out[iid] = "|".join(f).rstrip("|")
    return out


def main() -> None:
    args = sys.argv[1:]
    commit = "unknown"
    if "--commit" in args:
        i = args.index("--commit")
        commit = args[i + 1]
        del args[i:i + 2]
    forever = None if "--classic-only" in args else (SNAPSHOT if SNAPSHOT.exists() else None)
    if "--classic-only" in args:
        args.remove("--classic-only")
    fdbapi = None
    if "--fdbapi" in args:  # ForeverDB's API answers: local builds only (achieved_fdbapi_merge.py)
        args.remove("--fdbapi")
        import achieved_fdbapi_merge as fm
        fdbapi = fm.load()
    if not args:
        sys.exit(__doc__)
    out = pathlib.Path(args[1]) if len(args) > 1 else HERE.parent
    if fdbapi is not None:
        import achieved_fdbapi_merge as fm
        out = fm.guard_out(pathlib.Path(args[1]) if len(args) > 1 else fm.OUT_ROOT)
    fdb_file = HERE / "data" / "fdb_forever.json"
    use_terrain()  # (2026-12-10: zones by the client's terrain; without it by rectangles, as before)
    import achieved_wiki_apply as wiki_of
    print(build(pathlib.Path(args[0]), out, commit, forever, ATT_FILE if forever and ATT_FILE.exists() else None,
                fdb_file if forever and fdb_file.exists() else None, fdbapi,
                wiki_of.FILE if forever and wiki_of.FILE.exists() else None))


if __name__ == "__main__":
    main()
