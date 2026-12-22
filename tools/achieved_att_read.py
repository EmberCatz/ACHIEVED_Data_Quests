"""Read AllTheThings' Forever source data into plain JSON (step 3 of ACHIEVED/docs/PLAN.md, 2026-11-18).

    .venv\\Scripts\\python -I achieved_att_read.py [--att <folder with .contrib/.db/forever>]

AllTheThings (https://github.com/ATTWoWAddon/AllTheThings, MIT) keeps hand-written source files for Forever under
.contrib/.db/forever/ (zones, dungeons, professions...): quests with giver, coordinates, level and prerequisites;
vendors and their goods; creatures and their drops. Fetch them (sparse, nothing else of ATT):

    git clone --filter=blob:none --no-checkout --depth 1 https://github.com/ATTWoWAddon/AllTheThings.git out/att/repo
    cd out/att/repo && git sparse-checkout set --no-cone ".contrib/.db/forever/**" "LICENSE" && git checkout

The files are Lua in ATT's own source format. They run here in a sandbox (no os, io, load, require): the map
constants load for real (.config/constants/maps.lua), every other helper (n, q, i, ...) and constant becomes a plain
node, so the tree can be walked without ATT's parser. We read data only, no ATT code is kept or shipped.

Writes data/att_forever.json: {"commit", "license", "quests": {id: {giver, coords, level, races, pre, map,
maps (every map it sits in, outer first), inst (an instance's Map id), cat (see category()), preNum (pre is "any N of")}},
"vendors": {npc: [items]}, "drops": {npc: [items]}, "rewards": {quest: [items]}, "npcs": {npc: [x, y, map]}, "names": {npc: [name, title]},
"beasts": {npc: {name, family, levels, zone, teaches: [the spells of the ability ranks it teaches]}} (Beast Training),
"zones": {uiMap: ATT's zone tree, see zone_tree()} (2026-11-20, Current Zone's Completion view),
"secrets": {n: ATT's Secrets, see secrets()} (2026-12-03),
"ranks": {rank spell: [recipe spells]}: what a trainer of that profession rank teaches, see rank_recipes() (2026-12-16),
"ways": {item: [codes]}: how an item without a vendor, quest or creature is had, see way_of() (2026-12-09),
"failed": [files that didn't run]}. Every record in it is ATT's (MIT; the notice ships with anything built from it).
"""
import json
import pathlib
import re
import sys

from lupa import lua51

HERE = pathlib.Path(__file__).resolve().parent
ATT = HERE / "out" / "att" / "repo"
OUT = HERE / "data" / "att_forever.json"

# The sandbox: a node for every unknown name, called or indexed; errors swallowed where ATT's own tables raise them
SANDBOX = r"""
local NODE = {}
local function Magic(name)
    local m = { __magic = name }
    return setmetatable(m, {
        -- kept once made, so a file's writes into it stick (maps.lua fills MAP.<NAME> this way)
        __index = function(t, k) local v = Magic(name .. "." .. tostring(k)) rawset(t, k, v) return v end,
        __call = function(_, ...)
            local args = { ... }
            local node = { __f = name, __args = args }
            local first, second = args[1], args[2]
            if type(first) == "table" and first.__magic == nil and first.__f == nil and second == nil then
                node.groups = first -- explorationHeader({ ... }), root(..., { ... }) with only a list
            else
                node.id = first
                if type(second) == "table" and second.__f == nil and second.__magic == nil then
                    for k, v in pairs(second) do node[k] = v end
                elseif second ~= nil then
                    node.arg2 = second
                end
                if type(args[3]) == "table" and args[3].__f == nil then
                    for k, v in pairs(args[3]) do if node[k] == nil then node[k] = v end end
                end
            end
            return setmetatable(node, NODE)
        end,
        __concat = function(a, b) return tostring(type(a) == "table" and a.__magic or a) .. tostring(type(b) == "table" and b.__magic or b) end,
        __add = function(a) return a end, __sub = function(a) return a end, __mul = function(a) return a end,
        __unm = function(a) return a end, __len = function() return 0 end,
        __lt = function() return false end, __le = function() return false end,
    })
end
SANDBOX_MAGIC = Magic
-- a node is callable and joinable too (a file may keep a helper's result and call it: profession db's `i`)
NODE.__call = function(_, ...) return Magic("call")(...) end
NODE.__concat = function(a, b) return tostring(type(a) == "table" and (a.__magic or a.__f) or a) .. tostring(type(b) == "table" and (b.__magic or b.__f) or b) end
local SAFE = { pairs = pairs, ipairs = ipairs, type = type, tostring = tostring, tonumber = tonumber, string = string,
    table = table, math = math, setmetatable = setmetatable, getmetatable = getmetatable, rawget = rawget,
    rawset = rawset, next = next, select = select, unpack = unpack, pcall = pcall,
    print = function() end, error = function() return nil end, assert = function(v) return v end }
function SANDBOX_ENV()
    local env = {}
    env._G = env
    return setmetatable(env, { __index = function(t, k)
        local v = SAFE[k]
        if v ~= nil then return v end
        v = Magic(k)
        rawset(t, k, v)
        return v
    end })
end
function SANDBOX_RUN(env, code, name)
    local chunk, err = loadstring(code, name)
    if not chunk then return false, err end
    setfenv(chunk, env)
    local ok, err = pcall(chunk)
    return ok, err
end
"""


