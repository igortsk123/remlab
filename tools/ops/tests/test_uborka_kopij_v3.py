"""Z4339 · uborka_kopij_v3: решение по очереди, архив вне диска, замок, предел окна, пороги диска — на временном репозитории (настоящий git, без сети и без очереди).
  python -m pytest tools/ops/tests/test_uborka_kopij_v3.py -q
"""
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import time

import pytest

OPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, OPS)
import uborka_kopij_v3 as U  # noqa: E402


def git(cwd, *a):
    return subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def sostarit(koren, minut=600):
    t = time.time() - minut * 60
    for dp, dn, fn in os.walk(koren):
        for x in fn + dn:
            os.utime(os.path.join(dp, x), (t, t), follow_symlinks=False)
    os.utime(koren, (t, t))


def zapis(z, sost='prinyata', sha=None, okno='p9'):
    return {'z': z, 'sost': sost, 'ispolnitel': okno, 'rezultat': 'сдана. SHA %s ветка x' % sha if sha else 'сдана без хеша'}


@pytest.fixture
def stend(tmp_path, monkeypatch):
    for k in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE'):
        monkeypatch.delenv(k, raising=False)
    repo = tmp_path / 'repo'
    korn = tmp_path / 'wt'
    papka = tmp_path / 'sost'
    arh = tmp_path / 'arhiv-vne-diska'
    korn.mkdir()
    repo.mkdir()
    arh.mkdir()
    git(repo, 'init', '-q', '-b', 'main')
    (repo / '.gitignore').write_text('vyhod/\nnode_modules/\n')
    (repo / 'kod.txt').write_text('1\n')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'a')
    c1 = git(repo, 'rev-parse', 'HEAD')
    git(repo, 'branch', 'f')
    git(repo, 'checkout', '-q', 'f')
    (repo / 'kod.txt').write_text('2\n')
    git(repo, 'commit', '-q', '-am', 'b')
    c2 = git(repo, 'rev-parse', 'HEAD')          # не в main
    git(repo, 'checkout', '-q', 'main')
    # архив «на другом устройстве»: у папки архива и у корня копий разные номера устройства
    monkeypatch.setattr(U, 'ustrojstvo', lambda p: 2 if 'arhiv-vne-diska' in str(p) else 1)

    def kopiya(imya, sha=None, staroe=True):
        d = korn / imya
        git(repo, 'worktree', 'add', '-q', '--detach', str(d), sha or c1)
        if staroe:
            sostarit(d)
        return d

    def progon(spisok, primenit=True, sv=(lambda p: 100.0), **kw):
        out = io.StringIO()
        m = U.tsikl(str(korn), str(repo), spisok, str(arh), str(papka), primenit, base='main', svobodno=sv, out=out, proc=kw.pop('proc', lambda ks: {k: [] for k in ks}), **kw)
        return m, out.getvalue()

    return dict(tmp=tmp_path, repo=repo, korn=korn, papka=papka, arh=arh, c1=c1, c2=c2, kopiya=kopiya, progon=progon)


# ───────────── чистые куски ─────────────
def test_imya_okno_zadacha():
    assert U.razobrat_imya('p9-Z4310') == ('p9', 'Z4310')
    assert U.razobrat_imya('r17-Z4112p') == ('r17', 'Z4112')
    assert U.razobrat_imya('c1-h119') == (None, None)
    assert U.razobrat_imya('z87-kopiya') == (None, None)
    assert U.razobrat_imya('p9-Zabc') == (None, None)
    assert U.razobrat_imya('p9-Z43x') == ('p9', 'Z43')
    assert U.okno_imeni('c1-h119') == 'c1' and U.okno_imeni('_tmp') is None


def test_sha_iz_sdachi_i_zapis_ocheredi():
    assert U.sha_sdachi('сдана. SHA 5D928252A1D0990E162B153AAC24617D00EC418A ветка') == '5d928252a1d0990e162b153aac24617d00ec418a'
    assert U.sha_sdachi('SHA: abcdef123 ветка') == 'abcdef123'
    assert U.sha_sdachi('без хеша, есть слово shape и sha') is None
    assert U.sha_sdachi('сдана, коммит deadbeef1234 без слова SHA') is None
    z = U.zadachi_iz_ocheredi([zapis('Z1', sha='a' * 40), {'z': None}, zapis('Z2', sost='vzyata')])
    assert z['Z1'] == {'sost': 'prinyata', 'ispolnitel': 'p9', 'sha': 'a' * 40} and z['Z2']['sha'] is None


