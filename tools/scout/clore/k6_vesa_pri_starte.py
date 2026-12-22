#!/usr/bin/env python3
"""Веса к6 при старте машины Clore (Z99, 22.12, рабочий 5; запрос советнику — T-20261222-k6-clore/zapros-sovetniku-z103.md).

Зачем: образ к6 с весами внутри (29,8 ГиБ) на Clore не разворачивается (9 машин из 9 небелых за 45 мин, диагностика 101321: путь до ghcr 74 МБ/с, малый образ
хост поднимает за 76 с). Малый образ `Dockerfile.k6-clore` (основа без весов) + этот скрипт: 12 файлов графа (19,6 ГиБ) качаются на машине по ssh ИЗ Hugging Face
ровно тех ревизий, что в `worker_trellis.K6_REVS`. Только Clore: образ к6 для Salad (Dockerfile.k6, все веса внутри) не меняется.
Так же делает к4 на Clore (Dockerfile.clore-k4 + boot_wangp.py) и части (chasti_baza + clore_boot_parts.sh).

Один источник списка — `worker_trellis.k6_vesa()` → [(репозиторий, файл, ревизия)]. Здесь список не хранится:
  на pakardev:  python k6_vesa_pri_starte.py --spisok          # печатает список JSON из кода воркера
  на машине:    python k6_vesa_pri_starte.py < spisok.json     # качает; код возврата 0 — все файлы в кэше HF и читаются офлайн
Ключей и токенов скрипт не читает и не печатает (репозитории Comfy-Org открытые). Печатает строки «ZAMER …» — драйвер переносит их в свой лог.
"""
import concurrent.futures as cf
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HF_HOME = '/data/hf'                       # то же место, что в образе Dockerfile.k6 и у воркера (HF_HOME образа)
POTOKOV = 4                                # файлов одновременно: крупных 3 (8,79; 4,67 ГиБ), остальные мелкие
POPYTOK = 3


def _skachat_hf(repo: str, fajl: str, rev: str) -> str:
    """Один файл по закреплённой ревизии в кэш HF. Сеть включаем только здесь: сам воркер идёт с HF_HUB_OFFLINE=1."""
    os.environ['HF_HUB_OFFLINE'] = '0'
    os.environ.setdefault('HF_HOME', HF_HOME)
    from huggingface_hub import hf_hub_download
    return hf_hub_download(repo, fajl, revision=rev)


def _prochest_ofline(repo: str, fajl: str, rev: str) -> str:
    os.environ['HF_HUB_OFFLINE'] = '1'
    from huggingface_hub import hf_hub_download
    return hf_hub_download(repo, fajl, revision=rev, local_files_only=True)


def kachat(spisok: list, skachat=None, proverit=None, potokov: int = POTOKOV, pechat=print, sleep=time.sleep, clock=time.time) -> int:
    """Скачать все файлы списка; → код возврата (0 — все скачаны и прочитались офлайн). `skachat`/`proverit` подменяются в тесте."""
    skachat, proverit = skachat or _skachat_hf, proverit or _prochest_ofline
    spisok = [tuple(x) for x in spisok]
    if not spisok:
        pechat('ОШИБКА: пустой список весов')
        return 2
    t0 = clock()

    def odin(x):
        repo, fajl, rev = x
        for n in range(1, POPYTOK + 1):
            try:
                p = skachat(repo, fajl, rev)
                return x, p, os.path.getsize(p), ''
            except Exception as e:                       # сеть/диск: повтор с паузой, потом отказ с причиной
                err = f'{type(e).__name__}: {str(e)[:160]}'
                if n < POPYTOK:
                    sleep(5 * n)
        return x, '', 0, err

    ok_, bad = [], []
    with cf.ThreadPoolExecutor(max_workers=max(1, potokov)) as ex:
        for x, p, size, err in ex.map(odin, spisok):
            (ok_ if p and size > 0 else bad).append((x, size, err))
            pechat(f'ZAMER файл {x[0]}/{x[1]}: ' + (f'{size / 2**20:.0f} МиБ' if p and size > 0 else f'ОТКАЗ {err}'))
    sek = max(clock() - t0, 0.001)
    baj = sum(s for _, s, _ in ok_)
    pechat(f'ZAMER веса: {baj / 2**20:.0f} МиБ за {sek:.0f} с = {baj * 8 / 1e6 / sek:.0f} Мбит/с, файлов {len(ok_)} из {len(spisok)}')
    if bad:
        pechat('ОТКАЗ: не скачаны: ' + ', '.join(f'{x[1]}' for x, _, _ in bad))
        return 1
    net = []
    for x in spisok:                                     # как проверка сборки образа: все файлы тех же ревизий читаются офлайн
        try:
            proverit(*x)
        except Exception as e:
            net.append(f'{x[1]} ({type(e).__name__})')
    if net:
        pechat('ОТКАЗ: не читаются офлайн: ' + ', '.join(net))
        return 1
    pechat(f'ZAMER готово: {len(spisok)} файлов в {os.environ.get("HF_HOME", HF_HOME)}, офлайн читаются')
    return 0


def spisok_iz_koda() -> list:
    """На pakardev: список из кода воркера (единственный источник; образ и тесты сверяют его же)."""
    sys.path.insert(0, os.path.join(HERE, '..', 'salad', 'trellis'))
    import worker_trellis
    return [list(x) for x in worker_trellis.k6_vesa()]


if __name__ == '__main__':
    if '--spisok' in sys.argv[1:]:
        print(json.dumps(spisok_iz_koda()))
        sys.exit(0)
    try:
        sp = json.loads(sys.stdin.read())
    except ValueError:
        print('ОШИБКА: на входе нужен список JSON [[репозиторий, файл, ревизия], …]')
        sys.exit(2)
    sys.exit(kachat(sp))
