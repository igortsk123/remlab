"""Контроллер Azure, шаг 0 (Z113, план azure-01 §6): пробный режим без Azure, без трат, без ключей."""
import json
import os
import re
import sqlite3
import sys
import threading
from datetime import datetime, timedelta, timezone

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
PAPKA = os.path.join(KORNI, 'tools', 'azure', 'kontroller')
sys.path.insert(0, PAPKA)
import ceny as C  # noqa: E402
import kontroller as K  # noqa: E402
import porogi as P  # noqa: E402

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def vm(sku, cena, spot=True):
    return dict(armRegionName='uksouth', type='Consumption', serviceName='Virtual Machines', productName='Virtual Machines Dasv5 Series',
                armSkuName=sku, skuName=sku.replace('Standard_', '').replace('_', ' ') + (' Spot' if spot else ''), retailPrice=cena,
                unitOfMeasure='1 Hour', meterName='x')


ITEMS = [dict(vm('Standard_NC24ads_A100_v4', 0.93), productName='NCads A100 v4 Series Linux'),   # у A100 нет приставки «Virtual Machines» (живой прайс 22.12)
         dict(vm('Standard_NC24ads_A100_v4', 1.16), productName='NCads A100 v4 Series Windows'),
         dict(vm('Standard_NC24ads_A100_v4', 0.5), type='DevTestConsumption'),
         vm('Standard_NC24ads_A100_v4', 4.59, False), vm('Standard_NV36ads_A10_v5', 0.74), vm('Standard_NV18ads_A10_v5', 0.37),
         vm('Standard_D8as_v5', 0.07392), vm('Standard_D4as_v5', 0.03696), vm('Standard_NC48ads_A100_v4', 1.87),
         dict(vm('Standard_D4as_v5', 0.384, False), productName='Dasv5 Series Cloud Services'),        # Cloud Services — не та цена
         dict(vm('Standard_D8as_v5', 0.9), productName='Virtual Machines Dasv5 Series Windows'),
         dict(serviceName='Azure Container Apps', armRegionName='uksouth', type='Consumption', meterName='Standard vCPU Active Usage',
              retailPrice=3.4e-05, unitOfMeasure='1 Second'),
         dict(serviceName='Azure Container Apps', armRegionName='uksouth', type='Consumption', meterName='Standard Memory Active Usage',
              retailPrice=4e-06, unitOfMeasure='1 GiB Second')]


def puls(tmp_path, ts=NOW, ok=True, porogi=None, rezhim='boevoj', **dop):
    p = tmp_path / 'heartbeat'
    pulse = dict(ts=ts.isoformat(), rezhim=rezhim, azure_ok=ok, porogi_sha=P.otpechatok(porogi or P.PO_UMOLCHANIYU), **dop)
    if rezhim is None:                                   # старый пульс пробного сторожа — поля нет
        del pulse['rezhim']
    p.write_text(json.dumps(pulse))
    return str(p)


@pytest.fixture
def gotov(tmp_path):
    """База, где всё на месте: цены, сроки, баланс, свежий счёт, пульс сторожа — отказ может дать только сама заявка."""
    c = K.otkryt(str(tmp_path / 'k.sqlite'))
    C.zapisat(c, (NOW - timedelta(hours=1)).isoformat(), C.razobrat(ITEMS))
    K.vvesti(c, 'sroki', dict(start='2026-12-20T00:00:00+00:00', konec='2027-12-20T00:00:00+00:00'), NOW)
    K.vvesti(c, 'balans', dict(summa=5000, data='2026-12-23T00:00:00+00:00'), NOW)
    c.execute('INSERT INTO schet VALUES (?,?,0)', ((NOW - timedelta(minutes=5)).isoformat(), 0))
    return c, puls(tmp_path)


def z(**kw):
    d = dict(vid='gpu_vm', sku='Standard_NC24ads_A100_v4', spot=True, chasy=2, zadacha='Z113')
    d.update(kw)
    return d


