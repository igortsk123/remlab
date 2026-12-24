"""Повтор дня по меткам (§ 8 плана журнала-будильника): паузы по снимкам, восстановление журнала, сопоставление с сигналом нового будильника. Без боевых файлов."""
import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2'), os.path.join(HERE, '..', '..', 'direktor', 'db')]
import epizody as E  # noqa: E402
import povtor_dnya as P  # noqa: E402
import rabochie as R  # noqa: E402

DEN = '2026-12-23'
T0 = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
OKNO = 'рабочий 1'


def ts(n):
    return (T0 + timedelta(minutes=n)).isoformat(timespec='seconds')


def baza(tmp, fazy, z='Z5', okno=OKNO, sessiya='s1', mashina='common', vsego=100, zs_s=None):
    """Исходная база суток: fazy — [(с минуты, по минуту включительно, состояние)] для одного окна."""
    p = str(tmp / 'src.sqlite')
    c = R.otkryt(p)
    with c:
        for a, b, st in fazy:
            for n in range(a, b + 1):
                c.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (ts(n), mashina, '%1', okno, sessiya, st, z, 'nomer', zs_s if st == 'zhdyot' and zs_s and a <= n else None))
    return p, c


def prognat(tmp, p, **kw):
    src = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
    paus = P.pauzy(src, DEN)
    itog = P.povtor(src, DEN, str(tmp / 'pd'), **kw)
    cep, loz, kor = P.sopostavit(paus, itog['epizody'], itog['strok'], P.chitat_trevogi(src, DEN), P.chitat_porucheniya(src, DEN), itog['vtoroe'], P.snimki_okon(src, DEN))
    n = P.chisla(cep, loz, kor, itog['strok'], itog['epizody'])
    return dict(paus=paus, itog=itog, cep=cep, loz=loz, kor=kor, n=n)


# ── паузы ──

def test_pauza_берётся_от_15_мин_и_рвётся_дырой_между_снимками(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 24, 'zhdyot'), (25, 30, 'zanyat'), (31, 40, 'zhdyot'), (60, 80, 'zhdyot')])
    src = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
    pz = P.pauzy(src, DEN)
    # 10:10–10:24 = 14 мин между крайними снимками: ниже 15 — не пауза; 11:00–11:20 (20 мин) — пауза; дыра 10:41–11:00 рвёт: хвост 10:31–10:40 (9 мин) не пауза
    assert [(x['nachalo'][11:16], x['konec'][11:16]) for x in pz] == [('11:00', '11:20')]


def test_пауза_ровно_15_мин_и_14_мин(tmp_path):
    p, c = baza(tmp_path, [(0, 5, 'zanyat'), (6, 21, 'zhdyot'), (22, 30, 'zanyat')])        # 10:06–10:21 = 15 мин
    src = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
    assert [x['minut'] for x in P.pauzy(src, DEN)] == [15]
    (tmp_path / 'b').mkdir()
    p2, c2 = baza(tmp_path / 'b', [(0, 5, 'zanyat'), (6, 20, 'zhdyot'), (21, 30, 'zanyat')])   # 14 мин
    assert P.pauzy(sqlite3.connect(f'file:{p2}?mode=ro', uri=True), DEN) == []


def test_фон_подавляет_и_помечается(tmp_path):
    p, c = baza(tmp_path, [(0, 5, 'zanyat'), (6, 40, 'zhdyot'), (41, 50, 'zanyat')])
    with c:
        c.execute('INSERT INTO metki(mashina, sessiya, fon_ts) VALUES(?,?,?)', ('common', 's1', ts(8)))
    pz = P.pauzy(sqlite3.connect(f'file:{p}?mode=ro', uri=True), DEN)
    assert len(pz) == 1 and pz[0]['fon'] is True and pz[0]['zadacha'] == 'Z5'


