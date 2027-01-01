"""Z4113 · автоделение красной сборной (tools/ops/delenie_sborki.py) на временном репозитории: 5 задач, подставной «тест» (команда, падающая от файла).
Прогон точек — `--zapusk mestno` (na-azure в тестах не зовём); временные копии — в tmp_path, после прогона ни одной не остаётся.
  python -m pytest tools/ops/tests/test_delenie_sborki.py -q   (CI: job ops, папкой)"""
import json
import math
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import delenie_sborki as D  # noqa: E402

ENV = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}


def g(repo, *a):
    return subprocess.run(['git', '-C', str(repo), *a], capture_output=True, text=True, check=True, env=dict(os.environ, **ENV)).stdout


def kommit(repo, zag, fajl, tekst='x'):
    (repo / fajl).write_text(tekst, encoding='utf-8')
    g(repo, 'add', fajl)
    g(repo, 'commit', '-q', '-m', zag)
    return g(repo, 'rev-parse', 'HEAD').strip()


def repo_5(tmp_path, lomy=(), lom_na_baze=False):
    """База + 5 задач Z101…Z105 (по 2 коммита, у Z103 ещё коммит «свод памяти» без Z). Задача из `lomy` кладёт файл lom-<Z>: «тест» от него падает."""
    r = tmp_path / 'repo'
    r.mkdir()
    g(r, 'init', '-q', '-b', 'main')
    kommit(r, 'база', 'README', 'база')
    if lom_na_baze:
        kommit(r, 'база: сломано', 'lom-baza')
    baza = g(r, 'rev-parse', 'HEAD').strip()
    for z in ('Z101', 'Z102', 'Z103', 'Z104', 'Z105'):
        kommit(r, '%s: первая часть' % z, '%s-a.txt' % z)
        if z in lomy:
            kommit(r, '%s (круг 2): правка' % z, 'lom-%s' % z)
        else:
            kommit(r, '%s (круг 2): правка' % z, '%s-b.txt' % z)
        if z == 'Z103':
            kommit(r, 'свод памяти 01.01 (router)', 'pamyat.md')
    return r, baza, g(r, 'rev-parse', 'HEAD').strip()


TEST_LYUBOJ_LOM = 'test -z "$(ls lom-* 2>/dev/null)"'     # красный, если есть хоть один lom-*


def zapusk(r, baza, sborka, tmp_path, *testy, extra=()):
    kopii = tmp_path / 'kopii'
    argv = ['--repo', str(r), '--baza', baza, '--sborka', sborka, '--zapusk', 'mestno', '--kopii', str(kopii), '--t', '120', '--json', *extra]
    for t in testy:
        argv += ['--test', t]
    out = subprocess.run([sys.executable, os.path.join(HERE, '..', 'delenie_sborki.py'), *argv], capture_output=True, text=True, env=dict(os.environ, **ENV))
    itog = json.loads(out.stdout.strip().splitlines()[-1]) if out.stdout.strip() else None
    return out, itog


def bez_ostatkov(r, tmp_path):
    spisok = g(r, 'worktree', 'list', '--porcelain')
    assert spisok.count('worktree ') == 1, 'временные копии остались в git worktree list:\n' + spisok
    kopii = tmp_path / 'kopii'
    assert not kopii.exists() or not list(kopii.iterdir()), 'в папке копий остались: %s' % list(kopii.iterdir())


def test_gruppy_po_zadache_bez_z_prilipaet(tmp_path):
    r, baza, sborka = repo_5(tmp_path)
    gr = D.gruppy(str(r), baza, sborka)
    assert [x.zadacha for x in gr] == ['Z101', 'Z102', 'Z103', 'Z104', 'Z105']
    assert [len(x.kommity) for x in gr] == [2, 2, 3, 2, 2], 'коммит без Z («свод памяти») — к предыдущей группе'
    assert D.zadacha_kommita('Z180-pachka-p1 (круг 4): тесты') == 'Z180-pachka-p1'
    assert D.zadacha_kommita('[Z3001] правка') == 'Z3001'
    assert D.zadacha_kommita('tests(e2e): Вход (Z3155)') is None


