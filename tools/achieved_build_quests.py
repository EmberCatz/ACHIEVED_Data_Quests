"""Build ACHIEVED_Data_Quests from CMaNGOS classic-db (GPL-3.0): every Classic quest with what the Quests page needs.

    .venv\\Scripts\\python -I achieved_build_quests.py <ClassicDB_*.sql.gz> [out_dir] [--commit <classic-db commit>] [--fdbapi]
    (--fdbapi: ForeverDB's API answers too, achieved_fdbapi_merge.py; only into out/fdbapi_build/ for now)

Source: https://github.com/cmangos/classic-db (Full_DB/ClassicDB_1_12_1_*.sql.gz). The output addon is GPL-3.0 like its
source and ships this script (tools/) and classic-db's LICENSE.md. ACHIEVED's own quest dataset: the Quests page works
from it alone; QuestieDB, when installed, only adds the quests Classic doesn't have (Forever's own). Values are
Classic's and labelled so. Names are English (classic-db's locales_quest is empty); ACHIEVED shows the game's own title
when the client knows the quest.

Output (domain "quest", one Data.lua, format 1, fields joined by "|", empty field = nil):
  quest[questID] = name | level | requiredLevel | zone | races | classes | special | nextQuest | preSingle | preGroup
                   | startNpcs | startObjects | startItems | endNpcs | endObjects | objectives | kills
    zone: ZoneOrSort (an area id, or negative: a quest category), the same numbering QuestieDB uses.
    races/classes: the bit masks, empty when anyone may take it. special: SpecialFlags (1 = repeatable).
    nextQuest: NextQuestInChain. preSingle / preGroup: quests needed first, any one of / all of (CMaNGOS rules: a
    positive PrevQuestId is needed; a quest whose NextQuestId points here is needed, all of its ExclusiveGroup when
    that group is negative, otherwise any one). Id lists are decimal, comma separated.
    objectives: the quest log's objectives text ($N, $C, $R stay for the addon to fill in).
    kills: the creatures the quest asks you to kill, "npcID:count,..." (ReqCreatureOrGOId 1-4 when positive; a
    negative id is a game object). The Bestiary credits them for quests done before ACHIEVED was installed.
  Quests nobody can start (no creature, object or item starts them) are left out: they are scripted or unused.
  indexes.forever.silent (2026-11-18): the quest ids Forever's server never answered for (/achieved probe quests,
  data/forever_quests.json "silent", from achieved_quests_compare.py); the Quests page leaves them out.
  indexes.forever.leftover (2026-12-15): Season of Discovery's quests no source names (achieved_leftovers.quests_left,
  data/sod_quests.json): QuestieDB carries them (the Duskwood Missions); the Quests page leaves them out like silent.
  qnpc[npcID] / qobject[objectID] = name: the creatures and objects that start or end a listed quest, and the
  creatures a listed quest asks you to kill, so they have names without QuestieDB.
"""
import pathlib
import re
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import achieved_build_loot as loot  # noqa: E402
import achieved_schema as schema  # noqa: E402  (every domain's field list)
import achieved_quest_facts as facts  # noqa: E402  (what a quest asks for, gives, where; Forever's corrections)
import achieved_quest_mech as mech_of  # noqa: E402  (how a quest's items come about: qitem)
import achieved_quest_crumbs as crumbs_of  # noqa: E402  (breadcrumbs, quests tied to another one)
import achieved_wiki_apply as wiki_of  # noqa: E402  (warcraft.wiki.gg's facts, CC BY-SA 4.0: the last source)
import achieved_build_items as items  # noqa: E402  (zones: rectangles, the client's terrain, spot hints)

TABLES = ("quest_template", "creature_questrelation", "creature_involvedrelation", "gameobject_questrelation",
          "gameobject_involvedrelation", "item_template", "creature_template", "gameobject_template", "creature",
          "gameobject", "gameobject_loot_template",
          "spell_template", "dbscripts_on_event", "item_required_target",  # (the last three: achieved_quest_mech.py)
          *(t for t in crumbs_of.TABLES if t != "gameobject_loot_template"))  # (2026-12-14: what only one quest gives)
FIELDS = schema.fields("quest")  # achieved_schema.py


def read_dump(path: pathlib.Path) -> dict:
    saved = loot.TABLES
    loot.TABLES = TABLES
    try:
        return loot.read_dump(path)
    finally:
        loot.TABLES = saved


def rows(data, table):
    cols, values = data[table]
    for r in values:
        yield dict(zip(cols, r))


def displays(templates) -> dict:
    """npc -> its first non-zero ModelId1-4 (classic-db's creature_template; 2026-12-08, the quest givers' portraits).
    (2026-12-10) The updated database (achieved_classicdb.py) names them DisplayId1-4: either is read."""
    out = {}
    for r in templates:
        for i in (1, 2, 3, 4):
            d = num(r.get(f"ModelId{i}") or r.get(f"DisplayId{i}") or 0)
            if d > 0:
                out[num(r["Entry"])] = d
                break
    return out


def record(name: str, spawns: str, display=None, side: str = "") -> str:
    """A qnpc / qobject record: name | spawns | display | side, trailing empty fields left off."""
    parts = [name, spawns or "", str(display) if display else "", side or ""]
    while len(parts) > 1 and parts[-1] == "":
        parts.pop()
    return "|".join(parts)


def turnin_sides(fdb: dict | None) -> dict:
    """{npc: "H" / "A"}: the turn-ins ForeverDB's players saw one side use, for quests seen on both
    (achieved_fdb_read.turnins, 2026-12-09)."""
    out = {}
    for both in ((fdb or {}).get("turnins") or {}).values():
        for key, side in (("h", "H"), ("a", "A")):
            for npc in both.get(key) or []:
                out[int(npc)] = side
    return out


def add_infer(quests: dict, fdb: dict | None) -> int:
    """(2026-12-11, data_implementation.md step 5) ForeverDB's guessed objective places (qfInfer) as the quest's
    `infer`, "objective=spot,spot;...", only for objectives `spots` has no place for (ForeverDB ranks its guesses
    below every seen place). Returns how many quests got one."""
    n = 0
    for q, objs in ((fdb or {}).get("questInfer") or {}).items():
        q = int(q)
        if q not in quests:
            continue
        f = facts.unpack(quests[q])
        have = {int(k) for k in re.findall(r"(\d+)=", f.get("spots") or "")}
        parts = []
        for o, codes in sorted((int(o), c) for o, c in objs.items()):
            codes = [c for c in codes if facts.good_spot(c)][:facts.MAX_SPOTS]
            if o not in have and codes:
                parts.append(f"{o}={','.join(dict.fromkeys(codes))}")
        if parts:
            f["infer"] = ";".join(parts)
            quests[q] = facts.pack(f)
            n += 1
    return n