def test_фон_после_паузы_или_закончившийся_до_неё_не_подавляет(tmp_path):
    p, c = baza(tmp_path, [(0, 5, 'zanyat'), (6, 40, 'zhdyot'), (41, 50, 'zanyat')])
    with c:
        c.execute('INSERT INTO metki(mashina, sessiya, fon_ts) VALUES(?,?,?)', ('common', 's1', ts(45)))            # фон начался уже после паузы
    assert P.pauzy(sqlite3.connect(f'file:{p}?mode=ro', uri=True), DEN)[0]['fon'] is False
    with c:
        c.execute('UPDATE metki SET fon_ts=?, fon_konec_ts=?', (ts(0), ts(3)))                                      # фон закончился до паузы
    assert P.pauzy(sqlite3.connect(f'file:{p}?mode=ro', uri=True), DEN)[0]['fon'] is False
    with c:
        c.execute('UPDATE metki SET fon_ts=?, fon_konec_ts=?', (ts(0), ts(20)))                                     # закончился внутри паузы — пересекает
    assert P.pauzy(sqlite3.connect(f'file:{p}?mode=ro', uri=True), DEN)[0]['fon'] is True


def test_смена_сессии_внутри_паузы_помечается_clear(tmp_path):
    p, c = baza(tmp_path, [(0, 5, 'zanyat'), (6, 20, 'zhdyot')])
    with c:
        for n in range(21, 30):
            c.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (ts(n), 'common', '%1', OKNO, 's2', 'pusto', 'Z5', 'nomer', None))
    pz = P.pauzy(sqlite3.connect(f'file:{p}?mode=ro', uri=True), DEN)
    assert pz[0]['clear'] is True and pz[0]['sost'] == ['pusto', 'zhdyot']


# ── сигнал нового будильника по паузе ──

def test_простой_50_мин_даёт_bez_hoda_без_ложных_и_без_пропуска(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 59, 'zhdyot'), (60, 80, 'zanyat')])
    r = prognat(tmp_path, p)
    x = r['cep'][0]
    assert x['pauza']['minut'] == 49 and x['signal']['vid'] == 'bez_hoda'
    assert x['signal']['zaderzhka'] == 25 and x['itog'].startswith('сигнал есть')              # последний ХОД в 10:05 (раз в 5 мин, A2) + 30 мин = 10:35, пауза с 10:10
    assert r['n']['propuskov'] == 0 and r['n']['lozhnyh'] == 0


def test_пауза_20_мин_короче_порога_30_не_пропуск(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 30, 'zhdyot'), (31, 60, 'zanyat')])
    r = prognat(tmp_path, p)
    assert r['cep'][0]['signal'] is None and r['cep'][0]['itog'].startswith('короче порога (30 мин)')
    assert r['n']['propuskov'] == 0 and r['n']['bez_signala_po_zamyslu'] == [('короче порога', 1)]


def test_пауза_с_вопросом_ловится_порогом_вопроса_15_мин(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 40, 'zhdyot'), (41, 50, 'zanyat')], zs_s='2026-12-23T10:10:00Z')
    r = prognat(tmp_path, p)
    assert r['cep'][0]['signal']['vid'] == 'vopros' and r['cep'][0]['signal']['zaderzhka'] <= 17 and r['cep'][0]['signal']['zaderzhka'] >= 15    # порог 15 мин (решение директора 24.12)


def test_работающее_окно_не_даёт_ни_эпизодов_ни_строк(tmp_path):
    p, c = baza(tmp_path, [(0, 120, 'zanyat')])
    r = prognat(tmp_path, p)
    assert r['itog']['epizody'] == [] and r['itog']['strok'] == [] and r['cep'] == [] and r['n']['strok_vsego'] == 0


def test_ne_vidno_по_умолчанию_идущее_окно_и_простой_в_худшем_варианте(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 90, 'ne_vidno')])
    assert prognat(tmp_path, p)['itog']['epizody'] == []
    (tmp_path / 'v2').mkdir()
    r2 = prognat(tmp_path / 'v2', p, ne_vidno_v_hode=False)
    assert [e['vid'] for e in r2['itog']['epizody']] == ['bez_hoda']


def test_вторая_окно_той_же_Z_вне_воспроизведения_не_пропуск(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 80, 'zanyat')])
    with c:
        for n in range(0, 90):
            c.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (ts(n), 'common', '%2', 'рабочий 2', 's9', 'zanyat' if n < 10 else 'zhdyot', 'Z5', 'nomer', None))
    r = prognat(tmp_path, p)
    drug = [x for x in r['cep'] if x['pauza']['okno'] == 'рабочий 2'][0]
    assert drug['itog'].startswith('вторая окно той же Z') and r['n']['propuskov'] == 0


