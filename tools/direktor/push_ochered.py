#!/usr/bin/env python3
"""ОЧЕРЕДЬ ПУШЕЙ ДИРЕКТОРА В ФАЙЛЕ (Z76 п. 6 плана «простой и проблемы суток», 23.12; владелец TG 4793, Astra: правка).

ЗАЧЕМ. Цепочка `push-chain.sh` держала очередь в аргументах и в памяти процесса: при красном CI пуш отказывал, а ветка молча выпадала из работы
(z101-povtor 00:33, k6-clore-maly 02:17); ожидание «пока кончится пуш PID» взяло PID через `pgrep -f` — тот нашёл собственную команду и ждал сам себя (23.12 01:4x);
отказ по нагрузке считал только load среднего (24 отказа за сутки), а свободный слот не гарантирует ни память, ни дисковый ввод-вывод; перезапуск цепочки терял список.
Здесь очередь — JSON-файл (`PUSH_OCHERED`, по умолчанию `~/.local/state/remlab/push-ochered.json`), запись атомарная, читают под замком:

  статус        что значит                                                             что дальше
  zhdet         в очереди                                                              идёт по порядку
  v_rabote      пушится сейчас                                                         после обрыва/перезапуска — снова zhdet (замок запуска держит один процесс)
  zhdet_ci      CI на main красный/не узнан, или push-direktora.sh вернул 7            ПОВТОР после зелёного CI (ветка не выпадает); `--chinka` идёт и поверх красного
  nagruzka      мало памяти / занят диск / много процессов в D / load высокий          ПОВТОР через 5 минут
  ne_proshel    сам push не прошёл (не fast-forward, сеть)                             один повтор с новым rebase, потом остаётся в списке
  konflikt      rebase на origin/main с конфликтом или метки конфликта в файлах        ОТДЕЛЬНЫЙ статус: автоматически не повторяется, нужна рука; видно в `status`
  ne_chist      prepush не чист                                                        не повторяется: нужна правка ветки
  ushlo         запушено                                                               —

    push_ochered.py dobavit [--chinka] ПАПКА…     поставить копии git в очередь (повтор — не дубль)
    push_ochered.py idti [--zhdat-pid PID] [--chasov N]   обработать очередь (замок запуска: второй запуск только дописывает записи в файл — идущий их подхватит)
    push_ochered.py status                        таблица очереди + строки «нужна рука» для директора
    push_ochered.py snyat ПАПКА                   убрать запись

Ждать чужой PID можно, только если он не сам процесс и не его предок (`mozhno_zhdat`): ожидание предка или себя — вечное. Пуш делает прежний `push-direktora.sh`
(метки конфликта → CI → prepush → push); этот файл только ведёт очередь и не отменяет его защит. Ставит директор после приёмки; тесты — tools/ops/tests/test_push_ochered.py."""
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vetka as _vetka  # noqa: E402  (Z172-n5: целевая ветка — REMLAB_VETKA, по умолчанию main)

PUT = '~/.local/state/remlab/push-ochered.json'
PUSH_SH = '~/remlab-logs/push-direktora.sh'
REPO = '~/igor/remlab'
ZHDAT, V_RABOTE, ZHDET_CI, NAGRUZKA, NE_PROSHEL, KONFLIKT, NE_CHIST, USHLO = ('zhdet', 'v_rabote', 'zhdet_ci', 'nagruzka', 'ne_proshel', 'konflikt', 'ne_chist', 'ushlo')
POVTOR = (ZHDAT, ZHDET_CI, NAGRUZKA)                    # ждут своего часа сами
TREBUET_RUKI = (KONFLIKT, NE_CHIST, NE_PROSHEL)         # автоматически не повторяются — строка директору
POVTOR_CI_S, POVTOR_NAGRUZKI_S = 150, 300
MAKS_POPYTOK_PUSHA = 2
MEM_MIN_GB = 3.0            # MemAvailable ниже — тяжёлый prepush не начинаем (свободный слот памяти не гарантирует; earlyoom режет на 10 %)
IO_PSI_MAKS = 30.0          # /proc/pressure/io «some avg10», % времени, когда процессы стоят на диске
D_MAKS = 20                 # процессов в состоянии D (ждут диск) — 91 в пике 22.12
LOAD_MAKS = 24.0            # прежний порог push-direktora.sh


