"""Прод-сторожа пишут владельцу простыми словами и не чаще нужного (Z102, владелец TG 3856/3857: «убери или сделай читаемым»). БЕЗ сервера и сети.
`infra/server/disk-watchdog.sh` и `prod-digest.sh` — на подмене df/du/find/docker/curl/stat/ls/logger, DRY=1 (сообщение — в stdout):
- диск: занят 89 % → ОДНО сообщение «занят на 89 %, свободно N ГБ … раз в сутки», без «cleanup»/«корень»/«.staging N» в роли заголовка;
  отметка 8 ч назад — тишина (раньше 6 ч → слало каждые 6 ч), 25 ч назад — шлёт; 96 % и отметка 7 ч назад — шлёт (раз в 6 ч); ниже порога — тишина;
  автоочистка помогла — «освободила до … само, без вас»;
- дайджест: без тревог не в понедельник — «DRY QUIET» (не шлём), по понедельникам — шлём; тревога по витрине/сайту — шлём каждый день;
  диск ≥ 80 % тревогой дайджеста НЕ считается (у диска своё сообщение); в тексте нет адресов /api/…, версии сборки и «db:ok»;
  сообщение — простыми словами («Сайт работает, ошибок за сутки: 3», «копия базы свежая»).
    python3 tools/scout/tests/test_prod_texts.py"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_prod_texts')

HERE = os.path.dirname(os.path.abspath(__file__))
SRV = os.path.abspath(os.path.join(HERE, '..', '..', '..', 'infra', 'server'))
BASE = tempfile.mkdtemp(prefix='prod-texts-')
fails = 0

FAKES = {
    'df': '#!/bin/bash\ncase "$*" in *pcent*) printf "Use%%\\n %s%%\\n" "${FAKE_USE:-50}";; *) printf "Avail\\n %sG\\n" "${FAKE_FREE:-11}";; esac\n',
    'du': '#!/bin/bash\nprintf "1553\\t/opt/remlab/meshes\\n"\n',
    'find': '#!/bin/bash\nexit 0\n',
    'logger': '#!/bin/bash\nexit 0\n',
    'docker': '#!/bin/bash\ncase "$*" in\n'
              '  *"from sends where created_at"*) echo 0;; *"opened_at"*) echo 0;; *"signal_outbox"*) echo "нет";; *"from collections"*) echo 8;;\n'
              '  "logs "*) for u in /api/trial/worker/claim /api/trial/worker/photos/claim /api/health; do\n'
              '      echo "{\\"level\\":\\"error\\",\\"logger\\":\\"http.log.access.log0\\",\\"msg\\":\\"handled request\\",\\"request\\":{\\"uri\\":\\"$u\\"},\\"status\\":502}"; done;;\n'
              '  *) exit 1;; esac\n',
    'curl': '#!/bin/bash\nif [ "${FAKE_SITE:-up}" = up ]; then echo \'{"ok":true,"version":"cb55541abcdef0","checks":{"db":"ok","showcase":"ok"}}\'; else echo \'{"ok":false}\'; fi\n',
    'stat': '#!/bin/bash\ncase "$*" in *demo-data*) echo $(( $(date +%s) - ${FAKE_DEMO_H:-18} * 3600 - ${FAKE_MARGIN:-1800} ));; *) echo $(( $(date +%s) - 7 * 3600 - ${FAKE_MARGIN:-1800} ));; esac\n',
    # `date +%s` с шагом: каждый следующий вызов на FAKE_DATE_STEP с позже предыдущего (граница секунды — гонка 22.12, красный ea902dcde); без FAKE_DATE_STEP — настоящий date
    'date': '#!/bin/bash\nif [ -n "${FAKE_DATE_STEP:-}" ] && [ "$1" = +%s ]; then n=$(cat "$FAKE_DATE_FILE" 2>/dev/null || echo 0); echo $((n + 1)) > "$FAKE_DATE_FILE"; '
            'echo $(( $(/bin/date +%s) + n * FAKE_DATE_STEP )); else exec /bin/date "$@"; fi\n',
    'ls': '#!/bin/bash\ncase "$*" in *db-*) echo /opt/remlab/backups/db-1.sql.gz;; *) exec /bin/ls "$@";; esac\n',
}


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if not cond and extra else ''))
    fails += 0 if cond else 1


def run(case, script, args=(), stamp_age_h=None, state=None, **env):
    d = os.path.join(BASE, case)
    os.makedirs(os.path.join(d, 'bin'))
    os.makedirs(os.path.join(d, 'bk'))
    if state is not None:                                   # «% свободно_ГБ» на момент прошлого напоминания
        open(os.path.join(d, 'bk', '.disk-alert-state'), 'w').write(state + '\n')
    for n, body in FAKES.items():
        p = os.path.join(d, 'bin', n)
        open(p, 'w', encoding='utf-8').write(body)
        os.chmod(p, 0o755)
    if stamp_age_h is not None:
        open(os.path.join(d, 'bk', '.disk-alert-at'), 'w').write(str(int(time.time() - stamp_age_h * 3600)))
    e = {'PATH': os.path.join(d, 'bin') + ':/usr/bin:/bin', 'HOME': d, 'DRY': '1', 'DW_BK': os.path.join(d, 'bk'),
         'DW_ENVF': os.path.join(d, 'нет.env'), 'DW_CLEANUP': '/bin/true', **{k: str(v) for k, v in env.items()}}
    r = subprocess.run(['bash', os.path.join(SRV, script), *args], env=e, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout, r.stderr


def dtg(out):
    return [x for x in out.splitlines() if x.startswith('DRY TG:')]


# ---- диск
rc, out, err = run('d1', 'disk-watchdog.sh', ['80'], FAKE_USE=89)
m = dtg(out)
check('диск 89 %: одно сообщение', rc == 0 and len(m) == 1, (rc, out, err))
t = m[0] if m else ''
check('текст: «занят на 89%», свободно, «раз в сутки», последствие «встанут»',
      'занят на 89%' in t and 'свободно 11 ГБ' in t and 'раз в сутки' in t and 'встанут' in t and 'нужен человек' not in t, t)
check('без внутренностей в заголовке: «корень», «cleanup»', 'корень' not in t and 'cleanup' not in t.lower().replace('автоочистк', ''), t)
rc, out, _ = run('d2', 'disk-watchdog.sh', ['80'], stamp_age_h=8, FAKE_USE=89)
check('отметка 8 ч назад — тишина (раньше слало каждые 6 ч)', rc == 0 and dtg(out) == [], out)
rc, out, _ = run('d3', 'disk-watchdog.sh', ['80'], stamp_age_h=25, FAKE_USE=89)
check('отметка 25 ч назад — шлёт', rc == 0 and len(dtg(out)) == 1, out)
rc, out, _ = run('d4', 'disk-watchdog.sh', ['80'], stamp_age_h=7, FAKE_USE=96)
check('96 % и отметка 7 ч назад — шлёт (при 95 % и больше раз в 6 ч)', rc == 0 and len(dtg(out)) == 1, out)
# Z102 (22.12): «растёт / не растёт» с прошлого напоминания — по свободным ГБ
rc, out, _ = run('t0', 'disk-watchdog.sh', ['80'], stamp_age_h=25, FAKE_USE=82, FAKE_FREE=7)
check('первое напоминание — без сравнения («С прошлого» нет)', rc == 0 and len(dtg(out)) == 1 and 'С прошлого' not in out, out)
rc, out, _ = run('t1', 'disk-watchdog.sh', ['80'], stamp_age_h=25, state='81 9', FAKE_USE=82, FAKE_FREE=7)
check('свободно было 9, стало 7 — «ЗАПОЛНЯЕТСЯ … 81% → 82%»', 'ЗАПОЛНЯЕТСЯ: свободно было 9 ГБ, стало 7 ГБ (81% → 82%)' in out, out)
rc, out, _ = run('t2', 'disk-watchdog.sh', ['80'], stamp_age_h=25, state='82 7', FAKE_USE=82, FAKE_FREE=7)
check('было 7, стало 7 — «не растёт»', 'не растёт: свободно по-прежнему 7 ГБ' in out and 'ЗАПОЛНЯЕТСЯ' not in out, out)
rc, out, _ = run('t3', 'disk-watchdog.sh', ['80'], stamp_age_h=25, state='85 4', FAKE_USE=82, FAKE_FREE=7)
check('было 4, стало 7 — «стало свободнее»', 'стало свободнее: было 4 ГБ, стало 7 ГБ' in out, out)
rc, out, _ = run('t4', 'disk-watchdog.sh', ['80'], stamp_age_h=8, state='81 9', FAKE_USE=82, FAKE_FREE=7)
check('сравнение не меняет частоту: отметка 8 ч назад — по-прежнему тишина', dtg(out) == [], out)
d_state = os.path.join(BASE, 'd3', 'bk', '.disk-alert-state')
check('DRY — состояние не пишется (проба ничего не оставляет)', not os.path.exists(d_state))
rc, out, _ = run('d5', 'disk-watchdog.sh', ['80'], FAKE_USE=60)
check('ниже порога — тишина', rc == 0 and dtg(out) == [], out)
# автоочистка помогла: df даёт 85 до cleanup и 70 после — подмена cleanup меняет значение
d6 = os.path.join(BASE, 'cl')
os.makedirs(d6)
open(os.path.join(d6, 'cleanup.sh'), 'w').write('#!/bin/bash\necho 70 > "$FAKE_STATE"\n')
os.chmod(os.path.join(d6, 'cleanup.sh'), 0o755)
d6df = os.path.join(d6, 'df')
open(d6df, 'w').write('#!/bin/bash\nu=$(cat "$FAKE_STATE" 2>/dev/null || echo 85)\ncase "$*" in *pcent*) printf "Use%%\\n %s%%\\n" "$u";; *) printf "Avail\\n 20G\\n";; esac\n')
os.chmod(d6df, 0o755)
rc, out, err = run('d6', 'disk-watchdog.sh', ['80'], DW_CLEANUP=os.path.join(d6, 'cleanup.sh'), FAKE_STATE=os.path.join(d6, 'state'))
# (подмена df в этой папке не подключена — ниже подмешаем её в PATH вручную)
d6bin = os.path.join(BASE, 'd6', 'bin')
shutil.copy(d6df, os.path.join(d6bin, 'df'))
rc, out, err = subprocess.run(['bash', os.path.join(SRV, 'disk-watchdog.sh'), '80'], capture_output=True, text=True, timeout=60,
                              env={'PATH': d6bin + ':/usr/bin:/bin', 'HOME': d6, 'DRY': '1', 'DW_BK': os.path.join(BASE, 'd6', 'bk'),
                                   'DW_ENVF': '/нет', 'DW_CLEANUP': os.path.join(d6, 'cleanup.sh'), 'FAKE_STATE': os.path.join(d6, 'state')}), None, None
rc, out, err = rc.returncode, rc.stdout, rc.stderr
m = dtg(out)
check('автоочистка помогла: «освободила до 70%… само, без вас»', len(m) == 1 and 'освободила до 70%' in m[0] and 'без вас' in m[0], out + err)

# ---- дайджест
rc, out, err = run('g1', 'prod-digest.sh', FAKE_USE=88, DIGEST_DOW=3)
check('дайджест, тревог нет, среда — «DRY QUIET» (не шлём)', rc == 0 and 'DRY QUIET' in out, (out, err))
check('текст: «Сайт работает, ошибок за сутки: 3», «копия базы свежая», диск',
      'Сайт работает, ошибок за сутки: 3' in out and 'копия базы свежая (7 ч назад)' in out and 'занят на 88%' in out, out)
check('нет адресов /api/…, версии, «db:ok»', '/api/' not in out and 'cb55541' not in out and 'db:ok' not in out and 'версия' not in out, out)
check('диск 88 % — строка ⚠ есть, но дайджест из-за неё не обязательный (тихо)', '⚠ Диск сервера занят на 88%' in out and 'DRY QUIET' in out, out)
rc, out, _ = run('g2', 'prod-digest.sh', FAKE_USE=50, DIGEST_DOW=1)
check('понедельник — шлём без тревог', rc == 0 and 'DRY QUIET' not in out and 'Сайт за сутки' in out, out)
rc, out, _ = run('g3', 'prod-digest.sh', FAKE_USE=50, DIGEST_DOW=3, FAKE_DEMO_H=60)
check('витрина 60 ч — тревога, шлём в среду', 'Витрина демо не обновлялась 60 ч' in out and 'DRY QUIET' not in out, out)
rc, out, _ = run('g4', 'prod-digest.sh', FAKE_USE=50, DIGEST_DOW=3, FAKE_SITE='down')
check('сайт не отвечает — тревога, шлём', '⚠ Сайт не отвечает' in out and 'DRY QUIET' not in out, out)

# ---- граница секунды (Z76 п. 8, красный CI main ea902dcde 22.12): «копия 7 ч назад» не должна зависеть от того, на какой секунде вызваны `date` скрипта и `date` подменного stat.
# Подмена date: каждый вызов позже предыдущего на шаг (скрипт спрашивает время раньше stat). Запас в полчаса держит и при шаге 1 с, и при шаге 20 мин; без запаса (мутация) — «6 ч».
def kopiya_chas(case, margin, step):
    d = os.path.join(BASE, case + '-d')
    os.makedirs(d, exist_ok=True)
    _, o, _ = run(case, 'prod-digest.sh', FAKE_USE=50, DIGEST_DOW=3, FAKE_MARGIN=margin, FAKE_DATE_STEP=step, FAKE_DATE_FILE=os.path.join(d, 'n'))
    m = re.search(r'копия базы свежая \((\d+) ч назад\)', o)
    return m and m[1], o


for case, step in (('s1', 1), ('s2', 2), ('s3', 1200)):
    h, o = kopiya_chas(case, 1800, step)
    check(f'граница секунды: шаг часов {step} с, запас полчаса — «7 ч назад» (не «6 ч»)', h == '7', o)
h, o = kopiya_chas('s4', 0, 1)
check('мутация: без запаса и при шаге 1 с тест видит «6 ч назад» (гонка поймана)', h == '6', (h, o))

print('ИТОГ:', 'зелёно' if not fails else f'{fails} FAIL')
if not fails:
    shutil.rmtree(BASE, ignore_errors=True)
else:
    print('папки случаев:', BASE)
sys.exit(1 if fails else 0)
