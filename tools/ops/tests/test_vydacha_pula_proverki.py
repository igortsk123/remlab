"""Z180-f3-proverki-astra (r14): шесть проверок условий включения пула окон — сухие сценарии на КОПИИ очереди (SQLite во временной папке; живая очередь, живой ~/.local и тмукс не трогаются).
Условия — план ai-direktor-ochered-sistema-01.md, «Условия включения реальной выдачи» (Astra high). Каждое — свой блок тестов, имена начинаются с `test_uslovie_N_…`:
  1 одновременная выдача — 8 настоящих процессов делают полный круг выдачи по одной базе (с настоящим замком и без него: тогда держит только закрепление в базе);
  2 перезапуск обхода посреди выдачи — процесс гибнет сразу после закрепления задачи и до строки окну (os._exit, замок отпускает система);
  3 нехватка окон — окон меньше направлений с работой: по одному разным направлениям, лишнего не берётся, просьба о новых — строкой;
  4 недоступная машина — limity-mashin не читается (ошибка/код/мусор/пусто) → прежняя выдача, ничего не теряется; машина окна не отвечает на строку → задача снова готова;
  5 красный CI и устаревший файл c1 — пул их не открывает (аудит открытий файлов), выдача одна и та же с ними и без них;
  6 откат одной командой — `printf off` из памятки и `DROP INDEX` из памятки (команды берутся из докстринга/плана и запускаются на копии).
Инварианты двойной выдачи (`_inv`): у окна не больше одной взятой; каждая задача закреплена за одним окном и взята ровно один раз; число строк окнам = число взятых; потерянных (готовая → пропала) нет."""
import json
import os
import re
import subprocess
import sys
import time

import pytest

DIREKTOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor')
sys.path.insert(0, DIREKTOR)
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
RES = R.razobrat_limity(LIMITY)
KONF = R.proverit_konfig({})
REPO = os.path.abspath(os.path.join(DIREKTOR, '..', '..'))


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'napr.txt').write_text('1\n2\n3\n4\n5\n6\n7\n', encoding='utf-8')
    return tmp_path


def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


A = lambda i: f'work:remlab-a{i}'  # noqa: E731


def zadachi(c, napr, *zs, prioritet=5):
    for z in zs:
        Q.dobavit(c, z, napr, kto='c2', prioritet=prioritet, tekst=f'задача {z}')


def krug(c, stroki, vkl=('1', '2', '3', '4', '5', '6', '7'), rc=0, calls=None, resursy=RES, zamok=None, teper=None):
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return rc

    return VP.vydacha_pula(stroki, VED7, {}, HOD_TIHIJ, zapusk, {}, teper or _t(7, 30), vkl=set(vkl), Q=Q, c=c, konf=KONF, resursy=resursy, zamok=zamok)


def _inv(c, pinki=None):
    """Инварианты: нет двойной выдачи и потерь. pinki — строки, реально отправленные окнам (если известны)."""
    vz = [r for r in Q.spisok(c) if r['sost'] == 'vzyata']
    po_oknam = {}
    for r in vz:
        po_oknam.setdefault(r['ispolnitel'], []).append(r['z'])
    assert all(len(v) == 1 for v in po_oknam.values()), f'у окна больше одной взятой: {po_oknam}'
    bal = {}
    for z, d in c.execute("SELECT z, dejstvie FROM sobytiya WHERE dejstvie IN ('vzyata', 'osvobozhdena') ORDER BY id"):
        bal[z] = bal.get(z, 0) + (1 if d == 'vzyata' else -1)
        assert bal[z] in (0, 1), f'{z}: взята второй раз, не освободившись (двойная выдача), баланс {bal[z]}'
    assert sorted(z for z, n in bal.items() if n == 1) == sorted(r['z'] for r in vz), 'взятые в очереди и события «взята» расходятся'
    if pinki is not None:
        assert len(pinki) == len(vz), f'строк окнам {len(pinki)}, взятых {len(vz)}'
    sostoyaniya = {r['z']: r['sost'] for r in Q.spisok(c)}
    return vz, sostoyaniya


