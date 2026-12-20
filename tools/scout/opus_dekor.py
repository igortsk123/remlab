"""ДЕКОР ТУРА /try КОДОМ НА ТИПОВЫХ МЕСТАХ (владелец TG 7492/7493, 17.12; второе исключение из «/try = только ответ нейросети» — первое подгонка окон и дверей).

Нейросеть декор не рисует (`try-korobki.json:ne_risuem`) — его ставит код по паспортам комнат, теми же решателями, что у /demo:
  • люстра — `chandelier.py` (решатель паспорта гостиной на носителях зоны отдыха; нет носителей — центр комнаты по потолку);
  • лампа — `dependent_decor.py` (гостиная — на комод, спальня — на каждую прикроватную тумбу).
Товар — из каталога `products` (cat_role), только с годной моделью (`flat215_demo.decor_model`): нет модели — вида нет. Стиля у /try
нет — берём подходящие по размеру в порядке артикулов (тот же набор у одного листа всегда один и тот же). Строка декора — как у /demo
(`role, strategy, place, sku`); сборщик превращает её в декор варианта (`trial_bundle._decor_item`). Включатель — `opus-mebel-tur.json:dekor`.
"""
import fcntl
import functools
import json
import os
import re
import sys
import time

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


def _rows(fetch, sql: str, n: int) -> list:
    """Запрос к каталогу: у каждой строки ровно `n` полей. Оборванная строка (20.12, тур eULbx: «expected 7, got 3» — кандидаты декора не загрузились совсем, тур без люстр, ламп, ваз, картин и зеркал)
    — запрос повторяем один раз; снова не так — отказ с примером строки, а не безымянный `ValueError` распаковки."""
    for _ in range(2):
        rows = fetch(sql)
        bad = [r for r in rows if len(r) != n]
        if not bad:
            return rows
    raise RuntimeError(f'opus_dekor: запрос к каталогу дал строки не из {n} полей ({len(bad)} из {len(rows)}), пример: {bad[0][:3]!r}')


def load_kandidaty(fetch=None, model=None) -> dict:
    """{'люстра': [товар], 'лампа': [товар], 'картина': [товар с плиткой и рисунком]} — товары в продаже с годной моделью, по артикулу. Товар — как в банке витрины:
    `mid, eid, name, w, d, h, dia`; `model(it)` → (габариты меша, причина отказа) — как `flat215_demo.decor_model` (нет — проверка настоящая)."""
    import catalog_rules as CR
    if fetch is None:
        import catalog_items as CI
        fetch = CI.fetch
    import flat215_demo as FD
    if model is None:
        import scene_inputs as SI
        import trial_demo as TD
        _m = FD.decor_model

        def model(it):  # noqa: E306
            if not TD.item_has_mesh(it):
                return (None, 'нет годной модели')
            if not SI.mesh_path(FD._msid(f"{it['mid']}_{it['eid']}")):     # файла у рендера нет — «Сделать фото» даёт 409 inputs_missing (T-20261218-mesh-bez-fajla)
                return (None, 'нет файла модели у рендера')
            return _m(it)
    out = {}
    for role in (CH.ROLE, DD.LAMP_ROLE, VASE_ROLE):
        rows = _rows(fetch, "select shop_mid, external_id, name, w_cm, d_cm, h_cm, dia_cm from products p where "
                     f"{CR.products_shown_sql()} and cat_role = '{role}' order by shop_mid, external_id", 7)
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
    rows = _rows(fetch, "select shop_mid, external_id, name, w_cm, h_cm from products p where "
                 f"{CR.products_shown_sql()} and cat_role = '{MIRROR_ROLE}' order by shop_mid, external_id", 5)
    out[MIRROR_ROLE] = [{'sid': f'{mid}_{eid}', 'mid': mid, 'eid': eid, 'name': name, 'w': _f(w), 'h': _f(h)}
                        for mid, eid, name, w, h in rows if _f(w) and _f(h)]
    return out