def test_ceny_razbor_tolko_linux_vm():
    s = {(a, b): p for a, b, p, _ in C.razobrat(ITEMS)}
    assert s[('Standard_D4as_v5', 1)] == 0.03696 and ('Standard_D4as_v5', 0) not in s     # Cloud Services 0,384 не взят
    assert s[('Standard_D8as_v5', 1)] == 0.07392                                          # Windows 0,9 не перебил
    assert s[('Standard_NC24ads_A100_v4', 1)] == 0.93                                     # Linux без приставки взят; Windows и DevTest — нет
    assert s[('ca_vcpu_s', 0)] == 3.4e-05 and s[('ca_gib_s', 0)] == 4e-06


def test_razreshil_by_i_rezerv(gotov):
    c, pu = gotov
    r = K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, pu)
    assert r['reshenie'] == 'разрешил бы' and r['prichiny'] == [] and r['rezerv'] == pytest.approx(1.86)
    r = K.zayavka(c, dict(vid='ci_ca', chasy=0.5, zadacha='Z117', vcpu=2, gib=4), NOW, P.PO_UMOLCHANIYU, pu)
    assert r['reshenie'] == 'разрешил бы' and r['rezerv'] == pytest.approx((2 * 3.4e-05 + 4 * 4e-06) * 1800)


def test_zakryto_po_umolchaniyu(tmp_path):
    """Пустая база, нет пульса: отказ со всеми причинами сразу."""
    c = K.otkryt(str(tmp_path / 'k.sqlite'))
    r = K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, str(tmp_path / 'net'))
    t = ' | '.join(r['prichiny'])
    assert r['reshenie'] == 'отказал бы'
    for slovo in ('сторож молчит', 'нет дат кредита', 'нет баланса', 'счёт Azure', 'нет свежей цены'):
        assert slovo in t


@pytest.mark.parametrize('kak, slovo', [
    (dict(ts=NOW - timedelta(minutes=3)), 'сторож молчит'),
    (dict(ok=False), 'не читает Azure'),
    (dict(porogi=dict(P.PO_UMOLCHANIYU, chas=9)), 'пороги сторожа'),
    (dict(rezhim='proba'), 'не в боевом режиме (proba)'),
    (dict(rezhim='chitat'), 'не в боевом режиме (chitat)'),
    (dict(rezhim=None), 'не в боевом режиме (режим не известен)'),
    (dict(rezhim='BOEVOJ'), 'не в боевом режиме (режим не известен)'),
    (dict(rezhim=['boevoj']), 'не в боевом режиме (режим не известен)'),
])
def test_puls_storozha(gotov, tmp_path, kak, slovo):
    c, _ = gotov
    r = K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, puls(tmp_path, **kak))
    assert r['reshenie'] == 'отказал бы' and any(slovo in x for x in r['prichiny'])


def test_puls_boevogo_storozha_zayavka_prohodit(gotov, tmp_path):
    """Контроль к отказам выше: боевой сторож с верными порогами — отказа из-за пульса нет."""
    c, _ = gotov
    r = K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, puls(tmp_path, rezhim='boevoj'))
    assert not any('сторож' in x for x in r['prichiny'])
    assert K.puls_storozha(puls(tmp_path, rezhim='boevoj'), NOW, P.PO_UMOLCHANIYU) is None


def _prichiny_ogr(r):
    return [x for x in r['prichiny'] if 'ограниченный контроль' in x]


def test_ogranichennyj_kontrol_otkazyvaet_tolko_gruppe_kotoruyu_ne_vidno(gotov, tmp_path):
    """Z113 2.3 (P0-2): сторож не читает счёт GPU-группы ≥ 30 мин → новые дорогие операции этой группы — отказ с причиной; соседние группы живут."""
    c, _ = gotov
    pl = puls(tmp_path, ogranichen={'gpu': 'потолки сервисов по счёту Azure не работают уже 31 мин'})
    r = K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, pl)
    assert r['reshenie'] == 'отказал бы' and len(_prichiny_ogr(r)) == 1 and 'группы «gpu»' in _prichiny_ogr(r)[0] and 'не работают уже 31 мин' in _prichiny_ogr(r)[0]
    r2 = K.zayavka(c, z(vid='cpu_vm', sku='Standard_D8as_v5'), NOW, P.PO_UMOLCHANIYU, pl)
    assert _prichiny_ogr(r2) == []                                                       # cpu не ограничена
    assert K.status(c, NOW, P.PO_UMOLCHANIYU, pl)['ogranichen'] == {'gpu': 'потолки сервисов по счёту Azure не работают уже 31 мин'}


