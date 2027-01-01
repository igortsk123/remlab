"""Z3913 (p15, напр. 1): пул выключался сам дважды за утро (06:55 и 07:31, «два круга подряд без выдач при свободных окнах и назначенной работе»):
он назначал задачу окнам на пределе взятых (предел 3; r4 держит 5) — vzyat_z отказывал «у окна уже N взятых», круг считался кругом без выдач.
Теперь: (1) расчёт пула не назначает окну на пределе (тот же счёт, что в отказе vzyat_z); (2) назначение, не выданное из-за состояния окна (предел взятых, «не готово к вводу»), в «круг без выдач» не идёт (поле круга nevina);
настоящий сбой (прочий отказ очереди, окно не ответило) по-прежнему выключает пул. Настоящая очередь (SQLite во временной папке) и настоящий журнал; подставные — ssh/tmux и время."""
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

VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
HOD_TIHIJ = '[07:05] c2 → директору: готово\n'
LIMITY = 'algor    10 %, сброс 6 января · данные 30 среда, 11:13 | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\ncommon   10 %, сброс 6 января | рабочих окон 5, в ходе 0 | ОЗУ своб 3 ГБ\n'
KONF = R.proverit_konfig({})
A = lambda i: f'work:remlab-a{i}'  # noqa: E731


