"""Z180-f3-avtosborka-c1 (c8): автосборка заливки у c1 — настоящий git во временных репозиториях и копия файла очереди c1 (боевой файл, ХОД и main не трогаются).
Критерии брифа: сухой прогон на файле очереди; конфликтная пачка не ломает остальные; статусы v-sborke/konflikt/ci-krasnyj пишутся в файл c1 и читаются сигналом заливки (signal_sbornoj)."""
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import avtosborka_c1 as A  # noqa: E402
import signal_sbornoj as SB  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t.invalid', GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t.invalid', GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
NOW = 12 * 60 + 30      # 12:30 по Лондону


def g(repo, *a):
    r = subprocess.run(['git', '-C', str(repo), *a], capture_output=True, text=True, env=ENV)
    assert r.returncode == 0, (a, r.stderr)
    return r.stdout.strip()


def zapisat(repo, fajl, tekst, msg):
    p = repo / fajl
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(tekst, encoding='utf-8')
    g(repo, 'add', fajl)
    g(repo, 'commit', '-q', '-m', msg)
    return g(repo, 'rev-parse', 'HEAD')


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / 'repo'
    r.mkdir()
    g(r, 'init', '-q', '-b', 'main')
    zapisat(r, 'obshchij.txt', 'a\nb\nc\n', 'osnova')
    zapisat(r, 'x.txt', '1\n', 'osnova2')
    return r


def vetka(repo, imya, fajl, tekst, ot='main'):
    """Ветка imya от ot с одним коммитом (файл fajl = tekst); возвращает SHA; возвращается на main."""
    g(repo, 'checkout', '-q', '-b', imya, ot)
    sha = zapisat(repo, fajl, tekst, imya)
    g(repo, 'checkout', '-q', 'main')
    return sha


def stroka(sha, kto='c8', z='Z1', minut_nazad=20, status='zhdet', opis='описание'):
    t = (NOW - minut_nazad) % 1440
    return f'{sha[:9]}\t{kto}\t{z} {opis}\t{t // 60:02d}:{t % 60:02d}\t{status}'


def tsv(*strok):
    return 'sha\tkto\tzadacha\tprinyato_HHMM\tstatus\n' + '\n'.join(strok) + '\n'


# ---------- разбор и решение о запуске ----------

def test_razobrat_chitaet_format_c1_i_nomer_sborki():
    r = A.razobrat(tsv(stroka('a' * 12, status='v-sborke 360'), stroka('b' * 12, status='zhdet-priemki'), stroka('c' * 12, status='zhdet')) + '# комментарий\n\nкороткая\tстрока\n')
    assert [(x['baza'], x['nomer']) for x in r] == [('v_sborke', '360'), ('zhdet_priemki', ''), ('zhdet', '')]
    assert r[0]['t'] == (NOW - 20) and r[0]['kto'] == 'c8'


def test_gotovye_tolko_zhdet_srochnye_pervymi_potom_starshie():
    rows = A.razobrat(tsv(stroka('1' * 12, z='Z1', minut_nazad=5), stroka('2' * 12, z='Z2', minut_nazad=30), stroka('3' * 12, z='Z3', minut_nazad=2, opis='СРОЧНО правка'),
                          stroka('4' * 12, z='Z4', status='zhdet-priemki'), stroka('5' * 12, z='Z5', status='v-main')))
    assert [r['z'] if 'z' in r else r['zadacha'][:2] for r in A.gotovye(rows, NOW)] == ['Z3', 'Z2', 'Z1']


@pytest.mark.parametrize('minuty, srochno, zapusk', [((3, 5, 7), False, False), ((3, 5, 7, 9), False, True), ((16,), False, True), ((14,), False, False), ((1,), True, True)])
def test_porogi_zapuska_4_ili_15_min_ili_srochnaya(minuty, srochno, zapusk):
    rows = A.razobrat(tsv(*[stroka(f'{i + 1:x}' * 12, z=f'Z{i}', minut_nazad=m, opis='срочно' if srochno else 'x') for i, m in enumerate(minuty)]))
    r = A.reshit_zapusk(A.gotovye(rows, NOW), NOW)
    assert r['zapusk'] is zapusk, r
    assert SB.SB_N1 == 4 and SB.SB_MIN1 == 15      # пороги — один источник с сигналом заливки


