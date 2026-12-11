#!/usr/bin/env python3
"""Rebuild every generated data file of the site from Riot's Data Dragon and CommunityDragon.

    python build/build.py            # rebuild if a new patch is out (or the data is missing)
    python build/build.py --force    # rebuild anyway

Writes into site/: data.js, meta.js, abil.json, abil-<version>.json (older patches, only what differs),
and the icon sprites champs.webp, spells.webp, items.webp, runes.webp, sums.webp.
Downloads are cached in .cache/ so older patches are only fetched once.
Nothing in site/ is touched unless the whole build succeeds and passes its sanity checks.
"""
import json, os, re, sys, html, io, shutil, subprocess, tempfile, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, 'site')
CACHE = os.path.join(ROOT, '.cache')
N_PATCHES = 8
DD = 'https://ddragon.leagueoflegends.com'
CD = 'https://raw.communitydragon.org'
UA = {'User-Agent': 'lol-virtual-dummy-build/1.0'}


class BuildError(Exception):
    pass


# ---------------------------------------------------------------- downloads
def fetch(url, cache_path=None, binary=False, tries=4):
    if cache_path and os.path.exists(cache_path):
        with open(cache_path, 'rb') as f:
            data = f.read()
    else:
        err = None
        for i in range(tries):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                    data = r.read()
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise BuildError(f'not found: {url}')
                err = e
            except Exception as e:  # network hiccup: retry with backoff
                err = e
            time.sleep(2 ** i)
        else:
            raise BuildError(f'download failed after {tries} tries: {url} ({err})')
        if cache_path:
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            with open(cache_path + '.tmp', 'wb') as f:
                f.write(data)
            os.replace(cache_path + '.tmp', cache_path)
    return data if binary else json.loads(data)


def pmap(fn, items, workers=16):
    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(fn, items))


def patch_versions():
    """The latest N live patches, newest first, as Data Dragon versions like 16.24.1."""
    vs = fetch(f'{DD}/api/versions.json')
    out, seen = [], set()
    for v in vs:
        if not re.fullmatch(r'\d+\.\d+\.\d+', v):
            continue
        mm = '.'.join(v.split('.')[:2])
        if mm in seen:
            continue
        seen.add(mm)
        out.append(v)
        if len(out) == N_PATCHES:
            break
    return out


def mm(v):
    return '.'.join(v.split('.')[:2])


def load_patch(v):
    """Everything one patch needs: Data Dragon champions and items, plus CommunityDragon champion files."""
    c = f'{CACHE}/{v}'
    champs = fetch(f'{DD}/cdn/{v}/data/en_US/championFull.json', f'{c}/championFull.json')['data']
    items = fetch(f'{DD}/cdn/{v}/data/en_US/item.json', f'{c}/item.json')['data']
    def bin_of(cid):
        return cid, fetch(f'{CD}/{mm(v)}/game/data/characters/{cid.lower()}/{cid.lower()}.bin.json', f'{c}/bin/{cid}.json')
    bins = dict(pmap(bin_of, sorted(champs)))
    perks = fetch(f'{CD}/{mm(v)}/plugins/rcp-be-lol-game-data/global/default/v1/perks.json', f'{c}/perks.json')
    return {'v': v, 'champs': champs, 'items': items, 'bins': bins, 'perks': perks}


# ---------------------------------------------------------------- champions and items
def num(x):
    x = round(float(x), 4)
    return str(int(x)) if x == int(x) else repr(x)


def windups(P):
    """Share of each auto-attack spent winding up: 0.3 plus the champion's offset (Caitlyn: 0.177)."""
    out = {}
    for cid, c in P['champs'].items():
        b = P['bins'][cid]
        rec = next((v for k, v in b.items() if k.lower() == f'characters/{cid.lower()}/characterrecords/root'), {})
        off = (rec.get('basicAttack') or {}).get('mAttackDelayCastOffsetPercent', 0) or 0
        out[c['name']] = round(0.3 + float(off), 4)
    return out