def test_interval_i_zapret_s_gisterezisom():
    assert U.interval_s(29.9) == 60 and U.interval_s(30.0) == 300 and U.interval_s(80) == 300
    assert U.zapret_novyh(19.9, False) is True
    assert U.zapret_novyh(20.0, False) is False
    assert U.zapret_novyh(25.0, True) is True          # между 20 и 30 — как было
    assert U.zapret_novyh(25.0, False) is False
    assert U.zapret_novyh(30.0, True) is False


def ok_fakty(**kw):
    f = {'git': True, 'processy': [], 'sha_v_main': True, 'head_v_main': True, 'vozrast_min': 100, 'gryaznaya': False}
    f.update(kw)
    return f


PR = {'Z1': {'sost': 'prinyata', 'ispolnitel': 'p9', 'sha': 'a' * 40}}


@pytest.mark.parametrize('imya,fakty,zad,ozhid', [
    ('p9-Z1', ok_fakty(), PR, ('snyat', 'chistaya')),
    ('p9-Z1', ok_fakty(git=False), PR, ('propusk', 'ne-kopiya')),
    ('zz-kopiya', ok_fakty(), PR, ('propusk', 'neizvestnaya')),
    ('c1-Z1', ok_fakty(), PR, ('propusk', 'poezd-c1')),
    ('p9-Z1', ok_fakty(processy=[5]), PR, ('propusk', 'process')),
    ('p9-Z2', ok_fakty(), PR, ('propusk', 'net-v-ocheredi')),
    ('p9-Z1', ok_fakty(), {'Z1': dict(PR['Z1'], sost='na_priemke')}, ('propusk', 'ne-prinyata')),
    ('p9-Z1', ok_fakty(), {'Z1': dict(PR['Z1'], sha=None)}, ('propusk', 'net-sha-sdachi')),
    ('p9-Z1', ok_fakty(sha_v_main=False), PR, ('propusk', 'sha-ne-v-main')),
    ('p9-Z1', ok_fakty(sha_v_main=None), PR, ('propusk', 'sha-ne-v-main')),
    ('p9-Z1', ok_fakty(head_v_main=False), PR, ('propusk', 'head-ne-v-main')),
    ('p9-Z1', ok_fakty(head_v_main=None), PR, ('propusk', 'head-ne-v-main')),
    ('p9-Z1', ok_fakty(vozrast_min=14.9), PR, ('propusk', 'svezhaya')),
    ('p9-Z1', ok_fakty(vozrast_min=15), PR, ('snyat', 'chistaya')),
    ('p9-Z1', ok_fakty(gryaznaya=True), PR, ('arhiv', 'gryaznaya')),
    ('p9-Z1', ok_fakty(gryaznaya=True, arhiv={'proveren': False}), PR, ('arhiv', 'gryaznaya')),
    ('p9-Z1', ok_fakty(gryaznaya=True, arhiv={'proveren': True, 'sostoyanie_sovpadaet': False, 'podtverzhden': True}), PR, ('arhiv', 'izmenilas-posle-arhiva')),
    ('p9-Z1', ok_fakty(gryaznaya=True, arhiv={'proveren': True, 'sostoyanie_sovpadaet': True, 'podtverzhden': False}), PR, ('propusk', 'zhdet-podtverzhdeniya')),
    ('p9-Z1', ok_fakty(gryaznaya=True, arhiv={'proveren': True, 'sostoyanie_sovpadaet': True, 'podtverzhden': True}), PR, ('snyat-posle-arhiva', 'podtverzhdeno')),
])
def test_reshenie_tablica(imya, fakty, zad, ozhid):
    assert U.reshenie(imya, fakty, zad) == ozhid


