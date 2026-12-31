"""Z180-ochered-s51 (p15; план Астры `T-20261231-ii-direktor/astra-2/otvet.md` § 1 P0 «освобождение стирает ожидание», § 7 пункт 4; доработка s48):
явная пометка ожидания (окно само сказало `zhdet Z "причина"`) сохраняется при `osvobodit` с ЛЮБОЙ причиной («лимит algor», «окно упало»), а не только с «жду …».
Задача с сохранённым ожиданием не выдаётся НИ ОДНИМ путём взятия — vzyat (прежнему и другому окну), vzyat_z, пул (vydacha_pula), `sdat --dalshe` (sdat_i_vzyat) —
до явного `razbudit` (ведущий/директор) или до срока «до ЧЧ:ММ» из причины. Событие-сигнал «petlya» (пишется на Z последнего освобождения) паузу не стирает.
Настоящая очередь (SQLite во временной папке) + настоящий пул."""
import datetime as _dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731


def _t(chas, minuta):
    return _dt.datetime(2026, 12, 31, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    monkeypatch.setattr(Q, 'vedushchie_okna', lambda: {'c1', 'r13'})
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'napr.txt').write_text('3\n', encoding='utf-8')
    return tmp_path


def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def obh(stroki, teper=None):
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zp = lambda m, k, v='': 0  # noqa: E731
    return VP.vydacha_pula_obhoda(stroki, VED7, {}, HOD_TIHIJ, zp, zv, {}, teper or _t(3, 40), suho=False)


def zad(c, z='Z400'):
    return c.execute('SELECT * FROM zadachi WHERE z=?', (z,)).fetchone()


def vzyata_s_zhdu(c, zhdu, z='Z400', kto='a1'):
    """Окно берёт Z и само ставит `zhdet Z "…"` (явная пометка ожидания)."""
    Q.dobavit(c, z, 3, kto='c2', prioritet=5, tekst=f'задача {z}')
    assert Q.vzyat(c, kto, napr=3)['z'] == z
    Q.zhdet(c, z, kto, zhdu)


def vse_puti_zakryty(c, z='Z400'):
    """Ни один путь взятия не отдаёт Z: прежнему окну, другому, по имени, через sdat --dalshe."""
    assert Q.vzyat(c, 'a1', napr=3) is None
    assert Q.vzyat(c, 'a2', napr=3) is None
    assert Q.vzyat_z(c, 'a2', z) is None
    Q.dobavit(c, 'Z999', 5, kto='c2', prioritet=5, tekst='чужое направление: чтобы у a3 было что сдавать')
    Q.vzyat(c, 'a3', napr=5)
    assert Q.sdat_i_vzyat(c, 'Z999', 'a3', 'готово', napr=3)['itog'] == 'pusto'      # следующая из направления 3 — только Z400, она на паузе
    assert zad(c, z)['sost'] == 'gotova'
    rows, osh = obh([okno_s(A(5)), okno_s(A(6))])
    assert osh is None and zad(c, z)['sost'] == 'gotova'


# ---- ожидание, названное самим окном, переживает любое освобождение -------------------------------------------------------------------------------------------------

def test_zhdet_prichina_perezhivaet_osvobodit_s_prichinoj_bez_zhdu():
    c = Q.otkryt()
    vzyata_s_zhdu(c, 'ответ r13 по схеме')      # внешней по словарю не считается — раньше терялась
    Q.osvobodit(c, 'Z400', 'c1', 'лимит algor')
    assert Q.pauza_prichina(c, zad(c)) == 'ответ r13 по схеме (освобождена: лимит algor)'
    assert Q.zhdet_srok(c, zad(c)).startswith('пауза: ответ r13 по схеме')
    vse_puti_zakryty(c)


def test_zhdet_prichina_perezhivaet_osvobodit_bez_prichiny():
    c = Q.otkryt()
    vzyata_s_zhdu(c, 'слово владельца ❓548')
    Q.osvobodit(c, 'Z400', 'c1')
    assert Q.pauza_prichina(c, zad(c)) == 'слово владельца ❓548'
    ev = c.execute("SELECT tekst FROM sobytiya WHERE z='Z400' AND dejstvie='osvobozhdena'").fetchone()['tekst']
    assert ev == 'была у a1; жду: слово владельца ❓548'
    vse_puti_zakryty(c)


def test_osvobodit_s_zhdu_v_nachale_ne_dvoit_prefiks():
    c = Q.otkryt()
    vzyata_s_zhdu(c, 'старое ожидание')
    Q.osvobodit(c, 'Z400', 'c1', 'жду: новое ожидание')
    assert Q.pauza_prichina(c, zad(c)) == 'новое ожидание'


def test_bez_zhdet_obychnoe_osvobozhdenie_kak_ranshe():
    c = Q.otkryt()
    Q.dobavit(c, 'Z400', 3, kto='c2', prioritet=5, tekst='т')
    Q.vzyat(c, 'a1', napr=3)
    Q.osvobodit(c, 'Z400', 'c1', 'лимит algor')      # окно «жду» не ставило
    assert Q.pauza_prichina(c, zad(c)) is None and Q.zhdet_srok(c, zad(c)) is None
    assert Q.vzyat(c, 'a2', napr=3)['z'] == 'Z400'