def add_exclusive(quests: dict, data) -> int:
    """(2026-12-12, data_implementation.md 2.9) classic-db's ExclusiveGroup as the quest's `exclusive` (the others
    doing it closes) and `together` (the others needed with it), achieved_npc_use.exclusive. Returns how many."""
    import achieved_npc_use as npc_use
    n = 0
    for q, (excl, together) in npc_use.exclusive(data, quests).items():
        f = facts.unpack(quests[q])
        f["exclusive"], f["together"] = excl, together
        quests[q] = facts.pack(f)
        n += 1
    return n


def add_twins(quests: dict, fdb: dict | None) -> list:
    """(2026-12-11, data_implementation.md step 2) ForeverDB's qfTwin as the quest's `twin`, both ways ("done under one
    is done under both"; it lists some pairs one way only, 5882 -> 4103). Only pairs whose two quests we have; a quest
    named twice keeps its first twin. Returns the quests that got one (the forever.twins index: the addon finds them
    without decoding every quest)."""
    pairs = {}
    for q, t in ((fdb or {}).get("twins") or {}).items():
        q, t = int(q), int(t)
        if q != t and q in quests and t in quests:
            pairs.setdefault(q, t)
            pairs.setdefault(t, q)
    for q, t in pairs.items():
        f = facts.unpack(quests[q])
        f["twin"] = str(t)
        quests[q] = facts.pack(f)
    return sorted(pairs)


