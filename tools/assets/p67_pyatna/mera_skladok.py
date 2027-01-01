#!/usr/bin/env python3
"""mera_skladok.py — Z4306 (этап 2 «Пятна», Астра №11: «исчезли пятна, складки сохранились»). Мера для исполнителя удаления пятен (Z4250, p15):
после правки складки мягкой мебели (тени швов, перегибы) и плетение ткани НЕ сглажены. Правило и код, без номеров товаров; живые этапы и паспорта не трогает.

Вход: кадр обивки до и после (RGB uint8, одного размера), маска детали `own` (bool), маска `pyatna` (bool) — область, где исполнителю ПОЗВОЛЕНО менять картинку
(найденные пятна вместе с его запасом правки; вне неё картинка не должна меняться по сути). Две энергии яркости L (Lab):
  • плетение — высокочастотная энергия, ровно как у зерна ткани: |L − размытие σ=2| (`zerno_ostrova.hf_karta`, один источник определения);
  • складки — полоса средних частот |размытие σ=2 − размытие σ=10| (тени швов, перегибы, ложбины; плетение её почти не задевает, плавный фон — тоже).
Правило (оба порога названы до прогона, под результат не менять):
  1. ВНЕ области правки: энергия ПОСЛЕ ≥ DOLYA_SOHRAN (0,9) от энергии ДО — отдельно для плетения и для складок. Меньше — FAIL `pletenie_sglazheno` / `skladki_sglazheny`.
  2. ВНУТРИ области правки (ядро, без переходной каймы): энергия ПОСЛЕ ≤ VNUTRI_MAKS × энергии соседней чистой ткани ПОСЛЕ (кольцо шириной KOLCO вокруг области правки).
     Больше — FAIL `v_pyatne_bolshe_soseda`, НО только если рисунок в пятне после правки грубее и соседа, и самого себя «до» (проба 01.01 на настоящих рогожке и букле: область правки бывает
     в полдетали, её рисунок от природы грубее узкого кольца — правка, ничего не добавившая, не должна краснеть): шум, полосы, след инструмента.
     VNUTRI_MAKS = 1,10: «не больше» из задания + 10 % на шум оценки по малой площади (без допуска одинаково правильная заливка краснела бы от случайности).
Честность: мало пикселей вне/внутри/в кольце или «до» без рисунка (энергия ≈ 0) — UNKNOWN с причиной, не «годен». Пятен нет (`pyatna` пуста) — проверяется только п.1 (картинка должна не измениться).
Запуск: модуль библиотечный — `izmerit(do, posle, own, pyatna)`; тест рядом: python -I -B -m pytest tools/assets/p67_pyatna/test_mera_skladok.py -q -p no:cacheprovider."""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zerno_ostrova as Z  # noqa: E402

SIGMA_HF = Z.SIGMA_HF         # плетение: тот же σ=2, что у зерна
SIGMA_SKL_MALYJ = 2.0         # складки: полоса между двумя размытиями
SIGMA_SKL_BOLSHOJ = 10.0
DOLYA_SOHRAN = 0.9            # вне области правки: после ≥ 0,9 × до
VNUTRI_MAKS = 1.10            # внутри: после ≤ 1,10 × соседняя чистая ткань (после); 1,0 из задания + 10 % на шум оценки
ZAPAS_PYATNA = 6              # px: переходная кайма вокруг области правки — ни в «вне», ни в «внутри»
KOLCO = 24                    # px: ширина кольца «соседняя чистая ткань» (за каймой)
ERODE_DETALI = 4              # px: край детали не считаем (соседние детали, швы атласа)
ERODE_YADRO = 6               # px: ядро пятна — отступ от края области правки = 3σ размытия зерна: шов «правленое/нетронутое» в ядро не попадает (проба 01.01: при 2 px шов краснил чистую заливку)
MIN_PX_VNE = 4000             # минимум px «вне области правки»
MIN_PX_YADRO = 200            # минимум px ядра
MIN_PX_KOLCO = 400            # минимум px кольца
EPS_ENERGIYA = 1e-4           # «до» ниже этого — рисунка нет, отношение не определено


def energii(rgb):
    """→ (плетение HxW, складки HxW): карты энергии яркости L"""
    lab = cv2.cvtColor(rgb.astype(np.float32) / 255.0, cv2.COLOR_RGB2Lab)
    L = lab[..., 0]
    g2 = cv2.GaussianBlur(L, (0, 0), SIGMA_SKL_MALYJ)
    g10 = cv2.GaussianBlur(L, (0, 0), SIGMA_SKL_BOLSHOJ)
    return Z.hf_karta(rgb), np.abs(g2 - g10)


def _yadro(maska, px):
    k = np.ones((2 * px + 1, 2 * px + 1), np.uint8)
    return cv2.erode(maska.astype(np.uint8), k).astype(bool)


def _rasshirit(maska, px):
    k = np.ones((2 * px + 1, 2 * px + 1), np.uint8)
    return cv2.dilate(maska.astype(np.uint8), k).astype(bool)


