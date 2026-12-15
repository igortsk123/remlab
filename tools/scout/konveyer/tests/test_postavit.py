"""Шаг «поставить»: наклон в позе камеры снимается, опора не зависит от поворота; модель без опоры — брак (TG 5453/5523)."""
import json
import numpy as np
import pytest
import trimesh

from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import na_polu as NP
from tools.scout.konveyer import postavit as PS
from tools.scout.konveyer import stranica_konvejerov as P


def _stol():
    nozhki = [trimesh.creation.box((0.05, 0.4, 0.05), trimesh.transformations.translation_matrix((x, 0.2, z))) for x in (-0.45, 0.45) for z in (-0.25, 0.25)]
    return trimesh.util.concatenate(nozhki + [trimesh.creation.box((1.0, 0.1, 0.6), trimesh.transformations.translation_matrix((0, 0.45, 0)))])


def _naklonit(m, ugol):
    m = m.copy()
    m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(ugol), (1, 0, 0)))   # верх к камере (+z)
    return m


def test_naklon_k_kamere_snimaetsya():
    for ugol in (7.0, 15.0, 30.0):
        v = np.asarray(_naklonit(_stol(), ugol).vertices)
        o = PS.povorot(v)
        assert abs(o['naklon_do'] - ugol) < 0.5 and o['naklon_posle'] < 0.5, (ugol, o)
        assert o['proverit'] is (ugol > PS.pravila()['proverit_grad'])
        R = np.array(o['povorot'])
        assert np.allclose(R @ R.T, np.eye(3), atol=1e-4) and np.linalg.det(R) > 0.99


def test_bez_opory():
    v = np.asarray(_naklonit(trimesh.creation.box((1.0, 1.0, 1.0)), 45.0).vertices)          # стоит на ребре: ни одна грань не в пределах 41°
    o = PS.povorot(v)
    assert o['naklon_do'] is None and o['naklon_posle'] is None
    podpis = P.podpis_postavki({'opora': False, 'naklon': -1})
    assert 'проверить глазом' in podpis and 'брак' not in podpis             # измерить нечем — не брак


def test_opora_u_uzkoj_na_nozhkah():
    nozhki = [trimesh.creation.box((0.03, 0.2, 0.03), trimesh.transformations.translation_matrix((x, 0.1, z))) for x in (-0.25, 0.25) for z in (-0.06, 0.06)]
    m = trimesh.util.concatenate(nozhki + [trimesh.creation.box((0.6, 0.9, 0.2), trimesh.transformations.translation_matrix((0, 0.65, 0)))])
    o = PS.povorot(np.asarray(_naklonit(m, 12.0).vertices))
    assert o['naklon_do'] is not None and abs(o['naklon_do'] - 12.0) < 0.5 and o['naklon_posle'] < 0.5, o


def test_setka_v_kamere_povorot_tolko_v_45():
    from tools.scout.konveyer import postanovka as PO
    assert [PO.k_kamere(x) for x in (-140.0, -68.0, -12.0, 0.0, 30.0, 100.0)] == [40.0, 22.0, -12.0, 0.0, 30.0, 10.0]
    for yaw in (-44.0, -12.0, 0.0, 30.0, 44.0, -68.0, 100.0, 172.0):
        for hotel in (0, 1, 2, 3, None):
            k, pometka = PO.pered_v_kamere(yaw, hotel)
            itog = (yaw + 90 * k + 180) % 360 - 180
            assert abs(itog) <= 45 and bool(pometka) == (hotel != k), (yaw, hotel, k, pometka)
    assert PO.pered_v_kamere(10.0, 2) == (0, 'перёд взят из камеры фото (±45°): силуэт и карточка хотели повернуть ещё на 180°')


def test_v_kadre_kamery_po_vetke_iz_pasporta(tmp_path):
    from tools.scout.konveyer import postanovka as PO
    for vetka, zhdem in (('pixal3d-tex/comfy', True), ('pixal3d-tex/comfy-d3d', True), ('pixal3d-mv', True), ('kod', False), ('hunyuan21-shape', False)):
        (tmp_path / 'pasport.json').write_text(json.dumps({'gen': {'vetka': vetka}}), encoding='utf-8')
        assert PO.v_kadre_kamery(str(tmp_path)) is zhdem, vetka
    assert PO.v_kadre_kamery(str(tmp_path / 'net')) is False


def test_pered_po_osi_tolko_v_45():
    from tools.scout.konveyer import postanovka as PO
    for yaw in (-44.0, -12.0, 0.0, 30.0, 44.0, -68.0, 100.0, 172.0):
        for hotel in (0, 1, 2, 3, None):
            k, pometka = PO.pered_po_osi(yaw, hotel)
            itog = (yaw + 90 * k + 180) % 360 - 180
            assert abs(itog) <= 45 and bool(pometka) == (hotel != k), (yaw, hotel, k, pometka)


