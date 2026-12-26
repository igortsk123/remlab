"""Z113: ежедневная проверка квот видеокарт Azure (tools/azure/kvoty/kvoty_storozh.py) — без сети и без ключей."""
import copy
import json
import os
import sys
from datetime import datetime, timezone

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'kvoty'))
import kvoty_storozh as K  # noqa: E402

SUB = 'sub-test'
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=timezone.utc)
A100 = 'standardNCADSA100v4Family'


class Mir:
    """Подставной Azure: usages по регионам, заявки по регионам, обращения и их переписка."""

    def __init__(self):
        self.usages = {r: {'lowPriorityCores': 3, A100: 0, 'standardNVADSA10v5Family': 0, 'cores': 65} for r in K.REGIONY}
        self.zayavki = {}
        self.obrasheniya = {}                 # id → dict(createdDate, status, title, otvety=[(napravlenie, tekst)])
        self.padaet = set()                   # части пути, при которых Azure отвечает 500
        self.vyzovy = []

    def get(self, put, api):
        self.vyzovy.append(put)
        if any(p in put for p in self.padaet):
            return 500, {}
        for r in K.REGIONY:
            if put.endswith(f'locations/{r}/usages'):
                return 200, {'value': [{'name': {'value': n}, 'limit': v, 'currentValue': 0} for n, v in self.usages[r].items()]}
            if put.endswith(f'locations/{r}/providers/Microsoft.Quota/quotaRequests'):
                return 200, {'value': [{'name': 'x', 'properties': dict(requestSubmitTime=z[0], provisioningState=z[1], message=z[2],
                                                                        value=[{'resourceName': z[3]}])} for z in self.zayavki.get(r, [])]}
        if put.endswith('supportTickets'):
            return 200, {'value': [{'name': i, 'properties': dict(createdDate=o['createdDate'], status=o['status'], title=o['title'], supportTicketId=o.get('nomer', ''))} for i, o in self.obrasheniya.items()]}
        for i, o in self.obrasheniya.items():
            if put.endswith(f'supportTickets/{i}/communications'):
                return 200, {'value': [{'properties': dict(createdDate=f'2026-12-2{n}T10:00:00Z', communicationDirection=d, body=t)} for n, (d, t) in enumerate(o['otvety'])]}
        return 404, {}


def zapusk(mir, tmp_path, otpravit_fn=None, proba=False):
    vyvod = []
    rc = K.rabota(mir.get, SUB, str(tmp_path), NOW, otpravit_fn, proba, pechat=vyvod.append)
    return rc, '\n'.join(vyvod)


def pervyj_snimok(tmp_path, mir=None):
    mir = mir or Mir()
    rc, out = zapusk(mir, tmp_path)
    assert rc == 0 and 'первый снимок' in out
    return mir


def test_pervyj_zapusk_pishet_snimok_i_molchit(tmp_path):
    pervyj_snimok(tmp_path)
    s = json.load(open(tmp_path / 'snimok.json', encoding='utf-8'))
    assert set(s['kvoty']) == set(K.REGIONY) and s['kvoty']['swedencentral']['spot'] == 3
    assert s['kvoty']['swedencentral']['obychnye'] == {A100.lower(): 0, 'standardnvadsa10v5family': 0}


def test_bez_izmenenij_molchit_i_ne_otpravlyaet(tmp_path):
    mir = pervyj_snimok(tmp_path)
    otpr = []
    rc, out = zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert rc == 0 and out == '' and otpr == []


def test_kvota_a100_stala_bolshe_nulya_soobshchenie(tmp_path):
    mir = pervyj_snimok(tmp_path)
    mir.usages['swedencentral'][A100] = 24
    otpr = []
    rc, _ = zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert rc == 0 and len(otpr) == 1
    assert 'swedencentral' in otpr[0] and 'A100 80 ГБ' in otpr[0] and '0 → 24' in otpr[0] and 'одобрили' in otpr[0]
    rc, out = zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)       # тот же снимок: второй раз не пишем
    assert rc == 0 and len(otpr) == 1


def test_spot_kvota_izmenilas(tmp_path):
    mir = pervyj_snimok(tmp_path)
    mir.usages['uksouth']['lowPriorityCores'] = 24
    otpr = []
    zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert len(otpr) == 1 and 'Spot' in otpr[0] and '3 → 24' in otpr[0] and 'uksouth' in otpr[0]


def test_kvota_ne_a_gpu_ne_dayot_shuma(tmp_path):
    mir = pervyj_snimok(tmp_path)
    mir.usages['uksouth']['cores'] = 200
    mir.usages['uksouth']['standardDASv5Family'] = 50
    rc, out = zapusk(mir, tmp_path, otpravit_fn=lambda t: pytest_fail())
    assert rc == 0


