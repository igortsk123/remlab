"""Z180-ochered-s7 (a16; план plan-n1 шаг 7, дыра 3 — перевод окна №7 → №2): заимствование окон кодом в tools/direktor/raspredelenie_okon.py.
Третий круг распределения: потребность (минимум + добавки) ограничивала число окон, а окна простаивали при готовой работе. Чужому окну — только с разрешением ведущего
(отметка «внешнее исполнение: да» в тексте задачи или направление в конфиге `vneshnee`); родное направление окна хранится отдельно (`bylo_napr`) и не меняется;
пересечение файлов с работой в ходе — отказ; ровно одна задача на окно; расчёт повторяем (идемпотентен)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import raspredelenie_okon as R  # noqa: E402

pytest.importorskip('yaml')

KONF = R.proverit_konfig({})
RES = R.razobrat_limity('m1       10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n')
OTM = 'внешнее исполнение: да'


def Z(z, n, tekst='', sost='gotova', kto=None, id_=None, prior=5):
    return dict(z=z, napr=n, prioritet=prior, sost=sost, ispolnitel=kto, id=id_ or abs(hash(z)) % 100000, sozd_t=id_ or 0, tekst=tekst)


def okno(i, n=None, mins=30):
    return dict(mashina='m1', okno=f'work:remlab-a{i}', vid='prostoj', minuty=mins, napravlenie=n)


def raspr(zs, okna, konf=KONF, **kw):
    return R.raspredelit(zs, okna, kw.pop('ved', {}), RES, konf, **kw)


def odinnadcat(tekst=OTM):
    return [Z(f'Z2-{i:02d}', 2, tekst, id_=100 + i) for i in range(11)]


# ── главный сценарий владельца: 11 готовых, 6 свободных окон других направлений ───────────────────────────────────────────────────────────

def test_11_gotovyh_6_svobodnyh_okon_s_otmetkoj_6_naznachenij_i_rodnoe_napravlenie_ne_menyaetsya():
    okna = [okno(i, n=str(n)) for i, n in zip(range(1, 7), (1, 3, 4, 5, 6, 7))]
    r = raspr(odinnadcat(), okna)
    assert len(r['naznacheniya']) == 6 and len({a['okno'] for a in r['naznacheniya']}) == 6 and len({a['z'] for a in r['naznacheniya']}) == 6
    assert all(a['napr'] == '2' for a in r['naznacheniya'])
    assert sorted(a['bylo_napr'] for a in r['naznacheniya']) == ['1', '3', '4', '5', '6', '7']      # родное хранится отдельно
    assert all(a['zaim'] for a in r['naznacheniya'])
    assert {a['raund'] for a in r['naznacheniya']} == {1, 3}      # два окна по минимуму, остальные четыре — третий круг


def test_okno_no7_beryot_zadachu_no2_odin_raz_i_vozvrashchaetsya_posle_sdachi():
    zs = odinnadcat()
    r1 = raspr(zs, [okno(7, n='7')])
    a = r1['naznacheniya'][0]
    assert (a['napr'], a['bylo_napr'], a['zaim']) == ('2', '7', True)
    zs = [dict(z, sost='vzyata', ispolnitel='a7') if z['z'] == a['z'] else z for z in zs]      # окно взяло задачу
    r2 = raspr(zs, [okno(7, n='7')])
    assert r2['naznacheniya'] == []      # занятое окно (у него взятая задача) вне пула — второй задачи не получает
    assert any('взятая' in p for _, p in r2['otsev'])
    zs = [dict(z, sost='prinyata') if z['z'] == a['z'] else z for z in zs]      # сдала и принята — окно свободно, родное направление то же
    r3 = raspr(zs, [okno(7, n='7')])
    assert r3['naznacheniya'][0]['bylo_napr'] == '7'


def test_bez_otmetki_vedushchego_chuzhoe_okno_krugom_tri_ne_beryot():
    okna = [okno(i, n=str(n)) for i, n in zip(range(1, 7), (1, 3, 4, 5, 6, 7))]
    r = raspr(odinnadcat(tekst=''), okna)
    assert {a['raund'] for a in r['naznacheniya']} == {1}      # только минимум 2 прежними правилами; круг 3 — нет
    assert len(r['naznacheniya']) == 2 and len(r['svobodno_ostalos']) == 4


def test_razreshenie_cherez_konfig_vneshnee_vmesto_otmetki():
    konf = R.proverit_konfig({'vneshnee': [2]})
    okna = [okno(i, n=str(n)) for i, n in zip(range(1, 7), (1, 3, 4, 5, 6, 7))]
    assert len(raspr(odinnadcat(tekst=''), okna, konf=konf)['naznacheniya']) == 6
    konf3 = R.proverit_konfig({'vneshnee': [3]})      # разрешение чужого направления не распространяется на №2
    assert len(raspr(odinnadcat(tekst=''), okna, konf=konf3)['naznacheniya']) == 2


@pytest.mark.parametrize('plokho', ['да', [9], ['x'], 5])
def test_konfig_vneshnee_plohoj_otvergaetsya(plokho):
    with pytest.raises(ValueError):
        R.proverit_konfig({'vneshnee': plokho})


def test_svoi_i_obshchie_okna_potolok_potrebnosti_krug_tri_ih_ne_beryot():
    zs = [Z(f'Z2-{i}', 2, OTM, id_=100 + i) for i in range(5)]
    r = raspr(zs, [okno(i, n='2') for i in range(1, 5)] + [okno(5, n=None)])      # потребность 2 — три окна остаются свободными, круг 3 их не трогает
    assert len(r['naznacheniya']) == 2 and {a['raund'] for a in r['naznacheniya']} == {1} and len(r['svobodno_ostalos']) == 3


# ── пересечение файлов ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_fajly_razbor_i_peresechenie():
    assert R.fajly_zadachi(dict(tekst='шаг · файлы: tools/a.py, lib/b/ · внешнее исполнение: да')) == {'tools/a.py', 'lib/b/'}
    assert R.fajly_zadachi(dict(tekst='без отметки')) == set()
    assert R.peresechenie_faylov({'lib/b/'}, {'lib/b/c.ts'}) and R.peresechenie_faylov({'a.py'}, {'a.py'})
    assert R.peresechenie_faylov({'lib/b/c.ts'}, {'lib/b/'})      # каталог во втором наборе
    assert not R.peresechenie_faylov({'lib/b'}, {'lib/bc.ts'}) and not R.peresechenie_faylov({'a.py'}, {'b.py'}) and not R.peresechenie_faylov(set(), {'a.py'})


def test_peresechenie_faylov_s_vzyatoj_zadachej_otkaz_chuzhomu_oknu_zadacha_ostayotsya_gotovoj():
    zs = [Z('Z2-v', 2, 'файлы: tools/x.py', sost='vzyata', kto='a9', id_=1),
          Z('Z2-a', 2, f'файлы: tools/x.py · {OTM}', id_=2),
          Z('Z2-b', 2, f'файлы: tools/y.py · {OTM}', id_=3)]
    r = raspr(zs, [okno(1, n='7')])
    assert [a['z'] for a in r['naznacheniya']] == ['Z2-b']      # a пересекается с взятой — чужому окну не отдана, берётся непересекающаяся
    assert ('Z2-a', 'пересечение файлов с задачей в работе — чужому окну не отдаю') in r['otkazy']


def test_peresechenie_mezhdu_dvumya_novymi_naznacheniyami_vtoroe_ne_vydaetsya():
    zs = [Z('Z2-a', 2, f'файлы: tools/x.py · {OTM}', id_=1), Z('Z2-b', 2, f'файлы: tools/x.py · {OTM}', id_=2)]
    r = raspr(zs, [okno(1, n='7'), okno(2, n='6')])
    assert len(r['naznacheniya']) == 1 and r['otkazy'][0][0] == 'Z2-b'


def test_svoyomu_oknu_peresechenie_ne_meshaet():
    zs = [Z('Z2-v', 2, 'файлы: tools/x.py', sost='vzyata', kto='a9', id_=1), Z('Z2-a', 2, 'файлы: tools/x.py', id_=2)]
    r = raspr(zs, [okno(1, n='2')])
    assert [a['z'] for a in r['naznacheniya']] == ['Z2-a'] and r['otkazy'] == []


# ── общие свойства ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_zadacha_ne_vydaetsya_dvazhdy_okno_tozhe_i_raschyot_povtoryaem():
    zs = odinnadcat()
    okna = [okno(i, n=str(1 + i % 7)) for i in range(1, 9)]
    r1, r2 = raspr(zs, okna), raspr(zs, okna)
    assert r1['naznacheniya'] == r2['naznacheniya']
    assert len({a['z'] for a in r1['naznacheniya']}) == len(r1['naznacheniya']) == len({a['okno'] for a in r1['naznacheniya']})


def test_krug_tri_snachala_napravlenie_gde_gotovyh_bolshe():
    zs = [Z(f'V{i}', n, '', sost='vzyata', kto=f'a{20 + i + 2 * n}', id_=i + 10 * n) for n in (2, 3) for i in (1, 2)]      # минимумы №2 и №3 закрыты взятыми
    zs += [Z('G2', 2, OTM, id_=300)] + [Z(f'G3-{i}', 3, OTM, id_=400 + i) for i in range(3)]
    r = raspr(zs, [okno(1, n='7')])
    assert [(a['napr'], a['raund']) for a in r['naznacheniya']] == [('3', 3)]


def test_okna_bez_gotovoj_raboty_krug_tri_nichego_ne_menyaet():
    r = raspr([], [okno(1, n='3'), okno(2)])
    assert r['naznacheniya'] == [] and len(r['svobodno_ostalos']) == 2


def test_okno_vedushchego_krugom_tri_ne_beryotsya():
    r = raspr(odinnadcat(), [okno(1, n='7'), okno(2, n='6')], ved={'7': ('m1', 'work:remlab-a1')})
    assert [a['okno'] for a in r['naznacheniya']] == ['m1 work:remlab-a2']


def test_svoya_sdannaya_priemka_ne_vydaetsya_toj_zhe_oknu_v_kruge_tri():
    zs = [dict(Z('Z2-p', 2, OTM, id_=1), ne_okno='a7'), Z('Z2-q', 2, OTM, id_=2)]
    r = raspr(zs, [okno(7, n='7')])
    assert [a['z'] for a in r['naznacheniya']] == ['Z2-q']


def test_pechat_pokazyvaet_vzyato_vzaimy_i_otkaz():
    zs = [Z('Z2-v', 2, 'файлы: t.py', sost='vzyata', kto='a9', id_=1), Z('Z2-a', 2, f'файлы: t.py · {OTM}', id_=2), Z('Z2-b', 2, f'файлы: u.py · {OTM}', id_=3)]
    r = raspr(zs, [okno(1, n='7')])
    out = []
    R.pechat(r, KONF, out.append)
    txt = '\n'.join(out)
    assert 'взято взаймы: родное 7' in txt and 'не отдаю чужому окну: Z2-a' in txt


def test_ne_ruhnut_stroki_bez_teksta_i_none():
    z = Z('Z2-n', 2, id_=1)
    z['tekst'] = None
    assert R.fajly_zadachi(z) == set() and R.vneshnee_razresheno(z, KONF) is False
    assert len(raspr([z], [okno(1, n='2')])['naznacheniya']) == 1
