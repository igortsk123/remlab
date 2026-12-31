"""Z154 (охранник, слово владельца TG 6418/6420/6422/6434): CPU-машина remlab-cpu1 (метка remlab-servis «2:…») работает постоянно — срок жизни, «нет в заказах», «простой»
к ней не применяются; у каждого сервиса плана — суточный потолок (CPU — по размеру машины: D16 → 20, база 1,5, прочие — месячный ÷ 30 × 3); CPU при превышении — только ❗; расход за сутки читается
из того же запроса Cost Management, что и месяц."""
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(__file__))
from test_azure_storozh import G, POROGI, T0, g, vm  # noqa: E402,F401
from test_azure_storozh_boevoj import AZ, ENV, OBL, s  # noqa: E402,F401
from test_azure_storozh_boevoj import T0 as T0_STEND  # noqa: E402

CPU = dict(sku='Standard_D16as_v5', nomer=2, teg_job='cpu-z154', teg_servis='2:cpu-mashina', spot=False)   # с 28.12 remlab-cpu1 — D16 (потолок 20)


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


def test_sutochnyj_potolok_cpu_po_razmeru_mashiny(g):
    """Z171-n8: потолок и цена часа — от ФАКТИЧЕСКОГО размера ВМ (одна таблица CPU_RAZMERY), а не числом в коде."""
    for razmer, potolok in (('Standard_D8as_v5', 10.0), ('Standard_D16as_v5', 20.0), ('Standard_D32as_v5', 40.0)):
        a = vm('cpu-' + razmer, **{**CPU, 'sku': razmer})                                 # у каждого размера свой ресурс: повторная тревога по одному ресурсу не шлётся
        assert g.tik(T0, [a], servisy_schet=dict(ok=True, mesyac={2: 1.0}, sutki={2: potolok - 0.01}))['novye'] == [], razmer
        r = g.tik(T0 + timedelta(minutes=1), [a], servisy_schet=dict(ok=True, mesyac={2: 1.0}, sutki={2: potolok}))
        assert prichiny(r) == [('суточный потолок сервиса «CPU-машина»', 'не трогать, ❗')], razmer


def test_cpu_tablica_razmerov_cena_potolok_nedelya():
    assert G.CPU_RAZMERY == {'Standard_D8as_v5': 0.368, 'Standard_D16as_v5': 0.736, 'Standard_D32as_v5': 1.472}
    assert [G.cpu_cena_chasa(x) for x in ('Standard_D8as_v5', 'Standard_D16as_v5', 'Standard_D32as_v5')] == [0.368, 0.736, 1.472]
    assert [G.cpu_predel_sutki(x) for x in ('Standard_D8as_v5', 'Standard_D16as_v5', 'Standard_D32as_v5')] == [10.0, 20.0, 40.0]
    assert [G.cpu_predel_nedeli(x) for x in ('Standard_D8as_v5', 'Standard_D16as_v5', 'Standard_D32as_v5')] == [65.0, 130.0, 260.0]
    for x, c in G.CPU_RAZMERY.items():                                   # потолок покрывает круглые сутки работы с запасом на диск и адрес
        assert G.cpu_predel_sutki(x) >= 24 * c + G.CPU_PRIBAVKA


def test_razmery_cpu_mashiny_izvestny_storozhu(g):
    """Размер remlab-cpu1 (D8/D16/D32) не должен попадать под «размер не из списка → освободить»."""
    for razmer in G.CPU_RAZMERY:
        assert razmer in G.RAZMERY and G.VCPU[razmer] == int(razmer.split('D')[1].split('as')[0])
        a = vm('cpu1', **{**CPU, 'sku': razmer})
        assert not [n for n in g.tik(T0, [a])['novye'] if 'не из списка' in n['prichina']], razmer


def test_cpu_razmer_ne_v_tablice_ili_ne_prochitan_berem_samyj_dorogoj(g):
    assert G.cpu_cena_chasa(None) == G.cpu_cena_chasa('Standard_D64as_v5') == 1.472
    assert G.cpu_predel_sutki(None) == G.cpu_predel_sutki('Standard_D64as_v5') == 40.0
    a = vm('cpu1', **{**CPU, 'sku': 'Standard_D64as_v5'})                    # размера нет и в списке сторожа — освободит; нас интересует только потолок
    r = g.tik(T0, [a], servisy_schet=dict(ok=True, mesyac={2: 1.0}, sutki={2: 39.99}))
    assert [x for x in prichiny(r) if x[0].startswith('суточный потолок')] == []
    r = g.tik(T0 + timedelta(minutes=1), [a], servisy_schet=dict(ok=True, mesyac={2: 1.0}, sutki={2: 40.0}))
    assert ('суточный потолок сервиса «CPU-машина»', 'не трогать, ❗') in prichiny(r)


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
    r = g.tik(T0, [a], servisy_schet=dict(ok=True, mesyac={}, sutki={'2': 22.0}))                                    # так лежит кэш после записи/чтения JSON
    assert len(r['novye']) == 1


