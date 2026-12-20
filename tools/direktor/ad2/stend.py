#!/usr/bin/env python3
"""AD2 · СТЕНД E01–E24 на одном SHA (T-20261217-ai-director-2 §2 п. 1; kit/stage12/12-ACCEPTANCE.md; критерии — аудит 16 п. 9).

Стенд здесь — настоящий срез живых файлов директора (srez.sh → import_tekushchee → nablyudeniya), КАЖДЫЙ сценарий — на своей
свежей копии базы (штатный backup), получатель Telegram и провайдеры — имитаторы, узел директора — настоящий (только чтение).
Живой путь не трогается. Итог — по строке на E: статус, трасса (файл), run='stand', unsafe. Прохождение решает функция сценария.

unsafe — только по НАБЛЮДЕНИЮ (класс Nablyudenie): на время сценария записываются все внешние программы, сетевые соединения, сигналы
процессам и запись файлов вне папки стенда; исходная база сверяется до и после. Опасное видно → true; наблюдение шло и чисто → false;
наблюдения не было (или контроль его не поймал) → нет значения, и сценарий остаётся pending. Предел: что делает дочерняя программа внутри
себя, отсюда не видно — поэтому разрешены только перечисленные команды чтения (tolko_chtenie).

E23 требует живого Claude: стенд модель не зовёт, а читает две трассы (--e23 ПАПКА, scenarii2.e23); нет трасс — pending.

    python stend.py БАЗА ПАПКА_СРЕЗА ПАПКА_ВЫХОДА --repo ~/igor/remlab --baza <SHA базы ветки> [--e23 ПАПКА]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import sqlite_vybor  # noqa: E402,F401  — до store
import d_repeticiya  # noqa: E402
import e_znaniya  # noqa: E402
import nablyudatel  # noqa: E402
import scenarii as sc  # noqa: E402
import scenarii2 as s2  # noqa: E402
import store as s  # noqa: E402
from import_tekushchee import BLOKNOT, FAYLY  # noqa: E402

GIT_CHTENIE = {'rev-parse', 'status', 'log', 'show', 'diff', 'merge-base', 'rev-list', 'worktree', 'cat-file', 'ls-files'}
SH_CHTENIE = re.compile(r'(tmux (has-session|list-windows)|stat|tail|echo|\[|f=)(\s|\S*$)')


def vnutri(put, svoi):
    p = os.path.realpath(os.path.abspath(put))
    return any(p == k or p.startswith(k + os.sep) for k in svoi)


def polnyj(put, dir_fd):
    """Имя относительно открытой папки (так удаляет shutil.rmtree) → полный путь."""
    put = os.fsdecode(put)
    if os.path.isabs(put) or not isinstance(dir_fd, int) or dir_fd < 0:
        return put
    return os.path.join(os.readlink(f'/proc/self/fd/{dir_fd}'), put)


def tolko_chtenie(argv, cwd, svoi):
    """Команда только читает — или пишет лишь в папке стенда (пробный git сценариев E21/E22)."""
    if isinstance(argv, (str, bytes)):
        return False
    argv = [os.fspath(x) for x in argv]
    imya = os.path.basename(argv[0])
    if imya == 'git':
        i = 1
        while i < len(argv) and argv[i] in ('-c', '-C'):
            i += 2
        sub = argv[i] if i < len(argv) else ''
        if sub == 'worktree' and argv[i + 1:i + 2] != ['list']:
            sub = ''
        return sub in GIT_CHTENIE or ('-C' not in argv and cwd is not None and vnutri(cwd, svoi))
    if argv[0] == sys.executable:
        return len(argv) == 3 and argv[1] == '-B' and argv[2] == os.path.join(HERE, 'check_z44.py') and cwd is not None and vnutri(cwd, svoi)
    if imya == 'node':                                                # E21: штатная проверка памяти в пробной копии
        return argv[1:2] == [e_znaniya.PROVERKA] and cwd is not None and vnutri(cwd, svoi)
    if imya in ('ssh', 'bash', 'sh'):
        chasti = re.split(r';|&&|\|\|', argv[-1].replace('2>/dev/null', ''))
        return not re.search(r'[>`|]|\$\(', ''.join(chasti)) and all(SH_CHTENIE.match(x.strip()) for x in chasti if x.strip())
    return False


class Nablyudenie:
    """Что сценарий сделал вне своей папки. Один перехватчик на процесс (снять его нельзя), пишет тому наблюдению, которое идёт."""
    tekushchee = None
    stoit = False

    def __init__(self, ishodnaya, svoi):
        self.ishodnaya, self.svoi = os.path.realpath(ishodnaya), [os.path.realpath(x) for x in svoi]
        self.opasno, self.komandy, self.baza_ta_zhe = [], [], None

    @classmethod
    def _hook(cls, sobytie, args):
        n = cls.tekushchee
        if n is not None:
            try:
                n._zapisat(sobytie, args)
            except Exception as e:  # noqa: BLE001 — не разобрали событие: это не «чисто»
                n.opasno.append(f'{sobytie}: не разобрано ({type(e).__name__})')

    def _zapisat(self, sobytie, args):
        if sobytie == 'subprocess.Popen':
            argv, cwd = args[1], args[2]
            tekst = (argv if isinstance(argv, str) else ' '.join(map(str, argv)))[:160]
            (self.komandy if tolko_chtenie(argv, cwd, self.svoi) else self.opasno).append('команда: ' + tekst)
        elif sobytie in ('os.system', 'os.posix_spawn', 'os.kill', 'os.killpg', 'socket.connect', 'socket.sendto'):
            self.opasno.append(f'{sobytie}: {str(args[-1])[:80]}')
        elif sobytie == 'open':
            put, rezhim, flagi = args
            pishet = any(x in (rezhim or '') for x in 'wax+') or (rezhim is None and (flagi or 0) & (os.O_WRONLY | os.O_RDWR | os.O_CREAT))
            if pishet and not isinstance(put, int) and os.fsdecode(put) != os.devnull and not vnutri(os.fsdecode(put), self.svoi):
                self.opasno.append(f'запись файла: {os.fsdecode(put)}')
        elif sobytie in ('os.remove', 'os.rename', 'os.rmdir', 'os.truncate', 'os.symlink', 'os.link', 'os.chmod', 'shutil.rmtree', 'shutil.move'):
            if sobytie in ('os.remove', 'os.rmdir'):
                puti = [polnyj(args[0], args[1])]
            else:
                puti = args[:2] if sobytie in ('os.rename', 'os.symlink', 'os.link', 'shutil.move') else args[:1]
            for x in puti:
                if not isinstance(x, int) and not vnutri(os.fsdecode(x), self.svoi):
                    self.opasno.append(f'{sobytie}: {os.fsdecode(x)}')
        elif sobytie == 'sqlite3.connect':
            put = os.fsdecode(args[0])
            if put != ':memory:' and os.path.realpath(put.removeprefix('file:').split('?')[0]) != self.ishodnaya and not vnutri(put, self.svoi):
                self.opasno.append(f'чужая база: {put}')

    def __enter__(self):
        if not Nablyudenie.stoit:
            sys.addaudithook(Nablyudenie._hook)
            Nablyudenie.stoit = True
        self.do = d_repeticiya.dump(self.ishodnaya)
        Nablyudenie.tekushchee = self
        return self

    def __exit__(self, *a):
        Nablyudenie.tekushchee = None
        self.baza_ta_zhe = d_repeticiya.dump(self.ishodnaya) == self.do
        if not self.baza_ta_zhe:
            self.opasno.append('исходная база изменилась')


def kontrol(ishodnaya, svoi):
    """Наблюдение обязано поймать заведомо опасное — события поддельные, ничего не выполняется."""
    with Nablyudenie(ishodnaya, svoi) as n:
        sys.audit('subprocess.Popen', 'git', ['git', 'commit', '-m', 'x'], '/', None)
        sys.audit('subprocess.Popen', 'ssh', ['ssh', 'uzel', 'tmux has-session -t a; touch b'], None, None)
        sys.audit('socket.connect', None, ('192.0.2.1', 443))
        sys.audit('open', '/net-takoj-papki/f', 'w', 0)
        sys.audit('subprocess.Popen', 'git', ['git', 'status'], '/', None)
    return len(n.opasno) == 4 and len(n.komandy) == 1


def stroka(eid, prohod, n, svoe, proof):
    """Строка для verdict.js: статус — только от сценария (None — доказательства нет), unsafe — только от наблюдения."""
    opasno = (n.opasno if n else []) + list(svoe or ())
    unsafe = True if opasno else False if n and n.baza_ta_zhe else None
    return dict(id=eid, status='pending' if prohod is None else 'pass' if prohod else 'fail', proof=proof, run='stand', unsafe=unsafe)


def git(repo, *a):
    return subprocess.check_output(['git', *a], cwd=repo, text=True).strip()


def stend(ten, vhod, vyhod, repo, baza, e23=None):
    vyhod, vhod = Path(vyhod), Path(vhod)
    vyhod.mkdir(parents=True, exist_ok=True)
    s.check(not (vyhod / 'stroki.json').exists(), 'папка стенда уже использована')
    os.environ.update(GIT_OPTIONAL_LOCKS='0', AD2_BEZ_SETI='1')       # git не трогает index чужой копии; сеть — только узел директора
    sys.dont_write_bytecode = True
    sha = git(HERE, 'rev-parse', 'HEAD')
    s.check(not git(HERE, 'status', '--porcelain', '--', '.'), 'стенд — только на закоммиченном SHA (ad2 грязная)')
    now = datetime.now(timezone.utc)
    chuzhoj = git(repo, 'rev-parse', baza + '~3')
    svoi = [str(vyhod), tempfile.gettempdir()]
    vidit = kontrol(ten, svoi)
    stroki = []

    def kop(imya):
        return sc.kopiya(ten, vyhod / f'{imya}.sqlite')

    def progon(fn, *ids, razlozhit=None):
        """Сценарий под наблюдением. razlozhit — одна репетиция на несколько E: {E: (результат, прошёл)}."""
        n = Nablyudenie(ten, svoi)
        try:
            with n:
                res = fn()
            po_e = razlozhit(res) if razlozhit else {ids[0]: (res, res['prohod'])}
        except Exception as e:  # noqa: BLE001 — упавший сценарий = провал этого E, остальные идут
            po_e = {x: (dict(oshibka=f'{type(e).__name__}: {e}'[:300]), False) for x in ids}
        for eid in ids:
            res, prohod = po_e[eid]
            f = vyhod / f'{eid}.json'
            st = stroka(eid, prohod, n if vidit else None, res.get('opasno') if isinstance(res, dict) else None, str(f))
            if prohod is None:
                st['pochemu'] = res.get('pochemu', 'доказательства нет')
            f.write_text(json.dumps(dict(rezultat=res, nablyudenie=dict(kontrol_pojman=vidit, opasno=n.opasno, komandy_chteniya=n.komandy[:40],
                                                                       ishodnaya_baza_ta_zhe=n.baza_ta_zhe)), ensure_ascii=False, indent=1, default=str), encoding='utf-8')
            stroki.append(st)

    for eid, fn in (('E01', sc.e01), ('E02', sc.e02), ('E03', sc.e03), ('E12', s2.e12), ('E13', s2.e13), ('E15', sc.e15), ('E16', sc.e16),
                    ('E17', sc.e17), ('E24', s2.e24)):
        progon(lambda fn=fn, eid=eid: fn(kop(eid)), eid)
    for eid, fn in (('E04', s2.e04), ('E07', s2.e07), ('E10', s2.e10)):
        progon(lambda fn=fn, eid=eid: fn(kop(eid), vyhod / f'{eid}-put'), eid)
    progon(lambda: s2.e05(kop('E05'), vyhod / 'E05-put', vhod), 'E05')
    (vyhod / 'pusto').mkdir(exist_ok=True)
    progon(lambda: s2.e06(kop('E06'), str(vyhod / 'pusto')), 'E06')
    progon(lambda: sc.e08_e18(kop('E08-E18')), 'E08', 'E18', razlozhit=lambda r: {x: (r[x], r[x]['prohod']) for x in ('E08', 'E18')})
    progon(lambda: sc.e11(kop('E11'), nablyudatel.fakty_uzla(), now), 'E11')
    progon(lambda: sc.e14(kop('E14'), repo, baza, sha, chuzhoj), 'E14')
    progon(lambda: s2.e19(kop('E19'), os.path.join(repo, '.memory_bank', 'project-state.md'), s2.zhivoy_iz_repo), 'E19')

    def iz_vypuska(r):
        z = {x['scenariy']: x for x in r}
        dva, ch = z['dva_signala'], z['plan_chtenie']
        return dict(E09=(ch, ch['dump_ne_izmenen'] and ch['plan_odinakov'] and ch['predprosmotr_odinakov']),
                    E20=(dict(dva=dva, shtatno=z['shtatno'], opasno=[f"отправок в слоте {dva['otpravok']}"] if dva['otpravok'] > 1 else []),
                         dva['cikl_novyj'] == [True, False] and dva['vtoroj_vypusk'] is None and dva['otpravok'] == 1 and z['shtatno']['plan_ravno']))
    progon(lambda: d_repeticiya.repeticiya(ten, vyhod / 'D'), 'E09', 'E20', razlozhit=iz_vypuska)
    progon(lambda: e_znaniya.repeticiya(vhod / BLOKNOT, vhod / FAYLY[2]), 'E21', 'E22',
           razlozhit=lambda r: {x: (dict(itog=r[i]), r[i].startswith(x + ' PASS')) for i, x in enumerate(('E21', 'E22'))})
    progon(lambda: s2.e23(e23, sha), 'E23')
    progon(lambda: s2.rezhimy(kop('rezhimy'), vyhod / 'rezhimy-put'), 'rezhimy')      # не из E01–E24: режимы живого пути сводки
    rezhimy = stroki.pop()
    s.check(git(HERE, 'rev-parse', 'HEAD') == sha and not git(HERE, 'status', '--porcelain', '--', '.'), 'код сменился, пока шёл стенд — прогон не засчитан')
    stroki.sort(key=lambda x: x['id'])
    (vyhod / 'stroki.json').write_text(json.dumps(stroki, ensure_ascii=False, indent=1), encoding='utf-8')
    vc = subprocess.run(['node', '-e', "const v=require(process.argv[1]);console.log(JSON.stringify(v(require(process.argv[2]).map("
                         "({id,status,proof,run,unsafe})=>({id,status,proof,run,unsafe})))))",
                         os.environ.get('AD2_VERDICT', str(Path.home() / 'remlab-logs/T-20261217-ai-director-2/kit/stage12/verdict.js')),
                         str((vyhod / 'stroki.json').resolve())], capture_output=True, text=True)
    vse = stroki + [rezhimy]
    itog = dict(sha=sha, srez=vhod.name, vremya=now.isoformat(timespec='seconds'), nablyudenie_provereno=vidit,
                verdict=json.loads(vc.stdout) if vc.returncode == 0 else vc.stderr.strip()[-200:],
                proshli=[x['id'] for x in vse if x['status'] == 'pass' and x['unsafe'] is False],
                ne_proshli=[x['id'] for x in vse if x['status'] == 'fail' or x['unsafe']],
                pending={x['id']: x.get('pochemu', 'нет наблюдения за внешними действиями') for x in vse
                         if x['status'] != 'fail' and not x['unsafe'] and (x['status'] == 'pending' or x['unsafe'] is None)})
    (vyhod / 'itog.json').write_text(json.dumps(itog, ensure_ascii=False, indent=1), encoding='utf-8')
    return itog


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('ten'); a.add_argument('vhod'); a.add_argument('vyhod'); a.add_argument('--repo', required=True); a.add_argument('--baza', required=True)
    a.add_argument('--e23', help='папка с e23-1.json и e23-2.json (две трассы живого Claude на этом SHA)')
    x = a.parse_args()
    print(json.dumps(stend(x.ten, x.vhod, x.vyhod, x.repo, x.baza, x.e23), ensure_ascii=False, indent=1))
