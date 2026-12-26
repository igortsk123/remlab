"""Боевая часть сторожа (Z113, k6): чтение Azure ключом и действия. Поддельный Azure — `FakeAzure`; настоящих ключей и сети нет.
Проверяется: `proba` не ходит в сеть, `chitat` не пишет в Azure, `boevoj` действует только в группе, секрет не попадает ни в журнал, ни в пульс, ни в вывод."""
import ast
import json
import os
import re
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
STOROZH = os.path.join(KORNI, 'tools', 'azure', 'storozh')
sys.path.insert(0, STOROZH)
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'kontroller'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'bot'))

import azure_storozh as AZ  # noqa: E402
import chto_zapushcheno as CZ  # noqa: E402
import porogi as P  # noqa: E402
import remlab_guard as G  # noqa: E402

T0 = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
SUB = '11111111-1111-4111-8111-111111111111'
TEN = '22222222-2222-4222-8222-222222222222'
CLI = '33333333-3333-4333-8333-333333333333'
KTL = '44444444-4444-4444-8444-444444444444'
SEKRET = 'Zq~SEKRET-guard.1234567890abcdefXYZ'
OBL = f'/subscriptions/{SUB}/resourceGroups/RemLab'
DRUGAYA = f'/subscriptions/{SUB}/resourceGroups/Drugaya'
ENV = dict(AZURE_SUBSCRIPTION_ID=SUB, AZURE_TENANT_ID=TEN, AZURE_CLIENT_ID=CLI, AZURE_CLIENT_SECRET=SEKRET)
CENY = {'Standard_D8as_v5|spot': 0.074, 'Standard_NC24ads_A100_v4|spot': 0.93}


UDALYAEMYE = {'Microsoft.CognitiveServices/accounts', 'Microsoft.ContainerRegistry/registries', 'Microsoft.ServiceBus/namespaces',
              'Microsoft.OperationalInsights/workspaces', 'Microsoft.Web/sites', 'Microsoft.Web/serverfarms'}


def vmid(n, obl=OBL):
    return f'{obl}/providers/Microsoft.Compute/virtualMachines/{n}'


class FakeAzure:
    """Минимальный ARM/Monitor/Login: состояние в полях, все вызовы — в `vyzovy`."""

    def __init__(self):
        self.vyzovy, self.vms, self.jobs, self.oai, self.diski, self.roli, self.prochee = [], {}, {}, {}, [], [], []
        self.vmss, self.bez_vremeni = {}, False
        self.oai_tegi = {}                  # учётка → метки (нет — job как раньше)
        self.tokeny_sutki, self.tokeny_mes, self.metriki_zaprosy, self.metriki_kod, self.oai_model = {}, None, [], None, {}   # токены по развёртываниям: имя → (вход, выход)
        self.kod = {}                       # подстрока пути → код ответа (сбой)
        self.deallocate_ne_gasit = False
        self.strany = None                  # нет → один ответ списка ресурсов
        self.sv, self.koshty, self.koshty_kod, self.valyuta, self.koshty_stranitsa = {}, [], None, 'USD', False   # сервисы плана и счёт Cost Management

    def servis(self, tip, n, nomer, props=None, kind=None, tegi='auto'):
        i = f'{OBL}/providers/{tip}/{n}'
        self.sv[i] = dict(name=n, type=tip, kind=kind, sku=None, tegi={'remlab-servis': f'{nomer}:{n}'} if tegi == 'auto' else tegi, props=dict(props or {}))
        return i

    def _koshty(self, telo):
        assert json.loads(telo)['type'] == 'ActualCost'
        if self.koshty_kod:
            return self.koshty_kod, {'error': {'code': 'Throttled', 'message': 'секрет ' + SEKRET}}
        rows = [[k[0], int(k[3] if len(k) > 3 else T0.strftime('%Y%m%d')), k[1], k[2], self.valyuta] for k in self.koshty]
        d = dict(properties=dict(columns=[dict(name=n) for n in ('Cost', 'UsageDate', 'ServiceName', 'Meter', 'Currency')], rows=rows))
        if self.koshty_stranitsa:
            d['properties']['nextLink'] = AZ.ARM + '/page2?x=1'
        return 200, d

    def vm(self, n, tag='z113-1', sku='Standard_D8as_v5', run=True, minut=30, spot=True, tochki=25, cpu=1.0, set_b=1000.0, obl=OBL):
        self.vms[vmid(n, obl)] = dict(n=n, tag=tag, sku=sku, run=run, minut=minut, spot=spot, tochki=tochki, cpu=cpu, set_b=set_b)

    def __call__(self, method, url, zagolovki, telo, taimaut=15):
        self.vyzovy.append((method, url))
        for k, kod in self.kod.items():
            if k in url:
                return kod, {'error': {'code': 'Boom', 'message': 'секрет ' + SEKRET}}   # тело с секретом — в журнал попасть не должно
        if url.startswith(AZ.LOGIN):
            ok = telo and urllib.parse.parse_qs(telo.decode()).get('client_secret') == [SEKRET]
            return (200, {'access_token': 'tok-1'}) if ok else (401, {'error': 'invalid_client'})
        if url.startswith(AZ.PRICES):
            return 200, {'Items': [{'currencyCode': 'USD', 'retailPrice': 0.08, 'skuName': 'D8as v5 Spot', 'productName': 'Dasv5 Series'},
                                   {'currencyCode': 'USD', 'retailPrice': 0.4, 'skuName': 'D8as v5', 'productName': 'Dasv5 Series'},
                                   {'currencyCode': 'USD', 'retailPrice': 0.9, 'skuName': 'D8as v5', 'productName': 'Dasv5 Series Windows'},
                                   {'currencyCode': 'USD', 'retailPrice': 0.01, 'skuName': 'D8as v5 Low Priority', 'productName': 'Dasv5 Series'},
                                   {'currencyCode': 'EUR', 'retailPrice': 0.02, 'skuName': 'D8as v5', 'productName': 'Dasv5 Series'}]}
        assert zagolovki.get('Authorization') == 'Bearer tok-1', url
        p = urllib.parse.unquote(url[len(AZ.ARM):])
        if method == 'POST' and '/providers/Microsoft.CostManagement/query' in p:
            return self._koshty(telo)
        if method in ('POST', 'DELETE', 'PATCH'):
            assert method == 'DELETE' or telo is not None, 'POST без тела: Azure может ответить 411'
            return self._zapis(method, p, telo), {}
        if p.startswith(OBL + '/resources?') or p.startswith('/page2'):
            if self.strany == 'chuzhaya':
                return 200, {'value': [], 'nextLink': 'https://evil.example/x'}
            if self.strany and not p.startswith('/page2'):
                return 200, {'value': [], 'nextLink': AZ.ARM + '/page2?x=1'}
            return 200, {'value': self._resursy()}
        if '/providers/Microsoft.Compute/disks?' in p:
            return 200, {'value': [{'properties': {'diskSizeGB': g}} for g in self.diski]}
        if '/accounts/' in p and '/providers/microsoft.insights/metrics?' in p:                              # токены учётки OpenAI по развёртываниям
            self.metriki_zaprosy.append(p)
            if self.metriki_kod:
                return self.metriki_kod, {'error': {'code': 'AuthorizationFailed'}}
            ist = self.tokeny_sutki if 'interval=PT1H' in p else (self.tokeny_mes if self.tokeny_mes is not None else self.tokeny_sutki)
            return 200, {'value': [dict(name=dict(value=nm), timeseries=[
                dict(metadatavalues=[dict(name=dict(value='modeldeploymentname'), value=imya)], data=[dict(timeStamp='x', total=(v[k] if k < len(v) else 0) / 2), dict(timeStamp='y', total=(v[k] if k < len(v) else 0) / 2)])
                for imya, v in ist.items()]) for k, nm in enumerate(('ProcessedPromptTokens', 'GeneratedTokens', 'AzureOpenAIContextTokensCached', 'AzureOpenAIContextTokensCachedWrite'))]}
        if '/providers/microsoft.insights/metrics?' in p:
            v = self.vms[p.split('/providers/microsoft.insights')[0]]
            pts = [dict(timeStamp=f'2026-12-23T11:{i:02d}:00Z', average=v['cpu'], total=v['set_b']) for i in range(v['tochki'])]
            return 200, {'value': [dict(name=dict(value=n), timeseries=[dict(data=pts)]) for n in ('Percentage CPU', 'Network In Total', 'Network Out Total')]}
        if '/providers/Microsoft.Authorization/roleAssignments?' in p:
            return 200, {'value': self.roli}
        m = re.match(r'(.*)/executions\?', p)
        if m:
            return 200, {'value': [dict(properties=dict(status='Running', startTime=(T0 - timedelta(minutes=5)).isoformat()))] if self.jobs[m.group(1)]['run'] else []}
        m = re.match(r'(.*)/deployments\?', p)
        if m:
            return 200, {'value': [dict(id=f'{m.group(1)}/deployments/{d}', name=d, properties=dict(model=dict(name=self.oai_model.get(d, 'gpt-6.3-astra'), version='2026-12-01')),
                                        sku=dict(name='GlobalStandard', capacity=1)) for d in self.oai[m.group(1)]]}
        i = p.split('?')[0]
        if i in self.vms:
            v = self.vms[i]
            st = [dict(code='PowerState/running', **({} if self.bez_vremeni else dict(time=(T0 - timedelta(minutes=v['minut'])).isoformat())))] if v['run'] else [dict(code=v.get('kod') or 'PowerState/deallocated')]
            return 200, dict(properties=dict(hardwareProfile=dict(vmSize=v['sku']), priority='Spot' if v['spot'] else 'Regular', instanceView=dict(statuses=st)))
        if i in self.vmss:
            return 200, dict(sku=dict(capacity=self.vmss[i]['capacity']))
        if i in self.jobs:
            return 200, dict(properties=dict(template=dict(containers=[dict(resources=dict(cpu='2.0', memory='4Gi'))])))
        if i in self.sv:
            return 200, dict(properties=self.sv[i]['props'])
        return 404, {}

    def _zapis(self, method, p, telo=None):
        i = p.split('?')[0]
        if i in self.sv:
            v = self.sv[i]
            if method == 'PATCH' and v['type'] == 'Microsoft.Storage/storageAccounts':
                v['props'].update(json.loads(telo)['properties'])
                return 200
            if method == 'DELETE' and v['type'] == 'Microsoft.Web/serverfarms' and any(x['type'] == 'Microsoft.Web/sites' for x in self.sv.values()):
                return 409                                               # план приложений с приложениями не удаляется
            if method == 'DELETE' and v['type'] in UDALYAEMYE:
                del self.sv[i]
                return 200
            return 405
        if method == 'POST' and i.endswith('/stop') and i[:-5] in self.sv and self.sv[i[:-5]]['type'] == 'Microsoft.Web/sites':
            self.sv[i[:-5]]['props']['state'] = 'Stopped'
            return 200
        if method == 'POST' and i.endswith('/stop') and i[:-5] in self.sv and self.sv[i[:-5]]['type'] == 'Microsoft.DBforPostgreSQL/flexibleServers':
            self.sv[i[:-5]]['props']['state'] = 'Stopped'
            return 202
        if method == 'POST' and i.endswith('/deallocate') and i[:-11] in self.vms:
            if not self.deallocate_ne_gasit:
                self.vms[i[:-11]]['run'] = False
            return 202
        if method == 'DELETE' and i in self.vms:
            del self.vms[i]
            return 200
        if method == 'POST' and i.endswith('/deallocate') and i[:-11] in self.vmss:
            self.vmss[i[:-11]]['capacity'] = 0
            return 202
        if method == 'POST' and i.endswith('/stop') and i[:-5] in self.jobs:
            self.jobs[i[:-5]]['run'] = False
            return 202
        m = re.match(r'(.*)/deployments/(.*)', i)
        if method == 'DELETE' and m and m.group(1) in self.oai:
            self.oai[m.group(1)].remove(m.group(2))
            return 200
        if method == 'DELETE' and '/roleAssignments/' in i:
            self.roli = [a for a in self.roli if a['id'] != i]
            return 200
        return 404

    def _resursy(self):
        out = [dict(id=i, type='Microsoft.Compute/virtualMachines', location='westeurope', tags={'job': v['tag']} if v['tag'] else {}) for i, v in self.vms.items()]
        out += [dict(id=i, type='Microsoft.App/jobs', location='westeurope', tags={'job': 'z113-j'}) for i in self.jobs]
        out += [dict(id=i, type='Microsoft.CognitiveServices/accounts', location='westeurope', tags=self.oai_tegi.get(i, {'job': 'z113-o'})) for i in self.oai]
        out += [dict(id=i, type='Microsoft.Compute/virtualMachineScaleSets', location='westeurope', tags={'job': 'z113-1'}) for i in self.vmss]
        out += [dict(id=i, name=v['name'], type=v['type'], location='uksouth', kind=v['kind'], sku=v['sku'], tags=v['tegi']) for i, v in self.sv.items()]
        out += self.prochee
        return out

    def zapisi(self):
        return [(m, u) for m, u in self.vyzovy if m in ('POST', 'DELETE', 'PATCH') and not u.startswith(AZ.LOGIN) and 'CostManagement/query' not in u]


def rol(naz, rol_id=AZ.CONTRIBUTOR, scope=OBL, principal=KTL, id_scope=None):
    return dict(id=f'{id_scope or scope}/providers/Microsoft.Authorization/roleAssignments/{naz}', properties=dict(
        principalId=principal, roleDefinitionId=f'/subscriptions/{SUB}/providers/Microsoft.Authorization/roleDefinitions/{rol_id}', scope=scope))


G1, G2, G3 = (f'aaaaaaaa-0000-4000-8000-00000000000{k}' for k in '123')


class Stend:
    def __init__(self, tmp_path, monkeypatch, fa):
        self.t, self.fa = tmp_path, fa
        for k, v in ENV.items():
            monkeypatch.setenv(k, v)
        self.porogi = tmp_path / 'porogi.json'
        self.porogi.write_text(json.dumps(P.PO_UMOLCHANIYU))
        self.ceny = tmp_path / 'ceny.json'
        self.ceny.write_text(json.dumps(CENY))
        self.kont = tmp_path / 'kontroller.conf'
        self.kont.write_text(f'AZURE_TENANT_ID={TEN}\nKONTROLLER_OBJECT_ID={KTL}\nGUARD_CLIENT_ID={CLI}\n')
        self.rez = tmp_path / 'rezhim'
        self.puls, self.zh, self.out = tmp_path / 'heartbeat', tmp_path / 'alerts.log', tmp_path / 'outbox'

    def tik(self, rezhim='boevoj', now=T0, http='fa', zakazy=None):
        if rezhim is not None:
            self.rez.write_text(rezhim)
        argv = ['--baza', str(self.t / 'g.sqlite'), '--porogi', str(self.porogi), '--puls', str(self.puls), '--zhurnal', str(self.zh),
                '--sejchas', now.isoformat(), 'tik', '--ceny', str(self.ceny), '--azure', '--rezhim-fajl', str(self.rez),
                '--kontroller-fajl', str(self.kont), '--outbox', str(self.out)] + (['--zakazy', str(zakazy)] if zakazy else [])
        assert G.main(argv, http=self.fa if http == 'fa' else http) == 0
        return json.loads(self.puls.read_text())

    def zhurnal(self):
        return [json.loads(x)['stroka'] for x in open(self.zh, encoding='utf-8')] if self.zh.exists() else []

    def outbox(self):
        return sorted(json.loads((self.out / f).read_text())['tekst'] for f in os.listdir(self.out)) if self.out.exists() else []

    def vse_teksty(self):
        t = ''
        for p in (self.puls, self.zh):
            t += p.read_text() if p.exists() else ''
        return t + ''.join(sorted(self.outbox()))


@pytest.fixture
def s(tmp_path, monkeypatch):
    return Stend(tmp_path, monkeypatch, FakeAzure())


# ── режимы ──────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('rezhim', [None, 'proba', 'мусор', '', 'BOEVOJ', 'boevoj\x00'])
def test_proba_i_мусор_в_файле_режима_не_ходят_в_сеть(s, rezhim):
    def net(*a, **k):
        raise AssertionError('сеть в пробе')
    if rezhim is not None:
        s.rez.write_text(rezhim)
    assert G.chitat_rezhim(str(s.rez)) == 'proba'
    s.tik(rezhim=None, http=net)
    assert json.loads(s.puls.read_text())['rezhim'] == 'proba' and s.fa.vyzovy == []


