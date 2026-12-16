"""РЕЕСТР КОНВЕЙЕРА — проверка (T-20261112-121, план conveyor-guards-01 шаг 2; владелец TG 1366/1370/1381: «всё по конвейеру…
поставь предохранители, чтобы пресекались любые ручные правки»; Codex `_intake/codex/2026-11-12-conveyor-guards-answer.md`).

Реестр `tools/ops/conveyor-manifest.yml`: каждый собранный файл → генератор → кто ещё вправе писать → ночной шаг → публикатор.
Что ловим (выход 1, строки FAIL):
  • РУЧНАЯ ПРАВКА собранного файла в git: `check: seal` — печать `_seal` сломана (`conveyor_seal.py`); `check: regen` — команда
    пересборки (`regen`) обязана стоять в ci.yml (её там и гоняют: файл = пересборка);
  • НЕИЗВЕСТНЫЙ ПИСАТЕЛЬ: код (tools/, services/, lib/, scripts/, app/), который пишет в собранный файл (открытие на запись,
    замена, копирование, `>` в shell — по имени файла или по переменной с ним), но не назван в `generator`/`writers` записи;
  • писатель файла с печатью, который не ставит печать (не импортирует conveyor_seal);
  • устаревший реестр: генератора/писателя/публикатора нет в репо, ночного шага нет в `refresh_daily.sh`.
Тесты и фикстуры (`tests/`, `test_*.py`, `tests_*.py`, `*_test.py`, `*.test.mjs`) не считаются писателями. Это не граница безопасности (обфускацию не
поймать) — граница будет на шаге 7 (права пользователя конвейера); здесь — чтобы обход не прошёл незамеченным в коммите.

    python3 tools/ops/conveyor_check.py              # проверка (CI scout-selftest; prepush — всегда)
    python3 tools/ops/conveyor_check.py --writers    # кто пишет каждый собранный файл (для заполнения реестра)
    python3 tools/ops/stage_outputs.py --table       # этап → выход → кто читает (ORPHAN-OUTPUT, T-20261125-82)
    python3 tools/ops/conveyor_check.py --selftest
"""
import glob
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT_DEFAULT = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, HERE)
import conveyor_seal as SEAL  # noqa: E402

MANIFEST = 'tools/ops/conveyor-manifest.yml'
CODE_DIRS = ('tools/', 'services/', 'lib/', 'scripts/', 'app/', 'infra/')
CODE_EXT = ('.py', '.sh', '.mjs', '.cjs', '.js', '.ts')
NOT_WRITER = re.compile(r'(^|/)(tests?|fixtures|__tests__)/|(^|/)tests?_[^/]*\.py$|_test\.py$|\.test\.(ts|mjs|cjs|js)$|(^|/)node_modules/|selftest[^/]*$')
SELFTEST = re.compile(r'selftest|self_test', re.I)
# операция записи: куда пишут — последний аргумент (замена/копия) или первый (открытие)
W_OPEN = re.compile(r'''open\(\s*([^,()]+(?:\([^()]*\))?[^,()]*)\s*,\s*['"](?:w|wb|a|ab|w\+|x)['"]''')
W_PATH = re.compile(r'''([\w.\[\]'"()/+ -]+?)\.(?:write_text|write_bytes)\(''')
W_LAST = re.compile(r'''(?:os\.replace|os\.rename|shutil\.copy2?|shutil\.copyfile|shutil\.move|renameSync|copyFileSync|rename|copyFile)\(([^;]*)\)''')
W_FIRST = re.compile(r'''(?:writeFileSync|writeFile|appendFileSync|createWriteStream|write_json|atomic_write\w*|dump_sealed|write_atomic\w*)\(\s*([^,;]+)''')
W_SH = re.compile(r'''(?:^|[;&|]\s*|\bthen\s+|\bdo\s+)(?:cp|mv|install|rsync)\s+(?:-\S+\s+)*\S+\s+(\S+)\s*$|>>?\s*("?[^\s;&|>]+"?)''')


def load(root: str) -> dict:
    import yaml
    with open(os.path.join(root, MANIFEST), encoding='utf-8') as f:
        return yaml.safe_load(f) or {}


def code_files(root: str) -> list:
    try:
        r = subprocess.run(['git', '-C', root, 'ls-files'], capture_output=True, text=True, timeout=30)
        files = r.stdout.split('\n') if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        files = []
    return [f for f in files if f.startswith(CODE_DIRS) and f.endswith(CODE_EXT) and not NOT_WRITER.search(f)]


def _targets(line: str, ext: str) -> list:
    """Выражения-цели записи в строке кода."""
    out = []
    if ext == '.sh':
        for m in W_SH.finditer(line):
            out.append(m.group(1) or m.group(2) or '')
        return out
    out += [m.group(1) for m in W_OPEN.finditer(line)]
    out += [m.group(1) for m in W_PATH.finditer(line)]
    for m in W_LAST.finditer(line):
        args = re.split(r',(?![^()]*\))', m.group(1))
        out.append(args[-1] if args else '')
    out += [m.group(1) for m in W_FIRST.finditer(line)]
    return out


