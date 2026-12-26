"""Z142 (26.12, директор ❓69): читатели каталога в пути /try берут команду psql из `REMLAB_CATALOG_PSQL_CMD` — стенд без docker читает каталог по сети (katalog_psql.py).
Без базы: подставной «psql» — скрипт, который печатает строку и пишет, что получил."""
import importlib.util
import os
import stat
import sys
from pathlib import Path

import pytest

SCOUT = Path(__file__).resolve().parents[2]            # tools/scout
FLOORPLAN = SCOUT.parent / 'floorplan'
if str(SCOUT) not in sys.path:
    sys.path.append(str(SCOUT))                        # читатели каталога ищут соседей (mesh_photo, reflink, katalog_psql) как их запускают: scout в sys.path

import catalog_items as CI  # noqa: E402
import katalog_psql as KP  # noqa: E402

ENV = 'REMLAB_CATALOG_PSQL_CMD'
RO = ['env', 'PGOPTIONS=-c default_transaction_read_only=on']
UST = ['psql', '-h', '127.0.0.1', '-p', '5433', '-U', 'remlab', '-d', 'remlab']


def _zagruzit(put: Path, imya: str):
    """Свежая загрузка модуля из файла (PSQL читают при импорте)."""
    spec = importlib.util.spec_from_file_location(imya, put)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(autouse=True)
def _bez_peremennoj(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.delenv('REMLAB_DEVDB_NAME', raising=False)


# ---- чистые функции ----

@pytest.mark.parametrize('znachenie', [None, '', '   ', '\t\n'])
def test_net_peremennoj_ili_pustaya_to_kak_ne_zadana(znachenie):
    env = {} if znachenie is None else {ENV: znachenie}
    assert KP.komanda_iz_okruzheniya(env) == []
    assert KP.psql_cmd(['docker', 'exec', 'X'], ['-q'], env) == ['docker', 'exec', 'X', '-q']          # прежняя команда без изменений


def test_peremennaya_zadana_komanda_pod_read_only_s_hvostom():
    env = {ENV: 'psql -h 127.0.0.1 -p 5433 -U remlab -d remlab'}
    assert KP.komanda_iz_okruzheniya(env) == UST
    assert KP.psql_cmd(['docker', 'exec', 'X'], ['-q', '-At'], env) == [*RO, *UST, '-q', '-At']
    assert 'docker' not in KP.psql_cmd(['docker', 'exec', 'X'], [], env)                            # без docker вовсе


def test_kavychki_kak_v_obolochke():
    assert KP.komanda_iz_okruzheniya({ENV: 'psql -d "my db" -U \'a b\''}) == ['psql', '-d', 'my db', '-U', 'a b']


def test_parol_v_komandu_ne_popadaet(monkeypatch):
    monkeypatch.setenv('PGPASSWORD', 'sekret-ne-dlya-komandy')
    cmd = KP.psql_cmd(['docker'], ['-q'], {ENV: 'psql -d remlab', 'PGPASSWORD': 'sekret-ne-dlya-komandy'})
    assert 'sekret-ne-dlya-komandy' not in ' '.join(cmd)                                           # пароль читает сам psql из окружения процесса


# ---- читатели ----

def test_catalog_items_bez_peremennoj_byte_v_byte_kak_bylo():
    assert CI._psql() == ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab',
                          '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', CI.FS, '-R', CI.RS, '-P', 'null=' + CI.NUL]


def test_catalog_items_imya_bazy_pri_docker_ostalos(monkeypatch):
    monkeypatch.setenv('REMLAB_DEVDB_NAME', 'odnorazovaya')
    assert CI._psql()[:9] == ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'odnorazovaya']


def test_catalog_items_s_peremennoj(monkeypatch):
    monkeypatch.setenv(ENV, ' '.join(UST))
    monkeypatch.setenv('REMLAB_DEVDB_NAME', 'ne-mesha')       # с заданной командой база — в ней самой
    assert CI._psql() == [*RO, *UST, '-q', '-v', 'ON_ERROR_STOP=1', '-t', '-A', '-F', CI.FS, '-R', CI.RS, '-P', 'null=' + CI.NUL]


