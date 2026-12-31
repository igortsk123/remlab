"""Z180-ochered-s46b (c7): (1) prinyat основной задачи сам закрывает её «<Z>-priemka*»; (2) разовая уборка висящих приёмок (uborka-priemok: --suho по умолчанию, --primenit только со словом директора и копией базы).
Только tmp-база (OCHERED_DB): боевая очередь не трогается."""
import glob
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def db_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def _osnova(c, z, sdana=True, kto='a1'):
    Q.dobavit(c, z, 1, kto='c2', tekst=f'суть {z}', teper=1000)
    if sdana:
        Q.vzyat_z(c, kto, z, teper=1100)
        Q.sdat(c, z, kto, 'сделано', teper=1200)


def _priemka(c, osn, sufiks='-priemka', sost='na_priemke', rezultat='PASS: ок', kto='b2', avtor='obhod', tekst=None):
    """Задача приёмки обхода «<osn>-priemka»: gotova | vzyata | na_priemke (сдана окном kto)."""
    z = osn + sufiks
    Q.dobavit(c, z, 1, kto=avtor, tekst=tekst if tekst is not None else f'[приёмка] принять {osn}', teper=1300)
    if sost in ('vzyata', 'na_priemke'):
        Q.vzyat_z(c, kto, z, teper=1400)
    if sost == 'na_priemke':
        Q.sdat(c, z, kto, rezultat, teper=1500)
    return z


def _sost(c, z):
    return c.execute('SELECT sost FROM zadachi WHERE z=?', (z,)).fetchone()['sost']


def _snimok(c):
    return ([tuple(r) for r in c.execute('SELECT z, sost, shag, ispolnitel FROM zadachi ORDER BY z')], c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0])


# ---- (1) prinyat закрывает приёмку ------------------------------------------------------------------------------------------------------------------------------------

def test_prinyat_zakryvaet_sdannuyu_priemku():
    c = Q.otkryt()
    _osnova(c, 'Z1')
    pz = _priemka(c, 'Z1')
    r = Q.prinyat(c, 'Z1', 'c1', teper=2000)
    assert r == [dict(z=pz, itog='prinyata')]
    assert _sost(c, 'Z1') == 'prinyata' and _sost(c, pz) == 'prinyata'
    ev = [dict(x) for x in c.execute('SELECT * FROM sobytiya WHERE z=? ORDER BY id', (pz,))]
    assert ev[-1]['dejstvie'] == 'priemka-zakryta' and ev[-1]['kto'] == 'avto-priemka' and ev[-1]['t'] == 2000 and 'основа Z1 принята' in ev[-1]['tekst']
    assert c.execute("SELECT COUNT(*) FROM sobytiya WHERE dejstvie='prinyata'").fetchone()[0] == 1      # счётчик «принято» считает только основную работу


def test_prinyat_nenachatuyu_priemku_ostavlyaet_obhodu():
    c = Q.otkryt()
    _osnova(c, 'Z1')
    pz = _priemka(c, 'Z1', sost='gotova')
    assert Q.prinyat(c, 'Z1', 'c1', teper=2000) == []      # неначатую снимает обход (priemka_zadachami), не prinyat
    assert _sost(c, pz) == 'gotova'


def test_prinyat_vzyatuyu_priemku_ne_trogaet():
    c = Q.otkryt()
    _osnova(c, 'Z1')
    pz = _priemka(c, 'Z1', sost='vzyata')
    assert Q.prinyat(c, 'Z1', 'c1', teper=2000) == []
    assert _sost(c, pz) == 'vzyata'


def test_prinyat_chuzhuyu_priemku_ne_trogaet():
    """Основа B не принята — её приёмка остаётся; имя «Z11-priemka» не цепляется за основу Z1; задача без признака приёмки (не обход, нет «[приёмка]») не закрывается."""
    c = Q.otkryt()
    for z in ('Z1', 'Z11', 'Z2'):
        _osnova(c, z)
    p11, p2 = _priemka(c, 'Z11'), _priemka(c, 'Z2')
    ne_priemka = _priemka(c, 'Z1', sufiks='-priemka7', avtor='c2', tekst='обычная работа с похожим именем')
    assert Q.prinyat(c, 'Z1', 'c1', teper=2000) == []
    assert (_sost(c, p11), _sost(c, p2), _sost(c, ne_priemka)) == ('na_priemke',) * 3


def test_prinyat_priemka_s_nomerom_i_ruchnaya():
    c = Q.otkryt()
    _osnova(c, 'Z1')
    p2 = _priemka(c, 'Z1', sufiks='-priemka2')
    ruch = _priemka(c, 'Z1', sufiks='-priemka3', avtor='r13', tekst='[приёмка] Z1 вручную')
    r = Q.prinyat(c, 'Z1', 'c1', teper=2000)
    assert sorted(x['z'] for x in r) == sorted([p2, ruch]) and _sost(c, p2) == _sost(c, ruch) == 'prinyata'


