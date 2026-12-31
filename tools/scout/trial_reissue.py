#!/usr/bin/env python3
"""ПЕРЕСБОРКА ГОТОВОГО ТУРА «КАК ЕСТЬ» (план agent-trial-08; T-20261110-05): данные страницы на ТЕКУЩЕМ коде сборщика из сохранённого
`result` задания и его последней опубликованной версии — без нового разбора плана и без нового подбора мебели (0 $).

Зачем: тур собирается один раз; правки сборщика и страницы (уникальные имена товаров, вкладка плана с дверями, порядок комнат)
на готовые туры не попадают, а «Обустроить» берёт только комнаты «ждут проверки». Ставит оператор (`tools/floorplan/reissue.py`).

Откуда что берётся:
  заново (текущий `trial_bundle.build` по `result`): план (`trial.panels` со стенами и проёмами), подписи и порядок комнат, этажи,
    `rooms_geo` комнат вне подбора, исходы прочих комнат (кухня, прихожая…), правила страницы, опрос, `photo_ok`, ленты замен, имена товаров;
  из прежней версии (входов подбора уже нет: сцена гостиной и куски спален живут в рабочих папках DEV сутки): ВЫБОР мебели —
    варианты комнаты с предметами (роль, место, поворот, модель, размеры, цвет, камеры), исход комнаты (готово / отказ с текстом /
    ждёт проверки), отметка «размеры примерные» и коробка комнаты (`w`, `d`, проёмы — предметы стоят в её координатах; у пустой
    перенесённой комнаты — тоже прежняя, её считала стадия подбора).
Комнату сопоставляем по (панель, id комнаты плана) через `trial.panels` обеих версий, а не по id страницы: нумерация могла смениться.
Комната-цель, которой в прежней версии нет (новый код признал её гостиной/спальней), а подбор для неё не делался, — честный отказ
`reissue_no_source` (пустая комната с текстом), а не вечное «подбирается».

  ~/venvs/scout/bin/python trial_reissue.py <job_id> <result.json> <bundle-прежний.json> --out <bundle-новый.json> [--carry-pids-by-img]
  `--carry-pids-by-img`: `sku.pid` у перенесённых предметов по плитке фото (только при одном `sid` на фото; `TB.carried_pids`), без флага — как раньше
  `--osi <файл>`: доклейка осей стен старому туру (ответ 137; файл пишет `floorplan/reissue.py:osi_dlya_tura`) — сборка с осями под сторожем `osi_storozh`
Код выхода: 0 — собрано (отчёт JSON-строкой в stdout: что пересобрано, что осталось прежним), 2 — отказ (причина JSON-строкой).
"""
from __future__ import annotations

import json
import math
import re
import sys

import trial_bundle as TB
import wall_art as WA

OUTCOME_KEYS = ('furniture_state', 'furniture_outcome', 'furniture_code', 'furniture_text', 'furniture_text_en')
GEO_KEEP = ('w', 'd', 'openings', 'radiators')        # коробка под мебелью: предметы стоят в её координатах
NO_SOURCE = 'reissue_no_source'
MEBEL_TURA_SRC = ('нейросеть', 'декор кодом')        # `dims_src` предметов тура с мебелью по ответу нейросети (`opus_mebel_tur.sdelat`)


def room_keys(bundle: dict) -> dict:
    """id комнаты страницы → (панель, id комнаты плана) по `trial.panels`. Старая версия без `src_id` — ключ по id страницы."""
    out = {}
    for p in (bundle.get('trial') or {}).get('panels') or []:
        for r in p.get('rooms') or []:
            out[r['id']] = (p.get('id'), r['src_id']) if r.get('src_id') is not None else ('#', r['id'])
    return out


def _sleep_w(item: dict, sku: dict) -> None:
    """Ширина спального места — в имени прежней версии («Кровать 180 см…»), если в `sku` её нет (сборки до `sleep_w`)."""
    if isinstance(sku.get('sleep_w'), (int, float)):
        return
    ru, _ = TB.neutral_names(TB._base_role(item.get('role') or ''))
    m = re.match(re.escape(ru) + r' (\d{2,3}) см\b', str(sku.get('name') or ''))
    if m:
        sku['sleep_w'] = int(m.group(1))


def _na_prode(img: str) -> bool:
    import opus_dekor as OD
    return OD.na_prode(img)


