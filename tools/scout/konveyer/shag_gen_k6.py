"""Шаг `gen` конвейера 6 (Z99, T-20261221-k6-3dprint; владелец TG 3792/3798): граф владельца ComfyUI-3DPrintNodes «Pixal3D + Direct3D-V3 + UltraTex» целиком —
форма и краска одним заходом на машине (worker_trellis.ComfyK6Backend, PIXTEX_SHAPE_FROM=k6). Всё общее — в `shag_gen.py`, здесь только настройки конвейера 6.

Вход — наша вырезка (шаг put), её альфа — маска предмета графа. Дорога только «одно фото»: граф владельца берёт один кадр.
Образ — `Dockerfile.k6` (сборка `build-k6-trial.yml`, только digest); образ v2 несёт ВСЕ веса графа (рецепт Р2), машина ничего не качает.
Значения из `kontekst.dop` главнее этих (пробы). Группу Salad и потолки даёт прогон."""
from __future__ import annotations

import os
import re
import sys

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import pamyat as PM
from tools.scout.konveyer import shag_gen as G

OBRAZ = G.K6_IMAGE         # digest образа к6 — в shag_gen.py (образы — в одном месте); пусто — шаг не запускает машину
NASTROJKI = {'gen_image': OBRAZ,
             'gen_worker_env': {'PIXTEX_SHAPE_FROM': 'k6', 'PIXTEX_COMFY_QUANT': 'int8'},
             'gen_max_min': 600, 'gen_ready_min': 60}


def graf_sha() -> str:
    """Сумма графа к6 воркера (K6_PROMPT, как у сторожа драйвера) — в паспорт вместо суммы графа конвейера 1."""
    try:
        sys.path.insert(0, G.TRELLIS_DIR)
        import trellis_trial as TT
        src = open(os.path.join(G.TRELLIS_DIR, 'worker_trellis.py'), encoding='utf-8').read()
        m = re.search(r"K6_PROMPT = json\.loads\(r'''(.*?)'''\)", src, re.S)
        import json
        return TT.graph_canon_sha(json.loads(m.group(1))) if m else 'neizvestno'
    except Exception:  # noqa: BLE001
        return 'neizvestno'


def _k6(kontekst):
    if kontekst.dop is None:
        kontekst.dop = {}
    for klyuch, znachenie in NASTROJKI.items():
        if znachenie:
            kontekst.dop.setdefault(klyuch, znachenie)
    return kontekst


def oshibka_obraza(dop: dict) -> str:
    """Конвейер 6 — только образ к6 по digest: образ к1 без пакета узлов и pymeshfix упал бы после оплаченного прогрева."""
    obraz = str(dop.get('gen_image') or '')
    if not re.search(r'@sha256:[0-9a-f]{64}$', obraz):
        return 'не подключено: нет digest образа к6 (shag_gen_k6.OBRAZ или dop.gen_image) — машину не запускаем'
    if obraz == G.IMAGE:
        return 'не подключено: gen_image — образ конвейера 1, а к6 нужен образ Dockerfile.k6'
    return ''


PULL_SLOW = re.compile(r'группа остановлена: pull_slow\b')


def pull_slow_kak_net_mashiny(rez: dict, dop: dict) -> None:
    """Образ к6 (29,8 ГиБ) на Salad не скачался до запуска: сторож `pull_slow` погасил группу (машина застряла в creating, платили 0, до running деньги не идут).
    Для замены на Clore (`vzamen_clore`, P-072) это то же «Salad не дал машину»: run.py узнаёт его по словам `группа остановлена: no_machine` — дописываем их, как к3/к5.
    Только Salad (на Clore повторно не уводим) и только непрошедшие товары; прочие остановки (потолок денег, отказ задания) не трогаем."""
    if G.na_clore(dop):
        return
    for r in rez.values():
        if r.status != 'proshla' and PULL_SLOW.search(r.prichina or '') and not PM.NET_MASHINY.search(r.prichina or ''):
            r.prichina = f'{r.prichina}; группа остановлена: no_machine (образ к6 не скачался до запуска, pull_slow; платили 0)'


def vneshnij_vhod(tovar, kontekst) -> dict:
    return G.vneshnij_vhod(tovar, _k6(kontekst))


def gotovo_bez_mashiny(tovar, kontekst) -> bool:
    return G.gotovo_bez_mashiny(tovar, _k6(kontekst))


def run_paket(tovary: list, kontekst) -> dict:
    _k6(kontekst)
    err = oshibka_obraza(kontekst.dop)
    if err:
        return {t.nomer: K.ne_provereno(err) for t in tovary}
    rez = G.run_paket(tovary, kontekst)
    pull_slow_kak_net_mashiny(rez, kontekst.dop)
    sha = graf_sha()
    for r in rez.values():
        gen = (r.pasport or {}).get('gen')
        if isinstance(gen, dict) and 'graf_sha' in gen:
            gen['graf_sha'] = sha
    return rez


def run(tovar, kontekst):
    return run_paket([tovar], kontekst)[tovar.nomer]
