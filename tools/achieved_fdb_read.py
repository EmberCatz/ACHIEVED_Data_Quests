"""Read ForeverDB's addon data into plain JSON (ACHIEVED/docs/PLAN.md item 2, 2026-11-18; the user's go to use it).

    .venv\\Scripts\\python -I achieved_fdb_read.py [--fdb <folder with ForeverDB's Data/ and NOTICE.txt>]

ForeverDB (https://foreverdb.net) ships its data in its addon under GPL-3.0 with one added term (section 7(b)): keep its
notices and credit "Data from ForeverDB.net (https://foreverdb.net)" where a work lists its credits and sources. Copy
the addon's Data/, NOTICE.txt, LICENSE.txt and COPYING.txt to out/foreverdb/<version>/ (the newest is used). Its
foreverdb.net web API is a different thing with its own terms: not used. Its code is not used either: the data files
are plain Lua tables and run here in a sandbox (no libraries at all).

Writes data/fdb_forever.json: {"version", "build", "credit",
  "quests": {id: {"title", "level", "minLevel", "objective", "starts": [kind, id], "ends": [kind, id], "seen", "new"}},
  "names": {npc: name}, "vendors": {npc: [name, title, uiMap, x, y, side]} (vendors and trainers seen in Forever),
  "loot": {npc: {item: [drops, kills]}} (boss drops its players counted),
  "seenBy": {npc: [items]} (seen dropping from a boss, no chance measured),
  "recipes": {craft spell: {"prof", "name", "skill", "yellow", "green", "grey", "item", "count", "reagents",
             "learned" ("i<item>" recipe item, "t" trainer, "a" automatic, "" not known), "camp" (camp tier), "new",
             "classicSkill" (1: the skill is Classic's trainer data, not seen in Forever), "focus" (a place's name),
             "tools" (item names), "fewest", "most" (a random count: count is then the average; 0 = fixed), "cost"
             (trainer cost in copper, 0 = none), "drops" (recipeInfo dr: up to three creature names, or a phrase
             such as "world drop (level 11-37 creatures)"), "dropsAll" (dn: drop sources in all)}} (2026-11-19:
             Forever's profession table; the last five 2026-12-11),
  "sold": {item: [vendor npc, ...]} (NPCs.lua: who sells it, Forever's vendors included),
  "itemFacts": {item: {"rep": [[faction name, rank 4-8]], "drop": [creature or object name, chance in 1/10000,
               1 = Classic data, number of sources]}} (Items.lua, PLAN.md F1),
  "dungeons": {instance map: {"name", "kind", "size", "levels": [min, max], "bosses": [[encounter, name]],
              "seen": {encounter: [items players saw it drop]}}} (Dungeons.lua, PLAN.md F2),
  "bossLoot": {encounter: {"name", "loot": {item: [drops, kills]}, "seen": [items]}} (Loot.lua's bosses without a
              creature id, matched to Dungeons.lua's encounter by boss name in the same instance),
  "questDrops": {quest item: {creature: drop % per kill}} (QuestXP.lua qdrop: Forever's measured chance first, else
              classic-db's; PLAN.md F3),
  "rares": {npc: {"name", "levels": [lo, hi], "rank" (creature rank: 2 rare elite, 4 rare), "respawn": [lo, hi]
           (seconds), "spots": [[uiMap, x, y]] (where players saw it in Forever, else Classic's), "seen"}}
           (Rares.lua, PLAN.md F4),
  "pets": {npc: {"name", "family", "levels": [lo, hi], "rank", "spots": [[uiMap, x, y]], "seen"}} (tameable beasts),
  "creatureLevels": {npc: [lo, hi]} (Gather.lua: skinnable creatures' levels),
  "petFamilies": {family: {"name", "diet": [food types], "abilities": [first rank's spell id], "ranks": [[ability, [[spell,
                 pet level], ...]], ...]}} (Pets.lua, PLAN.md F5),
  "collections": {"mounts": {spell: [item, source, why]}, "pets": {spell: [item, source, why]},
                  "titles": {name: how}} (Collections.lua, PLAN.md F6; source = "kind~text~1 seen in Forever"),
  "unoffered": [Classic quests players were most likely never offered in Forever] (QuestClassic.lua qcGone, a guess),
  "chains": [{"name", "why", "quests": [ids]}] (SpecialQuests.lua: Forever's special chains; PLAN.md F7),
  "questSeen": {quest: {"s", "e": a spot, "o": {objective: [spots]}}} (QuestForever.lua qfSeen: where players took it,
          handed it in and made progress in Forever; the client's own quest points, qfPoi, where nobody was seen). A spot
          is ForeverDB's base-36 code: uiMap * 1e6 + x * 10 * 1e3 + y * 10 (percent),
  "questXP": {quest: its full XP, measured by players} (QuestXP.lua qxp.q),
  "questCounts": {quest: "c:8,i:5,o:3"} (QuestXP.lua qobj: objective kinds and counts in the quest log),
  "turnins": {quest: {"h": [npc], "a": [npc], "seen": {npc: [first, last version]}}} (QuestForever.lua of every version
          kept in out/foreverdb/ up to this one: quests whose one recorded turn-in was seen at a Horde and at an
          Alliance NPC; the quest build keeps both, 2026-12-09),
  "camp": {made item: {"prof", "tier", "skill", "kit", "reagents", "fx"}} (Camp.lua: every profession's camp
          features, 2026-11-19),
  "favor": {"currency", "rep": {"A", "H"}, "vendors": {npc: [name, side, profession name or ""]},
           "offers": {npc: {item: price in Favor}}, "ranks": {item: reputation rank it needs},
           "crates": [[crate item, Favor it earns, "item:count,..." to fill it]]} (Favor.lua: Merchant's Favor),
  "profTrainers": {skill line: [npc, ...]} (NPCs.lua profTrainers: profession trainers by profession name, turned into
          skill lines by PROF_LINES; 2026-12-11, data_implementation.md step 1: Herbalism and Skinning trainers, whose
          classic-db rows name no skill, and Forever's own trainers, which classic-db lacks),
  "classTrainers": {class id: [npc, ...]} (NPCs.lua classTrainers by class name, CLASS_IDS; 2026-12-12, 2.9: the
          Forever-own class trainers classic-db lacks),
  "twins": {quest: twin} (QuestForever.lua qfTwin: the same quest under another number, same title, level, giver,
          ender, masks and text; done under one is done under both. As ForeverDB lists it: some pairs one way only),
  "questItemSrc": {item: {"n<creature>" / "o<object>": share in %}} (QuestForever.lua qfItemSrc, 2026-12-11: items
          that start a quest and where players looted them. The share is of the item's loots, summing to about 100 per
          item: who drops it, not a chance per kill),
  "questInfer": {quest: {objective: [spots]}} (QuestForever.lua qfInfer, 2026-12-11: where an objective that only names
          an NPC or a trainer happens, inferred from that one's spot; ForeverDB ranks it below every seen place and
          labels it inferred. The spots are questSeen's base-36 codes),
  "rareByInst": {instance map: [npc]} (Rares.lua rareByInst, 2026-12-11: the rares inside each dungeon or raid),
  "counts": {table: records} (2026-12-11, data_implementation.md D0: every ForeverDB table read() reads, by TABLES;
          the watch's report compares them with the extract in use, so a table ForeverDB renames or drops shows),
  "missing": [tables read() expected but didn't find] (a warning, not a crash: older versions lack newer tables).
kind: "n" a creature, "o" a game object.
"""
import json
import pathlib
import re
import sys

