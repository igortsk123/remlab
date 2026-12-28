"""Кнопка «Что запущено» (Z113, владелец TG 4643/4646–4648): поддельные Resource Graph и Cost Management, без живых вызовов."""
import json
import os
import sys
from datetime import datetime, timezone

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'bot'))
import chto_zapushcheno as CZ  # noqa: E402
import klyuch_bot as B  # noqa: E402

T0 = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
SUB = '33333333-3333-3333-3333-333333333333'
RG = f'/subscriptions/{SUB}/resourceGroups/RemLab/providers'


def res(tip, name, **kw):
    return dict(id=f"{RG}/{tip}/{name}", name=name, type=tip.lower(), resourceGroup='RemLab', location='uksouth', **kw)


VM_GPU = res('Microsoft.Compute/virtualMachines', 'gpu-1', razmer='Standard_NC24ads_A100_v4', sost='powerstate/running')
VM_CPU = res('Microsoft.Compute/virtualMachines', 'cpu-1', razmer='Standard_D8as_v5', sost='powerstate/running', start='2026-12-23T09:00:00Z')
VM_SPIT = res('Microsoft.Compute/virtualMachines', 'old-1', razmer='Standard_NC24ads_A100_v4', sost='powerstate/deallocated')
VM_STOP_PLATIM = res('Microsoft.Compute/virtualMachines', 'stop-1', razmer='Standard_D2s_v5', sost='powerstate/stopped')
DISK_BEZ = res('Microsoft.Compute/disks', 'disk-1', sost='unattached', gb=128)
STOR = res('Microsoft.Storage/storageAccounts', 'remlabblob')
NIC = res('Microsoft.Network/networkInterfaces', 'nic-1')
AKS = res('Microsoft.ContainerService/managedClusters', 'aks-1', sost='running', kolvo=3)
CA_NUL = res('Microsoft.App/containerApps', 'ca-0', sost='running', min_repl=0)
VMSS = res('Microsoft.Compute/virtualMachineScaleSets', 'ss-1', razmer='Standard_NV36ads_A10_v5', kolvo=2)
JOB = res('Microsoft.App/jobs', 'job-1')
OAI = res('Microsoft.CognitiveServices/accounts', 'oai-1')
BATCH = res('Microsoft.Batch/batchAccounts', 'batch-1')
NEZNAK = res('Microsoft.Foo/bars', 'strannoe')
PG = res('Microsoft.DBforPostgreSQL/flexibleServers', 'pg-1', sost='ready')


class Azure:
    """Подмена Azure-клиента бота: отвечает по пути, пишет каждый вызов."""

    def __init__(self, rs, stranicy=1, rashody_ok=True, job_idet=False, ptu=False, batch_uzly=0, activity=None):
        self.rs, self.stranicy, self.rashody_ok = rs, stranicy, rashody_ok
        self.job_idet, self.ptu, self.batch_uzly, self.activity = job_idet, ptu, batch_uzly, activity or []
        self.vyzovy = []

    def zapros(self, method, base, path, body=None):
        self.vyzovy.append((method, path, body))
        p = path.split('?')[0]
        if p.endswith('/Microsoft.ResourceGraph/resources'):
            assert body['subscriptions'] == [SUB] and 'resources' in body['query']
            n = len([v for v in self.vyzovy if v[1].split('?')[0] == p])
            chast = self.rs[n - 1::self.stranicy]
            d = {'data': chast, 'totalRecords': len(self.rs)}
            if n < self.stranicy:
                d['$skipToken'] = f'tok{n}'
            return 200, d
        if p.endswith('/executions'):
            return 200, {'value': [{'properties': {'status': 'Running' if self.job_idet else 'Succeeded'}}]}
        if p.endswith('/deployments'):
            return 200, {'value': [{'name': 'gpt', 'sku': {'name': 'ProvisionedManaged' if self.ptu else 'GlobalStandard'}}]}
        if p.endswith('/pools'):
            return 200, {'value': [{'name': 'p1', 'properties': {'vmSize': 'standard_nc6', 'currentDedicatedNodes': self.batch_uzly}}]}
        if p.endswith('/eventtypes/management/values'):
            return 200, {'value': self.activity}
        if p.endswith('/Microsoft.CostManagement/query'):
            if not self.rashody_ok:
                return 403, {}
            grupp = body['dataset']['grouping'][0]['name']
            if grupp == 'ServiceName':
                return 200, {'properties': {'columns': [{'name': 'Cost'}, {'name': 'UsageDate'}, {'name': 'ServiceName'}, {'name': 'Currency'}],
                                            'rows': [[4.5, 20261223, 'Virtual Machines', 'USD'], [0.2, 20261223, 'Storage', 'USD'],
                                                     [10.0, 20261222, 'Virtual Machines', 'USD']]}}
            return 200, {'properties': {'columns': [{'name': 'Cost'}, {'name': 'UsageDate'}, {'name': 'ResourceId'}, {'name': 'Currency'}],
                                        'rows': [[0.23, 20261222, DISK_BEZ['id'].lower(), 'USD'], [0.23, 20261223, DISK_BEZ['id'].lower(), 'USD']]}}
        raise AssertionError('неожиданный вызов ' + method + ' ' + path)


