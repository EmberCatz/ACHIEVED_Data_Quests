"""The field lists of every ACHIEVED data domain: the one place they are written down (2026-11-20).

The build scripts (achieved_build_items.py, _loot.py, _quests.py) write each domain's `fields = { ... }` line from
here, and the scripts that read a built record back by position take its width from here. The addon itself
(ACHIEVED/Core/Data.lua) reads the list from the `fields` line of each Data.lua, so this file is also what Lua sees:
modules then read a record's fields by name (`rec.dropsBy`).

Rules:
- A new field only goes at the END of its domain's list. Data parts of one domain may differ by trailing fields
  (Core/Data.lua keeps the longer list; shorter records decode with the rest nil); a field in the middle shifts every
  record. tests_achieved/test_schema.py checks that each list extends what the shipped Data.lua files hold.
- Types: s string, n number, b 0/1 (Core/Data.lua's decoder).
- Changing a list here changes the build output: rebuild, test, then copy over the data addon as usual.
"""

DOMAINS: dict[str, tuple[str, ...]] = {
    # ACHIEVED_Data_Items (achieved_build_items.py)
    "gear": ("class:n", "subclass:n", "slot:n", "quality:n", "ilvl:n", "req:n", "classes:n", "races:n", "bonding:n",
             "set:n", "armor:n", "dps:n", "speed:n", "stats:s", "forever:b", "name:s",
             "de:n",  # (2026-12-11, 2.7: the disenchant table, a `disenchant` record)
             "rand:n"),  # (2026-12-12, 2.7: the random suffixes it can roll, a `suffixpool` record)
    "itemsrc": ("drops:s", "dropN:n", "world:b", "vendors:s", "quests:s", "objects:s", "objectN:n", "containers:s",
                "pickpocket:s", "starts:n", "dropsBy:s", "rep:s", "zones:s", "only:n",
                # (2026-12-09) ATT's ways without a vendor, quest or creature, comma-joined codes (achieved_att_read
                # way_of: "bm", "promo:EPIC_EDITION", "mail:FEAST_OF_WINTER_VEIL", "event:...", "reward:<map id>")
                "ways:s"),
    "classic": ("none:s",),  # records empty: the id lists sit in its `ids` index
    # (2026-12-10) display: the beast's first non-zero DisplayId1-4 (classic-db creature_template), for its model on the
    # Hunter pets page (SetDisplayInfo needs no server answer; SetCreature drew nothing for beasts the client never met)
    "tame": ("family:n", "minLevel:n", "maxLevel:n", "rank:n", "name:s", "speed:n", "teaches:s", "zone:n", "display:n"),
    "cooking": ("item:n", "skill:n", "source:n", "reagents:s", "name:s", "level:n", "bonus:s", "focus:n", "tools:s",
                "yellow:n", "green:n", "grey:n", "yield:s", "cost:n"),
    "recipe": ("skill:n", "req:n", "source:n", "item:n", "name:s", "reagents:s", "kind:s", "slot:n", "spec:n",
               "focus:n", "tools:s", "level:n", "quality:n", "yellow:n", "green:n", "grey:n",
               # (2026-12-11, data_implementation.md step 4; also cooking's last two) how many it makes ("3", or "2-4"
               # when random; empty = one) and the trainer's cost in copper (ForeverDB's Recipes.lua)
               "yield:s", "cost:n"),
    "npcpos": ("name:s", "spawns:s", "side:s", "type:n", "rank:n", "level:s", "respawn:s"),
    # (2026-12-10, the user's ask: where every creature roams) what npcpos' two or three spawns leave out, for the panel
    # map, the nearest spawn and waypoints (Core/Where.lua; achieved_build_items.npc_roam): more = every other classic-db
    # spawn ("map:x:y;...", one within ROAM_NEAR yards of a kept one left out); wander = how far it strays from its
    # spawn in yards (classic-db's spawndist, when at least half its spawns wander); paths = its patrol routes
    # ("map:x,y x,y ...;...", creature_movement / _template, simplified to ROAM_PATH_TOL yards; walked in a loop);
    # seen = the spots ForeverDB's players saw it in Forever (rares, world coordinates); pool = how many of its spots
    # hold it at once (ForeverDB's poolLimit, else classic-db's pool_template max_limit; nil = all)
    "npcroam": ("more:s", "wander:n", "paths:s", "seen:s", "pool:n"),
    "trainer": ("npcs:s",),
    # (2026-11-22) the craft spells each trainer teaches (npc_trainer + its template): Current Zone lists them per trainer
    # (2026-12-11, the user's ask: the trainer's face beside its profession icon) display: as qnpc's (the first non-zero
    # DisplayId1-4 of classic-db's creature_template); a profession trainer with no recipes gets a record of display only
    "teach": ("spells:s", "display:n"),
    # (2026-11-22) instance entrances: instance Map id -> its name, the zones (uiMaps) ATT places its entrance in, and the
    # world positions of its entrance triggers ("continent:x:y;...", npcpos' spawn format; placed in game by Where.Place)
    "entrance": ("name:s", "zones:s", "spots:s"),
    # (2026-11-24) what kind of vendor an NPC is (achieved_vendor_types.KINDS) and whether it repairs: the mini list's
    # second icon on a vendor; and the professions whose recipes it sells (skill lines, most first)
    "vendor": ("kind:s", "repair:b", "lines:s"),
    # (2026-11-25) weapon masters: the weapon skills each teaches, "skill spell:cost in copper,..." (Current Zone, mini list)
    "weapon": ("skills:s",),
    # (2026-12-08) warlock Grimoires: the spell each teaches, the demon learning it (imp, voidwalker, succubus, felhunter;
    # warlock = the warlock's own spell), the spell's name and rank number
    "grimoire": ("spell:n", "demon:s", "name:s", "rank:n"),
    # (2026-12-08) what trainers teach besides recipes and weapon skills, by learned spell: trainer kind (class, riding,
    # profession, pet), the trainer's class id, the skill line and level a row needs, name, rank, the trainers (IdSet body)
    "trainspell": ("kind:s", "class:n", "skill:n", "level:n", "name:s", "rank:s", "trainers:s"),
    # (2026-12-17) Beast Training's ranks by the hunter's teaching spell (the one IsPlayerSpell knows): the ability's English
    # name, rank, the pet's ability spell, the pet level it needs, training points, how it's learned: start (comes with
    # Beast Training), trainer (a pet trainer: trainspell's kind "pet"), tame (from a tamed beast that knows it)
    "beasttrain": ("name:s", "rank:n", "spell:n", "level:n", "cost:n", "how:s"),
    # (2026-11-25) world events and holidays: ACHIEVED's key for the event, the creatures only it spawns, its quests
    "event": ("key:s", "npcs:s", "quests:s"),
    "petfamily": ("name:s", "diet:s", "abilities:s", "spec:s", "mods:s", "ranks:s"),
    # past (2026-12-09): ATT's Classic history of an item nobody names a source for, a code from a closed set (the build's
    # PAST_CODE: "nyi", "removed:1.4.0", "added:2.0.1"), worded by the addon
    "collect": ("kind:s", "item:n", "source:s", "why:s", "past:s"),
    "titlehow": ("name:s", "how:s"),
    # (2026-12-09) hand-written "How to get it" notes for companions, mounts and toys whose way in takes several steps,
    # by item: our own words in English and German, written from facts in our data (devenv/data/howto_notes.json,
    # each note's fact ids checked by achieved_howto.load_notes; ACHIEVED/docs/PLAN.md section 3)
    "howto": ("en:s", "de:s"),
    # (2026-12-10, the user's ask: vendor prices) from the client's item table (ItemSparse, Forever's hotfixes laid
    # over; achieved_dbcache.client_items): copper a vendor pays for one; copper a vendor charges for `count` of them
    # (before any reputation discount), only for items some vendor sells (itemsrc `vendors`); count 1 is left out
    "price": ("sell:n", "buy:n", "count:n"),
    "camp": ("skill:n", "req:n", "source:n", "item:n", "name:s", "reagents:s", "kind:s", "slot:n", "spec:n",
             "focus:n", "tools:s", "level:n", "quality:n", "yellow:n", "green:n", "grey:n", "tier:n", "fx:s", "kit:n"),
    "favor": ("name:s", "side:s", "prof:n", "items:s"),
    "favorcrate": ("favor:n", "fill:s", "level:n"),
    "untame": ("family:n", "minLevel:n", "maxLevel:n", "rank:n", "name:s", "display:n"),  # (display: as tame's)
    # AllTheThings' zone tree per uiMap (2026-11-20, Current Zone's Completion view; achieved_build_items.zone_records)
    "zone": ("quests:s", "vendors:s", "rares:s", "bosses:s", "treasures:s", "drops:s", "other:s", "trainers:s",
             "ach:s", "explore:s", "fp:s", "factions:s", "names:s",
             # (2026-12-03) quests given elsewhere that send you here (ATT's quest `maps`), tokens as `quests`
             "visits:s"),
    # (2026-12-03) ATT's Secrets (hand-written chains): name, icon (file id), ATT's text, the steps in order joined by
    # "^", each "<o|n|i><id>~<uiMaps ,>~<items ,>~<A|H|>~<name>~<ATT's step text>"
    "secret": ("name:s", "icon:n", "desc:s", "steps:s"),
    # ACHIEVED_Data_Loot (achieved_build_loot.py)
    "loot": ("drops:s", "quest:s", "refs:s", "refRolls:s", "skin:s", "skinRefs:s", "fdbK:s", "fdbN:s", "fdbQ:s",
             "fdbS:s"),
    # (2026-12-03) Forever Drop Tables' shared counts (CC BY-SA 4.0, its own file DropTables.lua): looted corpses,
    # and per item the corpses that held it (achieved_droptables.py)
    "dtdrops": ("opened:n", "drops:s"),
    "lootref": ("drops:s", "quest:s", "refs:s", "refRolls:s"),
    "fishing": ("skill:n", "drops:s", "quest:s", "refs:s", "refRolls:s"),
    "dungeon": ("name:s", "levelMin:n", "levelMax:n", "players:n", "bosses:s",
                # (2026-11-29, the Journal: achieved_dungeons.py) Classic's encounter ids, the lore, the entrance, who
                # drops what is the dungeon's own, its quests, floors, where its bosses stand, pictures; closed: not in Forever
                "classic:s", "lore:s", "entry:s", "holders:s", "names:s", "wings:s", "quests:s", "floors:s", "spots:s",
                "art:s", "faces:s", "closed:b",
                # (2026-12-11, data_implementation.md step 6) the rares inside it (ForeverDB's Rares.lua rareByInst)
                "rares:s"),
    # ACHIEVED_Data_Quests (achieved_build_quests.py)
    "quest": ("name:s", "level:n", "requiredLevel:n", "zone:n", "races:n", "classes:n", "special:n", "nextQuest:n",
              "preSingle:s", "preGroup:s", "startNpcs:s", "startObjects:s", "startItems:s", "endNpcs:s", "endObjects:s",
              "objectives:s", "kills:s", "startZones:s", "kind:n",
              # (2026-11-29, the quest panel and the card maps; achieved_quest_facts.py) what it asks for: items and
              # objects "id:count,..."; what it gives: choose one / all of "item:count,...", what ATT lists beyond
              # Classic's ("item,item"), copper (negative: it costs that), full XP, reputation "faction:points,...", the
              # spell it teaches; Classic's quest type (1 group, 41 PvP, 62 raid, 81 dungeon), the time limit (seconds),
              # "skill line:value", "faction:standing points needed"; where it starts, ends and is done in Forever
              # (ForeverDB's base-36 spots; spots = "objective=spot,spot;...")
              "need:s", "objects:s", "choice:s", "reward:s", "more:s", "money:n", "xp:n", "rep:s", "spell:n", "type:n",
              "time:n", "skill:s", "minRep:s", "at:s", "to:s", "spots:s",
              # (2026-12-11, data_implementation.md step 2) the same quest under another number (ForeverDB's qfTwin,
              # both ways): done under one is done under both, and the pair counts once
              "twin:n",
              # (2026-12-11, step 5) where an objective that only names an NPC happens, guessed from that NPC's spot
              # (ForeverDB's qfInfer): "objective=spot,spot;..." as spots, only for objectives spots lacks
              "infer:s",
              # (2026-12-12, 2.9) classic-db's ExclusiveGroup: the other quests doing this one closes (a positive
              # group), the others needed with it before the group's next quest (a negative one); IdSet bodies
              "exclusive:s", "together:s",
              # (2026-12-14, the user's ask; achieved_quest_crumbs.py) a breadcrumb: the quests it leads to ("id,id"), it
              # can't be taken once one of them is; why not to skip this one ("i<item>" / "s<spell>" only it gives,
              # "q<quest>" that Classic's data says needs it); the quest you must be on to take this one
              "crumb:s", "keep:s", "during:n",
              # (2026-12-14) the quests that close this one ("id,id": you can do one of them); 1 when it, or a quest only
              # it opens, gives something the others don't
              "closedBy:s", "unique:b",
              # (2026-12-15, the user: Craftsman's Writs among the zone quests) the profession ATT files a quest under
              # though it doesn't need it (its skill line: anyone can fulfil a writ), for sorting only; `skill` is what
              # a quest needs
              "prof:n"),
    # (2026-11-22) Library Books: the book item that starts the quest, the zones it is found in, how many books a
    # milestone quest needs, its side
    "qbook": ("item:n", "zones:s", "need:n", "side:s"),
    "qchain": ("name:s", "why:s", "quests:s", "start:s"),
    # (2026-11-29) spawns: npcpos' format ("map:x:y;...", world coordinates), so the page places givers, turn-ins and
    # targets without ACHIEVED_Data_Items
    # (2026-12-08, the mini list's quest givers) display: classic-db's creature_template ModelId1 (the first non-zero
    # of ModelId1-4), a CreatureDisplayInfo id for SetPortraitTextureFromCreatureDisplayID
    # (2026-12-09) side: "H" / "A" for a turn-in ForeverDB's players saw one side use (achieved_fdb_read.turnins: a
    # quest handed in at a Horde and an Alliance NPC keeps both), so the panel marks each and the map picks yours
    "qnpc": ("name:s", "spawns:s", "display:n", "side:s"),
    "qobject": ("name:s", "spawns:s"),
    # (2026-12-09, achieved_quest_mech.py) how a quest's item comes about: what it is made from ("item:count,..."), the
    # creatures using it summons, the objects it is used at, the creatures it is used on
    "qitem": ("parts:s", "summons:s", "useAt:s", "useOn:s"),
    # (2026-12-11, data_implementation.md 2.1) what an item is used for, turned round at build time
    # (achieved_item_use.py; each an IdSet body): Data_Items' craft spells using it as a reagent or a tool, the recipes it
    # teaches, what its container holds, the Favor crates it fills, the spells that make it; Data_Quests' quests that
    # need it, quests it starts, quest items made from it; Data_Loot's instances whose own loot lists it
    "itemuse": ("reagent:s", "tool:s", "teaches:s", "contents:s", "crates:s", "crafted:s"),
    "qitemuse": ("needed:s", "starts:s", "partOf:s"),
    "lootuse": ("dungeons:s",),
    # (2026-12-11, data_implementation.md 2.2) every item's name for the Database's search, from the client's item table
    # (English); German where it differs, in Data_Items' Names_deDE.lua, which only a German ACHIEVED runs
    "iname": ("name:s",),
    # (2026-12-11, data_implementation.md 2.7) a disenchant table: "item:chance:min:max,..." (hundredths of a percent)
    "disenchant": ("items:s",),
    "inamede": ("name:s",),
    # (2026-12-12, data_implementation.md 2.7) random suffixes ("of the Bear") from Forever's client: a pool = the bonus
    # lists an item can roll (an IdSet body; gear's `rand` names the pool); a list = its suffix's name, its stats
    # ("stat:share,...", the share of the item's stat budget in 1/10000) and the German name
    "suffixpool": ("lists:s",),
    "suffix": ("name:s", "stats:s", "de:s"),
    # (2026-12-12, data_implementation.md 2.9, achieved_npc_use.py) the Database's creature, object and quest pages:
    # what a creature sells, has in its pockets, gives for a kill ("faction:value:max[:side]"), the class it trains;
    # what an object holds ("gap=chance", thousandths of a percent) and how many items in all; every creature's name
    # npcpos lacks; the quests a creature or object gives, takes, or asks you to kill or use
    "npcuse": ("sells:s", "pickpocket:s", "rep:s", "trains:n"),
    "objuse": ("items:s", "itemN:n"),
    "cname": ("name:s",),
    "repkill": ("npcs:s",),  # (a faction: the creatures whose kill gives it reputation, for Progress)
    "qnpcuse": ("starts:s", "ends:s", "kills:s"),
    "qobjuse": ("starts:s", "ends:s", "objects:s"),
}

