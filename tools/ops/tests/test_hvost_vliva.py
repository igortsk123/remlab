"""Z4111: сверка хвоста «принято → SHA → в main → CI gate» (tools/direktor/hvost_vliva.py), только чтение.
Настоящий git во временной папке (main + origin/main, побочные ветки), настоящая sqlite во временной папке с таблицами очереди, подставной CI (список запусков).
Живой очереди, ~/igor/remlab, gh и сети тесты не видят. Проверяем: все четыре признака «в main» (предок, тот же patch-id, файл теста, номер Z в коммите) и границы номера Z;
карточки «-priemka» и сдачи без кода — отдельно, не хвост; CI (зелёный / красный / нет запусков / не проверено); итоговую строку (N = M + влито без зелёного + K);
окно по времени, вердикт (s5 и карточка, устаревший), выгрузку по ssh (тот же скрипт), что очередь открывается только на чтение, а git/gh зовут только читающие команды."""
import json
import os
import sqlite3
import subprocess
import sys
import time
from argparse import Namespace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools' / 'direktor'))
import hvost_vliva as H  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
TEPER = int(time.time())


def g(cwd, *a):
    return subprocess.run(['git', '-C', str(cwd), *a], capture_output=True, text=True, check=True, env=ENV).stdout.strip()


def kommit(w, imya, tekst, zagolovok):
    p = Path(w) / imya
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(tekst)
    g(w, 'add', '.')
    g(w, 'commit', '-q', '-m', zagolovok)
    return g(w, 'rev-parse', 'HEAD')


def opublikovat(w):
    """origin/main := main (репо без удалённого: ссылку ставим руками, как делает fetch)."""
    g(w, 'update-ref', 'refs/remotes/origin/main', 'main')


@pytest.fixture
def repo(tmp_path):
    w = tmp_path / 'repo'
    w.mkdir()
    g(w, 'init', '-q', '-b', 'main')
    kommit(w, 'a.txt', 'a\n1\n2\n3\n4\n5\n', 'база')
    opublikovat(w)
    return w


def ochered(tmp_path, zadachi, sobytiya=(), proverki=()):
    """Файл очереди: zadachi [(z, napr, sost)], sobytiya [(t, z, dejstvie, tekst)], proverki [(z, versiya, verdikt-json, t)]."""
    put = tmp_path / 'och.sqlite'
    c = sqlite3.connect(put)
    c.execute('CREATE TABLE zadachi (id INTEGER PRIMARY KEY AUTOINCREMENT, z TEXT NOT NULL UNIQUE, napr INTEGER NOT NULL, sost TEXT NOT NULL)')
    c.execute('CREATE TABLE sobytiya (id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER NOT NULL, z TEXT NOT NULL, dejstvie TEXT NOT NULL, tekst TEXT)')
    c.execute('CREATE TABLE priemka_proverka (id INTEGER PRIMARY KEY AUTOINCREMENT, z TEXT NOT NULL, versiya INTEGER NOT NULL, vzyata_t INTEGER, priznak_t INTEGER, zakryta_t INTEGER, verdikt TEXT)')
    for z, n, s in zadachi:
        c.execute('INSERT INTO zadachi (z, napr, sost) VALUES (?,?,?)', (z, n, s))
    for t, z, d, tk in sobytiya:
        c.execute('INSERT INTO sobytiya (t, z, dejstvie, tekst) VALUES (?,?,?,?)', (t, z, d, tk))
    for z, ver, vj, t in proverki:
        c.execute('INSERT INTO priemka_proverka (z, versiya, zakryta_t, verdikt) VALUES (?,?,?,?)', (z, ver, t, vj))
    c.commit()
    c.close()
    return put


class FakeCi:
    def __init__(self, runs):
        self.runs = runs

    def zapuski(self):
        return self.runs


def zapusk(sha, itog='success'):
    return dict(headSha=sha, conclusion=itog, status='completed')


def args(**kw):
    d = dict(dni=2, napr=None, vse=False, repo=None)
    d.update(kw)
    return Namespace(**d)


def zadacha(z, tekst, sost='prinyata', napr=1, karta=False, sid=5, verdikt=None):
    return dict(z=z, napr=napr, sost=sost, karta=karta, sdacha_id=sid, sdacha_t=TEPER - 100, tekst=tekst, verdikt=verdikt)


def razbor(repo, zadachi, runs=None):
    git = H.Git(str(repo))
    return {d['z']: d for d in H.razobrat(zadachi, git, runs, TEPER - 2 * 86400)}


# --- четыре признака «в main» ----------------------------------------------------------------------------------------------------------------------------------------

def test_priznak_1_sha_predok_main(repo):
    sha = kommit(repo, 'b.txt', 'b\n', 'Z10 готово')
    opublikovat(repo)
    d = razbor(repo, [zadacha('Z10', f'Z10 готово, SHA {sha}')], [zapusk(sha)])['Z10']
    assert (d['kategoriya'], d['priznak'], d['kommit'], d['ci']) == ('vlito', 'предок main', sha, 'зелёный')


