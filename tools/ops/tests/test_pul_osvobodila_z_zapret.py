"""Z3365 (слово директора 21:58, пул был выключен с 21:50): окну не выдавать Z, которую оно само освободило за последние 60 мин (OSVOB_ZAPRET_MIN, конфиг пула — osvob_zapret_min).
Петля 31.12: p18 отпустила Z3201 в 21:46, круг пула 21:50 выдал её той же p18, 14 окон стояли 5–10 мин. ОДНО условие — `ochered_rabochih.dopusk_okna` (код 'sama') для vzyat и расчёта пула;
ручная выдача (vzyat_z без метки пула) — предупреждение, а не отказ. Настоящая очередь (SQLite во временной папке), настоящий круг пула; живое ~/.local не трогается."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 1_800_000_000      # 21:46 — p18 освободила Z3201
MIN = 60
VED = {'3': ('common', 'common:remlab-c2'), '5': ('router', 'рабочие:r12')}
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
P18, P7 = 'work:remlab-p18', 'work:remlab-p7'


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setenv('PUL_KARANTIN', str(tmp_path / 'pul-karantin.json'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (R.proverit_konfig({}), ''))      # osvob_zapret_min — по умолчанию (60); живой конфиг не читается
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    return tmp_path


@pytest.fixture
def c():
    return Q.otkryt()


def osvobodila(c, z='Z3201', okno_='p18', napr=3, prior=1):
    """Z в очереди; окно взяло её (вручную) и в T0 само освободило."""
    Q.dobavit(c, z, napr, kto='dir', prioritet=prior, tekst='бриф', teper=T0 - 3600)
    assert Q.vzyat_z(c, okno_, z, teper=T0 - 600)
    Q.osvobodit(c, z, okno_, 'не моя', teper=T0)


def stroka_okna(okno_, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=12, last='', z='Z177', napravlenie='3', vedN='3')


def krug_pula(c, stroki, t, konf=None):
    return VP.vydacha_pula(stroki, VED, {}, '[07:05] c2 → директору: готово\n', lambda m, k, v='': 0, {}, t, suho=False, vkl={'3'}, Q=Q, c=c,
                           konf=konf or R.proverit_konfig({}), resursy=R.razobrat_limity(LIMITY))


def vydano(rows):
    return {r['okno']: r['z'] for r in rows if r['itog'] == 'выдана'}


# ───── 1. сам случай 31.12: p18 → Z3201 ─────
def test_krug_ne_vydaet_z_osvobodivshemu_oknu_a_drugomu_vydaet(c):
    osvobodila(c)
    rows = krug_pula(c, [stroka_okna(P18), stroka_okna(P7)], T0 + 4 * MIN)      # круг 21:50
    assert vydano(rows) == {'algor ' + P7: 'Z3201'}
    prich = [r['itog'] for r in rows if r['okno'] == 'algor ' + P18]
    assert any('Z3201 освобождена этим окном 4 мин назад — другому окну' in x for x in prich), prich      # причина — в журнале круга
    assert {x['z']: x['sost'] for x in Q.spisok(c)}['Z3201'] == 'vzyata'


def test_cherez_61_min_vydaetsya_i_etomu_oknu(c):
    osvobodila(c)
    assert vydano(krug_pula(c, [stroka_okna(P18)], T0 + 59 * MIN)) == {}      # внутри срока — нет
    assert Q.osvob_nazad(c, 'Z3201', 'p18', T0 + 60 * MIN) == 60      # граница: ровно 60 мин — ещё нельзя (как было у vzyat до Z3365)
    assert Q.osvob_nazad(c, 'Z3201', 'p18', T0 + 60 * MIN + 1) is None
    assert vydano(krug_pula(c, [stroka_okna(P18)], T0 + 61 * MIN)) == {'algor ' + P18: 'Z3201'}      # после — любому, в том числе этому


def test_edinstvennyj_kandidat_zadacha_ostaetsya_gotovoj_pul_ne_vyklyuchaetsya(c, mir):
    osvobodila(c)
    for k in range(4):
        rows = krug_pula(c, [stroka_okna(P18)], T0 + (3 + 5 * k) * MIN)
        assert vydano(rows) == {}
        assert not [x for x in rows if x.get('hod')]      # мерило петли не видит: ❗ нет
        assert (mir / 'pul.txt').read_text(encoding='utf-8').strip() == 'on'      # пул не выключен
    assert {x['z']: x['sost'] for x in Q.spisok(c)}['Z3201'] == 'gotova'


def test_zapret_tolko_na_paru_okno_z(c):
    osvobodila(c)
    Q.dobavit(c, 'Z3202', 3, kto='dir', prioritet=2, tekst='бриф', teper=T0)
    rows = krug_pula(c, [stroka_okna(P18)], T0 + 4 * MIN)
    assert vydano(rows) == {'algor ' + P18: 'Z3202'}      # другую Z окну выдаём, запрещена только пара (p18, Z3201)
    r = Q.vzyat(c, 'p7', napr=3, teper=T0 + 5 * MIN)      # другое окно сразу берёт освобождённую
    assert r and r['z'] == 'Z3201'


def test_vzyat_samim_oknom_tozhe_ne_beret(c):
    osvobodila(c)
    assert Q.vzyat(c, 'p18', napr=3, teper=T0 + 5 * MIN) is None      # одно условие с пулом (раньше vzyat считал своё)
    assert Q.dopusk_okna(c, dict(Q._zadacha(c, 'Z3201')), 'p18', dict(rezhim='vzyat', teper=T0 + 5 * MIN, predel=False)) == (False, 'sama')
    assert Q.dopusk_okna(c, dict(Q._zadacha(c, 'Z3201')), 'p7', dict(rezhim='vzyat', teper=T0 + 5 * MIN, predel=False)) == (True, '')


# ───── 2. «жду» — не освобождение; чужое освобождение — не вина окна ─────
def test_osvobozhdenie_zhdet_ne_zapreshchaet(c):
    Q.dobavit(c, 'Z3201', 3, kto='dir', prioritet=1, tekst='бриф', teper=T0 - 3600)
    assert Q.vzyat_z(c, 'p18', 'Z3201', teper=T0 - 600)
    Q.osvobodit(c, 'Z3201', 'p18', 'слово владельца', teper=T0, zhdet=True)      # osvobodit --zhdet: задача осталась у окна в ожидании
    assert Q.osvob_nazad(c, 'Z3201', 'p18', T0 + 3 * MIN) is None
    Q.razbudit(c, 'Z3201', 'dir', 'слово пришло', teper=T0 + 2 * MIN)
    assert vydano(krug_pula(c, [stroka_okna(P18)], T0 + 4 * MIN)) == {'algor ' + P18: 'Z3201'}


def test_zhdet_okna_ne_osvobozhdenie(c):
    Q.dobavit(c, 'Z3201', 3, kto='dir', prioritet=1, tekst='бриф', teper=T0 - 3600)
    assert Q.vzyat_z(c, 'p18', 'Z3201', teper=T0 - 600)
    Q.zhdet(c, 'Z3201', 'p18', 'жду Azure', teper=T0)
    assert Q.osvob_nazad(c, 'Z3201', 'p18', T0 + 3 * MIN) is None
    assert {x['z']: x['sost'] for x in Q.spisok(c)}['Z3201'] == 'vzyata'


def test_osvobodil_direktor_okno_ne_vinovato(c):
    Q.dobavit(c, 'Z3201', 3, kto='dir', prioritet=1, tekst='бриф', teper=T0 - 3600)
    assert Q.vzyat_z(c, 'p18', 'Z3201', teper=T0 - 600)
    Q.osvobodit(c, 'Z3201', 'obhod', 'окно упало', teper=T0)      # забрал обход/директор — kto не окно
    assert Q.osvob_nazad(c, 'Z3201', 'p18', T0 + 3 * MIN) is None
    assert vydano(krug_pula(c, [stroka_okna(P18)], T0 + 4 * MIN)) == {'algor ' + P18: 'Z3201'}


# ───── 3. ручная выдача — предупреждение, не отказ; пулу — отказ ─────
def test_ruchnaya_vydacha_ne_blokiruetsya_preduprezhdenie(c):
    osvobodila(c)
    r = Q.vzyat_z(c, 'p18', 'Z3201', teper=T0 + 5 * MIN)      # директор/ведущий закрепляет вручную (метки пула нет)
    assert r and r['ispolnitel'] == 'p18'
    assert 'освобождена этим окном 5 мин назад' in r['preduprezhdenie']


def test_vydacha_s_metkoj_pula_otkaz(c):
    osvobodila(c)
    assert Q.vzyat_z(c, 'p18', 'Z3201', teper=T0 + 5 * MIN, metka=Q.METKA_VYDACHA) is None
    assert {x['z']: x['sost'] for x in Q.spisok(c)}['Z3201'] == 'gotova'


# ───── 4. срок и конфиг ─────
def test_konfig_osvob_zapret_min(c, monkeypatch):
    assert R.proverit_konfig({})['osvob_zapret_min'] == 60
    assert R.proverit_konfig({'osvob_zapret_min': 10})['osvob_zapret_min'] == 10
    for plokho in (-1, 'x', True, 100000):
        with pytest.raises(ValueError):
            R.proverit_konfig({'osvob_zapret_min': plokho})
    osvobodila(c)
    k10 = R.proverit_konfig({'osvob_zapret_min': 10})
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (k10, ''))      # живой конфиг один: его читают и расчёт пула, и vzyat_z при закреплении
    assert vydano(krug_pula(c, [stroka_okna(P18)], T0 + 9 * MIN, konf=k10)) == {}
    assert vydano(krug_pula(c, [stroka_okna(P18)], T0 + 11 * MIN, konf=k10)) == {'algor ' + P18: 'Z3201'}


def test_srok_nul_zapret_vyklyuchen(c, monkeypatch):
    osvobodila(c)
    k0 = R.proverit_konfig({'osvob_zapret_min': 0})
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (k0, ''))
    assert vydano(krug_pula(c, [stroka_okna(P18)], T0 + 2 * MIN, konf=k0)) == {'algor ' + P18: 'Z3201'}


def test_vzyat_chitaet_srok_iz_konfiga(c, monkeypatch):
    osvobodila(c)
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (R.proverit_konfig({'osvob_zapret_min': 3}), ''))
    assert Q.vzyat(c, 'p18', napr=3, teper=T0 + 2 * MIN) is None
    r = Q.vzyat(c, 'p18', napr=3, teper=T0 + 4 * MIN)
    assert r and r['z'] == 'Z3201'