# What isn't live in Forever's build is left out, as ATT itself hides it: a node's `timeline = { TIMELINE.X, ... }`
# (.config/constants/timelines.lua: strings like "created 1.60.1.69893"; an unknown constant stays a name like
# "TIMELINE.ADDED_1_60_1_71346") counts in order once the build has reached it: created (in the files, not in the game
# yet), removed and deleted take it away, added brings it back. Without a timeline a node is live. Such a node goes with everything under it (a Wind
# Stone's summons and their loot). 2026-12-22: ATT hid the Abyssal Council, the Wind Stones and the Silithyst quests
# this way (CREATED_1_60_1) and the read kept them.
PRUNE = r"""
function SANDBOX_PRUNE(roots, cur)
    local seen, gone = {}, {}
    local function reached(a, b, c, d)
        local v = { tonumber(a), tonumber(b), tonumber(c), tonumber(d) or 0 }
        for i = 1, 4 do
            if v[i] ~= cur[i] then return v[i] < cur[i] end
        end
        return true
    end
    local function dead(t)
        local tl = rawget(t, "timeline")
        if type(tl) ~= "table" then return false end
        local live = true
        for i = 1, #tl do
            local e = tl[i]
            local kind, a, b, c, d
            if type(e) == "string" then
                kind, a, b, c, d = e:match("^(%a+) (%d+)%.(%d+)%.(%d+)%.?(%d*)$")
            elseif type(e) == "table" and type(rawget(e, "__magic")) == "string" then
                kind, a, b, c, d = rawget(e, "__magic"):match("^TIMELINE%.(%a+)_(%d+)_(%d+)_(%d+)_?(%d*)$")
            end
            kind = kind and kind:lower()
            if kind and reached(a, b, c, d ~= "" and d or nil) then
                if kind == "created" or kind == "removed" or kind == "deleted" then live = false
                elseif kind == "added" then live = true end
            end
        end
        return not live
    end
    local function prune(t)
        if type(t) ~= "table" or seen[t] then return end
        seen[t] = true
        local drop = {}
        for k, v in pairs(t) do
            if type(v) == "table" and k ~= "timeline" then
                if rawget(v, "__f") and dead(v) then drop[#drop + 1] = k else prune(v) end
            end
        end
        -- list entries leave without a hole (the walks read lists with ipairs)
        table.sort(drop, function(x, y)
            if type(x) == "number" and type(y) == "number" then return x > y end
            return type(x) == "number"
        end)
        for _, k in ipairs(drop) do
            local v = t[k]
            local f, id = rawget(v, "__f"), rawget(v, "id")
            gone[#gone + 1] = tostring(f) .. ":" .. tostring(type(id) == "table" and rawget(id, "__magic") or id)
            if type(k) == "number" and k >= 1 and k <= #t then table.remove(t, k) else t[k] = nil end
        end
    end
    prune(roots)
    return gone
end
"""


def live_build() -> tuple:
    """(1, 60, 1, build) of the live client, from the data watch's state; a build of 0 reaches only the version itself"""
    try:
        b = json.loads((HERE / "data" / "watch_state.json").read_text(encoding="utf-8")).get("build", "")
        parts = [int(x) for x in str(b).split(".")]
        if len(parts) == 4:
            return tuple(parts)
    except (OSError, ValueError):
        pass
    return (1, 60, 1, 0)


def collect(att: pathlib.Path, build: tuple | None = None) -> dict:
    lua = lua51.LuaRuntime(unpack_returned_tuples=True, register_eval=False)
    lua.execute(SANDBOX)
    g = lua.globals()
    env = g.SANDBOX_ENV()
    lua.execute("""
        ROOTS = {}
        function SANDBOX_HOOK(env)
            for _, name in ipairs({ "root", "maproot", "instanceroot" }) do
                local magic = SANDBOX_MAGIC(name)
                rawset(env, name, function(...)
                    local node = magic(...)
                    ROOTS[#ROOTS + 1] = node
                    return node
                end)
            end
        end
    """)
    g.SANDBOX_HOOK(env)
    root = att / ".contrib" / ".db" / "forever"
    failed = []
    consts = sorted((root / ".config" / "constants").glob("*.lua"))
    files = [p for p in sorted(root.rglob("*.lua")) if ".config" not in p.parts and ".nyi" not in p.parts]
    files.sort(key=lambda p: (0 if "common" in p.name else 1, str(p)))
    for path in consts + files:
        code = path.read_text(encoding="utf-8", errors="replace")
        ok, err = g.SANDBOX_RUN(env, code, str(path.relative_to(root)))
        if not ok and "nesting of [[" in str(err):  # Lua 5.1: a --[[ comment inside a --[[ comment ... --]]
            ok, err = g.SANDBOX_RUN(env, code.replace("--[[", "--[=[").replace("--]]", "--]=]"), str(path.relative_to(root)))
        if not ok:
            failed.append(f"{path.relative_to(root).as_posix()}: {str(err)[:160]}")
    lua.execute(PRUNE)
    cur = lua.table_from(list(build or live_build()))
    gone = list(g.SANDBOX_PRUNE(g.ROOTS, cur).values())
    return {"lua": lua, "roots": g.ROOTS, "failed": failed, "notLive": gone}


