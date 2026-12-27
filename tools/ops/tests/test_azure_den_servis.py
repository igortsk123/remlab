"""Z113: таблица «день × сервис» и серия ступени Microsoft for Startups (tools/azure/stupen/den_servis.py) — без сети и без ключей."""
import json
import os
import sys
from datetime import date

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'stupen'))
import den_servis as D  # noqa: E402

SUB = 'sub-test'
SEG = date(2026, 12, 27)
VCH = date(2026, 12, 26)


def otvet(rows, nextlink=None, cols=('CostUSD', 'UsageDate', 'ServiceName', 'Currency')):
    return {'properties': {'columns': [{'name': c} for c in cols], 'rows': rows, **({'nextLink': nextlink} if nextlink else {})}}


class Post:
    def __init__(self, *otvety):
        self.otvety, self.vyzovy = list(otvety), []

    def __call__(self, put, api, telo):
        self.vyzovy.append((put, api, telo))
        return self.otvety.pop(0)


def tabl(**dni):
    """tabl(d22={'GPT': 2}, …) → {'2026-12-22': {...}}"""
    return {f'2026-12-{k[1:]}': v for k, v in dni.items()}


def test_razbor_otveta_summiruet_po_dnyu_i_sluzhbe():
    d = otvet([[1.5, 20261224, 'Foundry Models', 'GBP'], [0.5, 20261224, 'Foundry Models', 'GBP'], [0.2, 20261224, 'Storage', 'GBP']])
    assert D._dni_iz_otveta(d) == {'2026-12-24': {'Foundry Models': 2.0, 'Storage': 0.2}}


def test_net_costusd_oshibka_a_ne_nol():
    d = otvet([[1.5, 20261224, 'Storage']], cols=('Cost', 'UsageDate', 'ServiceName'))
    try:
        D._dni_iz_otveta(d)
    except D.AzureNeProchitalsya:
        return
    raise AssertionError('без CostUSD должно быть исключение')


def test_stroka_ne_razobralas_oshibka():
    for ryad in ([['x', 20261224, 'S']], [[1, 'ne-data', 'S']]):
        try:
            D._dni_iz_otveta(otvet(ryad))
        except D.AzureNeProchitalsya:
            continue
        raise AssertionError('кривая строка должна давать исключение')


def test_schitat_idet_po_nextlink_i_summiruet():
    p = Post((200, otvet([[1, 20261225, 'GPT', 'GBP']], nextlink='https://management.azure.com/next?x=1')), (200, otvet([[2, 20261225, 'GPT', 'GBP'], [3, 20261226, 'VM', 'GBP']])))
    r = D.schitat(p, SUB, date(2026, 12, 21), VCH)
    assert r == {'2026-12-25': {'GPT': 3.0}, '2026-12-26': {'VM': 3.0}} and len(p.vyzovy) == 2
    assert p.vyzovy[0][1] == D.COST_API and p.vyzovy[1][0] == 'https://management.azure.com/next?x=1' and p.vyzovy[1][1] is None


def test_schitat_zapros_po_podpiske_i_dnyam_actualcost():
    p = Post((200, otvet([])))
    D.schitat(p, SUB, date(2026, 12, 21), VCH)
    put, _, telo = p.vyzovy[0]
    assert put == f'/subscriptions/{SUB}/providers/Microsoft.CostManagement/query'
    assert telo['type'] == 'ActualCost' and telo['dataset']['granularity'] == 'Daily'
    assert telo['timePeriod'] == {'from': '2026-12-21T00:00:00Z', 'to': '2026-12-26T23:59:59Z'}
    assert telo['dataset']['grouping'] == [{'type': 'Dimension', 'name': 'ServiceName'}]


def test_schitat_ne_200_i_beskonechnye_stranicy_oshibka():
    for p in (Post((429, {})), Post((0, {})), Post(*[(200, otvet([], nextlink='https://management.azure.com/n')) for _ in range(25)])):
        try:
            D.schitat(p, SUB, date(2026, 12, 21), VCH)
        except D.AzureNeProchitalsya:
            continue
        raise AssertionError('сбой чтения должен давать исключение')