def test_priznak_2_tot_zhe_patch_id_posle_izmeneniya_kontekstа(repo):
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, 'a.txt', 'a\n1\n2\n3\n4\nVETKA\n', 'правка в ветке')
    g(repo, 'checkout', '-q', 'main')
    kommit(repo, 'a.txt', 'a\n1\nINOE\n3\n4\n5\n', 'чужая правка рядом')      # контекст поменялся — с -U0 patch-id тот же
    g(repo, 'cherry-pick', sha)
    landing = g(repo, 'rev-parse', 'HEAD')
    opublikovat(repo)
    assert not H.Git(str(repo)).predok(sha)
    d = razbor(repo, [zadacha('Z11', f'Z11 готово, коммит {sha}')], [zapusk(landing)])['Z11']
    assert (d['kategoriya'], d['priznak'], d['kommit'], d['ci']) == ('vlito', 'тот же patch-id', landing, 'зелёный')


def test_spisok_bez_koda_korotkij_bez_vse_i_polnyj_s_vse():
    rz = [dict(z=f'Z{i}', napr=1, sost='prinyata', kategoriya='bez_koda', sha='', sha_polnyj='', prichina='', verdikt=None, ci='', priznak='', kommit='') for i in range(1, 31)]
    kratko = [ln for ln in H.otchet(rz) if ln.startswith('сдачи без кода')][0]
    polno = [ln for ln in H.otchet(rz, vse=True) if ln.startswith('сдачи без кода')][0]
    assert '(30)' in kratko and kratko.count(', ') == 11 and kratko.endswith('… (все — с --vse)')
    assert '(30)' in polno and polno.count(', ') == 29 and 'с --vse' not in polno


def test_patch_id_dvojnik_starshe_okna_ne_schitaetsya(repo):
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, 'x.txt', 'x\n', 'правка')
    g(repo, 'checkout', '-q', 'main')
    g(repo, 'cherry-pick', sha)
    opublikovat(repo)
    git = H.Git(str(repo))
    assert git.dvojnik_v_main(sha, TEPER - 86400) == g(repo, 'rev-parse', 'main')
    assert git.dvojnik_v_main(sha, TEPER + 30 * 86400) is None                    # окно ушло вперёд: двойник старше окна


def test_patch_id_ne_tot_zhe_znachit_zhdet(repo):
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, 'a.txt', 'a\n1\n2\n3\n4\nVETKA\n', 'правка в ветке')
    g(repo, 'checkout', '-q', 'main')
    kommit(repo, 'a.txt', 'a\n1\n2\n3\n4\nDRUGOE\n', 'другая правка той же строки')
    opublikovat(repo)
    d = razbor(repo, [zadacha('Z12', f'Z12 готово, SHA {sha}')], [])['Z12']
    assert d['kategoriya'] == 'zhdet' and sha[:9] in d['prichina']


def test_patch_id_sdacha_iz_dvuh_kommitov_prizemlyaetsya_po_poslednemu(repo):
    g(repo, 'checkout', '-q', '-b', 'vetka')
    k1 = kommit(repo, 'x.txt', 'x\n', 'первый')
    k2 = kommit(repo, 'y.txt', 'y\n', 'второй')
    g(repo, 'checkout', '-q', 'main')
    kommit(repo, 'w.txt', 'w\n', 'чужое до них')         # иначе cherry-pick k1 даёт тот же хеш и k1 уже «предок main»
    g(repo, 'cherry-pick', k1)
    kommit(repo, 'z.txt', 'z\n', 'чужое между ними')
    g(repo, 'cherry-pick', k2)
    poslednij = g(repo, 'rev-parse', 'HEAD')
    opublikovat(repo)
    d = razbor(repo, [zadacha('Z15', f'Z15 SHA {k2}')], [])['Z15']
    assert (d['priznak'], d['kommit']) == ('тот же patch-id', poslednij)


def test_patch_id_odinakovyj_v_main_dvazhdy_beretsya_novejshij(repo):
    kommit(repo, 'f.txt', 'a\n', 'база')
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, 'f.txt', 'b\n', 'правка в ветке')
    g(repo, 'checkout', '-q', 'main')
    kommit(repo, 'f.txt', 'b\n', 'то же изменение в main, раз')
    kommit(repo, 'f.txt', 'a\n', 'откат')
    novejshij = kommit(repo, 'f.txt', 'b\n', 'то же изменение в main, два')
    opublikovat(repo)
    d = razbor(repo, [zadacha('Z17', f'Z17 SHA {sha}')], [])['Z17']
    assert (d['priznak'], d['kommit']) == ('тот же patch-id', novejshij)


def test_predok_esli_rev_list_main_sboit_spasaet_merge_base(repo):
    sha = kommit(repo, 'x.txt', 'x\n', 'в main')
    opublikovat(repo)
    chuzhoj = kommit(repo, 'y.txt', 'y\n', 'вне origin/main')
    g(repo, 'update-ref', 'refs/remotes/origin/main', sha)          # origin/main = sha; chuzhoj после него

    def run(cmd, **kw):
        if 'rev-list' in cmd and cmd[-1] == 'origin/main':
            return subprocess.CompletedProcess(cmd, 1, '', 'сбой')
        return subprocess.run(cmd, **kw)
    git = H.Git(str(repo), run=run)
    assert git.predok(sha) is True and git.predok(chuzhoj) is False


