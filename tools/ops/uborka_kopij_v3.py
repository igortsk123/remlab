#!/usr/bin/env python3
"""uborka_kopij_v3.py — Z4339 (№4 «уборка копий», план Астры napr6 01.01, TG 2296 владельца): уборщик и ограничитель копий рабочих на pakardev (~/remlab-wt).
Заменяет `wt-starye-snyat-v2.sh` (тот снимал по часам и стирал неотслеживаемое без архива). Отличия от v2 и от `uborka_kopij.py` (снимает влитое по часам) и `uborka_okon.py` (Z3946, по часам):
здесь решает ОЧЕРЕДЬ — копия снимается, только если задача принята и в main лежат и SHA сдачи, и HEAD копии.

Команды (по умолчанию СУХО — только решения; `--primenit` — действовать):
  tsikl      один проход: решение по каждой копии, снятие безопасных, архив грязных, строка метрик; код 0; очередь недоступна — 2, ничего не снимается
  sozdat     OKNO ZADACHA [--baza origin/main]   создать копию `<окно>-<Z>` под общим замком; отказ — код 3 (у окна уже 3 копии), 4 (мало места) или 6 (замок занят больше 60 с)
  podtverdit КОПИЯ   исполнитель подтверждает, что архив грязной копии ему не нужен в диске (сохранность проверена); только после этого копия снимается
  status     свободные ГБ, запрет новых копий, число копий по окнам, ждущие подтверждения

Копия = папка в корне с файлом `.git` (git worktree). Имя `<окно>-<Z…>` (p9-Z4310); другое имя, `c1-*` (поезд c1) — неизвестная/поезд, пропуск.
Решение по копии (первое «нет» — причина пропуска, в метрики уходит причиной):
  1. не копия git / имя не `<окно>-Z<номер>` → пропуск «неизвестная»; окно c1 (или из списка --poezd) → «поезд-c1»;
  2. в папке или рядом есть процесс (cwd внутри или путь в командной строке) → «процесс»;
  3. задачи нет в очереди → «нет-в-очереди»; задача не «принята» → «не-принята»; в сдаче нет SHA → «нет-sha-сдачи»;
  4. SHA сдачи не предок origin/main → «sha-не-в-main»; HEAD копии не предок → «head-не-в-main»;
  5. что-то менялось за последние 15 мин → «свежая»;
  6. копия чистая (нет правок отслеживаемого, нет неотслеживаемого, нет ценного игнорируемого) → снять `git worktree remove` БЕЗ --force;
  7. грязная (включая неотслеживаемое и игнорируемое) → архив ВНЕ диска pakardev (другое устройство, проверка: перечень и sha256 каждого файла перечитаны из архива),
     строка исполнителю (outbox), ждём `podtverdit`; за проход в архивы не больше 5 ГБ и на диске архива остаётся запас 5 ГБ — иначе копия остаётся («архив-лимит» / «архив-нет-места»); подтверждено и состояние не менялось после архива → правки и неотслеживаемое убираются, копия снимается.
Создание и снятие — под одним замком (flock): два окна не создадут и не снимут одновременно. До 3 копий на окно. Свободно < 20 ГБ — новые копии запрещены, пока не станет ≥ 30 ГБ.
Частота: свободно ≥ 30 ГБ — раз в 5 мин, < 30 ГБ — раз в минуту (`interval_s`). Метрики каждого прохода — `metriki.jsonl` (свободно ГБ, создано, снято, оставлено по причинам, освобождено ГБ).
Таймер включает директор (в `~/.config` и crontab эта задача ничего не меняет)."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_PO_UMOLCHANIYU = os.path.dirname(os.path.dirname(HERE))

PRAVILA = {
    'prostoj_min': 15,          # столько минут в копии ничего не менялось
    'max_na_okno': 3,
    'gb_chasto': 30.0,          # ниже — проход раз в минуту
    'gb_zapret': 20.0,          # ниже — запрет новых копий
    'gb_vosstanovit': 30.0,     # запрет снимается, когда свободно не меньше
    'interval_obychnyj_s': 300,
    'interval_chasto_s': 60,
    'max_snyatij_za_tsikl': 10,
    'skan_fajlov_max': 300000,
    'arhiv_max_gb_za_tsikl': 5.0,     # всего в архивы за один проход не больше; копия, чей архив не влезает, остаётся («архив-лимит») — решает директор
    'arhiv_zapas_gb': 5.0,            # на диске архива после записи должно остаться не меньше
}
VOSSTANOVIMOE = re.compile(r'(^|/)(node_modules|__pycache__|\.next|\.venv|venv[^/]*|\.pytest_cache|\.mypy_cache|\.ruff_cache|\.turbo|\.cache)(/|$)|\.pyc$')
IMYA = re.compile(r'^([a-z]\d{1,2})-[zZ](\d+)(?!\d)')
SHA = re.compile(r'\bSHA\b[\s:=`]*([0-9a-f]{7,40})\b', re.I)
POEZD_OKNA = ('c1',)


def sostoyanie_put(korn=None):
    return os.environ.get('UBORKA_V3_SOSTOYANIE') or os.path.expanduser('~/.local/state/uborka-kopij-v3')


# ───────────── чистые разборы и решение ─────────────
def razobrat_imya(imya):
    """→ (окно, 'Z4310') или (None, None)"""
    m = IMYA.match(imya)
    return (m.group(1), 'Z' + m.group(2)) if m else (None, None)


def okno_imeni(imya):
    m = re.match(r'^([a-z]\d{1,2})-', imya)
    return m.group(1) if m else None


def sha_sdachi(rezultat):
    m = SHA.search(rezultat or '')
    return m.group(1).lower() if m else None


def zadachi_iz_ocheredi(spisok):
    """[{z, sost, ispolnitel, rezultat…}] → {'Z4310': {'sost', 'ispolnitel', 'sha'}}; задачи «-priemka» — отдельные записи, сюда не попадают как основная."""
    r = {}
    for x in spisok:
        z = x.get('z')
        if not z:
            continue
        r[z] = {'sost': x.get('sost'), 'ispolnitel': x.get('ispolnitel'), 'sha': sha_sdachi(x.get('rezultat'))}
    return r


def interval_s(svobodno_gb, pr=PRAVILA):
    return pr['interval_chasto_s'] if svobodno_gb < pr['gb_chasto'] else pr['interval_obychnyj_s']


def zapret_novyh(svobodno_gb, bylo, pr=PRAVILA):
    """Гистерезис: < gb_zapret — включить; выключить только при ≥ gb_vosstanovit; между — как было."""
    if svobodno_gb < pr['gb_zapret']:
        return True
    if svobodno_gb >= pr['gb_vosstanovit']:
        return False
    return bool(bylo)


def reshenie(imya, fakty, zadachi, pr=PRAVILA, poezd=POEZD_OKNA):
    """Чистое решение по копии → (действие, причина). Действия: 'snyat', 'arhiv', 'snyat-posle-arhiva', 'propusk'.
    fakty: git (bool), processy (list), head_v_main (bool|None), vozrast_min, gryaznaya (bool), arhiv ({'proveren', 'podtverzhden', 'sostoyanie_sovpadaet'}|None)."""
    if not fakty.get('git'):
        return 'propusk', 'ne-kopiya'
    okno, z = razobrat_imya(imya)
    if okno is None:
        return 'propusk', 'neizvestnaya'
    if okno in poezd or okno_imeni(imya) in poezd:
        return 'propusk', 'poezd-c1'
    if fakty.get('processy'):
        return 'propusk', 'process'
    inf = zadachi.get(z)
    if inf is None:
        return 'propusk', 'net-v-ocheredi'
    if inf['sost'] != 'prinyata':
        return 'propusk', 'ne-prinyata'
    if not inf.get('sha'):
        return 'propusk', 'net-sha-sdachi'
    if fakty.get('sha_v_main') is not True:
        return 'propusk', 'sha-ne-v-main'
    if fakty.get('head_v_main') is not True:
        return 'propusk', 'head-ne-v-main'
    if fakty.get('vozrast_min', 0) < pr['prostoj_min']:
        return 'propusk', 'svezhaya'
    if not fakty.get('gryaznaya'):
        return 'snyat', 'chistaya'
    a = fakty.get('arhiv')
    if not a or not a.get('proveren'):
        return 'arhiv', 'gryaznaya'
    if not a.get('sostoyanie_sovpadaet'):
        return 'arhiv', 'izmenilas-posle-arhiva'
    if not a.get('podtverzhden'):
        return 'propusk', 'zhdet-podtverzhdeniya'
    return 'snyat-posle-arhiva', 'podtverzhdeno'


# ───────────── git, процессы, диск ─────────────
def git(d, *a, ok=(0,)):
    r = subprocess.run(['git', '-C', d, *a], capture_output=True, text=True)
    if r.returncode not in ok:
        raise RuntimeError('git %s: %s' % (' '.join(a[:2]), (r.stderr or r.stdout).strip()[:300]))
    return r


def predok_v(d, sha, base):
    """True/False; None — объекта нет в копии."""
    r = subprocess.run(['git', '-C', d, 'merge-base', '--is-ancestor', sha, base], capture_output=True, text=True)
    return True if r.returncode == 0 else False if r.returncode == 1 else None


def kopii(korn):
    """[(имя, путь)] — папки с файлом .git (worktree), не ссылки."""
    r = []
    for n in sorted(os.listdir(korn)):
        d = os.path.join(korn, n)
        if os.path.isdir(d) and not os.path.islink(d) and os.path.isfile(os.path.join(d, '.git')):
            r.append((n, d))
    return r


def processy_vnutri(korni):
    """{путь_копии: [pid…]} — cwd внутри копии или её путь в командной строке (кроме самого нас)."""
    me = os.getpid()
    res = {k: [] for k in korni}
    if not korni:
        return res
    obshchij = os.path.commonpath(korni) if len(korni) > 1 else os.path.dirname(korni[0])
    for p in os.listdir('/proc'):
        if not p.isdigit() or int(p) == me:
            continue
        try:
            cwd = os.readlink('/proc/%s/cwd' % p)
        except OSError:
            cwd = ''
        try:
            with open('/proc/%s/cmdline' % p, 'rb') as f:
                cmd = f.read().replace(b'\0', b' ').decode('utf-8', 'ignore')
        except OSError:
            cmd = ''
        if obshchij not in cwd and obshchij not in cmd:
            continue
        for k in korni:
            if (cwd == k or cwd.startswith(k + '/')) or (k + '/' in cmd or cmd.endswith(k) or (k + ' ') in cmd):
                res[k].append(int(p))
    return res


def blizhajshij(put):
    """Ближайшая существующая папка вверх по пути (устройство ещё не созданной папки архива = устройство родителя)."""
    p = os.path.abspath(put)
    while not os.path.exists(p) and p != os.path.dirname(p):
        p = os.path.dirname(p)
    return p


def svobodno_gb(put):
    return shutil.disk_usage(put).free / 1e9


def ustrojstvo(put):
    return os.stat(put).st_dev


def vozrast_min(d, pr=PRAVILA, teper=None):
    """Минут с последнего изменения любого файла (кроме восстановимого: node_modules, __pycache__…); лимит просмотра — защита от огромных деревьев."""
    teper = teper or time.time()
    nov, n = os.stat(d).st_mtime, 0
    for dp, dn, fn in os.walk(d):
        dn[:] = [x for x in dn if not VOSSTANOVIMOE.search(x + '/') and x != '.git']
        for x in fn + dn:
            try:
                nov = max(nov, os.lstat(os.path.join(dp, x)).st_mtime)
            except OSError:
                pass
            n += 1
        if n > pr['skan_fajlov_max']:
            return 0.0       # не смогли просмотреть — считаем свежей, не снимаем
    return max(0.0, (teper - nov) / 60.0)


def sostoyanie_kopii(d):
    """→ {'otsl': [правки отслеживаемого], 'neotsl': [неотслеживаемое], 'cennoe': [игнорируемое не из восстановимого]}; пути относительные."""
    r = git(d, '-c', 'core.quotepath=false', 'status', '--porcelain', '--ignored')
    otsl, neotsl, cennoe = [], [], []
    for s in r.stdout.splitlines():
        kod, p = s[:2], s[3:].strip().strip('"')
        if kod == '??':
            neotsl.append(p)
        elif kod == '!!':
            if not VOSSTANOVIMOE.search(p):
                cennoe.append(p)
        else:
            otsl.append(p)
    return {'otsl': otsl, 'neotsl': neotsl, 'cennoe': cennoe}


def otpechatok(d, sost):
    """Отпечаток грязного состояния: HEAD, список и размеры/время файлов + diff отслеживаемого — чтобы понять, менялось ли после архива."""
    h = hashlib.sha256()
    h.update(git(d, 'rev-parse', 'HEAD').stdout.encode())
    h.update(git(d, 'diff', 'HEAD').stdout.encode('utf-8', 'ignore'))
    for p in sorted(sost['neotsl'] + sost['cennoe']):
        for f in fajly_puti(d, p):
            st = os.lstat(f)
            h.update(('%s|%d|%d\n' % (os.path.relpath(f, d), st.st_size, st.st_mtime_ns)).encode('utf-8', 'ignore'))
    return h.hexdigest()


def fajly_puti(d, p):
    a = os.path.join(d, p.rstrip('/'))
    if os.path.isdir(a) and not os.path.islink(a):
        for dp, _dn, fn in os.walk(a):
            for x in sorted(fn):
                yield os.path.join(dp, x)
    elif os.path.lexists(a):
        yield a


# ───────────── архив вне диска ─────────────
def sha256_fajla(put):
    h = hashlib.sha256()
    with open(put, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def ocenka_arhiva_bajt(d, sost):
    """Сколько байт уйдёт в архив (файлы неотслеживаемого и ценного игнорируемого + patch правок), до сжатия — оценка сверху для лимита и проверки места."""
    n = len(git(d, 'diff', 'HEAD', '--binary').stdout.encode('utf-8', 'surrogateescape'))
    for p in sost['neotsl'] + sost['cennoe']:
        for f in fajly_puti(d, p):
            try:
                n += os.lstat(f).st_size
            except OSError:
                pass
    return n


def sdelat_arhiv(d, imya, kuda, korn, sost, teper=None):
    """Архив неотслеживаемого + ценного игнорируемого + patch правок отслеживаемого в `kuda` (другое устройство). Проверка — перечитать архив и сверить каждый файл (размер и sha256).
    → манифест {'arhiv', 'sha256_arhiva', 'fajlov', 'bajt', 'otpechatok', 'proveren': True, 'podtverzhden': False, 'head', 'imya', 'vremya'}; ошибка — RuntimeError."""
    if ustrojstvo(blizhajshij(kuda)) == ustrojstvo(korn):
        raise RuntimeError('архив на том же диске, что и копии — отказ (нужно вне диска pakardev)')
    os.makedirs(kuda, exist_ok=True)
    teper = teper or time.time()
    metka = time.strftime('%Y%m%dT%H%M%S', time.gmtime(teper))
    itog = os.path.join(kuda, '%s-%s.tar.gz' % (imya, metka))
    tmp = itog + '.tmp'
    fajly = []     # (путь_в_архиве, путь_на_диске)
    for p in sorted(sost['neotsl'] + sost['cennoe']):
        for f in fajly_puti(d, p):
            fajly.append((os.path.relpath(f, d), f))
    patch = git(d, 'diff', 'HEAD', '--binary').stdout
    with tarfile.open(tmp, 'w:gz') as t:
        for ar, f in fajly:
            t.add(f, arcname='fajly/' + ar, recursive=False)
        if patch:
            b = patch.encode('utf-8', 'surrogateescape')
            ti = tarfile.TarInfo('pravki-otslezhivaemogo.patch')
            ti.size, ti.mtime = len(b), int(teper)
            t.addfile(ti, io.BytesIO(b))
    ozhid = {'fajly/' + ar: (os.lstat(f).st_size, sha256_fajla(f)) for ar, f in fajly if os.path.isfile(f) and not os.path.islink(f)}
    bajt = 0
    with tarfile.open(tmp, 'r:gz') as t:
        nashli = set()
        for m in t.getmembers():
            if m.name in ozhid:
                h = hashlib.sha256()
                fo = t.extractfile(m)
                for b in iter(lambda: fo.read(1 << 20), b''):
                    h.update(b)
                if (m.size, h.hexdigest()) != ozhid[m.name]:
                    raise RuntimeError('архив не сошёлся с файлом: ' + m.name)
                nashli.add(m.name)
                bajt += m.size
        if nashli != set(ozhid):
            raise RuntimeError('в архиве нет файлов: %d' % len(set(ozhid) - nashli))
        if patch and 'pravki-otslezhivaemogo.patch' not in t.getnames():
            raise RuntimeError('в архиве нет patch правок')
    os.rename(tmp, itog)
    man = {'imya': imya, 'arhiv': itog, 'sha256_arhiva': sha256_fajla(itog), 'fajlov': len(ozhid), 'bajt': bajt, 'patch': bool(patch),
           'otpechatok': otpechatok(d, sost), 'head': git(d, 'rev-parse', 'HEAD').stdout.strip(), 'proveren': True, 'podtverzhden': False, 'vremya': teper}
    return man


def manifest_put(imya, papka):
    return os.path.join(papka, 'arhivy', imya + '.json')


def zagruzit_manifest(imya, papka):
    try:
        with open(manifest_put(imya, papka), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def zapisat_manifest(man, papka):
    p = manifest_put(man['imya'], papka)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
    os.replace(p + '.tmp', p)


def stroka_ispolnitelyu(okno, man):
    return ('%s: копия %s снята с учёта — принята и влита, но в ней были правки или неотслеживаемое. Сохранено в архив вне диска: %s (%d файлов, %d МБ, patch правок: %s, sha256 %s). '
            'Пока не подтвердите — копия НЕ снимается. Если архива достаточно: `python3 tools/ops/uborka_kopij_v3.py podtverdit %s`; нужно что-то забрать — скажите директору до подтверждения.'
            % (okno, man['imya'], man['arhiv'], man['fajlov'], man['bajt'] // (1 << 20), 'да' if man['patch'] else 'нет', man['sha256_arhiva'][:12], man['imya']))


# ───────────── замок ─────────────
class Zamok:
    def __init__(self, papka, zhdat_s=0):
        os.makedirs(papka, exist_ok=True)
        self.put, self.zhdat_s, self.f = os.path.join(papka, 'zamok'), zhdat_s, None

    def __enter__(self):
        self.f = open(self.put, 'a+')
        konec = time.time() + self.zhdat_s
        while True:
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.time() >= konec:
                    self.f.close()
                    raise TimeoutError('замок занят')
                time.sleep(0.2)

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


# ───────────── состояние, метрики ─────────────
def chitat_sost(papka):
    try:
        with open(os.path.join(papka, 'sost.json'), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {'zapret': False, 'sozdano': 0, 'sozdano_v_proshlyj': 0}


def pisat_sost(papka, s):
    os.makedirs(papka, exist_ok=True)
    with open(os.path.join(papka, 'sost.json.tmp'), 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False)
    os.replace(os.path.join(papka, 'sost.json.tmp'), os.path.join(papka, 'sost.json'))


def dobavit_strokoj(put, obj):
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'a', encoding='utf-8') as f:
        f.write(json.dumps(obj, ensure_ascii=False) + '\n')


def razmer_gb(d):
    r = subprocess.run(['du', '-sk', d], capture_output=True, text=True)
    try:
        return int(r.stdout.split()[0]) / 1048576.0
    except (ValueError, IndexError):
        return 0.0


# ───────────── создание ─────────────
def sozdat(okno, zadacha, korn, repo, baza='origin/main', papka=None, pr=PRAVILA, svobodno=svobodno_gb):
    """→ (код, сообщение). 0 создана; 3 у окна уже max копий; 4 мало места (запрет); 5 имя занято/ошибка git."""
    papka = papka or sostoyanie_put()
    imya = '%s-%s' % (okno, zadacha)
    if not re.fullmatch(r'[a-z]\d{1,2}', okno) or not re.fullmatch(r'Z\d+', zadacha):
        return 5, 'имя копии должно быть <окно>-Z<номер>, например p9-Z4310'
    with Zamok(papka, zhdat_s=60):
        sv = svobodno(korn)
        s = chitat_sost(papka)
        s['zapret'] = zapret_novyh(sv, s.get('zapret'), pr)
        pisat_sost(papka, s)
        if s['zapret']:
            return 4, 'свободно %.1f ГБ — новые копии запрещены, пока не станет ≥ %d ГБ' % (sv, pr['gb_vosstanovit'])
        svoi = [n for n, _d in kopii(korn) if okno_imeni(n) == okno]
        if len(svoi) >= pr['max_na_okno']:
            return 3, 'у окна %s уже %d копии (%s) — предел %d; снимите принятую или ждите уборщика' % (okno, len(svoi), ', '.join(svoi), pr['max_na_okno'])
        d = os.path.join(korn, imya)
        if os.path.lexists(d):
            return 5, 'папка %s уже есть' % d
        r = subprocess.run(['git', '-C', repo, 'worktree', 'add', '--detach', d, baza], capture_output=True, text=True)
        if r.returncode != 0:
            return 5, 'git worktree add: ' + (r.stderr or r.stdout).strip()[:300]
        s = chitat_sost(papka)
        s['sozdano'] = s.get('sozdano', 0) + 1
        pisat_sost(papka, s)
        return 0, d


# ───────────── проход ─────────────
def tsikl(korn, repo, ochered, arhiv_papka, papka=None, primenit=False, base='origin/main', pr=PRAVILA, tolko=None, poezd=POEZD_OKNA,
          svobodno=svobodno_gb, teper=None, out=sys.stdout, proc=processy_vnutri):
    """Один проход. `ochered` — список записей очереди (json spisok). → метрики (dict). Снятие и архив — под замком, только при primenit."""
    papka = papka or sostoyanie_put()
    teper = teper or time.time()
    zadachi = zadachi_iz_ocheredi(ochered)
    sv0 = svobodno(korn)
    metr = {'t': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(teper)), 'svobodno_gb': round(sv0, 2), 'primenit': bool(primenit), 'kopij': 0, 'snyato': [], 'arhiv': [], 'ostavleno': {}, 'osvobozhdeno_gb': 0.0}
    lok = Zamok(papka)
    try:
        lok.__enter__()
    except TimeoutError:
        metr['ostavleno']['zamok-zanyat'] = 1
        out.write('uborka-v3: уже идёт (замок занят)\n')
        return metr
    try:
        s = chitat_sost(papka)
        s['zapret'] = zapret_novyh(sv0, s.get('zapret'), pr)
        metr['zapret'] = s['zapret']
        metr['sozdano'] = s.get('sozdano', 0) - s.get('sozdano_v_proshlyj', 0)
        s['sozdano_v_proshlyj'] = s.get('sozdano', 0)
        metr['interval_s'] = interval_s(sv0, pr)
        cop = [(n, d) for n, d in kopii(korn) if not tolko or n in tolko]
        metr['kopij'] = len(cop)
        zhivye = proc([d for _n, d in cop]) if cop else {}
        okna = {}
        for n, _d in cop:
            okna[okno_imeni(n)] = okna.get(okno_imeni(n), 0) + 1
        arhiv_bajt = 0
        metr['okon_na_predele'] = sorted(o for o, c in okna.items() if o and c >= pr['max_na_okno'])

        def ost(pr_):
            metr['ostavleno'][pr_] = metr['ostavleno'].get(pr_, 0) + 1
        snyato_n = 0
        for n, d in sorted(cop, key=lambda x: os.stat(x[1]).st_mtime):
            okno, z = razobrat_imya(n)
            fakty = {'git': True, 'processy': zhivye.get(d, [])}
            inf = zadachi.get(z) if z else None
            # дешёвые проверки сперва: git status и обход дерева только у кандидатов
            pred, pch = reshenie(n, dict(fakty, vozrast_min=1e9, sha_v_main=True, head_v_main=True, gryaznaya=False), zadachi, pr, poezd)
            if pred == 'propusk':
                ost(pch)
                continue
            try:
                head = git(d, 'rev-parse', 'HEAD').stdout.strip()
                fakty['sha_v_main'] = predok_v(d, inf['sha'], base)
                fakty['head_v_main'] = predok_v(d, head, base)
                fakty['vozrast_min'] = vozrast_min(d, pr, teper)
                sost = sostoyanie_kopii(d)
            except RuntimeError as e:
                ost('oshibka-git')
                out.write('uborka-v3: %s — %s\n' % (n, e))
                continue
            fakty['gryaznaya'] = bool(sost['otsl'] or sost['neotsl'] or sost['cennoe'])
            man = zagruzit_manifest(n, papka) if fakty['gryaznaya'] else None
            if man:
                fakty['arhiv'] = {'proveren': bool(man.get('proveren')), 'podtverzhden': bool(man.get('podtverzhden')),
                                  'sostoyanie_sovpadaet': man.get('otpechatok') == otpechatok(d, sost)}
            pred, pch = reshenie(n, fakty, zadachi, pr, poezd)
            out.write('%s %s → %s (%s)\n' % ('•', n, pred, pch))
            if pred == 'propusk':
                ost(pch)
                continue
            if not primenit:
                ost('suho-' + pred)
                continue
            if pred == 'arhiv':
                try:
                    ocen = ocenka_arhiva_bajt(d, sost)
                except (RuntimeError, OSError) as e:
                    ost('arhiv-ne-udalsya')
                    out.write('uborka-v3: %s — размер архива не посчитан: %s\n' % (n, e))
                    continue
                if arhiv_bajt + ocen > pr['arhiv_max_gb_za_tsikl'] * 1e9:
                    ost('arhiv-limit-tsikla')
                    out.write('uborka-v3: %s — архив %.2f ГБ не влезает в лимит прохода %.1f ГБ (уже в этом проходе %.2f ГБ) — копия остаётся\n' % (n, ocen / 1e9, pr['arhiv_max_gb_za_tsikl'], arhiv_bajt / 1e9))
                    continue
                if svobodno(blizhajshij(arhiv_papka)) * 1e9 - arhiv_bajt - ocen < pr['arhiv_zapas_gb'] * 1e9:
                    ost('arhiv-net-mesta')
                    out.write('uborka-v3: %s — на диске архива не хватит места (нужно %.2f ГБ и запас %.1f ГБ) — копия остаётся\n' % (n, ocen / 1e9, pr['arhiv_zapas_gb']))
                    continue
                try:
                    man = sdelat_arhiv(d, n, arhiv_papka, korn, sost, teper)
                except (RuntimeError, OSError) as e:
                    ost('arhiv-ne-udalsya')
                    out.write('uborka-v3: %s — архив не удался: %s\n' % (n, e))
                    continue
                arhiv_bajt += ocen
                zapisat_manifest(man, papka)
                dobavit_strokoj(os.path.join(papka, 'outbox.jsonl'), {'okno': okno, 'kopiya': n, 'tekst': stroka_ispolnitelyu(okno, man)})
                metr['arhiv'].append(n)
                ost('zhdet-podtverzhdeniya')
                continue
            if snyato_n >= pr['max_snyatij_za_tsikl']:
                ost('limit-tsikla')
                continue
            gb = razmer_gb(d)
            try:
                if pred == 'snyat-posle-arhiva':
                    git(d, 'checkout', '--', '.')
                    git(d, 'clean', '-fdq')
                git(repo, 'worktree', 'remove', d)
            except RuntimeError as e:
                ost('ne-snyata')
                out.write('uborka-v3: %s — не снята: %s\n' % (n, e))
                continue
            snyato_n += 1
            metr['snyato'].append(n)
            metr['osvobozhdeno_gb'] = round(metr['osvobozhdeno_gb'] + gb, 6)
        pisat_sost(papka, s)
    finally:
        lok.__exit__()
    metr['svobodno_posle_gb'] = round(svobodno(korn), 2)
    dobavit_strokoj(os.path.join(papka, 'metriki.jsonl'), metr)
    out.write('uborka-v3 %s: свободно %.1f ГБ (запрет новых: %s), копий %d, снято %d, архивов %d, освобождено %.2f ГБ, создано %d, оставлено %s; следующий проход через %d с\n' % (
        'ПРИМЕНЕНО' if primenit else 'сухо', sv0, 'да' if metr['zapret'] else 'нет', metr['kopij'], len(metr['snyato']), len(metr['arhiv']), metr['osvobozhdeno_gb'],
        metr['sozdano'], json.dumps(metr['ostavleno'], ensure_ascii=False, sort_keys=True), metr['interval_s']))
    return metr


def podtverdit(imya, papka=None):
    papka = papka or sostoyanie_put()
    man = zagruzit_manifest(imya, papka)
    if not man:
        return 1, 'для %s нет архива — подтверждать нечего' % imya
    if not man.get('proveren'):
        return 1, 'архив %s не прошёл проверку' % imya
    if not os.path.isfile(man['arhiv']) or sha256_fajla(man['arhiv']) != man['sha256_arhiva']:
        return 1, 'архив %s пропал или изменился — подтверждение не записано' % man['arhiv']
    man['podtverzhden'] = True
    zapisat_manifest(man, papka)
    return 0, 'подтверждено: %s (архив %s)' % (imya, man['arhiv'])


def zagruzit_ochered(put=None):
    """JSON `ochered-rabochih spisok --json`: из файла, иначе по ssh (тот же доступ, что у остальных скриптов окон)."""
    if put:
        with open(put, encoding='utf-8') as f:
            return json.load(f)
    r = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', 'common@192.168.0.195', '/home/common/.local/bin/ochered-rabochih', 'spisok', '--json'],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError('очередь недоступна: ' + (r.stderr or '').strip()[:200])
    return json.loads(r.stdout)


def status(korn, papka=None, svobodno=svobodno_gb, pr=PRAVILA):
    papka = papka or sostoyanie_put()
    s = chitat_sost(papka)
    sv = svobodno(korn)
    okna = {}
    for n, _d in kopii(korn):
        okna[okno_imeni(n) or '?'] = okna.get(okno_imeni(n) or '?', 0) + 1
    zhd = []
    try:
        for f in sorted(os.listdir(os.path.join(papka, 'arhivy'))):
            m = zagruzit_manifest(f[:-5], papka)
            if m and not m.get('podtverzhden'):
                zhd.append(m['imya'])
    except OSError:
        pass
    return {'svobodno_gb': round(sv, 2), 'zapret': zapret_novyh(sv, s.get('zapret'), pr), 'interval_s': interval_s(sv, pr), 'kopij_po_oknam': okna,
            'na_predele': sorted(o for o, c in okna.items() if c >= pr['max_na_okno']), 'zhdut_podtverzhdeniya': zhd}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--korn', default=os.environ.get('UBORKA_V3_KORN') or os.path.expanduser('~/remlab-wt'))
    ap.add_argument('--repo', default=os.environ.get('UBORKA_V3_REPO') or '/home/pakar/igor/remlab')
    ap.add_argument('--papka', default=None, help='папка состояния (замок, метрики, манифесты архивов)')
    sp = ap.add_subparsers(dest='cmd', required=True)
    a = sp.add_parser('tsikl')
    a.add_argument('--primenit', action='store_true')
    a.add_argument('--ochered', default=None, help='файл json из `ochered-rabochih spisok --json` (без него — по ssh)')
    a.add_argument('--arhiv', default='/mnt/hdd/remlab-wt-arhiv')
    a.add_argument('--base', default='origin/main')
    a.add_argument('--tolko', nargs='*', default=None)
    a.add_argument('--poezd', nargs='*', default=list(POEZD_OKNA))
    b = sp.add_parser('sozdat')
    b.add_argument('okno')
    b.add_argument('zadacha')
    b.add_argument('--baza', default='origin/main')
    c = sp.add_parser('podtverdit')
    c.add_argument('kopiya')
    sp.add_parser('status')
    ns = ap.parse_args(argv)
    papka = ns.papka or sostoyanie_put()
    if ns.cmd == 'tsikl':
        try:
            och = zagruzit_ochered(ns.ochered)
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as e:
            print('uborka-v3: очередь недоступна — ничего не снимаю (%s)' % e)
            return 2
        tsikl(ns.korn, ns.repo, och, ns.arhiv, papka, ns.primenit, ns.base, tolko=ns.tolko, poezd=tuple(ns.poezd))
        return 0
    if ns.cmd == 'sozdat':
        try:
            rc, msg = sozdat(ns.okno, ns.zadacha, ns.korn, ns.repo, ns.baza, papka)
        except TimeoutError:
            print('замок занят дольше 60 с (идёт другой проход или создание) — копия не создана, повторите')
            return 6
        print(msg)
        return rc
    if ns.cmd == 'podtverdit':
        rc, msg = podtverdit(ns.kopiya, papka)
        print(msg)
        return rc
    print(json.dumps(status(ns.korn, papka), ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
