"""Z180f2 (r14): команда «снять» в очереди рабочих (ochered_rabochih.snyat + CLI «snyat Z --kto K --prichina Т»).
Снимается ТОЛЬКО готовая (gotova); строка остаётся (sost='snyata') + событие (кто, причина, когда); причина обязательна; vzyat/zapas/spisok снятых не видят (spisok --sost snyata покажет);
dobavit той же Z после снятия — можно; zastoyalis не считает; гонка vzyat↔snyat — победитель один. Только tmp-база (OCHERED_DB)."""
import json
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def db_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def _c(*zadachi):
    c = Q.otkryt()
    for z, napr in zadachi:
        Q.dobavit(c, z, napr, kto='c2', tekst=f'суть {z}', teper=1000)
    return c


def test_snyat_gotovuyu_stroka_ostayotsya_i_est_sobytie():
    c = _c(('Z149-s1', 3), ('Z149-s2', 3))
    Q.snyat(c, 'Z149-s1', 'R13', 'ложная: план не принят', teper=2000)
    r = Q.spisok(c, sost='snyata')
    assert [x['z'] for x in r] == ['Z149-s1'] and r[0]['sost'] == 'snyata' and r[0]['shag_t'] == 2000 and r[0]['tekst'] == 'суть Z149-s1'      # строка не стёрта
    ev = [dict(x) for x in c.execute("SELECT * FROM sobytiya WHERE z='Z149-s1' ORDER BY id")]
    assert [e['dejstvie'] for e in ev] == ['dobavlena', 'snyata']
    assert ev[1]['kto'] == 'r13' and ev[1]['tekst'] == 'ложная: план не принят' and ev[1]['t'] == 2000 and ev[1]['napr'] == 3      # кто (нормализован), причина, когда


@pytest.mark.parametrize('prichina', ['', '   ', None])
def test_prichina_obyazatelna(prichina):
    c = _c(('Z1', 3))
    with pytest.raises(Q.OcheredError, match='prichina'):
        Q.snyat(c, 'Z1', 'r13', prichina)
    assert Q.spisok(c)[0]['sost'] == 'gotova' and not c.execute("SELECT 1 FROM sobytiya WHERE dejstvie='snyata'").fetchone()


def test_kto_obyazatelen():
    c = _c(('Z1', 3))
    with pytest.raises(Q.OcheredError, match='kto'):
        Q.snyat(c, 'Z1', '', 'причина')
    assert Q.spisok(c)[0]['sost'] == 'gotova'


def test_net_takoj_zadachi():
    with pytest.raises(Q.OcheredError, match='нет в очереди'):
        Q.snyat(_c(), 'Z404', 'r13', 'нет')


def test_ne_snimaetsya_vzyataya_sdannaya_prinyataya_vozvrashchennaya():
    c = _c(('Z1', 3), ('Z2', 3), ('Z3', 3), ('Z4', 3))
    Q.vzyat(c, 'a1', napr=3, teper=1100)      # Z1 — взята
    Q.vzyat(c, 'a2', napr=3, teper=1100)      # Z2 — взята и сдана
    Q.sdat(c, 'Z2', 'a2', 'коммит', teper=1200)
    Q.vzyat(c, 'a3', napr=3, teper=1100)      # Z3 — сдана и принята
    Q.sdat(c, 'Z3', 'a3', 'коммит', teper=1200)
    Q.prinyat(c, 'Z3', 'c1', teper=1300)
    Q.vzyat(c, 'a4', napr=3, teper=1100)      # Z4 — сдана и возвращена
    Q.sdat(c, 'Z4', 'a4', 'коммит', teper=1200)
    Q.vernut(c, 'Z4', 'c1', 'переделать', teper=1300)
    pered = {r['z']: (r['sost'], r['ispolnitel']) for r in Q.spisok(c)}
    assert pered == {'Z1': ('vzyata', 'a1'), 'Z2': ('na_priemke', 'a2'), 'Z3': ('prinyata', 'a3'), 'Z4': ('vozvrashchena', None)}
    for z, sost in (('Z1', 'vzyata'), ('Z2', 'na_priemke'), ('Z3', 'prinyata'), ('Z4', 'vozvrashchena')):
        with pytest.raises(Q.OcheredError, match=f'«{sost}».*не снимается, сначала osvobodit/vernut'):
            Q.snyat(c, z, 'r13', 'не надо')
    assert {r['z']: (r['sost'], r['ispolnitel']) for r in Q.spisok(c)} == pered      # ничего не изменилось
    assert not c.execute("SELECT 1 FROM sobytiya WHERE dejstvie='snyata'").fetchone()