# ---------- сборка ----------

def test_konfliktnaya_pachka_ne_lomaet_ostalnye_i_zavisimaya_otlozhena(repo):
    s1 = vetka(repo, 'p1', 'p1.txt', 'one\n')
    s2 = vetka(repo, 'p2', 'obshchij.txt', 'a\nB2\nc\n')
    s3 = vetka(repo, 'p3', 'obshchij.txt', 'a\nB3\nc\n')      # правит ту же строку, что p2 → конфликт после p2
    g(repo, 'checkout', '-q', 'p3')
    s4 = zapisat(repo, 'p4.txt', 'child\n', 'p4 поверх p3')      # зависит от конфликтной p3
    g(repo, 'checkout', '-q', 'main')
    s5 = vetka(repo, 'p5', 'p5.txt', 'five\n')
    rows = A.razobrat(tsv(*[stroka(s, kto=f'a{i}', z=f'Z{i}', minut_nazad=30 - i) for i, s in enumerate((s1, s2, s3, s4, s5), 1)]))
    p = A.sobrat(str(repo), 'main', A.gotovye(rows, NOW))
    assert [r['zadacha'][:2] for r in p['vklyucheno']] == ['Z1', 'Z2', 'Z5']
    assert [r['zadacha'][:2] for r, _ in p['konflikty']] == ['Z3'] and p['konflikty'][0][1] == ['obshchij.txt']
    assert [(r['zadacha'][:2], ot) for r, ot in p['zavisyat']] == [('Z4', s3[:9])]
    assert p['oshibki'] == [] and p['uzhe'] == []
    g(repo, 'checkout', '-q', p['itog'])      # итог — настоящий коммит: в нём пачки 1, 2, 5; конфликтной (p3) и зависимой (p4) нет
    assert sorted(f for f in os.listdir(repo) if f.endswith('.txt')) == ['obshchij.txt', 'p1.txt', 'p5.txt', 'x.txt']
    assert (repo / 'obshchij.txt').read_text() == 'a\nB2\nc\n'
    assert g(repo, 'rev-parse', 'main') != p['itog'] and g(repo, 'branch', '--show-current') == ''


def test_pachka_uzhe_v_baze_i_neizvestnyj_sha(repo):
    s1 = vetka(repo, 'p1', 'p1.txt', 'one\n')
    g(repo, 'merge', '-q', '--ff-only', 'p1')      # p1 уже в main
    s2 = vetka(repo, 'p2', 'p2.txt', 'two\n')
    rows = A.razobrat(tsv(stroka(s1, z='Z1'), stroka('f' * 40, z='Z9'), stroka(s2, z='Z2')))
    p = A.sobrat(str(repo), 'main', rows)
    assert [r['zadacha'][:2] for r in p['uzhe']] == ['Z1'] and [r['zadacha'][:2] for r in p['vklyucheno']] == ['Z2']
    assert [r['zadacha'][:2] for r, _ in p['oshibki']] == ['Z9']


def test_baza_ne_najdena_ponyatnaya_oshibka(repo):
    with pytest.raises(RuntimeError, match='нет-такой-базы'):
        A.sobrat(str(repo), 'нет-такой-базы', [])


def test_sborka_ne_trogaet_vetki_i_rabochuyu_papku(repo):
    s1 = vetka(repo, 'p1', 'p1.txt', 'one\n')
    do = g(repo, 'for-each-ref', '--format=%(refname) %(objectname)')
    A.sobrat(str(repo), 'main', A.razobrat(tsv(stroka(s1))))
    assert g(repo, 'for-each-ref', '--format=%(refname) %(objectname)') == do and g(repo, 'status', '--short') == ''


def test_plan_ne_bolshe_shesti_ostalnye_v_sleduyushchuyu(repo):
    ss = [vetka(repo, f'p{i}', f'f{i}.txt', f'{i}\n') for i in range(7)]
    tx = tsv(*[stroka(s, z=f'Z{i}', minut_nazad=40 - i) for i, s in enumerate(ss)])
    p = A.plan_sborki(tx, str(repo), 'main', NOW)
    assert A.MAKS_V_SBORNOJ == 6 and len(p['vklyucheno']) == 6 and [r['zadacha'][:2] for r in p['otlozheny']] == ['Z6']


