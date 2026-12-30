"""Z180-ochered-s14 (a12, Astra по выдаче 30.12): тревога «сухо» — два штатных круга подряд «сухо: выдал бы Z» на ВЫКЛЮЧЕННОМ направлении → одна ❗ строка директору
«Автовыдача выключена №N. За M мин пропущено K возможностей выдачи. окно → Z… Включение: vydacha-vkl N»; повтор раз в 30 мин; сброс при включении или исчезновении спроса;
явный --vydacha-suho — тишина; сбой чтения не роняет обход; режим «выдача: 1,3 · пул: выкл» — постоянной строкой в сводке директора.
Настоящая очередь (SQLite во временной папке) там, где нужен настоящий круг выдачи; подставные — только tmux/ssh, время и состояние."""
import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402

T0 = 1_800_000_000.0
KRUG = 300.0      # штатный круг обхода — 5 мин


@pytest.fixture(autouse=True)
def vremennoe_zhivoe(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))


def suho(okno, z, napr=3):
    return dict(okno=f'algor work:remlab-{okno}', napr=napr, z=z, itog=f'сухо: выдал бы {z}', hod=None, pusta=False)


def kruzhok(rows, sost, t, vkl=None, **kw):
    """Тревога круга + запись директору как в main (с лимитом повтора); → (строки тревоги, записи в ХОД)."""
    zapisi = []
    itogi = []
    for kl, tx, raz in O.vydacha_suho_trevoga(rows, sost, t, vkl=vkl, **kw):
        itogi += O.pisat_direktoru([(kl, tx)], lambda m, k, v='': zapisi.append(k) or 0, sost, t, raz_min=raz)
    return itogi, zapisi


# ───────────── пороги и тексты ─────────────
def test_pervyj_krug_tishina_vtoroj_odna_stroka_s_oknami_i_z():
    sost = {}
    rows = [suho('a1', 'Z500'), suho('a8', 'Z501')]
    itogi, zap = kruzhok(rows, sost, T0)
    assert itogi == [] and zap == []
    itogi, zap = kruzhok(rows, sost, T0 + KRUG)
    assert len(itogi) == 1 and len(zap) == 1 and itogi[0][1] == 'записано в ХОД'
    tx = itogi[0][0]
    assert tx.startswith('❗ Автовыдача выключена №3. За 5 мин пропущено 2 возможностей выдачи. ')
    assert 'algor work:remlab-a1 → Z500' in tx and 'algor work:remlab-a8 → Z501' in tx and tx.endswith('Включение: vydacha-vkl 3')


def test_tretij_krug_v_te_zhe_30_min_tishina_posle_30_min_snova():
    sost = {}
    rows = [suho('a1', 'Z500')]
    kruzhok(rows, sost, T0)
    assert len(kruzhok(rows, sost, T0 + KRUG)[1]) == 1
    itogi, zap = kruzhok(rows, sost, T0 + 2 * KRUG)
    assert zap == [] and itogi[0][1] == 'недавно писали'      # третий круг — тишина (пишет не чаще раза в 30 мин)
    assert kruzhok(rows, sost, T0 + KRUG + 29 * 60)[1] == []
    assert len(kruzhok(rows, sost, T0 + KRUG + 31 * 60)[1]) == 1      # через 30 мин условие всё ещё есть — повтор


def test_dve_napravleniya_dve_otdelnye_stroki():
    sost = {}
    rows = [suho('a1', 'Z500', 3), suho('a9', 'Z700', 6)]
    kruzhok(rows, sost, T0)
    itogi, zap = kruzhok(rows, sost, T0 + KRUG)
    assert len(zap) == 2 and any('№3' in t for t, _ in itogi) and any('№6' in t for t, _ in itogi)


def test_spisok_obrezan_i_chislo_vozmozhnostej_chestnoe():
    sost = {}
    rows = [suho(f'a{i}', f'Z{600 + i}') for i in range(1, 10)]
    kruzhok(rows, sost, T0)
    tx = kruzhok(rows, sost, T0 + KRUG)[0][0][0]
    assert 'пропущено 9 возможностей' in tx and 'и ещё 3' in tx and tx.count('→') == 6


# ───────────── когда молчим и когда сбрасываем ─────────────
def test_napravlenie_vklyucheno_tishina_i_schyot_zanovo():
    sost = {}
    rows = [suho('a1', 'Z500')]
    kruzhok(rows, sost, T0)
    assert kruzhok(rows, sost, T0 + KRUG, vkl={'3'})[1] == [] and 'vs' in sost and '3' not in sost['vs']
    assert kruzhok(rows, sost, T0 + 2 * KRUG)[1] == []      # снова с первого круга после «выключили обратно»
    assert len(kruzhok(rows, sost, T0 + 3 * KRUG)[1]) == 1