def test_mesyachnyj_potolok_cpu_300(g):
    assert POROGI['potolki']['cpu'] == 300


def test_schet_sutok_beryot_tolko_segodnyashnyuyu_datu(s):
    s.fa.koshty = [(2.0, 'Virtual Machines', 'D8as v5', 20261223), (5.0, 'Virtual Machines', 'D8as v5', 20261222), (1.0, 'Service Bus', 'Standard Base Unit', 20261223)]
    az, _ = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    d = AZ.schet_servisov(az, OBL, T0_STEND)
    assert d['sutki'] == {2: 2.0, 8: 1.0} and d['mesyac'] == {2: 7.0, 8: 1.0}


# ---- Z151-s2: суточный предел видеокарт sutki_gpu (слово владельца 30.12: «видеокарты 30 долл. в сутки, сторож останавливает сверх») ----
def test_sutki_gpu_29_99_tishina_30_osvobodit_vse_rabotayushchie_vidyokarty(g):
    a = vm('gpu1', sku='Standard_NC24ads_A100_v4')
    b = vm('gpu2', sku='Standard_NV18ads_A10_v5')
    assert g.tik(T0, [a, b], servisy_schet=dict(ok=True, mesyac={1: 5.0}, sutki={1: 29.99}))['novye'] == []
    r = g.tik(T0 + timedelta(minutes=1), [a, b], servisy_schet=dict(ok=True, mesyac={1: 5.0}, sutki={1: 30.0}))
    assert sorted(prichiny(r)) == [('суточный предел видеокарт', 'освободить')] * 2
    assert g.tik(T0 + timedelta(minutes=2), [a, b], servisy_schet=dict(ok=True, mesyac={1: 5.0}, sutki={1: 31.0}))['novye'] == []   # те же сутки — не повторяется


def test_sutki_gpu_ne_trogaet_cpu_ostanovlennye_i_chuzhie_servisy(g):
    gpu_stoit = vm('gpu3', rabotaet=False)
    cpu = vm('cpu1', **CPU)
    r = g.tik(T0, [gpu_stoit, cpu], servisy_schet=dict(ok=True, mesyac={}, sutki={1: 99.0, 2: 1.0, 5: 0.5}))
    assert 'суточный предел видеокарт' not in [p for p, _ in prichiny(r)]


def test_sutki_gpu_poroga_uchityvaet_znachenie_iz_fajla(g, monkeypatch):
    monkeypatch.setitem(POROGI, 'sutki_gpu', 12)
    a = vm('gpu1')
    assert g.tik(T0, [a], servisy_schet=dict(ok=True, mesyac={}, sutki={1: 11.99}))['novye'] == []
    r = g.tik(T0 + timedelta(minutes=1), [a], servisy_schet=dict(ok=True, mesyac={}, sutki={1: 12.0}))
    assert ('суточный предел видеокарт', 'освободить') in prichiny(r)


def test_sutki_gpu_net_chteniya_net_sutok_kesh_json_stroki(g):
    a = vm('gpu1')
    assert g.tik(T0, [a], servisy_schet=dict(ok=False, mesyac={}, sutki={1: 99.0}))['novye'] == []        # чтение не удалось — молчим
    assert g.tik(T0 + timedelta(minutes=1), [a], servisy_schet=dict(ok=True, mesyac={}))['novye'] == []    # кэш прежнего вида без «sutki»
    r = g.tik(T0 + timedelta(minutes=2), [a], servisy_schet=dict(ok=True, mesyac={}, sutki={'1': 31.0}))   # так лежит кэш после JSON
    assert ('суточный предел видеокарт', 'освободить') in prichiny(r)


def test_sutki_gpu_nad_predelom_chistaya_funkciya_plokhoj_porog_molchit():
    ss = dict(ok=True, sutki={1: 50.0})
    res = [vm('gpu1')]
    for plokho in (None, True, 0, -5, '30'):
        assert G.sutki_gpu_nad_predelom(dict(servisy_schet=ss, resursy=res), dict(sutki_gpu=plokho)) == [], plokho
    assert len(G.sutki_gpu_nad_predelom(dict(servisy_schet=ss, resursy=res), dict(sutki_gpu=30))) == 1


# ---- Z151-s4: ❗ на 80 % суточного предела видеокарт и суточного потолка cpu1 (слово владельца 30.12), одно в сутки на сервис ----
def predupr80(r):
    return [x for x in r['stroki'] if getattr(x, 'k', None) == 'К5' and '80 %' in x]


