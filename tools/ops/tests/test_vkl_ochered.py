"""Подготовка к включению будильника (vkl_ochered): план очереди/назначений по снимкам окон, сухой прогон, применение в журнал. Боевых файлов не трогает."""
import hashlib
import io
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2'), os.path.join(HERE, '..', '..', 'direktor', 'db')]
import epizody as E  # noqa: E402
import rabochie as R  # noqa: E402
import vkl_ochered as V  # noqa: E402
import zhurnal_zadach as ZZ  # noqa: E402

T0 = datetime(2026, 12, 24, 6, 0, tzinfo=timezone.utc)
KEY = 'klyuch-direktora'


def ts(n):
    return (T0 + timedelta(minutes=n)).isoformat(timespec='seconds')


def tsv(tmp):
    p = tmp / 'zadachi.tsv'
    rows = [('Z1', '/try', 'правка плана', 90, 'ждёт CI'), ('Z2', 'Процесс', 'внедрить журнал', 97, 'в работе'), ('Z3', 'API', 'партнёрам, срочно сегодня', 45, 'план'),
            ('Z4', 'Сайт', 'закрытое', 100, 'готово'), ('Z5', 'Меши', 'отбор мешей', 98, 'отбор'), ('Z6', 'Сайт', 'доступ из РФ', 30, 'план'), ('Z7', 'CI', 'тесты короче', 60, 'идёт')]
    p.write_text('# реестр\n' + ''.join(f'{z}\t{t}\t{x}\t{pc}\t{s}\t7000\t~/remlab-logs/{z}\n' for z, t, x, pc, s in rows), encoding='utf-8')
    return str(p)


def glavnye(tmp):
    p = tmp / 'glavnye.txt'
    p.write_text('# Главные задачи\n\n1 · ПРАВКА ПЛАНА /try (TG 1, «покраска на втором») · Z39–Z41: размер\n2 · ПОКРАСКА к6 (владелец) · второй приоритет\n# — прежний порядок ниже —\n1 · ПОКАЗ ВСЕГО · Z6 тут не должен считаться\n', encoding='utf-8')
    return str(p)


def baza(tmp, okna):
    """okna — [(машина, окно, состояние, Z, с какой минуты держит, до какой включительно)]; снимок раз в минуту."""
    p = str(tmp / 'rab.sqlite')
    c = R.otkryt(p)
    with c:
        for m, o, st, z, a, b in okna:
            for n in range(a, b + 1):
                c.execute('INSERT OR REPLACE INTO snimki VALUES(?,?,?,?,?,?,?,?,?)', (ts(n), m, f'%{o}', o, f's-{m}-{o}', st, z, 'nomer', None))
    c.close()
    return p


def okna_obychnye(tmp):
    return baza(tmp, [('common', 'рабочий 1', 'zanyat', 'Z2', 0, 60), ('common', 'рабочий 2', 'zanyat', 'Z2', 30, 60),          # Z2 в двух окнах, первое держит дольше
                      ('router', 'r3', 'pusto', 'Z6', 0, 60),                                                                 # очищено — не держит
                      ('router', 'r4', 'zanyat', 'Z5', 0, 10),                                                                # снимок старый (50 мин от нового) — не держит
                      ('common', 'рабочий 3', 'zhdyot', None, 0, 60), ('router', 'r5', 'zanyat', 'Z7', 0, 60)])


def sostav(tmp):
    otk = V.otkrytye(tsv(tmp))
    c = sqlite3.connect(f'file:{okna_obychnye(tmp)}?mode=ro', uri=True)
    temy, zz = V.glavnye_ranki(glavnye(tmp))
    return otk, V.okna_sejchas(c), temy, zz


# ── источники ──

def test_открытые_только_меньше_100(tmp_path):
    otk = V.otkrytye(tsv(tmp_path))
    assert sorted(otk) == ['Z1', 'Z2', 'Z3', 'Z5', 'Z6', 'Z7'] and otk['Z3']['pct'] == 45 and otk['Z1']['gde'] == '~/remlab-logs/Z1'