def test_odna_vinovnaya_za_log2(tmp_path):
    r, baza, sborka = repo_5(tmp_path, lomy=('Z103',))
    out, itog = zapusk(r, baza, sborka, tmp_path, TEST_LYUBOJ_LOM)
    assert out.returncode == 0, out.stderr
    assert [x['zadacha'] for x in itog['gruppy']] == ['Z103']
    assert itog['gruppy'][0]['revert'].startswith('git revert --no-edit ') and len(itog['gruppy'][0]['revert'].split()) == 3 + 3, 'откат — все 3 коммита группы'
    # база + сборная + ⌈log2 5⌉ точек поиска + «сборная без виновной»
    assert itog['progonov'] <= 2 + math.ceil(math.log2(5)) + 1, itog
    assert itog['bez_vinovnyh'] == {'0': False}
    bez_ostatkov(r, tmp_path)


def test_dve_vinovnye_obe(tmp_path):
    r, baza, sborka = repo_5(tmp_path, lomy=('Z102', 'Z105'))
    out, itog = zapusk(r, baza, sborka, tmp_path, TEST_LYUBOJ_LOM)
    assert out.returncode == 0, out.stderr
    assert [x['zadacha'] for x in itog['gruppy']] == ['Z102', 'Z105'], itog
    assert itog['bez_vinovnyh'] == {'0': False}, 'без обеих виновных сборная зелёная'
    bez_ostatkov(r, tmp_path)


def test_dva_testa_raznye_vinovnye(tmp_path):
    r, baza, sborka = repo_5(tmp_path, lomy=('Z101', 'Z104'))
    out, itog = zapusk(r, baza, sborka, tmp_path, 'test ! -e lom-Z101', 'test ! -e lom-Z104')
    assert out.returncode == 0, out.stderr
    po = {x['zadacha']: x['testy'] for x in itog['gruppy']}
    assert po == {'Z101': ['test ! -e lom-Z101'], 'Z104': ['test ! -e lom-Z104']}, itog
    bez_ostatkov(r, tmp_path)


def test_krasnyj_uzhe_na_baze_srazu_otkaz(tmp_path):
    r, baza, sborka = repo_5(tmp_path, lomy=('Z103',), lom_na_baze=True)
    out, itog = zapusk(r, baza, sborka, tmp_path, TEST_LYUBOJ_LOM)
    assert out.returncode == 2
    assert 'красный уже на базе' in itog['prichina']
    assert itog['progonov'] == 1, 'после базы точки не гоняются'
    bez_ostatkov(r, tmp_path)


def test_novyj_test_vnutri_sborki(tmp_path):
    """Тест кладёт Z104, ломает его раньше Z102: на базе файла теста нет — это не «красный на базе», виновная — первая группа, с которой он краснеет (Z104)."""
    r, baza, sborka = repo_5(tmp_path, lomy=('Z102',))
    (r / 'tests').mkdir()
    kommit(r, 'Z106: тест без лома', 'tests/test_lom.py', "import os\n\n\ndef test_net_loma():\n    assert not os.path.exists('lom-Z102')\n")
    sborka = g(r, 'rev-parse', 'HEAD').strip()
    out, itog = zapusk(r, baza, sborka, tmp_path, 'tests/test_lom.py')
    assert out.returncode == 0, (out.stdout, out.stderr)
    assert [x['zadacha'] for x in itog['gruppy']] == ['Z106'], itog
    bez_ostatkov(r, tmp_path)


def test_zelenyj_na_sborke_otkaz(tmp_path):
    r, baza, sborka = repo_5(tmp_path)
    out, itog = zapusk(r, baza, sborka, tmp_path, TEST_LYUBOJ_LOM)
    assert out.returncode == 2 and 'зелёные' in itog['prichina'], itog