from lupa import lua51

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE / "out" / "foreverdb"
OUT = HERE / "data" / "fdb_forever.json"
CREDIT = "Data from ForeverDB.net (https://foreverdb.net)"


def notice_line(fdb: dict) -> str:
    """ForeverDB's notice line for the top of a Data.lua that holds its data (2026-12-06). Its licence's 7(b) term 1:
    keep the line starting "-- Data: ForeverDB.net (https://foreverdb.net)" in every file its data is taken into."""
    return (f"-- Data: ForeverDB.net (https://foreverdb.net), ForeverDB {fdb.get('version', '?')}, build "
            f"{fdb.get('build', '?')}. Reuse requires this credit: see FDB-NOTICE.txt (GPL-3.0 section 7(b)).")
# Only ForeverDB's own data. Since 0.77.3 it also ships community data in files of their own (QuestQuestie.lua from
# QuestieDB, LootCommunity.lua CC BY-SA 4.0, QuestAtt.lua, TravelCommunity.lua; its NOTICE sections 8-12): never add
# those here without the user's call (ACHIEVED docs/PLAN.md section 3: QuestieDB rows must not ship).
FILES = ("Meta.lua", "QuestForever.lua", "NPCs.lua", "Loot.lua", "Recipes.lua", "Items.lua", "Dungeons.lua", "DungeonMaps.lua",
         "QuestXP.lua", "Rares.lua", "Pets.lua", "Collections.lua", "QuestClassic.lua", "SpecialQuests.lua",
         "Camp.lua", "Favor.lua", "Gather.lua")
# Read by achieved_fdbapi_compare.py only. The watch copies FILES + COMPARED and the notices, nothing else: since 0.78.0
# QuestCompletist.lua is in the addon, "NOT licensed under GPL-3.0: do not copy this file out of the addon".
COMPARED = ("SearchNames.lua", "Gear.lua")
# (2026-12-11, D0) Every ForeverDB table read() takes, with where its records sit: None = the table's own entries, a
# key = the entries of that sub-table, "*" = the entries of every sub-table summed. A new table read() takes goes here
# too, so its count reaches the watch's report.
TABLES = {"meta": None, "qfQuests": None, "qfNpcNames": None, "npcs": None, "lootDB": "inst", "recipes": "*",
          "recipeInfo": None, "sold": None, "items": None, "dungeons": None, "dungeonMaps": None, "rareRows": None,
          "petBeasts": None, "petFamilies": None, "gatherData": "kinds", "collMounts": None, "collPets": None,
          "collTitles": None, "qcGone": None, "specialQuests": "chains", "camp": None, "favor": "offers",
          "qdrop": None, "qfSeen": None, "qfPoi": None, "qxp": "q", "qobj": None, "profTrainers": "*",
          "qfTwin": None, "qfItemSrc": None, "qfInfer": None,
          "rareByInst": None, "classTrainers": "*"}