# ───────────── проход на настоящих копиях ─────────────
def test_chistaya_prinyataya_snimaetsya_ostalnye_ostayutsya(stend):
    s = stend
    chistaya = s['kopiya']('p9-Z1')
    ne_prinyata = s['kopiya']('p9-Z2')
    sha_ne_v_main = s['kopiya']('p9-Z3', s['c2'])
    head_ne_v_main = s['kopiya']('p9-Z4', s['c2'])
    svezhaya = s['kopiya']('p9-Z5', staroe=False)
    poezd = s['kopiya']('c1-Z6')
    neizvestnaya = s['kopiya']('zz-kopiya')
    bez_ocheredi = s['kopiya']('p9-Z99')
    och = [zapis('Z1', sha=s['c1']), zapis('Z2', 'na_priemke', s['c1']), zapis('Z3', sha=s['c2']), zapis('Z4', sha=s['c1']), zapis('Z5', sha=s['c1']), zapis('Z6', sha=s['c1'])]
    m, _ = s['progon'](och, primenit=False)
    assert chistaya.exists() and m['snyato'] == [] and m['ostavleno']['suho-snyat'] == 1
    m, _ = s['progon'](och)
    assert m['snyato'] == ['p9-Z1'] and not chistaya.exists()
    for d in (ne_prinyata, sha_ne_v_main, head_ne_v_main, svezhaya, poezd, neizvestnaya, bez_ocheredi):
        assert d.exists(), d
    assert m['ostavleno'] == {'ne-prinyata': 1, 'sha-ne-v-main': 1, 'head-ne-v-main': 1, 'svezhaya': 1, 'poezd-c1': 1, 'neizvestnaya': 1, 'net-v-ocheredi': 1}
    assert 'p9-Z1' not in git(s['repo'], 'worktree', 'list')


def test_process_vnutri_ne_snimaetsya(stend):
    s = stend
    d = s['kopiya']('p9-Z1')
    och = [zapis('Z1', sha=s['c1'])]
    p = subprocess.Popen(['sleep', '30'], cwd=str(d))
    try:
        m = U.tsikl(str(s['korn']), str(s['repo']), och, str(s['arh']), str(s['papka']), True, base='main', svobodno=lambda p_: 100.0, out=io.StringIO())
        assert d.exists() and m['ostavleno'] == {'process': 1}
    finally:
        p.terminate()
        p.wait()
    m, _ = s['progon'](och)
    assert not d.exists() and m['snyato'] == ['p9-Z1']


def test_grjaznaya_arhiv_podtverzhdenie_snyatie(stend):
    s = stend
    d = s['kopiya']('p9-Z1')
    (d / 'zametka.txt').write_text('мои заметки\n')                   # неотслеживаемое
    (d / 'vyhod').mkdir()
    (d / 'vyhod' / 'model.glb').write_bytes(b'GLB' * 1000)          # ценное игнорируемое
    (d / 'node_modules').mkdir()
    (d / 'node_modules' / 'x.js').write_text('восстановимое')       # игнорируемое восстановимое — в архив не идёт
    (d / 'kod.txt').write_text('правка отслеживаемого\n')
    sostarit(d)
    och = [zapis('Z1', sha=s['c1'])]
    m, _ = s['progon'](och)
    assert d.exists() and m['arhiv'] == ['p9-Z1'] and m['ostavleno'] == {'zhdet-podtverzhdeniya': 1}
    man = U.zagruzit_manifest('p9-Z1', str(s['papka']))
    assert man['proveren'] and not man['podtverzhden'] and man['fajlov'] == 2 and man['patch'] is True
    assert man['arhiv'].startswith(str(s['arh']))
    with tarfile.open(man['arhiv']) as t:
        imena = sorted(t.getnames())
        assert imena == ['fajly/vyhod/model.glb', 'fajly/zametka.txt', 'pravki-otslezhivaemogo.patch']
        assert b'GLB' * 1000 == t.extractfile('fajly/vyhod/model.glb').read()
        assert 'правка отслеживаемого' in t.extractfile('pravki-otslezhivaemogo.patch').read().decode()
    ob = [json.loads(x) for x in open(os.path.join(str(s['papka']), 'outbox.jsonl'), encoding='utf-8')]
    assert len(ob) == 1 and ob[0]['okno'] == 'p9' and 'podtverdit p9-Z1' in ob[0]['tekst'] and man['arhiv'] in ob[0]['tekst']
    m, _ = s['progon'](och)                                          # без подтверждения — ждём, второй архив не делаем
    assert d.exists() and m['ostavleno'] == {'zhdet-podtverzhdeniya': 1} and m['arhiv'] == []
    assert len(os.listdir(str(s['arh']))) == 1
    rc, _ = U.podtverdit('p9-Z1', str(s['papka']))
    assert rc == 0
    m, _ = s['progon'](och)
    assert not d.exists() and m['snyato'] == ['p9-Z1']
    assert os.path.isfile(man['arhiv'])                              # архив остался