def test_ogranichennyj_kontrol_net_polya_ili_pusto_ne_meshaet_a_negodnoe_ogranichivaet_vse(gotov, tmp_path):
    c, _ = gotov
    for dop in ({}, dict(ogranichen={})):
        r = K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, puls(tmp_path, **dop))
        assert _prichiny_ogr(r) == [], dop
    for plokho in ('gpu', ['gpu'], {'gpu': 5}, {'gpu': None}, None):
        for vid, sku in (('gpu_vm', 'Standard_NC24ads_A100_v4'), ('cpu_vm', 'Standard_D8as_v5'), ('gpt', None)):
            r = K.zayavka(c, z(vid=vid, sku=sku, chasy=1), NOW, P.PO_UMOLCHANIYU, puls(tmp_path, ogranichen=plokho))
            assert len(_prichiny_ogr(r)) == 1 and 'не читается' in _prichiny_ogr(r)[0], (plokho, vid, r['prichiny'])


def test_puls_rezhim_ne_boevoj_ostanavlivaet_novye_zayavki_v_status(gotov, tmp_path):
    c, _ = gotov
    st = K.status(c, NOW, P.PO_UMOLCHANIYU, puls(tmp_path, rezhim='chitat'))
    assert st['novye_zayavki'] == 'стоп'


def test_cena_ustarela_i_spot_dorozhe(gotov, tmp_path):
    c, _ = gotov
    later = NOW + timedelta(hours=24)
    c.execute('INSERT INTO schet VALUES (?,?,0)', (later.isoformat(), 0))
    K.vvesti(c, 'balans', dict(summa=5000, data=later.isoformat()), later)
    r = K.zayavka(c, z(), later, P.PO_UMOLCHANIYU, puls(tmp_path, ts=later))
    assert any('нет свежей цены' in x for x in r['prichiny'])
    C.zapisat(c, later.isoformat(), [('Standard_NC24ads_A100_v4', 1, 1.5, '1 Hour')])
    r = K.zayavka(c, z(), later, P.PO_UMOLCHANIYU, puls(tmp_path, ts=later))
    assert any('дороже предела' in x for x in r['prichiny'])


@pytest.mark.parametrize('zap, slovo', [
    (z(sku='Standard_NC40ads_H100_v5'), 'не из списка'),
    (z(vid='cpu_vm', sku='Standard_NC24ads_A100_v4'), 'не из списка'),
    (z(chasy=7), 'больше предела 6'),
    (z(vid='ci_vm', sku='Standard_D8as_v5', chasy=4), 'больше предела 3'),
    (dict(vid='ci_ca', chasy=2, zadacha='Z117'), 'больше предела 1.5'),
    (dict(vid='ci_ca', chasy=1, zadacha='Z117', vcpu=8, gib=16), 'контейнер'),
    (z(zadacha=None), 'нет задачи'),
    (dict(vid='gpt', chasy=1, zadacha='Z1'), 'maks_doll'),
    (dict(vid='gpt', chasy=1, zadacha='Z1', maks_doll=25), 'GPT за сутки'),
    (z(vid='vm_kakaya_to'), 'неизвестный вид'),
])
def test_otkaz_po_zayavke(gotov, zap, slovo):
    c, pu = gotov
    r = K.zayavka(c, zap, NOW, P.PO_UMOLCHANIYU, pu)
    assert r['reshenie'] == 'отказал бы' and any(slovo in x for x in r['prichiny']), r