def test_vklyuchenie_snimaet_taymer_povtora_novaya_volna_srazu():
    sost = {}
    rows = [suho('a1', 'Z500')]
    kruzhok(rows, sost, T0)
    assert len(kruzhok(rows, sost, T0 + KRUG)[1]) == 1 and 'vsuho 3' in sost
    kruzhok([], sost, T0 + 2 * KRUG, vkl={'all'})
    assert 'vsuho 3' not in sost
    kruzhok(rows, sost, T0 + 3 * KRUG)
    assert len(kruzhok(rows, sost, T0 + 4 * KRUG)[1]) == 1      # новая волна — сразу, не ждём остаток 30 мин


def test_spros_ischez_mezhdu_krugami_schyot_zanovo_no_taymer_povtora_ostayotsya():
    sost = {}
    rows = [suho('a1', 'Z500')]
    kruzhok(rows, sost, T0)
    kruzhok([], sost, T0 + KRUG)
    assert sost['vs'] == {}
    assert kruzhok(rows, sost, T0 + 2 * KRUG)[1] == []      # снова первый круг, а не второй
    assert len(kruzhok(rows, sost, T0 + 3 * KRUG)[1]) == 1


def test_ne_suhie_stroki_ne_schitayutsya():
    sost = {}
    rows = [dict(okno='algor work:remlab-a1', napr=3, z='Z500', itog='выдана', hod='ВЫДАЧА a1: Z500', pusta=False),
            dict(okno='algor work:remlab-a8', napr=3, z=None, itog='сухо: очередь направления 3 пуста', hod=None, pusta=True),
            dict(okno='algor work:remlab-a9', napr=3, z=None, itog='не выдана: x', hod=None, pusta=False)]
    kruzhok(rows, sost, T0)
    assert kruzhok(rows, sost, T0 + KRUG)[1] == []


def test_yavnyj_suho_tishina_i_sostoyanie_ne_trogaem():
    sost = {}
    rows = [suho('a1', 'Z500')]
    assert O.vydacha_suho_trevoga(rows, sost, T0, suho=True) == [] and O.vydacha_suho_trevoga(rows, sost, T0 + KRUG, suho=True) == [] and sost == {}


def test_povtornyj_vyzov_v_predelah_2_min_ne_schitaetsya_vtorym_krugom():
    sost = {}
    rows = [suho('a1', 'Z500')]
    kruzhok(rows, sost, T0)
    assert kruzhok(rows, sost, T0 + 30)[1] == [] and sost['vs']['3']['k'] == 1


