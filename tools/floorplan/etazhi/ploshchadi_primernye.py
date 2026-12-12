#!/usr/bin/env python3
"""Пересчёт ПРИМЕРНЫХ площадей комнат (план ploshchadi-primernye-01 Ф3; владелец TG 4402/4403/4417, T-20261209-a5-noch Н8).

Нейросеть (промпт v11) помечает площадь, которую на листе не разобрать, `area_approx: true`; такая площадь — оценка. Человек правит любую площадь: она становится
ТОЧНОЙ (`area_approx: false`, `area_by: "человек"`), остальные ПРИМЕРНЫЕ пересчитываются по пропорции плана. ТОЧНЫЕ (с листа или от человека) не меняются НИКОГДА.

ПРАВИЛО (одно, на все планы, без ID; числа и выключатель — `tools/scout/rules/ploshchadi-primernye.json`):
  • есть общая площадь квартиры S: остаток S − ΣT (T — точные) делится между примерными пропорционально площадям их контуров на плане;
  • S нет: масштаб k = ΣT / Σ(контуры точных), каждая примерная = её контур × k; нет ни одной точной — остаются оценками нейросети (без флага);
  • area = null (нейросеть площадь не дала — на листе её не напечатано), а length и width комнаты есть: площадь = length × width, `area_approx = True`, `area_by = "код"` (шаг до пересчёта; нет размеров — остаётся null);
  • остаток ≤ 0, примерная вышла меньше `min_primernaya_m2`, у примерной нет контура — НЕ пересчитывать (честно, без подгонки), `proverit = True`: «проверьте площади».
Тот же модуль на TS — `lib/trial/areas-approx.ts`; общие примеры — `tests/fixtures/ploshchadi-primernye.json` (гоняют оба теста).
Чистые функции: входные списки не меняются, вернутся копии."""
import copy
import json
import math
from pathlib import Path

PRAVILA = json.loads((Path(__file__).resolve().parents[2] / 'scout' / 'rules' / 'ploshchadi-primernye.json').read_text(encoding='utf-8'))


def _okrugl(v: float, znakov: int) -> float:
    m = 10 ** znakov
    return math.floor(v * m + 0.5) / m


def _kontur(komnata: dict):
    """Контур комнаты в плане: `contour` (проба) или `polygon` (результат нейросети). Нет — None."""
    return komnata.get('contour') or komnata.get('polygon')


def kontur_m2(poly) -> float:
    """Площадь многоугольника по формуле шнурка; меньше трёх точек — 0."""
    if not poly or len(poly) < 3:
        return 0.0
    s = 0.0
    for i, (x, y) in enumerate(poly):
        x2, y2 = poly[(i + 1) % len(poly)]
        s += x * y2 - x2 * y
    return abs(s) / 2


