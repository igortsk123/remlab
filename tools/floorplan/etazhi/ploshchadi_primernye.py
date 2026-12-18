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
    est_total = _chislo(total) and total > 0
    pul = [r for r in rez if r.get('outdoor') is not True]   # лоджии и балконы не пересчитываются и в масштаб не входят никогда (паритет с lib/trial/areas-approx.ts)
    primern = [r for r in pul if r.get('area_approx') is True and _chislo(r.get('area'))]
    if not primern:
        return {'komnaty': rez, 'proverit': False, 'prichina': None}
    tochnye = [r for r in pul if r.get('area_approx') is not True and _chislo(r.get('area')) and r['area'] > 0]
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


def _kontur_itog_m2(r: dict) -> float:
    """Площадь контура комнаты ИТОГА (контур в см): `areaContourM2`, иначе по точкам."""
    v = r.get('areaContourM2')
    if _chislo(v) and v > 0:
        return float(v)
    return kontur_m2(r.get('contour')) / 1e4


def _snyat_primernost(r: dict, pr: dict) -> None:
    r['area_approx'] = False
    r['flags'] = [f for f in (r.get('flags') or []) if f != 'area_approx']
    r['area_by'] = pr['area_by_chelovek']


def utochnit_iz_obshchej(res: dict, total, chelovek: list = None, tier=None, kvartir: int = 1, pravila: dict = None) -> dict:
    """Примерные площади итога /try из ОБЩЕЙ площади, которую назвал человек (T-20261218-primernye-iz-obshchej, владелец TG 7660/7662, директор 18.12).
    Остаток = общая − Σточных делится между примерными строго пропорционально площади их контуров; точные, контуры, стены, `scale.*` не меняются; у уточнённых
    `areaM2` и `area_by = "из общей"` (знак «≈» остаётся). Итог меняется на месте. `chelovek` — id комнат итога, чью площадь человек назвал на Э2 (они ТОЧНЫЕ, «~» снят);
    `total` — число человека (только «общая без стен», conv rooms — решает вызывающий); `tier` — `scale.tier`; `kvartir` — квартир на листе.
    ТОЧНАЯ = есть метка площади с листа (`area_from_label`) И не `area_approx`; комната без метки и без `area_approx` (метка «~» не отработала) — отказ целиком.
    Отказ — всегда целиком, итог без изменений (кроме комнат человека). → {'prichina': код|None, 'primeneno': bool, 'proverit': bool, 'bylo_stalo': [{id, bylo, stalo}]}.
    Коды: vyklyuchen, net_metki, neskolko_panelej, net_obshchej, neskolko_kvartir, masshtab_off, ne_razmecheno, net_tochnyh, net_primernyh (не отказ — нечего делать),
    bez_kontura, ostatok, malo, bolshe_kontura, rashozhdenie (проверка разумности) — эти отдают `proverit = True`."""
    pr = {**PRAVILA, **(pravila or {})}
    rez = {'prichina': None, 'primeneno': False, 'proverit': False, 'bylo_stalo': []}

    def otkaz(kod, proverit=False):
        rez.update(prichina=kod, proverit=proverit)
        return rez
    if not (pr.get('enabled') and pr.get('iz_obshchej')):
        return otkaz('vyklyuchen')
    if not pr.get('metka_v_itoge') or 'area_metka_ne_postavlena' in ((res or {}).get('flags') or []):
        return otkaz('net_metki')                       # без метки «~» (выключатель или сбой `ploshchadi_v_result`) оценки нейросети выглядят точными
    panels = (res or {}).get('panels') or []
    if len(panels) != 1:
        return otkaz('neskolko_panelej')                # этажи — как две квартиры: пересчёт по всем панелям не делаем
    rooms = panels[0].get('rooms') or []
    chel = set(chelovek or [])
    for r in rooms:
        if r.get('id') in chel and r.get('area_approx') is True:
            _snyat_primernost(r, pr)                    # человек назвал площадь на Э2 — его число точное, «~» снимается
    zhil = [r for r in rooms if 'outdoor' not in (r.get('flags') or [])]
    if not (_chislo(total) and total > 0):
        return otkaz('net_obshchej')
    if kvartir > 1:
        return otkaz('neskolko_kvartir')
    if tier == 'off':
        return otkaz('masshtab_off')
    tochnye, primernye = [], []
    for r in zhil:
        if r.get('area_approx') is True:
            primernye.append(r)
        elif 'area_from_label' in (r.get('flags') or []) and _chislo(r.get('areaM2')) and r['areaM2'] > 0:
            tochnye.append(r)
        else:
            return otkaz('ne_razmecheno', True)
    if not tochnye:
        return otkaz('net_tochnyh')
    if not primernye:
        return otkaz('net_primernyh')
    kp = [_kontur_itog_m2(r) for r in primernye]
    if min(kp) <= 0:
        return otkaz('bez_kontura', True)
    ostatok = total - sum(r['areaM2'] for r in tochnye)
    if ostatok <= 0:
        return otkaz('ostatok', True)
    znakov = int(pr['okruglenie_znakov'])
    novye = [ostatok * c / sum(kp) for c in kp]
    if min(novye) < float(pr['min_primernaya_iz_obshchej_m2']):
        return otkaz('malo', True)
    if any(v > float(pr['max_kontur_dolya']) * c for v, c in zip(novye, kp)):
        return otkaz('bolshe_kontura', True)
    vse_kontury = sum(_kontur_itog_m2(r) for r in zhil)
    if vse_kontury <= 0:
        return otkaz('bez_kontura', True)
    for v, c in zip(novye, kp):                         # доля по контуру против доли в итоге: расходятся — масштаб или общая не про этот план, не меняем
        d_kont, d_itog = c / vse_kontury, v / total
        if abs(d_itog - d_kont) / d_kont * 100 > float(pr['max_rashozhdenie_doli_pct']):
            return otkaz('rashozhdenie', True)
    okr = [_okrugl(v, znakov) for v in novye]
    i = max(range(len(kp)), key=lambda j: kp[j])
    okr[i] = _okrugl(okr[i] + _okrugl(ostatok - sum(okr), znakov), znakov)
    for r, v in zip(primernye, okr):
        rez['bylo_stalo'].append({'id': r.get('id'), 'bylo': r.get('areaM2'), 'stalo': v})
        r['areaM2'] = v
        r['area_by'] = pr['area_by_obshchaya']
    rez['primeneno'] = True
    return rez


