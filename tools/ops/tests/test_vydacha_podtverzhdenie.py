"""Z180-ochered-s8 (c6; plan-n1 п.8): выдача без потерь. Настоящая очередь (SQLite во временной папке); подставные — окна (строки обхода), ХОД, время, отправка в окно.
1) выдача обходом без «приступил» ≥10 мин — окно в простоях, в мере (сводка простоев) и в списке директору, а не «занято»/«выдано»;
2) быстрая сдача снимает замок «не чаще раза в 15 мин» и 15-минутное «про окно в ХОД»; 3) зависимость от непринятой задачи шаг не кладёт; 4) слабый адрес окна не выдаёт."""
import datetime as _dt
import os
import re
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import napolnit_ochered as N  # noqa: E402
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import svodka_prostoev as SP  # noqa: E402
import vydacha_pula as VP  # noqa: E402

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
KONF = R.proverit_konfig({})
MIN = 60


def t(chas, minuta):
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


T = int(t(10, 30))


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def gotova(c, z, napr=3, t0=None):
    Q.dobavit(c, z, napr, kto='c2', prioritet=5, tekst=f'задача {z}', teper=(t0 or T - 7200))


def vydano_obhodom(c, z, kto, minut_nazad, napr=3):
    """Задачу z обход взял за окном kto minut_nazad мин назад (метка выдачи) — окно ещё ничего не сделало."""
    gotova(c, z, napr)
    assert Q.vzyat(c, kto, napr=napr, teper=T - minut_nazad * MIN, metka=Q.METKA_VYDACHA)['z'] == z


def okno_s(n, mins=12, napr='3', vid='prostoj'):
    return dict(mashina='algor', okno=f'work:remlab-a{n}', vid=vid, minuty=mins, last='', z='Z177', napravlenie=napr, vedN=napr)


HOD_TIHIJ = '[10:00] c2 → директору: готово\n'


# ───────────── 1. выдача без ответа окна ─────────────
def test_vydacha_bez_otveta_10_min_i_menshe(c):
    vydano_obhodom(c, 'Z500', 'a1', 11)
    r = O.vydachi_bez_otveta(c, Q, HOD_TIHIJ, T)
    assert list(r) == ['a1'] and r['a1'][0]['z'] == 'Z500' and r['a1'][0]['napr'] == 3 and r['a1'][0]['minut'] == 11
    c2 = Q.otkryt(str(os.environ['OCHERED_DB']) + '.2')
    vydano_obhodom(c2, 'Z501', 'a1', 9)
    assert O.vydachi_bez_otveta(c2, Q, HOD_TIHIJ, T) == {}      # 9 мин — рано
    c3 = Q.otkryt(str(os.environ['OCHERED_DB']) + '.3')
    vydano_obhodom(c3, 'Z502', 'a1', 10)
    assert list(O.vydachi_bez_otveta(c3, Q, HOD_TIHIJ, T)) == ['a1']      # ровно 10 мин — уже без ответа (граница «≥10»)


def test_okno_napisalo_v_hod_posle_vydachi_znachit_pristupilo(c):
    vydano_obhodom(c, 'Z500', 'a1', 15)
    assert O.vydachi_bez_otveta(c, Q, '[10:20] a1 ВЗЯЛ Z500 · срок 11:00\n', T) == {}
    assert O.vydachi_bez_otveta(c, Q, '[10:20] a2 ВЗЯЛ Z500 · срок 11:00\n', T) != {}      # написало ДРУГОЕ окно — не считается
    assert O.vydachi_bez_otveta(c, Q, '[10:05] a1 ВЗЯЛ Z500\n', T) != {}      # строка за 25 мин — ДО выдачи, не ответ на неё


def test_shag_zhdu_sdacha_v_ocheredi_tozhe_otvet(c):
    vydano_obhodom(c, 'Z500', 'a1', 15)
    Q.shag(c, 'Z500', 'a1', 'начал', teper=T - 5 * MIN)
    assert O.vydachi_bez_otveta(c, Q, HOD_TIHIJ, T) == {}
    vydano_obhodom(c, 'Z501', 'a2', 15)
    Q.zhdet(c, 'Z501', 'a2', 'жду слот', teper=T - 5 * MIN)
    assert 'a2' not in O.vydachi_bez_otveta(c, Q, HOD_TIHIJ, T)


