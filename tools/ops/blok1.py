#!/usr/bin/env python3
"""БЛОК 1 чистки pakardev: A2–A8 из plan.md (T-20261212-chistka-pakardev, фаза 2; «да» владельца — router TG 5764/5765).
  --dry    (по умолчанию) — только список: путь | ГБ | причина | действие, и итог; ничего не трогает.
  --apply  — делает то же; КАЖДЫЙ шаг перед действием проверяется заново (не из tsv).
  --only A2,A5   — только перечисленные шаги.
Шаги: A2 рабочие копии git (worktree_prune.py) · A3 remlab-scratch (pytest-root, tmp) · A4 .next старше 2 сут + __pycache__ проекта ·
      A5 /tmp (пустые playwright-artifacts-*, старые каталоги) · A6 docker (образы без контейнеров старше 7 сут, остановленные контейнеры старше 7 сут) ·
      A7 .vscode-server (старые версии сервера, CachedExtensionVSIXs) · A8 отчёт о лишних бэкапах (НЕ удаляет).
Не трогается и всё под папкой с README «хранить»/«не удалять» (или .hranit) и файлы с именем из Telegram.
ФАЙЛЫ ВЛАДЕЛЬЦА не трогаются никогда: имя с «vladel»/«владел» (vladelec-fajly, vladelec-65, sovet-vladelca …) и всё из реестра vladelec-fajl (~/remlab-logs/vladelec-fajly/index.json,
  переменная REMLAB_VLADELEC). Реестр есть, но не читается → ничего из проверяемого защитой не удаляется (13.12: A1 стёр 8 картинок владельца).
ЗАЩИТА В КОДЕ (пропуск с причиной): всё ~/scout-scenes и Hunyuan (mesh-models*, meshes-hunyuan*), ~/remlab-inputs, эталоны (*etalon*, *эталон*), *zamoroz*, *razmetk*,
  *ru-plans*_raw, *brauzer-sbor*, gdeslon_raw, ~/.config/remlab, .env*, _secrets; модели 75 (в пути «75», к1–к4); незакрытые задачи — имя T-… в действующем плане
  (.memory_bank/plans/*.md, status не completed/cancelled); тома docker и контейнеры tamara/sup2/БД не трогаются; живой процесс (cwd, открытый файл, командная строка с этим путём) — пропуск.
  Незакрытые — ещё номера из .memory_bank/plan-zadach.md и брифов моложе 7 суток (_intake/brief-*.md, ~/remlab-logs/sovet-common/*.md, ~/remlab-logs/*/brief*.md).
Копии кода (A2) убирает tools/ops/worktree_prune.py — условия снятия описаны там.
Журнал: ~/.local/state/blok1.log. Код выхода всегда 0. Замок flock."""
from __future__ import annotations
import argparse, concurrent.futures as cf, fcntl, glob, json, os, re, shutil, subprocess, sys, time

HOME = os.path.expanduser('~')
REPO = os.path.join(HOME, 'igor', 'remlab')
LOG = os.path.join(HOME, '.local', 'state', 'blok1.log')
DAY = 86400
NOW = time.time()
PROTECT_SUBSTR = ('/scout-scenes', 'meshes-hunyuan', 'mesh-models', '/remlab-inputs', '/.config/remlab', '_secrets', '/.env', 'etalon', 'эталон',
                  'zamoroz', 'razmetk', 'brauzer-sbor', 'gdeslon_raw', '/.nightly-verify')
PROTECT_RE = re.compile(r'(ru-plans[^/]*_raw|ru-plans[^/]*/_raw|(?<![0-9])75(?![0-9])|[-_/]k[1-4]([-_/.]|$))')
PROTECT_TASKS = ('T-20261209-02', 'T-20261210-forma75', 'T-20261210-a3-c75', 'T-20261211-stranica75', 'T-20261210-a1-trapeciya', 'T-20261211-konveyer')   # модели 75 и их прогоны — до PASS
DERZHAT_KODOM = os.environ.get("REMLAB_DERZHAT_KODOM") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "derzhat_kodom.txt")   # пути ~/remlab-logs, которые читает код (28.12, Z167-n45: уборка 27.12 опустошила списки заморозки)
KORNI_LOGOV = ('~/remlab-logs', '/mnt/hdd/remlab-logs', '/mnt/hdd/remlab-logs-arhiv')
_DK = {}

