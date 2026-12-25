"""Z76 п. 2 · устаревшие строки сводки: «ждёт: …» и «стоит N ч» брались из реестра (zadachi.tsv) и старых событий, хотя журнал задач уже сказал новее.
Пример выпуска 25.12 21:31: Z60 «ждёт: отбор r5…» (в журнале уже ВОЗВРАТ и SHA в main), Z130 «стоит 3 ч» (в журнале ПОМОЩЬ r6, ветка READY ждёт пуша).
Правило: последнее событие журнала задач новее строки реестра — показывается оно; событие журнала — ещё и ход (иначе «стоит» считалось от старой строки)."""
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, '..', '..', 'direktor'), os.path.join(HERE, '..', '..', 'direktor', 'ad2'), os.path.join(HERE, '..', '..', 'direktor', 'db')]
from test_zhurnal_epizody import H, T0, m  # noqa: E402,F401  — стенд журнала задач (без боевых файлов)
import pytest  # noqa: E402
import hod_zadachi as hz  # noqa: E402
import svodka_iz_bazy as sv  # noqa: E402

NOW = T0 + timedelta(hours=10)


def ev(status, ch_nazad, okno='pakardev/r5', kogo=None):
    return dict(status=status, ts=(NOW - timedelta(hours=ch_nazad)).isoformat(), okno=okno, kogo=kogo)


# ── kto_iz_zhurnala: что и когда заменяет строку реестра ──────────────────────────────────────────────────────────────────────────────

def londonskoe(t, fmt='%d.%m %H:%M'):
    return t.astimezone(hz.LONDON).strftime(fmt)


def test_zhurnal_novee_stroki_reestra_zamenyaet_ee():
    reestr = f'{londonskoe(NOW - timedelta(hours=7))} назначена r11 (pakardev)'                              # строка реестра — 7 ч назад
    assert hz.kto_iz_zhurnala(reestr, ev('HOD', 1, 'pakardev/r11'), NOW).startswith('в работе у pakardev/r11 (журнал, ')
    assert hz.kto_iz_zhurnala(reestr, ev('SDAL', 1), NOW).startswith('ждёт приёмки (сдано pakardev/r5, ')
    assert hz.kto_iz_zhurnala(reestr, ev('ZHDU', 1, kogo='ответа владельца'), NOW).startswith('ждёт ответа владельца (журнал, ')
    assert hz.kto_iz_zhurnala(reestr, ev('PAUZA', 1), NOW).startswith('пауза владельца')
    assert hz.kto_iz_zhurnala(reestr, ev('STOP', 1), NOW).startswith('остановлена рабочим pakardev/r5')
    assert hz.kto_iz_zhurnala(reestr, ev('ZAKRYT', 1), NOW).startswith('закрыта (журнал')
    assert hz.kto_iz_zhurnala(reestr, ev('OTMENENA', 1), NOW).startswith('снята (журнал')


def test_stroka_reestra_novee_zhurnala_ostaetsya():
    reestr = f'{londonskoe(NOW - timedelta(hours=1))} шаг 1 в main, дальше пачка'                          # реестр — час назад, журнал — 5 ч назад
    assert hz.kto_iz_zhurnala(reestr, ev('HOD', 5), NOW) is None
    assert hz.kto_iz_zhurnala(reestr, None, NOW) is None                                                    # о задаче журнал молчит


def test_stroka_reestra_bez_vremeni_ustupaet_zhurnalu():
    assert hz.kto_iz_zhurnala('отбор r5: годных 864, владельцу с дефектами', ev('SDAL', 2), NOW).startswith('ждёт приёмки')   # реестр её не датирует


def test_fraza_ne_lomaetsya_kto_kratko():
    """kto_kratko режет по «;», « — », «. »: фраза из журнала целиком идёт в строку сводки."""
    for st in ('HOD', 'SDAL', 'ZHDU', 'PAUZA', 'STOP', 'ZAKRYT', 'OTMENENA'):
        f = hz.kto_iz_zhurnala('', ev(st, 1, kogo='r5'), NOW)
        assert sv.kto_kratko(f) == f, (st, f)


def test_hvost_zadachi_pokazyvaet_zhurnal_a_ne_staroe_zhdyot():
    staroe = 'отбор r5: годных 864, владельцу с дефектами'                                                  # «владельцу» → ZHDYOT → «ждёт: отбор r5…»
    z = dict(id='Z60', kto=staroe)
    assert sv.hvost_zadachi(z, None).startswith('ждёт: отбор r5')                                           # как было
    z['kto'] = hz.kto_iz_zhurnala(staroe, ev('HOD', 1, 'pakardev/r5'), NOW)
    h = sv.hvost_zadachi(z, None)
    assert h.startswith('дальше: в работе у pakardev/r5') and 'отбор r5' not in h, h                       # журнал: в работе — не «ждёт»


