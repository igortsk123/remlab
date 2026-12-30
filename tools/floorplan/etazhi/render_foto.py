#!/usr/bin/env python3
"""ЭТАЖИ: ФОТО ВСЕХ ОБСТАВЛЕННЫХ КОМНАТ ТУРА — ГОТОВЫ ЗАРАНЕЕ (T-20261209-04 п.3, a2; план `etazhi-demo-01`, слово владельца 09.12 TG 3910).

Шаг конвейера этажей «после расстановки → рендеры комнат». Штатный путь ADR-0435, своего рендера нет: данные тура кладутся в SPOOL (`render_tour.publish`) →
`TourWarmer` службы кадров ставит заготовки (после заказов людей) → машина рендера Salad считает → кадры C1/C2 ложатся в кэш службы по ключу кадра.
Шаг только ждёт кадров и копирует их рядом с туром: `<out>/<лист>/<вариант>-C1.jpg|C2.jpg` + `manifest-<лист>.json` (ключ кадра, файлы, пропуски с причиной).

Что делает кодом сверх штатного пути (всё — в `rules/render-foto.json`, выключатель `enabled`; 0 — шаг ничего не ставит и машину не включает):
  • `photo_ok` у этажей: страница этажей — не заказ покупателя; фото комнаты можно, если в ней есть расставленные предметы (штатное правило «гостиная/спальня + проверенный масштаб»
    для пробы по объявлению не подходит: у листа масштаб не сверяют). Комнаты без предметов — не ставятся.
  • адрес фото товара: у страницы этажей он свой (`img_remap`), у службы кадров те же файлы лежат в общей папке демо `img/<хеш>.jpg` — адрес переписывается в КОПИИ данных.
  • что снимок не принимает — пропуск со строкой, не падение: предмет без ключа каталога (серая коробка: `bad_item`), нет файла сцены (`inputs_missing`).
  • деньги: дневной потолок машины (`day_cap_usd` в `salad-groups.json`; сверх него службе нельзя) + свой `cap_usd` (стоп между пачками, когда за день потрачено ≥ него) + `max_frames` за запуск;
  • пачки по `batch_frames` кадров: заготовка живёт в очереди 30 минут (`ttl_s`), всю сотню разом поставить нельзя — не доживёт; следующая пачка — когда прошлая готова; готовые листы (manifest без «не дождались») при повторе пропускаются (`--again` — заново).
Запуск: ETAZHI_TOUR_DATA=<папка данных листов> ETAZHI_FOTO_OUT=<папка кадров> python render_foto.py <лист> [<лист> …] [--dry] [--wait=МИН на пачку] [--again]   (--dry: только счёт кадров, машину не включает)
Самопроверка: tests/floorplan/test_render_foto.py."""
import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
RULES = os.path.join(HERE, 'rules', 'render-foto.json')
EXECUTOR = 'salad-gpu'      # фото комнат — только машина Salad; процессор DEV запасом не берём (владелец, TG 7257)
DEFAULTS = {'enabled': 1, 'posle_rasstanovki': 0, 'kamery_podmena': 'ne_pokazyvat', 'img_remap': {}, 'max_frames': 400, 'batch_frames': 20, 'cap_usd': 3.0, 'wait_min': 25, 'poll_s': 30}


def rules(path: str = RULES) -> dict:
    r = dict(DEFAULTS)
    try:
        r.update(json.load(open(path, encoding='utf-8')))
    except (OSError, ValueError):
        pass
    return r


def jid_of(name: str) -> str:
    """Номер «задания» для SPOOL из имени листа: 22 знака [A-Za-z0-9_-] (как `render_tour.TOKEN_RE`), один и тот же при повторе."""
    return base64.urlsafe_b64encode(hashlib.sha256(name.encode()).digest())[:22].decode()


def photo_ok_po_predmetam(data: dict) -> set:
    """Z87 шаг 2 (22.12): правило `photo_ok` для ЭТАЖЕЙ — в комнате есть вариант с предметами (масштаб листа не сверяют, штатное «гостиная/спальня + verified» им не подходит).
    Правит `data` на месте: `photo_ok` каждой комнаты = True/False по предметам. → {id комнат с предметами}. Один источник: им пользуются заказ кадров (`prepare`) и сборка версии,
    которую видит страница (`conveyor.Conveyor.build`): без этого сервер и страница отвечали `photo_not_allowed`, хотя кадры уже лежали в кэше (живой тур F2Xh_x…, 22.12)."""
    have = {str(v.get('room_id') or 'living') for v in data.get('variants') or [] if v.get('items')}
    for room in data.get('apartment_rooms') or []:
        room['photo_ok'] = str(room.get('id')) in have
    return have


def prepare(data: dict, r: dict) -> tuple:
    """Данные тура → копия для заготовки: `photo_ok` = в комнате есть вариант с предметами; адрес фото товара переписан по `img_remap`. → (копия, {комнаты с предметами})."""
    data = json.loads(json.dumps(data))
    have = photo_ok_po_predmetam(data)
    remap = r.get('img_remap') or {}
    for v in data.get('variants') or []:
        for it in (v.get('items') or []) + (v.get('decor') or []):
            sku = it.get('sku') or {}
            for k in ('img', 'img_art'):
                x = sku.get(k)
                for old, new in remap.items():
                    if isinstance(x, str) and x.startswith(old):
                        sku[k] = new + x[len(old):]
    return data, have