def test_bajty_ne_utf8_v_diffe_ne_valyat_otchet(repo):
    g(repo, 'checkout', '-q', '-b', 'vetka')
    (repo / 'bin.txt').write_bytes(b'\xd4\xff\xfe stroka\n')
    g(repo, 'add', '.')
    g(repo, 'commit', '-q', '-m', 'файл не в UTF-8')
    sha = g(repo, 'rev-parse', 'HEAD')
    g(repo, 'checkout', '-q', 'main')
    kommit(repo, 'w.txt', 'w\n', 'чужое до')              # иначе cherry-pick даёт тот же хеш → «предок main»
    g(repo, 'cherry-pick', sha)
    opublikovat(repo)
    assert razbor(repo, [zadacha('Z16', f'Z16 SHA {sha}')], [])['Z16']['priznak'] == 'тот же patch-id'      # раньше: UnicodeDecodeError на живом main


def test_patch_id_vse_kommity_sdachi_dolzhny_byt_v_main(repo):
    g(repo, 'checkout', '-q', '-b', 'vetka')
    kommit(repo, 'x.txt', 'x\n', 'первый')
    sha = kommit(repo, 'y.txt', 'y\n', 'второй')
    g(repo, 'checkout', '-q', 'main')
    g(repo, 'cherry-pick', sha)              # в main только второй — первого нет
    opublikovat(repo)
    assert razbor(repo, [zadacha('Z13', f'Z13 SHA {sha}')], [])['Z13']['kategoriya'] == 'zhdet'


def test_priznak_3_fajl_testa_iz_sdachi_est_v_main(repo):
    kommit(repo, 'tests/unit/lk-x.test.ts', 'it()\n', 'тест влит без номера')
    opublikovat(repo)
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, 'q.txt', 'q\n', 'не в main')
    g(repo, 'checkout', '-q', 'main')
    d = razbor(repo, [zadacha('Z14', f'Z14 готово SHA {sha}, тест tests/unit/lk-x.test.ts')], [])['Z14']
    assert d['kategoriya'] == 'vlito' and d['priznak'] == 'файл теста в main'
    assert d['kommit'] == g(repo, 'rev-parse', 'main')          # приземлился коммитом, добавившим файл


def test_priznak_4_nomer_z_v_soobshchenii_kommita_main(repo):
    kommit(repo, 'c.txt', 'c\n', 'Z77: влито без SHA в сдаче')
    opublikovat(repo)
    d = razbor(repo, [zadacha('Z77', 'готово, отчёт в remlab-logs/x.md')], [])['Z77']
    assert (d['kategoriya'], d['priznak']) == ('vlito', 'номер Z в коммите')


@pytest.mark.parametrize('z,msg,ozhidaem', [
    ('Z41', 'Z41 готово', True),
    ('Z41', 'влито (Z41)', True),
    ('Z41', 'пачка Z40, Z41, Z42', True),
    ('Z41', 'Z411 другое', False),
    ('Z41', 'aZ41', False),
    ('Z41', 'Z41-ochered-s53', False),
    ('Z41-ochered-s53', 'Z41-ochered-s53 готово', True),
    ('Z41', 'Z41б', False),
    ('Z41', 'про Z4 и Z1', False),
])
def test_granicy_nomera_z(z, msg, ozhidaem):
    assert H.z_v_soobshchenii(z, msg) is ozhidaem


def test_z_v_kommite_starshe_okna_ne_schitaetsya(repo):
    kommit(repo, 'c.txt', 'c\n', 'Z88 давно')
    opublikovat(repo)
    git = H.Git(str(repo))
    rz = H.razobrat([zadacha('Z88', 'готово')], git, [], TEPER + 30 * 86400)        # окно ушло далеко вперёд: коммит старше окна + запас
    assert rz[0]['kategoriya'] == 'bez_koda'


def test_puti_testov():
    t = 'тест tests/unit/a.test.ts и tools/ops/tests/test_b.py, ещё tools/ops/foo.py, ~/remlab-logs/T-1/test_c.py, /home/pakar/tests/d.py, e2e/lk/x.spec.ts; https://h/tests/z.py, remlab-logs/T-2/test_e.py'
    assert H.puti_testov(t) == ['tests/unit/a.test.ts', 'tools/ops/tests/test_b.py', 'e2e/lk/x.spec.ts']        # не тест, ~/remlab-logs, абсолютный путь и ссылка — не берутся


# --- что не хвост ---------------------------------------------------------------------------------------------------------------------------------------------------------

def test_karta_priemki_i_sdacha_bez_koda_otdelno_ne_hvost(repo):
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, 'q.txt', 'q\n', 'не в main')
    g(repo, 'checkout', '-q', 'main')
    rz = H.razobrat([zadacha('Z20', f'SHA {sha}'), zadacha('Z20-priemka', '✔ PASS', karta=True), zadacha('Z21', 'сводка лежит в remlab-logs/T-1/otchet.md')], H.Git(str(repo)), [], TEPER - 86400)
    assert [(d['z'], d['kategoriya']) for d in rz] == [('Z20', 'zhdet'), ('Z20-priemka', 'karta'), ('Z21', 'bez_koda')]
    s = H.podschet(rz)
    assert (s['prinyato'], s['zhdet'], s['karty'], s['bez_koda']) == (1, 1, 1, 1)


def test_sha_net_v_kopii_ne_vlito_i_ne_bez_koda(repo):
    d = razbor(repo, [zadacha('Z22', 'готово, SHA deadbeef1234')])['Z22']
    assert d['kategoriya'] == 'zhdet' and 'нет в основной копии' in d['prichina']


def test_neskolko_sha_nelzya_vybrat_zhdet_s_prichinoj(repo):
    d = razbor(repo, [zadacha('Z23', 'SHA aaaaaaa1 и SHA bbbbbbb2 две ветки')])['Z23']
    assert d['kategoriya'] == 'zhdet' and 'несколько' in d['prichina']