WALKER = r"""
function SANDBOX_WALK(roots)
    local seen, quests, npcs, items, doors = {}, {}, {}, {}, {}
    local function num(v) if type(v) == "number" then return v end end
    local function hdr(v) if type(v) == "table" then return rawget(v, "__magic") end end
    local function copy(ctx, k, v) local c = {} for a, b in pairs(ctx) do c[a] = b end c[k] = v return c end
    -- createHeader({ readable = "Library Books", ... }): a header ATT defines in the file itself
    local function named(v)
        if type(v) ~= "table" or rawget(v, "__f") ~= "createHeader" then return nil end
        local g = rawget(v, "groups")
        local r = type(g) == "table" and rawget(g, "readable")
        return type(r) == "string" and r or nil
    end
    -- every map a node sits in, outer first (a subzone map the client's tables lack falls back to its zone)
    local function push(ctx, map)
        local list = {}
        for i, m in ipairs(ctx.maps or {}) do list[i] = m end
        list[#list + 1] = map
        ctx = copy(ctx, "map", map)
        ctx.maps = list
        return ctx
    end
    local function visit(t, ctx)
        if type(t) ~= "table" or seen[t] then return end
        seen[t] = true
        local f = rawget(t, "__f")
        if f then
            local id = rawget(t, "id")
            if (f == "maproot" or f == "instanceroot") and (num(rawget(t, "arg2")) or num(id)) then ctx = push(ctx, num(rawget(t, "arg2")) or num(id)) end
            if f == "instanceroot" and num(id) then ctx = copy(ctx, "inst", id) end -- an instance's Map id
            -- (2026-11-22) an instance's entrance: its coord's map, and the area its zone text names
            if f == "instanceroot" and num(id) then
                local c = rawget(t, "coord")
                if type(c) == "table" and num(rawget(c, 3)) then
                    -- (2026-12-08) ATT names one area (zoneTextAreaID) or several (zoneTextAreaIDs = { 153, 16611 }:
                    -- the zone's own and the instance's); the builder takes the one inside an instance
                    local areas, many = {}, rawget(t, "zoneTextAreaIDs")
                    if num(rawget(t, "zoneTextAreaID")) then areas[#areas + 1] = num(rawget(t, "zoneTextAreaID")) end
                    if type(many) == "table" then
                        for i = 1, #many do
                            if num(rawget(many, i)) then areas[#areas + 1] = num(rawget(many, i)) end
                        end
                    end
                    doors[#doors + 1] = { id = id, areas = areas, map = rawget(c, 3) }
                end
            end
            if f == "root" and hdr(id) then ctx = copy(ctx, "root", hdr(id)) end
            if f == "prof" and (hdr(id) or num(id)) then ctx = copy(ctx, "prof", hdr(id) or id) end
            if f == "applyevent" and hdr(id) then ctx = copy(ctx, "event", hdr(id)) end
            if f == "m" and num(id) then ctx = push(ctx, id) end
            if f == "n" and hdr(id) then ctx = copy(ctx, "header", hdr(id)) end
            if f == "n" and named(id) then ctx = copy(ctx, "named", named(id)) end
            -- aqd / hqd: the Alliance's and the Horde's version (givers only; their coords would pick one side's zone)
            local side, where = {}, {}
            for _, k in ipairs({ "aqd", "hqd" }) do
                local d = rawget(t, k)
                if type(d) == "table" and num(rawget(d, "qg")) then side[#side + 1] = rawget(d, "qg") end
                -- (2026-11-22) and where that giver stands: Current Zone files a quest under its giver's zone
                local c = type(d) == "table" and rawget(d, "coord")
                if type(c) == "table" and num(rawget(c, 3)) then where[#where + 1] = c end
            end
            if #side > 0 then ctx = copy(ctx, "sideqg", side) end
            if #where > 0 then ctx = copy(ctx, "sidecoord", where) end
            if f == "q" and num(id) then
                quests[#quests + 1] = { node = t, map = ctx.map, header = ctx.header, maps = ctx.maps, inst = ctx.inst,
                    root = ctx.root, prof = ctx.prof, event = ctx.event, named = ctx.named, sideqg = ctx.sideqg,
                    sidecoord = ctx.sidecoord }
                ctx = copy(ctx, "quest", id) ctx.npc = nil ctx.obj = nil
            elseif f == "n" and num(id) then
                npcs[#npcs + 1] = { node = t, map = ctx.map, header = ctx.header }
                ctx = copy(ctx, "npc", id) ctx.quest = nil ctx.obj = nil
            elseif f == "o" and num(id) then
                ctx = copy(ctx, "obj", id) ctx.npc = nil ctx.quest = nil
            elseif f == "e" and num(rawget(t, "creatureID")) then
                -- (2026-12-10) an encounter with its boss's id (ATT's Onyxia and Hyjal since 543f4ce1): its loot drops from him
                ctx = copy(ctx, "npc", rawget(t, "creatureID")) ctx.quest = nil ctx.obj = nil
            elseif f == "i" and num(id) then
                -- (2026-12-09, quest mechanics) node: its cost; parent: the item it is listed under
                items[#items + 1] = { item = id, npc = ctx.npc, quest = ctx.quest, obj = ctx.obj, header = ctx.header, map = ctx.map,
                    root = ctx.root, event = ctx.event, inst = ctx.inst, named = ctx.named, node = t, parent = ctx.item }
                ctx = copy(ctx, "item", id)
            end
            if f ~= "i" and (f == "q" or f == "n" or f == "o" or f == "e") then ctx = copy(ctx, "item", nil) end
        end
        for k, v in pairs(t) do
            if type(v) == "table" and k ~= "__args" then visit(v, ctx) end
        end
        local args = rawget(t, "__args")
        if type(args) == "table" then for _, v in pairs(args) do visit(v, ctx) end end
    end
    visit(roots, {})
    return quests, npcs, items, doors
end
"""


def num(v):
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == int(v) else None


def ids(v) -> list:
    if v is None:
        return []
    if num(v):
        return [num(v)]
    if hasattr(v, "values"):
        return [num(x) for x in v.values() if num(x)]
    return []


def coords(node) -> list:
    out = []
    c = node["coord"]
    if c is not None and hasattr(c, "values"):
        out.append(c)
    cs = node["coords"]
    if cs is not None and hasattr(cs, "values"):
        out += [x for x in cs.values() if hasattr(x, "values")]
    return [[round(float(c[1]), 1), round(float(c[2]), 1), num(c[3])] for c in out
            if isinstance(c[1], (int, float)) and isinstance(c[2], (int, float))]


def magic(v) -> str | None:
    """a constant's name (ATT's EVENTS.LUNAR_FESTIVAL, MAGE), or None"""
    if v is None or not hasattr(v, "values"):
        return None
    m = v["__magic"]
    return m if isinstance(m, str) else None


def category(r, node) -> str | None:
    """What ATT files a quest under besides a map, first match: "hidden" (its hidden quest triggers, not quests you
    take), "event:<EVENT>", "prof:<PROFESSION or skill id>", "class:<CLASS>" (one class only), "header:<readable>"
    (a header the file defines, e.g. Library Books), "root:<root>" (Character, Holidays ...)."""
    root = r["root"] if isinstance(r["root"], str) else None
    if root == "ROOTS.HiddenQuestTriggers":
        return "hidden"
    if isinstance(r["event"], str):
        return "event:" + r["event"].removeprefix("EVENTS.")
    if isinstance(r["prof"], str) or num(r["prof"]):
        return f"prof:{r['prof'] if isinstance(r['prof'], str) else num(r['prof'])}"
    cl = node["classes"]
    names = [magic(c) for c in cl.values()] if cl is not None and hasattr(cl, "values") else []
    if len(names) == 1 and names[0]:
        return "class:" + names[0]
    if isinstance(r["named"], str):
        return "header:" + r["named"]
    if root:
        return "root:" + root.removeprefix("ROOTS.")
    return None