CAMS_BUDGET_S = 90.0       # срок досчёта ракурсов перед заказом фото (7 вариантов — около 6 с, `cams_par`)


def dopisat_rakursy(data: dict, log=print, budget_s: float = CAMS_BUDGET_S, jobs: int = 2, cams_fn=None) -> tuple:
    """Z87 (21.12, тур eULbxMEy): снимок кадра (`render_snapshot.canonicalize`) не принимает вариант без пары ракурсов C1/C2 (`bad_cams`), а версия, что воркер /try кладёт в
    спул, их не имеет: сборка отдаёт ракурсам срок стадии, которого после мебели нет («на ракурсы не осталось срока стадии (0 с)»). Все 5 комнат тура отказались, кадры не
    встали в очередь, машина включилась зря. Здесь ракурсы досчитываются тем же `cams_par.cams` (то же, что у витрины и перевыпуска) для вариантов с предметами без пары.
    → (данные, сколько вариантов с предметами без пары осталось). Пара уже есть (сотня, перевыпуск) — данные те же, ничего не считается. Сбой — строка в журнал, не исключение."""
    need = [v for v in data.get('variants') or [] if v.get('items') and not v.get('cams')]
    if not need:
        return data, 0
    try:
        if cams_fn is None:
            sc = os.path.join(REPO, 'tools', 'scout')
            if sc not in sys.path:
                sys.path.append(sc)
            import cams_par
            cams_fn = cams_par.cams
        with tempfile.TemporaryDirectory(prefix='foto-cams-', dir=os.environ.get('TMPDIR') or None) as tmp:
            path = os.path.join(tmp, 'data.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
            log('  ' + str(cams_fn(REPO, path, jobs, budget_s)))
            with open(path, encoding='utf-8') as f:
                data = json.load(f)
    except Exception as e:  # noqa: BLE001 — досчёт не роняет заказ: без пары снимок сам откажет, и это будет видно строкой
        log(f'  ракурсы для фото не досчитаны: {e!r}')
    return data, sum(1 for v in data.get('variants') or [] if v.get('items') and not v.get('cams'))


def storozh_kamer(data: dict, log=print) -> list:
    """Z87 (23.12, директор ❓4): пункт сторожа «камера не подменена рендером». Пара C1/C2 каждого варианта — через те же `shell_geom.cam_ok`/`clear_of`, что у рендера кадра
    (`tools/scout/cam_guard.py`): рендер молча ставит другую камеру, если глаз ближе 60 см к мебели выше 40 см и т. п., и кадр расходится с окном 3D (тур 23.12: «кровати нет в кадре»).
    Строка «❗ сторож камер: …» в журнал на каждую подмену; заказ не блокирует (кадр всё равно честный, но не тот ракурс). → список подмен; сбой — [] и строка."""
    try:
        sc = os.path.join(REPO, 'tools', 'scout')
        if sc not in sys.path:
            sys.path.append(sc)
        import cam_guard
        return cam_guard.log_data(data, log)
    except Exception as e:  # noqa: BLE001 — сторож не роняет заказ
        log(f'  сторож камер: недоступен ({e!r})')
        return []


KAMERA_TEKST = {      # Z87 (директор 28.12): подменённую камеру НЕ показываем — вместо кадра человеку этот текст (RU, EN); вид причины — `cam_guard.replaced`
    'outside': ('камера оказалась бы за пределами комнаты', 'the camera would end up outside the room'),
    'near_furniture': ('камера оказалась бы вплотную к мебели', 'the camera would end up right next to furniture'),
    'view': ('в кадр попала бы стена или крупный предмет вплотную', 'a wall or a large item would fill the frame'),
}


def kamery_otkaz(prep: dict, found: list) -> tuple:
    """Z87 (директор 28.12): рендер подменил бы камеру пары C1/C2 → кадр снят не оттуда, где окно 3D («кровати нет в кадре»). Такой кадр НЕ заказываем и не показываем: вариант
    убирается из данных заказа (снимок принимает только ПАРУ), комната остаётся без фото со статусом человеческим языком. Другие варианты той же комнаты идут как были.
    → (данные без этих вариантов, {комната: {'variants', 'cams', 'why', 'ru', 'en'}}). Нет подмен — данные те же, пусто."""
    bad = {f['variant'] for f in found if f.get('variant')}
    if not bad:
        return prep, {}
    net = {}
    for v in prep.get('variants') or []:
        if v.get('id') not in bad:
            continue
        mine = [f for f in found if f.get('variant') == v.get('id')]
        kind = mine[0].get('kind') or 'view'
        ru, en = KAMERA_TEKST.get(kind, KAMERA_TEKST['view'])
        room = str(v.get('room_id') or 'living')
        e = net.setdefault(room, {'variants': [], 'cams': [], 'why': [], 'code': 'camera_' + (kind if kind in KAMERA_TEKST else 'view'), 'ru': '', 'en': ''})
        e['variants'].append(v['id'])
        e['cams'] += [f['name'] for f in mine]
        e['why'] += [f['why'] for f in mine]
        e['ru'] = e['ru'] or f'Фото этой комнаты пока нет: {ru}, и снимок показал бы не то, что в 3D. Подвиньте мебель или расставьте комнату ещё раз.'
        e['en'] = e['en'] or f'No photo of this room yet: {en}, so it would not match the 3D view. Move the furniture or lay the room out again.'
    out = dict(prep)
    out['variants'] = [v for v in prep.get('variants') or [] if v.get('id') not in bad]
    return out, net


def bez_modelej_otkaz(prep: dict, log=print) -> tuple:
    """Z87-n3 шаг 7 (директор 28.12, живая проба шагов 6): комната, где НИ У ОДНОГО предмета нет модели (все — коробки габарита, `render_snapshot.is_box_item`), снималась
    как «готова», а на кадре голая стена и дверь (ванные тура 25.12). Такой вариант НЕ заказываем: убирается из данных заказа, комната получает статус со своим кодом `no_models`
    и текстом с именами предметов. Хоть у одного предмета модель есть — вариант идёт как был (недостающие страница называет списком «без модели»). Правило общее, по предметам.
    → (данные без этих вариантов, {комната: {'variants', 'code', 'ru', 'en', 'names'}}). Нет таких — данные те же, пусто. Сбой проверки — не отказываем (кадр честнее отказа)."""
    try:
        sc = os.path.join(REPO, 'tools', 'scout')
        if sc not in sys.path:
            sys.path.append(sc)
        import render_snapshot as RS
        bad = [v for v in prep.get('variants') or [] if v.get('items') and all(RS.is_box_item(it) for it in v['items'])]
    except Exception as e:  # noqa: BLE001 — проверка не роняет заказ
        log(f'  проверка «есть ли модели в комнате»: недоступна ({e!r})')
        return prep, {}
    if not bad:
        return prep, {}
    titles = {str(r.get('id')): r for r in prep.get('apartment_rooms') or [] if isinstance(r, dict)}
    net: dict = {}
    for v in bad:
        room = str(v.get('room_id') or 'living')
        e = net.setdefault(room, {'variants': [], 'code': 'no_models', 'ru': '', 'en': '', 'names': []})
        e['variants'].append(v['id'])
        for it in v['items']:
            n = str(it.get('role') or '').strip()[:60]
            if n and n not in e['names']:
                e['names'].append(n)
    for room, e in net.items():
        t = titles.get(room) or {}
        names = ', '.join(e['names'][:8])
        ru_t, en_t = str(t.get('titleRu') or '').strip(), str(t.get('titleEn') or '').strip()
        e['ru'] = (f'Для комнаты «{ru_t}»' if ru_t else 'Для этой комнаты') + f' пока нет 3D-моделей: {names}.'
        e['en'] = (f'No 3D models yet for the room "{en_t}"' if en_t else 'No 3D models yet for this room') + f': {names}.'
    out = dict(prep)
    gone = {v['id'] for v in bad}
    out['variants'] = [v for v in prep.get('variants') or [] if v.get('id') not in gone]
    return out, net


def kamery_status_zapisat(jid: str, net: dict, rt, log=print, status_dir: str | None = None) -> None:
    """Статус «фото комнаты нет — камера» рядом с заданием: `<TRIAL_WORK_DIR>/<задание>/foto-kamery.json` (страница читает его в шаге 4). Сбой записи — строка, не исключение."""
    try:
        base = status_dir or getattr(rt, 'TRIAL_ROOT', None) or os.environ.get('TRIAL_WORK_DIR') or os.path.expanduser('~/remlab-logs/trial')
        d = os.path.join(base, jid) if not status_dir else status_dir
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, 'foto-kamery.json'), 'w', encoding='utf-8') as f:
            json.dump({'ts': int(time.time()), 'rooms': net}, f, ensure_ascii=False)
    except OSError as e:
        log(f'{jid}: статус «камера» не записан ({e!r})')


