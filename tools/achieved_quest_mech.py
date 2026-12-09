"""How a quest's items come about (2026-12-09, the user's ask: "collect 20 fragments, combine them into an amulet,
summon the boss and kill him"), for achieved_build_quests.py's `qitem` domain. Facts only, no sentences:

- parts:   what an item is made from or traded for ("item:count,...")
- summons: the creatures using the item calls up ("npc,npc")
- useAt:   the objects it has to be used at ("object,object": a spell focus, e.g. an altar)
- useOn:   the creatures it is used on ("npc,npc")

Two sources:
- Classic (CMaNGOS classic-db, GPL-3.0): an item's on-use spell (item_template spellid_N with spelltrigger_N 0) in
  spell_template. Effect 24 (create item) gives the product its parts (the spell's reagents, else the item itself);
  28/41/42/112 (summon) name the creature in EffectMiscValue; 61 (send event) runs dbscripts_on_event, whose command 10
  (temporary summon) names it in datalong. RequiresSpellFocus -> gameobject_template type 8 whose data0 is that focus
  = useAt; item_required_target = useOn. Only items a quest touches: quest items (class 12), items quests ask for or
  hand out, and the parts of what they make.
- Forever (AllTheThings, MIT; achieved_att_read.py's "summons" and "parts"): a creature that costs items outside a
  vendor is summoned with them; an item that costs only items outside a vendor is made from them.

The item's own "Use:" line (the client's spell description) the addon reads from the game at runtime.
"""
import re
import sys

import achieved_quest_facts as facts

# a developers' stand-in: never shown as a part or a place
TEST_NAME = re.compile(r"^(debug|test)\b|\[ph\]|\bunused\b|\bdeprecated\b|\bnyi\b", re.I)

SUMMON_EFFECTS = {28, 41, 42, 112}
CREATE_ITEM, SEND_EVENT = 24, 61
SCRIPT_SUMMON = 10  # dbscripts command: temporary summon creature (datalong = entry)
FOCUS_TYPE = 8  # gameobject type: spell focus (data0 = the focus id)
MAX_AT = 6  # objects kept per item (the panel lists them; the map shows their spawns)