# ForeverDB's profession names -> skill lines (profTrainers)
PROF_LINES = {"Alchemy": 171, "Blacksmithing": 164, "Enchanting": 333, "Engineering": 202, "Leatherworking": 165,
              "Tailoring": 197, "Herbalism": 182, "Mining": 186, "Skinning": 393, "Cooking": 185, "First Aid": 129,
              "Fishing": 356}

SANDBOX = r"""
NS = {}
function FDB_RUN(code, name)
    local f, err = loadstring(code, name)
    if not f then return false, err end
    -- pure Lua basics only (QuestXP.lua walks its tables while loading); no io, os, load, require, debug
    setfenv(f, { pairs = pairs, ipairs = ipairs, next = next, select = select, type = type, tonumber = tonumber,
        tostring = tostring, string = string, table = table, math = math })
    local ok, e = pcall(f, "ForeverDB", NS)
    return ok, e
end
"""


def newest() -> pathlib.Path:
    found = sorted((p for p in ROOT.glob("*") if (p / "Data").is_dir()), key=lambda p: p.stat().st_mtime)
    if not found:
        sys.exit(__doc__)
    return found[-1]


def ref(text: str):
    m = re.match(r"^([no])(\d+)$", text or "")
    return [m.group(1), int(m.group(2))] if m else None


def num(v: str):
    return int(v) if re.match(r"^\d+$", v or "") else None


def real_name(name) -> str:
    """ForeverDB's stand-in for an NPC it has no name for ("NPC 251978", 0.67.1) -> "": the addon then shows #id and
    asks the client"""
    name = str(name or "")
    return "" if re.fullmatch(r"NPC \d+", name) else name


def toc_version(folder: pathlib.Path) -> str | None:
    """The addon's own version, its TOC's "## Version" (2026-12-04: 0.84.0's Meta.lua still said addon="0.83.1"; the
    game, the user's addon manager and ACHIEVED's "Check data versions" all go by the TOC)."""
    toc = folder / "ForeverDB.toc"
    if not toc.exists():
        return None
    for line in toc.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.lower().startswith("## version:"):
            return line.split(":", 1)[1].strip() or None
    return None


def read(folder: pathlib.Path) -> dict:
    lua = lua51.LuaRuntime(unpack_returned_tuples=True, register_eval=False)
    lua.execute(SANDBOX)
    g = lua.globals()
    for name in FILES:
        ok, err = g.FDB_RUN((folder / "Data" / name).read_text(encoding="utf-8"), name)
        if not ok:
            sys.exit(f"{name}: {err}")
    ns = g.NS
    counts, missing = count_tables(lua, ns)
    quests = {}
    for k, v in ns.qfQuests.items():
        # title|level|min level|objective text|starts|ends|players who saw it|1 = new in Forever|...
        f = (str(v).split("|") + [""] * 11)[:11]
        quests[int(k)] = {"title": f[0], "level": num(f[1]), "minLevel": num(f[2]), "objective": f[3],
                          "starts": ref(f[4]), "ends": ref(f[5]), "seen": num(f[6]) or 0, "new": f[7] == "1"}
    names = {int(k): real_name(v) for k, v in ns.qfNpcNames.items() if real_name(v)}
    vendors = {}
    for k, v in ns.npcs.items():
        row = [v[i] for i in range(1, 8)]  # name, title, map, x, y, side, seen in Forever
        if row[6] == 1:
            row[0] = real_name(row[0])
            vendors[int(k)] = row[:6]
    # drop counts its players measured on bosses (Loot.lua: "item:pct:src[:h[:kills[:seen]]]", src f = seen in
    # Forever, kills = looted kills it was measured over): {npc: {item: [drops, kills]}}; bosses without a creature id
    # (some of Forever's own dungeons) can't be matched and stay out
    loot, seen_by = {}, {}
    dungeons = read_dungeons(ns)
    boss_loot = {}
    for ikey, inst in ns.lootDB.inst.items():
        for boss in (inst["bosses"] or {}).values():
            npc = boss["npc"]
            if not isinstance(npc, int):  # (Forever's own bosses: by encounter, PLAN.md F2)
                enc = encounter_of(dungeons, inst, ikey, str(boss["name"] or ""))
                if enc:
                    rec = boss_loot.setdefault(enc, {"name": str(boss["name"]), "loot": {}, "seen": []})
                    for entry in str(boss["loot"] or "").split(";"):
                        p = entry.split(":")
                        if len(p) >= 5 and p[2] == "f" and num(p[0]) and num(p[4]):
                            rec["loot"][int(p[0])] = [round(float(p[1]) * int(p[4]) / 100), int(p[4])]
                        elif len(p) >= 3 and p[2] == "f" and num(p[0]):
                            rec["seen"].append(int(p[0]))
                continue
            for entry in str(boss["loot"] or "").split(";"):
                p = entry.split(":")
                if len(p) >= 5 and p[2] == "f" and num(p[0]) and num(p[4]):
                    kills = int(p[4])
                    loot.setdefault(npc, {})[int(p[0])] = [round(float(p[1]) * kills / 100), kills]
                elif len(p) >= 3 and p[2] == "f" and num(p[0]):  # seen dropping, no chance measured
                    seen_by.setdefault(npc, set()).add(int(p[0]))
    meta = ns.meta
    return {"version": toc_version(folder) or str(meta["addon"]), "build": str(meta["build"]), "credit": CREDIT,
            "quests": quests, "names": names, "vendors": vendors, "loot": loot,
            "seenBy": {n: sorted(v) for n, v in seen_by.items()}, "recipes": recipes(ns), "sold": sold(ns),
            "itemFacts": item_facts(ns), "dungeons": dungeons, "bossLoot": boss_loot,
            "dungeonMaps": read_dungeon_maps(ns),
            "rares": rares(ns), "pets": pets(ns), "creatureLevels": creature_levels(ns), "petFamilies": pet_families(ns), "collections": collections(ns),
            "unoffered": sorted(int(k) for k in (ns.qcGone or {}).keys() if num(str(k))),
            "chains": chains(ns), "camp": camp(ns), "favor": favor(ns),
            "questDrops": {int(i): {int(c): float(p) for c, p in v.items()} for i, v in (ns.qdrop or {}).items()
                           if num(str(i))},
            "questSeen": quest_seen(ns),
            "questXP": {int(q): int(x) for q, x in ((ns.qxp["q"] if ns.qxp is not None else None) or {}).items()
                        if num(str(q))},
            "questCounts": {int(q): str(v) for q, v in (ns.qobj or {}).items() if num(str(q))},
            "turnins": turnins(folder), "profTrainers": prof_trainers(ns), "classTrainers": class_trainers(ns),
            "twins": {int(q): int(t) for q, t in (ns.qfTwin or {}).items() if num(str(q)) and num(str(t))},
            "questItemSrc": quest_item_sources(ns), "questInfer": quest_infer(ns),
            "rareByInst": {int(m): sorted({int(n) for n in re.findall(r"\d+", str(v))})
                           for m, v in (ns.rareByInst or {}).items() if num(str(m))},
            "counts": counts, "missing": missing}


