"""Z113, rab2 25.12: курс фунта берём из счёта (колонка CostUSD Cost Management — доллары по курсу дня самого Azure, на нашей подписке 24.12 = 1,311), а не из ЕЦБ (1,2775):
иначе суточная сверка видела бы ложное расхождение 2,6 %. Нет колонки (Azure отказал) — тот же запрос без неё и курс из файла порогов, как раньше."""
import os
import sys
from datetime import date, datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'azure', 'storozh'))
import azure_storozh as AZ  # noqa: E402

OBL = '/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/remlab-z113'
KOLONKI = ('Cost', 'CostUSD', 'UsageDate', 'ServiceName', 'Meter', 'Currency')
KOLONKI_BEZ = ('Cost', 'UsageDate', 'ServiceName', 'Meter', 'Currency')


class Az:
    def __init__(self, rows, kolonki=KOLONKI, otkaz_na_usd=None):
        self.rows, self.kolonki, self.otkaz, self.zaprosy = rows, kolonki, otkaz_na_usd, []

    def zapros_chtenie(self, put, telo):
        usd = 'totalCostUSD' in telo['dataset']['aggregation']
        self.zaprosy.append(usd)
        if usd and self.otkaz:
            raise AZ.Oshibka(self.otkaz)
        kol = self.kolonki if usd else KOLONKI_BEZ
        rows = [[r[i] for i, n in enumerate(KOLONKI) if n in kol] for r in self.rows]
        return dict(properties=dict(columns=[dict(name=n) for n in kol], rows=rows))


GPT = [2.09543741659995, 2.7480614, 20261224, 'Foundry Models', 'gpt-6.3-astra Inp', 'GBP']             # счёт 24.12: 2,095 £ = 2,748 долл. по курсу Azure (1,311)


def test_za_den_dollary_berutsya_iz_scheta_a_ne_po_kursu_porogov():
    r = AZ.schet_gpt_za_den(Az([GPT]), OBL, date(2026, 12, 24), kurs_gbp=1.2775)
    assert r == pytest.approx(2.7480614)                                                           # не 2,6769 (= 2,0954 × 1,2775)


def test_za_mesyac_po_servisam_dollary_iz_scheta():
    r = AZ.schet_servisov(Az([GPT]), OBL, datetime(2026, 12, 25, 12, tzinfo=timezone.utc), kurs_gbp=1.2775)
    assert r['mesyac'][3] == pytest.approx(2.7480614)


def test_net_kolonki_costusd_kurs_iz_porogov_kak_prezhde():
    az = Az([GPT], kolonki=KOLONKI_BEZ)
    assert AZ.schet_gpt_za_den(az, OBL, date(2026, 12, 24), kurs_gbp=1.2775) == pytest.approx(2.09543741659995 * 1.2775)


def test_azure_otkazal_na_costusd_povtor_bez_kolonki_i_kurs_iz_porogov():
    az = Az([GPT], otkaz_na_usd='чтение 400 BadRequest')
    assert AZ.schet_gpt_za_den(az, OBL, date(2026, 12, 24), kurs_gbp=1.2775) == pytest.approx(2.09543741659995 * 1.2775)
    assert az.zaprosy == [True, False]


def test_slishkom_chasto_429_povtora_bez_kolonki_net_oshibka_ostayotsya():
    az = Az([GPT], otkaz_na_usd='чтение 429 Too many requests')
    with pytest.raises(AZ.Oshibka):
        AZ.schet_gpt_za_den(az, OBL, date(2026, 12, 24), kurs_gbp=1.2775)
    assert az.zaprosy == [True]                                                                    # лишний запрос при «слишком часто» только усугубил бы


def test_net_kolonki_i_net_kursa_dlya_funtov_oshibka():
    with pytest.raises(AZ.Oshibka):
        AZ.schet_gpt_za_den(Az([GPT], kolonki=KOLONKI_BEZ), OBL, date(2026, 12, 24), kurs_gbp=None)


def test_pustoe_znachenie_costusd_schitaetsya_kak_net_i_beretsya_kurs():
    row = list(GPT)
    row[1] = None
    assert AZ.schet_gpt_za_den(Az([row]), OBL, date(2026, 12, 24), kurs_gbp=1.2775) == pytest.approx(2.09543741659995 * 1.2775)


def test_dollarovyj_schet_kak_est():
    row = [2.0, 2.0, 20261224, 'Foundry Models', 'x', 'USD']
    assert AZ.schet_gpt_za_den(Az([row]), OBL, date(2026, 12, 24)) == pytest.approx(2.0)