ART_ROLE = 'картина'
_ART_VERDICT: dict = {}      # ключ `_art_key` (плитка, размеры товара, файл, правила) → есть ли на полотне рисунок (`wall_art.has_content`); считаем раз на процесс — 200+ картин


_PUBLISHED: dict = {}        # плитка → отдаёт ли её прод; HEAD раз на процесс
_HASH_TILE = re.compile(r'img/[0-9a-f]{16}(?:-art)?\.jpg')   # имя-хеш: плитка с таким именем не меняется, её ответ можно помнить между заданиями
PROD_NO_TTL_S = 600          # «на проде нет» помним 10 мин (ночная выкладка донесёт плитку)
POOL_MAX = 16                # параллельных проверок плиток (замер 20.12: 181 запрос подряд = 45 с из 100 с сборки мебели тура)
HEAD_TIMEOUT_S = 15


class _DiskCache:
    """Файловый кэш `{ключ: [значение, время]}` между заданиями (T-20261219-tur-za-11-min). Запись — под замком `flock` с подмешиванием того, что успел
    записать другой процесс, и подменой файла (`trial_bundle.write_atomic`): два задания не теряют записи друг друга и не видят половину файла.
    Нет файла / не читается / не пишется — как будто кэша нет (проверка идёт по-старому)."""

    def __init__(self, path_fn):
        self._path_fn = path_fn
        self._data: dict | None = None
        self._new: dict = {}

    def _path(self):
        p = self._path_fn()
        return p or None

    @staticmethod
    def _read(path) -> dict:
        try:
            with open(path, encoding='utf-8') as f:
                got = json.load(f)
        except (OSError, ValueError):
            return {}
        return got.get('v1') if isinstance(got, dict) and isinstance(got.get('v1'), dict) else {}

    def get(self, key):
        """→ (значение, время записи) или None."""
        if self._data is None:
            p = self._path()
            self._data = self._read(p) if p else {}
        got = self._new.get(key) or self._data.get(key)
        return tuple(got) if isinstance(got, list) and len(got) == 2 else None

    def put(self, key, value) -> None:
        self._new[key] = [value, round(time.time())]

    def flush(self, keep=lambda key, rec: True) -> None:
        p = self._path()
        if not p or not self._new:
            return
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p + '.lock', 'a') as lk:
                fcntl.flock(lk, fcntl.LOCK_EX)
                cur = self._read(p)
                for k, rec in self._new.items():
                    old = cur.get(k)
                    if not (isinstance(old, list) and len(old) == 2 and old[0] and not rec[0]):      # «есть» сильнее «нет»: поздний «нет» чужого задания «есть» не затирает
                        cur[k] = rec
                cur = {k: v for k, v in cur.items() if isinstance(v, list) and len(v) == 2 and keep(k, v)}
                import trial_bundle as TB
                TB.write_atomic(p, {'v1': cur})
            self._data, self._new = cur, {}
        except (OSError, ValueError, ImportError):
            pass


def _prod_cache_path():
    p = os.environ.get('OPUS_DEKOR_PROD_CACHE')
    return os.path.expanduser('~/scout-cache/na-prode.json') if p is None else p     # пустая строка — без файла


def _art_cache_path():
    p = os.environ.get('OPUS_DEKOR_ART_CACHE')
    return os.path.expanduser('~/scout-cache/art-verdict.json') if p is None else p


_PROD_DISK = _DiskCache(_prod_cache_path)
_ART_DISK = _DiskCache(_art_cache_path)


def _prod_keep(key, rec) -> bool:
    return bool(rec[0]) or time.time() - rec[1] < PROD_NO_TTL_S      # «лежит» — навсегда, «нет» — до срока


def _head(img: str, base: str):
    """HEAD плитки на проде → True (200) / False (определённый ответ «нет») / None (сеть, пул или сервер упали — не ответ)."""
    import urllib.error
    import urllib.request
    try:
        req = urllib.request.Request(base.rstrip('/') + '/' + img, method='HEAD')
        with urllib.request.urlopen(req, timeout=HEAD_TIMEOUT_S) as resp:
            return resp.status == 200
    except urllib.error.HTTPError as e:
        return False if e.code in (403, 404, 410) else None
    except (OSError, ValueError):
        return None