def test_izmenilos_posle_arhiva_snova_arhiv_a_ne_snyatie(stend):
    s = stend
    d = s['kopiya']('p9-Z1')
    (d / 'zametka.txt').write_text('v1\n')
    sostarit(d)
    och = [zapis('Z1', sha=s['c1'])]
    s['progon'](och)
    assert U.podtverdit('p9-Z1', str(s['papka']))[0] == 0
    (d / 'zametka.txt').write_text('v2 — дописано после архива\n')
    sostarit(d)
    m, _ = s['progon'](och)
    assert d.exists() and m['arhiv'] == ['p9-Z1'] and m['snyato'] == []
    assert U.zagruzit_manifest('p9-Z1', str(s['papka']))['podtverzhden'] is False      # подтверждение относилось к старому архиву


def test_podtverdit_tolko_celogo_arhiva(stend):
    s = stend
    assert U.podtverdit('p9-Z1', str(s['papka']))[0] == 1
    d = s['kopiya']('p9-Z1')
    (d / 'zametka.txt').write_text('v1\n')
    sostarit(d)
    m, out = s['progon']([zapis('Z1', sha=s['c1'])])
    man = U.zagruzit_manifest('p9-Z1', str(s['papka']))
    assert man, (m, out)
    with open(man['arhiv'], 'ab') as f:
        f.write(b'povrezhdeno')
    rc, msg = U.podtverdit('p9-Z1', str(s['papka']))
    assert rc == 1 and 'изменился' in msg


def test_arhiv_na_tom_zhe_diske_otkaz_kopiya_ostaetsya(stend, monkeypatch):
    s = stend
    monkeypatch.setattr(U, 'ustrojstvo', lambda p: 1)
    d = s['kopiya']('p9-Z1')
    (d / 'zametka.txt').write_text('v1\n')
    sostarit(d)
    m, out = s['progon']([zapis('Z1', sha=s['c1'])])
    assert d.exists() and m['arhiv'] == [] and m['ostavleno'] == {'arhiv-ne-udalsya': 1} and 'вне диска' in out
    assert U.zagruzit_manifest('p9-Z1', str(s['papka'])) is None


def test_arhiv_ne_soshelsya_s_faylom_kopiya_ostaetsya(stend, monkeypatch):
    s = stend
    d = s['kopiya']('p9-Z1')
    (d / 'zametka.txt').write_text('v1\n')
    sostarit(d)
    monkeypatch.setattr(U, 'sha256_fajla', lambda p: 'ne-sovpadaet')
    m, out = s['progon']([zapis('Z1', sha=s['c1'])])
    assert d.exists() and m['arhiv'] == [] and m['ostavleno'] == {'arhiv-ne-udalsya': 1} and 'не сошёлся' in out
    assert U.zagruzit_manifest('p9-Z1', str(s['papka'])) is None


def test_svezhest_ne_zavisit_ot_vosstanovimogo(stend):
    s = stend
    d = s['kopiya']('p9-Z1')
    (d / 'node_modules').mkdir()
    (d / 'node_modules' / 'x.js').write_text('pnpm install прямо сейчас')      # свежее, но восстановимое — на возраст не влияет
    sostarit(d)
    (d / 'node_modules' / 'y.js').write_text('ещё свежее')
    m, _ = s['progon']([zapis('Z1', sha=s['c1'])])
    assert m['snyato'] == ['p9-Z1']
    d2 = s['kopiya']('p9-Z2')
    (d2 / 'kod.txt').write_text('правка только что\n')
    m, _ = s['progon']([zapis('Z2', sha=s['c1'])])
    assert d2.exists() and m['ostavleno'] == {'svezhaya': 1}


def test_limit_snyatij_za_tsikl(stend):
    s = stend
    for i in range(1, 5):
        s['kopiya']('p9-Z%d' % i)
    och = [zapis('Z%d' % i, sha=s['c1']) for i in range(1, 5)]
    m, _ = s['progon'](och, pr=dict(U.PRAVILA, max_snyatij_za_tsikl=2))
    assert len(m['snyato']) == 2 and m['ostavleno'] == {'limit-tsikla': 2}


