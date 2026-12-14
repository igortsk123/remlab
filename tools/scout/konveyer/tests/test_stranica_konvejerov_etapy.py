"""Этапы одного конвейера на странице (P-065): своя подпись у каждой модели, значок — по последнему этапу."""
import json
import os
import struct

from tools.scout.konveyer import stranica_konvejerov as P


def _v(sha, kogda, **kw):
    return dict({'sha': sha, 'src': '', 'kogda': kogda, 'vid': '?', 'pochemu': 'Форма.', 'proverka': '', 'gruppa': '', 'odobrena': False,
                 'gotovaya': '', 'iz_pasporta': False, 'fajl': f'modeli/{sha}.glb', 'pokaz': f'modeli/{sha}.glb'}, **kw)


def test_etap_iz_stroki_resheniya():
    t = P.pustoj_tovar()
    v = t['versii']['a'] = _v('a', 1)
    P.reshenie(t, v, {'nomer': '1', 'itog': 'не проверен', 'pochemu': 'Форма, покраска впереди.', 'etap': 'Этап 1: форма'})
    assert v['etap'] == 'Этап 1: форма' and v['vid'] == '?'
    assert 'etap' in P.ZAPOMINAT


def test_etapy_bez_pokraski_ne_model(tmp_path):
    """Одна окончательная модель (директор 12.12): форма и уточнение формы — промежуточные, на странице их нет."""
    t = P.pustoj_tovar()
    t['versii'] = {'a': _v('a', 1, etap='Этап 1: форма <Hunyuan>'), 'b': _v('b', 2, etap='Этап 2: Direct3D')}
    h = P.stroka('1', t, 'Тумба', str(tmp_path), [], False)        # крашеной нет — последняя достигнутая с пометкой (приёмка 316)
    assert h.count('class=mv') == 1 and 'modeli/b.glb' in h and 'data-v="brak"' in h and 'Брак / не дошёл: покраски нет.' in h
    assert P.schet_spiska(['1', '2'], {'1': t})['modelej'] == 1 and P.schet_spiska(['1', '2'], {'1': t})['brak'] == 1
    t['versii']['c'] = _v('c', 3, etap='Этап 3: покраска')
    h = P.stroka('1', t, 'Тумба', str(tmp_path), [], False)
    assert h.count('class=mv') == 1 and 'modeli/c.glb' in h and 'Этап' not in h


def test_bez_etapov_odna_poslednyaya(tmp_path):
    t = P.pustoj_tovar()
    t['versii'] = {'a': _v('a', 1), 'b': _v('b', 2)}
    h = P.stroka('1', t, 'Тумба', str(tmp_path), [], False)
    assert h.count('class=mv') == 1 and 'modeli/b.glb' in h and 'modeli/a.glb' not in h
    assert 'Прежняя модель' not in h and 'Новая модель' not in h and 'data-v="proverka"' in h


def test_telefonu_lyogkaya_kopiya(tmp_path):
    t = P.pustoj_tovar()
    t['versii'] = {'a': _v('a', 1, tel_fajl='modeli/a-tel.glb')}
    assert 'data-src="modeli/a.glb" data-tel="modeli/a-tel.glb"' in P.stroka('1', t, 'Тумба', str(tmp_path), [], False)
    assert 'matchMedia("(max-width:700px)")' in P.JS and 'b.dataset.tel' in P.JS


def test_poza_shaga_forma_ne_povorachivaetsya():
    """Обработанную модель, поставленную шагом forma, страница не крутит (postavit.k_polu не зовётся)."""
    v = _v('a', 1, poza_formy=True, povorot=[[0, 0, 1], [0, 1, 0], [-1, 0, 0]])
    P.postavka_versii(v, '', True, '')
    assert 'povorot' not in v and v['naklon'] == -1 and v['opora'] is None


