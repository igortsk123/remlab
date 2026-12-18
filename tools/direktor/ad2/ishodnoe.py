#!/usr/bin/env python3
"""AD2 · ИСХОДНОЕ СОСТОЯНИЕ ДО ПЕРЕКЛЮЧЕНИЯ (kit/MIGRATION.md «До переключения» п. 1; T-20261217-ai-director-2).

Только чтение. В папку вне репозитория: срез живых файлов директора (srez.sh) и ishodnoe.json —
  • SHA: origin/main, рабочая копия pakardev (HEAD и незакоммиченные пути), ветка AD2;
  • версия конфигурации: sha256 живых скриптов и файлов директора на algor и pakardev (что вернуть при откате);
  • машины, таймеры (systemctl --user list-timers), сессии tmux; текущий директор (kto.py по рабочей копии + строка плана);
  • последняя подтверждённая сводка (svodka-obhoda.md: sha, время) и /plan;
  • отложенные вопросы: слова владельца без закрытия (журнал), ❓ в последней сводке; очередь — задачи реестра с «очередь»;
  • внешние ID активных ресурсов: держатели Salad (локальный реестр), заказы Clore (GET my_orders);
  • позиция каждого входного потока: журнал — байты, строки, sha, последний номер и время, счёт по типам, дубли номеров.
    Полнота приёма по номеру НЕ доказывается (MIGRATION п. 1): журнал пишет страж из стенограммы, пока бот не на патче.

    python ishodnoe.py ПАПКА [--repo ~/igor/remlab]
"""
import argparse
import collections
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'db'), HERE]
import nablyudeniya as nab  # noqa: E402

ALGOR = 'algor@192.168.0.33'
NA_ALGOR = ['.local/share/remlab/obhod-prompt.txt', '.local/share/remlab/glavnye-zadachi.txt', '.local/share/remlab/zadachi.tsv',
            '.local/state/remlab/svodka-obhoda.md', '.local/bin/svodka-zadachi', '.local/bin/plan-tekst', '.local/bin/zhurnal-vladeltsa',
            '.local/bin/zhurnal-strazh', '.local/bin/obhod-strazh-remlab', '.local/bin/obhod-napominanie', '.local/bin/obhod-rabochie-remlab',
            '.local/bin/start-tg', '.local/bin/tg-patch-zhurnal', '.local/bin/tg-patch-limit', '.local/bin/pamyat-noch',
            '.local/bin/claude-strazh-limita', '.local/bin/claude-vedushchie-podnyat']
NA_PAKARDEV = ['.local/bin/pamyat-noch', '.local/bin/limity-plan-chas', '.local/bin/sbor-storozh', 'remlab-logs/push-direktora.sh',
               '.local/bin/obhod-shablon', '.local/bin/obhod-problema', '.local/bin/claude-strazh-limita', '.local/bin/claude-vedushchie-podnyat']


def sh(argv, timeout=60):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else f'ОШИБКА {r.returncode}: {r.stderr.strip()[-120:]}'
    except Exception as e:  # noqa: BLE001
        return f'ОШИБКА: {e}'


def heshi_algor():
    out = sh(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', ALGOR,
              'cd ~ && for f in ' + ' '.join(NA_ALGOR) + '; do [ -f $f ] && echo "$(sha256sum $f | cut -c1-16) $(stat -c %Y $f) $f" || echo "нет - $f"; done'])
    return out.splitlines()


def heshi_pakardev():
    res = []
    for f in NA_PAKARDEV:
        p = os.path.expanduser('~/' + f)
        res.append(f'{hashlib.sha256(open(p, "rb").read()).hexdigest()[:16]} {int(os.stat(p).st_mtime)} {f}' if os.path.isfile(p) else f'нет - {f}')
    return res


def zhurnal(path):
    b = Path(path).read_bytes()
    t = collections.Counter()
    ids, posl, dubli, msg = [], None, 0, set()
    for line in b.decode().splitlines():
        ev = json.loads(line)
        t[ev['t']] += 1
        if ev['t'] == 'msg':
            k = (ev['bot'], ev['id'])
            dubli += k in msg
            msg.add(k)
            ids.append(ev['id'])
            posl = (ev['id'], ev['ts'])
    zakryto = {(json.loads(x)['bot'], json.loads(x)['id']) for x in b.decode().splitlines() if '"zakryt"' in x}
    return dict(bajty=len(b), strok=len(b.decode().splitlines()), sha256=hashlib.sha256(b).hexdigest(), po_tipam=dict(t),
                poslednee_soobshchenie=posl, nomer_min=min(ids) if ids else None, nomer_max=max(ids) if ids else None, dubli_nomerov=dubli,
                bez_zakrytiya=len(msg - zakryto), konec_s_novoj_strokoj=b.endswith(b'\n'),
                polnota='не доказана: журнал пишет страж из стенограммы (бот не на патче); номер — не счётчик поручений')


