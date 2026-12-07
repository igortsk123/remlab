"""T-20261207-18: выпрямление листа ДО чтения (`etazhi/vypryamlenie_do.py`) — поворот и перспектива выпрямляются, ровный лист побайтно тот же, изогнутый — отказ, сторожа ±."""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

cv2 = pytest.importorskip('cv2')
pytest.importorskip('scipy')

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tools' / 'floorplan'), str(ROOT / 'tools' / 'floorplan' / 'etazhi')]
import apartment_cut  # noqa: E402
import vypryamlenie_do as VD  # noqa: E402

W, H = 1000, 800


def rules(**kw):
    return dict(VD.load_rules(), **kw)


def plan_list() -> np.ndarray:
    """ровный чертёж: наружные стены двойной линией и перегородки."""
    img = np.full((H, W, 3), 255, np.uint8)
    for x0, y0, x1, y1 in ((120, 100, 880, 700), (134, 114, 866, 686)):
        cv2.rectangle(img, (x0, y0), (x1, y1), (0, 0, 0), 3, cv2.LINE_AA)
    for a, b in (((400, 114), (400, 450)), ((412, 114), (412, 450)), ((134, 450), (640, 450)), ((134, 462), (640, 462)), ((640, 300), (640, 686)),
                 ((652, 300), (652, 686)), ((412, 300), (866, 300)), ((412, 312), (866, 312))):
        cv2.line(img, a, b, (0, 0, 0), 3, cv2.LINE_AA)
    return img


def povernut(img, grad):
    M = cv2.getRotationMatrix2D((W / 2, H / 2), grad, 1.0)
    return cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))


def perspektiva(img, dx):
    """вид снизу: верх листа уже низа на 2·dx."""
    A = np.float32([[0, 0], [W, 0], [W, H], [0, H]])
    B = np.float32([[dx, 0], [W - dx, 0], [W, H], [0, H]])
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(A, B), (W, H), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))


def izognut(img, amp):
    """изогнутая страница: прямые стали дугами в обе стороны."""
    x, y = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    mx = (x + amp * np.sin(np.pi * y / H)).astype(np.float32)
    my = (y + amp * np.sin(np.pi * x / W)).astype(np.float32)
    return cv2.remap(img, mx, my, cv2.INTER_CUBIC, borderValue=(255, 255, 255))


def mera(img):
    R = rules()
    return VD.zamer(VD.otrezki(img, R), R)


def zapisat(tmp_path, img):
    ok, buf = cv2.imencode('.png', img)
    assert ok
    (tmp_path / 'sheet.png').write_bytes(buf.tobytes())
    return buf.tobytes()


@pytest.fixture(autouse=True)
def bez_env(monkeypatch):
    monkeypatch.delenv(VD.ENV, raising=False)


def test_v_repozitorii_vyklyucheno():
    assert VD.load_rules()['vkl_vypryamlenie_do'] is False and not VD.vklyucheno()


def test_vyklyucheno_nichego_ne_trogaet(tmp_path):
    bylo = zapisat(tmp_path, povernut(plan_list(), 3.0))
    assert VD.shag(tmp_path, rules()) is None
    assert (tmp_path / 'sheet.png').read_bytes() == bylo and sorted(p.name for p in tmp_path.iterdir()) == ['sheet.png']
    assert not VD.vypryamlen(tmp_path)


@pytest.mark.parametrize('grad', [3.0, -3.0])
def test_povorot_3_grad_vypryamlyaetsya(tmp_path, grad):
    kosoj = povernut(plan_list(), grad)
    assert mera(kosoj)['med'] > 2.5
    bylo = zapisat(tmp_path, kosoj)
    p = VD.shag(tmp_path, rules(vkl_vypryamlenie_do=True))
    assert p['primeneno'], p
    novyj = cv2.imread(str(tmp_path / 'sheet.png'))
    m = mera(novyj)
    assert m['med'] <= 0.2 and m['neperp'] <= 0.2, m
    assert abs(abs(p['povorot_grad']) - 3.0) < 0.2
    assert novyj.shape[1] > W and novyj.shape[0] > H, 'холст целиком: после поворота лист больше исходного'
    assert [novyj.shape[1], novyj.shape[0]] == p['vyhod'] and p['vhod'] == [W, H]
    assert (tmp_path / VD.ISHODNYJ).read_bytes() == bylo
    assert json.loads((tmp_path / VD.PASPORT).read_text(encoding='utf-8'))['H'] == p['H']
    assert VD.vypryamlen(tmp_path)


