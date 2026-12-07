#!/usr/bin/env python3
"""УБОРКА ДИСКА DEV, ВТОРОЙ КРУГ (T-20261110-30): то, что не видит сторож рабочих папок `disk-keeper.py`.

ЗАЧЕМ. 10.11 на / pakardev (391 ГБ) осталось 7 ГБ: сторож рабочих папок убирает только черновики задач старше недели, а место
съедали влитые рабочие копии (.claude/worktrees, 47 штук — 16 ГБ), кэши стенда разбора планов (floorplan-bench/cache-*, 10 ГБ
за сутки), старые поколения мешей и тома стендов БД. Здесь — правила на них: `tools/scout/rules/dev-disk-clean.json`.

ПРАВИЛА (kind):
  worktree          — рабочая копия: ветка в main, git status пуст, не locked, idle_h без изменений, ни один процесс в ней;
  cache_dirs        — папки кэша по маске: idle_days ни чтения, ни записи, процесс не держит;
  mesh_generations  — поколение меша, на которое не указывает НИЧТО (база, реестр ассетов, галерея, самое свежее у товара);
                      уходят только тяжёлые файлы, json-записи остаются; база не ответила — правило пусто;
  docker_volumes    — висячий том docker, в котором найдены наши таблицы (проба только на чтение), старше min_age_days;
  docker_containers — остановленный контейнер стенда БД (по имени), кроме never;
  spisok            — только файлы из согласованного tsv (sha256 в правиле), каждый проверяется заново: есть, не ссылка,
                      не изменился, не открыт, не читали idle_days, внутри roots, «<папка>/<имя>» не названо в базе и
                      реестрах, комплекта нет на приёмнике (receiver_kits); при сомнении — пропуск; удалённое —
                      в log_dir/spisok-udaleno.tsv (T-20261207-03). Список может быть сжат (.gz, sha256 — от файла);
                      never_re — путь, который не удаляется, даже если попал в список (T-20261207-19: Hunyuan, модели);
                      open_every_s — для больших списков: снимок открытых файлов перед удалением не чаще раза в N с;
  run_dirs          — старые папки задач и прогонов БЕЗ ручных списков (T-20261207-20): старше idle_days своего диска, не в
                      disk-keep.json, на них нет ссылки-пути из кода/тестов/расписаний и символической ссылки изнутри других папок,
                      никто в них не работает, внутри нет
                      git-копии с несохранённым, секретов, дампов базы, банка памяти вне git, Hunyuan (по именам и побайтным копиям
                      never_copies_of); перед удалением все промпты — копией в prompts_dir; копии
                      снимаются `git worktree remove`; удалённое — в log_dir/progony-udaleno.tsv. Часто — раз в час (служба
                      remlab-logs-archive-hourly) и ночью вместе со всеми правилами.
НЕ ТРОГАЕТ НИКОГДА: путь с `.memory_bank`, `_secrets`, `.env*` в любом звене; ссылки; всё вне корней правила; чужие тома.

РЕЖИМЫ. По умолчанию — сухой: список «уберу» с причинами и сумма по правилам. `--apply` удаляет ТОЛЬКО по правилам с
`approved: true` (по умолчанию все false — включает владелец), перед удалением каждый кандидат проверяется заново.
`--digest` — строка `DIGEST:диск-уборка …` для ночной сводки (шаг disk_clean в refresh_daily.sh, без --apply);
темп и прогноз — из истории `free.tsv` в log_dir; место кончится раньше forecast_warn_days — `WARN:disk_forecast:`.
`--report` — размеры областей и запись за 7/14 суток (долго: обход дисков, ночью не зовётся).
  ~/venvs/scout/bin/python tools/ops/disk_clean.py                 # сухой прогон
  ~/venvs/scout/bin/python tools/ops/disk_clean.py --digest        # то же + строка сводки
  ~/venvs/scout/bin/python tools/ops/disk_clean.py --only worktrees,bench_cache
  ~/venvs/scout/bin/python tools/ops/disk_clean.py --report
  python -m pytest tools/ops/tests/test_disk_clean.py -q            # тесты на временной папке
Переопределения: DISK_CLEAN_HOME (вместо ~), DISK_CLEAN_RULES (файл правил)."""
import bisect
import collections
import datetime
import fnmatch
import glob
import gzip
import hashlib
import importlib.util
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
GB = 1024 ** 3
FORBIDDEN = ('.memory_bank', '_secrets')

_spec = importlib.util.spec_from_file_location('disk_keeper', os.path.join(HERE, 'disk-keeper.py'))
DK = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(DK)          # du (жёсткие ссылки — честно), newest_after: тот же счёт, что у первого круга
du = DK.du


def home():
    return os.environ.get('DISK_CLEAN_HOME') or os.path.expanduser('~')


def rules_path():
    return os.environ.get('DISK_CLEAN_RULES') or os.path.join(REPO, 'tools', 'scout', 'rules', 'dev-disk-clean.json')


def expand(p):
    return os.path.join(home(), p[2:]) if p.startswith('~/') else p


def forbidden(p):
    """Звено пути из запретного списка (банк памяти, секреты, .env*) — такой путь не удаляется ни при каком правиле."""
    return any(x in FORBIDDEN or x.startswith('.env') for x in os.path.realpath(p).split(os.sep))


