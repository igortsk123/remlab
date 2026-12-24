"""Метка чистого полного прогона prepush (директор 23.12, push-chain: «пуш не прошёл» ×2 у z87-shag2).

Было: `push-direktora.sh` гонял полный prepush, потом `git push` — а хук pre-push (тот же скрипт) гонял обязательные проверки второй раз; vitest страницы демо
(из памяти не берётся, 965–1200 с) не влезал в `timeout` пуша → «ПУШ НЕ ПРОШЁЛ» после чистого прогона. Теперь чистый ручной полный прогон оставляет метку
«SHA коммита + SHA origin/main», хук принимает её только для ровно этого коммита поверх ровно этого origin/main.

Стенд: временный git-репозиторий с одной проверкой (`python3 tools/ops/chk.py --selftest`), которая дописывает «x» в файл-счётчик и выходит с кодом из `rc.txt`;
память «зелёного» выключена (PREPUSH_NO_MEMORY=1), метки и состояние — во временных папках. Запуск: `python -m pytest tools/ops/tests/test_prepush_metka.py -q`."""
from __future__ import annotations

import io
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
    (st.repo / 'tools' / 'ops' / 'slow.txt').write_text('медленно')       # закоммичено: неотслеживаемый файл теперь тоже лишает метки, а проверяем «не успел»
    st.commit('медленная проверка')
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


def mark_body(head, base, changed, **kw):
    """Тело метки как пишет metka_put; kw подменяют/добавляют поля (в том числе негодные)."""
    m = {'head': head, 'base': base, 't': int(time.time()), 'files': pc.metka_files(changed), 'nomnt': True, 'nodb': True}
    m.update(kw)
    return json.dumps(m)


def test_metka_ok_accepts_only_exact_single_push(tmp_path, monkeypatch):
    monkeypatch.setenv('PREPUSH_METKA_DIR', str(tmp_path))
    head, base, fl = 'a' * 40, 'b' * 40, ['tools/ops/x.py', 'a.txt']
    (tmp_path / f'{head}-{base}.json').write_text(mark_body(head, base, fl))
    ok = f'refs/heads/main {head} refs/heads/main {base}'
    assert pc.metka_ok([ok], fl) == f'{"a" * 9} от {"b" * 9}'
    assert pc.metka_ok([ok], list(reversed(fl)) + fl) != '', 'порядок и повторы файлов не важны'
    assert pc.metka_ok([ok, ok], fl) == ''                                 # два пуша сразу — не берём
    (tmp_path / f'{head}-{ZERO}.json').write_text(mark_body(head, ZERO, fl))     # даже метка с нулевой основой
    assert pc.metka_ok([f'refs/heads/main {head} refs/heads/main {ZERO}'], fl) == ''     # новая ветка на удалённой стороне
    assert pc.metka_ok([f'(delete) {ZERO} refs/heads/main {base}'], fl) == ''            # удаление
    assert pc.metka_ok([f'refs/heads/main {"c" * 40} refs/heads/main {base}'], fl) == ''
    assert pc.metka_ok(['мусор'], fl) == '' and pc.metka_ok([], fl) == ''
    assert pc.metka_ok([ok], fl, now=time.time() + 7 * 3600) == ''         # просрочена
    (tmp_path / f'{head}-{base}.json').write_text(mark_body('d' * 40, base, fl))
    assert pc.metka_ok([ok], fl) == ''                                     # содержимое не совпало с именем
    (tmp_path / f'{head}-{base}.json').write_text('не json')
    assert pc.metka_ok([ok], fl) == ''


@pytest.mark.parametrize('t', ['NaN', 'Infinity', '-Infinity', '"сейчас"', 'null', 'true'])
def test_forged_time_is_refused(tmp_path, monkeypatch, t):
    """P7 (r4): `"t": NaN` проходил обе проверки времени (сравнения с NaN ложны) — метка вечная. Конечное число — единственное допустимое время."""
    monkeypatch.setenv('PREPUSH_METKA_DIR', str(tmp_path))
    head, base, fl = 'a' * 40, 'b' * 40, ['a.txt']
    body = mark_body(head, base, fl).replace(json.dumps(json.loads(mark_body(head, base, fl))['t']), t, 1)
    assert f'"t": {t}' in body
    (tmp_path / f'{head}-{base}.json').write_text(body)
    assert pc.metka_ok([f'refs/heads/main {head} refs/heads/main {base}'], fl) == ''


@pytest.mark.parametrize('kw', [{'files': 'не тот отпечаток'}, {'files': None}, {'nomnt': False}, {'nodb': False}, {'nomnt': 1}, {'nodb': 'да'}])
def test_label_fields_must_match(tmp_path, monkeypatch, kw):
    """Отпечаток набора файлов и флаги «без /mnt, без живой базы» — часть метки; чужое значение или тип — отказ (P1/P2/P6, подделка полей)."""
    monkeypatch.setenv('PREPUSH_METKA_DIR', str(tmp_path))
    head, base, fl = 'a' * 40, 'b' * 40, ['a.txt']
    (tmp_path / f'{head}-{base}.json').write_text(mark_body(head, base, fl, **kw))
    assert pc.metka_ok([f'refs/heads/main {head} refs/heads/main {base}'], fl) == ''
    (tmp_path / f'{head}-{base}.json').write_text(mark_body(head, base, fl))
    assert pc.metka_ok([f'refs/heads/main {head} refs/heads/main {base}'], fl + ['b.txt']) == '', 'набор хука шире проверенного — отказ'
    assert pc.metka_ok([f'refs/heads/main {head} refs/heads/main {base}'], fl) != ''


