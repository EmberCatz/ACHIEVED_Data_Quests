"""What an item is used for, computed when the data addons are built (2026-12-11, data_implementation.md 2.1, the
Database page's "Use it" section): reverse lookups, so the game never loops over 30,000 records to find them. Each
data addon gets its own index of what it knows and stays self-contained; ACHIEVED merges them.

  item_use(recipes, cooking, camp, crates, sources)  -> Data_Items' `itemuse`  {item: "reagent|tool|teaches|contents|crates|crafted"}
      reagent   craft spells (recipe, cooking, camp) that use it as a reagent
      tool      craft spells that need it as a tool (Blacksmith Hammer)
      teaches   recipe and cooking spells whose recipe item it is (a warlock's Grimoire: the `grimoire` domain, by item)
      contents  the items its container holds (itemsrc's `containers`, turned round)
      crates    Merchant's Favor crates it fills (favorcrate's `fill`)
      crafted   craft spells that make it (was ACHIEVED's Items.Crafted loop over every recipe)
  quest_item_use(quests, mech)                       -> Data_Quests' `qitemuse` {item: "needed|starts|partOf"}
      needed    quests that ask for it (`need`)
      starts    quests it starts (`startItems`)
      partOf    quest items made from it (`qitem` parts)
  loot_item_use(dungeons)                            -> Data_Loot's `lootuse` {item: "dungeons"}
      dungeons  instances whose own loot lists it (the Journal's: `dungeon` holders)

Every list is an IdSet body (achieved_build_data.pack_ids without its "1:"), as `teach`'s spells; empty trailing fields
are left off. Records come from the finished domain strings, decoded by achieved_schema's field names."""
import re

import achieved_schema as schema
from achieved_build_data import pack_ids, unpack_ids

ITEM_USE = ("reagent", "tool", "teaches", "contents", "crates", "crafted")
QUEST_ITEM_USE = ("needed", "starts", "partOf")
LOOT_ITEM_USE = ("dungeons",)
PAIR_ID = re.compile(r"(\d+):")  # "item:count,..." -> the items
ANY_ID = re.compile(r"\d+")


def fields(domain: str, rec: str) -> dict:
    names = [f.split(":")[0] for f in schema.fields(domain)]
    return dict(zip(names, str(rec).split("|") + [""] * len(names)))


def num(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def pack(use: dict, names: tuple) -> dict:
    out = {}
    for item, sets in use.items():
        parts = [pack_ids(sets[k])[2:] if sets.get(k) else "" for k in names]
        while parts and parts[-1] == "":
            parts.pop()
        if parts:
            out[item] = "|".join(parts)
    return out


def item_use(recipes: dict, cooking: dict, camp: dict, crates: dict, sources: dict) -> dict:
    use = {}

    def at(item, key):
        return use.setdefault(int(item), {}).setdefault(key, set())

    for domain, table in (("recipe", recipes), ("cooking", cooking), ("camp", camp)):
        for spell, rec in table.items():
            f = fields(domain, rec)
            for item in PAIR_ID.findall(f.get("reagents") or ""):
                at(item, "reagent").add(int(spell))
            for item in ANY_ID.findall(f.get("tools") or ""):
                at(item, "tool").add(int(spell))
            if num(f.get("item")) > 0:
                at(f["item"], "crafted").add(int(spell))
            if num(f.get("source")) > 0:
                at(f["source"], "teaches").add(int(spell))
    for crate, rec in crates.items():
        for item in PAIR_ID.findall(fields("favorcrate", rec).get("fill") or ""):
            at(item, "crates").add(int(crate))
    for item, rec in sources.items():
        body = fields("itemsrc", rec).get("containers") or ""
        for box in (unpack_ids("1:" + body) if body else ()):
            at(box, "contents").add(int(item))
    return pack(use, ITEM_USE)


def quest_item_use(quests: dict, mech: dict) -> dict:
    use = {}

    def at(item, key):
        return use.setdefault(int(item), {}).setdefault(key, set())

    for q, rec in quests.items():
        f = fields("quest", rec)
        for item in PAIR_ID.findall(f.get("need") or ""):
            at(item, "needed").add(int(q))
        for item in ANY_ID.findall(f.get("startItems") or ""):
            at(item, "starts").add(int(q))
    for made, rec in mech.items():
        for part in PAIR_ID.findall(fields("qitem", rec).get("parts") or ""):
            at(part, "partOf").add(int(made))
    return pack(use, QUEST_ITEM_USE)


def loot_item_use(dungeons: dict) -> dict:
    use = {}
    for inst, rec in dungeons.items():
        for part in (fields("dungeon", rec).get("holders") or "").split(";"):
            items = part.split("=", 1)[1] if "=" in part else ""
            for item in ANY_ID.findall(items):
                use.setdefault(int(item), {}).setdefault("dungeons", set()).add(int(inst))
    return pack(use, LOOT_ITEM_USE)