def _names(src: str, lit: str, ext: str) -> dict:
    """Имена переменных, которым присвоен путь, оканчивающийся на `lit`. Производные (`TMP = OUT + '.tmp'`) — не тот файл:
    запись во временный и `os.replace(TMP, OUT)` ловится по самому OUT."""
    pat = (r'^\s*(?:export\s+|local\s+|readonly\s+)?([A-Za-z_]\w*)=(.*)$' if ext == '.sh'
           else r'^\s*(?:export\s+)?(?:const\s+|let\s+|var\s+)?([A-Za-z_][\w.]*)\s*(?::[^=]+)?=(?!=)(.*)$')
    assigns = []
    for i, ln in enumerate(src.split('\n'), 1):
        m = re.match(pat, ln)
        if m:
            assigns.append((i, m.group(1), m.group(2).split('#')[0].rstrip().rstrip(';')))
    names = {n: 0 for _, n, rhs in assigns if _ends_with(rhs, lit)}   # имя → с какой строки оно = файл (0 — везде)
    if ext == '.py':   # путь — умолчание ключа: add_argument('--catalogue', default='data/flat3d/furniture.json') → a.catalogue
        for m in re.finditer(r'''add_argument\(\s*['"]--([\w-]+)['"][^\n]*?default\s*=\s*([^,)\n]+)''', src):
            if _ends_with(m.group(2), lit):
                names['.' + m.group(1).replace('-', '_')] = 0
    for _ in range(3):   # тот же путь под другим именем ниже присвоения: path = os.path.abspath(a.catalogue); P = OUT
        new = {n: i for i, n, rhs in assigns if n not in names and _is_ref(rhs, names, lit)}
        if not new:
            break
        names.update(new)
    return names


def _ends_with(expr: str, lit: str) -> bool:
    """Выражение пути оканчивается на файл `lit` (а не `lit.bak`, `lit + '.tmp'`): `os.path.join(HERE, 'sets3.json')`,
    `"$HOME/x/sets3.json"`, `os.environ.get('SETS_OUTPUT', os.path.join(HERE, 'sets3.json'))`."""
    return bool(re.search(re.escape(lit) + r'''['"}]?[\s)\]}]*$''', expr.strip()))


def _is_ref(expr: str, names: set, lit: str) -> bool:
    """Цель записи — сам файл: оканчивается на `lit` или на имя переменной с ним (`OUT`, `os.path.join(HERE, SETS_FILE)`, `"$SETS"`)."""
    if _ends_with(expr, lit):
        return True
    pre = lambda n: r'\w+' if n.startswith('.') else r'(?<![\w.])\$?\{?'   # «.catalogue» — атрибут разбора ключей (a.catalogue)
    return any(re.search(pre(n) + re.escape(n) + r'''\}?['"]?[\s)\]]*$''', expr.strip()) for n in names)