def num(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def text(v) -> str:
    """One line, no field separators."""
    s = str(v or "").replace("\r", "").replace("\n", " ").replace("|", "/")
    return " ".join(s.split())


def ids(values) -> str:
    return ",".join(str(i) for i in sorted(set(values)))


def relations(data, table) -> dict:
    out = {}
    for r in rows(data, table):
        out.setdefault(num(r["quest"]), []).append(num(r["id"]))
    return out


def kill_targets(r) -> list:
    """(creature, count) for each kill objective of a quest_template row."""
    out = []
    for i in range(1, 5):
        npc, n = num(r.get(f"ReqCreatureOrGOId{i}")), num(r.get(f"ReqCreatureOrGOCount{i}"))
        if npc > 0 and n > 0:
            out.append((npc, n))
    return out


def kills(r) -> str:
    return ",".join(f"{npc}:{n}" for npc, n in kill_targets(r))


def quest_records(data) -> dict:
    quests = {num(r["entry"]): r for r in rows(data, "quest_template")}
    start_npc, end_npc = relations(data, "creature_questrelation"), relations(data, "creature_involvedrelation")
    start_obj, end_obj = relations(data, "gameobject_questrelation"), relations(data, "gameobject_involvedrelation")
    start_item = {}
    for r in rows(data, "item_template"):
        q = num(r.get("startquest"))
        if q:
            start_item.setdefault(q, []).append(num(r["entry"]))
    single, group = {}, {}
    for qid, r in quests.items():
        prev = num(r["PrevQuestId"])
        if prev > 0:
            single.setdefault(qid, []).append(prev)
        nxt = num(r["NextQuestId"])
        if nxt > 0:
            (group if num(r["ExclusiveGroup"]) < 0 else single).setdefault(nxt, []).append(qid)
    out = {}
    for qid, r in sorted(quests.items()):
        if not (start_npc.get(qid) or start_obj.get(qid) or start_item.get(qid)):
            continue
        races, classes = num(r["RequiredRaces"]), num(r["RequiredClasses"])
        fields = [
            text(r["Title"]), str(num(r["QuestLevel"]) or ""), str(num(r["MinLevel"]) or ""), str(num(r["ZoneOrSort"]) or ""),
            str(races) if races > 0 else "", str(classes) if classes > 0 else "", str(num(r["SpecialFlags"]) or ""),
            str(num(r["NextQuestInChain"]) or ""),
            ids(q for q in single.get(qid, []) if q in quests), ids(q for q in group.get(qid, []) if q in quests),
            ids(start_npc.get(qid, [])), ids(start_obj.get(qid, [])), ids(start_item.get(qid, [])),
            ids(end_npc.get(qid, [])), ids(end_obj.get(qid, [])), text(r["Objectives"]), kills(r),
        ]
        while fields and fields[-1] == "":
            fields.pop()
        out[qid] = "|".join(fields)
    return out


def giver_names(data, quests: dict) -> tuple:
    """Names of the creatures and objects that start or end a listed quest."""
    npcs, objects = set(), set()
    for table, into in (("creature_questrelation", npcs), ("creature_involvedrelation", npcs),
                        ("gameobject_questrelation", objects), ("gameobject_involvedrelation", objects)):
        for r in rows(data, table):
            if num(r["quest"]) in quests:
                into.add(num(r["id"]))
    for r in rows(data, "quest_template"):  # the creatures a listed quest asks you to kill
        if num(r["entry"]) in quests:
            npcs.update(npc for npc, _ in kill_targets(r))
    npc_names = {num(r["Entry"]): text(r["Name"]) for r in rows(data, "creature_template") if num(r["Entry"]) in npcs}
    obj_names = {num(r["entry"]): text(r["name"]) for r in rows(data, "gameobject_template") if num(r["entry"]) in objects}
    return npc_names, obj_names


SNAPSHOT = HERE / "data" / "forever_quests.json"
ATT_FILE = HERE / "data" / "att_forever.json"  # achieved_att_read.py: AllTheThings' Forever data (MIT)
ATT_RACES = {"ALLIANCE_ONLY": 77, "HORDE_ONLY": 178}


def map_areas(maps, build: str) -> dict:
    """{world map id: AreaTable id} by name (the Quests page files zones under area ids and finds their map by name):
    the top-level area (no parent) named like the map in the client's tables (wago.tools, cached)."""
    import achieved_dbcache as dbcache
    try:
        ui, areas = dbcache.shipped("UiMap", build), dbcache.shipped("AreaTable", build)
    except Exception as e:  # offline and not cached: no zones, the quests stay out
        print(f"No client tables for {build} ({e}): Forever's quests from ATT get no zone", file=sys.stderr)
        return {}
    by_name = {}
    for aid, r in sorted(areas.items()):
        if str(r.get("ParentAreaID")) == "0":
            by_name.setdefault(r.get("AreaName_lang"), aid)
    return {m: by_name[ui[m]["Name_lang"]] for m in maps if m in ui and ui[m].get("Name_lang") in by_name}


def instance_areas(insts, build: str) -> dict:
    """{instance Map id: AreaTable id}: the top-level area on that map named like the map (ATT's instanceroot ids are
    Map ids; Forever's own instances have no UiMap row in wago's tables)."""
    import achieved_dbcache as dbcache
    try:
        maps, areas = dbcache.shipped("Map", build), dbcache.shipped("AreaTable", build)
    except Exception as e:
        print(f"No client tables for {build} ({e}): ATT's instance quests get no area", file=sys.stderr)
        return {}
    out = {}
    for inst in insts:
        name = (maps.get(inst) or maps.get(str(inst)) or {}).get("MapName_lang")
        top = sorted(int(aid) for aid, r in areas.items()
                     if str(r.get("ContinentID")) == str(inst) and str(r.get("ParentAreaID")) == "0")
        same = [aid for aid in top if (areas.get(aid) or areas.get(str(aid)) or {}).get("AreaName_lang") == name]
        if same or top:
            out[inst] = (same or top)[0]
    return out


# ATT's categories (achieved_att_read.category) -> QuestSort, the negative zoneOrSort Classic uses; for quests without a
# map or instance. A profession without a QuestSort (Enchanting, Mining, Skinning) places nothing: left out.
SORT_PROF = {"ALCHEMY": -181, "BLACKSMITHING": -121, "ARMORSMITH": -121, "WEAPONSMITH": -121, "MASTER_AXESMITH": -121,
             "MASTER_HAMMERSMITH": -121, "MASTER_SWORDSMITH": -121, "LEATHERWORKING": -182,
             "DRAGONSCALE_LEATHERWORKING": -182, "ELEMENTAL_LEATHERWORKING": -182, "TRIBAL_LEATHERWORKING": -182,
             "ENGINEERING": -201, "GNOMISH_ENGINEERING": -201, "GOBLIN_ENGINEERING": -201, "TAILORING": -264,
             "HERBALISM": -24, "FISHING": -101, "COOKING": -304, "FIRST_AID": -324, "POISONS": -162}
SORT_EVENT = {"LUNAR_FESTIVAL": -366, "MIDSUMMER_FIRE_FESTIVAL": -369, "DARKMOON_FAIRE": -364, "BREWFEST": -370,
              "STRANGLETHORN_FISHING_EXTRAVAGANZA": -101, "SEASONAL_FISH_SUMMER_BASS": -101,
              "SEASONAL_FISH_WINTER_SQUID": -101}  # any other event: Seasonal (-22), as Classic files Winter Veil
SORT_CLASS = {"WARLOCK": -61, "WARRIOR": -81, "SHAMAN": -82, "PALADIN": -141, "MAGE": -161, "ROGUE": -162,
              "HUNTER": -261, "PRIEST": -262, "DRUID": -263}
# ACHIEVED's own categories (no QuestSort fits; Modules/Quests.lua names them): below -10000, clear of Blizzard's
SORT_HEADER = {"Library Books": -10001}
SORT_ROOT = {"Character": -284}  # Special: the riding quests


def att_sort(cat: str | None) -> int | None:
    """QuestSort for ATT's category, or None"""
    kind, _, name = (cat or "").partition(":")
    if kind == "event":
        return SORT_EVENT.get(name, -22)
    return {"prof": SORT_PROF, "class": SORT_CLASS, "header": SORT_HEADER, "root": SORT_ROOT}.get(kind, {}).get(name)


def att_quests(att: dict, titles: dict, classic: set, silent: set, areas: dict,
               inst_areas: dict | None = None) -> tuple[dict, dict]:
    """Forever's own quests from AllTheThings (not Classic's, answered by the server, somewhere we can file them):
    ({quest: record}, {npc: name}). Name: the server's title; level, races, prerequisites (ATT's sourceQuests, all
    needed: preGroup; none when ATT needs only some of them) and givers: ATT's. Where: the first map we know (the
    quest's own, its coordinates', then the maps around it in ATT), else its instance's area, else its category
    (att_sort). ATT's hidden quest triggers are not quests you take: left out."""
    import achieved_quests_compare as qc
    out, names = {}, {}
    for key, q in att.get("quests", {}).items():
        qid = int(key)
        title = titles.get(key)
        if qid in classic or qid in silent or not title or qc.PLACEHOLDER.search(title) or q.get("cat") == "hidden":
            continue
        maps = [q.get("map")] + [c[2] for c in q.get("coords") or [] if len(c) > 2] + list(reversed(q.get("maps") or []))
        at = [c[2] for c in q.get("giverAt") or [] if len(c) > 2]  # last: a book's librarian is not the quest's zone
        zone = (next((areas[m] for m in maps if m in areas), None) or (inst_areas or {}).get(q.get("inst"))
                or att_sort(q.get("cat")) or next((areas[m] for m in at if m in areas), None))
        if not zone:
            continue
        givers = q.get("giver") or []
        pre = q.get("pre") or []
        single = []
        if q.get("preNum") and q["preNum"] < len(pre):
            # (2026-12-14) any one of them opens it: preSingle (Shen'dar Village's quests after either welcome); "any 10
            # of 28" (the library's milestones) is neither
            pre, single = [], pre if q["preNum"] == 1 else []
        # (2026-12-09) a quest no one gives that an item starts (ATT's qs / provider): startItems, so the panel shows the
        # item, who drops it and how that creature comes about (qitem)
        start_item = str(q["item"]) if q.get("item") and not givers else ""
        fields = [text(title), str(q.get("level") or ""), "", str(zone), str(ATT_RACES.get(q.get("races"), "")), "", "", "",
                  ids(single), ids(pre), ids(givers), "", start_item]
        while fields and fields[-1] == "":
            fields.pop()
        out[qid] = "|".join(fields)
        for npc in givers:
            n = (att.get("names") or {}).get(str(npc))
            if n:
                names[npc] = text(n[0])
    return out, names


# Where a quest is offered and what kind it is (2026-11-22, the user's ask: Current Zone lists every quest you can take
# in the zone, dungeon, raid, PvP and other zones' quests under their own headings) -----------------------------------
# kind: the client's Map.InstanceType of the quest's zone (ZoneOrSort's area): 1 dungeon, 2 raid, 3 PvP (battlegrounds,
# arenas); also 3 for QuestSort Battlegrounds (-25) and quest type 41 (PvP)
KIND_OF_INSTANCE = {1: 1, 2: 2, 3: 3, 4: 3}
PVP_SORTS, PVP_TYPE = {-25}, 41


def quest_kinds(quests: dict, types: dict, build: str) -> dict:
    """{quest: kind} for dungeon, raid and PvP quests (see KIND_OF_INSTANCE)"""
    import achieved_dbcache as dbcache
    try:
        maps, areas = dbcache.shipped("Map", build), dbcache.shipped("AreaTable", build)
    except Exception as e:
        print(f"No client tables for {build} ({e}): quests get no kind", file=sys.stderr)
        return {}

    def get(table, key):
        return table.get(key) or table.get(str(key))
    out = {}
    for qid, rec in quests.items():
        f = rec.split("|")
        zone = num(f[3]) if len(f) > 3 else 0
        kind = 0
        if zone > 0:
            a = get(areas, zone)
            m = a and get(maps, num(a.get("ContinentID")))
            kind = KIND_OF_INSTANCE.get(num(m.get("InstanceType")), 0) if m else 0
        if zone in PVP_SORTS or types.get(qid) == PVP_TYPE:
            kind = 3
        if kind:
            out[qid] = kind
    return out


def start_zones(data, quests: dict, att: dict | None) -> dict:
    """{quest: {uiMap}}: the zones its givers stand in. Classic's givers by classic-db's spawns (creature, gameobject)
    placed in the client's zone rectangles (achieved_build_items.zone_rects); Forever's by ATT's coordinates (the
    quest's own, its givers', aqd / hqd's)."""
    rects = items.zone_rects(items.ZONE_BUILD)
    if not rects:
        return {}
    npc_zones = items.creature_zones(data, rects)
    obj_zones = {}
    for r in rows(data, "gameobject"):
        ui = items.zone_at(rects, num(r["map"]), float(r["position_x"]), float(r["position_y"]))
        if ui:
            obj_zones.setdefault(num(r["id"]), set()).add(ui)
    att_q = (att or {}).get("quests") or {}
    att_npc = {int(k): v for k, v in ((att or {}).get("npcs") or {}).items()}
    out = {}
    for qid, rec in quests.items():
        f = rec.split("|")
        zs = set()
        for i, table in ((10, npc_zones), (11, obj_zones)):
            for g in (f[i].split(",") if len(f) > i and f[i] else []):
                zs |= table.get(int(g), set())
        a = att_q.get(str(qid))
        if a and not zs:
            for c in (a.get("coords") or []) + (a.get("giverAt") or []):
                if len(c) > 2 and c[2]:
                    zs.add(c[2])
            for g in a.get("giver") or []:
                c = att_npc.get(g)
                if c and len(c) > 2 and c[2]:
                    zs.add(c[2])
        if zs:
            out[qid] = zs
    return out


def book_records(att: dict | None, quests: dict) -> dict:
    """{quest: record} for qbook: Forever's Library Books (ATT's "Library Books" header; 2026-11-22). A book quest: the
    book item that starts it and the zones it is found in; a milestone ("Friend of the Library"): how many books it
    needs (ATT's sourceQuestNumRequired). side: A / H from ATT's races."""
    out = {}
    for key, q in ((att or {}).get("quests") or {}).items():
        if q.get("cat") != "header:Library Books" or int(key) not in quests:
            continue
        side = {"ALLIANCE_ONLY": "A", "HORDE_ONLY": "H"}.get(q.get("races"), "")
        fields = [str(q.get("item") or ""), ids(q.get("ownMaps") or []), str(q.get("preNum") or ""), side]
        while fields and fields[-1] == "":
            fields.pop()
        if fields:
            out[int(key)] = "|".join(fields)
    return out


def with_fields(rec: str, **values: str) -> str:
    """A quest record with these fields set."""
    f = facts.unpack(rec)
    f.update(values)
    return facts.pack(f)


from achieved_fdb_read import copy_fdb_notices  # noqa: E402
FDB_FILE = HERE / "data" / "fdb_forever.json"  # achieved_fdb_read.py: ForeverDB's addon data (GPL-3.0 + credit)
FDB_CREDIT = "Data from ForeverDB.net (https://foreverdb.net)"


def fdb_fill(quests: dict, fdb: dict, classic: set) -> tuple[list, dict, dict]:
    """Forever's own quests (not classic-db's) get what ForeverDB's players recorded where ours is empty: the turn-in
    (endNpcs / endObjects), the objective text, the giver. ([quests touched], {npc: name}, {object: name})."""
    touched, npc_names, obj_names = [], {}, {}
    names = fdb.get("names") or {}
    for qid, rec in quests.items():
        if qid in classic:
            continue
        f = fdb.get("quests", {}).get(str(qid))
        if not f:
            continue
        fields = (rec.split("|") + [""] * len(FIELDS))[:len(FIELDS)]
        before = list(fields)
        for key, starts in (("ends", False), ("starts", True)):
            r = f.get(key)
            if not r:
                continue
            col = (10 if starts else 13) + (0 if r[0] == "n" else 1)  # startNpcs/startObjects, endNpcs/endObjects
            if not fields[10 if starts else 13] and not fields[11 if starts else 14]:
                fields[col] = str(r[1])
                if r[0] == "n" and names.get(str(r[1])):
                    npc_names[r[1]] = text(names[str(r[1])])
        # (2026-11-26) ForeverDB records the one turn-in someone saw. A quest given by several NPCs (the Library books:
        # each faction's librarian, 211022 / 211033) whose recorded turn-in is one of them is turned in at any of them:
        # one alone flipped between rebuilds and showed the other faction the wrong NPC
        starters = [x for x in fields[10].split(",") if x]
        enders = [x for x in fields[13].split(",") if x]
        if len(starters) > 1 and enders and set(enders) < set(starters):
            fields[13] = ",".join(starters)
        # (2026-12-09, the user: "keep both turn-ins") a quest ForeverDB's versions saw handed in at a Horde and at an
        # Alliance NPC (fdb_read.turnins; 95534 flipped from Tarren Mill to Southshore in 0.90.0) keeps both: the quest
        # panel shows each with its side's icon and the map points at your side's
        both = (fdb.get("turnins") or {}).get(str(qid))
        if both and not fields[14]:
            enders = [x for x in fields[13].split(",") if x]
            for npc in both["h"] + both["a"]:
                if str(npc) not in enders:
                    enders.append(str(npc))
                    if names.get(str(npc)):
                        npc_names[npc] = text(names[str(npc)])
            fields[13] = ",".join(enders)
        if not fields[15] and facts.objective(f):
            fields[15] = text(f["objective"])
        if fields != before:
            while fields and fields[-1] == "":
                fields.pop()
            quests[qid] = "|".join(fields)
            touched.append(qid)
    return sorted(touched), npc_names, obj_names


def newer_titles(titles: dict, silent: set, att: dict, fdb: dict | None) -> dict:
    """(2026-12-14) ForeverDB's titles for quests newer than the last /achieved probe quests (neither answered nor
    silent), if ATT has them with a giver and SEEN_ENOUGH players met them. Not the ones you hand in again and again
    (ATT's `again`): the game never flags those done, so a list with them can't reach 100 %."""
    out = {}
    for key, d in ((fdb or {}).get("quests") or {}).items():
        a = (att.get("quests") or {}).get(key)
        if (key not in titles and int(key) not in silent and a and a.get("giver") and not a.get("again")
                and num(d.get("seen")) >= facts.SEEN_ENOUGH and d.get("title")):
            out[key] = d["title"]
    return out


CLASS_BIT = {"WARRIOR": 1, "PALADIN": 2, "HUNTER": 4, "ROGUE": 8, "PRIEST": 16, "SHAMAN": 64, "MAGE": 128,
             "WARLOCK": 256, "DRUID": 1024}


def add_classes(quests: dict, att: dict | None) -> int:
    """(2026-12-14) the class ATT gives a quest to (its `cat` "class:WARLOCK", one class only) where the record has none:
    Forever's own class quests had no class, so Character mode listed and counted them for everyone. Returns how many."""
    n = 0
    for q, rec in quests.items():
        bit = CLASS_BIT.get((((att or {}).get("quests") or {}).get(str(q), {}).get("cat") or "").removeprefix("class:"))
        if bit and not facts.unpack(rec)["classes"]:
            quests[q] = with_fields(rec, classes=str(bit))
            n += 1
    return n


# ATT's profession names -> skill lines (prof): QuestSort (SORT_PROF) -> line, as Modules/Quests.lua's SORT_LINE
SORT_LINE = {-181: 171, -121: 164, -182: 165, -201: 202, -264: 197, -24: 182, -101: 356, -304: 185, -324: 129}


def add_prof(quests: dict, att: dict | None) -> int:
    """(2026-12-15, the user: Craftsman's Writs are listed as zone quests) the profession ATT files a quest under
    (`cat` "prof:ALCHEMY") as `prof`, where neither its zone (a profession's QuestSort) nor its `skill` says one:
    Forever's writs (ATT: "You don't need the profession yourself ... the profession headers only sort them"), filed
    under the customer's zone. Sorting only: nothing filters on it. Returns how many."""
    n = 0
    for q, rec in quests.items():
        cat = ((((att or {}).get("quests") or {}).get(str(q), {}).get("cat")) or "")
        line = SORT_LINE.get(SORT_PROF.get(cat.removeprefix("prof:"), 0)) if cat.startswith("prof:") else None
        if not line:
            continue
        r = facts.unpack(rec)
        if r["skill"] or SORT_LINE.get(num(r["zone"]) if r["zone"] else 0):
            continue
        quests[q] = with_fields(rec, prof=str(line))
        n += 1
    return n


def build(dump: pathlib.Path, out_dir: pathlib.Path, commit: str = "unknown", forever: pathlib.Path | None = None,
          att: pathlib.Path | None = None, build_id: str = "1.60.1.70959", fdb: pathlib.Path | None = None,
          fdbapi: dict | None = None, wiki: pathlib.Path | None = None) -> dict:
    """forever: data/forever_quests.json (the server's answers); its "silent" ids ship as forever.silent.
    att: data/att_forever.json (the command line passes it): Forever's own quests from AllTheThings, as forever.att.
    fdb: data/fdb_forever.json (the command line passes it): ForeverDB's turn-ins, objectives, givers, as forever.fdb.
    fdbapi: achieved_fdbapi_merge.load()'s answers (--fdbapi; local builds only): givers and turn-ins where ours are
    empty (they join forever.fdb), silent ids ForeverDB's players saw leave forever.silent.
    wiki: data/wiki_forever.json (achieved_wiki_read.py; 2026-12-09): fills what every other source left empty, as
    forever.wiki (achieved_wiki_apply)."""
    data = read_dump(dump)
    quests = quest_records(data)
    silent, titles = [], {}
    if forever and forever.exists():
        import json
        snap = json.loads(forever.read_text(encoding="utf-8"))
        silent, titles = snap.get("silent") or [], snap.get("titles") or {}
    npc_names, obj_names = giver_names(data, quests)
    att_ids, att_commit, att_json = [], None, None
    att_file = att
    if att_file and att_file.exists() and titles:
        import json
        att_data = json.loads(att_file.read_text(encoding="utf-8"))
        att_json = att_data
        aq = att_data.get("quests", {}).values()
        maps = ({q.get("map") for q in aq} | {c[2] for q in aq for c in q.get("coords") or [] if len(c) > 2}
                | {m for q in aq for m in q.get("maps") or []}
                | {c[2] for q in aq for c in q.get("giverAt") or [] if len(c) > 2})
        newer = newer_titles(titles, set(silent), att_data,
                             json.loads(fdb.read_text(encoding="utf-8")) if fdb and fdb.exists() else None)
        if newer:
            print(f"Quests newer than the last probe, titles from ForeverDB: {', '.join(sorted(newer))}")
        extra, extra_names = att_quests(att_data, {**newer, **titles}, set(quests), set(silent), map_areas(maps, build_id),
                                        instance_areas({q["inst"] for q in aq if q.get("inst")}, build_id))
        quests.update(extra)
        for npc, n in extra_names.items():
            npc_names.setdefault(npc, n)
        att_ids, att_commit = sorted(extra), att_data.get("commit", "?")
    fdb_ids, fdb_version, unoffered, chains = [], None, [], {}
    if fdb and fdb.exists():
        import json
        fdb_data = json.loads(fdb.read_text(encoding="utf-8"))
        fdb_ids, more_npcs, more_objs = fdb_fill(quests, fdb_data, {num(r["entry"]) for r in rows(data, "quest_template")})
        for npc, n in more_npcs.items():
            npc_names.setdefault(npc, n)
        for obj, n in more_objs.items():
            obj_names.setdefault(obj, n)
        fdb_version = f"{fdb_data.get('version', '?')} ({fdb_data.get('build', '?')})"
        # (PLAN.md F7) ForeverDB's guess which Classic quests nobody is offered in Forever (shown, never hidden), and
        # Forever's special chains (the drawer names a quest's chain)
        unoffered = sorted(set(fdb_data.get("unoffered") or []) & set(quests))
        for i, c in enumerate(fdb_data.get("chains") or [], 1):
            chains[i] = "|".join([c["name"].replace("|", "/"), c["why"].replace("|", "/"), ",".join(map(str, c["quests"])),
                                  (c.get("start") or "").replace("|", "/")])
    # (2026-11-29) what each quest asks for and gives; what Forever changed; where it starts, ends and is done
    fdb_json = fdb_data if fdb_version else None
    own = set(att_ids)
    if fdb_json:
        seen_maps = {facts.code_spot(c)[0] for e in (fdb_json.get("questSeen") or {}).values()
                     for c in (e.get("s"), e.get("e")) if c}
        added = facts.add_seen(quests, fdb_json, titles, set(silent), map_areas(seen_maps, build_id) if seen_maps else {})
        own |= set(added)
        fdb_ids = sorted(set(fdb_ids) | set(added))
        print(f"Forever quests only ForeverDB's players met: {len(added)}")
    item_names = {num(r["entry"]): text(r.get("name")) for r in rows(data, "item_template")}
    template = {num(r["entry"]): r for r in rows(data, "quest_template")}
    touched = facts.apply(quests, template, fdb_json, att_json, titles, item_names, own)
    print(f"Changed in Forever: {len(touched['changed'])}, measured XP: {len(touched['xp'])}, Forever spots: {len(touched['seen'])}")
    for qid, rec in quests.items():  # names of givers and turn-ins the corrections brought in
        f = facts.unpack(rec)
        for i in facts.ids_of(f["startNpcs"]) + facts.ids_of(f["endNpcs"]):
            if i not in npc_names and ((fdb_json or {}).get("names") or {}).get(str(i)):
                npc_names[i] = text(fdb_json["names"][str(i)])
    # (2026-12-09) warcraft.wiki.gg, after every other source: only what they left empty
    wiki_json = wiki_of.load(wiki) if wiki else None
    npc_classic = {num(r["Entry"]): text(r["Name"]) for r in rows(data, "creature_template")}
    wiki_ids, wiki_npcs = wiki_of.quests(quests, wiki_json, {**npc_classic, **npc_names}, item_names)
    for npc, n in wiki_npcs.items():
        npc_names.setdefault(npc, text(n))
    if wiki_json:
        print(f"warcraft.wiki.gg: {len(wiki_ids)} quests filled in, {len(wiki_npcs)} people brought in")
    # (2026-12-14) breadcrumbs and quests tied to another one (achieved_quest_crumbs.py)
    tied = crumbs_of.apply(quests, template, att_json, lambda t: rows(data, t))
    print(f"Breadcrumbs: {len(tied['crumbs'])}, quests only while on another: {len(tied['during'])}, "
          f"not to be skipped: {len(tied['keep'])}")
    print(f"Class quests that had no class (ATT's): {add_classes(quests, att_json)}")
    print(f"Quests ATT sorts under a profession they don't need (Craftsman's Writs): {add_prof(quests, att_json)}")
    twins = add_twins(quests, fdb_json)
    print(f"Exclusive quest groups (classic-db's ExclusiveGroup): {add_exclusive(quests, data)} quests")
    tied["choices"] = crumbs_of.choices(quests, template, att_json, lambda t: rows(data, t))
    print(f"Quests another one closes, and what opens only behind them: {len(tied['choices'])}")
    print(f"Guessed objective places (ForeverDB's qfInfer): {add_infer(quests, fdb_json)} quests")
    print(f"Quest twins (ForeverDB's qfTwin, both ways): {len(twins)}")
    api_ids, api_cleared = [], 0
    if fdbapi and fdbapi.get("quests"):  # (2026-11-28) ForeverDB's API, after the addon data: fills what is still empty
        import achieved_fdbapi_merge as fm
        before = len(silent)
        api_ids, silent, more_npcs, more_objs = fm.quest_merge(quests, fdbapi["quests"], silent, len(FIELDS))
        api_cleared = before - len(silent)
        for npc, n in more_npcs.items():
            npc_names.setdefault(npc, n)
        for obj, n in more_objs.items():
            obj_names.setdefault(obj, n)
        print(f"ForeverDB API {fdbapi['build']}: {len(api_ids):,} quests filled, {api_cleared:,} silent ids seen in Forever")
    # where each quest is offered and its kind (2026-11-22), Library Books
    types = {num(r["entry"]): num(r.get("Type")) for r in rows(data, "quest_template")}
    kinds = quest_kinds(quests, types, build_id)
    starts = start_zones(data, quests, att_json)
    for qid in list(quests):
        z, k = starts.get(qid), kinds.get(qid)
        # (2026-11-29) one giver and players were seen taking it: that zone (the rectangles put Elwynn's south in Duskwood)
        f = facts.unpack(quests[qid])
        # (2026-12-09) also a quest only an item starts: where players took it is where they had the item
        if (f["at"] and f["startNpcs"].count(",") == 0 and not f["startObjects"]
                and (not f["startItems"] or not f["startNpcs"])):
            z = {facts.code_spot(f["at"])[0]}
        if z or k:
            quests[qid] = with_fields(quests[qid], startZones=ids(z or []), kind=str(k or ""))
    books = book_records(att_json, quests)
    # the places of givers, turn-ins and targets (qnpc / qobject spawns), the objects quest items lie in
    need = {i for rec in quests.values() for i in facts.ids_of(facts.unpack(rec)["need"])}
    in_objects = facts.item_objects(rows(data, "gameobject_template"), rows(data, "gameobject_loot_template"), need)
    # (2026-12-09) how the quests' items come about: made from, summons, used at, used on (qitem)
    mech = mech_of.classic(lambda t: rows(data, t), quests)
    att_mech = mech_of.add_att(mech, att_json)
    mech_of.limit_at(mech, rows(data, "gameobject"),
                     {num(r["entry"]): text(r["name"]) for r in rows(data, "gameobject_template")})
    mech_npcs, mech_objs = mech_of.people(mech)
    print(f"Item mechanics: {len(mech):,} items ({att_mech} from AllTheThings), {len(mech_npcs)} creatures, {len(mech_objs)} objects")
    npc_at, obj_at = facts.places(rows(data, "creature"), rows(data, "gameobject"), quests, att_json, fdb_json, build_id,
                                  in_objects, mech_npcs, mech_objs, wiki_json)
    obj_classic = {num(r["entry"]): text(r["name"]) for r in rows(data, "gameobject_template")}
    for i in obj_at:  # (a spell focus an item is used at: its name without "Spell Focus")
        if obj_classic.get(i):
            obj_names.setdefault(i, mech_of.focus_name(obj_classic[i]) if i in mech_objs else obj_classic[i])
    npc_display = displays(rows(data, "creature_template"))
    npc_side = turnin_sides(fdb_json)
    for i in npc_at:
        if npc_classic.get(i):
            npc_names.setdefault(i, npc_classic[i])
    for i in mech_npcs:  # (summoned or used on: Classic's name, else ATT's)
        n = npc_classic.get(i) or text(((att_json or {}).get("names") or {}).get(str(i), [""])[0])
        if n:
            npc_names.setdefault(i, n)
    for i in mech_objs:  # (one without spawns)
        if obj_classic.get(i):
            obj_names.setdefault(i, mech_of.focus_name(obj_classic[i]))
    # a poster Forever moved has a new object id: it carries the name of the one it replaces
    for rec in quests.values():
        f = facts.unpack(rec)
        for col in ("startObjects", "endObjects"):
            known = [obj_names[i] for i in facts.ids_of(f[col]) if obj_names.get(i)]
            for i in facts.ids_of(f[col]):
                if known and i not in obj_names:
                    obj_names[i] = known[0]
    print(f"Quests with a giver's zone: {len(starts):,}, dungeon/raid/PvP: {len(kinds):,}, library books: {len(books)}")
    name = "ACHIEVED_Data_Quests"
    folder = out_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.toc").write_text(
        "## Interface: 16001\n"
        + (schema.toc_title("quests (Classic + Forever)") +
           "## Notes: Every Classic quest with zone, levels, givers, prerequisites and objectives, from CMaNGOS "
           "classic-db; Forever's own quests from AllTheThings.\n"
           "## Author: EmberCatz (data: CMaNGOS classic-db contributors, AllTheThings contributors"
           + (", ForeverDB.net players" if fdb_ids else "") + ")\n"
           if att_ids else
           schema.toc_title("quests (Classic)") +
           "## Notes: Every Classic quest with zone, levels, givers, prerequisites and objectives, from CMaNGOS classic-db.\n"
           "## Author: EmberCatz (data: CMaNGOS classic-db contributors)\n")
        + "## LoadOnDemand: 1\n"
        "## Dependencies: ACHIEVED\n"
        "## X-ACHIEVED-Data: quest, qnpc, qobject, qchain, qbook, qitem, qitemuse, qnpcuse, qobjuse\n"
        "## X-License: GPL-3.0\n"
        f"## X-Source: https://github.com/cmangos/classic-db @ {commit}\n"
        + (f"## X-Source-Forever: https://github.com/ATTWoWAddon/AllTheThings @ {att_commit} (MIT, see ATT-LICENSE.txt)\n"
           if att_ids else "")
        + (f"## X-Credits: {FDB_CREDIT}: turn-ins, objectives, givers, XP, changes and places of Forever's quests (ForeverDB {fdb_version}; "
           "GPL-3.0 with an attribution term, see FDB-NOTICE.txt and FDB-LICENSE.txt)\n" if fdb_ids else "")
        + (f"## X-Credits-Wiki: Data from {wiki_of.CREDIT}: givers, turn-ins, levels, objectives and places of Forever's "
           "quests where the other sources had none (CC BY-SA 4.0, see WIKI-NOTICE.txt)\n"
           if wiki_ids else "")
        + (f"## X-Credits-API: {FDB_CREDIT}: givers and turn-ins, which quests players saw in Forever (ForeverDB API, "
           f"build {fdbapi['build']}; GPL-3.0 with an attribution term)\n" if api_ids or api_cleared else "")
        + "\nData.lua\n", encoding="utf-8")
    q = loot.lua_string
    lines = ["-- Generated by tools/achieved_build_quests.py from CMaNGOS classic-db",
             f"-- (https://github.com/cmangos/classic-db, commit {commit}). GPL-3.0, see LICENSE.md. Don't edit; rebuild."]
    if att_ids:
        lines.append(f"-- Forever's own quests: AllTheThings (MIT, ATT-LICENSE.txt), commit {att_commit}.")
    if fdb_ids:
        from achieved_fdb_read import notice_line
        lines.append(notice_line(fdb_data))
        lines.append("-- (from it: Forever's turn-ins, objectives, givers, XP and places)")
    if api_ids or api_cleared:
        lines.append(f"-- {FDB_CREDIT}: givers and turn-ins from its API (build {fdbapi['build']}).")
    if wiki_ids:
        lines.append(f"-- Data from {wiki_of.CREDIT}, CC BY-SA 4.0 (WIKI-NOTICE.txt): what the other sources left empty.")
    lines += [
             *schema.head("quest")]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(quests.items())]
    lines += ["\t},"]
    credited = sorted(set(fdb_ids) | set(api_ids))
    # (2026-12-15, the user's screenshot) Season of Discovery's quests nothing in Forever names (achieved_leftovers.py)
    import achieved_leftovers as left_of
    leftover = sorted(left_of.quests_left(forever.parent, quests, att_json, fdb_json, wiki_json) if forever else ())
    print(f"Season of Discovery's leftover quests: {len(leftover):,}")
    if (leftover or silent or att_ids or credited or unoffered or touched["changed"] or touched["xp"] or touched["seen"] or wiki_ids
            or twins or tied["crumbs"] or tied["during"] or tied["choices"]):
        from achieved_build_data import pack_ids
        lines += ["\tindexes = { forever = {"]
        if silent:
            lines.append(f"\t\tsilent = {q(pack_ids(sorted(silent)))},")
        if leftover:
            lines.append(f"\t\tleftover = {q(pack_ids(leftover))},")
        if att_ids:  # the quests that are AllTheThings' (MIT), not classic-db's: the drawer says so
            lines.append(f"\t\tatt = {q(pack_ids(att_ids))},")
        if credited:  # the quests ForeverDB's data (addon or API) filled in: the drawer credits it
            lines.append(f"\t\tfdb = {q(pack_ids(credited))},")
        if wiki_ids:  # (2026-12-09) the quests warcraft.wiki.gg filled in: the drawer credits it
            lines.append(f"\t\twiki = {q(pack_ids(wiki_ids))},")
        if twins:  # (2026-12-11) the quests with a twin (ns.QuestTwin reads only these)
            lines.append(f"\t\ttwins = {q(pack_ids(twins))},")
        for key in ("crumbs", "during", "choices"):  # (2026-12-14; ns.QuestSkipped reads only these)
            if tied[key]:
                lines.append(f"\t\t{key} = {q(pack_ids(tied[key]))},")
        if unoffered:
            lines.append(f"\t\tunoffered = {q(pack_ids(unoffered))},")
        # (2026-11-29) Classic quests Forever changed; quests with players' XP; quests with spots players saw in Forever
        for key in ("changed", "xp", "seen"):
            if touched[key]:
                lines.append(f"\t\t{key} = {q(pack_ids(touched[key]))},")
        lines += ["\t} },"]
    lines += ["})"]
    lines += schema.head("qchain")
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(chains.items())]
    lines += ["\t},", "})"]
    lines += schema.head("qbook")
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(books.items())]
    lines += ["\t},", "})"]
    lines += schema.head("qitem")
    lines += [f"\t\t[{k}] = {q(mech_of.record(v))}," for k, v in sorted(mech.items())]
    lines += ["\t},", "})"]
    # (2026-12-11, data_implementation.md 2.1) what each item is to the quests: needed, starts one, part of a quest item
    import achieved_item_use as item_use
    uses = item_use.quest_item_use(quests, {k: mech_of.record(v) for k, v in mech.items()})
    print(f"Item uses (qitemuse): {len(uses):,} items")
    lines += schema.head("qitemuse")
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(uses.items())]
    lines += ["\t},", "})"]
    # (2026-12-12, data_implementation.md 2.9) what each creature and object is to the quests: gives, takes, a target
    import achieved_npc_use as npc_use
    npc_uses, obj_uses = npc_use.quest_npc_use(quests)
    print(f"Creature and object uses (qnpcuse, qobjuse): {len(npc_uses):,} creatures, {len(obj_uses):,} objects")
    for domain, table in (("qnpcuse", npc_uses), ("qobjuse", obj_uses)):
        lines += schema.head(domain)
        lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(table.items())]
        lines += ["\t},", "})"]
    for domain, names, at in (("qnpc", npc_names, npc_at), ("qobject", obj_names, obj_at)):
        lines += schema.head(domain)
        extra = npc_display if domain == "qnpc" else {}
        sides = npc_side if domain == "qnpc" else {}
        # (2026-12-10) a spot on a zone border carries its zone by the client's terrain ("@uiMap", items.hint_spots)
        lines += [f"\t\t[{k}] = {q(record(v, items.hint_spots(';'.join(at.get(k) or [])), extra.get(k), sides.get(k)))},"
                  for k, v in sorted(names.items())]
        lines += ["\t},", "})"]
    lines.append("")
    if api_ids or api_cleared:
        import achieved_fdbapi_merge as fm
        fm.assert_clean("\n".join(lines), "Data.lua")
    (folder / "Data.lua").write_text("\n".join(lines), encoding="utf-8")
    tools = folder / "tools"
    tools.mkdir(exist_ok=True)
    for script in (pathlib.Path(__file__), HERE / "achieved_build_loot.py", HERE / "achieved_quest_facts.py",
                   HERE / "achieved_quest_mech.py", HERE / "achieved_schema.py",
                   HERE / "achieved_classicdb.py",  # (2026-12-10: makes the input dump)
                   HERE / "achieved_terrain.py", HERE / "achieved_build_items.py",  # (zones on a border)
                   HERE / "achieved_item_use.py", HERE / "achieved_build_data.py",  # (2026-12-11: qitemuse)
                   HERE / "achieved_quest_crumbs.py",  # (2026-12-14)
                   HERE / "achieved_leftovers.py",  # (2026-12-15: forever.leftover)
                   HERE / "achieved_npc_use.py"):  # (2026-12-12: qnpcuse, qobjuse, exclusive groups)
        shutil.copy2(script, tools / script.name)
    if silent:
        shutil.copy2(forever, tools / forever.name)
    if leftover and forever.with_name(left_of.QUESTS_OUT.name).exists():
        shutil.copy2(forever.with_name(left_of.QUESTS_OUT.name), tools / left_of.QUESTS_OUT.name)
    if att_ids:  # MIT: the notice travels with the data
        shutil.copy2(att_file, tools / att_file.name)
        shutil.copy2(HERE / "achieved_att_read.py", tools / "achieved_att_read.py")
        lic = HERE / "out" / "att" / "repo" / "LICENSE"
        if lic.exists():
            shutil.copy2(lic, folder / "ATT-LICENSE.txt")
    if fdb_ids:  # GPL-3.0 7(b): ForeverDB's notices travel with the data
        shutil.copy2(fdb, tools / fdb.name)
        shutil.copy2(HERE / "achieved_fdb_read.py", tools / "achieved_fdb_read.py")
        copy_fdb_notices(folder)
    if wiki_ids:  # CC BY-SA 4.0: the notice and the scripts travel with the data
        wiki_of.notice(folder)
        shutil.copy2(wiki, folder / "tools" / wiki.name)
    if api_ids or api_cleared:
        shutil.copy2(HERE / "achieved_fdbapi_merge.py", tools / "achieved_fdbapi_merge.py")
    return {"folder": folder, "fdbapi": {"filled": len(api_ids), "seen": api_cleared} if fdbapi else None,
            "quests": len(quests), "silent": len(silent), "leftover": len(leftover), "att": len(att_ids), "fdb": len(fdb_ids), "wiki": len(wiki_ids), "npcs": len(npc_names), "objects": len(obj_names), "bytes": (folder / "Data.lua").stat().st_size}


