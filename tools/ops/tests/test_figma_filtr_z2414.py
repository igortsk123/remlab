"""Z2414: фильтр Фигмы в выдаче — задача «НУЖНА ФИГМА» / «для c5|c6» / приёмка такой основы выдаётся только окнам с Фигмой (все pakardev pN и common c5, c6; router и прочим common нельзя — поправка директора 14:51)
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
OTKAZ = 'нужна Фигма: окну router/common нельзя'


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

def test_okna_figma_pakardev_i_c5_c6():
    assert R.FIGMA_ZAPASNOJ == frozenset({'p3', 'p5', 'p13', 'p14', 'p16', 'p19', 'c5', 'c6'})      # Z2834: явный запасной список
    for k in ('remlab-c5', 'work:remlab-c6', 'p3', 'p5', 'p19', 'work:remlab-p13', 'rabochie:p3'):
        assert R.okno_figma(k), k
    for k in ('r3', 'r4', 'r5', 'r12', 'r13', 'r14', 'c1', 'c2', 'c3', 'c4', 'c7', 'a1', 'a10', 'pa1', 'x', '', None, 'p4', 'p6', 'p12', 'p1', 'p22', 'remlab-p12'):      # Z2834: p4 p6 p12 и остальные pakardev — без записи в Фигму
        assert not R.okno_figma(k), k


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
    u = R.razreshennye_okna(Z('Z1', 3, tolko_okno='a14'))
    assert u('a14') and not u('a1') and not u('c5')
    f = R.razreshennye_okna(Z('Z1', 3, figma=True))
    assert f('p3') and f('c5') and f('c6') and not f('r4') and not f('c1') and not f('a1')
    fa = R.razreshennye_okna(Z('Z1', 3, figma=True, tolko_okno='c5'))
    assert fa('c5') and not fa('c6') and not fa('p3') and not fa('r4')
    fx = R.razreshennye_okna(Z('Z1', 3, figma=True, tolko_okno='a10'))      # противоречие (адрес на окно без Фигмы) — никому
    assert not any(fx(k) for k in ('a10', 'c5', 'p3', 'r4'))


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
    assert Q.vzyat(c, 'r4', napr=3)['z'] == 'Z502'
    assert {x['z']: x['sost'] for x in Q.spisok(c, napr=3)}['Z500'] == 'gotova'


def test_vzyat_chuzhoe_okno_tolko_figma_otkaz_s_prichinoj():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить')
    with pytest.raises(Q.FigmaError) as e:
        Q.vzyat(c, 'r4', napr=3)
    assert OTKAZ in str(e.value) and 'Z500' in str(e.value)
    assert isinstance(e.value, Q.OcheredError)      # все вызывающие ловят OcheredError (обход, sdat --dalshe, пул)
    assert {x['z']: x['sost'] for x in Q.spisok(c)}['Z500'] == 'gotova'


@pytest.mark.parametrize('okno_', ['c5', 'c6', 'remlab-c5', 'p3', 'p5', 'remlab-p19'])
def test_vzyat_okno_figma_beryot_figma(okno_):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить')
    assert Q.vzyat(c, okno_, napr=3)['z'] == 'Z500'


def test_vzyat_bez_priznaka_kak_ranshe():
    c = Q.otkryt()
    Q.dobavit(c, 'Z502', 3, tekst='обычная, слово «Фигма» не признак')
    assert Q.vzyat(c, 'r4', napr=3)['z'] == 'Z502'


def test_vzyat_z_chuzhomu_okno_otkaz_i_zadacha_ostayotsya_gotovoj():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить')
    with pytest.raises(Q.FigmaError) as e:
        Q.vzyat_z(c, 'r4', 'Z500')
    assert OTKAZ in str(e.value)
    assert {x['z']: x['sost'] for x in Q.spisok(c)}['Z500'] == 'gotova'
    assert Q.vzyat_z(c, 'c6', 'Z500')['ispolnitel'] == 'c6'


def test_vzyat_z_common_bez_figmy_otkaz_pakardev_beryot():
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить')
    for kto in ('c1', 'c3', 'r13', 'r3'):
        with pytest.raises(Q.FigmaError):
            Q.vzyat_z(c, kto, 'Z500')
    assert Q.vzyat_z(c, 'p3', 'Z500')['ispolnitel'] == 'p3'


def test_vzyat_z_adres_c5_chuzhomu_r4_otkaz_c5_beryot():
    c = Q.otkryt()
    Q.dobavit(c, 'Z510', 3, tekst='для c5 · значки в экраны')
    with pytest.raises(Q.OcheredError):
        Q.vzyat_z(c, 'r4', 'Z510')
    assert Q.vzyat_z(c, 'c5', 'Z510')['ispolnitel'] == 'c5'


def test_vzyat_figma_adres_snyat_vse_ravno_ne_router():
    c = Q.otkryt()
    Q.dobavit(c, 'Z510', 3, tekst='для c5 · значки в экраны')
    Q.vzyat_z(c, 'c5', 'Z510')
    Q.osvobodit(c, 'Z510', 'c5', 'не успела')      # адрес «для c5» снят, но задача всё ещё «фигма»
    with pytest.raises(Q.FigmaError):
        Q.vzyat_z(c, 'r4', 'Z510')
    assert Q.vzyat_z(c, 'c6', 'Z510')['ispolnitel'] == 'c6'


# ── приёмка s5 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _dve_sdachi(c):
    Q.dobavit(c, 'Z500', 3, tekst='НУЖНА ФИГМА · залить')
    Q.dobavit(c, 'Z502', 3, tekst='обычная')
    Q.vzyat_z(c, 'c5', 'Z500')
    Q.vzyat_z(c, 'a2', 'Z502')
    Q.sdat(c, 'Z500', 'c5', 'готово')
    Q.sdat(c, 'Z502', 'a2', 'готово')


def test_priemka_s5_figma_osnovy_ne_router():
    c = Q.otkryt()
    _dve_sdachi(c)
    p = Q.priemka_vybrat(c, 'r4')      # r4 без Фигмы: видит только обычную сдачу
    assert p and p['z'] == 'Z502'
    assert Q.priemka_vybrat(c, 'r4', z='Z500') is None
    assert Q.priemka_vybrat(c, 'c1', z='Z500') is None
    assert Q.priemka_vybrat(c, 'c5', z='Z500') is None      # автор свою сдачу не проверяет


@pytest.mark.parametrize('kto', ['c6', 'p3'])
def test_priemka_s5_figma_osnovy_beryut_c6_i_pakardev(kto):
    c = Q.otkryt()
    _dve_sdachi(c)
    p = Q.priemka_vybrat(c, kto, z='Z500')
    assert p and p['z'] == 'Z500'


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


@pytest.mark.parametrize('svoj', ['c5', 'p3'])
def test_pul_figma_zadacha_okno_s_figmoj_a_ne_router(svoj):
    z = [Z('Z500', 3, figma=True)]
    p = raspr(z, [okno('r4', 3), okno(svoj)])
    assert [(x['z'], x['okno']) for x in p['naznacheniya']] == [('Z500', f'm1 work:remlab-{svoj}')]


def test_pul_figma_router_svoyo_okno_napravleniya_ne_poluchaet():
    p = raspr([Z('Z500', 3, figma=True)], [okno('r4', 3), okno('r5')])
    assert p['naznacheniya'] == []
    assert ('Z500', 'не выдаю: нужна Фигма (окну router/common нельзя)') in p['otkazy']


def test_pul_figma_common_bez_figmy_ne_poluchaet():
    assert raspr([Z('Z500', 3, figma=True)], [okno('c1'), okno('c3', 3)])['naznacheniya'] == []


def test_pul_figma_net_okon_s_figmoj_zadacha_ostayotsya_gotovoj():
    p = raspr([Z('Z500', 3, figma=True), Z('Z502', 3)], [okno('r4', 3)])
    assert [(x['z']) for x in p['naznacheniya']] == ['Z502']      # обычная идёт дальше, фигма ждёт окно с Фигмой
    assert any(z == 'Z500' for z, _ in p['otkazy'])


def test_pul_obychnaya_zadacha_bez_priznaka_idyot_lyubomu_kak_ranshe():
    p = raspr([Z('Z502', 3)], [okno('r4', 3), okno('c5')])
    assert len(p['naznacheniya']) == 1 and p['naznacheniya'][0]['z'] == 'Z502'


def test_pul_adres_c5_i_figma_tolko_c5():
    z = Z('Z510', 3, figma=True, tolko_okno='c5')
    assert raspr([z], [okno('c6'), okno('r4', 3)])['naznacheniya'] == []
    p = raspr([z], [okno('c6'), okno('c5')])
    assert [x['okno'] for x in p['naznacheniya']] == ['m1 work:remlab-c5']


def test_pul_adres_chuzhogo_okna_i_figma_nikomu():
    z = Z('Z511', 3, figma=True, tolko_okno='a10')
    assert raspr([z], [okno('a10', 3), okno('c5')])['naznacheniya'] == []
