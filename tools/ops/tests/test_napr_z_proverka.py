"""Z180-n19: napr-z-proverka — у каждой Z есть направление ДО выдачи. Источник: 9-е поле реестра zadachi.tsv, запасной — таблица деления;
без направления — строка «Z… без направления» (код 1), --brif «[рабочий …] Zn» печатает направление или код 2. Реестр и таблица — во временной папке."""
import os
import subprocess
import sys

import pytest

KOD = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'direktor', 'napravleniya')
SKRIPT = os.path.join(KOD, 'napr-z-proverka')


def stroka(z, gotovo='50', napr='', opis='задача'):
    """Строка реестра: 9 полей, 9-е — направление."""
    return '\t'.join([z, 'Раздел', opis, gotovo, 'заметка', '1,2', '~/remlab-logs/x/', '', napr])


TABLICA = ('# Деление. Поля: N · название · задачи · пути\n'
           '1\tИИ директор\tZ76, Z104\ttools/direktor/\n'
           '3\tЛК и API\tZ130, Z143–Z145, Z150-Z151, Z177\tapp/lk/\n')


@pytest.fixture()
def mir(tmp_path):
    (tmp_path / 'delenie.tsv').write_text(TABLICA, encoding='utf-8')
    return tmp_path


def reestr(mir, *strok):
    (mir / 'zadachi.tsv').write_text('# Реестр\n' + '\n'.join(strok) + '\n', encoding='utf-8')


def zapusti(mir, *args, reestr_est=True, **env):
    e = dict(os.environ, HOME=str(mir), **dict({'NAPR_DELENIE': str(mir / 'delenie.tsv')}, **env))
    if reestr_est:
        e['NAPR_ZADACHI'] = str(mir / 'zadachi.tsv')
    else:
        e['NAPR_ZADACHI'] = str(mir / 'net-takogo.tsv')
    return subprocess.run([sys.executable, '-I', SKRIPT, *args], capture_output=True, text=True, env=e)


def test_skript_ispolnyaemyj():
    assert os.access(SKRIPT, os.X_OK)


def test_z_s_polem_direktsii_ne_v_spiske(mir):
    reestr(mir, stroka('Z300', napr='4'))
    r = zapusti(mir)
    assert r.returncode == 0 and 'Z300' not in r.stdout and 'у всех Z есть направление' in r.stdout


def test_z_iz_tablicy_pole_pustoe(mir):
    reestr(mir, stroka('Z177'), stroka('Z104'), stroka('Z144'), stroka('Z151'))               # одиночные, диапазон «–», диапазон «-»
    r = zapusti(mir)
    assert r.returncode == 0, r.stdout


def test_z_bez_napravleniya_stroka_i_kod_1(mir):
    reestr(mir, stroka('Z300', napr='4'), stroka('Z301', opis='новая задача без темы'), stroka('Z177'))
    r = zapusti(mir)
    assert r.returncode == 1
    assert 'Z301 без направления: новая задача без темы' in r.stdout and 'Z300' not in r.stdout and 'Z177' not in r.stdout


def test_neskolko_bez_napravleniya_vse_v_spiske(mir):
    reestr(mir, stroka('Z301'), stroka('Z302'), stroka('Z303', napr='2'))
    r = zapusti(mir)
    assert r.returncode == 1 and r.stdout.count('без направления') == 2 and 'Z303' not in r.stdout


def test_dubl_z_v_reestre_odna_stroka(mir):
    reestr(mir, stroka('Z301'), stroka('Z301'))
    assert zapusti(mir).stdout.count('Z301 без направления') == 1


def test_pustoj_reestr_kod_0(mir):
    reestr(mir)
    r = zapusti(mir)
    assert r.returncode == 0 and 'без направления' not in r.stdout


def test_reestra_net_kod_3(mir):
    r = zapusti(mir, reestr_est=False)
    assert r.returncode == 3 and 'не читается' in r.stderr


def test_zakrytye_100_ne_trebuyut_vse_pokazyvaet(mir):
    reestr(mir, stroka('Z310', gotovo='100'), stroka('Z311', gotovo='100%'), stroka('Z312', gotovo='99'))
    r = zapusti(mir)
    assert r.returncode == 1 and 'Z312' in r.stdout and 'Z310' not in r.stdout and 'Z311' not in r.stdout
    r = zapusti(mir, '--vse')
    assert r.returncode == 1 and r.stdout.count('без направления') == 3


@pytest.mark.parametrize('pole', ['—', '3а', 'три', ' ', 'N3'])
def test_ne_cifra_v_9_pole_schitaetsya_pustym(mir, pole):
    reestr(mir, stroka('Z320', napr=pole))
    assert 'Z320 без направления' in zapusti(mir).stdout