def test_plan_rano_ne_sobiraet(repo):
    s1 = vetka(repo, 'p1', 'p1.txt', 'one\n')
    p = A.plan_sborki(tsv(stroka(s1, minut_nazad=3)), str(repo), 'main', NOW)
    assert p['reshenie']['zapusk'] is False and p['vklyucheno'] == []
    assert A.plan_sborki(tsv(stroka(s1, minut_nazad=3)), str(repo), 'main', NOW, vse=True)['vklyucheno'][0]['sha'] == s1[:9]


# ---------- красный CI ----------

def test_krasnyj_ci_delit_popolam_i_nahodit_vinovnuyu():
    pachki = [{'n': i} for i in range(6)]
    vyzovy = []

    def ci(p):
        vyzovy.append(len(p))
        return all(x['n'] != 3 for x in p)      # пачка №3 краснит сборную
    zel, kr = A.razdelit_krasnoe(pachki, ci)
    assert [x['n'] for x in kr] == [3] and [x['n'] for x in zel] == [0, 1, 2, 4, 5]
    assert len(vyzovy) <= 6      # не по одной: бинарный поиск + итоговая проверка


def test_krasnyj_ci_zelenyj_ne_trogaem_i_dve_krasnye():
    assert A.razdelit_krasnoe([{'n': 1}, {'n': 2}], lambda p: True) == ([{'n': 1}, {'n': 2}], [])
    zel, kr = A.razdelit_krasnoe([{'n': i} for i in range(5)], lambda p: not any(x['n'] in (1, 4) for x in p))
    assert [x['n'] for x in kr] == [1, 4] and [x['n'] for x in zel] == [0, 2, 3]
    assert A.razdelit_krasnoe([], lambda p: False) == ([], [])


# ---------- запись статусов ----------

def test_obnovit_tsv_menyaet_tolko_pyatuyu_kolonku_i_tolko_dopustimye(tmp_path):
    f = tmp_path / 'ochered-zhdut-c1.tsv'
    ishod = tsv(stroka('a' * 12, z='Z1'), stroka('b' * 12, z='Z2', status='v-main'), stroka('c' * 12, z='Z3', status='zhdet-priemki'), stroka('d' * 12, z='Z4', status='v-sborke 359'), '# хвост без перевода строки')
    f.write_text(ishod, encoding='utf-8')
    os.chmod(f, 0o640)
    izm, prop = A.obnovit_tsv(str(f), {'a' * 9: 'v-sborke 360', 'b' * 9: 'konflikt', 'c' * 9: 'konflikt', 'd' * 9: 'konflikt', 'e' * 9: 'konflikt'})
    assert [(s[:1], b, n) for s, b, n in izm] == [('a', 'zhdet', 'v-sborke 360'), ('d', 'v-sborke 359', 'konflikt')]
    assert sorted(s[:1] for s, _ in prop) == ['b', 'c', 'e']      # v-main, ждёт приёмки и неизвестный SHA — не трогаем
    novye = f.read_text(encoding='utf-8').split('\n')
    stare = ishod.split('\n')
    razl = [i for i, (x, y) in enumerate(zip(stare, novye)) if x != y]
    assert len(novye) == len(stare) and razl == [1, 4]
    assert novye[1].split('\t')[:4] == stare[1].split('\t')[:4] and novye[1].split('\t')[4] == 'v-sborke 360'
    assert os.stat(f).st_mode & 0o777 == 0o640
    assert [x for x in os.listdir(tmp_path) if x.startswith('.avtosborka')] == []


