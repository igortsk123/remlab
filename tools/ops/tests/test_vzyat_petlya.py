"""Z180-ochered-s20 (директор 20:55): петля vzyat/osvobodit в очереди рабочих — три правила КОДОМ в `ochered_rabochih.vzyat` и строка ведущему в обходе.
(1) окно не берёт Z, которую само освободило за последние 60 мин; (2) 3 и более освобождений ОДНИМ окном за 5 мин → отказ «петля: пауза 10 мин» (PetlyaError) и одно событие «petlya»
(обход пишет ведущему не чаще раза в 30 мин на окно); (3) «для aN» / «бриф для aN» в НАЧАЛЕ текста — другие окна не берут, пока адресат не освободил/не снят адрес.
vzyat_z (общий пул) и vzyat_priemku не затронуты. Базы — только временные."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import ochered_rabochih as Q  # noqa: E402
import obhod_rabochie as O  # noqa: E402

T0 = 100000


@pytest.fixture(autouse=True)
def db_vremennaya(tmp_path, monkeypatch):
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'o.sqlite'))
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))


def baza(*zadachi, napr=1):
    c = Q.otkryt()
    for i, z in enumerate(zadachi):
        z, _, tekst = z.partition('|')
        Q.dobavit(c, z, napr, kto='a5', prioritet=1, tekst=tekst, teper=T0 + i)
    return c


def petlya_ev(c, kto='a1'):
    return c.execute("SELECT t, z FROM sobytiya WHERE dejstvie='petlya' AND kto=?", (kto,)).fetchall()


def krutit(c, kto, zz, t):
    """окно берёт и тут же освобождает по задаче (как d1 в Z177-q74): каждое освобождение — своим временем t+i."""
    for i, z in enumerate(zz):
        r = Q.vzyat(c, kto, napr=1, teper=t + i)
        assert r and r['z'] == z, (z, r)
        Q.osvobodit(c, z, kto, 'не моя', teper=t + i)


# ───── (1) своё освобождённое окно не берёт 60 мин ─────
def test_okno_ne_beryot_svoyu_osvobozhdennuyu_60_min():
    c = baza('Z301', 'Z302')
    assert Q.vzyat(c, 'a1', napr=1, teper=T0 + 10)['z'] == 'Z301'
    Q.osvobodit(c, 'Z301', 'a1', 'не моя', teper=T0 + 20)
    r = Q.vzyat(c, 'a1', napr=1, teper=T0 + 30)
    assert r['z'] == 'Z302', 'первая готовая по приоритету — Z301, но её окно само освободило: берёт следующую'
    Q.sdat(c, 'Z302', 'a1', 'готово', teper=T0 + 40)
    assert Q.vzyat(c, 'a1', napr=1, teper=T0 + 50) is None, 'других готовых нет, Z301 окно пока не берёт'
    assert Q.vzyat(c, 'a1', napr=1, teper=T0 + 20 + 3600) is None, 'ровно 60 мин — ещё нельзя'
    assert Q.vzyat(c, 'a1', napr=1, teper=T0 + 20 + 3601)['z'] == 'Z301', 'через 60 мин берёт'


def test_drugoe_okno_beryot_srazu():
    c = baza('Z301', 'Z302')
    Q.vzyat(c, 'a1', napr=1, teper=T0 + 10)
    Q.osvobodit(c, 'Z301', 'a1', 'не моя', teper=T0 + 20)
    assert Q.vzyat(c, 'a2', napr=1, teper=T0 + 21)['z'] == 'Z301'


def test_osvobozhdenie_obhodom_i_direktorom_ne_shtrafuet_okno():
    c = baza('Z301')
    Q.vzyat(c, 'a1', napr=1, teper=T0 + 10)
    Q.osvobodit(c, 'Z301', 'obhod', 'выдача не дошла: нет окна', teper=T0 + 20)      # так возвращает невыданное обход (kto=obhod) — это не «окно освободило само»
    assert Q.vzyat(c, 'a1', napr=1, teper=T0 + 21)['z'] == 'Z301'
    Q.osvobodit(c, 'Z301', 'direktor', 'окно стоит', teper=T0 + 30)
    assert Q.vzyat(c, 'a1', napr=1, teper=T0 + 31)['z'] == 'Z301'


def test_pravilo_1_kto_s_drugim_napisaniem_to_zhe_okno():
    c = baza('Z301', 'Z302')
    Q.vzyat(c, 'a1', napr=1, teper=T0 + 10)
    Q.osvobodit(c, 'Z301', 'work:remlab-A1', 'не моя', teper=T0 + 20)      # «work:remlab-A1» = то же окно a1
    assert Q.vzyat(c, 'remlab-a1', napr=1, teper=T0 + 30)['z'] == 'Z302'


# ───── (2) три освобождения за 5 минут → отказ и пауза 10 мин ─────
def test_tri_osvobozhdeniya_za_5_min_otkaz_i_pauza_10_min():
    c = baza('Z301', 'Z302', 'Z303', 'Z304')
    krutit(c, 'a1', ['Z301', 'Z302', 'Z303'], T0 + 1000)      # освобождения в T0+1000, +1001, +1002
    konec = T0 + 1002 + 600
    with pytest.raises(Q.PetlyaError) as e:
        Q.vzyat(c, 'a1', napr=1, teper=T0 + 1010)
    assert 'петля' in str(e.value) and 'пауза 10 мин' in str(e.value)
    with pytest.raises(Q.PetlyaError):
        Q.vzyat(c, 'a1', napr=1, teper=konec - 1)
    assert Q.vzyat(c, 'a1', napr=1, teper=konec)['z'] == 'Z304', 'пауза кончилась ровно через 10 мин — окно работает (свои три задачи ещё 60 мин не берёт)'
    assert isinstance(Q.PetlyaError('x'), Q.OcheredError), 'обход и CLI ловят OcheredError: отказ — не падение'


def test_petlya_pishet_odno_sobytie_na_30_min_i_ne_otkatyvaetsya():
    c = baza('Z301', 'Z302', 'Z303', 'Z304')
    krutit(c, 'a1', ['Z301', 'Z302', 'Z303'], T0 + 1000)
    for dt in (10, 20, 30):
        with pytest.raises(Q.PetlyaError):
            Q.vzyat(c, 'a1', napr=1, teper=T0 + 1000 + dt)
    ev = petlya_ev(c)
    assert len(ev) == 1 and ev[0]['z'] == 'Z303', 'исключение не должно откатывать запись события; повторные отказы — без новых строк'
    assert petlya_ev(c, 'a2') == []


def test_dva_osvobozhdeniya_ili_medlenno_ne_petlya():
    c = baza('Z301', 'Z302', 'Z303')
    krutit(c, 'a1', ['Z301', 'Z302'], T0 + 1000)      # только два
    assert Q.vzyat(c, 'a1', napr=1, teper=T0 + 1010)['z'] == 'Z303'
    Q.osvobodit(c, 'Z303', 'a1', 'ещё раз', teper=T0 + 1300)      # третье, но 300+ с от первого: 1000, 1001, 1300 → 1300-1000=300 → тройка в пределах ровно 300 с — это петля
    with pytest.raises(Q.PetlyaError):
        Q.vzyat(c, 'a1', napr=1, teper=T0 + 1301)
    c2 = baza('Z401', 'Z402', 'Z403', napr=2)
    t = T0 + 5000
    for i, z in enumerate(('Z401', 'Z402', 'Z403')):
        assert Q.vzyat(c2, 'b1', napr=2, teper=t + i * 400)['z'] == z
        Q.osvobodit(c2, z, 'b1', 'медленно', teper=t + i * 400 + 1)      # раз в 400 с: за любые 300 с — не больше одного
    assert petlya_ev(c2, 'b1') == []


def test_granica_okna_5_min():
    c = baza('Z301', 'Z302', 'Z303', 'Z304')
    Q.vzyat(c, 'a1', napr=1, teper=T0 + 1000)
    Q.osvobodit(c, 'Z301', 'a1', '', teper=T0 + 1000)
    Q.vzyat(c, 'a1', napr=1, teper=T0 + 1100)
    Q.osvobodit(c, 'Z302', 'a1', '', teper=T0 + 1100)
    Q.vzyat(c, 'a1', napr=1, teper=T0 + 1301)
    Q.osvobodit(c, 'Z303', 'a1', '', teper=T0 + 1301)      # 1301-1000 = 301 с > 300: не тройка
    assert Q.vzyat(c, 'a1', napr=1, teper=T0 + 1302)['z'] == 'Z304'


def test_petlya_chuzhogo_okna_ne_meshaet_drugim():
    c = baza('Z301', 'Z302', 'Z303', 'Z304')
    krutit(c, 'a1', ['Z301', 'Z302', 'Z303'], T0 + 1000)
    assert Q.vzyat(c, 'a2', napr=1, teper=T0 + 1010)['z'] == 'Z301', 'другое окно берёт сразу'


def test_vzyat_z_i_priemka_ne_zatronuty():
    c = baza('Z301', 'Z302', 'Z303', 'Z304')
    krutit(c, 'a1', ['Z301', 'Z302', 'Z303'], T0 + 1000)
    with pytest.raises(Q.PetlyaError):
        Q.vzyat(c, 'a1', napr=1, teper=T0 + 1010)
    assert Q.vzyat_z(c, 'a1', 'Z301', teper=T0 + 1011)['z'] == 'Z301', 'общий пул (vzyat_z) решает расчёт — правила vzyat его не касаются'


# ───── (3) «для aN» ─────
@pytest.mark.parametrize('tekst', ['для a14: разобрать пачку', 'Бриф для a14 — разобрать', 'бриф для A14', '  для remlab-a14 разобрать', 'для a14'])
def test_zadacha_dlya_a14_chuzhie_okna_propuskayut(tekst):
    c = baza('Z301|' + tekst, 'Z302|обычная')
    assert Q.vzyat(c, 'a15', napr=1, teper=T0 + 10)['z'] == 'Z302'
    c.execute("UPDATE zadachi SET sost='gotova', ispolnitel=NULL WHERE z='Z302'")
    assert Q.vzyat(c, 'd1', napr=1, teper=T0 + 11)['z'] == 'Z302'
    c.execute("UPDATE zadachi SET sost='gotova', ispolnitel=NULL WHERE z='Z302'")
    assert Q.vzyat(c, 'a14', napr=1, teper=T0 + 12)['z'] == 'Z301', 'адресат берёт свою — она первая по приоритету'


def test_dlya_v_seredine_adresom_ne_sluzhit():
    c = baza('Z301|разобрать пачку для a14', 'Z302|мало: см. бриф для a14')
    assert Q.vzyat(c, 'a15', napr=1, teper=T0 + 10)['z'] == 'Z301', '«для a14» в середине текста — не адрес'


def test_avtor_dobavit_ne_adres():
    c = baza()
    Q.dobavit(c, 'Z502', 1, kto='a14', prioritet=1, tekst='без адреса', teper=T0 + 5)      # --kto у dobavit — автор, не адрес
    assert Q.vzyat(c, 'a15', napr=1, teper=T0 + 10)['z'] == 'Z502'


def test_adres_snimaetsya_kogda_adresat_osvobodil():
    c = baza('Z301|для a14: пачка')
    assert Q.vzyat(c, 'a15', napr=1, teper=T0 + 10) is None
    Q.vzyat(c, 'a14', napr=1, teper=T0 + 20)
    Q.osvobodit(c, 'Z301', 'a14', 'не успею', teper=T0 + 30)
    assert Q.vzyat(c, 'a15', napr=1, teper=T0 + 31)['z'] == 'Z301', 'адресат освободил — адрес не действует'


def test_adres_snimaetsya_kogda_u_adresata_osvobodili():
    c = baza('Z302|для a14: пачка')
    Q.vzyat(c, 'a14', napr=1, teper=T0 + 20)
    Q.osvobodit(c, 'Z302', 'direktor', 'окно упало', teper=T0 + 30)      # освободил директор: в журнале «была у a14»
    assert Q.vzyat(c, 'a15', napr=1, teper=T0 + 31)['z'] == 'Z302'


def test_adres_snimaetsya_snyatiem_a_dobavlenie_zanovo_vozvrashchaet_adres():
    c = baza('Z301|для a14: пачка')
    Q.snyat(c, 'Z301', 'a5', 'устарела', teper=T0 + 5)
    assert Q.vzyat(c, 'a15', napr=1, teper=T0 + 6) is None, 'снятая не берётся никем'
    Q.dobavit(c, 'Z301', 1, kto='a5', prioritet=1, tekst='для a14: пачка', teper=T0 + 7)
    assert Q.vzyat(c, 'a15', napr=1, teper=T0 + 8) is None, 'добавили заново — адрес снова действует'
    assert Q.vzyat(c, 'a14', napr=1, teper=T0 + 9)['z'] == 'Z301'


def test_adres_dobavlen_zanovo_posle_snyatiya_dejstvuet_nesmotrya_na_staroe_osvobozhdenie():
    c = baza('Z301|для a14: пачка')
    Q.vzyat(c, 'a14', napr=1, teper=T0 + 20)
    Q.osvobodit(c, 'Z301', 'a14', 'не успею', teper=T0 + 30)      # адрес снят этим освобождением
    assert Q.vzyat(c, 'a15', napr=1, teper=T0 + 31)['z'] == 'Z301'
    Q.osvobodit(c, 'Z301', 'a15', 'тоже не моя', teper=T0 + 40)
    Q.snyat(c, 'Z301', 'a5', 'переписали', teper=T0 + 50)
    Q.dobavit(c, 'Z301', 1, kto='a5', prioritet=1, tekst='для a14: новая пачка', teper=T0 + 60)
    assert Q.vzyat(c, 'a16', napr=1, teper=T0 + 61) is None, 'новое добавление — новый адрес; старое освобождение к нему не относится'
    assert Q.vzyat(c, 'a14', napr=1, teper=T0 + 3700)['z'] == 'Z301'


def test_vernuta_prinyatoy_zadache_adres_ne_meshaet_vozvrashchennoj_obhodom():
    c = baza('Z301|для a14: пачка')
    Q.vzyat(c, 'a14', napr=1, teper=T0 + 10)
    Q.sdat(c, 'Z301', 'a14', 'готово', teper=T0 + 20)
    Q.vernut(c, 'Z301', 'a5', 'правка', teper=T0 + 30)      # возврат приёмщиком — не освобождение окна: a14 берёт возвращённую сразу
    assert Q.vzyat(c, 'a15', napr=1, teper=T0 + 31) is None
    assert Q.vzyat(c, 'a14', napr=1, teper=T0 + 32)['z'] == 'Z301'


def test_petlya_q74_polnyj_scenarij_d1_ne_kruzhit():
    """Z177-q74: «для a14» первой по приоритету, окно d1 берёт и освобождает — раньше 12 раз за 5 с. Теперь первая же попытка берёт СЛЕДУЮЩУЮ (адресную пропускает), цикла нет."""
    c = baza('Z177-q74|для a14: разобрать', 'Z177-q75|обычная')
    r = Q.vzyat(c, 'd1', napr=1, teper=T0 + 10)
    assert r['z'] == 'Z177-q75'
    assert c.execute("SELECT COUNT(*) FROM sobytiya WHERE dejstvie='osvobozhdena'").fetchone()[0] == 0


# ───── строка ведущему в обходе ─────
VED = {'1': ('router', 'rabochie:a5')}


def test_obhod_pishet_vedushchemu_odnu_stroku_na_okno():
    c = baza('Z301', 'Z302', 'Z303', 'Z304')
    krutit(c, 'a1', ['Z301', 'Z302', 'Z303'], T0 + 1000)
    with pytest.raises(Q.PetlyaError):
        Q.vzyat(c, 'a1', napr=1, teper=T0 + 1010)
    rows = O.petlya_stroki(c, VED, T0 + 1100)
    assert len(rows) == 1
    kl, tx = rows[0]
    assert kl == 'petlya a1' and 'a5' in tx and 'a1' in tx and 'крутит vzyat/osvobodit' in tx and 'проверь цикл' in tx
    assert O.petlya_stroki(c, VED, T0 + 1010 + 30 * 60 + 1) == [], 'событие старше 30 мин — строки уже нет'


def test_obhod_stroka_ne_chashche_30_min_konstanta_i_vyzov():
    assert O.PETLYA_STROKA_MIN == 30
    assert 'pisat_direktoru([(kl, tx)], zapusk, sost, teper, raz_min=PETLYA_STROKA_MIN)' in open(O.__file__, encoding='utf-8').read()


def test_obhod_pisat_direktoru_dedup_30_min_na_okno():
    sost, zapisano = {}, []
    zapusk = lambda m, k, v: (zapisano.append(k), 0)[1]      # noqa: E731
    row = ('petlya a1', '→ a5 · окно a1 крутит vzyat/osvobodit: проверь цикл')
    O.pisat_direktoru([row], zapusk, sost, 5000, raz_min=30)
    O.pisat_direktoru([row], zapusk, sost, 5000 + 29 * 60, raz_min=30)
    O.pisat_direktoru([row], zapusk, sost, 5000 + 31 * 60, raz_min=30)
    O.pisat_direktoru([('petlya a2', 'x')], zapusk, sost, 5000 + 31 * 60, raz_min=30)
    assert len(zapisano) == 3, 'a1 — в 0 и на 31-й минуте, a2 — отдельным ключом'


def test_obhod_petlya_obhoda_ne_pishet_v_ochered_i_ne_padaet(monkeypatch):
    monkeypatch.delenv('OCHERED_DB', raising=False)
    monkeypatch.setattr(Q.socket, 'gethostname', lambda: 'pakardev')
    assert O.petlya_obhoda(VED, T0) == ([], None), 'очередь есть только на router'


def test_vydacha_pauza_posle_otkaza_petli(monkeypatch):
    """выдача обхода ловит PetlyaError как отказ очереди (не падает) и ставит окну паузу, как после «уже взята» — читаем код, а не гоняем весь круг."""
    src = open(O.__file__, encoding='utf-8').read()
    assert 'isinstance(e, (Q.UzheVzyataError, Q.PetlyaError))' in src