def test_parallelnost_imitaciej(gotov):
    c, pu = gotov
    assert K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, pu, imitaciya=True)['reshenie'] == 'разрешил бы'
    r = K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, pu, imitaciya=True)
    assert any('A100 уже 1' in x for x in r['prichiny'])                                  # A100 — не больше одной
    assert K.zayavka(c, z(sku='Standard_NV36ads_A10_v5'), NOW, P.PO_UMOLCHANIYU, pu, imitaciya=True)['reshenie'] == 'разрешил бы'
    r = K.zayavka(c, z(sku='Standard_NV18ads_A10_v5'), NOW, P.PO_UMOLCHANIYU, pu, imitaciya=True)
    assert any('видеокарт уже 2' in x for x in r['prichiny'])
    for _ in range(4):
        K.zayavka(c, dict(vid='ci_ca', chasy=1, zadacha='Z117'), NOW, P.PO_UMOLCHANIYU, pu, imitaciya=True)
    r = K.zayavka(c, dict(vid='ci_ca', chasy=1, zadacha='Z117'), NOW, P.PO_UMOLCHANIYU, pu, imitaciya=True)
    assert any('контейнеров-раннеров уже 4' in x for x in r['prichiny'])
    pervaya = c.execute("SELECT id FROM zayavki WHERE razreshil_by=1 AND sku='Standard_NC24ads_A100_v4'").fetchone()[0]
    K.zakryt(c, pervaya, 1.2, NOW)                                                        # машина ушла — место свободно
    assert K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, pu)['reshenie'] == 'разрешил бы'   # A100 снова можно: видеокарт 1 (A10), A100 0


def test_sutki_i_potolok_servisa(gotov, tmp_path):
    c, _ = gotov
    for h in range(4):                                                                    # GPT 4 × 18 позавчера: в месяц, не в сутки
        c.execute("INSERT INTO zayavki(ts, vid, servis, rezerv, razreshil_by, prichiny, imitaciya, zakryta_ts, fakt) "
                  "VALUES (?, 'gpt', 'gpt', 18, 1, '[]', 1, ?, 18)", ((NOW - timedelta(days=2, hours=h)).isoformat(), NOW.isoformat()))
    s = K.sostoyanie(c, NOW, P.PO_UMOLCHANIYU, puls(tmp_path))
    assert s['servisy']['gpt'] == pytest.approx(72) and s['sutki'] == 0
    p = json.loads(json.dumps(P.PO_UMOLCHANIYU))
    p['potolki']['gpt'] = 80
    r = K.zayavka(c, dict(vid='gpt', chasy=1, zadacha='Z1', maks_doll=10), NOW, p, puls(tmp_path, porogi=p))
    assert any('потолок «gpt»' in x for x in r['prichiny'])
    p['sutki_myagko'] = 5
    r = K.zayavka(c, z(chasy=6), NOW, p, puls(tmp_path, porogi=p))
    assert any('за сутки станет' in x for x in r['prichiny'])


def test_mesyac_blok_i_ostatok(gotov, tmp_path):
    c, pu = gotov
    c.execute("INSERT INTO zayavki(ts, vid, servis, klass, rezerv, razreshil_by, prichiny, imitaciya, zakryta_ts, fakt) "
              "VALUES (?, 'gpu_vm', 'gpu', 'a100', 1700, 1, '[]', 1, ?, 1700)", ((NOW - timedelta(days=2)).isoformat(), NOW.isoformat()))
    r = K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, pu)
    assert any('месяц с запасом' in x for x in r['prichiny'])                              # (1700 + 1,86) × 1,1 > 1800
    K.vvesti(c, 'balans', dict(summa=120.2, data=NOW.isoformat()), NOW)   # контейнер на час 0,3 → ниже запаса 120
    r = K.zayavka(c, dict(vid='ci_ca', chasy=1, zadacha='Z117'), NOW, P.PO_UMOLCHANIYU, pu)
    assert any('остаток кредита' in x for x in r['prichiny'])


