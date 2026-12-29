#!/usr/bin/env python3
"""Z195: классификация товаров по фидам — ТОЛЬКО ЧТЕНИЕ (в БД не пишет, платного нет, сети нет).

Что считает (по каждому источнику/магазину):
  1. фид: сколько офферов, сколько получило тип (роль), принято без роли (детское/свет/сиденье/ковёр/сад/карантин размеров),
     «известная категория — не берём», «неизвестная категория» (нет строки в category-roles.json), «без категории вовсе»;
     разбор делает ТОТ ЖЕ код `load3.parse_feed` (из main-копии, только import), а не копия правил;
  2. выгрузка каталога (CSV из read only-запроса): сколько строк в БД, сколько в наличии (не archived), у скольких есть cat_role;
  3. сверка типа с названием и характеристиками МАГАЗИНА («Тип», «Вид», «Тип товара», «Тип дивана»…): подтверждён /
     только категория (в названии и характеристиках слова типа нет) / мягкое расхождение (тот же класс — диван↔кресло,
     шкаф↔комод) / жёсткое (другой класс — «Стол» в роли «шкаф»); тип нигде не выдумывается, вердикт — карточка человеку;
  4. категории без строки в правилах (по убыванию числа товаров): карта категорий, разделы hoff и sanok;
  5. итог по активному каталогу (в наличии, не archived).

  ~/venvs/scout/bin/python z195_klassifikaciya.py --csv products-tip.csv --out DIR [--scout-dir ~/igor/remlab/tools/scout]
  ~/venvs/scout/bin/python z195_klassifikaciya.py --selftest
"""
import argparse
import collections
import csv
import json
import os
import re
import sys

csv.field_size_limit(10_000_000)
sys.dont_write_bytecode = True

# --- словарь «слово типа → семья → класс» ---------------------------------------------------------
_END = r'(?:а|о|ы|у|е|и|ь|я|ом|ов|ам|ами|ах|ья|ьев|ей|ям|ых|ые|ый|ой|ая|ое|ик|ика|ики|ики|очка|очки|чик)?(?![а-яё])'
FAMILY_STEMS = {
    'диван': ['диван', 'софа', 'канапе'], 'кресло': ['кресл'], 'пуф': ['пуф', 'банкетк', 'оттоманк'],
    'стул': ['стул', 'табурет'], 'стол': ['стол', 'консол', 'трюмо'], 'кровать': ['кроват'],
    'шкаф': ['шкаф', 'шкафчик', 'гардероб'], 'комод': ['комод'], 'тумба': ['тумб', 'тумбочк'],
    'стеллаж': ['стеллаж', 'этажерк'], 'полка': ['полк'], 'витрина': ['витрин'], 'стенка': ['стенк'],
    'пенал': ['пенал'], 'вешалка': ['вешалк'], 'обувница': ['обувниц'], 'зеркало': ['зеркал'],
    'ковёр': ['ковер', 'ковр', 'дорожк', 'палас'], 'плед': ['плед', 'покрывал'], 'подушка': ['подушк'],
    'шторы': ['штор', 'тюл'], 'люстра': ['люстр'], 'бра': ['бра'], 'торшер': ['торшер'],
    'лампа': ['ламп', 'светильник', 'ночник'], 'ваза': ['ваз'], 'кашпо': ['кашпо', 'горшок', 'горшк'], 'картина': ['картин', 'постер', 'панно', 'репродукц'],
    'растение': ['растени', 'букет', 'плющ', 'ветк'], 'статуэтка': ['статуэтк', 'фигурк', 'фигур', 'скульптур'], 'часы': ['часы', 'часов'],
    'камин': ['камин', 'каминокомплект', 'портал'],
    'ванная': ['ванн', 'унитаз', 'раковин', 'душев', 'полотенцесушител'],
}
GROUP = {}
for _g, _fams in {
    'сиденье': ('диван', 'кресло', 'пуф', 'стул'), 'стол': ('стол',), 'кровать': ('кровать',),
    'хранение': ('шкаф', 'комод', 'тумба', 'стеллаж', 'полка', 'витрина', 'стенка', 'пенал', 'вешалка', 'обувница'),
    'зеркало': ('зеркало',), 'текстиль': ('ковёр', 'плед', 'подушка', 'шторы'), 'свет': ('люстра', 'бра', 'торшер', 'лампа'),
    'декор': ('ваза', 'кашпо', 'картина', 'растение', 'статуэтка', 'часы', 'камин'), 'ванная': ('ванная',),
}.items():
    for _f in _fams:
        GROUP[_f] = _g