def derzhat_kodom_spisok():
    """Префиксы из derzhat_kodom.txt (без строк «-»); None — файл не читается (тогда любой путь под remlab-logs защищён: вслепую не удаляю)."""
    if 'v' not in _DK:
        try:
            with open(DERZHAT_KODOM, encoding='utf-8') as h:
                _DK['v'] = [ln.split('\t')[0].strip().rstrip('/') for ln in h if ln.strip() and not ln.startswith(('#', '-'))]
        except (OSError, UnicodeDecodeError):
            _DK['v'] = None
    return _DK['v']

def derzhat_kodom(path):
    """Причина не трогать путь, который читает код (derzhat_kodom.txt), иначе None. Действует и на копии /mnt/hdd/remlab-logs[-arhiv]."""
    sp = derzhat_kodom_spisok()
    for p in (path, os.path.realpath(path)):
        for k in KORNI_LOGOV:
            for kk in {os.path.expanduser(k), os.path.realpath(os.path.expanduser(k))}:
                if p == kk or not p.startswith(kk + '/'):
                    continue
                if sp is None:
                    return 'защита: derzhat_kodom.txt не читается'
                rel = p[len(kk) + 1:]
                for x in sp:
                    if rel == x or rel.startswith(x + '/'):
                        return 'защита: читает код (derzhat_kodom.txt: ' + x + ')'
    return None

TOTAL = {}
SKIPS = {}
APPLY = False
OUT = []

def say(step, msg):
    line = f"[{step}] {msg}"
    print(line, flush=True)
    OUT.append(line)
    if APPLY:
        try:
            os.makedirs(os.path.dirname(LOG), exist_ok=True)
            with open(LOG, 'a') as f:
                f.write(f"{time.strftime('%F %T')} {line}\n")
        except OSError:
            pass

def skip(step, path, why):
    SKIPS.setdefault(step, {}).setdefault(why, []).append(path)

BRIEF_DNEJ = 7

def nomera(text):
    """Номера задач из текста: целиком (T-20261212-18-clore) и без хвоста через дефис (T-20261212-18)."""
    names = set(re.findall(r'T-\d{8}-[\w-]+', text))
    return names | set(re.findall(r'T-\d{8}-\d+(?![0-9A-Za-z_])', text))   # хвост через дефис; 14aa0 — другая подзадача, не 14

def active_plan_names():
    """Задачи «в работе»: действующие планы, plan-zadach.md («сейчас делаем») и брифы моложе BRIEF_DNEJ суток."""
    names = set()
    for f in glob.glob(os.path.join(REPO, '.memory_bank', 'plans', '*.md')):
        try:
            t = open(f, encoding='utf8', errors='ignore').read()
        except OSError:
            continue
        m = re.search(r'^status:\s*(\S+)', t[:4000], re.M)
        if m and m.group(1).strip('"\'').lower() in ('completed', 'cancelled'):
            continue
        names |= nomera(t)
    brify = [f for p in ((REPO, '.memory_bank', '_intake', 'brief-*.md'), (HOME, 'remlab-logs', 'sovet-common', '*.md'), (HOME, 'remlab-logs', '*', 'brief*.md'))
             for f in glob.glob(os.path.join(*p))]
    for f in [os.path.join(REPO, '.memory_bank', 'plan-zadach.md'), *brify]:
        try:
            if f in brify and time.time() - os.path.getmtime(f) > BRIEF_DNEJ * DAY:
                continue
            names |= nomera(f[len(HOME):] + '\n' + open(f, encoding='utf8', errors='ignore').read())   # номер бывает только в имени брифа или его папки
        except OSError:
            continue
    return names

