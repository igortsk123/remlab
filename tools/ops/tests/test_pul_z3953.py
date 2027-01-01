"""Z3953 (p4, напр. 1; решение Астры 01.01 08:50, расширение Z3913): три правила пула и очереди.
(1) АТОМАРНЫЙ предел 3 взятых на окно: проверка и запись — одна транзакция BEGIN IMMEDIATE (vzyat, vzyat_z); гонка НАСТОЯЩИХ процессов (у каждого своё соединение) на последний слот окна — ровно один получает,
    остальные отказ; окно не получает 4-ю, даже если взятая сразу помечается «жду» (предел считает и ждущие).
(2) CHANGES (vernut) открывает НОВУЮ попытку: прошлые «я освободила» (s20, 60 мин) и запрет пары окно+Z после недоставки (s21, 15 мин) на возвращённую задачу не действуют.
(3) Нет свободных окон — ожидание: отказ очереди по состоянию окна (занято, пауза, пропуск) и круги без назначений в «круг без выдач» не идут, пул не выключается; настоящий сбой по-прежнему выключает.
База очереди — SQLite во временной папке, журнал пула настоящий; подставные только ssh/tmux и время."""
import json
import multiprocessing
import os
import sqlite3
import sys
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import priemka_zadachami as PZ  # noqa: E402
import pul_merilo as PM  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

CTX = multiprocessing.get_context('fork')      # как в test_ochered_atomic: на 3.14 по умолчанию forkserver, цели тестов там не picklable
VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731
ZHDU = 'нужен ответ коллеги'      # внутреннее ожидание: в предел входит (внешнее — стенд, слово директора, срок — нет)


def _t(chas, minuta, sek=0):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(2027, 1, 1, chas, minuta, sek, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'napr.txt').write_text('3\n', encoding='utf-8')
    return tmp_path


def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def obh(stroki, teper=None, rc=0, sost=None):
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zp = lambda m, k, v='': rc  # noqa: E731
    return VP.vydacha_pula_obhoda(stroki, VED7, {}, HOD_TIHIJ, zp, zv, {} if sost is None else sost, teper or _t(3, 40))


def dobavit(c, z, napr=3):
    Q.dobavit(c, z, napr, kto='c2', prioritet=5, tekst=f'задача {z}', teper=_t(3, 0))


def zhdut(c, okno, n):
    """Окно держит n взятых «жду» (чужое направление — потребность своего не закрывается, как в тесте Z3913)."""
    for i in range(n):
        z = f'Z61{i}{okno}'
        Q.dobavit(c, z, 5, kto='dir', prioritet=3, teper=_t(3, 0))
        Q.vzyat_z(c, okno, z, teper=_t(3, 5))
        Q.zhdet(c, z, okno, ZHDU, teper=_t(3, 6))


def zhurnal(mir):
    p = mir / 'pul-zhurnal.jsonl'
    return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


def pul(mir):
    return (mir / 'pul.txt').read_text(encoding='utf-8').strip()


def oshibka(e):
    def f(*a, **k):
        raise e
    return f


def vzyato(c, okno):
    return [z for z, _zh in Q.vzyato_okna(c, okno)]


# ───────────── (1) атомарный предел: гонки настоящих процессов ─────────────
def _p_gonka(put, sposob, kto, z, bar, out):
    """Один процесс: ждёт барьер, берёт задачу (vzyat_z по имени или vzyat «первую готовую»); взял — сразу помечает «жду» (так окно освобождает слот активной); на «есть активная» повторяет,
    пока не взял или не получил отказ по пределу. В out — (результат, Z)."""
    c = Q.otkryt(put)
    bar.wait(30)
    T = _t(3, 10)
    for _ in range(300):
        try:
            r = Q.vzyat_z(c, kto, z, teper=T) if sposob == 'z' else Q.vzyat(c, kto, napr=3, teper=T)
        except Q.PredelVzyatyhError:
            out.put(('predel', z))
            return
        except Q.UzheVzyataError:
            time.sleep(0.01)      # у окна ещё активная (соседний процесс её не успел пометить «жду») — повтор
            continue
        except Q.OcheredError as e:
            out.put(('otkaz:' + type(e).__name__, z))
            return
        if not r:
            out.put(('net', z))
            return
        Q.zhdet(c, r['z'], kto, ZHDU, teper=T + 1)
        out.put(('vzyala', r['z']))
        return
    out.put(('zavisla', z))