def test_obnovit_tsv_suho_ne_pishet_a_bez_izmenenij_obnovlyaet_mtime(tmp_path):
    f = tmp_path / 'q.tsv'
    f.write_text(tsv(stroka('a' * 12)), encoding='utf-8')
    os.utime(f, (1, 1))
    A.obnovit_tsv(str(f), {'a' * 9: 'konflikt'}, suho=True)
    assert f.read_text().count('konflikt') == 0 and os.stat(f).st_mtime == 1
    A.obnovit_tsv(str(f), {})      # ничего не меняем, но файл «свежий» — сигнал заливки не решит, что очередь не ведётся
    assert os.stat(f).st_mtime > 1000


def test_statusy_chitayutsya_signalom_zalivki(tmp_path):
    """Контракт с signal_sbornoj: v-sborke N, konflikt, ci-krasnyj — состояния, которые он знает; v-sborke дольше 45 мин — «зависла»."""
    f = tmp_path / 'q.tsv'
    f.write_text(tsv(stroka('a' * 12, z='Z1'), stroka('b' * 12, z='Z2'), stroka('c' * 12, z='Z3')), encoding='utf-8')
    A.obnovit_tsv(str(f), {'a' * 9: 'v-sborke 360', 'b' * 9: 'konflikt', 'c' * 9: 'ci-krasnyj'})
    r = SB.razbor_tsv('@@@MTIME 1\n' + f.read_text(encoding='utf-8'))
    assert [(x['sost'], x['sborka']) for x in r['rows']] == [('v_sborke', '360'), ('konflikt', ''), ('ci_krasnyj', '')] and r['oshibki'] == []


# ---------- команда ----------

def test_komanda_plan_ne_pishet_a_zapisat_pishet_statusy_i_vetku(repo, tmp_path, capsys):
    s1 = vetka(repo, 'p1', 'p1.txt', 'one\n')
    s2 = vetka(repo, 'p2', 'obshchij.txt', 'a\nB2\nc\n')
    s3 = vetka(repo, 'p3', 'obshchij.txt', 'a\nB3\nc\n')
    s4 = vetka(repo, 'p4', 'p4.txt', 'four\n')
    f = tmp_path / 'ochered-zhdut-c1.tsv'
    tx = tsv(stroka(s1, z='Z1'), stroka(s2, z='Z2'), stroka(s3, z='Z3'), stroka(s4, z='Z4'), stroka('9' * 12, z='Z5', status='v-main'))
    f.write_text(tx, encoding='utf-8')
    obshchie = ['--tsv', str(f), '--repo', str(repo), '--baza', 'main', '--seichas', f'{NOW // 60:02d}:{NOW % 60:02d}']
    assert A.main(['plan', *obshchie]) == 0
    assert f.read_text(encoding='utf-8') == tx and 'КОНФЛИКТ' in capsys.readouterr().out      # plan ничего не пишет
    assert A.main(['zapisat', *obshchie, '--nomer', '360', '--vetka', 'sborka-360']) == 0
    novyj = f.read_text(encoding='utf-8')
    assert [ln.split('\t')[4] for ln in novyj.split('\n')[1:6]] == ['v-sborke 360', 'v-sborke 360', 'konflikt', 'v-sborke 360', 'v-main']
    assert g(repo, 'rev-parse', 'sborka-360') and g(repo, 'show', 'sborka-360:p4.txt') == 'four'
    f.write_text(tx, encoding='utf-8')
    assert A.main(['zapisat', *obshchie, '--vetka', 'sborka-360']) == 4      # вторая сборная под тем же именем ветки — отказ, чужую ветку не двигаем
    assert A.main(['plan', '--tsv', str(tmp_path / 'net.tsv')]) == 2


def test_komanda_krasnyj_pomechaet_ci_krasnyj(tmp_path, capsys):
    f = tmp_path / 'q.tsv'
    f.write_text(tsv(stroka('a' * 12, status='v-sborke 360'), stroka('b' * 12, status='v-main')), encoding='utf-8')
    assert A.main(['krasnyj', 'a' * 9, 'b' * 9, '--tsv', str(f)]) == 4      # b — v-main, не трогаем и сообщаем
    assert [ln.split('\t')[4] for ln in f.read_text().split('\n')[1:3]] == ['ci-krasnyj', 'v-main']
    assert A.main(['krasnyj', '--tsv', str(f)]) == 2


