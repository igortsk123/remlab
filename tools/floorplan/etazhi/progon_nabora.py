#!/usr/bin/env python3
"""ПРОГОН НАБОРА ЛИСТОВ ОЧЕРЕДЯМИ (T-20261207-22, владелец TG 4150/4152/4153): каждый шаг копит свою пачку на диске, следующий разгребает; ни один не ждёт следующего.

  chtenie  чтение листа моделью (учётки Claude): `try_etazhi.py job` до ответа агента, полный путь НЕ считается (`progon_tolko_chtenie.py`);
  polnyj   полный путь /try по накопившимся прочитанным — пачкой на Salad (`progon_salad.py`), БЕЗ модели: N листов или T минут, что раньше, либо чтение кончилось;
ЛЮБОЙ вызов модели — только в шаге чтения (директор 07.12). Второй проход /try (модель внутри полного пути) в копии кода прогона выключается; понадобится — это
ещё одна очередь чтения (учётки) со своим шагом, а не вызов с машины Salad.
  svodka   itog.tsv и svodka.txt по готовым (+ своя команда страницы).

Очередь шага — папка ocheredi/<шаг>/{vhod,vyhod,sboj}: файл-маркер на лист. Сделал — следующему кладётся маркер в vhod, свой переезжает в vyhod. Упавший лист
остаётся в своей vhod (в хвост) до `popytok` попыток, дальше — sboj. Каждый шаг под своим замком: второй такой же запуск того же шага отказывает.
Повторный запуск той же команды продолжает: прочитанное второй раз не читается.

    python3 tools/floorplan/etazhi/progon_nabora.py <папка прогона> --nabor nabor.tsv --sha <SHA> --snap <снимок> [--zapusk]
Без --zapusk — только печатает, что будет. nabor.tsv: столбцы name, file[, mime, listing_file]. Стоп — файл <папка>/STOP.
Платное: чтения (подписка + подписи листа Gemini, как на сайте) и Salad (потолок на пачку и на прогон)."""
from __future__ import annotations

import argparse
import contextlib
import csv
import fcntl
import hashlib
import json
import mimetypes
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
PRAVILA = HERE / 'rules' / 'progon_nabora.json'
SHAGI = ('chtenie', 'polnyj', 'svodka')
PAPKI = {'chtenie': '1-chtenie', 'polnyj': '2-polnyj', 'svodka': '3-svodka'}
PORO_STOROZHA = 50                                  # ≥ 50 листов — только со словом владельца (P-072)
VTOROJ = Path('tools/scout/rules/try-vtoroj-prohod.json')
GIT_CHUZHIE = ('GIT_DIR','GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY')


class Otkaz(SystemExit):
    pass


def seichas() -> str:
    return subprocess.run(['date', '+%a %d.%m %H:%M:%S'], env={'TZ': 'Europe/London', 'PATH': '/usr/bin:/bin'}, capture_output=True, text=True).stdout.strip()