def test_prinyat_cli_pechataet_stroki_v_hod(capsys):
    c = Q.otkryt()
    _osnova(c, 'Z1')
    pz = _priemka(c, 'Z1')
    assert Q.main(['prinyat', 'Z1', '--kto', 'c1']) == 0
    out = capsys.readouterr().out
    assert 'Z1: prinyat — записано' in out
    assert f'строка в ХОД: c1 → {pz} закрыта кодом (принята): основа Z1 принята' in out


def test_prinyat_bez_priemok_pechataet_tolko_zapisano(capsys):
    c = Q.otkryt()
    _osnova(c, 'Z1')
    assert Q.main(['prinyat', 'Z1', '--kto', 'c1']) == 0
    assert 'строка в ХОД' not in capsys.readouterr().out


# ---- (2) уборка ------------------------------------------------------------------------------------------------------------------------------------------------------

def _zavisshie(c):
    """Z10 (PASS), Z20 (CR), Z30 (без вердикта): основа принята мимо prinyat-кода (старый путь), приёмка висит; Z40 — основа не принята; Z50 — приёмка взята."""
    pz = {}
    for z, rez in (('Z10', 'PASS: ок'), ('Z20', 'CHANGES REQUIRED: дефект'), ('Z30', 'готово, смотри отчёт')):
        _osnova(c, z)
        pz[z] = _priemka(c, z, rezultat=rez)
        c.execute("UPDATE zadachi SET sost='prinyata' WHERE z=?", (z,))      # как до s46b: основа принята без закрытия приёмки
        c.execute("INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (3000, ?, 1, 'c1', 'prinyata', '')", (z,))
    _osnova(c, 'Z40')
    pz['Z40'] = _priemka(c, 'Z40')
    _osnova(c, 'Z50')
    c.execute("UPDATE zadachi SET sost='prinyata' WHERE z='Z50'")
    pz['Z50'] = _priemka(c, 'Z50', sost='vzyata')
    return pz


def test_uborka_spisok_polya_i_otbor():
    c = Q.otkryt()
    pz = _zavisshie(c)
    sp = {x['osnova']: x for x in Q.uborka_spisok(c)}
    assert sorted(sp) == ['Z10', 'Z20', 'Z30']      # Z40 (основа не принята) и Z50 (приёмка взята) не в списке
    assert sp['Z10'] == dict(priemka=pz['Z10'], osnova='Z10', kem='c1', kogda=3000, verdikt='PASS')
    assert sp['Z20']['verdikt'] == 'CR' and sp['Z30']['verdikt'] == ''


def test_verdikt_iz_proverki_osnovy():
    c = Q.otkryt()
    _osnova(c, 'Z10')
    _priemka(c, 'Z10', rezultat='без вердикта в тексте')
    c.execute("UPDATE zadachi SET sost='prinyata' WHERE z='Z10'")
    c.execute("INSERT INTO priemka_proverka (z, versiya, proveryayushchij, vzyata_t, priznak_t, status, zakryta_t, verdikt) VALUES ('Z10', 1, 'b3', 1, 1, 'zakryta', 2, ?)",
              (json.dumps(dict(itog='CHANGES', sha='abc1234', punkty={}, prichina='x')),))
    assert Q.uborka_spisok(c)[0]['verdikt'] == 'CR'


def test_suho_nichego_ne_menyaet_i_pishet_fajl(tmp_path, capsys):
    c = Q.otkryt()
    _zavisshie(c)
    do = _snimok(c)
    f = tmp_path / 'spisok.tsv'
    assert Q.main(['uborka-priemok', '--fajl', str(f)]) == 0
    out = capsys.readouterr().out
    assert 'висящих приёмок: 3 из' in out and 'PASS 1 · CR 1 · без вердикта 1' in out and 'сухо: ничего не менялось' in out
    rows = f.read_text(encoding='utf-8').splitlines()
    assert rows[0] == 'priemka\tosnova\tkem_prinyata\tkogda_prinyata\tverdikt' and len(rows) == 4
    assert sorted(r.split('\t')[1] for r in rows[1:]) == ['Z10', 'Z20', 'Z30'] and all(r.split('\t')[2] == 'c1' for r in rows[1:])
    assert _snimok(c) == do and not glob.glob(str(tmp_path / 'o.sqlite.bak-*'))      # состояние и журнал те же, копии базы нет


def test_primenit_bez_slova_otkaz():
    c = Q.otkryt()
    _zavisshie(c)
    do = _snimok(c)
    assert Q.main(['uborka-priemok', '--primenit']) == 4
    with pytest.raises(Q.OcheredError, match='слов'):
        Q.uborka_primenit(c, '  ')
    assert _snimok(c) == do and not glob.glob(os.environ['OCHERED_DB'] + '.bak-*')