def num(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def relevant_items(templates, quests: dict) -> set:
    """Quest items and every item a quest asks for, starts from or hands out at the start."""
    out = {num(r["entry"]) for r in templates if num(r.get("class")) == 12}
    for rec in quests.values():
        f = facts.unpack(rec)
        out |= set(facts.ids_of(f["need"])) | set(facts.ids_of(f["startItems"]))
    return out


def classic(rows, quests: dict) -> dict:
    """{item: {"parts": {item: n}, "summons": set, "useAt": set, "useOn": set}} from classic-db.
    rows(table) yields the dump's rows as dicts."""
    templates = list(rows("item_template"))
    spells = {num(r["Id"]): r for r in rows("spell_template")}
    events = {}
    for r in rows("dbscripts_on_event"):
        if num(r["command"]) == SCRIPT_SUMMON and num(r["datalong"]):
            events.setdefault(num(r["id"]), set()).add(num(r["datalong"]))
    focus = {}
    for r in rows("gameobject_template"):
        if num(r.get("type")) == FOCUS_TYPE and num(r.get("data0")):
            focus.setdefault(num(r["data0"]), []).append(num(r["entry"]))
    targets = {}
    for r in rows("item_required_target"):
        targets.setdefault(num(r["entry"]), set()).add(num(r["targetEntry"]))
    wanted = relevant_items(templates, quests) | set(targets)
    out = {}

    def rec(item):
        return out.setdefault(item, {"parts": {}, "summons": set(), "useAt": set(), "useOn": set()})

    test = {num(r["entry"]) for r in templates if TEST_NAME.search(str(r.get("name") or ""))}
    for r in templates:
        item = num(r["entry"])
        if item in test:
            continue
        for k in range(1, 6):
            sid = num(r.get(f"spellid_{k}"))
            if not sid or num(r.get(f"spelltrigger_{k}")) != 0 or sid not in spells:
                continue
            s = spells[sid]
            for e in range(1, 4):
                eff = num(s.get(f"Effect{e}"))
                if eff == CREATE_ITEM:
                    product = num(s.get(f"EffectItemType{e}"))
                    if product and product != item and (product in wanted or item in wanted):
                        parts = {num(s[f"Reagent{i}"]): max(1, num(s[f"ReagentCount{i}"])) for i in range(1, 9)
                                 if num(s.get(f"Reagent{i}")) > 0 and num(s[f"Reagent{i}"]) not in test}
                        rec(product)["parts"].update(parts or {item: 1})
                elif eff in SUMMON_EFFECTS and item in wanted and num(s.get(f"EffectMiscValue{e}")) > 0:
                    rec(item)["summons"].add(num(s[f"EffectMiscValue{e}"]))
                elif eff == SEND_EVENT and item in wanted:
                    rec(item)["summons"].update(events.get(num(s.get(f"EffectMiscValue{e}")), ()))
            spot = num(s.get("RequiresSpellFocus"))
            if spot and item in wanted and focus.get(spot):
                rec(item)["useAt"].update(focus[spot])
        if item in targets:
            rec(item)["useOn"] |= targets[item]
    return {k: v for k, v in out.items() if v["parts"] or v["summons"] or v["useAt"] or v["useOn"]}


def add_att(mech: dict, att: dict | None) -> int:
    """Forever's facts from att_forever.json into mech; Classic's facts win where both know an item. Returns how many
    items ATT added to."""
    if not att:
        return 0
    touched = set()
    for npc, items in (att.get("summons") or {}).items():
        for item in items:
            r = mech.setdefault(int(item), {"parts": {}, "summons": set(), "useAt": set(), "useOn": set()})
            r["summons"].add(int(npc))
            touched.add(int(item))
    for item, parts in (att.get("parts") or {}).items():
        r = mech.setdefault(int(item), {"parts": {}, "summons": set(), "useAt": set(), "useOn": set()})
        if not r["parts"]:
            r["parts"] = {int(p): int(n) for p, n in parts}
            touched.add(int(item))
    return len(touched)


def focus_name(name: str) -> str:
    """A spell focus object's name without the developers' words ("Kormok Brazier Spell Focus" -> "Kormok Brazier",
    "Circle Loc (spell focus)" -> "Circle")."""
    name = re.sub(r"\s*\(?\bspell\s*focus\b\)?", "", name, flags=re.I)
    name = re.sub(r"\s*\((DND|DNT)\)", "", name, flags=re.I)  # (do not display / do not translate)
    name = re.sub(r"^TEMP\s+", "", name)  # ("TEMP Shrine of Remulos")
    name = re.sub(r"\s+\d+\s*yd$", "", name)  # ("Brazier of Invocation 20 yd": its reach)
    name = re.sub(r"\s+\b(Loc|Focus)\b$", "", name.strip())
    return name.strip(" :-")


def limit_at(mech: dict, obj_rows, names: dict) -> None:
    """The objects an item is used at: no test objects, one per name (those with spawns first), MAX_AT at most.
    names: {object: name}."""
    spawned = {num(r["id"]) for r in obj_rows}
    for r in mech.values():
        kept, seen = [], set()
        for o in sorted(r["useAt"], key=lambda o: (o not in spawned, o)):
            n = focus_name(names.get(o, "")).lower()
            if not n or TEST_NAME.search(n) or n in seen:
                continue
            seen.add(n)
            kept.append(o)
        r["useAt"] = set(kept[:MAX_AT])


def record(r: dict) -> str:
    """parts | summons | useAt | useOn, trailing empty fields left off."""
    out = [",".join(f"{p}:{n}" for p, n in sorted(r["parts"].items())), ",".join(map(str, sorted(r["summons"]))),
           ",".join(map(str, sorted(r["useAt"]))), ",".join(map(str, sorted(r["useOn"])))]
    while out and out[-1] == "":
        out.pop()
    return "|".join(out)


def people(mech: dict) -> tuple[set, set]:
    """(creatures, objects) the records name: qnpc and qobject need their names and places."""
    npcs, objs = set(), set()
    for r in mech.values():
        npcs |= r["summons"] | r["useOn"]
        objs |= r["useAt"]
    return npcs, objs


if __name__ == "__main__":
    sys.exit("Used by achieved_build_quests.py")
