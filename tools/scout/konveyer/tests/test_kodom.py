"""Картина и настенное зеркало кодом в конвейере (kodom.py): на каждой роли — модель и причина в паспорте, без машины и денег.

Первые проверки без тяжёлых библиотек (job конвейера ставит только pytest), остальные — там, где есть numpy/PIL/trimesh/shapely/opencv (CI: job с mirror_step)."""
import importlib
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, REPO)

from tools.scout.konveyer import kodom as KD  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import run as RUN  # noqa: E402

ZERK, KART, KOVER, NAPOL, DYRY = ('9:100001', '9:100002', '9:100003', '9:100004', '9:100005')


def test_kakie_roli_delaet_kod():
    assert KD.mozhet('картина') and KD.mozhet('зеркало', 'Зеркало настенное Ири 80') and KD.mozhet(' Зеркало ')
    for role, name in (('ковёр', ''), ('шкаф', 'Шкаф с зеркалом'), ('зеркало', 'Зеркало напольное в раме'), ('зеркало', 'Зеркало настольное'), ('', ''), (None, '')):
        assert not KD.mozhet(role, name), (role, name)


def test_platnyj_shag_tovaru_kodom_mashina_ne_nuzhna(tmp_path):
    """run.py: у «кодового» товара платный шаг идёт при --suho и пустом кошельке; у обычного — нет; метка чужой роли не считается."""
    kod, obych, chuzhaya = (K.Tovar(n, str(tmp_path / n[-1])) for n in (KART, ZERK, KOVER))
    for t in (kod, obych, chuzhaya):
        os.makedirs(t.papka)
    json.dump({'role': 'картина', 'sm': [60, 80, 2.5]}, open(os.path.join(kod.papka, KD.ZAPIS), 'w'))
    json.dump({'role': 'диван'}, open(os.path.join(chuzhaya.papka, KD.ZAPIS), 'w'))
    R = {'sh': {'mashina': True}, 'bez': KD.est}
    assert not RUN.nuzhna_mashina(R, kod) and RUN.nuzhna_mashina(R, obych) and RUN.nuzhna_mashina(R, chuzhaya)
    assert RUN.nuzhna_mashina({'sh': {'mashina': True}, 'bez': None}, kod) and not RUN.nuzhna_mashina({'sh': {}, 'bez': None}, obych)
    KD.zabyt(kod)
    KD.zabyt(kod)
    assert RUN.nuzhna_mashina(R, kod), 'роль сменилась — метка снята, товар снова идёт в нейросеть'


# ---------- с библиотеками ----------

def _libs():
    for m in ('numpy', 'PIL', 'trimesh', 'shapely', 'cv2', 'scipy', 'mapbox_earcut'):
        pytest.importorskip(m)


def _vyrezki(papka):
    import cv2
    import numpy as np
    from PIL import Image
    os.makedirs(papka, exist_ok=True)

    def png(sha, im):
        Image.fromarray(im).save(os.path.join(papka, sha + '.png'))
    for sha, dyra in (('zerk', True), ('sploshnoe', False)):
        im = np.zeros((600, 400, 4), np.uint8)
        cv2.rectangle(im, (2, 2), (397, 597), (70, 40, 20, 255), -1)
        if dyra:
            cv2.rectangle(im, (30, 30), (369, 569), (225, 230, 235, 255), -1)
        png(sha, im)
    im = np.zeros((600, 480, 4), np.uint8)                                     # картина 60×80 в тёмной раме на прозрачном поле
    cv2.rectangle(im, (30, 20), (419, 539), (20, 20, 20, 255), -1)
    cv2.rectangle(im, (42, 32), (407, 527), (215, 180, 170, 255), -1)
    cv2.circle(im, (224, 280), 90, (10, 10, 10, 255), -1)
    png('kart', im)


def _karta(role, sha, name, params=None, verdict='ok'):
    return {'role': role, 'name': name, 'params': params or {}, 'sha': sha, 'verdict': verdict}