# ───────────── создание, предел окна, диск, замок ─────────────
def test_sozdat_do_treh_na_okno_potom_otkaz(stend):
    s = stend
    kw = dict(korn=str(s['korn']), repo=str(s['repo']), baza='main', papka=str(s['papka']), svobodno=lambda p: 100.0)
    for z in ('Z1', 'Z2', 'Z3'):
        rc, msg = U.sozdat('p9', z, **kw)
        assert rc == 0 and os.path.isfile(os.path.join(msg, '.git'))
    rc, msg = U.sozdat('p9', 'Z4', **kw)
    assert rc == 3 and 'p9-Z1' in msg and not (s['korn'] / 'p9-Z4').exists()
    assert U.sozdat('r18', 'Z4', **kw)[0] == 0                       # другое окно — своё число
    assert U.sozdat('p9', 'Z1', **kw)[0] in (3, 5)
    assert U.chitat_sost(str(s['papka']))['sozdano'] == 4


def test_sozdat_imya_i_zanyatost(stend):
    s = stend
    kw = dict(korn=str(s['korn']), repo=str(s['repo']), baza='main', papka=str(s['papka']), svobodno=lambda p: 100.0)
    assert U.sozdat('P9', 'Z1', **kw)[0] == 5
    assert U.sozdat('p9', 'Z1x', **kw)[0] == 5
    assert U.sozdat('p9', 'Z1', **kw)[0] == 0
    rc, msg = U.sozdat('p9', 'Z1', **dict(kw, baza='main'))
    assert rc in (3, 5)


def test_sozdat_zapret_pri_malom_meste_gisterezis(stend):
    s = stend
    kw = dict(korn=str(s['korn']), repo=str(s['repo']), baza='main', papka=str(s['papka']))
    assert U.sozdat('p9', 'Z1', svobodno=lambda p: 19.9, **kw)[0] == 4
    assert U.sozdat('p9', 'Z1', svobodno=lambda p: 25.0, **kw)[0] == 4       # 25 — запрет ещё держится
    assert U.sozdat('p9', 'Z1', svobodno=lambda p: 30.0, **kw)[0] == 0
    assert U.chitat_sost(str(s['papka']))['zapret'] is False


def test_zamok_vtoroj_ne_vhodit_i_tsikl_uhodit(stend):
    s = stend
    with U.Zamok(str(s['papka'])):
        with pytest.raises(TimeoutError):
            with U.Zamok(str(s['papka'])):
                pass
        m, out = s['progon']([])
        assert m['ostavleno'] == {'zamok-zanyat': 1} and 'уже идёт' in out
    with U.Zamok(str(s['papka'])):
        pass                                                           # после выхода замок свободен


def test_sozdat_zhdet_zamka_i_otkazyvaet_po_tajmautu(stend, monkeypatch):
    s = stend
    monkeypatch.setattr(U, 'Zamok', lambda papka, zhdat_s=0: U.Zamok.__new__(U.Zamok))
    class Zanyat:
        def __enter__(self):
            raise TimeoutError('замок занят')
        def __exit__(self, *a):
            pass
    monkeypatch.setattr(U, 'Zamok', lambda papka, zhdat_s=0: Zanyat())
    with pytest.raises(TimeoutError):
        U.sozdat('p9', 'Z1', str(s['korn']), str(s['repo']), 'main', str(s['papka']), svobodno=lambda p: 100.0)


# ───────────── Z4339 возврат p15: ценное игнорируемое, лимит просмотра, лимит и место архива, замок в CLI ─────────────
def test_chistaya_prinyataya_s_cennym_ignoriruemym_ne_snimaetsya_arhiv_s_faylom(stend):
    """git worktree remove без --force игнорируемые файлы не считает — защита только наша: копия с одним out/model.glb (в .gitignore, не восстановимое) НЕ чистая."""
    s = stend
    d = s['kopiya']('p9-Z1')
    (d / 'vyhod').mkdir()
    (d / 'vyhod' / 'model.glb').write_bytes(b'GLB' * 500)            # единственное отличие от чистой копии
    sostarit(d)
    assert U.sostoyanie_kopii(str(d)) == {'otsl': [], 'neotsl': [], 'cennoe': ['vyhod/']}
    och = [zapis('Z1', sha=s['c1'])]
    m, _ = s['progon'](och)
    assert d.exists() and (d / 'vyhod' / 'model.glb').exists()
    assert m['snyato'] == [] and m['arhiv'] == ['p9-Z1'] and m['ostavleno'] == {'zhdet-podtverzhdeniya': 1}
    man = U.zagruzit_manifest('p9-Z1', str(s['papka']))
    assert man['fajlov'] == 1 and man['patch'] is False
    with tarfile.open(man['arhiv']) as t:
        assert t.getnames() == ['fajly/vyhod/model.glb'] and t.extractfile('fajly/vyhod/model.glb').read() == b'GLB' * 500
    ob = [json.loads(x) for x in open(os.path.join(str(s['papka']), 'outbox.jsonl'), encoding='utf-8')]
    assert len(ob) == 1 and ob[0]['kopiya'] == 'p9-Z1' and 'podtverdit p9-Z1' in ob[0]['tekst']
    assert U.podtverdit('p9-Z1', str(s['papka']))[0] == 0
    m, _ = s['progon'](och)                                           # подтверждено и не менялось — теперь снимается
    assert not d.exists() and m['snyato'] == ['p9-Z1']