def champ_lines(P):
    out = {}
    for cid, c in P['champs'].items():
        s = c['stats']
        b = P['bins'][cid]
        rec = next((v for k, v in b.items() if k.lower() == f'characters/{cid.lower()}/characterrecords/root'), {})
        # Data Dragon lists 0 AD growth for every champion since 16.5, so read it from the game files
        adl = (rec.get('damagePerLevelModifiable') or {}).get('baseValue', s['attackdamageperlevel'])
        vals = [s['hp'], s['hpperlevel'], s['attackdamage'], adl, s['attackspeed'], s['attackspeedperlevel'],
                s['armor'], s['armorperlevel'], s['spellblock'], s['spellblockperlevel'], s['attackrange']]
        out[c['name']] = f"{c['name']}|{'/'.join(c['tags'])}|" + '|'.join(num(x) for x in vals)
    return out


STAT = {'attack damage': 'ad', 'ability power': 'ap', 'health': 'hp', 'armor': 'ar', 'magic resist': 'mr',
        'attack speed': 'as', 'critical strike chance': 'cc', 'critical strike damage': 'cd', 'lethality': 'let',
        'armor penetration': 'arp', 'magic penetration': 'mpen', 'ability haste': 'ah', 'life steal': 'ls', 'omnivamp': 'ov'}
STARTER = {"Doran's Blade", "Doran's Ring", "Doran's Shield", "Doran's Bow", "Doran's Helm", "Cull", "Dark Seal",
           "World Atlas", "Tear of the Goddess", "Gustwalker Hatchling", "Mosstomper Seedling", "Scorchclaw Pup"}
ITEM_EXCL = {"Whispering Circlet"}


def sr_items(P):
    """Summoner's Rift items a player can buy, by name: (id, item)."""
    sel = {}
    for k, v in sorted(P['items'].items(), key=lambda x: int(x[0])):
        n = v['name']
        if n in sel or len(k) > 4 or n in ITEM_EXCL:
            continue
        if not v.get('maps', {}).get('11') or not v['gold'].get('purchasable') or v['gold']['total'] <= 0 or v.get('hideFromAll'):
            continue
        t = v.get('tags', [])
        if 'Consumable' in t or 'Trinket' in t or v.get('requiredChampion') or v.get('requiredAlly') \
                or v.get('inStore') is False or '3867' in v.get('from', []):  # 3867: support quest upgrades
            continue
        sel[n] = (k, v)
    return sel


def item_stats(desc):
    st = re.search(r'<stats>(.*?)</stats>', desc, re.S)
    sd = {}
    if st:
        for a, pct, b in re.findall(r'<attention>([\d.]+)(%?)</attention>\s*([^<]+)', st.group(1)):
            key = STAT.get(b.strip().lower())
            if key == 'mpen' and pct:
                key = 'mpp'
            if key and float(a):
                sd[key] = sd.get(key, 0) + float(a)
    return sd


def item_lines(P):
    out = {}
    for n, (k, v) in sr_items(P).items():
        sd = item_stats(v['description'])
        out[n] = f"{n}|{v['gold']['total']}|" + ' '.join(f'{a}{num(b)}' for a, b in sd.items())
    return out


def clean_desc(t):
    t = re.sub(r'<stats>.*?</stats>', '', t, flags=re.S)
    t = re.sub(r'<br\s*/?>', '\n', t)
    t = re.sub(r'<(passive|active)>(.*?)</\1>', r'\2:', t)
    t = re.sub(r'<[^>]+>', '', t)
    t = re.sub(r'[ \t]{2,}', ' ', html.unescape(t))
    return re.sub(r'\n{2,}', '\n', t).strip()


