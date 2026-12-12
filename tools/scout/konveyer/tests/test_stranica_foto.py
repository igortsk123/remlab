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


def test_nachala_prichin_est_v_vorotah():
    with open(os.path.join(os.path.dirname(os.path.dirname(HERE)), 'views_gate.py'), encoding='utf-8') as f:
        src = f.read()
    for nachalo, _, _ in F.PRICHINY:
        assert nachalo in src, nachalo


@pytest.mark.parametrize('kadrov,godnyh,izvestno,gruppa', [
    (1, 1, True, 'odin_kadr'), (5, 1, True, 'odin_godnyj'), (4, 0, True, 'ni_odnogo'), (7, 3, True, 'uzhe_dva'), (0, 0, False, 'ne_provereno'),
])
def test_gruppa_tovara(kadrov, godnyh, izvestno, gruppa):
    assert F.gruppa(kadrov, godnyh, izvestno) == gruppa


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
    assert 'Комод' in page and 'не годен · obrezan' in page and '100002' not in page