def _gonka(sposob, zadachi, vzyatyh_ranshe=2):
    c = Q.otkryt()
    zhdut(c, 'a1', vzyatyh_ranshe)
    for z in zadachi:
        dobavit(c, z)
    bar = CTX.Barrier(len(zadachi))
    out = CTX.Queue()
    ps = [CTX.Process(target=_p_gonka, args=(os.environ['OCHERED_DB'], sposob, 'a1', z, bar, out)) for z in zadachi]
    for p in ps:
        p.start()
    res = [out.get(timeout=60) for _ in ps]
    for p in ps:
        p.join(30)
        assert p.exitcode == 0
    return c, res


def test_gonka_vzyat_z_na_posledniy_slot_odno_poluchaet_drugoe_otkaz():
    c, res = _gonka('z', ['Z400', 'Z401'])
    assert sorted(r[0] for r in res) == ['predel', 'vzyala'], res
    assert len(vzyato(c, 'a1')) == Q.VZYATO_PREDEL_OKNA      # ровно предел, не 4


def test_gonka_troih_vzyat_z_odin_slot_ne_chetvertaya():
    c, res = _gonka('z', ['Z400', 'Z401', 'Z402'])
    assert sorted(r[0] for r in res) == ['predel', 'predel', 'vzyala'], res
    assert len(vzyato(c, 'a1')) == Q.VZYATO_PREDEL_OKNA


def test_gonka_vzyat_pervaya_gotovaya_odin_slot_ne_chetvertaya():
    c, res = _gonka('vzyat', ['Z400', 'Z401', 'Z402'])
    assert sorted(r[0] for r in res) == ['predel', 'predel', 'vzyala'], res
    assert len(vzyato(c, 'a1')) == Q.VZYATO_PREDEL_OKNA


def test_gonka_oknu_na_predele_nikto_ne_beryot():
    c, res = _gonka('z', ['Z400', 'Z401'], vzyatyh_ranshe=Q.VZYATO_PREDEL_OKNA)
    assert [r[0] for r in res] == ['predel', 'predel'], res
    assert len(vzyato(c, 'a1')) == Q.VZYATO_PREDEL_OKNA


def test_gonka_dvuh_okon_na_svoyom_slote_kazhdoe_poluchaet_po_odnoj():      # контроль: предел — на окно, а не на всю очередь
    c = Q.otkryt()
    zhdut(c, 'a1', 2)
    zhdut(c, 'a3', 2)
    dobavit(c, 'Z400')
    dobavit(c, 'Z401')
    bar = CTX.Barrier(2)
    out = CTX.Queue()
    ps = [CTX.Process(target=_p_gonka, args=(os.environ['OCHERED_DB'], 'z', k, z, bar, out)) for k, z in (('a1', 'Z400'), ('a3', 'Z401'))]
    for p in ps:
        p.start()
    res = [out.get(timeout=60) for _ in ps]
    for p in ps:
        p.join(30)
    assert sorted(r[0] for r in res) == ['vzyala', 'vzyala'], res
    assert len(vzyato(c, 'a1')) == 3 and len(vzyato(c, 'a3')) == 3


# ───────────── (2) CHANGES (vernut) — новая попытка ─────────────
def vernut_avtoru(c, z='Z500', okno='a1'):
    """okno берёт z, сама освобождает (s20: 60 мин не берёт), берёт по имени и сдаёт; a2 возвращает (CHANGES)."""
    dobavit(c, z)
    Q.vzyat_z(c, okno, z, teper=_t(3, 1))
    Q.osvobodit(c, z, okno, 'не моя', teper=_t(3, 2))
    Q.vzyat_z(c, okno, z, teper=_t(3, 3))
    Q.sdat(c, z, okno, 'готово', teper=_t(3, 5))
    Q.vernut(c, z, 'a2', 'замечание приёмки', teper=_t(3, 10))