# ─────────────────────────── условие 1: одновременная выдача ───────────────────────────
CHILD = r'''
import json, os, sys, time
sys.path.insert(0, sys.argv[1])
import obhod_rabochie as O, ochered_rabochih as Q, raspredelenie_okon as R, vydacha_pula as VP
cfg = json.loads(sys.argv[2])
R.VKL = cfg['pul']
O.VYDACHA_VKL = cfg['napr']
while not os.path.exists(cfg['start']):
    time.sleep(0.002)
mode = cfg['mode']
pin = os.open(cfg['pinki'], os.O_WRONLY | os.O_APPEND | os.O_CREAT)
def zapusk(m, k, v=''):
    if mode == 'umeret':
        os._exit(9)
    os.write(pin, (k.replace('\n', ' ')[:200] + '\n').encode())
    return 0
c = Q.otkryt()
ved = {k: tuple(v) for k, v in cfg['ved'].items()}
rows = VP.vydacha_pula(cfg['stroki'], ved, {}, cfg['hod'], zapusk, {}, cfg['teper'], vkl=set(cfg['vkl']), Q=Q, c=c,
                       konf=R.proverit_konfig({}), resursy=R.razobrat_limity(cfg['limity']), zamok=(VP.BezZamka() if mode == 'bez_zamka' else None))
print(json.dumps([r['itog'] for r in (rows or [])], ensure_ascii=False))
'''


def _zapustit_potoki(mir, n, mode, stroki, vkl, teper):
    child = mir / 'child.py'
    child.write_text(CHILD, encoding='utf-8')
    start, pinki = mir / 'start.flag', mir / 'pinki.log'
    cfg = json.dumps(dict(pul=str(mir / 'pul.txt'), napr=str(mir / 'napr.txt'), start=str(start), pinki=str(pinki), mode=mode, stroki=stroki, ved=VED7,
                          hod=HOD_TIHIJ, teper=teper, vkl=list(vkl), limity=LIMITY), ensure_ascii=False)
    ps = [subprocess.Popen([sys.executable, '-I', '-B', str(child), DIREKTOR, cfg], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(os.environ)) for _ in range(n)]
    time.sleep(0.8)      # все процессы дошли до ожидания старта
    start.write_text('go', encoding='utf-8')
    itogi = []
    for p in ps:
        out, err = p.communicate(timeout=120)
        itogi.append((p.returncode, out.strip(), err.strip()))
    pk = pinki.read_text(encoding='utf-8').splitlines() if pinki.exists() else []
    return itogi, pk


OKNA8 = [okno_s(A(i)) for i in (1, 8, 9, 10, 11, 12, 13, 14)]


@pytest.mark.parametrize('mode', ['zamok', 'bez_zamka'])
def test_uslovie_1_vosem_processov_odnovremenno_dvojnoj_vydachi_net(mir, mode):
    """8 настоящих процессов, один старт. «zamok» — настоящий flock заливки; «bez_zamka» — замок отключён, держит ТОЛЬКО закрепление в базе (вторая линия защиты)."""
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501', 'Z502', prioritet=1)
    zadachi(c, 3, *[f'Z51{i}' for i in range(6)])
    zadachi(c, 5, 'Z520', 'Z521')
    itogi, pinki = _zapustit_potoki(mir, 8, mode, OKNA8, ('3', '5'), _t(7, 30))
    assert all(rc == 0 for rc, _o, _e in itogi), itogi
    vz, sost = _inv(c, pinki)
    assert vz, 'ни одна задача не выдана — проверка ничего не доказывает'
    assert len({r['ispolnitel'] for r in vz}) == len(vz)
    assert len(vz) <= len(OKNA8)
    assert all(s in ('gotova', 'vzyata') for s in sost.values()), 'задача пропала из готовых/взятых'
    assert sum(1 for s in sost.values() if s == 'vzyata') + sum(1 for s in sost.values() if s == 'gotova') == len(sost)
    if mode == 'zamok':
        skip = sum(1 for _rc, o, _e in itogi if 'замок заливки занят' in o)
        assert skip + sum(1 for _rc, o, _e in itogi if 'выдана' in o) >= 1      # кто-то выдал; проигравшие замок — пропустили круг строкой, а не выдали вторым потоком


