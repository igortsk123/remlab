"""Вырезка на Salad: задание для salad_recount годно, решения по кадрам — как у местной нарезки, сбор ответа не теряет прежнее."""
import hashlib
import importlib.util
import json
import os
import sys
import types

import pytest
from PIL import Image

from tools.scout.konveyer import vyrezka_salad as VS

REPO = VS.REPO


def _recount():
    spec = importlib.util.spec_from_file_location('salad_recount_test', os.path.join(REPO, 'tools', 'ops', 'salad_recount.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _pasport(koren, sid, **polya):
    d = koren / 'k1' / sid.replace(':', '_', 1)
    d.mkdir(parents=True, exist_ok=True)
    (d / 'pasport.json').write_text(json.dumps({'nomer': sid, 'shagi': [], **polya}), encoding='utf-8')


@pytest.fixture(autouse=True)
def _pasporta(tmp_path, monkeypatch):
    koren = tmp_path / 'pasporta'
    _pasport(koren, '9:9')                      # паспорта есть, gen ни у кого из тестовых товаров нет
    monkeypatch.setattr(VS, 'PASPORTA', (str(koren),))
    return koren


def test_tovary_s_zapisannym_gen_ne_rezhem(tmp_path, monkeypatch, _pasporta, capsys):
    _pasport(_pasporta, '1:0', shagi=[{'imya': 'gen', 'status': 'proshla', 'vyhod': {'glb': ['a', 'b']}}])
    _pasport(_pasporta, '1:1', shagi=[{'imya': 'gen', 'status': 'ne_provereno'}])              # не запускался — резать можно
    _pasport(_pasporta, '1:2', gen={'seed': 1}, shagi=[{'imya': 'gen', 'status': 'ne_provereno'}])
    assert VS.s_gen(VS.PASPORTA) == {'1:0', '1:2'}
    assert VS.gen_zapisan({'istoriya': [{'model_byla': True}]})
    with pytest.raises(SystemExit):
        VS.s_gen([str(tmp_path / 'net-takoj')])


def test_svesti_ne_trogaet_vyrezku_tovara_s_gen(tmp_path, _pasporta, capsys):
    vyr, otvet, v, kuda = str(tmp_path / 'vyr'), tmp_path / 'otvet', tmp_path / 'vyrezki.json', tmp_path / 'kuda'
    d = otvet / vyr.lstrip('/') / '1_0'
    d.mkdir(parents=True)
    (d / 'itog.json').write_text(json.dumps({'nomer': '1:0', 'rol': 'armchair', 'itog': 'est', 'kadry': [], 'uzel': {}}), encoding='utf-8')
    _pasport(_pasporta, '1:0', shagi=[{'imya': 'gen', 'status': 'proshla'}])
    assert VS.main(['svesti', '--otvet', str(otvet), '--vyr', vyr, '--v', str(v), '--kuda', str(kuda)]) == 0
    assert '1:0' not in json.loads(v.read_text(encoding='utf-8')) and not kuda.exists()


def test_zadanie_po_adresam_bez_skachannyh_kadrov(tmp_path, monkeypatch):
    kadry = _vhody(tmp_path, 1)                                       # 1:0 скачан, 1:1 и 1:2 — только адреса и никаких
    kand = {'кресло': [{'mid': '1', 'eid': str(i), 'rol': 'armchair', 'name': 'к'} for i in range(3)]}
    (tmp_path / 'k.json').write_text(json.dumps(kand), encoding='utf-8')
    (tmp_path / 'a.json').write_text(json.dumps({'1:1': [{'view': 'v0.png', 'url': 'https://x/1.png'}]}), encoding='utf-8')
    (tmp_path / 'v.json').write_text(json.dumps({'1:0': {'itog': 'net'}}), encoding='utf-8')
    monkeypatch.setattr(VS.subprocess, 'run', lambda cmd, **k: types.SimpleNamespace(stdout='abc\n' if 'rev-parse' in cmd else ''))
    from tools.scout.konveyer import na_uzle as NU
    monkeypatch.setattr(NU, 'kontrol', lambda kuda: os.makedirs(kuda, exist_ok=True))
    papka = tmp_path / 'p'
    assert VS.main(['zadanie', '--papka', str(papka), '--kandidaty', str(tmp_path / 'k.json'), '--kadry', str(kadry), '--vyr', str(tmp_path / 'vyr'),
                    '--adresa', str(tmp_path / 'a.json'), '--v', str(tmp_path / 'v.json'), '1:0', '1:1', '1:2']) == 0
    job = json.loads((papka / 'spec.json').read_text(encoding='utf-8'))['jobs'][1]
    tovary = {x['nomer']: x for x in job['data']['tovary']}
    assert sorted(tovary) == ['1:0', '1:1'] and tovary['1:1']['kadry'] == [{'view': 'v0.png', 'url': 'https://x/1.png', 'sha256': None}]
    assert not any('1_1' in f for f in job['files'])


def test_uzel_bez_sha_beryot_tolko_kartinku_i_pishet_spisok(tmp_path):
    png = b'\x89PNG\r\n\x1a\n123'
    x = {'nomer': '1:1', 'kadry': [{'view': 'v0.png', 'url': 'u', 'sha256': None}]}
    VS.spisok_na_meste(x, str(tmp_path))
    assert json.loads((tmp_path / '1_1' / 'kadry.json').read_text(encoding='utf-8')) == [{'view': 'v0.png', 'url': 'u'}]
    assert VS.skachat_kadry([x], str(tmp_path), skachat=lambda u: png, pauza=0) == 1
    os.remove(tmp_path / '1_1' / 'v0.png')
    with pytest.raises(RuntimeError):
        VS.skachat_kadry([x], str(tmp_path), skachat=lambda u: b'<html>403</html>', pauza=0)


def _vhody(tmp_path, n=3):
    kadry = tmp_path / 'kadry'
    kandidaty = {'кресло': []}
    for i in range(n):
        d = kadry / f'1_{i}'
        d.mkdir(parents=True)
        Image.new('RGB', (8, 8), 'white').save(d / 'v0.png')
        (d / 'kadry.json').write_text(json.dumps([{'view': 'v0.png', 'url': 'u'}]), encoding='utf-8')
        kandidaty['кресло'].append({'mid': 1, 'eid': i, 'rol': 'armchair', 'name': f'к{i}'})
    (tmp_path / 'k.json').write_text(json.dumps(kandidaty), encoding='utf-8')
    return kadry


def test_zadanie_godno_dlya_salad_recount(tmp_path, monkeypatch):
    kadry = _vhody(tmp_path)
    nastoyashchij = VS.subprocess.run

    def git(cmd, **kw):
        if 'status' in cmd:
            return types.SimpleNamespace(stdout='', returncode=0)
        return nastoyashchij(cmd, **kw)
    monkeypatch.setattr(VS.subprocess, 'run', git)
    papka = tmp_path / 'progon'
    assert VS.main(['zadanie', '--papka', str(papka), '--kandidaty', str(tmp_path / 'k.json'), '--kadry', str(kadry), '--vyr', str(tmp_path / 'vyr'), '--po', '2']) == 0
    R = _recount()
    spec = R.load_spec(str(papka / 'spec.json'))
    assert R.spec_problems(spec) == []
    assert [j['id'] for j in spec['jobs']] == ['kontrol', 't0000', 't0001']
    assert [len(j['outputs']) for j in spec['jobs']] == [1, 2, 1]
    assert [os.path.basename(f) for f in spec['jobs'][1]['files']] == ['kadry.json', 'kadry.json']      # сами кадры узел качает по адресам
    assert [k['view'] for k in spec['jobs'][1]['data']['tovary'][0]['kadry']] == ['v0.png']
    assert spec['procs'] == 1 and spec['env']['HF_HUB_OFFLINE'] == '0'
    assert spec['cmd'][-3:] == ['{chto}', '{data}', '{kuda}']


def test_zadanie_s_nezakommichennym_kodom_ne_sobiraetsya(tmp_path, monkeypatch, capsys):
    kadry = _vhody(tmp_path, 1)

    def git(cmd, **kw):
        return types.SimpleNamespace(stdout=' M tools/scout/x.py\n' if 'status' in cmd else 'a' * 40 + '\n', returncode=0)
    monkeypatch.setattr(VS.subprocess, 'run', git)
    assert VS.main(['zadanie', '--papka', str(tmp_path / 'p'), '--kandidaty', str(tmp_path / 'k.json'), '--kadry', str(kadry), '--vyr', str(tmp_path / 'vyr')]) == 2
    assert 'незакоммиченное' in capsys.readouterr().out
    assert not (tmp_path / 'p' / 'spec.json').exists()


def _podstavit(monkeypatch, otvety):
    """vhod_iz_mcp и мерки силуэта — подмены: проверяем только порядок решений по кадрам."""
    def vhod(nomer, rol, staraya, foto75, dst, kadr='v0.png'):
        chto = otvety[kadr]
        if chto == 'сбой':
            raise OSError('битый кадр')
        if chto == 'нет':
            return None, 'кадр не годен'
        with open(dst, 'wb') as f:
            f.write(chto.encode())
        return {'metod': 'mcp_set', 'klass': 'studiya'}, ''
    vg = types.ModuleType('views_gate')
    vg.rules = lambda *a: {'same_angle_iou': 0.9}
    vg._silhouette = lambda p: open(p, 'rb').read()
    vg._iou = lambda a, b: 1.0 if a == b else 0.0
    import konveyer
    vm = types.ModuleType('konveyer.vhod_mcp')
    vm.vhod_iz_mcp = vhod
    monkeypatch.setitem(sys.modules, 'views_gate', vg)
    monkeypatch.setitem(sys.modules, 'konveyer.vhod_mcp', vm)
    monkeypatch.setattr(konveyer, 'vhod_mcp', vm, raising=False)


def test_reshenie_po_kadram_i_povtor_ugla(tmp_path, monkeypatch):
    d = tmp_path / 'kadry' / '1_2'
    d.mkdir(parents=True)
    otvety = {'v0.png': 'A', 'v1.png': 'A', 'v2.png': 'нет', 'v3.png': 'сбой', 'v4.png': 'B'}
    (d / 'kadry.json').write_text(json.dumps([{'view': v} for v in otvety]), encoding='utf-8')
    _podstavit(monkeypatch, otvety)
    r = VS.rezat_tovar({'nomer': '1:2', 'rol': 'armchair', 'name': 'к'}, str(tmp_path / 'kadry'), str(tmp_path / 'vyr'))
    assert r['itog'] == 'est'
    assert [k['chto'] for k in r['kadry']] == ['вырезали сетью', 'не берём', 'не берём', 'не берём', 'вырезали сетью']
    assert r['kadry'][1]['pochemu'] == 'повтор того же угла'
    assert r['kadry'][3]['pochemu'].startswith('сбой OSError')
    assert os.path.isfile(tmp_path / 'vyr' / '1_2' / 'v1.rgba.png.povtor')


def test_tolko_glavnyj_ostanavlivaetsya_na_pervom_vzyatom(tmp_path, monkeypatch):
    d = tmp_path / 'kadry' / '1_2'
    d.mkdir(parents=True)
    otvety = {'v0.png': 'нет', 'v1.png': 'A', 'v2.png': 'B'}
    (d / 'kadry.json').write_text(json.dumps([{'view': v} for v in otvety]), encoding='utf-8')
    _podstavit(monkeypatch, otvety)
    zvali = []
    r = VS.rezat_tovar({'nomer': '1:2', 'rol': 'armchair', 'name': 'к'}, str(tmp_path / 'kadry'), str(tmp_path / 'vyr'), glavnyj=True,
                       do_kadra=lambda k: zvali.append(k['view']))
    assert r['itog'] == 'est' and [k['view'] for k in r['kadry']] == ['v0.png', 'v1.png']
    assert zvali == ['v0.png', 'v1.png']                       # третий кадр не качаем и не режем


def test_original_lezhit_ryadom_do_vyrezki(tmp_path):
    d = tmp_path / 'kadry' / '1_2'
    d.mkdir(parents=True)
    (d / 'v0.png').write_bytes(b'x')
    VS.original_ryadom(str(tmp_path / 'kadry'), '1:2', 'v0.png')
    assert (tmp_path / 'raw' / '1_2' / 'v0.png').read_bytes() == b'x'
    (tmp_path / 'raw' / '1_2' / 'v1.png').write_bytes(b'nastoyashchij')   # настоящий снимок до обрезки не затираем
    (d / 'v1.png').write_bytes(b'y')
    VS.original_ryadom(str(tmp_path / 'kadry'), '1:2', 'v1.png')
    assert (tmp_path / 'raw' / '1_2' / 'v1.png').read_bytes() == b'nastoyashchij'


def test_ploskost_bez_seti_i_papka_vyhoda_est(tmp_path, monkeypatch):
    d = tmp_path / 'kadry' / '1_3'
    d.mkdir(parents=True)
    (d / 'kadry.json').write_text(json.dumps([{'view': 'v0.png'}]), encoding='utf-8')
    _podstavit(monkeypatch, {})
    rol = sorted(VS.bez_3d())[0]
    r = VS.rezat_tovar({'nomer': '1:3', 'rol': rol, 'name': 'ковёр'}, str(tmp_path / 'kadry'), str(tmp_path / 'vyr'))
    assert r['itog'] == 'ploskost' and os.path.isdir(tmp_path / 'vyr' / '1_3')


def test_uzel_kachaet_kadry_i_sveryaet_sha(tmp_path):
    bylo = b'kadr'
    x = [{'nomer': '1:2', 'kadry': [{'view': 'v0.png', 'url': 'u', 'sha256': hashlib.sha256(bylo).hexdigest()}]}]
    obryvy = [OSError('сеть')]

    def skachat(url):
        if obryvy:
            raise obryvy.pop()
        return bylo
    assert VS.skachat_kadry(x, str(tmp_path), skachat, pauza=0) == 1
    assert (tmp_path / '1_2' / 'v0.png').read_bytes() == bylo
    assert VS.skachat_kadry(x, str(tmp_path), lambda u: b'', pauza=0) == 0          # уже на месте и тот же — не качаем
    x[0]['kadry'][0]['sha256'] = '0' * 64
    with pytest.raises(RuntimeError, match='другой файл'):
        VS.skachat_kadry(x, str(tmp_path), skachat, pauza=0)


def test_svesti_dopisyvaet_spisok_i_menyaet_puti(tmp_path):
    vyr, otvet, kuda = str(tmp_path / 'vyr'), tmp_path / 'otvet', tmp_path / 'kuda'
    d = otvet / vyr.lstrip('/') / '1_2'
    d.mkdir(parents=True)
    (d / 'v0.rgba.png').write_bytes(b'png')
    (d / 'itog.json').write_text(json.dumps({'nomer': '1:2', 'rol': 'armchair', 'itog': 'est', 'uzel': {'sek': 1},
                                             'kadry': [{'view': 'v0.png', 'chto': 'вырезали сетью', 'fajl': vyr + '/1_2/v0.rgba.png'}]}), encoding='utf-8')
    v = tmp_path / 'vyrezki.json'
    v.write_text(json.dumps({'9:9': {'itog': 'net'}}), encoding='utf-8')
    assert VS.main(['svesti', '--otvet', str(otvet), '--vyr', vyr, '--v', str(v), '--kuda', str(kuda)]) == 0
    itog = json.loads(v.read_text(encoding='utf-8'))
    assert sorted(itog) == ['1:2', '9:9'] and 'uzel' not in itog['1:2']
    assert itog['1:2']['kadry'][0]['fajl'] == str(kuda / '1_2' / 'v0.rgba.png')
    assert (kuda / '1_2' / 'v0.rgba.png').read_bytes() == b'png'


def test_sboj_tovara_ne_popadaet_v_spisok_i_povtoritsya(tmp_path, capsys):
    """Сбой на узле (адрес, диск) — не «вырезки нет»: в общий список не пишется, поэтому следующее задание берёт товар снова."""
    vyr, otvet = str(tmp_path / 'vyr'), tmp_path / 'otvet'
    d = otvet / vyr.lstrip('/') / '1_2'
    d.mkdir(parents=True)
    (d / 'itog.json').write_text(json.dumps({'nomer': '1:2', 'rol': 'armchair', 'itog': 'sboj', 'pochemu': 'OSError: адрес', 'kadry': []}), encoding='utf-8')
    v = tmp_path / 'vyrezki.json'
    assert VS.main(['svesti', '--otvet', str(otvet), '--vyr', vyr, '--v', str(v), '--kuda', str(tmp_path / 'kuda')]) == 0
    assert json.loads(v.read_text(encoding='utf-8')) == {} and 'не сводим' in capsys.readouterr().out


def test_kadr_bez_sha_zapominaet_kakoj_fajl_skachan(tmp_path):
    jpg = b'\xff\xd8\xff' + b'0' * 40
    k = {'view': 'v0.png', 'url': 'u', 'sha256': None}
    assert VS.skachat_kadry([{'nomer': '1:2', 'kadry': [k]}], str(tmp_path), skachat=lambda u: jpg) == 1
    assert k['sha256_skachan'] == hashlib.sha256(jpg).hexdigest() and k['sha256'] is None