def sh(cmd, timeout=120, inp=None):
    """→ (код, stdout). Не запустилось — (-1, текст ошибки)."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=inp)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError) as e:
        return -1, str(e)


def newest_mtime(path, skip=()):
    """Самое свежее время изменения в дереве (папки `skip` по имени не обходим); 0 — не прочли."""
    t = 0.0
    for dp, dn, fn in os.walk(path, followlinks=False):
        dn[:] = [d for d in dn if d not in skip]
        for n in [dp] + [os.path.join(dp, x) for x in fn]:
            try:
                t = max(t, os.lstat(n).st_mtime)
            except OSError:
                pass
    return t


def newest_touch(path):
    """Самое свежее из чтения и записи файлов (atime на relatime — с точностью до суток, для «не читали неделю» хватает).
    У папок — только запись: atime папки двигает любой обход (и этот же), иначе кэш никогда не стал бы «нетронутым»."""
    t = 0.0
    for dp, dn, fn in os.walk(path, followlinks=False):
        try:
            t = max(t, os.lstat(dp).st_mtime)
        except OSError:
            pass
        for x in fn:
            try:
                st = os.lstat(os.path.join(dp, x))
                t = max(t, st.st_mtime, st.st_atime)
            except OSError:
                pass
    return t


def proc_refs():
    """Что держат СВОИ процессы: (рабочие папки, строки команд и окружений). Чужие /proc не читаются — их и нет в наших папках."""
    cwds, texts = [], []
    for pid in os.listdir('/proc'):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        try:
            cwds.append(os.path.realpath(os.readlink(f'/proc/{pid}/cwd')))
        except OSError:
            pass
        for f in ('cmdline', 'environ'):
            try:
                texts.append(open(f'/proc/{pid}/{f}', 'rb').read().replace(b'\0', b' ').decode('utf-8', 'ignore'))
            except OSError:
                pass
    return cwds, texts


def busy(path, refs):
    rp = os.path.realpath(path)
    cwds, texts = refs
    return any(c == rp or c.startswith(rp + os.sep) for c in cwds) or any(rp in t or path in t for t in texts)


# ── правила: каждое → список кандидатов {rule, target, bytes, why, act} и список «оставлено» (target, причина) ──────────

def rule_worktree(R, refs, now):
    repo = expand(R['repo'])
    base = os.path.realpath(os.path.join(repo, R.get('dir', '.claude/worktrees')))
    keep = set(R.get('keep') or [])
    idle = float(R.get('idle_h', 48)) * 3600
    main = R.get('main', 'main')
    code, out = sh(['git', '-C', repo, 'worktree', 'list', '--porcelain'], timeout=60)
    if code != 0:
        return [], [(repo, f'git worktree list не прочитан ({code}) — правило пусто')]
    wts, cur = [], {}
    for line in out.split('\n') + ['']:
        if not line.strip():
            if cur:
                wts.append(cur)
            cur = {}
            continue
        k, _, v = line.partition(' ')
        cur[k] = v or True
    out_, kept = [], []
    for w in wts:
        p = w.get('worktree')
        if not isinstance(p, str) or os.path.dirname(os.path.realpath(p)) != base:
            continue          # основная копия и копии вне папки правила — не наши
        name = os.path.basename(p)
        why = None
        if name in keep:
            why = 'в списке keep'
        elif not os.path.isdir(p) or os.path.islink(p):
            why = 'папки нет (prunable) — git worktree prune, не удаление'
        elif w.get('locked'):
            why = 'locked'
        elif forbidden(p):
            why = 'запретный путь'
        if why is None:
            head = w.get('HEAD', '')
            c, _ = sh(['git', '-C', repo, 'merge-base', '--is-ancestor', head, main], timeout=60)
            if c != 0:
                # влита переносом (cherry-pick / rebase): каждый коммит ветки есть в main по содержимому — `git cherry` даёт только «-»
                c2, ch = sh(['git', '-C', repo, 'cherry', main, head], timeout=120)
                own = [x for x in ch.split('\n') if x.strip()]
                if c2 != 0 or not own or any(x.startswith('+') for x in own):
                    n = sum(1 for x in own if x.startswith('+'))
                    why = f'ветка не влита в {main}' + (f': {n} коммитов не в {main}' if n else '') + \
                          (f" ({w.get('branch', '').replace('refs/heads/', '')})" if w.get('branch') else '')
        links = []
        if why is None:
            c, st = sh(['git', '-C', p, 'status', '--porcelain', '--untracked-files=normal'], timeout=120)
            rest = []
            for x in st.splitlines():
                f = x[3:].rstrip('/')
                # ссылка node_modules → основная копия (.gitignore ловит только папку `node_modules/`, не ссылку) — не правка
                if x.startswith('?? ') and f in (R.get('untracked_links') or []) and os.path.islink(os.path.join(p, f)):
                    links.append(os.path.join(p, f))
                elif x.strip():
                    rest.append(x)
            if c != 0:
                why = 'git status не прочитан'
            elif rest:
                why = f'незакоммиченное: {len(rest)} строк git status'
        if why is None:
            age = now - newest_mtime(p, skip=('node_modules', '.next', '.git'))
            if age < idle:
                why = f'менялась {age / 3600:.0f} ч назад (порог {idle / 3600:.0f})'
        if why is None and busy(p, refs):
            why = 'в ней работает процесс'
        if why:
            kept.append((p, why))
            continue
        out_.append({'rule': R['id'], 'target': p, 'bytes': du(p), 'act': ['git-wt', repo, p] + links,
                     'why': f"влита в {main}, чистая, без изменений {(now - newest_mtime(p, skip=('node_modules', '.next', '.git'))) / 86400:.1f} сут"})
    return out_, kept


def rule_cache_dirs(R, refs, now):
    idle = float(R.get('idle_days', 7)) * 86400
    out, kept = [], []
    for g in R['globs']:
        for p in sorted(glob.glob(expand(g))):
            if not os.path.isdir(p) or os.path.islink(p) or forbidden(p):
                continue
            age = now - newest_touch(p)
            if age < idle:
                kept.append((p, f'читали или писали {age / 86400:.1f} сут назад (порог {idle / 86400:.0f})'))
            elif busy(p, refs):
                kept.append((p, 'держит процесс'))
            else:
                out.append({'rule': R['id'], 'target': p, 'bytes': du(p), 'act': ['rmtree', p],
                            'why': f'кэш без обращений {age / 86400:.0f} сут'})
    return out, kept


GEN_RE = re.compile(r'([\w.-]+)/([0-9a-f]{8,})(?:/|$)')


def db_values(sqls):
    """Значения из DEV-базы по списку запросов; None — база не ответила (тогда правило не даёт ничего)."""
    vals = []
    for q in sqls:
        c, out = sh(['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-t', '-A',
                     '-v', 'ON_ERROR_STOP=1'], timeout=300, inp=q.rstrip(';') + ';')
        if c != 0:
            return None
        vals += [x for x in out.split('\n') if x.strip()]
    return vals


def gen_refs(root, texts):
    """Пары (товар, поколение), названные в текстах путём `<root>/<товар>/<поколение>`."""
    root = root.rstrip('/') + '/'
    refs = set()
    for t in texts:
        for chunk in t.split(root)[1:]:
            m = GEN_RE.match(chunk)
            if m:
                refs.add((m.group(1), m.group(2)))
    return refs


def rule_mesh_generations(R, refs, now, db=db_values):
    root = expand(R['root'])
    if not os.path.isdir(root):
        return [], [(root, 'нет папки')]
    vals = db(R.get('refs_sql') or [])
    keep_sku = db(R.get('keep_sku_sql') or [])
    if vals is None or keep_sku is None:
        return [], [(root, 'база DEV не ответила — старые поколения не считаю (WARN)')]
    texts = list(vals)
    files = [expand(f) for f in R.get('refs_files') or []]
    for g in R.get('refs_newest') or []:
        c = sorted(glob.glob(expand(g)), key=lambda x: os.path.getmtime(x))
        files += c[-1:]
    for f in files:
        try:
            texts.append(open(f, encoding='utf-8', errors='ignore').read())
        except OSError:
            return [], [(f, 'файл ссылок не прочитан — старые поколения не считаю (WARN)')]
    named = gen_refs(root, texts)
    keep_sku = {s.replace(':', '_') for s in keep_sku} | set(keep_sku)
    min_age = float(R.get('min_age_days', 14)) * 86400
    heavy = R.get('heavy') or ['*.glb']
    markers = R.get('keep_markers') or []
    out, kept = [], []
    for sku in sorted(os.listdir(root)):
        sd = os.path.join(root, sku)
        if not os.path.isdir(sd) or os.path.islink(sd):
            continue
        gens = [g for g in os.listdir(sd) if os.path.isdir(os.path.join(sd, g)) and not os.path.islink(os.path.join(sd, g))]
        if len(gens) < 2:
            continue      # единственное поколение товара — его и показываем
        def mf(g):
            try:
                return os.path.getmtime(os.path.join(sd, g, 'manifest.json'))
            except OSError:
                return 0.0
        newest = max(gens, key=mf)
        for g in gens:
            gd = os.path.join(sd, g)
            why = None
            if g == newest:
                why = 'самое свежее поколение товара'
            elif (sku, g) in named:
                why = 'на него указывает база / реестр / галерея'
            elif sku in keep_sku:
                why = 'товар в очереди переделки'
            elif any(os.path.exists(os.path.join(gd, m)) for m in markers):
                why = 'есть запись починки'
            elif now - newest_mtime(gd) < min_age:
                why = 'моложе срока'
            if why:
                if why != 'самое свежее поколение товара':
                    kept.append((gd, why))
                continue
            fs = [os.path.join(gd, f) for f in sorted(os.listdir(gd))
                  if any(fnmatch.fnmatch(f, h) for h in heavy) and os.path.isfile(os.path.join(gd, f))
                  and not os.path.islink(os.path.join(gd, f))]
            size = sum(du(f) for f in fs)
            if fs and size:
                out.append({'rule': R['id'], 'target': gd, 'bytes': size, 'act': ['rmfiles', gd] + fs,
                            'why': f'старое поколение ({len(gens)} у товара), ни одной ссылки; уйдут {", ".join(os.path.basename(f) for f in fs)}'})
    return out, kept


def docker_volume_sizes():
    c, out = sh(['docker', 'system', 'df', '-v'], timeout=600)
    sizes, on = {}, False
    if c != 0:
        return None
    units = {'B': 1, 'kB': 1e3, 'KB': 1e3, 'MB': 1e6, 'GB': 1e9, 'TB': 1e12}
    for line in out.split('\n'):
        if line.startswith('VOLUME NAME'):
            on = True
            continue
        if on and (not line.strip() or line.startswith('Build cache')):
            if sizes:
                break
            continue
        if on:
            parts = line.split()
            m = re.match(r'^([\d.]+)([kKMGT]?B)$', parts[-1]) if len(parts) >= 3 else None
            if m:
                sizes[parts[0]] = int(float(m.group(1)) * units[m.group(2)])
    return sizes


def probe_volumes(names, markers, image):
    """Чей том: одноразовый контейнер монтирует тома ТОЛЬКО на чтение, без сети. → {том: 'наш' | 'pg17 без наших маркеров' | 'не postgres'}.
    Ищем маркеры в каталоге (base/*/1259 = pg_class) И в журнале WAL: короткоживущий стенд гасят до контрольной точки —
    его таблицы и строки есть только в pg_wal (10.11: висячие тома стендов — пустой каталог, а в WAL «flat215», «112923»)."""
    res = {}
    for i in range(0, len(names), 40):
        part = names[i:i + 40]
        cmd = ['docker', 'run', '--rm', '--network', 'none', '--entrypoint', 'sh']
        for j, n in enumerate(part):
            cmd += ['-v', f'{n}:/v/{j}:ro']
        pat = '|'.join(re.escape(m) for m in markers)
        script = ('for d in /v/*; do i=${d#/v/}; if [ -f $d/PG_VERSION ]; then '
                  f'if cat $d/base/*/1259 $d/pg_wal/0* 2>/dev/null | grep -aqE "{pat}"; then echo "$i наш"; else echo "$i pg$(cat $d/PG_VERSION)-без-наших-маркеров"; fi; '
                  'else echo "$i не-postgres"; fi; done')
        c, out = sh(cmd + [image, '-c', script], timeout=600)
        if c != 0:
            continue
        for line in out.split('\n'):
            k, _, v = line.partition(' ')
            if k.isdigit() and int(k) < len(part):
                res[part[int(k)]] = v.replace('-', ' ')
    return res


