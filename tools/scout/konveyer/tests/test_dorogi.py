"""Дороги конвейера и обрывы (чек-лист приёмки п.12): сводка прогона и строка на странице."""
import hashlib
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..', '..'))
sys.path.insert(0, REPO)

from tools.scout.konveyer import dorogi as DG  # noqa: E402
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import reshenie_cheloveka as RC  # noqa: E402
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


N1 = '112923:1'


def _stroki(tmp_path, *stroki):
    (tmp_path / 'itogi.jsonl').write_text(''.join(json.dumps(z, ensure_ascii=False) + '\n' for z in stroki), encoding='utf-8')
    return {'shtatnaya': str(tmp_path / 'stranica'), 'sayt': {}, 'konvejery': [{'klyuch': 'k1', 'nazvanie': 'Конвейер 1', 'itogi': [str(tmp_path / 'itogi.jsonl')]}]}


def _mv(sha):
    shagi = [{'imya': 'put', 'status': 'proshla'}, {'imya': 'forma', 'status': 'ne_provereno', 'prichina': 'глазом: сторож углов'},
             {'imya': 'upak', 'status': 'proshla', 'vyhod': {'glb': ['glb.glb', sha + '0' * 52]}}]
    return {'nomer': N1, 'put': {'put': 'mv'}, 'shagi': shagi}


@pytest.mark.parametrize('stroki, ozhidaem', [
    ([{'itog': 'на проверке', 'forma': 'годна', 'kto': 'директор'}], 'ok'),                                  # форма принята, цвет ещё нет
    ([{'itog': 'годен', 'kto': 'владелец'}], 'ok'),
    ([{'itog': 'на проверке', 'forma': 'брак', 'kto': 'директор'}], 'brak'),
    ([{'itog': 'годен', 'kto': 'директор'}, {'itog': 'на проверке', 'kto': 'директор'}], 'ok'),                # уточнение без `forma` решение не снимает
    ([{'itog': 'годен', 'kto': 'директор'}, {'itog': 'брак', 'kto': 'директор'}], None),                        # поздний брак товара снимает «годна»
    ([{'itog': 'на проверке', 'pochemu': 'форма годна', 'kto': 'директор'}], None),                          # свободный текст не читается
    ([{'itog': 'годен', 'forma': 'годна', 'kto': 'r2'}], None),                                              # не человек
    ([{'itog': 'годен', 'forma': 'годна', 'kto': 'директор', 'sha_glb': 'b' * 12}], None),                   # о другой модели
    ([], None),
])
def test_reshenie_cheloveka_o_forme_zakryvaet_shag_formy_dlya_dorogi(tmp_path, stroki, ozhidaem):
    n = _stroki(tmp_path, *({'nomer': N1, 'sha_glb': 'a' * 12, **z} for z in stroki))
    p = _mv('a' * 12)
    assert RC.o_forme(n, 'k1', p) == ozhidaem
    mv = next(x for x in DG.dorogi([p], RC.dlya_dorog('k1', n)) if x['doroga'] == 'несколько фото')
    assert [o['shag'] for o in mv['obryvy']] == ([] if ozhidaem else ['forma'])


def test_bez_resheniya_dorogi_schitayutsya_po_pasportam():
    mv = next(x for x in DG.dorogi([_mv('a' * 12)]) if x['doroga'] == 'несколько фото')
    assert [o['shag'] for o in mv['obryvy']] == ['forma']


