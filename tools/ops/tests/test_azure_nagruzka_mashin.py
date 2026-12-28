"""Z182-n4 п.2–3: машины Azure по нагрузке и строка «N из 7 ≥ 1 долл. за вчера» на экране «📊 Статистика» (поддельный Azure, без сети и ключей)."""
import os
import sys
from datetime import datetime, timezone

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'bot'))
import chto_zapushcheno as CZ  # noqa: E402
import nagruzka_mashin as NM  # noqa: E402
import snimok_raskhoda as SN  # noqa: E402
import statistika_ekran as SE  # noqa: E402

T0 = datetime(2026, 12, 28, 18, 0, tzinfo=timezone.utc)
CENA = {'Standard_D8as_v5': 0.368, 'Standard_D16as_v5': 0.736, 'Standard_D32as_v5': 1.472}
SUB = '33333333-3333-3333-3333-333333333333'
VM = dict(id=f'/subscriptions/{SUB}/resourceGroups/RemLab/providers/Microsoft.Compute/virtualMachines/remlab-cpu1', name='remlab-cpu1',
          type='microsoft.compute/virtualmachines', resourceGroup='RemLab', location='swedencentral', razmer='Standard_D16as_v5',
          sost='powerstate/running', start='2026-12-28T06:00:00Z')


def tochki(sred, pik=None, n=96):
    return [{'average': sred, 'maximum': pik if pik is not None else sred} for _ in range(n)]


class AzMetrik:
    def __init__(self, st=200, data=None):
        self.st, self.data, self.vyzovy = st, data, []

    def zapros(self, method, base, path, body=None):
        self.vyzovy.append((method, path))
        if self.st != 200:
            return self.st, {'error': {'code': 'TooManyRequests'}}
        return 200, {'value': [{'timeseries': [{'data': self.data}]}]}


def rabotaet(r):
    return CZ.razryad(r) == 'rabotaet'


def odin(data, razmer='Standard_D16as_v5', st=200):
    az = AzMetrik(st, data)
    return NM.sobrat(az, CZ.ARM, [dict(VM, razmer=razmer)], T0, CENA, rabotaet)[0], az


def test_prostaivaet_mozhno_menshe_s_cenoj():
    z, az = odin(tochki(3.0, 12.0))
    assert z['vyvod'] == 'prostoj' and z['cel'] == 'Standard_D8as_v5'
    assert z['usd_chas'] == 0.736 and z['usd_chas_cel'] == 0.368 and z['raznica_usd_sutki'] == -8.83      # (0,368 − 0,736) × 24
    assert len(az.vyzovy) == 1 and az.vyzovy[0][0] == 'GET' and 'Percentage' in az.vyzovy[0][1] and 'PT15M' in az.vyzovy[0][1]


def test_ne_spravlyaetsya_nuzhno_bolshe_s_cenoj():
    z, _ = odin(tochki(93.0, 100.0))
    assert z['vyvod'] == 'ne_spravlyaetsya' and z['cel'] == 'Standard_D32as_v5' and z['raznica_usd_sutki'] == 17.66


def test_chastye_vspleski_tozhe_ne_spravlyaetsya():
    z, _ = odin(tochki(40.0, 90.0, 70) + tochki(95.0, 100.0, 26))          # 26 из 96 интервалов ≥ 90 % (> четверти), p95 высокий
    assert z['vyvod'] == 'ne_spravlyaetsya'


def test_norma_i_granitsy_lestnicy():
    z, _ = odin(tochki(45.0, 70.0))
    assert z['vyvod'] == 'norma' and z['cel'] is None and 'raznica_usd_sutki' not in z
    z, _ = odin(tochki(2.0, 5.0), razmer='Standard_D8as_v5')
    assert z['vyvod'] == 'prostoj' and z['cel'] is None                    # ниже D8 в таблице цен ничего нет — меньше не предлагаем
    z, _ = odin(tochki(95.0, 100.0), razmer='Standard_D32as_v5')
    assert z['vyvod'] == 'ne_spravlyaetsya' and z['cel'] is None           # выше D32 в таблице ничего нет


def test_pik_vysokij_ne_dayot_umenshit():
    z, _ = odin(tochki(10.0, 80.0))                                         # в среднем пусто, но пики до 80 % — вдвое меньшая машина их не вынесет
    assert z['vyvod'] == 'norma'


def test_mnogo_dannyh_nuzhno_malo_ne_norma():
    z, _ = odin(tochki(3.0, 5.0, n=20))
    assert z['vyvod'] == 'malo' and z['cel'] is None                        # 20 точек из 96 — вывода нет, не «простаивает»


def test_net_metrik_i_oshibka_azure_chestno():
    z, _ = odin([])
    assert z['vyvod'] == 'net'
    z, _ = odin(None, st=429)
    assert z['vyvod'] == 'net' and z['oshibka'] == 'HTTP 429'


def test_cheloveku_chuzhoj_razmer_bez_ceny_tolko_zagruzka():
    z, _ = odin(tochki(3.0, 8.0), razmer='Standard_Foo99')
    assert z['vyvod'] == 'prostoj' and z['cel'] is None and z['usd_chas'] is None