def test_chitat_читает_но_не_пишет_в_azure(s):
    s.fa.vm('vm1', cpu=1.0)                       # простой ≥ 20 мин
    p = s.tik('chitat')
    assert p['rezhim'] == 'chitat' and p['azure_ok'] is True
    assert s.fa.zapisi() == []                   # ни POST, ни DELETE (кроме токена)
    assert [m for m, u in s.fa.vyzovy if u.startswith(AZ.LOGIN)] == ['POST']
    assert s.fa.vms[vmid('vm1')]['run'] is True
    assert any(z.startswith('[чтение: сделал бы] освободить') for z in s.zhurnal()), s.zhurnal()
    assert not any(z.startswith(('гашу', 'удаляю', '❗ не удалось', 'остановлено')) or 'не удалось' in z for z in s.zhurnal())   # в чтении исполнитель не работает вовсе
    assert len([1 for m, u in s.fa.vyzovy if m != 'GET']) == 1                                                                 # только токен


def test_zapis_отказывает_вне_боевого_режима_до_сети():
    az = AZ.Azure(TEN, CLI, SEKRET, http=lambda *a, **k: pytest.fail('сеть'), rezhim='chitat')
    for m in ('POST', 'DELETE'):
        with pytest.raises(AZ.Oshibka):
            az.zapis(m, OBL + '/x')
    az2 = AZ.Azure(TEN, CLI, SEKRET, http=lambda *a, **k: (200, {'access_token': 't'}), rezhim='boevoj')
    with pytest.raises(AZ.Oshibka):
        az2.zapis('PUT', OBL + '/x')


# ── чтение ──────────────────────────────────────────────────────────────────────────────────────
def test_snimok_vm_job_openai_i_diski(s):
    s.fa.vm('vm1', sku='Standard_NC24ads_A100_v4', spot=True, tag='z113-1')
    s.fa.vm('vm2', run=False)
    s.fa.jobs[f'{OBL}/providers/Microsoft.App/jobs/job1'] = dict(run=True)
    s.fa.oai[f'{OBL}/providers/Microsoft.CognitiveServices/accounts/oai1'] = ['gpt-a']
    s.fa.diski = [128, 256]
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    sn, videl = AZ.snimok(az, sub, 'RemLab', T0, {})
    assert sn['azure_ok'] and sn['hranilishche']['diski_gb'] == 384
    po = {r['id'].rsplit('/', 1)[-1]: r for r in sn['resursy']}
    assert po['vm1']['rabotaet'] and po['vm1']['sku'] == 'Standard_NC24ads_A100_v4' and po['vm1']['spot'] and po['vm1']['teg_job'] == 'z113-1'
    assert po['vm1']['cpu_pct'] == 1.0 and po['vm1']['set_mb_min'] == pytest.approx(0.002)
    assert not po['vm2']['rabotaet'] and 'nachalo' not in po['vm2']
    assert po['job1']['rabotaet'] and po['job1']['vcpu'] == 2.0 and po['job1']['gib'] == 4.0
    assert po['oai1']['rabotaet'] and po['oai1']['razv'][0].endswith('/deployments/gpt-a')
    assert set(videl) == {vmid('vm1'), f'{OBL}/providers/Microsoft.App/jobs/job1', f'{OBL}/providers/Microsoft.CognitiveServices/accounts/oai1'}


def test_malo_tochek_metrik_eto_ne_prostoj(s):
    s.fa.vm('vm1', tochki=10)
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    r = AZ.snimok(az, sub, 'RemLab', T0, {})[0]['resursy'][0]
    assert 'cpu_pct' not in r and 'set_mb_min' not in r


def test_chuzhaya_gruppa_iz_otveta_ignoriruetsya_i_ne_trogaetsya(s):
    s.fa.vm('vm1')
    s.fa.prochee = [dict(id=vmid('chuzhaya', DRUGAYA), type='Microsoft.Compute/virtualMachines', location='x', tags={})]
    s.tik('boevoj')
    assert not [u for m, u in s.fa.vyzovy if 'Drugaya' in u]


def test_nachalo_pervyj_raz_derzhitsya_mezhdu_tikami(s):
    s.fa.vm('vm1')
    s.fa.vms[vmid('vm1')]['minut'] = 0
    orig = s.fa.__call__
    # статус без времени: сторож запоминает, когда ВПЕРВЫЕ увидел машину запущенной
    s.fa.vms[vmid('vm1')]['bez_vremeni'] = True
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', lambda m, u, h, t, taimaut=15: (lambda r: (r[0], _bez_vremeni(r[1])))(orig(m, u, h, t)))
    sn1, v1 = AZ.snimok(az, sub, 'RemLab', T0, {})
    sn2, v2 = AZ.snimok(az, sub, 'RemLab', T0 + timedelta(minutes=7), v1)
    assert sn1['resursy'][0]['nachalo'] == T0.isoformat() and sn2['resursy'][0]['nachalo'] == T0.isoformat() and v2 == v1


def _bez_vremeni(d):
    try:
        for st in d['properties']['instanceView']['statuses']:
            st.pop('time', None)
    except (KeyError, TypeError):
        pass
    return d


@pytest.mark.parametrize('sbor', ['nextlink_chuzhoj', 'token_401', 'resursy_500', 'metriki_429', 'diski_403'])
def test_oshibka_chteniya_eto_azure_ne_ok_nichego_ne_gasim_i_sekreta_net_nigde(s, monkeypatch, sbor):
    s.fa.vm('vm1', cpu=1.0)                         # простой: при удачном чтении её бы погасили
    if sbor == 'nextlink_chuzhoj':
        s.fa.strany = 'chuzhaya'
    elif sbor == 'token_401':
        monkeypatch.setenv('AZURE_CLIENT_SECRET', 'drugoj-' + SEKRET)
    else:
        s.fa.kod = {'resursy_500': {'/resources?': 500}, 'metriki_429': {'/metrics?': 429}, 'diski_403': {'/disks?': 403}}[sbor]
    p = s.tik('boevoj')
    assert p['azure_ok'] is False and any(z.startswith('Azure не читается') for z in s.zhurnal())
    assert s.fa.zapisi() == [] and s.fa.vms[vmid('vm1')]['run'] is True          # не прочитали — ничего не гасим
    assert SEKRET not in s.vse_teksty() and 'drugoj-' not in s.vse_teksty() and 'Zq~' not in s.vse_teksty()   # тело ответа Azure («секрет …») не попадает никуда


def test_nextlink_chuzhoj_otvergaetsya_do_zaprosa(s):
    s.fa.strany = 'chuzhaya'
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    with pytest.raises(AZ.Oshibka, match='nextLink вне Azure'):
        az.get_vse(f'{OBL}/resources?api-version=2021-04-01')
    assert not [u for m, u in s.fa.vyzovy if 'evil' in u]


def test_nextlink_vnutri_azure_chitaetsya_po_stranicam(s):
    s.fa.vm('vm1')
    s.fa.strany = True
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    sn, _ = AZ.snimok(az, sub, 'RemLab', T0, {})
    assert sn['azure_ok'] and [r['id'] for r in sn['resursy']] == [vmid('vm1')]


def test_oshibka_azure_pishet_tolko_kod_bez_tela(s):
    s.fa.vm('vm1')
    s.fa.kod = {'/resources?': 500}
    s.tik('chitat')
    z = ' '.join(s.zhurnal())
    assert 'чтение 500 Boom' in z and SEKRET not in z and 'секрет' not in z


# ── действия ────────────────────────────────────────────────────────────────────────────────────
def test_prostoj_gasit_одну_vm_posle_chteniya_i_не_повторяет_пока_гаснет(s):
    s.fa.vm('vm1', cpu=1.0)
    s.fa.vm('vm2', tag='z113-2', cpu=80.0, set_b=5e7)       # рабочая — не трогаем
    s.tik('boevoj')
    assert s.fa.vms[vmid('vm1')]['run'] is False and s.fa.vms[vmid('vm2')]['run'] is True
    assert s.fa.zapisi() == [('POST', AZ.ARM + vmid('vm1') + '/deallocate?api-version=2024-03-01')]
    s.tik('boevoj', T0 + timedelta(minutes=1))
    assert len(s.fa.zapisi()) == 1                             # уже остановлена — второй раз не шлём
    assert any(z.startswith('остановлено: vm1') for z in s.zhurnal())
    assert any('освободить: ' in t or 'гашу: vm1' in t for t in s.outbox())


def test_не_гаснет_три_попытки_с_паузой_и_тревога_один_раз(s):
    s.fa.vm('vm1', cpu=1.0)
    s.fa.deallocate_ne_gasit = True
    for k in range(8):
        s.tik('boevoj', T0 + timedelta(seconds=100 * k))
    assert len(s.fa.zapisi()) == 3
    assert len([z for z in s.zhurnal() if z.startswith('❗ не гаснет после 3 попыток: vm1')]) == 1
    s.tik('boevoj', T0 + timedelta(seconds=30))                 # пауза между попытками: раньше 90 с не повторяем
    assert len(s.fa.zapisi()) == 3


def test_пауза_90_секунд_между_попытками(s):
    s.fa.vm('vm1', cpu=1.0)
    s.fa.deallocate_ne_gasit = True
    s.tik('boevoj', T0)
    s.tik('boevoj', T0 + timedelta(seconds=60))
    assert len(s.fa.zapisi()) == 1
    s.tik('boevoj', T0 + timedelta(seconds=95))
    assert len(s.fa.zapisi()) == 2


def test_неизвестная_vm_без_тега_останавливается_а_хранилище_только_тревога(s):
    s.fa.vm('vm1', tag=None, cpu=90.0, set_b=5e7)
    s.fa.prochee = [dict(id=f'{OBL}/providers/Microsoft.Storage/storageAccounts/st1', type='Microsoft.Storage/storageAccounts', location='x', tags={}),
                    dict(id=f'{OBL}/providers/Microsoft.Network/publicIPAddresses/ip1', type='Microsoft.Network/publicIPAddresses', location='x', tags={})]
    s.tik('boevoj')
    assert [u.split('/')[-1].split('?')[0] for m, u in s.fa.zapisi()] == ['deallocate']
    assert any('publichnyj_ip' in z and 'не трогать' in z for z in s.zhurnal())


def test_vmss_всегда_неизвестный_вычислительный_и_освобождается(s):
    vs = f'{OBL}/providers/Microsoft.Compute/virtualMachineScaleSets/set1'
    s.fa.vmss[vs] = dict(capacity=2)
    p = s.tik('boevoj')
    assert [(m, u) for m, u in s.fa.zapisi()] == [('POST', AZ.ARM + vs + '/deallocate?api-version=2024-03-01')]
    assert s.fa.vmss[vs]['capacity'] == 0 and p['azure_ok']


def test_третье_срабатывание_снимает_только_contributor_контроллера_на_группе(s):
    for n in ('a', 'b', 'c'):
        s.fa.vm(n, tag=None, cpu=90.0, set_b=5e7)
    s.fa.roli = [rol(G1), rol(G2, rol_id='acdd72a7-3385-48ef-bd42-f606fba81ae7'),                      # Reader — остаётся
                 rol(G3, scope=f'/subscriptions/{SUB}'), rol('aaaaaaaa-0000-4000-8000-000000000009', principal='55555555-5555-4555-8555-555555555555')]
    p = s.tik('boevoj')
    assert p['rol_snyata'] is True
    udal = [u for m, u in s.fa.zapisi() if m == 'DELETE']
    assert len(udal) == 1 and G1 in udal[0] and len([1 for m, u in s.fa.zapisi() if u.endswith('deallocate?api-version=2024-03-01')]) == 3
    assert {a['id'].rsplit('/', 1)[-1] for a in s.fa.roli} == {G2, G3, 'aaaaaaaa-0000-4000-8000-000000000009'}
    z = ' '.join(s.zhurnal())
    assert 'роль Contributor у remlab-controller снята (1)' in z and 'ещё 0' not in z
    n0 = len(s.fa.zapisi())
    s.tik('boevoj', T0 + timedelta(minutes=1))
    assert len([1 for m, u in s.fa.zapisi() if m == 'DELETE']) == 1 and len(s.fa.zapisi()) == n0          # роль уже снята — повторно не трогаем


def test_contributor_выше_группы_не_снимается_и_это_тревога(s):
    for n in ('a', 'b', 'c'):
        s.fa.vm(n, tag=None, cpu=90.0, set_b=5e7)
    s.fa.roli = [rol(G3, scope=f'/subscriptions/{SUB}')]
    s.tik('boevoj')
    assert not [1 for m, u in s.fa.zapisi() if m == 'DELETE'] and any('вне группы — снять не могу' in z for z in s.zhurnal())


def test_роль_снимается_и_когда_azure_не_читается(s):
    s.fa.roli = [rol(G1)]
    az, sub = AZ.iz_okruzheniya(ENV, 'boevoj', s.fa)
    isp = AZ.Ispolnitel(az, sub, 'RemLab', KTL)
    gas = {vmid('v'): dict(popytok=1, ts=T0.isoformat(), trevoga=False, udalit=False)}
    do = json.loads(json.dumps(gas))
    stroki, gas2, sdelano = isp.primenit(dict(azure_ok=False), [], dict(prichina='денежный предел'), T0, gas, False)
    assert sdelano and gas2 == do and any('снята' in x for x in stroki) and s.fa.roli == []   # очередь гашения не тронута, пока Azure не читается
    assert not any('остановлено' in x for x in stroki)


def test_нет_id_контроллера_роль_не_снята_и_тревога(s):
    az, sub = AZ.iz_okruzheniya(ENV, 'boevoj', s.fa)
    stroki, _, sdelano = AZ.Ispolnitel(az, sub, 'RemLab', None).primenit(dict(azure_ok=True, resursy=[]), [], dict(prichina='x'), T0, {}, False)
    assert not sdelano and any('роль не снята' in x for x in stroki) and s.fa.zapisi() == []


def test_денежный_предел_выключает_vm_а_не_удаляет_и_снимает_развёртывания_openai_данные_не_трогает(s):
    s.fa.vm('vm1', cpu=90.0, set_b=5e7)
    oai = f'{OBL}/providers/Microsoft.CognitiveServices/accounts/oai1'
    s.fa.oai[oai] = ['gpt-a', 'gpt-b']
    s.fa.prochee = [dict(id=f'{OBL}/providers/Microsoft.Storage/storageAccounts/st1', type='Microsoft.Storage/storageAccounts', location='x', tags={})]
    s.fa.roli = [rol(G1)]
    az, sub = AZ.iz_okruzheniya(ENV, 'boevoj', s.fa)
    sn, _ = AZ.snimok(az, sub, 'RemLab', T0, {})
    stroki, gas, _ = AZ.Ispolnitel(az, sub, 'RemLab', KTL).primenit(sn, [], dict(prichina='денежный предел: сутки 200 > 110'), T0, {}, False)
    # владелец 26.12 (TG 5924, 402): при денежной аварии машины ВЫКЛЮЧАТЬ (deallocate), не удалять — диск и сама машина остаются
    assert vmid('vm1') in s.fa.vms and s.fa.vms[vmid('vm1')]['run'] is False and s.fa.oai[oai] == []
    assert any(m == 'POST' and u.split('?')[0].endswith('/deallocate') and vmid('vm1') in u for m, u in s.fa.zapisi())
    assert not [u for m, u in s.fa.zapisi() if m == 'DELETE' and 'virtualmachines' in u.lower()]   # ни машину, ни диск не удаляем
    assert not any(x.startswith('удаляю') for x in stroki) and any(x.startswith('гашу: vm1') for x in stroki)
    assert not [u for m, u in s.fa.zapisi() if 'storage' in u.lower()]          # хранилище и его данные не трогаем никогда
    assert [m for m, u in s.fa.zapisi()].count('DELETE') == 3                    # 2 развёртывания + роль контроллера (машина — не удаляется)