def komnaty_status(prep: dict, net: dict) -> dict:
    """Z87-n3 шаг 4: что решено по комнатам тура — {комната: {'variants': [заказаны], 'refused': {'variants','code','ru','en'}}} (`render_tour.status_write`, страница: «готово N из M» и причина).
    Заказаны — варианты с предметами и парой C1/C2 (после отказа по камере); `net` — комнаты/варианты, снятые по камере (`kamery_otkaz`)."""
    rooms: dict = {}
    for v in prep.get('variants') or []:
        if v.get('items') and v.get('cams'):
            rooms.setdefault(str(v.get('room_id') or 'living'), {'variants': []})['variants'].append(v['id'])
    for room, e in (net or {}).items():
        rooms.setdefault(room, {'variants': []})['refused'] = {k: e.get(k) for k in ('variants', 'code', 'ru', 'en')}
    return rooms


def status_komnat_zapisat(jid: str, prep: dict, net: dict, rt, log=print) -> None:
    f = getattr(rt, 'status_write', None)
    if callable(f):
        f(jid, komnaty_status(prep, net), log=log)


def frames_of(data: dict, name: str, log=print) -> tuple:
    """Какие кадры ждём: {вариант: отпечаток сцены} и {вариант: причина пропуска}. Тот же отбор, что у `TourWarmer` (`render_tour.eligible_snaps`) + «нет файла сцены».
    Ключ кадра здесь НЕ считается: службу кадров держат с версиями на момент её старта, а код в папке мог уйти вперёд (9.12: расчёт здесь дал другие ключи, чем у службы) —
    ключ берётся из записи самой службы по отпечатку (`key_of_digest`)."""
    import render_tour as RT
    snaps = RT.eligible_snaps(data, f'tour:{jid_of(name)}', log)
    digs, skip = {}, {}
    got = {lb.split('/')[-1] for lb, _ in snaps}
    for v in data.get('variants') or []:
        if v['id'] not in got and v.get('items'):
            skip[v['id']] = 'снимок не принят: предмет без ключа каталога (серая коробка)'
    for label, snap in snaps:
        vid = label.split('/')[-1]
        miss = (snap.get('frame_inputs') or {}).get('missing')
        if miss:
            skip[vid] = 'inputs_missing: ' + str(miss)[:120]
        else:
            digs[vid] = snap.get('scene_digest') or snap['scene_hash']
    return digs, skip