def test_uslovie_1_povtornyj_krug_posle_gonki_ne_vydayot_zanyatym_oknam(mir):
    c = Q.otkryt()
    zadachi(c, 3, *[f'Z50{i}' for i in range(8)], prioritet=1)
    _zapustit_potoki(mir, 8, 'bez_zamka', OKNA8, ('3',), _t(7, 30))
    vz0, do = _inv(c)
    pinki = []
    rows = krug(c, OKNA8, vkl=('3',), calls=pinki, teper=_t(7, 40))
    vz1, posle = _inv(c)
    assert {r['z']: r['ispolnitel'] for r in vz0} == {r['z']: r['ispolnitel'] for r in vz1 if r['z'] in do and do[r['z']] == 'vzyata'}, 'занятые окна получили другую задачу'
    assert all(r['z'] is None or do[r['z']] == 'gotova' for r in rows if r['itog'] == 'выдана')


def test_uslovie_1_zamok_zalivki_zanyat_drugim_protsessom_krug_propuskaetsya_a_potom_vydayot(mir):
    """Замок держит ДРУГОЙ процесс (ручная заливка / замена c1): настоящий круг в чужом процессе строку пропускает и очередь не трогает; отпустили — выдаёт."""
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501', prioritet=1)
    with VP.Zamok() as z:
        assert z.vzyat
        itogi, pinki = _zapustit_potoki(mir, 2, 'zamok', [okno_s(A(1)), okno_s(A(8))], ('3',), _t(7, 30))
    assert all('замок заливки занят' in o for _rc, o, _e in itogi) and pinki == []
    assert _inv(c)[1] == {'Z500': 'gotova', 'Z501': 'gotova'}
    (mir / 'start.flag').unlink()
    itogi, pinki = _zapustit_potoki(mir, 1, 'zamok', [okno_s(A(1)), okno_s(A(8))], ('3',), _t(7, 40))
    assert len(pinki) == 2 and len(_inv(c, pinki)[0]) == 2


def test_uslovie_1_odno_okno_dve_zadachi_vtoraya_otkaz_i_indeks_ne_pustit_dazhe_syruyu_zapis(mir):
    import sqlite3
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    assert Q.vzyat_z(c, 'a1', 'Z500', teper=1000)
    with pytest.raises(Q.UzheVzyataError):
        Q.vzyat_z(c, 'a1', 'Z501', teper=1001)
    with pytest.raises(sqlite3.IntegrityError):      # вторая линия: даже грубая запись мимо кода упирается в уникальный индекс
        c.execute("UPDATE zadachi SET sost='vzyata', ispolnitel='a1' WHERE z='Z501'")
    assert _inv(c)[1] == {'Z500': 'vzyata', 'Z501': 'gotova'}


# ─────────────────────────── условие 2: перезапуск обхода посреди выдачи ───────────────────────────
def test_uslovie_2_protsess_gibnet_posle_zakrepleniya_zamok_otpuskaetsya_dublya_net(mir):
    """os._exit внутри «послать строку окну»: закрепление уже сохранено в базе, строки окну нет. Следующий обход: замок свободен (система отпустила), задача не уходит второму окну."""
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    itogi, pinki = _zapustit_potoki(mir, 1, 'umeret', [okno_s(A(1))], ('3',), _t(7, 30))
    assert itogi[0][0] == 9 and pinki == []
    vz, sost = _inv(c)
    assert sost == {'Z500': 'vzyata'} and vz[0]['ispolnitel'] == 'a1'
    zv = []
    rows = krug(c, [okno_s(A(1)), okno_s(A(8))], vkl=('3',), calls=zv, teper=_t(7, 50))
    assert not any('замок заливки занят' in r['itog'] for r in rows), 'замок не освободился после гибели процесса'
    assert zv == [] and _inv(c)[1] == {'Z500': 'vzyata'}      # второму окну задачу не отдали, первому строку не слали вслепую — двойной выдачи нет