def test_obnovit_zamenyaet_okno_i_den_bez_strok_pustoj_ostalnye_ne_trogaet():
    staroe = tabl(d20={'GPT': 9}, d24={'GPT': 5}, d25={'GPT': 5})
    novoe = {'2026-12-25': {'GPT': 7.0}}
    t = D.obnovit(staroe, novoe, date(2026, 12, 24), VCH)
    assert t['2026-12-20'] == {'GPT': 9} and t['2026-12-24'] == {} and t['2026-12-25'] == {'GPT': 7.0} and t['2026-12-26'] == {}
    assert staroe['2026-12-24'] == {'GPT': 5}                      # исходная таблица не испорчена


def test_serii_dni_podryad_do_vchera_porog_vklyuchaetsya():
    t = tabl(d22={'GPT': 1.3}, d23={'GPT': 1.29}, d24={'GPT': 1.3, 'VM': 1.3}, d25={'GPT': 2.5, 'VM': 1.3}, d26={'GPT': 1.3, 'VM': 0.4})
    assert D.serii(t, VCH) == {'GPT': 3, 'VM': 0}                  # ровно 1,30 считается; VM вчера ниже порога → серия 0


def test_serii_propushchennyj_den_rvet_i_den_do_nachala_ne_schitaetsya():
    t = tabl(d20={'GPT': 5}, d21={'GPT': 5}, d22={'GPT': 5}, d24={'GPT': 5}, d25={'GPT': 5}, d26={'GPT': 5})
    assert D.serii(t, VCH)['GPT'] == 3                             # 23.12 нет записи → серия с 24.12
    t2 = tabl(d20={'GPT': 5}, d21={'GPT': 5}, d22={'GPT': 5}, d23={'GPT': 5}, d24={'GPT': 5}, d25={'GPT': 5}, d26={'GPT': 5})
    assert D.serii(t2, VCH)['GPT'] == 6                            # 20.12 раньше старта кредита (21.12) не берём


def test_stupen_desyataya_po_velichine_seriya():
    ryad = {f's{i}': 20 - i for i in range(10)}                       # серии 20, 19, … 11
    assert D.stupen(dict(ryad, extra=1)) == 11                       # десятая по величине серия
    assert D.stupen({k: v for k, v in ryad.items() if k != 's0'}) == 0     # девять сервисов — мало
    assert D.stupen(dict(ryad, s9=0)) == 0                           # десятый сервис не дотянул


def test_tekst_pokazyvaet_seriyu_rabotayushchie_i_chego_ne_hvataet():
    t = tabl(d24={'Foundry Models': 2.75, 'Storage': 0.01}, d25={'Foundry Models': 5.01, 'Storage': 0.01}, d26={'Foundry Models': 3.0, 'Storage': 0.5, 'Virtual Machines': 0.3})
    s = D.tekst(t, VCH)
    assert 'серия 0 из 60' in s and 'Foundry Models — 3 дн.' in s and 'Не хватает сервисов: 9 (работает 1 из 10).' in s
    assert 'Вчера ниже порога:' in s and 'Storage 0.5' in s and 'Virtual Machines 0.3' in s
    assert 'долл. каждый день подряд), до 26.12 включительно' in s


def test_tekst_net_ni_odnogo():
    assert 'нет ни одного сервиса' in D.tekst({}, VCH)


def test_zapisat_json_i_csv_atomarno_bez_tmp(tmp_path):
    t = tabl(d25={'GPT': 5.0, 'VM': 0.1}, d26={'GPT': 1.0})
    D.zapisat(str(tmp_path / 'p'), t)
    assert json.load(open(tmp_path / 'p' / 'den_servis.json', encoding='utf-8')) == t
    assert open(tmp_path / 'p' / 'den_servis.csv', encoding='utf-8').read().splitlines() == ['den,GPT,VM', '2026-12-25,5.0,0.1', '2026-12-26,1.0,0']
    assert sorted(os.listdir(tmp_path / 'p')) == ['den_servis.csv', 'den_servis.json']