class Live:
    """Что держат живые процессы: ссылки (cwd, fd) и тексты командных строк."""
    def __init__(self):
        self.links, self.cmds = set(), []
        me = os.getpid()
        for p in glob.glob('/proc/[0-9]*'):
            if p == f'/proc/{me}':
                continue
            try:
                self.links.add(os.readlink(p + '/cwd'))
                self.cmds.append(open(p + '/cmdline', 'rb').read().decode('utf8', 'ignore').replace('\0', ' '))
            except OSError:
                continue
            try:
                for fd in os.listdir(p + '/fd'):
                    try:
                        self.links.add(os.readlink(f'{p}/fd/{fd}'))
                    except OSError:
                        pass
            except OSError:
                pass
        self.links = {x for x in self.links if x.startswith('/')}
    def holds(self, path):
        path = os.path.realpath(path)
        if any(x == path or x.startswith(path + '/') for x in self.links):
            return True
        return any(path in c for c in self.cmds)

VLADELEC_RE = re.compile(r'vladel|владел|hunyuan', re.I)   # по любой части пути; Hunyuan не удаляется никогда
_REESTR = {}

def reestr_vladelca():
    """(пути, имена) файлов из реестра vladelec-fajl; None — реестр есть, но не читается. Нет реестра — пустые множества."""
    f = os.environ.get('REMLAB_VLADELEC') or os.path.join(HOME, 'remlab-logs', 'vladelec-fajly', 'index.json')
    if f not in _REESTR:
        try:
            with open(f, encoding='utf-8') as h:
                puti = [r['fajl'] for r in json.load(h)]
            _REESTR[f] = ({os.path.realpath(p) for p in puti}, {os.path.basename(p) for p in puti})
        except FileNotFoundError:
            _REESTR[f] = (set(), set())
        except (OSError, ValueError, KeyError, TypeError):
            print(f'❗ реестр файлов владельца не читается: {f} — ничего из проверяемого не удаляю', flush=True)
            _REESTR[f] = None
    return _REESTR[f]

HRANIT_RE = re.compile(r'хранить|не\s+удалять', re.I)
TG_FAJL_RE = re.compile(r'^\d{13}-[\w-]{10,}\.')   # так называется файл, скачанный из Telegram
_METKI = {}

def metka(folder):
    """Помечена ли сама папка: .hranit или README со словами «хранить» / «не удалять». Не прочиталось — считаем помеченной."""
    if folder not in _METKI:
        est = False
        try:
            for n in os.listdir(folder):
                if n == '.hranit':
                    est = True
                elif n.lower().startswith('readme') and os.path.isfile(os.path.join(folder, n)):
                    with open(os.path.join(folder, n), encoding='utf-8', errors='ignore') as h:
                        est = est or bool(HRANIT_RE.search(h.read(65536)))
        except (FileNotFoundError, NotADirectoryError):
            pass
        except OSError:
            est = True
        _METKI[folder] = est
    return _METKI[folder]

def hranit(path):
    """Папка с меткой — сама path или любая выше неё, кроме общих корней; None — метки нет."""
    korni = {HOME, os.path.join(HOME, 'remlab-logs'), '/mnt/hdd', '/mnt/hdd/remlab-logs', '/mnt/hdd/remlab-logs-arhiv', '/tmp'}
    d = path if os.path.isdir(path) else os.path.dirname(path)
    while d not in korni and d != os.path.dirname(d):
        if metka(d):
            return d
        d = os.path.dirname(d)
    return None

