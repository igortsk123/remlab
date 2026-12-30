#!/usr/bin/env python3
"""Досинхронизация «прод → тестовый стенд» файлов моделей, ТОЛЬКО ДОБАВЛЕНИЕ (Z183-sinhr, фаза 1; решение директора 29.12: досинхронизация, не прокси на прод).
Зачем: прод получил новые модели, стенд — нет, и тур на стенде показывал «коробки» (404 на `/test/mesh-pilot10/<sid>/model.glb` и `/rt/<sid>-lite.glb`, m4 29.12).
Что делает: берёт список sid с ПРОДА (`/test/mesh-pilot10/mesh-index.json`, один GET; либо `--ids-file`) и для каждого
  • `<стенд>/mesh-pilot10/<sid>/model.glb` ← галерея `~/scout-scenes/mesh-pilot-gallery/<sid>/model.glb` (нет — с прода по HTTPS);
  • `<стенд>/rt/<sid>-lite.glb` ← `~/scout-scenes/flat3d-rt/<sid>-lite.glb` (нет — с прода); `--rt-polnye` добавляет и `<sid>.glb`.
Симлинки (30.12, приёмка a1): под root путь записи (mesh-pilot10, <sid>, rt) открывается по дескрипторам без единого симлинка — симлинк/не папка → ОТКАЗ-СИМЛИНК, ни записи, ни chown;
  chown — только папок, созданных этим запуском (mkdir без exist_ok), существующим владелец не меняется; временный файл O_EXCL|O_NOFOLLOW, права/владелец по дескриптору; симлинк на месте файла = «есть».
Правила: файл на стенде уже есть — НЕ трогаем (сверка размера, с `--polnaya-sverka` и sha256: совпало — «есть», разошлось — строка РАСХОЖДЕНИЕ в журнал, правки нет); ничего не удаляем
  и не переписываем; новое пишется во временный файл рядом и «подшивается» ссылкой (на стенде не бывает половинного файла и перезаписи), права 0644, владелец — как у корня стенда
  (под root — chown на него; под remlab-test он и есть); нет источника ни на pakardev, ни на проде — строка НЕТ-НИГДЕ в журнал (не ошибка; `--tur-spisok` — те из них,
  что нужны туру, помечаются ТУР и дают код 4). Sid проверяется шаблоном `^\\d+_\\d+$` (список пришёл из сети), файл ≤ `--max-mb` (10 МБ: прод держит и модели чуть больше 5 МБ — зеркалим как есть; больше — отказ).
Прод (правки по приёмке 30.12): ходит ТОЛЬКО запуск с сетью (по запросу `.path` после publish_rt.sh / mesh_publish.py); таймер зовёт `--bez-proda` — 0 запросов к проду (список sid — из локальных папок).
  Не чаще 1 запроса в секунду. На этапе плана с прода берётся только размер (HEAD), тело качается при записи одного файла прямо во временный файл — в памяти не копится.
  «Отрицательная память»: что на проде проверено и не найдено (404), записывается в `--pamyat` (по умолчанию /var/lib/remlab-stend-dosinhr/net-nigde.json) и не перепроверяется `--ttl-ch` часов (24);
  `--sbros-pamyati` обнуляет её руками. Сбой сети (не 404) в памяти НЕ запоминается, но 5 сбоев подряд — остановка обращений к проду в этом запуске (строка ПРОД-СБОЙ, код 1).
Потолок: добавляемое сверх `--max-gb` (по умолчанию 3 ГБ) — отказ ДО записи (код 3): сперва `--proba`, потом поднять потолок словом директора.
Режимы: `--proba` — ничего не пишет (и память не пишет), печатает план и итог; `--zapros` — только кладёт файл-запрос (его ловит systemd .path, запускает досинхронизацию от имени с правом на стенд;
  зовут `publish_rt.sh` (хвост) и `mesh_publish.py` (пополнение галереи) — один общий вызов, код не копируется).
Коды: 0 — готово; 1 — сбой записи/сети в одном и более файлах (остальные сделаны); 2 — ошибка запуска; 3 — превышен потолок; 4 — не хватает файла, нужного туру.
Запуск: python3 stend_dosinhr.py [--proba|--bez-proda] [--stend /mnt/test-sreda/stend/test] [--ids-file f] [--tur-spisok f] [--zhurnal f]"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import time
import urllib.error
import urllib.request

SID = re.compile(r'^\d+_\d+$')
PROD = os.environ.get('MESH_HTTP_ROOT', 'https://rem-lab.online').rstrip('/')
GALLERY = os.path.expanduser(os.environ.get('RT_GALLERY', '~/scout-scenes/mesh-pilot-gallery'))
RT_DIR = os.path.expanduser(os.environ.get('RT_OUT', '~/scout-scenes/flat3d-rt'))
STEND = os.environ.get('STEND_ROOT', '/mnt/test-sreda/stend/test')
ZAPROS = os.path.expanduser(os.environ.get('STEND_ZAPROS', '~/scout-scenes/stend-dosinhr.zapros'))
PAMYAT = os.environ.get('STEND_PAMYAT', '/var/lib/remlab-stend-dosinhr/net-nigde.json')
MIN_GLB = 1000
SBOEV_PODRYAD = 5
CHUNK = 1 << 20


def now():
    return datetime.datetime.now().isoformat(timespec='seconds')


def http_get(url: str, timeout: int = 120) -> bytes:
    """Только для списка sid (один GET индекса прода)."""
    req = urllib.request.Request(url, headers={'User-Agent': 'remlab-stend-dosinhr'})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 — свой же прод, только чтение
        return r.read()


def http_head(url: str, timeout: int = 60) -> int:
    """Размер файла на проде по HEAD (Content-Length). Нет файла/сеть — исключение (HTTPError 404 = «нет на проде»)."""
    req = urllib.request.Request(url, method='HEAD', headers={'User-Agent': 'remlab-stend-dosinhr'})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
        return int(r.headers.get('Content-Length') or 0)


class TeloBolshe(OSError):
    """Тело ответа прода больше потолка (Content-Length соврал или не пришёл): отказ по ЭТОМУ файлу, не сбой прода (серию сбоев не копим)."""


class Simlink(OSError):
    """На пути записи (mesh-pilot10, <sid>, rt) оказался симлинк или не папка: под root по нему не пишем и не chown-им (Z183-sinhr, приёмка a1 30.12)."""


def http_stream(url: str, fobj, limit: int, timeout: int = 120) -> int:
    """GET тела с прода кусками прямо в открытый файл; больше `limit` байт — обрыв (исключение). Возвращает записанное число байт."""
    req = urllib.request.Request(url, headers={'User-Agent': 'remlab-stend-dosinhr'})
    n = 0
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            n += len(chunk)
            if n > limit:
                raise TeloBolshe(f'тело больше {limit} Б — оборвано')
            fobj.write(chunk)
    return n


def net_na_prode(e: Exception) -> bool:
    """404/410 — файла на проде действительно нет (запоминаем); всё прочее — сбой сети/прода (не запоминаем)."""
    return isinstance(e, urllib.error.HTTPError) and e.code in (404, 410)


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


def sids_local(gallery: str, rt_dir: str) -> list:
    """Список sid без сети (режим таймера): что лежит в галерее pakardev и среди лёгких копий."""
    out = set()
    if os.path.isdir(gallery):
        for d in os.listdir(gallery):
            if SID.match(d) and os.path.isfile(os.path.join(gallery, d, 'model.glb')):
                out.add(d)
    if os.path.isdir(rt_dir):
        for f in os.listdir(rt_dir):
            m = re.match(r'^(\d+_\d+)-lite\.glb$', f)
            if m:
                out.add(m.group(1))
    return sorted(out)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_fobj(f) -> str:
    h = hashlib.sha256()
    for chunk in iter(lambda: f.read(CHUNK), b''):
        h.update(chunk)
    return h.hexdigest()


def sha_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(CHUNK), b''):
            h.update(chunk)
    return h.hexdigest()


class Pamyat:
    """Отрицательная память: dest → время (unix), когда прод ответил «нет». Файл JSON; сбой записи — без падения."""

    def __init__(self, path, ttl_h=24.0, clock=time.time, log=print):
        self.path, self.ttl, self.clock, self.log = path, ttl_h * 3600.0, clock, log
        self.d = {}
        self.izmeneno = 0
        self.preduprezhdeno = False
        if path and os.path.isfile(path):
            try:
                raw = json.load(open(path, encoding='utf-8'))
                self.d = {k: float(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
            except Exception:  # noqa: BLE001 — битый файл = пустая память
                self.d = {}

    def est(self, dest) -> bool:
        t = self.d.get(dest)
        return t is not None and (self.clock() - t) < self.ttl

    def zapomnit(self, dest):
        self.d[dest] = self.clock()
        self.izmeneno += 1
        if self.izmeneno % 100 == 0:
            self.save()

    def zabyt(self, dest):
        if self.d.pop(dest, None) is not None:
            self.izmeneno += 1

    def sbros(self):
        self.d = {}
        self.izmeneno += 1
        self.save()

    def save(self):
        if not self.path or not self.izmeneno:
            return
        t0 = self.clock()
        self.d = {k: v for k, v in self.d.items() if t0 - v < self.ttl}
        tmp = f'{self.path}.{os.getpid()}.tmp'
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self.d, f)
            os.replace(tmp, self.path)                          # свой файл состояния, не файл стенда
            self.izmeneno = 0
        except OSError as e:
            if not self.preduprezhdeno:
                self.preduprezhdeno = True
                self.log(f'{now()} ПАМЯТЬ-НЕ-ЗАПИСАНА {self.path}: {e!r} — работаю без неё')
            if os.path.lexists(tmp):
                os.unlink(tmp)


class Sync:
    def __init__(self, stend, gallery=GALLERY, rt_dir=RT_DIR, prod=PROD, proba=False, iz_prod=True,
                 rt_polnye=False, max_mb=10.0, max_gb=3.0, tur=None, pause=1.0, log=print, sleep=time.sleep, polnaya=False,
                 head=http_head, stream=http_stream, pamyat=None):
        self.stend, self.gallery, self.rt_dir, self.prod, self.polnaya, self.head, self.stream = stend, gallery, rt_dir, prod, polnaya, head, stream
        self.proba, self.iz_prod, self.rt_polnye, self.pamyat = proba, iz_prod, rt_polnye, pamyat
        self.max_b, self.max_gb, self.tur, self.pause, self.log, self.sleep = int(max_mb * 1024 * 1024), max_gb, set(tur or ()), pause, log, sleep
        self.last_get = 0.0
        self.sboev = 0
        self.prod_stop = False
        self.c = {'dobavleno': 0, 'est': 0, 'rashozhdenie': 0, 'net_nigde': 0, 'net_nigde_tur': 0, 'otkaz': 0, 'bajt': 0,
                  'iz_pamyati': 0, 'sboj_proda': 0, 'propusk': 0}
        self.uid = self.gid = None
        if os.path.isdir(stend) and hasattr(os, 'geteuid') and os.geteuid() == 0:
            st = os.stat(stend)
            self.uid, self.gid = st.st_uid, st.st_gid           # под root — владелец как у корня стенда

    def _line(self, kind, path, extra=''):
        self.log(f'{now()} {kind} {path}' + (f' {extra}' if extra else ''))

    def _throttle(self):
        wait = self.pause - (time.time() - self.last_get)
        if wait > 0:
            self.sleep(wait)
        self.last_get = time.time()

    def _stop_if_many(self):
        if self.sboev >= SBOEV_PODRYAD and not self.prod_stop:
            self.prod_stop = True
            self._line('ПРОД-СБОЙ', '*', f'{SBOEV_PODRYAD} сбоев подряд — к проду в этом запуске больше не хожу')

    def _sboj(self, dest, e):
        """Учёт сбоя прода (не 404). 5 подряд — прод в этом запуске больше не трогаем."""
        self.c['sboj_proda'] += 1
        self.sboev += 1
        self._line('ПРОД-СБОЙ', dest, repr(e)[:160])
        self._stop_if_many()

    def _prod_head(self, url, dest):
        """(размер, статус): 'ok' | 'net' (404) | 'sboj'. Запрос — не чаще 1/с."""
        self._throttle()
        try:
            n = self.head(url, 60)
        except Exception as e:  # noqa: BLE001
            if net_na_prode(e):
                self.sboev = 0
                return None, 'net'
            self._sboj(dest, e)
            return None, 'sboj'
        self.sboev = 0
        return n, 'ok'

    def _net_nigde(self, sid, dest, iz_pamyati=False):
        self.c['net_nigde'] += 1
        tur = sid in self.tur
        if tur:
            self.c['net_nigde_tur'] += 1
        if iz_pamyati:
            self.c['iz_pamyati'] += 1
        # построчно — только свежие находки и нужное туру (иначе каждый запуск писал бы тысячи одинаковых строк)
        if tur or (self.iz_prod and not iz_pamyati):
            if self.iz_prod:
                txt = 'нет ни на pakardev, ни на проде' + (' (по памяти ≤ суток)' if iz_pamyati else '')
            else:
                txt = 'нет на pakardev (прод не опрашивался)'
            self._line('НЕТ-НИГДЕ', dest, ('ТУР ' if tur else '') + txt)

    def _loader_local(self, p):
        def w(f):
            with open(p, 'rb') as src:
                shutil.copyfileobj(src, f, CHUNK)
        return w

    def _loader_prod(self, url):
        def w(f):
            self._throttle()
            self.stream(url, f, self.max_b)
        return w

    def one(self, sid, dest, local, url, plan):
        """Один файл. plan — список (dest, размер, писатель(f), откуда); запись — только если не proba. В памяти файлы не держим."""
        local_ok = os.path.isfile(local) and os.path.getsize(local) > MIN_GLB
        if os.path.islink(dest):                                # симлинк на месте файла — «есть»: не разыменовываем (ни размер, ни sha), не пишем
            self.c['est'] += 1
            return
        if os.path.lexists(dest):
            if local_ok:
                have_n, src_n = os.path.getsize(dest), os.path.getsize(local)
                # сверка: размер всегда; sha256 целиком — только с --polnaya-sverka (иначе каждый запуск читал бы гигабайты)
                same = have_n == src_n and (not self.polnaya or sha_file(dest) == sha_file(local))
                if same:
                    self.c['est'] += 1
                else:
                    self.c['rashozhdenie'] += 1
                    self._line('РАСХОЖДЕНИЕ', dest, f'стенд {have_n} Б ≠ источник {src_n} Б ({"sha256" if self.polnaya and have_n == src_n else "размер"}) — не трогаю')
            else:
                self.c['est'] += 1                              # источник на pakardev недоступен — сверять нечем, файл на стенде есть
            return
        if local_ok:
            n = os.path.getsize(local)
            with open(local, 'rb') as f:
                head = f.read(4)
            ok_glb = head == b'glTF' and n <= self.max_b
            writer, frm = self._loader_local(local), local
        else:
            if not self.iz_prod:
                return self._net_nigde(sid, dest)
            if self.prod_stop:
                self.c['propusk'] += 1
                return
            if self.pamyat and self.pamyat.est(dest):          # на проде уже проверено и не найдено — не спрашиваем снова
                return self._net_nigde(sid, dest, iz_pamyati=True)
            n, st = self._prod_head(url, dest)                  # только размер (HEAD): тело — при записи, по одному файлу
            if st == 'net':
                if self.pamyat and not self.proba:
                    self.pamyat.zapomnit(dest)
                return self._net_nigde(sid, dest)
            if st == 'sboj':
                return
            ok_glb, writer, frm = MIN_GLB < n <= self.max_b, self._loader_prod(url), url
        if not ok_glb:
            self.c['otkaz'] += 1
            self._line('ОТКАЗ', dest, f'не GLB / пусто / больше {self.max_b // (1024 * 1024)} МБ ({n} Б) из {frm}')
            return
        plan.append((dest, n, writer, frm))

    def _papka_fd(self, dest) -> int:
        """Открыть папку назначения ПО ДЕСКРИПТОРАМ, ни разу не пройдя симлинк: корень стенда (его задаёт админ) → mesh-pilot10 → <sid> | rt.
        Симлинк или не папка на любом уровне — Simlink (ничего не пишем и не chown-им). Недостающий уровень создаём mkdir БЕЗ exist_ok и только его
        (под root — fchown на владельца корня стенда); существующие папки не chown-им никогда — их владельца не меняем."""
        rel = os.path.relpath(os.path.dirname(dest), self.stend).split(os.sep)
        fd = os.open(self.stend, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in rel:
                try:
                    st = os.stat(part, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    st = None
                if st is not None and not stat.S_ISDIR(st.st_mode):
                    raise Simlink(f'«{part}» — {"симлинк" if stat.S_ISLNK(st.st_mode) else "не папка"}')
                sozdana = st is None
                if sozdana:
                    os.mkdir(part, 0o755, dir_fd=fd)                  # без exist_ok: чужое, появившееся между проверкой и mkdir, — FileExistsError → отказ
                try:
                    nfd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                except OSError as e:                                  # подменили симлинком между проверкой и открытием
                    raise Simlink(f'«{part}» подменена: {e!r}') from e
                if sozdana and self.uid is not None:
                    os.fchown(nfd, self.uid, self.gid)
                os.close(fd)
                fd = nfd
        except BaseException:
            os.close(fd)
            raise
        return fd

    def zapisat(self, dest, writer, frm):
        iz_proda = frm.startswith(self.prod)
        try:
            dfd = self._papka_fd(dest)
        except Simlink as e:
            self.c['otkaz'] += 1
            self._line('ОТКАЗ-СИМЛИНК', dest, f'{e} — запись и chown не делаются')
            return
        except OSError as e:
            self.c['otkaz'] += 1
            self._line('ОТКАЗ', dest, f'папка назначения: {e!r}'[:200])
            return
        name = os.path.basename(dest)
        tmp = f'.dosinhr-{os.getpid()}-{os.urandom(4).hex()}.tmp'
        tmp_est = False
        try:
            # временный файл: O_EXCL + O_NOFOLLOW (подложенный симлинк/файл не откроется), права и владелец — по дескриптору
            fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dfd)
            tmp_est = True
            with os.fdopen(fd, 'w+b') as f:
                writer(f)                                       # локальный файл копируется, прод — стримом; в памяти ничего не копится
                f.flush()
                n = os.fstat(f.fileno()).st_size
                f.seek(0)
                head = f.read(4)
                if not (MIN_GLB < n <= self.max_b and head == b'glTF'):
                    self.c['otkaz'] += 1
                    self._line('ОТКАЗ', dest, f'получено не GLB / пусто / больше потолка ({n} Б) из {frm}')
                    return
                os.fchmod(f.fileno(), 0o644)
                if self.uid is not None:
                    os.fchown(f.fileno(), self.uid, self.gid)
                f.seek(0)
                digest = sha_fobj(f)[:10]
            try:
                os.stat(name, dir_fd=dfd, follow_symlinks=False)  # есть — в том числе симлинк на месте dest — не трогаем
                self.c['est'] += 1
                return
            except FileNotFoundError:
                pass
            try:
                os.link(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd, follow_symlinks=False)   # link не перезаписывает существующий
            except FileExistsError:
                self.c['est'] += 1
                return
        except TeloBolshe as e:                                 # Content-Length соврал: отказ по файлу, прод не виноват — сбои не копим
            self.c['otkaz'] += 1
            self._line('ОТКАЗ', dest, f'тело больше потолка ({self.max_b // (1024 * 1024)} МБ): {e}'[:200])
            return
        except Exception as e:  # noqa: BLE001 — сеть/диск: файл пропущен, остальные продолжаются
            self.c['otkaz'] += 1
            if iz_proda and not net_na_prode(e):
                self.sboev += 1
                self._stop_if_many()
            self._line('ОТКАЗ', dest, f'запись: {e!r}'[:200])
            return
        finally:
            if tmp_est:
                try:
                    os.unlink(tmp, dir_fd=dfd)                  # только наш временный файл
                except FileNotFoundError:
                    pass
            os.close(dfd)
        if iz_proda:
            self.sboev = 0
            if self.pamyat:
                self.pamyat.zabyt(dest)
        self.c['dobavleno'] += 1
        self.c['bajt'] += n
        self._line('ДОБАВЛЕНО', dest, f'{n} Б sha {digest} из {frm}')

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
        if self.pamyat and not self.proba:
            self.pamyat.save()
        total = sum(p[1] for p in plan)
        limit = int(self.max_gb * 1024 ** 3)
        if total > limit:
            self.log(f'{now()} ПОТОЛОК: к добавлению {len(plan)} файлов, {total / 1024 ** 3:.2f} ГБ > {self.max_gb} ГБ — ничего не записано; сузить список или поднять --max-gb по слову директора')
            return 3
        for dest, n, writer, frm in plan:
            if self.proba:
                self._line('БУДЕТ-ДОБАВЛЕНО', dest, f'{n} Б из {frm}')
                self.c['dobavleno'] += 1
                self.c['bajt'] += n
            elif self.prod_stop and frm.startswith(self.prod):
                self.c['propusk'] += 1
            else:
                self.zapisat(dest, writer, frm)
        if self.pamyat and not self.proba:
            self.pamyat.save()
        c = self.c
        sobytie = c['dobavleno'] or c['rashozhdenie'] or c['otkaz'] or c['sboj_proda'] or c['propusk'] or c['net_nigde_tur']
        if self.iz_prod or self.proba or sobytie:               # таймерный (локальный) запуск без новостей журнал не засоряет
            self.log(f'{now()} ИТОГО {"ПРОБА " if self.proba else ""}{"БЕЗ-ПРОДА " if not self.iz_prod else ""}sid {len(sids)}: добавлено {c["dobavleno"]} ({c["bajt"] / 1048576:.1f} МБ), уже есть {c["est"]}, '
                     f'расхождений {c["rashozhdenie"]}, нет нигде {c["net_nigde"]} (из них нужны туру {c["net_nigde_tur"]}, по памяти без запроса {c["iz_pamyati"]}), '
                     f'отказов {c["otkaz"]}, сбоев прода {c["sboj_proda"]}, пропущено из-за сбоя {c["propusk"]}')
        if c['otkaz'] or c['sboj_proda'] or c['propusk']:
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
    ap.add_argument('--bez-proda', action='store_true', help='режим таймера: 0 запросов к проду; список sid — из галереи и rt на pakardev (если нет --ids-file)')
    ap.add_argument('--rt-polnye', action='store_true')
    ap.add_argument('--polnaya-sverka', action='store_true', help='у существующих файлов сверять sha256, а не только размер (читает гигабайты)')
    ap.add_argument('--max-mb', type=float, default=10.0)
    ap.add_argument('--max-gb', type=float, default=3.0)
    ap.add_argument('--proba', action='store_true')
    ap.add_argument('--zapros', action='store_true')
    ap.add_argument('--pamyat', default=PAMYAT, help='файл отрицательной памяти «на проде нет» (JSON); пустая строка — без памяти')
    ap.add_argument('--ttl-ch', type=float, default=24.0, help='часов не перепроверять на проде то, чего там нет')
    ap.add_argument('--sbros-pamyati', action='store_true', help='обнулить отрицательную память перед запуском')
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
        if a.ids_file:
            sids = sids_from_text(a.ids_file)
        elif a.bez_proda:
            sids = sids_local(a.gallery, a.rt)                  # без сети вообще: индекс прода тоже не берём
        else:
            sids = sids_from_index(a.index)
    except Exception as e:  # noqa: BLE001
        log(f'{now()} ОШИБКА: список sid не получен: {e!r}')
        return 2
    tur = sids_from_text(a.tur_spisok) if a.tur_spisok else []
    pamyat = Pamyat(a.pamyat, a.ttl_ch, log=log) if a.pamyat and not a.bez_proda else None
    if pamyat and a.sbros_pamyati and not a.proba:
        pamyat.sbros()
        log(f'{now()} ПАМЯТЬ сброшена руками: {a.pamyat}')
    s = Sync(a.stend, gallery=a.gallery, rt_dir=a.rt, proba=a.proba, iz_prod=not a.bez_proda, rt_polnye=a.rt_polnye,
             max_mb=a.max_mb, max_gb=a.max_gb, tur=tur, log=log, polnaya=a.polnaya_sverka, pamyat=pamyat)
    return s.run(sids)


if __name__ == '__main__':
    sys.exit(main())
