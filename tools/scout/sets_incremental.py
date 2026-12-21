#!/usr/bin/env python3
"""Обратный индекс «товар → комплекты»: что пересобирать, когда товар изменился.

Сейчас связь односторонняя: комплект знает свои товары, а товар о комплектах — нет. Поэтому любое
изменение каталога означает «пересобрать все 126 комплектов». Индекс делает связь двусторонней:
ушёл товар — видно ровно те комплекты, которых это касается.

Сама пересборка — этап К4 мастер-плана; здесь индекс, диагноз и готовая замена из `alternates`.

  ~/venvs/scout/bin/python sets_incremental.py --index     # построить sets-index.json
  ~/venvs/scout/bin/python sets_incremental.py --check     # какие комплекты задеты сейчас
  ~/venvs/scout/bin/python sets_incremental.py --why 116933 3036041517751486277
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from set_identity import ensure_ids as _ensure_ids  # noqa: E402


def _substitute_ok(sku: str, strict: bool | None = None) -> bool:
    try:
        from slot_contract import substitute_ok
        return substitute_ok(sku, strict=strict)
    except Exception:  # noqa: BLE001 — модуля нет: ведём себя как раньше
        return True


def _quarantined(sku: str) -> bool:
    try:
        from heal_policy import quarantined
        return quarantined(sku)
    except Exception:  # noqa: BLE001
        return False


def _budget_left(set_id) -> bool:
    try:
        from heal_policy import budget_left
        return budget_left(set_id)
    except Exception:  # noqa: BLE001
        return True


def _record_change(set_id, slot, old_sku, new_sku, reason) -> None:
    try:
        from heal_policy import record
        record(set_id, slot, old_sku, new_sku, reason)
    except Exception:  # noqa: BLE001
        pass
SETS = os.path.join(HERE, 'sets3.json')
INDEX = os.path.join(HERE, 'sets-index.json')
PSQL = ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', os.environ.get('REMLAB_DEVDB_NAME', 'remlab'),
        '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', '\x1f']


def key(mid, eid) -> str:
    return f'{mid}:{eid}'


def build() -> dict:
    """Индекс: ключ товара → в каких комплектах и в какой роли он стоит (плюс где он в запасе)."""
    sets = json.load(open(SETS))
    idx: dict[str, dict] = {}
    for n, s in enumerate(sets, 1):
        for role, it in s['items'].items():
            rec = idx.setdefault(key(it['mid'], it['eid']),
                                 {'name': it['name'], 'used': [], 'spare': []})
            rec['used'].append({'set': n, 'role': role, 'price': it['price']})
        for role, alts in (s.get('alternates') or {}).items():
            for a in alts:
                rec = idx.setdefault(key(a['mid'], a['eid']),
                                     {'name': a.get('name', ''), 'used': [], 'spare': []})
                rec['spare'].append({'set': n, 'role': role})
    json.dump(idx, open(INDEX, 'w'), ensure_ascii=False)
    used = sum(1 for v in idx.values() if v['used'])
    print(f'товаров в индексе: {len(idx)} (в комплектах {used}, только в запасе {len(idx) - used})')
    print(f'комплектов: {len(sets)}; записей «товар в комплекте»: '
          f'{sum(len(v["used"]) for v in idx.values())}')
    return idx


def _load() -> dict:
    if not os.path.exists(INDEX):
        return build()
    return json.load(open(INDEX))


def _rows(q: str) -> list[list[str]]:
    r = subprocess.run(PSQL, input=q, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[:400])
        sys.exit(1)
    return [l.split('\x1f') for l in r.stdout.strip().split('\n') if l]


def check() -> None:
    """Какие комплекты сейчас задеты: товар не `active` или сменил семантику."""
    idx = _load()
    ids = [k.split(':') for k in idx if idx[k]['used']]
    if not ids:
        print('в индексе нет товаров комплектов')
        return
    vals = ','.join(f"({m},'{e}')" for m, e in ids)
    rows = _rows(f"""
      select e.shop_mid, e.external_id, e.status, coalesce(e.missing_runs,0)
        from product_enrichment e join (values {vals}) v(mid,eid)
          on e.shop_mid=v.mid and e.external_id=v.eid
       where e.status <> 'active'
    """)
    if not rows:
        print('все товары комплектов в наличии — пересобирать нечего')
        return
    hit: dict[int, list] = {}
    for mid, eid, status, runs in rows:
        rec = idx[key(mid, eid)]
        for u in rec['used']:
            hit.setdefault(u['set'], []).append((u['role'], rec['name'], status, runs))
    print(f'задето комплектов: {len(hit)} из-за {len(rows)} товаров\n')
    sets = json.load(open(SETS))
    for n in sorted(hit):
        s = sets[n - 1]
        print(f'комплект {n} ({s["style"]}, {s["band"]} м², {s["tier"]}):')
        for role, name, status, runs in hit[n]:
            spare = (s.get('alternates') or {}).get(role) or []
            fix = f'замена в запасе: {spare[0]["name"][:40]}' if spare else 'ЗАПАСА НЕТ — роль повиснет'
            print(f'  {role}: {name[:44]} → {status} (пропусков {runs}); {fix}')


def why(mid: str, eid: str) -> None:
    rec = _load().get(key(mid, eid))
    if not rec:
        print('этого товара нет ни в одном комплекте')
        return
    print(f'{rec["name"]}\n  в комплектах: '
          + (', '.join(f'{u["set"]}({u["role"]})' for u in rec['used']) or '—'))
    print('  в запасе у: ' + (', '.join(f'{s["set"]}({s["role"]})' for s in rec['spare']) or '—'))


_CAND_CACHE: dict = {}
# Сбои проверок в воротах слота (`_slot_ok`): «проверка:тип исключения» → сколько раз. Итог — строка WARN в main().
_GATE_ERRORS: dict = {}


def _gate_error(where: str, e: Exception) -> bool:
    """Сбой проверки ворот: посчитать и отказать кандидату (fail-closed). Всегда False."""
    k = f'{where}:{type(e).__name__}'
    _GATE_ERRORS[k] = _GATE_ERRORS.get(k, 0) + 1
    return False


def _mesh_gate_ok(cand: dict) -> bool:
    """Фаза hard правила «сеты только с мешами» (ADR-0131): включается MESH_GATE_PHASE.
    off/shadow — не режет (shadow — по умолчанию, первая ступень; отчёт покрытия делает mesh_ready.py --coverage в refresh_daily)."""
    try:
        from mesh_ready import gate_active, mesh_ready
        if not gate_active():
            return True
        return mesh_ready(f"{cand.get('mid')}:{cand.get('eid')}")
    except Exception:  # noqa: BLE001 — в hard-фазе сбой предиката закрывает слот (fail-closed)
        import os
        return os.environ.get('MESH_GATE_PHASE', 'shadow') in ('off', 'shadow')


def _slot_ok(role: str, cand: dict, s: dict, chosen: dict | None = None, current: bool = False) -> bool:
    """КОНТРАКТЫ ПОДБОРА при лечении (22.08→25.08, разбор владельца по галерее): замена обязана
    проходить ТЕ ЖЕ ворота, что и первичная сборка. Иначе ночное лечение тихо подменяет товар
    на негодный: 20.08 в сете 7 стоял диван 187 и ковёр 230×160, после лечения — диван 110 и
    ковёр 160×160; ковёр меньше «диван+30» солвер честно роняет по канону передних ножек, а
    маленький диван роняет заполняемость (планы владельца №10/13: 15 % и 14 %).

    Проверяем: (1) конверт слота роли по площади (`template_slot_envelopes`, тот же
    `compose2.slot_ideal` и допуск −20/+10); (2) привязку ковра к дивану — длинная сторона
    ≥ диван + 2×нижняя граница выступа (`occupancy.rug_rules...front_legs_scheme_side_overhang_each_cm`).
    """
    if not _mesh_gate_ok(cand):
        return False
    # ПРИГОДНОСТЬ ДЛЯ ГОСТИНОЙ — то же правило, что у сборки (`compose2`) и демо (`unfit.py`; T-20261020-23): иначе
    # `--enforce-contracts` не меняет уже лежащий в банке журнальный/барный стол в слоте обеденного
    try:
        from unfit import unfit as _unfit
        if _unfit(re.sub(r'\s+\d+$', '', role), cand.get('name'), None, cand.get('h'), cand.get('dia'), d=cand.get('d')):
            return False
    except Exception as e:  # noqa: BLE001
        return _gate_error('пригодность', e)
    # Тот же предикат пригодности фото, что и у первичной сборки (`slot_contract`) — иначе
    # два пути расходятся и лечение возвращает в сет то, что сборка бы не взяла.
    # СБОЙ ЛЮБОЙ ПРОВЕРКИ ВОРОТ — ОТКАЗ, А НЕ ПРОПУСК (conv-12 п.1): раньше except глотал сбой, и кандидат проходил без
    # проверки (а без конверта — `return True` вовсе без ворот). Сбой считается в _GATE_ERRORS → WARN команды.
    try:
        from slot_contract import photo_ok as _photo_ok
        if not _photo_ok(f"{cand.get('mid')}:{cand.get('eid')}", context='published'):
            return False
    except Exception as e:  # noqa: BLE001
        return _gate_error('фото', e)
    try:
        # идеал слота — из slot_rules (ADR-0270, одно место), не из compose2: импорт compose2 исполняет сборку v2
        # и переписывает sets2.json на каждом прогоне ворот
        from slot_rules import slot_ideal, slot_envelopes
        _SLOT_ENV = slot_envelopes()
    except Exception as e:  # noqa: BLE001
        return _gate_error('конверт', e)
    m2 = float(s.get('m2') or 0)
    items = chosen if chosen is not None else (s.get('items') or {})
    # ФОТО — УСЛОВИЕ ПОДБОРА (владелец 26.08: «товар без фото не должен участвовать; пересчитывать
    # надо на этапе сетов»). Витрина без картинки — пустая карточка, поэтому позиция без живого
    # фото в банк не попадает вовсе. Кэш живости — `img_alive.py` (проверка раз в 14 дней).
    try:
        from img_alive import alive_now as _img_alive
        if not _img_alive(cand.get('img')):
            return False
    except Exception as e:  # noqa: BLE001
        return _gate_error('живое фото', e)
    # ГОДНЫЙ МЕШ — 4-е условие контракта визуализируемых ролей (решение владельца 28.08,
    # план viz-mesh-orientation): блокирует ТОЛЬКО явный вердикт «replace_product» после
    # двойного брака (Trellis и Hunyuan) в реестре мешей; отсутствие меша не блокирует.
    try:
        from mesh_gate import verdict_for_photo
        import os as _os
        if verdict_for_photo(cand.get('img') or '', _os.path.expanduser(
                '~/scout-scenes/meshes')) == 'replace_product':
            return False
    except Exception as e:  # noqa: BLE001 — нет реестра — это не сбой: verdict_for_photo сам отдаёт None
        return _gate_error('меш', e)
    # ТОВАР ДОЛЖЕН БЫТЬ В ПРОДАЖЕ И С ИЗВЕСТНЫМ РАЗМЕРОМ (26.08). Программа магазина закрыта или
    # товар архивный — его нельзя ни показать, ни продать. Каталог не знает НИ ОДНОГО габарита —
    # предмет нельзя расставить честно: размер тогда берётся «по памяти слота», а это и был
    # коврик 90 см, стоявший в банке как 230×160 (находка владельца).
    try:
        from catalog_media import media as _media
        _m = _media(cand.get('mid'), cand.get('eid'))
        if not _m or _m['state'] != 'available':
            return False
        # ВЫЛЕТ ПОДВЕСА — ТОЛЬКО ДЛЯ ЗАМЕНЫ (catalog-holes-bank Н2в, ведущий 23.10): длинная люстра не возвращается в банк
        # лечением, освежением или контрактами — та же норма, что в сборке (`compose_gates.pendant_out`, проход 210 при
        # потолке 270). Уже стоящую (`current=True`, проверка контрактов) не выселяем: в живом банке таких 30 из 126 сетов,
        # массовое снятие сработало бы предохранителем `heal_policy` (25 %) и остановило бы ВСЕ контракты ночи.
        if not current and re.sub(r'\s+\d+$', '', role) == 'люстра':
            import compose_gates as _CG
            if _CG.pendant_out_media(_m):
                return False
        # напольному предмету нужен footprint (Ш×Г или диаметр) ИЗ КАТАЛОГА, не «хоть какой-то габарит»
        # и не размер из карточки сета (Р1, Codex 03.09)
        import footprint as _fp
        if _fp.is_floor(role):
            if not _fp.footprint_known(_m):
                return False
        elif not any(_m.get(f) for f in ('w', 'd', 'h', 'dia')):
            return False
    except Exception as e:  # noqa: BLE001
        return _gate_error('каталог', e)
    w = cand.get('w') or 0
    d = cand.get('d') or 0
    if role == 'ковёр':
        long_side, short_side = max(w, d), min(w, d)
        sofa = (items.get('диван') or {}).get('w') or 0
        # ВЕРХНЯЯ граница — конверт слота комнаты (+10 %): иначе «починка» кладёт ковёр 300×200
        # в комнату 15 м², и он снова не находит места
        _cap = (slot_ideal('ковёр', m2) or 0) * 1.10 if m2 else 0
        if _cap and long_side > _cap:
            return False
        # HARD-контракт зонного ковра (ADR-0120): короткая сторона ≥140, длинная ≥ ширины дивана;
        # «+15–30 см с каждой стороны» — предпочтение, не запрет
        if short_side and short_side < 140:
            return False
        if sofa and long_side and long_side < sofa:
            return False
        if sofa and long_side:
            try:
                import json as _j
                _occ = _j.load(open(os.path.join(HERE, '..', '..', 'services', 'planner-solver',
                                                 'rules', 'occupancy.json'), encoding='utf-8'))
                _ov = ((_occ.get('dynamic') or {}).get('rug_rules') or {}).get(
                    'verified_r2', {}).get('front_legs_scheme_side_overhang_each_cm', [25, 35])
            except Exception:
                _ov = [25, 35]
            _pref = sofa + 2 * float(_ov[0])
            if long_side < sofa:      # hard: короче ширины дивана — зона не читается
                return False
            _ = _pref                 # предпочтение (диван+2×15) учитывается ранжированием, не запретом
    # Конверт применяем ТОЛЬКО там, где сборка держит его жёстко. У части ролей compose2
    # сознательно допускает фолбэк при бедном каталоге (ковёр `_best_any`, «ядро зоны» берёт
    # меньший кандидат) — там банк законно выходит за идеал, и лечение это не чинит.
    _HARD_ENVELOPE = ('диван', 'диван 2', 'тв-тумба', 'стенка', 'стол обеденный', 'кресло', 'кресло 3')
    # АБСОЛЮТНЫЙ минимум ширины (26.08): детский/подростковый диван в общую категорию попадает
    # по имени без слова «детский» — ловим размером (zones.json → slots.диван.abs_min_cm)
    if role in ('диван', 'диван 2') and w:
        try:
            _abs = float(((_SLOT_ENV.get('slots') or {}).get('диван') or {}).get('abs_min_cm') or 0)
        except Exception:
            _abs = 0.0
        if _abs and w < _abs:
            return False
    _id = slot_ideal(role, m2) if (m2 and role in _HARD_ENVELOPE) else None
    if _id and (w or d):
        lo, hi = _SLOT_ENV.get('tolerance', [0.80, 1.10])
        _len = max(w, d) if role == 'ковёр' else w
        if _len and not (_id * lo <= _len <= _id * hi):
            return False
    return True


# ——— АТОМАРНАЯ ЗАМЕНА ТОВАРА ————————————————————————————————————————————————————————
# КОРЕНЬ дефекта «миниатюра не от того товара» (26.08, разбор Codex подтверждён данными):
# лечение/обновление/контракты меняли у позиции ЛИЧНОСТЬ товара (mid/eid/name/price/габариты)
# через `dict(старый)` + `update(белый список полей)`, а `img`, `url`, `shop` и цветовые
# признаки оставались от ПРЕДЫДУЩЕГО товара слота. Отсюда 1490 позиций из 3086 с чужой
# картинкой и 785 слотов, сменивших (mid,eid) без смены фото между снимками банка.
# Правило: заменённая позиция собирается ЦЕЛИКОМ из нового товара; от слота переносится
# только слотовая метаинформация (кол-во, обоснование выбора, парность), а визуальные
# признаки (cls/rgb) НЕ переносятся — их пересчитает composer по новой картинке.
_SLOT_META = ('qty', 'why', 'score', 'pair_key', 'pair_provenance', '_replaced')


def _card(cand: dict, old: dict) -> dict:
    """Карточка позиции целиком из нового товара; медиа — из каталога, а не из старой позиции."""
    import math
    w, d, dia = cand.get('w'), cand.get('d'), cand.get('dia')
    fp = (w * d / 10000) if (w and d) else (math.pi * (dia / 200) ** 2 if dia else None)
    m = {}
    try:
        from catalog_media import media as _media
        m = _media(cand.get('mid'), cand.get('eid')) or {}
    except Exception:
        pass
    new = {'mid': cand.get('mid'), 'eid': cand.get('eid'),
           'name': m.get('name') or cand.get('name'),
           'price': m.get('price') or cand.get('price'),
           'w': w, 'd': d, 'h': cand.get('h'), 'dia': dia,
           'fp': round(fp, 2) if fp else None,
           'shop': cand.get('shop'), 'subtype': cand.get('subtype'),
           'img': m.get('img') if m else cand.get('img'),
           # в банк кладём ПАРТНЁРСКУЮ ссылку (ADR-0144): прямая ведёт в магазин мимо партнёрки
           'url': m.get('url') if m else (cand.get('aff_url') or cand.get('url'))}
    try:
        from style_tags import tag as _tag
        new.update({k: v for k, v in _tag(new['name']).items()})   # style/wood/metal/fabric
    except Exception:
        pass
    for k in _SLOT_META:
        if k in old:
            new[k] = old[k]
    for k in ('caps_used',):                      # техполя нового товара, если пришли
        if cand.get(k) is not None:
            new[k] = cand[k]
    return {k: v for k, v in new.items() if v is not None or k in ('dia', 'img', 'url')}


def style_step_of(cand: dict, style: str | None) -> int | None:
    """Ступень стиля кандидата (0..3) — своя у live-кандидата, для снапшот-запасных берём из
    индекса кандидатов. None = неизвестно, тогда тай-брейкер по стилю не судит."""
    if cand.get('_style_step') is not None:
        return cand['_style_step']
    if not style or not _CAND_CACHE:
        return None
    item = (_CAND_CACHE.get('items') or {}).get(key(cand.get('mid'), cand.get('eid')))
    if not item:
        return None
    return {'нет': 0, 'низкая': 1, 'средняя': 2, 'высокая': 3}.get(
        str((item.get('styles') or {}).get(style, 'нет')), 0)


def mesh_tiebreak_ok(step: int | None, best_step: int | None, strict: bool) -> bool:
    """Пускать ли кандидата в проход «сперва с мешом».

    Меш — тай-брейкер, а не критерий: на первом проходе участвуют только кандидаты не хуже
    лучшей доступной ступени стиля. Неизвестная ступень (снапшот-запасной вне индекса) не
    штрафуется — он подбирался при сборке сета и по стилю уже согласован.
    """
    if not strict or best_step is None or step is None:
        return True
    return step >= best_step


def _live_candidates(role: str, cur: dict, style: str | None, alive: set,
                     exclude: set, limit: int = 10) -> list[dict]:
    """Кандидаты из живого candidates-index.json: роль та же, в наличии, ±30% цены,
    сортировка по ступени стиля сета и близости цены (В3)."""
    if not _CAND_CACHE:
        p = os.path.join(HERE, 'candidates-index.json')
        if not os.path.exists(p):
            return []
        _CAND_CACHE.update(json.load(open(p)))
    steps = {'нет': 0, 'низкая': 1, 'средняя': 2, 'высокая': 3}
    out = []
    for k, item in _CAND_CACHE.get('items', {}).items():
        if item.get('role') != role or k in exclude or k not in alive:
            continue
        pr = item.get('price') or 0
        if not (0.7 * cur['price'] <= pr <= 1.3 * cur['price']):
            continue
        st = steps.get(str((item.get('styles') or {}).get(style or '', 'нет')), 0)
        out.append((st, abs(pr - cur['price']), {'mid': item['mid'], 'eid': item['eid'],
                                                 # ступень стиля едет с кандидатом: лечение
                                                 # сравнивает по ней «прочие равные» (31.08)
                                                 '_style_step': st,
                                                 'name': item['name'], 'price': pr,
                                                 'w': item.get('w'), 'd': item.get('d'),
                                                 'h': item.get('h'), 'dia': item.get('dia'),
                                                 'shop': item.get('shop'), 'subtype': item.get('subtype'),
                                                 # 26.08: фото и ссылка ОБЯЗАТЕЛЬНЫ в кандидате —
                                                 # без них контракт «товар с живым фото» отвергал
                                                 # любую замену, и починка только снимала роли
                                                 'img': item.get('img'), 'url': item.get('url')}))
    out.sort(key=lambda t: (-t[0], t[1]))
    return [x[2] for x in out[:limit]]


def refresh(apply: bool = False, max_swaps_per_set: int = 2) -> None:
    """Еженедельное ТОЧЕЧНОЕ освежение (В3/К4, владелец 07.08): новинка ЗАМЕТНО лучше
    стоящего в сете по силе стиля (ступень строго выше, цель «высокая») и в ±30% цены —
    точечная замена с воротами пропорций. Состав не «прыгает»: ≤2 замен на сет за прогон."""
    import shutil
    from proportions import check as prop_check
    from item_function import subtype as _sub
    steps = {'нет': 0, 'низкая': 1, 'средняя': 2, 'высокая': 3}
    sets = json.load(open(SETS))
    alive = {key(r[0], r[1]) for r in _rows(
        "select e.shop_mid, e.external_id from product_enrichment e "
        "join products p using (shop_mid, external_id) "
        "where e.status='active' and p.in_stock and p.cat_role is not null") if len(r) >= 2}   # без роли — не живой (demo-05)
    if not _CAND_CACHE:
        p = os.path.join(HERE, 'candidates-index.json')
        if os.path.exists(p):
            _CAND_CACHE.update(json.load(open(p)))
    items_idx = _CAND_CACHE.get('items', {})
    major = ('диван', 'кресло', 'столик', 'тв-тумба', 'стеллаж', 'комод', 'стол обеденный')
    from testmode import skip as _tm_skip
    swapped = 0
    _journal: list = []      # каждая замена — в set_changes (conv-12 п.2: refresh менял состав мимо журнала)
    for n, s in enumerate(sets, 1):
        if _tm_skip(n):
            continue                     # тест-режим: освежаем только выбранные (heal — всегда все)
        style = s.get('style')
        if not style:
            continue
        done = 0
        for role in major:
            if done >= max_swaps_per_set:
                break
            it = s['items'].get(role)
            if not it:
                continue
            cur_rec = items_idx.get(key(it['mid'], it['eid'])) or {}
            cur_step = steps.get(str((cur_rec.get('styles') or {}).get(style, 'нет')), 0)
            if cur_step >= 3:
                continue                     # уже «высокая» — менять незачем
            for cand in _live_candidates(role, it, style, alive,
                                         exclude={key(it['mid'], it['eid'])}, limit=5):
                cst = steps.get(str((items_idx.get(key(cand['mid'], cand['eid']), {})
                                     .get('styles') or {}).get(style, 'нет')), 0)
                if cst < 3 or cst <= cur_step:
                    continue                 # замена только на СТРОГО лучшую, до «высокой»
                trial = _card(cand, it)      # позиция целиком из нового товара (26.08)
                ctx = {'chosen': {r: v for r, v in s['items'].items() if r != role}, 'wall': None,
                       'corner_sofa': 'углов' in str((s['items'].get('диван') or {}).get('name', '')).lower()}
                ok, _b, _no = prop_check(role, trial, ctx, _sub(role, trial))
                if not ok or not _slot_ok(role, trial, s):
                    continue          # 25.08: ворота подбора и при освежении, не только при сборке
                print(f'  сет {n} [{style}]: {role} «{it["name"][:30]}» (ступень {cur_step}) '
                      f'→ «{cand["name"][:30]}» (высокая)')
                if apply:
                    s['items'][role] = trial
                    _journal.append((s.get('set_id'), role, key(it['mid'], it['eid']),
                                     key(trial.get('mid'), trial.get('eid'))))
                swapped += 1
                done += 1
                break
    print(f'освежено позиций: {swapped}' + ('' if apply else ' (показ; применить — --apply)'))
    if apply and swapped:
        shutil.copy(SETS, SETS + '.bak')
        _ensure_ids(sets)          # новый сет обязан получить стабильный id сразу
        from heal_policy import record as _rec
        for sid, slot, old_sku, new_sku in _journal:
            _rec(sid, slot, old_sku, new_sku, 'refresh_upgrade')
        json.dump(sets, open(SETS, 'w'), ensure_ascii=False)
        print('sets3.json обновлён (бэкап .bak)')


_POD_BANNED: set | None = None


def _pod_banned_mids() -> set:
    """Магазины со сломанным/протухшим фидом (+ отложенный карантин) — в pod не берём (fail-closed,
    как в compose2)."""
    global _POD_BANNED
    if _POD_BANNED is None:
        _POD_BANNED = set()
        try:
            fr = json.load(open(os.path.join(HERE, 'feed-freshness.json')))
            for rec in fr.values():
                if rec.get('state') in ('stale', 'broken'):
                    _POD_BANNED |= {int(m) for m in list(rec.get('mids', [])) + list(rec.get('mids_quarantine_pending', []))}
        except Exception:
            pass
    return _POD_BANNED


def _heal_pod(s: dict, members: list[str], dead: dict, alive: set, apply: bool = False) -> dict | None:
    """Замена умерших членов pod-комплекта живыми аналогами (правила pod_kit из zones.json seating_pods).
    Возвращает {роль: новое имя} или None (замены нет — снять весь pod)."""
    import re as _re
    try:
        zr = json.load(open(os.path.join(HERE, '..', '..', 'services', 'planner-solver', 'rules', 'zones.json'), encoding='utf-8'))
        cfg = (zr.get('seating_pods') or {}).get('pod_kit') or {}
    except Exception:
        cfg = {}
    hard = tuple(cfg.get('armchair_hard_wd_cm', [100, 105]))
    bad = _re.compile(cfg.get('armchair_exclude_regex', 'реклайнер|recliner|кресло-кроват|раскладн|качалк|мешок|подвесн'), _re.I)
    smax = float(cfg.get('surface_side_max_cm', 70)); sdia = tuple(cfg.get('surface_dia_cm', [35, 70]))
    banned = _pod_banned_mids()
    items = s['items']
    out = {}
    dead_roles = [r for r in members if key(items[r]['mid'], items[r]['eid']) in dead]
    if any(r in ('кресло 3', 'кресло 4') for r in dead_roles):
        cur = items.get('кресло 3') or items.get('кресло 4')
        main_key = key(items['кресло']['mid'], items['кресло']['eid']) if 'кресло' in items else None
        pick = None
        for c in _live_candidates('кресло', cur, s.get('style'), alive, exclude=set(), limit=40):
            if int(c['mid']) in banned or key(c['mid'], c['eid']) == main_key:
                continue
            if (c.get('w') or 999) > hard[0] or (c.get('d') or 999) > hard[1] or bad.search(c.get('name') or ''):
                continue
            if not _slot_ok('кресло 3', c, s):
                continue
            if 'пуф' in (c.get('name') or '').lower() or str(c.get('subtype') or '').startswith('пуф'):
                continue                                   # роль «кресло» с именем «пуф» — не кресло pod
            pick = c; break
        if pick is None:
            return None
        pk = key(pick['mid'], pick['eid'])
        if apply:
            for r in ('кресло 3', 'кресло 4'):
                base = dict(items[r]); base.update(pick); base['pair_key'] = pk
                items[r] = base
        out['кресло 3/4'] = pick['name'][:36]
    if 'столик 2' in dead_roles:
        cur = items['столик 2']
        main_key = key(items['столик']['mid'], items['столик']['eid']) if 'столик' in items else None
        pick = None
        for c in _live_candidates('столик', cur, s.get('style'), alive, exclude=set(), limit=60):
            if int(c['mid']) in banned or key(c['mid'], c['eid']) == main_key:
                continue
            w, d = c.get('w') or 0, c.get('d') or 0
            if not (0 < w <= smax and 0 < d <= smax) and not (w == d and sdia[0] <= w <= sdia[1]):
                continue
            pick = c; break
        if pick is None:
            return None
        if apply:
            base = dict(cur); base.update(pick); base['surface_key'] = key(pick['mid'], pick['eid'])
            items['столик 2'] = base
        out['столик 2'] = pick['name'][:36]
    # общий pod_key пересобрать
    if apply and out and all(r in items for r in ('кресло 3', 'столик 2')):
        pk = f"{items['кресло 3']['mid']}:{items['кресло 3']['eid']}|{items['столик 2']['mid']}:{items['столик 2']['eid']}"
        for r in members:
            if r in items:
                items[r]['pod_key'] = pk
    return out or None


def _dead_reasons(ids) -> dict:
    """Выбывшие товары из списка пар (mid, eid) → причина. ОДНО место для лечения и контрактов (T-20261119-89):
    причину читает `heal_policy.suspicious` — надёжна ли она для предохранителя. Выбыл = пропал из фида (status)
    ИЛИ карточка мертва (health.py гасит in_stock поверх фида)."""
    vals = ','.join(f"({m},'{e}')" for m, e in ids)
    dead = {}
    if not vals:
        return dead
    for row in _rows(f"""select e.shop_mid, e.external_id,
                    case when e.status <> 'active' then e.status
                         when p.cat_role is null then 'роль снята каталогом'
                         when p.availability_state = 'out_of_stock' then 'нет в наличии (страница)'
                         else 'карточка мертва' end
             from product_enrichment e
             join products p on p.shop_mid=e.shop_mid and p.external_id=e.external_id
             join (values {vals}) v(mid,eid) on e.shop_mid=v.mid and e.external_id=v.eid
            where e.status <> 'active' or not p.in_stock or p.cat_role is null"""):
        if len(row) >= 3:
            dead[key(row[0], row[1])] = row[2]
    return dead


def heal(apply: bool = False, only_trusted: bool = False) -> None:
    """Лечение комплектов: выбывший товар меняем на запасной той же роли.

    Замена обязана пройти те же ворота, что и оригинал: быть в наличии, попадать в ценовую вилку
    (±30%) и не ломать пропорции относительно остальных предметов комплекта. Иначе «починка» тихо
    портит комплект — а это хуже, чем честно показать дырку.
    """
    import shutil
    from proportions import check as prop_check
    from item_function import subtype as _sub

    idx = _load()
    sets = json.load(open(SETS))
    ids = [k.split(':') for k in idx if idx[k]['used']]
    dead = _dead_reasons(ids)
    if not dead:
        print('выбывших товаров в комплектах нет — лечить нечего')
        return
    alive = {key(r[0], r[1]) for r in _rows(
        "select e.shop_mid, e.external_id from product_enrichment e "
        "join products p using (shop_mid, external_id) "
        "where e.status='active' and p.in_stock and p.cat_role is not null") if len(r) >= 2}   # без роли — не живой (demo-05)

    healed, hopeless, _touched, _pending = 0, [], set(), []
    # ПРЕДОХРАНИТЕЛЬ СЧИТАЕТ ТОЛЬКО ПОДОЗРИТЕЛЬНЫЕ КАСАНИЯ (Codex 14.10): «archived» магазина с честным последним
    # импортом — структурное выбытие, а не сломанная проба; 78 ночей подряд накопленное выбытие блокировало лечение.
    try:
        from heal_policy import MAX_PER_SET_PER_DAY as _MAXD, journal_reason as _jr, suspicious as _susp, trusted_archive_mids
        _trusted = trusted_archive_mids()
    except Exception:  # noqa: BLE001 — без модуля: всё подозрительно (как раньше)
        _trusted, _MAXD = set(), 1
        _susp = lambda reason, mid, trusted: True  # noqa: E731
        _jr = lambda r: 'out_of_stock' if 'наличи' in str(r) else 'dead_photo'  # noqa: E731
    _planned: dict = {}               # лимит «замен на комплект в сутки» и ВНУТРИ прогона, не только по журналу
    print(f'магазинов с доверенным «archived»: {len(_trusted)}')
    for n, s in enumerate(sets, 1):
        # Q5 свода №13 (Codex): pod-комплект (pod_key: кресло 3/4 одного SKU + столик 2) лечится
        # ЦЕЛИКОМ — независимая замена роли рвёт exact-SKU пару. Выбыл любой член → весь pod
        # снимается (alt-роли, вне total/fill; вернёт следующая полная сборка compose2)
        _dead_pods = {it.get('pod_key') for role, it in s['items'].items()
                      if it.get('pod_key') and key(it['mid'], it['eid']) in dead}
        for _pk in _dead_pods:
            _members = [r for r, it in s['items'].items() if it.get('pod_key') == _pk]
            # 17.08 (урок: утренний heal снял 55/72 pod из-за одного умершего столика 2): член pod
            # ЗАМЕНЯЕТСЯ живым аналогом с теми же pod-воротами (пара 3/4 — один компактный SKU на
            # обоих, столик 2 — малая поверхность), только из живых фидов; нет замены — pod снимается
            _repl = _heal_pod(s, _members, dead, alive, apply)
            _pod_susp = any(_susp(dead[key(s['items'][r]['mid'], s['items'][r]['eid'])], s['items'][r].get('mid'), _trusted)
                            for r in _members if key(s['items'][r]['mid'], s['items'][r]['eid']) in dead)
            if only_trusted and _pod_susp:
                hopeless.append((n, 'pod', str(_pk)[:38], 'причина ненадёжна — ждёт проверки'))
                continue
            if _repl:
                print(f'  комплект {n}: pod {_pk} — член выбыл, заменён: {_repl}')
                healed += 1
                if _pod_susp:
                    _touched.add(n)           # пара — в предохранитель, если выбыл член по ненадёжной причине
                continue
            print(f'  комплект {n}: pod {_pk} — выбыл член, замены нет, снимаем целиком: {_members}')
            healed += 1
            _touched.add(n)
            if apply:
                for r in _members:
                    s['items'].pop(r, None)
                # СНЯЛИ КОМПЛЕКТ — ОБЯЗАНЫ ЗАПИСАТЬ ПРОБЕЛ (20.08): контракт банка требует либо
                # pod-комплект с 25 м², либо ЯВНЫЙ gap. Молча снятый pod выглядел как «в сете
                # просто нет второй зоны», и сторож банка падал (сеты 66/83/84/101/102/119/120)
                _g = s.setdefault('gaps', [])
                _msg = 'coverage_gap: pod-комплект (кресло 3/4 + столик 2) — член выбыл, замены нет'
                if _msg not in _g:
                    _g.append(_msg)
        for role, it in list(s['items'].items()):
            k = key(it['mid'], it['eid'])
            if k not in dead:
                continue
            if only_trusted and _susp(dead[k], it.get('mid'), _trusted):
                hopeless.append((n, role, it['name'][:38], 'причина ненадёжна — ждёт проверки'))
                continue
            # Q5-КОНТРАКТ ПАРЫ (20.08): «кресло 2» — ВТОРОЙ ЭКЗЕМПЛЯР основного кресла, а не
            # самостоятельный SKU. Общее лечение подбирало ему замену по роли и ломало контракт
            # (сеты 59/63/65/69/70/73/78 после ночной пересборки: mid у кресла и кресла 2 разные).
            # Живое основное кресло — берём его копию; основное тоже мертво — снимаем экземпляр.
            if role == 'кресло 2':
                _main = s['items'].get('кресло')
                if _main and key(_main['mid'], _main['eid']) in alive:
                    _cl = dict(_main, qty=1, alt=True,
                               pair_key=key(_main['mid'], _main['eid']), pair_provenance='exact_sku')
                    healed += 1
                    print(f'  комплект {n}: кресло 2 → экземпляр основного «{_main["name"][:32]}» (контракт пары)')
                    if apply:
                        s['items'][role] = _cl
                else:
                    hopeless.append((n, role, it['name'][:38], 'основное кресло тоже мертво'))
                    healed += 1               # снятие с пробелом — изменение банка (как снятие pod выше): без счёта
                    _touched.add(n)           # оно не записывалось, если в прогоне больше ничего не вылечено
                    if apply:
                        s['items'].pop(role, None)
                        # СНЯЛИ ЭКЗЕМПЛЯР — ПИШЕМ ПРОБЕЛ, как ветка pod выше (conv-12 п.2): молча снятое «кресло 2»
                        # оставило 4 large-сета без пары и без gap (инцидент 29.08, сторож банка)
                        _g = s.setdefault('gaps', [])
                        _msg = 'coverage_gap: кресло 2 — основное кресло выбыло, экземпляра пары нет'
                        if _msg not in _g:
                            _g.append(_msg)
                continue
            spares = [a for a in ((s.get('alternates') or {}).get(role) or [])
                      if key(a['mid'], a['eid']) in alive]
            # В3 (владелец 07.08): снапшот запасных не видит новинок — добираем из ЖИВОГО
            # индекса кандидатов той же роли, лучшие по силе стиля сета и близости цены
            spares = spares + _live_candidates(role, it, s.get('style'), alive,
                                               exclude={key(a['mid'], a['eid']) for a in spares})
            # МЕШ РЕШАЕТ ТОЛЬКО ПРИ ПРОЧИХ РАВНЫХ (владелец 31.08). Два прохода по одному
            # списку: сперва замена С ГОТОВЫМ ПРЕДСТАВЛЕНИЕМ (ради этого резерв и заводится),
            # потом любая годная. Но первый проход НЕ имеет права ухудшать подбор: кандидат
            # с мешом участвует в нём, только если его ступень стиля равна лучшей доступной.
            # Иначе «починка» меняла бы диван в стиле сета на чужой по стилю просто потому,
            # что у второго есть 3D-модель — визуализация выиграла бы, комплект проиграл.
            # Цена и габариты уже отфильтрованы (±30%, пропорции, конверт слота и банда),
            # поэтому «прочие равные» здесь = равная ступень стиля.
            _steps = [style_step_of(a, s.get('style')) for a in spares]
            _known = [x for x in _steps if x is not None]
            _best_step = max(_known) if _known else None
            picked = None
            for _strict_pass in (True, False):
                if picked:
                    break
                for a in spares:
                    if not (0.7 * it['price'] <= a.get('price', 0) <= 1.3 * it['price']):
                        continue
                    if not mesh_tiebreak_ok(style_step_of(a, s.get('style')), _best_step,
                                            _strict_pass):
                        continue      # с мешом, но хуже по стилю — это не «прочие равные»
                    # ГАБАРИТЫ И МЕДИА НОВОГО ТОВАРА ОБЯЗАТЕЛЬНЫ (аудит 22.08 — heal вставлял диван
                    # 350 см в band 14-16; 26.08 — сохранял чужое фото). Карточку собираем целиком.
                    cand = _card(a, it)
                    ctx = {'chosen': {r: v for r, v in s['items'].items() if r != role},
                           'wall': None,
                           'corner_sofa': 'углов' in str((s['items'].get('диван') or {}).get('name', '')).lower()}
                    ok, _b, _no = prop_check(role, cand, ctx, _sub(role, cand))
                    if not ok:
                        continue
                    if not _slot_ok(role, cand, s):
                        continue          # 25.08: те же ворота подбора, что при сборке —
                        # конверт слота роли и привязка ковра к дивану. Без них ночное лечение
                        # ставило диван 110 в 15 м² и ковёр 120×120 под диван 195 (симптомы:
                        # «ковра нет нигде», заполняемость 14–15 %)
                    # КОНВЕРТ БАНДА ДЛЯ ЯКОРНЫХ РОЛЕЙ (22.08): длинная сторона замены обязана
                    # влезать в стену комнаты банда с канонной долей (2/3-правило occupancy,
                    # допуск до share): иначе честная дыра лучше негабарита
                    _ANCHOR_SHARE = {'диван': 0.78, 'тв-тумба': 0.62, 'стенка': 0.88,
                                     'стол обеденный': 0.62}
                    if role in _ANCHOR_SHARE:
                        try:
                            _m2 = float(str(s.get('band', '14-16')).split('-')[0])
                            _wall = (_m2 * 10000 * 1.15) ** 0.5
                            _long = max(float(cand.get('w') or 0), float(cand.get('d') or 0))
                            if _long > _wall * _ANCHOR_SHARE[role]:
                                continue
                        except Exception:
                            pass
                    # ЗАМЕНА ОБЯЗАНА ИМЕТЬ ГОТОВЫЙ МЕШ (владелец 28.08): смысл запаса — «подменить
                    # на то, что уже можно показать». Кандидат без меша даёт дыру в визуализации
                    # вместо починки, и лучше честно оставить пробел.
                    _cand_sku = f"{cand.get('mid')}:{cand.get('eid')}"
                    # Два прохода: сперва только кандидаты с готовым мешом, и лишь если таких нет —
                    # обычные. Жёсткое требование с ходу остановило бы лечение целиком, пока
                    # покрытие резерва нулевое (см. slot_contract.HEAL_MESH_MODE).
                    if not _substitute_ok(_cand_sku, strict=_strict_pass):
                        continue
                    # Карантин: недавно вынесенный товар обратно не берём, иначе сет качает
                    # туда-обратно вслед за миганием наличия.
                    if _quarantined(_cand_sku):
                        continue
                    picked = cand
                    break
            if picked:
                # Суточный лимит на комплект: одна ночь не должна переписывать сет целиком —
                # человек тогда не поймёт, что именно изменилось.
                if not _budget_left(s.get('set_id')) or _planned.get(n, 0) >= _MAXD:
                    hopeless.append((n, role, it['name'][:38], 'лимит замен на сегодня'))
                    continue
                healed += 1
                _planned[n] = _planned.get(n, 0) + 1
                if _susp(dead[k], it.get('mid'), _trusted):
                    _touched.add(n)
                print(f'  комплект {n}: {role} «{it["name"][:32]}» ({dead[k]}) → «{picked["name"][:32]}»')
                if apply:
                    s['items'][role] = picked
                    _pending.append((s.get('set_id'), role, k,
                                     f"{picked.get('mid')}:{picked.get('eid')}",
                                     _jr(dead[k])))
            else:
                hopeless.append((n, role, it['name'][:38], dead[k]))
    print(f'\nвылечено ролей: {healed}; без замены: {len(hopeless)}')
    for n, role, name, st in hopeless[:10]:
        print(f'  комплект {n}: {role} «{name}» — {st}, запаса нет → комплект скрывается')
    # ПРЕДОХРАНИТЕЛЬ НА ПРОГОН (урок 323). 29.08 сломанная проба живости выбросила по товару
    # из ВСЕХ 126 комплектов: лимит «одна замена на сет» ущерб ограничил, но не предотвратил.
    # Массовость почти всегда означает сломанный предикат, а не массовое выбытие товаров,
    # поэтому проверяем ДО записи: ни файл, ни журнал не трогаем.
    # Без модуля предохранителя писать нельзя — шаг падает (conv-12 п.1; раньше except лечил без предохранителя).
    # Отказ — строкой WARN: (статус шага warn в refresh-status.json и в дайджесте), alert.sh — как прежде.
    from heal_policy import run_allowed
    ok_run, why = run_allowed(len(_touched), len(sets))
    if not ok_run and apply and not only_trusted:
        # ЧАСТИЧНОЕ ЛЕЧЕНИЕ (Codex 14.10): подозрительных касаний много — их не трогаем, а надёжные причины
        # (archived магазина с честным импортом, «нет в наличии» по странице) лечим; человеку — тревога
        print(f'\nWARN:heal_fuse_partial: {why} — лечу только надёжные причины')
        subprocess.run(['bash', os.path.join(HERE, 'alert.sh'),
                        f'remlab: лечение сетов — подозрительных касаний много ({why}); вылечены только надёжные причины'],
                       check=False)
        return heal(apply=True, only_trusted=True)
    if not ok_run:
        print(f'\nWARN:heal_fuse: {why} — лечение не применено')
        try:
            import alert_local  # noqa: F401
        except Exception:  # noqa: BLE001
            pass
        subprocess.run(['bash', os.path.join(HERE, 'alert.sh'),
                        f'remlab: лечение сетов остановлено предохранителем — {why}'],
                       check=False)
        return
    if apply and healed:
        for rec in _pending:
            _record_change(*rec)
        shutil.copy(SETS, SETS + '.bak')
        _ensure_ids(sets)          # новый сет обязан получить стабильный id сразу
        json.dump(sets, open(SETS, 'w'), ensure_ascii=False)
        print('\nsets3.json обновлён (бэкап рядом, .bak)')
    elif not apply:
        print('\nэто был показ без изменений; применить — ключом --apply')


# ПАРА КРЕСЕЛ — ОДНА МОДЕЛЬ (Q5 20.08; владелец 20.10: «в комплекте все кресла группы — одна модель, меняешь одно —
# меняются все»). «кресло 2» — экземпляр основного «кресла», «кресло 4» — пара к «креслу 3». До conv-12 синхронизация жила
# только внутри enforce_contracts, а тот с 05.09 стоял на предохранителе: heal/refresh меняли основное — пара расходилась.
PAIRS = (('кресло 2', 'кресло'), ('кресло 4', 'кресло 3'))


def sync_pairs(sets: list, apply: bool = False) -> list[tuple]:
    """Экземпляр пары ≠ основному → [(номер сета, set_id, слот, старый SKU, новый SKU)]; apply — правит sets на месте."""
    out = []
    for n, s in enumerate(sets, 1):
        items = s.get('items') or {}
        for inst, main in PAIRS:
            a_, b_ = items.get(inst), items.get(main)
            if not a_ or not b_ or (a_.get('mid'), a_.get('eid')) == (b_.get('mid'), b_.get('eid')):
                continue
            out.append((n, s.get('set_id'), inst, key(a_.get('mid'), a_.get('eid')), key(b_.get('mid'), b_.get('eid'))))
            if apply:
                _new = dict(b_, qty=1, alt=a_.get('alt', True), pair_key=key(b_.get('mid'), b_.get('eid')),
                            pair_provenance='exact_sku')
                if 'pod_key' in b_:
                    _new['pod_key'] = b_['pod_key']
                if (a_.get('w'), a_.get('d')) != (b_.get('w'), b_.get('d')):
                    s['_relayout_pending'] = True     # габарит пары сменился — раскладку пересчитает солвер
                items[inst] = _new
                s['total'] = sum(int(v.get('price') or 0) * int(v.get('qty') or 1) for v in items.values())
    return out


def pairs_step(apply: bool = False) -> None:
    """Шаг ночи `sets_pairs` (conv-12 п.2): после heal и после еженедельного --refresh. Через предохранитель и журнал
    (`set_changes`, причина pair_sync); отказ предохранителя — WARN, банк не трогаем."""
    import shutil
    from heal_policy import record as _rec, run_allowed as _ra
    sets = json.load(open(SETS))
    plan = sync_pairs(sets, apply=apply)
    touched = {sid or n for n, sid, *_ in plan}
    for n, _sid, inst, old, new in plan[:40]:
        print(f'  сет {n}: {inst} {old} → {new} (экземпляр основного)')
    ok_run, why = _ra(len(touched), len(sets))
    print(f'экземпляров пары к синхронизации: {len(plan)} в {len(touched)} сетах из {len(sets)}; '
          f'предохранитель: {"пропускает" if ok_run else "ОТКАЗ"}' + ('' if apply else ' (показ; применить — --apply)'))
    if not (apply and plan):
        return
    if not ok_run:
        print(f'WARN:pairs_fuse: {why} — пары НЕ синхронизированы')
        return
    shutil.copy(SETS, SETS + '.bak-pairs')
    _ensure_ids(sets)
    for _n, sid, inst, old, new in plan:
        _rec(sid, inst, old, new, 'pair_sync')
    json.dump(sets, open(SETS, 'w'), ensure_ascii=False)
    print('sets3.json обновлён (бэкап .bak-pairs)')


def _contracts_state_path() -> str:
    """Состояние шага между прогонами (сколько прогонов подряд что-то отложено) — рядом с банком, не в git."""
    return os.path.join(os.path.dirname(os.path.abspath(SETS)), 'contracts-state.json')


def _contracts_streak(left: int, apply: bool) -> int:
    """Сколько прогонов ПОДРЯД шаг что-то отложил или остановил (`left` > 0 в этом прогоне). Пишется только при --apply:
    сухой показ счёт не двигает. Нет файла или он не читается — счёт с нуля."""
    path = _contracts_state_path()
    try:
        prev = int(json.load(open(path, encoding='utf-8')).get('streak') or 0)
    except Exception:  # noqa: BLE001
        prev = 0
    streak = prev + 1 if left else 0
    if apply:
        try:
            json.dump({'streak': streak, 'left': left}, open(path, 'w', encoding='utf-8'))
        except Exception as e:  # noqa: BLE001 — без записи счёт «подряд» не копится, но молчать об этом нельзя
            print(f'WARN:contracts_state: состояние шага не записано ({type(e).__name__}: {str(e)[:80]})')
    return streak


def enforce_contracts(apply: bool = False, roles: tuple = ()) -> None:
    """ПОЧИНКА БАНКА ПОД КОНТРАКТЫ ПОДБОРА (25.08). Лечение месяцами подменяло товары мимо ворот
    сборки, и банк накопил негодные позиции: диван 110 см в комнате 15 м² (конверт слота 144–198),
    ковёр 120×120 под диван 195 (канон передних ножек требует ≥ диван+30). Симптомы в галерее —
    «ковра нет нигде» и заполняемость 14–15 % против 28 %.

    Проходим банк, для каждой роли со слотом проверяем `_slot_ok`; нарушение — ищем живую замену
    (`_live_candidates`), проходящую ворота; не нашли — снимаем роль и пишем явный `coverage_gap`
    (честная дыра лучше негодного товара).

    ТРИ ШАГА (T-20261119-89, Codex 19.11 `_intake/codex/2026-11-19-contracts-fuse-answer.md`; шаг 32 ночи стоял на предохранителе
    «110 из 126 комплектов» при 50 выбывших из 452 отдельных товаров — одна подушка стоит в 63 комплектах):
      ПЛАН      — что заменить и чем, без записи. Ненадёжная причина выбытия (как у лечения: `_dead_reasons` +
                  `heal_policy.suspicious`, напр. «карточка мертва») — позицию НЕ трогаем, WARN:contracts_deferred. Снятие
                  без замены, после которого у комплекта больше пробелов обязательного ядра (`bank_invariants.core_missing`:
                  диван, столик, носитель ТВ, пара кресел), — держим, WARN:contracts_core_held;
      ПОРЦИЯ    — товары по ВОЗРАСТАНИЮ охвата (число комплектов), пока объединение комплектов ≤ `MAX_CONTRACT_SETS_SHARE`;
                  остальные ждут следующего прогона. Товар, который ОДИН трогает больше этой доли, не применяется никогда
                  (авария «один товар выбросило из всех комплектов», инцидент 29.08) — WARN:contracts_fuse;
      ПРИМЕНЕНИЕ— предохранитель `heal_policy.contracts_allowed`: доля отдельных затронутых товаров (весь план, до порции),
                  комплекты порции, ядро без регрессии; отказ — файл и бэкап не трогаем. Два прогона подряд что-то
                  отложено — WARN:contracts_stuck (первой строкой: в дайджест refresh_daily идёт первая `WARN:`)."""
    import collections as _col
    import shutil
    from proportions import check as prop_check
    from item_function import subtype as _sub
    from heal_policy import (suspicious as _susp, trusted_archive_mids as _tam, contracts_allowed as _ca,
                             MAX_CONTRACT_SETS_SHARE as _MAXS)
    import bank_invariants as _bi
    _c_touched: set = set()
    _c_journal: list = []
    sets = json.load(open(SETS))
    alive = {key(r[0], r[1]) for r in _rows(
        "select e.shop_mid, e.external_id from product_enrichment e "
        "join products p using (shop_mid, external_id) "
        "where e.status='active' and p.in_stock and p.cat_role is not null") if len(r) >= 2}   # без роли — не живой (demo-05)
    _trusted = _tam()
    _all = [it for s in sets for it in (s.get('items') or {}).values()]
    _dead = _dead_reasons({(str(it.get('mid')), str(it.get('eid'))) for it in _all})
    total_skus = {key(it.get('mid'), it.get('eid')) for it in _all}
    _core_before = [set(_bi.core_missing(s)) for s in sets]
    plan: list = []               # решения без записи: {n, role, it, sku, kind: repl|drop, repl}
    _deferred: list = []          # (комплект, роль, причина): ненадёжная причина — ждёт проверки
    _core_held: list = []         # (комплект, роль, товар): снятие ухудшило бы ядро
    _gone: dict = _col.defaultdict(set)   # комплект → роли, уже снятые планом (для проверки ядра внутри одного комплекта)
    for n, s in enumerate(sets, 1):
        items = s.get('items') or {}
        for role in list(items):
            if roles and role not in roles:
                continue
            it = items[role]
            if _slot_ok(role, it, s, current=True):
                continue
            sku = key(it.get('mid'), it.get('eid'))
            _why = _dead.get(sku)
            if _why is not None and _susp(_why, it.get('mid'), _trusted):
                _deferred.append((n, role, _why))
                continue
            repl = None
            # кандидатов сортируем по БЛИЗОСТИ К ИДЕАЛУ СЛОТА, а не по стилю/цене: замена «первым
            # подошедшим» ставила в 15 м² угловой диван 235 см, и носитель ТВ переставал влезать
            # (8 сцен MEDIA_MISSING на первом прогоне 26.08)
            try:
                from slot_rules import slot_ideal as _si   # не compose2: его импорт исполняет сборку v2
                _ideal = _si(role, float(s.get('m2') or 0)) or 0
            except Exception:
                _ideal = 0
            _cands = _live_candidates(role, it, s.get('style'), alive,
                                      exclude={key(it['mid'], it['eid'])}, limit=60)
            if _ideal:
                _cands.sort(key=lambda c: abs((max(c.get('w') or 0, c.get('d') or 0)
                                               if role == 'ковёр' else (c.get('w') or 0)) - _ideal))
            for c in _cands:
                if not _slot_ok(role, c, s):
                    continue
                cand = _card(c, it)          # позиция целиком из нового товара (26.08)
                ctx = {'chosen': {r: v for r, v in items.items() if r != role}, 'wall': None,
                       'corner_sofa': 'углов' in str((items.get('диван') or {}).get('name', '')).lower()}
                ok, _b, _no = prop_check(role, cand, ctx, _sub(role, cand))
                if ok:
                    repl = cand
                    break
            if repl:
                plan.append(dict(n=n, role=role, it=it, sku=sku, kind='repl', repl=repl))
                continue
            # снятие без замены: ядро комплекта не должно ухудшиться (ноль регрессии обязательного ядра)
            _now = {r: v for r, v in items.items() if r not in _gone[n]}
            _aft = {r: v for r, v in _now.items() if r != role}
            if set(_bi.core_missing({'items': _aft, 'm2': s.get('m2')})) - set(_bi.core_missing({'items': _now, 'm2': s.get('m2')})):
                _core_held.append((n, role, sku))
                continue
            _gone[n].add(role)
            plan.append(dict(n=n, role=role, it=it, sku=sku, kind='drop', repl=None))

    # ПОРЦИЯ: товары по возрастанию охвата, пока объединение комплектов в пределе; один товар сверх предела — никогда
    by_sku: dict = _col.defaultdict(set)
    for a in plan:
        by_sku[a['sku']].add(a['n'])
    cap = _MAXS * len(sets)
    never = sorted(k for k, v in by_sku.items() if len(v) > cap)
    take: set = set()
    used: set = set()
    for k, v in sorted(by_sku.items(), key=lambda kv: (len(kv[1]), kv[0])):
        if k in never:
            continue
        if len(used | v) <= cap:
            take.add(k)
            used |= v
    postponed = sorted(k for k in by_sku if k not in take and k not in never)

    # ПРИМЕНЕНИЕ в памяти (в файл — только ниже, после предохранителя)
    fixed = dropped = 0
    for a in plan:
        if a['sku'] not in take:
            continue
        n, role, it, repl = a['n'], a['role'], a['it'], a['repl']
        s = sets[n - 1]
        items = s['items']
        if a['kind'] == 'repl':
            fixed += 1
            print(f'  сет {n}: {role} {it.get("w")}x{it.get("d")} «{it["name"][:28]}» → '
                  f'{repl.get("w")}x{repl.get("d")} «{repl["name"][:28]}»')
            if (repl.get('w'), repl.get('d')) != (it.get('w'), it.get('d')):
                s['_dims_changed'] = True
            items[role] = repl
            _c_touched.add(s.get('set_id') or n)
            _c_journal.append((s.get('set_id'), role, f"{it.get('mid')}:{it.get('eid')}",
                               f"{repl.get('mid')}:{repl.get('eid')}"))
        else:
            dropped += 1
            print(f'  сет {n}: {role} {it.get("w")}x{it.get("d")} вне контракта, замены нет → снят')
            items.pop(role, None)
            s['_dims_changed'] = True
            _c_touched.add(s.get('set_id') or n)
            _c_journal.append((s.get('set_id'), role, f"{it.get('mid')}:{it.get('eid')}", None))
            g = s.setdefault('gaps', [])
            msg = f'coverage_gap: {role} — нет живого SKU в конверте слота'
            if msg not in g:
                g.append(msg)
    # ПОСЛЕ ЗАМЕН — синхронизация экземпляров пары (та же функция, что у шага --sync-pairs)
    synced = len(sync_pairs(sets, apply))
    if synced:
        print(f'синхронизировано экземпляров пары: {synced}')
    # POD-КОМПЛЕКТ АТОМАРЕН (Z99, 21.12; Q5 свода №13, владелец №181 «пара без стола — зачем»): выше «столик 2» мог быть снят
    # по одному, а пара кресел 3/4 — остаться без стола. Неполный pod снимается целиком + явный gap (как у лечения, `heal`).
    from pod_atomic import normalize_pods as _norm_pods
    _pod_recs = _norm_pods(sets)
    for _r in _pod_recs:
        print(f'  сет {_r["n"]}: pod-комплект неполон → ' + (f'снят целиком {[x[0] for x in _r["removed"]]}' if _r['removed'] else 'нет pod — записан gap'))
    if _pod_recs:
        print(f'pod-комплектов приведено к целому: {len(_pod_recs)}')
    # АГРЕГАТЫ СЕТА ПОСЛЕ ЗАМЕН (26.08, замечание Codex): замена товара меняет и сумму комплекта,
    # и его площадь. Раньше `total` оставался от прежнего состава — витрина показывала цену,
    # которой уже нет. Габариты влияют на расстановку, поэтому сет с изменившимся размером
    # помечается `_relayout_pending`: пересчёт раскладки — дело солвера, а не этой починки.
    for s in sets:
        items = s.get('items') or {}
        if not items:
            continue
        tot = sum(int(v.get('price') or 0) * int(v.get('qty') or 1) for v in items.values())
        if tot and tot != s.get('total'):
            s['total'] = tot
        if s.pop('_dims_changed', False):
            s['_relayout_pending'] = True
    print(f'\nвне контракта: заменено {fixed}, снято {dropped}')
    _by_role = _col.Counter((a['role'], 'заменить' if a['kind'] == 'repl' else 'снять') for a in plan if a['sku'] in take)
    if _by_role:
        print('по ролям: ' + ', '.join(f'{r} — {k} {c}' for (r, k), c in sorted(_by_role.items())))
    _sets_post = set().union(*[by_sku[k] for k in postponed]) if postponed else set()
    if postponed:
        print(f'отложено порцией: {len(postponed)} товаров / {len(_sets_post - used)} комплектов сверх порции '
              f'(охват порции {len(used)} из {len(sets)} комплектов, предел {_MAXS:.0%}) — ждут следующего прогона')

    # ПРЕДОХРАНИТЕЛЬ: ширина — весь план (до порции), радиус — порция, ядро — итоговое состояние в памяти
    _core_regress = [i for i, s in enumerate(sets, 1) if set(_bi.core_missing(s)) - _core_before[i - 1]]
    _top = sorted(((k, len(v)) for k, v in by_sku.items()), key=lambda kv: -kv[1])
    ok_run, why = _ca(len(by_sku), len(total_skus), len(used), len(sets), core_regress=_core_regress, top=_top)
    _fuse_line = None
    if never:
        ok_run = False
        why = (f'товар(ы) {", ".join(never[:3])} в одиночку трогают больше {_MAXS:.0%} комплектов '
               f'({", ".join(str(len(by_sku[k])) for k in never[:3])} из {len(sets)}) — это авария «один товар выбит из всех '
               f'комплектов», а не лечение; такой товар автоматически не применяется')
    if not ok_run:
        _fuse_line = f'WARN:contracts_fuse: {why} — contracts НЕ применены'
    # слева — всё, что не сделано по ЛЮБОЙ причине: отложено порцией, держится по ядру, ненадёжная причина, остановка
    left = len(postponed) + len(never) + len(_core_held) + len(_deferred) + (len(by_sku) if _fuse_line else 0)
    streak = _contracts_streak(left, apply)
    # ПОРЯДОК WARN: в дайджест refresh_daily идёт ПЕРВАЯ строка `WARN:` шага — самое важное первым
    if streak >= 2:
        print(f'WARN:contracts_stuck: уже {streak} прогона подряд контракты что-то отложили или остановили '
              f'(порцией {len(postponed)} товаров, ядро {len(_core_held)} позиций, ненадёжная причина {len(_deferred)} позиций'
              f'{", остановка предохранителя" if _fuse_line else ""}) — нужна проверка человеком')
    if _fuse_line:
        # ОТКАЗ — WARN, не тихий return (conv-12 п.1): с 05.09 шаг 46 ночей писал `ok`, не применив ничего.
        print(_fuse_line)
    if _core_held:
        _ck = sorted({k for _n, _r, k in _core_held})
        print(f'WARN:contracts_core_held: снятие без замены ухудшило бы ядро комплекта — не тронуто {len(_core_held)} позиций '
              f'({len(_ck)} отдельных товаров, ждут замены в каталоге): ' + ', '.join(sorted({r for _n, r, _k in _core_held})))
    if _deferred:
        # молчаливых отказов нет (conv-12 п.1): отложенное — строкой WARN, refresh_daily переводит шаг в warn и в дайджест
        _skus_def = len({key(sets[n - 1]['items'][r]['mid'], sets[n - 1]['items'][r]['eid']) for n, r, _w in _deferred})
        _by = _col.Counter(w for _n, _r, w in _deferred)
        print(f'WARN:contracts_deferred: ненадёжная причина выбытия — не тронуто {len(_deferred)} позиций '
              f'({_skus_def} отдельных товаров), ждут проверки пробы/импорта; причины: '
              + ', '.join(f'{w} — {c}' for w, c in sorted(_by.items())))
    if apply and (fixed or dropped or _pod_recs) and not _fuse_line:
        # Журнал (Codex P1-8): contracts умел молча переписать ВСЕ 126 сетов — без записи в set_changes точечная
        # пересборка не узнала бы об этом, и сцены остались бы от старых составов. Без модуля предохранителя
        # писать нельзя — шаг падает (раньше `except` пропускал запись без проверки и журнала).
        from heal_policy import record as _rec
        shutil.copy(SETS, SETS + '.bak-contracts')   # бэкап — только перед реальной записью
        _ensure_ids(sets)          # новый сет обязан получить стабильный id сразу
        for sid, slot, old_sku, new_sku in _c_journal:
            _rec(sid, slot, old_sku, new_sku, 'contract_fail')
        for _r in _pod_recs:                 # снятые члены pod — тоже в журнал (после _ensure_ids: у сета уже есть стабильный id)
            _sid = sets[_r['n'] - 1].get('set_id')
            for _role, _sku in _r['removed']:
                _rec(_sid, _role, _sku, None, 'contract_fail')
        json.dump(sets, open(SETS, 'w'), ensure_ascii=False)
        print('sets3.json обновлён (бэкап .bak-contracts)')


def main() -> None:
    if '--enforce-contracts' in sys.argv:
        _r = ()
        if '--roles' in sys.argv:
            _r = tuple(sys.argv[sys.argv.index('--roles') + 1].split(','))
        enforce_contracts('--apply' in sys.argv, roles=_r)
    elif '--sync-pairs' in sys.argv:
        pairs_step('--apply' in sys.argv)
    elif '--refresh' in sys.argv:
        refresh('--apply' in sys.argv)
    elif '--heal' in sys.argv:
        heal('--apply' in sys.argv)
    elif '--index' in sys.argv:
        build()
    elif '--check' in sys.argv:
        check()
    elif '--why' in sys.argv:
        i = sys.argv.index('--why')
        why(sys.argv[i + 1], sys.argv[i + 2])
    else:
        print(__doc__)
    _warn_gate_errors()


def _warn_gate_errors() -> None:
    """Сбои проверок в воротах слота — строкой WARN (статус шага refresh_daily — warn)."""
    if _GATE_ERRORS:
        n = sum(_GATE_ERRORS.values())
        kinds = ', '.join(f'{k}×{v}' for k, v in sorted(_GATE_ERRORS.items()))
        print(f'WARN:slot_gate: проверки ворот слота упали {n} раз ({kinds}) — кандидаты отклонены')


def _selftest() -> int:
    """Тай-брейкер меша: проверяем, что он не ухудшает подбор по стилю."""
    cases = [
        ('обычный проход пускает всех', (0, 3, False), True),
        ('строгий проход: равен лучшему — пускаем', (3, 3, True), True),
        ('строгий проход: хуже лучшего — не пускаем', (1, 3, True), False),
        ('строгий проход: лучше лучшего (не бывает, но безопасно)', (3, 2, True), True),
        ('ступень кандидата неизвестна — не штрафуем', (None, 3, True), True),
        ('лучшая ступень неизвестна — судить нечем', (1, None, True), True),
    ]
    bad = 0
    for title, (step, best, strict), want in cases:
        got = mesh_tiebreak_ok(step, best, strict)
        if got is not want:
            bad += 1
            print(f'  FAIL {title}: получили {got}, ждали {want}')
    bad += _selftest_pendant()
    print(f'sets_incremental selftest: случаев {len(cases) + 6}, ошибок {bad}')
    return 1 if bad else 0


def _selftest_pendant() -> int:
    """ВЫЛЕТ ПОДВЕСА В ЛЕЧЕНИИ (catalog-holes-bank Н2в): ворота замены — те же, что у сборки. Внешние проверки `_slot_ok`
    подменены заглушками «годно», каталог — словарём; путь лечения/освежения/контрактов зовёт `_slot_ok` для кандидата
    (по умолчанию `current=False`), проверка уже стоящей позиции контрактами — с `current=True` (не выселяем)."""
    import types
    cat = {('1', 'short'): {'state': 'available', 'h': 45.0, 'w': 60, 'dia': 60},
           ('1', 'long'): {'state': 'available', 'h': 120.0, 'w': 60, 'dia': 60},
           ('1', 'susp'): {'state': 'available', 'h': None, 'dia': 60, 'h_src': 'param-suspension', 'h_cm': '230.0'},
           ('1', 'adj'): {'state': 'available', 'h': None, 'dia': 60, 'adj': 'Да'},
           ('1', 'sofa'): {'state': 'available', 'h': 120.0, 'w': 200, 'd': 90},
           ('1', 'range'): {'state': 'available', 'h': 36.0, 'w': 60, 'dia': 60, 'adj': 'да', 'drop_min': '36.0'}}
    stub = {'unfit': types.SimpleNamespace(unfit=lambda *a, **k: False),
            'slot_contract': types.SimpleNamespace(photo_ok=lambda *a, **k: True),
            'slot_rules': types.SimpleNamespace(slot_ideal=lambda *a, **k: None, slot_envelopes=lambda: {}),
            'img_alive': types.SimpleNamespace(alive_now=lambda u: True),
            'mesh_gate': types.SimpleNamespace(verdict_for_photo=lambda *a, **k: None),
            'catalog_media': types.SimpleNamespace(media=lambda mid, eid: cat.get((str(mid), str(eid)))),
            'mesh_ready': types.SimpleNamespace(gate_active=lambda: False, mesh_ready=lambda s: True)}
    saved = {k: sys.modules.get(k) for k in stub}
    sys.modules.update(stub)
    bad = 0
    try:
        c = lambda e: {'mid': 1, 'eid': e, 'img': 'i', 'name': e}  # noqa: E731
        S = {'m2': 20}
        for title, got, want in (
                ('замена: люстра 45 см — годна', _slot_ok('люстра', c('short'), S), True),
                ('замена: люстра 120 см (> 60) — нет (лечение, освежение, контракты)', _slot_ok('люстра', c('long'), S), False),
                ('замена: подвес «suspension» 230 см — нет', _slot_ok('люстра', c('susp'), S), False),
                ('замена: регулируемый без высоты — нет', _slot_ok('люстра', c('adj'), S), False),
                ('замена: диапазон «36/136» (минимальная подвеска 36) — годна', _slot_ok('люстра', c('range'), S), True),
                ('уже стоящая длинная люстра (контракты, current=True) — не выселяем',
                 _slot_ok('люстра', c('long'), S, current=True), True),
                ('другие роли гейт не трогает (диван h 120)', _slot_ok('диван', c('sofa'), S), True)):
            if got is not want:
                bad += 1
                print(f'  FAIL {title}: получили {got}, ждали {want}')
        import inspect
        src = inspect.getsource(enforce_contracts)
        if src.count('current=True') != 1 or '_slot_ok(role, it, s, current=True)' not in src:
            bad += 1
            print('  FAIL контракты: current=True — только у проверки уже стоящей позиции, кандидаты — без него')
        for fn in (refresh, heal):
            if 'current=True' in inspect.getsource(fn):
                bad += 1
                print(f'  FAIL {fn.__name__}: замена обязана проходить гейт вылета (current=True запрещён)')
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return bad


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        sys.exit(_selftest())
    main()
