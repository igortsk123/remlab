"""Z4340 · kopii_ochered: связь уборщика копий (Z4339) с очередью и окнами — какие копии чьи, занятость окна, запрет новой копии при < 20 ГБ до возврата 30 ГБ.
На временном репозитории (настоящий git, без сети и без очереди; очередь — список записей как у `ochered-rabochih spisok --json`).
  python -m pytest tools/ops/tests/test_kopii_ochered.py -q
"""
import io
import json
import os
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'direktor'))
import uborka_kopij_v3 as U  # noqa: E402
import kopii_ochered as K  # noqa: E402


def git(cwd, *a):
    return subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def zap(z, sost, okno='p9', sha=None, zhdet=None):
    return {'z': z, 'sost': sost, 'ispolnitel': okno, 'zhdet_prichina': zhdet, 'rezultat': ('сдана. SHA %s ветка x' % sha) if sha else None}


@pytest.fixture
def stend(tmp_path, monkeypatch):
    for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE'):
        monkeypatch.delenv(k, raising=False)
    repo, korn, papka = tmp_path / 'repo', tmp_path / 'wt', tmp_path / 'sost'
    repo.mkdir()
    korn.mkdir()
    git(repo, 'init', '-q', '-b', 'main')
    (repo / 'kod.txt').write_text('1\n')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'a')

    def kopiya(imya):
        git(repo, 'worktree', 'add', '-q', '--detach', str(korn / imya), 'main')
        return korn / imya

    return dict(repo=repo, korn=str(korn), papka=str(papka), kopiya=kopiya, tmp=tmp_path)


def po_imeni(tab):
    return {k['kopiya']: k for k in tab}


# ───────────── категория копии по очереди ─────────────
@pytest.mark.parametrize('imya,zapis,ozhid', [
    ('p9-Z1', zap('Z1', 'vzyata'), 'v-rabote'),
    ('p9-Z1', zap('Z1', 'vzyata', zhdet='жду cpu1'), 'zhdet'),
    ('p9-Z1', zap('Z1', 'na_priemke'), 'na-priemke'),
    ('p9-Z1', zap('Z1', 'vozvrashchena'), 'vozvrat'),
    ('p9-Z1', zap('Z1', 'prinyata'), 'prinyata'),
    ('p9-Z1', zap('Z1', 'gotova'), 'gotova'),
    ('p9-Z1', zap('Z1', 'snyata'), 'snyata'),
    ('p9-Z1', zap('Z1', 'kakoe-to'), 'neizvestnoe-sost'),
    ('p9-Z1', None, 'net-v-ocheredi'),
    ('c1-h119', None, 'poezd'),
    ('c1-Z5', zap('Z5', 'prinyata', okno='c1'), 'poezd'),
    ('z87-kopiya', None, 'neizvestnaya'),
])
def test_kategoriya(imya, zapis, ozhid):
    assert K.kategoriya(imya, zapis) == ozhid


def test_nuzhna_i_svobodna_ne_peresekayutsya():
    assert not set(K.NUZHNA) & set(K.SVOBODNA)
    assert set(K.SVOBODNA) == {'prinyata', 'snyata'}
    assert {'v-rabote', 'zhdet', 'na-priemke', 'vozvrat', 'poezd', 'neizvestnaya', 'net-v-ocheredi'} <= set(K.NUZHNA)


def test_ochered_v_lyubom_vide():
    a = [zap('Z1', 'vzyata'), {'sost': 'x'}]
    assert set(K.zapisi_ochered(a)) == {'Z1'}
    assert set(K.zapisi_ochered({'zadachi': a})) == {'Z1'} and set(K.zapisi_ochered({'spisok': a})) == {'Z1'}
    assert K._zz({'Z1': a[0]}) == {'Z1': a[0]}
    assert K._zz({}) == {} and K._zz([]) == {}


