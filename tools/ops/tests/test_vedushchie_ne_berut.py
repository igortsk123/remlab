"""Z180-ochered-s39 (директор 06:42, r13): ведущие не берут задачи из очереди без имени Z.
(1) vzyat (выбор из очереди) для окна из obhod_rabochie.vedushchie() — отказ «ведущий — распиши ≥3 шага / прими вердикты»; рабочему — выдача как раньше;
(2) vzyat_z по имени Z ведущему — выдача (свои пункты: сборные c1, r12/c3) + событие для строки в ХОД «ведущий <окно> взял по имени <Z>», рабочему — без события;
(3) пинок окну из vedushchie() — «распиши ≥3 шага / прими вердикты; vzyat не звать», рабочему — прежний про vzyat; вопрос — как был.
Список ведущих — один источник с пулом (O.vedushchie + O.korotkoe); второго списка в очереди нет. Настоящая очередь (SQLite во временной папке)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
T0 = 1_800_000_000
pytestmark = pytest.mark.vedushchie_nastoyashchie


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)      # тот же источник, что у пула: sessii.tsv → {N: (машина, окно)}


@pytest.fixture
def c():
    return Q.otkryt()


def dob(c, z, napr=5):
    Q.dobavit(c, z, napr, kto='c2', prioritet=3, tekst='бриф', teper=T0 - 3600)


def sobytiya(c, dejstvie):
    return [(e['kto'], e['z']) for e in c.execute('SELECT kto, z FROM sobytiya WHERE dejstvie=?', (dejstvie,))]


# ───── (1) vzyat без имени ─────
def test_vzyat_vedushchemu_otkaz_zadacha_ostayotsya_gotovoj(c):
    dob(c, 'Z900')
    with pytest.raises(Q.VedushchijError) as e:
        Q.vzyat(c, 'r12', napr=5, teper=T0)
    assert 'распиши ≥3 шага' in str(e.value) and 'prinyat/vernut' in str(e.value)
    assert isinstance(e.value, Q.OcheredError)      # CLI даёт код 4, как у прочих нарушений правила
    assert c.execute("SELECT sost FROM zadachi WHERE z='Z900'").fetchone()['sost'] == 'gotova'


@pytest.mark.parametrize('kto', ['r12', 'R12', 'work:remlab-a2', 'common:remlab-c1', 'a5'])
def test_vzyat_lyubomu_vedushchemu_otkaz_v_lyuboj_zapisi(c, kto):
    dob(c, 'Z901')
    with pytest.raises(Q.VedushchijError):
        Q.vzyat(c, kto, napr=5, teper=T0)


def test_vzyat_rabochemu_a16_vydacha_kak_ranshe(c):
    dob(c, 'Z902')
    z = Q.vzyat(c, 'a16', napr=5, teper=T0)
    assert z['z'] == 'Z902' and z['ispolnitel'] == 'a16'
    assert sobytiya(c, Q.VEDUSHCHIJ_VZYAL) == []


def test_spisok_vedushchih_odin_istochnik_s_pulom(c, monkeypatch):
    """Ведущим считается окно из O.vedushchie(): сменили sessii.tsv — сменилось и правило очереди (своего списка нет)."""
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: {'5': ('router', 'рабочие:r99')})
    dob(c, 'Z903')
    with pytest.raises(Q.VedushchijError):
        Q.vzyat(c, 'r99', napr=5, teper=T0)
    assert Q.vzyat(c, 'r12', napr=5, teper=T0)['ispolnitel'] == 'r12'      # старый ведущий в sessii.tsv больше не числится


def test_net_spiska_ne_padaem(c, monkeypatch):
    """sessii.tsv нет/сломан → vedushchie() пусто или ошибка → очередь работает как раньше (не блокируем всех из-за списка)."""
    def boom(put=None):
        raise RuntimeError('нет файла')
    monkeypatch.setattr(O, 'vedushchie', boom)
    dob(c, 'Z904')
    assert Q.vzyat(c, 'r12', napr=5, teper=T0)['z'] == 'Z904'


# ───── (2) vzyat_z по имени ─────
def test_vzyat_z_po_imeni_vedushchemu_vydacha_i_sobytie(c):
    dob(c, 'Z910')
    z = Q.vzyat_z(c, 'r12', 'Z910', teper=T0)
    assert z['z'] == 'Z910' and z['ispolnitel'] == 'r12'
    assert sobytiya(c, Q.VEDUSHCHIJ_VZYAL) == [('r12', 'Z910')]


def test_vzyat_z_po_imeni_rabochemu_a16_bez_sobytiya(c):
    dob(c, 'Z911')
    assert Q.vzyat_z(c, 'a16', 'Z911', teper=T0)['ispolnitel'] == 'a16'
    assert sobytiya(c, Q.VEDUSHCHIJ_VZYAL) == []


def test_vzyat_z_vydacha_pula_vedushchemu_ne_pishet_stroku(c):
    """Задачу, которую выдал обход (metka vydacha), строкой «ведущий взял по имени» не дублируем: у обхода своя строка выдачи."""
    dob(c, 'Z912')
    Q.vzyat_z(c, 'r12', 'Z912', teper=T0, metka=Q.METKA_VYDACHA)
    assert sobytiya(c, Q.VEDUSHCHIJ_VZYAL) == []


def test_stroka_v_hod_dlya_r12_i_net_dlya_a16(c):
    dob(c, 'Z913')
    dob(c, 'Z914')
    Q.vzyat_z(c, 'r12', 'Z913', teper=T0)
    Q.vzyat_z(c, 'a16', 'Z914', teper=T0)
    rows = O.vedushchij_vzyal_stroki(c, T0 + 60)
    assert [k for k, _ in rows] == ['ved-vzyal r12 Z913']
    assert rows[0][1].startswith('ведущий r12 взял по имени Z913 (№5)') and 'a16' not in rows[0][1]
    assert O.vedushchij_vzyal_stroki(c, T0 + 61 * 60) == []      # старше часа — уже не пишем


def test_stroka_v_hod_odna_na_vedushchego_i_z(c):
    dob(c, 'Z915')
    Q.vzyat_z(c, 'r12', 'Z915', teper=T0)
    Q.osvobodit(c, 'Z915', 'obhod', 'окно упало', teper=T0 + 10)
    Q.vzyat_z(c, 'r12', 'Z915', teper=T0 + 20)
    assert [k for k, _ in O.vedushchij_vzyal_stroki(c, T0 + 60)] == ['ved-vzyal r12 Z915']


# ───── (3) пинок ─────
def test_pinok_vedushchemu_raspishi_a_rabochemu_vzyat():
    tv = O.tekst_pinka_okna('рабочие:r12', VED7, False, 14)
    assert 'распиши ≥3 шага' in tv and 'prinyat / vernut' in tv and 'vzyat не звать' in tv and '`ochered-rabochih vzyat --kto' not in tv and '14 мин' in tv
    tr = O.tekst_pinka_okna('work:remlab-a16', VED7, False, 14)
    assert '`ochered-rabochih vzyat --kto <твоё окно> --napr <N>`' in tr and 'распиши' not in tr and '14 мин' in tr
    assert O.tekst_pinka_okna('work:remlab-a2', VED7, False, 7) == O.PINOK_VED_TEKST.format(m=7)      # любая запись окна ведущего: 'work:remlab-a2' = a2


def test_pinok_vopros_ostayotsya_kak_byl_i_dlya_vedushchego():
    assert O.tekst_pinka_okna('рабочие:r12', VED7, True, 11) == O.VOPROS_TEKST.format(m=11)
    assert O.tekst_pinka_okna('work:remlab-a16', VED7, True, 11) == O.VOPROS_TEKST.format(m=11)


def test_lestnica_shlyot_vedushchemu_svoj_pinok_a_rabochemu_prezhnij():
    vyz = []
    sost = {}
    sv = dict(mashina='router', okno='рабочие:r12', vid='prostoj', minuty=7, last='', z='', napravlenie='5')
    sr = dict(mashina='algor', okno='work:remlab-a16', vid='prostoj', minuty=7, last='', z='Z1', napravlenie='3')
    O.lestnica([sv, sr], VED7, {}, lambda m, k, v: vyz.append((m, k)) or 0, 1e6, sost)
    by = {m: k for m, k in vyz}
    assert 'распиши ≥3 шага' in by['router'] and 'распиши' not in by['algor'] and 'ochered-rabochih vzyat --kto' in by['algor']


# ───── хвост по мутантам c8 (приёмка s39): повторный пинок, проводка из main, except в обёртке ─────
def _zap_prostoya(teper, n, minut=20):
    return {'ep_t': teper - minut * 60, 'r1': teper - 6 * 60, 'r1_t': teper - 6 * 60, 'r1_n': n, 'r2': teper - 5 * 60, 'm': minut, 't': teper - 60}


def test_povtornyj_pinok_vedushchemu_tot_zhe_svoj_tekst_do_predela():
    teper = 1e6
    sv = dict(mashina='router', okno='рабочие:r12', vid='prostoj', minuty=20, last='', z='', napravlenie='5')
    sr = dict(mashina='algor', okno='work:remlab-a16', vid='prostoj', minuty=20, last='', z='Z1', napravlenie='3')
    vyz = []
    sost = {'lest router рабочие:r12': _zap_prostoya(teper, 1), 'lest algor work:remlab-a16': _zap_prostoya(teper, 1)}
    rows = O.lestnica([sv, sr], VED7, {}, lambda m, k, v: vyz.append((m, k)) or 0, teper, sost, est_rezultat=lambda s, t0: False)
    by = {m: k for m, k in vyz}
    assert 'распиши ≥3 шага' in by['router'] and 'распиши' not in by['algor'] and 'ochered-rabochih vzyat --kto' in by['algor']      # повтор — тем же текстом по роли
    assert sost['lest router рабочие:r12']['r1_n'] == 2 and sost['lest algor work:remlab-a16']['r1_n'] == 2
    assert any('повтор 2' in (r['okno'] or '') for r in rows)
    vyz.clear()
    sost = {'lest router рабочие:r12': _zap_prostoya(teper, O.POVTOR_BEZ_REZULTATA_MAKS)}
    O.lestnica([sv], VED7, {}, lambda m, k, v: vyz.append((m, k)) or 0, teper, sost, est_rezultat=lambda s, t0: False)
    assert not [1 for m, k in vyz if 'распиши ≥3 шага' in k]      # предел повторов — молчим
    assert sost['lest router рабочие:r12']['r1_n'] == O.POVTOR_BEZ_REZULTATA_MAKS


def test_stroka_vedushchego_idyot_v_hod_iz_main_odin_raz_v_sutki():
    import inspect
    src = inspect.getsource(O.main)
    i = src.index('vedushchij_vzyal_obhoda(teper)')
    blok = src[i:src.index('svodka_obhoda(', i)]
    assert 'pisat_direktoru(' in blok and 'raz_min=24 * 60' in blok and 'vv_rows' in blok      # проводка есть именно в main, суточный дедуп
    vyz, sost = [], {}
    kl, tx = ('ved-vzyal r12 Z916', 'ведущий r12 взял по имени Z916 (№5) · не из очереди: закреплено директором/ведущим')
    itog = O.pisat_direktoru([(kl, tx)], lambda m, k, v: vyz.append((m, k)) or 0, sost, T0, raz_min=24 * 60)
    assert itog == [(tx, 'записано в ХОД')] and vyz[0][0] == 'pakardev' and 'ведущий r12 взял по имени Z916' in vyz[0][1]
    assert O.pisat_direktoru([(kl, tx)], lambda m, k, v: vyz.append((m, k)) or 0, sost, T0 + 3600, raz_min=24 * 60) == [(tx, 'недавно писали')] and len(vyz) == 1


def test_obertka_vzyal_lyuboj_sboj_v_stroku_a_ne_padenie(monkeypatch, c):
    dob(c, 'Z917')
    Q.vzyat_z(c, 'r12', 'Z917', teper=T0)
    rows, osh = O.vedushchij_vzyal_obhoda(T0 + 60)
    assert osh is None and [k for k, _ in rows] == ['ved-vzyal r12 Z917']      # рабочий путь: строка есть
    for isklyuchenie in (RuntimeError('boom'), OSError('диск'), ValueError('x'), Q.sqlite3.OperationalError('нет базы')):      # узкий except пропустил бы не-sqlite
        def vz(_put=None, _e=isklyuchenie):
            raise _e
        monkeypatch.setattr(Q, 'otkryt_chtenie', vz)
        rows, osh = O.vedushchij_vzyal_obhoda(T0 + 60)
        assert rows == [] and osh.startswith(type(isklyuchenie).__name__ + ':')
    monkeypatch.setattr(Q, 'dostupna', lambda: False)
    assert O.vedushchij_vzyal_obhoda(T0 + 60) == ([], None)      # не на router — тишина без ошибки
