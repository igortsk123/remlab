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


def test_golaya_forma_ne_pokazyvaetsya(tmp_path):
    """Совет 318 P1: голой формы Hunyuan на странице нет — вместо неё коробка «не дошёл: покраска», и это «на проверке», а не брак."""
    out = str(tmp_path / 'out')
    gola = _glb(tmp_path / 'progon' / 'forma.glb')
    t = P.pustoj_tovar()
    t['razmery'] = (80.0, 45.0, 40.0)
    t['versii']['g'] = _v('g', 1, src=gola, fajl='', pokaz='', pochemu='Генерации нет: сбой машины.')
    P.ubrat_golye({'112923:1': t}, P.Otpechatki({}), out)
    (v,) = t['versii'].values()
    assert v['zapas'] and v['src'] != gola and v['pochemu'] == 'Не дошёл: покраска.' and P.vid_tovara(P.pokazat(t)) == 'proverka'
    assert os.path.isfile(v['src']) and not P.golaya(v, out)


def test_golaya_s_brakom_formy_ostaetsya_brakom_a_krashenaya_i_kod_ne_trogayutsya(tmp_path):
    out = str(tmp_path / 'out')
    t = P.pustoj_tovar()
    t['versii']['g'] = _v('g', 1, src=_glb(tmp_path / 'a.glb'), fajl='', vid='brak', pochemu='Брак: форма не совпала с фото — не красили.')
    t['razmery'] = (80.0, 45.0, 40.0)
    P.ubrat_golye({'112923:2': t}, P.Otpechatki({}), out)
    (v,) = t['versii'].values()
    assert P.vid_tovara(P.pokazat(t)) == 'brak' and v['pochemu'] == 'Не дошёл: покраска. Брак: форма не совпала с фото — не красили.'
    t = P.pustoj_tovar()                                                    # ни размеров, ни сетки — без коробки, причина остаётся
    t['versii']['g'] = _v('g', 1, src=_glb(tmp_path / 'b.glb'), fajl='')
    P.ubrat_golye({'112923:4': t}, P.Otpechatki({}), out)
    assert not t['versii'] and t['pochemu'] == 'Не дошёл: покраска.' and P.vid_tovara(P.pokazat(t)) == 'net'
    t = P.pustoj_tovar()
    t['versii'] = {'k': _v('k', 1, src=_glb(tmp_path / 'k.glb', images=[{}]), fajl=''),
                   'g': _v('g', 2, src=_glb(tmp_path / 'g.glb'), fajl=''),
                   'z': _v('z', 3, src=_glb(tmp_path / 'kodom' / 'z.glb'), fajl='')}
    P.ubrat_golye({'112923:3': t}, P.Otpechatki({}), out)
    assert set(t['versii']) == {'k', 'z'}


def test_korobka_ne_doshel_ne_brak_i_predel_odin():
    from tools.scout.konveyer import shag_upak, stranica
    assert stranica.LIM == shag_upak.LIMIT_BYTES == 5_000_000
    konf = json.load(open(os.path.join(os.path.dirname(P.__file__), 'konvejery.json'), encoding='utf-8'))
    po = {k['klyuch']: k for k in konf['konvejery']}
    assert po['k3']['bez_goloj_formy'] and po['k4']['bez_goloj_formy'] and not any('formy' in k or 'Hunyuan' in k['pro'] for k in konf['konvejery'])


def test_korobka_vmesto_perestraivaetsya_pri_smene_razmerov(tmp_path):
    import trimesh
    from tools.scout.konveyer import stranica_konvejerov as P
    razmer = lambda p: [round(float(x) * 100, 1) for x in trimesh.load(p, force='scene').geometry['korobka'].extents]
    put, oshibka = P.korobka_vmesto('1:2', {'razmery': [80, 40, 30]}, {}, str(tmp_path))
    assert not oshibka and razmer(put) == [80.0, 40.0, 30.0], oshibka
    os.utime(put, (1, 1))
    assert P.korobka_vmesto('1:2', {'razmery': [80, 40, 30]}, {}, str(tmp_path)) == (put, '') and os.path.getmtime(put) == 1     # тот же размер — не пересобираем
    P.korobka_vmesto('1:2', {'razmery': [120, 40, 30]}, {}, str(tmp_path))
    assert razmer(put) == [120.0, 40.0, 30.0]


def test_korobka_bez_mer_podpisana_razmer_ne_izvesten(tmp_path):
    from tools.scout.konveyer import stranica_konvejerov as P
    t = {'versii': {}, 'razmery': None}
    v = {'vid': '?', 'pochemu': ''}
    out = str(tmp_path)
    forma = tmp_path / 'f.glb'
    import trimesh
    trimesh.creation.box(extents=(0.3, 0.4, 0.2)).export(str(forma))
    t['versii'] = {'s': dict(v, src=str(forma), sha='s', kogda=0)}
    P.ubrat_golye({'1:2': t}, lambda p: 'h', out)
    assert [x['pochemu'] for x in t['versii'].values()] == [P.RAZMER_NEIZVESTEN + 'Не дошёл: покраска.']