def smotret(rs, vidit='подписка', **kw):
    az = Azure(rs, **kw)
    return CZ.chto_zapushcheno(az, SUB, vidit, f'/subscriptions/{SUB}', T0), az


def test_vse_ostanovleno():
    t, az = smotret([VM_SPIT, NIC, CA_NUL, JOB, OAI, BATCH, DISK_BEZ, STOR])
    assert t.startswith('Всё остановлено ✅')
    assert 'Лежит (платим, пока существует):' in t
    assert 'диск без машины 128 ГБ — disk-1, стоит около' in t  # 0.46 за 23 дня → около 0.6 в месяц
    assert 'хранилище — remlabblob, цена не видна' in t
    assert 'Ждут запросов' in t and 'OpenAI по запросам — oai-1/gpt' in t
    assert 'Расход сегодня: 4.7 долл., с начала месяца: 14.7 долл.' in t and '• Virtual Machines: 4.5 долл.' in t
    assert 'nic-1' not in t and 'old-1' not in t


def test_gpu_otdelno_i_chasy():
    act = [{'operationName': {'value': 'Microsoft.Compute/virtualMachines/start/action'}, 'status': {'value': 'Succeeded'},
            'eventTimestamp': '2026-12-23T07:00:00Z'}]
    t, az = smotret([VM_GPU, VM_CPU, AKS, VMSS], activity=act)
    assert t.startswith('Работает: 4, из них GPU: 2')
    gpu_blok = t.split('🔥 GPU:')[1].split('Считают по часам:')[0]
    assert 'gpu-1' in gpu_blok and 'ss-1' in gpu_blok and 'cpu-1' not in gpu_blok
    assert 'VM Standard_NC24ads_A100_v4 — gpu-1, группа RemLab, uksouth, 5 ч' in t  # Activity Log: старт 07:00
    assert 'cpu-1, группа RemLab, uksouth, 3 ч' in t  # метка remlab-start важнее журнала
    assert 'AKS' in t and '×3' in t and 'набор VM Standard_NV36ads_A10_v5 ×2' in t


@pytest.mark.parametrize('r,kw,slovo', [
    (VM_STOP_PLATIM, {}, 'stop-1'),  # «остановлена», но не освобождена — платим
    (PG, {}, 'база Postgres'),
    (JOB, dict(job_idet=True), 'запуск Container Apps Job'),
    (OAI, dict(ptu=True), 'OpenAI PTU, по часам'),
    (BATCH, dict(batch_uzly=4), 'пул Batch standard_nc6 ×4'),
    (res('Microsoft.ContainerInstance/containerGroups', 'aci-1'), {}, 'состояние не читается'),  # нет состояния → работает
])
def test_lyuboj_vychislitelnyj_ne_vse_ostanovleno(r, kw, slovo):
    t, _ = smotret([r], **kw)
    assert not t.startswith('Всё остановлено') and slovo in t


def test_batch_gpu_v_gpu():
    t, _ = smotret([BATCH], batch_uzly=2)
    assert 'из них GPU: 1' in t


def test_neznakomyj_tip_ogovorka():
    t, _ = smotret([NEZNAK, VM_SPIT])
    assert t.startswith('Вычисления остановлены ✅ (незнакомых ресурсов: 1')
    assert 'microsoft.foo/bars — strannoe' in t


