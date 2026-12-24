"""Сторож экономии минут CI (Z117, plan.md § 5 п. А–Г; владелец TG 5332/5334): сокращать минуты можно, терять проверки — нельзя.
  + `ci-obyazatelnye.txt` — снимок job и шагов `ci.yml` до сокращений; каждая строка снимка есть в нынешнем файле (`comm -23 снимок нынешние` пуст). Убрать или переименовать
    проверку — осознанно: сперва строка уходит из снимка (`python tools/ops/tests/test_ci_minuty.py --obnovit` пересобирает снимок целиком) и это видно в разности коммита;
  + п. А: у каждого тестового job шаг «Остановить запуск» с `failure()`, правом `actions: write` и выключателем `CI_STOP`; job'ы выкладки образов и без тестов его не получают.
  python tools/ops/tests/test_ci_minuty.py   (CI, job ops; pytest тоже подберёт)"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
CI = os.path.join(ROOT, '.github', 'workflows', 'ci.yml')
SNIMOK = os.path.join(ROOT, 'tools', 'ops', 'ci-obyazatelnye.txt')
STOP_JOBY = ['gate', 'e2e', 'db-init', 'solver', 'floorplan', 'scout-render', 'ops', 'scout-orient', 'scout-selftest', 'ruff']   # тестовые job: красный гасит запуск
BEZ_STOP = ['changes', 'plan-evidence', 'draft-image', 'image', 'image-amd64', 'image-manifest', 'pyright']                              # решение/маяк/сборка образов: отмена посреди публикации опаснее; pyright — мягкий (continue-on-error), красным не бывает (Z122)


def _jobs():
    import yaml
    with open(CI, encoding='utf-8') as f:
        return yaml.safe_load(f)['jobs']


def _metka(shag):
    """Устойчивая подпись шага: имя, иначе первая строка команды, иначе `uses`; пробелы сжаты, длина ≤ 110."""
    t = shag.get('name') or (shag.get('run') or '').strip().split('\n')[0] or shag.get('uses') or '?'
    return re.sub(r'\s+', ' ', str(t)).strip()[:110]


def snimok(jobs) -> list:
    res = set()
    for imya, j in jobs.items():
        res.add(f'job {imya}')
        for s in j.get('steps') or []:
            res.add(f'shag {_metka(s)}')
    return sorted(res)


def test_ni_odna_proverka_ne_propala():
    nuzhnye = [s for s in open(SNIMOK, encoding='utf-8').read().split('\n') if s]
    est = set(snimok(_jobs()))
    propalo = [s for s in nuzhnye if s not in est]
    assert not propalo, f'из ci.yml пропали job/шаги (comm -23 снимок нынешние): {propalo[:8]}'


def test_stop_pri_pervom_krasnom():
    jobs = _jobs()
    for imya in STOP_JOBY:
        j = jobs[imya]
        shagi = [s for s in j['steps'] if (s.get('name') or '').startswith('Остановить запуск')]
        assert len(shagi) == 1, f'{imya}: шаг остановки должен быть один'
        s = shagi[0]
        assert 'failure()' in s['if'] and "CI_STOP != 'off'" in s['if'], f'{imya}: условие'
        assert 'gh run cancel' in s['run'] and s['env']['GH_TOKEN'], f'{imya}: команда'
        assert j['steps'][-1] is s, f'{imya}: шаг остановки последний (иначе не увидит красный конец job)'
        assert j['permissions'].get('actions') == 'write' and j['permissions'].get('contents') == 'read', f'{imya}: права'
    for imya in BEZ_STOP:
        assert not any((s.get('name') or '').startswith('Остановить запуск') for s in jobs[imya].get('steps') or []), f'{imya}: останавливать запуск не должен'


def test_myagkie_job_ci_status():
    """Z122: job с `continue-on-error: true` не краснит прогон — ci_status.failed_steps их пропускает (MYAGKIE_JOB); список обязан совпадать с ci.yml."""
    import ci_status
    myagkie = {n for n, j in _jobs().items() if j.get('continue-on-error') is True}
    assert myagkie == set(ci_status.MYAGKIE_JOB), f'continue-on-error в ci.yml {sorted(myagkie)} ≠ MYAGKIE_JOB в ci_status.py {sorted(ci_status.MYAGKIE_JOB)}'
    assert myagkie <= set(BEZ_STOP), 'мягкий job не гасит запуск (BEZ_STOP)'


def test_vse_job_razobrany():
    """Новый job — осознанно: либо тестовый (получает шаг остановки), либо в списке без остановки."""
    neizvestnye = set(_jobs()) - set(STOP_JOBY) - set(BEZ_STOP)
    assert not neizvestnye, f'новый job {sorted(neizvestnye)}: добавьте в STOP_JOBY (тестовый) или BEZ_STOP (с причиной) в test_ci_minuty.py'


# ───────────── п. Б: gate (TS-часть) и e2e не гоняем, когда менялись лишь заметки памяти и зоны без TS ─────────────
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
TS_KORNI = ('app/', 'components/', 'lib/', 'modules/', 'contracts/', 'hooks/', 'styles/', 'types/', 'utils/', 'e2e/', 'tests/unit/', 'tools/design/', 'tools/flat3d/',
            'tools/etazhi-stranica/', 'tools/hooks/')
TS_FAJLY = ('package.json', 'vitest.config.ts', 'playwright.config.ts', 'playwright.live.config.ts', 'playwright.stend.config.ts', 'eslint.config.mjs', 'next.config.mjs',
            'tsconfig.json', 'postcss.config.mjs', 'Dockerfile')
KOD = ('.ts', '.tsx', '.mjs', '.js', '.cjs', '.json', '.sh', '.py', '.yml')
# скрипты шагов gate, где слово memory_bank есть вне комментариев, а заметки не читаются (причина) — иначе правка заметки пропустила бы их проверку
ZAMETKI_NE_CHITAET = {
    'tools/ops/ci_watch.py': 'путь к плану — константа, самопроверка подаёт текст плана сама',
    'tools/ops/deploy-need.sh': 'регулярка «только память — выкладка не нужна» и строки самопроверки; репозиторий самопроверки временный',
}
RE_ZAPUSK = re.compile(r'subprocess|Popen|check_output|check_call|\.run\(|os\.system|execFile|execSync|spawn|python3?\b|\bnode\b|\bbash\b|importlib|runpy|sys\.path')
RE_PUT = re.compile(r'[A-Za-z0-9_./-]+\.(?:py|mjs|sh|json)\b')


def _git_files():
    import subprocess
    return subprocess.run(['git', '-C', ROOT, 'ls-files'], capture_output=True, text=True, timeout=120).stdout.split('\n')[:-1]


def _tekst(p):
    try:
        with open(os.path.join(ROOT, p), encoding='utf-8', errors='replace') as f:
            return f.read()
    except OSError:
        return ''


def _ts_storona(vse):
    return [p for p in vse if p.endswith(KOD) and (p.startswith(TS_KORNI) or p in TS_FAJLY or (p.count('/') == 1 and p.startswith(('tests/', 'tools/')) and p.endswith(('.mjs', '.ts'))))]


def _kod_bez_komentariev(tekst):
    return '\n'.join(s for s in tekst.split('\n') if not s.lstrip().startswith(('#', '//')))


def _razreshit_import(p, nm, mnozhestvo):
    """Файл модуля nm (a.b.c) для питона p: от каталога файла и вверх по дереву, плюс корни скриптов проекта; нет такого в репозитории — стандартная/внешняя библиотека, не ищем по имени."""
    chasti = nm.split('.')
    korni, d = [], os.path.dirname(p)
    while True:
        korni.append(d)
        if not d:
            break
        d = os.path.dirname(d)
    korni += ['tools/scout', 'tools/ops', 'tools/floorplan', 'tools/assets', 'tools']
    nashli = []
    for k in korni:
        for n in range(len(chasti), 0, -1):
            osn = '/'.join(([k] if k else []) + chasti[:n])
            for q in (osn + '.py', osn + '/__init__.py'):
                if q in mnozhestvo:
                    nashli.append(q)
            if nashli:
                break
    return nashli


def _zamknutye(zatravka, vse, roditel=None):
    """Файлы, до которых доходит TS-цепочка: затравка → пути файлов в строках запуска процесса (.py/.mjs) → питоновские import, найденные в репозитории."""
    mnozhestvo = set(vse)
    seen, ochered = set(), [p for p in zatravka if p in mnozhestvo]
    while ochered:
        p = ochered.pop()
        if p in seen:
            continue
        seen.add(p)
        t = _tekst(p)
        # json/sh/yml — данные и обёртки: пути в них описание, не запуск. В .py/.mjs идём по путям только из строк, что запускают процесс (остальное — комментарии, докстроки, списки «что где лежит»)
        sosedi = []
        if p.endswith(('.py', '.mjs')):
            for s in t.split('\n'):
                if RE_ZAPUSK.search(s) and not s.lstrip().startswith(('#', '//')):
                    sosedi += [q for q in RE_PUT.findall(s) if q in mnozhestvo]
        if p.endswith('.py'):
            for m in re.findall(r'^[ \t]*(?:from[ \t]+([A-Za-z0-9_.]+)[ \t]+import|import[ \t]+([A-Za-z0-9_., \t]+))', t, re.M):
                for nm in [m[0]] + [x.strip().split(' ')[0] for x in m[1].split(',')]:
                    if nm:
                        sosedi += _razreshit_import(p, nm, mnozhestvo)
        for q in sosedi:
            if q not in seen:
                if roditel is not None and q not in roditel:
                    roditel[q] = p
                ochered.append(q)
    return seen


def _zatravka_ts(vse):
    z = set(_ts_storona(vse))
    jobs = _jobs()
    for imya in ('gate', 'e2e'):
        for s in jobs[imya].get('steps') or []:
            z |= {q for q in RE_PUT.findall(str(s.get('run') or '')) if q in set(vse)}
    for p in list(z):   # пути из текста TS-стороны
        z |= {q for q in RE_PUT.findall(_tekst(p)) if q in set(vse)}
    return z


def test_zony_ne_dostupny_iz_ts():
    """Ни один файл зоны ZONY не достижим из TS-проверок: ни путём в тексте, ни питоновским import; TS-сторона не называет каталог зоны (в т.ч. кусками path.join)."""
    import ci_changes as CC
    vse = _git_files()
    ts = _ts_storona(vse)
    zatr = _zatravka_ts(vse)
    dostup = _zamknutye(zatr, vse)
    for zona in CC.ZONY:
        assert zona.endswith('/') and zona in {z for z in CC.ZONY}, zona
        v_zone = [p for p in vse if p.startswith(zona)]
        assert v_zone, f'зона {zona} пуста — уберите из ZONY'
        zadeto = [p for p in dostup if p.startswith(zona)]
        assert not zadeto, f'зона {zona}: из TS-проверок достижимо {zadeto[:5]} — уберите зону из ZONY (tools/ops/ci_changes.py)'
        imya = zona.rstrip('/')
        for p in ts:
            if p.startswith(zona):
                continue
            t = _tekst(p)
            assert imya not in t, f'{p} называет каталог зоны {imya}'
            posl = imya.split('/')[-1]
            if posl not in ('floorplan', 'tests'):   # слишком общие слова — только полный путь (выше)
                assert not re.search(r'[\'"]' + re.escape(posl) + r'[\'"]', t), f'{p}: «{posl}» в кавычках — возможно, часть пути зоны {zona}'


def test_zametki_ne_chitayutsya_shagami_gate():
    """Правка заметки памяти не должна пропустить проверку: скрипты шагов gate не открывают .memory_bank (кроме перечисленных с причиной)."""
    vse = set(_git_files())
    for s in _jobs()['gate'].get('steps') or []:
        if (s.get('name') or '') == 'memory-project-audit':
            continue   # аудит памяти идёт всегда
        for q in RE_PUT.findall(str(s.get('run') or '')):
            if q in vse and q not in ZAMETKI_NE_CHITAET:
                assert 'memory_bank' not in _kod_bez_komentariev(_tekst(q)), f'{q}: шаг gate читает заметки — добавьте в ZAMETKI_NE_CHITAET с причиной или не пропускайте gate на заметках'


def _vetka_skip_re():
    """Пути-приставки из SKIP_RE tools/ops/deploy-need.sh (белый список «выкладка не нужна»)."""
    m = re.search(r"^SKIP_RE='\^\((.*)\)'", _tekst('tools/ops/deploy-need.sh'), re.M)
    assert m, 'в deploy-need.sh не найдена строка SKIP_RE'
    return [a.replace('\\.', '.') for a in m.group(1).split('|') if a.endswith('/')]


def test_zony_ne_vyezzhayut_na_server():
    """Z117 п. Г: зоны из ZONY — в белом списке deploy-need.sh (выкладка пропускается), поэтому их файлов нет ни в образах, ни среди файлов, что deploy.yml везёт на сервер."""
    import ci_changes as CC
    osnovnye = {'.memory_bank/', 'docs/', '.claude/', '.vscode/'}
    lishnie = set(_vetka_skip_re()) - osnovnye
    assert lishnie == set(CC.ZONY), f'SKIP_RE и ZONY разошлись: только в SKIP_RE {sorted(lishnie - set(CC.ZONY))}, только в ZONY {sorted(set(CC.ZONY) - lishnie)}'
    deploy = _tekst('.github/workflows/deploy.yml')
    # файлы, что deploy.yml копирует на сервер: scp/rsync/compose — пути репозитория вида infra|tools|caddy|db|docker-compose…
    na_server = set(re.findall(r'\b((?:infra|tools|caddy|db|services|scripts)/[A-Za-z0-9_./*-]+)', deploy)) | {'docker-compose.yml'}
    kopii = set()   # источники COPY всех Dockerfile, которые собирают workflows (сайт и кадры)
    for df in ('Dockerfile', 'infra/draft/Dockerfile'):
        for s in _tekst(df).split('\n'):
            if s.strip().startswith(('COPY', 'ADD')) and '--from' not in s:
                kopii |= {x for x in s.split()[1:-1] if not x.startswith('-')}
    ignor = [s.strip().rstrip('/') for s in _tekst('.dockerignore').split('\n') if s.strip() and not s.startswith('#')]
    for zona in CC.ZONY:
        z = zona.rstrip('/')
        for put in na_server:
            assert not (put.startswith(z) or z.startswith(put.rstrip('/') + '/') or put == z), f'зона {zona} пересекается с путём {put}, который deploy.yml везёт на сервер'
        for src in kopii:
            s = src.rstrip('/')
            assert not (s == z or s.startswith(z + '/') or z.startswith(s + '/')), f'зона {zona} пересекается с COPY {src} в Dockerfile образов'
        assert z.split('/')[0] in ignor or z in ignor, f'{zona}: верхний каталог не в .dockerignore — файлы зоны попадают в образ сайта (`COPY . .`)'
    # сами файлы, которые едут на сервер, существуют и ни один не лежит в зоне (защита от тихой смены списка deploy.yml)
    for put in na_server:
        if '*' in put or not os.path.isfile(os.path.join(ROOT, put)):
            continue
        assert not put.startswith(tuple(CC.ZONY)), f'{put} едет на сервер, а лежит в зоне пропуска выкладки'


def test_gate_ts_shagi_pod_usloviem():
    """Все шаги gate, кроме checkout/pnpm/node/memory-project-audit/остановки, идут только при ts != 'false'; аудит памяти — всегда; сам gate не пропускается."""
    g = _jobs()['gate']
    assert g.get('needs') == 'changes' and g.get('if') == '${{ !cancelled() }}', 'gate ждёт changes, но идёт всегда'
    for s in g['steps']:
        nm = s.get('name') or ''
        uses = str(s.get('uses') or '')
        if uses.startswith(('actions/checkout', 'pnpm/action-setup', 'actions/setup-node')):
            assert not s.get('if'), f'{uses}: без условия'
        elif nm == 'memory-project-audit':
            assert not s.get('if'), 'аудит памяти идёт всегда'
        elif nm.startswith('Остановить запуск'):
            continue
        else:
            assert s.get('if') == "${{ needs.changes.outputs.ts != 'false' }}", f'шаг gate без условия ts: {_metka(s)}'


def test_e2e_za_ts_i_heavy():
    j = _jobs()
    assert j['e2e']['if'] == "${{ needs.changes.outputs.heavy == 'true' && needs.changes.outputs.ts != 'false' }}"
    assert j['changes']['outputs']['ts'] == '${{ steps.c.outputs.ts }}'
    for imya in set(j) - {'e2e', 'gate'}:
        assert 'outputs.ts' not in str(j[imya].get('if', '')), f'{imya}: условие ts только у e2e и шагов gate'


if __name__ == '__main__':
    if '--obnovit' in sys.argv:
        # необязательный аргумент после флага — путь к ci.yml, с которого снимать (первый снимок — с коммита до сокращений: git show <база>:.github/workflows/ci.yml)
        i = sys.argv.index('--obnovit')
        if len(sys.argv) > i + 1:
            CI = sys.argv[i + 1]
        with open(SNIMOK, 'w', encoding='utf-8') as f:
            f.write('\n'.join(snimok(_jobs())) + '\n')
        print('снимок пересобран:', len(snimok(_jobs())), 'строк')
        sys.exit(0)
    oshibok = 0
    for nm, fn in sorted(globals().items()):
        if nm.startswith('test_') and callable(fn):
            try:
                fn()
                print('OK  ', nm)
            except AssertionError as e:
                oshibok += 1
                print('FAIL', nm, e)
    print('test_ci_minuty: ошибок', oshibok)
    sys.exit(1 if oshibok else 0)
