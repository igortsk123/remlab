"""Z182-n2: снимок расхода раз в час и экран «📊 Статистика» (поддельный Azure, без сети и без живых ключей)."""
import json
import os
import sys
import tempfile
from datetime import datetime, timezone

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'bot'))
import chto_zapushcheno as CZ  # noqa: E402
import snimok_raskhoda as SN  # noqa: E402
import statistika_ekran as SE  # noqa: E402

T0 = datetime(2026, 12, 28, 18, 0, tzinfo=timezone.utc)      # 28.12 18:00 UTC = 18:00 Лондон (зима)
SUB = '33333333-3333-3333-3333-333333333333'
VM = dict(id=f'/subscriptions/{SUB}/resourceGroups/RemLab/providers/Microsoft.Compute/virtualMachines/remlab-cpu1', name='remlab-cpu1',
          type='microsoft.compute/virtualmachines', resourceGroup='RemLab', location='swedencentral', razmer='Standard_D16as_v5',
          sost='powerstate/running', start='2026-12-28T06:00:00Z')
VM_NOCENY = dict(VM, name='gpu-x', id=VM['id'].replace('remlab-cpu1', 'gpu-x'), razmer='Standard_Foo99')


def den(d, **kw):
    return {d: kw}


SCHET = {'2026-12-22': {'Foundry Models': 5.0, 'Redis Cache': 0.9, 'Virtual Machines': 8.0},
         '2026-12-27': {'Foundry Models': 29.2, 'Redis Cache': 0.76, 'Virtual Machines': 24.2, 'Azure Cognitive Search': 0.6},
         '2026-12-28': {'Foundry Models': 3.0, 'Redis Cache': 0.2, 'Virtual Machines': 1.0}}
GPT = {'2026-12-28': 12.5, '2026-12-27': 28.0, '2026-12-26': 0.0}


class FakeAzure:
    spat = staticmethod(lambda s: None)

    def __init__(self, kody_schet=(200,), resursy=(VM,)):
        self.vyzovy = []
        self.kody = list(kody_schet)
        self.resursy = list(resursy)

    def zapros(self, method, base, path, body=None):
        self.vyzovy.append((method, path[:60]))
        if 'ResourceGraph' in path:
            return 200, {'data': self.resursy}
        if 'CostManagement' in path:
            kod = self.kody.pop(0) if len(self.kody) > 1 else self.kody[0]
            if kod != 200:
                return kod, {'error': {'code': 'TooManyRequests'}}
            rows = [[v, int(d.replace('-', '')), s, v] for d, sl in SCHET.items() for s, v in sl.items()]
            return 200, {'properties': {'columns': [{'name': 'Cost'}, {'name': 'UsageDate'}, {'name': 'ServiceName'}, {'name': 'CostUSD'}], 'rows': rows}}
        if 'microsoft.insights/metrics' in path:             # Z182-n4: нагрузка машины за сутки
            return 200, {'value': [{'timeseries': [{'data': [{'average': 10.0, 'maximum': 20.0}] * 96}]}]}
        return 404, {}


def test_raschet_gpt_po_zhurnalu_i_mashiny_po_chasam():
    sn = SN.sobrat(None, SCHET, [VM], GPT, T0)
    gpt = sn['servisy']['Foundry Models']['dni']
    assert gpt['2026-12-28'] == {'usd': 12.5, 'metod': 'zhurnal'}          # сегодня — наш журнал, не счёт (3,0)
    assert gpt['2026-12-27'] == {'usd': 28.0, 'metod': 'zhurnal'}
    assert gpt['2026-12-22']['metod'] == 'schet'                           # журнала за этот день нет → счёт
    vm = sn['servisy']['Virtual Machines']['dni']['2026-12-28']
    assert vm['metod'] == 'chasy' and abs(vm['usd'] - 0.736 * 12) < 0.01   # старт 06:00, сейчас 18:00 → 12 ч × 0,736