def test_zhivoj_fajl_c1_zhdet_s_nomerom_ozhidaetsya_dublikat(repo, tmp_path):
    """Формы из настоящего файла c1 (30.12): `zhdet-379` (расписано c1 вручную), «ожидается» вместо SHA, одна пачка двумя строками."""
    s1 = vetka(repo, 'p1', 'p1.txt', 'one\n')
    s2 = vetka(repo, 'p2', 'p2.txt', 'two\n')
    s3 = vetka(repo, 'p3', 'p3.txt', 'three\n')
    tx = tsv(stroka(s1, z='Z1', status='zhdet'), 'ожидается\ta14\tZ101-knopka (ветки ещё нет)\t15:33\tzhdet', stroka(s2, z='Z2', status='zhdet-379'), stroka(s3, z='Z3a', status='zhdet-383'), stroka(s3, z='Z3b', status='zhdet-383'))
    rows = A.razobrat(tx)
    assert len(rows) == 4      # «ожидается» не пачка
    assert [r['zadacha'][:2] for r in A.gotovye(rows, NOW)] == ['Z1']      # по умолчанию — только без номера
    assert [r['zadacha'][:2] for r in A.gotovye(rows, NOW, '379')] == ['Z2']
    assert [r['zadacha'][:3] for r in A.gotovye(rows, NOW, '383')] == ['Z3a']      # дубль SHA — одна пачка
    p = A.plan_sborki(tx, str(repo), 'main', NOW, po_nomeru='379')      # порог (4 / 15 мин) не нужен — расписала c1
    assert p['reshenie']['zapusk'] and [r['zadacha'][:2] for r in p['vklyucheno']] == ['Z2']
    f = tmp_path / 'q.tsv'
    f.write_text(tx, encoding='utf-8')
    izm, _ = A.obnovit_tsv(str(f), {s3[:9]: 'v-sborke 383'})
    assert len(izm) == 2 and f.read_text().count('v-sborke 383') == 2      # обе строки одной пачки


def test_net_pachek_k_sborke_rano_ne_zapisyvaet(repo, tmp_path):
    s1 = vetka(repo, 'p1', 'p1.txt', 'one\n')
    f = tmp_path / 'q.tsv'
    tx = tsv(stroka(s1, minut_nazad=2))
    f.write_text(tx, encoding='utf-8')
    assert A.main(['zapisat', '--tsv', str(f), '--repo', str(repo), '--baza', 'main', '--seichas', f'{NOW // 60:02d}:{NOW % 60:02d}']) == 0
    assert f.read_text(encoding='utf-8') == tx


# ---------- правка по приёмке a16: пачка, чей патч УЖЕ в main, не ждёт и не «конфликтует сама с собой» (живой пример b34b6f55f) ----------

def vlit_cherry_pickom(repo, vetka_, sha, potom=None):
    """Патч пачки (последний коммит ветки) ложится в main cherry-pick'ом под НОВЫМ SHA (как ребейз c1); potom=(файл, текст) — ещё один коммит поверх, чтобы наивный merge дал конфликт."""
    g(repo, 'checkout', '-q', 'main')
    zapisat(repo, 'prosloyka.txt', f'{sha}\n', 'прослойка main')      # у cherry-pick другой родитель → другой SHA (иначе git воспроизвёл бы тот же коммит)
    g(repo, 'cherry-pick', sha)
    if potom:
        zapisat(repo, potom[0], potom[1], 'после')


def test_zhdet_i_v_main_odnoj_sha_ne_pachka_b34b6f55f():
    """В файле c1 пачка двумя строками: zhdet и v-main (стр. 56/57) — gotovye брал первую и не смотрел на вторую."""
    rows = A.razobrat(tsv(stroka('b' * 12, z='Z1', status='zhdet'), stroka('b' * 12, z='Z1', status='v-main'), stroka('c' * 12, z='Z2', status='zhdet')))
    assert [r['zadacha'][:2] for r in A.gotovye(rows, NOW)] == ['Z2']
    assert [r['zadacha'][:2] for r in A.gotovye(A.razobrat(tsv(stroka('c' * 12, z='Z2', status='zhdet'), stroka('b' * 12, z='Z1', status='v-main'))), NOW)] == ['Z2']      # порядок строк не важен
    assert [r['zadacha'][:2] for r in A.gotovye(A.razobrat(tsv(stroka('b' * 12, z='Z1', status='zhdet'), stroka('b' * 12, z='Z1', status='v-main 385'))), NOW)] == []


