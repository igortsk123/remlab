"""Z182-n4 п.2 · «машины Azure по нагрузке»: раз в час (в том же обходе снимка расхода) читает загрузку процессора каждой РАБОТАЮЩЕЙ виртуальной машины за сутки
и делает вывод для экрана «📊 Статистика»: «простаивает → можно меньше» / «не справляется → больше» / «в норме» — с ценой. Размер НЕ меняет, ничего не пишет в Azure (только GET метрик).
Цель владельца (celi-napr6): «машины Azure — по нагрузке: простаивают — уменьшить, не справляются — увеличить»; решение о смене размера — за владельцем/директором.

Как считаем. Один запрос на машину: метрика `Percentage CPU`, 24 часа, шаг 15 минут, `Average,Maximum` (до 96 точек). Машина в этот час выключена — точки нет (в расчёт не идёт).
Вывод только если точек не меньше МИН_ТОЧЕК (12 часов работы); иначе «данных мало» — вывода нет, не «норма».
  • «не справляется»: 95-й процентиль среднего за 15 минут ≥ 85 % ИЛИ не меньше четверти интервалов с средним ≥ 90 %;
  • «простаивает»: 95-й процентиль ≤ 25 % И пик (максимум за 15 минут) ≤ 50 % — после уменьшения на ступень (вдвое меньше ядер) загрузка вырастет вдвое и останется в пределах 50 % / 100 %;
  • иначе «в норме».
Ступени — размеры одного семейства из таблицы цен сторожа (`CPU_RAZMERY`: D8 → D16 → D32); у другого размера цены нет — только загрузка, без «меньше/больше».
Смотрим ТОЛЬКО процессор: память, диск и сеть не учитываются — вывод это подсказка, а не приказ (так и написано на экране)."""
from __future__ import annotations

import math
import re
import urllib.parse
from datetime import datetime, timedelta, timezone

ARM_API_METRIK = '2018-01-01'
SHAG = 'PT15M'
TOCHEK_V_SUTKAH = 96
MIN_TOCHEK = 48                   # 12 часов работы машины в сутках
NE_SPRAVLYAETSYA_P95 = 85.0       # % среднего за 15 минут
NE_SPRAVLYAETSYA_DOLYA = 0.25     # доля интервалов со средним >= ВЫСОКАЯ
VYSOKAYA = 90.0
PROSTOJ_P95 = 25.0
PROSTOJ_PIK = 50.0
MAKS_MASHIN = 12                  # больше машин не читаем (запросы к Azure): остальные — «не смотрел»

_RAZMER = re.compile(r'^Standard_D(\d+)as_v5$')


def percentil(xs: list[float], p: float) -> float:
    """Ближайший ранг: p в процентах."""
    s = sorted(xs)
    return s[max(0, min(len(s) - 1, math.ceil(p / 100.0 * len(s)) - 1))]


def yadra(razmer: str | None) -> int | None:
    m = _RAZMER.match(razmer or '')
    return int(m.group(1)) if m else None


def lestnitsa(cena: dict) -> list[str]:
    """Размеры из таблицы цен, у которых есть число ядер, — по возрастанию."""
    return sorted((k for k in cena if yadra(k)), key=lambda k: yadra(k))


def razbor(tochki: list[dict]) -> dict:
    """tochki — как в ответе метрик: {'average':…, 'maximum':…} (пустые точки пропускаем). Нет данных → n = 0."""
    sr = [float(p['average']) for p in tochki if p.get('average') is not None]
    mx = [float(p['maximum']) for p in tochki if p.get('maximum') is not None]
    if not sr:
        return {'n': 0}
    return {'n': len(sr), 'sred': round(sum(sr) / len(sr), 1), 'p95': round(percentil(sr, 95), 1), 'pik': round(max(mx or sr), 1),
            'dolya_vysokoj': round(sum(1 for x in sr if x >= VYSOKAYA) / len(sr), 2)}


