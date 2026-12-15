# ACHIEVED_Data_Quests

ACHIEVED's own quest dataset for its Quests page: every Classic quest with its zone, levels, race and class limits,
who starts and ends it, which quests come before it, its objectives and the creatures it asks you to kill (the
Bestiary credits those for quests you did before installing ACHIEVED). With it, the Quests page works without
Questie. When Questie is installed, ACHIEVED still uses this data first and takes from Questie only the quests this
data doesn't have (Forever's own). It is an optional, load-on-demand data addon: nothing loads until you open the
Quests page.

## Where the data comes from

[CMaNGOS classic-db](https://github.com/cmangos/classic-db), commit `de2fcb33cb7339ed5b69c3aea59e1862c4b46336`
(2026-12-09) with every update applied the way CMaNGOS's `InstallFullDB.sh` does (since 2026-12-10, devenv's
`tools/achieved_classicdb.py`: the `Full_DB/ClassicDB_1_12_1_z2815.sql.gz` release, `Updates/`, `Updates/Instances/`,
`ACID/acid_classic.sql`, and from the [CMaNGOS core](https://github.com/cmangos/mangos-classic) (GPL-2.0 or later)
its world database updates, DBC tables and `scriptdev2.sql`; before that the release alone): the tables `quest_template`, `creature_questrelation`,
`creature_involvedrelation`, `gameobject_questrelation`, `gameobject_involvedrelation`, `item_template` (items that
start quests), `creature_template` and `gameobject_template` (names of quest givers).

These are **Classic's** values (4,160 quests that someone can start). WoW: Forever added quests and may have changed
some, so ACHIEVED labels them "Classic data". Quest names are English; ACHIEVED shows the game's own title, in your
language, whenever the client knows the quest.

Since 2026-11-18 it also ships which quest ids **Forever's server never answered for** (`indexes.forever.silent`,
1,866 ids, 631 of them Classic quests listed here: Naxxramas, Ahn'Qiraj, Zul'Gurub, Silithus, the AQ war effort,
events). ACHIEVED's own `/achieved probe quests` asked the server for each one (`tools/forever_quests.json`); the Quests
page leaves them out unless you've done one or have it in your log. A rebuild after the next probe updates the list.

Since 2026-12-15 also **Season of Discovery's quests no source names** (`indexes.forever.leftover`, 1,045 ids, e.g.
the Duskwood Missions of the Nightmare Incursions): the ones its client had and Classic didn't
(`tools/sod_quests.json`, `tools/achieved_leftovers.py`) that neither this data, AllTheThings, warcraft.wiki.gg nor
ForeverDB's players name. QuestieDB carries them; the Quests page leaves them out like the silent ones.

Since 2026-11-22, for ACHIEVED's Current Zone page: `quest` fields `startZones` (the zones, as uiMaps, where the
quest's givers stand: classic-db's creature and gameobject spawns placed by the client's terrain since 2026-12-10
(`tools/achieved_terrain.py`, as in ACHIEVED_Data_Items; `qnpc` / `qobject` spots in two or more zone rectangles carry
their zone, `0:-9931:573@1429`), before that in the client's zone rectangles, else
AllTheThings' coordinates) and `kind` (1 dungeon, 2 raid, 3 PvP: the client's Map.InstanceType of the quest's zone,
QuestSort Battlegrounds, quest type 41); and `qbook`, Forever's Library Books from AllTheThings: each book quest's book
item and the zones it is found in, and how many books each milestone quest needs.

Since 2026-11-29 each record also says what the quest asks for (items, objects), what it gives (items, money,
experience, reputation), what it needs (skill, reputation) and where it starts, ends and is done. Classic's numbers are
corrected where Forever differs (`tools/achieved_quest_facts.py`): the quest's level, its title (the server's), its
text and the counts in it, and givers that moved; `indexes.forever.changed` lists the Classic quests Forever changed.
Since 2026-12-11 the last `quest` field `twin` names the same quest under another number (ForeverDB's `qfTwin`: same
title, level, giver, ender and text; made both ways, 20 quests, listed in `indexes.forever.twins`): done under one is
done under both, and ACHIEVED counts the pair once. After it, `infer` (2026-12-11): where an objective that only
names an NPC happens, guessed by ForeverDB from that NPC's place (its `qfInfer`), in `spots`' form and only for
objectives `spots` has no place for (286 quests). ACHIEVED shows these fainter, as guesses.
Experience measured by players (`forever.xp`) and the places (`forever.seen`) are ForeverDB.net's; the rest of the
experience is Classic's. Givers, turn-ins and targets carry their spawns (`qnpc`, `qobject`); since 2026-12-08 each creature in `qnpc` also
carries its model (`display`, classic-db's `creature_template.ModelId1`, the first of ModelId1-4 that's set: 2,386 of
2,793; Forever's own creatures have none) for the quest givers' faces in ACHIEVED's mini list. Since 2026-12-09 a
quest that ForeverDB's players have handed in at a Horde NPC and at an Alliance NPC (ForeverDB keeps only the latest
one; every ForeverDB version since 0.65.0 is read for this) lists both turn-ins, and `qnpc` gives each of those NPCs
its `side` ("H" / "A"; 8 creatures). Also since 2026-12-09 Forever's "Camping 101: <profession>" quests (87) carry
their profession's skill line in `skill` (neither source gives one; derived from the title), so ACHIEVED's Character
mode counts only the professions you learned.

