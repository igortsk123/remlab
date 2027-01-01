#!/usr/bin/env python3
"""Z3949 · диспетчер ресурсов cpu1: бюджет CPU по классам, а не число окон.
Решение Астры 01.01 08:50: prepush 32 CPU, приёмка и мутанты 16, резерв 16 (всего 64 = ядра cpu1).
Прогон заявляет «стоимость» в CPU (сколько ядер займёт с дочерними процессами и внутренними пулами), берёт её из бюджета своего класса,
пока бюджета нет — ждёт в очереди FIFO своего класса; вне бюджета тяжёлый прогон не стартует. Ожидание видно: строка раз в 30 с и журнал.

Классы:   prepush — флаг --prepush / NA_AZURE_PREPUSH=1 / слово «prepush» в команде;  priemka — NA_AZURE_KLASS=priemka, окно «priemka*»,
          слова mutant/mutanty/_mut в команде;  rezerv — всё остальное (окна рабочих).
Стоимость (`otsenit`): NA_AZURE_CPU=N — явно; иначе по команде: pytest -n N (auto → весь пул класса, но env PYTEST_XDIST_AUTO_NUM_WORKERS режет до стоимости),
          vitest --maxWorkers N / threads.maxThreads (нет флага → 8), playwright --workers N (нет → 4), next build 4, tsc/lint/ruff 2, pnpm test|e2e 8, прочее 2;
          составное (&& ; |) — максимум по частям (идут по очереди); prepush без понятной стоимости — весь пул (32); не больше бюджета класса.
          Внутренние пулы режутся средой: PYTEST_XDIST_AUTO_NUM_WORKERS, VITEST_MAX_WORKERS/VITEST_MAX_THREADS, OMP/MKL/OPENBLAS_NUM_THREADS = стоимость (`prefiks_env`).
Состояние — папка `~/remlab-logs/na-azure-byudzhet` (`NA_AZURE_BYUDZHET`): `zanyato/` — файл на прогон с flock (ядро снимает замок при любом выходе), `ochered/` — билеты FIFO,
          `mutex.lock` — короткий замок на взятие. Бюджет класса: NA_AZURE_BYUDZHET_PREPUSH|PRIEMKA|REZERV (числа). Ожидание — до NA_AZURE_WAIT (1800 с), дальше код 125 «жду: Azure».
Журнал `~/remlab-logs/na-azure-zhurnal.jsonl` (`NA_AZURE_ZHURNAL`): etap=byudzhet — klass, cpu, ozhidanie_s, zanyato_pri_vhode, v_ocheredi_pri_vhode, kod, sek.
Показать очередь и занятость:  python3 tools/ops/na_azure_byudzhet.py --status [--json]"""
from __future__ import annotations

import fcntl
import json
import math
import os
import re
import shlex
import signal
import sys
import threading
import time

PULY = ('prepush', 'priemka', 'rezerv')
BYUDZHET_PO_UMOLCHANIYU = {'prepush': 32, 'priemka': 16, 'rezerv': 16}
STOIMOST_PO_UMOLCHANIYU = 2
VITEST_PO_UMOLCHANIYU, PLAYWRIGHT_PO_UMOLCHANIYU, PNPM_TEST = 8, 4, 8


def _int(imya: str, po_umolchaniyu: int) -> int:
    try:
        return int(os.environ.get(imya, po_umolchaniyu))
    except ValueError:
        return po_umolchaniyu


def papka() -> str:
    return os.environ.get('NA_AZURE_BYUDZHET') or os.path.expanduser('~/remlab-logs/na-azure-byudzhet')


def byudzhet(pul: str) -> int:
    return max(1, _int(f'NA_AZURE_BYUDZHET_{pul.upper()}', BYUDZHET_PO_UMOLCHANIYU[pul]))


def zhurnal_put() -> str:
    return os.environ.get('NA_AZURE_ZHURNAL') or os.path.expanduser('~/remlab-logs/na-azure-zhurnal.jsonl')