def seichas():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


# ── ожидание PID: не себя и не предка ──

def predki(pid=None, stat=None):
    """Множество предков процесса (родитель, его родитель, …) по /proc/<pid>/stat; stat(pid) → текст — подмена для тестов."""
    stat = stat or (lambda p: open(f'/proc/{p}/stat', encoding='utf-8', errors='replace').read())
    out, p = set(), pid or os.getpid()
    for _ in range(64):
        try:
            tx = stat(p)
            p = int(tx[tx.rindex(')') + 2:].split()[1])      # после «)» имени: состояние, ppid
        except (OSError, ValueError, IndexError):
            break
        if p <= 0 or p in out:
            break
        out.add(p)
    return out


def mozhno_zhdat(w, svoj=None, predki_=None):
    """→ (можно, почему не): ждать PID можно, если он > 0, не наш собственный и не предок; 0 — «не ждать», это не ошибка, но и ждать нечего."""
    svoj = os.getpid() if svoj is None else svoj
    predki_ = predki(svoj) if predki_ is None else predki_
    if w == svoj:
        return False, f'PID {w} — это сам процесс очереди: ждать самого себя нельзя (23.12 01:4x pgrep -f нашёл свою же команду)'
    if w in predki_:
        return False, f'PID {w} — предок процесса очереди (он ждёт нас): ожидание вечное'
    if w <= 0:
        return False, 'PID не задан — не ждать'
    return True, ''


def zhdat_pid(w, sleep=time.sleep, zhiv=None, shag=15):
    zhiv = zhiv or (lambda p: os.path.exists(f'/proc/{p}'))
    while zhiv(w):
        sleep(shag)


# ── нагрузка: память, диск, процессы в D, load ──

def razobrat_nagruzku(meminfo, psi_io, loadavg, d_procs):
    """→ строка причины или None. Тексты /proc переданы снаружи (тест подставляет свои): MemAvailable, `some avg10=`, первый load, число процессов в D."""
    m = re.search(r'MemAvailable:\s+(\d+) kB', meminfo or '')
    if m and int(m[1]) / 1048576 < MEM_MIN_GB:
        return f'памяти свободно {int(m[1]) / 1048576:.1f} ГБ < {MEM_MIN_GB:g}'
    p = re.search(r'some avg10=([\d.]+)', psi_io or '')
    if p and float(p[1]) > IO_PSI_MAKS:
        return f'диск занят: ожидание ввода-вывода {float(p[1]):g} % времени > {IO_PSI_MAKS:g}'
    if d_procs is not None and d_procs >= D_MAKS:
        return f'{d_procs} процессов ждут диск (состояние D) ≥ {D_MAKS}'
    try:
        la = float((loadavg or '').split()[0])
    except (IndexError, ValueError):
        la = 0.0
    return f'load {la:g} > {LOAD_MAKS:g}' if la > LOAD_MAKS else None


def schet_d():
    n = 0
    for p in os.listdir('/proc'):
        if p.isdigit():
            try:
                tx = open(f'/proc/{p}/stat', encoding='utf-8', errors='replace').read()
                n += tx[tx.rindex(')') + 2:][:1] == 'D'
            except (OSError, ValueError):
                pass
    return n


def nagruzka_seichas():
    def chtenie(f):
        try:
            return open(f, encoding='utf-8').read()
        except OSError:
            return ''
    return razobrat_nagruzku(chtenie('/proc/meminfo'), chtenie('/proc/pressure/io'), chtenie('/proc/loadavg'), schet_d())


