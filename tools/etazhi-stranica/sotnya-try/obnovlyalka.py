#!/usr/bin/env python3
"""Список готовых листов сотни /try для страницы-листалки (index.html рядом) — только чтение каталога прогона p1, на сервер кладёт один файл spisok.json.

  obnovlyalka.py --name <имя страницы в /test/> [--run <папка run>] [--once] [--local <файл>]

Готов лист = в run/<id>/vid.json статус done. Ключ задания — из run/<id>/ssylka.txt (после «?k=»); страница с неугадываемым именем.
Раз в --period секунд: собрать список → если изменился, положить на сервер одним потоком (временный файл + mv, страница не видит половину файла).
Остановка: файл STOP рядом с этим скриптом или ровно --vsego готовых; сам процесс не убивается снаружи.
--local <файл>: записать список локально и выйти (проверка, без сервера)."""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HOST, PORT, BASE = 'root@89.167.127.0', '22222', '/opt/remlab/test'
RUN = Path.home() / 'remlab-logs/T-20261217-z47-sotnya-v17/run'


def sobrat(run: Path, vsego: int) -> dict:
    listy = []
    for d in sorted(run.glob('z47-*')):
        try:
            v = json.loads((d / 'vid.json').read_text())
            m = re.search(r'/try/([A-Za-z0-9_-]+)\?k=([A-Za-z0-9_-]+)', (d / 'ssylka.txt').read_text())
        except (OSError, ValueError):
            continue
        if v.get('status') == 'done' and m:
            listy.append({'id': d.name, 'job': m.group(1), 'k': m.group(2)})
    return {'vsego': vsego, 'listy': listy}


def polozhit(name: str, tekst: str) -> None:
    cel = f'{BASE}/{name}/spisok.json'
    cmd = f'cat > {cel}.tmp && chown 1000:1000 {cel}.tmp && chmod 644 {cel}.tmp && mv -f {cel}.tmp {cel}'
    p = subprocess.run(['ssh', '-p', PORT, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', HOST, cmd],
                       input=tekst.encode(), capture_output=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode('utf-8', 'replace')[-300:])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--name')
    ap.add_argument('--run', type=Path, default=RUN)
    ap.add_argument('--vsego', type=int, default=100)
    ap.add_argument('--period', type=float, default=30)
    ap.add_argument('--once', action='store_true')
    ap.add_argument('--local', type=Path)
    a = ap.parse_args()
    stop = Path(__file__).resolve().parent / 'STOP'
    if a.local:
        a.local.write_text(json.dumps(sobrat(a.run, a.vsego), ensure_ascii=False))
        return 0
    if not a.name:
        ap.error('нужно --name')
    last = None
    while True:
        s = sobrat(a.run, a.vsego)
        tekst = json.dumps(s, ensure_ascii=False)
        if tekst != last:
            try:
                polozhit(a.name, tekst)
                last = tekst
                print(time.strftime('%H:%M:%S'), 'выложено готовых', len(s['listy']), flush=True)
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                print(time.strftime('%H:%M:%S'), 'не вышло:', e, flush=True)
        if a.once or stop.exists() or len(s['listy']) >= a.vsego:
            return 0
        time.sleep(a.period)


if __name__ == '__main__':
    sys.exit(main())