def expected_key(digest: str, jobs_path: str) -> str:
    """Ключ кадра, под которым служба положит кадры сейчас: `render_input.frame_key(отпечаток, программа сейчас, пресет сейчас)`. Версию Blender берём из последнего готового задания службы
    (Blender стоит на машине Salad, не здесь). Не удалось посчитать (нет готовых заданий, нет модулей) — ''."""
    try:
        import render_exec as RX
        import render_input as RI
        jobs = json.load(open(jobs_path, encoding='utf-8')).get('jobs') or {}
        done = [j for j in jobs.values() if isinstance(j, dict) and j.get('status') == 'done' and ((j.get('result') or {}).get('versions') or {}).get('blender')]
        if not done:
            return ''
        ver = max(done, key=lambda j: float(j.get('ts') or 0))['result']['versions']
        return RI.frame_key(digest, RI.renderer_digest(ver['blender']), RI.preset_digest(RX.preset()))
    except Exception:  # noqa: BLE001 — нет модулей/файла: запасной путь по записям службы
        return ''


def key_of_digest(digest: str, jobs_path: str) -> str:
    """Ключ кадра по отпечатку сцены. Сперва — тот, что служба посчитает СЕЙЧАС (`expected_key`): сменилась программа рендера (свет, материалы) — ключ другой, старые кадры устарели и их брать нельзя,
    а новые ещё не лежат. Не посчитать — запасной путь: САМОЕ НОВОЕ задание службы с этим отпечатком, и только если оно готово. Нет записи или не готово — ''."""
    k = expected_key(digest, jobs_path)
    if k:
        return k
    try:
        jobs = json.load(open(jobs_path, encoding='utf-8')).get('jobs') or {}
    except (OSError, ValueError):
        return ''
    best = max((j for j in jobs.values() if isinstance(j, dict) and j.get('hash') == digest and j.get('key')),
               key=lambda j: float(j.get('ts') or 0), default=None)
    return str(best['key']) if best and best.get('status') == 'done' else ''


def ready_keys(digs: dict, results: str, jobs_path: str) -> dict:
    """{вариант: ключ} тех кадров, что уже готовы (оба кадра лежат в кэше службы)."""
    out = {}
    for vid, dg in digs.items():
        k = key_of_digest(dg, jobs_path)
        if k and all(os.path.isfile(os.path.join(results, k, f'{c}.jpg')) for c in ('C1', 'C2')):
            out[vid] = k
    return out


def cache_paths() -> tuple:
    """Где лежат готовые кадры и записи службы: (папка кэша, файл заданий). Одно место для `main` и `est_novye_klyuchi`."""
    return (os.environ.get('RENDER_RESULTS') or os.path.expanduser('~/scout-scenes/render-cycles'),
            os.environ.get('RENDER_JOBS') or os.path.expanduser('~/scout-scenes/render-jobs.json'))


def est_novye_klyuchi(jid: str, prep: dict, log=print) -> bool:
    """Z87 п.4 (28.12, живая проба: заказ без единого нового ключа всё равно включил машину — платный прогрев впустую): нужна ли машина рендера этому заказу.
    Да — если у какого-то варианта кадр (ключ по отпечатку СВОЕЙ комнаты) ещё не лежит в кэше службы; нет — все кадры готовы (правка не тронула комнаты, повторный заказ того же тура).
    Экономим только при ПОЛОЖИТЕЛЬНО подтверждённом полном кэше. Не удалось посчитать (нет модулей, нет node, служба не отвечает, ни один снимок не принят) — ДА, как было: лишний прогрев
    дешевле тура без кадров, а «нечего снимать» из-за сбоя сборки снимка нельзя принять за «всё готово»."""
    try:
        digs, _skip = frames_of(prep, jid, lambda *a, **k: None)
        if not digs:
            return True
        results, jobs_path = cache_paths()
        return len(ready_keys(digs, results, jobs_path)) < len(digs)
    except Exception as e:  # noqa: BLE001 — решение «нужна ли машина» не должно ронять заказ
        log(f'{jid}: нужна ли машина — не посчитано ({e!r}), включаю как раньше')
        return True