def test_ruchnaya_vzyatost_ne_vydacha_obhodom(c):
    gotova(c, 'Z500')
    Q.vzyat(c, 'a1', napr=3, teper=T - 20 * MIN)      # окно взяло само (без метки выдачи)
    assert O.vydachi_bez_otveta(c, Q, HOD_TIHIJ, T) == {}


def test_sboj_chteniya_ne_valit_a_ocheredi_net(c):
    assert O.vydachi_bez_otveta(None, Q, HOD_TIHIJ, T) == {} and O.vydachi_bez_otveta(c, None, HOD_TIHIJ, T) == {}

    class Slomano:
        def execute(self, *a, **k):
            raise RuntimeError('нет базы')
    assert O.vydachi_bez_otveta(Slomano(), Q, HOD_TIHIJ, T) == {}


# в простое / в мере / в списке директору
def klass(c, stroki, hod=HOD_TIHIJ):
    return SP.klassifikatsiya(stroki, [dict(r) for r in Q.spisok(c)], VED7, {}, hod, c, Q, T)


def test_okno_bez_otveta_v_prostoe_a_ne_zanyato(c):
    vydano_obhodom(c, 'Z500', 'a1', 12)
    o = klass(c, [okno_s(1)])
    assert [(x['klass'], x['napr']) for x in o] == [('bez_otveta', '3')]


def test_okno_otvetilo_ostayotsya_zanyato(c):
    vydano_obhodom(c, 'Z500', 'a1', 12)
    assert [x['klass'] for x in klass(c, [okno_s(1)], hod='[10:24] a1 ВЗЯЛ Z500\n')] == ['zanyato']


def test_vydacha_9_minut_nazad_poka_zanyato(c):
    vydano_obhodom(c, 'Z500', 'a1', 9)
    assert [x['klass'] for x in klass(c, [okno_s(1)])] == ['zanyato']


def test_okno_s_zhivoj_zadachej_i_bez_otveta_zanyato(c):
    gotova(c, 'Z501')
    Q.vzyat_z(c, 'a1', 'Z501', teper=T - 40 * MIN)
    Q.zhdet(c, 'Z501', 'a1', 'жду слот', teper=T - 30 * MIN)      # окно ждёт по одной задаче (это разрешено) …
    vydano_obhodom(c, 'Z500', 'a1', 12)                           # … и ему выдали вторую, на которую оно не ответило
    assert [x['klass'] for x in klass(c, [okno_s(1)])] == ['zanyato']      # у окна есть ещё взятая, не только выдача без ответа — не трогаем


def test_zamer_schitaet_bez_otveta_v_prostoj_po_napravleniyu_i_pechataet(c):
    vydano_obhodom(c, 'Z500', 'a1', 12)
    sp = SP.novoe(T)
    SP.zamer(sp, klass(c, [okno_s(1, mins=4)]), T + 240)
    assert sp['bo'] == {'3': 4.0} and sp['zan'] == 0.0 and sp['ust'] == {} and sp['pust'] == {}
    tab = R.potrebnost([dict(r) for r in Q.spisok(c)], KONF)
    st = SP.stroka_hod(sp, tab, KONF)
    assert 'простой 4 мин (устранимый 0, без ответа на выдачу 4)' in st and 'Окна не ответили на выдачу' in st and ": 4 мин." in st
    assert 'заняты задачей (не простой) 0 мин' in st
    # слово ВЫДАЧА в строке сводки не должно появляться: обход иначе примет её за выдачу окну (урок f3d)
    assert not re.search(r'ВЗЯЛ|ВЫДАЧА|СДАЛ|СДАН|ЖДУ|ГОТОВО', st.upper()) and not re.search(r'Z\d', st)


def test_stroka_bez_bez_otveta_ne_izmenilas(c):
    gotova(c, 'Z500')
    sp = SP.novoe(T)
    SP.zamer(sp, klass(c, [okno_s(1, mins=4)]), T + 240)
    st = SP.stroka_hod(sp, R.potrebnost([dict(r) for r in Q.spisok(c)], KONF), KONF)
    assert 'без ответа' not in st and 'не ответили' not in st and 'простой 4 мин (устранимый 4, ждал до 4)' in st


def test_pechat_okon_znaet_klass():
    assert 'без ответа на выдачу' in SP.pechat_okon([dict(okno='algor work:remlab-a1', minuty=12, klass='bez_otveta', napr='3')])[0]


