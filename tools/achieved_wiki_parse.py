"""Facts from warcraft.wiki.gg's Forever pages (achieved_wiki_read.py fetches them; CC BY-SA 4.0). Facts only: ids,
counts, links between pages, coordinates; no sentence is kept.

read(pages) -> {"license", "pages", "quests", "items", "npcs", "objects", "unresolved"}, see read()'s docstring.
"""
import re

LICENSE = "CC BY-SA 4.0, warcraft.wiki.gg contributors (https://warcraft.wiki.gg), https://creativecommons.org/licenses/by-sa/4.0/"


# wikitext -------------------------------------------------------------------------------------------------------------
def templates(text: str, name: str) -> list:
    """Every {{name ...}} in text (top level or nested), as {param: value} with "" for the name's positional args
    (1, 2, ...). Nested templates and links stay inside a value."""
    out = []
    pat = re.compile(r"\{\{\s*" + re.escape(name).replace(r"\ ", r"[ _]") + r"\s*(?=[|}\n])", re.I)
    for m in pat.finditer(text):
        body, i, depth = [], m.end(), 2
        start = i
        while i < len(text) and depth > 0:
            two = text[i:i + 2]
            if two in ("{{", "[["):
                depth += 2 if two == "{{" else 0
                i += 2
                if two == "[[":
                    j = text.find("]]", i)
                    i = j + 2 if j >= 0 else len(text)
                continue
            if two == "}}":
                depth -= 2
                if depth == 0:
                    break
                i += 2
                continue
            i += 1
        body = text[start:i]
        out.append(params(body))
    return out


def split_top(body: str) -> list:
    """body split at "|" outside nested {{ }} and [[ ]]"""
    parts, cur, depth, i = [], [], 0, 0
    while i < len(body):
        two = body[i:i + 2]
        if two in ("{{", "[["):
            depth += 1
            cur.append(two)
            i += 2
            continue
        if two in ("}}", "]]") and depth > 0:
            depth -= 1
            cur.append(two)
            i += 2
            continue
        if body[i] == "|" and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(body[i])
        i += 1
    parts.append("".join(cur))
    return parts


def params(body: str) -> dict:
    out, pos = {}, 0
    for part in split_top(body)[1:]:  # (the first part is what followed the name: nothing)
        if "=" in part and re.match(r"\s*[\w -]+\s*=", part):
            k, v = part.split("=", 1)
            out[k.strip().lower()] = v.strip()
        else:
            pos += 1
            out[str(pos)] = part.strip()
    return out


LINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|([^\]]*))?\]\]")


def links(text: str) -> list:
    """[[Title|label]] -> the titles, in order (first letter upper, underscores as spaces)"""
    return [norm(m.group(1)) for m in LINK.finditer(text or "")]


def norm(title: str) -> str:
    t = " ".join(title.replace("_", " ").split())
    return t[:1].upper() + t[1:]


def plain_name(title: str) -> str:
    """a page title without its disambiguation ("Vile Fin Seer (Forever)" -> "Vile Fin Seer")"""
    return re.sub(r"\s*\([^)]*\)\s*$", "", title).strip()


def coords(text: str) -> list:
    """{{co|x|y|Zone}} -> [(x, y, zone name)] (zone without the wiki's " (Forever)" / " (Classic)")"""
    out = []
    for p in templates(text or "", "co"):
        try:
            x, y = float(p.get("1", "")), float(p.get("2", ""))
        except ValueError:
            continue
        zone = re.sub(r"\s*\((Forever|Classic|zone)\)\s*$", "", p.get("3", "")).strip()
        out.append((x, y, zone))
    return out


def number(v) -> int:
    m = re.search(r"-?\d[\d,]*", str(v or ""))
    return int(m.group(0).replace(",", "")) if m else 0


def section(text: str, title: str) -> str:
    """The body of ==title== (up to the next heading of the same or a higher level), "" when missing"""
    m = re.search(r"^(=+)\s*" + re.escape(title) + r"\s*\1\s*$", text, re.M | re.I)
    if not m:
        return ""
    level = len(m.group(1))
    rest = text[m.end():]
    n = re.search(r"^={1," + str(level) + r"}[^=].*?=+\s*$", rest, re.M)
    return rest[:n.start()] if n else rest


def page_id(text: str, kind: str) -> int:
    """the id the page's external links name: {{Elinks-quest|98028}}, {{Elinks-item|279277}}, {{Elinks-NPC|270294}},
    {{Elinks-object|...}}"""
    for p in templates(text, "Elinks-" + kind):
        n = number(p.get("1") or p.get("id"))
        if n:
            return n
    return 0