def test_patch_uzhe_v_main_pod_drugim_sha_ne_konflikt(repo):
    s1 = vetka(repo, 'p1', 'obshchij.txt', 'a\nB1\nc\n')
    vlit_cherry_pickom(repo, 'p1', s1, potom=('obshchij.txt', 'a\nB1-potom\nc\n'))      # в main тот же патч (другой SHA) и ещё правка поверх
    assert A.git(str(repo), 'merge-tree', '--write-tree', 'main', s1)[0] == 1      # наивный merge — настоящий git-конфликт: ровно ложный конфликт b34b6f55f
    s2 = vetka(repo, 'p2', 'p2.txt', 'two\n')
    p = A.sobrat(str(repo), 'main', A.razobrat(tsv(stroka(s1, z='Z1'), stroka(s2, z='Z2'))))
    assert [(r['zadacha'][:2], r['vlita']) for r in p['uzhe']] == [('Z1', 'patch')]
    assert p['konflikty'] == [] and [r['zadacha'][:2] for r in p['vklyucheno']] == ['Z2']


def test_chast_patchej_v_main_ne_uzhe(repo):
    """Пачка из двух коммитов: один уже в main (cherry-pick), второй нет — это НЕ «уже», берём в сборную."""
    g(repo, 'checkout', '-q', '-b', 'p1', 'main')
    c1 = zapisat(repo, 'p1.txt', 'one\n', 'первый коммит пачки')
    c2 = zapisat(repo, 'p2.txt', 'two\n', 'второй коммит пачки')
    vlit_cherry_pickom(repo, 'p1', c1)
    assert A.vlita(str(repo), 'main', c2) == ''
    p = A.sobrat(str(repo), 'main', A.razobrat(tsv(stroka(c2))))
    assert p['uzhe'] == [] and len(p['vklyucheno']) == 1


def test_vlita_predok_patch_tema_i_net(repo):
    s1 = vetka(repo, 'p1', 'p1.txt', 'one\n')
    g(repo, 'merge', '-q', '--ff-only', 'p1')
    s2 = vetka(repo, 'p2', 'p2.txt', 'two\n')
    s3 = vetka(repo, 'p3', 'p3.txt', 'three\n')
    vlit_cherry_pickom(repo, 'p3', s3)
    g(repo, 'checkout', '-q', '-b', 'p4', 'main~1')
    s4 = zapisat(repo, 'p4.txt', 'drugoj patch\n', 'p3')      # тема как у влитого коммита (p3), патч другой — «по теме»
    g(repo, 'checkout', '-q', 'main')
    r = str(repo)
    assert [A.vlita(r, 'main', s) for s in (s1, s2, s3, s4)] == ['predok', '', 'patch', 'tema']


def test_vlitye_ne_schitayutsya_v_pogore_zapuska(repo):
    """3 новые + 1 уже влитая: по строкам файла ждущих 4 (порог), на деле 3 и все свежие → рано; раньше сборка запускалась бы из-за влитой."""
    sv = [vetka(repo, f'p{i}', f'f{i}.txt', f'{i}\n') for i in range(1, 4)]
    vlit = vetka(repo, 'pv', 'v.txt', 'v\n')
    g(repo, 'merge', '-q', '--ff-only', 'pv')
    tx = tsv(*[stroka(s, z=f'Z{i}', minut_nazad=3) for i, s in enumerate(sv, 1)], stroka(vlit, z='Z9', minut_nazad=3))
    assert A.reshit_zapusk(A.gotovye(A.razobrat(tx), NOW), NOW)['zapusk'] is True      # без правки считалось бы 4 — пора
    p = A.plan_sborki(tx, str(repo), 'main', NOW)
    assert p['reshenie']['zapusk'] is False and [(r['zadacha'][:2], r['vlita']) for r in p['uzhe']] == [('Z9', 'predok')]