def test_srok_kredita_i_pauza(gotov):
    c, pu = gotov
    K.vvesti(c, 'sroki', dict(start='2026-12-20T00:00:00+00:00', konec=(NOW + timedelta(days=1)).isoformat()), NOW)
    K.vvesti(c, 'pauza', dict(vkl=True), NOW)
    r = K.zayavka(c, z(), NOW, P.PO_UMOLCHANIYU, pu)
    assert any('до конца кредита' in x for x in r['prichiny']) and 'пауза владельца' in r['prichiny']
    st = K.status(c, NOW, P.PO_UMOLCHANIYU, pu)
    assert st['novye_zayavki'] == 'стоп' and 'до конца кредита ≤ 1 дн.' in st['preduprezhdeniya']


def test_mesyac_30_dnej_ot_starta():
    s = datetime(2026, 12, 20, tzinfo=timezone.utc)
    assert K.nachalo_mesyaca(s, s + timedelta(days=29)) == s
    assert K.nachalo_mesyaca(s, s + timedelta(days=31)) == s + timedelta(days=30)


def test_dva_na_poslednij_dollar(gotov, tmp_path):
    """Две заявки одновременно на последний запас — проходит одна (BEGIN IMMEDIATE)."""
    c, pu = gotov
    K.vvesti(c, 'balans', dict(summa=123, data=NOW.isoformat()), NOW)                      # запас 120: влезает одна по 1,86
    put = str(tmp_path / 'k.sqlite')
    res = []

    def odna():
        with sqlite3.connect(put, timeout=30, isolation_level=None) as cc:
            res.append(K.zayavka(cc, z(), NOW, P.PO_UMOLCHANIYU, pu, imitaciya=True)['reshenie'])
    t = [threading.Thread(target=odna) for _ in range(2)]
    [x.start() for x in t]
    [x.join() for x in t]
    assert sorted(res) == ['отказал бы', 'разрешил бы']


def test_porogi_sutki_gpu_z151_s1():
    """Z151-s1 (владелец: «видеокарты 30 долл. в сутки»): ключ sutki_gpu — по умолчанию 30, коридор (0, 100], ключ НЕОБЯЗАТЕЛЕН (приёмка a16 31.12: файл, записанный до Z151, годен — выкладка в любом порядке),
    не число / true / 0 / выше коридора — негоден; свободный от sutki_myagko (видеокарты — свой предел, а не часть общего)."""
    assert P.PO_UMOLCHANIYU['sutki_gpu'] == 30 and P.KORIDOR['sutki_gpu'] == 100
    assert P.proverit(dict(P.PO_UMOLCHANIYU, sutki_gpu=100)) == [] and P.proverit(dict(P.PO_UMOLCHANIYU, sutki_gpu=0.5)) == []
    for plokho in (0, -1, 100.01, 101, True, '30', None):
        assert P.proverit(dict(P.PO_UMOLCHANIYU, sutki_gpu=plokho)), plokho
    bez = {k: v for k, v in P.PO_UMOLCHANIYU.items() if k != 'sutki_gpu'}
    assert P.proverit(bez) == [] and P.porog(bez, 'sutki_gpu') == 30 and P.porog(dict(bez, sutki_gpu=12), 'sutki_gpu') == 12   # старый файл годен, умолчание 30
    assert any('нет' in o and 'mesyac' in o for o in P.proverit({k: v for k, v in bez.items() if k != 'mesyac'}))               # остальные ключи по-прежнему обязательны
    assert any('лишние' in o and 'zzz' in o for o in P.proverit(dict(bez, zzz=1)))                                                 # лишние по-прежнему негодны
    assert P.NOVYE_S_UMOLCHANIEM == {'sutki_gpu': P.PO_UMOLCHANIYU['sutki_gpu']}                                                  # умолчание и таблица умолчаний не расходятся
    assert P.proverit(dict(P.PO_UMOLCHANIYU, sutki_gpu=90, sutki_myagko=75)) == []            # предел видеокарт не привязан к общему суточному
    assert P.otpechatok(P.PO_UMOLCHANIYU) != P.otpechatok(dict(P.PO_UMOLCHANIYU, sutki_gpu=31))
    assert 'sutki_gpu' not in P.NE_ISPOLNYAETSYA                                               # Z151-s2: исполняется сторожем (sutki_gpu_nad_predelom), на экране бота — пункт и кнопка


