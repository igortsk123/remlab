#!/usr/bin/env python3
"""ДОПУСК В НАБОРЫ /demo (разбор советника otvet-59 §6, слово директора 14.12).

Случай: ночная пересборка 14.12 поставила в set1 люстру с бракованной покраской — отбор пускал любую модель, которую никто не
смотрел. Правило: в наборы витрины встаёт только то, что есть в ПОСТОЯННОМ списке `data/demo/dopushcheny.json`, ключ —
(товар, sha модели): перекрашенная модель того же товара — снова новая. С прошлой версией витрины не сравниваем (она «отмыла»
бы всё, что раз туда попало). Брак из журнала решений (`mesh_decisions`) не проходит, даже если он в списке.

Набор с непроверенным предметом не выходит: вместо него — последний допущенный набор (`demo-dopushcheny-nabory.json`), нет
такого — прежний или новый без непроверенных предметов (место пустое, ❗). Списка нет или он не читается — сборка и выкладка
останавливаются, на сайте остаётся живая версия. В лентах замен, каталогах комнат и комплектах список не требуется —
оттуда убирается только брак из журнала решений; сколько там моделей без глаза, идёт строкой в обход.

  demo_dopusk.py --check <demo-data.json>     # перед выкладкой: код 1 — есть недопущенное
  demo_dopusk.py --posev <demo-data.json>     # первый посев списка и наборов (поверх существующего списка — отказ)
  demo_dopusk.py --godno <sid> [<sid>…]       # после «годен» глаза: предмет из «ждут глаза» — в список
  demo_dopusk.py --posev-lenty <demo-data.json>  # база «что уже было в лентах» для счёта новых моделей
"""
import copy
import hashlib
import json
import os
import sys

import atomic_io as _AIO

HERE = os.path.dirname(os.path.abspath(__file__))
FIELDS = ('items', 'decor')
FEED_CORE_ROLES = ('диван',)
NEW, BRAK = 'не в списке', 'брак в журнале'


class NoList(RuntimeError):
    """Списка допущенных нет или он не читается — ничего не выкладываем."""


def _path(env: str, default: str) -> str:
    return os.path.expanduser(os.environ.get(env) or default)


def list_path() -> str:
    return _path('DEMO_DOPUSK', os.path.join(HERE, '..', '..', 'data', 'demo', 'dopushcheny.json'))


def state_path() -> str:
    return _path('DEMO_DOPUSK_STATE', '~/scout-scenes/demo-dopushcheny-nabory.json')


def wait_path() -> str:
    return _path('DEMO_DOPUSK_WAIT', '~/scout-scenes/demo-zhdut-glaza.json')


def model_sha(msid: str) -> str:
    """Первые 16 знаков sha256 модели из галереи; модели нет (плоскость, ткань) — «-»."""
    p = os.path.join(_path('DEMO_DOPUSK_GALLERY', '~/scout-scenes/mesh-pilot-gallery'), msid or '', 'model.glb')
    if not msid or not os.path.isfile(p):
        return '-'
    with open(p, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]


def load_list() -> set:
    try:
        with open(list_path(), encoding='utf-8') as f:
            out = {(r['sid'], r['sha']) for r in json.load(f)['items']}
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise NoList(f'список допущенных не читается ({list_path()}): {repr(e)[:120]}') from e
    if not out:
        raise NoList(f'список допущенных пуст ({list_path()})')
    return out


def load_rejected() -> frozenset:
    """'mid:eid' из журнала решений. База не ответила — журнал и посев без неё (громко)."""
    import mesh_decisions as MD
    if os.environ.get('DEMO_DOPUSK_NO_DB') == '1':
        return frozenset(MD.load(with_db=False))
    try:
        return frozenset(MD.load())
    except Exception as e:  # noqa: BLE001 — без базы брак из файлов всё равно действует
        print(f'WARN:demo_dopusk: журнал решений без базы: {repr(e)[:120]}', flush=True)
        return frozenset(MD.load(with_db=False))


