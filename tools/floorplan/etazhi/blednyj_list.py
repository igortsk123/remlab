#!/usr/bin/env python3
"""Бледный лист: поднять контраст ТОЛЬКО для подгонки и наложения плана на лист (T-20261207-06; владелец 07.12, голос TG 3930).

На бледном листе (тонкая ручка на серой бумаге, тень, светло-серый чертёж) маска чернил подгонки (`vetka_fit.ink_mask`: потолок яркости 150) линий почти не видит —
план «не легло» или стянут в точку (neftekamsk-14887290). Здесь:
  • признак — сила самых тёмных штрихов относительно бумаги рядом: `pct`-й перцентиль d = (бумага − яркость) / бумага; меньше `porog_sily` → лист бледный.
    Размах яркости всего листа (`uvelich.contrast_stats`) бледные не отделяет: тень и тёмные поля дают большой размах при бледных линиях;
  • копия для подгонки — серая: бумага белая (тени и неровный свет вычтены), штрих растянут по силе самого листа: d ≤ `shum` → 255, d ≥ `dolya_sily` × сила → 0.
Небледный лист и выключатель ВЫКЛ — путь к листу тот же, ничего не читается сверх признака и не пишется. Исходный лист не меняется.
Правила — `rules/blednyj_list.json`. Запуск отдельным процессом (из `try_polnyj`: там нельзя грузить модули репозитория): `python -I blednyj_list.py <лист> <куда.png>` → строка JSON."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

RULES_PATH = Path(__file__).resolve().parent / 'rules' / 'blednyj_list.json'


def rules(path=None) -> dict:
    """Правила; файла нет или не читается — выключено."""
    try:
        r = json.loads(Path(path or RULES_PATH).read_text(encoding='utf-8'))
        return r if isinstance(r, dict) else {'vkl': False}
    except (OSError, ValueError):
        return {'vkl': False}


def _seryj(path):
    import numpy as np
    from PIL import Image
    with Image.open(path) as im:
        if im.mode in ('RGBA', 'LA', 'PA') or (im.mode == 'P' and 'transparency' in im.info):
            rgba = im.convert('RGBA')
            im = Image.alpha_composite(Image.new('RGBA', rgba.size, (255, 255, 255, 255)), rgba)
        return np.array(im.convert('L'))


def otnositelno_bumagi(g, R: dict, dolya: float):
    """d = (бумага − яркость) / бумага по каждой точке; бумага — закрытие ядром в долю `dolya` большей стороны и размытие."""
    import cv2
    import numpy as np
    k = max(int(R['fon_min_px']), int(float(dolya) * max(g.shape))) | 1
    bg = cv2.GaussianBlur(cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)), (0, 0), k).astype(np.float32)
    return np.clip((bg - g.astype(np.float32)) / np.maximum(bg, 1.0), 0.0, 1.0)


def sila_shtriha(d, R: dict) -> float:
    import numpy as np
    return float(np.percentile(d, float(R['pct'])))


def kontrast(d, sila: float, R: dict):
    """d (`otnositelno_bumagi`) и сила листа → серая копия uint8: бумага 255, штрих тёмный."""
    import numpy as np
    d0 = float(R['shum'])
    d1 = max(float(R['dolya_sily']) * sila, d0 + float(R['min_razbros']))
    return (255.0 * (1.0 - np.clip((d - d0) / (d1 - d0), 0.0, 1.0))).round().astype(np.uint8)


def _pometka(sheet) -> Path:
    return Path(str(sheet) + '.sila.json')


def sila_istochnika(sheet) -> float | None:
    """Сила штриха ИСХОДНОГО листа из пометки рядом с производным (выправленным) листом; пометки нет — None (лист судится сам)."""
    try:
        return float(json.loads(_pometka(sheet).read_text(encoding='utf-8'))['sila_shtriha'])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def otmetit_proizvodnyj(sheet2, g_ishodnogo, R: dict | None = None) -> None:
    """Пометка рядом с выправленным листом `sheet2`: бледный он или нет, решает исходный лист. Без неё перерисовка размывает штрих (07.12: до −0,12 силы,
    небледный kazan-14704918 становился «бледным»). Выключено — ничего не пишется. Сбой — молча без пометки."""
    R = rules() if R is None else R
    if R.get('vkl') is not True:
        return
    try:
        sila = sila_shtriha(otnositelno_bumagi(g_ishodnogo, R, R['fon_dolya_storony']), R)
        _pometka(sheet2).write_text(json.dumps({'sila_shtriha': sila}), encoding='utf-8')
    except Exception:  # noqa: BLE001 — служебная пометка не роняет поиск формы
        pass


def iz_serogo(g, R: dict | None = None, sila: float | None = None) -> tuple:
    """Серый лист (uint8) → (копия с контрастом, мета) у бледного; (тот же объект `g`, None) — выключено или лист не бледный. `sila` — сила исходного листа,
    если `g` — производный (`sila_istochnika`). В памяти, на диск не пишет."""
    R = rules() if R is None else R
    if R.get('vkl') is not True:
        return g, None
    if sila is None:
        sila = sila_shtriha(otnositelno_bumagi(g, R, R['fon_dolya_storony']), R)
    if not sila < float(R['porog_sily']):
        return g, None
    d = otnositelno_bumagi(g, R, R['fon_kopii_dolya_storony'])
    return kontrast(d, sila, R), {'sila_shtriha': round(sila, 3), 'porog': float(R['porog_sily'])}


def podgotovit(sheet, kuda, R: dict | None = None) -> tuple:
    """→ (путь листа для подгонки, мета | None). Выключено или лист не бледный → (`sheet` как передан, None), на диск ничего не пишется.
    Бледный → пишет копию в `kuda` (PNG, через временный файл) → (`kuda`, {'sila_shtriha', 'porog'}). Сбой чтения/записи — (`sheet`, {'sboj': …}): лист идёт как был."""
    R = rules() if R is None else R
    if R.get('vkl') is not True:
        return sheet, None
    try:
        import cv2
        kopiya, meta = iz_serogo(_seryj(sheet), R, sila_istochnika(sheet))
        if meta is None:
            return sheet, None
        kuda = Path(kuda)
        kuda.parent.mkdir(parents=True, exist_ok=True)
        ok, buf = cv2.imencode('.png', kopiya)
        if not ok:
            raise ValueError('копия не закодировалась')
        tmp = kuda.with_name('.%s.%d' % (kuda.name, os.getpid()))
        tmp.write_bytes(buf.tobytes())
        os.replace(tmp, kuda)
        return str(kuda), meta
    except Exception as e:  # noqa: BLE001 — служебный шаг: сбой не роняет подгонку, причина — в мете
        return sheet, {'sboj': '%s: %s' % (type(e).__name__, str(e)[:120])}


def main(argv=None) -> int:
    a = sys.argv[1:] if argv is None else argv
    if len(a) != 2:
        print('использование: blednyj_list.py <лист> <куда.png>', file=sys.stderr)
        return 2
    put, meta = podgotovit(a[0], a[1])
    print(json.dumps({'put': str(put), 'meta': meta}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
