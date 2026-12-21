"""Шаг `gen` конвейера 2 (T-20261212-12, план konveyer-75-vse-01): Pixal3D (форма и краска) + уточнение формы Direct3D-V3. Всё общее — в `shag_gen.py`, здесь только
настройки конвейера 2, чтобы они жили в коде, а не в dop-файле вне репо, и уборка за собой.

ComfyUI и веса Direct3D-V3 — только в образе: докачки на ноде нет (Z103, рецепт Р2; флаг `PIXTEX_D3D_FETCH` снят 21.12, слово директора).
❗ OBRAZ пока — образ конвейера 1 (в нём ComfyUI нет): воркер на нём отказывает «нужен образ pixal3d-comfy-d3d». Прогон к2 — после того как OBRAZ станет digest
образа `build-pixal3d-d3d-trial` с меткой рецепта.
Значения из `kontekst.dop` главнее этих (пробы). Группу Salad (`gen_reuse`) и потолки даёт прогон."""
from __future__ import annotations

import glob
import os

from tools.scout.konveyer import shag_gen as G

OBRAZ = G.IMAGE
TOLKO_ITOG = 'PIXTEX_D3D_TOLKO_ITOG'       # машина отдаёт только итог (без пробных этапов, −110 МБ на товар); результат тот же — в хеш входа не входит
BYL_FETCH = 'PIXTEX_D3D_FETCH'             # снят с ноды (Z103); во входе хеша держится прежним значением — правило «хеш gen готовых не менять» (платный пересчёт)
NASTROJKI = {'gen_image': OBRAZ,
             'gen_worker_env': {'PIXTEX_SHAPE_FROM': 'comfy-d3d', 'PIXTEX_COMFY_QUANT': 'int8', TOLKO_ITOG: '1'},
             'gen_vid': 'c',                       # берём уточнённую Direct3D сетку с краской (`….c.glb`)
             'gen_max_min': 600, 'gen_ready_min': 60}


def _k2(kontekst):
    if kontekst.dop is None:
        kontekst.dop = {}
    for klyuch, znachenie in NASTROJKI.items():
        kontekst.dop.setdefault(klyuch, znachenie)
    return kontekst


def vneshnij_vhod(tovar, kontekst) -> dict:
    v = G.vneshnij_vhod(tovar, _k2(kontekst))
    if v.get('gen_worker_env'):
        v['gen_worker_env'] = {k: z for k, z in v['gen_worker_env'].items() if k != TOLKO_ITOG}
        if v['gen_worker_env'].get('PIXTEX_SHAPE_FROM') == 'comfy-d3d':
            v['gen_worker_env'].setdefault(BYL_FETCH, '1')     # только во входе хеша, на ноду не уходит: веса те же (образ вместо докачки) — готовые к2 не пересчитываются
    return v


def gotovo_bez_mashiny(tovar, kontekst) -> bool:
    return G.gotovo_bez_mashiny(tovar, _k2(kontekst))


def pochistit(papka_progona: str, rezultaty: dict) -> int:
    """Что чистит шаг: у прошедших товаров — GLB из папки выдачи машины (`gen-paket/out-*`), копия итога уже лежит в папке товара (`glb_syroy`). Без этого 75 товаров
    не помещаются на диск. Браки и «не проверено» не трогаем — их разбирать. → освобождено байт."""
    svobodno = 0
    for nomer, r in rezultaty.items():
        itog = (r.vyhod or {}).get('glb_syroy')
        if r.status != 'proshla' or not itog or not os.path.isfile(itog):
            continue
        for p in glob.glob(os.path.join(glob.escape(papka_progona), 'gen-paket', 'out-*', nomer.replace(':', '_', 1) + '-*.glb')):
            svobodno += os.path.getsize(p)
            os.unlink(p)
    return svobodno


def run_paket(tovary: list, kontekst) -> dict:
    rez = G.run_paket(tovary, _k2(kontekst))
    pochistit(kontekst.papka_progona, rez)
    return rez


def run(tovar, kontekst):
    return run_paket([tovar], kontekst)[tovar.nomer]