def rule_docker_volumes(R, refs, now, docker=None):
    d = docker or {}
    c, out = d.get('ls') or sh(['docker', 'volume', 'ls', '-q', '-f', 'dangling=true'], timeout=120)
    if c != 0:
        return [], [('docker', 'docker volume ls не прочитан')]
    names = [x for x in out.split() if x]
    if not names:
        return [], []
    sizes = d['sizes'] if 'sizes' in d else docker_volume_sizes()
    created = d.get('created')
    if created is None:
        created = {}
        c, out = sh(['docker', 'volume', 'inspect', '-f', '{{.Name}} {{.CreatedAt}}'] + names, timeout=120)
        for line in out.split('\n') if c == 0 else []:
            n, _, t = line.partition(' ')
            try:
                created[n] = datetime.datetime.strptime(t.strip()[:19], '%Y-%m-%dT%H:%M:%S').replace(
                    tzinfo=datetime.timezone.utc).timestamp()
            except ValueError:
                pass
    if 'owner' in d:
        owner = d['owner']
    else:
        # висячий том никто не пишет — ответ пробы держим в кэше (иначе каждую ночь читать ~3 ГБ WAL); маркеры сменились — заново
        cp = os.path.join(expand(R.get('cache_dir') or '~/remlab-logs/disk-clean'), 'volume-owner.json')
        key = 'v2|' + '|'.join(R.get('markers') or [])
        try:
            cache = json.load(open(cp, encoding='utf-8'))
            cache = cache.get('v', {}) if cache.get('markers') == key else {}
        except (OSError, ValueError):
            cache = {}
        todo = [n for n in names if n not in cache]
        if todo:
            cache.update(probe_volumes(todo, R.get('markers') or [], R.get('probe_image', 'alpine:3')))
            try:
                os.makedirs(os.path.dirname(cp), exist_ok=True)
                json.dump({'markers': key, 'v': {n: cache[n] for n in names if n in cache}}, open(cp + '.tmp', 'w', encoding='utf-8'),
                          ensure_ascii=False)
                os.replace(cp + '.tmp', cp)
            except OSError:
                pass
        owner = cache
    min_age = float(R.get('min_age_days', 7)) * 86400
    out_, kept = [], []
    for n in names:
        who = owner.get(n, 'не проверен')
        age = now - created.get(n, now)
        size = (sizes or {}).get(n, 0)
        if who != 'наш':
            kept.append((f'том {n[:12]}', f'{who}, {size / 1e9:.2f} ГБ — не наш или не понятно чей, не трогаю'))
        elif age < min_age:
            kept.append((f'том {n[:12]}', f'наш, создан {age / 86400:.1f} сут назад (порог {min_age / 86400:.0f})'))
        else:
            out_.append({'rule': R['id'], 'target': f'том {n}', 'bytes': size, 'act': ['docker-vol', n],
                         'why': f'висячий, в нём наши таблицы, создан {age / 86400:.0f} сут назад'})
    return out_, kept


def rule_docker_containers(R, refs, now, docker=None):
    d = docker or {}
    c, out = d.get('ps') or sh(['docker', 'ps', '-a', '--format', '{{.Names}}\t{{.State}}'], timeout=120)
    if c != 0:
        return [], [('docker', 'docker ps не прочитан')]
    rx = re.compile(R['name_re'])
    never = set(R.get('never') or [])
    lim = float(R.get('exited_days', 7)) * 86400
    out_, kept = [], []
    for line in out.split('\n'):
        name, _, state = line.partition('\t')
        if not name or not rx.match(name):
            continue
        if name in never:
            kept.append((f'контейнер {name}', 'в списке never'))
            continue
        if state.strip() != 'exited':
            kept.append((f'контейнер {name}', f'состояние {state.strip()}'))
            continue
        fin = (d.get('finished') or {}).get(name)
        if fin is None:
            c2, t = sh(['docker', 'inspect', '-f', '{{.State.FinishedAt}}', name], timeout=60)
            try:
                fin = datetime.datetime.strptime(t.strip()[:19], '%Y-%m-%dT%H:%M:%S').replace(
                    tzinfo=datetime.timezone.utc).timestamp() if c2 == 0 else now
            except ValueError:
                fin = now
        if now - fin < lim:
            kept.append((f'контейнер {name}', f'остановлен {(now - fin) / 86400:.1f} сут назад (порог {lim / 86400:.0f})'))
            continue
        out_.append({'rule': R['id'], 'target': f'контейнер {name}', 'bytes': 0, 'act': ['docker-ctr', name],
                     'why': f'стенд БД остановлен {(now - fin) / 86400:.0f} сут; место вернётся, когда уйдёт его том (pg_volumes)'})
    return out_, kept


# ── согласованный список файлов (kind spisok) ────────────────────────────────────────────────────────────────────

GONE = 'файла уже нет'


def open_files():
    """Файлы, открытые СВОИМИ процессами (/proc/*/fd; чужие не читаются)."""
    held = set()
    for pid in os.listdir('/proc'):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        try:
            fds = os.listdir(f'/proc/{pid}/fd')
        except OSError:
            continue
        for fd in fds:
            try:
                held.add(os.readlink(f'/proc/{pid}/fd/{fd}'))
            except OSError:
                pass
    return held


