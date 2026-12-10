#!/usr/bin/env python3
"""Конвейер С, вход этапа «Размеры»: карточки товаров пакета с габаритами (директор 10.12, приёмка Codex ход 44).

Правило (общее): габариты берём из `products`, а если их там нет — из `room_catalog` (товары спальни, прихожей, детской живут только там).
Порядок: 1) поля «Размеры: … габаритная» самой карточки `products` (params); 2) колонки `products.w_cm/d_cm/h_cm`;
3) params строки `room_catalog`; 4) колонки `room_catalog.w_cm/d_cm/h_cm`. Берётся первый ПОЛНЫЙ набор (его понимает `mesh_c_dims.card_dims`);
куски из разных источников не склеиваются. Нигде нет — карточка остаётся без габаритов и попадает в счётчик «без размеров».
Колонки пишутся в карточку как «Ширина габаритная» = w и «Длина габаритная» = d (не «Глубина»): у кроватей d больше w, и с ключом «Глубина»
`card_dims` взял бы d и за длину, и за глубину. Только чтение базы.

  mesh_c_cards.py <inputs.json {"mid:eid": {role, name}}> <cards.json>
  mesh_c_cards.py --selftest
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mesh_c_dims as DM  # noqa: E402

PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'),
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A']      # без ON_ERROR_STOP ошибка SQL даёт код 0 и пустой ответ
TABLES = ('products', 'room_catalog')                   # порядок = приоритет


def psql(sql):
    r = subprocess.run(PSQL, input=sql, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError('psql: ' + r.stderr[:400])
    return r.stdout


def query(table, keys):
    """SQL строк таблицы по ключам [(mid, eid)] -> json-массив; у room_catalog строк на товар несколько (комнаты) — порядок по комнате."""
    vals = ','.join("({},'{}')".format(int(m), str(e).replace("'", "''")) for m, e in keys)
    order = ' order by shop_mid, external_id' + (', room' if table == 'room_catalog' else '')
    return ("select coalesce(json_agg(t), '[]'::json) from (select shop_mid, external_id, params, w_cm, d_cm, h_cm "
            f"from {table} where (shop_mid, external_id) in ({vals}){order}) t;")


def from_columns(row):
    """Колонки w/d/h строки -> поля карточки или {} (набор неполный)."""
    if not all(row.get(k) for k in ('w_cm', 'd_cm', 'h_cm')):
        return {}
    return {'Размеры: Ширина габаритная': f"{row['w_cm']}см", 'Размеры: Длина габаритная': f"{row['d_cm']}см",
            'Размеры: Высота габаритная': f"{row['h_cm']}см"}


DIMS_KEY = r'^Размеры: .* габаритная$'


def merge(base, dims):
    """Карточка base, где все габаритные поля заменены на габаритные поля dims (наборы не склеиваются)."""
    return {**{k: v for k, v in base.items() if not re.match(DIMS_KEY, k)}, **{k: v for k, v in dims.items() if re.match(DIMS_KEY, k)}}


def sized(rows):
    """rows={таблица: [строки одного товара]} -> (params, источник | None)."""
    base = next((r.get("params") for t in TABLES for r in rows.get(t, []) if r.get("params")), None) or {}
    for table in TABLES:
        for row in rows.get(table, []):
            if DM.card_dims(row.get("params") or {})[0]:
                return merge(base, row["params"]), f"{table}.params"
        for row in rows.get(table, []):
            got = from_columns(row)
            if got:
                return merge(base, got), f"{table}.w/d/h"
    return base, None


def build(inputs, run=psql):
    """inputs={"mid:eid": {role, name}} -> (cards, источники {ключ: источник | None})."""
    keys = [tuple(k.split(':', 1)) for k in inputs]
    found = {}
    for table in TABLES:
        for row in json.loads(run(query(table, keys)).strip() or '[]'):
            found.setdefault(f"{row['shop_mid']}:{row['external_id']}", {}).setdefault(table, []).append(row)
    cards, src = {}, {}
    for k, v in inputs.items():
        params, src[k] = sized(json.loads(json.dumps(found.get(k, {}))))
        cards[k] = {'role': v.get('role'), 'name': v.get('name'), 'params': params}
    return cards, src


def report(src):
    n = {}
    for s in src.values():
        n[s or 'без размеров'] = n.get(s or 'без размеров', 0) + 1
    none = sorted(k for k, s in src.items() if not s)
    return 'карточек %d · %s · без размеров %d%s' % (len(src), ', '.join('%s %d' % kv for kv in sorted(n.items()) if kv[0] != 'без размеров'),
                                                     len(none), ': ' + ' '.join(none) if none else '')


def selftest():
    ok = []

    def check(name, cond):
        ok.append(bool(cond))
        print(('ok   ' if cond else 'FAIL ') + name)

    def full(w, d, h):
        return {'Размеры: Ширина габаритная': f'{w}см', 'Размеры: Длина габаритная': f'{d}см', 'Размеры: Высота габаритная': f'{h}см'}

    def row(eid, params=None, w=None, d=None, h=None):
        return {'shop_mid': 1, 'external_id': eid, 'params': params, 'w_cm': w, 'd_cm': d, 'h_cm': h}

    tables = {
        'products': [row('card', {**full(100, 40, 80), 'Материал': 'ЛДСП'}), row('cols', {'Материал': 'МДФ'}, 90, 45, 200),
                     row('half', {'Материал': 'ткань', 'Размеры: Высота габаритная': '999см'}, 90, None, 200)],
        'room_catalog': [row('card', None, 1, 1, 1), row('cols', None, 2, 2, 2), row('half', None, 120, 60, 75),
                         row('room', {'Цвет': 'белый'}, 158, 219, 111), row('two', None, 50, None, 90), row('two', None, 50, 30, 90)],
    }
    asked = []

    def fake(sql):
        t = re.search(r'from (products|room_catalog) where', sql).group(1)
        asked.append(sql)
        return json.dumps(tables[t])

    inputs = {f'1:{e}': {'role': 'x', 'name': e} for e in ('card', 'cols', 'half', 'room', 'two', 'none')}
    cards, src = build(inputs, fake)

    def cm(e):
        return DM.card_dims(cards[f'1:{e}']['params'])[0]

    check('есть в карточке products — берём её, room_catalog не перебивает', src['1:card'] == 'products.params' and cm('card') == (100, 40, 80))
    check('в params пусто — колонки products', src['1:cols'] == 'products.w/d/h' and cm('cols') == (90, 45, 200))
    check('у products набор неполный — запасной путь room_catalog', src['1:half'] == 'room_catalog.w/d/h' and cm('half') == (120, 60, 75))
    check('куски наборов не склеены (чужая высота 999 убрана), материал products сохранён', cards['1:half']['params']['Материал'] == 'ткань' and cm('half')[2] == 75)
    check('товара нет в products — размеры из room_catalog', src['1:room'] == 'room_catalog.w/d/h' and cards['1:room']['params']['Цвет'] == 'белый')
    check('кровать d > w: длина 219, глубина 158', cm('room') == (219, 158, 111))
    check('несколько комнат — первая строка с полным набором', cm('two') == (50, 30, 90))
    check('нигде нет — без габаритов и в счётчике', src['1:none'] is None and cm('none') is None and report(src).endswith('без размеров 1: 1:none'))
    check('в запросе room_catalog порядок по комнате, у products нет', 'external_id, room' in asked[1] and ', room' not in asked[0].split('order by')[1])
    check('кавычка в артикуле экранирована', "'a''b'" in query('products', [('1', "a'b")]))
    check('ошибка SQL не молчит: ON_ERROR_STOP', 'ON_ERROR_STOP=1' in PSQL)
    print('ИТОГ', sum(ok), 'из', len(ok))
    return all(ok)


def main(argv):
    if argv == ['--selftest']:
        return 0 if selftest() else 1
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[0], encoding='utf-8') as f:
        inputs = json.load(f)
    cards, src = build(inputs)
    with open(argv[1], 'w', encoding='utf-8') as f:
        json.dump(cards, f, ensure_ascii=False, indent=1)
    print(report(src))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
