#!/usr/bin/env python3
"""Z231 (директор; совет Astra 29.12; слово владельца TG 870/872): неполный фид — не повод останавливать каталог и цепочку.

ВЛАДЕЛЕЦ: «hoff и ЛЮБОЙ неполный фид — берём сразу всё, что читается (это обновление); товары, которых нет в сегодняшнем файле, НЕ удаляем из каталога;
карантин по «файл тоньше» для этого случая снять; кнопки «Принять всё равно» не будет». Поэтому ЗДЕСЬ НЕТ ни «принять всё равно», ни FORCE_SHRINK-защит.

Три РЕЖИМА магазина на сегодня (`opredelit_rezhim`):
  ПОЛНЫЙ        — файл читается и по размеру в норме: как обычно.
  ЧАСТИЧНЫЙ     — файл читается, но принято < 90 % основы (Z313: было 70 %; решение a5/Astra 29.12 — защита отсутствующих на 71–89 %): читаемые товары обновляем и парсим дальше; НЕ вошедшие в файл НЕ снимаем, НЕ архивируем,
                  цену, наличие и статус не трогаем (дата последнего появления и дни отсутствия — по `last_seen`; давность данных видна).
  ПОВРЕЖДЁННЫЙ  — ноль читаемых; доля читаемых ушла от своей обычной (разбор/формат сломан); id в файле не те; массовая смена артикулов / цен / категорий;
                  обвал цен/фото. Магазин ПРОПУСКАЕМ (остаётся вчерашний состав), остальные идут. Пустой и устаревший файл load3 ловит раньше («ФИД … ПРОПУЩЕН»).
Цепочку останавливает ОБЩАЯ ошибка: повреждены сразу много магазинов / большая доля каталога, чужой код WARN, нет/битый/старый итог load3.

ТРИ РУБИЛЬНИКА (`rules/karantin-pravila.json`), все ВЫКЛЮЧЕНЫ по умолчанию; любая ошибка чтения правил = всё выключено = как раньше:
  `chastichnyj_fajl.vklyucheno`      — режимы выше + гейт цепочки пропускает WARN `partial` / `povrezhden` / `chastichnyj_dolgo` (включает директор);
  `ne_snimat_po_otsutstviyu.vklyucheno` — запрет автоснятия/архива/скрытия по отсутствию в фиде (load3, room_catalog, hall_catalog); только предупреждение
                                         `otsutstvie_7d` через 7 суток (Astra: снимать по явному подтверждению магазина);
                                         САМО предупреждение `otsutstvie_7d` от этого рубильника НЕ зависит (Z4247): load3 считает его всегда,
                                         гейт его пропускает при любых рубильниках, строка идёт в утреннюю сводку (`DIGEST:!`);
  `vklyucheno`                       — карантин магазина ≠ остановка цепочки для старых причин (`shrink`, `unknown_category` в лимите).
Пока все выключены: load3 / refresh_daily как раньше (любой WARN → стоп), load3 только пишет `load3-itog.json` (наблюдение).

Модуль чистый: к базе не обращается и ничего в неё не пишет (чтение базы — в load3, он передаёт сюда готовые данные).

  python3 tools/scout/karantin.py gate <итог load3: ok|warn|FAIL> --log <вывод load3> --start <epoch старта load3>   # rc 0 — цепочка идёт, 1 — стоп
  python3 tools/scout/karantin.py status
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import statistics
import sys
import time
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
RULES_PATH = os.environ.get('SCOUT_KARANTIN_RULES') or os.path.join(HERE, 'rules', 'karantin-pravila.json')
ITOG_PATH = os.environ.get('SCOUT_LOAD3_ITOG') or os.path.join(HERE, 'load3-itog.json')
OCHERED_PATH = os.environ.get('SCOUT_KATEGORII_OCHERED') or os.path.join(HERE, 'kategorii-ochered.json')

# Значения по умолчанию = значения в файле правил (файл главнее; тут — чтобы битый/неполный файл не давал «ничего не проверять»).
DEFAULTS = {
    'vklyucheno': False,
    'cepochka': {
        'dopustimye_warn': ['shrink', 'unknown_category'],
        'max_magazinov_v_karantine': 2,            # повреждено/в карантине больше магазинов = общая ошибка, цепочка стоит
        'max_dolya_aktivnyh_v_karantine': 0.5,
    },
    'kategorii': {'max_novyh_id': 20, 'max_offerov': 100, 'max_id_na_magazin': 20},
    'chastichnyj_fajl': {
        'vklyucheno': False,
        'shrink_ratio': 0.9,                       # принято < 90 % основы — файл «частичный» (Z313; у старого карантина load3.SHRINK_RATIO остаётся 0,7 — он при выключенном рубильнике)
        'max_otklonenie_dolya_otseva': 0.05,       # |принято/в файле − своя медиана| ≤ 0,05: журнал, 1 097 ok-прогонов, 10 магазинов: p95 = 0,0086, единственный выброс 0,54
        'min_dolya_ot_osnovy': 0.2,                # принято < 20 % основы — почти пустой файл, не «частичный»
        'min_dolya_obshchih_ot_prinyatogo': 0.5,   # общих с каталогом id < 50 % принятого — id в файле не те (сдвиг/смена схемы)
        'max_smena_artikula': 0.05, 'min_dolya_s_artikulom': 0.5,
        'max_dolya_izmenivshih_cenu': 0.20, 'poroga_izmeneniya_ceny': 0.5,      # у > 20 % общих цена сменилась больше чем на 50 %
        'max_smena_kategorii': 0.10,
        'max_padenie_ceny_foto': 0.10,
        'predupredit_posle_dnej_podryad': 7,       # частичный файл N дней подряд — предупреждение (не стоп); основа при этом не падает
    },
    'ne_snimat_po_otsutstviyu': {'vklyucheno': False, 'predupredit_posle_dnej': 7},
    'komnaty_po_itogu': {'vklyucheno': False},     # Z365: комнаты пропускают магазины из итога load3 (partial/karantin); ВЫКЛ, вpoleает директор
}
FLAGI = ('chastichnyj_fajl', 'ne_snimat_po_otsutstviyu', 'komnaty_po_itogu')

OK, FAIL, NET = 'ok', 'FAIL', 'net_dannyh'
POLNYJ, CHASTICHNYJ, POVREZHDENNYJ = 'polnyj', 'chastichnyj', 'povrezhdennyj'


# ----------------------------------------------------------------------------------------------------------------------------- правила
def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k.startswith('_'):
            continue
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_rules(path: str | None = None) -> dict:
    """Файл правил → словарь (значения по умолчанию + файл). Нет файла/битый/не словарь → по умолчанию, всё выключено, `_oshibka` — причина.
    Включает только настоящее `true`: строка «true», 1 — выключено."""
    p = path or RULES_PATH
    try:
        with open(p, encoding='utf-8') as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            raise ValueError('корень не словарь')
    except (OSError, ValueError) as e:
        r = copy.deepcopy(DEFAULTS)
        r['_oshibka'] = f'{type(e).__name__}: {str(e)[:80]}'
        return r
    r = _merge(DEFAULTS, raw)
    for k, v in DEFAULTS.items():                       # блок правил испорчен (строка вместо словаря) — берём значения по умолчанию
        if isinstance(v, dict) and not isinstance(r.get(k), dict):
            r[k] = copy.deepcopy(v)
    r['vklyucheno'] = raw.get('vklyucheno') is True
    for blok in FLAGI:
        sirye = raw.get(blok)
        r[blok]['vklyucheno'] = isinstance(sirye, dict) and sirye.get('vklyucheno') is True
    return r


def vklyucheno(rules: dict | None = None) -> bool:
    return (rules or load_rules()).get('vklyucheno') is True


def chastichnyj_vklyuchen(rules: dict | None = None) -> bool:
    return ((rules or load_rules()).get('chastichnyj_fajl') or {}).get('vklyucheno') is True


def porog_propuska(svoj: float, rules: dict | None = None) -> float:
    """Порог «магазин похудел — не трогаю» для каталогов комнат (room_catalog, hall_catalog; свой `shrink_ratio` в bedroom-/hall-roles.json, срез комнаты).
    Рубильник «частичный файл» выключен — прежний `svoj` (поведение не меняется). Включён — не ниже `chastichnyj_fajl.shrink_ratio` (Z324, a9 Z317: load3 считал
    файл на 75 % частичным, а комнаты при 0,7 тот же магазин брали и прятали пропавших за один прогон). Любая ошибка чтения правил — `svoj`."""
    try:
        r = rules or load_rules()
        if (r.get('chastichnyj_fajl') or {}).get('vklyucheno') is not True:
            return svoj
        return max(svoj, float(r['chastichnyj_fajl']['shrink_ratio']))
    except Exception:  # noqa: BLE001
        return svoj


def ne_snimat_vklyucheno(rules: dict | None = None) -> bool:
    """Запрет автоснятия/архива/скрытия по отсутствию в фиде. Любая ошибка чтения правил = выключено (как раньше)."""
    try:
        return ((rules or load_rules()).get('ne_snimat_po_otsutstviyu') or {}).get('vklyucheno') is True
    except Exception:  # noqa: BLE001
        return False


def komnaty_po_itogu_vklyucheno(rules: dict | None = None) -> bool:
    """Z365: комнаты (room_catalog, hall_catalog) берут итог load3 как ещё одно основание «магазин не трогаю». Любая ошибка = выpoleено (как раньше)."""
    try:
        return ((rules or load_rules()).get('komnaty_po_itogu') or {}).get('vklyucheno') is True
    except Exception:  # noqa: BLE001
        return False


def magaziny_pod_zashchitoj(itog: dict | None = None, segodnya: str | None = None, rules: dict | None = None, path: str | None = None) -> set:
    """Z365 (план Z364 a5w2): mid магазинов из СЕГОДНЯШНЕГО итога load3 (`karantin[]` — повреждённые/в карантине, `chastichnye[]` — частичные).
    Комнаты не трогают их товары и не растят `missing_runs` — так же, как при `shrunk`. Рубильник `komnaty_po_itogu` выpoleен (по умолчанию), итога нет/битый,
    вчерашний или чужой (`data` ≠ сегодня), поле не список, любая ошибка — пустое множество = поведение прежнее (закрыто в сторону «как раньше»)."""
    try:
        if not komnaty_po_itogu_vklyucheno(rules):
            return set()
        if itog is None:
            itog = prochitat_itog(path)
        if not isinstance(itog, dict) or itog.get('data') != (segodnya or time.strftime('%Y-%m-%d')):
            return set()
        out: set = set()
        for pole in ('karantin', 'chastichnye'):
            spisok = itog.get(pole)
            if not isinstance(spisok, list):
                continue
            for x in spisok:
                try:
                    if isinstance(x, dict) and not isinstance(x.get('mid'), bool):
                        out.add(int(x['mid']))
                except (KeyError, TypeError, ValueError):
                    continue
        return out
    except Exception:  # noqa: BLE001
        return set()


# ----------------------------------------------------------------------------------------------------------------------------- состав
@dataclass
class Sostav:
    """Состав магазина за один день (то, что нужно проверкам). Всё — словари по id оффера (строка)."""
    ids: frozenset = frozenset()
    razdel: dict = field(default_factory=dict)       # id → раздел (первые 2 уровня пути категории)
    artikul: dict = field(default_factory=dict)      # id → артикул или None
    cena: dict = field(default_factory=dict)         # id → есть ли цена
    cena_znach: dict = field(default_factory=dict)   # id → цена числом или None
    foto: dict = field(default_factory=dict)         # id → есть ли фото
    kat: dict = field(default_factory=dict)          # id → id категории магазина


def razdel_of(path: str | None, urovnej: int = 2) -> str:
    p = (path or '').strip()
    if not p:
        return '(нет категории)'
    return ' / '.join(x.strip() for x in p.split(' / ')[:urovnej])


def chislo(x) -> float | None:
    try:
        v = float(str(x).replace(',', '.').strip())
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


@dataclass
class Rez:
    kod: str          # ПВ-…
    status: str       # ok | FAIL | net_dannyh
    tekst: str
    chisla: dict = field(default_factory=dict)


def _dolya(rows, f) -> float | None:
    rows = list(rows)
    return None if not rows else sum(1 for r in rows if f(r)) / len(rows)


def mediana_otseva(pary: list[tuple[int, int]]) -> float | None:
    """Обычная доля читаемых: медиана accepted/raw по прошлым успешным прогонам магазина (список (raw, accepted), СВЕЖИЕ ПЕРВЫМИ). Мало данных (< 5) — None.
    Магазин сменил режим насовсем (был нечитаемый → стал читаемый, как mid 109882 с 05.12: 111 прогонов с 0, потом 1887) — медиана месяц держится на старом.
    Два свежих успешных прогона совпадают между собой (±0,01), но не с медианой → норма = свежая доля. Повреждённые/частичные прогоны в `ok` не попадают."""
    xs = [a / r for r, a in pary if r and r > 0 and a is not None]
    if len(xs) < 5:
        return None
    med = float(statistics.median(xs))
    if abs(xs[0] - med) > 0.05 and abs(xs[0] - xs[1]) <= 0.01:
        return float(xs[0])
    return med


def podryad_chastichnyh(verdikty_novye_pervye: list[str]) -> int:
    """Сколько прогонов подряд (с самого свежего) магазин шёл частичным файлом."""
    n = 0
    for v in verdikty_novye_pervye:
        if v != 'partial':
            break
        n += 1
    return n


# ----------------------------------------------------------------------------------------------------------------------------- режим магазина
def proverki_povrezhdeniya(acc: int, raw: int, osnova_n: int | None, otsev_med: float | None, vchera: Sostav, segodnya: Sostav, r: dict) -> list[Rez]:
    """Признаки ПОВРЕЖДЁННОГО файла (не «похудевшего»). «Нет данных» — не пройдено и не провал: в режим не влияет, но видно в отчёте."""
    p = r['chastichnyj_fajl']
    out: list[Rez] = []
    out.append(Rez('ПВ-читаемых', OK if acc >= 1 and raw >= 1 else FAIL, f'читаемых офферов {acc} из {raw}'))
    if otsev_med is not None and raw:
        d = acc / raw
        out.append(Rez('ПВ-отсев', OK if abs(d - otsev_med) <= p['max_otklonenie_dolya_otseva'] else FAIL,
                       f'доля читаемых {d:.3f} при обычной {otsev_med:.3f} (допуск ±{p["max_otklonenie_dolya_otseva"]:.2f}; по журналу p95 = 0,009) — иначе поменялся разбор или формат'))
    else:
        out.append(Rez('ПВ-отсев', NET, 'обычной доли читаемых нет (меньше 5 успешных прогонов)'))
    if osnova_n:
        out.append(Rez('ПВ-мало', OK if acc >= p['min_dolya_ot_osnovy'] * osnova_n else FAIL,
                       f'читаемых {acc} из основы {osnova_n} ({acc / osnova_n:.0%}); меньше {p["min_dolya_ot_osnovy"]:.0%} — это не частичный файл'))
    if not vchera.ids:
        out.append(Rez('ПВ-общие', NET, 'вчерашнего состава нет'))
        return out
    obshchie = sorted(vchera.ids & segodnya.ids)
    dolya = len(obshchie) / acc if acc else 0.0
    out.append(Rez('ПВ-общие', OK if dolya >= p['min_dolya_obshchih_ot_prinyatogo'] else FAIL,
                   f'из принятых {acc} в каталоге есть {len(obshchie)} ({dolya:.0%}); нужно ≥ {p["min_dolya_obshchih_ot_prinyatogo"]:.0%} — иначе id в файле не те'))
    s_art = [i for i in obshchie if vchera.artikul.get(i)]
    zapolneno = sum(1 for i in vchera.ids if vchera.artikul.get(i))
    if s_art and zapolneno >= p['min_dolya_s_artikulom'] * len(vchera.ids):
        sm = sum(1 for i in s_art if segodnya.artikul.get(i) != vchera.artikul[i]) / len(s_art)
        out.append(Rez('ПВ-артикулы', OK if sm <= p['max_smena_artikula'] else FAIL, f'у общих id артикул сменился в {sm:.1%} (допуск ≤ {p["max_smena_artikula"]:.0%})'))
    else:
        out.append(Rez('ПВ-артикулы', NET, 'артикулов нет (или мало) — не проверяется'))
    pary = [(vchera.cena_znach.get(i), segodnya.cena_znach.get(i)) for i in obshchie]
    pary = [(a, b) for a, b in pary if a and b]
    if pary:
        sm = sum(1 for a, b in pary if abs(b - a) / a > p['poroga_izmeneniya_ceny']) / len(pary)
        out.append(Rez('ПВ-цены', OK if sm <= p['max_dolya_izmenivshih_cenu'] else FAIL,
                       f'цена изменилась больше чем на {p["poroga_izmeneniya_ceny"]:.0%} у {sm:.1%} общих (допуск ≤ {p["max_dolya_izmenivshih_cenu"]:.0%})'))
    else:
        out.append(Rez('ПВ-цены', NET, 'цены числом не сравнить'))
    kp = [(vchera.kat.get(i), segodnya.kat.get(i)) for i in obshchie if vchera.kat.get(i) and segodnya.kat.get(i)]
    if kp:
        sm = sum(1 for a, b in kp if a != b) / len(kp)
        out.append(Rez('ПВ-категории', OK if sm <= p['max_smena_kategorii'] else FAIL, f'категория сменилась у {sm:.1%} общих (допуск ≤ {p["max_smena_kategorii"]:.0%})'))
    else:
        out.append(Rez('ПВ-категории', NET, 'категорий для сравнения нет'))
    for kod, nm, v_d, s_d in (('ПВ-цена-есть', 'цена', vchera.cena, segodnya.cena), ('ПВ-фото-есть', 'фото', vchera.foto, segodnya.foto)):
        v = _dolya([x for x in (v_d.get(i) for i in obshchie) if x is not None], bool)
        s = _dolya([x for x in (s_d.get(i) for i in obshchie) if x is not None], bool)
        if v is None or s is None:
            out.append(Rez(kod, NET, f'{nm}: нет данных'))
        else:
            out.append(Rez(kod, OK if (v - s) <= p['max_padenie_ceny_foto'] else FAIL, f'{nm}: у общих {v:.1%} → {s:.1%} (падение допустимо ≤ {p["max_padenie_ceny_foto"]:.0%})'))
    return out


def opredelit_rezhim(acc: int, raw: int, prev: int | None, otsev_med: float | None, vchera: Sostav, segodnya: Sostav, r: dict) -> tuple[str, list[Rez]]:
    """Режим магазина на сегодня. Нет основы (новый магазин) — ПОЛНЫЙ. Любой признак повреждения — ПОВРЕЖДЁННЫЙ (магазин пропускаем). Принято меньше `shrink_ratio`
    основы при целом файле — ЧАСТИЧНЫЙ (читаемое берём, остальное не трогаем). Иначе — ПОЛНЫЙ."""
    if not prev:
        return POLNYJ, []
    rez = proverki_povrezhdeniya(acc, raw, prev, otsev_med, vchera, segodnya, r)
    if any(x.status == FAIL for x in rez):
        return POVREZHDENNYJ, rez
    if acc < r['chastichnyj_fajl']['shrink_ratio'] * prev:
        return CHASTICHNYJ, rez
    return POLNYJ, rez


def plan_chastichnogo(vchera: Sostav, segodnya: Sostav) -> dict:
    """Что сделает частичный режим (сухой счёт, без записи): сколько обновится, сколько новых, сколько «нет в файле» (ничего не снимается и не обнуляется)."""
    obshchie = vchera.ids & segodnya.ids
    net = vchera.ids - segodnya.ids
    po_razdelam: dict = {}
    for i in net:
        rz = vchera.razdel.get(i, '(нет категории)')
        po_razdelam[rz] = po_razdelam.get(rz, 0) + 1
    return {'obnovitsya': len(obshchie), 'novyh': len(segodnya.ids - vchera.ids), 'net_v_fayle': len(net), 'snyato': 0, 'obnuleno_cen_i_nalichiya': 0,
            'po_razdelam_net_v_fayle': dict(sorted(po_razdelam.items(), key=lambda kv: -kv[1])[:10]),
            'dolya_net_v_fayle': round(len(net) / len(vchera.ids), 4) if vchera.ids else 0.0}


def net_dannyh(rez: list[Rez]) -> list[str]:
    return [x.kod for x in rez if x.status == NET]


def provaly(rez: list[Rez]) -> list[str]:
    return [f'{x.kod}: {x.tekst}' for x in rez if x.status == FAIL]


# ----------------------------------------------------------------------------------------------------------------------------- категории
def kategorii_resheniye(neizvestnye: list[dict], r: dict) -> tuple[bool, list[dict], str]:
    """Неизвестные категории (id нет в `category-roles.json`). Допустимы без остановки: суммарно ≤ N id и ≤ M офферов и по магазину ≤ K id; тогда — в очередь разметки.
    Слов («стол», «кухн») здесь нет: мебельная категория или нет — решает человек разметкой id, а не маска."""
    k = r['kategorii']
    n_id = len({(u.get('mid'), u.get('cid')) for u in neizvestnye})
    offers = sum(int(u.get('offers') or 0) for u in neizvestnye)
    po_mid: dict = {}
    for u in neizvestnye:
        po_mid.setdefault(u.get('mid'), set()).add(u.get('cid'))
    if not neizvestnye:
        return True, [], 'новых категорий нет'
    if n_id > k['max_novyh_id'] or offers > k['max_offerov'] or any(len(v) > k['max_id_na_magazin'] for v in po_mid.values()):
        return False, [], f'новых категорий слишком много ({n_id} id, {offers} офферов; лимит {k["max_novyh_id"]} id и {k["max_offerov"]} офферов, на магазин ≤ {k["max_id_na_magazin"]})'
    ochered = [{'id': f'{u.get("mid")}:{u.get("cid")}', 'offers': int(u.get('offers') or 0), 'cat_path': u.get('cat_path') or None} for u in neizvestnye]
    return True, ochered, f'новых категорий {n_id} ({offers} офферов) — в очередь разметки, цепочка идёт'


# ----------------------------------------------------------------------------------------------------------------------------- гейт цепочки
@dataclass
class Gate:
    stop: bool
    prichina: str
    stroki: list = field(default_factory=list)       # строки для дайджеста
    ochered: list = field(default_factory=list)      # id категорий в очередь разметки


TOLKO_SIGNAL = frozenset({'otsutstvie_7d'})    # коды WARN, которые только сообщают и ничего не меняют в данных: гейт их пропускает при любых рубильниках (Z4247)


def stroki_signalov(itog: dict | None) -> list[str]:
    """Строки для дайджеста по «не появлялись > N суток» из итога load3. Итога нет/битый — пусто (сам код WARN уже в выводе шага и в дайджесте)."""
    if not isinstance(itog, dict):
        return []
    out = []
    for q in (itog.get('otsutstvuyut') or []):
        kak = 'автоснятия нет' if q.get('snyatie_zapreshcheno', True) else 'запрет автоснятия выключен, данные это предупреждение не трогает'
        out.append(f'⚠ не появлялись > {q.get("dnej")} сут: mid {q.get("mid")} — {q.get("n")} товаров; {kak}, нужна повторная проверка магазина')
    return out


def warn_kody(log_text: str) -> list[str]:
    """Коды WARN из вывода load3: строки вида `WARN:<код>: …` (порядок появления, без повторов)."""
    out: list[str] = []
    for m in re.finditer(r'^WARN:([A-Za-z0-9_]+)', log_text or '', re.M):
        if m.group(1) not in out:
            out.append(m.group(1))
    return out


def reshit_cepochku(res_load3: str, kody: list[str], itog: dict | None, start_epoch: float | None, r: dict) -> Gate:
    """Что делать цепочке после load3.
    res_load3 — итог шага (ok|warn|FAIL…). kody — коды WARN из вывода. itog — `load3-itog.json` (None — нет/битый). start_epoch — когда начался load3 (itog старше — не наш).
    Закрыто по умолчанию: любое сомнение — стоп."""
    main_on, chast_on, snyat_on = vklyucheno(r), chastichnyj_vklyuchen(r), ne_snimat_vklyucheno(r)
    if not (main_on or chast_on or snyat_on):
        if res_load3 == 'warn' and kody and set(kody) <= TOLKO_SIGNAL:
            # Z4247: одно лишь предупреждение-сигнал (данные не трогает) цепочку не останавливает и при всех выключенных рубильниках — как до Z4247, когда его не было
            return Gate(False, 'только предупреждение-сигнал ' + ', '.join(kody) + ' (рубильники выключены, как раньше — остальные коды остановили бы цепочку)', stroki_signalov(itog))
        return Gate(res_load3 != 'ok', 'рубильники выключены: как раньше — любой не-ok останавливает цепочку' if res_load3 != 'ok' else '')
    c = r['cepochka']
    dopustimye = set(c['dopustimye_warn']) if main_on else set()
    if chast_on:
        dopustimye |= {'partial', 'povrezhden', 'chastichnyj_dolgo'}     # частичный файл: читаемое взято; повреждённый магазин пропущен, остальные идут
    dopustimye |= TOLKO_SIGNAL      # Z4247: `otsutstvie_7d` (товары не появлялись > N суток) — только предупреждение, НЕ зависит от рубильника запрета снятия (его видно всегда)
    if res_load3 == 'ok':
        return Gate(False, '')
    if res_load3 != 'warn':
        return Gate(True, f'load3 завершился итогом «{res_load3}» — это не предупреждение, а сбой')
    if not kody:
        return Gate(True, 'предупреждение есть, а кода WARN в выводе не нашли — проверка не сработала (закрыто)')
    chuzhie = [k for k in kody if k not in dopustimye]
    if chuzhie:
        return Gate(True, 'код предупреждения load3, который не разрешён включёнными рубильниками: ' + ', '.join(chuzhie) + ' — решает человек')
    if not isinstance(itog, dict) or itog.get('versiya') != 1:
        return Gate(True, 'нет итога load3 (load3-itog.json) или он битый — проверка не сработала (закрыто)')
    if start_epoch and float(itog.get('pisan_epoch') or 0) < float(start_epoch):
        return Gate(True, 'итог load3 старше запуска — это не сегодняшний прогон (закрыто)')
    stroki: list[str] = []
    ochered: list[dict] = []
    karantin = itog.get('karantin') or []
    chastichnye = itog.get('chastichnye') or []
    if ('shrink' in kody or 'povrezhden' in kody) and not karantin:
        return Gate(True, 'load3 сообщил о сужении фида или повреждённом файле, а в итоге магазинов в карантине нет — расхождение (закрыто)')
    if 'partial' in kody and not chastichnye:
        return Gate(True, 'load3 сообщил о частичном файле, а в итоге таких магазинов нет — расхождение (закрыто)')
    # «общая ошибка» (Astra): повреждено/в карантине СРАЗУ много магазинов или большая доля каталога — не повреждение одного магазина, цепочка стоит
    if len(karantin) > c['max_magazinov_v_karantine']:
        return Gate(True, f'повреждено/в карантине {len(karantin)} магазинов (лимит {c["max_magazinov_v_karantine"]}) — похоже на общую поломку разбора')
    dolya = float(itog.get('karantin_dolya_aktivnyh') or 0)
    if dolya > c['max_dolya_aktivnyh_v_karantine']:
        return Gate(True, f'затронуто {dolya:.0%} активных товаров (лимит {c["max_dolya_aktivnyh_v_karantine"]:.0%}) — похоже на общую поломку')
    for q in karantin:
        if q.get('rezhim') == POVREZHDENNYJ:
            stroki.append(f'⚠ повреждён файл: mid {q.get("mid")} — магазин пропущен, остаётся вчерашний состав; причины: {"; ".join(q.get("prichiny") or [])[:300]}')
        else:
            stroki.append(f'⚠ карантин: mid {q.get("mid")} — принято {q.get("acc")} из {q.get("prev")} ({float(q.get("dolya") or 0):.0%}); остаётся последний успешный состав')
    for q in chastichnye:
        stroki.append(f'ℹ частичный файл: mid {q.get("mid")} — принято и обновлено {q.get("acc")} (основа {q.get("prev")}, {float(q.get("dolya") or 0):.0%}); '
                      f'не вошедшие в файл НЕ снимаются, цена/наличие/статус прежние (данные могут устареть)')
    stroki += stroki_signalov(itog)
    if 'unknown_category' in kody:
        ok, ochered, txt = kategorii_resheniye(itog.get('neizvestnye') or [], r)
        if not ok:
            return Gate(True, txt)
        stroki.append('новые категории: ' + txt)
    return Gate(False, 'карантин магазина не останавливает цепочку' if karantin else ('частичный файл: читаемое взято, цепочка идёт' if chastichnye else 'допустимые предупреждения'), stroki, ochered)


def zapisat_ochered(ochered: list[dict], path: str | None = None, today: str | None = None) -> int:
    """Дописать id в очередь разметки (данные; файл ведёт гейт). Уже записанные не дублируются. → сколько добавлено. Ошибки записи не роняют цепочку."""
    p = path or OCHERED_PATH
    today = today or time.strftime('%Y-%m-%d')
    try:
        with open(p, encoding='utf-8') as f:
            cur = json.load(f)
        if not isinstance(cur, list):
            cur = []
    except (OSError, ValueError):
        cur = []
    est = {x.get('id') for x in cur if isinstance(x, dict)}
    new = [dict(o, pervoe=today) for o in ochered if o['id'] not in est]
    if not new:
        return 0
    try:
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(cur + new, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except OSError:
        return 0
    return len(new)


# ----------------------------------------------------------------------------------------------------------------------------- итог load3
def sobrat_itog(data: str, karantin: list[dict], neizvestnye: list[dict], aktivnyh_vsego: int, aktivnyh_karantin: int, now: float | None = None,
                chastichnye: list[dict] | None = None, otsutstvuyut: list[dict] | None = None) -> dict:
    return {
        'versiya': 1, 'data': data, 'pisan_epoch': time.time() if now is None else now,
        'karantin': karantin, 'neizvestnye': neizvestnye, 'chastichnye': chastichnye or [], 'otsutstvuyut': otsutstvuyut or [],
        'aktivnyh_vsego': aktivnyh_vsego, 'karantin_dolya_aktivnyh': (aktivnyh_karantin / aktivnyh_vsego) if aktivnyh_vsego else 0.0,
    }


def zapisat_itog(itog: dict, path: str | None = None) -> bool:
    """Атомарно (tmp → replace), как `feed-report.json`. Не удалось — False (load3 пишет строку, не падает)."""
    p = path or ITOG_PATH
    try:
        tmp = p + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(itog, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
        return True
    except OSError:
        return False


def prochitat_itog(path: str | None = None) -> dict | None:
    try:
        with open(path or ITOG_PATH, encoding='utf-8') as f:
            x = json.load(f)
        return x if isinstance(x, dict) else None
    except (OSError, ValueError):
        return None


# ----------------------------------------------------------------------------------------------------------------------------- CLI
def _cli(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog='karantin.py')
    sub = ap.add_subparsers(dest='cmd', required=True)
    g = sub.add_parser('gate')
    g.add_argument('res')
    g.add_argument('--log', default='')
    g.add_argument('--start', type=float, default=0.0)
    sub.add_parser('status')
    a = ap.parse_args(argv)
    r = load_rules()
    if a.cmd == 'status':
        print(f'karantin: vklyucheno={vklyucheno(r)} chastichnyj_fajl={chastichnyj_vklyuchen(r)} ne_snimat_po_otsutstviyu={ne_snimat_vklyucheno(r)}'
              + (f' (файл правил: {r["_oshibka"]})' if r.get('_oshibka') else ''))
        return 0
    try:
        text = open(a.log, encoding='utf-8', errors='replace').read() if a.log else ''
    except OSError:
        text = ''
    try:
        gate = reshit_cepochku(a.res, warn_kody(text), prochitat_itog(), a.start or None, r)
    except Exception as e:  # noqa: BLE001 — сбой самой проверки = стоп (закрыто по умолчанию)
        print(f'karantin gate: сбой проверки ({type(e).__name__}: {str(e)[:80]}) — стоп', flush=True)
        return 1
    if gate.ochered:
        n = zapisat_ochered(gate.ochered)
        print(f'karantin gate: в очередь разметки добавлено {n} id', flush=True)
    for s in gate.stroki:
        print('KARANTIN ' + s, flush=True)
    print(f'karantin gate: {"СТОП" if gate.stop else "идём"} — {gate.prichina}', flush=True)
    return 1 if gate.stop else 0


if __name__ == '__main__':
    sys.exit(_cli(sys.argv[1:]))