def count_tables(lua, ns) -> tuple[dict, list]:
    """(2026-12-11, D0) {table: records} for every table in TABLES, and the ones missing. A missing table (or sub-table)
    becomes an empty one, so read() goes on with it empty; only meta is required."""
    if ns.meta is None:
        sys.exit("ForeverDB: no meta table (Meta.lua): not ForeverDB's data, or its format changed")
    fill = lua.eval("function(ns, name, sub) ns[name] = ns[name] or {} if sub then ns[name][sub] = ns[name][sub] or {} end end")
    counts, missing = {}, []
    for name, sub in TABLES.items():
        t = ns[name]
        if t is None or (sub not in (None, "*") and t[sub] is None):
            missing.append(name)
            print(f"ForeverDB: no table {name}{'.' + sub if sub not in (None, '*') else ''}: read as empty",
                  file=sys.stderr)
            fill(ns, name, sub if sub not in (None, "*") else None)
            counts[name] = 0
            continue
        if sub == "*":
            counts[name] = sum(sum(1 for _ in v.values()) if hasattr(v, "values") else 1 for v in t.values())
        else:
            counts[name] = sum(1 for _ in (t[sub] if sub else t).keys())
    return counts, missing


ITEM_SRC = re.compile(r"([no])(\d+):([\d.]+)")


def quest_infer(ns) -> dict:
    """QuestForever.lua qfInfer[quest] = {o = {[objective] = "spot spot"}}: {quest: {objective: [spots]}} (2026-12-11)"""
    out = {}
    for q, rec in (ns.qfInfer or {}).items():
        if not num(str(q)) or not hasattr(rec, "keys"):
            continue
        for n, codes in (rec["o"] or {}).items():
            found = SPOT.findall(str(codes))
            if found and num(str(n)):
                out.setdefault(int(q), {})[int(n)] = found
    return out


def quest_item_sources(ns) -> dict:
    """QuestForever.lua qfItemSrc[item] = "n478:65.0 o1765:100.0": {item: {"n478": 65.0, ...}} (2026-12-11). A part in
    another form is left out with a warning (a new prefix, or a changed format)."""
    out = {}
    for item, text in (ns.qfItemSrc or {}).items():
        if not num(str(item)):
            continue
        got = {}
        for part in str(text).split():
            m = ITEM_SRC.fullmatch(part)
            if m:
                got[m.group(1) + m.group(2)] = float(m.group(3))
            else:
                print(f"ForeverDB qfItemSrc[{item}]: unknown part {part!r}, left out", file=sys.stderr)
        if got:
            out[int(item)] = got
    return out