KARTY = {
    ZERK: _karta('зеркало', 'zerk', 'Зеркало настенное Тест 50x75', {'Цвет рамы': 'Коричневый'}),
    KART: _karta('картина', 'kart', 'Картина Тест 60x80', {'Размеры': '60x80'}),
    DYRY: _karta('зеркало', 'sploshnoe', 'Зеркало настенное Сплошное 50x75', {'Цвет рамы': 'Коричневый'}),
}
ROLI = {ZERK: 'зеркало', KART: 'картина', KOVER: 'ковёр', NAPOL: 'зеркало', DYRY: 'зеркало'}


def _list(tovar, kontekst):
    """Подмена листа для глаза (настоящий рисует node): проверяет, что ему дали итоговый glb."""
    tovar.fayl('glb')
    dst = tovar.novyj_put('list')
    open(dst, 'wb').write(b'jpg')
    return K.Rezultat(status='proshla', vyhod={'list': dst})


@pytest.fixture(scope='module')
def progon(tmp_path_factory):
    """Один прогон настоящими шагами run.py: потолок 0 долл. и --suho — всё «кодовое» обязано пройти без денег и машины."""
    _libs()
    d = tmp_path_factory.mktemp('kodom')
    _vyrezki(str(d / 'vyr'))
    dop = {'roli': ROLI, 'kod_karty': {**KARTY, NAPOL: _karta('зеркало', 'zerk', 'Зеркало напольное Тест 50x170')}, 'kod_vyrezki': str(d / 'vyr'), 'vyrezki': str(d / 'net')}
    kontekst = K.Kontekst(papka_progona=str(d / 'progon'), suho=True, potolok=0.0, dop=dop)
    cfg = RUN.zagruzit_konfig()
    res = RUN.vypolnit_tovary([ZERK, KART, KOVER, NAPOL, DYRY], kontekst, cfg, podmena={'list': (_list, 'test')}, log=lambda *a: None)
    pas = {}
    for n in (ZERK, KART, KOVER, NAPOL, DYRY):
        papka = K.papka_tovara(kontekst.papka_progona, n)
        pas[n] = (papka, json.load(open(os.path.join(papka, 'pasport.json'), encoding='utf-8')))
    return kontekst, res, pas


def _shagi(p):
    return {s['imya']: s for s in p['shagi']}


@pytest.mark.parametrize('nomer,model,slovo', [(ZERK, 'mirror_plane', 'TG 4348'), (KART, 'wall_art', 'TG 4349')], ids=['zerkalo', 'kartina'])
def test_model_i_prichina_v_pasporte(progon, nomer, model, slovo):
    kontekst, _, pas = progon
    papka, p = pas[nomer]
    s = _shagi(p)
    assert p['itog']['status'] == 'gotovo', (p['itog'], {k: (v['status'], v.get('prichina')) for k, v in s.items()})
    assert [s[x]['status'] for x in ('put', 'gen', 'forma', 'cvet', 'upak')] == ['ne_primenyaetsya', 'proshla', 'ne_primenyaetsya', 'ne_primenyaetsya', 'ne_primenyaetsya']
    assert p['gen']['model'] == model and slovo in p['gen']['prichina'] and p['gen']['vetka'] == 'kod', p['gen']
    assert model in s['gen']['prichina'] and p['dollary_vsego'] == 0 and kontekst.potracheno == 0
    glb = os.path.join(papka, 'glb.glb')
    assert open(glb, 'rb').read(4) == b'glTF' and 0 < os.path.getsize(glb) <= 5_000_000
    assert os.path.getsize(os.path.join(papka, 'glb-tel.glb')) == os.path.getsize(glb)


