"""Breadcrumb quests and quests tied to another one (2026-12-14, the user's ask: a missed breadcrumb reads "Skipped" and
never stands in the way of 100 %, unless it gives something nothing else does or a later quest needs it).

Sources, joined (they agree on all 113 quests both mark, 2026-12-14):
  classic-db  quest_template.BreadcrumbForQuestId: the quest it leads to. CMaNGOS's rule: it can't be taken once that
              quest can't be (Player::SatisfyQuestBreadcrumbQuest). PrevQuestId below 0: the quest you must be on.
  ATT         `isBreadcrumb` on the quest; it leads to every quest that names it as its source (sourceQuests).

Written into the `quest` domain's last fields:
  crumb   the quests it leads to, "id,id"
  keep    why this one isn't just any breadcrumb, "i3087,q420": i<item> / s<spell> only it gives, q<quest> a quest whose
          prerequisite (classic-db) it is. ATT calls some of those breadcrumbs all the same: the addon then says so and
          warns, and once that quest is done without it, it wasn't needed
  during  the quest that must be in your log to take this one
choices() (2026-12-14, the user's go: a quest you closed by picking another one stops counting too) writes
  closedBy  the quests that close this one: classic-db's positive ExclusiveGroup, you can do one of the group
            (Player::SatisfyQuestExclusiveGroup: one in your log closes the others already). One you hand in again and
            again closes another only under the same name (Water Sapta doesn't close Call of Water)
  unique    1: it, or a quest that only opens behind it, gives an item or teaches a spell the other picks don't. A
            character can never have both, so it doesn't count there; on the account another character can
and returns them with the quests that only open behind them (the forever.choices index).
A breadcrumb is never a prerequisite: it leaves the preGroup / preSingle of Forever's own quests (ATT lists it there).
"""
import achieved_quest_facts as facts

QUEST_ITEM = 12  # item_template.class
LEARN_SPELL = 36  # the spell effect that teaches one
LOOT = ("creature_loot_template", "gameobject_loot_template", "item_loot_template", "reference_loot_template",
        "fishing_loot_template", "skinning_loot_template", "pickpocketing_loot_template")
TABLES = ("npc_vendor", "npc_vendor_template") + LOOT  # read for `keep`: where else an item comes from