def test_main_pervyj_zapusk_chitaet_s_nachala_potom_tolko_okno(tmp_path):
    out = []
    p1 = Post((200, otvet([[2.0, 20261224, 'GPT', 'GBP']])))
    assert D.main(['--state', str(tmp_path)], p1, SUB, SEG, out.append) == 4     # видов ≥ порога меньше 10 → тревога
    assert p1.vyzovy[0][2]['timePeriod']['from'] == '2026-12-21T00:00:00Z' and 'GPT' in json.load(open(tmp_path / 'den_servis.json'))['2026-12-24']
    p2 = Post((200, otvet([[2.0, 20261224, 'GPT', 'GBP'], [3.0, 20261226, 'GPT', 'GBP']])))
    assert D.main(['--state', str(tmp_path)], p2, SUB, date(2026, 12, 27), out.append) == 4
    assert p2.vyzovy[0][2]['timePeriod']['from'] == '2026-12-21T00:00:00Z'      # окно 10 дней упирается в старт кредита
    p3 = Post((200, otvet([])))
    assert D.main(['--state', str(tmp_path)], p3, SUB, date(2027, 1, 20), out.append) == 4
    assert p3.vyzovy[0][2]['timePeriod']['from'] == '2027-01-10T00:00:00Z'      # потом — только последние 10 дней
    t = json.load(open(tmp_path / 'den_servis.json'))
    assert t['2026-12-24'] == {'GPT': 2.0} and t['2026-12-26'] == {'GPT': 3.0}  # старые дни целы


def test_main_azure_ne_prochitalsya_kod_3_tablica_ne_menyaetsya(tmp_path):
    D.zapisat(str(tmp_path), tabl(d25={'GPT': 5}))
    before = (tmp_path / 'den_servis.json').read_text(encoding='utf-8')
    out = []
    assert D.main(['--state', str(tmp_path)], Post((429, {})), SUB, SEG, out.append) == 3
    assert (tmp_path / 'den_servis.json').read_text(encoding='utf-8') == before and 'Azure не прочитался: Azure ответил HTTP 429' in out[0]


def test_main_proba_ne_pishet(tmp_path):
    out = []
    assert D.main(['--state', str(tmp_path), '--proba'], Post((200, otvet([[2.0, 20261224, 'GPT', 'GBP']]))), SUB, SEG, out.append) == 4
    assert os.listdir(tmp_path) == [] and 'серия' in out[0]


def test_segodnya_ne_schitaetsya(tmp_path):
    out = []
    p = Post((200, otvet([[9.0, 20261227, 'GPT', 'GBP']])))                    # сегодняшний день (ответ Azure) — в серию не входит
    D.main(['--state', str(tmp_path)], p, SUB, SEG, out.append)
    assert p.vyzovy[0][2]['timePeriod']['to'] == '2026-12-26T23:59:59Z'


def test_isklyuchenij_s_klyuchom_net_v_tekste():
    s = D.tekst(tabl(d26={'GPT': 5.0}), VCH)
    for zapret in ('secret', 'token', 'Bearer', '@'):
        assert zapret not in s


def sem_dnej(**izm):
    """Семь видов по 2 долл. во все дни 22–26.12; `izm` — {'d26': {...}} подменяет день."""
    vidy = {f'S{i}': 2.0 for i in range(D.NUZHNO_SERVISOV)}
    t = tabl(d22=dict(vidy), d23=dict(vidy), d24=dict(vidy), d25=dict(vidy), d26=dict(vidy))
    for k, v in izm.items():
        t[f'2026-12-{k[1:]}'] = v
    return t


def test_trevoga_net_kogda_sem_vidov_vyshe_poroga():
    assert D.trevoga(sem_dnej(), VCH) == []


def test_trevoga_vid_upal_nizhe_poroga_vchera():
    vidy = {f'S{i}': 2.0 for i in range(D.NUZHNO_SERVISOV)}
    vidy['S3'] = 1.29
    r = D.trevoga(sem_dnej(d26=vidy), VCH)
    assert len(r) == 2 and r[0].startswith('❗ «S3» за 26.12: 1.29') and 'только 9 из 10' in r[1]


def test_trevoga_ne_hvataet_vidov_dazhe_esli_nikto_ne_upal():
    t = tabl(d25={'GPT': 5.0}, d26={'GPT': 5.0})
    r = D.trevoga(t, VCH)
    assert r == ['❗ за 26.12 видов ≥ 1.3 долл. только 1 из 10']


def test_trevoga_vid_vypal_iz_tablicy_schitaetsya_nulem():
    vidy = {f'S{i}': 2.0 for i in range(D.NUZHNO_SERVISOV)}
    del vidy['S0']
    r = D.trevoga(sem_dnej(d26=vidy), VCH)
    assert r[0].startswith('❗ «S0» за 26.12: 0.00')