def receiver_kits():
    """Комплекты, лежащие на приёмнике мешей («<товар>/<поколение>»): тот же опрос, что у прополки болванок. None — не ответил.
    Пока комплект там, убирать из местной копии нельзя ничего: drain.sh и receiver_purge.py сравнивают объёмы папок."""
    spec = importlib.util.spec_from_file_location('prune_shapes', os.path.join(REPO, 'tools', 'scout', 'salad', 'prune_shapes.py'))
    PS = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(PS)
    return PS.parse_sink(PS.sink_probe())


PAIR = re.compile(r'(?<![\w.-])(?=([\w.-]+)/([\w.-]+))')      # каждая соседняя пара «папка/имя» в тексте
SIMPLE_KEY = re.compile(r'[\w.-]+/[\w.-]+')
_OPEN = [0.0, frozenset()]                                    # (когда снят, что открыто) — для open_every_s


def open_files_recent(every):
    """Открытые файлы со снимком не старше `every` секунд; 0 — снимок заново на каждый вызов."""
    if not every or time.monotonic() - _OPEN[0] >= every:
        _OPEN[0], _OPEN[1] = time.monotonic(), open_files()
    return _OPEN[1]


def named_keys(keys, text):
    """Какие из ключей «папка/имя» названы в тексте. Один проход по тексту при любом числе файлов списка (T-20261207-19:
    общее выражение из всех имён на сотнях тысяч файлов не кончалось); имена с прочими знаками ищутся подстрокой."""
    simple = {k for k in keys if SIMPLE_KEY.fullmatch(k)}
    found = set()
    for a, b in PAIR.findall(text):
        found.update(k for k in (f'{a}/{b}', f'{a}/{b.rstrip(".")}') if k in simple)
    found.update(k for k in keys - simple if k in text)
    return found


def listed_problem(path, length, mtime, roots, idle=0):
    """Почему файл списка нельзя удалить, глядя на сам файл; None — можно. idle — сколько секунд его не должны были читать."""
    if not os.path.isabs(path) or os.path.normpath(path) != path:
        return 'путь не в нормальном виде'
    root = next((r for r in roots if path.startswith(r.rstrip(os.sep) + os.sep)), None)
    if root is None:
        return 'вне корней правила'
    if forbidden(path):
        return 'запретный путь'
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return GONE
    except OSError:
        return 'файл не читается'
    if stat.S_ISLNK(st.st_mode):
        return 'это ссылка'
    if not stat.S_ISREG(st.st_mode):
        return 'не обычный файл'
    if os.path.realpath(path) != os.path.join(os.path.realpath(root), os.path.relpath(path, root)):
        return 'в пути есть ссылка на другое место'
    if st.st_nlink > 1:
        return 'есть жёсткая ссылка (второй путь к тому же файлу)'
    if st.st_size != length or int(st.st_mtime) != mtime:
        return 'изменился после составления списка'
    if idle and time.time() - st.st_atime < idle:
        return 'его недавно читали'
    return None


def rule_spisok(R, refs, now, db=db_values, held=None, sink=receiver_kits):
    """Только файлы из согласованного tsv (путь · байт на диске · длина · mtime · почему), каждый проверяется заново.
    Любое сомнение в источниках (список с другим sha256 или не прочитан, база молчит или пуста, реестр не прочитан,
    приёмник не ответил, источники ссылок не заданы) — правило не даёт НИЧЕГО."""
    lp = expand(R['list'])
    try:
        raw = open(lp, 'rb').read()
        if hashlib.sha256(raw).hexdigest() != R.get('sha256'):
            return [], [(lp, 'список не тот, что согласован (sha256 не совпал) — ничего не удаляю (WARN)')]
        if lp.endswith('.gz'):                                 # большой список лежит в репозитории сжатым
            raw = gzip.decompress(raw)
        rows = [(c[0], int(c[2]), int(c[3])) for c in (x.split('\t') for x in raw.decode('utf-8').split('\n')[1:] if x)]
        deny = re.compile(R['never_re']) if R.get('never_re') else None
    except (OSError, EOFError, ValueError, IndexError, zlib.error, re.error):
        return [], [(lp, 'список не прочитан — ничего не удаляю (WARN)')]
    if not (R.get('refs_sql') or R.get('refs_files')):
        return [], [(lp, 'в правиле не заданы источники ссылок — ничего не удаляю (WARN)')]
    vals = db(R.get('refs_sql') or [])
    if vals is None or (R.get('refs_sql') and not vals):
        return [], [(lp, 'база DEV не ответила или вернула пусто — ничего не удаляю (WARN)')]
    kits = sink() if R.get('receiver_kits') else set()
    if kits is None:
        return [], [(lp, 'приёмник мешей не опрошен — ничего не удаляю (WARN)')]
    idle = float(R.get('idle_days') or 0) * 86400
    files = [expand(f) for f in R.get('refs_files') or []]
    for g in R.get('refs_newest') or []:
        c = sorted(glob.glob(expand(g)), key=os.path.getmtime)
        if not c:
            return [], [(expand(g), 'файл ссылок не найден — ничего не удаляю (WARN)')]
        files.append(c[-1])
    # ссылка на файл — «<его папка>/<имя>» в значении базы или в реестре
    keys = {'/'.join(p.split(os.sep)[-2:]) for p, _, _ in rows}
    named = {}
    for src, f in [('база', None)] + [(os.path.basename(f), f) for f in files]:
        try:
            text = '\n'.join(vals) if f is None else open(f, encoding='utf-8', errors='ignore').read()
        except OSError:
            return [], [(f, 'файл ссылок не прочитан — ничего не удаляю (WARN)')]
        for key in named_keys(keys, text):
            named.setdefault(key, src)
    roots = [expand(r) for r in R['roots']]
    held = open_files() if held is None else held
    cwds, texts = refs
    texts = [t for t in texts if any(r in t for r in roots)]
    out, kept, gone = [], [], 0
    for path, length, mtime in rows:
        why = listed_problem(path, length, mtime, roots, idle)
        if why == GONE:
            gone += 1
            continue
        if why is None:
            real = os.path.realpath(path)
            key = '/'.join(path.split(os.sep)[-2:])
            if deny and deny.search(path):
                why = 'запрещён правилом (never_re)'
            elif '/'.join(path.split(os.sep)[-3:-1]) in kits:
                why = 'комплект ещё на приёмнике'
            elif key in named:
                why = f'на него есть ссылка: {named[key]}'
            elif real in held:
                why = 'открыт процессом'
            elif os.path.dirname(real) in cwds or any(path in t for t in texts):
                why = 'с ним или в его папке работает процесс'
        if why:
            kept.append((path, why))
            continue
        out.append({'rule': R['id'], 'target': path, 'bytes': du(path),
                    'act': ['rmlisted', path, length, mtime, roots, idle, float(R.get('open_every_s') or 0)],
                    'why': 'в согласованном списке, перепроверен', 'quiet': True})
    if gone:
        kept.append((lp, f'{GONE}: {gone} из списка'))
    return out, kept


def remove_listed(act, rules, rule_id):
    """Один файл списка: проверка перед самым удалением и строка в журнал удалённого (сперва запись, потом удаление)."""
    path, length, mtime, roots, idle = act[1:6]
    every = act[6] if len(act) > 6 else 0
    why = listed_problem(path, length, mtime, roots, idle)
    if why is None and os.path.realpath(path) in open_files_recent(every):
        why = 'открыт процессом'
    if why:
        return 0, f'{path}: {why}'
    log_dir = expand(rules.get('log_dir', '~/remlab-logs/disk-clean'))
    size = du(path)
    try:
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, 'spisok-udaleno.tsv'), 'a', encoding='utf-8') as j:
            stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
            tail = '\t'.join((rule_id, path, str(size), str(length))) + '\n'
            j.write(f'{stamp}\tудаляю\t{tail}')
            j.flush()
            try:
                os.remove(path)
            except OSError:
                j.write(f'{stamp}\tНЕ УДАЛЁН\t{tail}')
                raise
    except OSError as e:
        return 0, f'{path}: {e}'
    return size, None