# which data addon holds which domains (the test reads their Data.lua)
ADDONS: dict[str, tuple[str, ...]] = {
    "ACHIEVED_Data_Items": ("gear", "itemsrc", "classic", "tame", "cooking", "recipe", "npcpos", "trainer", "petfamily",
                            "collect", "titlehow", "camp", "favor", "favorcrate", "untame", "zone", "teach", "entrance",
                            "vendor", "weapon", "event", "secret", "grimoire", "trainspell", "howto", "npcroam", "price",
                            "itemuse", "iname", "inamede", "disenchant", "suffixpool", "suffix", "npcuse", "objuse", "cname", "repkill",
                            "beasttrain"),
    "ACHIEVED_Data_Loot": ("loot", "lootref", "fishing", "dungeon", "lootuse", "dtdrops"),
    "ACHIEVED_Data_Quests": ("quest", "qchain", "qnpc", "qobject", "qbook", "qitem", "qitemuse", "qnpcuse", "qobjuse"),
}


# (2026-12-09, the user's ask) how a data addon shows in the game's addon list: ACHIEVED's icon (its own Media/Icon,
# ACHIEVED is a dependency) and ACHIEVED's title colour. The build scripts write their TOC's first lines with these;
# achieved_devbuild.py points the icon at ACHIEVEDdev's folder for the dev build.
TITLE_COLOUR = "|cffb48cffACHIEVED|r"
ICON = "Interface\\AddOns\\ACHIEVED\\Media\\Icon"


def toc_title(what: str) -> str:
    """A data addon's Title and IconTexture lines: `what` is the part after "ACHIEVED data: "."""
    return f"## Title: {TITLE_COLOUR} data: {what}\n## IconTexture: {ICON}\n"


def fields(domain: str) -> tuple[str, ...]:
    return DOMAINS[domain]


def width(domain: str) -> int:
    """How many fields a record of the domain has (for padding a split record)."""
    return len(DOMAINS[domain])


def index(domain: str, name: str) -> int:
    """A field's position in the record (0-based), by its name without the type."""
    return [f.split(":")[0] for f in DOMAINS[domain]].index(name)


def fields_line(domain: str) -> str:
    """The Data.lua line: '\\tfields = { "a:s", "b:n" },'"""
    return "\tfields = { " + ", ".join(f'"{f}"' for f in DOMAINS[domain]) + " },"


def head(domain: str) -> list[str]:
    """The lines that open a domain in Data.lua, up to its `records = {`."""
    return [f'ACHIEVED:AddData("{domain}", {{', "\tformat = 1,", fields_line(domain), "\trecords = {"]