def test_vosstanovimoe_igniruemoe_kopiyu_ne_delaet_gryaznoj(stend):
    s = stend
    d = s['kopiya']('p9-Z1')
    (d / 'node_modules').mkdir()
    (d / 'node_modules' / 'x.js').write_text('восстановимое')
    sostarit(d)
    m, _ = s['progon']([zapis('Z1', sha=s['c1'])])
    assert not d.exists() and m['snyato'] == ['p9-Z1'] and m['arhiv'] == []


def test_vozrast_min_derevo_bolshe_limita_schitaetsya_svezhim(stend):
    s = stend
    d = s['kopiya']('p9-Z1')
    for i in range(6):
        (d / ('f%d.txt' % i)).write_text('x')
    sostarit(d)
    malyj = dict(U.PRAVILA, skan_fajlov_max=3)
    assert U.vozrast_min(str(d), malyj) == 0.0                         # просмотр не кончился — «свежая», не снимаем
    assert U.vozrast_min(str(d), U.PRAVILA) > 500                      # лимит хватает — настоящий возраст
    m, _ = s['progon']([zapis('Z1', sha=s['c1'])], pr=malyj)
    assert d.exists() and m['snyato'] == [] and m['ostavleno'] == {'svezhaya': 1}
    m, _ = s['progon']([zapis('Z1', sha=s['c1'])])                     # тот же случай с нормальным лимитом — снимается (f*.txt неотслеживаемые → архив)
    assert m['ostavleno'] != {'svezhaya': 1}


def grjaznye(s, imena, baytov):
    for i, imya in enumerate(imena, 1):
        d = s['kopiya'](imya)
        (d / ('zametka%d.bin' % i)).write_bytes(b'x' * baytov)
        sostarit(d)
    return [zapis('Z%d' % i, sha=s['c1']) for i in range(1, len(imena) + 1)]


def test_arhiv_limit_za_tsikl_vtoraya_kopiya_zhdet_sleduyushchego_prohoda(stend):
    s = stend
    och = grjaznye(s, ['p9-Z1', 'p9-Z2'], 6000)
    pr = dict(U.PRAVILA, arhiv_max_gb_za_tsikl=10000 / 1e9)            # 10 КБ на проход: первая (6 КБ) влезает, вторая — нет
    m, out = s['progon'](och, pr=pr)
    assert len(m['arhiv']) == 1 and m['ostavleno'].get('arhiv-limit-tsikla') == 1 and 'лимит прохода' in out
    assert all((s['korn'] / n).exists() for n in ('p9-Z1', 'p9-Z2'))   # ничего не снято
    assert len(os.listdir(str(s['arh']))) == 1
    ostavshayasya = 'p9-Z2' if m['arhiv'] == ['p9-Z1'] else 'p9-Z1'
    assert U.zagruzit_manifest(ostavshayasya, str(s['papka'])) is None
    m2, _ = s['progon'](och, pr=pr)                                     # следующий проход: первая ждёт подтверждения (архив не повторяется), вторая архивируется
    assert len(m2['arhiv']) == 1 and m2['arhiv'] != m['arhiv'] and m2['ostavleno'] == {'zhdet-podtverzhdeniya': 2}