@pytest.mark.parametrize('z, staroe, sobytie, nachalo, ne_nachalo', [
    ('Z60', 'отбор r5: годных 864, владельцу с дефектами', ev('HOD', 1, 'pakardev/r5'), 'дальше: в работе у pakardev/r5', 'ждёт: отбор'),           # ВОЗВРАТ → снова в ходу у r5
    ('Z87', 'ждёт ответа владельца по дефектам', ev('PAUZA', 2), 'ждёт: пауза владельца (журнал', 'ждёт: ответа'),                                                  # пауза по журналу вместо старого «ответа владельца»
    ('Z76', 'ждёт владельца: решение по сводке', ev('HOD', 0.5, 'pakardev/c6'), 'дальше: в работе у pakardev/c6', 'ждёт: владельца'),             # сама эта задача: журнал — «в ходу у c6»
])
def test_hvost_zhdyot_po_zhurnalu_z60_z87_z76(z, staroe, sobytie, nachalo, ne_nachalo):
    """Z76 п.2 (Astra к1 п.8 брифа): в реестре «ждёт …» старше журнала → хвост задачи берётся из журнала; на реальных номерах 25.12: Z60, Z87, Z76."""
    zz_ = dict(id=z, kto=staroe)
    assert sv.hvost_zadachi(zz_, None).startswith('ждёт'), sv.hvost_zadachi(zz_, None)                       # без журнала — как раньше
    zz_['kto'] = hz.kto_iz_zhurnala(staroe, sobytie, NOW)
    h = sv.hvost_zadachi(zz_, None)
    assert h.startswith(nachalo) and not h.startswith(ne_nachalo), h


# ── sobytiya_zhurnala: чтение журнала ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_sobytiya_zhurnala_poslednee_i_bez_importa(tmp_path, monkeypatch):
    monkeypatch.delenv('AD2_BEZ_SETI', raising=False)
    h = H(tmp_path)
    h.D('novaya', 'Z9', T0, tekst='импорт из zadachi.tsv')                                                  # только НОВАЯ — это не ход
    h.D('novaya', 'Z8', T0, tekst='проба')
    h.D('ochered', 'Z8', m(5))                                                                              # в очереди — тоже не ход
    W = h.v_hod('Z1', T0, 'common/рабочий 1')
    h.rab('sdal', W, m(30), sha='a' * 40)
    e = hz.sobytiya_zhurnala(h.d)
    assert set(e) == {'Z1'} and e['Z1']['status'] == 'SDAL' and e['Z1']['okno'] == 'common/рабочий 1', e
    assert hz.sobytiya_zhurnala(h.d + '-net-takoj-papki') == {}                                             # журнала нет — пусто, не падаем
    monkeypatch.setenv('AD2_BEZ_SETI', '1')
    assert hz.sobytiya_zhurnala(h.d) == {}                                                                  # в тестах AD2 журнал не читается


# ── «стоит N ч»: событие журнала — ход ─────────────────────────────────────────────────────────────────────────────────────────────────

def ocenka_z130(zz_ts):
    """Z130: строка реестра 14:00 «назначена r11», окна нет: «стоит», если ничего новее нет."""
    now = datetime(2026, 12, 25, 21, 51, tzinfo=timezone.utc)
    reestr = hz.vremya_reestra('25.12 14:00 назначена r11 (pakardev)', now)
    return hz.ocenit('2026-12-25T14:00:00+00:00', None, False, {'reestr': reestr, 'zhurnal': None, 'kommit': None, 'zz': zz_ts}, now, porog=3, okna=False)


def test_pomoshch_v_zhurnale_ne_dayot_stoit():
    bez = ocenka_z130(None)
    assert bez['stoit'] and bez['stoit'] > 7 and bez['posledniy'] in ('reestr', 'hod'), bez                  # без журнала — «стоит 7 ч»: ложь, была ПОМОЩЬ
    s = ocenka_z130('2026-12-25T21:41:48Z')
    assert s['stoit'] is None and s['posledniy'] == 'zz' and s['ist'] == 'журнал задач 21:41', s            # с журналом — ход 10 минут назад