# (2026-12-12, data_implementation.md 2.9) ForeverDB's class names -> the game's class ids (UnitClass' third value)
CLASS_IDS = {"WARRIOR": 1, "PALADIN": 2, "HUNTER": 3, "ROGUE": 4, "PRIEST": 5, "SHAMAN": 7, "MAGE": 8, "WARLOCK": 9,
             "DRUID": 11}


def class_trainers(ns) -> dict:
    """NPCs.lua classTrainers = {WARRIOR = {npc, ...}, ...}: {class id: [npc]} (2026-12-12). A class name CLASS_IDS
    doesn't know is left out with a warning."""
    out = {}
    for cls, npcs in (ns.classTrainers or {}).items():
        cid = CLASS_IDS.get(str(cls))
        if not cid:
            print(f"ForeverDB classTrainers: unknown class {cls!r}, left out", file=sys.stderr)
            continue
        ids = sorted({int(n) for n in npcs.values() if isinstance(n, (int, float)) and n > 0})
        if ids:
            out[cid] = ids
    return out


def prof_trainers(ns) -> dict:
    """NPCs.lua profTrainers = {Alchemy = {npc, ...}, ["First Aid"] = {...}}: {skill line: [npc]} (2026-12-11). A name
    PROF_LINES doesn't know is left out with a warning (a new profession, or a renamed one)."""
    out = {}
    for prof, npcs in (ns.profTrainers or {}).items():
        line = PROF_LINES.get(str(prof))
        if not line:
            print(f"ForeverDB profTrainers: unknown profession {prof!r}, left out", file=sys.stderr)
            continue
        ids = sorted({int(n) for n in npcs.values() if isinstance(n, (int, float)) and n > 0})
        if ids:
            out[line] = ids
    return out


QF_LINE = re.compile(r'^\[(\d+)\]="((?:[^"\\]|\\.)*)"', re.M)


def vkey(name: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in name.split("."))


def turnins(folder: pathlib.Path) -> dict:
    """(2026-12-09) ForeverDB keeps one turn-in per quest, the one its players last saw, with their side (h / a): a quest
    handed in at a Horde and an Alliance NPC flips between versions (95534 Strahnbrad Mystery: 2378 Southshore in
    0.65.0-0.76.1, 2402 Tarren Mill in 0.77.3, 2378 again until 0.89.0, 2402 in 0.89.0, 2378 in 0.90.0), and a build
    from one version shows one side the other's NPC. Every version kept beside this one (ROOT, up to this one) is read:
    {quest: {"h": [npc], "a": [npc], "seen": {npc: [first version, last version]}}}, only quests seen on both sides."""
    root, top = folder.parent, vkey(folder.name)
    sides, seen = {}, {}
    for v in sorted((p for p in root.iterdir() if (p / "Data" / "QuestForever.lua").exists() and vkey(p.name) <= top),
                    key=lambda p: vkey(p.name)):
        done = set()
        for m in QF_LINE.finditer((v / "Data" / "QuestForever.lua").read_text(encoding="utf-8")):
            q, f = int(m.group(1)), m.group(2).split("|")
            if q in done or len(f) < 11:  # (the quest table comes first; later tables use the same keys)
                continue
            done.add(q)
            end, side = f[5], f[10]
            if side in ("h", "a") and re.fullmatch(r"n\d+", end):
                npc = int(end[1:])
                sides.setdefault(q, {"h": set(), "a": set()})[side].add(npc)
                seen.setdefault(q, {}).setdefault(npc, [v.name, v.name])[1] = v.name
    return {q: {"h": sorted(s["h"]), "a": sorted(s["a"]), "seen": seen[q]}
            for q, s in sorted(sides.items()) if s["h"] and s["a"] and s["h"] != s["a"]}


SPOT = re.compile(r"[0-9a-z]{4,7}")


def quest_seen(ns) -> dict:
    """{quest: {"s": spot, "e": spot, "o": {n: [spots]}}} from qfSeen, then qfPoi for what nobody was seen doing"""
    out = {}
    for table in (ns.qfSeen, ns.qfPoi):
        for q, rec in (table or {}).items():
            if not num(str(q)):
                continue
            e = out.setdefault(int(q), {})
            for key in ("s", "e"):
                codes = SPOT.findall(str(rec[key] or ""))
                if codes and key not in e:
                    e[key] = codes[0]
            for n, codes in (rec["o"] or {}).items():
                found = SPOT.findall(str(codes))
                if found and num(str(n)):
                    e.setdefault("o", {}).setdefault(int(n), found)
    return {q: e for q, e in out.items() if e}


def spots(text: str) -> list:
    """"1431:61.7,36.8;61.5,39" -> [[1431, 61.7, 36.8], [1431, 61.5, 39.0]] (a map prefix holds until the next)"""
    out, ui = [], None
    for tok in str(text or "").replace(" ", ";").split(";"):
        if ":" in tok:
            m, tok = tok.split(":", 1)
            ui = num(m)
        xy = tok.split(",")
        if ui and len(xy) == 2:
            try:
                out.append([ui, float(xy[0]), float(xy[1])])
            except ValueError:
                pass
    return out


