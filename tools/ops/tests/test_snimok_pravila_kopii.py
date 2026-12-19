"""Сверка правил для копий git (wt-*), срезов кода Salad/Clore (code.tar) и плоских снимков без tools/ — tools/ops/snimok_pravila.py
(T-20261219-staryj-snimok, TG 8103; продолжение). Временный git и временные папки; сеть, платное, живые снимки не трогаются.
Плоские JSON по карте сборщика (снимок без tools/) · правка сборщика применяется к main (storozh_rules.json) · копия отстала / собственная правка ветки не отставание /
после подтяжки всё сходится · срез code.tar (в т.ч. tools/assets/_data → data) · тексты отказа · осознанное отставание · не сверено."""
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(OPS))
import snimok_pravila as SP  # noqa: E402

SROKI = 'tools/floorplan/sroki.json'
UCHETKI = 'tools/floorplan/rules/uchetki.json'
PACKED = 'tools/assets/_data/flat3d/x-rules.json'
DATA = 'data/flat3d/x-rules.json'
STOROZH_REPO = 'tools/floorplan/etazhi/storozh_rules.json'
NOMERA_REPO = 'tools/floorplan/etazhi/rules/nomera.json'
STOROZH_MAIN = '{\n    "enabled": false,\n    "module_dir": "..",\n    "porog": 5\n}\n'
STOROZH_SNAP = '{\n    "enabled": true,\n    "module_dir": "tools/floorplan",\n    "porog": 5\n}\n'


def git(repo, *a):
    subprocess.run(['git', '-C', str(repo), '-c', 'user.name=t', '-c', 'user.email=t@t', *a], check=True, capture_output=True)


def zapis(repo, files):
    for f, t in files.items():
        p = Path(repo) / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(t), encoding='utf-8')


@pytest.fixture
def repo(tmp_path):
    """main: sroki a=1, uchetki n=1, data/flat3d/x-rules k=1 (+ упакованная копия). Ветка wt отходит от этой точки; потом main меняет sroki и x-rules."""
    r = tmp_path / 'repo'
    r.mkdir()
    git(r, 'init', '-q', '-b', 'main')
    zapis(r, {SROKI: {'a': 1}, UCHETKI: {'n': 1}, DATA: {'k': 1}, PACKED: {'k': 1}})
    git(r, 'add', '.')
    git(r, 'commit', '-q', '-m', 'base')
    git(r, 'branch', 'wt')
    zapis(r, {SROKI: {'a': 2}, DATA: {'k': 2}, PACKED: {'k': 2}})
    git(r, 'commit', '-q', '-am', 'main меняет правила')
    git(r, 'checkout', '-q', 'wt')
    return r


def srez(repo, sha):
    return subprocess.run(['git', '-C', str(repo), 'archive', sha], capture_output=True, check=True).stdout


