#!/usr/bin/env python3
"""T-try-P4-ploshchad: площадь квартиры от ЧЕЛОВЕКА → сторож П4 (план `try-skvoznoy-02`, слово владельца TG 2176 «все задачи /try 80 %+ закрыть»).

Зачем. Сторож снимка (`storozh.listing_total`) берёт площадь квартиры ТОЛЬКО из `plans/<лист>/listing.json → obyavlenie.dlya_llm` регуляркой `общая\\s*([\\d,\\.]+)`.
После С1 (557813de1) на /try агенту отдаётся лишь объявление по ссылке (`Ctx.obyavlenie`, сейчас пусто → «no listing text…»), поэтому П4 (площадь плана ↔ площадь
квартиры) на живом /try молчала всегда (на 243 листах 230/243, 13 расхождений — все П4). Снимок править нельзя; правило — одно место сборки строки «общая N м²»
и один порядок источников.

Порядок (первое найденное; число — только в пределах `listing.AREA_MIN_M2…AREA_MAX_M2`):
  1. таблица комнат, подтверждённая человеком на «Далее» (`<задание>/komnaty.json → obshchaya.ploshchad`): правка руками (`src='ruki'`) → слова человека (`person`);
     клетка «план» (`src='plan'`, число с самого листа) НЕ берётся — сторожу сравнивать план с самим собой нечем (решение директора 29.11);
  2. объявление по ссылке Этажей (С2): число в клетке таблицы (`listing`) → иначе `listing.total_area(Ctx.obyavlenie)`;
  3. свободный текст человека (`Ctx.listing_text`): `listing.total_area`;
  нет ничего → П4 молчит; причина в записи шагов: «площади от человека нет»; на листе площадь есть, а человек её не называл — «площадь только с листа - от человека нет».

Вход агента НЕ меняется: строка кладётся в `listing.json` ПОСЛЕ агента (вызов — из `try_polnyj.step`, перед полным путём сторожа), прежний `dlya_llm` агента
сохраняется рядом ключом `dlya_llm_agent`. Источник и причина — `ploshchad_p4` в `itog.json` и `guard.json` (оба копируются в фактуру задания, `try_trace.faktura`).
Ничего не удаляет; сбой записи не роняет задание (П4 просто молчит, причина — в `ploshchad_p4`)."""
from __future__ import annotations

import json
import os
from pathlib import Path

NET_OT_CHELOVEKA = 'площади от человека нет'
TOLKO_S_LISTA = 'площадь только с листа - от человека нет'
KEY = 'ploshchad_p4'
AGENT_KEY = 'dlya_llm_agent'

IST_RUKI = 'таблица комнат: правка человека'
IST_SLOVA = 'таблица комнат: слова человека'
IST_TABLICA_OB = 'таблица комнат: объявление по ссылке'
IST_OB = 'объявление по ссылке'
IST_TEKST = 'текст человека'


def _dop(v) -> bool:
    import listing
    return isinstance(v, (int, float)) and not isinstance(v, bool) and listing.AREA_MIN_M2 <= float(v) <= listing.AREA_MAX_M2


def _iz_teksta(text: str) -> float | None:
    import listing
    t = listing.total_area(text or '')
    return float(t['m2']) if t and _dop(float(t['m2'])) else None


def _iz_polya_ssylki(text: str) -> float | None:
    """Объявление по ссылке (С2) приходит строкой-выжимкой `etagi_obyavlenie.dlya_llm`: «комнат 2; общая 62,6 м²; жилая 40 м²; кухня 9 м²» — части через «; ».
    Берём часть «общая …» (жилую и кухню `total_area` по целой строке не различил бы); числа разбирает тот же `listing.total_area`."""
    for part in (text or '').split(';'):
        part = part.strip()
        if part.lower().startswith('общая ') and len(part) > 6:
            return _iz_teksta(part)
    return None


def stroka_p4(m2: float) -> str:
    """Единственное место сборки: «общая 62,6 м²» (запятая, без хвостовых нулей) — формат стенда, его читает регулярка сторожа."""
    s = ('%.2f' % float(m2)).rstrip('0').rstrip('.')
    return 'общая %s м²' % s.replace('.', ',')