def test_vernut_otkryvaet_novuyu_popytku_nomer_i_nachalo():
    c = Q.otkryt()
    dobavit(c, 'Z500')
    assert Q.nomer_popytki(c, 'Z500') == 1 and Q.nachalo_popytki(c, 'Z500') == 0
    Q.vzyat_z(c, 'a1', 'Z500', teper=_t(3, 1))
    Q.sdat(c, 'Z500', 'a1', 'готово', teper=_t(3, 5))
    Q.vernut(c, 'Z500', 'a2', 'замечание', teper=_t(3, 10))
    n1 = Q.nachalo_popytki(c, 'Z500')
    assert Q.nomer_popytki(c, 'Z500') == 2 and n1 > 0
    Q.vzyat_z(c, 'a1', 'Z500', teper=_t(3, 12))
    Q.sdat(c, 'Z500', 'a1', 'доработала', teper=_t(3, 15))
    Q.vernut(c, 'Z500', 'a2', 'ещё замечание', teper=_t(3, 20))
    assert Q.nomer_popytki(c, 'Z500') == 3 and Q.nachalo_popytki(c, 'Z500') > n1


def test_vernutaya_avtoru_beryotsya_hotya_okno_samo_osvobodilo_eyo_v_proshloj_popytke():
    c = Q.otkryt()
    vernut_avtoru(c)
    r = Q.vzyat(c, 'a1', napr=3, teper=_t(3, 15))      # 3:02 окно освободило Z500 (< 60 мин) — это прошлая попытка
    assert r and r['z'] == 'Z500' and r['sost'] == 'vzyata'


def test_osvobozhdenie_v_tekushchej_popytke_po_prezhnemu_derzhit_60_minut():      # контроль: правило s20 не отменено
    c = Q.otkryt()
    dobavit(c, 'Z500')
    Q.vzyat_z(c, 'a1', 'Z500', teper=_t(3, 1))
    Q.osvobodit(c, 'Z500', 'a1', 'не моя', teper=_t(3, 2))
    assert Q.vzyat(c, 'a1', napr=3, teper=_t(3, 15)) is None
    assert Q.vzyat(c, 'a1', napr=3, teper=_t(4, 5))['z'] == 'Z500'      # через 60 мин — можно


def test_osvobozhdenie_posle_vozvrata_tozhe_schitaetsya():      # вернули → взяла новую попытку → снова освободила: это уже текущая попытка
    c = Q.otkryt()
    vernut_avtoru(c)
    Q.vzyat_z(c, 'a1', 'Z500', teper=_t(3, 12))
    Q.osvobodit(c, 'Z500', 'a1', 'опять не моя', teper=_t(3, 14))
    assert Q.vzyat(c, 'a1', napr=3, teper=_t(3, 20)) is None


@pytest.mark.parametrize('rezhim', ['vzyat', 'pul'])
def test_dopusk_okna_osvob_proshloj_popytki_ne_sama_v_oboih_rezhimah(rezhim):      # Z4256: после перебазы на Z3365 «своя освобождённая» решается в osvob_nazad — одно условие для vzyat и пула
    c = Q.otkryt()
    vernut_avtoru(c)      # 3:02 a1 сама освободила Z500, 3:10 — возврат (новая попытка)
    st = dict(teper=_t(3, 15), rezhim=rezhim, predel=False, osvob_min=60)
    assert Q.osvob_nazad(c, 'Z500', 'a1', _t(3, 15), 60) is None
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z500'), 'a1', st) == (True, '')


@pytest.mark.parametrize('rezhim', ['vzyat', 'pul'])
def test_dopusk_okna_osvob_tekushchej_popytki_sama_v_oboih_rezhimah(rezhim):      # контроль: без возврата освобождение держит 60 мин и в vzyat, и в пуле
    c = Q.otkryt()
    dobavit(c, 'Z500')
    Q.vzyat_z(c, 'a1', 'Z500', teper=_t(3, 1))
    Q.osvobodit(c, 'Z500', 'a1', 'не моя', teper=_t(3, 2))
    st = dict(teper=_t(3, 15), rezhim=rezhim, predel=False, osvob_min=60)
    assert Q.osvob_nazad(c, 'Z500', 'a1', _t(3, 15), 60) == 13
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z500'), 'a1', st) == (False, 'sama')