FAM_RX = [(fam, re.compile(r'(?<![а-яё])(?:' + '|'.join(st) + r')' + (r'(?![а-яё])' if st == ['часы', 'часов'] or fam in ('бра', 'канапе') else _END)))
          for fam, st in FAMILY_STEMS.items()]
ROLE_OK = {
    'диван': {'диван'}, 'кресло': {'кресло'}, 'пуф': {'пуф'}, 'стул': {'стул'}, 'стул рабочий': {'стул', 'кресло'},
    'кресло садовое': {'кресло', 'стул'}, 'стол обеденный': {'стол'}, 'стол рабочий': {'стол'}, 'столик': {'стол'},
    'стол садовый': {'стол'}, 'туалетный столик': {'стол', 'зеркало'}, 'кровать': {'кровать'}, 'шкаф': {'шкаф'},
    'гардеробная система': {'шкаф'}, 'комод': {'комод'}, 'тв-тумба': {'тумба', 'стенка', 'комод'}, 'тумба прикроватная': {'тумба'},
    'тумба под раковину': {'тумба', 'ванная'}, 'стеллаж': {'стеллаж', 'полка'}, 'полка': {'полка', 'стеллаж'},
    'витрина': {'витрина', 'шкаф'}, 'стенка': {'стенка'}, 'пенал': {'пенал', 'шкаф'}, 'вешалка': {'вешалка'},
    'обувница': {'обувница', 'тумба', 'пуф'}, 'зеркало': {'зеркало'}, 'зеркало в ванную': {'зеркало', 'шкаф'}, 'ковёр': {'ковёр'},
    'плед': {'плед'}, 'подушка': {'подушка'}, 'шторы': {'шторы'}, 'люстра': {'люстра', 'лампа'}, 'бра': {'бра', 'лампа'},
    'лампа': {'лампа', 'торшер'}, 'торшер': {'торшер', 'лампа'}, 'ваза': {'ваза'}, 'кашпо': {'кашпо', 'ваза'},
    'картина': {'картина'}, 'растение': {'растение'}, 'статуэтка': {'статуэтка'}, 'часы': {'часы'}, 'камин': {'камин'},
    'ванна': {'ванная'}, 'душевая кабина': {'ванная'}, 'раковина': {'ванная'}, 'унитаз': {'ванная'}, 'полотенцесушитель': {'ванная'},
}
# слово типа в названии НЕ про сам товар, если перед ним предлог/«+» («диван со столиком», «зеркало для комода»)
_ACC_BEFORE = re.compile(r'(?:(?<![а-яё])(?:с|со|для|под|без|и|на|к|от|из|в|у)\s+|\+\s*|[,(]\s*)$')
TIP_KEYS = ('тип', 'вид', 'тип товара', 'вид товара', 'тип изделия', 'тип дивана', 'тип кресла', 'тип стола', 'тип шкафа',
            'тип кровати', 'тип стула', 'тип светильника')


def norm(s: str) -> str:
    return re.sub(r'\s+', ' ', (s or '').lower().replace('ё', 'е').replace('Ё', 'е')).strip().replace('ковер', 'ковер')


def first_family(text: str):
    """(семья, слово) — первое слово типа в тексте, не отодвинутое предлогом; нет — (None, None)."""
    low = norm(text).replace('ё', 'е')
    best = None
    for fam, rx in FAM_RX:
        for m in rx.finditer(low):
            if _ACC_BEFORE.search(low[max(0, m.start() - 12):m.start()]):
                continue
            if best is None or m.start() < best[0]:
                best = (m.start(), fam, m.group(0))
            break
    return (best[1], best[2]) if best else (None, None)


def fam_ok(role: str, fam: str):
    """'ok' | 'мягкое' (тот же класс, другая семья) | 'жёсткое' (другой класс)."""
    ok = ROLE_OK.get(role)
    if ok is None:
        return 'неизвестная_роль'
    if fam in ok:
        return 'ok'
    return 'мягкое' if GROUP.get(fam) in {GROUP.get(x) for x in ok} else 'жёсткое'


def tip_from_params(params_tip: str) -> str:
    try:
        d = json.loads(params_tip or '{}')
    except ValueError:
        return ''
    return ' | '.join(str(v) for k, v in d.items() if norm(k) in TIP_KEYS)


RANK = {'ok': 0, 'неизвестная_роль': 0, 'мягкое': 1, 'жёсткое': 2}