def test_uslovie_2_zavisshaya_vzyataya_vidna_po_zastoyalis_i_vozvrashchaetsya_osvobodit(mir):
    """«Потерянная» после жёсткой гибели не теряется молча: видна по zastoyalis (взята, шага нет), osvobodit возвращает в готовые, следующий круг выдаёт её снова ровно одному окну."""
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    _zapustit_potoki(mir, 1, 'umeret', [okno_s(A(1))], ('3',), _t(7, 30))
    zastr = Q.zastoyalis(c, minut=15, teper=int(_t(8, 0)))
    assert [(x['z'], x['ispolnitel']) for x in zastr] == [('Z500', 'a1')]
    Q.osvobodit(c, 'Z500', 'obhod', 'выдача оборвалась (проверка условия 2)', teper=int(_t(8, 0)))
    assert _inv(c)[1] == {'Z500': 'gotova'}
    pk = []
    rows = krug(c, [okno_s(A(1)), okno_s(A(8))], vkl=('3',), calls=pk, teper=_t(8, 5))
    assert [r['itog'] for r in rows if r['z']] == ['выдана'] and len(pk) == 1 and _inv(c, pk)[1] == {'Z500': 'vzyata'}


def test_uslovie_2_isklyuchenie_vnutri_vydachi_vozvrashchaet_zadachu_i_otpuskaet_zamok(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')

    def padayu(m, k, v=''):
        raise KeyboardInterrupt('обход остановлен')

    with pytest.raises(KeyboardInterrupt):
        VP.vydacha_pula([okno_s(A(1))], VED7, {}, HOD_TIHIJ, padayu, {}, _t(7, 30), vkl={'3'}, Q=Q, c=c, konf=KONF, resursy=RES)
    assert _inv(c)[1] == {'Z500': 'gotova'}
    with VP.Zamok() as z:
        assert z.vzyat      # замок не остался занятым


# ─────────────────────────── условие 3: нехватка окон ───────────────────────────
def test_uslovie_3_okon_menshe_napravlenij_po_odnomu_raznym_lishnego_net(mir):
    c = Q.otkryt()
    for n in (3, 4, 5, 6, 7):
        zadachi(c, n, *[f'Z{n}0{i}' for i in range(4)], prioritet=1)
    ved = dict(VED7)
    pk = []
    rows = VP.vydacha_pula([okno_s(A(1), n='3'), okno_s(A(8), n='4'), okno_s(A(9), n='5')], ved, {}, HOD_TIHIJ,
                           lambda m, k, v='': pk.append((m, k)) or 0, {}, _t(7, 30), vkl={'3', '4', '5', '6', '7'}, Q=Q, c=c, konf=KONF, resursy=RES)
    vz, sost = _inv(c, pk)
    assert len(vz) == 3 and len({r['napr'] for r in vz}) == 3, 'на 3 окна — по одному из РАЗНЫХ направлений, а не три одному'
    assert sum(1 for s in sost.values() if s == 'gotova') == 20 - 3
    assert all(r['z'] is None for r in rows if 'нужно новое окно' in r['itog'])


def test_uslovie_3_nol_okon_nichego_ne_beryotsya(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501', prioritet=1)
    pk = []
    rows = krug(c, [], vkl=('3',), calls=pk)
    assert pk == [] and _inv(c)[1] == {'Z500': 'gotova', 'Z501': 'gotova'}
    assert all(r['z'] is None for r in rows)


def test_uslovie_3_okon_bolshe_chem_zadach_okna_ne_vydumyvayut_rabotu(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', prioritet=1)
    pk = []
    krug(c, OKNA8, vkl=('3',), calls=pk)
    vz, sost = _inv(c, pk)
    assert len(vz) == 1 and sost == {'Z500': 'vzyata'}


# ─────────────────────────── условие 4: недоступная машина ───────────────────────────
def _vydacha_obhoda(mir, monkeypatch, zv, rc_pinka=0, st=None):
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    calls = []
    zp = lambda m, k, v='': calls.append((m, k)) or rc_pinka  # noqa: E731
    rows, osh = O.vydacha_obhoda(st or [okno_s(A(1)), okno_s(A(8))], VED7, {}, HOD_TIHIJ, zp, {}, _t(7, 30), zapusk_vyvod=zv)
    return rows, osh, calls


def _oshibka(*a):
    raise OSError('ssh: connect to host pakardev: No route to host')


@pytest.mark.parametrize('zv', [_oshibka, lambda m, k, v='': (255, ''), lambda m, k, v='': (20, ''), lambda m, k, v='': (0, ''), lambda m, k, v='': (0, 'не то что ждали\nмусор 12 %'),
                                lambda m, k, v='': (255, LIMITY), lambda m, k, v='': (20, LIMITY)],
                         ids=['исключение ssh', 'код 255', 'таймаут 20', 'пусто', 'мусор', 'код 255 с текстом', 'таймаут с текстом'])
def test_uslovie_4_limity_mashin_ne_chitayutsya_vydacha_po_staromu_nichego_ne_teryaetsya(mir, monkeypatch, zv):
    (mir / 'napr.txt').write_text('3\n', encoding='utf-8')
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    rows, osh, calls = _vydacha_obhoda(mir, monkeypatch, zv)
    assert osh is None
    vyd = [r for r in rows if r['itog'] == 'выдана']
    assert vyd and all('из очереди направления' in r['hod'] for r in vyd), 'пул не должен включаться без данных о ресурсах'
    _inv(c, calls)


def test_uslovie_4_pul_bez_resursov_ne_trogaet_ocheredi_a_posle_vozvrata_resursov_rabotaet(mir, monkeypatch):
    (mir / 'napr.txt').write_text('3\n', encoding='utf-8')
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    assert krug(c, [okno_s(A(1)), okno_s(A(8))], resursy={}) is None and _inv(c)[1] == {'Z500': 'gotova', 'Z501': 'gotova'}
    assert krug(c, [okno_s(A(1)), okno_s(A(8))]) and len(_inv(c)[0]) == 2


def test_uslovie_4_mashina_okna_ne_otvechaet_na_stroku_zadacha_snova_gotova_i_dublya_net(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    pk = []
    rows = krug(c, [okno_s(A(1)), okno_s(A(8))], vkl=('3',), rc=255, calls=pk)
    assert pk and all('не дошла' in r['itog'] for r in rows if r['z'] or 'не дошла' in r['itog'])
    assert _inv(c)[1] == {'Z500': 'gotova', 'Z501': 'gotova'}


def test_uslovie_4_okno_ne_otvetilo_vovremya_zadacha_ostayotsya_za_oknom_i_ne_uhodit_vtoromu(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    pk = []
    rows = krug(c, [okno_s(A(1)), okno_s(A(8))], vkl=('3',), rc=20, calls=pk)
    assert [r['itog'] for r in rows if r['z']] and 'ответ не получен' in rows[0]['itog']
    assert _inv(c, pk)[1] == {'Z500': 'vzyata'}      # не потеряна и не отдана вторично: ведущему строка «проверьте окно»
    assert 'ответ не получен' in rows[0]['hod']
    pk2 = []
    krug(c, [okno_s(A(1)), okno_s(A(8))], vkl=('3',), calls=pk2, teper=_t(7, 50))
    assert pk2 == [] and _inv(c)[1] == {'Z500': 'vzyata'}


def test_uslovie_4_mashina_otsutstvuet_v_limitakh_ee_okna_vne_pula_a_drugie_rabotayut(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    tolko_common = R.razobrat_limity('common   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n')
    rows = krug(c, [okno_s(A(1)), okno_s('common:remlab-c9', mashina='common')], vkl=('3',), resursy=tolko_common)
    vz, _ = _inv(c)
    assert all(r['ispolnitel'] == 'c9' for r in vz), 'окно машины без данных о ресурсах не получает задачу'
    assert any('вне пула' in r['itog'] for r in rows)


# ─────────────────────────── условие 5: красный CI и устаревший файл c1 ───────────────────────────
C1_FAJL = 'remlab-logs/ochered-zhdut-c1.tsv'
C1_TEKST = '# sha\tkto\tzadacha\tprinyato\tstatus\nabc1234\ta2\tZ400\t06:00\tci_krasnyj\nabc1235\ta3\tZ401\t06:05\tzhdet\nabc1236\ta4\tZ402\t05:00\tkonflikt\n'


def test_uslovie_5_krasnyj_ci_i_staryj_fajl_c1_vydacha_ta_zhe_i_fajl_ne_otkryvaetsya(mir):
    dom = mir / 'dom'
    f = dom / C1_FAJL
    f.parent.mkdir(parents=True)
    f.write_text(C1_TEKST, encoding='utf-8')
    os.utime(f, (1000, 1000))      # файл устарел на десятилетие
    nablyudenie = []
    sled = {'idet': False}

    def hook(sob, args):
        if sled['idet'] and sob in ('open', 'os.listdir', 'os.scandir', 'glob.glob', 'os.stat'):
            nablyudenie.append(str(args[0]))
    sys.addaudithook(hook)

    def odin_krug(papka):
        os.environ['OCHERED_DB'] = str(papka / 'q.sqlite')
        c = Q.otkryt()
        zadachi(c, 3, 'Z500', 'Z501', 'Z502')
        pk = []
        sled['idet'] = True
        try:
            krug(c, [okno_s(A(1)), okno_s(A(8))], vkl=('3',), calls=pk)
        finally:
            sled['idet'] = False
        vz, sost = _inv(c, pk)
        return sorted(r['z'] for r in vz), sost

    s_c1 = odin_krug(mir)
    otkryto_s = [p for p in nablyudenie if 'zhdut' in p or 'c1.tsv' in p or 'sbornoj' in p]
    assert otkryto_s == [], f'пул открывал файл заливки: {otkryto_s}'
    f.unlink()
    (mir / 'bez').mkdir()
    bez_c1 = odin_krug(mir / 'bez')
    assert s_c1 == bez_c1, 'выдача зависит от файла c1 — а не должна'
    assert s_c1[0] == ['Z500', 'Z501'] and s_c1[1]['Z502'] == 'gotova'
    assert not f.exists() or f.read_text(encoding='utf-8') == C1_TEKST


def test_uslovie_5_fajl_c1_ne_menyaetsya_pri_krasnom_ci(mir):
    dom = mir / 'dom'
    f = dom / C1_FAJL
    f.parent.mkdir(parents=True)
    f.write_text(C1_TEKST, encoding='utf-8')
    os.utime(f, (1000, 1000))
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    krug(c, [okno_s(A(1)), okno_s(A(8))], vkl=('3',))
    assert f.read_text(encoding='utf-8') == C1_TEKST and os.path.getmtime(f) == 1000
    assert sorted(p.name for p in f.parent.iterdir()) == ['ochered-zhdut-c1.tsv'], 'пул создал рядом с файлом c1 лишние файлы'


def test_uslovie_5_modul_pula_ne_podklyuchaet_signal_sbornoj(mir):
    kod = 'import sys; sys.path.insert(0, sys.argv[1]); import vydacha_pula, raspredelenie_okon; print("signal_sbornoj" in sys.modules)'
    r = subprocess.run([sys.executable, '-I', '-B', '-c', kod, DIREKTOR], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() == 'False', (r.stdout, r.stderr[-300:])


# ─────────────────────────── условие 6: откат одной командой ───────────────────────────
def test_uslovie_6_net_fajla_flaga_i_nechitaemyj_fajl_prezhnyaya_vydacha(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    os.remove(mir / 'pul.txt')
    assert krug(c, [okno_s(A(1))], vkl=('3',)) is None and _inv(c)[1] == {'Z500': 'gotova'}
    (mir / 'pul.txt').mkdir()      # «файл» — каталог: прочитать нельзя
    assert krug(c, [okno_s(A(1))], vkl=('3',)) is None and _inv(c)[1] == {'Z500': 'gotova'}


def _komanda_iz_dokumenta(put, nachalo):
    s = open(put, encoding='utf-8').read()
    m = re.search(re.escape(nachalo) + r'[^`]*`([^`]+)`', s)
    assert m, f'в {put} нет команды после «{nachalo}»'
    return m.group(1)


def test_uslovie_6_printf_off_iz_pamyatki_vozvrashchaet_prezhnyuyu_vydachu(mir, monkeypatch):
    (mir / 'napr.txt').write_text('3\n', encoding='utf-8')
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    kom = _komanda_iz_dokumenta(VP.__file__, 'Откат: выдача — ')
    assert kom.startswith('printf off > ')
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501')
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zp = lambda m, k, v='': 0  # noqa: E731
    st = [okno_s(A(1)), okno_s(A(8))]
    rows, _ = O.vydacha_obhoda(st, VED7, {}, HOD_TIHIJ, zp, {}, _t(7, 30), zapusk_vyvod=zv)
    assert rows and all('из пула окон' in r['hod'] for r in rows if r['hod'])
    # команда из памятки — как есть, только файл пула во временной папке (~ = HOME теста)
    monkeypatch.setattr(R, 'VKL', '~/.local/state/remlab/vydacha-pul.txt')
    (mir / 'dom' / '.local' / 'state' / 'remlab').mkdir(parents=True, exist_ok=True)      # s23: журнал мерила пула уже мог создать папку
    (mir / 'dom' / '.local' / 'state' / 'remlab' / 'vydacha-pul.txt').write_text('on\n', encoding='utf-8')
    assert R.pul_vkluchen()
    r = subprocess.run(['bash', '-c', kom], env=dict(os.environ, HOME=str(mir / 'dom')), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and not R.pul_vkluchen()
    c.execute("UPDATE zadachi SET sost='gotova', ispolnitel=NULL")
    rows, _ = O.vydacha_obhoda(st, VED7, {}, HOD_TIHIJ, zp, {}, _t(8, 30), zapusk_vyvod=zv)
    vyd = [r for r in rows if r['hod']]
    assert vyd and all('из очереди направления' in r['hod'] for r in vyd), 'после «printf off» выдача должна быть прежней'


def test_uslovie_6_drop_index_iz_pamyatki_snimaet_indeks_dannye_cely_staryj_kod_rabotaet_novyj_stavit_snova(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500', 'Z501', 'Z502')
    Q.vzyat_z(c, 'a1', 'Z500', teper=1000)
    do = [tuple(r) for r in c.execute('SELECT * FROM zadachi ORDER BY id')]
    sobytiya_do = c.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0]
    c.close()
    baza = str(mir / 'q.sqlite')
    kom = _komanda_iz_dokumenta(VP.__file__, 'сперва снять индекс:').replace('/home/common/.local/share/remlab/ochered-rabochih.sqlite', baza)
    assert kom.startswith('python3 -c ') and baza in kom
    plan = os.path.join(REPO, '.memory_bank', 'plans', 'ai-direktor-ochered-sistema-01.md')
    if os.path.exists(plan):
        assert _komanda_iz_dokumenta(plan, 'откат КОДА — сперва ') == _komanda_iz_dokumenta(VP.__file__, 'сперва снять индекс:'), 'команда в плане и в коде разошлась'
    r = subprocess.run(['bash', '-c', kom], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    import sqlite3
    d = sqlite3.connect(baza)
    assert d.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='u_okno_aktivnaya'").fetchone()[0] == 0
    assert [tuple(x) for x in d.execute('SELECT * FROM zadachi ORDER BY id')] == do and d.execute('SELECT COUNT(*) FROM sobytiya').fetchone()[0] == sobytiya_do
    # старый код без индекса брал две задачи подряд одному окну — данные от этого не ломаются
    d.execute("UPDATE zadachi SET sost='vzyata', ispolnitel='a1' WHERE z='Z501'")
    d.commit()
    d.close()
    r2 = subprocess.run(['bash', '-c', kom], capture_output=True, text=True, timeout=30)
    assert r2.returncode == 0      # повтор команды безопасен (IF EXISTS)
    c2 = Q.otkryt()      # новая версия на базе с двумя взятыми у одного окна: индекс не ставится, работа не падает
    assert c2.execute("SELECT COUNT(*) FROM zadachi WHERE ispolnitel='a1' AND sost='vzyata'").fetchone()[0] == 2


def test_uslovie_6_posle_otkata_koda_i_vklyucheniya_snova_indeks_vozvrashchaetsya(mir):
    c = Q.otkryt()
    c.execute('DROP INDEX IF EXISTS u_okno_aktivnaya')
    assert c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='u_okno_aktivnaya'").fetchone()[0] == 0
    c.close()
    c2 = Q.otkryt()
    assert c2.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='u_okno_aktivnaya'").fetchone()[0] == 1


# ───────── дополнения по чужому глазу a16 (пробелы мутантов М2, М10, М12а, М16) ─────────
def test_uslovie_1_odnu_i_tu_zhe_zadachu_vtoroe_okno_ne_beryot(mir):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    assert Q.vzyat_z(c, 'a1', 'Z500', teper=1000, metka='vydacha')['ispolnitel'] == 'a1'
    assert Q.vzyat_z(c, 'a8', 'Z500', teper=1001, metka='vydacha') is None      # другое окно хочет ту же задачу — отказ, а не вторая выдача
    assert {r['z']: r['ispolnitel'] for r in Q.spisok(c)} == {'Z500': 'a1'}
    assert c.execute("SELECT COUNT(*) FROM sobytiya WHERE z='Z500' AND dejstvie='vzyata'").fetchone()[0] == 1


@pytest.mark.parametrize('soderzhimoe', ['yes', '1', 'true', 'onn', 'xon', 'off on', 'on off', 'on x', 'on # включено директором\n', 'on\non', '', '   \n', '\n\n'])
def test_uslovie_6_musor_v_flage_pula_prezhnyaya_vydacha(mir, soderzhimoe):
    (mir / 'pul.txt').write_text(soderzhimoe, encoding='utf-8')
    assert R.pul_vkluchen() is False
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    assert krug(c, [okno_s(A(1))], vkl=('3',)) is None and _inv(c)[1] == {'Z500': 'gotova'}


@pytest.mark.parametrize('soderzhimoe', ['on', 'on\n', 'ON', 'On\n', '  on  \n'])
def test_uslovie_6_flag_on_vklyuchaet_pul(mir, soderzhimoe):
    (mir / 'pul.txt').write_text(soderzhimoe, encoding='utf-8')
    assert R.pul_vkluchen() is True


def test_uslovie_4_resursy_mashin_napryamuyu_isklyuchenie_ssh_kod_i_musor_dayut_pustoe(mir):
    def padayu(m, k, v=''):
        raise OSError('ssh: нет связи')

    assert VP.resursy_mashin(padayu) == {}
    assert VP.resursy_mashin(lambda m, k, v='': (255, LIMITY)) == {}
    assert VP.resursy_mashin(lambda m, k, v='': (0, 'мусор без цифр')) == {}
    assert set(VP.resursy_mashin(lambda m, k, v='': (0, LIMITY))) == {'algor', 'common'}


def test_uslovie_2_isklyuchenie_vnutri_zakrepleniya_otkatyvaet_tranzakciyu_zadacha_gotova(mir, monkeypatch):
    c = Q.otkryt()
    zadachi(c, 3, 'Z500')
    nastoyashchij = Q._log

    def boom(*a, **k):
        raise RuntimeError('диск полон между UPDATE и записью события')

    monkeypatch.setattr(Q, '_log', boom)
    with pytest.raises(RuntimeError):
        Q.vzyat_z(c, 'a1', 'Z500', teper=1000, metka='vydacha')
    assert _inv(c)[1] == {'Z500': 'gotova'} and not c.in_transaction      # COMMIT вместо ROLLBACK оставил бы задачу взятой без события
    monkeypatch.setattr(Q, '_log', nastoyashchij)
    assert Q.vzyat_z(c, 'a1', 'Z500', teper=1001, metka='vydacha')['sost'] == 'vzyata'      # окно не заблокировано


def test_uslovie_3_tri_svobodnyh_okna_bez_raboty_v_svoem_napravlenii_pri_nehvatke_raznosyatsya_po_napravleniyam(mir):
    """Мутант чужого глаза: «все окна — одному направлению» (счёт назначенных в круге не учитывается). Минимум каждого направления 2 (по умолчанию), свободных окон 3 (в их направлении работы нет)."""
    c = Q.otkryt()
    for n in (3, 4, 5):
        zadachi(c, n, *[f'Z{n}0{i}' for i in range(4)], prioritet=1)
    pk = []
    VP.vydacha_pula([okno_s(A(1), n='7'), okno_s(A(8), n='7'), okno_s(A(9), n='7')], VED7, {}, HOD_TIHIJ, lambda m, k, v='': pk.append((m, k)) or 0, {}, _t(7, 30),
                    vkl={'3', '4', '5', '7'}, Q=Q, c=c, konf=KONF, resursy=RES)
    vz, _sost = _inv(c, pk)
    assert len(vz) == 3 and len({r['napr'] for r in vz}) == 3, [r['napr'] for r in vz]      # по одному из РАЗНЫХ направлений, а не два-три одному
