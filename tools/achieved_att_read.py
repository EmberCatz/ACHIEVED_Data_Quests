"""Read AllTheThings' Forever source data into plain JSON (step 3 of ACHIEVED/PLAN.md, 2026-11-18).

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


def collect(att: pathlib.Path) -> dict:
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
    return {"lua": lua, "roots": g.ROOTS, "failed": failed}


WALKER = r"""
function SANDBOX_WALK(roots)
    local seen, quests, npcs, items = {}, {}, {}, {}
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
            if f == "root" and hdr(id) then ctx = copy(ctx, "root", hdr(id)) end
            if f == "prof" and (hdr(id) or num(id)) then ctx = copy(ctx, "prof", hdr(id) or id) end
            if f == "applyevent" and hdr(id) then ctx = copy(ctx, "event", hdr(id)) end
            if f == "m" and num(id) then ctx = push(ctx, id) end
            if f == "n" and hdr(id) then ctx = copy(ctx, "header", hdr(id)) end
            if f == "n" and named(id) then ctx = copy(ctx, "named", named(id)) end
            -- aqd / hqd: the Alliance's and the Horde's version (givers only; their coords would pick one side's zone)
            local side = {}
            for _, k in ipairs({ "aqd", "hqd" }) do
                local d = rawget(t, k)
                if type(d) == "table" and num(rawget(d, "qg")) then side[#side + 1] = rawget(d, "qg") end
            end
            if #side > 0 then ctx = copy(ctx, "sideqg", side) end
            if f == "q" and num(id) then
                quests[#quests + 1] = { node = t, map = ctx.map, header = ctx.header, maps = ctx.maps, inst = ctx.inst,
                    root = ctx.root, prof = ctx.prof, event = ctx.event, named = ctx.named, sideqg = ctx.sideqg }
                ctx = copy(ctx, "quest", id) ctx.npc = nil ctx.obj = nil
            elseif f == "n" and num(id) then
                npcs[#npcs + 1] = { node = t, map = ctx.map, header = ctx.header }
                ctx = copy(ctx, "npc", id) ctx.quest = nil ctx.obj = nil
            elseif f == "o" and num(id) then
                ctx = copy(ctx, "obj", id) ctx.npc = nil ctx.quest = nil
            elseif f == "i" and num(id) then
                items[#items + 1] = { item = id, npc = ctx.npc, quest = ctx.quest, obj = ctx.obj, header = ctx.header, map = ctx.map }
            end
        end
        for k, v in pairs(t) do
            if type(v) == "table" and k ~= "__args" then visit(v, ctx) end
        end
        local args = rawget(t, "__args")
        if type(args) == "table" then for _, v in pairs(args) do visit(v, ctx) end end
    end
    visit(roots, {})
    return quests, npcs, items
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
    q_list, n_list, i_list = lua.globals().SANDBOX_WALK(roots)
    quests, vendors, drops, rewards, npcs = {}, {}, {}, {}, {}
    for r in q_list.values():
        node = r["node"]
        q = num(node["id"])
        rec = quests.setdefault(q, {"giver": [], "coords": [], "level": None, "races": None, "pre": [], "map": num(r["map"])})
        own = ids(node["qg"]) + ids(node["qgs"])
        rec["giver"] = sorted(set(rec["giver"]) | set(own or ids(r["sideqg"])))
        if num(node["sourceQuestNumRequired"]):  # "any N of" the list: kept apart (our preGroup means all of them)
            rec["preNum"] = num(node["sourceQuestNumRequired"])
        rec["coords"] += [c for c in coords(node) if c not in rec["coords"]]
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
    for r in n_list.values():
        node = r["node"]
        for c in coords(node)[:1]:
            npcs.setdefault(num(node["id"]), c)
    for r in i_list.values():
        item = num(r["item"])
        if num(r["quest"]):
            rewards.setdefault(num(r["quest"]), set()).add(item)
        elif num(r["npc"]):
            (vendors if r["header"] == "VENDORS" else drops).setdefault(num(r["npc"]), set()).add(item)
    return {"quests": quests, "vendors": {k: sorted(v) for k, v in vendors.items()},
            "drops": {k: sorted(v) for k, v in drops.items()}, "rewards": {k: sorted(v) for k, v in rewards.items()},
            "npcs": npcs}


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


def read(att: pathlib.Path, commit: str) -> tuple[dict, dict, dict]:
    """(the att_forever.json object, the walked data, collect's result) for a checkout; the watcher uses it too"""
    got = collect(att)
    data = walk(got["lua"], got["roots"])
    data["names"] = names(att)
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
