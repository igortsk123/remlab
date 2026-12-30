"""Вход конвейера для divan.ru из MCP (слова владельца TG 5048, 5053, 5057/5060, 12.12): размеры — сперва MCP, нет размеров/нет в MCP — не входит, текстиль 2 из 3,
вырезка из MCP, если в каталоге dev её нет. Без сети и БД: MCP-ответы — уже разобранные."""
import json
import os
import time
import threading
import shutil
import sys
import tempfile
import atexit
import types

import pytest

from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..')))

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import remlab_tmp  # noqa: E402
remlab_tmp.use("test_vhod_mcp")
from tools.scout.konveyer import vhod_mcp as V  # noqa: E402
from tools.scout.konveyer import shag_forma as F  # noqa: E402
from tools.scout import dimless as DL  # noqa: E402
from tools.scout.konveyer import klass_foto as KF  # noqa: E402
from tools.scout.konveyer import shag_put as SP  # noqa: E402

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
    r0 = V.reshit('лампа', {'sh': 58, 'g': 23, 'v': 79}, {}, True)                                  # Д5 (Z478): MCP пуст ЦЕЛИКОМ — одна карточка размер не подтверждает
    assert r0['reshenie'] == 'otsev' and r0['prichina'].startswith(V.LINE_NET_RAZMEROV) and r0['razmery'] is None, r0
    assert 'MCP пуст' in r0['prichina'], r0


def test_reshit_pustoj_chastichnyj_polnyj_mcp_d5():
    kart = {'sh': 58, 'g': 23, 'v': 79}
    n = {'sh': 0, 'g': 0, 'v': 0}
    assert V.reshit('лампа', kart, n, True)['reshenie'] == 'otsev'                                  # нули = пусто, как {}
    assert V.reshit('стол', kart, {}, True)['reshenie'] == 'otsev'                                  # не только лампа: напольное без подтверждения не входит
    ch = V.reshit('лампа', kart, {'sh': 60, 'g': 0, 'v': 0}, True)                                   # частичный: MCP главнее, молчащее дополняет карточка (как раньше)
    assert ch['reshenie'] == 'ok' and ch['razmery']['sh'] == 60 and ch['razmery']['istochnik']['g'] == 'karta (MCP молчит по этой мере)', ch
    pl = V.reshit('лампа', kart, {'sh': 60, 'g': 25, 'v': 80}, True)                                 # полный: всё из MCP
    assert pl['reshenie'] == 'ok' and set(pl['razmery']['istochnik'].values()) == {'mcp'}, pl
    iz = V.reshit('лампа', {**kart, 'istochnik': {'sh': 'чертёж', 'g': 'чертёж', 'v': 'чертёж'}}, {}, True)   # размер найден в данных магазина (страница, чертёж) — годен
    assert iz['reshenie'] == 'ok' and set(iz['razmery']['istochnik'].values()) == {'чертёж'}, iz
    mix = V.reshit('лампа', {**kart, 'istochnik': {'sh': 'чертёж'}}, {}, True)                        # подтверждена одна мера — две других карточкой не подтверждены
    assert mix['reshenie'] == 'otsev', mix
    dek = V.reshit('подушка', {'sh': 50, 'g': 30, 'v': 0}, {}, True)                                 # декор и так идёт без размеров — с пометкой; карточка размером не становится
    assert dek['reshenie'] == 'ok' and dek['pometka'] == V.POMETKA_BEZ_RAZMERA and not any(dek['razmery'][x] for x in ('sh', 'g', 'v')), dek
    assert V.reshit('диван', kart, None, True)['prichina'] == V.LINE_NET_V_MCP                       # нет записи в MCP — прежний отсев
    assert V.reshit('шкаф', {'sh': 60, 'g': 177, 'v': 220}, None, False)['reshenie'] == 'ok'        # не магазин MCP — как раньше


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
    d = V.reshit('подушка', {}, {'sh': 50, 'g': 0, 'v': 0}, True)                                    # декор идёт и без размеров — с пометкой (TG 5663)
    assert d['reshenie'] == 'ok' and d['pometka'] == V.POMETKA_BEZ_RAZMERA, d
    assert V.reshit('стол', {}, {'sh': 120, 'g': 60, 'v': 0}, True)['reshenie'] == 'otsev'
    assert 'role_prior' not in json.dumps(t) and 'mesh_ratio' not in json.dumps(t), 'приоры/пропорции меша для конвейера не используются'


