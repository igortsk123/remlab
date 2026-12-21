"""Проба старта к6 без видеокарты (`salad/trellis/probe_k6_start.py`, workflow `probe-k6-start.yml`; Z99, ❓8 директора 21.12):
генератор отдаёт ТУ ЖЕ команду и ТО ЖЕ окружение, что драйвер кладёт в группу Salad по ключам конвейера 6; заявка Docker = команда Salad; без сети и Docker.
    python3 -m pytest tools/scout/konveyer/tests/test_probe_k6_start.py -q"""
import base64
import json
import os
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
TRELLIS = os.path.join(ROOT, 'tools', 'scout', 'salad', 'trellis')
for _p in (ROOT, TRELLIS):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import probe_k6_start as PK  # noqa: E402
import trellis_trial as T  # noqa: E402
from tools.scout.konveyer import shag_gen as G  # noqa: E402
from tools.scout.konveyer import shag_gen_k6 as K6  # noqa: E402


def _ozhidaemoe(storage_gib=None):
    """Тело группы прямым вызовом драйвера с ключами конвейера 6 (как в `trellis_trial.run`: HF_TOKEN и auth пустые)."""
    wenv = T.parse_worker_env([f'{k}={v}' for k, v in K6.NASTROJKI['gen_worker_env'].items()])
    return T.build_body('trial-pixal3d-tex-probe', K6.OBRAZ, 'low', 'pixal3d-tex', '', K6.OBRAZ.split('@')[-1][:19], {}, None,
                        extra_env=wenv, storage_gib=storage_gib)


def test_klyuchi_kak_u_konvejera():
    argv = PK.argv_konvejera()
    a = PK.klyuchi_drajvera(argv)
    assert a.model == 'pixal3d-tex' and a.image == G.K6_IMAGE and a.tier == 'low'
    assert sorted(a.worker_env) == sorted(f'{k}={v}' for k, v in K6.NASTROJKI['gen_worker_env'].items())


def test_ta_zhe_komanda_i_okruzhenie():
    b, ozh = PK.telo(PK.argv_konvejera()), _ozhidaemoe()
    assert b['container']['command'] == ozh['container']['command']
    assert b['container']['environment_variables'] == ozh['container']['environment_variables']
    assert b['container']['environment_variables']['PIXTEX_SHAPE_FROM'] == 'k6'
    assert b['container']['image'] == G.K6_IMAGE


def test_disk_parametrom():
    b = PK.telo(PK.argv_konvejera(storage_gib=150))
    assert b['container']['resources']['storage_amount'] == 150 * 2 ** 30 == _ozhidaemoe(150)['container']['resources']['storage_amount']


def test_gen_fajly(tmp_path):
    kom = PK.gen(str(tmp_path), say=lambda *a: None)
    ozh = _ozhidaemoe()['container']
    env = json.loads((tmp_path / 'env.json').read_text(encoding='utf-8'))
    assert env == {k: str(v) for k, v in ozh['environment_variables'].items()}
    assert kom['command'] == ozh['command']
    v_fajle = {s.split('=', 1)[0] for s in (tmp_path / 'probe.env').read_text(encoding='utf-8').splitlines()}
    assert v_fajle | set(kom['env_dlinnye']) == set(env) and not v_fajle & set(kom['env_dlinnye'])
    assert all(len(s) <= PK.PREDEL_ENV_FAJLA for s in (tmp_path / 'probe.env').read_text(encoding='utf-8').splitlines())
    assert (tmp_path / 'worker_trellis.py').read_bytes() == zlib.decompress(base64.b64decode(env['TRIAL_WORKER_Z'])) == T.worker_source()
    assert env['HF_TOKEN'] == '' and PK.sekrety(env) == []


def test_zayavka_docker_kak_salad(tmp_path):
    kom = PK.gen(str(tmp_path), say=lambda *a: None)
    env = json.loads((tmp_path / 'env.json').read_text(encoding='utf-8'))
    z = PK.zayavka(kom, env, str(tmp_path))
    assert z['Entrypoint'] + z['Cmd'] == kom['command'] and z['Image'] == G.K6_IMAGE
    assert sorted(z['Env']) == sorted(f'{k}={v}' for k, v in env.items())
    assert 'DeviceRequests' not in z['HostConfig']                       # без видеокарты
    k = PK.zayavka(kom, env, str(tmp_path), kontrol=True)
    assert k['Cmd'][:-1] == z['Cmd'][:-1] and k['Cmd'][-1] == PK.KONTROL_KOD      # подготовка та же, меняется только способ подать код
    assert not any(e.startswith('TRIAL_WORKER_Z=') for e in k['Env'])
    assert k['HostConfig']['Binds'] == [str(tmp_path / 'worker_trellis.py') + ':/probe/worker_trellis.py:ro']


def test_razmery_i_predel():
    rz = PK.razmery({'A': 'x' * (PK.PREDEL_STROKI - 3), 'B': 'x' * (PK.PREDEL_STROKI - 2), 'C': ''})
    assert [r['imya'] for r in rz] == ['B', 'A', 'C']
    assert {r['imya']: r['za_predelom'] for r in rz} == {'A': False, 'B': True, 'C': False}


def test_sekrety():
    assert PK.sekrety({'HF_TOKEN': '', 'MODEL': 'x'}) == []
    assert PK.sekrety({'SALAD_API_KEY': 'v', 'HF_TOKEN': 'hf_x'}) == ['SALAD_API_KEY', 'HF_TOKEN']


def test_logi_kadry():
    b = bytes([1, 0, 0, 0, 0, 0, 0, 3]) + b'abc' + bytes([2, 0, 0, 0, 0, 0, 0, 2]) + b'de'
    assert PK.razobrat_logi(b) == 'abcde'
    assert PK.razobrat_logi(b'plain text') == 'plain text'


def test_run_otkaz_starta_pechataetsya(tmp_path):
    PK.gen(str(tmp_path), say=lambda *a: None)
    vyzovy, pechat = [], []

    def api(method, path, body=None, timeout=120, raw=False):
        vyzovy.append((method, path.split('?')[0]))
        if path.startswith('/containers/create'):
            return 201, {'Id': 'c1'}
        if path.endswith('/start'):
            return 400, {'message': 'exec: "bash": argument list too long'}
        if path.endswith('/json'):
            return 200, {'State': {'Running': False, 'ExitCode': 255, 'Error': 'argument list too long', 'Status': 'created'}}
        if '/logs' in path:
            return 200, b''
        return 204, {}

    assert PK.run(str(tmp_path), 5, say=lambda *a: pechat.append(' '.join(map(str, a))), api=api, sleep=lambda s: None) == 0
    tekst = '\n'.join(pechat)
    assert 'СТАРТ КОНТЕЙНЕРА ОТКАЗАН: HTTP 400' in tekst and 'argument list too long' in tekst and 'код выхода 255' in tekst
    assert ('DELETE', '/containers/c1') in vyzovy                         # контейнер пробы убран
