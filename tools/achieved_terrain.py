"""Which zone a world point lies in, from the client's own terrain (2026-12-10, the user's go after the self test put
Gruff Swiftbite in Westfall).

Why: zone maps are rectangles (UiMapAssignment) that overlap at the borders. A spawn there sits in two or three of them,
and neither the client's GetMapPosFromWorldPos nor "the rectangle whose middle is nearest" knows which zone it is in.
The terrain does: every map tile (ADT, 533.33 yards) holds 16 x 16 ground chunks (MCNK, 33.33 yards), and each chunk's
header names its area (AreaTable). An area's top parent is its zone; the zone-type UiMap assigned to that area on that
map is the answer.

    .venv\\Scripts\\python -I achieved_terrain.py [map x y ...]    read (once per client build) and print some points

Reads the installed Forever client through wow-cli's CASC reader (devenv/tools/wowuisim, as achieved_dungeon_art.py
does): each map's WDT (Map.WdtFileDataID) lists its tiles' root ADT file ids (MAID), each root ADT its MCNK chunks.
Kept in out/terrain/<client build>/map<id>.bin (per tile: x, y as bytes, then 256 little-endian uint32 area ids in
chunk order), so a build reads the client once. Tables (AreaTable, UiMap, UiMapAssignment) from wago.tools like
achieved_build_items.zone_rects.

Used by achieved_build_items.creature_zones (a drop's zones, a quest's zones) and spawn_hint (the uiMap written after a
spawn that lies in more than one zone rectangle, "map:x:y@uiMap", which ACHIEVED's Where.Place takes over the client's
guess).
"""
import concurrent.futures
import json
import os
import pathlib
import struct
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
OUT = HERE / "out" / "terrain"
WOW = r"C:\Program Files (x86)\World of Warcraft"
TILE = 1600 / 3  # yards a map tile spans
CHUNKS = 16  # ground chunks a tile side
ZONE_MAPS = (0, 1, 2991)  # the maps with zone-type UiMaps (Eastern Kingdoms, Kalimdor, Forever's 2991)


def client_build() -> str:
    """The installed client's build (the one wow-cli reads), from data/watch_state.json"""
    try:
        return json.loads((HERE / "data" / "watch_state.json").read_text(encoding="utf-8"))["build"]
    except (OSError, ValueError, KeyError):
        return "unknown"


def _chunks(b: bytes):
    i = 0
    while i + 8 <= len(b):
        tag, n = b[i:i + 4][::-1], struct.unpack_from("<I", b, i + 4)[0]
        yield tag, i + 8, n
        i += 8 + n


