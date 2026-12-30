#!/usr/bin/env python3
"""Досинхронизация «прод → тестовый стенд» файлов моделей, ТОЛЬКО ДОБАВЛЕНИЕ (Z183-sinhr, фаза 1; решение директора 29.12: досинхронизация, не прокси на прод).
Зачем: прод получил новые модели, стенд — нет, и тур на стенде показывал «коробки» (404 на `/test/mesh-pilot10/<sid>/model.glb` и `/rt/<sid>-lite.glb`, m4 29.12).
Что делает: берёт список sid с ПРОДА (`/test/mesh-pilot10/mesh-index.json`, один GET; либо `--ids-file`) и для каждого
  • `<стенд>/mesh-pilot10/<sid>/model.glb` ← галерея `~/scout-scenes/mesh-pilot-gallery/<sid>/model.glb` (нет — с прода по HTTPS);
  • `<стенд>/rt/<sid>-lite.glb` ← `~/scout-scenes/flat3d-rt/<sid>-lite.glb` (нет — с прода); `--rt-polnye` добавляет и `<sid>.glb`.
Правила: файл на стенде уже есть — НЕ трогаем (сверка размера, с `--polnaya-sverka` и sha256: совпало — «есть», разошлось — строка РАСХОЖДЕНИЕ в журнал, правки нет); ничего не удаляем
  и не переписываем; новое пишется во временный файл рядом и переименовывается (на стенде не бывает половинного файла), права 0644, владелец — как у корня стенда
  (под root — chown на него; под remlab-test он и есть); нет источника ни на pakardev, ни на проде — строка НЕТ-НИГДЕ в журнал (не ошибка; `--tur-spisok` — те из них,
  что нужны туру, помечаются ТУР и дают код 4). Sid проверяется шаблоном `^\\d+_\\d+$` (список пришёл из сети), файл ≤ `--max-mb` (10 МБ: прод держит и модели чуть больше 5 МБ — зеркалим как есть; больше — отказ), GET с прода — не чаще 1/с.
Потолок: добавляемое сверх `--max-gb` (по умолчанию 3 ГБ) — отказ ДО записи (код 3): сперва `--proba`, потом поднять потолок словом директора.
Режимы: `--proba` — ничего не пишет, печатает план и итог; `--zapros` — только кладёт файл-запрос (его ловит systemd .path, запускает досинхронизацию от имени с правом на стенд;
  зовут `publish_rt.sh` (хвост) и `mesh_publish.py` (пополнение галереи) — один общий вызов, код не копируется).
Коды: 0 — готово; 1 — сбой записи/сети в одном и более файлах (остальные сделаны); 2 — ошибка запуска; 3 — превышен потолок; 4 — не хватает файла, нужного туру.
Запуск: python3 stend_dosinhr.py [--proba] [--stend /mnt/test-sreda/stend/test] [--ids-file f] [--tur-spisok f] [--zhurnal f]"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
import urllib.request

SID = re.compile(r'^\d+_\d+$')
PROD = os.environ.get('MESH_HTTP_ROOT', 'https://remont-lab.online').rstrip('/')
GALLERY = os.path.expanduser(os.environ.get('RT_GALLERY', '~/scout-scenes/mesh-pilot-gallery'))
RT_DIR = os.path.expanduser(os.environ.get('RT_OUT', '~/scout-scenes/flat3d-rt'))
STEND = os.environ.get('STEND_ROOT', '/mnt/test-sreda/stend/test')
ZAPROS = os.path.expanduser(os.environ.get('STEND_ZAPROS', '~/scout-scenes/stend-dosinhr.zapros'))
MIN_GLB = 1000


def now():
    return datetime.datetime.now().isoformat(timespec='seconds')


def http_get(url: str, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, headers={'User-Agent': 'remlab-stend-dosinhr'})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — свой же прод, только чтение
        return r.read()


def http_head(url: str, timeout: int = 60):
    """Размер файла на проде по HEAD (для --proba: тело не качаем); None — нет файла/сети."""
    req = urllib.request.Request(url, method='HEAD', headers={'User-Agent': 'remlab-stend-dosinhr'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
            return int(r.headers.get('Content-Length') or 0)
    except Exception:  # noqa: BLE001
        return None


def sids_from_index(url_or_file: str, get=http_get) -> list:
    raw = open(url_or_file, 'rb').read() if os.path.isfile(url_or_file) else get(url_or_file, 120)
    d = json.loads(raw.decode('utf-8'))
    ids = list(d) if isinstance(d, dict) else list(d)
    return sorted({s for s in ids if isinstance(s, str)})


def sids_from_text(path: str) -> list:
    out = set()
    for ln in open(path, encoding='utf-8'):
        for tok in re.findall(r'\d+_\d+', ln):
            out.add(tok)
    return sorted(out)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Sync:
    def __init__(self, stend, gallery=GALLERY, rt_dir=RT_DIR, prod=PROD, get=http_get, proba=False, iz_prod=True,
                 rt_polnye=False, max_mb=10.0, max_gb=3.0, tur=None, pause=1.0, log=print, sleep=time.sleep, polnaya=False, head=http_head):
        self.stend, self.gallery, self.rt_dir, self.prod, self.get, self.polnaya, self.head = stend, gallery, rt_dir, prod, get, polnaya, head
        self.proba, self.iz_prod, self.rt_polnye = proba, iz_prod, rt_polnye
        self.max_b, self.max_gb, self.tur, self.pause, self.log, self.sleep = int(max_mb * 1024 * 1024), max_gb, set(tur or ()), pause, log, sleep
        self.last_get = 0.0
        self.c = {'dobavleno': 0, 'est': 0, 'rashozhdenie': 0, 'net_nigde': 0, 'net_nigde_tur': 0, 'otkaz': 0, 'bajt': 0}
        self.uid = self.gid = None
        if os.path.isdir(stend) and hasattr(os, 'geteuid') and os.geteuid() == 0:
            st = os.stat(stend)
            self.uid, self.gid = st.st_uid, st.st_gid           # под root — владелец как у корня стенда

    def _line(self, kind, path, extra=''):
        self.log(f'{now()} {kind} {path}' + (f' {extra}' if extra else ''))

    def _prod_get(self, url):
        wait = self.pause - (time.time() - self.last_get)
        if wait > 0:
            self.sleep(wait)
        self.last_get = time.time()
        return self.get(url, 120)

    def _prod_head(self, url):
        wait = self.pause - (time.time() - self.last_get)
        if wait > 0:
            self.sleep(wait)
        self.last_get = time.time()
        return self.head(url, 60)

    def _source(self, local, url):
        """Байты источника: файл на pakardev, иначе (если можно) прод. None — нигде нет."""
        if os.path.isfile(local) and os.path.getsize(local) > MIN_GLB:
            return open(local, 'rb').read(), local
        if not self.iz_prod:
            return None, None
        try:
            return self._prod_get(url), url
        except Exception:  # noqa: BLE001 — 404 и сеть: «нигде нет» для журнала
            return None, None

    def _valid(self, data):
        return len(data) > MIN_GLB and data[:4] == b'glTF' and len(data) <= self.max_b

    def _net_nigde(self, sid, dest):
        self.c['net_nigde'] += 1
        tur = sid in self.tur
        if tur:
            self.c['net_nigde_tur'] += 1
        self._line('НЕТ-НИГДЕ', dest, ('ТУР ' if tur else '') + 'нет ни на pakardev, ни на проде')

    def one(self, sid, dest, local, url, plan):
        """Один файл. plan — список (dest, байты) для режима --proba и потолка; запись — только если не proba."""
        local_ok = os.path.isfile(local) and os.path.getsize(local) > MIN_GLB
        if os.path.lexists(dest):
            if local_ok:
                have_n, src_n = os.path.getsize(dest), os.path.getsize(local)
                # сверка: размер всегда; sha256 целиком — только с --polnaya-sverka (иначе каждый запуск читал бы гигабайты)
                same = have_n == src_n and (not self.polnaya or sha(open(dest, 'rb').read()) == sha(open(local, 'rb').read()))
                if same:
                    self.c['est'] += 1
                else:
                    self.c['rashozhdenie'] += 1
                    self._line('РАСХОЖДЕНИЕ', dest, f'стенд {have_n} Б ≠ источник {src_n} Б ({"sha256" if self.polnaya and have_n == src_n else "размер"}) — не трогаю')
            else:
                self.c['est'] += 1                              # источник на pakardev недоступен — сверять нечем, файл на стенде есть
            return
        if local_ok:                                            # файл читаем при записи, в памяти не держим (до гигабайт)
            n = os.path.getsize(local)
            with open(local, 'rb') as f:
                head = f.read(4)
            ok_glb = head == b'glTF' and n <= self.max_b
            loader, frm = (lambda p=local: open(p, 'rb').read()), local
        elif self.proba and self.iz_prod:                      # проба: на проде только HEAD (размер), тело не качаем
            n = self._prod_head(url)
            if n is None:
                return self._net_nigde(sid, dest)
            ok_glb, loader, frm = MIN_GLB < n <= self.max_b, (lambda: b''), url
        else:
            data, frm = self._source(local, url)
            if data is None:
                return self._net_nigde(sid, dest)
            n, ok_glb, loader = len(data), self._valid(data), (lambda d=data: d)
        if not ok_glb:
            self.c['otkaz'] += 1
            self._line('ОТКАЗ', dest, f'не GLB / пусто / больше {self.max_b // (1024 * 1024)} МБ ({n} Б) из {frm}')
            return
        plan.append((dest, n, loader, frm))

    def zapisat(self, dest, data, frm):
        os.makedirs(os.path.dirname(dest), mode=0o755, exist_ok=True)
        if self.uid is not None:
            for d in (os.path.dirname(dest),):
                try:
                    os.chown(d, self.uid, self.gid)
                except OSError:
                    pass
        tmp = os.path.join(os.path.dirname(dest), f'.dosinhr-{os.getpid()}.tmp')
        try:
            with open(tmp, 'wb') as f:
                f.write(data)
            os.chmod(tmp, 0o644)
            if self.uid is not None:
                os.chown(tmp, self.uid, self.gid)
            if os.path.lexists(dest):                           # гонка: кто-то положил раньше — не затираем
                self.c['est'] += 1
                return
            os.link(tmp, dest)                                  # link не перезаписывает существующий
        except FileExistsError:
            self.c['est'] += 1
            return
        except OSError as e:
            self.c['otkaz'] += 1
            self._line('ОТКАЗ', dest, f'запись: {e!r}')
            return
        finally:
            if os.path.lexists(tmp):
                os.unlink(tmp)                                  # только наш временный файл
        self.c['dobavleno'] += 1
        self.c['bajt'] += len(data)
        self._line('ДОБАВЛЕНО', dest, f'{len(data)} Б sha {sha(data)[:10]} из {frm}')

    def run(self, sids):
        plan = []
        sids = list(dict.fromkeys(sids))                        # повторы в списке — один раз
        for sid in sids:
            if not SID.match(sid):
                self.c['otkaz'] += 1
                self._line('ОТКАЗ-ID', repr(sid)[:60], 'не по шаблону sid')
                continue
            self.one(sid, os.path.join(self.stend, 'mesh-pilot10', sid, 'model.glb'),
                     os.path.join(self.gallery, sid, 'model.glb'), f'{self.prod}/test/mesh-pilot10/{sid}/model.glb', plan)
            for nm in ([f'{sid}-lite.glb'] + ([f'{sid}.glb'] if self.rt_polnye else [])):
                self.one(sid, os.path.join(self.stend, 'rt', nm), os.path.join(self.rt_dir, nm), f'{self.prod}/rt/{nm}', plan)
        total = sum(p[1] for p in plan)
        limit = int(self.max_gb * 1024 ** 3)
        if total > limit:
            self.log(f'{now()} ПОТОЛОК: к добавлению {len(plan)} файлов, {total / 1024 ** 3:.2f} ГБ > {self.max_gb} ГБ — ничего не записано; сузить список или поднять --max-gb по слову директора')
            return 3
        for dest, n, loader, frm in plan:
            if self.proba:
                self._line('БУДЕТ-ДОБАВЛЕНО', dest, f'{n} Б из {frm}')
                self.c['dobavleno'] += 1
                self.c['bajt'] += n
            else:
                self.zapisat(dest, loader(), frm)
        c = self.c
        self.log(f'{now()} ИТОГО {"ПРОБА " if self.proba else ""}sid {len(sids)}: добавлено {c["dobavleno"]} ({c["bajt"] / 1048576:.1f} МБ), уже есть {c["est"]}, '
                 f'расхождений {c["rashozhdenie"]}, нет нигде {c["net_nigde"]} (из них нужны туру {c["net_nigde_tur"]}), отказов {c["otkaz"]}')
        if c['otkaz']:
            return 1
        if c['net_nigde_tur']:
            return 4
        return 0


def zapros(path=ZAPROS) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(now() + '\n')
    print(f'запрос досинхронизации стенда: {path}')


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--stend', default=STEND)
    ap.add_argument('--index', default=f'{PROD}/test/mesh-pilot10/mesh-index.json', help='URL или файл JSON со списком sid (ключи словаря)')
    ap.add_argument('--ids-file', help='текст: sid в любом месте строки; вместо индекса прода')
    ap.add_argument('--tur-spisok', help='текст: sid, нужные туру — НЕТ-НИГДЕ по ним даёт код 4')
    ap.add_argument('--gallery', default=GALLERY)
    ap.add_argument('--rt', default=RT_DIR)
    ap.add_argument('--bez-proda', action='store_true', help='не ходить на прод за недостающим источником')
    ap.add_argument('--rt-polnye', action='store_true')
    ap.add_argument('--polnaya-sverka', action='store_true', help='у существующих файлов сверять sha256, а не только размер (читает гигабайты)')
    ap.add_argument('--max-mb', type=float, default=10.0)
    ap.add_argument('--max-gb', type=float, default=3.0)
    ap.add_argument('--proba', action='store_true')
    ap.add_argument('--zapros', action='store_true')
    ap.add_argument('--zhurnal', help='дописывать строки журнала в файл (кроме stdout)')
    a = ap.parse_args(argv)
    if a.zapros:
        zapros()
        return 0
    if not os.path.isdir(a.stend):
        print(f'нет папки стенда {a.stend}', file=sys.stderr)
        return 2
    logf = open(a.zhurnal, 'a', encoding='utf-8') if a.zhurnal else None

    def log(s):
        print(s, flush=True)
        if logf:
            logf.write(s + '\n')
            logf.flush()
    try:
        sids = sids_from_text(a.ids_file) if a.ids_file else sids_from_index(a.index)
    except Exception as e:  # noqa: BLE001
        log(f'{now()} ОШИБКА: список sid не получен: {e!r}')
        return 2
    tur = sids_from_text(a.tur_spisok) if a.tur_spisok else []
    s = Sync(a.stend, gallery=a.gallery, rt_dir=a.rt, proba=a.proba, iz_prod=not a.bez_proda, rt_polnye=a.rt_polnye,
             max_mb=a.max_mb, max_gb=a.max_gb, tur=tur, log=log, polnaya=a.polnaya_sverka)
    return s.run(sids)


if __name__ == '__main__':
    sys.exit(main())