def rares(ns) -> dict:
    """Rares.lua rareRows[npc] = name|lvLo|lvHi|lvSrc|rank|rankSrc|type|respawnLo|respawnHi|look|poolLimit|flags|spawns|
    seenSpots|seenInfo|loot|inst"""
    out = {}
    for npc, row in (ns.rareRows or {}).items():
        f = (str(row).split("|") + [""] * 17)[:17]
        if not num(str(npc)):
            continue
        seen = spots(f[13])
        loot = {}  # (the leftovers, 2026-11-19) loot players saw it drop in Forever: item -> %
        for entry in f[15].split("~"):
            e = entry.split(",")
            if len(e) >= 4 and e[3] == "s" and num(e[0]):
                try:
                    loot[int(e[0])] = float(e[2] or 0)
                except ValueError:
                    pass
        out[int(npc)] = {"name": f[0], "levels": [num(f[1]) or 0, num(f[2]) or 0], "rank": num(f[4]) or 0,
                         "respawn": [num(f[7]) or 0, num(f[8]) or 0], "spots": seen or spots(f[12]),
                         "seen": bool(seen), "loot": loot,
                         # (2026-12-10) how many of its spots hold it at once (poolLimit; 0 = not said): Data_Items'
                         # npcroam "pool", the panel map's "1 of 12 spots at a time"
                         "pool": num(f[10]) or 0}
    return out


def chains(ns) -> list:
    """SpecialQuests.lua specialQuests.chains = {{name, why, steps = {{q, ...}}}}"""
    sq = ns.specialQuests
    out = []
    for c in ((sq["chains"] if sq is not None else None) or {}).values():
        quests = [int(s["q"]) for s in (c["steps"] or {}).values() if s["q"] and num(str(s["q"]))]
        if quests:
            out.append({"name": str(c["name"] or ""), "why": str(c["why"] or ""), "start": str(c["start"] or ""),
                        "quests": quests})
    return out


def collections(ns) -> dict:
    """Collections.lua: collMounts[spell] = name|item|side|level|flags|source|why|class, collPets[spell] =
    name|item|flags|source|why, collTitles[id] = name|minLevel|flags|how"""
    out = {"mounts": {}, "pets": {}, "titles": {}}
    for key, item_i, src_i, why_i in (("collMounts", 1, 5, 6), ("collPets", 1, 3, 4)):
        for spell, row in (ns[key] or {}).items():
            f = (str(row).split("|") + [""] * 8)[:8]
            if num(str(spell)):
                out["mounts" if key == "collMounts" else "pets"][int(spell)] = [num(f[item_i]) or 0, f[src_i], f[why_i]]
    for _, row in (ns.collTitles or {}).items():
        f = (str(row).split("|") + [""] * 4)[:4]
        if f[0] and f[3]:
            out["titles"][f[0]] = f[3]
    return out


def creature_levels(ns) -> dict:
    """Gather.lua gatherData.kinds[i] = {n, p, sk, lv = {lo, hi}, npc = {...}} (skinnable creatures and more):
    {npc: [lo, hi]} (2026-11-20: levels for tameable beasts no other source has)"""
    out = {}
    for g in ((ns.gatherData or {})["kinds"] or {}).values():
        lv = g["lv"]
        if lv is None or not num(str(lv[1] or "")):
            continue
        for npc in (g["npc"] or {}).values():
            if num(str(npc)):
                out.setdefault(int(npc), [int(lv[1]), int(lv[2] or lv[1])])
    return out


def pets(ns) -> dict:
    """Pets.lua petBeasts[npc] = {n, fam, lv = {lo, hi}, rank, where = {{m, x, y, fv}}, fv}"""
    out = {}
    for npc, b in (ns.petBeasts or {}).items():
        if not num(str(npc)) or b["fam"] is None:
            continue
        lv = b["lv"]
        where = [[int(w["m"]), float(w["x"]), float(w["y"])] for w in (b["where"] or {}).values()
                 if w["m"] and w["x"] is not None and w["y"] is not None]
        out[int(npc)] = {"name": str(b["n"] or ""), "family": int(b["fam"]),
                         "levels": [int(lv[1] or 0), int(lv[2] or 0)] if lv is not None else [0, 0],
                         "rank": int(b["rank"] or 0), "spots": where, "seen": b["fv"] is True,
                         "speed": float(b["spd"]) if isinstance(b["spd"], (int, float)) else None}
    return out


def pet_families(ns) -> dict:
    """Pets.lua petFamilies[family] = {n, diet = {..}, abilities = {{n, ranks = {{id, lv}}}}}"""
    out = {}
    for fam, f in (ns.petFamilies or {}).items():
        abilities, ranks_out = [], []
        for a in (f["abilities"] or {}).values():
            ranks = a["ranks"]
            first = ranks[1] if ranks is not None else None
            if first is not None and first["id"]:
                abilities.append(int(first["id"]))
                # every rank (2026-11-20, the Hunter pets panel): [name, [[spell, pet level], ...]]
                ranks_out.append([str(a["n"] or ""), [[int(r["id"]), int(r["lv"] or 0)] for r in ranks.values()
                                                       if r is not None and r["id"]]])
        out[int(fam)] = {"name": str(f["n"] or ""), "diet": [str(d) for d in (f["diet"] or {}).values()],
                         "abilities": abilities, "ranks": ranks_out}
    return out


