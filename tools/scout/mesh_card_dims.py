"""Z188 шаг 2 (№7, Astra 28.12): ОДНО правило «размеры задания = размеры карточки (данные магазина)».

Раньше размеры в задание клали по-разному: сеты и кандидаты — из своих выгрузок, «основной отбор после вырезки», альтернативы сетов и резерв — `None`;
а повторная запись очереди (`on conflict` в `mesh_queue.run`) размеры не обновляла. Теперь:
  1. `apply_card_dims(want, db)` — после сборки спроса КАЖДОМУ товару ставит размеры из карточки (`products.w_cm/d_cm/h_cm/dia_cm`); оси, которой в карточке нет,
     остаётся прежнее значение источника (ось не затирается, не выдумывается);
  2. `UPSERT_DIMS_SQL` — повторная запись обновляет только оси, где пришло число (пустое не затирает старое, карточка главнее старого);
  3. `block_reason(dims)` — условие генерации «w,d,h или dia,h»: нет → задание НЕ уходит в Salad, причина кодом в лог и в список «ждёт размер»
     (`карточка_пуста` — нет ни одной оси; `обязательная_ось_пуста` — есть не все нужные).
Размеры только из данных магазина: ничего не вычисляем и не угадываем. Платного нет.

  python3 mesh_card_dims.py --dry --out <папка>     # СУХО, только чтение: сколько стоящих заданий исправила бы запись dims (число и список sku)
  python3 mesh_card_dims.py --selftest
"""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dimless as DL  # noqa: E402 — канон «без размеров можно только декор» (слово владельца TG 5663/5665) и «текстиль без высоты»

AXES = ('w', 'd', 'h', 'dia')
COLS = {'w': 'w_cm', 'd': 'd_cm', 'h': 'h_cm', 'dia': 'dia_cm'}
CARD_EMPTY = 'карточка_пуста'
AXIS_EMPTY = 'обязательная_ось_пуста'
CHUNK = 2000
TOL = 0.5

# повторная запись: размеры обновляются осями (пришедшее число главнее, пустое старое не затирает); jsonb null и «не объект» считаются пустым
UPSERT_DIMS_SQL = ("dims=(case when jsonb_typeof(mesh_demand.dims)='object' then mesh_demand.dims else '{}'::jsonb end) || "
                   "(case when jsonb_typeof(excluded.dims)='object' then jsonb_strip_nulls(excluded.dims) else '{}'::jsonb end)")


def num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def norm(dims) -> dict:
    d = dims if isinstance(dims, dict) else {}
    return {a: num(d.get(a)) for a in AXES}


def merge(source, card) -> dict:
    """Карточка главнее источника; оси, которой в карточке нет, остаётся значение источника."""
    s, c = norm(source), norm(card)
    return {a: (c[a] if c[a] is not None else s[a]) for a in AXES}


def required_ok(dims) -> bool:
    d = norm(dims)
    return (d['w'] is not None and d['d'] is not None and d['h'] is not None) or (d['dia'] is not None and d['h'] is not None)


def block_reason(dims, role=None) -> str:
    """'' — можно в генерацию; иначе код причины, по которой задание ждёт размер.
    Исключения — канон `dimless.py`, не новое правило: декор из DEKOR_BEZ_RAZMEROV пускаем без размеров, текстиль без высоты по природе — при двух мерах из трёх."""
    d = norm(dims)
    if required_ok(d):
        return ''
    if role and DL.mozhno_bez_razmerov(role):
        return ''
    if role and DL.bez_vysoty_po_prirode(role) and sum(d[a] is not None for a in ('w', 'd', 'h')) >= 2:
        return ''
    if all(v is None for v in d.values()):
        return CARD_EMPTY
    return AXIS_EMPTY


# ------------------------------------------------------------------ Z187 ч.2: «ждёт проверки человеком» (тот же список ожидания, что и «ждёт размер»)
# Товары, у которых размеры карточки нарушают правило «магазин × тип» (Z187 ч.1: 117 «на проверку человеку» + 44 «правка типа»), в НОВУЮ генерацию не идут,
# пока человек не решил: тот же путь, что `block_reason` (`mesh_queue.export` → `.waiting-size.json`), новых выключателей и ключей ворот нет. Размеры не
# меняются и не угадываются; готовые модели не трогаются (ворота — только на выдачу новой генерации). Список — `rules/razmery-proverka-cheloveka.json`
# (пересчёт — `z187_pravila.py`, снимок на дату в файле); убрать товар из списка = решение человека (правка файла видна в diff).
REVIEW = 'ждёт_проверки_человеком'
REVIEW_PATH = os.environ.get('SCOUT_RAZMERY_PROVERKA') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules', 'razmery-proverka-cheloveka.json')


