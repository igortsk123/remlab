"""Код воркера частями и сторож размера переменных тела (Z99 к6, ❓9 директора 21.12).

21.12 код воркера trellis одной переменной `TRIAL_WORKER_Z` = 135 576 байт > MAX_ARG_STRLEN (131 072): в контейнере любой execve → E2BIG, Salad видит Exited:255.
Здесь: части ≤ 100 000 склеиваются байт в байт; тела ВСЕХ моделей `trellis_trial.build_body` (и к6) проходят сторожа; сторож отказывает до Salad и до заказа Clore;
настоящий execve с окружением тела к6 проходит, а с прежней одной переменной — E2BIG (± контроль).
    python3 -m pytest tools/scout/konveyer/tests/test_env_predel.py -q"""
import errno
import glob
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
SALAD = os.path.join(ROOT, 'tools', 'scout', 'salad')
for _p in (ROOT, SALAD, os.path.join(SALAD, 'trellis'), os.path.join(ROOT, 'tools', 'scout', 'clore')):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import env_predel as EP  # noqa: E402
import kit_driver as KD  # noqa: E402
import kit_worker as KW  # noqa: E402
import migrate_groups as MG  # noqa: E402
import trellis_trial as T  # noqa: E402
import clore_driver as D  # noqa: E402
from tools.scout.konveyer import shag_gen_k6 as K6  # noqa: E402

ZK = T.WORKER_Z
DONOR = {'container': {'image': 'ghcr.io/x/hy@sha256:' + 'a' * 64, 'command': None,
                       'resources': {'cpu': 8, 'memory': 24576, 'gpu_classes': ['x'], 'storage_amount': 60 * 2 ** 30, 'shm_size': 1024},
                       'environment_variables': {'STAGED': '1', 'PIPELINE_VERSION': 'v2', 'MESH_SINK_URL': 'https://sink', 'MESH_SINK_TOKEN': 'S'}}}


def _k6_telo():
    """Тело к6 так же, как его собирает драйвер по ключам конвейера 6 (pixal3d-tex, PIXTEX_SHAPE_FROM=k6)."""
    wenv = T.parse_worker_env([f'{k}={v}' for k, v in K6.NASTROJKI['gen_worker_env'].items()])
    return T.build_body('trial-pixal3d-tex-k6', K6.OBRAZ, 'low', 'pixal3d-tex', '', 'n', {}, None, extra_env=wenv)


def _vse_tela(monkeypatch):
    """Тела всех веток `build_body`: каждая модель, «несколько фото» (mv), донор hunyuan21, к6."""
    wt = dict(T.WORK_TYPES)
    for m in ('mvadapter-i2tex', 'mvpainter', 'supratex'):                 # у проб краски своего профиля нет — ресурсы для сторожа не важны
        wt.setdefault(m, 'mesh_pixal3d_tex')
    monkeypatch.setattr(T, 'WORK_TYPES', wt)
    tela = {m: T.build_body(f'trial-{m}-x', 'img', 'low', m, 'hf', 'n', {}) for m in
            ('trellis2', 'pixal3d', 'pixal3d-tex', 'localmesh', 'wangp', 'mvadapter-i2tex', 'mvpainter', 'supratex')}
    tela['pixal3d-mv'] = T.build_body('trial-pixal3d-mv-x', 'img', 'low', 'pixal3d', 'hf', 'n', {}, mv=True)
    tela['hunyuan21'] = T.build_body('trial-hunyuan21-x', 'img', 'low', 'hunyuan21', '', 'n', {}, DONOR)
    tela['k6'] = _k6_telo()
    return tela


# ——— части и склейка ———
def test_chasti_skleivayutsya_bajt_v_bajt():
    src = T.worker_source()
    env = EP.kod_env(ZK, src)
    n = int(env[ZK + 'N'])
    assert n >= 2 and len(env) == n + 1
    assert all(len(env[f'{ZK}{i}']) <= EP.CHAST for i in range(n))
    assert EP.skleit(env, ZK) == src
    assert sorted(EP.klyuchi({**env, 'MODEL': 'x', 'TRIAL_WANGP_BOOT_Z': 'y'}, ZK)) == sorted(env)