# ───────────── какие копии чьи ─────────────
def test_tablica_okno_z_sost_sha(stend):
    for n in ('p9-Z10', 'p9-Z11', 'p12-Z12', 'c1-h119', 'z87-kopiya'):
        stend['kopiya'](n)
    sha = 'ab' * 20
    och = [zap('Z10', 'na_priemke', 'p9', sha), zap('Z11', 'prinyata', 'p9', 'cd' * 20), zap('Z12', 'vzyata', 'p12')]
    t = po_imeni(K.tablica_kopij(stend['korn'], och))
    assert set(t) == {'p9-Z10', 'p9-Z11', 'p12-Z12', 'c1-h119', 'z87-kopiya'}
    assert (t['p9-Z10']['okno'], t['p9-Z10']['z'], t['p9-Z10']['sost'], t['p9-Z10']['sha_sdachi']) == ('p9', 'Z10', 'na_priemke', sha)
    assert t['p9-Z10']['nuzhna'] and not t['p9-Z10']['mozhno_zanovo'] and t['p9-Z10']['chistaya'] is None
    assert t['p12-Z12']['nuzhna'] and t['p12-Z12']['kategoriya'] == 'v-rabote'
    assert t['p9-Z11']['kategoriya'] == 'prinyata' and not t['p9-Z11']['nuzhna'] and t['p9-Z11']['chistaya'] and t['p9-Z11']['mozhno_zanovo']
    assert t['c1-h119']['kategoriya'] == 'poezd' and t['c1-h119']['nuzhna'] and not t['c1-h119']['mozhno_zanovo']
    assert t['z87-kopiya']['kategoriya'] == 'neizvestnaya' and t['z87-kopiya']['nuzhna']


def test_prinyataya_s_pravkami_ne_dlya_novoj_zadachi(stend):
    d = stend['kopiya']('p9-Z11')
    (d / 'moe.txt').write_text('не сохранено\n')
    t = po_imeni(K.tablica_kopij(stend['korn'], [zap('Z11', 'prinyata', 'p9')]))['p9-Z11']
    assert t['kategoriya'] == 'prinyata' and t['chistaya'] is False and not t['mozhno_zanovo']
    (d / 'moe.txt').write_text('')
    git(d, 'checkout', '-q', '--', '.')
    os.remove(d / 'moe.txt')
    assert po_imeni(K.tablica_kopij(stend['korn'], [zap('Z11', 'prinyata', 'p9')]))['p9-Z11']['mozhno_zanovo'] is True


def test_chuzhaya_zadacha_pomechena(stend):
    stend['kopiya']('p9-Z10')
    t = po_imeni(K.tablica_kopij(stend['korn'], [zap('Z10', 'vzyata', 'p12')]))['p9-Z10']
    assert t['chuzhaya'] is True and t['ispolnitel'] == 'p12' and t['okno'] == 'p9'
    assert po_imeni(K.tablica_kopij(stend['korn'], [zap('Z10', 'vzyata', 'p9')]))['p9-Z10']['chuzhaya'] is False
    assert po_imeni(K.tablica_kopij(stend['korn'], []))['p9-Z10']['chuzhaya'] is False


# ───────────── занятость окон ─────────────
def test_zanyatost_okon(stend):
    for n in ('p9-Z10', 'p9-Z11', 'p9-Z13', 'p12-Z12', 'c1-h1'):
        stend['kopiya'](n)
    och = [zap('Z10', 'vzyata', 'p9'), zap('Z11', 'prinyata', 'p9'), zap('Z13', 'na_priemke', 'p9'), zap('Z12', 'vzyata', 'p12', zhdet='cpu1'),
           zap('Z20', 'vzyata', 'p15'), zap('Z22-priemka', 'vzyata', 'p9'), zap('Z30', 'gotova', None)]
    tab = K.tablica_kopij(stend['korn'], och)
    o = K.zanyatost_okon(tab, och)
    assert set(o) == {'p9', 'p12', 'p15'}                              # c1 (поезд) — не окно рабочих, очередь без исполнителя — не окно
    assert o['p9']['zanyato'] is True and o['p9']['vzyato'] == ['Z10'] and o['p9']['na_priemke'] == ['Z13'] and o['p9']['priemki'] == ['Z22-priemka']
    assert (o['p9']['kopij'], o['p9']['predel'], o['p9']['mest']) == (3, 3, 0) and o['p9']['svobodnye'] == ['p9-Z11']
    assert o['p12']['zanyato'] is False and o['p12']['zhdet'] == ['Z12'] and o['p12']['vzyato'] == [] and o['p12']['mest'] == 2     # «жду» окно не занимает
    assert o['p15'] == dict(o['p15'], zanyato=True, vzyato=['Z20'], kopij=0, mest=3, kopii=[], svobodnye=[])                           # окно без копий: взято, копий нет


# ───────────── можно ли новую копию ─────────────
def vzyat(stend, och, sv, okno='p9', z='Z20', **kw):
    return K.reshenie_vzyat(okno, z, stend['korn'], och, stend['papka'], svobodno=lambda p: sv, **kw)


