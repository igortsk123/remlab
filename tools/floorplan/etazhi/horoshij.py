"""Что такое «хороший план» — одно определение для 2D и 3D (T-20261204-64; советы 217, 222, 227, 228; план `try-mesto-plana-01`).

ЗАЧЕМ. Число «хороших» считали скрипты задач, а не код. Для 3D-картинок сверху место нельзя судить по линиям стен (план по краям пола ложится на линии и неверен, T-44),
поэтому место там подтверждает силуэт квартиры «не-фон».

ОПРЕДЕЛЕНИЕ — одна функция `horoshij` (её зовут и 2D, и 3D через `ocenka`; свой порог нигде больше не пишется), выключатель opredelenie, env MESTO_OPREDELENIE:
    В0 (по умолчанию) — место верное И стен плана «на линии» ≥ HOROSHIJ_STEN_DOLYA по числу;
    В3 (владелец TG 5178, T-56) — В0 И нет ни одной внутренней стены длиннее 2 м, у которой новая мерка «мимо», а нынешняя не «на линии».

МЕСТО (`ocenka`): 2D — статус наложения «легло» (план М, до подтяжки стен); 3D (kind render_3d) — IoU силуэта «не-фон» с силуэтом плана М ≥ SILUET_IOU_MIN,
только под выключателем MESTO_3D=1 (ВЫКЛ — 3D хорошими не бывают).
СТЕНЫ — план И (итоговый). На 2D в долю действует режим Д (`os_po_secheniyam.steny_na_linii`, свой выключатель); на 3D — только нынешняя мерка (Д глазом проверен на 2D).

Силуэт видит контур, внутренних стен не видит (T-54). Чистые функции, на диск не пишут; сборка тура их не зовёт."""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import os_po_secheniyam as OS  # noqa: E402
import vypryamlenie as V  # noqa: E402

HOROSHIJ_STEN_DOLYA = 0.8
SILUET_IOU_MIN = 0.90
FON_DOPUSK = 18             # «не фон»: хотя бы один канал отличается от цвета края картинки больше этого (T-44, записано до счёта, не подбирался)
VID_3D = 'render_3d'
KRAJ_BALKONA = 'край балкона'   # класс walls.csv от `kraj_balkona.pometit` (T-20261207-04): стена на тонкой линии ограждения — не штраф и не зачёт
MESTO_3D_VKL = os.environ.get('MESTO_3D') == '1'    # ВЫКЛЮЧАТЕЛЬ правила «3D сверху»; по умолчанию ВЫКЛ
OPREDELENIYA = ('В0', 'В3')   # буква «В» — русская
OPREDELENIE = os.environ.get('MESTO_OPREDELENIE', 'В0').replace('B', 'В')    # ВЫКЛЮЧАТЕЛЬ определения «хороший»; латинская B читается как русская, прочее — ошибка
V3_STENA_CM = 200           # «длинная» внутренняя стена в В3 — строго длиннее (T-56)


def siluet_ne_fon(bgr: np.ndarray, S_plan: np.ndarray, k: int) -> np.ndarray:
    """всё, что отличается от цвета фона (медиана по краю картинки) → закрытие k×k → заливка дыр → компонента с наибольшим пересечением с планом (uint8 0/1)."""
    import cv2
    from scipy.ndimage import binary_fill_holes
    h, w = bgr.shape[:2]
    r = max(2, int(0.01 * min(h, w)))
    kraj = np.concatenate([bgr[:r].reshape(-1, 3), bgr[-r:].reshape(-1, 3), bgr[:, :r].reshape(-1, 3), bgr[:, -r:].reshape(-1, 3)])
    fon = np.median(kraj, axis=0)
    m = (np.abs(bgr.astype(np.int16) - fon.astype(np.int16)).max(axis=2) > FON_DOPUSK).astype(np.uint8)
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    m = binary_fill_holes(cv2.morphologyEx(m, cv2.MORPH_CLOSE, ker) > 0).astype(np.uint8)
    n, lab = cv2.connectedComponents(m, connectivity=8)
    if n <= 1:
        return m
    j = 1 + int(np.argmax([int(((lab == i) & (S_plan > 0)).sum()) for i in range(1, n)]))
    return (lab == j).astype(np.uint8)