def copy_frames(name: str, digs: dict, skip: dict, results: str, out: str, jobs_path: str) -> dict:
    """Готовые кадры → <out>/<лист>/<вариант>-C1|C2.jpg; → запись манифеста листа (кадры, пропуски с причиной, «не дождались»)."""
    rec = {'frames': {}, 'skip': skip, 'missing': []}
    os.makedirs(os.path.join(out, name), exist_ok=True)
    got = ready_keys(digs, results, jobs_path)
    for vid in digs:
        if vid not in got:
            rec['missing'].append(vid)
            continue
        files = {}
        for c in ('C1', 'C2'):
            shutil.copy(os.path.join(results, got[vid], f'{c}.jpg'), os.path.join(out, name, f'{vid}-{c}.jpg'))
            files[c] = f'{name}/{vid}-{c}.jpg'
        rec['frames'][vid] = {'key': got[vid], **files}
    return rec


def zakaz_kadrov_ex(jid: str, data: dict, rt, python: str, r: dict | None = None, log=print, status_dir: str | None = None, report=None, only_rooms=None, cause: str = '') -> dict:
    """ОДНО МЕСТО ЗАКАЗА ФОТО КОМНАТ (владелец 18.12, TG 7276/7281): расстановка комнат принята → кадры C1/C2 каждой комнаты с предметами ставятся в очередь Salad.
    Зовут и воркер /try (после версии с мебелью, `Worker.tour_foto`), и пакет/сотня (`main`) — второго пути нет. Машина включается ТОЛЬКО здесь и только если есть что снимать.
    Выключатели `rules/render-foto.json`: `enabled` (шаг целиком) и `posle_rasstanovki` (заказ из воркера; у `main` не проверяется). `rt` — `render_tour` (None — крючки выключены).
    Z177 зона Е: возвращает решение по комнатам — `{'ordered': число комнат с предметами, по которым заказ ушёл (0 — не заказывали), 'rooms': {комната: {'state': queued|refused|failed, 'code', 'variants',
    'frame_keys', 'reused'}}}`; `report` (если дан, `reporter(...)`) получает `rooms` и шлёт сайту (`POST /api/trial/worker/foto-status`) — сбой отчёта заказ не ломает. Прежняя `zakaz_kadrov` → число.
    `only_rooms` (id комнат, что пересобраны — подсказка зоны Д) и `cause` (upload|edit_room|edit_opening|recompute|confirm|fon|edit) принимаются под сигнатуру `Worker.tour_foto` (kontrakt-d), заказ ими НЕ сужается:
    ключ кадра считается по содержимому сцены, неизменённая комната берётся из кэша службы, а изменённая, которой нет в подсказке, иначе осталась бы без нового кадра. Причина уходит в журнал."""
    r = r or rules()
    itog = {'ordered': 0, 'rooms': {}}
    if cause or only_rooms:
        log(f'{jid}: заказ фото комнат — причина {cause or "—"}, затронуты {sorted(only_rooms) if only_rooms else "не указаны"} (подсказка; заказ — по подписям сцены)')
    if rt is None or not int(r['enabled']):
        return itog
    prep, have = prepare(data, r)
    if not have:
        return itog
    prep, bez = dopisat_rakursy(prep, log)                 # до включения машины: без пары снимок не принят — машину не греем зря
    net: dict = {}
    wrote = False
    prep, nomod = bez_modelej_otkaz(prep, log)             # Z87-n3 шаг 7: комната, где нет модели ни у одного предмета, — кадров не заказываем (голая стена), статус `no_models`
    if nomod:
        net = nomod
        have = photo_ok_po_predmetam(prep)
        status_komnat_zapisat(jid, prep, net, rt, log)
        wrote = True
        log(f'{jid}: фото не заказано — в комнате нет моделей: ' + '; '.join(f'{k}: {v["names"]}' for k, v in nomod.items()))
        if not have:
            log(f'{jid}: автофото не заказано: ни в одной комнате нет моделей — вместо кадров статус людям')
            return _itog(itog, jid, prep, net, 0, report, log, ok=True)   # Z177-Е: функция отдаёт dict (`zakaz_kadrov` берёт ['ordered']); Z87-n3 шаг 7 вернул тут int
    found = storozh_kamer(prep, log)                       # Z87 (23.12): рендер подменит камеру — кадр не оттуда, где окно 3D; ❗ строкой в журнал
    if found and str(r.get('kamery_podmena', 'ne_pokazyvat')) == 'ne_pokazyvat':      # директор 28.12: подменённую камеру не показываем (`kak_est` — прежнее: заказ идёт)
        prep, net_kam = kamery_otkaz(prep, found)
        net = {**nomod, **net_kam}                         # комната и без моделей, и с подменой камеры у другого варианта — причина камеры (её можно исправить)
        kamery_status_zapisat(jid, net_kam, rt, log, status_dir)
        have = photo_ok_po_predmetam(prep)                 # комнаты, где остались варианты с предметами
        status_komnat_zapisat(jid, prep, net, rt, log)     # шаг 4: страница скажет «готово N из M» и причину (в т.ч. когда заказывать нечего)
        wrote = True
        log(f'{jid}: ❗ фото не заказано по камере (рендер подменил бы): ' + '; '.join(f'{k}: {v["variants"]} {v["cams"]}' for k, v in net_kam.items()))
        if not have:
            log(f'{jid}: автофото не заказано: камера в каждой комнате не там, где окно 3D (сторож камер) — вместо кадров статус людям')
            return _itog(itog, jid, prep, net, 0, report, log, ok=True)
    if bez and not any(v.get('items') and v.get('cams') for v in prep.get('variants') or []):      # ни у одного — заказывать нечего; у части — остальные снимок отсеет сам, строкой
        log(f'{jid}: автофото не заказано: нет ракурсов у {bez} вариантов с предметами (снимок кадра без пары C1/C2 не принимается)')
        return _itog(itog, jid, prep, net, 0, report, log, ok=True)
    if not wrote:
        status_komnat_zapisat(jid, prep, net, rt, log)
    if est_novye_klyuchi(jid, prep, log):                  # Z87 п.4: машина — только если есть кадр не из кэша (иначе платный прогрев впустую); заказ службе уходит в любом случае (статус комнат, «готово N из M»)
        rt.begin(jid, python, log)
    else:
        log(f'{jid}: все кадры уже в кэше — машину не включаю')
    if not rt.publish(jid, json.dumps(prep, ensure_ascii=False).encode('utf-8'), 'etazhi', log):
        return _itog(itog, jid, prep, net, 0, report, log, ok=False)
    log(f'фото комнат: заказ кадров {jid} — комнат с предметами {len(have)}, машина Salad')
    return _itog(itog, jid, prep, net, len(have), report, log, ok=True)