def test_ответ_директора_словом_в_сессию_гасит_вопрос(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 60, 'zhdyot'), (61, 70, 'zanyat')], zs_s='2026-12-23T10:10:00Z')
    with c:
        c.execute('INSERT INTO porucheniya(mashina, sessiya, ts, vid, zadacha, papki) VALUES(?,?,?,?,?,?)', ('common', 's1', ts(25).replace('+00:00', 'Z'), 'slovo', None, '[]'))
    r = prognat(tmp_path, p)
    vop = [e for e in r['itog']['epizody'] if e['vid'] == 'vopros']
    assert vop and vop[0]['sostoyanie'] == 'pogashen' and 'ответ директора' in vop[0]['pogashen_pochemu']
    assert [x for x in r['itog']['strok'] if E.eid(vop[0]['klyuch']) in x['epizody']][-1]['ts'][:16] < ts(30)[:16]       # после слова директора повторов нет


def test_без_слова_директора_вопрос_говорится_один_раз_и_не_повторяется(tmp_path):
    """24.12, приёмка vkl: один и тот же список каждые 4 мин был шумом — показанное не повторяется, пока не сменилось (раньше — раз в 15 мин)."""
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 60, 'zhdyot')], zs_s='2026-12-23T10:10:00Z')
    r = prognat(tmp_path, p)
    vop = [e for e in r['itog']['epizody'] if e['vid'] == 'vopros'][0]
    assert vop['sostoyanie'] == 'otkryt' and vop['otpravok'] == 1                    # сказано один раз; без ответа директора эпизод остаётся открытым (утренняя сводка)


def test_окно_с_задачей_уходит_и_возвращается_журнал_не_падает(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat')])
    with c:
        for n in range(10, 40):
            c.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (ts(n), 'common', '%1', OKNO, 's1', 'zanyat', 'Z6', 'nomer', None))
        for n in range(40, 60):
            c.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (ts(n), 'common', '%1', OKNO, 's1', 'zanyat', 'Z5', 'nomer', None))
    r = prognat(tmp_path, p)
    assert r['itog']['otkazy'] == [] and r['itog']['epizody'] == []


# ── метки директора ──

def test_метки_таблицы_ошибок_и_пересечение_с_паузами(tmp_path):
    tsv = tmp_path / 'o.tsv'
    tsv.write_text('2026-12-23T10:50Z\tпростой\tрабочий 1 стоял 30 мин (10:10→10:49): не дал задачу\n'
                   '2026-12-23T11:00Z\tнеточно владельцу\tне про простой\n'
                   '2026-12-22T11:00Z\tпростой\tрабочий 1 вчера (10:10→10:49)\n'
                   '2026-12-23 12:00\tпростой\tрабочий 1 без отрезка времени\n', encoding='utf-8')
    m = P.metki_oshibok(str(tsv), DEN)
    assert [(x['okno'], x['ot'], x['do']) for x in m] == [('рабочий 1', '10:10', '10:49'), ('рабочий 1', None, None)]
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 49, 'zhdyot'), (50, 60, 'zanyat')])
    pz = P.pauzy(sqlite3.connect(f'file:{p}?mode=ro', uri=True), DEN)
    assert len(P.pauzy_metki(m[0], pz)) == 1 and P.pauzy_metki(m[1], pz) == []


def test_строки_лога_обхода_только_этого_дня_и_со_словами(tmp_path):
    lg = tmp_path / 'o.log'
    lg.write_text('2026-12-23 10:58 обход: простой рабочий 2 40 мин\n2026-12-23 11:20 обход: всё хорошо\n2026-12-22 10:58 простой вчера\n', encoding='utf-8')
    assert P.metki_loga(str(lg), DEN) == [dict(vremya='10:58', tekst='обход: простой рабочий 2 40 мин')]
    assert P.metki_loga(str(tmp_path / 'нет'), DEN) == [] and P.metki_oshibok(None, DEN) == []


# ── отчёт и безопасность ──

