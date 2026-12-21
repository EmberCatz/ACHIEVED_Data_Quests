"""What a creature, a game object and a quest connect to, computed when the data addons are built (2026-12-12,
data_implementation.md 2.9: the Database's creature, object and quest pages). Reverse lookups like
achieved_item_use.py's, so the game never loops over every quest or item to find them; each data addon keeps its own.

  npc_use(sources, killrep, trains)  -> Data_Items' `npcuse` {creature: "sells|pickpocket|rep|trains"}
      sells       items it sells (itemsrc's `vendors`, turned round; ATT's and ForeverDB's vendors included)
      pickpocket  items a rogue can pick from its pockets (itemsrc's `pickpocket`, turned round)
      rep         reputation for killing it: "faction:value:max[:side],..." (kill_reputation)
      trains      the class it trains (class_trainers), else empty
  object_use(object_items)           -> Data_Items' `objuse` {object: "items|itemN"}
      items       what it holds, "gap=chance" (thousandths of a percent, as itemsrc's drops), the OBJECT_TOP best
      itemN       how many items in all when more than OBJECT_TOP
  quest_npc_use(quests)              -> Data_Quests' `qnpcuse` {creature: "starts|ends|kills"}
  quest_object_use(quests)           -> Data_Quests' `qobjuse` {object: "starts|ends|objects"}
      starts / ends  quests it gives / takes (`startNpcs` / `endNpcs`, `startObjects` / `endObjects`)
      kills / objects  quests that ask you to kill it / use it (`kills`, `objects`)
  exclusive(rows)                    -> {quest: (exclusive, together)}: Data_Quests' quest fields `exclusive` and
      `together` (classic-db quest_template.ExclusiveGroup: a positive group = doing one closes the others; a negative
      one = all of them are needed before the group's next quest)

Lists are IdSet bodies (achieved_build_data.pack_ids without its "1:"); empty trailing fields are left off."""
import achieved_schema as schema
from achieved_build_data import pack_ids
from achieved_build_loot import pack_values, thousandths
from achieved_item_use import fields, num

OBJECT_TOP = 20
# classic-db creature_onkill_reputation's MaxStanding: the rank up to which a kill still counts (0 Hated .. 7 Exalted)


def ids(body: str) -> list:
    from achieved_build_data import unpack_ids
    return unpack_ids("1:" + body) if body else []


def packed(sets: dict, names: tuple, extra: dict | None = None) -> dict:
    out = {}
    for key in set(sets) | set(extra or {}):
        parts = [pack_ids(sets.get(key, {}).get(n) or ())[2:] if sets.get(key, {}).get(n) else "" for n in names]
        parts += [str(x) for x in (extra or {}).get(key, ())]
        while parts and parts[-1] == "":
            parts.pop()
        if parts:
            out[key] = "|".join(parts)
    return out


def kill_reputation(data) -> dict:
    """{creature: "faction:value:max[:side],..."} from classic-db's creature_onkill_reputation. A side (A, H) when the
    row is TeamDependent: the first faction counts for Alliance killers, the second for Horde ones."""
    cols, rows = data.get("creature_onkill_reputation") or ([], [])
    out = {}
    for r in rows:
        f = dict(zip(cols, r))
        team = num(f.get("TeamDependent"))
        parts = []
        for i, side in ((1, "A"), (2, "H")):
            faction, value = num(f.get(f"RewOnKillRepFaction{i}")), num(f.get(f"RewOnKillRepValue{i}"))
            if faction and value:
                parts.append(f"{faction}:{value}:{num(f.get(f'MaxStanding{i}'))}" + (f":{side}" if team else ""))
        if parts:
            out[num(f["creature_id"])] = ",".join(parts)
    return out


def fdb_class_trainers(data, fdb: dict | None) -> dict:
    """{class id: {creature}}: ForeverDB's classTrainers, minus the Classic creatures classic-db says aren't trainers of
    that class (2026-12-21: its druid list had grown to 76, 55 of them Classic innkeepers, vendors, auctioneers and pet
    trainers, which reached the data as druid trainers; its warlock list had Strahad Farsan). A creature classic-db
    doesn't hold is Forever's own and stays: nothing here can check it."""
    cols, rows = (data or {}).get("creature_template") or ([], [])
    classic = {}
    for r in rows:
        f = dict(zip(cols, r))
        classic[num(f["Entry"])] = (num(f.get("TrainerType")), num(f.get("TrainerClass")))
    out = {}
    for cls, npcs in ((fdb or {}).get("classTrainers") or {}).items():
        keep = out.setdefault(int(cls), set())
        for npc in npcs:
            known = classic.get(int(npc))
            if known is None or known == (0, int(cls)):
                keep.add(int(npc))
    return out


def class_trainers(data, fdb: dict | None) -> dict:
    """{creature: class id}: classic-db's class trainers (creature_template TrainerType 0 with a TrainerClass and a
    trainer list), then ForeverDB's classTrainers (Forever's own, which classic-db lacks; fdb_class_trainers)."""
    cols, rows = data["creature_template"]
    out = {}
    ncols, nrows = data.get("npc_trainer") or ([], [])
    have = {num(r[ncols.index("entry")]) for r in nrows} if ncols else set()
    for r in rows:
        f = dict(zip(cols, r))
        cls = num(f.get("TrainerClass"))
        listed = num(f["Entry"]) in have or num(f.get("TrainerTemplateId"))
        if num(f.get("TrainerType")) == 0 and cls and listed:
            out[num(f["Entry"])] = cls
    for cls, npcs in fdb_class_trainers(data, fdb).items():
        for npc in sorted(npcs):
            out.setdefault(npc, cls)
    return out


