#!/usr/bin/env python3
"""Z187 · размеры, шаги 4 и 2+3 плана Astra (поглощает Z136) — ТОЛЬКО ЧТЕНИЕ. В базу не пишет, платного нет, модели не трогает.

Что делает (по выгрузке `products-dims.csv` из devdb, `select` в `begin read only`, и выгрузке готовых ревизий):
  1. «магазин × тип × ось»: по каждой разобранной карточке (card_dims_flat) — из какого поля карточки взята ось (Дл, Гл, В), в какой единице записано
     число, сходится ли с тройкой «Ш×Г×В» из названия, не выбивается ли из типа, не нарушает ли правило типа. Вердикт строится по порогам ниже (одни
     для всех, без условий по номеру товара): «верим» / «верим с оговоркой» / «не верим без проверки» / «мало данных».
  2. Решение с основанием на каждого «нарушителя» правила типа (список a1, Z167-n23) и на предотобранные Z136. Нарушитель — карточка на проверку
     человеку, а не автоперестановка: размер из данных магазина (название, страница) показывается кандидатом, в каталог не пишется.
  3. Список готовых моделей (asset_revisions.status = 'generated'), у которых размер сменится, если принять кандидатов; число и список.

  z187_pravila.py --out <папка> [--products products-dims.csv] [--gotovye gotovye.csv] [--index candidates-index.json] [--selftest]
"""
import argparse
import collections
import csv
import datetime
import glob
import json
import os
import re
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mesh_c_dims as M  # noqa: E402
import razmer_yavnyj as RY  # noqa: E402

AXN = ('Дл', 'Гл', 'В')                       # оси результата card_dims_flat: Дл = большая из длины/ширины, Гл = глубина (нет — меньшая), В = высота
MIN_N = 30                                    # меньше карточек в группе — «мало данных», правило не выводим (правило dim_resolver: конвенцию мерить на выборке)
MIN_N_TITLE = 10                              # меньше карточек с тройкой в названии — сверка по названию не считается
T_UNIT = 0.01                                 # доля значений с неясной единицей, выше которой единицы не верим
T_TITLE = 0.90                                # доля совпадений с названием ниже порога — не верим
T_RULE = 0.05                                 # доля нарушений правил типа (по всему каталогу правило держится на ≥ 97 %) в группе выше порога — не верим
T_OUT = 0.02                                  # доля выбросов выше порога — не верим
OUT_K = 8                                     # выброс = больше медианы типа в 8 раз или меньше в 8 раз (ошибка единицы мм/см даёт ×10)
T_NOTSHOP = 0.20                              # доля значений не из данных магазина (вывод системы) выше порога — оговорка
T_EXPL = 0.90                                 # единица названа магазином (см/мм в самом значении) у ≥ 90 % карточек группы — «явная»
RULE_SHARE = 0.97                             # правило типа — доля ≥ 97 % (как у a1, Z167-n23)
NOT_FROM_SHOP = ('role_prior', 'unresolved', 'param-insane') + ('shape_rule',)   # значение выведено системой или отвергнуто, а не взято у магазина
SUBTIP = ('диван', 'шкаф', 'стол рабочий')    # типы, у которых правила считаются отдельно для «угловых» и «без угловых» (как у a1)
LETTER = {'w': 'Ш', 'd': 'Г', 'h': 'В'}
VERDICTS = ('верим', 'верим с оговоркой', 'не верим без проверки', 'мало данных')

# слова названия, по которым правило типа к товару не применимо (подтип) — общие, без привязки к номеру товара
SLOVA_PODTIP = re.compile(r'углов|п-образн|модульн|модуль\b|секци|трансформер', re.I)
SLOVA_NASTENNYE = re.compile(r'настен|навесн|подвесн|на стену', re.I)
SLOVA_KOMPLEKTUYUSCHEE = re.compile(r'дверк|дверц|опор[аыу]\b|опоры|ножк[аиу]|фурнитур|ручк[аиу]|комплектующ|подставк', re.I)
# слова названия «это другой тип»: (тип каталога, регулярка, что это)
SLOVA_DRUGOJ_TIP = (
    ('шкаф', re.compile(r'антресол|корзин|надстро|вешал|полк[аи]\b', re.I), 'антресоль/корзина/надстройка/вешалка/полка — не шкаф'),
    ('стул', re.compile(r'обеденн\w+ групп|комплект|стол\b|столик|табурет|пуф', re.I), 'группа/комплект/стол/табурет/пуф — не стул'),
    ('диван', re.compile(r'кроват|пуф\b|банкетк|подушк', re.I), 'кровать/пуф/банкетка — не диван'),
    ('комод', re.compile(r'зеркал|тумб[аы] под', re.I), 'зеркало/тумба — не комод'),
)


# ---------- числа и разбор ----------
def num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def close(a, b):
    return abs(a - b) <= max(1.0, 0.02 * max(a, b))


def unit_tok(raw):
    s = str(raw)
    if 'мм' in s:
        return 'мм'
    if re.search(r'(?<![а-яa-z])см', s, re.I):
        return 'см'
    if re.search(r'\d\s*м(?![а-я])', s):
        return 'м'
    return ''


def got_src(p):
    """Поля {L, W, D, H} как их собирает card_dims_flat + откуда (поле, сырое значение) + удался ли основной разбор."""
    main_cm, _ = M.card_dims(p)
    got, src = {}, {}
    for k, rx in M._KEYS.items():
        for name, v in p.items():
            if re.search(rx, name) and M._cm(v):
                got[k], src[k] = M._cm(v), (name, str(v))
    if main_cm is None:
        for k, name in M._FLAT.items():
            if k not in got and name in p:
                x = M._cm_flat(p[name])
                if x:
                    got[k], src[k] = x, (name, str(p[name]))
    return got, src, main_cm


def card_prov(p):
    """Разбор карточки как у card_dims_flat + откуда взята каждая ось результата. -> {'cm': (Дл, Гл, В), 'via': 'main'|'flat', 'ax': [(поле, сырое, единица)]*3} или None."""
    cm, _ = M.card_dims_flat(p)
    if cm is None:
        return None
    got, src, main_cm = got_src(p)
    lw = sorted((k for k in ('L', 'W') if k in got), key=lambda k: -got[k])
    k_dl = lw[0]
    k_gl = 'D' if 'D' in got else lw[1]
    ax = [(src[k][0], src[k][1], unit_tok(src[k][1])) for k in (k_dl, k_gl, 'H')]
    return {'cm': cm, 'via': 'main' if main_cm is not None else 'flat', 'ax': ax}