def test_na_priemke_ne_vhodit_v_prinyato(repo):
    sha = kommit(repo, 'b.txt', 'b\n', 'Z30 готово')
    opublikovat(repo)
    rz = H.razobrat([zadacha('Z30', f'SHA {sha}', sost='na_priemke'), zadacha('Z31', f'SHA {sha}', sost='prinyata')], H.Git(str(repo)), [zapusk(sha)], TEPER - 86400)
    s = H.podschet(rz)
    assert (s['prinyato'], s['zel'], s['na_priemke']) == (1, 1, 1)


# --- CI gate --------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_ci_zelenyj_na_potomke(repo):
    c1 = kommit(repo, 'b.txt', 'b\n', 'Z40')
    c2 = kommit(repo, 'c.txt', 'c\n', 'следующий')
    opublikovat(repo)
    assert razbor(repo, [zadacha('Z40', f'SHA {c1}')], [zapusk(c2)])['Z40']['ci'] == 'зелёный'


def test_ci_krasnyj_potomki_tolko_padali(repo):
    c1 = kommit(repo, 'b.txt', 'b\n', 'Z41')
    c2 = kommit(repo, 'c.txt', 'c\n', 'следующий')
    opublikovat(repo)
    assert razbor(repo, [zadacha('Z41', f'SHA {c1}')], [zapusk(c2, 'failure')])['Z41']['ci'] == 'красный'


def test_ci_zelenyj_potom_krasnyj_schitaetsya_zelenym(repo):
    c1 = kommit(repo, 'b.txt', 'b\n', 'Z42')
    c2 = kommit(repo, 'c.txt', 'c\n', 'второй')
    c3 = kommit(repo, 'd.txt', 'd\n', 'третий')
    opublikovat(repo)
    assert razbor(repo, [zadacha('Z42', f'SHA {c1}')], [zapusk(c2), zapusk(c3, 'failure')])['Z42']['ci'] == 'зелёный'


def test_ci_net_zapuskov_zapusk_na_predke_ne_schitaetsya_i_otmenennyj(repo):
    c1 = kommit(repo, 'b.txt', 'b\n', 'Z43')
    c2 = kommit(repo, 'c.txt', 'c\n', 'Z44')
    opublikovat(repo)
    rz = razbor(repo, [zadacha('Z44', f'SHA {c2}')], [zapusk(c1), zapusk(c2, 'cancelled')])
    assert rz['Z44']['ci'] == 'нет запусков'
    assert razbor(repo, [zadacha('Z43', f'SHA {c1}')], [])['Z43']['ci'] == 'нет запусков'


def test_ci_gh_nedostupen_ne_proveresno_a_ne_zelenyj(repo):
    c1 = kommit(repo, 'b.txt', 'b\n', 'Z45')
    opublikovat(repo)
    d = razbor(repo, [zadacha('Z45', f'SHA {c1}')], None)['Z45']
    assert d['ci'] == 'не проверено' and H.podschet([d])['zel'] == 0 and H.podschet([d])['vlito_ne_zel'] == 1


def test_ci_gh_pustoj_spisok_zapuskov_vsegda_nel(repo):
    c1 = kommit(repo, 'b.txt', 'b\n', 'Z46')
    opublikovat(repo)
    assert H.mnozhestva_ci(H.Git(str(repo)), None) is None
    zel, kr = H.mnozhestva_ci(H.Git(str(repo)), [zapusk('0' * 40), zapusk(c1, 'failure')])
    assert zel == set() and c1 in kr


# --- итоговая строка ------------------------------------------------------------------------------------------------------------------------------------------------------

def test_itogovaya_stroka_n_ravno_m_plyus_nezelenye_plyus_zhdut(repo):
    c1 = kommit(repo, 'b.txt', 'b\n', 'Z50')
    c2 = kommit(repo, 'c.txt', 'c\n', 'Z51')
    opublikovat(repo)
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, 'q.txt', 'q\n', 'не в main')
    g(repo, 'checkout', '-q', 'main')
    zd = [zadacha('Z50', f'SHA {c1}', napr=1), zadacha('Z51', f'SHA {c2}', napr=2), zadacha('Z52', f'SHA {sha}', napr=2),
          zadacha('Z53', 'без кода', napr=2), zadacha('Z50-priemka', 'PASS', karta=True), zadacha('Z54', f'SHA {c1}', sost='na_priemke')]
    rz = H.razobrat(zd, H.Git(str(repo)), [zapusk(c1)], TEPER - 86400)
    s = H.podschet(rz)
    assert s['prinyato'] == s['zel'] + s['vlito_ne_zel'] + s['zhdet'] == 3
    assert H.stroka_itog(s) == 'принято 3 · влито с зелёным 1 · ждут 1'
    tekst = H.otchet(rz, 'шапка')
    assert tekst[-1] == 'принято 3 · влито с зелёным 1 · ждут 1' and tekst[0] == 'шапка'
    assert 'напр 1: принято 1 · влито с зелёным 1 · ждут 0' in tekst
    assert 'напр 2: принято 2 · влито с зелёным 0 · ждут 1' in tekst
    assert any(ln.startswith('  Z52 напр 2') for ln in tekst) and any(ln.startswith('  Z51 напр 2 · предок main') for ln in tekst)


