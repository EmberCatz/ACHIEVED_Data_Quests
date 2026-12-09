"""What a quest asks for, gives and where it happens (2026-11-29, the quest panel and the card maps), for
achieved_build_quests.py. Three sources, each only for what it knows best:

- Classic's numbers from classic-db (GPL-3.0): items and objects asked for, rewards, money, reputation, type, time limit.
- What Forever changed, from ForeverDB's players (GPL-3.0 + credit, achieved_fdb_read.py): the quest's level, its
  objective text and the counts in it, a giver that moved, the full XP, and where it starts, ends and is done.
- The server's own titles (the user's probe) and AllTheThings' rewards (MIT).

Records are dicts of schema fields here (unpack / pack), so nothing depends on a field's position.
"""
import re
import sys

import achieved_schema as schema

FIELDS = [f.split(":")[0] for f in schema.fields("quest")]
MAX_SPOTS = 8  # spots kept per objective
MAX_GIVER_SPAWNS, MAX_TARGET_SPAWNS = 3, 6
# a continent's or the world's map: a spot there can't be told apart from its zone's
WIDE_MAPS = {947, 1414, 1415, 946}
SEEN_ENOUGH = 3  # players who saw it, before ForeverDB's word beats Classic's


def num(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def unpack(rec: str) -> dict:
    return dict(zip(FIELDS, rec.split("|") + [""] * len(FIELDS)))


def pack(f: dict) -> str:
    out = [str(f.get(n) or "") for n in FIELDS]
    while out and out[-1] == "":
        out.pop()
    return "|".join(out)


def clean(s) -> str:
    return " ".join(str(s or "").replace("|", "/").replace("$B", " ").replace("$b", " ").split())


# a developer's stand-in where a quest's text belongs (ForeverDB 0.90.0, quest 349: "temp text 02 - log")
PLACEHOLDER_TEXT = re.compile(r"\btemp text\b|<\s*(UNUSED|NYI|TXT|TEST|DEPRECATED|redux)\b", re.I)


def objective(d: dict) -> str:
    """ForeverDB's objective text, cleaned; "" for a placeholder."""
    text = clean(d.get("objective"))
    return "" if PLACEHOLDER_TEXT.search(text) else text


def pairs(r: dict, id_col: str, n_col: str, count: int) -> str:
    out = []
    for i in range(1, count + 1):
        item, n = num(r.get(f"{id_col}{i}")), num(r.get(f"{n_col}{i}"))
        if item > 0:
            out.append(f"{item}:{n or 1}")
    return ",".join(out)


def classic_xp(r: dict) -> int:
    """The quest's full XP in Classic, from RewMoneyMaxLevel (the money it gives at 60 is XP * 0.6)."""
    level, money = num(r.get("QuestLevel")), num(r.get("RewMoneyMaxLevel"))
    if not money or level <= 0 or level > 60:
        return 0
    return round(money / 0.6)


def classic_facts(r: dict) -> dict:
    """The new fields of a quest_template row."""
    objects = []
    for i in range(1, 5):
        go, n = num(r.get(f"ReqCreatureOrGOId{i}")), num(r.get(f"ReqCreatureOrGOCount{i}"))
        if go < 0 and n > 0:
            objects.append(f"{-go}:{n}")
    rep = [f"{num(r.get(f'RewRepFaction{i}'))}:{num(r.get(f'RewRepValue{i}'))}" for i in range(1, 6)
           if num(r.get(f"RewRepFaction{i}")) and num(r.get(f"RewRepValue{i}"))]
    skill, faction = num(r.get("RequiredSkill")), num(r.get("RequiredMinRepFaction"))
    return {
        "need": pairs(r, "ReqItemId", "ReqItemCount", 4), "objects": ",".join(objects),
        "choice": pairs(r, "RewChoiceItemId", "RewChoiceItemCount", 6), "reward": pairs(r, "RewItemId", "RewItemCount", 4),
        "money": num(r.get("RewOrReqMoney")) or "", "xp": classic_xp(r) or "", "rep": ",".join(rep),
        "spell": num(r.get("RewSpell")) or "", "type": num(r.get("Type")) or "", "time": num(r.get("LimitTime")) or "",
        "skill": f"{skill}:{num(r.get('RequiredSkillValue')) or 1}" if skill else "",
        "minRep": f"{faction}:{num(r.get('RequiredMinRepValue'))}" if faction else "",
    }


# (2026-12-09, a player: "the camping quests for all the professions are listed when I obviously can't complete them
# all") Forever's "Camping 101: <profession>" quests teach one profession's camping item ("once you have shown proficiency
# in your skill", ForeverDB's objective text). Neither ATT nor ForeverDB gives them a required skill, so the build tags
# each with its profession's skill line: Character mode then counts only the professions you learned. Whether the server
# itself asks for the skill is UNVERIFIED; the tag is about counting, not about who may take it.
PROFESSION_LINES = {"Alchemy": 171, "Blacksmithing": 164, "Cooking": 185, "Enchanting": 333, "Engineering": 202,
                    "First Aid": 129, "Fishing": 356, "Herbalism": 182, "Leatherworking": 165, "Mining": 186,
                    "Skinning": 393, "Tailoring": 197}
CAMPING = re.compile(r"^Camping 101: (.+)$")


def camping_skill(name: str) -> str:
    """"skill line:1" for a Camping 101 quest of a profession, else ""."""
    m = CAMPING.match(name or "")
    line = m and PROFESSION_LINES.get(m.group(1).strip())
    return f"{line}:1" if line else ""


def ids_of(field: str) -> list:
    return [int(x.split(":")[0]) for x in str(field or "").split(",") if x]


NUMBER = re.compile(r"(?<![\w$])(\d+)(?!\w)")


def recount(field: str, old: str, new: str) -> str:
    """"id:count,..." with the counts Forever's text names in place of Classic's: the nth number of the old text became
    the nth of the new one (only when both texts hold as many numbers)."""
    a, b = [int(x) for x in NUMBER.findall(old)], [int(x) for x in NUMBER.findall(new)]
    if not field or len(a) != len(b) or a == b:
        return field
    left = list(zip(a, b))
    out = []
    for part in field.split(","):
        key, n = part.split(":")
        hit = next((p for p in left if p[0] == int(n)), None)
        if hit:
            left.remove(hit)
            n = str(hit[1])
        out.append(f"{key}:{n}")
    return ",".join(out)


def words(s: str) -> set:
    return {w for w in re.findall(r"[a-z']+", s.lower())}


def drop_unnamed(field: str, old: str, new: str, names: dict) -> str:
    """Items Classic's text names and Forever's no longer does aren't asked for any more: only when Forever's text
    just left words out. (2026-12-09) A text with words of its own renamed or reworded the thing ("Andron's Ledger" ->
    "Astor's Ledger", "Cinder of Cynders" -> "Ash of Asharell") while the client's item, and the quest's need, stayed."""
    if words(new) - words(old):
        return field
    keep = []
    for part in (field or "").split(","):
        name = names.get(int(part.split(":")[0]), "").lower() if part else ""
        if part and not (name and name in old.lower() and name not in new.lower()):
            keep.append(part)
    return ",".join(keep)


def code_spot(code: str):
    """ForeverDB's base-36 spot -> (uiMap, x %, y %)"""
    v = int(code, 36)
    return v // 1000000, v // 1000 % 1000 / 10, v % 1000 / 10


def good_spot(code: str) -> bool:
    return bool(code) and int(code, 36) < 2 ** 32 and code_spot(code)[0] not in WIDE_MAPS


def seen_facts(rec: dict | None) -> dict:
    """at / to / spots from one quest's questSeen."""
    if not rec:
        return {}
    out = {k: rec[s] for k, s in (("at", "s"), ("to", "e")) if good_spot(rec.get(s) or "")}
    parts = []
    for n, codes in sorted((int(n), c) for n, c in (rec.get("o") or {}).items()):
        codes = [c for c in codes if good_spot(c)]
        # progress made in several zones: the zone most of them are in (a stray kill elsewhere would widen the map)
        zones = [code_spot(c)[0] for c in codes]
        main = max(set(zones), key=zones.count) if zones else None
        codes = [c for c in codes if code_spot(c)[0] == main][:MAX_SPOTS]
        if codes:
            parts.append(f"{n}={','.join(codes)}")
    if parts:
        out["spots"] = ";".join(parts)
    return out


def correct(f: dict, d: dict, title: str | None, att_level, item_names: dict, own: bool) -> bool:
    """One quest's record in place: what Forever's players and server say over Classic's. d: ForeverDB's quest, own: one
    of Forever's own quests. True when Forever changed a Classic quest."""
    changed = False
    if title and not own and title != f["name"]:
        f["name"] = clean(title)
    level = num(d.get("level"))
    if level and num(d.get("seen")) >= SEEN_ENOUGH and str(level) != f["level"]:
        if own and f["level"] and not f["requiredLevel"] and num(f["level"]) <= level:
            f["requiredLevel"] = f["level"]  # (ATT's level is the one you need, not the quest's)
        elif not own:
            changed = True
            if num(f["requiredLevel"]) > level:  # a quest made easier can't need more than its level
                f["requiredLevel"] = str(level)
        f["level"] = str(level)
    new, old = objective(d), clean(f["objectives"])
    # (ForeverDB cuts a long text: one that only begins Classic's says nothing new)
    if new and old and not own and new != old and not old.startswith(new[:-1]):
        f["need"] = drop_unnamed(recount(f["need"], old, new), old, new, item_names)
        f["kills"], f["objects"] = recount(f["kills"], old, new), recount(f["objects"], old, new)
        f["objectives"] = new
        if [x for x in re.findall(r"\w+", new.lower())] != [x for x in re.findall(r"\w+", old.lower())]:
            changed = True
    if not own and num(d.get("seen")) >= SEEN_ENOUGH:
        for key, cols in (("starts", ("startNpcs", "startObjects")), ("ends", ("endNpcs", "endObjects"))):
            r = d.get(key)
            col = {"n": cols[0], "o": cols[1]}.get(r[0]) if r else None
            # a giver players met that Classic's list lacks (a moved poster has a new object id): it joins
            if col and r[1] and r[1] not in ids_of(f[col]):
                f[col] = ",".join(str(i) for i in sorted(set(ids_of(f[col]) + [int(r[1])])))
                changed = True
    return changed


def apply(quests: dict, rows: dict, fdb: dict | None, att: dict | None, titles: dict, item_names: dict, own: set) -> dict:
    """Every record in place. rows: {quest: quest_template row}, own: ids of Forever's own quests ->
    {"changed": [ids], "xp": [ids with measured XP], "seen": [ids with a Forever spot], "fdb": [ids ForeverDB touched]}"""
    fdb, att = fdb or {}, att or {}
    changed, measured, seen_ids, touched = [], [], [], []
    fq, fseen, fxp = fdb.get("quests") or {}, fdb.get("questSeen") or {}, fdb.get("questXP") or {}
    rewards = att.get("rewards") or {}
    for qid, rec in list(quests.items()):
        f = unpack(rec)
        key = str(qid)
        if qid in rows and qid not in own:
            f.update(classic_facts(rows[qid]))
        d = fq.get(key)
        before = pack(f)
        if correct(f, d or {}, titles.get(key), None, item_names, qid in own):
            changed.append(qid)
        if fxp.get(key):
            f["xp"] = fxp[key]
            measured.append(qid)
        spots = seen_facts(fseen.get(key))
        if spots:
            f.update(spots)
            seen_ids.append(qid)
        if pack(f) != before:
            touched.append(qid)
        if not f["skill"]:
            f["skill"] = camping_skill(f["name"])
        listed = [int(i) for i in rewards.get(key) or []]
        if listed:
            known = set(ids_of(f["choice"]) + ids_of(f["reward"]))
            extra = [i for i in listed if i not in known]
            if qid in own:
                f["reward"] = ",".join(f"{i}:1" for i in listed)
            elif extra:
                f["more"] = ",".join(str(i) for i in extra)
        quests[qid] = pack(f)
    return {"changed": changed, "xp": measured, "seen": seen_ids, "fdb": touched}


def add_seen(quests: dict, fdb: dict | None, titles: dict, silent: set, areas: dict) -> list:
    """Forever's own quests only ForeverDB's players met (no ATT, no Classic): the server's title, their level, giver and
    turn-in, filed under the zone they were taken in. Returns the ids added."""
    import achieved_quests_compare as qc
    fdb = fdb or {}
    out = []
    for key, d in (fdb.get("quests") or {}).items():
        qid, title = int(key), titles.get(key)
        s = (fdb.get("questSeen") or {}).get(key) or {}
        code = next((c for c in (s.get("s"), s.get("e")) if c and good_spot(c)), None)
        if (qid in quests or qid in silent or not title or qc.PLACEHOLDER.search(title)
                or num(d.get("seen")) < SEEN_ENOUGH or not code):
            continue
        zone = areas.get(code_spot(code)[0])
        if not zone:
            continue
        f = unpack("")
        f.update(name=clean(title), level=num(d.get("level")) or "", zone=zone, objectives=objective(d))
        for k, cols in (("starts", ("startNpcs", "startObjects", "startItems")), ("ends", ("endNpcs", "endObjects", None))):
            r = d.get(k)
            col = {"n": cols[0], "o": cols[1], "i": cols[2]}.get(r[0]) if r else None
            if col:
                f[col] = r[1]
        if not (f["startNpcs"] or f["startObjects"] or f["startItems"] or f["endNpcs"]):
            continue
        if not f["startNpcs"] and not f["startObjects"] and not f["startItems"] and s.get("s") == s.get("e"):
            f["startNpcs"] = f["endNpcs"]
        quests[qid] = pack(f)
        out.append(qid)
    return out


# Where givers, turn-ins and targets stand --------------------------------------------------------------------------------
def spawn_lists(rows, wanted: dict) -> dict:
    """{id: ["map:x:y", ...]} of the `creature` / `gameobject` rows, at most wanted[id] each, spread over the spawns (the
    first few rows of a table often stand together)."""
    every = {}
    for r in rows:
        i = num(r["id"])
        if i in wanted:
            every.setdefault(i, []).append(f"{num(r['map'])}:{round(float(r['position_x']))}:{round(float(r['position_y']))}")
    out = {}
    for i, lst in every.items():
        n = min(wanted[i], len(lst))
        out[i] = list(dict.fromkeys(lst[k * len(lst) // n] for k in range(n)))
    return out


def places(npc_rows, obj_rows, quests: dict, att: dict | None, fdb: dict | None, build: str,
           item_objects: dict | None = None, more_npcs=(), more_objs=(), wiki: dict | None = None) -> tuple[dict, dict]:
    """({npc: spawns}, {object: spawns}) for every giver, turn-in and target. Classic's spawns, else where Forever's
    players or ATT place the NPC (achieved_build_items.forever_places). item_objects: {item: [objects it lies in]}.
    more_npcs / more_objs: creatures and objects the quests' items name (qitem: summoned, used on, used at).
    wiki: warcraft.wiki.gg's places, after ForeverDB's and ATT's (2026-12-09)."""
    npcs = {i: MAX_TARGET_SPAWNS for i in more_npcs}
    objs = {i: MAX_TARGET_SPAWNS for i in more_objs}
    for rec in quests.values():
        f = unpack(rec)
        for col in ("startNpcs", "endNpcs"):
            for i in ids_of(f[col]):
                npcs[i] = max(npcs.get(i, 0), MAX_GIVER_SPAWNS)
        for i in ids_of(f["kills"]):
            npcs[i] = MAX_TARGET_SPAWNS
        for col in ("startObjects", "endObjects"):
            for i in ids_of(f[col]):
                objs[i] = max(objs.get(i, 0), MAX_GIVER_SPAWNS)
        for i in ids_of(f["objects"]):
            objs[i] = MAX_TARGET_SPAWNS
        for item in ids_of(f["need"]):
            for o in (item_objects or {}).get(item, [])[:3]:
                objs[o] = MAX_TARGET_SPAWNS
    npc_at, obj_at = spawn_lists(npc_rows, npcs), spawn_lists(obj_rows, objs)
    if att or fdb or wiki:
        import achieved_build_items as items
        try:
            more = items.forever_places(att, fdb, build, wiki)
        except Exception as e:  # offline, the client's tables not cached
            print(f"No Forever places ({e})", file=sys.stderr)
            more = {}
        for i in npcs:
            if i not in npc_at and more.get(i) and more[i][1]:
                npc_at[i] = more[i][1][:MAX_GIVER_SPAWNS]
    return npc_at, obj_at


def item_objects(object_templates, loot_rows, wanted: set) -> dict:
    """{item: [objects whose chest holds it]}: gameobject_template type 3 (chest), data1 = its loot id."""
    by_loot = {}
    for r in loot_rows:
        item = num(r["item"])
        if item in wanted:
            by_loot.setdefault(num(r["entry"]), []).append(item)
    out = {}
    for r in object_templates:
        if num(r.get("type")) == 3:
            for item in by_loot.get(num(r.get("data1")), []):
                out.setdefault(item, []).append(num(r["entry"]))
    return {k: sorted(set(v)) for k, v in out.items()}
