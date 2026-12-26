"""Z113, 26.12 (владелец TG 5738/5739, директор 09:58): сторож в режиме чтения слал «Потолки сервисов сейчас не работают: расход по сервисам не читается: чтение 429 429».
Причина: после сбоя он повторял запрос в Cost Management каждые 2 минуты, а у него жёсткий предел частоты. Теперь: читаем не чаще раза в 30 минут, после 429 пауза растёт вдвое
(и не короче, чем просит Azure в Retry-After), между попытками потолки считаются по последнему удачному чтению (пока оно моложе 6 часов), владельцу — одно сообщение, если
расход не читается дольше этого, без повторов."""
import email.message
import io
import os
import sys
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'azure', 'storozh'))
import azure_storozh as AZ  # noqa: E402
from test_azure_storozh import G, T0, g  # noqa: E402,F401

OBL = '/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/remlab-z113'
N0 = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
ZAPIS = [[1.5, 20261226, 'Foundry Models', 'gpt-6.3-astra Inp', 'USD']]


def m(minuty):
    return N0 + timedelta(minutes=minuty)


class Az:
    """Поддельный Cost Management: ответы по сценарию (дальше — последний); считаем обращения."""
    def __init__(self, *otvety):
        self.otvety, self.zaprosov = list(otvety), 0

    def zapros_chtenie(self, put, telo):
        self.zaprosov += 1
        o = self.otvety[min(self.zaprosov - 1, len(self.otvety) - 1)]
        if isinstance(o, Exception):
            raise o
        return dict(properties=dict(columns=[dict(name=n) for n in ('Cost', 'UsageDate', 'ServiceName', 'Meter', 'Currency')], rows=o))


def e429(pauza=None):
    return AZ.Oshibka429('чтение 429 429', pauza)


def idti(az, minuty, kesh=None, ot=0):
    """Тик раз в минуту с минуты `ot` до `minuty` включительно; возвращает последний кэш (продолжить — передать его и `ot`)."""
    for k in range(ot, minuty + 1):
        kesh = AZ.schet_servisov_zhivoj(az, OBL, kesh, m(k))
    return kesh


# ── 1. читаем не чаще раза в 30 минут ────────────────────────────────────────────────────────────────────────────────────────────────

def test_udachnoe_chtenie_ne_chashche_raza_v_30_minut():
    az = Az(ZAPIS)
    k = idti(az, 29)
    assert az.zaprosov == 1                                   # минуты 0…29 — один запрос (раньше второй уходил на 15-й)
    idti(az, 31, k, ot=30)
    assert az.zaprosov == 2                                   # на 30-й минуте — второй


# ── 2. 429: пауза растёт вдвое ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_429_podryad_pauzy_rastut_a_ne_zapros_kazhduyu_minutu():
    az = Az(e429())
    idti(az, 60)                                              # тик каждую минуту, Azure всё время «слишком часто»
    assert az.zaprosov == 4                                   # попытки на 0, 5, 15, 35 минуте (паузы 5, 10, 20), следующая — на 75-й; раньше было 30 запросов


def test_429_pauza_ne_dlinnee_chasa_bez_retry_after():
    az = Az(e429())
    k = idti(az, 600)
    t = datetime.fromisoformat(k['sled'])
    assert (t - datetime.fromisoformat(k['ts'])).total_seconds() <= AZ.SERVISY_PAUZA_MAX_S


def test_retry_after_azure_dlinnee_lesenki_uvazhaem():
    az = Az(e429(1800))                                       # Azure просит 30 минут, наша лесенка дала бы 5
    k = idti(az, 29)
    assert az.zaprosov == 1
    idti(az, 31, k, ot=30)
    assert az.zaprosov == 2


def test_retry_after_bolshe_chasa_tozhe_uvazhaem_no_ne_dlinnee_6_chasov():
    az = Az(e429(2 * 3600))
    idti(az, 119)
    assert az.zaprosov == 1
    az2 = Az(e429(48 * 3600))                                 # Azure просит двое суток — ждём не дольше предела «старого» чтения
    k = idti(az2, 0)
    assert (datetime.fromisoformat(k['sled']) - datetime.fromisoformat(k['ts'])).total_seconds() == AZ.SERVISY_STARYJ_S


