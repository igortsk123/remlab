"""23.12, P-034: замечание о пропорциях меша мягкой мебели и света против каталога (forma_zamechanie.py) — не брак."""
import json
import struct

from tools.scout.konveyer import forma_razmery as FRZ
from tools.scout.konveyer import forma_zamechanie as FZ
from tools.scout.konveyer import povtor as PV
from tools.scout.konveyer import shag_forma as SF


def glb(path, mn, mx, scale=1.0, trans=(0, 0, 0)):
    """Минимальный GLB: один узел с масштабом и сдвигом, один меш; границы POSITION заданы, вершины не нужны (читаются только границы)."""
    j = {'asset': {'version': '2.0'}, 'scenes': [{'nodes': [0]}], 'scene': 0,
         'nodes': [{'mesh': 0, 'scale': [scale] * 3, 'translation': list(trans)}],
         'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}],
         'accessors': [{'componentType': 5123, 'count': 3, 'type': 'VEC3', 'min': list(mn), 'max': list(mx)}]}
    b = json.dumps(j).encode()
    b += b' ' * (-len(b) % 4)
    with open(path, 'wb') as f:
        f.write(struct.pack('<4sII', b'glTF', 2, 12 + 8 + len(b)) + struct.pack('<I4s', len(b), b'JSON') + b)


def test_kreslo_alex_zamechanie():
    """Числа кресла Alex с кадра 23.12: меш 1,989 : 0,969 : 1,108, каталог 80 × 87 × 80 — лучшая раскладка 1,89×."""
    r = FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'кресло')
    assert r['primenimo'] and not r['ok'] and r['kod'] == 'ne_proporcii', r
    assert 1.8 < r['chisla']['neravnomernost'] < 2.0, r['chisla']


def test_torsher_loong_zamechanie():
    r = FZ.proverit([0.969, 1.993, 0.497], [40, 195, 40], 'торшер')
    assert not r['ok'] and r['kod'] == 'ne_proporcii' and 2.2 < r['chisla']['neravnomernost'] < 2.5, r


def test_rovnoe_ne_zamechanie():
    kub = FZ.proverit([0.8, 0.87, 0.8], [80, 87, 80], 'кресло')
    assert kub['primenimo'] and kub['ok'], kub
    torsher = FZ.proverit([0.4, 1.95, 0.4], [40, 195, 40], 'торшер напольный')
    assert torsher['ok'], torsher
    assert FZ.proverit([0.9, 0.9, 2.1], [210, 90, 90], 'диван')['ok']      # диван повернут на 90°: форма та, оси другие — не «пропорции»


def test_lezhit_kogda_forma_verna_no_vverh_ne_y():
    r = FZ.proverit([2.1, 0.9, 0.9], [90, 210, 90], 'пуф')                   # высота каталога 210, а длинная ось модели — x: лежит
    assert not r['ok'] and r['kod'] == 'lezhit' and r['chisla']['neravnomernost'] <= 1.05, r


def test_roli_ne_prilozhimo():
    for rol in ('шкаф', 'комод', 'стул', 'кресло садовое', None, ''):
        assert not FZ.proverit([1.9, 0.9, 1.1], [80, 87, 80], rol)['primenimo'], rol
    assert FZ.proverit([1.9, 0.9, 1.1], [0, 87, 80], 'кресло')['primenimo'] is False        # нет меры каталога
    assert FZ.proverit([1.9, 0.9, 1.1], [80, None, 80], 'кресло')['primenimo'] is False


def test_vyklyuchatel():
    R = dict(FZ.pravila(), enabled=False)
    assert not FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'кресло', R)['primenimo']


def test_zamechanie_ne_brak():
    """Слово владельца: бракует только человек (исключение — корпусные, TG 4332). Текст не должен попасть в код брака ne_po_razmeram."""
    r = FZ.proverit([1.989, 0.969, 1.108], [80, 87, 80], 'кресло')
    assert not r['prichina'].startswith(FRZ.BRAK) and 'брак' not in r['prichina'].lower()
    assert 'размерами каталога' not in r['prichina']
    assert SF.kod_prichiny(r['prichina']) != 'ne_po_razmeram'
    assert 'ne_proporcii' not in PV.PRICHINY and 'lezhit' not in PV.PRICHINY    # в переделки и браки конвейера не подключено
    assert not FRZ.primenimo('кресло', FRZ.pravila()) and not FRZ.primenimo('торшер', FRZ.pravila())        # forma_razmery мягкое и свет не берёт: брака кодом нет


def test_gabarit_glb_po_granicam_i_uzlu(tmp_path):
    p = str(tmp_path / 'a.glb')
    glb(p, (0, 0, 0), (10000, 5000, 2000), scale=0.0002, trans=(-1.0, -0.5, -0.2))      # квантованная копия: размах = граница × масштаб
    g = FZ.gabarit_glb(p)
    assert [round(x, 3) for x in g] == [2.0, 1.0, 0.4], g


def test_katalog_svodka(tmp_path):
    glb(str(tmp_path / '1_1.glb'), (0, 0, 0), (10000, 4900, 5600), scale=0.0002)      # 2,00 : 0,98 : 1,12 — кресло Alex
    glb(str(tmp_path / '1_2.glb'), (0, 0, 0), (4000, 4350, 4000), scale=0.0002)       # 0,80 : 0,87 : 0,80 — ровное
    tsv = tmp_path / 'k.tsv'
    tsv.write_text('msid\trol\tsh\tv\tg\n1_1\tкресло\t80\t87\t80\n1_2\tкресло\t80\t87\t80\n1_3\tкресло\t80\t87\t80\n1_4\tкресло\t\t\t\n', encoding='utf-8')
    rez = FZ.katalog(str(tsv), str(tmp_path))
    assert [r.get('kod') for r in rez] == ['ne_proporcii', '', 'net_glb', 'net_razmerov'], rez
    s = FZ.svodka(rez, FZ.pravila())
    assert 'кресл | 4 | 1 | 1 | 0 | 2 | 1 | 0 | 50.0 %' in s, s