def test_arhiv_bolshe_limita_ne_delaetsya_nikogda_kopiya_ostaetsya(stend):
    s = stend
    och = grjaznye(s, ['p9-Z1'], 20000)
    m, _ = s['progon'](och, pr=dict(U.PRAVILA, arhiv_max_gb_za_tsikl=10000 / 1e9))
    assert m['arhiv'] == [] and m['snyato'] == [] and m['ostavleno'] == {'arhiv-limit-tsikla': 1}
    assert os.listdir(str(s['arh'])) == [] and (s['korn'] / 'p9-Z1' / 'zametka1.bin').exists()
    assert not os.path.exists(os.path.join(str(s['papka']), 'outbox.jsonl'))


def test_otsenka_arhiva_schitaet_patch_i_cennoe_igniruemoe_i_neotslezhivaemoe(stend):
    s = stend
    d = s['kopiya']('p9-Z1')
    (d / 'kod.txt').write_text('правка\n' + 'y' * 7000 + '\n')             # только правка отслеживаемого
    assert 7000 <= U.ocenka_arhiva_bajt(str(d), U.sostoyanie_kopii(str(d))) < 8000
    git(d, 'checkout', '--', '.')
    (d / 'vyhod').mkdir()
    (d / 'vyhod' / 'model.glb').write_bytes(b'G' * 9000)                  # только игнорируемое ценное
    assert U.ocenka_arhiva_bajt(str(d), U.sostoyanie_kopii(str(d))) == 9000
    (d / 'novyj.txt').write_bytes(b'n' * 500)                             # неотслеживаемое
    assert U.ocenka_arhiva_bajt(str(d), U.sostoyanie_kopii(str(d))) == 9500


def test_limit_arhiva_schitaet_patch_i_cennoe_igniruemoe(stend):
    s = stend
    pr = dict(U.PRAVILA, arhiv_max_gb_za_tsikl=10000 / 1e9)
    d = s['kopiya']('p9-Z1')
    (d / 'kod.txt').write_text('правка\n' + 'y' * 20000 + '\n')
    sostarit(d)
    m, _ = s['progon']([zapis('Z1', sha=s['c1'])], pr=pr)
    assert m['arhiv'] == [] and m['ostavleno'] == {'arhiv-limit-tsikla': 1}       # большой patch один, без неотслеживаемого
    git(d, 'checkout', '--', '.')
    (d / 'vyhod').mkdir()
    (d / 'vyhod' / 'model.glb').write_bytes(b'G' * 20000)
    sostarit(d)
    m, _ = s['progon']([zapis('Z1', sha=s['c1'])], pr=pr)
    assert m['arhiv'] == [] and m['ostavleno'] == {'arhiv-limit-tsikla': 1}       # большое игнорируемое ценное одно
    assert (d / 'vyhod' / 'model.glb').exists() and os.listdir(str(s['arh'])) == []


def test_arhiv_ne_delaetsya_esli_na_diske_arhiva_net_mesta(stend):
    s = stend
    och = grjaznye(s, ['p9-Z1'], 6000)
    malo = lambda p: 0.000005 if 'arhiv-vne-diska' in str(p) else 100.0                  # 5 КБ свободно на диске архива при 6 КБ архива
    m, out = s['progon'](och, sv=malo)
    assert m['arhiv'] == [] and m['ostavleno'] == {'arhiv-net-mesta': 1} and 'не хватит места' in out
    assert os.listdir(str(s['arh'])) == [] and (s['korn'] / 'p9-Z1').exists()
    zapas = lambda p: (6000 + 5e9) / 1e9 - 0.000001 if 'arhiv-vne-diska' in str(p) else 100.0       # файл влезает, но запас 5 ГБ не остаётся
    m, _ = s['progon'](och, sv=zapas)
    assert m['arhiv'] == [] and m['ostavleno'] == {'arhiv-net-mesta': 1}
    m, _ = s['progon'](och, sv=lambda p: 100.0)                                             # место есть — архив делается
    assert m['arhiv'] == ['p9-Z1']


def test_sozdat_cli_zamok_zanyat_kod_6_bez_traceback(stend, capsys, monkeypatch):
    s = stend

    class Zanyat:
        def __enter__(self):
            raise TimeoutError('замок занят')

        def __exit__(self, *a):
            pass
    monkeypatch.setattr(U, 'Zamok', lambda papka, zhdat_s=0: Zanyat())
    rc = U.main(['--korn', str(s['korn']), '--repo', str(s['repo']), '--papka', str(s['papka']), 'sozdat', 'p9', 'Z7', '--baza', 'main'])
    assert rc == 6 and 'замок занят' in capsys.readouterr().out and not (s['korn'] / 'p9-Z7').exists()


