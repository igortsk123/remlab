"""Модель кодом при отказе (`zapas.py`) и ворота «первая модель» (`vorota.py`). Шаги подменные: без сети, Salad и денег."""
import json
import os

import pytest

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import run as R
from tools.scout.konveyer import vorota as VR
from tools.scout.konveyer import zapas as ZP

NOMERA = ['112923:1111111111111111111', '112923:2222222222222222222', '112923:3333333333333333333']
IMENA = ['put', 'gen', 'list']
DOP = {'razmery': {n: {'sh': 80, 'v': 90, 'g': 40} for n in NOMERA}, 'zamok_tovarov': False}


def _zap(put, tekst):
    os.makedirs(os.path.dirname(put), exist_ok=True)
    with open(put, 'w', encoding='utf-8') as f:
        f.write(tekst)
    return put


def _cfg_i_podmena(vyzovy, put_ok=True, gen_ok=True, put_status='ne_proshla'):
    def put(t, k):
        if not put_ok:
            return K.ne_provereno('нет вырезки') if put_status == 'ne_provereno' else K.Rezultat('ne_proshla', prichina='нет фото товара')
        return K.Rezultat('proshla', vyhod={'rgba': _zap(t.novyj_put('rgba'), 'foto')})

    def gen(t, k):
        vyzovy.append(t.nomer)
        if not gen_ok:
            return K.ne_provereno('машина не поднялась')
        return K.Rezultat('proshla', vyhod={'glb_syroy': _zap(t.novyj_put('glb_syroy'), 'syroy')})

    def lst(t, k):
        return K.Rezultat('proshla', vyhod={'list': _zap(t.novyj_put('list'), 'list')})

    vhody = {'put': [], 'gen': ['rgba'], 'list': ['glb_syroy']}
    cfg = {'poryadok': IMENA, 'obyazatelnye': IMENA, 'ostanovka_posle_otkaza': True,
           'shagi': {i: {'modul': 'x.' + i, 'vhod': vhody[i], 'popytka': [], 'mashina': False, 'versiya': '1'} for i in IMENA}}
    return cfg, {i: (f, '1') for i, f in zip(IMENA, (put, gen, lst))}


def _korobka(monkeypatch):
    """Коробку не строим по-настоящему там, где проверяется только решение (numpy/trimesh в окружении теста могут не стоять)."""
    monkeypatch.setattr(ZP, 'korobka_glb', lambda foto, dst, sh, v, g: _zap(dst, f'korobka {sh} {v} {g}'))


def _odin(tmp_path, suho=False, dop=DOP, potolok=14.0, **kw):
    cfg, podmena = _cfg_i_podmena(kw.pop('vyzovy', []), **kw)
    kontekst = K.Kontekst(papka_progona=str(tmp_path), versiya_koda='test', suho=suho, potolok=potolok, dop=dict(dop))
    R.vypolnit_tovar(NOMERA[0], kontekst, cfg, podmena, log=lambda *a: None)
    papka = tmp_path / NOMERA[0].replace(':', '_')
    return papka, json.loads((papka / 'pasport.json').read_text(encoding='utf-8'))


def test_otkaz_put_daet_korobku_s_pometkoj(tmp_path, monkeypatch):
    _korobka(monkeypatch)
    papka, p = _odin(tmp_path, put_ok=False)
    assert p['zapas']['pochemu'] == 'не дошёл: put — нет фото товара' and (papka / 'kodom' / 'zapas.glb').is_file()
    assert p['itog']['status'] != 'gotovo'


def test_put_ne_provereno_daet_korobku_srazu(tmp_path, monkeypatch):
    """Приёмка 316: put отвечает ne_provereno на частое — нет вырезки, метки, роли. Ждать второго прогона незачем: ответ будет тот же."""
    _korobka(monkeypatch)
    papka, p = _odin(tmp_path, put_ok=False, put_status='ne_provereno')
    assert p['zapas']['pochemu'] == 'не дошёл: put — нет вырезки' and (papka / 'kodom' / 'zapas.glb').is_file()


