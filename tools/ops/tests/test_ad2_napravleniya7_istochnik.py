"""Z180-n2 К6: ОДИН источник названий и числа направлений — `tools/direktor/napravleniya/napravleniya.tsv` (семь по делению Astra 28.12).
Сводка AD2, карточки направлений, сессии менеджеров, метки ответов и маски путей берут номера оттуда; шапка glavnye-zadachi.txt — только запасной источник.
Что было (AD2 17:09): сводка подписана старыми шестью именами («4. API» показывал CI/CD), Z142 с полем 7 уходил в «❗ Без направления», «Закрыто направлений: 3 из 6»."""
import json
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'ad2'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'direktor', 'napravleniya'))
from test_ad2_napravleniya6 import SHAPKA, ШЕСТЬ, baza6, tekst  # noqa: E402,F401
from test_ad2_napravleniya import NOW  # noqa: E402
from test_ad2_import import srez  # noqa: E402
from test_ad2_napravleniya_vid import sostav9  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import napravleniya6 as n6  # noqa: E402
import napr_kartochka as nk  # noqa: E402
import napr_puti as NP  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

TSV = os.path.join(ROOT, 'tools', 'direktor', 'napravleniya', 'napravleniya.tsv')
SEMX = [(1, 'ИИ директор'), (2, '3D-модели'), (3, 'ЛК и API партнёра'), (4, 'Инфраструктура и выкладка'), (5, 'Новый try'), (6, 'Azure расходы'), (7, 'Конвейер товаров')]


@pytest.fixture(autouse=True)
def bez_seti(monkeypatch):
    monkeypatch.setenv('AD2_BEZ_SETI', '1')


@pytest.fixture()
def kanon(monkeypatch):
    monkeypatch.setenv('AD2_NAPRAVLENIYA', TSV)                               # настоящий файл из проекта (conftest по умолчанию отдаёт несуществующий)


def test_fajl_napravlenij_semx_po_delenyu_astra(kanon):
    assert n6.kanon_spisok() == SEMX


def test_po_umolchaniyu_fajl_lezhit_ryadom_s_kodom(monkeypatch):
    monkeypatch.delenv('AD2_NAPRAVLENIYA')
    assert os.path.realpath(n6.kanon_put()) == os.path.realpath(TSV) and n6.kanon_spisok() == SEMX


def test_vse_potrebiteli_berut_te_zhe_nomera_i_nazvaniya(kanon):
    nomera = [n for n, _ in n6.kanon_spisok()]
    assert nk.VSTROENNYJ_SPISOK == SEMX                                       # запас карточек не расходится с файлом
    assert sorted(nk.METKI) == nomera                                         # метки ответов менеджеров
    sessii = [x.split('\t')[0] for x in open(os.path.join(ROOT, 'tools', 'direktor', 'napravleniya', 'sessii.tsv'), encoding='utf-8') if x.strip() and not x.startswith('#')]
    assert [int(x) for x in sessii] == nomera                                 # сессии менеджеров
    puti = {n for n, _ in NP.zagruzit()}
    assert puti == set(nomera) | {0}                                          # маски путей: каждое направление + общее «0»


@pytest.mark.parametrize('tekst_fajla, prichina', [
    ('1\tА\n2\tБ\n4\tВ\n', 'не 1…N подряд'),
    ('1\tА\n2\ta\n3\tА\n', 'повторяется'),
    ('1\tА\n', 'меньше двух'),
    ('1\tА\tлишнее\n2\tБ\n', 'N<TAB>название'),
    ('x\tА\n2\tБ\n', 'N<TAB>название'),
    ('1\t А\n2\tБ\n', 'N<TAB>название'),
])
def test_slomannyj_fajl_otkaz_s_prichinoj_a_ne_tihaya_podmena(tmp_path, tekst_fajla, prichina):
    f = tmp_path / 'n.tsv'
    f.write_text(tekst_fajla, encoding='utf-8')
    with pytest.raises(n6.Oshibka, match=prichina):
        n6.kanon_spisok(str(f))


def test_net_fajla_zapasnoj_istochnik_shapka(tmp_path, monkeypatch):
    monkeypatch.setenv('AD2_NAPRAVLENIYA', str(tmp_path / 'net-takogo.tsv'))
    assert n6.kanon_spisok() is None
    db = baza6(tmp_path, monkeypatch)
    with s.tx(db, True) as c:
        assert n6.iz_bazy(c) == (ШЕСТЬ, None)                                 # старые копии без файла: шапка, как раньше


def test_iz_bazy_beret_semx_dazhe_esli_shapka_staraya_shestyorka(tmp_path, monkeypatch, kanon):
    db = baza6(tmp_path, monkeypatch)                                         # в базе — шапка из шести старых имён
    with s.tx(db, True) as c:
        assert n6.iz_bazy(c) == (SEMX, None)