def test_job_останавливается_кнопкой_stop(s):
    j = f'{OBL}/providers/Microsoft.App/jobs/job1'
    s.fa.jobs[j] = dict(run=True)
    s.tik('boevoj')
    assert s.fa.zapisi() == [] and s.fa.jobs[j]['run'] is True                       # «нет цены» — не повод гасить (владелец 25.12, TG 5577)
    s.tik('boevoj', T0 + timedelta(hours=2))                                          # а живёт дольше предела задачи сборки (1,5 ч) — повод
    assert s.fa.zapisi() == [('POST', AZ.ARM + j + '/stop?api-version=2024-03-01')] and s.fa.jobs[j]['run'] is False


def test_svoj_отвергает_чужое_и_ловушки():
    isp = AZ.Ispolnitel(None, SUB, 'RemLab', KTL)
    assert isp.svoj(vmid('a'))
    for плохо in (vmid('a', DRUGAYA), vmid('a') + '/../../x', vmid('a') + '?x=1', f'/subscriptions/{SUB}/resourceGroups/RemLabX/providers/a', OBL, ''):
        assert not isp.svoj(плохо), плохо


# ── тревоги ─────────────────────────────────────────────────────────────────────────────────────
def test_outbox_азure_не_читается_не_чаще_раза_в_30_минут_и_только_не_в_пробе(s):
    s.fa.kod = {'/resources?': 500}
    for k in range(4):
        s.tik('chitat', T0 + timedelta(minutes=k))
    assert [t for t in s.outbox() if 'Azure не читается' in t] == []                  # сервер Azure ответил 500 всего 3 минуты — владельцу не пишем (TG 5575)
    s.tik('chitat', T0 + timedelta(minutes=31))
    assert len([t for t in s.outbox() if 'Azure не читается' in t]) == 1              # не читается ≥ 15 минут — пишем
    s.tik('chitat', T0 + timedelta(minutes=50))
    assert len([t for t in s.outbox() if 'Azure не читается' in t]) == 1              # и не чаще раза в 30 минут
    s.tik('chitat', T0 + timedelta(minutes=62))
    assert len([t for t in s.outbox() if 'Azure не читается' in t]) == 2
    s.out.rename(s.t / 'old')
    s.tik('proba', T0 + timedelta(minutes=70), http=lambda *a, **k: pytest.fail('сеть'))
    assert not s.out.exists()


def test_outbox_пишет_только_безопасный_текст_и_не_переполняется(tmp_path):
    G.outbox_dopisat(str(tmp_path / 'o'), T0, ['а'] * 5, maks=3)
    assert len(os.listdir(tmp_path / 'o')) == 3
    G.outbox_dopisat(str(tmp_path / 'o'), T0, ['б'] * 5, maks=3)
    assert len(os.listdir(tmp_path / 'o')) == 3
    G.outbox_dopisat(None, T0, ['x'])


def test_vernut_rol_сбрасывает_признак_снятия(s):
    s.fa.roli = [rol(G1)]
    c = G.otkryt(str(s.t / 'g.sqlite'))
    G.sost_zapisat(c, 'rol_sdelano', True)
    c.close()
    assert G.main(['--baza', str(s.t / 'g.sqlite'), '--porogi', str(s.porogi), '--puls', str(s.puls), '--zhurnal', str(s.zh), 'vernut-rol']) == 0
    c = G.otkryt(str(s.t / 'g.sqlite'))
    assert G.sost(c, 'rol_sdelano') is False


# ── цены ────────────────────────────────────────────────────────────────────────────────────────
def test_zhivye_ceny_spot_i_obychnaya_без_windows_и_кэш_на_сутки(s):
    s.fa.vm('vm1')
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    sn, _ = AZ.snimok(az, sub, 'RemLab', T0, {})
    k = AZ.ceny_zhivye(s.fa, sn, None, T0)
    assert k['ceny'] == {'Standard_D8as_v5|westeurope|spot': 0.08, 'Standard_D8as_v5|westeurope|obych': 0.4}
    n = len(s.fa.vyzovy)
    assert AZ.ceny_zhivye(s.fa, sn, k, T0 + timedelta(hours=23)) is k and len(s.fa.vyzovy) == n
    assert AZ.ceny_zhivye(s.fa, sn, k, T0 + timedelta(hours=25))['ts'] != k['ts']


def test_ceny_novyj_razmer_dochityvaetsya_srazu_a_ne_cherez_sutki(s):
    """Живой журнал 25.12 03:09/03:51: кэш цен собран тиком БЕЗ машин (ceny пуст), потом пришла первая D8as_v5 → «нет цены» → освободить → 3 срабатывания.
    Новый размер должен получить цену в тот же тик; размер без цены — повтор раз в 10 минут, не каждую минуту."""
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    pusto, _ = AZ.snimok(az, sub, 'RemLab', T0, {})
    kesh = AZ.ceny_zhivye(s.fa, pusto, None, T0)
    assert kesh['ceny'] == {}                                                       # тик без машин: кэш свежий, но пустой
    s.fa.vm('vm1')
    sn, _ = AZ.snimok(az, sub, 'RemLab', T0 + timedelta(minutes=40), {})
    k2 = AZ.ceny_zhivye(s.fa, sn, kesh, T0 + timedelta(minutes=40))
    assert k2['ceny'] == {'Standard_D8as_v5|westeurope|spot': 0.08, 'Standard_D8as_v5|westeurope|obych': 0.4}
    assert k2['ts'] == kesh['ts']                                                   # срок кэша не продлеваем
    n = len(s.fa.vyzovy)
    assert AZ.ceny_zhivye(s.fa, sn, k2, T0 + timedelta(minutes=41)) is k2 and len(s.fa.vyzovy) == n     # цена есть — в сеть не ходим
    sn['resursy'].append(dict(id='x', tip='vm', sku='Standard_Nope_v9', loc='uksouth', rabotaet=True))

    def s_fa(method, url, zag, telo, taimaut=15):                                   # у нового размера цен нет вовсе (в подделке цены общие на любой размер)
        if 'Nope_v9' in urllib.parse.unquote(url):
            s.fa.vyzovy.append((method, url))
            return 200, {'Items': []}
        return s.fa(method, url, zag, telo, taimaut)
    k3 = AZ.ceny_zhivye(s_fa, sn, k2, T0 + timedelta(minutes=45))
    assert 'Standard_Nope_v9|obych' not in k3['ceny'] and len(s.fa.vyzovy) > n       # цены у размера нет: спросили один раз
    n2 = len(s.fa.vyzovy)
    assert len([1 for m, u in s.fa.vyzovy[n:] if 'Nope_v9' in u]) == 1
    AZ.ceny_zhivye(s_fa, sn, k3, T0 + timedelta(minutes=46))
    assert len(s.fa.vyzovy) == n2                                                   # в течение 10 минут не повторяем
    AZ.ceny_zhivye(s_fa, sn, k3, T0 + timedelta(minutes=56))
    assert len(s.fa.vyzovy) == n2 + 1                                               # через 10 минут — снова


def test_ceny_nuzhnyj_vid_a_ne_lyuboj_i_staryj_format_kesha(s):
    """Astra, круг 1 (б): в кэше только spot, а машина обычная → «обычную» дочитываем (раньше любой ключ «размер|…» отменял запрос, и сторож гасил «нет цены»).
    Кэш старого формата (без popytki и sboj) читается без падения."""
    s.fa.vm('vm1', spot=False)
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    sn, _ = AZ.snimok(az, sub, 'RemLab', T0, {})
    staryj = dict(ts=T0.isoformat(), ceny={'Standard_D8as_v5|westeurope|spot': 0.08})
    k = AZ.ceny_zhivye(s.fa, sn, staryj, T0 + timedelta(minutes=5))
    assert k['ceny']['Standard_D8as_v5|westeurope|obych'] == 0.4 and k['ts'] == staryj['ts'] and k['sboj'] == {}
    s.fa.vm('vm1', spot=True)                                                       # spot-машине хватает spot-цены: в сеть не ходим
    sn2, _ = AZ.snimok(az, sub, 'RemLab', T0, {})
    n = len(s.fa.vyzovy)
    assert AZ.ceny_zhivye(s.fa, sn2, staryj, T0 + timedelta(minutes=5)) is staryj and len(s.fa.vyzovy) == n


def test_ceny_sboj_zaprosa_pomechaetsya_i_snimaetsya_posle_vosstanovleniya(s):
    s.fa.vm('vm1')
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    sn, _ = AZ.snimok(az, sub, 'RemLab', T0, {})
    s.fa.kod['prices.azure.com'] = 500
    k = AZ.ceny_zhivye(s.fa, sn, None, T0)
    assert k['ceny'] == {} and k['sboj'] == {'Standard_D8as_v5|westeurope|spot': T0.isoformat()}
    n = len(s.fa.vyzovy)
    k2 = AZ.ceny_zhivye(s.fa, sn, k, T0 + timedelta(minutes=9))
    assert k2 is k and len(s.fa.vyzovy) == n                                        # до 10 минут не повторяем
    k3 = AZ.ceny_zhivye(s.fa, sn, k, T0 + timedelta(minutes=11))
    assert len(s.fa.vyzovy) == n + 1 and k3['sboj'] == {'Standard_D8as_v5|westeurope|spot': T0.isoformat()}     # повтор упал: метка — время ПЕРВОГО провала
    del s.fa.kod['prices.azure.com']
    k4 = AZ.ceny_zhivye(s.fa, sn, k3, T0 + timedelta(minutes=22))
    assert k4['ceny']['Standard_D8as_v5|westeurope|spot'] == 0.08 and k4['sboj'] == {}


def test_tik_sboj_cen_lgota_15_minut_potom_net_ceny_osvobodit(s):
    """Астра (г): сайт цен лёг на первой же машине — 15 минут «нет цены» не гасит; позже — гасит (защита от неизвестного расхода остаётся)."""
    s.ceny.write_text('{}')
    s.fa.vm('vm1', minut=5)
    s.fa.kod['prices.azure.com'] = 500
    s.tik('chitat', now=T0)
    assert 'нет цены' not in s.vse_teksty()
    s.tik('chitat', now=T0 + timedelta(minutes=14))
    assert 'нет цены' not in s.vse_teksty()
    s.tik('chitat', now=T0 + timedelta(minutes=16))
    assert 'нет цены Standard_D8as_v5' in s.vse_teksty()


def test_tik_pustoj_prajs_razmera_bez_sboya_srazu_net_ceny(s):
    """Сайт ответил 200, но цены размера нет (опечатка, снятый размер) — это не сбой: льготы нет."""
    s.ceny.write_text('{}')
    s.fa.vm('vm1', sku='Standard_Nope_v9', minut=5)
    orig = s.fa.__class__.__call__

    def pustoj(self, method, url, zag, telo, taimaut=15):
        return (200, {'Items': []}) if url.startswith(AZ.PRICES) else orig(self, method, url, zag, telo, taimaut)
    s.fa.__class__.__call__ = pustoj
    try:
        s.tik('chitat', now=T0)
    finally:
        s.fa.__class__.__call__ = orig
    assert 'нет цены Standard_Nope_v9' in s.vse_teksty()


def test_ceny_odin_razmer_v_dvuh_regionah_kazhdyj_po_svoej_cene_a_fajl_glavnee(s):
    """Astra, круг 1 (в): ключ цены был «размер|вид» без региона — цена одного региона подменяла другую. Теперь «размер|регион|вид»; цена из файла «размер|вид» главнее."""
    def prajs(method, url, zag, telo, taimaut=15):
        reg = re.search(r'armRegionName eq .([a-z]+)', urllib.parse.unquote_plus(url)).group(1)
        return 200, {'Items': [dict(currencyCode='USD', retailPrice={'swedencentral': 4.0, 'germanywestcentral': 5.0}[reg], skuName='NC24ads A100 v4', productName='NCads')]}
    vm_a = dict(tip='vm', sku='Standard_NC24ads_A100_v4', loc='swedencentral', spot=False)
    vm_b = dict(vm_a, loc='germanywestcentral')
    k = AZ.ceny_zhivye(prajs, dict(resursy=[vm_a, vm_b]), None, T0)
    assert k['ceny'] == {'Standard_NC24ads_A100_v4|swedencentral|obych': 4.0, 'Standard_NC24ads_A100_v4|germanywestcentral|obych': 5.0}
    assert G.stoimost_chasa(vm_a, k['ceny']) == 4.0 and G.stoimost_chasa(vm_b, k['ceny']) == 5.0
    assert G.stoimost_chasa(dict(vm_a, loc='uksouth'), k['ceny']) is None                       # региона нет в кэше — цены нет, чужую не подставляем
    assert G.stoimost_chasa(dict(vm_a, loc='uksouth'), {'Standard_NC24ads_A100_v4|obych': 7.0}) == 7.0     # цена из файла — на любой регион
    staryj = dict(ts=T0.isoformat(), ceny={'Standard_NC24ads_A100_v4|obych': 4.0})                # кэш прежнего формата: цену без региона отбрасываем и спрашиваем заново
    k2 = AZ.ceny_zhivye(prajs, dict(resursy=[vm_b]), staryj, T0 + timedelta(minutes=1))
    assert k2['ceny'] == {'Standard_NC24ads_A100_v4|germanywestcentral|obych': 5.0}


def test_файл_цен_главнее_живых(s):
    s.fa.vm('vm1', cpu=90.0, set_b=5e7)
    s.ceny.write_text(json.dumps({'Standard_D8as_v5|spot': 7.0}))
    s.tik('chitat')
    c = G.otkryt(str(s.t / 'g.sqlite'))
    assert G.sost(c, 'ceny_kesh')['ceny']['Standard_D8as_v5|westeurope|spot'] == 0.08   # живая цена в кэше, а расчёт идёт по файлу (проверено ниже)
    s.tik('chitat', T0 + timedelta(minutes=60))
    assert round(c.execute('SELECT sum(summa) FROM rashod').fetchone()[0], 2) == 7.0


# ── структура ───────────────────────────────────────────────────────────────────────────────────
def test_azure_storozh_только_стандартная_библиотека_и_без_опасного():
    t = open(os.path.join(STOROZH, 'azure_storozh.py'), encoding='utf-8').read()
    for zapret in ('subprocess', 'os.system', 'claude', 'tmux', 'print(', 'logging', 'guard.env', 'open(0', 'eval(', 'exec('):
        assert zapret not in t, zapret
    moduli = {a.name.split('.')[0] for u in ast.walk(ast.parse(t)) if isinstance(u, ast.Import) for a in u.names}
    moduli |= {u.module.split('.')[0] for u in ast.walk(ast.parse(t)) if isinstance(u, ast.ImportFrom)}
    assert moduli <= set(sys.stdlib_module_names), moduli
    hosty = set(re.findall(r'https://[a-z.]+', t))
    assert hosty == {'https://management.azure.com', 'https://login.microsoftonline.com', 'https://prices.azure.com', 'https://www.ecb.europa.eu'}, hosty   # ЕЦБ — курс фунта, без ключей


def test_sekret_не_попадает_в_исключения_и_repr():
    az = AZ.Azure(TEN, CLI, SEKRET, http=lambda *a, **k: (401, {'error': {'code': 'invalid_client', 'message': SEKRET}}))
    with pytest.raises(AZ.Oshibka) as e:
        az.get(OBL + '/resources')
    assert SEKRET not in str(e.value) and 'invalid_client' in str(e.value)
    assert SEKRET not in repr(vars(az).get('http', '')) and 'client_secret' not in str(e.value)


def test_error_code_с_секретом_внутри_не_печатается():
    az = AZ.Azure(TEN, CLI, SEKRET, http=lambda *a, **k: (401, {'error': {'code': SEKRET}}))
    with pytest.raises(AZ.Oshibka) as e:
        az.get(OBL + '/resources')
    assert SEKRET not in str(e.value) and str(e.value) == 'токен: 401'


def test_назначение_с_чужим_scope_или_чужим_id_не_снимается(s):
    s.fa.roli = [rol(G1, scope=f'/subscriptions/{SUB}', id_scope=OBL),         # id в группе, а scope — вся подписка
                 rol(G2, scope=OBL, id_scope=f'/subscriptions/{SUB}')]          # scope — группа, а id — на подписке
    az, sub = AZ.iz_okruzheniya(ENV, 'boevoj', s.fa)
    snyato, vne = AZ.Ispolnitel(az, sub, 'RemLab', KTL).snyat_rol()
    assert (snyato, vne) == (0, 2) and s.fa.zapisi() == [] and len(s.fa.roli) == 2