def test_dekor_bez_mer_poluchaet_korobku_po_foto(tmp_path, monkeypatch):
    _korobka(monkeypatch)
    dop = {'razmery': {NOMERA[0]: {'v': 30}}, 'roli': {NOMERA[0]: 'ваза'}, 'zamok_tovarov': False}
    _, p = _odin(tmp_path, put_ok=False, dop=dop)
    assert p['zapas']['pochemu'].endswith('(без размеров)') and p['zapas']['razmery_sm'] == [30.0, 30.0, 15.0]


def test_gen_korobka_tolko_posle_dvuh_sboev_i_snimaetsya_s_nastoyashchej(tmp_path, monkeypatch):
    _korobka(monkeypatch)
    _, p = _odin(tmp_path, gen_ok=False)
    assert 'zapas' not in p and p['sboi'] == {'gen': 1}
    _, p = _odin(tmp_path, gen_ok=False)
    assert p['zapas']['pochemu'].startswith('не дошёл: gen — машина не поднялась')
    _, p = _odin(tmp_path)
    assert 'zapas' not in p and not p['sboi'] and [z['status'] for z in p['shagi']] == ['proshla'] * 3


@pytest.mark.parametrize('kw', [{'suho': True, 'put_ok': False}, {'put_ok': False, 'dop': {'razmery': {NOMERA[0]: {'sh': 80, 'v': 0, 'g': 40}}, 'roli': {NOMERA[0]: 'тумба'}}}])
def test_bez_korobki_vholostuyu_i_bez_treh_mer(tmp_path, monkeypatch, kw):
    _korobka(monkeypatch)
    papka, p = _odin(tmp_path, **kw)
    assert 'zapas' not in p and not (papka / 'kodom').exists()


def test_korobka_nastoyashchaya(tmp_path):
    for m in ('numpy', 'PIL', 'trimesh'):
        pytest.importorskip(m)
    import trimesh
    from PIL import Image
    foto = str(tmp_path / 'foto.png')
    Image.new('RGBA', (100, 200), (120, 60, 30, 255)).save(foto)
    ZP.korobka_glb(foto, str(tmp_path / 'k.glb'), 80, 90, 40)
    sc = trimesh.load(str(tmp_path / 'k.glb'))
    assert [round(float(x), 2) for x in sc.extents] == [0.8, 0.9, 0.4] and set(sc.geometry) == {'korobka', 'foto'}


def _spisok(tmp_path, vyzovy, gen_ok=True, otvet=None):
    cfg, podmena = _cfg_i_podmena(vyzovy, gen_ok=gen_ok)
    if otvet:
        (tmp_path / VR.OTVET).write_text(otvet, encoding='utf-8')
    kontekst = K.Kontekst(papka_progona=str(tmp_path), versiya_koda='test', potolok=14.0, dop={**DOP, 'vorota': True})
    return R.vypolnit(NOMERA, kontekst, cfg, podmena, log=lambda *a: None)


def test_vorota_zhdut_otvet_i_propuskayut_godnuyu(tmp_path, monkeypatch):
    vyzovy = []

    def spat(_s):
        assert vyzovy == NOMERA[:1], 'до ответа идёт только первый товар'
        assert json.loads((tmp_path / VR.ZAPROS).read_text(encoding='utf-8'))['nomer'] == NOMERA[0]
        (tmp_path / VR.OTVET).write_text('годна\n', encoding='utf-8')

    projti = VR.projti
    monkeypatch.setattr(VR, 'projti', lambda *a, **k: projti(*a, spat=spat, **k))
    _spisok(tmp_path, vyzovy)
    assert vyzovy == NOMERA