def test_main_не_меняет_исходную_базу_и_не_оставляет_файлов(tmp_path, capsys):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 59, 'zhdyot'), (60, 80, 'zanyat')])
    c.close()
    h0, vyv = hashlib.sha256(open(p, 'rb').read()).hexdigest(), str(tmp_path / 'otchet.md')
    before = set(os.listdir(tmp_path))
    assert P.main(['--den', DEN, '--baza', p, '--oshibki', str(tmp_path / 'нет.tsv'), '--obhod-log', str(tmp_path / 'нет.log'), '--vyvod', vyv]) == 0
    assert hashlib.sha256(open(p, 'rb').read()).hexdigest() == h0
    assert set(os.listdir(tmp_path)) - before == {'otchet.md', 'otchet.json'}
    out = capsys.readouterr().out
    assert 'Пропуски' in out and 'bez_hoda' in out
    j = json.load(open(tmp_path / 'otchet.json', encoding='utf-8'))
    assert j['chisla']['propuskov'] == 0 and set(j['kriterii']) >= {'propuskov_0', 'lozhnyh_do_10', 'strok_pervye_v_chas_do_4'}


def test_porog_что_если_меняет_только_этот_запуск(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 40, 'zhdyot'), (41, 50, 'zanyat')], zs_s='2026-12-23T10:10:00Z')
    c.close()
    old = dict(E.POROG)
    try:
        assert P.main(['--den', DEN, '--baza', p, '--porog', 'vopros=20', '--oshibki', '', '--obhod-log', '']) == 0
        assert E.POROG['vopros'] == 20
    finally:
        E.POROG.clear()
        E.POROG.update(old)
    with pytest.raises(SystemExit):
        P.main(['--den', DEN, '--baza', p, '--porog', 'нет=5'])


# ── события окна, ответ директора, ложные и короткие ──

def sobytie(c, n, vid, znach='', z='Z5', okno=OKNO, mashina='common'):
    with c:
        c.execute('INSERT INTO sobytiya(klyuch, uvideno, mashina, sessiya, okno, zadacha, vid, znach) VALUES(?,?,?,?,?,?,?,?)',
                  (f'k{n}{vid}', ts(n).replace('+00:00', 'Z'), mashina, 's1', okno, z, vid, znach))


def test_SHA_рабочего_это_ход_и_окно_не_бьёт_тревогу_простоя(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 59, 'zhdyot'), (60, 80, 'zanyat')])
    for n in (20, 30, 40, 50):
        sobytie(c, n, 'sha', 'abcdef123')
    r = prognat(tmp_path, p)
    assert r['itog']['epizody'] == [] and r['itog']['otkazy'] == []                           # ход каждые ≤ 15 мин — 30 мин без хода не набирается (без SHA тот же простой даёт bez_hoda: тест выше)


def test_вопрос_из_событий_окна_делает_ЖДУ_директора_и_эпизод_вопроса(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 40, 'zhdyot'), (41, 50, 'zanyat')])
    sobytie(c, 10, 'vopros')
    r = prognat(tmp_path, p)
    assert [e['vid'] for e in r['itog']['epizody']] == ['vopros']


def test_слово_директора_до_вопроса_ответом_не_считается(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 60, 'zhdyot')], zs_s='2026-12-23T10:10:00Z')
    with c:
        c.execute('INSERT INTO porucheniya(mashina, sessiya, ts, vid, zadacha, papki) VALUES(?,?,?,?,?,?)', ('common', 's1', ts(2).replace('+00:00', 'Z'), 'slovo', None, '[]'))
    vop = [e for e in prognat(tmp_path, p)['itog']['epizody'] if e['vid'] == 'vopros'][0]
    assert vop['sostoyanie'] == 'otkryt'


def test_сигнал_когда_окно_не_видно_ложный_а_по_короткой_паузе_нет(tmp_path, monkeypatch):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 90, 'ne_vidno')])
    r = prognat(tmp_path, p, ne_vidno_v_hode=False)
    assert r['n']['lozhnyh'] == 1 and r['n']['korotkih'] == 0 and r['n']['lozhnyh_dolya'] == 100
    (tmp_path / 'k').mkdir()
    monkeypatch.setitem(E.POROG, 'vopros', 5)                                          # боевой порог 15 = порогу паузы, короткой паузе сигнала нет; короткую паузу даёт только короткий порог
    p2, c2 = baza(tmp_path / 'k', [(0, 9, 'zanyat'), (10, 18, 'zhdyot'), (19, 40, 'zanyat')], zs_s='2026-12-23T10:10:00Z')
    r2 = prognat(tmp_path / 'k', p2)
    assert r2['n']['korotkih'] == 1 and r2['n']['lozhnyh'] == 0 and r2['paus'] == []


