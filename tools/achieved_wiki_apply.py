"""warcraft.wiki.gg's facts in the data builds (2026-12-09, the user's call; achieved_wiki_read.py fetches,
achieved_wiki_parse.py reads them into data/wiki_forever.json). CC BY-SA 4.0: a data addon that takes anything from
here ships WIKI-NOTICE.txt and credits "warcraft.wiki.gg contributors" (notice()).

The wiki is the last source: it only fills what classic-db, AllTheThings and ForeverDB leave empty, never overrides them.
Links to pages without a Forever page (Classic NPCs and items, e.g. Onu) are matched to our own names, unique names only.
"""
import json
import pathlib
import re
import shutil

import achieved_quest_facts as qf

HERE = pathlib.Path(__file__).resolve().parent
FILE = HERE / "data" / "wiki_forever.json"
CREDIT = "warcraft.wiki.gg contributors (https://warcraft.wiki.gg)"
NOTICE = """Data from warcraft.wiki.gg

Some facts in this data addon (ids, levels, places, who gives and takes back a quest, what a creature drops or sells,
which item starts a quest) come from the Forever pages of warcraft.wiki.gg, written by its contributors:
https://warcraft.wiki.gg (Category:Forever). No text of the wiki is included.

Their text is licensed under the Creative Commons Attribution-ShareAlike 4.0 International licence (CC BY-SA 4.0):
https://creativecommons.org/licenses/by-sa/4.0/

Changes: the pages' infoboxes, lists and links were read into plain facts by tools/achieved_wiki_parse.py and merged
with the other sources by tools/achieved_wiki_apply.py, where those sources had no value. Creative Commons named the
GNU GPL version 3 a BY-SA-compatible licence (2015-10-08); this adaptation is licensed under GPL-3.0 like the rest of
this data addon (LICENSE.md).
"""


def load(path: pathlib.Path | None = None) -> dict | None:
    p = path or FILE
    return json.loads(p.read_text(encoding="utf-8")) if p and p.exists() else None


def notice(folder: pathlib.Path) -> None:
    (folder / "WIKI-NOTICE.txt").write_text(NOTICE, encoding="utf-8")
    tools = folder / "tools"
    tools.mkdir(exist_ok=True)
    for name in ("achieved_wiki_read.py", "achieved_wiki_parse.py", "achieved_wiki_apply.py"):
        shutil.copy2(HERE / name, tools / name)


def plain(name: str) -> str:
    """a title or name for matching: no disambiguation in brackets, lower case"""
    return re.sub(r"\s*\([^)]*\)\s*$", "", str(name or "")).strip().lower()


def name_index(names: dict) -> dict:
    """{plain name: id} for names only one id carries"""
    seen = {}
    for i, n in names.items():
        k = plain(n)
        if k:
            seen.setdefault(k, set()).add(int(i))
    return {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}


def resolve(ref: dict, kind: str, index: dict) -> list:
    """a fact's ids of kind, plus its unresolved titles matched through index"""
    out = list(ref.get(kind) or [])
    for t in ref.get("names") or []:
        i = index.get(plain(t))
        if i and i not in out:
            out.append(i)
    return out


# places -----------------------------------------------------------------------------------------------------------------
def places(wiki: dict | None, zones: dict, convert) -> dict:
    """{npc: (name, ["map:x:y"], "")} for the wiki's creatures with a place. zones: {zone name: uiMap}; convert(ui, x, y)
    -> "map:x:y" (achieved_build_items.map_to_world)."""
    out = {}
    for npc, f in ((wiki or {}).get("npcs") or {}).items():
        spots = []
        for x, y, zone in f.get("at") or []:
            ui = zones.get(zone)
            spot = convert(ui, float(x), float(y)) if ui else None
            if spot:
                spots.append(spot)
        if spots:
            out[int(npc)] = (f.get("name", ""), spots, "")
    return out