_TRI = re.compile(r'(\d+(?:[.,]\d+)?)\s*[xх×*]\s*(\d+(?:[.,]\d+)?)\s*[xх×*]\s*(\d+(?:[.,]\d+)?)(?!\s*(?:вт|w\b|ватт|в\b|v\b|лм|шт))', re.I)   # «5х60 Вт», «3x40W» — не размеры


def title_triple(name):
    """Последняя тройка «AxBxC» из названия (см; если следом «мм» — делится на 10) или None."""
    ms = list(_TRI.finditer(name or ''))
    if not ms:
        return None
    m = ms[-1]
    v = [float(g.replace(',', '.')) for g in m.groups()]
    if 'мм' in (name or '')[m.end():m.end() + 4].lower():
        v = [x / 10 for x in v]
    return tuple(v) if all(0 < x <= 500 for x in v) else None


def close_t(a, b):
    """Название и параметры одного магазина: совпадение с допуском max(2 см, 5 %) (регулировка высоты кресла, округление в названии)."""
    return abs(a - b) <= max(2.0, 0.05 * max(a, b))


def title_check(tri, cm):
    """Сверка тройки названия с (Дл, Гл, В) карточки: ('набор'|'часть'|'нет', [ось в названии?]*3) или None."""
    if not tri or not cm:
        return None
    hits = [any(close_t(c, t) for t in tri) for c in cm]
    a, b = sorted(tri), sorted(cm)
    if all(close_t(x, y) for x, y in zip(a, b)):
        return 'набор', hits
    return ('часть' if any(hits) else 'нет'), hits


def not_from_shop(ev_axis):
    s = str((ev_axis or {}).get('source') or '')
    return any(s.startswith(x) for x in NOT_FROM_SHOP) or (ev_axis or {}).get('value_source') not in ('param', 'composite', None)


# ---------- чтение ----------
def read_opisanie(path):
    """sku → описание магазина (выгрузка только для нарушителей и кандидатов Z136); нет файла — пусто."""
    if not path or not os.path.exists(path):
        return {}
    csv.field_size_limit(10 ** 9)
    with open(path, encoding='utf-8', newline='') as fh:
        return {r['sku']: r['description'] for r in csv.DictReader(fh)}


def yavnyj(r, opis):
    """Явный размер магазина по правилу Z60 (razmer_yavnyj): оси названы, единица «см» названа текстом магазина. -> (полный?, откуда по осям)."""
    y = RY.yavnye_razmery((r['name'] or '') + ' ' + opis.get(r['sku'], ''), r['p'])
    return y['polnyj'], y['istochnik']


def read_products(path):
    csv.field_size_limit(10 ** 9)
    out = []
    with open(path, encoding='utf-8', newline='') as fh:
        for r in csv.DictReader(fh):
            p = json.loads(r.get('params_dims') or '{}')
            ev = json.loads(r['dims_evidence']) if r.get('dims_evidence') else {}
            out.append({'sku': '%s:%s' % (r['shop_mid'], r['external_id']), 'shop': r['shop'], 'tip': r['cat_role'] or '', 'name': r['name'] or '',
                        'cat': r.get('category_path') or '', 'w': num(r['w_cm']), 'd': num(r['d_cm']), 'h': num(r['h_cm']), 'dia': num(r['dia_cm']),
                        'src': r.get('dims_source') or '', 'ev': ev, 'in_stock': r.get('in_stock') or '', 'status': r.get('status') or '',
                        'mesh': r.get('mesh_status') or '', 'p': p})
    return out