def test_vorota_brak_i_tishina_ne_puskayut_ostalnyh(tmp_path, monkeypatch):
    vyzovy, chas = [], [0.0]
    projti = VR.projti
    monkeypatch.setattr(VR, 'projti', lambda *a, **k: projti(*a, spat=lambda s: chas.__setitem__(0, chas[0] + 600), chasy=lambda: chas[0], **k))
    with pytest.raises(VR.VorotaStop, match='без ответа'):
        _spisok(tmp_path, vyzovy)
    with pytest.raises(VR.VorotaStop, match='без ответа'):                       # прежний «брак» отложен в сторону, ждём новый ответ; первый товар из кэша
        _spisok(tmp_path, vyzovy, otvet='брак: дыра\n')
    assert vyzovy == NOMERA[:1] and (tmp_path / (VR.OTVET + '.bylo-1')).is_file()


def test_vorota_stop_po_braku(tmp_path, monkeypatch):
    vyzovy = []
    projti = VR.projti
    monkeypatch.setattr(VR, 'projti', lambda *a, **k: projti(*a, spat=lambda s: (tmp_path / VR.OTVET).write_text('брак: дыра', encoding='utf-8'), **k))
    with pytest.raises(VR.VorotaStop, match='дыра'):
        _spisok(tmp_path, vyzovy)
    assert vyzovy == NOMERA[:1]


@pytest.mark.parametrize('otvet,zhdem', [
    ('годна', 'da'), ('Го!', 'da'), ('ок', 'da'), ('OK', 'da'), ('да, годна', 'da'), ('принято.', 'da'), ('+', 'da'), ('+1', 'da'),
    ('годна, замечаний нет', 'da'), ('да, нет замечаний', 'da'),
    ('ок, но брак в цвете', ''), ('да стоп', ''), ('годна? забраковано', ''), ('ок, брака нет', ''),
    ('нет, брак ножек', 'net'), ('брак: дыра', 'net'), ('нет', 'net'), ('Стоп!', 'net'), ('забраковано', 'net'),
    ('', ''), ('посмотрю позже', ''), ('не годна', ''), ('не принято', ''), ('тут брак', ''), ('гора', ''), ('окно кривое', ''),
])
def test_vorota_reshenie_po_otvetu(otvet, zhdem):
    assert VR.reshenie(otvet) == zhdem
    assert VR.godna(otvet) is (zhdem == 'da')


def test_vorota_neponyatnyj_otvet_zhdet_dalshe(tmp_path, monkeypatch):
    vyzovy, stroki, shag = [], [], [0]
    otvety = ['посмотрю', 'посмотрю', 'ок']

    def spat(_s):
        assert vyzovy == NOMERA[:1], 'непонятный ответ остальных не пускает'
        (tmp_path / VR.OTVET).write_text(otvety[shag[0]], encoding='utf-8')
        shag[0] += 1

    projti = VR.projti
    monkeypatch.setattr(VR, 'projti', lambda nom, papka, odin, _log: projti(nom, papka, odin, stroki.append, spat=spat))
    _spisok(tmp_path, vyzovy)
    assert vyzovy == NOMERA
    assert len([s for s in stroki if 'не понял ответ' in s]) == 1


def test_vorota_neponyatnyj_do_konca_sroka_stop(tmp_path, monkeypatch):
    vyzovy, chas = [], [0.0]

    def spat(_s):
        (tmp_path / VR.OTVET).write_text('посмотрю', encoding='utf-8')
        chas[0] += 600

    projti = VR.projti
    monkeypatch.setattr(VR, 'projti', lambda *a, **k: projti(*a, spat=spat, chasy=lambda: chas[0], **k))
    with pytest.raises(VR.VorotaStop, match='не понял: «посмотрю»'):
        _spisok(tmp_path, vyzovy)
    assert vyzovy == NOMERA[:1]


def test_vorota_tri_neudachi_podryad(tmp_path):
    assert VR.NEUDACH_PODRYAD == 3
    with pytest.raises(VR.VorotaStop, match='без модели'):
        VR.projti(['a', 'b', 'c', 'd'], str(tmp_path), lambda n: (None, False, True), log=lambda *a: None)


