"""ДЕКОР ТУРА /try КОДОМ НА ТИПОВЫХ МЕСТАХ (владелец TG 7492/7493, 17.12; второе исключение из «/try = только ответ нейросети» — первое подгонка окон и дверей).

Нейросеть декор не рисует (`try-korobki.json:ne_risuem`) — его ставит код по паспортам комнат, теми же решателями, что у /demo:
  • люстра — `chandelier.py` (решатель паспорта гостиной на носителях зоны отдыха; нет носителей — центр комнаты по потолку);
  • лампа — `dependent_decor.py` (гостиная — на комод, спальня — на каждую прикроватную тумбу).
Товар — из каталога `products` (cat_role), только с годной моделью (`flat215_demo.decor_model`): нет модели — вида нет. Стиля у /try
нет — берём подходящие по размеру в порядке артикулов (тот же набор у одного листа всегда один и тот же). Строка декора — как у /demo
(`role, strategy, place, sku`); сборщик превращает её в декор варианта (`trial_bundle._decor_item`). Включатель — `opus-mebel-tur.json:dekor`.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import chandelier as CH  # noqa: E402
import dependent_decor as DD  # noqa: E402

LAMP_ROOMS = {'living': 'living', 'bedroom': 'bedroom'}    # тип комнаты тура → тип паспорта лампы (`DD.ROOM_DEPS`)


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x > 0 else None


def load_kandidaty(fetch=None, model=None) -> dict:
    """{'люстра': [товар], 'лампа': [товар], 'картина': [товар с плиткой и рисунком]} — товары в продаже с годной моделью, по артикулу. Товар — как в банке витрины:
    `mid, eid, name, w, d, h, dia`; `model(it)` → (габариты меша, причина отказа) — как `flat215_demo.decor_model` (нет — проверка настоящая)."""
    import catalog_rules as CR
    if fetch is None:
        import catalog_items as CI
        fetch = CI.fetch
    import flat215_demo as FD
    if model is None:
        import trial_demo as TD
        _m = FD.decor_model

        def model(it):  # noqa: E306
            return (_m(it) if TD.item_has_mesh(it) else (None, 'нет годной модели'))
    out = {}
    for role in (CH.ROLE, DD.LAMP_ROLE, VASE_ROLE):
        rows = fetch("select shop_mid, external_id, name, w_cm, d_cm, h_cm, dia_cm from products p where "
                     f"{CR.products_shown_sql()} and cat_role = '{role}' order by shop_mid, external_id")
        got = []
        for mid, eid, name, w, d, h, dia in rows:
            it = {'mid': mid, 'eid': eid, 'name': name, 'w': _f(w), 'd': _f(d), 'h': _f(h), 'dia': _f(dia)}
            if role == VASE_ROLE:                 # круглая ваза: диаметр — и ширина, и глубина; без всех трёх габаритов вазу в кадр не ставим
                it['w'], it['d'] = it['w'] or it['dia'], it['d'] or it['dia']
                if not (it['w'] and it['d'] and it['h']):
                    continue
            ext, bad = model(it)
            if bad or not ext:
                continue
            sid = f"{mid}_{eid}"
            msid = FD._msid(sid)
            got.append({**it, '_ext': ext, 'msid': msid, '_base': FD._mesh_base(msid) if role == DD.LAMP_ROLE else None})
        out[role] = got
    out[ART_ROLE] = _kartiny(fetch)
    return out


ART_ROLE = 'картина'
_ART_VERDICT: dict = {}      # фото плитки → есть ли на полотне рисунок (`wall_art.has_content`); считаем раз на процесс — 200+ картин


def _kartiny(fetch) -> list:
    """Картины каталога с плиткой витрины и рисунком на полотне (не белый рельеф): `{sid, mid, eid, name, w, h, img}` — как пул `/demo` (`wall_art`)."""
    import catalog_rules as CR
    import flat215_demo as FD
    import mesh_photo as MP
    import trial_bundle as TB
    import wall_art as WA
    r = WA.rules()
    rows = fetch(f"select shop_mid, external_id, name, w_cm, h_cm, {MP.photo_sql(None)} from products p "
                 f"where {CR.products_shown_sql()} and cat_role = '{r['role']}' order by shop_mid, external_id")
    out = []
    for mid, eid, name, w, h, photo in rows:
        w, h = _f(w), _f(h)
        img = TB.demo_img(photo) if photo else None
        if not (w and h and img):
            continue
        if img not in _ART_VERDICT:
            try:
                _ART_VERDICT[img] = WA.has_content(WA.art_stats(os.path.join(FD.OUT, img), {'w': w, 'h': h}, r), r)
            except (OSError, ValueError):
                _ART_VERDICT[img] = False
        if _ART_VERDICT[img]:
            out.append({'sid': f'{mid}_{eid}', 'mid': mid, 'eid': eid, 'name': name, 'w': w, 'h': h, 'img': img})
    return out


def kartiny(objs: list, ceil_cm, kand: list, used: set) -> tuple:
    """Картина (одна или пара) над кроватью, диваном или комодом — подбор `/demo` (`wall_art.pick`: доля ширины опоры, высота под потолок).
    Место в 3D считает сцена от опоры (`wall-art.ts`), строка места не несёт. → ([строки], журнал)."""
    import wall_art as WA
    r = WA.rules()
    if not WA.enabled(r) or not kand:
        return [], []
    sup = WA.support(objs, r)
    if not sup:
        return [], ['картина: нет опоры (кровать, диван, комод)']
    got = WA.pick(kand, sup, float(ceil_cm or WA.CEILING_CM), r, used)
    if not got:
        return [], [f"картина: нет по размеру над «{WA.base_role(sup.get('role'))}»"]
    used.update(p['sid'] for p in got)
    rows = []
    for k, p in enumerate(got):
        d = WA.decor_row(p, r['role'] + (f' {k + 1}' if k else ''), r)
        rows.append(_row(d['role'], d['strategy'], {}, p, {'sid': p['sid'], 'msid': None, 'w': d['sku']['w'], 'd': d['sku']['d'], 'h': d['sku']['h']}))
    return rows, []


VASE_ROLE = 'ваза'
VASE_SUPPORTS = ('столик', 'стол обеденный')     # опоры настольного декора сцены (`scene-extras.ts:DECOR_SUPPORTS`, владелец 08.09)
VASE_EDGE_CM = 4.0                                # отступ от края опоры (`DECOR_EDGE_CM`)
VASE_SHARE = 0.25                                 # ширина вазы ≈ четверть ширины опоры — ваза на столе, а не ваза-стол
VASE_H_CM = (15.0, 50.0)


def vaza(objs: list, kand: list) -> tuple:
    """Одна ваза на журнальный столик, иначе на обеденный стол — как сцена (`decorLayout`: по длинной оси опоры, отступ 4 см). Нужны все
    три габарита и годная модель (кандидаты `load_kandidaty`); место не пишем — его считает сцена (`resolve.placeTabletop`).
    Не влезает в опору (ширина ≤ длина − 2×отступ, глубина ≤ ширина − 2×отступ) или высота вне `VASE_H_CM` — не ставим. → ([строка], журнал)."""
    for role in VASE_SUPPORTS:
        sup = next((o for o in objs if o.get('role') == role and o.get('w') and o.get('d') and o.get('h')), None)
        if not sup:
            continue
        span, deep = float(sup['w']) - 2 * VASE_EDGE_CM, float(sup['d']) - 2 * VASE_EDGE_CM
        ok = [it for it in kand if it['w'] <= span and it['d'] <= deep and VASE_H_CM[0] <= it['h'] <= VASE_H_CM[1]]
        if not ok:
            continue
        it = min(ok, key=lambda x: (abs(x['w'] - VASE_SHARE * span), x['mid'], x['eid']))
        sku = {'sid': f"{it['mid']}_{it['eid']}", 'msid': it['msid'], 'w': it['w'], 'd': it['d'], 'h': it['h']}
        return [_row(VASE_ROLE, None, {}, it, sku)], []
    return [], [f'ваза: нет столика или стола, куда она встанет ({len(kand)} ваз в каталоге)']


def _sets(role: str, pool: list) -> list:
    """Подставной «набор» для решателей паспорта: все кандидаты как роли «люстра», «люстра 2», … одного стиля."""
    items = {role if k == 0 else f'{role} {k + 1}': it for k, it in enumerate(pool)}
    return [{'style': 'try', 'items': items}]


def _model(it: dict):
    return it['_ext'], None


def _sku(it: dict, role: str, dims=None) -> dict:
    sid = f"{it['mid']}_{it['eid']}"
    return {'sid': sid, 'name': it.get('name'), 'msid': it['msid'], 'w': it['w'], 'd': it['d'], 'h': it['h']}


def _row(role: str, strategy: str, place: dict, it: dict, sku: dict, **extra) -> dict:
    """Строка декора для `trial_bundle._decor_item`: роль, стратегия, место, товар (`sid`, `msid`, габариты)."""
    return {'role': role, 'strategy': strategy, 'place': place, 'sid': sku['sid'], 'msid': sku['msid'],
            'w': sku['w'], 'd': sku['d'], 'h': sku['h'], 'name': it.get('name'), **extra}


def lustra(objs: list, room_wd: tuple, ceil_cm: float, centre: tuple | None, kand: list, tag: str = '') -> tuple:
    """→ (строка декора или None, журнал). Гостиная с носителями зоны отдыха — решатель паспорта; нет носителей (спальня, пустая гостиная) —
    центр комнаты `centre` (x, y в осях комнаты), низ — по норме паспорта."""
    why = []
    if not kand:
        return None, ['нет люстры с годной моделью']
    ceil = float(ceil_cm or CH.DEFAULT_CEILING_CM)
    sets = _sets(CH.ROLE, kand)
    if CH.carriers_from_variant(objs):
        it, dims, pl, why = CH.pick(sets, 0, objs, room_wd, ceil, _model)
        if it:
            place = {'x': pl.x, 'y': pl.y, 'bottom_cm': pl.elev_cm, 'slot_instance_id': pl.slot_instance_id}
            return _lustra_row(it, dims, place, ceil), why
        if why and 'решатель' in why[-1] and 'FIT_FAIL' not in why[-1]:
            return None, why                    # отказ по комнате (низкий потолок) — центр тоже не поможет
    if centre is None:
        return None, why or ['нет центра комнаты']
    low = CH.bottom_min_cm()
    for it in kand:
        dia = CH.diameter(it)
        dims = CH.hang_dims(it['_ext'], dia) if dia else None
        if not dims or not CH.fits(CH.body_h(it, dims), ceil, low):
            why.append(f"{it['name']}: не подходит по размеру")
            continue
        place = {'x': round(centre[0], 1), 'y': round(centre[1], 1), 'bottom_cm': round(ceil - CH.drop_cm(dims, ceil, low), 1),
                 'slot_instance_id': 'ceiling.chandelier#0'}
        return _lustra_row(it, dims, place, ceil), why
    return None, why


def _lustra_row(it: dict, dims: dict, place: dict, ceil: float) -> dict:
    sid = f"{it['mid']}_{it['eid']}"
    dia = CH.diameter(it)
    sku = {'sid': sid, 'msid': it['msid'], 'w': dia, 'd': dia, 'h': CH.body_h(it, dims)}
    return _row(CH.ROLE, CH.STRATEGY, place, it, sku, dia=dia, hang=dims)


def lampy(room_type: str, objs: list, room_wd: tuple, kand: list) -> tuple:
    """→ ([строки декора], журнал): лампа на комод (гостиная) или на каждую тумбу (спальня); одна и та же лампа на все тумбы."""
    rt = LAMP_ROOMS.get(room_type)
    if not rt or not kand:
        return [], ['нет ламп с годной моделью'] if rt else []
    cfg = DD.ROOM_DEPS[rt]
    pid = cfg['carriers'][cfg['lamp_carrier']]
    n = sum(1 for k, _o in DD.carrier_objs(objs, cfg['carriers']) if k.startswith(f'{pid}#'))
    if not n:
        return [], []
    it, pls, why = DD.lamp_pick_all(_sets(DD.LAMP_ROLE, kand), 0, objs, room_wd, _model, lambda x: x.get('_base'), rt, n)
    if not it:
        return [], why
    sk = _sku(it, DD.LAMP_ROLE)
    out = []
    for k, pl in enumerate(pls):
        row = DD.lamp_row(pl, objs, None, rt, DD.LAMP_ROLE if k == 0 else f'{DD.LAMP_ROLE} {k + 1}')
        del row['sku']
        out.append(_row(row['role'], row['strategy'], row['place'], it, sk))
    return out, why


def dekor_komnaty(room_type: str, objs: list, room_wd: tuple, ceil_cm, centre, kand: dict, cfg: dict, art_used: set | None = None) -> tuple:
    """Весь декор комнаты по включённым видам `cfg['vidy']` и типам комнат `cfg['komnaty']` → ([строки], журнал)."""
    rows, log = [], []
    art_used = set() if art_used is None else art_used
    vidy = cfg.get('vidy') or {}
    if room_type not in (cfg.get('komnaty') or []):
        return rows, log
    if vidy.get(CH.ROLE):
        row, why = lustra(objs, room_wd, ceil_cm, centre, kand.get(CH.ROLE) or [])
        if row:
            rows.append(row)
        elif why:
            log.append(f'люстра: {"; ".join(why[-3:])}')
    if vidy.get(DD.LAMP_ROLE):
        rr, why = lampy(room_type, objs, room_wd, kand.get(DD.LAMP_ROLE) or [])
        rows += rr
        if not rr and why:
            log.append(f'лампа: {"; ".join(why[-3:])}')
    if vidy.get(VASE_ROLE):
        rr, why = vaza(objs, kand.get(VASE_ROLE) or [])
        rows += rr
        log += why
    if vidy.get(ART_ROLE):
        rr, why = kartiny(objs, ceil_cm, kand.get(ART_ROLE) or [], art_used)
        rows += rr
        log += why
    return rows, log