@pytest.mark.parametrize('rezhim', ['vzyat', 'pul'])
def test_dopusk_okna_vozvrat_drugoj_z_ne_snimaet_zapret(rezhim):      # Z4256 CHANGES r7 (поломка N2: подзапрос без v.z=?): возврат ЧУЖОЙ задачи не открывает новую попытку этой
    c = Q.otkryt()
    dobavit(c, 'Z500')
    dobavit(c, 'Z501')
    Q.vzyat_z(c, 'a1', 'Z500', teper=_t(3, 1))
    Q.osvobodit(c, 'Z500', 'a1', 'не моя', teper=_t(3, 2))
    Q.vzyat_z(c, 'a1', 'Z501', teper=_t(3, 3))
    Q.sdat(c, 'Z501', 'a1', 'готово', teper=_t(3, 5))
    Q.vernut(c, 'Z501', 'a2', 'замечание к Z501', teper=_t(3, 10))      # вернули ДРУГУЮ задачу — позже освобождения Z500
    st = dict(teper=_t(3, 15), rezhim=rezhim, predel=False, osvob_min=60)
    assert Q.osvob_nazad(c, 'Z500', 'a1', _t(3, 15), 60) == 13
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z500'), 'a1', st) == (False, 'sama')


@pytest.mark.parametrize('rezhim', ['vzyat', 'pul'])
def test_dopusk_okna_dva_vozvrata_schitaetsya_poslednij(rezhim):      # Z4256 CHANGES r7 (поломка N3: MIN(v.id) вместо MAX): граница попытки — ПОСЛЕДНИЙ возврат
    c = Q.otkryt()
    vernut_avtoru(c)      # 3:02 a1 освободила, 3:10 — первый возврат
    Q.vzyat_z(c, 'a1', 'Z500', teper=_t(3, 12))      # новая попытка: взяла
    Q.osvobodit(c, 'Z500', 'a1', 'опять не моя', teper=_t(3, 13))      # и снова освободила — уже после первого возврата
    Q.vzyat_z(c, 'a3', 'Z500', teper=_t(3, 14))
    Q.sdat(c, 'Z500', 'a3', 'готово', teper=_t(3, 16))
    Q.vernut(c, 'Z500', 'a2', 'ещё замечание', teper=_t(3, 18))      # второй возврат — ещё одна новая попытка
    st = dict(teper=_t(3, 20), rezhim=rezhim, predel=False, osvob_min=60)
    assert Q.osvob_nazad(c, 'Z500', 'a1', _t(3, 20), 60) is None      # освобождение 3:13 — до последнего возврата 3:18: прошлая попытка
    # вернули автору последней сдачи a3: a1 не пускает правило возврата («vozvrat»), но НЕ запрет своей освобождённой («sama»)
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z500'), 'a1', st) == (False, 'vozvrat')
    assert Q.dopusk_okna(c, Q._zadacha(c, 'Z500'), 'a3', dict(st)) == (True, '')


def _s(okno_=1):
    return okno_s(A(okno_))


def test_zapret_pary_posle_vozvrata_ne_deistvuet_a_do_vozvrata_deistvuet():
    c = Q.otkryt()
    dobavit(c, 'Z500')
    Q.vzyat_z(c, 'a2', 'Z500', teper=_t(3, 1))
    Q.sdat(c, 'Z500', 'a2', 'готово', teper=_t(3, 2))
    s = _s(1)
    ban = 'par algor ' + A(1) + ' Z500'
    sost = {ban: _t(3, 30)}      # недоставка в 3:30, возврата после неё не было
    assert VP.zapret_pary_okna(sost, s, _t(3, 35), c) == {'Z500'} and ban in sost
    Q.vernut(c, 'Z500', 'a3', 'замечание', teper=_t(3, 40))      # возврат ПОСЛЕ недоставки — новая попытка
    assert VP.zapret_pary_okna(sost, s, _t(3, 41), c) == set() and ban not in sost