def test_отказ_azure_при_снятии_роли_это_тревога_и_повтор_на_следующем_тике(s):
    s.fa.roli = [rol(G1)]
    az, sub = AZ.iz_okruzheniya(ENV, 'boevoj', s.fa)
    s.fa.kod = {'/roleAssignments/': 500}
    stroki, _, sdelano = AZ.Ispolnitel(az, sub, 'RemLab', KTL).primenit(dict(azure_ok=True, resursy=[]), [], dict(prichina='x'), T0, {}, False)
    assert not sdelano and any(x.startswith('❗ роль не снята: снять роль: 500') for x in stroki) and len(s.fa.roli) == 1
    s.fa.kod = {}
    stroki, _, sdelano = AZ.Ispolnitel(az, sub, 'RemLab', KTL).primenit(dict(azure_ok=True, resursy=[]), [], dict(prichina='x'), T0, {}, False)
    assert sdelano and s.fa.roli == []


def test_kontroller_id_только_настоящий_guid(tmp_path):
    f = tmp_path / 'k.conf'
    for plokho in ('KONTROLLER_OBJECT_ID=../../x', 'KONTROLLER_OBJECT_ID=', 'drugoe=1', f'KONTROLLER_OBJECT_ID={KTL[:-1]}'):
        f.write_text(plokho + '\n')
        assert AZ.kontroller_id(str(f)) is None, plokho
    f.write_text(f'AZURE_TENANT_ID={TEN}\nKONTROLLER_OBJECT_ID={KTL.upper()}\n')
    assert AZ.kontroller_id(str(f)) == KTL
    assert AZ.kontroller_id(str(tmp_path / 'net')) is None


def test_videl_держится_между_тиками_и_простой_накапливается(s):
    s.fa.bez_vremeni = True                         # статус без времени: «когда впервые увидели» — единственный источник
    s.fa.vm('vm1', cpu=1.0)
    s.tik('boevoj', T0)
    assert s.fa.zapisi() == [] and s.fa.vms[vmid('vm1')]['run'] is True          # простоя ещё 0 минут
    s.tik('boevoj', T0 + timedelta(minutes=21))
    assert s.fa.vms[vmid('vm1')]['run'] is False                                 # 21 минута простоя — гасим


def test_outbox_старше_суток_чистится(tmp_path):
    papka = tmp_path / 'o'
    papka.mkdir()
    staryj, svezhij = papka / 'old.json', papka / 'new.json'
    for f in (staryj, svezhij):
        f.write_text('{}')
    t = os.path.getmtime(staryj) - 90000
    os.utime(staryj, (t, t))
    G.outbox_dopisat(str(papka), T0, ['а'])
    assert not staryj.exists() and svezhij.exists() and len(os.listdir(papka)) == 2


def test_кривой_tenant_и_адрес_вне_azure_отвергаются():
    with pytest.raises(AZ.Oshibka):
        AZ.Azure('../x', CLI, SEKRET)
    with pytest.raises(AZ.Oshibka):
        AZ.http_urllib('GET', 'https://evil.example/x', {}, None)
    with pytest.raises(AZ.Oshibka):
        AZ.http_urllib('GET', 'http://management.azure.com/x', {}, None)


def test_права_роли_сторожа_покрывают_чтение_executions_и_действия():
    # каждый вызов чтения в azure_storozh.py → право в роли (иначе бой «слеп» на этом виде ресурса)
    for p in ('Microsoft.Resources/subscriptions/resourceGroups/resources/read', 'Microsoft.Compute/virtualMachines/read',
              'Microsoft.Compute/virtualMachines/instanceView/read', 'Microsoft.Compute/disks/read', 'Microsoft.Compute/virtualMachineScaleSets/read',
              'Microsoft.App/jobs/read', 'Microsoft.CognitiveServices/accounts/deployments/read', 'Microsoft.Insights/metrics/read',
              'Microsoft.Authorization/roleAssignments/read'):
        assert p in G.PRAVA_CHTENIYA, p
    assert 'Microsoft.App/jobs/executions/read' in G.PRAVA_CHTENIYA
    for p in ('Microsoft.Compute/virtualMachines/deallocate/action', 'Microsoft.App/jobs/stop/action',
              'Microsoft.CognitiveServices/accounts/deployments/delete', 'Microsoft.Authorization/roleAssignments/delete'):
        assert p in G.ROL_DEJSTVIYA


def test_dropin_chtenie_отключает_изоляцию_сети_и_подключает_ключ():
    t = open(os.path.join(KORNI, 'infra', 'azure-guard', 'remlab-guard.service.d', 'chtenie.conf'), encoding='utf-8').read()
    kv = {}
    for line in t.splitlines():
        if '=' in line and not line.startswith('#'):
            kv.setdefault(line.split('=', 1)[0], []).append(line.split('=', 1)[1])
    assert kv['PrivateNetwork'] == ['no'] and kv['RestrictAddressFamilies'] == ['', 'AF_UNIX AF_INET AF_INET6']
    assert kv['EnvironmentFile'] == ['/etc/remlab-guard/guard.env'] and kv['LogsDirectory'] == ['remlab-guard'] and kv['LogsDirectoryMode'] == ['0755']
    ex = [x for x in kv['ExecStart'] if x]
    assert len(ex) == 1 and kv['ExecStart'][0] == '' and '--azure' in ex[0] and '--rezhim-fajl /etc/remlab-guard.d/rezhim' in ex[0]
    assert '--zhurnal /var/log/remlab-guard/alerts.log' in ex[0] and '--outbox /var/log/remlab-guard/outbox' in ex[0]
    assert 'ReadWritePaths' not in kv or all('/etc' not in x for x in kv['ReadWritePaths'])



@pytest.mark.parametrize("rezhim, zhivoj", [("proba", False), ("chitat", False), ("boevoj", True)])
def test_pulsu_storozha_verit_kontroller_tolko_v_boevom_rezhime(s, rezhim, zhivoj):
    """Сквозная проверка: настоящий пульс сторожа (а не нарисованный в тестах контроллера) читает настоящий контроллер."""
    import kontroller as K
    s.tik(rezhim)
    prichina = K.puls_storozha(str(s.puls), T0, P.PO_UMOLCHANIYU)
    assert (prichina is None) == zhivoj, prichina


# ── причины «Azure не читается» простыми словами и «снова читается» (Z113, тест владельца: отозвать права — сторож должен заметить и сказать) ──
@pytest.mark.parametrize("oshibka,chast", [
    ('токен: 401 invalid_client', 'секрет отозван, удалён или просрочен'),
    ('токен: 400 unauthorized_client', 'секрет отозван'),
    ('токен: 400 invalid_request', 'проверьте ID приложения'),
    ('токен: 503', 'временно не отвечает'),
    ('чтение 403 AuthorizationFailed', 'сняли права'),
    ('чтение 401', 'отклонил вход'),
    ('чтение 404 ResourceGroupNotFound', 'группа RemLab на месте'),
    ('чтение 500', 'временно не отвечает'),
    ('сеть', 'нет связи'),
    ('нет tenant/client/secret ключа сторожа', 'вставьте его в боте'),
    ('что-то новое', 'что-то новое'),])
def test_prichina_ru_po_kodu_chelovecheski(oshibka, chast):
    r = G.prichina_ru(oshibka)
    assert chast in r and len(r) <= 200


def test_klyuch_otozvan_sekret_udalen_vladeltsu_skazano_prichinoj(s, monkeypatch):
    """Владелец удалил временный секрет в портале: вход даёт 401 — в пульсе, журнале и тревоге владельцу причина словами, секрета нет нигде."""
    monkeypatch.setenv('AZURE_CLIENT_SECRET', 'drugoj-' + SEKRET)
    p = s.tik('chitat')
    assert p['azure_ok'] is False and 'секрет отозван, удалён или просрочен' in p['prichina']
    tr = [t for t in s.outbox() if t.startswith('Azure не читается') or 'Azure не читается' in t]
    assert len(tr) == 1 and 'секрет отозван, удалён или просрочен' in tr[0] and 'invalid_client' in tr[0]
    assert SEKRET not in s.vse_teksty() and 'drugoj-' not in s.vse_teksty()


def test_prava_snyaty_403_vladeltsu_skazano_prichinoj(s):
    """Владелец снял роль у ключа: вход проходит, чтение даёт 403 — «у ключа сторожа сняли права»; ничего не гасим."""
    s.fa.vm('vm1', cpu=1.0)
    s.fa.kod = {'/resources?': 403}
    p = s.tik('boevoj')
    assert p['azure_ok'] is False and 'сняли права' in p['prichina']
    assert any('сняли права' in t for t in s.outbox()) and s.fa.zapisi() == []
    assert SEKRET not in s.vse_teksty()


def test_snova_chitaetsya_odin_raz_i_tolko_posle_sboya(s):
    s.fa.kod = {'/resources?': 500}
    s.tik('chitat', T0)
    s.fa.kod = {}
    p = s.tik('chitat', T0 + timedelta(minutes=7))
    assert p['azure_ok'] is True and 'prichina' not in p
    assert [t for t in s.outbox() if 'снова читается' in t] == []                     # 7 минут — короткий сбой: ни «не читается», ни «снова» в чат не идут
    assert any('не читался 7 мин' in z for z in s.zhurnal())                          # но в журнале сторожа он есть
    s.fa.kod = {'/resources?': 500}
    s.tik('chitat', T0 + timedelta(minutes=10))
    s.fa.kod = {}
    s.tik('chitat', T0 + timedelta(minutes=40))
    assert [t.split('] ')[-1] for t in s.outbox() if 'снова читается' in t] == ['Azure снова читается (не читался 30 мин)']   # долгий простой — говорим
    s.tik('chitat', T0 + timedelta(minutes=41))
    assert len([t for t in s.outbox() if 'снова читается' in t]) == 1                 # второй раз не говорим


def test_proba_ne_zapominaet_sboj_i_pervoe_chtenie_ne_govorit_snova(s):
    """В пробе Azure не читают — «не читается» там не сбой; первое настоящее чтение после установки не должно объявлять «снова»."""
    s.tik('proba', T0, http=lambda *a, **k: pytest.fail('сеть'))
    s.tik('chitat', T0 + timedelta(minutes=30))
    assert not [t for t in s.outbox() if 'снова' in t]


# ── Z113: снимок читает метки раннера CI и учётки OpenAI (job / remlab-servis) ──
def test_snimok_chitaet_metku_rannera_na_ip_i_metku_servisa_uchetki_openai(s):
    oai_id = f'{OBL}/providers/Microsoft.CognitiveServices/accounts/remlab-openai-sc'
    s.fa.oai[oai_id] = ['gpt-6-luna']
    s.fa.oai_tegi[oai_id] = {'remlab-servis': 'gpt', 'remlab-sozdal': 'r4', 'remlab-potolok-doll-mes': '450'}
    ipid = f'{OBL}/providers/Microsoft.Network/publicIPAddresses/ci-ip'
    s.fa.prochee = [dict(id=ipid, type='Microsoft.Network/publicIPAddresses', location='x', tags={'job': 'ci-z113-1', 'remlab-do': '2026-12-24T20:00:00Z'})]
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    sn, _ = AZ.snimok(az, sub, 'RemLab', T0, {})
    po = {r['id'].rsplit('/', 1)[-1]: r for r in sn['resursy']}
    assert po['remlab-openai-sc']['teg_servis'] == 'gpt' and po['remlab-openai-sc']['teg_job'] is None and po['remlab-openai-sc']['rabotaet']
    assert po['ci-ip']['tip'] == 'publichnyj_ip' and po['ci-ip']['teg_job'] == 'ci-z113-1'


def test_boevoj_uchetka_gpt_s_razvertyvaniem_ne_gasitsya_i_net_trevogi(s):
    oai_id = f'{OBL}/providers/Microsoft.CognitiveServices/accounts/remlab-openai-sc'
    s.fa.oai[oai_id] = ['gpt-6-luna']
    s.fa.oai_tegi[oai_id] = {'remlab-servis': 'gpt'}
    s.tik('boevoj')
    assert s.fa.zapisi() == [] and s.fa.oai[oai_id] == ['gpt-6-luna'] and 'неизвестный ресурс' not in s.vse_teksty()


def test_boevoj_uchetka_openai_bez_metok_po_prezhnemu_теряет_razvertyvaniya(s):
    oai_id = f'{OBL}/providers/Microsoft.CognitiveServices/accounts/oai-chuzhaya'
    s.fa.oai[oai_id] = ['gpt-x']
    s.fa.oai_tegi[oai_id] = {}
    s.tik('boevoj')
    assert [m for m, u in s.fa.zapisi()] == ['DELETE'] and s.fa.oai[oai_id] == []


def test_boevoj_ip_rannera_s_metkoj_job_bez_trevogi_a_bez_metki_trevoga(s):
    s.fa.prochee = [dict(id=f'{OBL}/providers/Microsoft.Network/publicIPAddresses/ci-ip', type='Microsoft.Network/publicIPAddresses', location='x', tags={'job': 'ci-z113-1'})]
    s.tik('boevoj')
    assert 'publichnyj_ip' not in s.vse_teksty() and s.fa.zapisi() == []
    s.fa.prochee = [dict(id=f'{OBL}/providers/Microsoft.Network/publicIPAddresses/ip-bez-metki', type='Microsoft.Network/publicIPAddresses', location='x', tags={})]
    s.tik('boevoj', T0 + timedelta(minutes=5))
    assert any('publichnyj_ip' in z and 'не трогать' in z for z in s.zhurnal()) and s.fa.zapisi() == []


def test_boevoj_snimok_chitaet_remlab_do_i_prosrochennyj_resurs_dayot_trevogu_bez_dejstvij(s):
    tegi = {'job': 'ci-z113-1', 'remlab-do': '2026-12-23T09:00:00Z'}                         # T0 позже срока на часы
    s.fa.prochee = [dict(id=f'{OBL}/providers/Microsoft.Network/publicIPAddresses/ci-ip', type='Microsoft.Network/publicIPAddresses', location='x', tags=tegi),
                    dict(id=f'{OBL}/providers/Microsoft.Storage/storageAccounts/z113blob', type='Microsoft.Storage/storageAccounts', location='x',
                         tags={'job': 'z113-blob'})]                                          # без remlab-do — срок не проверяется
    az, sub = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    sn, _ = AZ.snimok(az, sub, 'RemLab', T0, {})
    po = {r['id'].rsplit('/', 1)[-1]: r for r in sn['resursy']}
    assert po['ci-ip']['teg_do'] == '2026-12-23T09:00:00Z' and po['z113blob']['teg_do'] is None
    s.tik('boevoj')
    assert any('ci-ip' in z and 'удаление не прошло' in z and 'не трогать' in z for z in s.zhurnal()) and s.fa.zapisi() == []
    assert not any('z113blob' in z for z in s.zhurnal())


# ── Z113 ❓90: боевой потолок GPT по токенам (метрики Azure Monitor × цена модели): сутки gpt_sutki, месяц potolki.gpt → сторож снимает развёртывания, ❗, возврат командой ──
GPT_ID = f'{OBL}/providers/Microsoft.CognitiveServices/accounts/remlab-openai-sc'
ASTRA = 'gpt-6.3-astra'


def gpt_stend(s, sutki=None, mes=None, razv=(ASTRA,), porogi=None, modeli=None):
    """Учётка с меткой remlab-servis=gpt и развёртываниями; токены (вход, выход) за сутки и за месяц по развёртываниям; пороги — копия с правкой."""
    s.fa.oai[GPT_ID] = list(razv)
    s.fa.oai_tegi[GPT_ID] = {'remlab-servis': 'gpt'}
    s.fa.oai_model.update(modeli or {})
    s.fa.tokeny_sutki = dict(sutki or {})
    s.fa.tokeny_mes = dict(mes) if mes is not None else None
    if porogi:
        p = json.loads(json.dumps(P.PO_UMOLCHANIYU))
        for k, v in porogi.items():
            if k == 'potolki_gpt':
                p['potolki']['gpt'] = v
            else:
                p[k] = v
        s.porogi.write_text(json.dumps(p))


