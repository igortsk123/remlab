"""Z180-ochered-s15 (Astra по выдаче 30.12, §5): после sdat окно САМО сразу берёт следующую (sdat --dalshe = sdat + vzyat в одном вызове); результат очереди — «Z взята» / «очередь пуста» /
«отказ: причина» одной строкой для ХОД; автопинок без результата очереди повторяется (до 3 раз через 5 мин). Только временная база (OCHERED_DB), живая очередь не трогается."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
sys.path.insert(0, os.path.dirname(__file__))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import test_obhod_rabochie as T  # noqa: E402


@pytest.fixture(autouse=True)
def db_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def _sost(c, z):
    r = c.execute('SELECT sost, ispolnitel FROM zadachi WHERE z=?', (z,)).fetchone()
    return (r['sost'], r['ispolnitel'])


def test_sdat_i_srazu_vzyat_sleduyushchuyu():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 1, teper=1000)
    Q.dobavit(c, 'Z301', 1, tekst='вторая', srok='21:00', teper=1001)
    assert Q.vzyat(c, 'c7', napr=1, teper=1002)['z'] == 'Z300'
    o = Q.sdat_i_vzyat(c, 'Z300', 'c7', 'сделано', teper=1100)
    assert o['itog'] == 'vzyata' and o['zadacha']['z'] == 'Z301'
    assert _sost(c, 'Z300') == ('na_priemke', 'c7') and _sost(c, 'Z301') == ('vzyata', 'c7')
    assert o['stroka'] == 'c7 → ВЗЯЛ Z301 (напр 1) из очереди · срок 21:00'


def test_ochered_pusta_rezultat_ochered_pusta():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 1, teper=1000)
    Q.vzyat(c, 'c7', napr=1, teper=1002)
    o = Q.sdat_i_vzyat(c, 'Z300', 'c7', 'сделано', teper=1100)
    assert o['itog'] == 'pusto' and o['zadacha'] is None and 'очередь пуста (напр 1)' in o['stroka']
    assert _sost(c, 'Z300')[0] == 'na_priemke'      # сдача записана, брать нечего


def test_otkaz_nazyvaet_prichinu_sdacha_ostayotsya():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 1, teper=1000)
    Q.dobavit(c, 'Z301', 1, teper=1001)
    Q.vzyat(c, 'c7', napr=1, teper=1002)
    o = Q.sdat_i_vzyat(c, 'Z300', 'c7', 'сделано', napr='9', teper=1100)      # направления 9 нет
    assert o['itog'] == 'otkaz' and 'отказ очереди (напр 9):' in o['stroka'] and '--napr' in o['prichina']
    assert _sost(c, 'Z300')[0] == 'na_priemke' and _sost(c, 'Z301')[0] == 'gotova'      # сдано, следующая никому не выдана


def test_okno_s_aktivnoj_zadachej_otkaz_bez_dvojnogo_vzyat():
    c = Q.otkryt()
    for i, z in enumerate(('Z300', 'Z301', 'Z302')):
        Q.dobavit(c, z, 1, teper=1000 + i)
    Q.vzyat(c, 'c7', napr=1, teper=1010)
    o1 = Q.sdat_i_vzyat(c, 'Z300', 'c7', 'сделано', teper=1100)
    assert o1['zadacha']['z'] == 'Z301'
    with pytest.raises(Q.OcheredError):      # повторный вызов по той же Z: она уже сдана — ничего не берётся
        Q.sdat_i_vzyat(c, 'Z300', 'c7', 'ещё раз', teper=1101)
    assert _sost(c, 'Z302') == ('gotova', None)
    with pytest.raises(Q.UzheVzyataError):      # прямой vzyat при взятой тоже отказ (индекс окна)
        Q.vzyat(c, 'c7', napr=1, teper=1102)


def test_sdat_chuzhoj_zadachi_ne_beryot_sleduyushchuyu():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 1, teper=1000)
    Q.dobavit(c, 'Z301', 1, teper=1001)
    Q.vzyat(c, 'a3', napr=1, teper=1002)
    with pytest.raises(Q.OcheredError):
        Q.sdat_i_vzyat(c, 'Z300', 'c7', 'не моя', teper=1100)
    assert _sost(c, 'Z301') == ('gotova', None) and _sost(c, 'Z300') == ('vzyata', 'a3')


def test_cli_dalshe_i_kody_vozvrata(capsys):
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 1, teper=1000)
    Q.dobavit(c, 'Z301', 1, tekst='вторая', teper=1001)
    Q.vzyat(c, 'c7', napr=1, teper=1002)
    assert Q.main(['sdat', 'Z300', '--kto', 'c7', '--dalshe', '--napr', '1', 'сделано', 'всё']) == 0
    out = capsys.readouterr().out
    assert 'Z300: sdat — записано' in out and 'Z301' in out and 'строка в ХОД: c7 → ВЗЯЛ Z301' in out
    assert Q.main(['sdat', 'Z301', '--kto', 'c7', '--dalshe', '--napr', '1', 'готово']) == 3      # очередь пуста → 3, как у vzyat
    assert 'строка в ХОД: c7 → очередь пуста (напр 1)' in capsys.readouterr().out
    c2 = Q.otkryt()
    assert c2.execute("SELECT rezultat FROM zadachi WHERE z='Z300'").fetchone()[0] == 'сделано всё'      # текст результата не потерял слово --dalshe/--napr


def test_cli_dalshe_napr_po_umolchaniyu_ot_sdannoj_i_vzyat_pechataet_stroku(capsys):
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 2, teper=1000)
    Q.dobavit(c, 'Z301', 2, teper=1001)
    assert Q.main(['vzyat', '--kto', 'c7', '--napr', '2']) == 0
    assert 'строка в ХОД: c7 → ВЗЯЛ Z300 (напр 2)' in capsys.readouterr().out
    assert Q.main(['sdat', 'Z300', '--kto', 'c7', '--dalshe', 'готово']) == 0      # --napr нет: берём из направления сданной
    assert 'ВЗЯЛ Z301 (напр 2)' in capsys.readouterr().out
    assert Q.main(['sdat', 'Z301', '--kto', 'c7', '--dalshe', '--napr', '2', 'готово']) == 3
    capsys.readouterr()
    assert Q.main(['vzyat', '--kto', 'c7', '--napr', '2']) == 3
    assert 'строка в ХОД: c7 → очередь пуста (напр 2)' in capsys.readouterr().out


def test_tekst_pinka_trebuet_rezultat_ocheredi():
    for t in (O.PINOK_TEKST, O.VOPROS_TEKST):
        assert 'vzyat --kto' in t and '«принято, жду» результатом не считается' in t and 'очередь пуста' in t and 'отказ' in t
    assert '--dalshe' in O.PINOK_TEKST
    O.PINOK_TEKST.format(m=7)      # фигурных скобок в тексте нет


def test_tekst_vydachi_uchit_sdavat_s_dalshe():
    s = T.stroka(okno_='work:remlab-a8', mins=7, n='3', z='')
    t = O.tekst_vydachi(s, {'z': 'Z300', 'napr': 3, 'tekst': 'сделать', 'srok': '', 'vozvrat': ''})
    assert 'sdat Z300 --kto a8 --dalshe --napr 3' in t and 'строка в ХОД' in t and '\n' not in t


def test_pinok_bez_rezultata_ocheredi_povtoryaetsya_do_treh_raz():
    vyz, sprosili = [], []

    def zapusk(m, k, v):
        vyz.append((m, k))
        return 0

    def net_rezultata(s, t0):
        sprosili.append(t0)
        return False

    s = T.stroka(okno_='work:remlab-a8', mins=7, n='3', z='')
    sost = {}
    O.lestnica([s], T.VED7, {}, zapusk, 1e6, sost, est_rezultat=net_rezultata)
    assert len(vyz) == 1 and not sprosili      # первый пинок
    O.lestnica([s], T.VED7, {}, zapusk, 1e6 + 200, sost, est_rezultat=net_rezultata)
    assert len(vyz) == 1      # 5 мин ещё не прошло
    r = O.lestnica([s], T.VED7, {}, zapusk, 1e6 + 301, sost, est_rezultat=net_rezultata)
    assert len(vyz) == 2 and r[0]['okno'].startswith('повтор 2: нет результата очереди') and sprosili[-1] == 1e6
    O.lestnica([s], T.VED7, {}, zapusk, 1e6 + 602, sost, est_rezultat=net_rezultata)
    assert len(vyz) == 3
    O.lestnica([s], T.VED7, {}, zapusk, 1e6 + 903, sost, est_rezultat=net_rezultata)
    assert len(vyz) == 3      # потолок: 3 пинка за простой


def test_pinok_s_rezultatom_ocheredi_ili_bez_ocheredi_ne_povtoryaetsya():
    for est in (lambda s, t0: True, None):
        vyz = []
        s = T.stroka(okno_='work:remlab-a8', mins=7, n='3', z='')
        sost = {}
        for dt in (0, 301, 700):
            O.lestnica([s], T.VED7, {}, lambda m, k, v: vyz.append(m) or 0, 1e6 + dt, sost, est_rezultat=est)
        assert len(vyz) == 1


def test_rezultat_ocheredi_fn_chitaet_sobytiya_okna_i_nichego_ne_pishet():
    c = Q.otkryt()
    Q.dobavit(c, 'Z300', 1, teper=1000)
    est = O.rezultat_ocheredi_fn()
    s = T.stroka(okno_='work:remlab-c7', mins=7, n='1', z='')
    assert est(s, 900) is False      # у c7 в очереди ничего нет
    Q.vzyat(c, 'c7', napr=1, teper=1002)
    assert est(s, 900) is True and est(s, 1003) is False      # взяла после пинка — результат есть; взяла до пинка — не считается
    n = c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]
    est(s, 900)
    assert c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0] == n      # чтение ничего не пишет


def test_rezultat_ocheredi_fn_bez_ocheredi_none(monkeypatch):
    monkeypatch.delenv('OCHERED_DB')
    monkeypatch.setattr(Q, 'HOST', 'ne-router')
    assert O.rezultat_ocheredi_fn() is None