def test_zapret_pary_vozvrat_do_nedostavki_ne_snimaet_zapret():      # возврат был РАНЬШЕ недоставки — недоставка относится к текущей попытке
    c = Q.otkryt()
    dobavit(c, 'Z500')
    Q.vzyat_z(c, 'a2', 'Z500', teper=_t(3, 1))
    Q.sdat(c, 'Z500', 'a2', 'готово', teper=_t(3, 2))
    Q.vernut(c, 'Z500', 'a3', 'замечание', teper=_t(3, 5))
    sost = {'par algor ' + A(1) + ' Z500': _t(3, 30)}
    assert VP.zapret_pary_okna(sost, _s(1), _t(3, 35), c) == {'Z500'}


def test_zapret_pary_vozvrat_v_tu_zhe_sekundu_chto_nedostavka_novaya_popytka():
    c = Q.otkryt()
    dobavit(c, 'Z500')
    Q.vzyat_z(c, 'a2', 'Z500', teper=_t(3, 1))
    Q.sdat(c, 'Z500', 'a2', 'готово', teper=_t(3, 2))
    Q.vernut(c, 'Z500', 'a3', 'замечание', teper=_t(3, 30))
    sost = {'par algor ' + A(1) + ' Z500': _t(3, 30)}
    assert VP.zapret_pary_okna(sost, _s(1), _t(3, 35), c) == set()


def test_zapret_pary_bez_ocheredi_kak_ranshe_po_vremeni():
    sost = {'par algor ' + A(1) + ' Z500': _t(3, 30)}
    assert VP.zapret_pary_okna(sost, _s(1), _t(3, 35)) == {'Z500'}
    assert VP.zapret_pary_okna(sost, _s(1), _t(3, 30) + O.PARA_ZAPRET_MIN * 60 + 1) == set()      # 15 мин прошли


def test_zapret_pary_ochered_ne_prochitalas_zapret_ostayotsya_a_klyuch_cel():      # c6 CHANGES (B7): «database is locked» не должен тихо снимать запрет
    class ZanyataOchered:
        def execute(self, *a, **k):
            raise sqlite3.OperationalError('database is locked')
    ban = 'par algor ' + A(1) + ' Z500'
    sost = {ban: _t(3, 30)}      # недоставка 3:30, запрет по времени ещё действует (5 мин < PARA_ZAPRET_MIN)
    assert VP.zapret_pary_okna(sost, _s(1), _t(3, 35), ZanyataOchered()) == {'Z500'}
    assert sost == {ban: _t(3, 30)}      # ключ не тронут: запрет доживёт до своего срока


def test_pul_vydayot_vernutuyu_zadachu_oknu_s_zapretom_proshloj_popytki(mir):
    c = Q.otkryt()
    dobavit(c, 'Z500')
    Q.vzyat_z(c, 'a1', 'Z500', teper=_t(3, 1))
    Q.sdat(c, 'Z500', 'a1', 'готово', teper=_t(3, 2))
    Q.vernut(c, 'Z500', 'a2', 'замечание', teper=_t(3, 30))      # автор a1 — возврат сперва ему
    # недоставка 3:28 — ДО возврата (3:30), а на обходе 3:40 запрет по времени ещё действует (12 мин < PARA_ZAPRET_MIN = 15): снимает его только новая попытка.
    # (3:20 было пустым: 20 мин > 15, запрет и так истёк — мутант zapret_pary_okna без очереди выживал, r14 CHANGES)
    assert 40 - 28 < O.PARA_ZAPRET_MIN
    sost = {'par algor ' + A(1) + ' Z500': _t(3, 28)}
    rows, _ = obh([_s(1)], teper=_t(3, 40), sost=sost)
    z = zhurnal(mir)[0]
    assert z['vydano'] == 1 and z['pary'] == ['algor ' + A(1) + ' Z500'], (z, [r['itog'] for r in rows])
    assert Q._zadacha(c, 'Z500')['sost'] == 'vzyata'