def vladelca(path):
    """Причина не трогать как файл владельца / Hunyuan / помеченное «хранить», иначе None."""
    rp = os.path.realpath(path)
    if TG_FAJL_RE.match(os.path.basename(rp)):
        return 'защита: файл из Telegram'
    if hranit(rp):
        return 'защита: метка «хранить» в README'
    if VLADELEC_RE.search(path) or VLADELEC_RE.search(rp):
        return 'защита: файлы владельца / Hunyuan'
    r = reestr_vladelca()
    if r is None:
        return 'защита: реестр файлов владельца не читается'
    if rp in r[0] or os.path.basename(rp) in r[1]:
        return 'защита: в реестре файлов владельца'
    return None

def vnutri_vladelca(path):
    """Есть ли внутри каталога файл владельца (перед удалением каталога целиком)."""
    return next((os.path.join(r, n) for r, dd, ff in os.walk(path) for n in ff + dd if vladelca(os.path.join(r, n))), None)

def protected(path, plan):
    rp = os.path.realpath(path)
    why = vladelca(path) or derzhat_kodom(path)
    if why:
        return why
    for s in PROTECT_SUBSTR:
        if s in rp or s in path:
            return 'защита: ' + s.strip('/')
    for t in PROTECT_TASKS:
        if t in rp:
            return 'модели 75 / незакрытая ' + t
    if PROTECT_RE.search(rp + '/'):
        return 'защита: модели 75 / сырьё / .env'
    zanjaty = nomera(rp) & set(plan)
    if zanjaty:
        return 'незакрытая задача ' + min(zanjaty)
    return None

def mb(path):
    try:
        r = subprocess.run(['du', '-xs', '--block-size=1M', path], capture_output=True, text=True, timeout=180)
        return int(r.stdout.split()[0])
    except Exception:
        return 0

def gb(m):
    return f"{m / 1024:.2f} ГБ"

def act(step, path, why, size_mb, fn):
    """Печатает строку; в --apply выполняет fn() (проверки сделаны вызывающим непосредственно перед этим)."""
    TOTAL[step] = TOTAL.get(step, 0) + size_mb
    say(step, f"{path} | {gb(size_mb)} | {why} | {'УБРАТЬ' if APPLY else 'убрал бы'}")
    if APPLY:
        try:
            fn()
        except Exception as e:
            say(step, f"❗ {path}: {e}")

def rm_path(p):
    nelzya = vladelca(p) or (os.path.isdir(p) and not os.path.islink(p) and vnutri_vladelca(p))
    if nelzya:
        raise RuntimeError(f'не удаляю, там файл владельца: {nelzya}')
    if os.path.isdir(p) and not os.path.islink(p):
        shutil.rmtree(p, ignore_errors=False)
    else:
        os.unlink(p)

# ---------- A2: рабочие копии git ----------
def step_a2(live, plan):
    """Копии кода убирает ОДИН инструмент — worktree_prune.py (процессы, игнорируемые выходы прогонов, тесты); своей проверки здесь нет."""
    cmd = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'worktree_prune.py')] + (['--apply'] if APPLY else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=7200)
    for line in (r.stdout + r.stderr).splitlines():
        say('A2', line)
    if r.returncode:
        say('A2', f'❗ worktree_prune rc={r.returncode}')

# ---------- A3: remlab-scratch ----------
def step_a3(live, plan):
    for base in (os.path.join(HOME, 'remlab-scratch', 'pytest-root'), os.path.join(HOME, 'remlab-scratch', 'tmp')):
        for e in sorted(glob.glob(base + '/*') + glob.glob(base + '/.[!.]*')):
            why = protected(e, plan)
            if why:
                skip('A3', e, why); continue
            try:
                mtime = os.lstat(e).st_mtime
            except FileNotFoundError:           # scratch живой: прогон тестов убирает свою папку, пока мы идём по списку
                continue
            if NOW - mtime < 2 * DAY:
                skip('A3', e, 'младше 2 сут'); continue
            if live.holds(e):
                skip('A3', e, 'держит живой процесс'); continue
            act('A3', e, 'scratch старше 2 сут', mb(e), lambda e=e: (None if Live().holds(e) else rm_path(e)))

