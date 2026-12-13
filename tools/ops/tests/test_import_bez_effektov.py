"""Тесты не должны запускать скрипт целиком одним `import` (T-20261212-testy-vse, п.3: урок 29.08 — `import health` / `import style_score` исполняли полный прогон: 26 мин + запись в БД).

Статическая проверка (ast, без запуска): модуль из tools/, который какой-нибудь тест `tools/**/test_*.py|tests_*.py` импортирует по имени, не вызывает на верхнем уровне
«запускающие» функции (main/run/subprocess/сеть/sys.exit/…) вне `if __name__ == '__main__':`. Нашли — тест красный с адресом строки: закрыть охраной `if __name__ == '__main__':`
или читать функции модуля через ast (как `bedroom_golden` читает `style_score.py`)."""
import ast
import os
import re

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
SUS_CALL = re.compile(r'^(subprocess\.|os\.system|os\.popen|os\.remove|os\.unlink|os\.rename|requests\.|urllib|urlopen|socket\.|threading\.Thread|sys\.exit|exit$|quit$|main$|run$|run_all$|selftest$|start$|serve|asyncio\.run|webbrowser|input$)')
SKIP_DIRS = ('node_modules', '__pycache__', '.git', 'fixtures')


def _dotted(n):
    if isinstance(n, ast.Attribute):
        d = _dotted(n.value)
        return (d + '.' if d else '') + n.attr
    return n.id if isinstance(n, ast.Name) else ''


def _is_main_guard(st):
    return isinstance(st, ast.If) and '__main__' in ast.dump(st.test) and 'name' in ast.dump(st.test).lower()


def effects(path):
    """[(строка, вызов)] — «запускающие» вызовы на верхнем уровне модуля вне охраны `__main__` (def/class и охрана пропускаются; вложенные if/try/with — смотрим)."""
    try:
        tree = ast.parse(open(path, encoding='utf-8').read())
    except (SyntaxError, ValueError, UnicodeDecodeError):
        return []
    found = []
    for st in tree.body:
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)) or _is_main_guard(st):
            continue
        if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
            continue
        nodes = [x for x in ast.walk(st) if isinstance(x, (ast.Expr, ast.Assign))] if isinstance(st, (ast.If, ast.Try, ast.With, ast.For, ast.While)) else [st]
        if isinstance(st, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
            guarded = [g for g in ast.walk(st) if _is_main_guard(g)]
            skip = {id(y) for g in guarded for y in ast.walk(g)}
            nodes = [x for x in nodes if id(x) not in skip]
        for nd in nodes:
            v = nd.value if isinstance(nd, (ast.Expr, ast.Assign)) else None
            if v is None:
                continue
            for c in (x for x in ast.walk(v) if isinstance(x, ast.Call)):
                d = _dotted(c.func)
                if d and SUS_CALL.match(d):
                    found.append((nd.lineno, d))
                    break
    return found


def _py_files():
    for dp, dns, fns in os.walk(os.path.join(ROOT, 'tools')):
        dns[:] = [d for d in dns if d not in SKIP_DIRS and not d.startswith('.')]
        for fn in fns:
            if fn.endswith('.py'):
                yield os.path.join(dp, fn)


def _is_test(path):
    fn = os.path.basename(path)
    return fn.startswith(('test_', 'tests_')) or fn.endswith('_test.py')


def test_importiruemye_moduli_ne_zapuskayut_skript():
    files = list(_py_files())
    by_name: dict = {}
    for f in files:
        if not _is_test(f):
            by_name.setdefault(os.path.splitext(os.path.basename(f))[0], []).append(f)
    imported: dict = {}
    for f in files:
        if not _is_test(f):
            continue
        text = open(f, encoding='utf-8', errors='replace').read()
        for m in set(re.findall(r'^\s*(?:import|from)\s+([A-Za-z_]\w*)', text, re.M)):
            if m in by_name:
                imported.setdefault(m, set()).add(os.path.relpath(f, ROOT))
    bad = []
    for m, tests in sorted(imported.items()):
        for mf in by_name[m]:
            for ln, call in effects(mf):
                bad.append(f'{os.path.relpath(mf, ROOT)}:{ln} {call}  ← импортирует {sorted(tests)[0]} (+{len(tests) - 1})')
    assert not bad, 'модуль делает дело при импорте (охрана `if __name__ == "__main__":` нужна):\n' + '\n'.join(bad)


def test_ulovitel_lovit_nezashchishchennyj_zapusk(tmp_path):
    """Сам ловец работает: голый main() на верхнем уровне — находка, тот же вызов под охраной `__main__` — нет."""
    p = tmp_path / 'm_bad.py'
    p.write_text('import sys\n\ndef main():\n    return 0\n\nmain()\n', encoding='utf-8')
    q = tmp_path / 'm_ok.py'
    q.write_text("def main():\n    return 0\n\nif __name__ == '__main__':\n    main()\n", encoding='utf-8')
    r = tmp_path / 'm_exit.py'
    r.write_text("import sys\nif len(sys.argv) > 5:\n    sys.exit(1)\n", encoding='utf-8')
    assert effects(str(p)) == [(6, 'main')]
    assert effects(str(q)) == []
    assert effects(str(r)) == [(3, 'sys.exit')]