def test_os_z_ustupaet_kartochke_kogda_dlinnaya_storona_poperjok():
    """Диван-кровать: сетка 100×80×200 (перёд +Z — торец), карточка «ширина 200» — ось не навязываем; карточка «ширина 100», квадратная или пустая — ось годится."""
    from tools.scout.konveyer import postanovka as PO
    V = trimesh.creation.box((1.0, 0.8, 2.0)).vertices
    for card, godna in (([200, 80, 100], False), ([100, 80, 200], True), ([140, 80, 150], True), (None, True), ([0, 80, 200], True)):
        for yaw in (0.0, 3.0, -3.0):
            assert PO.os_z_po_karte(V, yaw, card, PO.DEFAULTS) is godna, (card, yaw)


def test_u_formy_hunyuan_perjod_ne_povorachivaetsya_po_siluetu(tmp_path):
    """14.12 к4: кресло и тумба вставали боком. Фото здесь — вид СБОКУ сетки: без правила постановка поворачивает на 90°, с осью генератора — нет."""
    from PIL import Image, ImageDraw
    from tools.scout.konveyer import postanovka as PO

    def b(sx, sy, sz, x, y, z):
        return trimesh.creation.box((sx, sy, sz), trimesh.transformations.translation_matrix((x, y, z)))
    nozhki = [b(0.05, 0.4, 0.05, x, 0.2, z) for x in (-0.3, 0.3) for z in (-0.3, 0.3)]
    m = trimesh.util.concatenate(nozhki + [b(0.65, 0.08, 0.65, 0, 0.44, 0), b(0.65, 0.5, 0.08, 0, 0.73, -0.285)])
    glb, rgba = str(tmp_path / 's.glb'), str(tmp_path / 'rgba.png')
    m.export(glb)
    V = m.vertices @ trimesh.transformations.rotation_matrix(np.radians(90), (0, 1, 0))[:3, :3].T
    k = 700 / max(np.ptp(V[:, 0]), np.ptp(V[:, 1]))
    foto = Image.new('RGBA', (900, 900), (0, 0, 0, 0))
    for t in m.faces:
        ImageDraw.Draw(foto).polygon([(450 + V[i, 0] * k, 800 - V[i, 1] * k) for i in t], fill=(150, 110, 80, 255))
    foto.save(rgba)
    kar = {'role': 'кресло', 'name': 'кресло', 'card_cm': [65, 98, 65]}
    for vetka, ostalas in (('kod', False), ('wangp/hunyuan3d21+pixal3d', True)):
        (tmp_path / 'pasport.json').write_text(json.dumps({'gen': {'vetka': vetka}}), encoding='utf-8')
        out = PO.postanovka(glb, rgba, dict(kar), R={**PO.DEFAULTS, 'vlm_pered': False})
        assert np.allclose(out['M'], np.eye(3), atol=0.02) is ostalas, (vetka, out['M'], out['shagi'].get('pered'))
    assert out['shagi']['pered']['reshen'] == 'os_z'


def test_vtoroj_povorot_tolko_dovodka(monkeypatch):

    normali = iter([(0.0, -np.cos(np.radians(12)), np.sin(np.radians(12))), (0.0, -np.cos(np.radians(30)), np.sin(np.radians(30)))])
    monkeypatch.setattr(NP, 'opora', lambda v, g=41.0: np.array(next(normali)))
    M, do = PS.k_polu(np.zeros((4, 3)), PS.pravila())
    assert abs(do - 12.0) < 0.1 and abs(np.degrees(np.arccos((np.trace(M) - 1) / 2)) - 12.0) < 0.1       # на 30° второй раз не повернули


