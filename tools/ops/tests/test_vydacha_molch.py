"""Z180-ochered-s21 + Z180-vydacha-molch (r13 №1, 30.12; решение владельца TG 1349 по ответу Astra): КАЖДОМУ окну каждого обхода — строка «выдача: машина окно (№N) — причина · блокирует Z…»; никаких молчаливых пропусков;
карта окон okna.yaml (главнее панели/ХОД/истории, ведущих исключает по роли); занятость окна решает SQLite (активная без «жду»), а не 15-мин замок по ХОД; «ЖДУ … до ЧЧ:ММ» сохранён; «место» при ≥ 1 ГБ
и мёртвый фоновый шелл — простой; недоставка (rc≠0) — запрет пары окно+Z на 15 мин, rc=20 не перевыдаём. Настоящая очередь во временной папке, подставные — ssh/время/состояние."""
import datetime as _dt
import os
import sys
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'direktor'))
import obhod_rabochie as O  # noqa: E402
import ochered_rabochih as Q  # noqa: E402


@pytest.fixture(autouse=True)
def vremennoe_zhivoe(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'dom'))
    monkeypatch.setenv('OCHERED_DB', str(tmp_path / 'q.sqlite'))
    monkeypatch.delenv('OKNA_YAML_FILE', raising=False)


VED7 = {'1': ('router', 'рабочие:r13'), '2': ('algor', 'work:remlab-a2'), '3': ('common', 'common:remlab-c2'), '4': ('common', 'common:remlab-c1'),
        '5': ('router', 'рабочие:r12'), '6': ('common', 'common:remlab-c3'), '7': ('algor', 'work:remlab-a5')}
TIHIJ = '[07:05] c2 → директору: готово\n'
R3 = dict(rol='rabochij', napr='3')
R4 = dict(rol='rabochij', napr='4')


def _t(chas, minuta):
    return _dt.datetime(2026, 12, 30, chas, minuta, tzinfo=ZoneInfo('Europe/London')).timestamp()


def s_okno(okno='work:remlab-a9', mashina='algor', vid='prostoj', mins=14, **kw):
    s = dict(mashina=mashina, okno=okno, vid=vid, minuty=mins, last='', z='', napravlenie=None)
    s.update(kw)
    return s


def krug(c, stroki, hod_tekst=TIHIJ, sost=None, teper=None, vkl=None, propusk=(), calls=None, rc=0, **kw):
    calls = [] if calls is None else calls

    def zapusk(m, k, v=''):
        calls.append((m, k))
        return rc

    return O.vydacha_kruga(stroki, VED7, {}, hod_tekst, zapusk, {} if sost is None else sost, teper or _t(7, 30), propusk=propusk, vkl=vkl, Q=Q, c=c, **kw)


def _q(tmp_path):
    return Q.otkryt(str(tmp_path / 'q.sqlite'))


def _karta(*okna, napr='3', rol='rabochij'):
    return {('algor', o): dict(rol=rol, napr=napr) for o in okna}


# ───── строка на КАЖДОЕ окно ─────
def test_kazhdomu_oknu_odna_stroka_dazhe_zanyatomu_zakrytomu_i_vedushchemu(tmp_path):
    c = _q(tmp_path)
    st = [s_okno(mins=9), s_okno(okno='work:remlab-a8', vid='zanyat', mins=None), s_okno(okno='work:remlab-a7', vid='fon', mins=None), s_okno(okno='work:remlab-a6', vid='zakryt', mins=None),
          s_okno(okno='work:remlab-a5', mins=40), s_okno(okno='work:remlab-a4', vid='dialog', mins=30)]
    rows = krug(c, st, vkl={'all'}, karta={})
    assert [r['okno'] for r in rows] == [f'algor {s["okno"]}' for s in st] and all(r['molch'] for r in rows)
    assert 'меньше порога' in rows[0]['itog'] and 'vid=zanyat' in rows[1]['itog'] and 'vid=fon' in rows[2]['itog'] and 'vid=zakryt' in rows[3]['itog']
    assert 'ведущий' in rows[4]['itog'] and 'vid=dialog' in rows[5]['itog']


def test_net_hoda_kazhdoe_okno_stroka(tmp_path):
    rows = krug(_q(tmp_path), [s_okno(), s_okno(okno='work:remlab-a8')], hod_tekst='', vkl={'all'}, karta={})
    assert len(rows) == 2 and all('ХОД не прочитан' in r['itog'] for r in rows)


@pytest.mark.parametrize('vid', ['dialog', 'sudo', 'vvod', 'hook', 'vstavka', 'mesto'])
def test_vid_ne_prostoj_dayot_stroku_s_vid(tmp_path, vid):
    rows = krug(_q(tmp_path), [s_okno(vid=vid, mins=25)], vkl={'all'}, karta={}, mesto_gb={'algor': 0.1})
    assert len(rows) == 1 and rows[0]['itog'].startswith(f'не выдаю: vid={vid}') and rows[0]['z'] is None