def _record(img: str, res) -> None:
    _PUBLISHED[img] = res is True                    # сеть упала (None) — «нет», как раньше: чёрной картины лучше не ставить совсем
    if res is not None and _HASH_TILE.fullmatch(img):
        _PROD_DISK.put(img, res)


def _known(img: str):
    """Ответ из памяти процесса или файла (не просроченный) → True/False, иначе None."""
    if img in _PUBLISHED:
        return _PUBLISHED[img]
    if _HASH_TILE.fullmatch(img):
        rec = _PROD_DISK.get(img)
        if rec is not None and _prod_keep(img, rec):
            _PUBLISHED[img] = bool(rec[0])
            return _PUBLISHED[img]
    return None


def prefetch(imgs) -> None:
    """Заранее проверить плитки пулом (до `POOL_MAX` потоков): последующие `na_prode` отвечают из памяти. Ответы — в файловый кэш."""
    if os.environ.get('OPUS_DEKOR_IMG_CHECK', '1') == '0':
        return
    todo = sorted({i for i in imgs if i and _known(i) is None})
    if len(todo) < 2:
        return
    import flat215_demo as FD
    from concurrent.futures import ThreadPoolExecutor
    base = FD.IMG_FALLBACK
    with ThreadPoolExecutor(max_workers=min(POOL_MAX, len(todo))) as ex:
        res = list(ex.map(lambda i: _head(i, base), todo))
    for img, r in zip(todo, res):
        _record(img, r)
    _PROD_DISK.flush(_prod_keep)


def na_prode(img: str) -> bool:
    """Плитка `img/…` витрины лежит на проде (`/demo/img/…`)? Тур берёт картинки оттуда: у плитки, которую ночная выкладка ещё не донесла, картина в 3D
    рисуется сплошным чёрным полотном (кадр z47-040, директор 17.12). Нет ответа сети — считаем, что нет: чёрной картины лучше не ставить совсем.
    Ответ помнится: в памяти процесса и (для имён-хешей `img/<16hex>[-art].jpg`) в файле между заданиями — «лежит» навсегда, «нет» 10 мин; сбой сети в файл не пишется.
    `OPUS_DEKOR_IMG_CHECK=0` — не проверять (тесты, офлайн-сборка); `OPUS_DEKOR_PROD_CACHE=''` — без файла."""
    if os.environ.get('OPUS_DEKOR_IMG_CHECK', '1') == '0':
        return True
    got = _known(img)
    if got is None:
        import flat215_demo as FD
        _record(img, _head(img, FD.IMG_FALLBACK))
        _PROD_DISK.flush(_prod_keep)
        got = _PUBLISHED[img]
    return got


@functools.lru_cache(maxsize=8)
def _code_sha(path: str, mtime_ns: int) -> str:
    import hashlib
    with open(path, 'rb') as f:
        return hashlib.sha1(f.read()).hexdigest()[:12]


@functools.lru_cache(maxsize=8)
def _rules_sha(dumped: str) -> str:
    import hashlib
    return hashlib.sha1(dumped.encode()).hexdigest()[:12]


def _art_key(img: str, w, h, r, path: str) -> str | None:
    """Ключ вердикта «на полотне есть рисунок»: плитка (имя и файл — размер и время), размеры товара, правила и код `wall_art` — любое поменялось, вердикт считается заново."""
    import wall_art as WA
    try:
        big =WA.art_source(path)                  # тот файл, что реально разбирает `art_stats` (крупная копия `-l.jpg`, нет — плитка); плитка — запасной разбор
        sts = [os.stat(big)] + ([os.stat(path)] if big != path else [])
        code = _code_sha(WA.__file__, os.stat(WA.__file__).st_mtime_ns)
    except OSError:
        return None
    rh = _rules_sha(json.dumps(r, sort_keys=True, default=str))
    files = '+'.join(f'{os.path.basename(p)}:{s.st_size}:{s.st_mtime_ns}' for p, s in zip([big, path], sts))
    return f'{img}|{w}|{h}|{files}|{rh}|{code}'


