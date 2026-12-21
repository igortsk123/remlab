#!/usr/bin/env python3
"""Список готовых листов сотни /try для страницы-листалки (index.html рядом) — только чтение каталога прогона p1, на сервер кладёт один файл spisok.json.

  obnovlyalka.py --name <имя страницы в /test/> [--run <папка run>] [--once] [--local <файл>]

Готов лист = в run/<id>/vid.json статус done; job — из run/<id>/ssylka.txt, ключ k на страницу не идёт. Рядом с каждым листом: миниатюра плана
(исходный лист ~/remlab-logs/trial/<job>/a*/sheet.png → pl/<id>.jpg) и «комнат / м²» из apartment_rooms последнего bundle-*.json задания.
Z95 п.3 (директор 21.12): «комнат / м²» — из ЖИВОГО тура (GET reissue/<job>, воркерский api; не чаще 1 запроса в секунду, живое помнится 30 мин в --kesh). Картинка на карточке — исходное фото
объявления (a*/sheet.png), оно не стареет; стареть могут только числа. Живое взять не вышло (или --bez-zhivogo) — числа из a-папки (первая сборка) МОЛЧА: вид страницы не меняется
(правило владельца, директор 21.12 08:30), причина — в данных списка (`staroe: "<код>"`, страница поле не читает) и в логе («живое не прочитано …»).
`otl` в кэше — живые числа отличаются от a-папки (для разбора, на страницу не идёт: она и так показывает живые).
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

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'floorplan')]

HOST, PORT, BASE = 'root@89.167.127.0', '22222', '/opt/remlab/test'
RUN = Path.home() / 'remlab-logs/T-20261217-z47-sotnya-v17/run-plosk'
TRIAL = Path.home() / 'remlab-logs/trial'
KESH = Path.home() / 'remlab-logs/sotnya-zhivoe-kesh.json'
ZHIVOE_SROK = 30 * 60        # живое помним 30 минут
ZHIVOE_ZA_PROHOD = 15        # живых чтений за один проход (по 1 в секунду): страница не ждёт сотню чтений


def plan_lista(job: str) -> Path | None:
    listy = sorted((TRIAL / job).glob('a*/sheet.png'), key=lambda p: p.stat().st_mtime)
    return listy[-1] if listy else None


def schet(kv: list) -> tuple[int, int, float] | None:
    """(комнат = гостиная + спальни, помещений = все apartment_rooms, м² = сумма areaM2)."""
    if not kv:
        return None
    zhilye = sum(1 for r in kv if r.get('kind') in ('living', 'bedroom'))
    return zhilye, len(kv), round(sum(r.get('areaM2') or 0 for r in kv), 1)


def komnaty(job: str) -> tuple[int, int, float] | None:
    """Из a-папки (первая сборка) — только когда живого нет."""
    bandly = sorted((TRIAL / job).glob('*/bundle-*.json'), key=lambda p: p.stat().st_mtime)
    if not bandly:
        return None
    try:
        return schet(json.loads(bandly[-1].read_text()).get('apartment_rooms') or [])
    except (OSError, ValueError):
        return None


class Zhivoe:
    """Живое состояние тура с сервера: {'v': версия, 'kv': (комнат, помещений, м²) | None, 'otl': живые числа отличаются от a-папки, 't': когда прочитано}.
    Только чтение (GET reissue/<job>), не чаще 1 в секунду; нет доступа/ответа — None: тогда страница честно пишет «по старой сборке»."""

    def __init__(self, kesh: Path = KESH, chitat=None):
        self.kesh, self.chitat, self.d = kesh, chitat, {}
        try:
            self.d = json.loads(kesh.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            pass
        self._api = None
        self.oshibki = {}
        self._posl = 0.0
        self.chteniy = 0

    def _get(self, job: str) -> dict | None:
        if self.chitat:
            return self.chitat(job)
        if self._api is None:
            import worker as wk
            self._api = wk.Api(wk.Cfg.from_env())
        pauza = 1.0 - (time.time() - self._posl)
        if pauza > 0:
            time.sleep(pauza)
        self._posl = time.time()
        st, src = self._api.call('GET', f'/api/trial/worker/reissue/{job}', read_max=24 * 1024 * 1024)
        return src if st == 200 and isinstance(src, dict) and src.get('ok') else None

    def obnovit(self, job: str) -> None:
        try:
            src = self._get(job)
            if not src:
                raise RuntimeError('нет ответа')
            kv = schet(json.loads(src['bundle']).get('apartment_rooms') or []) if src.get('bundle') else None
            self.d[job] = {'v': src.get('version'), 'kv': list(kv) if kv else None, 'otl': kv != komnaty(job), 't': time.time()}
        except Exception as e:  # noqa: BLE001 — сбой чтения не валит страницу; прежнее живое (если было) остаётся
            self.oshibki[job] = type(e).__name__ + ': ' + str(e)[:60].replace('\n', ' ')
            print(time.strftime('%H:%M:%S'), 'живое не прочитано', job[:6], repr(e)[:80], flush=True)

    def poluchit(self, job: str) -> dict | None:
        x = self.d.get(job)
        if (not x or time.time() - x.get('t', 0) > ZHIVOE_SROK) and self.chteniy < ZHIVOE_ZA_PROHOD:
            self.chteniy += 1
            self.obnovit(job)
            x = self.d.get(job)
        return x

    def sohranit(self) -> None:
        try:
            self.kesh.write_text(json.dumps(self.d, ensure_ascii=False), encoding='utf-8')
        except OSError:
            pass


def miniatyura(src: Path) -> bytes:
    from PIL import Image
    im = Image.open(src).convert('RGB')
    im.thumbnail((480, 600))
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=72, optimize=True)
    return buf.getvalue()


def sobrat(run: Path, vsego: int, zh: 'Zhivoe | None' = None) -> tuple[dict, dict]:
    """(список для страницы, {id: байты миниатюры плана листа}). Ключ k в список не идёт — странице нужен только job.
    Числа — из живого тура (`zh`), где его удалось прочитать; `staroe: "<причина>"` — живых чисел нет, на карточке числа первой сборки (a-папки); страница поле не показывает."""
    listy, kartinki = [], {}
    if zh is not None:
        zh.chteniy = 0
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
        zhv = zh.poluchit(job) if zh is not None else None
        kv = tuple(zhv['kv']) if zhv and zhv.get('kv') else komnaty(job)
        if kv:
            x['rooms'], x['spaces'], x['m2'] = kv
        if zh is None:                                           # живых чисел нет — на карточке числа первой сборки, молча; причина — в данные
            x['staroe'] = 'живое не читалось (--bez-zhivogo)'
        elif zhv is None:
            x['staroe'] = 'живое не прочитано: ' + zh.oshibki.get(job, 'ещё не дошла очередь (≤%d чтений за проход)' % ZHIVOE_ZA_PROHOD)
        elif not zhv.get('kv'):
            x['staroe'] = 'в живом туре нет apartment_rooms'
        if x.get('staroe'):
            print(time.strftime('%H:%M:%S'), 'числа из a-папки:', job[:6], x['staroe'], flush=True)
        listy.append(x)
    if zh is not None:
        zh.sohranit()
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
    ap.add_argument('--kesh', type=Path, default=KESH)
    ap.add_argument('--bez-zhivogo', action='store_true', help='не читать живые туры (все карточки — по a-папке, с пометкой «по старой сборке»)')
    a = ap.parse_args()
    zh = None if a.bez_zhivogo else Zhivoe(a.kesh)
    stop = Path(__file__).resolve().parent / 'STOP'
    if a.local:
        s, kartinki = sobrat(a.run, a.vsego, zh)
        a.local.write_text(json.dumps(s, ensure_ascii=False))
        (a.local.parent / 'pl').mkdir(exist_ok=True)
        for i, data in kartinki.items():
            (a.local.parent / 'pl' / f'{i}.jpg').write_bytes(data)
        return 0
    if not a.name:
        ap.error('нужно --name')
    last, vyloz = None, {}
    while True:
        s, kartinki = sobrat(a.run, a.vsego, zh)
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