def test_ugly_lista_vnutri_holsta_i_matrica_obratima():
    img, p = VD.pryamit(povernut(plan_list(), 3.0), rules())
    ugly = VD.perenos(p['H'], np.array([[0, 0], [W, 0], [W, H], [0, H]], float))
    assert ugly.min() >= -0.5 and (ugly.max(0) <= np.array(p['vyhod']) + 0.5).all()
    source = {'imageW': W, 'imageH': H}
    VD.v_source(source, p)
    assert (source['imageW'], source['imageH']) == tuple(p['vyhod']) and source['inputOps'] == ['vypryamlenie_do']
    q = VD.perenos(p['H'], np.array([[120.0, 100.0]]))[0]
    assert apartment_cut.source_point(source['inputTransform'], *q) == pytest.approx((120.0, 100.0), abs=0.01)


def test_perspektiva_vypryamlyaetsya():
    """симметричный сход: общая медиана 0° (горизонтали ровные), косыми его выдаёт только медиана семейства."""
    foto = perspektiva(plan_list(), 28)
    do = mera(foto)
    assert do['med'] <= 0.5 < do['med_sem'], do
    img, p = VD.pryamit(foto, rules())
    assert p['primeneno'], p
    m = mera(img)
    assert m['med_sem'] <= 0.2 and m['neperp'] <= 0.3, m


def test_rovnyj_skan_pobajtno_tot_zhe(tmp_path):
    bylo = zapisat(tmp_path, plan_list())
    p = VD.shag(tmp_path, rules(vkl_vypryamlenie_do=True))
    assert not p['primeneno'] and p['kod'] == 'rovnyj', p
    assert (tmp_path / 'sheet.png').read_bytes() == bylo and not (tmp_path / VD.ISHODNYJ).exists()
    source = {'imageW': W, 'imageH': H}
    VD.v_source(source, p)
    assert source == {'imageW': W, 'imageH': H} and not VD.vypryamlen(tmp_path)


def test_izognutoe_foto_otkaz(tmp_path):
    krivoe = izognut(plan_list(), 22.0)
    bylo = zapisat(tmp_path, krivoe)
    p = VD.shag(tmp_path, rules(vkl_vypryamlenie_do=True))
    assert not p['primeneno'] and p['kod'] in ('ostalsya_kosym', 'krivee'), p
    assert (tmp_path / 'sheet.png').read_bytes() == bylo


@pytest.mark.parametrize('kod,porcha', [('povorot', {'vd_povorot_max_grad': 2.0}), ('ugol', {'vd_ugol_max_dolya': 0.01}), ('malo_linij', {'vd_min_otrezkov_semejstva': 500})])
def test_storozh_otkazyvaet_a_bez_nego_primeneno(kod, porcha):
    kosoj = povernut(plan_list(), 3.0)
    img, p = VD.pryamit(kosoj, rules(**porcha))
    assert img is None and p['kod'] == kod, p
    img, p = VD.pryamit(kosoj, rules())                      # контроль: тот же лист с боевыми порогами
    assert img is not None and p['primeneno']


def test_bolshoj_povorot_ne_trogaem():
    img, p = VD.pryamit(povernut(plan_list(), 7.0), rules())  # 7° уводит угол листа дальше 5 % диагонали
    assert img is None and p['kod'] in ('ugol', 'povorot'), p


def test_storozh_krivee(monkeypatch):
    """подбор вернул неверную матрицу (поворот не в ту сторону) — сторож «линии не кривее» оставляет исходный лист."""
    kosoj = povernut(plan_list(), 1.5)
    ploho = np.array([0.0, 0.0, 0.0, 0.0])
    ploho[:2] = math.radians(2.0)

    def podmena(S, gor, ver, w, h, R):
        nast = np.radians(VD.otkloneniya(S, gor, ver))
        znak = np.sign(np.median(nast[:int(gor.sum())]))
        x = np.array([-znak * math.radians(1.5), -znak * math.radians(1.5), 0.0, 0.0])
        return x, VD._matrica(x, w, h)
    monkeypatch.setattr(VD, 'podobrat', podmena)
    img, p = VD.pryamit(kosoj, rules())
    assert img is None and p['kod'] == 'krivee', p


def test_env_vklyuchaet_i_vyklyuchaet(monkeypatch, tmp_path):
    zapisat(tmp_path, povernut(plan_list(), 3.0))
    monkeypatch.setenv(VD.ENV, '0')
    assert VD.shag(tmp_path, rules(vkl_vypryamlenie_do=True)) is None
    monkeypatch.setenv(VD.ENV, '1')
    assert VD.shag(tmp_path, rules())['primeneno']
    monkeypatch.setenv(VD.ENV, '0')                            # паспорт прошлого прогона той же папки снимается
    assert VD.shag(tmp_path, rules()) is None and not VD.vypryamlen(tmp_path)


def test_sboj_ostavlyaet_list(tmp_path, monkeypatch):
    bylo = zapisat(tmp_path, povernut(plan_list(), 3.0))

    def lomat(*a, **k):
        raise RuntimeError('нарочно')
    monkeypatch.setattr(VD, 'pryamit', lomat)
    p = VD.shag(tmp_path, rules(vkl_vypryamlenie_do=True))
    assert p['kod'] == 'sboj' and (tmp_path / 'sheet.png').read_bytes() == bylo