def _kartiny(fetch) -> list:
    """Картины каталога с плиткой витрины и рисунком на полотне (не белый рельеф): `{sid, mid, eid, name, w, h, img}` — как пул `/demo` (`wall_art`)."""
    import catalog_rules as CR
    import flat215_demo as FD
    import mesh_photo as MP
    import trial_bundle as TB
    import wall_art as WA
    r = WA.rules()
    rows = _rows(fetch, f"select shop_mid, external_id, name, w_cm, h_cm, {MP.photo_sql(None)} from products p "
                 f"where {CR.products_shown_sql()} and cat_role = '{r['role']}' order by shop_mid, external_id", 6)
    cand = []
    for mid, eid, name, w, h, photo in rows:
        w, h = _f(w), _f(h)
        img = TB.demo_img(photo) if photo else None
        if not (w and h and img):
            continue
        src = os.path.join(FD.OUT, img)
        key = _art_key(img, w, h, r, src)
        mkey = key or f'{img}|{w}|{h}|нет файла'          # в памяти — тот же ключ, что в файле: одна плитка у товаров с разными пропорциями — разные вердикты
        if mkey not in _ART_VERDICT:
            rec = _ART_DISK.get(key) if key else None
            if rec is not None:
                _ART_VERDICT[mkey] = bool(rec[0])
            else:
                try:
                    _ART_VERDICT[mkey] = WA.has_content(WA.art_stats(src, {'w': w, 'h': h}, r), r)
                    if key:
                        _ART_DISK.put(key, _ART_VERDICT[mkey])         # сбой (нет файла/не разобрался) в файл не пишем
                except (OSError, ValueError):
                    _ART_VERDICT[mkey] = False
        if _ART_VERDICT[mkey]:
            cand.append({'sid': f'{mid}_{eid}', 'mid': mid, 'eid': eid, 'name': name, 'w': w, 'h': h, 'img': img})
    _ART_DISK.flush()
    prefetch([c['img'] for c in cand])
    return [c for c in cand if na_prode(c['img'])]


def kartiny(objs: list, ceil_cm, kand: list, used: set, room_wd: tuple | None = None) -> tuple:
    """Картина (одна или пара) над кроватью, диваном или комодом — подбор `/demo` (`wall_art.pick`: доля ширины опоры, высота под потолок).
    Опора — стоящая спинкой у стены (`wall_art.at_wall`, одно правило с сценой; `room_wd` — Ш, Г комнаты): кровать посреди комнаты — не опора,
    берём следующую, иначе картины нет (в цене без места в 3D не бывает). Место в 3D считает сцена (`wall-art.ts`), строка места не несёт.
    → ([строки], журнал)."""
    import wall_art as WA
    r = WA.rules()
    if not WA.enabled(r) or not kand:
        return [], []
    sups = WA.supports(objs, r, room_wd)
    if not sups:
        return [], ['картина: нет опоры у стены (кровать, диван, комод)' if WA.supports(objs, r) else 'картина: нет опоры (кровать, диван, комод)']
    got, sup = [], sups[0]
    for sup in sups:
        got = WA.pick(kand, sup, float(ceil_cm or WA.CEILING_CM), r, used)
        if got:
            break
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


RUG_ROLE, PLANTER_ROLE, MIRROR_ROLE = 'ковёр', 'кашпо', 'зеркало'
MIRROR_D_CM = 3.0                                  # толщина настенного зеркала (плоскость: высота больше глубины — `fromDemo.ts:isWallPlane`)
MIRROR_CARRIERS = ('консоль', 'обувница', 'банкетка', 'комод')     # низкое у стены прихожей, над которым зеркало висит (паспорт прихожей, `over_low`)