def test_s4_gpu_79_tishina_80_odno_povtor_net_100_dejstvie(g):
    a = vm('gpu1')
    sch = lambda x: dict(ok=True, mesyac={}, sutki={1: x})
    assert predupr80(g.tik(T0, [a], servisy_schet=sch(23.99))) == []                                  # 79,97 % от 30
    r = g.tik(T0 + timedelta(minutes=1), [a], servisy_schet=sch(24.0))
    t = predupr80(r)
    assert len(t) == 1 and t[0].startswith('❗ Видеокарты') and '30' in t[0] and r['novye'] == []
    assert predupr80(g.tik(T0 + timedelta(minutes=2), [a], servisy_schet=sch(26.0))) == []           # те же сутки — не повторяется
    r = g.tik(T0 + timedelta(minutes=3), [a], servisy_schet=sch(30.0))
    assert predupr80(r) == [] and ('суточный предел видеокарт', 'освободить') in prichiny(r)          # 100 % — уже действие s2
    r = g.tik(T0 + timedelta(days=1, minutes=4), [a], servisy_schet=sch(25.0))
    assert len(predupr80(r)) == 1                                                                     # новые сутки — снова одно


def test_s4_cpu1_80_procentov_potolka_odno_v_sutki(g):
    a = vm('cpu1', **CPU)                                                                             # D16 → потолок 20, 80 % = 16
    sch = lambda x: dict(ok=True, mesyac={}, sutki={2: x})
    assert predupr80(g.tik(T0, [a], servisy_schet=sch(15.99))) == []
    r = g.tik(T0 + timedelta(minutes=1), [a], servisy_schet=sch(16.0))
    t = predupr80(r)
    assert len(t) == 1 and t[0].startswith('❗ CPU-машина «cpu1»') and '20' in t[0] and r['novye'] == []
    assert predupr80(g.tik(T0 + timedelta(minutes=2), [a], servisy_schet=sch(19.0))) == []


def test_s4_net_chteniya_net_vidyokart_ili_plokhoj_porog_molchit(g, monkeypatch):
    a, c = vm('gpu1'), vm('cpu1', **CPU)
    assert predupr80(g.tik(T0, [a, c], servisy_schet=dict(ok=False, mesyac={}, sutki={1: 29.0, 2: 19.0}))) == []
    assert predupr80(g.tik(T0 + timedelta(minutes=1), [a, c], servisy_schet=dict(ok=True, mesyac={}))) == []
    assert predupr80(g.tik(T0 + timedelta(minutes=2), [c], servisy_schet=dict(ok=True, mesyac={}, sutki={1: 29.0}))) == []   # видеокарт нет — молчим про них
    monkeypatch.setitem(POROGI, 'sutki_gpu', None)
    assert predupr80(g.tik(T0 + timedelta(minutes=3), [a], servisy_schet=dict(ok=True, mesyac={}, sutki={1: 29.0}))) == []
    assert predupr80(g.tik(T0 + timedelta(minutes=4), [a], servisy_schet=dict(ok=True, mesyac={}, sutki={'1': 29.0}))) == []


def test_s4_kesh_json_stroki_klyuchi_i_dva_servisa_srazu(g):
    a, c = vm('gpu1'), vm('cpu1', **CPU)
    r = g.tik(T0, [a, c], servisy_schet=dict(ok=True, mesyac={}, sutki={'1': 25.0, '2': 17.0}))
    assert sorted(x[:12] for x in predupr80(r)) == ['❗ CPU-машина', '❗ Видеокарты']


def test_s4_rovno_sto_procentov_bez_predyduschego_80_tishina_predupr(g):
    a, c = vm('gpu1'), vm('cpu1', **CPU)
    r = g.tik(T0, [a, c], servisy_schet=dict(ok=True, mesyac={}, sutki={1: 30.0, 2: 20.0}))          # сразу 100 %: предупреждения «80 %» нет, работают действие s2 и ❗ потолка CPU
    assert predupr80(r) == [] and ('суточный предел видеокарт', 'освободить') in prichiny(r)


def test_sutki_gpu_klyucha_net_v_starom_fajle_deistvuet_umolchanie_30(g, monkeypatch):
    """Приёмка a16 31.12: живой файл порогов без ключа sutki_gpu — сторож всё равно держит предел 30 и предупреждает на 80 %."""
    staryj = {k: v for k, v in POROGI.items() if k != 'sutki_gpu'}
    import test_azure_storozh as TS
    monkeypatch.setattr(TS, 'POROGI', staryj)                    # Stor.tik берёт пороги из глобала своего модуля
    a = vm('gpu1')
    sch = lambda x: dict(ok=True, mesyac={}, sutki={1: x})
    assert g.tik(T0, [a], servisy_schet=sch(23.99))['novye'] == []
    assert len(predupr80(g.tik(T0 + timedelta(minutes=1), [a], servisy_schet=sch(24.0)))) == 1
    r = g.tik(T0 + timedelta(minutes=2), [a], servisy_schet=sch(30.0))
    assert ('суточный предел видеокарт', 'освободить') in prichiny(r)
