"""Build ACHIEVED_Data_Loot from CMaNGOS classic-db (GPL-3.0): creature, skinning and reference loot tables with chances.

    .venv\\Scripts\\python -I achieved_build_loot.py <ClassicDB_*.sql.gz> [out_dir] [--commit <classic-db commit>]

Source: https://github.com/cmangos/classic-db (Full_DB/ClassicDB_1_12_1_*.sql.gz). The output addon is GPL-3.0 like its
source and ships this script (tools/) and classic-db's LICENSE.md. Its values are Classic's; Forever may differ, and
ACHIEVED labels them "Classic data".

CMaNGOS loot rules, resolved here (one row = entry, item, ChanceOrQuestChance, groupid, mincountOrRef, maxcount):
- groupid 0: the item rolls on its own with its chance.
- groupid > 0: one item per group. Items with a chance keep it; items with chance 0 share what's left equally.
- ChanceOrQuestChance < 0: a quest drop (only while you have the quest); the chance is its absolute value.
- mincountOrRef < 0: a reference: with this row's chance, roll reference_loot_template entry -mincountOrRef,
  maxcount times. References are kept as references (shared world-drop lists would repeat on thousands of creatures)
  and expanded by ACHIEVED when a creature's drops are shown.
- creature_loot_template entry 0 is player insignia loot: skipped.

Output (four data domains in one Data.lua, format 1, fields joined by "|"):
  loot[creatureID]  = drops | quest | refs | refRolls | skin | skinRefs
  lootref[refID]    = drops | quest | refs | refRolls
  fishing[areaID]   = skill | drops | quest | refs | refRolls     what you can fish in a zone or subzone
                      (fishing_loot_template; skill from skill_fishing_base_level, may be negative = anyone)
  dungeon[mapID]    = name | levelMin | levelMax | players | bosses | ...     Classic dungeons and raids
                      (and, since 2026-11-29, Forever's: encounter ids and order, the dungeon's own loot and quests,
                      floors, places, pictures: the fields after bosses, written by achieved_dungeons.py)
                      (instance_template + instance_dungeon_encounters + instance_encounters). bosses: in the
                      game's order, ";"-joined "encounterID,creatureID,name" (creatureID 0 when the credit isn't a
                      kill). The encounter id is what ENCOUNTER_END reports. Names: English; ACHIEVED asks the client
                      for its own first.
  drops/quest/skin: "gap=chance" tokens, item ids ascending as base-36 gaps, chance in thousandths of a percent (base 36,
  at least 1). refs/skinRefs: the same for reference ids. refRolls: "gap=n" for references rolled n > 1 times.
"""
import gzip
import pathlib
import re
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # (python -I leaves the script's folder out)
import achieved_schema as schema  # noqa: E402  (every domain's field list)
DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
TABLES = ("creature_template", "creature_loot_template", "skinning_loot_template", "reference_loot_template",
          "fishing_loot_template", "skill_fishing_base_level", "instance_template", "instance_encounters",
          "instance_dungeon_encounters", "item_template", "creature")
# Classic's instance maps by name (the dump only has entrance labels like "Deadmines - Entering")
INSTANCES = {
    33: "Shadowfang Keep", 34: "The Stockade", 36: "The Deadmines", 43: "Wailing Caverns", 47: "Razorfen Kraul",
    48: "Blackfathom Deeps", 70: "Uldaman", 90: "Gnomeregan", 109: "Sunken Temple", 129: "Razorfen Downs",
    189: "Scarlet Monastery", 209: "Zul'Farrak", 229: "Blackrock Spire", 230: "Blackrock Depths", 249: "Onyxia's Lair",
    289: "Scholomance", 309: "Zul'Gurub", 329: "Stratholme", 349: "Maraudon", 389: "Ragefire Chasm",
    409: "Molten Core", 429: "Dire Maul", 469: "Blackwing Lair", 509: "Ruins of Ahn'Qiraj", 531: "Ahn'Qiraj Temple",
    533: "Naxxramas",
}