def num(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def crumbs(template: dict, att: dict | None, quests) -> dict:
    """{breadcrumb: {the quests it leads to}}, only quests we list"""
    out = {}
    for q, r in template.items():
        to = num(r.get("BreadcrumbForQuestId"))
        if to and q in quests and to in quests:
            out.setdefault(q, set()).add(to)
    aq = (att or {}).get("quests") or {}
    marked = {int(q) for q, r in aq.items() if r.get("crumb") and int(q) in quests}
    for key, r in aq.items():
        if int(key) in quests and r.get("cat") != "hidden":
            for p in r.get("pre") or []:
                if p in marked and p != int(key):
                    out.setdefault(p, set()).add(int(key))
    return out


def during(template: dict, quests) -> dict:
    """{quest: the quest that must be in your log to take it}"""
    return {q: -num(r.get("PrevQuestId")) for q, r in template.items()
            if num(r.get("PrevQuestId")) < 0 and q in quests and -num(r.get("PrevQuestId")) in quests}


def reward_items(rec: dict) -> set:
    return {i for k in ("choice", "reward", "more") for i in facts.ids_of(rec[k])}


def elsewhere(items: set, quest: int, quests: dict, att: dict | None, rows) -> set:
    """The ones of `items` something other than this quest gives: another quest, a vendor, loot (classic-db, ATT)."""
    out = set()
    for q, text in quests.items():
        if q != quest:
            out |= items & reward_items(facts.unpack(text))
    for kind in ("vendors", "drops"):
        for lst in ((att or {}).get(kind) or {}).values():
            out |= items & set(lst)
    for table in TABLES:
        for r in rows(table):
            if num(r.get("item")) in items:
                out.add(num(r["item"]))
    return out


def teaches(spell: int, spells: dict) -> bool:
    r = spells.get(spell) or {}
    return any(num(r.get(f"Effect{i}")) == LEARN_SPELL for i in (1, 2, 3))


def choices(quests: dict, template: dict, att: dict | None, rows) -> list:
    """Writes closedBy and unique (see the module doc) -> the choices and every quest that only opens behind them."""
    recs = {q: facts.unpack(t) for q, t in quests.items()}
    groups = {}
    for q, r in template.items():
        if num(r.get("ExclusiveGroup")) > 0 and q in recs:
            groups.setdefault(num(r["ExclusiveGroup"]), []).append(q)
    closed = {}
    for members in groups.values():
        for q in members:
            by = [o for o in members if o != q and (num(recs[o]["special"]) % 2 == 0 or recs[o]["name"] == recs[q]["name"])]
            if by:
                closed[q] = sorted(by)
    needs = {q: (facts.ids_of(r["preGroup"]), facts.ids_of(r["preSingle"])) for q, r in recs.items()}
    behind, opened = set(closed), {}  # opened: quest -> the ones it can't be reached without
    grew = True
    while grew:
        grew = False
        for q, (group, single) in needs.items():
            gate = [p for p in group if p in behind] or (single if single and all(p in behind for p in single) else [])
            if q not in behind and gate:
                behind.add(q)
                opened[q] = gate
                grew = True
    wanted = {num(recs[q]["spell"]) for q in behind} - {0}
    spells = {num(r["Id"]): r for r in rows("spell_template") if num(r.get("Id")) in wanted} if wanted else {}
    quest_item = {num(r["entry"]) for r in rows("item_template") if num(r.get("class")) == QUEST_ITEM}
    unique = set()
    for q in behind:
        items, spell = reward_items(recs[q]) - quest_item, num(recs[q]["spell"])
        others = closed.get(q) or []
        if (items and items - elsewhere(items, q, quests, att, rows)
                or teaches(spell, spells) and any(num(recs[o]["spell"]) != spell for o in others)):
            unique.add(q)
    todo = list(unique)
    while todo:  # (the way there counts with it)
        gate = opened.get(todo.pop()) or []
        for p in gate:
            # (several ways in, Little Pamela or Sister Pamela: none of them is the only one)
            if p in behind and p not in unique and (len(gate) == 1 or p not in closed):
                unique.add(p)
                todo.append(p)
    for q in behind:
        recs[q]["closedBy"] = ",".join(str(i) for i in closed.get(q) or [])
        recs[q]["unique"] = "1" if q in unique else ""
        quests[q] = facts.pack(recs[q])
    return sorted(behind)


def apply(quests: dict, template: dict, att: dict | None, rows) -> dict:
    """Writes crumb, keep and during into the records. rows(table) -> the table's rows as dicts. Returns
    {"crumbs": [...], "during": [...], "keep": {quest: text}}."""
    leads, tied = crumbs(template, att, quests), during(template, quests)
    recs = {q: facts.unpack(t) for q, t in quests.items()}
    for q, to in leads.items():  # ATT's sourceQuests hold the breadcrumb too: it isn't needed
        for t in to:
            if t not in template:
                for key in ("preGroup", "preSingle"):
                    have = facts.ids_of(recs[t][key])
                    if q in have:
                        recs[t][key] = ",".join(str(i) for i in have if i != q)
    needs = {}
    for q, r in recs.items():
        group, single = facts.ids_of(r["preGroup"]), facts.ids_of(r["preSingle"])
        for p in group + (single if len(single) == 1 else []):
            needs.setdefault(p, set()).add(q)
    # (a quest item is no reward: a page, a vial or a key some quest takes back; what a quest tied to another one gives
    # is for that one)
    asked = {i for r in recs.values() for i in facts.ids_of(r["need"])}
    asked |= {num(r["entry"]) for r in rows("item_template") if num(r.get("class")) == QUEST_ITEM}
    gives = {q: reward_items(recs[q]) - asked if q in leads else set() for q in set(leads) | set(tied)}
    wanted = {num(recs[q]["spell"]) for q in gives} - {0}
    spells = {num(r["Id"]): r for r in rows("spell_template") if num(r.get("Id")) in wanted} if wanted else {}
    keep = {}
    for q, items in gives.items():
        why = []
        if items:
            why += [f"i{i}" for i in sorted(items - elsewhere(items, q, quests, att, rows))]
        if teaches(num(recs[q]["spell"]), spells):
            why.append(f"s{num(recs[q]['spell'])}")
        if q in leads:
            why += [f"q{i}" for i in sorted(needs.get(q) or ())]
        if why:
            keep[q] = ",".join(why)
    for q in gives:
        recs[q]["crumb"] = ",".join(str(i) for i in sorted(leads.get(q) or ()))
        recs[q]["keep"] = keep.get(q, "")
        recs[q]["during"] = str(tied.get(q) or "")
    for q in set(gives) | {t for to in leads.values() for t in to}:
        quests[q] = facts.pack(recs[q])
    return {"crumbs": sorted(leads), "during": sorted(tied), "keep": keep}
