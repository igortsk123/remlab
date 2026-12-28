#!/usr/bin/env python3
"""СТОРОЖ ТЕМПА ПАДЕНИЯ ДИСКА (Z150-n4; директор 28.12). Раз в 5 минут: `df` → история → «до заполнения < 2 ч» → строка директору с главным писателем.

ЗАЧЕМ. 28.12 с 11:40 до 12:35 свободно на `/` упало 38 → 17,6 ГБ (≈37 ГБ/ч), а никто из сторожей не сказал: сторож роста логов (`logs_archive.py --growth`) меряет ТОЛЬКО размер
папок `~/remlab-logs` (раз в час, `du` ~20 мин) — а писал docker (база кандидата tamara, `/var/lib/docker`); строка директору при «< 20 ГБ» ходит только из часового запуска (ЧЧ:20,
не чаще раза в 3 ч). Здесь мера — сам диск: падение свободного места по `df`, не по нашим папкам.

КАК. История `(время, свободно ГБ)` раз в запуск (хранится `history_h`, по умолчанию 3 ч). Темп — наибольший по окнам `okna_min` (10 и 30 мин: короткое ловит всплеск, длинное
не даёт ложной тревоги на разовом скачке); окно считается, если в истории есть точка не моложе его половины. Падает быстрее `min_rate_gb_h` и свободно ÷ темп < `warn_h` часов →
тревога: сперва ищем писателей (только чтение метаданных, СОДЕРЖИМОЕ чужих файлов не читается): (1) процессы — прирост `write_bytes` в `/proc/<pid>/io` за `sample_s` секунд;
(2) контейнеры docker — прирост BlockIO записи по `docker stats`; (3) наши папки `dirs_roots` — файлы ≥ `dirs_min_mb` МБ, изменённые за `dirs_since_min` мин (только имена и размеры).
Командная строка процесса в строку попадает ОЧИЩЕННОЙ: без токенов с «=», «@», «://» (пароли, DSN), не более 5 слов. Строка — директору (`logs_archive.send_direktoru`); повтор не чаще
`alert_every_min` минут, но сразу, если времени до заполнения стало вдвое меньше, чем при прошлой строке. Нет секции `tempo` в `dev-disk.json` — сторож выключен.
НИЧЕГО не удаляет, не останавливает и не переносит.

  python3 tools/ops/disk_tempo.py            # боевой запуск (юнит remlab-disk-tempo.timer, ставит директор)
  python3 tools/ops/disk_tempo.py --dry      # посчитать и показать строку, ничего не писать и не слать
Переопределения для проверки: DISK_TEMPO_STATE (файл истории), DISK_TEMPO_RULES (файл правил)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
RULES_PATH = os.path.join(ROOT, 'tools', 'scout', 'rules', 'dev-disk.json')
GB = 1024 ** 3
MB = 1024 ** 2


def load_rules(path: str | None = None) -> dict:
    """Секция `tempo` + путь замера `start_guard_path` (один с disk_guard). Нет секции или файла — {} (сторож выключен)."""
    p = path or os.environ.get('DISK_TEMPO_RULES') or RULES_PATH
    try:
        d = json.load(open(p, encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    t = d.get('tempo') if isinstance(d, dict) else None
    if not isinstance(t, dict) or t.get('warn_h') is None:
        return {}
    return dict(t, free_path=d.get('start_guard_path', '/'))


def state_path() -> str:
    return os.environ.get('DISK_TEMPO_STATE') or os.path.expanduser('~/.cache/remlab-logs-growth/tempo.json')


def free_gb(path: str) -> float:
    st = os.statvfs(path)
    return st.f_bavail * st.f_frsize / GB


def load_state(sp: str) -> dict:
    try:
        st = json.load(open(sp, encoding='utf-8'))
        hist = [(float(t), float(f)) for t, f in st.get('hist', [])]
        return {'hist': hist, 'alerted_t': float(st.get('alerted_t', 0)), 'alerted_h': st.get('alerted_h')}
    except (OSError, ValueError, TypeError, AttributeError):
        return {'hist': [], 'alerted_t': 0.0, 'alerted_h': None}


def save_state(sp: str, st: dict) -> None:
    try:
        os.makedirs(os.path.dirname(sp), exist_ok=True)
        json.dump({'hist': st['hist'], 'alerted_t': st['alerted_t'], 'alerted_h': st['alerted_h']}, open(sp, 'w', encoding='utf-8'))
    except OSError:
        pass


def rate_gb_h(hist: list, now: float, free: float, okna_min) -> tuple[float | None, float | None]:
    """(темп падения ГБ/ч — наибольший по окнам, окно в минутах, давшее его). hist — точки (t, free) БЕЗ текущей. Нет окна с историей — (None, None)."""
    best, best_w = None, None
    for w in okna_min or []:
        w = float(w)
        ref = next((p for p in hist if now - p[0] <= w * 60 + 120), None)            # самая старая точка, не старше окна (+2 мин допуск)
        if ref is None or now - ref[0] < w * 30:                                       # истории меньше половины окна — окно не считаем
            continue
        r = (ref[1] - free) / ((now - ref[0]) / 3600)
        if best is None or r > best:
            best, best_w = r, w
    return best, best_w


def hours_to_full(free: float, rate: float | None, min_rate: float) -> float | None:
    if rate is None or rate < min_rate or rate <= 0:
        return None
    return max(free, 0.0) / rate


def safe_cmd(raw: bytes) -> str:
    """Очищенная командная строка: слова без «=», «@», «://», не длиннее 80 знаков, не более 5 слов (секреты в аргументах не попадают в строку)."""
    words = [w for w in raw.decode('utf-8', 'replace').split('\0') if w]
    keep = [w for w in words if not re.search(r'[=@]|://', w) and len(w) <= 80]
    return ' '.join(keep[:5])[:100]