# ── счёт и критерии на заданных входах ──

def pz(minut=40, **kw):
    return dict(dict(mashina='common', okno='рабочий 1', nachalo=ts(0), konec=ts(minut), sessiya='s1', zadacha='Z5', sost=['zhdyot'], vopros=False, clear=False, fon=False, minut=minut), **kw)


def test_пауза_с_задачей_без_сигнала_дольше_порога_это_пропуск_и_критерий_красный():
    cep, loz, kor = P.sopostavit([pz()], [], [], [], [])
    n = P.chisla(cep, loz, kor, [], [])
    assert cep[0]['itog'] == 'ПРОПУСК' and n['propuskov'] == 1 and P.kriterii(n)['propuskov_0'] is False


def test_пауза_без_задачи_и_фон_не_пропуск_а_короткая_до_порога_тоже():
    cep, loz, kor = P.sopostavit([pz(zadacha=None), pz(fon=True), pz(minut=20)], [], [], [], [])
    assert [x['itog'].split(':')[0].split(' (')[0] for x in cep] == ['окно без задачи', 'фон', 'короче порога']
    assert P.chisla(cep, loz, kor, [], [])['propuskov'] == 0


def test_критерии_граничные_значения():
    n = dict(propuskov=0, lozhnyh_dolya=10, strok_pervye_v_chas_max=4, strok_okna_v_chas_max=4, strok_v_chas_max=4)
    assert all(P.kriterii(n).values())
    assert P.kriterii(dict(n, propuskov=1))['propuskov_0'] is False
    assert P.kriterii(dict(n, lozhnyh_dolya=11))['lozhnyh_do_10'] is False
    assert P.kriterii(dict(n, strok_pervye_v_chas_max=5))['strok_pervye_v_chas_do_4'] is False
    assert P.kriterii(dict(n, strok_okna_v_chas_max=5))['strok_okna_v_chas_do_4'] is False
    assert P.kriterii(dict(n, strok_v_chas_max=5))['strok_vsego_v_chas_do_4'] is False


def test_строки_по_часам_и_первые_против_повторов():
    s = [dict(ts='2026-12-23T10:05:00+00:00'), dict(ts='2026-12-23T10:50:00+00:00'), dict(ts='2026-12-23T11:01:00+00:00')]
    assert P.stroki_v_chas(s) == {'2026-12-23T10': 2, '2026-12-23T11': 1}
    ea, eb, ec = 'k1|vkl', 'k2|vkl', 'k3|vkl'
    eps = [dict(klyuch=ea, vid='bez_hoda', okno='common/рабочий 1'), dict(klyuch=eb, vid='priyomka', okno=None), dict(klyuch=ec, vid='vopros', okno='common/рабочий 2')]
    strok = [dict(ts='2026-12-23T10:00:00+00:00', epizody=[E.eid(ea)]), dict(ts='2026-12-23T10:15:00+00:00', epizody=[E.eid(ea)]),
             dict(ts='2026-12-23T10:30:00+00:00', epizody=[E.eid(eb)]), dict(ts='2026-12-23T10:31:00+00:00', epizody=[E.eid(ea), E.eid(ec)])]
    n = P.chisla([], [], [], strok, eps)
    assert n['strok_vsego'] == 4 and n['strok_okna'] == 3 and n['strok_pervye'] == 2 and n['strok_pervye_v_chas_max'] == 2


def test_пауза_метки_пересекается_только_со_своей(tmp_path):
    p, c = baza(tmp_path, [(0, 9, 'zanyat'), (10, 49, 'zhdyot'), (50, 120, 'zanyat'), (121, 160, 'zhdyot')])
    pzs = P.pauzy(sqlite3.connect(f'file:{p}?mode=ro', uri=True), DEN)
    m = dict(ot='10:10', do='10:49', okno='рабочий 1', mashina='')
    assert [x['nachalo'][11:16] for x in P.pauzy_metki(m, pzs)] == ['10:10']
    assert P.pauzy_metki(dict(m, okno='рабочий 7'), pzs) == [] and P.pauzy_metki(dict(m, mashina='router'), pzs) == []