def test_otchet_vse_pechataet_vlitye_i_bez_vse_net(repo):
    c1 = kommit(repo, 'b.txt', 'b\n', 'Z55')
    opublikovat(repo)
    rz = H.razobrat([zadacha('Z55', f'SHA {c1}')], H.Git(str(repo)), [zapusk(c1)], TEPER - 86400)
    assert not any('все принятые' in ln for ln in H.otchet(rz))
    assert any('Z55' in ln and 'в main: предок main' in ln for ln in H.otchet(rz, vse=True))


def test_verdikt_v_stroke_zhdushchih(repo):
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, 'q.txt', 'q\n', 'не в main')
    g(repo, 'checkout', '-q', 'main')
    v1 = dict(itog='PASS', sha=sha, istochnik='Z56-priemka', aktualen=True)
    v2 = dict(itog='CHANGES', sha='1234567', istochnik='проверка p22', aktualen=False)
    rz = H.razobrat([zadacha('Z56', f'SHA {sha}', verdikt=v1), zadacha('Z57', f'SHA {sha}', verdikt=v2), zadacha('Z58', f'SHA {sha}')], H.Git(str(repo)), [], TEPER - 86400)
    t = '\n'.join(H.otchet(rz))
    assert 'Z56 напр 1 · SHA ' + sha[:9] + ' · PASS ·' in t
    assert 'CHANGES (на прошлую сдачу) (SHA вердикта 1234567)' in t
    assert 'вердикта нет' in t


# --- очередь: выгрузка, окно, вердикты -----------------------------------------------------------------------------------------------------------------------------------------

def test_vygruzit_okno_poslednyaya_sdacha_i_napr(tmp_path):
    t = TEPER
    put = ochered(tmp_path, [('Z1', 1, 'prinyata'), ('Z2', 2, 'prinyata'), ('Z3', 1, 'na_priemke'), ('Z4', 1, 'gotova'), ('Z5', 1, 'prinyata'), ('Z1-priemka', 1, 'prinyata')], [
        (t - 5000, 'Z1', 'sdana', 'старая SHA aaaaaaa1'), (t - 100, 'Z1', 'sdana', 'новая SHA bbbbbbb2'), (t - 50, 'Z1', 'prinyata', ''),
        (t - 100, 'Z2', 'sdana', 'SHA ccccccc3'), (t - 10, 'Z3', 'sdana', 'SHA ddddddd4'), (t - 10, 'Z4', 'sdana', 'не принята'),
        (t - 5 * 86400, 'Z5', 'sdana', 'давно'), (t - 20, 'Z1-priemka', 'sdana', '✔ PASS bbbbbbb2')])
    c = sqlite3.connect(put)
    rz = H.vygruzit(c, t - 86400)
    assert [(x['z'], x['sost'], x['karta']) for x in rz] == [('Z1', 'prinyata', False), ('Z2', 'prinyata', False), ('Z3', 'na_priemke', False), ('Z1-priemka', 'prinyata', True)]
    z1 = rz[0]
    assert z1['tekst'] == 'новая SHA bbbbbbb2' and z1['sdacha_t'] == t - 100                  # последняя сдача, не первая
    assert [x['z'] for x in H.vygruzit(c, t - 86400, napr=2)] == ['Z2']
    assert [x['z'] for x in H.vygruzit(c, t - 86400 * 10)] == ['Z1', 'Z2', 'Z3', 'Z5', 'Z1-priemka']
    c.close()


def test_vygruzit_verdikt_s5_karta_aktualnyj_ustarevshij(tmp_path):
    t = TEPER
    ev = [(t - 300, 'Z1', 'sdana', 'SHA aaaaaaa1'), (t - 200, 'Z1-priemka', 'sdana', '✔ PASS · aaaaaaa1'),
          (t - 300, 'Z2', 'sdana', 'SHA bbbbbbb2'), (t - 250, 'Z2-priemka', 'sdana', 'CHANGES REQUIRED: что-то · bbbbbbb2'), (t - 100, 'Z2', 'sdana', 'SHA ccccccc3'),
          (t - 100, 'Z3', 'sdana', 'SHA ddddddd4')]
    put = ochered(tmp_path, [('Z1', 1, 'prinyata'), ('Z2', 1, 'prinyata'), ('Z3', 1, 'prinyata')], ev,
                  proverki=[('Z3', 99, json.dumps(dict(itog='PASS', sha='ddddddd4', kto='p22')), t - 50), ('Z3', 1, json.dumps(dict(itog='CHANGES', sha='ddddddd4')), t - 90)])
    c = sqlite3.connect(put)
    z = {x['z']: x for x in H.vygruzit(c, t - 86400)}
    assert z['Z1']['verdikt'] == dict(itog='PASS', sha='aaaaaaa1', istochnik='Z1-priemka', aktualen=True)
    assert z['Z2']['verdikt']['itog'] == 'CHANGES' and z['Z2']['verdikt']['aktualen'] is False      # карточка старше новой сдачи
    assert z['Z3']['verdikt']['itog'] == 'PASS' and z['Z3']['verdikt']['aktualen'] is True and z['Z3']['verdikt']['istochnik'].startswith('проверка')
    c.close()