# ───────────── метрики, статус, CLI ─────────────
def test_metriki_v_fajl_i_status(stend):
    s = stend
    s['kopiya']('p9-Z1')
    s['kopiya']('p9-Z2')
    s['kopiya']('p9-Z3')
    (s['kopiya']('p9-Z4') / 'zametka.txt').write_text('x')
    och = [zapis('Z1', sha=s['c1']), zapis('Z4', sha=s['c1'])]
    m, out = s['progon'](och, sv=lambda p: 25.0)
    strok = [json.loads(x) for x in open(os.path.join(str(s['papka']), 'metriki.jsonl'), encoding='utf-8')]
    assert len(strok) == 1 and strok[0]['svobodno_gb'] == 25.0 and strok[0]['interval_s'] == 60 and strok[0]['snyato'] == ['p9-Z1']
    assert set(strok[0]) >= {'t', 'svobodno_gb', 'kopij', 'snyato', 'arhiv', 'ostavleno', 'osvobozhdeno_gb', 'sozdano', 'zapret'}
    assert strok[0]['osvobozhdeno_gb'] > 0 and 'следующий проход через 60 с' in out and 'свободно 25.0 ГБ' in out
    st = U.status(str(s['korn']), str(s['papka']), svobodno=lambda p: 25.0)
    assert st['kopij_po_oknam'] == {'p9': 3} and st['na_predele'] == ['p9'] and st['zhdut_podtverzhdeniya'] == [] and st['interval_s'] == 60


def test_cli_ochered_nedostupna_nichego_ne_snimaet(stend, capsys):
    s = stend
    d = s['kopiya']('p9-Z1')
    rc = U.main(['--korn', str(s['korn']), '--repo', str(s['repo']), '--papka', str(s['papka']), 'tsikl', '--primenit', '--ochered', str(s['tmp'] / 'net-takogo.json'), '--base', 'main'])
    assert rc == 2 and d.exists() and 'очередь недоступна' in capsys.readouterr().out
    bad = s['tmp'] / 'plohoj.json'
    bad.write_text('{не json')
    assert U.main(['--korn', str(s['korn']), '--repo', str(s['repo']), '--papka', str(s['papka']), 'tsikl', '--primenit', '--ochered', str(bad)]) == 2 and d.exists()


def test_cli_tsikl_sozdat_podtverdit_status(stend, capsys):
    s = stend
    d = s['kopiya']('p9-Z1')
    och = s['tmp'] / 'och.json'
    och.write_text(json.dumps([zapis('Z1', sha=s['c1'])]))
    base = ['--korn', str(s['korn']), '--repo', str(s['repo']), '--papka', str(s['papka'])]
    assert U.main(base + ['tsikl', '--ochered', str(och), '--base', 'main', '--arhiv', str(s['arh'])]) == 0           # сухо
    assert d.exists()
    assert U.main(base + ['tsikl', '--primenit', '--ochered', str(och), '--base', 'main', '--arhiv', str(s['arh'])]) == 0
    assert not d.exists()
    assert U.main(base + ['sozdat', 'p9', 'Z7', '--baza', 'main']) == 0
    assert U.main(base + ['podtverdit', 'p9-Z7']) == 1
    capsys.readouterr()
    assert U.main(base + ['status']) == 0
    assert json.loads(capsys.readouterr().out)['kopij_po_oknam'] == {'p9': 1}


# ───────────── гарантии текста кода ─────────────
def test_kod_bez_force_i_rmtree_udalenie_tolko_cherez_worktree_remove():
    src = open(os.path.join(OPS, 'uborka_kopij_v3.py'), encoding='utf-8').read()
    kod = re.sub(r'""".*?"""', '', src, flags=re.S)
    assert "'--force'" not in kod and '"--force"' not in kod and "'-f'" not in kod
    assert 'rmtree' not in kod and 'os.remove' not in kod and 'os.unlink' not in kod and "'rm'" not in kod
    assert kod.count("'worktree', 'remove'") == 1
    assert 'stash' not in kod and '.git/config' not in kod and 'config' not in re.findall(r"git\(\w+, '(\w+)'", kod)