# quests -----------------------------------------------------------------------------------------------------------------
def quests(quests: dict, wiki: dict | None, npc_names: dict, item_names: dict) -> tuple[list, dict]:
    """Fill empty fields of our quest records (in place) from the wiki: givers, turn-ins, start items, levels, XP, what it
    asks for, kill targets, rewards. Returns (the quests it filled, {npc: name} of the people it brought in)."""
    if not wiki:
        return [], {}
    npcs, items = name_index(npc_names), name_index(item_names)
    gives, ends = {}, {}
    for npc, f in (wiki.get("npcs") or {}).items():
        for q in f.get("gives") or []:
            gives.setdefault(q, []).append(int(npc))
        for q in f.get("ends") or []:
            ends.setdefault(q, []).append(int(npc))
    wiki_npc = {int(k): v.get("name", "") for k, v in (wiki.get("npcs") or {}).items()}
    filled, met = [], {}
    for key, w in (wiki.get("quests") or {}).items():
        qid = int(key)
        if qid not in quests:
            continue
        f = qf.unpack(quests[qid])
        before = dict(f)
        start, end = w.get("start") or {}, w.get("end") or {}
        if not (f["startNpcs"] or f["startObjects"] or f["startItems"]):
            who = sorted(set(resolve(start, "npc", npcs)) | set(gives.get(qid, [])))
            f["startNpcs"] = ",".join(map(str, who))
            if not who:
                f["startItems"] = ",".join(map(str, resolve(start, "item", items)))
        if not (f["endNpcs"] or f["endObjects"]):
            f["endNpcs"] = ",".join(map(str, sorted(set(resolve(end, "npc", npcs)) | set(ends.get(qid, [])))))
        if not f["level"] and w.get("level"):
            f["level"] = str(w["level"])
        if not f["requiredLevel"] and w.get("req"):
            f["requiredLevel"] = str(w["req"])
        if not f["xp"] and w.get("xp"):
            f["xp"] = str(w["xp"])
        if not f["need"] and w.get("need"):
            f["need"] = ",".join(f"{i}:{n}" for i, n in w["need"])
        if not f["kills"] and w.get("kills"):
            f["kills"] = ",".join(f"{i}:{n}" for i, n in w["kills"])
        if not (f["reward"] or f["choice"] or f["more"]) and w.get("rewards"):
            f["more"] = ",".join(map(str, w["rewards"]))
        if f != before:
            quests[qid] = qf.pack(f)
            filled.append(qid)
            for col in ("startNpcs", "endNpcs"):
                for i in qf.ids_of(f[col]):
                    if i in wiki_npc and i not in npc_names:
                        met[i] = wiki_npc[i]
            for i in qf.ids_of(f["kills"]):
                if i in wiki_npc and i not in npc_names:
                    met[i] = wiki_npc[i]
    return sorted(filled), met


# item sources -----------------------------------------------------------------------------------------------------------
def item_sources(wiki: dict | None, item_names: dict) -> dict:
    """{"drops": {npc: [items]}, "sells": {npc: [items]}, "starts": {item: quest}} from the wiki's creature and item
    pages; titles without a Forever page matched to item_names (unique only)."""
    out = {"drops": {}, "sells": {}, "starts": {}}
    if not wiki:
        return out
    items = name_index(item_names)
    for npc, f in (wiki.get("npcs") or {}).items():
        for key, ids, names in (("drops", "drops", "dropNames"), ("sells", "sells", "sellNames")):
            got = list(f.get(ids) or [])
            for t in f.get(names) or []:
                i = items.get(plain(t))
                if i and i not in got:
                    got.append(i)
            if got:
                out[key][int(npc)] = got
    for item, f in (wiki.get("items") or {}).items():
        if f.get("starts"):
            out["starts"][int(item)] = int(f["starts"])
    for qid, w in (wiki.get("quests") or {}).items():
        for i in (w.get("start") or {}).get("item") or []:
            out["starts"].setdefault(int(i), int(qid))
    return out