def test_posle_osvobodit_snyat_mozhno():
    c = _c(('Z1', 3))
    Q.vzyat(c, 'a1', napr=3)
    with pytest.raises(Q.OcheredError):
        Q.snyat(c, 'Z1', 'r13', 'ложная')
    Q.osvobodit(c, 'Z1', 'r13', 'окно упало')
    Q.snyat(c, 'Z1', 'r13', 'ложная')
    assert Q.spisok(c, sost='snyata')[0]['z'] == 'Z1'


def test_povtorno_snyat_otkaz():
    c = _c(('Z1', 3))
    Q.snyat(c, 'Z1', 'r13', 'ложная')
    with pytest.raises(Q.OcheredError, match='уже снята'):
        Q.snyat(c, 'Z1', 'r13', 'ещё раз')
    assert c.execute("SELECT COUNT(*) FROM sobytiya WHERE dejstvie='snyata'").fetchone()[0] == 1


def test_vzyat_zapas_spisok_snyatyh_ne_vidyat():
    c = _c(('Z1', 3), ('Z2', 3), ('Z3', 4))
    Q.snyat(c, 'Z1', 'r13', 'ложная')
    assert [r['z'] for r in Q.spisok(c)] == ['Z2', 'Z3'] and [r['z'] for r in Q.spisok(c, napr=3)] == ['Z2']
    assert [r['z'] for r in Q.spisok(c, sost='snyata')] == ['Z1'] and [r['z'] for r in Q.spisok(c, snyatye=True)] == ['Z1', 'Z2', 'Z3']
    z = Q.zapas(c)
    assert z[3]['zapas'] == 1 and z[3]['gotova'] == 1 and 'snyata' not in z[3] and z[4]['zapas'] == 1
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z2'      # снятую не берут, даже самую приоритетную
    assert Q.vzyat(c, 'a2', napr=3) is None
    Q.snyat(c, 'Z3', 'r13', 'устарела')
    assert Q.vzyat(c, 'a3', napr=4) is None and Q.zapas(c)[4]['zapas'] == 0


def test_snyataya_pervaya_po_prioritetu_ne_blokiruet_ostalnyh():
    c = Q.otkryt()
    Q.dobavit(c, 'Z1', 3, prioritet=1)
    Q.dobavit(c, 'Z2', 3, prioritet=5)
    Q.snyat(c, 'Z1', 'r13', 'ложная')
    assert Q.vzyat(c, 'a1', napr=3)['z'] == 'Z2'


def test_zastoyalis_ne_schitaet_snyatyh():
    c = _c(('Z1', 3), ('Z2', 3))
    Q.vzyat(c, 'a1', napr=3, teper=1100)      # Z1 взята и стоит
    Q.snyat(c, 'Z2', 'r13', 'ложная', teper=1100)
    zs = Q.zastoyalis(c, minut=10, teper=1100 + 3600)
    assert [r['z'] for r in zs] == ['Z1']


def test_dobavit_toj_zhe_z_posle_snyatiya_novaya_zapis():
    c = _c(('Z1', 3))
    Q.snyat(c, 'Z1', 'r13', 'ложная', teper=2000)
    r = Q.dobavit(c, 'Z1', 5, kto='c2', prioritet=2, srok='09:00', tekst='новая суть', teper=3000)
    assert r['sost'] == 'gotova' and r['napr'] == 5 and r['prioritet'] == 2 and r['srok'] == '09:00' and r['tekst'] == 'новая суть' and r['sozd_t'] == 3000
    assert r['ispolnitel'] is None and r['rezultat'] is None and r['vozvrat'] is None and r['zhdet_prichina'] is None and r['shag'] == 'добавлена'
    assert [x['z'] for x in Q.spisok(c, napr=5)] == ['Z1'] and Q.spisok(c, sost='snyata') == [] and Q.spisok(c, napr=3) == []
    assert [e['dejstvie'] for e in map(dict, c.execute("SELECT dejstvie FROM sobytiya WHERE z='Z1' ORDER BY id"))] == ['dobavlena', 'snyata', 'dobavlena']      # журнал хранит всё
    assert c.execute("SELECT COUNT(*) FROM zadachi WHERE z='Z1'").fetchone()[0] == 1
    assert Q.vzyat(c, 'a1', napr=5)['z'] == 'Z1'      # и взять можно
    with pytest.raises(Q.OcheredError, match='уже есть'):
        Q.dobavit(c, 'Z1', 5)      # а взятую снова добавить нельзя, как раньше


