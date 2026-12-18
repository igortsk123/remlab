#!/usr/bin/env python3
"""Список готовых листов сотни /try для страницы-листалки (index.html рядом) — только чтение каталога прогона p1, на сервер кладёт один файл spisok.json.

  obnovlyalka.py --name <имя страницы в /test/> [--run <папка run>] [--once] [--local <файл>]

Готов лист = в run/<id>/vid.json статус done; job — из run/<id>/ssylka.txt, ключ k на страницу не идёт. Рядом с каждым листом: миниатюра плана
(исходный лист ~/remlab-logs/trial/<job>/a*/sheet.png → pl/<id>.jpg) и «комнат / м²» из apartment_rooms последнего bundle-*.json задания.
Раз в --period секунд: собрать список → если изменился, положить на сервер одним потоком (временный файл + mv, страница не видит половину файла).
Остановка: файл STOP рядом с этим скриптом или ровно --vsego готовых; сам процесс не убивается снаружи.
--local <файл>: записать список локально и выйти (проверка, без сервера)."""
import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HOST, PORT, BASE = 'root@89.167.127.0', '22222', '/opt/remlab/test'
RUN = Path.home() / 'remlab-logs/T-20261217-z47-sotnya-v17/run-plosk'
TRIAL = Path.home() / 'remlab-logs/trial'


def plan_lista(job: str) -> Path | None:
    listy = sorted((TRIAL / job).glob('a*/sheet.png'), key=lambda p: p.stat().st_mtime)
    return listy[-1] if listy else None


def komnaty(job: str) -> tuple[int, int, float] | None:
    """(комнат = гостиная + спальни, помещений = все apartment_rooms, м² = сумма areaM2)."""
    bandly = sorted((TRIAL / job).glob('*/bundle-*.json'), key=lambda p: p.stat().st_mtime)
    if not bandly:
        return None
    try:
        kv = json.loads(bandly[-1].read_text()).get('apartment_rooms') or []
    except (OSError, ValueError):
        return None
    if not kv:
        return None
    zhilye = sum(1 for r in kv if r.get('kind') in ('living', 'bedroom'))
    return zhilye, len(kv), round(sum(r.get('areaM2') or 0 for r in kv), 1)


def miniatyura(src: Path) -> bytes:
    from PIL import Image
    im = Image.open(src).convert('RGB')
    im.thumbnail((480, 600))
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=72, optimize=True)
    return buf.getvalue()


def sobrat(run: Path, vsego: int) -> tuple[dict, dict]:
    """(список для страницы, {id: байты миниатюры плана листа}). Ключ k в список не идёт — странице нужен только job."""
    listy, kartinki = [], {}
    for d in sorted(run.glob('z47-*')):
        try:
            v = json.loads((d / 'vid.json').read_text())
            m = re.search(r'/try/([A-Za-z0-9_-]+)\?k=', (d / 'ssylka.txt').read_text())
        except (OSError, ValueError):
            continue
        if v.get('status') != 'done' or not m:
            continue
        job = m.group(1)
        x = {'id': d.name, 'job': job}
        pl = plan_lista(job)
        if pl:
            try:
                kartinki[d.name] = miniatyura(pl)
                x['plan'] = f'pl/{d.name}.jpg?v={hashlib.sha1(kartinki[d.name]).hexdigest()[:8]}'
            except OSError:
                pass
        kv = komnaty(job)
        if kv:
            x['rooms'], x['spaces'], x['m2'] = kv
        listy.append(x)
    return {'vsego': vsego, 'listy': listy}, kartinki


def ssh_polozhit(cel: str, dannye: bytes, papka: bool = False) -> None:
    mk = f'mkdir -p {cel.rsplit("/", 1)[0]} && ' if papka else ''
    cmd = f'{mk}cat > {cel}.tmp && chown 1000:1000 {cel}.tmp && chmod 644 {cel}.tmp && mv -f {cel}.tmp {cel}'
    p = subprocess.run(['ssh', '-p', PORT, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', HOST, cmd],
                       input=dannye, capture_output=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode('utf-8', 'replace')[-300:])


def polozhit(name: str, tekst: str) -> None:
    ssh_polozhit(f'{BASE}/{name}/spisok.json', tekst.encode())


def polozhit_kartinki(name: str, kartinki: dict, vyloz: dict) -> None:
    for i, data in kartinki.items():
        h = hashlib.sha1(data).hexdigest()
        if vyloz.get(i) != h:
            ssh_polozhit(f'{BASE}/{name}/pl/{i}.jpg', data, papka=True)
            vyloz[i] = h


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
        s, kartinki = sobrat(a.run, a.vsego)
        a.local.write_text(json.dumps(s, ensure_ascii=False))
        (a.local.parent / 'pl').mkdir(exist_ok=True)
        for i, data in kartinki.items():
            (a.local.parent / 'pl' / f'{i}.jpg').write_bytes(data)
        return 0
    if not a.name:
        ap.error('нужно --name')
    last, vyloz = None, {}
    while True:
        s, kartinki = sobrat(a.run, a.vsego)
        tekst = json.dumps(s, ensure_ascii=False)
        if tekst != last:
            try:
                polozhit_kartinki(a.name, kartinki, vyloz)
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
