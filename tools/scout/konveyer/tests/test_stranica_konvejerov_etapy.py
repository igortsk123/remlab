"""Этапы одного конвейера на странице (P-065): своя подпись у каждой модели, значок — по последнему этапу."""
from tools.scout.konveyer import stranica_konvejerov as P


def _v(sha, kogda, **kw):
    return dict({'sha': sha, 'src': '', 'kogda': kogda, 'vid': '?', 'pochemu': 'Форма.', 'proverka': '', 'gruppa': '', 'odobrena': False,
                 'gotovaya': '', 'iz_pasporta': False, 'fajl': f'modeli/{sha}.glb'}, **kw)


def test_etap_iz_stroki_resheniya():
    t = P.pustoj_tovar()
    v = t['versii']['a'] = _v('a', 1)
    P.reshenie(t, v, {'nomer': '1', 'itog': 'не проверен', 'pochemu': 'Форма, покраска впереди.', 'etap': 'Этап 1: форма'})
    assert v['etap'] == 'Этап 1: форма' and v['vid'] == '?'
    assert 'etap' in P.ZAPOMINAT


def test_podpisi_etapov_i_znachok(tmp_path):
    t = P.pustoj_tovar()
    t['versii'] = {'a': _v('a', 1, etap='Этап 1: форма <Hunyuan>'), 'b': _v('b', 2, etap='Этап 2: Direct3D')}
    h = P.stroka('1', t, 'Тумба', str(tmp_path), [], False)
    assert 'Этап 1: форма &lt;Hunyuan&gt;:' in h and 'Этап 2: Direct3D:' in h
    assert 'Прежняя модель' not in h and 'Новая модель' not in h
    assert 'data-v="?"' in h


def test_bez_etapov_kak_bylo(tmp_path):
    t = P.pustoj_tovar()
    t['versii'] = {'a': _v('a', 1), 'b': _v('b', 2)}
    h = P.stroka('1', t, 'Тумба', str(tmp_path), [], False)
    assert 'Прежняя модель:' in h and 'Новая модель:' in h and 'data-v="proverka"' in h