def test_reshit_kover_zapret_kartina_kodom_chuzhoj_magazin_kak_est():
    for rol in ('ковёр', 'ковер', 'картина'):                                                      # одно решение на все роли канона no_3d_roles: плоскость рисует код, не «не годен»
        k = V.reshit(rol, OK3 if rol != 'картина' else {}, OK3 if rol != 'картина' else None, True)
        assert k['reshenie'] == 'kodom' and 'рисует код' in k['prichina'] and 'не 3D' in k['prichina'], (rol, k)
    import asset_strategy as AS
    assert not any(hasattr(V, x) for x in ('KOVER', 'KODOM', 'LINE_KOVER', 'LINE_KODOM')), 'своих списков ролей и строк во входе нет — только канон'
    assert AS.is_no_3d('ковёр') and AS.is_no_3d('картина')
    c = V.reshit('шкаф', {'sh': 60, 'g': 177, 'v': 220}, None, False)                               # не магазин MCP: карточка как есть, отсев — шаг put
    assert c['reshenie'] == 'ok' and c['razmery']['istochnik'] == {'sh': 'karta', 'g': 'karta', 'v': 'karta'}, c


def test_reshit_magazin_bez_mcp_dve_mery_ne_vhodit_tekstil_prohodit():
    """Директор 12.12 (❓3): то же правило, что для MCP — у магазина без MCP 2 меры из 3 (не текстиль) на входе отсеиваются строкой «нет размеров в карточке»."""
    r = V.reshit('стенка', {'sh': 0, 'g': 143, 'v': 45}, None, False)
    assert r['reshenie'] == 'otsev' and r['prichina'].startswith(V.LINE_NET_V_KARTE) and 'известно 2 из 3' in r['prichina'], r
    assert V.reshit('шкаф', {'sh': 0, 'g': 23, 'v': 220}, None, False)['reshenie'] == 'otsev'
    assert V.reshit('подушка', {'sh': 40, 'g': 40, 'v': 0}, None, False)['reshenie'] == 'tekstil'
    assert V.reshit('диван', {}, None, False)['reshenie'] == 'otsev'


def test_sobrat_karta_iz_kartochki_razmery_sm_zachityvaetsya():
    """Форма достраивает габариты из kartochki[номер].razmery_sm — вход не отсеивает то, что форма достроит."""
    iz, f75, out = (tempfile.mkdtemp(prefix='k-', dir=TMP) for _ in range(3))
    from tools.scout.konveyer.kontrakt import sha_fayla
    _png(os.path.join(iz, '93965_8.rgba.png'))
    json.dump({'93965:8': {'role': 'стенка', 'name': 'x', 'image_url': 'u', 'input_png_sha256': sha_fayla(os.path.join(iz, '93965_8.rgba.png'))}}, open(os.path.join(iz, 'inputs.json'), 'w'))
    dop = {'vyrezki': iz, 'roli': {'93965:8': 'стенка'}, 'razmery': {'93965:8': {'sh': 0, 'g': 143, 'v': 45}}, 'kartochki': {'93965:8': {'razmery_sm': [200, 45, 143]}}}
    dop['razmery_stranicy'] = {'93965:8': {'pometka': 'на фото декор — в модели'}}          # замечание со страницы товара доходит до пометок входа
    res = V.sobrat(['93965:8'], dop, {}, f75, iz, out)
    assert res['ostalis'] == ['93965:8'] and res['dop']['razmery']['93965:8']['sh'] == 200, res
    assert 'на фото декор — в модели' in res['itog']['pometki']['93965:8'], res['itog']
    dop['kartochki'] = {}
    res2 = V.sobrat(['93965:8'], dop, {}, f75, iz, tempfile.mkdtemp(prefix='k2-', dir=TMP))
    assert res2['ostalis'] == [] and res2['otsev']['93965:8'].startswith(V.LINE_NET_V_KARTE), res2


def _png(path, a=255):
    Image.new('RGBA', (40, 30), (200, 50, 50, a)).save(path)