# ───────────── встройка: после подготовки листа и в поиске формы после чтения ─────────────

def _list_pod_uglom():
    """лист поиска формы (как test_poisk_formy.test_naklon_kamery_gomografiya), снятый под углом."""
    import test_poisk_formy as TP
    src = np.float32([[0, 0], [639, 0], [639, 559], [0, 559]])
    dst = np.float32([[18, 22], [621, 10], [590, 548], [40, 530]])
    gp = cv2.warpPerspective(TP._sheet(), cv2.getPerspectiveTransform(src, dst), (TP.SHAPE[1], TP.SHAPE[0]), borderValue=255)
    return TP, gp


def test_poisk_formy_bez_kandidata_gomografiya():
    import vypryamlenie as V
    TP, gp = _list_pod_uglom()
    fit2 = V.poisk_formy(TP._plan(), gp, TP.FIT, TP.RV)
    assert fit2 is not None and max(abs(v) for v in fit2['gomografiya'][2][:2]) > 1e-6, 'контроль: без ключа берётся перспектива'
    bez = V.poisk_formy(TP._plan(), gp, TP.FIT, dict(TP.RV, poisk_gomografiya=False))
    assert bez is None or bez['gomografiya'][2][:2] == pytest.approx([0.0, 0.0], abs=1e-8), bez['gomografiya']      # подобие: схода нет (3e-11 — счётный шум)


@pytest.mark.parametrize('primeneno', [True, False])
def test_zadanie_otklyuchaet_gomografiyu_tolko_dlya_vypryamlennogo(tmp_path, monkeypatch, primeneno):
    from types import SimpleNamespace

    import try_etazhi as TE
    import vypryamlenie as V
    (tmp_path / VD.PASPORT).write_text(json.dumps({'primeneno': primeneno}), encoding='utf-8')
    vidno = {}

    def podmena(plan, g, fit, Rv, rabota=None):
        vidno['gom'] = Rv.get('poisk_gomografiya')
    monkeypatch.setattr(V, 'poisk_dlya_shaga1', podmena)
    TE._poisk_formy(SimpleNamespace(wd=tmp_path), {}, None, {}, tmp_path / 'r', None, False)
    assert vidno == {'gom': False if primeneno else None}


def test_shag_zadaniya_menyaet_list_i_source(tmp_path, monkeypatch):
    import try_etazhi as TE
    bylo = zapisat(tmp_path, povernut(plan_list(), 3.0))
    source = {'mime': 'image/png', 'imageW': W, 'imageH': H}
    assert TE.vypryamit_do_chteniya(tmp_path, source) is None          # выключатель репозитория ВЫКЛ
    assert source == {'mime': 'image/png', 'imageW': W, 'imageH': H} and (tmp_path / 'sheet.png').read_bytes() == bylo
    monkeypatch.setenv(VD.ENV, '1')
    p = TE.vypryamit_do_chteniya(tmp_path, source)
    assert p['primeneno'] and [source['imageW'], source['imageH']] == p['vyhod'] and source['inputTransform'][0]['by'] == 'vypryamlenie_do'


def test_kruzhki_ekrana_vozvrashchayutsya_na_ishodnyj_list(tmp_path, monkeypatch):
    zapisat(tmp_path, povernut(plan_list(), 3.0))
    stroka = {'n': 0, 'pt': [250.0, 300.0], 'kr': [600.0, 700.0]}
    doc = {'rows': [stroka, {'n': 1}], 'kvartiry': [{'apt': 1, 'doc': {'rows': [stroka]}}]}   # строка — общий объект: двойного перевода быть не должно
    assert VD.na_ishodnyj(tmp_path, doc) is doc                          # лист не выпрямляли — ничего не меняется
    monkeypatch.setenv(VD.ENV, '1')
    p = VD.shag(tmp_path)
    out = VD.na_ishodnyj(tmp_path, doc)
    (wi, hi), (wo, ho), Hm = p['vhod'], p['vyhod'], np.array(p['H'])
    for k in ('pt', 'kr'):
        x, y = out['rows'][0][k]
        v = Hm @ np.array([x / 1000 * wi, y / 1000 * hi, 1.0])           # с исходного обратно на выпрямленный — туда же, где было
        assert [v[0] / v[2] / wo * 1000, v[1] / v[2] / ho * 1000] == pytest.approx(stroka[k], abs=0.3)
        assert out['kvartiry'][0]['doc']['rows'][0][k] == out['rows'][0][k]
    assert out['rows'][0]['pt'] != stroka['pt'] and out['rows'][1] == {'n': 1} and stroka['pt'] == [250.0, 300.0]