def is_brak(sku: dict, rejected) -> bool:
    """Одна проверка брака для наборов, лент и комплектов: по товару или по модели, которую он показывает."""
    return any(s and s.replace('_', ':', 1) in rejected for s in (str(sku.get('sid') or ''), str(sku.get('msid') or '')))


def verdict(sku: dict, allowed: set, rejected, sha_of=model_sha) -> str | None:
    sid, msid = str(sku.get('sid') or ''), str(sku.get('msid') or '')
    if is_brak(sku, rejected):
        return BRAK
    if not sid or (sid, sha_of(msid)) not in allowed:
        return NEW
    return None


def bad_items(variant: dict, allowed: set, rejected, sha_of=model_sha) -> list:
    """[(поле, предмет, причина)] — предметы набора, которым на витрину нельзя."""
    out = []
    for field in FIELDS:
        for x in variant.get(field) or []:
            why = verdict(x['sku'], allowed, rejected, sha_of) if x.get('sku') else None
            if why:
                out.append((field, x, why))
    return out


def _available(sid: str) -> bool:
    from catalog_media import available
    mid, _, eid = sid.partition('_')
    return bool(available(mid, eid))


def _fresh_prices(data: dict) -> dict:
    """{sid: карточка новой сборки} — цены в возвращённом наборе берём свежие."""
    out = {}
    for feed in (data.get('feeds') or {}).values():
        for p in feed:
            if p.get('sid'):
                out[p['sid']] = p
    for v in data.get('variants') or []:
        for field in FIELDS:
            for x in v.get(field) or []:
                sku = x.get('sku') or {}
                if sku.get('sid'):
                    out[sku['sid']] = sku
    return out


def _size(x: dict) -> tuple:
    sku = x.get('sku') or {}
    return x.get('w') or sku.get('w'), x.get('d') or sku.get('d')


def substitute(field: str, x: dict, base: dict, pool: list, available) -> dict | None:
    """Замена по месту: первый допущенный предмет той же роли, в наличии и не крупнее (шире не более чем на 0 см, уже — до 40;
    глубже — нет, мельче — до 10) — на том же месте ничего не наедет. Сначала из наборов того же стиля. Нет такого — None."""
    w0, d0 = _size(x)
    taken = {(y.get('sku') or {}).get('sid') for f in FIELDS for y in base.get(f) or []}
    found = []
    for style, f, y in pool:
        sid = y['sku'].get('sid')
        if f != field or y.get('role') != x.get('role') or y.get('strategy') != x.get('strategy') or sid in taken:
            continue
        w, d = _size(y)
        if w0 and d0:
            if not (w and d and w0 - 40 <= w <= w0 and d0 - 10 <= d <= d0):
                continue
        try:
            if not available(sid):
                continue
        except Exception:  # noqa: BLE001 — наличие не проверилось: не берём
            continue
        found.append((style != base.get('style'), (w0 or 0) - (w or 0) + (d0 or 0) - (d or 0), sid, y))
    if not found:
        return None
    y = min(found, key=lambda t: t[:3])[3]
    out = copy.deepcopy(x)
    out['sku'] = copy.deepcopy(y['sku'])
    for k in ('w', 'd', 'h', 'dims_src'):
        if k in out and y.get(k) is not None:
            out[k] = y[k]
    return out


def lanes(data: dict) -> list:
    """[(контейнер, роль)] всех лент замен: `feeds` и каталоги комнат (`<тип>_catalog`)."""
    boxes = [data.get('feeds') or {}] + [c['roles'] for k, c in data.items()
                                          if k.endswith('_catalog') and isinstance(c, dict) and isinstance(c.get('roles'), dict)]
    return [(box, role) for box in boxes for role in list(box)]