def test_porogi_koridor():
    assert P.proverit(P.PO_UMOLCHANIYU) == []
    for kl, v in [('mesyac', 2500), ('sutki_zhestko', 0), ('chas', True)]:
        assert P.proverit(dict(P.PO_UMOLCHANIYU, **{kl: v}))
    assert P.proverit(dict(P.PO_UMOLCHANIYU, lishnij=1))
    assert P.proverit(dict(P.PO_UMOLCHANIYU, blok_novyh=1950))                             # блок выше аварийного
    p = json.loads(json.dumps(P.PO_UMOLCHANIYU))
    p['potolki']['gpu'] = 5000
    assert P.proverit(p)


def test_status_i_cli(gotov, tmp_path, capsys):
    c, pu = gotov
    c.close()
    b = str(tmp_path / 'k.sqlite')
    pf = str(tmp_path / 'porogi.json')
    open(pf, 'w', encoding='utf-8').write(json.dumps(P.PO_UMOLCHANIYU))
    rc = K.main(['--baza', b, '--porogi', pf, '--puls', pu, '--sejchas', NOW.isoformat(), 'zayavka', '--vid', 'ci_vm', '--sku', 'Standard_D8as_v5', '--chasy', '1', '--zadacha', 'Z117'])
    assert rc == 0 and json.loads(capsys.readouterr().out)['reshenie'] == 'разрешил бы'
    assert K.main(['--baza', b, '--porogi', pf, '--puls', pu, '--sejchas', NOW.isoformat(), 'status']) == 0
    st = json.load(open(tmp_path / 'status.json', encoding='utf-8'))
    assert st['rezhim'] == 'proba' and st['novye_zayavki'] == 'можно' and st['poslednie'][0]['reshenie'] == 'разрешил бы'


def test_bez_azure_i_bez_klyuchej():
    """Шаг 0: ни API управления Azure, ни входа, ни файла доступа, ни переменных ключей в коде контроллера."""
    for f in os.listdir(PAPKA):
        if f.endswith('.py'):
            t = open(os.path.join(PAPKA, f), encoding='utf-8').read()
            for zapret in ('management.azure.com', 'login.microsoftonline', 'azure.env', 'AZURE_CLIENT_SECRET', 'remlab-azure-bot', 'subprocess'):
                assert zapret not in t, (f, zapret)
            assert not re.search(r'^\s*(import|from)\s+azure', t, re.M), f


# ── переключатели сервисов (совет 25.12, шаг 5) ───────────────────────────────────────────────────────────────────────────────────────────
def test_servisy_vkl_v_porogah_dopustimye_i_nedopustimye_znacheniya():
    ok = dict(P.PO_UMOLCHANIYU, servisy_vkl={"acr": False, "gpu": True, "postgres": False})
    assert P.proverit(ok) == [] and P.servis_vklyuchen(ok, "acr") is False and P.servis_vklyuchen(ok, "gpu") is True and P.servis_vklyuchen(ok, "blob") is True
    assert P.servis_vklyuchen(P.PO_UMOLCHANIYU, "acr") is True and P.servis_vklyuchen({}, "acr") is True and P.servis_vklyuchen(None, "acr") is True
    for plokho in ({"net_takogo": False}, {"acr": 0}, {"acr": "false"}, {"diski": False}, {"gpu_a100": False}, [], "acr", None):
        assert P.proverit(dict(P.PO_UMOLCHANIYU, servisy_vkl=plokho)), plokho
    assert P.servis_vklyuchen(dict(P.PO_UMOLCHANIYU, servisy_vkl="net"), "acr") is True                  # негодное значение не выключает молча — файл всё равно отвергнет proverit