def zakaz_kadrov(jid: str, data: dict, rt, python: str, r: dict | None = None, log=print, status_dir: str | None = None) -> int:
    """Прежний вход заказа (воркер, пакет, сотня, тесты): число комнат с предметами, по которым заказ ушёл (0 — не заказывали). Само решение — `zakaz_kadrov_ex`."""
    return zakaz_kadrov_ex(jid, data, rt, python, r, log, status_dir)['ordered']


def _kod_propuska(why: str) -> str:
    """Причина пропуска листа (`frames_of`) → код словаря `rules/foto-prichiny.json`."""
    return 'inputs_missing' if str(why).startswith('inputs_missing') else 'bad_item'


def sostoyanie_komnat(prep: dict, net: dict, ok: bool = True) -> dict:
    """Решение по комнатам для сайта (Z177 Е): {комната: {'state': queued | refused | failed, 'code', 'variants'}}. queued — есть вариант с предметами и парой C1/C2 (после отказа по камере);
    refused — камера (`net`, коды `camera_*`) или нет ракурсов (`no_cams`); failed (`render_failed`) — службе кадров заказ положить не удалось (`ok=False`)."""
    out = {}
    for room, e in komnaty_status(prep, net).items():
        if e.get('variants'):
            out[room] = {'state': 'queued' if ok else 'failed', 'code': '' if ok else 'render_failed', 'variants': list(e['variants'])}
        else:
            out[room] = {'state': 'refused', 'code': str((e.get('refused') or {}).get('code') or 'camera_view'), 'variants': []}
    for v in prep.get('variants') or []:
        room = str(v.get('room_id') or 'living')
        if v.get('items') and not v.get('cams') and room not in out:
            out[room] = {'state': 'refused', 'code': 'no_cams', 'variants': []}
    return out


def dopolnit_kadrami(jid: str, prep: dict, rooms: dict, log=print, results: str | None = None, jobs_path: str | None = None) -> None:
    """Ключи кадров и «уже в кэше» по заказанным комнатам: `frame_keys` (ключ кадра службы по отпечатку сцены), `reused` — все кадры комнаты уже лежат в кэше (пересчёта не будет). Правит `rooms` на месте.
    Не посчиталось (нет модулей, службы, файла) — полей нет: сайт не считает кадры готовыми по умолчанию. Заодно отсев снимка (`bad_item`, `inputs_missing`): комната без единого принятого варианта — refused."""
    try:
        digs, skip = frames_of(prep, jid, log)
        results = results or os.environ.get('RENDER_RESULTS') or os.path.expanduser('~/scout-scenes/render-cycles')
        jobs_path = jobs_path or os.environ.get('RENDER_JOBS') or os.path.expanduser('~/scout-scenes/render-jobs.json')
        got = ready_keys(digs, results, jobs_path)
        for room, e in rooms.items():
            if e['state'] != 'queued':
                continue
            mine = [v for v in e['variants'] if v in digs]
            if not mine:
                bad = [skip[v] for v in e['variants'] if v in skip]
                e.update(state='refused', code=_kod_propuska(bad[0]) if bad else 'inputs_missing')
                continue
            e['frame_keys'] = [k for k in (key_of_digest(digs[v], jobs_path) for v in mine) if k]
            e['reused'] = all(v in got for v in mine)
    except Exception as ex:  # noqa: BLE001 — отчёт о кэше не должен ронять заказ
        log(f'{jid}: кэш кадров для отчёта не посчитан ({ex!r}) — «готово» сайту не говорим')


def _itog(itog: dict, jid: str, prep: dict, net: dict, ordered: int, report, log, ok: bool) -> dict:
    """Собрать решение по комнатам, отправить сайту (если дан `report`), вернуть итог заказа."""
    itog['ordered'] = ordered
    itog['rooms'] = sostoyanie_komnat(prep, net, ok)
    if report is not None:
        if ok and ordered:
            dopolnit_kadrami(jid, prep, itog['rooms'], log)
        try:
            report(itog['rooms'])
        except Exception as e:  # noqa: BLE001 — отчёт сайту не роняет заказ
            log(f'{jid}: отчёт сайту о фото комнат не ушёл ({e!r})')
    return itog