def test_главные_читаются_из_заголовка_и_до_прежнего_порядка(tmp_path):
    temy, zz = V.glavnye_ranki(glavnye(tmp_path))
    assert temy == {'/try': 1, 'Меши': 2, 'Модели': 2, 'конвейер': 2}                    # «покраска на втором» в скобках строки 1 тему не меняет
    assert zz == {'Z39': 1, 'Z40': 1, 'Z41': 1}                                           # диапазон; строки после «# — прежний порядок» не берутся
    assert V.glavnye_ranki(str(tmp_path / 'нет.txt')) == ({}, {})


def test_окно_держит_Z_только_живое_и_свежее_и_дольше_первым(tmp_path):
    _, okna, _, _ = sostav(tmp_path)
    assert sorted(okna) == ['Z2', 'Z7']                                                   # Z6 — окно очищено (pusto), Z5 — снимок старый
    assert [x['okno'] for x in okna['Z2']] == ['common/рабочий 1', 'common/рабочий 2']
    assert okna['Z2'][0]['s_ts'] == ts(0) and okna['Z2'][1]['s_ts'] == ts(30)


def test_подряд_держит_с_момента_последней_смены_Z(tmp_path):
    p = baza(tmp_path, [('common', 'рабочий 1', 'zanyat', 'Z1', 0, 20), ('common', 'рабочий 1', 'zanyat', 'Z2', 21, 40)])
    okna = V.okna_sejchas(sqlite3.connect(f'file:{p}?mode=ro', uri=True))
    assert okna['Z2'][0]['s_ts'] == ts(21) and 'Z1' not in okna


# ── план ──

def test_план_окна_и_очередь_по_порядку(tmp_path):
    rows, vtorye = V.sostavit(*sostav(tmp_path))
    kak = {r['Z']: r for r in rows}
    assert kak['Z2']['kak'] == 'naznacheno' and kak['Z2']['okno'] == 'common/рабочий 1' and kak['Z7']['okno'] == 'router/r5'
    assert vtorye == [('common/рабочий 2', 'Z2')]
    och = sorted((r for r in rows if r['kak'] == 'ochered'), key=lambda r: r['mesto'])
    assert [r['Z'] for r in och] == ['Z3', 'Z1', 'Z5', 'Z6'] and [r['mesto'] for r in och] == [1, 2, 3, 4]       # срочно; /try (1); меши (2); остальное
    assert 'срочно' in och[0]['osnovanie'] and 'главная владельца № 1' in och[1]['osnovanie'] and och[3]['osnovanie'].startswith('по номеру')
    assert len(rows) == 6                                                                  # каждая открытая Z — ровно одна строка


def test_план_записывается_и_читается_обратно_с_брифами(tmp_path):
    otk, okna, temy, zz = sostav(tmp_path)
    rows, vtorye = V.sostavit(otk, okna, temy, zz)
    p = V.zapisat_plan(rows, vtorye, str(tmp_path / 'vkl'), otk)
    back = V.chitat_plan(p)
    assert [(r['Z'], r['kak'], r['okno'], r['mesto']) for r in back] == [(r['Z'], r['kak'], r['okno'], str(r['mesto'])) for r in rows]
    assert 'вторая окно той же Z, в журнал не идёт: common/рабочий 2 — Z2' in open(p, encoding='utf-8').read()
    b = (tmp_path / 'vkl' / 'vkl-brify' / 'Z2.md').read_text(encoding='utf-8')
    assert 'common/рабочий 1' in b and 'внедрить журнал' in b and '~/remlab-logs/Z2' in b and not (tmp_path / 'vkl' / 'vkl-brify' / 'Z3.md').exists()


def test_решение_директора_выбирает_окно_а_остальные_становятся_вторыми(tmp_path):
    otk, okna, temy, zz = sostav(tmp_path)
    rows, vtorye = V.sostavit(otk, okna, temy, zz, {'Z2': 'common/рабочий 2'})
    z2 = next(r for r in rows if r['Z'] == 'Z2')
    assert z2['okno'] == 'common/рабочий 2' and 'по решению директора' in z2['osnovanie'] and vtorye == [('common/рабочий 1', 'Z2')]
    rows2, v2 = V.sostavit(otk, okna, temy, zz, {'Z3': 'router/r5'})                       # Z из очереди можно посадить в окно — слово директора
    assert next(r for r in rows2 if r['Z'] == 'Z3')['kak'] == 'naznacheno' and [r['Z'] for r in rows2 if r['kak'] == 'ochered'] == ['Z1', 'Z5', 'Z6']