def test_ne_429_sboj_nachinaetsya_s_dvuh_minut():
    az = Az(AZ.Oshibka('сеть'))
    idti(az, 6)
    assert az.zaprosov == 6                                   # попытки на 0, 2 и 6-й минуте (паузы 2 и 4); при не-429 каждая — два запроса (второй без колонки CostUSD, как прежде)


# ── 3. между попытками — последнее удачное чтение; «не работает» нет, пока оно моложе 6 часов ───────────────────────────────────────────────────

def test_posle_429_potolki_schitayutsya_po_poslednemu_udachnomu():
    az = Az(ZAPIS, e429())
    k = AZ.schet_servisov_zhivoj(az, OBL, None, m(0))
    assert k['data']['ok'] and k['data']['mesyac']
    k = AZ.schet_servisov_zhivoj(az, OBL, k, m(31))           # срок вышел, Azure ответил 429
    assert az.zaprosov == 2
    assert k['data']['ok'] is True and k['data']['mesyac'] == AZ.schet_servisov_zhivoj(Az(ZAPIS), OBL, None, m(0))['data']['mesyac']
    assert k['data']['vozrast_s'] == 31 * 60 and k['oshibka'].startswith('расход по сервисам не читается')


def test_chtenie_starshe_6_chasov_togda_ne_ok_s_prichinoj():
    az = Az(ZAPIS, e429())
    k = AZ.schet_servisov_zhivoj(az, OBL, None, m(0))
    k = idti(az, 6 * 60 - 1, k)
    assert k['data']['ok'] is True                            # 5 ч 59 мин — ещё по последнему
    k = idti(az, 6 * 60 + 70, k)
    assert k['data']['ok'] is False and '429' in k['data']['oshibka']


def test_srok_6_chasov_proveryaetsya_i_do_sleduyushchej_popytki():
    az = Az(ZAPIS, e429(6 * 3600))                            # пауза Azure такая длинная, что попыток в окне 6 ч больше нет
    k = AZ.schet_servisov_zhivoj(az, OBL, None, m(0))
    k = AZ.schet_servisov_zhivoj(az, OBL, k, m(31))
    n = az.zaprosov
    assert AZ.schet_servisov_zhivoj(az, OBL, k, m(6 * 60 + 5))['data']['ok'] is False       # кэш, но возраст чтения уже больше 6 ч
    assert az.zaprosov == n                                   # а в Azure не ходили


def test_net_udachnogo_chteniya_voobshche_ne_ok_srazu():
    az = Az(e429())
    k = AZ.schet_servisov_zhivoj(az, OBL, None, m(0))
    assert k['data']['ok'] is False and '429' in k['data']['oshibka']


def test_vozvrat_sbrasyvaet_lesenku():
    az = Az(e429(), e429(), ZAPIS, e429())
    k = idti(az, 6)                                           # 0 и 5 — оба 429
    assert k['podryad'] == 2
    k = idti(az, 20, k, ot=7)                                 # на 15-й — успех
    assert k['podryad'] == 0 and k['data']['ok'] and not k['oshibka']
    k = idti(az, 49, k, ot=21)                                # на 45-й снова 429: лесенка с начала — 5 минут
    assert k['podryad'] == 1 and (datetime.fromisoformat(k['sled']) - datetime.fromisoformat(k['ts'])).total_seconds() == AZ.SERVISY_POVTOR_429_S


def test_kesh_prezhnego_vida_ne_lomaet():
    prezhnij = dict(ts=m(0).isoformat(), data=dict(ok=True, oshibka='', mesyac={3: 1.5}, valyuta='USD', na=m(0).isoformat()))
    az = Az(e429())
    k = AZ.schet_servisov_zhivoj(az, OBL, prezhnij, m(10))     # прежний кэш: удачное чтение 10 минут назад, срок ещё не вышел
    assert az.zaprosov == 0 and k['data']['ok'] and k['data']['mesyac'] == {3: 1.5}
    k = AZ.schet_servisov_zhivoj(az, OBL, prezhnij, m(31))
    assert az.zaprosov == 1 and k['data']['ok'] is True and k['data']['mesyac'] == {3: 1.5}


# ── 4. 429 и Retry-After доходят из сети ──────────────────────────────────────────────────────────────────────────────────────────────