# pages ----------------------------------------------------------------------------------------------------------------


def kind_of(cats: list) -> str:
    c = set(cats)
    if "Forever quests" in c:
        return "quest"
    if "Forever items" in c or "Forever toys" in c or "Forever world drops" in c:
        return "item"
    if "Forever mobs" in c or "Forever NPCs" in c:
        return "npc"
    if "Forever objects" in c:
        return "object"
    return ""


def ident(title: str, page: dict) -> tuple[str, int]:
    """(kind, id) of a page: the infobox's id, else its external links' id"""
    text, kind = page["text"], kind_of(page["cats"])
    if kind == "quest":
        box = (templates(text, "Questbox") or [{}])[0]
        return kind, number(box.get("id")) or page_id(text, "quest")
    if kind == "item":
        box = (templates(text, "#data:itemtip") or templates(text, "Itemtip") or [{}])[0]
        return kind, number(box.get("itemid") or box.get("id")) or page_id(text, "item")
    if kind == "npc":
        box = (templates(text, "Npcbox") or [{}])[0]
        return kind, number(box.get("id")) or page_id(text, "NPC")
    if kind == "object":
        box = (templates(text, "Objectbox") or [{}])[0]
        return kind, number(box.get("id")) or page_id(text, "object")
    return kind, 0


def refs(value: str, index: dict) -> dict:
    """The links of a value resolved through index ({title: (kind, id)}): {"npc": [...], "item": [...], "object": [...],
    "names": [titles no Forever page explains]}"""
    out = {"npc": [], "item": [], "object": [], "quest": [], "names": []}
    for t in links(value):
        k = index.get(t)
        if k:
            if k[1] not in out[k[0]]:
                out[k[0]].append(k[1])
        elif t not in out["names"] and not t.startswith(("File:", "Category:", "Image:")):
            out["names"].append(t)
    return {k: v for k, v in out.items() if v}


def quest_facts(text: str, index: dict) -> dict:
    box = (templates(text, "Questbox") or [{}])[0]
    side = {"alliance": "A", "horde": "H"}.get(box.get("faction", "").strip().lower(), "")
    out = {"name": re.sub(r"<[^>]*>|''+", "", box.get("name", "")).strip(), "level": number(box.get("level")),
           "req": number(box.get("levelreq")), "side": side, "xp": number(box.get("experience")),
           "start": refs(box.get("start", ""), index), "end": refs(box.get("end", ""), index),
           "startAt": coords(box.get("start", "")), "endAt": coords(box.get("end", ""))}
    # what the objectives list: "* [[Item]] (provided)", "* [[Mob]] slain (8)", "* [[Item]] x10"; a count the list
    # leaves out is the number before the name in the objective's sentence ("Bring 6 Worgen Bits")
    need, provided, kills = [], [], []
    body = section(text, "Objectives")
    prose = " ".join(l for l in body.splitlines() if not l.startswith("*"))
    prose = LINK.sub(lambda m: m.group(2) or m.group(1), prose)
    for line in body.splitlines():
        if not line.startswith("*"):
            continue
        got = refs(line, index)
        title = (links(line) or [""])[0]
        m = re.search(r"\((\d+)\)|[x×]\s*(\d+)|(\d+)\s*[x×]", LINK.sub("", line))
        n = int(next(g for g in m.groups() if g)) if m else 0
        if not n and title:
            word = re.escape(plain_name(title).split(" ")[0]) if plain_name(title) else ""
            m = re.search(r"(\d+)\s+" + word, prose, re.I) if word else None
            n = int(m.group(1)) if m else 1
        for item in got.get("item", []):
            (provided if re.search(r"provided", line, re.I) else need).append([item, n])
        for npc in got.get("npc", []):
            kills.append([npc, n])
    rewards = refs(section(text, "Rewards"), index).get("item", [])
    out.update({"need": need, "provided": provided, "kills": kills, "rewards": rewards})
    return {k: v for k, v in out.items() if v not in ("", 0, [], {})}


def item_facts(text: str, index: dict, title: str) -> dict:
    """(2026-12-09) the infobox only: what an article's prose says about a chain names every step on every page
    (the fragment's page "summons" the Baron too), so no mechanics are read from it."""
    box = (templates(text, "#data:itemtip") or templates(text, "Itemtip") or [{}])[0]
    out = {"name": box.get("name", "").strip() or title}
    begins = refs(box.get("qbegin", ""), index).get("quest", [])
    if begins:
        out["starts"] = begins[0]
    return out


