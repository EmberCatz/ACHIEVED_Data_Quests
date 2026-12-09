"""warcraft.wiki.gg's Forever pages as a data source (2026-12-09, the user's call: "yes add warcraft.wiki.gg as source
and not only for quests. add it also to the daily check").

    .venv\\Scripts\\python -I achieved_wiki_read.py fetch     the pages under Category:Forever, changed ones only
    .venv\\Scripts\\python -I achieved_wiki_read.py read      the cache -> data/wiki_forever.json
    .venv\\Scripts\\python -I achieved_wiki_read.py status    pages cached, last fetch, newest change

Licence: the wiki's text is CC BY-SA 4.0 ("All textual and graphical content ... is licensed ... under CC BY-SA 4.0",
its Copyrights page). CC BY-SA 4.0 material may go into GPL-3.0 works (Creative Commons named GPLv3 a BY-SA-compatible
licence on 2015-10-08), one way only, with the credit: so the data addons that use it ship WIKI-NOTICE.txt and say
"Data from warcraft.wiki.gg contributors (CC BY-SA 4.0)". Facts only (ids, counts, links between things, places): no
sentence of the wiki ships, like every other source (docs/PLAN.md section 3).

The fetch asks the MediaWiki API (https://warcraft.wiki.gg/api.php), one request a second, with a plain client name and
no personal details: the category tree under Category:Forever, then each page's latest revision id (50 a request), then
the wikitext of pages whose revision changed. Cache: out/wiki/pages.json {title: {"id", "rev", "ts", "cats", "text"}}
(gitignored), state in out/wiki/state.json.
"""
import json
import pathlib
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))  # (python -I leaves the script's folder out)

HERE = pathlib.Path(__file__).resolve().parent
CACHE = HERE / "out" / "wiki"
PAGES = CACHE / "pages.json"
STATE = CACHE / "state.json"
OUT = HERE / "data" / "wiki_forever.json"
API = "https://warcraft.wiki.gg/api.php"
UA = "ACHIEVED-data/1.0 (World of Warcraft addon data build; MediaWiki API, 1 request/s)"
ROOT = "Category:Forever"
SKIP_CATS = {"Category:Forever beta testers", "Category:Forever image requests"}  # people, image wishes: no data
PAUSE = 1.0
LICENSE = "CC BY-SA 4.0, warcraft.wiki.gg contributors, https://warcraft.wiki.gg (https://creativecommons.org/licenses/by-sa/4.0/)"


def get(params: dict) -> dict:
    params = {**params, "format": "json", "formatversion": "2"}
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(params), headers={"User-Agent": UA})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.load(r)
            time.sleep(PAUSE)
            return data
        except Exception:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))
    return {}


def members(cat: str) -> tuple[list, list]:
    """(pages, subcategories) of a category"""
    pages, subs, cont = [], [], {}
    while True:
        d = get({"action": "query", "list": "categorymembers", "cmtitle": cat, "cmlimit": "500",
                 "cmprop": "title|type", **cont})
        for m in d["query"]["categorymembers"]:
            (subs if m["type"] == "subcat" else pages).append(m["title"])
        if "continue" not in d:
            return pages, subs
        cont = d["continue"]


def tree() -> dict:
    """{page title: [the Forever categories it sits in]} for every page under ROOT"""
    seen, todo, out = set(), [ROOT], {}
    while todo:
        cat = todo.pop()
        if cat in seen or cat in SKIP_CATS:
            continue
        seen.add(cat)
        pages, subs = members(cat)
        for p in pages:
            out.setdefault(p, []).append(cat.removeprefix("Category:"))
        todo += subs
    return out


def revisions(titles: list) -> dict:
    """{title: (pageid, revid, timestamp)}"""
    out = {}
    for i in range(0, len(titles), 50):
        d = get({"action": "query", "prop": "revisions", "rvprop": "ids|timestamp", "titles": "|".join(titles[i:i + 50])})
        for p in d["query"]["pages"]:
            if p.get("revisions"):
                r = p["revisions"][0]
                out[p["title"]] = (p["pageid"], r["revid"], r["timestamp"])
    return out


def texts(titles: list) -> dict:
    """{title: wikitext}"""
    out = {}
    for i in range(0, len(titles), 50):
        d = get({"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
                 "titles": "|".join(titles[i:i + 50])})
        for p in d["query"]["pages"]:
            if p.get("revisions"):
                out[p["title"]] = p["revisions"][0]["slots"]["main"]["content"]
    return out


def load() -> dict:
    return json.loads(PAGES.read_text(encoding="utf-8")) if PAGES.exists() else {}


def fetch() -> dict:
    """Bring the cache up to date. Returns {"pages", "changed", "gone", "newest"}."""
    CACHE.mkdir(parents=True, exist_ok=True)
    pages = load()
    cats = tree()
    revs = revisions(sorted(cats))
    changed = sorted(t for t, (pid, rev, ts) in revs.items() if pages.get(t, {}).get("rev") != rev)
    got = texts(changed)
    for t in changed:
        if t in got:
            pid, rev, ts = revs[t]
            pages[t] = {"id": pid, "rev": rev, "ts": ts, "cats": sorted(cats[t]), "text": got[t]}
    for t in revs:  # (a page that moved between categories)
        if t in pages:
            pages[t]["cats"] = sorted(cats[t])
    gone = sorted(set(pages) - set(revs))
    for t in gone:
        del pages[t]
    PAGES.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    newest = max((p["ts"] for p in pages.values()), default="")
    state = {"fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "pages": len(pages), "newest": newest,
             "revs": sum(p["rev"] for p in pages.values())}
    STATE.write_text(json.dumps(state), encoding="utf-8")
    return {"pages": len(pages), "changed": changed, "gone": gone, "newest": newest}


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        r = fetch()
        print(f"warcraft.wiki.gg: {r['pages']:,} Forever pages, {len(r['changed']):,} new or changed, {len(r['gone'])} gone; "
              f"newest edit {r['newest']}")
    elif cmd == "read":
        import achieved_wiki_parse as wp
        data = wp.read(load())
        OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(wp.summary(data), "->", OUT)
    elif cmd == "status":
        print(STATE.read_text(encoding="utf-8") if STATE.exists() else "no fetch yet")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