def test_sobrat_filtr_na_vhode_vyrezka_iz_mcp_i_itog_chislom(set_vyrezki):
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
    res0 = V.sobrat(list(ids.values()), dop, mcp, f75, iz, tempfile.mkdtemp(prefix='b-', dir=TMP))   # вход единым модулем не сделан: сырой v0 без метки не берём — gen отказал бы всю пачку
    assert ids['tab'] not in res0['ostalis'] and res0['otsev'][ids['tab']] == V.LINE_NET_METKI and res0['itog']['vyrezka_iz_mcp'] == [], res0
    sd = os.path.join(TMP, 'sdelannye')                                                                      # папка make_inputs.py: PNG + inputs.json с origin
    os.makedirs(sd)
    _png(os.path.join(sd, '112923_2.rgba.png'))
    json.dump({ids['tab']: {'role': 'кровать детская', 'name': 'tab', 'image_url': 'https://cdn/x', 'origin': {'method': 'cutout_one'},
                            'input_png_sha256': sha_fayla(os.path.join(sd, '112923_2.rgba.png'))}}, open(os.path.join(sd, 'inputs.json'), 'w'))
    res = V.sobrat(list(ids.values()), dop, mcp, f75, iz, out, sdelannye=sd)
    assert res['ostalis'] == [ids[x] for x in ('dom', 'tab', 'pil', 'art', 'oth')], res['ostalis']
    assert res['otsev'][ids['lamp']].startswith(V.LINE_NET_RAZMEROV) and 'MCP пуст' in res['otsev'][ids['lamp']], res['otsev']     # Д5: MCP пуст, в карточке есть 58×23×79 — не подтверждено
    assert res['otsev'][ids['bed']].startswith(V.LINE_NET_RAZMEROV) and res['otsev'][ids['net']] == V.LINE_NET_V_MCP, res['otsev']
    assert ids['rug'] in res['otsev'] and ids['art'] not in res['otsev'], 'картину делает код — она идёт в прогон без вырезки и размеров входа; ковёр — нет'
    it = res['itog']
    assert it['vhod'] == 9 and it['tekstil'] == 1 and 'kover' not in it and it['kodom'] == [ids['rug'], ids['art']] and it['vyrezka_iz_mcp'] == [ids['tab']], it
    assert it['ok_iz_mcp'] == 2 and it['razmer_iz_mcp_polnyj'] == 2 and it['razmer_dopolnen_kartoy'] == 0 and it['ok_kartochka_magazin_bez_mcp'] == 1, it
    assert res['dop']['razmery'][ids['dom']]['sh'] == 100, 'MCP главнее старого значения карточки'
    assert res['dop']['vyrezki'] == out and res['dop']['razmery'][ids['pil']]['v'] == 0.0
    rows = json.load(open(os.path.join(out, 'inputs.json')))
    nov = rows[ids['tab']]
    assert nov['input_png_sha256'] == sha_fayla(os.path.join(out, '112923_2.rgba.png')) and nov['role'] == 'кровать детская' and nov['origin']['method'] == 'cutout_one', 'метка происхождения переносится с вырезкой'
    assert os.path.isfile(os.path.join(out, '112923_1.rgba.png')), 'вырезка каталога подтянута в новую папку'


def test_sobrat_net_vyrezki_nigde_otsev_a_ne_padenie():
    iz, f75, out = (tempfile.mkdtemp(prefix='x-', dir=TMP) for _ in range(3))
    dop = {'vyrezki': iz, 'roli': {'112923:1': 'диван'}, 'razmery': {}}
    res = V.sobrat(['112923:1'], dop, {'112923:1': OK3}, f75, iz, out)
    assert res['ostalis'] == [] and res['otsev']['112923:1'] == V.LINE_NET_VYREZKI, res


def test_magaziny_mcp_iz_kanona_views_gate_a_ne_iz_koda(monkeypatch):
    """Совет 293 P3: магазины MCP — `mcp_shops` из rules/views-gate.json; в коде входа номера магазина нет."""
    import views_gate as VG
    iz, f75, out = (tempfile.mkdtemp(prefix='m-', dir=TMP) for _ in range(3))
    dop = {'vyrezki': iz, 'roli': {'555:1': 'шкаф'}, 'razmery': {'555:1': {'sh': 60, 'g': 50, 'v': 0}}}
    monkeypatch.setattr(VG, 'rules', lambda path=None: {'mcp_shops': ['555']})
    r = V.sobrat(['555:1'], dop, {'555:1': None}, f75, iz, out)
    assert r['otsev']['555:1'] == V.LINE_NET_V_MCP, r                                                      # магазин 555 объявлен MCP-магазином в каноне → «нет в MCP»
    monkeypatch.setattr(VG, 'rules', lambda path=None: {'mcp_shops': ['112923']})
    r = V.sobrat(['555:1'], dop, {'555:1': None}, f75, iz, out)
    assert r['otsev']['555:1'].startswith(V.LINE_NET_V_KARTE), r                                           # не MCP-магазин: карточка как есть, 2 меры из 3 — «нет размеров в карточке»
    src = open(V.__file__, encoding='utf-8').read()
    assert "'112923'" not in src.replace("--magaziny", ''), 'номера магазина в коде входа нет'


def test_vysota_teksila_s_modeli_ne_vydumana():
    # высота = ВЕРТИКАЛЬНАЯ ось Y модели (порядок [X, Y, Z], glTF Y вверх), а не наименьшая мера (директор 12.12, совет 293 P1)
    assert F.vysota_s_modeli([45.0, None, 15.0], [45, 45, 15]) == 45.0, 'стоящая подушка 45×45×15: высота 45, не блин 15'
    assert F.vysota_s_modeli([45.0, None, 15.0], [90, 90, 30]) == 45.0, 'масштаб сырой модели не важен: два горизонтальных размера сводятся к карточке'
    assert F.vysota_s_modeli([15.0, None, 45.0], [45, 45, 15]) == 45.0, 'ширина/глубина карточки в другом порядке, чем оси модели — сумма горизонтальных мер, не пары'
    assert F.vysota_s_modeli([170.0, None, 130.0], [170, 3, 130]) == 3.0, 'плед 170/3/130: высота ≈ 3'
    assert F.vysota_s_modeli([50.0, None, 30.0], [10, 4, 20]) == 10.7, 'лежащая подушка: Y=4 при X+Z=30 → масштаб 80/30, высота 4×2,667'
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