def test_pul_zapret_nedostavki_bez_vozvrata_po_prezhnemu_derzhit(mir):      # контроль
    c = Q.otkryt()
    dobavit(c, 'Z500')
    sost = {'par algor ' + A(1) + ' Z500': _t(3, 35)}
    rows, _ = obh([_s(1)], teper=_t(3, 40), sost=sost)
    assert zhurnal(mir)[0]['vydano'] == 0 and any('в запрете' in r['itog'] for r in rows)
    assert Q._zadacha(c, 'Z500')['sost'] == 'gotova'


def test_petlya_posle_changes_ne_vyklyuchaet_pul(mir):      # Z3560 ночью: та же пара окно+Z после CHANGES — не петля (Z2288), на настоящем пуле и очереди
    c = Q.otkryt()
    dobavit(c, 'Z500')
    obh([_s(1)], teper=_t(3, 40))      # круг 1: выдана a1
    Q.sdat(c, 'Z500', 'a1', 'готово', teper=_t(3, 42))
    Q.vernut(c, 'Z500', 'a2', 'замечание', teper=_t(3, 44))
    rows, _ = obh([_s(1)], teper=_t(3, 50))      # круг 2: возвращена автору, выдана той же паре
    z = zhurnal(mir)
    assert [x['vydano'] for x in z] == [1, 1] and z[1]['vozvr'] == ['Z500']
    assert pul(mir) == 'on' and not any('ПУЛ ВЫКЛЮЧЕН САМ' in r['itog'] for r in rows)


def test_petlya_bez_vozvrata_po_prezhnemu_petlya_para_v_karantin(mir):      # контроль: та же пара дважды БЕЗ возврата — настоящая петля
    # Z4256 (перебаза на main): с Z2715 петля пары пул не выключает, а ставит пару (окно, Z) в карантин на 60 мин — было «пул off», стало «пул on + пара в карантине»
    c = Q.otkryt()
    dobavit(c, 'Z500')
    obh([_s(1)], teper=_t(3, 40))
    Q.osvobodit(c, 'Z500', 'obhod', 'окно не взяло', teper=_t(3, 42))
    assert not {zz for _, zz in Q.karantin_chitat(_t(3, 43))}      # до повтора пары карантина нет
    rows, _ = obh([_s(1)], teper=_t(3, 50))
    hod = [r['hod'] for r in rows if r.get('hod')]
    assert any('петля' in h and 'карантин' in h for h in hod), hod      # петля поймана, строка в ХОД
    assert pul(mir) == 'on'
    assert 'Z500' in {zz for _, zz in Q.karantin_chitat(_t(3, 51))}


# ───────────── (3) нет свободных окон — ожидание, пул не выключается ─────────────
OTKAZY = [Q.UzheVzyataError('a1: уже взята Z1 — сначала сдай её'), Q.PetlyaError('a1: петля: пауза 10 мин'), Q.PropuskError('a1: окно машины algor в пропуске'),
          Q.PredelVzyatyhError('a1: у окна уже 3 взятых, предел 3')]


@pytest.mark.parametrize('e', OTKAZY, ids=lambda e: type(e).__name__)
def test_otkaz_po_sostoyaniyu_okna_dva_kruga_ne_vyklyuchayut_pul(mir, monkeypatch, e):
    c = Q.otkryt()
    dobavit(c, 'Z400')
    monkeypatch.setattr(Q, 'vzyat_z', oshibka(e))
    obh([_s(1)], teper=_t(3, 40))
    obh([_s(1)], teper=_t(3, 50))
    z = zhurnal(mir)
    assert [x['nazn'] for x in z] == [1, 1] and [x['nevina'] for x in z] == [1, 1] and [x['vydano'] for x in z] == [0, 0]
    assert pul(mir) == 'on'


