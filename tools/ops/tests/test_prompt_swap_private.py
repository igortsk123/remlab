"""Z118 · prompt_swap с закрытым репо: выбор рабочей копии, SHA закрытого репо из MANIFEST живого снимка, каталог читается из закрытой папки, наложение — коммитом в закрытом репо.
Без сети, снимков и моделей; мини-репо во временной папке."""
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

OPS = Path(__file__).resolve().parents[1]
REPO = OPS.parents[1]
sys.path.insert(0, str(OPS))
import prompt_swap as S  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='нет git')

SHA40 = 'a' * 40
MANIFEST_S = '# MANIFEST\n- закрытый репо: /x/remlab-private, SHA **%s** (промпты /try и всё tools/floorplan/prompty/ — оттуда)\n' % SHA40


@pytest.fixture(autouse=True)
def _git_env(monkeypatch):
    for k in [k for k in os.environ if k.startswith('GIT_')]:
        monkeypatch.delenv(k)
    for k, v in dict(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@e.invalid',
                     GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@e.invalid').items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv('REMLAB_PRIVATE_DIR', raising=False)


def g(repo, *a):
    return subprocess.run(['git', '-C', str(repo), *a], capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip()


@pytest.fixture()
def mir(tmp_path):
    """osn — основной репо БЕЗ каталога промптов (как после Э3); priv — закрытый репо с настоящим каталогом."""
    osn = tmp_path / 'osn'
    (osn / 'tools/floorplan/rules').mkdir(parents=True)
    for f in ('tools/floorplan/prompty_aktivnye.py', 'tools/floorplan/rules/tipy_pomeshchenij.json'):
        shutil.copy(REPO / f, osn / f)
    g(osn, 'init', '-q', '-b', 'main')
    g(osn, 'add', '-A')
    g(osn, 'commit', '-qm', 'osn')
    priv = tmp_path / 'priv'
    priv.mkdir()
    shutil.copytree(REPO / S.KATALOG_REPO, priv / S.KATALOG_REPO)
    g(priv, 'init', '-q', '-b', 'main')
    g(priv, 'add', '-A')
    g(priv, 'commit', '-qm', 'priv')
    return osn, priv


def test_zakrytyj_repo_argument_potom_okruzhenie(monkeypatch, tmp_path):
    assert S.zakrytyj_repo(SimpleNamespace(private_repo=None)) is None
    monkeypatch.setenv('REMLAB_PRIVATE_DIR', str(tmp_path / 'e'))
    assert S.zakrytyj_repo(SimpleNamespace(private_repo=None)) == str(tmp_path / 'e')
    assert S.zakrytyj_repo(SimpleNamespace(private_repo=str(tmp_path / 'a'))) == str(tmp_path / 'a')


def test_sha_zakrytogo_iz_manifest(tmp_path):
    assert S.sha_zakrytogo_zhivogo(str(tmp_path)) is None                 # нет MANIFEST
    (tmp_path / 'MANIFEST.md').write_text('# MANIFEST\n- прочее\n', encoding='utf-8')
    assert S.sha_zakrytogo_zhivogo(str(tmp_path)) is None                 # снимок собран без закрытого репо — прежний путь
    (tmp_path / 'MANIFEST.md').write_text(MANIFEST_S, encoding='utf-8')
    assert S.sha_zakrytogo_zhivogo(str(tmp_path)) == SHA40


def test_manifest_stroka_stroitelya_razbiraetsya(tmp_path):
    """Строку пишет make_snapshot_sha; если её формат поменяют — замена промпта не найдёт закрытый SHA, этот тест краснеет первым."""
    src = (OPS / 'make_snapshot_sha.py').read_text(encoding='utf-8')
    assert "'- закрытый репо: %s, SHA **%s** (" in src
    (tmp_path / 'MANIFEST.md').write_text('- закрытый репо: %s, SHA **%s** (xx)\n' % ('/p/q r', SHA40), encoding='utf-8')
    assert S.sha_zakrytogo_zhivogo(str(tmp_path)) == SHA40


def test_plan_chitaet_katalog_iz_zakrytogo(mir, tmp_path):
    osn, priv = mir
    PA = S.katalog_modul(str(osn))
    tekst = PA.bajty('opus', katalog=priv / S.KATALOG_REPO)
    novyj = tmp_path / 'PROMPT-opus-v99-checked.md'
    novyj.write_bytes(tekst + b'\nnovaya\n')
    P = S.plan_zameny(str(osn), 'opus', str(novyj), None, str(priv))
    assert P['versiya'] == 'v99' and S.KATALOG_REPO + '/opus/v99.md' in P['fajly'] and S.KATALOG_REPO + '/AKTIVNYE.json' in P['fajly']
    assert P['staraya'] == PA.aktivnye(priv / S.KATALOG_REPO)['opus']['versiya']


def test_plan_bez_zakrytogo_podskazyvaet(mir, tmp_path):
    osn, _ = mir
    f = tmp_path / 'PROMPT-opus-v99-checked.md'
    f.write_bytes(b'x')
    with pytest.raises(S.Stop, match='--private-repo'):
        S.plan_zameny(str(osn), 'opus', str(f))
    pusto = tmp_path / 'pusto'
    pusto.mkdir()
    with pytest.raises(S.Stop, match='закрытом репо нет каталога'):
        S.plan_zameny(str(osn), 'opus', str(f), None, str(pusto))        # закрытая копия без каталога — отдельное сообщение


def test_nalozhenie_v_zakrytom_repo(mir, tmp_path):
    osn, priv = mir
    PA = S.katalog_modul(str(osn))
    tekst = PA.bajty('opus', katalog=priv / S.KATALOG_REPO)
    novyj = tmp_path / 'PROMPT-opus-v99-checked.md'
    novyj.write_bytes(tekst + b'\nnovaya\n')
    P = S.plan_zameny(str(osn), 'opus', str(novyj), None, str(priv))
    baza = g(priv, 'rev-parse', 'HEAD')
    glavnyj_do = g(osn, 'rev-parse', 'HEAD')
    ov = S.kommit_poverh(str(priv), baza, {**P['drugoj'], **P['fajly']}, str(tmp_path / 'index'), 'x')
    assert g(priv, 'rev-parse', ov + '^') == baza                           # поверх закрытого SHA живого снимка
    assert g(priv, 'show', '%s:%s/opus/v99.md' % (ov, S.KATALOG_REPO)) == (tekst + b'\nnovaya\n').decode('utf-8').strip()
    assert g(priv, 'rev-parse', 'HEAD') == baza and g(osn, 'rev-parse', 'HEAD') == glavnyj_do   # рабочие копии и ветки не тронуты
    assert S.KATALOG_REPO + '/opus/v99.md' not in g(osn, 'ls-tree', '-r', '--name-only', 'HEAD')   # в основной репо промпт не попал (не ls-files: этот признак у prepush значит скан всего репо)


def test_pomoshchnik_komandnoj_stroki():
    p = subprocess.run([sys.executable, str(OPS / 'prompt_swap.py'), '--help'], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert p.returncode == 0 and '--private-repo' in p.stdout