def siluet_iou(plan: dict, bgr: np.ndarray, fit: dict, R: dict | None = None) -> float:
    """IoU силуэта плана (стены по осям и толщине, заливка) с силуэтом «не-фон» картинки. `bgr` — тот цветной лист, к которому относится привязка `fit`."""
    R = R or V.load_rules()
    S_plan = V.silhuet_plana(plan, fit, bgr.shape, R)
    _P, _K, bb = V.tochki_plana(plan, fit)
    k = max(5, int(R['forma_zakrytie_dolya'] * math.hypot(bb[2] - bb[0], bb[3] - bb[1])) | 1)      # то же ядро, что у силуэта плана
    a, b = S_plan > 0, siluet_ne_fon(bgr, S_plan, k) > 0
    return float((a & b).sum()) / max(float((a | b).sum()), 1.0)


def vnutrennie(plan: dict) -> set:
    """внутренние стены плана — всё, что не помечено наружным (дословно T-56)."""
    return {str(w['id']) for lv in plan['levels'] for w in lv['walls'] if w.get('kind') != 'exterior'}


def mimo_obeih(nyneshnie: dict, novye: list, plan: dict) -> list:
    """стены, из-за которых В3 снимает план: внутренняя, длиннее V3_STENA_CM, новая мерка «мимо» И нынешняя не «на линии» (дословно T-56: `mery` + `obe_mimo`)."""
    po_id = {str(s['id']): s for s in novye}
    nyn = {str(i): k for i, k in nyneshnie.items()}
    if not set(nyn) <= set(po_id):
        raise ValueError('новая мерка не про те стены: нет ' + ', '.join(sorted(set(nyn) - set(po_id))[:5]))
    vn = vnutrennie(plan)
    return sorted(i for i in nyn if i in vn and po_id[i]['dlina_cm'] > V3_STENA_CM and po_id[i]['klass'] == OS.MIMO and nyn[i] != OS.NA_LINII)


def horoshij(mesto_verno: bool, na_linii: int, vsego: int, nyneshnie: dict | None = None, novye: list | None = None, plan: dict | None = None,
             opredelenie: str | None = None) -> bool:
    """ЕДИНСТВЕННОЕ определение «хороший», общее для 2D и 3D. mesto_verno — место подтверждено; na_linii из vsego — засчитанные стены плана И.
    Для В3 нужны ещё нынешние классы по стенам, новая мерка (`os_po_secheniyam.izmerit(…)['steny']`) и план И; без них — ошибка, а не «да»."""
    opredelenie = OPREDELENIE if opredelenie is None else opredelenie
    if opredelenie not in OPREDELENIYA:
        raise ValueError('определение «хороший» неизвестно: %r (есть %s)' % (opredelenie, ', '.join(OPREDELENIYA)))
    if opredelenie == 'В3' and (nyneshnie is None or not novye or plan is None):
        raise ValueError('для В3 нужны нынешние классы стен, новая мерка и план')
    if not (mesto_verno and vsego > 0 and na_linii / vsego >= HOROSHIJ_STEN_DOLYA):
        return False
    return opredelenie != 'В3' or not mimo_obeih(nyneshnie, novye, plan)


def ocenka(kind: str, status: str, nyneshnie: dict, novye: list = (), siluet: float | None = None, vkl_3d: bool | None = None, vkl_d: bool | None = None,
           plan: dict | None = None, opredelenie: str | None = None) -> dict:
    """Место и стены одного листа → `horoshij`. kind — вид листа от читателя; status — статус наложения плана М; nyneshnie — {id стены: класс} нынешней мерки плана И
    (walls.csv); novye — `os_po_secheniyam.izmerit(…)['steny']` плана И (режим Д на 2D и условие В3); siluet — `siluet_iou` плана М (только 3D); plan — план И (только В3).
    vkl_3d / vkl_d / opredelenie — None = по выключателям. → {'mesto_verno', 'sten_na_linii', 'sten', 'horoshij'}"""
    nyneshnie = {i: k for i, k in nyneshnie.items() if k != KRAJ_BALKONA}      # нет такого класса (выключено) — словарь тот же
    if kind == VID_3D:
        vkl_3d = MESTO_3D_VKL if vkl_3d is None else vkl_3d
        mesto = bool(vkl_3d and siluet is not None and siluet >= SILUET_IOU_MIN)        # статус по линиям на 3D место не подтверждает и не отменяет
        steny = OS.steny_na_linii(nyneshnie, [], vkl=False)
    else:
        mesto = status == 'легло'
        steny = OS.steny_na_linii(nyneshnie, list(novye), vkl=vkl_d)
    n, vsego = len(steny['na_linii']), steny['vsego']
    return {'mesto_verno': mesto, 'sten_na_linii': n, 'sten': vsego, 'horoshij': horoshij(mesto, n, vsego, nyneshnie, list(novye) or None, plan, opredelenie)}