def ploshchad_p4(tab: dict | None, obyavlenie: str = '', person_text: str = '') -> dict:
    """→ {'m2': float|None, 'istochnik': str|None, 'pochemu': str|None}. `tab` — `komnaty.json` задания (или None)."""
    cell = ((tab or {}).get('obshchaya') or {}).get('ploshchad') if isinstance(tab, dict) else None
    cell = cell if isinstance(cell, dict) else {}
    tolko_plan = cell.get('src') == 'plan' or cell.get('plan') is not None           # на листе число есть — а человек площадь не называл (или убрал)
    stert = False
    if cell.get('src') == 'ruki':                                   # слово человека в клетке — подтверждено; стёр значение — площади нет, ниже не идём
        if _dop(cell.get('znach')):
            return {'m2': float(cell['znach']), 'istochnik': IST_RUKI, 'pochemu': None}
        stert = True
    if not stert:
        if _dop(cell.get('person')):
            return {'m2': float(cell['person']), 'istochnik': IST_SLOVA, 'pochemu': None}
        if _dop(cell.get('listing')):
            return {'m2': float(cell['listing']), 'istochnik': IST_TABLICA_OB, 'pochemu': None}
        v = _iz_polya_ssylki(obyavlenie)
        v = _iz_teksta(obyavlenie) if v is None else v
        if v is not None:
            return {'m2': v, 'istochnik': IST_OB, 'pochemu': None}
        v = _iz_teksta(person_text)
        if v is not None:
            return {'m2': v, 'istochnik': IST_TEKST, 'pochemu': None}
    return {'m2': None, 'istochnik': None, 'pochemu': TOLKO_S_LISTA if tolko_plan else NET_OT_CHELOVEKA}


def _load(p: Path):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def podgotovit(ctx) -> dict:
    """Перед полным путём сторожа: источник площади → строка в `plans/<лист>/listing.json`. Ничего не бросает. → ploshchad_p4 (m2, istochnik, pochemu, zapisano)."""
    try:
        tab = _load(Path(ctx.wd) / 'komnaty.json')
        res = ploshchad_p4(tab if isinstance(tab, dict) else None, getattr(ctx, 'obyavlenie', '') or '', getattr(ctx, 'listing_text', '') or '')
    except Exception as e:  # noqa: BLE001 — сбой разбора не роняет задание: П4 молчит, причина в записи
        return {'m2': None, 'istochnik': None, 'pochemu': f'{NET_OT_CHELOVEKA} (сбой разбора: {type(e).__name__}: {str(e)[:100]})', 'zapisano': False}
    res['zapisano'] = False
    if res['m2'] is None:
        return res
    p = Path(ctx.plans) / ctx.sid / 'listing.json'
    try:
        d = _load(p) or {}
        ob = d.get('obyavlenie') if isinstance(d.get('obyavlenie'), dict) else {}
        agent = ob.get(AGENT_KEY) if AGENT_KEY in ob else (ob.get('dlya_llm') or '')       # повторный вызов — исходный текст агента, не нашу прежнюю строку
        s = stroka_p4(res['m2'])
        ob[AGENT_KEY] = agent
        ob['dlya_llm'] = s if not agent or _no_listing(agent) else s + '; ' + agent         # наша строка — ПЕРВОЙ: регулярка сторожа берёт первое «общая N»
        d['obyavlenie'] = ob
        tmp = p.with_name('.listing.json.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, p)
        res['zapisano'] = True
    except OSError as e:
        res['pochemu'] = f'{NET_OT_CHELOVEKA} (запись не удалась: {e})'
        res['m2'], res['istochnik'] = None, None
    return res


def _no_listing(text: str) -> bool:
    """Заглушка агента «объявления нет» (`try_etazhi.NO_LISTING`) — к нашей строке не приклеиваем (try_etazhi сюда не импортируем: он запускается как __main__)."""
    return text.startswith('no listing text was provided')


def zapisat(opus, itog: dict, res: dict) -> None:
    """Источник площади — в `itog.json` (`<opus>/polnyj/`) и `guard.json` (`<opus>/`) ключом ploshchad_p4; сбой записи не роняет."""
    opus = Path(opus)
    zap = {k: res.get(k) for k in ('m2', 'istochnik', 'pochemu')}
    itog[KEY] = zap
    for p in (opus / 'polnyj' / 'itog.json', opus / 'guard.json'):
        try:
            d = _load(p)
            if isinstance(d, dict):
                d[KEY] = zap
                tmp = p.with_name('.' + p.name + '.tmp')
                tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
                os.replace(tmp, p)
        except OSError:
            pass
