"""Z110 п. 3 (аудит 17, раздел 2): чтение 7 и 8 колонок реестра — одно правило (`reestr.py`) для import_tekushchee, dozapis, progress и сверок.
Ошибочная строка — явная отметка, остальные строки читаются, прежняя версия задачи не пропадает, факт по ней не «проглатывается», TG-ссылки проверяются при записи.
Случай-образец: строка из 5 полей роняла весь шаг дозаписи сводки («❗ AD2: шаг dozapis упал», №5771/№5776)."""
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_ad2_import import srez  # noqa: E402  (remlab_tmp.use, AD2_BEZ_SETI, путь к ad2)
from test_ad2_progress import REESTR as REESTR_P, mir  # noqa: E402,F401  (фикстура: свой git, ход рабочего, база из реестра прогресса)
import dozapis as dz  # noqa: E402
import import_tekushchee as imp  # noqa: E402
import nablyudeniya as nab  # noqa: E402
import progress as pg  # noqa: E402
import reestr as rst  # noqa: E402
import sqlite_vybor  # noqa: E402
import store as s  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

Z1 = 'Z1\tНочь\tпокраска\t5\tp6\t1\t~/remlab-logs/T-20261218-a/brif.md'
Z2 = 'Z2\tНочь\tсборка\t40\tp1\t2\t~/remlab-logs/T-20261218-b/brif.md'
Z3 = 'Z3\tНочь\tготовая\t100\tp2\t3\t~/remlab-logs/T-20261218-c/brif.md'
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def srez_s(tmp, *stroki):
    d = srez(tmp)
    (d / 'zadachi.tsv').write_text('\n'.join(stroki) + '\n', encoding='utf-8')
    return d


def kak_kopiya(db, nov, tmp):
    b = tmp / 'b'
    shutil.copytree(nov, b)
    return b


# ---------- правило разбора ----------
def test_7_i_8_poley_oba_chitayutsya_vos_moe_hranitsya():
    a = rst.stroka(Z1)
    b = rst.stroka(Z1 + '\tпримечание директора')
    assert a['dop'] is None and a['polej'] == 7 and b['dop'] == 'примечание директора' and b['polej'] == 8
    assert (a['z'], a['pct'], a['tg_nomera']) == (b['z'], b['pct'], b['tg_nomera']) == ('Z1', '5', {1})


@pytest.mark.parametrize('line, chast', [
    ('Z1\tраздел\tсуть\t5\tкто\t1', 'полей 6'),                          # 6 полей
    ('Z1\tраздел\tсуть\t5\tкто', 'полей 5'),                             # образец сбоя 20.12: 5 полей
    ('Z1\ta\tb\t5\tc\t1\tg\th\t2\tj', 'полей 10'),                    # 9 полей теперь допустимо (9-е — направление, TG 5841): ошибка с 10
    ('1\ta\tb\t5\tc\t1\tg', 'не вида Zn'),
    ('Z1\ta\tb\tсто\tc\t1\tg', 'процент'),
    ('Z1\ta\tb\t101\tc\t1\tg', 'процент'),
    ('Z1\ta\tb\t-5\tc\t1\tg', 'процент'),
    ('Z1\ta\tb\t٥\tc\t1\tg', 'процент'),                                 # арабская цифра — не цифра реестра
    ('Z1\ta\tb\t5\tc\t12a\tg', 'TG'),
    ('Z1\ta\tb\t5\tc\t1,,2\tg', 'TG'),
    ('Z1\ta\tb\t5\tc\t9-3\tg', 'диапазон'),
    ('Z1\ta\tb\t5\tc\t1-5000\tg', 'диапазон'),
])
def test_oshibochnye_stroki_s_prichinoj(line, chast):
    with pytest.raises(rst.OshibkaStroki, match=chast):
        rst.stroka(line)


Z147 = ('Z147\tCI\tЧинка плавающих тестов CI: test_loop5 (часы) и tests_qa_night\t60\tr9: f8aff8f8f в main, 2c03f15f1 на приёмке\t\t'
        'remlab-logs/T-20261225-proverka/m-r9.txt\t\t1')                    # живая строка 27.12: TG пустое (задача директора, слова владельца нет)


@pytest.mark.parametrize('tg', ['', '-', '—', ' '])
def test_z166_pustoe_tg_zadacha_bez_slova_vladelca_ne_teryaetsya(tg):
    """Z166 п. 5 (Astra ошибка №5): Z147 выпадала из базы строкой «TG-ссылка не разобрана» — задачу в учёте было не видно."""
    x = rst.stroka(Z147.replace('приёмке\t\t', f'приёмке\t{tg}\t'))
    assert x['z'] == 'Z147' and x['pct'] == '60' and x['tg_nomera'] == set()
    vse = rst.razobrat(Z1 + '\n' + Z147 + '\n')
    assert [v['z'] for v in vse if v['vid'] == 'zadacha'] == ['Z1', 'Z147'] and not [v for v in vse if v['vid'] == 'oshibka']