def oblasti(own, pyatna):
    """→ dict масок: vne (вне области правки, кайма исключена), yadro (внутри), kolco (соседняя чистая ткань). Всё внутри детали без её края."""
    det = _yadro(own, ERODE_DETALI)
    if pyatna.any():
        zapas = _rasshirit(pyatna, ZAPAS_PYATNA)
        kolco = _rasshirit(pyatna, ZAPAS_PYATNA + KOLCO) & ~zapas & det
        return dict(vne=det & ~zapas, yadro=_yadro(pyatna, ERODE_YADRO) & det, kolco=kolco)
    return dict(vne=det, yadro=np.zeros_like(det), kolco=np.zeros_like(det))


def dolya_ok(do, posle):
    """п.1: после ≥ DOLYA_SOHRAN × до (граница включительно)"""
    return posle >= DOLYA_SOHRAN * do


def vnutri_ok(yadro, kolco, do_yadro):
    """п.2: ядро пятна после правки не грубее соседней чистой ткани (граница включительно) ИЛИ не грубее, чем было до правки (правка не добавила рисунка:
    область правки бывает большой и рисунок в ней от природы грубее узкого кольца — честно краснеет только добавленное: шум, полосы, след инструмента)"""
    return yadro <= VNUTRI_MAKS * kolco or yadro <= VNUTRI_MAKS * do_yadro


def _sred(karta, maska):
    return float(karta[maska].mean())


def izmerit(do, posle, own, pyatna):
    """→ dict(status OK|FAIL|UNKNOWN, prichina, pletenie{do,posle,dolya,ok}, skladki{…}, vnutri{pletenie,skladki,kolco_…,ok}, px{vne,yadro,kolco}).
    do, posle — RGB uint8 HxWx3 одного размера; own, pyatna — bool HxW (pyatna ⊆ own не требуется: считается только внутри детали)."""
    do, posle = np.asarray(do), np.asarray(posle)
    own, pyatna = np.asarray(own, bool), np.asarray(pyatna, bool)
    if do.shape != posle.shape or do.ndim != 3 or do.shape[2] != 3 or own.shape != do.shape[:2] or pyatna.shape != own.shape:
        raise ValueError(f'размеры не совпадают: до {do.shape}, после {posle.shape}, деталь {own.shape}, пятна {pyatna.shape}')
    ob = oblasti(own, pyatna & own)
    px = {k: int(v.sum()) for k, v in ob.items()}
    r = dict(status='UNKNOWN', prichina='', px=px)
    if px['vne'] < MIN_PX_VNE:
        r['prichina'] = f'вне области правки мало пикселей ({px["vne"]} < {MIN_PX_VNE}): меру дать нельзя'
        return r
    if pyatna.any() and (px['yadro'] < MIN_PX_YADRO or px['kolco'] < MIN_PX_KOLCO):
        r['prichina'] = f'пятно или его кольцо мало (ядро {px["yadro"]} < {MIN_PX_YADRO} или кольцо {px["kolco"]} < {MIN_PX_KOLCO} px): «внутри» проверить нельзя'
        return r
    hf0, sk0 = energii(do)
    hf1, sk1 = energii(posle)
    plohie = []
    for imya, e0, e1, kod in (('pletenie', hf0, hf1, 'pletenie_sglazheno'), ('skladki', sk0, sk1, 'skladki_sglazheny')):
        a, b = _sred(e0, ob['vne']), _sred(e1, ob['vne'])
        if a < EPS_ENERGIYA:
            r[imya] = dict(do=a, posle=b, dolya=None, ok=None, primechanie='«до» без рисунка — отношение не определено')
            continue
        ok = bool(dolya_ok(a, b))
        r[imya] = dict(do=a, posle=b, dolya=b / a, ok=ok)
        if not ok:
            plohie.append(f'{kod}: вне области правки {imya} после/до = {b / a:.3f} < {DOLYA_SOHRAN}')
    if r['pletenie']['ok'] is None and r['skladki']['ok'] is None:
        r['prichina'] = 'до правки вне области правки нет рисунка ни плетения, ни складок (энергия ≈ 0): сравнивать не с чем'
        return r
    if pyatna.any():
        v = dict(pletenie=_sred(hf1, ob['yadro']), skladki=_sred(sk1, ob['yadro']), kolco_pletenie=_sred(hf1, ob['kolco']), kolco_skladki=_sred(sk1, ob['kolco']),
                 do_pletenie=_sred(hf0, ob['yadro']), do_skladki=_sred(sk0, ob['yadro']))
        v['ok_pletenie'] = bool(vnutri_ok(v['pletenie'], v['kolco_pletenie'], v['do_pletenie']))
        v['ok_skladki'] = bool(vnutri_ok(v['skladki'], v['kolco_skladki'], v['do_skladki']))
        v['ok'] = v['ok_pletenie'] and v['ok_skladki']
        r['vnutri'] = v
        if not v['ok']:
            plohie.append('v_pyatne_bolshe_soseda: в пятне после правки ' + ('плетение ' if not v['ok_pletenie'] else '') + ('складки ' if not v['ok_skladki'] else '')
                          + f'грубее соседней чистой ткани более чем в {VNUTRI_MAKS} раза')
    r['status'] = 'FAIL' if plohie else 'OK'
    r['prichina'] = '; '.join(plohie)
    return r