def test_gpt_ne_vyshe_potolkov_nichego_ne_snimaet_a_chtenie_ne_chashche_raza_v_2_minuty(s):
    gpt_stend(s, {ASTRA: (100_000, 10_000)})                                                   # 0,8 + 0,4 = 1,2 долл.
    zaprosy = lambda: [p for p in s.fa.metriki_zaprosy if 'timespan=2026-12-21' not in p]        # noqa: E731  — без суточной сверки (она читает позавчерашний день)
    s.tik('boevoj')
    s.tik('boevoj', T0 + timedelta(minutes=1))
    assert s.fa.zapisi() == [] and s.fa.oai[GPT_ID] == [ASTRA] and len(zaprosy()) == 2                    # сутки + месяц, второй тик — из кэша
    s.tik('boevoj', T0 + timedelta(minutes=3))
    assert len(zaprosy()) == 4 and s.fa.zapisi() == [] and '❗ GPT' not in s.vse_teksty()


def test_gpt_zapros_metrik_tolko_chtenie_i_po_razvertyvaniyam(s):
    gpt_stend(s, {ASTRA: (1, 1)})
    s.tik('boevoj')
    assert all('ProcessedPromptTokens,GeneratedTokens' in p and "ModelDeploymentName eq '*'" in p and 'aggregation=Total' in p for p in s.fa.metriki_zaprosy)
    assert any('interval=PT1H' in p for p in s.fa.metriki_zaprosy) and any('interval=P1D' in p and 'timespan=2026-12-01T00:00:00Z/' in p for p in s.fa.metriki_zaprosy)
    assert all(m == 'GET' for m, u in s.fa.vyzovy if 'insights/metrics' in u)


def test_gpt_sutki_vyshe_poroga_boevoj_snimaet_razvertyvanie_pishet_trevogu_i_ne_schitaet_oshibkoj(s):
    gpt_stend(s, {ASTRA: (2_000_000, 150_000)})                                                # цена astra короткого контекста: 16 + 6 = 22 долл.
    p = s.tik('boevoj')
    assert [m for m, u in s.fa.zapisi()] == ['DELETE'] and s.fa.oai[GPT_ID] == []
    z = ' '.join(s.zhurnal())
    assert '❗ GPT: сутки 22.00 долл. ≥ 20' in z and 'снимаю развёртывания учётки remlab-openai-sc' in z and 'remlab_guard vernut-gpt' in z
    assert p['schetchik'] == 0 and p['rol_snyata'] is False                                    # не ошибка контроллера: роль цела
    sn = G.sost(G.otkryt(str(s.t / 'g.sqlite')), 'gpt_snyato')
    assert sn[0]['razv'] == [dict(imya=ASTRA, model=ASTRA, versiya='2026-12-01', sku='GlobalStandard', tpm_k=1)]
    s.tik('boevoj', T0 + timedelta(minutes=2))
    assert len([m for m, u in s.fa.zapisi() if m == 'DELETE']) == 1                            # пусто — второй раз не трогает


def test_gpt_cena_po_modelyam_te_zhe_tokeny_luna_ne_srabatyvaet_astra_srabatyvaet(s):
    gpt_stend(s, {'gpt-6-luna': (2_000_000, 150_000)}, razv=('gpt-6-luna',), modeli={'gpt-6-luna': 'gpt-6-luna'})   # цена luna: 0,2 + 0,075 = 0,275 долл.
    s.tik('boevoj')
    assert s.fa.zapisi() == [] and s.fa.oai[GPT_ID] == ['gpt-6-luna']
    gpt_stend(s, {ASTRA: (2_000_000, 150_000)}, razv=(ASTRA,))                                  # те же токены — но astra: в 80 раз дороже
    s.tik('boevoj', T0 + timedelta(minutes=5))
    assert s.fa.oai[GPT_ID] == [] and 'сутки 22.00' in ' '.join(s.zhurnal())


def test_gpt_obe_modeli_v_odnoj_uchetke_summiruyutsya_po_svoim_cenam(s):
    gpt_stend(s, {ASTRA: (500_000, 50_000), 'gpt-6-luna': (2_000_000, 200_000)}, razv=(ASTRA, 'gpt-6-luna'), modeli={'gpt-6-luna': 'gpt-6-luna'})
    s.tik('boevoj')                                                                              # astra 4+2=6; luna 0,2+0,1=0,3; всего 6,3 < 20
    assert s.fa.zapisi() == []
    gpt_stend(s, {ASTRA: (800_000, 90_000), 'gpt-6-luna': (2_000_000, 200_000)})                  # astra 6,4+3,6=10; +0,3 = 10,3 < 20
    s.tik('boevoj', T0 + timedelta(minutes=5))
    assert s.fa.zapisi() == []
    gpt_stend(s, {ASTRA: (1_500_000, 200_000), 'gpt-6-luna': (2_000_000, 200_000)})               # 12+8+0,3 = 20,3 ≥ 20
    s.tik('boevoj', T0 + timedelta(minutes=10))
    assert s.fa.oai[GPT_ID] == [] and 'сутки 20.30' in ' '.join(s.zhurnal())


def test_gpt_razvertyvanie_ne_iz_tablicy_cen_schitaetsya_po_samoj_dorogoj(s):
    gpt_stend(s, {'mystery': (2_000_000, 150_000)}, razv=('mystery',), modeli={'mystery': 'mystery-model'})
    s.tik('boevoj')
    assert s.fa.oai[GPT_ID] == [] and 'сутки 22.00' in ' '.join(s.zhurnal())                   # цена astra — запас


def test_gpt_imya_s_luna_iz_snyatogo_razvertyvaniya_idet_po_cene_luna():
    ceny = AZ._ceny_gpt(None)
    class Az:
        def get(self, put):
            return {'value': [dict(name=dict(value=n), timeseries=[dict(metadatavalues=[dict(name=dict(value='ModelDeploymentName'), value='test-udalenie-luna')],
                                                                     data=[dict(total=v)])]) for n, v in (('ProcessedPromptTokens', 10_000_000.0), ('GeneratedTokens', 0.0))]}
    d = AZ.schet_gpt(Az(), [dict(id=GPT_ID, razv_info=[])], T0)                                 # развёртывания уже нет в снимке, имя — по подстроке «luna»
    assert ceny and d['ok'] and d['sutki'] == pytest.approx(1.0) and d['bez_ceny'] == [] and d['po_razv']['test-udalenie-luna']['sutki'] == pytest.approx(1.0)


def test_gpt_mesyac_vyshe_potolka_snimaet_a_sutki_malo(s):
    gpt_stend(s, {ASTRA: (10_000, 1_000)}, mes={ASTRA: (1_000_000, 100_000)}, porogi={'potolki_gpt': 10})     # месяц 8+4 = 12 ≥ 10
    s.tik('boevoj')
    z = [x for x in s.zhurnal() if '❗ GPT' in x][0]
    assert s.fa.oai[GPT_ID] == [] and 'месяц 12.00 долл. ≥ 10' in z and 'сутки' not in z


def test_gpt_proba_na_poroge_0_01_v_kopii_porogov_chitat_ne_snimaet_nastoyashchee(s):
    gpt_stend(s, {ASTRA: (2_000, 0)}, porogi={'gpt_sutki': 0.01, 'potolki_gpt': 0.01})          # 0,016 долл.
    s.tik('chitat')
    assert s.fa.zapisi() == [] and s.fa.oai[GPT_ID] == [ASTRA]                                   # чтение: «сняла бы», Azure не тронут
    z = ' '.join(s.zhurnal())
    assert 'сняла бы развёртывания' in z and 'сутки 0.02 долл. ≥ 0.01' in z and 'месяц 0.02 долл. ≥ 0.01' in z
    s.tik('proba', T0 + timedelta(minutes=30))
    assert s.fa.zapisi() == [] and s.fa.oai[GPT_ID] == [ASTRA]


def test_vernut_gpt_pechataet_chto_vernut_pauza_sutochnogo_a_mesyachnyj_ne_snimaetsya(s, capsys):
    gpt_stend(s, {ASTRA: (2_000_000, 150_000)})
    s.tik('boevoj')
    assert s.fa.oai[GPT_ID] == []
    s.tik('boevoj', T0 + timedelta(minutes=2))                                                  # служба видит пустую учётку — очередь гашения закрыта
    argv = ['--baza', str(s.t / 'g.sqlite'), '--porogi', str(s.porogi), '--puls', str(s.puls), '--zhurnal', str(s.zh), '--sejchas', (T0 + timedelta(minutes=10)).isoformat(),
            'vernut-gpt']
    capsys.readouterr()
    assert G.main(argv) == 0
    o = json.loads(capsys.readouterr().out)
    assert o['snyato'][0]['razv'][0]['imya'] == ASTRA and o['pauza_sutochnogo_poroga_do'] == '2026-12-25T00:00:00+00:00' and 'создайте их заново' in o['kak_vernut']
    s.fa.oai[GPT_ID] = [ASTRA]                                                                   # вернули руками (сторож сам не создаёт)
    s.tik('boevoj', T0 + timedelta(minutes=40))
    assert s.fa.oai[GPT_ID] == [ASTRA]                                                           # суточный порог на паузе — не снимает
    p = json.loads(json.dumps(P.PO_UMOLCHANIYU))
    p['potolki']['gpt'] = 10
    s.porogi.write_text(json.dumps(p))
    s.tik('boevoj', T0 + timedelta(minutes=60))
    assert s.fa.oai[GPT_ID] == [] and 'месяц 22.00' in ' '.join(s.zhurnal())                    # месячный паузой не снимается
    assert G.sost(G.otkryt(str(s.t / 'g.sqlite')), 'gpt_snyato')[0]['razv']
    capsys.readouterr()
    G.main(argv)
    assert json.loads(capsys.readouterr().out)['snyato']


def test_gpt_metriki_ne_chitayutsya_trevoga_raz_v_6_chasov_i_nichego_ne_snimaetsya(s):
    gpt_stend(s, {ASTRA: (99_000_000, 0)})
    s.fa.metriki_kod = 403
    s.tik('boevoj')
    assert [x for x in s.zhurnal() if 'не работает' in x] == []                       # первые 30 минут — тишина (К3 идёт с 30-й)
    assert s.fa.zapisi() == [] and s.fa.oai[GPT_ID] == [ASTRA]
    s.tik('boevoj', T0 + timedelta(minutes=30))
    z = ' '.join(s.zhurnal())
    assert '❗ потолок GPT по токенам не работает уже 30 мин: расход GPT не читается: чтение 403 AuthorizationFailed' in z and SEKRET not in s.vse_teksty()
    assert len([x for x in s.zhurnal() if 'не работает' in x]) == 1
    assert list(_ogranichen(s)) == ['gpt'] and 'не работает уже 30 мин' in _ogranichen(s)['gpt']    # Z113 2.3: токены не читаются — ограничен только GPT, машины живут
    s.tik('boevoj', T0 + timedelta(hours=1))
    assert len([x for x in s.zhurnal() if 'не работает' in x]) == 1                   # не чаще раза в 6 часов
    s.tik('boevoj', T0 + timedelta(hours=7))
    assert len([x for x in s.zhurnal() if 'не работает' in x]) == 2
    assert s.fa.zapisi() == []                                                        # и так ничего не выключено


def test_gpt_chtenie_idet_i_po_uchetke_bez_metki_gpt_no_potolok_gpt_ne_srabatyvaet(s):
    """Было «чтение не запускается без учётки с меткой» — круг 1 Astra, п. 3: Monitor читает ВСЕ учётки OpenAI группы (запрос мимо обёртки виден), потолок GPT снимает только меченую."""
    s.fa.oai[GPT_ID] = ['x']
    s.fa.oai_tegi[GPT_ID] = {'job': 'z113-o'}                                                    # старая учётка без remlab-servis
    s.tik('boevoj')
    assert len(s.fa.metriki_zaprosy) >= 2 and 'GPT по токенам' not in s.vse_teksty()


def test_gpt_metriki_bez_imeni_razvertyvaniya_oshibka_a_ne_nol():
    class Az:
        def get(self, put):
            return {'value': [dict(name=dict(value='ProcessedPromptTokens'), timeseries=[dict(metadatavalues=[], data=[dict(total=5)])])]}
    with pytest.raises(AZ.Oshibka):
        AZ.schet_gpt(Az(), [dict(id=GPT_ID, razv_info=[])], T0)


def _az_tokeny(**tok):
    """Имитация Azure Monitor: токены одного развёртывания astra по четырём метрикам (вход, выход, чтение кэша, запись в кэш)."""
    imena = dict(vhod='ProcessedPromptTokens', vyhod='GeneratedTokens', chtenie='AzureOpenAIContextTokensCached', zapis='AzureOpenAIContextTokensCachedWrite')

    class Az:
        def __init__(self):
            self.puti = []

        def get(self, put):
            self.puti.append(put)
            return {"value": [dict(name=dict(value=imena[k]), timeseries=[dict(metadatavalues=[dict(name=dict(value="ModelDeploymentName"), value=ASTRA)], data=[dict(total=float(v))])])
                              for k, v in tok.items()]}
    return Az()


UCH = [dict(id=GPT_ID, razv_info=[dict(imya=ASTRA, model=ASTRA)])]


def test_gpt_sutki_24_12_po_trem_cenam_azure_a_ne_po_dlinnoj_na_ves_vhod():
    """Сутки 24.12 по метрикам Azure Monitor: счёт Azure — 2,68 долл., старая формула сторожа — 13,21 (весь вход, в том числе кэш, по 16 долл.)."""
    az = _az_tokeny(vhod=801_832, chtenie=575_522, zapis=226_199, vyhod=6_419)
    d = AZ.schet_gpt(az, UCH, T0)
    assert d['sutki'] == pytest.approx(111 * 8 / 1e6 + 575_522 * 0.4 / 1e6 + 226_199 * 10 / 1e6 + 6_419 * 40 / 1e6)
    assert 2.7 < d['sutki'] < 2.8 and d['sutki'] < 13.21 / 4                                    # около 2,75 долл., а не 13,2
    assert 'ProcessedPromptTokens,GeneratedTokens,AzureOpenAIContextTokensCached,AzureOpenAIContextTokensCachedWrite' in urllib.parse.unquote(az.puti[0])


def test_gpt_novyj_vhod_eto_vhod_minus_kesh_i_ne_byvaet_otricatelnym():
    assert AZ.schet_gpt(_az_tokeny(vhod=1_000_000, chtenie=0, zapis=0, vyhod=0), UCH, T0)['sutki'] == pytest.approx(8)                  # кэша нет — весь вход по 8
    assert AZ.schet_gpt(_az_tokeny(vhod=1_000_000, chtenie=1_000_000, zapis=0, vyhod=0), UCH, T0)['sutki'] == pytest.approx(0.4)        # всё из кэша — по 0,4
    assert AZ.schet_gpt(_az_tokeny(vhod=1_000_000, chtenie=0, zapis=1_000_000, vyhod=0), UCH, T0)['sutki'] == pytest.approx(10)         # всё в запись — по 10
    assert AZ.schet_gpt(_az_tokeny(vhod=100, chtenie=600, zapis=600, vyhod=0), UCH, T0)['sutki'] == pytest.approx((600 * 0.4 + 600 * 10) / 1e6)   # метрики разошлись: нового входа не меньше нуля


def test_gpt_vyhod_po_40_i_ceny_iz_faila_dve_cifry_dayut_kesh_po_dolyam_chetyre_berutsya_kak_est():
    az = _az_tokeny(vhod=1_000_000, chtenie=500_000, zapis=100_000, vyhod=1_000_000)
    assert AZ.schet_gpt(az, UCH, T0)['sutki'] == pytest.approx(0.4 * 8 + 0.5 * 0.4 + 0.1 * 10 + 40)
    assert AZ.schet_gpt(az, UCH, T0, {ASTRA: [1, 2]})['sutki'] == pytest.approx(0.4 * 1 + 0.5 * 0.05 + 0.1 * 1.25 + 2)                # два числа: вход, выход; кэш — доли 0,05 и 1,25
    assert AZ.schet_gpt(az, UCH, T0, {ASTRA: [1, 0.1, 3, 2]})['sutki'] == pytest.approx(0.4 * 1 + 0.5 * 0.1 + 0.1 * 3 + 2)             # четыре: вход, чтение, запись, выход
    assert AZ.schet_gpt(az, UCH, T0, {ASTRA: [-1, 2]})['sutki'] == pytest.approx(0.4 * 8 + 0.5 * 0.4 + 0.1 * 10 + 40)                  # плохая цена — таблица по умолчанию