def walk(lua, roots) -> dict:
    lua.execute(WALKER)
    q_list, n_list, i_list, d_list = lua.globals().SANDBOX_WALK(roots)
    quests, vendors, drops, rewards, npcs = {}, {}, {}, {}, {}
    # instance entrances (2026-11-22): {ATT's instance id: {"areas": its zone text's areas, "maps": [uiMaps]}}
    entrances = {}
    for d in d_list.values():
        e = entrances.setdefault(num(d["id"]), {"areas": [num(a) for a in (d["areas"] or {}).values()], "maps": []})
        if num(d["map"]) and num(d["map"]) not in e["maps"]:
            e["maps"].append(num(d["map"]))
    for r in q_list.values():
        node = r["node"]
        q = num(node["id"])
        rec = quests.setdefault(q, {"giver": [], "coords": [], "level": None, "races": None, "pre": [], "map": num(r["map"])})
        own = ids(node["qg"]) + ids(node["qgs"])
        rec["giver"] = sorted(set(rec["giver"]) | set(own or ids(r["sideqg"])))
        if num(node["sourceQuestNumRequired"]):  # "any N of" the list: kept apart (our preGroup means all of them)
            rec["preNum"] = num(node["sourceQuestNumRequired"])
        # (2026-12-14) a breadcrumb: it only leads to the quests that name it as their source, and goes once one is taken;
        # and a quest you can hand in again and again (the game never flags it done)
        if node["isBreadcrumb"] is True:
            rec["crumb"] = True
        if any(node[k] is True for k in ("repeatable", "isDaily", "isWeekly", "isMonthly", "isYearly")):
            rec["again"] = True
        rec["coords"] += [c for c in coords(node) if c not in rec["coords"]]
        if r["sidecoord"] is not None:  # the Alliance's and the Horde's givers' places (aqd / hqd), as "giverAt"
            at = [[round(float(c[1]), 1), round(float(c[2]), 1), num(c[3])] for c in r["sidecoord"].values()
                  if isinstance(c[1], (int, float)) and isinstance(c[2], (int, float))]
            rec["giverAt"] = rec.get("giverAt", []) + [c for c in at if c not in rec.get("giverAt", [])]
        if num(node["lvl"]):
            rec["level"] = num(node["lvl"])
        races = node["races"]
        if races is not None:
            rec["races"] = races["__magic"] if hasattr(races, "values") and races["__magic"] is not None else (num(races) or rec["races"])
        rec["pre"] = sorted(set(rec["pre"]) | set(ids(node["sourceQuest"]) + ids(node["sourceQuests"])))
        if r["maps"] is not None and not rec.get("maps"):
            rec["maps"] = [num(m) for m in r["maps"].values() if num(m)]
        if num(r["inst"]) and not rec.get("inst"):
            rec["inst"] = num(r["inst"])
        cat = category(r, node)
        if cat and not rec.get("cat"):
            rec["cat"] = cat
        # (2026-11-22, Library Books) the quest's own `maps` (where its book is found: not the maps around the node)
        # and the item that starts it (provider { "i", id } or qs)
        own = node["maps"]
        if own is not None and hasattr(own, "values") and not rec.get("ownMaps"):
            rec["ownMaps"] = [num(m) for m in own.values() if num(m)]
        prov = node["provider"]
        if prov is not None and hasattr(prov, "values"):
            p = list(prov.values())
            if len(p) > 1 and p[0] == "i" and num(p[1]):
                rec["item"] = num(p[1])
        if num(node["qs"]) and not rec.get("item"):
            rec["item"] = num(node["qs"])
    summons, parts = {}, {}
    for r in n_list.values():
        node = r["node"]
        for c in coords(node)[:1]:
            npcs.setdefault(num(node["id"]), c)
        # (2026-12-09, quest mechanics) a creature that costs items outside a vendor: the items that summon it
        got = item_cost(node)
        if got and r["header"] != "VENDORS" and num(node["id"]):
            summons.setdefault(num(node["id"]), set()).update(i for i, _ in got)
    ways = {}
    for r in i_list.values():
        item = num(r["item"])
        # (2026-12-09) an item that costs only items, outside a vendor: what it is made from or traded for
        got = item_cost(r["node"])
        if got and r["header"] != "VENDORS" and not num(r["npc"]) and item:
            have = parts.setdefault(item, {})
            for part, n in got:
                have[part] = max(have.get(part, 0), n)
        if num(r["quest"]):
            rewards.setdefault(num(r["quest"]), set()).add(item)
        elif num(r["npc"]):
            (vendors if r["header"] == "VENDORS" else drops).setdefault(num(r["npc"]), set()).add(item)
        elif not num(r["obj"]):
            way = way_of(r)
            if way:
                ways.setdefault(item, set()).add(way)
    return {"entrances": entrances, "quests": quests, "vendors": {k: sorted(v) for k, v in vendors.items()},
            "drops": {k: sorted(v) for k, v in drops.items()}, "rewards": {k: sorted(v) for k, v in rewards.items()},
            "npcs": npcs, "ways": {k: sorted(v) for k, v in ways.items()},
            "summons": {k: sorted(v) for k, v in summons.items()},
            "parts": {k: sorted([p, n] for p, n in v.items()) for k, v in parts.items()}}


def item_cost(node) -> list:
    """(2026-12-09) [(item, count)] of a node's cost when every entry is an item ({ "i", id, n }); [] when it has none
    or also asks currency or gold (a purchase, not a combine or a summon)."""
    cost = node["cost"] if node is not None else None
    if cost is None or not hasattr(cost, "values"):
        return []
    out = []
    for c in cost.values():
        v = list(c.values()) if hasattr(c, "values") else []
        if len(v) < 2 or v[0] != "i" or not num(v[1]):
            return []
        out.append((num(v[1]), num(v[2]) if len(v) > 2 and num(v[2]) else 1))
    return out


def way_of(r) -> str | None:
    """(2026-12-09) How an item ATT lists without a vendor, quest, creature or object is had, as a short code from a
    closed set (the addon words each code itself; no ATT text is kept): "bm" (the Black Market Auction House),
    "promo:<ATT's header>" (a promotion: HEROIC_EDITION, EPIC_EDITION ...), "mail:<EVENT>" (a holiday's mail),
    "event:<EVENT>" (a holiday's other rewards), "reward:<instance Map id>" (an instance's rewards), else None."""
    root = r["root"] if isinstance(r["root"], str) else ""
    header = r["header"] if isinstance(r["header"], str) else ""
    event = r["event"].removeprefix("EVENTS.") if isinstance(r["event"], str) else ""
    if r["named"] == "Black Market Auction House":
        return "bm"
    if root == "ROOTS.Promotions":
        return "promo:" + (header or "?")
    if event and header == "MAILBOX":
        return "mail:" + event
    if event and root == "ROOTS.Holidays":
        return "event:" + event
    if header == "REWARDS" and num(r["inst"]):
        return f"reward:{num(r['inst'])}"
    return None