@pytest.fixture
def bez_torch(monkeypatch):
    """Цепочка вырезки берёт torch только внутри функций: в CI без него подставляется пустой модуль (как в tests_cutout_one), после теста убирается."""
    try:
        import torch  # noqa: F401
    except ImportError:
        monkeypatch.setitem(sys.modules, 'torch', types.ModuleType('torch'))


def _kadr(f75, k, fon=None, box=(100, 80, 800, 640), pole=45, w=900, h=700, vtoroj=None, v='v0.png'):
    """Кадр MCP как после скачивания: оригинал в raw/ и обрезка с прозрачным полем в foto75/. fon=None — фон снят; цвет — однотонный фон; 'komnata' — пёстрый."""
    im = Image.new('RGBA', (w, h), (0, 0, 0, 0) if fon is None else (210, 210, 210, 255) if fon == 'komnata' else (*fon, 255))
    d = ImageDraw.Draw(im)
    if fon == 'komnata':
        for x in range(0, w, 30):
            d.rectangle([x, 0, x + 29, h], fill=((x * 7) % 256, (x * 3) % 256, (x * 11) % 256, 255))
    d.rounded_rectangle([box[0], box[1], box[2] - 1, box[3] - 1], radius=90, fill=(150, 90, 50, 255))          # углы скруглены: настоящий предмет свою рамку целиком не заполняет
    if vtoroj:
        d.rectangle([vtoroj[0], vtoroj[1], vtoroj[2] - 1, vtoroj[3] - 1], fill=(40, 40, 40, 255))
    obrez = im if fon is not None else im.crop(im.getchannel('A').getbbox())
    holst = Image.new('RGBA', (obrez.width + 2 * pole, obrez.height + 2 * pole), (0, 0, 0, 0))
    holst.paste(obrez, (pole, pole))
    for koren, img in (('raw', im), (os.path.basename(f75), holst)):
        p = os.path.join(os.path.dirname(f75), koren, k, v)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        img.save(p)


def _f75():
    return os.path.join(tempfile.mkdtemp(prefix='k-', dir=TMP), 'foto75')


def _katalog(iz, nomera, rol):
    from tools.scout.konveyer.kontrakt import sha_fayla
    rows = {}
    for n in nomera:
        p = os.path.join(iz, n.replace(':', '_') + '.rgba.png')
        _png(p)
        rows[n] = {'role': rol, 'name': n, 'image_url': 'u', 'input_png_sha256': sha_fayla(p)}
    json.dump(rows, open(os.path.join(iz, 'inputs.json'), 'w'))
    return rows


@pytest.fixture
def set_vyrezki(monkeypatch, bez_torch):
    """Вместо BiRefNet: непрозрачно всё, что отличается от цвета угла. Считаем вызовы — видно, резали ли сетью."""
    monkeypatch.delenv('VIEWS_GATE_FOTO75', raising=False)
    sys.path.append(os.path.join(V.SCOUT, 'salad'))
    import cutout_one as CO1
    import cutout_origin as CO
    vyzovy = []

    def mask_net(img):
        vyzovy.append(img.size)
        src = img.convert('RGB')
        m = ImageChops.difference(src, Image.new('RGB', src.size, src.getpixel((0, 0)))).convert('L').point(lambda x: 255 if x > 12 else 0)
        out = src.convert('RGBA')
        out.putalpha(m)
        return out, CO.MASK_SOURCE, None

    monkeypatch.setattr(CO1, 'mask_net', mask_net)
    return vyzovy


def test_napolnoe_tolko_s_razmerami_dekor_mozhno_bez():
    """Владелец TG 5663: напольное без всех трёх мер не пускаем («ждёт размера»), без них идёт лишь декор — и с пометкой."""
    dve = {'sh': 0.0, 'g': 30.0, 'v': 45.0}
    for role in ('шкаф', 'стенка', 'кровать', 'тв-тумба', 'неведомое', ''):
        for divan in (True, False):
            res = V.reshit(role, dve, dve, divan)
            assert res['reshenie'] == 'otsev' and res['prichina'].endswith('ждёт размера'), (role, divan, res)
    for role in ('ваза', 'картина', 'Подушка'):
        assert V.DL.mozhno_bez_razmerov(role), role
    res = V.reshit('ваза', dve, dve, False)
    assert res['reshenie'] == 'ok' and res['pometka'] == V.POMETKA_BEZ_RAZMERA, res
    svoi = {'sh': 143.0, 'g': 40.0, 'v': 45.0, 'istochnik': {'g': 'чертёж на странице товара'}}
    assert V.reshit('стенка', svoi, None, False)['razmery']['istochnik'] == {'sh': 'karta', 'g': 'чертёж на странице товара', 'v': 'karta'}