def test_slomannyj_fajl_v_svodke_chestnaya_stroka(tmp_path, monkeypatch):
    f = tmp_path / 'n.tsv'
    f.write_text('1\tА\n3\tБ\n', encoding='utf-8')
    monkeypatch.setenv('AD2_NAPRAVLENIYA', str(f))
    t = tekst(baza6(tmp_path, monkeypatch))
    assert any(x.startswith('❗ список направлений не прочитан: napravleniya.tsv: ') for x in t)       # выпуск прежний + одна строка, а не молчаливая подмена


def test_z142_s_polem_7_v_konvejere_tovarov_a_ne_bez_napravleniya(kanon):
    zz = [dict(id='Z142', pr=40, napr='7', sut='суть', chto='каталог'), dict(id='Z163', pr=10, napr='6', sut='с', chto=''), dict(id='Z999', pr=5, napr='', sut='с', chto='')]
    po, bez = n6.raskladka(zz, n6.kanon_spisok())
    assert [z['id'] for z in po[7]] == ['Z142'] and [z['id'] for z in po[6]] == ['Z163'] and [z['id'] for z in bez] == ['Z999']
    stroki = n6.stroki(zz, n6.kanon_spisok(), lambda ids: '', podrobno=True)
    assert '7. Конвейер товаров — 40% · принято 0 из 1' in stroki and not any('Z142' in x and 'Без направления' in x for x in stroki)


def test_zakryto_iz_semi(kanon):
    spisok = n6.kanon_spisok()
    zz = [dict(id='Z1', pr=100, napr='1'), dict(id='Z2', pr=100, napr='1'), dict(id='Z3', pr=60, napr='2'), dict(id='Z4', pr=100, napr='7'), dict(id='Z5', pr=100, napr='')]
    assert n6.zakryto(zz, spisok) == (2, 7)                                   # закрыты 1 и 7; №2 не закрыто, у №3–6 задач нет — не «закрыты»
    assert n6.zakryto([], spisok) == (0, 7)


def baza_pr(tmp_path, monkeypatch, napr, zakrytye=()):
    """Как baza6, но у перечисленных задач — 100 %."""
    d = sostav9()
    monkeypatch.setenv('AD2_SOSTAV', str(tmp_path / 'sostav.json'))
    (tmp_path / 'sostav.json').write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setenv('AD2_REZHIMY', str(tmp_path / 'rezhimy.json'))
    (tmp_path / 'rezhimy.json').write_text(json.dumps({'napravleniya6': 'vkl'}), encoding='utf-8')
    vhod = srez(tmp_path / 'vhod')
    (vhod / 'zadachi-pokazano.txt').write_text('', encoding='utf-8')
    (vhod / 'glavnye-zadachi.txt').write_text(SHAPKA + '\n# Формат: x\n1 · ПРАВКА ПЛАНА /try\n', encoding='utf-8')
    ids = [e['z'] for n in d['napravleniya'] for e in n['etapy']]
    (vhod / 'zadachi.tsv').write_text(''.join(
        f'{z}\tПотом\tсуть {z}\t{100 if z in zakrytye else 20 + (i * 7) % 70}\tр{i % 6}\t100\t-\tчто делаем по {z} простыми словами' + (f'\t{napr[z]}' if z in napr else '') + '\n'
        for i, z in enumerate(ids)), encoding='utf-8')
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, vhod)
    nab.sobrat(db, NOW, koren=str(tmp_path / 'dom'), okna={'algor': [], 'pakardev': []})
    return db, ids


def test_svodka_na_tekushchem_reestre_7_blokov_pravilnye_imena_i_iz_7(tmp_path, monkeypatch, kanon):
    ids = [e['z'] for n in sostav9()['napravleniya'] for e in n['etapy']]
    napr = {z: str(i % 7 + 1) for i, z in enumerate(ids)}                                                              # все разложены по семи, в том числе 7-е поле
    db, _ = baza_pr(tmp_path, monkeypatch, napr, zakrytye=[z for z in ids if napr[z] == '1'])                          # все задачи №1 на 100 % — направление закрыто
    t = tekst(db)
    i = t.index('Детально:')
    zagl = [x for x in t[i:] if x[:1].isdigit() and '. ' in x[:3]]
    assert [x.split('. ', 1)[1].split(' — ')[0] for x in zagl] == [nz for _, nz in SEMX]                                # ровно семь блоков, имена и порядок из файла
    assert not any(x.startswith('❗ Без направления') for x in t)                                                        # всё разложено: поле 7 не «без направления»
    assert 'Закрыто направлений: 1 из 7 — в /plan' in t and not any('из 6' in x for x in t)
    assert [x for x in t[i:] if x.startswith('7. ')] and any('Делаем:' in x for x in t[t.index('7. Конвейер товаров'):][:3])


def test_staraya_shestyorka_bez_fajla_ne_menyaetsya(tmp_path, monkeypatch):
    t = tekst(baza6(tmp_path, monkeypatch))                                    # conftest: файла нет — прежнее поведение, прежние тесты
    i = t.index('Детально:')
    assert [x.split('. ')[1].split(' — ')[0] for x in t[i:] if x[:1].isdigit() and '. ' in x[:3]] == [nz for _, nz in ШЕСТЬ]