def base36(n: int) -> str:
    if n < 36:
        return DIGITS[n]
    s = ""
    while n > 0:
        s = DIGITS[n % 36] + s
        n //= 36
    return s


def pack_values(mapping: dict) -> str:
    """{id: value} -> "gap=value,..." (ids ascending, both base 36). Same token shape as IdSet.PackCounts."""
    out, prev = [], 0
    for key in sorted(mapping):
        out.append(f"{base36(key - prev)}={base36(mapping[key])}")
        prev = key
    return ",".join(out)


def thousandths(chance: float) -> int:
    return max(1, round(chance * 1000))


def write_droptables(folder: pathlib.Path, dt: dict) -> None:
    """DropTables.lua (domain dtdrops) and its licence: a file of its own under CC BY-SA 4.0, as Drop Tables asks."""
    commit = dt["commit"]
    lines = ["-- Forever Drop Tables' shared drop counts: " + dt["attribution"] + ".",
             f"-- From data/shared.json at commit {commit}. Licence: CC BY-SA 4.0 (this file only; see",
             "-- DT-LICENSE-DATA.txt, which also carries the notices of the counts Drop Tables imported).",
             "-- Changed by ACHIEVED's build (tools/achieved_droptables.py): reduced to the looted corpses per creature and",
             "-- the corpses that held each item, summed over group sizes. Generated; don't edit, rebuild.",
             *schema.head("dtdrops")]
    for npc, (opened, drops) in sorted((int(k), v) for k, v in dt["mobs"].items()):
        fields = [str(opened), pack_values({int(i): n for i, n in drops.items()})]
        while fields and fields[-1] == "":
            fields.pop()
        lines.append(f"\t\t[{npc}] = {lua_string('|'.join(fields))},")
    lines += ["\t},", "})", ""]
    (folder / "DropTables.lua").write_text("\n".join(lines), encoding="utf-8")
    lic = HERE / "out" / "droptables" / commit / "LICENSE-DATA"
    if lic.exists():
        shutil.copy2(lic, folder / "DT-LICENSE-DATA.txt")


# ------------------------------------------------------------------------------------------- SQL dump reading
def parse_values(text: str):
    """Yield tuples from a MySQL `VALUES (...),(...);` body. Strings in single quotes with backslash escapes."""
    i, n = 0, len(text)
    while i < n:
        if text[i] != "(":
            i += 1
            continue
        i += 1
        row, cur, in_str = [], [], False
        while i < n:
            c = text[i]
            if in_str:
                if c == "\\":
                    cur.append(text[i + 1])
                    i += 2
                    continue
                if c == "'":
                    in_str = False
                else:
                    cur.append(c)
            elif c == "'":
                in_str = True
            elif c == ",":
                row.append("".join(cur))
                cur = []
            elif c == ")":
                row.append("".join(cur))
                yield row
                break
            else:
                cur.append(c)
            i += 1
        i += 1


# (2026-12-10) a spawn with id 0 is "one of these": classic-db names its creatures in creature_spawn_entry (objects:
# gameobject_spawn_entry), or puts the spawn in a spawn group whose spawn_group_entry rows list them (group Type 0
# creatures, 1 objects). Every builder read such spawns as nobody's: 2,802 creature and 3,614 object spawns in the
# release, 7,974 creature spawns once classic-db's updates are applied (achieved_classicdb.py; Stratholme's undead
# moved into groups). read_dump hands them out as one row per creature or object that may stand there.
SPAWN_KINDS = {"creature": ("creature_spawn_entry", "0"), "gameobject": ("gameobject_spawn_entry", "1")}
SPAWN_HELPERS = ("creature_spawn_entry", "gameobject_spawn_entry", "spawn_group", "spawn_group_spawn",
                 "spawn_group_entry")


