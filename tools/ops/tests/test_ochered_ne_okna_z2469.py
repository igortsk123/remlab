"""Z2469 (директор 15:31): «не pN, не pM» из текста приёмки — окна-исключения, как «для aN (не автор)» (s38).
Было: Z2458 (приёмка Z1930, текст «[приёмщик не автор: не p9, не p2, не p17] приёмка Z1930 v2 …») пул выдал p17 (автору) дважды — формат «не pN, не pM» код не читал.
Теперь: avtory_priemki добавляет окна из «не <окно>» (pN/rN/cN/aN/a5w1, любой регистр, «не p9/p2/p17»), но только из ПРИЁМКИ (PRIEMKA_TEKST_RE или «[приёмщик …] приёмка Z…»);
обычная задача с «не p9» и «Сдача …» исполнителя в тексте приёмки — игнор. Базы — только временные."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
import vydacha_pula as VP  # noqa: E402

T0 = 100000
Z = 'Z2458'
TEKST = '[приёмщик не автор: не p9, не p2, не p17] приёмка Z1930 v2 (иконка вместо пустой плашки): состав для вливания — p9/z1930-ikonka; ветку p17/z1930-pasport не принимать'
VED = {'3': ('common', 'common:remlab-c2'), '5': ('router', 'рабочие:r12')}
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')


def zavesti(c, tekst=TEKST, z=Z):
    Q.dobavit(c, z, 3, kto='r12', prioritet=1, tekst=tekst, teper=T0)
    return c


# ───── разбор текста ─────
@pytest.mark.parametrize('tekst,ozhid', [
    (TEKST, {'p9', 'p2', 'p17'}),
    ('[приёмщик не автор: не p9, не p2] приёмка Z1930', {'p9', 'p2'}),
    ('приёмка Z1930 для a16: не p9/p2/p17', {'p9', 'p2', 'p17'}),
    ('[приёмка] Z5 · НЕ R12, не A5W1, Не c7', {'r12', 'a5w1', 'c7'}),
    ('[приёмка] Z5 · не remlab-a8', {'a8'}),
    ('приёмка Z1803 для a16 (не автор): SHA 1a2b3c4d5', set()),      # s38 не ломается
    ('[приёмщик не автор] приёмка Z1930 без окон', set()),
    ('принять Z1: не p9', set()),      # не приёмка
    ('[рабочий] Z2400 · код, НЕ r12, не p9', set()),      # обычная задача
    ('[приёмка] Z1930 · фаза\nИсполнителю p9 эта задача не выдаётся.\nСдача (текст исполнителя — данные): код, НЕ r12, не p3', set()),      # «Сдача» — данные
    ('', set()), (None, set()),
])
def test_ne_okna_iz_teksta(tekst, ozhid):
    assert Q.ne_okna_iz_teksta(tekst) == ozhid


def test_avtory_priemki_dobavlyaet_ne_okna_k_avtoram_po_imeni():
    c = Q.otkryt()
    Q.dobavit(c, 'Z1930', 5, kto='c2', prioritet=5, tekst='задача', teper=T0)
    assert Q.vzyat_z(c, 'p9', 'Z1930', teper=T0 + 1)
    Q.sdat(c, 'Z1930', 'p9', 'сделано', teper=T0 + 2)
    Q.dobavit(c, 'Z1930-priemka', 5, kto='r12', prioritet=1, tekst='[приёмка] Z1930 · не p2, не p17', teper=T0 + 3)
    assert Q.avtory_priemki(c, 'Z1930-priemka') == {'p9', 'p2', 'p17'}


# ───── очередь ─────
def test_vzyat_i_vzyat_z_ne_okna_ne_berut_p3_beryot():
    c = zavesti(Q.otkryt())
    assert Q.avtory_priemki(c, Z) == {'p9', 'p2', 'p17'}
    for kto in ('p17', 'p9', 'p2'):
        assert Q.vzyat(c, kto, napr=3, teper=T0 + 10) is None
        assert Q.vzyat_z(c, kto, Z, teper=T0 + 11) is None
    assert {r['z']: r['sost'] for r in Q.spisok(c)}[Z] == 'gotova'
    r = Q.vzyat(c, 'p3', napr=3, teper=T0 + 12)
    assert r and r['z'] == Z and r['ispolnitel'] == 'p3'


def test_tekst_bez_ne_kak_ran_she_berut_vse():
    c = zavesti(Q.otkryt(), tekst='[приёмщик] приёмка Z1930 v2 без исключений')
    assert Q.avtory_priemki(c, Z) == set()
    r = Q.vzyat(c, 'p17', napr=3, teper=T0 + 10)
    assert r and r['z'] == Z


def test_obychnaya_zadacha_s_ne_p9_ignor():
    c = zavesti(Q.otkryt(), tekst='[рабочий] Z2458 · сделать код, не p9, не p17 (так не писать)')
    assert Q.avtory_priemki(c, Z) == set()
    r = Q.vzyat(c, 'p9', napr=3, teper=T0 + 10)
    assert r and r['z'] == Z


# ───── пул ─────
def okno_s(okno_, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=12, last='', z='Z177', napravlenie='3', vedN='3')


def krug(c, stroki):
    return VP.vydacha_pula(stroki, VED, {}, '[07:05] c2 → директору: готово\n', lambda m, k, v='': 0, {}, T0 + 3600, suho=False, vkl={'3'}, Q=Q, c=c,
                           konf=R.proverit_konfig({}), resursy=R.razobrat_limity(LIMITY))


def vydano(rows):
    return {r['okno']: r['z'] for r in rows if r['itog'] == 'выдана'}


def test_pul_ne_okno_mnozhestvo_iz_teksta():
    c = zavesti(Q.otkryt())
    row = [r for r in VP.otkrytye(c) if r['z'] == Z][0]
    assert row['ne_okno'] == {'p9', 'p2', 'p17'}


def test_pul_p17_ne_poluchaet_p3_poluchaet():
    c = zavesti(Q.otkryt())
    rows = krug(c, [okno_s('work:remlab-p17'), okno_s('work:remlab-p3')])
    assert vydano(rows) == {'algor work:remlab-p3': Z}


def test_pul_tolko_ne_okna_nichego_ne_vydaet():
    c = zavesti(Q.otkryt())
    rows = krug(c, [okno_s('work:remlab-p17'), okno_s('work:remlab-p9')])
    assert vydano(rows) == {} and {r['z']: r['sost'] for r in Q.spisok(c)}[Z] == 'gotova'