def test_vygruzit_bez_tablicy_proverok(tmp_path):
    put = tmp_path / 'b.sqlite'
    c = sqlite3.connect(put)
    c.execute('CREATE TABLE zadachi (id INTEGER PRIMARY KEY AUTOINCREMENT, z TEXT, napr INTEGER, sost TEXT)')
    c.execute('CREATE TABLE sobytiya (id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER, z TEXT, dejstvie TEXT, tekst TEXT)')
    c.execute("INSERT INTO zadachi (z, napr, sost) VALUES ('Z1', 1, 'prinyata')")
    c.execute("INSERT INTO sobytiya (t, z, dejstvie, tekst) VALUES (?, 'Z1', 'sdana', 'SHA aaaaaaa1')", (TEPER,))
    c.commit()
    assert H.vygruzit(c, TEPER - 10)[0]['verdikt'] is None
    c.close()


def test_skript_po_ssh_daet_to_zhe_chto_vygruzit(tmp_path):
    put = ochered(tmp_path, [('Z1', 1, 'prinyata')], [(TEPER - 10, 'Z1', 'sdana', 'SHA aaaaaaa1 ёё')])
    c = sqlite3.connect(put)
    nado = H.vygruzit(c, TEPER - 86400, None)
    c.close()
    p = subprocess.run([sys.executable, '-I', '-'], input=H.skript_vygruzki(str(put), TEPER - 86400, None), capture_output=True, encoding='utf-8', env=dict(os.environ, LC_ALL='C', PYTHONIOENCODING='ascii'), timeout=60)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == nado


def test_chitat_ochered_lokalno_tolko_chtenie(tmp_path):
    put = ochered(tmp_path, [('Z1', 1, 'prinyata')], [(TEPER - 10, 'Z1', 'sdana', 'SHA aaaaaaa1')])
    do = Path(put).read_bytes()
    assert [x['z'] for x in H.chitat_ochered(TEPER - 86400, None, put=str(put))] == ['Z1']
    assert Path(put).read_bytes() == do
    assert not list(tmp_path.glob('och.sqlite-*'))                                       # ни журнала, ни wal
    c = sqlite3.connect('file:' + str(put) + '?mode=ro', uri=True)
    with pytest.raises(sqlite3.OperationalError):
        c.execute("INSERT INTO zadachi (z, napr, sost) VALUES ('Zx', 1, 'prinyata')")
    c.close()


def test_chitat_ochered_po_ssh_kogda_fajla_net(tmp_path):
    zvany = []

    def run(cmd, **kw):
        zvany.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps([dict(z='Z9')]), stderr='')
    assert H.chitat_ochered(1, 3, put=str(tmp_path / 'net.sqlite'), run=run) == [dict(z='Z9')]
    cmd, kw = zvany[0]
    assert cmd[:3] == ['ssh', '-o', 'BatchMode=yes'] and cmd[-3:] == ['python3', '-I', '-']
    assert 'mode=ro' in kw['input'] and 'query_only' in kw['input'] and ', 1, 3)' in kw['input']

    def ploho(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 255, stdout='', stderr='нет связи')
    with pytest.raises(RuntimeError, match='очередь недоступна'):
        H.chitat_ochered(1, None, put=str(tmp_path / 'net.sqlite'), run=ploho)


# --- только чтение ------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_chitat_ochered_otkryvaet_tolko_mode_ro(tmp_path, monkeypatch):
    put = ochered(tmp_path, [('Z1', 1, 'prinyata')], [(TEPER - 10, 'Z1', 'sdana', 'SHA aaaaaaa1')])
    zapis = []
    nastoyashchij = sqlite3.connect

    def podmena(*a, **kw):
        zapis.append((a, kw))
        return nastoyashchij(*a, **kw)
    monkeypatch.setattr(sqlite3, 'connect', podmena)
    H.chitat_ochered(TEPER - 86400, None, put=str(put))
    assert len(zapis) == 1 and zapis[0][1].get('uri') is True and zapis[0][0][0].endswith('?mode=ro')
    assert 'mode=ro' in H.skript_vygruzki(str(put), 1, None) and 'PRAGMA query_only=1' in H.skript_vygruzki(str(put), 1, None)


def test_svoi_kommity_bolshe_predela_ne_razbiraem(repo, monkeypatch):
    g(repo, 'checkout', '-q', '-b', 'vetka')
    kommit(repo, 'x.txt', 'x\n', 'раз')
    sha = kommit(repo, 'y.txt', 'y\n', 'два')
    git = H.Git(str(repo))
    assert len(git.svoi_kommity(sha)) == 2
    monkeypatch.setattr(H, 'MAX_KOMMITOV_SDACHI', 1)
    assert git.svoi_kommity(sha) is None


def test_fajl_dobavlen_dvazhdy_prizemlenie_po_pervomu_dobavleniyu(repo):
    pervyj = kommit(repo, 'tests/t.test.ts', 'v1\n', 'добавлен')
    g(repo, 'rm', '-q', 'tests/t.test.ts')
    g(repo, 'commit', '-q', '-m', 'убран')
    kommit(repo, 'tests/t.test.ts', 'v2\n', 'добавлен снова')
    opublikovat(repo)
    assert H.Git(str(repo)).kommit_dobavivshij('tests/t.test.ts') == pervyj