def test_diapazony_i_povtor_zadachi():
    assert rst.tg_ssylki('5971–5976,6268, 7-8') == {5971, 5972, 5973, 5974, 5975, 5976, 6268, 7, 8}
    r = rst.razobrat('# шапка\n' + Z1 + '\n' + Z1.replace('\t5\t', '\t6\t') + '\n\nZ2\tx\n')
    assert [x['vid'] for x in r] == ['comment', 'zadacha', 'oshibka', 'comment', 'oshibka']
    assert r[2]['z'] == 'Z1' and 'выше' in r[2]['prichina'] and r[4]['z'] == 'Z2' and 'полей 2' in r[4]['prichina']


# ---------- дозапись: ошибочная строка не роняет шаг ----------
def baza_i_pervyj(tmp_path, *stroki):
    db = tmp_path / 'ad2.sqlite'
    imp.import_folder(db, srez_s(tmp_path / 'a', *stroki))
    return db


def test_dozapis_stroka_iz_5_poley_ne_ronyaet_shag(tmp_path):
    db = baza_i_pervyj(tmp_path, Z1, Z2, Z3)
    ploho = 'Z1\tНочь\tпокраска\t50\tp6'                                   # как 20.12: шаг упал целиком и «остальные шаги прошли»
    b = srez_s(tmp_path / 'b', ploho, Z2.replace('\t40\t', '\t45\t') + '\tпометка', 'Z7\tНочь\tновая\t0\tp9\t7\t-')    # Z2 — 8 полей, Z7 — новая
    st, res = dz.dozapis(db, b)
    assert res == 'imported' and st['reestr_oshibok'] == 1 and st['reestr_perenos_proshlogo'] == 1 and st['zadach_novyh'] == 1 and st['pct_izmenen'] == 1
    assert st.get('ischezli', 0) == 1                                      # Z3 из реестра убрали (не ошибка): список, не удаление
    with s.tx(db, True) as c:
        b3 = nab.posl_batch(c, 'D03')
        assert c.execute("SELECT count(*) FROM legacy WHERE batch=? AND source='D03' AND ref='error'", (b3,)).fetchone() == (1,)
        zz = {z: f for z, f, _ in nab.zadachi(c)[1]}
        assert zz['Z1'][3] == '5' and zz['Z2'][3] == '45' and zz['Z2'][7] == 'пометка' and 'Z7' in zz       # Z1 — прежние данные; 8-е поле цело
        (e,) = [json.loads(x) for (x,) in c.execute("SELECT details FROM history WHERE kind='ad2.reestr_oshibka'")]
        assert e['z'] == 'Z1' and 'полей 5' in e['prichina'] and e['stroka'] == 1 and len(e['sha']) == 64 and 'покраска' not in json.dumps(e, ensure_ascii=False)
        (o,) = nab.oshibki_reestra(c)
        assert (o['i'], o['z'], o['perenos']) == (1, 'Z1', True)
        proch = {}
        sv.kratkaya_iz_bazy(c, NOW, proch=proch)
        assert any(x.startswith('реестр: строка 1 (Z1) не прочитана — полей 5') and 'прежними данными' in x for x in proch['direktoru'])
    assert dz.proverit(db, b) == []                                        # сверка «база = срез» видит отметку и прежнюю версию
    assert dz.dozapis(db, b)[1] == 'already_imported'


def test_ispravlennaya_stroka_snimaet_otmetku_i_obnovlyaet_zadachu(tmp_path):
    db = baza_i_pervyj(tmp_path, Z1, Z2)
    dz.dozapis(db, srez_s(tmp_path / 'b', 'Z1\tНочь\tпокраска\t50\tp6', Z2))
    dz.dozapis(db, srez_s(tmp_path / 'c', Z1.replace('\t5\t', '\t60\t'), Z2))
    with s.tx(db, True) as c:
        assert nab.oshibki_reestra(c) == []
        assert {z: f[3] for z, f, _ in nab.zadachi(c)[1]} == {'Z1': '60', 'Z2': '40'}
        proch = {}
        sv.kratkaya_iz_bazy(c, NOW, proch=proch)
        assert not any('реестр: строка' in x for x in proch['direktoru'])
    assert dz.proverit(db, tmp_path / 'c') == []


def test_novaya_oshibochnaya_zadacha_otmechena_a_ne_sozdana(tmp_path):
    db = baza_i_pervyj(tmp_path, Z1)
    dz.dozapis(db, srez_s(tmp_path / 'b', Z1, 'Z9\tНочь\tновая\t0\tp9\tabc\t-'))             # TG не разбирается — Z9 в базу не попадает
    with s.tx(db, True) as c:
        assert c.execute("SELECT 1 FROM tasks WHERE id='Z9'").fetchone() is None
        (o,) = nab.oshibki_reestra(c)
        assert o['z'] == 'Z9' and o['perenos'] is False and 'TG' in o['prichina']
        proch = {}
        sv.kratkaya_iz_bazy(c, NOW, proch=proch)
        assert any('Z9' in x and 'задачи в базе нет' in x for x in proch['direktoru'])