# тревога директору
def bv(okna_mins, hod, bez_otveta=(), **kw):
    stroki = [dict(mashina='algor', okno=f'work:remlab-{o}', vid='prostoj', minuty=m, last='', z='Z177', napravlenie='3', vedN='3') for o, m in okna_mins]
    return O.bez_vydachi(stroki, hod, VED7, {}, T, bez_otveta=bez_otveta, **kw)


HOD_VYDACHA = '[10:17] ВЫДАЧА a9: Z500 (из очереди направления 3, обход) — задача\n'


def test_vydacha_v_hod_opravdyvala_okno_teper_net_esli_ne_otvetilo():
    assert bv([('a9', 25)], HOD_VYDACHA) is None      # как раньше: ВЫДАЧА в ХОД есть — «без выдачи» не считается
    k, tx = bv([('a9', 25)], HOD_VYDACHA, bez_otveta={'algor work:remlab-a9'})
    assert k == 'dir bez-vydachi' and 'a9 25 мин (окно не ответило на выдачу)' in tx


def test_bez_otveta_popadaet_i_do_porogа_15_minut():
    assert bv([('a9', 12)], HOD_VYDACHA) is None
    k, tx = bv([('a9', 12)], HOD_VYDACHA, bez_otveta={'algor work:remlab-a9'})
    assert 'a9 12 мин (окно не ответило на выдачу)' in tx


def test_chuzhoe_okno_i_okna_v_etom_kruge_ne_zatronuty():
    assert bv([('a9', 25)], HOD_VYDACHA, bez_otveta={'algor work:remlab-a1'}) is None
    assert bv([('a9', 25)], HOD_VYDACHA, bez_otveta={'algor work:remlab-a9'}, vydany={'algor work:remlab-a9'}) is None      # ВЫДАЧА ушла в этом круге


def test_stroka_direktoru_ne_chitaetsya_kak_vydacha_okna():
    k, tx = bv([('a9', 25)], HOD_VYDACHA, bez_otveta={'algor work:remlab-a9'})
    assert 'ВЫДАЧА' not in tx.upper().replace('БЕЗ ВЫДАЧИ', '')      # иначе следующий круг примет эту строку за выдачу a9 и снимет тревогу
    sleduyushchaya = HOD_VYDACHA + f'[10:30] ИИ-директор {tx}\n'
    assert bv([('a9', 25)], sleduyushchaya.replace(HOD_VYDACHA, ''), bez_otveta={'algor work:remlab-a9'}) is not None


def test_okna_bez_otveta_obertka(c):
    vydano_obhodom(c, 'Z500', 'a1', 12)
    stroki = [okno_s(1), okno_s(2)]
    assert O.okna_bez_otveta(stroki, HOD_TIHIJ, T) == {'algor work:remlab-a1'}
    assert O.okna_bez_otveta([okno_s(1, vid='zanyat')], HOD_TIHIJ, T) == set()      # окно не простаивает — не в списке
    assert O.okna_bez_otveta(stroki, '', T) == set()      # ХОД не прочитан — молчим


def test_okna_bez_otveta_sboj_ne_valit(monkeypatch, c):
    def vzryv(*a, **k):
        raise RuntimeError('база')
    monkeypatch.setattr(Q, 'otkryt_chtenie', vzryv)
    assert O.okna_bez_otveta([okno_s(1)], HOD_TIHIJ, T) == set()


# ───────────── 2. быстрая сдача снимает замок ─────────────
K = 'vyd algor work:remlab-a1'


def test_zamok_15_min_derzhit_bez_sdachi(c):
    assert O.vydacha_derzhit({K: T - 3 * MIN}, K, 'a1', HOD_TIHIJ, T, c) is True
    assert O.vydacha_derzhit({K: T - 14 * MIN}, K, 'a1', HOD_TIHIJ, T, c) is True      # граница: 14 мин держит, 15 — нет
    assert O.vydacha_derzhit({K: T - 12 * MIN}, K, 'a1', HOD_TIHIJ, T, c) is True
    assert O.vydacha_derzhit({K: T - 15 * MIN}, K, 'a1', HOD_TIHIJ, T, c) is False
    assert O.vydacha_derzhit({}, K, 'a1', HOD_TIHIJ, T, c) is False


def test_posle_bystroj_sdachi_zamok_snyat(c):
    vydano_obhodom(c, 'Z500', 'a1', 5)
    Q.sdat(c, 'Z500', 'a1', 'сделано', teper=T - 2 * MIN)
    hod = '[10:25] ВЫДАЧА a1: Z500 (из очереди направления 3, обход) — задача\n'
    assert O.vydacha_derzhit({K: T - 5 * MIN}, K, 'a1', hod, T, c) is False      # и замок sost, и строка ВЫДАЧА старше сдачи — не держат


