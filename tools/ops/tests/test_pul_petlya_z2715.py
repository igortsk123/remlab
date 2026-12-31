"""Z2715 (директор 18:33; пул выключался из-за петли приёмки 3 раза за день): пара (окно, Z) после вердикта/освобождения этим окном повторно ему не выдаётся —
ОДНО условие `ochered_rabochih.proverivshie_okna` для vzyat, vzyat_z, vzyat_priemku и расчёта пула; при петле пул НЕ выключается: пара — в карантин на 60 мин + ❗ в ХОД.
Пять петель дня (как данные): Z2458 p17, Z2494 p17 («не p17» в тексте), Z2666 r4 (НУЖНА ФИГМА), Z2690 c4 и Z2640 p21 (-priemka после своего вердикта).
Настоящая очередь (SQLite во временной папке), настоящий журнал мерила; живое ~/.local не трогается."""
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
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setenv('PUL_KARANTIN', str(tmp_path / 'pul-karantin.json'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def sdana(c, z, avtor, napr=3, t=T0):
    Q.dobavit(c, z, napr, kto='dir', prioritet=3, tekst='бриф', teper=t - 3600)
    Q.vzyat_z(c, avtor, z, teper=t - 1800)
    Q.sdat(c, z, avtor, 'SHA abc123 · отчёт', teper=t)


def s3_priemka(c, z, napr=3, t=T0):
    """«<Z>-priemka» от обхода (канал s3)."""
    Q.dobavit(c, z + '-priemka', napr, kto='obhod', prioritet=1, tekst=f'[приёмка] {z} v1 · проверить по review-checklist', teper=t)


def stroka_okna(okno_, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=12, last='', z='Z177', napravlenie='3', vedN='3')


def krug_pula(c, stroki, t):
    return VP.vydacha_pula(stroki, VED, {}, '[07:05] c2 → директору: готово\n', lambda m, k, v='': 0, {}, t, suho=False, vkl={'3'}, Q=Q, c=c,
                           konf=R.proverit_konfig({}), resursy=R.razobrat_limity(LIMITY))


def vydano(rows):
    return {r['okno']: r['z'] for r in rows if r['itog'] == 'выдана'}


# ───── петли -priemka после своего вердикта (Z2640 p21, Z2690 c4) ─────
@pytest.mark.parametrize('z,avtor,okno_,itog', [('Z2640', 'p3', 'p21', 'CHANGES'), ('Z2690', 'p5', 'c4', 'PASS')])
def test_posle_svoego_verdikta_para_ne_vydaetsya(c, z, avtor, okno_, itog):
    sdana(c, z, avtor)
    r = Q.vzyat_priemku(c, okno_, teper=T0 + 5 * MIN)
    assert r and r['z'] == z
    Q.priemka_verdikt(c, z, okno_, itog, SHA, dict(PUNKTY), prichina='правки' if itog == 'CHANGES' else '', teper=T0 + 9 * MIN)
    s3_priemka(c, z, t=T0 + 15 * MIN)      # обход завёл задачу s3 с тем же именем
    assert Q.proverivshie_okna(c, z + '-priemka', T0 + 16 * MIN) == {okno_}
    assert Q.vzyat_z(c, okno_, z + '-priemka', teper=T0 + 16 * MIN) is None
    assert Q.vzyat(c, okno_, napr=3, teper=T0 + 16 * MIN) is None
    assert {x['z']: x['sost'] for x in Q.spisok(c)}[z + '-priemka'] == 'gotova'
    drugoe = Q.vzyat_z(c, 'p7', z + '-priemka', teper=T0 + 17 * MIN)      # другому окну — можно
    assert drugoe and drugoe['ispolnitel'] == 'p7'


def test_pul_ne_vydaet_pary_posle_verdikta_a_drugomu_vydaet(c):
    sdana(c, 'Z2640', 'p3')
    Q.vzyat_priemku(c, 'p21', teper=T0 + 5 * MIN)
    Q.priemka_verdikt(c, 'Z2640', 'p21', 'CHANGES', SHA, dict(PUNKTY), prichina='правки', teper=T0 + 9 * MIN)
    s3_priemka(c, 'Z2640', t=T0 + 15 * MIN)
    row = [r for r in VP.otkrytye(c, teper=T0 + 16 * MIN) if r['z'] == 'Z2640-priemka'][0]
    assert 'p21' in row['ne_okno']
    rows = krug_pula(c, [stroka_okna('work:remlab-p21')], T0 + 16 * MIN)
    assert vydano(rows) == {}
    rows = krug_pula(c, [stroka_okna('work:remlab-p21'), stroka_okna('work:remlab-p7')], T0 + 17 * MIN)
    assert vydano(rows).get('algor work:remlab-p7') == 'Z2640-priemka' and 'algor work:remlab-p21' not in vydano(rows)


def test_s5_vzyat_priemku_posle_verdikta_toj_zhe_versii_net(c):
    sdana(c, 'Z2640', 'p3')
    Q.vzyat_priemku(c, 'p21', teper=T0 + 5 * MIN)
    Q.priemka_verdikt(c, 'Z2640', 'p21', 'CHANGES', SHA, dict(PUNKTY), prichina='правки', teper=T0 + 9 * MIN)
    assert Q.vzyat_priemku(c, 'p21', teper=T0 + 10 * MIN) is None      # проверка закрыта вердиктом (и без нового условия): сама эта версия никому не выдаётся
    assert Q.proverivshie_versii(c, 'Z2640', Q._versiya_sdachi(c, 'Z2640')[0]) == {'p21'}      # а общее условие знает окно — по нему пул и s3 не выдают пару


def test_osvobozhdenie_priemki_tozhe_ne_vozvrashchaetsya(c):
    sdana(c, 'Z2640', 'p3')
    s3_priemka(c, 'Z2640', t=T0 + 15 * MIN)
    assert Q.vzyat_z(c, 'p21', 'Z2640-priemka', teper=T0 + 16 * MIN)
    Q.osvobodit(c, 'Z2640-priemka', 'p21', 'не моя', teper=T0 + 17 * MIN)
    assert 'p21' in Q.proverivshie_okna(c, 'Z2640-priemka', T0 + 18 * MIN)
    assert Q.vzyat_z(c, 'p21', 'Z2640-priemka', teper=T0 + 19 * MIN) is None


def test_vozvrat_priemki_na_dorabotku_tomu_zhe_oknu_zakonen(c):
    # sdana самой приёмки НЕ исключает окно: правило s32 (возврат приёмки на доработку тому же окну)
    sdana(c, 'Z2640', 'p3')
    s3_priemka(c, 'Z2640', t=T0 + 15 * MIN)
    assert Q.vzyat_z(c, 'p21', 'Z2640-priemka', teper=T0 + 16 * MIN)
    Q.sdat(c, 'Z2640-priemka', 'p21', 'вердикт CHANGES', teper=T0 + 20 * MIN)
    assert 'p21' not in Q.proverivshie_okna(c, 'Z2640-priemka', T0 + 21 * MIN)


# ───── Z2458/Z2494 p17 («не p17» в тексте, потом освободила) ─────
def test_z2458_z2494_p17_osvobodila_ne_poluchaet_povtorno(c):
    for z in ('Z2458', 'Z2494'):
        Q.dobavit(c, z, 3, kto='r12', prioritet=1, tekst='[приёмщик не автор: не p9, не p2, не p17] приёмка Z1930 v2 (иконка)', teper=T0)
    assert Q.vzyat_z(c, 'p17', 'Z2458', teper=T0 + 10) is None      # «не p17» из текста (Z2469)
    # а без «не p17» в тексте — освободила сама, повторно ей не выдаём (Z2494: «приёмщик не автор» без списка)
    Q.dobavit(c, 'Z2495', 3, kto='r12', prioritet=1, tekst='[приёмщик не автор] приёмка Z1930 v3', teper=T0)
    assert Q.vzyat_z(c, 'p17', 'Z2495', teper=T0 + 20)
    Q.osvobodit(c, 'Z2495', 'p17', 'отказ: я автор правки', teper=T0 + 60)
    assert Q.vzyat_z(c, 'p17', 'Z2495', teper=T0 + 5 * MIN) is None
    rows = krug_pula(c, [stroka_okna('work:remlab-p17')], T0 + 5 * MIN)
    assert vydano(rows) == {}
    rows = krug_pula(c, [stroka_okna('work:remlab-p17'), stroka_okna('work:remlab-p3')], T0 + 6 * MIN)
    assert 'algor work:remlab-p3' in vydano(rows) and 'algor work:remlab-p17' not in vydano(rows)      # p3 получает свою, p17 — ничего (Z2458 «не p17», Z2495 освобождена ею)


# ───── Z2666 r4: НУЖНА ФИГМА, освободила — пул выдал снова ─────
def test_z2666_r4_petlya_idet_v_karantin_60_min(c, mir):
    # обычная Z: общий пул решает расчёт (test_vzyat_petlya), поэтому повтор r4 ловит мерило → карантин пары на 60 мин, пул не выключается
    Q.dobavit(c, 'Z2666', 7, kto='dir', prioritet=1, tekst='НУЖНА ФИГМА · M4 (6:2)', teper=T0)
    zhurnal_krug(c, 'r4', 'Z2666', T0)
    zhurnal_krug(c, 'r4', 'Z2666', T0 + 5 * MIN)
    assert (mir / 'pul.txt').read_text(encoding='utf-8').strip() == 'on'
    assert Q.vzyat_z(c, 'r4', 'Z2666', teper=T0 + 6 * MIN) is None
    assert vydano(krug_pula(c, [stroka_okna('work:remlab-r4')], T0 + 30 * MIN)) == {}
    assert Q.vzyat_z(c, 'r4', 'Z2666', teper=T0 + 5 * MIN + 61 * MIN)      # через 60 мин карантин снят


def test_z2666_poluchaet_c6_posle_r4(c):
    Q.dobavit(c, 'Z2666', 7, kto='dir', prioritet=1, tekst='НУЖНА ФИГМА · M4 (6:2)', teper=T0)
    Q.vzyat_z(c, 'r4', 'Z2666', teper=T0 + 10)
    Q.osvobodit(c, 'Z2666', 'r4', 'НУЖНА ФИГМА', teper=T0 + 60)
    r = Q.vzyat_z(c, 'c6', 'Z2666', teper=T0 + 2 * MIN)
    assert r and r['ispolnitel'] == 'c6'


# ───── карантин вместо выключения пула ─────
def zhurnal_krug(c, okno_, z, t, vozvr=None):
    rows = [dict(okno=f'algor work:remlab-{okno_}', z=z, z_nazn=z, nazn=True, itog='выдана')]
    stroki = [dict(mashina='algor', okno=f'work:remlab-{okno_}')]
    return PM.krug(rows, stroki, {}, dict(kandidatov=1, gotovyh=1, nazn=1, vkl=True), c, t, suho=False)


def test_petlya_kruga_stavit_paru_v_karantin_a_pul_ostaetsya_vklyuchen(c, mir):
    r1 = zhurnal_krug(c, 'p21', 'Z2640-priemka', T0)
    assert not [x for x in r1 if x.get('hod')]
    r2 = zhurnal_krug(c, 'p21', 'Z2640-priemka', T0 + 5 * MIN)      # та же пара повторно — петля
    hod = [x['hod'] for x in r2 if x.get('hod')]
    assert hod and '❗' in hod[0] and 'p21 Z2640-priemka' in hod[0] and 'карантин' in hod[0]      # строка в ХОД
    assert (mir / 'pul.txt').read_text(encoding='utf-8').strip() == 'on'      # пул НЕ выключен
    assert Q.karantin_chitat(T0 + 6 * MIN) == {('p21', 'Z2640-priemka')}
    d = json.loads((mir / 'pul-karantin.json').read_text(encoding='utf-8'))
    assert d == {'p21 Z2640-priemka': T0 + 5 * MIN + 60 * MIN}


def test_karantin_ne_vydaet_ni_v_kruge_ni_v_vzyat_priemku_i_snimaetsya_cherez_60_min(c):
    Q.karantin_dobavit([('p21', 'Z2640-priemka')], T0)
    s3_priemka(c, 'Z2640', t=T0 - 10)
    assert Q.vzyat_z(c, 'p21', 'Z2640-priemka', teper=T0 + 59 * MIN) is None
    assert vydano(krug_pula(c, [stroka_okna('work:remlab-p21')], T0 + 59 * MIN)) == {}
    sdana(c, 'Z2700', 'p3', t=T0 + 30 * MIN)      # s5-строка: тот же карантин через имя «<Z>-priemka»
    Q.karantin_dobavit([('p21', 'Z2700-priemka')], T0 + 31 * MIN)
    assert Q.vzyat_priemku(c, 'p21', teper=T0 + 32 * MIN) is None
    assert Q.karantin_chitat(T0 + 60 * MIN + 1) == {('p21', 'Z2700-priemka')}      # Z2640-priemka истёк ровно через 60 мин
    assert Q.karantin_chitat(T0 + 91 * MIN + 1) == set()
    assert Q.vzyat_z(c, 'p21', 'Z2640-priemka', teper=T0 + 61 * MIN)      # через 60 мин — снова можно


def test_karantin_ne_navsegda_staryj_zapis_vybrasyvaetsya(c, mir):
    Q.karantin_dobavit([('p1', 'Z1')], T0)
    Q.karantin_dobavit([('p2', 'Z2')], T0 + 90 * MIN)
    d = json.loads((mir / 'pul-karantin.json').read_text(encoding='utf-8'))
    assert list(d) == ['p2 Z2']


def test_drugie_avarii_po_prezhnemu_vyklyuchayut_pul(c, mir):
    rows = [dict(okno='algor work:remlab-a1', z='Z1', z_nazn='Z1', nazn=True, itog='выдана'), dict(okno='algor work:remlab-a2', z='Z1', z_nazn='Z1', nazn=True, itog='выдана')]
    stroki = [dict(mashina='algor', okno='work:remlab-a1'), dict(mashina='algor', okno='work:remlab-a2')]
    r = PM.krug(rows, stroki, {}, dict(kandidatov=2, gotovyh=1, nazn=2, vkl=True), c, T0, suho=False)      # дубль: одна Z двум окнам
    assert [x for x in r if 'ВЫКЛЮЧЕН' in (x.get('hod') or '')]
    assert (mir / 'pul.txt').read_text(encoding='utf-8').strip() == 'off'
    assert Q.karantin_chitat(T0 + 1) == set()


def test_petlya_vmeste_s_dublem_vyklyuchaet_pul(c, mir):
    zhurnal_krug(c, 'a1', 'Z1', T0)
    rows = [dict(okno='algor work:remlab-a1', z='Z1', z_nazn='Z1', nazn=True, itog='выдана'), dict(okno='algor work:remlab-a2', z='Z1', z_nazn='Z1', nazn=True, itog='выдана')]
    stroki = [dict(mashina='algor', okno='work:remlab-a1'), dict(mashina='algor', okno='work:remlab-a2')]
    PM.krug(rows, stroki, {}, dict(kandidatov=2, gotovyh=1, nazn=2, vkl=True), c, T0 + 5 * MIN, suho=False)
    assert (mir / 'pul.txt').read_text(encoding='utf-8').strip() == 'off'


def test_suho_karantin_nichego_ne_pishet(c, mir):
    zhurnal_krug(c, 'p21', 'Z2640-priemka', T0)
    rows = [dict(okno='algor work:remlab-p21', z='Z2640-priemka', z_nazn='Z2640-priemka', nazn=True, itog='выдана')]
    r = PM.krug(rows, [dict(mashina='algor', okno='work:remlab-p21')], {}, dict(kandidatov=1, gotovyh=1, nazn=1, vkl=True), c, T0 + 5 * MIN, suho=True)
    assert any('карантин' in x['itog'] for x in r) and not (mir / 'pul-karantin.json').exists()


def test_karantin_ne_zapisalsya_pul_vyklyuchaetsya_kak_ran_she(c, mir, monkeypatch):
    zhurnal_krug(c, 'p21', 'Z2640-priemka', T0)
    monkeypatch.setenv('PUL_KARANTIN', str(mir / 'net-papki' / 'x' / 'k.json'))
    (mir / 'net-papki').write_text('файл, а не папка', encoding='utf-8')
    r = zhurnal_krug(c, 'p21', 'Z2640-priemka', T0 + 5 * MIN)
    assert (mir / 'pul.txt').read_text(encoding='utf-8').strip() == 'off' and any('карантин не записан' in (x.get('hod') or '') for x in r)