def test_gpt_staryj_format_faila_cen_s_dlinnoj_stupenyu_ne_prinimaetsya():
    """Старый формат [вход, выход, вход_длинный, выход_длинный] не читается как новый [вход, чтение, запись, выход]: чтение (40) больше входа (8) — берём таблицу по умолчанию."""
    assert AZ._ceny_gpt({ASTRA: [8, 40, 16, 60]})[ASTRA] == AZ.CENY_GPT_1M[ASTRA]


# ── Z113 приёмка a1 (269b0fe15): сторож сперва в режиме чтения, потом боевой — боевой обязан снять ──
def test_gpt_chitat_a_potom_boevoj_na_tom_zhe_prohode_snimaet_razvertyvaniya(s):
    """Сухой прогон (чтение) записал «сняла бы»; следующий тик в боевом на той же базе обязан снять и сказать «снимаю», а не молчать."""
    gpt_stend(s, {ASTRA: (2_000, 0)}, porogi={'gpt_sutki': 0.01, 'potolki_gpt': 0.01})
    s.tik('chitat')
    assert s.fa.zapisi() == [] and s.fa.oai[GPT_ID] == [ASTRA] and 'сняла бы развёртывания' in ' '.join(s.zhurnal())
    s.tik('chitat', T0 + timedelta(minutes=3))
    assert s.fa.zapisi() == [] and s.fa.oai[GPT_ID] == [ASTRA]
    s.tik('boevoj', T0 + timedelta(minutes=6))
    assert [m for m, u in s.fa.zapisi()] == ['DELETE'] and s.fa.oai[GPT_ID] == []
    assert 'снимаю развёртывания учётки remlab-openai-sc' in ' '.join(s.zhurnal())
    assert not any('снимаю развёртывания' in t for t in s.outbox())          # К1 — только после подтверждения чтением Azure (шаг 1 совета)
    s.tik('boevoj', T0 + timedelta(minutes=9))
    assert any('снимаю развёртывания' in t for t in s.outbox())
    sn = G.sost(G.otkryt(str(s.t / 'g.sqlite')), 'gpt_snyato')
    assert len(sn) == 1 and sn[0]['razv'][0]['imya'] == ASTRA
    s.tik('boevoj', T0 + timedelta(minutes=9))
    assert len([m for m, u in s.fa.zapisi() if m == 'DELETE']) == 1                              # пусто — второй раз не трогает


def test_gpt_boevoj_potom_chitat_ne_pishet_vtoruyu_zapis_i_ne_govorit_snyala_by(s):
    gpt_stend(s, {ASTRA: (2_000, 0)}, porogi={'gpt_sutki': 0.01, 'potolki_gpt': 0.01})
    s.tik('boevoj')
    assert s.fa.oai[GPT_ID] == []
    s.fa.oai[GPT_ID] = [ASTRA]                                                                   # развёртывание вернули руками, а служба опять в чтении
    n = len(s.zhurnal())
    s.tik('chitat', T0 + timedelta(minutes=5))
    assert len(s.fa.zapisi()) == 1 and 'сняла бы' not in ' '.join(s.zhurnal()[n:])                # чтение ничего не пишет в Azure и второй записи не делает


def test_chitat_potom_boevoj_ne_udvaivaet_schetchik_i_snimaet_chuzhuyu_uchetku(s):
    """То же для остальных правил: неизвестная учётка OpenAI видна в чтении, в боевом её гасят; в счёте срабатываний за сутки — одно, не два."""
    oai_id = f'{OBL}/providers/Microsoft.CognitiveServices/accounts/oai-chuzhaya'
    s.fa.oai[oai_id] = ['gpt-x']
    s.fa.oai_tegi[oai_id] = {}
    s.tik('chitat')
    assert s.fa.zapisi() == [] and s.fa.oai[oai_id] == ['gpt-x']
    p = s.tik('boevoj', T0 + timedelta(minutes=5))
    assert [m for m, u in s.fa.zapisi()] == ['DELETE'] and s.fa.oai[oai_id] == []
    c = G.otkryt(str(s.t / 'g.sqlite'))
    assert c.execute('SELECT count(*) FROM srabatyvaniya').fetchone()[0] == 1 and p['schetchik'] == 1


def test_proba_i_chitat_ne_gasyat_boevoe_srabatyvanie_vtoroj_raz(s):
    """Вернулись в чтение после боевого: ключ боевого срабатывания не пересекается с ключом чтения (в базе ровно одна запись)."""
    oai_id = f'{OBL}/providers/Microsoft.CognitiveServices/accounts/oai-chuzhaya'
    s.fa.oai[oai_id] = ['gpt-x']
    s.fa.oai_tegi[oai_id] = {}
    s.tik('boevoj')
    s.tik('chitat', T0 + timedelta(minutes=5))
    c = G.otkryt(str(s.t / 'g.sqlite'))
    kl = [k for (k,) in c.execute('SELECT klyuch FROM srabatyvaniya')]
    boev = [k[:-len('|boevoj')] for k in kl if k.endswith('|boevoj')]
    assert len(boev) == 1 and boev[0] not in kl                                                   # запись чтения не повторяет боевую (ключи разные)


# ── потолки сервисов плана по счёту Azure (директор 25.12, ❓57): данные и секреты сторож не стирает ──────────────────────────────────────────
# № → (тип ресурса, имя, kind, ServiceName и Meter строки счёта, ключ потолка, что делает: метод и признак в адресе)
SV = {
    4: ('Microsoft.CognitiveServices/accounts', 'remlab-docint-uk', 'FormRecognizer', ('Cognitive Services', 'S0 Read Pages Document'), 'docint', None, ''),
    5: ('Microsoft.Storage/storageAccounts', 'remlabblobhot', 'StorageV2', ('Storage', 'Hot LRS Data Stored'), 'blob', 'PATCH', ''),
    6: ('Microsoft.Storage/storageAccounts', 'remlabblobcool', 'StorageV2', ('Storage', 'Cool LRS Data Stored'), 'kopii', 'PATCH', ''),
    7: ('Microsoft.ContainerRegistry/registries', 'remlabacr', None, ('Container Registry', 'Standard Registry Unit'), 'acr', None, ''),
    8: ('Microsoft.ServiceBus/namespaces', 'remlab-sb-uk', None, ('Service Bus', 'Standard Base Unit'), 'ochered', None, ''),
    9: ('Microsoft.OperationalInsights/workspaces', 'remlab-law-uk', None, ('Log Analytics', 'Data Ingestion'), 'monitor', None, ''),
    11: ('Microsoft.Web/sites', 'remlab-func', 'functionapp', ('Functions', 'Execution Time'), 'funkcii', 'POST', '/stop'),
    12: ('Microsoft.DBforPostgreSQL/flexibleServers', 'remlab-pg-uk', None, ('Azure Database for PostgreSQL', 'B2s Compute'), 'postgres', 'POST', '/stop'),
}
POTOLKI_SV = P.PO_UMOLCHANIYU['potolki']


def sv_stend(s, nomer, ras=None, tegi='auto', props=None):
    """Один сервис плана в группе и счёт за месяц `ras` (по умолчанию — ровно потолок)."""
    tip, imya, kind, (sn, meter), kl, _, _ = SV[nomer]
    i = s.fa.servis(tip, imya, nomer, props=props, kind=kind, tegi=tegi)
    s.fa.koshty = [(POTOLKI_SV[kl] if ras is None else ras, sn, meter, 20261201)]   # месяц набран 1-го числа: сегодняшних трат нет — суточный потолок (Z154) не мешает проверке месячного
    return i


@pytest.mark.parametrize('nomer', sorted(SV))
def test_servis_nizhe_potolka_nichego_ne_delaet_ni_v_chtenii_ni_v_boyu(s, nomer):
    sv_stend(s, nomer, ras=POTOLKI_SV[SV[nomer][4]] - 0.01)
    for rezhim in ('chitat', 'boevoj'):
        s.tik(rezhim)
    assert s.fa.zapisi() == [] and all('90 % месячного лимита' in x and not x.startswith('[') for x in s.outbox())     # ничего не делает; при 99,9 % — только предупреждение К5 (❓375), без «сделал бы»


@pytest.mark.parametrize('nomer', sorted(SV))
def test_servis_na_potolke_boevoj_odno_deistvie_i_ne_povtoryaet_poka_sdelano(s, nomer):
    tip, imya, _, _, kl, metod, priznak = SV[nomer]
    i = sv_stend(s, nomer)
    s.tik('boevoj')
    z = s.fa.zapisi()
    if metod is None:                                                        # реестр образов и очередь (владелец 26.12, TG 5924, 402): в Azure не пишем ничего, только тревога ❗, один раз
        for k in range(1, 4):
            s.tik('boevoj', T0 + timedelta(minutes=2 * k))
        assert s.fa.zapisi() == [] and i in s.fa.sv
        tr = [x for x in s.zhurnal() if x.startswith('не трогать, ❗') and imya in x]
        assert len(tr) == 1 and 'потолок сервиса' in tr[0], s.zhurnal()
        assert G.sost(G.otkryt(str(s.t / 'g.sqlite')), 'servisy_snyato') in (None, [])
        return
    assert len(z) == 1 and z[0][0] == metod and imya in z[0][1] and priznak in z[0][1], z
    for k in range(1, 4):
        s.tik('boevoj', T0 + timedelta(minutes=2 * k))
    assert len(s.fa.zapisi()) == 1                                           # сделано (закрыто, остановлено, удалено): второй раз не трогаем
    teksty = ' | '.join(s.vse_teksty().splitlines())
    assert f'потолок сервиса' in teksty and f'остановлено: {imya}' in teksty
    sn = G.sost(G.otkryt(str(s.t / 'g.sqlite')), 'servisy_snyato')
    assert [x['resurs'] for x in sn] == [i] and sn[0]['info']['imya'] == imya


def test_hranilishche_zakryvaetsya_a_ne_udalyaetsya_dannye_cely(s):
    i = sv_stend(s, 5, props={'publicNetworkAccess': 'Enabled', 'allowBlobPublicAccess': True, 'allowSharedKeyAccess': True})
    s.tik('boevoj')
    assert s.fa.sv[i]['props'] == AZ.ZAKRYT_DOSTUP and i in s.fa.sv           # данные на месте, доступ закрыт
    assert [m for m, _ in s.fa.zapisi()] == ['PATCH']
    sn = G.sost(G.otkryt(str(s.t / 'g.sqlite')), 'servisy_snyato')[0]
    assert sn['bylo'] == {'publicNetworkAccess': 'Enabled', 'allowBlobPublicAccess': True, 'allowSharedKeyAccess': True}   # что было — чтобы вернуть


def test_hranilishche_uzhe_zakryto_ne_trogaem(s):
    sv_stend(s, 5, props=dict(AZ.ZAKRYT_DOSTUP))
    s.tik('boevoj')
    assert s.fa.zapisi() == []


def test_postgres_ostanavlivaetsya_a_cherez_7_dnej_azure_vklyuchil_ostanavlivaetsya_snova(s):
    i = sv_stend(s, 12, props={'state': 'Ready'})
    s.tik('boevoj')
    assert s.fa.sv[i]['props']['state'] == 'Stopped' and i in s.fa.sv        # остановлена, не удалена
    s.tik('boevoj', T0 + timedelta(hours=1))
    assert len(s.fa.zapisi()) == 1
    s.fa.sv[i]['props']['state'] = 'Ready'                                   # Azure включил сам
    s.tik('boevoj', T0 + timedelta(days=7, hours=1))
    assert [m for m, _ in s.fa.zapisi()] == ['POST', 'POST'] and s.fa.sv[i]['props']['state'] == 'Stopped'
    assert not any(m == 'DELETE' for m, _ in s.fa.zapisi())


def test_funkcii_snachala_prilozhenie_potom_plan(s):
    s.fa.koshty = [(POTOLKI_SV['funkcii'], 'Functions', 'Execution Time')]
    sait = s.fa.servis('Microsoft.Web/sites', 'remlab-func', 11, kind='functionapp')
    plan = s.fa.servis('Microsoft.Web/serverfarms', 'remlab-plan', 11)
    s.tik('boevoj')
    assert sait in s.fa.sv and plan in s.fa.sv and s.fa.sv[sait]['props']['state'] == 'Stopped'     # приложение остановлено, не удалено; план не трогаем
    assert [m for m, _ in s.fa.zapisi()] == ['POST'] and all(not u.startswith(AZ.ARM + plan) for _, u in s.fa.zapisi())
    for k in range(1, 4):
        s.tik('boevoj', T0 + timedelta(minutes=2 * k))
    assert [m for m, _ in s.fa.zapisi()] == ['POST'] and sait in s.fa.sv and plan in s.fa.sv       # второй раз не трогаем


def test_sejf_klyuchej_tolko_trevoga_nikogda_ne_udalyaetsya_i_ne_zakryvaetsya(s):
    i = s.fa.servis('Microsoft.KeyVault/vaults', 'remlab-kv-uk', 10)
    s.fa.koshty = [(POTOLKI_SV['sejf'] + 3, 'Key Vault', 'Operations')]
    for k in range(3):
        s.tik('boevoj', T0 + timedelta(minutes=20 * k))
    assert s.fa.zapisi() == [] and i in s.fa.sv
    teksty = s.vse_teksty()
    assert 'не трогать, ❗' in teksty and 'потолок сервиса «Key Vault»' in teksty


def test_servis_v_chtenii_tolko_govorit_chto_sdelal_by(s):
    sv_stend(s, 12)
    s.tik('chitat')
    assert s.fa.zapisi() == []
    assert any(x.startswith('[чтение: сделал бы] выключить: ') and 'потолок сервиса «PostgreSQL»: месяц 60.00 долл. ≥ 60' in x for x in s.zhurnal())
    assert s.outbox() == []                                                           # в чтении ничего не сделано — владельцу в чат не пишем (TG 5575/5580)


def test_servis_bez_metki_remlab_servis_ne_trogaem_dazhe_nad_potolkom(s):
    s.fa.servis('Microsoft.ServiceBus/namespaces', 'chuzhoj-sb', 8, tegi={})
    s.fa.koshty = [(99.0, 'Service Bus', 'Standard Base Unit')]
    s.tik('boevoj')
    assert s.fa.zapisi() == [] and len(s.fa.sv) == 1


def test_metka_ne_shoditsya_s_tipom_tolko_trevoga_odin_raz_i_nichego_ne_delaet(s):
    i = s.fa.servis('Microsoft.Storage/storageAccounts', 'remlabfunc', 11)    # хранилище под номером Functions
    s.fa.koshty = [(99.0, 'Functions', 'Execution Time')]
    s.tik('boevoj')
    s.tik('boevoj', T0 + timedelta(minutes=2))
    assert s.fa.zapisi() == [] and i in s.fa.sv
    assert sum('не сходится с видом ресурса' in x or 'не сходится с типом blob' in x for x in s.vse_teksty().splitlines()) >= 1
    sovpalo = [x for x in s.zhurnal() if 'не сходится с типом blob' in x]
    assert len(sovpalo) == 1                                                   # раз, не на каждом проходе


def test_metka_gpt_i_musor_ne_nomer_servisa():
    for plokho in ('gpt', '7', 'x:7:y', '777:acr', None, '', '7:a b', '7:' + 'a' * 65, '-1:acr', '7:acr\n'):
        assert AZ.nomer_metki(plokho) is None, plokho
    assert AZ.nomer_metki('7:remlabacr') == 7 and AZ.nomer_metki('12:remlab-pg-uk') == 12


def test_raskhod_ne_chitaetsya_ne_delaem_nichego_a_tut_trevoga_odna_bez_povtorov_i_bez_sekreta(s):
    sv_stend(s, 12)
    s.fa.koshty_kod = 429
    for k in range(5):
        s.tik('boevoj', T0 + timedelta(minutes=10 * k))
    assert s.fa.zapisi() == []
    tr = [x for x in s.zhurnal() if 'потолки сервисов по счёту Azure не работают уже 30 мин' in x]    # К3: с 30-й минуты, а тики шли с 0 по 40-ю (удачного чтения не было вовсе)
    assert len(tr) == 1 and 'Throttled' in tr[0] and SEKRET not in s.vse_teksty()
    s.tik('boevoj', T0 + timedelta(hours=7))
    s.tik('boevoj', T0 + timedelta(hours=30))
    assert len([x for x in s.zhurnal() if 'потолки сервисов по счёту Azure не работают' in x]) == 1       # расход по сервисам — без повторов (владелец 26.12, TG 5738)