def read_dungeons(ns) -> dict:
    """Dungeons.lua [map] = {n, kind, size, lv "min:max:..", boss "i:encounter:name|..", loot "item:bossIndex:s|c .."}"""
    out = {}
    for key, d in (ns.dungeons or {}).items():
        if not num(str(key)):
            continue
        bosses = []
        for part in str(d["boss"] or "").split("|"):
            f = part.split(":", 2)
            if len(f) == 3 and num(f[1]):
                bosses.append([int(f[1]), f[2]])
        lv = [num(x) for x in str(d["lv"] or "").split(":")[:2]]
        seen = {}
        for part in str(d["loot"] or "").split():
            f = part.split(":")
            if len(f) == 3 and f[2] == "s" and num(f[0]) and num(f[1]) and 0 < int(f[1]) <= len(bosses):
                items = seen.setdefault(bosses[int(f[1]) - 1][0], [])
                if int(f[0]) not in items:
                    items.append(int(f[0]))
        # the entrance: base 36 of uiMap * 1e6 + x * 1e4 + y * 10 (percent; as QuestForever's spots)
        ent = str(d["ent"] or "")
        at = int(ent, 36) if re.fullmatch(r"[0-9a-z]+", ent) and len(ent) == 6 else 0
        out[int(key)] = {"entry": [at // 1000000, at // 1000 % 1000 / 10, at % 1000 / 10] if at else None,
                         "name": str(d["n"] or ""), "kind": str(d["kind"] or ""), "size": num(str(d["size"])) or 0,
                         "levels": [x for x in lv if x], "bosses": bosses, "seen": seen}
    return out


def read_dungeon_maps(ns) -> dict:
    """DungeonMaps.lua [map] = {floors = {{n, w, h, s (pixels a yard), x, y (the top left's world x, y), t = "fileID:x:y:w:h:q
    .." (the client's minimap textures in floor pixels, q = quarter turns)}}}: the floors with textures (2026-11-29,
    the Journal's map of Forever's own dungeons; Classic's have Blizzard's painted maps)"""
    out = {}
    for key, d in (ns.dungeonMaps or {}).items():
        if not num(str(key)) or not d["floors"]:
            continue
        floors = []
        for f in d["floors"].values():
            if f["t"] and f["w"] and f["h"]:
                floors.append({"name": str(f["n"] or ""), "w": f["w"], "h": f["h"], "s": f["s"], "x": f["x"], "y": f["y"],
                               "tiles": [[int(v) for v in t.split(":")] for t in str(f["t"]).split()]})
        if floors:
            out[int(key)] = floors
    return out


def encounter_of(dungeons: dict, inst, ikey, name: str):
    """The encounter id of a Loot.lua boss: the instance by id (or name), the boss by name"""
    cand = [d for m, d in dungeons.items() if m == num(str(inst["id"])) or m == num(str(ikey))
            or d["name"] == str(inst["name"] or "")]
    for d in cand:
        for enc, boss in d["bosses"]:
            if boss == name:
                return enc
    return None


def sold(ns) -> dict:
    """NPCs.lua sold[item] = {npc, price, stack, limited, npc, ...}: {item: [npcs]}"""
    out = {}
    for item, row in (ns.sold or {}).items():
        values = [row[i] for i in range(1, len(row) + 1)]
        npcs = sorted({int(values[i]) for i in range(0, len(values), 4) if isinstance(values[i], (int, float))})
        if npcs and num(str(item)):
            out[int(item)] = npcs
    return out


def item_facts(ns) -> dict:
    """Items.lua [item] = "part|part": r<faction>~<rank> (a reputation reward), d<source>~<chance x10>~<classic>~
    <sources>~<chance x100> (its likeliest drop source, by name). Only those two parts are kept."""
    out = {}
    for item, text in (ns["items"] or {}).items():
        rec = {}
        for part in str(text).split("|"):
            if part[:1] == "r" and "~" in part:
                name, rank = part[1:].rsplit("~", 1)
                if rank.isdigit():
                    rec.setdefault("rep", []).append([name, int(rank)])
            elif part[:1] == "d" and "~" in part:
                f = (part[1:].split("~") + ["0"] * 5)[:5]
                if f[0]:
                    rec["drop"] = [f[0], int(f[4] or 0) if f[4].isdigit() else 0, int(f[2] == "1"),
                                   int(f[3]) if f[3].isdigit() else 0]
        if rec and num(str(item)):
            out[int(item)] = rec
    return out


def camp(ns) -> dict:
    """Camp.lua: camp = {{prof, tier, skill, item, name, kit, reagents, fx}}"""
    out = {}
    for c in (ns.camp or {}).values():
        if c["item"]:
            out[int(c["item"])] = {"prof": str(c["prof"] or ""), "tier": int(c["tier"] or 0), "skill": int(c["skill"] or 0),
                                   "kit": int(c["kit"] or 0), "reagents": str(c["reagents"] or ""),
                                   "fx": str(c["fx"] or "")}
    return out


def favor(ns) -> dict:
    """Favor.lua: favor = {cur, rep = {A, H}, vendors[npc] = {name, side, map, x, y, profession}, offers[npc] = {item,
    price, ...}, rank[item] = rank, crates = {{item, favor, {item, count, ...}, n}}}"""
    f = ns.favor
    if f is None:
        return {}

    def pairs_of(t):
        v = [t[i] for i in range(1, len(t) + 1)]
        return list(zip(v[0::2], v[1::2]))

    out = {"currency": int(f["cur"] or 0), "rep": {k: int(v) for k, v in (f["rep"] or {}).items()},
           "vendors": {}, "offers": {}, "ranks": {int(k): int(v) for k, v in (f["rank"] or {}).items()}, "crates": []}
    for npc, v in (f["vendors"] or {}).items():
        out["vendors"][int(npc)] = [str(v[1] or ""), str(v[2] or ""), str(v[6] or "")]
    for npc, t in (f["offers"] or {}).items():
        out["offers"][int(npc)] = {int(i): int(p) for i, p in pairs_of(t)}
    for c in (f["crates"] or {}).values():
        need = ",".join(f"{int(i)}:{int(n)}" for i, n in pairs_of(c[3]))
        out["crates"].append([int(c[1]), int(c[2]), need])
    return out


def recipes(ns) -> dict:
    """Recipes.lua: {profession: {{spell, name, skill, yellow, green, grey, item, count, reagents, learned, camp tier,
    new, skill is Classic trainer data, fewest, most}}} and recipeInfo[spell] (fo = focus name, t = tools)."""
    info = ns.recipeInfo
    out = {}
    for prof, lst in (ns.recipes or {}).items():
        for r in lst.values():
            f = [r[i] for i in range(1, 16)]
            spell = num(str(f[0]))
            if not spell:
                continue
            extra = info[f[0]] if info is not None else None
            tools = extra["t"] if extra is not None else None
            out[spell] = {"prof": str(prof), "name": str(f[1]), "skill": int(f[2] or 0), "yellow": int(f[3] or 0),
                          "green": int(f[4] or 0), "grey": int(f[5] or 0), "item": int(f[6] or 0),
                          "count": int(f[7] or 1), "reagents": str(f[8] or ""), "learned": str(f[9] or ""),
                          "camp": int(f[10] or 0), "new": f[11] == 1, "classicSkill": f[12] == 1,
                          "focus": str(extra["fo"]) if extra is not None and extra["fo"] else "",
                          "tools": ([str(v) for v in tools.values()] if hasattr(tools, "values") else
                                    [x.strip() for x in str(tools).split(",") if x.strip()] if tools else []),
                          # (2026-12-11, data_implementation.md step 4) a random count: fewest and most (count is
                          # then the average); recipeInfo's trainer cost in copper (tc), its drop sources (dr: up
                          # to three creature names or a phrase, "Classic data" in ForeverDB's own words) and how
                          # many there are in all (dn)
                          "fewest": int(f[13] or 0), "most": int(f[14] or 0),
                          "cost": int(extra["tc"] or 0) if extra is not None and isinstance(extra["tc"], (int, float)) else 0,
                          "drops": str(extra["dr"] or "") if extra is not None else "",
                          "dropsAll": int(extra["dn"] or 0) if extra is not None and isinstance(extra["dn"], (int, float)) else 0}
    return out


def copy_fdb_notices(folder: pathlib.Path) -> None:
    """ForeverDB's NOTICE.txt and LICENSE.txt next to a data addon that uses its data (GPL-3.0 section 7(b))."""
    import shutil
    src = newest()
    for name, to in (("NOTICE.txt", "FDB-NOTICE.txt"), ("LICENSE.txt", "FDB-LICENSE.txt")):
        if (src / name).exists():
            shutil.copy2(src / name, folder / to)


def main() -> None:
    args = sys.argv[1:]
    folder = pathlib.Path(args[args.index("--fdb") + 1]) if "--fdb" in args else newest()
    if not (folder / "NOTICE.txt").exists():
        sys.exit(f"{folder}: no NOTICE.txt; copy it with the data (its terms travel with the data)")
    data = read(folder)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({k: ({str(i): x for i, x in v.items()} if isinstance(v, dict) else v)
                               for k, v in data.items()}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    q = data["quests"]
    print(f"ForeverDB {data['version']} ({data['build']}): {len(q):,} quests ({sum(1 for x in q.values() if x['ends']):,} "
          f"with a turn-in, {sum(1 for x in q.values() if x['objective']):,} with objectives), {len(data['vendors']):,} "
          f"vendors and trainers seen in Forever, {len(data['names']):,} names: {OUT}")


if __name__ == "__main__":
    main()