def _carry_variant(v: dict, old_rid: str, rid: str) -> dict:
    """Вариант прежней версии → в комнату `rid`: предметы через общий разрешённый список, id — с новым id комнаты."""
    vid = str(v.get('id') or '')
    for pre in (f'trial-{old_rid}', f'{old_rid}-'):
        if vid.startswith(pre):
            vid = (f'trial-{rid}' if pre.startswith('trial-') else f'{rid}-') + vid[len(pre):]
            break
    items = []
    for it in v.get('items') or []:
        it = TB.public_item(it)
        if isinstance(it.get('sku'), dict):
            it['sku'] = dict(it['sku'])
            _sleep_w(it, it['sku'])
        items.append(it)
    return {**v, 'id': vid, 'room_id': rid, 'items': items}


def osi_vkleit(result: dict, osi: dict, old: dict, cfg: dict | None = None) -> tuple[dict, dict]:
    """ДОКЛЕЙКА ОСЕЙ СТЕН (ответ советника 137, `R-TRY-DOKLEIT-OSI`): копия результата + `wallAxes` панелей из `osi` (их считает
    `floorplan/reissue.py:osi_dlya_tura` по сохранённому `plan-clean` задания). Больше в результате не меняется ничего. Комнате, у которой контур
    не сошёлся с планом осей (`osi.panels[*].net`), и косой комнате, где уже стоит мебель (предметы — в координатах прежней коробки), — пометка
    `trial_room.OSI_NET` (только в копии): такая остаётся по осям. → (копия, журнал {'paneli', 'net', 'kosyh'})."""
    res = json.loads(json.dumps(result))
    cfg = cfg or TB.TR.rules()
    old_keys = room_keys(old)
    furnished = {old_keys[v['room_id']] for v in old.get('variants') or [] if v.get('items') and v.get('room_id') in old_keys}
    zh: dict = {'paneli': [], 'net': {}, 'kosyh': 0, 'kosye': []}
    for p in res['panels']:
        o = (osi.get('panels') or {}).get(p['id'])
        if not o or not o.get('wallAxes') or p.get('wallAxes'):
            continue
        p['wallAxes'] = o['wallAxes']
        zh['paneli'].append(p['id'])
        for r in p['rooms']:
            why = (o.get('net') or {}).get(r['id'])
            try:
                skew = bool(TB.TR.ortho_frame(r['contour'], cfg).get('true'))
            except TB.TR.Refusal:
                skew = False
            if why is None and skew and (p['id'], r['id']) in furnished:
                why = 'в косой комнате стоит мебель — кадр по осям (предметы стоят в прежней коробке)'
            if why:
                r[TB.TR.OSI_NET] = why
                zh['net'][f"{p['id']}/{r['id']}"] = why
            elif skew:
                zh['kosyh'] += 1
                zh['kosye'].append((p['id'], r['id']))
    return res, zh


def _diff(a, b, path: str = '', out: list | None = None, limit: int = 8) -> list:
    """Пути, где `a` и `b` различаются (до `limit` штук)."""
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k not in a or k not in b:
                out.append(f'{path}.{k}' + (' (новый)' if k not in a else ' (пропал)'))
            else:
                _diff(a[k], b[k], f'{path}.{k}', out, limit)
            if len(out) >= limit:
                break
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            _diff(x, y, f'{path}[{i}]', out, limit)
            if len(out) >= limit:
                break
    elif a != b:
        out.append(path or '.')
    return out