# ───── пробы приёмки рабочего 4 (priemka-r4-metka.md, 24.12; ~/remlab-wt/r4_probes_metka.py) — теперь тесты ─────

def test_P1_with_mnt_flag_leaves_no_mark(st):
    """Прогон с --with-mnt (проверки видят /mnt — не как в CI) метки не оставляет: хук пропустил бы свой прогон без /mnt."""
    r = st.manual('--with-mnt')
    assert r.returncode == 0 and st.marks() == [], r.stdout


def test_P2_with_mnt_env_leaves_no_mark(st):
    st.env['PREPUSH_WITH_MNT'] = '1'
    st.manual()
    assert st.marks() == []


def test_P2b_with_db_leaves_no_mark(st):
    st.manual('--with-db')
    assert st.marks() == []


def test_P3_untracked_file_leaves_no_mark(st):
    """Неотслеживаемого файла нет в пушимом коммите, а прогон с ним мог быть зелёным (его импортирует тест) — метки нет."""
    (st.repo / 'tools' / 'ops' / 'pomogaika.py').write_text('x = 1\n')
    r = st.manual()
    assert r.returncode == 0 and st.marks() == [] and 'неотслеживаемые' in r.stdout, r.stdout


def test_P3b_gitignored_file_does_not_block_mark(st):
    """Игнорируемое git (кэши, __pycache__, node_modules) метке не мешает — иначе её не получить никогда."""
    (st.repo / '.gitignore').write_text('*.cache\n')
    st.commit('игнор')
    (st.repo / 'tools' / 'ops' / 'x.cache').write_text('кэш')
    st.manual()
    assert len(st.marks()) == 1