def test_trevoga_staryj_nizkij_vid_ne_trevozhit():
    vidy = {f'S{i}': 2.0 for i in range(D.NUZHNO_SERVISOV)}
    t = sem_dnej(d26=dict(vidy, Mal=0.2), d25=dict(vidy, Mal=0.2))
    assert D.trevoga(t, VCH) == []                                   # Mal и раньше был ниже порога — он не из «семи»


def test_porog_i_chislo_vidov_po_resheniyu_z171():
    assert D.PORYADOK == 1.3 and D.NUZHNO_SERVISOV == 10 and D.NUZHNO_DNEJ == 60


def test_trevoga_rovno_na_poroge_ne_trevozhit_i_schitaetsya_vidom():
    vidy = {f'S{i}': 2.0 for i in range(D.NUZHNO_SERVISOV)}
    vidy['S3'] = 1.3                                                # ровно порог = «хватает» (как в серии)
    assert D.trevoga(sem_dnej(d26=vidy), VCH) == []


def test_trevoga_vid_byl_rovno_na_poroge_a_vchera_upal():
    vidy = {f'S{i}': 2.0 for i in range(D.NUZHNO_SERVISOV)}
    t = sem_dnej(d26=dict(vidy, S3=0.5), d25=dict(vidy, S3=1.3), d24=dict(vidy, S3=0.5), d23=dict(vidy, S3=0.5), d22=dict(vidy, S3=0.5))
    assert any(x.startswith('❗ «S3»') for x in D.trevoga(t, VCH))   # «было ≥ порога» включает ровно порог


def test_trevoga_okno_semi_dnej_vklyuchaet_sedmoj_i_ne_vosmoj():
    vidy = {f'S{i}': 2.0 for i in range(D.NUZHNO_SERVISOV)}
    nizko = dict(vidy, S3=0.5)

    def t(den_vysokij):
        d = {f'2026-12-{n}': dict(nizko) for n in range(21, 27)}     # 21–26.12: S3 низкий
        d['2026-12-19'] = dict(nizko); d['2026-12-18'] = dict(nizko)
        d[f'2026-12-{den_vysokij}'] = dict(vidy)
        return d
    assert any('«S3»' in x for x in D.trevoga(t(19), VCH))           # 7-й день назад (19.12) → тревога
    assert not any('«S3»' in x for x in D.trevoga(t(18), VCH))       # 8-й (18.12) → вне окна


def test_trevoga_beryot_maksimum_za_okno_a_ne_poslednee_znachenie():
    vidy = {f'S{i}': 2.0 for i in range(D.NUZHNO_SERVISOV)}
    t = sem_dnej(d26=dict(vidy, S3=0.5), d25=dict(vidy, S3=2.0), d24=dict(vidy, S3=0.5), d23=dict(vidy, S3=0.5), d22=dict(vidy, S3=0.5))
    d = {k: dict(v) for k, v in t.items()}
    d['2026-12-20'] = dict(vidy, S3=0.5)
    assert any('«S3»' in x for x in D.trevoga(d, VCH))               # высокий день в середине окна, самый ранний — низкий


def test_main_pechataet_stroki_trevogi_v_vyvod():
    out = []
    assert D.main(['--state', '/nonexistent-z171', '--proba'], Post((200, otvet([[2.0, 20261224, 'GPT', 'GBP'], [2.0, 20261226, 'GPT', 'GBP']]))), SUB, SEG, out.append) == 4
    assert any(x.startswith('❗ ') and 'только 1 из 10' in x for x in out)   # сторож в systemd берёт из вывода строки с ❗


def test_stupen_rovno_nuzhno_vidov_eto_samaya_malaya_seriya():
    ryad = {f's{i}': 20 - i for i in range(D.NUZHNO_SERVISOV)}       # ровно N видов, серии 20…11
    assert D.stupen(ryad) == 20 - (D.NUZHNO_SERVISOV - 1)             # успех «ровно N» — не 0


def test_tekst_ne_hvataet_rovno_odnogo_vida_stroka_est():
    vidy = {f'S{i}': 2.0 for i in range(D.NUZHNO_SERVISOV - 1)}
    t = tabl(d24=dict(vidy), d25=dict(vidy), d26=dict(vidy))
    assert 'Не хватает сервисов: 1 (работает 9 из 10).' in D.tekst(t, VCH)


def test_tekst_zagolovok_stupeni_ot_konstanty():
    assert D.tekst({}, VCH).startswith(f'Ступень ({D.NUZHNO_SERVISOV} видов): серия 0 из 60')
