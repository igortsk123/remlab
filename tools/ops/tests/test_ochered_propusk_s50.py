"""Z180-ochered-s50 (c7; владелец 31.12 11:41: пропуск algor постоянный, а окна a9, a10, a12, a13, a15 после снятия лимита взяли 5 задач вручную): ochered vzyat и vzyat_z (ssh, пул, любые вызовы)
отказывают окну, чья МАШИНА в pinok-propusk.txt (первое слово строки; машина окна — из okna.yaml), кроме ведущих. Условие — одно, общее с Z180-ochered-s49 (obhod_rabochie.okno_v_propuske).
Настоящая очередь (SQLite во временной папке); списки машин и окон — во временных файлах, живые ~/.local/state/remlab не читаются."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402

OKNA = '''okna:
  - mashina: algor
    okno: a2
    rol: vedushchij
    napr: 2
  - mashina: algor
    okno: a9
    rol: rabochij
    napr: 4
  - mashina: algor
    okno: a15
    rol: rabochij
    napr: 1
  - mashina: common
    okno: c7
    rol: rabochij
    napr: 1
  - mashina: router
    okno: r14
    rol: rabochij
    napr: 1
  - mashina: algor
    okno: x1
    rol: rabochij
    napr: 1
  - mashina: common
    okno: x1
    rol: rabochij
    napr: 1
'''
PROPUSK = 'algor — постоянно (владелец TG 1430–1434, директор 10:56: работников на algor не держать; ведущие a2, a5 остаются; снимает только директор по слову владельца)\n'


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('OKNA_YAML_FILE', str(tmp_path / 'okna.yaml'))
    monkeypatch.setattr(Q, 'vedushchie_okna', lambda: set())      # ведущих по sessii.tsv нет — роль только из okna.yaml
    p = tmp_path / 'dom' / '.local' / 'state' / 'remlab'
    p.mkdir(parents=True)
    (p / 'pinok-propusk.txt').write_text(PROPUSK, encoding='utf-8')
    (tmp_path / 'okna.yaml').write_text(OKNA, encoding='utf-8')
    return tmp_path


def propusk_file(mir):
    return mir / 'dom' / '.local' / 'state' / 'remlab' / 'pinok-propusk.txt'


def gotovye(c, *nomera, napr=1):
    for z in nomera:
        Q.dobavit(c, z, napr, kto='c2', prioritet=5, tekst=f'задача {z}')


def sost(c, z):
    return c.execute('SELECT sost, ispolnitel FROM zadachi WHERE z=?', (z,)).fetchone()


# ---- отказ ---------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_vzyat_okno_mashiny_v_propuske_otkaz_zadacha_ne_tronuta():
    c = Q.otkryt()
    gotovye(c, 'Z700')
    with pytest.raises(Q.PropuskError, match='окно машины algor в пропуске — задач не берёт'):
        Q.vzyat(c, 'a15', napr=1)
    assert sost(c, 'Z700')['sost'] == 'gotova'


def test_vzyat_z_okno_mashiny_v_propuske_otkaz():
    c = Q.otkryt()
    gotovye(c, 'Z700', napr=4)
    with pytest.raises(Q.PropuskError, match='a9: окно машины algor в пропуске'):
        Q.vzyat_z(c, 'a9', 'Z700')
    assert sost(c, 'Z700')['sost'] == 'gotova'
    with pytest.raises(Q.OcheredError):      # PropuskError — отказ очереди: пул ловит OcheredError и пишет причину в otkazy
        Q.vzyat_z(c, 'work:remlab-a9', 'Z700')      # любое написание имени окна


def test_okno_drugoj_mashiny_beryot_kak_ranshe():
    c = Q.otkryt()
    gotovye(c, 'Z700', 'Z701')
    assert Q.vzyat(c, 'c7', napr=1)['z'] == 'Z700'      # common
    assert Q.vzyat_z(c, 'r14', 'Z701')['z'] == 'Z701'      # router


def test_vedushchij_na_mashine_v_propuske_beryot_po_imeni():
    c = Q.otkryt()
    gotovye(c, 'Z700')
    assert Q.vzyat_z(c, 'a2', 'Z700')['z'] == 'Z700'      # a2 — rol: vedushchij в okna.yaml, живёт при пропуске
    assert Q.mashina_okna_v_propuske('a2') is None


def test_vedushchij_iz_spiska_sessij_tozhe_ne_blokiruetsya(monkeypatch):
    monkeypatch.setattr(Q, 'vedushchie_okna', lambda: {'a15'})
    assert Q.mashina_okna_v_propuske('a15') is None


# ---- не знаем — как раньше ---------------------------------------------------------------------------------------------------------------------------------------------

def test_propusk_snyat_okno_beryot(mir):
    c = Q.otkryt()
    gotovye(c, 'Z700')
    propusk_file(mir).write_text('# пусто: пропуск снят\n', encoding='utf-8')
    assert Q.vzyat(c, 'a15', napr=1)['z'] == 'Z700'


def test_net_faila_propuska_ili_net_karty_ili_okna_v_karte_kak_ranshe(mir):
    assert Q.mashina_okna_v_propuske('a15') == 'algor'
    propusk_file(mir).unlink()
    assert Q.mashina_okna_v_propuske('a15') is None      # нет файла — никого
    propusk_file(mir).write_text(PROPUSK, encoding='utf-8')
    assert Q.mashina_okna_v_propuske('a77') is None      # окна нет в карте — машина неизвестна
    (mir / 'okna.yaml').unlink()
    assert Q.mashina_okna_v_propuske('a15') is None      # карты нет — машина неизвестна


def test_pervoe_slovo_stroki_tolko_mashina(mir):
    propusk_file(mir).write_text('ночью algor до 03:00\n', encoding='utf-8')      # первое слово — не машина: строка не в счёт
    assert Q.mashina_okna_v_propuske('a15') is None
    propusk_file(mir).write_text('algor до 11:40\n', encoding='utf-8')      # так писал r13 (временная мера)
    assert Q.mashina_okna_v_propuske('a15') == 'algor'


def test_odno_imya_na_dvuh_mashinah_blokirovka_tolko_esli_obe_v_propuske(mir):
    assert Q.mashina_okna_v_propuske('x1') is None      # x1 есть на algor и на common, в пропуске одна — какое окно, неизвестно
    propusk_file(mir).write_text('algor\ncommon\n', encoding='utf-8')
    assert Q.mashina_okna_v_propuske('x1') == 'algor'


def test_obshchee_uslovie_s_s49():
    import obhod_rabochie as O
    assert O.__file__ == os.path.join(os.path.dirname(Q.__file__), 'obhod_rabochie.py') or os.path.samefile(O.__file__, os.path.join(os.path.dirname(Q.__file__), 'obhod_rabochie.py'))
    assert O.okno_v_propuske('algor', 'work:remlab-a15', {'algor'}, None, set()) is True      # одна функция на очередь и сторожа
    assert O.okno_v_propuske('algor', 'work:remlab-a2', {'algor'}, None, {('algor', 'a2')}) is False


# ---- сломанные списки (CR p15): не прочитать — как раньше, очередь не падает и не отказывает ------------------------------------------------------------------------

def test_slomannyj_pinok_propusk_ne_otkazyvaet_vzyat(mir):
    c = Q.otkryt()
    gotovye(c, 'Z700')
    assert Q.mashina_okna_v_propuske('a15') == 'algor'      # исправный файл — отказ
    propusk_file(mir).write_bytes(b'algor \xff\xfe\x80 \xc3\x28\n')      # не UTF-8: чтение падает UnicodeDecodeError (не OSError) — доходит до except
    assert Q.mashina_okna_v_propuske('a15') is None
    assert Q.vzyat(c, 'a15', napr=1)['z'] == 'Z700'      # vzyat не отказывает


def test_slomannyj_okna_yaml_ne_otkazyvaet_vzyat(mir):
    c = Q.otkryt()
    gotovye(c, 'Z700', 'Z701')
    (mir / 'okna.yaml').write_bytes(b'okna:\n  - mashina: algor\n    okno: a15\n    \xff\xfe\x80\xc3\x28\n')
    assert Q.mashina_okna_v_propuske('a15') is None
    assert Q.vzyat(c, 'a15', napr=1)['z'] == 'Z700'
    assert Q.vzyat_z(c, 'a9', 'Z701')['z'] == 'Z701'      # и по имени задачи


def test_lyuboe_isklyuchenie_pri_chtenii_spiskov_daet_none(mir, monkeypatch):
    import obhod_rabochie as O
    c = Q.otkryt()
    gotovye(c, 'Z700')

    def slomano(*a, **k):
        raise RuntimeError('список не прочитался')
    with monkeypatch.context() as m:
        m.setattr(O, "okna_yaml", slomano)
        assert Q.mashina_okna_v_propuske("a15") is None
        assert Q.vzyat(c, "a15", napr=1)["z"] == "Z700"
    assert Q.mashina_okna_v_propuske('a15') == 'algor'      # вне подмены — снова исправно (подмена не протекла)
    with monkeypatch.context() as m:
        m.setattr(O, 'propuskaemye_mashiny', slomano)
        assert Q.mashina_okna_v_propuske('a15') is None


# ---- CLI -----------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_cli_vzyat_otkaz_kod_4_i_tekst(capsys):
    c = Q.otkryt()
    gotovye(c, 'Z700')
    rc = Q.main(['vzyat', '--kto', 'a15', '--napr', '1'])
    out = capsys.readouterr()
    assert rc == 4 and 'окно машины algor в пропуске — задач не берёт' in (out.out + out.err)
    assert sost(c, 'Z700')['sost'] == 'gotova'
    assert Q.main(['vzyat', '--kto', 'c7', '--napr', '1']) == 0


def test_imya_okna_v_lyubom_napisanii():
    assert Q.mashina_okna_v_propuske("work:remlab-a15") == "algor" and Q.mashina_okna_v_propuske("A15") == "algor" and Q.mashina_okna_v_propuske("remlab-a15") == "algor"