# NPC names live in ATT's comments: n(4258, {	-- Bengus Deepforge <Artisan Blacksmith>, qg = 14724,	-- Bubulo Acerbus
NAME = re.compile(r"(?:\bn\(|\bqg\s*=\s*|\bcr\s*=\s*)(\d+)\s*,?\s*\{?[ \t]*--[ \t]*([^\n<\[]+?)[ \t]*(?:<([^>\n]*)>)?[ \t]*(?:\[[AH]\])?[ \t]*$",
                  re.M)


def names(att: pathlib.Path) -> dict:
    """{npc: [name, title or ""]} from the comments, the first seen wins"""
    out = {}
    for path in sorted((att / ".contrib" / ".db" / "forever").rglob("*.lua")):
        for m in NAME.finditer(path.read_text(encoding="utf-8", errors="replace")):
            npc, name, title = int(m.group(1)), m.group(2).strip(), (m.group(3) or "").strip()
            if name and npc not in out:
                out[npc] = [name, title]
    return out


# Forever's Beast Training (2026-11-20, the Hunter pets page: Forever's tameable beasts and what each teaches): ATT lists,
# per ability rank (the spell that teaches it), every creature that knows it, commented "Name (Family, levels, Zone)"
BEAST_FILE = pathlib.Path("character") / "hunter" / "beast training.lua"
RANK = re.compile(r"recipeID = (\d+),\s*--[^\n]*\[Rank \d+\]")
BEAST = re.compile(r"(\d+),\s*-- (.*?) \(([^,()]+), (\d+)(?:-(\d+))?, ([^)]*)\)")


def beasts(att: pathlib.Path) -> dict:
    """{npc: {"name", "family" (ATT's English name), "levels": [lo, hi], "zone", "teaches": [spell, ...]}}"""
    path = att / ".contrib" / ".db" / "forever" / BEAST_FILE
    if not path.exists():
        return {}
    out = {}
    for block in re.split(r"\n\t\t\{\n", path.read_text(encoding="utf-8", errors="replace")):
        m = RANK.search(block)
        if not m:
            continue
        for npc, name, family, lo, hi, zone in BEAST.findall(block):
            b = out.setdefault(int(npc), {"name": name.strip(), "family": family.strip(),
                                          "levels": [int(lo), int(hi or lo)], "zone": zone.strip(), "teaches": []})
            if int(m.group(1)) not in b["teaches"]:
                b["teaches"].append(int(m.group(1)))
    return out


# What AllTheThings lists per zone (2026-11-20, the user's ask: Current Zone's Completion view "like All The Things"):
# its zone tree as headers of things to collect. One pass collects the shared lists vendors link to (a header with a
# `symselector`: the common vendor armour sets, the PvP gear), the second files every node under the map it sits in.
ZONE_WALKER = r"""
function SANDBOX_ZONES(roots, skip)
    local function num(v) if type(v) == "number" then return v end end
    local function hdr(v) if type(v) == "table" then return rawget(v, "__magic") end end
    local function copy(ctx, k, v) local c = {} for a, b in pairs(ctx) do c[a] = b end c[k] = v return c end
    local LEAF = { __args = true, sym = true, cost = true, provider = true, providers = true, races = true,
        classes = true, coord = true, coords = true, crs = true, minReputation = true, maxReputation = true }
    -- pass 1: symselector name -> the item nodes under it; and which of those lists are PvP's
    local SYM, SYMPVP, seen1 = {}, {}, {}
    local function gather(t, out, seen)
        if type(t) ~= "table" or seen[t] then return end
        seen[t] = true
        local f = rawget(t, "__f")
        if f == "objective" then return end
        if f == "i" and num(rawget(t, "id")) then out[#out + 1] = t end
        for k, v in pairs(t) do if type(v) == "table" and not LEAF[k] then gather(v, out, seen) end end
    end
    local function pass1(t, root)
        if type(t) ~= "table" or seen1[t] then return end
        seen1[t] = true
        local f = rawget(t, "__f")
        if f == "root" and hdr(rawget(t, "id")) then root = hdr(rawget(t, "id")) end
        local name = hdr(rawget(t, "symselector"))
        if name then
            local list = SYM[name] or {}
            SYM[name] = list
            gather(rawget(t, "groups"), list, {})
            if root == "ROOTS.PVP" then SYMPVP[name] = true end
        end
        for k, v in pairs(t) do if type(v) == "table" and not LEAF[k] then pass1(v, root) end end
        local args = rawget(t, "__args")
        if type(args) == "table" then for _, v in pairs(args) do pass1(v, root) end end
    end
    pass1(roots, nil)
    -- pass 2
    local OUT, seen = {}, {}
    local function add(e) OUT[#OUT + 1] = e e.n = #OUT return e end
    local function symItems(holder, sym, ctx)
        if type(sym) ~= "table" then return end
        for _, cmd in ipairs(sym) do
            local names = {}
            if type(cmd) == "table" and rawget(cmd, "__f") == "SymSelector.select" and type(rawget(cmd, "id")) == "string" then
                names[1] = "SymSelector." .. rawget(cmd, "id")
            elseif type(cmd) == "table" and cmd[1] == "select" and cmd[2] == "itemID" then
                for i = 3, #cmd do
                    if num(cmd[i]) then add({ cat = "item", id = cmd[i], holder = holder, zone = ctx.zone, header = ctx.header, sym = true }) end
                end
            elseif type(cmd) == "table" and cmd[1] == "select" and cmd[2] == "symselector" then
                for i = 3, #cmd do if hdr(cmd[i]) then names[#names + 1] = hdr(cmd[i]) end end
            end
            for _, name in ipairs(names) do
                for _, node in ipairs(SYM[name] or {}) do
                    add({ cat = "item", id = rawget(node, "id"), node = node, holder = holder, zone = ctx.zone,
                        header = ctx.header, sym = true, pvp = SYMPVP[name] == true })
                end
            end
        end
    end
    local function visit(t, ctx)
        if type(t) ~= "table" or seen[t] then return end
        seen[t] = true
        local f = rawget(t, "__f")
        local id = rawget(t, "id")
        if f then
            if f == "objective" then return end
            if f == "root" and hdr(id) then
                ctx = copy(ctx, "root", hdr(id))
                if skip[hdr(id)] then return end
            end
            if f == "applyevent" then return end -- (holiday content: only while the event runs)
            if f == "maproot" or f == "instanceroot" or f == "m" then
                local map = f == "m" and num(id) or (num(rawget(t, "arg2")) or num(id))
                if map then ctx = copy(ctx, "zone", map) end
                if f == "instanceroot" then ctx = copy(ctx, "inst", true) end
            end
            if rawget(t, "races") ~= nil then ctx = copy(ctx, "races", rawget(t, "races")) end
            if rawget(t, "classes") ~= nil then ctx = copy(ctx, "classes", rawget(t, "classes")) end
            if f == "n" and hdr(id) then ctx = copy(ctx, "header", hdr(id)) end
            if f == "explorationHeader" then ctx = copy(ctx, "header", "EXPLORATION") end
            local base = { id = id, node = t, zone = ctx.zone, header = ctx.header, races = ctx.races, classes = ctx.classes,
                holder = ctx.holder, inst = ctx.inst }
            if f == "q" and num(id) then
                base.cat = "quest"
                add(base)
                return -- (its items are rewards: the item sources have them)
            elseif f == "n" and num(id) then
                base.cat = "npc"
                local e = add(base)
                symItems(e, rawget(t, "sym"), ctx)
                ctx = copy(ctx, "holder", e)
            elseif f == "o" and num(id) then
                base.cat = "object"
                ctx = copy(ctx, "holder", add(base))
            elseif f == "e" and num(id) then
                base.cat = "encounter"
                ctx = copy(ctx, "holder", add(base))
            elseif f == "i" and num(id) then
                base.cat = "item"
                add(base)
                return -- (what an item holds isn't the zone's)
            elseif f == "recipe" and num(id) then
                base.cat = "recipe"
                add(base)
                return
            elseif (f == "ach" or f == "fp" or f == "exploration") and num(id) then
                base.cat = f
                add(base)
            elseif f == "faction" and (num(id) or hdr(id)) then
                base.cat = "faction"
                base.id = num(id) or hdr(id)
                add(base)
            end
        end
        for k, v in pairs(t) do if type(v) == "table" and not LEAF[k] then visit(v, ctx) end end
        local args = rawget(t, "__args")
        if type(args) == "table" then for _, v in pairs(args) do visit(v, ctx) end end
    end
    visit(roots, {})
    return OUT
end
"""
# Roots whose content isn't a zone's for good: holidays and world events (only while they run), hidden triggers.
# Secrets (2026-12-03) have their own pass (secrets()): their steps had leaked into zones as nameless chests and "Special".
ZONE_SKIP = ("ROOTS.Holidays", "ROOTS.WorldEvents", "ROOTS.HiddenQuestTriggers", "ROOTS.Promotions", "ROOTS.WorldDrops",
             "ROOTS.Secrets")
