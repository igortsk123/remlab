"""Метка чистого полного прогона prepush (директор 23.12, push-chain: «пуш не прошёл» ×2 у z87-shag2).

Было: `push-direktora.sh` гонял полный prepush, потом `git push` — а хук pre-push (тот же скрипт) гонял обязательные проверки второй раз; vitest страницы демо
(из памяти не берётся, 965–1200 с) не влезал в `timeout` пуша → «ПУШ НЕ ПРОШЁЛ» после чистого прогона. Теперь чистый ручной полный прогон оставляет метку
«SHA коммита + SHA origin/main», хук принимает её только для ровно этого коммита поверх ровно этого origin/main.

Стенд: временный git-репозиторий с одной проверкой (`python3 tools/ops/chk.py --selftest`), которая дописывает «x» в файл-счётчик и выходит с кодом из `rc.txt`;
память «зелёного» выключена (PREPUSH_NO_MEMORY=1), метки и состояние — во временных папках. Запуск: `python -m pytest tools/ops/tests/test_prepush_metka.py -q`."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parents[2] / 'scout'))
import prepush_check as pc  # noqa: E402
import remlab_tmp  # noqa: E402

remlab_tmp.use('test_prepush_metka')

SCRIPT = Path(__file__).resolve().parents[1] / 'prepush_check.py'
ZERO = '0' * 40
CI = """name: CI gate
on: push
jobs:
  gate:
    steps:
      - uses: actions/checkout@v4
      - run: python3 tools/ops/chk.py --selftest