def expand_spawns(data: dict) -> None:
    """In place: each `creature` / `gameobject` row with id 0 becomes one row per entry that may spawn there (same
    guid); a row nobody is named for stays out."""
    def dicts(t):
        cols, rs = data.get(t) or ([], [])
        return [dict(zip(cols, r)) for r in rs]
    group_of = {r["Guid"]: r["Id"] for r in dicts("spawn_group_spawn")}
    group_type = {r["Id"]: r["Type"] for r in dicts("spawn_group")}
    group_entries = {}
    for r in dicts("spawn_group_entry"):
        group_entries.setdefault(r["Id"], []).append(r["Entry"])
    for table, (named, gtype) in SPAWN_KINDS.items():
        if table not in data:
            continue
        cols, rs = data[table]
        if "id" not in cols or "guid" not in cols:
            continue
        i_id, i_guid = cols.index("id"), cols.index("guid")
        by_guid = {}
        for r in dicts(named):
            by_guid.setdefault(r["guid"], []).append(r["entry"])
        out = []
        for r in rs:
            if r[i_id] not in ("0", 0):
                out.append(r)
                continue
            g = group_of.get(r[i_guid])
            entries = by_guid.get(r[i_guid]) or (group_entries.get(g, []) if group_type.get(g) == gtype else [])
            for e in dict.fromkeys(entries):
                copy = list(r)
                copy[i_id] = e
                out.append(copy)
        data[table] = (cols, out)


def read_dump(path: pathlib.Path) -> dict:
    """Columns and rows of the tables we need: {table: (columns, rows)}. Spawns with id 0 come out as one row per
    creature or object that may stand there (expand_spawns)."""
    wanted = set(TABLES)
    if wanted & set(SPAWN_KINDS):
        wanted |= set(SPAWN_HELPERS)
    columns, rows = {t: [] for t in wanted}, {t: [] for t in wanted}
    current = None
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r"CREATE TABLE `(\w+)`", line)
            if m:
                current = m.group(1) if m.group(1) in wanted else None
                continue
            if current and line.startswith("  `"):
                columns[current].append(line.split("`")[1])
                continue
            m = re.match(r"INSERT INTO `(\w+)` VALUES ", line)
            if m and m.group(1) in wanted:
                rows[m.group(1)].extend(parse_values(line[m.end():]))
    data = {t: (columns[t], rows[t]) for t in wanted}
    expand_spawns(data)
    return {t: data[t] for t in TABLES}


# ------------------------------------------------------------------------------------------- loot rules
def resolve(rows) -> dict:
    """Template rows -> {entry: {"drops": {item: chance}, "quest": {...}, "refs": {ref: chance}, "rolls": {ref: n}}}."""
    by_entry = {}
    for entry, item, chance, group, minref, maxcount in rows:
        by_entry.setdefault(entry, []).append((item, chance, group, minref, maxcount))
    out = {}
    for entry, items in by_entry.items():
        t = {"drops": {}, "quest": {}, "refs": {}, "rolls": {}}
        groups = {}
        for item, chance, group, minref, maxcount in items:
            if minref < 0:  # a reference row
                ref = -minref
                t["refs"][ref] = max(t["refs"].get(ref, 0), abs(chance) or 100.0)
                if maxcount > 1:
                    t["rolls"][ref] = maxcount
                continue
            if group == 0:
                bucket = "quest" if chance < 0 else "drops"
                t[bucket][item] = max(t[bucket].get(item, 0), abs(chance))
            else:
                groups.setdefault(group, []).append((item, chance))
        for members in groups.values():
            explicit = sum(abs(c) for _, c in members if c != 0)
            equal = [i for i, c in members if c == 0]
            share = max(0.0, 100.0 - explicit) / len(equal) if equal else 0.0
            for item, chance in members:
                value = abs(chance) if chance != 0 else share
                bucket = "quest" if chance < 0 else "drops"
                if value > 0:
                    t[bucket][item] = max(t[bucket].get(item, 0), value)
        out[entry] = t
    return out


# classic-db lists a few loot tables whose gear all drops at 100 %, ungrouped: Scarlet Judge's reference 34010 (33
# pieces), Pyrewood Armorer (8). vmangos lists none of them (achieved_vmangos_compare.py, 2026-11-18), so they're errors,
# not "drops every kill". A table with SUSPECT_GEAR or more such gear rows loses those rows. Consumables at 100 % stay
# (Dalaran Brewmaster's drinks: vmangos agrees).
SUSPECT_GEAR = 5


