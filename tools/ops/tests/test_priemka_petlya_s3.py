"""Z3560 (директор 00:09; пул САМ выключился на ложной «петле» приёмки 31.12 00:01–00:09): у сдачи уже есть проверка СТАРЫМ путём (priemka-vzyata: aktivna / вердикт zakryta) —
карточку s3 «<Z>-priemka[N]» не выдаём никому, готовую снимаем, выданную тому же окну, что держит проверку, закрываем; мерило повтор такой пары петлёй не считает (пара — в карантин, пул включён).
Инцидент как данные (Z3198, p1): p20 сдала 23:48:21, ведущий v2 завёл карточку вручную 23:48:44 (НЕ обход — eto_priemka ложна, очистка Z180-s11 её не видела), p1 взяла проверку старым путём 23:55,
вердикт CHANGES 23:57, пул выдал p1 карточку 00:00 → «петля». Настоящая очередь (SQLite во временной папке), настоящий журнал мерила; живое ~/.local не трогается."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import pul_merilo as PM  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 1_800_000_000
MIN = 60
PUNKTY = {str(i): 'ok' for i in range(1, 15)}
SHA = 'abcdef1234567'
VED = {'3': ('common', 'common:remlab-c2'), '5': ('router', 'рабочие:r12')}
VED7 = {'3': ('common', 'common:remlab-c2'), '7': ('algor', 'work:remlab-a5')}
LIMITY = ''.join(f'{m:<9} 10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n' for m in ('algor', 'common', 'router', 'pakardev'))


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setenv('PUL_KARANTIN', str(tmp_path / 'pul-karantin.json'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (R.proverit_konfig({}), ''))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'napr.txt').write_text('3\n', encoding='utf-8')
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def sdana(c, z, avtor, napr=3, t=T0):
    Q.dobavit(c, z, napr, kto='dir', prioritet=3, tekst='бриф', teper=t - 3600)
    Q.vzyat_z(c, avtor, z, teper=t - 1800)
    Q.sdat(c, z, avtor, 'SHA abc123 · отчёт', teper=t)


def karta_obhoda(c, z, t, napr=3):
    """«<Z>-priemka» от обхода (eto_priemka верна)."""
    Q.dobavit(c, z + '-priemka', napr, kto='obhod', prioritet=1, tekst=f'[приёмка] {z} v1 · проверить по review-checklist', teper=t)


def karta_ruchnaya(c, z, t, napr=3):
    """Как 31.12 23:48: карточку завёл ведущий v2 вручную (автор события — не обход)."""
    Q.dobavit(c, z + '-priemka', napr, kto='v2', prioritet=1, tekst=f'приёмка {z} этап I (p20): исполнитель ткани по паспорту деталей', teper=t)


def sost(c, z):
    return c.execute('SELECT sost FROM zadachi WHERE z=?', (z,)).fetchone()[0]


def okno_pula(okno_, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=12, last='', z='Z177', napravlenie='3', vedN='3')


def krug_pula(c, stroki, t):
    return VP.vydacha_pula(stroki, VED, {}, '[07:05] c2 → директору: готово\n', lambda m, k, v='': 0, {}, t, suho=False, vkl={'3'}, Q=Q, c=c,
                           konf=R.proverit_konfig({}), resursy=R.razobrat_limity(LIMITY))


def zhivoj_krug(stroki, t):
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zp = lambda m, k, v='': 0  # noqa: E731
    return VP.vydacha_pula_obhoda(stroki, VED7, {}, '[07:05] c2 → директору: готово\n', zp, zv, {}, t, suho=False)


def vydano(rows):
    return {r['okno']: r['z'] for r in rows if r['itog'] == 'выдана'}


def zhurnal_krug(c, okno_, z, t, suho=False):
    rows = [dict(okno=f'algor work:remlab-{okno_}', z=z, z_nazn=z, nazn=True, itog='выдана')]
    stroki = [dict(mashina='algor', okno=f'work:remlab-{okno_}')]
    return PM.krug(rows, stroki, {}, dict(kandidatov=1, gotovyh=1, nazn=1, vkl=True), c, t, suho=suho)


def pul_vkl(mir):
    return (mir / 'pul.txt').read_text(encoding='utf-8').strip()


# ───── (1) воспроизведение Z3198 / p1 ─────
def test_z3198_ruchnaya_karta_snimaetsya_kogda_p1_beryot_proverku_starym_putem(c):
    sdana(c, 'Z3198', 'p20')
    karta_ruchnaya(c, 'Z3198', T0 + 23)
    assert sost(c, 'Z3198-priemka') == 'gotova'
    x = Q.vzyat_priemku(c, 'p1', teper=T0 + 7 * MIN)      # 23:55 — старый путь
    assert x and x['z'] == 'Z3198'
    assert sost(c, 'Z3198-priemka') == 'snyata'      # раньше (Z180-s11) ручная карточка оставалась «готова» и в 00:00 ушла пулу
    assert c.execute("SELECT kto, tekst FROM sobytiya WHERE z='Z3198-priemka' AND dejstvie='snyata'").fetchone()['tekst']
    assert Q.vzyat_z(c, 'p1', 'Z3198-priemka', teper=T0 + 12 * MIN) is None


def test_z3198_ves_sluchaj_pul_ne_vydayot_pul_ne_vyklyuchaetsya(c, mir):
    sdana(c, 'Z3198', 'p20')
    karta_ruchnaya(c, 'Z3198', T0 + 23)
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 7 * MIN)
    Q.priemka_verdikt(c, 'Z3198', 'p1', 'CHANGES', SHA, dict(PUNKTY), prichina='правки', teper=T0 + 10 * MIN)
    p1 = dict(mashina='pakardev', okno='work:remlab-p1', vid='prostoj', minuty=12, last='', z='Z177', napravlenie='3', vedN='3')
    for k in range(4):
        rows, err = zhivoj_krug([p1], T0 + (12 + 5 * k) * MIN)
        assert err is None and rows is not None
        assert vydano(rows) == {}
        assert not [x for x in rows if x.get('hod')]
        assert pul_vkl(mir) == 'on'


# ───── (2) карточка создана ПОСЛЕ взятия проверки → никому не выдаётся ─────
@pytest.mark.parametrize('kak', [karta_obhoda, karta_ruchnaya])
def test_proverka_vzyata_potom_karta_nikomu_ne_vydaetsya(c, kak):
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    kak(c, 'Z3198', T0 + 6 * MIN)
    assert Q.proverka_starym_putem_dlya_karty(c, 'Z3198-priemka') == {'p1': 'aktivna'}
    for okno_ in ('p1', 'p7'):      # ни этому окну, ни другому: один путь на версию
        assert Q.vzyat_z(c, okno_, 'Z3198-priemka', teper=T0 + 7 * MIN) is None
    assert sost(c, 'Z3198-priemka') == 'gotova'
    row = [r for r in VP.otkrytye(c, teper=T0 + 7 * MIN) if r['z'] == 'Z3198-priemka']
    ok, kod = Q.dopusk_okna(c, row[0], 'p7', dict(teper=T0 + 7 * MIN, rezhim='pul', predel=False)) if row else (False, 'net')
    assert (ok, kod) == (False, 'staryj_put')


def test_pul_ne_naznachaet_a_v_nachale_kruga_snimaet_kartu(c):
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    karta_obhoda(c, 'Z3198', T0 + 6 * MIN)
    rows = krug_pula(c, [okno_pula('work:remlab-p7'), okno_pula('work:remlab-p1')], T0 + 8 * MIN)
    assert vydano(rows) == {}
    assert sost(c, 'Z3198-priemka') == 'snyata'      # очистка в начале круга


# ───── (3) карточка создана РАНЬШЕ, проверка взята ПОЗЖЕ → карточка снята ─────
@pytest.mark.parametrize('kak', [karta_obhoda, karta_ruchnaya])
def test_karta_byla_proverka_vzyata_pozzhe_karta_snyata(c, kak):
    sdana(c, 'Z3198', 'p20')
    kak(c, 'Z3198', T0 + 30)
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    assert sost(c, 'Z3198-priemka') == 'snyata'


def test_karta_prezhnej_versii_ne_blokiruetsya(c):
    # карточка заведена ДО повторной сдачи (прежняя версия): проверка новой версии её не касается (вернули, пересдали — это уже другая сдача)
    sdana(c, 'Z3198', 'p20')
    karta_obhoda(c, 'Z3198', T0 + 30)
    Q.vzyat_z(c, 'p7', 'Z3198-priemka', teper=T0 + MIN)
    Q.sdat(c, 'Z3198-priemka', 'p7', 'вердикт CHANGES', teper=T0 + 5 * MIN)
    Q.vernut(c, 'Z3198', 'v2', 'правки', teper=T0 + 6 * MIN)
    Q.vzyat_z(c, 'p20', 'Z3198', teper=T0 + 7 * MIN)
    Q.sdat(c, 'Z3198', 'p20', 'SHA def456 · пересдача', teper=T0 + 20 * MIN)
    Q.dobavit(c, 'Z3198-priemka2', 3, kto='obhod', prioritet=1, tekst='[приёмка] Z3198 v2', teper=T0 + 21 * MIN)
    Q.vzyat_priemku(c, 'p1', teper=T0 + 25 * MIN)
    assert Q.proverka_starym_putem_dlya_karty(c, 'Z3198-priemka') == {}      # старая карточка (sozd_t < пересдачи)
    assert Q.proverka_starym_putem_dlya_karty(c, 'Z3198-priemka2') == {'p1': 'aktivna'}      # новая — да


# ───── (4) вердикт старым путём ─────
def test_posle_verdikta_starym_putem_karta_ne_vydaetsya_nikomu(c):
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    Q.priemka_verdikt(c, 'Z3198', 'p1', 'CHANGES', SHA, dict(PUNKTY), prichina='правки', teper=T0 + 9 * MIN)
    karta_ruchnaya(c, 'Z3198', T0 + 15 * MIN)
    assert Q.proverka_starym_putem_dlya_karty(c, 'Z3198-priemka') == {'p1': 'zakryta'}
    for okno_ in ('p1', 'p7'):
        assert Q.vzyat_z(c, okno_, 'Z3198-priemka', teper=T0 + 16 * MIN) is None
    assert vydano(krug_pula(c, [okno_pula('work:remlab-p1'), okno_pula('work:remlab-p7')], T0 + 17 * MIN)) == {}
    assert sost(c, 'Z3198-priemka') == 'snyata'


def test_verdikt_snimaet_gotovuyu_kartu_sam(c):
    # без круга пула: карточка появилась после взятия проверки (очистки ещё не было), вердикт старым путём её снимает
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    karta_obhoda(c, 'Z3198', T0 + 6 * MIN)
    assert sost(c, 'Z3198-priemka') == 'gotova'
    Q.priemka_verdikt(c, 'Z3198', 'p1', 'PASS', SHA, dict(PUNKTY), teper=T0 + 9 * MIN)
    assert sost(c, 'Z3198-priemka') == 'snyata'


def test_perenaznachena_proverka_starym_putem_kartu_ne_blokiruet(c):
    # проверку отпустили (perenaznachena) — версия свободна, второй путь снова допустим
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    assert Q.priemka_otpustit(c, 'Z3198', 'p1', 'нет признаков работы', teper=T0 + 20 * MIN)
    karta_obhoda(c, 'Z3198', T0 + 25 * MIN)
    assert Q.proverka_starym_putem_dlya_karty(c, 'Z3198-priemka') == {}
    assert Q.vzyat_z(c, 'p7', 'Z3198-priemka', teper=T0 + 26 * MIN)


# ───── (5) карточка уже выдана тому же окну, что держит проверку ─────
def test_karta_uzhe_u_okna_zatem_proverka_starym_putem_karta_zakryta(c):
    sdana(c, 'Z3198', 'p20')
    karta_ruchnaya(c, 'Z3198', T0 + 23)
    assert Q.vzyat_z(c, 'p1', 'Z3198-priemka', teper=T0 + 2 * MIN)
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    assert sost(c, 'Z3198-priemka') == 'snyata'
    assert c.execute("SELECT ispolnitel FROM zadachi WHERE z='Z3198-priemka'").fetchone()[0] is None
    assert c.execute("SELECT COUNT(*) FROM zadachi WHERE ispolnitel='p1' AND sost='vzyata'").fetchone()[0] == 0
    e = c.execute("SELECT kto FROM sobytiya WHERE z='Z3198-priemka' AND dejstvie='osvobozhdena'").fetchone()
    assert e and e['kto'] == 'obhod'      # освободила не p1: её освобождения (пауза s-петли, карантин «сама освободила») не растут


def test_karta_vydannaya_drugomu_oknu_ne_trogaem(c):
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    karta_obhoda(c, 'Z3198', T0 + 6 * MIN)
    c.execute("UPDATE zadachi SET sost='vzyata', ispolnitel='p7', shag_t=? WHERE z='Z3198-priemka'", (T0 + 7 * MIN,))      # выдана другому окну (до правки)
    assert sost(c, 'Z3198-priemka') == 'vzyata'      # там уже работа — рабочее не ломаем
    assert Q.snyat_karty_starogo_puti(c, T0 + 6 * MIN) == []


def test_zastryavshaya_karta_u_okna_s_proverkoj_zakryvaetsya_v_kruge_pula_pul_ne_vyklyuchaetsya(c, mir):
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    karta_ruchnaya(c, 'Z3198', T0 + 6 * MIN)
    c.execute("UPDATE zadachi SET sost='vzyata', ispolnitel='p1', shag_t=? WHERE z='Z3198-priemka'", (T0 + 7 * MIN,))      # выдана до правки / проскочила
    p1 = dict(mashina='pakardev', okno='work:remlab-p1', vid='zanyat', minuty=1, last='', z='Z3198-priemka', napravlenie='3', vedN='3')
    for k in range(3):
        rows, err = zhivoj_krug([p1], T0 + (10 + 5 * k) * MIN)
        assert err is None
        assert not [x for x in (rows or []) if x.get('hod')]
        assert pul_vkl(mir) == 'on'
    assert sost(c, 'Z3198-priemka') == 'snyata'
    assert c.execute("SELECT COUNT(*) FROM zadachi WHERE ispolnitel='p1' AND sost='vzyata'").fetchone()[0] == 0


# ───── (6) мерило: повтор пары по проверке старым путём — не петля ─────
def test_merilo_povtor_pary_s_proverkoj_starym_putem_ne_petlya_karantin_bez_otkata(c, mir):
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    Q.priemka_verdikt(c, 'Z3198', 'p1', 'CHANGES', SHA, dict(PUNKTY), prichina='правки', teper=T0 + 9 * MIN)
    r1 = zhurnal_krug(c, 'p1', 'Z3198-priemka', T0 + 10 * MIN)
    assert not [x for x in r1 if x.get('hod')]
    r2 = zhurnal_krug(c, 'p1', 'Z3198-priemka', T0 + 15 * MIN)
    hod = [x['hod'] for x in r2 if x.get('hod')]
    assert hod and '❗' in hod[0] and 'НЕ петля' in hod[0] and 'p1 Z3198-priemka' in hod[0] and 'карантин' in hod[0]
    assert pul_vkl(mir) == 'on'      # пул НЕ выключен
    assert 'ВЫКЛЮЧЕН' not in ' '.join(x['itog'] for x in r2)
    assert 'петель 0' in ' '.join(x['itog'] for x in r2)      # мерило петли не насчитало
    assert json.loads((mir / 'pul-karantin.json').read_text(encoding='utf-8')) == {'p1 Z3198-priemka': T0 + 15 * MIN + 60 * MIN}


def test_merilo_povtor_pary_drugim_oknom_proverka_u_p7_vse_ravno_petlya(c, mir):
    # проверку держит/держала p7, а пару повторили p1 — окна разные: это обычная петля по Z2715 (карантин без пометки «НЕ петля»)
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p7', teper=T0 + 5 * MIN)
    zhurnal_krug(c, 'p1', 'Z3198-priemka', T0 + 10 * MIN)
    r2 = zhurnal_krug(c, 'p1', 'Z3198-priemka', T0 + 15 * MIN)
    hod = [x['hod'] for x in r2 if x.get('hod')]
    assert hod and 'НЕ петля' not in hod[0] and 'выдана повторно' in hod[0]
    assert pul_vkl(mir) == 'on'
    assert Q.karantin_chitat(T0 + 16 * MIN) == {('p1', 'Z3198-priemka')}


def test_merilo_nastoyashchaya_petlya_obychnoj_z_po_prezhnemu(c, mir):
    Q.dobavit(c, 'Z3300', 3, kto='dir', prioritet=1, tekst='задача', teper=T0)
    zhurnal_krug(c, 'p1', 'Z3300', T0 + MIN)
    r2 = zhurnal_krug(c, 'p1', 'Z3300', T0 + 6 * MIN)
    hod = [x['hod'] for x in r2 if x.get('hod')]
    assert hod and 'НЕ петля' not in hod[0] and 'выдана повторно' in hod[0] and 'p1 Z3300' in hod[0]      # Z2715: карантин пары
    assert pul_vkl(mir) == 'on'
    assert Q.karantin_chitat(T0 + 7 * MIN) == {('p1', 'Z3300')}


def test_merilo_staryj_put_ne_otmenyaet_drugie_avarii(c, mir):
    # повтор «по старому пути» + дубль Z двум окнам в том же круге: дубль по-прежнему выключает пул
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    zhurnal_krug(c, 'p1', 'Z3198-priemka', T0 + 10 * MIN)
    rows = [dict(okno='algor work:remlab-p1', z='Z3198-priemka', z_nazn='Z3198-priemka', nazn=True, itog='выдана'),
            dict(okno='algor work:remlab-p2', z='Z3198-priemka', z_nazn='Z3198-priemka', nazn=True, itog='выдана')]
    stroki = [dict(mashina='algor', okno='work:remlab-p1'), dict(mashina='algor', okno='work:remlab-p2')]
    r = PM.krug(rows, stroki, {}, dict(kandidatov=2, gotovyh=1, nazn=2, vkl=True), c, T0 + 15 * MIN, suho=False)
    assert [x for x in r if 'ВЫКЛЮЧЕН' in (x.get('hod') or '')]
    assert pul_vkl(mir) == 'off'


def test_merilo_suho_karantin_ne_pishet(c, mir):
    sdana(c, 'Z3198', 'p20')
    assert Q.vzyat_priemku(c, 'p1', teper=T0 + 5 * MIN)
    zhurnal_krug(c, 'p1', 'Z3198-priemka', T0 + 10 * MIN)
    z2 = PM.zapis_kruga([dict(okno='algor work:remlab-p1', z='Z3198-priemka', z_nazn='Z3198-priemka', nazn=True, itog='выдана')], [dict(mashina='algor', okno='work:remlab-p1')], {},
                        dict(kandidatov=1, gotovyh=1, nazn=1, vkl=True), c, T0 + 15 * MIN, suho=True)
    prich, m = PM.proverka(z2, PM.chitat(T0 + 15 * MIN), c)
    assert prich == [] and m['petel'] == 0 and m['starye_pary']
    r = zhurnal_krug(c, 'p1', 'Z3198-priemka', T0 + 15 * MIN, suho=True)
    assert any('ушла бы в карантин' in x['itog'] for x in r)
    assert not (mir / 'pul-karantin.json').exists()
    assert pul_vkl(mir) == 'on'