def test_spyashchaya_mashina_ne_chitaetsya_i_limit_mashin():
    spit = dict(VM, name='spit', sost='powerstate/deallocated')
    az = AzMetrik(200, tochki(5.0))
    assert NM.sobrat(az, CZ.ARM, [spit], T0, CENA, rabotaet) == [] and az.vyzovy == []
    mnogo = [dict(VM, name=f'vm{i}') for i in range(NM.MAKS_MASHIN + 3)]
    itog = NM.sobrat(az, CZ.ARM, mnogo, T0, CENA, rabotaet)
    assert len(itog) == NM.MAKS_MASHIN + 3 and [z['vyvod'] for z in itog[-3:]] == ['ne_smotrel'] * 3 and len(az.vyzovy) == NM.MAKS_MASHIN


def test_nichego_ne_menyaet_v_azure():
    z, az = odin(tochki(3.0))
    assert all(m == 'GET' for m, _ in az.vyzovy)
    src = open(os.path.join(KORNI, 'tools', 'azure', 'bot', 'nagruzka_mashin.py'), encoding='utf-8').read()
    for zapret in ("'PUT'", "'POST'", "'DELETE'", "'PATCH'", 'deallocate', 'resize', 'hardwareProfile'):
        assert zapret not in src, zapret


def snimok_s_nagruzkoj(nagr, dni_uslugi=None):
    schet = {'2026-12-27': dni_uslugi or {'Foundry Models': 29.2, 'Virtual Machines': 24.2, 'PostgreSQL': 1.4, 'Redis Cache': 0.76},
             '2026-12-28': {'Foundry Models': 3.0}}
    sn = SN.sobrat(None, schet, [VM], {'2026-12-28': 12.5}, T0)
    if nagr is not None:
        sn['nagruzka'] = nagr
    return sn


def test_ekran_nagruzka_prostoj_i_cena():
    nagr = [NM.ocenit('remlab-cpu1', 'Standard_D16as_v5', NM.razbor(tochki(3.0, 12.0)), CENA)]
    o = SE.ekran(snimok_s_nagruzkoj(nagr), T0)
    assert '⚙️ Машины по нагрузке (процессор за сутки)' in o and 'remlab-cpu1 (D16as_v5, 16 ядер)' in o
    assert '→ простаивает: можно меньше — D8as_v5: 0,37 долл./ч вместо 0,74 (≈ −8,83 долл. в сутки при работе круглые сутки)' in o
    assert 'размер сам не меняю' in o


def test_ekran_chuzhoj_razmer_i_slovo_yadra():
    o = SE.ekran(snimok_s_nagruzkoj([NM.ocenit('stend', 'Standard_D2as_v5', NM.razbor(tochki(2.0, 8.0)), CENA)]), T0)
    assert 'stend (D2as_v5, 2 ядра)' in o and 'этого размера нет в таблице цен, цену и ступень не считаю' in o
    assert [SE.yadra_slovo(n) for n in (1, 2, 5, 11, 16, 21, 32)] == ['ядро', 'ядра', 'ядер', 'ядер', 'ядер', 'ядро', 'ядра']


def test_ekran_nagruzka_ne_spravlyaetsya_malo_dannyh_i_staryj_snimok():
    nagr = [NM.ocenit('a', 'Standard_D16as_v5', NM.razbor(tochki(93.0, 100.0)), CENA), NM.ocenit('b', 'Standard_D16as_v5', NM.razbor(tochki(1.0, n=10)), CENA),
            NM.ocenit('c', 'Standard_D16as_v5', {'n': 0}, CENA)]
    o = SE.ekran(snimok_s_nagruzkoj(nagr), T0)
    assert '→ не справляется: нужно больше — D32as_v5: 1,47 долл./ч вместо 0,74 (≈ +17,66 долл. в сутки' in o
    assert 'данных мало (10 из 96 точек за сутки) — вывода нет' in o and 'метрик нет — вывода нет' in o
    assert 'Машины по нагрузке' not in SE.ekran(snimok_s_nagruzkoj(None), T0)                 # снимок старой версии — блока нет, без выдумок
    assert 'работающих машин сейчас нет' in SE.ekran(snimok_s_nagruzkoj([]), T0)


def test_ekran_sem_servisov_menshe_semi_krasnym():
    o = SE.ekran(snimok_s_nagruzkoj(None), T0)
    assert '❗ Сервисов Azure ≥ 1 долл. за вчера (27.12): 3 из 7' in o
    assert 'Есть: ' in o and 'GPT' in o and 'Не дотянули (ближайшие): ' + CZ.imya_servisa('Redis Cache') + ' 0,76' in o


def test_ekran_sem_servisov_semero_zelyonym():
    uslugi = {f'S{i}': 2.0 + i for i in range(7)}
    o = SE.ekran(snimok_s_nagruzkoj(None, uslugi), T0)
    assert '✅ Сервисов Azure ≥ 1 долл. за вчера (27.12): 7 из 7' in o and 'Не дотянули' not in o


def test_ekran_sem_servisov_granica_rovno_1_dollar_zachityvaetsya():
    o = SE.ekran(snimok_s_nagruzkoj(None, {'Edinica': 1.0, 'Net': 0.99}), T0)
    assert 'за вчера (27.12): 1 из 7' in o and 'Edinica 1,00' in o and '0,99' in o