# ── старые папки прогонов — без ручных списков (kind run_dirs, T-20261207-20; владелец TG 4097/4121) ─────────────

PROMPT_NAME = re.compile(r'(?i)(prompt|promt|zadanie|zadaniya|dopiska|^vopros|^otvet|^brief|astra)')    # что считать промптом — как у разовой копии T-20261207-19
PROMPT_DIR = re.compile(r'(?i)^(prompts?|prompty|promty)$')
PROMPT_SKIP_DIR = {'node_modules', 'site-packages', '.git', '__pycache__', 'venv', '.venv', 'dist-packages', 'prompty-arhiv', '.next'}
NOT_TEXT = ('.png', '.jpg', '.jpeg', '.webp', '.gif', '.pdf', '.so', '.pyc', '.glb', '.obj', '.pth', '.pt', '.onnx', '.bin', '.safetensors',
            '.zip', '.gz', '.tar', '.zst', '.mp4', '.npy', '.npz')


MODEL_OR_ARCHIVE = ('.glb', '.gltf', '.obj', '.ply', '.fbx', '.stl', '.blend', '.usdz', '.tar', '.tgz', '.zip', '.zst', '.7z', '.xz', '.bz2', '.gz')


MODEL_FILES = ('.glb', '.gltf', '.obj', '.ply', '.fbx', '.stl', '.blend', '.usdz')
DB_DUMP = re.compile(r'(?i)(\.(sql\.(gz|zst|xz)|pgdump)|^(db|pg|remlab)[\w.-]*\.dump)$')
ENV_COPY = re.compile(r'(?i)(^|[-_.])env\.bak')


def model_index(dirs):
    """Оригиналы, копии которых тоже не удаляются (never_copies_of): размер → файлы моделей. None — каталог не прочитан или пуст."""
    by = collections.defaultdict(list)
    for d in dirs:
        found = 0
        for dp, dn, fn in os.walk(expand(d), followlinks=False):
            for f in fn:
                p = os.path.join(dp, f)
                if f.lower().endswith(MODEL_FILES) and not os.path.islink(p):
                    by[os.path.getsize(p)].append(p)
                    found += 1
        if not found:
            return None
    return by


def copy_of_protected(path, index, hashes):
    """Файл модели внутри папки, побайтно равный защищённому оригиналу (имя любое); None — таких нет."""
    for dp, dn, fn in os.walk(path, followlinks=False):
        for f in fn:
            p = os.path.join(dp, f)
            if not f.lower().endswith(MODEL_FILES) or os.path.islink(p):
                continue
            same_size = index.get(os.path.getsize(p))
            if same_size:
                h = sha256_file(p)
                for q in same_size:
                    if q not in hashes:
                        hashes[q] = sha256_file(q)
                    if hashes[q] == h:
                        return p
    return None


def cron_text():
    """Расписания этой машины (crontab и свои службы systemd) — тоже ссылки на папки. None — не прочитаны."""
    c, out = sh(['crontab', '-l'], timeout=60)
    if c not in (0, 1):                                       # 1 — «нет crontab», это ответ
        return None
    parts = [out if c == 0 else '']
    for f in glob.glob(os.path.join(os.path.expanduser('~'), '.config', 'systemd', 'user', '*')):
        if f.endswith(('.service', '.timer')):
            try:
                parts.append(open(f, encoding='utf-8', errors='ignore').read())
            except OSError:
                return None
    return '\n'.join(parts)


def ref_sources(R, cron):
    """Тексты, ссылка из которых держит папку: отслеживаемые файлы репозитория (кроме ref_skip_re — доки и списки самой уборки) и расписания.
    → [(откуда, текст)] или None (репозиторий или расписания не прочитаны — тогда правило не даёт ничего)."""
    repo = expand(R['repo'])
    c, out = sh(['git', '-C', repo, 'ls-files', '-z'], timeout=300)
    if c != 0 or not out or cron is None:
        return None
    skip = re.compile(R['ref_skip_re'])
    texts = [('расписание (crontab / systemd)', cron)]
    for f in out.split('\0'):
        if not f or skip.search(f):
            continue
        p = os.path.join(repo, f)
        try:
            if os.path.islink(p) or os.path.getsize(p) > float(R.get('ref_file_max_mb', 3)) * 1e6:
                continue
            texts.append((f, open(p, 'rb').read().decode('utf-8')))
        except (OSError, UnicodeDecodeError):
            continue                                          # удалён в рабочей копии или не текст
    return texts


def referenced(rel, sources):
    """Кто ссылается на папку `rel` как на ПУТЬ: «remlab-logs/<rel>», «…/<rel>», «'<rel>'». Номер задачи в тексте комментария
    без пути ссылкой не считается (иначе номера в пояснениях держали бы почти все папки). → имя источника или None."""
    rx = re.compile(r'''(?:remlab-logs(?:-arhiv)?/|['"/])''' + re.escape(rel) + r'(?![\w+-]|\.\w)')
    return next((name for name, text in sources if rel in text and rx.search(text)), None)


def kept_by_list(root, rel, keep):
    """Папка в списке «оставить»: она сама или её родитель названы (маска), либо внутри неё лежит названное."""
    parts = rel.split('/')
    for k in keep:
        n = k.count('/') + 1
        if n <= len(parts) and fnmatch.fnmatchcase('/'.join(parts[:n]), k):
            return k
        if n > len(parts) and fnmatch.fnmatchcase(rel, '/'.join(k.split('/')[:len(parts)])) \
                and glob.glob(os.path.join(glob.escape(root), k)):
            return k
    return None


def git_copy_problem(d):
    """Почему git-копию в `d` убирать нельзя; None — чистая и ничего не потеряется. Ничего не пишет (--no-optional-locks)."""
    git = ['git', '--no-optional-locks', '-C', d]
    c, st = sh(git + ['status', '--porcelain', '--untracked-files=normal'], timeout=300)
    if c != 0:
        return 'git-копия: git status не прочитан'
    rest = [x for x in st.splitlines() if x.strip() and not (x.startswith('?? ') and os.path.islink(os.path.join(d, x[3:].rstrip('/'))))]
    if rest:
        return f'git-копия: незакоммиченное ({len(rest)} строк git status)'
    if os.path.isdir(os.path.join(d, '.git')):                # своё хранилище: вместе с папкой пропадут и невыложенные коммиты, и stash
        c, a = sh(git + ['log', '--branches', '--not', '--remotes', '-1', '--format=%h'], timeout=300)
        c2, b = sh(git + ['stash', 'list'], timeout=60)
        if c != 0 or c2 != 0 or a.strip() or b.strip():
            return 'git-копия: свой репозиторий с невыложенными коммитами или stash'
        return None
    c, gd = sh(git + ['rev-parse', '--absolute-git-dir'], timeout=60)
    if c != 0:
        return 'git-копия: хранилище не найдено'
    if os.path.exists(os.path.join(gd.strip(), 'locked')):
        return 'git-копия: locked'
    c, refs_ = sh(git + ['for-each-ref', '--contains', 'HEAD', '--count=1', 'refs/heads', 'refs/remotes'], timeout=120)
    if c != 0 or not refs_.strip():
        return 'git-копия: коммиты не лежат ни в одной ветке'
    return None


def inner_links(starts):
    """Все символические ссылки ВНУТРИ мест `starts` → [(цель realpath, где лежит ссылка)]. Ссылки прямо в корне уборки (имя папки →
    её перенос на HDD) сюда не попадают: обходится содержимое папок."""
    out = []
    for start in starts:
        for dp, dn, fn in os.walk(start, followlinks=False):
            for n in dn + fn:
                p = os.path.join(dp, n)
                if os.path.islink(p):
                    out.append((os.path.realpath(p), os.path.realpath(dp) + os.sep + n))
            dn[:] = [d for d in dn if d not in PROMPT_SKIP_DIR]
    return sorted(out)