def gear_ids(data) -> set:
    cols, rows = data.get("item_template") or ([], [])
    if not cols:
        return set()
    ci = {c: cols.index(c) for c in ("entry", "class", "InventoryType")}
    return {int(r[ci["entry"]]) for r in rows if int(r[ci["class"]]) in (2, 4) and int(r[ci["InventoryType"]]) > 0}


def plausible(rows, gear: set) -> tuple[list, list]:
    """Numeric loot rows without the impossible ones (see SUSPECT_GEAR): (rows kept, table entries cleaned)."""
    rows = list(rows)
    count = {}
    for e, i, c, g, m, _ in rows:
        if g == 0 and m >= 0 and c >= 100 and i in gear:
            count[e] = count.get(e, 0) + 1
    bad = {e for e, n in count.items() if n >= SUSPECT_GEAR}
    kept = [r for r in rows if not (r[0] in bad and r[3] == 0 and r[4] >= 0 and r[2] >= 100 and r[1] in gear)]
    return kept, sorted(bad)


def numeric_rows(table):
    cols, rows = table
    idx = [cols.index(c) for c in ("entry", "item", "ChanceOrQuestChance", "groupid", "mincountOrRef", "maxcount")]
    for r in rows:
        e, it, ch, g, mr, mx = (r[i] for i in idx)
        yield int(e), int(it), float(ch), int(g), int(mr), int(mx)


def encode(t: dict) -> list:
    return [pack_values({i: thousandths(c) for i, c in t["drops"].items()}),
            pack_values({i: thousandths(c) for i, c in t["quest"].items()}),
            pack_values({r: thousandths(c) for r, c in t["refs"].items()}),
            pack_values(t["rolls"])]


def lua_string(s: str) -> str:
    # (newlines escaped since 2026-12-09: the hand-written howto notes have them; no other record does)
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "") + '"'


FDB_DUNGEON_COUNTS = {"instances": 0, "bosses": 0, "matched": 0, "bossLoot": 0, "seen": 0}
FDB_QUEST_COUNTS = {"creatures": 0, "pairs": 0}  # (F3: what fdbQ added on the last build)