def test_nedostayushij_razmer_po_poryadku_istochnikov():
    """Канва владельца (TG 5667): вторая таблица каталога → MCP → страница магазина; известное не перебиваем, чего нигде нет — не выдумываем."""
    from tools.scout.konveyer import razmery_istochniki as RI
    dop = {'razmery_vtoraya': {'1:1': {'g': 40, 'sh': 999}}, 'razmery_mcp': {'1:1': {'g': 41, 'v': 45}},
           'razmery_stranicy': {'1:1': {'v': 50}, '1:2': {'g': 30, 'istochnik': 'чертёж https://x/1'}}}
    a = RI.dobrat({'sh': 143, 'g': 0, 'v': 0, 'istochnik': 'карточка'}, '1:1', dop)
    assert (a['sh'], a['g'], a['v']) == (143, 40, 45), a
    assert a['istochnik'] == {'sh': 'карточка', 'g': 'вторая таблица каталога', 'v': 'MCP divan.ru'}, a
    b = RI.dobrat({'sh': 138, 'v': 30}, '1:2', dop)
    assert b['g'] == 30 and b['istochnik'] == {'g': 'чертёж https://x/1'}, b
    assert RI.dobrat({'sh': 23, 'v': 220}, '1:3', dop) == {'sh': 23, 'v': 220}
    zaprosy = []
    t = RI.vtoraya_tablica(['1:1', "x' or 1=1"], db=lambda s: zaprosy.append(s) or [['1:1', '221', '217', '']])
    assert t == {'1:1': {'sh': 221.0, 'g': 217.0, 'v': 0.0}} and ' or ' not in zaprosy[0], (t, zaprosy)


def test_klass_kadra_gotovo_studiya_interyer_i_somnenie_strozhe():
    f75 = _f75()
    _kadr(f75, 'chisto', None)
    _kadr(f75, 'lampa', (242, 241, 239))
    _kadr(f75, 'komnata', 'komnata')
    _kadr(f75, 'kasanie', None, box=(100, 0, 800, 640), vtoroj=None)
    _kadr(f75, 'dva', None, box=(60, 80, 380, 640), vtoroj=(520, 80, 840, 640))
    kl = {}
    for k in ('chisto', 'lampa', 'komnata', 'kasanie', 'dva'):
        kl[k] = KF.klass(Image.open(os.path.join(f75, k, 'v0.png')), Image.open(os.path.join(os.path.dirname(f75), 'raw', k, 'v0.png')))[:2]
    assert {k: v[0] for k, v in kl.items()} == {'chisto': 'gotovo', 'lampa': 'studiya', 'komnata': 'interyer', 'kasanie': 'interyer', 'dva': 'interyer'}, kl
    assert KF.klass(Image.open(os.path.join(f75, 'chisto', 'v0.png')), None)[0] == 'studiya', 'касание проверить нечем — «как есть» не берём'
    somnenie = Image.new('RGB', (400, 400), (200, 200, 200))
    ImageDraw.Draw(somnenie).rectangle([0, 0, 150, 45], fill=(20, 20, 20))                  # полоса по краю однотонна на ≈0,86: между порогами
    k, why, m = KF.klass(somnenie, None)
    assert k == 'interyer' and 0.8 < m['odnoton'] < 0.95 and 'сомнение' in why, (k, why, m)