def osi_storozh(base: dict, new: dict, res0: dict, res1: dict) -> tuple[list, list]:
    """Сторож доклейки (ответ 137 п. 1, директор 01.12): результат после вклейки без `wallAxes` и пометок — тот же, что был; данные страницы «с осями»
    против «без осей» (тот же код, тот же проход) различаются ТОЛЬКО кадром комнат с `poly` (косых, получивших тело стен: `rooms_geo`, размер у их
    вариантов, копия гостиной `room` и полоса «по размеру» её мест). Кадр прямой комнаты (без `poly`) — побайтно прежний, при любом `inner_floor`.
    → (комнаты с новым кадром, нарушения: пусто — можно публиковать)."""
    bad = []
    r1 = json.loads(json.dumps(res1))
    had = {q['id'] for q in res0['panels'] if q.get('wallAxes')}
    for p in r1['panels']:
        if p['id'] not in had:
            p.pop('wallAxes', None)
        for r in p['rooms']:
            r.pop(TB.TR.OSI_NET, None)
    if json.dumps(r1, sort_keys=True) != json.dumps(res0, sort_keys=True):
        bad.append('результат после вклейки отличается не только осями стен: ' + ', '.join(_diff(res0, r1, limit=3)))
    ga, gb = base.get('rooms_geo') or {}, new.get('rooms_geo') or {}
    changed = sorted(rid for rid in set(ga) | set(gb) if ga.get(rid) != gb.get(rid))
    ok = []
    for rid in changed:
        g = gb.get(rid) or {}
        if rid in ga and g.get('poly') and g.get('wall_mode'):
            ok.append(rid)
        else:
            bad.append(f'{rid}: кадр комнаты без poly (прямой) изменился — ' + ', '.join(_diff(ga.get(rid), gb.get(rid), limit=3)))

    def cut(x: dict) -> dict:
        y = json.loads(json.dumps(x))
        y['rooms_geo'] = {k: v for k, v in (y.get('rooms_geo') or {}).items() if k not in ok}
        for v in y.get('variants') or []:
            if v.get('room_id') in ok:
                v.pop('room_size', None)
        if TB.LIVING in ok:
            y.pop('room', None)
            y['rules'] = {k: v for k, v in (y.get('rules') or {}).items() if k != 'slot_band_cm'}
        return y
    rest = _diff(cut(base), cut(new))
    if rest:
        bad.append('данные страницы отличаются вне кадра косых комнат: ' + ', '.join(rest))
    return ok, bad


def disowned(new: dict, e: dict, o: dict | None) -> bool:
    """Прежняя «гостиная» без подписи (вид `other`), которую текущий сборщик не угадывает (`no_living`, T-20261110-12): её предметы не переносим
    и потерей мебели не считаем."""
    return bool(o) and e['kind'] == 'other' and o.get('kind') == 'other' and 'no_living' in (new['trial'].get('flags') or [])


def storony_mebeli(new: dict, res: dict, carried: dict) -> dict | None:
    """ТУР С МЕБЕЛЬЮ ПО ОТВЕТУ НЕЙРОСЕТИ (T-20261220-krovat-podushki): мебель переносится из прежней версии, поэтому правило стороны сборщика
    (`storona_po_tipu`: кровать изголовьем к стене) применяем к перенесённым предметам здесь же, а значки 2D-плана (`trial.panels[].furniture`,
    с кашпо и коврами) делаем из этих же предметов — 2D и 3D показывают одну сторону. Значок из предмета ЗАМЕНЯЕТ значок ответа того же
    вида рядом; значки без предмета (зеркало, растение, стенка без модели) остаются как были — вид плана страницы не беднеет. До этого в `new` лежат коробки ответа (`korobki`):
    по ним берётся пятно предмета. Меняет `carried` и `new['trial']['panels']` на месте. → отчёт или None (тур не такого рода)."""
    if not any(it.get('dims_src') in MEBEL_TURA_SRC for vs in carried.values() for v in vs for it in v['items']):
        return None
    import opus_mebel_tur as O      # первым: кладёт tools/floorplan в sys.path, где лежит korobki
    import korobki as K
    tcfg, kcfg, tr_cfg = O.rules().get('storona_po_tipu') or {}, K.rules(), TB.TR.rules()
    plan_rooms = {(p['id'], r['id']): (p, r) for p in res['panels'] for r in p['rooms']}
    itog: dict = {'povernuto': 0, 'os': 0, 'kovry': 0, 'prizhato': 0, 'narusheniya': [], 'mimo_korobki': []}
    for panel in new['trial']['panels']:
        otvet = panel.get('furniture') or []
        ostatok = list(otvet)                              # значки ответа, ещё не заменённые предметом
        znachki: list = []
        for q in panel['rooms']:
            rid = q['id']
            vs = carried.get(rid)
            if not vs:
                continue
            p, room = plan_rooms[(panel['id'], q['src_id'])]
            geo = O.room_geo(p, room, tr_cfg)
            sdvig = geo.pop('_shift')
            box = new['rooms_geo'].get(rid) or {}
            if abs(box.get('w', 0) - geo['w']) > 2 or abs(box.get('d', 0) - geo['d']) > 2:
                itog['mimo_korobki'].append(rid)           # коробка прежней версии не сходится с планом — координатам не верим, комнату не трогаем
                continue
            P = O.Polygon(room['contour']).buffer(0)
            if P.geom_type == 'MultiPolygon':
                P = max(P.geoms, key=lambda g: g.area)
            for n, v in enumerate(vs):
                v['items'], r = O.perenesennaya_komnata(v['items'], geo, sdvig, P, tcfg, otvet)
                if n:
                    continue
                itog['povernuto'] += len(r['povernuto'])
                itog['os'] += r['os']
                itog['kovry'] += r['kovry']
                itog['prizhato'] += sum(1 for z in r['prizhato'] if z['cm'] or z['os'])
                for z in r['prizhato']:
                    chto = f'не придвинута — {z["pochemu_net"]}' if z['pochemu_net'] else f'придвинута изголовьем на {z["cm"]} см' + (', ось по тумбам' if z['os'] else '')
                    print(f'reissue_mebel: кровать в комнате {rid}: {chto}', flush=True)
                itog['narusheniya'] += [{'room': rid, **x} for x in r['narusheniya']]
                for x in r['povernuto']:
                    print(f'reissue_mebel: «{x["role"]}» в комнате {rid}: rot={x["bylo"]:g} → {x["stalo"]:g} ({x["pochemu"]})', flush=True)
                for x in r['narusheniya']:
                    print(f'reissue_mebel: ПРОВЕРКА кровати в комнате {rid}: {x["chto"]}, {x["cm"]} см', flush=True)
                for it in v['items']:
                    tip = TB._base_role(it.get('role') or '')
                    if tip == O.ODK.MIRROR_ROLE:            # настенная плоскость — на плане её нет (как у сборки)
                        continue
                    info = {'type': tip, 'h': it['h'], 'ru': (kcfg.get('korotko') or {}).get(tip, tip), 'en': (kcfg.get('en') or {}).get(tip, 'item'),
                            'flat': tip in (kcfg.get('ploskie') or [])}
                    z = O.znachok(it, sdvig, info)
                    ryadom = [a for a in ostatok if a['type'] == tip and P.distance(O.Point(a['c'])) <= 20]   # по комнате: придвинутая кровать уезжает дальше метра
                    if ryadom:
                        ostatok.remove(min(ryadom, key=lambda a: math.dist(a['c'], z['c'])))
                    znachki.append(z)
        if znachki:
            panel['furniture'] = znachki + ostatok
        else:
            panel.pop('furniture', None)
    return itog


