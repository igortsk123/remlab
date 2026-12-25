#!/usr/bin/env python3
"""pyright по изменённым .py воркера /try и конвейера — МЯГКО, не краснит (T-20261223-sup2-analiz, шаг 4 разбора sup2; Z122, владелец TG 5355).

ЗАЧЕМ. На Python в remlab 85 % кода, а типов там никто не проверял. Замер 300 коммитов (pyright-plan.md в папке задачи): на файле целиком падает 156/174 коммитов
из-за шума, на ИЗМЕНЁННЫХ СТРОКАХ и «жёстких» правилах — 17/174, настоящих ошибок среди них 0 (ruff, job `ruff`, ловит неизвестные имена жёстко).
Поэтому здесь: показываем находки жёлтым (`::warning`), код выхода 0; красным делает только PYRIGHT_BLOCK (см. ниже) — по журналу через 2 недели (07.01.2027).

ЧТО ПРОВЕРЯЕТ. Добавленные/изменённые .py от базы (PYRIGHT_BASE: base.sha PR или github.event.before; нет в истории — прошлый коммит) ТОЛЬКО в папках SCOPE
(tools/floorplan, tools/scout/{konveyer,salad,clore}, tools/ops), без тестов (tests/, test_*.py, *_test.py — там шум). Показываются находки только на изменённых строках
и только правил HARD; правила Optional* и прочие — выключены (pyrightconfig.json и фильтр). Тип проверки — basic, python 3.12.

  python3 tools/ops/pyright_changed.py             проверка (CI, job pyright; локально — по желанию)
  python3 tools/ops/pyright_changed.py --selftest  самопроверка на подставном pyright (его ставить не нужно)

pyright: PYRIGHT (путь) → pyright в PATH → ~/venvs/pyright/bin/pyright → ~/venvs/scout/bin/pyright. Версия — как в job pyright (.github/workflows/ci.yml): pip install pyright==1.1.414.
На pakardev (крюк prepush, PATH урезан) — отдельный venv: python3 -m venv ~/venvs/pyright && ~/venvs/pyright/bin/pip install pyright==1.1.414 (один раз, без sudo).
Переменные: PYRIGHT_BASE — база; PYRIGHT_BLOCK — через запятую правила, находка которых даёт код 1 (по умолчанию пусто = мягко; 07.01: reportUndefinedVariable,reportCallIssue);
PYRIGHT_TIMEOUT — потолок pyright, с (по умолчанию 420).
КОДЫ: 0 — проверено (находки — предупреждения) или нет файлов; 1 — найдена находка правила из PYRIGHT_BLOCK; 2 — pyright сломался/не уложился;
75 — pyright НЕ установлен, проверка НЕ запущена (prepush считает это «не успел», проверит CI; не «зелёный»)."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

SCOPE = ('tools/floorplan/', 'tools/scout/konveyer/', 'tools/scout/salad/', 'tools/scout/clore/', 'tools/ops/')
HARD = ('reportUndefinedVariable', 'reportAttributeAccessIssue', 'reportCallIssue', 'reportIndexIssue', 'reportRedeclaration', 'reportPossiblyUnbound')
NE_ZAPUSHCHEN = 75
# где лежит pyright, если его нет в PATH (pakardev: отдельный venv, ставится один раз без sudo: python3 -m venv ~/venvs/pyright && ~/venvs/pyright/bin/pip install pyright==1.1.414)
VENV_PYRIGHT = ('~/venvs/pyright/bin/pyright', '~/venvs/scout/bin/pyright')
TEST = re.compile(r'(^|/)(tests?|__tests__)/|(^|/)tests?_[^/]*\.py$|_tests?\.py$|(^|/)conftest\.py$')
HUNK = re.compile(r'^@@ -\S+ \+(\d+)(?:,(\d+))? @@', re.M)


def v_oblasti(path: str) -> bool:
    """Файл воркера/конвейера, не тест."""
    return path.endswith('.py') and path.startswith(SCOPE) and not TEST.search(path)


def stroki(diff: str) -> set:
    """Номера новых строк из `git diff -U0` (для добавленного файла — все)."""
    rows = set()
    for m in HUNK.finditer(diff):
        s, n = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
        rows.update(range(s, s + n))
    return rows


def find_pyright(env):
    if env.get('PYRIGHT'):
        p = env['PYRIGHT']
        return p if os.path.isfile(p) and os.access(p, os.X_OK) else None
    p = shutil.which('pyright', path=env.get('PATH'))
    if p:
        return p
    for v in VENV_PYRIGHT:    # крюк prepush идёт с урезанным PATH — ищем по готовым путям (Z122)
        p = os.path.expanduser(v)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


def git(root, *a):
    return subprocess.run(['git', '-C', root, *a], capture_output=True, text=True, errors='replace')


def baza(root, base):
    """База сравнения: PYRIGHT_BASE; пусто, нули или нет в истории → прошлый коммит; нет прошлого → пустое дерево."""
    if not base or not base.strip('0') or git(root, 'cat-file', '-e', base + '^{commit}').returncode:
        if base:
            print(f'pyright_changed: базы {base} нет в истории — сравниваю с прошлым коммитом')
        if git(root, 'rev-parse', '-q', '--verify', 'HEAD~1^{commit}').returncode == 0:
            return 'HEAD~1'
        return git(root, 'hash-object', '-t', 'tree', os.devnull).stdout.strip()
    return base


def esc(s: str) -> str:
    return s.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')


def proverit(root: str, env=None) -> int:
    env = os.environ if env is None else env
    py = find_pyright(env)
    if not py:
        print('pyright_changed: НЕТ pyright — проверка НЕ запущена, не зелёная (pip install pyright==1.1.414)', file=sys.stderr)
        return NE_ZAPUSHCHEN
    base = baza(root, env.get('PYRIGHT_BASE', ''))
    names = git(root, '-c', 'core.quotepath=off', 'diff', '-z', '--name-only', '--no-renames', '--diff-filter=AM', base, 'HEAD', '--', '*.py').stdout.split('\0')
    files = sorted(f for f in names if f and v_oblasti(f))
    print(f'pyright_changed: база {git(root, "rev-parse", "--short", base).stdout.strip()}, изменённых .py в области: {len(files)}')
    if not files:
        return 0
    rows = {f: stroki(git(root, 'diff', '-U0', '--no-renames', base, 'HEAD', '--', f).stdout) for f in files}
    cfg = os.path.join(root, 'pyrightconfig.json')
    cmd = [py, '--outputjson'] + (['-p', cfg] if os.path.isfile(cfg) else []) + files
    e = dict(env, NODE_OPTIONS=env.get('NODE_OPTIONS') or '--max-old-space-size=3072')
    try:
        p = subprocess.run(cmd, cwd=root, capture_output=True, text=True, errors='replace', env=e, timeout=float(env.get('PYRIGHT_TIMEOUT') or 420))
        d = json.loads(p.stdout)
    except subprocess.TimeoutExpired:
        print('pyright_changed: pyright не уложился в потолок — проверка НЕ завершена', file=sys.stderr)
        return 2
    except (OSError, ValueError) as ex:
        print(f'pyright_changed: pyright сломался ({type(ex).__name__}) — проверка НЕ завершена', file=sys.stderr)
        return 2
    if p.returncode > 1 or 'generalDiagnostics' not in d:
        print(f'pyright_changed: pyright вернул код {p.returncode}: {(p.stderr or p.stdout)[-300:]}', file=sys.stderr)
        return 2
    block = {x.strip() for x in (env.get('PYRIGHT_BLOCK') or '').split(',') if x.strip()}
    gh = env.get('GITHUB_ACTIONS') == 'true'
    n = red = 0
    for x in d['generalDiagnostics']:
        rule = x.get('rule') or ''
        if rule not in HARD:
            continue
        try:
            line = x['range']['start']['line'] + 1       # у части диагностик («Code is too complex…») диапазона нет — пропускаем, не падаем
        except (KeyError, TypeError):
            continue
        f = os.path.relpath(x.get('file', ''), os.path.realpath(root)) if os.path.isabs(x.get('file', '')) else x.get('file', '')
        if f not in rows or line not in rows[f]:
            continue
        n += 1
        msg = ' '.join(str(x.get('message', '')).split())[:300]
        red += rule in block
        print(f'::warning file={f},line={line},title=pyright {rule}::{esc(msg)}' if gh else f'{f}:{line}: {rule}: {msg}')
    print(f'pyright_changed: находок на изменённых строках: {n}' + (f', из них красных (PYRIGHT_BLOCK): {red}' if block else ' (мягко: код 0)'))
    return 1 if red else 0


# ---------- самопроверка: подставной pyright, без установки ----------
STUB = '''#!/usr/bin/env python3
import json, os, sys, time
time.sleep(float(os.environ.get("STUB_SLEEP", "0")))
open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "args.txt"), "w").write("\\n".join(sys.argv[1:]))
rc = int(os.environ.get("STUB_RC", "1"))
print(os.environ.get("STUB_OUT", "") if os.environ.get("STUB_RAW") else open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "out.json")).read())
sys.exit(rc)
'''


def selftest() -> int:
    fail = 0
    with tempfile.TemporaryDirectory(prefix='pyright-changed-selftest.') as t:
        t = os.path.realpath(t)
        root = os.path.join(t, 'r')
        os.makedirs(root)
        stub = os.path.join(t, 'pyright')
        with open(stub, 'w', encoding='utf-8') as f:
            f.write(STUB)
        os.chmod(stub, 0o755)

        def g(*a):
            return subprocess.run(['git', '-C', root, '-c', 'user.name=t', '-c', 'user.email=t@t', *a], capture_output=True, text=True)

        def put(path, text):
            p = os.path.join(root, path)
            os.makedirs(os.path.dirname(p) or root, exist_ok=True)
            with open(p, 'w', encoding='utf-8') as f:
                f.write(text)

        def commit(m):
            g('add', '-A')
            g('commit', '-q', '-m', m)

        def diag(path, line, rule, msg='m'):
            return {'file': os.path.join(root, path), 'severity': 'error', 'message': msg, 'rule': rule, 'range': {'start': {'line': line - 1, 'character': 0}, 'end': {'line': line - 1, 'character': 1}}}

        def run(name, want_rc, diags=None, want_out=(), no_out=(), env=None, raw=None):
            nonlocal fail
            with open(os.path.join(t, 'out.json'), 'w', encoding='utf-8') as f:
                json.dump({'generalDiagnostics': diags or []}, f)
            e = dict(os.environ, PYRIGHT=stub)
            for k in ('PYRIGHT_BASE', 'PYRIGHT_BLOCK', 'GITHUB_ACTIONS', 'STUB_RC', 'STUB_RAW', 'STUB_OUT', 'STUB_SLEEP', 'PYRIGHT_TIMEOUT'):
                e.pop(k, None)
            e.update(env or {})
            if raw is not None:
                e.update(STUB_RAW='1', STUB_OUT=raw)
            buf, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
                rc = proverit(root, e)
            out = buf.getvalue() + err.getvalue()
            ok = rc == want_rc and all(w in out for w in want_out) and not any(w in out for w in no_out)
            print(('ok   ' if ok else 'FAIL ') + name)
            if not ok:
                print(f'     код {rc}, ждали {want_rc}; вывод: {out.strip()[-400:]}')
                fail = 1
            return out

        def args():
            with open(os.path.join(t, 'args.txt'), encoding='utf-8') as f:
                return f.read().split('\n')

        g('init', '-q')
        put('tools/ops/a.py', 'x = 1\ny = 2\n')
        commit('c0')
        run('первый коммит: изменённые .py в области — проверяются', 0, [diag('tools/ops/a.py', 1, 'reportUndefinedVariable', 'плохо')], ['tools/ops/a.py:1: reportUndefinedVariable'])

        put('tools/ops/a.py', 'x = 1\ny = 2\nz = q\n')
        put('tools/ops/tests/test_a.py', 'z = q\n')
        put('tools/ops/test_b.py', 'z = q\n')
        put('tools/other/o.py', 'z = q\n')
        put('tests/floorplan/t.py', 'z = q\n')
        put('tools/scout/salad/tests_trellis_trial.py', 'z = q\n')
        put('tools/ops/conftest.py', 'z = q\n')
        commit('c1')
        d = [diag('tools/ops/a.py', 3, 'reportUndefinedVariable'), diag('tools/ops/a.py', 1, 'reportUndefinedVariable'), diag('tools/ops/a.py', 3, 'reportOptionalMemberAccess'),
             diag('tools/ops/a.py', 3, 'reportArgumentType'),
             {'file': os.path.join(root, 'tools/ops/a.py'), 'severity': 'error', 'message': 'Code is too complex to analyze', 'rule': 'reportCallIssue'},   # без range — не падать
             {'file': os.path.join(root, 'tools/ops/a.py'), 'severity': 'error', 'message': 'Code is too complex to analyze'}]                          # без range и без rule
        run('на изменённой строке — показано; на старой, Optional и ArgumentType — нет; код 0 (мягко)', 0, d, ['tools/ops/a.py:3: reportUndefinedVariable', 'находок на изменённых строках: 1'],
                  ['a.py:1:', 'OptionalMemberAccess', 'ArgumentType'])
        a = args()
        if a != ['--outputjson', 'tools/ops/a.py']:
            print('FAIL в pyright ушли тесты или файлы вне области: ' + repr(a))
            fail = 1
        else:
            print('ok   в pyright ушёл только tools/ops/a.py (без tests/, test_*.py, tests_*.py, conftest.py и чужих папок)')

        run('режим CI: аннотация ::warning file=…,line=…', 0, d, ['::warning file=tools/ops/a.py,line=3,title=pyright reportUndefinedVariable::'], [], {'GITHUB_ACTIONS': 'true'})
        run('PYRIGHT_BLOCK на найденное правило → код 1', 1, d, ['красных (PYRIGHT_BLOCK): 1'], [], {'PYRIGHT_BLOCK': 'reportCallIssue, reportUndefinedVariable'})
        run('PYRIGHT_BLOCK на другое правило → код 0', 0, d, [], ['красных (PYRIGHT_BLOCK): 1'], {'PYRIGHT_BLOCK': 'reportCallIssue'})
        run('база на 1 назад (PYRIGHT_BASE): те же изменения', 0, d, ['изменённых .py в области: 1'], [], {'PYRIGHT_BASE': g('rev-parse', 'HEAD~1').stdout.strip()})
        run('база из нулей → прошлый коммит', 0, d, ['база '], [], {'PYRIGHT_BASE': '0' * 40})
        run('базы нет в истории → прошлый коммит, об этом сказано', 0, d, ['нет в истории'], [], {'PYRIGHT_BASE': 'deadbeef' * 5})

        g('rm', '-q', 'tools/ops/a.py')
        commit('c2')
        run('только удаление — файлов 0, зелёный', 0, [], ['изменённых .py в области: 0'])

        put('tools/scout/konveyer/папка с пробелом/файл кириллица.py', 'a = 1\nb = nope\n')
        commit('c3')
        run('пробел и кириллица в пути; новый файл — все строки изменённые', 0,
            [diag('tools/scout/konveyer/папка с пробелом/файл кириллица.py', 2, 'reportUndefinedVariable')], ['кириллица.py:2: reportUndefinedVariable'])

        put('tools/scout/konveyer/папка с пробелом/файл кириллица.py', 'a = 1\nb = nope\n# ещё\n')
        commit('c4')
        run('строка 2 не менялась в c4 → не показывается', 0, [diag('tools/scout/konveyer/папка с пробелом/файл кириллица.py', 2, 'reportUndefinedVariable')], [], ['reportUndefinedVariable:'])

        put('tools/floorplan/w.py', 'v = 1\n')
        commit('c5')
        run('нет JSON от pyright → код 2, не зелёный', 2, None, ['НЕ завершена'], [], None, raw='это не json')
        run('pyright упал (код 3) → код 2', 2, None, ['вернул код 3'], [], {'STUB_RC': '3'})
        run('pyright не уложился в PYRIGHT_TIMEOUT → код 2, не зелёный', 2, None, ['не уложился'], [], {'PYRIGHT_TIMEOUT': '0.5', 'STUB_SLEEP': '5'})
        run('нет pyright → код 75 и «НЕ запущена»', NE_ZAPUSHCHEN, None, ['НЕ запущена'], [], {'PYRIGHT': os.path.join(t, 'нет-такого')})
    print('pyright_changed --selftest: ' + ('всё ok' if not fail else 'ЕСТЬ ОШИБКИ'))
    return fail


if __name__ == '__main__':
    if sys.argv[1:] == ['--selftest']:
        sys.exit(selftest())
    top = git('.', 'rev-parse', '--show-toplevel').stdout.strip()
    sys.exit(proverit(top or os.getcwd()))