def test_stavka_dnya_i_ne_menshe_scheta():
    sn = SN.sobrat(None, SCHET, [VM], GPT, T0)
    redis = sn['servisy']['Redis Cache']['dni']['2026-12-28']
    assert redis['metod'] == 'tarif' and abs(redis['usd'] - 0.136 * 18) < 0.01       # у Redis теперь тариф × часы (не ставка дня)
    schet = dict(SCHET, **{'2026-12-27': dict(SCHET['2026-12-27'], Storage=2.4)})
    st = SN.sobrat(None, schet, [VM], GPT, T0)['servisy']['Storage']['dni']['2026-12-28']
    assert st['metod'] == 'stavka' and abs(st['usd'] - 2.4 * 0.75) < 0.01             # плата по использованию — ставка закрытого дня × 18/24
    assert sn['servisy']['Azure Cognitive Search']['dni'].get('2026-12-28') is not None  # ставка есть (0,6 за вчера)


def test_proshlye_dni_beryom_nash_raschet_esli_est():
    prev = {'dni_raschet': {'2026-12-27': {'Redis Cache': 0.81}}}
    sn = SN.sobrat(prev, SCHET, [VM], GPT, T0)
    assert sn['servisy']['Redis Cache']['dni']['2026-12-27'] == {'usd': 0.81, 'metod': 'raschet'}
    assert sn['dni_raschet']['2026-12-28']['Foundry Models'] == 12.5                  # сегодняшний итог записан в историю


def test_sluzhby_s_postoyannoj_cenoj_schitayutsya_po_tarifu_a_ne_po_schetu():
    """Владелец 29.12 (TG 844/846): расход — потребление × тариф. API Management Developer 0,0658 долл./ч × 18 ч = 1,18; счёт за сегодня (0,1) его не определяет."""
    schet = {'2026-12-27': {'API Management': 1.5792, 'Azure Cognitive Search': 2.424},
             '2026-12-28': {'API Management': 0.1, 'Azure Cognitive Search': 0.1}}
    sn = SN.sobrat(None, schet, [VM], GPT, T0)
    apim = sn['servisy']['API Management']['dni']['2026-12-28']
    assert apim['metod'] == 'tarif' and abs(apim['usd'] - 0.0658 * 18) < 0.001
    assert abs(sn['servisy']['Azure Cognitive Search']['dni']['2026-12-28']['usd'] - 0.101 * 18) < 0.001
    # сверка с закрытыми сутками: тариф × 24 совпадает со счётом 27.12 до цента (API Management 1,58; Search 2,42)
    assert round(SN.TARIF_SLUZHB['API Management'] * 24, 2) == 1.58 and round(SN.TARIF_SLUZHB['Azure Cognitive Search'] * 24, 2) == 2.42
    assert round(SN.TARIF_SLUZHB['Azure Database for PostgreSQL'] * 24, 2) == 4.63 and round(SN.TARIF_SLUZHB['Redis Cache'] * 24, 2) == 3.26   # счёт 28.12: 4,63 и 3,26


def test_tarify_machin_i_stend_d2_ne_pust():
    assert SN.CENA_CHASA['Standard_D2as_v5'] == 0.092 and SN.CENA_CHASA['Standard_D32as_v5'] == 1.472
    vm2 = dict(VM, name='z155-stend', id=VM['id'].replace('remlab-cpu1', 'z155-stend'), razmer='Standard_D2as_v5')
    sn = SN.sobrat(None, SCHET, [vm2], GPT, T0)
    assert sn['mashiny_bez_ceny'] == [] and abs(sn['servisy']['Virtual Machines']['dni']['2026-12-28']['usd'] - 0.092 * 12) < 0.01


def test_ves_period_s_21_12_nashim_raschetom_i_schetom_za_ostalnye_dni():
    schet = {'2026-12-24': {'Foundry Models': 2.98}, '2026-12-27': {'Foundry Models': 63.0}, '2026-12-28': {'Foundry Models': 3.0}}
    prev = {'dni_raschet': {'2026-12-27': {'Foundry Models': 64.0}}}
    sn = SN.sobrat(prev, schet, [VM], GPT, T0)
    pr = sn['period']
    seg = sum(v['dni']['2026-12-28']['usd'] for v in sn['servisy'].values() if '2026-12-28' in v['dni'])
    assert pr['ot'] == '2026-12-21' and pr['dnej_nash'] == 2 and pr['dnej_schet'] == 6          # 27.12 и сегодня — наш расчёт, 21–26 — счёт (где его нет — 0)
    assert abs(pr['itogo'] - (2.98 + 64.0 + seg)) < 0.01
    t = SE.ekran(sn, T0)
    assert f'**Весь период с 21.12 — всего ≈{pr["itogo"]:.0f} долл.**' in t
    assert 'Сверка со счётом Azure за сегодня' in t and 'расхождение' in t           # счёт — только проверка