def pytest_fail():
    raise AssertionError('сообщения быть не должно')


def test_zayavka_poluchila_status_soobshchenie(tmp_path):
    mir = Mir()
    mir.zayavki['uksouth'] = [('2026-12-25T12:38:04Z', 'Accepted', '', 'STANDARDNCDSRTXPRO6000BSEV6XLFAMILY')]
    pervyj_snimok(tmp_path, mir)
    mir.zayavki['uksouth'] = [('2026-12-25T12:38:04Z', 'Failed', 'Request failed.', 'STANDARDNCDSRTXPRO6000BSEV6XLFAMILY')]
    otpr = []
    zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert len(otpr) == 1 and 'uksouth' in otpr[0] and 'принята, ждёт → не принята' in otpr[0] and 'Request failed.' in otpr[0]


def test_novaya_zayavka_soobshchenie(tmp_path):
    mir = pervyj_snimok(tmp_path)
    mir.zayavki['swedencentral'] = [('2026-12-27T09:00:00Z', 'Succeeded', 'ok', A100.upper())]
    otpr = []
    zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert len(otpr) == 1 and 'Заявка по квоте (swedencentral' in otpr[0] and 'одобрена' in otpr[0]


def test_obrashchenie_zakryto_s_prichinoj_otkaza(tmp_path):
    mir = Mir()
    mir.obrasheniya['t1'] = dict(createdDate='2026-12-23T16:44:27Z', status='Open', title='Quota request for Compute-VM', otvety=[('Outbound', 'Your request was submitted')])
    pervyj_snimok(tmp_path, mir)
    mir.obrasheniya['t1']['status'] = 'Closed'
    mir.obrasheniya['t1']['otvety'].append(('Inbound', '<p>Status Description: Due to very high rates of Spot consumption, Microsoft is unable to approve State: SpotVMNotAllowedForPayGCustomer Current Quota: 3</p>'))
    otpr = []
    zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert len(otpr) == 1 and 'Open → Closed' in otpr[0] and 'SpotVMNotAllowedForPayGCustomer' in otpr[0] and 'от 23.12' in otpr[0]


def test_novoe_obrashchenie_soobshchenie_i_perepiska_ne_chitaetsya_zrya(tmp_path):
    mir = Mir()
    mir.obrasheniya['t1'] = dict(createdDate='2026-12-22T18:17:30Z', status='Closed', title='Quota', otvety=[('Inbound', 'Status Description: no State: SpotVMNotAllowedForPayGCustomer')])
    pervyj_snimok(tmp_path, mir)
    mir.vyzovy.clear()
    zapusk(mir, tmp_path, otpravit_fn=lambda t: pytest_fail())
    assert not any(v.endswith('communications') for v in mir.vyzovy)          # статус тот же, ответ уже прочитан — второй запрос не нужен


def test_oshibka_chteniya_ne_ravna_nolyu_i_ne_ronyaet_kvotu(tmp_path):
    mir = Mir()
    mir.usages['swedencentral'][A100] = 24
    pervyj_snimok(tmp_path, mir)
    mir.padaet = {'locations/swedencentral/usages'}
    mir.usages['swedencentral'][A100] = 0                                      # если бы поверили ошибке как нулю — было бы «уменьшили»
    rc, out = zapusk(mir, tmp_path, otpravit_fn=lambda t: pytest_fail())
    assert rc == 0
    assert json.load(open(tmp_path / 'snimok.json', encoding='utf-8'))['kvoty']['swedencentral']['obychnye'][A100.lower()] == 24


def test_tri_sboya_podryad_odno_soobshchenie_potom_molchim(tmp_path):
    mir = pervyj_snimok(tmp_path)
    mir.padaet = {'Microsoft.Support/supportTickets'}
    otpr = []
    for _ in range(2):
        zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert otpr == []
    zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert len(otpr) == 1 and 'obrasheniya' in otpr[0] and '3 дня подряд' in otpr[0]
    zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert len(otpr) == 1
    mir.padaet = set()
    zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert len(otpr) == 1 and json.load(open(tmp_path / 'snimok.json', encoding='utf-8'))['sboi'] == {}


def test_ne_dostavleno_snimok_ne_obnovlyaetsya_i_soobshchenie_povtoritsya(tmp_path):
    mir = pervyj_snimok(tmp_path)
    mir.usages['francecentral'][A100] = 24
    rc, _ = zapusk(mir, tmp_path, otpravit_fn=lambda t: False)
    assert rc == 2
    assert json.load(open(tmp_path / 'snimok.json', encoding='utf-8'))['kvoty']['francecentral']['obychnye'][A100.lower()] == 0
    otpr = []
    rc, _ = zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert rc == 0 and len(otpr) == 1 and 'francecentral' in otpr[0]


