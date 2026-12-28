"""Z180-n2 К5: napr-puti и puti.tsv — какому направлению принадлежит файл."""
import io
import os
import subprocess
import sys

import pytest

PAPKA = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor', 'napravleniya')
sys.path.insert(0, PAPKA)
import napr_puti as NP  # noqa: E402

TABLICA = os.path.join(PAPKA, 'puti.tsv')


def tab(tmp_path, text):
    p = tmp_path / 't.tsv'
    p.write_text(text, encoding='utf-8')
    return str(p)


def zapusk(argv):
    out = io.StringIO()
    rc = NP.main(argv, out)
    return rc, out.getvalue()


def test_nastoyashchaya_tablica_cela():
    pravila = NP.zagruzit(TABLICA)
    assert {n for n, _ in pravila} == {0, 1, 2, 3, 4, 5, 6, 7}                     # у каждого направления есть маски
    assert len({m for _, m in pravila}) == len(pravila)                           # маска не повторяется


@pytest.mark.parametrize('put,ozhidaemo', [
    ('tools/direktor/ad2/zhurnal.py', 1),
    ('tools/direktor/napravleniya/napr.py', 1),
    ('tools/ops/tests/test_ad2_dostavka.py', 1),                                  # общая папка тестов — по имени файла
    ('tools/ops/tests/test_napr_marshrut.py', 1),
    ('tools/ops/tests/test_azure_guard.py', 6),
    ('tools/ops/tests/test_salad_pool.py', 6),
    ('tools/ops/tests/test_disk_mesto.py', 4),                                    # остальное в tools/ops — №4
    ('tools/ops/ci_runner.sh', 4),
    ('tools/scout/konveyer/shag.py', 2),
    ('tools/scout/salad/run.py', 2),
    ('tools/scout/mesh_dims.py', 2),                                              # «dims» в имени — но это меш: mesh_* конкретнее
    ('tools/scout/enrich.py', 7),
    ('tools/scout/footprint.py', 7),
    ('tools/scout/002-dims-evidence.sql', 7),
    ('tools/scout/tests/test_feed_guard.py', 7),
    ('tools/scout/trial_hero.py', 5),
    ('tools/scout/clore/a.py', 6),
    ('app/lk/page.tsx', 3),
    ('docs/partner-api-v1/a.md', 3),                                              # длиннее общей docs/
    ('docs/other.md', 0),
    ('.memory_bank/plan-zadach.md', 0),
    ('.github/workflows/ci.yml', 4),
    ('lib/trial/x.ts', 5),
    ('tools/azure/bot/a.py', 6),
    ('./tools/azure/bot/a.py', 6),                                                # «./» в начале не мешает
    ('.github/workflows/ci.yml', 4),                                              # точка в имени папки не съедается
])
def test_nastoyashchie_maski(put, ozhidaemo):
    pravila = NP.zagruzit(TABLICA)
    n, status, _ = NP.opredelit(put, pravila)
    assert (n, status) == (ozhidaemo, 'ok'), (put, n, status)


def test_nichej_i_spor(tmp_path):
    t = tab(tmp_path, '1\ta/b*\n2\ta/*c\n3\tx/\n')
    pravila = NP.zagruzit(t)
    assert NP.opredelit('q/z.py', pravila) == (None, 'nichej', [])
    n, status, top = NP.opredelit('a/bc', pravila)                                # обе маски по 3 буквы без «*»
    assert n is None and status == 'spor' and {x for x, _ in top} == {1, 2}
    assert NP.opredelit('a/bxx', pravila)[:2] == (1, 'ok')
    assert NP.opredelit('x/y', pravila)[:2] == (3, 'ok')


def test_bitaya_tablica_otkaz_a_ne_tihij_propusk(tmp_path):
    for plohaya in ('1\n', '9\ta/\n', 'x\ta/\n', '1\ta/\tlishnee\n', '1\t a/\n', '1\ta/\n2\ta/\n'):
        with pytest.raises(ValueError):
            NP.zagruzit(tab(tmp_path, plohaya))
    rc, _ = zapusk(['--tablica', tab(tmp_path, '9\ta/\n'), 'a/b'])
    assert rc == 2