def test_sobrat_klass_reshaet_kak_brat_v0(set_vyrezki):
    """готово → родная альфа без сети; прямоугольник на ровном фоне (лампа) → вырезка сетью; комната → берём сетью с пометкой «брак» (директор 12.12, TG 5625); чужой магазин → каталог."""
    from tools.scout.konveyer.kontrakt import sha_fayla
    from tools.scout.salad import cutout_origin as CO
    iz, out = (tempfile.mkdtemp(prefix='n-', dir=TMP) for _ in range(2))
    f75 = _f75()
    ids = ['112923:1', '112923:2', '112923:4', '93965:3']
    _katalog(iz, ids, 'стол')
    _kadr(f75, '112923_1', None)
    _kadr(f75, '112923_2', (242, 241, 239))
    _kadr(f75, '112923_4', None, box=(100, 0, 800, 640))                            # кадр касается рамки
    _kadr(f75, '93965_3', None)
    dop = {'vyrezki': iz, 'roli': {n: 'стол' for n in ids}, 'razmery': {n: OK3 for n in ids}}
    bylo = sha_fayla(os.path.join(iz, '112923_1.rgba.png'))
    V.sobrat(ids, dop, {n: OK3 for n in ids}, os.path.join(f75, 'net'), iz, out)          # первый проход: фото MCP нет — в новой папке ссылки на каталог
    res = V.sobrat(ids, dop, {n: OK3 for n in ids}, f75, iz, out)
    assert res['ostalis'] == ids and res['itog']['vyrezka_iz_mcp'] == ['112923:1', '112923:2', '112923:4'] and not res['otsev'], res
    assert res['itog']['pometki']['112923:4'] == 'брак: кадр касается рамки' and list(res['itog']['pometki']) == list(res['itog']['nayti_drugie_foto']) == ['112923:4'], res
    rows = json.load(open(os.path.join(out, 'inputs.json')))
    for n, metod, klass in (('112923:1', 'mcp_alpha', 'gotovo'), ('112923:2', 'mcp_set', 'studiya')):
        row, put = rows[n], os.path.join(out, n.replace(':', '_') + '.rgba.png')
        assert (row['metod'], row['kadr'], row['klass']) == (metod, 'v0.png', klass), row
        assert not os.path.islink(put) and row['input_png_sha256'] == sha_fayla(put) and CO.check_png(put, row) == [], CO.check_png(put, row)
        assert SP._kak_est(put, row, {}) == '', (n, SP._kak_est(put, row, {}))
    brak = rows['112923:4']                                                          # брак «как есть» не идёт: вырезан сетью и помечен
    assert (brak['metod'], brak['klass']) == ('mcp_set', 'interyer') and brak['pometka'] == res['itog']['pometki']['112923:4'], brak
    assert ('divan-mcp-alpha' in json.dumps(rows['112923:1']['origin'])) and 'divan-mcp-alpha' not in json.dumps(rows['112923:2']['origin'])
    assert len(set_vyrezki) == 2 and set_vyrezki[0] == (900, 700), 'сетью режем лампу (кадр с фоном) и брак, «готово» — никогда'
    assert sha_fayla(os.path.join(iz, '112923_1.rgba.png')) == bylo, 'вырезка каталога не переписана через ссылку'
    assert 'metod' not in rows['93965:3'] and os.path.islink(os.path.join(out, '93965_3.rgba.png')), 'не MCP-магазин — каталог'
    put = os.path.join(out, '112923_1.rgba.png')                                            # шаг put: «как есть» без класса «готово» или прямоугольник не проходит
    assert 'не «готово»' in SP._kak_est(put, {**rows['112923:1'], 'klass': None}, {}) or 'а не «готово»' in SP._kak_est(put, {**rows['112923:1'], 'klass': None}, {})
    plohoj = os.path.join(out, 'pryamougolnik.png')
    Image.open(os.path.join(f75, '112923_2', 'v0.png')).save(plohoj)
    assert 'прямоугольник' in SP._kak_est(plohoj, rows['112923:1'], {})


def test_vhod_iz_mcp_v0_i_pri_reject_glazom_i_zerkalo_setyu(set_vyrezki):
    """v0 берётся всегда (TG 5604), даже отвергнутый глазом; роли со своим шагом вырезки (зеркало: стекло) родную альфу не берут — режем сетью."""
    f75 = _f75()
    _kadr(f75, '112923_1', None)
    _kadr(f75, '112923_1', None, box=(100, 300, 800, 500), v='v1.png')
    pravila = os.path.join(os.path.dirname(f75), 'pravila.json')
    json.dump({'mcp_shops': ['112923'], 'verdicts': {'112923_1': {'reject': {'v0.png': 'выдвинут ящик'}}}}, open(pravila, 'w'))
    row, pochemu = V.vhod_iz_mcp('112923:1', 'комод', {}, f75, os.path.join(f75, 'vhod.png'), pravila)
    assert row and (row['kadr'], row['metod']) == ('v0.png', 'mcp_alpha') and not set_vyrezki, (row, pochemu)
    row, pochemu = V.vhod_iz_mcp('112923:1', 'зеркало', {}, f75, os.path.join(f75, 'zerk.png'), pravila)
    assert row and row['metod'] == 'mcp_set' and set_vyrezki and 'роль не берёт' in row['klass_prichina'], (row, pochemu)


def test_nepolnaya_kartochka_s_pereputannymi_osyami():
    from tools.scout.konveyer import razmery_istochniki as RI
    karta = {'sh': 0.0, 'g': 143.0, 'v': 45.0, 'istochnik': 'карточка'}            # ширина записана в глубину (живой случай: стенка, ТВ-тумба)
    r = RI.dobrat(karta, '1:2', {'razmery_stranicy': {'1:2': {'sh': 143, 'g': 40, 'v': 45, 'istochnik': 'чертёж'}}})
    assert (r['sh'], r['g'], r['v']) == (143.0, 40.0, 45.0) and r['istochnik'] == {x: 'чертёж' for x in ('sh', 'g', 'v')}
    r = RI.dobrat({'sh': 0, 'g': 23, 'v': 220}, '1:2', {'razmery_vtoraya': {'1:2': {'sh': 23, 'g': 0, 'v': 220}}})      # стеллаж: одно число — не две меры
    assert (r['sh'], r['g'], r['v']) == (23.0, 0.0, 220.0) and 'g' not in r['istochnik']
    r = RI.dobrat(karta, '1:2', {'razmery_stranicy': {'1:2': {'g': 40}}})          # неполный источник чужую меру не перебивает
    assert (r['sh'], r['g'], r['v']) == (0.0, 143.0, 45.0)