def test_novoe_obrashchenie_pokazyvaet_nomer(tmp_path):
    mir = pervyj_snimok(tmp_path)
    mir.obrasheniya['g1'] = dict(createdDate='2026-12-26T16:29:29Z', status='Open', title='Quota request', nomer='2612260050000515', otvety=[])
    otpr = []
    rc, _ = zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert rc == 0 and len(otpr) == 1 and '№2612260050000515' in otpr[0] and 'Open' in otpr[0]
    mir.obrasheniya['g1']['status'] = 'Closed'
    rc, _ = zapusk(mir, tmp_path, otpravit_fn=lambda t: otpr.append(t) or True)
    assert rc == 0 and len(otpr) == 2 and '№2612260050000515' in otpr[1] and 'Open → Closed' in otpr[1]


def test_odobrenie_odnoj_strokoj_direktoru_tolko_pri_dostavke_i_ne_v_probe(tmp_path):
    zhurnal = tmp_path / 'trevogi.log'
    mir = pervyj_snimok(tmp_path)
    mir.usages['swedencentral'][A100] = 24
    K.rabota(mir.get, SUB, str(tmp_path), NOW, None, True, pechat=lambda t: None, direktoru=str(zhurnal))               # проба: ничего
    assert not zhurnal.exists()
    K.rabota(mir.get, SUB, str(tmp_path), NOW, lambda t: False, False, pechat=lambda t: None, direktoru=str(zhurnal))   # не доставлено: ничего
    assert not zhurnal.exists()
    assert K.rabota(mir.get, SUB, str(tmp_path), NOW, lambda t: True, False, pechat=lambda t: None, direktoru=str(zhurnal)) == 0
    stroki = zhurnal.read_text(encoding='utf-8').splitlines()
    assert len(stroki) == 1 and 'Azure:' in stroki[0] and 'swedencentral' in stroki[0] and '0 → 24' in stroki[0] and stroki[0].startswith('[2026-12-27 08:00 UTC]')
    K.rabota(mir.get, SUB, str(tmp_path), NOW, lambda t: True, False, pechat=lambda t: None, direktoru=str(zhurnal))     # без изменений: строки не прибавляется
    assert len(zhurnal.read_text(encoding='utf-8').splitlines()) == 1


def test_obrashchenie_direktoru_ne_pishetsya_tolko_odobrenie(tmp_path):
    zhurnal = tmp_path / 'trevogi.log'
    mir = pervyj_snimok(tmp_path)
    mir.obrasheniya['g1'] = dict(createdDate='2026-12-26T16:29:29Z', status='Open', title='Quota', nomer='1', otvety=[])
    K.rabota(mir.get, SUB, str(tmp_path), NOW, lambda t: True, False, pechat=lambda t: None, direktoru=str(zhurnal))
    assert not zhurnal.exists()


def test_bez_otpravki_pechataet_i_kod_10(tmp_path):
    mir = pervyj_snimok(tmp_path)
    mir.usages['centralus']['standardNVADSA10v5Family'] = 36
    rc, out = zapusk(mir, tmp_path)
    assert rc == 10 and 'centralus' in out and 'A10' in out


def test_proba_nichego_ne_pishet(tmp_path):
    mir = Mir()
    rc, out = zapusk(mir, tmp_path, proba=True)
    assert rc == 0 and not os.path.exists(tmp_path / 'snimok.json')
    pervyj_snimok(tmp_path, mir)
    mir.usages['uksouth'][A100] = 24
    before = open(tmp_path / 'snimok.json', encoding='utf-8').read()
    rc, out = zapusk(mir, tmp_path, proba=True)
    assert rc == 10 and 'uksouth' in out and open(tmp_path / 'snimok.json', encoding='utf-8').read() == before


def test_proba_bez_izmenenij_tozhe_ne_pishet_snimok(tmp_path):
    mir = pervyj_snimok(tmp_path)
    before = open(tmp_path / 'snimok.json', encoding='utf-8').read()
    pozzhe = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)
    assert K.rabota(mir.get, SUB, str(tmp_path), pozzhe, None, True, pechat=lambda s: None) == 0
    assert open(tmp_path / 'snimok.json', encoding='utf-8').read() == before
    assert K.rabota(mir.get, SUB, str(tmp_path), pozzhe, None, False, pechat=lambda s: None) == 0       # обычный запуск обновляет время снимка
    assert open(tmp_path / 'snimok.json', encoding='utf-8').read() != before


