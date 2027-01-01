"""Z2834 (слово директора 19:55): окна с записью в Фигму — ЯВНЫЙ список (okna.yaml figma: да; запасной в коде p3 p5 p13 p14 p16 p19 c5 c6), а не «все pakardev».
p4, p6, p12 помнят слово директора 14:39/14:41 и возвращали «НУЖНА ФИГМА»-задачи (Z2699, Z2799 — петля в 3 освобождения за 5 мин у p12; Z2722, Z2774).
Одна функция решения (R.okno_figma → Q.okno_s_figmoj → Q.dopusk_okna из Z2534) читают пул, vzyat, vzyat_z, vzyat_priemku. Освобождение с причиной «нет записи в Фигму» → окно «без Фигмы» (событие bez_figmy).
Страж «ДУБЛЬ НОМЕРА» (obhod_rabochie.z_dvazhdy): «выдана X» при последующем osvobozhdena X — не дубль (Z2428 19:45–19:47)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402
import raspredelenie_okon as R  # noqa: E402
from test_dopusk_okna_z2534 import HOD_TIHIJ, VED7, _t, c, krug, mir, okno_s, vydano  # noqa: E402,F401  (mir — autouse-фикстура: временная очередь и HOME)

FIGMA_TEKST = 'НУЖНА ФИГМА · залить M7'
SPISOK = ('p3', 'p5', 'p13', 'p14', 'p16', 'p19', 'c5', 'c6')
BEZ = ('p4', 'p6', 'p12')


def figma_z(c, z, napr=3, tekst=FIGMA_TEKST, t=None):
    Q.dobavit(c, z, napr, kto='dir', prioritet=3, tekst=tekst, teper=(t or _t(6, 0)))


def p(imya):
    return okno_s(f'work:remlab-{imya}', n='3')


# ───────────── (1) окно из списка получает Фигма-задачу, p12/p4/p6 — нет ни по vzyat, ни по vzyat_z, ни по пулу ─────────────
def test_zapasnoj_spisok_yavnyj_i_bez_pakardev_celikom():
    assert R.FIGMA_ZAPASNOJ == frozenset(SPISOK)
    for k in SPISOK + ('remlab-p3', 'work:remlab-p13'):
        assert R.okno_figma(k), k
    for k in BEZ + ('p1', 'p2', 'p7', 'p22', 'p9', 'r3', 'c1', 'c7', 'a2', 'remlab-p12'):
        assert not R.okno_figma(k), k


@pytest.mark.parametrize('okno_', BEZ)
def test_okno_bez_figmy_ne_beryot_ni_vzyat_ni_vzyat_z(c, okno_):
    figma_z(c, 'Z700')
    with pytest.raises(Q.FigmaError):
        Q.vzyat_z(c, okno_, 'Z700', teper=_t(7, 0))
    with pytest.raises(Q.FigmaError):      # vzyat: другой работы нет, Фигма-задача окну не положена — явный отказ
        Q.vzyat(c, okno_, napr=3, teper=_t(7, 0))
    assert Q._zadacha(c, 'Z700')['sost'] == 'gotova'


@pytest.mark.parametrize('okno_', SPISOK)
def test_okno_iz_spiska_beryot_figma_zadachu(c, okno_):
    figma_z(c, 'Z700')
    assert Q.vzyat_z(c, okno_, 'Z700', teper=_t(7, 0))['ispolnitel'] == okno_


def test_pul_figma_zadacha_tolko_oknu_iz_spiska(c):
    figma_z(c, 'Z700')
    rows = krug(c, [p('p12'), p('p4'), p('p6')])
    assert not vydano(rows) and Q._zadacha(c, 'Z700')['sost'] == 'gotova'
    rows = krug(c, [p('p12'), p('p3')])
    assert vydano(rows) == {'p3': 'Z700'}


def test_pul_i_vzyat_odno_reshenie_po_vsem_oknam_pakardev(c):
    """Один ответ у dopusk_okna для пула и vzyat по каждому pN: p1…p22 — разрешено только окнам из списка."""
    figma_z(c, 'Z700')
    z = Q._zadacha(c, 'Z700')
    for n in range(1, 23):
        k = f'p{n}'
        ok, kod = Q.dopusk_okna(c, z, k, dict(rezhim='pul', predel=False))
        assert ok == (k in SPISOK), (k, ok, kod)
        assert ok or kod == 'figma', (k, kod)


# ───────────── (2) главный список — okna.yaml figma: да ─────────────
def test_okna_yaml_figma_da_glavnee_zapasnogo(tmp_path, monkeypatch):
    fl = tmp_path / 'okna.yaml'
    fl.write_text('okna:\n  - mashina: pakardev\n    okno: p12\n    rol: rabochij\n    figma: да\n  - mashina: pakardev\n    okno: p3\n    rol: rabochij\n    figma: нет\n'
                  '  - mashina: common\n    okno: c5\n    rol: rabochij\n', encoding='utf-8')
    monkeypatch.setenv('OKNA_YAML_FILE', str(fl))
    assert R.okna_s_figmoj() == frozenset({'p12'})      # поле есть хотя бы у одной записи → список только из них: p3 (нет) и c5 (без поля) — без Фигмы
    assert R.okno_figma('p12') and not R.okno_figma('p3') and not R.okno_figma('c5')
    assert O.okna_yaml(str(fl))[('pakardev', 'p3')] == dict(rol='rabochij', napr='', figma=False)


def test_okna_yaml_bez_polya_figma_zapasnoj_spisok(tmp_path, monkeypatch):
    fl = tmp_path / 'okna.yaml'
    fl.write_text('okna:\n  - mashina: pakardev\n    okno: p12\n    rol: rabochij\n', encoding='utf-8')
    monkeypatch.setenv('OKNA_YAML_FILE', str(fl))
    assert R.okna_s_figmoj() == R.FIGMA_ZAPASNOJ and O.okna_yaml(str(fl))[('pakardev', 'p12')] == dict(rol='rabochij', napr='')
    monkeypatch.setenv('OKNA_YAML_FILE', str(tmp_path / 'net-takogo.yaml'))      # файла нет → запасной
    assert R.okna_s_figmoj() == R.FIGMA_ZAPASNOJ


def test_okna_yaml_bityj_zapasnoj_spisok_bez_isklyucheniya_z3986(c, tmp_path, monkeypatch):
    """Z3986: битый okna.yaml (не UTF-8) и любое исключение чтения → запасной список, без исключения; vzyat/vzyat_z окну не отказывают из-за читалки."""
    fl = tmp_path / 'okna.yaml'
    fl.write_bytes(b'okna:\n  - mashina: pakardev\n    okno: p3\n    \xff\xfe\x80\xc3\x28\n')
    monkeypatch.setenv('OKNA_YAML_FILE', str(fl))
    R._FIGMA_KESH.clear()
    assert R.okna_s_figmoj() == R.FIGMA_ZAPASNOJ and R.okno_figma('p3') and not R.okno_figma('p12')
    monkeypatch.setattr(O, 'okna_yaml', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('список не прочитался')))
    fl.write_text('okna:\n  - mashina: pakardev\n    okno: p3\n', encoding='utf-8')
    R._FIGMA_KESH.clear()
    assert R.okna_s_figmoj() == R.FIGMA_ZAPASNOJ
    Q.dobavit(c, 'Z700', 3, kto='dir', prioritet=3, tekst='обычная', teper=_t(6, 0))
    assert Q.vzyat(c, 'p12', napr=3, teper=_t(7, 0))['z'] == 'Z700'


def test_bez_figmy_srok_schitaetsya_ot_vremeni_vyzova_a_ne_ot_sejchas_z3986(c):
    """Z3986: dopusk_okna передаёт своё время в figma_chuzhoe: окно «без Фигмы» (событие 07:02) через 23 ч по времени вызова — отказ, через 25 ч — уже нет; реальные часы теста не важны."""
    figma_z(c, 'Z2699')
    figma_z(c, 'Z2799')
    Q.vzyat_z(c, 'p3', 'Z2699', teper=_t(7, 0))
    Q.osvobodit(c, 'Z2699', 'p3', 'нет записи в Фигму', teper=_t(7, 2))
    z2799 = Q._zadacha(c, 'Z2799')
    assert Q.dopusk_okna(c, z2799, 'p3', dict(teper=_t(7, 3) + 23 * 3600, rezhim='vzyat_z', predel=False)) == (False, 'figma')
    assert Q.dopusk_okna(c, z2799, 'p3', dict(teper=_t(7, 3) + 25 * 3600, rezhim='vzyat_z', predel=False)) == (True, '')


def test_okna_yaml_menyaetsya_kesh_chitaet_zanovo(tmp_path, monkeypatch):
    fl = tmp_path / 'okna.yaml'
    fl.write_text('okna:\n  - mashina: pakardev\n    okno: p12\n    figma: yes\n', encoding='utf-8')
    monkeypatch.setenv('OKNA_YAML_FILE', str(fl))
    assert R.okno_figma('p12')
    fl.write_text('okna:\n  - mashina: pakardev\n    okno: p12\n    figma: no\n  - mashina: pakardev\n    okno: p5\n    figma: yes\n', encoding='utf-8')
    os.utime(fl, ns=(1, os.stat(fl).st_mtime_ns + 5_000_000_000))
    assert not R.okno_figma('p12') and R.okno_figma('p5')


# ───────────── (3) петля Z2699/Z2799: освободила «нет записи в Фигму» — больше не выдаётся, пул не выключается ─────────────
def test_petlya_p12_z2699_z2799_pul_ne_vyklyuchaetsya(c, mir):
    figma_z(c, 'Z2699')
    figma_z(c, 'Z2799')
    for krug_n in range(3):      # три круга подряд: окну без Фигмы ни одна из двух не выдаётся, пул включён, строка отказа с причиной
        rows = krug(c, [p('p12')], teper=_t(7, 30 + krug_n))
        assert not vydano(rows)
        assert any('Фигма' in r['itog'] for r in rows), rows
        assert (mir / 'pul.txt').read_text(encoding='utf-8').strip() == 'on'
    assert Q._zadacha(c, 'Z2699')['sost'] == 'gotova' and Q._zadacha(c, 'Z2799')['sost'] == 'gotova'


def test_osvobozhdenie_net_zapisi_v_figmu_stavit_okno_bez_figmy(c):
    figma_z(c, 'Z2699')
    figma_z(c, 'Z2799')
    Q.vzyat_z(c, 'p3', 'Z2699', teper=_t(7, 0))
    assert Q.okno_s_figmoj(c, 'p3', _t(7, 1))
    Q.osvobodit(c, 'Z2699', 'p3', 'нет записи в Фигму', teper=_t(7, 2))
    assert Q.bez_figmy(c, 'p3', _t(7, 3)) and not Q.okno_s_figmoj(c, 'p3', _t(7, 3))
    ev = c.execute("SELECT kto, z FROM sobytiya WHERE dejstvie='bez_figmy'").fetchall()
    assert [(e['kto'], e['z']) for e in ev] == [('p3', 'Z2699')]      # событие видно в журнале
    with pytest.raises(Q.FigmaError):      # ни эту Z, ни другую Фигма-задачу окну больше не отдают
        Q.vzyat_z(c, 'p3', 'Z2799', teper=_t(7, 4))
    with pytest.raises(Q.FigmaError):
        Q.vzyat(c, 'p3', napr=3, teper=_t(7, 5))
    assert not vydano(krug(c, [p('p3')], teper=_t(7, 6)))
    assert vydano(krug(c, [p('p5')], teper=_t(7, 7))) == {'p5': 'Z2699'}      # другому окну из списка — выдаётся


def test_bez_figmy_obychnaya_zadacha_vydayotsya_i_srok_24_chasa(c):
    figma_z(c, 'Z2699')
    Q.dobavit(c, 'Z2800', 3, kto='dir', prioritet=5, tekst='обычная', teper=_t(6, 0))
    Q.vzyat_z(c, 'p3', 'Z2699', teper=_t(7, 0))
    Q.osvobodit(c, 'Z2699', 'p3', 'нет записи в Фигму', teper=_t(7, 2))
    assert Q.vzyat_z(c, 'p3', 'Z2800', teper=_t(7, 10))['ispolnitel'] == 'p3'      # без Фигмы — обычные работы берёт
    assert Q.bez_figmy(c, 'p3', _t(7, 3) + 23 * 3600) and not Q.bez_figmy(c, 'p3', _t(7, 3) + 25 * 3600)


@pytest.mark.parametrize('prichina,tekst,sobytie', [
    ('нет записи в Фигму', FIGMA_TEKST, True),
    ('Фигма не подключена', FIGMA_TEKST, True),
    ('окно упало', FIGMA_TEKST, False),      # причина не про Фигму
    ('нет записи в Фигму', 'обычная задача', False),      # задача не Фигма-задача
    ('нет входа на стенд', FIGMA_TEKST, False),
])
def test_sobytie_bez_figmy_tolko_po_prichine_i_figma_zadache(c, prichina, tekst, sobytie):
    Q.dobavit(c, 'Z800', 3, kto='dir', prioritet=3, tekst=tekst, teper=_t(6, 0))
    Q.vzyat_z(c, 'p3', 'Z800', teper=_t(7, 0))
    Q.osvobodit(c, 'Z800', 'p3', prichina, teper=_t(7, 5))
    assert Q.bez_figmy(c, 'p3', _t(7, 6)) is sobytie


def test_priemka_s5_figma_osnovy_bez_figmy_ne_vydaetsya(c):
    figma_z(c, 'Z900', napr=3)
    Q.vzyat_z(c, 'p5', 'Z900', teper=_t(6, 10))
    Q.sdat(c, 'Z900', 'p5', 'SHA abc', teper=_t(6, 20))
    row = next(r for r in __import__('vydacha_pula').otkrytye(c, pvkl={'all'}) if r['z'] == 'Z900-priemka')
    assert Q.dopusk_okna(c, row, 'p12', dict(rezhim='pul', predel=False)) == (False, 'figma')
    assert Q.dopusk_okna(c, row, 'p3', dict(rezhim='pul', predel=False))[0] is True


# ───────────── (4) страж «ДУБЛЬ НОМЕРА»: выдана X → osvobozhdena X → взяла другая — не дубль ─────────────
HOD_P12 = '[07:05] ВЫДАЧА p12 Z900\n'
HOD = {'p12': '3', 'p3': '3'}


@pytest.mark.parametrize('prichina,ozhid', [
    ('нет записи в Фигму', True),
    ('Фигма не подключена', True),
    ('нет Фигмы', True),
    ('не могу писать в Фигму', True),
    ('нет доступа к Фигме', True),
    ('нельзя писать в Фигму', True),
    ('Фигма недоступна', True),
    ('коннектор Фигмы не подключён', True),
    ('жду: Фигма, запись M9c — снимки ещё на cpu1', False),
    ('жду: снимки для Фигмы, нет места на cpu1', False),
    ('сделала запись в Фигму, жду приёмки', False),
    ('жду: ответ директора по Фигме (без ответа не продолжаю)', False),
    ('простой с задачей: Фигма M7, окно без шага 30 мин', False),
    ('передаю другому окну: Фигма, нет времени', False),
    ('нет места на диске', False),
])
def test_net_figmy_re_tolko_otsutstvie_zapisi(prichina, ozhid):
    assert bool(Q.NET_FIGMY_RE.search(prichina)) is ozhid


@pytest.mark.parametrize('prichina,zhdet', [
    ('снимки для Фигмы, нет места на cpu1', True),
    ('сделала запись в Фигму, жду приёмки', True),
    ('жду: Фигма, запись M9c — снимки ещё на cpu1', False),
])
def test_neitralnaya_prichina_pro_figmu_ne_stavit_bez_figmy(c, prichina, zhdet):
    """и osvobodit с «жду: …», и zhdet (= osvobodit zhdet=True): окно не получает bez_figmy на 24 ч."""
    figma_z(c, 'Z700')
    Q.vzyat_z(c, 'p3', 'Z700', teper=_t(7, 0))
    Q.osvobodit(c, 'Z700', 'p3', prichina, teper=_t(7, 5), zhdet=zhdet)
    assert not Q.bez_figmy(c, 'p3', _t(7, 6))
    assert not c.execute("SELECT 1 FROM sobytiya WHERE dejstvie='bez_figmy'").fetchall()


def test_staroe_zhdet_pro_figmu_pri_avtoosvobozhdenii_ne_stavit_bez_figmy(c):
    """окно сказало zhdet «Фигма M9c, жду снимки», обход освободил «простой с задачей»: прежнее ожидание едет в причину, но «без Фигмы» не ставится."""
    figma_z(c, 'Z700')
    Q.vzyat_z(c, 'p3', 'Z700', teper=_t(7, 0))
    c.execute("UPDATE zadachi SET zhdet_prichina=? WHERE z=?", ('Фигма M9c, жду снимки с cpu1', 'Z700'))
    Q.osvobodit(c, 'Z700', 'obhod', 'простой с задачей', teper=_t(8, 0))
    assert not Q.bez_figmy(c, 'p3', _t(8, 1))


def test_osvobozhdenie_do_stroki_vydachi_ne_spasaet_realnyj_dubl(c):
    """p12 освободила Z900 в 06:50, в 07:05 Z снова выдана p12 (строка ХОД), а взяла и сдала её p3: настоящий дубль — событие 06:50 строки 07:05 не «спасает»."""
    Q.dobavit(c, 'Z900', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(6, 0))
    Q.vzyat_z(c, 'p12', 'Z900', teper=_t(6, 40))
    Q.osvobodit(c, 'Z900', 'p12', 'передаю', teper=_t(6, 50))
    Q.vzyat_z(c, 'p3', 'Z900', teper=_t(7, 1))
    Q.sdat(c, 'Z900', 'p3', 'SHA abc', teper=_t(7, 10))
    itog = O.z_dvazhdy(HOD_P12, VED7, HOD, _t(7, 30), Q, c)
    assert len(itog) == 1 and itog[0][0] == 'z-dvazhdy p12 Z900'


def test_osvobozhdenie_v_minutu_stroki_vydachi_spasaet(c):
    """освобождение в ту же минуту, что строка ХОД «ВЫДАЧА p12» (07:05), — после неё: не дубль."""
    Q.dobavit(c, 'Z900', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(6, 0))
    Q.vzyat_z(c, 'p12', 'Z900', teper=_t(7, 5))
    Q.osvobodit(c, 'Z900', 'p12', 'передаю', teper=_t(7, 5) + 30)
    Q.vzyat_z(c, 'p3', 'Z900', teper=_t(7, 12))
    assert O.z_dvazhdy(HOD_P12, VED7, HOD, _t(7, 30), Q, c) == []


def _dubl(c, hod_tekst=HOD_P12, minuta=30):
    return O.z_dvazhdy(hod_tekst, VED7, HOD, _t(7, minuta), Q, c)


def test_vydana_p12_osvobodila_p12_vzyala_p3_ne_dubl(c):
    Q.dobavit(c, 'Z900', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(6, 0))
    Q.vzyat_z(c, 'p12', 'Z900', teper=_t(7, 5))
    Q.osvobodit(c, 'Z900', 'p12', 'нет записи в Фигму', teper=_t(7, 8))
    Q.vzyat_z(c, 'p3', 'Z900', teper=_t(7, 12))
    assert _dubl(c) == []


def test_vydana_p12_a_p3_sdala_bez_osvobozhdeniya_dubl(c):
    Q.dobavit(c, 'Z900', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(6, 0))
    Q.vzyat_z(c, 'p3', 'Z900', teper=_t(7, 1))
    Q.sdat(c, 'Z900', 'p3', 'SHA abc', teper=_t(7, 10))
    itog = _dubl(c)
    assert len(itog) == 1 and itog[0][0] == 'z-dvazhdy p12 Z900' and 'ДУБЛЬ НОМЕРА Z900' in itog[0][1]


def test_osvobodil_vedushchij_byla_u_p12_ne_dubl(c):
    Q.dobavit(c, 'Z900', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(6, 0))
    Q.vzyat_z(c, 'p12', 'Z900', teper=_t(7, 5))
    Q.osvobodit(c, 'Z900', 'c1', 'окно стоит', teper=_t(7, 8))      # освободил ведущий: «была у p12; …»
    Q.vzyat_z(c, 'p3', 'Z900', teper=_t(7, 12))
    assert _dubl(c) == []


def test_osvobozhdenie_staroe_vne_chasa_ne_spasaet_ot_dubl(c):
    Q.dobavit(c, 'Z900', 3, kto='dir', prioritet=3, tekst='бриф', teper=_t(3, 0))
    Q.vzyat_z(c, 'p12', 'Z900', teper=_t(3, 5))
    Q.osvobodit(c, 'Z900', 'p12', 'передаю', teper=_t(3, 8))      # три часа назад — к строке ХОД за час не относится
    Q.vzyat_z(c, 'p3', 'Z900', teper=_t(7, 1))
    Q.sdat(c, 'Z900', 'p3', 'SHA abc', teper=_t(7, 10))
    assert len(_dubl(c)) == 1