def head(repo):
    return subprocess.run(['git', '-C', str(repo), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()


def test_derevo_otstalo(repo):
    r = SP.proverit_derevo(repo, 'main')
    assert not r['ok']
    nazv = ' '.join(r['rashozhdeniya'])
    assert SROKI in nazv and PACKED in nazv


def test_sobstvennaya_pravka_vetki_ne_otstavanie(repo):
    git(repo, 'merge', '-q', '--no-edit', 'main')
    zapis(repo, {UCHETKI: {'n': 99}})   # main uchetki не менял
    git(repo, 'commit', '-q', '-am', 'правка ветки')
    r = SP.proverit_derevo(repo, 'main')
    assert r['ok'], r['rashozhdeniya']


def test_nepodtyanutaya_pravka_ne_ploha_poka_main_ne_menyal(repo):
    zapis(repo, {UCHETKI: {'n': 99}})
    r = SP.proverit_derevo(repo, 'main')
    assert not any(UCHETKI in x for x in r['rashozhdeniya'])


def test_derevo_posle_podtyazhki_shoditsya(repo):
    git(repo, 'merge', '-q', '--no-edit', 'main')
    assert SP.proverit_derevo(repo, 'main')['ok']


def test_pravka_na_diske_poverh_aktualnoj_main_svoya(repo):
    git(repo, 'merge', '-q', '--no-edit', 'main')   # ответвление теперь = main: правка на диске — своя, не отставание
    zapis(repo, {SROKI: {'a': 1}})
    assert SP.proverit_derevo(repo, 'main')['ok']


def test_srez_otstal_i_packed(repo):
    r = SP.proverit_srez(srez(repo, head(repo)), repo, head(repo), 'main')
    assert not r['ok']
    nazv = ' '.join(r['rashozhdeniya'])
    assert SROKI in nazv and PACKED in nazv, nazv


def test_srez_posle_podtyazhki_ok(repo):
    git(repo, 'merge', '-q', '--no-edit', 'main')
    assert SP.proverit_srez(srez(repo, head(repo)), repo, head(repo), 'main')['ok']


def test_srez_ne_pishet_v_repo_i_ne_vyhodit_za_papku(repo):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as tf:
        info = tarfile.TarInfo('../vne.json')
        info.size = 2
        tf.addfile(info, io.BytesIO(b'{}'))
    r = SP.proverit_srez(buf.getvalue(), repo, head(repo), 'main')
    assert r['ok'] and r['sveren'] == 0
    assert not (repo.parent / 'vne.json').exists()


def test_otkaz_dereva_tekst_i_otstavanie(repo, monkeypatch):
    monkeypatch.delenv('SNIMOK_OTSTAVANIE', raising=False)
    t = SP.otkaz_dereva(repo, 'main')
    assert 'git rebase origin/main' in t and SROKI in t and 'SNIMOK_OTSTAVANIE' in t
    monkeypatch.setenv('SNIMOK_OTSTAVANIE', 'TG 8103: нужна старая копия')
    assert SP.otkaz_dereva(repo, 'main') == ''
    monkeypatch.setenv('SNIMOK_OTSTAVANIE', 'просто так')
    assert SP.otkaz_dereva(repo, 'main') != ''


def test_otkaz_sreza_tekst_i_ok(repo, monkeypatch):
    monkeypatch.delenv('SNIMOK_OTSTAVANIE', raising=False)
    t = SP.otkaz_sreza(srez(repo, head(repo)), repo, head(repo), 'main')
    assert '--code-ref origin/main' in t and 'срез кода' in t
    git(repo, 'merge', '-q', '--no-edit', 'main')
    assert SP.otkaz_sreza(srez(repo, head(repo)), repo, head(repo), 'main') == ''


def test_ne_sverieno_est_otkaz_s_prichinoj(repo, monkeypatch):
    monkeypatch.delenv('SNIMOK_OTSTAVANIE', raising=False)
    assert 'не сверены' in SP.otkaz_dereva(repo, 'net-takoj-vetki')
    assert 'не сверены' in SP.otkaz_sreza(srez(repo, head(repo)), repo, head(repo), 'net-takoj-vetki')


def chitat_main(files):
    return lambda put: files[put].encode('utf-8') if put in files else None


def plosk(root, files):
    d = Path(root) / 'plosk'
    for f, t in files.items():
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_text(t, encoding='utf-8')
    return d


MAIN_PLOSK = {STOROZH_REPO: STOROZH_MAIN, NOMERA_REPO: json.dumps({'x': 1})}


def test_plosky_snimok_bez_tools_sveryaetsya(tmp_path):
    d = plosk(tmp_path, {'storozh_rules.json': STOROZH_SNAP, 'rules/nomera.json': json.dumps({'x': 1})})
    assert not (d / 'tools').exists()
    r = SP.proverit(d, chitat_main(MAIN_PLOSK))
    assert r['ok'] and r['sveren'] == 2, r


def test_plosky_snimok_staroe_pravilo_otkaz(tmp_path):
    d = plosk(tmp_path, {'storozh_rules.json': STOROZH_SNAP, 'rules/nomera.json': json.dumps({'x': 0})})
    r = SP.proverit(d, chitat_main(MAIN_PLOSK))
    assert r['rashozhdeniya'] == ['rules/nomera.json: файл правил в снимке не такой, как в main']


def test_pravka_sborshchika_ne_rashozhdenie_a_staroe_chislo_da(tmp_path):
    d = plosk(tmp_path, {'storozh_rules.json': STOROZH_SNAP.replace('"porog": 5', '"porog": 4')})
    r = SP.proverit(d, chitat_main(MAIN_PLOSK))
    assert r['rashozhdeniya'] == ['storozh_rules.json: файл правил в снимке не такой, как в main']


def test_plosky_snimok_cherez_cli(tmp_path, monkeypatch, capsys):
    d = plosk(tmp_path, {'rules/nomera.json': json.dumps({'x': 0})})
    monkeypatch.setattr(SP, 'chitat_main_git', lambda ref, repo=SP.REPO: chitat_main(MAIN_PLOSK))
    assert SP.main([str(d)]) == 1
    assert 'rules/nomera.json' in capsys.readouterr().out


SALAD = OPS.parent / 'scout' / 'salad'


def _kit_driver():
    sys.path.insert(0, str(SALAD))
    import kit_driver
    return kit_driver


def _stage_trial():
    sys.path.insert(0, str(SALAD / 'stage'))
    import stage_trial
    return stage_trial


def test_driver_otkaz_dereva_ostanavlivaet_platnoe(monkeypatch):
    KD = _kit_driver()
    monkeypatch.setattr(SP, 'otkaz_dereva', lambda root, *a, **k: 'копия wt-x держит правила не такие, как в origin/main')
    with pytest.raises(KD.SlotRefused, match='не такие'):
        KD.pravila_dereva_require()
    monkeypatch.setattr(SP, 'otkaz_dereva', lambda root, *a, **k: '')
    KD.pravila_dereva_require()


def test_driver_proverka_stoit_v_boevom_slote(monkeypatch, tmp_path):
    KD = _kit_driver()
    (tmp_path / '777').mkdir()
    (tmp_path / '777' / 'cmdline').write_bytes(b'heavy-slot\x00--prio\x002\x00')
    monkeypatch.setenv('HEAVY_SLOT_HELD', '777')
    monkeypatch.delenv('HEAVY_SLOT_NOSLOT', raising=False)
    monkeypatch.setattr(KD, 'disk_guard_require', lambda label: None)
    zvali = []
    monkeypatch.setattr(KD, 'pravila_dereva_require', lambda: zvali.append(1))
    KD.require_slot(proc_root=str(tmp_path))
    assert zvali == [1]
    zvali.clear()
    KD.require_slot(env={'HEAVY_SLOT_HELD': '777'}, proc_root=str(tmp_path))   # свой env (тесты) — репо не трогаем
    assert zvali == []


def test_srez_nody_otkaz_i_ok(repo, monkeypatch):
    ST = _stage_trial()
    monkeypatch.setenv('SNIMOK_PRAVILA_REF', 'main')
    monkeypatch.delenv('SNIMOK_OTSTAVANIE', raising=False)
    code = {'tar': srez(repo, head(repo)), 'sha': head(repo)}
    assert '--code-ref origin/main' in ST.pravila_sreza_otkaz(code, str(repo))
    git(repo, 'merge', '-q', '--no-edit', 'main')
    code = {'tar': srez(repo, head(repo)), 'sha': head(repo)}
    assert ST.pravila_sreza_otkaz(code, str(repo)) == ''


def test_karta_snimka_est_v_sborshchike():
    karta = dict(SP.karta_snimka())
    assert karta[STOROZH_REPO] == 'storozh_rules.json' and karta[NOMERA_REPO] == 'rules/nomera.json'
