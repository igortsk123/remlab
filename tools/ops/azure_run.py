#!/usr/bin/env python3
"""Z172-n18 (1) · диспетчер `r`: лёгкое — на pakardev (в ограниченной группе памяти), тяжёлое — на cpu1; на pakardev тяжёлое не возвращается.
    azure_run.py [--azure] [--okno ИМЯ] [--local-heavy --reason ТЕКСТ] [--proba] -- <команда>
  (Z3949) на cpu1 каждый прогон берёт бюджет CPU своего класса (`na_azure_byudzhet.py`: prepush 32, приёмка и мутанты 16, резерв 32; всего не больше 60 ядер), сверх бюджета ждёт в очереди FIFO;
                   NA_AZURE_BEZ_BYUDZHETA=1 — без бюджета (разбор), --prepush / NA_AZURE_PREPUSH=1 — класс prepush, NA_AZURE_CPU=N — стоимость явно; очередь: `python3 tools/ops/na_azure_byudzhet.py --status`
  --proba          только сказать, куда пойдёт команда и почему (ничего не запускает)
  --azure          принудительно на cpu1
  --local-heavy    тяжёлое на pakardev — ТОЛЬКО директору/ведущему (REMLAB_ROLE=директор|ведущий), с причиной, с записью и при свободной памяти
Коды: 0.. — код команды; 126 — отказ (тяжёлое без права / смешанная команда / cd или скрипт не той копии / не git); 125 — cpu1 недоступен (на pakardev НЕ возвращаемся); 127 — нет команды.
Решение — по `pakardev_vorota.vid()` (один источник «что тяжёлое») + разрешительный список лёгкого. Незнакомое — на cpu1, смешение правки и тяжёлого — отказ с подсказкой разделить.
Разбор команды (a1, 28.12) — как у bash: кавычки, $(…)/`…`/<(…), 2>/dev/null, VAR=x, обёртки env/timeout/nice/xargs, bash -c, find -exec, скрипты package.json;
скрипт вне репозитория и код в строке (python -c, node -e) — на pakardev (в группе памяти), на cpu1 их нет; ведущий `cd КОПИЯ &&` — на cpu1 едет эта копия.
Команда на cpu1 изменила файлы копии — предупреждение (в рабочую копию они не вернутся).
Доставка кода на cpu1 — функция `dostavit()` → `tools/azure/cpu/cpu_zadanie.py:podgotovit` (c3; один источник: копия на задание по SHA,
реестр <КОРЕНЬ>/jobs/.reestr, без секретов/кешей, новые файлы — tar); уборка — `cpu_zadanie.py ubrat-starye` (crontab на cpu1, старше 24 ч).
Z2298: копия ЭТОГО запуска снимается сразу после команды (`cpu_zadanie.ochistit`, при любом коде возврата, обрыве и сбое; ошибка снятия — только предупреждение);
NA_AZURE_OSTAVIT=1 — оставить копию для разбора (тогда её снимет штатная уборка)."""
from __future__ import annotations

import json
import os
import re
import secrets
import shlex
import signal
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pakardev_vorota as V  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'azure', 'cpu'))
import cpu_zadanie as Z  # noqa: E402