def start_slow(st):
    """Долгий прогон в фоне: проверка спит 30 с (slow.txt закоммичен — дерево чистое), мы успеваем сдвинуть HEAD / origin/main."""
    (st.repo / 'tools' / 'ops' / 'slow.txt').write_text('1')
    st.commit('медленная проверка')
    st.head = st.sha()
    p = subprocess.Popen([sys.executable, str(SCRIPT), '--budget', '120'], cwd=st.repo, env=st.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for _ in range(100):                                        # ждём, пока проверка реально началась (счётчик пишется в её первой строке)
        if st.runs():
            break
        time.sleep(0.2)
    assert st.runs() == 1
    return p


def test_P4_head_moves_during_run_leaves_no_mark(st):
    """Пока шёл прогон, в копии сделан новый коммит: метки нет ни на старый (дерево уже другое), ни на новый (его прогон не видел)."""
    p = start_slow(st)
    (st.repo / 'новый.txt').write_text('непроверенное\n')
    st.commit('непроверенный коммит поверх')
    out, _ = p.communicate(timeout=200)
    assert st.marks() == [] and 'сдвинулись за время прогона' in out, (st.marks(), out)


def test_P5_origin_main_moves_during_run_leaves_no_mark(st):
    p = start_slow(st)
    st.g('update-ref', 'refs/remotes/origin/main', st.head)      # фоновый fetch подвинул origin/main
    out, _ = p.communicate(timeout=200)
    assert st.marks() == [] and 'сдвинулись за время прогона' in out, (st.marks(), out)


def test_P5b_without_moves_the_same_long_run_leaves_mark(st):
    """Контроль к P4/P5: тот же долгий прогон без сдвигов — метка есть (иначе P4/P5 были бы зелёными по другой причине)."""
    p = start_slow(st)
    out, _ = p.communicate(timeout=200)
    assert [m for m in st.marks() if m.startswith(st.head)], (st.marks(), out)


def test_P6_non_fast_forward_leaves_no_mark(st):
    """origin/main ушёл вперёд на другое (HEAD не потомок): набор файлов хука (`remote..local`, 2 точки) шире ручного (`origin/main...HEAD`, 3 точки)."""
    st.g('checkout', '-q', '-b', 'side', st.base)
    (st.repo / 'tools' / 'ops' / 'drugoe.txt').write_text('main ушёл\n')
    st.commit('main ушёл')
    side = st.sha()
    st.g('checkout', '-q', 'main')
    st.g('update-ref', 'refs/remotes/origin/main', side)
    r = st.manual()
    assert st.marks() == [] and 'не потомок' in r.stdout, (st.marks(), r.stdout)
    h = st.hook(st.head, side)
    assert 'повторно не гоняю' not in h.stdout


def test_P6b_hook_set_wider_than_label_is_refused(st):
    """Метка про один набор файлов, а набор хука (`remote..local`) другой — отказ, даже если SHA совпали (страховка к проверке «потомок»)."""
    st.manual()
    p = st.metki / f'{st.head}-{st.base}.json'
    m = json.loads(p.read_text())
    m['files'] = pc.metka_files(['tools/ops/chk.py', 'drugoj.txt'])      # метка про другой набор, чем у хука (у хука — один chk.py)
    p.write_text(json.dumps(m))
    h = st.hook()
    assert 'повторно не гоняю' not in h.stdout, h.stdout


def test_P7_forged_nan_time_in_real_hook(st):
    st.manual()
    p = st.metki / f'{st.head}-{st.base}.json'
    p.write_text(p.read_text().replace(str(json.loads(p.read_text())['t']), 'NaN'))
    h = st.hook()
    assert 'повторно не гоняю' not in h.stdout and st.runs() == 2, h.stdout


def test_P9_unsigned_forged_mark_passes_known_limit(st):
    """Известное и принятое: подпись метки не требуем (подделка по всем правилам = то же, что `--no-verify`, решение r4). Тест фиксирует границу, чтобы её не забыли."""
    st.metki.mkdir(parents=True, exist_ok=True)
    changed = pc.changed_files(str(st.repo), [], io.StringIO(''))
    (st.metki / f'{st.head}-{st.base}.json').write_text(mark_body(st.head, st.base, changed))
    h = st.hook()
    assert 'повторно не гоняю' in h.stdout, h.stdout


# ───── три теста на мутации, которые пережили приёмку r4 (priemka-r4-metka-2.md: M10, M12+M14, M18) ─────

@pytest.mark.parametrize('delta', [10 ** 6, 3600, 120])
def test_future_time_is_refused(tmp_path, monkeypatch, delta):
    """M10: метка с временем в будущем (дальше минутного допуска на часы) живёт вечно — «возраст» отрицательный и никогда не больше 6 ч. Отказ."""
    monkeypatch.setenv('PREPUSH_METKA_DIR', str(tmp_path))
    head, base, fl = 'a' * 40, 'b' * 40, ['a.txt']
    line = f'refs/heads/main {head} refs/heads/main {base}'
    (tmp_path / f'{head}-{base}.json').write_text(mark_body(head, base, fl, t=int(time.time()) + delta))
    assert pc.metka_ok([line], fl) == ''
    (tmp_path / f'{head}-{base}.json').write_text(mark_body(head, base, fl, t=int(time.time()) + 10))
    assert pc.metka_ok([line], fl) != '', 'контроль: расхождение часов до минуты метку не портит'


def test_hook_run_leaves_no_mark(st):
    """M12+M14: прогон ПО ХУКУ метки не пишет. Хук проверил local_sha из протокола, а метка снималась бы с HEAD и origin/main копии — они могут быть другими.
    Защит две (`not protokol` и `not from_git_hook`), по одной они равнозначны — тест ловит снятие обеих."""
    h = st.hook()                                                      # метки нет → хук гонит всё, прогон чистый
    assert h.returncode == 0 and st.runs() == 1 and 'проверок CI по ним' in h.stdout, h.stdout
    assert st.marks() == [], 'ДЫРА: прогон по хуку оставил метку'
    h = subprocess.run([sys.executable, str(SCRIPT), '--stdin-refs', '--budget', '60'], cwd=st.repo, env=st.env,
                       input=f'refs/heads/main {st.head} refs/heads/main {st.base}\n', capture_output=True, text=True, timeout=300)
    assert h.returncode == 0 and st.marks() == [], 'ДЫРА: прогон с --stdin-refs оставил метку'


def test_e2e_failure_leaves_no_mark(st, monkeypatch, capsys):
    """M18: быстрые проверки чисты, но затребованный --e2e упал (rc≠0) — метки нет. e2e подменён (docker не нужен); контроль — зелёный e2e метку оставляет."""
    for k in ('PREPUSH_STATE', 'PREPUSH_METKA_DIR', 'PREPUSH_NO_MEMORY'):
        monkeypatch.setenv(k, st.env[k])
    seen = []
    monkeypatch.setattr(pc, 'e2e_cherez_ochered', lambda root, specs: seen.append(specs) or 1)
    argv = ['--budget', '60', '--root', str(st.repo), '--e2e', '--e2e-spec', 'e2e/x.spec.ts']
    assert pc.main(argv) == 1 and seen == [['e2e/x.spec.ts']] and st.marks() == [], capsys.readouterr().out
    monkeypatch.setattr(pc, 'e2e_cherez_ochered', lambda root, specs: seen.append(specs) or 0)
    assert pc.main(argv) == 0 and len(seen) == 2 and len(st.marks()) == 1, 'контроль: зелёный e2e — метка есть'


def test_P10_mark_is_written_after_e2e_in_code():
    """Метку пишем после e2e (r4, замечание): в тексте main() вызов metka_put позже вызова e2e_cherez_ochered."""
    src = Path(pc.__file__).read_text(encoding='utf-8')
    main_src = src[src.index('def main(argv'):]
    assert main_src.index('e2e_cherez_ochered(root') < main_src.index('metka_put(root')