def test_sboj_chteniya_ne_roniaet_obhod(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError('нет чтения')
    monkeypatch.setattr(O, 'vydacha_vkl', boom)
    assert O.vydacha_suho_trevoga([suho('a1', 'Z500')], {}, T0) == []
    assert O.vydacha_suho_trevoga(5, {}, T0) == [] and O.vydacha_suho_trevoga([None], {}, T0) == []
    assert O.vydacha_suho_trevoga([suho('a1', 'Z500')], 'не словарь', T0) == []
    assert O.rezhim_vydachi() == 'выдача: ? · пул: выкл'


# ───────────── режим выдачи и пула ─────────────
def test_rezhim_stroka():
    assert O.rezhim_vydachi() == 'выдача: выкл · пул: выкл'
    assert O.rezhim_vydachi(vkl={'3', '1'}, pul=False) == 'выдача: 1,3 · пул: выкл'
    assert O.rezhim_vydachi(vkl={'all'}, pul=True) == 'выдача: все · пул: вкл'
    assert O.rezhim_vydachi(vkl=set(), pul=True) == 'выдача: выкл · пул: вкл'


def test_rezhim_chitaet_faily(tmp_path):
    d = tmp_path / 'dom' / '.local' / 'state' / 'remlab'
    d.mkdir(parents=True)
    (d / 'vydacha-napr.txt').write_text('7 1\n', encoding='utf-8')
    (d / 'vydacha-pul.txt').write_text('on\n', encoding='utf-8')
    assert O.rezhim_vydachi() == 'выдача: 1,7 · пул: вкл'


# ───────────── настоящий круг выдачи и main ─────────────
def stroka_okna(okno_='work:remlab-a1', mins=12, n='3'):
    return dict(mashina='algor', okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}


def test_nastoyashchij_krug_vydachi_daet_suhie_stroki_i_trevoga_srabatyvaet_na_nih(tmp_path):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая')
    Q.dobavit(c, 'Z501', 3, kto='c2', tekst='вторая')
    sost = {}
    for k in range(2):
        rows = O.vydacha_kruga([stroka_okna('work:remlab-a1'), stroka_okna('work:remlab-a8', 14)], VED7, {}, '[07:05] c2 → директору: готово\n', lambda *a, **kw: 0, {}, T0 + k * KRUG,
                               vkl=set(), Q=Q, c=c)
        assert [r['itog'] for r in rows] == ['сухо: выдал бы Z500', 'сухо: выдал бы Z500']
        itogi = O.vydacha_suho_trevoga(rows, sost, T0 + k * KRUG, vkl=set())
    assert len(itogi) == 1 and 'Включение: vydacha-vkl 3' in itogi[0][1]
    assert {x['z'] for x in Q.spisok(c)} == {'Z500', 'Z501'} and all(x['sost'] == 'gotova' for x in Q.spisok(c))      # круг ничего не взял


def _main(tmp_path, monkeypatch, capsys, okna, argv=(), sost=None):
    monkeypatch.setattr(O, 'MASHINY', ('algor',))
    monkeypatch.setattr(O, 'STATE', str(tmp_path / 'st.json'))
    monkeypatch.setattr(O, 'WFILE', str(tmp_path / 'zh.json'))
    monkeypatch.setattr(O, 'ZADACHI', (str(tmp_path / 'net.tsv'),))
    monkeypatch.setattr(O, 'vedushchie', lambda put=None: VED7)
    monkeypatch.setattr(O, 'chitat_hod', lambda zv, *a, **k: '[18:00] c2 → директору: готово\n')
    if sost is not None:
        (tmp_path / 'st.json').write_text(json.dumps(sost), encoding='utf-8')
    vyvod = '@@@NOW 18:05\n' + ''.join(okna)
    calls = []

    def zapusk(m, k, v='', taimaut=0):
        calls.append((m, k))
        if k.startswith('find '):
            return 0, '14\n', ''
        if m == 'algor' and k == 'bash -s':
            return 0, vyvod, ''
        return 0, '', ''

    monkeypatch.setitem(sys.modules, 'napr', types.SimpleNamespace(zapusk=zapusk))
    assert O.main(list(argv)) == 0
    return capsys.readouterr().out, calls


def _okno_a8():
    tail = ['● Готово, сдал', '✻ Cooked for 21s · done 5:40 PM', '❯ ', '  ⏵⏵ auto mode on (shift+tab to cycle)']
    return '@@@W|work|remlab-a8|@1|/home/pakar/igor/remlab\n' + '\n'.join(tail) + '\n@@@Z\n[рабочий a8 №3 от c2] Z286\n@@@M\n\n@@@V\n\n'


def _v_hod(calls, tekst):
    return [k for m, k in calls if m == 'pakardev' and 'hod_vremya.py' in k and tekst in k]


def test_main_dva_obhoda_na_vyklyuchennom_odna_strochka_direktoru_i_rezhim_v_svodke(tmp_path, monkeypatch, capsys):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая по плану')
    out, calls = _main(tmp_path, monkeypatch, capsys, [_okno_a8()])
    assert 'РЕЖИМ ВЫДАЧИ: выдача: выкл · пул: выкл' in out and not _v_hod(calls, 'Автовыдача выключена')      # первый обход — тишина
    st = json.loads((tmp_path / 'st.json').read_text(encoding='utf-8'))
    for v in st['vs'].values():      # «прошло 5 минут» между обходами
        v['t0'] -= KRUG
        v['last'] -= KRUG
    out2, calls2 = _main(tmp_path, monkeypatch, capsys, [_okno_a8()], sost=st)
    assert len(_v_hod(calls2, 'Автовыдача выключена №3')) == 1 and 'Включение: vydacha-vkl 3' in ''.join(k for _m, k in calls2) and 'выдача (тревога): ❗ Автовыдача выключена №3' in out2
    assert [x['sost'] for x in Q.spisok(c)] == ['gotova']
    st2 = json.loads((tmp_path / 'st.json').read_text(encoding='utf-8'))
    for v in st2['vs'].values():
        v['t0'] -= KRUG
        v['last'] -= KRUG
    out3, calls3 = _main(tmp_path, monkeypatch, capsys, [_okno_a8()], sost=st2)
    assert not _v_hod(calls3, 'Автовыдача выключена')      # третий обход в те же 30 мин — тишина


def test_main_vklyucheno_napravlenie_tishina(tmp_path, monkeypatch, capsys):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая')
    d = tmp_path / 'dom' / '.local' / 'state' / 'remlab'
    d.mkdir(parents=True)
    (d / 'vydacha-napr.txt').write_text('3\n', encoding='utf-8')
    out, calls = _main(tmp_path, monkeypatch, capsys, [_okno_a8()])
    assert 'РЕЖИМ ВЫДАЧИ: выдача: 3 · пул: выкл' in out and not _v_hod(calls, 'Автовыдача выключена') and 'выдача (тревога)' not in out


def test_main_yavnyj_vydacha_suho_tishina_i_sostoyanie_ne_pishetsya(tmp_path, monkeypatch, capsys):
    c = Q.otkryt()
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='первая')
    for _ in range(2):
        out, calls = _main(tmp_path, monkeypatch, capsys, [_okno_a8()], argv=['--vydacha-suho'])
        assert 'Автовыдача выключена' not in out and not _v_hod(calls, 'Автовыдача') and 'РЕЖИМ ВЫДАЧИ' not in out
    assert not (tmp_path / 'st.json').exists()