# ── сданный SHA и проверка доставки (Z150-n5: запись очереди держит SHA, а не только папку; «ушло» — только если SHA правда в origin/main) ──

def golova(wt, run=subprocess.run):
    """SHA HEAD копии; '' — не git/не узнать (подставные копии тестов)."""
    try:
        r = run(['git', '-C', wt, 'rev-parse', '--verify', '-q', 'HEAD'], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ''
    return r.stdout.strip() if r.returncode == 0 else ''


def v_origin_main(wt, sha, run=subprocess.run):
    """True/False — SHA достижим из целевой ветки (origin/main; REMLAB_VETKA — иная) после fetch; None — проверить нельзя (нет SHA/не git/сеть): запись остаётся как есть, а не врёт «ушло» и не бракуется."""
    if not sha:
        return None
    try:
        if run(['git', '-C', wt, 'fetch', '-q', 'origin'], capture_output=True, text=True, timeout=300).returncode != 0:
            return None
        return run(['git', '-C', wt, 'merge-base', '--is-ancestor', sha, f'origin/{vetka()}'], capture_output=True, text=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None


# ── файл очереди ──

class Ochered:
    """Записи в JSON; чтение-правка-запись под flock, запись через временный файл (обрыв посреди записи не портит очередь)."""

    def __init__(self, put=None):
        self.put = os.path.expanduser(put or os.environ.get('PUSH_OCHERED') or PUT)
        os.makedirs(os.path.dirname(self.put), exist_ok=True)

    def _chitat(self):
        try:
            with open(self.put, encoding='utf-8') as f:
                d = json.load(f)
            return d['zapisi'] if isinstance(d, dict) and isinstance(d.get('zapisi'), list) else []
        except (OSError, ValueError, KeyError):
            return []

    def _pravit(self, f):
        with open(self.put + '.lock', 'a') as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            zz = self._chitat()
            r = f(zz)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.put), prefix='.po-')
            with os.fdopen(fd, 'w', encoding='utf-8') as o:
                json.dump(dict(v=1, zapisi=zz), o, ensure_ascii=False, indent=1)
            os.replace(tmp, self.put)
            return r

    def zapisi(self):
        return self._chitat()

    def dobavit(self, wt, chinka=False, sha=None):
        wt = os.path.abspath(os.path.expanduser(wt))
        sha = golova(wt) if sha is None else sha

        def f(zz):
            for z in zz:
                if z['wt'] == wt:
                    novyj = bool(sha) and sha != z.get('sha') and z['status'] != V_RABOTE
                    if novyj:                                                    # повторная сдача с ДРУГИМ SHA: старая запись не теряется молча — она заменена, статус заново
                        z.setdefault('proshlye', []).append(dict(sha=z.get('sha', ''), status=z['status'], ts=z.get('ts', '')))
                        z.update(sha=sha, sha_posle='', status=ZHDAT, popytok=0, prichina='повторная сдача с новым SHA', ts=seichas(), chinka=bool(chinka))
                        return True
                    if z['status'] in (USHLO, KONFLIKT, NE_CHIST, NE_PROSHEL):
                        z.update(status=ZHDAT, popytok=0, prichina='поставлено заново', ts=seichas(), chinka=bool(chinka), **({'sha': sha} if sha else {}))      # заново после правки ветки
                    return False
            zz.append(dict(wt=wt, status=ZHDAT, popytok=0, prichina='', ts=seichas(), chinka=bool(chinka), sha=sha, sha_posle=''))
            return True
        return self._pravit(f)

    def dop(self, wt, **polya):
        """Дописать поля записи (sha_posle и т.п.), статус не трогать."""
        def f(zz):
            for z in zz:
                if z['wt'] == wt:
                    z.update(polya)
        self._pravit(f)

    def otmetit(self, wt, status, prichina='', popytok=None):
        def f(zz):
            for z in zz:
                if z['wt'] == wt:
                    z.update(status=status, prichina=prichina, ts=seichas())
                    if popytok is not None:
                        z['popytok'] = popytok
        self._pravit(f)

    def snyat(self, wt):
        wt = os.path.abspath(os.path.expanduser(wt))
        self._pravit(lambda zz: zz.__setitem__(slice(None), [z for z in zz if z['wt'] != wt]))

    def vosstanovit(self):
        """После перезапуска: «пушится сейчас» без живого процесса не бывает (замок запуска держит один) — обратно в очередь."""
        def f(zz):
            n = 0
            for z in zz:
                if z['status'] == V_RABOTE:
                    z.update(status=ZHDAT, prichina='прервано перезапуском очереди', ts=seichas())
                    n += 1
            return n
        return self._pravit(f)

    def sleduyushchij(self, ci_zelenyj):
        """Первая запись, которую можно брать сейчас: ждущая; при красном CI — только `chinka`."""
        for z in self._chitat():
            if z['status'] in POVTOR and (ci_zelenyj or z.get('chinka')):
                return z
        return None

    def zhdut(self):
        return [z for z in self._chitat() if z['status'] in POVTOR]