# ---------- A4: .next и __pycache__ ----------
def step_a4(live, plan):
    # ТОЛЬКО remlab (TG 5707): проект, его worktree; .next чужих проектов (sup2-repo, recipe, v0-health-card, sib и др.) не трогаем. В ~/remlab-logs .next убирает A1 как тяжёлый каталог.
    cands = [os.path.join(REPO, '.next')] + glob.glob(os.path.join(REPO, '.claude', 'worktrees', '*', '.next'))
    cands = [c for c in cands if os.path.isdir(c)]
    for nx in sorted(cands):
        why = protected(nx, plan)
        if why:
            skip('A4', nx, why); continue
        if NOW - os.stat(nx).st_mtime < 2 * DAY:
            skip('A4', nx, 'младше 2 сут'); continue
        if live.holds(nx):
            skip('A4', nx, 'держит живой процесс'); continue
        act('A4', nx, 'сборка .next старше 2 сут (TG 5310)', mb(nx), lambda nx=nx: (None if Live().holds(nx) else rm_path(nx)))
    n, tot = 0, 0
    pyc = []
    for r, dirs, _ in os.walk(REPO):
        dirs[:] = [d for d in dirs if d not in ('node_modules', '.git', 'venv', '.venv')]
        for d in list(dirs):
            if d == '__pycache__':
                p = os.path.join(r, d)
                dirs.remove(d)
                if NOW - os.stat(p).st_mtime >= 2 * DAY and not protected(p, plan):
                    pyc.append(p)
    if pyc:
        size = sum(mb(p) for p in pyc[:200])
        say('A4', f"__pycache__ в проекте: {len(pyc)} каталогов, ~{gb(size)} | старше 2 сут | {'УБРАТЬ' if APPLY else 'убрал бы'}")
        TOTAL['A4'] = TOTAL.get('A4', 0) + size
        if APPLY:
            for p in pyc:
                if not live.holds(p):
                    shutil.rmtree(p, ignore_errors=True)

# ---------- A5: /tmp ----------
OLD_TMP = ('k3-out2', 'ras-test', 'lozh-out', 'rovno-razmer-*', 'slim-*', 'remlab-pachka-1000', 'postanovka-*', 'k127484.raw.glb')

def step_a5(live, plan):
    import fnmatch
    empties = 0
    for d in glob.glob('/tmp/playwright-artifacts-*'):
        try:
            if os.path.isdir(d) and not os.listdir(d) and NOW - os.stat(d).st_mtime > 3600:
                empties += 1
                if APPLY:
                    try:
                        os.rmdir(d)
                    except OSError:
                        pass
        except OSError:
            pass
    if empties:
        say('A5', f"/tmp/playwright-artifacts-* пустые старше 60 мин: {empties} шт. | ~0 ГБ (записи tmpfs) | крон currys_watch.js | {'УБРАТЬ (rmdir)' if APPLY else 'убрал бы'}")
    for d in glob.glob('/tmp/playwright-artifacts-*'):
        if os.path.isdir(d) and os.listdir(d) and NOW - os.stat(d).st_mtime > 3 * 3600 and not live.holds(d):
            act('A5', d, 'непустые артефакты playwright старше 3 ч', mb(d), lambda d=d: (None if Live().holds(d) else rm_path(d)))
    for e in sorted(glob.glob('/tmp/*')):
        b = os.path.basename(e)
        if not any(fnmatch.fnmatch(b, p) for p in OLD_TMP):
            continue
        if os.stat(e).st_uid != os.getuid():
            skip('A5', e, 'чужой владелец'); continue
        if NOW - os.lstat(e).st_mtime < 2 * DAY:
            skip('A5', e, 'младше 2 сут'); continue
        if live.holds(e):
            skip('A5', e, 'держит живой процесс'); continue
        act('A5', e, 'каталог в /tmp старше 2 сут', mb(e), lambda e=e: (None if Live().holds(e) else rm_path(e)))
    skip('A5', '/tmp/claude-1000', 'сессии Claude — не трогаю (живые)')