def link_starts(R, keep):
    """Где искать ссылки: всё содержимое первого корня (быстрый диск), оставляемое на остальных и link_dirs правила."""
    starts = []
    for i, D in enumerate(R['roots']):
        root = expand(D['path'])
        if not os.path.isdir(root):
            continue
        if i == 0:
            starts += [e.path for e in os.scandir(root) if e.is_dir(follow_symlinks=False)]
        else:
            starts += [p for k in keep for p in glob.glob(os.path.join(glob.escape(root), k)) if os.path.isdir(p) and not os.path.islink(p)]
    return starts + [expand(d) for d in R.get('link_dirs') or [] if os.path.isdir(expand(d))]


def linked_from_outside(path, links):
    """Ссылка, лежащая вне папки и ведущая в неё (или на неё); None — таких нет."""
    real = os.path.realpath(path)
    i = bisect.bisect_left(links, (real,))
    while i < len(links) and links[i][0].startswith(real):
        target, src = links[i]
        if (target == real or target.startswith(real + os.sep)) and not src.startswith(real + os.sep):
            return src
        i += 1
    return None


def scan_run_dir(path, cutoff, deny):
    """Один обход папки-кандидата. → (почему оставить | None, git-копии внутри)."""
    try:
        top = os.lstat(path)
    except OSError:
        return 'не читается', []
    if top.st_mtime > cutoff:
        return 'свежая', []
    copies, errors = [], []
    for dp, dn, fn in os.walk(path, followlinks=False, onerror=errors.append):
        if '.git' in dn or '.git' in fn:
            copies.append(dp)
        for n in dn + fn:
            p = os.path.join(dp, n)
            try:
                st = os.lstat(p)
            except OSError:
                return 'не читается', []
            if st.st_mtime > cutoff:
                return 'свежая', []
            link = stat.S_ISLNK(st.st_mode)
            if not link and st.st_dev != top.st_dev:
                return 'внутри точка монтирования', []
            if deny.search(n) and (stat.S_ISDIR(st.st_mode) or n.lower().endswith(MODEL_OR_ARCHIVE)):
                return 'внутри Hunyuan или модели (never_re)', []
            if not link and (n == '_secrets' or ENV_COPY.search(n) or (n.startswith('.env') and not n.endswith(('.example', '.sample')))):
                return 'внутри секреты (.env / _secrets)', []
            if not link and DB_DUMP.search(n):
                return 'внутри дамп базы', []
            if not link and n == '.memory_bank' and not any(p.startswith(c + os.sep) for c in copies):
                return 'внутри банк памяти вне git', []
    if errors:
        return 'не читается', []
    return None, copies


def prompt_files(path):
    for dp, dn, fn in os.walk(path, followlinks=False):
        dn[:] = [d for d in dn if d not in PROMPT_SKIP_DIR]
        in_prompts = any(PROMPT_DIR.match(x) for x in os.path.relpath(dp, path).split(os.sep))
        for f in fn:
            if (in_prompts or PROMPT_NAME.search(f) or f.endswith('.prompt')) and not f.lower().endswith(NOT_TEXT):
                p = os.path.join(dp, f)
                if os.path.isfile(p) and not os.path.islink(p):
                    yield p


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def save_prompts(path, dest):
    """Все промпты папки — копией в `dest` с тем же путём; каждая копия сверяется по sha256. Любой сбой — исключение (тогда не удаляем).
    Уже лежит другой файл под тем же именем — новая копия получает хвост из sha256, прежняя не затирается."""
    n = 0
    for src in prompt_files(path):
        h = sha256_file(src)
        dst = os.path.join(dest, os.path.relpath(src, path))
        if os.path.exists(dst) and sha256_file(dst) != h:
            dst += '.' + h[:8]
        if not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        if sha256_file(dst) != h:
            raise OSError(f'копия промпта не сошлась: {src}')
        n += 1
    return n


def rule_run_dirs(R, refs, now, held=None, cron=cron_text):
    """Старые папки задач и прогонов: удаляются, если не в списке «оставить», на них нет ссылки-пути из кода и расписаний, в них не работает
    процесс, они старше срока своего диска и внутри нет git-копии с несохранённым, секретов и Hunyuan. Список «оставить», репозиторий или
    расписания не прочитаны — правило не даёт НИЧЕГО."""
    kp = R['keep_file']
    kp = expand(kp) if kp.startswith(('~/', '/')) else os.path.join(REPO, kp)
    try:
        keep = [k['path'].strip('/') for k in json.load(open(kp, encoding='utf-8'))['keep']]
        deny = re.compile(R['never_re'])
    except (OSError, ValueError, KeyError, TypeError, re.error):
        return [], [(kp, 'список «оставить» не прочитан — ничего не удаляю (WARN)')]
    if not keep:
        return [], [(kp, 'список «оставить» пуст — ничего не удаляю (WARN)')]
    sources = ref_sources(R, cron() if callable(cron) else cron)
    if sources is None:
        return [], [(expand(R['repo']), 'репозиторий или расписания не прочитаны — ничего не удаляю (WARN)')]
    held = open_files() if held is None else held
    links = inner_links(link_starts(R, keep))
    protected, hashes = model_index(R.get('never_copies_of') or []), {}
    if protected is None:
        return [], [(str(R['never_copies_of']), 'защищённые модели не прочитаны — ничего не удаляю (WARN)')]
    out, kept = [], []
    for D in R['roots']:
        root = expand(D['path'])
        if not os.path.isdir(root):
            kept.append((root, 'нет папки'))
            continue
        cutoff = now - float(D['idle_days']) * 86400
        found = {p for g in D['globs'] for p in glob.glob(os.path.join(glob.escape(root), g))}
        for p in sorted(found):
            if os.path.islink(p) or not os.path.isdir(p):
                continue
            rel = os.path.relpath(p, root).replace(os.sep, '/')
            why = None
            if forbidden(p):
                why = 'запретный путь'
            elif os.path.realpath(p) != os.path.join(os.path.realpath(root), rel):
                why = 'в пути есть ссылка на другое место'
            elif deny.search(p):
                why = 'Hunyuan или модели (never_re)'
            elif kept_by_list(root, rel, keep):
                why = f'в списке «оставить»: {kept_by_list(root, rel, keep)}'
            elif busy(p, refs) or any(h.startswith(os.path.realpath(p) + os.sep) for h in held):
                why = 'с ней работает процесс'
            copies = []
            if why is None:                                      # дешёвое раньше обхода папки
                src = referenced(rel, sources)
                why = f'ссылка из кода: {src}' if src else None
            if why is None:
                src = linked_from_outside(p, links)
                why = f'на неё ведёт символическая ссылка: {src}' if src else None
            if why is None:
                why, copies = scan_run_dir(p, cutoff, deny)
            if why is None:
                why = next((f'{w}: {os.path.relpath(d, p)}' for d in copies for w in [git_copy_problem(d)] if w), None)
            if why is None and protected:
                try:
                    same = copy_of_protected(p, protected, hashes)
                    why = f'внутри копия защищённой модели: {os.path.relpath(same, p)}' if same else None
                except OSError:
                    why = 'не читается'
            big = None
            if why is None:
                big = next((f for f in prompt_files(p) if os.path.getsize(f) > float(R.get('prompt_max_mb', 5)) * 1e6), None)
                why = f'крупный файл с именем промпта: {os.path.relpath(big, p)}' if big else None
            if why:
                kept.append((p, why))
                continue
            label = (D.get('label') or '') + rel
            out.append({'rule': R['id'], 'target': p, 'bytes': du(p), 'quiet': False,
                        'act': ['rmrun', p, os.path.join(expand(R['prompts_dir']), label), copies, cutoff],
                        'why': f"старше {float(D['idle_days']):.0f} сут, без ссылок из кода" + (f', git-копий {len(copies)} чистых' if copies else '')})
    return out, kept


