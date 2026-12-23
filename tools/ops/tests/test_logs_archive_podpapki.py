"""Тесты режима `--podpapki` переноса логов `tools/ops/logs_archive.py` (23.12, диск pakardev: konveyer-75 — 42 ГБ держала одна свежая мелочь).

Только временные папки и подставные данные: «HDD» — папка в tmp_path, репозиторий — свой временный git, процессы — подставные функции.
Запуск: `python -m pytest tools/ops/tests/test_logs_archive_podpapki.py -q`."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parents[2] / 'scout'))
import logs_archive as la  # noqa: E402
import remlab_tmp  # noqa: E402

remlab_tmp.use('test_logs_archive_podpapki')

DAY = 86400
NOW = time.time()
pytestmark = pytest.mark.skipif(shutil.which('rsync') is None or shutil.which('git') is None, reason='нужны rsync и git')
MB = 1024 * 1024


def mk(path: Path, files: dict, age_days: float) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    t = NOW - age_days * DAY
    for name, size in files.items():
        f = path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b'x' * size)
        os.utime(f, (t, t))
    for d in [path] + [p for p in path.rglob('*') if p.is_dir()]:
        os.utime(d, (t, t))
    return path


def touch_now(path: Path) -> None:
    path.write_bytes(b'y')                                          # свежий файл: поднимает и mtime каталога


def make_repo(tmp_path: Path, text: str) -> Path:
    repo = tmp_path / 'repo'
    repo.mkdir()
    subprocess.run(['git', '-C', str(repo), 'init', '-q'], check=True)
    (repo / 'plan.md').write_text(text)
    g = ['git', '-C', str(repo), '-c', 'user.email=a@b', '-c', 'user.name=t']
    subprocess.run(g + ['add', '.'], check=True)
    subprocess.run(g + ['commit', '-qm', 'x'], check=True)
    return repo


@pytest.fixture
def world(tmp_path):
    src, dst = tmp_path / 'logs', tmp_path / 'hdd'
    src.mkdir()
    repo = make_repo(tmp_path, 'прогон идёт в remlab-logs/konv/k5-ref, остальное нигде не названо\n')
    r = {'src': str(src), 'dst': str(dst), 'days': 5, 'min_hdd_free_gb': 0, 'never': [], 'podpapki': True, 'podpapki_min_gb': 0.0}
    return src, dst, repo, r


def cands(r, repo, **kw):
    kw.setdefault('busy', lambda p: '')
    kw.setdefault('live', lambda: {})
    return la.candidates(r, str(repo), now=NOW, **kw)


def build_konv(src: Path) -> Path:
    """Образец konveyer-75: папка, в которой один свежий файл, и подпапки разного возраста и судьбы."""
    k = src / 'konv'
    mk(k / 'k5-old', {'a.bin': 4000, 'deep/b.bin': 1000}, 9)         # старая, никем не названа → уедет
    mk(k / 'k5-ref', {'a.bin': 3000}, 9)                              # старая, но путь на неё в плане → останется
    mk(k / 'k5-fresh', {'a.bin': 2000}, 9)                            # внутри свежий файл → останется
    touch_now(k / 'k5-fresh' / 'new.bin')
    mk(k / 'k3-live', {'a.bin': 2500}, 9)                             # вход живого прогона → останется
    mk(k / 'k3-busy', {'a.bin': 2500}, 9)                             # процесс внутри → останется
    mk(k / 'k3-wt', {'a.bin': 100}, 9)
    (k / 'k3-wt' / '.git').write_text('gitdir: x')                    # рабочая копия git → останется
    for q in (k / 'k3-wt' / '.git', k / 'k3-wt'):                     # файл .git поднял mtime каталога — вернуть, иначе «свежая» скроет проверку рабочей копии
        os.utime(q, (NOW - 9 * DAY, NOW - 9 * DAY))
    mk(k / 'tiny', {'a.bin': 10}, 9)
    touch_now(k / 'journal.log')                                      # свежий одиночный файл в самой папке: из-за него папка «свежая»
    return k


def test_default_mode_keeps_whole_fresh_folder(world):
    src, dst, repo, r = world
    build_konv(src)
    r.pop('podpapki')
    todo, skipped = cands(r, repo)
    assert names(todo) == []
    assert 'свежая' in dict(skipped)['konv']


def names(lst):
    return sorted(c['name'] if isinstance(c, dict) else c[0] for c in lst)


def test_podpapki_moves_old_subdirs_only(world):
    src, dst, repo, r = world
    build_konv(src)
    live = {'konv/k3-live': 'процесс pid 1: пишет туда'}
    busy = lambda p: 'pid 2: cwd внутри' if p.endswith('k3-busy') else ''     # noqa: E731
    todo, skipped = cands(r, repo, live=lambda: live, busy=busy)
    assert names(todo) == ['konv/k5-old', 'konv/tiny']
    sk = dict(skipped)
    assert 'ссылка' in sk['konv/k5-ref'] and 'живого прогона' in sk['konv/k3-live'] and 'занята' in sk['konv/k3-busy']
    assert 'konv/k5-fresh' not in sk and 'konv/k3-wt' not in sk               # свежие и рабочие копии — молча, как в обычном режиме
    c = next(x for x in todo if x['name'] == 'konv/k5-old')
    assert c['total'] == 5000 and c['sub_of'] == 'konv' and c['path'] == str(src / 'konv' / 'k5-old')


def test_min_size_threshold_skips_small(world):
    src, dst, repo, r = world
    build_konv(src)
    r['podpapki_min_gb'] = 4500 / la.GB
    todo, _ = cands(r, repo)
    assert names(todo) == ['konv/k5-old']


def test_name_only_mention_of_top_does_not_hold_subdirs(world):
    """Старая папка названа в плане только по имени — в обычном режиме держится целиком; подпапки без пути в плане уезжают, названная путём — остаётся."""
    src, dst, repo, r = world
    mk(src / 'konv2' / 'a-old', {'a.bin': 100}, 9)
    mk(src / 'konv2' / 'b-old', {'a.bin': 100}, 9)
    os.utime(src / 'konv2', (NOW - 9 * DAY, NOW - 9 * DAY))          # сама папка старая — держит её только имя в плане
    (repo / 'plan.md').write_text('смотри remlab-logs/konv2 и remlab-logs/konv2/b-old\n')
    g = ['git', '-C', str(repo), '-c', 'user.email=a@b', '-c', 'user.name=t']
    subprocess.run(g + ['commit', '-qam', 'y'], check=True)
    todo, skipped = cands(r, repo)
    assert names(todo) == ['konv2/a-old']
    sk = dict(skipped)
    assert 'ссылка' in sk['konv2'] and 'ссылка' in sk['konv2/b-old']


def test_live_path_on_top_folder_holds_everything(world):
    src, dst, repo, r = world
    build_konv(src)
    todo, skipped = cands(r, repo, live=lambda: {'konv/': 'pid 7: out_root=…/konv'})
    assert names(todo) == []
    assert 'подпапки не разбираю' in dict(skipped)['konv']


def test_never_protected_and_links_are_not_split(world):
    src, dst, repo, r = world
    r['never'] = ['konv']
    build_konv(src)
    os.symlink(src / 'konv' / 'k5-old', src / 'konv' / 'link-sub')
    todo, _ = cands(r, repo)
    assert names(todo) == []                                          # never — папка в разбор подпапок не попадает
    r['never'] = []
    todo, _ = cands(r, repo)
    assert 'konv/link-sub' not in names(todo)                         # ссылка — уже перенесена


def test_old_top_folder_is_still_moved_whole_not_split(world):
    src, dst, repo, r = world
    mk(src / 'old-top' / 'x', {'a.bin': 500}, 9)
    os.utime(src / 'old-top', (NOW - 9 * DAY, NOW - 9 * DAY))
    todo, _ = cands(r, repo)
    assert names(todo) == ['old-top'] and 'sub_of' not in todo[0]


def test_move_one_moves_subdir_and_leaves_symlink(world):
    src, dst, repo, r = world
    build_konv(src)
    todo, _ = cands(r, repo)
    c = next(x for x in todo if x['name'] == 'konv/k5-old')
    ok, line = la.move_one(c, r, now=NOW, busy=lambda p: '', live=lambda: {})
    assert ok, line
    p = src / 'konv' / 'k5-old'
    assert p.is_symlink() and os.path.realpath(p) == str(dst / 'konv' / 'k5-old')
    assert (dst / 'konv' / 'k5-old' / 'deep' / 'b.bin').stat().st_size == 1000
    assert (src / 'konv' / 'journal.log').exists() and not (src / 'konv').is_symlink()      # папка осталась настоящей
    assert (src / 'konv' / 'k5-ref' / 'a.bin').exists()                                      # соседи на месте


def test_move_one_rechecks_live_path_on_subdir_and_on_top(world):
    src, dst, repo, r = world
    build_konv(src)
    todo, _ = cands(r, repo)
    c = next(x for x in todo if x['name'] == 'konv/k5-old')
    ok, line = la.move_one(c, r, now=NOW, busy=lambda p: '', live=lambda: {'konv/k5-old': 'pid 3'})
    assert not ok and 'живого прогона' in line and (src / 'konv' / 'k5-old' / 'a.bin').exists()
    ok, line = la.move_one(c, r, now=NOW, busy=lambda p: '', live=lambda: {'konv/': 'pid 4'})
    assert not ok and 'живого прогона' in line and not (src / 'konv' / 'k5-old').is_symlink()


def test_move_one_refuses_when_fresh_file_appeared(world):
    src, dst, repo, r = world
    build_konv(src)
    todo, _ = cands(r, repo)
    c = next(x for x in todo if x['name'] == 'konv/k5-old')
    touch_now(src / 'konv' / 'k5-old' / 'late.bin')
    ok, line = la.move_one(c, r, now=NOW, busy=lambda p: '', live=lambda: {})
    assert not ok and 'свежий файл' in line and not (src / 'konv' / 'k5-old').is_symlink()


def test_ne_trogat_masks_exclude_folders_and_their_subdirs(world):
    src, dst, repo, r = world
    build_konv(src)
    mk(src / 'T-20261223-live' / 'sub-old', {'a.bin': 100}, 9)          # сама папка свежая (создана сейчас) → разбор по подпапкам
    mk(src / 'T-20261222-live2', {'a.bin': 100}, 9)
    os.utime(src / 'T-20261222-live2', (NOW - 9 * DAY, NOW - 9 * DAY))
    todo, _ = cands(r, repo)
    assert {'T-20261223-live/sub-old', 'T-20261222-live2'} <= set(names(todo))        # без масок уехали бы
    r['skip'] = ['T-20261222*', 'T-20261223*']
    todo, skipped = cands(r, repo)
    assert not [n for n in names(todo) if n.startswith('T-2026122')] and 'konv/k5-old' in names(todo)
    assert 'не трогать' in dict(skipped)['T-20261222-live2']


def test_skip_glob_matches_top_part_of_sub_path():
    assert la.skip_glob('T-20261223-live/sub-old', {'skip': ['T-20261223-live']}) == 'T-20261223-live'      # точная маска, не префикс
    assert la.skip_glob('T-20261223-live', {'skip': ['T-20261223-live']}) == 'T-20261223-live'
    assert la.skip_glob('T-20261223-live2/sub', {'skip': ['T-20261223-live']}) == ''
    assert la.skip_glob('x/T-20261223-live', {'skip': ['T-20261223-live']}) == '' and la.skip_glob('a', {}) == ''


def test_move_one_refuses_masked_name(world):
    src, dst, repo, r = world
    mk(src / 'T-20261223-live' / 'sub-old', {'a.bin': 100}, 9)
    todo, _ = cands(r, repo)
    c = next(x for x in todo if x['name'] == 'T-20261223-live/sub-old')
    r['skip'] = ['T-20261223*']
    ok, line = la.move_one(c, r, now=NOW, busy=lambda p: '', live=lambda: {})
    assert not ok and 'не трогать' in line and not (src / 'T-20261223-live' / 'sub-old').is_symlink()


def test_cli_ne_trogat_flag_reaches_rules(world, monkeypatch, capsys, tmp_path):
    import json
    src, dst, repo, r = world
    mk(src / 'T-20261223-live' / 'sub-old', {'a.bin': 100}, 9)
    rules =tmp_path / 'rules2.json'
    rules.write_text(json.dumps({'archive': {'src': str(src), 'dst': str(dst), 'days': 5, 'min_hdd_free_gb': 0, 'never': []}}))
    monkeypatch.setenv('LOGS_ARCHIVE_RULES', str(rules))
    monkeypatch.setenv('LOGS_ARCHIVE_REPO', str(repo))
    monkeypatch.setattr(la, 'busy_by', lambda p, proc_root='/proc', **kw: '')
    monkeypatch.setattr(la, 'live_refs', lambda src, proc_root='/proc', heavy_dir=None, **kw: {})
    assert la.main(['--days', '5', '--podpapki', '--podpapki-min-gb', '0']) == 0
    assert 'перенесу T-20261223-live/sub-old' in capsys.readouterr().out
    assert la.main(['--days', '5', '--podpapki', '--podpapki-min-gb', '0', '--ne-trogat', 'T-20261223*,T-20261222*']) == 0
    out = capsys.readouterr().out
    assert 'перенесу T-20261223-live' not in out and 'не трогать' in out


def test_second_run_after_move_finds_nothing_new(world):
    src, dst, repo, r = world
    build_konv(src)
    todo, _ = cands(r, repo)
    for c in todo:
        assert la.move_one(c, r, now=NOW, busy=lambda p: '', live=lambda: {})[0]
    todo2, _ = cands(r, repo)
    assert names(todo2) == []


def test_src_regex_deep_groups(tmp_path):
    rx = la.src_regex(str(tmp_path / 'logs'), deep=True)
    m = rx.search(f'--out {tmp_path}/logs/konv/k5-a/x.json')
    assert m.group(1) == 'konv' and m.group(2) == 'k5-a'
    m = rx.search(f'--out {tmp_path}/logs/konv')
    assert m.group(1) == 'konv' and m.group(2) is None
    assert la.src_regex(str(tmp_path / 'logs')).search(f'{tmp_path}/logs/konv/k5-a').groups() == ('konv',)


def test_live_refs_deep_from_fake_proc(tmp_path):
    src = tmp_path / 'logs'
    src.mkdir()
    proc = tmp_path / 'proc'
    (proc / '4242').mkdir(parents=True)
    (proc / '4242' / 'cmdline').write_bytes(f'python\0run.py\0--out\0{src}/konv/k3-live/out\0'.encode())
    (proc / '4243').mkdir()
    (proc / '4243' / 'cmdline').write_bytes(f'python\0run.py\0--root\0{src}/konv2\0'.encode())
    plain = la.live_refs(str(src), proc_root=str(proc), heavy_dir=str(tmp_path / 'no'))
    assert set(plain) == {'konv', 'konv2'}                            # прежний вид: только имена первого уровня
    deep = la.live_refs(str(src), proc_root=str(proc), heavy_dir=str(tmp_path / 'no'), deep=True)
    assert {'konv', 'konv/k3-live', 'konv2', 'konv2/'} <= set(deep)
    assert la.hold_of('konv/k3-live', deep) and la.hold_of('konv2/', deep) and not la.hold_of('konv/k5-old', deep)


def test_cli_dry_run_shows_subdirs_and_apply_moves(world, monkeypatch, capsys, tmp_path):
    src, dst, repo, r = world
    build_konv(src)
    rules = tmp_path / 'rules.json'
    import json
    rules.write_text(json.dumps({'archive': {'src': str(src), 'dst': str(dst), 'days': 5, 'min_hdd_free_gb': 0, 'never': []}}))
    monkeypatch.setenv('LOGS_ARCHIVE_RULES', str(rules))
    monkeypatch.setenv('LOGS_ARCHIVE_REPO', str(repo))
    monkeypatch.setattr(la, 'busy_by', lambda p, proc_root='/proc', **kw: '')
    monkeypatch.setattr(la, 'live_refs', lambda src, proc_root='/proc', heavy_dir=None, **kw: {})
    assert la.main(['--days', '5']) == 0
    assert 'konv/k5-old' not in capsys.readouterr().out               # без ключа — по-старому
    assert la.main(['--days', '5', '--podpapki', '--podpapki-min-gb', '0']) == 0
    out = capsys.readouterr().out
    assert 'перенесу konv/k5-old' in out and 'подпапка, konv остаётся на месте' in out and not (src / 'konv' / 'k5-old').is_symlink()   # сухо: ничего не двигали
    monkeypatch.setattr(la, 'take_lock', lambda: object())
    monkeypatch.setattr(la, 'hdd_free_gb', lambda d: 1000.0)
    assert la.main(['--days', '5', '--podpapki', '--podpapki-min-gb', '0', '--apply']) == 0
    assert (src / 'konv' / 'k5-old').is_symlink() and not (src / 'konv').is_symlink() and (dst / 'konv' / 'k5-old' / 'a.bin').exists()


def age_all(path: Path, days: float) -> None:
    """Состарить папку и всё внутри, включая сами ссылки (lstat): ссылка, поставленная переносом, иначе вечно «свежая»."""
    t = NOW - days * DAY
    for dp, dn, fn in os.walk(path, topdown=False):
        for x in dn + fn:
            os.utime(os.path.join(dp, x), (t, t), follow_symlinks=False)
    os.utime(path, (t, t), follow_symlinks=False)


def neutral_plan(repo: Path) -> None:
    """У общей фикстуры в плане назван путь `remlab-logs/konv/k5-ref` — он держит папку konv; здесь нужна папка, которую никто не называет."""
    (repo / 'plan.md').write_text('ничего про логи\n')
    g = ['git', '-C', str(repo), '-c', 'user.email=a@b', '-c', 'user.name=t']
    subprocess.run(g + ['commit', '-qam', 'y'], check=True)


def test_folder_with_moved_subdir_then_whole_folder_moves_too(world):
    """Приёмка р4 (23.12): подпапку унесли (на месте ссылка на HDD), потом состарилась вся папка — раньше rsync падал с кодом 23 каждую ночь
    («could not make way for new symlink»), папка не уезжала никогда. Теперь свои ссылки обходятся и убираются: папка уезжает целиком."""
    src, dst, repo, r = world
    neutral_plan(repo)
    k = mk(src / 'konv', {'big/a.bin': 4000, 'old.log': 10}, 9)
    touch_now(k / 'journal.log')                                        # ночь 1: папка свежая, подпапка старая
    todo, _ = cands(r, repo)
    assert names(todo) == ['konv/big']
    ok, line = la.move_one(todo[0], r, now=NOW, busy=lambda p: '', live=lambda: {})
    assert ok, line
    assert (src / 'konv' / 'big').is_symlink()
    age_all(k, 9)                                                       # ночь 2: прошло время, журнал тоже старый
    todo, _ = cands(r, repo)
    assert names(todo) == ['konv'], names(todo)
    ok, line = la.move_one(todo[0], r, now=NOW, busy=lambda p: '', live=lambda: {})
    assert ok, line
    assert (src / 'konv').is_symlink() and os.readlink(src / 'konv') == str(dst / 'konv')
    assert (src / 'konv' / 'big' / 'a.bin').read_bytes() == b'x' * 4000          # читается через новую ссылку, не оборвано
    assert (dst / 'konv' / 'big' / 'a.bin').exists() and (dst / 'konv' / 'old.log').exists() and not (dst / 'konv' / 'big').is_symlink()


def test_own_links_takes_only_links_into_target_with_data(tmp_path):
    p, target = tmp_path / 'konv', tmp_path / 'hdd' / 'konv'
    p.mkdir()
    (target / 'big').mkdir(parents=True)
    (target / 'a*b').mkdir()
    (p / 'big').symlink_to(target / 'big')                                 # своя
    (p / 'a*b').symlink_to(target / 'a*b')                                 # своя, но с шаблонным знаком — rsync понял бы как маску
    (p / 'gone').symlink_to(target / 'gone')                               # ведёт в HDD, а данных там нет
    (p / 'other').symlink_to(tmp_path)                                     # чужая: в другое место
    (p / 'rel').symlink_to('../hdd/konv/big')                              # чужая: относительная
    (p / 'plain').mkdir()
    (target / 'dup').mkdir()
    (p / 'dup').symlink_to(tmp_path)                                       # чужая, хотя на HDD одноимённые данные есть: ведёт не туда
    assert la.own_links(str(p), str(target)) == ['big']


def test_subdir_move_does_not_look_for_own_links(world):
    """Исключения нужны только при переносе всей папки (в имени нет `/`); подпапка переносится как раньше."""
    src, dst, repo, r = world
    neutral_plan(repo)
    k = mk(src / 'konv' / 'sub', {'a.bin': 100}, 9)
    (dst / 'konv' / 'sub' / 'lnk').mkdir(parents=True)
    (k / 'lnk').symlink_to(dst / 'konv' / 'sub' / 'lnk')
    age_all(k, 9)
    touch_now(src / 'konv' / 'journal.log')                             # папка свежая → отбор идёт по подпапкам
    seen = []
    c = next(c for c in cands(r, repo)[0] if c['name'] == 'konv/sub')
    la.move_one(c, r, now=NOW, busy=lambda p: '', live=lambda: {}, rsync=lambda cmd: (seen.append(cmd) or (0, '')))
    assert seen and not any(x.startswith('--exclude') for x in seen[0]), seen


def test_foreign_link_inside_folder_is_not_excluded(world):
    """Ссылка не туда — прежнее поведение (rsync переносит её как есть); исключаем только свои."""
    src, dst, repo, r = world
    neutral_plan(repo)
    k = mk(src / 'konv', {'a.bin': 100}, 9)
    (k / 'other').symlink_to(src)
    age_all(k, 9)
    seen = []
    ok, line = la.move_one(next(c for c in cands(r, repo)[0] if c['name'] == 'konv'), r, now=NOW, busy=lambda p: '', live=lambda: {},
                           rsync=lambda cmd: (seen.append(cmd) or (0, '')))
    assert not any(x.startswith('--exclude') for x in seen[0]), seen