def vyvod(st: dict, razmer: str | None, cena: dict) -> dict:
    """Чистое решение по разбору `st` и размеру. Возврат: {'vyvod': prostoj|ne_spravlyaetsya|norma|malo, 'cel': размер или None, цены}."""
    if st.get('n', 0) < MIN_TOCHEK:
        return {'vyvod': 'malo', 'cel': None}
    if st['p95'] >= NE_SPRAVLYAETSYA_P95 or st['dolya_vysokoj'] >= NE_SPRAVLYAETSYA_DOLYA:
        v = 'ne_spravlyaetsya'
    elif st['p95'] <= PROSTOJ_P95 and st['pik'] <= PROSTOJ_PIK:
        v = 'prostoj'
    else:
        v = 'norma'
    cel = None
    lest = lestnitsa(cena)
    if v != 'norma' and razmer in lest:
        i = lest.index(razmer) + (1 if v == 'ne_spravlyaetsya' else -1)
        cel = lest[i] if 0 <= i < len(lest) else None
    return {'vyvod': v, 'cel': cel}


def ocenit(imya: str, razmer: str | None, st: dict, cena: dict) -> dict:
    """Запись для снимка: загрузка + вывод + цены (долл./час и в сутки при работе круглые сутки). Цены — только если размер в таблице."""
    z = {'imya': imya, 'razmer': razmer or '', 'yadra': yadra(razmer)}
    z.update({k: st[k] for k in ('n', 'sred', 'p95', 'pik', 'dolya_vysokoj') if k in st})
    if st.get('n', 0) == 0:
        z['vyvod'] = 'net'
        return z
    z.update(vyvod(st, razmer, cena))
    z['usd_chas'] = cena.get(razmer or '')
    if z.get('cel'):
        z['usd_chas_cel'] = cena.get(z['cel'])
        if z['usd_chas'] is not None and z['usd_chas_cel'] is not None:
            z['raznica_usd_sutki'] = round((z['usd_chas_cel'] - z['usd_chas']) * 24, 2)   # меньше нуля — экономия
    return z


def url(id_: str, now: datetime) -> str:
    t = lambda d: d.strftime('%Y-%m-%dT%H:%M:%SZ')  # noqa: E731
    q = urllib.parse.urlencode({'api-version': ARM_API_METRIK, 'metricnames': 'Percentage CPU', 'interval': SHAG, 'aggregation': 'Average,Maximum',
                                'timespan': f'{t(now - timedelta(hours=24))}/{t(now)}'})
    return f'{id_}/providers/microsoft.insights/metrics?{q}'


def tochki_iz_otveta(d: dict) -> list[dict]:
    try:
        return list(((d.get('value') or [{}])[0].get('timeseries') or [{}])[0].get('data') or [])
    except (AttributeError, IndexError, TypeError):
        return []


def sobrat(az, arm: str, resursy: list[dict], now: datetime, cena: dict, rabotaet) -> list[dict]:
    """По каждой работающей ВМ — одна запись. `rabotaet(r)` — истина, если машина идёт сейчас (разряд «работает»). Ошибка чтения одной машины не роняет остальные: vyvod = 'net'."""
    itog = []
    vm = [r for r in resursy if r.get('type') == 'microsoft.compute/virtualmachines' and rabotaet(r)]
    for r in vm[:MAKS_MASHIN]:
        imya = r.get('name') or '?'
        try:
            st_http, d = az.zapros('GET', arm, url(r['id'], now.astimezone(timezone.utc)))
        except Exception:  # noqa: BLE001 — сеть/429 по одной машине: честное «нет данных», не молчание
            st_http, d = 0, {}
        z = ocenit(imya, r.get('razmer'), razbor(tochki_iz_otveta(d)) if st_http == 200 else {'n': 0}, cena)
        if st_http != 200:
            z['oshibka'] = f'HTTP {st_http}' if st_http else 'нет ответа'
        itog.append(z)
    for r in vm[MAKS_MASHIN:]:
        itog.append({'imya': r.get('name') or '?', 'razmer': r.get('razmer') or '', 'vyvod': 'ne_smotrel'})
    return itog