def test_zayavka_na_vyklyuchennyj_servis_otkaz_a_na_vklyuchennyj_net(gotov, tmp_path):
    c, _ = gotov
    pv = dict(P.PO_UMOLCHANIYU, servisy_vkl={"gpu": False})
    r = K.zayavka(c, z(), NOW, pv, puls(tmp_path, porogi=pv))
    assert r["reshenie"] == "отказал бы" and any("сервис «gpu» выключен владельцем" in x for x in r["prichiny"]), r
    r2 = K.zayavka(c, dict(vid="cpu_vm", sku="Standard_D8as_v5", chasy=1, zadacha="Z113"), NOW, pv, puls(tmp_path, porogi=pv))
    assert not any("выключен владельцем" in x for x in r2["prichiny"])                                  # cpu не выключен — отказа из-за переключателя нет
    pn = dict(P.PO_UMOLCHANIYU, servisy_vkl={"gpu": True})                                              # включили обратно
    r3 = K.zayavka(c, z(), NOW, pn, puls(tmp_path, porogi=pn))
    assert r3["reshenie"] == "разрешил бы" and r3["prichiny"] == []


# ── Z113 2.1 (P0-3): нет файла порогов / порча / подмена — зашитые числа не отдаём, заказов нет ─────────────────────────────────────────────
def test_zagruzit_bez_puti_i_bez_fajla_ne_otdayot_zashitye_chisla(tmp_path):
    for plokho in (None, ''):
        with pytest.raises(ValueError, match='обязателен'):
            P.zagruzit(plokho)
    with pytest.raises(FileNotFoundError):
        P.zagruzit(str(tmp_path / 'net-takogo.json'))


def test_zagruzit_isporchennyj_i_podmenyonnyj_fajl_otkazyvaet(tmp_path):
    f = tmp_path / 'p.json'
    f.write_text('{"mesyac": 2000, ', encoding='utf-8')                               # порча: JSON оборван
    with pytest.raises(ValueError):
        P.zagruzit(str(f))
    for podmena in (dict(P.PO_UMOLCHANIYU, mesyac=99999), {k: v for k, v in P.PO_UMOLCHANIYU.items() if k != 'avariya'}, dict(P.PO_UMOLCHANIYU, lishnij=1), []):
        f.write_text(json.dumps(podmena), encoding='utf-8')                            # подмена: число вне коридора, нет ключа, лишний ключ, не словарь
        with pytest.raises((ValueError, TypeError)):
            P.zagruzit(str(f))
    f.write_text(json.dumps(P.PO_UMOLCHANIYU), encoding='utf-8')
    assert P.zagruzit(str(f)) == P.PO_UMOLCHANIYU                                      # годный файл читается


def test_kontroller_bez_porogov_zayavki_ne_beryot_i_nichego_ne_pishet(gotov, tmp_path, capsys, monkeypatch):
    c, pu = gotov
    c.close()
    monkeypatch.delenv('GUARD_POROGI', raising=False)
    b = str(tmp_path / 'novaya-baza.sqlite')
    argv = ['--baza', b, '--puls', pu, '--sejchas', NOW.isoformat(), 'zayavka', '--vid', 'ci_vm', '--sku', 'Standard_D8as_v5', '--chasy', '1', '--zadacha', 'Z117']
    assert K.main(argv) == 2                                                           # пути нет вовсе
    assert K.main(['--porogi', str(tmp_path / 'net.json')] + argv) == 2                # файла нет
    isporchen = tmp_path / 'p.json'
    isporchen.write_text('не json', encoding='utf-8')
    assert K.main(['--porogi', str(isporchen)] + argv) == 2                            # файл испорчен
    oshibki = capsys.readouterr().err
    assert oshibki.count('пороги не прочитаны') == 3 and '"reshenie": "отказ"' in oshibki
    assert not os.path.exists(b)                                                       # заявка не записана: базы заявок даже не появилось
    monkeypatch.setenv('GUARD_POROGI', str(isporchen))
    assert K.main(argv) == 2                                                           # путь из окружения тоже проверяется


def _gpt_rezervy(monkeypatch, tmp_path, rezhim=None, soderzhimoe=None):
    put = tmp_path / 'gpt-rezervy.json'
    if soderzhimoe is not None:
        put.write_text(soderzhimoe if isinstance(soderzhimoe, str) else json.dumps(soderzhimoe))
    if rezhim:
        (tmp_path / 'gpt-rezervy.json.rezhim').write_text(rezhim)
    monkeypatch.setattr(K, 'GPT_REZERVY', str(put))