def flagi_iz_obshchej(res: dict, rez: dict) -> None:
    """Флаги итога по ответу `utochnit_iz_obshchej`: уточнили — `area_iz_obshchej`; отказ с `proverit` — `area_iz_obshchej_ne_soshlas`."""
    fl = list(res.get('flags') or [])
    if rez.get('primeneno') and 'area_iz_obshchej' not in fl:
        fl.append('area_iz_obshchej')
    if rez.get('proverit') and 'area_iz_obshchej_ne_soshlas' not in fl:
        fl.append('area_iz_obshchej_ne_soshlas')
    res['flags'] = fl


def _cli(argv: list) -> int:
    """python3 -I ploshchadi_primernye.py metka <файл.json> [--plan plan-clean.json] [--out файл]: файл — `d/<лист>.json` тура или `result.json` /try; метка ставится с ВКЛЮЧЁННЫМ
    выключателем `metka_v_itoge` (для тестового сайта сотни; живой /try берёт выключатель из json). Печатает число помеченных комнат."""
    import argparse
    ap = argparse.ArgumentParser(prog='ploshchadi_primernye.py')
    ap.add_argument('rezhim', choices=['metka', 'iz-obshchej'])
    ap.add_argument('fajl')
    ap.add_argument('--plan')
    ap.add_argument('--out')
    ap.add_argument('--total', type=float)
    ap.add_argument('--kvartir', type=int, default=1)
    a = ap.parse_args(argv)
    d = json.loads(Path(a.fajl).read_text(encoding='utf-8'))
    if a.rezhim == 'iz-obshchej':           # готовый result.json (сотня): правило «из общей» с ВКЛЮЧЁННЫМ выключателем; печатает ответ правила
        if a.total is None:
            raise SystemExit('нужен --total N (общая, м²)')
        rez = utochnit_iz_obshchej(d, a.total, tier=((d.get('scale') or {}).get('tier')), kvartir=a.kvartir, pravila={'iz_obshchej': True})
        flagi_iz_obshchej(d, rez)
        Path(a.out or a.fajl).write_text(json.dumps(d, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        print(json.dumps(rez, ensure_ascii=False))
        return 0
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