def verdict(role, name, params_tip=''):
    """→ (вердикт, семья_названия, слово, семья_характеристики, значение_характеристики).
    вердикт: без_типа | подтверждён | только_категория | мягкое | жёсткое."""
    if not role:
        return 'без_типа', None, None, None, ''
    nf, nw = first_family(name)
    tv = tip_from_params(params_tip)
    pf, _ = first_family(tv) if tv else (None, None)
    worst, any_ok = 'ok', False
    for f in (nf, pf):
        if f:
            r = fam_ok(role, f)
            if r == 'ok':
                any_ok = True
            if RANK[r] > RANK[worst]:
                worst = r
    if worst == 'жёсткое':
        v = 'жёсткое'
    elif worst == 'мягкое':
        v = 'мягкое'
    elif any_ok:
        v = 'подтверждён'
    else:
        v = 'только_категория'
    return v, nf, nw, pf, tv


# --- фиды: тем же кодом, что грузит каталог (load3.parse_feed), только чтение -----------------------
def scan_feeds(scout_dir: str):
    os.environ['DRAWING_OVERLAY'] = '0'
    sys.path.insert(0, scout_dir)
    import glob
    import zipfile
    import load3          # noqa: E402 — из main-копии; import читает код, ничего не пишет
    import category_map   # noqa: E402
    catrole, known = load3.load_roles()
    fresh = load3.load_fresh()
    mixed = getattr(category_map, 'MIXED', set())
    offers, state = [], {}
    for z in sorted(glob.glob(os.path.join(load3.FEEDS, '*.zip'))):
        fh = os.path.basename(z).split('.')[0]
        why = load3.feed_block_reason(fresh, fh, zipfile.is_zipfile(z))
        offs, _raw = load3.parse_feed(z, catrole, known)
        for o in offs:
            o['_feed'] = fh[:12]
            o['_block'] = why or ''
            state.setdefault(o['mid'], (fh[:12], why or 'свежий'))
        offers.extend(offs)
    load3.mark_soft_kids(offers)
    out = []
    for o in offers:
        if not o['cid']:
            res = 'без_категории'
        elif o['accepted']:
            res = 'тип' if o['role'] else 'принят_без_роли'
        elif not o['known'] and f'{o["mid"]}:{o["cid"]}' not in mixed:
            res = 'неизвестная_категория'
        else:
            res = 'известная_не_берём'
        why = ''
        if res == 'принят_без_роли':
            for k in ('role_note', 'seat_note', 'rug_note', 'garden_note', 'soft_kids'):
                if o.get(k):
                    why = f'{k}: {str(o[k])[:60]}'
                    break
            else:
                why = 'kids_visual' if o.get('kids_visual') else 'детское или карантин по размерам'
        elif res == 'известная_не_берём':
            why = str(o.get('hoff_note') or o.get('bath_note') or '')[:80]
        out.append({'mid': o['mid'], 'eid': o['eid'], 'shop': o['shop'], 'cid': o['cid'], 'cat_path': o['cat_path'],
                    'name': o['name'], 'res': res, 'why': why, 'block': o['_block'], 'feed': o['_feed'],
                    'role': o['role'], 'direct_url': o.get('direct_url') or ''})
    return out, state, load3, category_map


def bath_section_of(category_map, url: str) -> str:
    try:
        return category_map.bath_section(url)
    except Exception:  # noqa: BLE001
        return ''


