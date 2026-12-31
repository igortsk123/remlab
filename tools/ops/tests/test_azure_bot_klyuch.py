"""Бот ключа Azure (Z113, план azure-bot-klyuch-01): поддельные Telegram и Azure, ни одного живого вызова."""
import base64
import html
import json
import os
import re
import stat
import sys
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone

import pytest

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'bot'))
import klyuch_bot as B  # noqa: E402
import chto_zapushcheno as CZ  # noqa: E402
import remlab_guard as RG  # noqa: E402 — бот кладёт рядом путь к сторожу (tools/azure/storozh)

T0 = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
TEN, CLI, SUB = '11111111-1111-1111-1111-111111111111', '22222222-2222-2222-2222-222222222222', '33333333-3333-3333-3333-333333333333'
SP_ISX = 'aaaaaaaa-0000-4000-8000-00000000000a'   # вход вставленного ключа (в (а) — remlab-guard владельца)
SP_UZ = 'bbbbbbbb-0000-4000-8000-00000000000b'    # вход нового узкого ключа (б)
SP_KTL = 'cccccccc-0000-4000-8000-00000000000c'   # remlab-controller
VLADELEC_OID = 'dddddddd-0000-4000-8000-00000000000d'
OWNER = '8e3af657-a8ff-443c-a75c-2fe8c4bcb635'
G = f'/subscriptions/{SUB}/resourceGroups/RemLab'
S = f'/subscriptions/{SUB}'
SEKRET = 'Abc~DEF.ghi_jkl-MNOpqr123456789XYZ'
NOVYJ = 'uzkij~SEKRET.novyj_1234567890abcdefgh'
TOKEN = '123456:FAKE-bot-token-xxxxxxxxxxxxxxxxxxxxxx'
JSON_KLYUCH = json.dumps({'appId': CLI, 'displayName': 'x', 'password': SEKRET, 'tenant': TEN})
STROKI_KLYUCH = f'AZURE_TENANT_ID={TEN}\nAZURE_CLIENT_ID={CLI}\nAZURE_CLIENT_SECRET={SEKRET}\nexpires=2027-06-30'
ROL_UZ = B.guid_dlya('rol', SUB)
NA_MESTE = [(B.CONTRIBUTOR, G), (B.UAA, G), (B.COST_READER, S)]  # remlab-guard, как его создал владелец (azure-01.md:26)


GRUPPA_OID = 'ffffffff-0000-4000-8000-00000000000f'  # группа Entra, в которой состоит вход ключа (назначение «через группу»)
MG = '/providers/Microsoft.Management/managementGroups/mg-remlab'


def jwt(metka, oid, **eshche):
    return metka + '.' + base64.urlsafe_b64encode(json.dumps({'oid': oid, **eshche}).encode()).decode().rstrip('=') + '.podpis'


def vyshe_ili_tut(scope, oblast):
    scope, oblast = scope.lower(), oblast.lower()  # пути Azure — без учёта регистра
    return oblast == scope or oblast.startswith(scope + '/') or scope.startswith('/providers/microsoft.management/')


class Padenie(BaseException):
    """Обрыв процесса бота (kill -9, питание): не Exception — код бота его не ловит, как не поймал бы и настоящий обрыв."""


def kto(headers):
    a = (headers or {}).get('Authorization', '')
    try:
        c = a.split('.')[1]
        return json.loads(base64.urlsafe_b64decode(c + '=' * (-len(c) % 4)))['oid']
    except (IndexError, ValueError, KeyError):
        return ''


class Mir:
    """Поддельный интернет: Telegram + login + Graph + ARM с хранилищем назначений ролей. Записывает каждый вызов.
    admin=True — вставлен ключ администратора (раздаёт роли где угодно, (б)); admin=False — раздаёт только по своей UAA на группе (а)."""

    def __init__(self, isx=(), **prava):
        self.p = dict(graph=True, arm_roli=True, sub_cost=True, vidit_gruppu=True, delete_ok=True, uzkij_chitaet=True,
                      lishnyaya_rol=False, sekret_ok=True, podpiski=[SUB], app_est=False, app_imya='remlab-guard-auto', admin=True, snyat_uaa=True,
                      bez_usloviya=False, eshche_sp_contributor=False, ktl_contributor=True,
                      graph_roli=[], wids=[], cherez_gruppu=False, uzhe_bez_usloviya=False, konflikt409=False,
                      rol_isporchena=False, rol_zaderzhka=0, kesh_udalennyh=0, uaa_obryv=False, delete_isklyuchenie=False,
                      tg_send_ok=True, tg_pravka_ok=True, tg_send_fail_pref=(), tg_bez_ok=False, delete_otvet=None, arg=[], deistvie_kod=202,
                      # Codex r4: группы подписки, роль через группу Entra на любой области, сбои чтения (401/403/429/5xx)
                      gruppy_podpiski=['RemLab', 'Drugaya'], cherez_gruppu_na=G, cherez_gruppu_rol=B.UAA,
                      sboj_spiska_posle_snyatiya=0, sboj_kod=429, sboj_s='snyatie', sboj_opredeleniya=0, padenie_na=None,
                      resursy=[f'{G}/providers/Microsoft.Compute/virtualMachines/vm0'], cost_otvet=None, uchetki=[],
                      provajdery=None, tokeny_sutki={}, tokeny_chas={}, metriki_kod=None, arg_kod=200, sobytiya=[])
        self.p.update(prava)
        self.vyzovy = []
        self.cost_zaprosy = []   # тела запросов Cost Management (только если задан cost_otvet)
        self.metriki = []        # адреса запросов метрик токенов (Azure Monitor)
        self.statusy = []        # (method, url, код ответа)
        self.kto_vyzov = []      # (method, url, oid токена) — кто звал
        self.tg = []
        self.otozvany = []
        self.deistviya = []      # POST deallocate / stop, прошедшие (2xx)
        self.roli = {}
        self.opredeleniya = {}   # роли (roleDefinitions), как их записали
        self.chteniya_roli = 0
        self.udalennye = {}      # снятые назначения, которые список ещё показывает (кэш Azure): id → сколько раз ещё
        self.vhodov = 0
        self.obnovleniya = []    # что отдаст getUpdates
        n = 0
        for rol, oblast in isx:
            n += 1
            self.dobavit(f'isx-{n}', SP_ISX, rol, oblast)
        if self.p['ktl_contributor']:
            self.dobavit('ktl', SP_KTL, B.CONTRIBUTOR, G)
        self.dobavit('vladelec', VLADELEC_OID, OWNER, S, tip='User')
        if self.p['eshche_sp_contributor']:
            self.dobavit('drugoj', 'eeeeeeee-0000-4000-8000-00000000000e', B.CONTRIBUTOR, G)
        if self.p['lishnyaya_rol']:
            self.dobavit('lishn', SP_UZ, B.CONTRIBUTOR, G)
        if self.p['cherez_gruppu']:
            self.dobavit('grp', GRUPPA_OID, self.p['cherez_gruppu_rol'], self.p['cherez_gruppu_na'], tip='Group')
        self.snyatij = 0
        if self.p['uzhe_bez_usloviya']:  # кто-то раньше дал роль сторожа ключу владельца БЕЗ условия (или с условием на чужой вход)
            chuzhoe = self.p['uzhe_bez_usloviya'] == 'chuzhoe'
            self.dobavit('staroe', SP_ISX, ROL_UZ, G, uslovie=B.uslovie_snyatiya('eeeeeeee-0000-4000-8000-00000000000e') if chuzhoe else None,
                         versiya='2.0' if chuzhoe else None)

    def dobavit(self, nid, principal, rol, oblast, tip='ServicePrincipal', uslovie=None, versiya=None):
        nid = nid if B.GUID.match(nid) else str(uuid.uuid5(uuid.NAMESPACE_DNS, nid))  # настоящий id назначения — GUID (Codex r8 №2.3)
        aid = f'{oblast}/providers/Microsoft.Authorization/roleAssignments/{nid}'
        self.roli[aid] = dict(principal=principal, rol=rol, scope=oblast, tip=tip, uslovie=uslovie, versiya=versiya)

    def vidno(self):
        """Назначения, как их показывает список: настоящие + ещё не забытые кэшем снятые."""
        v = dict(self.roli)
        for k, (r, n) in list(self.udalennye.items()):
            if n > 0:
                v[k] = r
                self.udalennye[k] = (r, n - 1)
        return v

    def chlen(self, kto_, principal):
        return principal == kto_ or (principal == GRUPPA_OID and kto_ == SP_ISX and self.p['cherez_gruppu'])

    def roli_u(self, principal):
        return sorted((r['rol'], r['scope']) for r in self.roli.values() if r['principal'] == principal)

    def mozhet(self, kto_, oblast):
        if not self.p['arm_roli']:
            return False
        if self.p['admin']:
            return oblast != S or self.p['sub_cost']
        return oblast == G and any(r['principal'] == kto_ and r['rol'] == B.UAA and r['scope'] == G for r in self.roli.values())

    # роли со словом «читать» — как в Azure: у Owner, Contributor, UAA, Reader есть `*/read`, у роли сторожа — roleAssignments/read и
    # resourceGroups/read (remlab_guard.PRAVA_CHTENIYA); у Cost Management Reader — resourceGroups/read, но НЕ roleAssignments/read
    CHITAYUT_ROLI = {B.CONTRIBUTOR, B.UAA, OWNER, B.READER, ROL_UZ}
    VIDYAT_GRUPPY = CHITAYUT_ROLI | {B.COST_READER}

    def chitaet(self, kto_, oblast, roli_nabor):
        """Право чтения на области (Codex r4 №1): ключ администратора (б) — везде; остальные — по своим ролям на области и выше."""
        if kto_ == SP_ISX and self.p['admin']:
            return True
        return any(self.chlen(kto_, r['principal']) and r['rol'] in roli_nabor and vyshe_ili_tut(r['scope'], oblast)
                   for r in self.roli.values())

    def __call__(self, method, url, headers=None, body=None, timeout=60):
        if self.p['padenie_na'] and self.p['padenie_na'](method, url):
            raise Padenie()  # процесс бота оборвался посреди шага (kill, питание): ни ответа, ни finally дальше по стеку не важны
        st, d = self._otvet(method, url, headers, body, timeout)
        self.statusy.append((method, url, st))
        return st, d

    def _otvet(self, method, url, headers=None, body=None, timeout=60):
        b = body.decode() if body else ''
        self.vyzovy.append((method, url, b))
        self.kto_vyzov.append((method, url, kto(headers)))
        if url.startswith('https://api.telegram.org/'):
            metod = url.rsplit('/', 1)[1]
            d = json.loads(b) if b else {}
            self.tg.append((metod, d))
            if metod == 'deleteMessage':
                if self.p['delete_isklyuchenie']:
                    raise OSError('сеть оборвалась')
                if self.p['delete_otvet']:
                    return self.p['delete_otvet']
                return 200, {'ok': self.p['delete_ok']}
            if metod == 'editMessageText' and not self.p['tg_pravka_ok']:
                return 400, {'ok': False, 'description': 'Bad Request: message to edit not found'}
            if metod == 'sendMessage':
                if not self.p['tg_send_ok'] or any(d.get('text', '').startswith(p) for p in self.p['tg_send_fail_pref']):
                    return 502, {'ok': False}
                if self.p['tg_bez_ok']:
                    return 200, {}  # HTTP 200 без поля ok — не доставлено (Codex r5 №5)
                self.nomer = getattr(self, 'nomer', 500) + 1
                return 200, {'ok': True, 'result': {'message_id': self.nomer}}   # настоящий Telegram отдаёт номер отправленного сообщения (правка на месте, К3)
            if metod == 'getUpdates':
                r, self.obnovleniya = self.obnovleniya, []
                return 200, {'ok': True, 'result': r}
            return 200, {'ok': True, 'result': []}
        if url.startswith(B.LOGIN):
            f = urllib.parse.parse_qs(b)
            self.vhodov += 1
            graf = 'graph.microsoft.com' in f['scope'][0]
            eshche = dict(roles=self.p['graph_roli'], wids=self.p['wids']) if graf else {}
            if f['client_secret'][0] == SEKRET and self.p['sekret_ok']:
                return 200, {'access_token': jwt('tok-isx', SP_ISX, **eshche)}
            if f['client_secret'][0] == NOVYJ:
                return 200, {'access_token': jwt('tok-uz', SP_UZ)}
            return 401, {'error': 'invalid_client', 'error_codes': [7000215]}
        uzkij = 'tok-uz' in (headers or {}).get('Authorization', '')
        ya = kto(headers)
        put = url.split('?')[0]
        q = urllib.parse.unquote(url.split('?', 1)[1]) if '?' in url else ''
        if url.startswith(B.GRAPH):
            if not self.p['graph']:
                return 403, {'error': {'code': 'Authorization_RequestDenied'}}
            if '/applications?$filter' in url:
                odno = {'id': 'obj-1', 'appId': 'app-uz', 'displayName': self.p['app_imya'], 'passwordCredentials': [{'keyId': 'star-1'}]}
                return 200, {'value': ([odno, dict(odno, id='obj-2')] if self.p['app_est'] == 'dva' else [odno]) if self.p['app_est'] else []}
            if "/applications(appId=" in url:  # прежний ключ сторожа (файл guard.env с app-uz) — своё приложение найдено по ID
                return (200, {'id': 'obj-1', 'appId': 'app-uz', 'displayName': self.p['app_imya'], 'passwordCredentials': [{'keyId': 'star-1'}]}) \
                    if self.p['app_est'] and "appId='app-uz'" in url else (404, {})
            if put.endswith('/applications') and method == 'POST':
                return 201, {'id': 'obj-1', 'appId': 'app-uz', 'passwordCredentials': []}
            if '/servicePrincipals(' in url:
                return 404, {}
            if put.endswith('/servicePrincipals') and method == 'GET':
                return 200, {'value': [{'id': 'eeeeeeee-0000-4000-8000-00000000000e'}]}  # самозванец «remlab-controller»: бот не должен спрашивать
            if put.endswith('/servicePrincipals'):
                return 201, {'id': SP_UZ}
            if put.endswith('/addPassword'):
                return 200, {'keyId': 'nov-1', 'secretText': NOVYJ}
            if put.endswith('/removePassword'):
                self.otozvany.append(json.loads(b)['keyId'])
                return 204, {}
        if url.startswith(B.ARM):
            mesto = put[len(B.ARM):]
            oblast = mesto.split('/providers/Microsoft.Authorization')[0]
            if put.endswith('/providers/Microsoft.ResourceGraph/resources') and method == 'POST':
                return self.p['arg_kod'], {'data': self.p['arg']}
            if method == 'GET' and put.endswith(f'/subscriptions/{SUB}/providers') and self.p['provajdery'] is not None:   # включены ли провайдеры в портале
                return 200, {'value': [{'namespace': k, 'registrationState': v} for k, v in self.p['provajdery'].items()]}
            if method == 'GET' and '/providers/microsoft.insights/metrics' in put and '/accounts/' in put:                   # токены GPT по развёртываниям
                self.metriki.append(url)
                if self.p['metriki_kod']:
                    return self.p['metriki_kod'], {'error': {'code': 'AuthorizationFailed'}}
                ist = self.p['tokeny_chas'] if 'interval=PT1M' in url else self.p['tokeny_sutki']
                return 200, {'value': [dict(name=dict(value=nm), timeseries=[
                    dict(metadatavalues=[dict(name=dict(value='modeldeploymentname'), value=imya)], data=[dict(timeStamp='x', total=(v[k] if k < len(v) else 0))])
                    for imya, v in ist.items()]) for k, nm in enumerate(('ProcessedPromptTokens', 'GeneratedTokens', 'AzureOpenAIContextTokensCached', 'AzureOpenAIContextTokensCachedWrite'))]}
            if method == 'GET' and '/providers/Microsoft.CognitiveServices/accounts' in put:   # учётки OpenAI и развёртывания (только чтение)
                uch = self.p['uchetki']
                if isinstance(uch, int):
                    return uch, {'error': {'code': 'AuthorizationFailed'}}
                if put.endswith('/accounts'):
                    return 200, {'value': [dict(id=f'{G}/providers/Microsoft.CognitiveServices/accounts/{a["imya"]}', name=a['imya'], kind=a.get('kind', 'OpenAI'),
                                                location='swedencentral', tags=a.get('tegi', {})) for a in uch]}
                imya = re.search(r'/accounts/([^/]+)/deployments', put).group(1)
                a = next(x for x in uch if x['imya'] == imya)
                if a.get('razv') == 403:
                    return 403, {'error': {'code': 'AuthorizationFailed'}}
                return 200, {'value': [dict(name=n, sku=dict(name=s_, capacity=c), properties=dict(model=dict(name='gpt-6.3-astra' if 'astra' in n else 'gpt-6-luna')))
                                       for n, s_, c in a.get('razv', [])]}
            if method == 'POST' and (put.endswith('/deallocate') or put.endswith('/stop')):
                if self.p['deistvie_kod'] < 300:
                    self.deistviya.append(mesto)
                    return self.p['deistvie_kod'], {}
                return self.p['deistvie_kod'], {'error': {'code': 'AuthorizationFailed'}}
            if put.endswith('/subscriptions'):
                return 200, {'value': [{'subscriptionId': s, 'state': 'Enabled'} for s in self.p['podpiski']]}
            if put.endswith('/resourcegroups') and method == 'GET':  # список групп: только те, что ключ видит (resourceGroups/read)
                return 200, {'value': [{'name': g} for g in self.p['gruppy_podpiski'] if (g != 'RemLab' or self.p['vidit_gruppu'])
                                       and self.chitaet(ya, f'{S}/resourceGroups/{g}', self.VIDYAT_GRUPPY)]}
            if put.endswith('/resources') and method == 'GET' and '/resourceGroups/' in put:  # ресурсы группы (*/read на ней)
                gr = oblast[:-len('/resources')]
                if not self.chitaet(ya, gr, self.CHITAYUT_ROLI):
                    return 403, {'error': {'code': 'AuthorizationFailed'}}
                ids = sorted({x for x in self.p['resursy'] + [r['scope'] for r in self.roli.values()]
                              if x.lower().startswith(gr.lower() + '/providers/') and x[len(gr):].count('/') == 4})  # как Azure: только верхние
                return 200, {'value': [{'id': x} for x in ids]}
            if '/roleDefinitions/' in put and method == 'GET':
                if self.p['sboj_opredeleniya'] > 0:
                    self.p['sboj_opredeleniya'] -= 1
                    return 503, {'error': {'code': 'ServiceUnavailable'}}
                self.chteniya_roli += 1
                rid = put.rsplit('/', 1)[1]
                if rid not in self.opredeleniya or self.chteniya_roli <= self.p['rol_zaderzhka']:
                    return 404, {'error': {'code': 'RoleDefinitionDoesNotExist'}}
                d = json.loads(json.dumps(self.opredeleniya[rid]))
                if self.p['rol_isporchena']:
                    d['properties']['permissions'][0]['actions'].append('Microsoft.Authorization/roleAssignments/write')
                return 200, d
            if '/roleDefinitions/' in put:
                if not self.mozhet(ya, oblast):
                    return 403, {'error': {'code': 'AuthorizationFailed'}}
                self.opredeleniya[put.rsplit('/', 1)[1]] = json.loads(b)
                return 201, {}
            if '/roleAssignments/' in put and method == 'PUT':
                if not self.mozhet(ya, oblast):
                    return 403, {'error': {'code': 'AuthorizationFailed'}}
                if self.p['konflikt409']:
                    return 409, {'error': {'code': 'Conflict'}}
                pr = json.loads(b)['properties']
                nid, rol = put.rsplit('/', 1)[1], pr['roleDefinitionId'].rsplit('/', 1)[1]
                if any(k != mesto and r['principal'] == pr['principalId'] and r['rol'] == rol and r['scope'] == oblast for k, r in self.roli.items()):
                    return 409, {'error': {'code': 'RoleAssignmentExists'}}  # как Azure: та же роль тому же входу на той же области
                usl = None if self.p['bez_usloviya'] else pr.get('condition')
                self.dobavit(nid, pr['principalId'], rol, oblast, uslovie=usl, versiya=pr.get('conditionVersion') if usl else None)
                return 201, {}
            if '/roleAssignments/' in put and method == 'DELETE':
                r = self.roli.get(mesto)
                if r is None:
                    return 404, {}
                if not self.mozhet(ya, G) or (r['rol'] == B.UAA and not self.p['snyat_uaa']):
                    return 403, {'error': {'code': 'AuthorizationFailed'}}
                del self.roli[mesto]
                self.snyatij += 1
                if self.p['kesh_udalennyh']:
                    self.udalennye[mesto] = (r, self.p['kesh_udalennyh'])
                if r['rol'] == B.UAA and self.p['uaa_obryv']:
                    self.p['uaa_obryv'] = False
                    raise TimeoutError('ответ не пришёл')  # Azure снял, ответа нет
                return 200, {}
            if put.endswith('/roleAssignments'):
                # как Azure (Codex r4 №1): список ролей на области — только с правом roleAssignments/read на ней (или выше)
                if not self.chitaet(ya, oblast, self.CHITAYUT_ROLI):
                    return 403, {'error': {'code': 'AuthorizationFailed'}}
                posle = self.chteniya_roli if self.p['sboj_s'] == 'rol' else self.snyatij
                if posle and self.p['sboj_spiska_posle_snyatiya'] > 0:  # после снятия ролей (или перечитки роли) Azure «шатает» чтение
                    self.p['sboj_spiska_posle_snyatiya'] -= 1
                    if self.p['sboj_kod'] == 'obryv':
                        raise TimeoutError('ответ не пришёл')
                    return self.p['sboj_kod'], {'error': {'code': 'Throttled'}}
                vse = self.vidno()
                if 'assignedTo(' in q:
                    p = re.search(r"assignedTo\('([^']+)'\)", q).group(1)
                    vybor = [(k, r) for k, r in vse.items() if self.chlen(p, r['principal']) and vyshe_ili_tut(r['scope'], oblast)]
                elif 'principalId eq' in q:
                    p = re.search(r"principalId eq '([^']+)'", q).group(1)
                    vybor = [(k, r) for k, r in vse.items() if r['principal'] == p  # на, выше и ниже области — не вся подписка
                             and (vyshe_ili_tut(r['scope'], oblast) or vyshe_ili_tut(oblast, r['scope']))]
                else:
                    assert 'atScope()' in q
                    vybor = [(k, r) for k, r in vse.items() if vyshe_ili_tut(r['scope'], oblast)]
                return 200, {'value': [{'id': k, 'properties': {
                    'roleDefinitionId': f'{S}/providers/Microsoft.Authorization/roleDefinitions/{r["rol"]}', 'principalId': r['principal'],
                    'principalType': r['tip'], 'scope': r['scope'], 'condition': r['uslovie'], 'conditionVersion': r['versiya']}}
                    for k, r in vybor]}
            if mesto.count('/') == 4 and '/resourceGroups/' in put:
                if not self.p['vidit_gruppu']:
                    return 404, {}
                if uzkij and not self.p['uzkij_chitaet']:
                    return 403, {'error': {'code': 'AuthorizationFailed'}}
                return 200, {'name': 'RemLab'}
            if put.endswith('/Microsoft.CostManagement/query'):
                if self.p['cost_otvet'] is not None:
                    self.cost_zaprosy.append(json.loads(b) if b else {})
                    return self.p['cost_otvet']
                return 200, {'properties': {'rows': [[0.0, 'USD']]}}
        if 'eventtypes/management/values' in url:                       # журнал событий Azure (когда стартовала машина): только чтение; по умолчанию пусто
            return 200, {'value': list(self.p['sobytiya'])}
        raise AssertionError('неожиданный вызов: ' + method + ' ' + url)


def zapisi(mir):
    """Записывающие вызовы в Azure (ARM) — PUT и DELETE, любые попытки (и отказанные)."""
    return [(m, u) for m, u, _ in mir.vyzovy if u.startswith(B.ARM) and m in ('PUT', 'DELETE')]


def vse_zapisi(mir):
    """Изменения в Azure — прошедшие записи ARM (PUT/DELETE) и Graph (POST/PATCH/DELETE); отказ (4xx) — не изменение."""
    return [(m, u) for m, u, st in mir.statusy if st < 300 and ((u.startswith(B.ARM) and m in ('PUT', 'DELETE'))
                                                               or (u.startswith(B.GRAPH) and m in ('POST', 'PATCH', 'DELETE')))]


def papka(tmp_path):
    p = tmp_path / 'etc-guard'
    p.mkdir()
    os.chmod(p, 0o700)
    return p


def kontroller_fajl(tmp_path, oid=SP_KTL, ten=TEN, rezhim=0o644, klient=CLI):
    d = tmp_path / 'guard-d'
    d.mkdir(exist_ok=True)
    os.chmod(d, 0o755)
    f = d / 'kontroller.conf'
    f.write_text(f'# id входа remlab-controller\nAZURE_TENANT_ID={ten}\nKONTROLLER_OBJECT_ID={oid}\n'
                 + (f'GUARD_CLIENT_ID={klient}\n' if klient else ''))
    os.chmod(f, rezhim)
    return f


@pytest.fixture(autouse=True)
def _bez_nastoyashchih_faylov_storozha(tmp_path, monkeypatch):
    """Бот по умолчанию читает НАСТОЯЩИЕ файлы сторожа (/var/log/remlab-guard/outbox, пульс, журнал тревог): после установки сторожа они есть,
    и тесты, не названные им свои папки, перестают быть герметичными (25.12: 7 падений на чистом HEAD). Пути — в пустое место внутри tmp_path (папки не создаются)."""
    pusto = tmp_path / '_net_storozha'
    monkeypatch.setattr(B, 'OUTBOX', str(pusto / 'outbox'))
    monkeypatch.setattr(B, 'PULS_FILE', str(pusto / 'puls.json'))
    monkeypatch.setattr(B, 'ZHURNAL_TREVOG', [str(pusto / 'alerts.log')])
    monkeypatch.setattr(B.Bot, 'FON', False)          # прежние тесты — читают Azure тут же; фоновый режим проверяют свои тесты (TG 768)


def bot(tmp_path, mir, log=None, kfajl=None, **kw):
    kf = papka(tmp_path) / 'guard.env'
    kt = kfajl or kontroller_fajl(tmp_path)
    return B.Bot(TOKEN, net=mir, spat=lambda s: None, zhurnal=B.Zhurnal(str(log) if log else None), klyuch_file=str(kf),
                 gruppy=['RemLab'], sejchas=lambda: T0, kontroller_file=str(kt), kontroller_uid=os.getuid(), **kw), kf


def upd(text, ot=B.VLADELEC, chat=None, tip='private', mid=7, **kw):
    m = {'message_id': mid, 'from': {'id': ot}, 'chat': {'id': chat or ot, 'type': tip}, 'text': text, **kw}
    return {'update_id': 1, 'message': m}


def otvety(mir):
    return [d.get('text', '') for m, d in mir.tg if m == 'sendMessage']


def vse_baity(mir, tmp_path):
    vse = ' '.join(m + b for m, u, b in mir.vyzovy if 'api.telegram.org' in u)  # токен — в самом адресе Telegram, тела — без него
    for f in sorted(tmp_path.rglob('*')):
        if f.is_file() and f.name != 'guard.env':
            vse += f.read_text()
    return vse


# ── доступ ────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize('u', [upd(JSON_KLYUCH, ot=12345), upd(JSON_KLYUCH, chat=-100500, tip='group'),
                               upd('/start', ot=1)])
def test_chuzhoj_tishina(tmp_path, u):
    mir = Mir()
    log = tmp_path / 'bot.log'
    b, kf = bot(tmp_path, mir, log)
    b.obrabotat(u)
    assert mir.vyzovy == []  # ни ответа, ни удаления, ни Azure
    zap = json.loads(log.read_text().strip())
    assert zap['e'] == 'chuzhoj' and 'text' not in zap and SEKRET not in log.read_text()
    assert not kf.exists()


def cb(data, ot=B.VLADELEC, chat=None, tip='private', n=1):
    """Нажатие inline-кнопки (callback_query)."""
    return {'update_id': n, 'callback_query': {'id': f'cq{n}', 'from': {'id': ot}, 'data': data,
                                                'message': {'message_id': 100, 'chat': {'id': chat or ot, 'type': tip}}}}


GLAVNYE_KNOPKI = ['statistika', 'porogi', 'ostanovit', 'esche']   # главное меню под сообщением (Z182: три кнопки + «Ещё», владелец тема №6 28.12, ❓489–491)
KNOPKI_POROGOV_DANNYE = ['pg:' + k for k in B.KNOPKI_POROGOV] + ['pg_kr', 'pg_ist', 'menu']   # экран порогов: кнопки порогов, «Остаток кредита», «История правок», «Меню»


def vsplyvashka(mir):
    """Текст всплывашки последнего нажатия кнопки (answerCallbackQuery) или ''."""
    for metod, d in reversed(mir.tg):
        if metod == 'answerCallbackQuery':
            return d.get('text', '')
    return ''


def knopki_dannye(mir):
    """callback_data всех кнопок последнего экрана с кнопками (новое сообщение или правка на месте)."""
    for metod, d in reversed(mir.tg):
        if metod in ('sendMessage', 'editMessageText') and 'inline_keyboard' in (d.get('reply_markup') or {}):
            return [k['callback_data'] for ryad in d['reply_markup']['inline_keyboard'] for k in ryad]
    return []


def test_start_pokazyvaet_knopki_i_menyu_komand(tmp_path):
    """Владелец 23.12: «бот пустой, кнопок нет» — /start даёт приветствие и кнопки; меню команд задано."""
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd('/start'))
    assert [m for m, _ in mir.tg][:2] == ['setMyCommands', 'setChatMenuButton']
    cmd = mir.tg[0][1]
    assert cmd['scope'] == {'type': 'chat', 'chat_id': B.VLADELEC}
    assert [c['command'] for c in cmd['commands']] == ['start', 'statistika', 'porogi', 'ostanovit', 'esche', 'help', 'cancel']
    assert knopki_dannye(mir) == GLAVNYE_KNOPKI
    tekst = otvety(mir)[0]
    assert 'Сторож Azure' in tekst and 'удаляю' in tekst
    nadpisi = [k['text'] for ryad in mir.tg[-1][1]['reply_markup']['inline_keyboard'] for k in ryad]
    assert nadpisi == ['📊 Статистика', '💰 Пороги денег', '⛔ Остановить сервис', '⋯ Ещё']   # Z182: ключ, помощь и прочее — внутри «Ещё»


@pytest.mark.parametrize('c', [cb('klyuch', ot=12345), cb('stop_da', chat=-100500, tip='group'), cb('status', ot=1, chat=95903801)])
def test_nazhatie_chuzhogo_tishina(tmp_path, c):
    """Кнопку нажал не владелец (или не в личном чате) — ни ответа, ни answerCallbackQuery, ни Azure."""
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(c)
    assert mir.vyzovy == []


def test_nazhatie_klyuch_nachinaet_master_i_answer(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(cb('klyuch'))
    assert mir.tg[0][0] == 'answerCallbackQuery' and mir.tg[0][1]['callback_query_id'] == 'cq1'
    assert 'Шаг 1 из 3' in otvety(mir)[-1] and 'ID приложения' in otvety(mir)[-1]


def vstavka(mir, *teksty, n0=10):
    """Обновления getUpdates: тексты владельца подряд, у каждого свой message_id."""
    mir.obnovleniya = [t if isinstance(t, dict) else upd(t, mid=n0 + i) | {'update_id': n0 + i} for i, t in enumerate(teksty)]


def test_master_po_shagam_kazhdoe_soobshchenie_udalyaetsya_sekret_ne_vozvrashchaetsya(tmp_path):
    """Мастер: ID приложения → ID каталога → секрет; каждое сообщение удалено сразу, секрет нигде не хранится и не печатается."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    disk = {}
    vstavka(mir, cb('klyuch', n=9), CLI, TEN, SEKRET, n0=9)
    b.opros(disk, sohranit=snimok(disk))
    udaleno =[d['message_id'] for m, d in mir.tg if m == 'deleteMessage']
    assert udaleno == [10, 11, 12]  # каждое — сразу
    o = otvety(mir)
    assert any('Шаг 2 из 3' in x for x in o) and any('Шаг 3 из 3' in x and 'Value' in x for x in o)
    assert o[-1].startswith('✅ Принят, работает')
    assert NOVYJ in kf.read_text() and SEKRET not in kf.read_text()
    assert 'master' not in disk and 'v_rabote' not in disk and 'dolg_udalit' not in disk
    for s in (SEKRET, NOVYJ, TOKEN):
        assert s not in json.dumps(disk) and s not in vse_baity(mir, tmp_path)
    assert SEKRET not in ' '.join(o)


def test_master_neverny_id_prosit_snova(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    disk = {}
    vstavka(mir, cb('klyuch', n=9), 'не id', n0=9)
    b.opros(disk, sohranit=snimok(disk))
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'] == [10]  # удалено всё равно
    assert 'не похоже на ID' in otvety(mir)[-1] and b._master()['shag'] == 'app' and not kf.exists()


def test_master_udalenie_id_ne_vyshlo_dolg_i_shag_dalshe(tmp_path):
    mir = Mir(delete_ok=False)
    b, _ = bot(tmp_path, mir)
    disk = {}
    vstavka(mir, cb('klyuch', n=9), CLI, n0=9)
    b.opros(disk, sohranit=snimok(disk))
    assert disk['dolg_udalit'] == [10] and disk['master']['shag'] == 'tenant' and 'удалите его сами' in otvety(mir)[-1]
    mir.p['delete_ok'] = True
    b.opros(disk, sohranit=snimok(disk))
    assert 'dolg_udalit' not in disk  # следующий опрос удалил


def test_master_sekret_ne_udalilsya_ne_prinyat(tmp_path):
    mir = Mir(delete_ok=False)
    b, kf = bot(tmp_path, mir)
    disk = {}
    vstavka(mir, cb('klyuch', n=9), CLI, TEN, SEKRET, n0=9)
    b.opros(disk, sohranit=snimok(disk))
    assert 'Не смог удалить' in ' '.join(otvety(mir)) and not kf.exists() and vhody(mir) == []
    assert 'master' not in disk and SEKRET not in json.dumps(disk)


def test_master_polnyj_klyuch_na_shage_priema_tozhe_rabotaet(tmp_path):
    """Ключ целиком (JSON) вместо ID на шаге 1 — приём как раньше, мастер сбрасывается."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    b.obrabotat(cb('klyuch'))
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅ Принят') and kf.exists() and b._master() is None


def test_master_cancel_i_ustarevanie(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    b.obrabotat(cb('klyuch'))
    b.obrabotat(upd('/cancel'))
    assert b._master() is None and 'Отменил' in otvety(mir)[-1]
    b.obrabotat(cb('klyuch'))
    b._kv_set('master', {'shag': 'secret', 'app': CLI, 'tenant': TEN, 'ts': T0.timestamp() - B.MASTER_ZHIVET_S - 1})
    assert b._master() is None  # молчали больше 15 минут — начинать заново


def test_golyj_sekret_bez_mastera_udalyaetsya_i_v_azure_ne_idyom(tmp_path):
    """Codex r6 [критично] №1: голый секрет при истёкшем/не начатом мастере и второй секрет подряд — удалены, Azure не трогаем."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    vstavka(mir, SEKRET, SEKRET + 'Z', n0=20)
    b.opros(state, sohranit=snimok(disk))
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'] == [20, 21]
    assert [u for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == [] and not kf.exists()
    assert 'это похоже на секрет без шагов' in otvety(mir)[-1] and SEKRET not in vse_baity(mir, tmp_path)
    assert 'v_rabote' not in state and not state.get('dolg_udalit')


SEKRET20 = 'AbcDefGhij1234567890'  # ровно 20 знаков: нижняя граница SEKRET
GUID_PRIMER = '7f3b2a10-1111-2222-3333-444455556666'


@pytest.mark.parametrize('tekst, kw', [
    (SEKRET, {'forward_origin': {'type': 'user'}}),              # пересланное
    (SEKRET, {'forward_from': {'id': 1}}),
    (json.dumps({'appId': CLI, 'tenant': TEN, 'password': 'kor'}), {'forward_origin': {'type': 'user'}}),  # пересланный ключ, секрет короткий
    ('/klyuch ' + SEKRET, {}),                                   # команда с «хвостом»
    ('/start ' + SEKRET, {}),
    ('Value: ' + SEKRET, {}),                                    # с пояснением
    ('вот ключ "' + SEKRET + '"', {}),                           # в кавычках
    ('`' + SEKRET + '`', {}),
    (SEKRET20, {'forward_origin': {'type': 'user'}}),            # секрет 20–23 знака (SEKRET принимает от 20): детектор и приём — одной длины (Codex r8)
    ('/klyuch ' + SEKRET20, {}),
    ('/start ' + SEKRET20, {}),
    ('Value: ' + SEKRET20, {}),
    ('вот ключ "' + SEKRET20 + '"', {}),
    ('вот ' + SEKRET20, {}),
    ('/klyuch ' + 'aB1~' + GUID_PRIMER + '-Qw9', {}),            # GUID внутри длинной строки не вырезается до проверки
    (f'/klyuch\ntenant={TEN}\nappId={CLI}\npassword={SEKRET}', {}),  # команда с полным ключом: только удалить, не принимать
    (f'/klyuch tenant={TEN}\nappId={CLI}\npassword=kor', {}),         # то же с коротким значением: детектор длины молчит, держит «команда + ключевые слова»
])
def test_sekret_v_neobychnom_vide_udalyaetsya_i_v_azure_ne_idyom(tmp_path, tekst, kw):
    """Codex r7 [критично] №1: пересланное, команда с хвостом, пояснение/кавычки — сообщение удаляется, ключ не принимается."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    vstavka(mir, upd(tekst, mid=30, **kw) | {'update_id': 30}, n0=30)
    b.opros(state, sohranit=snimok(disk))
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'] == [30]
    assert [u for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == [] and not kf.exists()
    assert 'похоже на секрет' in otvety(mir)[-1] and SEKRET not in vse_baity(mir, tmp_path) and SEKRET20 not in vse_baity(mir, tmp_path)
    assert 'v_rabote' not in state and not state.get('dolg_udalit')




def _outbox(tmp_path, *faily):
    """Папка тревог сторожа: (имя, содержимое-строка или dict)."""
    p = tmp_path / 'outbox'
    p.mkdir(exist_ok=True)
    for imya, sod in faily:
        (p / imya).write_text(sod if isinstance(sod, str) else json.dumps(sod, ensure_ascii=False), encoding='utf-8')
    return p


def _opros_trevog(tmp_path, mir, papka_, state=None, **kw):
    b, _ = bot(tmp_path, mir, outbox=str(papka_), **kw)
    state = {} if state is None else state
    b.opros(state, sohranit=lambda s: None)
    return b, state


def test_trevogi_storozha_idut_vladeltsu_po_poryadku_i_ne_povtoryayutsya(tmp_path):
    mir = Mir()
    p = _outbox(tmp_path, ('20261223T120100-00.json', dict(ts='x', tekst='вторая')), ('20261223T120000-00.json', dict(ts='x', tekst='первая')))     # разные тики — разные сообщения
    b, state = _opros_trevog(tmp_path, mir, p)
    t = otvety(mir)
    assert len(t) == 2 and t[0].endswith('первая') and t[1].endswith('вторая') and t[0].startswith('⚠️ <b>Сторож денег Azure</b>')
    assert state['outbox_poslano'] == ['20261223T120000-00.json', '20261223T120100-00.json']
    b.opros(state, sohranit=lambda s: None)   # второй опрос: те же файлы лежат, но уже отправлены
    assert len(otvety(mir)) == 2


def test_trevogi_telegram_ne_prinyal_povtor_v_sleduyushchem_oprose(tmp_path):
    mir = Mir(tg_send_ok=False)
    p = _outbox(tmp_path, ('20261223T120000-00.json', dict(ts='x', tekst='тревога')))
    b, state = _opros_trevog(tmp_path, mir, p)
    assert not state.get('outbox_poslano')
    mir.p['tg_send_ok'] = True
    mir.tg.clear()
    b.opros(state, sohranit=lambda s: None)
    assert len(otvety(mir)) == 1 and state['outbox_poslano'] == ['20261223T120000-00.json']


def test_trevogi_tolko_nastoyashchie_fajly_ne_ssylki_ne_chuzhie_imena_bitye_zakryvayutsya(tmp_path):
    mir = Mir()
    p = _outbox(tmp_path, ('20261223T120000-00.json', 'не json'), ('20261223T120000-01.json', '{"tekst": 5}'), ('lishnij.json', dict(tekst='чужое')),
                ('20261223T120000-02.json.tmp', dict(tekst='недописано')))
    sekret = tmp_path / 'sekret.json'
    sekret.write_text(json.dumps(dict(tekst='ИЗ-ССЫЛКИ')), encoding='utf-8')
    os.symlink(sekret, p / '20261223T120000-03.json')
    _, state = _opros_trevog(tmp_path, mir, p)
    assert otvety(mir) == []                                   # ничего не ушло
    assert state['outbox_poslano'] == ['20261223T120000-00.json', '20261223T120000-01.json', '20261223T120000-03.json']   # закрыты только настоящие имена


def test_trevogi_dlinnyj_tekst_режется_и_токен_бота_маскируется(tmp_path):
    mir = Mir()
    p = _outbox(tmp_path, ('20261223T120000-00.json', dict(tekst=TOKEN + ' ' + 'я' * 900)))
    _opros_trevog(tmp_path, mir, p)
    t = otvety(mir)[0]
    assert TOKEN not in t and len(t) <= len('⚠️ <b>Сторож денег Azure</b>\n') + 500


def test_trevogi_papka_ssylka_ne_chitaetsya(tmp_path):
    nastoyashchaya = _outbox(tmp_path, ('20261223T120000-00.json', dict(tekst='из чужой папки')))
    ssylka = tmp_path / 'outbox-link'
    os.symlink(nastoyashchaya, ssylka)
    mir = Mir()
    b, _ = bot(tmp_path, mir, outbox=str(ssylka))
    st = {}
    b.opros(st, sohranit=lambda s: None)
    assert otvety(mir) == [] and not st.get('outbox_poslano')


def test_trevogi_fajl_bolshe_4_kb_ne_chitaetsya_celikom(tmp_path):
    mir = Mir()
    p = _outbox(tmp_path, ('20261223T120000-00.json', dict(ts='я' * 5000, tekst='не должно уйти')))
    _, state = _opros_trevog(tmp_path, mir, p)
    assert otvety(mir) == [] and state['outbox_poslano'] == ['20261223T120000-00.json']   # обрезанный JSON — битый, закрыт без отправки


def test_trevogi_sostoyanie_sohranyaetsya_posle_kazhdoj_otpravki(tmp_path):
    mir = Mir()
    p = _outbox(tmp_path, ('20261223T120000-00.json', dict(tekst='а')), ('20261223T120100-00.json', dict(tekst='б')))
    snimki = []
    b, _ = bot(tmp_path, mir, outbox=str(p))
    b.opros({}, sohranit=lambda s: snimki.append(list(s.get('outbox_poslano') or [])))
    assert [len(s) for s in snimki if s] == [1, 2]   # оборвёмся между отправками — после старта не продублируем уже ушедшее


def test_trevogi_ne_bolshe_20_za_opros_ostalnye_potom(tmp_path):
    mir = Mir()
    p = _outbox(tmp_path, *[(f'20261223T1200{k:02d}-00.json', dict(tekst=f'т{k}')) for k in range(25)])
    b, state = _opros_trevog(tmp_path, mir, p)
    assert len(otvety(mir)) == 20
    b.opros(state, sohranit=lambda s: None)
    assert len(otvety(mir)) == 25


def test_trevogi_udalyonnye_fajly_zabyvayutsya_i_net_papki_ne_oshibka(tmp_path):
    mir = Mir()
    (tmp_path / 'vtoroj').mkdir()
    _, state = _opros_trevog(tmp_path, mir, tmp_path / 'net-takoj', state={'outbox_poslano': ['staryj.json']})
    assert otvety(mir) == []
    p = _outbox(tmp_path, ('20261223T120000-00.json', dict(tekst='а')))
    b, state = _opros_trevog(tmp_path / 'vtoroj', mir, p, state={'outbox_poslano': ['20200101T000000-00.json', '20261223T120000-00.json']})
    assert state['outbox_poslano'] == ['20261223T120000-00.json'] and otvety(mir) == []


def test_dolg_ne_teryaetsya_pri_oshibke_zapisi():
    """Codex r8 [важно]: сбой строгой записи откатывает только добавленное сейчас; прежний долг по тому же сообщению остаётся."""
    b = B.Bot.__new__(B.Bot)
    b._state = {'dolg_udalit': [50]}

    def padenie(_s):
        raise OSError('disk')
    b._sohranit = padenie
    with pytest.raises(OSError):
        b._dolg(50, True, strogo=True)
    assert b._state['dolg_udalit'] == [50]
    with pytest.raises(OSError):
        b._dolg(51, True, strogo=True)
    assert b._state['dolg_udalit'] == [50]


def test_sekret_v_komande_na_shage_secret_udalyaetsya_i_master_zhiv(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    b._state, b._sohranit = state, snimok(disk)
    b._kv_set('master', {'shag': 'secret', 'app': CLI, 'tenant': TEN, 'ts': T0.timestamp()})
    vstavka(mir, '/klyuch ' + SEKRET, n0=40)
    b.opros(state, sohranit=snimok(disk))
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'] == [40] and not kf.exists()
    assert [u for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []


def test_sekret_v_neobychnom_vide_ne_udalilsya_dolg_zapisan_do_otveta(tmp_path):
    """Не удалилось (или обрыв до ответа): сообщение в долге удаления, записанном вместе с offset."""
    mir = Mir(delete_ok=False)
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    vstavka(mir, upd(SEKRET, mid=50, forward_origin={'type': 'user'}) | {'update_id': 50}, n0=50)
    b.opros(state, sohranit=snimok(disk))
    assert disk['offset'] == 51 and disk['dolg_udalit'] == [50] and not kf.exists()


@pytest.mark.parametrize('tekst', ['привет', 'какой расход за день?', '/foo', '7f3b2a10-1111-2222-3333-444455556666'])
def test_obychnyj_tekst_bez_sekreta_ne_udalyaetsya(tmp_path, tekst):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    vstavka(mir, tekst, n0=60)
    b.opros(state, sohranit=snimok(disk))
    assert not [1 for m, d in mir.tg if m == 'deleteMessage'] or GUID_PRIMER in tekst




@pytest.mark.parametrize('tekst', ['Проверь remlab-guard-bot.service', 'Ошибка remlab-guard-klyuch.service', 'смотри Microsoft.Authorization/roleAssignments',
                                   'сторож remlab-guard.timer и remlab-guard.service'])
def test_obychnye_imena_yunitov_ne_udalyayutsya(tmp_path, tekst):
    """Codex r8 [важно]: имена юнитов и пространств Azure без цифр не считаются секретом (бот им нужен для обычного разговора)."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    m = upd(tekst)['message']  # не сам апдейт, а сообщение: иначе проверка пустая
    assert m.get('text') == tekst and B.Bot.lichno_ot_vladelca(m)
    assert not b.tolko_udalit(m) and not b.klyuch_li(m)


def test_master_okno_mezhdu_dvumya_proverkami_ne_teryaet_sekret(tmp_path):
    """Codex r7 [критично] №1: мастер на шаге ID истекает ПОСЛЕ классификации — решение «это ответ мастеру» остаётся, секрет удалён."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    b._state, b._sohranit = state, snimok(disk)
    b._kv_set('master', {'shag': 'app', 'ts': T0.timestamp()})
    vstavka(mir, SEKRET, n0=70)
    zapis = snimok(disk)

    def sohranit_i_vremya(s):
        zapis(s)  # запись отметки идёт ПОСЛЕ классификации и ДО обработки: именно тут истекает мастер
        b.sejchas = lambda: T0 + timedelta(seconds=B.MASTER_ZHIVET_S + 5)
    b.opros(state, sohranit=sohranit_i_vremya)
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'] == [70] and not kf.exists()
    assert 'не похоже на ID' in otvety(mir)[-1]  # решение «это ответ мастеру» принято на снимке; без снимка было бы «ввод не начат»


@pytest.mark.parametrize('klient', [None, 'не-guid'])
def test_klyuch_bez_zakreplyonnogo_klienta_otkaz_do_azure(tmp_path, klient):
    """Codex r7: GUARD_CLIENT_ID обязателен — нет или неверный → ни одного вызова Azure, ничего не создано."""
    mir = Mir()
    kt = kontroller_fajl(tmp_path, klient=klient)
    if klient is None:
        kt.write_text(kt.read_text().replace('GUARD_CLIENT_ID=None\n', ''))
    b, kf = bot(tmp_path, mir, kfajl=kt)
    b.obrabotat(upd(JSON_KLYUCH))
    assert [u for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == [] and not kf.exists()
    assert 'GUARD_CLIENT_ID' in otvety(mir)[-1]


def test_golyj_sekret_posle_istyokshego_mastera(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    b._state, b._sohranit = state, snimok(disk)
    b._kv_set('master', {'shag': 'secret', 'app': CLI, 'tenant': TEN, 'ts': T0.timestamp() - B.MASTER_ZHIVET_S - 1})
    vstavka(mir, SEKRET, n0=30)
    b.opros(state, sohranit=snimok(disk))
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'] == [30] and not kf.exists()


def test_vtoroj_golyj_sekret_posle_pervogo_mastera(tmp_path):
    """Первое сообщение закончило мастер — второе такое же уже без мастера, всё равно удаляется."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    vstavka(mir, cb('klyuch', n=9), CLI, TEN, SEKRET, SEKRET, n0=9)
    b.opros(state, sohranit=snimok(disk))
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'] == [10, 11, 12, 13]
    assert 'это похоже на секрет без шагов' in otvety(mir)[-1]


def test_klassifikaciya_odin_raz_master_istyok_mezhdu_proverkami(tmp_path):
    """Codex r6: мастер истёк между отметкой offset и обработкой — решение «это ключ» принято один раз, сообщение всё равно удаляется."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    b._state = state
    b._kv_set('master', {'shag': 'secret', 'app': CLI, 'tenant': TEN, 'ts': T0.timestamp()})
    vstavka(mir, 'секрет с пробелами внутри', n0=60)
    sohr = snimok(disk)

    def sohranit_i_vremya(s):
        sohr(s)
        b.sejchas = lambda: T0 + timedelta(seconds=B.MASTER_ZHIVET_S + 5)
    b.opros(state, sohranit=sohranit_i_vremya)
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'] == [60] and not kf.exists()


def test_sekret_na_shage_id_dolg_zapisan_do_obrabotki(tmp_path):
    """Обрыв посреди обработки ответа на шаге ID: сообщение в долге удаления ещё до подтверждения offset (Codex r6 сценарий Б)."""
    mir = Mir(delete_ok=False)
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    b._state, b._sohranit = state, snimok(disk)
    b._kv_set('master', {'shag': 'app', 'ts': T0.timestamp()})
    vstavka(mir, SEKRET, n0=40)

    def oborvalos(upd, klyuch=None, udalit_tolko=None):
        raise RuntimeError('процесс упал')
    b.obrabotat = oborvalos
    with pytest.raises(RuntimeError):
        b.opros(state, sohranit=snimok(disk))
    assert disk['offset'] == 41 and disk['dolg_udalit'] == [40]


def test_shag_id_ne_udalil_dolg_ostaetsya_dazhe_pri_pryamom_vyzove(tmp_path):
    """shag_id сам держит долг, если удалить не вышло (не полагаясь на запись из opros)."""
    mir = Mir(delete_ok=False)
    b, _ = bot(tmp_path, mir)
    state, disk = {}, {}
    b._state, b._sohranit = state, snimok(disk)
    b._kv_set('master', {'shag': 'app', 'ts': T0.timestamp()})
    b.shag_id({'message_id': 77, 'chat': {'id': B.VLADELEC}}, SEKRET)
    assert 77 in (state.get('dolg_udalit') or [])


def test_sekret_na_shage_id_dolg_ne_zapisalsya_offset_nazad(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    state = {'offset': 40, 'master': {'shag': 'app', 'ts': T0.timestamp()}}
    vstavka(mir, SEKRET, n0=40)

    def plohoj(s):
        if s.get('dolg_udalit'):
            raise OSError('диск')
    with pytest.raises(OSError):
        b.opros(state, sohranit=plohoj)
    assert state['offset'] == 40 and not state.get('dolg_udalit')
    assert [m for m, d in mir.tg if m == 'deleteMessage'] == []


def test_pervyj_klyuch_nachalnaya_stadiya_ne_zapisalas_offset_nazad(tmp_path):
    """Codex r6 сценарий А: первое сообщение с ключом, запись стадии упала — offset назад, стадии нет, Telegram отдаст снова."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    state = {'offset': 50}
    mir.obnovleniya = [upd(JSON_KLYUCH, mid=9) | {'update_id': 50}]

    def plohoj(s):
        raise OSError('диск')
    with pytest.raises(OSError):
        b.opros(state, sohranit=plohoj)
    assert state == {'offset': 50} and not kf.exists()


def test_ne_udalil_i_stadiya_ne_zapisalas_dolg_ostaetsya(tmp_path):
    """Codex r6 сценарий В: удаление не вышло и стадию записать нельзя — владельцу сказано, но долг удаления всё равно записан."""
    mir = Mir(delete_ok=False)
    b, kf = bot(tmp_path, mir)
    state = {}
    b._state = state

    def etap(**kw):
        raise OSError('диск')
    b._etap = etap
    b.prinyat_klyuch(upd(JSON_KLYUCH, mid=9)['message'], JSON_KLYUCH)
    assert state.get('dolg_udalit') == [9]


def kluch_u_storozha(kf):
    kf.write_text(f'AZURE_TENANT_ID={TEN}\nAZURE_CLIENT_ID=app-uz\nAZURE_CLIENT_SECRET={NOVYJ}\nAZURE_SUBSCRIPTION_ID={SUB}\nAZURE_KEY_OPID=op-test-1\n')
    os.chmod(kf, 0o600)


def test_sostoyanie_puls_dengi_potolok(tmp_path):
    mir = Mir()
    puls = tmp_path / 'puls.json'
    puls.write_text(json.dumps({'ts': '2026-12-23T11:55:00+00:00', 'rezhim': 'proba', 'azure_ok': True, 'schetchik': 1, 'rol_snyata': False,
                                'chas': 1.5, 'sutki': 12.25}))
    por = tmp_path / 'porogi.json'
    por.write_text(json.dumps(porogi_modul().PO_UMOLCHANIYU))
    b, kf = bot(tmp_path, mir, puls_file=str(puls), porogi_file=str(por))
    kluch_u_storozha(kf)
    b.obrabotat(cb('status'))
    o = otvety(mir)[-1]
    assert 'на связи' in o and '5 мин' in o and 'пробный' in o and 'за сутки 12.25 долл.' in o and 'жёсткий 110' in o
    assert 'потолок месяца 2000' in o and 'аварийный стоп 1900' in o and 'сегодня' in o and 'Пороги не прочитаны' not in o
    assert NOVYJ not in o and knopki_dannye(mir)


def test_sostoyanie_bez_fajla_porogov_pishet_chto_ne_prochitano_i_ne_vydumyvaet_predely(tmp_path):
    """Нет файла порогов: «❗ Пороги не прочитаны», чисел пределов (10, 75, 110, 2000, 1900) на экране нет; пульс и деньги по-прежнему видны."""
    mir = Mir()
    puls = tmp_path / 'puls.json'
    puls.write_text(json.dumps({'ts': '2026-12-23T11:55:00+00:00', 'rezhim': 'proba', 'azure_ok': True, 'schetchik': 1, 'rol_snyata': False, 'chas': 1.5, 'sutki': 12.25}))
    b, kf = bot(tmp_path, mir, puls_file=str(puls), porogi_file=str(tmp_path / 'net.json'))
    kluch_u_storozha(kf)
    b.obrabotat(cb('status'))
    o = otvety(mir)[-1]
    assert '❗ Пороги не прочитаны' in o and 'файла порогов нет' in o
    assert 'за сутки 12.25 долл.' in o and 'на связи' in o and 'сегодня' in o and 'не смог прочитать' not in o      # деньги по счёту видны, сбоя нет
    assert not any(x in o for x in ('предел 10', 'мягкий 75', 'жёсткий 110', 'потолок месяца', 'аварийный стоп 1900'))


@pytest.mark.parametrize('izm, chto', [
    ({'rezhim': 'chto-to'}, 'режим НЕ ИЗВЕСТЕН'),  # неизвестное значение раньше показывалось как «боевой» (Codex r6)
    ({'rezhim': None}, 'режим НЕ ИЗВЕСТЕН'),
    ({'ts': '2026-12-23T13:00:00+00:00'}, 'впереди часов'),  # пульс «из будущего» не считается свежим
    ({'ts': '2026-12-23T11:40:00+00:00'}, 'МОЛЧИТ 20 мин'),
])
def test_sostoyanie_ne_veryt_strannomu_pulsu(tmp_path, izm, chto):
    mir = Mir()
    puls = tmp_path / 'puls.json'
    puls.write_text(json.dumps({'ts': '2026-12-23T11:55:00+00:00', 'rezhim': 'proba', 'azure_ok': True, 'schetchik': 0, 'chas': 0, 'sutki': 0} | izm))
    b, kf = bot(tmp_path, mir, puls_file=str(puls), porogi_file=str(tmp_path / 'net.json'))
    kluch_u_storozha(kf)
    b.obrabotat(cb('status'))
    o = otvety(mir)[-1]
    assert chto in o, o
    if 'ts' in izm:
        assert 'Сторож: на связи' not in o and 'Azure читается' not in o  # пульс не свежий — «читается» не утверждаем


def test_zakreplennyj_klient_fajl_ne_prochitalsya_otkaz():
    """Codex r6 №1.5: ошибка чтения root-файла — не «закрепление выключено», а отказ."""
    assert B.zakreplennyj_klient('/nonexistent/kontroller.conf') == 'nevernyj'


def test_stop_resurs_s_chuzhim_id_ne_trogaem(tmp_path):
    """Группа в поле resourceGroup своя, а id — из другой группы: POST по такому id не идёт."""
    arg = arg_resursy() + [dict(id=f'/subscriptions/{SUB}/resourceGroups/Drugaya/providers/Microsoft.Compute/virtualMachines/lovushka',
                                name='lovushka', type='microsoft.compute/virtualmachines', resourceGroup='RemLab', sost='PowerState/running')]
    mir, b = stop_mir(tmp_path)
    mir.p['arg'] = arg
    b.obrabotat(cb('stop'))
    b.obrabotat(da(mir))
    assert not [d for d in mir.deistviya if 'lovushka' in d] and 'принято: 1' in otvety(mir)[-1]


def test_sostoyanie_bez_pulsa_i_bez_klyucha(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir, puls_file=str(tmp_path / 'net.json'))
    b.obrabotat(upd('/status'))
    o = otvety(mir)[-1]
    assert 'Ключа у сторожа нет' in o and 'пульса нет' in o and not [u for m, u, _ in mir.vyzovy if u.startswith(B.ARM)]


def porogi_modul():
    sys.path.insert(0, os.path.join(KORNI, 'tools', 'azure', 'kontroller'))
    try:
        import porogi
    finally:
        sys.path.pop(0)
    return porogi


def test_u_bota_net_zashityh_porogov():
    """Z113 2.1 (P0-3): числа пределов бот берёт только из файла порогов; зашитой копии в модуле нет."""
    assert not hasattr(B, 'POTOLKI')


def test_potolki_iz_fajla_porogov(tmp_path):
    mir = Mir()
    por = tmp_path / 'porogi.json'
    por.write_text(json.dumps(dict(porogi_modul().PO_UMOLCHANIYU, chas=5, sutki_myagko=60)))
    b, _ = bot(tmp_path, mir, porogi_file=str(por))
    p, prichina = b._potolki()
    assert prichina == '' and p['mesyac'] == 2000 and p['sutki_zhestko'] == 110 and p['chas'] == 5 and p['sutki_myagko'] == 60


@pytest.mark.parametrize('soderzhimoe', [None, 'не json', json.dumps({'mesyac': 1500, 'avariya': 1400, 'chas': 5}), '{"mesyac": 99999}'])
def test_potolki_net_ili_negodny_chisel_ne_vydumyvaem(tmp_path, soderzhimoe):
    mir = Mir()
    por = tmp_path / 'porogi.json'
    if soderzhimoe is not None:
        por.write_text(soderzhimoe)
    b, _ = bot(tmp_path, mir, porogi_file=str(por))
    p, prichina = b._potolki()
    assert p is None and prichina                                                      # ни файл не прочитан, ни куска чисел из негодного


def test_pomoshch_govorit_gde_vzyat_i_chego_bot_ne_vidit(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(cb('help'))
    o = otvety(mir)[-1]
    assert 'Value' in o and 'Certificates & secrets' in o and 'отдельном ресурсе соседней группы' in o and 'Остановить всё' in o


def arg_resursy():
    gr = f'{S}/resourceGroups'
    return [dict(id=f'{gr}/RemLab/providers/Microsoft.Compute/virtualMachines/vm1', name='vm1', type='microsoft.compute/virtualmachines',
                 resourceGroup='RemLab', sost='PowerState/running'),
            dict(id=f'{gr}/RemLab/providers/Microsoft.Compute/virtualMachines/vm2', name='vm2', type='microsoft.compute/virtualmachines',
                 resourceGroup='RemLab', sost='PowerState/deallocated'),
            dict(id=f'{gr}/RemLab/providers/Microsoft.App/jobs/job1', name='job1', type='microsoft.app/jobs', resourceGroup='RemLab', sost='Succeeded'),
            dict(id=f'{gr}/Drugaya/providers/Microsoft.Compute/virtualMachines/chuzhaya', name='chuzhaya',
                 type='microsoft.compute/virtualmachines', resourceGroup='Drugaya', sost='PowerState/running')]


def stop_mir(tmp_path, **kw):
    mir = Mir(arg=arg_resursy(), **kw)
    mir.dobavit('uz-rol', SP_UZ, ROL_UZ, G)  # у узкого ключа сторожа есть своя роль на группе
    b, kf = bot(tmp_path, mir)
    kluch_u_storozha(kf)
    return mir, b


def da(mir, n=2):
    """Нажатие «Да, остановить» ровно с тем номером запроса, что стоит в последнем вопросе."""
    return cb(knopki_dannye(mir)[0], n=n)


def net(mir, n=3):
    return cb(knopki_dannye(mir)[1], n=n)


def test_stop_trebuet_podtverzhdeniya_i_nichego_ne_delaet_do_nego(tmp_path):
    mir, b = stop_mir(tmp_path)
    b.obrabotat(cb('stop'))
    d = knopki_dannye(mir)
    assert d[0].startswith('stop_da:') and d[1].startswith('otmena:') and d[0].split(':')[1] == d[1].split(':')[1]
    assert 'Остановить всё?' in otvety(mir)[-1]
    assert [m for m, u, _ in mir.vyzovy if u.startswith(B.ARM)] == [] and mir.snyatij == 0
    staraya = da(mir)
    b.obrabotat(net(mir))
    assert 'Ничего не остановлено' in otvety(mir)[-1]
    b.obrabotat(staraya)  # подтверждения не было (отменено) — не исполняется
    assert 'уже не действует' in otvety(mir)[-1] and mir.snyatij == 0 and mir.deistviya == []


def test_stop_staraya_knopka_ne_podtverzhdaet_novyj_zapros(tmp_path):
    """Codex r6 [критично] №2: запрос А отменён, запрос Б открыт — кнопка «Да» из А ничего не делает и Б не отменяет."""
    mir, b = stop_mir(tmp_path)
    b.obrabotat(cb('stop'))
    staraya_da, staraya_net = da(mir), net(mir)
    b.obrabotat(staraya_net)
    b.obrabotat(cb('stop', n=4))
    novaya = da(mir, n=5)
    assert novaya['callback_query']['data'] != staraya_da['callback_query']['data']
    b.obrabotat(staraya_da)
    assert 'уже не действует' in otvety(mir)[-1] and mir.deistviya == [] and mir.snyatij == 0
    b.obrabotat(staraya_net)  # и старая «Отмена» новый запрос не отменяет
    b.obrabotat(novaya)
    assert otvety(mir)[-1].startswith('✅ Запросы на остановку приняты') and mir.snyatij == 1


def test_stop_vopros_ne_doshyol_nichego_ne_podtverzhdaetsya(tmp_path):
    mir, b = stop_mir(tmp_path, tg_bez_ok=True)
    b.obrabotat(cb('stop'))
    assert b._kv('stop_do') is None  # владелец вопроса не видел


def test_stop_podtverzhdenie_ne_zapisalos_na_disk_ne_ostanavlivaem(tmp_path):
    """Расход подтверждения не записался — остановки нет; на диске подтверждение осталось, в памяти — как было."""
    mir, b = stop_mir(tmp_path)
    disk = {'offset': 0}
    b._state, b._sohranit = disk, lambda s: None
    b.obrabotat(cb('stop'))
    zapros = dict(disk['stop_do'])

    def plohoj(s):
        raise OSError('диск')
    b._sohranit = plohoj
    b.obrabotat(da(mir))
    assert 'остановку не выполнял' in otvety(mir)[-1] and mir.deistviya == [] and mir.snyatij == 0
    assert disk['stop_do'] == zapros


def test_stop_zapros_ne_zapisalsya_vopros_ne_shlyom(tmp_path):
    mir, b = stop_mir(tmp_path)
    b._state, b._sohranit = {'offset': 0}, lambda s: (_ for _ in ()).throw(OSError('диск'))
    b.obrabotat(cb('stop'))
    assert 'остановку не предлагаю' in otvety(mir)[-1] and knopki_dannye(mir) == GLAVNYE_KNOPKI


def test_stop_klyuch_smenilsya_poka_dumal(tmp_path):
    mir, b = stop_mir(tmp_path)
    b.obrabotat(cb('stop'))
    s = open(b.klyuch_file).read().replace('AZURE_KEY_OPID=op-test-1', 'AZURE_KEY_OPID=drugoj')
    open(b.klyuch_file, 'w').write(s)
    b.obrabotat(da(mir))
    assert 'ключ сторожа сменился' in otvety(mir)[-1] and mir.deistviya == [] and mir.snyatij == 0


def test_stop_contributor_vyshe_gruppy_ne_snimaem(tmp_path):
    """Contributor у контроллера на подписке (не прямой на группе) этим ключом не снимается — только честный текст."""
    mir, b = stop_mir(tmp_path)
    for r in mir.roli.values():
        if r['principal'] == SP_KTL and r['rol'] == B.CONTRIBUTOR:
            r['scope'] = S
    b.obrabotat(cb('stop'))
    b.obrabotat(da(mir))
    o = otvety(mir)[-1]
    assert mir.snyatij == 0 and 'назначен не прямо на группе' in o and o.startswith('❗ Часть запросов не прошла'), o


def test_stop_podtverzhdeno_snimaet_contributor_i_gasit_tolko_remlab(tmp_path):
    mir, b = stop_mir(tmp_path)
    b.obrabotat(cb('stop'))
    b.obrabotat(da(mir))
    o = otvety(mir)[-1]
    assert o.startswith('✅ Запросы на остановку приняты') and 'снято 1' in o and 'машин принято: 1 (ещё 1 уже спали)' in o and 'задач принято: 1' in o, o
    assert B.CONTRIBUTOR not in [r['rol'] for r in mir.roli.values() if r['principal'] == SP_KTL]  # у контроллера Contributor снят
    assert any(r['principal'] == VLADELEC_OID for r in mir.roli.values())  # роль владельца цела
    assert sorted(mir.deistviya) == sorted([f'{G}/providers/Microsoft.Compute/virtualMachines/vm1/deallocate',
                                            f'{G}/providers/Microsoft.App/jobs/job1/stop'])  # чужая группа не тронута, спящая VM — тоже
    assert 'Вернуть контроллеру право может только владелец' in o and NOVYJ not in o


def test_stop_snimaet_tolko_contributor_kontrollera(tmp_path):
    """Из ролей контроллера уходит только Contributor; его Reader и Contributor другого входа остаются."""
    mir, b = stop_mir(tmp_path, eshche_sp_contributor=True)
    mir.dobavit('ktl-reader', SP_KTL, B.READER, G)
    b.obrabotat(cb('stop'))
    b.obrabotat(da(mir))
    ostalos = {(r['principal'], r['rol']) for r in mir.roli.values()}
    assert (SP_KTL, B.READER) in ostalos and ('eeeeeeee-0000-4000-8000-00000000000e', B.CONTRIBUTOR) in ostalos
    assert (SP_KTL, B.CONTRIBUTOR) not in ostalos and mir.snyatij == 1


def test_vtoroj_klyuch_sohranit_upal_offset_ne_dvigaetsya(tmp_path):
    """Долг удаления не записался на диск — offset возвращается назад: Telegram отдаст сообщение снова, а не потеряет."""
    mir = Mir(delete_ok=False, tg_send_ok=False)
    mir.obnovleniya = [upd(JSON_KLYUCH, mid=9) | {'update_id': 50}]
    b, _ = bot(tmp_path, mir)
    disk = {'offset': 50, 'v_rabote': {'msg': 5, 'etap': 'ne_udalil', 'zapisi': []}}

    def sohranit(s):
        if 9 in s.get('dolg_udalit', []):
            raise OSError('диск')
    with pytest.raises(OSError):
        b.opros(disk, sohranit=sohranit)
    assert disk['offset'] == 50 and 9 not in disk.get('dolg_udalit', [])


def test_stop_podtverzhdenie_odnorazovoe_i_srok(tmp_path):
    mir, b = stop_mir(tmp_path)
    b.obrabotat(cb('stop'))
    nazhatie = da(mir)
    b.obrabotat(nazhatie)
    chislo = len(mir.deistviya)
    b.obrabotat(nazhatie)  # второй раз — нет
    assert 'уже не действует' in otvety(mir)[-1] and len(mir.deistviya) == chislo
    b.obrabotat(cb('stop', n=4))
    b._kv('stop_do')['do'] = T0.timestamp() - 1  # срок вышел
    b.obrabotat(da(mir, n=5))
    assert 'устарело' in otvety(mir)[-1] and len(mir.deistviya) == chislo


def test_stop_chast_ne_vyshla_govorit_chestno(tmp_path):
    mir, b = stop_mir(tmp_path, deistvie_kod=403)
    b.obrabotat(cb('stop'))
    b.obrabotat(da(mir))
    o = otvety(mir)[-1]
    assert o.startswith('❗ Часть запросов не прошла') and 'не остановилась' in o and 'машин принято: 0' in o and 'снято 1' in o, o


def _bez_kontrollera(mir):
    for k in [k for k, r in mir.roli.items() if r['principal'] == SP_KTL]:
        del mir.roli[k]


def test_stop_nechego_ostanavlivat_ne_pishet_prinyato(tmp_path):
    """Codex r8: ни ресурсов, ни роли контроллера — заголовок «останавливать было нечего», без «Азур принял запросы»."""
    mir, b = stop_mir(tmp_path)
    mir.p['arg'] = []
    _bez_kontrollera(mir)
    b.obrabotat(cb('stop'))
    b.obrabotat(da(mir))
    o = otvety(mir)[-1]
    assert o.startswith('ℹ️ Останавливать было нечего') and 'Азур принял запросы' not in o and mir.deistviya == [], o


def test_stop_ni_odin_zapros_ne_prinyat_tak_i_pishet(tmp_path):
    mir, b = stop_mir(tmp_path, deistvie_kod=403)
    _bez_kontrollera(mir)
    b.obrabotat(cb('stop'))
    b.obrabotat(da(mir))
    o = otvety(mir)[-1]
    assert o.startswith('❗ Ни один запрос не принят') and 'Азур принял запросы' not in o and 'не остановилась' in o, o


def test_stop_id_naznacheniya_s_lishnim_hvostom_ne_snimaem(tmp_path):
    """Codex r8 №2.3: после roleAssignments/ должен идти ровно один GUID; хвост или не-GUID — не снимаем."""
    mir, b = stop_mir(tmp_path)
    for k in [k for k, r in mir.roli.items() if r['principal'] == SP_KTL and r['rol'] == B.CONTRIBUTOR]:
        mir.roli[k + '/extra'] = mir.roli.pop(k)
    b.obrabotat(cb('stop'))
    b.obrabotat(da(mir))
    assert mir.snyatij == 0 and 'чужим путём' in otvety(mir)[-1]


@pytest.mark.parametrize('tekst, ozhidanie', [
    ('aB1~' + GUID_PRIMER + '-Qw9', True),            # GUID внутри длинной строки не вырезается — строка остаётся длинной
    ('remlab-guard-bot.service', False),              # имя юнита без цифр
    ('my-production-vm-01-eastus-ab', True),          # с цифрой — считаем секретом (цена ложного срабатывания — см. план теста 8б)
    ('Microsoft.Authorization', False),
    ('x' * 32, True),                                 # 32+ знака — всегда
    ('x' * 19 + ' ' + 'y' * 19, False),
    ('AbcDefGhij1234567890', True),                   # ровно 20 знаков: нижняя граница
    ('AbcDefGhij123456789', False),                   # 19 — не секрет Azure
])
def test_detektor_sekreta_v_tekste_granicy(tekst, ozhidanie):
    assert B.pohozh_na_sekret_v_tekste(tekst) is ozhidanie


def test_stop_bez_klyucha_ne_ostanavlivaet(tmp_path):
    mir = Mir(arg=arg_resursy())
    b, kf = bot(tmp_path, mir)
    b.obrabotat(cb('stop'))
    assert 'Ключа сторожа нет' in otvety(mir)[-1] and not b._kv('stop_do') and not any(d.startswith('stop_da') for d in knopki_dannye(mir))
    assert [u for m, u, _ in mir.vyzovy if u.startswith(B.ARM)] == []


def bez_opid(kf):
    """Файл ключа без строки AZURE_KEY_OPID, остальные поля целы (читаем ДО открытия на запись: open(…,'w') обнуляет файл — Codex r8 №4.1)."""
    s = open(kf, encoding='utf-8').read()
    assert 'AZURE_KEY_OPID=op-test-1\n' in s and 'AZURE_CLIENT_SECRET=' in s
    with open(kf, 'w', encoding='utf-8') as f:
        f.write(s.replace('AZURE_KEY_OPID=op-test-1\n', ''))
    assert 'AZURE_KEY_OPID' not in open(kf, encoding='utf-8').read() and 'AZURE_CLIENT_SECRET=' in open(kf, encoding='utf-8').read()


def test_stop_klyuch_bez_nomera_zapisi_ne_predlagaem(tmp_path):
    """Два пустых номера не «совпадают»: ключ без AZURE_KEY_OPID к запросу не привязать (Codex r7 №2)."""
    mir, b = stop_mir(tmp_path)
    kf = b.klyuch_file
    bez_opid(kf)
    b.obrabotat(cb('stop'))
    assert 'без номера записи' in otvety(mir)[-1] and not b._kv('stop_do') and mir.deistviya == [] and mir.snyatij == 0


def test_stop_zapros_s_pustym_opid_ne_vypolnyaetsya(tmp_path):
    mir, b = stop_mir(tmp_path)
    b.obrabotat(cb('stop'))
    zapros = dict(b._kv('stop_do'), opid='')
    b._kv_set('stop_do', zapros)
    bez_opid(b.klyuch_file)
    b.obrabotat(da(mir))
    assert 'ключ сторожа сменился' in otvety(mir)[-1] and mir.deistviya == [] and mir.snyatij == 0


def test_sudo_ischetsya_po_absolyutnomu_puti(monkeypatch):
    """Codex r7: sudo — по абсолютному пути и без унаследованного PATH (подмена sudo в PATH не годится)."""
    vyzvano = {}

    class R:
        stdout, stderr, returncode = 'x', '', 0

    def fake(argv, **kw):
        vyzvano['argv'], vyzvano['env'] = argv, kw.get('env')
        return R()
    monkeypatch.setattr(PD.subprocess, 'run', fake)
    monkeypatch.setattr(PD, 'SUDO', '/usr/bin/sudo')
    PD.spisok_sudo()
    assert vyzvano['argv'][0] == '/usr/bin/sudo' and vyzvano['env']['PATH'] == '/usr/bin:/bin'
    monkeypatch.setattr(PD, 'SUDO', None)
    assert PD.spisok_sudo() == ('', None)


def test_stop_otmena_ne_zapisalas_ne_govorit_otmenil_i_ne_zhivyot(tmp_path):
    """Отмена записывается строго; не записалась — владельцу «не смог», запрос остаётся, но не «Отменил» (Codex r7 [критично] №2)."""
    mir, b = stop_mir(tmp_path)
    state, disk = {}, {}
    b._state, b._sohranit = state, snimok(disk)
    b.obrabotat(cb('stop'))
    tok = b._kv('stop_do')['id']

    def padaet(s):
        raise OSError('диск')
    b._sohranit = padaet
    b.obrabotat(cb('otmena:' + tok))
    o = otvety(mir)[-1]
    assert 'Не смог записать отмену' in o and 'Отменил' not in o
    b.obrabotat(upd('/cancel'))
    assert 'Не смог записать отмену' in otvety(mir)[-1] and 'Отменил. Ничего не сохранено' not in otvety(mir)[-1]


def test_stop_naznachenie_s_chuzhim_putyom_ne_snimaem(tmp_path):
    """Свойства назначения про RemLab, а id — из другой области: DELETE не идёт (Codex r7 важно)."""
    mir, b = stop_mir(tmp_path)
    for aid in [k for k, r in mir.roli.items() if r['principal'] == SP_KTL and r['rol'] == B.CONTRIBUTOR]:
        r = mir.roli.pop(aid)
        mir.roli[f'/subscriptions/{SUB}/resourceGroups/Drugaya/providers/Microsoft.Authorization/roleAssignments/chuzhoj'] = r
    b.obrabotat(cb('stop'))
    b.obrabotat(da(mir))
    assert mir.snyatij == 0 and 'чужим путём' in otvety(mir)[-1]


# ── директор теряет доступ: проверка закрытости и инструкция (владелец 23.12, TG 4741/4742) ───────────────────────────────
import proverka_dostupa as PD  # noqa: E402


def test_dostup_zakryt_kogda_system_otkazyvaet():
    def net(p, rezhim):
        return False

    def zapret(d):
        raise PermissionError(13, 'Permission denied')
    assert PD.proverit_puti(dostup=net, spisok=zapret, uid=1001) == []


def test_dostup_otkryt_pokazyvaet_chto_imenno():
    n = PD.proverit_puti(dostup=lambda p, r: p.endswith('guard.env'), spisok=lambda d: ['x'], uid=1001)
    assert 'ОТКРЫТО на чтение: /etc/remlab-guard/guard.env' in n
    assert 'ОТКРЫТ список файлов: /etc/remlab-guard' in n and 'ОТКРЫТ список файлов: /var/lib/remlab-guard' in n


def test_dostup_papki_net_znachit_ustanovka_ne_sdelana():
    def net_papki(d):
        raise FileNotFoundError(2, 'No such file')
    n = PD.proverit_puti(dostup=lambda p, r: False, spisok=net_papki, uid=1001)
    assert all('установка не сделана' in x for x in n) and len(n) == 2


def test_dostup_ot_root_ne_dokazyvaet():
    assert 'от root' in PD.proverit_puti(dostup=lambda p, r: True, spisok=lambda d: [], uid=0)[0]


def test_proverka_nichego_ne_chitaet(monkeypatch):
    """Скрипт спрашивает систему и не открывает файлы сторожа: open() запрещён, исходник без open/read."""
    import ast
    kod = open(PD.__file__, encoding='utf-8').read()

    def zapret(*a, **k):
        raise AssertionError('open() вызван')
    monkeypatch.setattr('builtins.open', zapret)
    PD.proverit_puti(dostup=lambda p, r: False, spisok=lambda d: (_ for _ in ()).throw(PermissionError()), uid=1001)
    vyzovy = {n.func.id if isinstance(n.func, ast.Name) else n.func.attr for n in ast.walk(ast.parse(kod))
              if isinstance(n, ast.Call) and isinstance(n.func, (ast.Name, ast.Attribute))}
    assert not vyzovy & {'open', 'read', 'read_text', 'read_bytes'}, vyzovy


SUDO_VSE = 'User dir may run the following commands on host:\n    (ALL : ALL) ALL\n    (ALL) NOPASSWD: ALL\n'
SUDO_PERECHEN = ('User dir may run the following commands on host:\n'
                 '    (root) NOPASSWD: /usr/bin/systemctl restart remlab-guard-bot.service remlab-guard-klyuch.path remlab-guard.service remlab-guard.timer, '
                 '/usr/bin/systemctl status --no-pager remlab-guard-bot.service remlab-guard-klyuch.path remlab-guard.service remlab-guard.timer\n'
                 '    (root) NOPASSWD: /usr/bin/journalctl -u remlab-guard-bot.service -u remlab-guard.service --no-pager\n')


@pytest.mark.parametrize('pravilo', [
    '(root) NOPASSWD:',                                                          # правило без команд
    '(root) UNKNOWN_FORMAT',                                                     # неизвестная команда
    '(root) /usr/bin/python3.12',                                                # версия интерпретатора
    '(root) /usr/bin/chmod',
    '(root) /usr/bin/chown',
    '(root) /usr/bin/systemctl edit remlab-guard-bot.service',
    '(root) /usr/bin/install /some/file /opt/remlab-guard/klyuch_bot.py',
    '(root) /usr/bin/journalctl',
    '(root) /usr/bin/journalctl -u remlab-guard-bot.service',                   # без --no-pager — не из перечня
    '(root) /usr/bin/systemctl status remlab-guard-bot.service remlab-guard-klyuch.path remlab-guard.service remlab-guard.timer',  # без --no-pager: less под root (Codex r8)
    '(root) SETENV: /usr/bin/systemctl restart remlab-guard-bot.service remlab-guard-klyuch.path remlab-guard.service remlab-guard.timer',
    '(root) NOPASSWD: SETENV: /usr/bin/journalctl -u remlab-guard-bot.service -u remlab-guard.service --no-pager',
    '(root) WHATEVER: /usr/bin/journalctl -u remlab-guard-bot.service -u remlab-guard.service --no-pager',  # неизвестный тег
    '(root) NOPASSWD: /usr/bin/journalctl -u remlab-guard-bot.service -u remlab-guard.service --no-pager, NOPASSWD:',  # пустая часть составного
])
def test_sudo_vne_utverzhdyonnogo_perechnya_ne_zakryto(pravilo):
    """Codex r7 [критично] №3: закрыто — только если КАЖДАЯ команда из утверждённого перечня; пустое правило и незнакомое — не «закрыто»."""
    n, neyasno = PD.razobrat_sudo(SUDO_PERECHEN + '    ' + pravilo + '\n', 0)
    assert n or neyasno, pravilo
    assert PD.razobrat_sudo(SUDO_PERECHEN, 0) == ([], [])


@pytest.mark.parametrize('pravilo', [
    '(root) NOPASSWD:',                                                                               # правило без команд
    '(root) NOPASSWD: /usr/bin/journalctl -u remlab-guard-bot.service -u remlab-guard.service --no-pager, NOPASSWD:',  # пустая часть составного
    '(root) NOPASSWD: /usr/bin/journalctl -u remlab-guard-bot.service -u remlab-guard.service --no-pager, (root',  # оборванный кусок
])
def test_sudo_pustaya_ili_nerazobrannaya_chast_eto_neyasno(pravilo):
    """Codex r8: пустая или неразобранная часть правила — «неясно» (код 2), а не молча пропущена и не «нарушение по случайной причине»."""
    n, neyasno = PD.razobrat_sudo(SUDO_PERECHEN + '    ' + pravilo + '\n', 0)
    assert neyasno and any('пустая или не разобранная' in x or 'не удалось разобрать' in x for x in neyasno), (n, neyasno)


def test_sudo_smeshannyj_vyvod_ne_zakryt():
    """Нормальное правило + непонятное продолжение — не «закрыто» (Codex r7 [критично] №3)."""
    tekst = SUDO_PERECHEN + 'sudo: unable to resolve host x\n    (root) NOPASSWD: ALL\n'
    n, neyasno = PD.razobrat_sudo(tekst, 0)
    assert n and neyasno
    n, neyasno = PD.razobrat_sudo(SUDO_PERECHEN + 'какое-то продолжение\n', 0)
    assert not n and neyasno


def test_sudo_net_sudo_vmeste_s_pravilami_ne_zakryt():
    """«may not run sudo» где-то в тексте не отменяет список правил рядом."""
    tekst = 'User dir may run the following commands on host:\n    (root) NOPASSWD: ALL\nuser2 may not run sudo\n'
    n, _ = PD.razobrat_sudo(tekst, 0)
    assert n


@pytest.mark.parametrize('tekst', [
    'Sorry, user dir may not run sudo on host.\n    (root) NOPASSWD: ALL\n',                    # отрицание + правила без заголовка (Codex r8)
    'Sorry, user dir may not run sudo on host.\nsudo: unable to resolve host x\n',
    'Sorry, user dir may not run sudo on host.\n(ALL : ALL) ALL\n',
])
def test_sudo_otricanie_s_primesyu_ne_zakryto(tekst):
    n, neyasno = PD.razobrat_sudo(tekst, 1)
    assert n or neyasno


def test_sudo_chistyj_otkaz_zakryt_tolko_s_kodom_otkaza():
    assert PD.razobrat_sudo('Sorry, user dir may not run sudo on host.\n', 1) == ([], [])
    assert PD.razobrat_sudo('User dir is not allowed to run sudo on host.', None) == ([], [])
    n, neyasno = PD.razobrat_sudo('Sorry, user dir may not run sudo on host.\n', 0)  # такой текст при коде 0 — не наш случай
    assert n or neyasno


def test_sudo_perechen_instrukcii_sovpadaet_so_skriptom():
    ust = open(os.path.join(KORNI, 'infra', 'azure-guard', 'sudo-ustanovka.md'), encoding='utf-8').read()
    for komanda in PD.RAZRESHENO:
        assert komanda in ust, komanda
    v_instrukcii = {s.strip() for s in ust.splitlines() if s.startswith('/usr/bin/systemctl ') or s.startswith('/usr/bin/journalctl ')}
    assert v_instrukcii == set(PD.RAZRESHENO)  # ровно три строки, четвёртой в инструкции нет (Codex r8)
    assert all('--no-pager' in k for k in PD.RAZRESHENO if ' status ' in k or 'journalctl' in k)


def test_instrukciya_porogi_i_tajmer_v_bloke_1_proba_cherez_i_i(tmp_path):
    """Круг 9: без porogi.json сторож не стартует, без enable таймера молчит; после блока 3 директор их уже не сделает — значит, они в блоке 1,
    цепочкой `&&` (упавший шаг останавливает следующие); в блоке 2 включение бота идёт только после успешной пробы."""
    ust = open(os.path.join(KORNI, 'infra', 'azure-guard', 'sudo-ustanovka.md'), encoding='utf-8').read()
    blok1 = ust.split('## Блок 1', 1)[1].split('## Блок 3', 1)[0]
    blok2 = ust.split('## Блок 2', 1)[1].split('## ❓', 1)[0]
    shagi = ['/etc/remlab-guard.d/porogi.json', '&& systemd-analyze verify', '&& sudo systemctl start remlab-guard.service',
             '&& sudo systemctl enable --now remlab-guard.timer']
    mesta = [blok1.find(s) for s in shagi]
    assert all(m > 0 for m in mesta) and mesta == sorted(mesta), mesta
    assert 'enable --now remlab-guard.timer' not in blok2
    assert re.search(r'klyuch_bot\.py --proba \\\n\s*&& sudo systemctl enable --now remlab-guard-klyuch\.path remlab-guard-bot\.service', blok2)
    assert 'GUARD_CLIENT_ID' in blok2


def test_sudo_all_otkryvaet_dostup():
    n, neyasno = PD.razobrat_sudo(SUDO_VSE, 0)
    assert n and 'БЕЗ ОГРАНИЧЕНИЙ' in n[0] and neyasno == []


def test_sudo_perechen_zakryt():
    assert PD.razobrat_sudo(SUDO_PERECHEN, 0) == ([], [])


GOLOVA = 'User dir may run the following commands on host:\n    '


@pytest.mark.parametrize('stroka, chto', [
    ('(root) NOPASSWD: /usr/bin/cat /etc/remlab-guard/bot.token', 'папкой сторожа'),
    ('(root) NOPASSWD: /usr/bin/cat *', 'с любыми аргументами'),
    ('(root) NOPASSWD: /bin/bash', 'с любыми аргументами'),
    ('(root) NOPASSWD: /usr/bin/python3', 'с любыми аргументами'),
    ('(remlab-guard) NOPASSWD: /usr/bin/id', 'от имени remlab-guard'),
    ('(root, remlab-guard) NOPASSWD: /usr/bin/id', 'от имени remlab-guard'),
    ('(root) NOPASSWD: /usr/bin/ls /var/lib/remlab-guard', 'папкой сторожа'),
    ('(ALL) /usr/bin/*', 'шаблон'),  # Codex r6 §3.3 №3
    ('(ALL) /opt/tools/', 'шаблон'),
    ('(root) NOPASSWD: /usr/bin/ls, NOEXEC: /usr/bin/cat', 'теги полномочий'),  # второй тег в середине строки
    ('(root) NOPASSWD: /usr/bin/ls, (remlab-guard) /usr/bin/id', 'от имени remlab-guard'),  # два (кем) в одной строке
    ('(root) SETENV: /bin/bash', 'теги полномочий'),
    ('(root) NOPASSWD: /usr/bin/docker', 'с любыми аргументами'),
])
def test_sudo_opasnye_stroki(stroka, chto):
    n, neyasno = PD.razobrat_sudo(GOLOVA + stroka + '\n', 0)
    assert n and any(chto in x for x in n), n


def test_sudo_pervaya_stroka_bez_otstupa_ne_teryaetsya():
    """Codex r6 §3.3 №1: `strip()` съедал отступ первой строки — одиночное «(ALL) ALL» не узнавалось."""
    n, _ = PD.razobrat_sudo('User dir may run the following commands on host:\n(ALL) ALL', 0)
    assert n and 'БЕЗ ОГРАНИЧЕНИЙ' in n[0]


@pytest.mark.parametrize('tekst, kod', [
    ('', 0), ('sudo: a password is required', 1), ('sudo: нужен пароль', 1), ('sudo: ошибка политики sudoers', 1),
    ('User dir may run the following commands on host:\n', 0),  # заголовок без правил
    ('что-то непонятное, но не ошибка', 0),
    (GOLOVA + '(root) NOPASSWD: /usr/bin/ls\n', 1),  # правила есть, но код возврата не 0
])
def test_sudo_nepoznannoe_ne_schitaetsya_zakrytym(tekst, kod):
    """Codex r6 §3.3 №2: нераспознанный вывод — «проверка не завершена», не «закрыто»."""
    n, neyasno = PD.razobrat_sudo(tekst, kod)
    assert n == [] and neyasno, (tekst, neyasno)


def test_sudo_zapreshchyon_vovse_zakryt():
    assert PD.razobrat_sudo('Sorry, user dir may not run sudo on host.', 1) == ([], [])


def test_main_tri_ishoda(monkeypatch, capsys):
    monkeypatch.setattr(PD, 'proverit_puti', lambda: [])
    monkeypatch.setattr(PD, 'spisok_sudo', lambda: ('Sorry, user dir may not run sudo on host.', 1))
    assert PD.main() == 0 and 'закрыто' in capsys.readouterr().out
    monkeypatch.setattr(PD, 'spisok_sudo', lambda: ('sudo: a password is required', 1))
    assert PD.main() == 2 and 'НЕ ЗАВЕРШЕНА' in capsys.readouterr().out
    monkeypatch.setattr(PD, 'spisok_sudo', lambda: (SUDO_VSE, 0))
    assert PD.main() == 1 and 'НЕ ЗАКРЫТ' in capsys.readouterr().out
    monkeypatch.setattr(PD, 'proverit_puti', lambda: ['ОТКРЫТО на чтение: x'])
    monkeypatch.setattr(PD, 'spisok_sudo', lambda: ('Sorry, user dir may not run sudo on host.', 1))
    assert PD.main() == 1


def test_sudo_vyvod_ne_pechataet_argumenty():
    n, _ = PD.razobrat_sudo(GOLOVA + '(root) NOPASSWD: /usr/bin/cat /etc/remlab-guard/bot.token\n', 0)
    assert 'bot.token' not in ' '.join(n) and 'cat' in ' '.join(n)


def test_instrukciya_ustanovki_ne_pokazyvaet_sekrety_i_ostanavlivaetsya():
    ust = open(os.path.join(KORNI, 'infra', 'azure-guard', 'sudo-ustanovka.md'), encoding='utf-8').read()
    kod = '\n'.join(re.findall(r'```bash\n(.*?)```', ust, re.S))
    for plohoe in ('cat /etc/remlab-guard', 'cat /var/lib/remlab-guard', 'cp /etc/remlab-guard', '/tmp/x', 'sudo cat /etc/remlab-guard',
                   'install -o remlab-guard -g remlab-guard -m 400 /home/pakar'):
        assert plohoe not in kod, plohoe
    assert '; break' not in kod and 'break; }' not in kod  # `break` останавливал только цикл — установка шла дальше
    stop = [s for s in kod.splitlines() if '— СТОП' in s and not s.lstrip().startswith('#')]
    assert len(stop) == 3 and all('exit 1' in s for s in stop), stop  # каждая из трёх ошибок установки останавливает ВСЁ
    assert '&& sudo systemctl daemon-reload' in kod
    assert 'read -rs' in kod and 'proverka_dostupa.py' in kod and 'set -o pipefail' in kod
    assert '[ -n "$S" ] && python3 -I -c "$S"' in kod and 'PIPESTATUS' not in kod  # пустой git show не даёт ложный код 0 (Codex r7)
    # порядок (Codex r6, критично): раскладка → директор теряет доступ → ТОЛЬКО ПОТОМ токен и запуск
    i1, i3, i2 = (ust.index(h) for h in ('## Блок 1 —', '## Блок 3 —', '## Блок 2 —'))
    assert i1 < i3 < i2 and ust.index('read -rs') > i3 and ust.index('systemctl enable --now remlab-guard-klyuch.path') > i3  # бот и ключ — после блока 3; таймер пробного сторожа — до него (круг 9)
    assert 'код 2' in ust and 'ПРОВЕРКА НЕ ЗАВЕРШЕНА' in ust and 'Права установки в перечень НЕ' in ust
    assert 'Блок 3 — директор теряет доступ' in ust and 'GUARD_CLIENT_ID' in ust


def test_yunit_bota_zakryt_ot_pakar_i_doma():
    yun = open(os.path.join(KORNI, 'infra', 'azure-guard', 'remlab-guard-bot.service'), encoding='utf-8').read()
    strok = {s.strip() for s in yun.splitlines()}
    assert {'User=remlab-guard', 'ProtectHome=yes', 'PrivateTmp=yes', 'NoNewPrivileges=yes', 'ProtectSystem=strict',
            'ReadWritePaths=/etc/remlab-guard /var/lib/remlab-guard -/etc/remlab-guard-porogi'} <= strok
    assert '/home/pakar' not in ''.join(s for s in yun.splitlines() if not s.startswith('#'))


def test_5xx_na_zapisi_ne_net_a_neizvestno(tmp_path):
    """Codex r5: 5xx на записи — Azure мог принять; пометка «не сделано» была бы ложью."""
    mir = Mir()
    az = B.Azure(TEN, CLI, SEKRET, lambda method, url, headers=None, body=None, timeout=60:
                 (200, {'access_token': jwt('t', SP_ISX)}) if url.startswith(B.LOGIN) else (503, {}), lambda s: None)
    az.zapros('DELETE', B.ARM, f'{G}/providers/Microsoft.Authorization/roleAssignments/x?api-version=2022-04-01')
    assert az.zapisi[-1]['itog'] == '?'


# ── приём ключа ───────────────────────────────────────────────────────────────────────────────────────────────────
def test_prinyat_uzkij_v_fajle_isxodnogo_net(tmp_path):
    mir = Mir()
    log = tmp_path / 'bot.log'
    b, kf = bot(tmp_path, mir, log)
    b.obrabotat(upd(JSON_KLYUCH))
    assert mir.tg[0] == ('deleteMessage', {'chat_id': B.VLADELEC, 'message_id': 7})  # удаление — первым делом
    assert otvety(mir)[-1].startswith('✅ Принят, работает')
    assert stat.S_IMODE(os.stat(kf).st_mode) == 0o600
    t = kf.read_text()
    assert f'AZURE_CLIENT_SECRET={NOVYJ}\n' in t and 'AZURE_CLIENT_ID=app-uz\n' in t and f'AZURE_SUBSCRIPTION_ID={SUB}' in t
    assert SEKRET not in t and CLI not in t  # исходный ключ не сохранён
    assert 'AZURE_KEY_EXPIRES=2027-12-23' in t
    assert not os.path.exists(str(kf) + '.tmp')
    for s in (SEKRET, NOVYJ, TOKEN):  # нигде наружу: ни в ответах, ни в журнале
        assert s not in vse_baity(mir, tmp_path)


def test_roli_uzkogo_tolko_nashi(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    rol = [json.loads(bd) for m, u, bd in mir.vyzovy if '/roleDefinitions/' in u and m == 'PUT'][0]
    deistviya = rol['properties']['permissions'][0]['actions']
    assert rol['properties']['assignableScopes'] == [f'/subscriptions/{SUB}/resourceGroups/RemLab']
    assert not any('*' in a for a in deistviya)
    assert [a for a in deistviya if a.endswith('/write')] == ['Microsoft.Storage/storageAccounts/write']   # единственная запись: закрыть доступ хранилища при потолке (❓57, 25.12)
    # раздел прав (Microsoft.Authorization): чтение + снятие роли; снятие — только с условием (test_uslovie_*), выдать роль ключ не может
    assert {a for a in deistviya if a.lower().startswith('microsoft.authorization/')} == {
        'Microsoft.Authorization/roleAssignments/read', 'Microsoft.Authorization/roleAssignments/delete'}
    assert 'Microsoft.Compute/virtualMachines/deallocate/action' in deistviya
    nazn = [u.split('/providers/')[0] for m, u, _ in mir.vyzovy if '/roleAssignments/' in u and m == 'PUT']
    assert sorted(nazn) == sorted([f'{B.ARM}/subscriptions/{SUB}/resourceGroups/RemLab'] + [f'{B.ARM}/subscriptions/{SUB}'] * 2)
    # проверка узким ключом — только чтение (GET и запрос расходов)
    uz = [(m, u) for m, u, oid in mir.kto_vyzov if u.startswith(B.ARM) and oid == SP_UZ]
    assert uz and all(m == 'GET' or u.split('?')[0].endswith('Microsoft.CostManagement/query') for m, u in uz)


def test_rashody_na_gruppe_esli_net_prav_na_podpisku(tmp_path):
    mir = Mir(sub_cost=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'группы RemLab' in otvety(mir)[-1] and kf.exists()


def test_stroki_azure_tozhe(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(f'AZURE_TENANT_ID={TEN}\nAZURE_CLIENT_ID={CLI}\nexport AZURE_CLIENT_SECRET="{SEKRET}"\nAZURE_SUBSCRIPTION_ID={SUB}'))
    assert otvety(mir)[-1].startswith('✅') and kf.exists()


@pytest.mark.parametrize('prava,slova', [
    (dict(graph=False), 'Application.ReadWrite.OwnedBy'),
    (dict(arm_roli=False), 'User Access Administrator'),
    (dict(vidit_gruppu=False), 'нет группы ресурсов «RemLab»'),
    (dict(sekret_ok=False), 'секрет не подошёл'),
    (dict(podpiski=[SUB, '44444444-4444-4444-4444-444444444444']), 'несколько подписок'),
    (dict(uzkij_chitaet=False), 'узкий ключ не видит группу'),
    (dict(lishnyaya_rol=True), 'лишние роли'),
])
def test_ne_podoshel_chestno_i_nichego_ne_sohraneno(tmp_path, prava, slova):
    mir = Mir(**prava)
    log = tmp_path / 'bot.log'
    b, kf = bot(tmp_path, mir, log)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert o.startswith('❗ Не подошёл: ') and slova in o and 'у сторожа ничего не сохранено' in o.lower()
    assert ('ничего не менял' in o) is (vse_zapisi(mir) == [])  # честно: менял ли что-то в Azure
    assert not kf.exists()
    assert mir.tg[0][0] == 'deleteMessage'
    for s in (SEKRET, NOVYJ, TOKEN):
        assert s not in vse_baity(mir, tmp_path)
    if prava.get('uzkij_chitaet') is False or prava.get('lishnyaya_rol') or prava.get('arm_roli') is False:
        assert mir.otozvany == ['nov-1']  # новый секрет не сохранён → отозван
    assert b._sekrety == [TOKEN]  # секреты операции — из памяти бота


@pytest.mark.parametrize('tekst,slova', [
    ('{"appId": "' + CLI + '", "password": "x"', 'JSON не читается'),
    (json.dumps({'appId': CLI, 'password': SEKRET}), 'нет tenant'),
    (json.dumps({'appId': 'ne-guid', 'password': SEKRET, 'tenant': TEN}), 'нет appId'),
    (json.dumps({'appId': CLI, 'password': 'korotko', 'tenant': TEN}), 'нет секрета'),
])
def test_format(tmp_path, tekst, slova):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(tekst))
    assert mir.tg[0][0] == 'deleteMessage'  # похоже на ключ — удалено даже при плохом формате
    assert slova in otvety(mir)[-1] and not kf.exists()
    assert not any(u.startswith(B.LOGIN) for _, u, _ in mir.vyzovy)  # в Azure не ходили


@pytest.mark.parametrize('prava', [dict(delete_ok=False), dict(delete_isklyuchenie=True)])
def test_ne_udalilos_klyuch_ne_prinimaem(tmp_path, prava):
    mir = Mir(**prava)  # Telegram не удалил сообщение (или сеть оборвалась) — ключ остался в чате: не принимаем (Codex r3 §4)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'ключ НЕ принимаю' in o and 'Удалите сообщение' in o and not kf.exists()
    assert not any(u.startswith((B.LOGIN, B.ARM, B.GRAPH)) for _, u, _ in mir.vyzovy)  # в Azure не ходили


def test_prilozhenie_s_takim_imenem_ne_nashe_ne_trogaem(tmp_path):
    """Codex r8 [критично]: приложение найдено только по имени (прежнего ключа с его ID нет) — бот его не создавал, паролей и ролей не трогает."""
    mir = Mir(app_est=True)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'которое бот не создавал' in o and not kf.exists()
    assert not vse_zapisi(mir) and not [1 for m, u, _ in mir.vyzovy if m in ('POST', 'PATCH') and u.startswith(B.GRAPH)], mir.vyzovy
    assert mir.otozvany == []


def test_zakreplyonnoe_prilozhenie_v_fajle_ne_prezhnij_klyuch(tmp_path):
    """Круг 9: после пути (а) в файле ключа лежит ID закреплённого приложения владельца — как «прежнее своё» оно не берётся
    (иначе бот добавил бы ему пароль и отозвал все прочие, включая вставленный владельцем)."""
    mir = Mir(app_est=True)
    b, kf = bot(tmp_path, mir)
    kf.write_text(f'AZURE_TENANT_ID={TEN}\nAZURE_CLIENT_ID={CLI}\nAZURE_CLIENT_SECRET={NOVYJ}\nAZURE_SUBSCRIPTION_ID={SUB}\nAZURE_KEY_OPID=op-test-1\n')
    os.chmod(kf, 0o600)
    b.obrabotat(upd(JSON_KLYUCH))
    assert not [1 for m, u, _ in mir.vyzovy if f"appId='{CLI}'" in u], mir.vyzovy  # закреплённое приложение даже не запрашивается как «своё»
    assert mir.otozvany == [] and not vse_zapisi(mir)
    assert 'которое бот не создавал' in otvety(mir)[-1]


def test_prezhnij_klyuch_chuzhogo_imeni_ne_trogaem(tmp_path):
    """Круг 9: найденное по ID из файла приложение с другим именем — не «remlab-guard-auto»: ничего не меняем."""
    mir = Mir(app_est=True, app_imya='Moe-prilozhenie')
    b, kf = bot(tmp_path, mir)
    kluch_u_storozha(kf)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'не «remlab-guard-auto»' in otvety(mir)[-1] and mir.otozvany == [] and not vse_zapisi(mir)


@pytest.mark.parametrize('sekret', ['AbcdefghijKLMNOPQRST', 'abcdefghijklmnopqrstuvwxyzabcd', '12345678901234567890'])
def test_sekret_bez_cifry_i_tilda_ne_prinimaetsya_potomu_chto_ne_udalitsya(tmp_path, sekret):
    """Круг 9: бот принимает как секрет только то, что детектор удалил бы в пересланном виде (20–31 знак из одних букв/цифр — нет)."""
    assert not B.pohozh_na_sekret_v_tekste(sekret) and not B.Bot.golyj_sekret(sekret)
    with pytest.raises(B.Otkaz):
        B.razobrat(f'tenant={TEN}\nappId={CLI}\npassword={sekret}')


def test_sekret_prinyatyj_botom_vsegda_udalyaetsya_v_peresylke(tmp_path):
    """Свойство: всё, что принимает razobrat/golyj_sekret как секрет, детектор удаляет в любом окружении."""
    for s in (SEKRET, SEKRET20, 'a1' * 10, 'Zz~' + 'q' * 17, 'x' * 32, 'y' * 128):
        assert B.razobrat(f'tenant={TEN}\nappId={CLI}\npassword={s}')['secret'] == s
        for okruzhenie in ('{}', '/klyuch {}', 'вот: {}', 'Value: "{}"', '{} спасибо'):
            assert B.pohozh_na_sekret_v_tekste(okruzhenie.format(s)), (s, okruzhenie)


def test_proba_bez_guard_client_id_govorit_ob_etom(tmp_path, monkeypatch, capsys):
    p = tmp_path / 'klyuch'
    p.mkdir()
    os.chmod(p, 0o700)
    tok = tmp_path / 'bot.token'
    tok.write_text('x')
    os.chmod(tok, 0o600)
    st = tmp_path / 'state'
    st.mkdir()
    os.chmod(st, 0o700)
    monkeypatch.setattr(B, 'TOKEN_FILE', str(tok))
    monkeypatch.setattr(B, 'KLYUCH_FILE', str(p / 'guard.env'))
    monkeypatch.setattr(B, 'STATE_DIR', str(st))
    monkeypatch.setattr(B, 'KORNEVOJ_UID', os.getuid())
    monkeypatch.setattr(B, 'KONTROLLER_FILE', str(kontroller_fajl(tmp_path, klient=None)))
    assert B.main(['--proba']) == 1 and 'нет GUARD_CLIENT_ID' in capsys.readouterr().out
    monkeypatch.setattr(B, 'KONTROLLER_FILE', str(kontroller_fajl(tmp_path, klient='ne-guid')))
    assert B.main(['--proba']) == 1 and 'нет GUARD_CLIENT_ID' in capsys.readouterr().out


SUDO_DEFAULTS_OK = 'Matching Defaults entries for dir on h:\n    env_reset, mail_badpass, secure_path="/usr/local/sbin:/usr/bin", use_pty\n\n'
SUDO_PRAVILO = 'User dir may run the following commands on h:\n    (root) NOPASSWD: ' + sorted(PD.RAZRESHENO)[0] + '\n'


@pytest.mark.parametrize('defaults', [
    'Matching Defaults entries for dir on h:\n    env_reset, setenv, use_pty\n\n',
    'Matching Defaults entries for dir on h:\n    env_reset, !env_reset\n\n',
    'Matching Defaults entries for dir on h:\n    env_keep+="LD_PRELOAD HOME", use_pty\n\n',
    'Matching Defaults entries for dir on h:\n    env_check+=LD_LIBRARY_PATH\n\n',
    'Matching Defaults entries for dir on h:\n    env_reset, !env_delete\n\n',
    'Matching Defaults entries for dir on h:\n    env_reset, env_delete-=LD_PRELOAD\n\n',
    'Matching Defaults entries for dir on h:\n    env_keep=*\n\n',
    'Matching Defaults entries for dir on h:\n    env_reset\n\nRunas and Command-specific defaults for dir:\n    Defaults!/usr/bin/systemctl setenv\n\n',
    'Matching Defaults entries for dir on h:\n    env_reset\n\nRunas and Command-specific defaults for dir:\n    Defaults:dir !env_reset\n\n',
])
def test_sudo_defaults_opasnye_zapisi_eto_narushenie(defaults):
    narusheniya, neyasno = PD.razobrat_sudo(defaults + SUDO_PRAVILO, 0)
    assert any('Defaults' in n for n in narusheniya), (defaults, narusheniya, neyasno)


def test_sudo_defaults_obychnye_zapisi_ne_meshayut():
    assert PD.razobrat_sudo(SUDO_DEFAULTS_OK + SUDO_PRAVILO, 0) == ([], [])
    ok2 = 'Matching Defaults entries for dir on h:\n    env_reset, !lecture, passwd_tries=3, badpass_message="Nope, try again", timestamp_timeout=0\n\n'
    assert PD.razobrat_sudo(ok2 + SUDO_PRAVILO, 0) == ([], [])


def test_sudo_defaults_neponyatnaya_zapis_eto_neyasno():
    d = 'Matching Defaults entries for dir on h:\n    env_reset, ??? , use_pty\n\n'
    narusheniya, neyasno = PD.razobrat_sudo(d + SUDO_PRAVILO, 0)
    assert narusheniya == [] and any('Defaults' in n for n in neyasno)


def test_povtor_zamenyaet_i_otzyvaet_staryj(tmp_path):
    mir = Mir(app_est=True)
    b, kf = bot(tmp_path, mir)
    kluch_u_storozha(kf)  # повторная вставка: прежний ключ сторожа с ID приложения (его создал бот) уже лежит в файле
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅')
    assert mir.otozvany == ['star-1']  # прежний секрет сторожа — отозван после записи нового
    assert not [u for m, u, _ in mir.vyzovy if u.split('?')[0].endswith('/applications') and m == 'POST']  # нового приложения нет


@pytest.mark.parametrize('isportit', ['755', 'ssylka', 'chuzhoj_tip'])
def test_papka_proveryaetsya_do_azure(tmp_path, isportit):
    """Файл ключа не запишется → в Azure даже не входим (Codex r3 [критично]: иначе роли сняты, а файла нет)."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    b, kf = bot(tmp_path, mir)
    if isportit == '755':
        os.chmod(kf.parent, 0o755)
    elif isportit == 'ssylka':
        os.symlink(tmp_path / 'kuda-to', kf)
    else:
        os.mkdir(kf)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'не сохраняю' in o and 'ничего не менял' in o
    assert not any(u.startswith((B.LOGIN, B.ARM, B.GRAPH)) for _, u, _ in mir.vyzovy)
    assert sorted(mir.roli_u(SP_ISX)) == sorted(NA_MESTE)


def test_obychnyj_tekst_ne_klyuch(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd('привет'))
    assert [m for m, _ in mir.tg] == ['sendMessage'] and 'Не понял' in otvety(mir)[0]


# ── статус, напоминание, файл ──────────────────────────────────────────────────────────────────────────────────────
def test_status_i_napominanie(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    assert 'Ключа у сторожа нет' in b.status()
    kf.write_text('AZURE_CLIENT_SECRET=x\nAZURE_KEY_EXPIRES=2027-01-03T12:00:00Z\n')
    assert '03.01.2027' in b.status() and '11 дн' in b.status()
    st = {}
    b.napominanie(st)
    b.napominanie(st)
    assert sum('кончится через 11 дней' in o for o in otvety(mir)) == 1 and knopki_dannye(mir) == ['klyuch']  # раз в сутки, кнопка — вставить данные


def test_chitat_pole_sekret_nelzya(tmp_path):
    with pytest.raises(ValueError):
        B.chitat_pole(str(tmp_path / 'x'), 'AZURE_CLIENT_SECRET')


def test_skryt():
    assert B.skryt(f'a {SEKRET} b', [SEKRET, '']) == 'a ••• b'


def test_tolko_stdlib_i_net_print_klyucha():
    src = open(B.__file__, encoding='utf-8').read()
    import ast
    mods = {n.names[0].name.split('.')[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import)}
    mods |= {n.module.split('.')[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom) and n.module}
    assert mods <= {'__future__', 'json', 'os', 're', 'stat', 'sys', 'time', 'urllib', 'uuid', 'datetime', 'chto_zapushcheno', 'base64', 'remlab_guard',
                    'contextlib', 'fcntl', 'secrets', 'threading', 'zoneinfo', 'copy', 'math', 'porogi', 'azure_storozh', 'servisy_ekran', 'trevogi_ekran',
                    'snimok_raskhoda', 'statistika_ekran'}
    assert 'print(' not in src.replace("print('проба: '", '')  # печать только в --proba, без ключей


def test_proba_bez_seti(tmp_path, monkeypatch, capsys):
    p = papka(tmp_path)
    tok = p / 'bot.token'
    tok.write_text('x')
    os.chmod(tok, 0o600)
    st = tmp_path / 'state'
    st.mkdir()
    os.chmod(st, 0o700)
    monkeypatch.setattr(B, 'TOKEN_FILE', str(tok))
    monkeypatch.setattr(B, 'KLYUCH_FILE', str(p / 'guard.env'))
    monkeypatch.setattr(B, 'STATE_DIR', str(st))
    kt = kontroller_fajl(tmp_path)
    monkeypatch.setattr(B, 'KONTROLLER_FILE', str(kt))
    monkeypatch.setattr(B, 'KORNEVOJ_UID', os.getuid())
    monkeypatch.setattr(B, 'http', lambda *a, **k: pytest.fail('сеть в --proba'))
    assert B.main(['--proba']) == 0 and 'всё закрыто' in capsys.readouterr().out
    os.chmod(kt, 0o666)
    assert B.main(['--proba']) == 1 and 'запись только у root' in capsys.readouterr().out
    os.chmod(kt, 0o644)
    os.chmod(tok, 0o644)
    assert B.main(['--proba']) == 1 and 'права' in capsys.readouterr().out


# ── юниты: бот под remlab-guard, границы службы (владелец TG 4624) ─────────────────────────────────────────────────
def unit(imya):
    d = {}
    for line in open(os.path.join(KORNI, 'infra', 'azure-guard', imya), encoding='utf-8'):
        line = line.strip()
        if line and not line.startswith(('#', '[')) and '=' in line:
            k, v = line.split('=', 1)
            d.setdefault(k, []).append(v)
    return d


def test_yunit_bota_granicy():
    u = unit('remlab-guard-bot.service')
    assert u['User'] == ['remlab-guard'] and u['Group'] == ['remlab-guard']
    for k, v in {'NoNewPrivileges': 'yes', 'ProtectSystem': 'strict', 'ProtectHome': 'yes', 'PrivateTmp': 'yes',
                 'PrivateDevices': 'yes', 'RestrictSUIDSGID': 'yes', 'UMask': '0077', 'CapabilityBoundingSet': ''}.items():
        assert u[k] == [v], k
    assert u['ReadWritePaths'] == ['/etc/remlab-guard /var/lib/remlab-guard -/etc/remlab-guard-porogi']  # писать — только своё
    assert u['ExecStart'] == ['/usr/bin/python3 -I -B /opt/remlab-guard/klyuch_bot.py']  # код из /opt (root), без сайта и venv
    env = dict(e.split('=', 1) for e in u['Environment'])
    assert env['GUARD_BOT_TOKEN'].startswith('/etc/remlab-guard/') and env['GUARD_ENV'].startswith('/etc/remlab-guard/')
    assert not any('/home/' in x for v in u.values() for x in v)


def test_yunit_storozha_bez_sekretov_i_s_pulsom():
    """Сторож (проба): oneshot по таймеру, под remlab-guard, без ключей, без сети; пульс там, где его ждут контроллер и бот."""
    s, t = unit('remlab-guard.service'), unit('remlab-guard.timer')
    assert s['Type'] == ['oneshot'] and s['User'] == ['remlab-guard'] and s['Group'] == ['remlab-guard']
    assert 'EnvironmentFile' not in s and 'Environment' not in s                       # проба: ни ключей, ни путей к ним
    assert s['PrivateNetwork'] == ['yes'] and s['RestrictAddressFamilies'] == ['AF_UNIX']  # в Azure не ходит
    assert s['ReadWritePaths'] == ['/var/lib/remlab-guard'] and s['ProtectSystem'] == ['strict'] and s['NoNewPrivileges'] == ['yes']
    assert not any('/etc/remlab-guard/' in x for v in s.values() for x in v)           # папка ключа и токена сторожу не нужна
    assert s['ExecStart'][0].startswith('/usr/bin/python3 -I -B /opt/remlab-guard/remlab_guard.py ')
    assert '--puls /run/remlab-guard/heartbeat' in s['ExecStart'][0] and s['RuntimeDirectory'] == ['remlab-guard']
    assert s['RuntimeDirectoryMode'] == ['0755'] and s['RuntimeDirectoryPreserve'] == ['yes']  # пульс читают контроллер и бот
    assert t['Unit'] == ['remlab-guard.service'] and t['OnUnitActiveSec'] == ['60s'] and 'OnUnitInactiveSec' not in t
    kont = open(os.path.join(KORNI, 'tools', 'azure', 'kontroller', 'kontroller.py'), encoding='utf-8').read()
    assert "PULS = '/run/remlab-guard/heartbeat'" in kont                             # контроллер ждёт пульс по этому пути
    env = dict(e.split('=', 1) for e in unit('remlab-guard-bot.service')['Environment'])
    assert env['GUARD_PULS'] == '/run/remlab-guard/heartbeat'                          # и бот читает тот же файл
    assert 'REZHIM = \'proba\'' in open(RG.__file__, encoding='utf-8').read()          # боевой режим этим юнитом не включается


def test_klyuch_vklyuchaet_storozha():
    p = unit('remlab-guard-klyuch.path')
    assert p['PathChanged'] == ['/etc/remlab-guard/guard.env'] and p['Unit'] == ['remlab-guard-klyuch.service']
    s = unit('remlab-guard-klyuch.service')
    assert s['ExecStart'] == ['/usr/bin/systemctl restart remlab-guard.service'] and s['Type'] == ['oneshot']
    assert B.KLYUCH_FILE == '/etc/remlab-guard/guard.env' and B.TOKEN_FILE == '/etc/remlab-guard/bot.token'


def test_spisok_sudo_proveryaet_permission_denied():
    t = open(os.path.join(KORNI, 'infra', 'azure-guard', 'sudo-ustanovka.md'), encoding='utf-8').read()
    # проверка закрытости — скриптом без чтения секретов (Codex r5): `cat` токена/ключа и копия в /tmp из инструкции убраны
    assert 'proverka_dostupa.py' in t and 'cat /etc/remlab-guard' not in t
    assert '-m 700 /etc/remlab-guard' in t and '-m 400' in t
    # файл id контроллера (Codex r3): тот же путь, что ждёт бот, и он — root, без записи для других
    assert f'-o root -g root -m 644 "$TMP/k.conf" {B.KONTROLLER_FILE}' in t and '/tmp/rg-kontroller' not in t  # временный файл — в своей папке, не в предсказуемом /tmp (Codex r4 №9)
    kod = '\n'.join(re.findall(r'```bash\n(.*?)```', t, re.S))
    assert '/dev/stdin' not in kod, 'sudo install из трубы на pakardev не работает («No such file or directory», директор 24.12): только временный файл'
    assert '/tmp/rg-' not in t and '> /tmp/' not in t  # код и юниты — тоже из git прямо в install, без /tmp (Codex r4-2 №5)
    for f in ('klyuch_bot.py', 'chto_zapushcheno.py', 'servisy_ekran.py', 'trevogi_ekran.py', 'porogi.py', 'remlab_guard.py', 'azure_storozh.py', 'remlab-guard-bot.service', 'remlab-guard-klyuch.path',
              'remlab-guard-klyuch.service', 'remlab-guard.service', 'remlab-guard.timer'):
        assert t.count(f':/') and re.search(rf':\S*/{re.escape(f)}', t), f
    assert 'все 12 файлов' in t and 'все 11 файлов' not in t and 'все 10 файлов' not in t and 'все 9 файлов' not in t and 'все 8 файлов' not in t and 'все 6 файлов' not in t
    assert 'sudo install -o root -g root -m 644 "$TMP/f" "${f#*:}"' in t and 'cat-file -e' in t and 'TMP=$(mktemp -d ~/remlab-scratch/ustanovka-XXXXXX)' in t
    assert f'-o root -g root -m 755 {os.path.dirname(B.KONTROLLER_FILE)}' in t and 'KONTROLLER_OBJECT_ID=' in t
    assert os.path.dirname(B.KONTROLLER_FILE) not in open(os.path.join(KORNI, 'infra', 'azure-guard', 'remlab-guard-bot.service')).read()
    # в /opt ставится каждый наш модуль, который бот импортирует (иначе служба падает при старте)
    import ast
    nashi = {n.names[0].name for n in ast.walk(ast.parse(open(B.__file__, encoding='utf-8').read())) if isinstance(n, ast.Import)} & {'chto_zapushcheno', 'remlab_guard', 'porogi', 'servisy_ekran', 'trevogi_ekran', 'azure_storozh'}
    for mod, papka_ in (('klyuch_bot', 'bot'), ('chto_zapushcheno', 'bot'), ('servisy_ekran', 'bot'), ('trevogi_ekran', 'bot'), ('azure_storozh', 'storozh'), ('remlab_guard', 'storozh'), ('porogi', 'kontroller')):
        assert mod in nashi | {'klyuch_bot'} and f'{papka_}/{mod}.py' in t, mod


# ── роль сторожа: один источник со сторожем, снятие — только Contributor у контроллера (директор 22.12, ❓9 ❓10) ──────
def test_prava_roli_iz_storozha():
    assert B.DEJSTVIYA is RG.ROL_DEJSTVIYA
    for deistvie, prava in RG.PRAVA_DEJSTVIJ.items():  # каждое действие сторожа — в роли
        assert set(prava) <= set(B.DEJSTVIYA), deistvie
    assert set(B.DEJSTVIYA) == set(RG.PRAVA_CHTENIYA) | {p for v in RG.PRAVA_DEJSTVIJ.values() for p in v}  # и ничего сверх
    # владелец 26.12 (TG 5924, 402): при денежной аварии машины только выключаем — прав удалять машины, наборы и диски у сторожа нет
    assert [a for a in B.DEJSTVIYA if a.lower().startswith('microsoft.compute/') and a.lower().endswith('/delete')] == []
    assert 'Microsoft.Compute/virtualMachines/deallocate/action' in B.DEJSTVIYA
    assert len(B.DEJSTVIYA) == len(set(B.DEJSTVIYA))
    # публичный IP — только видеть (директор 22.12): в разделе сети ни удаления, ни записи
    assert 'Microsoft.Network/publicIPAddresses/read' in B.DEJSTVIYA
    assert [a for a in B.DEJSTVIYA if a.lower().startswith('microsoft.network/')] == ['Microsoft.Network/publicIPAddresses/read']


def razreshit(uslovie, deistvie, rol, principal):
    """Как Azure читает наше условие (ABAC 2.0): действие не «снять роль» — без условия; «снять» — только если обе строки совпали."""
    m = re.fullmatch(r"\(\(!\(ActionMatches\{'([^']+)'\}\)\) OR \(@Resource\[Microsoft\.Authorization/roleAssignments:RoleDefinitionId\] "
                     r"ForAnyOfAnyValues:GuidEquals \{([0-9a-f-]{36})\} AND @Resource\[Microsoft\.Authorization/roleAssignments:PrincipalId\] "
                     r"ForAnyOfAnyValues:GuidEquals \{([0-9a-f-]{36})\}\)\)", uslovie)
    assert m, uslovie
    return deistvie != m.group(1) or (rol == m.group(2) and principal == m.group(3))


@pytest.mark.parametrize('deistvie,rol,principal,mozhno', [
    (B.SNYAT_ROL, B.CONTRIBUTOR, SP_KTL, True),            # то, ради чего право: Contributor у контроллера
    (B.SNYAT_ROL, B.CONTRIBUTOR, VLADELEC_OID, False),     # Contributor у владельца
    (B.SNYAT_ROL, OWNER, VLADELEC_OID, False),             # Owner владельца
    (B.SNYAT_ROL, B.UAA, SP_KTL, False),                   # другая роль контроллера
    (B.SNYAT_ROL, ROL_UZ, SP_ISX, False),                  # своя роль сторожа
    (B.SNYAT_ROL, B.CONTRIBUTOR, SP_UZ, False),            # Contributor у самого сторожа / чужого приложения
    ('Microsoft.Compute/virtualMachines/deallocate/action', B.CONTRIBUTOR, VLADELEC_OID, True),  # прочие права роли — как были
])
def test_uslovie_snimat_tolko_contributor_kontrollera(deistvie, rol, principal, mozhno):
    assert razreshit(B.uslovie_snyatiya(SP_KTL), deistvie, rol, principal) is mozhno


def test_uslovie_na_naznachenii_roli_storozha(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅')
    nazn = {u.split('/providers/')[0][len(B.ARM):] + '|' + json.loads(bd)['properties']['roleDefinitionId'].rsplit('/', 1)[1]: json.loads(bd)['properties']
            for m, u, bd in mir.vyzovy if '/roleAssignments/' in u and m == 'PUT'}
    svoya = nazn[f'{G}|{ROL_UZ}']
    assert svoya['condition'] == B.uslovie_snyatiya(SP_KTL) and svoya['conditionVersion'] == '2.0'
    assert all('condition' not in p for k, p in nazn.items() if not k.endswith(ROL_UZ))  # чтение — без условия, оно ему не нужно
    assert 'снять роль может только Contributor у «remlab-controller»' in otvety(mir)[-1]


def test_bez_usloviya_ne_sohranyaem(tmp_path):
    mir = Mir(bez_usloviya=True)  # Azure не сохранил условие → ключ мог бы снимать любые роли
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'нет условия' in otvety(mir)[-1] and not kf.exists() and mir.otozvany == ['nov-1']


# ── id контроллера — только из файла root (Codex r3 [критично]) ─────────────────────────────────────────────────────
@pytest.mark.parametrize('kak,slova', [
    ('net', 'нет файла с id'),
    ('pishet_gruppa', 'не закрыт'),
    ('drugoj_tenant', 'для другого каталога'),
    ('ne_guid', 'нет KONTROLLER_OBJECT_ID'),
])
def test_kontroller_iz_fajla_inache_ne_hodim_v_azure(tmp_path, kak, slova):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    kt = kontroller_fajl(tmp_path, rezhim=0o664 if kak == 'pishet_gruppa' else 0o644,
                         ten='44444444-4444-4444-4444-444444444444' if kak == 'drugoj_tenant' else TEN,
                         oid='kontroller' if kak == 'ne_guid' else SP_KTL)
    if kak == 'net':
        kt.unlink()
    b, kf = bot(tmp_path, mir, kfajl=kt)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert slova in o and 'ничего не менял' in o and not kf.exists()
    assert not any(u.startswith((B.LOGIN, B.ARM, B.GRAPH)) for _, u, _ in mir.vyzovy)


@pytest.mark.parametrize('isx,prava', [(NA_MESTE, dict(graph=False, admin=False)), ((), {})])
def test_kontroller_bez_contributor_otkaz_do_zapisi(tmp_path, isx, prava):
    """В файле id, у которого нет прямой Contributor на RemLab, — не тот контроллер: ни (а), ни (б) ничего не пишут."""
    mir = Mir(isx=isx, ktl_contributor=False, eshche_sp_contributor=True, **prava)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'нет прямой роли Contributor' in otvety(mir)[-1] and not kf.exists()
    assert vse_zapisi(mir) == []


def test_kontroller_ne_po_imeni_v_graph(tmp_path):
    """Graph отдаёт «remlab-controller»-самозванца — бот его не спрашивает: условие — на закреплённый id."""
    mir = Mir(eshche_sp_contributor=True)
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅')
    assert not [u for m, u, _ in mir.vyzovy if m == 'GET' and '/servicePrincipals?' in u]
    svoya = [r for r in mir.roli.values() if r['rol'] == ROL_UZ][0]
    assert svoya['uslovie'] == B.uslovie_snyatiya(SP_KTL)


# ── (а) ключ владельца remlab-guard — сузить на месте (директор 22.12, ❓8) ──────────────────────────────────────────
def test_na_meste_suzhaet_i_snimaet_shirokie(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    log = tmp_path / 'bot.log'
    b, kf = bot(tmp_path, mir, log)
    b.obrabotat(upd(STROKI_KLYUCH))
    o = otvety(mir)[-1]
    assert o.startswith('✅ Принят, работает. Ваш ключ «remlab-guard» я сузил: снял с него Contributor и User Access Administrator'), o
    assert '30.06.2027' in o
    assert mir.roli_u(SP_ISX) == sorted([(ROL_UZ, G), (B.COST_READER, S), (B.READER, G)])  # ровно: своя роль, чтение
    svoya = [r for r in mir.roli.values() if r['principal'] == SP_ISX and r['rol'] == ROL_UZ][0]
    assert svoya['uslovie'] == B.uslovie_snyatiya(SP_KTL)
    assert mir.roli_u(SP_KTL) == [(B.CONTRIBUTOR, G)] and mir.roli_u(VLADELEC_OID) == [(OWNER, S)]  # чужие роли не тронуты
    udal = [u for m, u in zapisi(mir) if m == 'DELETE']
    assert [u.split('/roleAssignments/')[1].split('?')[0] for u in udal] == [str(uuid.uuid5(uuid.NAMESPACE_DNS, 'isx-1')), str(uuid.uuid5(uuid.NAMESPACE_DNS, 'isx-2'))]  # Contributor, потом UAA — последним
    assert all(u.startswith(B.ARM + G + '/providers/') for u in udal)  # снимали только на группе
    t = kf.read_text()
    assert f'AZURE_CLIENT_ID={CLI}\n' in t and f'AZURE_CLIENT_SECRET={SEKRET}\n' in t and 'AZURE_KEY_EXPIRES=2027-06-30T23:59:59Z' in t
    assert 'AZURE_COST_SCOPE=subscription' in t and 'AZURE_READ_SCOPE=group' in t
    assert mir.otozvany == [] and not any(m == 'POST' and u.split('?')[0].endswith('/addPassword') for m, u, _ in mir.vyzovy)
    for s in (SEKRET, TOKEN):
        assert s not in vse_baity(mir, tmp_path)
    assert json.loads(log.read_text().strip().splitlines()[-1])['shag'] == 'na_meste'


def test_na_meste_povtor_nichego_ne_pishet(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅')
    do = len(zapisi(mir))
    kf.unlink()
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅') and len(zapisi(mir)) == do and kf.exists()  # уже узкий: записей в Azure нет, файл есть
    assert 'срок не известен' in b.status()  # без expires — честно


@pytest.mark.parametrize('isx,slova', [
    (NA_MESTE + [(OWNER, G)], 'роли кроме Contributor'),          # Owner — не наш ключ сторожа
    ([(B.CONTRIBUTOR, S), (B.UAA, G)], 'на всю подписку'),        # Contributor на подписке — с группы не снять
    ([(B.CONTRIBUTOR, G)], 'Application.ReadWrite.OwnedBy'),       # нет UAA — раздавать роли нечем; оба пути названы
])
def test_na_meste_otkaz_do_pervoj_zapisi(tmp_path, isx, slova):
    mir = Mir(isx=isx, graph=False, admin=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert o.startswith('❗ Не подошёл: ') and slova in o and not kf.exists()
    assert zapisi(mir) == []  # в Azure ничего не менял
    assert sorted(mir.roli_u(SP_ISX)) == sorted(isx)


def test_na_meste_ne_snyal_uaa_povtor_dodelyvaet(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, snyat_uaa=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'снять с ключа User Access Administrator не смог' in o and 'снято: Contributor' in o and 'ещё раз' in o and not kf.exists()
    assert 'ничего не менял' not in o and 'ответа не дождался' not in o  # 403 — ответ есть: UAA точно не снят (Codex r4 №4)
    # как вернуть — ровно то, что снято: Contributor; UAA на ключе и так остался (Codex r4 №5)
    assert 'Add role assignment → Contributor → Members: remlab-guard' in o and 'User Access Administrator → Members' not in o
    assert (B.UAA, G) in mir.roli_u(SP_ISX) and (B.CONTRIBUTOR, G) not in mir.roli_u(SP_ISX)
    mir.p['snyat_uaa'] = True
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅') and 'снял с него User Access Administrator' in otvety(mir)[-1] and kf.exists()
    assert mir.roli_u(SP_ISX) == sorted([(ROL_UZ, G), (B.COST_READER, S), (B.READER, G)])


def test_srok_iz_portala_formaty():
    assert B.razobrat_srok('30/06/2027') == B.razobrat_srok('2027-06-30') == B.razobrat_srok('30.06.2027')
    with pytest.raises(B.Otkaz):
        B.razobrat_srok('скоро')


# ── Codex r3 (22.12): всё проверяемое — до первой записи; новая роль перечитана до снятия широких ──────────────────────
def snyatiya(mir):
    return [u for m, u in zapisi(mir) if m == 'DELETE']


@pytest.mark.parametrize('prava,slova', [
    (dict(cherez_gruppu=True), 'через группу'),                          # UAA — у группы: снять = снять права всей группы
    (dict(graph_roli=['Directory.ReadWrite.All']), 'права в каталоге'),  # разрешение Graph осталось бы
    (dict(wids=['62e90394-69f5-4237-9190-012177145e10']), 'права в каталоге'),  # роль каталога (Global Administrator)
    (dict(podpiski=[SUB, '44444444-4444-4444-4444-444444444444']), 'другие подписки'),
])
def test_na_meste_vse_proverki_do_pervoj_zapisi(tmp_path, prava, slova):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, **prava)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(STROKI_KLYUCH + f'\nAZURE_SUBSCRIPTION_ID={SUB}'))
    o = otvety(mir)[-1]
    assert slova in o and 'ничего не менял' in o and not kf.exists(), o
    assert vse_zapisi(mir) == []
    assert sorted(mir.roli_u(SP_ISX)) == sorted(NA_MESTE)
    if prava.get('cherez_gruppu'):
        assert mir.roli_u(GRUPPA_OID) == [(B.UAA, G)]  # групповое назначение цело


def test_na_meste_vyshe_podpiski_skazano_kak_est(tmp_path):
    mir = Mir(isx=[(B.CONTRIBUTOR, G), (B.UAA, MG)], graph=False, admin=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'на группу управления' in otvety(mir)[-1] and vse_zapisi(mir) == []


def test_na_meste_rol_nizhe_podpiski_vne_remlab_vidna(tmp_path):
    """Contributor на чужой группе подписки: `assignedTo` на подписке её не покажет (он — «на области и выше»), `principalId eq` —
    покажет; без неё сузили бы RemLab, а широкое право на другой группе осталось бы (Codex r3 [важно])."""
    mir = Mir(isx=NA_MESTE + [(B.CONTRIBUTOR, f'{S}/resourceGroups/Drugaya')], graph=False, admin=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'на другую область' in otvety(mir)[-1] and vse_zapisi(mir) == [] and not kf.exists()


@pytest.mark.parametrize('staroe', [True, 'chuzhoe'])
def test_na_meste_409_bez_usloviya_ne_snimaem(tmp_path, staroe):
    """Роль сторожа уже была дана БЕЗ условия: PUT → 409 RoleAssignmentExists. Перечитка видит назначение без условия — широкие
    роли НЕ сняты (было: UAA снимался, а безусловное delete оставалось; Codex r3 [критично])."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, uzhe_bez_usloviya=staroe)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'нет условия' in o and 'широкие роли не снимал' in o and not kf.exists()
    assert snyatiya(mir) == [] and (B.UAA, G) in mir.roli_u(SP_ISX) and (B.CONTRIBUTOR, G) in mir.roli_u(SP_ISX)
    assert 'ваш ключ не трогал' in o


def test_409_drugoj_kod_ne_uspeh(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, konflikt409=True)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'роль сторожу не назначена (код Conflict)' in otvety(mir)[-1] and snyatiya(mir) == [] and not kf.exists()


def test_na_meste_rol_ne_ta_ne_snimaem(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, rol_isporchena=True)  # в Azure у роли оказалось лишнее право
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'не такая, как я записал' in otvety(mir)[-1] and snyatiya(mir) == [] and not kf.exists()


def test_na_meste_zhdyot_poka_rol_vidna_svezhim_vhodom(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, rol_zaderzhka=3)  # роль расходится: первые 3 чтения — 404
    b, kf = bot(tmp_path, mir)
    vhodov_do = []
    orig = B.Azure.svezhij

    def schet(self):
        vhodov_do.append(mir.vhodov)
        return orig(self)
    B.Azure.svezhij = schet
    try:
        b.obrabotat(upd(JSON_KLYUCH))
    finally:
        B.Azure.svezhij = orig
    assert otvety(mir)[-1].startswith('✅') and kf.exists()
    pervoe_snyatie = next(i for i, (m, u, _) in enumerate(mir.vyzovy) if m == 'DELETE')
    chteniya = [i for i, (m, u, _) in enumerate(mir.vyzovy) if m == 'GET' and '/roleDefinitions/' in u]
    assert len(chteniya) == 4 and max(chteniya) < pervoe_snyatie  # роль перечитана (4-й раз видна) — и только потом снятие
    assert len(vhodov_do) >= 4 and vhodov_do == sorted(vhodov_do) and mir.vhodov > vhodov_do[0]  # каждый раз новый вход


def test_na_meste_rol_tak_i_ne_vidna_ne_snimaem(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, rol_zaderzhka=10 ** 6)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'ещё не видна' in o and 'широкие роли не снимал' in o and snyatiya(mir) == [] and not kf.exists()


def test_na_meste_obryv_na_uaa_chestno_i_povtor_dopisyvaet(tmp_path):
    """Azure снял UAA, а ответ не пришёл: бот не говорит «ничего не сохранено» — говорит, что снято и что могло сняться."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, uaa_obryv=True)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'снято: Contributor' in o and 'на снятии User Access Administrator ответа не дождался' in o and 'НЕ записан' in o, o
    assert 'ничего не' not in o.replace('ничего не сохранено', '') and not kf.exists()
    # как вернуть — обе: Contributor снят, UAA мог сняться (Codex r4 №5: было — только UAA)
    assert 'Add role assignment → Contributor → Members: remlab-guard' in o and 'User Access Administrator → Members: remlab-guard' in o
    b.obrabotat(upd(JSON_KLYUCH))  # повтор: ключ уже узкий — проверка и запись, без записей в Azure
    assert otvety(mir)[-1].startswith('✅') and kf.exists()


def test_na_meste_kesh_rolej_posle_snyatiya_zhdyom(tmp_path):
    """Снятые роли ещё видны в списке (кэш Azure) — проверка узкого ключа ждёт, а не отказывает."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, kesh_udalennyh=5)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅') and kf.exists()


def test_na_meste_bez_kontrollera_v_uslovii_iz_fajla(tmp_path):
    """Повтор на суженном ключе: условие сверяется с ЗАКРЕПЛЁННЫМ id, а не с id из самой строки условия."""
    mir = Mir(isx=[(B.COST_READER, S)], graph=False, admin=False)
    chuzhoj = 'eeeeeeee-0000-4000-8000-00000000000e'
    mir.dobavit('svoya', SP_ISX, ROL_UZ, G, uslovie=B.uslovie_snyatiya(chuzhoj), versiya='2.0')
    mir.opredeleniya[ROL_UZ] = {'properties': {'permissions': [{'actions': list(B.DEJSTVIYA), 'notActions': []}], 'assignableScopes': [G]}}
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'нет условия' in otvety(mir)[-1] and not kf.exists() and vse_zapisi(mir) == []


def test_uspeh_ne_prevrashchaetsya_v_otkaz(tmp_path):
    """Ключ записан, а журнал упал — ответ всё равно «✅» (было: «Ничего не сохранено» после записи файла)."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)

    class Padayushchij(B.Zhurnal):
        def __call__(self, sobytie, **kw):
            if sobytie == 'prinyat':
                raise OSError('диск')
    b, kf = bot(tmp_path, mir)
    b.log = Padayushchij(None)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅') and kf.exists()


def test_otvet_ne_doshyol_povtor_i_zhurnal(tmp_path):
    mir = Mir(tg_send_ok=False)
    log = tmp_path / 'bot.log'
    b, _ = bot(tmp_path, mir, log)
    assert b.otvet('проверка') is False
    assert len(otvety(mir)) == 2 and 'tg_ne_otpravil' in log.read_text()


def test_sekrety_zabyty_posle_uspeha(tmp_path):
    for prava, tekst in ((dict(), JSON_KLYUCH), (dict(isx=NA_MESTE, graph=False, admin=False), STROKI_KLYUCH)):
        mir = Mir(**prava)
        d = tmp_path / str(len(prava))
        d.mkdir()
        b, kf = bot(d, mir)
        b.obrabotat(upd(tekst))
        assert otvety(mir)[-1].startswith('✅') and b._sekrety == [TOKEN]
        b.obrabotat(upd(B.KNOPKA_ZAPUSHCHENO))
        assert b._sekrety == [TOKEN]


def test_zamok_odin_bot(tmp_path):
    p = str(tmp_path / 'bot.lock')
    fd = B.zamok(p)
    try:
        with pytest.raises(B.Otkaz, match='уже запущен'):
            B.zamok(p)
    finally:
        os.close(fd)
    os.close(B.zamok(p))  # отпустили — снова берётся


def test_otmetka_vzyato_do_obrabotki(tmp_path):
    poryadok = []

    def net(method, url, headers=None, body=None, timeout=60):
        metod = url.rsplit('/', 1)[1]
        poryadok.append(metod)
        if metod == 'getUpdates':
            return 200, {'ok': True, 'result': [upd(JSON_KLYUCH) | {'update_id': 41}]}
        return 200, {'ok': False}  # deleteMessage не прошёл — ключ не принят, дальше не идём
    b = B.Bot(TOKEN, net=net, spat=lambda s: None, klyuch_file=str(papka(tmp_path) / 'guard.env'), gruppy=['RemLab'], sejchas=lambda: T0)
    st = {}
    b.opros(st, sohranit=lambda s: poryadok.append(f'sohranil {s["offset"]}'))
    assert poryadok[:3] == ['getUpdates', 'sohranil 42', 'deleteMessage']


def uzhe_suzhen(mir, uslovie_dlya=SP_KTL):
    mir.dobavit('svoya', SP_ISX, ROL_UZ, G, uslovie=B.uslovie_snyatiya(uslovie_dlya), versiya='2.0')
    mir.opredeleniya[ROL_UZ] = {'properties': {'permissions': [{'actions': list(B.DEJSTVIYA), 'notActions': []}],
                                               'assignableScopes': [G]}}


def test_uzhe_suzhen_rol_perechityvaetsya(tmp_path):
    """Повторная вставка суженного ключа: в Azure ничего не пишем, но роль сторожа перечитываем — подменённая (лишнее право) — отказ."""
    mir = Mir(isx=[(B.COST_READER, S)], graph=False, admin=False, rol_isporchena=True)
    uzhe_suzhen(mir)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'не такая, как я записал' in otvety(mir)[-1] and not kf.exists() and vse_zapisi(mir) == []


def test_uzhe_suzhen_povtor_prinimaet(tmp_path):
    mir = Mir(isx=[(B.COST_READER, S)], graph=False, admin=False)
    uzhe_suzhen(mir)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅') and kf.exists() and vse_zapisi(mir) == []


def test_na_meste_sam_proveryaet_kontroller():
    """(а) сама, без (б) перед ней, не пишет в Azure, если у закреплённого id нет Contributor (защита в глубину)."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, ktl_contributor=False)
    az = B.Azure(TEN, CLI, SEKRET, mir, lambda s: None)
    with pytest.raises(B.Otkaz, match='нет прямой роли Contributor'):
        B.suzit_na_meste(az, SUB, ['RemLab'], SP_KTL)
    assert vse_zapisi(mir) == [] and az.zapisi == []


# ── Codex r4 (22.12): права чтения ролей как в Azure, повтор чтения в ожидании, журнал стадии, точные тексты ──────────
SPISOK = '/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&$filter='


def test_poddelnyj_arm_proveryaet_pravo_chteniya():
    """Поддельный Azure как настоящий (Codex r4 №1): список ролей на области — только с roleAssignments/read на ней.
    У ключа (а) на подписке лишь Cost Management Reader: группы видит, а роли на подписке и чужой группе — нет."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    h = {'Authorization': 'Bearer ' + jwt('tok-isx', SP_ISX)}
    flt = urllib.parse.quote(f"principalId eq '{SP_ISX}'")
    assert mir('GET', B.ARM + S + SPISOK + flt, h)[0] == 403
    assert mir('GET', B.ARM + S + '/resourceGroups/Drugaya' + SPISOK + flt, h)[0] == 403
    st, d = mir('GET', B.ARM + G + SPISOK + flt, h)
    assert st == 200 and sorted(a['properties']['scope'] for a in d['value']) == sorted([G, G, S])  # на группе и выше
    st, d = mir('GET', f'{B.ARM}{S}/resourcegroups?api-version=2021-04-01', h)
    assert [g['name'] for g in d['value']] == ['RemLab', 'Drugaya']
    tolko = Mir(isx=[(B.CONTRIBUTOR, G)], graph=False, admin=False)  # без роли на подписке соседняя группа не видна
    st, d = tolko('GET', f'{B.ARM}{S}/resourcegroups?api-version=2021-04-01', h)
    assert [g['name'] for g in d['value']] == ['RemLab']


def test_na_meste_roli_po_gruppam_bez_chteniya_podpiski(tmp_path):
    """Codex r4 №1 [критично]: подписка роли не отдаёт (403) — бот читает их по группам подписки и сужает ключ."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(STROKI_KLYUCH))
    assert otvety(mir)[-1].startswith('✅') and kf.exists()
    spiski = [(u, st) for m, u, st in mir.statusy if m == 'GET' and '/roleAssignments?' in u]
    assert any(u.startswith(B.ARM + S + '/providers/') and st == 403 for u, st in spiski)  # подписка правда не отдала
    assert any(u.startswith(B.ARM + G + '/providers/') and 'principalId' in urllib.parse.unquote(u) and st == 200 for u, st in spiski)


@pytest.mark.parametrize('isx', [NA_MESTE, NA_MESTE + [(B.READER, S)]])
def test_na_meste_rol_cherez_gruppu_na_sosednej_gruppe(tmp_path, isx):
    """Codex r4 №6: Contributor через группу Entra на СОСЕДНЕЙ группе подписки — виден (`assignedTo` на каждой видимой группе),
    и когда роли подписки не читаются, и когда читаются (там `assignedTo` показывает только «на подписке и выше»)."""
    mir = Mir(isx=isx, graph=False, admin=False, cherez_gruppu=True, cherez_gruppu_na=f'{S}/resourceGroups/Drugaya',
              cherez_gruppu_rol=B.CONTRIBUTOR)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'через группу' in o and 'ничего не менял' in o and vse_zapisi(mir) == [] and not kf.exists(), o


def test_remlab_bez_chteniya_rolej_otkaz():
    """Группа RemLab, где роли не читаются, — отказ (код 403, в ожидании повторяется), без единой записи."""
    mir = Mir(isx=[(B.COST_READER, S)], graph=False, admin=False)
    az = B.Azure(TEN, CLI, SEKRET, mir, lambda s: None)
    with pytest.raises(B.NeVidnoRolej) as e:
        B.roli_vhoda(az, SUB, ['RemLab'], SP_ISX)
    assert e.value.kod == 403 and az.zapisi == []


@pytest.mark.parametrize('kod', [403, 429, 503, 'obryv'])
@pytest.mark.parametrize('kogda', ['snyatie', 'rol'])
def test_na_meste_chtenie_rolej_sboj_povtoryaetsya(tmp_path, kod, kogda):
    """Codex r4 №2: чтение ролей сбоит (права расходятся, перегрузка, обрыв) — ждём свежим входом, а не отказ: и в перечитке роли
    до снятия широких (`rol`), и в проверке узкого ключа после снятия UAA (`snyatie`; было: Azure уже сужен, а файла нет)."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, sboj_spiska_posle_snyatiya=4, sboj_kod=kod, sboj_s=kogda)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅') and kf.exists(), otvety(mir)[-1]
    assert mir.p['sboj_spiska_posle_snyatiya'] == 0  # сбои правда были


@pytest.mark.parametrize('isx', [NA_MESTE + [(B.READER, S), (B.CONTRIBUTOR, f'{S}/resourceGroups/Drugaya/providers/Microsoft.Compute/virtualMachines/vm1')],
                                 NA_MESTE + [(B.CONTRIBUTOR, f'{G}/providers/Microsoft.Compute/virtualMachines/vm1')],
                                 # вложенный ресурс (подсеть) — в списке ресурсов группы его нет: виден лишь `principalId eq` (подписка / группа)
                                 NA_MESTE + [(B.READER, S), (B.CONTRIBUTOR, f'{G}/providers/Microsoft.Network/virtualNetworks/v1/subnets/s1')],
                                 NA_MESTE + [(B.CONTRIBUTOR, f'{G}/providers/Microsoft.Network/virtualNetworks/v1/subnets/s1')]])
def test_na_meste_rol_na_resurse_vidna(tmp_path, isx):
    """Роль на отдельном ресурсе (ниже группы): видна `principalId eq` — на подписке (если её роли читаются) и на группе RemLab."""
    mir = Mir(isx=isx, graph=False, admin=False)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert 'на другую область' in otvety(mir)[-1] and vse_zapisi(mir) == [] and not kf.exists(), otvety(mir)[-1]


def test_remlab_net_v_spiske_grupp_otkaz():
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, gruppy_podpiski=['Drugaya'])
    az = B.Azure(TEN, CLI, SEKRET, mir, lambda s: None)
    with pytest.raises(B.NeVidnoRolej, match='RemLab'):
        B.roli_vhoda(az, SUB, ['RemLab'], SP_ISX)


def test_spisok_vse_stranicy():
    """Длинный список Azure отдаёт страницами (nextLink) — роль на второй странице не теряется."""
    vyzovy = []

    def net(method, url, headers=None, body=None, timeout=60):
        vyzovy.append(url)
        if url.startswith(B.LOGIN):
            return 200, {'access_token': jwt('tok', SP_ISX)}
        if 'stranica=2' in url:
            return 200, {'value': [{'id': 'b', 'properties': {'principalId': SP_ISX, 'scope': G}}]}
        return 200, {'value': [{'id': 'a', 'properties': {'principalId': SP_ISX, 'scope': S}}],
                     'nextLink': f'{B.ARM}{S}/providers/Microsoft.Authorization/roleAssignments?stranica=2'}
    az = B.Azure(TEN, CLI, SEKRET, net, lambda s: None)
    assert [r['id'] for r in B._spisok_rolej(az, S, 'atScope()')] == ['a', 'b']


def test_na_meste_chtenie_roli_sboj_povtoryaetsya(tmp_path):
    """Codex r4 №2: перечитка роли сторожа (до снятия широких) — 503 повторяется, широкие сняты только после успешной перечитки."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, sboj_opredeleniya=2)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir)[-1].startswith('✅') and kf.exists()
    pervoe_snyatie = next(i for i, (m, u, _) in enumerate(mir.statusy) if m == 'DELETE')
    assert [st for m, u, st in mir.statusy[:pervoe_snyatie] if '/roleDefinitions/' in u and m == 'GET'] == [503, 503, 200]


def test_prehodyashchie_kody():
    assert B.prehodyashchij(429) and B.prehodyashchij(503) and B.prehodyashchij(403) and B.prehodyashchij(401)
    assert not B.prehodyashchij(400) and not B.prehodyashchij(404)


# ── тексты: что именно изменено (Codex r4 №4, №7) ─────────────────────────────────────────────────────────────────────
def test_tekst_b_nazyvaet_graph_a_ne_rol(tmp_path):
    mir = Mir(arm_roli=False)  # (б): приложение, вход и секрет созданы, роль не дали
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    for slova in ('создано приложение «remlab-guard-auto»', 'создан вход приложения сторожа', 'выдан новый секрет приложения сторожа',
                  'отозван секрет приложения сторожа', 'ваш ключ не трогал'):
        assert slova in o, (slova, o)
    assert 'назначена роль' not in o and 'определение роли' not in o and 'записал роль' not in o and 'ничего не менял' not in o


def test_tekst_409_tolko_opredelenie(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, konflikt409=True)  # определение записано, назначение отказано
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'В Azure уже сделано: записано определение роли сторожа.' in o and 'назначена роль сторожа' not in o, o


def test_posle_zapisi_v_graph_na_a_ne_perehodim(tmp_path, monkeypatch):
    """Защита в глубину: если (б) успела что-то записать в Graph, а потом сказала «приложения создавать нельзя», — в (а) не идём
    вслепую, а честно говорим, что уже создано (сейчас NetGraph бывает только до первой записи)."""
    mir = Mir(isx=NA_MESTE, admin=False)

    def b_s_zapisyu(az, *a, **k):
        az.zapros('POST', B.GRAPH, '/applications', {'displayName': B.IMYA_UZKOGO})
        raise B.NetGraph(B.NET_PRAVA_GRAPH)
    monkeypatch.setattr(B, 'sozdat_uzkij', b_s_zapisyu)
    monkeypatch.setattr(B, 'suzit_na_meste', lambda *a, **k: pytest.fail('ушли в (а) после записи в Graph'))
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'Application.ReadWrite.OwnedBy' in o and 'создано приложение «remlab-guard-auto»' in o and not kf.exists()


def test_chto_v_azure_popytka_ne_sdelano():
    assert B.chto_v_azure([{'chto': 'назначена роль сторожа', 'itog': 'net', 'snyatie': ''}]).startswith('В Azure ничего не менял')
    t = B.chto_v_azure([{'chto': 'назначена роль сторожа', 'itog': '?', 'snyatie': ''}])
    assert 'Без ответа Azure (могло пройти): назначена роль сторожа.' in t and 'уже сделано' not in t
    assert B.chto_v_azure(None).startswith('В Azure ничего не менял')


# ── журнал стадии и перезапуск (Codex r4 №3, №7, №8) ────────────────────────────────────────────────────────────────
def snimok(sostoyanie, snimki=None):
    def sohr(s):
        kopiya = json.loads(json.dumps(s))
        sostoyanie.clear()
        sostoyanie.update(kopiya)
        if snimki is not None:
            snimki.append(kopiya)
    return sohr


def novyj_process(b):
    return B.Bot(TOKEN, net=b.net, spat=b.spat, klyuch_file=b.klyuch_file, gruppy=b.gruppy, sejchas=b.sejchas,
                 kontroller_file=b.kontroller_file, kontroller_uid=b.kontroller_uid)


def test_obryv_do_udaleniya_perezapusk_udalyaet(tmp_path):
    """Процесс оборвался между отметкой offset и удалением сообщения: после перезапуска бот удаляет его и говорит владельцу."""
    mir = Mir(padenie_na=lambda m, u: u.endswith('/deleteMessage'))
    mir.obnovleniya = [upd(JSON_KLYUCH) | {'update_id': 41}]
    b, kf = bot(tmp_path, mir)
    disk = {}
    with pytest.raises(Padenie):
        b.opros({}, sohranit=snimok(disk))
    assert disk == {'offset': 42, 'v_rabote': {'msg': 7, 'etap': 'vzyato', 'zapisi': []}}  # offset — вместе со стадией, без текста
    mir.p['padenie_na'] = None
    b2 = novyj_process(b)
    b2.vosstanovit(disk, snimok(disk))
    assert [m for m, _ in mir.tg].count('deleteMessage') == 1 and mir.tg[-2][0] == 'deleteMessage'  # первый оборвался до Telegram
    o = otvety(mir)[-1]
    assert 'перезапустился' in o and 'Сообщение с ключом удалил' in o and 'ничего не менял' in o
    assert disk == {'offset': 42} and not kf.exists()
    assert SEKRET not in vse_baity(mir, tmp_path)


def test_obryv_posredi_azure_perezapusk_govorit_chto_sdelano(tmp_path):
    """Обрыв на снятии Contributor (ответа нет): журнал стадии хранит, что сделано, — после перезапуска это и сказано; повтор ключа доделывает."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, padenie_na=lambda m, u: m == 'DELETE')
    mir.obnovleniya = [upd(JSON_KLYUCH) | {'update_id': 41}]
    b, kf = bot(tmp_path, mir)
    disk = {}
    with pytest.raises(Padenie):
        b.opros({}, sohranit=snimok(disk))
    v = disk['v_rabote']
    assert v['etap'] == 'azure' and {'chto': 'назначена роль сторожа', 'itog': 'ok', 'snyatie': ''} in v['zapisi']
    assert v['zapisi'][-1] == {'chto': 'снята роль Contributor', 'itog': '?', 'snyatie': 'Contributor'}
    assert SEKRET not in json.dumps(disk, ensure_ascii=False) and TOKEN not in json.dumps(disk)
    mir.p['padenie_na'] = None
    b2 = novyj_process(b)
    b2.vosstanovit(disk, snimok(disk))
    o = otvety(mir)[-1]
    assert 'перезапустился' in o and 'было удалено' in o and 'назначена роль сторожа' in o
    assert 'на снятии Contributor ответа не дождался' in o and 'Contributor → Members: remlab-guard' in o and 'ничего не менял' not in o
    assert [m for m, _ in mir.tg].count('deleteMessage') == 1 and 'v_rabote' not in disk
    b2.obrabotat(upd(JSON_KLYUCH))  # владелец вставил ключ ещё раз — продолжаем с того же места
    assert otvety(mir)[-1].startswith('✅') and kf.exists()


def test_stadii_v_zhurnale_i_ochistka(tmp_path):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    mir.obnovleniya = [upd(JSON_KLYUCH) | {'update_id': 41}, upd('/status') | {'update_id': 42}]
    b, kf = bot(tmp_path, mir)
    disk, snimki = {}, []
    b.opros({}, sohranit=snimok(disk, snimki))
    etapy = [s.get('v_rabote', {}).get('etap') for s in snimki]
    assert etapy[0] == 'vzyato' and 'udalil' in etapy and 'azure' in etapy and 'klyuch_zapisan' in etapy
    assert etapy[-2:] == [None, None]  # после ответа стадия убрана; «/status» стадию не заводит
    assert disk == {'offset': 43} and otvety(mir)[-2].startswith('✅') and kf.exists()
    for s in snimki:
        assert SEKRET not in json.dumps(s, ensure_ascii=False)


def test_vosstanovit_bez_stadii_nichego():
    mir = Mir()
    b = B.Bot(TOKEN, net=mir, spat=lambda s: None)
    st = {'offset': 5}
    b.vosstanovit(st)
    assert mir.vyzovy == [] and st == {'offset': 5}


def test_sostoyanie_fsync_papki(tmp_path, monkeypatch):
    puti = []
    orig = os.fsync

    def schet(fd):
        puti.append(os.readlink(f'/proc/self/fd/{fd}'))
        return orig(fd)
    monkeypatch.setattr(os, 'fsync', schet)
    f = tmp_path / 'bot-state.json'
    B.sohranit_sostoyanie(str(f), {'offset': 1})
    assert json.loads(f.read_text()) == {'offset': 1} and str(tmp_path) in puti  # и файл, и папка (переименование) — на диске


# ── Codex r4-2 (otvet5, 22.12): стадия держится, пока ключ в чате и владелец не знает; сбой записи стадии — стоп ─────────
def vhody(mir):
    return [u for m, u, _ in mir.vyzovy if u.startswith(B.LOGIN)]


@pytest.mark.parametrize('isklyuchenie', [False, True])
def test_ne_udalil_i_otvet_ne_doshyol_stadiya_derzhitsya(tmp_path, isklyuchenie):
    """Критично №1: deleteMessage не прошёл и оба ответа не дошли — стадия НЕ стирается (было: стиралась, ключ оставался
    в чате без следа); следующий опрос удаляет сообщение и говорит владельцу."""
    mir = Mir(delete_ok=False, delete_isklyuchenie=isklyuchenie, tg_send_ok=False)
    mir.obnovleniya = [upd(JSON_KLYUCH) | {'update_id': 41}]
    b, kf = bot(tmp_path, mir)
    disk = {}
    b.opros({}, sohranit=snimok(disk))
    assert disk['v_rabote']['etap'] == 'ne_udalil' and disk['v_rabote']['msg'] == 7 and disk['offset'] == 42
    assert vhody(mir) == [] and not kf.exists()  # в Azure не ходил
    mir.p.update(delete_ok=True, delete_isklyuchenie=False, tg_send_ok=True)
    n = len(mir.tg)
    b.opros(disk, sohranit=snimok(disk))  # тихий опрос (новых сообщений нет) — повтор незакрытого
    novye = [m for m, _ in mir.tg[n:]]
    assert 'deleteMessage' in novye and 'v_rabote' not in disk
    o = otvety(mir)[-1]
    assert 'Сообщение с ключом удалил' in o and 'ключ не принят' in o and 'ничего не менял' in o, o


def test_ne_udalil_no_vladelec_znaet_stadiya_stiraetsya(tmp_path):
    mir = Mir(delete_ok=False)
    mir.obnovleniya = [upd(JSON_KLYUCH) | {'update_id': 41}]
    b, kf = bot(tmp_path, mir)
    disk = {}
    b.opros({}, sohranit=snimok(disk))
    # владелец знает — стадия приёма стёрта, но сообщение с ключом остаётся ДОЛГОМ удаления (Codex r5 №1): бот не бросает его в чате
    assert disk == {'offset': 42, 'dolg_udalit': [7]} and 'удалите сообщение' in otvety(mir)[-1].lower() and vhody(mir) == []
    mir.p['delete_ok'] = True
    b.opros(disk, sohranit=snimok(disk))
    assert disk == {'offset': 42}  # следующий опрос удалил и снял долг
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'][-1] == 7


def test_vosstanovit_ne_udalil_povtoryaet_udalenie(tmp_path):
    """Критично №2: обрыв после стадии `ne_udalil` — восстановление снова удаляет, а не «было удалено»."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    disk = {'offset': 42, 'v_rabote': {'msg': 7, 'etap': 'ne_udalil', 'zapisi': []}}
    b.vosstanovit(disk, snimok(disk))
    assert mir.tg[0] == ('deleteMessage', {'chat_id': B.VLADELEC, 'message_id': 7})
    o = otvety(mir)[-1]
    assert 'было удалено' not in o and 'Сообщение с ключом удалил' in o and disk == {'offset': 42}


def test_vosstanovit_udalil_no_otvet_ne_doshyol_potom_ne_vret(tmp_path):
    """Удалил при восстановлении, а ответ не дошёл: стадия держится как «удалил потом» — следующий раз не врёт «было удалено»
    и не зовёт удаление снова."""
    mir = Mir(tg_send_ok=False)
    b, kf = bot(tmp_path, mir)
    disk = {'offset': 42, 'v_rabote': {'msg': 7, 'etap': 'vzyato', 'zapisi': []}}
    b.vosstanovit(disk, snimok(disk))
    assert disk['v_rabote']['etap'] == 'udalil_potom'
    mir.p['tg_send_ok'] = True
    b.vosstanovit(disk, snimok(disk))
    assert [m for m, _ in mir.tg].count('deleteMessage') == 1 and 'Сообщение с ключом удалил' in otvety(mir)[-1] and 'v_rabote' not in disk


def test_novyj_klyuch_pri_nezakrytom_starom(tmp_path):
    """Прошлый ключ ещё не закрыт (не удалён, владелец не знает) — его стадию не затираем, новый не принимаем и пробуем удалить."""
    mir = Mir(delete_ok=False, tg_send_ok=False)
    mir.obnovleniya = [upd(JSON_KLYUCH, mid=9) | {'update_id': 50}]
    b, kf = bot(tmp_path, mir)
    disk = {'offset': 50, 'v_rabote': {'msg': 5, 'etap': 'ne_udalil', 'zapisi': []}}
    b.opros(disk, sohranit=snimok(disk))
    assert disk['v_rabote'] == {'msg': 5, 'etap': 'ne_udalil', 'zapisi': []} and disk['offset'] == 51
    udaleniya = [d['message_id'] for m, d in mir.tg if m == 'deleteMessage']
    assert 5 in udaleniya and 9 in udaleniya and vhody(mir) == []


def test_vtoroj_klyuch_pri_nezakrytom_pervom_ne_teryaetsya(tmp_path):
    """Codex r5 [критично] №1: прошлое сообщение с ключом (5) не закрыто, пришло второе (9); удалить не вышло и предупредить не вышло.
    Второе сообщение — отдельный ДОЛГ удаления (в состоянии, вместе с offset): после перезапуска бот удаляет и его, не только первое."""
    mir = Mir(delete_ok=False, tg_send_ok=False)
    mir.obnovleniya = [upd(JSON_KLYUCH, mid=9) | {'update_id': 50}]
    b, kf = bot(tmp_path, mir)
    disk = {'offset': 50, 'v_rabote': {'msg': 5, 'etap': 'ne_udalil', 'zapisi': []}}
    b.opros(disk, sohranit=snimok(disk))
    assert disk['offset'] == 51 and set(disk.get('dolg_udalit')) == {5, 9}, disk  # offset подтверждён — значит, 9 записано в долг (и 5 тоже)
    mir.p.update(delete_ok=True, tg_send_ok=True)  # перезапуск: Telegram снова отвечает, новых сообщений нет (offset 51 уже подтверждён)
    b2 = novyj_process(b)
    n = len(mir.tg)
    b2.opros(disk, sohranit=snimok(disk))
    udal = [d['message_id'] for m, d in mir.tg[n:] if m == 'deleteMessage']
    assert 9 in udal and 5 in udal and not disk.get('dolg_udalit') and 'v_rabote' not in disk, (udal, disk)
    assert vhody(mir) == [] and not kf.exists()


def test_obryv_posle_zapisi_klyucha_govorit_zapisan(tmp_path):
    """Важно №3: процесс оборвался после записи guard.env, до стадии «записан» — после перезапуска «ключ уже записан», не «ничего не сохранено»."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    mir.obnovleniya = [upd(JSON_KLYUCH) | {'update_id': 41}]
    b, kf = bot(tmp_path, mir)
    disk = {}
    sohr = snimok(disk)

    def padaet(s):
        if (s.get('v_rabote') or {}).get('etap') == 'klyuch_zapisan':
            raise Padenie()
        sohr(s)
    with pytest.raises(Padenie):
        b.opros({}, sohranit=padaet)
    assert disk['v_rabote']['etap'] == 'pishu_klyuch' and kf.exists()
    b2 = novyj_process(b)
    b2.vosstanovit(disk, snimok(disk))
    o = otvety(mir)[-1]
    assert 'уже записан' in o and 'ничего не сохранено' not in o and 'НЕ записан' not in o, o


def test_obryv_do_zapisi_klyucha_govorit_ne_zapisan(tmp_path, monkeypatch):
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    mir.obnovleniya = [upd(JSON_KLYUCH) | {'update_id': 41}]
    b, kf = bot(tmp_path, mir)
    disk = {}

    def padaet(*a, **k):
        raise Padenie()
    monkeypatch.setattr(B, 'zapisat_klyuch', padaet)
    with pytest.raises(Padenie):
        b.opros({}, sohranit=snimok(disk))
    assert disk['v_rabote']['etap'] == 'pishu_klyuch' and not kf.exists()
    novyj_process(b).vosstanovit(disk, snimok(disk))
    o = otvety(mir)[-1]
    assert 'уже записан' not in o and 'НЕ записан' in o, o


@pytest.mark.parametrize('na', ['udalil', 'azure'])
def test_stadiya_ne_zapisalas_v_azure_ne_pishem(tmp_path, na):
    """Важно №4: журнал стадии не записался (диск) — следующей записи в Azure нет (было: ошибка подавлялась, шли дальше)."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    mir.obnovleniya = [upd(JSON_KLYUCH) | {'update_id': 41}]
    b, kf = bot(tmp_path, mir)
    disk = {}
    sohr = snimok(disk)

    def disk_polon(s):
        if (s.get('v_rabote') or {}).get('etap') == na:
            raise OSError(28, 'No space left on device')
        sohr(s)
    b.opros({}, sohranit=disk_polon)
    assert vse_zapisi(mir) == [] and not kf.exists()
    assert not any(m in ('PUT', 'DELETE') for m, u, _ in mir.vyzovy if u.startswith(B.ARM))  # ни одной попытки записи
    o = otvety(mir)[-1]
    assert 'записать состояние' in o and 'ничего не' in o, o
    if na == 'udalil':
        assert vhody(mir) == []


def test_otzyv_sekreta_idyot_bez_zhurnala():
    """Уборка (отзыв ненужного секрета) не блокируется сбоем журнала — меньше выданного безопаснее."""
    vyzovy = []

    def net(method, url, headers=None, body=None, timeout=60):
        vyzovy.append((method, url))
        if url.startswith(B.LOGIN):
            return 200, {'access_token': jwt('tok', SP_ISX)}
        return 204, {}
    az = B.Azure(TEN, CLI, SEKRET, net, lambda s: None)

    def plohoj(z):
        raise OSError(28, 'диск')
    az.pri_zapisi = plohoj
    assert B.otozvat(az, 'app1', ['k1']) == 1 and any(u.endswith('/removePassword') for m, u in vyzovy)
    with pytest.raises(B.NeZapisalSostoyanie):
        az.zapros('PUT', B.ARM, S + '/x')


def test_409_i_404_uzhe_bylo():
    t = B.chto_v_azure([{'chto': 'назначена роль сторожа', 'itog': 'uzhe', 'snyatie': ''}])
    assert t.startswith('Уже было так до меня: назначена роль сторожа.') and 'уже сделано' not in t
    t = B.chto_v_azure([{'chto': 'снята роль UAA', 'itog': 'uzhe', 'snyatie': 'User Access Administrator'}])
    assert 'С ключа снято: User Access Administrator' in t and 'User Access Administrator → Members' in t
    assert not B.izmeneno([{'chto': 'x', 'itog': 'uzhe', 'snyatie': ''}])


def test_sostoyanie_600(tmp_path):
    staryj = os.umask(0)
    try:
        f = tmp_path / 'bot-state.json'
        B.sohranit_sostoyanie(str(f), {'offset': 1})
        assert stat.S_IMODE(f.stat().st_mode) == 0o600
    finally:
        os.umask(staryj)


@pytest.mark.parametrize('gde', [f'{G}/providers/Microsoft.Compute/virtualMachines/vm1',
                                 f'{S}/resourceGroups/Drugaya/providers/Microsoft.Compute/virtualMachines/vm2'])
@pytest.mark.parametrize('isx', [NA_MESTE, NA_MESTE + [(B.READER, S)]])
def test_na_meste_rol_cherez_gruppu_na_resurse(tmp_path, gde, isx):
    """Codex r4-2 §1 [важно]: Contributor через группу Entra на отдельном РЕСУРСЕ (в RemLab и в соседней группе) — виден:
    `assignedTo` на каждом ресурсе видимых групп (сам `assignedTo` — «на области и выше», ресурсы ниже не показывает)."""
    mir = Mir(isx=isx, graph=False, admin=False, cherez_gruppu=True, cherez_gruppu_na=gde, cherez_gruppu_rol=B.CONTRIBUTOR)
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    if 'Drugaya' in gde and isx == NA_MESTE:
        # ОСТАТОК РИСКА (принят явно, текст владельцу — в плане и таблице r5): соседняя группа ключу не видна вовсе (нет чтения
        # на ней) — её ресурсы и роли на них бот не видит; сужение идёт. Тест фиксирует это поведение, чтобы оно не менялось молча.
        assert o.startswith('✅'), o
        return
    assert 'через группу' in o and vse_zapisi(mir) == [] and not kf.exists(), o
    assert any(u.startswith(B.ARM + gde + '/providers/Microsoft.Authorization/roleAssignments') for m, u, _ in mir.vyzovy)


def test_zhurnal_409_i_404_uzhe():
    """409 RoleAssignmentExists и 404 на снятии — «уже было так», не «сделано этим запуском» (Codex r4-2 №4)."""
    def net(method, url, headers=None, body=None, timeout=60):
        if url.startswith(B.LOGIN):
            return 200, {'access_token': jwt('tok', SP_ISX)}
        if method == 'PUT':
            return 409, {'error': {'code': 'RoleAssignmentExists'}}
        return 404, {'error': {'code': 'RoleAssignmentNotFound'}}
    az = B.Azure(TEN, CLI, SEKRET, net, lambda s: None)
    az.zapros('PUT', B.ARM, G + '/providers/Microsoft.Authorization/roleAssignments/a1', {'properties': {'roleDefinitionId': 'x/' + B.READER}})
    az.snimayu = 'Contributor'
    az.zapros('DELETE', B.ARM, G + '/providers/Microsoft.Authorization/roleAssignments/a2')
    assert [z['itog'] for z in az.zapisi] == ['uzhe', 'uzhe'] and not B.izmeneno(az.zapisi)
    t = B.chto_v_azure(az.zapisi)
    assert 'Уже было так до меня' in t and 'уже сделано' not in t and 'С ключа снято: Contributor' in t, t


def test_na_meste_klyuch_kontrollera_ne_suzhaem(tmp_path):
    """Вставлен ключ самого remlab-controller (с Contributor и UAA на RemLab) — не сужаем: снятие Contributor сломало бы контроллер."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    b, kf = bot(tmp_path, mir, kfajl=kontroller_fajl(tmp_path, oid=SP_ISX))
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'remlab-controller' in o and 'не сужаю' in o and vse_zapisi(mir) == [] and not kf.exists(), o


# ── Codex r5 (otvet6, 23.12) ──────────────────────────────────────────────────────────────────────────────────────────
def test_fsync_papki_posle_replace_ne_otzyvaet_novyj_sekret(tmp_path, monkeypatch):
    """Codex r5 [критично] №2: `os.replace` прошёл, fsync папки упал — файл уже новый, значит секрет в нём НЕ отзываем (и старые тоже)."""
    mir = Mir(app_est=True)  # (б), у приложения есть старый секрет star-1
    b, kf = bot(tmp_path, mir)
    kluch_u_storozha(kf)
    orig = os.fsync

    def fsync(fd):
        if os.path.isdir(os.readlink(f'/proc/self/fd/{fd}')):
            raise OSError(5, 'I/O error')
        return orig(fd)
    monkeypatch.setattr(os, 'fsync', fsync)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert o.startswith('✅') and 'диск не подтвердил' in o and 'НЕ отзывал' in o, o
    assert NOVYJ in kf.read_text() and mir.otozvany == [], mir.otozvany  # ни новый, ни старый не отозваны


def test_obryv_pri_otzyve_staryh_sekretov_govorit_zapisan(tmp_path):
    """Codex r5 №3: отзыв старых секретов — запись в Azure, стадия становится `azure`; признак «ключ записан» её переживает."""
    mir = Mir(app_est=True, padenie_na=lambda m, u: u.endswith('/removePassword'))
    mir.obnovleniya = [upd(JSON_KLYUCH) | {'update_id': 41}]
    b, kf = bot(tmp_path, mir)
    kluch_u_storozha(kf)
    disk = {}
    with pytest.raises(Padenie):
        b.opros({}, sohranit=snimok(disk))
    v = disk['v_rabote']
    assert v['etap'] == 'azure' and v['zapisan'] is True and kf.exists()
    assert B.chitat_pole(str(kf), 'AZURE_KEY_OPID') == v['opid']  # номер записи — и в стадии, и в файле
    mir.p['padenie_na'] = None
    novyj_process(b).vosstanovit(disk, snimok(disk))
    o = otvety(mir)[-1]
    assert 'уже записан' in o and 'ничего не сохранено' not in o and 'НЕ записан' not in o, o


@pytest.mark.parametrize('v_fajle, ozhidanie', [('mine', 'уже записан'), ('other', 'НЕ записан'), (None, 'НЕ записан')])
def test_zapisan_li_po_nomeru_zapisi(tmp_path, v_fajle, ozhidanie):
    """Codex r5 №4: чужая замена файла другим процессом не считается нашей записью — решает номер, не mtime/inode."""
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    if v_fajle:
        kf.write_text(f'AZURE_KEY_OPID={v_fajle}\n')
    sdelano = [{'chto': 'снята роль Contributor', 'itog': 'ok', 'snyatie': 'Contributor'}]  # в Azure уже что-то менялось — текст про ключ точный
    disk = {'offset': 42, 'v_rabote': {'msg': 7, 'etap': 'pishu_klyuch', 'opid': 'mine', 'do_zapisi': None, 'zapisi': sdelano}}
    b.vosstanovit(disk, snimok(disk))
    o = otvety(mir)[-1]
    assert ozhidanie in o and (ozhidanie != 'НЕ записан' or 'уже записан' not in o), o


def test_telegram_bez_ok_ne_dostavleno(tmp_path):
    """Codex r5 №5: HTTP 200 без `ok: true` — не доставлено."""
    mir = Mir(tg_bez_ok=True)
    b, kf = bot(tmp_path, mir)
    assert b.otvet('привет') is False


def test_udalenie_not_found_tolko_pro_soobshchenie(tmp_path):
    """Codex r5 №5: «chat not found» — не «сообщения нет»; повтор после обрыва признаёт только «message to delete not found»."""
    mir = Mir(delete_otvet=(400, {'ok': False, 'description': 'Bad Request: chat not found'}))
    b, kf = bot(tmp_path, mir)
    assert b.udalit(7) is False
    mir.p['delete_otvet'] = (400, {'ok': False, 'description': 'Bad Request: message to delete not found'})
    assert b.udalit(7) is True and b.udalit(7, uzhe_net=False) is False  # первое удаление так не считаем
    mir.p['delete_otvet'] = (200, {})
    assert b.udalit(7) is False  # без ok: true — не удалено


def test_itog_ne_doshyol_stadiya_derzhitsya_i_povtor(tmp_path):
    """Codex r5 №6: сообщение с ключом удалено, итог владельцу (✅) не дошёл — стадия держится с текстом итога, повтор в тихом опросе."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False, tg_send_fail_pref=('✅',))
    mir.obnovleniya = [upd(JSON_KLYUCH) | {'update_id': 41}]
    b, kf = bot(tmp_path, mir)
    disk = {}
    b.opros({}, sohranit=snimok(disk))
    v = disk['v_rabote']
    assert kf.exists() and v['etap'] == 'itog_ne_doshyol' and v['itog'].startswith('✅')
    assert SEKRET not in json.dumps(disk, ensure_ascii=False) and NOVYJ not in json.dumps(disk)
    mir.p['tg_send_fail_pref'] = ()
    b.opros(disk, sohranit=snimok(disk))
    assert 'v_rabote' not in disk and otvety(mir)[-1].startswith('Повторяю итог') and '✅ Принят' in otvety(mir)[-1]


def test_roli_403_na_odnom_resurse_chuzhoj_gruppy_ne_obryvaet_obhod(monkeypatch):
    """Codex r5 В6: роли одного ресурса соседней группы не читаются (403) — остальные ресурсы этой группы всё равно проверяются."""
    chuzhaya = f'{S}/resourceGroups/Drugaya/providers/Microsoft.Compute/virtualMachines/'
    mir = Mir(isx=NA_MESTE + [(B.READER, S)], graph=False, admin=False, resursy=[chuzhaya + 'vm-a', chuzhaya + 'vm-b'])
    az = B.Azure(TEN, CLI, SEKRET, mir, lambda s: None)
    sprosili = []
    nastoyashchaya = B._spisok_rolej

    def spisok(az_, oblast, flt):
        sprosili.append(oblast)
        if oblast.endswith('vm-a'):
            raise B.NeVidnoRolej('ключ не видит роли', 403)
        return nastoyashchaya(az_, oblast, flt)
    monkeypatch.setattr(B, '_spisok_rolej', spisok)
    B.roli_vhoda(az, SUB, ['RemLab'], SP_ISX)
    assert chuzhaya + 'vm-a' in sprosili and chuzhaya + 'vm-b' in sprosili


CHUZHOE_PRILOZHENIE = SP_KTL.replace('cccccccc', 'dddddddd')   # client id другого приложения (например, remlab-controller), не закреплённого в файле


@pytest.mark.parametrize('client', [CHUZHOE_PRILOZHENIE, CHUZHOE_PRILOZHENIE.upper(), SP_KTL, CLI[:-1] + '3', CLI[:8] + SP_KTL[8:], SP_KTL[:8] + CLI[8:]])
def test_klyuch_chuzhogo_prilozheniya_otkaz_do_lyubogo_vyzova_azure(tmp_path, client):
    """Слово директора 23.12: ключ приложения, которое НЕ закреплено (GUARD_CLIENT_ID), — отказ ещё до Azure: ни входа с этим секретом,
    ни чтения, ни записи; сообщение с ключом удалено, файл ключа не создан, роли и права в Azure не тронуты."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    b, kf = bot(tmp_path, mir)                                         # в файле владельца закреплён CLI
    roli_do = json.dumps(mir.roli, sort_keys=True, default=str)
    b.obrabotat(upd(json.dumps({'appId': client, 'displayName': 'x', 'password': SEKRET, 'tenant': TEN})))
    assert 'не то приложение' in otvety(mir)[-1] and otvety(mir)[-1].startswith('❗ Не подошёл')
    assert [u for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []        # ни одного запроса к login / ARM / Graph
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'] == [7] and not kf.exists()
    assert json.dumps(mir.roli, sort_keys=True, default=str) == roli_do and vse_zapisi(mir) == []
    assert SEKRET not in vse_baity(mir, tmp_path)


def test_klyuch_svoego_prilozheniya_v_verhnem_registre_prinimaetsya(tmp_path):
    """ID приложения в портале копируют и строчными, и прописными: то же приложение — принято (сверка без учёта регистра)."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    pin = 'abcdefab-0000-4000-8000-0000000000ab'     # в CLI одни цифры — регистр на нём не проверишь
    b, kf = bot(tmp_path, mir, kfajl=kontroller_fajl(tmp_path, klient=pin))
    b.obrabotat(upd(json.dumps({'appId': pin.upper(), 'displayName': 'x', 'password': SEKRET, 'tenant': TEN})))
    assert otvety(mir)[-1].startswith('✅') and kf.exists()


def test_klyuch_chuzhogo_prilozheniya_cherez_master_tozhe_otkaz_do_azure(tmp_path):
    """То же, когда ID приложения введён отдельным шагом мастера, а секрет — следующим сообщением."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    b, kf = bot(tmp_path, mir)
    state, disk = {}, {}
    b._state, b._sohranit = state, snimok(disk)
    b._kv_set('master', {'shag': 'secret', 'app': CHUZHOE_PRILOZHENIE, 'tenant': TEN, 'ts': T0.timestamp()})
    vstavka(mir, SEKRET, n0=40)
    b.opros(state, sohranit=snimok(disk))
    assert 'не то приложение' in otvety(mir)[-1]
    assert [u for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []
    assert [d['message_id'] for m, d in mir.tg if m == 'deleteMessage'] == [40] and not kf.exists() and vse_zapisi(mir) == []


def test_zakreplennyj_klient_suzhaem_tolko_ego(tmp_path):
    """Codex r5: в root-файле закреплён ID приложения `remlab-guard` — другое приложение с теми же ролями на месте не сужается."""
    mir = Mir(isx=NA_MESTE, graph=False, admin=False)
    b, kf = bot(tmp_path, mir, kfajl=kontroller_fajl(tmp_path, klient='99999999-9999-4999-8999-999999999999'))
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'не то приложение' in o and vse_zapisi(mir) == [] and not kf.exists(), o
    mir2 = Mir(isx=NA_MESTE, graph=False, admin=False)
    (tmp_path / 'vtoroj').mkdir()
    b2, kf2 = bot(tmp_path / 'vtoroj', mir2, kfajl=kontroller_fajl(tmp_path / 'vtoroj', klient=CLI.upper()))
    b2.obrabotat(upd(JSON_KLYUCH))
    assert otvety(mir2)[-1].startswith('✅') and kf2.exists()


def test_dva_prilozheniya_s_odnim_imenem_otkaz(tmp_path):
    """Codex r5: (б) не выбирает «первое» из двух приложений с именем сторожа — иначе отзовёт секреты не того."""
    mir = Mir(app_est='dva')
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd(JSON_KLYUCH))
    o = otvety(mir)[-1]
    assert 'несколько приложений' in o and vse_zapisi(mir) == [] and not kf.exists(), o


# ── Z113 «бот готов»: сторож, тревоги, пороги, проверка ключа, отмена кнопкой (владелец TG 5240) ──────────────────────────────────────
def vtoroj_papka(tmp_path):
    p = tmp_path / 'v2'
    p.mkdir(exist_ok=True)
    return p


def puls_fajl(tmp_path, **izm):
    p = tmp_path / 'puls.json'
    d = {'ts': '2026-12-23T11:59:00+00:00', 'rezhim': 'chitat', 'azure_ok': True, 'schetchik': 0, 'rol_snyata': False, 'chas': 0.5, 'sutki': 3.0}
    d.update(izm)
    p.write_text(json.dumps(d))
    return p


@pytest.mark.parametrize('komanda, nachalo, dannye, knopki', [
    ('/storozh', '🛡 Сторож', 'storozh', GLAVNYE_KNOPKI), ('/trevogi', '🔔 <b>Журнал пуст</b>', 'trevogi', ['menu']), ('/porogi', '💰 <b>Пороги денег</b>', 'porogi', ['menu']),
    ('🛡 Сторож', '🛡 Сторож', 'storozh', GLAVNYE_KNOPKI), ('🔔 Тревоги', '🔔 <b>Журнал пуст</b>', 'trevogi', ['menu']), ('💰 Пороги денег', '💰 <b>Пороги денег</b>', 'porogi', ['menu'])])
def test_novye_ekrany_otvechayut_tekstom_i_knopkoj_i_ne_hodyat_v_azure(tmp_path, komanda, nachalo, dannye, knopki):
    mir = Mir()
    b, _ = bot(tmp_path, mir, puls_file=str(puls_fajl(tmp_path)), alerts_file=str(tmp_path / 'net.log'), porogi_file=str(tmp_path / 'net.json'))
    b.obrabotat(upd(komanda))
    assert otvety(mir)[-1].startswith(nachalo) and knopki_dannye(mir) == knopki   # без файла порогов — только «Меню», цифр не выдумываем
    assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []                 # ни входа, ни чтения Azure
    mir2 = Mir()
    b2, _ = bot(vtoroj_papka(tmp_path), mir2, puls_file=str(puls_fajl(tmp_path)), alerts_file=str(tmp_path / 'net.log'), porogi_file=str(tmp_path / 'net.json'))
    b2.obrabotat(cb(dannye))
    assert [d['text'] for m, d in mir2.tg if m in ('sendMessage', 'editMessageText')][-1] == otvety(mir)[-1]   # кнопка (правка на месте) и команда дают одно и то же


def test_storozh_azure_ne_chitaetsya_prichina_slovami_i_rol_snyata(tmp_path):
    mir = Mir()
    p = puls_fajl(tmp_path, azure_ok=False, prichina='у ключа сторожа сняли права: Azure отвечает «нет доступа» (чтение 403 AuthorizationFailed)',
                  rol_snyata=True, schetchik=3)
    b, _ = bot(tmp_path, mir, puls_file=str(p))
    b.obrabotat(cb('storozh'))
    o = otvety(mir)[-1]
    assert 'на связи' in o and 'Режим: чтение' in o
    assert '❗ Azure: не читается' in o and 'сняли права' in o and 'Пробных срабатываний за сутки: 3' in o and 'из 3' not in o.split('Пробных срабатываний')[1].split(chr(10))[0] and 'уже снято' in o and 'remlab-controller' in o
    assert 'НЕ ИЗВЕСТЕН' not in o

def test_schetchik_podpisan_probnyj_v_chtenii_i_nastoyashchij_v_boevom(tmp_path):
    """Z113 2.2: «N из 3» (после которого снимается право) — только в боевом режиме; в чтении/пробе — «Пробных срабатываний», права не снимаются."""
    for rezhim, est, net in (('chitat', 'Пробных срабатываний за сутки: 2', 'Срабатываний за сутки: 2 из 3'), ('proba', 'Пробных срабатываний за сутки: 2', 'Срабатываний за сутки: 2 из 3'),
                             ('boevoj', 'Срабатываний за сутки: 2 из 3', 'Пробных срабатываний')):
        mir = Mir()
        d = pp(tmp_path / rezhim)
        b, _ = bot(d, mir, puls_file=str(puls_fajl(d, rezhim=rezhim, schetchik=2)))
        b.obrabotat(cb('storozh'))
        o = otvety(mir)[-1]
        assert est in o and net not in o, (rezhim, o)
        o2 = b.sostoyanie()                                                                    # экран «Состояние» — отдельное место с тем же счётчиком
        assert est in o2 and net not in o2, (rezhim, o2)
        t1, _ = trevoga(pp(tmp_path / ('t' + rezhim)), {'chitat': '[чтение: сделал бы] ', 'proba': '[проба: сделал бы] ', 'boevoj': ''}[rezhim] + f'освободить: {VM1} — простой ≥ 20 мин (+1)', puls_file=str(puls_fajl(pp(tmp_path / ('t' + rezhim)), rezhim=rezhim, schetchik=2)))
        assert est in t1 and net not in t1, (rezhim, t1)



def test_storozh_proba_ne_chitaet_azure_eto_norma_i_net_pulsa_ne_norma(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir, puls_file=str(puls_fajl(tmp_path, rezhim='proba', azure_ok=False)))
    b.obrabotat(cb('storozh'))
    assert 'так и должно быть' in otvety(mir)[-1] and '❗' not in otvety(mir)[-1]
    mir2 = Mir()
    b2, _ = bot(vtoroj_papka(tmp_path), mir2, puls_file=str(tmp_path / 'net.json'))
    b2.obrabotat(cb('storozh'))
    assert 'Пульса нет' in otvety(mir2)[-1] and 'никто не охраняет' in otvety(mir2)[-1]


def test_sostoyanie_rezhim_chitat_izvesten_i_prichina_v_stroke_azure(tmp_path):
    """Режим «чтение» появился в боевой ветке: раньше «Состояние» писало бы «режим НЕ ИЗВЕСТЕН»."""
    mir = Mir()
    p = puls_fajl(tmp_path, azure_ok=False, prichina='нет связи с Azure (сеть)')
    b, _ = bot(tmp_path, mir, puls_file=str(p), porogi_file=str(tmp_path / 'net.json'))
    b.obrabotat(cb('status'))
    o = otvety(mir)[-1]
    assert 'режим чтение' in o and 'НЕ ИЗВЕСТЕН' not in o and '❗ Сторож не читает Azure' in o and 'Причина: нет связи с Azure (сеть)' in o


def zhurnal_trevog(put, zapisi):
    put.write_text(''.join(json.dumps({'ts': t, 'rezhim': 'chitat', 'stroka': s}, ensure_ascii=False) + '\n' for t, s in zapisi))


def test_porogi_iz_fajla_i_bez_fajla_nichego_ne_menyayut(tmp_path):
    import porogi as P
    mir = Mir()
    pf = tmp_path / 'porogi.json'
    pf.write_text(json.dumps(P.PO_UMOLCHANIYU))
    b, _ = bot(tmp_path, mir, porogi_file=str(pf))
    b.obrabotat(cb('porogi'))
    assert mir.tg[-1][0] == 'editMessageText' and mir.tg[-1][1]['message_id'] == 100 and mir.tg[-1][1]['parse_mode'] == 'HTML'   # правка на месте
    assert ekran(mir).split('\n') == [
        '💰 <b>Пороги денег</b> · правок сегодня 0 из 5', 'Месяц: потолок 2000 долл.',
        '  предупрежу на 1400, 1600, 1800 · на 1900 сторож останавливает всё',
        'Сутки: больше 75 — выключу виновника · больше 110 — останавливаю всё', 'Час: больше 10 — выключу виновника',
        'GPT за 24 часа: больше 20 — снимаю развёртывания', 'Видеокарты за 24 часа: предел 30 долл.', 'Видеокарты: не больше 2 машин сразу (A100 — 1)',
        'Остаток кредита: не записан — нажмите «💳 Остаток кредита»']
    nadpisi = [[k['text'] for k in r] for r in ekran_knopki(mir)]
    assert nadpisi == [['✏️ Месяц · 2000', '✏️ Сутки · 75'], ['✏️ Сутки, всё стоп · 110', '✏️ Час · 10'], ['✏️ GPT за сутки · 20', '✏️ Видеокарты за сутки · 30'], ['✏️ Видеокарты сразу · 2'],
                       ['💳 Остаток кредита'], ['📜 История правок', '🏠 Меню']]
    assert knopki_dannye(mir) == KNOPKI_POROGOV_DANNYE
    mir2 = Mir()
    b2, _ = bot(vtoroj_papka(tmp_path), mir2, porogi_file=str(tmp_path / 'net.json'))
    b2.obrabotat(cb('porogi'))
    o2 = ekran(mir2)
    assert 'Файл порогов не прочитал' in o2 and 'Сутки' not in o2 and knopki_dannye(mir2) == ['menu']                       # без файла цифр не выдумываем
    assert pf.read_text() == json.dumps(P.PO_UMOLCHANIYU) and mir.vyzovy and all('api.telegram.org' in u for m, u, _ in mir.vyzovy)


def test_proverka_klyucha_vse_horosho_tolko_chtenie_sekreta_net(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    kluch_u_storozha(kf)
    b.obrabotat(cb('proverka'))
    o = otvety(mir)[-1]
    assert '✅ Вход' in o and '✅ Группа «RemLab» видна' in o and '✅ Расходы читаются' in o and 'Ключ работает' in o and '❌' not in o
    assert zapisi(mir) == [] and vse_zapisi(mir) == [] and NOVYJ not in vse_baity(mir, tmp_path) and knopki_dannye(mir) == GLAVNYE_KNOPKI


def test_proverka_klyucha_net_klyucha(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    b.obrabotat(upd('/proverka'))
    assert 'Ключа у сторожа нет' in otvety(mir)[-1] and [u for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == []


def test_proverka_prava_otozvany_skazano_gde_i_chto_delat(tmp_path):
    """Тест владельца: роль у ключа сняли — вход проходит, группа не читается (403): бот называет это и что делать."""
    mir = Mir(uzkij_chitaet=False)
    b, kf = bot(tmp_path, mir)
    kluch_u_storozha(kf)
    b.obrabotat(cb('proverka'))
    o = otvety(mir)[-1]
    assert '✅ Вход' in o and '❌ Группа «RemLab»: у ключа нет доступа' in o and 'AuthorizationFailed' in o and 'работает не полностью' in o
    assert 'Access control (IAM)' in o and NOVYJ not in o and zapisi(mir) == []


def test_proverka_sekret_otozvan_vhod_ne_prohodit_dalshe_ne_idyom(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    kluch_u_storozha(kf)
    kf.write_text(kf.read_text().replace(NOVYJ, 'otozvannyj~' + NOVYJ))
    b.obrabotat(cb('proverka'))
    o = otvety(mir)[-1]
    assert '❌ Вход: секрет не подошёл' in o and 'Вставьте новый ключ' in o and 'Группа' not in o
    assert [u for m, u, _ in mir.vyzovy if u.startswith(B.ARM)] == [] and 'otozvannyj' not in vse_baity(mir, tmp_path)


def test_proverka_gruppy_net(tmp_path):
    mir = Mir(vidit_gruppu=False)
    b, kf = bot(tmp_path, mir)
    kluch_u_storozha(kf)
    b.obrabotat(cb('proverka'))
    assert 'такой группы нет' in otvety(mir)[-1] and 'работает не полностью' in otvety(mir)[-1]


def test_otmena_knopkoj_pod_kazhdym_shagom_mastera(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(cb('klyuch'))
    assert knopki_dannye(mir) == ['cancel']
    b.obrabotat(upd(CLI))
    assert 'Шаг 2 из 3' in otvety(mir)[-1] and knopki_dannye(mir) == ['cancel']
    b.obrabotat(upd('не id', mid=8))
    assert 'не похоже на ID' in otvety(mir)[-1] and knopki_dannye(mir) == ['cancel']
    b.obrabotat(upd(TEN, mid=9))
    assert 'Шаг 3 из 3' in otvety(mir)[-1] and knopki_dannye(mir) == ['cancel'] and b._master()
    b.obrabotat(cb('cancel'))
    assert 'Отменил. Ничего не сохранено' in otvety(mir)[-1] and b._master() is None and knopki_dannye(mir) == GLAVNYE_KNOPKI


def test_spravka_opisyvaet_vse_knopki():
    b = B.Bot(TOKEN, net=lambda *a, **k: (200, {'ok': True}), spat=lambda s: None)
    t = b.spravka()
    for k in (B.KNOPKA, B.KNOPKA_STORAZH, B.KNOPKA_STATISTIKA, B.KNOPKA_TREVOGI, B.KNOPKA_POROGI, B.KNOPKA_PROVERKA, B.KNOPKA_STOP, B.KNOPKA_STOP_SERVISA, B.KNOPKA_ESCHE, B.KNOPKA_STUPEN):
        assert k in t, k


# ── смена порогов из бота (владелец TG 4440; директор 24.12: «✅ Подтвердить», 2 мин, один раз, только владелец; бот пишет файл атомарно) ──────
import porogi as PG  # noqa: E402


def bot_porogi(tmp_path, mir, **kw):
    """Бот с рабочим файлом порогов и журналом правок в своей папке; возвращает (бот, путь файла, путь журнала)."""
    papka_p = tmp_path / 'porogi-dir'
    papka_p.mkdir(exist_ok=True)
    pf, zh = papka_p / 'porogi.json', tmp_path / 'porogi-pravki.log'
    if not pf.exists():
        pf.write_text(json.dumps(PG.PO_UMOLCHANIYU))
    b, _ = bot(tmp_path, mir, porogi_file=str(pf), porogi_log=str(zh), **kw)
    return b, pf, zh


def zapros_id(mir):
    """id запроса из кнопок последнего вопроса (pg_da:<id>, pg_net:<id>)."""
    dannye = knopki_dannye(mir)
    assert len(dannye) == 2 and dannye[0].startswith('pg_da:') and dannye[1] == 'pg_net:' + dannye[0][6:], dannye
    return dannye[0][6:]


def vne_telegram(mir):
    return [(m, u) for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u]


def test_smena_porogov_kazhdyj_klyuch_podpisan_i_v_koridore():
    """Подписи — на каждый порог, который бот может менять: имена из файла порогов, внутри коридора контроллера; остальное — правкой файла."""
    vse = set(PG.KORIDOR) | {f'{k}.{kk}' for k in PG.KORIDOR_VLOZH for kk in PG.PO_UMOLCHANIYU[k]}
    chisla = {k for k in B.PODPISI_POROGOV if not B.eto_pereklyuchatel(k)}
    assert chisla == vse - PG.NE_ISPOLNYAETSYA                                      # без порогов, которых никто не исполняет
    assert set(B.PODPISI_POROGOV) - chisla == {B.SERVIS_PREFIKS + k for k in PG.SERVISY_IMENA} | set(B.FLAGI)   # Z182: плюс переключатели сервисов — ровно все из porogi.SERVISY_IMENA — и два флага боевой остановки (Z182-n3)
    assert 'preduprezhdeniya' not in B.PODPISI_POROGOV and all(k in B.PODPISI_POROGOV for k in B.KNOPKI_POROGOV)
    assert set(B.KNOPKI_POROGOV_TEKST) == set(B.KNOPKI_POROGOV)
    for imya in vse:
        assert B.predel_porog(imya) > 0 and B.poluchit_porog(PG.PO_UMOLCHANIYU, imya) > 0


def test_smena_porogov_knopka_chislo_podtverdit_pishet_fajl_i_otpechatok(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    sha0 = PG.otpechatok(PG.zagruzit(str(pf)))
    b.obrabotat(cb('pg:chas'))
    assert mir.tg[-1][0] == 'editMessageText' and mir.tg[-1][1]['message_id'] == 100                                       # то же сообщение, не новое
    assert ekran(mir) == '✏️ <b>Час — сейчас 10 долл.</b>\nПришлите новое число: больше 0, не больше 50.' and knopki_dannye(mir) == ['pg_otm']
    assert [k['text'] for r in ekran_knopki(mir) for k in r] == ['✖️ Отмена']
    b.obrabotat(upd('8', mid=20))
    assert mir.tg[-1][0] == 'editMessageText' and mir.tg[-1][1]['message_id'] == 100                                       # вопрос превращается в «было → станет»
    assert ekran(mir) == '✏️ <b>Час</b>\nБыло 10 → станет <b>8 долл. в час</b>.\nПорог ниже — вступит сразу.'
    assert [k['text'] for r in ekran_knopki(mir) for k in r] == ['✅ Подтвердить', '✖️ Отмена']
    assert json.load(open(pf))['chas'] == 10                                              # до кнопки файл не тронут
    tok = zapros_id(mir)
    b.obrabotat(cb('pg_da:' + tok, n=2))
    nov = PG.zagruzit(str(pf))                                                            # файл годен для контроллера и сторожа
    assert nov['chas'] == 8 and {k: v for k, v in nov.items() if k != 'chas'} == {k: v for k, v in PG.PO_UMOLCHANIYU.items() if k != 'chas'}
    sha1 = PG.otpechatok(nov)
    assert ekran(mir).startswith('✅ Порог «час» теперь 8 долл. (было 10)') and mir.tg[-1][0] == 'editMessageText' and sha0 != sha1
    assert stat.S_IMODE(os.stat(pf).st_mode) == 0o644 and [p.name for p in pf.parent.iterdir()] == ['porogi.json']   # читают сторож и контроллер; временного файла нет
    z = [json.loads(s) for s in open(zh)]
    assert len(z) == 1 and z[0]['imya'] == 'chas' and z[0]['bylo'] == 10 and z[0]['stalo'] == 8 and z[0]['sha_stalo'] == sha1[:8]
    assert vne_telegram(mir) == [] and knopki_dannye(mir) == ['porogi', 'menu']
    b.obrabotat(cb('pg_da:' + tok, n=3))                                                  # одноразовая: второе нажатие ничего не меняет
    assert vsplyvashka(mir) == 'Подтверждение устарело — начните правку заново' and json.load(open(pf))['chas'] == 8 and len(list(open(zh))) == 1
    assert ekran(mir).startswith('💰 <b>Пороги денег</b>') and 'pg_da:' + tok not in knopki_dannye(mir)                    # кнопки подтверждения на экране больше нет


def test_smena_porogov_komanda_set_vlozhennyj_i_drobnyj(tmp_path):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set parallel.vm 3'))
    assert ekran(mir) == '✏️ <b>Машин сразу</b>\nБыло 4 → станет <b>3 шт.</b>\nПорог ниже — вступит сразу.'
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    b.obrabotat(upd('/set zapazdyvanie_dolya 0,2', mid=8))
    assert 'Было 0.1 → станет <b>0.2' in ekran(mir)
    b.obrabotat(cb('pg_da:' + zapros_id(mir), n=2))
    nov = PG.zagruzit(str(pf))
    assert nov['parallel']['vm'] == 3 and nov['parallel']['gpu'] == 2 and nov['zapazdyvanie_dolya'] == 0.2
    b.obrabotat(upd('/set chas 10', mid=9))
    assert 'и так 10' in otvety(mir)[-1] and knopki_dannye(mir) == GLAVNYE_KNOPKI
    b.obrabotat(upd('/set', mid=10))
    assert 'Как менять порог' in otvety(mir)[-1] and 'potolki.gpu' in otvety(mir)[-1]
    b.obrabotat(upd('/set nesushchestvuet 5', mid=11))
    assert 'Как менять порог' in otvety(mir)[-1]


@pytest.mark.parametrize('komanda, kusok', [
    ('/set chas 51', 'Можно до 50. Больше — только правкой кода, это решение владельца'), ('/set chas 0', 'вне (0, 50]'), ('/set chas -3', 'Как менять порог'),
    ('/set mesyac 2001', 'Можно до 2000. Больше — только правкой кода'), ('/set sutki_myagko 120', 'sutki_myagko ≤ sutki_zhestko'),
    ('/set avariya 1700', 'blok_novyh ≤ avariya'), ('/set parallel.vm 101', 'Можно до 100. Больше — только правкой кода'),
    ('/set sutki_gpu 101', 'Можно до 100. Больше — только правкой кода'), ('/set sutki_gpu 0', 'вне (0, 100]')])
def test_smena_porogov_vne_koridora_otkaz_fajl_ne_tronut(tmp_path, komanda, kusok):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    iskhodnyj = pf.read_text()
    b.obrabotat(upd(komanda))
    o = otvety(mir)[-1]
    assert kusok in o, o
    assert pf.read_text() == iskhodnyj and not zh.exists() and b._kv('porog_do') is None and knopki_dannye(mir) == GLAVNYE_KNOPKI


def test_smena_porogov_podtverzhdenie_ustarelo_cherez_2_minuty(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 8'))
    tok = zapros_id(mir)
    b.sejchas = lambda: T0 + timedelta(seconds=121)
    b.obrabotat(cb('pg_da:' + tok))
    assert vsplyvashka(mir) == 'Подтверждение устарело — начните правку заново' and ekran(mir).startswith('💰 <b>Пороги денег</b>')
    assert json.load(open(pf))['chas'] == 10 and not zh.exists() and b._kv('porog_do') is None
    b.sejchas = lambda: T0
    b.obrabotat(upd('/set chas 8', mid=9))
    tok = zapros_id(mir)
    b.sejchas = lambda: T0 + timedelta(seconds=120)                                       # ровно 2 минуты — ещё проходит
    b.obrabotat(cb('pg_da:' + tok, n=2))
    assert json.load(open(pf))['chas'] == 8
    b.sejchas = lambda: T0
    b.obrabotat(upd('/set chas 7', mid=10))
    tok = zapros_id(mir)
    b.sejchas = lambda: T0 + timedelta(seconds=121)                                       # 2 минуты 1 секунда — нет
    b.obrabotat(cb('pg_da:' + tok, n=3))
    assert vsplyvashka(mir).startswith('Подтверждение устарело') and json.load(open(pf))['chas'] == 8


def test_smena_porogov_chuzhoj_tishina_staryj_zapros_ne_zhivet(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 8'))
    tok = zapros_id(mir)
    n_do = len(mir.vyzovy)
    for c in (cb('pg_da:' + tok, ot=12345), cb('pg_da:' + tok, chat=-100500, tip='group'), upd('/set chas 1', ot=12345, chat=12345)):
        b.obrabotat(c)
    assert len(mir.vyzovy) == n_do and json.load(open(pf))['chas'] == 10                  # чужим — ни ответа, ни записи
    b.obrabotat(upd('/set chas 7', mid=9))                                                # новый вопрос гасит старую кнопку
    tok2 = zapros_id(mir)
    b.obrabotat(cb('pg_da:' + tok, n=2))
    assert vsplyvashka(mir).startswith('Подтверждение устарело') and json.load(open(pf))['chas'] == 10
    b.obrabotat(cb('pg_da:podstavnoj', n=3))
    assert vsplyvashka(mir).startswith('Подтверждение устарело') and json.load(open(pf))['chas'] == 10
    b.obrabotat(cb('pg_net:' + tok2, n=4))
    assert vsplyvashka(mir) == 'Отменил — порог не менялся' and ekran(mir).startswith('💰 <b>Пороги денег</b>') and b._kv('porog_do') is None and not zh.exists()


def test_smena_porogov_fajl_izmenilsya_poka_dumal_ne_perezapisyvaem(tmp_path):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 8'))
    tok = zapros_id(mir)
    chuzhoj = json.loads(pf.read_text())
    chuzhoj['gpt_sutki'] = 15
    pf.write_text(json.dumps(chuzhoj))
    b.obrabotat(cb('pg_da:' + tok))
    assert 'пороги изменились' in vsplyvashka(mir) and json.load(open(pf))['chas'] == 10 and json.load(open(pf))['gpt_sutki'] == 15


def test_smena_porogov_ne_chislo_posle_knopki_ozhidanie_ostayotsya_otmena_snimaet(tmp_path):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(cb('pg:sutki_zhestko'))
    b.obrabotat(upd('много', mid=9))
    assert 'Это не число' in otvety(mir)[-1] and b._kv('porog_vvod')
    b.obrabotat(cb('cancel', n=2))
    assert b._kv('porog_vvod') is None and 'Отменил' in otvety(mir)[-1]
    b.obrabotat(upd('8', mid=10))
    assert 'Не понял' in otvety(mir)[-1] and json.load(open(pf))['sutki_zhestko'] == 110    # без кнопки число — просто число
    b.obrabotat(cb('pg:sutki_zhestko', n=3))
    b.sejchas = lambda: T0 + timedelta(seconds=301)                                       # ожидание числа — 5 минут
    b.obrabotat(upd('100', mid=11))
    assert 'Не понял' in otvety(mir)[-1] and json.load(open(pf))['sutki_zhestko'] == 110


def test_smena_porogov_pyat_pravok_v_sutki_predel(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    zh.write_text(''.join(json.dumps({'ts': (T0 - timedelta(hours=i + 1)).isoformat(), 'imya': 'chas', 'podpis': 'Час', 'bylo': 9, 'stalo': 10}) + '\n'
                          for i in range(5)))
    b.obrabotat(upd('/set chas 8'))
    assert otvety(mir)[-1] == 'Сегодня уже 5 правок — следующая завтра. Ничего не изменено.' and json.load(open(pf))['chas'] == 10
    zh.write_text(''.join(json.dumps({'ts': (T0 - timedelta(days=2)).isoformat(), 'imya': 'chas', 'podpis': 'Час', 'bylo': 9, 'stalo': 10}) + '\n'
                          for _ in range(5)))
    b.obrabotat(upd('/set chas 8', mid=9))
    assert 'Было 10 → станет <b>8 долл. в час</b>' in ekran(mir)


def test_smena_porogov_net_fajla_ili_negoden_menyat_nechego(tmp_path):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    pf.unlink()
    b.obrabotat(cb('pg:chas'))
    assert 'файла порогов нет' in otvety(mir)[-1] and b._kv('porog_vvod') is None
    b.obrabotat(upd('/set chas 8', mid=9))
    assert 'файла порогов нет' in otvety(mir)[-1] and not pf.exists()
    pf.write_text('{не json')
    b.obrabotat(upd('/set chas 8', mid=10))
    assert 'негоден' in otvety(mir)[-1] and pf.read_text() == '{не json'
    pf.write_text(json.dumps({**PG.PO_UMOLCHANIYU, 'chas': 999}))
    b.obrabotat(upd('/set chas 8', mid=11))
    assert 'негоден' in otvety(mir)[-1] and json.load(open(pf))['chas'] == 999            # негодный файл не «чиним» молча


def test_smena_porogov_zapis_upala_chestno_fajl_ne_izmenyon(tmp_path, monkeypatch):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 8'))
    tok = zapros_id(mir)

    def plohaya(path, p):
        raise PermissionError(13, 'Permission denied')
    monkeypatch.setattr(B, 'zapisat_porogi', plohaya)
    b.obrabotat(cb('pg_da:' + tok))
    assert 'Не смог записать файл порогов' in otvety(mir)[-1] and json.load(open(pf))['chas'] == 10 and not zh.exists()


def test_zapisat_porogi_atomarno_oborvannaya_zamena_ostavlyaet_staryj_fajl(tmp_path, monkeypatch):
    pf = tmp_path / 'porogi.json'
    pf.write_text(json.dumps(PG.PO_UMOLCHANIYU))

    def plohoj_replace(a, b_):
        raise OSError('диск')
    monkeypatch.setattr(os, 'replace', plohoj_replace)
    with pytest.raises(OSError):
        B.zapisat_porogi(str(pf), {**PG.PO_UMOLCHANIYU, 'chas': 8})
    assert json.load(open(pf)) == PG.PO_UMOLCHANIYU and [p.name for p in tmp_path.iterdir()] == ['porogi.json']   # старый цел, временный убран


def test_ekran_porogov_pokazyvaet_otpechatok_i_poslednie_pravki_i_storozh_sverka(tmp_path):
    mir = Mir()
    p = puls_fajl(tmp_path)
    b, pf, zh = bot_porogi(tmp_path, mir, puls_file=str(p))
    sha = PG.otpechatok(PG.zagruzit(str(pf)))
    zh.write_text(json.dumps({'ts': T0.isoformat(), 'imya': 'chas', 'podpis': 'Час', 'bylo': 9, 'stalo': 10}) + '\n')
    b.obrabotat(cb('porogi'))
    assert ekran(mir).split('\n')[0] == '💰 <b>Пороги денег</b> · правок сегодня 1 из 5'                                  # правка в пределах суток считается
    b.obrabotat(cb('pg_ist', n=5))
    assert ekran(mir) == '📜 <b>История правок</b>\nср 23.12 12:00 · час 9 → 10 ✅' and knopki_dannye(mir) == ['porogi', 'menu']
    assert [k['text'] for r in ekran_knopki(mir) for k in r] == ['◀️ Назад', '🏠 Меню']
    b.obrabotat(cb('storozh', n=2))                                                       # в пульсе нет отпечатка (старый сторож) — строки про пороги нет
    assert 'Пороги: сторож' not in otvety(mir)[-1]
    json.dump({**json.load(open(p)), 'porogi_sha': sha}, open(p, 'w'))
    b.obrabotat(cb('storozh', n=3))
    assert 'сторож считает по тем же числам, что в файле' in otvety(mir)[-1]
    json.dump({**json.load(open(p)), 'porogi_sha': 'ff' * 32}, open(p, 'w'))
    b.obrabotat(cb('storozh', n=4))
    assert 'ещё считает по прежним' in otvety(mir)[-1]


def test_porogi_menyu_knopka_vozvrashchaet_v_menyu_i_spravka_opisyvaet_smenu(tmp_path):
    mir = Mir()
    b, _, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(cb('menu'))
    assert [k['callback_data'] for r in ekran_knopki(mir) for k in r] == GLAVNYE_KNOPKI                       # меню — правкой того же сообщения
    assert '✅ Подтвердить' in b.spravka() and '/set' in b.spravka()


# ── ослабление порога — через 15 минут, ужесточение сразу; контроллер и сторож читают один файл (директор 24.12) ───────────────────────────
@pytest.mark.parametrize('imya, bylo, stalo, zhdat', [
    ('chas', 10, 12, True), ('chas', 10, 8, False), ('mesyac', 2000, 1500, False), ('parallel.vm', 4, 5, True), ('potolki.gpu', 750, 700, False),
    ('storozh_puls_s', 120, 300, True),                                                   # больше = дольше терпим молчание сторожа — мягче
    ('rezerv', 120, 200, False), ('rezerv', 120, 100, True),                              # больше запас кредита — строже
    ('zapazdyvanie_dolya', 0.1, 0.2, False), ('balans_blok_dnej', 3, 2, True), ('srok_stop_dnej', 2, 3, False)])
def test_oslablyaet_tablica(imya, bylo, stalo, zhdat):
    assert B.oslablyaet(imya, bylo, stalo) is zhdat


def test_ozhidanie_15_minut_ne_pishet_srazu_pishet_po_istechenii_odin_raz(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 12'))
    assert ekran(mir) == ('✏️ <b>Час</b>\nБыло 10 → станет <b>12 долл. в час</b>.\n'
                          'Порог выше — значит, можно тратить больше, поэтому вступит через 15 минут, в 12:15.\nДо этого можно отменить.')
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    o = ekran(mir)
    assert mir.tg[-1][0] == 'editMessageText' and o == '⏳ <b>Вступит в 12:15</b>\nчас: 10 → 12 долл.\nДо этого можно отменить.' and knopki_dannye(mir)[0].startswith('pg_stop:')
    assert [k['text'] for r in ekran_knopki(mir) for k in r] == ['✖️ Отменить правку']
    assert json.load(open(pf))['chas'] == 10 and not zh.exists()                          # сразу — не пишем
    b.sejchas = lambda: T0 + timedelta(seconds=899)
    b.primenit_otlozhennye()
    assert json.load(open(pf))['chas'] == 10
    b.sejchas = lambda: T0 + timedelta(seconds=901)
    b.primenit_otlozhennye()
    assert json.load(open(pf))['chas'] == 12 and mir.tg[-1][0] == 'sendMessage'           # в срок — новое сообщение (правка не даёт уведомления)
    assert otvety(mir)[-1].startswith('✅ Порог «час» теперь 12 долл. (было 10) · вступил после 15 минут ожидания') and json.loads(open(zh).read())['zaderzhka'] is True
    n = len(mir.tg)
    b.primenit_otlozhennye()                                                              # второй раз ничего не делает
    assert len(mir.tg) == n and b._kv('porog_zhdet') is None


def test_ozhidanie_idyot_iz_opros_a_ne_tolko_ruchnym_vyzovom(tmp_path):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    sostoyanie = b._state = {}                                                            # как в службе: всё состояние бота — один словарь
    b.obrabotat(upd('/set chas 12'))
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    b.sejchas = lambda: T0 + timedelta(seconds=901)
    b.opros(sostoyanie)
    assert json.load(open(pf))['chas'] == 12


def test_ozhidanie_otmena_knopkoj_i_komandoj(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 12'))
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    tok = knopki_dannye(mir)[0][8:]
    b.obrabotat(cb('porogi', n=2))
    assert '⏳ Ждёт 15 минут: час 10 → 12 долл., вступит в 12:15' in ekran(mir) and 'pg_stop:' + tok in knopki_dannye(mir)
    b.obrabotat(cb('pg_stop:' + tok, n=3))
    assert vsplyvashka(mir) == 'Отменил — порог не менялся' and b._ozhidayushchaya() is None and 'Ждёт 15 минут' not in ekran(mir)
    b.sejchas = lambda: T0 + timedelta(seconds=2000)
    b.primenit_otlozhennye()
    assert json.load(open(pf))['chas'] == 10 and not zh.exists()
    b.obrabotat(cb('pg_stop:' + tok, n=4))                                                # повторно — уже не действует
    assert vsplyvashka(mir) == 'Эта кнопка уже не действует'
    b.sejchas = lambda: T0
    b.obrabotat(upd('/set chas 12', mid=9))
    b.obrabotat(cb('pg_da:' + zapros_id(mir), n=5))
    b.obrabotat(upd('/cancel', mid=10))
    assert b._ozhidayushchaya() is None


def test_ozhidanie_ujestochenie_idyot_srazu_a_vtoroe_oslablenie_otkaz(tmp_path):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 12'))
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    b.obrabotat(upd('/set gpt_sutki 5', mid=9))                                           # строже — разрешено и применяется сразу
    assert 'Порог ниже — вступит сразу' in ekran(mir)
    b.obrabotat(cb('pg_da:' + zapros_id(mir), n=2))
    assert json.load(open(pf))['gpt_sutki'] == 5 and json.load(open(pf))['chas'] == 10
    b.obrabotat(upd('/set sutki_myagko 80', mid=10))                                      # ещё одно ослабление, пока первое ждёт — отказ
    assert 'уже ждёт своих 15 минут' in otvety(mir)[-1] and b._kv('porog_do') is None


def test_sutki_gpu_z151_s1_strozhe_srazu_slabee_cherez_15_minut(tmp_path):
    """Z151-s1: предел видеокарт за сутки меняется кнопкой/`/set` как остальные пороги: ниже 30 — сразу, выше — только через 15 минут; на экране свой пункт."""
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set sutki_gpu 20', mid=9))
    assert 'Порог ниже — вступит сразу' in ekran(mir) and 'Видеокарты за сутки' in ekran(mir)
    b.obrabotat(cb('pg_da:' + zapros_id(mir), n=2))
    assert json.load(open(pf))['sutki_gpu'] == 20 and json.load(open(pf))['gpt_sutki'] == 20
    b.obrabotat(upd('/set sutki_gpu 25', mid=10))                                          # слабее — ждёт 15 минут
    assert 'вступит через 15 минут' in ekran(mir)
    b.obrabotat(cb('pg_da:' + zapros_id(mir), n=3))
    assert json.load(open(pf))['sutki_gpu'] == 20 and b._ozhidayushchaya() is not None        # файл пока прежний
    b.obrabotat(cb('porogi'))
    assert 'Видеокарты за 24 часа: предел 20 долл.' in ekran(mir)


def test_ozhidanie_porog_izmenilsya_poka_zhdali_ne_primenyaem(tmp_path):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 12'))
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    b.obrabotat(upd('/set chas 9', mid=9))                                                # владелец же ужесточил тот же порог
    b.obrabotat(cb('pg_da:' + zapros_id(mir), n=2))
    assert json.load(open(pf))['chas'] == 9
    b.sejchas = lambda: T0 + timedelta(seconds=901)
    b.primenit_otlozhennye()
    assert 'не применена' in otvety(mir)[-1] and json.load(open(pf))['chas'] == 9 and b._ozhidayushchaya() is None


def test_ozhidanie_predel_pravok_v_sutki_na_momente_primeneniya(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 12'))
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    zh.write_text(''.join(json.dumps({'ts': (T0 + timedelta(minutes=i)).isoformat(), 'imya': 'gpt_sutki', 'podpis': 'GPT', 'bylo': 20, 'stalo': 19}) + '\n'
                          for i in range(5)))
    b.sejchas = lambda: T0 + timedelta(seconds=901)
    b.primenit_otlozhennye()
    assert 'не применена' in otvety(mir)[-1] and '5 правок' in otvety(mir)[-1] and json.load(open(pf))['chas'] == 10


def test_ozhidanie_perezhivaet_perezapusk_i_ne_primenyaetsya_dvazhdy(tmp_path):
    """Ждущая смена лежит в состоянии бота (на диск): новый экземпляр бота с тем же состоянием применяет её один раз."""
    mir = Mir()
    sostoyanie, zapisi_s = {}, []
    b, pf, _ = bot_porogi(tmp_path, mir)
    b._state, b._sohranit = sostoyanie, lambda s: zapisi_s.append(json.dumps(s))
    b.obrabotat(upd('/set chas 12'))
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    zhivoe = json.loads(zapisi_s[-1])
    assert zhivoe['porog_zhdet']['imya'] == 'chas'
    mir2 = Mir()
    (tmp_path / 'b2').mkdir()
    b2, _ = bot(tmp_path / 'b2', mir2, porogi_file=str(pf), porogi_log=str(tmp_path / 'porogi-pravki.log'))
    b2._state, b2._sohranit = zhivoe, lambda s: None
    b2.sejchas = lambda: T0 + timedelta(seconds=901)
    b2.primenit_otlozhennye()
    b2.primenit_otlozhennye()
    assert json.load(open(pf))['chas'] == 12 and len([m for m in otvety(mir2) if 'Порог «час» теперь 12' in m]) == 1


def test_kontroller_i_storozh_chitayut_odin_fajl_i_otpechatok_sovpadaet(tmp_path):
    """Бот пишет файл → контроллер (`porogi.zagruzit`) и сторож (`remlab_guard.chitat`) по ПУТИ ИЗ ЮНИТОВ (ссылка /etc/remlab-guard.d/porogi.json →
    файл в папке бота) видят одни числа и один отпечаток; он же в сообщении бота."""
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    ssylka = tmp_path / 'remlab-guard.d' / 'porogi.json'
    ssylka.parent.mkdir()
    ssylka.symlink_to(pf)
    b.obrabotat(upd('/set chas 8'))
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    kontroller = PG.zagruzit(str(ssylka))
    storozh = RG.chitat(str(ssylka))
    assert kontroller == storozh and kontroller['chas'] == 8
    assert PG.otpechatok(kontroller) == RG.otpechatok(storozh) and ekran(mir).startswith('✅ Порог «час» теперь 8 долл.')
    for yunit in ('remlab-guard.service', os.path.join('remlab-guard.service.d', 'chtenie.conf')):    # сторож в юнитах читает именно этот путь
        t = open(os.path.join(KORNI, 'infra', 'azure-guard', yunit), encoding='utf-8').read()
        assert '--porogi /etc/remlab-guard.d/porogi.json' in t, yunit
    assert 'ln -sfn /etc/remlab-guard-porogi/porogi.json /etc/remlab-guard.d/porogi.json' in open(
        os.path.join(KORNI, 'infra', 'azure-guard', 'sudo-ustanovka.md'), encoding='utf-8').read()


# ── «☁️ Сервисы» (владелец TG 5267): расход по сервисам плана azure-01 § 2 — только из Cost Management и файла порогов ─────────────────────────
COST_KOLONKI = [{'name': n} for n in ('Cost', 'UsageDate', 'ServiceName', 'Meter', 'Currency')]


def cost_otvet(*stroki, nextlink=False, valyuta='USD', bez_kolonki_valyuty=False):
    """Ответ Cost Management: строки (цена, ГГГГММДД, сервис, счётчик); валюта — как её вернул бы Azure в колонке Currency."""
    kolonki = COST_KOLONKI[:-1] if bez_kolonki_valyuty else COST_KOLONKI
    svojstva = {'columns': kolonki, 'rows': [[c, int(d), s, m] + ([] if bez_kolonki_valyuty else [valyuta]) for c, d, s, m in stroki]}
    if nextlink:
        svojstva['nextLink'] = 'https://management.azure.com/next'
    return 200, {'properties': svojstva}


STROKI_COST = [(100.0, '20261201', 'Virtual Machines', 'NC24ads A100 v4 Spot'), (50.0, '20261222', 'Virtual Machines', 'NC24ads A100 v4 Spot'),
               (8.0, '20261223', 'Virtual Machines', 'NV18ads A10 v5 Spot'), (3.0, '20261222', 'Virtual Machines', 'D8as v5 Spot'),
               (12.0, '20261215', 'Azure OpenAI', 'gpt-6-luna Input Tokens'), (0.8, '20261222', 'Storage', 'Hot LRS Data Stored'),
               (0.2, '20261222', 'Storage', 'Cool LRS Data Stored'), (1.0, '20261222', 'Storage', 'P10 LRS Disk'),
               (4.0, '20261223', 'Bandwidth', 'Standard Data Transfer Out')]


def bot_servisy(tmp_path, mir):
    b, pf, _ = bot_porogi(tmp_path, mir, alerts_file=str(tmp_path / 'alerts.log'))
    kluch_u_storozha(tmp_path / 'etc-guard' / 'guard.env')
    return b, pf


@pytest.mark.parametrize('sluzhba, schetchik, n', [
    ('Virtual Machines', 'NC24ads A100 v4 Spot', 1), ('Virtual Machines', 'NV18ads A10 v5', 1), ('Virtual Machines', 'D8as v5 Spot', 2),
    ('Virtual Machines', 'B2s', 0), ('Virtual Machines', '', 0), ('Azure OpenAI', 'gpt Input', 3), ('Foundry Models', 'x', 3),
    ('Cognitive Services', 'Azure OpenAI tokens', 3), ('Cognitive Services', 'Read Pages', 0), ('Azure Document Intelligence', 'Read', 4),
    ('Cognitive Services', 'Document Intelligence Read', 4), ('Storage', 'Hot LRS Data Stored', 5), ('Storage', 'LRS Write Operations', 5),
    ('Storage', 'Cool LRS Data Stored', 6), ('Storage', 'Archive LRS Data Stored', 6), ('Storage', 'P10 LRS Disk', 0), ('Storage', 'Standard SSD Snapshots', 0),
    ('Container Registry', 'Standard Registry Unit', 7), ('Service Bus', 'Standard Base Unit', 8), ('Azure Monitor', 'Data Ingestion', 9),
    ('Log Analytics', 'x', 9), ('Key Vault', 'Operations', 10), ('Functions', 'Execution Time', 11), ('Azure Database for PostgreSQL', 'B2s', 12),
    ('Azure Container Apps', 'vCPU Duration', 13), ('Bandwidth', 'Data Transfer Out', 0), (None, None, 0)])
def test_servisy_nomer_servisa(sluzhba, schetchik, n):
    assert CZ.nomer_servisa(sluzhba, schetchik) == n


def test_servisy_tablica_plana_chetyrnadcat_strok_potolki_est_v_porogah():
    assert [s[0] for s in CZ.SERVISY] == list(range(1, 14)) + [0]
    assert {s[4] for s in CZ.SERVISY} <= set(PG.PO_UMOLCHANIYU['potolki'])                       # каждому сервису — потолок из файла порогов




def test_servisy_zapros_cost_gruppirovka_i_period(tmp_path):
    mir = Mir(cost_otvet=cost_otvet(*STROKI_COST))
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    z = mir.cost_zaprosy[0]
    assert z['type'] == 'ActualCost' and z['timeframe'] == 'Custom' and z['dataset']['granularity'] == 'Daily'
    assert [g['name'] for g in z['dataset']['grouping']] == ['ServiceName', 'Meter']
    assert z['timePeriod'] == {'from': '2026-12-01T00:00:00Z', 'to': '2026-12-23T23:59:59Z'}




def test_servisy_chuzhoj_chat_i_chuzhoj_nomer(tmp_path):
    mir = Mir(cost_otvet=cost_otvet(*STROKI_COST))
    b, _ = bot_servisy(tmp_path, mir)
    n = len(otvety(mir))
    b.obrabotat(upd('/servisy', ot=5))
    b.obrabotat(cb('sv:1', ot=5, n=2))
    assert len(otvety(mir)) == n and mir.cost_zaprosy == []                                     # чужим — тишина, в Azure не ходили
    b.obrabotat(cb('sv:99', n=3))
    b.obrabotat(cb('sv:x', n=4))
    assert mir.cost_zaprosy == []                                                              # такого сервиса нет — в Azure не ходим



# ── приёмка r5 по 23e8f7bcd: umask 077 юнита (C2), целые пороги, только ASCII-цифры ──────────────────────────────────────────────────────
@pytest.fixture
def umask_077():
    """Юнит remlab-guard-bot.service стартует с UmaskPrivate/UMask=077: новые файлы без прав «группа и прочие»; тест обязан идти при ней, а не при 022 раннера."""
    staroe = os.umask(0o077)
    try:
        yield
    finally:
        os.umask(staroe)


def test_umask_yunita_077_zapis_porogov_dayot_644_i_sverhu_i_poverh_starogo(tmp_path, umask_077):
    """Сторож и контроллер читают файл порогов под другими учётками → после записи он ОБЯЗАН быть 644 даже при umask 077 (явный chmod)."""
    put = str(tmp_path / 'porogi.json')
    B.zapisat_porogi(put, dict(PG.PO_UMOLCHANIYU))                                            # нового файла не было
    assert stat.S_IMODE(os.stat(put).st_mode) == 0o644
    os.chmod(put, 0o600)                                                                       # лежал закрытый (миграция/ручная правка)
    B.zapisat_porogi(put, dict(PG.PO_UMOLCHANIYU, chas=8))
    assert stat.S_IMODE(os.stat(put).st_mode) == 0o644 and json.load(open(put))['chas'] == 8
    assert sorted(os.listdir(tmp_path)) == ['porogi.json']                                    # временного файла не осталось


def test_umask_yunita_077_smena_poroga_iz_bota_do_konca_fajl_644(tmp_path, umask_077):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 8'))
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    assert ekran(mir).startswith('✅ Порог «час» теперь 8 долл.') and json.load(open(pf))['chas'] == 8
    assert stat.S_IMODE(os.stat(pf).st_mode) == 0o644
    kontroller, storozh = PG.zagruzit(str(pf)), RG.chitat(str(pf))
    assert kontroller == storozh and kontroller['chas'] == 8


def test_umask_yunita_077_bez_chmod_fajl_byl_by_600_testy_eto_lovyat(tmp_path, umask_077, monkeypatch):
    """Страховка самого теста (мутация): если убрать chmod, при umask 077 файл выходит 600 — значит, проверка выше действительно ловит пропажу chmod."""
    monkeypatch.setattr(os, 'chmod', lambda *a, **k: None)
    put = str(tmp_path / 'porogi.json')
    B.zapisat_porogi(put, dict(PG.PO_UMOLCHANIYU))
    assert stat.S_IMODE(os.stat(put).st_mode) == 0o600


@pytest.mark.parametrize('imya, tekst', [('parallel.vm', '2.5'), ('parallel.vm', '2,5'), ('parallel.gpu', '0.5'), ('parallel.vcpu', '60.5'),
                                         ('storozh_puls_s', '90.5'), ('schet_molchit_min', '30.5'), ('ceny_maks_ch', '12.5')])
def test_celye_porogi_drobnoe_otkaz(tmp_path, imya, tekst):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    do = pf.read_text()
    b.obrabotat(upd(f'/set {imya} {tekst}'))
    assert 'только целое число' in otvety(mir)[-1] and b._kv('porog_do') is None and pf.read_text() == do


def test_celye_porogi_celoe_s_nulyom_i_drobnye_gde_mozhno(tmp_path):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set parallel.vm 3.0'))                                                   # 3.0 — это 3
    assert 'Было 4 → станет <b>3 шт.</b>' in ekran(mir)
    b.obrabotat(cb('pg_da:' + zapros_id(mir)))
    assert json.load(open(pf))['parallel']['vm'] == 3 and isinstance(json.load(open(pf))['parallel']['vm'], int)
    for imya, tekst in (('chas', '7.5'), ('ci_ca_maks.vcpu', '0.5'), ('zhizn_ch.vm', '5.5'), ('zapazdyvanie_dolya', '0.2')):   # деньги, 0,5 ядра, часы, доля — дробные можно
        b.obrabotat(upd(f'/set {imya} {tekst}', mid=9))
        assert 'только целое' not in otvety(mir)[-1] and 'Подтвердить' in str(mir.tg[-1][1].get('reply_markup')), imya
        b.obrabotat(cb('pg_net:' + zapros_id(mir), n=3))


def test_celye_porogi_podmena_v_zaprose_ne_prohodit_pri_zapisi(tmp_path):
    """Защита второго рубежа: даже если в ждущем запросе оказалось дробное для целого порога, файл не пишется."""
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set parallel.vm 3'))
    tok = zapros_id(mir)
    zapros = b._kv('porog_do')
    zapros['stalo'] = 2.5
    do = pf.read_text()
    b.obrabotat(cb('pg_da:' + tok))
    assert 'не проходит проверку' in otvety(mir)[-1] and pf.read_text() == do


@pytest.mark.parametrize('tekst', ['٣', '٣.٥', '８', '²', '1٢', '𝟑'])
def test_chislo_tolko_ascii_cifry(tekst):
    assert B.chislo_iz_teksta(tekst) is None


def test_chislo_ascii_po_prezhnemu():
    assert B.chislo_iz_teksta('8') == 8 and B.chislo_iz_teksta('7,5') == 7.5 and B.chislo_iz_teksta(' 0.1 ') == 0.1 and B.chislo_iz_teksta('8.') is None


def test_set_s_arabskoj_ciforoj_otkaz_i_podskazka(tmp_path):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas ٨'))
    assert 'Как менять порог' in otvety(mir)[-1] and b._kv('porog_do') is None


def test_net_regexp_s_backslash_d_v_kode_azure():
    """Не \\d (в Python принимает цифры любых письменностей): в коде бота, сторожа и «что запущено» только [0-9]."""
    for put in (os.path.join('tools', 'azure', 'bot', 'klyuch_bot.py'), os.path.join('tools', 'azure', 'bot', 'chto_zapushcheno.py'),
                os.path.join('tools', 'azure', 'storozh', 'remlab_guard.py')):
        kod = open(os.path.join(KORNI, put), encoding='utf-8').read()
        for i, s in enumerate(kod.splitlines(), 1):
            assert not re.search(r"r['\"].*\\d", s.split('#')[0]), f'{put}:{i}: {s.strip()}'



# ── «🧾 Сервисы» по схеме дизайнера d1 § 4а (владелец TG 5267; директор 24.12): список, карточки, правка на месте, фунты → доллары, только чтение ──────
import servisy_ekran as SE  # noqa: E402

UCHETKA = dict(imya='remlab-openai-sc', tegi={'remlab-servis': 'gpt', 'remlab-sozdal': 'r4'},
               razv=[('gpt-6.3-astra', 'GlobalStandard', 60), ('gpt-6-luna', 'GlobalStandard', 1)])
RESURS = dict(resourceGroup='RemLab', location='swedencentral', razmer='', tir='', sost='', kolvo=None, min_repl=None, gb=None, sozdan='', start='',
              vid='', dostup='', zadanie='')


def resurs(imya, tip, **kw):
    return dict(RESURS, id=f'{G}/providers/{tip}/{imya}', name=imya, type=tip.lower(), **kw)


ARG_TRI = [resurs('remlab-openai-sc', 'Microsoft.CognitiveServices/accounts', vid='openai'),
           resurs('remlabfajly', 'Microsoft.Storage/storageAccounts', dostup='hot'),
           resurs('vm-cpu', 'Microsoft.Compute/virtualMachines', razmer='Standard_D8as_v5', sost='powerstate/running')]
TOKENY = dict(tokeny_sutki={'gpt-6.3-astra': (600_000, 150_000), 'gpt-6-luna': (2_000_000, 0)},   # цена короткого контекста (8/40 и 0,1): 4,80 + 6 = 10,80 и 0,20 долл.
              tokeny_chas={'gpt-6.3-astra': (100_000, 15_000), 'gpt-6-luna': (0, 0)})            # час: 0,80 + 0,60 = 1,40 долл.


def mir_servisy(**prava):
    p = dict(cost_otvet=cost_otvet(*STROKI_COST), uchetki=[UCHETKA], arg=ARG_TRI, provajdery={'microsoft.servicebus': 'Registered'}, **TOKENY)
    p.update(prava)
    return Mir(**p)


def ekran(mir):
    """Последний показанный экран: новое сообщение или правка на месте."""
    return [d['text'] for m, d in mir.tg if m in ('sendMessage', 'editMessageText')][-1]


def ekran_knopki(mir):
    for m, d in reversed(mir.tg):
        if m in ('sendMessage', 'editMessageText') and 'inline_keyboard' in (d.get('reply_markup') or {}):
            return d['reply_markup']['inline_keyboard']
    return []


def upd_spisok(b, mir):
    """Показать список заново (после карточки) и вернуть подделку, чтобы ekran() взял последний экран."""
    b.obrabotat(cb('servisy', n=9))
    return mir


def chisla_v_spiske(o):
    """Суммы строк списка («Имя — <b>N</b>», созданные и «сейчас не создан» с деньгами) и «Потрачено» из первой строки."""
    summa = 0.0
    for s in o.split('\n'):
        if s.startswith(('⚠️', '🛑', '✅', '❔', '⚪', '❗')):
            m = re.search(r' — <b>([0-9][0-9 ]*(?:,[0-9]+)?)</b>', s)
            summa += float(m.group(1).replace(' ', '').replace(',', '.')) if m else 0.0
    shapka = re.search(r'Потрачено ([0-9][0-9 ]*(?:,[0-9]+)?)', o)
    return summa, float(shapka.group(1).replace(' ', '').replace(',', '.')) if shapka else None


def test_spisok_krupno_potracheno_i_ostalos_tolko_sozdannye_summa_strok_ravna_mesyacu(tmp_path):
    mir = mir_servisy()
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir)
    assert o.split('\n') == [
        '🧾 <b>Потрачено 190 · осталось 1 810 долл.</b>',              # d1: от 10 — целым, чтобы жирная строка помещалась на 375
        'за декабрь, из 2000 · за 24 часа 23',                          # круг 3: итог за 24 часа не меньше любого сервиса (у GPT — счётчик 11 + остальные 12)
        '',
        '✅ Процессор — <b>3</b> · осталось 297',
        '✅ GPT — <b>23</b> · осталось 427',                             # месяц GPT = счёт до вчера (12) + счётчик за 24 часа (11): не меньше суток
        '✅ Файлы — <b>0,80</b> · осталось 119',
        '⚪ Видеокарты — <b>158</b> · удалены',      # создавали и удалили: деньги в счёте есть — в списке, иначе сумма строк не сойдётся
        '⚪ Копии — <b>0,20</b> · удалены',
        '✅ Прочее — <b>5</b> · осталось 120',
        '⚪ Не созданы: 8 — денег не тратят',
        '',
        'ср 23.12 12:00 · счёт отстаёт до суток']
    summa, potracheno = chisla_v_spiske(o)
    assert abs(summa - potracheno) < 0.011, (summa, potracheno)                      # схема «Для тестов r3»: сумма строк = месяц
    assert mir.tg[-1][1]['parse_mode'] == 'HTML' and 'фунт' not in o and 'Зачем' not in o and 'Сейчас' not in o      # минимум текста: фунты и «зачем» — в «Подробнее»


def test_spisok_knopki_sozdannye_potom_ne_sozdany_i_nizhnij_ryad(tmp_path):
    mir = mir_servisy()
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    ryady = ekran_knopki(mir)
    assert all(len(r) <= 2 for r in ryady) and all(len(k['text']) <= 20 for r in ryady for k in r)
    assert [k['callback_data'] for r in ryady for k in r] == ['sv:2', 'sv:3', 'sv:5', 'sv:1', 'sv:6', 'sv:0', 'sv_ne', 'sv_obn', 'menu']
    assert [k['text'] for r in ryady for k in r] == ['✅ Процессор', '✅ GPT', '✅ Файлы', '⚪ Видеокарты', '⚪ Копии', '✅ Прочее', '⚪ Не созданы · 8',
                                                     '🔄 Обновить', '🏠 Меню']
    assert [k['text'] for k in ryady[-1]] == ['🔄 Обновить', '🏠 Меню']


def test_knopki_pravyat_soobshchenie_na_meste_i_menyu_vozvrashchaet_menyu(tmp_path):
    mir = mir_servisy()
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(cb('servisy'))
    metod, d = mir.tg[-1]
    assert metod == 'editMessageText' and d['message_id'] == 100 and d['chat_id'] == B.VLADELEC and d['parse_mode'] == 'HTML'
    assert not otvety(mir) and any(m == 'answerCallbackQuery' for m, _ in mir.tg)                       # новых сообщений нет, «часики» сняты
    b.obrabotat(cb('sv:3', n=2))
    assert mir.tg[-1][0] == 'editMessageText' and ekran(mir).startswith('✅ <b>GPT — 23 · осталось 427</b>')
    assert [k['callback_data'] for r in ekran_knopki(mir) for k in r] == ['sv_obn:3', 'sv_inf:3', 'porogi', 'servisy', 'menu']
    assert [k['text'] for r in ekran_knopki(mir) for k in r] == ['🔄 Обновить', 'ℹ️ Подробнее', '💰 Пороги денег', '◀️ Назад', '🏠 Меню']
    b.obrabotat(cb('menu', n=3))
    assert mir.tg[-1][0] == 'editMessageText' and ekran(mir) == B.PRIVET_TEKST
    assert [k['callback_data'] for r in ekran_knopki(mir) for k in r] == GLAVNYE_KNOPKI


def test_pravka_ne_udalas_ekran_prihodit_novym_soobshcheniem_ne_izmeneno_ne_oshibka(tmp_path):
    mir = mir_servisy()
    b, _ = bot_servisy(tmp_path, mir)
    nast = b.tg

    def tg(metod, **kw):
        if metod == 'editMessageText':
            return 400, {'ok': False, 'description': 'Bad Request: message to edit not found'}
        return nast(metod, **kw)
    b.tg = tg
    b.obrabotat(cb('servisy'))
    assert otvety(mir) and otvety(mir)[-1].startswith('🧾 <b>Потрачено')
    mir2 = mir_servisy()
    (tmp_path / 'dva').mkdir()
    b2, _ = bot_servisy(tmp_path / 'dva', mir2)
    nast2 = b2.tg
    b2.tg = lambda metod, **kw: (400, {'ok': False, 'description': 'Bad Request: message is not modified'}) if metod == 'editMessageText' else nast2(metod, **kw)
    b2.obrabotat(cb('servisy'))
    assert not otvety(mir2)


def test_karta_gpt_tochnye_stroki_potracheno_ostalos_astra_i_luna(tmp_path):
    mir = mir_servisy()
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(cb('sv:3'))
    assert ekran(mir).split('\n') == [
        '✅ <b>GPT — 23 · осталось 427</b>', 'из 450 долл. за декабрь', '░░░░░░░░░░', '',
        'За 24 часа: 11 · осталось 9 из 20', '• Astra — 11 за 24 часа', '• Luna — 0,20 за 24 часа', '', 'ср 23.12 12:00']
    assert len(mir.metriki) == 2 and all('ProcessedPromptTokens' in u for u in mir.metriki)              # сутки (PT1H) и час (PT1M), месяц из счёта


def test_podrobnee_gpt_zachem_imya_modeli_istochniki_i_nazad_na_kartochku(tmp_path):
    mir = mir_servisy()
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(cb('sv_inf:3'))
    assert mir.tg[-1][0] == 'editMessageText'
    s = ekran(mir).split('\n')
    assert s[0] == 'ℹ️ <b>GPT — подробнее</b>' and s[1] == 'Azure OpenAI · remlab-openai-sc · Sweden Central'
    assert 'Зачем: описание товаров, сверка листов этажей, поиск похожих товаров' in s and 'Сейчас: около 1,40 долл./ч (за последний час)' in s
    assert '• Astra · <code>gpt-6.3-astra</code>' in s and '• Luna · <code>gpt-6-luna</code>' in s
    assert 'Цифры: за 24 часа — счётчик Azure, месяц — счёт Azure (до суток)' in s and not any('эмбеддинг' in x for x in s)
    assert [k['callback_data'] for r in ekran_knopki(mir) for k in r] == ['sv:3', 'menu']
    b.obrabotat(cb('sv:3'))
    assert ekran(mir).startswith('✅ <b>GPT — ')


def test_gpt_blizko_i_lymit_ishcherpan_pervye_stroki_i_udaleno_storozhem(tmp_path):
    mir = mir_servisy(tokeny_sutki={'gpt-6.3-astra': (2_000_000, 0), 'gpt-6-luna': (10_000_000, 0)})            # 16,00 + 1,00 = 17 из 20 = 85 %
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    assert ekran(mir).split('\n')[0] == '⚠️ <b>GPT за 24 часа: осталось 3 из 20</b>' and '⚠️ GPT — <b>29</b> · за 24 часа осталось 3 из 20' in ekran(mir)
    mir = mir_servisy(tokeny_sutki={'gpt-6.3-astra': (4_000_000, 0)})                                           # 32 из 20: исчерпан, развёртывания ещё есть
    (tmp_path / 'b').mkdir()
    b, _ = bot_servisy(tmp_path / 'b', mir)
    b.obrabotat(upd('/servisy'))
    assert ekran(mir).split('\n')[0] == '🛑 <b>GPT: за 24 часа 32 из 20 — стоп</b>'
    b.obrabotat(cb('sv:3'))
    k = ekran(mir).split('\n')
    assert k[0] == '🛑 <b>GPT: за 24 часа 32 из 20 — стоп</b>' and k[1] == '<b>потрачено 44 · осталось 406</b>'     # d1: «потрачено · осталось» под тревогой
    assert '🛑 GPT — <b>44</b> · за 24 часа 32 из 20' in ekran(upd_spisok(b, mir))
    mir = mir_servisy(tokeny_sutki={'gpt-6.3-astra': (4_000_000, 0)}, uchetki=[dict(UCHETKA, razv=[])])         # сторож снял развёртывания
    (tmp_path / 'c').mkdir()
    b, _ = bot_servisy(tmp_path / 'c', mir)
    with open(b.alerts_files[0], 'w', encoding='utf-8') as f:
        f.write(json.dumps(dict(ts='2026-12-23T11:20:00+00:00', stroka='❗ GPT: сутки 32.00 долл. ≥ 20 — снимаю развёртывания учётки remlab-openai-sc; вернуть: x')) + '\n')
    b.obrabotat(upd('/servisy'))
    assert ekran(mir).split('\n')[0] == '🛑 <b>GPT выключен сторожем</b>'
    b.obrabotat(cb('sv:3'))
    o = ekran(mir)
    assert o.split('\n')[0] == '🛑 <b>GPT выключен сторожем</b>'
    assert '⛔ Astra и Luna выключены сторожем в 11:20: за 24 часа 32 из 20. Вернёт директор, когда расход за 24 часа упадёт' in o
    assert o.split('\n')[1].startswith('<b>потрачено ')
    assert '• Astra' not in o and 'Развёрнуто:' not in o


def test_pri_trevoge_potracheno_i_ostalos_vtoroj_strokoj_vsegda(tmp_path):
    """Владелец (TG 5355, ❓50): тревога занимает первую строку, но «Потрачено · осталось» остаётся второй; нет цифр — строки нет, а не «0»."""
    for i, (imya, mir, pervaya) in enumerate((
            ('blizko', mir_servisy(tokeny_sutki={'gpt-6.3-astra': (2_000_000, 0), 'gpt-6-luna': (10_000_000, 0)}), '⚠️ <b>GPT за 24 часа: осталось 3 из 20</b>'),
            ('ischerpan', mir_servisy(tokeny_sutki={'gpt-6.3-astra': (4_000_000, 0)}), '🛑 <b>GPT: за 24 часа 32 из 20 — стоп</b>'))):
        d = tmp_path / imya
        d.mkdir()
        b, _ = bot_servisy(d, mir)
        b.obrabotat(upd('/servisy'))
        s = ekran(mir).split('\n')
        assert s[0] == pervaya, (imya, s[:3])
        assert s[1].startswith('🧾 <b>Потрачено ') and ' · осталось ' in s[1] and s[1].endswith(' долл.</b>', ), (imya, s[:3])
        assert s[2].startswith('за декабрь, из 2000'), (imya, s[:3])
    d = tmp_path / 'net-cifr'
    d.mkdir()
    mir = mir_servisy(cost_otvet=(403, {'error': {'code': 'AuthorizationFailed'}}))
    b, _ = bot_servisy(d, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir)
    assert o.split('\n')[0] == '❗ <b>Счёт Azure не читается — цифр нет</b>' and 'Потрачено' not in o        # цифр нет — строки нет
    d = tmp_path / 'net-kursa'
    d.mkdir()
    mir = mir_servisy(cost_otvet=cost_otvet(*STROKI_COST, valyuta='GBP'))
    b, _ = bot_servisy(d, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir)
    assert 'Потрачено' in o and 'фунтах' not in o.split(chr(10))[0]                               # курса нет совсем: сумма по запасному 1,34 — это «оценка» (Z113 2.3), а не «сумм нет»


def test_gpt_probnaya_zapis_saget_bi_ne_schitaetsya_snyatiem(tmp_path):
    mir = mir_servisy(uchetki=[dict(UCHETKA, razv=[])])                                        # развёртываний нет, а в журнале только «сняла бы» (пробный режим)
    b, _ = bot_servisy(tmp_path, mir)
    with open(b.alerts_files[0], 'w', encoding='utf-8') as f:
        f.write(json.dumps(dict(ts='2026-12-23T11:20:00+00:00', stroka='❗ GPT: x — сняла бы развёртывания учётки remlab-openai-sc')) + '\n')
    b.obrabotat(cb('sv:3'))
    o = ekran(mir)
    assert 'Развёрнуто: ничего — GPT сейчас денег не тратит' in o and 'удалено сторожем' not in o and o.startswith('✅ <b>GPT')


def test_gpt_metriki_ne_chitayutsya_net_dannyh_a_ne_nol_i_cost_ostaetsya(tmp_path):
    mir = mir_servisy(metriki_kod=403)
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(cb('sv:3'))
    o = ekran(mir)
    assert o.startswith('❔ <b>GPT — 12 · осталось 438</b>') and '❗ Счётчик GPT не читается — суточный лимит не проверяю. Чинит директор.' in o
    assert '0,00' not in o and 'Traceback' not in o and 'Сегодня' not in o
    b.obrabotat(upd('/servisy', mid=9))
    sp = ekran(mir).split('\n')
    assert sp[0] == '❗ <b>GPT: суточный лимит не проверяю</b>' and '❔ GPT — <b>12</b> · за 24 часа нет данных' in sp      # месяц из счёта остаётся


def test_ne_sozdany_odna_stroka_perechen_po_knopke_i_karta_ne_sozdannogo(tmp_path):
    mir = mir_servisy(cost_otvet=cost_otvet((12.0, '20261215', 'Azure OpenAI', 'gpt')), provajdery={'microsoft.servicebus': 'Registered'})
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir)
    assert '⚪ Не созданы: 10 — денег не тратят' in o.split('\n') and 'Образы' not in o and 'Видеокарты' not in o
    assert not [s for s in o.split('\n') if s.startswith('⚪') and re.search(r'[0-9]', s.replace('10', ''))]            # ни «0», ни выдуманных цифр у не созданных
    b.obrabotat(cb('sv_ne', n=2))
    p = ekran(mir).split('\n')
    assert mir.tg[-1][0] == 'editMessageText' and p[0] == '⚪ <b>Не созданы: 10 — денег не тратят</b>'
    assert 'Видеокарты — нужна заявка' in p and any(x.endswith(' — нужна кнопка в портале') and 'Образы' in x and 'Очередь' not in x for x in p)
    assert any(x.endswith(' — можно создать по вашему «да»') and 'Очередь' in x and 'Процессор' not in x for x in p)      # Service Bus уже включён
    assert [k['callback_data'] for r in ekran_knopki(mir) for k in r][-2:] == ['servisy', 'menu'] and ekran_knopki(mir)[0][0]['text'] == '⚪ Видеокарты'
    b.obrabotat(cb('sv:7', n=2))
    k = ekran(mir)
    assert k.split('\n')[:2] == ['⚪ <b>Образы — пока нет</b>', 'Денег не тратят'] and 'Microsoft.ContainerRegistry' in k and 'Register' in k
    assert [x['callback_data'] for r in ekran_knopki(mir) for x in r] == ['sv_ne', 'menu']                 # назад — к перечню, откуда пришли
    b.obrabotat(cb('sv:1', n=3))
    assert 'квота 0' in ekran(mir) and 'Денег не тратят' in ekran(mir) and 'Заявку подаёт директор — нужно ваше «да»' in ekran(mir)
    b.obrabotat(cb('sv:8', n=4))
    assert 'Можно создать сразу' in ekran(mir) and 'Microsoft.ServiceBus' not in ekran(mir)


def test_prochee_rasshifrovka_i_neznakomoe_vydeleno(tmp_path):
    mir = mir_servisy(cost_otvet=cost_otvet(*STROKI_COST, (9.0, '20261222', 'Strannyj Servis', 'x')))
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(cb('sv:0'))
    o = ekran(mir)
    assert o.split('\n')[0] == '❗ <b>Прочее — 14 · осталось 111</b>'
    assert 'диски 1 · трафик 4' in o and '❗ незнакомое: Strannyj Servis — 9 долл., разберёт директор' in o
    b.obrabotat(upd('/servisy', mid=9))
    assert '❗ Прочее — <b>14</b> · есть незнакомое' in ekran(mir)
    summa, potracheno = chisla_v_spiske(ekran(mir))
    assert abs(summa - potracheno) < 0.011                                                     # незнакомое попало в «Прочее», итог сошёлся


def test_funty_bez_kursa_net_dannyh_s_kursom_peresschet_i_podpis(tmp_path):
    mir = mir_servisy(cost_otvet=cost_otvet(*STROKI_COST, valyuta='GBP'))
    b, pf = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir)
    assert o.split('\n')[0].startswith('🧾 <b>Потрачено ') and 'Нет курса фунта' not in o and 'сумм нет' not in o     # курса нет — запасной 1,34 вместо «сумм нет» (Z113 2.3)
    b.obrabotat(cb('sv_inf:3', n=2))
    assert 'пересчитал по 1,34 долл. за фунт — оценка' in ekran(mir)                                # и честно подписано «оценка»
    b.obrabotat(upd('/servisy'))
    p = json.loads(pf.read_text())
    p['kurs_gbp'] = 1.25
    pf.write_text(json.dumps(p))
    b.obrabotat(cb('sv_obn', n=2))
    o = ekran(mir)
    assert o.split('\n')[0] == '🧾 <b>Потрачено 235 · осталось 1 765 долл.</b>' and 'ср 23.12 12:00 · счёт отстаёт до суток' in o
    assert '✅ GPT — <b>26</b> · осталось 424' in o.split('\n')                                    # 12 £ × 1,25 = 15 + счётчик за 24 часа 11
    summa, potracheno = chisla_v_spiske(o)
    assert abs(summa - potracheno) < 0.51                                                      # строки списка в целых от 100 — округление до долл.
    b.obrabotat(cb('sv_inf:3', n=2))
    assert 'Счёт Azure в фунтах, пересчитал по 1,25 долл. за фунт' in ekran(mir)
    mir3 = mir_servisy(cost_otvet=cost_otvet(*STROKI_COST, valyuta='EUR'))
    (tmp_path / 'e').mkdir()
    b3, _ = bot_servisy(tmp_path / 'e', mir3)
    b3.obrabotat(upd('/servisy'))
    assert ekran(mir3).split('\n')[0] == '❗ <b>Валюта счёта: EUR — сумм нет</b>'


def test_porog_pomenyali_posle_obnovit_novoe_chislo_i_schet_azure_ne_chashche_15_minut(tmp_path):
    mir = mir_servisy()
    b, pf = bot_servisy(tmp_path, mir)
    b.obrabotat(cb('sv:3'))
    assert 'За 24 часа: 11 · осталось 9 из 20' in ekran(mir)
    p = json.loads(pf.read_text())
    p['gpt_sutki'] = 40
    pf.write_text(json.dumps(p))
    b.obrabotat(cb('sv_obn', n=2))
    assert 'Счёт Azure обновлю в 12:15' in ekran(mir)
    b.obrabotat(cb('sv_obn:3', n=2))
    assert 'За 24 часа: 11 · осталось 29 из 40' in ekran(mir)
    assert len(mir.cost_zaprosy) == 1                                                          # счёт — из сохранённого, токены и ресурсы — заново
    b.sejchas = lambda: T0 + timedelta(minutes=16)
    b.obrabotat(cb('sv_obn', n=3))
    assert len(mir.cost_zaprosy) == 2 and 'Счёт Azure обновлю' not in ekran(mir)


def test_rashod_ne_chitaetsya_pervaya_stroka_i_net_dannyh_a_ne_nol(tmp_path):
    mir = mir_servisy(cost_otvet=(403, {'error': {'code': 'AuthorizationFailed'}}))
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir)
    assert o.split('\n')[0] == '❗ <b>Счёт Azure не читается — цифр нет</b>' and 'Потрачено' not in o
    assert o.split('\n')[1] == 'У сторожа нет прав на счёт. Чинит директор.' and '403' not in o and 'расходы не читаются' not in o   # код — только в «Подробнее»
    assert '❔ GPT — нет данных' in o.split('\n') and '0,00' not in o and ' 0 ' not in o
    b.obrabotat(cb('sv_inf:3', n=2))
    assert 'Счёт Azure не прочитан: расходы не читаются (код 403)' in ekran(mir)


def test_resursy_ne_chitayutsya_sozdan_neizvestno_znachok_vopros(tmp_path):
    mir = mir_servisy(arg_kod=500)
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir)
    assert o.split('\n')[0] == '❗ <b>Не вижу, что включено в Azure</b>' and 'цифры — из счёта' in o.split('\n')[1] and '⚪' not in o and '❔ Видеокарты' in o


def test_tolko_chtenie_v_azure_sekret_ne_pechataetsya(tmp_path):
    mir = mir_servisy()
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    for d in ('sv:3', 'sv_inf:3', 'sv_obn:3', 'sv_ne', 'sv:0', 'sv_inf:0'):
        b.obrabotat(cb(d, n=2))
    assert zapisi(mir) == [] and vse_zapisi(mir) == [] and NOVYJ not in vse_baity(mir, tmp_path)
    razresheno = ('Microsoft.CostManagement/query', 'Microsoft.ResourceGraph/resources')
    assert all(m == 'GET' or u.split('?')[0].endswith(razresheno) for m, u, _ in mir.vyzovy if u.startswith(B.ARM))


def test_servisy_net_klyucha_i_net_fajla_porogov(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir)
    assert o.split('\n')[0] == '❗ <b>Нет ключа Azure — цифр нет</b>' and 'Потрачено' not in o and 'ключа у сторожа нет' not in o
    assert not [1 for m, u, _ in mir.vyzovy if 'CostManagement' in u or 'ResourceGraph' in u]
    assert ekran_knopki(mir)[0] == [{'text': B.KNOPKA, 'callback_data': 'klyuch'}] and SE.KNOPKA_KLYUCH == B.KNOPKA     # кнопка первой, во всю ширину
    assert o.split('\n').count('') == 1 and o.split('\n')[-1] == 'ср 23.12 12:00'                                       # без лишних пустых строк и без курсива


def _pravki(mir):
    return [d['text'] for m, d in mir.tg if m == 'editMessageText']


def test_medlennye_ekrany_otvechayut_schitayu_srazu_a_s_kesham_net(tmp_path):
    """Владелец TG 709 (29.12): кнопки «не нажимаются или тормозят». «Что запущено» и «Сервисы» ходят в Azure (до 20 с) — при холодном кеше
    то же сообщение сперва правится на «⏳ Считаю…», потом на экран; кеш свежий — без «Считаю…», мгновенно."""
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    for kn, ekr in (('zapushcheno', b.pokazat_zapushcheno), ('servisy', b.pokazat_servisy)):
        mir.tg.clear()
        ekr(cb(kn)['callback_query'])
        p = _pravki(mir)
        assert len(p) >= 2 and p[0].startswith('⏳ <b>Считаю…</b>') and 'Считаю' not in p[-1], (kn, p)          # сперва «считаю», потом настоящий экран
    t = T0.timestamp()
    b._zp_kesh = (t, 'ЭКРАН', 'ПОДРОБНО')
    b._zh_kesh, b._sv_kesh = (t, {}), (t, {})
    mir.tg.clear()
    b.pokazat_zapushcheno(cb('zapushcheno')['callback_query'])
    assert _pravki(mir) == ['ЭКРАН'] and not b._zapushcheno_holodnoe(False) and b._zapushcheno_holodnoe(True)     # кеш свежий — одна правка; «Обновить» — холодное
    assert not b._servisy_holodnye(False) and b._servisy_holodnye(True)
    mir.tg.clear()
    b.pokazat_zapushcheno(None)                                                                                  # команда /zapushcheno — новое сообщение, «Считаю…» не нужно
    assert not _pravki(mir)


def test_fon_knopka_ne_zhdyot_azure_i_pokazyvaet_chto_est(tmp_path, monkeypatch):
    """Владелец TG 768 «нельзя тормозить»: чтение Azure — в фоне. Холодный кеш — ответ сразу «Читаю Azure…» (не ждёт 20 с), потом — данные с пометкой «от HH:MM»."""
    monkeypatch.setattr(B.Bot, 'FON', True)
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    ev = threading.Event()

    def medlenno(obnovit=False):
        ev.wait(10)
        return 'ЭКРАН', 'ПОДРОБНО'
    b._zapushcheno_dva = medlenno
    t0 = time.monotonic()
    b.pokazat_zapushcheno(cb('zapushcheno')['callback_query'])
    assert time.monotonic() - t0 < 1.0 and _pravki(mir)[-1].startswith('⏳ <b>Читаю Azure'), _pravki(mir)      # Azure «висит» 10 с, ответ — мгновенно
    assert b.__dict__['_fon_potoki']['zp'].is_alive()
    ev.set()
    b.__dict__['_fon_potoki']['zp'].join(5)
    mir.tg.clear()
    b.pokazat_zapushcheno(cb('zapushcheno')['callback_query'])
    p = _pravki(mir)[-1]
    assert p.startswith('ЭКРАН') and 'Данные от ' in p and 'Обновить' in p, p                                    # данные из фона, с пометкой времени


def test_fon_vtoroe_nazhatie_ne_zapuskaet_vtoroe_chtenie_i_servisy_tozhe(tmp_path, monkeypatch):
    """Пока фон читает Azure, повторные нажатия не плодят чтений; «Сервисы» — то же самое: ответ сразу, потом сохранённая картина."""
    monkeypatch.setattr(B.Bot, 'FON', True)
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    ev, chisla = threading.Event(), []

    def medlenno(obnovit=False):
        chisla.append(1)
        ev.wait(10)
        return 'ЭКРАН', 'ПОДРОБНО'
    b._zapushcheno_dva = medlenno
    for _ in range(3):
        b.pokazat_zapushcheno(cb('zapushcheno')['callback_query'])
    time.sleep(0.2)
    assert len(chisla) == 1                                                                                       # одно чтение на три нажатия
    ev.set()
    b.__dict__['_fon_potoki']['zp'].join(5)
    mir.tg.clear()
    t0 = time.monotonic()
    b.pokazat_servisy(cb('servisy')['callback_query'])
    assert time.monotonic() - t0 < 5.0
    b.__dict__['_fon_potoki']['sv'].join(10)                                                                      # фон дочитал «Сервисы» — следующий показ из него
    mir.tg.clear()
    b.pokazat_servisy(cb('servisy')['callback_query'])
    assert _pravki(mir) and 'Читаю Azure' not in _pravki(mir)[-1]


def test_fon_progrev_po_vremeni_raz_v_15_minut_i_ne_chashche(tmp_path, monkeypatch):
    monkeypatch.setattr(B.Bot, 'FON', True)
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    zapuski = []
    monkeypatch.setattr(b, '_fonom', lambda chto, obnovit=False: zapuski.append((chto, obnovit)) or True)
    b._progrev_po_vremeni()
    assert zapuski == [('zp', True), ('sv', True)]                      # сразу после запуска — оба экрана
    b._progrev_po_vremeni()
    assert len(zapuski) == 2                                           # в тот же момент второй раз — нет
    b.sejchas = lambda: T0 + timedelta(seconds=B.Bot.FON_PROGREV_S + 1)
    b._progrev_po_vremeni()
    assert len(zapuski) == 4


def test_fon_sekrety_pod_zamkom_i_zabyvayutsya():
    """Фон и основной опрос правят один список секретов — добавление и забывание идут под замком, токен бота остаётся."""
    b = B.Bot.__new__(B.Bot)
    b._token, b._sekrety = 'TOK', ['TOK']
    b._sekret('S1')
    b._sekret('S2')
    assert b._sekrety == ['TOK', 'S1', 'S2']
    b._zabyt('S1')
    assert b._sekrety == ['TOK', 'S2'] and b._SK_LOCK is B.Bot._SK_LOCK


def test_kurs_gbp_neobyazatelnyj_kluch_porogov_sovmestim_s_prezhnim_failom():
    assert PG.proverit(dict(PG.PO_UMOLCHANIYU)) == [] and PG.proverit(dict(PG.PO_UMOLCHANIYU, kurs_gbp=1.27)) == []
    for plohoj in (0.1, 9, '1.27', True, None, 0):
        assert PG.proverit(dict(PG.PO_UMOLCHANIYU, kurs_gbp=plohoj)), plohoj
    assert PG.proverit(dict(PG.PO_UMOLCHANIYU, drugoj=1))                                       # лишний чужой ключ — по-прежнему ошибка
    assert PG.kurs_gbp({'kurs_gbp': 1.27}) == 1.27 and PG.kurs_gbp({}) is None and PG.kurs_gbp({'kurs_gbp': True}) is None and PG.kurs_gbp(None) is None
    assert PG.otpechatok(dict(PG.PO_UMOLCHANIYU)) != PG.otpechatok(dict(PG.PO_UMOLCHANIYU, kurs_gbp=1.27))   # правка курса видна в отпечатке


@pytest.mark.parametrize('r, ozhid', [
    (dict(type='microsoft.compute/virtualmachines', razmer='Standard_NC24ads_A100_v4'), [1]),
    (dict(type='microsoft.compute/virtualmachines', razmer='Standard_NV18ads_A10_v5'), [1]),
    (dict(type='microsoft.compute/virtualmachines', razmer='Standard_D8as_v5'), [2]),
    (dict(type='microsoft.compute/virtualmachines', razmer='Standard_D8as_v5', zadanie='ci'), [13]),
    (dict(type='microsoft.compute/virtualmachinescalesets', razmer='Standard_D4as_v5'), [2]),
    (dict(type='microsoft.compute/virtualmachines', razmer='Standard_B2s'), []),
    (dict(type='microsoft.cognitiveservices/accounts', vid='openai'), [3]),
    (dict(type='microsoft.cognitiveservices/accounts', vid='formrecognizer'), [4]),
    (dict(type='microsoft.cognitiveservices/accounts', vid='documentintelligence'), [4]),
    (dict(type='microsoft.cognitiveservices/accounts', vid='speechservices'), []),
    (dict(type='microsoft.storage/storageaccounts', dostup='hot'), [5]),
    (dict(type='microsoft.storage/storageaccounts', dostup=''), [5]),
    (dict(type='microsoft.storage/storageaccounts', dostup='cool'), [6]),
    (dict(type='microsoft.containerregistry/registries'), [7]), (dict(type='microsoft.servicebus/namespaces'), [8]),
    (dict(type='microsoft.operationalinsights/workspaces'), [9]), (dict(type='microsoft.keyvault/vaults'), [10]),
    (dict(type='microsoft.web/sites', vid='functionapp,linux'), [11]), (dict(type='microsoft.web/sites', vid='app'), []),
    (dict(type='microsoft.dbforpostgresql/flexibleservers'), [12]), (dict(type='microsoft.app/managedenvironments'), [13]),
    (dict(type='microsoft.app/jobs'), [13]), (dict(type='microsoft.compute/disks'), []), (dict(type='microsoft.network/virtualnetworks'), [])])
def test_nomera_resursa_kakoj_servis_sozdan(r, ozhid):
    assert CZ.nomera_resursa(dict(RESURS, **r)) == ozhid


def test_sozdannost_schitaet_resursy_i_provajdery_chitayutsya_po_stranicam():
    rs = [dict(RESURS, type='microsoft.keyvault/vaults'), dict(RESURS, type='microsoft.keyvault/vaults'), dict(RESURS, type='microsoft.compute/disks')]
    assert CZ.sozdannost(rs) == {10: 2}

    class Az:
        def __init__(self):
            self.puti = []

        def zapros(self, method, base, path, body=None):
            self.puti.append(path)
            if 'stranica2' in path:
                return 200, {'value': [{'namespace': 'Microsoft.KeyVault', 'registrationState': 'NotRegistered'}]}
            return 200, {'value': [{'namespace': 'Microsoft.Web', 'registrationState': 'Registered'}], 'nextLink': CZ.ARM + '/subscriptions/x/providers?stranica2'}
    az = Az()
    assert CZ.provajdery(az, SUB) == {'microsoft.web': 'Registered', 'microsoft.keyvault': 'NotRegistered'} and len(az.puti) == 2
    assert CZ.provajdery(type('A', (), {'zapros': lambda self, *a, **k: (403, {})})(), SUB) is None


def test_den_i_znachki_formaty_schemy():
    assert SE.den(1996.6) == '1 996,60' and SE.den(1996.6, False) == '1 997'
    assert SE.den(6.2) == '6,20' and SE.den(0.004) == 'меньше 0,01' and SE.den(None) == 'нет данных' and SE.den(318, False) == '318' and SE.den(318) == '318,00'
    assert SE.v_dollary(10, 'USD', None) == 10 and SE.v_dollary(10, 'GBP', 1.3) == 13 and SE.v_dollary(10, 'GBP', None) is None and SE.v_dollary(10, None, 1.3) is None
    assert SE.shkala(71) == '▓▓▓▓▓▓▓░░░' and SE.shkala(None) == '░' * 10 and SE.shkala(250) == '▓' * 10
    assert SE.sklon(1, ('сервис', 'сервиса', 'сервисов')) == '1 сервис' and SE.sklon(3, ('сервис', 'сервиса', 'сервисов')) == '3 сервиса'
    assert SE.sklon(11, ('сервис', 'сервиса', 'сервисов')) == '11 сервисов'


# ── правки d1 кругов 1–2 (24.12): суммы, «за 24 часа», месяц не меньше суток, «удалены»/«пока нет», ❔, склонение ──────────────────────────────────────
@pytest.mark.parametrize('x, ozhid', [(179.0, '179'), (1821.0, '1 821'), (9.999, '10'), (10.4, '10'), (99.5, '100'), (3.0, '3'), (0.8, '0,80'), (3.4, '3,40'),
                                      (0.004, 'меньше 0,01'), (0.0, 'меньше 0,01'), (None, 'нет данных'), (1996.6, '1 997')])
def test_kr_summy_ot_10_celym_menshe_10_s_kopejkami_tolko_esli_est(x, ozhid):
    assert SE.kr(x) == ozhid
    assert SE.den(3.0) == '3,00' and SE.den(1996.6) == '1 996,60'                                  # «Подробнее» и старые места — с копейками, как было


def test_mesyac_gpt_ne_menshe_sutok_schet_otstaet(tmp_path):
    """Счёт Azure опаздывает: месяц GPT = большее из «счёт за месяц» и «счёт до вчера + счётчик за 24 часа»; на ту же разницу растёт итог (d1, круг 1 п. 5)."""
    mir = mir_servisy(cost_otvet=cost_otvet((2.0, '20261215', 'Azure OpenAI', 'gpt-6-luna Input Tokens'), (3.0, '20261222', 'Azure OpenAI', 'x')))
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir).split('\n')
    # счёт до вчера = 2 (вчерашние 3 долл. в нём уже есть и в «до вчера» не входят), счётчик 11 → 13; месяц по счёту 5 < 13
    assert any(s.startswith('✅ GPT — <b>13</b>') for s in o), o
    summa, potracheno = chisla_v_spiske(ekran(mir))
    assert abs(summa - potracheno) < 0.011 and potracheno >= 11                                    # месяц ≥ 24 часа, сумма строк равна итогу
    mir2 = mir_servisy(cost_otvet=cost_otvet((50.0, '20261215', 'Azure OpenAI', 'gpt-6-luna Input Tokens')))
    (tmp_path / 'b').mkdir()
    b2, _ = bot_servisy(tmp_path / 'b', mir2)
    b2.obrabotat(upd('/servisy'))
    assert any(s.startswith('✅ GPT — <b>61</b>') for s in ekran(mir2).split('\n'))              # 50 + 11: счёт тоже не больше, чем «до вчера + 24 часа»


def test_karta_videokarty_udaleny_bez_nuzhnykh_strok_i_processor_odna_mashina(tmp_path):
    mir = mir_servisy()
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(cb('sv:1'))
    k = ekran(mir).split('\n')
    assert k[0].startswith('⚪ <b>Видеокарты') or k[0].startswith('✅ <b>Видеокарты') or k[0].startswith('⚠️ <b>Видеокарты'), k
    assert 'Удалены — больше не тратят' in k and 'Сейчас: нет данных' not in k and not any('Сейчас не создан' in s for s in k)
    b.obrabotat(cb('sv:2', n=2))
    k = ekran(mir).split('\n')
    assert 'Сейчас работает 1 машина' in k                                                          # склонение: 1 машина, не «1 машин»
    assert k.count('') == 2 and k[-2] == '' and k[-1] == 'ср 23.12 12:00'                         # одна пустая строка перед временем и одна после шкалы


def test_sklon_mashin():
    assert [SE.sklon(n, SE.EDINICY[2]) for n in (1, 2, 5, 11, 21)] == ['1 машина', '2 машины', '5 машин', '11 машин', '21 машина']


def test_znachok_tolko_po_cifre_net_cifry_vopros(tmp_path):
    mir = mir_servisy(cost_otvet=cost_otvet((12.0, '20261215', 'Azure OpenAI', 'gpt')))
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir).split('\n')
    assert not any(s.startswith('✅') and 'нет данных' in s for s in o)
    knopki = [k['text'] for r in ekran_knopki(mir) for k in r]
    assert '❔ Процессор' in knopki and not [k for k in knopki if k.startswith('✅') and k != '✅ GPT']      # у Процессора цифры нет — вопрос на кнопке, не галочка
    mir2 = mir_servisy(cost_otvet=(403, {'error': {'code': 'AuthorizationFailed'}}))
    (tmp_path / 'b').mkdir()
    b2, _ = bot_servisy(tmp_path / 'b', mir2)
    b2.obrabotat(upd('/servisy'))
    assert not any(k['text'].startswith('✅') for r in ekran_knopki(mir2) for k in r)             # ни одной зелёной галочки без цифры
    b2.obrabotat(cb('sv:2', n=2))
    k = ekran(mir2).split('\n')
    assert k[0].startswith('❔ <b>Процессор') and not k[0].startswith('✅')


def test_karta_neizvestnogo_rashoda_bez_povtorov(tmp_path):
    mir = mir_servisy(cost_otvet=cost_otvet((12.0, '20261215', 'Azure OpenAI', 'gpt')))
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(cb('sv:2'))
    k = ekran(mir).split('\n')
    assert k[0] == '❔ <b>Процессор — расход не пришёл</b>' and k[1] == 'лимит 300 долл. за декабрь · счёт отстаёт до суток'
    assert 'Сейчас работает 1 машина' in k and sum('расход не пришёл' in s for s in k) == 1 and 'Сейчас: нет данных' not in k


def test_gpt_karta_blizko_potracheno_ostalos_pod_trevogoj_i_za_24_chasa_vezde(tmp_path):
    mir = mir_servisy(tokeny_sutki={'gpt-6.3-astra': (2_000_000, 0), 'gpt-6-luna': (10_000_000, 0)})            # 17 из 20
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(cb('sv:3'))
    o = ekran(mir)
    k = o.split('\n')
    assert k[0] == '⚠️ <b>GPT за 24 часа: осталось 3 из 20</b>' and k[1] == '<b>потрачено 29 · осталось 421</b>'
    assert 'Сегодня' not in o and 'сегодня' not in o                                                 # везде «за 24 часа»: строка, карточка, тревога, «Подробнее»
    b.obrabotat(cb('sv_inf:3', n=2))
    assert 'Сегодня' not in ekran(mir) and 'сегодня' not in ekran(mir)


def test_proverka_ne_gasit_kartochku_gpt_bez_schetchika_i_ne_obeshchaet_chego_net(tmp_path):
    mir = mir_servisy(metriki_kod=403)
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    o = ekran(mir)
    assert o.split('\n')[0].startswith('❗ <b>GPT: суточный лимит не проверяю') and 'Потрачено' in o       # цифры месяца остаются, а слепота названа первой строкой
    assert 'Директор уже знает' not in o                                                              # обещаем только то, что сторож делает: «Чинит директор»


@pytest.mark.parametrize('kod, ozhid', [(403, 'У сторожа нет прав на счёт. Чинит директор.'), (401, 'У сторожа нет прав на счёт. Чинит директор.'),
                                        (429, 'Azure просит подождать — счёт прочитаю позже.'), (503, 'Azure сейчас не отвечает — счёт прочитаю позже.'),
                                        (418, None)])
def test_schet_ne_chitaetsya_prostymi_slovami_bez_kodov_na_ekrane(tmp_path, kod, ozhid):
    mir = mir_servisy(cost_otvet=(kod, {'error': {'code': 'X'}}))
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(upd('/servisy'))
    s = ekran(mir).split('\n')
    assert s[0] == '❗ <b>Счёт Azure не читается — цифр нет</b>'
    assert (s[1] == ozhid) if ozhid else (s[1] == '')                                                 # неизвестный код — без выдуманной причины и без номера
    assert str(kod) not in ekran(mir) and 'код' not in ekran(mir)                                     # номер — только в «Подробнее» и журнале
    b.obrabotat(cb('sv_inf:2', n=2))
    assert f'(код {kod})' in ekran(mir)


# ── «💰 Пороги денег» (схема дизайнера d1 § 5, поручение директора 25.12): экран, правка на месте, история, одноразовая кнопка ────────────────────────
def test_porogi_deneg_nazvanie_odno_v_menyu_i_na_ekrane(tmp_path):
    """Название кнопки в меню и заголовок экрана — одни и те же слова (схема d1: «💰 Пороги денег»); старые команды понимаются."""
    assert B.KNOPKA_POROGI == '💰 Пороги денег' and B.KNOPKA_POROGI in B.KOMANDY and '/porogi' in B.KOMANDY
    mir = Mir()
    b, _, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/start'))
    assert ('💰 Пороги денег', 'porogi') in [(k['text'], k['callback_data']) for r in ekran_knopki(mir) for k in r]
    for komanda in ('/porogi', B.KNOPKA_POROGI):
        b.obrabotat(upd(komanda, mid=9))
        assert ekran(mir).split(' · ')[0] == '💰 <b>Пороги денег</b>'


def test_porogi_deneg_ekran_pokazyvaet_rashod_iz_sluzhebnogo_scheta_posle_servisov(tmp_path):
    """Месяц и сутки — из счёта, который уже прочитан для «Сервисов» (новых запросов к Azure экран порогов не делает); без него — только пороги."""
    mir = Mir(cost_otvet=cost_otvet(*STROKI_COST))
    b, _ = bot_servisy(tmp_path, mir)
    b.obrabotat(cb('porogi'))
    assert mir.cost_zaprosy == [] and 'Месяц: потолок 2000 долл.' in ekran(mir) and 'Сутки: больше 75' in ekran(mir)
    b.obrabotat(upd('/servisy'))
    n = len(mir.cost_zaprosy)
    b.obrabotat(cb('porogi', n=2))
    o = ekran(mir).split('\n')
    assert len(mir.cost_zaprosy) == n == 1                                                  # счёт не перечитывали
    assert o[1] == 'Месяц: 179 из 2000 долл.' and o[3] == 'Сутки: 12 из 75 — выключу виновника · 110 — останавливаю всё'
    b.sejchas = lambda: T0 + timedelta(hours=2)                                              # прочитанному счёту больше часа — не выдаём за свежий
    b.obrabotat(cb('porogi', n=3))
    assert 'Месяц: потолок 2000 долл.' in ekran(mir) and '179' not in ekran(mir)


def test_porogi_deneg_otmena_vvoda_vozvrashchaet_ekran_na_meste_i_sbrasyvaet_ozhidanie(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(cb('pg:sutki_myagko'))
    assert ekran(mir) == '✏️ <b>Сутки — сейчас 75 долл.</b>\nПришлите новое число: больше 0, не больше 150.' and b._kv('porog_vvod')
    b.obrabotat(cb('pg_otm', n=2))
    assert mir.tg[-1][0] == 'editMessageText' and ekran(mir).startswith('💰 <b>Пороги денег</b>') and b._kv('porog_vvod') is None
    b.obrabotat(upd('90', mid=9))                                                            # число без вопроса — просто число
    assert 'Не понял' in otvety(mir)[-1] and json.load(open(pf))['sutki_myagko'] == 75 and not zh.exists()


def test_porogi_deneg_otmena_pod_bylo_stanet_gasit_zapros_i_vozvrashchaet_ekran(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(cb('pg:sutki_myagko'))
    b.obrabotat(upd('90', mid=9))
    assert ekran(mir) == ('✏️ <b>Сутки</b>\nБыло 75 → станет <b>90 долл. в сутки</b>.\n'
                          'Порог выше — значит, можно тратить больше, поэтому вступит через 15 минут, в 12:15.\nДо этого можно отменить.')
    tok = zapros_id(mir)
    b.obrabotat(cb('pg_net:' + tok, n=2))
    assert vsplyvashka(mir) == 'Отменил — порог не менялся' and ekran(mir).startswith('💰 <b>Пороги денег</b>') and b._kv('porog_do') is None
    b.obrabotat(cb('pg_da:' + tok, n=3))                                                     # нажатая после отмены «Подтвердить» — устарела
    assert vsplyvashka(mir).startswith('Подтверждение устарело') and json.load(open(pf))['sutki_myagko'] == 75 and not zh.exists()


@pytest.mark.parametrize('dannye', ['pg_ist', 'pg_otm', 'pg_stop:abc', 'pg_net:abc', 'pg_da:abc', 'pg:chas'])
def test_porogi_deneg_chuzhoj_nazhatie_tishina(tmp_path, dannye):
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    for c in (cb(dannye, ot=12345), cb(dannye, chat=-100500, tip='group'), cb(dannye, ot=1, chat=95903801)):
        b.obrabotat(c)
    assert mir.tg == [] and [m for m, u, _ in mir.vyzovy] == [] and json.load(open(pf)) == PG.PO_UMOLCHANIYU


def test_porogi_deneg_pereslannoe_podtverzhdenie_ne_prohodit(tmp_path):
    """Кнопку «Подтвердить» нажал владелец, но не в личном чате (переслал сообщение в группу) — порог не меняется, ответа нет."""
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 8'))
    tok = zapros_id(mir)
    n = len(mir.tg)
    b.obrabotat(cb('pg_da:' + tok, chat=-100500, tip='group'))
    assert len(mir.tg) == n and json.load(open(pf))['chas'] == 10 and b._kv('porog_do')['id'] == tok


def test_porogi_deneg_istoriya_novye_sverkhu_ne_bolshe_20_i_pustaya(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(cb('pg_ist'))
    assert ekran(mir) == '📜 <b>История правок</b>\nПравок ещё не было' and knopki_dannye(mir) == ['porogi', 'menu']
    zapisi_ = [{'ts': (T0 - timedelta(days=20) + timedelta(hours=i)).isoformat(), 'imya': 'sutki_myagko' if i % 2 else 'chas', 'podpis': 'x', 'bylo': 70 + i,
                'stalo': 71 + i} for i in range(25)]                                             # журнал растёт вниз: последняя строка — самая новая
    zh.write_text(''.join(json.dumps(z) + '\n' for z in zapisi_))
    b.obrabotat(cb('pg_ist', n=2))
    stroki = ekran(mir).split('\n')
    assert stroki[0] == '📜 <b>История правок</b>' and len(stroki) == 1 + 20
    assert stroki[1] == 'пт 04.12 12:00 · час 94 → 95 ✅' and stroki[-1] == 'чт 03.12 17:00 · сутки 75 → 76 ✅'      # новые сверху, старше двадцатой — не показываем
    zh.write_text(json.dumps({'ts': '2026-12-23T18:02:00+00:00', 'imya': 'chas', 'podpis': 'Час', 'bylo': 10, 'stalo': 8}) + '\n'
                  + json.dumps({'ts': '2026-12-24T10:58:00+00:00', 'imya': 'sutki_myagko', 'podpis': 'Сутки', 'bylo': 75, 'stalo': 90}) + '\n')
    b.obrabotat(cb('pg_ist', n=3))
    assert ekran(mir) == '📜 <b>История правок</b>\nчт 24.12 10:58 · сутки 75 → 90 ✅\nср 23.12 18:02 · час 10 → 8 ✅'


def test_porogi_deneg_pravok_segodnya_schitayutsya_v_zagolovke_i_sema_5_predel(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    zh.write_text(''.join(json.dumps({'ts': (T0 - timedelta(hours=i + 1)).isoformat(), 'imya': 'chas', 'podpis': 'Час', 'bylo': 9, 'stalo': 10}) + '\n' for i in range(3)))
    b.obrabotat(cb('porogi'))
    assert ekran(mir).split('\n')[0] == '💰 <b>Пороги денег</b> · правок сегодня 3 из 5'


def test_porogi_deneg_podpisi_i_ostalnye_porogi_po_set_ostayutsya(tmp_path):
    """Кнопок на экране 7 (Z151-s1: плюс «Видеокарты за сутки»); остальные пороги — только `/set имя число`, тот же коридор и то же подтверждение (чтобы ничего из прежнего не пропало)."""
    assert len(B.KNOPKI_POROGOV) == 7 and set(B.KNOPKI_POROGOV) <= set(B.PODPISI_POROGOV)
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    for imya, chislo in (('rezerv', 130), ('potolki.gpu', 700), ('zhizn_ch.vm', 5), ('storozh_puls_s', 200)):
        b.obrabotat(upd(f'/set {imya} {chislo}', mid=30))
        assert '✅ Подтвердить' in str(mir.tg[-1][1].get('reply_markup')) and ekran(mir).startswith('✏️ <b>'), imya
        b.obrabotat(cb('pg_net:' + zapros_id(mir), n=3))


def test_porogi_deneg_vsplyvashka_i_chasiki_odin_otvet_na_nazhatie(tmp_path):
    """На одно нажатие — один answerCallbackQuery (со всплывашкой или пустой), «часики» снимаются всегда, и на ошибках тоже."""
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(upd('/set chas 8'))
    tok = zapros_id(mir)
    mir.tg.clear()
    b.obrabotat(cb('pg_da:' + tok))
    assert [m for m, _ in mir.tg].count('answerCallbackQuery') == 1
    mir.tg.clear()
    b.obrabotat(cb('pg_da:' + tok, n=2))
    assert [m for m, _ in mir.tg].count('answerCallbackQuery') == 1 and vsplyvashka(mir).startswith('Подтверждение устарело')
    mir.tg.clear()
    b.obrabotat(cb('pg_ist', n=3))
    assert [m for m, _ in mir.tg].count('answerCallbackQuery') == 1 and vsplyvashka(mir) == ''


def test_porogi_deneg_zaprosy_sluzhebnye_nazvaniya_bez_slov_koda(tmp_path):
    """Простые слова: на экранах порогов нет ни имён из кода (sutki_myagko, pg_), ни «sha», ни «Отпечаток»."""
    mir = Mir()
    b, pf, _ = bot_porogi(tmp_path, mir)
    vse = []
    for d in ('porogi', 'pg:mesyac', 'pg:parallel.gpu', 'pg_otm', 'pg_ist'):
        b.obrabotat(cb(d, n=len(vse) + 1))
        vse.append(ekran(mir))
    b.obrabotat(upd('/set chas 12'))
    vse.append(ekran(mir))
    for s in vse:
        assert not re.search(r'sutki_|chas\b|_zhestko|parallel|sha|pg_|Отпечат', re.sub(r'<[^>]+>', '', s)), s


# ── круг 3 дизайнера d1 (z113-servisy-3.md): «за 24 часа», жирное ≤36, порядок, «Не созданы», удалённые ──────────────────────────────

SCENARII_SERVISOV = {
    'obychnoe': dict(),
    'gpt-blizko': dict(tokeny_sutki={'gpt-6.3-astra': (2_000_000, 0), 'gpt-6-luna': (10_000_000, 0)}),
    'gpt-ischerpan': dict(tokeny_sutki={'gpt-6.3-astra': (4_000_000, 0)}),
    'gpt-vykluchen': dict(tokeny_sutki={'gpt-6.3-astra': (4_000_000, 0)}, uchetki=[dict(UCHETKA, razv=[])]),
    'gpt-net-dannyh': dict(metriki_kod=403),
    'neznakomoe': dict(cost_otvet=cost_otvet(*STROKI_COST, (9.0, '20261222', 'Strannyj Servis', 'x'))),
    'bez-kursa': dict(cost_otvet=cost_otvet(*STROKI_COST, valyuta='GBP')),
    'valyuta-eur': dict(cost_otvet=cost_otvet(*STROKI_COST, valyuta='EUR')),
    'rashod-ne-chitaetsya': dict(cost_otvet=(403, {'error': {'code': 'AuthorizationFailed'}})),
    'resursy-ne-chitayutsya': dict(arg_kod=500),
    'rashod-ne-prishel': dict(cost_otvet=cost_otvet((12.0, '20261215', 'Azure OpenAI', 'gpt'))),
}


def vse_ekrany_servisov(tmp_path, imya, prava):
    """Все экраны «Сервисов» одного сценария (список, карточки, «Подробнее», «Не созданы») — тексты как увидит владелец."""
    d = tmp_path / imya
    d.mkdir()
    mir = mir_servisy(**prava)
    b, _ = bot_servisy(d, mir)
    out = {}
    b.obrabotat(upd('/servisy'))
    out['список'] = ekran(mir)
    for i, n in enumerate(range(0, 10)):
        b.obrabotat(cb(f'sv:{n}', n=10 + i))
        out[f'карточка {n}'] = ekran(mir)
        b.obrabotat(cb(f'sv_inf:{n}', n=30 + i))
        out[f'подробнее {n}'] = ekran(mir)
    b.obrabotat(cb('sv_ne', n=50))
    out['не созданы'] = ekran(mir)
    return out, mir


def zhirnye(o):
    return [re.sub(r'<[^>]+>', '', html.unescape(x)) for x in re.findall(r'<b>(.*?)</b>', o)]


def test_zhirnaya_stroka_ne_dlinnee_36_znakov_na_vseh_ekranah_vseh_sostoyanij(tmp_path):
    """d1, круг 3 п. 2: на телефоне 375 жирная строка с значком помещается в одну строку, если в ней не больше 36 знаков. «Имя — N» в списке — часть строки, не заголовок."""
    nashli = 0
    for imya, prava in SCENARII_SERVISOV.items():
        ekrany, _ = vse_ekrany_servisov(tmp_path, imya, prava)
        for gde, o in ekrany.items():
            pervaya = o.split('\n')[0]
            for s in o.split('\n'):
                if not s.startswith(('✅', '⚠️', '🛑', '❗', '❔', '⚪', '🧾', 'ℹ️')) and '<b>' not in s[:3]:
                    continue
                if gde == 'список' and s.startswith(('✅', '⚠️', '🛑', '❗', '❔', '⚪')) and s is not pervaya and ' — <b>' in s:
                    continue                                                       # строка списка: «Имя — <b>N</b> · …» — жирное там одно число
                for z in zhirnye(s):
                    nashli += 1
                    assert len(z.replace('\ufe0f', '')) <= 36, (imya, gde, z)
    assert nashli > 100


def chislo(s):
    return float(s.replace(' ', '').replace(',', '.'))


def test_itog_za_24_chasa_ne_menshe_lyubogo_servisa(tmp_path):
    """d1, круг 3 п. 1: «за 24 часа» в итоге — не меньше расхода за 24 часа у каждого сервиса (как месяц у GPT)."""
    for imya in ('obychnoe', 'gpt-blizko', 'gpt-ischerpan', 'neznakomoe'):
        ekrany, _ = vse_ekrany_servisov(tmp_path, imya, SCENARII_SERVISOV[imya])
        m = re.search(r'· за 24 часа ([0-9 ]+(?:,[0-9]+)?)\n', ekrany['список'])
        assert m and 'сегодня' not in ekrany['список'].lower(), (imya, ekrany['список'])
        itog = chislo(m.group(1))
        nashli = 0
        for n in range(0, 10):
            k = ekrany[f'карточка {n}']
            mm = re.search(r'За 24 часа: ([0-9 ]+(?:,[0-9]+)?)', k)
            if mm:
                nashli += 1
                assert chislo(mm.group(1)) <= itog + 0.011, (imya, n, mm.group(1), itog)
        assert nashli >= (2 if imya == "obychnoe" else 1), imya


def test_gpt_za_24_chasa_v_itoge_kak_v_schetchike_a_ne_kak_v_schete(tmp_path):
    """Кадры 27/29/31 d1: итог «сегодня 12», а у GPT за 24 часа 17 — так быть не должно."""
    ekrany, _ = vse_ekrany_servisov(tmp_path, 'gpt-blizko', SCENARII_SERVISOV['gpt-blizko'])
    assert 'осталось 3 из 20' in ekrany['карточка 3']
    m = re.search(r'· за 24 часа ([0-9 ]+)\n', ekrany['список'])
    assert m and chislo(m.group(1)) >= 17


def test_udalennye_servisy_bez_za_24_chasa_i_bez_segodnya(tmp_path):
    """d1, круг 3 п. 3: «Удалены — больше не тратят» и «Сегодня: 8 долл.» спорят; время удаления неизвестно — строки про сутки у удалённых нет."""
    ekrany, _ = vse_ekrany_servisov(tmp_path, 'obychnoe', SCENARII_SERVISOV['obychnoe'])
    k = ekrany['карточка 1']
    assert 'Удалены — больше не тратят' in k and 'За 24 часа' not in k and 'Сегодня' not in k, k
    for gde, o in ekrany.items():
        assert 'Сегодня' not in o and 'сегодня:' not in o.lower(), (gde, o)


def test_ne_sozdany_vsegda_vo_vsyu_shirinu_i_odin_poryadok_strok_i_knopok(tmp_path):
    """d1, круг 3 п. 4–5: «⚪ Не созданы» — отдельный ряд; порядок один: Процессор → GPT → Файлы → Видеокарты → Копии → … → Прочее."""
    poryadok = ['Процессор', 'GPT', 'Файлы', 'Видеокарты', 'Копии']
    for imya in ('obychnoe', 'gpt-blizko', 'gpt-ischerpan', 'gpt-vykluchen', 'gpt-net-dannyh', 'resursy-ne-chitayutsya', 'neznakomoe'):
        d = tmp_path / imya
        d.mkdir()
        mir = mir_servisy(**SCENARII_SERVISOV[imya])
        b, _ = bot_servisy(d, mir)
        b.obrabotat(upd('/servisy'))
        o = ekran(mir)
        imena = [re.match(r'(?:✅|⚠️|🛑|❗|❔|⚪) ([^—<:]+?)(?: —|:|$)', s).group(1) for s in o.split('\n') if re.match(r'(?:✅|⚠️|🛑|❗|❔|⚪) [A-ZА-Я]', s) and ' — ' in s]
        imena = [x for x in imena if x in poryadok + ['Прочее']]
        assert imena == [x for x in poryadok + ['Прочее'] if x in imena] and imena[-1] == 'Прочее', (imya, imena)
        ryady = ekran_knopki(mir)
        dannye = [k['callback_data'] for r in ryady for k in r]
        nomera = [int(x.split(':')[1]) for x in dannye if x.startswith('sv:')]
        assert nomera == sorted(nomera, key=lambda n: SE.PORYADOK.index(n) if n in SE.PORYADOK else 99) and nomera[-1] == 0, (imya, nomera)
        for r in ryady:
            if any(k['callback_data'] == 'sv_ne' for k in r):
                assert len(r) == 1 and r[0]['text'].startswith('⚪ Не созданы · '), (imya, r)


def test_poryadok_ne_zavisit_ot_togo_sozdan_li_servis():
    """Порядок задан таблицей, а не наличием сервиса (кадр 41 d1: Видеокарты шли первыми)."""
    for sozdany in ({}, {1: True, 2: True, 3: True}, {1: False, 2: True, 3: True, 5: True}):
        m = dict(sozdan={n: v for n, v in sozdany.items()} if sozdany else {})
        assert SE.poryadok(m) == [2, 3, 5, 1, 6, 4, 7, 8, 9, 10, 11, 12, 13][:len([n for n in (2, 3, 5, 1, 6, 4, 7, 8, 9, 10, 11, 12, 13) if n in SE.NAZVANIYA])] + [0]


def test_trevoga_gpt_vyklyuchen_astra_i_luna_s_bolshoj_bukvy(tmp_path):
    """d1, круг 3 п. 6: «развёртывания» — слово кода; «Luna» с большой буквы везде."""
    ekrany, _ = vse_ekrany_servisov(tmp_path, 'gpt-vykluchen', SCENARII_SERVISOV['gpt-vykluchen'])
    for gde, o in ekrany.items():
        assert 'развёртывания удалены' not in o and 'luna' not in o.replace('gpt-6-luna', '').replace('remlab', ''), (gde, o)
    assert ekrany['список'].split('\n')[0] == '🛑 <b>GPT выключен сторожем</b>'
    assert '⛔ Astra и Luna выключены сторожем' in ekrany['карточка 3']


def test_zhir_beret_pervyj_variant_chto_pomestilsya_i_schitaet_tolko_vidimye_znaki():
    """Жирная строка: первый вариант ≤ 36 видимых знаков (без тегов и без селектора эмодзи), иначе следующий, иначе самый короткий."""
    dlinnyj, korotkij = 'Потрачено 1 234 567 · осталось 765 432 долл.', 'Потрачено 1 234 567'
    assert SE.vidno(dlinnyj) > 36 >= SE.vidno(korotkij)
    assert SE.zhir('🧾', dlinnyj, korotkij) == f'🧾 <b>{korotkij}</b>'
    assert SE.zhir('', korotkij, dlinnyj) == f'<b>{korotkij}</b>'
    assert SE.zhir('❗', 'я' * 50, 'ю' * 40) == '❗ <b>' + 'ю' * 40 + '</b>'                    # ни один не помещается — самый короткий, а не обрезка
    assert SE.vidno('<code>ab</code> &amp; ⚠\ufe0f') == len('ab & ⚠') and SE.vidno('x' * 36) == 36
    assert len(SE.zhir('', 'я' * 36)) == 3 + 36 + 4                                          # ровно 36 — помещается


def test_bolshie_chisla_ne_lomayut_zhirnye_stroki(tmp_path):
    """Большие суммы (тысячи долларов) делают тексты длиннее — жирное всё равно ≤ 36 знаков, а при тревоге — «потрачено» целиком."""
    mir = mir_servisy(cost_otvet=cost_otvet((1234.0, '20261222', 'Virtual Machines', 'NC24ads A100 v4 Spot'), (321.0, '20261222', 'Azure OpenAI', 'gpt Input')),
                      tokeny_sutki={'gpt-6.3-astra': (4_000_000, 0)})
    b, _ = bot_servisy(tmp_path, mir)
    for k, d in (('/servisy', None), ('sv:2', 'cb'), ('sv:3', 'cb'), ('sv:1', 'cb')):
        b.obrabotat(cb(k, n=11) if d else upd(k))
        for z in zhirnye(ekran(mir)):
            assert len(z.replace('\ufe0f', '')) <= 36, (k, z)


# ── 💳 Остаток кредита (Z113 ❓53, директор 25.12): kredit_ostatok + kredit_data в файле порогов, с подтверждением и историей ────────────────────

def test_kredit_razbor_teksta_data_i_summa():
    from datetime import date
    seg = date(2026, 12, 23)
    razbor = B.razobrat_kredit
    assert razbor('1234,50 22.12', seg) == (1234.5, date(2026, 12, 22))
    assert razbor('1 234,50 22.12.2026', seg) == (1234.5, date(2026, 12, 22))                   # пробел в тысячах, как пишет портал
    assert razbor('1682 22.12.26', seg) == (1682.0, date(2026, 12, 22))
    assert razbor('1682.5 2026-12-22', seg) == (1682.5, date(2026, 12, 22))
    assert razbor('100 25.12', seg) == (100.0, date(2025, 12, 25))                               # без года и в будущем — значит прошлый год
    assert razbor('0 23.12', seg) == (0.0, seg)
    for plokho, chast in (('1234', 'два числа'), ('abc 22.12', 'Остаток — число'), ('-5 22.12', 'Остаток — число'), ('1e3 22.12', 'Остаток — число'),
                          ('12,345 22.12', 'Остаток — число'), ('9999999 22.12', 'слишком большой'), ('100 31.02', 'Такой даты нет'),
                          ('100 22.12.2027', 'в будущем'), ('100 01.01.2024', 'старше года'), ('100 вчера', 'как в портале'), ('100 22/12', 'как в портале')):
        r = razbor(plokho, seg)
        assert isinstance(r, str) and chast in r, (plokho, r)


def test_kredit_porogi_py_klyuchi_vmeste_data_i_koridor():
    import copy as kopiya
    p = kopiya.deepcopy(PG.PO_UMOLCHANIYU)
    assert PG.proverit(p) == [] and PG.kredit(p) is None                                          # старый файл без ключей годен
    p['kredit_ostatok'], p['kredit_data'] = 1682, '2026-12-22'
    assert PG.proverit(p) == [] and PG.kredit(p) == (1682, __import__('datetime').date(2026, 12, 22))
    p2 = {k: v for k, v in p.items() if k != 'kredit_data'}
    assert any('только вместе' in x for x in PG.proverit(p2))
    p3 = {k: v for k, v in p.items() if k != 'kredit_ostatok'}
    assert any('только вместе' in x for x in PG.proverit(p3))
    for data in ('22.12.2026', '2026-13-01', '2026-12-2', '', None, 20261222, '2025-12-22', '2101-01-01'):
        q = dict(p, kredit_data=data)
        assert PG.proverit(q) and PG.kredit(q) is None, data
    for summa in (-1, True, '1682', None, 1_000_001):
        assert PG.proverit(dict(p, kredit_ostatok=summa)), summa
    assert PG.proverit(dict(p, kredit_ostatok=0)) == [] and PG.proverit(dict(p, kredit_ostatok=1234.5)) == []
    assert PG.otpechatok(p) != PG.otpechatok(PG.PO_UMOLCHANIYU)                                    # отпечаток учитывает ключи: контроллер и сторож видят одно и то же


def test_kredit_polnyj_put_vvod_podtverzhdenie_zapis_istoriya_ekran(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(cb('pg_kr'))
    assert mir.tg[-1][0] == 'editMessageText' and ekran(mir) == ('💳 <b>Остаток кредита</b>\nСейчас остаток не записан.\n'
                                                                  'Пришлите остаток и дату, как в портале: 1234,50 22.12')
    assert knopki_dannye(mir) == ['pg_otm']
    b.obrabotat(upd('1234,50 22.12', mid=9))
    assert mir.tg[-1][0] == 'editMessageText' and mir.tg[-1][1]['message_id'] == 100                  # правка на месте: сообщение то же
    assert ekran(mir) == ('💳 <b>Остаток кредита</b>\nБыло: не записан\nСтанет: <b>1 234,50 долл. на 22.12</b>\n'
                          'Запишу в файл порогов — сторож и контроллер увидят в течение минуты.')
    assert 'kredit_ostatok' not in json.load(open(pf)) and not zh.exists()                           # до подтверждения файл не тронут
    tok = b._kv('kredit_do')['id']
    assert knopki_dannye(mir) == ['pg_kda:' + tok, 'pg_knet:' + tok]
    b.obrabotat(cb('pg_kda:' + tok, n=2))
    p = json.load(open(pf))
    assert p['kredit_ostatok'] == 1234.5 and p['kredit_data'] == '2026-12-22' and PG.proverit(p) == []
    assert all(p[k] == PG.PO_UMOLCHANIYU[k] for k in PG.PO_UMOLCHANIYU)                                # остальное не изменилось
    assert ekran(mir) == '✅ Записал: 1 234,50 долл. на 22.12 (было: не записан)\nСторож и контроллер увидят в течение минуты.'
    z = [json.loads(s) for s in zh.read_text().splitlines()]
    assert len(z) == 1 and z[0]['imya'] == 'kredit' and z[0]['bylo'] == 'не записан' and z[0]['stalo'] == '1 234,50 долл. на 22.12' and z[0]['sha_bylo'] != z[0]['sha_stalo']
    assert b._kv('kredit_do') is None and b._kv('kredit_vvod') is None
    b.obrabotat(cb('porogi', n=3))
    assert ekran(mir).split('\n')[-1] == 'Остаток кредита: 1 234,50 долл. на 22.12' and ekran(mir).split('\n')[0].endswith('правок сегодня 0 из 5')
    b.obrabotat(cb('pg_ist', n=4))
    assert ekran(mir).split('\n')[1] == 'ср 23.12 12:00 · остаток кредита 1 234,50 долл. на 22.12 (было не записан) ✅'
    b.obrabotat(cb('pg_kr', n=5))                                                                    # второй раз: видно, что записано сейчас
    assert 'Сейчас записано: 1 234,50 долл. на 22.12.' in ekran(mir)
    b.obrabotat(upd('1682 23.12', mid=10))
    assert 'Было: 1 234,50 долл. на 22.12\nСтанет: <b>1 682 долл. на 23.12</b>' in ekran(mir)
    b.obrabotat(cb('pg_kda:' + b._kv('kredit_do')['id'], n=6))
    assert json.load(open(pf))['kredit_ostatok'] == 1682 and 'Записал: 1 682 долл. на 23.12 (было: 1 234,50 долл. на 22.12)' in ekran(mir)
    assert not vne_telegram(mir)                                                                      # Azure не трогали


def test_kredit_podtverzhdenie_odin_raz_srok_2_minuty_i_fajl_ne_menyalsya(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(cb('pg_kr'))
    b.obrabotat(upd('500 22.12', mid=9))
    tok = b._kv('kredit_do')['id']
    b.obrabotat(cb('pg_kda:' + tok, n=2))
    assert json.load(open(pf))['kredit_ostatok'] == 500
    b.obrabotat(cb('pg_kda:' + tok, n=3))                                                           # та же кнопка второй раз — не действует
    assert vsplyvashka(mir).startswith('Подтверждение устарело') and len(zh.read_text().splitlines()) == 1
    b.obrabotat(cb('pg_kr', n=4))
    b.obrabotat(upd('600 22.12', mid=10))
    tok2 = b._kv('kredit_do')['id']
    b.sejchas = lambda: T0 + timedelta(seconds=B.POROG_ZHIVET_S + 5)
    b.obrabotat(cb('pg_kda:' + tok2, n=5))                                                          # старше 2 минут
    assert vsplyvashka(mir).startswith('Подтверждение устарело') and json.load(open(pf))['kredit_ostatok'] == 500
    b.sejchas = lambda: T0
    b.obrabotat(cb('pg_kr', n=6))
    b.obrabotat(upd('700 22.12', mid=11))
    tok3 = b._kv('kredit_do')['id']
    p = json.load(open(pf))
    p['chas'] = 9                                                                                   # пока думали, файл поменял кто-то другой
    pf.write_text(json.dumps(p))
    b.obrabotat(cb('pg_kda:' + tok3, n=7))
    assert vsplyvashka(mir).startswith('Пока вы думали') and json.load(open(pf))['kredit_ostatok'] == 500 and len(zh.read_text().splitlines()) == 1


def test_kredit_otmena_i_plokhoj_vvod_ostayutsya_v_ozhidanii(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    b.obrabotat(cb('pg_kr'))
    b.obrabotat(upd('привет', mid=9))
    assert 'Нужны два числа' in otvety(mir)[-1] and b._kv('kredit_vvod')                              # ждём дальше
    b.obrabotat(upd('100 31.02', mid=10))
    assert 'Такой даты нет' in otvety(mir)[-1] and b._kv('kredit_vvod')
    b.obrabotat(upd('100 22.12', mid=11))
    tok = b._kv('kredit_do')['id']
    b.obrabotat(cb('pg_knet:' + tok, n=2))
    assert vsplyvashka(mir) == 'Отменил — остаток не менялся' and ekran(mir).startswith('💰 <b>Пороги денег</b>') and b._kv('kredit_do') is None
    assert 'kredit_ostatok' not in json.load(open(pf)) and not zh.exists()
    b.obrabotat(cb('pg_knet:' + tok, n=3))
    assert vsplyvashka(mir) == 'Эта кнопка уже не действует'
    b.obrabotat(cb('pg_kr', n=4))
    b.obrabotat(cb('pg_otm', n=5))                                                                    # «Отмена» под вопросом сбрасывает ввод
    assert b._kv('kredit_vvod') is None and ekran(mir).startswith('💰 <b>Пороги денег</b>')
    b.obrabotat(upd('100 22.12', mid=12))                                                             # число без вопроса — не остаток
    assert b._kv('kredit_do') is None and 'kredit_ostatok' not in json.load(open(pf))
    b.obrabotat(cb('pg_kr', n=6))
    b.sejchas = lambda: T0 + timedelta(seconds=B.POROG_VVOD_S + 5)
    b.obrabotat(upd('100 22.12', mid=13))                                                             # ответ через 5+ минут — не принимаем
    assert b._kv('kredit_do') is None
    b.sejchas = lambda: T0
    b.obrabotat(cb('pg_kr', n=7))
    b.obrabotat(cb('pg:chas', n=8))                                                                   # выбрал порог — вопрос про кредит снят
    assert b._kv('kredit_vvod') is None and b._kv('porog_vvod')


def test_kredit_ne_schitaetsya_v_predel_5_pravok_i_ne_meshaet_im(tmp_path):
    mir = Mir()
    b, pf, zh = bot_porogi(tmp_path, mir)
    zh.write_text(''.join(json.dumps({'ts': (T0 - timedelta(hours=i + 1)).isoformat(), 'imya': 'chas', 'podpis': 'Час', 'bylo': 9, 'stalo': 10}) + '\n' for i in range(5)))
    b.obrabotat(cb('porogi'))
    assert ekran(mir).split('\n')[0].endswith('правок сегодня 5 из 5')
    b.obrabotat(cb('pg_kr', n=2))                                                                     # пять правок порогов уже есть — остаток обновить можно
    b.obrabotat(upd('300 22.12', mid=9))
    b.obrabotat(cb('pg_kda:' + b._kv('kredit_do')['id'], n=3))
    assert json.load(open(pf))['kredit_ostatok'] == 300
    b.obrabotat(cb('porogi', n=4))
    assert ekran(mir).split('\n')[0].endswith('правок сегодня 5 из 5')                                # правка кредита в «правок сегодня» не входит
    b.obrabotat(upd('/set chas 8', mid=10))
    assert 'Сегодня уже 5 правок' in otvety(mir)[-1]
    zh2 = tmp_path / 'z2.log'
    b.porogi_log = str(zh2)
    zh2.write_text(''.join(json.dumps({'ts': (T0 - timedelta(hours=i + 1)).isoformat(), 'imya': 'kredit', 'podpis': 'остаток кредита', 'bylo': 'a', 'stalo': 'b'}) + '\n'
                           for i in range(8)))
    b.obrabotat(upd('/set chas 8', mid=11))                                                           # восемь правок кредита порогам не мешают
    assert 'Было 10 → станет' in ekran(mir) or 'Порог ниже' in ekran(mir)


def test_kredit_bez_fajla_porogov_nichego_ne_vydumyvaet(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir, porogi_file=str(tmp_path / 'net.json'))
    b.obrabotat(cb('pg_kr'))
    assert 'Менять нечего' in otvety(mir)[-1] and b._kv('kredit_vvod') is None


# ── § 6 «🔔 Тревоги» (схема d1, 25.12) ───────────────────────────────────────────────────────────────────────────────────
import trevogi_ekran as TE  # noqa: E402

VM1 = '/subscriptions/s/resourceGroups/RemLab/providers/Microsoft.Compute/virtualMachines/rl-gpu-01'
GPT1 = '/subscriptions/s/resourceGroups/RemLab/providers/Microsoft.CognitiveServices/accounts/remlab-openai-sc'
STROKA_PREDEL = 'снять Contributor у remlab-controller СРАЗУ (сутки 112.00 > 110); удалить VM с дисками и развёртывания OpenAI, остальное вычислительное остановить; данные не трогать'


def pp(p):
    p.mkdir(parents=True, exist_ok=True)
    return p


def trevoga(tmp_path, stroka, **kw):
    """Одна тревога через настоящий опрос папки outbox → (текст, callback_data кнопок)."""
    mir = Mir()
    p = _outbox(tmp_path, ('20261223T120000-00.json', dict(ts='x', tekst=stroka)))
    _opros_trevog(tmp_path, mir, p, **kw)
    assert len(otvety(mir)) == 1
    return otvety(mir)[0], knopki_dannye(mir)


def test_trevoga_znak_zagolovok_prichina_slovami_i_knopki_po_tyazhesti(tmp_path):
    """⚠️ сторож выключил одну вещь: «Что запущено» и «Все тревоги»; 🛑 остановил всё: «Как вернуть запуск»; ❗ сам не смог; причина — человеческими словами."""
    for nomer, (stroka, nachalo, est, knopki) in enumerate([
            (f'освободить: {VM1} — простой ≥ 20 мин (+1)', '⚠️ <b>Сторож выключил машину <code>rl-gpu-01</code></b>', ['20 минут ничего не делала', 'Диск сохранён, данные целы'], ['zapushcheno', 'tr_all']),
            (f'освободить: {VM1} — живёт дольше 6 ч (+1)', '⚠️ <b>Сторож выключил машину', ['работала дольше 6 часов'], ['zapushcheno', 'tr_all']),
            (f'освободить: {VM1} — размер Standard_X не из списка (+1)', '⚠️', ['такой размер машин мы не заказывали'], ['zapushcheno', 'tr_all']),
            (f'освободить: {VM1} — нет в заказах контроллера (+1)', '⚠️', ['её никто не заказывал через нашу программу'], ['zapushcheno', 'tr_all']),
            (f'освободить: {VM1} — контроллер молчит, видеокарта работает (+1)', '⚠️', ['наша программа пропала, а видеокарта работала'], ['zapushcheno', 'tr_all']),
            (f'освободить виновника: {VM1} — расход выше нормы: час 11.00, сутки 40.00 (+1)', '⚠️', ['за час 11 долл.'], ['zapushcheno', 'tr_all']),
            (STROKA_PREDEL, '🛑 <b>Сторож остановил всё и отключил запуск новых машин</b>', ['за сутки 112 долл. при пределе 110', 'Машины выключены (сами машины и диски остаются', 'Вернуть запуск можете только вы'],
             ['tr_kak', 'zapushcheno']),
            ('снять Contributor у remlab-controller (третье срабатывание за 24 ч); погасить всё вычислительное; вернуть может только владелец', '🛑', ['третье срабатывание за сутки'], ['tr_kak', 'zapushcheno']),
            (f'не трогать, ❗: {VM1} — размер Standard_X не из списка (+0)', '❗ <b>Сторож заметил машину', ['Сам не выключал'], ['zapushcheno', 'tr_all']),
            ('❗ не удалось rl-gpu-01: код 500', '❗ <b>Не смог выключить <code>rl-gpu-01</code></b>', ['Пробую ещё раз через минуту'], ['zapushcheno', 'tr_all']),
            ('Azure не читается: нет связи с Azure (сеть)', '❗ <b>Сторож не видит Azure</b>', ['нет связи с Azure (сеть)'], ['zapushcheno', 'tr_all']),
            ('Azure снова читается (не читался 7 мин)', '✅ <b>Сторож снова видит Azure</b>', ['7 минут'], ['zapushcheno', 'tr_all']),
            ('счётчик 2 из 3 — осталась одна попытка', '⚠️ <b>Срабатываний за сутки: 2 из 3</b>', ['Ещё одно'], ['zapushcheno', 'tr_all'])]):
        tekst, kn = trevoga(pp(tmp_path / f'n{nomer}'), stroka)
        assert tekst.startswith(nachalo) and all(x.lower() in tekst.lower() for x in est) and kn == knopki, (stroka, tekst, kn)
        assert '🚨' not in tekst and 'Сторож денег Azure:' not in tekst


def test_trevoga_gpt_po_tokenam_obe_stroki_i_rezhim_chteniya_ne_obeshchaet_sdelannogo(tmp_path):
    tekst, _ = trevoga(pp(tmp_path / 'a'), f'остановить: {GPT1} — GPT по токенам: сутки 32.00 долл. ≥ 20 (+0)')
    assert tekst.startswith('⚠️ <b>Сторож выключил GPT: учётка <code>remlab-openai-sc</code></b>') and 'за сутки 32 долл. при пределе 20' in tekst
    tekst, _ = trevoga(pp(tmp_path / 'b'), f'❗ GPT: сутки 32.00 долл. ≥ 20 — снимаю развёртывания учётки remlab-openai-sc; вернуть: remlab_guard vernut-gpt (печатает, что и как вернуть)')
    assert tekst.startswith('⚠️ <b>Сторож снял GPT') and 'Вернёт директор' in tekst and 'vernut-gpt' not in tekst
    for nomer, stroka in enumerate([f'[чтение: сделал бы] освободить: {VM1} — простой ≥ 20 мин (+1)', '[проба: сделал бы] ' + STROKA_PREDEL]):
        tekst, _ = trevoga(pp(tmp_path / f'c{nomer}'), stroka)
        assert 'бы' in tekst.split('\n')[0] and 'Пока сторож только читает: ничего не выключено.' in tekst
        assert 'Диск сохранён' not in tekst and 'уже удалены' not in tekst and 'Машины выключены' not in tekst   # про сделанное — только в боевом режиме


def test_trevoga_schetchik_iz_svezhego_pulsa_i_ne_iz_starogo(tmp_path):
    stroka = f'освободить: {VM1} — простой ≥ 20 мин (+1)'
    t1, _ = trevoga(pp(tmp_path / 'a'), stroka, puls_file=str(puls_fajl(pp(tmp_path / 'a'), schetchik=2)))
    assert 'Срабатываний за сутки: 2 из 3' in t1
    t2, _ = trevoga(pp(tmp_path / 'b'), stroka, puls_file=str(puls_fajl(pp(tmp_path / 'b'), schetchik=2, ts='2026-12-23T09:00:00+00:00')))   # пульс трёхчасовой давности
    assert 'Срабатываний за сутки' not in t2
    t3, _ = trevoga(pp(tmp_path / 'c'), f'остановить: {GPT1} — GPT по токенам: сутки 32.00 долл. ≥ 20 (+0)', puls_file=str(puls_fajl(pp(tmp_path / 'c'), schetchik=2)))
    assert 'Срабатываний за сутки' not in t3                                                   # (+0) в счёт не идёт


def test_trevoga_ne_lomaet_razmetku_i_ne_nesyot_chuzhogo_html(tmp_path):
    tekst, _ = trevoga(tmp_path, '<b>x</b> & <a href="http://x">y</a>')
    assert tekst.startswith('⚠️ <b>Сторож денег Azure</b>') and '&lt;b&gt;x&lt;/b&gt; &amp;' in tekst and '<a ' not in tekst
    tekst, _ = trevoga(pp(tmp_path / 'b'), f'освободить: /x/virtualMachines/<i>vm — простой ≥ 20 мин (+1)')
    assert '<i>' not in tekst and '&lt;i&gt;vm' in tekst


def test_ekran_trevog_za_7_dnej_novye_sverhu_svernuty_odinakovye_i_musor_propushchen(tmp_path):
    mir = Mir()
    zh = tmp_path / 'alerts.log'
    zhurnal_trevog(zh, [('2026-12-15T10:00:00+00:00', f'освободить: {VM1} — простой ≥ 20 мин (+1)'),                       # старше 7 дней — не показывается
                        ('2026-12-23T10:00:00+00:00', f'освободить: {VM1} — простой ≥ 20 мин (+1)'),
                        ('2026-12-23T10:01:00+00:00', 'Azure не читается: нет связи с Azure (сеть)'),
                        ('2026-12-23T10:02:00+00:00', 'Azure не читается: нет связи с Azure (сеть)'),
                        ('2026-12-23T10:03:00+00:00', 'Azure не читается: нет связи с Azure (сеть)'),
                        ('2026-12-23T10:30:00+00:00', 'Azure снова читается (не читался 29 мин)')])
    with open(zh, 'a', encoding='utf-8') as f:
        f.write('не json\n{"ts": "плохо", "stroka": 1}\n')
    b, _ = bot(tmp_path, mir, alerts_file=str(zh))
    b.obrabotat(cb('trevogi'))
    o = ekran(mir)
    stroki = o.split('\n')
    assert stroki[0] == '🔔 <b>Тревоги за 7 дней: 5</b>'
    assert stroki[1:] == ['ср 23.12 10:30 ✅ снова видит Azure, не видел 29 мин', 'ср 23.12 10:03 ❗ не видит Azure — нет связи с Azure (сеть) (×3)',
                          'ср 23.12 10:00 ⚠️ выключил rl-gpu-01 — 20 минут ничего не делала'], stroki
    assert knopki_dannye(mir) == ['menu'] and 'UTC' not in o and '🚨' not in o


def test_ekran_trevog_po_10_strok_i_knopka_eshche_do_konca(tmp_path):
    mir = Mir()
    zh = tmp_path / 'alerts.log'
    zhurnal_trevog(zh, [(f'2026-12-23T{h:02d}:{m:02d}:00+00:00', f'остановлено: vm-{h:02d}{m:02d}') for h in (8, 9, 10) for m in (0, 10, 20, 30, 40, 50)][:25])
    b, _ = bot(tmp_path, mir, alerts_file=str(zh))
    b.obrabotat(cb('trevogi'))
    assert len(ekran(mir).split('\n')) == 11 and ekran(mir).startswith('🔔 <b>Тревоги за 7 дней: 18</b>') and knopki_dannye(mir) == ['tr:20', 'menu']
    b.obrabotat(cb('tr:20'))
    assert len(ekran(mir).split('\n')) == 19 and knopki_dannye(mir) == ['menu']              # 18 строк — больше «Ещё» нет
    b.obrabotat(cb('tr:99999999'))
    assert len(ekran(mir).split('\n')) == 19                                                    # потолок — 100 строк, число из кнопки не раздувает ответ
    assert '08:00' in ekran(mir) and ekran(mir).index('10:50') < ekran(mir).index('08:00')      # новые сверху


def test_ekran_trevog_ne_bolshe_100_strok_dazhe_po_vydumannoj_knopke(tmp_path):
    mir = Mir()
    zh = tmp_path / 'alerts.log'
    zhurnal_trevog(zh, [((T0 - timedelta(minutes=n + 1)).isoformat(), f'остановлено: vm-{n}') for n in range(130)])
    b, _ = bot(tmp_path, mir, alerts_file=str(zh))
    b.obrabotat(cb('tr:99999999'))
    o = ekran(mir).split('\n')
    assert o[0] == '🔔 <b>Тревоги за 7 дней: 130</b>' and len(o) == 101 and 'vm-0 ' in o[1] + ' ' and knopki_dannye(mir) == ['menu']   # 100 строк, дальше «Ещё» нет
    b.obrabotat(cb('tr:100'))
    assert len(ekran(mir).split('\n')) == 101
    b.obrabotat(cb('tr:20'))
    assert len(ekran(mir).split('\n')) == 21 and knopki_dannye(mir) == ['tr:30', 'menu']


def test_ekran_trevog_pustoj_nechitaemyj_i_bez_trevog_za_7_dnej_chestno(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir, alerts_file=str(tmp_path / 'net.log'))
    b.obrabotat(cb('trevogi'))
    assert ekran(mir).startswith('🔔 <b>Журнал пуст</b>')
    zh = tmp_path / 'staryj.log'
    zhurnal_trevog(zh, [('2026-12-01T10:00:00+00:00', 'остановлено: vm1')])
    b.alerts_files = [str(zh)]
    b.obrabotat(cb('trevogi'))
    assert ekran(mir) == '🔔 <b>За 7 дней тревог не было</b> ✅'
    zz = tmp_path / 'zakryt.log'
    zz.write_text('x')
    os.chmod(zz, 0)
    if os.access(zz, os.R_OK):
        pytest.skip('тест идёт под root: закрытый файл читается')
    b.alerts_files = [str(zz)]
    b.obrabotat(cb('trevogi'))
    assert 'Журнал сторожа не читается' in ekran(mir)


def test_ekran_trevog_beryot_svezhij_iz_dvuh_zhurnalov(tmp_path):
    mir = Mir()
    staryj, novyj = tmp_path / 'staryj.log', tmp_path / 'novyj.log'
    zhurnal_trevog(staryj, [('2026-12-22T10:00:00+00:00', 'старая запись пробы')])
    zhurnal_trevog(novyj, [('2026-12-23T10:00:00+00:00', 'новая запись боевого')])
    os.utime(staryj, (1, 1))
    b, _ = bot(tmp_path, mir)
    b.alerts_files = [str(staryj), str(novyj)]
    b.obrabotat(cb('trevogi'))
    assert 'новая запись боевого' in ekran(mir) and 'старая запись пробы' not in ekran(mir)


def test_iz_trevogi_vse_trevogi_idet_novym_soobshcheniem_a_iz_menyu_pravkoj(tmp_path):
    mir = Mir()
    zh = tmp_path / 'alerts.log'
    zhurnal_trevog(zh, [('2026-12-23T10:00:00+00:00', 'остановлено: vm1')])
    b, _ = bot(tmp_path, mir, alerts_file=str(zh))
    b.obrabotat(cb('tr_all'))
    assert mir.tg[-1][0] == 'sendMessage' and 'остановлено' not in mir.tg[-1][1]['text'] and 'vm1' in mir.tg[-1][1]['text']   # тревога под пальцем остаётся
    b.obrabotat(cb('trevogi'))
    assert mir.tg[-1][0] == 'editMessageText'                                                                                    # меню правится на месте


def test_kak_vernut_zapusk_shagi_novym_soobshcheniem_i_proverit_po_pulsu(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir, puls_file=str(puls_fajl(tmp_path, rol_snyata=True)))
    b.obrabotat(cb('tr_kak'))
    o = ekran(mir)
    assert mir.tg[-1][0] == 'sendMessage' and o.startswith('↩️ <b>Как вернуть запуск</b>')
    assert all(x in o for x in ('1. portal.azure.com → Resource groups → RemLab', '2. Access control (IAM) → Add → Add role assignment',
                                '3. Contributor → Next → Select members → remlab-controller', '4. Review + assign', '«🔄 Проверить»'))
    assert knopki_dannye(mir) == ['tr_prov', 'menu']
    b.obrabotat(cb('tr_prov'))
    assert mir.tg[-1][0] == 'editMessageText' and ekran(mir).startswith('🛑 <b>Запуск пока остановлен</b>') and 'право вернул' in ekran(mir) and knopki_dannye(mir) == ['tr_prov', 'menu']
    mir3 = Mir()
    b3, _ = bot(pp(tmp_path / 'tri'), mir3, puls_file=str(puls_fajl(pp(tmp_path / 'tri'), rol_snyata=False)))
    b3.obrabotat(cb('tr_prov'))
    assert ekran(mir3).startswith('✅ <b>Запуск вернулся</b>') and knopki_dannye(mir3) == ['menu']
    mir4 = Mir()
    b4, _ = bot(pp(tmp_path / 'chetyre'), mir4, puls_file=str(puls_fajl(pp(tmp_path / 'chetyre'), rol_snyata=False, ts='2026-12-23T09:00:00+00:00')))   # пульс старый — «вернулся» не говорим
    b4.obrabotat(cb('tr_prov'))
    assert ekran(mir4).startswith('❔ <b>Сторож не отвечает') and 'вернулся' not in ekran(mir4)
    mir5 = Mir()
    b5, _ = bot(pp(tmp_path / 'pyat'), mir5, puls_file=str(tmp_path / 'net-pulsa.json'))
    b5.obrabotat(cb('tr_prov'))
    assert ekran(mir5).startswith('❔ <b>Сторож не отвечает')


def test_napominanie_klyucha_zaranee_i_posle_sroka(tmp_path):
    mir = Mir()
    b, kf = bot(tmp_path, mir)
    kf.write_text('AZURE_CLIENT_SECRET=x\nAZURE_KEY_EXPIRES=2026-12-24T12:00:00Z\n')
    b.napominanie({})
    assert otvety(mir)[-1].startswith('⏰ <b>Ключ сторожа кончится через 1 день — 24.12.2026</b>') and knopki_dannye(mir) == ['klyuch']
    kf.write_text('AZURE_CLIENT_SECRET=x\nAZURE_KEY_EXPIRES=2026-12-20T12:00:00Z\n')
    b.napominanie({})
    assert otvety(mir)[-1].startswith('⏰ <b>Ключ сторожа кончился 20.12.2026</b>')


def test_slova_dni_chisla_i_knopki_sovpadayut_s_botom():
    assert [TE.dni_slovom(n) for n in (1, 2, 5, 11, 12, 21, 22, 25, 101, 112)] == ['1 день', '2 дня', '5 дней', '11 дней', '12 дней', '21 день', '22 дня', '25 дней', '101 день', '112 дней']
    assert [TE.chislo(x) for x in ('112.00', '0.85', '11.5', '3', '2,50', 'abc')] == ['112', '0,85', '11,5', '3', '2,5', 'abc']
    assert TE.KN_ZAPUSHCHENO == B.KNOPKA_ZAPUSHCHENO and TE.KN_KLYUCH == B.KNOPKA and B.KNOPKA_TREVOGI == '🔔 Тревоги' and TE.KN_VSE == '🔔 Все тревоги'
    assert B.KNOPKA_TREVOGI in B.KOMANDY and '🚨' not in open(B.__file__, encoding='utf-8').read()


def test_vse_knopki_trevog_nazhimayutsya_bez_oshibok_i_tolko_chtenie(tmp_path):
    """Каждый callback из trevogi_ekran бот понимает; ни одна кнопка не ходит в Azure."""
    for d in ('tr_all', 'tr_kak', 'tr_prov', 'menu', 'tr:20', 'trevogi'):
        mir = Mir()
        b, _ = bot(pp(tmp_path / d.replace(':', '_')), mir, puls_file=str(puls_fajl(pp(tmp_path / d.replace(':', '_')))), alerts_file=str(tmp_path / 'net.log'))
        b.obrabotat(cb(d))
        assert [m for m, u, _ in mir.vyzovy if 'api.telegram.org' not in u] == [], d
        assert not any('Не понял' in x for x in otvety(mir)), d


# ── тревоги потолков сервисов плана (директор 25.12, ❓57) ────────────────────────────────────────────────────────────────────────────
_RG = f'/subscriptions/{SUB}/resourceGroups/RemLab/providers'
HR, PG_, SB_, KV_ = (f'{_RG}/Microsoft.Storage/storageAccounts/remlabblobhot', f'{_RG}/Microsoft.DBforPostgreSQL/flexibleServers/remlab-pg-uk',
                     f'{_RG}/Microsoft.ServiceBus/namespaces/remlab-sb-uk', f'{_RG}/Microsoft.KeyVault/vaults/remlab-kv-uk')


def test_trevoga_potolok_servisa_kartochka_po_dejstviyu_i_dannye_cely(tmp_path):
    for n, (stroka, nachalo, est) in enumerate([
            (f'закрыть доступ: {HR} — потолок сервиса «Blob Hot»: месяц 120.50 долл. ≥ 120 (+0)', '⚠️ <b>Сторож закрыл доступ к хранилищу <code>remlabblobhot</code></b>',
             ['расход сервиса «Blob Hot» за месяц 120,5 долл. при потолке 120', 'Данные целы']),
            (f'выключить: {PG_} — потолок сервиса «PostgreSQL»: месяц 61.00 долл. ≥ 60 (+0)', '⚠️ <b>Сторож остановил базу <code>remlab-pg-uk</code></b>',
             ['при потолке 60', 'через 7 дней', 'Данные целы']),
            (f'удалить: {SB_} — потолок сервиса «Service Bus»: месяц 20.00 долл. ≥ 20 (+0)', '⚠️ <b>Сторож удалил <code>remlab-sb-uk</code></b>',
             ['при потолке 20', 'Данные хранилищ, сейфа и базы не тронуты']),
            (f'не трогать, ❗: {KV_} — потолок сервиса «Key Vault»: месяц 5.00 долл. ≥ 5 (+0)', '❗ <b>Расход сервиса «Key Vault» выше потолка</b>',
             ['при потолке 5', 'секреты и данные не стирает']),
            (f'не трогать, ❗: {HR} — метка remlab-servis=11:remlabfunc не сходится с типом blob (+0)', '❗ <b>Сторож заметил ресурс <code>remlabblobhot</code></b>',
             ['не сходится с видом ресурса'])]):
        tekst, kn = trevoga(pp(tmp_path / f'p{n}'), stroka)
        assert tekst.startswith(nachalo) and all(x.lower() in tekst.lower() for x in est), (stroka, tekst)
        assert kn == ['zapushcheno', 'tr_all'] and 'Срабатываний за сутки' not in tekst   # счёт +0 — не растёт
        assert '🚨' not in tekst and 'Пока сторож только читает' not in tekst


def test_trevoga_potolok_servisa_v_rezhime_chteniya_ne_obeshchaet_sdelannogo(tmp_path):
    tekst, _ = trevoga(pp(tmp_path / 'c'), f'[чтение: сделал бы] удалить: {SB_} — потолок сервиса «Service Bus»: месяц 20.00 долл. ≥ 20 (+0)')
    assert tekst.startswith('⚠️ <b>Сторож удалил бы <code>remlab-sb-uk</code></b>') and 'Пока сторож только читает: ничего не выключено.' in tekst
    assert 'не тронуты' not in tekst and 'Данные целы' not in tekst


def test_trevoga_stroki_ispolnitelya_servisov_i_raskhod_ne_chitaetsya(tmp_path):
    for n, (stroka, nachalo, est) in enumerate([
            ('закрываю доступ: remlabblobhot — принято 200', '⚠️ <b>Сторож закрывает доступ к <code>remlabblobhot</code></b>', ['код 200']),
            ('выключаю: remlab-pg-uk — принято 202', '⚠️ <b>Сторож выключает <code>remlab-pg-uk</code></b>', ['код 202']),
            ('удаляю: remlab-sb-uk — принято 200', '⚠️ <b>Сторож удаляет <code>remlab-sb-uk</code></b>', ['код 200']),
            ('❗ потолки сервисов по счёту Azure не работают уже 30 мин: расход по сервисам не читается: чтение 429 Throttled', '❗ <b>Потолки сервисов не работают уже 30 мин</b>',
             ['429 Throttled', 'не ограничены']),
            ('❗ потолок GPT по токенам не работает уже 45 мин: нет цены', '❗ <b>Потолок GPT не работает уже 45 мин</b>', ['нет цены', 'не ограничены']),
            ('потолок GPT по токенам снова работает (не работал 47 мин)', '✅ <b>Потолок GPT снова работает</b>', ['47']),
            ('потолки сервисов по счёту Azure снова работают (не работали 52 мин)', '✅ <b>Потолки сервисов снова работают</b>', ['52'])]):
        tekst, _ = trevoga(pp(tmp_path / f'i{n}'), stroka)
        assert tekst.startswith(nachalo) and all(x.lower() in tekst.lower() for x in est), (stroka, tekst)


def test_bot_znaet_vse_slova_storozha_dlya_potolkov_servisov():
    for sp in RG.SERVISY_STOROZHA.values():
        assert TE._DEISTVIE.match(f"{sp['glagol']}: {HR} — потолок сервиса «{sp['imya']}»: месяц 1.00 долл. ≥ 1 (+0)"), sp['glagol']
    assert set(TE.SERVIS_KARTOCHKI) - {'удалить'} == {sp['glagol'] for sp in RG.SERVISY_STOROZHA.values()} - {'не трогать, ❗'}      # «удалить» — карточка только для старых строк журнала
    assert 'удалить' not in {sp['glagol'] for sp in RG.SERVISY_STOROZHA.values()}                                               # сторож ничего не удаляет (26.12, TG 5924, 402)


# ── § 5 «Пороги денег»: граница числа и «Час: X из N» (директор 25.12) ───────────────────────────────────────────────────────────────────
def test_zapros_chisla_nazyvaet_granicy_celye_ot_edinicy_drobnye_bolshe_nulya():
    assert B.diapazon_porog('parallel.gpu').startswith('от 1 до ') and B.diapazon_porog('chas') == 'больше 0, не больше 50'
    for imya in B.CELYE_POROGI:
        assert B.diapazon_porog(imya).startswith('от 1 до '), imya


def test_ekran_porogov_chas_iz_pulsa_svezhij_pokazyvaet_chislo_ustarevshij_net(tmp_path):
    mir = Mir()
    pf, pu = tmp_path / 'porogi.json', tmp_path / 'puls.json'
    pf.write_text(json.dumps(PG.PO_UMOLCHANIYU))
    b, _ = bot(tmp_path, mir, porogi_file=str(pf), puls_file=str(pu))
    now = b.sejchas()
    pu.write_text(json.dumps({'ts': now.isoformat(), 'chas': 0.8, 'sutki': 3.2}))
    b.obrabotat(cb('porogi'))
    assert 'Час: 0,8 из 10 — выключу виновника' in ekran(mir).split('\n')
    pu.write_text(json.dumps({'ts': (now - timedelta(minutes=11)).isoformat(), 'chas': 0.8}))       # пульс устарел — цифры не показываем
    b.obrabotat(cb('porogi'))
    assert 'Час: больше 10 — выключу виновника' in ekran(mir).split('\n') and '0,8' not in ekran(mir)
    for plokho in ({'ts': now.isoformat(), 'chas': True}, {'ts': now.isoformat(), 'chas': -1}, {'ts': now.isoformat(), 'chas': 'x'}, {'ts': now.isoformat()}):
        pu.write_text(json.dumps(plokho))
        b.obrabotat(cb('porogi'))
        assert 'Час: больше 10 — выключу виновника' in ekran(mir).split('\n'), plokho


def test_kurs_data_tolko_vmeste_s_kursom_i_dolzhna_byt_datoj():
    ok = dict(PG.PO_UMOLCHANIYU, kurs_gbp=1.27, kurs_data='2026-12-25')
    assert PG.proverit(ok) == [] and PG.kurs_data(ok).isoformat() == '2026-12-25' and PG.kurs_data({}) is None
    assert PG.proverit(dict(PG.PO_UMOLCHANIYU, kurs_gbp=1.27)) == []                                    # прежний файл (курс без даты) годен
    for plokho in ('25.12.2026', '2026-13-40', '2025-12-25', 1, None, '2026-12-2'):
        assert PG.proverit(dict(PG.PO_UMOLCHANIYU, kurs_gbp=1.27, kurs_data=plokho)), plokho
        assert PG.kurs_data({'kurs_data': plokho}) is None
    assert PG.proverit(dict(PG.PO_UMOLCHANIYU, kurs_data='2026-12-25'))                                  # дата без курса — ошибка
    assert PG.otpechatok(ok) != PG.otpechatok(dict(ok, kurs_data='2026-11-25'))                            # правка даты видна в отпечатке


# ── ⏰ курс фунта старше 40 дней (директор 25.12, ❓60) ──────────────────────────────────────────────────────────────────────────────────
def test_napominanie_kursa_starshe_40_dnej_raz_v_sutki_i_molchit_bez_dannyh(tmp_path):
    mir = Mir()
    pf = tmp_path / 'porogi.json'
    b, _ = bot(tmp_path, mir, porogi_file=str(pf))
    seichas = b.sejchas().date()

    def zapisat(**kw):
        pf.write_text(json.dumps(dict(PG.PO_UMOLCHANIYU, **kw)))

    chislo = len(otvety(mir))
    st = {}
    b.napominanie_kursa(st)                                                                             # файла порогов нет — тишина
    zapisat()
    b.napominanie_kursa(st)                                                                             # курса нет — тишина
    zapisat(kurs_gbp=1.27)
    b.napominanie_kursa(st)                                                                             # курс без даты (прежний файл) — тишина
    zapisat(kurs_gbp=1.27, kurs_data=(seichas - timedelta(days=40)).isoformat())
    b.napominanie_kursa(st)                                                                             # ровно 40 дней — ещё не старше
    assert len(otvety(mir)) == chislo and not st
    zapisat(kurs_gbp=1.27, kurs_data=(seichas - timedelta(days=41)).isoformat())
    b.napominanie_kursa(st)
    tekst = otvety(mir)[-1]
    assert len(otvety(mir)) == chislo + 1 and tekst.startswith('⏰ <b>Курсу фунта 41 день — записан ') and '1,27 долл. за фунт' in tekst and knopki_dannye(mir) == ['menu']
    assert 'kurs_gbp' in tekst and 'kurs_data' in tekst and st == {'napomnil_kurs': seichas.strftime('%Y-%m-%d')}
    b.napominanie_kursa(st)                                                                             # в тот же день — не повторяем
    assert len(otvety(mir)) == chislo + 1
    b.napominanie_kursa({'napomnil_kurs': '2000-01-01'})                                                  # на другой день — снова
    assert len(otvety(mir)) == chislo + 2
    zapisat(kurs_gbp=1.27, kurs_data=(seichas + timedelta(days=3)).isoformat())                           # дата из будущего — не «старый»
    b.napominanie_kursa({})
    assert len(otvety(mir)) == chislo + 2


def test_opros_zovet_napominanie_kredita_a_kursa_net_i_ono_ne_lomaet_priem_klyucha(tmp_path):
    mir = Mir()
    b, _ = bot(tmp_path, mir)
    zvali = []
    b.napominanie_kursa = lambda state: (zvali.append(state), 1 / 0)[1]                                   # даже упавшее — приём не рушится
    b.napominanie_kredita = lambda state: (zvali.append(state), 1 / 0)[1]
    b.opros({'offset': 0})
    assert len(zvali) == 1                                                                                # курс фунта идёт из ЕЦБ — напоминание о нём больше не зовётся (К5, совет 25.12)


# ── ⏰ конец кредита Azure (директор 25.12, ❓55) ───────────────────────────────────────────────────────────────────────────────────────
def test_porog_kredita_7_dnej_i_posle(tmp_path):
    assert [TE.porog_kredita(n) for n in (45, 31, 30, 29, 15, 14, 8, 7, 4, 3, 2, 1, 0, -1, -20)] == [None, None, None, None, None, None, None, 7, 7, 7, 7, 7, 7, -1, -1]


def test_napominanie_kredita_za_7_dnej_kazhdyj_den_posle_konca_odin_raz_novaya_data_zanovo(tmp_path):
    """К5 (совет 25.12): кредит — напоминаем за 7 дней и раньше КАЖДЫЙ день, пока дату не продлили; после конца один раз; раньше за 7 дней — тишина."""
    mir = Mir()
    pf = tmp_path / 'porogi.json'
    b, _ = bot(tmp_path, mir, porogi_file=str(pf))
    nachalo = b.sejchas()
    konec = nachalo.date() + timedelta(days=40)

    def zapisat(data=None, **kw):
        d = dict(PG.PO_UMOLCHANIYU, **kw)
        if data is not None:
            d['kredit_konec'] = data.isoformat()
        pf.write_text(json.dumps(d))

    def cherez(dni):
        b.sejchas = lambda: nachalo + timedelta(days=dni)

    chislo, st = len(otvety(mir)), {}
    b.napominanie_kredita(st)                                                                           # файла нет — тишина
    zapisat()
    b.napominanie_kredita(st)                                                                           # ключа нет — тишина
    zapisat(konec)
    cherez(10)                                                                                          # осталось 30 — раньше слали, теперь тишина
    b.napominanie_kredita(st)
    cherez(32)                                                                                          # осталось 8 — ещё тишина
    b.napominanie_kredita(st)
    assert len(otvety(mir)) == chislo and not st
    cherez(33)                                                                                          # осталось 7
    b.napominanie_kredita(st)
    assert len(otvety(mir)) == chislo + 1 and otvety(mir)[-1].startswith('⏰ <b>Кредит Azure кончится через 7 дней — ') and knopki_dannye(mir) == ['menu']
    assert 'kredit_konec' in otvety(mir)[-1] and st['napomnil_kredit']['data'] == konec.isoformat() and st['napomnil_kredit']['porog'] == 7
    b.napominanie_kredita(st)                                                                           # в тот же день — не повторяем
    assert len(otvety(mir)) == chislo + 1
    cherez(34)                                                                                          # на следующий день — снова
    b.napominanie_kredita(st)
    assert len(otvety(mir)) == chislo + 2 and 'через 6 дней' in otvety(mir)[-1]
    cherez(40)                                                                                          # день конца
    b.napominanie_kredita(st)
    assert otvety(mir)[-1].startswith('⏰ <b>Кредит Azure кончается сегодня — ') and 'После этого расходы Azure пойдут' in otvety(mir)[-1] and len(otvety(mir)) == chislo + 3
    cherez(42)                                                                                          # кончился
    b.napominanie_kredita(st)
    assert otvety(mir)[-1].startswith('⏰ <b>Кредит Azure кончился ') and 'теперь идут по обычной оплате' in otvety(mir)[-1] and len(otvety(mir)) == chislo + 4
    cherez(43)
    b.napominanie_kredita(st)                                                                           # после конца — один раз
    cherez(60)
    b.napominanie_kredita(st)
    assert len(otvety(mir)) == chislo + 4
    zapisat(nachalo.date() + timedelta(days=65))                                                         # дату продлили — счёт заново (осталось 5)
    b.napominanie_kredita(st)
    assert len(otvety(mir)) == chislo + 5 and 'через 5 дней' in otvety(mir)[-1] and st['napomnil_kredit']['porog'] == 7


def test_napominanie_kredita_pokazyvaet_ostatok_esli_zapisan_i_stroka_poroga_znaet_konec(tmp_path):
    mir = Mir()
    pf = tmp_path / 'porogi.json'
    b, _ = bot(tmp_path, mir, porogi_file=str(pf))
    seichas = b.sejchas().date()
    konec = (seichas + timedelta(days=3)).isoformat()
    pf.write_text(json.dumps(dict(PG.PO_UMOLCHANIYU, kredit_konec=konec)))
    b.napominanie_kredita({})
    assert 'Остаток, который вы записывали' not in otvety(mir)[-1]
    pf.write_text(json.dumps(dict(PG.PO_UMOLCHANIYU, kredit_konec=konec, kredit_ostatok=1234.5, kredit_data=seichas.isoformat())))
    b.napominanie_kredita({})
    assert 'Остаток, который вы записывали: 1 234,50 долл. на ' in otvety(mir)[-1]
    assert f' · кредит до {(seichas + timedelta(days=3)).strftime("%d.%m.%Y")}' in b._stroka_kredita(json.loads(pf.read_text()))
    assert ' · кредит до ' not in b._stroka_kredita(dict(PG.PO_UMOLCHANIYU))


def test_kredit_konec_neobyazatelnyj_kluch_i_dolzhen_byt_datoj():
    ok = dict(PG.PO_UMOLCHANIYU, kredit_konec='2027-03-01')
    assert PG.proverit(ok) == [] and PG.kredit_konec(ok).isoformat() == '2027-03-01' and PG.kredit_konec({}) is None
    for plokho in ('01.03.2027', '2027-13-01', '2025-03-01', 5, None, '2027-3-1'):
        assert PG.proverit(dict(PG.PO_UMOLCHANIYU, kredit_konec=plokho)), plokho
        assert PG.kredit_konec({'kredit_konec': plokho}) is None
    assert PG.otpechatok(ok) != PG.otpechatok(dict(ok, kredit_konec='2027-04-01'))


def test_trevogi_odnogo_tika_idut_odnim_soobshcheniem_a_drugogo_tika_otdelnym(tmp_path):
    """Шаг 5 совета: «одно сообщение на тик» — три строки одной минуты сторожа приходят одним сообщением по порядку, следующая минута — отдельным."""
    mir = Mir()
    p = _outbox(tmp_path, ('20261223T120000-00.json', dict(tekst='первая')), ('20261223T120000-01.json', dict(tekst='вторая')),
                ('20261223T120000-02.json', dict(tekst='третья')), ('20261223T120100-00.json', dict(tekst='следующая')))
    b, state = _opros_trevog(tmp_path, mir, p)
    t = otvety(mir)
    assert len(t) == 2 and t[0].index('первая') < t[0].index('вторая') < t[0].index('третья') and t[1].endswith('следующая')
    assert state['outbox_poslano'] == ['20261223T120000-00.json', '20261223T120000-01.json', '20261223T120000-02.json', '20261223T120100-00.json']
    b.opros(state, sohranit=lambda s: None)
    assert len(otvety(mir)) == 2                                                  # повторно не шлём


def test_oslablyaet_pereklyuchatel_servisa_vklyuchit_zhdet_15_minut_vyklyuchit_srazu():
    assert B.oslablyaet("servisy_vkl.acr", False, True) is True
    assert B.oslablyaet("servisy_vkl.acr", True, False) is False
    assert B.oslablyaet("servisy_vkl.acr", True, True) is False and B.oslablyaet("servisy_vkl.acr", False, False) is False


def test_trevoga_servis_vyklyuchen_vladeltsem_ekran_slovami(tmp_path):
    tekst, _ = trevoga(pp(tmp_path / "v1"), "[чтение: сделал бы] удалить: /subscriptions/s/resourceGroups/RemLab/providers/Microsoft.ContainerRegistry/registries/remlabacr — сервис «Container Registry» выключен владельцем (+0)")
    assert "remlabacr" in tekst and "выключен вами" in tekst and "удалил" in tekst, tekst
    tekst, _ = trevoga(pp(tmp_path / "v2"), "не трогать, ❗: /subscriptions/s/resourceGroups/RemLab/providers/Microsoft.KeyVault/vaults/kv — сервис «Key Vault» выключен владельцем (+0)")
    assert "Key Vault" in tekst and "выключен вами" in tekst and "это решает человек" in tekst, tekst


def test_sutki_gpu_stariy_fajl_bez_klyucha_ekran_i_pravka(tmp_path):
    """Приёмка a16 31.12: живой файл порогов записан ДО Z151 и ключа sutki_gpu не содержит — бот его открывает, на экране 30 (умолчание), правка кладёт ключ; прочее не трогает."""
    mir = Mir()
    papka = tmp_path / 'porogi-dir'
    papka.mkdir()
    pf = papka / 'porogi.json'
    staryj = {k: v for k, v in PG.PO_UMOLCHANIYU.items() if k != 'sutki_gpu'}
    pf.write_text(json.dumps(staryj))
    b, pf, _ = bot_porogi(tmp_path, mir)
    b.obrabotat(cb('porogi'))
    assert 'Видеокарты за 24 часа: предел 30 долл.' in ekran(mir)
    b.obrabotat(upd('/set sutki_gpu 20', mid=9))
    assert 'Порог ниже — вступит сразу' in ekran(mir)
    b.obrabotat(cb('pg_da:' + zapros_id(mir), n=2))
    novyj = json.load(open(pf))
    assert novyj['sutki_gpu'] == 20 and {k: v for k, v in novyj.items() if k != 'sutki_gpu'} == staryj