def zhurnal(zapis: dict) -> None:
    try:
        with open(zhurnal_put(), 'a', encoding='utf-8') as f:
            f.write(json.dumps({'t': time.strftime('%Y-%m-%dT%H:%M:%S%z'), **zapis}, ensure_ascii=False) + '\n')
    except OSError:
        pass


# ---------- класс и стоимость ----------

def klass(okno: str, komanda: str, prepush: bool = False) -> str:
    if prepush or os.environ.get('NA_AZURE_PREPUSH') == '1' or 'prepush' in komanda.lower():
        return 'prepush'
    yavno = os.environ.get('NA_AZURE_KLASS', '').strip().lower()
    if yavno in PULY:
        return yavno
    if re.match(r'^priemka', okno or '', re.I) or re.search(r'mutant|_mut\b|_mut\.|mutanty', komanda, re.I):
        return 'priemka'
    return 'rezerv'


def _chislo(tok: str | None) -> int | None:
    return int(tok) if tok and tok.isdigit() and int(tok) > 0 else None


def _znach(tokeny: list[str], imena: tuple[str, ...]) -> str | None:
    """Значение флага: `--f N`, `--f=N`, для коротких `-nN`."""
    for i, t in enumerate(tokeny):
        for im in imena:
            if t == im and i + 1 < len(tokeny):
                return tokeny[i + 1]
            if t.startswith(im + '='):
                return t.split('=', 1)[1]
            if not im.startswith('--') and len(im) == 2 and t.startswith(im) and len(t) > 2 and t[2:].isdigit():
                return t[2:]
    return None


def _chast(tokeny: list[str], pul_cpu: int) -> int | None:
    """Стоимость одной части команды (без &&, ;, |); None — часть ничего тяжёлого не называет."""
    imena = [os.path.basename(t) for t in tokeny]
    for i, t in enumerate(tokeny):                                 # bash -c "…" — разобрать вложенную строку
        if os.path.basename(t) in ('bash', 'sh') and '-c' in tokeny[i + 1:i + 3]:
            j = tokeny.index('-c', i) + 1
            if j < len(tokeny):
                return otsenit_tekst(tokeny[j], pul_cpu)
    est = []
    if 'pytest' in imena or ('-m' in tokeny and 'pytest' in tokeny):
        n = _znach(tokeny, ('-n', '--numprocesses'))
        est.append(pul_cpu if n in ('auto', 'logical') else (_chislo(n) or 2))
    if 'vitest' in imena or (('pnpm' in imena or 'npm' in imena) and 'vitest' in tokeny):
        est.append(_chislo(_znach(tokeny, ('--maxWorkers', '--max-workers', '--poolOptions.threads.maxThreads',
                                            '--poolOptions.forks.maxForks', '--pool-options.threads.maxThreads'))) or VITEST_PO_UMOLCHANIYU)
    if 'playwright' in imena or 'playwright' in tokeny:
        est.append(_chislo(_znach(tokeny, ('--workers',))) or PLAYWRIGHT_PO_UMOLCHANIYU)
    if 'next' in imena and 'build' in tokeny:
        est.append(4)
    if 'tsc' in imena or 'eslint' in imena or 'ruff' in imena:
        est.append(2)
    if ('pnpm' in imena or 'npm' in imena) and len(tokeny) > imena.index('pnpm' if 'pnpm' in imena else 'npm') + 1:
        i = imena.index('pnpm' if 'pnpm' in imena else 'npm')
        podkomanda = [t for t in tokeny[i + 1:] if not t.startswith('-')][:2]
        if podkomanda and podkomanda[0] == 'run' and len(podkomanda) > 1:
            podkomanda = podkomanda[1:]
        if podkomanda and re.match(r'^(test|e2e|test:.*|e2e:.*)$', podkomanda[0]):
            est.append(PNPM_TEST)
        elif podkomanda and re.match(r'^(build|typecheck|lint)', podkomanda[0]):
            est.append(4 if podkomanda[0] == 'build' else 2)
    return max(est) if est else None