TAGWORDS = {'Boots': 'boots shoes', 'CriticalStrike': 'crit critical strike', 'Damage': 'attack damage ad',
            'Health': 'health hp', 'HealthRegen': 'health regen', 'LifeSteal': 'life steal lifesteal',
            'SpellVamp': 'omnivamp vamp', 'OnHit': 'on-hit onhit', 'MagicResist': 'magic resist mr',
            'Armor': 'armor', 'AttackSpeed': 'attack speed as', 'SpellDamage': 'ability power ap', 'Mana': 'mana',
            'ManaRegen': 'mana regen', 'CooldownReduction': 'ability haste cdr', 'AbilityHaste': 'ability haste cdr',
            'NonbootsMovement': 'move speed movement ms', 'Lane': 'lane', 'Jungle': 'jungle', 'Slow': 'slow',
            'Stealth': 'stealth', 'Tenacity': 'tenacity', 'Vision': 'vision ward', 'GoldPer': 'gold support',
            'Active': 'active', 'ArmorPenetration': 'armor pen lethality', 'MagicPenetration': 'magic pen',
            'Aura': 'aura'}


# ---------------------------------------------------------------- abilities (damage lines from the game files)
TAG = re.compile(r'<(physicalDamage|magicDamage|trueDamage)>(.*?)</\1>', re.S)
PH = re.compile(r'\{\{\s*([A-Za-z0-9_:.]+)\s*(?:\*\s*(-?[\d.]+))?\s*\}\}')
TY = {'physicalDamage': 'P', 'magicDamage': 'M', 'trueDamage': 'T'}
SHORT = {'NumberCalculationPart': 'K', 'NamedDataValueCalculationPart': 'N', 'SumOfSubPartsCalculationPart': 'S',
         'GameCalculationModified': 'GM', 'StatByNamedDataValueCalculationPart': 'SN', 'GameCalculation': 'G',
         'ByCharLevelInterpolationCalculationPart': 'LI', 'StatByCoefficientCalculationPart': 'SC', 'Breakpoint': 'b',
         'ByCharLevelBreakpointsCalculationPart': 'LB', 'ProductOfSubPartsCalculationPart': 'X',
         'StatBySubPartCalculationPart': 'SS', 'EffectValueCalculationPart': 'E', 'GameCalculationConditional': 'GC'}
DROP = ('mSimpleTooltipCalculationDisplay', 'tooltipOnly', 'mPrecision', 'mExpandedTooltipCalculationDisplay')


def _refs(o, acc):
    if isinstance(o, dict):
        for k in ('mModifiedGameCalculation', 'mDefaultGameCalculation'):
            if k in o:
                acc.add(o[k])
        if isinstance(o.get('mGameCalculation'), str):
            acc.add(o['mGameCalculation'])
        for v in o.values():
            _refs(v, acc)
    elif isinstance(o, list):
        for v in o:
            _refs(v, acc)


def _strip(o):
    if isinstance(o, dict):
        return {('_' if k == '__type' else k): (SHORT.get(v, v) if k == '__type' else _strip(v)) for k, v in o.items() if k not in DROP}
    if isinstance(o, list):
        return [_strip(v) for v in o]
    if isinstance(o, float):
        return round(o, 4)
    return o


def _spelldata(sp, names):
    calcs = {k.lower(): v for k, v in (sp.get('mSpellCalculations') or {}).items()}
    need = set(n.lower() for n in names if n.lower() in calcs)
    todo = list(need)
    while todo:
        acc = set()
        _refs(calcs[todo.pop()], acc)
        for a in acc:
            if a.lower() in calcs and a.lower() not in need:
                need.add(a.lower())
                todo.append(a.lower())
    dv = {d['name'].lower(): [round(x, 4) for x in d.get('values', [])] for d in (sp.get('DataValues') or []) if 'name' in d}
    eff = [[round(x, 4) for x in (e.get('value') or [])] for e in (sp.get('mEffectAmount') or [])]
    return {'calc': {k: _strip(calcs[k]) for k in need}, 'dv': dv, 'eff': eff}