def mebel_ne_podbirali(old: dict) -> bool:
    """Версия пути Этажей, где мебель ещё не подбирали («стены» до «Подтвердить планировку»): предметов нет, ни одна комната не обставлена
    и не получила отказ подбора. `reissue_no_source` — не отказ подбора: так прежние перевыпуски метили такую комнату (T-20261220: 9 комнат
    в 7 турах показывали «подбор не удался», хотя его не было)."""
    if 'etazhi_reader' not in ((old.get('trial') or {}).get('flags') or []):
        return False
    if any(v.get('items') for v in old.get('variants') or []):
        return False
    return all(r.get('furniture_state') != 'ready' and (r.get('furniture_state') != 'refused' or r.get('furniture_code') == NO_SOURCE)
               for r in old.get('apartment_rooms') or [])


def reissue(job_id: str, result: dict, old: dict, ctx: dict | None = None, osi_keys: set | None = None) -> tuple[dict, dict]:
    """→ (новые данные страницы, отчёт). Отказ сборщика (план не собрать текущим кодом) — `BundleRefused` наверх: тур остаётся прежним.
    `osi_keys` — (панель, комната) с доклеенными осями стен (`osi_vkleit`): перенесённая ПУСТАЯ комната, у которой кадр сменился на внутренние грани,
    берёт коробку нового кадра (прежняя — в осях), размер её вариантов — тоже."""
    if (old.get('trial') or {}).get('job_id') != job_id:
        raise TB.BundleRefused('wrong_job', 'прежняя версия другого задания')
    ctx = ctx or TB.default_ctx()
    old_keys = room_keys(old)
    old_rooms = {r['id']: r for r in old.get('apartment_rooms') or []}
    by_key = {old_keys[rid]: rid for rid in old_rooms if rid in old_keys}
    # «размеры примерные» (агент снял проверку) — флагом в копии результата, как делает «Обустроить»: сборщик считает фото и отметку сам
    res = json.loads(json.dumps(result))
    consent = {old_keys[rid] for rid, r in old_rooms.items() if r.get('approx_consent') and rid in old_keys}
    for p in res['panels']:
        for r in p['rooms']:
            if (p['id'], r['id']) in consent and TB.APPROX_CONSENT not in (r.get('flags') or []):
                r['flags'] = list(r.get('flags') or []) + [TB.APPROX_CONSENT]
    new = TB.build(job_id, res, None, ctx=ctx)
    new_keys = room_keys(new)
    plan_room = {(p['id'], r['id']): r for p in res['panels'] for r in p['rooms']}
    panel_of = {p['id']: p for p in res['panels']}
    old_vars: dict = {}
    for v in old.get('variants') or []:
        old_vars.setdefault(v.get('room_id'), []).append(v)
    carried, report = {}, {'kept_furniture': [], 'kept_outcome': [], 'no_source': [], 'renamed_rooms': {}, 'rebuilt': [
        'план и стены', 'подписи и порядок комнат', 'комнаты без мебели', 'правила страницы и опрос', 'имена товаров и ленты замен']}
    ulica = {e['id'] for e in new['apartment_rooms'] if TB.korobki().ulichnaya(e)} if TB.korobki().bez_mebeli_na_ulice() else set()   # TG 3704
    for e in new['apartment_rooms']:
        rid = e['id']
        oid = by_key.get(new_keys.get(rid))
        o = old_rooms.get(oid) if oid else None
        if rid in ulica:
            continue                                 # балкон и лоджия — без мебели (TG 3704): из прежней версии туда ничего не переносим
        # цель — по виду или по «подбирается» текущего сборщика (гостиная с подписью у комнаты вида `other`); НЕ по прежнему исходу:
        # гостиную без подписи сборщик больше не угадывает (T-20261110-12), и прежний отказ угаданной «гостиной» (FYyX…: ванная без
        # подписи, «гостиная мала») иначе воскресал бы на безымянной комнате
        # и по ПРЕДМЕТАМ прежней версии, не по виду комнаты (T-20261218-reissue-mebel: фон-мебель кухни/прихожей/детской стояла у комнат
        # вида вне TARGET_KINDS — перевыпуск собирал их заново «не обставляем» и затирал мебель на 97 листах сотни)
        had_items = any(v.get('items') for v in old_vars.get(oid, [])) if oid else False
        if had_items and disowned(new, e, o):
            had_items = False
            report.setdefault('disowned', []).append(rid)
        target = (e['kind'] in TB.TARGET_KINDS or (o or {}).get('kind') in TB.TARGET_KINDS or e['furniture_state'] == 'pending' or had_items)
        if not target:
            continue
        if o is None or o.get('furniture_state') not in TB.ROOM_STATES or o['furniture_state'] == 'pending':
            if e['furniture_state'] == 'pending':        # подбора для неё не было, а новый не делаем — отказ с текстом, не крутилка
                e.update(TB._outcome('refused', NO_SOURCE))
                carried[rid] = [TB._empty_variant(rid, new['rooms_geo'][rid], 'failed', {'code': NO_SOURCE})] if rid in new['rooms_geo'] else []
                report['no_source'].append(rid)
            continue
        if oid != rid:
            report['renamed_rooms'][oid] = rid
        e.update({k: o.get(k) for k in OUTCOME_KEYS})
        e['kind'] = o.get('kind') or e['kind']
        if o.get('approx_consent'):
            e['approx_consent'] = True
        else:
            e.pop('approx_consent', None)
        vs = [_carry_variant(v, oid, rid) for v in old_vars.get(oid, [])]
        carried[rid] = vs
        og, ng = (old.get('rooms_geo') or {}).get(oid), new['rooms_geo'].get(rid)
        furnished = any(v['items'] for v in vs)
        novyj_kadr = bool(osi_keys) and new_keys.get(rid) in osi_keys and not furnished and bool((ng or {}).get('wall_mode'))
        if novyj_kadr:
            # доклейка осей (ответ 137): кадр пустой комнаты — по внутренним граням, прежняя коробка была в осях — берём новую целиком
            for v in vs:
                if 'room_size' in v:
                    v['room_size'] = {'w': ng['w'], 'd': ng['d']}
            report.setdefault('osi_novyj_kadr', []).append(rid)
        # коробка — прежняя у ЛЮБОЙ перенесённой комнаты (обставленной и пустой «ждёт проверки»/отказ): её считала стадия подбора, текущий
        # сборщик без стадии считает проёмы иначе (прод 10.11: петля двери пустой спальни FYyX… переворачивалась); подписи — текущим кодом
        if og and vs and not novyj_kadr:
            geo = {**{k: v for k, v in og.items() if k not in ('annexes',) + TB.POLY_KEYS},
                   **{k: v for k, v in (ng or {}).items() if k not in GEO_KEEP + ('annexes',) + TB.POLY_KEYS}}
            # пристройки 3D (T-20261111-08) — по ПРЕЖНЕЙ коробке: посчитанные сборщиком для новой коробки к ней не подходят
            key = new_keys.get(rid)
            if key in plan_room:
                cfg = TB.TR.rules()
                # и балкон за стеной (T-20261111-20/2), стыки без перемычки и кусок прохода за порталом (T-20261112-41)
                geo['openings'], ax = TB.shell_of(panel_of[key[0]], plan_room[key], geo, cfg)
                ax = TB.with_poly(panel_of[key[0]], plan_room[key], geo, cfg, ax)      # косые стены (А2)
                if ax:
                    geo['annexes'] = ax
            new['rooms_geo'][rid] = geo
        (report['kept_furniture'] if furnished else report['kept_outcome']).append(rid)
        r = plan_room.get(new_keys.get(rid))
        if r is not None:
            consented = TB.APPROX_CONSENT in (r.get('flags') or [])
            e['photo_ok'] = TB.photo_ok(res, r, e['kind'], e['furniture_state'], consented)
    storony = storony_mebeli(new, res, carried)          # сторона мебели и значки 2D — одним правилом со сборкой
    if storony is not None:
        report['storony'] = storony
    # мебель не подбирали — комната не «отказ», а ждёт «Подтвердить планировку» (и та, что прежний перевыпуск уже пометил отказом). Меняем
    # только исход и пустой вариант: вторая сборка «только стены» перенумеровала бы комнаты у туров, где чинить нечего (T-20261220)
    zhdut = [e for e in new['apartment_rooms'] if e.get('furniture_code') == NO_SOURCE] if mebel_ne_podbirali(old) else []
    for e in zhdut:
        rid = e['id']
        e.update(TB._outcome('awaiting_confirm'))
        if carried.get(rid):
            carried[rid] = [TB._empty_variant(rid, new['rooms_geo'][rid], 'awaiting_confirm')]
        for key in ('no_source', 'kept_outcome'):
            if rid in report[key]:
                report[key].remove(rid)
        report.setdefault('zhdet_podtverzhdeniya', []).append(rid)
    # порядок вариантов — как у сборщика (по комнатам), прежние варианты комнаты — в прежнем порядке
    order, variants = [], []
    for v in new['variants']:
        if v['room_id'] not in order:
            order.append(v['room_id'])
    order += [e['id'] for e in new['apartment_rooms'] if e['id'] in carried and e['id'] not in order]
    for rid in order:
        variants += carried[rid] if rid in carried else [v for v in new['variants'] if v['room_id'] == rid]
    ids = [v['id'] for v in variants]
    if len(ids) != len(set(ids)):
        raise TB.BundleRefused('parts_mismatch', 'id вариантов повторяются после переноса')
    lost = sorted({v['room_id'] for v in variants} - set(new['rooms_geo']))
    if lost:
        raise TB.BundleRefused('parts_mismatch', f'вариант без коробки комнаты: {lost}')
    # ЗАЩИТА (T-20261218-reissue-mebel): версия, где комнат с мебелью меньше, чем в прежней, не публикуется — отказ с причиной.
    # Комната, которой больше нет в плане, не в счёт (её мебель уходить может); остальные — сколько было, столько и должно остаться
    still_there = set(new_keys.values())
    was = sorted(oid for oid, vs in old_vars.items() if oid in old_keys and old_keys[oid] in still_there and any(v.get('items') for v in vs)
                 and not any(oid == by_key.get(new_keys.get(d)) for d in report.get('disowned', [])))
    now = {v['room_id'] for v in variants if v.get('items')}
    report['mebel_do'], report['mebel_posle'] = len(was), len(now)
    new_by_key = {k: rid for rid, k in new_keys.items()}
    was = [oid for oid in was if new_by_key[old_keys[oid]] not in ulica]          # снятое с балкона — не потеря
    report['mebel_do'] = len(was)
    lost_furn = [oid for oid in was if new_by_key[old_keys[oid]] not in now]
    if lost_furn:
        raise TB.BundleRefused('furniture_lost', f'комнат с мебелью было {len(was)}, стало {len(now)}; пропала мебель у: {", ".join(lost_furn[:8])}')
    with_variant = {v['room_id'] for v in variants}
    for e in new['apartment_rooms']:
        e['contentState'] = 'ready' if e['id'] in with_variant else 'soon'
    demo = ctx['demo_feeds']() if ctx.get('demo_feeds') else None
    # товар у перенесённого предмета без товара (тур собран до T-25) — из витрины, как у сборщика (T-40); до имён
    # только ПЕРЕНЕСЁННЫЕ варианты (T-20261112-96/3): свежие варианты сборщик уже обогатил своим правилом — поставленный товар не
    # подменяется (`goods_from_feeds`: `_sid`); его ключ снят к этому месту (`scene_fields`), и второй проход принял бы кровать каталога
    # без плитки фото за старый предмет и поставил бы витринную
    report['goods_from_feeds'] = TB.goods_from_feeds([v for rid in carried for v in carried[rid]], demo, TB._Goods(ctx.get('goods')),
                                                     new['rooms_geo'])
    # подмена товара опоры (диван, кровать, комод — другой размер) делает прежнюю пару картин лишней для новой опоры: пересчёт по условию подбора (z47-068)
    ref = {v.get('id'): gone for rid in carried for v in carried[rid]
           for gone in [WA.refit(v, WA.ceiling_of(new, v, None), room_wd=WA.room_wd_of(new, v))] if gone}
    if ref:
        report['kartiny_refit'] = ref
    # плитка товара, появившаяся после сборки тура: перенос варианта её не подтягивал (картина без фото рисуется серым), z47-068 ❓14
    report['carried_tiles'] = TB.carried_tiles(variants, ctx.get('catalog_tiles') or TB.catalog_tiles, TB._Goods(ctx.get('goods')),
                                               ctx.get('na_prode') or _na_prode, ctx.get('msid_tiles') or TB.msid_tiles_file() or None)
    TB.name_items(variants)
    # семья цветов у перенесённых предметов (тур собран до T-96) — тем же `sku_scene.family`, что у сборки (T-20261112-53);
    # переключатель — тот же, что у живых полей сцены сборки (`scene_live`)
    if ctx.get('scene_live'):
        report['carried_fams'] = TB.carried_fams(variants, demo, ctx.get('fam_rep'))
        # разворот фронта у перенесённых предметов — по живому orient.json, той же `scene_live` (Z95 п.8): иначе решение о переде,
        # опубликованное после сборки тура, до перевыпущенного тура не доходит (мебель переносится со старым `yaw`)
        report['carried_yaw'] = TB.carried_yaw([v for rid in carried for v in carried[rid]], ctx['scene_live'])
    # публичный ключ товара `pid` у перенесённых предметов (тур собран до T-20261118-03/9; без него заказ фото не назовёт ковёр/картину) —
    # ТОЛЬКО по флагу `--carry-pids-by-img` (решение директора: по умолчанию догадок по картинке/названию нет): `TB.carried_pids`
    if ctx.get('carry_pids_by_img'):
        report['carried_pids'] = TB.carried_pids(variants, demo, (ctx.get('catalog_tiles') or TB.catalog_tiles)())
    # ленты — как у сборщика: /demo под слот комнаты (T-37), `feeds_short` — в отчёт перевыпуска; места перенесённых предметов —
    # свободное место в коробке комнаты, полоса «по размеру» страницы — от места (T-40)
    bands: dict = {}
    feeds, report['feeds_short'] = TB.feeds_for(variants, demo, geo=new['rooms_geo'], bands=bands)
    # одна карточка на pid во всех вхождениях (T-20261119-07/5 п.2): переименование товара магазином не расходится между предметом, лентой и декором
    report['names'] = TB.unify_cards(variants, feeds, TB._Goods(ctx.get('goods'), ctx.get('room_goods')), TB.known_sids(demo))
    rules = dict(new['rules'])
    if ctx.get('slot_band') and TB.LIVING in new['rooms_geo']:
        rules['slot_band_cm'] = ctx['slot_band'](new['rooms_geo'][TB.LIVING])
    rules['slot_band_cm'] = {**(rules.get('slot_band_cm') or {}), **bands}
    trial = dict(new['trial'])
    if (old.get('trial') or {}).get('mebel_znachki'):    # пометка «значки мебели тура» терялась при перевыпуске (сборщик «стены» её не пишет)
        trial['mebel_znachki'] = True
    trial['furniture'] = 'awaiting_confirm' if zhdut else (old.get('trial') or {}).get('furniture') or trial['furniture']
    # сводка по комнатам — ПОСЛЕ переноса исходов (сборщик считал её до него: 551 из 626 туров прохода 20.12 расходились с комнатами)
    trial['furniture_outcome'] = TB.furniture_summary(new['apartment_rooms'])
    trial['flags'] = sorted(set(trial.get('flags') or []) | set((old.get('trial') or {}).get('flags') or []))
    trial['complete'] = all(r['furniture_state'] != 'pending' for r in new['apartment_rooms'])
    trial['refused_rooms'] = [x for x in trial.get('refused_rooms') or [] if x.get('room_id') not in report['kept_furniture']]
    # товары прежней версии (T-20261110-25) переносятся с предметами — пометка «с товарами» и курс английской цены — по ним
    trial.pop('goods', None)
    trial.pop('money_en', None)
    trial.update(TB.goods_meta(variants, ctx['money_en'] if 'money_en' in ctx else TB.uk_money()))
    out = {**new, 'variants': variants, 'feeds': feeds, 'sofa_feed': feeds.get('диван', []), 'rules': rules, 'trial': trial,
           'rooms_enabled': sorted(with_variant), 'room': new['rooms_geo'].get(TB.LIVING) or next(iter(new['rooms_geo'].values()))}
    TB.assert_public(out, [], goods=True)
    report['kept'] = 'выбор мебели, исходы комнат и коробка комнат с мебелью — из прежней версии (подбор не повторяли)'
    return out, report


