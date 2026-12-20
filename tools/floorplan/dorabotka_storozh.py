#!/usr/bin/env python3
"""Z44 К2 — мебель и 3D ВНЕ ЗОНЫ доработки: перенос из прежней версии и сторож байтов (план v3 § 4в, разбивка К2).

«Вне рамок строго без изменений» для 3D-тура: комнаты вне зоны доработки копируются из прежней версии страницы ЦЕЛИКОМ (товары, предметы, ракурсы,
запись комнаты, их значки на плане) и в сборке мебели заново не подбираются (`opus_mebel_tur.py --old … --vne …`). Почему не «доказывать одинаковость»:
подбор держит общую «память» `zanyato` по порядку комнат, каталог читается из живой базы (цены, наличие), `opus_dveri` двигает мебель у дверей, `assign`
раскладывает предметы по комнатам по геометрии — пересборка вне зоны даёт другое при любом из них.

  perenesti(staraya, novaya, komnaty_vne) → отчёт     версия `novaya` меняется на месте: комнаты вне зоны = байты `staraya`
  proverit(staraya, novaya, komnaty_vne)  → [нарушения]   пусто = байты комнат вне зоны равны

`komnaty_vne` — список/множество id комнат (одни и те же в обеих версиях) или словарь {id в новой: id в прежней} (комната сменила номер, пока в зону
попали соседи; тогда у перенесённой копии меняются только `room_id`/`id` варианта и `id` записи). Единица сравнения комнаты — четыре части: варианты
(`variants` с этим `room_id`: предметы, товары, ракурсы), `rooms_geo[id]`, запись `apartment_rooms` (без `ordinal` — порядок зависит от соседей) и
значки комнаты на плане (`trial.panels[].furniture`: общий список панели режется по числу предметов вариантов в порядке комнат панели).
Не перенесено, потому что принадлежит версии целиком, а не комнате: `trial.furniture_outcome` и признак товаров `trial.goods` (пересчитываются по
итоговым комнатам), `rooms_enabled`/`room` (так же), штамп сборки `build`, общие поля тура. Ничего платного и сетевого здесь нет."""
from __future__ import annotations

import copy
import hashlib
import json

CHASTI = ('variant', 'rooms_geo', 'zapis', 'plan2d')


class OtkazPerenosa(Exception):
    """Перенести нельзя (комнаты нет в прежней версии, значки плана не разобрать): версия не публикуется, причина — человеку/директору."""

    def __init__(self, prichina: str):
        super().__init__(prichina)
        self.prichina = prichina


def karta(komnaty_vne) -> dict:
    """{id в новой версии: id в прежней}. Список/множество/кортеж/строка «a,b» — одни и те же id; словарь — как есть."""
    if not komnaty_vne:
        return {}
    if isinstance(komnaty_vne, dict):
        return {str(k): str(v) for k, v in komnaty_vne.items()}
    if isinstance(komnaty_vne, str):
        komnaty_vne = [x for x in komnaty_vne.split(',') if x]
    return {str(x): str(x) for x in komnaty_vne}


def kanon(x) -> str:
    """Канонический текст JSON: ключи по порядку, без пробелов, кириллица как есть — по нему сравниваются байты."""
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def khesh(x) -> str:
    return hashlib.sha256(kanon(x).encode('utf-8')).hexdigest()[:16]


def _baza_roli(role: str) -> str:
    """«кровать 2» → «кровать» (вторая такая же в комнате получает номер)."""
    parts = str(role or '').rsplit(' ', 1)
    return parts[0] if len(parts) == 2 and parts[1].isdigit() else str(role or '')


def znachki_po_komnatam(data: dict) -> dict:
    """Значки мебели на плане (`trial.panels[].furniture`) по комнатам: список панели — предметы комнат подряд в порядке `panel.rooms` (так его пишет
    `opus_mebel_tur.sdelat`), поэтому режется по числу предметов вариантов. Сверка: вид и размер каждого значка = предмет варианта, число сходится;
    иначе `OtkazPerenosa` (не гадаем, какой значок чей)."""
    var: dict = {}
    for v in data.get('variants') or []:
        var.setdefault(v.get('room_id'), []).extend(v.get('items') or [])
    out: dict = {}
    for p in (data.get('trial') or {}).get('panels') or []:
        fur = p.get('furniture') or []
        pos = 0
        for r in p.get('rooms') or []:
            items = var.get(r.get('id')) or []
            chunk = fur[pos:pos + len(items)]
            if len(chunk) != len(items):
                raise OtkazPerenosa(f'значки плана панели {p.get("id")}: короче, чем предметы комнат ({len(fur)} < {pos + len(items)})')
            for z, it in zip(chunk, items):
                if z.get('type') != _baza_roli(it.get('role')) or round(float(z.get('w', -1)), 1) != round(float(it.get('w', -2)), 1) \
                        or round(float(z.get('d', -1)), 1) != round(float(it.get('d', -2)), 1):
                    raise OtkazPerenosa(f'значки плана панели {p.get("id")}: порядок не совпал с предметами комнаты {r.get("id")} («{z.get("type")}» ≠ «{it.get("role")}»)')
            out.setdefault(r.get('id'), []).extend(chunk)
            pos += len(items)
        if pos != len(fur):
            raise OtkazPerenosa(f'значки плана панели {p.get("id")}: {len(fur)} шт., по предметам комнат {pos}')
    return out