def writers(root: str, lit: str, files=None) -> dict:
    """{файл: [строки записи]} — код, который пишет в путь с именем `lit`."""
    out = {}
    for f in files if files is not None else code_files(root):
        try:
            src = open(os.path.join(root, f), encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        hits = code_writes(src, lit, os.path.splitext(f)[1])
        if hits:
            out[f] = hits
    return out


def code_writes(src: str, lit: str, ext: str) -> list:
    """Строки кода `src`, которые пишут в файл `lit` (общее правило CI и хука guard_conveyor.py: `python -c`, heredoc)."""
    if lit not in src:
        return []
    names = _names(src, lit, ext)
    hits, top = [], ''
    for i, ln in enumerate(src.split('\n'), 1):
        d = re.match(r'(?:async\s+)?(?:def|function|class)\s+(\w+)', ln)   # функция верхнего уровня (столбец 0)
        if d:
            top = d.group(1)
        if SELFTEST.search(top):
            continue   # самопроверка модуля пишет во временную папку
        code = ln.split('#', 1)[0] if ext in ('.py', '.sh') else re.sub(r'//.*$', '', ln)
        live = {n for n, since in names.items() if since <= i}
        if any(_is_ref(t, live, lit) for t in _targets(code, ext)):
            hits.append(i)
    return hits


def allowed_of(e: dict) -> set:
    """Кто вправе писать файл записи: генератор и писатели с причиной."""
    return {x for x in [e.get('generator')] + [w.get('path') for w in e.get('writers') or [] if isinstance(w, dict)] if x}


def check(root: str, m: dict = None, files=None) -> list:
    m = m if m is not None else load(root)
    fails = []
    ex = lambda p: os.path.isfile(os.path.join(root, p))
    ci = open(os.path.join(root, '.github/workflows/ci.yml'), encoding='utf-8').read() if ex('.github/workflows/ci.yml') else ''
    night = open(os.path.join(root, 'tools/scout/refresh_daily.sh'), encoding='utf-8').read() if ex('tools/scout/refresh_daily.sh') else ''
    files = files if files is not None else code_files(root)
    for kind in ('tracked', 'live'):
        for e in m.get(kind) or []:
            p = e.get('path', '?')
            gen, allowed = e.get('generator'), allowed_of(e)
            for w in e.get('writers') or []:
                if not isinstance(w, dict) or not w.get('path') or not str(w.get('why') or '').strip():
                    fails.append(f'{p}: писатель {w} без причины — нужно {{path, why}}')
            for w in sorted(x for x in allowed if x):
                if not ex(w):
                    fails.append(f'{p}: писателя {w} нет в репо — реестр устарел')
            if e.get('publisher') and not ex(e['publisher'].split()[0]):
                fails.append(f'{p}: публикатора {e["publisher"]} нет в репо')
            if e.get('step') and not re.search(r'(?:^|[\s;&|])step ' + re.escape(e['step']) + r'(?!\w)', night, re.M):
                fails.append(f'{p}: ночного шага «{e["step"]}» нет в refresh_daily.sh')
            if not gen:
                fails.append(f'{p}: у записи нет generator')
            if kind == 'tracked':
                if not ex(p):
                    fails.append(f'{p}: файла нет в репо — реестр устарел')
                elif e.get('check') == 'seal':
                    ok = SEAL.verify_text(open(os.path.join(root, p), encoding='utf-8').read())
                    if ok is not True:
                        fails.append(f'{p}: печать {"сломана — файл правили руками" if ok is False else "отсутствует"}; '
                                     f'пересоберите генератором {gen}')
                elif e.get('check') == 'regen':
                    if not e.get('regen') or e['regen'] not in ci:
                        fails.append(f'{p}: команды пересборки «{e.get("regen")}» нет в ci.yml — ручную правку никто не поймает')
                else:
                    fails.append(f'{p}: check — seal или regen')
            lit = e.get('match') or os.path.basename(p)
            for w, lines in sorted(writers(root, lit, files).items()):
                if w not in allowed:
                    fails.append(f'{p}: неизвестный писатель {w}:{lines[0]} — пишет собранный файл в обход генератора; '
                                 f'правьте вход (правило/шаблон) или впишите писателя в {MANIFEST} с причиной')
            if kind == 'tracked' and e.get('check') == 'seal':
                # устаревший писатель печать не ставит: его запуск сломает печать — красный, пока его не уберут (WARN ниже)
                legacy = {w.get('path') for w in e.get('writers') or [] if isinstance(w, dict) and w.get('legacy')}
                for w in sorted(allowed - legacy):
                    src = open(os.path.join(root, w), encoding='utf-8', errors='replace').read() if ex(w) else ''
                    if src and 'conveyor_seal' not in src and 'conveyor-seal' not in src:
                        fails.append(f'{p}: писатель {w} не ставит печать (нет conveyor_seal)')
    for g in m.get('force_guard') or []:   # обходы, которые держит хук: устаревший реестр = дыра в хуке
        p = g.get('path', '?')
        if not ex(p):
            fails.append(f'force_guard {p}: файла нет в репо — реестр устарел')
            continue
        src = open(os.path.join(root, p), encoding='utf-8', errors='replace').read()
        for f in g.get('flags') or []:
            if f not in src:
                fails.append(f'force_guard {p}: флага {f} в файле нет — реестр устарел')
        if not g.get('flags') or not str(g.get('why') or '').strip():
            fails.append(f'force_guard {p}: нужны flags и why')
    return fails


def warnings(m: dict) -> list:
    """Устаревшие писатели (`legacy: true`) — не стоп, но каждый прогон на виду, пока их не уберут."""
    return [f"{e['path']}: устаревший писатель {w['path']} — {w.get('why', '')}" for k in ('tracked', 'live')
            for e in m.get(k) or [] for w in e.get('writers') or [] if isinstance(w, dict) and w.get('legacy')]


def papki_vne_progony(root: str, baza: str | None = None) -> list:
    """Папка прогона с паспортами товаров списка, которой нет в `progony` своего конвейера, и паспорт там свежее всех читаемых (или товар есть только
    там): страница пишет по товару «ещё не запускали» или старый итог вместо нынешнего (15.12, k3-75-formy-peredelka; otvet-65 §4). Признак —
    паспорта (`<папка>/<товар>/pasport.json`, как читает `stranica.chitat_progony`), а не имя папки. Конвейер — по началу имени (k3-…); без него
    годится любой. Где настоящих папок прогонов или списка нет (CI) — сверять нечего.
    Папку, разобранную и оставленную на месте (физически не переносим: счётчик переделок читает паспорта), пишут в `arhiv` конвейера
    {papka, prichina, do}: о ней молчим, пока в ней нет паспорта новее `do` (`ГГГГ-ММ-ДД ЧЧ:ММ`). `do` обязателен: запись без него
    не действует и сама идёт строкой ❗ (и в CI, где настоящих папок нет)."""
    nastrojka = os.path.join(root, 'tools/scout/konveyer/konvejery.json')
    baza = os.path.expanduser(baza or '~/remlab-logs/konveyer-75')
    if not os.path.isfile(nastrojka):
        return []
    with open(nastrojka, encoding='utf-8') as f:
        n = json.load(f)
    arhiv, bez_do = {}, []
    for k in n.get('konvejery') or []:
        for a in k.get('arhiv') or []:
            try:
                arhiv[os.path.realpath(os.path.expanduser(a['papka']))] = time.mktime(time.strptime(a['do'], '%Y-%m-%d %H:%M'))
            except (KeyError, TypeError, ValueError):
                bez_do.append(f"запись arhiv конвейера {k.get('klyuch')} без do (дата разбора «ГГГГ-ММ-ДД ЧЧ:ММ») — не действует: {a.get('papka')}")
    if not os.path.isdir(baza):
        return bez_do
    spisok = os.path.expanduser(str(n.get('spisok') or ''))
    if not os.path.isfile(spisok):
        return bez_do
    with open(spisok, encoding='utf-8') as f:
        nomera = {s.split()[0] for s in f if s.strip()}

    def pasporta(puti):
        """{папка прогона (как названа, не цель ссылки): {номер из списка: (готов ли, когда писан)}} по паспортам."""
        out = {}
        for p in puti:
            tovar = os.path.dirname(p)
            progon = os.path.dirname(tovar)
            if os.path.isfile(os.path.join(progon, 'pasport.json')):   # history внутри папки товара — не прогон
                continue
            try:
                with open(p, encoding='utf-8') as f:
                    d = json.load(f)
                kogda = os.path.getmtime(p)
            except (OSError, ValueError):
                continue
            if isinstance(d, dict) and d.get('nomer') in nomera:
                out.setdefault(progon, {})[d['nomer']] = ((d.get('itog') or {}).get('status') == 'gotovo', kogda)
        return out

    progony = {k['klyuch']: {os.path.realpath(x) for maska in k.get('progony') or [] for x in glob.glob(os.path.expanduser(maska), recursive=True)}
               for k in n['konvejery']}
    vse = set().union(*progony.values())
    vidno = {}
    out = []
    naydeno = pasporta(glob.glob(os.path.join(baza, '*', '*', 'pasport.json')) + glob.glob(os.path.join(baza, '*', '*', '*', 'pasport.json')))
    for papka, tovary in sorted(naydeno.items()):
        imya = os.path.relpath(papka, baza)
        m = re.match(r'k\d+', imya)
        k = m.group(0) if m else ''
        svoi = progony.get(k, set()) if k else vse
        if os.path.realpath(papka) in svoi:
            continue
        if os.path.realpath(papka) in arhiv:                          # в архиве — повод только паспорт, писанный после разбора
            tovary = {nomer: t for nomer, t in tovary.items() if t[1] > arhiv[os.path.realpath(papka)]}
        if k not in vidno:
            vidno[k] = {}
            for t in pasporta(p for s in svoi for p in glob.glob(os.path.join(s, '*', 'pasport.json'))).values():
                for nomer, (_, kogda) in t.items():
                    vidno[k][nomer] = max(kogda, vidno[k].get(nomer, 0))
        svezhee = [nomer for nomer, (_, kogda) in tovary.items() if kogda > vidno[k].get(nomer, 0)]
        if svezhee:
            out.append(f'папка с паспортами не в progony своего конвейера (tools/scout/konveyer/konvejery.json), страница её не читает: {papka} — '
                       f'товаров списка {len(tovary)} (готовых {sum(g for g, _ in tovary.values())}), свежее читаемого {len(svezhee)}, '
                       f'из них только там {sum(n not in vidno[k] for n in svezhee)}')
    return bez_do + out


def vhod_ubran_potrebitel_ne_proshyol(root: str, baza: str | None = None) -> list:
    """Паспорт, где файл убран чисткой (`ubrano`), а шаг, читающий его (`vhod` в shagi*.json конвейера), не прошёл (otvet-69 п.4): переделке шага входа не будет
    («нет входа glb_forma»). Паспорта — `<baza>/<папка прогона>/<товар>/pasport.json`; конвейер папки — по `progony` в `konvejery.json`, шаги — из его `shagi*.json` (где порядок содержит все шаги паспорта). Папки нет ни в одном `progony` — не смотрим (о ней говорит `papki_vne_progony`). Нет baza — сверять нечего."""
    baza = os.path.expanduser(baza or '~/remlab-logs/konveyer-75')
    nastrojka = os.path.join(root, 'tools/scout/konveyer/konvejery.json')
    if not (os.path.isdir(baza) and os.path.isfile(nastrojka)):
        return []
    with open(nastrojka, encoding='utf-8') as f:
        n = json.load(f)
    papka_shagov = os.path.join(root, 'tools/scout/konveyer')
    # папка прогона → конвейеры, у которых она в `progony` (konvejery.json — источник истины, не имя папки); их файлы шагов — `shagi.json` (k1) и `shagi-<kN>[-…].json`
    # (так же `run.KLYUCH_KONVEJERA`); из файлов конвейера берётся тот, чей порядок содержит все шаги паспорта
    po_papke = {}
    for k in n['konvejery']:
        for maska in k.get('progony') or []:
            for x in glob.glob(os.path.expanduser(maska), recursive=True):
                po_papke.setdefault(os.path.realpath(x), set()).add(k['klyuch'])
    faily = {}
    for imya in sorted(os.listdir(papka_shagov)):
        m = re.fullmatch(r'shagi(?:-(k\d+)[\w-]*)?\.json', imya)
        if m:
            try:
                with open(os.path.join(papka_shagov, imya), encoding='utf-8') as f:
                    faily.setdefault(m.group(1) or 'k1', []).append(json.load(f))
            except (OSError, ValueError):
                continue

    def kto_chitaet(klyuchi, imena):
        for k in sorted(klyuchi):
            for cfg in faily.get(k, []):
                if set(imena) <= set(cfg.get('poryadok') or []):
                    tab = {}
                    for s in cfg['poryadok']:
                        for fajl in ((cfg.get('shagi') or {}).get(s) or {}).get('vhod') or []:
                            if isinstance(fajl, str):
                                tab.setdefault(fajl, []).append(s)
                    # необязательные шаги конфигурации (нет в `obyazatelnye`): нет записи в паспорте — шаг в том прогоне не стоял, это не «не прошёл»
                    return tab, set(cfg['poryadok']) - set(cfg.get('obyazatelnye') or cfg['poryadok'])
        return {}, set()

    vsego, plohie = 0, []
    for p in glob.glob(os.path.join(baza, '*', '*', 'pasport.json')) + glob.glob(os.path.join(baza, '*', '*', '*', 'pasport.json')):
        progon = os.path.dirname(os.path.dirname(p))
        if os.path.isfile(os.path.join(progon, 'pasport.json')):                 # history внутри папки товара — не прогон
            progon = os.path.dirname(progon)
        try:
            with open(p, encoding='utf-8') as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        klyuchi = po_papke.get(os.path.realpath(progon))
        if not klyuchi or not isinstance(d, dict):
            continue
        vsego += 1
        zapisi = {z.get('imya'): z for z in d.get('shagi') or [] if isinstance(z, dict)}
        chitayut, neobyaz = kto_chitaet(klyuchi, zapisi)
        for z in zapisi.values():
            for fajl in z.get('ubrano') or []:
                ne_proshli = [s for s in chitayut.get(fajl, []) if (zapisi.get(s) or {}).get('status') != 'proshla' and not (s in neobyaz and s not in zapisi)]
                if ne_proshli:
                    plohie.append(f'{d.get("nomer")}: {fajl} убран, {"/".join(ne_proshli)} не прошёл')
    return [f'вход убран, а шаг-потребитель не прошёл: {len(plohie)} (паспортов просмотрено {vsego}); например {"; ".join(plohie[:3])}'] if plohie else []


def dorogi_bez_vhodov(root: str) -> list:
    """Дорога «несколько фото» без входов: в настройках запуска конвейера (`konvejery.json` → `nastrojki`) нет `mv_vhody` — новый товар с двумя фото уйдёт по
    одному или встанет на генерации (15.12, к2: генератор настроек выбрасывал ключ). Где файлов настроек нет (CI) — нечего сверять."""
    nastrojka = os.path.join(root, 'tools/scout/konveyer/konvejery.json')
    if not os.path.isfile(nastrojka):
        return []
    with open(nastrojka, encoding='utf-8') as f:
        konvejery = json.load(f)['konvejery']
    out = []
    for k in konvejery:
        if 'mv' not in (k.get('dorogi') or ['mv']):                 # дорога не объявлена — входов ей не нужно
            continue
        if 'mv' in (k.get('dorogi') or []) and not k.get('nastrojki'):
            out.append(f'{k["klyuch"]}: дорога «несколько фото» объявлена, а настройки запуска (nastrojki) не названы — mv_vhody сверить негде')
        for put in sorted(x for maska in k.get('nastrojki') or [] for x in glob.glob(os.path.expanduser(maska))):
            try:
                with open(put, encoding='utf-8') as f:
                    vhod = str(json.load(f).get('mv_vhody') or '').strip()
            except (OSError, ValueError, AttributeError):
                out.append(f'{k["klyuch"]}: настройки запуска не читаются: {put}')
                continue
            if not vhod:
                out.append(f'{k["klyuch"]}: у дороги «несколько фото» нет входов — в {put} нет mv_vhody')
    return out


def _selftest() -> int:
    import tempfile
    fails = 0

    def ok(name, cond, info=''):
        nonlocal fails
        print(('OK   ' if cond else 'FAIL ') + name + (f' — {info}' if info and not cond else ''))
        fails += 0 if cond else 1

    with tempfile.TemporaryDirectory() as d:
        put = lambda p, t: (os.makedirs(os.path.dirname(os.path.join(d, p)), exist_ok=True), open(os.path.join(d, p), 'w').write(t))
        put('.github/workflows/ci.yml', 'run: python tools/x/gen_b.py --check\n')
        put('tools/scout/refresh_daily.sh', 'step night_a python3 gen_a.py\n')
        put('tools/x/gen_a.py', "import os\nOUT = os.path.join(HERE, 'sets9.json')\nTMP = OUT + '.tmp'\nopen(TMP, 'w').write('{}')\nos.replace(TMP, OUT)\n")
        put('tools/x/reader.py', "import json\nd = json.load(open('sets9.json'))\nopen('report.json', 'w').write('x')\nos.replace('a.tmp', 'report.json')\n")
        put('tools/x/hack.sh', 'cp /tmp/my.json "$HOME/x/sets9.json"\n')
        put('tools/x/hack2.mjs', 'const P = "x/sets9.json";\nwriteFileSync(P, "{}");\n')
        put('tools/x/tests/test_a.py', "open('sets9.json', 'w')\n")
        put('tools/x/gen_b.py', 'print(1)\n')
        put('tools/x/gen_c.py', "from conveyor_seal import dump_sealed\ndump_sealed(p, 'data/c.json')\n")
        put('tools/x/hack3.py', "json.dump(x, open('data/c.json', 'w'))\n")
        put('data/b.json', '{}\n')
        put('data/c.json', SEAL.seal_text('{\n "_about": "x",\n "_seal": "",\n "a": 1\n}\n'))
        files = ['tools/x/gen_a.py', 'tools/x/reader.py', 'tools/x/hack.sh', 'tools/x/hack2.mjs', 'tools/x/gen_b.py',
                 'tools/x/gen_c.py', 'tools/x/hack3.py']
        w = writers(d, 'sets9.json', files)
        ok('писатель по переменной (OUT → TMP → os.replace) найден', 'tools/x/gen_a.py' in w, w)
        ok('читатель, пишущий другой файл, — не писатель', 'tools/x/reader.py' not in w, w)
        ok('cp в собранный путь (shell) и writeFileSync по переменной (node) — писатели',
           'tools/x/hack.sh' in w and 'tools/x/hack2.mjs' in w, w)
        m = {'live': [{'path': 'tools/scout/sets9.json', 'generator': 'tools/x/gen_a.py', 'step': 'night_a'}],
             'tracked': [{'path': 'data/b.json', 'generator': 'tools/x/gen_b.py', 'check': 'regen', 'regen': 'python tools/x/gen_b.py --check'},
                         {'path': 'data/c.json', 'generator': 'tools/x/gen_c.py', 'check': 'seal',
                          'writers': [{'path': 'tools/x/hack3.py', 'why': 'проба'}, 'tools/x/gen_b.py']}]}
        f = check(d, m, files)
        ok('неизвестные писатели — FAIL с файлом и строкой', any('hack.sh:1' in x for x in f) and any('hack2.mjs:2' in x for x in f), f)
        ok('генератор из реестра — не FAIL', not any('gen_a.py' in x for x in f), f)
        ok('писатель файла с печатью без conveyor_seal — FAIL', any('hack3.py не ставит печать' in x for x in f), f)
        ok('печать цела — без FAIL по печати', not any('печать' in x and 'data/c.json' in x and 'сломана' in x for x in f), f)
        ok('писатель без причины — FAIL', any('без причины' in x and 'gen_b.py' in x for x in f), f)
        ok('названный писатель файла с печатью без conveyor_seal — FAIL', any('hack3.py не ставит печать' in x for x in f), f)
        ok('устаревший писатель — WARN, не FAIL', warnings({'live': [{'path': 'a', 'writers': [{'path': 'b', 'why': 'w', 'legacy': True}]}]})
           == ['a: устаревший писатель b — w'])
        put('tools/x/gen_d.py', "def _selftest():\n    td = '/tmp/x'\n    cp = os.path.join(td, 'sets9.json')\n    open(cp, 'w').write('[]')\n")
        ok('запись внутри _selftest — не писатель', 'tools/x/gen_d.py' not in writers(d, 'sets9.json', files + ['tools/x/gen_d.py']))
        put('tools/x/bak.py', "SETS = os.path.join(HERE, 'sets9.json')\nshutil.copy(SETS, SETS + '.bak')\n")
        ok('копия В .bak — не запись в собранный файл', 'tools/x/bak.py' not in writers(d, 'sets9.json', ['tools/x/bak.py']))
        put('tools/x/argp.py', "ap.add_argument('--catalogue', default='data/sets9.json')\npath = os.path.abspath(a.catalogue)\n"
            "TMP = path + '.tmp'\nwith open(path, 'w') as fh:\n    fh.write('{}')\n")
        ok('путь — умолчание ключа, через обёртку (a.catalogue → path) — писатель',
           writers(d, 'sets9.json', ['tools/x/argp.py']).get('tools/x/argp.py') == [4], writers(d, 'sets9.json', ['tools/x/argp.py']))
        put('tools/x/argp2.py', "ap.add_argument('--catalogue', default='data/sets9.json')\npath = os.path.abspath(a.catalogue)\n"
            "TMP = path + '.tmp'\nopen(TMP, 'w').write('{}')\n")
        ok('производный путь от умолчания ключа (path + .tmp) — не писатель', 'tools/x/argp2.py' not in writers(d, 'sets9.json', ['tools/x/argp2.py']))
        put('tools/x/argp3.py', "def fetch(path):\n    open(path, 'wb').write(b'')\n"
            "ap.add_argument('--catalogue', default='data/sets9.json')\npath = os.path.abspath(a.catalogue)\nopen(path, 'w')\n")
        ok('то же имя ВЫШЕ присвоения (кэш в другой функции) — не та запись',
           writers(d, 'sets9.json', ['tools/x/argp3.py']).get('tools/x/argp3.py') == [5], writers(d, 'sets9.json', ['tools/x/argp3.py']))
        put('data/c.json', open(os.path.join(d, 'data/c.json')).read().replace('"a": 1', '"a": 2'))
        ok('ручная правка файла с печатью — FAIL', any('data/c.json: печать сломана' in x for x in check(d, m, files)))
        m['tracked'][0]['regen'] = 'python tools/x/gen_b.py --other'
        ok('команды пересборки нет в ci.yml — FAIL', any('нет в ci.yml' in x for x in check(d, m, files)))
        m['live'][0]['step'] = 'night_zz'
        ok('ночного шага нет — FAIL', any('night_zz' in x for x in check(d, m, files)))
        put('tools/x/promo.py', "if '--force' in argv: go()\n")
        m['force_guard'] = [{'path': 'tools/x/promo.py', 'flags': ['--force', '--no-exam'], 'why': 'проба'}]
        ok('обход: флага в файле нет — FAIL', any('--no-exam' in x and 'promo.py' in x for x in check(d, m, files)))
        m['force_guard'] = [{'path': 'tools/x/promo.py', 'flags': ['--force'], 'why': 'проба'}]
        ok('обход: файл и флаг есть — без FAIL', not any('force_guard' in x for x in check(d, m, files)))
    with tempfile.TemporaryDirectory() as d:
        baza = os.path.join(d, 'konveyer-75')

        def pasport(papka, nomer, status='ne_gotovo', kogda=2000):
            os.makedirs(os.path.join(baza, papka), exist_ok=True)
            with open(os.path.join(baza, papka, 'pasport.json'), 'w', encoding='utf-8') as f:
                json.dump({'nomer': nomer, 'itog': {'status': status}}, f)
            os.utime(os.path.join(baza, papka, 'pasport.json'), (kogda, kogda))

        pasport('k3-est/t1', '1:1')                                  # в progony своего конвейера
        pasport('k3g/t2', '1:2', 'gotovo')                           # вне progony, имя любое
        pasport('k3g/t1', '1:1')
        pasport('k5-chuzhaya/t2', '1:2')                             # только в progony чужого конвейера
        pasport('k3-clore/prov/t2', '1:2')                           # вложенный прогон
        pasport('k3-postoronnie/t9', '9:9')                          # не из списка
        pasport('k3-est/t1/history', '1:1')                          # копия внутри папки товара
        pasport('bez-konvejera/t1', '1:1', kogda=2500)               # без конвейера в имени и ни у кого не в progony
        pasport('kodom/t1', '1:1')                                   # без конвейера в имени, но читается
        pasport('k3-staraya/t1', '1:1', kogda=1000)                  # вне progony, но читаемый паспорт свежее — терять нечего
        pasport('k3-novee/t1', '1:1', kogda=3000)                    # вне progony и свежее читаемого
        pasport('../drugoj-disk/t2', '1:2', kogda=2500)              # папка-ссылка: конвейер — по имени ссылки
        os.symlink(os.path.join(d, 'drugoj-disk'), os.path.join(baza, 'k5-ssylka'))
        os.makedirs(os.path.join(baza, 'k3-pusto-peredelka'))
        os.makedirs(os.path.join(d, 'tools/scout/konveyer'))
        with open(os.path.join(d, 'spisok.txt'), 'w', encoding='utf-8') as f:
            f.write('1:1\n1:2\n')
        with open(os.path.join(d, 'tools/scout/konveyer/konvejery.json'), 'w', encoding='utf-8') as f:
            json.dump({'spisok': os.path.join(d, 'spisok.txt'), 'konvejery': [
                {'klyuch': 'k3', 'progony': [os.path.join(baza, 'k3-est'), os.path.join(baza, 'kodom')]},
                {'klyuch': 'k5', 'progony': [os.path.join(baza, 'k5-chuzhaya')]}]}, f)
        stroki = papki_vne_progony(d, baza)
        naydeno = sorted(os.path.relpath(x.split(': ', 1)[1].split(' — ')[0], baza) for x in stroki)
        ok('папки с паспортами вне progony видны по паспортам, а не по имени', naydeno == ['bez-konvejera', 'k3-clore/prov', 'k3-novee', 'k3g', 'k5-ssylka'], str(naydeno))
        ok('счёт: сколько товаров и сколько только там', any('k3g — товаров списка 2 (готовых 1), свежее читаемого 1, из них только там 1' in x
                                                            for x in stroki), str(stroki))
        ok('нет папки прогонов (CI) — сверять нечего', papki_vne_progony(d, os.path.join(d, 'net')) == [])
        nastrojka = os.path.join(d, 'tools/scout/konveyer/konvejery.json')
        with open(nastrojka, encoding='utf-8') as f:
            n = json.load(f)
        n['konvejery'][0]['arhiv'] = [{'papka': os.path.join(baza, 'k3g'), 'prichina': 'разобрана', 'do': '2026-12-15 05:00'},
                                      {'papka': os.path.join(baza, 'k3-novee'), 'prichina': 'разобрана', 'do': '2026-12-15 05:00'}]
        with open(nastrojka, 'w', encoding='utf-8') as f:
            json.dump(n, f)
        naydeno = sorted(os.path.relpath(x.split(': ', 1)[1].split(' — ')[0], baza) for x in papki_vne_progony(d, baza))
        ok('папка из arhiv молчит', naydeno == ['bez-konvejera', 'k3-clore/prov', 'k5-ssylka'], str(naydeno))
        pasport('k3-novee/t2', '1:2', kogda=int(time.time()) + 10 ** 8)         # после разбора в архивную папку снова пишут
        ok('паспорт новее даты разбора — снова виден', any('k3-novee — товаров списка 1' in x for x in papki_vne_progony(d, baza)))
        del n['konvejery'][0]['arhiv'][0]['do']
        with open(nastrojka, 'w', encoding='utf-8') as f:
            json.dump(n, f)
        stroki = papki_vne_progony(d, baza)
        ok('запись arhiv без do — ❗ и папку не прячет', any('без do' in x and 'k3g' in x for x in stroki) and any('k3g — товаров' in x for x in stroki), str(stroki))
        ok('без do — ❗ и там, где папок прогонов нет', any('без do' in x for x in papki_vne_progony(d, os.path.join(d, 'net'))))
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'tools/scout/konveyer'))
        for imya, telo in (('a-est.json', {'mv_vhody': '/x/mv'}), ('b-net.json', {'vyrezki': '/x'}), ('c-pusto.json', {'mv_vhody': ''})):
            with open(os.path.join(d, imya), 'w', encoding='utf-8') as f:
                json.dump(telo, f)
        with open(os.path.join(d, 'tools/scout/konveyer/konvejery.json'), 'w', encoding='utf-8') as f:
            json.dump({'konvejery': [{'klyuch': 'k2', 'nastrojki': [os.path.join(d, '*.json')]}, {'klyuch': 'k3'},
                                     {'klyuch': 'k5', 'dorogi': ['odno', 'kod'], 'nastrojki': [os.path.join(d, '*.json')]}]}, f)
        naydeno = dorogi_bez_vhodov(d)
        ok('дорога «несколько фото» без входов видна', len(naydeno) == 2 and 'b-net.json' in naydeno[0] and 'c-pusto.json' in naydeno[1], str(naydeno))
        with open(os.path.join(d, 'tools/scout/konveyer/konvejery.json'), 'w', encoding='utf-8') as f:
            json.dump({'konvejery': [{'klyuch': 'k1', 'dorogi': ['odno', 'mv']}]}, f)
        naydeno = dorogi_bez_vhodov(d)
        ok('объявленная дорога без названных настроек видна', len(naydeno) == 1 and 'не названы' in naydeno[0], str(naydeno))
    with open(os.path.join(ROOT_DEFAULT, 'tools/scout/konveyer/konvejery.json'), encoding='utf-8') as f:
        ok('у всех конвейеров с дорогой «несколько фото» названы настройки запуска',
           all(k.get('nastrojki') for k in json.load(f)['konvejery'] if 'mv' in k.get('dorogi', [])))
    print('FAILS', fails)
    return 1 if fails else 0


