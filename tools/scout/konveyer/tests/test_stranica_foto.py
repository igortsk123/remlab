"""Лист «чего не хватает в фото» (`konveyer/stranica_foto.py`, § 4.6): причина ворот → код, группа товара, страница из паспортов."""
import json
import os

import pytest

from tools.scout.konveyer import stranica_foto as F

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.mark.parametrize('prichina,kod', [
    ('нет вырезки (прямоугольный кадр — интерьер/фон)', 'interer'),
    ('не прошёл правило альфы (v1plus): нет чистой вырезки', 'net_vyrezki'),
    ('вырезка касается рамки кадра (предмет обрезан)', 'obrezan'),
    ('пусто после снятия тени', 'pusto'),
    ('повтор того же угла (силуэт совпал)', 'tot_zhe_ugol'),
    ('тот же угол, открыты дверцы', 'glaz'),
])
def test_prichina_v_kod(prichina, kod):
    assert F.kod_otkaza(prichina)[0] == kod


@pytest.mark.parametrize('prichina', [
    'вердикт a3 10.12 23:11 (глазом): тот же угол, открыты дверцы',
    'вердикт директора 11.12 23:30: тот же угол, открыты дверцы',
])
def test_na_liste_net_kto_i_kogda_smotrel(prichina):
    assert F.kod_otkaza(prichina) == ('glaz', 'открыты дверцы или ящики')


@pytest.mark.parametrize('put,godnye', [
    ({'obhod': True, 'prichina': 'обход ворот с причиной: вердикт: v0 годен, правило rect_no_cutout ошиблось'}, [True, False]),
    ({'obhod': False, 'prichina': 'v0 годен, правило rect_no_cutout ошиблось'}, [False, False]),
    ({'obhod': True, 'prichina': 'обход ворот с причиной: берём главное фото'}, [False, False]),
])
def test_kadr_prinyatyj_vruchnuyu_iz_pasporta(put, godnye):
    kadry = [{'view': v, 'godnyj': False, 'kod': 'interer', 'slovami': 'интерьер'} for v in ('v0.png', 'v1.png')]
    F.prinyat_vruchnuyu(kadry, put)
    assert [x['godnyj'] for x in kadry] == godnye


def test_nachala_prichin_est_v_vorotah():
    with open(os.path.join(os.path.dirname(os.path.dirname(HERE)), 'views_gate.py'), encoding='utf-8') as f:
        src = f.read()
    for nachalo, _, _ in F.PRICHINY:
        assert nachalo in src, nachalo


@pytest.mark.parametrize('kadrov,godnyh,izvestno,gruppa', [
    (1, 1, True, 'odin_kadr'), (5, 1, True, 'odin_godnyj'), (4, 0, True, 'ni_odnogo'), (7, 3, True, 'uzhe_dva'), (0, 0, False, 'ne_provereno'), (0, 0, True, 'net_foto'),
])
def test_gruppa_tovara(kadrov, godnyh, izvestno, gruppa):
    assert F.gruppa(kadrov, godnyh, izvestno) == gruppa


@pytest.fixture
def magazin_bez_mcp(tmp_path, monkeypatch):
    """Настоящие ворота ракурсов на пустом списке MCP: магазин 9 не из `mcp_shops`."""
    foto75 = tmp_path / 'foto75'
    foto75.mkdir()
    (foto75 / 'index.json').write_text('[]', encoding='utf-8')
    monkeypatch.setenv('VIEWS_GATE_FOTO75', str(foto75))


def test_magazin_bez_mcp_odin_kadr_kartochki(magazin_bez_mcp):
    spisok, izvestno = F.kadry_tovara('9:100001', {'input_png_sha256': 'x'}, '/foto.png')
    assert izvestno and [(x['view'], x['godnyj'], x['path']) for x in spisok] == [('card', True, '/foto.png')]
    assert F.gruppa(len(spisok), 1, izvestno) == 'odin_kadr'


def test_net_foto_kartochki_eto_net_foto_a_ne_odin_kadr(magazin_bez_mcp):
    spisok, izvestno = F.kadry_tovara('9:100001', {'input_png_sha256': 'x'}, None)
    assert izvestno and spisok == []
    assert F.gruppa(len(spisok), 0, izvestno) == 'net_foto'


def test_bez_vyrezok_ne_zapuskaetsya(tmp_path):
    with pytest.raises(SystemExit):
        F.main(['--progon', str(tmp_path), '--vyhod', str(tmp_path / 's')])
    with pytest.raises(SystemExit):
        F.main(['--progon', str(tmp_path), '--vyhod', str(tmp_path / 's'), '--vyrezki', str(tmp_path)])   # нет inputs.json


def test_stranica_tolko_odno_foto(tmp_path, monkeypatch):
    for nomer, put in (('9:100001', 'odno'), ('9:100002', 'mv')):
        d = {'nomer': nomer, 'itog': {'status': 'ne_provereno'}, 'shagi': [], 'put': {'put': put}}
        papka = tmp_path / 'a' / nomer.replace(':', '_')
        papka.mkdir(parents=True)
        (papka / 'pasport.json').write_text(json.dumps(d), encoding='utf-8')
    monkeypatch.setattr(F.S, 'foto_jpg', lambda src, dst, storona=0: open(dst, 'wb').close())

    def kadry(nomer, row, foto_karty):
        return [{'view': 'v0.png', 'path': 'x', 'godnyj': True, 'kod': '', 'slovami': ''},
                {'view': 'v1.png', 'path': 'x', 'godnyj': False, 'kod': 'obrezan', 'slovami': 'товар касается края кадра (обрезан)'}], True

    res = F.sobrat([str(tmp_path / 'a')], str(tmp_path / 'str'), {'9:100001': {'name': 'Комод'}}, kadry)
    page = (tmp_path / 'str' / 'foto.html').read_text(encoding='utf-8')
    assert res == {'n': 1, 'gruppy': {'odin_godnyj': 1}, 'prichiny': {'obrezan': 1}}
    assert 'Комод' in page and 'не подходит' in page and 'obrezan' not in page and '100001' not in page.replace('9_100001', '') and '100002' not in page