def test_zerkalo_razmer_i_materialy(progon):
    import trimesh
    _, _, pas = progon
    sc = trimesh.load(os.path.join(pas[ZERK][0], 'glb.glb'))
    assert [round(float(x), 2) for x in sc.extents[:2]] == [0.5, 0.75]
    assert 'mirror_glass' in {g.visual.material.name for g in sc.geometry.values()}


def test_kartina_podramnik_i_foto(progon):
    import trimesh
    _, _, pas = progon
    sc = trimesh.load(os.path.join(pas[KART][0], 'glb.glb'))
    assert [round(float(x), 3) for x in sc.extents] == [0.6, 0.8, 0.027]
    mats = {g.visual.material.name: g.visual.material for g in sc.geometry.values()}
    assert set(mats) == {'podramnik', 'polotno'}
    tex = mats['polotno'].baseColorTexture
    assert tex.format == 'JPEG' and abs(tex.width / tex.height - 0.75) < 0.01, (tex.format, tex.size)
    r, g, b = tex.convert('RGB').getpixel((tex.width // 2, tex.height // 2))
    assert max(r, g, b) < 60, 'в центре полотна — тёмный круг товара, не белое поле фото'
    assert max(tex.convert('RGB').getpixel((2, 2))) < 70, 'срезано по раме товара, прозрачного поля вокруг нет'


def test_kover_ne_mesh(progon):
    _, _, pas = progon
    papka, p = pas[KOVER]
    assert 'gen' not in p or not p['gen']
    assert not [f for f in os.listdir(papka) if f.endswith('.glb')] and not os.path.exists(os.path.join(papka, KD.ZAPIS))


def test_kover_s_kadrom_sverhu_ploskost_kodom(tmp_path):
    """Есть кадр сверху и размер — ковёр получает файл модели (директор 12.12, TG 5625): плоскость по размеру, фон и тень кадра срезаны."""
    _libs()
    import trimesh
    from PIL import Image, ImageDraw
    from tools.scout.konveyer import vhod_mcp as V
    f75, vyr, k = str(tmp_path / 'foto75'), str(tmp_path / 'vyr'), KOVER.replace(':', '_', 1)
    os.makedirs(os.path.join(f75, k))
    im = Image.new('RGB', (1268, 840), (244, 243, 241))
    ImageDraw.Draw(im).rectangle([110, 90, 1150, 750], fill=(120, 110, 100))
    ImageDraw.Draw(im).rectangle([100, 100, 109, 760], fill=(215, 214, 212))             # тонкая тень слева в ковёр не входит
    im.save(os.path.join(f75, k, 'v0.png'))
    json.dump({'sh': 160, 'g': 230, 'istochnik': 'MCP'}, open(os.path.join(f75, k, 'kover.json'), 'w'))
    res = V.sobrat([KOVER], {'vyrezki': str(tmp_path / 'iz'), 'roli': {KOVER: 'ковёр'}}, {}, f75, str(tmp_path / 'iz'), vyr)
    assert res['ostalis'] == [KOVER] and res['itog']['pometki'] == {KOVER: KD.POMETKA_KOVER} and res['dop']['razmery'][KOVER]['g'] == 230, res
    kontekst = K.Kontekst(papka_progona=str(tmp_path / 'progon'), suho=True, potolok=0.0, dop=res['dop'])
    RUN.vypolnit_tovary([KOVER], kontekst, RUN.zagruzit_konfig(), podmena={'list': (_list, 'test')}, log=lambda *a: None)
    RUN.vypolnit_tovary([KOVER], kontekst, RUN.zagruzit_konfig(), podmena={'list': (_list, 'test')}, log=lambda *a: None)
    papka = K.papka_tovara(kontekst.papka_progona, KOVER)
    p = json.load(open(os.path.join(papka, 'pasport.json'), encoding='utf-8'))
    assert p['itog']['status'] == 'gotovo' and p['gen']['model'] == 'rug_plane' and p['dollary_vsego'] == 0, (p['itog'], p.get('gen'))
    sc = trimesh.load(os.path.join(papka, 'glb.glb'))
    assert [round(float(x), 2) for x in sc.extents] == [2.3, 0.0, 1.6], sc.extents          # длинная сторона фото — длинный размер, лежит на полу
    tex = list(sc.geometry.values())[0].visual.material.baseColorTexture
    assert abs(tex.width / tex.height - 1041 / 661) < 0.01, tex.size


def test_pled_i_polka_doska_ploskostyu_a_polka_korob_net(tmp_path):
    """Плед/покрывало и полка-доска — плоскость с фото (TG 5589): по типу; полка-короб остаётся обычной 3D-моделью."""
    _libs()
    import trimesh
    from PIL import Image, ImageDraw
    from tools.scout.konveyer import vhod_mcp as V
    assert KD.ploskij('плед') and KD.ploskij('покрывало') and not KD.ploskij('подушка')
    assert KD.ploskij('полка', {'sh': 80, 'g': 25, 'v': 3}) and not KD.ploskij('полка', {'sh': 25, 'g': 25, 'v': 136}) and not KD.ploskij('полка', {'sh': 80, 'g': 25})
    assert not KD.mozhet('плед') and not KD.mozhet('полка')
    pled, doska = '9:200001', '9:200002'
    f75, vyr = str(tmp_path / 'foto75'), str(tmp_path / 'vyr')
    for n in (pled, doska):
        os.makedirs(os.path.join(f75, n.replace(':', '_', 1)))
        im = Image.new('RGBA', (800, 600), (0, 0, 0, 0))                          # сложенный плед: не прямоугольник и не в пропорциях изделия
        ImageDraw.Draw(im).ellipse([150, 150, 650, 450], fill=(120, 90, 60, 255))
        im.save(os.path.join(f75, n.replace(':', '_', 1), 'v0.png'))
    sverhu = Image.new('RGBA', (900, 700), (0, 0, 0, 0))                          # седьмой кадр пледа — разложен сверху: берётся он
    ImageDraw.Draw(sverhu).rectangle([80, 100, 817, 620], fill=(40, 110, 60, 255))
    sverhu.save(os.path.join(f75, pled.replace(':', '_', 1), 'v7.png'))
    dop = {'vyrezki': str(tmp_path / 'iz'), 'roli': {pled: 'плед', doska: 'полка'},
           'kartochki': {pled: {'name': 'Плед Тест 120x170'}}, 'razmery': {doska: {'sh': 80, 'g': 25, 'v': 3}}}
    res = V.sobrat([pled, doska], dop, {}, f75, str(tmp_path / 'iz'), vyr)
    assert res['ostalis'] == [pled, doska] and res['itog']['pometki'] == {pled: 'плед — кодом', doska: 'полка-доска — кодом'}, res['itog']
    kontekst = K.Kontekst(papka_progona=str(tmp_path / 'progon'), suho=True, potolok=0.0, dop=res['dop'])
    RUN.vypolnit_tovary([pled, doska], kontekst, RUN.zagruzit_konfig(), podmena={'list': (_list, 'test')}, log=lambda *a: None)
    RUN.vypolnit_tovary([pled, doska], kontekst, RUN.zagruzit_konfig(), podmena={'list': (_list, 'test')}, log=lambda *a: None)
    for n, gabarit, ozhidaem in ((pled, [1.7, 0.0, 1.2], (40, 110, 60)), (doska, [0.8, 0.0, 0.25], (120, 90, 60))):
        papka = K.papka_tovara(kontekst.papka_progona, n)
        with open(os.path.join(papka, 'pasport.json'), encoding='utf-8') as f:
            p = json.load(f)
        assert p['itog']['status'] == 'gotovo' and p['dollary_vsego'] == 0, (p['itog'], p.get('gen'))
        sc = trimesh.load(os.path.join(papka, 'glb.glb'))
        assert [round(float(x), 2) for x in sc.extents] == gabarit, sc.extents
        cvet = list(sc.geometry.values())[0].visual.material.baseColorTexture.convert('RGB').getpixel((5, 5))
        assert all(abs(a - b) < 12 for a, b in zip(cvet, ozhidaem)), cvet          # вид сверху, а без него — цвет изделия, не белый фон


def test_napolnoe_zerkalo_kodom_ne_delaetsya(progon):
    _, _, pas = progon
    papka, p = pas[NAPOL]
    assert not os.path.exists(os.path.join(papka, KD.ZAPIS)) and not [f for f in os.listdir(papka) if f.endswith('.glb')]
    assert p['itog']['status'] != 'gotovo'


def test_otkaz_koda_bez_modeli_i_bez_platnoj_peredelki(progon):
    """Рама без отверстия: зеркало «не годно» с причиной кода, нейросеть за ним не зовут."""
    kontekst, _, pas = progon
    papka, p = pas[DYRY]
    s = _shagi(p)
    assert s['gen']['status'] == 'ne_proshla' and 'отверстие' in s['gen']['prichina'] and p['itog']['status'] == 'ne_gotovo', (s['gen'], p['itog'])
    assert not os.path.exists(os.path.join(papka, 'glb.glb')) and p['dollary_vsego'] == 0 and kontekst.potracheno == 0
    assert not p.get('popytki'), p.get('popytki')


def test_tonkaya_rama_pri_neprozrachnom_stekle(tmp_path):
    """Рама уже полосы замера: код брал стекло и называл раму белой. Мерим по краю — и только если так сходится с карточкой."""
    _libs()
    import cv2
    import numpy as np
    from PIL import Image

    mp = importlib.import_module('mirror_plane') if 'mirror_plane' in sys.modules else None
    if mp is None:
        sys.path.insert(0, os.path.join(REPO, 'tools', 'scout'))
        mp = importlib.import_module('mirror_plane')
    im = np.zeros((520, 520, 4), np.uint8)
    cv2.circle(im, (260, 260), 256, (104, 106, 92, 255), -1)
    cv2.circle(im, (260, 260), 252, (246, 248, 246, 255), -1)
    f = str(tmp_path / 'tonkaya.png')
    Image.fromarray(im).save(f)
    r = mp.analyse(f, 80, 80, 2.5, 'оливковый')
    assert not r['color_conflict'] and max(abs(a - b) for a, b in zip(r['frame_rgb'], (104, 106, 92))) < 12 and r['frame_cm'] < 3, r['frame_rgb']
    assert any('по самому краю' in n for n in r['notes'])
    cv2.circle(im, (260, 260), 256, (215, 215, 212, 255), -1)                  # − контроль: по самому краю тоже светлое
    cv2.circle(im, (260, 260), 252, (246, 248, 246, 255), -1)
    Image.fromarray(im).save(f)
    assert mp.analyse(f, 80, 80, 2.5, 'черный')['color_conflict'], 'край не сходится с карточкой — отказ остаётся'


def test_figurnaya_rama_steklo_po_konturu_ramy_a_ne_po_blikam(tmp_path, monkeypatch):
    """Фигурная рама (талия узкая, концы широкие) с бликом, «съевшим» край: стекло = контур рамы внутрь на плавную ширину, рваного выступа в модели нет (T-20261212-11)."""
    cv2, np = pytest.importorskip('cv2'), pytest.importorskip('numpy')
    pytest.importorskip('scipy'), pytest.importorskip('shapely')
    from PIL import Image
    from shapely.geometry import Point, Polygon
    from tools.scout import mirror_plane as mp
    y = np.linspace(5, 1695, 240)
    x = 395 - 90 * np.sin(np.pi * (y - 5) / 1690)                              # внешняя полуширина: талия посередине
    w = 40 + 110 * ((y - 850) / 850) ** 2                                      # ширина рамы: узкая в талии, широкая у концов
    yi = np.clip(y, 150, 1550)
    xi = np.interp(yi, y, x - w)
    kontur = lambda hx, hy: np.concatenate([np.stack([400 - hx, hy], 1), np.stack([400 + hx, hy], 1)[::-1]]).astype(np.int32)  # noqa: E731
    im = np.zeros((1700, 800, 4), np.uint8)
    cv2.fillPoly(im, [kontur(x, y)], (80, 45, 30, 255))
    cv2.fillPoly(im, [kontur(xi, yi)], (235, 240, 240, 255))
    r0 = int(400 + np.interp(850, y, x - w))                                  # правый край стекла в талии
    cv2.fillPoly(im, [np.array([[r0 - 9, 780], [r0 + 34, 815], [r0 - 5, 850], [r0 + 36, 885], [r0 - 9, 920]], np.int32)], (205, 180, 150, 255))
    f = str(tmp_path / 'f.png')
    Image.fromarray(im).save(f)

    def vystup(r):
        """Насколько стекло модели в талии справа заходит за настоящее отверстие, см."""
        from shapely.geometry import box
        talia = max(Polygon(r['glass']).intersection(box(0, -h, 60, h)).bounds[2] for h in (2, 6, 10))
        nastoyashchij = float(np.interp(850, y, x - w)) * 80 / 790               # полуширина отверстия в талии, см (80 см = 790 px в концах)
        return float(talia - nastoyashchij)
    r = mp.analyse(f, 80, 170, 4.5, 'коричневый')
    assert r['outer_kind'] == 'свободный' and r['glass_kind'] == 'отступ по месту', (r['outer_kind'], r['glass_kind'])
    monkeypatch.setattr(mp, 'inset_glass', lambda *a, **k: None)              # − контроль: без правила блик остаётся в контуре стекла
    staroe = mp.analyse(f, 80, 170, 4.5, 'коричневый')
    assert vystup(r) < 1.3 and vystup(staroe) - vystup(r) > 1.5, (vystup(staroe), vystup(r))
    kraj = Polygon(r['outer']).exterior
    obhod = Polygon(r['glass']).exterior
    d = [kraj.distance(obhod.interpolate(i / 400, normalized=True)) for i in range(400)]
    assert min(d) > 0.6 * 40 * 80 / 790 and max(d) > 2 * min(d), (min(d), max(d))     # талия не вмята бликом и осталась уже концов


def test_ovalnoe_steklo_v_volne_ne_perekraivaetsya(tmp_path):
    """− контроль: стекло образцовой формы (овал) внутри волнистой рамы остаётся овалом, а не повторяет волну."""
    cv2, np = pytest.importorskip('cv2'), pytest.importorskip('numpy')
    pytest.importorskip('scipy'), pytest.importorskip('shapely')
    from PIL import Image
    from tools.scout import mirror_plane as mp
    a = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    k = 1 + 0.12 * np.sin(6 * a)
    volna = np.stack([450 + 390 * k * np.cos(a), 450 + 390 * k * np.sin(a)], 1).astype(np.int32)
    im = np.zeros((900, 900, 4), np.uint8)
    cv2.fillPoly(im, [volna], (80, 45, 30, 255))
    cv2.ellipse(im, (450, 450), (250, 190), 0, 0, 360, (235, 240, 240, 255), -1)
    f = str(tmp_path / 'f.png')
    Image.fromarray(im).save(f)
    r = mp.analyse(f, 90, 90, 3.0, 'коричневый')
    assert r['glass_kind'] == 'эллипс', r['glass_kind']


def test_spiski_ploskih_roley_iz_odnogo_json():
    from tools.scout.konveyer import kodom, shag_forma
    assert kodom.PLOSKIE == ('ковёр', 'ковер', 'плед', 'покрывало')
    assert shag_forma.DEFAULTS['ploskie_roli'] == ('ковёр', 'картина', 'зеркало')