def test_svodka_i_stranica_berut_reshenie_iz_itogov(tmp_path, monkeypatch):
    def put(tovar, kontekst):
        return K.Rezultat(status='proshla', pasport={'put': {'put': 'mv'}})

    def forma(tovar, kontekst):
        put_glb = tovar.novyj_put('glb_postavlen')
        with open(put_glb, 'wb') as f:
            f.write(b'model')
        return K.Rezultat(status='ne_provereno', prichina='глазом: сторож углов', vyhod={'glb_postavlen': put_glb})

    cfg = {'poryadok': ['put', 'forma'], 'obyazatelnye': ['put', 'forma'],
           'shagi': {'put': {'modul': 'x', 'vyhod': []}, 'forma': {'modul': 'x', 'vyhod': ['glb_forma']}}}
    n = _stroki(tmp_path, {'nomer': N1, 'itog': 'на проверке', 'forma': 'годна', 'kto': 'директор', 'sha_glb': hashlib.sha256(b'model').hexdigest()[:12]})
    (tmp_path / 'konvejery.json').write_text(json.dumps(n), encoding='utf-8')
    monkeypatch.setattr(SK, 'NASTROJKA', str(tmp_path / 'konvejery.json'))
    svodka = RUN.vypolnit([N1], K.Kontekst(str(tmp_path / 'progon')), cfg, {'put': (put, '1'), 'forma': (forma, '1')}, [].append)
    assert svodka['doroga_oborvana'] == []
    n['konvejery'][0]['progony'] = [str(tmp_path / 'progon')]
    for stroki, est_obryv in ((n['konvejery'][0]['itogi'], False), ([], True)):                                # + решение есть → не оборвана; − нет → оборвана
        n['konvejery'][0]['itogi'] = stroki
        SK.sobrat(n, str(tmp_path / 'out'), szhimat=False)
        html = (tmp_path / 'out' / 'index.html').read_text(encoding='utf-8')
        assert ('несколько фото — ОБОРВАНА на шаге forma' in html) == est_obryv, est_obryv



def test_net_dorogi_schitaetsya_otdelno_i_doshlo_ne_menyaet():
    """Z406: запись Z289 `put.net_dorogi` («не применима» / «нет карточки») — отдельной графой «N/A», дорогой не считается."""
    obychnye = [_p('odno', ('put', 'proshla', ''), ('upak', 'proshla', '')), _p('odno', ('put', 'proshla', ''), ('upak', 'ne_provereno', 'не запускался: …'))]
    na = [{'put': {'net_dorogi': {'vid': 'ne_primenima', 'prichina': 'ковёр'}}, 'shagi': []},
          {'put': {'net_dorogi': {'vid': 'ne_primenima', 'prichina': 'картина'}}, 'shagi': [{'imya': 'put', 'status': 'ne_provereno', 'prichina': 'у вырезки нет метки'}]},
          {'put': {'net_dorogi': {'vid': 'net_kartochki', 'prichina': 'нет в products'}}, 'shagi': []},
          {'put': {'net_dorogi': 'строка вместо словаря'}, 'shagi': []}, {'put': {}, 'shagi': []}, {'shagi': []}]
    assert DG.net_dorogi(obychnye) == {}
    assert DG.net_dorogi(obychnye + na) == {'ne_primenima': 2, 'net_kartochki': 1}
    do, posle = DG.dorogi(obychnye), DG.dorogi(obychnye + na)
    assert [(d['doroga'], d['tovarov'], d['doshlo']) for d in do] == [(d['doroga'], d['tovarov'], d['doshlo']) for d in posle]   # счёт дорог не изменился
    assert DG.vosklicaniya(do) == DG.vosklicaniya(posle)


def test_stroka_dorog_pokazyvaet_na_otdelnoj_grafe_i_bez_n_a_ne_menyaetsya():
    pasporta = [_p('odno', ('put', 'proshla', ''), ('upak', 'proshla', ''))]
    spisok = DG.dorogi(pasporta)
    staraya = DG.stroka(spisok)
    assert DG.stroka(spisok, {}) == staraya and DG.stroka(spisok, None) == staraya      # без N/A — прежний текст до буквы
    novaya = DG.stroka(spisok, {'ne_primenima': 10, 'net_kartochki': 3})
    assert novaya == staraya + ' · N/A: не применима 10, нет карточки 3'
    assert 'дошли 1 из 1' in novaya and '❗' not in novaya                                  # к «дошли» не прибавилось, тревоги нет
    assert DG.stroka(spisok, {'novyj_vid': 2}).endswith(' · N/A: novyj_vid 2')            # неизвестный вид не теряется