def _t(chas, minuta):
    import datetime as _dt
    from zoneinfo import ZoneInfo
    return _dt.datetime(2026, 12, 31, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


@pytest.fixture(autouse=True)
def mir(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.setenv('ZALIVKA_ZAMOK', str(tmp_path / 'zalivka.lock'))
    monkeypatch.setenv('PUL_ZHURNAL', str(tmp_path / 'pul-zhurnal.jsonl'))
    monkeypatch.setattr(R, 'VKL', str(tmp_path / 'pul.txt'))
    monkeypatch.setattr(O, 'VYDACHA_VKL', str(tmp_path / 'napr.txt'))
    monkeypatch.setattr(R, 'chitat_konfig', lambda put=None: (KONF, ''))
    (tmp_path / 'pul.txt').write_text('on\n', encoding='utf-8')
    (tmp_path / 'napr.txt').write_text('3\n', encoding='utf-8')
    return tmp_path


def okno_s(okno_, n='3', mins=12, mashina='algor'):
    return dict(mashina=mashina, okno=okno_, vid='prostoj', minuty=mins, last='', z='Z177', napravlenie=n, vedN=n)


def obh(stroki, teper=None, rc=0):
    zv = lambda m, k, v='': (0, LIMITY)  # noqa: E731
    zp = lambda m, k, v='': rc  # noqa: E731
    return VP.vydacha_pula_obhoda(stroki, VED7, {}, HOD_TIHIJ, zp, zv, {}, teper or _t(3, 40))


def dobavit(c, z, napr=3):
    Q.dobavit(c, z, napr, kto='c2', prioritet=5, tekst=f'задача {z}')


def na_predele(c, okno, n=None):
    """Окно держит n (по умолчанию — предел) взятых «жду»: как a1/r4 утром 31.12."""
    for i in range(Q.VZYATO_PREDEL_OKNA if n is None else n):
        z = f'Z61{i}{okno}'
        Q.dobavit(c, z, 5, kto='dir', prioritet=3, teper=_t(3, 0))      # чужое направление: взятые своего направления уменьшают его «нужно окон» (потребность), расчёт тогда ничего не назначает и предел не проверялся бы
        Q.vzyat_z(c, okno, z, teper=_t(3, 5))
        Q.zhdet(c, z, okno, 'нужен ответ коллеги', teper=_t(3, 6))


def zhurnal(mir):
    p = mir / 'pul-zhurnal.jsonl'
    return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


def pul(mir):
    return (mir / 'pul.txt').read_text(encoding='utf-8').strip()


def oshibka(e):
    def f(*a, **k):
        raise e
    return f


def zap0(**kw):
    d = dict(t=1000, okon=2, s_rez=2, kand=2, gotovyh=2, nazn=1, vkl=True, vydano=0, dubli=[], ved=[], vtoraya=[], pary=[])
    d.update(kw)
    return d


def bez_vydach(prich):
    return [x for x in prich if 'два круга подряд без выдач' in x]


# ───────────── (1) отбор окон: на пределе — не назначаем ─────────────
def test_okno_na_predele_ne_popadaet_v_naznacheniya(mir):
    c = Q.otkryt()
    na_predele(c, 'a1')
    dobavit(c, 'Z400')
    rows, osh = obh([okno_s(A(1))])
    assert osh is None
    z = zhurnal(mir)
    assert len(z) == 1 and z[0]['nazn'] == 0 and z[0]['vydano'] == 0 and z[0]['nevina'] == 0
    assert Q._zadacha(c, 'Z400')['sost'] == 'gotova'      # задача не взята окном на пределе


def test_svobodnoe_okno_poluchaet_a_okno_na_predele_net(mir):
    c = Q.otkryt()
    na_predele(c, 'a1')
    dobavit(c, 'Z400')
    dobavit(c, 'Z401')
    rows, _ = obh([okno_s(A(1)), okno_s(A(3))])
    z = zhurnal(mir)[0]
    assert z['vydano'] == 1 and len(z['pary']) == 1 and z['pary'][0].startswith('algor ' + A(3) + ' '), z['pary']
    assert not any(r['okno'] == 'algor ' + A(1) and r['itog'] == 'выдана' for r in rows)


def test_okno_chut_nizhe_predela_poluchaet(mir):
    c = Q.otkryt()
    na_predele(c, 'a1', n=Q.VZYATO_PREDEL_OKNA - 1)
    dobavit(c, 'Z400')
    rows, _ = obh([okno_s(A(1))])
    z = zhurnal(mir)[0]
    assert z['nazn'] == 1 and z['vydano'] == 1 and z['pary'] == ['algor ' + A(1) + ' Z400']


def test_dva_kruga_s_oknami_na_predele_ne_vyklyuchayut_pul(mir):
    c = Q.otkryt()
    na_predele(c, 'a1')
    dobavit(c, 'Z400')
    obh([okno_s(A(1))], teper=_t(3, 40))
    obh([okno_s(A(1))], teper=_t(3, 50))
    assert pul(mir) == 'on' and len(zhurnal(mir)) == 2


# ───────────── (2) мерило: не по вине пула — не «круг без выдач» ─────────────
def test_predel_v_gonke_dva_kruga_ne_vyklyuchayut_pul(mir, monkeypatch):      # окно дошло до предела между расчётом и vzyat_z
    c = Q.otkryt()
    dobavit(c, 'Z400')
    monkeypatch.setattr(Q, 'vzyat_z', oshibka(Q.PredelVzyatyhError('a1: у окна уже 3 взятых (из них ждут 3), предел 3 — сдай, освободи (osvobodit) или верни лишние')))
    obh([okno_s(A(1))], teper=_t(3, 40))
    obh([okno_s(A(1))], teper=_t(3, 50))
    z = zhurnal(mir)
    assert [x['nazn'] for x in z] == [1, 1] and [x['nevina'] for x in z] == [1, 1] and [x['vydano'] for x in z] == [0, 0]
    assert pul(mir) == 'on'


def test_nastoyashchij_otkaz_ocheredi_po_prezhnemu_vyklyuchaet_pul(mir, monkeypatch):      # контроль: прочий отказ (не предел) — два круга без выдач → откат
    c = Q.otkryt()
    dobavit(c, 'Z400')
    monkeypatch.setattr(Q, 'vzyat_z', oshibka(Q.OcheredError('a1: для a9')))
    obh([okno_s(A(1))], teper=_t(3, 40))
    rows, _ = obh([okno_s(A(1))], teper=_t(3, 50))
    assert [x['nevina'] for x in zhurnal(mir)[:2]] == [0, 0]
    assert pul(mir) == 'off' and any('ПУЛ ВЫКЛЮЧЕН САМ' in r['itog'] for r in rows)


def test_ne_gotovo_k_vvodu_dva_kruga_ne_vyklyuchayut_pul(mir):
    c = Q.otkryt()
    dobavit(c, 'Z400')
    obh([okno_s(A(1))], teper=_t(3, 40), rc=5)
    obh([okno_s(A(1))], teper=_t(3, 50), rc=5)
    z = zhurnal(mir)
    assert [x['nazn'] for x in z] == [1, 1] and [x['nevina'] for x in z] == [1, 1] and [x['vydano'] for x in z] == [0, 0]
    assert pul(mir) == 'on'
    assert Q._zadacha(c, 'Z400')['sost'] == 'gotova'      # задача вернулась в готовые


def test_drugaya_oshibka_dostavki_po_prezhnemu_vyklyuchaet_pul(mir):      # контроль: код 1 (не 5) — настоящая недоставка
    c = Q.otkryt()
    dobavit(c, 'Z400')
    obh([okno_s(A(1))], teper=_t(3, 40), rc=1)
    rows, _ = obh([okno_s(A(1))], teper=_t(3, 50), rc=1)
    assert [x['nevina'] for x in zhurnal(mir)[:2]] == [0, 0]
    assert pul(mir) == 'off' and any('ПУЛ ВЫКЛЮЧЕН САМ' in r['itog'] for r in rows)


def test_smeshannyj_krug_nastoyashchij_otkaz_schitaetsya(mir, monkeypatch):      # нужен хотя бы один отказ не по состоянию окна: nazn 2, nevina 1 → круг «без выдач»
    z = zap0(nazn=2, nevina=1)
    prich, _ = PM.proverka(z, [zap0(nazn=2, nevina=1)])
    assert len(bez_vydach(prich)) == 1


# ───────────── чистая логика ─────────────
def test_proverka_vse_nazn_po_sostoyaniyu_okna_ne_krug_bez_vydach():
    prich, m = PM.proverka(zap0(nazn=1, nevina=1), [zap0(nazn=1, nevina=1)])
    assert bez_vydach(prich) == [] and prich == []


def test_proverka_bez_polya_nevina_po_prezhnemu():      # старая запись журнала без nevina — как раньше
    prich, _ = PM.proverka(zap0(nazn=1), [zap0(nazn=1)])
    assert len(bez_vydach(prich)) == 1


def test_proverka_odin_krug_po_sostoyaniyu_drugoj_nastoyashchij_ne_dva_podryad():
    prich, _ = PM.proverka(zap0(nazn=1), [zap0(nazn=1, nevina=1)])
    assert bez_vydach(prich) == []


def test_zapis_kruga_schitaet_nevinu_tolko_nevydannye():
    c = Q.otkryt()
    rows = [dict(okno='algor w1', napr='3', z=None, z_nazn='Z1', itog='не выдана: a1: предел 3', hod=None, pusta=False, nazn=True, okno_ne_gotovo='predel'),
            dict(okno='algor w2', napr='3', z=None, z_nazn='Z2', itog='не дошла: не готово к вводу', hod=None, pusta=False, nazn=True, okno_ne_gotovo='ne_gotovo_k_vvodu'),
            dict(okno='algor w3', napr='3', z=None, z_nazn='Z3', itog='не выдана: для a9', hod=None, pusta=False, nazn=True),
            dict(okno='algor w4', napr='3', z='Z4', z_nazn='Z4', itog='выдана', hod='x', pusta=False, nazn=True, okno_ne_gotovo='predel')]      # выданная с флагом — не «вина»
    stroki = [dict(mashina='algor', okno=f'w{i}') for i in range(1, 5)]
    zap = PM.zapis_kruga(rows, stroki, {}, dict(kandidatov=4, gotovyh=4, nazn=4, vkl=True), c, _t(3, 40))
    assert zap['nevina'] == 2 and zap['nazn'] == 4 and zap['vydano'] == 1