def test_mesto_s_gb_v_stroke(tmp_path):
    rows = krug(_q(tmp_path), [s_okno(vid='mesto', mins=25)], vkl={'all'}, karta={}, mesto_gb={'algor': 0.3})
    assert '0.3 ГБ' in rows[0]['itog']


def test_propusk_dayot_stroku(tmp_path):
    rows = krug(_q(tmp_path), [s_okno(mashina='common', okno='common:remlab-c7', mins=40)], vkl={'all'}, propusk={'common'}, karta={})
    assert len(rows) == 1 and 'pinok-propusk' in rows[0]['itog']


def test_napr_iz_paneli_v_stroke_otkaza(tmp_path):
    rows = krug(_q(tmp_path), [s_okno(vid='dialog', mins=30, napravlenie='4')], karta={})
    assert rows[0]['napr'] == '4'


# ───── занятость решает SQLite ─────
def test_aktivnaya_zadacha_blokiruet_i_nazvana(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    Q.dobavit(c, 'Z501', 3, kto='c2')
    Q.vzyat(c, 'a9', napr=3, teper=int(_t(7, 0)))
    for ch, mi in ((7, 30), (7, 46), (9, 0)):      # каждый круг — строка, часами подряд
        rows = krug(c, [s_okno()], vkl={'all'}, karta=_karta('a9'), teper=_t(ch, mi))
        assert len(rows) == 1 and rows[0]['itog'].startswith('не выдаю: у окна взята активная задача') and rows[0]['itog'].endswith('блокирует Z500')
    assert Q.spisok(c, napr=3)[1]['sost'] == 'gotova'


def test_okno_s_zhdu_v_ocheredi_poluchaet_novuyu(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    Q.dobavit(c, 'Z501', 3, kto='c2')
    Q.vzyat(c, 'a9', napr=3, teper=int(_t(7, 0)))
    Q.zhdet(c, 'Z500', 'a9', 'жду CI', teper=int(_t(7, 10)))
    rows = krug(c, [s_okno()], vkl={'all'}, karta=_karta('a9'))
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z501'


def test_zamok_i_hod_ne_derzhat_okno_esli_sqlite_chistyj(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    rows = krug(c, [s_okno()], hod_tekst='[07:20] a9: ВЗЯЛ Z1 · до 08:30\n', sost={'vyd algor work:remlab-a9': _t(7, 29)}, vkl={'all'}, karta=_karta('a9'))
    assert rows[0]['itog'] == 'выдана'      # ХОД — журнал, замок по времени не нужен: у окна нет активной


def test_zamok_i_hod_derzhat_okno_esli_ochered_ne_prochitalas(tmp_path, monkeypatch):
    monkeypatch.setattr(O, 'aktivnye_okna', lambda *a: None)
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    rows = krug(c, [s_okno()], sost={'vyd algor work:remlab-a9': _t(7, 29)}, vkl={'all'}, karta=_karta('a9'))
    assert rows[0]['itog'].startswith('не выдаю: замок')
    rows = krug(c, [s_okno()], hod_tekst='[07:20] a9: ВЗЯЛ Z1 · до 08:30\n', vkl={'all'}, karta=_karta('a9'))
    assert rows[0]['itog'].startswith('не выдаю: замок')


def test_zhdu_do_sroka_sohranyon(tmp_path):
    rows = krug(_q(tmp_path), [s_okno()], hod_tekst='[07:00] a9 ЖДУ слот · до 08:00\n', vkl={'all'}, karta=_karta('a9'))
    assert len(rows) == 1 and rows[0]['itog'].startswith('не выдаю: окно ждёт срока')


def test_pauza_tolko_esli_ochered_ne_prochitalas(tmp_path, monkeypatch):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    Q.vzyat(c, 'a9', napr=3, teper=int(_t(7, 0)))
    monkeypatch.setattr(O, 'aktivnye_okna', lambda *a: None)
    rows = krug(c, [s_okno()], sost={'vzy algor work:remlab-a9': _t(7, 20)}, vkl={'all'}, karta=_karta('a9'))
    assert rows[0]['itog'].startswith('не выдаю: пауза')


# ───── недоставка и таймаут ─────
def test_nedostavka_para_okno_z_v_zaprete_15_min_okno_beryot_druguyu(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    Q.dobavit(c, 'Z501', 3, kto='c2')
    sost = {}
    rows = krug(c, [s_okno()], vkl={'all'}, karta=_karta('a9'), sost=sost, rc=5, teper=_t(7, 30))
    assert rows[0]['itog'].startswith('не дошла') and sost == {'par algor work:remlab-a9 Z500': _t(7, 30)} and Q.spisok(c, napr=3)[0]['sost'] == 'gotova'
    rows = krug(c, [s_okno()], vkl={'all'}, karta=_karta('a9'), sost=sost, teper=_t(7, 34))      # не 5 мин ждать — другая Z сразу
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z501'


def test_nedostavka_edinstvennoj_z_zapret_potom_snova(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    sost = {}
    krug(c, [s_okno()], vkl={'all'}, karta=_karta('a9'), sost=sost, rc=5, teper=_t(7, 30))
    rows = krug(c, [s_okno()], vkl={'all'}, karta=_karta('a9'), sost=sost, teper=_t(7, 44))
    assert rows[0]['itog'].startswith('не выдаю: все готовые') and rows[0]['molch'] and Q.spisok(c)[0]['sost'] == 'gotova'
    rows = krug(c, [s_okno()], vkl={'all'}, karta=_karta('a9'), sost=sost, teper=_t(7, 45))
    assert rows[0]['itog'] == 'выдана' and 'par algor work:remlab-a9 Z500' not in sost


def test_zapret_pary_ne_trogaet_drugoe_okno(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    sost = {'par algor work:remlab-a9 Z500': _t(7, 29)}
    rows = krug(c, [s_okno(okno='work:remlab-a8')], vkl={'all'}, karta=_karta('a8'), sost=sost)
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z500'


def test_taimaut_20_ne_perevydaem(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    Q.dobavit(c, 'Z501', 3, kto='c2')
    sost, calls = {}, []
    rows = krug(c, [s_okno()], vkl={'all'}, karta=_karta('a9'), sost=sost, rc=20, calls=calls, teper=_t(7, 30))
    assert 'ответ не получен' in rows[0]['itog'] and Q.spisok(c)[0]['sost'] == 'vzyata'
    rows = krug(c, [s_okno()], vkl={'all'}, karta=_karta('a9'), sost=sost, calls=calls, teper=_t(7, 50))
    assert rows[0]['itog'].endswith('блокирует Z500') and len(calls) == 1


# ───── карта окон okna.yaml ─────
def test_net_napravleniya_dayot_stroku_s_prichinoj_karty(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    rows = krug(c, [s_okno()], vkl={'all'}, karta={})
    assert len(rows) == 1 and 'нет направления' in rows[0]['itog'] and 'окна нет в okna.yaml' in rows[0]['itog'] and rows[0]['napr'] == '?'
    rows = krug(c, [s_okno()], vkl={'all'}, karta=None)      # файла карты во временном HOME нет
    assert 'карты okna.yaml нет' in rows[0]['itog']


def test_karta_daet_napravlenie_okno_poluchaet_zadachu(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2', tekst='задача')
    calls = []
    rows = krug(c, [s_okno()], vkl={'all'}, karta=_karta('a9'), calls=calls)
    assert len(rows) == 1 and rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z500' and rows[0]['napr'] == '3' and len(calls) == 1


def test_karta_glavnee_paneli_i_slabyh_priznakov(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z300', 3, kto='c2')
    Q.dobavit(c, 'Z400', 4, kto='c1')
    s = s_okno(napravlenie='4', vedN='4')      # панель и реестр говорят №4, карта — №3
    rows = krug(c, [s], vkl={'all'}, karta=_karta('a9'))
    assert rows[0]['itog'] == 'выдана' and rows[0]['z'] == 'Z300' and rows[0]['napr'] == '3'
    rows = krug(c, [s_okno(okno='work:remlab-a8', napravlenie='4')], vkl={'all'}, karta={})
    assert 'слабым признаком' in rows[0]['itog']      # без карты — как раньше


def test_karta_vedushchij_po_roli_ne_poluchaet(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    rows = krug(c, [s_okno(mins=60)], vkl={'all'}, karta=_karta('a9', rol='vedushchij'))
    assert 'ведущий' in rows[0]['itog'] and Q.spisok(c)[0]['sost'] == 'gotova'


def test_karta_ne_vydaet_chuzhoj_mashine_i_nomer_ne_iz_ved(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    rows = krug(c, [s_okno(mashina='common', okno='common:remlab-a9')], vkl={'all'}, karta=_karta('a9'))
    assert 'нет направления' in rows[0]['itog']
    rows = krug(c, [s_okno()], vkl={'all'}, karta={('algor', 'a9'): dict(rol='rabochij', napr='')})
    assert 'нет направления' in rows[0]['itog']


def test_karta_suho_ne_beret(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    rows = krug(c, [s_okno()], vkl={'all'}, suho=True, karta=_karta('a9'))
    assert rows[0]['itog'] == 'сухо: выдал бы Z500' and Q.spisok(c, napr=3)[0]['sost'] == 'gotova'


YAML = '''# комментарий
okna:
  - mashina: algor
    okno: work:remlab-a9      # хвост
    rol: rabochij
    napr: 7
  - mashina: common
    okno: "c2"
    rol: vedushchij
    napr: 3
  - машина: router
    окно: рабочие:r14
    роль: рабочий
    направление: 4
  - mashina: algor
    napr: 5
  - mashina: algor
    okno: a1
    napr: x
'''


def test_okna_yaml_razbor(tmp_path):
    p = tmp_path / 'okna.yaml'
    p.write_text(YAML, encoding='utf-8')
    k = O.okna_yaml(str(p))
    assert k == {('algor', 'a9'): dict(rol='rabochij', napr='7'), ('common', 'c2'): dict(rol='vedushchij', napr='3'), ('router', 'r14'): dict(rol='rabochij', napr='4'),
                 ('algor', 'a1'): dict(rol='rabochij', napr='')}
    assert O.okna_yaml(str(tmp_path / 'net.yaml')) is None
    assert O.okna_yaml(str(tmp_path / 'dom')) is None      # не файл
    p2 = tmp_path / 'v2.yaml'
    p2.write_text('- mashina: algor\n  okno: a1\n  napr: 3\n', encoding='utf-8')
    os.environ['OKNA_YAML_FILE'] = str(p2)
    try:
        assert O.okna_yaml() == {('algor', 'a1'): dict(rol='rabochij', napr='3')}
    finally:
        del os.environ['OKNA_YAML_FILE']


def test_karta_iz_fajla_po_umolchaniyu_v_vydache(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    d = tmp_path / 'dom' / '.local' / 'state' / 'remlab'
    d.mkdir(parents=True)
    (d / 'okna.yaml').write_text('okna:\n  - mashina: algor\n    okno: a9\n    rol: rabochij\n    napr: 3\n', encoding='utf-8')
    rows = krug(c, [s_okno()], vkl={'all'})
    assert rows[0]['itog'] == 'выдана'


def test_zhivaya_karta_razbiraetsya_esli_est():
    p = os.path.expanduser('~/.local/state/remlab/okna.yaml')
    if not os.path.exists(p):
        pytest.skip('нет живой карты на этой машине')
    assert O.okna_yaml(p)      # живой файл не пустой и разбирается


# ───── место и мёртвый шелл ─────
def test_mesto_s_gb_vyshe_poroga_ili_bez_dannyh_prostoj(tmp_path):
    c = _q(tmp_path)
    karta = _karta(*[f'a{n}' for n in range(20, 26)])
    for n, gb in ((20, {'algor': 5.0}), (21, {'algor': 1.0}), (22, None), (23, {}), (24, {'common': 0.1})):      # последний: место чужой машины — про эту данных нет
        Q.dobavit(c, f'Z5{n}', 3, kto='c2')
        rows = krug(c, [s_okno(okno=f'work:remlab-a{n}', vid='mesto', mins=30)], vkl={'all'}, karta=karta, mesto_gb=gb, sost={})
        assert rows[0]['itog'] == 'выдана', (n, rows)
    rows = krug(c, [s_okno(okno='work:remlab-a25', vid='mesto', mins=30)], vkl={'all'}, karta=karta, mesto_gb={'algor': 0.99}, sost={})
    assert rows[0]['itog'].startswith('не выдаю: vid=mesto')


def test_mesto_svobodno_razbor():
    def zv(m, k, v):
        return {'algor': (0, '2097152\n'), 'common': (0, '524288\n'), 'router': (255, ''), 'x': (0, 'мусор\n')}.get(m, (1, ''))
    gb = O.mesto_svobodno(zv, ['algor', 'common', 'router', 'x', 'y'])
    assert gb == {'algor': 2.0, 'common': 0.5}

    def padaet(m, k, v):
        raise OSError('ssh')
    assert O.mesto_svobodno(padaet, ['algor']) == {}


def test_mertvyj_shell_ostayotsya_prostoem(tmp_path):
    c = _q(tmp_path)
    Q.dobavit(c, 'Z500', 3, kto='c2')
    rows = krug(c, [s_okno(vid='fon', mins=20, shell_mertv='cat без аргументов ждёт stdin 1612 мин')], vkl={'all'}, karta=_karta('a9'))
    assert rows[0]['itog'] == 'выдана'
    rows = krug(c, [s_okno(vid='fon', mins=20)], vkl={'all'}, karta=_karta('a9'))      # живой фон — не простой
    assert rows[0]['itog'].startswith('не выдаю: vid=fon')


def test_stroki_otkaza_ne_pustye_i_bez_hod(tmp_path):
    rows = krug(_q(tmp_path), [s_okno(vid='dialog', mins=30)], karta={})
    assert all(r.get('pusta') is False and r.get('hod') is None for r in rows)