def remove_run_dir(act, rules, rule_id, refs=None):
    """Одна папка прогона: проверка перед самым удалением → промпты в архив → git-копии штатно (`git worktree remove` без --force) → остальное."""
    path, dest, copies, cutoff = act[1:5]
    if forbidden(path) or os.path.islink(path) or not os.path.isdir(path):
        return 0, f'{path}: запретный путь, ссылка или папки уже нет'
    if DK.newest_after(path, cutoff):
        return 0, f'{path}: изменилась после проверки'
    if busy(path, proc_refs() if refs is None else refs):
        return 0, f'{path}: с ней работает процесс'
    for d in copies:
        why = git_copy_problem(d)
        if why:
            return 0, f'{d}: {why}'
    size = du(path)
    try:
        n = save_prompts(path, dest)
        log_dir = expand(rules.get('log_dir', '~/remlab-logs/disk-clean'))
        os.makedirs(log_dir, exist_ok=True)
        with open(os.path.join(log_dir, 'progony-udaleno.tsv'), 'a', encoding='utf-8') as j:       # сперва запись, потом удаление
            j.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}\t{rule_id}\t{path}\t{size}\tпромптов в архиве {n}\n")
    except OSError as e:
        return 0, f'{path}: промпты или журнал не записаны, не удаляю: {e}'
    for d in sorted(copies, key=len, reverse=True):          # вложенные раньше внешних
        if not os.path.isfile(os.path.join(d, '.git')):
            continue
        c, common = sh(['git', '-C', d, 'rev-parse', '--path-format=absolute', '--git-common-dir'], timeout=60)
        if c != 0:
            return 0, f'{d}: хранилище копии не найдено'
        c, st = sh(['git', '--no-optional-locks', '-C', d, 'status', '--porcelain'], timeout=300)
        for x in st.splitlines():                            # неотслеживаемые ссылки (node_modules → основная копия): снимается ссылка, не цель
            ln = os.path.join(d, x[3:].rstrip('/'))
            if x.startswith('?? ') and os.path.islink(ln):
                os.unlink(ln)
        c, out = sh(['git', '--git-dir', common.strip(), 'worktree', 'remove', d], timeout=600)
        if c != 0:
            return 0, f'{d}: git worktree remove не прошёл — оставлено'
    if os.path.isdir(path):
        errs = []
        shutil.rmtree(path, onerror=lambda f, x, e: errs.append(f'{x}: {e[1]}'))
        if errs:
            return size, f'{path}: {len(errs)} ошибок, первая {errs[0]}'
    return size, None


KINDS = {'run_dirs': rule_run_dirs, 'worktree': rule_worktree, 'cache_dirs': rule_cache_dirs, 'mesh_generations': rule_mesh_generations,
         'docker_volumes': rule_docker_volumes, 'docker_containers': rule_docker_containers, 'spisok': rule_spisok}


def reason_kind(why):
    """Причина отказа без подробностей — для счёта в итоговой строке."""
    head = why.split(': ')
    return (': '.join(head[:2]) if head[0] == 'git-копия' else head[0]).split(' (')[0]


def plan(rules, only=None, now=None, refs=None):
    now = now or time.time()
    refs = refs if refs is not None else proc_refs()
    items, kept = [], []
    for R in rules['rules']:
        if only and R['id'] not in only:
            continue
        a, b = KINDS[R['kind']](R, refs, now)
        items += a
        kept += [(R['id'], t, w) for t, w in b]
    return items, kept


def remove(item, rules):
    """Удалить одного кандидата. → (байт, ошибка|None). Ничего вне правил: запретный путь, ссылка — отказ."""
    act = item['act']
    kind = act[0]
    if kind == 'rmlisted':
        return remove_listed(act, rules, item['rule'])
    if kind == 'rmrun':
        return remove_run_dir(act, rules, item['rule'])
    if kind in ('rmtree', 'rmfiles', 'git-wt'):
        target = act[1] if kind != 'git-wt' else act[2]
        if forbidden(target) or os.path.islink(target):
            return 0, f'{target}: запретный путь или ссылка'
    if kind == 'git-wt':
        for ln in act[3:]:      # сперва ссылки node_modules (снимается ссылка, не то, куда она ведёт), иначе git скажет «untracked»
            if os.path.dirname(ln) != act[2] or not os.path.islink(ln):
                return 0, f'{ln}: не ссылка в корне копии — не трогаю'
            try:
                os.unlink(ln)
            except OSError as e:
                return 0, f'{ln}: {e}'
        c, out = sh(['git', '-C', act[1], 'worktree', 'remove', act[2]], timeout=300)   # без --force: грязную git не отдаст
        return (item['bytes'], None) if c == 0 else (0, f'{act[2]}: git worktree remove: {out.strip()[:150]}')
    if kind == 'rmtree':
        errs = []
        shutil.rmtree(act[1], onerror=lambda f, x, e: errs.append(f'{x}: {e[1]}'))
        return item['bytes'], (f'{act[1]}: {len(errs)} ошибок, первая {errs[0]}' if errs else None)
    if kind == 'rmfiles':
        freed = 0
        for f in act[2:]:
            if os.path.dirname(f) != act[1] or os.path.islink(f):
                return freed, f'{f}: вне папки поколения'
            s = du(f)
            try:
                os.remove(f)
                freed += s
            except OSError as e:
                return freed, f'{f}: {e}'
        return freed, None
    if kind == 'docker-vol':
        c, out = sh(['docker', 'volume', 'rm', act[1]], timeout=120)
        return (item['bytes'], None) if c == 0 else (0, f'том {act[1][:12]}: {out.strip()[:150]}')
    if kind == 'docker-ctr':
        c, out = sh(['docker', 'rm', act[1]], timeout=120)       # без -v: том станет висячим и уйдёт следующим шагом
        return (0, None) if c == 0 else (0, f'контейнер {act[1]}: {out.strip()[:150]}')
    return 0, f'неизвестное действие {kind}'


# ── история места, темп, прогноз ──────────────────────────────────────────────────────────────────────────────────

def history(log_dir, free, cand, now, write=True):
    """Дописать (время, свободно, кандидаты) в free.tsv и вернуть темп ГБ/сутки по записи ~сутки назад (None — истории мало)."""
    p = os.path.join(log_dir, 'free.tsv')
    rows = []
    try:
        for line in open(p, encoding='utf-8'):
            a = line.split('\t')
            if len(a) >= 2:
                rows.append((float(a[0]), float(a[1])))
    except (OSError, ValueError):
        pass
    if write:
        with open(p, 'a', encoding='utf-8') as f:
            f.write(f'{now:.0f}\t{free:.0f}\t{cand:.0f}\n')
    old = [r for r in rows if 20 * 3600 <= now - r[0] <= 8 * 86400]
    if not old:
        return None
    t0, f0 = min(old, key=lambda r: abs(now - r[0] - 86400))
    return (f0 - free) / GB / ((now - t0) / 86400)     # плюс — место уходит


