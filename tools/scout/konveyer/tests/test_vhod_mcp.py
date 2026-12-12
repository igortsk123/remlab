"""Вход конвейера для divan.ru из MCP (слова владельца TG 5048, 5053, 5057/5060, 12.12): размеры — сперва MCP, нет размеров/нет в MCP — не входит, текстиль 2 из 3,
вырезка из MCP, если в каталоге dev её нет. Без сети и БД: MCP-ответы — уже разобранные."""
import json
import os
import shutil
import sys
import tempfile
import atexit

from PIL import Image

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

from tools.scout.konveyer import vhod_mcp as V  # noqa: E402
from tools.scout.konveyer import shag_forma as F  # noqa: E402
from tools.scout import dimless as DL  # noqa: E402

TMP = tempfile.mkdtemp(prefix='vhod-mcp-')
atexit.register(shutil.rmtree, TMP, ignore_errors=True)
OK3 = {'sh': 100, 'g': 50, 'v': 70}


def test_razmery_iz_mcp_dlina_shirina_vysota_i_glubina_glavnee():
    ch = [{'name': 'Длина, см', 'value': '143'}, {'name': 'Ширина', 'value': '40 см'}, {'name': 'Высота', 'value': '60'}, {'name': 'Материал', 'value': 'дуб'}]
    assert V.razmery_iz_mcp(ch) == {'sh': 143.0, 'g': 40.0, 'v': 60.0}
    ch2 = ch + [{'name': 'Глубина', 'value': '2,5'}]
    assert V.razmery_iz_mcp(ch2)['g'] == 2.5, 'глубина главнее ширины (у зеркала «ширина» — не глубина)'
    assert V.razmery_iz_mcp([]) == {'sh': 0.0, 'g': 0.0, 'v': 0.0} and V.razmery_iz_mcp(None) == {'sh': 0.0, 'g': 0.0, 'v': 0.0}


def test_reshit_mcp_glavnee_kartochki_i_dopolnyaet_tolko_molchashchee():
    r = V.reshit('диван', {'sh': 200, 'g': 90, 'v': 80}, {'sh': 205, 'g': 92, 'v': 0}, True)
    assert r['reshenie'] == 'ok' and r['razmery']['sh'] == 205 and r['razmery']['v'] == 80, r
    assert r['razmery']['istochnik'] == {'sh': 'mcp', 'g': 'mcp', 'v': 'karta (MCP молчит по этой мере)'}, r
    r0 = V.reshit('лампа', {'sh': 58, 'g': 23, 'v': 79}, {}, True)                                  # MCP пуст целиком ≠ отказ: карточка, источник записан
    assert r0['reshenie'] == 'ok' and set(r0['razmery']['istochnik'].values()) == {'karta (MCP молчит по этой мере)'}, r0


def test_reshit_net_razmerov_v_mcp_ne_vhodit_a_ne_brak_vnutri():
    r = V.reshit('кровать', {'sh': 217, 'g': 221, 'v': 0}, {'sh': 217, 'g': 221, 'v': 0}, True)
    assert r['reshenie'] == 'otsev' and r['prichina'].startswith(V.LINE_NET_RAZMEROV) and r['razmery'] is None, r
    n = V.reshit('диван', OK3, None, True)                                                          # товара нет в MCP вообще
    assert n['reshenie'] == 'otsev' and n['prichina'] == V.LINE_NET_V_MCP, n
    assert V.reshit('диван', {'sh': 0, 'g': 0, 'v': 0}, {}, True)['reshenie'] == 'otsev'