def test_dobavit_dubl_zhivoj_po_prezhnemu_otkaz():
    c = _c(('Z1', 3))
    with pytest.raises(Q.OcheredError, match='уже есть'):
        Q.dobavit(c, 'Z1', 3)
    Q.snyat(c, 'Z1', 'r13', 'x')
    Q.dobavit(c, 'Z1', 3)
    with pytest.raises(Q.OcheredError, match='уже есть'):
        Q.dobavit(c, 'Z1', 3)      # после повторного добавления снова живая


def test_gonka_vzyat_i_snyat_pobeditel_odin(tmp_path, monkeypatch):
    for krug in range(25):
        monkeypatch.setenv('OCHERED_DB', str(tmp_path / f'gonka{krug}.sqlite'))      # у каждого круга своя база: задачи прошлых кругов не мешают
        c0 = _c((f'Z{krug + 1}', 3))
        res, bar = {}, threading.Barrier(2)

        def vzyat():
            c = Q.otkryt()
            bar.wait()
            res['vzyat'] = Q.vzyat(c, 'a1', napr=3)

        def snyat():
            c = Q.otkryt()
            bar.wait()
            try:
                Q.snyat(c, f'Z{krug + 1}', 'r13', 'ложная')
                res['snyat'] = True
            except Q.OcheredError as e:
                res['snyat'] = str(e)

        ts = [threading.Thread(target=vzyat), threading.Thread(target=snyat)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        st = Q.spisok(c0, snyatye=True)[0]
        if res['snyat'] is True:
            assert res['vzyat'] is None and st['sost'] == 'snyata' and st['ispolnitel'] is None
        else:
            assert res['vzyat'] and st['sost'] == 'vzyata' and st['ispolnitel'] == 'a1' and 'не снимается' in res['snyat']
        n = c0.execute("SELECT COUNT(*) FROM sobytiya WHERE dejstvie IN ('snyata','vzyata') AND z=?", (f'Z{krug + 1}',)).fetchone()[0]
        assert n == 1      # ровно одно из двух событий


def test_cli_snyat_i_spisok_sost(capsys):
    assert Q.main(['dobavit', 'Z149-s1', '3', '--kto', 'c7', '--tekst', 'ложная']) == 0
    assert Q.main(['dobavit', 'Z149-s2', '3', '--kto', 'c7']) == 0
    capsys.readouterr()
    assert Q.main(['snyat', 'Z149-s1', '--kto', 'r13']) == 4      # без причины
    assert 'prichina' in capsys.readouterr().out
    assert Q.main(['snyat', 'Z149-s1', '--prichina', 'ложная: план не принят']) == 4      # без --kto
    assert Q.main(['snyat', 'Z149-s1', '--kto', 'r13', '--prichina', 'ложная: план не принят']) == 0
    assert 'снята с очереди' in capsys.readouterr().out
    assert Q.main(['snyat', 'Z999', '--kto', 'r13', '--prichina', 'x']) == 4
    assert Q.main(['snyat']) == 2      # не хватает параметров
    capsys.readouterr()
    assert Q.main(['spisok']) == 0
    o = capsys.readouterr().out
    assert 'Z149-s2' in o and 'Z149-s1' not in o
    assert Q.main(['spisok', '--sost', 'snyata']) == 0
    o = capsys.readouterr().out
    assert 'Z149-s1' in o and 'Z149-s2' not in o and 'snyata' in o
    assert Q.main(['spisok', '--json']) == 0 and [r['z'] for r in json.loads(capsys.readouterr().out)] == ['Z149-s2']
    assert Q.main(['vzyat', '--kto', 'a1', '--napr', '3']) == 0 and 'Z149-s2' in capsys.readouterr().out
    assert Q.main(['vzyat', '--kto', 'a2', '--napr', '3']) == 3      # снятая не отдаётся
    assert Q.main(['snyat', 'Z149-s2', '--kto', 'r13', '--prichina', 'x']) == 4      # взятую — отказ
    assert 'не снимается' in capsys.readouterr().out
    assert Q.main(['zapas']) == 0 and 'направление 3: готово 0 · взято 1' in capsys.readouterr().out