def test_azure_ne_prochitalsya_sovsem_kod_3_snimok_ne_trogaem(tmp_path):
    mir = pervyj_snimok(tmp_path)
    before = open(tmp_path / 'snimok.json', encoding='utf-8').read()
    mir.padaet = {'/subscriptions/'}
    rc, out = zapusk(mir, tmp_path, otpravit_fn=lambda t: pytest_fail())
    assert rc == 3 and 'не прочитался совсем' in out and open(tmp_path / 'snimok.json', encoding='utf-8').read() == before


def test_tolko_get_i_tolko_nuzhnye_adresa(tmp_path):
    mir = Mir()
    mir.obrasheniya['t1'] = dict(createdDate='2026-12-22T18:17:30Z', status='Closed', title='Quota', otvety=[])
    pervyj_snimok(tmp_path, mir)
    assert all(v.startswith(f'/subscriptions/{SUB}/providers/Microsoft.') for v in mir.vyzovy) and len(mir.vyzovy) == 13 * 2 + 1 + 1


def test_tekst_bez_sekretov_i_dostavka_cherez_otpravitel(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'svodka'))
    import svodka_otpravit as O
    t = tmp_path / 'bot.token'
    t.write_text('TOKEN-SEKRET-123')
    vyzovy = []

    def set_(url, telo):
        vyzovy.append((url, telo))
        return 200, {'ok': True}
    monkeypatch.setattr(O, 'net_urllib', set_)
    mir = pervyj_snimok(tmp_path)
    mir.usages['swedencentral'][A100] = 24
    rc = K.main(['--state', str(tmp_path), '--tg-token-file', str(t)], get=mir.get, sub=SUB, sejchas=NOW)
    assert rc == 0 and len(vyzovy) == 1
    assert vyzovy[0][1]['chat_id'] == O.VLADELEC and vyzovy[0][1]['parse_mode'] == 'MarkdownV2' and 'swedencentral' in vyzovy[0][1]['text']
    assert 'TOKEN-SEKRET-123' not in json.dumps(vyzovy[0][1]) and 'TOKEN-SEKRET-123' not in open(tmp_path / 'snimok.json', encoding='utf-8').read()


def test_ochered_dva_processa_kvota_to_otpravka_odin_raz(tmp_path):
    """Ключ Azure и токен бота у разных учёток: первый процесс кладёт текст в очередь, второй (с токеном) шлёт; повтор — не шлёт, новое — шлёт."""
    mir = pervyj_snimok(tmp_path)
    ochered, metka = tmp_path / 'ochered' / 'soobshchenie.txt', tmp_path / 'metka.txt'
    mir.usages['swedencentral'][A100] = 24
    rc = K.rabota(mir.get, SUB, str(tmp_path), NOW, None, False, pechat=lambda s: pytest_fail(), ochered=str(ochered))
    assert rc == 0 and 'swedencentral' in ochered.read_text(encoding='utf-8')
    otpr = []
    assert K.otpravit_ochered(str(ochered), str(metka), lambda t: otpr.append(t) or True) == 0 and len(otpr) == 1
    assert K.otpravit_ochered(str(ochered), str(metka), lambda t: otpr.append(t) or True) == 0 and len(otpr) == 1     # то же сообщение — не шлём
    mir.usages['francecentral'][A100] = 24
    K.rabota(mir.get, SUB, str(tmp_path), datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc), None, False, ochered=str(ochered))
    assert K.otpravit_ochered(str(ochered), str(metka), lambda t: otpr.append(t) or True) == 0 and len(otpr) == 2 and 'francecentral' in otpr[1]


def test_ochered_ne_dostavleno_metka_ne_menyaetsya_i_net_ocheredi_tishina(tmp_path):
    ochered, metka = tmp_path / 'o.txt', tmp_path / 'm.txt'
    assert K.otpravit_ochered(str(ochered), str(metka), lambda t: pytest_fail()) == 0          # очереди нет
    ochered.write_text('сообщение', encoding='utf-8')
    assert K.otpravit_ochered(str(ochered), str(metka), lambda t: False) == 2 and not metka.exists()
    assert K.otpravit_ochered(str(ochered), str(metka), lambda t: True) == 0 and metka.exists()


def test_ochistka_ubiraet_id_i_pochtu():
    t = K.ochistit('<p>a1b2c3d4-0000-1111-2222-333344445555 write to name@example.com now</p>')
    assert '<id>' in t and '<email>' in t and 'example.com' not in t and '<p>' not in t
    assert copy.deepcopy(t) == t