def test_sdacha_do_vydachi_zamok_ne_snimaet(c):
    gotova(c, 'Z400')
    Q.vzyat_z(c, 'a1', 'Z400', teper=T - 30 * MIN)
    Q.sdat(c, 'Z400', 'a1', 'старое', teper=T - 10 * MIN)      # сдача внутри 15-минутного окна поиска, но РАНЬШЕ выдачи (она 5 мин назад)
    assert O.posledn_sdacha_okna(c, 'a1', T) == T - 10 * MIN
    assert O.vydacha_derzhit({K: T - 5 * MIN}, K, 'a1', HOD_TIHIJ, T, c) is True


def test_chuzhaya_sdacha_zamok_ne_snimaet(c):
    gotova(c, 'Z400')
    Q.vzyat_z(c, 'a2', 'Z400', teper=T - 30 * MIN)
    Q.sdat(c, 'Z400', 'a2', 'сдал другой', teper=T - 2 * MIN)
    assert O.vydacha_derzhit({K: T - 5 * MIN}, K, 'a1', HOD_TIHIJ, T, c) is True


def test_novaya_vzyal_posle_sdachi_derzhit(c):
    vydano_obhodom(c, 'Z500', 'a1', 6)
    Q.sdat(c, 'Z500', 'a1', 'сделано', teper=T - 4 * MIN)
    hod = '[10:25] ВЫДАЧА a1: Z500 (обход)\n[10:28] a1 ВЗЯЛ Z600 · срок 11:30\n'
    assert O.vydacha_derzhit({K: T - 6 * MIN}, K, 'a1', hod, T, c) is True      # после сдачи окно взяло другое — тронуть нельзя


def test_hod_bez_sdachi_derzhit_kak_ranshe(c):
    hod = '[10:27] ВЫДАЧА a1: Z500 (из очереди направления 3, обход)\n'
    assert O.vydacha_derzhit({}, K, 'a1', hod, T, c) is True


def test_sboj_ocheredi_derzhit_kak_ranshe():
    hod = '[10:27] ВЫДАЧА a1: Z500 (обход)\n'

    class Slomano:
        def execute(self, *a, **k):
            raise RuntimeError('нет базы')
    assert O.vydacha_derzhit({K: T - 3 * MIN}, K, 'a1', hod, T, Slomano()) is True
    assert O.vydacha_derzhit({}, K, 'a1', hod, T, None) is True


def test_hod_pro_okno_ne_ranshe_chto_pomeshayet_tolko_novym():
    h = '[10:20] a1 ВЗЯЛ Z5 · срок 11:00\n'
    assert O.hod_pro_okno(h, 'a1', T) is True
    assert O.hod_pro_okno(h, 'a1', T, ne_ranshe_min=3) is False      # сдача 3 мин назад — строка 10 мин назад старше её
    assert O.hod_pro_okno(h, 'a1', T, ne_ranshe_min=12) is True       # сдача 12 мин назад — строка позже


def vydacha_krug(c, hod, sost, s=None):
    vyzovy = []
    rows = O.vydacha_kruga([s or okno_s(1)], VED7, {}, hod, lambda m, k, v='': vyzovy.append((m, k)) or 0, sost, T, vkl={'all'}, Q=Q, c=c)
    return rows, vyzovy


def test_vydacha_kruga_posle_bystroj_sdachi_vydayot_novuyu(c):
    vydano_obhodom(c, 'Z500', 'a1', 5)
    Q.sdat(c, 'Z500', 'a1', 'сделано', teper=T - 2 * MIN)
    gotova(c, 'Z501')
    hod = '[10:25] ВЫДАЧА a1: Z500 (из очереди направления 3, обход) — задача\n'
    rows, vyzovy = vydacha_krug(c, hod, {K: T - 5 * MIN})
    assert [(r['z'], r['itog']) for r in rows] == [('Z501', 'выдана')] and len(vyzovy) == 1


