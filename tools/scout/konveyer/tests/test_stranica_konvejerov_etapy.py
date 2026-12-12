"""Этапы одного конвейера на странице (P-065): своя подпись у каждой модели, значок — по последнему этапу."""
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