def fdb_dungeons(fdb_data, data, dungeons: dict, creatures: dict) -> None:
    """ForeverDB's dungeons and raids that classic-db lacks (PLAN.md F2, 2026-11-19: Forever's own instances, world
    bosses, events) join `dungeon`, bosses in order by encounter id; a boss's creature by name (classic-db's names and
    ForeverDB's; only a name meaning one creature), else 0. The drops its players counted on Forever's own bosses
    (Loot.lua's bosses without a creature id, `bossLoot`) go into `loot` as fdbK / fdbN: under the creature when the
    name matched, else under the negative encounter id (Journal reads it for a boss without a creature)."""
    FDB_DUNGEON_COUNTS.update({k: 0 for k in FDB_DUNGEON_COUNTS})
    if not fdb_data:
        return
    cols, rows = data["creature_template"]
    by_name = {}
    if cols:
        ni, ei = cols.index("Name"), cols.index("Entry")
        for r in rows:
            by_name.setdefault(str(r[ni]), set()).add(int(r[ei]))
    for npc, name in (fdb_data.get("names") or {}).items():
        by_name.setdefault(str(name), set()).add(int(npc))

    def creature(name):
        ids = by_name.get(name, set())
        return next(iter(ids)) if len(ids) == 1 else 0

    boss_creature = {}
    for mid, d in sorted((int(k), v) for k, v in (fdb_data.get("dungeons") or {}).items()):
        if mid in dungeons or not d.get("bosses"):
            continue
        parts = []
        for enc, name in d["bosses"]:
            npc = creature(name)
            boss_creature[int(enc)] = npc
            FDB_DUNGEON_COUNTS["bosses"] += 1
            FDB_DUNGEON_COUNTS["matched"] += 1 if npc else 0
            parts.append(f"{enc},{npc},{name.replace('|', '/').replace(';', ',')}")
        lv = (d.get("levels") or []) + ["", ""]
        dungeons[mid] = "|".join([d["name"].replace("|", "/"), str(lv[0] or ""), str(lv[1] or ""),
                                  str(d.get("size") or ""), ";".join(parts)])
        FDB_DUNGEON_COUNTS["instances"] += 1
    for enc, rec in sorted((int(k), v) for k, v in (fdb_data.get("bossLoot") or {}).items()):
        counted = {int(i): v for i, v in (rec.get("loot") or {}).items()}
        if not counted:
            continue
        key = boss_creature.get(enc) or creature(rec.get("name") or "") or -enc
        if key in creatures:
            continue
        creatures[key] = "||||||" + pack_values({i: v[0] for i, v in counted.items()}) + "|" + pack_values(
            {i: v[1] for i, v in counted.items()})
        FDB_DUNGEON_COUNTS["bossLoot"] += 1
    # (the leftovers, 2026-11-19) fdbS, the 10th field: what players saw each boss drop in Forever (Dungeons.lua), under
    # the boss's creature (classic-db's credit creature or the name match), else the negative encounter id; Journal
    # lists the items its table lacks at "chance unknown"
    by_enc = {}
    for rec in dungeons.values():
        for part in rec.split("|")[4].split(";"):
            f = part.split(",", 2)
            if len(f) == 3 and f[0].lstrip("-").isdigit():
                by_enc[int(f[0])] = int(f[1] or 0)
    for d in (fdb_data.get("dungeons") or {}).values():
        for enc, items in (d.get("seen") or {}).items():
            enc = int(enc)
            key = by_enc.get(enc) or -enc
            if not items:
                continue
            f = (creatures.get(key, "").split("|") + [""] * schema.width("loot"))[:schema.width("loot")]
            f[9] = pack_values({int(i): 1 for i in items})
            while f and f[-1] == "":
                f.pop()
            creatures[key] = "|".join(f)
            FDB_DUNGEON_COUNTS["seen"] += len(items)


