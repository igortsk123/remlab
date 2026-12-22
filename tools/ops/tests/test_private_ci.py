"""Z118 Э2 · tools/ops/private_ci.py: клон закрытого репо по секрету (токен нигде не печатается), красный без токена, заглушки. Без сети: «закрытый репо» — мини-репо в tmp."""
import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS))
import private_ci as PC  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='нет git')

TOKEN = 'ghp_SEKRETNYJ_TOKEN_DLYA_TESTA'


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in [k for k in os.environ if k.startswith('GIT_')]:
        monkeypatch.delenv(k)
    for k, v in dict(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@e.invalid',
                     GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@e.invalid').items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv(PC.TOKEN_ENV, raising=False)
    monkeypatch.delenv('GITHUB_ENV', raising=False)


def mkrepo(path, files):
    path.mkdir(parents=True)
    for rel, data in files.items():
        f = path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    subprocess.run(['git', '-C', str(path), 'init', '-q', '-b', 'main'], check=True, stdin=subprocess.DEVNULL)
    subprocess.run(['git', '-C', str(path), 'add', '-A'], check=True, stdin=subprocess.DEVNULL)
    subprocess.run(['git', '-C', str(path), 'commit', '-q', '-m', 'x'], check=True, stdin=subprocess.DEVNULL)
    return str(path)


def test_net_tokena_krasnyj(tmp_path, capsys):
    assert PC.klon('/nikuda', tmp_path / 'd') == 1
    assert 'ТОКЕНА НЕТ' in capsys.readouterr().out


def test_token_ne_v_argv_a_v_okruzhenii():
    argv, env = PC.komanda_klona('https://x/y.git', '/d', TOKEN)
    assert TOKEN not in ' '.join(argv) and TOKEN not in env['GIT_CONFIG_VALUE_0']
    assert base64.b64decode(env['GIT_CONFIG_VALUE_0'].split()[-1]).decode() == 'x-access-token:' + TOKEN
    assert env['GIT_CONFIG_KEY_0'] == 'http.extraheader' and env['GIT_TERMINAL_PROMPT'] == '0'


def test_klon_ok_i_github_env(tmp_path, monkeypatch, capsys):
    src = mkrepo(tmp_path / 'src', {PC.PROBA: b'{}\n', 'tools/floorplan/prompty/opus/v1.md': b'x\n'})
    gh = tmp_path / 'gh_env'
    monkeypatch.setenv(PC.TOKEN_ENV, TOKEN)
    monkeypatch.setenv('GITHUB_ENV', str(gh))
    assert PC.main(['klon', '--url', src, '--dest', str(tmp_path / 'priv')]) == 0
    out = capsys.readouterr().out
    assert 'файлов 2' in out and TOKEN not in out
    assert gh.read_text(encoding='utf-8').strip() == 'REMLAB_PRIVATE_DIR=%s' % (tmp_path / 'priv').resolve()
    assert (tmp_path / 'priv' / PC.PROBA).is_file()


def test_klon_ne_tot_repo_krasnyj(tmp_path, monkeypatch, capsys):
    src = mkrepo(tmp_path / 'src', {'README.md': b'x\n'})
    monkeypatch.setenv(PC.TOKEN_ENV, TOKEN)
    assert PC.klon(src, tmp_path / 'priv') == 1
    assert 'В КЛОНЕ НЕТ' in capsys.readouterr().out


def test_klon_ne_udalsya_token_zamaskirovan(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(PC.TOKEN_ENV, TOKEN)
    assert PC.klon(str(tmp_path / 'net-takogo'), tmp_path / 'priv') == 1
    out = capsys.readouterr().out
    assert 'КЛОН НЕ УДАЛСЯ' in out and TOKEN not in out
    assert PC.maskirovat('a %s b' % TOKEN, TOKEN) == 'a *** b'


def test_zaglushki_kopiruyutsya_i_pishut_okruzhenie(tmp_path, monkeypatch, capsys):
    gh = tmp_path / 'gh_env'
    monkeypatch.setenv('GITHUB_ENV', str(gh))
    assert PC.main(['zaglushki', '--dest', str(tmp_path / 'z')]) == 0
    assert (tmp_path / 'z' / PC.PROBA).is_file() and gh.read_text(encoding='utf-8').startswith('REMLAB_PRIVATE_DIR=')


def test_zaglushki_soglasovany_s_chitatelyami_promptov():
    """Заглушка обязана собираться кодом: sha256 активных версий сходится, обязательные куски на месте, правка рамкой собирается. Сломали читатель/список «обязательного» — краснеет тут."""
    fp = PC.REPO / 'tools' / 'floorplan'
    sys.path.insert(0, str(fp))
    import importlib
    PA = importlib.import_module('prompty_aktivnye')
    kat = PC.STUB / 'tools' / 'floorplan' / 'prompty'
    a = PA.aktivnye(kat)
    for kto in PA.KTO:
        b = PA.bajty(kto, katalog=kat)                          # sha256 сверяется внутри
        assert PA.chego_net(kto, b) == [], kto
    W = importlib.import_module('dorabotka_try_worker')
    text, meta = W.sobrat_prompt_oblast(katalog=kat, rezhim=kat / 'opus-edit' / 'rezhim-oblast.md', razdel7=kat / 'opus-edit' / 'razdel7-oblast.md', sha_proverennyj=a['opus']['sha256'])
    assert '## 0. Режим доработки' in text and meta['prompt_osnova_versiya'] == a['opus']['versiya']


def test_zaglushki_bez_nastoyashchih_tekstov():
    """В заглушках нет текстов настоящих промптов: ни один файл не совпадает с файлом закрытой первой волны, если тот ещё лежит в репо (до Э3)."""
    import hashlib
    nast = {}
    kat = PC.REPO / 'tools' / 'floorplan' / 'prompty'
    if kat.is_dir():
        nast = {hashlib.sha256(p.read_bytes()).hexdigest() for p in kat.rglob('*.md')}
    for p in PC.STUB.rglob('*.md'):
        assert hashlib.sha256(p.read_bytes()).hexdigest() not in nast, p


def test_klon_v_neustuyu_papku_otkaz(tmp_path, monkeypatch):
    monkeypatch.setenv(PC.TOKEN_ENV, TOKEN)
    (tmp_path / 'priv').mkdir()
    (tmp_path / 'priv' / 'f').write_text('x', encoding='utf-8')
    assert PC.klon('/x', tmp_path / 'priv') == 2