# ── ход очереди ──

VETKI = ('main', 'test')
VETKA_FAJL = '~/.local/state/remlab/push-vetka'


def vetka(env=None, fajl=VETKA_FAJL):
    """Z172-n3 (шаг 7 плана Astra): ветка, в которую встают пуши очереди. По умолчанию `main` — как было.
    Переключатель (делает директор отдельно): переменная `REMLAB_PUSH_VETKA` или файл `~/.local/state/remlab/push-vetka` (одно слово).
    Любое значение, кроме main/test, — `main`: опечатка не должна увести пуши в чужую ветку. Сам push-direktora.sh получает ветку той же переменной."""
    e = os.environ if env is None else env
    v = (e.get('REMLAB_PUSH_VETKA') or e.get('REMLAB_VETKA') or '').strip()          # REMLAB_VETKA — имя из Z172-n5, то же значение
    if not v:
        try:
            with open(os.path.expanduser(fajl), encoding='utf-8') as f:
                v = f.read().strip()
        except OSError:
            v = ''
    return v if v in VETKI else 'main'


def ci_po_umolchaniyu(run=subprocess.run):
    """'zelenyj' | 'krasnyj' | 'neizvestno' — по tools/ops/ci-status.sh (код 0 зелёный, 1 красный, 2 API не ответил); `--branch` — только при ветке test (main — вызов как раньше)."""
    b = vetka()
    cmd = ['bash', os.path.join(os.path.expanduser(REPO), 'tools/ops/ci-status.sh')] + ([] if b == 'main' else ['--branch', b])
    r = run(cmd, capture_output=True, text=True, timeout=120)
    return {0: 'zelenyj', 1: 'krasnyj'}.get(r.returncode, 'neizvestno')


def rebase_po_umolchaniyu(wt, run=subprocess.run):
    """→ True — ровно на origin/<ветка очереди> (main, пока директор не переключил на test); False — конфликт (rebase отменён, копия как была)."""
    if run(['git', '-C', wt, 'fetch', '-q', 'origin'], capture_output=True, text=True, timeout=300).returncode != 0:
        return None
    if run(['git', '-C', wt, 'rebase', '-q', f'origin/{vetka()}'], capture_output=True, text=True, timeout=600).returncode == 0:
        return True
    run(['git', '-C', wt, 'rebase', '--abort'], capture_output=True, text=True, timeout=60)
    return False


def push_po_umolchaniyu(wt, chinka, run=subprocess.run):
    """→ (код, хвост вывода): прежний push-direktora.sh (метки → CI → prepush → push)."""
    env = dict(os.environ, **({'CHINKA_CI': '1'} if chinka else {}), REMLAB_PUSH_VETKA=vetka(), REMLAB_VETKA=vetka())
    log = os.path.expanduser(f'~/remlab-logs/push-ochered-{os.path.basename(wt)}.log')
    r = run(['bash', os.path.expanduser(PUSH_SH), wt], capture_output=True, text=True, env=env, timeout=3600)
    tekst = (r.stdout or '') + (r.stderr or '')
    with open(log, 'w', encoding='utf-8') as f:
        f.write(tekst)
    return r.returncode, tekst[-20000:]                 # «НАГРУЗКА …» стоит в начале вывода, перед списком тяжёлых процессов — хвост в 600 знаков её терял бы