def tiles_of(wdt: bytes) -> dict:
    """{(tile x, tile y): root ADT file id} from a WDT's MAID (64 x 64 rows of 8 file ids, row = y)"""
    for tag, o, n in _chunks(wdt):
        if tag == b"MAID":
            ids = struct.unpack_from("<%dI" % (n // 4), wdt, o)
            return {(k % 64, k // 64): ids[k * 8] for k in range(min(4096, len(ids) // 8)) if ids[k * 8]}
    return {}


def areas_of(adt: bytes) -> list:
    """the 256 chunk area ids of a root ADT, index = chunk y * 16 + chunk x (MCNK IndexY, IndexX)"""
    out = [0] * (CHUNKS * CHUNKS)
    for tag, o, n in _chunks(adt):
        if tag == b"MCNK" and n >= 0x38:
            ix, iy = struct.unpack_from("<II", adt, o + 4)
            if ix < CHUNKS and iy < CHUNKS:
                out[iy * CHUNKS + ix] = struct.unpack_from("<I", adt, o + 0x34)[0]
    return out


class Client:
    """wow-cli's CASC reader on the installed client: a file's bytes by its file data id"""
    def __init__(self):
        found = sorted((HERE / "tools" / "wowuisim").glob("*/wow-cli.exe"))
        if not found:
            sys.exit("wow-cli not found under devenv/tools/wowuisim/ (see devenv/README.md)")
        self.exe = found[-1]
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="achieved_terrain_"))
        self.env = dict(os.environ, WOW_INSTALL_PATH=WOW, WOW_SIM_NO_SOUND="1")

    def read(self, fid: int) -> bytes:
        out = self.tmp / f"{fid}.bin"
        subprocess.run([str(self.exe), "--allow-ui-version-mismatch", "casc", "extract-fdid", str(fid), str(out)],
                       cwd=self.exe.parent, env=self.env, capture_output=True, timeout=300)
        try:
            return out.read_bytes()
        except OSError:
            return b""
        finally:
            out.unlink(missing_ok=True)

    def close(self):
        try:
            self.tmp.rmdir()
        except OSError:
            pass


def _save(path: pathlib.Path, grid: dict):
    with path.open("wb") as f:
        for (tx, ty), areas in sorted(grid.items()):
            f.write(struct.pack("<BB256I", tx, ty, *areas))


def _load(path: pathlib.Path) -> dict:
    b, grid, size = path.read_bytes(), {}, 2 + 4 * CHUNKS * CHUNKS
    for o in range(0, len(b) - size + 1, size):
        tx, ty = b[o], b[o + 1]
        grid[(tx, ty)] = list(struct.unpack_from("<256I", b, o + 2))
    return grid


def read_map(map_id: int, wdt_fid: int, build: str, client=None) -> dict:
    """{(tile x, tile y): [256 area ids]} of one map, from the cache or the client"""
    path = OUT / build / f"map{map_id}.bin"
    if path.exists():
        return _load(path)
    own = client is None
    client = client or Client()
    try:
        tiles = tiles_of(client.read(wdt_fid))
        if not tiles:
            raise RuntimeError(f"map {map_id}: no tiles in WDT {wdt_fid} (is the client installed?)")
        keys = sorted(tiles)
        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            got = list(pool.map(lambda k: client.read(tiles[k]), keys))
        grid = {k: areas_of(b) for k, b in zip(keys, got) if b}
        missing = len(keys) - len(grid)
        if missing > len(keys) // 10:
            raise RuntimeError(f"map {map_id}: {missing} of {len(keys)} tiles unread")
    finally:
        if own:
            client.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    _save(path, grid)
    return grid


class Terrain:
    """zone(map, x, y) -> the zone-type uiMap the ground there belongs to, or None (no tile, no area, an area no zone
    map is assigned to). indoor: [(map, x0, x1, y0, y1, uiMap)] of the zones no ground chunk names (Ironforge and
    Undercity are buildings: the ground there says Dun Morogh and Tirisfal Glades): inside one's rectangle it wins."""
    def __init__(self, grids: dict, parent: dict, zone_ui: dict, indoor=()):
        self.grids, self.parent, self.zone_ui, self.indoor = grids, parent, zone_ui, list(indoor)

    def area(self, map_id: int, x: float, y: float):
        grid = self.grids.get(map_id)
        if grid is None:
            return None
        fx, fy = 32 - y / TILE, 32 - x / TILE  # tile x runs along the world's -y, tile y along -x
        tx, ty = int(fx // 1), int(fy // 1)
        areas = grid.get((tx, ty))
        if areas is None:
            return None
        cx, cy = min(CHUNKS - 1, int((fx - tx) * CHUNKS)), min(CHUNKS - 1, int((fy - ty) * CHUNKS))
        return areas[cy * CHUNKS + cx] or None

    def zone(self, map_id: int, x: float, y: float):
        for m, x0, x1, y0, y1, ui in self.indoor:
            if m == map_id and x0 <= x <= x1 and y0 <= y <= y1:
                return ui
        return self.ground(map_id, x, y)

    def ground(self, map_id: int, x: float, y: float):
        """the zone of the ground chunk alone"""
        return self.ground_of_area(map_id, self.area(map_id, x, y))

    def ground_of_area(self, map_id: int, a):
        seen = set()
        while a and a not in seen:  # the area, then its parents, until one has a zone map on this map
            ui = self.zone_ui.get((map_id, a))
            if ui:
                return ui
            seen.add(a)
            a = self.parent.get(a)
        return None


def load(table_build: str, build: str = None, maps=ZONE_MAPS):
    """The terrain of the zone maps; None when the client or the tables can't be read (the build goes on without)"""
    import achieved_dbcache as dbcache
    build = build or client_build()
    try:
        area_rows = dbcache.shipped("AreaTable", table_build)
        kinds = {k: str(r["Type"]) for k, r in dbcache.shipped("UiMap", table_build).items()}
        assign = dbcache.shipped("UiMapAssignment", table_build)
        wdts = {k: int(r["WdtFileDataID"] or 0) for k, r in dbcache.shipped("Map", table_build).items()}
    except Exception as e:  # offline, not cached
        print(f"No tables for the terrain ({e}): zones by rectangles only", file=sys.stderr)
        return None
    parent = {k: int(r["ParentAreaID"] or 0) for k, r in area_rows.items()}
    zone_ui, rect = {}, {}
    for r in assign.values():
        ui, a = int(r["UiMapID"]), int(r["AreaID"] or 0)
        if kinds.get(ui) == "3" and a and str(r["WMOGroupID"]) == "0":
            zone_ui.setdefault((int(r["MapID"]), a), ui)
            if str(r["OrderIndex"]) == "0":
                x0, y0, x1, y1 = (float(r[k]) for k in ("Region_0", "Region_1", "Region_3", "Region_4"))
                rect[ui] = (int(r["MapID"]), min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1), ui)
    grids = {}
    client = None
    try:
        for m in maps:
            if not wdts.get(m):
                continue
            if not (OUT / build / f"map{m}.bin").exists() and client is None:
                client = Client()
            grids[m] = read_map(m, wdts[m], build, client)
    except (RuntimeError, OSError, subprocess.SubprocessError, SystemExit) as e:
        print(f"Terrain not read ({e}): zones by rectangles only", file=sys.stderr)
        return None
    finally:
        if client:
            client.close()
    t = Terrain(grids, parent, zone_ui)
    # the zones whose area no ground chunk of their map names: buildings (Ironforge, Undercity), smallest first
    named = set()
    for m, grid in grids.items():
        for a in {a for areas in grid.values() for a in areas if a}:
            named.add((m, t.zone_ui.get((m, a)) or t.ground_of_area(m, a)))
    t.indoor = sorted((rect[ui] for (m, a), ui in zone_ui.items() if m in grids and (m, ui) not in named and ui in rect),
                      key=lambda z: (z[2] - z[1]) * (z[4] - z[3]))
    return t


def main():
    import achieved_build_items as items
    t = load(items.ZONE_BUILD)
    if t is None:
        sys.exit(1)
    print({m: len(g) for m, g in t.grids.items()}, "tiles")
    args = [float(a) for a in sys.argv[1:]]
    for i in range(0, len(args) - 2, 3):
        m, x, y = int(args[i]), args[i + 1], args[i + 2]
        print(m, x, y, "area", t.area(m, x, y), "zone", t.zone(m, x, y))


if __name__ == "__main__":
    main()