def test_k3_potolki_snova_rabotayut_odno_soobshchenie_tolko_esli_govorili(s):
    """К3: «потолки снова работают» — только после того, как о поломке уже сказали; короткая поломка (до 30 мин) молчит и в обе стороны."""
    sv_stend(s, 12, ras=1.0)
    s.fa.koshty_kod = 429
    s.tik('boevoj')
    s.fa.koshty_kod = None
    s.tik('boevoj', T0 + timedelta(minutes=10))
    assert [x for x in s.zhurnal() if 'потолки сервисов' in x and 'работа' in x] == []         # 10 минут — тишина, и «починилось» тоже
    s.fa.koshty_kod = 429                                  # последнее удачное чтение — на 10-й минуте: ещё 6 часов потолки считаются по нему и «не работают» никто не говорит
    for k in range(2, 42):
        s.tik('boevoj', T0 + timedelta(minutes=10 * k))
    assert [x for x in s.zhurnal() if 'потолки сервисов' in x and 'не работают' in x and 'уже 30 мин' not in x] == []
    s.fa.koshty_kod = None
    s.tik('boevoj', T0 + timedelta(minutes=500))
    z = [x for x in s.zhurnal() if 'потолки сервисов по счёту Azure' in x and 'работа' in x]
    assert len(z) == 2 and 'не работают уже' in z[0] and 'снова работают (не работали' in z[1]


def test_raskhod_ne_chitaetsya_posle_nachala_gashenia_ochered_ne_sbrasyvaetsya(s):
    sv_stend(s, 12)
    s.fa.kod['remlab-pg-uk/stop'] = 500                                   # остановка не проходит
    s.tik('boevoj')
    s.fa.koshty_kod = 429
    s.tik('boevoj', T0 + timedelta(hours=6, minutes=1))    # последнему удачному чтению больше 6 часов — расход «не читается», очередь стоит как есть
    c = G.otkryt(str(s.t / 'g.sqlite'))
    assert len(G.sost(c, 'gas_servisy')) == 1 and G.sost(c, 'gas_servisy')[next(iter(G.sost(c, 'gas_servisy')))]['popytok'] == 1


def test_gde_schet_v_funtah_kurs_zapasnoj_iz_faila_i_1_34_a_ne_molchanie(s):
    """Счёт в фунтах; ЕЦБ в тесте недоступен → запасной курс: свой из файла порогов, а без него 1,34 (директор 25.12, ❓101). Раньше без курса потолки молча не работали."""
    sv_stend(s, 12, ras=51.0)
    s.fa.valyuta = 'GBP'
    p = json.loads(s.porogi.read_text())
    p['kurs_gbp'] = 1.1                                                            # 51 £ × 1,1 = 56,1 долл. < 60: потолок не достигнут
    s.porogi.write_text(json.dumps(p))
    s.tik('boevoj')
    assert s.fa.zapisi() == [] and not any('курса для неё нет' in x for x in s.zhurnal())
    p['kurs_gbp'] = 1.25                                                           # 51 £ × 1,25 = 63,75 долл. ≥ 60
    s.porogi.write_text(json.dumps(p))
    s.tik('boevoj', T0 + timedelta(minutes=31))             # кэш расхода — 30 минут
    assert [m for m, _ in s.fa.zapisi()] == ['POST']
    s.fa.valyuta = 'EUR'
    with pytest.raises(AZ.Oshibka, match='курса'):
        AZ.schet_servisov(AZ.iz_okruzheniya(ENV, 'chitat', s.fa)[0], OBL, T0, 1.25)


def test_gde_schet_v_funtah_bez_kursa_v_faile_beryotsya_1_34(s):
    sv_stend(s, 12, ras=51.0)                                                       # 51 £ × 1,34 = 68,34 долл. ≥ 60
    s.fa.valyuta = 'GBP'
    s.tik('boevoj')
    assert [m for m, _ in s.fa.zapisi()] == ['POST']


def test_kurs_ecb_razbor_i_krug_zapasnyh(tmp_path):
    xml = "<Cube time='2026-12-24'><Cube currency='USD' rate='1.1700'/><Cube currency='GBP' rate='0.8700'/></Cube>"
    assert AZ.kurs_iz_ecb(xml) == (1.3448, '2026-12-24')
    for plohoj in ('', xml.replace('GBP', 'JPY'), xml.replace('0.8700', '0.0100'), xml.replace("time='2026-12-24'", '')):
        with pytest.raises(AZ.Oshibka):
            AZ.kurs_iz_ecb(plohoj)
    f, chisl = str(tmp_path / 'kurs.json'), []

    def horosho(url):
        assert url == AZ.KURS_ECB_URL
        chisl.append(1)
        return xml

    def plohoj_set(url):
        chisl.append(1)
        raise AZ.Oshibka('сеть')
    assert AZ.kurs_gbp_zhivoj(f, T0, None, plohoj_set) == dict(kurs=1.34, istochnik='zapas', data=None)       # ничего нет → 1,34
    assert AZ.kurs_gbp_zhivoj(f, T0 + timedelta(minutes=30), 1.2, plohoj_set)['kurs'] == 1.2 and len(chisl) == 1     # сбой: не чаще раза в час; свой курс — запасной
    assert AZ.kurs_gbp_zhivoj(f, T0 + timedelta(minutes=61), 9.0, plohoj_set)['kurs'] == 1.34 and len(chisl) == 2   # негодный свой курс (вне 0,5–3) не берём
    assert AZ.kurs_gbp_zhivoj(f, T0 + timedelta(hours=3), None, horosho) == dict(kurs=1.3448, istochnik='ecb', data='2026-12-24')
    n = len(chisl)
    assert AZ.kurs_gbp_zhivoj(f, T0 + timedelta(hours=22), None, plohoj_set)['istochnik'] == 'ecb' and len(chisl) == n    # свежий кэш — в сеть не ходим
    r = AZ.kurs_gbp_zhivoj(f, T0 + timedelta(days=2), 1.2, plohoj_set)                                           # сутки прошли, ЕЦБ молчит → прошлый курс
    assert r == dict(kurs=1.3448, istochnik='kesh', data='2026-12-24')
    r = AZ.kurs_gbp_zhivoj(f, T0 + timedelta(days=9), 1.2, plohoj_set)                                           # старше 7 суток → последний известный +5 %, «оценка» (Z113 2.3)
    assert r == dict(kurs=round(1.3448 * 1.05, 4), istochnik='ocenka', data='2026-12-24')
    assert AZ.kurs_gbp_zhivoj(f, T0 + timedelta(days=9, hours=2), 1.2, plohoj_set)['kurs'] == r['kurs']          # наценка от последнего ЕЦБ, а не от оценки: не растёт на каждом шаге
    assert AZ.kurs_gbp_zhivoj(None, T0, 1.25)['kurs'] == 1.25 and AZ.kurs_gbp_zhivoj(None, T0)['kurs'] == 1.34   # без файла кэша — без сети


def test_kurs_ocenka_ne_vyshe_koridora_i_zapas_tolko_kogda_kursa_ne_bylo(tmp_path):
    f = str(tmp_path / 'kurs.json')
    _plohoj = lambda url: (_ for _ in ()).throw(AZ.Oshibka('сеть'))              # noqa: E731
    AZ._kurs_zapisat(f, dict(ts=T0.isoformat(), kurs=2.9, data='2026-12-01'))
    r = AZ.kurs_gbp_zhivoj(f, T0 + timedelta(days=30), 1.2, _plohoj)
    assert r['istochnik'] == 'ocenka' and r['kurs'] == AZ.KURS_MAX                  # 2,9 × 1,05 = 3,045 — выше коридора, обрезано
    assert AZ.kurs_gbp_zhivoj(str(tmp_path / 'novyj.json'), T0, 1.2, _plohoj) == dict(kurs=1.2, istochnik='zapas', data=None)   # курса не было — только тогда запасной


def test_tik_beryot_zhivoj_kurs_ecb_pered_zapasnym(s):
    sv_stend(s, 12, ras=51.0)
    s.fa.valyuta = 'GBP'
    p = json.loads(s.porogi.read_text())
    p['kurs_gbp'] = 1.1                                                            # свой курс дал бы 56,1 < 60, а ЕЦБ — 1,3448 → 68,6 ≥ 60
    s.porogi.write_text(json.dumps(p))
    xml = "<Cube time='2026-12-23'><Cube currency='USD' rate='1.1700'/><Cube currency='GBP' rate='0.8700'/></Cube>"
    argv = ['--baza', str(s.t / 'g.sqlite'), '--porogi', str(s.porogi), '--puls', str(s.puls), '--zhurnal', str(s.zh), '--sejchas', T0.isoformat(),
            'tik', '--ceny', str(s.ceny), '--azure', '--rezhim-fajl', str(s.rez), '--kontroller-fajl', str(s.kont), '--outbox', str(s.out)]
    s.rez.write_text('boevoj')
    assert G.main(argv, http=s.fa, kurs_fetch=lambda url: xml) == 0
    assert [m for m, _ in s.fa.zapisi()] == ['POST']
    assert json.load(open(s.t / 'kurs-ecb.json'))['kurs'] == 1.3448


def test_nepolnyj_otvet_rashodov_eto_oshibka_a_ne_summa(s):
    az, _ = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    s.fa.koshty = [(1.0, 'Service Bus', 'x')]
    s.fa.koshty_stranitsa = True
    with pytest.raises(AZ.Oshibka, match='не помещается'):
        AZ.schet_servisov(az, OBL, T0)


def test_raskhod_proshlogo_mesyaca_ne_schitaetsya(s):
    sv_stend(s, 12)
    s.fa.koshty = [(99.0, 'Service Bus', 'Standard Base Unit', 20261130), (3.0, 'Service Bus', 'Standard Base Unit', 20261203)]
    s.tik('boevoj')
    assert s.fa.zapisi() == []                                                     # в декабре только 3 долл. из 20
    az, _ = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    assert AZ.schet_servisov(az, OBL, T0)['mesyac'] == {8: 3.0}


def test_raskhod_chitaetsya_ne_chashche_raza_v_30_minut(s):
    sv_stend(s, 12, ras=1.0)
    n = lambda: len([1 for m, u in s.fa.vyzovy if m == 'POST' and 'CostManagement/query' in u])        # noqa: E731
    s.tik('chitat')
    s.tik('chitat', T0 + timedelta(minutes=10))
    s.tik('chitat', T0 + timedelta(minutes=16))
    s.tik('chitat', T0 + timedelta(minutes=29))
    assert n() == 1
    s.tik('chitat', T0 + timedelta(minutes=31))
    assert n() == 2


def test_gpt_i_prochee_bez_tegov_servisov_ne_zovut_raskhod_po_servisam(s):
    s.fa.vm('vm1')
    s.tik('chitat')
    assert not [1 for m, u in s.fa.vyzovy if 'CostManagement' in u]


def test_dejstvie_servisa_tolko_po_nomeru_i_tipu_svoej_gruppy(s):
    isp = AZ.Ispolnitel(AZ.iz_okruzheniya(ENV, 'boevoj', s.fa)[0], SUB, 'RemLab', KTL)
    i = f'{OBL}/providers/Microsoft.DBforPostgreSQL/flexibleServers/remlab-pg-uk'
    assert isp.dejstvie_servisa(dict(id=i, tip='postgres', nomer=12))[1] == 'POST'
    assert isp.dejstvie_servisa(dict(id=i, tip='blob', nomer=12)) is None          # тип не сходится с номером
    assert isp.dejstvie_servisa(dict(id=i, tip='postgres', nomer=5)) is None
    assert isp.dejstvie_servisa(dict(id=i, tip='postgres', nomer=None)) is None
    assert isp.dejstvie_servisa(dict(id=i.replace('RemLab', 'Drugaya'), tip='postgres', nomer=12)) is None   # чужая группа
    assert isp.dejstvie_servisa(dict(id=f'{OBL}/providers/Microsoft.Web/sites/remlab-func', tip='funkcii', nomer=11))[1:3] == ('POST', f'{OBL}/providers/Microsoft.Web/sites/remlab-func/stop?api-version=2022-09-01')
    assert isp.dejstvie_servisa(dict(id=f'{OBL}/providers/Microsoft.Web/serverfarms/remlab-plan', tip='funkcii_plan', nomer=11)) is None      # план остановить нельзя
    for tip_, nomer_ in (('acr', 7), ('servicebus', 8), ('docint', 4), ('law', 9)):                           # реестр образов и очередь — только тревога (владелец 26.12, TG 5924, 402)
        assert isp.dejstvie_servisa(dict(id=f'{OBL}/providers/' + ('Microsoft.ContainerRegistry/registries/remlabacr' if nomer_ == 7 else 'Microsoft.ServiceBus/namespaces/remlab-sb-uk'), tip=tip_, nomer=nomer_)) is None
    assert isp.dejstvie_servisa(dict(id=f'{OBL}/providers/Microsoft.KeyVault/vaults/kv', tip='keyvault', nomer=10)) is None   # сейф — никогда
    assert isp.dejstvie_servisa(dict(id=f'{OBL}/providers/Microsoft.Storage/storageAccounts/remlabblobhot', tip='blob', nomer=5))[1] == 'PATCH'


def test_azure_patch_tolko_hranilische_i_tolko_v_boyu_a_post_raskhodov_tolko_cost_management(s):
    az_b, _ = AZ.iz_okruzheniya(ENV, 'boevoj', s.fa)
    az_c, _ = AZ.iz_okruzheniya(ENV, 'chitat', s.fa)
    hr = f'{OBL}/providers/Microsoft.Storage/storageAccounts/remlabblobhot?api-version=2023-05-01'
    with pytest.raises(AZ.Oshibka):
        az_c.zapis('PATCH', hr, b'{}')                                              # в чтении — отказ до сети
    assert not [1 for m, _ in s.fa.vyzovy if m == 'PATCH']
    for chuzhoe in (f'{OBL}/providers/Microsoft.KeyVault/vaults/kv?api-version=2023-07-01', f'{OBL}/providers/Microsoft.Storage/storageAccounts/a/blobServices?api-version=2023-05-01',
                    f'{OBL}/providers/Microsoft.Compute/virtualMachines/vm?api-version=2024-03-01', f'{OBL}/providers/Microsoft.Storage/storageAccounts/remlabblobhot?x=1'):
        with pytest.raises(AZ.Oshibka):
            az_b.zapis('PATCH', chuzhoe, b'{}')
    az_b.zapis('PATCH', hr, b'{"properties":{}}')
    assert [m for m, _ in s.fa.vyzovy if m == 'PATCH'] == ['PATCH']
    posty = len([1 for m, _ in s.fa.vyzovy if m == 'POST'])
    for ne_raskhody in (f'{OBL}/providers/Microsoft.Compute/virtualMachines/vm/start?api-version=2024-03-01',
                        f'{DRUGAYA}/providers/Microsoft.CostManagement/query?api-version=2023-03-01x',
                        f'/subscriptions/{SUB}/providers/Microsoft.CostManagement/query?api-version=2023-03-01'):
        with pytest.raises(AZ.Oshibka):
            az_c.zapros_chtenie(ne_raskhody, {})                                    # не расходы своей группы — отказ ДО сети
    with pytest.raises(AZ.Oshibka):
        az_c.zapros_chtenie(f'{OBL}/providers/Microsoft.CostManagement/query?api-version=2023-03-01', 'не словарь')
    assert len([1 for m, _ in s.fa.vyzovy if m == 'POST']) == posty                 # ни один из чужих путей до сети не дошёл