def test_mnogo_mesta_novaya_kopiya_mozhno(stend):
    stend['kopiya']('p9-Z10')
    r = vzyat(stend, [zap('Z10', 'vzyata')], 100.0)
    assert (r['novaya_kopiya'], r['kod'], r['zapret'], r['ispolzovat']) == (True, 0, False, None)
    assert 'новая копия разрешена' in r['stroka_hod'] and r['stroka_hod'].startswith('p9 → Z20 взята')
    sl = [json.loads(x) for x in open(os.path.join(stend['papka'], K.ZHURNAL), encoding='utf-8')]
    assert len(sl) == 1 and sl[0]['okno'] == 'p9' and sl[0]['z'] == 'Z20' and sl[0]['novaya'] is True and sl[0]['kod'] == 0


def test_mesto_est_svobodnaya_kopiya_ne_navyazyvaetsya(stend):
    stend['kopiya']('p9-Z11')
    r = vzyat(stend, [zap('Z11', 'prinyata')], 100.0)
    assert r['novaya_kopiya'] is True and r['ispolzovat'] is None and r['svobodnye_kopii'] == ['p9-Z11']   # место есть — новая копия разрешена, чужая-«свободная» не назначается


def test_menshe_20_gb_bez_novoj_kopii_v_svobodnoj(stend):
    stend['kopiya']('p9-Z10')
    stend['kopiya']('p9-Z11')
    och = [zap('Z10', 'vzyata'), zap('Z11', 'prinyata')]
    r = vzyat(stend, och, 19.9)
    assert (r['novaya_kopiya'], r['kod'], r['zapret']) == (False, 4, True)
    assert r['ispolzovat'] == 'p9-Z11' and r['svobodnye_kopii'] == ['p9-Z11']
    assert 'БЕЗ новой копии' in r['stroka_hod'] and 'p9-Z11' in r['stroka_hod'] and '19.9 ГБ' in r['stroka_hod'] and '30 ГБ' in r['stroka_hod']
    assert U.chitat_sost(stend['papka'])['zapret'] is True


def test_menshe_20_gb_svobodnoj_net_zhdat_uborshchika(stend):
    stend['kopiya']('p9-Z10')
    r = vzyat(stend, [zap('Z10', 'vzyata')], 12.0)
    assert r['novaya_kopiya'] is False and r['ispolzovat'] is None and r['kod'] == 4
    assert 'БЕЗ новой копии' in r['stroka_hod'] and 'ждать уборщика' in r['stroka_hod']


def test_gisterezis_20_30(stend):
    stend['kopiya']('p9-Z10')
    och = [zap('Z10', 'vzyata')]
    assert vzyat(stend, och, 19.0)['zapret'] is True
    assert vzyat(stend, och, 25.0)['zapret'] is True and vzyat(stend, och, 25.0)['novaya_kopiya'] is False    # между 20 и 30 — как было
    assert vzyat(stend, och, 29.99)['zapret'] is True
    r = vzyat(stend, och, 30.0)
    assert r['zapret'] is False and r['novaya_kopiya'] is True
    assert vzyat(stend, och, 25.0)['zapret'] is False                                                          # после возврата 30 ГБ — снова можно до падения ниже 20
    assert vzyat(stend, och, 20.0)['novaya_kopiya'] is True and vzyat(stend, och, 19.99)['novaya_kopiya'] is False


def test_zapret_obshchij_s_sozdat_uborshchika(stend):
    stend['kopiya']('p9-Z10')
    vzyat(stend, [zap('Z10', 'vzyata')], 15.0)
    rc, msg = U.sozdat('p12', 'Z50', stend['korn'], str(stend['repo']), 'main', stend['papka'], svobodno=lambda p: 25.0)
    assert rc == 4 and 'запрещены' in msg and not os.path.exists(os.path.join(stend['korn'], 'p12-Z50'))
    U.pisat_sost(stend['papka'], {'zapret': False})
    assert U.sozdat('p12', 'Z50', stend['korn'], str(stend['repo']), 'main', stend['papka'], svobodno=lambda p: 40.0)[0] == 0
    assert vzyat(stend, [], 25.0, okno='p12', z='Z51')['zapret'] is False                                        # состояние запрета — одно на оба


