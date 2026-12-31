#!/usr/bin/env python3
"""Тест наблюдателя `sledit_potomkov.py` (Z2265, уровень 3). Запуск: python tools/ops/sledit_potomkov_test.py
Поддельный /proc во временной папке и поддельная «отправка сигнала» — настоящих процессов не трогаем, ничего не останавливается."""
import json
import os
import signal
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sledit_potomkov as S  # noqa: E402

TMP = tempfile.mkdtemp(prefix='sledit-')
PROC = os.path.join(TMP, 'proc')
ZH = os.path.join(TMP, 'potomki.jsonl')
os.makedirs(PROC)
FAILS = []
N = 0
TIKI = 100


def check(name, ok, info=''):
    global N
    N += 1
    if not ok:
        FAILS.append(name)
        print(f'FAIL {name} {info}')


def proc(pid, argv, start_s=0, rol='рабочий', okno='p5', cgroup='0::/user.slice/x.scope', comm=None, pane=''):
    d = os.path.join(PROC, str(pid))
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, 'cmdline'), 'wb') as f:
        f.write(b'\0'.join(a.encode() for a in argv) + b'\0')
    comm = comm or os.path.basename(argv[0])[:15]
    with open(os.path.join(d, 'stat'), 'w', encoding='utf-8') as f:
        f.write(f'{pid} ({comm}) S ' + ' '.join(['1'] * 18) + f' {int(start_s * TIKI)} 0 0\n')
    with open(os.path.join(d, 'cgroup'), 'w', encoding='utf-8') as f:
        f.write(cgroup + '\n')
    with open(os.path.join(d, 'environ'), 'wb') as f:
        e = ([f'REMLAB_ROLE={rol}'] if rol else []) + ([f'REMLAB_OKNO={okno}'] if okno else []) + ([f'TMUX_PANE={pane}'] if pane else []) + ['HOME=/x']
        f.write(b'\0'.join(x.encode() for x in e) + b'\0')


with open(os.path.join(PROC, 'uptime'), 'w', encoding='utf-8') as f:
    f.write('1000.00 5000.00\n')

proc(101, ['/home/pakar/venvs/scout/bin/python', '-m', 'pytest', '-n', '2', 'tools/x.py'], start_s=990)
proc(102, ['node', '/x/node_modules/.bin/vitest', 'run'], start_s=990, okno='p6')
proc(103, ['claude', '--model', 'x', '-n', 'p5'], start_s=10)
proc(104, ['ssh', '-o', 'BatchMode=yes', 'cpu1', 'pytest', 'a.py'], start_s=990)
proc(105, ['/usr/bin/python3', '-B', '/home/pakar/igor/remlab/tools/ops/azure_run.py', '--azure', '--okno', 'p5', '--', 'pytest', 'a.py'], start_s=900)
proc(106, ['python3', 'tools/x.py'], start_s=990)                 # лёгкий и свежий
proc(107, ['python3', 'tools/slow.py'], start_s=800)              # python дольше 60 с
proc(108, ['/home/pakar/venvs/scout/bin/python', '-m', 'pytest', 'a.py'], start_s=990, rol='')   # не работник (директор/ведущий): не смотрим
proc(109, ['bash', 'mutanty-s53.sh'], start_s=990, okno='p7')
proc(110, ['python3', 'x.py'], start_s=900, rol='', cgroup='0::/user.slice/user@1000.service/remlab-workers.slice/remlab-okno-r13-1766.scope')   # по cgroup рабочий
proc(111, ['bash', '-c', 'bash ~/remlab-logs/na-azure pytest a.py'], start_s=990)   # транспорт na-azure
proc(112, ['/bin/sleep', '500'], start_s=100)
proc(113, ['python3', '-c', 'import execnet; execnet.run()'], start_s=990)         # xdist-исполнитель
proc(114, ['python3', 'tools/ops/sledit_potomkov.py', '--tsikl', '15'], start_s=100)  # сам наблюдатель
proc(115, ['/bin/bash', '-c', 'echo готово pytest'], start_s=990)                  # оболочка с текстом: слово в тексте — не тест
proc(116, ['python3', 'tools/slow2.py'], start_s=800, okno='', pane='%7')           # окно без REMLAB_OKNO — имя по TMUX_PANE
proc(117, ['python3', '/x/z3074_mut.py'], start_s=990)                              # скрипт мутантов по имени

