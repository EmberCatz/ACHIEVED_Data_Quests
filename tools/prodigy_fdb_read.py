"""Read ForeverDB's addon data into plain JSON (PRODIGY/PLAN.md item 2, 2026-11-18; the user's go to use it).

    .venv\\Scripts\\python -I prodigy_fdb_read.py [--fdb <folder with ForeverDB's Data/ and NOTICE.txt>]

ForeverDB (https://foreverdb.net) ships its data in its addon under GPL-3.0 with one added term (section 7(b)): keep its
notices and credit "Data from ForeverDB.net (https://foreverdb.net)" where a work lists its credits and sources. Copy
the addon's Data/, NOTICE.txt, LICENSE.txt and COPYING.txt to out/foreverdb/<version>/ (the newest is used). Its
foreverdb.net web API is a different thing with its own terms: not used. Its code is not used either: the data files
are plain Lua tables and run here in a sandbox (no libraries at all).

Writes data/fdb_forever.json: {"version", "build", "credit",
  "quests": {id: {"title", "level", "minLevel", "objective", "starts": [kind, id], "ends": [kind, id], "seen", "new"}},
  "names": {npc: name}, "vendors": {npc: [name, title, uiMap, x, y, side]} (vendors and trainers seen in Forever),
  "loot": {npc: {item: [drops, kills]}} (boss drops its players counted),
  "seenBy": {npc: [items]} (seen dropping from a boss, no chance measured)}.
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
FILES = ("Meta.lua", "QuestForever.lua", "NPCs.lua", "Loot.lua")

SANDBOX = r"""
NS = {}
function FDB_RUN(code, name)
    local f, err = loadstring(code, name)
    if not f then return false, err end
    setfenv(f, {})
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


def read(folder: pathlib.Path) -> dict:
    lua = lua51.LuaRuntime(unpack_returned_tuples=True, register_eval=False)
    lua.execute(SANDBOX)
    g = lua.globals()
    for name in FILES:
        ok, err = g.FDB_RUN((folder / "Data" / name).read_text(encoding="utf-8"), name)
        if not ok:
            sys.exit(f"{name}: {err}")
    ns = g.NS
    quests = {}
    for k, v in ns.qfQuests.items():
        # title|level|min level|objective text|starts|ends|players who saw it|1 = new in Forever|...
        f = (str(v).split("|") + [""] * 11)[:11]
        quests[int(k)] = {"title": f[0], "level": num(f[1]), "minLevel": num(f[2]), "objective": f[3],
                          "starts": ref(f[4]), "ends": ref(f[5]), "seen": num(f[6]) or 0, "new": f[7] == "1"}
    names = {int(k): str(v) for k, v in ns.qfNpcNames.items()}
    vendors = {}
    for k, v in ns.npcs.items():
        row = [v[i] for i in range(1, 8)]  # name, title, map, x, y, side, seen in Forever
        if row[6] == 1:
            vendors[int(k)] = row[:6]
    # drop counts its players measured on bosses (Loot.lua: "item:pct:src[:h[:kills[:seen]]]", src f = seen in
    # Forever, kills = looted kills it was measured over): {npc: {item: [drops, kills]}}; bosses without a creature id
    # (some of Forever's own dungeons) can't be matched and stay out
    loot, seen_by = {}, {}
    for inst in ns.lootDB.inst.values():
        for boss in (inst["bosses"] or {}).values():
            npc = boss["npc"]
            if not isinstance(npc, int):
                continue
            for entry in str(boss["loot"] or "").split(";"):
                p = entry.split(":")
                if len(p) >= 5 and p[2] == "f" and num(p[0]) and num(p[4]):
                    kills = int(p[4])
                    loot.setdefault(npc, {})[int(p[0])] = [round(float(p[1]) * kills / 100), kills]
                elif len(p) >= 3 and p[2] == "f" and num(p[0]):  # seen dropping, no chance measured
                    seen_by.setdefault(npc, set()).add(int(p[0]))
    meta = ns.meta
    return {"version": str(meta["addon"]), "build": str(meta["build"]), "credit": CREDIT,
            "quests": quests, "names": names, "vendors": vendors, "loot": loot,
            "seenBy": {n: sorted(v) for n, v in seen_by.items()}}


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
