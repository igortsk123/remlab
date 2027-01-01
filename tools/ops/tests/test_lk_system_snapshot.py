"""Сборщик снимка системы (план Астры 987): давность и «нет источника» не превращаются в «всё хорошо». Без сети и без настоящих файлов вне tmp."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import lk_system_snapshot as S  # noqa: E402

T0 = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)


def t(minut: int) -> str:
    return S.utc_stroka(T0 + timedelta(minutes=minut))


def test_uspeh_zapisyvaet_vremya_i_znachenie():
    z = S.primenit(None, {'ok': True, 'podpis': 'версия 7'}, T0)
    assert z == {'proverka': t(0), 'uspeh': t(0), 'ok': True, 'podpis': 'версия 7', 'oshibka': None}


def test_beda_tozhe_uspeshnoe_chtenie():
    """База ответила «не работаю» — это прочитанный ответ (ok False, успех чтения), а не сбой чтения."""
    z = S.primenit(None, {'ok': False, 'podpis': 'не отвечает'}, T0)
    assert z['ok'] is False and z['uspeh'] == t(0) and z['oshibka'] is None


def test_sboj_sohranyaet_proshluyu_uspeshnuyu_proverku():
    prev = S.primenit(None, {'ok': True, 'podpis': 'отвечает'}, T0)
    z = S.primenit(prev, RuntimeError('нет связи'), T0 + timedelta(minutes=5))
    assert z['uspeh'] == t(0) and z['ok'] is True and z['podpis'] == 'отвечает'   # прежнее
    assert z['proverka'] == t(5)                                                      # попытка новая
    assert z['oshibka'].startswith('RuntimeError: нет связи')


def test_pustoj_otvet_ne_uspeh():
    for pusto in ({}, {'podpis': 'x'}, {'ok': None}, {'ok': 'ok'}, {'ok': 1}, [], 0, False):
        z = S.primenit(None, pusto, T0)
        assert z['uspeh'] is None and z['ok'] is None, pusto
        assert z['oshibka'] == 'пустой ответ', pusto
        assert z['proverka'] == t(0)


def test_pustoj_otvet_posle_uspeha_ne_zatiraet_staryj_uspeh():
    prev = S.primenit(None, {'ok': True}, T0)
    z = S.primenit(prev, {}, T0 + timedelta(minutes=5))
    assert z['uspeh'] == t(0) and z['oshibka'] == 'пустой ответ'


def test_net_chitatelya_ne_schitaetsya_popytkoj():
    z = S.primenit(None, None, T0)
    assert z == S.novyj_istochnik() and z['proverka'] is None
    prev = S.primenit(None, {'ok': True}, T0)
    assert S.primenit(prev, None, T0 + timedelta(minutes=5)) == prev


def test_vremya_dannykh_iz_otveta_vazhnee_vremeni_zapuska():
    z = S.primenit(None, {'ok': True, 'vremya': t(-300)}, T0)
    assert z['uspeh'] == t(-300) and z['proverka'] == t(0)


def test_sobrat_daet_vse_shest_istochnikov_i_versiyu():
    sn = S.sobrat(None, {'site': {'ok': True}}, T0)
    assert sn['v'] == 1 and sn['sobrano'] == t(0)
    assert list(sn['istochniki']) == ['site', 'db', 'machines', 'spend', 'backup', 'alarms']
    assert sn['istochniki']['site']['ok'] is True
    assert all(sn['istochniki'][i] == S.novyj_istochnik() for i in ('db', 'machines', 'spend', 'backup', 'alarms'))


def test_sobrat_pomnit_proshlyj_snimok_i_ignoriruet_chuzhoj():
    prev = S.sobrat(None, {'site': {'ok': True}}, T0)
    sn = S.sobrat(prev, {'site': 'сбой'}, T0 + timedelta(minutes=5))
    assert sn['istochniki']['site']['uspeh'] == t(0)
    chuzhoj = dict(prev, v=99)
    assert S.sobrat(chuzhoj, {}, T0)['istochniki']['site'] == S.novyj_istochnik()
    assert S.sobrat('мусор', {}, T0)['istochniki']['site'] == S.novyj_istochnik()


def test_zapis_atomarna_i_chitaetsya_obratno(tmp_path):
    f = str(tmp_path / 'snimok.json')
    sn = S.sobrat(None, {'site': {'ok': True, 'podpis': 'версия 7'}}, T0)
    S.zapisat(f, sn)
    assert S.chitat(f) == sn
    assert [p.name for p in tmp_path.iterdir()] == ['snimok.json']     # временных файлов не осталось
    assert S.chitat(str(tmp_path / 'net.json')) is None
    (tmp_path / 'bad.json').write_text('{oops')
    assert S.chitat(str(tmp_path / 'bad.json')) is None


def test_raskhod_vremya_dannykh_iz_faila(tmp_path):
    f = tmp_path / 'raskhod-snimok.json'
    f.write_text(json.dumps({'v': 1, 'sobrano': '2027-01-02T08:00:00Z', 'oshibka': None}))
    r = S.raskhod(str(f))
    assert r['ok'] is True and r['vremya'] == '2027-01-02T08:00:00Z'
    z = S.primenit(None, r, T0)
    assert z['uspeh'] == '2027-01-02T08:00:00Z'      # давность расхода — от файла, а не от запуска сборщика
    f.write_text(json.dumps({'sobrano': '2027-01-02T08:00:00Z', 'oshibka': '429'}))
    assert S.raskhod(str(f))['ok'] is False


def test_raskhod_net_faila_ili_polya_ne_uspeh(tmp_path):
    assert S.raskhod(None) is None
    assert isinstance(S.raskhod(str(tmp_path / 'net.json')), str)
    (tmp_path / 'b.json').write_text(json.dumps({'sobrano': None}))
    assert isinstance(S.raskhod(str(tmp_path / 'b.json')), str)
    (tmp_path / 'c.json').write_text(json.dumps({'sobrano': 'вчера'}))
    assert isinstance(S.raskhod(str(tmp_path / 'c.json')), str)


def test_zdorovje_ne_vyhodit_v_set_pri_sboje(monkeypatch):
    def padaet(*a, **k):
        raise OSError('нет сети')
    monkeypatch.setattr(S.urllib.request, 'urlopen', padaet)
    r = S.zdorovje('https://x.invalid')
    assert isinstance(r['site'], BaseException) and isinstance(r['db'], BaseException)
    assert S.primenit(None, r['site'], T0)['uspeh'] is None


def test_zdorovje_baza_skipped_ne_uspeh(monkeypatch):
    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return json.dumps({'ok': True, 'version': '7', 'checks': {'db': 'skipped'}}).encode()
    monkeypatch.setattr(S.urllib.request, 'urlopen', lambda *a, **k: R())
    r = S.zdorovje('https://x.invalid')
    assert r['site']['ok'] is True
    assert isinstance(r['db'], str)                       # про базу ничего не известно → сбой чтения, не «ok»
    assert S.primenit(None, r['db'], T0)['ok'] is None