def test_boevaya_provodka_kratkaya_iz_bazy_beryot_zhurnal_vmesto_reestra(tmp_path, monkeypatch):
    """Приёмка по образцу Z104 (r9): `kratkaya_iz_bazy` САМА читает журнал и подставляет его вместо строки реестра. Z1 в реестре: «р6», 5 %, без времени; в журнале СДАЛ →
    в сводке «ждёт: приёмки (сдано …)»; журнал не читается — старая строка. Убери вызов zhurnal_vmesto_reestra — красный."""
    from test_ad2_dostavka import aktivnaya, at, OKNA
    import nablyudeniya as nab
    import store as s
    import zhurnal_zadach as ZZ
    akt, dom = aktivnaya(tmp_path, pokazano="")
    (tmp_path / "zhurnal").mkdir()
    hh = H(tmp_path / "zhurnal")
    W = hh.v_hod("Z1", T0, "common/рабочий 1")
    hh.rab("sdal", W, T0, sha="a" * 40)
    monkeypatch.setattr(ZZ, "DIR", hh.d)
    monkeypatch.delenv("AD2_BEZ_SETI", raising=False)
    monkeypatch.setattr(hz, "kommity", lambda now, **kw: {})
    monkeypatch.setattr(sv, "stroka_vykladki", lambda now: None)
    with s.tx(akt, True) as c:
        tok = __import__("dostavka").token(c, "dir-A")
    nab.sobrat(akt, at("09:02"), okna=OKNA, koren=dom, token=tok)
    with s.tx(akt, True) as c:
        t = [x.replace(chr(92), "") for x in sv.kratkaya_iz_bazy(c, at("09:02"), md=False)]
        p = [x.replace(chr(92), "") for x in sv.kratkaya_iz_bazy(c, at("09:02"), md=False, shablon="plan")]
    z1 = next(x for x in t if x.startswith('⏸ Z1'))
    assert 'ждёт: приёмки (сдано common/рабочий 1, ' in z1 and '5 %' in z1, t
    assert any(x.startswith('⏸ Z1') and 'ждёт: приёмки (сдано common/рабочий 1' in x for x in p), p                 # /plan и короткий текст говорят одно и то же
    monkeypatch.setenv('AD2_BEZ_SETI', '1')                                                                 # журнал не читается — строка реестра, как до Z76
    with s.tx(akt, True) as c:
        bez = [x.replace(chr(92), '') for x in sv.kratkaya_iz_bazy(c, at('09:02'), md=False)]
    assert not any('приёмки' in x for x in bez), bez


def test_zz_ts_idyot_v_hod_cherez_ocenki_otkrytyh(tmp_path, monkeypatch):
    """Боевая проводка «стоит»: событие журнала (zz_ts, его ставит zhurnal_vmesto_reestra) считается ходом в ocenki_otkrytyh. Без него — «стоит N ч» от старой строки."""
    from test_ad2_dostavka import aktivnaya, at
    import store as s
    akt, dom = aktivnaya(tmp_path, pokazano="")
    OKNA_Z = dict(hod={"Z1": "2026-12-18T01:00:00+00:00"}, zanyaty=set())                                  # последнее событие окна рабочего — 01:00, сейчас 09:02: без журнала «стоит»
    z = dict(id="Z1", razdel="", sut="x", pr=5, kto="17.12 20:00 назначена r6", gde="", chto="")
    with s.tx(akt, True) as c:
        bez = sv.ocenki_otkrytyh(c, at("09:02"), [dict(z)], OKNA_Z)["Z1"]
        so = sv.ocenki_otkrytyh(c, at("09:02"), [dict(z, zz_ts=at("08:50").isoformat())], OKNA_Z)["Z1"]
    assert bez["stoit"] and bez["stoit"] > 7, bez
    assert so["stoit"] is None and so["posledniy"] == "zz" and so["svezho"], so


def test_plan_sobrat_stoit_po_zhurnalu(tmp_path, monkeypatch):
    """/plan (sobrat, раздел «Детально» по задачам): «❗ стоит N ч» считается тем же счётом, что короткая сводка, — с событием журнала задач. Журнала нет — «стоит»; СДАЛ в журнале — нет."""
    from test_ad2_dostavka import aktivnaya, at
    import store as s
    import zhurnal_zadach as ZZ
    akt, dom = aktivnaya(tmp_path, pokazano="")
    (tmp_path / "zhurnal").mkdir()
    hh = H(tmp_path / "zhurnal")
    monkeypatch.setattr(sv, "shablon_okna", lambda c, now: dict(hod={"Z1": "2026-12-18T01:00:00+00:00"}, zanyaty=set()))      # окно рабочего: последнее событие 01:00, сейчас 09:02
    monkeypatch.setattr(sv, "stroka_vykladki", lambda now: None)
    monkeypatch.setattr(hz, "kommity", lambda now, **kw: {})
    monkeypatch.setattr(ZZ, "DIR", hh.d)
    monkeypatch.delenv("AD2_BEZ_SETI", raising=False)
    with s.tx(akt, True) as c:
        bez = [x.replace(chr(92), "") for x in sv.sobrat(c, at("09:02"), md=False, schetchiki=False)]
    assert any(x.startswith("⏳ 1.") and "❗ стоит 8 ч" in x for x in bez), bez                                  # журнал пуст — как раньше
    W = hh.v_hod("Z1", at("09:02"), "common/рабочий 1")
    hh.rab("sdal", W, at("09:02"), sha="a" * 40)
    with s.tx(akt, True) as c:
        so = [x.replace(chr(92), "") for x in sv.sobrat(c, at("09:02"), md=False, schetchiki=False)]
    assert not any("стоит" in x for x in so if "1." in x[:4]), so