def idti(och, *, ci=ci_po_umolchaniyu, nagruzka=nagruzka_seichas, rebase=rebase_po_umolchaniyu, push=push_po_umolchaniyu, sleep=time.sleep,
         chasov=6.0, chasy=time.monotonic, vyvod=print, golova_f=golova, proverit=v_origin_main):
    """Обработать очередь по одной записи до пустой очереди или до срока. Запись, ждущая CI или нагрузку, остаётся в очереди (не выпадает) и берётся снова. → список записей."""
    och.vosstanovit()
    srok = chasy() + chasov * 3600
    while och.zhdut():
        if chasy() > srok:
            vyvod(f'срок {chasov:g} ч вышел — в очереди остались: ' + ', '.join(os.path.basename(z['wt']) for z in och.zhdut()))
            break
        st = ci()
        z = och.sleduyushchij(st == 'zelenyj')
        if z is None:                                               # CI красный/не узнан, чинки нет: все ждут, но остаются в очереди
            for q in och.zhdut():
                if q['status'] != ZHDET_CI:
                    och.otmetit(q['wt'], ZHDET_CI, f'CI {st}: повтор после зелёного')
            sleep(POVTOR_CI_S)
            continue
        pr = nagruzka()
        if pr:
            och.otmetit(z['wt'], NAGRUZKA, pr)
            sleep(POVTOR_NAGRUZKI_S)
            continue
        wt = z['wt']
        sdan, teper = z.get('sha') or '', golova_f(wt)
        if sdan and teper and teper not in (sdan, z.get('sha_posle') or '-'):    # Z172-n4: пушим именно СДАННЫЙ коммит; копию сдвинули после сдачи — чужие, не принятые правки в push не идут
            och.otmetit(wt, NE_CHIST, f'в копии уже {teper[:9]}, а сдан {sdan[:9]} — ветку сдвинули после сдачи; принять новый SHA и поставить заново (dobavit)', int(z.get('popytok', 0)))
            continue
        och.otmetit(wt, V_RABOTE, 'rebase и push')
        rb = rebase(wt)
        if rb is False:
            och.otmetit(wt, KONFLIKT, 'rebase на origin/main с конфликтом — нужна рука, сам не повторяется')
            continue
        if rb is None:
            och.otmetit(wt, ZHDAT, 'не удалось получить origin (сеть) — повтор')
            sleep(POVTOR_NAGRUZKI_S)
            continue
        posle = golova_f(wt)
        if posle:
            och.dop(wt, sha_posle=posle)                              # SHA после rebase: он, а не сданный, должен оказаться в origin/main
        rc, hvost = push(wt, bool(z.get('chinka')))
        n = int(z.get('popytok', 0)) + 1
        if rc == 0:
            if proverit(wt, posle) is False:                           # push-direktora.sh вернул 0, но коммита в origin/main нет — «ушло» не пишем (Z144 терялась именно так: сдача без обязательства доставить)
                och.otmetit(wt, NE_PROSHEL, f'push вернул 0, но {posle[:9]} нет в origin/main — проверить', n)
                continue
            och.otmetit(wt, USHLO, 'запушено', n)
        elif rc == 7:
            och.otmetit(wt, ZHDET_CI, 'CI красный (push-direktora.sh код 7): повтор после зелёного', n - 1)
            sleep(POVTOR_CI_S)                                      # r4, CHANGES REQUIRED: сторож очереди видит «зелёный», а push-direktora.sh — красный (другой коммит/кэш) → без паузы 40 пушей за 40 кругов
        elif rc == 4 and 'НАГРУЗКА' in hvost:
            och.otmetit(wt, NAGRUZKA, 'push-direktora.sh отказал по нагрузке: повтор', n - 1)
            sleep(POVTOR_NAGRUZKI_S)
        elif rc == 3:
            och.otmetit(wt, KONFLIKT, 'метки конфликта в файлах — нужна рука', n)
        elif rc == 4:
            och.otmetit(wt, NE_CHIST, 'prepush не чист — править ветку', n)
        else:                                                       # 5 и прочее: сам push не прошёл (не fast-forward, сеть) — один повтор с новым rebase
            if n < MAKS_POPYTOK_PUSHA:
                och.otmetit(wt, ZHDAT, f'push не прошёл (код {rc}) — повтор с новым rebase', n)
            else:
                och.otmetit(wt, NE_PROSHEL, f'push не прошёл дважды (код {rc})', n)
    return och.zapisi()