def test_zapisat_pomechaet_vlitye_v_main_a_po_teme_i_dubl_sborki_net(repo, tmp_path):
    s1 = vetka(repo, 'p1', 'obshchij.txt', 'a\nB1\nc\n')
    vlit_cherry_pickom(repo, 'p1', s1, potom=('obshchij.txt', 'a\nB1-potom\nc\n'))
    s2 = vetka(repo, 'p2', 'p2.txt', 'two\n')
    g(repo, 'checkout', '-q', '-b', 'p4', 'main~1')
    s4 = zapisat(repo, 'p4.txt', 'drugoj patch\n', 'p1')      # тема совпала с влитым p1, патч другой
    g(repo, 'checkout', '-q', 'main')
    s5 = vetka(repo, 'p5', 'p5.txt', 'five\n')
    f = tmp_path / 'ochered-zhdut-c1.tsv'
    tx = tsv(stroka(s1, z='Z1'), stroka(s2, z='Z2', minut_nazad=30), stroka(s4, z='Z4'), stroka(s5, z='Z5'))
    f.write_text(tx, encoding='utf-8')
    obshchie = ['--tsv', str(f), '--repo', str(repo), '--baza', 'main', '--seichas', f'{NOW // 60:02d}:{NOW % 60:02d}']
    assert A.main(['plan', *obshchie]) == 0 and f.read_text(encoding='utf-8') == tx      # plan ничего не пишет
    assert A.main(['zapisat', *obshchie, '--nomer', '360']) == 0
    st = {ln.split('\t')[2][:2]: ln.split('\t')[4] for ln in f.read_text(encoding='utf-8').split('\n')[1:5]}
    assert st == {'Z1': 'v-main', 'Z2': 'v-sborke 360', 'Z4': 'zhdet', 'Z5': 'v-sborke 360'}      # Z4 «по теме» — не пишем, но и в сборную не берём


def test_vmain_pishetsya_dazhe_kogda_sborku_zapuskat_rano(repo, tmp_path):
    s1 = vetka(repo, 'p1', 'p1.txt', 'one\n')
    g(repo, 'merge', '-q', '--ff-only', 'p1')
    s2 = vetka(repo, 'p2', 'p2.txt', 'two\n')
    f = tmp_path / 'q.tsv'
    f.write_text(tsv(stroka(s1, z='Z1', minut_nazad=3), stroka(s2, z='Z2', minut_nazad=3)), encoding='utf-8')
    assert A.main(['zapisat', '--tsv', str(f), '--repo', str(repo), '--baza', 'main', '--seichas', f'{NOW // 60:02d}:{NOW % 60:02d}', '--vetka', 'sb']) == 0
    assert [ln.split('\t')[4] for ln in f.read_text(encoding='utf-8').split('\n')[1:3]] == ['v-main', 'zhdet']      # рано: сборной нет, ветку не ставим, влитую всё равно помечаем
    assert A.git(str(repo), 'show-ref', '--verify', '--quiet', 'refs/heads/sb')[0] != 0


def test_dubl_odnogo_patcha_v_sborke_ne_pomechaetsya_v_main(repo, tmp_path):
    """Два SHA с одним патчем в очереди, в main его нет: вторая — «уже в сборной», но v-main ей НЕ ставим (в main она не лежит)."""
    s1 = vetka(repo, 'p1', 'p1.txt', 'one\n')
    g(repo, 'checkout', '-q', '-b', 'p1b', 'main')
    s1b = zapisat(repo, 'p1.txt', 'one\n', 'другое сообщение')
    g(repo, 'checkout', '-q', 'main')
    f = tmp_path / 'q.tsv'
    f.write_text(tsv(stroka(s1, z='Z1', minut_nazad=30), stroka(s1b, z='Z1b', minut_nazad=20)), encoding='utf-8')
    assert A.main(['zapisat', '--tsv', str(f), '--repo', str(repo), '--baza', 'main', '--seichas', f'{NOW // 60:02d}:{NOW % 60:02d}', '--nomer', '361']) == 0
    assert [ln.split('\t')[4] for ln in f.read_text(encoding='utf-8').split('\n')[1:3]] == ['v-sborke 361', 'zhdet']
