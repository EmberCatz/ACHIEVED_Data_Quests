"""Build PRODIGY_Data_Loot from CMaNGOS classic-db (GPL-3.0): creature, skinning and reference loot tables with chances.

    .venv\\Scripts\\python -I prodigy_build_loot.py <ClassicDB_*.sql.gz> [out_dir] [--commit <classic-db commit>]

Source: https://github.com/cmangos/classic-db (Full_DB/ClassicDB_1_12_1_*.sql.gz). The output addon is GPL-3.0 like its
source and ships this script (tools/) and classic-db's LICENSE.md. Its values are Classic's; Forever may differ, and
PRODIGY labels them "Classic data".

CMaNGOS loot rules, resolved here (one row = entry, item, ChanceOrQuestChance, groupid, mincountOrRef, maxcount):
- groupid 0: the item rolls on its own with its chance.
- groupid > 0: one item per group. Items with a chance keep it; items with chance 0 share what's left equally.
- ChanceOrQuestChance < 0: a quest drop (only while you have the quest); the chance is its absolute value.
- mincountOrRef < 0: a reference: with this row's chance, roll reference_loot_template entry -mincountOrRef,
  maxcount times. References are kept as references (shared world-drop lists would repeat on thousands of creatures)
  and expanded by PRODIGY when a creature's drops are shown.
- creature_loot_template entry 0 is player insignia loot: skipped.

Output (two data domains in one Data.lua, format 1, fields joined by "|"):
  loot[creatureID]  = drops | quest | refs | refRolls | skin | skinRefs
  lootref[refID]    = drops | quest | refs | refRolls
  drops/quest/skin: "gap=chance" tokens, item ids ascending as base-36 gaps, chance in thousandths of a percent (base 36,
  at least 1). refs/skinRefs: the same for reference ids. refRolls: "gap=n" for references rolled n > 1 times.
"""
import gzip
import pathlib
import re
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
TABLES = ("creature_template", "creature_loot_template", "skinning_loot_template", "reference_loot_template")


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


def read_dump(path: pathlib.Path) -> dict:
    """Columns and rows of the tables we need: {table: (columns, rows)}."""
    columns, rows = {t: [] for t in TABLES}, {t: [] for t in TABLES}
    current = None
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r"CREATE TABLE `(\w+)`", line)
            if m:
                current = m.group(1) if m.group(1) in TABLES else None
                continue
            if current and line.startswith("  `"):
                columns[current].append(line.split("`")[1])
                continue
            m = re.match(r"INSERT INTO `(\w+)` VALUES ", line)
            if m and m.group(1) in TABLES:
                rows[m.group(1)].extend(parse_values(line[m.end():]))
    return {t: (columns[t], rows[t]) for t in TABLES}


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
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def build(dump: pathlib.Path, out_dir: pathlib.Path, commit: str = "unknown") -> dict:
    data = read_dump(dump)
    loot = resolve(r for r in numeric_rows(data["creature_loot_template"]) if r[0] != 0)
    skin = resolve(numeric_rows(data["skinning_loot_template"]))
    refs = resolve(numeric_rows(data["reference_loot_template"]))
    cols, rows = data["creature_template"]
    ci = {c: cols.index(c) for c in ("Entry", "LootId", "SkinningLootId")}
    creatures = {}
    for r in rows:
        entry, loot_id, skin_id = int(r[ci["Entry"]]), int(r[ci["LootId"]]), int(r[ci["SkinningLootId"]])
        lt = loot.get(loot_id) if loot_id else None
        st = skin.get(skin_id) if skin_id else None
        if not (lt or st):
            continue
        empty = {"drops": {}, "quest": {}, "refs": {}, "rolls": {}}
        d, s = encode(lt or empty), encode(st or empty)
        fields = d + [s[0], s[2]]  # drops, quest, refs, refRolls, skin, skinRefs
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

    name = "PRODIGY_Data_Loot"
    folder = out_dir / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.toc").write_text(
        "## Interface: 16001\n"
        "## Title: PRODIGY data: loot tables (Classic)\n"
        "## Notes: Creature, skinning and shared loot tables with drop chances from CMaNGOS classic-db (Classic values).\n"
        "## Author: EmberCatz (data: CMaNGOS classic-db contributors)\n"
        "## LoadOnDemand: 1\n"
        "## Dependencies: PRODIGY\n"
        "## X-PRODIGY-Data: loot, lootref\n"
        "## X-License: GPL-3.0\n"
        f"## X-Source: https://github.com/cmangos/classic-db @ {commit}\n\n"
        "Data.lua\n", encoding="utf-8")
    lines = ["-- Generated by tools/prodigy_build_loot.py from CMaNGOS classic-db",
             f"-- (https://github.com/cmangos/classic-db, commit {commit}). GPL-3.0, see LICENSE.md. Don't edit; rebuild.",
             'PRODIGY:AddData("loot", {', "\tformat = 1,",
             '\tfields = { "drops:s", "quest:s", "refs:s", "refRolls:s", "skin:s", "skinRefs:s" },', "\trecords = {"]
    lines += [f"\t\t[{k}] = {lua_string(v)}," for k, v in sorted(creatures.items())]
    lines += ["\t},", "})", 'PRODIGY:AddData("lootref", {', "\tformat = 1,",
              '\tfields = { "drops:s", "quest:s", "refs:s", "refRolls:s" },', "\trecords = {"]
    lines += [f"\t\t[{k}] = {lua_string(v)}," for k, v in sorted(references.items())]
    lines += ["\t},", "})", ""]
    (folder / "Data.lua").write_text("\n".join(lines), encoding="utf-8")
    tools = folder / "tools"
    tools.mkdir(exist_ok=True)
    shutil.copy2(__file__, tools / pathlib.Path(__file__).name)
    return {"folder": folder, "creatures": len(creatures), "references": len(references),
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
    out = pathlib.Path(args[1]) if len(args) > 1 else HERE.parent
    print(build(pathlib.Path(args[0]), out, commit))


if __name__ == "__main__":
    main()