def lootbox(text: str) -> list:
    """the titles a {{Lootbox|...}} lists (positional, one item a line)"""
    out = []
    for box in templates(text, "Lootbox"):
        for k, v in box.items():
            if k.isdigit() and v.strip():
                out += links(v) or [norm(v.strip())]
    return out


def items_of(text: str, index: dict) -> tuple[list, list]:
    """(item ids, titles no Forever page explains) linked or listed in text"""
    got = refs(text, index)
    ids, names = list(got.get("item", [])), list(got.get("names", []))
    for t in lootbox(text):
        k = index.get(t)
        if k and k[0] == "item":
            if k[1] not in ids:
                ids.append(k[1])
        elif t not in names:
            names.append(t)
    return ids, names


def npc_facts(text: str, index: dict, title: str) -> dict:
    box = (templates(text, "Npcbox") or [{}])[0]
    kind = box.get("type", "").lower()
    drops, drop_names = items_of(section(text, "Drops") + section(text, "Loot"), index)
    sells, sell_names = items_of(section(text, "Sells") + section(text, "Goods") + section(text, "Wares"), index)
    gives, ends, quest_names = [], [], []
    # *[[Quest title]] {{queststart}} / {{questfinish}} / {{queststartfinish}}
    for line in section(text, "Quests").splitlines():
        m = re.search(r"\{\{\s*quest(start|finish|startfinish)\s*\}\}", line, re.I)
        if not m:
            continue
        for t in links(line):
            k = index.get(t)
            if k and k[0] == "quest":
                if m.group(1).lower() in ("start", "startfinish"):
                    gives.append(k[1])
                if m.group(1).lower() in ("finish", "startfinish"):
                    ends.append(k[1])
            elif not k:
                quest_names.append([t, m.group(1).lower()])
    out = {"name": box.get("name", "").strip() or re.sub(r"\s*\(Forever\)$", "", title),
           "level": box.get("level", "").strip(), "elite": "elite" in kind or "boss" in kind,
           "at": coords(box.get("location", "")), "drops": drops, "dropNames": drop_names, "sells": sells,
           "sellNames": sell_names, "gives": gives, "ends": ends, "questNames": quest_names}
    return {k: v for k, v in out.items() if v not in ("", 0, [], {}, False)}


def object_facts(text: str, index: dict, title: str) -> dict:
    box = (templates(text, "Objectbox") or [{}])[0]
    out = {"name": box.get("name", "").strip() or re.sub(r"\s*\(Forever\)$", "", title),
           "at": coords(box.get("location", "") or text), "contains": refs(section(text, "Contents") + section(text, "Loot"), index).get("item", [])}
    return {k: v for k, v in out.items() if v not in ("", 0, [], {})}


def read(pages: dict) -> dict:
    """pages: achieved_wiki_read's cache. Returns {"license", "pages", "quests": {id: facts}, "items": {id: facts},
    "npcs": {id: facts}, "objects": {id: facts}, "titles": {title: [kind, id]}, "noId": [pages without an id]}.
    Ids are strings (JSON keys); a fact's links name ids where a Forever page explains the target, else "names" lists
    the page titles (the builds match them to our names)."""
    index, no_id = {}, []
    for title, page in pages.items():
        kind, i = ident(title, page)
        if kind and i:
            index[title] = (kind, i)
            # a page "Fathom Stone (Forever)" is also linked as "Fathom Stone"
            index.setdefault(re.sub(r"\s*\((Forever|quest|item|NPC|object)\)$", "", title), (kind, i))
        elif kind:
            no_id.append(title)
    out = {"license": LICENSE, "pages": len(pages), "quests": {}, "items": {}, "npcs": {}, "objects": {}}
    for title, page in pages.items():
        k = index.get(title)
        if not k:
            continue
        kind, i = k
        text = page["text"]
        f = {"quest": lambda: quest_facts(text, index), "item": lambda: item_facts(text, index, title),
             "npc": lambda: npc_facts(text, index, title), "object": lambda: object_facts(text, index, title)}[kind]()
        f["rev"] = page["rev"]
        out[kind + "s"][str(i)] = f
    out["titles"] = {t: list(k) for t, k in sorted(index.items())}
    out["noId"] = sorted(no_id)
    return out


def summary(data: dict) -> str:
    return (f"{len(data['quests']):,} quests, {len(data['items']):,} items, {len(data['npcs']):,} creatures, "
            f"{len(data['objects']):,} objects ({len(data['noId'])} pages without an id)")