def test_stranicy_resource_graph():
    rs = [VM_SPIT, STOR, VM_GPU]
    t, az = smotret(rs, stranicy=3)
    assert len([v for v in az.vyzovy if 'ResourceGraph' in v[1]]) == 3
    assert az.vyzovy[1][2]['options']['$skipToken'] == 'tok1'
    assert 'gpu-1' in t and 'remlabblob' in t


def test_rashody_ne_chitayutsya_i_vidit_gruppu():
    t, _ = smotret([VM_SPIT], vidit='группы RemLab', rashody_ok=False)
    assert 'Расход: расходы не читаются (код 403)' in t
    assert 'видит только группу RemLab' in t


def test_tolko_chtenie():
    _, az = smotret([VM_GPU, VM_CPU, JOB, OAI, BATCH, DISK_BEZ, AKS])
    for method, path, _ in az.vyzovy:
        p = path.split('?')[0]
        assert method == 'GET' or p.endswith(('/Microsoft.ResourceGraph/resources', '/Microsoft.CostManagement/query')), path
        assert 'deallocate' not in path and 'delete' not in path.lower()


def test_knopka_v_bote_uzkim_klyuchom(tmp_path):
    """Кнопка бота: ключ — из файла сторожа, ответ без секрета; нет ключа — честно."""
    p = tmp_path / 'g'
    p.mkdir()
    os.chmod(p, 0o700)
    kf = p / 'guard.env'
    sent, logins = [], []

    def net(method, url, headers=None, body=None, timeout=60):
        if 'api.telegram.org' in url:
            sent.append(json.loads(body))
            return 200, {'ok': True}
        if url.startswith(B.LOGIN):
            logins.append(body.decode())
            return 200, {'access_token': 't'}
        az = Azure([VM_GPU, DISK_BEZ])
        return az.zapros(method, B.ARM, url[len(B.ARM):], json.loads(body) if body else None)

    b = B.Bot('1:tok', net=net, spat=lambda s: None, klyuch_file=str(kf), gruppy=['RemLab'], sejchas=lambda: T0)
    b.obrabotat({'update_id': 1, 'message': {'message_id': 1, 'from': {'id': B.VLADELEC}, 'chat': {'id': B.VLADELEC, 'type': 'private'},
                                             'text': B.KNOPKA_ZAPUSHCHENO}})
    assert 'Ключа у сторожа нет' in sent[-1]['text']
    kf.write_text(f'AZURE_TENANT_ID=11111111-1111-1111-1111-111111111111\nAZURE_CLIENT_ID=app-uz\nAZURE_CLIENT_SECRET=uzkijSEKRETnasto123456\n'
                  f'AZURE_SUBSCRIPTION_ID={SUB}\nAZURE_COST_SCOPE=subscription\nAZURE_READ_SCOPE=subscription\n')
    b.obrabotat({'update_id': 2, 'message': {'message_id': 2, 'from': {'id': B.VLADELEC}, 'chat': {'id': B.VLADELEC, 'type': 'private'},
                                             'text': '/zapushcheno'}})
    t = sent[-1]['text']
    assert t.startswith('23.12 — по нашему счёту на 12:00') and 'uzkijSEKRETnasto123456' not in json.dumps(sent)
    assert 'Работает' not in t and 'GPU' not in t   # ресурсы и подробности — за кнопкой «ℹ️ Подробнее» (Z172)
    assert 'client_id=app-uz' in logins[0]  # вход именно узким ключом сторожа
    nadpisi = [k['text'] for ryad in sent[-1]['reply_markup']['inline_keyboard'] for k in ryad]
    assert 'ℹ️ Подробнее' in nadpisi and B.KNOPKA_STUPEN in nadpisi  # под экраном: подробности и ступень Microsoft (прежняя «Статистика», Z182 перенесла её в «Ещё»)
    # «ℹ️ Подробнее» правит то же сообщение и показывает то, что раньше было на экране
    b.obrabotat({'update_id': 3, 'callback_query': {'id': 'c1', 'from': {'id': B.VLADELEC}, 'data': 'zapushcheno_inf',
                                                    'message': {'message_id': 77, 'chat': {'id': B.VLADELEC, 'type': 'private'}}}})
    pr = [x for x in sent if x.get('message_id') == 77 and 'text' in x][-1]['text']
    assert pr.startswith('Работает: 1, из них GPU: 1') and '— Как считали —' in pr and 'uzkijSEKRETnasto123456' not in json.dumps(sent)