def _frame(it: dict) -> tuple:
    """Оси предмета тура в осях комнаты: ширина — вдоль u, лицо — f (диван при rot 90 у левой стены смотрит в +x)."""
    import math
    a = math.radians(it['rot'])
    return (math.cos(a), -math.sin(a)), (math.sin(a), math.cos(a))


def _rect(c, u, f, w, d):
    from shapely.geometry import Polygon
    hw, hd = w / 2, d / 2
    return Polygon([(c[0] + sx * hw * u[0] + sy * hd * f[0], c[1] + sx * hw * u[1] + sy * hd * f[1]) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


def _foot(it: dict):
    u, f = _frame(it)
    return _rect(it['c'], u, f, it['w'], it['d'])


def kovyor_mesto(room_type: str, here: list, P, choose, make) -> tuple:
    """Ковёр под диваном (гостиная) или кроватью (спальня) — плоскость каталожного размера с фото (не 3D). Нейросеть дала ковёр в комнате — не добавляем.
    Диван: ковёр шире дивана, передним краем под диван на 30 см. Кровать: шире кровати на 40 см с каждой стороны, от середины к изножью и ещё на 50 см
    (изножье — торец, дальше от ближней стены). `choose(w, d)` → товар (размеры `w`, `d`) или None; `make(c, w, d, rot)` → предмет для комнаты.
    Должен целиком лежать в комнате. → (предмет | None, журнал)."""
    if any(it['type'] == RUG_ROLE for it in here):
        return None, []
    anchor_role = {'living': 'диван', 'bedroom': 'кровать'}.get(room_type)
    cand = [it for it in here if it['type'] == anchor_role]
    if not cand:
        return None, []
    a = max(cand, key=lambda it: it['w'] * it['d'])
    u, f = _frame(a)
    if anchor_role == 'диван':
        want = (a['w'] + 60, 160.0)                                     # вдоль дивана × вперёд
        p = choose(*want)
        if not p:
            return None, ['ковёр: нет товара']
        long_, short_ = max(p['w'], p['d']), min(p['w'], p['d'])
        if not (0.8 * a['w'] <= long_ <= a['w'] + 140 and short_ >= 110):
            return None, [f"ковёр: «{p.get('sid')}» {long_:.0f}×{short_:.0f} не под диван {a['w']:.0f}"]
        rw, rd = long_, short_
        t = rd / 2 - a['d'] / 2 + 30
        c = (a['c'][0] + f[0] * t, a['c'][1] + f[1] * t)
    else:
        along_axis_f = a['d'] >= a['w']
        L, S = (a['d'], a['w']) if along_axis_f else (a['w'], a['d'])
        ax = f if along_axis_f else u
        ends = [(a['c'][0] + ax[0] * L / 2 * s, a['c'][1] + ax[1] * L / 2 * s) for s in (1, -1)]
        from shapely.geometry import Point
        foot = max((0, 1), key=lambda k: P.exterior.distance(Point(ends[k])))      # изножье — торец, дальше от ближней стены
        s = 1 if foot == 0 else -1
        across, along = S + 80, L * 0.5 + 50
        want = (across, along) if along_axis_f else (along, across)
        p = choose(*want)
        if not p:
            return None, ['ковёр: нет товара']
        long_, short_ = max(p['w'], p['d']), min(p['w'], p['d'])
        import math
        cost = lambda x, y: abs(math.log(x / across)) + abs(math.log(y / along))     # noqa: E731
        ra, rl = (long_, short_) if cost(long_, short_) <= cost(short_, long_) else (short_, long_)     # какая сторона ковра поперёк кровати
        if ra < S + 40 or rl < 100:
            return None, [f"ковёр: «{p.get('sid')}» {long_:.0f}×{short_:.0f} не под кровать {a['w']:.0f}×{a['d']:.0f}"]
        rw, rd = (ra, rl) if along_axis_f else (rl, ra)
        shift = L / 2 + 50 - rl / 2
        c = (a['c'][0] + ax[0] * s * shift, a['c'][1] + ax[1] * s * shift)
    rect = _rect(c, u, f, rw, rd)
    if not P.buffer(2).contains(rect):
        return None, [f'ковёр {rw:.0f}×{rd:.0f} не лёг в комнату']
    return make(c, rw, rd, a['rot']), []


def kashpo_mesto(here: list, P, zones: list, make, size_cm: float = 40.0) -> tuple:
    """Кашпо на полу у торца дивана (вровень со спинкой), в комнате, не на предмете (кроме ковра) и не в зоне двери. → (предмет | None, журнал)."""
    sofas = [it for it in here if it['type'] == 'диван']
    if not sofas:
        return None, []
    a = max(sofas, key=lambda it: it['w'] * it['d'])
    u, f = _frame(a)
    others = [_foot(it) for it in here if it is not a and it['type'] != RUG_ROLE]
    s = size_cm
    for side in (1, -1):
        off = a['w'] / 2 + s / 2 + 8
        c = (a['c'][0] + u[0] * side * off - f[0] * (a['d'] / 2 - s / 2), a['c'][1] + u[1] * side * off - f[1] * (a['d'] / 2 - s / 2))
        rect = _rect(c, u, f, s, s)
        if P.buffer(-3).contains(rect) and not any(rect.intersection(o).area > 1 for o in others + list(zones)) and rect.intersection(_foot(a)).area < 1:
            return make(c, s, s, a['rot']), []
    return None, ['кашпо: у торцов дивана нет свободного места']


def zerkalo(items: list, kand: list, ceil_cm, room_poly=None, origin=(0.0, 0.0)) -> tuple:
    """Зеркало прихожей — настенная плоскость над низким предметом у стены (консоль, обувница, банкетка, комод): по центру предмета, лицом туда же,
    низ — выше предмета на 25 см (не ниже 100 см), верх — не выше потолка минус 20 см. Ширина — не больше предмета, ближе всего к 0,8 его ширины.
    `items` — предметы комнаты в осях комнаты. → (предмет-плоскость | None, журнал)."""
    if not kand:
        return None, ['зеркало: нет в каталоге']
    ceil = float(ceil_cm or 260)
    for role in MIRROR_CARRIERS:
        for car in (i for i in items if i['role'].split(' ')[0] == role and 20 <= (i.get('h') or 0) <= 100):
            ok = [m for m in kand if 40 <= m['w'] <= car['w'] and 50 <= m['h'] <= 140 and max(100, car['h'] + 25) + m['h'] <= ceil - 20]
            if not ok:
                continue
            m = min(ok, key=lambda x: (abs(x['w'] - 0.8 * car['w']), x['mid'], x['eid']))
            elev = float(max(100, car['h'] + 25))
            u, f = _frame({'rot': car['rot']})
            back = car['d'] / 2 - MIRROR_D_CM / 2
            s, rot = -1, car['rot']                              # по умолчанию — за спиной предмета; нейросеть иногда ставит его лицом к стене
            if room_poly is not None:
                from shapely.geometry import Point
                ox, oy = origin

                def _wall_gap(sg):
                    return room_poly.exterior.distance(Point(car['x'] + ox + sg * f[0] * (car['d'] / 2 + 5), car['y'] + oy + sg * f[1] * (car['d'] / 2 + 5)))
                if _wall_gap(1) < _wall_gap(-1):
                    s, rot = 1, (car['rot'] + 180) % 360         # стена с лицевой стороны — вешаем на неё, лицом в комнату
            return {'role': MIRROR_ROLE, 'x': round(car['x'] + s * f[0] * back, 1), 'y': round(car['y'] + s * f[1] * back, 1), 'rot': rot,
                    'w': m['w'], 'd': MIRROR_D_CM, 'h': m['h'], 'elev': elev, 'dims_src': 'декор кодом', 'sid': m['sid'], 'name': m['name']}, []
    return None, ['зеркало: нет низкого предмета у стены прихожей']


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
        rr, why = kartiny(objs, ceil_cm, kand.get(ART_ROLE) or [], art_used, room_wd)
        rows += rr
        log += why
    return rows, log