def test_zagolovki_retry_after_beretsya_naibolshij():
    z = {'Retry-After': '30', 'x-ms-ratelimit-microsoft.costmanagement-entity-retry-after': '120', 'x-ms-ratelimit-microsoft.costmanagement-tenant-retry-after': '60', 'Content-Type': 'x'}
    assert AZ._pauza_iz_zagolovkov(z) == 120
    assert AZ._pauza_iz_zagolovkov({'Retry-After': 'Fri, 26 Dec 2026 10:00:00 GMT'}) is None        # дата — не разбираем
    assert AZ._pauza_iz_zagolovkov({}) is None and AZ._pauza_iz_zagolovkov(None) is None


def test_http_429_otdayot_retry_after_vnutri_otveta(monkeypatch):
    zag = email.message.Message()
    zag['x-ms-ratelimit-microsoft.costmanagement-entity-retry-after'] = '45'
    zag['Retry-After'] = '10'

    def urlopen(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 429, 'Too Many Requests', zag, io.BytesIO(b'{"error":{"code":"429","message":"x"}}'))
    monkeypatch.setattr(AZ.urllib.request, 'urlopen', urlopen)
    st, d = AZ.http_urllib('POST', AZ.ARM + '/x', {}, b'{}')
    assert st == 429 and d['_retry_after'] == 45 and d['error']['code'] == '429'


def test_http_ne_429_retry_after_ne_dobavlyaetsya(monkeypatch):
    zag = email.message.Message()
    zag['Retry-After'] = '45'

    def urlopen(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 500, 'x', zag, io.BytesIO(b'{}'))
    monkeypatch.setattr(AZ.urllib.request, 'urlopen', urlopen)
    st, d = AZ.http_urllib('POST', AZ.ARM + '/x', {}, b'{}')
    assert st == 500 and '_retry_after' not in d


def test_klient_429_podnimaet_oshibku_s_pauzoj_i_tem_zhe_tekstom():
    def http(metod, url, zag, telo):
        if 'oauth2' in url:
            return 200, {'access_token': 't'}
        return 429, {'error': {'code': '429'}, '_retry_after': 90}
    az = AZ.Azure('11111111-1111-1111-1111-111111111111', '22222222-2222-2222-2222-222222222222', 's', http=http)
    put = OBL + '/providers/Microsoft.CostManagement/query?api-version=2023-03-01'
    with pytest.raises(AZ.Oshibka429) as ei:
        az.zapros_chtenie(put, {})
    assert ei.value.pauza_s == 90 and str(ei.value) == 'чтение 429 429' and isinstance(ei.value, AZ.Oshibka)


def test_klient_429_bez_retry_after_pauza_none():
    def http(metod, url, zag, telo):
        return (200, {'access_token': 't'}) if 'oauth2' in url else (429, {})
    az = AZ.Azure('11111111-1111-1111-1111-111111111111', '22222222-2222-2222-2222-222222222222', 's', http=http)
    with pytest.raises(AZ.Oshibka429) as ei:
        az.zapros_chtenie(OBL + '/providers/Microsoft.CostManagement/query?api-version=2023-03-01', {})
    assert ei.value.pauza_s is None


# ── 5. владельцу — одно сообщение, без повторов ───────────────────────────────────────────────────────────────────────────────────────

def k3_servisy(r):
    return [x for x in r['stroki'] if getattr(x, 'k', None) == 'К3' and 'сервисов' in x]


def test_potolki_servisov_ne_rabotayut_odno_soobshchenie_bez_povtorov(g):
    ne_ok = dict(ok=False, oshibka='расход по сервисам не читается: чтение 429 429')
    skazano = []
    for k in list(range(0, 40, 5)) + [12 * 60, 24 * 60, 48 * 60]:
        r = g.tik(T0 + timedelta(minutes=k), [], servisy_schet=ne_ok)
        skazano += [(k, x) for x in k3_servisy(r)]
    assert [k for k, _ in skazano] == [30], skazano           # на 30-й минуте после начала «не читается» — одно; через 12, 24, 48 часов — тишина (у GPT повтор раз в 6 ч остаётся)
    r = g.tik(T0 + timedelta(minutes=48 * 60 + 1), [], servisy_schet=dict(ok=True, mesyac={}))
    assert [x for x in r['stroki'] if 'потолки сервисов по счёту Azure снова работают' in x]    # вернулось — «снова работают»