def lane_brak(data: dict, rejected) -> list:
    """Всё забракованное, что ещё предлагается гостю: ленты замен, каталоги комнат и комплекты."""
    rows = [p for box, role in lanes(data) for p in box[role]] + list(data.get('sofa_feed') or [])
    rows += [p for kit in data.get('sets') or [] for p in (kit.get('roles') or {}).values()]
    return [p for p in rows if is_brak(p, rejected)]


def clean_lanes(data: dict, rejected) -> list:
    """Брак из лент, каталогов и комплектов вон (меняет `data`); → строки журнала."""
    shown = lane_brak(data, rejected) + [x['sku'] for v in data.get('variants') or [] for f in FIELDS for x in v.get(f) or []
                                         if x.get('sku') and is_brak(x['sku'], rejected)]
    if not shown:
        return []
    urls = {p.get('url') for p in shown if p.get('url')}         # у товара комплекта нет sid — узнаём по ссылке
    removed = {p.get('sid') for p in lane_brak(data, rejected)}
    for box, role in lanes(data):
        box[role] = [p for p in box[role] if not is_brak(p, rejected)]
        if not box[role] and box is data.get('feeds'):
            del box[role]
    if 'sofa_feed' in data:
        data['sofa_feed'] = [p for p in data['sofa_feed'] if not is_brak(p, rejected)]
    kits, fixed, dropped = [], 0, 0
    for kit in data.get('sets') or []:
        ok = True
        for role, p in list((kit.get('roles') or {}).items()):
            if p.get('url') not in urls and not is_brak(p, rejected):
                continue
            # замена — ближайший не шире из очищенной ленты; нет такого — комплект не показываем (без дивана он не комплект)
            pool = [c for c in (data.get('feeds') or {}).get(role.split(' ')[0]) or []
                    if c.get('img') and c.get('url') not in urls and (c.get('w') or 0) <= (p.get('w') or 0)]
            if not pool:
                ok = False
                break
            kit['roles'][role] = dict(max(pool, key=lambda c: c.get('w') or 0))
            fixed += 1
        if ok:
            kit['sum'] = sum((p.get('price') or 0) for p in kit['roles'].values())
            kits.append(kit)
        else:
            dropped += 1
    if 'sets' in data:
        data['sets'] = kits
    return [f'DIGEST:/demo: из лент замен убрано забракованного: {len(removed)}; в комплектах заменено {fixed}, комплектов снято {dropped}']


def baseline_path() -> str:
    return _path('DEMO_DOPUSK_LENTA', os.path.join(HERE, '..', '..', 'data', 'demo', 'lenta-do-1412.json'))


def lane_models(data: dict, sha_of=model_sha) -> dict:
    """{(модель, sha): [товары]} — модели, которые можно поставить заменой."""
    out, shas = {}, {}
    for box, role in lanes(data):
        for p in box[role]:
            msid = str(p.get('msid') or '')
            if not msid:
                continue
            if msid not in shas:
                shas[msid] = sha_of(msid)
            if shas[msid] != '-':
                out.setdefault((msid, shas[msid]), []).append(str(p.get('sid') or ''))
    return out


def new_in_lanes(data: dict, allowed: set, sha_of=model_sha) -> str:
    """Строка обхода: сколько моделей в лентах не смотрел глаз (сверх того, что было в лентах до 14.12)."""
    old = {tuple(r) for r in _read(baseline_path(), {}).get('models', [])}
    n = sum(1 for (msid, sha), sids in lane_models(data, sha_of).items()
            if (msid, sha) not in old and not any((sid, sha) in allowed for sid in sids))
    return f'DIGEST:новых моделей в лентах: {n}' + (' (не смотрены глазом; сверх ленты до 14.12)' if old else
                                                    ' (не смотрены глазом; базы ленты до 14.12 нет — это все)')