def krug_priemki(mir, monkeypatch, e):
    """Настоящая сдача Z900 → обход создал «Z900-priemka» → пул назначает её окну a7 по пути s5 (vzyat_priemku), а очередь отказывает по состоянию окна (или настоящим сбоем)."""
    (mir / 'priemka.txt').write_text('all\n', encoding='utf-8')
    monkeypatch.setattr(PZ, 'PRIEMKA_VKL', str(mir / 'priemka.txt'))
    c = Q.otkryt()
    Q.dobavit(c, 'Z900', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(2, 0))
    Q.vzyat_z(c, 'a8', 'Z900', teper=_t(2, 30))
    Q.sdat(c, 'Z900', 'a8', 'SHA abc123 · отчёт', teper=_t(3, 0))
    PZ.priemka_zadachami(c, Q, _t(3, 20), vkl={'all'})
    monkeypatch.setattr(Q, 'vzyat_priemku', oshibka(e))
    rows1, _ = obh([_s(7)], teper=_t(3, 40))
    rows2, _ = obh([_s(7)], teper=_t(3, 50))
    return rows1, rows2


def test_otkaz_vzyat_priemku_po_sostoyaniyu_okna_dva_kruga_ne_vyklyuchayut_pul(mir, monkeypatch):      # путь s5 (выдача проверки), а не vzyat_z
    rows1, _ = krug_priemki(mir, monkeypatch, Q.UzheVzyataError('a7: уже взята Z5 — сначала сдай её'))
    assert any('не выдана' in r['itog'] for r in rows1), [r['itog'] for r in rows1]
    z = zhurnal(mir)
    assert [x['nazn'] for x in z] == [1, 1] and [x['nevina'] for x in z] == [1, 1] and [x['vydano'] for x in z] == [0, 0], z
    assert pul(mir) == 'on'


def test_nastoyashchij_otkaz_vzyat_priemku_po_prezhnemu_vyklyuchaet_pul(mir, monkeypatch):      # контроль пути s5: прочий отказ — два круга без выдач → откат
    krug_priemki(mir, monkeypatch, Q.OcheredError('a7: для a9'))
    z = zhurnal(mir)
    assert [x['nevina'] for x in z[:2]] == [0, 0] and [x['vydano'] for x in z[:2]] == [0, 0], z
    assert pul(mir) == 'off'


def test_okno_zanyalo_aktivnuyu_mezhdu_raschyotom_i_vzyat_z_ne_vyklyuchaet_pul(mir, monkeypatch):      # настоящая гонка: окно берёт СВОЮ задачу сразу после расчёта пула
    c = Q.otkryt()
    dobavit(c, 'Z400')
    dobavit(c, 'Z401')
    nastoyashchij = Q.vzyat_z

    def vzyat_z_posle_svoej(cc, kto, z, **kw):
        if not Q._zadacha(cc, 'Z401')['ispolnitel']:
            nastoyashchij(cc, kto, 'Z401', teper=_t(3, 39))      # окно само взяло Z401 — расчёт этого не видел
        return nastoyashchij(cc, kto, z, **kw)
    monkeypatch.setattr(Q, 'vzyat_z', vzyat_z_posle_svoej)
    rows, _ = obh([_s(1)], teper=_t(3, 40))
    z = zhurnal(mir)[0]
    assert z['vydano'] == 0 and z['nazn'] >= 1 and z['nevina'] == z['nazn'], z
    assert pul(mir) == 'on'


def test_nastoyashchij_otkaz_ocheredi_po_prezhnemu_vyklyuchaet_pul(mir, monkeypatch):      # контроль: прочий отказ — два круга без выдач → откат
    c = Q.otkryt()
    dobavit(c, 'Z400')
    monkeypatch.setattr(Q, 'vzyat_z', oshibka(Q.OcheredError('a1: для a9')))
    obh([_s(1)], teper=_t(3, 40))
    rows, _ = obh([_s(1)], teper=_t(3, 50))
    assert [x['nevina'] for x in zhurnal(mir)[:2]] == [0, 0]
    assert pul(mir) == 'off' and any('ПУЛ ВЫКЛЮЧЕН САМ' in r['itog'] for r in rows)


