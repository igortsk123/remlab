"""Z103 (владелец TG 3914 «сделай чтоб больше никогда не нарушал»): каждый драйвер, создающий группу Salad, сперва проверяет образ (`kit_driver.check_image`: digest, размер, метка рецепта).
Раньше без проверки группы создавали `render_machine` и `bench_run` (они стояли в EXEMPT сторожей и от образа не проверялись). Сеть и Salad подменены."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'ops'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout', 'salad'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'scout', 'render_gpu'))

import salad_guards_check as GC  # noqa: E402

IMAGE = 'ghcr.io/x/render@sha256:' + 'a' * 64


@pytest.fixture
def RM(tmp_path, monkeypatch):
    monkeypatch.setenv('RENDER_MACHINE_DIR', str(tmp_path / 'rm'))
    monkeypatch.setenv('RENDER_MACHINE_DRY', '1')
    import render_machine
    return render_machine


class FakeMG:
    def __init__(self):
        self.calls = []

    def ghcr_auth(self):
        return {'basic': 'не-настоящий'}

    def api(self, path, method='GET', body=None):
        self.calls.append((method, path))
        return 200, {'container': {'environment_variables': {'MESH_SINK_URL': 'u', 'MESH_SINK_TOKEN': 't'}}}


def _salad(RM, mg):
    s = RM.Salad.__new__(RM.Salad)             # без __init__: он читает реальный env Salad
    s.MG = mg
    s.counters = {}
    s.r = {'group': 'render-test', 'donor_group': 'donor', 'cpu': 4, 'memory_mb': 8192, 'gpu_class_id': 'g', 'storage_gb': 30,
           'tier': 'low', 'sink_prefix': 'p'}
    return s


def test_render_machine_create_otkazyvaet_pri_plohom_obraze_do_gruppy(RM, monkeypatch):
    import kit_driver as KD
    seen = {'check': [], 'retry': []}
    monkeypatch.setattr(KD, 'check_image', lambda image, auth=None, *a, **kw: (seen['check'].append(image) or (False, 'у образа нет метки remlab.recipe', None)))
    monkeypatch.setattr(KD, 'api_retry', lambda *a, **kw: seen['retry'].append(a) or (201, {}, 1))
    mg = FakeMG()
    with pytest.raises(RuntimeError, match='не прошёл проверку рецепта'):
        _salad(RM, mg).create(IMAGE)
    assert seen['check'] == [IMAGE]            # проверили именно этот образ
    assert seen['retry'] == []                 # группу не создавали
    assert mg.calls == []                      # и к образцу-группе (адрес приёмника) не ходили


def test_render_machine_create_proverennyj_obraz_sozdayot_gruppu(RM, monkeypatch):
    import kit_driver as KD
    seen = []
    monkeypatch.setattr(KD, 'check_image', lambda image, auth=None, *a, **kw: (True, 'ok', 1.0))
    monkeypatch.setattr(KD, 'api_retry', lambda MG, path, method, body, *a, **kw: seen.append((path, method, body['container']['image'])) or (201, {}, 1))
    _salad(RM, FakeMG()).create(IMAGE)
    assert seen == [('', 'POST', IMAGE)]


@pytest.fixture
def BR(monkeypatch):
    import bench_run
    monkeypatch.setattr(bench_run.MG, 'env_from_file', lambda: None)
    monkeypatch.setattr(bench_run.MG, 'ghcr_auth', lambda: {'basic': 'не-настоящий'})
    return bench_run


def _bench_argv(monkeypatch, *extra):
    monkeypatch.setattr(sys, 'argv', ['bench_run.py', '--card', '3090', '--image', IMAGE, '--apply', *extra])


def test_bench_run_otkazyvaet_pri_plohom_obraze_do_gruppy(BR, monkeypatch):
    import kit_driver as KD
    calls, retry = [], []
    monkeypatch.setattr(BR.MG, 'api', lambda path, method='GET', body=None: calls.append((method, path)) or (200, {'container': {'environment_variables': {
        'MESH_SINK_URL': 'u', 'MESH_SINK_TOKEN': 't'}}, 'items': []}))
    monkeypatch.setattr(KD, 'check_image', lambda image, auth=None, *a, **kw: (False, 'у образа нет метки remlab.recipe', None))
    monkeypatch.setattr(KD, 'api_retry', lambda *a, **kw: retry.append(a) or (201, {}, 1))
    _bench_argv(monkeypatch)
    with pytest.raises(SystemExit) as e:
        BR.main()
    assert 'не прошёл проверку рецепта' in str(e.value)
    assert retry == []
    assert calls == [('GET', f'/{BR.DONOR}')]  # только образец; список групп и создание — после проверки образа


def test_bench_run_proverennyj_obraz_idyot_dalshe(BR, monkeypatch):
    import kit_driver as KD
    calls = []

    def api(path, method='GET', body=None):
        calls.append(path)
        if path == '':
            return 200, {'items': [{'name': 'zhivaya-chuzhaya', 'current_state': {'status': 'running'}}]}   # дальше проверки образа дойдём до «живые группы» и остановимся
        return 200, {'container': {'environment_variables': {'MESH_SINK_URL': 'u', 'MESH_SINK_TOKEN': 't'}}}
    monkeypatch.setattr(BR.MG, 'api', api)
    monkeypatch.setattr(KD, 'check_image', lambda image, auth=None, *a, **kw: (True, 'ok', 1.0))
    _bench_argv(monkeypatch)
    with pytest.raises(SystemExit) as e:
        BR.main()
    assert 'живые группы' in str(e.value) and '' in calls


def test_vse_sozdayushchie_gruppy_proveryayut_obraz_v_nastoyashchem_dereve():
    """Дерево репозитория: ни один файл, создающий группу Salad, не пропускает check_image; список исключений по образу — пуст или с причинами."""
    bad = [x for x in GC.scan(ROOT) if 'образ' in x]
    assert bad == [], bad
    assert all(str(why).strip() for why in GC.EXEMPT_IMAGE.values())


def test_selftest_stoyit_v_zelenom():
    r = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'ops', 'salad_guards_check.py'), '--selftest'], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-600:]