def seed_lanes(path: str) -> int:
    if os.path.exists(baseline_path()):
        print(f'demo_dopusk: база ленты уже есть ({baseline_path()}) — посев не повторяется')
        return 1
    with open(path, encoding='utf-8') as f:
        models = sorted(lane_models(json.load(f)))
    os.makedirs(os.path.dirname(baseline_path()), exist_ok=True)
    _AIO.write_json(baseline_path(), {'_about': 'Модели (модель, sha), что уже были в лентах замен до пересборки 14.12 18:12: в счёте '
                                               '«новых моделей в лентах» не идут. Глазом они НЕ приняты — это не список допущенных.',
                                      'models': [list(m) for m in models]}, ensure_ascii=False, indent=1)
    print(f'demo_dopusk: база ленты — моделей {len(models)}')
    return 0


def has_sofa(v: dict) -> bool:
    return any(x.get('role') == 'диван' for x in v.get('items') or [])


def gate(data: dict, prev: dict | None, allowed: set, rejected, state: dict, sha_of=model_sha, available=_available):
    """Меняет `data['variants']` и `state`; → ({(sid, sha): карточка «ждёт глаза»}, строки журнала)."""
    before = {v.get('id'): v for v in (prev or {}).get('variants') or []}
    fresh = _fresh_prices(data)
    waiting, lines = {}, []
    for i, v in enumerate(data.get('variants') or []):
        vid = v.get('id')
        bad = bad_items(v, allowed, rejected, sha_of)
        for _, x, why in bad:
            if why != NEW:
                continue
            sku = x['sku']
            key = (str(sku.get('sid') or ''), sha_of(str(sku.get('msid') or '')))
            card = waiting.setdefault(key, {'sid': key[0], 'sha': key[1], 'msid': sku.get('msid'), 'role': x.get('role'),
                                            'name': sku.get('name'), 'img': sku.get('img'), 'tint': sku.get('tint'), 'yaw': sku.get('yaw'),
                                            'variants': []})
            card['variants'].append(vid)
        if not bad:
            state[vid] = copy.deepcopy(v)
            continue
        olds = [o for o in (state.get(vid), before.get(vid)) if o]
        # прежний набор без дивана (флаг `core_lost` с прошлой ночи) «чистым» не считается: иначе на пустом месте нечего заменять и замена не встаёт никогда
        solid = [o for o in olds if not o.get('core_lost')]
        clean = next((o for o in solid if not bad_items(o, allowed, rejected, sha_of)), None)
        base = copy.deepcopy(clean or (solid[0] if solid else (olds[0] if olds else v)))
        pool = [(o.get('style'), f, y) for o in list(state.values()) + data['variants'] for f in FIELDS for y in o.get(f) or []
                if y.get('sku') and not verdict(y['sku'], allowed, rejected, sha_of)]
        # диван ядра ищется и в ленте: допущенный диван, которого нет ни в одном наборе, всё равно годится на место снятого (владелец TG 8095)
        pool += [(y.get('style'), 'items', {'role': role, 'sku': y, 'w': y.get('w'), 'd': y.get('d'), 'h': y.get('h')})
                 for role in FEED_CORE_ROLES for y in (data.get('feeds') or {}).get(role) or [] if y.get('sid') and not verdict(y, allowed, rejected, sha_of)]
        for field in FIELDS:
            for n, x in reversed(list(enumerate(base.get(field) or []))):
                sku = x.get('sku')
                if not sku:
                    continue
                sid = str(sku.get('sid') or '')
                why = verdict(sku, allowed, rejected, sha_of)
                upd = fresh.get(sid) or {}
                for k in ('price', 'price_at', 'price_basis'):
                    if upd.get(k) is not None:
                        sku[k] = upd[k]
                gone = False
                if sid:
                    try:
                        gone = not available(sid)
                    except Exception as e:  # noqa: BLE001 — наличие не проверилось: держим, но видно
                        lines.append(f'WARN:demo_dopusk: {vid}: наличие {sid} не проверено: {repr(e)[:80]}')
                if not why and not gone:
                    continue
                reason = why or 'снят с продажи'
                repl = substitute(field, x, base, pool, available)
                if repl:
                    base[field][n] = repl
                    lines.append(f'DIGEST:/demo {vid}: {x.get("role")} {sid} — {reason}, на его месте допущенный {repl["sku"]["sid"]}')
                elif why or field == 'decor':
                    del base[field][n]
                    lines.append(f'DIGEST:!/demo {vid}: {x.get("role")} {sid} — {reason}, замены из допущенных нет: место пустое')
                else:
                    lines.append(f'DIGEST:!/demo {vid}: {x.get("role")} {sid} — {reason}, замены из допущенных нет: стоит, нужен глаз')
        # НИ ОДИН НАБОР НЕ СКРЫВАЕТСЯ (владелец TG 5697, директор 16.12; отменяет otvet-63 §1 / d88489674): сняли диван, а замены нет → набор
        # выходит с пустым местом и строкой ❗ в обходе; новая модель встанет, когда станет «годен». Такой набор не запоминаем: иначе следующей
        # ночью он сошёл бы за «последний допущенный» и диван с его местом пропал бы насовсем
        base.pop('core_lost', None)
        lost = (v.get('room_id') or 'living') == 'living' and any(has_sofa(o) for o in olds + [v]) and not has_sofa(base)
        if lost:
            # картины висят «над диваном» — без него им не на чем висеть (в цене без 3D): вместе с диваном уходят; ворота «в цене — в 3D»
            # (`priced_vs_3d.violations`) по флагу `core_lost` пропускают именно эту дыру ядра строкой WARN (владелец TG 5697 против ядра 13.11)
            base['decor'] = [x for x in base.get('decor') or [] if str(x.get('role') or '').split(' ')[0] != 'картина']
            base['core_lost'] = ['диван']
            lines.append(f'DIGEST:!/demo {vid}: гостиная «{v.get("style")}» без дивана — выходит с пустым местом до замены: '
                         + '; '.join(dict.fromkeys(f'диван {x["sku"].get("sid")} — {why}' for o in olds + [v]
                                                   for _, x, why in bad_items(o, allowed, rejected, sha_of) if x.get('role') == 'диван'))[:300])
        elif not bad_items(base, allowed, rejected, sha_of):
            state[vid] = copy.deepcopy(base)
        data['variants'][i] = base
        what = '; '.join(f'{x.get("role")} {x["sku"].get("sid")} — {why}' for _, x, why in bad)
        kept = 'набор прежний' if olds else 'прежнего набора нет, предметы сняты'
        lines.append(f'WARN:demo_dopusk: {vid} — {kept}: {what}')
    return waiting, lines