HORDE_RACES = {"ORC", "UNDEAD", "TAUREN", "TROLL", "SKYBORNE_HORDE", "GOBLIN", "BLOODELF"}
ALLIANCE_RACES = {"HUMAN", "DWARF", "NIGHTELF", "GNOME", "SKYBORNE_ALLIANCE", "DRAENEI"}
CLASS_BITS = {"WARRIOR": 1, "PALADIN": 2, "HUNTER": 4, "ROGUE": 8, "PRIEST": 16, "SHAMAN": 64, "MAGE": 128,
              "WARLOCK": 256, "DRUID": 1024}
STANDINGS = {"HATED": 1, "HOSTILE": 2, "UNFRIENDLY": 3, "NEUTRAL": 4, "FRIENDLY": 5, "HONORED": 6, "REVERED": 7,
             "EXALTED": 8}
REP_STEPS = ((42000, 8), (21000, 7), (9000, 6), (3000, 5), (0, 4))  # (reputation points, standing reached)
HONOR = 1792  # the Honor Points currency
MARKS = {20558, 20559, 20560, 274895}  # Warsong Gulch, Arathi Basin, Alterac Valley, Darkspear Islands marks of honor
HEADERS_SELL = {"VENDORS", "RIDING_TRAINER"}
HEADERS_RARE = {"RARES", "WORLD_BOSSES"}


def side(races) -> str:
    """"H", "A" or "" from ATT's races field (HORDE_ONLY, ALLIANCE_ONLY, or a list of race constants)"""
    if races is None:
        return ""
    m = magic(races)
    if m:
        return "H" if m == "HORDE_ONLY" else "A" if m == "ALLIANCE_ONLY" else ""
    if not hasattr(races, "values"):
        return ""
    sides = set()
    for r in races.values():
        name = magic(r)
        sides.add("H" if name in HORDE_RACES else "A" if name in ALLIANCE_RACES else "?")
    return sides.pop() if len(sides) == 1 and "?" not in sides else ""


def class_mask(classes) -> int:
    if classes is None or not hasattr(classes, "values"):
        return 0
    bits = [CLASS_BITS.get(magic(c) or "", 0) for c in classes.values()]
    return sum(set(bits)) if all(bits) else 0


def reputation(node):
    """(faction name or id, standing 1-8) the node needs, or None"""
    if node is None:
        return None
    rep = node["minReputation"]
    if rep is None or not hasattr(rep, "values"):
        return None
    fac, val = rep[1], rep[2]
    fac = magic(fac) or num(fac)
    stand = STANDINGS.get(magic(val) or "") if magic(val) else next((s for p, s in REP_STEPS if (num(val) or 0) >= p), 4)
    return [fac, stand] if fac and stand else None


def pvp_cost(node) -> bool:
    cost = node["cost"] if node is not None else None
    if cost is None or not hasattr(cost, "values"):
        return False
    for c in cost.values():
        if hasattr(c, "values") and ((c[1] == "c" and num(c[2]) == HONOR) or (c[1] == "i" and num(c[2]) in MARKS)):
            return True
    return False


