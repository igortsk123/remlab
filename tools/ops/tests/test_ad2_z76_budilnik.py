"""Z76 (23.12, план советника п. 2): сторож будильника — budilnik.py. Всё внешнее (systemctl, база, режим, отправка) подставное: боевых файлов и systemd не трогаем.
Тревоги: нет таймера / не ходил >5 мин / ходит, но не пишет / проход упал / код не грузится; повтор раз в 30 мин; «исправлено» одной строкой; не дошло — повтор сразу."""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_dostavka import aktivnaya  # noqa: E402,F401  (пути к ad2)
import budilnik as B  # noqa: E402
import rabochie as R  # noqa: E402

NOW = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)


def unix(mn_nazad):
    return '@' + str(int((NOW - timedelta(minutes=mn_nazad)).timestamp()))


def systemctl(taymer=('loaded', 'active'), zapusk_nazad=1, result='success', kod='0'):
    def run(cmd, **kw):
        unit = cmd[cmd.index('show') + 1]
        if unit == B.TAYMER:
            out = f'LoadState={taymer[0]}\nActiveState={taymer[1]}\nUnitFileState=enabled\n'
        else:
            out = f'Result={result}\nExecMainStatus={kod}\nExecMainStartTimestamp={unix(zapusk_nazad) if zapusk_nazad is not None else ""}\n'
        return subprocess.CompletedProcess(cmd, 0, out, '')
    return run


def baza(tmp_path, opros_nazad=1):
    c = R.otkryt(str(tmp_path / 'rabochie.sqlite'))
    c.execute('DELETE FROM mashiny')
    if opros_nazad is not None:
        c.execute('INSERT OR REPLACE INTO mashiny VALUES(?,?,?,?)', ('router', (NOW - timedelta(minutes=opros_nazad)).isoformat(timespec='seconds'), 1, None))
    c.commit()
    c.close()
    return str(tmp_path / 'ad2.sqlite')


def sost(tmp_path, run, opros_nazad=1, rezhim='vkl'):
    return B.sostoyanie(NOW, run=run, baza=baza(tmp_path, opros_nazad), rezhim=rezhim)


def test_vsyo_zhivo_tiho(tmp_path):
    assert sost(tmp_path, systemctl()) == {}


def test_taymera_net_ili_ne_active(tmp_path):
    assert list(sost(tmp_path, systemctl(taymer=('not-found', 'inactive')))) == ['net_taymera']             # так 22.12 не стоял
    assert list(sost(tmp_path, systemctl(taymer=('loaded', 'inactive')))) == ['net_taymera']
    assert "включает директор" in sost(tmp_path, systemctl(taymer=('loaded', 'failed')))['net_taymera']


def test_ne_hodil_bolshe_5_min(tmp_path):
    assert sost(tmp_path, systemctl(zapusk_nazad=5)) == {}                                                   # ровно в пределах
    bad = sost(tmp_path, systemctl(zapusk_nazad=6))
    assert list(bad) == ['ne_hodil'] and '6 мин назад' in bad['ne_hodil']
    assert list(sost(tmp_path, systemctl(zapusk_nazad=None))) == ['ne_hodil']                                # запусков не было вообще


def test_hodit_no_ne_pishet(tmp_path):
    bad = sost(tmp_path, systemctl(), opros_nazad=9)
    assert list(bad) == ['ne_pishet'] and '9 мин назад' in bad['ne_pishet']
    assert list(sost(tmp_path, systemctl(), opros_nazad=None)) == ['ne_pishet']                              # пустая база


def test_sboj_prohoda(tmp_path):
    bad = sost(tmp_path, systemctl(result='exit-code', kod='1'))
    assert list(bad) == ['sboj_prohoda'] and 'exit-code' in bad['sboj_prohoda']


def test_rezhim_off_molchit(tmp_path):
    assert sost(tmp_path, systemctl(taymer=('not-found', 'inactive'), zapusk_nazad=None), rezhim='off') == {}


def test_kod_ne_gruzitsya(tmp_path, monkeypatch):
    def lomaetsya():
        raise SyntaxError('invalid syntax (rabochie.py, line 5)')
    monkeypatch.setattr(R, 'rezhim', lomaetsya)
    bad = B.sostoyanie(NOW, run=systemctl(), baza=str(tmp_path / 'ad2.sqlite'))
    assert list(bad) == ['kod_ne_gruzitsya'] and 'SyntaxError' in bad['kod_ne_gruzitsya']


def test_reshit_povtor_i_ispravleno():
    st = {}
    bad = dict(ne_hodil='последний запуск 7 мин назад')
    r1 = B.reshit(bad, st, NOW)
    assert len(r1) == 1 and r1[0][1].startswith('❗ таймер сторожа не ходил') and 'напоминание' not in r1[0][1]
    assert B.reshit(bad, st, NOW + timedelta(minutes=10)) == []                                              # молчим до срока
    r2 = B.reshit(bad, st, NOW + timedelta(minutes=31))
    assert len(r2) == 1 and 'напоминание' in r2[0][1]
    r3 = B.reshit({}, st, NOW + timedelta(minutes=33))
    assert r3 == [('ne_hodil', '✅ таймер сторожа не ходил — исправлено')] and st == {}
    assert B.reshit({}, st, NOW + timedelta(minutes=40)) == []                                               # второй раз «исправлено» не пишем


def test_main_otpravlyaet_i_ne_ronyaet_sostoyanie_pri_otkaze(tmp_path, capsys):
    otpravleno = []
    kw = dict(now=NOW, run=systemctl(zapusk_nazad=8), state=str(tmp_path / 'st.json'), baza=baza(tmp_path), rezhim='vkl')
    assert B.main([], otpr=lambda m: otpravleno.append(m) or '', **kw) == 0
    assert len(otpravleno) == 1 and 'таймер сторожа не ходил' in otpravleno[0] and otpravleno[0].startswith('[сторож будильника → директор]')
    assert json.load(open(tmp_path / 'st.json')).keys() == {'ne_hodil'}
    assert B.main([], otpr=lambda m: otpravleno.append(m) or '', **dict(kw, now=NOW + timedelta(minutes=2))) == 0 and len(otpravleno) == 1   # повтора нет
    os.remove(tmp_path / 'st.json')
    assert B.main([], otpr=lambda m: 'окно директора не найдено', **kw) == 1                                  # не дошло — код 1 и не помечено «сказано»
    assert json.load(open(tmp_path / 'st.json')) == {}
    assert 'директору не вставлено' in capsys.readouterr().err


def test_main_proba_nichego_ne_pishet_i_ne_shlet(tmp_path):
    kw = dict(now=NOW, run=systemctl(zapusk_nazad=8), state=str(tmp_path / 'st.json'), baza=baza(tmp_path), rezhim='vkl')
    assert B.main(['--proba'], otpr=lambda m: (_ for _ in ()).throw(AssertionError('отправка в пробе')), **kw) == 0
    assert not os.path.exists(tmp_path / 'st.json')


def test_vremya_formaty():
    assert B.vremya('@1798027200') == datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
    assert B.vremya('Wed 2026-12-23 12:00:00 UTC') == NOW
    assert B.vremya('') is None and B.vremya('n/a') is None and B.vremya('мусор') is None
