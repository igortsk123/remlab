"""Лист, на котором живёт план (T-20261203-14x; совет 170 § 2; находка 14w).

ЗАЧЕМ. Если поиск формы принят (в прогоне есть `fit-poisk.json`), сайт ведёт все шаги на ВЫПРАВЛЕННОМ листе с простой привязкой, а на исходный лист план ложится только через перспективу
(`gomografiya`, с изгибом — `izgib`). `tolshchina.to_px_fn` перспективу не читает, поэтому новый путь, получив `fit-poisk` и исходный лист, подгонял и судил план мимо рисунка — молча
(14w: рисунок уходил до 124 см). Здесь одно место, где по прогону берётся лист плана, и автопроверка, которая не даёт посчитать по перспективной привязке.

    list_po_progonu(opus, g) → {'g': лист плана, 'fit': простая привязка на нём, 'put': файл листа плана | None, 'vypryamlen': bool,
                                'v_px': точки плана (см) → px листа плана      — для судьи, подгонки и выбора,
                                'na_ishodnyj': точки плана (см) → px ИСХОДНОГО листа — для кадров, как на странице,
                                'px_na_ishodnyj': px листа плана → px исходного (для плана с другой привязкой на том же листе, напр. положение поиска)}
    trebovat_prostuyu(fit, kto) → fit; перспектива в привязке → ListPlanaOshibka (кадр и судья не считаются).

Отбор «поиск принят» — тот же, что у страницы (`kadr_proverki.gomografiya_poiska`), отображение — то же, что строит выправленный лист (`vypryamlenie.fun_fit2`)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.append(str(HERE))
import sostoyanie as SO  # noqa: E402  (T-20261206-15: привязка итога и привязка выправленного листа — из одного места)

AFFINNYE = SO.AFFINNYE


class ListPlanaOshibka(ValueError):
    pass


def trebovat_prostuyu(fit, kto: str):
    """автопроверка (P-068): функция, читающая только сдвиг и масштаб, получила привязку с перспективой — значит и лист у неё не тот, на котором живёт план."""
    if isinstance(fit, dict) and fit.get('found') != 'ne_prinyat' and (fit.get('gomografiya') or fit.get('izgib')):
        raise ListPlanaOshibka('%s: в привязке перспектива (gomografiya/izgib), эта функция её не читает; лист и привязку брать через list_plana.list_po_progonu' % kto)
    return fit


def _moduli():
    for p in (str(HERE), str(HERE.parent)):
        if p not in sys.path:
            sys.path.append(p)
    import kadr_proverki as KP
    import tolshchina as TL
    return KP, TL


def _json(p: Path):
    return json.loads(p.read_text(encoding='utf-8')) if p.is_file() else None


def list_po_progonu(opus, g: np.ndarray, Rv: dict | None = None) -> dict:
    """opus — папка прогона (`overlay/fit-ruki.json` или `fit.json`, при поиске формы ещё `overlay/fit-poisk.json`, `poisk-formy/`); g — ИСХОДНЫЙ лист."""
    KP, TL = _moduli()
    opus = Path(opus)
    osnova, _imya = SO.fit_itoga(opus)
    if osnova is None:
        raise ListPlanaOshibka('нет привязки прогона: %s' % (opus / 'overlay'))
    trebovat_prostuyu(osnova, 'привязка прогона')
    poisk = _json(opus / 'overlay' / 'fit-poisk.json')
    if KP.gomografiya_poiska(osnova, poisk) is None:                        # поиска нет, не принят или файл от другой привязки — страница берёт простую
        topx, _s = TL.to_px_fn(osnova)
        return {'g': g, 'fit': osnova, 'put': None, 'vypryamlen': False, 'v_px': topx, 'na_ishodnyj': topx,
                'px_na_ishodnyj': lambda Q: np.asarray(Q, float).reshape(-1, 2)}
    wh = osnova.get('sheet_px')
    if wh and [int(g.shape[1]), int(g.shape[0])] != [int(v) for v in wh]:
        raise ListPlanaOshibka('лист %dx%d не тот, на котором считалась привязка %s' % (g.shape[1], g.shape[0], wh))
    import cv2
    import vypryamlenie as VYP
    fun = VYP.fun_holsta(poisk)                                   # пиксель выправленного листа → исходного (холст мог быть расширен)
    put = opus / 'poisk-formy' / 'list-poisk.png'
    g2 = cv2.imread(str(put), cv2.IMREAD_GRAYSCALE) if put.is_file() else None          # лист, который видел сам сайт
    if g2 is None:
        put = None
        g2 = VYP.list_po_fit2(g, poisk, Rv or VYP.load_rules())[0]
    fit = SO.fit_lista_poiska(opus, osnova)
    trebovat_prostuyu(fit, 'привязка выправленного листа')
    topx, _s = TL.to_px_fn(fit)
    return {'g': g2, 'fit': fit, 'put': None if put is None else str(put), 'vypryamlen': True, 'v_px': topx,
            'na_ishodnyj': lambda P: np.asarray(fun(topx(P)), float), 'px_na_ishodnyj': lambda Q: np.asarray(fun(np.asarray(Q, float).reshape(-1, 2)), float)}