def test_reshit_tekstil_dve_mery_dostatochno_mebel_net_podstavnyh_net():
    t = V.reshit('подушка', {'sh': 50, 'g': 30, 'v': 0}, {'sh': 50, 'g': 30, 'v': 0}, True)
    assert t['reshenie'] == 'tekstil' and t['razmery']['v'] == 0.0, t                                 # третья мера НЕ выдумана: ноль, высоту даст модель
    assert V.reshit('плед', {}, {'sh': 150, 'g': 130, 'v': 0}, True)['reshenie'] == 'tekstil'
    assert V.reshit('подушка', {}, {'sh': 50, 'g': 0, 'v': 0}, True)['reshenie'] == 'otsev', 'одной меры у текстиля мало'
    assert V.reshit('стол', {}, {'sh': 120, 'g': 60, 'v': 0}, True)['reshenie'] == 'otsev'
    assert 'role_prior' not in json.dumps(t) and 'mesh_ratio' not in json.dumps(t), 'приоры/пропорции меша для конвейера не используются'


def test_reshit_kover_zapret_kartina_kodom_chuzhoj_magazin_kak_est():
    assert V.reshit('ковёр', OK3, OK3, True)['reshenie'] == 'kover'
    k = V.reshit('картина', {}, None, True)
    assert k['reshenie'] == 'kodom' and 'wall_art' in k['prichina']
    c = V.reshit('шкаф', {'sh': 60, 'g': 177, 'v': 220}, None, False)                               # не магазин MCP: карточка как есть, отсев — шаг put
    assert c['reshenie'] == 'ok' and c['razmery']['istochnik'] == {'sh': 'karta', 'g': 'karta', 'v': 'karta'}, c


def _png(path, a=255):
    Image.new('RGBA', (40, 30), (200, 50, 50, a)).save(path)


def test_sobrat_filtr_na_vhode_vyrezka_iz_mcp_i_itog_chislom():
    iz, f75, out = (os.path.join(TMP, d) for d in ('katalog', 'foto75', 'novyj'))
    os.makedirs(iz)
    ids = {'dom': '112923:1', 'tab': '112923:2', 'bed': '112923:3', 'pil': '112923:4', 'net': '112923:5', 'rug': '112923:6', 'art': '112923:7', 'oth': '93965:8', 'lamp': '112923:9'}
    roli = {ids['dom']: 'диван', ids['tab']: 'кровать детская', ids['bed']: 'кровать', ids['pil']: 'подушка', ids['net']: 'стол',
            ids['rug']: 'ковёр', ids['art']: 'картина', ids['oth']: 'шкаф', ids['lamp']: 'лампа'}
    inputs = {}
    for key in ('dom', 'bed', 'pil', 'net', 'oth', 'lamp'):                                                 # вырезка каталога есть
        k = ids[key].replace(':', '_')
        _png(os.path.join(iz, k + '.rgba.png'))
        from tools.scout.konveyer.kontrakt import sha_fayla
        inputs[ids[key]] = {'role': roli[ids[key]], 'name': key, 'image_url': 'u', 'input_png_sha256': sha_fayla(os.path.join(iz, k + '.rgba.png'))}
    json.dump(inputs, open(os.path.join(iz, 'inputs.json'), 'w'))
    os.makedirs(os.path.join(f75, '112923_2'))
    _png(os.path.join(f75, '112923_2', 'v0.png'))                                                           # у «кровати детской» вырезки в каталоге нет, а в MCP — кадры
    dop = {'vyrezki': iz, 'roli': roli, 'razmery': {ids['dom']: {'sh': 1, 'g': 1, 'v': 1}, ids['oth']: {'sh': 60, 'g': 177, 'v': 220}, ids['lamp']: {'sh': 58, 'g': 23, 'v': 79}}, 'kartochki': {}}
    mcp = {ids['dom']: OK3, ids['tab']: {'sh': 230, 'g': 118, 'v': 70}, ids['bed']: {'sh': 217, 'g': 221, 'v': 0}, ids['pil']: {'sh': 50, 'g': 30, 'v': 0},
           ids['net']: None, ids['rug']: None, ids['art']: None, ids['oth']: None, ids['lamp']: {'sh': 0, 'g': 0, 'v': 0}}
    res = V.sobrat(list(ids.values()), dop, mcp, f75, iz, out)
    assert res['ostalis'] == [ids[x] for x in ('dom', 'tab', 'pil', 'oth', 'lamp')], res['ostalis']
    assert res['otsev'][ids['bed']].startswith(V.LINE_NET_RAZMEROV) and res['otsev'][ids['net']] == V.LINE_NET_V_MCP, res['otsev']
    assert ids['rug'] in res['otsev'] and ids['art'] in res['otsev']
    it = res['itog']
    assert it['vhod'] == 9 and it['tekstil'] == 1 and it['kover'] == [ids['rug']] and it['kodom'] == [ids['art']] and it['vyrezka_iz_mcp'] == [ids['tab']], it
    assert it['ok_iz_mcp'] == 3 and it['razmer_iz_mcp_polnyj'] == 2 and it['razmer_dopolnen_kartoy'] == 1 and it['ok_kartochka_magazin_bez_mcp'] == 1, it
    assert res['dop']['razmery'][ids['dom']]['sh'] == 100, 'MCP главнее старого значения карточки'
    assert res['dop']['vyrezki'] == out and res['dop']['razmery'][ids['pil']]['v'] == 0.0
    rows = json.load(open(os.path.join(out, 'inputs.json')))
    nov = rows[ids['tab']]
    assert nov['input_png_sha256'] == sha_fayla(os.path.join(out, '112923_2.rgba.png')) and nov['role'] == 'кровать детская' and 'MCP' in nov['istochnik']
    assert os.path.isfile(os.path.join(out, '112923_1.rgba.png')), 'вырезка каталога подтянута в новую папку'


