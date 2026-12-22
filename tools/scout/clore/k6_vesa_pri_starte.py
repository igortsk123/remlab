#!/usr/bin/env python3
"""Веса к6 при старте машины Clore (Z99, 22.12, рабочий 5; запрос — T-20261222-k6-clore/zapros-sovetniku-z103.md, ответ советника 310 — otvet-sovetnika-z103.md).

Зачем: образ к6 с весами внутри (29,8 ГиБ) на Clore не разворачивается (9 машин из 9 небелых за 45 мин, диагностика 101321: путь до ghcr 74 МБ/с, малый образ
хост поднимает за 76 с). Малый образ `Dockerfile.k6-clore` (основа без весов) + этот скрипт: 12 файлов графа (19,6 ГиБ) качаются на машине по ssh ИЗ Hugging Face
ровно тех ревизий, что в `worker_trellis.K6_REVS`, и сверяются по sha256 из `worker_trellis.K6_SHA256` (не по размеру). Только Clore, только образ `k6-clore-…`:
образ к6 для Salad (Dockerfile.k6, все веса внутри) не меняется. Скрипт НЕ в образе: его кладёт на машину драйвер Clore по ssh; на него ссылается только `tools/scout/clore/*`
(тест-сторож — по `tools/scout/salad`). Сеть — только здесь: воркер стартует отдельным процессом с HF_HUB_OFFLINE=1.

Один источник списка — `worker_trellis.k6_vesa_sha()` → [(репозиторий, файл, ревизия, sha256, размер)]. Здесь список не хранится:
  на pakardev:  python k6_vesa_pri_starte.py --spisok          # печатает список JSON из кода воркера
  на машине:    python k6_vesa_pri_starte.py < spisok.json     # качает и сверяет; код возврата:
                0 — все файлы в кэше HF, sha256 сошлись, читаются офлайн; 1 — не скачаны / sha256 не сошёлся после 3 попыток / не читаются офлайн;
                2 — на входе пусто или не список; 3 — не уложились в предел времени (15 мин) → драйвер: машину в карантин, не в чёрный список.
Расхождение sha256 → файл удаляется (ссылка и сам блоб), повтор; после 3 попыток отказ. Ключей и токенов скрипт не читает и не печатает (репозитории Comfy-Org открытые).
Печатает строки «ZAMER …» (скачка, время подсчёта sha256) — драйвер переносит их в свой лог."""
import concurrent.futures as cf
import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HF_HOME = '/data/hf'                       # то же место, что в образе Dockerfile.k6-clore и у воркера (HF_HOME образа)
POTOKOV = 4                                # файлов одновременно: крупных 3 (8,79; 4,67 ГиБ), остальные мелкие
POPYTOK = 3
PREDEL_S = 900.0                           # скачка и сверка всех файлов — не дольше 15 мин (ответ советника 310, п. 5); дальше — машина в карантин
KUSOK = 8 * 2 ** 20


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