def sha_f(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def zapisat(p: Path, d) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name('.%s.%d.%d.tmp' % (p.name, os.getpid(), threading.get_ident()))
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    os.replace(tmp, p)


def chitat(p: Path, inache=None):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return inache


def git(repo, *args) -> str:
    env = {k: v for k, v in os.environ.items() if k not in GIT_CHUZHIE}
    r = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        raise Otkaz('git %s: %s' % (args[0], r.stderr.strip()[-300:]))
    return r.stdout.strip()


# ---------------------------------------------------------------- прогон и очереди
class Progon:
    def __init__(self, root, pravila: dict):
        self.root = Path(root).resolve()
        self.p = pravila
        self.zamok_zhurnala = threading.Lock()

    def hod(self, s: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        with self.zamok_zhurnala, (self.root / 'hod.txt').open('a', encoding='utf-8') as f:
            f.write('%s progon: %s\n' % (seichas(), s))
        print(s, flush=True)

    def stop(self) -> bool:
        return (self.root / 'STOP').exists()

    def q(self, shag: str, chast: str) -> Path:
        return self.root / 'ocheredi' / PAPKI[shag] / chast

    def sozdat_ocheredi(self) -> None:
        for s in SHAGI:
            for c in ('vhod', 'vyhod', 'sboj'):
                self.q(s, c).mkdir(parents=True, exist_ok=True)

    def zhdut(self, shag: str) -> list[tuple[str, dict]]:
        """что ждёт в очереди шага: [(лист, маркер)] — сперва меньше попыток, потом кто раньше встал."""
        r = [(p.stem, chitat(p, {})) for p in self.q(shag, 'vhod').glob('*.json')]
        return sorted(r, key=lambda x: (x[1].get('popytok', 0), x[1].get('t', 0), x[0]))

    def izvesten(self, shag: str, name: str) -> bool:
        return any((self.q(shag, c) / (name + '.json')).exists() for c in ('vhod', 'vyhod', 'sboj'))

    def postavit(self, shag: str, name: str, **extra) -> None:
        if not self.izvesten(shag, name):
            zapisat(self.q(shag, 'vhod') / (name + '.json'), dict(popytok=0, t=time.time(), **extra))

    def v_svodku(self, name: str) -> None:
        """сводке — «по листу что-то изменилось»: маркер встаёт заново, даже если лист уже был в ней."""
        zapisat(self.q('svodka', 'vhod') / (name + '.json'), {'t': time.time()})

    def gotov(self, shag: str, name: str, dalshe: str | None = None, **extra) -> None:
        """сперва маркер следующему шагу, потом свой переезжает в vyhod: обрыв между ними — лист пройдёт шаг ещё раз (готовое не пересчитывается), но не потеряется."""
        if dalshe:
            self.postavit(dalshe, name)
        src = self.q(shag, 'vhod') / (name + '.json')
        zapisat(src, dict(chitat(src, {}), gotovo=seichas(), **extra))
        os.replace(src, self.q(shag, 'vyhod') / src.name)

    def upal(self, shag: str, name: str, prichina: str) -> bool:
        """→ True, если лист ещё повторим (остался в очереди своего шага)."""
        src = self.q(shag, 'vhod') / (name + '.json')
        m = chitat(src, {})
        m.update(popytok=m.get('popytok', 0) + 1, t=time.time(), prichina=prichina[:600])
        zapisat(src, m)
        if m['popytok'] < self.p['popytok']:
            return True
        os.replace(src, self.q(shag, 'sboj') / src.name)
        self.v_svodku(name)
        self.hod('❗ %s: %s не прошёл %d раз(а) — %s' % (shag, name, m['popytok'], prichina[:200]))
        return False

    # замки: один живой процесс на шаг
    def zamok(self, shag: str):
        """→ открытый файл с замком шага или None (шаг уже идёт — здесь или в другом процессе)."""
        p = self.root / 'ocheredi' / PAPKI[shag] / 'zamok'
        p.parent.mkdir(parents=True, exist_ok=True)
        f = p.open('a')
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return None
        return f

    def idet(self, shag: str) -> bool:
        f = self.zamok(shag)
        if f is None:
            return True
        f.close()
        return False


# ---------------------------------------------------------------- набор и паспорт
def prochitat_nabor(path) -> list[dict]:
    path = Path(path).resolve()
    rows = list(csv.DictReader(path.open(encoding='utf-8'), delimiter='\t'))
    if not rows or 'name' not in rows[0] or 'file' not in rows[0]:
        raise Otkaz('%s: нужны столбцы name и file' % path)
    imena = set()
    for r in rows:
        n = r['name']
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}', n or '') or n in imena:
            raise Otkaz('%s: имя листа негодно или повторяется: %r (латиница, цифры, - _)' % (path, n))
        imena.add(n)
        for k in ('file', 'listing_file'):
            if r.get(k):
                p = Path(r[k]) if os.path.isabs(r[k]) else path.parent / r[k]
                if not p.is_file():
                    raise Otkaz('%s: %s листа %s не найден: %s' % (path, k, n, p))
                r[k] = str(p.resolve())
        r['mime'] = r.get('mime') or mimetypes.guess_type(r['file'])[0] or 'image/jpeg'
    return rows


def pasport(a, rows: list[dict], sha: str) -> dict:
    """что определяет результат: набор, код, накладки (ключи цепочки), снимок чтения, подмены. Числа скорости (потоки, N, T) сюда не входят."""
    snap = Path(a.snap).resolve() if a.snap else None
    sums = snap / 'SHA256SUMS' if snap else None
    return {'nabor': {r['name']: [sha_f(r['file']), sha_f(r['listing_file']) if r.get('listing_file') else ''] for r in rows},
            'sha': sha, 'nakladka': {k: sha_f(v) for k, v in sorted(nakladki(a).items())},
            'snimok': {'put': str(snap) if snap else '', 'sha256sums': sha_f(sums) if sums and sums.is_file() else ''},
            'chitalka': sha_f(a.chitalka) if a.chitalka else '',
            'salad_podmena': [sha_f(x) if os.path.isfile(x) else x for x in shlex.split(a.salad)] if a.salad else '',
            'vtoroj_prohod': 'выключен: модель — только в шаге чтения'}


def nakladki(a) -> dict:
    r = {}
    for s in a.nakladka or []:
        if '=' not in s:
            raise Otkaz('--nakladka %r: ждали <путь в репозитории>=<файл>' % s)
        rel, src = s.split('=', 1)
        if os.path.isabs(rel) or '..' in Path(rel).parts or not Path(src).is_file():
            raise Otkaz('--nakladka %r: путь внутри репозитория и существующий файл' % s)
        r[rel] = str(Path(src).resolve())
    return r


def sverit_pasport(P: Progon, pas: dict) -> None:
    p = P.root / 'PASPORT.json'
    bylo = chitat(p)
    if bylo is None:
        zapisat(p, pas)
        return
    raznoe = sorted(k for k in set(pas) | set(bylo) if pas.get(k) != bylo.get(k))
    if raznoe:
        raise Otkaz('паспорт прогона не совпал (%s): это другой прогон — новая папка' % ', '.join(raznoe))


def vyklyuchit_vtoroj(wt: Path) -> None:
    """второй проход в копии прогона — выкл (в т. ч. поверх накладки): полный путь идёт на Salad без модели. Изменённый файл едет на машины накладкой."""
    p = wt / VTOROJ
    d = chitat(p)
    blok = d.get('vtoroj_prohod') if isinstance(d, dict) else None
    if isinstance(blok, dict) and blok.get('enabled') is not False:
        blok['enabled'] = False
        zapisat(p, d)
    elif p.exists() and not isinstance(blok, dict):
        raise Otkaz('%s: не разобрал настройки второго прохода — не знаю, выключен ли он' % p)


def kod_progona(P: Progon, a, sha: str) -> Path:
    """замороженная копия кода по SHA + накладки + второй проход выкл; одна на весь прогон."""
    wt = P.root / 'wt'
    if not wt.is_dir():
        git(a.repo, 'worktree', 'add', '--detach', str(wt), sha)
        for rel, src in nakladki(a).items():
            (wt / rel).parent.mkdir(parents=True, exist_ok=True)
            (wt / rel).write_bytes(Path(src).read_bytes())
    elif git(wt, 'rev-parse', 'HEAD') != sha:
        raise Otkaz('%s: копия кода не на %s' % (wt, sha[:9]))
    vyklyuchit_vtoroj(wt)
    return wt


# ---------------------------------------------------------------- шаг 1: чтение
def job_id(name: str) -> str:
    return 'pc-pn-' + name


def rabochaya(P: Progon, name: str) -> Path:
    return P.root / 'rab' / name


def otvet_est(wd: Path) -> bool:
    """то же условие, что `try_etazhi.otvet_gotov`."""
    return any((o / 'plan-clean.json').is_file() and (o / 'guard.json').is_file() for o in Path(wd).glob('etazhi/run/try-*/opus'))


def komanda_chteniya(P: Progon, a, wt: Path, r: dict) -> list[str]:
    nachalo = [sys.executable, '-u', a.chitalka] if a.chitalka else [a.py, '-u', str(HERE / 'progon_tolko_chtenie.py'), str(wt)]
    cmd = nachalo + ['job', '--input', r['file'], '--mime', r['mime'], '--workdir', str(rabochaya(P, r['name'])), '--job-id=' + job_id(r['name']),
                     '--cap-usd', '0.10', '--runs-dir', str(P.root / 'runs'), '--snap', str(Path(a.snap).resolve()) if a.snap else '-']
    if r.get('listing_file'):
        cmd += ['--listing-file', r['listing_file']]
    if not a.so_slotom:
        cmd.append('--no-slot')                      # чтение — ожидание сети: в очередь тяжёлых pakardev не встаёт
    return cmd


def okruzhenie_chteniya(P: Progon, a, wt: Path) -> dict:
    e = dict(os.environ, OPUS_AGENT_CLAUDE=str(wt / 'tools/floorplan/uchetki_claude.py'), OPUS_AGENT_LIMIT_CMD=str(wt / 'tools/floorplan/uchetki_limit.py'),
             UCHETKI_LOG=str(P.root / 'uchetki.jsonl'), TRIAL_ETAZHI_DAY_CAP='400', TRIAL_ETAZHI_TIMEOUT_S=str(P.p['srok_chteniya_s']), TRIAL_READER='etazhi', PYTHONUNBUFFERED='1')
    if a.uchetki_rules:
        e['UCHETKI_RULES'] = str(Path(a.uchetki_rules).resolve())
    e.pop('TRIAL_ETAZHI_SNAP', None)
    return e


def potokov_po_pravilu(P: Progon, wt: Path, a) -> int:
    """--potokov auto: правило учёток T-20261207-21 (`uchetki.potokov`, открытые по `uchetki.decide`), если оно есть в коде прогона; нет или не ответило — число из правил прогона."""
    if str(a.potokov) != 'auto':
        return max(1, int(a.potokov))
    kod = ('import sys,json,subprocess; sys.path.insert(0,sys.argv[1]); import uchetki as u\n'
           'r=u.load_rules(sys.argv[2] or None); imena,_=u.decide(u.survey(r),u.thresholds(r),rules=r)\n'
           'hosty={x["name"]:x.get("host") for x in r["uchetki"]}; n=0\n'
           'for i in imena:\n'
           '    c=["free","-b"] if not hosty.get(i) else ["ssh","-o","BatchMode=yes","-o","ConnectTimeout=10",hosty[i],"free","-b"]\n'
           '    t=subprocess.run(c,capture_output=True,text=True,timeout=30).stdout\n'
           '    m=[x.split() for x in t.splitlines() if x.startswith("Mem")]\n'
           '    n+=u.potokov(i,r,int(m[0][6])/2**30 if m else None)\n'
           'print(n)')
    try:
        r = subprocess.run([a.py, '-c', kod, str(wt / 'tools/floorplan'), a.uchetki_rules or ''], capture_output=True, text=True, timeout=180)
        n = int(r.stdout.strip().splitlines()[-1])
        if r.returncode == 0 and n > 0:
            P.hod('чтение: потоков %d по правилу учёток' % n)
            return n
        why = 'открытых мест 0' if r.returncode == 0 else r.stderr.strip()[-160:]
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as e:
        why = type(e).__name__
    P.hod('чтение: правило учёток не сработало (%s) — потоков %d' % (why, P.p['potokov_zapas']))
    return P.p['potokov_zapas']


def shag_chtenie(P: Progon, a, wt: Path, rows: list[dict]) -> int:
    po_imeni = {r['name']: r for r in rows}
    env = okruzhenie_chteniya(P, a, wt)
    n = potokov_po_pravilu(P, wt, a)
    lock, v_rabote, st = threading.Lock(), set(), {'podryad': 0, 'stop': False, 'pauza_do': 0.0}

    def vzyat():
        with lock:
            if st['stop'] or P.stop():
                return None, True
            zhdut = [(x, m) for x, m in P.zhdut('chtenie') if x not in v_rabote and x in po_imeni]
            if not zhdut:
                return None, not v_rabote
            if time.time() < st['pauza_do']:
                return None, False
            v_rabote.add(zhdut[0][0])
            return zhdut[0][0], False

    def odin(name: str) -> None:
        wd = rabochaya(P, name)
        wd.mkdir(parents=True, exist_ok=True)
        if not otvet_est(wd):
            if (wd / 'error.json').exists():
                os.replace(wd / 'error.json', wd / ('error.prezhnij-%d.json' % time.time_ns()))
            with (wd / 'pipeline.log').open('ab') as lg:
                try:
                    rc = subprocess.run(komanda_chteniya(P, a, wt, po_imeni[name]), env=env, stdout=lg, stderr=subprocess.STDOUT,
                                        timeout=P.p['srok_chteniya_s'], cwd=str(wt)).returncode
                except subprocess.TimeoutExpired:
                    rc = 124
        else:
            rc = 0
        if otvet_est(wd):
            P.gotov('chtenie', name, dalshe='polnyj')
            with lock:
                st['podryad'] = 0
            return
        err = chitat(wd / 'error.json', {}) or {}
        if err.get('retryable') and err.get('retryAfterSec'):              # «позже» (лимит учёток): не попытка и не сбой листа
            with lock:
                st['pauza_do'] = time.time() + min(float(err['retryAfterSec']), P.p['pauza_max_s'])
            P.hod('чтение: %s отложен — %s' % (name, str(err.get('detail'))[:160]))
            return
        P.upal('chtenie', name, 'rc=%d %s' % (rc, err.get('detail') or err.get('code') or 'ответа агента нет'))
        with lock:
            st['podryad'] += 1
            if st['podryad'] >= P.p['sboev_podryad'] and not st['stop']:
                st['stop'] = True
                P.hod('❗ чтение остановлено: %d сбоев подряд — разбор, потом повторить команду' % st['podryad'])

    def rabochij() -> None:
        while True:
            name, konec = vzyat()
            if konec:
                return
            if name is None:
                time.sleep(P.p['opros_s'])
                continue
            try:
                odin(name)
            except Exception as e:  # noqa: BLE001 — сбой одного листа не роняет поток: попытка листа, дальше по очереди
                P.upal('chtenie', name, '%s: %s' % (type(e).__name__, e))
            finally:
                with lock:
                    v_rabote.discard(name)

    P.hod('чтение: ждут %d, потоков %d' % (len(P.zhdut('chtenie')), n))
    th = [threading.Thread(target=rabochij) for _ in range(n)]
    [t.start() for t in th]
    [t.join() for t in th]
    P.hod('чтение: закончено, прочитано %d, не прошли %d, ждут %d' % (len(list(P.q('chtenie', 'vyhod').glob('*.json'))), len(list(P.q('chtenie', 'sboj').glob('*.json'))), len(P.zhdut('chtenie'))))
    return 0 if not (st['stop'] or P.zhdut('chtenie') or list(P.q('chtenie', 'sboj').glob('*.json'))) else 1


# ---------------------------------------------------------------- шаг 2: полный путь пачкой
def pora(zhdut: list, teper: float, n: int, t_min: float, chtenie_idet: bool) -> str:
    """пора ли отдавать пачку: набралось N · самый старый ждёт T минут · чтение кончилось. → причина или ''."""
    if not zhdut:
        return ''
    if len(zhdut) >= n:
        return 'набралось %d' % len(zhdut)
    starshij = teper - min(m.get('t', teper) for _, m in zhdut)
    if starshij >= t_min * 60:
        return 'ждёт %d мин' % int(starshij // 60)
    return '' if chtenie_idet else 'чтение кончилось'


def potracheno(P: Progon) -> float:
    return sum(float((chitat(p / 'itog.json') or {}).get('usd', (chitat(p / 'pachka.json') or {}).get('cap', 0.0))) for p in (P.root / 'pachki').glob('[0-9]*'))


def shag_polnyj(P: Progon, a, wt: Path, sha: str, rows: list[dict]) -> int:
    po_imeni = {r['name']: r for r in rows}
    cmd = shlex.split(a.salad) if a.salad else [a.py, str(HERE / 'progon_salad.py')]
    pustyh = 0
    while not P.stop():
        idet = P.idet('chtenie')                     # СНАЧАЛА спросить, идёт ли чтение, потом читать очередь: иначе последний лист мог проскочить между ними
        zhdut = [(x, m) for x, m in P.zhdut('polnyj') if x in po_imeni]
        if not zhdut and not idet:
            break
        why = pora(zhdut, time.time(), a.pachka_n, a.pachka_min, idet)
        if not why:
            time.sleep(P.p['opros_s'])
            continue
        spent = potracheno(P)
        if spent + a.cap_pachka > a.cap_vsego + 1e-9:
            P.hod('❗ полный путь остановлен: расход %.3f + пачка до %.2f выше потолка прогона %.2f долл. — ждут %d листов' % (spent, a.cap_pachka, a.cap_vsego, len(zhdut)))
            return 1
        imena = [x for x, _ in zhdut][:P.p['pachka_max']]
        k = 1 + max((int(p.name) for p in (P.root / 'pachki').glob('[0-9]*') if p.name.isdigit()), default=0)
        d = P.root / 'pachki' / ('%03d' % k)
        d.mkdir(parents=True)
        zapisat(d / 'pachka.json', {'papka': str(d), 'progon': str(P.root), 'repo': str(a.repo), 'kod': str(wt), 'sha': sha, 'snimok': str(Path(a.snap).resolve()) if a.snap else '',
                                    'cap': a.cap_pachka, 'groups': a.groups, 'image': P.p['image'], 'max_min': P.p['max_min'],
                                    'listy': [{'name': x, 'workdir': str(rabochaya(P, x)), 'input': po_imeni[x]['file'], 'mime': po_imeni[x]['mime'],
                                               'listing': po_imeni[x].get('listing_file') or '', 'job_id': job_id(x)} for x in imena]})
        P.hod('полный путь: пачка %03d — листов %d (%s)' % (k, len(imena), why))
        with (d / 'salad.log').open('ab') as lg:
            rc = subprocess.run(cmd + [str(d / 'pachka.json')], stdout=lg, stderr=subprocess.STDOUT).returncode
        it = chitat(d / 'itog.json')
        ne_pogasheno = (it or {}).get('ne_pogasheno') or ('rc=4' if rc == 4 else '')
        if ne_pogasheno:                             # прежде всего прочего: пока стоп машин не подтверждён, новых пачек нет
            P.hod('❗❗ Salad: остановка машин не подтверждена (%s) — проверить tools/ops/salad_live.py; новых пачек не даю' % ne_pogasheno)
        if it is None or it.get('ne_zapustilas'):    # пачка не считалась вовсе — листы не виноваты, попытка не тратится
            pustyh += 1
            P.hod('❗ полный путь: пачка %03d не посчиталась (rc=%d): %s — см. %s' % (k, rc, (it or {}).get('ne_zapustilas') or 'нет itog.json', d / 'salad.log'))
            if ne_pogasheno:
                return 4
            if pustyh >= 2:
                P.hod('❗ полный путь остановлен: две пачки подряд не запустились')
                return 1
            time.sleep(P.p['opros_s'])
            continue
        pustyh = 0
        ok = 0
        for x in imena:
            r = (it.get('listy') or {}).get(x) or {}
            res = Path(r.get('papka') or '') / 'result.json'
            if r.get('ok') and res.is_file():
                P.gotov('polnyj', x, papka=r['papka'], pachka=k)
                P.v_svodku(x)
                ok += 1
            elif not r.get('ne_schitalsya'):                 # не дошла очередь внутри пачки — лист ждёт следующей, попытка не тратится
                P.upal('polnyj', x, r.get('prichina') or 'пачка не вернула result.json')
        P.hod('полный путь: пачка %03d — готово %d из %d, расход %.4f долл. (всего %.4f из %.2f)' % (k, ok, len(imena), float(it.get('usd', 0)), potracheno(P), a.cap_vsego))
        if ne_pogasheno:
            return 4
    P.hod('полный путь: закончено, готово %d, не прошли %d, ждут %d' % (len(list(P.q('polnyj', 'vyhod').glob('*.json'))), len(list(P.q('polnyj', 'sboj').glob('*.json'))), len(P.zhdut('polnyj'))))
    return 0 if not (P.zhdut('polnyj') or list(P.q('polnyj', 'sboj').glob('*.json'))) else 1


# ---------------------------------------------------------------- шаг 3: сводка
def svodka(P: Progon, rows: list[dict]) -> dict:
    kol = ['list', 'chtenie', 'polnyj', 'flagi', 'prichina', 'papka']
    stroki, schet = [], {'всего': len(rows), 'прочитано': 0, 'готово': 0, 'не прошли': 0}
    for r in rows:
        n = r['name']
        s = dict.fromkeys(kol, '')
        s['list'] = n
        for shag in ('chtenie', 'polnyj'):
            for chast, slovo in (('vyhod', 'готов'), ('sboj', 'сбой'), ('vhod', 'ждёт')):
                m = chitat(P.q(shag, chast) / (n + '.json'))
                if m is not None:
                    s[shag] = slovo
                    if chast == 'sboj':
                        s['prichina'] = m.get('prichina', '')
                    if shag == 'polnyj' and chast == 'vyhod':
                        s['papka'] = m.get('papka', '')
                    break
        res = chitat(Path(s['papka']) / 'result.json', {}) if s['papka'] else {}
        s['flagi'] = ','.join(str(x) for x in (res or {}).get('flags') or [])
        schet['прочитано'] += s['chtenie'] == 'готов'
        schet['готово'] += s['polnyj'] == 'готов'
        schet['не прошли'] += 'сбой' in (s['chtenie'], s['polnyj'])
        stroki.append(s)
    tsv = '\n'.join(['\t'.join(kol)] + ['\t'.join(str(s[k]).replace('\t', ' ').replace('\n', ' ') for k in kol) for s in stroki]) + '\n'
    (P.root / 'itog.tsv.tmp').write_text(tsv, encoding='utf-8')
    os.replace(P.root / 'itog.tsv.tmp', P.root / 'itog.tsv')
    tekst = '%s · %s · расход Salad %.4f долл.\n' % (seichas(), ', '.join('%s %d' % kv for kv in schet.items()), potracheno(P))
    (P.root / 'svodka.txt').write_text(tekst, encoding='utf-8')
    return schet


def shag_svodka(P: Progon, a, rows: list[dict]) -> int:
    def sobrat() -> None:
        for p in list(P.q('svodka', 'vhod').glob('*.json')):
            os.replace(p, P.q('svodka', 'vyhod') / p.name)
        s = svodka(P, rows)
        P.hod('сводка: %s' % ', '.join('%s %d' % kv for kv in s.items()))
        if a.stranicy_cmd:
            r = subprocess.run(a.stranicy_cmd.replace('{OUT}', shlex.quote(str(P.root))), shell=True, capture_output=True, text=True)
            if r.returncode != 0:
                P.hod('❗ сводка: команда страницы rc=%d %s' % (r.returncode, r.stderr.strip()[-300:]))

    while not P.stop():
        idet = P.idet('chtenie') or P.idet('polnyj')
        if any(P.q('svodka', 'vhod').glob('*.json')):
            sobrat()
        elif not idet:
            break
        else:
            time.sleep(P.p['opros_s'])
    sobrat()
    return 0


# ---------------------------------------------------------------- запуск
def razbor_argumentov(argv, p: dict):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('papka', help='папка прогона (новая для нового прогона; та же — продолжить)')
    ap.add_argument('--nabor', required=True)
    ap.add_argument('--sha', required=True, help='коммит кода прогона')
    ap.add_argument('--snap', default='', help='снимок чтения (папка с SHA256SUMS)')
    ap.add_argument('--nakladka', action='append', help='ключ цепочки: <путь в репозитории>=<файл> поверх кода по SHA; можно несколько')
    ap.add_argument('--shagi', default=','.join(SHAGI))
    ap.add_argument('--zapusk', action='store_true')
    ap.add_argument('--potokov', default='auto')
    ap.add_argument('--uchetki-rules', default='')
    ap.add_argument('--so-slotom', action='store_true', help='чтение встаёт в heavy-slot pakardev (как на сайте)')
    ap.add_argument('--pachka-n', type=int, default=p['pachka_n'])
    ap.add_argument('--pachka-min', type=float, default=p['pachka_min'])
    ap.add_argument('--groups', type=int, default=p['groups'])
    ap.add_argument('--cap-pachka', type=float, default=p['cap_pachka'])
    ap.add_argument('--cap-vsego', type=float, default=p['cap_vsego'])
    ap.add_argument('--slovo-vladelca', default='', help='слово владельца на пачку ≥ 50 листов (P-072)')
    ap.add_argument('--stranicy-cmd', default='', help='команда страницы после обновления сводки; {OUT} — папка прогона')
    ap.add_argument('--repo', default=str(REPO))
    ap.add_argument('--py', default=os.path.expanduser(p['py']) if os.path.exists(os.path.expanduser(p['py'])) else sys.executable)
    ap.add_argument('--chitalka', default='', help='ТОЛЬКО ПРОБЫ: скрипт вместо чтения моделью (тот же вид команды)')
    ap.add_argument('--salad', default='', help='ТОЛЬКО ПРОБЫ: команда вместо progon_salad.py (получает путь pachka.json)')
    return ap.parse_args(argv)


def main(argv=None) -> int:
    pravila = json.loads(PRAVILA.read_text(encoding='utf-8'))
    pravila.update(json.loads(os.environ.get('PROGON_PRAVILA') or '{}'))          # пробы и тесты: короткие паузы
    a = razbor_argumentov(argv, pravila)
    shagi = [s for s in a.shagi.split(',') if s]
    if not shagi or set(shagi) - set(SHAGI):
        raise Otkaz('шаги: %s' % ', '.join(SHAGI))
    if not 1 <= a.groups <= pravila['groups_max']:
        raise Otkaz('--groups от 1 до %d' % pravila['groups_max'])
    rows = prochitat_nabor(a.nabor)
    sha = git(a.repo, 'rev-parse', '--verify', a.sha + '^{commit}')
    if len(rows) >= PORO_STOROZHA and 'chtenie' in shagi and not a.slovo_vladelca:
        raise Otkaz('в наборе %d листов ≥ %d: нужно слово владельца — --slovo-vladelca "TG nnnn" (P-072)' % (len(rows), PORO_STOROZHA))
    if a.zapusk and not a.snap and not (a.chitalka and a.salad):
        raise Otkaz('нужен --snap: снимок чтения')
    P = Progon(a.papka, pravila)
    if not a.zapusk:
        print('СУХОЙ: листов %d, код %s, шаги %s, пачка %d листов или %g мин, Salad: машин ≤ %d, потолок %.2f на пачку и %.2f на прогон. Ничего не запущено.'
              % (len(rows), sha[:9], ','.join(shagi), a.pachka_n, a.pachka_min, a.groups, a.cap_pachka, a.cap_vsego))
        return 0
    P.root.mkdir(parents=True, exist_ok=True)
    zamki = {}
    for s in shagi:                                  # замки берутся ДО старта потоков: следующий шаг сразу видит, что предыдущий идёт
        zamki[s] = P.zamok(s)
        if zamki[s] is None:
            raise Otkaz('шаг %s этого прогона уже идёт в другом процессе' % s)
    P.sozdat_ocheredi()
    sverit_pasport(P, pasport(a, rows, sha))
    wt = kod_progona(P, a, sha)
    if 'chtenie' in shagi:
        for r in rows:
            P.postavit('chtenie', r['name'])
    P.hod('=== прогон: листов %d, код %s, шаги %s%s ===' % (len(rows), sha[:9], ','.join(shagi), '' if not a.slovo_vladelca else ', слово владельца ' + a.slovo_vladelca))
    rc = {}
    f = {'chtenie': lambda: shag_chtenie(P, a, wt, rows), 'polnyj': lambda: shag_polnyj(P, a, wt, sha, rows), 'svodka': lambda: shag_svodka(P, a, rows)}

    def vesti(s: str) -> None:
        try:
            rc[s] = f[s]()
        except BaseException as e:  # noqa: BLE001 — падение шага не должно быть тихим и не должно останавливать остальные
            rc[s] = 2
            P.hod('❗ шаг %s упал: %s: %s' % (s, type(e).__name__, str(e)[:400]))
        finally:
            with contextlib.suppress(OSError):
                zamki[s].close()

    th = [threading.Thread(target=vesti, args=(s,)) for s in shagi]
    [t.start() for t in th]
    [t.join() for t in th]
    return max(rc.values(), default=0)


if __name__ == '__main__':
    sys.exit(main())