def _glb(put, **lishnee):
    """Настоящий заголовок GLB: голая форма — без картинок и цвета вершин."""
    j = json.dumps(dict({'asset': {'version': '2.0'}, 'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}]}, **lishnee)).encode()
    j += b' ' * (-len(j) % 4)
    put.parent.mkdir(parents=True, exist_ok=True)
    put.write_bytes(struct.pack('<4sII', b'glTF', 2, 20 + len(j)) + struct.pack('<I4s', len(j), b'JSON') + j)
    return str(put)


def _gotovo(t, out):
    P.pometit_bez_kraski({'112923:1': t}, out)
    return P.stroka('112923:1', t, 'Тумба', out, [], False)


def test_golaya_forma_trellis_i_hunyuan_pokazana_s_pometkoj(tmp_path):
    """Владелец TG 2944–2949: кубов нет нигде — голую форму (любую, и Hunyuan) показываем с пометкой «покраски нет»; моделью товара она не считается."""
    for imya, pochemu in (('trellis', 'Не дошёл: покраска — машин не было.'), ('hunyuan', 'Генерации нет: сбой машины.')):
        t = P.pustoj_tovar()
        t['versii']['g'] = _v('g', 1, src=_glb(tmp_path / imya / 'forma.glb'), pochemu=pochemu)
        h = _gotovo(t, str(tmp_path / 'out'))
        assert h.count('class=mv') == 1 and 'modeli/g.glb' in h and P.BEZ_KRASKI in h and P.BEZ_KRASKI_ZNACHOK in h and P.MODELI_NET not in h
        assert 'data-v="net"' in h and pochemu in h
        c = P.schet_spiska(['112923:1'], {'112923:1': t})
        assert c['modelej'] == 0 and c['ne_doshel'] == 1


def test_net_formy_pustaya_kartochka_a_ne_kub(tmp_path):
    t = P.pustoj_tovar()
    t['versii']['z'] = _v('z', 1, src=_glb(tmp_path / 'kodom' / 'zapas.glb'), zapas=True, pochemu='Не дошёл: put — нет фото товара.')
    h = _gotovo(t, str(tmp_path / 'out'))
    assert 'class=mv' not in h and 'zapas.glb' not in h and 'modeli/z.glb' not in h
    assert P.MODELI_NET in h and P.MODELI_NET_ZNACHOK in h and 'нет фото товара' in h and 'data-v="net"' in h


def test_krashenaya_glavnee_goloj_i_brak_formy_ostaetsya_brakom(tmp_path):
    out = str(tmp_path / 'out')
    t = P.pustoj_tovar()
    t['versii'] = {'k': _v('k', 1, src=_glb(tmp_path / 'k.glb', images=[{}])), 'g': _v('g', 2, src=_glb(tmp_path / 'g.glb')),
                   'z': _v('z', 3, src=_glb(tmp_path / 'kodom' / 'z.glb'), zapas=True)}
    h = _gotovo(t, out)
    assert 'modeli/k.glb' in h and P.BEZ_KRASKI not in h and not P.bez_modeli(P.pokazat(t))
    t = P.pustoj_tovar()
    t['versii']['g'] = _v('g', 1, src=_glb(tmp_path / 'a.glb'), vid='brak', pochemu='Форма не совпала с фото — не красили.')
    h = _gotovo(t, out)
    assert 'Брак: Форма не совпала' in h and 'class=mv' in h


def test_sklonenie_tovarov():
    assert [P.tovarov(n) for n in (1, 2, 5, 11, 12, 21, 104, 111)] == ['1 товар', '2 товара', '5 товаров', '11 товаров', '12 товаров', '21 товар', '104 товара', '111 товаров']


def test_model_kodom_ne_schitaetsya_goloj(tmp_path):
    t = P.pustoj_tovar()
    t['versii'] = {'z': _v('z', 1, src=_glb(tmp_path / 'z.glb'), gruppa='zerkalo')}
    assert P.BEZ_KRASKI not in _gotovo(t, str(tmp_path / 'out')) and not P.bez_modeli(P.pokazat(t))


def test_korobka_ne_doshel_ne_brak_i_predel_odin():
    from tools.scout.konveyer import shag_upak, stranica
    assert stranica.LIM == shag_upak.LIMIT_BYTES == 5_000_000
    konf = json.load(open(os.path.join(os.path.dirname(P.__file__), 'konvejery.json'), encoding='utf-8'))
    assert not any('bez_goloj_formy' in k or 'Hunyuan' in k['pro'] for k in konf['konvejery'])