def test_git_i_gh_zovut_tolko_chitayushchie_komandy(repo):
    zvany = []

    def run(cmd, **kw):
        zvany.append(cmd)
        return subprocess.run(cmd, **kw)
    git = H.Git(str(repo), run=run)
    sha = kommit(repo, 'b.txt', 'b\n', 'Z60')
    opublikovat(repo)
    rz = H.razobrat([zadacha('Z60', f'SHA {sha} tests/x.test.ts'), zadacha('Z61', 'Z61 нет')], git, [zapusk(sha)], TEPER - 86400)
    assert rz[0]['kategoriya'] == 'vlito'
    git.g('log', '-p', '-U0', 'origin/main', timeout=30)
    git.kommit_dobavivshij('a.txt')
    git.dvojnik_v_main(sha, TEPER - 86400)
    podkomandy = {c[3] for c in zvany if c[0] == 'git'}
    assert podkomandy <= {'rev-parse', 'merge-base', 'rev-list', 'diff-tree', 'patch-id', 'log', 'cat-file'}, podkomandy
    gh = []
    Ci = H.Ci(str(repo), run=lambda cmd, **kw: gh.append(cmd) or subprocess.CompletedProcess(cmd, 0, stdout='[]', stderr=''))
    assert Ci.zapuski() == []
    assert gh[0][:3] == ['gh', 'run', 'list'] and 'CI gate' in gh[0] and 'main' in gh[0]


def test_ci_gh_oshibka_dayot_none(repo):
    assert H.Ci(str(repo), run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, stdout='', stderr='нет токена')).zapuski() is None
    assert H.Ci(str(repo), run=lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout='не json', stderr='')).zapuski() is None

    def net_gh(cmd, **kw):
        raise OSError('нет gh')
    assert H.Ci(str(repo), run=net_gh).zapuski() is None


def test_sostoyanie_repo_i_ocheredi_posle_zapuska_ne_menyaetsya(repo, tmp_path, capsys):
    sha = kommit(repo, 'b.txt', 'b\n', 'Z70 готово')
    opublikovat(repo)
    put = ochered(tmp_path, [('Z70', 1, 'prinyata')], [(TEPER - 10, 'Z70', 'sdana', f'SHA {sha}')])
    do_ref = g(repo, 'for-each-ref')
    do_st = g(repo, 'status', '--porcelain')
    do_q = Path(put).read_bytes()
    os.environ['OCHERED_DB'] = str(put)
    try:
        assert H.main(['--repo', str(repo)], teper=TEPER, ci=FakeCi([zapusk(sha)])) == 0
    finally:
        del os.environ['OCHERED_DB']
    assert g(repo, 'for-each-ref') == do_ref and g(repo, 'status', '--porcelain') == do_st and Path(put).read_bytes() == do_q
    out = capsys.readouterr().out.strip().splitlines()
    assert out[0].startswith('Хвост вливания · origin/main ' + g(repo, 'rev-parse', 'main') + ' ') and 'задач в окне 1' in out[0]
    assert out[-1] == 'принято 1 · влито с зелёным 1 · ждут 0'
    assert not list(tmp_path.glob('*.sqlite-*'))


def test_shapka_pokazyvaet_chto_origin_main_ne_vidno(tmp_path):
    put = ochered(tmp_path, [], [])
    a = args(repo=str(tmp_path / 'net-repo'))
    os.makedirs(a.repo)
    os.environ['OCHERED_DB'] = str(put)
    try:
        st = H.sobrat(a, teper=TEPER, ci=FakeCi(None))
    finally:
        del os.environ['OCHERED_DB']
    assert 'origin/main НЕ ВИДЕН' in st[0] and st[-1] == 'принято 0 · влито с зелёным 0 · ждут 0'


# --- Z4284: тесты на мутантов, выживших при приёмке p18 (отчёт otchet-4111-priemka-p18.md) ----------------------------------------------------------------------------

def kommit_s_datoj(w, imya, tekst, zagolovok, t):
    """Коммит с датой автора и коммитера t (epoch): проверка окна по времени."""
    p = Path(w) / imya
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(tekst)
    g(w, 'add', '.')
    env = dict(ENV, GIT_AUTHOR_DATE='%d +0000' % t, GIT_COMMITTER_DATE='%d +0000' % t)
    subprocess.run(['git', '-C', str(w), 'commit', '-q', '-m', zagolovok], check=True, capture_output=True, env=env)
    return g(w, 'rev-parse', 'HEAD')


def test_fajl_testa_iskhetsya_v_origin_main_a_ne_v_head(repo):
    """Основная копия директора часто стоит на старом HEAD: файл теста, которого нет в origin/main, — не «влито», даже если он есть в HEAD; и наоборот."""
    put = 'tests/unit/tolko-v-vetke.test.ts'
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, put, 'it()\n', 'Z93 только в ветке')                      # HEAD = vetka, origin/main его не видит
    assert H.Git(str(repo)).sushchestvuet_v_main(put) is False
    d = razbor(repo, [zadacha('Z93', f'готово SHA {sha}, тест {put}')], [])['Z93']
    assert d['kategoriya'] == 'zhdet' and d['priznak'] == ''
    g(repo, 'checkout', '-q', 'main')
    put2 = 'tests/unit/est-v-main.test.ts'
    kommit(repo, put2, 'it()\n', 'тест влит без номера')
    opublikovat(repo)
    g(repo, 'checkout', '-q', '-b', 'staraya', 'HEAD~1')                          # HEAD старее origin/main: файла в нём нет
    assert not (repo / put2).exists() and H.Git(str(repo)).sushchestvuet_v_main(put2) is True
    d2 = razbor(repo, [zadacha('Z94', f'готово SHA {sha}, тест {put2}')], [])['Z94']
    assert d2['kategoriya'] == 'vlito' and d2['priznak'] == 'файл теста в main'