def harvest_sids(obj, acc=None):
    acc = set() if acc is None else acc
    if isinstance(obj, dict):
        if isinstance(obj.get('sid'), str):
            acc.add(obj['sid'])
        if obj.get('shop_mid') and obj.get('external_id'):
            acc.add('%s:%s' % (obj['shop_mid'], obj['external_id']))
        for v in obj.values():
            harvest_sids(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            harvest_sids(v, acc)
    return acc


# ---------- правила типа ----------
def beats(a, b):
    return a - b > max(1.0, 0.02 * b)


def grp_of(tip, name):
    if tip in SUBTIP:
        return tip + (' · угловые' if re.search('углов', name or '', re.I) else ' · без угловых')
    return tip


def groups_of(tip, name):
    g = grp_of(tip, name)
    return [tip, g] if g != tip else [tip]


def derive_rules(rows, minn=MIN_N, share=RULE_SHARE):
    """Правила «A>B» по типу (и подтипу) на меры каталога (w, d, h > 0): доля ≥ share при n ≥ minn. -> {группа: [(A, B, n, доля)]}."""
    by = collections.defaultdict(list)
    for r in rows:
        if r['w'] and r['d'] and r['h']:
            for g in groups_of(r['tip'], r['name']):
                by[g].append(r)
    rules = {}
    for g, rs in by.items():
        if len(rs) < minn:
            continue
        for a in 'wdh':
            for b in 'wdh':
                if a != b:
                    ok = sum(1 for r in rs if beats(r[a], r[b]))
                    if ok / len(rs) >= share:
                        rules.setdefault(g, []).append((a, b, len(rs), ok / len(rs)))
    return rules


def violated(rules, tip, name, w, d, h):
    """Какие правила нарушены тройкой (w, d, h): [(группа, A, B)]."""
    v = {'w': w, 'd': d, 'h': h}
    out = []
    for g in groups_of(tip, name):
        for a, b, _n, _s in rules.get(g, ()):
            if not beats(v[a], v[b]):
                out.append((g, a, b))
    return out


# ---------- шаг 1: магазин × тип × ось ----------
def verdict(m):
    """Вердикт по метрикам одной оси группы (пороги — константы наверху)."""
    if m['n'] < MIN_N:
        return 'мало данных', 'карточек %d < %d' % (m['n'], MIN_N)
    bad, soft = [], []
    title_ok = m['n_title'] >= MIN_N_TITLE and m['title_hit'] / m['n_title'] >= T_TITLE
    if m['unit_bad'] / m['n'] > T_UNIT:
        bad.append('единица неясна у %.1f %%' % (100 * m['unit_bad'] / m['n']))
    if m['n_title'] >= MIN_N_TITLE and not title_ok:
        bad.append('с названием сходится %.0f %% из %d' % (100 * m['title_hit'] / m['n_title'], m['n_title']))
    if m['viol'] / m['n'] > T_RULE:
        bad.append('нарушает правило типа у %.1f %%' % (100 * m['viol'] / m['n']))
    if m['out'] / m['n'] > T_OUT:
        bad.append('выбросы ×%d от медианы типа у %.1f %%' % (OUT_K, 100 * m['out'] / m['n']))
    if m['notshop'] / m['n'] > T_NOTSHOP:
        soft.append('значение выведено системой у %.0f %%' % (100 * m['notshop'] / m['n']))
    base = unit_basis(m)
    if base == 'распределение':
        soft.append('единицу магазин не назвал: «см» принято по распределению значений (ни одного > 400)')
    if bad:
        return 'не верим без проверки', '; '.join(bad + soft)
    if soft:
        return 'верим с оговоркой', '; '.join(soft)
    return 'верим', 'единица %s, с названием и правилами типа сходится' % ('названа магазином' if base == 'явная' else 'подтверждена названием')


def unit_basis(m):
    """Чем подтверждена единица оси группы: 'явная' (см/мм в самом значении), 'название' (числа равны тройке в названии), 'распределение' (только по значениям), 'неясна'."""
    if m['unit_bad'] / max(m['n'], 1) > T_UNIT:
        return 'неясна'
    if m['expl'] / m['n'] >= T_EXPL:
        return 'явная'
    if m['n_title'] >= MIN_N_TITLE and m['title_hit'] / m['n_title'] >= T_TITLE:
        return 'название'
    return 'распределение'


def shop_tip_axis(rows, rules, idx):
    """Таблица по группам (магазин, тип, ось). -> (строки таблицы, служебные данные по карточкам)."""
    parsed = []
    for r in rows:
        pv = card_prov(r['p'])
        if pv:
            parsed.append((r, pv))
    med = {}
    by_tip = collections.defaultdict(lambda: [[], [], []])
    for r, pv in parsed:
        for i in range(3):
            by_tip[r['tip']][i].append(pv['cm'][i])
    for t, cols in by_tip.items():
        med[t] = [statistics.median(c) if len(c) >= MIN_N else None for c in cols]
    acc = {}
    per_card = {}
    for r, pv in parsed:
        tri = title_triple(r['name'])
        tc = title_check(tri, pv['cm'])
        viol = violated(rules, r['tip'], r['name'], *pv['cm'])
        viol_ax = set()
        for _g, a, b in viol:
            viol_ax.update(('wdh'.index(a), 'wdh'.index(b)))
        per_card[r['sku']] = {'tri': tri, 'tc': tc, 'viol': viol, 'pv': pv}
        for i in range(3):
            key = (r['shop'], r['tip'], i)
            m = acc.setdefault(key, {'n': 0, 'idx': 0, 'via_flat': 0, 'srcs': collections.Counter(), 'units': collections.Counter(), 'unit_bad': 0, 'expl': 0,
                                     'n_title': 0, 'title_hit': 0, 'viol': 0, 'out': 0, 'notshop': 0, 'razn': 0, 'perest': 0})
            m['n'] += 1
            cat = [r['w'], r['d'], r['h']]
            if all(cat):
                ccm = pv['cm']
                if not close(ccm[i], cat[i]):
                    sa, sb = sorted(ccm[:2]), sorted(cat[:2])
                    if i < 2 and close(sa[0], sb[0]) and close(sa[1], sb[1]):
                        m['perest'] += 1                        # те же две горизонтали, Дл/Гл переставлены местами
                    else:
                        m['razn'] += 1                          # карточка и каталог дают разные числа
            m['idx'] += r['sku'] in idx
            m['via_flat'] += pv['via'] == 'flat'
            name, raw, u = pv['ax'][i]
            m['srcs'][name] += 1
            m['units'][u or 'без единицы'] += 1
            v = pv['cm'][i]
            if u in ('мм', 'м') or (not u and v > 400):
                m['unit_bad'] += 1
            m['expl'] += u == 'см'
            if tc:
                m['n_title'] += 1
                m['title_hit'] += tc[1][i]
            m['viol'] += i in viol_ax
            md = med[r['tip']][i]
            if md and (v < md / OUT_K or v > md * OUT_K):
                m['out'] += 1
            # ось результата → поле каталога: Дл ↔ w, Гл ↔ d, В ↔ h (источник значения в каталоге — dims_evidence)
            if i == 2:
                m['notshop'] += not_from_shop(r['ev'].get('h'))
            else:
                m['notshop'] += not_from_shop(r['ev'].get('w' if i == 0 else 'd'))
    table = []
    for (shop, tip, i), m in sorted(acc.items()):
        top = m['srcs'].most_common(2)
        mix = (top[1][1] / m['n']) if len(top) > 1 else 0.0
        v, why = verdict(m)
        table.append({'магазин': shop, 'тип': tip, 'ось': AXN[i], 'карточек': m['n'], 'в_индексе': m['idx'], 'плоскими_полями': m['via_flat'],
                      'поле_оси': top[0][0], 'доля_поля_%': round(100 * top[0][1] / m['n'], 1),
                      'второе_поле': top[1][0] if len(top) > 1 else '', 'доля_второго_%': round(100 * mix, 1),
                      'единицы': ' '.join('%s:%d' % kv for kv in m['units'].most_common()), 'единица_неясна': m['unit_bad'], 'единица_подтверждена': unit_basis(m),
                      'расходятся_с_каталогом': m['razn'], 'переставлены_дл_гл': m['perest'],
                      'с_тройкой_в_названии': m['n_title'], 'совпало_с_названием': m['title_hit'], 'нарушают_правило_типа': m['viol'],
                      'выбросы': m['out'], 'значение_не_из_магазина': m['notshop'], 'вердикт': v, 'почему': why})
    return table, per_card


def ok_perms(rules, tip, name, nums):
    """Перестановки трёх чисел магазина в (Ш, Г, В), при которых не нарушено ни одно правило типа."""
    import itertools
    return sorted({p for p in itertools.permutations(nums) if not violated(rules, tip, name, *p)})


# ---------- темы из задания: единицы, текстиль без высоты, кровати ----------
FLAT_TIPS = ('ковёр', 'плед', 'шторы', 'подушка')        # плоские предметы: высоты по природе нет (dimless.py: текстиль не в ROLES)
_SP = re.compile(r'(?<!\d)(\d{2,3})\s*[xх×*]\s*(\d{2,3})(?![\dxх×*])', re.I)


def edinicy(rows):
    """Единицы: что написано в значениях полей карточки (по магазинам) и как их прочитал каталог (dims_evidence). -> список строк."""
    c, ev = collections.Counter(), collections.Counter()
    for r in rows:
        p = r['p']
        for k, v in p.items():
            kind = 'основное' if k.startswith('Размеры:') else ('плоское' if k in M._FLAT.values() else None)
            if not kind:
                continue
            x = M._cm(v)
            u = unit_tok(v)
            c[(r['shop'], kind, u or 'без единицы', 'число > 400' if (x or 0) > 400 else 'число ≤ 400')] += 1
        for ax, d in r['ev'].items():
            if ax in ('w', 'd', 'h'):
                ev[(r['shop'], str(d.get('unit')), str(d.get('unit_source')))] += 1
    out = [{'раздел': 'значение поля карточки', 'магазин': k[0], 'вид_поля': k[1], 'единица_в_значении': k[2], 'число': k[3], 'n': n} for k, n in sorted(c.items())]
    out += [{'раздел': 'как прочитал каталог (dims_evidence)', 'магазин': k[0], 'вид_поля': '', 'единица_в_значении': 'каталог: %s (по %s)' % (k[1], k[2]), 'число': '', 'n': n} for k, n in sorted(ev.items())]
    return out


def tekstil(rows):
    """Плоские предметы (ковёр, плед, шторы, подушка): сколько карточек с двумя горизонталями без высоты, с высотой, без размеров. -> список строк."""
    c = collections.Counter()
    for r in rows:
        if r['tip'] not in FLAT_TIPS:
            continue
        got, _, _ = got_src(r['p'])
        hor = sum(1 for k in ('L', 'W', 'D') if k in got)
        kind = ('три меры' if hor >= 2 and 'H' in got else 'две горизонтали без высоты' if hor >= 2 else 'одна горизонталь' if hor == 1 else 'размеров нет')
        c[(r['shop'], r['tip'], kind)] += 1
    return [{'магазин': k[0], 'тип': k[1], 'в_карточке': k[2], 'n': n} for k, n in sorted(c.items())]


def krovati(rows, per):
    """Кровати: спальное место из названия (160x200) против габарита карточки; кровать меньше матраса — подозрительна. -> (сводка по магазинам, список подозрительных)."""
    s = collections.defaultdict(collections.Counter)
    bad = []
    for r in rows:
        if r['tip'] != 'кровать':
            continue
        s[r['shop']]['кроватей'] += 1
        pc = per.get(r['sku'])
        m = _SP.search(r['name'])
        if not m:                                              # нет в названии — смотрим подписи/значения полей про спальное место, матрас, бельевой ящик (там «для 160х200»)
            for k, v in r['p'].items():
                if re.search(r'спальн|матрас|ящик', k, re.I):
                    m = _SP.search(k) or (_SP.search(str(v)) if re.search(r'спальн', k, re.I) else None)
                    if m:
                        break
        if not pc:
            s[r['shop']]['карточка не разобрана'] += 1
            continue
        if not m:
            s[r['shop']]['спального места (название, подписи полей) нет'] += 1
            continue
        sp = sorted((float(m.group(1)), float(m.group(2))))
        if not (50 <= sp[0] <= 220 and 120 <= sp[1] <= 230):
            s[r['shop']]['пара в названии не похожа на матрас'] += 1
            continue
        s[r['shop']]['со спальным местом в названии'] += 1
        cm = sorted(pc['pv']['cm'][:2])
        if cm[0] >= sp[0] - 1 and cm[1] >= sp[1] - 1:
            s[r['shop']]['кровать ≥ матраса'] += 1
        else:
            s[r['shop']]['кровать МЕНЬШЕ матраса'] += 1
            bad.append({'sku': r['sku'], 'магазин': r['shop'], 'название': r['name'], 'спальное_место_из_названия': '×'.join('%g' % x for x in sp), 'карточка_дл_гл': '×'.join('%g' % x for x in pc['pv']['cm'][:2]),
                        'каталог_ш_г_в': '×'.join('%g' % r[k] if r[k] else '?' for k in 'wdh'), 'источник_каталога': r['src']})
    return [{'магазин': sh, **dict(c)} for sh, c in sorted(s.items())], bad


# ---------- шаг 2: решения по нарушителям ----------
def reshenie(r, pc, rules):
    """Решение с основанием по одной карточке-нарушителю. -> (решение, код, основание, кандидат_из_данных_магазина)."""
    name = r['name']
    cm = pc['pv']['cm'] if pc else None
    v = [r['w'], r['d'], r['h']]
    vio = violated(rules, r['tip'], name, *(v if all(v) else (0, 0, 0))) if all(v) else []
    txt = ', '.join('%s %s>%s' % (g, LETTER[a], LETTER[b]) for g, a, b in vio) or 'правило типа'
    name1 = re.sub(r'диван[- ]кроват\w*', 'диван', name, flags=re.I)         # «диван-кровать» — диван, не кровать
    if SLOVA_KOMPLEKTUYUSCHEE.search(name1):
        return 'правка типа (меры не трогаем)', 'T2', 'название: комплектующее/аксессуар (дверца, опора, ножка…), не предмет мебели типа «%s»; нарушено: %s' % (r['tip'], txt), ''
    if SLOVA_PODTIP.search(name1) and r['tip'] in ('диван', 'шкаф', 'стол рабочий', 'кровать'):
        return 'оставить', 'Z1', 'подтип по названию (угловой/П-образный/модульный) — правило типа к нему не применимо; нарушено: %s' % txt, ''
    for tip, rx, what in SLOVA_DRUGOJ_TIP:
        if r['tip'] == tip and rx.search(name1):
            return 'правка типа (меры не трогаем)', 'T1', 'название: %s; нарушено: %s' % (what, txt), ''
    if SLOVA_NASTENNYE.search(name):
        return 'оставить', 'Z3', 'настенное/навесное: высота меньше глубины законна; нарушено: %s' % txt, ''
    tri = title_triple(name)
    tc = title_check(tri, cm) if cm else None
    cat = [r['w'], r['d'], r['h']]
    if cm and all(cat) and not (close(cm[2], cat[2]) and ((close(cm[0], cat[0]) and close(cm[1], cat[1])) or (close(cm[0], cat[1]) and close(cm[1], cat[0])))):
        # каталог и карточка дают разные тройки
        if not violated(rules, r['tip'], name, *cm):
            return ('на проверку человеку', 'P5', 'каталог (%s) и карточка по параметрам (%s) расходятся; карточка правилу типа не противоречит, каталог — противоречит: %s%s'
                    % ('×'.join('%g' % x for x in cat), '×'.join('%g' % x for x in cm), txt, '; название подтверждает карточку' if tc and tc[0] == 'набор' else ''),
                    '×'.join('%g' % x for x in cm))
    eq = vio and all(abs(r[a] - r[b]) <= max(1.0, 0.02 * r[b]) for _g, a, b in vio)
    if eq and pc and pc['pv']['ax'][0][0] != pc['pv']['ax'][1][0] and all(r[k] for k in 'wd'):
        return 'оставить', 'Z5', 'Ш = Г в допуске, оба числа магазин дал в РАЗНЫХ полях (%s и %s) — квадратная/круглая форма, не дубль глубины; нарушено: %s' % (pc['pv']['ax'][0][0], pc['pv']['ax'][1][0], txt), ''
    if tc and tc[0] == 'набор':
        perms = ok_perms(rules, r['tip'], name, tri)
        if perms:
            best = min(perms, key=lambda q: sum(not close(q[i], cm[i]) for i in range(3)))
            return ('на проверку человеку', 'P6', 'числа магазина верны (название = параметры: %s), но порядок осей нарушает правило типа (%s); те же числа в порядке Ш×Г×В = %s правилам типа не противоречат'
                    % ('×'.join('%g' % x for x in tri), txt, '×'.join('%g' % x for x in best)), '×'.join('%g' % x for x in best))
        return 'оставить', 'Z4', 'магазин в названии и в параметрах даёт те же три числа %s, и ни один порядок осей правилам типа не удовлетворяет — форма необычная, размер верный; нарушено: %s' % ('×'.join('%g' % x for x in tri), txt), ''
    if tc and tc[0] in ('часть', 'нет'):
        return ('на проверку человеку', 'P1', 'название магазина даёт %s, карточка — %s: расхождение внутри данных магазина; нарушено: %s'
                % ('×'.join('%g' % x for x in tri), '×'.join('%g' % x for x in cm), txt), '')
    nf = [a for a in 'whd' if (r['ev'].get(a) or {}) and not_from_shop(r['ev'].get(a))]
    if nf:
        return ('на проверку человеку', 'P2', 'ось %s выведена системой (источник %s), не взята у магазина; нарушено: %s'
                % ('/'.join(LETTER[a] for a in nf), '/'.join(sorted({str(r['ev'][a].get('source')) for a in nf})), txt), '')
    if cm and any(x > 400 or x < 5 for x in cm):
        return 'на проверку человеку', 'P3', 'мера вне здравого диапазона (%s) — единица; нарушено: %s' % ('×'.join('%g' % x for x in cm), txt), ''
    return 'на проверку человеку', 'P4', 'вторых данных магазина (названия с тройкой) нет — сверка по странице магазина; нарушено: %s' % txt, ''


# ---------- Z187 ч.2: список «ждёт проверки человеком» для ворот Z188 (mesh_card_dims.load_review) ----------
HOLD_DECISIONS = {'на проверку человеку': 'проверить человеком', 'правка типа (меры не трогаем)': 'править тип'}


def proverka_cheloveka(dec, snimok, kbad=()):
    """Решения Z187 ч.1 → файл списка. Берутся ТОЛЬКО «на проверку человеку» (117) и «правка типа» (44); «оставить» и «нет в каталоге» — нет.
    Размеры и тип в файл не меняются и не подставляются: только sku, решение, код и основание (из данных магазина), кандидат — если он есть у магазина."""
    items = {}
    for d in sorted(dec, key=lambda d: d['sku']):
        res = HOLD_DECISIONS.get(d.get('решение'))
        if not res:
            continue
        e = {'reshenie': res, 'kod': d['код'], 'magazin': d.get('магазин', ''), 'tip': d.get('тип', ''), 'osnovanie': (d.get('основание') or '')[:240]}
        if d.get('кандидат_из_данных_магазина'):
            e['kandidat'] = d['кандидат_из_данных_магазина']
        items[d['sku']] = e
    for k in sorted(kbad, key=lambda k: k['sku']):       # кровати, у которых спальное место из названия меньше матраса (a5 ❓15 б, 29.12): только проверка человеком
        if k['sku'] not in items:
            items[k['sku']] = {'reshenie': 'проверить человеком', 'kod': 'K1', 'magazin': k.get('магазин', ''), 'tip': 'кровать',
                               'osnovanie': ('спальное место из названия %s больше габарита карточки %s: данные магазина противоречат друг другу'
                                             % (k.get('спальное_место_из_названия', ''), k.get('карточка_дл_гл', '')))[:240]}
    return {'_why': ('Z187 ч.2 (направление №7): карточки, у которых размеры нарушают правило «магазин × тип» (по данным магазина), ждут проверки человеком — '
                     'в НОВУЮ генерацию не идут (`mesh_queue.export` → `.waiting-size.json`, причина `ждёт_проверки_человеком`); размеры не меняются и не угадываются, '
                     'готовые модели не трогаются. Читает `mesh_card_dims.load_review`; пересчёт — `tools/scout/z187_pravila.py`. Убрать sku из списка — решение человека.'),
            '_edinica_hoff': ('hoff.ru: единица «см» в значениях не названа магазином — по распределению чисел «верим с оговоркой», выше не поднимать (a5 ❓15 в); '
                              'это пометка, а не задержка: товары hoff по ней не задерживаются, в каталог ничего не меняется'),
            '_snimok': snimok, 'n': len(items), 'po_resheniyu': dict(collections.Counter(v['reshenie'] for v in items.values())), 'items': items}


# ---------- main ----------
def write_tsv(path, rows, cols):
    with open(path, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh, delimiter='\t', lineterminator='\n')
        w.writerow(cols)
        for r in rows:
            w.writerow([r.get(c, '') for c in cols])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=False)
    ap.add_argument('--products', default=os.path.expanduser('~/remlab-logs/T-20261229-z187/products-dims.csv'))
    ap.add_argument('--gotovye', default=os.path.expanduser('~/remlab-logs/T-20261229-z187/gotovye.csv'))
    ap.add_argument('--opisanie', default=os.path.expanduser('~/remlab-logs/T-20261229-z187/opisanie.csv'))
    ap.add_argument('--index', default='/home/pakar/igor/remlab/tools/scout/candidates-index.json')
    ap.add_argument('--narushiteli', default=os.path.expanduser('~/remlab-logs/T-20261227-razmery-tipy/narushiteli.csv'))
    ap.add_argument('--z136', default=os.path.expanduser('~/remlab-logs/T-20261225-proverka/z136'))
    ap.add_argument('--z185', default=os.path.expanduser('~/remlab-logs/T-20261229-z185/z185-izmeneniya.tsv'))
    ap.add_argument('--z188', default=os.path.expanduser('~/remlab-logs/T-20261229-z188/z188-problemnye.tsv'))
    ap.add_argument('--snimok', default='', help='дата снимка в файле списка (по умолчанию сегодня)')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    os.makedirs(a.out, exist_ok=True)
    idx = set(json.load(open(a.index, encoding='utf-8'))['items'])
    rows = read_products(a.products)
    opis = read_opisanie(a.opisanie)
    by_sku = {r['sku']: r for r in rows}
    rules = derive_rules(rows)
    table, per = shop_tip_axis(rows, rules, idx)
    cols = ['магазин', 'тип', 'ось', 'карточек', 'в_индексе', 'плоскими_полями', 'поле_оси', 'доля_поля_%', 'второе_поле', 'доля_второго_%', 'единицы', 'единица_неясна',
            'единица_подтверждена', 'расходятся_с_каталогом', 'переставлены_дл_гл', 'с_тройкой_в_названии', 'совпало_с_названием', 'нарушают_правило_типа', 'выбросы', 'значение_не_из_магазина', 'вердикт', 'почему']
    write_tsv(os.path.join(a.out, 'pravila-magazin-tip-os.tsv'), table, cols)
    rule_rows = [{'группа': g, 'правило': '%s>%s' % (LETTER[x], LETTER[y]), 'n': n, 'доля_%': round(100 * s, 1)} for g, rs in sorted(rules.items()) for x, y, n, s in rs]
    write_tsv(os.path.join(a.out, 'pravila-tipa.tsv'), rule_rows, ['группа', 'правило', 'n', 'доля_%'])
    ed = edinicy(rows)
    write_tsv(os.path.join(a.out, 'edinicy.tsv'), ed, ['раздел', 'магазин', 'вид_поля', 'единица_в_значении', 'число', 'n'])
    tk = tekstil(rows)
    write_tsv(os.path.join(a.out, 'tekstil-bez-vysoty.tsv'), tk, ['магазин', 'тип', 'в_карточке', 'n'])
    kv, kbad = krovati(rows, per)
    kcols = sorted({k for x in kv for k in x if k != 'магазин'})
    write_tsv(os.path.join(a.out, 'krovati-spalnoe-mesto.tsv'), kv, ['магазин'] + kcols)
    write_tsv(os.path.join(a.out, 'krovati-menshe-matrasa.tsv'), kbad, ['sku', 'магазин', 'название', 'спальное_место_из_названия', 'карточка_дл_гл', 'каталог_ш_г_в', 'источник_каталога'])
    summ = {'карточек_в_выгрузке': len(rows), 'разобрано_card_dims_flat': len(per), 'в_индексе_разобрано': sum(1 for s in per if s in idx),
            'групп_магазин_тип_ось': len(table), 'вердикты': dict(collections.Counter(t['вердикт'] for t in table)),
            'карточек_по_вердиктам': dict(collections.Counter()), 'правил_типа': len(rule_rows)}
    cw = collections.Counter()
    for t in table:
        cw[t['вердикт']] += t['карточек']
    summ['карточек_по_вердиктам'] = dict(cw)
    summ['кровати_по_магазинам'] = kv
    summ['кроватей_меньше_матраса'] = len(kbad)
    summ['текстиль'] = dict(collections.Counter({x['в_карточке']: 0 for x in tk}))
    for x in tk:
        summ['текстиль'][x['в_карточке']] = summ['текстиль'].get(x['в_карточке'], 0) + x['n']
    # --- нарушители (список a1) ---
    ready = collections.defaultdict(list)
    if os.path.exists(a.gotovye):
        with open(a.gotovye, encoding='utf-8', newline='') as fh:
            for r in csv.DictReader(fh):
                ready[r['sku']].append(r)
    nar = []
    with open(a.narushiteli, encoding='utf-8', newline='') as fh:
        for r in csv.DictReader(fh):
            nar.append(r)
    nar_rows = collections.defaultdict(list)
    for r in nar:
        nar_rows[r['sku']].append(r)
    osn = {s for s, rs in nar_rows.items() if any('·' not in x['tip'] for x in rs)}
    summ['нарушители'] = {'строк_в_файле': len(nar), 'строк_подтипов': sum(1 for x in nar if '·' in x['tip']), 'sku_в_файле': len(nar_rows),
                          'sku_в_строках_основных_типов(264)': len(osn), 'sku_только_в_строках_подтипа': len(set(nar_rows) - osn),
                          'правила_этих_только_подтипа': sorted({x['tip'] + ' ' + x['pravilo'] for s in set(nar_rows) - osn for x in nar_rows[s]})}
    dec = []
    for sku in sorted(nar_rows):
        r = by_sku.get(sku)
        if not r:
            dec.append({'sku': sku, 'решение': 'нет в каталоге', 'код': 'N0', 'основание': 'товара уже нет в выгрузке devdb'})
            continue
        pc = per.get(sku)
        d, code, why, cand = reshenie(r, pc, rules)
        rv = ready.get(sku, [])
        yv, _ = yavnyj(r, opis)
        dec.append({'sku': sku, 'магазин': r['shop'], 'тип': r['tip'], 'название': r['name'], 'правила': '; '.join(sorted({'%s %s' % (x['tip'], x['pravilo']) for x in nar_rows[sku]})),
                    'в_264': 'да' if sku in osn else 'нет (только подтип)', 'каталог_ш_г_в': '×'.join('%g' % r[k] if r[k] else '?' for k in 'wdh'),
                    'карточка_дл_гл_в': '×'.join('%g' % x for x in pc['pv']['cm']) if pc else '', 'название_тройка': '×'.join('%g' % x for x in pc['tri']) if pc and pc['tri'] else '',
                    'источник_каталога': r['src'], 'явный_размер_магазина': 'да' if yv else 'нет', 'в_индексе': 'да' if sku in idx else 'нет', 'в_наличии': r['in_stock'], 'готовых_ревизий': len(rv),
                    'решение': d, 'код': code, 'основание': why, 'кандидат_из_данных_магазина': cand})
    dcols = ['sku', 'магазин', 'тип', 'название', 'правила', 'в_264', 'каталог_ш_г_в', 'карточка_дл_гл_в', 'название_тройка', 'источник_каталога', 'явный_размер_магазина', 'в_индексе', 'в_наличии', 'готовых_ревизий',
             'решение', 'код', 'основание', 'кандидат_из_данных_магазина']
    write_tsv(os.path.join(a.out, 'narushiteli-resheniya.tsv'), dec, dcols)
    prov = proverka_cheloveka(dec, a.snimok or datetime.date.today().isoformat(), kbad)
    with open(os.path.join(a.out, 'razmery-proverka-cheloveka.json'), 'w', encoding='utf-8') as fh:
        json.dump(prov, fh, ensure_ascii=False, indent=1)
    summ['ждёт_проверки_человеком'] = {'всего': prov['n'], **prov['po_resheniyu']}
    summ['решения_нарушителей'] = dict(collections.Counter(d['решение'] for d in dec))
    summ['решения_нарушителей_264'] = dict(collections.Counter(d['решение'] for d in dec if d.get('в_264') == 'да'))
    summ['коды_нарушителей'] = dict(collections.Counter(d['код'] for d in dec))
    # --- Z136 ---
    z = {}
    for fn, nm in (('spisok-vse.txt', 'список к к6 (53)'), ('somnitelnye-z136.json', 'отложенные (3)'), ('kandidaty-vse.json', 'все кандидаты (594)')):
        p = os.path.join(a.z136, fn)
        if not os.path.exists(p):
            continue
        z[nm] = set(open(p, encoding='utf-8').read().split()) if fn.endswith('.txt') else harvest_sids(json.load(open(p, encoding='utf-8')))
    z136 = []
    for nm, sids in z.items():
        for sku in sorted(sids):
            r = by_sku.get(sku)
            if not r:
                z136.append({'список': nm, 'sku': sku, 'решение': 'нет в каталоге devdb (консоли divan.ru из room_catalog — размер MCP страницы магазина)', 'код': 'Z0'})
                continue
            pc = per.get(sku)
            tri = pc['tri'] if pc else None
            axes = [next((t for t in table if t['магазин'] == r['shop'] and t['тип'] == r['tip'] and t['ось'] == AXN[i]), None) for i in range(3)]
            vs = [t['вердикт'] if t else 'нет данных' for t in axes]
            vio = pc['viol'] if pc else []
            if not pc:
                d, code, why = 'не берём', 'Z5', 'карточка не разобрана card_dims_flat (нет трёх мер магазина)'
            elif vio:
                d, code, why = 'на проверку человеку', 'Z6', 'нарушает правило типа: ' + ', '.join('%s %s>%s' % (g, LETTER[x], LETTER[y]) for g, x, y in vio)
            elif any(v == 'не верим без проверки' for v in vs):
                d, code, why = 'на проверку человеку', 'Z7', 'группа %s × %s: %s' % (r['shop'], r['tip'], '; '.join('%s — %s' % (AXN[i], t['почему']) for i, t in enumerate(axes) if t and t['вердикт'] == 'не верим без проверки'))
            elif yavnyj(r, opis)[0]:
                d, code, why = 'берём', 'Z12', 'явный размер магазина (правило Z60): оси названы, единица «см» названа его текстом (%s)' % '; '.join('%s — %s' % kv for kv in sorted(yavnyj(r, opis)[1].items()))
            elif pc['tc'] and pc['tc'][0] == 'набор':
                d, code, why = 'берём', 'Z8', 'размер из параметров магазина подтверждён тройкой в его названии (%s), единица — см' % '×'.join('%g' % x for x in tri)
            elif all(v == 'верим' for v in vs):
                d, code, why = 'берём', 'Z9', 'оси названы магазином, единица подтверждена (%s); правило «магазин × тип» — верим по всем осям' % '/'.join(t['единица_подтверждена'] for t in axes if t)
            elif all(v in ('верим', 'верим с оговоркой') for v in vs):
                d, code, why = 'берём с оговоркой', 'Z11', 'оси названы магазином; единицу магазин не назвал («см» по распределению значений группы %s × %s) — оговорка владельца TG 5053: единица должна быть подтверждена' % (r['shop'], r['tip'])
            else:
                d, code, why = 'на проверку человеку', 'Z10', 'в группе мало данных: ' + ' / '.join(vs)
            z136.append({'список': nm, 'sku': sku, 'магазин': r['shop'], 'тип': r['tip'], 'название': r['name'], 'размер_карточка_дл_гл_в': '×'.join('%g' % x for x in pc['pv']['cm']) if pc else '',
                         'источник_каталога': r['src'], 'решение': d, 'код': code, 'основание': why})
    zcols = ['список', 'sku', 'магазин', 'тип', 'название', 'размер_карточка_дл_гл_в', 'источник_каталога', 'решение', 'код', 'основание']
    write_tsv(os.path.join(a.out, 'z136-resheniya.tsv'), z136, zcols)
    zs = collections.defaultdict(collections.Counter)
    for x in z136:
        zs[x['список']][x['решение'].split(' (')[0]] += 1
    summ['z136'] = {k: dict(v) for k, v in zs.items()}
    # --- готовые модели, у которых размер сменится ---
    smena = []
    z185 = {}
    if os.path.exists(a.z185):
        with open(a.z185, encoding='utf-8', newline='') as fh:
            for r in csv.DictReader(fh, delimiter='\t'):
                z185.setdefault(r.get('sku', ''), []).append(r)
    z188 = collections.defaultdict(list)
    if os.path.exists(a.z188):
        with open(a.z188, encoding='utf-8', newline='') as fh:
            for r in csv.DictReader(fh, delimiter='\t'):
                if r.get('вид') != 'queued':
                    z188[r['sku']].append(r)
    cand = {d['sku']: d for d in dec if d.get('кандидат_из_данных_магазина')}
    seen_sku, by_cause = set(), collections.defaultdict(set)
    for sku, rv in sorted(ready.items()):
        r = by_sku.get(sku, {})
        for x in rv:
            try:
                job = json.loads(x['dims_cm_zadaniya'] or '{}')
            except ValueError:
                job = {}
            why = []
            if sku in cand:
                c = [float(t) for t in cand[sku]['кандидат_из_данных_магазина'].split('×')]
                if not job or any(job.get(k) is None or not close(float(job[k]), c[i]) for i, k in enumerate('wdh')):
                    why.append(('Z187', 'Z187 (%s): кандидат из данных магазина Ш×Г×В = %s, в задании %s' % (cand[sku]['код'], cand[sku]['кандидат_из_данных_магазина'], x['dims_cm_zadaniya'] or 'пусто')))
            for z in z185.get(sku, ()):
                if z.get('ось') == 'Дл' and job.get('w') is not None and not close(float(job['w']), float(z['стало_см'])):
                    why.append(('Z185', 'Z185 шаг 1: Дл %s→%s, в задании w=%s' % (z['было_см'], z['стало_см'], job['w'])))
            zz = [z for z in z188.get(sku, ()) if 'differs' in z.get('класс', '') or 'lost' in z.get('класс', '')]
            if zz:
                why.append(('Z188', 'Z188: задание расходится с карточкой/теряет ось (класс %s)' % '/'.join(sorted({z['класс'] for z in zz}))))
            if not why:
                continue
            for cz, _ in why:
                by_cause[cz].add(sku)
            smena.append({'sku': sku, 'ревизия': x['revision_key'], 'магазин': r.get('shop', ''), 'тип': r.get('tip', ''), 'название': r.get('name', ''), 'размер_в_задании': x['dims_cm_zadaniya'],
                          'размер_каталога_ш_г_в': '×'.join('%g' % r[k] if r.get(k) else '?' for k in 'wdh') if r else '', 'причины': '/'.join(sorted({cz for cz, _ in why})),
                          'почему_сменится': ' | '.join(t for _, t in why)})
            seen_sku.add(sku)
    write_tsv(os.path.join(a.out, 'gotovye-razmer-smenitsya.tsv'), smena, ['sku', 'ревизия', 'магазин', 'тип', 'название', 'размер_в_задании', 'размер_каталога_ш_г_в', 'причины', 'почему_сменится'])
    summ['готовые_ревизии_всего'] = sum(len(v) for v in ready.values())
    summ['готовые_sku_всего'] = len(ready)
    summ['сменится_ревизий'] = len(smena)
    summ['сменится_sku'] = len(seen_sku)
    summ['сменится_по_причинам_sku'] = {k: len(v) for k, v in sorted(by_cause.items())}
    summ['сменится_только_Z187_sku'] = len(by_cause['Z187'] - by_cause['Z185'] - by_cause['Z188'])
    summ['кандидатов_из_данных_магазина_Z187_sku'] = len(cand)
    summ['нарушителей_с_готовой_моделью_sku'] = sum(1 for d in dec if d.get('готовых_ревизий'))
    with open(os.path.join(a.out, 'z187-svodka.json'), 'w', encoding='utf-8') as fh:
        json.dump(summ, fh, ensure_ascii=False, indent=1)
    print(json.dumps(summ, ensure_ascii=False, indent=1))
    return 0