def test_odnostrochnik_skleiki_kak_na_mashine():
    """Однострочник склейки исполняется в чистом окружении (только части) — без exec кода: восстанавливает исходник и сравниваем."""
    src = T.worker_source()
    env = EP.kod_env(ZK, src)
    kod = 'import base64,os,sys,zlib;sys.stdout.buffer.write(' + EP.raspakovat_py(ZK) + ')'
    r = subprocess.run([sys.executable, '-c', kod], env=env, capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr[-400:]
    assert r.stdout == src


def test_komanda_tela_neset_tu_zhe_skleiku(monkeypatch):
    for m, b in _vse_tela(monkeypatch).items():
        cmd = b['container']['command']
        assert cmd[-1] == EP.zapusk_py(ZK) and EP.raspakovat_py(ZK) in cmd[-1], m
        assert ZK not in b['container']['environment_variables'], m           # одной большой переменной больше нет
        assert T.worker_iz_env(b['container']['environment_variables']) == T.worker_source(mv=(m == 'pixal3d-mv')), m


def test_rebenok_vorkera_skleivaet_tak_zhe(monkeypatch):
    """`worker_trellis.child_script` под `python -c` (без __file__) собирает код ребёнка из тех же частей."""
    import worker_trellis as WT
    src = T.worker_source()
    for k, v in EP.kod_env(ZK, src).items():
        monkeypatch.setenv(k, v)
    monkeypatch.delitem(WT.__dict__, '__file__')
    zapis = {}
    monkeypatch.setattr(WT, 'atomic_write', lambda p, b: zapis.update({p: b}))      # в /tmp не пишем
    p = WT.child_script()
    assert zapis == {p: src}


# ——— сторож ———
def test_storozh_predel():
    assert EP.otkaz_env({'A': 'x' * (EP.PREDEL - 3)}) == ''                    # «A=» + значение = PREDEL − 1
    bad = EP.otkaz_env({'A': 'x' * (EP.PREDEL - 2), 'B': '1'})
    assert 'A ' in bad and 'B ' not in bad and str(EP.PREDEL) in bad
    assert EP.otkaz_tela({'container': {'environment_variables': {'X': 'y' * 135574}}})
    assert EP.otkaz_tela(None) == '' and EP.otkaz_tela({}) == ''


def test_vse_tela_prohodyat_storozha(monkeypatch):
    tela = _vse_tela(monkeypatch)
    assert len(tela) == 11
    for m, b in tela.items():
        assert EP.otkaz_tela(b) == '', m
        assert max(n for _k, n in EP.razmery(b['container']['environment_variables'])) < EP.PREDEL, m
    e = tela['k6']['container']['environment_variables']
    assert e['MODEL'] == 'pixal3d-tex' and e['PIXTEX_SHAPE_FROM'] == 'k6'


def test_nabory_kit_prohodyat_storozha():
    """Общий набор (`kit_worker.bundle`, KIT_WORKER_Z) — каждый воркер набора тоже под пределом."""
    fajly = [p for p in glob.glob(os.path.join(SALAD, '*', 'worker_*.py')) + glob.glob(os.path.join(ROOT, 'tools', 'scout', 'runpod', '*', 'worker_*.py'))
             if 'kit_worker' in open(p, encoding='utf-8').read() and os.path.basename(p) != 'worker_trellis.py']      # trellis едет своими частями (выше)
    assert len(fajly) >= 5
    for p in fajly:
        assert EP.otkaz_env({'KIT_WORKER_Z': KW.bundle(p)[1]}) == '', p


def test_salad_sozdanie_otkazano_do_zaprosa():
    vyzovy = []

    class _MG:
        @staticmethod
        def api(path, method='GET', body=None):
            vyzovy.append((path, method))
            return 201, {}

    big = {'priority': 'low', 'replicas': 1, 'container': {'priority': 'low', 'environment_variables': {'TRIAL_WORKER_Z': 'x' * 135560}}}
    pechat = []
    code, resp, n = KD.api_retry(_MG, '', 'POST', big, 'trial-x', say_fn=lambda *a: pechat.append(' '.join(map(str, a))), sleep=lambda s: None)
    assert code == KD.CEILING_REFUSED and resp.get('env_predel') and n == 0 and vyzovy == []
    assert any('E2BIG' in s for s in pechat)


def test_migrate_groups_sozdanie_otkazano_bez_seti(monkeypatch):
    monkeypatch.delenv('SALAD_API_KEY', raising=False)                       # до сети и ключа дело не доходит
    code, resp = MG.api('', 'POST', {'container': {'environment_variables': {'X': 'y' * 130000}}})
    assert code == 400 and resp.get('env_predel')


def test_clore_paket(monkeypatch):
    tela = _vse_tela(monkeypatch)
    src, env_sh, _start = D.paket(tela['k6'])
    assert src == T.worker_source() and ZK not in env_sh and 'PIXTEX_SHAPE_FROM=k6' in env_sh
    for m, b in tela.items():
        D.paket(b)
    b = _k6_telo()
    b['container']['environment_variables']['BOLSHAYA'] = 'x' * EP.PREDEL
    with pytest.raises(D.CloreOtkaz, match='E2BIG'):
        D.paket(b)


# ——— настоящий execve (Linux) ———
@pytest.mark.skipif(not sys.platform.startswith('linux'), reason='MAX_ARG_STRLEN — предел Linux')
def test_execve_s_okruzheniem_k6_i_kontrol():
    env = {k: str(v) for k, v in _k6_telo()['container']['environment_variables'].items()}
    assert subprocess.run(['/bin/sh', '-c', 'true'], env=env, timeout=30).returncode == 0
    staroe = dict(env)
    for k in EP.klyuchi(env, ZK):
        staroe.pop(k)
    staroe[ZK] = EP.szhat(T.worker_source()) + 'x' * max(0, 131072 - len(ZK) - len(EP.szhat(T.worker_source())))     # как было 21.12: одна переменная ≥ 128 КиБ
    with pytest.raises(OSError) as e:
        subprocess.run(['/bin/sh', '-c', 'true'], env=staroe, timeout=30)
    assert e.value.errno == errno.E2BIG