def _chislo(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def ocenit_po_razmeram(komnaty: list, pravila: dict = None) -> list:
    """Копии комнат, где `area` не число (null), а `length` и `width` — положительные числа: area = length × width, `area_approx = True`, `area_by = "код"`.
    Есть площадь (точная или примерная) — не трогается; выключатель `enabled` выключен — копии как пришли."""
    pr = {**PRAVILA, **(pravila or {})}
    rez = copy.deepcopy(komnaty)
    if not pr.get('enabled'):
        return rez
    for r in rez:
        d, sh = r.get('length'), r.get('width')
        if not _chislo(r.get('area')) and _chislo(d) and _chislo(sh) and d > 0 and sh > 0:
            r['area'] = _okrugl(d * sh, int(pr['okruglenie_znakov']))
            r['area_approx'] = True
            r['area_by'] = pr['area_by_kod']
    return rez


def pereschitat(komnaty: list, total=None, pravila: dict = None) -> dict:
    """Комнаты → {'komnaty': копии с пересчитанными примерными, 'proverit': bool, 'prichina': None|'ostatok'|'malo'|'bez_kontura'}.
    `total` — общая площадь квартиры (None — нет)."""
    pr = {**PRAVILA, **(pravila or {})}
    rez = ocenit_po_razmeram(komnaty, pravila)
    if not pr.get('enabled'):
        return {'komnaty': rez, 'proverit': False, 'prichina': None}
    znakov = int(pr['okruglenie_znakov'])
    primern = [r for r in rez if r.get('area_approx') is True and _chislo(r.get('area'))]
    if not primern:
        return {'komnaty': rez, 'proverit': False, 'prichina': None}
    tochnye = [r for r in rez if r.get('area_approx') is not True and _chislo(r.get('area')) and r['area'] > 0]
    kp = [kontur_m2(_kontur(r)) for r in primern]
    if min(kp) <= 0:
        return {'komnaty': rez, 'proverit': True, 'prichina': 'bez_kontura'}
    if _chislo(total) and total > 0:
        ostatok = total - sum(r['area'] for r in tochnye)
        if ostatok <= 0:
            return {'komnaty': rez, 'proverit': True, 'prichina': 'ostatok'}
        novye = [ostatok * c / sum(kp) for c in kp]
    else:
        kt = [(r['area'], kontur_m2(_kontur(r))) for r in tochnye]
        kt = [(a, c) for a, c in kt if c > 0]
        if not kt:
            return {'komnaty': rez, 'proverit': False, 'prichina': None}   # нет ни одной точной с контуром — остаются оценками нейросети
        k = sum(a for a, _ in kt) / sum(c for _, c in kt)
        novye = [c * k for c in kp]
    if min(novye) < float(pr['min_primernaya_m2']):
        return {'komnaty': rez, 'proverit': True, 'prichina': 'malo'}
    okr = [_okrugl(v, znakov) for v in novye]
    if _chislo(total) and total > 0:
        nevyazka = _okrugl(ostatok - sum(okr), znakov)
        i = max(range(len(kp)), key=lambda j: kp[j])        # самая большая примерная (при равных — первая)
        okr[i] = _okrugl(okr[i] + nevyazka, znakov)
    for r, v in zip(primern, okr):
        r['area'] = v
    return {'komnaty': rez, 'proverit': False, 'prichina': None}


def pometit_v_result(res: dict, plan: dict, pravila: dict = None) -> int:
    """Метка «~» в итог /try (шаг ПОСЛЕ переходника plan_to_result): комната `p0-r{j}` панели 0 ↔ комната j уровня 0 плана (plan-clean.json). Примерная — у неё в плане нет площади
    (`area` не число > 0: на листе не напечатана) ИЛИ нейросеть пометила `area_approx: true`: в `flags` добавляется `area_approx`, а в комнате — `area_approx = True`
    и `area_by` («нейросеть», если метка от неё, иначе «код»; показываемая площадь не меняется — она уже по контуру). Площадь с листа (`area_from_label`) не трогается.
    Выключатели `enabled` и `metka_v_itoge` (оба включены с 12.12, T-20261212-24; false — итог как был). → сколько комнат помечено; итог меняется на месте."""
    pr = {**PRAVILA, **(pravila or {})}
    if not (pr.get('enabled') and pr.get('metka_v_itoge')):
        return 0
    levels = (plan or {}).get('levels') or []
    prooms = (levels[0].get('rooms') if levels and isinstance(levels[0], dict) else None) or []
    panels = (res or {}).get('panels') or []
    if not panels:
        return 0
    n = 0
    for room in panels[0].get('rooms') or []:
        rid = str(room.get('id') or '')
        if not (rid.startswith('p0-r') and rid[4:].isdigit()) or int(rid[4:]) >= len(prooms):
            continue
        pl = prooms[int(rid[4:])]
        ot_nejroseti = pl.get('area_approx') is True
        if not ot_nejroseti and _chislo(pl.get('area')) and pl['area'] > 0:
            continue
        fl = list(room.get('flags') or [])
        if 'area_approx' not in fl:
            fl.append('area_approx')
        room['flags'] = fl
        room['area_approx'] = True
        room['area_by'] = 'нейросеть' if ot_nejroseti else pr['area_by_kod']
        n += 1
    return n


def pometit_d(d: dict, plan: dict = None, pravila: dict = None) -> int:
    """Метка «~» в готовом файле тура `d/<лист>.json` (комнаты `trial.panels[0].rooms[]` с `src_id` вида `p0-r{j}`): то же правило, что `pometit_v_result`.
    Есть `plan` (plan-clean.json) — по нему; нет — «площадь напечатана» = у комнаты есть флаг `area_from_label` (так её отметил переходник). Выключатели — как у `pometit_v_result`."""
    panels = ((d or {}).get('trial') or {}).get('panels') or []
    if not panels:
        return 0
    rooms = panels[0].get('rooms') or []
    ids = [str(r.get('src_id') or '') for r in rooms]
    if plan is None:
        j = [int(i[4:]) for i in ids if i.startswith('p0-r') and i[4:].isdigit()]
        pl = [{'area': None} for _ in range((max(j) + 1) if j else 0)]
        for r, i in zip(rooms, ids):
            if i.startswith('p0-r') and i[4:].isdigit() and 'area_from_label' in (r.get('flags') or []):
                pl[int(i[4:])] = {'area': 1.0}
        plan = {'levels': [{'rooms': pl}]}
    res = {'panels': [{'rooms': [{'id': i, 'flags': []} for i in ids]}]}
    n = pometit_v_result(res, plan, pravila)
    for r, x in zip(rooms, res['panels'][0]['rooms']):
        if 'area_approx' in x['flags']:
            r['flags'] = list(dict.fromkeys(list(r.get('flags') or []) + ['area_approx']))
            r['area_approx'] = True
            r['area_by'] = x['area_by']
    return n


def _cli(argv: list) -> int:
    """python3 -I ploshchadi_primernye.py metka <файл.json> [--plan plan-clean.json] [--out файл]: файл — `d/<лист>.json` тура или `result.json` /try; метка ставится с ВКЛЮЧЁННЫМ
    выключателем `metka_v_itoge` (для тестового сайта сотни; живой /try берёт выключатель из json). Печатает число помеченных комнат."""
    import argparse
    ap = argparse.ArgumentParser(prog='ploshchadi_primernye.py')
    ap.add_argument('rezhim', choices=['metka'])
    ap.add_argument('fajl')
    ap.add_argument('--plan')
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    d = json.loads(Path(a.fajl).read_text(encoding='utf-8'))
    plan = json.loads(Path(a.plan).read_text(encoding='utf-8')) if a.plan else None
    vkl = {'metka_v_itoge': True}
    if isinstance(d.get('trial'), dict):
        n = pometit_d(d, plan, vkl)
    else:
        if plan is None:
            raise SystemExit('для result.json нужен --plan (plan-clean.json)')
        n = pometit_v_result(d, plan, vkl)
    Path(a.out or a.fajl).write_text(json.dumps(d, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(n)
    return 0


def pravka(komnaty: list, id_komnaty, znachenie, total=None, pravila: dict = None) -> dict:
    """Человек поправил площадь комнаты: она точная (`area_approx: false`, `area_by: "человек"`), остальные примерные пересчитаны. Тот же ответ, что у `pereschitat`.
    Число не больше нуля или комнаты нет — ValueError (правка не принимается)."""
    pr = {**PRAVILA, **(pravila or {})}
    if not _chislo(znachenie) or znachenie <= 0:
        raise ValueError('площадь должна быть больше нуля')
    rez = copy.deepcopy(komnaty)
    for r in rez:
        if r.get('id') == id_komnaty:
            r['area'] = _okrugl(float(znachenie), int(pr['okruglenie_znakov']))
            r['area_approx'] = False
            r['area_by'] = pr['area_by_chelovek']
            return pereschitat(rez, total, pravila)
    raise ValueError('нет такой комнаты')


if __name__ == '__main__':
    import sys
    raise SystemExit(_cli(sys.argv[1:]))