def test_vydacha_kruga_bez_sdachi_zamok_derzhit(c):
    vydano_obhodom(c, 'Z500', 'a1', 5)
    gotova(c, 'Z501')
    hod = '[10:25] ВЫДАЧА a1: Z500 (из очереди направления 3, обход) — задача\n'
    rows, vyzovy = vydacha_krug(c, hod, {K: T - 5 * MIN})
    assert [r for r in rows if not r.get('molch')] == [] and vyzovy == []
    assert len(rows) == 1 and rows[0]['itog'].startswith('не выдаю: у окна взята активная задача') and rows[0]['itog'].endswith('блокирует Z500')


def test_pul_okna_posle_bystroj_sdachi(c):
    vydano_obhodom(c, 'Z500', 'a1', 5)
    Q.sdat(c, 'Z500', 'a1', 'сделано', teper=T - 2 * MIN)
    hod = '[10:25] ВЫДАЧА a1: Z500 (из пула окон, направление 3, обход) — задача\n'
    gody, _ = VP.okna_pula([okno_s(1)], VED7, {}, hod, {K: T - 5 * MIN}, T, c, Q, (), KONF)
    assert [s['okno'] for s in gody] == ['work:remlab-a1']
    c2 = Q.otkryt(str(os.environ['OCHERED_DB']) + '.2')
    vydano_obhodom(c2, 'Z500', 'a1', 5)
    gody, _ = VP.okna_pula([okno_s(1)], VED7, {}, hod, {K: T - 5 * MIN}, T, c2, Q, (), KONF)
    assert gody == []      # без сдачи — «на отдыхе»


# ───────────── 3. зависимость от непринятой задачи ─────────────
def test_zavisimost_tolko_ot_prinyatoj(c):
    for z in ('Z700', 'Z701', 'Z702', 'Z703', 'Z704'):
        gotova(c, z)
    Q.vzyat_z(c, 'a1', 'Z701', teper=T - 600)
    Q.vzyat_z(c, 'a2', 'Z702', teper=T - 600)
    Q.sdat(c, 'Z702', 'a2', 'сдал', teper=T - 300)
    Q.vzyat_z(c, 'a3', 'Z703', teper=T - 600)
    Q.sdat(c, 'Z703', 'a3', 'сдал', teper=T - 300)
    Q.prinyat(c, 'Z703', 'r13', teper=T - 100)
    pr = N.prinyatye_z(Q.spisok(c))
    assert pr == frozenset({'Z703'})      # готова, взята, на приёмке — НЕ принятые: шаг, зависящий от них, не кладётся


def test_zavisimost_v_otbore_shaga_ne_kladyotsya_do_prinyatiya():
    kand = [dict(z='Z800-s2', zavisit=('Z800-s1',), napr=3, prior=3, tekst='шаг 2', brief='b', ist='plan')]
    import inspect
    sig = inspect.signature(N.otobrat)
    assert 'prinyatye' in sig.parameters      # зависимость сверяется с принятыми — это контракт отбора (содержательные случаи — test_napolnenie_gotov)


# ───────────── 4. слабый адрес окна не выдаёт ─────────────
def test_slabyj_adres_ne_vydayot(c):
    gotova(c, 'Z500')
    s = dict(mashina='algor', okno='work:remlab-a1', vid='prostoj', minuty=12, last='', z='Z177', napravlenie='3')      # без шапки: только реестр (слабый признак)
    rows, vyzovy = vydacha_krug(c, HOD_TIHIJ, {}, s)
    assert vyzovy == [] and rows and rows[0]['itog'].startswith('не выдаю: направление окна определено слабым признаком')


def test_pul_slabyj_adres_ne_beryot(c):
    s = dict(mashina='algor', okno='work:remlab-a1', vid='prostoj', minuty=12, last='', z='Z177', napravlenie='3')
    gody, otsev = VP.okna_pula([s], VED7, {}, HOD_TIHIJ, {}, T, c, Q, (), KONF)
    assert gody == [] and otsev and 'не определено надёжно' in otsev[0][1]


# ───────────── подключение ─────────────
def test_podklyucheno_v_obhode_i_pule():
    istochnik = open(os.path.join(os.path.dirname(O.__file__), 'obhod_rabochie.py'), encoding='utf-8').read()
    assert istochnik.count('bez_otveta=okna_bez_otveta(stroki, hod_tekst, teper)') == 2      # основной круг и проба --vydacha-suho
    assert 'vydacha_derzhit(sost, k, kto, hod_tekst, teper, c)' in istochnik
    assert 'O.vydacha_prichina(' in open(os.path.join(os.path.dirname(O.__file__), 'vydacha_pula.py'), encoding='utf-8').read()
