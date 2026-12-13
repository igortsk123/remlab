"""Дороги конвейера и обрывы (чек-лист приёмки п.12): сводка прогона и строка на странице."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, REPO)

from tools.scout.konveyer import dorogi as DG  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import run as RUN  # noqa: E402
from tools.scout.konveyer import stranica_konvejerov as SK  # noqa: E402

NET_MV = 'путь «несколько фото»: драйвер mv не подключён'


def _p(put, *shagi):
    return {'put': {'put': put} if put else {}, 'shagi': [{'imya': i, 'status': s, 'prichina': pr} for i, s, pr in shagi]}


def test_oborvan_tolko_shag_kotoryj_na_doroge_nikto_ne_proshel():
    pasporta = [_p('odno', ('put', 'proshla', ''), ('gen', 'proshla', ''), ('upak', 'proshla', '')),
                _p('odno', ('put', 'proshla', ''), ('gen', 'ne_provereno', 'потолок денег'), ('upak', 'ne_provereno', 'не запускался: …')),
                _p('mv', ('put', 'proshla', ''), ('gen', 'ne_provereno', NET_MV), ('upak', 'ne_provereno', 'нет входа от предыдущих шагов: glb_cvet')),
                _p(None, ('put', 'ne_provereno', 'у вырезки нет метки'), ('gen', 'ne_provereno', 'не запускался: …'))]
    d = {x['doroga']: x for x in DG.dorogi(pasporta)}
    assert list(d) == ['одно фото', 'несколько фото', 'кодом']                        # шага частей в паспортах нет — дороги «части» нет
    assert (d['одно фото']['tovarov'], d['одно фото']['doshlo'], d['одно фото']['obryvy']) == (2, 1, [])      # потолок у одного — не обрыв: другой прошёл
    assert d['несколько фото']['obryvy'] == [{'shag': 'gen', 'tovarov': 1, 'prichina': NET_MV}]
    assert d['кодом']['tovarov'] == 0
    assert DG.oborvannye(list(d.values())) == [{'doroga': 'несколько фото', 'shag': 'gen', 'tovarov': 1, 'iz': 1, 'prichina': NET_MV}]
    s = DG.stroka(list(d.values()))
    assert s.startswith('Дороги: одно фото — дошли 1 из 2 · ❗ несколько фото — ОБОРВАНА на шаге gen') and s.endswith('кодом — товаров не было'), s


def test_brak_ne_obryvaet_a_chasti_svoya_doroga():
    pasporta = [_p('odno', ('put', 'proshla', ''), ('forma', 'ne_proshla', 'дыра'), ('chasti', 'ne_provereno', 'не запускался: шаг forma'), ('upak', 'ne_provereno', 'не запускался: …')),
                _p('odno', ('put', 'proshla', ''), ('forma', 'proshla', ''), ('chasti', 'ne_provereno', 'образ PartLLM не подключён'), ('upak', 'proshla', ''))]
    d = {x['doroga']: x for x in DG.dorogi(pasporta)}
    assert d['одно фото']['doshlo'] == 1 and d['части']['tovarov'] == 1 and d['части']['doshlo'] == 0      # не дошедший до частей в дорогу частей не входит
    assert d['части']['obryvy'] == [{'shag': 'chasti', 'tovarov': 1, 'prichina': 'образ PartLLM не подключён'}]


def test_model_kodom_doshla_hotya_upakovke_nechego_szhimat():
    kodom = _p('kod', ('put', 'ne_primenyaetsya', 'зеркало кодом'), ('upak', 'ne_primenyaetsya', 'зеркало: модель из кода — сжимать нечего'))
    ne_mesh = _p('odno', ('put', 'proshla', ''), ('upak', 'ne_primenyaetsya', 'шаг forma: плоскость с фото'))
    d = {x['doroga']: x for x in DG.dorogi([kodom, ne_mesh])}
    assert d['кодом']['doshlo'] == 1 and d['одно фото']['doshlo'] == 0
    assert '❗ одно фото — не дошёл ни один из 1 · ' in DG.stroka(list(d.values()))


def test_model_vzamen_nastoyashchej_dorogu_ne_dokazyvaet():
    bez_kraski = _p('odno', ('put', 'proshla', ''), ('gen', 'ne_proshla', 'не дошёл: покраска — драйвер упал; модель без краски'), ('upak', 'proshla', ''))
    brak = _p('odno', ('put', 'proshla', ''), ('forma', 'ne_proshla', 'дыра'), ('upak', 'proshla', ''))
    assert DG.dorogi([bez_kraski])[0]['doshlo'] == 0 and DG.dorogi([bez_kraski, brak])[0]['doshlo'] == 1      # обычный брак — модель настоящая


def test_svodka_progona_i_stranica_govoryat_ob_obryve(tmp_path):
    def put(tovar, kontekst):
        return K.Rezultat(status='proshla', pasport={'put': {'put': 'mv'}})

    def gen(tovar, kontekst):
        return K.ne_provereno(NET_MV)

    cfg = {'poryadok': ['put', 'gen'], 'obyazatelnye': ['put', 'gen'], 'shagi': {'put': {'modul': 'x', 'vyhod': []}, 'gen': {'modul': 'x', 'vyhod': []}}}
    stroki = []
    svodka = RUN.vypolnit(['112923:1'], K.Kontekst(str(tmp_path / 'progon')), cfg, {'put': (put, '1'), 'gen': (gen, '1')}, stroki.append)
    assert [x['doroga'] for x in svodka['doroga_oborvana']] == ['несколько фото'] and svodka['doroga_oborvana'][0]['shag'] == 'gen'
    assert any('несколько фото — ОБОРВАНА' in x for x in stroki)
    with open(tmp_path / 'progon' / 'svodka.json', encoding='utf-8') as f:
        assert json.load(f)['doroga_oborvana'] == svodka['doroga_oborvana']
    n = {'sayt': {}, 'konvejery': [{'klyuch': 'k1', 'nazvanie': 'Конвейер 1', 'progony': [str(tmp_path / 'progon')]},
                                   {'klyuch': 'k2', 'nazvanie': 'Конвейер 2'}]}
    SK.sobrat(n, str(tmp_path / 'out'), szhimat=False)
    html = (tmp_path / 'out' / 'index.html').read_text(encoding='utf-8')
    assert 'несколько фото — ОБОРВАНА на шаге gen' in html.split('<section data-k=k1>')[1].split('</section>')[0]
    assert 'Дороги: не проверены — прогонов с паспортами нет.' in html.split('<section data-k=k2>')[1].split('</section>')[0]