def main() -> None:
    args = sys.argv[1:]
    commit = "unknown"
    if "--commit" in args:
        i = args.index("--commit")
        commit = args[i + 1]
        del args[i:i + 2]
    if not args:
        sys.exit(__doc__)
    forever = None if "--classic-only" in args else SNAPSHOT
    if "--classic-only" in args:
        args.remove("--classic-only")
    fdbapi = None
    if "--fdbapi" in args:  # ForeverDB's API answers: local builds only (achieved_fdbapi_merge.py)
        args.remove("--fdbapi")
        import achieved_fdbapi_merge as fm
        fdbapi = fm.load()
    out = pathlib.Path(args[1]) if len(args) > 1 else HERE.parent
    if fdbapi is not None:
        import achieved_fdbapi_merge as fm
        out = fm.guard_out(pathlib.Path(args[1]) if len(args) > 1 else fm.OUT_ROOT)
    items.use_terrain()  # (2026-12-10: zones by the client's terrain; without it by rectangles, as before)
    print(build(pathlib.Path(args[0]), out, commit, forever, ATT_FILE if forever and ATT_FILE.exists() else None,
                fdb=FDB_FILE if forever and FDB_FILE.exists() else None, fdbapi=fdbapi,
                wiki=wiki_of.FILE if forever and wiki_of.FILE.exists() else None))


if __name__ == "__main__":
    main()