def test_vtoraya_sborka_zhdet(tmp_path):
    import fcntl
    with P.zamok(str(tmp_path)):
        with open(tmp_path / '.zamok', 'w') as f, pytest.raises(BlockingIOError):
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    with open(tmp_path / '.zamok', 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_prinyataya_glazom_ne_brak():
    v = {'naklon': 8.0, 'vid': 'ok', 'proverka': 'глазами (директор)'}
    assert 'наклон 8° — проверено глазом' in P.podpis_postavki(v) and 'брак' not in P.podpis_postavki(v)
    assert 'проверить глазом' in P.podpis_postavki({'naklon': 8.0, 'vid': 'ok', 'proverka': ''})             # человек не смотрел — не выдумываем
    assert 'брак формы' in P.podpis_postavki({'naklon': 8.0, 'vid': 'brak', 'proverka': 'глазами (директор)'})
    assert 'проверено глазом' in P.podpis_postavki({'opora': False, 'vid': 'ok', 'proverka': 'глазами (владелец)'})


def test_schet_na_proverke_razlozhen_i_dorogi(tmp_path):
    n = ['112923:2000000000000000000%d' % i for i in range(1, 8)]
    mod = lambda **kw: {'versii': {'x': dict({'sha': 'x', 'vid': '?', 'src': '/p/m.glb', 'odobrena': False, 'kogda': 1.0, 'pochemu': '', 'iz_pasporta': True}, **kw)}}   # noqa: E731
    z = lambda imya, status='proshla', prichina='': {'imya': imya, 'status': status, 'prichina': prichina}                                                             # noqa: E731
    pas = lambda *shagi: {'put': {'put': 'odno'}, 'shagi': list(shagi)}                                                                                                # noqa: E731
    tovary = {
        n[0]: dict(mod(pochemu=P.PREZHNYAYA), pasport=pas(z('gen'))),                                          # ждёт глаза: решение было по прежней модели
        n[1]: dict(mod(), pasport=pas(z('gen'), z('forma', 'ne_provereno', 'глазом: вмятины'))),              # ждёт глаза: форму решает глаз
        n[2]: dict(mod(), pasport=pas(z('gen'), z('forma', 'ne_provereno', 'диск'), z('cvet', 'ne_provereno', 'не запускался'))),
        n[3]: dict(mod(), pasport=pas(z('gen'), z('forma'), z('cvet', 'ne_provereno', 'диск'), z('upak', 'ne_provereno', 'не запускался'))),
        n[4]: mod(iz_pasporta=False),                                                                          # сырая модель пачки — без паспорта
        n[5]: {'versii': {}, 'pochemu': 'Не дошёл:\tнет\nразмера.'},
    }
    s = P.schet_spiska(n, tovary)
    assert s['zhdet'] == {'glaz': 2, 'forma': 1, 'cvet': 1, 'pasport': 1} and sum(s['zhdet'].values()) == s['proverka'] == 5
    stroka = P.stroka_scheta('k1', s, 7)
    assert 'на проверке 5 (ждёт глаза 2; ждёт шага 2: форма 1, цвет 1; без паспорта 1) · не дошёл 2' in stroka
    assert '❗ дорога «одно фото» оборвана на шаге цвет (2)' in stroka, stroka                                    # та же ❗, что на странице
    P.pisat_schet(str(tmp_path), {'k1': s}, 7)
    assert (tmp_path / 'nedostayet-k1.txt').read_text(encoding='utf-8') == f'{n[5]}\tНе дошёл: нет размера.\n{n[6]}\tНе дошёл: в этом конвейере ещё не запускали.\n'
    assert K.chitat_spisok(str(tmp_path / 'nedostayet-k1.txt')) == [n[5], n[6]]                               # прогон читает его как список


def test_nedostayet_bez_prichiny_padenie(tmp_path):
    n = '112923:30000000000000000001'
    s = P.schet_spiska([n], {n: {'versii': {}, 'pochemu': ''}})
    with pytest.raises(ValueError, match='без причины'):
        P.pisat_schet(str(tmp_path), {'k1': s}, 1)
    assert not (tmp_path / 'nedostayet-k1.txt').exists()


def test_schet_spiska(tmp_path):
    a, b, c = ('112923:1000000000000000000%d' % i for i in (1, 2, 3))
    v = lambda vid, src, odobrena=False: {'sha': src, 'vid': vid, 'src': src, 'odobrena': odobrena, 'kogda': 1.0}                 # noqa: E731
    tovary = {a: {'versii': {'x': v('brak', '/p/kodom/m.glb')}}, b: {'versii': {'y': v('ok', '/p/k1/m.glb', True)}}, c: {'versii': {}, 'pochemu': 'Не дошёл: нет фото.'}}
    s = P.schet_spiska([a, b, c], tovary)
    assert (s['modelej'], s['goden'], s['brak'], s['proverka'], s['kodom'], s['nedostayet']) == (2, 1, 1, 0, 1, [c])
    P.pisat_schet(str(tmp_path), {'k1': s}, 3)
    assert (tmp_path / 'schet.txt').read_text(encoding='utf-8') == ('к1 2/3 · годен 1 · ждёт глаза директора 0 · брак 1 · на проверке 0 · не дошёл 1 · кодом 1'
                                                                     ' · ❗ брак без переделки и без причины: 1\n')     # у брака a нет ни паспорта, ни строки статуса
    assert (tmp_path / 'zabyto-k1.txt').read_text(encoding='utf-8').startswith(a + '\t')
    assert (tmp_path / 'nedostayet-k1.txt').read_text(encoding='utf-8') == c + '\tНе дошёл: нет фото.\n'


def test_sborka_so_spiskom(tmp_path):
    n = '112923:10000000000000000001'
    (tmp_path / 'spisok.txt').write_text(n + '\n')
    nastrojka = {'spisok': str(tmp_path / 'spisok.txt'), 'schet_papka': str(tmp_path / 'schet'), 'sayt': {},
                 'konvejery': [{'klyuch': 'k4', 'nazvanie': 'Конвейер 4', 'progony': [], 'modeli': []}]}
    itog = P.sobrat(nastrojka, str(tmp_path / 'out'), szhimat=False)
    assert itog['k4']['iz_spiska']['ne_doshel'] == 1
    html = (tmp_path / 'out' / 'index.html').read_text(encoding='utf-8')
    assert 'к4 0/1' in html and 'ещё не запускали' in html
    assert (tmp_path / 'schet' / 'nedostayet-k4.txt').read_text(encoding='utf-8') == n + '\tНе дошёл: в этом конвейере ещё не запускали.\n'


def test_podpis():
    assert P.podpis_postavki({'naklon': 0.0, 'naklon_do': 7.0}) == ''
    assert 'проверить' in P.podpis_postavki({'naklon': 0.0, 'naklon_do': 19.0})
    assert 'брак формы' in P.podpis_postavki({'naklon': 8.0, 'naklon_do': 8.0})


def test_myagkoe_i_kodom_ne_povorachivaem(tmp_path):
    put = str(tmp_path / 's.glb')
    trimesh.Scene(_naklonit(_stol(), 9.0)).export(put)
    for v in ({'src': put, 'myagkij': True}, {'src': put, 'gruppa': 'ne3d'}):
        P.postavka_versii(v)
        assert 'povorot' not in v and v['naklon'] == -1
    v = {'src': put}
    P.postavka_versii(v)
    assert v['naklon'] == 0.0 and abs(v['naklon_do'] - 9.0) < 0.5 and v['opora'] is True
    bylo = v['povorot']
    v['yaw_novyj'] = 30.0                                                                     # прогон «перёд к камере» дал угол — пересчитано
    P.postavka_versii(v)
    assert v['povorot'] != bylo and v['yaw'] == 30.0 and v['naklon'] == 0.0


def test_kopiya_povorachivaetsya_i_stoit_na_polu(tmp_path):
    put = str(tmp_path / 'k.glb')
    trimesh.Scene(_naklonit(_stol(), 12.0)).export(put)
    v = NP.vershiny(put)
    R = np.array(PS.povorot(v)['povorot'])
    assert NP.postavit(put, R.tolist(), v) is True
    assert NP.postavit(put, R.tolist(), v) is False                                           # тот же поворот — файл не трогаем
    s = trimesh.load(put)
    assert abs(s.bounds[0][1]) < 1e-4 and abs(NP.naklon(put)) < 0.5
    assert NP.postavit(put, (PS.vokrug_y(np.pi / 2) @ R).tolist(), v) is True and abs(NP.naklon(put)) < 0.5
    assert NP._chitat(put)[0]['materials'][0]['name'] == 'forma-seraya' or NP._chitat(put)[0]['materials']


def test_dovorot_po_grani_ne_otryvaet_nozhki_ot_pola():
    """Две правые ножки короче на 3 мм (в допуске): грань под центром тяжести идёт через них, поворот по ней поднял бы левые выше допуска."""
    from tools.scout.konveyer import postanovka as PO
    yashik = lambda razmer, gde: trimesh.creation.box(extents=razmer, transform=trimesh.transformations.translation_matrix(gde)).subdivide().subdivide()
    chasti = [yashik((0.8, 0.1, 0.4), (0, 0.1, 0))]
    chasti += [yashik((0.02, 0.05, 0.02), (x, 0.025, z)) for x, z in ((-0.39, -0.15), (-0.39, 0.15), (-0.05, 0.0))]
    chasti += [yashik((0.02, 0.047, 0.02), (0.15, 0.05 - 0.047 / 2, z)).subdivide() for z in (-0.15, 0.15)]   # гуще — центр вершин правее
    v = np.asarray(trimesh.util.concatenate(chasti).vertices, float)
    R = PS.pravila()
    n = PS.NP.opora(v, R['opora_max_grad'])
    assert not PO.nozhki_na_polu(v @ PS._k_vertikali(n).T) and PO.nozhki_na_polu(v)      # сама опорная грань ножки отрывает
    M, do = PS.k_polu(v, R)
    assert np.allclose(M, np.eye(3)) and do > R['rovno_grad'], (M, do)