def test_stranica_pokazyvaet_korobku_s_pometkoj_i_pryachet_pri_nastoyashchej(tmp_path, monkeypatch):
    SK = pytest.importorskip('tools.scout.konveyer.stranica_konvejerov')
    _korobka(monkeypatch)
    papka, _ = _odin(tmp_path, put_ok=False)
    tovary = {}
    SK.iz_pasportov(tovary, [str(tmp_path)], {}, SK.Otpechatki({}))
    [v] = SK.pokazat(tovary[NOMERA[0]])
    assert v['zapas'] and v['vid'] == '?' and v['pochemu'].startswith('Не дошёл: put') and SK.vid_tovara([v]) == 'proverka'
    s = SK.schet_spiska(NOMERA[:2], tovary)
    assert (s['modelej'], s['proverka'], s['kodom'], s['ne_doshel']) == (0, 0, 0, 2) and NOMERA[0] in s['nedostayet']   # коробка — не модель
    _zap(str(papka / 'glb_syroy.glb'), 'm' * 6000)
    SK.iz_pasportov(tovary, [str(tmp_path)], {}, SK.Otpechatki({}))
    [v] = SK.pokazat(tovary[NOMERA[0]])
    assert not v.get('zapas') and v['src'] == str(papka / 'glb_syroy.glb')
    assert SK.schet_spiska(NOMERA[:1], tovary)['kodom'] == 0


def test_nastoyashchaya_forma_glavnee_korobki():
    """Коробка карточки не заслоняет настоящую модель, даже если та дошла только до формы."""
    from tools.scout.konveyer import stranica_konvejerov as SK
    forma = {'kogda': '1', 'sha': 'a', 'etap': 'форма', 'odobrena': False}
    korobka = {'kogda': '2', 'sha': 'b', 'etap': '', 'odobrena': False, 'zapas': True}
    assert SK.pokazat({'versii': {'a': forma, 'b': korobka}}) == [forma]
    assert SK.pokazat({'versii': {'b': korobka}}) == [korobka]


def test_kover_bez_kadra_ili_razmera_poluchaet_ploskuyu_plitu(tmp_path):
    from tools.scout.konveyer import zapas as Z

    class Pas:
        def __init__(self, status):
            self.d, self._z = {}, {'status': status, 'prichina': 'x'}

        def zapis(self, imya):
            return self._z if imya == 'put' else None

        def zapisat(self):
            pass

    n, razm = '1:2', {'sh': 160, 'g': 230}
    sluchai = (('ковёр', 'ne_primenyaetsya', razm, False, 'не дошёл: нет кадра', [160.0, 1.0, 230.0], False),
               ('ковёр', 'ne_proshla', {}, True, 'не дошёл: нет размера', [100.0, 1.0, 100.0], True),
               ('ковер', 'ne_primenyaetsya', {'g': 90}, False, 'не дошёл: нет кадра и размера', [90.0, 1.0, 90.0], True),
               ('ковёр', 'ne_primenyaetsya', razm, True, None, None, False),                  # есть и кадр, и размер — плоскость строит код
               ('картина', 'ne_primenyaetsya', razm, False, None, None, False))
    for i, (rol, status, rz, kadr, pochemu, tri, neizvesten) in enumerate(sluchai):
        vyr, papka = tmp_path / f'v{i}', tmp_path / f't{i}'
        vyr.mkdir()
        papka.mkdir()
        if kadr:
            (vyr / '1_2.kover.png').write_bytes(b'x')
        pas = Pas(status)
        Z.zakryt(K.Tovar(n, str(papka), {}), pas, {'vyrezki': str(vyr), 'roli': {n: rol}, 'razmery': {n: rz}}, 1.0, log=lambda *a: None)
        z = pas.d.get('zapas')
        if pochemu is None:
            assert z is None, (i, z)
            continue
        assert z['pochemu'] == pochemu and z['razmery_sm'] == tri and bool(z.get('razmer_neizvesten')) is neizvesten, (i, z)
        assert os.path.isfile(papka / 'kodom' / 'zapas.glb')