def test_primenit_kopiya_zakryvaet_bez_cr(tmp_path):
    c = Q.otkryt()
    pz = _zavisshie(c)
    zadach = c.execute('SELECT COUNT(*) FROM zadachi').fetchone()[0]
    o = Q.uborka_primenit(c, 'директор 11:00: чистить', teper=5000)
    assert o['zakryto'] == 2 and o['propusheno_cr'] == 1 and sorted(o['spisok_zakrytyh']) == sorted([pz['Z10'], pz['Z30']])
    assert (_sost(c, pz['Z10']), _sost(c, pz['Z30']), _sost(c, pz['Z20']), _sost(c, pz['Z40']), _sost(c, pz['Z50'])) == ('prinyata', 'prinyata', 'na_priemke', 'na_priemke', 'vzyata')
    assert c.execute('SELECT COUNT(*) FROM zadachi').fetchone()[0] == zadach      # ничего не удалено
    ev = c.execute("SELECT kto, tekst FROM sobytiya WHERE dejstvie='priemka-zakryta' AND z=?", (pz['Z10'],)).fetchone()
    assert ev['kto'] == 'uborka-s46b' and 'слово директора: директор 11:00: чистить' in ev['tekst'] and 'Z10' in ev['tekst']
    kop = glob.glob(os.environ['OCHERED_DB'] + '.bak-*-s46b')      # копия базы рядом: ДО смены состояния (приёмки ещё na_priemke), все задачи на месте
    assert kop == [o['kopiya']]
    k = sqlite3.connect(kop[0])
    assert k.execute("SELECT sost FROM zadachi WHERE z=?", (pz['Z10'],)).fetchone()[0] == 'na_priemke' and k.execute('SELECT COUNT(*) FROM zadachi').fetchone()[0] == zadach
    k.close()
    assert Q.uborka_primenit(c, 'ещё раз', teper=5001)['zakryto'] == 0      # повтор ничего не меняет


def test_primenit_s_cr_zakryvaet_i_cr():
    c = Q.otkryt()
    pz = _zavisshie(c)
    assert Q.uborka_primenit(c, 'директор: и CR', s_cr=True)['zakryto'] == 3 and _sost(c, pz['Z20']) == 'prinyata'


def test_primenit_cli_pechataet_chislo_i_hod(capsys):
    c = Q.otkryt()
    _zavisshie(c)
    assert Q.main(['uborka-priemok', '--primenit', '--slovo', 'директор разрешил', '--kto', 'c7']) == 0
    out = capsys.readouterr().out
    assert 'применено: закрыто 2 · CR пропущено 1' in out and 'на приёмке осталось: 3' in out and 'строка в ХОД: c7 → уборка висящих приёмок применена: закрыто 2' in out


def test_net_kopii_net_uborki(monkeypatch):
    """Копия базы не сделалась → состояние не меняется."""
    c = Q.otkryt()
    _zavisshie(c)
    do = _snimok(c)

    def plokho(c, teper=None):
        raise Q.OcheredError('копия базы не сделана')
    monkeypatch.setattr(Q, 'rezerv_bazy', plokho)
    with pytest.raises(Q.OcheredError, match='копия'):
        Q.uborka_primenit(c, 'слово')
    assert _snimok(c) == do


def test_primenit_perechityvaet_sostoyanie_ustarevshij_spisok(monkeypatch):
    """Список устарел (основа вернулась из prinyata / приёмка уже не на приёмке) — применение перечитывает состояние и не закрывает."""
    c = Q.otkryt()
    pz = _zavisshie(c)
    monkeypatch.setattr(Q, "uborka_spisok", lambda c: [dict(priemka=pz["Z40"], osnova="Z40", kem="c1", kogda=1, verdikt="PASS"), dict(priemka=pz["Z50"], osnova="Z50", kem="c1", kogda=1, verdikt="PASS")])
    assert Q.uborka_primenit(c, "слово")["zakryto"] == 0 and _sost(c, pz["Z40"]) == "na_priemke" and _sost(c, pz["Z50"]) == "vzyata"


def test_priemka_priemki_zakryvaetsya_tolko_vmeste_s_zakrytoj_priemkoj():
    c = Q.otkryt()
    _osnova(c, "Z1")
    p1 = _priemka(c, "Z1")
    pp = _priemka(c, "Z1-priemka", sufiks="-priemka", kto="b3")
    assert [x["z"] for x in Q.prinyat(c, "Z1", "c1", teper=2000)] == [p1, pp] and _sost(c, p1) == _sost(c, pp) == "prinyata"


def test_priemka_priemki_ne_trogaem_poka_priemka_zhiva():
    c = Q.otkryt()
    _osnova(c, "Z1")
    p1 = _priemka(c, "Z1", sost="vzyata")
    pp = _priemka(c, "Z1-priemka", sufiks="-priemka", kto="b3")
    assert Q.prinyat(c, "Z1", "c1", teper=2000) == [] and _sost(c, p1) == "vzyata" and _sost(c, pp) == "na_priemke"