def zone_tree(lua, roots) -> dict:
    """{uiMap: {"quests": [entry], "vendors" | "rares" | "bosses" | "treasures" | "other" | "trainers": [holder],
    "drops": [entry], "ach" | "explore": [id], "fp" | "factions": [entry]}}; entry = {"id", "side", "cls", "rep",
    "pvp"} (only the flags it has), holder = entry + "items": [entry]. A holder (vendor, rare, chest) is filed under
    the map of its first coordinate, else the map it's listed in."""
    lua.execute(ZONE_WALKER)
    skip = lua.table_from({k: True for k in ZONE_SKIP})
    out: dict = {}
    holders: dict = {}  # the walker's entry number -> its record

    def zone_of(e):
        if e["cat"] in ("npc", "object", "encounter"):
            for c in coords(e["node"])[:1]:
                if c[2]:
                    return c[2]
        return num(e["zone"])

    def flags(e, node=None) -> dict:
        r = {"id": num(e["id"]) if num(e["id"]) else e["id"]}
        s = side(e["races"])
        if s:
            r["side"] = s
        m = class_mask(e["classes"])
        if m:
            r["cls"] = m
        rep = reputation(node if node is not None else e["node"])
        if rep:
            r["rep"] = rep
        if e["pvp"] or pvp_cost(node if node is not None else e["node"]):
            r["pvp"] = 1
        return r

    def bucket_of(e) -> str:
        cat, header = e["cat"], e["header"]
        if cat == "object":
            return "treasures"
        if cat == "encounter":
            return "bosses"
        if header in HEADERS_SELL:
            return "vendors"
        if header in HEADERS_RARE:
            return "rares"
        if header == "PROFESSIONS":
            return "trainers"
        return "other"

    def zone(z):
        return out.setdefault(z, {})

    for e in lua.globals().SANDBOX_ZONES(roots, skip).values():
        cat = e["cat"]
        if cat in ("npc", "object", "encounter"):
            z = zone_of(e)
            if not z:
                continue
            rec = flags(e)
            if cat == "encounter":
                # (2026-12-10: ATT gave Hyjal's and Onyxia's bosses e(enc, { creatureID = n }) without crs: their loot lost its boss)
                crs = ids(e["node"]["crs"]) + ids(e["node"]["cr"]) + ids(e["node"]["creatureID"])
                rec["enc"], rec["id"] = rec["id"], crs[0] if crs else 0
            rec["items"] = []
            b = bucket_of(e)
            holders[e["n"]] = rec
            if b in ("trainers", "other") and cat == "npc":
                rec["_bucket"], rec["_zone"] = b, z  # filed once it has items (other) or always (trainers)
                if b == "trainers":
                    zone(z).setdefault("trainers", []).append(rec)
                continue
            zone(z).setdefault(b, []).append(rec)
        elif cat in ("item", "recipe"):
            holder = e["holder"]
            rec = flags(e, e["node"])
            if cat == "recipe":
                rec["spell"] = 1
            if holder is not None:
                h = holders.get(holder["n"])
                if h is None:
                    continue
                if h.get("_bucket") == "other" and not h["items"]:
                    zone(h["_zone"]).setdefault("other", []).append(h)
                if rec["id"] not in [x["id"] for x in h["items"]]:
                    h["items"].append(rec)
                continue
            z = num(e["zone"])
            if not z:
                continue
            b = "drops" if e["header"] == "ZONE_DROPS" else "loose"
            zone(z).setdefault(b, []).append(rec)
        elif cat == "quest":
            z = num(e["zone"])
            if z:
                zone(z).setdefault("quests", []).append(flags(e))
        elif cat in ("ach", "exploration"):
            z = num(e["zone"])
            if z:
                zone(z).setdefault("ach" if cat == "ach" else "explore", []).append(num(e["id"]))
        elif cat in ("fp", "faction"):
            z = num(e["zone"])
            if z:
                zone(z).setdefault("fp" if cat == "fp" else "factions", []).append(flags(e))
    for z in out.values():
        for b in list(z):
            for h in z[b]:
                if isinstance(h, dict):
                    h.pop("_bucket", None)
                    h.pop("_zone", None)
    return out


# Flight paths' and chests' names are in ATT's comments too: fp(23, {	-- Orgrimmar, Durotar / o(3239, {	-- Benedict's Chest
FP_OBJ = re.compile(r"\b(fp|o)\((\d+),\s*\{?[ \t]*--[ \t]*([^\n\[]+?)[ \t]*(?:\[[AH]\])?[ \t]*$", re.M)


def node_names(att: pathlib.Path) -> dict:
    """{"fp": {id: name}, "o": {id: name}}, the first seen wins"""
    out = {"fp": {}, "o": {}}
    for path in sorted((att / ".contrib" / ".db" / "forever").rglob("*.lua")):
        for m in FP_OBJ.finditer(path.read_text(encoding="utf-8", errors="replace")):
            out[m.group(1)].setdefault(int(m.group(2)), m.group(3).strip())
    return out


# Secrets (2026-12-03, the user's ask: "All The Things lists Secrets"): ATT's ROOTS.Secrets, hand-written chains such
# as The Dawn Waker, each a header with its steps in order. A step is an object, a creature or an item with ATT's step
# text, where it is (its coordinates' maps, its `maps`, else where its creature `cr` stands) and the items it gives.
STEP_NAME = re.compile(r"\b([oni])\((\d+)\s*,?\s*\{?[ \t]*--[ \t]*([^\n<\[]+?)[ \t]*(?:<[^>\n]*>)?[ \t]*(?:\[[AH]\])?[ \t]*$", re.M)
STEP_SIDE = re.compile(r"^Step\s+\d+\s*\((Alliance|Horde)\)")