def reporter(jid: str, bundle: bytes, post, cause: str = '', log=print):
    """Отчёт сайту: `post(тело)` — POST `/api/trial/worker/foto-status` (у воркера: `lambda b: self._post('/api/trial/worker/foto-status', b, tries=2)`). Тело — `{id, bundleSha, cause, rooms}`;
    `bundleSha` — sha256 точных байтов версии, по которой заказывали (сайт применяет отчёт только к текущей версии). → функция `report(rooms)`."""
    sha = hashlib.sha256(bundle).hexdigest()

    def report(rooms: dict) -> None:
        body_rooms = []
        for room, e in sorted(rooms.items()):
            item = {'room': str(room)[:40], 'state': e['state']}
            if e.get('code'):
                item['code'] = e['code']
            if e.get('variants'):
                item['variants'] = [str(v)[:80] for v in e['variants']][:20]
            if e.get('frame_keys'):
                item['frameKeys'] = [str(k)[:80] for k in e['frame_keys']][:20]
            if 'reused' in e:
                item['reused'] = bool(e['reused'])
            body_rooms.append(item)
        if not body_rooms:
            return
        body = {'id': jid, 'bundleSha': sha, 'rooms': body_rooms[:40]}
        if cause:
            body['cause'] = cause
        st = post(body)
        if st not in (200, None):
            log(f'{jid}: отчёт сайту о фото комнат — ответ {st}')
    return report