def abilities(P, tooltips):
    """Damage lines per champion and slot. tooltips: the latest patch's champions, so every patch has the same lines."""
    out = {}
    for cid, c in tooltips.items():
        b = P['bins'].get(cid)
        if b is None:
            continue
        spells = {k.split('/')[-1].lower(): v['mSpell'] for k, v in b.items() if isinstance(v, dict) and 'mSpell' in v}
        res = {}
        for slot, s in zip('QWER', c['spells']):
            sp = spells.get(s['id'].lower())
            parts, seen = [], set()
            if sp:
                calcs = {k.lower() for k in (sp.get('mSpellCalculations') or {})}
                dvn = {d['name'].lower() for d in (sp.get('DataValues') or []) if 'name' in d}
                for m in TAG.finditer(s['tooltip']):
                    inner = m.group(2)
                    for ph in PH.finditer(inner):
                        nm = ph.group(1).lower()
                        if nm in seen or not (nm in calcs or nm in dvn):
                            continue
                        seen.add(nm)
                        pct = inner[ph.end():ph.end() + 40].strip().startswith('%')
                        parts.append({'c': nm, 't': TY[m.group(1)], 'pct': pct, 'mul': float(ph.group(2)) if ph.group(2) else None})
            d = _spelldata(sp, [p['c'] for p in parts]) if sp else {'calc': {}, 'dv': {}, 'eff': []}
            res[slot] = {'n': s['name'], 'parts': parts, 'mr': s['maxrank'], **d}
            if sp:  # timing for the combo-time estimate: cast time and cooldown per rank
                res[slot]['ct'] = round(float(sp.get('spellCastTime', 0.25)), 3)
                cd = sp.get('cooldownTime') or []
                res[slot]['cd'] = [round(float(x), 2) for x in cd[1:1 + s['maxrank']]] if len(cd) > 1 else [round(float(x), 2) for x in s.get('cooldown', [])]
            else:
                res[slot]['ct'], res[slot]['cd'] = 0.25, [round(float(x), 2) for x in s.get('cooldown', [])]
        pk = [k for k in spells if 'passive' in k and spells[k].get('mSpellCalculations')]
        pparts = []
        if pk:
            sp = spells[pk[0]]
            for k, v in sp['mSpellCalculations'].items():
                kl = k.lower()
                if 'damage' in kl and not any(w in kl for w in ('minion', 'monster', 'tower', 'turret')):
                    pparts.append({'c': kl, 't': 'P' if '"mStat": 2' in json.dumps(v) else 'M', 'pct': bool(v.get('mDisplayAsPercent')), 'mul': None})
            d = _spelldata(sp, [p['c'] for p in pparts])
        else:
            d = {'calc': {}, 'dv': {}, 'eff': []}
        res['P'] = {'n': c['passive']['name'], 'parts': pparts[:4], 'mr': 1, **d}
        out[c['name']] = res
    return out