def load_review(path=None) -> dict:
    """{sku: {'reshenie', 'kod', 'osnovanie', …}} из файла списка. БЕЗ «сбой → пускаем»: нет файла/битый JSON/нет `items` — исключение, выдача не идёт
    (деньги важнее простоя, как у фото-ворот)."""
    with open(path or REVIEW_PATH, encoding='utf-8') as f:
        d = json.load(f)
    items = d.get('items') if isinstance(d, dict) else None
    if not isinstance(items, dict):
        raise ValueError(f'{path or REVIEW_PATH}: нет словаря items')
    return items


def review_reason(sku, review) -> str:
    """'' — человеку не нужно; иначе `REVIEW`. Вызывать ПОСЛЕ `block_reason` (нет размера — причина «ждёт размер» главнее)."""
    return REVIEW if sku in review else ''


def missing_axes(dims) -> list:
    d = norm(dims)
    if required_ok(d):
        return []
    return [a for a in (('dia', 'h') if d['dia'] is not None else ('w', 'd', 'h')) if d[a] is None]


def _q(s) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def card_sql(skus) -> str:
    return ("select p.shop_mid::text || ':' || p.external_id, p.w_cm::text, p.d_cm::text, p.h_cm::text, p.dia_cm::text from products p "
            "where p.shop_mid::text || ':' || p.external_id in (" + ','.join(_q(s) for s in skus) + ')')


def load_card(skus, db) -> dict:
    """{sku: {w,d,h,dia}} из products (db — функция sql → строки-списки, как `mesh_queue.db`)."""
    skus = sorted(set(skus))
    out = {}
    for i in range(0, len(skus), CHUNK):
        for r in db(card_sql(skus[i:i + CHUNK])):
            if len(r) == 5:
                out[r[0]] = {a: num(v) for a, v in zip(AXES, r[1:])}
    return out


def apply_card_dims(want: dict, db) -> dict:
    """Спрос → тот же спрос с размерами по правилу «карточка главнее источника» (источник без размеров — словарь из карточки)."""
    card = load_card(list(want), db)
    out = {}
    for sku, v in want.items():
        nv = dict(v)
        nv['dims'] = merge(v.get('dims'), card.get(sku))
        out[sku] = nv
    return out


# ------------------------------------------------------------------ сухой прогон (только чтение)

PSQL = ['docker', 'exec', '-i', os.environ.get('SCOUT_PSQL_CONTAINER') or 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab',
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']


def _ro(sql: str) -> list:
    r = subprocess.run(PSQL, input='begin read only;\n' + sql + ';\ncommit;', capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:300])
    return [ln.split('\x1f') for ln in r.stdout.split('\n') if ln and ln not in ('BEGIN', 'COMMIT')]


def _cls(entity: dict, card: dict) -> str:
    if all(card[a] is None for a in AXES):
        return 'card_empty'
    if any(card[a] is not None and entity[a] is None for a in AXES):
        return 'lost'
    if any(card[a] is not None and abs(card[a] - entity[a]) > TOL for a in AXES):
        return 'differs'
    return 'ok'


def dry_rows(rows: list) -> list:
    """rows: [sku, статус_спроса, priority, роль, dims(текст)|'', card w,d,h,dia, магазин] → разбор «до/после»."""
    out = []
    for r in rows:
        if len(r) != 10:
            continue
        sku, st, prio, role, dtext, w, d, h, dia, shop = r
        try:
            before = norm(json.loads(dtext)) if dtext else norm(None)
        except ValueError:
            before = norm(None)
        card = {a: num(v) for a, v in zip(AXES, (w, d, h, dia))}
        after = merge(before, card)
        out.append({'sku': sku, 'status': st, 'priority': prio, 'role': role, 'shop': shop, 'before': before, 'after': after, 'card': card,
                    'cls_before': _cls(before, card), 'cls_after': _cls(after, card), 'changed': before != after,
                    'block_before': block_reason(before, role), 'block_after': block_reason(after, role), 'missing_after': missing_axes(after) if block_reason(after, role) else []})
    return out


def dry_summary(rows: list) -> dict:
    def n(pred):
        return sum(1 for r in rows if pred(r))
    s = {'строк': len(rows), 'sku': len({r['sku'] for r in rows}),
         'размеры_изменились_бы': n(lambda r: r['changed']),
         'до: lost': n(lambda r: r['cls_before'] == 'lost'), 'до: differs': n(lambda r: r['cls_before'] == 'differs'),
         'после: lost': n(lambda r: r['cls_after'] == 'lost'), 'после: differs': n(lambda r: r['cls_after'] == 'differs'),
         'исправлено (lost/differs → ok)': n(lambda r: r['cls_before'] in ('lost', 'differs') and r['cls_after'] == 'ok'),
         'card_empty': n(lambda r: r['cls_before'] == 'card_empty'),
         'без условия генерации до': n(lambda r: r['block_before']), 'без условия генерации после (ждёт размер)': n(lambda r: r['block_after']),
         'ждёт размер по причинам': {}, 'ждёт размер по ролям': {}}
    for r in rows:
        if r['block_after']:
            s['ждёт размер по причинам'][r['block_after']] = s['ждёт размер по причинам'].get(r['block_after'], 0) + 1
            s['ждёт размер по ролям'][r['role']] = s['ждёт размер по ролям'].get(r['role'], 0) + 1
    return s


