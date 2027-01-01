"""Z180-f3-avtosdat (r14): строка ХОД «<окно> … СДАЛ/СДАНА/СДАНО Zn», где Zn взята ЭТИМ окном в очереди → код сам делает sdat (obhod_rabochie.avtosdat).
Причина — за час 30.12 «уже взята» ×14: окна сдали в ХОД, а очередь не знала (a12 Z430 ×5, a14 Z149-s2 ×3, c8 Z428 ×2, a9 Z431, a8 Z415, a4 Z441)."""
import datetime as _dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def domashnyaya_papka_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def t(chas, minuta):
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def baza(tmp_path, *zadachi, kogda=(11, 40)):
    """zadachi: (Z, окно) — добавлена и взята окном в 11:40 (если не сказано иное)."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    c = Q.otkryt(str(tmp_path / 'q.db'))
    for z, okno in zadachi:
        Q.dobavit(c, z, 1, kto='r13')
        Q.vzyat(c, okno, napr=1, teper=int(t(*kogda)))
    return c


def sost(c, z):
    return c.execute('SELECT sost, rezultat FROM zadachi WHERE z=?', (z,)).fetchone()


def sd(c, hod, chas=12, minuta=10, **kw):
    return O.avtosdat(hod, t(chas, minuta), Q, c, **kw)


def test_sdal_tu_zadachu_kotoruyu_vzyalo_samo_okno(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'), ('Z431', 'a9'), ('Z415', 'a8'))
    hod = '[12:01] a12 Z430 СДАЛ ветка x\n[12:03] a9 → c1 №4 · Z431 СДАНА, SHA abc\n[12:05] remlab-a8: Z415 сдано (чек-лист)\n'
    rows = sd(c, hod)
    assert [(r['okno'], r['z'], r['itog']) for r in rows] == [('a12', 'Z430', 'сдана (на приёмке)'), ('a9', 'Z431', 'сдана (на приёмке)'), ('a8', 'Z415', 'сдана (на приёмке)')]
    assert sost(c, 'Z430')['sost'] == 'na_priemke' and sost(c, 'Z431')['sost'] == 'na_priemke' and sost(c, 'Z415')['sost'] == 'na_priemke'
    assert 'сдана по строке ХОД [12:01]: a12 Z430 СДАЛ ветка x' in sost(c, 'Z430')['rezultat']


def test_povtor_molchit_uzhe_na_priemke_ili_prinyata(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'))
    hod = '[12:01] a12 Z430 СДАЛ\n'
    assert len(sd(c, hod)) == 1
    assert sd(c, hod) == []      # на приёмке — молчим
    Q.prinyat(c, 'Z430', 'a8', teper=int(t(12, 11)))
    assert sd(c, hod) == [] and sost(c, 'Z430')['sost'] == 'prinyata'


def test_chuzhaya_z_i_ne_vzyataya_ne_trogayutsya(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'))
    Q.dobavit(c, 'Z500', 1, kto='r13')      # готова, никто не взял
    assert sd(c, '[12:01] a14 Z430 СДАЛ\n') == [] and sost(c, 'Z430')['sost'] == 'vzyata'      # чужая Z: её ведёт a12
    assert sd(c, '[12:01] a14 Z500 СДАЛ\n') == [] and sost(c, 'Z500')['sost'] == 'gotova'
    assert sd(c, '[12:01] a14 Z999 СДАЛ\n') == []      # такой Z нет в очереди
    assert sd(c, '[12:01] r13 №1 · приёмка: Z430 СДАН, PASS\n') == [] and sost(c, 'Z430')['sost'] == 'vzyata'      # автор строки — не исполнитель
    assert sd(c, '[12:01] a12 СДАЛ, жду приёмку\n') == []      # без Z
    assert sd(c, '[12:01] a12 Z430 ВЗЯЛ, срок 13:00\n') == []      # нет слова сдачи


def test_ne_sdal_ne_schitaetsya_i_tolko_celoe_slovo(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'))
    assert sd(c, '[12:01] a12 Z430 НЕ СДАЛ: тест красный\n') == []
    assert sd(c, '[12:01] a12 Z430 не полностью сдано\n') == []
    assert sd(c, '[12:01] a12 Z430 несданное хвост; передал\n') == []
    assert len(sd(c, '[12:01] a12 Z430: сдал (не без правок, но сдал)\n')) == 1      # «не» далеко от слова — это сдача


def test_stroka_starshe_chasa_ili_starshe_vzyatiya_ne_schitaetsya(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'), kogda=(11, 40))
    assert sd(c, '[10:59] a12 Z430 СДАЛ\n', 12, 5) == []      # старше часа
    assert sd(c, '[11:20] a12 Z430 СДАЛ (первый заход)\n', 12, 10) == []      # СДАЛ раньше, чем её взяли заново в 11:40 (вернули и взяли)
    assert sost(c, 'Z430')['sost'] == 'vzyata'
    assert len(sd(c, '[11:40] a12 Z430 СДАЛ\n', 12, 10)) == 1      # в ту же минуту — сдача (минутная точность)


def test_suho_nichego_ne_pishet(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'))
    rows = sd(c, '[12:01] a12 Z430 СДАЛ\n', suho=True)
    assert rows[0]['itog'] == 'сухо: сдал бы' and sost(c, 'Z430')['sost'] == 'vzyata'
    assert c.execute("SELECT COUNT(*) FROM sobytiya WHERE dejstvie='sdana'").fetchone()[0] == 0


def test_oshibka_odnoj_sdachi_ne_ronyaet_ostalnye(tmp_path, monkeypatch):
    c = baza(tmp_path, ('Z430', 'a12'), ('Z431', 'a9'))
    nastoyashchaya = Q.sdat

    def sdat(c_, z, kto, rez, teper=None):
        if z == 'Z430':
            raise Q.OcheredError('Z430: не то состояние')
        return nastoyashchaya(c_, z, kto, rez, teper=teper)
    monkeypatch.setattr(Q, 'sdat', sdat)
    rows = sd(c, '[12:01] a12 Z430 СДАЛ\n[12:02] a9 Z431 СДАЛ\n')
    assert rows[0]['itog'].startswith('ОШИБКА OcheredError: Z430') and rows[1]['itog'] == 'сдана (на приёмке)' and sost(c, 'Z431')['sost'] == 'na_priemke'


def test_dve_z_v_odnoj_stroke_i_registr_z(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'))
    c.execute('DROP INDEX IF EXISTS u_okno_aktivnaya')      # «старая очередь»: в живой базе с двумя активными индекса окна нет (otkryt его не ставит)
    c.execute("INSERT INTO zadachi (z, napr, prioritet, ispolnitel, sost, sozd_t) VALUES ('Z431', 1, 5, 'a12', 'vzyata', 1)")      # две взятых одним окном (старая очередь)
    rows = sd(c, '[12:01] a12 z430 и Z431 СДАНЫ\n')
    assert [r['z'] for r in rows] == ['Z430', 'Z431'] and sost(c, 'Z431')['sost'] == 'na_priemke'


def test_okno_imya_s_prefiksom_i_xod_prefiks(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'))
    assert len(sd(c, '[12:01] ХОД remlab-a12 Z430 СДАЛ\n')) == 1


def test_polnoch_vremya_londona(tmp_path):
    c = Q.otkryt(str(tmp_path / 'q.db'))
    Q.dobavit(c, 'Z430', 1, kto='r13')
    d = _dt.datetime(2026, 12, 30, 23, 40, tzinfo=ZoneInfo('Europe/London'))
    Q.vzyat(c, 'a12', napr=1, teper=int(d.timestamp()))
    rows = O.avtosdat('[23:50] a12 Z430 СДАЛ\n', (d + _dt.timedelta(minutes=30)).timestamp(), Q, c)      # «сейчас» 00:10
    assert len(rows) == 1


def test_obertka_tolko_na_router_i_oshibka_v_stroku(tmp_path, monkeypatch):
    monkeypatch.delenv('OCHERED_DB', raising=False)
    monkeypatch.setattr(Q, 'dostupna', lambda: False)
    assert O.avtosdat_obhoda('[12:01] a12 Z430 СДАЛ\n', t(12, 10)) == ([], None)      # не router — молча
    monkeypatch.setattr(Q, 'dostupna', lambda: True)
    monkeypatch.setattr(Q, 'otkryt', lambda put=None: (_ for _ in ()).throw(RuntimeError('нет базы')))
    rows, osh = O.avtosdat_obhoda('[12:01] a12 Z430 СДАЛ\n', t(12, 10))
    assert rows == [] and osh == 'RuntimeError: нет базы'
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'w.db'))
    monkeypatch.undo()
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'w.db'))
    c = Q.otkryt()
    Q.dobavit(c, 'Z430', 1, kto='r13')
    Q.vzyat(c, 'a12', napr=1, teper=int(t(11, 40)))
    rows, osh = O.avtosdat_obhoda('[12:01] a12 Z430 СДАЛ\n', t(12, 10))
    assert osh is None and len(rows) == 1 and sost(c, 'Z430')['sost'] == 'na_priemke'


def test_z_i_slovo_sdachi_tolko_ryadom_zhivye_stroki_30_12(tmp_path):
    c = baza(tmp_path, ('Z415', 'a8'), ('Z428', 'c8'), ('Z454', 'c9'))
    # 11:50 a8: Z415 ещё в работе, «сданы» — про приёмки q10 и ветки a15
    assert sd(c, '[11:50] a8 → a5, c1 · очередь №7: у меня только Z415 (взята; замер 12:00, затем итог itog.md). Приёмки q10 и веток a15 сданы (вердикты 11:34).\n') == []
    # 11:24 c8: Z428 «закрыта», а «сдана ранее» — про другую цепочку
    assert sd(c, '[11:24] c8 №7 → a5, директору · PASS Z380 (по двум условиям): Z428 (сверка + PASS Z380) закрыта; Z414→Z426→Z423 ac3949e99 — сдана ранее.\n') == []
    # 11:04 c8: «Z428-доп СДАЛА цепочку…» — другой ключ (Z428-доп ≠ Z428)
    assert sd(c, '[11:04] c8 №7 → a5, директору · Z428-доп СДАЛА цепочку Z414→Z426→Z423: SHA ac3949e99\n') == []
    assert sost(c, 'Z415')['sost'] == 'vzyata' and sost(c, 'Z428')['sost'] == 'vzyata'
    # 12:01: «Z454 сдана 11:5x» рядом — настоящая сдача
    assert [r['z'] for r in sd(c, '[12:01] c9 №7 → a5 · ЖДУ (автопинок 12:00): Z454 сдана 11:5x, очередь №7 пуста\n')] == ['Z454']
    # слово до Z, без разделителей
    c2 = baza(tmp_path / 'b', ('Z440', 'a5w2'))
    assert [r['z'] for r in sd(c2, '[12:03] a5w2 → r12 · СДАЛ Z440 перенос e2e tur-3d: ветка a5w2/z177-g6-tur3d-main SHA 6b90308a9\n')] == ['Z440']


def test_avtor_ne_okno_ne_sdaet_Z180_s40(tmp_path):
    """Z180-ochered-s40: автор строки ХОД — только окно по маске [a-z]\\d{1,2}(w\\d{1,2})?; «c8x» и число после «№» окнами не считаются (иначе «№228» — окно 228 и ложный ДУБЛЬ НОМЕРА)"""
    c = baza(tmp_path, ('Z454', 'c8x'), ('Z455', '228'))
    assert sd(c, '[12:01] c8x №7 → a5 · Z454 сдана 11:5x\n') == []
    assert sd(c, '[12:02] №228 · №2 → a5 · Z455 сдана\n') == []
    assert sost(c, 'Z454')['sost'] == 'vzyata' and sost(c, 'Z455')['sost'] == 'vzyata'
    c2 = baza(tmp_path / 'b', ('Z456', 'c4'))
    assert [r['z'] for r in sd(c2, '[12:03] №228 · №2 c4 → a2 · Z456 сдана, SHA abc\n')] == ['Z456']      # номер до окна пропускается, автор — c4


def test_granitsy_vremeni_formy_slova_i_razdeliteli(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'), kogda=(10, 0))
    assert sd(c, '[10:59] a12 Z430 СДАЛ\n', 12, 5) == []      # 66 мин назад — старше часа (взята давно, значит не время взятия отсекает)
    assert sd(c, '[23:50] a12 Z430 СДАЛ\n', 12, 10) == []      # вчерашняя «23:50» — не сегодняшняя
    assert sd(c, '[11:25] a12 Z430 ГОТОВО\n') == []      # «готово» — не «сдано»
    assert sd(c, '[11:25] a12 Z430 мне передали, не сдавал\n') == []
    assert sd(c, '[11:25] a12 Z430 передан ветка abc1234 на проверку и затем СДАЛ\n') == []      # слово далеко от Z (>30 знаков)
    assert sd(c, '[11:25] a12 Z430 (ветка x) СДАЛ\n') == [] and sd(c, '[11:25] a12 Z430; СДАЛ\n') == [] and sd(c, '[11:25] a12 Z430 готов. СДАЛ\n') == []      # скобки, «;», конец предложения между ними
    assert len(sd(c, '[11:25] a12 Z430 мне сдал\n', suho=True)) == 1      # «мне» — не отрицание; 45 мин назад — в пределах часа
    assert len(sd(c, '[12:00] a12 Z430 СДАЛА\n', suho=True)) == 1 and len(sd(c, '[12:00] a12 Z430 СДАЛИ\n', suho=True)) == 1
    assert len(sd(c, '[12:00] a12 Z430 СДАЛ\n[12:01] a12 Z430 СДАЛ ещё раз\n', suho=True)) == 1      # одна пара окно+Z — одна строка


def test_chast_zadachi_ne_sdacha_zhivaya_stroka_a12_z458(tmp_path):
    c = baza(tmp_path, ('Z458', 'a12'))
    assert sd(c, '[12:12] a12 №7 для a5: Z458 ПОДГОТОВКА СДАНА (код — после SHA) · образец K07 уже есть\n', 12, 16) == []
    assert sd(c, '[12:12] a12 Z458 частично сдано, остальное завтра\n', 12, 16) == [] and sd(c, '[12:12] a12 Z458 этап сдан\n', 12, 16) == []
    assert sd(c, '[12:12] a12 Z458 схема сдана\n', 12, 16) == [] and sd(c, '[12:12] a12 Z458 первая часть сдана\n', 12, 16) == []
    assert sd(c, '[12:12] a12 Z458 шаг сдан\n', 12, 16) == [] and sd(c, '[12:12] a12 Z458 черновик сдан\n', 12, 16) == []
    assert len(sd(c, '[12:12] a12 Z458 СДАНА, SHA abc\n', 12, 16)) == 1      # без слова-части — сдача


def test_zadacha_vernuli_i_vzyali_zanovo_staraya_sdacha_ne_schitaetsya(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'), kogda=(10, 0))
    Q.sdat(c, 'Z430', 'a12', 'первая сдача', teper=int(t(10, 30)))
    Q.vernut(c, 'Z430', 'a8', 'правки', teper=int(t(11, 0)))
    Q.vzyat(c, 'a12', napr=1, teper=int(t(11, 40)))
    assert sd(c, '[10:30] a12 Z430 СДАЛ\n', 12, 10) == []
    assert sd(c, '[11:20] a12 Z430 СДАЛ (до возврата)\n', 12, 10) == []
    assert len(sd(c, '[11:50] a12 Z430 СДАЛ (после)\n', 12, 10)) == 1


def test_rezultat_obrezan_do_200_znakov(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'))
    sd(c, '[12:01] a12 Z430 СДАЛ ' + 'х' * 500 + '\n')
    assert len(sost(c, 'Z430')['rezultat']) < 260


def test_sdacha_osvobozhdaet_okno_dlya_vydachi_v_tom_zhe_kruge(tmp_path):
    c = baza(tmp_path, ('Z430', 'a12'))
    Q.dobavit(c, 'Z432', 1, kto='r13')
    with pytest.raises(Q.OcheredError):
        Q.vzyat(c, 'a12', napr=1)      # пока Z430 в работе — вторую не дадут
    sd(c, '[12:01] a12 Z430 СДАЛ\n')
    assert Q.vzyat(c, 'a12', napr=1)['z'] == 'Z432'


def test_z3974_soputstvuyushchaya_z_v_stroke_ne_sdacha_zhivaya_stroka_c8_01_01(tmp_path):
    """Z3974 (01.01 11:36): «ВЗЯЛ c8 Z3954-приёмка … Z3956 сдана, Z3912 в ожидании Z3911» засчиталось сдачей Z3912 (c8 её держала) — Z после запятой шла в пределах 30 знаков."""
    c = baza(tmp_path, ('Z3912', 'c8'))
    hod = '[11:50] c8 ВЗЯЛ Z3954-приёмка (пачка 9) · Z3279 идёт · Z3956 сдана, Z3912 в ожидании Z3911\n'
    assert O.z_u_slova_sdachi(hod.split('] ', 1)[1]) == {'Z3956'}
    assert sd(c, hod, 12, 5) == []      # Z3956 не взята c8, Z3912 сданной не названа
    assert sost(c, 'Z3912')['sost'] == 'vzyata'


def test_z3974_dve_z_v_stroke_kazhdoe_slovo_beret_svoi_nomera():
    z = O.z_u_slova_sdachi
    assert z('Z430 сдана, Z431 в работе') == {'Z430'}
    assert z('Z430 в работе, Z431 сдана') == {'Z431'}
    assert z('сдал Z430, Z431 жду') == {'Z430', 'Z431'}      # «СДАЛ Z430, Z431» — список через запятую
    assert z('Z430 и Z431 сданы') == {'Z430', 'Z431'} and z('Z430, Z431 и Z432 сданы') == {'Z430', 'Z431', 'Z432'} and z('Z430/Z431 сданы') == {'Z430', 'Z431'}
    assert z('СДАЛ Z440, Z441 в ожидании Z442') == {'Z440', 'Z441'}      # Z442 — уже другая мысль
    assert z('Z430 сдал, Z431 взял') == {'Z430'}
    assert z('Z430 СДАЛ Z431') == {'Z431'}      # глагол берёт номер справа
    assert z('Z430 сдана. Z431 ждёт') == {'Z430'}
    assert z('Z3956 сдана, Z3912 в ожидании Z3911') == {'Z3956'}


def test_z3974_chuzhaya_stroka_ne_sdaet_zadachu_drugogo_okna(tmp_path):
    """Сдаёт только исполнитель: автор строки (окно) = ispolnitel Z; номер — у слова «сдана», не любой в строке."""
    c = baza(tmp_path, ('Z3912', 'p17'), ('Z3956', 'c8'))
    rows = sd(c, '[12:01] c8 Z3956 сдана, Z3912 в ожидании Z3911\n[12:02] c8 Z3912 сдана\n')
    assert [(r['okno'], r['z']) for r in rows] == [('c8', 'Z3956')]      # Z3912 взята p17, строка c8 её не сдаёт
    assert sost(c, 'Z3912')['sost'] == 'vzyata' and sost(c, 'Z3956')['sost'] == 'na_priemke'


def test_z4122_prichastie_beret_nomer_blizhajshij_k_slovu_sdachi():
    """Z4122 (замечание 1 приёмки Z3974, p18): «СДАНО Z430» после другого Z в строке — сдан правый номер, вплотную к слову, а не левый."""
    z = O.z_u_slova_sdachi
    assert z('ВЗЯЛ Z500 · СДАНО Z430') == {'Z430'}
    assert z('Z3912 в ожидании, сдана Z3956') == {'Z3956'}      # зеркало живой строки c8 01.01 11:36
    assert z('Z500 идёт, сдано Z430, Z431') == {'Z430', 'Z431'}
    assert z('ВЗЯЛ Z500 · СДАНО: Z430') == {'Z430'}      # двоеточие после слова — номер всё равно рядом
    assert z('ВЗЯЛ Z500 · СДАНО, отчёт Z430') == {'Z500'}      # справа не рядом — как раньше, левый в пределах 30 знаков
    # левый номер вплотную к причастию — он и сдан, как до Z4122
    assert z('Z430 сдана Z431') == {'Z430'}
    assert z('Z430 и Z431 сданы') == {'Z430', 'Z431'}
    assert z('СДАНО Z458') == {'Z458'}
    assert z('Z3956 сдана, Z3912 в ожидании Z3911') == {'Z3956'}


def test_z4122_diapazon_razvorachivaetsya_celikom():
    """Z4122 (замечание 2 приёмки Z3974): «Z1983–Z1987 сданы» раньше давало только Z1987 — «–» не входило в список."""
    z = O.z_u_slova_sdachi
    pyat = {'Z1983', 'Z1984', 'Z1985', 'Z1986', 'Z1987'}
    assert z('Z1983–Z1987 сданы') == pyat
    assert z('сданы Z1983–Z1987') == pyat
    assert z('Z1983 – Z1987 сданы') == pyat
    assert z('Z1983-Z1987 сданы') == pyat
    assert z('Z1983…Z1987 сданы') == pyat
    assert z('Z2266–2268 сданы') == {'Z2266', 'Z2267', 'Z2268'}
    assert z('Z2266–68 сданы') == {'Z2266', 'Z2267', 'Z2268'}
    assert z('Z2266…2268 сданы') == {'Z2266', 'Z2267', 'Z2268'}
    assert z('Z2020–Z2022, Z2030 сданы') == {'Z2020', 'Z2021', 'Z2022', 'Z2030'}
    assert z('СДАЛ Z10–Z11 и Z15') == {'Z10', 'Z11', 'Z15'}


def test_z4122_ne_diapazon_i_negodnyj_diapazon_ne_zaschityvayutsya():
    z = O.z_u_slova_sdachi
    assert z('Z3954-приёмка сдана') == {'Z3954-приёмка'}      # дефис — часть имени задачи
    assert z('Z180-ochered-s55 сдано') == {'Z180-ochered-s55'}
    assert z('сданы Z1983 – 5 поломок') == {'Z1983'}      # «– 5» с пробелами — не диапазон Z1983…Z1985
    assert z('Z1987–Z1983 сданы') == set()      # задом наперёд — ни одного номера
    assert z('Z1985–Z1985 сданы') == set()      # «от и до» одно и то же — не диапазон, не засчитываем
    assert z('Z100–Z200 сданы') == set()      # длиннее 30 — не разворачиваем и не засчитываем
    assert z('Z2648 — Z2650 сданы') == {'Z2650'}      # длинное тире — не диапазон


def test_z4122_diapazon_sdaet_tolko_svoi_vzyatye(tmp_path):
    """Из диапазона сдаётся только то, что взято автором строки; чужие номера середины — не засчитываются."""
    c = baza(tmp_path, ('Z1984', 'p17'), ('Z1985', 'a12'))
    rows = sd(c, '[12:01] a12 Z1983–Z1987 сданы\n')
    assert [(r['okno'], r['z']) for r in rows] == [('a12', 'Z1985')]
    assert sost(c, 'Z1984')['sost'] == 'vzyata' and sost(c, 'Z1985')['sost'] == 'na_priemke'


def test_z4122_zhivaya_stroka_vzyal_i_sdano_sdaet_pravyj(tmp_path):
    """«ВЗЯЛ Z500 · СДАНО Z430» от окна, которое держит обе: сдана только Z430 (до Z4122 — Z500, а Z430 терялась)."""
    c = baza(tmp_path, ('Z430', 'a12'), ('Z500', 'p17'))
    rows = sd(c, '[12:01] a12 ВЗЯЛ Z500 · СДАНО Z430\n')
    assert [(r['okno'], r['z']) for r in rows] == [('a12', 'Z430')]