def test_predel_kopij_okna(stend):
    for n in ('p9-Z10', 'p9-Z11', 'p9-Z12'):
        stend['kopiya'](n)
    och = [zap('Z10', 'vzyata'), zap('Z11', 'na_priemke'), zap('Z12', 'prinyata')]
    r = vzyat(stend, och, 100.0)
    assert (r['novaya_kopiya'], r['kod'], r['zapret']) == (False, 3, False)
    assert r['ispolzovat'] == 'p9-Z12' and 'предел 3' in r['prichina'] and 'БЕЗ новой копии' in r['stroka_hod']
    assert vzyat(stend, och, 100.0, okno='p12', z='Z21')['novaya_kopiya'] is True                                # другое окно — своё место


def test_zamok_zanyat_novuyu_ne_sozdayu(stend):
    stend['kopiya']('p9-Z10')
    with U.Zamok(stend['papka'], zhdat_s=0):
        r = vzyat(stend, [zap('Z10', 'vzyata')], 100.0, zhdat_s=0)
    assert r['kod'] == 7 and r['novaya_kopiya'] is False and 'замок' in r['prichina'] and 'БЕЗ новой копии' in r['stroka_hod']


def test_svobodnaya_kopiya_chuzhogo_okna_ne_predlagaetsya(stend):
    stend['kopiya']('p12-Z11')
    r = vzyat(stend, [zap('Z11', 'prinyata', 'p12')], 10.0, okno='p9', z='Z20')
    assert r['ispolzovat'] is None and r['svobodnye_kopii'] == []


def test_nepravilnye_imena(stend):
    for okno, z in (('p9', 'Z'), ('P9', 'Z1'), ('p9', 'z1'), ('', 'Z1'), ('p9', 'Z1-priemka'), ('p9-x', 'Z1')):
        with pytest.raises(ValueError):
            vzyat(stend, [], 100.0, okno=okno, z=z)


def test_zapisat_false_nichego_ne_pishet(stend):
    r = vzyat(stend, [], 10.0, zapisat=False)
    assert r['zapret'] is True and not os.path.exists(os.path.join(stend['papka'], K.ZHURNAL)) and not os.path.exists(os.path.join(stend['papka'], 'sost.json'))


# ───────────── командная строка ─────────────
def test_cli_tablica_zanyatost_vzyat(stend, monkeypatch, capsys):
    stend['kopiya']('p9-Z10')
    stend['kopiya']('p9-Z11')
    f = stend['tmp'] / 'ochered.json'
    f.write_text(json.dumps([zap('Z10', 'vzyata'), zap('Z11', 'prinyata')]), encoding='utf-8')
    monkeypatch.setattr(U, 'svobodno_gb', lambda p: 14.0)
    base = ['--korn', stend['korn'], '--papka', stend['papka']]
    assert K.main(base + ['tablica', '--ochered', str(f), '--json']) == 0
    tab = json.loads(capsys.readouterr().out)
    assert [k['kopiya'] for k in tab] == ['p9-Z10', 'p9-Z11']
    assert K.main(base + ['zanyatost', '--ochered', str(f)]) == 0
    assert 'p9' in capsys.readouterr().out
    assert K.main(base + ['vzyat', 'p9', 'Z20', '--ochered', str(f)]) == 0
    out = capsys.readouterr().out
    assert 'строка в ХОД: p9 → Z20 взята БЕЗ новой копии' in out and 'p9-Z11' in out
    assert K.main(base + ['vzyat', 'p9', 'Z', '--ochered', str(f)]) == 5


def test_cli_ochered_nedostupna(stend, monkeypatch, capsys):
    stend['kopiya']('p9-Z11')

    def net(put=None):
        raise RuntimeError('очередь недоступна: нет ssh')
    monkeypatch.setattr(U, 'zagruzit_ochered', net)
    monkeypatch.setattr(U, 'svobodno_gb', lambda p: 14.0)
    base = ['--korn', stend['korn'], '--papka', stend['papka']]
    assert K.main(base + ['tablica']) == 2 and 'очередь недоступна' in capsys.readouterr().out
    assert K.main(base + ['zanyatost']) == 2
    assert K.main(base + ['vzyat', 'p9', 'Z20']) == 0                                    # запрет по диску действует и без очереди; свободной копии без очереди не называем
    out = capsys.readouterr().out
    assert 'БЕЗ новой копии' in out and 'p9-Z11' not in out.split('строка в ХОД:')[1]


