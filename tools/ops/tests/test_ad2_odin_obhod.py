"""AD2 · показанные завершения и один обход (srez.sh, dozapis, ad2-obhod.sh; аудит 16 п. 3).
Нет zadachi-pokazano.txt — срез останавливается с понятной строкой, где взять; файл опустел или потерял показанную задачу — дозапись
отказывает, база не тронута; задачи, ушедшие со 100 % или из реестра, терять можно. Два среза одной минуты — две папки.
Второй обход той же папки уходит сразу и ничего не пишет. Прерванный обход не подписывается «остальные шаги прошли»."""
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dva_zhurnala import SREZ, dump, mir_sreza  # noqa: E402
from test_ad2_sverka import AD2, baza as baza_active  # noqa: E402
from test_ad2_svodka import mir  # noqa: E402
import dozapis as dz  # noqa: E402
import store as s  # noqa: E402
import vosstanovlenie as vs  # noqa: E402


def zapusk(env, koren):
    return subprocess.run([SREZ, str(koren)], env=env, capture_output=True, text=True, timeout=60)


def test_srez_bez_pokazannyh(tmp_path):
    env = mir_sreza(tmp_path)
    assert zapusk(env, tmp_path / 'koren').returncode == 0
    (tmp_path / 'home/.local/share/remlab/zadachi-pokazano.txt').unlink()
    r = zapusk(env, tmp_path / 'koren')
    assert r.returncode == 3 and not r.stdout.strip() and 'СРЕЗ ОСТАНОВЛЕН' in r.stderr
    assert str(tmp_path / 'koren/vhod') in r.stderr and 'Пустой не создавать' in r.stderr           # назван срез, где файл ещё есть


def test_dva_sreza_odnoj_minuty(tmp_path):
    env = mir_sreza(tmp_path)
    pp = [subprocess.Popen([SREZ, str(tmp_path / 'koren')], env=env, stdout=subprocess.PIPE, text=True) for _ in range(4)]
    papki = [p.communicate(timeout=60)[0].strip() for p in pp]
    assert all(p.returncode == 0 for p in pp) and len(set(papki)) == 4
    assert all(os.path.exists(os.path.join(p, 'SHA256SUMS')) for p in papki)


def test_pokazannye_nazad_ne_uhodyat(tmp_path):
    db, _ = mir(tmp_path)                                             # Z2 — 100 % и показана
    a = tmp_path / 'vhod'
    for n, sdelat in enumerate((lambda f: f.unlink(), lambda f: f.write_text('', encoding='utf-8'), lambda f: f.write_text('Z9\n', encoding='utf-8'))):
        b = tmp_path / f'b{n}'
        shutil.copytree(a, b)
        sdelat(b / 'zadachi-pokazano.txt')
        do = dump(db)
        with pytest.raises(s.Conflict, match='повторно'):
            dz.dozapis(db, b)
        assert dump(db) == do
    b = tmp_path / 'ok'
    shutil.copytree(a, b)
    (b / 'zadachi-pokazano.txt').write_text('', encoding='utf-8')
    t = (b / 'zadachi.tsv').read_text(encoding='utf-8').splitlines()
    (b / 'zadachi.tsv').write_text('\n'.join(x.replace('\t100\t', '\t90\t') if x.startswith('Z2\t') else x for x in t) + '\n', encoding='utf-8')
    assert dz.dozapis(db, b)[1] == 'imported'                        # Z2 вернули в работу — показанной она быть перестала


def test_vtoroj_obhod_uhodit_srazu(tmp_path):
    import fcntl
    akt, _ = baza_active(tmp_path, 'dir-A')
    rab = tmp_path / 'rabota'
    (rab / 'ad2-5').mkdir(parents=True)
    do = dump(akt)
    env = dict(os.environ, AD2_PY=sys.executable, AD2_BEZ_SETI='1', AD2_IMITATOR='1', PATH='/usr/bin:/bin')
    with open(str(akt) + '.obhod.lock', 'w', encoding='utf-8') as f:      # замок — по базе (Astra 4.2)
        fcntl.flock(f, fcntl.LOCK_EX)                                # первый обход идёт
        r = subprocess.run(['bash', os.path.join(AD2, 'ad2-obhod.sh'), str(akt), str(rab), 'dir-A', 'tg-test/1'],
                           capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 75 and 'идёт другой обход' in r.stderr and dump(akt) == do and not (rab / 'vhod').exists()


def test_prervannyj_obhod_nazvan_prervannym(tmp_path, monkeypatch):
    f = tmp_path / 'sboi.jsonl'
    monkeypatch.setenv('AD2_SBOI', str(f))
    f.write_text(''.join(json.dumps(dict(vremya='2026-12-20T11:07:00+00:00', shag=sh, kod=k, hvost='')) + '\n'
                         for sh, k in (('srez', 3), ('srez', 3), ('progress', 1))), encoding='utf-8')
    db, _ = mir(tmp_path)
    with s.tx(db, True) as c:
        t = vs.stroki_svodki(c, '2026-12-20T11:00:00+00:00')
    assert t[0] == '❗ AD2: обход прерван на шаге «srez» (код 3) ×2' and t[1].endswith('(код 1), остальные шаги прошли')