def s_osyami(job_id: str, result: dict, old: dict, ctx: dict, osi: dict, base: dict, base_rep: dict) -> tuple[dict, dict]:
    """Перевыпуск с доклеенными осями стен: та же сборка второй раз по копии результата с `wallAxes` (`osi_vkleit`), сторож `osi_storozh` против сборки
    без осей. Сторож не чист — отказ `osi_guard` (тур на прежней версии, причина в строке). Осей нет / ни одной панели не вклеено — сборка без осей как есть.
    В отчёт — `osi`: панели, отказы комнат, косых с осями, комнаты с новым кадром."""
    res1, zh = osi_vkleit(result, osi, old)
    # косые с осями, которые тур ПОКАЗЫВАЕТ (есть в `rooms_geo`): только от них ждём новый кадр (тревога прохода); служебная «Комната 1» без мебели — нет
    on_page = {k for rid, k in room_keys(base).items() if rid in (base.get('rooms_geo') or {})}
    info = {'paneli': zh['paneli'], 'net': zh['net'], 'kosyh': zh['kosyh'], 'kosyh_v_ture': sum(1 for k in zh['kosye'] if k in on_page),
            'novyj_kadr': [], 'iz': osi.get('iz')}
    if not zh['paneli']:
        return base, {**base_rep, 'osi': info}
    keys = {(p['id'], r['id']) for p in res1['panels'] if p['id'] in zh['paneli'] for r in p['rooms'] if not r.get(TB.TR.OSI_NET)}
    data, rep = reissue(job_id, res1, json.loads(json.dumps(old)), ctx, osi_keys=keys)
    ok, bad = osi_storozh(base, data, result, res1)
    if bad:
        raise TB.BundleRefused('osi_guard', '; '.join(bad)[:600])
    info['novyj_kadr'] = ok
    return data, {**rep, 'osi': info}