def npc_use(sources: dict, killrep: dict, trains: dict) -> dict:
    sets = {}
    for item, rec in sources.items():
        f = fields("itemsrc", rec)
        for key in ("vendors", "pickpocket"):
            for npc in ids(f.get(key) or ""):
                sets.setdefault(npc, {}).setdefault("sells" if key == "vendors" else "pickpocket", set()).add(int(item))
    extra = {}
    for npc in set(killrep) | set(trains):
        extra[npc] = (killrep.get(npc, ""), trains.get(npc, ""))
    out = {}
    for npc in set(sets) | set(extra):
        s = sets.get(npc, {})
        parts = [pack_ids(s["sells"])[2:] if s.get("sells") else "", pack_ids(s["pickpocket"])[2:] if s.get("pickpocket") else ""]
        parts += [str(x) for x in extra.get(npc, ("", ""))]
        while parts and parts[-1] == "":
            parts.pop()
        if parts:
            out[npc] = "|".join(parts)
    return out


def object_use(object_items: dict) -> dict:
    """object_items: {object: {item: chance (a fraction)}} (achieved_build_items.OBJECT_ITEMS, before itemsrc keeps
    only each item's top objects)."""
    out = {}
    for obj, items in object_items.items():
        best = sorted(items.items(), key=lambda kv: (-kv[1], kv[0]))[:OBJECT_TOP]
        rec = pack_values({i: thousandths(c * 100) for i, c in best})
        if len(items) > OBJECT_TOP:
            rec += f"|{len(items)}"
        if rec:
            out[obj] = rec
    return out


def quest_npc_use(quests: dict) -> tuple[dict, dict]:
    npcs, objs = {}, {}

    def at(into, key, name, q):
        into.setdefault(int(key), {}).setdefault(name, set()).add(int(q))

    for q, rec in quests.items():
        f = fields("quest", rec)
        for col, into, name in (("startNpcs", npcs, "starts"), ("endNpcs", npcs, "ends"), ("kills", npcs, "kills"),
                                ("startObjects", objs, "starts"), ("endObjects", objs, "ends"),
                                ("objects", objs, "objects")):
            for part in str(f.get(col) or "").split(","):
                head = part.split(":")[0]
                if head.isdigit() and int(head) > 0:
                    at(into, head, name, q)
    return packed(npcs, ("starts", "ends", "kills")), packed(objs, ("starts", "ends", "objects"))


def exclusive(data, quests: dict) -> dict:
    """{quest: (exclusive body, together body)} for quests we have, from classic-db's ExclusiveGroup."""
    cols, rows = data["quest_template"]
    ci, gi = cols.index("entry"), cols.index("ExclusiveGroup")
    groups = {}
    for r in rows:
        g = num(r[gi])
        if g and num(r[ci]) in quests:
            groups.setdefault(g, set()).add(num(r[ci]))
    out = {}
    for g, members in groups.items():
        if len(members) < 2:
            continue
        for q in members:
            body = pack_ids(members - {q})[2:]
            out[q] = (body, "") if g > 0 else ("", body)
    return out


def check() -> None:  # the schema names every field these write
    for d, names in (("npcuse", ("sells", "pickpocket", "rep", "trains")), ("objuse", ("items", "itemN")),
                     ("qnpcuse", ("starts", "ends", "kills")), ("qobjuse", ("starts", "ends", "objects"))):
        assert [f.split(":")[0] for f in schema.fields(d)] == list(names), d


def creature_names(data, npcpos: dict, forever: dict | None, not_real=None) -> dict:
    """{creature: name} for every creature `npcpos` doesn't name (Data_Items' `cname`): classic-db's creature_template,
    then the client's creature cache (data/forever_creatures.json: Forever's creatures met in game). not_real: a
    pattern of developers' test and retired names to leave out (achieved_build_items.NOT_REAL)."""
    have = {int(k) for k, rec in npcpos.items() if fields("npcpos", rec).get("name")}
    cols, rows = data["creature_template"]
    ei, ni = cols.index("Entry"), cols.index("Name")
    out = {}
    for r in rows:
        e, n = num(r[ei]), str(r[ni] or "").strip()
        if e not in have and n and not (not_real and not_real.search(n)):
            out[e] = n.replace("|", "/")
    for k, v in ((forever or {}).get("creatures") or {}).items():
        name = v[0] if isinstance(v, list) and v else ""
        if int(k) not in have and int(k) not in out and name and not (not_real and not_real.search(str(name))):
            out[int(k)] = str(name).replace("|", "/")
    return out


def faction_kills(killrep: dict) -> dict:
    """{faction: creatures IdSet body} (Data_Items' `repkill`): which kills give a faction reputation, for its line in
    Progress (2026-12-12, 2.9). From kill_reputation's records."""
    out = {}
    for npc, rec in killrep.items():
        for part in rec.split(","):
            faction = int(part.split(":")[0])
            out.setdefault(faction, set()).add(int(npc))
    return {f: pack_ids(npcs)[2:] for f, npcs in out.items()}