"""


class Stand:
    def __init__(self, tmp: Path):
        self.repo, self.counter = tmp / 'repo', tmp / 'counter.txt'
        self.metki, self.state = tmp / 'metki', tmp / 'state.json'
        (self.repo / '.github' / 'workflows').mkdir(parents=True)
        (self.repo / 'tools' / 'ops').mkdir(parents=True)
        (self.repo / '.github' / 'workflows' / 'ci.yml').write_text(CI)
        (self.repo / 'tools' / 'ops' / 'rc.txt').write_text('0')
        self.chk(0)
        self.g('init', '-q', '-b', 'main')
        self.commit('база')
        self.g('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.base = self.sha()
        self.chk(1)
        self.commit('правка')                                    # HEAD ушёл от origin/main → изменён chk.py → его команда выбрана
        self.head = self.sha()
        self.env = {**os.environ, 'PREPUSH_STATE': str(self.state), 'PREPUSH_METKA_DIR': str(self.metki), 'PREPUSH_NO_MEMORY': '1'}
        self.env.pop('PREPUSH_NO_METKA', None)

    def chk(self, n: int) -> None:
        (self.repo / 'tools' / 'ops' / 'chk.py').write_text(
            f"import os, sys, time\nopen({str(self.counter)!r}, 'a').write('x')\nif os.path.exists('tools/ops/slow.txt'):\n    time.sleep(30)\n"
            f"sys.exit(int(open('tools/ops/rc.txt').read()))\n# {n}\n")

    def g(self, *a):
        return subprocess.run(['git', '-C', str(self.repo), '-c', 'user.email=a@b', '-c', 'user.name=t', *a], capture_output=True, text=True, check=True).stdout

    def commit(self, msg: str) -> None:
        self.g('add', '-A')
        self.g('commit', '-qm', msg)

    def sha(self) -> str:
        return self.g('rev-parse', 'HEAD').strip()

    def runs(self) -> int:
        return len(self.counter.read_text()) if self.counter.exists() else 0

    def marks(self) -> list:
        return sorted(p.name for p in self.metki.glob('*.json')) if self.metki.exists() else []

    def manual(self, *extra, budget='60'):
        return subprocess.run([sys.executable, str(SCRIPT), '--budget', budget, *extra], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=300)

    def hook(self, head: str | None = None, base: str | None = None, *extra, lines: str | None = None):
        proto = lines if lines is not None else f'refs/heads/main {head or self.head} refs/heads/main {base or self.base}\n'
        return subprocess.run([sys.executable, str(SCRIPT), 'origin', 'git@x:r.git', *extra], cwd=self.repo, env=self.env, input=proto,
                              capture_output=True, text=True, timeout=300)


@pytest.fixture()
def st(tmp_path):
    return Stand(tmp_path)


def test_clean_manual_run_leaves_mark_and_hook_does_not_rerun(st):
    r = st.manual()
    assert r.returncode == 0 and st.runs() == 1, r.stdout
    assert st.marks() == [f'{st.head}-{st.base}.json'], st.marks()
    assert 'метка чистого прогона' in r.stdout
    h = st.hook()
    assert h.returncode == 0 and 'повторно не гоняю' in h.stdout, h.stdout + h.stderr
    assert st.runs() == 1                                                  # хук не запускал проверку второй раз


def test_without_mark_hook_runs_everything_as_before(st):
    h = st.hook()
    assert h.returncode == 0 and 'повторно не гоняю' not in h.stdout and st.runs() == 1, h.stdout


def test_other_pushed_commit_is_not_accepted(st):
    st.manual()
    st.chk(2)
    st.commit('ещё правка')                                                # другой коммит поверх того же origin/main
    h = st.hook(head=st.sha())
    assert 'повторно не гоняю' not in h.stdout and st.runs() == 2, h.stdout


def test_other_remote_sha_is_not_accepted(st):
    st.manual()
    other = st.g('commit-tree', '4b825dc642cb6eb9a060e54bf8d69288fbee4904', '-m', 'другая вершина удалённой стороны').strip()
    h = st.hook(base=other)                                                # удалённая сторона ушла в другое место: remote_sha не тот, что в метке
    assert 'повторно не гоняю' not in h.stdout and st.runs() == 2, h.stdout


def test_expired_mark_is_not_accepted(st):
    st.manual()
    p = st.metki / f'{st.head}-{st.base}.json'
    m = json.loads(p.read_text())
    m['t'] = int(time.time()) - 7 * 3600
    p.write_text(json.dumps(m))
    h = st.hook()
    assert 'повторно не гоняю' not in h.stdout and st.runs() == 2, h.stdout


def test_failed_run_leaves_no_mark(st):
    (st.repo / 'tools' / 'ops' / 'rc.txt').write_text('3')
    st.commit('красная')
    r = st.manual()
    assert r.returncode == 1 and st.marks() == [], r.stdout


def test_late_check_leaves_no_mark(st):
    """«Не успел в потолок» — не стоп (проверит CI), но и не «чисто»: push-direktora.sh требует «не успел 0», метка — то же."""
    (st.repo / 'tools' / 'ops' / 'slow.txt').write_text('медленно')       # не закоммичено: untracked на чистоту дерева не влияет
    r = st.manual(budget='2')
    assert r.returncode == 0 and 'не успел в 2 с' in r.stdout and st.marks() == [], r.stdout


def test_files_subset_run_leaves_no_mark(st):
    r = st.manual('--files', 'tools/ops/chk.py')
    assert r.returncode == 0 and st.marks() == [], r.stdout


def test_dirty_tree_leaves_no_mark(st):
    (st.repo / 'tools' / 'ops' / 'rc.txt').write_text('0\n')               # правка отслеживаемого файла не закоммичена
    r = st.manual()
    assert r.returncode == 0 and st.marks() == [] and 'незакоммиченные правки' in r.stdout, r.stdout


def test_no_metka_flag_and_env_force_full_run(st):
    st.manual()
    h = subprocess.run([sys.executable, str(SCRIPT), '--stdin-refs', '--no-metka'], cwd=st.repo, env=st.env,
                       input=f'refs/heads/main {st.head} refs/heads/main {st.base}\n', capture_output=True, text=True, timeout=300)
    assert 'повторно не гоняю' not in h.stdout and st.runs() == 2, h.stdout
    h = subprocess.run([sys.executable, str(SCRIPT), 'origin', 'x'], cwd=st.repo, env={**st.env, 'PREPUSH_NO_METKA': '1'},
                       input=f'refs/heads/main {st.head} refs/heads/main {st.base}\n', capture_output=True, text=True, timeout=300)
    assert 'повторно не гоняю' not in h.stdout and st.runs() == 3, h.stdout


def test_metka_ok_accepts_only_exact_single_push(tmp_path, monkeypatch):
    monkeypatch.setenv('PREPUSH_METKA_DIR', str(tmp_path))
    head, base = 'a' * 40, 'b' * 40
    (tmp_path / f'{head}-{base}.json').write_text(json.dumps({'head': head, 'base': base, 't': int(time.time())}))
    ok = f'refs/heads/main {head} refs/heads/main {base}'
    assert pc.metka_ok([ok]) == f'{"a" * 9} от {"b" * 9}'
    assert pc.metka_ok([ok, ok]) == ''                                     # два пуша сразу — не берём
    (tmp_path / f'{head}-{ZERO}.json').write_text(json.dumps({'head': head, 'base': ZERO, 't': int(time.time())}))     # даже метка с нулевой основой
    assert pc.metka_ok([f'refs/heads/main {head} refs/heads/main {ZERO}']) == ''     # новая ветка на удалённой стороне
    assert pc.metka_ok([f'(delete) {ZERO} refs/heads/main {base}']) == ''            # удаление
    assert pc.metka_ok([f'refs/heads/main {"c" * 40} refs/heads/main {base}']) == ''
    assert pc.metka_ok(['мусор']) == '' and pc.metka_ok([]) == ''
    assert pc.metka_ok([ok], now=time.time() + 7 * 3600) == ''             # просрочена
    (tmp_path / f'{head}-{base}.json').write_text(json.dumps({'head': 'd' * 40, 'base': base, 't': int(time.time())}))
    assert pc.metka_ok([ok]) == ''                                         # содержимое не совпало с именем
    (tmp_path / f'{head}-{base}.json').write_text('не json')
    assert pc.metka_ok([ok]) == ''