def test_main_plan_okno_переопределяет_и_плохой_аргумент_отказ(tmp_path):
    a = obshchie(tmp_path)
    rc, out, _ = zapusk(['plan', '--okno', 'Z2=common/рабочий 2'] + a)
    assert rc == 0
    plan = V.chitat_plan(str(tmp_path / 'vkl' / 'vkl-plan.tsv'))
    assert next(r for r in plan if r['Z'] == 'Z2')['okno'] == 'common/рабочий 2'
    assert 'вторая окно той же Z, в журнал не идёт: common/рабочий 1 — Z2' in (tmp_path / 'vkl' / 'vkl-plan.tsv').read_text(encoding='utf-8')
    assert 'common/рабочий 2' in (tmp_path / 'vkl' / 'vkl-brify' / 'Z2.md').read_text(encoding='utf-8')
    for плохо in ('Z2=рабочий 2', 'Z4=common/рабочий 2', 'Z2'):                             # без машины; Z закрыта (100 %); без «=»
        assert zapusk(['plan', '--okno', плохо] + a)[0] == 2


@pytest.mark.parametrize('строки, что', [
    ('Z1\tochered\t\t\t90\tt\tx\to\n', 'нет места'),
    ('Z1\tnaznacheno\tрабочий 1\t\t90\tt\tx\to\n', 'нужно «машина/окно»'),
    ('Z1\tochered\t\t1\t90\tt\tx\to\nZ1\tochered\t\t2\t90\tt\tx\to\n', 'Z повторяется'),
    ('Z1\tnaznacheno\tcommon/рабочий 1\t\t90\tt\tx\to\nZ2\tnaznacheno\tcommon/рабочий 1\t\t90\tt\tx\to\n', 'одно окно назначено двум'),
    ('Z1\tзавтра\t\t\t90\tt\tx\to\n', 'не читается'),
])
def test_плохой_план_отказ(tmp_path, строки, что):
    p = tmp_path / 'plan.tsv'
    p.write_text('# заголовок\n' + строки, encoding='utf-8')
    with pytest.raises(ValueError, match=что):
        V.chitat_plan(str(p))


# ── применение ──

def zhurnal(tmp):
    d = str(tmp / 'zz')
    ZZ.vypolnit('nachat', dict(dt=KEY, novyj=KEY, id='nachalo'), d, T0 - timedelta(hours=1))
    return d


def gotovyj_plan(tmp):
    otk, okna, temy, zz = sostav(tmp)
    rows, vtorye = V.sostavit(otk, okna, temy, zz)
    V.zapisat_plan(rows, vtorye, str(tmp / 'vkl'), otk)
    return rows, str(tmp / 'vkl')


def test_применение_ставит_очередь_и_принятые_окна_и_пишет_ключи_0600(tmp_path):
    rows, papka = gotovyj_plan(tmp_path)
    d = zhurnal(tmp_path)
    nzf = str(tmp_path / 'sub' / 'nz.tsv')
    itog = V.priglasit(rows, KEY, d, papka, T0, nzf)
    assert [i for i in itog if i[2].startswith('ОТКАЗ')] == []
    st = ZZ.sostoyanie(d)[0]['z']
    assert {z: st[z]['status'] for z in st} == dict(Z1='OCHERED', Z2='PRINYAL', Z3='OCHERED', Z5='OCHERED', Z6='OCHERED', Z7='PRINYAL')
    assert st['Z3']['mesto'] == 1 and st['Z1']['mesto'] == 2 and st['Z2']['okno'] == 'common/рабочий 1' and st['Z7']['okno'] == 'router/r5'
    s = open(nzf, encoding='utf-8').read().splitlines()
    assert oct(os.stat(nzf).st_mode)[-3:] == '600' and len(s) == 3 and s[1].split('\t')[1] == 'Z2' and s[1].split('\t')[3] == ZZ.nz_dlya(KEY, 'Z2-n1')
    assert ZZ.proverit(d) == []                                                           # цепочка хешей цела: запись — только через команды журнала
    ev, _ = ZZ.chitat(d)
    assert [e['kto'] for e in ev if e['cmd'] == 'prinyal'] == [V.KTO, V.KTO]