Since 2026-12-11 `qitemuse` turns the quests round per item (`tools/achieved_item_use.py`): the quests that need it, the quests it starts and the quest items made from it (3,046 items, about 0.06 MB).

Since 2026-12-12 `qnpcuse` and `qobjuse` turn the quests round per creature and per game object (`tools/achieved_npc_use.py`): the quests it gives, takes, or asks you to kill or use (2,863 creatures, 385 objects). The quest's last two fields, `exclusive` and `together`, are classic-db's ExclusiveGroup: the other quests doing it closes, and the others needed with it before the group's next quest (360 quests).

Since 2026-12-14 the last three `quest` fields are `crumb` (a breadcrumb quest: the quests it leads to; 233 quests, from classic-db's BreadcrumbForQuestId and AllTheThings' `isBreadcrumb`), `keep` (why not to skip it: an item or spell only it gives, or a quest that needs it in classic-db) and `during` (the quest you must be on to take this one, classic-db's negative PrevQuestId; 45 quests), made by `tools/achieved_quest_crumbs.py`. The same day class quests without a class took AllTheThings' (213), and "any one of" prerequisites became `preSingle`.

Also since 2026-12-14: `closedBy` (the quests that close this one, you can do one of them; classic-db's ExclusiveGroup) and `unique` (it, or a quest only it opens, gives something the others don't).

Since 2026-12-15 the last `quest` field is `prof`: the profession AllTheThings sorts a quest under without it being needed (Forever's Craftsman's Writs, 139 quests: anyone can fulfil one), as its skill line.

Since 2026-12-09 `qitem` says how a quest's item comes about: what it is made from, the creatures it summons, the
objects it is used at and the creatures it is used on. Classic's facts come from classic-db's item spells
(`spell_template`: create item with its reagents, summons, events whose script (`dbscripts_on_event`) summons a
creature, the spell focus it needs) and `item_required_target`; Forever's from AllTheThings (a creature that costs
items outside a vendor is summoned with them; an item that costs only items is made from them; read by
`tools/achieved_att_read.py` into `tools/att_forever.json`'s `summons` and `parts`), built by
`tools/achieved_quest_mech.py`. A Forever quest that no one gives and an item starts lists that item (ATT's `qs`).

**Data from warcraft.wiki.gg contributors (https://warcraft.wiki.gg)**, since 2026-12-09: the givers, turn-ins, start items, levels, XP, items to collect, kill targets and rewards of Forever quests whose other sources left them empty (152 quests on 2026-12-09, listed in `indexes.forever.wiki`), and the places of 47 more people in `qnpc`. Read from the wiki's Forever pages (infoboxes, lists and links; no text) by `tools/achieved_wiki_read.py` and `tools/achieved_wiki_parse.py` into `tools/wiki_forever.json`, merged by `tools/achieved_wiki_apply.py` only where the other sources have nothing. The wiki's content is CC BY-SA 4.0; see `WIKI-NOTICE.txt`.

## License

GPL-3.0, like its source (see `LICENSE.md`). ACHIEVED itself is MIT and a separate addon; this one only hands its data
to ACHIEVED through `ACHIEVED:AddData`. World of Warcraft content belongs to Blizzard; see classic-db's `COPYRIGHT.md`.

Forever's own quests (1,434 on 2026-11-18: giver, level, zone, prerequisites; the title is the server's) come from
**AllTheThings** (https://github.com/ATTWoWAddon/AllTheThings, MIT, Copyright (c) 2026 AllTheThings WoW Addon; its
licence is `ATT-LICENSE.txt`). They are read from ATT's Forever source files by `tools/achieved_att_read.py` into
`tools/att_forever.json`; ACHIEVED marks them "Data: AllTheThings (Forever)". ATT's code is not used.

**Data from ForeverDB.net (https://foreverdb.net):** the turn-ins, objective texts and missing givers of Forever's
quests, the corrections to Classic's, the measured experience and the places come from the data in ForeverDB's addon (players' recordings; GPL-3.0 with an attribution term, see
`FDB-NOTICE.txt` and `FDB-LICENSE.txt`), read by `tools/achieved_fdb_read.py` into `tools/fdb_forever.json`. ACHIEVED
marks those quests "Data: AllTheThings and ForeverDB.net". ForeverDB's code and its website's API are not used.

## Rebuilding

The build script is included as `tools/achieved_build_quests.py` (its docstring explains the format and the
prerequisite rules).

```
python -I tools/achieved_classicdb.py   # (a MariaDB install; writes ClassicDB_current.sql.gz)
python -I tools/achieved_build_quests.py ClassicDB_current.sql.gz <folder above this one> --commit <classic-db commit>
```

Then copy classic-db's `LICENSE.md` next to the output.