def selftest():
    ok = []

    def check(n, c):
        ok.append(bool(c))
        print(('ok   ' if c else 'FAIL ') + n)
    check('тройка в названии', title_triple('Кресло компьютерное TC 65х126х45 см') == (65.0, 126.0, 45.0))
    check('мм в названии → см', title_triple('Тумба 600x450x800 мм') == (60.0, 45.0, 80.0))
    check('нет тройки', title_triple('Диван Ренар') is None and title_triple('Шкаф 1000x2400x45 ') is None)
    check('набор', title_check((65, 126, 45), (126.0, 65.0, 45.0))[0] == 'набор' and title_check((65, 126, 45), (100.0, 60.0, 40.0))[0] == 'нет')
    check('единицы', unit_tok('100см') == 'см' and unit_tok('1630 мм') == 'мм' and unit_tok('2,4 м') == 'м' and unit_tok('81') == '')
    pv = card_prov({'Ширина': '60', 'Глубина': '177', 'Высота': '220'})
    check('Г>Ш: глубина один раз, оси из своих полей', pv['cm'] == (60.0, 177.0, 220.0) and [x[0] for x in pv['ax']] == ['Ширина', 'Глубина', 'Высота'] and pv['via'] == 'flat')
    pv = card_prov({'Размеры: Длина габаритная': '237см', 'Размеры: Высота габаритная': '85см', 'Размеры: Ширина габаритная': '170см'})
    check('основной разбор: Дл=Длина, Гл=Ширина (глубины нет)', pv['cm'] == (237.0, 170.0, 85.0) and pv['ax'][0][0].endswith('Длина габаритная') and pv['via'] == 'main')
    check('не разобрана → None', card_prov({'Цвет': 'белый'}) is None)
    check('строгое A>B с допуском', beats(100, 90) and not beats(100, 99.5) and not beats(50, 50))
    rows = [{'w': 100 + i, 'd': 50, 'h': 80, 'tip': 'комод', 'name': 'Комод'} for i in range(40)]
    check('правило выводится при доле ≥ 97 %', any(a == 'w' and b == 'd' for a, b, _n, _s in derive_rules(rows).get('комод', ())))
    check('вердикт: мало данных', verdict({'n': 5, 'unit_bad': 0, 'expl': 0, 'n_title': 0, 'title_hit': 0, 'viol': 0, 'out': 0, 'notshop': 0})[0] == 'мало данных')
    base = {'n': 100, 'unit_bad': 0, 'expl': 0, 'n_title': 50, 'title_hit': 50, 'viol': 0, 'out': 0, 'notshop': 0}
    check('вердикт: верим (единица подтверждена названием)', verdict(base)[0] == 'верим' and unit_basis(base) == 'название')
    check('вердикт: единица названа магазином', verdict({**base, 'expl': 100, 'n_title': 0, 'title_hit': 0})[0] == 'верим')
    check('вердикт: единицу магазин не назвал, названия нет → оговорка (по распределению)', verdict({**base, 'n_title': 0, 'title_hit': 0})[0] == 'верим с оговоркой')
    check('исключены «5х60 Вт» и «3x40W»', title_triple('Люстра 5х60х1 Вт') is None and title_triple('Бра 3x40x1W') is None)
    check('вердикт: единица неясна → не верим', verdict({**base, 'unit_bad': 5})[0] == 'не верим без проверки')
    check('вердикт: название не сходится → не верим', verdict({**base, 'title_hit': 40})[0] == 'не верим без проверки')
    check('вердикт: вывод системой → оговорка', verdict({**base, 'notshop': 30})[0] == 'верим с оговоркой')
    print('ИТОГ', sum(ok), 'из', len(ok))
    return 0 if all(ok) else 1


if __name__ == '__main__':
    sys.exit(main())