def main(argv: list) -> int:
    import build_inputs as BI  # входы сборки витрины = список метки правил (T-20261112-121/2)
    import docker_context as DC  # код образа прода не импортирует выкинутое .dockerignore (T-20261112-121/3)
    import render_inputs as RIN  # чтения дампера рендера внутри входа ключа кадра (T-20261118-04/16/1)
    import stage_outputs as SO  # выход этапа покраски без потребителя — предупреждение ORPHAN-OUTPUT (T-20261125-82)
    if '--selftest' in argv:
        return _selftest() | BI._selftest() | DC._selftest() | RIN._selftest() | SO._selftest()
    root = argv[argv.index('--root') + 1] if '--root' in argv else ROOT_DEFAULT
    m = load(root)
    if '--writers' in argv:
        files = code_files(root)
        for kind in ('tracked', 'live'):
            for e in m.get(kind) or []:
                lit = e.get('match') or os.path.basename(e['path'])
                print(f"{e['path']} ({lit}):")
                for w, lines in sorted(writers(root, lit, files).items()):
                    print(f"  {'   ' if w in allowed_of(e) else 'NEW'} {w}:{','.join(map(str, lines[:5]))}")
        return 0
    fails = check(root, m)
    for w in warnings(m):
        print('WARN ' + w)
    for f in fails:
        print('FAIL ' + f)
    for w in papki_vne_progony(root):                                   # не стоп: состояние папок машины, а не коммита
        print('❗ ' + w)
    for w in vhod_ubran_potrebitel_ne_proshyol(root):                       # тоже состояние машины: чистка убрала вход шагу, который ещё не прошёл
        print('❗ ' + w)
    for w in dorogi_bez_vhodov(root):                                        # тоже состояние машины: настройки запуска лежат в журналах
        print('❗ ' + w)
    n = sum(len(m.get(k) or []) for k in ('tracked', 'live'))
    print(f'реестр конвейера: записей {n}, нарушений {len(fails)}')
    # правило, которое читает сборка витрины, а в списке входов метки его нет, — красный (`build_inputs.py`)
    # импорт/чтение из папки, которую .dockerignore выкидывает, без `!путь` — образ прода не соберётся (`docker_context.py`)
    bi, dc = BI.check(root), DC.check(root)
    # дампер рендера читает только то, что есть в ключе кадра комнаты: новая дорога чтения без правила — красный (`render_inputs.py`)
    rin = RIN.check(root)
    for f in rin:
        print('FAIL ' + f)
    # выход этапа покраски без потребителя (05-delight строился неделю, а читали сырое фото): только предупреждение, код выхода не меняет (`stage_outputs.py`)
    for w in SO.check(root):
        print('WARN ' + w)
    print(SO.summary(root))
    return 1 if fails or bi or dc or rin else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