def test_ten_v_rodnoj_alfe_ne_beryom_kak_est():
    import io
    from PIL import Image, ImageDraw
    from tools.scout.konveyer import klass_foto as KF
    chistyj = Image.new('RGBA', (800, 600), (0, 0, 0, 0))
    ImageDraw.Draw(chistyj).rectangle([150, 100, 650, 420], fill=(120, 60, 60, 255))
    for x in (170, 610):                                                          # ножки
        ImageDraw.Draw(chistyj).rectangle([x, 420, x + 20, 500], fill=(20, 20, 20, 255))
    s_tenyu = chistyj.copy()
    ImageDraw.Draw(s_tenyu).rectangle([191, 440, 609, 505], fill=(0, 0, 0, 90))   # полупрозрачная тень под диваном
    assert KF.klass(chistyj, chistyj)[0] == 'gotovo' and KF.ten(chistyj) < 0.05
    kl, pochemu, m = KF.klass(s_tenyu, s_tenyu)
    assert kl == 'studiya' and 'тень' in pochemu and m['ten'] > 0.15, (kl, pochemu, m)
    b = io.BytesIO()
    s_tenyu.save(b, 'PNG')
    dlya_seti = Image.open(io.BytesIO(V._dlya_seti(b.getvalue(), None))).convert('RGB')
    assert dlya_seti.getpixel((400, 470)) == (255, 255, 255), 'тень до сети не доходит'
    assert dlya_seti.getpixel((400, 250)) == (120, 60, 60) and dlya_seti.getpixel((180, 470)) == (20, 20, 20), 'сам предмет и ножки на месте'


def test_ten_na_polu_ne_vtoroj_predmet():
    """Кресло 112923:2295103692483064794 (14.12): тень под ним (альфа ≈50) считалась вторым «крупным куском» и выбрасывала чистые виды как интерьер."""
    from PIL import Image, ImageDraw
    from tools.scout.konveyer import klass_foto as KF
    kreslo = Image.new('L', (2500, 1656), 0)
    d = ImageDraw.Draw(kreslo)
    d.rectangle([700, 100, 1800, 1300], fill=255)
    d.rectangle([700, 1556, 1800, 1640], fill=52)                       # тень отдельно от предмета
    assert KF.kuskov(kreslo, 0.03) == 1
    d.rectangle([2000, 600, 2400, 1100], fill=255)                      # настоящий второй предмет по-прежнему виден
    assert KF.kuskov(kreslo, 0.03) == 2


def test_sobrat_pishet_spisok_foto_ok_i_shag_put_beret_ego_a_ne_zhivye_vorota(monkeypatch, bez_torch):
    """З4 (konveyer-75-vse-01): вход 1а записывает в inputs.json список кадров, принятых воротами (с хешами); шаг put берёт его; файл изменился — список устарел, живые ворота."""
    from tools.scout.konveyer import shag_put as SP
    iz, f75, out = (tempfile.mkdtemp(prefix='z4-', dir=TMP) for _ in range(3))
    ids = ['112923:1', '93965:3']
    _katalog(iz, ids, 'стол')
    _kadr(f75, "112923_1", None)
    _kadr(f75, "112923_1", None, box=(100, 300, 800, 500), v="v1.png")
    json.dump([{'id': '112923_1', 'files': [{'file': 'v0.png'}, {'file': 'v1.png'}]}], open(os.path.join(f75, 'index.json'), 'w'))
    json.dump({'products': [{'id': '112923_1', 'v1plus_cutouts': [{'view': 'v1.png', 'tier': 'whole'}]}]}, open(os.path.join(f75, 'v1plus-vyrezki.json'), 'w'))
    monkeypatch.delenv('VIEWS_GATE_FOTO75', raising=False)
    dop = {'vyrezki': iz, 'roli': {n: 'стол' for n in ids}, 'razmery': {n: OK3 for n in ids}}
    V.sobrat(ids, dop, {n: OK3 for n in ids}, f75, iz, out)
    rows = json.load(open(os.path.join(out, 'inputs.json')))
    ok = rows['112923:1']['foto_ok']
    assert [e['view'] for e in ok] == ['v0.png', 'v1.png'] and all(len(e['sha256']) == 64 and os.path.isfile(e['path']) for e in ok), ok
    assert 'foto_ok' not in rows['93965:3'], 'не MCP-магазин — списка нет'
    pv = {'known': True, 'usable': [{'view': 'v0.png', 'path': ok[0]['path']}], 'rejected': [], 'note': '', 'eye': False}
    pv2, info = SP._foto_ok_iz_vhoda(rows['112923:1'], pv)
    assert [u['view'] for u in pv2['usable']] == ['v0.png', 'v1.png'] and info['foto_ok_iz'] == 'vhod_1a' and info['foto_ok_rashozhdenie']['zhivye_vorota'] == ['v0.png'], (pv2, info)
    assert SP._foto_ok_iz_vhoda({}, pv) == (pv, {}), 'поля нет — живые ворота как раньше'
    with open(ok[1]['path'], 'ab') as f:
        f.write(b'x')
    pv3, info3 = SP._foto_ok_iz_vhoda(rows['112923:1'], pv)
    assert pv3 is pv and info3['foto_ok_iz'] == 'zhivye_vorota' and info3['foto_ok_ustarelo'] == 'v1.png', info3


