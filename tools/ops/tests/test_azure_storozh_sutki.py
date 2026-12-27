"""Z154 (охранник, слово владельца TG 6418/6420/6422/6434): CPU-машина remlab-cpu1 (метка remlab-servis «2:…») работает постоянно — срок жизни, «нет в заказах», «простой»
к ней не применяются; у каждого сервиса плана — суточный потолок (CPU 10, база 1,5, прочие — месячный ÷ 30 × 3); CPU при превышении — только ❗; расход за сутки читается
из того же запроса Cost Management, что и месяц."""
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_storozh import G, POROGI, T0, g, vm  # noqa: E402,F401
from test_azure_storozh_boevoj import AZ, ENV, OBL, s  # noqa: E402,F401
from test_azure_storozh_boevoj import T0 as T0_STEND  # noqa: E402

CPU = dict(sku='Standard_D8as_v5', nomer=2, teg_job='cpu-z154', teg_servis='2:cpu-mashina', spot=False)


def prichiny(r):
    return [(n['prichina'].split(':')[0], n['deistvie']) for n in r['novye']]


def test_cpu_mashina_po_metke_2_ne_gasitsya_po_zhizni_zakazam_i_prostoyu(g):
    a = vm('cpu1', cpu_pct=1, set_mb_min=0.1, **CPU)
    r = g.tik(T0 + timedelta(hours=30), [a], zakazy=dict(puls_ts=(T0 + timedelta(hours=30)).isoformat(), teg_job=[]))   # 30 ч, заказов нет, простаивает
    assert r['novye'] == [] and r['schetchik'] == 0


def test_та_же_машина_без_метки_2_гасится_по_всем_трём_правилам(g):
    b = vm('cpu1', cpu_pct=1, set_mb_min=0.1, **dict(CPU, nomer=None, teg_servis=None))
    r = g.tik(T0 + timedelta(hours=30), [b], zakazy=dict(puls_ts=(T0 + timedelta(hours=30)).isoformat(), teg_job=[]))
    assert {p for p, _ in prichiny(r)} == {'живёт дольше 6 ч', 'нет в заказах контроллера', 'простой ≥ 20 мин'}


def test_vidyokarta_s_metkoj_2_ne_poluchaet_postoyannoj_zhizni(g):
    a = vm('gpu1', sku='Standard_NC24ads_A100_v4', nomer=2, teg_servis='2:oshibka')
    r = g.tik(T0 + timedelta(hours=7), [a])
    assert 'живёт дольше 6 ч' in [p for p, _ in prichiny(r)]


def test_sutochnyj_potolok_cpu_20_tolko_trevoga(g):
    a = vm('cpu1', **CPU)
    assert g.tik(T0, [a], servisy_schet=dict(ok=True, mesyac={2: 90.0}, sutki={2: 19.99}))['novye'] == []
    r = g.tik(T0 + timedelta(minutes=1), [a], servisy_schet=dict(ok=True, mesyac={2: 90.0}, sutki={2: 20.0}))
    assert prichiny(r) == [('суточный потолок сервиса «CPU-машина»', 'не трогать, ❗')]


def test_sutochnyj_potolok_bazy_1_5_i_prochih_mesyac_na_30_na_3(g):
    pg = dict(id='pg1', tip='postgres', nomer=12, rabotaet=True, nachalo=T0.isoformat(), teg_servis='12:pg')
    bl = dict(id='bl1', tip='blob', nomer=5, rabotaet=True, nachalo=T0.isoformat(), teg_servis='5:blob')
    assert g.tik(T0, [pg, bl], servisy_schet=dict(ok=True, mesyac={}, sutki={12: 1.49, 5: 11.9}))['novye'] == []       # blob: 120 ÷ 30 × 3 = 12
    r = g.tik(T0 + timedelta(minutes=1), [pg, bl], servisy_schet=dict(ok=True, mesyac={}, sutki={12: 1.5, 5: 12.0}))
    assert sorted(prichiny(r)) == [('суточный потолок сервиса «Blob Hot»', 'закрыть доступ'), ('суточный потолок сервиса «PostgreSQL»', 'выключить')]


def test_net_chteniya_ili_net_sutok_potolok_molchit(g):
    a = vm('cpu1', **CPU)
    assert g.tik(T0, [a], servisy_schet=dict(ok=False, mesyac={}, sutki={2: 99.0}))['novye'] == []
    assert g.tik(T0 + timedelta(minutes=1), [a], servisy_schet=dict(ok=True, mesyac={}))['novye'] == []              # кэш прежнего вида без «sutki»


def test_sutki_posle_json_klyuchi_strokami(g):
    a = vm('cpu1', **CPU)
    r = g.tik(T0, [a], servisy_schet=dict(ok=True, mesyac={}, sutki={'2': 12.0}))                                    # так лежит кэш после записи/чтения JSON
    assert len(r['novye']) == 1


def test_mesyachnyj_potolok_cpu_300(g):
    assert POROGI['potolki']['cpu'] == 300


def test_schet_sutok_beryot_tolko_segodnyashnyuyu_datu(s):
    s.fa.koshty = [(2.0, 'Virtual Machines', 'D8as v5', 20261223), (5.0, 'Virtual Machines', 'D8as v5', 20261222), (1.0, 'Service Bus', 'Standard Base Unit', 20261223)]
    az, _ = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    d = AZ.schet_servisov(az, OBL, T0_STEND)
    assert d['sutki'] == {2: 2.0, 8: 1.0} and d['mesyac'] == {2: 7.0, 8: 1.0}
