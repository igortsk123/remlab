"""Z188 шаг 1 (№7, Astra 28.12): сколько стоящих и готовых заданий модели несут размеры не такие, как в карточке. ТОЛЬКО ЧТЕНИЕ.

Что считаем:
  стоящие  — mesh_jobs.status='queued': размеры задания = mesh_demand.dims (их берёт экспорт `mesh_queue.export`);
  готовые  — asset_revisions.status='generated': размеры, с которыми ушло задание, = manifest.input.dims_cm.
Сравнение с карточкой (products.w_cm/d_cm/h_cm/dia_cm; размеры только из данных магазина — источник dims_source в таблице не меняем).
Классы строки (первое подходящее):
  ok            — все оси, что есть в карточке, переданы и равны (допуск 0,5 см);
  lost          — у карточки ось есть, в задании её нет (None / пусто / нет ключа): «потеряно»;
  differs       — ось есть и там и там, но расходится больше допуска;
  card_empty    — в карточке нет ни одной оси: терять нечего (отдельная строка, не ошибка передачи);
Дополнительно: `required_ok` — выполнено ли условие генерации «w,d,h или dia,h заданы» (по размерам задания).
«Откуда потеряно» по стоящим — по форме строки спроса (код mesh_queue.py): priority 3 → demand_reserve (dims=None по построению);
priority 2 и dims пусто → основной отбор после вырезки / альтернативы сетов (dims=None по построению); priority 1–2 и словарь из null →
в сете/кандидатах у позиции размеров нет; словарь есть, но расходится → повторная запись очереди не обновляет dims (mesh_queue.py: on conflict без dims).
Платных запросов нет, база только на чтение (`begin read only`).

  python3 z188_dims_audit.py --out <папка>     # otchet.md + tsv
  python3 z188_dims_audit.py --selftest
"""
import json
import os
import subprocess
import sys

