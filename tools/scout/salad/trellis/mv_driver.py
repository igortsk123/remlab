#!/usr/bin/env python3
"""Драйвер пути «несколько фото» (mv): `trellis_trial.py --model pixal3d` с бэкендом Pixal3D MV (`worker_trellis.Pixal3DMVBackend`) — T-20261212-09.

Прежде — `build_mv.py`: три копии вне репозитория с зашитым путём к рабочей копии, копия воркера собиралась на лету, веса `_mv` и `einops` докачивались на машине.
Теперь: код — в репозитории (бэкенд в `worker_trellis.py`, этот файл — обвязка), путь к воркеру — из репозитория (`trellis_trial.worker_command` без аргументов),
веса `_mv` и `einops` — в образе `Dockerfile.pixal3d-mv`; на машине ни докачки, ни pip. Запуск — как у `trellis_trial.py` (те же аргументы, `--model pixal3d`):
  mv_driver.py --model pixal3d --image <образ pixal3d-mv по digest> --inputs <папка входов mv> --skus … --apply
Вход задания — PNG первого ракурса с приклеенным zip (`transforms.json` + ракурсы), как делает шаг `put` (`mv_vhody`).

Что добавлено к общему драйверу:
  • повтор опроса Salad при разовом обрыве связи (10.12 21:36: обрыв SSL при опросе группы гасил машину; создание группы не повторяем);
  • `MV_RETRY` (артикулы через пробел) — второе зерно формы этим товарам (шаг 2а плана конвейера);
  • нода с драйвером из `bad_drivers_mv` профиля (`rules/salad-resources.json`) пересаживается до заданий (`kit_driver.DriverGate`);
  • группа создаётся телом `build_body(..., mv=True)`: PIXAL3D_MV=1, без pip на старте, без докачки весов.
Проба старым способом (веса докачиваются на машине) — только явным `MV_ALLOW_DOWNLOAD=1` в окружении драйвера и образом без весов.
"""
from __future__ import annotations

import http.client
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _patch(TT, MG, sleep=time.sleep) -> None:
    """Подмены общего драйвера (вынесены, чтобы тестировать без сети): повтор опроса, второе зерно, тело группы mv."""
    raw_api = MG.api

    def api_s_povtorom(path, method='GET', body=None):
        tries = 8 if method == 'GET' or path.endswith(('/start', '/stop')) else 1      # создание группы не повторяем
        for i in range(tries):
            try:
                return raw_api(path, method, body)
            except (OSError, http.client.HTTPException) as e:
                if i == tries - 1:
                    raise
                print(f'обрыв связи с Salad ({type(e).__name__}), повтор {i + 1}', flush=True)
                sleep(15)

    MG.api = api_s_povtorom
    TT.BAD_DRIVERS_KEY = 'bad_drivers_mv'                 # негодный драйвер ноды пересаживаем до заданий (список — в профиле пути)
    jobs_of = TT.build_jobs

    def jobs_retry(skus, plan, inputs, seed=42):          # повтор огрехов формы: товарам из MV_RETRY — зерно на 1 больше
        retry = set(os.environ.get('MV_RETRY', '').split())
        return [dict(j, seed=seed + 1, job_id=f'{j["sku"].replace(":", "_")}-{j["res"]}-{seed + 1}-{j["rep"]}') if j['sku'] in retry else j
                for j in jobs_of(skus, plan, inputs, seed)]

    TT.build_jobs = jobs_retry
    body = TT.build_body
    TT.build_body = lambda *a, **k: body(*a, **{**k, 'mv': True})


def main(argv: list | None = None) -> int:
    import trellis_trial as TT          # первым: добавляет salad/ в sys.path
    import migrate_groups as MG
    _patch(TT, MG)
    sys.argv = [os.path.join(HERE, 'trellis_trial.py'), *(sys.argv[1:] if argv is None else argv)]
    return TT.main()


if __name__ == '__main__':
    raise SystemExit(main())