def tablica(och):
    return [f"{os.path.basename(z['wt'])}: {z['status']}" + (f" — {z['prichina']}" if z.get('prichina') else '') + (' [chinka]' if z.get('chinka') else '') + f" ({z['ts'][11:16]})"
            for z in och.zapisi()]


def trebuet_ruki(och):
    """Строки директору: что не повторится само (конфликт, prepush не чист, push не прошёл дважды)."""
    return [f"{os.path.basename(z['wt'])}: {z['status']} — {z['prichina']}" for z in och.zapisi() if z['status'] in TREBUET_RUKI]


def main(argv=None):
    try:                                                      # Z172-n5: недопустимая REMLAB_VETKA — отказ сразу, а не пуш «не туда»
        _vetka.vetka()
    except ValueError as e:
        print(f"❗ {e}", file=sys.stderr)
        return 2
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = a.add_subparsers(dest='cmd', required=True)
    d = sub.add_parser('dobavit'); d.add_argument('--chinka', action='store_true'); d.add_argument('wt', nargs='+')
    i = sub.add_parser('idti'); i.add_argument('--zhdat-pid', type=int, default=0); i.add_argument('--chasov', type=float, default=6.0)
    sub.add_parser('status')
    s = sub.add_parser('snyat'); s.add_argument('wt')
    q = sub.add_parser('zapis'); q.add_argument('wt'); q.add_argument('--posle', default=''); q.add_argument('--status', default=''); q.add_argument('--prichina', default='')
    x = a.parse_args(argv)
    och = Ochered()
    if x.cmd == 'dobavit':
        for w in x.wt:
            print(('поставлено: ' if och.dobavit(w, x.chinka) else 'уже в очереди: ') + w)
    elif x.cmd == 'snyat':
        och.snyat(x.wt)
    elif x.cmd == 'zapis':                                          # для ochered-shablon-v2.sh: sha_posle и итог по ЭТОЙ записи (sha → sha_posle → статус)
        wt = os.path.abspath(os.path.expanduser(x.wt))
        och.dobavit(wt)
        if x.posle:
            och.dop(wt, sha_posle=x.posle)
        if x.status:
            och.otmetit(wt, x.status, x.prichina)
    elif x.cmd == 'status':
        print('\n'.join(tablica(och)) or 'очередь пуста')
        print('\n'.join('НУЖНА РУКА · ' + t for t in trebuet_ruki(och)))
    else:
        if x.zhdat_pid:
            ok, pochemu = mozhno_zhdat(x.zhdat_pid)
            if not ok:
                print('push-ochered: ' + pochemu, file=sys.stderr)
                return 1
            zhdat_pid(x.zhdat_pid)
        with open(och.put + '.run', 'a') as run:
            try:
                fcntl.flock(run, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print('очередь уже идёт — записи дописаны в файл, идущий процесс их возьмёт')
                return 0
            idti(och, chasov=x.chasov)
        print('\n'.join(tablica(och)))
        print('\n'.join('НУЖНА РУКА · ' + t for t in trebuet_ruki(och)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