def test_prava_roli_dlya_servisov_dannye_i_sekrety_ne_stirayutsya():
    rol = set(G.ROL_DEJSTVIYA)
    for p in ('Microsoft.Storage/storageAccounts/read', 'Microsoft.KeyVault/vaults/read', 'Microsoft.ServiceBus/namespaces/read', 'Microsoft.ContainerRegistry/registries/read',
              'Microsoft.OperationalInsights/workspaces/read', 'Microsoft.DBforPostgreSQL/flexibleServers/read', 'Microsoft.Web/sites/read', 'Microsoft.Web/serverfarms/read',
              'Microsoft.Storage/storageAccounts/write', 'Microsoft.DBforPostgreSQL/flexibleServers/stop/action', 'Microsoft.Web/sites/stop/action'):
        assert p in rol, p
    for p in ('Microsoft.ContainerRegistry/registries/delete', 'Microsoft.ServiceBus/namespaces/delete',                       # сторож ничего не удаляет (26.12, TG 5924, 402)
              'Microsoft.OperationalInsights/workspaces/delete', 'Microsoft.Web/sites/delete', 'Microsoft.Web/serverfarms/delete', 'Microsoft.CognitiveServices/accounts/delete',
              'Microsoft.Storage/storageAccounts/delete', 'Microsoft.KeyVault/vaults/delete', 'Microsoft.KeyVault/vaults/write', 'Microsoft.DBforPostgreSQL/flexibleServers/delete',
              'Microsoft.DBforPostgreSQL/flexibleServers/write', 'Microsoft.Storage/storageAccounts/listKeys/action', 'Microsoft.KeyVault/vaults/secrets/read'):
        assert p not in rol, p                                                      # хранилище, сейф и база стираться не могут — прав нет вовсе
    assert not [a for a in rol if '*' in a or a.lower().startswith('microsoft.keyvault/') and not a.endswith('/read')]
    assert {a for a in rol if a.endswith('/write')} == {'Microsoft.Storage/storageAccounts/write'}                # единственная запись — закрыть доступ хранилища
    assert [a for a in rol if a.lower().endswith('/delete') and 'storage' in a.lower()] == []
    assert [a for a in rol if a.lower().endswith('/delete') and not a.startswith(('Microsoft.Authorization/roleAssignments', 'Microsoft.CognitiveServices/accounts/deployments'))] == []      # кроме снятия роли контроллера и развёртываний GPT (их «снимают», данных там нет) — прав удаления нет


def test_servisy_storozha_sovpadayut_s_ispolnitelem_potolkami_i_botom():
    assert {n: sp['tipy'] for n, sp in G.SERVISY_STOROZHA.items()} == AZ.TIPY_NOMERA
    assert {n: sp['glagol'] for n, sp in G.SERVISY_STOROZHA.items()} == AZ.DEJSTVIE_NOMERA
    assert G.TIPY_SERVISOV == AZ.TIPY_SERVISOV
    for n, sp in G.SERVISY_STOROZHA.items():
        assert sp['potolok'] in P.PO_UMOLCHANIYU['potolki'], n                    # потолок сервиса есть в файле порогов
        assert CZ.PO_NOMERU[n][4] == sp['potolok'], n                             # и тот же ключ, что в «Сервисах» бота
        assert sp['tipy'] <= G.IZVESTNYE, n                                       # известный тип: без тревоги «неизвестный ресурс»
    assert {n for n, d in AZ.DEJSTVIE_NOMERA.items() if d == 'не трогать, ❗'} == {4, 7, 8, 9, 10} and {n for n, d in AZ.DEJSTVIE_NOMERA.items() if d == 'остановить приложение'} == {11}
    assert 'удалить' not in AZ.DEJSTVIE_NOMERA.values() and not hasattr(AZ, 'API_UDALENIYA')                          # удаление сервисов у сторожа убрано совсем
    assert {n for n, d in AZ.DEJSTVIE_NOMERA.items() if d == 'закрыть доступ'} == {5, 6} and AZ.DEJSTVIE_NOMERA[12] == 'выключить'


@pytest.mark.parametrize('sluzhba, schetchik', [
    ('Virtual Machines', 'NC24ads A100 v4 Spot'), ('Virtual Machines', 'D8as v5'), ('Virtual Machines', 'B2s'), ('Azure OpenAI', 'gpt'), ('Cognitive Services', 'openai tokens'),
    ('Cognitive Services', 'S0 Read Pages Document'), ('Form Recognizer', 'x'), ('Storage', 'Hot LRS Data Stored'), ('Storage', 'Cool LRS Data Stored'),
    ('Storage', 'P10 Disks'), ('Storage', 'Archive LRS'), ('Container Registry', 'Standard'), ('Service Bus', 'Base'), ('Key Vault', 'Operations'),
    ('Azure Database for PostgreSQL', 'B2s'), ('Container Apps', 'vCPU'), ('Azure Monitor', 'x'), ('Log Analytics', 'Ingestion'), ('Application Insights', 'x'),
    ('Functions', 'Exec'), ('Bandwidth', 'x'), (None, None), ('', '')])
def test_nomer_servisa_storozha_tot_zhe_chto_u_bota(sluzhba, schetchik):
    assert AZ.nomer_servisa(sluzhba, schetchik) == CZ.nomer_servisa(sluzhba, schetchik)


def test_vernut_servisy_pechataet_chto_snyato_i_obnulyaet_spisok(s, capsys):
    sv_stend(s, 12)
    s.tik('boevoj')
    argv = ['--baza', str(s.t / 'g.sqlite'), '--porogi', str(s.porogi), '--puls', str(s.puls), '--zhurnal', str(s.zh), 'vernut-servisy']
    capsys.readouterr()
    assert G.main(argv) == 0
    d = json.loads(capsys.readouterr().out)
    assert d['snyato'][0]['chto'] == 'выключаю' and d['snyato'][0]['info']['imya'] == 'remlab-pg-uk' and 'потолок' in d['kak_vernut']
    assert G.main(argv) == 0 and json.loads(capsys.readouterr().out)['snyato'] == []


def test_ochistit_ochered_sbrasyvaet_gas_ostavshijsya_ot_proby_i_ne_trogaet_ostalnoe(s, capsys):
    """Живое состояние 25.12 (лист storozh-1225): после ночной пробы боевого режима в `gas` остался ключ учётки GPT; сброс счётчика его не трогал."""
    s.tik('chitat')
    baza = str(s.t / 'g.sqlite')
    c = G.otkryt(baza)
    G.sost_zapisat(c, 'gas', {'/subscriptions/x/providers/Microsoft.CognitiveServices/accounts/remlab-openai-sc': dict(popytok=1, ts=None, trevoga=False, udalit=False)})
    G.sost_zapisat(c, 'gas_servisy', {'/subscriptions/x/providers/Microsoft.ContainerRegistry/registries/remlabacr': dict(popytok=1, ts=None, trevoga=False)})
    G.sost_zapisat(c, 'schetchik_sbros', 'sohranit')
    c.commit()
    c.close()
    capsys.readouterr()
    argv = ['--baza', baza, '--porogi', str(s.porogi), '--puls', str(s.puls), '--zhurnal', str(s.zh), 'ochistit-ochered']
    assert G.main(argv) == 0
    assert json.loads(capsys.readouterr().out)['bylo'] == ['/subscriptions/x/providers/Microsoft.CognitiveServices/accounts/remlab-openai-sc',
                                                           '/subscriptions/x/providers/Microsoft.ContainerRegistry/registries/remlabacr']
    c = G.otkryt(baza)
    assert G.sost(c, 'gas', None) == {} and G.sost(c, 'gas_servisy', None) == {} and G.sost(c, 'schetchik_sbros') == 'sohranit'
    c.close()
    assert G.main(argv) == 0 and json.loads(capsys.readouterr().out)['bylo'] == []


def test_snimok_document_intelligence_eto_ne_openai_i_razvertyvanij_u_nego_ne_chitaem(s):
    i = s.fa.servis('Microsoft.CognitiveServices/accounts', 'remlab-docint-uk', 4, kind='FormRecognizer')
    s.tik('chitat')
    assert not [1 for _, u in s.fa.vyzovy if 'remlab-docint-uk/deployments' in u]
    sn, _ = AZ.snimok(AZ.iz_okruzheniya(ENV, 'chitat', s.fa)[0], SUB, 'RemLab', T0, {})
    r = next(x for x in sn['resursy'] if x['id'] == i)
    assert r['tip'] == 'docint' and r['nomer'] == 4 and r['info']['kind'] == 'FormRecognizer'


def test_rasshirenie_i_runcommand_mashiny_ne_neizvestnyj_resurs(s):
    """Живой журнал сторожа 25.12 03:09: `virtualMachines/runCommands/proba` (проба CPU VM) считался «неизвестным ресурсом» (+1 к трём срабатываниям → снять
    роль контроллера). Дочерние ресурсы самой VM — не отдельный ресурс: ни тревоги, ни счёта."""
    s.fa.vm('vm-cpu', tag='z113-1')
    for tip, n in (('Microsoft.Compute/virtualMachines/runCommands', 'remlab-vm-cpu/proba'), ('Microsoft.Compute/virtualMachines/extensions', 'remlab-vm-cpu/cse')):
        s.fa.servis(tip, n, 2, tegi={})
    assert AZ._tip('Microsoft.Compute/virtualMachines/runCommands') == 'vm_dochernij' and AZ._tip('Microsoft.Compute/virtualMachines') == 'vm'
    assert 'vm_dochernij' in G.IZVESTNYE and 'vm_dochernij' not in G.VYCHISLITELNYE
    s.tik('chitat')
    assert 'неизвестный ресурс' not in s.vse_teksty()


def test_novye_tipy_ne_dayut_trevogu_neizvestnyj_resurs(s):
    for tip, n, nm in (('Microsoft.DBforPostgreSQL/flexibleServers', 'pg', 12), ('Microsoft.Web/sites', 'f', 11), ('Microsoft.Web/serverfarms', 'pl', 11),
                       ('Microsoft.OperationalInsights/workspaces', 'law', 9), ('Microsoft.CognitiveServices/accounts', 'di', 4)):
        s.fa.servis(tip, n, nm, kind='FormRecognizer' if nm == 4 else None, props={'state': 'Stopped'})
    s.tik('chitat')
    assert 'неизвестный ресурс' not in s.vse_teksty()


def test_ni_odnoj_stroki_bez_metki_i_neudacha_ne_pishetsya_kak_vykluchil(s, monkeypatch):
    """Шаг 2 совета: каждая строка, дошедшая до фильтра чата, — `Stroka` (метка К1…К4 или явное «только в Историю»). Хотел, но не смог (К4) — в чат одна строка «не удалось», без «выключил»."""
    videl = []
    nastoyashchaya = G.dlya_chata

    def zapomnit(stroki, *a, **kw):
        videl.extend(stroki)
        return nastoyashchaya(stroki, *a, **kw)
    monkeypatch.setattr(G, "dlya_chata", zapomnit)
    sv_stend(s, 12)
    s.fa.kod['remlab-pg-uk/stop'] = 500                                   # остановка не проходит
    s.tik('boevoj')
    s.fa.koshty_kod = 429
    for k in range(1, 5):
        s.tik('boevoj', T0 + timedelta(minutes=10 * k))
    assert videl and all(isinstance(x, G.Stroka) for x in videl), [x for x in videl if not isinstance(x, G.Stroka)]
    teksty = s.outbox()
    assert any('не удалось' in t for t in teksty) and not any(t.startswith(('удалить:', 'выключить:', 'освободить', 'остановить')) for t in teksty), teksty


# ── переключатели сервисов (совет 25.12, шаг 5) ───────────────────────────────────────────────────────────────────────────────────────────
def vyklyuchit(s, **servisy):
    p = json.loads(s.porogi.read_text())
    p["servisy_vkl"] = servisy
    s.porogi.write_text(json.dumps(p))


def test_servis_vyklyuchen_vladeltsem_sluzhba_ostanavlivaet_bez_chteniya_scheta_i_k1_idet_v_chat(s):
    sv_stend(s, 12, ras=1.0)                                                           # PostgreSQL, расход далеко ниже потолка
    s.fa.koshty_kod = 429                                                             # и счёт вообще не читается: переключателю он не нужен
    s.tik("boevoj")
    assert s.fa.zapisi() == []                                                        # включён — ничего
    vyklyuchit(s, postgres=False)
    s.tik("boevoj", T0 + timedelta(minutes=1))
    assert [m for m, _ in s.fa.zapisi()] == ["POST"]
    assert s.outbox() == []                                                           # К1 — после подтверждения чтением Azure, не вместе с командой
    s.tik("boevoj", T0 + timedelta(minutes=2))
    t = " ".join(s.outbox())
    assert "выключен владельцем" in t and "remlab-pg-uk" in t, t


def test_servis_vyklyuchen_v_chtenii_nichego_ne_delaet_i_v_chat_ne_pishet(s):
    sv_stend(s, 12, ras=1.0)
    vyklyuchit(s, postgres=False)
    s.tik("chitat")
    assert s.fa.zapisi() == [] and s.outbox() == [] and any("выключен владельцем" in x for x in s.zhurnal())


def test_sejf_vyklyuchen_vladeltsem_tolko_trevoga_ne_udalyaetsya(s):
    i = s.fa.servis('Microsoft.KeyVault/vaults', 'remlab-kv-uk', 10)
    vyklyuchit(s, sejf=False)
    s.tik("boevoj")
    assert s.fa.zapisi() == [] and i in s.fa.sv and any("выключен владельцем" in x for x in s.zhurnal())


def test_vyklyuchen_drugoj_servis_postgres_ne_trogaem(s):
    sv_stend(s, 12, ras=1.0)
    vyklyuchit(s, blob=False)                                                         # выключен другой сервис — базу не трогаем
    s.tik("boevoj")
    assert s.fa.zapisi() == []


def test_servis_vklyuchen_storozha_i_kontrollera_soglasny(tmp_path):
    """Сторож в /opt не импортирует пакет контроллера и держит свою копию проверки — на любом входе они обязаны давать одно и то же."""
    for p in (None, {}, {"servisy_vkl": {}}, {"servisy_vkl": {"acr": False}}, {"servisy_vkl": {"acr": True}}, {"servisy_vkl": "x"}, {"servisy_vkl": {"acr": 0}}, {"servisy_vkl": {"gpt": False}}):
        for imya in ("acr", "gpt", "blob", "net"):
            assert G.servis_vklyuchen(p, imya) == P.servis_vklyuchen(p, imya), (p, imya)


def test_gpt_vyklyuchen_vladeltsem_razvertyvaniya_snimayutsya(s):
    gpt_stend(s, {ASTRA: (1, 0)})                                                     # расход пустячный, потолок далеко
    s.tik("boevoj")
    assert s.fa.zapisi() == [] and s.fa.oai[GPT_ID] == [ASTRA]
    vyklyuchit(s, gpt=False)
    s.tik("boevoj", T0 + timedelta(minutes=1))
    assert s.fa.oai[GPT_ID] == [] and any("сервис «GPT» выключен владельцем" in x for x in s.zhurnal())


def test_pauza_posle_429_v_storozhe_s_razbrosom_shum_podklyuchen(s):
    """Z113 2.3: сторож зовёт лесенку пауз с источником разброса (G.SHUM): пауза после первого 429 — 5 мин × (1 + 0,2 × G.SHUM(now, 1)), а не ровно 5 минут."""
    sv_stend(s, 12)
    s.fa.koshty_kod = 429
    s.tik("boevoj")
    k = G.sost(G.otkryt(str(s.t / "g.sqlite")), "servisy_schet_kesh")
    pauza = (datetime.fromisoformat(k["sled"]) - datetime.fromisoformat(k["ts"])).total_seconds()
    assert pauza == pytest.approx(300 * (1 + 0.2 * G.SHUM(datetime.fromisoformat(k["ts"]), 1)), abs=1e-3) and 300 < pauza <= 360


def _ogranichen(s):
    return json.loads(s.puls.read_text())["ogranichen"]


def test_ogranichennyj_kontrol_v_puls_servisy_ne_chitayutsya_30_min_gpu_cpu_ci_a_gpt_net(s):
    """Z113 2.3 (P0-2): счёт сервисов не читается 30+ минут → в пульсе «ограничен» gpu/cpu/ci с причиной (контроллер на этом отказывает новым дорогим операциям); GPT и до 30 минут — нет."""
    sv_stend(s, 12)
    s.fa.koshty_kod = 429
    s.tik("boevoj")
    s.tik("boevoj", T0 + timedelta(minutes=20))
    assert _ogranichen(s) == {}                                                                  # меньше 30 минут — контроль полный
    s.tik("boevoj", T0 + timedelta(minutes=31))
    o = _ogranichen(s)
    assert sorted(o) == ["ci", "cpu", "gpu"] and all("потолки сервисов по счёту Azure не работают уже 31 мин" in v for v in o.values()), o
    s.fa.koshty_kod = None
    s.tik("boevoj", T0 + timedelta(minutes=70))
    assert _ogranichen(s) == {}                                                                  # снова читается — ограничение снято
