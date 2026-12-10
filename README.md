# Virtual Dummy: a League of Legends build sandbox

Pick a champion and give it two builds. Then hit a target champion with each one at every level from 1 to 18, and see which build kills faster, out-trades it, or runs out of gold first.

It is a static web page: no backend, no account, no API key. A daily GitHub Action keeps it on the latest patch on its own.

**Live site:** https://cabbageclone.github.io/lol-virtual-dummy/

> Prototype and portfolio project. The math aims to be close, not exact (see [What is simplified](#what-is-simplified)).

## What it does

- **Build vs build.** Run one champion with two item and rune setups against the same target. You get a chart of combo damage, time to kill or DPS across levels 1–18, plus a table and health bars for the inspected level.
- **Real ability data.** Every champion's damage comes from the game files of the selected patch: base damage per rank and scaling with AD, AP, health, armor, magic resist, crit and lethality. Each damage line can be switched on or off. Combos are built by dragging abilities, autos, the passive and summoner spells into order.
- **Items, runes, summoners.** Items count for their stats and their main damage passives: on-hit, Spellblade, burns, Kraken Slayer, BotRK, Collector execute, Shadowflame, armor shred and pen, and damage amps. The rune trees follow the in-game rules (keystone, three primary rows, two secondary rows, shards). Ignite, Exhaust, Barrier and Heal count in the trade.
- **The target fights back.** Its own defensive abilities can be switched on, for example Nasus R, Braum E or Garen W, and it can trade back with its own combo.
- **Gold-limited builds.** Optionally tie both builds to one game state (minute, CS, kills, deaths, assists). You only get the items you could afford at each level. Unfinished items fall back to their components, and you choose which component to buy first.
- **Any of the last 8 patches.** Base stats, item stats, abilities and ally or enemy effects all switch with the patch. Patch names follow Riot's patch notes (26.24), not the Data Dragon numbers (16.24.1).

## How it stays up to date

```
Data Dragon versions.json ──► new patch? ──no──► done
                                  │ yes
                                  ▼
          Data Dragon: champions, items, runes, summoners, icons
          CommunityDragon: champion game files (ability values, AD growth), rune texts
                                  │
                                  ▼
                  build/build.py  ──►  site/data.js, meta.js, abil*.json, *.webp sprites
                                  │
                       sanity checks pass?  ──no──► job fails, site unchanged
                                  │ yes
                                  ▼
                     commit to main  ──►  deploy site/ to GitHub Pages
```

`.github/workflows/update.yml` runs every day at 06:17 UTC. It can also be started by hand from the Actions tab. A tick box there forces a rebuild even when no new patch is out.

- **No new patch:** nothing changes, in a few seconds.
- **New patch:** it downloads the new data, rebuilds every generated file, commits it and redeploys. Older patches stay cached between runs, so only the new patch is downloaded.
- **Game files not published yet:** this is normal for a few hours after a patch goes live, because Data Dragon lists a new patch before CommunityDragon publishes its game files. The run keeps the current data and tries again the next day. The job does not fail.
- **Any other failure:** a download that fails after retries, or a sanity check that fails (fewer champions or far fewer damage lines than before), fails the job before anything in `site/` changes. The live site keeps the previous patch. GitHub emails you about the failed run, and the next day's run tries again.

None of this uses paid services or AI. Data Dragon and CommunityDragon are free public data sources, and GitHub Actions and Pages are free for public repositories.

## Run it locally

```bash
# the site: any static file server
cd site && python3 -m http.server 8000      # open http://localhost:8000

# rebuild the data (Python 3.10+, Node 18+, Pillow)
pip install pillow
python build/build.py           # only if a new patch is out
python build/build.py --force   # always
```

The first full build downloads about 100 MB of game files into `.cache/` and takes about a minute. Later builds reuse that cache.

## Project layout

```
site/
  index.html        the whole app: UI, damage engine, hand-written effect tables
  abil-eval.js      evaluates Riot's ability formulas (game calculation trees)
  data.js           generated: base stats, items, per-patch differences, recipes
  meta.js           generated: names, icons index, rune trees and texts, summoners, search tags
  abil.json         generated: ability damage lines for the latest patch
  abil-<v>.json     generated: only the abilities that differ in each older patch
  *.webp            generated: icon sprites
build/build.py      the data pipeline (stdlib Python + Pillow; Node reads the effect tables)
.github/workflows/  daily update and Pages deploy
```

## The math, briefly

- **Stats per level:** `base + growth × (L − 1) × (0.7025 + 0.0175 × (L − 1))`
- **Damage after resistances:** `100 / (100 + R)`. Resistance reductions apply in game order: flat reduction, percent reduction, percent penetration, then lethality.
- **Ability values:** read from each ability's calculation tree in the game files (`mSpellCalculations` and `DataValues`), then evaluated at the chosen rank and level.
- **Gold:** 500 starting gold, plus passive income, minion gold by game time, kills and assists, minus CS lost to deaths.

## What is simplified

- **Abilities:** mana-based damage, damage floors and conditional bonuses are not counted. Abilities that have them show a warning.
- **Items:** actives, healing, shields and speed effects are not counted. Ramp-ups (Liandry's, Riftmaker) use the combo's cast time. Stacking shred and pen (Black Cleaver, Terminus) are averaged over the combo.
- **Runes:** keystones proc once per combo. Stacking runes are counted as fully stacked.
- **The target:** abilities that protect it count as active for the whole combo.
- **Item passives:** values come from the latest patch's game data. Recipes and rune texts are checked against the other patches on each build.

## Legal

Virtual Dummy isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games and all associated properties are trademarks or registered trademarks of Riot Games, Inc. Game data and images come from Riot's Data Dragon and from CommunityDragon.

The code in this repository is MIT licensed (see `LICENSE`).