@pytest.mark.parametrize('dnej,najden', [(5, True), (6, True), (8, False)])
def test_zapas_okna_vlitoe_ranshe_nachala_okna_nahoditsya_v_predelah_zapasa(repo, dnej, najden):
    """Окно сверки 2 суток + запас 7: коммит main с номером Z на 5–6 суток раньше начала окна находится, на 8 — нет."""
    nachalo_okna = TEPER - 2 * 86400
    kommit_s_datoj(repo, 'c.txt', 'c\n', 'Z90 влито раньше окна', nachalo_okna - dnej * 86400)
    opublikovat(repo)
    d = razbor(repo, [zadacha('Z90', 'готово')], [])['Z90']
    assert (d['kategoriya'], d['priznak']) == (('vlito', 'номер Z в коммите') if najden else ('bez_koda', ''))


def test_vlito_bez_najdennogo_kommita_main_ci_net_zapuskov_a_ne_zelenyj(repo, monkeypatch):
    """Влито по файлу теста, но коммит main, добавивший файл, найти не вышло: CI — «нет запусков», а не «зелёный»; в «с зелёным» не считается."""
    put = 'tests/unit/lk-y.test.ts'
    kommit(repo, put, 'it()\n', 'тест влит без номера')
    opublikovat(repo)
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, 'q.txt', 'q\n', 'не в main')
    g(repo, 'checkout', '-q', 'main')
    monkeypatch.setattr(H.Git, 'kommit_dobavivshij', lambda self, p: '')
    golova = g(repo, 'rev-parse', 'main')
    d = razbor(repo, [zadacha('Z92', f'Z92 SHA {sha}, тест {put}')], [zapusk(golova)])['Z92']
    assert d['kategoriya'] == 'vlito' and d['kommit'] == '' and d['ci'] == 'нет запусков'
    assert H.podschet([d])['zel'] == 0 and H.podschet([d])['vlito_ne_zel'] == 1


def test_patch_id_vsegda_so_stable(repo):
    """Оба вызова `git patch-id` (коммит сдачи и весь main за окно) — со `--stable`: перестановка файлов и кусков в дифф не меняет ID."""
    zvany = []

    def run(cmd, **kw):
        zvany.append(cmd)
        return subprocess.run(cmd, **kw)
    g(repo, 'checkout', '-q', '-b', 'vetka')
    sha = kommit(repo, 'x.txt', 'x\n', 'правка')
    g(repo, 'checkout', '-q', 'main')
    g(repo, 'cherry-pick', sha)
    opublikovat(repo)
    git = H.Git(str(repo), run=run)
    assert git.dvojnik_v_main(sha, TEPER - 86400) == g(repo, 'rev-parse', 'main')
    pid = [c for c in zvany if c[3] == 'patch-id']
    assert len(pid) == 2 and all('--stable' in c for c in pid), pid


def test_sha_ne_koroche_7_znakov_ni_po_slovu_ni_golym_tokenom(repo):
    """«коммит a1b2c3» (6 знаков) и голый токен из 4–6 знаков — не SHA: иначе любой короткий hex из текста «находит» чужой коммит и даёт ложное «влито»."""
    for i in range(200):                              # нужен коммит, чьи первые 4–6 знаков содержат и букву, и цифру (голый токен)
        sha = kommit(repo, 'c%d.txt' % i, 'c%d\n' % i, 'правка без номера')
        if all(any(ch in 'abcdef' for ch in sha[:n]) and any(ch.isdigit() for ch in sha[:n]) for n in (4, 5, 6)):
            break
    else:
        pytest.fail('не нашёл коммит с подходящим началом SHA')
    opublikovat(repo)
    for tekst in (f'готово, коммит {sha[:6]}', f'готово, SHA {sha[:5]}', f'готово, commit {sha[:4]}', f'готово {sha[:6]}', f'готово {sha[:5]}', f'готово {sha[:4]}'):
        d = razbor(repo, [zadacha('Z95', tekst)], [])['Z95']
        assert d['sha'] == '' and d['kategoriya'] == 'bez_koda', (tekst, d['sha'], d['kategoriya'])
    d = razbor(repo, [zadacha('Z96', f'готово, коммит {sha[:7]}')], [zapusk(sha)])['Z96']       # 7 знаков — уже SHA
    assert d['sha'] == sha[:7] and d['kategoriya'] == 'vlito'


def test_chitat_ochered_lokalno_query_only_do_pervogo_zaprosa(tmp_path, monkeypatch):
    """Страховка поверх mode=ro: `PRAGMA query_only=1` выполняется на локальном соединении раньше выборки."""
    put = ochered(tmp_path, [('Z1', 1, 'prinyata')], [(TEPER - 10, 'Z1', 'sdana', 'SHA aaaaaaa1')])
    zvany = []
    nastoyashchij = sqlite3.connect

    class Proksi:
        def __init__(self, c):
            self._c = c

        def execute(self, sql, *a, **kw):
            zvany.append(sql)
            return self._c.execute(sql, *a, **kw)

        def __getattr__(self, imya):
            return getattr(self._c, imya)
    monkeypatch.setattr(sqlite3, 'connect', lambda *a, **kw: Proksi(nastoyashchij(*a, **kw)))
    assert [x['z'] for x in H.chitat_ochered(TEPER - 86400, None, put=str(put))] == ['Z1']
    assert zvany[0] == 'PRAGMA query_only=1' and len(zvany) > 1, zvany