def _read(path: str, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def apply(data: dict, prev: dict | None, **kw) -> list:
    """Шаг сборки витрины: ворота + запись допущенных наборов и очереди глаза. Нет списка — `NoList` (сборка падает)."""
    allowed, rejected = load_list(), load_rejected()
    state = _read(state_path(), {})
    lane_lines = clean_lanes(data, rejected)
    waiting, lines = gate(data, prev, allowed, rejected, state, **kw)
    lines = lane_lines + lines + [new_in_lanes(data, allowed, kw.get('sha_of', model_sha))]
    os.makedirs(os.path.dirname(state_path()), exist_ok=True)
    _AIO.write_json(state_path(), state, ensure_ascii=False, indent=1)
    _AIO.write_json(wait_path(), list(waiting.values()), ensure_ascii=False, indent=1)
    lines.append(f'DIGEST:ждут глаза для /demo: {len(waiting)}' + (f' (список — {wait_path()})' if waiting else ''))
    return lines


def check(path: str) -> int:
    try:
        allowed = load_list()
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        rejected = load_rejected()
        bad = [(v.get('id'), x, why) for v in data['variants'] for _, x, why in bad_items(v, allowed, rejected)]
    except Exception as e:  # noqa: BLE001 — закрыто при сбое
        print(f'demo_dopusk: ОТКАЗ — {e if isinstance(e, NoList) else repr(e)[:200]}')
        return 1
    left = lane_brak(data, rejected)
    if left:
        print(f'demo_dopusk: ОТКАЗ — в лентах замен и комплектах забракованное: {len(left)} (например {left[0].get("sid")}); пересобрать /demo')
        return 1
    blind = sum(1 for kit in data.get('sets') or [] for p in (kit.get('roles') or {}).values() if not p.get('sid'))
    if blind:
        print(f'demo_dopusk: ОТКАЗ — в комплектах товаров без кода: {blind}, брак в них не проверен')
        return 1
    for vid, x, why in bad[:20]:
        print(f'demo_dopusk: {vid}: {x.get("role")} {x["sku"].get("sid")} — {why}')
    if bad:
        print(f'demo_dopusk: ОТКАЗ — недопущенных предметов в наборах: {len(bad)}; на сайте остаётся прежняя версия')
        return 1
    print(f'demo_dopusk: OK — наборы из допущенных ({len(data["variants"])})')
    return 0


def seed(path: str) -> int:
    if os.path.exists(list_path()):
        print(f'demo_dopusk: список уже есть ({list_path()}) — посев не повторяется, добавляйте --godno')
        return 1
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    rows = {}
    for v in data['variants']:
        for field in FIELDS:
            for x in v.get(field) or []:
                sku = x.get('sku') or {}
                if sku.get('sid'):
                    sha = model_sha(str(sku.get('msid') or ''))
                    rows[(sku['sid'], sha)] = {'sid': sku['sid'], 'sha': sha, 'role': x.get('role'), 'name': sku.get('name')}
    os.makedirs(os.path.dirname(list_path()), exist_ok=True)
    _AIO.write_json(list_path(), {'_about': 'Что можно ставить в наборы /demo: ключ (товар, sha модели). Добавлять только по «годен» глаза '
                                            '(tools/scout/demo_dopusk.py --godno). Посев — /demo до пересборки 14.12 18:12.',
                                  'items': [rows[k] for k in sorted(rows)]}, ensure_ascii=False, indent=1)
    os.makedirs(os.path.dirname(state_path()), exist_ok=True)
    _AIO.write_json(state_path(), {v['id']: v for v in data['variants']}, ensure_ascii=False, indent=1)
    print(f'demo_dopusk: посеяно {len(rows)} пар товар-модель, наборов {len(data["variants"])}')
    return 0


def approve(sids: list) -> int:
    cards = [c for c in _read(wait_path(), []) if c.get('sid') in sids]
    missing = sorted(set(sids) - {c['sid'] for c in cards})
    if missing:
        print(f'demo_dopusk: нет в «ждут глаза»: {", ".join(missing)} — ничего не добавлено')
        return 1
    with open(list_path(), encoding='utf-8') as f:
        doc = json.load(f)
    have = {(r['sid'], r['sha']) for r in doc['items']}
    add = [{k: c.get(k) for k in ('sid', 'sha', 'role', 'name')} for c in cards if (c['sid'], c['sha']) not in have]
    doc['items'] = sorted(doc['items'] + add, key=lambda r: (r['sid'], r['sha']))
    _AIO.write_json(list_path(), doc, ensure_ascii=False, indent=1)
    print(f'demo_dopusk: добавлено {len(add)} — закоммитить {list_path()}')
    return 0


def main(argv: list) -> int:
    if len(argv) == 2 and argv[0] == '--check':
        return check(argv[1])
    if len(argv) == 2 and argv[0] == '--posev':
        return seed(argv[1])
    if len(argv) == 2 and argv[0] == '--posev-lenty':
        return seed_lanes(argv[1])
    if len(argv) >= 2 and argv[0] == '--godno':
        return approve(argv[1:])
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