def _cmd_of(pid: int) -> str:
    try:
        return safe_cmd(open(f'/proc/{pid}/cmdline', 'rb').read())
    except OSError:
        return '(процесс завершился)'


def read_proc_io(proc_root: str = '/proc') -> dict:
    out: dict = {}
    try:
        names = os.listdir(proc_root)
    except OSError:
        return out
    for n in names:
        if not n.isdigit():
            continue
        try:
            for line in open(f'{proc_root}/{n}/io', encoding='utf-8'):
                if line.startswith('write_bytes:'):
                    out[int(n)] = int(line.split()[1])
        except (OSError, ValueError, IndexError):
            continue
    return out


def _bytes(txt: str) -> float:
    m = re.fullmatch(r'\s*([\d.]+)\s*([kKMGT]?i?)B\s*', txt)
    if not m:
        return 0.0
    mul = {'': 1, 'k': 1e3, 'K': 1e3, 'M': 1e6, 'G': 1e9, 'T': 1e12, 'ki': 1024, 'Ki': 1024, 'Mi': 1024 ** 2, 'Gi': 1024 ** 3, 'Ti': 1024 ** 4}.get(m[2], 1)
    return float(m[1]) * mul


def read_docker(timeout: int = 20) -> dict:
    """{контейнер: записано байт за всё время (вторая половина BlockIO)}. docker нет / не ответил — {}."""
    try:
        res = subprocess.run(['docker', 'stats', '--no-stream', '--format', '{{.Name}}\t{{.BlockIO}}'], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return {}
    out: dict = {}
    for line in res.stdout.splitlines():
        name, _, bio = line.partition('\t')
        if '/' in bio:
            out[name.strip()] = _bytes(bio.split('/', 1)[1])
    return out


def fresh_big(roots: list, since_s: float, min_mb: float, now: float, deadline_s: float = 20.0) -> list:
    """[(байт, папка первого уровня корня)] — суммы файлов ≥ min_mb, изменённых за since_s. Только stat; ссылки не раскрываем; обход прерывается через deadline_s."""
    t_end = time.time() + deadline_s
    acc: dict = {}
    for root in roots:
        root = os.path.expanduser(root)
        stack = [(root, None)]
        while stack and time.time() < t_end:
            d, top = stack.pop()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            if e.is_symlink():
                                continue
                            if e.is_dir(follow_symlinks=False):
                                stack.append((e.path, top or e.path))
                            elif e.is_file(follow_symlinks=False):
                                s = e.stat(follow_symlinks=False)
                                if s.st_size >= min_mb * MB and now - s.st_mtime <= since_s:
                                    acc[top or e.path] = acc.get(top or e.path, 0) + s.st_size
                        except OSError:
                            continue
            except OSError:
                continue
    return sorted(((v, k) for k, v in acc.items()), reverse=True)


def writers(r: dict, now: float, io_fn=read_proc_io, docker_fn=read_docker, dirs_fn=fresh_big, cmd_fn=None, sleep=time.sleep) -> list:
    """Главные писатели строками (по убыванию): процессы, контейнеры docker, наши папки. Каждый источник может молчать — остальные работают."""
    s = float(r.get('sample_s') or 10)
    p1, d1 = io_fn(), docker_fn()
    sleep(s)
    p2, d2 = io_fn(), docker_fn()
    items = []
    for pid, w2 in p2.items():
        rate = (w2 - p1.get(pid, w2)) / s / MB
        if rate >= 0.5:
            cmd = (cmd_fn or _cmd_of)(pid)
            items.append((rate, f'процесс pid {pid} {cmd} ≈ {rate:.1f} МБ/с'))
    for name, w2 in d2.items():
        rate = (w2 - d1.get(name, w2)) / s / MB
        if rate >= 0.5:
            items.append((rate, f'docker-контейнер {name} ≈ {rate:.1f} МБ/с'))
    items.sort(reverse=True)
    out = [x for _, x in items[:3]]
    try:
        fb = dirs_fn(r.get('dirs_roots') or [], float(r.get('dirs_since_min') or 10) * 60, float(r.get('dirs_min_mb') or 20), now, float(r.get('dirs_deadline_s') or 20))
    except Exception:  # noqa: BLE001 — обход папок не должен ронять сторожа
        fb = []
    if fb:
        out.append('наши папки: ' + '; '.join(f'{os.path.basename(k)} +{v / GB:.1f} ГБ' for v, k in fb[:3]))
    else:
        out.append(f'в наших папках за {float(r.get("dirs_since_min") or 10):g} мин файлов ≥ {float(r.get("dirs_min_mb") or 20):g} МБ нет — пишет не наш код (docker или чужой процесс)')
    return out


def run(r: dict, now: float | None = None, free: float | None = None, st: dict | None = None, send=None, writers_fn=writers, dry: bool = False, sp: str | None = None) -> str:
    """Один запуск. → строка отчёта ('' — тревоги нет). send(line) → '' если ушло, иначе причина."""
    if not r:
        return ''
    now = time.time() if now is None else now
    free = free_gb(r.get('free_path', '/')) if free is None else free
    sp = sp or state_path()
    st = st or load_state(sp)
    hist = [(t, f) for t, f in st['hist'] if now - t <= float(r.get('history_h') or 3) * 3600]
    rate, okno = rate_gb_h(hist, now, free, r.get('okna_min'))
    h = hours_to_full(free, rate, float(r.get('min_rate_gb_h') or 0))
    line = ''
    alarm = h is not None and h < float(r['warn_h'])
    if alarm:
        every = float(r.get('alert_every_min') or 0) * 60
        faster = st.get('alerted_h') is not None and h < float(st['alerted_h']) / 2
        if now - st['alerted_t'] >= every or faster:
            who = writers_fn(r, now)
            line = (f'диск pakardev: свободно {free:.1f} ГБ, падает {rate:.0f} ГБ/ч (за {okno:g} мин) → заполнится ≈ {h:.1f} ч (порог {float(r["warn_h"]):g} ч); '
                    'пишут: ' + ' | '.join(who))
            if not dry:
                err = (send or _send)(line)
                if err:
                    line += f' [строка директору не ушла: {err}]'
                else:
                    st['alerted_t'], st['alerted_h'] = now, h
        else:
            line = f'диск pakardev: свободно {free:.1f} ГБ, падает {rate:.0f} ГБ/ч → ≈ {h:.1f} ч — строка директору уже ушла'
    elif st['alerted_h'] is not None:
        st['alerted_h'] = None                                        # темп спал — следующая тревога пойдёт сразу
    hist.append((now, free))
    st['hist'] = hist
    if not dry:
        save_state(sp, st)
    return line


def _send(line: str) -> str:
    import logs_archive as LA  # noqa: PLC0415 — тот же канал, что у сторожа диска для директора
    return LA.send_direktoru(line)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    r = load_rules()
    if not r:
        return 0
    out = run(r, dry='--dry' in argv)
    if out:
        print(out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