def _zapis(data: dict, rid: str) -> dict | None:
    return next((e for e in data.get('apartment_rooms') or [] if e.get('id') == rid), None)


def chasti_komnaty(data: dict, rid: str, znachki: dict | None = None) -> dict:
    """Четыре части комнаты (единица сравнения): → {'variant': [...], 'rooms_geo': …|None, 'zapis': …|None, 'plan2d': […]}."""
    znachki = znachki_po_komnatam(data) if znachki is None else znachki
    z = _zapis(data, rid)
    return {'variant': [v for v in data.get('variants') or [] if v.get('room_id') == rid],
            'rooms_geo': (data.get('rooms_geo') or {}).get(rid),
            'zapis': {k: v for k, v in z.items() if k != 'ordinal'} if z else None,
            'plan2d': znachki.get(rid, [])}


def _pereimenovat(ch: dict, staryj: str, novyj: str) -> dict:
    """Прежняя комната под новым id: меняются только сами id (`room_id`/`id` варианта, `id` записи); остальное — как было."""
    if staryj == novyj:
        return ch
    ch = copy.deepcopy(ch)
    for v in ch['variant']:
        v['room_id'] = novyj
        if v.get('id') == f'opus-{staryj}':
            v['id'] = f'opus-{novyj}'
    if ch['zapis']:
        ch['zapis']['id'] = novyj
    return ch


def _pervoe_otlichie(a, b, put: str = '$') -> str:
    """Путь первого расхождения двух JSON-значений — для сообщения о нарушении (по нему видно, что именно «поплыло»)."""
    if type(a) is not type(b):
        return put
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return f'{put}.{k}'
            r = _pervoe_otlichie(a[k], b[k], f'{put}.{k}')
            if r:
                return r
        return ''
    if isinstance(a, list):
        if len(a) != len(b):
            return f'{put}[len {len(a)}≠{len(b)}]'
        for i, (x, y) in enumerate(zip(a, b)):
            r = _pervoe_otlichie(x, y, f'{put}[{i}]')
            if r:
                return r
        return ''
    return '' if a == b else put


def proverit(staraya: dict, novaya: dict, komnaty_vne) -> list:
    """Сторож байтов: каждая комната вне зоны в `novaya` равна себе в `staraya` по всем четырём частям. → список нарушений
    {'komnata', 'chast', 'prichina', 'put', 'hesh_staryj', 'hesh_novyj'}; ПУСТО = байты равны. Не пустой — версию не публиковать."""
    bad: list = []
    kt = bez_ulichnyh(karta(komnaty_vne), novaya)
    try:
        zs = znachki_po_komnatam(staraya)
    except OtkazPerenosa as e:
        return [{'komnata': '*', 'chast': 'plan2d', 'prichina': f'прежняя версия: {e.prichina}', 'put': '', 'hesh_staryj': '', 'hesh_novyj': ''}]
    try:
        zn = znachki_po_komnatam(novaya)
    except OtkazPerenosa as e:
        return [{'komnata': '*', 'chast': 'plan2d', 'prichina': f'новая версия: {e.prichina}', 'put': '', 'hesh_staryj': '', 'hesh_novyj': ''}]
    for rn, rs in sorted(kt.items()):
        if _zapis(staraya, rs) is None:
            bad.append({'komnata': rn, 'chast': 'zapis', 'prichina': f'комнаты «{rs}» нет в прежней версии', 'put': '', 'hesh_staryj': '', 'hesh_novyj': ''})
            continue
        if _zapis(novaya, rn) is None:
            bad.append({'komnata': rn, 'chast': 'zapis', 'prichina': 'комнаты нет в новой версии', 'put': '', 'hesh_staryj': '', 'hesh_novyj': ''})
            continue
        a = _pereimenovat(chasti_komnaty(staraya, rs, zs), rs, rn)
        b = chasti_komnaty(novaya, rn, zn)
        for ch in CHASTI:
            if kanon(a[ch]) != kanon(b[ch]):
                bad.append({'komnata': rn, 'chast': ch, 'prichina': 'байты комнаты вне зоны изменились', 'put': _pervoe_otlichie(a[ch], b[ch]),
                            'hesh_staryj': khesh(a[ch]), 'hesh_novyj': khesh(b[ch])})
    return bad