def test_smena_razmera_posredi_dnya_ne_obnulyaet_chasy():
    """cpu1: D16 (0,736) до 18:00, потом D32 (1,472) со «стартом» 18:00; прошлый обход (17:00) записал накопленное. Должно быть не 1,472 × 0, а полная картина."""
    t_prev = datetime(2026, 12, 28, 17, 0, tzinfo=timezone.utc)
    vm16 = dict(VM, start='2026-12-28T00:00:00Z')
    sn1 = SN.sobrat(None, SCHET, [vm16], GPT, t_prev)                       # 17 ч × 0,736 = 12,51
    assert abs(sn1['servisy']['Virtual Machines']['dni']['2026-12-28']['usd'] - 0.736 * 17) < 0.01
    vm32 = dict(VM, razmer='Standard_D32as_v5', start='2026-12-28T17:30:00Z')   # переехал на D32 в 17:30
    sn2 = SN.sobrat(sn1, SCHET, [vm32], GPT, T0)                            # 18:00: часы от нового старта дали бы 0,5 × 1,472 = 0,74
    usd = sn2['servisy']['Virtual Machines']['dni']['2026-12-28']['usd']
    assert abs(usd - (0.736 * 17 + (0.736 + 1.472) / 2 * 1.0)) < 0.01 and usd > 12.5     # прежнее накопленное сохранено
    assert sn2['mash_nakopl']['stavka_chas'] == 1.472


def test_zasev_nakoplennogo_posredi_dnya_i_dalshe_kopitsya():
    """Бота ставят в 17:00 после смены размера: заседом записали 12,5 долл.; обход в 18:00 прибавляет час по ставке, а не пересчитывает от нового старта."""
    t_prev = datetime(2026, 12, 28, 17, 0, tzinfo=timezone.utc)
    prev = SN.zasev(None, 12.5, 1.472, t_prev)
    assert prev['v'] == SN.VERSIYA and prev['mash_nakopl']['usd'] == 12.5
    vm32 = dict(VM, razmer='Standard_D32as_v5', start='2026-12-28T16:50:00Z')
    sn = SN.sobrat(prev, SCHET, [vm32], GPT, T0)
    assert abs(sn['servisy']['Virtual Machines']['dni']['2026-12-28']['usd'] - (12.5 + 1.472)) < 0.01


def test_mashina_bez_ceny_ne_vydumyvaem():
    sn = SN.sobrat(None, SCHET, [VM_NOCENY], GPT, T0)
    assert sn['mashiny_bez_ceny'] == ['gpu-x']
    assert sn['servisy']['Virtual Machines']['dni']['2026-12-28']['metod'] == 'stavka'  # цены часа нет → по ставке и счёту, не «0»


def test_obnovit_dva_zaprosa_i_schetchik():
    az = FakeAzure()
    sn = SN.obnovit(az, SUB, f'/subscriptions/{SUB}', T0, None, None)
    assert sn['oshibka'] is None and sn['sobrano'] == '2026-12-28T18:00:00Z'
    assert sn['azure'] == {'zaprosov': 3, 'r429': 0, 'oshibok': 0}                    # Resource Graph + Cost Management + один GET метрик на работающую машину
    assert [m for m, _ in az.vyzovy] == ['POST', 'POST', 'GET']
    assert sn['nagruzka'][0]['imya'] == 'remlab-cpu1' and sn['nagruzka'][0]['vyvod'] == 'prostoj' and sn['nagruzka_sobrano'] == sn['sobrano']