def test_reestr_bez_ispravnyh_strok_otkaz_baza_ta_zhe(tmp_path):
    db = baza_i_pervyj(tmp_path, Z1, Z2)
    with s.tx(db, True) as c:
        do = sqlite_vybor.dump_sha(c)
    with pytest.raises(s.Conflict, match='исправн'):
        dz.dozapis(db, srez_s(tmp_path / 'b', 'Z1\tсто', 'мусор'))
    with s.tx(db, True) as c:
        assert sqlite_vybor.dump_sha(c) == do


def test_pervyj_import_s_oshibkoj_otmechaet_i_chitaet_ostalnye(tmp_path):
    db = tmp_path / 'ad2.sqlite'
    st, res = imp.import_folder(db, srez_s(tmp_path / 'a', Z1, 'Z2\tx\ty\t5\tkto\tnoTG\t-', Z3 + '\tпометка'))
    assert res == 'imported' and st['reestr_oshibok'] == 1
    with s.tx(db, True) as c:
        assert {x for (x,) in c.execute("SELECT id FROM tasks")} == {'Z1', 'Z3'}
        assert c.execute("SELECT count(*) FROM legacy WHERE source='D03' AND ref='error'").fetchone() == (1,)
        assert [x['z'] for x in nab.oshibki_reestra(c)] == ['Z2']
    with pytest.raises(s.Conflict, match='исправн'):
        imp.import_folder(tmp_path / 'n.sqlite', srez_s(tmp_path / 'b', 'Z1\tсто'))


# ---------- прогресс: указатель не уходит за пропуск ----------
def test_progress_fakt_po_zadache_s_oshibkoj_ne_prinimaetsya_poka_ne_ispravyat(mir):
    tmp = mir['tmp']
    ploho = 'Z1\tНочь\tпокраска\t5\tp6'                                     # у Z1 в ходе есть SHA в main → 90 %
    reestr = REESTR_P.splitlines()
    dz.dozapis(mir['db'], srez_s(tmp / 'b', ploho, *reestr[1:]))
    r = pg.obhod(mir['db'], repo=mir['repo'], koren=mir['dom'], prod='', slot='s1')
    assert 'Z1' not in [x[0] for x in r['resheniya']] and 'Z2' in [x[0] for x in r['resheniya']]
    dz.dozapis(mir['db'], srez_s(tmp / 'c', reestr[0] + '\tисправлено', *reestr[1:]))      # исправили строку (срез не должен совпасть побайтно с принятым раньше)
    r2 = pg.obhod(mir['db'], repo=mir['repo'], koren=mir['dom'], prod='', slot='s2')
    assert [x[0] for x in r2['resheniya']] == ['Z1']                         # факт не потерян и не принят молча


# ---------- запись % на algor: 8 полей, TG при записи ----------
def zapis(tmp_path, tekst, pct, bylo):
    home = tmp_path / 'algor'
    (home / '.local/share/remlab').mkdir(parents=True)
    f = home / '.local/share/remlab/zadachi.tsv'
    f.write_text(tekst, encoding='utf-8')
    import hashlib
    d = dict(sha=hashlib.sha256(tekst.encode()).hexdigest(), pct=pct, bylo=bylo)
    w = subprocess.run([sys.executable, '-c', pg.ZAPIS_NA_ALGOR], input=json.dumps(d).encode(), capture_output=True, env=dict(os.environ, HOME=str(home)))
    return w.stdout.decode().strip(), f.read_text(encoding='utf-8')


def test_zapis_pct_8_poley_i_proverka_tg(tmp_path):
    tekst = Z1 + '\tпримечание\n' + Z2 + '\n'
    out, nov = zapis(tmp_path, tekst, {'Z1': 50, 'Z2': 80}, {'Z1': 5, 'Z2': 40})
    assert out == 'ЗАПИСАНО' and nov == tekst.replace('\t5\tp6', '\t50\tp6').replace('\t40\tp1', '\t80\tp1')
    assert nov.splitlines()[0].endswith('\tпримечание')                      # 8-е поле цело


def test_zapis_pct_oshibochnye_stroki_ne_trogaet_i_govorit_ob_etom(tmp_path):
    tekst = Z1 + '\n' + 'Z2\tНочь\tсборка\t40\tp1\tabc\tg\n' + 'Z3\tНочь\tготовая\t7\tp2\t3\n'                 # Z2: TG не разбирается; Z3: 6 полей
    out, nov = zapis(tmp_path, tekst, {'Z1': 50, 'Z2': 80, 'Z3': 9}, {'Z1': 5, 'Z2': 40, 'Z3': 7})
    assert out.startswith('ЗАПИСАНО · не записаны') and 'Z2' in out and 'Z3' in out and 'Z1' not in out.split('записаны', 1)[1]
    assert nov == tekst.replace('\t5\tp6', '\t50\tp6')                        # изменена только исправная строка