def otsenit_tekst(komanda: str, pul_cpu: int) -> int | None:
    naideno = []

    def vnutri(m):                                                 # bash -c "a && b" — внутри кавычек свой разбор, снаружи их не резать
        r = otsenit_tekst(m.group(1)[1:-1], pul_cpu)
        if r is not None:
            naideno.append(r)
        return ' '
    komanda = re.sub(r"\b(?:bash|sh)\s+-c\s+('[^']*'|\"[^\"]*\")", vnutri, komanda)
    chasti = re.split(r'&&|\|\||;|\||\n', komanda)
    for ch in chasti:
        try:
            tokeny = shlex.split(ch)
        except ValueError:
            tokeny = ch.split()
        r = _chast(tokeny, pul_cpu) if tokeny else None
        if r is not None:
            naideno.append(r)
    return max(naideno) if naideno else None


def otsenit(komanda: str, pul: str) -> tuple[int, str]:
    """(стоимость в CPU, откуда). Не больше бюджета класса: иначе прогон не стартовал бы никогда."""
    b = byudzhet(pul)
    yavno = _chislo(os.environ.get('NA_AZURE_CPU'))
    if yavno:
        return min(yavno, b), 'NA_AZURE_CPU'
    r = otsenit_tekst(komanda, b)
    if r is not None:
        return max(1, min(r, b)), 'по команде'
    if pul == 'prepush':
        return b, 'prepush без понятной стоимости — весь пул'
    return min(STOIMOST_PO_UMOLCHANIYU, b), 'по умолчанию'


def prefiks_env(cpu: int) -> str:
    """Строка для начала команды на cpu1: внутренние пулы не выходят за заявленную стоимость."""
    n = str(max(1, cpu))
    imena = ('PYTEST_XDIST_AUTO_NUM_WORKERS', 'VITEST_MAX_WORKERS', 'VITEST_MAX_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS')
    return 'export ' + ' '.join(f'{i}={n}' for i in imena) + '; '


# ---------- состояние: занятое, очередь ----------