# ---------- A6: docker ----------
PROT_DOCKER = re.compile(r'tamara|sup2|recipe|resume|devdb|try1|postgres|pgvector|buildkit|xray|watermark', re.I)

def sh(*a):
    return subprocess.run(list(a), capture_output=True, text=True, timeout=300)

def step_a6(live, plan):
    if sh('docker', 'info').returncode != 0:
        say('A6', 'docker недоступен — пропуск'); return
    ps = sh('docker', 'ps', '-a', '--no-trunc', '--format', '{{.ID}}|{{.Names}}|{{.Image}}|{{.Status}}|{{.State}}').stdout.splitlines()
    used_img = set()
    for l in ps:
        cid = l.split('|')[0]
        used_img.add(sh('docker', 'inspect', '-f', '{{.Image}}', cid).stdout.strip())
    for l in ps:
        cid, name, img, status, state = (l.split('|') + ['']*5)[:5]
        if state == 'exited' and not PROT_DOCKER.search(name + ' ' + img):
            m = re.search(r'Exited .*?(\d+) (day|week|month)', status)
            if m:
                days = int(m.group(1)) * (1 if m.group(2) == 'day' else 7 if m.group(2) == 'week' else 30)
                if days >= 7:
                    act('A6', f"контейнер {name} ({img})", f'остановлен {days} сут', 0, lambda cid=cid: sh('docker', 'rm', cid))
                    continue
        if state == 'exited':
            skip('A6', f'контейнер {name}', 'защищён (tamara/sup2/БД) или < 7 сут')
    imgs = sh('docker', 'images', '--no-trunc', '--format', '{{.ID}}|{{.Repository}}|{{.Tag}}|{{.CreatedSince}}').stdout.splitlines()
    for l in imgs:
        iid, repo, tag, since = (l.split('|') + ['']*4)[:4]
        if iid in used_img:
            continue
        if PROT_DOCKER.search(repo) or repo.startswith('tamara'):
            skip('A6', f'образ {repo}:{tag}', 'защищён (tamara — откаты)'); continue
        m = re.search(r'(\d+) (day|week|month|year)', since)
        days = (int(m.group(1)) * {'day': 1, 'week': 7, 'month': 30, 'year': 365}[m.group(2)]) if m else 0
        if days < 7:
            skip('A6', f'образ {repo}:{tag}', 'младше 7 сут'); continue
        size = int(sh('docker', 'image', 'inspect', '-f', '{{.Size}}', iid).stdout.strip() or 0) // 1048576
        act('A6', f"образ {repo}:{tag}", f'без контейнера, {since}', size, lambda iid=iid: sh('docker', 'rmi', iid))
    act('A6', 'кэш сборки docker builder', 'старше 7 сут (как docker-prune.timer)', 2, lambda: sh('docker', 'builder', 'prune', '-f', '--filter', 'until=168h'))
    skip('A6', 'тома docker', 'не трогаю никогда')

# ---------- A7: .vscode-server ----------
def step_a7(live, plan):
    vs = os.path.join(HOME, '.vscode-server')
    for pat in (os.path.join(vs, 'bin', '*'), os.path.join(vs, 'cli', 'servers', '*')):
        dirs = sorted([d for d in glob.glob(pat) if os.path.isdir(d)], key=os.path.getmtime, reverse=True)
        for d in dirs[2:]:
            if live.holds(d):
                skip('A7', d, 'работает (процесс VS Code)'); continue
            act('A7', d, 'старая версия сервера (оставлены 2 новейшие)', mb(d), lambda d=d: (None if Live().holds(d) else rm_path(d)))
    for f in glob.glob(os.path.join(vs, 'data', 'CachedExtensionVSIXs', '*')):
        if NOW - os.lstat(f).st_mtime < 7 * DAY or live.holds(f):
            continue
        act('A7', f, 'скачанный .vsix старше 7 сут', mb(f), lambda f=f: rm_path(f))

