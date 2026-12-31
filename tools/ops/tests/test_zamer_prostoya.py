"""Z2533 (p19): замер задержек простоя `tools/direktor/zamer_prostoya.py` — отдельный модуль статистики, выдачу не меняет, в базу очереди только читает (mode=ro).
Проверяется на СИНТЕТИЧЕСКОЙ базе во временной папке (схема — настоящая, `ochered_rabochih.SCHEMA`; живая очередь и ssh не трогаются):
(1) задержка «сдана/вердикт/освобождена → следующая взята», P50/P95 (nearest-rank), источники выдачи (пул / --dalshe / ручная / приёмка);
(2) доля работы по снимкам обхода; окно с малым числом снимков — «нет данных», в общую долю НЕ входит (не улучшает цифру); ведущие не считаются;
(3) остановка с активной задачей: одиночный снимок не доказывает, два подряд дольше 90 с — доказывают; «жду» активной не считается;
(4) журнал кругов пула: выдано/назначено, битые строки и записи без «nazn» пропускаются; критерии Астры §6;
(5) только чтение: файл базы после замера побайтно тот же, запись через соединение замера падает, нет базы — код 2; запуск `python3 -I` без соседних файлов."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import zamer_prostoya as Z  # noqa: E402

MODUL = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'zamer_prostoya.py')
T0 = 1_800_000_000
T1 = T0 + 3600


def sob(c, t, z, kto, dejstvie, tekst='', napr=3):
    c.execute('INSERT INTO sobytiya (t, z, napr, kto, dejstvie, tekst) VALUES (?,?,?,?,?,?)', (t, z, napr, kto, dejstvie, tekst))


def snimki(c, okno, vidy, rol='rabochij', napr=3, shag=300, nach=T0):
    for i, v in enumerate(vidy):
        c.execute('INSERT INTO snimki (t, mashina, okno, napr, rol, vid, minuty) VALUES (?,?,?,?,?,?,?)', (nach + i * shag, 'pakardev', okno, napr, rol, v, None))


@pytest.fixture()
def baza(tmp_path):
    p = tmp_path / 'ochered.sqlite'
    c = sqlite3.connect(str(p), isolation_level=None)
    c.executescript(Q.SCHEMA)
    # готовая работа направления 3 уже лежит в очереди до периода
    for z in ('Z1', 'Z2', 'Z3', 'Z5'):
        sob(c, T0 - 1000, z, 'r13', 'dobavlena')
    sob(c, T0 - 900, 'Z1', 'p1', 'vzyata')
    sob(c, T0 - 300, 'Z4', 'p2', 'vzyata')
    sob(c, T0 - 50, 'Z8', 'p3', 'vzyata')
    # p1: сдала Z1 → пул выдал Z2 через 30 с; сдала Z2 → сама взяла Z3 в ту же секунду (--dalshe)
    sob(c, T0 + 100, 'Z1', 'p1', 'sdana', 'готово')
    sob(c, T0 + 130, 'Z2', 'p1', 'vzyata', 'vydacha')
    sob(c, T0 + 500, 'Z2', 'p1', 'sdana', 'готово')
    sob(c, T0 + 500, 'Z3', 'p1', 'vzyata', '')
    # p2: освободила Z4 → ведущий выдал Z5 вручную через 600 с; потом взяла приёмку Z6 и дала вердикт, следующей нет до конца замера
    sob(c, T0 + 200, 'Z4', 'p2', 'osvobozhdena', 'была у p2')
    sob(c, T0 + 800, 'Z5', 'p2', 'vzyata', 'ruchnaya')
    sob(c, T0 + 850, 'Z6-priemka', 'p2', 'priemka-vzyata', 'версия сдачи 1')
    sob(c, T0 + 1000, 'Z6-priemka', 'p2', 'priemka-verdikt', 'PASS')
    snimki(c, 'rabochie:p1', ['zanyat'] * 12)
    snimki(c, 'rabochie:p2', ['prostoj'] * 3 + ['zanyat'] * 9)
    snimki(c, 'rabochie:p3', ['zanyat', 'prostoj', 'prostoj'] + ['zanyat'] * 9)      # за p3 взята Z8 без «жду» — две остановки подряд
    snimki(c, 'common:remlab-c5', ['zanyat', 'zanyat'], nach=T0 + 300)               # c5 почти нет в снимках
    snimki(c, 'router рабочие:r13', ['zanyat'] * 12, rol='vedushchij')
    c.close()
    return str(p)


@pytest.fixture()
def zhurnal(tmp_path):
    p = tmp_path / 'pul.jsonl'
    with open(p, 'w', encoding='utf-8') as f:
        f.write(json.dumps({'t': T0 - 5000, 'nazn': 50, 'vydano': 0}) + '\n')              # до периода — не считается
        f.write(json.dumps({'t': T0 + 100, 'nazn': 6, 'vydano': 6, 'dubli': [], 'otkazy': []}) + '\n')
        f.write('не json\n')
        f.write(json.dumps({'t': T0 + 400, 'otkat': True}) + '\n')                       # запись «otkat» без nazn — пропускается
        f.write(json.dumps({'t': T0 + 700, 'nazn': 4, 'vydano': 3, 'dubli': ['x'], 'otkazy': [{'okno': 'p7'}]}) + '\n')
    return str(p)


def poschitat(baza, zhurnal):
    c = Z.otkryt_ro(baza)
    try:
        return Z.zamer(c, T0, T1, zhurnal)
    finally:
        c.close()


def test_protsentil_nearest_rank():
    assert Z.protsentil([], 50) is None
    assert Z.protsentil([10, 20], 50) == 10
    assert Z.protsentil(list(range(1, 21)), 95) == 19
    assert Z.protsentil([5], 95) == 5


def test_norm_okno():
    assert Z.norm_okno('rabochie:p19') == 'p19'
    assert Z.norm_okno('common:remlab-c5') == 'c5'
    assert Z.norm_okno('router рабочие:r4') == 'r4'
    assert Z.norm_okno('work:remlab-a3') == 'a3'


def test_zaderzhki_i_istochniki(baza, zhurnal):
    r = poschitat(baza, zhurnal)
    z = r['zaderzhka']
    assert z['par'] == 3 and z['p50'] == 30 and z['p95'] == 600 and z['max'] == 600
    assert z['pri_gotovoj_par'] == 3 and z['pri_gotovoj_p95'] == 600      # готовая работа направления 3 в очереди была
    assert z['ne_vzyala'] == 1 and z['bez_sdachi'] == 1                  # вердикт p2 без следующей; приёмка без предыдущей сдачи
    assert r['istochniki'] == {'pul': 1, 'dalshe': 1, 'ruch': 1, 'priem': 1}
    p1, p2 = r['po_oknam']['p1'], r['po_oknam']['p2']
    assert (p1['zad_p50'], p1['zad_p95']) == (0, 30) and p1['istochniki'] == {'pul': 1, 'dalshe': 1}
    assert p2['zad_p95'] == 600 and p2['ne_vzyala'] == 1 and p2['istochniki'] == {'ruch': 1, 'priem': 1}
    assert [x['okno'] for x in r['ne_vzyala']] == ['p2'] and r['ne_vzyala'][0]['zhdala_s'] == T1 - (T0 + 1000)


def test_zaderzhka_bez_gotovoj_raboty_ne_idet_v_gotovuyu(tmp_path):
    p = tmp_path / 'q.sqlite'
    c = sqlite3.connect(str(p), isolation_level=None)
    c.executescript(Q.SCHEMA)
    sob(c, T0 + 100, 'Z1', 'p1', 'sdana')                    # в очереди нет ни одной готовой
    sob(c, T0 + 400, 'Z9', 'p1', 'vzyata', 'ruchnaya')
    snimki(c, 'rabochie:p1', ['zanyat'] * 12)
    c.close()
    r = Z.zamer(Z.otkryt_ro(str(p)), T0, T1, '/нет/такого.jsonl')
    assert r['zaderzhka']['par'] == 1 and r['zaderzhka']['pri_gotovoj_par'] == 0 and r['zaderzhka']['pri_gotovoj_p95'] is None
    assert r['pul'] is None


def test_dolya_raboty_net_dannyh_i_vedushchie(baza, zhurnal):
    r = poschitat(baza, zhurnal)
    assert r['okna'] == ['c5', 'p1', 'p2', 'p3']                 # ведущий r13 — не рабочее окно
    assert r['ne_ozhidaemye_ved'] == ['r13']
    assert r['net_dannyh'] == ['c5'] and r['po_oknam']['c5']['net_dannyh'] is True and r['uchteno_okon'] == 3
    # работа 3600 + 2700 + 3000, простой 900 + 600 → 9300 / 10800; c5 в долю не входит
    assert r['dolya_raboty_pct'] == 86.1
    assert r['po_oknam']['p1']['rabota_pct'] == 100.0 and r['po_oknam']['p2']['prostoj_pct'] == 25.0


def test_dolya_snimok_ne_dlitsya_dolshe_predela():
    s = {'p1': [(T0, 3, 'zanyat'), (T0 + 5000, 3, 'prostoj')]}      # дыра в обходах 5000 с — додумывать нельзя
    d = Z.dolya_po_snimkam(s, ['p1'], T0, T1)['p1']
    assert d['rabota'] == Z.SNIMOK_DT_MAX_S and d['prostoj'] == 0 and d['pokrytie'] == Z.SNIMOK_DT_MAX_S


def test_ostanovki_s_aktivnoj_zadachej(baza, zhurnal):
    o = poschitat(baza, zhurnal)['ostanovki']
    assert o['epizodov'] == 2 and o['odinochnyh_snimkov'] == 1 and o['dolshe_90s_podtverzhdeno'] == 1      # p2: один снимок на T0 (Z4 ещё у неё); p3: два подряд
    assert o['shag_snimkov_s'] == 300


def test_zhdet_ne_aktivnaya_zadacha():
    st = Z.Sostoyanie()
    st.primenit({'z': 'Z1', 'napr': 3, 'kto': 'p1', 'dejstvie': 'vzyata', 'tekst': ''})
    assert st.aktivnye() == {'p1'}
    st.primenit({'z': 'Z1', 'napr': 3, 'kto': 'p1', 'dejstvie': 'zhdet', 'tekst': 'жду: Azure'})
    assert st.aktivnye() == set()
    st.primenit({'z': 'Z1', 'napr': 3, 'kto': 'p1', 'dejstvie': 'shag', 'tekst': ''})
    assert st.aktivnye() == {'p1'}
    st.primenit({'z': 'Z2-priemka', 'napr': 3, 'kto': 'p2', 'dejstvie': 'priemka-vzyata', 'tekst': ''})
    assert st.aktivnye() == {'p1', 'p2'}
    st.primenit({'z': 'Z2-priemka', 'napr': 3, 'kto': 'p2', 'dejstvie': 'priemka-verdikt', 'tekst': 'PASS'})
    st.primenit({'z': 'Z1', 'napr': 3, 'kto': 'p1', 'dejstvie': 'sdana', 'tekst': ''})
    assert st.aktivnye() == set()


def test_istochnik_razbor():
    assert Z.istochnik({'t': 100, 'dejstvie': 'priemka-vzyata', 'tekst': ''}, None) == 'priem'
    assert Z.istochnik({'t': 100, 'dejstvie': 'vzyata', 'tekst': 'vydacha'}, 50) == 'pul'
    assert Z.istochnik({'t': 100, 'dejstvie': 'vzyata', 'tekst': 'vruchnuyu-r13'}, 50) == 'ruch'
    assert Z.istochnik({'t': 100, 'dejstvie': 'vzyata', 'tekst': 'pauza'}, 50) == 'sluzh'
    assert Z.istochnik({'t': 102, 'dejstvie': 'vzyata', 'tekst': ''}, 100) == 'dalshe'
    assert Z.istochnik({'t': 200, 'dejstvie': 'vzyata', 'tekst': ''}, 100) == 'sam'
    assert Z.istochnik({'t': 200, 'dejstvie': 'vzyata', 'tekst': ''}, None) == 'sam'


def test_zhurnal_pula_i_kriterii(baza, zhurnal):
    r = poschitat(baza, zhurnal)
    p = r['pul']
    assert (p['krugov'], p['nazn'], p['vydano'], p['dubli'], p['otkazy']) == (2, 10, 9, 1, 1) and p['dolya'] == 0.9
    k = {nm.split(' ')[0] + nm[-12:]: (v, tx) for nm, v, tx in Z.kriterii(r)}
    vse = {nm: v for nm, v, _ in Z.kriterii(r)}
    assert vse['P95 «сдана → следующая взята» ≤ 60 с при готовой работе'] == 'НЕ достигнуто'
    assert vse['выдано ≥ 95 % назначенного'] == 'НЕ достигнуто'
    assert vse['доля работы окон ≥ 80 %'] == 'достигнуто'
    assert vse['остановка с активной задачей → продолжение ≤ 90 с'] == 'НЕ достигнуто'
    assert k


def test_pechat_ne_uluchshaet_za_schet_okna_bez_dannyh(baza, zhurnal):
    t = Z.pechat(poschitat(baza, zhurnal))
    assert 'c5     НЕТ ДАННЫХ' in t
    assert t.splitlines()[-1].startswith('доля работы %: 86.1 · окон учтено 3 из 4 · нет данных: c5')


def test_zakrytoe_okno_odnoj_strokoj(tmp_path):
    p = tmp_path / 'q.sqlite'
    c = sqlite3.connect(str(p), isolation_level=None)
    c.executescript(Q.SCHEMA)
    snimki(c, 'rabochie:p1', ['zanyat'] * 12)
    snimki(c, 'router рабочие:r7', ['zakryt'] * 12)
    c.close()
    t = Z.pechat(Z.zamer(Z.otkryt_ro(str(p)), T0, T1, '/нет/такого.jsonl'))
    assert 'закрыты весь период (в знаменатель не входят): r7' in t
    assert not [x for x in t.splitlines() if x.startswith('r7 ')]      # отдельной строки таблицы нет
    assert t.splitlines()[-1].startswith('доля работы %: 100.0 · окон учтено 2 из 2')


def test_tolko_chtenie(baza, zhurnal):
    do = hashlib.sha256(open(baza, 'rb').read()).hexdigest()
    c = Z.otkryt_ro(baza)
    with pytest.raises(sqlite3.OperationalError):
        c.execute("INSERT INTO sobytiya (t, z, dejstvie) VALUES (1, 'Z', 'x')")
    c.close()
    assert Z.main(['--db', baza, '--zhurnal', zhurnal, '--do', str(T1), '--chas', '1']) == 0
    assert hashlib.sha256(open(baza, 'rb').read()).hexdigest() == do
    assert not [f for f in os.listdir(os.path.dirname(baza)) if f.endswith(('-wal', '-shm', '-journal'))]


def test_net_bazy_kod_2_i_pustoj_period_kod_3(tmp_path, capsys):
    assert Z.main(['--db', str(tmp_path / 'net.sqlite')]) == 2
    assert not os.path.exists(tmp_path / 'net.sqlite')      # пустую базу замер не создаёт
    p = tmp_path / 'pusto.sqlite'
    c = sqlite3.connect(str(p))
    c.executescript(Q.SCHEMA)
    c.close()
    assert Z.main(['--db', str(p), '--do', str(T1)]) == 3


def test_zapusk_python_I_json(baza, zhurnal):
    """Как его запускают на router: `python3 -I файл` — без соседних модулей, печать — таблица, последняя строка «доля работы %»."""
    r = subprocess.run([sys.executable, '-I', MODUL, '--db', baza, '--zhurnal', zhurnal, '--do', str(T1), '--chas', '1'], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines()[-1].startswith('доля работы %: 86.1')
    j = subprocess.run([sys.executable, '-I', MODUL, '--db', baza, '--zhurnal', zhurnal, '--do', str(T1), '--chas', '1', '--json'], capture_output=True, text=True, timeout=60)
    assert json.loads(j.stdout)['dolya_raboty_pct'] == 86.1