def test_429_povtory_schitayutsya_i_dannye_ne_teryayutsya():
    prev = SN.sobrat(None, SCHET, [VM], GPT, T0)
    az = FakeAzure(kody_schet=(429,))
    t1 = datetime(2026, 12, 28, 19, 0, tzinfo=timezone.utc)
    sn = SN.obnovit(az, SUB, f'/subscriptions/{SUB}', t1, prev, None)
    assert sn['sobrano'] == prev['sobrano'] and sn['servisy'] == prev['servisy']      # прежние данные целы
    assert sn['popytka'] == '2026-12-28T19:00:00Z' and 'счёт Azure не ответил' in sn['oshibka']
    assert sn['azure']['r429'] == 3 and sn['azure']['zaprosov'] == 4                  # 1 Resource Graph + 3 попытки счёта


def test_429_odin_raz_potom_ok():
    az = FakeAzure(kody_schet=(429, 200))
    sn = SN.obnovit(az, SUB, f'/subscriptions/{SUB}', T0, None, None)
    assert sn['oshibka'] is None and sn['azure']['r429'] == 1


def test_fajl_atomarno_i_chitaetsya():
    with tempfile.TemporaryDirectory() as papka:
        put = os.path.join(papka, 'raskhod-snimok.json')
        assert SN.chitat(put) is None
        sn = SN.sobrat(None, SCHET, [VM], GPT, T0)
        SN.zapisat(put, sn)
        assert SN.chitat(put)['sobrano'] == sn['sobrano']
        assert sorted(os.listdir(papka)) == ['raskhod-snimok.json']                   # временных файлов не осталось
        with open(put, 'w', encoding='utf-8') as f:
            f.write('{не json')
        assert SN.chitat(put) is None


def test_ekran_pervaya_stroka_i_chisla():
    sn = SN.sobrat(None, SCHET, [VM], GPT, T0)
    t = SE.ekran(sn, T0)
    st = t.split('\n')
    assert st[1] == 'по состоянию на 28.12 18:00 (Лондон) · обновляется раз в час'
    assert '• GPT (Astra и Luna) — ≈12' in t and '• GPT (Astra и Luna) — ≈28' in t              # сегодня и вчера — отдельными блоками (владелец TG 708)
    zh = [x for x in st if x.startswith('**')]
    assert [x.split(' (')[0].split(' —')[0] for x in zh][:3] == ['**Сегодня', '**Вчера', '**За 2 дн.'] or len(zh) >= 3     # у каждого периода жирная сумма первой строкой
    assert all('— всего ≈' in x and x.endswith(' долл.**') for x in zh)
    assert t.index(zh[0]) < t.index('• GPT (Astra и Luna) — ≈12') < t.index(zh[1]) < t.index('• GPT (Astra и Luna) — ≈28')
    assert 'Salad — нет данных' in t and 'Clore — нет данных' in t                    # не ноль, а честное «нет данных»
    assert 'Запросов к Azure в последнем обходе' not in t                             # у sobrat нет счётчика — строки нет
    assert 'устарели' not in t


def test_ekran_ustarel_i_net_faila():
    sn = SN.sobrat(None, SCHET, [VM], GPT, T0)
    sn['oshibka'] = 'счёт Azure не ответил (код 429)'
    pozzhe = datetime(2026, 12, 28, 21, 30, tzinfo=timezone.utc)
    assert '❗ Данные устарели' in SE.ekran(sn, pozzhe) and 'код 429' in SE.ekran(sn, pozzhe)
    assert 'Данных ещё нет' in SE.ekran(None, T0)


def test_kartochka_i_knopki():
    sn = SN.sobrat(None, SCHET, [VM], GPT, T0)
    k = SE.kartochka(sn, 'Foundry Models', T0)
    assert 'по состоянию на 28.12 18:00' in k and 'пн 28.12' in k and '(по нашему журналу)' in k
    mk = SE.knopki(sn)
    ds = [b['callback_data'] for r in mk['inline_keyboard'] for b in r]
    assert 'menu' in ds and 'st:Foundry Models' in ds and all(len(x.encode()) <= 64 for x in ds)
    assert 'не найден' in SE.kartochka(sn, 'Нет такого', T0)