def test_staraya_zapis_o_skazannom_bez_nachala_ne_glushit_novuyu_polomku(g):
    """В живом состоянии сторожа (26.12) после старой поломки осталась запись «сказано в 07:01» без начала поломки: при прежнем повторе раз в 6 ч это было безвредно, а при «без повторов»
    новая долгая поломка молчала бы вечно. Первое тихое чтение «работает» чистит такой след; новая поломка потом говорит ровно один раз."""
    G.sost_zapisat(g.c, 'servisy_schet_oshibka_ts', (T0 - timedelta(hours=5)).isoformat())      # след старого сообщения; начала поломки (servisy_schet_ne_ok_s) нет
    r = g.tik(T0, [], servisy_schet=dict(ok=True, mesyac={}))
    assert k3_servisy(r) == [] and not [x for x in r['stroki'] if 'снова' in x]                 # о старом — тишина (прежняя поломка давно закрыта)
    assert G.sost(g.c, 'servisy_schet_oshibka_ts') is None
    ne_ok = dict(ok=False, oshibka='расход по сервисам не читается: чтение 429 429')
    skazano = []
    for k in (1, 20, 31, 32, 12 * 60):
        skazano += [k for _ in k3_servisy(g.tik(T0 + timedelta(minutes=k), [], servisy_schet=ne_ok))]
    assert skazano == [31], skazano                                                             # начало на 1-й минуте, сказано на 31-й, один раз


def test_gpt_povtor_po_prezhnemu_raz_v_6_chasov(g):
    ne_ok = dict(ok=False, oshibka='счёт токенов не читается')
    chasy = []
    for k in [0, 10, 11, 6 * 60, 6 * 60 + 10, 6 * 60 + 11, 12 * 60 + 11]:
        r = g.tik(T0 + timedelta(minutes=k), [], gpt_schet=ne_ok)
        chasy += [k for x in r['stroki'] if getattr(x, 'k', None) == 'К3' and 'GPT' in x]
    assert chasy == [10, 6 * 60 + 10, 12 * 60 + 11]           # с 10-й минуты, потом не раньше чем через 6 ч после сказанного (10-я + 360 = 370-я), и снова


def test_udachnoe_chtenie_s_vozrastom_ne_davit_soobshchenie(g):
    ok_starshee = dict(ok=True, mesyac={}, vozrast_s=5 * 3600)
    for k in (0, 31, 120, 300):
        assert k3_servisy(g.tik(T0 + timedelta(minutes=k), [], servisy_schet=ok_starshee)) == []


# ── Z113 2.3: разброс пауз после сбоя (чтобы несколько читателей не ломились в одну секунду); Retry-After соблюдён всегда ──────────────────────

def _pauza(k):
    return (datetime.fromisoformat(k["sled"]) - datetime.fromisoformat(k["ts"])).total_seconds()


def test_shum_pauzy_tolko_vverh_i_ne_bolshe_20_procentov_a_bez_nego_tochno():
    t = AZ.SERVISY_POVTOR_429_S
    assert _pauza(AZ.schet_servisov_zhivoj(Az(e429()), OBL, None, m(0))) == t                                          # без источника разброса — точно
    assert _pauza(AZ.schet_servisov_zhivoj(Az(e429()), OBL, None, m(0), shum=lambda n, p: 0.0)) == t
    assert _pauza(AZ.schet_servisov_zhivoj(Az(e429()), OBL, None, m(0), shum=lambda n, p: 1.0)) == pytest.approx(t * 1.2)
    assert _pauza(AZ.schet_servisov_zhivoj(Az(e429()), OBL, None, m(0), shum=lambda n, p: 5.0)) == pytest.approx(t * 1.2)    # лишнее обрезано
    assert _pauza(AZ.schet_servisov_zhivoj(Az(e429()), OBL, None, m(0), shum=lambda n, p: -3.0)) == t                       # вниз — никогда


def test_retry_after_azure_ne_narushaetsya_shumom():
    k = AZ.schet_servisov_zhivoj(Az(e429(1500)), OBL, None, m(0), shum=lambda n, p: 0.0)
    assert _pauza(k) == 1500                                                                                          # просит 25 минут — не меньше
    k = AZ.schet_servisov_zhivoj(Az(e429(1500)), OBL, None, m(0), shum=lambda n, p: 1.0)
    assert _pauza(k) >= 1500


def test_shum_storozha_ravnyj_na_odnom_vhode_i_raznyj_na_raznyh_sekundah():
    a, b = G.SHUM(m(0), 1), G.SHUM(m(0), 1)
    assert a == b and 0.0 <= a <= 1.0
    assert len({G.SHUM(m(0) + timedelta(seconds=s), 1) for s in range(20)}) > 10                                       # у разных читателей — разный