def test_повторное_применение_ничего_не_дублирует(tmp_path):
    rows, papka = gotovyj_plan(tmp_path)
    d = zhurnal(tmp_path)
    V.priglasit(rows, KEY, d, papka, T0)
    n = len(ZZ.chitat(d)[0])
    itog = V.priglasit(rows, KEY, d, papka, T0 + timedelta(minutes=5))
    assert len(ZZ.chitat(d)[0]) == n and not [i for i in itog if i[2].startswith('ОТКАЗ') or i[2] == 'ok']
    again = ZZ.vypolnit('import_novaya', dict(Z='Z2', dt=KEY, ver=0, id='import-Z2', tekst='импорт из zadachi.tsv'), d, T0)        # тот же ID и состав, что у настоящего `zadacha import`
    assert again['povtor'] is True and len(ZZ.chitat(d)[0]) == n


def test_настоящий_import_после_плана_не_заводит_повторов_для_Z_плана(tmp_path):
    rows, papka = gotovyj_plan(tmp_path)
    d = zhurnal(tmp_path)
    V.priglasit([r for r in rows if r['Z'] != 'Z6'], KEY, d, papka, T0)                   # Z6 осталась вне плана
    r = ZZ.import_tsv(tsv(tmp_path), dict(dt=KEY, kto='д'), d, T0 + timedelta(minutes=1))
    assert r['sozdano'] == ['Z6'] and r['otkrytyh_posle'] == 6


def test_чужой_ключ_отказ_и_журнал_не_тронут(tmp_path):
    rows, papka = gotovyj_plan(tmp_path)
    d = zhurnal(tmp_path)
    n = len(ZZ.chitat(d)[0])
    itog = V.priglasit(rows, 'чужой', d, papka, T0)
    assert all(i[2].startswith('ОТКАЗ') for i in itog if i[0] in ('import_novaya',)) and len(ZZ.chitat(d)[0]) == n


def test_окно_уже_занято_другой_задачей_отказ_строки_остальные_идут(tmp_path):
    rows, papka = gotovyj_plan(tmp_path)
    d = zhurnal(tmp_path)
    b = tmp_path / 'b.md'
    b.write_text('бриф', encoding='utf-8')
    ZZ.vypolnit('novaya', dict(Z='Z9', dt=KEY, ver=0, id='n9', tekst='чужая'), d, T0)
    ZZ.vypolnit('naznacheno', dict(Z='Z9', dt=KEY, ver=1, id='nz9', okno='common/рабочий 1', brief=str(b)), d, T0)
    itog = V.priglasit(rows, KEY, d, papka, T0 + timedelta(minutes=1))
    assert [(i[0], i[1]) for i in itog if i[2].startswith('ОТКАЗ')] == [('naznacheno', 'Z2')]
    assert ZZ.sostoyanie(d)[0]['z']['Z7']['status'] == 'PRINYAL' and ZZ.sostoyanie(d)[0]['z']['Z3']['status'] == 'OCHERED'


# ── сухой прогон ──

def hash_dir(p):
    return sorted((os.path.relpath(os.path.join(a, f), p), hashlib.sha256(open(os.path.join(a, f), 'rb').read()).hexdigest()) for a, _, fs in os.walk(p) for f in fs)


def test_сухой_прогон_до_плана_НОВАЯ_после_плана_нет_и_боевое_не_тронуто(tmp_path, monkeypatch):
    rows, papka = gotovyj_plan(tmp_path)
    boevoj = tmp_path / 'boevoj'
    monkeypatch.setattr(ZZ, 'DIR', str(boevoj))                                           # если сухой прогон вдруг пойдёт в журнал по умолчанию — он появится здесь
    baza_p = str(tmp_path / 'rab.sqlite')
    do = (hash_dir(papka), open(baza_p, 'rb').read())
    o = V.proba(rows, papka, baza_p, T0 + timedelta(minutes=61), minut_vsego=65)
    assert o['import'].get('novaya', (0, 0))[0] == 6 and o['import']['novaya'][1] == 15            # без расстановки: тревога на каждую Z через 15 мин
    assert o['plan'].get('novaya', (0, 0))[0] == 0 and o['plan'].get('ne_prinyal', (0, 0))[0] == 0   # с планом: ни НОВАЯ, ни «не принял»
    assert o['plan']['zhurnal_molchit'] == (2, 30) and 'bez_hoda' not in o['plan']                 # окна в ходе, ключа у них нет: журнал молчит → строка «журнал не ведётся» через 30 мин (24.12, не «нет хода»)
    assert o['plan_statusy'] == dict(OCHERED=4, PRINYAL=2)
    assert not boevoj.exists() and hash_dir(papka) == do[0] and open(baza_p, 'rb').read() == do[1]