def _fmt(v) -> str:
    return '/'.join('' if v[a] is None else f'{v[a]:g}' for a in AXES)


def dry_tsv(rows: list) -> str:
    head = ['sku', 'магазин', 'роль', 'приоритет', 'размеры_до_w/d/h/dia', 'размеры_карточки', 'размеры_после', 'класс_до', 'класс_после', 'ждёт_размер_после', 'каких_осей_нет']
    lines = ['\t'.join(head)]
    for r in rows:
        lines.append('\t'.join([r['sku'], r['shop'], r['role'], r['priority'], _fmt(r['before']), _fmt(r['card']), _fmt(r['after']),
                                r['cls_before'], r['cls_after'], r['block_after'], ','.join(r['missing_after'])]))
    return '\n'.join(lines) + '\n'


SQL_DRY_QUEUED = ("select d.sku, d.status, d.priority::text, coalesce(d.role,''), coalesce(d.dims::text,''), "
                  "p.w_cm::text, p.d_cm::text, p.h_cm::text, p.dia_cm::text, coalesce(p.shop,'') "
                  "from mesh_demand d join (select distinct sku from mesh_jobs where status='queued') j on j.sku = d.sku "
                  "left join products p on p.shop_mid::text || ':' || p.external_id = d.sku order by d.sku")
SQL_DRY_ALL = ("select d.sku, d.status, d.priority::text, coalesce(d.role,''), coalesce(d.dims::text,''), "
               "p.w_cm::text, p.d_cm::text, p.h_cm::text, p.dia_cm::text, coalesce(p.shop,'') "
               "from mesh_demand d left join products p on p.shop_mid::text || ':' || p.external_id = d.sku order by d.sku")


def _selftest() -> int:
    bad = 0

    def chk(name, got, want):
        nonlocal bad
        if got != want:
            bad += 1
            print('FAIL', name, got, want)
    chk('merge card wins', merge({'w': 1, 'd': 2, 'h': 3}, {'w': 10, 'd': None, 'h': 30, 'dia': None}), {'w': 10.0, 'd': 2.0, 'h': 30.0, 'dia': None})
    chk('merge none', merge(None, {'w': 5, 'd': 6, 'h': 7}), {'w': 5.0, 'd': 6.0, 'h': 7.0, 'dia': None})
    chk('block empty', block_reason(None), CARD_EMPTY)
    chk('block partial', block_reason({'w': 5, 'h': 7}), AXIS_EMPTY)
    chk('ok', block_reason({'w': 5, 'd': 6, 'h': 7}), '')
    chk('ok dia', block_reason({'dia': 40, 'h': 70}), '')
    chk('декор без размеров', block_reason(None, 'ваза'), '')
    chk('люстра без размеров', block_reason(None, 'люстра'), CARD_EMPTY)
    chk('подушка 2 из 3', block_reason({'w': 40, 'd': 40}, 'подушка'), '')
    chk('подушка (канон: декор без размеров)', block_reason({'w': 40}, 'подушка'), '')
    chk('плед без высоты 2 из 3', block_reason({'w': 40, 'd': 40}, 'плед'), '')
    chk('диван 2 из 3', block_reason({'w': 200, 'd': 90}, 'диван'), AXIS_EMPTY)
    chk('review есть', review_reason('1:a', {'1:a': {}}), REVIEW)
    chk('review нет', review_reason('1:b', {'1:a': {}}), '')
    print(f'mesh_card_dims selftest: ошибок {bad}')
    return 1 if bad else 0


def main() -> int:
    if '--selftest' in sys.argv:
        return _selftest()
    if '--dry' not in sys.argv or '--out' not in sys.argv:
        print(__doc__)
        return 0
    out = sys.argv[sys.argv.index('--out') + 1]
    os.makedirs(out, exist_ok=True)
    queued = dry_rows(_ro(SQL_DRY_QUEUED))
    every = dry_rows(_ro(SQL_DRY_ALL))
    res = {'стоящие задания (по спросу)': dry_summary(queued), 'весь спрос mesh_demand': dry_summary(every)}
    with open(os.path.join(out, 'z188-shag2-suhoj-stoyashchie.tsv'), 'w', encoding='utf-8') as f:
        f.write(dry_tsv(queued))
    with open(os.path.join(out, 'z188-shag2-suhoj.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