def write_log(log_dir, keep, lines, now):
    os.makedirs(log_dir, exist_ok=True)
    stamp = time.strftime('%Y-%m-%d_%H%M%S', time.gmtime(now))
    with open(os.path.join(log_dir, f'{stamp}.log'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    logs = sorted(x for x in os.listdir(log_dir) if re.match(r'^\d{4}-\d\d-\d\d_\d{6}\.log$', x))
    for x in logs[:-keep] if keep > 0 else []:     # свой журнал — только свои файлы по маске
        try:
            os.remove(os.path.join(log_dir, x))
        except OSError:
            pass


# ── отчёт по областям ─────────────────────────────────────────────────────────────────────────────────────────────

def area_stats(path, now):
    """(байт на диске, записано за 7 сут, за 14 сут) — живые файлы, жёсткие ссылки один раз."""
    tot = d7 = d14 = 0
    seen = set()
    for dp, dn, fn in os.walk(path, followlinks=False):
        for n in fn:
            try:
                st = os.lstat(os.path.join(dp, n))
            except OSError:
                continue
            if st.st_nlink > 1:
                k = (st.st_dev, st.st_ino)
                if k in seen:
                    continue
                seen.add(k)
            b = st.st_blocks * 512
            tot += b
            age = now - st.st_mtime
            d7 += b if age < 7 * 86400 else 0
            d14 += b if age < 14 * 86400 else 0
    return tot, d7, d14


def report(rules, now):
    print('ОБЛАСТИ (ГБ: на диске · записано за 7 сут · за 14 сут):')
    for A in rules.get('report_areas') or []:
        p = expand(A['path'])
        if not os.path.isdir(p):
            continue
        if A.get('foreign'):
            c, out = sh(['nice', '-n', '15', 'ionice', '-c3', 'du', '-sx', '--block-size=1', p], timeout=1800)
            size = int(out.split()[0]) if c == 0 and out.split() and out.split()[0].isdigit() else 0
            print(f"  {A['path']:<28} {size / GB:6.1f}      —      —   {A['owner']} (чужой проект: только размер)")
            continue
        tot, d7, d14 = area_stats(p, now)
        print(f"  {A['path']:<28} {tot / GB:6.1f} {d7 / GB:6.1f} {d14 / GB:6.1f}   {A['owner']}")
    c, out = sh(['docker', 'system', 'df'], timeout=600)
    if c == 0:
        print('DOCKER:\n' + '\n'.join('  ' + x for x in out.strip().split('\n')))


def main(argv):
    rules = json.load(open(rules_path(), encoding='utf-8'))
    now = time.time()
    if '--report' in argv:
        report(rules, now)
        return 0
    apply = '--apply' in argv
    only = None
    if '--only' in argv:
        only = set(argv[argv.index('--only') + 1].split(','))
    items, kept = plan(rules, only, now)
    approved = {R['id'] for R in rules['rules'] if R.get('approved')}
    lines, by, quiet = [], {}, set()          # quiet — тысячи строк по файлам списка: в журнал, на экран только с --verbose
    for it in sorted(items, key=lambda x: (x['rule'], -x['bytes'])):
        ok = it['rule'] in approved
        lines.append(f"{'удаляю' if apply and ok else 'уберу'} [{it['rule']}{'' if ok else ', ждёт одобрения'}]: {it['target']} — "
                     f"{it['bytes'] / 2 ** 20:.0f} МБ ({it['why']})")
        if it.get('quiet'):
            quiet.add(lines[-1])
        by[it['rule']] = by.get(it['rule'], 0) + it['bytes']
    for rid, t, w in kept:
        lines.append(f'оставлено [{rid}]: {t} — {w}')
    listed = [R['id'] for R in rules['rules'] if R['kind'] == 'spisok' and (not only or R['id'] in only)]
    for rid in listed:
        mine = [it for it in items if it['rule'] == rid]
        refused = collections.Counter(w for r, t, w in kept if r == rid and not w.startswith(GONE))
        gone = ''.join(f'; {w}' for r, t, w in kept if r == rid and w.startswith(GONE))
        lines.append(f"список [{rid}]: после перепроверки к удалению {len(mine)} файлов, {by.get(rid, 0) / GB:.2f} ГБ; "
                     f"отказов {sum(refused.values())}" + ''.join(f'; {w} ×{n}' for w, n in refused.most_common()) + gone)
    for rid in [R['id'] for R in rules['rules'] if R['kind'] == 'run_dirs' and (not only or R['id'] in only)]:
        mine = [it for it in items if it['rule'] == rid]
        why = collections.Counter(reason_kind(w) for r, t, w in kept if r == rid)
        lines.append(f"прогоны [{rid}]: к удалению {len(mine)} папок, {by.get(rid, 0) / GB:.2f} ГБ; оставлено {sum(why.values())}"
                     + ''.join(f'; {w} ×{n}' for w, n in why.most_common()))
    warns = [f'WARN:disk_clean: {rid}: {w}' for rid, t, w in kept if '(WARN)' in w]
    freed, fails = 0, []
    done = collections.Counter()
    done_bytes = collections.Counter()
    if apply:
        again, _ = plan(rules, approved & (only or approved), time.time())   # заново: что изменилось, пока считали, — остаётся
        live = {(x['rule'], x['target']) for x in again}
        for it in items:
            if it['rule'] not in approved:
                continue
            if (it['rule'], it['target']) not in live:
                fails.append(f"{it['target']}: при повторной проверке уже не кандидат — оставлено")
                continue
            b, err = remove(it, rules)
            freed += b
            if err:
                fails.append(err)
            else:
                done[it['rule']] += 1
                done_bytes[it['rule']] += b
        for rid in listed:
            if rid in approved:
                lines.append(f'список [{rid}]: удалено {done[rid]} файлов, {done_bytes[rid] / GB:.2f} ГБ; журнал удалённого — '
                             f"{os.path.join(expand(rules.get('log_dir', '~/remlab-logs/disk-clean')), 'spisok-udaleno.tsv')}")
    for f in fails:
        lines.append(f'не удалено: {f}')
    total = sum(by.values())
    free = shutil.disk_usage(home()).free
    log_dir = expand(rules.get('log_dir', '~/remlab-logs/disk-clean'))
    os.makedirs(log_dir, exist_ok=True)
    rate = history(log_dir, free, total, now)
    parts = ', '.join(f'{k} {v / GB:.1f}' for k, v in sorted(by.items(), key=lambda x: -x[1]))
    tempo = ''
    if rate is not None:
        tempo = f', за сутки {"−" if rate > 0 else "+"}{abs(rate):.0f} ГБ'
        if rate > 0.5:
            days = free / GB / rate
            tempo += f' (при таком темпе хватит на ~{days:.0f} сут)'
            if days < float(rules.get('forecast_warn_days', 3)):
                warns.append(f'WARN:disk_forecast: на DEV свободно {free / GB:.0f} ГБ, уходит {rate:.0f} ГБ/сут — кончится через '
                             f'~{days:.1f} сут; можно снять {total / GB:.1f} ГБ ({parts or "нечего"})')
    mode = f'убрано {freed / GB:.1f} ГБ' if apply and approved else 'сухо, правила ждут одобрения' if not approved else 'сухо'
    line = (f'диск-уборка ({mode}): свободно {free / GB:.0f} ГБ{tempo}; можно снять {total / GB:.1f} ГБ'
            + (f' ({parts})' if parts else '') + f'; одобрено правил {len(approved)}/{len(rules["rules"])}')
    if fails:
        warns.append(f'WARN:disk_clean: не удалено {len(fails)} (первое: {fails[0][:150]})')
    lines += warns + [line]
    logged, cap = lines, int(rules.get('log_quiet_max', 20000))
    if len(quiet) > cap:      # сотни тысяч строк списка в каждый журнал не пишем: удаляемое — в spisok-udaleno.tsv, кандидаты — сам список
        logged = [x for x in lines if x not in quiet] + [f'построчно не пишу: {len(quiet)} файлов согласованных списков (больше {cap})']
    write_log(log_dir, int(rules.get('log_keep', 30)), logged, now)
    for x in lines:
        if (x.startswith('оставлено') or x in quiet) and '--verbose' not in argv and '(WARN)' not in x:
            continue
        print(x)
    print(f'журнал: {log_dir} (оставленное с причинами — там же; на экран: --verbose)')
    if '--digest' in argv:
        print('DIGEST:' + line)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