OTKRYTYE = {'a': dict(status='otkryt', summa=14.0), 'b': dict(status='otkryt', summa=11.0), 'c': dict(status='zakryt', summa=9.0, fakt=1.0), 'd': dict(status='otpushchen', summa=7.0)}


def test_gpt_rezervy_chitayutsya_tolko_otkrytye_i_rezhim_po_umolchaniyu_schitaet(monkeypatch, tmp_path):
    _gpt_rezervy(monkeypatch, tmp_path, None, OTKRYTYE)
    assert K.gpt_rezervy() == dict(otkryto=2, summa=25.0, rezhim='schitaet', oshibka=None)
    _gpt_rezervy(monkeypatch, tmp_path, 'мусор', OTKRYTYE)
    assert K.gpt_rezervy()['rezhim'] == 'schitaet'
    assert K.gpt_rezervy(str(tmp_path / 'net-takogo.json')) == dict(otkryto=0, summa=0.0, rezhim='schitaet', oshibka=None)
    _gpt_rezervy(monkeypatch, tmp_path, 'otkazy', '{plohoj')
    assert K.gpt_rezervy()['oshibka'] == 'файл резервов GPT не читается'
    _gpt_rezervy(monkeypatch, tmp_path, 'otkazy', json.dumps({'a': 5}))
    assert K.gpt_rezervy()['oshibka']


def test_gpt_otkrytye_rezervy_v_rezhime_schitaet_tolko_na_ekrane(gotov, monkeypatch, tmp_path):
    c, pu = gotov
    _gpt_rezervy(monkeypatch, tmp_path, 'schitaet', OTKRYTYE)
    r = K.zayavka(c, dict(vid='gpt', chasy=1, zadacha='Z1', maks_doll=10), NOW, P.PO_UMOLCHANIYU, pu)
    assert r['reshenie'] == 'разрешил бы', r
    st = K.status(c, NOW, P.PO_UMOLCHANIYU, pu)
    assert st['gpt_rezerv'] == dict(otkryto=2, summa=25.0, rezhim='schitaet', oshibka=None)


def test_gpt_otkrytye_rezervy_v_rezhime_otkazy_derzhat_dengi_i_ispochennyj_fajl_otkaz(gotov, monkeypatch, tmp_path):
    c, pu = gotov
    _gpt_rezervy(monkeypatch, tmp_path, 'otkazy', OTKRYTYE)
    r = K.zayavka(c, dict(vid='gpt', chasy=1, zadacha='Z1', maks_doll=10), NOW, P.PO_UMOLCHANIYU, pu)
    assert r['reshenie'] == 'отказал бы' and any('с открытыми запросами (2 на 25.00) станет 35.00' in x for x in r['prichiny']), r
    _gpt_rezervy(monkeypatch, tmp_path, 'otkazy', '{plohoj')
    r = K.zayavka(c, dict(vid='gpt', chasy=1, zadacha='Z1', maks_doll=1), NOW, P.PO_UMOLCHANIYU, pu)
    assert r['reshenie'] == 'отказал бы' and any('резервов GPT не читается — закрыто по умолчанию' in x for x in r['prichiny']), r
    _gpt_rezervy(monkeypatch, tmp_path, 'otkazy', {})
    assert K.zayavka(c, dict(vid='gpt', chasy=1, zadacha='Z1', maks_doll=10), NOW, P.PO_UMOLCHANIYU, pu)['reshenie'] == 'разрешил бы'


def test_sutki_gpu_umolchanie_sstorozha_sovpadaet_s_kontrollerom():
    """Сторож в /opt автономен: его копия числа 30 не должна разойтись с kontroller/porogi (приёмка a16 31.12)."""
    import os
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from test_azure_storozh import G
    assert G.SUTKI_GPU_PO_UMOLCHANIYU == P.NOVYE_S_UMOLCHANIEM['sutki_gpu']