# ---------- A8: лишние бэкапы — отчёт ----------
def two_keep(files):
    """Что оставить при запуске хоть раз в час: свежий, недельный (самый новый из тех, что старше 6 сут) и «на смену недельному» (самый старый из молодых).
    Без третьего каждый вчерашний удалялся раньше, чем ему исполнялось 6 сут, и недельного бэкапа не появлялось никогда."""
    files = sorted(files, key=os.path.getmtime, reverse=True)
    if not files:
        return [], []
    keep = {files[0]}
    keep.update([f for f in files if NOW - os.path.getmtime(f) > 6 * DAY][:1])
    keep.update([f for f in files if NOW - os.path.getmtime(f) <= 6 * DAY][-1:])
    return [f for f in files if f in keep], [f for f in files if f not in keep]

def step_a8(live, plan):
    """ТОЛЬКО ОТЧЁТ: бэкапы не удаляются и в --apply — удаление данных лишь словом владельца (директор 13.12)."""
    # каждый вид бэкапа считается отдельно: общий счёт оставил бы два файла на три разных вида
    groups = [glob.glob(os.path.join(HOME, *p)) for p in (('remlab-backups', 'db-*.sql.gz'), ('backups', 'remlab-devdb-*.sql.gz'),
              ('backups', 'remlab-membank-*.tgz'), ('backups', 'remlab-memory-*.tar.gz'), ('backups', 'remlab-prev13-*.tgz'))]
    lishnie = [f for g in groups for f in two_keep(g)[1] if not protected(f, plan)]
    if lishnie:
        say('A8', f'бэкапы сверх свежего и недельного: {len(lishnie)} файлов, можно освободить {gb(sum(os.path.getsize(f) for f in lishnie) // 1048576)} — НЕ удаляю, только словом владельца')
    skip('A8', '~/backups/sup2-*, sib-*, recipe/', 'чужие проекты — не трогаю')

STEPS = {'A2': step_a2, 'A3': step_a3, 'A4': step_a4, 'A5': step_a5, 'A6': step_a6, 'A7': step_a7, 'A8': step_a8}

def main():
    global APPLY
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--dry', action='store_true')
    g.add_argument('--apply', action='store_true')
    ap.add_argument('--only', default='')
    a = ap.parse_args()
    APPLY = a.apply
    lock = None
    if APPLY:   # замок берёт ТОЛЬКО --apply; --dry замка не берёт
        lock = open('/tmp/blok1.lock', 'w')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print('уже идёт другой --apply blok1'); return
    steps = [s for s in (a.only.split(',') if a.only else STEPS) if s in STEPS]
    print(f"== blok1 {'APPLY' if APPLY else 'DRY'} {time.strftime('%F %T')}; свободно на /: {shutil.disk_usage('/').free / 1024 ** 3:.1f} ГБ ==", flush=True)
    live, plan = Live(), active_plan_names()
    for s in steps:
        print(f"\n--- {s} ---", flush=True)
        try:
            STEPS[s](live, plan)
        except Exception as e:
            say(s, f"❗ шаг упал: {e}")
    print("\n=== ПРОПУЩЕНО (причина → число; первые 3 примера) ===")
    for s, d in sorted(SKIPS.items()):
        for why, items in sorted(d.items()):
            print(f"[{s}] {why}: {len(items)}   напр. {', '.join(items[:3])}")
    print("\n=== ИТОГО ===")
    tot = 0
    for s in steps:
        m = TOTAL.get(s, 0)
        tot += m
        print(f"{s}: {gb(m)}")
    print(f"ВСЕГО {'убрано' if APPLY else 'убрал бы'}: {gb(tot)}; свободно сейчас {shutil.disk_usage('/').free / 1024 ** 3:.1f} ГБ")
    print("ВАЖНО: A5 пустые playwright-папки и A6 контейнеры/образы в сумму ГБ входят приблизительно.")

if __name__ == '__main__':
    main()