def test_vse_okna_zanyaty_chetyre_kruga_pul_vklyuchyon(mir):
    c = Q.otkryt()
    zhdut(c, 'a1', Q.VZYATO_PREDEL_OKNA)
    zhdut(c, 'a3', Q.VZYATO_PREDEL_OKNA)
    dobavit(c, 'Z400')
    dobavit(c, 'Z401')
    for i in range(4):
        obh([_s(1), _s(3)], teper=_t(3, 40 + i * 3))
    z = zhurnal(mir)
    assert len(z) == 4 and all(x['nazn'] == 0 and x['vydano'] == 0 for x in z)
    assert pul(mir) == 'on'
    assert Q._zadacha(c, 'Z400')['sost'] == 'gotova' and Q._zadacha(c, 'Z401')['sost'] == 'gotova'


def test_net_okon_vovse_krugi_pul_vklyuchyon(mir):
    c = Q.otkryt()
    dobavit(c, 'Z400')
    for i in range(4):
        obh([], teper=_t(3, 40 + i * 3))
    assert pul(mir) == 'on'


def test_okno_zanyato_aktivnoj_zadachej_krugi_bez_vydach_pul_vklyuchyon(mir):
    c = Q.otkryt()
    dobavit(c, 'Z300')
    Q.vzyat_z(c, 'a1', 'Z300', teper=_t(3, 30))      # окно занято активной — не свободно
    dobavit(c, 'Z400')
    for i in range(4):
        obh([_s(1)], teper=_t(3, 40 + i * 3))
    assert pul(mir) == 'on'
    assert Q._zadacha(c, 'Z400')['sost'] == 'gotova'


def test_okno_vernulos_svobodnym_pul_vydayot_srazu(mir):      # ожидание кончилось, окно освободилось — выдача идёт, пул не «застрял»
    c = Q.otkryt()
    zhdut(c, 'a1', Q.VZYATO_PREDEL_OKNA)
    dobavit(c, 'Z400')
    obh([_s(1)], teper=_t(3, 40))
    obh([_s(1)], teper=_t(3, 43))
    Q.sdat(c, 'Z610a1', 'a1', 'готово', teper=_t(3, 44)) if Q._zadacha(c, 'Z610a1')['sost'] == 'vzyata' else None
    Q.osvobodit(c, 'Z610a1', 'obhod', 'освобождаю слот', teper=_t(3, 44)) if Q._zadacha(c, 'Z610a1')['sost'] == 'vzyata' else None
    rows, _ = obh([_s(1)], teper=_t(3, 50))
    z = zhurnal(mir)
    assert [x['vydano'] for x in z] == [0, 0, 1], z
    assert pul(mir) == 'on'


# ───────────── чистая логика мерила ─────────────
def zap0(**kw):
    d = dict(t=1000, okon=2, s_rez=2, kand=2, gotovyh=2, nazn=1, vkl=True, vydano=0, dubli=[], ved=[], vtoraya=[], pary=[])
    d.update(kw)
    return d


def test_zapis_kruga_okno_ne_gotovo_okno_schitaetsya_nevinoj():
    c = Q.otkryt()
    rows = [dict(okno='algor w1', napr='3', z=None, z_nazn='Z1', itog='не выдана: a1: уже взята Z9', hod=None, pusta=False, nazn=True, okno_ne_gotovo='okno'),
            dict(okno='algor w2', napr='3', z=None, z_nazn='Z2', itog='не выдана: для a9', hod=None, pusta=False, nazn=True)]
    stroki = [dict(mashina='algor', okno='w1'), dict(mashina='algor', okno='w2')]
    zap = PM.zapis_kruga(rows, stroki, {}, dict(kandidatov=2, gotovyh=2, nazn=2, vkl=True), c, _t(3, 40))
    assert zap['nevina'] == 1 and zap['nazn'] == 2


def test_proverka_krug_bez_naznachenij_ne_krug_bez_vydach():
    prich, _ = PM.proverka(zap0(nazn=0), [zap0(nazn=0), zap0(nazn=0)])
    assert not any('два круга подряд без выдач' in x for x in prich)