def test_snyatoe_zhdet_ne_derzhit():
    c = Q.otkryt()
    vzyata_s_zhdu(c, 'ждём стенд-про')
    Q.zhdet(c, 'Z400', 'a1', '')      # окно само сняло «жду» (пустая причина)
    Q.osvobodit(c, 'Z400', 'c1', 'окно упало')
    assert Q.pauza_prichina(c, zad(c)) is None
    assert Q.vzyat(c, 'a2', napr=3)['z'] == 'Z400'


def test_srok_iz_zhdet_derzhit_do_sroka_i_otpuskaet():
    c = Q.otkryt()
    Q.dobavit(c, 'Z400', 3, kto='c2', prioritet=5, tekst='т')
    Q.vzyat(c, 'a1', napr=3, teper=_t(3, 30))
    Q.zhdet(c, 'Z400', 'a1', 'жду фон до 04:10', teper=_t(3, 31))
    Q.osvobodit(c, 'Z400', 'c1', 'окно упало', teper=_t(3, 32))
    assert Q.vzyat(c, 'a2', napr=3, teper=_t(3, 50)) is None      # до срока — нет
    assert Q.vzyat(c, 'a2', napr=3, teper=_t(4, 20))['z'] == 'Z400'      # срок прошёл — как обычно


# ---- пробуждение — только явной командой ---------------------------------------------------------------------------------------------------------------------------

def test_razbudit_snimaet_i_zadacha_vydayotsya():
    c = Q.otkryt()
    vzyata_s_zhdu(c, 'ответ r13 по схеме')
    Q.osvobodit(c, 'Z400', 'c1', 'лимит algor')
    with pytest.raises(Q.OcheredError, match='ведущий направления или директор'):
        Q.razbudit(c, 'Z400', 'a5')
    assert Q.vzyat(c, 'a2', napr=3) is None
    Q.razbudit(c, 'Z400', 'c1', 'ответ получен')
    assert Q.vzyat(c, 'a2', napr=3)['z'] == 'Z400'


def test_posle_razbudit_novoe_osvobozhdenie_staroe_zhdu_ne_voskreshaet():
    c = Q.otkryt()
    vzyata_s_zhdu(c, 'ответ r13 по схеме')
    Q.osvobodit(c, 'Z400', 'c1', 'лимит algor')
    Q.razbudit(c, 'Z400', 'c1')
    assert Q.vzyat(c, 'a2', napr=3)['z'] == 'Z400'      # взяла: zhdet_prichina обнулена
    Q.osvobodit(c, 'Z400', 'c1', 'окно упало')
    assert Q.pauza_prichina(c, zad(c)) is None
    assert Q.vzyat(c, 'a3', napr=3)['z'] == 'Z400'


# ---- сигнал «petlya» паузу не стирает -------------------------------------------------------------------------------------------------------------------------------

def test_petlya_posle_osvobozhdeniya_ne_snimaet_pauzu():
    c = Q.otkryt()
    vzyata_s_zhdu(c, 'слово владельца')
    Q.osvobodit(c, 'Z400', 'c1', 'лимит algor')
    Q._log(c, int(_t(3, 40)), 'Z400', 3, 'a1', 'petlya', '3+ освобождений за 5 мин; пауза 10 мин')      # так обход помечает последнюю освобождённую Z окна
    c.commit()
    assert Q.pauza_prichina(c, zad(c)) == 'слово владельца (освобождена: лимит algor)'
    vse_puti_zakryty(c)


def test_petlya_posle_zhdu_v_prichine_tozhe_ne_snimaet():
    c = Q.otkryt()
    Q.dobavit(c, 'Z400', 3, kto='c2', prioritet=5, tekst='т')
    Q.vzyat(c, 'a1', napr=3)
    Q.osvobodit(c, 'Z400', 'c1', 'жду: нет входа админа')
    Q._log(c, int(_t(3, 41)), 'Z400', 3, 'a1', 'petlya', 'x')
    c.commit()
    assert Q.zhdet_srok(c, zad(c)) == 'пауза: нет входа админа'
    assert Q.vzyat(c, 'a2', napr=3) is None


def test_drugoe_sobytie_po_prezhnemu_konchaet_pauzu():
    c = Q.otkryt()
    vzyata_s_zhdu(c, 'слово владельца')
    Q.osvobodit(c, 'Z400', 'c1', 'лимит algor')
    Q._log(c, int(_t(3, 42)), 'Z400', 3, 'c1', 'razbudil', 'снято')
    c.commit()
    assert Q.pauza_prichina(c, zad(c)) is None


# ---- пул и CLI -----------------------------------------------------------------------------------------------------------------------------------------------------------

def test_pul_pishet_zhdyot_dlya_sohranyonnogo_ozhidaniya():
    c = Q.otkryt()
    vzyata_s_zhdu(c, 'ответ r13 по схеме')
    Q.osvobodit(c, 'Z400', 'c1', 'лимит algor')
    rows, osh = obh([okno_s(A(1)), okno_s(A(3))])
    assert osh is None and zad(c)['sost'] == 'gotova'
    assert 'ждёт: ответ r13 по схеме' in '\n'.join(str(r['itog']) for r in rows)


def test_cli_osvobodit_pokazyvaet_chto_zhdyot(capsys):
    c = Q.otkryt()
    vzyata_s_zhdu(c, 'вход админа')
    assert Q.main(['osvobodit', 'Z400', '--kto', 'c1', 'лимит algor']) == 0
    out = capsys.readouterr().out
    assert 'НЕ выдаётся' in out and 'вход админа' in out and 'razbudit Z400' in out