def test_korotkie_i_musornye_stroki_ne_valyat(mir):
    (mir / 'zadachi.tsv').write_text('# x\nZ330\nZ331\tРаздел\tописание\n\nне-задача\tx\n' + stroka('Z332', napr='1') + '\n', encoding='utf-8')
    r = zapusti(mir)
    assert r.returncode == 1 and 'Z330 без направления' in r.stdout and 'Z331 без направления' in r.stdout and 'Z332' not in r.stdout and 'Traceback' not in r.stderr


def test_ogromnyj_diapazon_v_tablice_ne_zavisaet(mir):
    (mir / 'delenie.tsv').write_text('1\tx\tZ1–Z99999999, Z76\ty\n', encoding='utf-8')
    reestr(mir, stroka('Z76'), stroka('Z5'))
    r = zapusti(mir)
    assert r.returncode == 1 and 'Z5 без направления' in r.stdout and 'Z76' not in r.stdout


def test_net_tablicy_pole_reestra_rabotaet(mir):
    reestr(mir, stroka('Z300', napr='4'), stroka('Z177'))
    r = zapusti(mir, NAPR_DELENIE=str(mir / 'net.tsv'))
    assert r.returncode == 1 and 'Z177 без направления' in r.stdout and 'Z300' not in r.stdout


def test_klyuchi_komandnoj_stroki_glavnee_okruzheniya(mir):
    reestr(mir, stroka('Z300', napr='4'))
    (mir / 'drugoj.tsv').write_text('# x\n' + stroka('Z400') + '\n', encoding='utf-8')
    r = zapusti(mir, '--reestr', str(mir / 'drugoj.tsv'))
    assert r.returncode == 1 and 'Z400 без направления' in r.stdout and 'Z300' not in r.stdout


def test_neverny_vyzov_kod_64(mir):
    assert zapusti(mir, '--chto-to').returncode == 64
    assert zapusti(mir, '--brif').returncode == 64


# ───────────── --brif ─────────────
def test_brif_napravlenie_iz_polya(mir):
    reestr(mir, stroka('Z300', napr='4'))
    r = zapusti(mir, '--brif', '[рабочий r14 router] Z300-n19 · код')
    assert r.returncode == 0 and r.stdout.strip() == '4'


def test_brif_napravlenie_iz_tablicy(mir):
    reestr(mir, stroka('Z177'))
    r = zapusti(mir, '--brif', '[рабочий d1 algor] Z177-n60 · фаза')
    assert r.returncode == 0 and r.stdout.strip() == '3'


def test_brif_pole_glavnee_tablicy(mir):
    reestr(mir, stroka('Z177', napr='5'))
    assert zapusti(mir, '--brif', '[рабочий d1 algor] Z177 · фаза').stdout.strip() == '5'


def test_brif_bez_napravleniya_kod_2(mir):
    reestr(mir, stroka('Z301'))
    r = zapusti(mir, '--brif', '[рабочий r14 router] Z301-n1 · код')
    assert r.returncode == 2 and r.stdout == '' and 'нет направления — не выдавать' in r.stderr and 'Z301' in r.stderr


def test_brif_z_net_v_reestre_i_tablice_kod_2(mir):
    reestr(mir, stroka('Z300', napr='4'))
    assert zapusti(mir, '--brif', '[рабочий r14 router] Z999 · код').returncode == 2


def test_brif_bez_nomera_z_kod_2(mir):
    reestr(mir, stroka('Z300', napr='4'))
    r = zapusti(mir, '--brif', '[рабочий r14 router] сделай что-нибудь')
    assert r.returncode == 2 and 'нет номера Z' in r.stderr
    assert zapusti(mir, '--brif', '').returncode == 2


def test_brif_berem_z_tolko_iz_pervoj_stroki(mir):
    reestr(mir, stroka('Z300', napr='4'), stroka('Z301'))
    r = zapusti(mir, '--brif', '[рабочий r14 router] Z301 · код\nсм. также Z300 в плане')
    assert r.returncode == 2
    r = zapusti(mir, '--brif', '[рабочий r14 router] без номера\nсм. Z300 в плане')                 # Z только во второй строке — не берём
    assert r.returncode == 2 and 'нет номера Z' in r.stderr


def test_brif_pri_netu_reestra_beret_tablicu(mir):
    r = zapusti(mir, '--brif', '[рабочий d1 algor] Z76 · код', reestr_est=False)
    assert r.returncode == 0 and r.stdout.strip() == '1'
    assert zapusti(mir, '--brif', '[рабочий d1 algor] Z300 · код', reestr_est=False).returncode == 2