# ───────────── возврат r17: выжившие поломки ─────────────
def test_gotovaya_zadacha_kopiya_nuzhna(stend):
    """'gotova' — задача вернулась в очередь (снята с окна), её копия ещё не принята: нужна, под новую работу не отдаётся."""
    stend['kopiya']('p9-Z10')
    assert 'gotova' in K.NUZHNA
    t = po_imeni(K.tablica_kopij(stend['korn'], [zap('Z10', 'gotova', None)]))['p9-Z10']
    assert t['kategoriya'] == 'gotova' and t['nuzhna'] is True and t['mozhno_zanovo'] is False and t['chistaya'] is None
    r = vzyat(stend, [zap('Z10', 'gotova', None)], 10.0)
    assert r['svobodnye_kopii'] == [] and r['ispolzovat'] is None


def test_cennoe_ignoriruemoe_ne_chistaya(stend):
    """Игнорируемое git-ом, но не восстановимое (вывод работы) — копия не «чистая»; восстановимое (node_modules, __pycache__) — не мешает."""
    with open(os.path.join(str(stend['repo']), '.git', 'info', 'exclude'), 'a', encoding='utf-8') as f:
        f.write('vyhod/\nnode_modules/\n')
    d = stend['kopiya']('p9-Z11')
    och = [zap('Z11', 'prinyata', 'p9')]
    assert po_imeni(K.tablica_kopij(stend['korn'], och))['p9-Z11']['mozhno_zanovo'] is True
    os.makedirs(d / 'node_modules')
    (d / 'node_modules' / 'a.js').write_text('1\n')
    assert po_imeni(K.tablica_kopij(stend['korn'], och))['p9-Z11']['mozhno_zanovo'] is True          # восстановимое
    os.makedirs(d / 'vyhod')
    (d / 'vyhod' / 'itog.txt').write_text('результат работы\n')
    t = po_imeni(K.tablica_kopij(stend['korn'], och))['p9-Z11']
    assert t['chistaya'] is False and t['mozhno_zanovo'] is False
    assert vzyat(stend, och, 10.0)['ispolzovat'] is None


def test_zamok_zanyat_zapret_vklyuchen(stend):
    """Замок занят — состояние диска неизвестно: запрет считается включённым (поле zapret), а не «нет»."""
    stend['kopiya']('p9-Z10')
    with U.Zamok(stend['papka'], zhdat_s=0):
        r = vzyat(stend, [zap('Z10', 'vzyata')], 100.0, zhdat_s=0)
    assert r['kod'] == 7 and r['zapret'] is True and r['novaya_kopiya'] is False
    assert not os.path.exists(os.path.join(stend['papka'], 'sost.json'))      # чужой замок — состояние не трогаю


def test_poezd_ne_kopiya_okna(stend):
    """Копии поезда c1 (и папки с чужими именами) не считаются копиями окна: ни в предел, ни в «копий из 3», ни в свободные."""
    for n in ('c1-h1', 'c1-h2', 'c1-h3', 'z87-kopiya'):
        stend['kopiya'](n)
    och = []
    r = vzyat(stend, och, 100.0, okno='c1', z='Z50')
    assert r['kopij_u_okna'] == 0 and r['novaya_kopiya'] is True and r['kod'] == 0
    r = vzyat(stend, och, 100.0, okno='z87', z='Z51')
    assert r['kopij_u_okna'] == 0 and r['novaya_kopiya'] is True
    o = K.zanyatost_okon(K.tablica_kopij(stend['korn'], och), och)
    assert 'c1' not in o and 'z87' not in o
    stend['kopiya']('c1-Z60')
    tab = K.tablica_kopij(stend['korn'], [zap('Z60', 'prinyata', 'c1')])
    assert po_imeni(tab)['c1-Z60']['kategoriya'] == 'poezd' and po_imeni(tab)['c1-Z60']['mozhno_zanovo'] is False
    assert vzyat(stend, [zap('Z60', 'prinyata', 'c1')], 10.0, okno='c1', z='Z61')['svobodnye_kopii'] == []


def test_tekst_tablicy_i_okon(stend):
    stend['kopiya']('p9-Z10')
    och = [zap('Z10', 'na_priemke', 'p12', 'ab' * 20)]
    tab = K.tablica_kopij(stend['korn'], och)
    t = K._tekst_tablicy(tab)
    assert 'p9-Z10' in t and 'na_priemke' in t and ('ab' * 20)[:9] in t and 'нужна' in t and 'задача у p12' in t
    o = K._tekst_okon(K.zanyatost_okon(tab, och))
    assert 'p12' in o and 'на приёмке Z10' in o
