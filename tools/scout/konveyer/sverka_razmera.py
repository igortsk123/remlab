"""Размер `glb.glb` против размера карточки (MCP) — перед «годен» (14.12: два «годен» лежали сырыми, 144×196×141 см вместо 60×80×60).

Что сравнивается: габарит `glb.glb` товара (Ш×В×Г, по самим вершинам; сжатую копию разжимает gltfpack, не вышло — по min/max аксессоров) с `vhod.razmery` паспорта {sh, v, g}.
У подушки толщину карточка не называет — берётся карта шага «форма». Мера, которой в карточке нет (0 или пусто), не сравнивается.

Итоги (`status`):
- `sovpal`     — каждая известная мера в допуске;
- `osi`        — числа те же, но стоят по другим осям (ширина↔глубина и т. п.): решает глаз, это не отказ;
- `ne_tot`     — размер не тот (отказ);
- `ne_chitaetsya` — файл модели не прочитан (отказ);
- `net_fayla`  — `glb.glb` в папке нет;
- `ne_s_chem`  — в карточке меньше двух мер.

Запуск: `python -m tools.scout.konveyer.sverka_razmera <папка товара или прогона> …` — строки TSV, rc=1 при отказе. Ничего не пишет.
"""
from __future__ import annotations

import itertools
import json
import os
import struct
import sys

from . import na_polu as NP

DOPUSK_SM = 2.0                                                                      # тонкие вещи (зеркало, картина): 2.7 см против 2.5 — не отказ
DOPUSK_DOLYA = 0.05
OSI = ('Ш', 'В', 'Г')
OTKAZ = ('ne_tot', 'ne_chitaetsya')


def _mera(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def karta(pasport: dict) -> list:
    """[Ш, В, Г] в см; чего карточка не называет — None. Числа, по которым шаг «форма» ставил модель (расставлены по её осям), главнее входа."""
    r = (pasport.get('vhod') or {}).get('razmery') or {}
    out = [_mera(r.get(k)) for k in ('sh', 'v', 'g')]
    for shag in pasport.get('shagi') or []:
        c = shag.get('chisla') or {}
        k = c.get('karta_sm') or []
        if len(k) == 3 and (shag.get('imya') == 'forma' or c.get('tolshchina_podushki')) and sum(_mera(x) is not None for x in k) >= 2:
            out = [_mera(x) for x in k]
    return out


def gabarit(glb: str) -> list:
    """[Ш, В, Г] файла модели в см."""
    lo, hi = NP.granicy_fakt(glb)
    return [round(float(x) * 100, 1) for x in hi - lo]


def _v_dopuske(est: float, nado: float) -> bool:
    return abs(est - nado) <= max(DOPUSK_SM, DOPUSK_DOLYA * nado)


def _sovpalo(model: list, nado: list) -> bool:
    return all(n is None or _v_dopuske(m, n) for m, n in zip(model, nado))


def sravnit(model: list, nado: list) -> tuple[str, str]:
    """(status, причина). `model` и `nado` — [Ш, В, Г] в см; в `nado` неизвестное — None."""
    if sum(n is not None for n in nado) < 2:
        return 'ne_s_chem', 'в карточке меньше двух мер — сравнивать не с чем'
    pokaz = lambda v: '×'.join('—' if x is None else f'{x:g}' for x in v)  # noqa: E731
    chisla = f'в файле {pokaz(model)} см, в карточке {pokaz(nado)} см (Ш×В×Г)'
    if _sovpalo(model, nado):
        return 'sovpal', chisla
    godnye = [p for p in itertools.permutations(range(3)) if _sovpalo([model[i] for i in p], nado)]
    if not godnye:
        return 'ne_tot', f'размер не тот: {chisla}'
    # при близких мерах (45 и 46) подходят несколько порядков — называем тот, что расходится меньше всего
    poryadok = min(godnye, key=lambda p: sum(abs(model[i] - n) for i, n in zip(p, nado) if n is not None))
    stoit = ', '.join(f'{OSI[i]} карточки — по оси {OSI[p]} файла' for i, p in enumerate(poryadok) if i != p)
    return 'osi', f'оси переставлены ({stoit}): {chisla}'


def ne_v_razmer(glb: str | None, nado: list, osi: bool = False) -> str:
    """Почему файл нельзя засчитать «годен» ('' — можно): размер не тот при любом порядке сторон или файл не читается.
    Переставленные стороны — не отказ; `osi` — программе самой их не засчитывать: «решает глаз» (человек решить может)."""
    if not glb or not os.path.isfile(glb) or sum(n is not None for n in nado) < 2:
        return ''
    try:
        model = gabarit(glb)
    except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error) as e:
        return f'размер не сходится: модель не читается ({type(e).__name__})'
    status, prichina = sravnit(model, nado)
    if status == 'osi' and osi:
        return f'решает глаз: {prichina}'
    return f'размер не сходится: {prichina.removeprefix("размер не тот: ")}' if status in OTKAZ else ''


def sverit(papka: str) -> dict:
    """Один товар: папка с `pasport.json` и `glb.glb`."""
    with open(os.path.join(papka, 'pasport.json'), encoding='utf-8') as f:
        pas = json.load(f)
    res = {'nomer': pas.get('nomer') or os.path.basename(papka), 'status': '', 'prichina': '', 'model_sm': None, 'karta_sm': karta(pas)}
    glb = os.path.join(papka, 'glb.glb')
    if not os.path.isfile(glb):
        res.update(status='net_fayla', prichina='glb.glb в папке нет')
        return res
    try:
        res['model_sm'] = gabarit(glb)
    except (OSError, ValueError, KeyError, IndexError, TypeError, struct.error) as e:
        res.update(status='ne_chitaetsya', prichina=f'glb.glb не прочитан: {type(e).__name__}: {str(e)[:120]}')
        return res
    res['status'], res['prichina'] = sravnit(res['model_sm'], res['karta_sm'])
    return res


def _papki(put: str) -> list:
    if os.path.isfile(os.path.join(put, 'pasport.json')):
        return [put]
    return [os.path.join(put, x) for x in sorted(os.listdir(put)) if os.path.isfile(os.path.join(put, x, 'pasport.json'))]


def main(argv=None) -> int:
    puti = sys.argv[1:] if argv is None else argv
    papki = [p for put in puti for p in _papki(put)]
    if not papki:
        print('нет ни одной папки с pasport.json', file=sys.stderr)
        return 2
    rc = 0
    for p in papki:
        r = sverit(p)
        print('\t'.join([r['nomer'], r['status'], r['prichina']]))
        rc = 1 if r['status'] in OTKAZ else rc
    return rc


if __name__ == '__main__':
    sys.exit(main())