def prichina(code: str, path: str | None = None) -> dict:
    """Причина «кадра нет» по коду из ЕДИНОГО словаря `rules/foto-prichiny.json` (его же читает сайт: `lib/trial/foto-prichiny.ts`) → {'code','ru','en'}. Нет кода — `unknown`."""
    try:
        d = json.load(open(path or os.path.join(HERE, 'rules', 'foto-prichiny.json'), encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    c = code if isinstance(code, str) and isinstance(d.get(code), dict) else 'unknown'
    e = d.get(c) or {}
    return {'code': c, 'ru': str(e.get('ru') or ''), 'en': str(e.get('en') or '')}


def foto_net(data: dict, rec: dict) -> dict:
    """Комнаты с предметами, у которых нет ни одного кадра: {комната: причина}. Причина — из пропусков листа, «не дождались» или «кадров нет» (молча пропадать комната не должна)."""
    rooms = {}
    for v in data.get('variants') or []:
        if v.get('items'):
            rooms.setdefault(str(v.get('room_id') or 'living'), []).append(v['id'])
    out = {}
    for room, vids in rooms.items():
        if any(x in rec['frames'] for x in vids):
            continue
        why = [rec['skip'][x] for x in vids if x in rec['skip']]
        out[room] = why[0] if why else ('не дождались кадров' if any(x in rec['missing'] for x in vids) else 'кадров нет')
    return out


def itog_foto(name: str, data: dict, rec: dict) -> str:
    """Итоговая строка листа: «комнат с фото N из M; без фото: …». Лист без комнат с предметами — «0 из 0»."""
    n_all = len({str(v.get('room_id') or 'living') for v in data.get('variants') or [] if v.get('items')})
    net = rec.get('foto_net') or {}
    s = f'{name}: комнат с фото {n_all - len(net)} из {n_all}'
    return s + ('; ❗ без фото: ' + '; '.join(f'{r} — {w}' for r, w in net.items()) if net else '')


def reestr_stranicy(data: dict, rec: dict) -> dict:
    """Готовые кадры листа → то, что читает страница сотни (`foto/<лист>.json`, вид ответа «список фото»). `prebuilt` — кадр снят по данным страницы:
    годен, пока расстановку комнаты не меняли. Папка `<out>` кладётся рядом со страницей под именем `foto/`."""
    by = {v.get('id'): v for v in data.get('variants') or []}
    out = []
    for n, (vid, fr) in enumerate(rec['frames'].items(), 1):
        v = by.get(vid) or {}
        out.append({'ts': n, 'quality': 'render', 'prebuilt': True, 'room_id': str(v.get('room_id') or 'living'), 'variant_id': vid,
                    'style': v.get('style') or '', 'variant': v.get('title') or '',
                    'shots': [{'url': f'foto/{fr[c]}', 'thumb': f'foto/{fr[c]}', 'camera': c} for c in ('C1', 'C2')]})
    return {'shots': out}


def batches(plan: dict, limit: int) -> list:
    """Листы пачками по ≤ `limit` кадров (лист не режется; лист больше лимита — своя пачка). Заготовка тура живёт в очереди `ttl_s` (30 мин) и потом снимается — всю сотню разом
    ставить нельзя: машина (один рабочий на заготовки) успеет только часть, остальное пропадёт. Пачка должна считаться заметно быстрее срока."""
    out, cur, n = [], [], 0
    for name, (_, digs, _) in plan.items():
        if cur and n + len(digs) > limit:
            out.append(cur)
            cur, n = [], 0
        cur.append(name)
        n += len(digs)
    return out + ([cur] if cur else [])


def spent_today() -> float:
    """Сколько машина рендера потратила за сегодня (по Лондону), долл. — из её состояния; нет данных — 0."""
    try:
        import render_machine as RM
        st = json.load(open(os.path.join(RM.STATE_DIR, 'state.json'), encoding='utf-8'))
        return float(st.get('spent_usd') or 0) if st.get('spent_date') == RM.london_date(time.time()) else 0.0
    except Exception:  # noqa: BLE001
        return 0.0


def _card_dir(argv=None, *a, **kw):
    """папка прогона для карточки RUN.json = папка кадров (--out или ETAZHI_FOTO_OUT)"""
    for x in (argv if argv is not None else sys.argv[1:]):
        if x.startswith('--out='):
            return x.split('=', 1)[1]
    return os.environ.get('ETAZHI_FOTO_OUT') or os.getcwd()


try:
    sys.path.append(os.path.join(REPO, 'tools', 'ops'))     # в конец: модули вызывающего не заслоняем
    from run_card import carded  # noqa: E402  (П1.161 шаг 5: карточка прогона RUN.json у CLI; сбой карточки прогон не валит)
except ImportError as _rc_err:
    print('render_foto: карточка прогона недоступна (%s) — прогон идёт без неё' % _rc_err, file=sys.stderr)

    def carded(run_dir, task=None, intermediate=None):
        return lambda fn: fn


@carded(_card_dir)
def main(argv: list) -> int:
    names = [a for a in argv if not a.startswith('--')]
    opt = {a.split('=')[0]: (a.split('=')[1] if '=' in a else '1') for a in argv if a.startswith('--')}
    r = rules()
    if not int(r['enabled']):
        print('шаг выключен (rules/render-foto.json: enabled=0) — ничего не ставлю, машину не включаю')
        return 0
    scout = os.path.join(REPO, 'tools', 'scout')
    sys.path[:0] = [scout, os.path.join(scout, 'render_gpu'), os.path.join(scout, 'salad')]
    os.environ.setdefault('RENDER_KEY_V2', '1')
    os.environ.setdefault('RENDER_EXECUTOR', EXECUTOR)
    import render_tour as RT
    src_dir, out = opt.get('--src') or os.environ['ETAZHI_TOUR_DATA'], opt.get('--out') or os.environ['ETAZHI_FOTO_OUT']
    results, jobs_path = cache_paths()
    os.makedirs(out, exist_ok=True)
    plan, total = {}, 0
    for name in names:
        done = os.path.join(out, f'manifest-{name}.json')
        if os.path.isfile(done) and '--again' not in opt:
            try:
                if not json.load(open(done, encoding='utf-8')).get('missing'):
                    print(f'{name}: уже готов (manifest) — пропуск')
                    continue
            except (OSError, ValueError):
                pass
        data, _ = prepare(json.load(open(os.path.join(src_dir, f'{name}.json'), encoding='utf-8')), r)
        digs, skip = frames_of(data, name)
        plan[name] = (data, digs, skip)
        total += len(digs)
        print(f'{name}: кадров {len(digs)}, пропуск {len(skip)}', flush=True)
    print('кадров всего:', total, flush=True)
    if total > int(r['max_frames']):
        print(f'больше потолка max_frames={r["max_frames"]} — не ставлю')
        return 2
    if '--dry' in opt or not total:
        print('машину не включаю')
        return 0
    py, cap, bad = sys.executable, float(r['cap_usd']), 0
    start_spent = spent_today()
    ready_n = 0
    for chunk in batches(plan, int(r['batch_frames'])):
        if spent_today() >= cap:
            print(f'потрачено за день {spent_today():.2f} долл. ≥ потолка {cap} — стоп, остальное не ставлю', flush=True)
            return 3
        for name in chunk:
            if plan[name][1]:
                zakaz_kadrov(jid_of(name), plan[name][0], RT, py, r)
        t0 = time.time()
        while time.time() - t0 < float(opt.get('--wait') or r['wait_min']) * 60:
            left = sum(len(plan[n][1]) - len(ready_keys(plan[n][1], results, jobs_path)) for n in chunk)
            print(time.strftime('%H:%M:%S'), f'пачка {chunk[0]}…{chunk[-1]}: осталось кадров {left}, потрачено сегодня {spent_today():.3f} долл.', flush=True)
            if not left:
                break
            time.sleep(float(r['poll_s']))
        miss = 0
        for name in chunk:
            m = copy_frames(name, plan[name][1], plan[name][2], results, out, jobs_path)
            RT.finish(jid_of(name))
            m['foto_net'] = foto_net(plan[name][0], m)
            print(itog_foto(name, plan[name][0], m), flush=True)
            json.dump(m,open(os.path.join(out, f'manifest-{name}.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            json.dump(reestr_stranicy(plan[name][0], m), open(os.path.join(out, f'{name}.json'), 'w', encoding='utf-8'), ensure_ascii=False)
            ready_n += len(m['frames'])
            miss += len(m['missing'])
        print(f'пачка готова: кадров всего {ready_n}, не дождались в пачке {miss}, за прогон потрачено {spent_today() - start_spent:.3f} долл.', flush=True)
        bad = bad + 1 if miss else 0
        if bad >= 2:
            print('две пачки подряд без кадров — стоп (машина не поднялась? потолок?)', flush=True)
            return 4
    print('готово кадров:', ready_n, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