TOL = 0.5
AXES = ('w', 'd', 'h', 'dia')
CARD_COLS = ('w_cm', 'd_cm', 'h_cm', 'dia_cm')
PSQL = ['docker', 'exec', '-i', os.environ.get('SCOUT_PSQL_CONTAINER') or 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab',
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']
SEP = '\x1f'

CARD = "p.w_cm::text, p.d_cm::text, p.h_cm::text, p.dia_cm::text, p.dims_source, coalesce(p.shop,'')"
JOIN = ("left join mesh_demand d on d.sku = {k} "
        "left join products p on p.shop_mid::text || ':' || p.external_id = {k}")
SQL_QUEUED = ("select j.job_key, j.sku, j.status, coalesce(d.priority::text,''), coalesce(d.dims::text,''), " + CARD +
              " from mesh_jobs j " + JOIN.format(k='j.sku') + " where j.status = 'queued' order by j.sku")
SQL_READY = ("select r.revision_key, r.sku, r.status, coalesce(d.priority::text,''), coalesce((r.manifest->'input'->'dims_cm')::text,''), " + CARD +
             " from asset_revisions r " + JOIN.format(k='r.sku') + " where r.status = 'generated' order by r.sku, r.revision_key")


def _num(x):
    if x is None or x == '' or x == 'null':
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_dims(text: str):
    """Текст jsonb → (форма, {ось: число|None}): форма none (нет/пусто/null), allnull (словарь без чисел), dict."""
    t = (text or '').strip()
    if not t or t == 'null':
        return 'none', {a: None for a in AXES}
    try:
        o = json.loads(t)
    except ValueError:
        return 'none', {a: None for a in AXES}
    if not isinstance(o, dict):
        return 'none', {a: None for a in AXES}
    vals = {a: _num(o.get(a)) for a in AXES}
    return ('dict' if any(v is not None for v in vals.values()) else 'allnull'), vals


def required_ok(v: dict) -> bool:
    return (v['w'] is not None and v['d'] is not None and v['h'] is not None) or (v['dia'] is not None and v['h'] is not None)


def classify(entity: dict, card: dict, tol: float = TOL):
    """→ (класс, [оси]); entity/card — {w,d,h,dia: число|None}."""
    if all(card[a] is None for a in AXES):
        return 'card_empty', []
    lost = [a for a in AXES if card[a] is not None and entity[a] is None]
    if lost:
        return 'lost', lost
    diff = [a for a in AXES if card[a] is not None and entity[a] is not None and abs(card[a] - entity[a]) > tol]
    if diff:
        return 'differs', diff
    return 'ok', []


def origin(priority: str, shape: str, cls: str) -> str:
    """Откуда потеряно (для стоящих; по форме строки спроса)."""
    if cls in ('ok', 'card_empty'):
        return ''
    if priority == '':
        return 'нет строки спроса (задание без mesh_demand)'
    if shape == 'none':
        if priority == '3':
            return 'demand_reserve: резерв из БД кладёт dims=None'
        if priority == '1':
            return 'повторная запись очереди не обновляет dims: позиция уже в сете (priority 1), а строка создана источником без размеров'
        return 'основной отбор после вырезки / альтернативы сетов: dims=None по построению (priority ' + priority + ')'
    if shape == 'allnull':
        return 'сет/кандидаты: у позиции размеры пустые (словарь из null, priority ' + priority + ')'
    return 'повторная запись очереди не обновляет dims: в спросе размеры старые или неполные (priority ' + priority + ')'


def read_rows(sql: str, db=None) -> list[list[str]]:
    if db is not None:
        return db(sql)
    r = subprocess.run(PSQL, input='begin read only;\n' + sql + ';\ncommit;', capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[:300])
    return [ln.split(SEP) for ln in r.stdout.split('\n') if ln and ln not in ('BEGIN', 'COMMIT')]


def audit(kind: str, rows: list[list[str]]) -> list[dict]:
    out = []
    for r in rows:
        if len(r) != 11:
            continue
        key, sku, status, prio, dtext, w, d, h, dia, src, shop = r
        shape, ent = parse_dims(dtext)
        card = {'w': _num(w), 'd': _num(d), 'h': _num(h), 'dia': _num(dia)}
        cls, axes = classify(ent, card)
        out.append({'kind': kind, 'key': key, 'sku': sku, 'status': status, 'priority': prio, 'shape': shape,
                    'entity': ent, 'card': card, 'dims_source': src, 'shop': shop, 'cls': cls, 'axes': axes,
                    'required_ok': required_ok(ent), 'card_required_ok': required_ok(card),
                    'origin': origin(prio, shape, cls) if kind == 'queued' else ''})
    return out


def _fmt(v: dict) -> str:
    return '/'.join('' if v[a] is None else f'{v[a]:g}' for a in AXES)


def tsv(rows: list[dict]) -> str:
    head = ['вид', 'ключ', 'sku', 'статус', 'приоритет_спроса', 'форма_размеров_задания', 'размеры_задания_w/d/h/dia', 'размеры_карточки_w/d/h/dia',
            'источник_карточки', 'магазин', 'класс', 'оси', 'условие_генерации_по_заданию', 'условие_генерации_по_карточке', 'откуда_потеряно']
    lines = ['\t'.join(head)]
    for r in rows:
        lines.append('\t'.join([r['kind'], r['key'], r['sku'], r['status'], r['priority'], r['shape'], _fmt(r['entity']), _fmt(r['card']),
                                r['dims_source'], r['shop'], r['cls'], ','.join(r['axes']), 'да' if r['required_ok'] else 'нет',
                                'да' if r['card_required_ok'] else 'нет', r['origin']]))
    return '\n'.join(lines) + '\n'


def summary(rows: list[dict]) -> dict:
    s = {'всего': len(rows), 'sku': len({r['sku'] for r in rows})}
    for c in ('ok', 'lost', 'differs', 'card_empty'):
        s[c] = sum(1 for r in rows if r['cls'] == c)
    s['lost_или_differs'] = s['lost'] + s['differs']
    s['без_условия_генерации_у_задания'] = sum(1 for r in rows if not r['required_ok'])
    s['из_них_карточка_полная'] = sum(1 for r in rows if not r['required_ok'] and r['card_required_ok'])
    s['формы'] = {f: sum(1 for r in rows if r['shape'] == f) for f in ('none', 'allnull', 'dict')}
    s['по_осям_lost'] = {a: sum(1 for r in rows if r['cls'] == 'lost' and a in r['axes']) for a in AXES}
    s['по_осям_differs'] = {a: sum(1 for r in rows if r['cls'] == 'differs' and a in r['axes']) for a in AXES}
    s['по_магазинам_lost_или_differs'] = {}
    for r in rows:
        if r['cls'] in ('lost', 'differs'):
            s['по_магазинам_lost_или_differs'][r['shop']] = s['по_магазинам_lost_или_differs'].get(r['shop'], 0) + 1
    s['откуда'] = {}
    for r in rows:
        if r['origin']:
            s['откуда'][r['origin']] = s['откуда'].get(r['origin'], 0) + 1
    return s


def _selftest() -> int:
    bad = 0

    def chk(name, got, want):
        nonlocal bad
        if got != want:
            bad += 1
            print('FAIL', name, got, want)
    N = {a: None for a in AXES}
    card = {'w': 100.0, 'd': 50.0, 'h': 80.0, 'dia': None}
    chk('ok', classify({'w': 100.0, 'd': 50.4, 'h': 80.0, 'dia': None}, card), ('ok', []))
    chk('lost', classify(N, card), ('lost', ['w', 'd', 'h']))
    chk('lost1', classify({'w': 100.0, 'd': None, 'h': 80.0, 'dia': None}, card), ('lost', ['d']))
    chk('differs', classify({'w': 100.0, 'd': 51.0, 'h': 80.0, 'dia': None}, card), ('differs', ['d']))
    chk('card_empty', classify(N, N), ('card_empty', []))
    chk('parse none', parse_dims('')[0], 'none')
    chk('parse allnull', parse_dims('{"d": null, "h": null, "w": null, "dia": null}')[0], 'allnull')
    chk('parse dict', parse_dims('{"d": 5, "w": 6}')[0], 'dict')
    chk('required', required_ok({'w': 1, 'd': 1, 'h': None, 'dia': None}), False)
    chk('required dia', required_ok({'w': None, 'd': None, 'h': 70, 'dia': 40}), True)
    print(f'z188_dims_audit selftest: ошибок {bad}')
    return 1 if bad else 0


def main() -> int:
    if '--selftest' in sys.argv:
        return _selftest()
    if '--out' not in sys.argv:
        print(__doc__)
        return 0
    out = sys.argv[sys.argv.index('--out') + 1]
    os.makedirs(out, exist_ok=True)
    queued = audit('queued', read_rows(SQL_QUEUED))
    ready = audit('generated', read_rows(SQL_READY))
    allrows = queued + ready
    with open(os.path.join(out, 'z188-zadaniya-razmery.tsv'), 'w', encoding='utf-8') as f:
        f.write(tsv(allrows))
    with open(os.path.join(out, 'z188-problemnye.tsv'), 'w', encoding='utf-8') as f:
        f.write(tsv([r for r in allrows if r['cls'] in ('lost', 'differs') or not r['required_ok']]))
    res = {'стоящие (mesh_jobs queued)': summary(queued), 'готовые (asset_revisions generated)': summary(ready)}
    with open(os.path.join(out, 'z188-svodka.json'), 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