def test_suho_tolko_plan(tmp_path):
    r, baza, sborka = repo_5(tmp_path, lomy=('Z103',))
    kopii = tmp_path / 'kopii'
    out = subprocess.run([sys.executable, os.path.join(HERE, '..', 'delenie_sborki.py'), '--repo', str(r), '--baza', baza, '--sborka', sborka,
                          '--kopii', str(kopii), '--suho', '--test', 'tools/ops/tests/test_x.py::test_y'], capture_output=True, text=True, env=dict(os.environ, **ENV))
    assert out.returncode == 0, out.stderr
    assert 'групп по задаче 5' in out.stdout and 'Z103' in out.stdout and 'план: точки база, 5, 2, 3' in out.stdout, out.stdout
    assert '-m pytest -q -p no:cacheprovider tools/ops/tests/test_x.py::test_y' in out.stdout
    assert not kopii.exists(), '--suho копий не делает'
    bez_ostatkov(r, tmp_path)


def test_sborka_putyom_kopii(tmp_path):
    r, baza, sborka = repo_5(tmp_path, lomy=('Z104',))
    kop = tmp_path / 'kopiya-c1'
    g(r, 'worktree', 'add', '-q', '--detach', str(kop), sborka)
    out, itog = zapusk(r, baza, str(kop), tmp_path, TEST_LYUBOJ_LOM)
    assert out.returncode == 0 and [x['zadacha'] for x in itog['gruppy']] == ['Z104'], (out.stderr, itog)
    assert g(kop, 'rev-parse', 'HEAD').strip() == sborka and not g(kop, 'status', '--porcelain').strip(), 'копию сборной не трогает'


@pytest.mark.parametrize('test,ozhid', [
    ('tools/ops/tests/test_a.py', "py -m pytest -q -p no:cacheprovider tools/ops/tests/test_a.py"),
    ('tests/unit/x.test.ts', 'pnpm exec vitest run tests/unit/x.test.ts'),
    ('bash tools/x.sh --y', 'bash tools/x.sh --y'),
])
def test_komanda_testa(test, ozhid):
    assert D.komanda_testa(test, 'py') == ozhid


def test_net_kodov_v_vyvode_ne_provereno():
    with pytest.raises(D.NeProvereno):
        D.razobrat_vyvod('DELENIE_RC 0 0\n', 2)
    assert D.razobrat_vyvod('шум\nDELENIE_RC 1 1\nDELENIE_RC 0 0\n', 2) == {0: 0, 1: 1}


# ───────── Z4285: тесты на выжившие мутанты приёмки c7 (порядок отката, команда revert, две виновные в конце, слияния) ─────────
def repo_odin_fajl(tmp_path, lomy=()):
    """Как repo_5, но в КАЖДОЙ задаче оба коммита правят ОДИН файл Zxxx.txt (a → b): откат старого коммита раньше нового конфликтует."""
    r = tmp_path / 'repo'
    r.mkdir()
    g(r, 'init', '-q', '-b', 'main')
    kommit(r, 'база', 'README', 'база')
    baza = g(r, 'rev-parse', 'HEAD').strip()
    for z in ('Z101', 'Z102', 'Z103', 'Z104', 'Z105'):
        kommit(r, '%s: первая часть' % z, '%s.txt' % z, 'a')
        kommit(r, '%s (круг 2): правка' % z, '%s.txt' % z, 'b')
        if z in lomy:
            kommit(r, '%s (круг 3): лом' % z, 'lom-%s' % z)
    return r, baza, g(r, 'rev-parse', 'HEAD').strip()


def test_otkat_kommitov_gruppy_novye_pervymi(tmp_path):
    """Коммиты группы правят один файл: откат «старый раньше нового» конфликтует → код 3. Правильный порядок — новые первыми, сборная без виновной зелёная."""
    r, baza, sborka = repo_odin_fajl(tmp_path, lomy=('Z103',))
    out, itog = zapusk(r, baza, sborka, tmp_path, TEST_LYUBOJ_LOM)
    assert out.returncode == 0, (out.stdout, out.stderr, itog)
    assert [x['zadacha'] for x in itog['gruppy']] == ['Z103']
    assert itog['bez_vinovnyh'] == {'0': False}
    bez_ostatkov(r, tmp_path)