# ---------------------------------------------------------------- ally and target effects per patch
def effect_tables():
    """The hand-written DEB, TSELF and ABUFF tables from index.html, read with node."""
    src = open(os.path.join(SITE, 'index.html'), encoding='utf-8').read()
    chunks = []
    for name in ('DEB', 'TSELF', 'ABUFF'):
        m = re.search(r'const ' + name + r'=\[.*?\]\];', src, re.S)
        if not m:
            raise BuildError(f'table {name} not found in index.html')
        chunks.append(m.group(0))
    js = '\n'.join(chunks) + '\nprocess.stdout.write(JSON.stringify({DEB,TSELF,ABUFF}))'
    r = subprocess.run(['node', '-e', js], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def spell_values(b):
    out = {}
    for k, v in b.items():
        if isinstance(v, dict) and 'mSpell' in v:
            sp = v['mSpell']
            for d in sp.get('DataValues') or []:
                if 'name' in d:
                    out[(k, d['name'])] = [round(x, 4) for x in d.get('values', [])]
            for i, e in enumerate(sp.get('mEffectAmount') or []):
                out[(k, f'eff{i}')] = [round(x, 4) for x in (e.get('value') or [])]
    return out


def _match(arr, vals):
    for sc in (1, 100, 0.01):
        n = len(arr)
        if len(vals) >= n + 1 and all(abs(vals[i + 1] * sc - arr[i]) < 1e-3 for i in range(n)):
            return sc
        if n == 1 and len(vals) > 1 and all(abs(x * sc - arr[0]) < 1e-3 for x in vals[1:6]):
            return sc
    return None


def effect_diffs(tables, latest, older):
    """For each champion effect, find which game value it was taken from in the latest patch
    and read that value in every older patch. Effects with no unique source keep the latest values."""
    name2id = {c['name']: cid for cid, c in latest['champs'].items()}
    out = {}
    for tab in ('DEB', 'TSELF', 'ABUFF'):
        for id_, _label, o in tables[tab]:
            ic = o['ic']
            if ic[0] != 's' or ic[1] not in name2id:
                continue
            cid = name2id[ic[1]]
            cur = spell_values(latest['bins'][cid])
            for f, arr in o.items():
                if f in ('ic', 'n') or not isinstance(arr, (list, int, float)):
                    continue
                a = arr if isinstance(arr, list) else [arr]
                ms = [(k, sc) for k, vals in cur.items() for sc in [_match(a, vals)] if sc]
                if not ms:
                    continue
                for P in older:
                    b = P['bins'].get(cid)
                    if b is None:
                        continue
                    old = spell_values(b)
                    news = set()
                    for k, sc in ms:
                        ov = old.get(k)
                        if ov is None:
                            continue
                        news.add(tuple(round(x * sc, 4) for x in (ov[1:1 + len(a)] if len(ov) > 1 else ov)))
                    if len(news) == 1:
                        na = list(news.pop())
                        if na != a and len(na) == len(a):
                            out.setdefault(P['v'], {}).setdefault(id_, {})[f] = na if isinstance(arr, list) else na[0]
    return out


# ---------------------------------------------------------------- what stays the same across patches
def rune_texts(P):
    return {p['name']: p.get('longDesc') for p in P['perks']}


def recipes(P):
    return {n: v.get('from') for n, (k, v) in sr_items(P).items()}


# ---------------------------------------------------------------- sprites
def sprite(urls, size, cols, path):
    from PIL import Image
    imgs = pmap(lambda u: fetch(u, os.path.join(CACHE, 'img', re.sub(r'[^A-Za-z0-9._-]', '_', u.split('/cdn/')[-1])), binary=True), urls)
    rows = (len(urls) + cols - 1) // cols
    im = Image.new('RGBA', (cols * size, rows * size), (0, 0, 0, 0))
    for i, data in enumerate(imgs):
        t = Image.open(io.BytesIO(data)).convert('RGBA').resize((size, size), Image.LANCZOS)
        im.paste(t, ((i % cols) * size, (i // cols) * size))
    im.save(path, 'WEBP', quality=82, method=6)
    return [cols, rows]


# ---------------------------------------------------------------- main
def dump(x):
    return json.dumps(x, separators=(',', ':'), ensure_ascii=False)


def build(force=False):
    vers = patch_versions()
    latest_v = vers[0]
    cur = None
    if os.path.exists(os.path.join(SITE, 'data.js')):
        m = re.search(r'const PATCH="([^"]+)"', open(os.path.join(SITE, 'data.js'), encoding='utf-8').read())
        cur = m and m.group(1)
    if cur == latest_v and not force:
        print(f'Already on the latest patch ({latest_v}); nothing to do.')
        return False
    print('Patches:', ', '.join(vers))

    # newest first; if CommunityDragon hasn't published the newest patch yet, stop: try again tomorrow
    patches = []
    for i, v in enumerate(vers):
        print('Loading', v)
        try:
            patches.append(load_patch(v))
        except BuildError as e:
            # Data Dragon usually announces a patch a few hours before CommunityDragon publishes its game files
            if i == 0 and 'not found' in str(e) and cur in vers[1:]:
                print(f'{v} is listed but its files are not all published yet ({e}). Keeping {cur}; the next run tries again.')
                return False
            raise
    L, older = patches[0], patches[1:]

    tmp = tempfile.mkdtemp(prefix='site-build-')
    # data.js: base stats, items, per-patch differences
    chL, itL = champ_lines(L), item_lines(L)
    diffs = {}
    for P in older:
        ch, it = champ_lines(P), item_lines(P)
        d = {'c': [ln for n, ln in ch.items() if chL.get(n) != ln], 'i': [ln for n, ln in it.items() if itL.get(n) != ln]}
        diffs[P['v']] = d
    items = sr_items(L)
    idname = {k: n for n, (k, v) in items.items()}
    itcat = {}
    for n, (k, v) in items.items():
        if n in STARTER:
            itcat[n] = 's'
        elif v.get('into') and 'Boots' not in v.get('tags', []):
            itcat[n] = 'c'
    recipe = {n: [idname[x] for x in v['from'] if x in idname] for n, (k, v) in items.items() if v.get('from')}
    tables = effect_tables()
    pfx = effect_diffs(tables, L, older)
    same = {
        'runes': all(rune_texts(P) == rune_texts(L) for P in older),
        'recipes': all(recipes(P) == recipes(L) for P in older),
    }
    data_js = (f'const PATCH="{latest_v}";\n'
               'const CH=`' + '\n'.join(chL[n] for n in sorted(chL)) + '`;\n'
               'const IT=`' + '\n'.join(itL.values()) + '`;\n'
               f'const PATCHES={dump(diffs)};\n'
               f'const ITCAT={dump(itcat)};\n'
               f'const RECIPE={dump(recipe)};\n'
               f'/* per-patch values of ally and target effects that differ from the latest patch */\nconst PFX={dump(pfx)};\n'
               f'/* checks across the patches in the list: are rune texts and item recipes unchanged? */\nconst SAME={dump(same)};\n'
               f'/* share of each auto-attack that is windup (the rest can be cancelled by the next action) */\nconst WINDUP={dump(windups(L))};\n'
               f'const BUILT="{time.strftime("%Y-%m-%d")}";\n')
    open(os.path.join(tmp, 'data.js'), 'w', encoding='utf-8').write(data_js)

    # abilities: latest in full, older patches only the champions and slots that differ
    ab = abilities(L, L['champs'])
    json.dump(ab, open(os.path.join(tmp, 'abil.json'), 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
    for P in older:
        a = abilities(P, L['champs'])
        d = {}
        for ch, sl in a.items():
            for s, o in sl.items():
                if ab.get(ch, {}).get(s) != o:
                    d.setdefault(ch, {})[s] = o
        json.dump(d, open(os.path.join(tmp, f'abil-{P["v"]}.json'), 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)

    # meta.js and sprites (latest patch)
    v = latest_v
    cids = sorted(L['champs'])
    meta, curls, surls = {}, [], []
    for cid in cids:
        c = L['champs'][cid]
        ci = len(curls)
        curls.append(f'{DD}/cdn/{v}/img/champion/{c["image"]["full"]}')
        si = len(surls)
        surls.append(f'{DD}/cdn/{v}/img/passive/{c["passive"]["image"]["full"]}')
        surls += [f'{DD}/cdn/{v}/img/spell/{s["image"]["full"]}' for s in c['spells']]
        meta[c['name']] = {'i': ci, 's': si, 'n': [c['passive']['name']] + [s['name'] for s in c['spells']], 'id': cid, 'title': c['title']}
    inames = sorted(items)
    runes_dd = fetch(f'{DD}/cdn/{v}/data/en_US/runesReforged.json', f'{CACHE}/{v}/runesReforged.json')
    trees, ricons = [], {}
    for t in sorted(runes_dd, key=lambda t: t['name']):
        trees.append({'n': t['name'], 'rows': [[r['name'] for r in s['runes']] for s in t['slots']]})
        ricons[t['name']] = t['icon']
        for s in t['slots']:
            for r in s['runes']:
                ricons[r['name']] = r['icon']
    rnames = sorted(ricons)
    sums = fetch(f'{DD}/cdn/{v}/data/en_US/summoner.json', f'{CACHE}/{v}/summoner.json')['data']
    sr_sums = {s['name']: s for s in sums.values() if 'CLASSIC' in s.get('modes', []) and s['name'] not in ('Placeholder',)}
    sum_names = sorted(sr_sums)
    A = {
        'c': sprite(curls, 64, 14, os.path.join(tmp, 'champs.webp')),
        's': sprite(surls, 40, 30, os.path.join(tmp, 'spells.webp')),
        'i': sprite([f'{DD}/cdn/{v}/img/item/{items[n][0]}.png' for n in inames], 40, 16, os.path.join(tmp, 'items.webp')),
        'r': sprite([f'{DD}/cdn/img/{ricons[n]}' for n in rnames], 48, 9, os.path.join(tmp, 'runes.webp')),
    }
    sprite([f'{DD}/cdn/{v}/img/spell/{sr_sums[n]["image"]["full"]}' for n in sum_names], 40, len(sum_names), os.path.join(tmp, 'sums.webp'))
    perk_desc = {p['name']: p.get('longDesc', '') for p in L['perks']}
    def clean_perk(t):
        t = re.sub(r'<br\s*/?>', '\n', t or '')
        return re.sub(r'\n{2,}', '\n', html.unescape(re.sub(r'<[^>]+>', '', t))).strip()
    runedesc = {r: clean_perk(perk_desc.get(r)) for t in trees for row in t['rows'] for r in row}
    ittags = {}
    for n, (k, it) in items.items():
        tags = list(it.get('tags', []))
        for x in it.get('from', []):
            tags += L['items'].get(x, {}).get('tags', [])
        ittags[n] = ' '.join(TAGWORDS[t] for t in tags if t in TAGWORDS)
    meta_js = (f'const META={dump(meta)};\nconst ATLAS={json.dumps(A)};\n'
               f'const ITEMIX={dump({n: i for i, n in enumerate(inames)})};\n'
               f'const RUNEIX={dump({n: i for i, n in enumerate(rnames)})};\n'
               f'const ITEMDESC={dump({n: clean_desc(items[n][1]["description"]) for n in inames})};\n'
               f'const TREES={dump(trees)};\nconst RUNEDESC={dump(runedesc)};\nconst SUMS={dump(sum_names)};\n'
               f'const ITTAGS={dump(ittags)};\n')
    open(os.path.join(tmp, 'meta.js'), 'w', encoding='utf-8').write(meta_js)

    # sanity checks before anything in site/ changes
    old_ab = os.path.join(SITE, 'abil.json')
    nparts = sum(len(s['parts']) for c in ab.values() for s in c.values())
    if os.path.exists(old_ab):
        prev = json.load(open(old_ab, encoding='utf-8'))
        pparts = sum(len(s['parts']) for c in prev.values() for s in c.values())
        if len(ab) < len(prev) or nparts < 0.9 * pparts:
            raise BuildError(f'sanity check failed: {len(ab)} champions / {nparts} damage lines, was {len(prev)} / {pparts}')
    if len(chL) < 150 or len(itL) < 150:
        raise BuildError(f'sanity check failed: only {len(chL)} champions and {len(itL)} items')

    # swap in
    for f in os.listdir(SITE):
        if re.fullmatch(r'abil-[\d.]+\.json', f):
            os.remove(os.path.join(SITE, f))
    for f in os.listdir(tmp):
        shutil.move(os.path.join(tmp, f), os.path.join(SITE, f))
    shutil.rmtree(tmp, ignore_errors=True)
    print(f'Built patch {latest_v}: {len(chL)} champions, {len(itL)} items, {nparts} damage lines, '
          f'{len(older)} older patches; effect changes in {len(pfx)} patches; same={same}')
    return True


def set_output(built):
    if os.environ.get('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
            f.write(f'built={"true" if built else "false"}\n')


if __name__ == '__main__':
    try:
        set_output(build(force='--force' in sys.argv))
    except BuildError as e:
        print('BUILD FAILED:', e, file=sys.stderr)
        sys.exit(1)