def test_отчёт_красный_если_НОВАЯ_остались():
    o = dict(plan_statusy={'NOVAYA': 3}, **{'import': {'novaya': (3, 15)}, 'plan': {'novaya': (3, 15)}})
    t, ok = V.otchet([dict(kak='ochered')], [], o)
    assert ok is False and 'НОВАЯ после плана: 3 — ✘' in t
    o2 = dict(plan_statusy={'OCHERED': 1}, **{'import': {'novaya': (1, 15)}, 'plan': {}})
    t2, ok2 = V.otchet([dict(kak='ochered')], [('common/рабочий 2', 'Z2')], o2)
    assert ok2 is True and 'НОВАЯ после плана: 0 — ✔' in t2 and 'Z2 — common/рабочий 2' in t2


# ── командная строка ──

def zapusk(argv):
    out, err = io.StringIO(), io.StringIO()
    old = sys.stderr
    sys.stderr = err
    try:
        rc = V.main(argv, out=out, now=T0 + timedelta(minutes=61))
    finally:
        sys.stderr = old
    return rc, out.getvalue(), err.getvalue()


def obshchie(tmp):
    return ['--papka', str(tmp / 'vkl'), '--tsv', tsv(tmp), '--glavnye', glavnye(tmp), '--baza', okna_obychnye(tmp)]


def test_main_plan_proba_primenit(tmp_path):
    a = obshchie(tmp_path)
    rc, out, _ = zapusk(['plan'] + a)
    assert rc == 0 and 'НАЗНАЧЕНА 2, ОЧЕРЕДЬ 4' in out
    rc, out, _ = zapusk(['proba'] + a)
    assert rc == 0 and 'НОВАЯ после плана: 0 — ✔' in out and 'novaya 6/с 15 мин' in out and 'Z2 — common/рабочий 2' in out
    d = zhurnal(tmp_path)
    kf = tmp_path / 'klyuch'
    kf.write_text(KEY + '\n', encoding='utf-8')
    rc, out, _ = zapusk(['primenit', '--dt', '@' + str(kf), '--zhurnal', d, '--nz-fajl', str(tmp_path / 'nz.tsv')] + a)
    assert rc == 0 and 'отказов: 0' in out and str(tmp_path / 'nz.tsv') in out and KEY not in out
    rc, out, _ = zapusk(['primenit', '--dt', '@' + str(kf), '--zhurnal', d, '--nz-fajl', str(tmp_path / 'nz.tsv')] + a)
    assert rc == 0 and 'записано: 0' in out


def test_main_отказы(tmp_path):
    a = obshchie(tmp_path)
    assert zapusk(['proba'] + a)[0] == 2                                                   # плана ещё нет
    zapusk(['plan'] + a)
    d = str(tmp_path / 'пустой')
    assert zapusk(['primenit', '--dt', KEY, '--zhurnal', d] + a)[0] == 2                   # журнал не начат
    d2 = zhurnal(tmp_path)
    assert zapusk(['primenit', '--zhurnal', d2] + a)[0] == 2                               # ключа нет
    assert zapusk(['primenit', '--dt', '@/нет/такого', '--zhurnal', d2] + a)[0] == 2       # файл ключа не читается
    rc, out, _ = zapusk(['primenit', '--dt', 'чужой', '--zhurnal', d2] + a)
    assert rc == 1 and 'ОТКАЗ' in out


def test_main_предупреждает_про_Z_вне_плана(tmp_path):
    a = obshchie(tmp_path)
    zapusk(['plan'] + a)
    p = tmp_path / 'vkl' / 'vkl-plan.tsv'
    p.write_text(''.join(ln for ln in p.read_text(encoding='utf-8').splitlines(True) if not ln.startswith('Z6\t')), encoding='utf-8')
    rc, out, _ = zapusk(['primenit', '--dt', KEY, '--zhurnal', zhurnal(tmp_path), '--nz-fajl', str(tmp_path / 'nz.tsv')] + a)
    assert rc == 0 and 'в плане нет' in out and 'Z6' in out