def test_otkat_dvuh_grupp_srazu_bez_konflikta(tmp_path):
    """Две виновные (Z102, Z104) откатываются вместе в точке «без виновных»: порядок внутри каждой группы новые первыми, иначе конфликт."""
    r, baza, sborka = repo_odin_fajl(tmp_path, lomy=('Z102', 'Z104'))
    out, itog = zapusk(r, baza, sborka, tmp_path, TEST_LYUBOJ_LOM)
    assert out.returncode == 0, (out.stdout, out.stderr, itog)
    assert [x['zadacha'] for x in itog['gruppy']] == ['Z102', 'Z104'], itog
    assert itog['bez_vinovnyh'] == {'0': False}
    bez_ostatkov(r, tmp_path)


def test_revert_komanda_poryadok_i_rabotaet(tmp_path):
    """Печатаемая команда: новые коммиты первыми, полные 12 знаков; выполненная в копии сборной она проходит без конфликта и убирает лом."""
    r, baza, sborka = repo_odin_fajl(tmp_path, lomy=('Z103',))
    gr = D.gruppy(str(r), baza, sborka)
    z103 = gr[2]
    assert len(z103.kommity) == 3
    shas = [s for s, _ in z103.kommity]
    assert D.revert_komanda(z103) == 'git revert --no-edit ' + ' '.join(s[:12] for s in reversed(shas))
    kop = tmp_path / 'kopiya-revert'
    g(r, 'worktree', 'add', '-q', '--detach', str(kop), sborka)
    r2 = subprocess.run(D.revert_komanda(z103).split(), cwd=str(kop), capture_output=True, text=True, env=dict(os.environ, **ENV))
    assert r2.returncode == 0, r2.stderr
    assert not (kop / 'lom-Z103').exists() and not (kop / 'Z103.txt').exists()
    assert (kop / 'Z104.txt').exists(), 'чужие группы не тронуты'


@pytest.mark.parametrize('lomy', [('Z104', 'Z105'), ('Z105',), ('Z101', 'Z104', 'Z105'), ('Z101', 'Z102', 'Z103', 'Z104', 'Z105')])
def test_vinovnye_v_konce_i_vse(tmp_path, lomy):
    r, baza, sborka = repo_5(tmp_path, lomy=lomy)
    out, itog = zapusk(r, baza, sborka, tmp_path, TEST_LYUBOJ_LOM)
    assert out.returncode == 0, (out.stdout, out.stderr, itog)
    assert [x['zadacha'] for x in itog['gruppy']] == list(lomy), itog
    assert itog['bez_vinovnyh'] == {'0': False}, 'без всех виновных сборная зелёная'
    bez_ostatkov(r, tmp_path)


def test_sliyanie_v_sborke_kod_vhoda(tmp_path):
    """Слияние в base..сборная — ошибка входа (код 4), ни одного прогона точек, копий нет."""
    r, baza, sborka = repo_5(tmp_path, lomy=('Z103',))
    g(r, 'checkout', '-q', '-b', 'bok', baza)
    kommit(r, 'Z900: боковая', 'bok.txt')
    g(r, 'checkout', '-q', 'main')
    g(r, 'merge', '-q', '--no-ff', '-m', 'Z901: слияние', 'bok')
    sborka_m = g(r, 'rev-parse', 'HEAD').strip()
    with pytest.raises(ValueError, match='слияния'):
        D.gruppy(str(r), baza, sborka_m)
    out, itog = zapusk(r, baza, sborka_m, tmp_path, TEST_LYUBOJ_LOM)
    assert out.returncode == 4, (out.stdout, out.stderr)
    assert 'слияния' in out.stderr and itog is None
    bez_ostatkov(r, tmp_path)


@pytest.mark.parametrize('lomy', [('Z104', 'Z105'), ('Z101', 'Z104', 'Z105')])
def test_vinovnye_v_konce_odin_fajl(tmp_path, lomy):
    """Z4285 (возврат r8, мутант M16): на repo_odin_fajl лишний откат групп правее точки не проходит «без следа» — обе/все виновные в конце находятся, копий не остаётся."""
    r, baza, sborka = repo_odin_fajl(tmp_path, lomy=lomy)
    out, itog = zapusk(r, baza, sborka, tmp_path, TEST_LYUBOJ_LOM)
    assert out.returncode == 0, (out.stdout, out.stderr, itog)
    assert [x['zadacha'] for x in itog['gruppy']] == list(lomy), itog
    bez_ostatkov(r, tmp_path)