def secrets(att: pathlib.Path, roots, npcs: dict, zones: dict) -> dict:
    """{n: {"name", "icon", "desc", "steps": [{"k": o/n/i, "id", "name", "desc", "side", "zones": [uiMap], "items":
    [item]}]}}, numbered 1.. by name. npcs: walk()'s {npc: [x, y, map]}; zones: zone_tree()'s output (a creature without
    coordinates: the zones that list it as a holder)."""
    names: dict = {}
    for path in sorted((att / ".contrib" / ".db" / "forever" / "secrets").rglob("*.lua")):
        for m in STEP_NAME.finditer(path.read_text(encoding="utf-8", errors="replace")):
            names.setdefault((m.group(1), int(m.group(2))), m.group(3).strip())
    held: dict = {}  # npc -> zones that list it as a holder
    for ui, z in zones.items():
        for bucket in ("vendors", "rares", "bosses", "treasures", "other"):
            for h in z.get(bucket, []):
                held.setdefault(h["id"], []).append(int(ui))

    def text(v, key="en"):
        if isinstance(v, str):
            return v
        if v is not None and hasattr(v, "values"):
            t = v[key]
            return t if isinstance(t, str) else None
        return None

    def kids(node):
        out = []
        g = node["groups"]
        if g is not None and hasattr(g, "values"):
            out += [c for c in g.values() if hasattr(c, "values") and c["__f"] is not None]
        for k, v in node.items():  # root(ROOTS.Secrets, { n(...), ... }): the list lands on the node itself
            if isinstance(k, int) and hasattr(v, "values") and v["__f"] is not None:
                out.append(v)
        return out

    found = []
    for root in roots.values():
        if root["__f"] != "root" or magic(root["id"]) != "ROOTS.Secrets":
            continue
        for sec in kids(root):
            head = sec["id"]
            info = head["groups"] if head is not None and hasattr(head, "values") and head["groups"] is not None else head
            name = text(info["text"]) if info is not None else None
            name = name or (text(info["readable"]) if info is not None else None) or magic(head) or "?"
            rec = {"name": name, "icon": num(info["icon"]) if info is not None else None,
                   "desc": (text(info["description"]) if info is not None else None) or "", "steps": []}
            for st in kids(sec):
                kind = st["__f"]
                if kind not in ("o", "n", "i") or not num(st["id"]):
                    continue
                sid = num(st["id"])
                desc = text(st["description"]) or ""
                where = [c[2] for c in coords(st) if c[2]]
                m = st["maps"]
                if m is not None and hasattr(m, "values"):
                    where += [num(x) for x in m.values() if num(x)]
                for cr in ids(st["cr"]) + ids(st["crs"]) + ([sid] if kind == "n" else []):
                    if not where and cr in npcs and npcs[cr][2]:
                        where.append(npcs[cr][2])
                    if not where:
                        where += held.get(cr, [])
                items = [num(c["id"]) for c in kids(st) if c["__f"] == "i" and num(c["id"])]
                side = {"ALLIANCE_ONLY": "A", "HORDE_ONLY": "H"}.get(magic(st["races"]) or "", "")
                ms = STEP_SIDE.match(desc)
                if not side and ms:  # ("Step 4 (Alliance): ..." in ATT's text: no races field on the step)
                    side = "A" if ms.group(1) == "Alliance" else "H"
                rec["steps"].append({"k": kind, "id": sid, "name": names.get((kind, sid), ""), "desc": desc,
                                     "side": side, "zones": sorted(set(where), key=where.index), "items": items})
            if rec["steps"]:
                found.append(rec)
    found.sort(key=lambda r: r["name"])
    return {i + 1: r for i, r in enumerate(found)}


# A profession rank's recipes (2026-12-16, the Elwynn self test: Forever's own trainer recipes, Minor Healing Potion,
# Cerulean Dye ..., had no trainer in our data; classic-db's trainer rows don't know them). ATT's professions/*.lua hold,
# under each rank's header (HEADERS.SpellWithRank, the rank spell), the recipes a trainer of that rank teaches as r(id);
# a specialization's header (a named constant, Armorsmith ...) ends the rank before it and isn't one.
RANK_HEAD = re.compile(r"header\(\s*HEADERS\.SpellWithRank,\s*(\d+)")
RECIPE = re.compile(r"\br\((\d+)")


def rank_recipes(att: pathlib.Path) -> dict:
    """{rank spell: [recipe spells]} from ATT's Forever professions files"""
    out = {}
    for path in sorted((att / ".contrib" / ".db" / "forever" / "professions").glob("*.lua")):
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in RANK_HEAD.finditer(text):
            end = text.find("header(", m.end())
            part = text[m.end(): end if end > 0 else len(text)]
            spells = sorted({int(s) for s in RECIPE.findall(part)} - {int(m.group(1))})
            if spells:
                out.setdefault(int(m.group(1)), [])
                out[int(m.group(1))] = sorted(set(out[int(m.group(1))]) | set(spells))
    return out


def read(att: pathlib.Path, commit: str) -> tuple[dict, dict, dict]:
    """(the att_forever.json object, the walked data, collect's result) for a checkout; the watcher uses it too"""
    got = collect(att)
    data = walk(got["lua"], got["roots"])
    data["names"] = names(att)
    data["beasts"] = beasts(att)
    data["zones"] = zone_tree(got["lua"], got["roots"])
    data["nodeNames"] = node_names(att)
    data["secrets"] = secrets(att, got["roots"], data["npcs"], data["zones"])
    data["ranks"] = rank_recipes(att)  # (2026-12-16)
    out = {"commit": commit, "license": "MIT, (c) AllTheThings WoW Addon, https://github.com/ATTWoWAddon/AllTheThings",
           "failed": got["failed"], **{k: {str(i): v for i, v in sorted(d.items())} for k, d in data.items()}}
    return out, data, got


def main() -> None:
    args = sys.argv[1:]
    att = pathlib.Path(args[args.index("--att") + 1]) if "--att" in args else ATT
    if not (att / ".contrib" / ".db" / "forever").exists():
        sys.exit(__doc__)
    commit = (att.parent / "COMMIT").read_text(encoding="utf-8").strip() if (att.parent / "COMMIT").exists() else "?"
    out, data, got = read(att, commit)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"ATT {commit[:10]}: {len(data['quests']):,} quests ({sum(1 for q in data['quests'].values() if q['giver']):,} "
          f"with a giver), {len(data['vendors']):,} vendors, {len(data['drops']):,} creatures with drops, "
          f"{len(data['rewards']):,} quests with item rewards; {len(got['failed'])} files failed: {OUT}")
    for f in got["failed"][:20]:
        print("  failed:", f)


if __name__ == "__main__":
    main()