def test_vhod_1a_kladyot_mv_v_svoyu_papku(monkeypatch, bez_torch):
    """З4: в dop входа 1а папка входов mv — своя, рядом с вырезками; прежняя (готовые входы другого дня) не наследуется."""
    iz, f75, out = (tempfile.mkdtemp(prefix='z4mv-', dir=TMP) for _ in range(3))
    ids = ['112923:1']
    _katalog(iz, ids, 'стол')
    _kadr(f75, '112923_1', None)
    dop = {'vyrezki': iz, 'mv_vhody': '/staroe/inputs-mv', 'roli': {n: 'стол' for n in ids}, 'razmery': {n: OK3 for n in ids}}
    res = V.sobrat(ids, dop, {n: OK3 for n in ids}, f75, iz, os.path.join(out, 'vyrezki'))
    assert res['dop']['mv_vhody'] == os.path.join(out, 'mv')
    assert dop['mv_vhody'] == '/staroe/inputs-mv', 'чужой dop не меняем'


def test_perenesti_mv_tolko_iz_kadrov_s_galkoj():
    """З4: прежний вход mv берётся, только если все его кадры из списка ✓; с посторонним кадром, без списка и без записи о происхождении — нет; прежняя папка цела."""
    import zipfile
    iz, out = (tempfile.mkdtemp(prefix='z4p-', dir=TMP) for _ in range(2))
    v = os.path.join(out, 'mv')
    kadry = {'112923_1': ['v0.png', 'v2.png'], '112923_2': ['v0.png', 'v7.png'], '112923_3': ['v0.png', 'v2.png'], '112923_4': ['v0.png', 'v2.png']}
    for k, vidy in kadry.items():
        with zipfile.ZipFile(os.path.join(iz, k + '.rgba.png'), 'w') as z:
            z.writestr('transforms.json', json.dumps({'frames': [{'file_path': f'view{i:02d}_{x}'} for i, x in enumerate(vidy)]}))
    json.dump({f'112923:{i}': {'n': i} for i in (1, 2, 3)}, open(os.path.join(iz, 'inputs.json'), 'w'))
    ok = [{'view': 'v0.png'}, {'view': 'v2.png'}]
    rows = {'112923:1': {'foto_ok': ok}, '112923:2': {'foto_ok': ok}, '112923:3': {}, '112923:4': {'foto_ok': ok}}
    do = sorted(os.listdir(iz))
    assert V.perenesti_mv(iz, v, rows) == ['112923:1']
    assert sorted(os.listdir(v)) == ['112923_1.rgba.png', 'inputs.json'] and json.load(open(os.path.join(v, 'inputs.json'))) == {'112923:1': {'n': 1}}
    assert sorted(os.listdir(iz)) == do and V.perenesti_mv(iz, v, rows) == [], 'повтор не перетирает'
    assert V.perenesti_mv(None, v, rows) == [] and V.perenesti_mv(v, v, rows) == []


def _medlennoe_chtenie(monkeypatch, modul):
    """Чтение inputs.json тянется 0,2 с — без замка два писателя прочтут одно и то же и один затрёт другого."""
    def load(f):
        d = json.load(f)
        time.sleep(0.2)
        return d
    monkeypatch.setattr(modul, 'json', types.SimpleNamespace(load=load, loads=json.loads, dumps=json.dumps, dump=json.dump))


def _razom(*dela):
    potoki = [threading.Thread(target=d) for d in dela]
    for p in potoki:
        p.start()
    for p in potoki:
        p.join()


def test_podgotovka_ne_stiraet_chuzhie_stroki(tmp_path, monkeypatch):
    ij = tmp_path / 'inputs.json'
    ij.write_text(json.dumps({'9:9': {'role': 'staraya'}, '3:3': {'role': 'otsejan-teper'}}), encoding='utf-8')
    _medlennoe_chtenie(monkeypatch, V)
    _razom(lambda: V.zapisat_inputs(str(tmp_path), ['1:1', '3:3'], {'1:1': {'role': 'a'}}),
           lambda: V.zapisat_inputs(str(tmp_path), ['2:2'], {'2:2': {'role': 'b'}}))
    assert set(json.loads(ij.read_text(encoding='utf-8'))) == {'9:9', '1:1', '2:2'}