def sobrat(papka, repo):
    papka = Path(papka)
    papka.mkdir(parents=True, exist_ok=True)
    s_ = subprocess.run([os.path.join(HERE, 'srez.sh'), str(papka)], capture_output=True, text=True, env=dict(os.environ, REMLAB_REPO=repo))
    srez = s_.stdout.strip().splitlines()[-1] if s_.returncode == 0 else None
    git = lambda *a, d=repo: sh(['git', '-C', d, *a])  # noqa: E731
    reestr = Path(srez, 'zadachi.tsv').read_text(encoding='utf-8') if srez else ''
    ochered = [l.split('\t')[0] for l in reestr.splitlines() if l and not l.startswith('#') and l.split('\t')[4].startswith('очередь')]
    svodka = Path(srez, 'svodka-obhoda.md').read_text(encoding='utf-8') if srez else ''
    clore = nab.clore_zakazy()
    derzh = {}
    for p in sorted(glob.glob(os.path.expanduser('~/.local/state/remlab/salad-holders/*.json'))):
        try:
            r = json.load(open(p, encoding='utf-8'))
            derzh[r.get('group')] = dict(task=r.get('task'), host=r.get('host'), zhiv=nab_zhiv(r))
        except (OSError, ValueError):
            derzh[os.path.basename(p)] = 'не читается'
    plan_stroka = [l for l in Path(repo, '.memory_bank', 'plan-zadach.md').read_text(encoding='utf-8').splitlines() if l.startswith('Директор:')]
    d = dict(
        vremya=datetime.now(timezone.utc).isoformat(timespec='seconds'), srez=srez,
        sha=dict(origin_main=git('rev-parse', 'origin/main'), rabochaya_kopiya=git('rev-parse', 'HEAD'),
                 nezakommicheno=git('status', '--porcelain').splitlines()[:40], ad2_vetka=sh(['git', '-C', HERE, 'rev-parse', 'HEAD'])),
        konfiguraciya=dict(algor=heshi_algor(), pakardev=heshi_pakardev()),
        mashiny=dict(taimery_pakardev=sh(['systemctl', '--user', 'list-timers', '--no-pager', '--no-legend']).splitlines(),
                     taimery_algor=sh(['ssh', '-o', 'BatchMode=yes', ALGOR, 'systemctl --user list-timers --no-pager --no-legend']).splitlines(),
                     tmux_pakardev=sh(['tmux', 'ls']).splitlines(), tmux_algor=sh(['ssh', '-o', 'BatchMode=yes', ALGOR, 'tmux ls']).splitlines()),
        direktor=dict(kto=sh(['python3', os.path.join(repo, 'tools', 'direktor', 'kto.py')]), stroka_rabochej_kopii=plan_stroka,
                      stroka_main=[l for l in git('show', 'origin/main:.memory_bank/plan-zadach.md').splitlines() if l.startswith('Директор:')]),
        svodka=dict(sha256=hashlib.sha256(svodka.encode()).hexdigest(), strok=len(svodka.splitlines()),
                    zagolovok=svodka.splitlines()[0] if svodka else None, voprosy=re.findall(r'❓ ?(\d+)', svodka.replace('\\', ''))),
        ochered=ochered,
        resursy=dict(clore=dict(zakazov=clore[0], id=clore[1]) if clore else 'не прочитано', salad_derzhateli=derzh,
                     salad_gruppy_u_provajdera='не читалось (Salad — по слову директора)'),
        potoki=dict(zhurnal=zhurnal(Path(srez, 'journal.jsonl')) if srez else 'нет среза'),
    )
    (papka / 'ishodnoe.json').write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    return d


def nab_zhiv(r):
    import f_ispolnenie
    return f_ispolnenie.zhiv(r)


if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('papka'); a.add_argument('--repo', default=os.path.expanduser('~/igor/remlab'))
    x = a.parse_args()
    d = sobrat(x.papka, x.repo)
    print(json.dumps(dict(vremya=d['vremya'], srez=d['srez'], sha=d['sha']['origin_main'][:9], direktor=d['direktor']['kto'],
                          zhurnal={k: d['potoki']['zhurnal'][k] for k in ('bajty', 'strok', 'poslednee_soobshchenie', 'bez_zakrytiya', 'dubli_nomerov')},
                          ochered=d['ochered'], clore=d['resursy']['clore'], derzhatelej=len(d['resursy']['salad_derzhateli']),
                          svodka=d['svodka']['zagolovok']), ensure_ascii=False, indent=1))