def build(dump: pathlib.Path, out_dir: pathlib.Path, commit: str = "unknown", fdb: pathlib.Path | None = None,
          extracts: pathlib.Path | None = None, droptables: pathlib.Path | None = None) -> dict:
    """fdb: data/fdb_forever.json (ForeverDB's addon data, GPL-3.0 + credit): the drops its players counted on bosses,
    as the loot records' fdbK (item -> drops) and fdbN (item -> kills) fields.
    droptables: data/droptables.json (achieved_droptables.py, CC BY-SA 4.0): written as its own file DropTables.lua
    (domain dtdrops) with DT-LICENSE-DATA.txt, never mixed into Data.lua (2026-12-03)."""
    data = read_dump(dump)
    FDB_QUEST_COUNTS.update({"creatures": 0, "pairs": 0})
    seen, fdb_data = {}, None
    if fdb and fdb.exists():
        import json
        fdb_data = json.loads(fdb.read_text(encoding="utf-8"))
        seen = {int(n): {int(i): v for i, v in items.items()} for n, items in (fdb_data.get("loot") or {}).items()}
    gear = gear_ids(data)
    creature_rows, bad1 = plausible((r for r in numeric_rows(data["creature_loot_template"]) if r[0] != 0), gear)
    ref_rows, bad2 = plausible(numeric_rows(data["reference_loot_template"]), gear)
    if bad1 or bad2:
        print(f"Left out gear listed at 100 % (SUSPECT_GEAR): loot tables {bad1}, references {bad2}")
    loot = resolve(creature_rows)
    skin = resolve(numeric_rows(data["skinning_loot_template"]))
    refs = resolve(ref_rows)
    cols, rows = data["creature_template"]
    ci = {c: cols.index(c) for c in ("Entry", "LootId", "SkinningLootId")}
    # ForeverDB's quest item chances (PLAN.md F3, QuestXP.lua qdrop: Forever's measured chance first): creature ->
    # {item: %}, kept only where the creature's own table (with its references) doesn't list the item
    quest_drops = {}
    for item, by in ((fdb_data or {}).get("questDrops") or {}).items():
        for npc, pct in by.items():
            if float(pct) > 0:
                quest_drops.setdefault(int(npc), {})[int(item)] = float(pct)

    def listed(t, depth=0):
        items = set(t["drops"]) | set(t["quest"]) if t else set()
        for ref in (t or {}).get("refs", {}):
            r = refs.get(ref)
            if r and depth < 4:  # (references nest)
                items |= listed(r, depth + 1)
        return items

    creatures = {}
    entries = set()
    for r in rows:
        entry, loot_id, skin_id = int(r[ci["Entry"]]), int(r[ci["LootId"]]), int(r[ci["SkinningLootId"]])
        entries.add(entry)
        lt = loot.get(loot_id) if loot_id else None
        st = skin.get(skin_id) if skin_id else None
        extra = {i: p for i, p in quest_drops.get(entry, {}).items() if i not in listed(lt)}
        if not (lt or st or entry in seen or extra):
            continue
        empty = {"drops": {}, "quest": {}, "refs": {}, "rolls": {}}
        d, s = encode(lt or empty), encode(st or empty)
        fields = d + [s[0], s[2]]  # drops, quest, refs, refRolls, skin, skinRefs
        if entry in seen:  # ForeverDB's players' counts: fdbK, fdbN
            fields += [pack_values({i: v[0] for i, v in seen[entry].items()}),
                       pack_values({i: v[1] for i, v in seen[entry].items()})]
        if extra:  # fdbQ: ForeverDB's quest item chances the table lacks
            fields = (fields + ["", ""])[:8] + [pack_values({i: thousandths(p) for i, p in extra.items()})]
            FDB_QUEST_COUNTS["pairs"] += len(extra)
            FDB_QUEST_COUNTS["creatures"] += 1
        while fields and fields[-1] == "":
            fields.pop()
        if fields:
            creatures[entry] = "|".join(fields)
    references = {}
    for ref, t in refs.items():
        fields = encode(t)
        while fields and fields[-1] == "":
            fields.pop()
        if fields:
            references[ref] = "|".join(fields)

    # fishing: what each zone or subzone gives, and the skill it asks for
    fish_skill = {}
    cols, rows = data["skill_fishing_base_level"]
    for r in rows:
        fish_skill[int(r[cols.index("entry")])] = int(r[cols.index("skill")])
    fishing = {}
    fish_rows = numeric_rows(data["fishing_loot_template"]) if data["fishing_loot_template"][0] else []
    for area, t in resolve(fish_rows).items():
        enc = encode(t)
        fields = [str(fish_skill[area]) if area in fish_skill else ""] + enc
        while fields and fields[-1] == "":
            fields.pop()
        fishing[area] = "|".join(fields)

    # dungeons and raids: their bosses in order, the creature that gives the credit, the level range
    def table(name):  # a dump without the table (the tests' small ones): no rows
        cols, rows = data[name]
        return [dict(zip(cols, r)) for r in rows] if cols else []
    credit = {int(r["entry"]): (int(r["creditType"]), int(r["creditEntry"])) for r in table("instance_encounters")}
    bosses = {}
    for r in sorted(table("instance_dungeon_encounters"), key=lambda r: (int(r["MapId"]), int(r["EncounterIndex"]))):
        enc, mid = int(r["Id"]), int(r["MapId"])
        kind, entry = credit.get(enc, (1, 0))
        name = r["EncounterName"].replace("|", "/").replace(";", ",")
        bosses.setdefault(mid, []).append(f"{enc},{entry if kind == 0 else 0},{name}")
    dungeons = {}
    for r in table("instance_template"):
        mid = int(r["map"])
        if mid not in INSTANCES or mid not in bosses:
            continue
        dungeons[mid] = "|".join([INSTANCES[mid], r["levelMin"], r["levelMax"], r["maxPlayers"], ";".join(bosses[mid])])
    fdb_dungeons(fdb_data, data, dungeons, creatures)
    att_commit = None
    if fdb_data:  # (the Journal, 2026-11-29: the dungeon's own items and quests, floors, places, pictures)
        import csv
        import json
        import achieved_dungeons

        def read(file):
            if extracts and (extracts / file).exists():  # (the watch: this run's own extract)
                return json.loads((extracts / file).read_text(encoding="utf-8"))
            return json.loads((HERE / "data" / file).read_text(encoding="utf-8")) if (HERE / "data" / file).exists() else {}
        client = read("dungeon_client.json")
        att_commit = read("att_dungeons.json").get("commit")
        enc_csv = HERE / "out" / "wago" / str(client.get("forever")) / "DungeonEncounter.csv"
        with_enc = list(csv.DictReader(enc_csv.open(encoding="utf-8", newline=""))) if enc_csv.exists() else []
        dungeons = achieved_dungeons.records(data, dungeons, fdb_data, {int(k): v for k, v in (read("att_dungeons.json").get("instances") or {}).items()},
                                             client, read("forever_client_items.json").get("items"), with_enc)
        print(f"Dungeons: {achieved_dungeons.COUNTS}")

    name = "ACHIEVED_Data_Loot"
    folder = out_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    dt = None
    if droptables and droptables.exists():
        import json
        dt = json.loads(droptables.read_text(encoding="utf-8"))
    (folder / f"{name}.toc").write_text(
        "## Interface: 16001\n"
        + schema.toc_title("loot tables (Classic + Forever)" if seen else "loot tables (Classic)")
        + "## Notes: Creature, skinning, fishing and shared loot tables with drop chances, and Classic's dungeons and bosses, from CMaNGOS classic-db (Classic values).\n"
        + ("## Author: EmberCatz (data: CMaNGOS classic-db contributors"
           + (", AllTheThings contributors" if att_commit else "") + (", ForeverDB.net players" if seen else "")
           + (", Forever Drop Tables contributors" if dt else "") + ")\n")
        + "## LoadOnDemand: 1\n"
        "## Dependencies: ACHIEVED\n"
        + ("## X-ACHIEVED-Data: loot, lootref, fishing, dungeon, lootuse, dtdrops\n" if dt else
           "## X-ACHIEVED-Data: loot, lootref, fishing, dungeon, lootuse\n")
        + ("## X-License: GPL-3.0 (DropTables.lua: CC BY-SA 4.0)\n" if dt else "## X-License: GPL-3.0\n")
        + f"## X-Source: https://github.com/cmangos/classic-db @ {commit}\n"
        + ("## X-Credits: Data from ForeverDB.net (https://foreverdb.net): boss drops its players counted in Forever "
           f"(ForeverDB {(fdb_data or {}).get('version', '?')}; GPL-3.0 with an attribution term, see FDB-NOTICE.txt and "
           "FDB-LICENSE.txt)\n" if seen else "")
        + (f"## X-Source-Forever: https://github.com/ATTWoWAddon/AllTheThings @ {att_commit} (the dungeons' own drops, quests "
           "and lore; MIT, see ATT-LICENSE.txt)\n" if att_commit else "")
        + (f"## X-Credits-DropTables: {dt['attribution']} (drop counts, commit {dt['commit'][:7]}; CC BY-SA 4.0, see "
           "DT-LICENSE-DATA.txt; DropTables.lua only)\n" if dt else "")
        + "\nData.lua\n" + ("DropTables.lua\n" if dt else ""), encoding="utf-8")
    if dt:
        write_droptables(folder, dt)
    lines = ["-- Generated by tools/achieved_build_loot.py from CMaNGOS classic-db",
             f"-- (https://github.com/cmangos/classic-db, commit {commit}). GPL-3.0, see LICENSE.md. Don't edit; rebuild."]
    if seen:
        from achieved_fdb_read import notice_line
        lines.append(notice_line(fdb_data or {}))
        lines.append("-- (its counts are the loot records' fdbK / fdbN / fdbS / fdbQ)")
    lines += schema.head("loot")
    lines += [f"\t\t[{k}] = {lua_string(v)}," for k, v in sorted(creatures.items())]
    lines += ["\t},", "})", *schema.head("lootref")]
    lines += [f"\t\t[{k}] = {lua_string(v)}," for k, v in sorted(references.items())]
    lines += ["\t},", "})", *schema.head("fishing")]
    lines += [f"\t\t[{k}] = {lua_string(v)}," for k, v in sorted(fishing.items())]
    lines += ["\t},", "})", *schema.head("dungeon")]
    lines += [f"\t\t[{k}] = {lua_string(v)}," for k, v in sorted(dungeons.items())]
    # (2026-12-11, data_implementation.md 2.1) the instances whose own loot lists each item
    import achieved_item_use as item_use
    uses = item_use.loot_item_use(dungeons)
    print(f"Item uses (lootuse): {len(uses):,} items")
    lines += ["\t},", "})", *schema.head("lootuse")]
    lines += [f"\t\t[{k}] = {lua_string(v)}," for k, v in sorted(uses.items())]
    lines += ["\t},", "})", ""]
    (folder / "Data.lua").write_text("\n".join(lines), encoding="utf-8")
    tools = folder / "tools"
    tools.mkdir(exist_ok=True)
    shutil.copy2(__file__, tools / pathlib.Path(__file__).name)
    shutil.copy2(HERE / "achieved_schema.py", tools / "achieved_schema.py")
    for extra in ("achieved_item_use.py", "achieved_build_data.py"):  # (2026-12-11: lootuse)
        shutil.copy2(HERE / extra, tools / extra)
    shutil.copy2(HERE / "achieved_classicdb.py", tools / "achieved_classicdb.py")  # (2026-12-10: makes the input dump)
    if seen:  # GPL-3.0 7(b): ForeverDB's notices travel with the data
        sys.path.insert(0, str(HERE))  # (python -I leaves the script's folder out)
        from achieved_fdb_read import copy_fdb_notices
        shutil.copy2(fdb, tools / fdb.name)
        shutil.copy2(HERE / "achieved_fdb_read.py", tools / "achieved_fdb_read.py")
        copy_fdb_notices(folder)
    if att_commit:
        for extra in ("achieved_dungeons.py", "achieved_dungeon_art.py"):
            shutil.copy2(HERE / extra, tools / extra)
        for extra in ("dungeon_client.json", "att_dungeons.json"):
            shutil.copy2(HERE / "data" / extra, tools / extra)
        lic = HERE / "out" / "att" / "repo" / "LICENSE"
        if lic.exists():
            shutil.copy2(lic, folder / "ATT-LICENSE.txt")
    if dt:
        shutil.copy2(HERE / "achieved_droptables.py", tools / "achieved_droptables.py")
        shutil.copy2(droptables, tools / droptables.name)
    return {"folder": folder, "creatures": len(creatures), "fdb": len(seen), "dt": len((dt or {}).get("mobs") or {}),
            "references": len(references), "fishing": len(fishing),
            "dungeons": len(dungeons),
            "bytes": (folder / "Data.lua").stat().st_size}


def main() -> None:
    args = sys.argv[1:]
    commit = "unknown"
    if "--commit" in args:
        i = args.index("--commit")
        commit = args[i + 1]
        del args[i:i + 2]
    if not args:
        sys.exit(__doc__)
    fdb = None
    if "--classic-only" in args:
        args.remove("--classic-only")
    elif (HERE / "data" / "fdb_forever.json").exists():
        fdb = HERE / "data" / "fdb_forever.json"
    out = pathlib.Path(args[1]) if len(args) > 1 else HERE.parent
    dt = HERE / "data" / "droptables.json"
    print(build(pathlib.Path(args[0]), out, commit, fdb, droptables=dt if dt.exists() else None))


if __name__ == "__main__":
    main()
