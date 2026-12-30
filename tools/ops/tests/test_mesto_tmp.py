"""Z180-ochered-s12 (a16): сторож места в /tmp pakardev (tools/direktor/mesto_tmp_storozh.py) + строка про ~/remlab-wt в шаблонах брифов.
Макет /tmp с 80 % и каталогами c6-glaz-* → одна строка директору со списком «чьё»; 60 % → тишина; повтор в 30 мин не дублируется; сбой df/ls не роняет обход;
проба ничего не пишет (команды только чтение); в шаблонах есть строка про ~/remlab-wt."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import mesto_tmp_storozh as MT  # noqa: E402
import obhod_rabochie as OB  # noqa: E402

KOREN = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
POM = 'возможно можно убрать; проверь fuser/lsof'
DF80 = '@@@DF 1782000 1425600 80%\n'
DF60 = '@@@DF 1782000 1069200 60%\n'
DIRS = ('@@@CWD /home/pakar\n@@@CWD /tmp/c6-glaz-0e1f/repo\n'
        '@@@DIR pakar 190 1034 /tmp/c6-glaz-a1b2\n'
        '@@@DIR pakar 300 980 /tmp/a5-glaz-z545\n'
        '@@@DIR pakar 20 410 /tmp/c6-glaz-0e1f\n'
        '@@@DIR pakar 700 3 /tmp/malenkij\n'
        '@@@DIR algor 90 120 /tmp/rt-selftest.abc\n')


def fake(df, dirs=DIRS, rc_df=0, rc_dirs=0, zhurnal=None):
    def f(m, kom, vhod):
        if zhurnal is not None:
            zhurnal.append((m, kom))
        if kom != 'bash -s':
            raise AssertionError('сторож места пишет не только чтением: ' + kom)
        if vhod == MT.SNIPPET_DF:
            return rc_df, df
        if vhod == MT.SNIPPET_DIRS:
            return rc_dirs, dirs
        raise AssertionError('неизвестная проба')
    return f


def test_80_procentov_odna_stroka_so_spiskom_chyo_i_pometkoj_mozhno_ubrat():
    rows = MT.stroki_direktoru(fake(DF80))
    assert len(rows) == 1 and rows[0][0] == MT.KLYUCH
    s = rows[0][1]
    assert 'занят 80 %' in s and 'c6-glaz-a1b2 1034 МБ' in s and 'a5-glaz-z545 980 МБ' in s
    assert 'pakar: c6-glaz-a1b2 1034 МБ (3 ч, возможно можно убрать; проверь fuser/lsof)' in s
    assert 'algor: rt-selftest.abc 120 МБ (90 мин, возможно можно убрать; проверь fuser/lsof)' in s
    assert 'c6-glaz-0e1f 410 МБ (20 мин, есть процесс)' in s      # внутри каталога есть процесс с рабочей папкой — убирать нельзя
    assert 'malenkij' not in s      # мельче 5 МБ — в список не идёт
    assert 'Возможно можно убрать ≈2134 МБ (перед удалением — fuser/lsof)' in s and '≈2134 МБ' in s and 'сам не удаляет' in s and '~/remlab-wt/<окно>-<Z>' in s      # 1034 + 980 + 120


def test_svezhij_katalog_bez_processov_ne_pomechen_mozhno_ubrat():
    r = MT.razobrat(DF80 + '@@@DIR pakar 10 500 /tmp/c6-glaz-novyj\n')
    s = MT.stroka(r)
    assert 'свежий, не трогать' in s and POM not in s and '≈0 МБ' in s


def test_granica_vozrasta_60_min_i_podklyuchenie_v_boevoj_krug():
    s = MT.stroka(MT.razobrat(DF80 + '@@@DIR pakar 59 500 /tmp/a-59\n@@@DIR pakar 60 600 /tmp/b-60\n'))
    assert 'b-60 600 МБ (60 мин, возможно можно убрать; проверь fuser/lsof)' in s and 'a-59 500 МБ (59 мин, свежий, не трогать)' in s
    import inspect
    kod = inspect.getsource(OB.main)
    assert 'pisat_direktoru(mesto_tmp_stroki(zapusk_vyvod, sost, teper), zapusk, sost, teper, raz_min=30)' in kod and MT.RAZ_MIN == 30      # проба идёт в боевом круге, не чаще раза в 30 мин
    assert 'mesto_tmp_stroki' not in inspect.getsource(OB.pisat_direktoru)


def test_60_procentov_tishina_i_vtoroj_zapros_ne_idyot():
    zh = []
    assert MT.stroki_direktoru(fake(DF60, zhurnal=zh)) == []
    assert len(zh) == 1      # список каталогов (du) не гоняем, пока места хватает


def test_rovno_porog_tishina():
    assert MT.stroki_direktoru(fake('@@@DF 1000000 750000 75%\n')) == []
    assert MT.stroki_direktoru(fake('@@@DF 1000000 760000 76%\n')) != []


def test_sboj_df_i_ls_ne_roniaet_obhod():
    assert MT.stroki_direktoru(fake('', rc_df=1)) == []
    assert MT.stroki_direktoru(fake('мусор без df')) == []

    def vzryv(m, kom, vhod):
        raise OSError('ssh упал')
    assert MT.stroki_direktoru(vzryv) == []
    rows = MT.stroki_direktoru(fake(DF80, dirs='', rc_dirs=1))      # df есть, список каталогов не получили — всё равно строка (процент важен), без списка
    assert len(rows) == 1 and 'крупных каталогов в /tmp не видно' in rows[0][1]
    assert MT.stroki_direktoru(fake(DF80, dirs='@@@DIR кривая строка\n@@@DIR pakar x y /tmp/z\n'))[0][1].count('pakar:') == 0


def test_povtor_v_30_min_ne_dubliruetsya_a_potom_idyot():
    stroka = MT.stroki_direktoru(fake(DF80))
    zapisi = []

    def zapusk(m, kom, vhod):
        zapisi.append(kom)
        return 0
    sost = {}
    t = 1_000_000.0
    assert OB.pisat_direktoru(stroka, zapusk, sost, t, raz_min=MT.RAZ_MIN)[0][1] == 'записано в ХОД'
    assert OB.pisat_direktoru(stroka, zapusk, sost, t + 29 * 60, raz_min=MT.RAZ_MIN)[0][1] == 'недавно писали'
    assert OB.pisat_direktoru(stroka, zapusk, sost, t + 31 * 60, raz_min=MT.RAZ_MIN)[0][1] == 'записано в ХОД'
    assert len(zapisi) == 2


def test_obhod_stroki_mesto_tmp_nichego_ne_pishet_i_ne_padaet():
    zh = []
    rows = OB.mesto_tmp_stroki(fake(DF80, zhurnal=zh))      # сухая проба: только чтение (fake бросает на любую команду, кроме bash -s с двумя пробами)
    assert len(rows) == 1 and {k for _m, k in zh} == {'bash -s'}
    assert OB.mesto_tmp_stroki(lambda *a: (_ for _ in ()).throw(RuntimeError('x'))) == []


def test_v_shablonah_brifov_est_stroka_pro_remlab_wt_ne_tmp():
    for rel in ('tools/direktor/napravleniya/menedzher-shablon.txt', '.memory_bank/guides/orchestration.md'):
        with open(os.path.join(KOREN, rel), encoding='utf-8') as f:
            t = f.read()
        assert '~/remlab-wt/<окно>-<Z>' in t and 'НЕ в /tmp' in t, rel
    for n in range(1, 8):      # готовые промпты менеджеров = шаблон (napr_prompty --proverit тоже в CI), строка дошла до каждого
        with open(os.path.join(KOREN, f'tools/direktor/napravleniya/menedzher-{n}.txt'), encoding='utf-8') as f:
            assert '~/remlab-wt/<окно>-<Z>' in f.read()


def test_pometka_ubrat_osmotritelnaya_bez_utverzhdeniya_chto_processov_net():      # r14 Д3: cwd процессов ненадёжен (pytest с TMPDIR, чужие процессы)
    s = MT.stroki_direktoru(fake(DF80))[0][1]
    assert 'процессов нет' not in s and 'fuser/lsof' in s and 'Можно убрать сразу' not in s


def test_skaner_beret_samye_krupnye_a_ne_pervye_300(tmp_path):      # r14 Д1: настоящий запуск пробы на макете — 400 мелких каталогов и один крупный, созданный ПОСЛЕДНИМ
    import subprocess
    korni = tmp_path / 'tmp'
    korni.mkdir()
    for i in range(400):
        (korni / f'mel-{i:03d}').mkdir()
        (korni / f'mel-{i:03d}' / 'f').write_bytes(b'x' * 2048)
    (korni / 'zz-krupnyj-kadry').mkdir()
    (korni / 'zz-krupnyj-kadry' / 'big').write_bytes(b'x' * (7 * 1024 * 1024))
    (korni / 'zz-krupnyj-fajl').write_bytes(b'x' * (6 * 1024 * 1024))
    kod = MT.SNIPPET_DIRS.replace('/tmp', str(korni))
    p = subprocess.run(['bash', '-s'], input=kod, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0
    assert not any(ln.endswith(' ' + str(korni)) for ln in p.stdout.splitlines()), 'сам /tmp в списке каталогов — съедает место в топ-40'
    r = MT.razobrat(DF80 + p.stdout.replace(str(korni), "/tmp"))      # пути макета → /tmp/…, как на pakardev
    imena = [os.path.basename(d['put']) for d in r['dirs']]
    assert imena[0] == 'zz-krupnyj-kadry' and r['dirs'][0]['mb'] >= 7, imena[:3]      # самый крупный — первым, хотя лежит после 400 мелких
    assert 'zz-krupnyj-fajl' in imena and len(imena) <= 40
    assert 'tmp' not in imena and all(d['kto'] and d['min'] >= 0 for d in r['dirs'])
    s = MT.stroka(r)
    assert 'zz-krupnyj-kadry' in s and 'zz-krupnyj-fajl' in s
    assert 'head -300' not in MT.SNIPPET_DIRS and 'sort -rn' in MT.SNIPPET_DIRS


def test_nedavno_pisali_pakardev_voobshche_ne_oprashivaem():      # r14 Д2: du не каждые 5 мин
    zh = []
    t = 1_000_000.0
    assert MT.stroki_direktoru(fake(DF80, zhurnal=zh), sost={MT.KLYUCH: t - 10 * 60}, teper=t) == [] and zh == []
    zh2 = []
    rows = MT.stroki_direktoru(fake(DF80, zhurnal=zh2), sost={MT.KLYUCH: t - 31 * 60}, teper=t)
    assert len(rows) == 1 and len(zh2) == 2      # прошло больше 30 мин — df и список
    zh3 = []
    assert len(MT.stroki_direktoru(fake(DF80, zhurnal=zh3), sost={}, teper=t)) == 1 and len(zh3) == 2
    zh4 = []
    assert OB.mesto_tmp_stroki(fake(DF80, zhurnal=zh4), {MT.KLYUCH: t - 5 * 60}, t) == [] and zh4 == []      # и через обход