def main() -> int:
    args = sys.argv[1:]
    out = TB._arg(args, '--out')
    osi_path = TB._arg(args, '--osi')
    by_img = '--carry-pids-by-img' in args
    if by_img:
        args.remove('--carry-pids-by-img')
    if len(args) != 3 or not out:
        print(__doc__)
        return 0
    job_id, result_path, old_path = args
    result = json.load(open(result_path, encoding='utf-8'))
    old = json.load(open(old_path, encoding='utf-8'))
    try:
        ctx = TB.default_ctx()
        ctx['carry_pids_by_img'] = by_img
        data, report = reissue(job_id, result, old, ctx)
        if osi_path:
            data, report = s_osyami(job_id, result, old, ctx, json.load(open(osi_path, encoding='utf-8')), data, report)
    except TB.BundleRefused as e:
        print(json.dumps({'refusal': e.code, 'detail': e.detail}, ensure_ascii=False))
        return 2
    import build_stamp as BS                        # метка правил сборщика — проверка «демо = туры» (T-20261112-92)
    data['build'] = BS.stamp()
    TB.write_atomic(out, data)
    # ракурсы — в данные (T-20261110-32): перевыпуск доносит их и до старых туров, страница которых закреплена (`lib/trial/tour.ts`);
    # пары прежней версии с теми же входами (правила CAMFIT, комната, мебель варианта) переносятся без подбора (T-20261112-92)
    print(TB.add_cams(out, [], old=old), flush=True)                  # до итоговой строки: `floorplan/reissue.py` читает последнюю
    print(TB.rt_watch(out), flush=True)
    print(json.dumps({'ok': True, **report}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