def bez_ulichnyh(kt: dict, novaya: dict) -> dict:
    """Балкон и лоджия (владелец TG 3704) из прежней версии не переносятся и не сверяются: мебели там нет — комната как собрана заново."""
    import korobki as K
    if not K.bez_mebeli_na_ulice():
        return kt
    return {rn: rs for rn, rs in kt.items() if not K.ulichnaya(_zapis(novaya, rn) or {})}


def perenesti(staraya: dict, novaya: dict, komnaty_vne) -> dict:
    """Комнаты вне зоны в `novaya` (на месте) — байты `staraya`: варианты, `rooms_geo`, запись комнаты, значки на плане; итоги версии (`furniture_outcome`,
    `trial.goods`, `rooms_enabled`, `room`) пересчитываются по итоговым комнатам. Повторный вызов ничего не меняет. Нельзя (комнаты нет в прежней или
    в новой версии, значки плана не разобрать) — `OtkazPerenosa`, `novaya` при этом не тронута. → {'komnat', 'predmetov', 'komnaty': [...]}."""
    import trial_bundle as TB
    kt = bez_ulichnyh(karta(komnaty_vne), novaya)
    if not kt:
        return {'komnat': 0, 'predmetov': 0, 'komnaty': []}
    for rn, rs in kt.items():
        if _zapis(staraya, rs) is None:
            raise OtkazPerenosa(f'комнаты «{rs}» нет в прежней версии — переносить нечего')
        if _zapis(novaya, rn) is None:
            raise OtkazPerenosa(f'комнаты «{rn}» нет в новой версии — переносить некуда')
    zs, zn = znachki_po_komnatam(staraya), znachki_po_komnatam(novaya)
    vzyato = {rn: _pereimenovat(chasti_komnaty(staraya, rs, zs), rs, rn) for rn, rs in kt.items()}
    vzyato = copy.deepcopy(vzyato)                                   # копия: правка новой версии не должна задевать прежнюю
    # 1. варианты
    ostalos = [v for v in novaya.get('variants') or [] if v.get('room_id') not in kt]
    for rn in kt:
        ostalos += vzyato[rn]['variant']
    # 2. rooms_geo и записи комнат
    geo = novaya.setdefault('rooms_geo', {})
    for rn in kt:
        if vzyato[rn]['rooms_geo'] is None:
            geo.pop(rn, None)
        else:
            geo[rn] = vzyato[rn]['rooms_geo']
        e = _zapis(novaya, rn)
        orden = e.get('ordinal')
        e.clear()
        e.update(vzyato[rn]['zapis'])
        if orden is not None:
            e['ordinal'] = orden
    pos = {e.get('id'): e.get('ordinal', 0) for e in novaya.get('apartment_rooms') or []}
    ostalos.sort(key=lambda v: pos.get(v.get('room_id'), 0))        # как в сборке мебели: по порядку комнат квартиры
    novaya['variants'] = ostalos
    # 3. значки на плане
    for p in (novaya.get('trial') or {}).get('panels') or []:
        fur: list = []
        for r in p.get('rooms') or []:
            rid = r.get('id')
            fur += copy.deepcopy(vzyato[rid]['plan2d']) if rid in kt else zn.get(rid, [])
        if fur:
            p['furniture'] = fur
        else:
            p.pop('furniture', None)
    # 4. итоги версии
    novaya['rooms_enabled'] = sorted({v['room_id'] for v in novaya['variants']})   # коробка без вида (пустая комната) — не «готовая»
    if geo.get(TB.LIVING) is not None:
        novaya['room'] = geo[TB.LIVING]
    elif novaya['variants']:
        novaya['room'] = geo.get(novaya['variants'][0]['room_id'], novaya.get('room'))
    trial = novaya.setdefault('trial', {})
    trial['furniture_outcome'] = TB.furniture_summary(novaya.get('apartment_rooms') or [])
    meta = TB.goods_meta(novaya['variants'], trial.get('money_en') or (staraya.get('trial') or {}).get('money_en'))
    if meta:
        trial.update(meta)
    return {'komnat': len(kt), 'predmetov': sum(len(vzyato[rn]['plan2d']) for rn in kt), 'komnaty': sorted(kt)}