def test_catalog_media_i_korobki_s_peremennoj_i_bez(monkeypatch):
    cm_put, kb_put = SCOUT / 'catalog_media.py', FLOORPLAN / 'korobki.py'
    cm, kb = _zagruzit(cm_put, 'catalog_media_z142a'), _zagruzit(kb_put, 'korobki_z142a')
    assert cm.PSQL == ['docker', 'exec', '-i', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-q', '-v', 'ON_ERROR_STOP=1', '-tAc']
    assert kb.PSQL == ('docker', 'exec', '-e', 'PGOPTIONS=-c default_transaction_read_only=on', 'remlab-devdb', 'psql', '-U', 'remlab', '-d', 'remlab', '-At', '-v', 'ON_ERROR_STOP=1')
    monkeypatch.setenv(ENV, ' '.join(UST))
    cm, kb = _zagruzit(cm_put, 'catalog_media_z142b'), _zagruzit(kb_put, 'korobki_z142b')
    assert cm.PSQL == [*RO, *UST, '-q', '-v', 'ON_ERROR_STOP=1', '-tAc']
    assert kb.PSQL == (*RO, *UST, '-At', '-v', 'ON_ERROR_STOP=1') and 'docker' not in kb.PSQL


def test_korobki_ne_vstavlyaet_scout_v_sys_path():
    do = list(sys.path)
    _zagruzit(FLOORPLAN / 'korobki.py', 'korobki_z142c')
    assert sys.path == do                                                # см. docstring `korobki.sql_rolej`: иначе `import pipeline` в воркере берёт scout/pipeline.py


def test_korobki_roli_kataloga_idut_v_podstavnoj_psql(monkeypatch):
    monkeypatch.setenv(ENV, ' '.join(UST))
    kb = _zagruzit(FLOORPLAN / 'korobki.py', 'korobki_z142d')
    got = {}

    class P:
        returncode, stdout, stderr = 0, 'products:диван\nproducts:кресло\n', ''

    def run(cmd, **kw):
        got['cmd'] = cmd
        return P()
    monkeypatch.setattr(kb, 'sql_rolej', lambda log=print: 'select 1')
    assert kb.roli_kataloga(run=run) == {'products:диван', 'products:кресло'}
    assert got['cmd'][:len(RO)] == RO and 'docker' not in got['cmd'] and got['cmd'][-2:] == ['-c', 'select 1']


# ---- настоящий subprocess: подставной psql ----

def _falsh_psql(tmp_path: Path) -> Path:
    s = tmp_path / 'psql'
    s.write_text('#!/bin/sh\n'
                 'cat > "$0.vhod"\n'                                        # запрос приходит со стандартного входа
                 'printf "%s" "$PGOPTIONS" > "$0.pgoptions"\n'
                 'printf "%s" "$PGPASSWORD" > "$0.parol"\n'
                 'printf "diva\\037n\\036kresl\\037o"\n', encoding='utf-8')
    s.chmod(s.stat().st_mode | stat.S_IXUSR)
    return s


def test_catalog_items_fetch_cherez_peremennuyu_do_konca(tmp_path, monkeypatch):
    s = _falsh_psql(tmp_path)
    monkeypatch.setenv(ENV, f'{s} -h 127.0.0.1 -d remlab')
    monkeypatch.setenv('PGPASSWORD', 'parol-iz-okruzheniya')
    rows = CI.fetch('select 1')
    assert rows == [['diva', 'n'], ['kresl', 'o']]                          # разбор ответа тот же, что у docker
    assert Path(f'{s}.vhod').read_text() == 'select 1'                      # запрос — на вход psql
    assert Path(f'{s}.pgoptions').read_text() == '-c default_transaction_read_only=on'      # чтение только читает
    assert Path(f'{s}.parol').read_text() == 'parol-iz-okruzheniya'         # пароль дошёл через окружение, не через команду


def test_catalog_items_fetch_oshibka_psql_ostayotsya_oshibkoj(tmp_path, monkeypatch):
    s = tmp_path / 'psql'
    s.write_text('#!/bin/sh\necho "FATAL: password authentication failed" >&2\nexit 2\n', encoding='utf-8')
    s.chmod(s.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv(ENV, str(s))
    with pytest.raises(RuntimeError, match='SQL упал'):
        CI.fetch('select 1')


def test_net_dokera_v_komande_chitatelej_kogda_zadano(monkeypatch):
    monkeypatch.setenv(ENV, ' '.join(UST))
    assert not any('docker' in w or w == 'exec' for w in CI._psql())
    assert os.environ[ENV] == ' '.join(UST)