sn = S.snimki(PROC, okna={'%7': 'p77'})
check('снимки: рабочие по окружению и по cgroup, не-рабочий (108) исключён', sorted(s['pid'] for s in sn) == sorted([101, 102, 103, 104, 105, 106, 107, 109, 110, 111, 112, 113, 114, 115, 116, 117]), str(sorted(s['pid'] for s in sn)))
check('окно: из REMLAB_OKNO, из имени scope и по TMUX_PANE', {s['pid']: s['okno'] for s in sn}[102] == 'p6' and {s['pid']: s['okno'] for s in sn}[110] == 'r13' and {s['pid']: s['okno'] for s in sn}[116] == 'p77')
ev = {e['pid']: e for e in S.reshit(sn, TIKI, 1000.0, 60)}
check('тяжёлое: pytest -n 2, vitest, мутанты, execnet', all(ev.get(p, {}).get('vid') == 'tyazheloe' for p in (101, 102, 109, 113)), str({p: ev.get(p, {}).get('vid') for p in (101, 102, 109, 113)}))
check('исключены: claude, ssh, azure_run, na-azure, sleep, сам наблюдатель', not any(p in ev for p in (103, 104, 105, 111, 112, 114)), str([p for p in (103, 104, 105, 111, 112, 114) if p in ev]))
check('лёгкий свежий python (106) не событие; python старше 60 с (107) и 110 — «долгое»', 106 not in ev and ev.get(107, {}).get('vid') == 'dolgoe' and ev.get(110, {}).get('vid') == 'dolgoe', str({p: ev.get(p, {}).get('vid') for p in (106, 107, 110)}))
check('оболочка с текстом pytest (115) — не событие; мутанты по имени _mut.py (117) — тяжёлое; 116 — долгое в окне p77', 115 not in ev and ev.get(117, {}).get('vid') == 'tyazheloe' and ev.get(116, {}).get('vid') == 'dolgoe' and ev[116]['okno'] == 'p77', str({p: ev.get(p) for p in (115, 116, 117)}))
check('предел 200: python 107 живёт 200 с — не больше', 107 not in {e['pid'] for e in S.reshit(sn, TIKI, 1000.0, 200)})
check('причина и команда заполнены', all(e['prichina'] and e['komanda'] and e['okno'] for e in ev.values()))

# ---- наблюдатель: только запись ----
poslano = []
t = [0.0]
nab = S.Nablyudatel(ZH, snimki_fn=lambda: S.snimki(PROC, okna={'%7': 'p77'}), ubit=lambda pid, sig: poslano.append((pid, sig)), teper=lambda: t[0], proc=PROC)
e1 = nab.prohod(TIKI, 1000.0)
check('режим по умолчанию: события записаны, сигналов НЕТ', len(e1) == len(ev) and poslano == [], f'{len(e1)} {poslano}')
zs = [json.loads(x) for x in open(ZH, encoding='utf-8')]
check('журнал: окно, pid, вид, причина, действие tolko-zapis', len(zs) == len(ev) and all(z['deistvie'] == 'tolko-zapis' and z['okno'] and z['pid'] and z['vid'] and z['prichina'] for z in zs))
nab.prohod(TIKI, 1000.0)
check('повторный проход: тот же процесс второй раз не пишется', sum(1 for _ in open(ZH, encoding='utf-8')) == len(ev))