def sha256_fajla(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            kusok = f.read(KUSOK)
            if not kusok:
                return h.hexdigest()
            h.update(kusok)


def _udalit(path: str) -> None:
    """Файл кэша HF = ссылка в snapshots на блоб: удаляем и ссылку, и блоб (иначе повторная скачка увидит «готовый» плохой файл)."""
    for p in {os.path.realpath(path), path}:
        try:
            os.unlink(p)
        except OSError:
            pass


def kachat(spisok: list, skachat=None, proverit=None, sha=None, potokov: int = POTOKOV, pechat=print, sleep=time.sleep, clock=time.time, predel_s: float = PREDEL_S) -> int:
    """Скачать все файлы списка и сверить sha256 и размер; → код возврата (0 — всё сошлось и читается офлайн; 1 отказ; 2 пусто; 3 предел времени).
    `skachat`/`proverit`/`sha` подменяются в тесте."""
    skachat, proverit, sha = skachat or _skachat_hf, proverit or _prochest_ofline, sha or sha256_fajla
    try:
        spisok = [tuple(x) for x in spisok]
        pustoj = not spisok or any(len(x) != 5 or not str(x[3]) or int(x[4]) <= 0 for x in spisok)
    except (TypeError, ValueError):
        pustoj = True
    if pustoj:
        pechat('ОШИБКА: нужен непустой список [[репозиторий, файл, ревизия, sha256, размер], …]')
        return 2
    t0 = clock()
    sek_sha = [0.0]

    def odin(x):
        repo, fajl, rev, nuzhen_sha, nuzhen_razmer = x
        err = ''
        for n in range(1, POPYTOK + 1):
            if clock() - t0 >= predel_s:
                return x, '', 0, 'predel'
            p = ''
            try:
                p = skachat(repo, fajl, rev)
                size = os.path.getsize(p)
                if size != int(nuzhen_razmer):
                    err = f'размер {size} вместо {nuzhen_razmer}'
                else:
                    t1 = clock()
                    est = sha(p)
                    sek_sha[0] += clock() - t1
                    if est == nuzhen_sha:
                        return x, p, size, ''
                    err = f'sha256 {est[:12]}… вместо {nuzhen_sha[:12]}…'
                _udalit(p)                                 # плохой файл не оставляем: повтор скачает заново
            except Exception as e:                       # сеть/диск: повтор с паузой, потом отказ с причиной
                err = f'{type(e).__name__}: {str(e)[:160]}'
            if n < POPYTOK:
                sleep(5 * n)
        return x, '', 0, err

    ok_, bad = [], []
    with cf.ThreadPoolExecutor(max_workers=max(1, potokov)) as ex:
        for x, p, size, err in ex.map(odin, spisok):
            (ok_ if p and size > 0 else bad).append((x, size, err))
            pechat(f'ZAMER файл {x[0]}/{x[1]}: ' + (f'{size / 2**20:.0f} МиБ, sha256 сошёлся' if p and size > 0 else f'ОТКАЗ {err}'))
    sek = max(clock() - t0, 0.001)
    baj = sum(s for _, s, _ in ok_)
    pechat(f'ZAMER веса: {baj / 2**20:.0f} МиБ за {sek:.0f} с = {baj * 8 / 1e6 / sek:.0f} Мбит/с (с подсчётом sha256), файлов {len(ok_)} из {len(spisok)}')
    pechat(f'ZAMER sha256: подсчёт {sek_sha[0]:.0f} с по всем потокам')
    if bad:
        pechat('ОТКАЗ: не скачаны или не сошлись: ' + ', '.join(f'{x[1]}' for x, _, _ in bad))
        return 3 if any(e == 'predel' for _, _, e in bad) else 1
    net = []
    for x in spisok:                                     # как проверка сборки образа: все файлы тех же ревизий читаются офлайн
        try:
            proverit(x[0], x[1], x[2])
        except Exception as e:
            net.append(f'{x[1]} ({type(e).__name__})')
    if net:
        pechat('ОТКАЗ: не читаются офлайн: ' + ', '.join(net))
        return 1
    pechat(f'ZAMER готово: {len(spisok)} файлов в {os.environ.get("HF_HOME", HF_HOME)}, sha256 сошлись, офлайн читаются')
    return 0


def spisok_iz_koda() -> list:
    """На pakardev: список из кода воркера (единственный источник; образ и тесты сверяют его же)."""
    sys.path.insert(0, os.path.join(HERE, '..', 'salad', 'trellis'))
    import worker_trellis
    return [list(x) for x in worker_trellis.k6_vesa_sha()]


if __name__ == '__main__':
    if '--spisok' in sys.argv[1:]:
        print(json.dumps(spisok_iz_koda()))
        sys.exit(0)
    try:
        sp = json.loads(sys.stdin.read())
    except ValueError:
        print('ОШИБКА: на входе нужен список JSON [[репозиторий, файл, ревизия, sha256, размер], …]')
        sys.exit(2)
    sys.exit(kachat(sp))
