"""Шаг `gen` конвейера 6т (Z116; владелец TG 5155/5158 24.12: «форму делай треллис вместо pixal3d, затем покраска ультратекс и цвет к фото, пиксели не переноси»):
граф к6 владельца целиком, форму делает TRELLIS.2 (worker_trellis.ComfyK6TBackend, PIXTEX_SHAPE_FROM=k6t; граф — k6t_prompt). Всё общее — в `shag_gen_k6.py`.

Образ по площадке: Salad — `Dockerfile.k6t` (веса графа к6т внутри, digest — shag_gen.K6T_IMAGE после сборки; пусто — машину не запускаем);
Clore — k6-clore без весов (shag_gen.K6_CLORE_IMAGE), веса k6_vesa_sha('k6t') качает скрипт драйвера Clore при старте. Образ к6 (Pixal3D) не берём: в нём нет TRELLIS.2.
Значения из `kontekst.dop` главнее этих (пробы). Группу Salad и потолки даёт прогон. Режим входит в настройки задания — готовое к6 к6т не подменяет."""
from __future__ import annotations

from tools.scout.konveyer import shag_gen as G
from tools.scout.konveyer import shag_gen_k6 as K6

REZHIM = 'k6t'
OBRAZ = G.K6T_IMAGE
NASTROJKI = {**K6.NASTROJKI, 'gen_image': OBRAZ, 'gen_worker_env': {'PIXTEX_SHAPE_FROM': REZHIM, 'PIXTEX_COMFY_QUANT': 'int8'}}


def nastrojki(kontekst) -> dict:
    """Настройки к6т; образ — по площадке прогона (Clore — без весов, Salad — Dockerfile.k6t)."""
    return {**NASTROJKI, 'gen_image': G.K6_CLORE_IMAGE if G.na_clore(kontekst.dop or {}) else OBRAZ}


def graf_sha() -> str:
    return K6.graf_sha(REZHIM)


def vneshnij_vhod(tovar, kontekst) -> dict:
    return G.vneshnij_vhod(tovar, K6._k6(kontekst, nastrojki(kontekst)))


def gotovo_bez_mashiny(tovar, kontekst) -> bool:
    return G.gotovo_bez_mashiny(tovar, K6._k6(kontekst, nastrojki(kontekst)))


def run_paket(tovary: list, kontekst) -> dict:
    return K6.run_paket(tovary, kontekst, nastrojki(kontekst), REZHIM)


def run(tovar, kontekst):
    return run_paket([tovar], kontekst)[tovar.nomer]
