"""Z2414: фильтр Фигмы в выдаче — задача «НУЖНА ФИГМА» / «для c5|c6» / приёмка такой основы выдаётся ТОЛЬКО окнам c5 и c6
(raspredelenie_okon: FIGMA_OKNA, figma_priznak, razreshennye_okna; ochered_rabochih: vzyat, vzyat_z, priemka_vybrat, pometit_figma; пул — raspredelit)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402

yaml = pytest.importorskip('yaml')

KONF = R.proverit_konfig({})
RES = R.razobrat_limity('m1       10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n')
OTKAZ = 'нужна Фигма: только c5, c6'


@pytest.fixture(autouse=True)
def db_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def Z(z, n, tekst='', prior=5, sost='gotova', **kw):
    return dict(z=z, napr=n, prioritet=prior, sost=sost, ispolnitel=None, id=abs(hash(z)) % 100000, sozd_t=0, tekst=tekst, **kw)


def okno(imya, n=None):
    return dict(mashina='m1', okno=f'work:remlab-{imya}', vid='prostoj', minuty=30, napravlenie=n)


def raspr(zadachi, okna):
    return R.raspredelit(zadachi, okna, {}, RES, KONF)


# ── признак ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_okna_figma_odin_konstantnyj_nabor():
    assert R.FIGMA_OKNA == frozenset({'c5', 'c6'}) and R.okno_figma('remlab-c5') and R.okno_figma('work:remlab-c6') and not R.okno_figma('a1')


@pytest.mark.parametrize('tekst,adres,ozhid', [
    ('НУЖНА ФИГМА · залить M7', None, True),
    ('нужна фигма: залить M7', None, True),      # регистр
    ('Нужна  Фигма · залить', None, True),
    ('для c5 · НУЖНА ФИГМА · залить', 'c5', True),
    ('для c6 · значки', 'c6', True),      # адрес c5/c6 — «фигма» и без слов
    ('для c5 · значки', 'c5', True),
    ('для a10 · значки', 'a10', False),
    ('[без Фигмы] m12b по гайдлайну', None, False),
    ('обычная задача', None, False),
    ('', None, False),
    (None, None, False),
    ('x' * 120 + ' НУЖНА ФИГМА', None, False),      # слова далеко от начала (длинное описание, как у самой Z2414) — не признак
])
def test_figma_priznak(tekst, adres, ozhid):
    assert R.figma_priznak(tekst, adres) is ozhid


def test_razreshennye_okna():
    assert R.razreshennye_okna(Z('Z1', 3)) is None
    assert R.razreshennye_okna(Z('Z1', 3, tolko_okno='a14')) == {'a14'}
    assert R.razreshennye_okna(Z('Z1', 3, figma=True)) == {'c5', 'c6'}
    assert R.razreshennye_okna(Z('Z1', 3, figma=True, tolko_okno='c5')) == {'c5'}
    assert R.razreshennye_okna(Z('Z1', 3, figma=True, tolko_okno='a10')) == set()      # противоречие — никому


def test_figma_zadacha_i_priemka_osnovy():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить M7')
    Q.dobavit(c, 'Z501', 3, tekst='для c6 · значки')
    Q.dobavit(c, 'Z502', 3, tekst='обычная')
    Q.dobavit(c, 'Z500-priemka', 3, tekst='[приёмка] Z500: проверить')
    Q.dobavit(c, 'Z502-priemka', 3, tekst='[приёмка] Z502: проверить')
    Q.dobavit(c, 'Z500-priemka-priemka', 3, tekst='[приёмка] Z500-priemka: проверить')
    assert [Q.figma_zadacha(c, z) for z in ('Z500', 'Z501', 'Z502', 'Z500-priemka', 'Z502-priemka', 'Z500-priemka-priemka')] == [True, True, False, True, False, True]
    assert Q.figma_zadacha(c, 'Z999-priemka') is False      # основы нет — не падаем


# ── vzyat / vzyat_z ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_vzyat_chuzhoe_okno_propuskaet_figma_i_beryot_obychnuyu():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, prioritet=1, tekst='НУЖНА ФИГМА · залить')
    Q.dobavit(c, 'Z502', 3, prioritet=2, tekst='обычная')
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z502'
    assert {x['z']: x['sost'] for x in Q.spisok(c, napr=3)}['Z500'] == 'gotova'


def test_vzyat_chuzhoe_okno_tolko_figma_otkaz_s_prichinoj():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить')
    with pytest.raises(Q.FigmaError) as e:
        Q.vzyat(c, 'a1', napr=3)
    assert OTKAZ in str(e.value) and 'Z500' in str(e.value)
    assert isinstance(e.value, Q.OcheredError)      # все вызывающие ловят OcheredError (обход, sdat --dalshe, пул)
    assert {x['z']: x['sost'] for x in Q.spisok(c)}['Z500'] == 'gotova'


@pytest.mark.parametrize('okno_', ['c5', 'c6', 'remlab-c5'])
def test_vzyat_okno_figma_beryot_figma(okno_):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить')
    assert Q.vzyat(c, okno_, napr=3)['z'] == 'Z500'


def test_vzyat_bez_priznaka_kak_ranshe():
    c = Q.otkryt()
    Q.dobavit(c, 'Z502', 3, tekst='обычная, слово «Фигма» не признак')
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z502'


def test_vzyat_z_chuzhomu_okno_otkaz_i_zadacha_ostayotsya_gotovoj():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить')
    with pytest.raises(Q.FigmaError) as e:
        Q.vzyat_z(c, 'a1', 'Z500')
    assert OTKAZ in str(e.value)
    assert {x['z']: x['sost'] for x in Q.spisok(c)}['Z500'] == 'gotova'
    assert Q.vzyat_z(c, 'c6', 'Z500')['ispolnitel'] == 'c6'


def test_vzyat_z_adres_c5_chuzhomu_a1_otkaz_c5_beryot():
    c = Q.otkryt()
    Q.dobavit(c, 'Z510', 3, tekst='для c5 · значки в экраны')
    with pytest.raises(Q.OcheredError):
        Q.vzyat_z(c, 'a1', 'Z510')
    assert Q.vzyat_z(c, 'c5', 'Z510')['ispolnitel'] == 'c5'


def test_vzyat_figma_adres_snyat_vse_ravno_tolko_c5_c6():
    c = Q.otkryt()
    Q.dobavit(c, 'Z510', 3, tekst='для c5 · значки в экраны')
    Q.vzyat_z(c, 'c5', 'Z510')
    Q.osvobodit(c, 'Z510', 'c5', 'не успела')      # адрес «для c5» снят, но задача всё ещё «фигма»
    with pytest.raises(Q.FigmaError):
        Q.vzyat_z(c, 'a1', 'Z510')
    assert Q.vzyat_z(c, 'c6', 'Z510')['ispolnitel'] == 'c6'


# ── приёмка s5 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_priemka_s5_figma_osnovy_tolko_c5_c6():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить')
    Q.dobavit(c, 'Z502', 3, tekst='обычная')
    Q.vzyat_z(c, 'c5', 'Z500')
    Q.vzyat_z(c, 'a2', 'Z502')
    Q.sdat(c, 'Z500', 'c5', 'готово')
    Q.sdat(c, 'Z502', 'a2', 'готово')
    p = Q.priemka_vybrat(c, 'a1')      # a1 — не c5/c6: видит только обычную сдачу
    assert p and p['z'] == 'Z502'
    p6 = Q.priemka_vybrat(c, 'c6', z='Z500')      # c6 — фигма-приёмку берёт (c5 — автор)
    assert p6 and p6['z'] == 'Z500'
    assert Q.priemka_vybrat(c, 'a1', z='Z500') is None
    assert Q.priemka_vybrat(c, 'c5', z='Z500') is None      # автор свою сдачу не проверяет


# ── пул ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_pometit_figma_rows():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить')
    Q.dobavit(c, 'Z502', 3, tekst='обычная')
    Q.dobavit(c, 'Z500-priemka', 3, tekst='[приёмка] Z500: проверить')
    rows = [dict(r) for r in c.execute('SELECT * FROM zadachi ORDER BY id')]
    rows.append(dict(id=10 ** 9, z='Z500-priemka2', napr=3, prioritet=5, sost='gotova', ispolnitel=None, sozd_t=0, tekst=''))      # как строка s5 пула: свой текст пуст, основа — Z500-priemka2 → Z500
    Q.pometit_figma(c, rows)
    assert {r['z']: r['figma'] for r in rows} == {'Z500': True, 'Z502': False, 'Z500-priemka': True, 'Z500-priemka2': True}


def test_pul_figma_zadacha_tolko_oknu_c5_c6():
    z = [Z('Z500', 3, figma=True)]
    p = raspr(z, [okno('a1', 3), okno('c5')])
    assert [(x['z'], x['okno']) for x in p['naznacheniya']] == [('Z500', 'm1 work:remlab-c5')]


def test_pul_figma_a1_svoyo_okno_napravleniya_ne_poluchaet():
    p = raspr([Z('Z500', 3, figma=True)], [okno('a1', 3), okno('a2')])
    assert p['naznacheniya'] == []
    assert ('Z500', 'не выдаю: нужна Фигма (только c5, c6)') in p['otkazy']


def test_pul_figma_c5_c6_zanyaty_zadacha_ostayotsya_gotovoj_bez_prosby_chuzhomu():
    p = raspr([Z('Z500', 3, figma=True), Z('Z502', 3)], [okno('a1', 3)])
    assert [(x['z']) for x in p['naznacheniya']] == ['Z502']      # обычная идёт дальше, фигма ждёт c5/c6
    assert any(z == 'Z500' for z, _ in p['otkazy'])


def test_pul_obychnaya_zadacha_bez_priznaka_idyot_lyubomu_kak_ranshe():
    p = raspr([Z('Z502', 3)], [okno('a1', 3), okno('c5')])
    assert len(p['naznacheniya']) == 1 and p['naznacheniya'][0]['z'] == 'Z502'


def test_pul_adres_c5_i_figma_tolko_c5():
    z = Z('Z510', 3, figma=True, tolko_okno='c5')
    assert raspr([z], [okno('c6'), okno('a1', 3)])['naznacheniya'] == []
    p = raspr([z], [okno('c6'), okno('c5')])
    assert [x['okno'] for x in p['naznacheniya']] == ['m1 work:remlab-c5']


def test_pul_adres_chuzhogo_okna_i_figma_nikomu():
    z = Z('Z511', 3, figma=True, tolko_okno='a10')
    assert raspr([z], [okno('a10', 3), okno('c5')])['naznacheniya'] == []