CPU1_HOST = os.environ.get('AZURE_RUN_HOST', 'remlab@51.12.86.134')      # в тестах/пробе недоступности — другой адрес
KOREN = os.environ.get('AZURE_RUN_KOREN', '/home/remlab')                  # корень на cpu1; в тестах — временная папка
MIN_SVOBODNO_GB = 15
CPU1 = ['ssh', '-i', os.path.expanduser('~/.ssh/remlab_azure'), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', CPU1_HOST]
OTKAZY = os.path.expanduser('~/remlab-logs/heavy-slot-otkazy.log')
# страж test_derzhat_kodom — про диск pakardev, а на cpu1 своей ~/remlab-logs нет или она неполная (45 путей вместо >100, красный prepush 30.12):
# в каждую копию на cpu1 едут ИМЕНА путей ~/remlab-logs pakardev до 2 уровней (без содержимого; *.log — в .gitignore, снимок копии его не видит)
LOGS_PAKARDEV = os.environ.get('AZURE_RUN_LOGS') or os.path.expanduser('~/remlab-logs')
SPISOK_LOGS = 'derzhat-kodom-spisok.log'
# Z3848: снятие копии после прогона держится. Диагноз 01.01: ОДНА попытка ssh (под io full 50–80 % sshd cpu1 сбрасывает соединение, 39 из 53 сбоев),
# git-замок базы (fs.lock), хвост процессов в копии (ZANYATO), а при SIGTERM/SIGHUP локального azure_run `finally` не шёл вообще.
SNYATIE_PAUZY = (0, 5, 20)                     # секунд перед 1-й, 2-й, 3-й попыткой снять копию
STRAHOVKA_S = 90                               # страховка на cpu1: через столько секунд после конца запуска, сама (без ssh pakardev)
STRAHOVKA_NICE = 19                            # приоритет CPU страховки (в тесте на загруженной cpu1 — 0, иначе голодает)
STRAHOVKA_POPYTOK = 6                         # … с такими повторами через 30 с
KOREN_BOEVOJ = '/home/remlab'                  # страховка — только на боевом корне (в тестах KOREN — временная папка)
STRAHOVKA_VSEGDA = False                       # тест страховки включает её на временном корне
ITOGI = os.environ.get('AZURE_RUN_ITOGI') or os.path.expanduser('~/remlab-logs/na-azure-itogi')
ITOGI_MAKS_BAJT = 5_000_000
GRUPPA = ['-p', 'MemoryHigh=2G', '-p', 'MemoryMax=3G', '-p', 'MemorySwapMax=512M']   # План Astra § 1: стартовые пределы, суммарно на команду
LEGKIE = {'git', 'ls', 'cat', 'head', 'tail', 'grep', 'rg', 'sed', 'awk', 'wc', 'sort', 'uniq', 'cut', 'tr', 'echo', 'printf', 'test', '[', 'true', 'false',
          'cd', 'pwd', 'date', 'stat', 'du', 'df', 'diff', 'jq', 'mkdir', 'touch', 'cp', 'mv', 'tee', 'basename', 'dirname', 'readlink', 'realpath', 'file',
          'ps', 'free', 'uptime', 'sleep', 'env', 'export', 'set', 'timeout', 'xargs', 'nl', 'md5sum', 'sha256sum', 'comm', 'paste', 'column', 'ln', 'chmod', 'find',
          'gh', 'curl', 'ssh', 'scp', 'systemctl', 'journalctl', 'zhurnal-vladeltsa'}
LEGKIE_PY = ('memory-audit', 'memory_audit', 'project-audit', 'conveyor_check', 'conveyor_ids', 'test_tmp_hygiene', 'zhurnal', 'push-direktora', 'deploy-need',
             'prepush_check.py --dry', 'prepush_check.py --help', 'rules_json', 'memory-conflicts', 'check_ci')
PRAVKA_SLOVA = {'tee', 'mv', 'cp', 'touch', 'mkdir', 'ln', 'chmod', 'chown', 'rm', 'rmdir', 'truncate', 'install', 'patch', 'unzip', 'tar'}
GIT_PRAVKA = {'add', 'commit', 'checkout', 'switch', 'apply', 'am', 'merge', 'rebase', 'cherry-pick', 'reset', 'stash', 'restore', 'rm', 'mv',
              'pull', 'revert', 'clean', 'worktree', 'tag', 'notes'}
TYAZH_RX = re.compile(r'\b(tsc|tsx|next\s+(build|start|dev|lint)|docker\s+(build|buildx|run|pull|compose\s+(up|build|run))|pip3?\s+install|pytest|playwright|vitest|jest|eslint)\b')
# Z2639 круг 2 (CR r14): `r` отказывает ТОЛЬКО по этим запускам (слово команды, не слова в аргументах); «скрипт bash/python/node», `tmux send-keys … pytest`, pnpm install — проходят.
TVERD_SLOVA = {'pytest', 'py.test', 'vitest', 'playwright', 'tsc'}
TVERD_PY_M = {'pytest', 'py.test', 'playwright'}
TVERD_PUT_RX = re.compile(r'(^|/)(vitest|playwright|tsc|pytest)(\.m?js|\.py)?$')          # node ./node_modules/.bin/vitest, python3 …/pytest
CHEREZ_AZURE = {'na-azure', 'na-azure.sh', 'azure_run.py', 'azure_run'}                   # путь, которым тесты разрешены: сам он `r` не режет
SKRIPTOVYE = {'bash', 'sh', 'dash', 'zsh'}
SUKHO_RX = re.compile(r'prepush[-_]check\S*\s.*--(dry|help)\b')
PYTHON_RX = re.compile(r'python3?(\.\d+)?')
DOCKER_LEGKO = {'ps', 'logs', 'inspect', 'stats', 'images', 'version', 'info', 'port', 'top', 'exec', 'start', 'stop', 'restart'}
PNPM_LEGKO = {'list', 'ls', 'why', 'outdated', 'store', 'config', 'root', 'bin', 'licenses'}
PNPM_TYAZH = {'install', 'i', 'add', 'ci', 'update', 'up', 'remove', 'rm', 'rebuild', 'prune', 'fetch'}
SKRIPTY_PO_UMOLCHANIYU = {'dev': 'next dev', 'build': 'next build', 'start': 'next start', 'lint': 'next lint', 'typecheck': 'tsc --noEmit',
                          'test': 'vitest run', 'e2e': 'playwright test'}         # нет package.json рядом — как в нашем (тяжёлое не уйдёт в «лёгкое»)
# обёртки: имя → (опции со значением, сколько позиционных до команды)
OBERTKI = {'env': ({'-u', '--unset', '-C', '--chdir'}, 0), 'timeout': ({'-s', '--signal', '-k', '--kill-after'}, 1), 'nice': ({'-n', '--adjustment'}, 0),
           'ionice': ({'-c', '--class', '-n', '--classdata'}, 0), 'nohup': (set(), 0), 'setsid': (set(), 0), 'command': (set(), 0), 'exec': ({'-a'}, 0),
           'time': ({'-f', '-o', '--format', '--output'}, 0), 'stdbuf': ({'-i', '-o', '-e'}, 0), 'flock': ({'-w', '-E', '--timeout'}, 1),
           'xargs': ({'-I', '-n', '-P', '-d', '-L', '-s', '-a', '-E', '--max-args', '--max-procs', '--delimiter', '--arg-file', '--replace'}, 0),
           'taskset': (set(), 1), 'chrt': (set(), 1)}
VAR_RX = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*=')
RAZDEL = {'&&', '||', '|', '|&', ';', ';;', '&', '\n', '(', ')'}
ZAPIS = {'>', '>>', '>|', '&>', '&>>'}
NAPRAVL = ZAPIS | {'<', '<<', '<<<', '<>', '>&', '<&'}
OPS = sorted(RAZDEL | NAPRAVL, key=len, reverse=True)
MAKS_KOMANDA = 60_000                                                       # байт: длиннее — в файл (у bash -c / ssh предел одного аргумента 128 КБ)


class Otkaz(RuntimeError):
    """Отказ по самой команде/папке (не cpu1): код 126, не 125."""


def _konec(cmd: str, i: int) -> int:
    """Индекс «)», закрывающей «(» на месте i (кавычки внутри учитываются)."""
    d, j, n = 0, i, len(cmd)
    while j < n:
        c = cmd[j]
        if c == '\\':
            j += 2
            continue
        if c == "'":
            k = cmd.find("'", j + 1)
            if k < 0:
                raise ValueError('нет закрывающей кавычки «\'»')
            j = k + 1
            continue
        if c == '"':
            j = _konec_dq(cmd, j)
            continue
        if c == '(':
            d += 1
        elif c == ')':
            d -= 1
            if d == 0:
                return j
        j += 1
    raise ValueError('нет закрывающей скобки «)»')


def _konec_dq(cmd: str, i: int) -> int:
    """Индекс за закрывающей «"» (i — открывающая)."""
    j, n = i + 1, len(cmd)
    while j < n:
        c = cmd[j]
        if c == '\\':
            j += 2
            continue
        if c == '"':
            return j + 1
        if c == '$' and cmd[j + 1:j + 2] == '(':
            j = _konec(cmd, j + 1) + 1
            continue
        if c == '`':
            k = cmd.find('`', j + 1)
            if k < 0:
                raise ValueError('нет закрывающей «`»')
            j = k + 1
            continue
        j += 1
    raise ValueError('нет закрывающей кавычки «"»')


def leksemy(cmd: str) -> tuple[list[tuple[str, str, int]], list[str]]:
    """Слова и операторы как у bash (упрощённо): кавычки снимаются, «;», «|», «>» в кавычках — часть слова.
    Возврат: ([(вид 'w'|'o', значение, конец в cmd)], [тексты подстановок $(…), `…`, <(…), >(…) — вне одинарных кавычек])."""
    out: list[tuple[str, str, int]] = []
    podst: list[str] = []
    buf: list[str] = []
    est = False
    i, n = 0, len(cmd)

    def slovo(konec: int) -> None:
        nonlocal buf, est
        if est:
            out.append(('w', ''.join(buf), konec))
        buf, est = [], False

    def zamena(j: int) -> int:                      # j — на «$(» / «<(» / «>(»: вынуть подстановку, вернуть индекс за ней
        if cmd[j + 1:j + 3] == '((':                # $(( … )) — арифметика, не команда
            k = _konec(cmd, j + 1)
            buf.append(cmd[j:k + 1])
            return k + 1
        k = _konec(cmd, j + 1)
        podst.append(cmd[j + 2:k])
        buf.append('PODSTANOVKA')
        return k + 1

    while i < n:
        c = cmd[i]
        if c == '\\':
            if cmd[i + 1:i + 2] == '\n':
                i += 2
                continue
            buf.append(cmd[i + 1:i + 2])
            est, i = True, i + 2
            continue
        if c == "'":
            k = cmd.find("'", i + 1)
            if k < 0:
                raise ValueError('нет закрывающей кавычки «\'»')
            buf.append(cmd[i + 1:k])
            est, i = True, k + 1
            continue
        if c == '"':
            k = _konec_dq(cmd, i)
            vnutri = cmd[i + 1:k - 1]
            j = 0
            while j < len(vnutri):                  # подстановки в двойных кавычках — тоже команды
                if vnutri[j] == '\\':
                    j += 2
                    continue
                if vnutri[j] == '$' and vnutri[j + 1:j + 2] == '(' and vnutri[j + 2:j + 3] != '(':
                    e = _konec(vnutri, j + 1)
                    podst.append(vnutri[j + 2:e])
                    j = e + 1
                    continue
                if vnutri[j] == '`':
                    e = vnutri.find('`', j + 1)
                    podst.append(vnutri[j + 1:e])
                    j = e + 1
                    continue
                j += 1
            buf.append(vnutri)
            est, i = True, k
            continue
        if c == '$' and cmd[i + 1:i + 2] == '(':
            i, est = zamena(i), True
            continue
        if c == '`':
            k = cmd.find('`', i + 1)
            if k < 0:
                raise ValueError('нет закрывающей «`»')
            podst.append(cmd[i + 1:k])
            buf.append('PODSTANOVKA')
            est, i = True, k + 1
            continue
        if c in ('<', '>') and cmd[i + 1:i + 2] == '(':
            i, est = zamena(i), True
            continue
        if c in ' \t':
            slovo(i)
            i += 1
            continue
        op = next((o for o in OPS if cmd.startswith(o, i)), None)
        if op:
            if op in NAPRAVL and est and ''.join(buf).isdigit():   # 2>файл: «2» — номер потока, не слово
                buf, est = [], False
            slovo(i)
            out.append(('o', op, i + len(op)))
            i += len(op)
            continue
        buf.append(c)
        est, i = True, i + 1
    slovo(n)
    return out, podst


def segmenty_l(cmd: str) -> tuple[list[tuple[list[str], list[str]]], list[str]]:
    """[(слова, куда пишет)] по простым командам + подстановки."""
    lx, podst = leksemy(cmd)
    segs: list[tuple[list[str], list[str]]] = []
    slova: list[str] = []
    zapis: list[str] = []
    k = 0
    while k < len(lx):
        vid_, z, _ = lx[k]
        if vid_ == 'o' and z in RAZDEL:
            if slova or zapis:
                segs.append((slova, zapis))
            slova, zapis = [], []
        elif vid_ == 'o':
            cel = lx[k + 1][1] if k + 1 < len(lx) and lx[k + 1][0] == 'w' else ''
            if z in ZAPIS or (z == '>&' and not re.fullmatch(r'\d+|-', cel)):
                zapis.append(cel)
            k += 1                                  # цель направления — не слово команды
        else:
            slova.append(z)
        k += 1
    if slova or zapis:
        segs.append((slova, zapis))
    return segs, podst


def bez_obertok(slova: list[str]) -> list[str]:
    """Снять VAR=…, env/timeout/nice/xargs/… с их опциями — вернуть настоящую команду с аргументами."""
    i = 0
    while True:
        while i < len(slova) and VAR_RX.match(slova[i]):
            i += 1
        if i >= len(slova):
            return []
        w = os.path.basename(slova[i])
        if w not in OBERTKI:
            return slova[i:]
        s_znach, npos = OBERTKI[w]
        i += 1
        while i < len(slova) and slova[i].startswith('-') and slova[i] != '-':
            o = slova[i]
            i += 1
            if o == '--':
                break
            if o in s_znach:
                i += 1
        i += npos


def _ne_opciya(a: list[str], s_znach: set[str]) -> tuple[str | None, list[str]]:
    """Первое слово-не-опция (подкоманда) и всё после него."""
    i = 0
    while i < len(a):
        if a[i] in s_znach:
            i += 2
            continue
        if a[i].startswith('-'):
            i += 1
            continue
        return a[i], a[i + 1:]
    return None, []


def koren_git(put: str) -> str | None:
    """Корень копии git (папка с .git — каталог или файл worktree) для пути на pakardev, или None."""
    p = os.path.abspath(os.path.expanduser(os.path.expandvars(put)))
    while True:
        if os.path.exists(os.path.join(p, '.git')):
            return p
        verh = os.path.dirname(p)
        if verh == p:
            return None
        p = verh


def skripty_paketa(koren: str | None) -> dict:
    p = os.path.join(koren or os.getcwd(), 'package.json')
    try:
        with open(p, encoding='utf-8') as f:
            return dict(json.load(f).get('scripts') or {})
    except (OSError, ValueError):
        return dict(SKRIPTY_PO_UMOLCHANIYU)


class Razbor:
    def __init__(self) -> None:
        self.tyazh: list[str] = []      # тяжёлое → cpu1
        self.neizv: list[str] = []      # незнакомое → cpu1
        self.pravka: list[str] = []     # правка рабочей копии/журналов pakardev
        self.lokal: list[str] = []      # можно только на pakardev (скрипт вне репозитория, код в строке)
        self.tverd: list[str] = []      # ТВЁРДО тяжёлое (Z2639 круг 2): только сам запуск pytest/vitest/playwright/tsc/next build/docker build — по нему `r` отказывает
        self.otkaz: str = ''

    def __iadd__(self, o: 'Razbor') -> 'Razbor':
        self.tverd += o.tverd
        self.tyazh += o.tyazh
        self.neizv += o.neizv
        self.pravka += o.pravka
        self.lokal += o.lokal
        self.otkaz = self.otkaz or o.otkaz
        return self


def _skript(w: str, a: list[str], koren: str | None) -> Razbor:
    r = Razbor()
    vse = ' '.join([w, *a])
    if any(k in vse for k in LEGKIE_PY) and (SUKHO_RX.search(vse) or not V.vid(vse)):
        return r
    py = bool(PYTHON_RX.fullmatch(w))
    inline = {'-c'} if py else {'-e', '--eval', '-p', '--print'}
    s_znach = {'-X', '-W', '-Q'} if py else {'-r', '--require', '--import', '--loader', '--env-file'}
    i = 0
    while i < len(a):
        x = a[i]
        if x in inline:
            kod = a[i + 1] if i + 1 < len(a) else ''
            if re.search(r'\bpytest\s*\.\s*main\b', kod) or (re.search(r'\b(subprocess|child_process|os\s*\.\s*(system|exec\w*|popen))\b', kod) and TYAZH_RX.search(kod)):
                r.tyazh.append(f'{w} {x}: запуск тестов/сборки из кода в строке')    # Z2583 дыра 4; просто слово «pytest» в тексте — не повод
                r.tverd.append(f'{w} {x}: запуск тестов/сборки из кода в строке')
                return r
            r.lokal.append(f'{w} {x} (код в строке)')
            r.pravka.append(f'{w} {x}')                # код в строке может править файлы — с тяжёлым в одной команде нельзя
            return r
        if py and x == '-m':
            mod = a[i + 1] if i + 1 < len(a) else ''
            r.tyazh.append(V.vid(vse) or ('pytest' if mod == 'pytest' else f'{w} -m {mod}'))
            if mod in TVERD_PY_M:
                r.tverd.append(f'{w} -m {mod}')
            return r
        if x in s_znach:
            i += 2
            continue
        if x.startswith('-') and x != '-':
            i += 1
            continue
        break
    if i >= len(a) or a[i] == '-':
        r.lokal.append(f'{w} со скриптом из stdin')
        r.pravka.append(f'{w} -')
        return r
    put = a[i]
    if TVERD_PUT_RX.search(put):
        r.tverd.append(f'{w} {put}')
    if V.vid(vse):
        r.tyazh.append(V.vid(vse) or '')
        return r
    if put.startswith('~') or os.path.isabs(os.path.expandvars(put)):
        kg = koren_git(put)
        if kg is None:
            r.lokal.append(f'скрипт вне репозитория {put}')
            r.pravka.append(f'скрипт вне репозитория {put}')
            return r
        if koren is None or os.path.realpath(kg) != os.path.realpath(koren):
            rel = os.path.relpath(os.path.abspath(os.path.expanduser(os.path.expandvars(put))), kg)
            r.otkaz = f'скрипт из другой копии git ({kg}) — на cpu1 едет только текущая; запусти «cd {kg} && {w} {rel}»'
            return r
    r.tyazh.append('вычисления python/node')
    return r


def _paket(w: str, a: list[str], d: int, koren: str | None) -> Razbor:
    r = Razbor()
    if w in ('npx', 'pnpx'):
        i = 0
        while i < len(a) and a[i].startswith('-'):
            i += 2 if a[i] in ('-p', '--package') else 1
        if i < len(a):
            r += _segment(a[i:], [], d + 1, koren)
        return r
    if w == 'yarn':
        r.tyazh.append('yarn')
        return r
    sub, ost = _ne_opciya(a, {'-C', '--dir', '--filter', '-F', '--prefix', '--workspace'})
    if sub is None:
        return r                                     # pnpm -v / --version / --help
    if sub in ('run', 'run-script'):
        sub, ost = _ne_opciya(ost, set())
        if sub is None:
            return r                                 # pnpm run — список скриптов
    elif w == 'npm' and sub in ('test', 't'):
        sub = 'test'
    if sub in PNPM_TYAZH or (w == 'npm' and sub in ('ci', 'install', 'i')):
        r.tyazh.append(f'{w} {sub}')
        return r
    if sub in ('exec', 'dlx'):
        r += _segment(ost, [], d + 1, koren)
        return r
    sk = skripty_paketa(koren)
    if sub in sk:
        r += razbor(sk[sub] + (' ' + shlex.join(ost) if ost else ''), d + 1, koren)
        return r
    if sub in PNPM_LEGKO:
        return r
    r += _segment([sub, *ost], [], d + 1, koren)        # pnpm vitest … — как pnpm exec vitest …
    return r


def _tolko_chtenie_arkhiva(w: str, a: list[str]) -> bool:
    """`tar tf x.tar`, `tar -tzf`, `tar --list`, `unzip -l|-Z|-t|-v x.zip` — только чтение списка/проверка архива (без распаковки и записи)."""
    if w == 'tar':
        if any(x in ('--list', '-t') for x in a):
            return not any(x in ('--extract', '--get', '--create', '--append', '--update', '--delete', '-x', '-c', '-r', '-u') for x in a)
        k = a[0] if a else ''
        if k and not k.startswith('--'):
            f = k.lstrip('-')
            return bool(re.fullmatch(r'[A-Za-z]+', f)) and 't' in f and not set(f) & set('xcruA')
        return False
    if w == 'unzip':
        op = [x for x in a if x.startswith('-') and len(x) > 1]
        return bool(op) and all(re.fullmatch(r'-(Z\w*|[lZtvq1]+)', x) for x in op) and any(re.fullmatch(r'-(Z\w*|[ltv]+)', x) for x in op)
    return False


def _segment(slova: list[str], zapis: list[str], d: int, koren: str | None) -> Razbor:
    r = Razbor()
    for cel in zapis:
        if not cel.startswith(('/dev/', '/tmp/')):
            r.pravka.append(f'запись в {cel or "?"}')
    s = bez_obertok(slova)
    if not s:
        return r
    w, a = os.path.basename(s[0]), s[1:]
    vse = ' '.join(s)
    if w in SKRIPTOVYE:
        skript = next((x for x in a if not x.startswith('-')), '')
        if os.path.basename(skript) in CHEREZ_AZURE:
            r.tyazh.append(f'скрипт {w}')            # bash …/na-azure pytest … — РАЗРЕШЁННЫЙ путь тестов (Z2639 круг 2, блокер 1); его «-c» и слова после не разбираем
            return r
        c = next((k for k, x in enumerate(a) if re.fullmatch(r'-[a-z]*c[a-z]*', x)), None)
        if c is not None and c + 1 < len(a):
            r += razbor(a[c + 1], d + 1, koren)
        else:
            r.tyazh.append(f'скрипт {w}')
        return r
    if w in ('cd', 'pushd', 'popd'):
        return r
    if w == 'git':
        sub, _ = _ne_opciya(a, {'-C', '-c', '--git-dir', '--work-tree', '--namespace'})
        if sub in GIT_PRAVKA:
            r.pravka.append(f'git {sub}')
        return r
    if w == 'find':
        for k, x in enumerate(a):
            if x in ('-exec', '-execdir', '-ok', '-okdir'):
                r += _segment([y for y in a[k + 1:] if y not in (';', '+')], [], d + 1, koren)
            elif x == '-delete':
                r.pravka.append('find -delete')
        return r
    if w == 'sed':
        if any(re.fullmatch(r'-[nrEsuz]*i.*', x) or x.startswith('--in-place') for x in a):
            r.pravka.append('sed -i')
        return r
    if _tolko_chtenie_arkhiva(w, a):
        return r                                     # tar tf / unzip -l — чтение архива, не правка и не «незнакомая» (Z2583: был ложный 126)
    if w in PRAVKA_SLOVA:
        celi = [x for x in a if not x.startswith('-')]
        if w != 'tee' or any(not x.startswith(('/dev/', '/tmp/')) for x in celi):
            r.pravka.append(w)
        if w in LEGKIE:
            return r
    if w in LEGKIE or w in ('psql', 'pg_isready'):
        return r
    if SUKHO_RX.search(vse):
        return r
    if w == 'docker':
        sub, ost = _ne_opciya(a, {'-H', '--host', '-c', '--context', '--config', '-l', '--log-level'})
        if sub in DOCKER_LEGKO or (sub == 'compose' and _ne_opciya(ost, {'-f', '--file', '-p', '--project-name'})[0] in ('ps', 'logs', 'config', 'ls', 'top')):
            return r
        r.tyazh.append(f'docker {sub}')
        if sub in ('build', 'buildx') or (sub == 'compose' and _ne_opciya(ost, {'-f', '--file', '-p', '--project-name'})[0] == 'build'):
            r.tverd.append(f'docker {sub} build' if sub == 'compose' else f'docker {sub}')
        return r
    if PYTHON_RX.fullmatch(w) or w == 'node':
        r += _skript(w, a, koren)
        return r
    if w in ('pnpm', 'npm', 'npx', 'pnpx', 'yarn'):
        if d > 4:
            r.neizv.append(w)
            return r
        r += _paket(w, a, d, koren)
        return r
    if w in TVERD_SLOVA or (w == 'next' and _ne_opciya(a, set())[0] == 'build'):
        r.tverd.append(f'{w} build' if w == 'next' else w)       # сам запуск, а не слово в аргументах (tmux send-keys … pytest — не тяжёлое)
    v = V.vid(vse) or (TYAZH_RX.search(vse) and 'сборка/тесты')
    if v or w.endswith('.py') or w.endswith('.sh'):
        r.tyazh.append(v or f'скрипт {w}')
        return r
    r.neizv.append(w)
    return r


def razbor(cmd: str, d: int = 0, koren: str | None = None) -> Razbor:
    r = Razbor()
    if d > 6:
        r.neizv.append('слишком глубокая вложенность')
        return r
    segs, podst = segmenty_l(cmd)
    for slova, zapis in segs:
        r += _segment(slova, zapis, d, koren)
    for p in podst:
        r += razbor(p, d + 1, koren)
    return r


def klass(cmd: str, koren: str | None = None) -> tuple[str, str]:
    """('legkoe'|'tyazheloe'|'smeshannoe'|'neizvestnoe'|'otkaz', подсказка)."""
    try:
        r = razbor(cmd, 0, koren if koren is not None else koren_git(os.getcwd()))
    except ValueError as x:
        return 'otkaz', f'не разобрал команду ({x}) — проверь кавычки и скобки'
    if r.otkaz:
        return 'otkaz', r.otkaz
    if r.tyazh or r.neizv:
        chto = r.tyazh[0] if r.tyazh else f'незнакомая команда «{r.neizv[0]}»'
        if r.pravka or r.lokal:
            s = (r.pravka or r.lokal)[0]
            return 'smeshannoe', (f'«{chto}» (уйдёт на cpu1) вместе с «{s}» (правка/скрипт pakardev) в одной команде — раздели: правку — отдельным `r`, '
                                  f'тяжёлое — отдельным (иначе правка ушла бы в копию на cpu1, а не в рабочую)')
        if r.tyazh:
            return 'tyazheloe', chto
        return 'neizvestnoe', f'{chto} — на cpu1; нужна на pakardev — добавь в LEGKIE (tools/ops/azure_run.py) или --local-heavy (директору)'
    return 'legkoe', ''


def reshit(argv_cmd: str, *, azure: bool = False, local_heavy: bool = False, reason: str = '', role: str = '', host: str = 'pakardev',
           mem_avail_gb: float = 99.0, swap_used_gb: float = 0.0, koren: str | None = None) -> tuple[str, str]:
    """('pakardev'|'cpu1'|'otkaz'|'pakardev-tyazheloe', почему)."""
    k, podskazka = klass(argv_cmd, koren)
    if k in ('smeshannoe', 'otkaz'):
        return 'otkaz', podskazka
    if azure or k in ('tyazheloe', 'neizvestnoe'):
        if local_heavy:
            if role not in ('директор', 'ведущий'):
                return 'otkaz', '--local-heavy — только директору/ведущему (REMLAB_ROLE=директор|ведущий)'
            if not reason.strip():
                return 'otkaz', '--local-heavy требует --reason ТЕКСТ (задача/причина — пишется в журнал)'
            if mem_avail_gb < 4 or swap_used_gb > 6:
                return 'otkaz', f'--local-heavy: на pakardev нет памяти (доступно {mem_avail_gb:.1f} ГБ, подкачка {swap_used_gb:.1f} ГБ) — на cpu1'
            return 'pakardev-tyazheloe', reason.strip()
        return 'cpu1', podskazka or 'тяжёлое'
    return 'pakardev', ''


def cd_vnutri(cmd: str, d: int = 0) -> list[str]:
    """Цели всех `cd`/`pushd` в команде — на любой глубине: после timeout/env/nice, внутри bash -c / sh -c, в $(…) (Z2583 дыра 2: раньше смотрели
    только слова верхнего уровня, и `timeout 600 bash -c "cd /tmp && …"` проходил). Разбор — тот же `segmenty_l`/`bez_obertok`, что и у классификатора."""
    if d > 6:
        return []
    try:
        segs, podst = segmenty_l(cmd)
    except ValueError:
        return []
    celi: list[str] = []
    for slova, _ in segs:
        s = bez_obertok(slova)
        if not s:
            continue
        w = os.path.basename(s[0])
        if w in ('cd', 'pushd'):
            celi.append(next((x for x in s[1:] if x != '--'), '~'))
        elif w in ('bash', 'sh', 'dash', 'zsh'):
            a = s[1:]
            c = next((k for k, x in enumerate(a) if re.fullmatch(r'-[a-z]*c[a-z]*', x)), None)
            if c is not None and c + 1 < len(a):
                celi += cd_vnutri(a[c + 1], d + 1)
    for p in podst:
        celi += cd_vnutri(p, d + 1)
    return celi


def dlya_cpu1(cmd: str, cwd: str | None = None) -> tuple[str, str, str]:
    """(корень копии git на pakardev, подпапка внутри неё, команда для cpu1). Ведущий `cd ПАПКА &&` — копией становится ПАПКА
    (r 'cd ~/remlab-wt/x && pnpm test' проверяет именно x). cd посреди команды в абсолютный путь — отказ: на cpu1 этой папки нет."""
    cwd = cwd or os.getcwd()
    lx, _ = leksemy(cmd)
    ostatok, kuda = cmd, cwd
    if len(lx) >= 3 and lx[0][:2] == ('w', 'cd') and lx[1][0] == 'w' and lx[2][0] == 'o' and lx[2][1] in ('&&', ';'):
        kuda = os.path.join(cwd, os.path.expanduser(os.path.expandvars(lx[1][1])))
        ostatok = cmd[lx[2][2]:].strip()
        lx = lx[3:]
    for cel in cd_vnutri(ostatok):
        if cel.startswith(('/', '~', '$', '-')):
            raise Otkaz(f'«cd {cel}» посреди команды — на cpu1 этой папки нет; начни команду с «cd {cel} &&» или раздели')
    if not os.path.isdir(kuda):
        raise Otkaz(f'папки {kuda} нет на pakardev')
    kg = koren_git(kuda)
    if kg is None:
        raise Otkaz(f'{kuda} — не копия git: на cpu1 едет только код из git (по SHA)')
    pod = os.path.relpath(os.path.realpath(kuda), os.path.realpath(kg))
    return kg, '' if pod == '.' else pod, ostatok or 'true'


def pamyat() -> tuple[float, float]:
    m = {}
    try:
        for ln in open('/proc/meminfo'):
            a, b = ln.split(':', 1)
            m[a] = int(b.split()[0])
    except OSError:
        return 99.0, 0.0
    return m.get('MemAvailable', 0) / 1048576, (m.get('SwapTotal', 0) - m.get('SwapFree', 0)) / 1048576


def zapisat(s: str) -> None:
    try:
        os.makedirs(os.path.dirname(OTKAZY), exist_ok=True)
        with open(OTKAZY, 'a', encoding='utf-8') as f:
            f.write(f'{time.strftime("%F %T")} azure_run {s[:400]}\n')
    except OSError:
        pass


def lokalno(cmd: str, v_gruppe: bool = True) -> int:
    pref = ['systemd-run', '--user', '--scope', '-q', *GRUPPA, '--'] if v_gruppe and os.path.exists('/usr/bin/systemd-run') else []
    env = dict(os.environ)
    env.setdefault('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')
    return subprocess.call(pref + ['bash', '-c', cmd], env=env)


def sh(args: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, **kw)


def _tmp_dir() -> str | None:
    """Где собирать bundle/патч на pakardev: у pakar на /tmp квота, bundle всей истории туда не лезет (Z172-n18, живой прогон)."""
    for k in (os.environ.get('CPU_ZADANIE_TMP'), os.path.expanduser('~/remlab-scratch')):
        if k and os.path.isdir(k):
            return k
    return None


class _Cpu1:
    """Транспорт для cpu_zadanie: те же ssh-параметры, что у диспетчера (CPU1, AZURE_RUN_HOST); файл — через stdin ssh."""

    def run(self, cmd: str, timeout: int = 900) -> tuple[int, str]:
        r = subprocess.run(CPU1 + [cmd], capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout + r.stderr

    def put(self, lokalno: str, udalenno: str) -> None:
        with open(lokalno, 'rb') as f:
            r = subprocess.run(CPU1 + [f'cat > {shlex.quote(udalenno)}'], stdin=f, capture_output=True, timeout=900)
        if r.returncode:
            raise Z.Oshibka('не передал файл на cpu1: ' + r.stderr.decode('utf-8', 'replace').strip()[:200])


def spisok_logs(logs: str = '') -> str:
    """Имена путей папки логов pakardev: верхний уровень и второй (всех папок) — то, что страж derzhat_kodom проверяет через lexists. Только имена.
    Нет папки — пустая строка (тогда в копию ничего не едет, страж на cpu1 честно пропустит «не рабочий диск»)."""
    logs = logs or LOGS_PAKARDEV
    try:
        verh = sorted(os.listdir(logs))
    except OSError:
        return ''
    out = []
    for x in verh:
        out.append(x)
        try:
            out += [f'{x}/{y}' for y in sorted(os.listdir(os.path.join(logs, x)))] if os.path.isdir(os.path.join(logs, x)) else []
        except OSError:
            pass
    return '\n'.join(out) + '\n' if out else ''


def dostavit(okno: str, koren: str | None = None) -> str:
    """Рабочая копия на cpu1 по SHA (HEAD копии `koren`) с её незакоммиченным: <КОРЕНЬ>/jobs/<окно>/<job>/ — `cpu_zadanie.podgotovit` (c3).
    Отказ по окну/папке — Otkaz (126); cpu1 не ответила/нет места/не легло — RuntimeError (125, на pakardev не возвращаемся)."""
    if not Z.IMYA_RX.match(okno or ''):
        raise Otkaz(f'окно «{okno}»: только буквы, цифры, «.», «_», «-», до 48 знаков')
    koren = koren or sh(['git', 'rev-parse', '--show-toplevel']).stdout.strip() or '.'
    sha = sh(['git', '-C', koren, 'rev-parse', 'HEAD']).stdout.strip()
    if not re.fullmatch(r'[0-9a-f]{40}', sha):
        raise Otkaz(f'{koren}: не git-папка (нет HEAD)')
    job = f'{sha[:10]}-{int(time.time())}-{secrets.token_hex(3)}'
    byl = Z.KOREN
    Z.KOREN = KOREN                                    # корень на cpu1 (в тестах — временная папка)
    try:
        plan = Z.podgotovit(okno, job, None, koren, _Cpu1(), kto=('azure_run ' + os.environ.get('REMLAB_ROLE', '')).strip())
    except Z.Oshibka as x:
        raise RuntimeError(str(x)) from x
    finally:
        Z.KOREN = byl
    kor = plan['put']
    try:
        _dopolnit(kor)
    except BaseException:                              # копия уже на cpu1, а дальше не пошло — не оставлять (Z2298)
        snyat_kopiyu(okno, kor)
        raise
    return kor


def _dopolnit(kor: str) -> None:
    # зависимости: общий node_modules cpu1 (<КОРЕНЬ>/repo) — только если lock-файл тот же; иначе `pnpm install --frozen-lockfile` делает сама команда
    kq, rp = shlex.quote(kor), shlex.quote(f'{KOREN}/repo')
    sh(CPU1 + [f'cd {kq} && [ -d {rp}/node_modules ] && cmp -s pnpm-lock.yaml {rp}/pnpm-lock.yaml && ln -s {rp}/node_modules node_modules || true'], timeout=60)
    sp = spisok_logs()
    if sp:                                             # не легло — не беда для задачи: страж на cpu1 пропустит с «НЕ зелёный»
        subprocess.run(CPU1 + [f'cat > {shlex.quote(kor + "/" + SPISOK_LOGS)}'], input=sp.encode('utf-8'), capture_output=True, timeout=120)


def snyat_kopiyu(okno: str, kor: str) -> bool:
    """Z2298: снять копию этого запуска (<КОРЕНЬ>/jobs/<окно>/<job>) на cpu1 — best effort. Только своя копия окно/job; чужое и занятое процессами
    `cpu_zadanie.ochistit` не снимает само. Любая ошибка (нет связи, таймаут, занято) — предупреждение, на код возврата команды не влияет.
    NA_AZURE_OSTAVIT=1 — не снимать (разбор; тогда штатная уборка через несколько часов)."""
    if os.environ.get('NA_AZURE_OSTAVIT') == '1':
        print(f'azure_run: NA_AZURE_OSTAVIT=1 — копия оставлена на cpu1: {kor} (снимет штатная уборка)', file=sys.stderr)
        return False
    job = os.path.basename(kor.rstrip('/'))
    byl = Z.KOREN
    Z.KOREN = KOREN
    x: BaseException | None = None
    try:
        for pauza in SNYATIE_PAUZY:                    # Z3848: сбой ssh/замка/хвоста процессов проходит сам — до трёх попыток, не одна
            if pauza:
                time.sleep(pauza)
            try:
                Z.ochistit(okno, job, _Cpu1())
                return True
            except Z.Oshibka as e:
                if 'нет в реестре' in str(e):          # уже снята (страховкой на cpu1) или чужая — повторять нечего
                    return True
                x = e
            except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
                x = e
        print(f'azure_run: копия на cpu1 не снята ({kor}): {x}', file=sys.stderr)
        zapisat(f'копия не снята: {kor}: {x}')
        return False
    finally:
        Z.KOREN = byl


def sohranit_itogi(okno: str, kor: str) -> str | None:
    """Z3848: до снятия копии — новые *.log и *.xml (junit) копии на pakardev: ITOGI/<окно>-<job>.tgz (≤ ITOGI_MAKS_BAJT; ≤50 файлов). Best effort:
    любая ошибка — None, на код возврата и снятие не влияет. Что уже в git — не берём (только новое в копии)."""
    job = os.path.basename(kor.rstrip('/'))
    cmd = (f'cd {shlex.quote(kor)} && l=$(git ls-files -o --exclude-standard 2>/dev/null | grep -E "\\.(log|xml)$" | head -50); '
           f'[ -n "$l" ] && printf "%s\\n" "$l" | tar czf - -T - 2>/dev/null | head -c {ITOGI_MAKS_BAJT + 1}')
    try:
        r = subprocess.run(CPU1 + [cmd], capture_output=True, timeout=120)
        if r.returncode != 0 or not r.stdout:
            return None
        if len(r.stdout) > ITOGI_MAKS_BAJT:
            print(f'azure_run: итоги копии больше {ITOGI_MAKS_BAJT // 1000000} МБ — не сохранены', file=sys.stderr)
            return None
        os.makedirs(ITOGI, exist_ok=True)
        put = os.path.join(ITOGI, f'{okno}-{job}.tgz')
        with open(put, 'wb') as f:
            f.write(r.stdout)
        print(f'azure_run: итоги (*.log, *.xml) копии сохранены: {put}', file=sys.stderr)
        return put
    except (subprocess.TimeoutExpired, OSError):
        return None


class _Signal(BaseException):
    """SIGTERM/SIGHUP локального azure_run (таймаут инструмента, закрытое окно): без этого `finally` со снятием копии не исполняется (Z3848)."""

    def __init__(self, sig: int) -> None:
        super().__init__(sig)
        self.sig = sig


def _signaly_vklyuchit() -> dict:
    staro: dict = {}

    def obr(sig, frame):
        raise _Signal(sig)
    for s in (signal.SIGTERM, signal.SIGHUP):
        try:
            staro[s] = signal.signal(s, obr)
        except (ValueError, OSError):                      # не главный поток — оставляем как есть
            pass
    return staro


def _signaly_vernut(staro: dict) -> None:
    for s, h in staro.items():
        try:
            signal.signal(s, h)
        except (ValueError, OSError):
            pass


def na_cpu1(cmd: str, okno: str, koren: str | None = None, podpapka: str = '') -> int:
    staro = _signaly_vklyuchit()                       # Z3848: SIGTERM/SIGHUP превращаются в исключение — `finally` со снятием копии идёт и тогда
    try:
        return _na_cpu1(cmd, okno, koren, podpapka)
    except _Signal as s:                               # сигнал до/во время доставки копии: копию, если она уже легла, снимает _dopolnit/страховка cron
        print(f'azure_run: получен сигнал {s.sig}', file=sys.stderr)
        return 128 + s.sig
    finally:
        _signaly_vernut(staro)


def _na_cpu1(cmd: str, okno: str, koren: str | None = None, podpapka: str = '') -> int:
    try:
        kor = dostavit(okno, koren)
    except Otkaz as x:
        print(f'azure_run: отказ — {x}', file=sys.stderr)
        zapisat(f'отказ: {x}')
        return 126
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as x:
        print(f'azure_run: cpu1 недоступен — {x}. На pakardev тяжёлое НЕ возвращается; повтори позже.', file=sys.stderr)
        zapisat(f'cpu1 недоступен: {x}')
        return 125
    print(f'azure_run: cpu1 {kor}', file=sys.stderr)
    try:
        return subprocess.call(CPU1 + [komanda_cpu1(cmd, kor, podpapka)])
    except _Signal as s:                               # Z3848: SIGTERM/SIGHUP — код 128+сигнал, но копию всё равно снимаем (finally)
        print(f'azure_run: получен сигнал {s.sig} — снимаю копию на cpu1', file=sys.stderr)
        return 128 + s.sig
    finally:                                           # любой код возврата, обрыв связи, Ctrl-C: диск cpu1 не копит копии (Z2298)
        try:
            sohranit_itogi(okno, kor)
        except _Signal:                                # второй сигнал во время сохранения итогов снятию не мешает
            pass
        snyat_kopiyu(okno, kor)


def shm_prelyudiya(kor: str, posle: str = '') -> str:
    """Z3807: кусок скрипта для cpu1 — временные файлы теста в ОЗУ (/dev/shm/na-azure/<окно>-<job>), а не на журналируемый ext4 `/` (io-давление).
    Только если в /dev/shm свободно ≥ Z.SHM_MIN_SVOBODNO_GB (иначе строка в stderr и TMPDIR остаётся прежним); каталог снимает сам запуск на любом выходе
    (trap EXIT: bash запускает его и при SIGHUP/SIGINT/SIGTERM — проверено тестом); страховка — Z.ochistit при снятии копии. NA_AZURE_BEZ_SHM=1 — не переносить (разбор).
    Имя каталога — из пути копии <КОРЕНЬ>/jobs/<окно>/<job>; не подошло под IMYA_RX — не переносим.
    posle — тело страховки снятия (Z3848, strahovka_telo): у скрипта ОДИН trap EXIT (второй заместил бы первый) — здесь он снимает каталог в ОЗУ и потом зовёт страховку."""
    if os.environ.get('NA_AZURE_BEZ_SHM') == '1':
        return 'echo "azure_run: NA_AZURE_BEZ_SHM=1 — временные файлы на диске" >&2; '
    try:
        kat = Z.shm_dir(os.path.basename(os.path.dirname(kor.rstrip('/'))), os.path.basename(kor.rstrip('/')))
    except Z.Oshibka:
        return 'echo "azure_run: имя копии не годится для каталога в /dev/shm — временные файлы на диске" >&2; '
    kq, shq, koren = shlex.quote(kat), shlex.quote(Z.SHM), shlex.quote(f'{Z.SHM}/{Z.SHM_PODPAPKA}')
    mb = Z.SHM_MIN_SVOBODNO_GB * 1024
    ud = f'case "$shm" in {koren}/?*) rm -rf -- "$shm";; esac' + (f'; {posle}' if posle else '')
    return (f'shm={kq}; mb=$(df -BM --output=avail {shq} 2>/dev/null | tail -n 1 | tr -dc 0-9); '
            f'if [ -n "$mb" ] && [ "$mb" -ge {mb} ] && mkdir -p -- "$shm"; then '
            f'trap {shlex.quote(ud)} EXIT; '
            f'export TMPDIR="$shm" TEMP="$shm" TMP="$shm" PYTEST_DEBUG_TEMPROOT="$shm"; '
            f'else echo "azure_run: {Z.SHM}: свободно ${{mb:-?}} МБ (нужно ≥ {mb}) или каталог не создан — временные файлы остаются на диске" >&2; fi; ')


def strahovka_telo(kor: str) -> str:
    """Z3848: тело страховки СНЯТИЯ на самой cpu1 — не зависит от ssh pakardev (сброс kex_exchange_identification под io full, сигнал/обрыв локального azure_run).
    Отцепляет (`setsid -f`) низкоприоритетное снятие ЭТОЙ копии штатным
    `cpu_zadanie.py ochistit --lokalno` (реестр, ссылки, замок базы, проверка процессов — как у обычного): через STRAHOVKA_S с (успеть забрать итоги),
    до STRAHOVKA_POPYTOK попыток через 30 с; «нет в реестре» = уже снята клиентом — конец. Только боевой корень; NA_AZURE_OSTAVIT=1 — не ставить.
    Пусто — страховки нет. Z3909: это тело кладётся в ЕДИНСТВЕННЫЙ trap EXIT скрипта (вместе со снятием каталога в ОЗУ Z3807, см. shm_prelyudiya)."""
    if os.environ.get('NA_AZURE_OSTAVIT') == '1' or not (STRAHOVKA_VSEGDA or KOREN == KOREN_BOEVOJ):
        return ''
    okno, job = os.path.basename(os.path.dirname(kor.rstrip('/'))), os.path.basename(kor.rstrip('/'))
    if not (Z.IMYA_RX.match(okno) and Z.IMYA_RX.match(job)):
        return ''
    py = shlex.quote(f'{KOREN}/bin/cpu_zadanie.py')
    telo = (f'sleep {STRAHOVKA_S}; for i in $(seq 1 {STRAHOVKA_POPYTOK}); do '
            f'o=$(python3 {py} ochistit --lokalno --okno {shlex.quote(okno)} --job {shlex.quote(job)} 2>&1) && break; '
            f'case "$o" in *"нет в реестре"*) break;; esac; sleep 30; done')
    return f'cd /; setsid -f nice -n {STRAHOVKA_NICE} ionice -c2 -n7 bash -c ' + shlex.quote(telo) + ' >/dev/null 2>&1 </dev/null'


def strahovka_cpu1(kor: str) -> str:
    """Z3848: `trap … EXIT; ` со страховкой (strahovka_telo) — для скрипта без переноса временных файлов в ОЗУ; пусто — страховки нет."""
    telo = strahovka_telo(kor)
    return f'trap {shlex.quote(telo)} EXIT; ' if telo else ''


def komanda_cpu1(cmd: str, kor: str, podpapka: str = '') -> str:
    """Строка для ssh: команда — отдельным `bash -c` (её cd/exit/set -e не ломают проверку), до и после — снимок (git status -uall, numstat, md5 новых):
    команда изменила файлы в копии cpu1 — сказать, что в рабочую копию они НЕ вернутся (генератор, правка скриптом, отчёты)."""
    kq = shlex.quote(kor + ('/' + podpapka if podpapka else ''))
    snimok = 'snimok() { git status --porcelain -uall; git diff HEAD --numstat; git ls-files -o --exclude-standard -z | xargs -0 -r md5sum; } 2>/dev/null; '
    sq = shlex.quote(f'{kor}/{SPISOK_LOGS}')
    put_py = shlex.quote(f'{KOREN}/venvs/scout/bin')     # Z2583 дыра 3: pytest/python внутри bash -c, env, timeout находятся и без подмены первого слова
    # Z3909: ОДИН trap EXIT — bash держит только последний; страховка ставится первой (на случай, когда ОЗУ не нужна или не подошла), а если каталог в ОЗУ создан,
    # shm_prelyudiya заменяет её единым trap: снять каталог, потом страховка.
    skript = (f'cd {kq} || exit 126; {strahovka_cpu1(kor)}{shm_prelyudiya(kor, strahovka_telo(kor))}export PATH={put_py}:$PATH;[ -f {sq} ] && export DERZHAT_KODOM_SPISOK={sq}; {snimok}s0=$(snimok); bash -c {shlex.quote(cmd)}; rc=$?; '
              f's1=$(snimok); if [ "$s0" != "$s1" ]; then '
              f'echo "azure_run: ❗ команда изменила файлы в копии на cpu1 ({kor}) — в рабочую копию они НЕ вернутся:" >&2; '
              f'printf "%s\\n" "$s1" | grep -vxF -f <(printf "%s\\n" "$s0") | head -20 >&2; fi; '
              f'me=$$; ost=$(for p in /proc/[0-9]*; do n=${{p#/proc/}}; {{ [ "$n" = "$me" ] || [ "$n" = "$BASHPID" ]; }} && continue; '
              f'c=$(readlink "$p/cwd" 2>/dev/null) || continue; case "$c" in {kq}|{kq}/*) echo "$n $(tr "\\0" " " < "$p/cmdline" | cut -c1-80)";; esac; done); '
              f'[ -z "$ost" ] || {{ echo "azure_run: ❗ после команды в копии на cpu1 остались процессы (сервер стенда не остановлен?) — остановите их сами:" >&2; '
              f'printf "%s\\n" "$ost" | head -10 >&2; }}; exit $rc')
    return 'bash -c ' + shlex.quote(skript)


def _znachenie(fl: list[str], imya: str) -> str | None:
    if imya not in fl:
        return ''
    i = fl.index(imya)
    return fl[i + 1] if i + 1 < len(fl) and not fl[i + 1].startswith('--') else None


NA_AZURE = '~/remlab-logs/na-azure'
ROLI_BEZ_PRINUZHDENIYA = ('директор', 'ведущий')


def dlya_r(cmd: str, role: str = '', koren: str | None = None) -> tuple[int, str]:
    """Принуждение na-azure в `r` (Z2639, слово владельца TG 1512/1515): (0, '') — `r` выполняет команду на pakardev как раньше;
    (126, «запусти: bash ~/remlab-logs/na-azure -- <команда>») — тест/тяжёлое работнику на pakardev не идёт.
    Отказ — ТОЛЬКО по твёрдо тяжёлому (`Razbor.tyazh`: pytest, vitest, playwright, pnpm test|e2e|build, next build, tsc, docker build… на любой глубине обёрток
    bash -c / env / timeout / nice / cd && / абсолютный путь python -m pytest). Лёгкое, незнакомое и «правка + лёгкое» — как было: `r` не ломаем.
    Директор/ведущий (REMLAB_ROLE) — без принуждения (у них --local-heavy и свои записи). Один разбор с классификатором `azure_run` — они не расходятся."""
    if role in ROLI_BEZ_PRINUZHDENIYA:
        return 0, ''
    try:
        r = razbor(cmd, 0, koren if koren is not None else koren_git(os.getcwd()))
    except ValueError:
        return 0, ''                                   # не разобрали — bash сам скажет про кавычки; не плодим ложных отказов
    if not r.tverd:
        return 0, ''                                   # «скрипт bash/python/node», слова в тексте аргументов, pnpm install и неразобранное — проходят (CR r14 Z2639)
    return 126, f'запусти: bash {NA_AZURE} {_podskazka(cmd)}   (тяжёлое — {r.tverd[0]}; тесты работников — только Azure cpu1, слово владельца TG 1512/1515; из корня своей копии)'


_OBOLOCHKA = ('&&', '||', ';', '|', '`', '$(', '>', '<', '\n')


def _podskazka(cmd: str) -> str:
    """Что дописать после `bash ~/remlab-logs/na-azure`: na-azure берёт команду как есть (первое слово pytest/python подменяет на venv cpu1), «--» не знает.
    Простая команда — как есть; с && | ; > $( ) и VAR=… — одной строкой в `bash -c '…'` (cd внутри на cpu1 не нужен: копия едет целиком, запуск из её корня)."""
    try:
        sl = shlex.split(cmd)
    except ValueError:
        sl = []
    if not sl or any(x in cmd for x in _OBOLOCHKA) or VAR_RX.match(sl[0]):
        return f'bash -c {shlex.quote(cmd)}'
    return cmd


def main(argv: list[str]) -> int:
    if '--' not in argv:
        print(__doc__, file=sys.stderr)
        return 127
    fl, rest = argv[:argv.index('--')], argv[argv.index('--') + 1:]
    cmd = rest[0] if len(rest) == 1 else shlex.join(rest)       # одна строка (r 'a && b') — как есть; несколько слов — с кавычками
    okno, reason = _znachenie(fl, '--okno'), _znachenie(fl, '--reason')
    if not cmd.strip() or okno is None or reason is None:
        print('azure_run: нет команды (или у --okno/--reason нет значения)\n' + (__doc__ or ''), file=sys.stderr)
        return 127
    if len(cmd.encode('utf-8')) > MAKS_KOMANDA:
        print(f'azure_run: отказ — команда длиннее {MAKS_KOMANDA // 1000} КБ: положи её в файл и запусти файлом', file=sys.stderr)
        return 126
    if '--proverka-r' in fl:                                    # вызывает `r` перед ssh-запуском; ничего не запускает
        kod, tekst = dlya_r(cmd, os.environ.get('REMLAB_ROLE', ''))
        if kod:
            print(tekst, file=sys.stderr)
            zapisat(f'r: отказ (тяжёлое на pakardev) :: {cmd}')
        return kod
    okno = okno or os.path.basename(os.getcwd())
    m, sw = pamyat()
    kuda, pochemu = reshit(cmd, azure='--azure' in fl, local_heavy='--local-heavy' in fl, reason=reason,
                           role=os.environ.get('REMLAB_ROLE', ''), host=socket.gethostname(), mem_avail_gb=m, swap_used_gb=sw)
    if '--proba' in fl:
        print(f'{kuda}: {pochemu}')
        return 0
    if kuda == 'otkaz':
        print(f'azure_run: отказ — {pochemu}', file=sys.stderr)
        zapisat(f'отказ: {pochemu} :: {cmd}')
        return 126
    if kuda == 'pakardev-tyazheloe':
        zapisat(f'--local-heavy ({os.environ.get("REMLAB_ROLE")}) причина «{pochemu}»; память {m:.1f} ГБ, подкачка {sw:.1f} :: {cmd}')
        return lokalno(cmd)
    if kuda == 'cpu1':
        try:
            kg, pod, ost = dlya_cpu1(cmd)
        except Otkaz as x:
            print(f'azure_run: отказ — {x}', file=sys.stderr)
            zapisat(f'отказ: {x} :: {cmd}')
            return 126
        if os.environ.get('NA_AZURE_BEZ_BYUDZHETA') == '1':     # разбор/тесты: без бюджета CPU
            return na_cpu1(ost, okno, kg, pod)
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import na_azure_byudzhet as B                           # Z3949: бюджет CPU cpu1 по классам (prepush 32 · приёмка и мутанты 16 · резерв 32; всего ≤ 60 ядер); сверх бюджета — ждёт в очереди
        return B.pod_byudzhetom(lambda pref: na_cpu1(pref + ost, okno, kg, pod), okno, cmd, prepush='--prepush' in fl)
    return lokalno(cmd)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