# --- отчёт --------------------------------------------------------------------------------------------
def read_csv(path: str) -> list[dict]:
    with open(path, encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def pick_examples(rows: list[dict], k: int = 10) -> list[dict]:
    """k примеров: жёсткие раньше мягких, по кругу между парами (роль → семья названия), чтобы не было одного класса."""
    pairs = collections.defaultdict(list)
    for r in sorted(rows, key=lambda r: (r['v'] != 'жёсткое', r['external_id'])):
        pairs[(r['v'], r['cat_role'], r['nf'] or r['pf'])].append(r)
    order = sorted(pairs, key=lambda p: (p[0] != 'жёсткое', -len(pairs[p])))
    out, i = [], 0
    while len(out) < k and any(pairs[p] for p in order):
        p = order[i % len(order)]
        if pairs[p]:
            out.append(pairs[p].pop(0))
        i += 1
    return out


def write_tsv(path: str, header: list, rows: list):
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\t'.join(header) + '\n')
        for r in rows:
            f.write('\t'.join(str(x).replace('\t', ' ').replace('\n', ' ') for x in r) + '\n')


def main_report(csv_path: str, out: str, scout_dir: str) -> int:
    os.makedirs(out, exist_ok=True)
    prods = read_csv(csv_path)
    feeds, fstate, load3, category_map = scan_feeds(scout_dir)
    shop_of = {}
    for r in prods:
        shop_of[int(r['shop_mid'])] = r['shop']
    for o in feeds:
        shop_of.setdefault(o['mid'], o['shop'])
    reason_of = {(o['mid'], o['eid']): (o['res'], o['why']) for o in feeds}
    feed_role = {(o['mid'], o['eid']): o['role'] for o in feeds}

    # --- сторона БД и сверка типа
    db = collections.defaultdict(collections.Counter)
    mism, stale = [], []
    blocked_mids = {m for m, v in fstate.items() if v[1] != 'свежий'}
    active_total = collections.Counter()
    for r in prods:
        mid = int(r['shop_mid'])
        db[mid]['всего_в_БД'] += 1
        db[mid]['статус_' + r['status']] += 1
        act = r['in_stock'] == 't' and r['status'] != 'archived'
        if not act:
            continue
        db[mid]['в_наличии_не_архив'] += 1
        key = (mid, r['external_id'])
        if key not in feed_role:
            db[mid]['нет_в_свежем_фиде'] += 1
        elif (feed_role[key] or '') != (r['cat_role'] or ''):
            db[mid]['роль_в_БД_не_равна_фиду'] += 1
            stale.append([r['shop'], r['external_id'], r['cat_role'] or '—', feed_role[key] or '—', r['name'][:90]])
        if mid in blocked_mids:
            db[mid]['источник_заблокирован'] += 1
        db[mid]['роль_' + (r['cat_role'] or '—')] += 1
        v, nf, nw, pf, tv = verdict(r['cat_role'], r['name'], r['params_tip'])
        db[mid]['v_' + v] += 1
        active_total[v] += 1
        if v in ('мягкое', 'жёсткое'):
            mism.append({'v': v, 'mid': mid, 'shop': r['shop'], 'external_id': r['external_id'], 'cat_role': r['cat_role'],
                         'nf': nf, 'nw': nw, 'pf': pf, 'tv': tv, 'name': r['name'], 'cat': r['category_path']})
        if v == 'без_типа':
            res, why = reason_of.get((mid, r['external_id']), ('нет в свежем фиде', ''))
            db[mid]['без_типа: ' + (res if not why else f'{res} — {why[:50]}')] += 1

    fc = collections.defaultdict(collections.Counter)
    for o in feeds:
        fc[o['mid']][o['res']] += 1
        fc[o['mid']]['всего_в_фиде'] += 1
    hdr = ['источник', 'mid', 'фид (состояние)', 'в фиде офферов', 'получило тип', 'принято без роли', 'известная категория — не берём',
           'НЕИЗВЕСТНАЯ категория', 'без категории', 'в БД всего', 'в наличии (не archived)', 'подтверждён', 'только категория',
           'мягкое расхождение', 'жёсткое расхождение', 'без типа', 'в наличии, но нет в свежем фиде', 'роль в БД ≠ роли по фиду']
    rows = []
    mids = sorted(set(db) | set(fc), key=lambda m: -db[m]['в_наличии_не_архив'])
    for m in mids:
        f, d = fc[m], db[m]
        st = fstate.get(m)
        rows.append([shop_of.get(m, m), m, f'{st[0]} ({st[1]})' if st else 'фида нет', f['всего_в_фиде'], f['тип'], f['принят_без_роли'],
                     f['известная_не_берём'], f['неизвестная_категория'], f['без_категории'], d['всего_в_БД'], d['в_наличии_не_архив'],
                     d['v_подтверждён'], d['v_только_категория'], d['v_мягкое'], d['v_жёсткое'], d['v_без_типа'],
                     d['нет_в_свежем_фиде'], d['роль_в_БД_не_равна_фиду']])
    tot = [sum(r[i] for r in rows) for i in range(3, 18)]
    rows.append(['ИТОГО', '', ''] + tot)
    write_tsv(os.path.join(out, 'istochniki.tsv'), hdr, rows)
    write_tsv(os.path.join(out, 'rol-v-baze-ne-ravna-fidu.tsv'), ['источник', 'external_id', 'роль в БД', 'роль по фиду сейчас', 'название'],
              sorted(stale, key=lambda r: (r[0], r[2], r[3])))
    role_rows = []
    for m in mids:
        for k, n in db[m].items():
            if k.startswith('роль_'):
                role_rows.append([shop_of.get(m, m), k[5:], n])
    write_tsv(os.path.join(out, 'roli-po-istochniku.tsv'), ['источник', 'роль в БД (в наличии, не archived)', 'число'],
              sorted(role_rows, key=lambda r: (r[0], -r[2])))

    # причины «без типа» в наличии и «принято без роли» в фиде
    why_rows = []
    for m in mids:
        for k, n in db[m].items():
            if k.startswith('без_типа:'):
                why_rows.append([shop_of.get(m, m), 'в БД, в наличии', k[10:], n])
    for (m, res, why), n in collections.Counter((o['mid'], o['res'], o['why'].split(':')[0]) for o in feeds if o['res'] == 'принят_без_роли').items():
        why_rows.append([shop_of.get(m, m), 'в фиде', f'{res} — {why}', n])
    write_tsv(os.path.join(out, 'bez-tipa-prichiny.tsv'), ['источник', 'где', 'причина', 'число'], sorted(why_rows, key=lambda r: (r[0], -r[3])))

    # расхождения: полный список, примеры, пары
    mism.sort(key=lambda r: (r['shop'], r['v'] != 'жёсткое', r['cat_role'], r['external_id']))
    write_tsv(os.path.join(out, 'raskhozhdeniya-polnyj.tsv'),
              ['вердикт', 'источник', 'external_id', 'роль каталога', 'семья по названию', 'слово в названии', 'семья по характеристике',
               'значение характеристики', 'название', 'категория'],
              [[r['v'], r['shop'], r['external_id'], r['cat_role'], r['nf'] or '', r['nw'] or '', r['pf'] or '', r['tv'], r['name'], r['cat']] for r in mism])
    ex = []
    for shop in sorted({r['shop'] for r in mism}):
        for r in pick_examples([x for x in mism if x['shop'] == shop], 10):
            ex.append([shop, r['v'], r['external_id'], r['cat_role'], r['nf'] or '—', r['pf'] or '—', r['name'][:110], r['cat'][:60]])
    write_tsv(os.path.join(out, 'raskhozhdeniya-primery.tsv'),
              ['источник', 'вердикт', 'external_id', 'роль каталога', 'по названию', 'по характеристике «Тип/Вид»', 'название', 'категория'], ex)
    pairs = collections.Counter((r['shop'], r['v'], r['cat_role'], r['nf'] or r['pf']) for r in mism)
    write_tsv(os.path.join(out, 'raskhozhdeniya-pary.tsv'), ['источник', 'вердикт', 'роль каталога', 'по названию', 'число'],
              [[*k, n] for k, n in sorted(pairs.items(), key=lambda kv: (kv[0][0], -kv[1]))])

    # категории без строки в правилах
    cats = collections.defaultdict(lambda: {'n': 0, 'ex': [], 'why': collections.Counter()})
    for o in feeds:
        if o['res'] == 'неизвестная_категория':
            k = ('нет строки в category-roles.json', o['mid'], o['cid'], o['cat_path'])
        elif o['res'] == 'известная_не_берём':
            if o['mid'] in category_map.HOFF_SHOPS:
                k = ('hoff: раздел без правила или отсев по названию', o['mid'], o['cid'], o['cat_path'])
            elif o['mid'] in category_map.BATH_SHOPS:
                k = ('sanok: раздел сайта без правила', o['mid'], bath_section_of(category_map, o['direct_url']), o['cat_path'])
            else:
                k = ('в карте как «не берём» (осознанный null)', o['mid'], o['cid'], o['cat_path'])
        elif o['res'] == 'без_категории':
            k = ('без категории вовсе', o['mid'], '', '')
        else:
            continue
        e = cats[k]
        e['n'] += 1
        e['why'][o['why']] += 1
        if len(e['ex']) < 2:
            e['ex'].append(o['name'][:60])
    crow = [[k[0], shop_of.get(k[1], k[1]), k[2], k[3], e['n'], '; '.join(f'{w or "—"} ×{n}' for w, n in e['why'].most_common(2)), ' | '.join(e['ex'])]
            for k, e in cats.items()]
    crow.sort(key=lambda r: (r[0] != 'нет строки в category-roles.json', -r[4]))
    write_tsv(os.path.join(out, 'kategorii-bez-stroki.tsv'),
              ['вид', 'источник', 'категория (id или раздел)', 'путь', 'товаров', 'причина (hoff/sanok)', 'примеры'], crow)

    # «не берём», но название ветки — слово типа мебели/света/текстиля: кандидаты на решение директора каталога (не автоперестановка)
    rmap = json.load(open(load3.ROLES_PATH, encoding='utf-8'))
    sus = []
    for k, e in cats.items():
        if not k[0].startswith('в карте как'):
            continue
        fam, w = first_family(k[3])
        if fam:
            sus.append([shop_of.get(k[1], k[1]), k[2], k[3], e['n'], fam, GROUP.get(fam, ''),
                        rmap.get(f'{k[1]}:{k[2]}', {}).get('why', '')[:90], ' | '.join(e['ex'])])
    sus.sort(key=lambda r: -r[3])
    write_tsv(os.path.join(out, 'ne-beryom-no-pokhozhe-na-mebel.tsv'),
              ['источник', 'категория (id)', 'путь', 'товаров в фиде', 'слово типа в названии ветки', 'класс', 'почему не берём (из карты)', 'примеры'], sus)
    # итог
    summ = {'в_БД_без_пути_категории': sum(1 for r in prods if not (r['category_path'] or '').strip()),
            'в_БД_всего': len(prods),
            'не_берём_но_ветка_с_словом_типа': {'веток': len(sus), 'офферов': sum(r[3] for r in sus)},
            'нет_в_свежем_фиде_в_наличии': sum(db[m]['нет_в_свежем_фиде'] for m in db),
            'роль_в_БД_не_равна_фиду': sum(db[m]['роль_в_БД_не_равна_фиду'] for m in db),'активный_каталог_в_наличии': sum(active_total.values()), 'по_вердикту': dict(active_total),
            'в_фидах_офферов': len(feeds), 'по_исходу_в_фидах': dict(collections.Counter(o['res'] for o in feeds)),
            'категорий_без_строки': sum(1 for r in crow if r[0].startswith('нет строки')),
            'товаров_в_категориях_без_строки': sum(r[4] for r in crow if r[0].startswith('нет строки')),
            'заблокированные_источники': {str(m): v for m, v in fstate.items() if v[1] != 'свежий'}}
    json.dump(summ, open(os.path.join(out, 'z195-svodka.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(json.dumps(summ, ensure_ascii=False, indent=1))
    return 0


# --- самопроверка -------------------------------------------------------------------------------------
def selftest() -> int:
    bad = []

    def chk(label, got, want):
        if got != want:
            bad.append(f'{label}: {got!r} ≠ {want!r}')
    chk('диван', verdict('диван', 'Диван-кровать Нова угловой')[0], 'подтверждён')
    chk('предлог', first_family('Диван со столиком')[0], 'диван')
    chk('для комода', first_family('Зеркало для комода')[0], 'зеркало')
    chk('жёсткое', verdict('шкаф', 'Стол обеденный Глазар')[0], 'жёсткое')
    chk('мягкое', verdict('кресло', 'Диван прямой')[0], 'мягкое')
    chk('кресло↔стул рабочий', verdict('стул рабочий', 'Кресло офисное')[0], 'подтверждён')
    chk('только категория', verdict('диван', 'Нова Лайт 200')[0], 'только_категория')
    chk('без типа', verdict(None, 'Диван')[0], 'без_типа')
    chk('характеристика', verdict('стул', 'Модель Альфа', json.dumps({'Тип': 'Кресла'}))[0], 'мягкое')
    chk('столешница не стол', first_family('Столешница дубовая')[0], None)
    chk('бренд не диван', first_family('Диванофф Нова')[0], None)
    chk('тумба под раковину', verdict('тумба под раковину', 'Тумба Дельта с раковиной')[0], 'подтверждён')
    chk('часы', verdict('часы', 'Часы настенные')[0], 'подтверждён')
    chk('ковёр', verdict('ковёр', 'Ковёр Лоскутный 160х230')[0], 'подтверждён')
    chk('карточка человеку', verdict('диван', 'Стул барный')[0], 'мягкое')
    chk('другой класс', verdict('диван', 'Зеркало настенное')[0], 'жёсткое')
    for b in bad:
        print('FAIL', b)
    print('selftest:', 'ok' if not bad else f'{len(bad)} FAIL', f'({16 - len(bad)}/16)')
    return 1 if bad else 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--csv')
    ap.add_argument('--out')
    ap.add_argument('--scout-dir', default='/home/pakar/igor/remlab/tools/scout')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if not (a.csv and a.out):
        ap.error('нужны --csv и --out')
    sys.exit(main_report(a.csv, a.out, a.scout_dir))