def test_sobrat_net_vyrezki_nigde_otsev_a_ne_padenie():
    iz, f75, out = (tempfile.mkdtemp(prefix='x-', dir=TMP) for _ in range(3))
    dop = {'vyrezki': iz, 'roli': {'112923:1': 'диван'}, 'razmery': {}}
    res = V.sobrat(['112923:1'], dop, {'112923:1': OK3}, f75, iz, out)
    assert res['ostalis'] == [] and res['otsev']['112923:1'] == V.LINE_NET_VYREZKI, res


def test_vysota_teksila_s_modeli_ne_vydumana():
    # сырая модель 10×20×4 (любой порядок осей); карточка Ш=50, Г=30 → масштаб (50+30)/(20+10)=2.667, высота = 4 × 2.667 = 10.7
    assert F.vysota_s_modeli([50.0, None, 30.0], [10, 20, 4]) == 10.7
    assert F.vysota_s_modeli([50.0, None, 30.0], [4, 10, 20]) == 10.7
    assert F.vysota_s_modeli([50.0, None, 30.0], None) is None and F.vysota_s_modeli([50.0, None, 0], [1, 2, 3]) is None


def test_kartochka_tekstil_dve_mery_iz_pasporta_a_mebel_net():
    tp = tempfile.mkdtemp(prefix='kart-', dir=TMP)
    json.dump({'vhod': {'razmery': {'sh': 50, 'g': 30, 'v': 0}}}, open(os.path.join(tp, 'pasport.json'), 'w'))

    class T:
        nomer, papka = '112923:1', tp

    class Kt:
        dop = {'roli': {'112923:1': 'подушка'}}
    k = F.kartochka(T, Kt)
    assert k['card_cm'] == [50.0, None, 30.0] and '2 из 3' in k['istochnik'], k
    Kt.dop = {'roli': {'112923:1': 'диван'}}
    assert F.kartochka(T, Kt)['card_cm'] is None


def test_dimless_odin_istochnik_tekstilya():
    assert DL.TEKSTIL_BEZ_VYSOTY == ('подушка', 'плед', 'шторы') and DL.bez_vysoty_po_prirode('Подушка')
    assert not DL.bez_vysoty_po_prirode('ковёр'), 'ковёр — не текстиль-исключение: он не 3D'