def _zhiv(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _podgotovit() -> None:
    for d in ('zanyato', 'ochered'):
        os.makedirs(os.path.join(papka(), d), exist_ok=True)


class _Mutex:
    def __enter__(self):
        self.fd = os.open(os.path.join(papka(), 'mutex.lock'), os.O_RDWR | os.O_CREAT, 0o666)
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        os.close(self.fd)


def _tekst(put: str) -> dict:
    try:
        with open(put, encoding='utf-8') as f:
            return json.loads(f.read() or '{}')
    except (OSError, ValueError):
        return {}


def zanyato(pul: str | None = None, ubrat_mertvye: bool = True) -> list[dict]:
    """Живые держатели бюджета (замок flock держится). Файл без замка — прогон умер без уборки: убирается. Вызывать под мьютексом, когда убирают."""
    d = os.path.join(papka(), 'zanyato')
    res = []
    if not os.path.isdir(d):
        return res
    for imya in sorted(os.listdir(d)):
        if pul and not imya.endswith(f'-{pul}.json'):
            continue
        put = os.path.join(d, imya)
        try:
            fd = os.open(put, os.O_RDWR)
        except OSError:
            continue
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if ubrat_mertvye:
                    try:
                        os.unlink(put)
                    except OSError:
                        pass
                continue                                       # замок свободен — держатель мёртв
            except BlockingIOError:
                pass
        finally:
            os.close(fd)
        z = _tekst(put)
        z['_imya'] = imya
        res.append(z)
    return res


def _bilety(pul: str) -> list[str]:
    d = os.path.join(papka(), 'ochered')
    res = []
    for imya in sorted(os.listdir(d)):
        if not imya.endswith(f'-{pul}.json'):
            continue
        try:
            pid = int(imya.split('-')[1])
        except (IndexError, ValueError):
            continue
        if not _zhiv(pid):
            try:
                os.unlink(os.path.join(d, imya))
            except OSError:
                pass
            continue
        res.append(imya)
    return res


def ispolzovano(pul: str) -> int:
    return sum(int(z.get('cpu') or 0) for z in zanyato(pul, ubrat_mertvye=False))


class Derzhatel:
    def __init__(self, fd: int, put: str, pul: str, cpu: int, ozhidanie_s: float, zanyato_pri_vhode: int, v_ocheredi: int):
        self.fd, self.put, self.pul, self.cpu = fd, put, pul, cpu
        self.ozhidanie_s, self.zanyato_pri_vhode, self.v_ocheredi = ozhidanie_s, zanyato_pri_vhode, v_ocheredi

    def otpustit(self) -> None:
        if self.fd < 0:
            return
        try:
            os.unlink(self.put)
        except OSError:
            pass
        try:
            os.close(self.fd)                                  # закрытие снимает flock
        finally:
            self.fd = -1


def vzyat(okno: str, komanda: str, pul: str, cpu: int, zhdat_s: float, vyvod=None) -> Derzhatel | None:
    """Ждёт, пока в бюджете класса найдётся cpu свободных ядер (первым в очереди своего класса); None — не дождались за zhdat_s."""
    vyvod = vyvod or sys.stderr                                 # не в умолчании: sys.stderr подменяют (тесты, перенаправление)
    _podgotovit()
    b = byudzhet(pul)
    cpu = max(1, min(cpu, b))
    t_vhod = time.time()
    bilet = os.path.join(papka(), 'ochered', f'{time.time_ns():020d}-{os.getpid()}-{pul}.json')
    zapis = {'okno': okno, 't': t_vhod, 'komanda': komanda[:300], 'pid': os.getpid(), 'cpu': cpu}
    with _Mutex():
        zanyato_pri_vhode, v_ocheredi = ispolzovano(pul), len(_bilety(pul))
        with open(bilet, 'w', encoding='utf-8') as f:
            json.dump(zapis, f, ensure_ascii=False)
    imya_b = os.path.basename(bilet)
    poll, soobshchat = float(os.environ.get('NA_AZURE_POLL_S', '0.3')), float(os.environ.get('NA_AZURE_MSG_S', '30'))
    sled_soobsh = 0.0
    try:
        while True:
            with _Mutex():
                ocher = _bilety(pul)
                if imya_b not in ocher:                         # билет убрали вручную — встаём в конец
                    with open(bilet, 'w', encoding='utf-8') as f:
                        json.dump(zapis, f, ensure_ascii=False)
                    ocher = _bilety(pul)
                zan = zanyato(pul)                              # заодно убирает мёртвых
                zanyato_sejchas = sum(int(z.get('cpu') or 0) for z in zan)
                if ocher and ocher[0] == imya_b and zanyato_sejchas + cpu <= b:       # берёт только голова очереди класса (FIFO)
                    put = os.path.join(papka(), 'zanyato', f'{time.time_ns():020d}-{os.getpid()}-{pul}.json')
                    fd = os.open(put, os.O_RDWR | os.O_CREAT, 0o666)
                    fcntl.flock(fd, fcntl.LOCK_EX)
                    os.ftruncate(fd, 0)
                    os.write(fd, json.dumps({**zapis, 't0': time.time(), 'klass': pul}, ensure_ascii=False).encode())
                    return Derzhatel(fd, put, pul, cpu, round(time.time() - t_vhod, 1), zanyato_pri_vhode, v_ocheredi)
            if time.time() - t_vhod > zhdat_s:
                return None
            if time.time() - sled_soobsh >= soobshchat:
                sled_soobsh = time.time()
                poz = ocher.index(imya_b) + 1 if imya_b in ocher else len(ocher) + 1
                print(f'жду CPU cpu1 (класс {pul}): нужно {cpu}, занято {zanyato_sejchas}/{b}, в очереди {poz}-й, уже {time.time() - t_vhod:.0f} с',
                      file=vyvod, flush=True)
            time.sleep(poll)
    finally:
        try:
            os.unlink(bilet)
        except OSError:
            pass


class _Signal(SystemExit):
    pass


def _glavnyj_potok() -> bool:
    return threading.current_thread() is threading.main_thread()


def pod_byudzhetom(rabota, okno: str, komanda: str, prepush: bool = False, vyvod=None) -> int:
    """Берёт бюджет, вызывает rabota(prefiks_env) → код, возвращает бюджет при любом выходе (исключение, Ctrl-C, SIGTERM, SIGHUP). Не дождались — 125."""
    vyvod = vyvod or sys.stderr
    pul = klass(okno, komanda, prepush)
    cpu, otkuda = otsenit(komanda, pul)
    try:
        zhdat = float(os.environ.get('NA_AZURE_WAIT', 1800))
    except ValueError:
        zhdat = 1800.0

    def _sig(signum, frame):
        raise _Signal(128 + signum)
    stariye = {s: signal.signal(s, _sig) for s in (signal.SIGTERM, signal.SIGHUP)} if _glavnyj_potok() else {}
    d = None
    try:
        d = vzyat(okno, komanda, pul, cpu, zhdat, vyvod)
        if d is None:
            print(f'azure_run: жду: Azure — бюджет CPU класса {pul} ({byudzhet(pul)}) не освободился за {zhdat} с (NA_AZURE_WAIT); нужно {cpu}; повтори позже', file=vyvod)
            zhurnal({'etap': 'byudzhet', 'okno': okno, 'gde': 'cpu1', 'kod': 125, 'klass': pul, 'cpu': cpu, 'otkuda': otkuda, 'ozhidanie_s': zhdat,
                     'komanda': komanda[:300]})
            return 125
        if d.ozhidanie_s >= 1:
            print(f'azure_run: бюджет CPU cpu1 получен ({pul}, {cpu} CPU) через {d.ozhidanie_s:.0f} с ожидания', file=vyvod)
        t_rab = time.time()
        kod = rabota(prefiks_env(cpu))
        zhurnal({'etap': 'byudzhet', 'okno': okno, 'gde': 'cpu1', 'kod': kod, 'sek': round(time.time() - t_rab), 'klass': pul, 'cpu': cpu, 'otkuda': otkuda,
                 'ozhidanie_s': d.ozhidanie_s, 'zanyato_pri_vhode': d.zanyato_pri_vhode, 'v_ocheredi_pri_vhode': d.v_ocheredi, 'komanda': komanda[:300]})
        return kod
    except BaseException as x:
        if d is not None:
            zhurnal({'etap': 'byudzhet', 'okno': okno, 'gde': 'cpu1', 'kod': None, 'oshibka': type(x).__name__, 'klass': pul, 'cpu': cpu,
                     'ozhidanie_s': d.ozhidanie_s, 'komanda': komanda[:300]})
        raise
    finally:
        if d is not None:
            d.otpustit()
        for s, h in stariye.items():
            signal.signal(s, h)


# ---------- видимость ----------

def status() -> dict:
    _podgotovit()
    res = {}
    with _Mutex():
        for pul in PULY:
            zan = zanyato(pul)
            ocher = []
            for imya in _bilety(pul):
                z = _tekst(os.path.join(papka(), 'ochered', imya))
                ocher.append({'okno': z.get('okno'), 'cpu': z.get('cpu'), 'zhdet_s': round(time.time() - float(z.get('t') or time.time())),
                              'komanda': str(z.get('komanda'))[:80]})
            res[pul] = {'byudzhet': byudzhet(pul), 'zanyato': sum(int(z.get('cpu') or 0) for z in zan),
                        'idut': [{'okno': z.get('okno'), 'cpu': z.get('cpu'), 'idet_s': round(time.time() - float(z.get('t0') or time.time())),
                                  'komanda': str(z.get('komanda'))[:80]} for z in zan],
                        'ochered': ocher}
    return res


def main(argv: list[str]) -> int:
    if '--status' not in argv:
        print(__doc__)
        return 0
    s = status()
    if '--json' in argv:
        print(json.dumps(s, ensure_ascii=False, indent=1))
        return 0
    for pul, v in s.items():
        print(f'{pul}: занято {v["zanyato"]}/{v["byudzhet"]} CPU, идут {len(v["idut"])}, ждут {len(v["ochered"])}')
        for z in v['idut']:
            print(f'   идёт  {z["okno"]} · {z["cpu"]} CPU · {z["idet_s"]} с · {z["komanda"]}')
        for z in v['ochered']:
            print(f'   ждёт  {z["okno"]} · {z["cpu"]} CPU · {z["zhdet_s"]} с · {z["komanda"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