def test_komandnaya_stroka_fajly_i_chuzhoe(tmp_path):
    t = tab(tmp_path, '1\td1/\n2\td2/\n0\td0/\n')
    rc, o = zapusk(['--tablica', t, 'd1/a', 'd0/b'])
    assert rc == 0 and 'd1/a\t1' in o and 'd0/b\t0' in o
    rc, o = zapusk(['--tablica', t, '--napr', '1', 'd1/a', 'd0/b'])                # общее «0» не чужое
    assert rc == 0
    rc, o = zapusk(['--tablica', t, '--napr', '1', 'd1/a', 'd2/c'])
    assert rc == 1 and 'чужое для №1' in o and 'd2/c (№2)' in o
    rc, o = zapusk(['--tablica', t, '--napr', '1', 'd1/a', 'net/e'])               # ничьё важнее чужого: код 3
    assert rc == 3 and 'ничьих 1' in o
    rc, _ = zapusk(['--tablica', t, '--napr', '8', 'd1/a'])
    assert rc == 2


def test_git_diapazon_i_pokrytie(tmp_path, monkeypatch):
    r = tmp_path / 'repo'
    r.mkdir()

    def git(*a):
        x = subprocess.run(['git', '-C', str(r), '-c', 'user.name=t', '-c', 'user.email=t@t', *a], capture_output=True, text=True)
        assert x.returncode == 0, x.stderr
    git('init', '-q', '-b', 'main')
    (r / 'd1').mkdir()
    (r / 'd1' / 'a.txt').write_text('a')
    git('add', '.')
    git('commit', '-q', '-m', 'A')
    (r / 'd2').mkdir()
    (r / 'd2' / 'b.txt').write_text('b')
    (r / 'd1' / 'c.txt').write_text('c')
    (r / 'zz.txt').write_text('z')
    git('add', '.')
    git('commit', '-q', '-m', 'B')
    t = tab(tmp_path, '1\td1/\n2\td2/\n')
    monkeypatch.chdir(r)
    rc, o = zapusk(['--tablica', t, '--git', 'HEAD~1..HEAD', '--napr', '1'])
    assert rc == 3 and 'zz.txt\tnichej' in o and 'd2/b.txt\t2' in o and 'd1/c.txt\t1' in o
    rc, o = zapusk(['--tablica', t, '--pokrytie', 'HEAD'])
    assert rc == 3 and 'файлов 4 · с направлением 3 · ничьих 1' in o
    rc, o = zapusk(['--tablica', t, '--git', 'HEAD~5..HEAD'])                      # нет такого коммита
    assert rc == 2


def test_nastoyashchaya_tablica_pokryvaet_osnovu_delenia():
    """Папки из 4-го поля delenie-astra-1228.tsv (опорные) не должны остаться без направления или попасть чужому."""
    pravila = NP.zagruzit(TABLICA)
    for put, n in [('tools/direktor/x.py', 1), ('tools/scout/konveyer/x.py', 2), ('tools/assets/x.py', 2), ('app/api/partner/x.ts', 3), ('lib/partner-api/x.ts', 3),
                   ('components/lk/x.tsx', 3), ('infra/server/x', 4), ('infra/test-env/x', 4), ('infra/vorota/x', 4), ('deploy.sh', 4), ('caddy/Caddyfile', 4),
                   ('app/try/x.tsx', 5), ('app/api/trial/x.ts', 5), ('components/trial/x.tsx', 5), ('tools/floorplan/x.py', 5), ('services/planner-solver/x.py', 5),
                   ('infra/azure-guard/x', 6), ('tools/ops/salad_x.py', 6), ('infra/ci-runner/x', 4)]:
        assert NP.opredelit(put, pravila)[:2] == (n, 'ok'), put
