"""Build PRODIGY_Data_Quests from CMaNGOS classic-db (GPL-3.0): every Classic quest with what the Quests page needs.

    .venv\\Scripts\\python -I prodigy_build_quests.py <ClassicDB_*.sql.gz> [out_dir] [--commit <classic-db commit>]

Source: https://github.com/cmangos/classic-db (Full_DB/ClassicDB_1_12_1_*.sql.gz). The output addon is GPL-3.0 like its
source and ships this script (tools/) and classic-db's LICENSE.md. PRODIGY's own quest dataset: the Quests page works
from it alone; QuestieDB, when installed, only adds the quests Classic doesn't have (Forever's own). Values are
Classic's and labelled so. Names are English (classic-db's locales_quest is empty); PRODIGY shows the game's own title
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
    negative id is a game object). The Bestiarium credits them for quests done before PRODIGY was installed.
  Quests nobody can start (no creature, object or item starts them) are left out: they are scripted or unused.
  indexes.forever.silent (2026-11-18): the quest ids Forever's server never answered for (/prodigy probe quests,
  data/forever_quests.json "silent", from prodigy_quests_compare.py); the Quests page leaves them out.
  qnpc[npcID] / qobject[objectID] = name: the creatures and objects that start or end a listed quest, and the
  creatures a listed quest asks you to kill, so they have names without QuestieDB.
"""
import pathlib
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import prodigy_build_loot as loot  # noqa: E402

TABLES = ("quest_template", "creature_questrelation", "creature_involvedrelation", "gameobject_questrelation",
          "gameobject_involvedrelation", "item_template", "creature_template", "gameobject_template")
FIELDS = ("name:s", "level:n", "requiredLevel:n", "zone:n", "races:n", "classes:n", "special:n", "nextQuest:n",
          "preSingle:s", "preGroup:s", "startNpcs:s", "startObjects:s", "startItems:s", "endNpcs:s", "endObjects:s",
          "objectives:s", "kills:s")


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


def build(dump: pathlib.Path, out_dir: pathlib.Path, commit: str = "unknown", forever: pathlib.Path | None = None) -> dict:
    """forever: data/forever_quests.json (the server's answers); its "silent" ids ship as forever.silent."""
    data = read_dump(dump)
    quests = quest_records(data)
    silent = []
    if forever and forever.exists():
        import json
        silent = json.loads(forever.read_text(encoding="utf-8")).get("silent") or []
    npc_names, obj_names = giver_names(data, quests)
    name = "PRODIGY_Data_Quests"
    folder = out_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.toc").write_text(
        "## Interface: 16001\n"
        "## Title: PRODIGY data: quests (Classic)\n"
        "## Notes: Every Classic quest with zone, levels, givers, prerequisites and objectives, from CMaNGOS classic-db.\n"
        "## Author: EmberCatz (data: CMaNGOS classic-db contributors)\n"
        "## LoadOnDemand: 1\n"
        "## Dependencies: PRODIGY\n"
        "## X-PRODIGY-Data: quest, qnpc, qobject\n"
        "## X-License: GPL-3.0\n"
        f"## X-Source: https://github.com/cmangos/classic-db @ {commit}\n\n"
        "Data.lua\n", encoding="utf-8")
    q = loot.lua_string
    lines = ["-- Generated by tools/prodigy_build_quests.py from CMaNGOS classic-db",
             f"-- (https://github.com/cmangos/classic-db, commit {commit}). GPL-3.0, see LICENSE.md. Don't edit; rebuild.",
             'PRODIGY:AddData("quest", {', "\tformat = 1,",
             "\tfields = { " + ", ".join(f'"{f}"' for f in FIELDS) + " },", "\trecords = {"]
    lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(quests.items())]
    lines += ["\t},"]
    if silent:
        from prodigy_build_data import pack_ids
        lines += ["\tindexes = { forever = {", f"\t\tsilent = {q(pack_ids(sorted(silent)))},", "\t} },"]
    lines += ["})"]
    for domain, names in (("qnpc", npc_names), ("qobject", obj_names)):
        lines += [f'PRODIGY:AddData("{domain}", {{', "\tformat = 1,", '\tfields = { "name:s" },', "\trecords = {"]
        lines += [f"\t\t[{k}] = {q(v)}," for k, v in sorted(names.items())]
        lines += ["\t},", "})"]
    lines.append("")
    (folder / "Data.lua").write_text("\n".join(lines), encoding="utf-8")
    tools = folder / "tools"
    tools.mkdir(exist_ok=True)
    for script in (pathlib.Path(__file__), HERE / "prodigy_build_loot.py"):
        shutil.copy2(script, tools / script.name)
    if silent:
        shutil.copy2(forever, tools / forever.name)
    return {"folder": folder, "quests": len(quests), "silent": len(silent), "npcs": len(npc_names), "objects": len(obj_names), "bytes": (folder / "Data.lua").stat().st_size}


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
    out = pathlib.Path(args[1]) if len(args) > 1 else HERE.parent
    print(build(pathlib.Path(args[0]), out, commit, forever))


if __name__ == "__main__":
    main()