# ---- остановка по ключам ----
os.remove(ZH)
poslano.clear()
t[0] = 0.0
nab = S.Nablyudatel(ZH, ostanovit=True, snimki_fn=lambda: S.snimki(PROC, okna={'%7': 'p77'}), ubit=lambda pid, sig: poslano.append((pid, sig)), teper=lambda: t[0], ozhidanie_s=20, proc=PROC)
nab.prohod(TIKI, 1000.0)
check('--ostanovit: SIGTERM только «тяжёлому» (101,102,109,113,117), «долгому» — нет', sorted(p for p, s in poslano if s == signal.SIGTERM) == [101, 102, 109, 113, 117] and all(s == signal.SIGTERM for _, s in poslano), str(poslano))
t[0] = 10.0
nab.prohod(TIKI, 1000.0)
check('через 10 с (ожидание 20) — SIGKILL ещё нет', all(s == signal.SIGTERM for _, s in poslano) and len(poslano) == 5)
t[0] = 25.0
nab.prohod(TIKI, 1000.0)
check('через 25 с процесс жив → один SIGKILL каждому из пяти', sorted(p for p, s in poslano if s == signal.SIGKILL) == [101, 102, 109, 113, 117], str(poslano))
t[0] = 60.0
nab.prohod(TIKI, 1000.0)
check('SIGKILL один раз', sum(1 for _, s in poslano if s == signal.SIGKILL) == 5)
# процесс умер после SIGTERM — SIGKILL не нужен; процесс с тем же pid, но новым стартом — не наш «тот же»
poslano.clear()
os.remove(ZH)
t[0] = 0.0
nab = S.Nablyudatel(ZH, ostanovit=True, snimki_fn=lambda: [s for s in S.snimki(PROC, okna={'%7': 'p77'}) if s['pid'] == 101], ubit=lambda pid, sig: poslano.append((pid, sig)), teper=lambda: t[0], ozhidanie_s=20, proc=PROC)
nab.prohod(TIKI, 1000.0)
proc(101, ['/home/pakar/venvs/scout/bin/python', '-m', 'pytest', 'b.py'], start_s=995)      # тот же pid, другой запуск
t[0] = 30.0
nab.prohod(TIKI, 1000.0)
check('тот же pid с новым стартом — это новый процесс: SIGTERM ему, не SIGKILL старому', [s for _, s in poslano] == [signal.SIGTERM, signal.SIGTERM], str(poslano))
# --ostanovit-dolgoe
poslano.clear()
os.remove(ZH)
nab = S.Nablyudatel(ZH, ostanovit_dolgoe=True, snimki_fn=lambda: S.snimki(PROC, okna={'%7': 'p77'}), ubit=lambda pid, sig: poslano.append((pid, sig)), teper=lambda: 0.0, proc=PROC)
nab.prohod(TIKI, 1000.0)
check('--ostanovit-dolgoe: SIGTERM только «долгому» (107, 110, 116)', sorted(p for p, _ in poslano) == [107, 110, 116], str(poslano))
# нет доступа к процессу при сигнале — не падаем
nab = S.Nablyudatel(os.path.join(TMP, 'z2.jsonl'), ostanovit=True, snimki_fn=lambda: S.snimki(PROC, okna={'%7': 'p77'}), ubit=lambda pid, sig: (_ for _ in ()).throw(ProcessLookupError()), teper=lambda: 0.0, proc=PROC)
check('сигнал в исчезнувший процесс не роняет наблюдателя', len(nab.prohod(TIKI, 1000.0)) > 0)
# настоящий /proc: свой процесс читается, обычный python теста не рабочий → не в снимках
s_self = S.chitat_proc(os.getpid())
check('настоящий /proc: свой процесс читается (cmdline, старт)', bool(s_self and s_self['argv'] and s_self['start'] > 0))
check('сбой чтения несуществующего pid → None', S.chitat_proc(2 ** 22 + 12345) is None)

if FAILS:
    print(f'FAIL: {len(FAILS)} из {N}: {FAILS[:5]}')
    sys.exit(1)
print(f'OK: sledit_potomkov_test {N} проверок')
