#!/usr/bin/env python3
"""@RemLab_Azure_bot — приём ключа Azure для сторожа remlab-guard (Z113, владелец TG 4621/4623/4624; план `plans/azure-bot-klyuch-01.md`).

Владелец ничего не делает в портале: в меню бота жмёт «🔑 Ключ Azure» и вставляет ключ, который у него есть. Бот:
  1. слушает ТОЛЬКО личный чат владельца (from.id = chat.id = 95903801); остальным — тишина и строка в журнал (без текста);
  2. сообщение с ключом УДАЛЯЕТ сразу, до любого другого шага (deleteMessage);
  3. разбирает ключ (JSON `az ad sp create-for-rbac` / `--sdk-auth` или строки AZURE_*=…), проверяет формат;
  4. делает УЗКИЙ ключ сторожа — одним из двух путей:
     (б) ключ может создавать приложения (Graph) — новое приложение `remlab-guard-auto` + секрет на 365 дн.;
     (а) не может, но это ключ `remlab-guard`, который владелец создал в портале (Contributor + User Access Administrator на RemLab;
         директор 22.12, ❓8) — сужает его НА МЕСТЕ: роль сторожа, потом снимает с него Contributor и UAA (UAA — последним);
     роль сторожа — права из `remlab_guard.ROL_DEJSTVIYA` (один источник со сторожем) на группах «RemLab»; снять роль может только
     Contributor у `remlab-controller` (условие ABAC на назначении); на подписке — только чтение (Cost Management Reader, Reader);
     id контроллера — только из файла root `KONTROLLER_FILE` (не по имени и не «единственный Contributor»); всё проверяемое — ДО
     первой записи в Azure (папка ключа, контроллер, роли ключа — прямые, одна подписка, без прав в каталоге); новая роль и её условие
     перечитываются свежим входом ДО снятия широких; сбой посреди — честный ответ, что уже изменено (Codex r3, 22.12);
  5. проверяет узкий ключ вызовами ТОЛЬКО на чтение (группа, расходы, список его ролей — ничего лишнего, условие на месте), до 10 мин;
  6. пишет в файл 600 (папка 700) ТОЛЬКО узкий ключ; в (б) исходный не сохраняется нигде (только в памяти на время шагов);
  7. отвечает «✅ принят, работает» или «❗ не подошёл: причина» — без ключа.
Ключи не печатаются, не пишутся в журнал, не попадают в ответы: текст сообщений не журналируется, а всё, что уходит наружу из бота,
проходит `skryt()` (подмена секретов на «•••»). Одна стандартная библиотека Python; живёт в /opt (root), работает под `remlab-guard`.
Один получатель на токен: пороги сторожа (/set, /ok, … — план azure-01 §3а) добавляются в ЭТОТ же бот, не вторым опросчиком.

    klyuch_bot.py --proba     проверить настройки и права на файлы, без сети
    klyuch_bot.py             опрос Telegram (служба remlab-guard-bot.service) — только фаза 2, по слову директора
"""
from __future__ import annotations

import base64
import contextlib
import fcntl
import json
import os
import re
import stat
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

_ZDES = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ZDES)
if not os.path.exists(os.path.join(_ZDES, 'remlab_guard.py')):  # в /opt/remlab-guard — рядом; в репозитории — tools/azure/storozh
    sys.path.insert(1, os.path.join(os.path.dirname(_ZDES), 'storozh'))
import chto_zapushcheno as CZ  # noqa: E402 — рядом в /opt/remlab-guard
import remlab_guard as RG  # noqa: E402 — права роли сторожа: один источник со сторожем (директор 22.12, ❓10)

VLADELEC = 95903801
KNOPKA = '🔑 Ключ Azure'
TOKEN_FILE = os.environ.get('GUARD_BOT_TOKEN', '/etc/remlab-guard/bot.token')
KLYUCH_FILE = os.environ.get('GUARD_ENV', '/etc/remlab-guard/guard.env')
STATE_DIR = os.environ.get('GUARD_STATE', '/var/lib/remlab-guard')
GRUPPY = [g for g in os.environ.get('GUARD_GROUPS', 'RemLab').split(',') if g]
# id входа remlab-controller — ЗАКРЕПЛЁН в файле root (Codex r3: не по имени в Graph и не «единственный Contributor»); папка и файл — root, запись только у root
KONTROLLER_FILE = os.environ.get('GUARD_KONTROLLER', '/etc/remlab-guard.d/kontroller.conf')
KORNEVOJ_UID = 0
DOLGO_S, SHAG_S = 600, 10  # роли расходятся по Azure: ждём до 10 мин, проба раз в 10 с, каждый раз свежим входом (новый токен)
OBYCHNYJ_UCHASTNIK = 'b79fbf4d-3ef9-4689-8143-76b194e85509'  # wids «участник каталога» — не роль администратора
VERNUT_UAA = ('Azure portal → Resource groups → RemLab → Access control (IAM) → Add → Add role assignment → '
              'User Access Administrator → Members: remlab-guard → Review + assign')
IMYA_UZKOGO = 'remlab-guard-auto'
SROK_DNEJ = 365
NAPOMNIT_ZA = 30

ARM = 'https://management.azure.com'
GRAPH = 'https://graph.microsoft.com/v1.0'
LOGIN = 'https://login.microsoftonline.com'
COST_READER = '72fafb9e-0641-4937-9268-a91bfd8191a3'  # встроенная роль Cost Management Reader
READER = 'acdd72a7-3385-48ef-bd42-f6fdba7d9c94'  # встроенная роль Reader — только чтение, для «Что запущено» по всей подписке
KNOPKA_ZAPUSHCHENO = '🟢 Что запущено'
DEJSTVIYA = RG.ROL_DEJSTVIYA  # своя роль сторожа на группах «RemLab» — ровно то, что делает сторож (лестница §3а)
CONTRIBUTOR = RG.CONTRIBUTOR
UAA = '18d7d88d-d35e-4fb5-a5c3-7773c20a72d9'  # встроенная User Access Administrator
SHIROKIE = {CONTRIBUTOR: 'Contributor', UAA: 'User Access Administrator'}  # снимаются с ключа владельца при сужении на месте (а)
SNYAT_ROL = 'Microsoft.Authorization/roleAssignments/delete'
IMYA_NA_MESTE = 'remlab-guard'
GUID = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
GUID_V_TEKSTE = re.compile(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}')
SEKRET = re.compile(r'^[A-Za-z0-9~._\-]{20,128}$')


class Otkaz(Exception):
    """Понятная владельцу причина — без ключа и без тела ответа Azure."""


class NetGraph(Otkaz):
    """Ключ не может создавать приложения — путь (б) закрыт; бот пробует сузить этот ключ на месте (а)."""


# ── ввод-вывод: одна функция сети, подменяется в тестах ─────────────────────────────────────────────────────────────
def http(method: str, url: str, headers: dict | None = None, body: bytes | None = None, timeout: int = 60) -> tuple[int, dict]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw) if raw.strip() else {}
        except ValueError:
            return e.code, {}


def skryt(tekst: str, sekrety) -> str:
    for s in sekrety:
        if s and len(s) >= 6:
            tekst = tekst.replace(s, '•••')
    return tekst


class Zhurnal:
    """Строка на событие: время, событие, разрешённые поля. Текст сообщений и ключи сюда не попадают по построению."""
    POLYA = {'from_id', 'chat_type', 'shag', 'kod', 'prichina', 'sub', 'srok', 'gruppy', 'msg'}

    def __init__(self, path: str | None):
        self.path = path

    def __call__(self, sobytie: str, **kw):
        polya = {k: v for k, v in kw.items() if k in self.POLYA}
        stroka = json.dumps({'t': datetime.now(timezone.utc).isoformat(timespec='seconds'), 'e': sobytie, **polya}, ensure_ascii=False)
        if self.path:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, 'a', encoding='utf-8') as f:
                f.write(stroka + '\n')


# ── разбор ключа ────────────────────────────────────────────────────────────────────────────────────────────────────
IMENA = {
    'tenant': ('tenant', 'tenantid', 'azure_tenant_id', 'tenant_id', 'directory', 'directoryid'),
    'client': ('appid', 'clientid', 'azure_client_id', 'client_id', 'applicationid'),
    'secret': ('password', 'clientsecret', 'azure_client_secret', 'client_secret', 'secret', 'value'),
    'sub': ('subscription', 'subscriptionid', 'azure_subscription_id', 'subscription_id'),
    'srok': ('expires', 'enddatetime', 'end_date', 'enddate', 'expiry', 'srok', 'azure_key_expires'),  # необязательно: колонка Expires в портале
}


def pohozh_na_klyuch(tekst: str) -> bool:
    """Похоже на ключ (удаляем сообщение, даже если формат не разобрался): GUID или слово secret/password."""
    return bool(GUID_V_TEKSTE.search(tekst)) or bool(re.search(r'secret|password|client', tekst, re.I))


def razobrat(tekst: str) -> dict:
    pary: dict[str, str] = {}
    t = tekst.strip()
    if t.startswith('{'):
        try:
            d = json.loads(t)
        except ValueError:
            raise Otkaz('формат: JSON не читается — вставьте ключ целиком, как его выдал Azure')
        pary = {str(k).lower(): str(v) for k, v in d.items() if isinstance(v, (str, int))}
    else:
        for line in t.splitlines():
            m = re.match(r'^\s*(?:export\s+)?([A-Za-z_ ]+?)\s*[=:]\s*"?([^"\s]+)"?\s*$', line)
            if m:
                pary[m.group(1).strip().lower().replace(' ', '_')] = m.group(2)
    k = {}
    for pole, varianty in IMENA.items():
        k[pole] = next((pary[v] for v in varianty if v in pary), None)
    if not k['tenant'] or not GUID.match(k['tenant']):
        raise Otkaz('формат: нет tenant (каталог) — это GUID вида 8-4-4-4-12')
    if not k['client'] or not GUID.match(k['client']):
        raise Otkaz('формат: нет appId/clientId (приложение) — GUID')
    if not k['secret'] or not SEKRET.match(k['secret']):
        raise Otkaz('формат: нет секрета (password/clientSecret)')
    if k['sub'] and not GUID.match(k['sub']):
        raise Otkaz('формат: subscription — не GUID')
    if k['srok']:
        k['srok'] = razobrat_srok(k['srok'])
    return k


def razobrat_srok(v: str) -> datetime:
    """Срок секрета из портала: 2027-06-30, 30/06/2027, 30.06.2027 (колонка Expires); время — конец дня UTC."""
    for f in ('%Y-%m-%dT%H:%M:%SZ', '%Y-%m-%d', '%d/%m/%Y', '%d.%m.%Y', '%m/%d/%Y'):
        try:
            d = datetime.strptime(v.strip(), f).replace(tzinfo=timezone.utc)
            return d if 'T' in f else d.replace(hour=23, minute=59, second=59)
        except ValueError:
            continue
    raise Otkaz('формат: срок (expires) — дата вида 2027-06-30')


# ── Azure ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def prichina_aad(data: dict) -> str:
    kod = str(data.get('error_codes', [''])[0] if data.get('error_codes') else data.get('error', ''))
    if '7000215' in kod or kod == 'invalid_client':
        return 'секрет не подошёл (неверный или отозван)'
    if '7000222' in kod:
        return 'срок секрета истёк'
    if '700016' in kod:
        return 'нет такого приложения в этом каталоге (appId или tenant перепутаны)'
    if '90002' in kod:
        return 'нет такого каталога (tenant)'
    return f'вход в Azure не прошёл (код {kod or "нет"})'


class Azure:
    def __init__(self, tenant: str, client: str, secret: str, net=http, spat=time.sleep):
        self.tenant, self.client, self._secret = tenant, client, secret
        self.net, self.spat = net, spat
        self._tok: dict[str, str] = {}
        # что этот вход уже менял в Azure — для честного ответа после сбоя (Codex r3 §3: «Ничего не сохранено» было неправдой)
        self.zapisi: list[str] = []      # каждая попытка записи — ДО вызова (ответа могло не прийти, а запись — пройти)
        self.snyato: list[str] = []      # широкие роли, снятые с ключа (ответ получен)
        self.snimayu = ''                # широкая роль, на снятии которой оборвалось (ответа нет — могла и сняться)

    def svezhij(self) -> 'Azure':
        """Тот же ключ новым входом (новый токен): роли в старом токене могли закэшироваться."""
        return Azure(self.tenant, self.client, self._secret, self.net, self.spat)

    def token(self, scope: str, popytok: int = 1) -> str:
        if scope in self._tok:
            return self._tok[scope]
        body = urllib.parse.urlencode({'grant_type': 'client_credentials', 'client_id': self.client,
                                       'client_secret': self._secret, 'scope': scope + '/.default'}).encode()
        for i in range(popytok):
            st, d = self.net('POST', f'{LOGIN}/{self.tenant}/oauth2/v2.0/token', {'Content-Type': 'application/x-www-form-urlencoded'}, body)
            if st == 200 and d.get('access_token'):
                self._tok[scope] = d['access_token']
                return d['access_token']
            if i + 1 < popytok:
                self.spat(10)  # новый ключ расходится по Azure до минуты
        raise Otkaz(prichina_aad(d))

    def oid(self) -> str:
        """Id входа (service principal) этого ключа — из поля oid его же токена ARM; Graph не нужен."""
        oid = str(polya_tokena(self.token(ARM)).get('oid', ''))
        if not GUID.match(oid):
            raise Otkaz('не понял, чей это ключ (в токене Azure нет oid)')
        return oid.lower()

    def zapros(self, method: str, base: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        scope = ARM if base == ARM else GRAPH_SCOPE
        h = {'Authorization': 'Bearer ' + self.token(scope), 'Content-Type': 'application/json'}
        if method in ('PUT', 'DELETE', 'PATCH') or (method == 'POST' and base == GRAPH):
            self.zapisi.append(method + ' ' + path.split('?')[0].rsplit('/providers/', 1)[-1][:60])
        return self.net(method, base + path, h, json.dumps(body).encode() if body is not None else None)


GRAPH_SCOPE = 'https://graph.microsoft.com'


def polya_tokena(tok: str) -> dict:
    """Поля (claims) токена входа — без проверки подписи: только чтобы узнать о СВОЁМ токене (oid, roles, wids)."""
    try:
        chast = tok.split('.')[1]
        d = json.loads(base64.urlsafe_b64decode(chast + '=' * (-len(chast) % 4)))
        return d if isinstance(d, dict) else {}
    except (IndexError, ValueError):
        return {}


def nazn_ok(st: int, d: dict) -> bool:
    """Назначение роли записано: 200/201, или 409 ИМЕННО «такое назначение уже есть» (что оно наше и с условием — проверит перечитка)."""
    return st in (200, 201) or (st == 409 and kod_oshibki(d) == 'RoleAssignmentExists')


def kod_oshibki(d: dict) -> str:
    e = d.get('error') or {}
    return str(e.get('code') if isinstance(e, dict) else e)


def guid_dlya(*chasti: str) -> str:
    """Один и тот же GUID на одну и ту же роль/назначение — повторная вставка ключа ничего не плодит."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'remlab-guard:' + '|'.join(chasti)))


def vybrat_podpisku(az: Azure, sub: str | None) -> str:
    st, d = az.zapros('GET', ARM, '/subscriptions?api-version=2022-12-01')
    if st != 200:
        raise Otkaz(f'ключ не видит подписки Azure (код {kod_oshibki(d) or st})')
    vse = [s['subscriptionId'] for s in d.get('value', []) if s.get('state', 'Enabled') == 'Enabled']
    if sub:
        if sub not in vse:
            raise Otkaz('эта подписка ключу не видна')
        return sub
    if len(vse) == 1:
        return vse[0]
    raise Otkaz('ключ видит несколько подписок или ни одной — добавьте строку subscription' if vse else 'ключ не видит ни одной подписки')


def sozdat_uzkij(az: Azure, sub: str, gruppy: list[str], sejchas: datetime, prezhnij_client: str | None = None,
                 kontroller: str = '') -> dict:
    """Из исходного ключа — узкий ключ сторожа. Возвращает {tenant, client, secret, sub, srok}. Исходный ключ дальше не нужен."""
    for g in gruppy:
        st, d = az.zapros('GET', ARM, f'/subscriptions/{sub}/resourceGroups/{g}?api-version=2021-04-01')
        if st == 404:
            raise Otkaz(f'в подписке нет группы ресурсов «{g}»')
        if st != 200:
            raise Otkaz(f'ключ не видит группу «{g}» (код {kod_oshibki(d) or st})')
    proverit_kontroller(az, sub, gruppy, kontroller)  # до первой записи (и в Graph, и в ARM)
    app = najti_ili_sozdat_app(az, prezhnij_client)
    st, sp = az.zapros('GET', GRAPH, f"/servicePrincipals(appId='{app['appId']}')")
    if st != 200:
        st, sp = az.zapros('POST', GRAPH, '/servicePrincipals', {'appId': app['appId']})
        if st not in (200, 201):
            raise Otkaz(f'вход приложения сторожа не создался (код {kod_oshibki(sp) or st})')
    srok = sejchas + timedelta(days=SROK_DNEJ)
    st, pw = az.zapros('POST', GRAPH, f"/applications/{app['id']}/addPassword",
                       {'passwordCredential': {'displayName': 'remlab-guard ' + sejchas.strftime('%Y-%m-%d'),
                                               'endDateTime': srok.strftime('%Y-%m-%dT%H:%M:%SZ')}})
    if st not in (200, 201) or not pw.get('secretText'):
        raise Otkaz(f'секрет для сторожа не выдан (код {kod_oshibki(pw) or st})')
    # прежние секреты своего приложения отзываются ПОСЛЕ записи нового ключа (prinyat_klyuch) — сторож не остаётся без ключа
    stare = [s['keyId'] for s in app.get('passwordCredentials') or [] if s.get('keyId') and s['keyId'] != pw.get('keyId')]
    try:
        rol_id, shirina = dat_roli_storozha(az, sub, gruppy, sp['id'], kontroller)
        proverit_rol_storozha(az, sub, gruppy, str(sp['id']).lower(), rol_id, kontroller)
    except Exception:
        otozvat(az, app['id'], [pw.get('keyId')])  # роли не вышли — новый секрет не нужен никому
        raise
    return {'tenant': az.tenant, 'client': app['appId'], 'secret': pw['secretText'], 'sub': sub, 'srok': srok,
            'principal': sp['id'], 'rol': rol_id, 'rashody': shirina['rashody'], 'vidit': shirina['vidit'], 'kontroller': kontroller,
            'app': app['id'], 'novyj_klyuch': pw.get('keyId'), 'stare': stare, 'sposob': 'novyj'}


NET_PRAV_ROLI = 'у ключа нет права раздавать роли в группе RemLab: нужна роль Owner или User Access Administrator на группу'


def uslovie_snyatiya(kontroller: str) -> str:
    """Условие ABAC на назначении роли сторожа: снимать (roleAssignments/delete) — только Contributor у контроллера;
    все прочие действия роли — без условия. Чужую роль, роль владельца, UAA, Owner ключ сторожа не снимет."""
    return ("((!(ActionMatches{'" + SNYAT_ROL + "'})) OR "
            f"(@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {{{CONTRIBUTOR}}}"
            f" AND @Resource[Microsoft.Authorization/roleAssignments:PrincipalId] ForAnyOfAnyValues:GuidEquals {{{kontroller}}}))")


def prostoe(uslovie: str) -> str:
    return re.sub(r'\s+', '', uslovie).lower()


def dat_roli_storozha(az: Azure, sub: str, gruppy: list[str], principal: str, kontroller: str, est: list | None = None):
    """Своя роль на группах (с условием на снятие) + чтение на подписке (нельзя — на группах). est — уже имеющиеся роли (а)."""
    oblasti = [f'/subscriptions/{sub}/resourceGroups/{g}' for g in gruppy]
    rol_id = guid_dlya('rol', sub)
    st, d = az.zapros('PUT', ARM, f'{oblasti[0]}/providers/Microsoft.Authorization/roleDefinitions/{rol_id}?api-version=2022-04-01',
                      {'properties': {'roleName': 'RemLab Guard (сторож денег)', 'type': 'CustomRole',
                                      'description': 'Z113: видеть, гасить и удалять вычисления в RemLab; снимать только Contributor у '
                                                     + RG.KONTROLLER + ' (условие на назначении)',
                                      'permissions': [{'actions': DEJSTVIYA, 'notActions': []}], 'assignableScopes': oblasti}})
    if st == 403:
        raise Otkaz(NET_PRAV_ROLI)
    if st not in (200, 201):
        raise Otkaz(f'роль сторожа не создалась (код {kod_oshibki(d) or st})')
    rd = f'/subscriptions/{sub}/providers/Microsoft.Authorization/roleDefinitions/'
    for o in oblasti:
        st, d = naznachit(az, o, rd + rol_id, principal, uslovie=uslovie_snyatiya(kontroller))
        if st == 403:
            raise Otkaz(NET_PRAV_ROLI)
        if not nazn_ok(st, d):  # 409 — только RoleAssignmentExists; какое назначение уже есть — решает перечитка (proverit_rol_storozha)
            raise Otkaz(f'роль сторожу не назначена (код {kod_oshibki(d) or st})')
    # только чтение на всю подписку: расходы (Cost Management Reader) и «Что запущено» по всем группам (Reader);
    # нет прав на подписке — то же на группах RemLab, и бот честно пишет, что видит только их
    na_podpiske = {r['rol'] for r in est or [] if r['scope'].lower() == f'/subscriptions/{sub}'.lower()}
    shirina = {}
    for imya, rol in (('rashody', COST_READER), ('vidit', READER)):
        if rol in na_podpiske:  # владелец уже дал её на подписке (приложение А, шаг 6) — второй раз не назначаем
            shirina[imya] = 'подписка'
            continue
        st, d = naznachit(az, f'/subscriptions/{sub}', rd + rol, principal)
        if nazn_ok(st, d):
            shirina[imya] = 'подписка'
            continue
        if st != 403:
            raise Otkaz(f'роль чтения не назначена (код {kod_oshibki(d) or st})')
        shirina[imya] = 'группы RemLab'
        for o in oblasti:
            st, d = naznachit(az, o, rd + rol, principal)
            if not nazn_ok(st, d):
                raise Otkaz(f'роль чтения не назначена (код {kod_oshibki(d) or st})')
    return rol_id, shirina


def _spisok_rolej(az: Azure, oblast: str, flt: str) -> list[dict]:
    st, d = az.zapros('GET', ARM, f'{oblast}/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&$filter='
                                  + urllib.parse.quote(flt))
    if st != 200:
        raise Otkaz(f'ключ не видит роли (код {kod_oshibki(d) or st})')
    out = []
    for a in d.get('value', []):
        p = a.get('properties', {})
        out.append({'id': a.get('id', ''), 'rol': p.get('roleDefinitionId', '').rsplit('/', 1)[-1].lower(), 'scope': p.get('scope', ''),
                    'uslovie': p.get('condition') or '', 'versiya': str(p.get('conditionVersion') or ''),
                    'principal': str(p.get('principalId', '')).lower(), 'tip': p.get('principalType', '')})
    return out


def roli_vhoda(az: Azure, sub: str, gruppy: list[str], principal: str) -> list[dict]:
    """ВСЕ роли входа в подписке (Codex r3): прямые — на любой области подписки и выше (`principalId eq`), и через группы —
    на подписке и на группах RemLab (`assignedTo`). У каждой — чей principalId и его тип: групповое назначение снимать нельзя."""
    out: dict[str, dict] = {}
    for r in _spisok_rolej(az, f'/subscriptions/{sub}', f"principalId eq '{principal}'"):
        out[r['id']] = r
    for oblast in [f'/subscriptions/{sub}'] + [f'/subscriptions/{sub}/resourceGroups/{g}' for g in gruppy]:
        for r in _spisok_rolej(az, oblast, f"assignedTo('{principal}')"):
            out[r['id']] = r
    return list(out.values())


def zakreplennyj_kontroller(tenant: str, path: str | None = None, uid: int | None = None) -> str:
    """Object ID `remlab-controller` из файла root (`AZURE_TENANT_ID=`, `KONTROLLER_OBJECT_ID=`). Без файла, с чужим владельцем,
    с правом записи не у root или для другого каталога — отказ ДО любого вызова Azure (Codex r3 [критично])."""
    path = path or KONTROLLER_FILE
    uid = KORNEVOJ_UID if uid is None else uid
    try:
        for p in (os.path.dirname(path), path):
            s = os.lstat(p)
            if stat.S_ISLNK(s.st_mode) or s.st_uid != uid or stat.S_IMODE(s.st_mode) & 0o022:
                raise Otkaz(f'файл с id «{RG.KONTROLLER}» не закрыт (нужно: владелец root, запись только у root) — ничего не менял')
        pary = dict(line.strip().split('=', 1) for line in open(path, encoding='utf-8') if '=' in line and not line.startswith('#'))
    except OSError:
        raise Otkaz(f'нет файла с id «{RG.KONTROLLER}» ({path}) — его ставит директор; ничего не менял') from None
    oid, ten = pary.get('KONTROLLER_OBJECT_ID', '').strip(), pary.get('AZURE_TENANT_ID', '').strip()
    if not GUID.match(oid) or not GUID.match(ten):
        raise Otkaz(f'в файле id «{RG.KONTROLLER}» нет KONTROLLER_OBJECT_ID или AZURE_TENANT_ID (GUID) — ничего не менял')
    if ten.lower() != tenant.lower():
        raise Otkaz(f'id «{RG.KONTROLLER}» записан для другого каталога (tenant) — ничего не менял')
    return oid.lower()


def proverit_kontroller(az: Azure, sub: str, gruppy: list[str], kontroller: str) -> None:
    """Закреплённый контроллер — тот: прямое назначение Contributor (ServicePrincipal) ровно на каждой группе RemLab. Только чтение."""
    if not GUID.match(kontroller or ''):
        raise Otkaz(f'нет закреплённого id «{RG.KONTROLLER}» — ничего не менял')
    for g in gruppy:
        oblast = f'/subscriptions/{sub}/resourceGroups/{g}'
        o = oblast.lower()
        roli = _spisok_rolej(az, oblast, 'atScope()')
        if not any(r['principal'] == kontroller and r['rol'] == CONTRIBUTOR and r['tip'] == 'ServicePrincipal' and r['scope'].lower() == o
                   for r in roli):
            raise Otkaz(f'у закреплённого «{RG.KONTROLLER}» нет прямой роли Contributor на группе «{g}» — '
                        'снимать сторожу нечего или id не тот; ничего не менял')


def prava_v_kataloge(az: Azure) -> None:
    """(а) У ключа не должно быть прав в каталоге Entra: сужаем только роли Azure, разрешения Graph и роли каталога остались бы."""
    try:
        p = polya_tokena(az.token(GRAPH_SCOPE))
    except Otkaz:
        raise Otkaz('не смог проверить права ключа в каталоге Entra — ничего не менял') from None
    roles = [r for r in p.get('roles') or []]
    wids = [w for w in p.get('wids') or [] if str(w).lower() != OBYCHNYJ_UCHASTNIK]
    if roles or wids:
        raise Otkaz(f'у ключа есть права в каталоге Entra (разрешений Graph: {len(roles)}, ролей каталога: {len(wids)}) — '
                    'сужение ролей Azure их не снимет; ничего не менял')


def oblast_slovami(scope: str, sub: str) -> str:
    s = scope.lower().rstrip('/')
    if s == f'/subscriptions/{sub}'.lower():
        return 'на всю подписку'
    if '/managementgroups/' in s or s == '':
        return 'на группу управления (выше подписки)'
    return 'на другую область (не группа RemLab)'


def proverit_rol_storozha(az: Azure, sub: str, gruppy: list[str], principal: str, rol_id: str, kontroller: str,
                          popytok: int | None = None) -> None:
    """Перечитать СВЕЖИМ входом роль сторожа и её назначения — ДО снятия широких ролей (Codex r3 [критично]): права роли ровно
    `DEJSTVIYA`, области — группы RemLab; на каждой группе — прямое назначение этому входу, и КАЖДОЕ назначение роли — с условием.
    Ещё не видно — ждём (роли расходятся до 10 мин); видно, но не то — отказ сразу."""
    oblasti = {f'/subscriptions/{sub}/resourceGroups/{g}'.lower() for g in gruppy}
    nado = prostoe(uslovie_snyatiya(kontroller))
    prichina = ''
    for i in range(popytok or DOLGO_S // SHAG_S):
        if i:
            az.spat(SHAG_S)
        chk = az.svezhij()
        st, d = chk.zapros('GET', ARM, f'/subscriptions/{sub}/resourceGroups/{gruppy[0]}/providers/Microsoft.Authorization/roleDefinitions/'
                                       f'{rol_id}?api-version=2022-04-01')
        if st == 404:
            prichina = 'роль сторожа ещё не видна в Azure'
            continue
        if st != 200:
            raise Otkaz(f'роль сторожа не читается (код {kod_oshibki(d) or st}) — широкие роли не снимал')
        pr = d.get('properties') or {}
        perm = pr.get('permissions') or []
        if (len(perm) != 1 or sorted(perm[0].get('actions') or []) != sorted(DEJSTVIYA)
                or any(perm[0].get(k) for k in ('notActions', 'dataActions', 'notDataActions'))
                or {s.lower() for s in pr.get('assignableScopes') or []} != oblasti):
            raise Otkaz('роль сторожа в Azure не такая, как я записал (права или области) — широкие роли не снимал')
        svoi = [r for r in roli_vhoda(chk, sub, gruppy, principal) if r['rol'] == rol_id.lower()]
        if any(prostoe(r['uslovie']) != nado or r['versiya'] != '2.0' or r['principal'] != principal.lower()
               or r['scope'].lower() not in oblasti for r in svoi):
            raise Otkaz(f'на роли сторожа нет условия «снимать только Contributor у {RG.KONTROLLER}» (или назначение не то) — '
                        'широкие роли не снимал')
        if {r['scope'].lower() for r in svoi} != oblasti:
            prichina = 'назначение роли сторожа ещё не видно в Azure'
            continue
        return
    raise Otkaz(f'{prichina or "роль сторожа не видна"} за {DOLGO_S // 60} мин — широкие роли не снимал, вставьте ключ ещё раз')


def suzit_na_meste(az: Azure, sub: str, gruppy: list[str], kontroller: str) -> dict:
    """(а) Ключ владельца `remlab-guard` (Contributor + UAA на RemLab) сделать узким: роль сторожа с условием, чтение,
    перечитать их свежим входом, и только потом снять Contributor и UAA (UAA — последним: им и снимаем).
    Всё проверяемое — ДО первой записи в Azure (Codex r3); повтор — с того же места."""
    ya = az.oid()
    prava_v_kataloge(az)
    st, d = az.zapros('GET', ARM, '/subscriptions?api-version=2022-12-01')
    vidit = [s.get('subscriptionId') for s in d.get('value', [])] if st == 200 else []
    if vidit != [sub]:
        raise Otkaz(f'ключ видит и другие подписки ({len(vidit)}) — сужаю на месте только ключ одной подписки; ничего не менял')
    roli = roli_vhoda(az, sub, gruppy, ya)
    cherez = [r for r in roli if r['principal'] != ya]
    if cherez:
        raise Otkaz(f'часть ролей ключа дана через группу ({len(cherez)}) — снять их значило бы снять права всей группы; ничего не менял')
    rol_id = guid_dlya('rol', sub)
    dopustimo = {CONTRIBUTOR, UAA, COST_READER, READER, rol_id}
    chuzhie = [r for r in roli if r['rol'] not in dopustimo]
    if chuzhie:
        raise Otkaz(f'у ключа есть роли кроме Contributor, User Access Administrator и чтения ({len(chuzhie)}) — '
                    'сужать его на месте не буду; ничего не менял')
    grp = {f'/subscriptions/{sub}/resourceGroups/{g}'.lower() for g in gruppy}
    vne = [r for r in roli if r['scope'].lower() not in grp and not (r['rol'] in (COST_READER, READER)
                                                                     and r['scope'].lower() == f'/subscriptions/{sub}'.lower())]
    if vne:
        imya = SHIROKIE.get(vne[0]['rol'], 'сторожа' if vne[0]['rol'] == rol_id else 'чтения')
        raise Otkaz(f'роль {imya} у ключа дана {oblast_slovami(vne[0]["scope"], sub)} — снять её отсюда нельзя; ничего не менял')
    shirokie = [r for r in roli if r['rol'] in SHIROKIE]
    proverit_kontroller(az, sub, gruppy, kontroller)
    svoya = [r for r in roli if r['rol'] == rol_id]
    na_podpiske = {r['rol'] for r in roli if r['scope'].lower() == f'/subscriptions/{sub}'.lower()}
    if svoya and not shirokie:  # уже сужен (повторная вставка): ничего не пишем — перечитка роли против ЗАКРЕПЛЁННОГО контроллера и файл
        proverit_rol_storozha(az, sub, gruppy, ya, rol_id, kontroller, popytok=1)
        shirina = {k: 'подписка' if rol in na_podpiske else 'группы RemLab' for k, rol in (('rashody', COST_READER), ('vidit', READER))}
        return {'tenant': az.tenant, 'client': az.client, 'secret': az._secret, 'sub': sub, 'srok': None,
                'principal': ya, 'rol': rol_id, 'rashody': shirina['rashody'], 'vidit': shirina['vidit'], 'kontroller': kontroller,
                'app': None, 'novyj_klyuch': None, 'stare': [], 'sposob': 'na_meste', 'snyato': []}
    if not any(r['rol'] == UAA for r in shirokie):
        raise Otkaz(NET_PRAVA_GRAPH + '; сузить этот ключ на месте тоже нельзя — ' + NET_PRAV_ROLI)
    # ── первая запись в Azure: всё, что проверяется до неё, проверено выше (и папка ключа — в prinyat_klyuch) ──
    _, shirina = dat_roli_storozha(az, sub, gruppy, ya, kontroller, est=roli)
    proverit_rol_storozha(az, sub, gruppy, ya, rol_id, kontroller)  # роль и условие видны свежим входом — только тогда снимаем
    for r in sorted(shirokie, key=lambda r: r['rol'] == UAA):  # UAA — последним
        az.snimayu = SHIROKIE[r['rol']]
        st, d = az.zapros('DELETE', ARM, f"{r['id']}?api-version=2022-04-01")
        if st not in (200, 204, 404):
            raise Otkaz(f'снять с ключа {az.snimayu} не смог (код {kod_oshibki(d) or st})')
        az.snyato.append(az.snimayu)
        az.snimayu = ''
    return {'tenant': az.tenant, 'client': az.client, 'secret': az._secret, 'sub': sub, 'srok': None,
            'principal': ya, 'rol': rol_id, 'rashody': shirina['rashody'], 'vidit': shirina['vidit'], 'kontroller': kontroller,
            'app': None, 'novyj_klyuch': None, 'stare': [], 'sposob': 'na_meste', 'snyato': list(az.snyato)}


def chto_v_azure(az: 'Azure | None') -> str:
    """Честно, что уже сделано в Azure к моменту сбоя (Codex r3 §3)."""
    if az is None or not az.zapisi:
        return 'В Azure ничего не менял, у сторожа ничего не сохранено.'
    if not az.snyato and not az.snimayu:
        return ('В Azure я уже записал роль сторожа, но ваш ключ не трогал — он работает как раньше. У сторожа ничего не сохранено; '
                'вставьте ключ ещё раз — продолжу с того же места.')
    snyal = ' и '.join(az.snyato) if az.snyato else 'пока ничего'
    oborval = f'; на снятии {az.snimayu} ответа не дождался — могло и сняться' if az.snimayu else ''
    return (f'В Azure уже изменено: роль сторожа дана, с ключа снято: {snyal}{oborval}. У сторожа ключ ещё НЕ записан. '
            f'Вставьте тот же ключ ещё раз через 5 минут — проверю и допишу. Если и тогда не выйдет, вернуть как было: {VERNUT_UAA}.')


NET_PRAVA_GRAPH = ('у ключа нет права создавать ключи: нужно разрешение Microsoft Graph «Application.ReadWrite.OwnedBy» '
                   '(тип Application) с согласием администратора')


def najti_ili_sozdat_app(az: Azure, prezhnij_client: str | None) -> dict:
    """Своё приложение сторожа: прежнее (по appId из файла ключа) → по имени → новое. Повторная вставка ключа не плодит приложений."""
    if prezhnij_client:
        st, d = az.zapros('GET', GRAPH, f"/applications(appId='{prezhnij_client}')")
        if st == 200:
            return d
    flt = urllib.parse.quote(f"displayName eq '{IMYA_UZKOGO}'")
    st, d = az.zapros('GET', GRAPH, f'/applications?$filter={flt}')
    if st == 200 and d.get('value'):
        return d['value'][0]
    if st not in (200, 403):  # 403 — с правом OwnedBy список чужих не читается: создаём своё
        raise Otkaz(f'Microsoft Graph не ответил (код {kod_oshibki(d) or st})')
    st, app = az.zapros('POST', GRAPH, '/applications', {'displayName': IMYA_UZKOGO, 'signInAudience': 'AzureADMyOrg',
                                                         'notes': 'Z113: ключ сторожа денег, создал @RemLab_Azure_bot'})
    if st == 403:
        az.zapisi.pop()  # отказ 403 — приложение не создано, записи не было
        raise NetGraph(NET_PRAVA_GRAPH)
    if st not in (200, 201):
        raise Otkaz(f'приложение для сторожа не создалось (код {kod_oshibki(app) or st})')
    return app


def otozvat(az: Azure, app_id: str, klyuchi: list) -> int:
    """Отозвать секреты своего приложения; сбой — не беда (старый секрет кончится сам), считаем отозванные."""
    n = 0
    for k in klyuchi:
        try:
            st, _ = az.zapros('POST', GRAPH, f'/applications/{app_id}/removePassword', {'keyId': k})
            n += st in (200, 204)
        except Exception:  # noqa: BLE001
            pass
    return n


def naznachit(az: Azure, oblast: str, rol: str, principal: str, popytok: int = 12, uslovie: str | None = None) -> tuple[int, dict]:
    nid = guid_dlya('nazn', oblast, rol, principal)
    svojstva = {'roleDefinitionId': rol, 'principalId': principal, 'principalType': 'ServicePrincipal'}
    if uslovie:
        svojstva.update(condition=uslovie, conditionVersion='2.0')
    for i in range(popytok):
        st, d = az.zapros('PUT', ARM, f'{oblast}/providers/Microsoft.Authorization/roleAssignments/{nid}?api-version=2022-04-01',
                          {'properties': svojstva})
        if st == 400 and kod_oshibki(d) == 'PrincipalNotFound' and i + 1 < popytok:
            az.spat(10)  # новый вход ещё не дошёл до ARM
            continue
        return st, d
    return st, d


def proverit_uzkij(uz: dict, gruppy: list[str], net=http, spat=time.sleep, popytok: int | None = None) -> None:
    """Только чтение: войти узким ключом, увидеть группу, прочитать расходы, убедиться, что лишних ролей нет и роль сторожа — с условием.
    Каждая попытка — НОВЫМ входом (кэш ролей в токене), до 10 мин (Codex r3: снятые роли и новый секрет расходятся по Azure)."""
    sub = uz['sub']
    nado = prostoe(uslovie_snyatiya(uz['kontroller'])) if uz.get('kontroller') else None
    oblasti = {f'/subscriptions/{sub}/resourceGroups/{g}'.lower() for g in gruppy}
    prichina = ''
    for i in range(popytok or DOLGO_S // SHAG_S):
        if i:
            spat(SHAG_S)
        az = Azure(uz['tenant'], uz['client'], uz['secret'], net, spat)
        try:
            az.token(ARM)
        except Otkaz as e:
            prichina = f'узкий ключ не входит в Azure: {e}'
            continue
        vidit = True
        for g in gruppy:
            st, d = az.zapros('GET', ARM, f'/subscriptions/{sub}/resourceGroups/{g}?api-version=2021-04-01')
            if st in (401, 403):
                prichina = f'узкий ключ не видит группу «{g}» (код {kod_oshibki(d) or st}) — права ещё расходятся, вставьте ключ ещё раз через 5 мин'
                vidit = False
                break
            if st != 200:
                raise Otkaz(f'узкий ключ не видит группу «{g}» (код {kod_oshibki(d) or st})')
        if not vidit:
            continue
        oblast = f'/subscriptions/{sub}' if uz['rashody'] == 'подписка' else f'/subscriptions/{sub}/resourceGroups/{gruppy[0]}'
        st, d = az.zapros('POST', ARM, f'{oblast}/providers/Microsoft.CostManagement/query?api-version=2023-03-01',
                          {'type': 'ActualCost', 'timeframe': 'MonthToDate', 'dataset': {'granularity': 'None',
                           'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}}}})
        if st in (401, 403):
            prichina = f'узкий ключ не читает расходы (код {kod_oshibki(d) or st})'
            continue
        if st != 200:
            raise Otkaz(f'узкий ключ не читает расходы (код {kod_oshibki(d) or st})')
        try:
            roli = roli_vhoda(az, sub, gruppy, uz['principal'])
        except Otkaz as e:
            raise Otkaz('узкий ' + str(e)) from None
        svoi = [r for r in roli if r['rol'] == uz['rol'].lower()]
        if any(not nado or prostoe(r['uslovie']) != nado for r in svoi):
            raise Otkaz('на роли сторожа нет условия «снимать только Contributor у ' + RG.KONTROLLER + '» — не сохраняю')
        lishnie = [r for r in roli if r['rol'] not in {uz['rol'].lower(), COST_READER, READER} or r['principal'] != uz['principal'].lower()]
        if lishnie:
            prichina = f'у ключа сторожа лишние роли ({len(lishnie)}) — не сохраняю'
            continue
        if {r['scope'].lower() for r in svoi} != oblasti:
            prichina = 'роль сторожа узкому ключу не видна — не сохраняю'
            continue
        return
    raise Otkaz(prichina)


# ── файл ключа ──────────────────────────────────────────────────────────────────────────────────────────────────────
def proverit_papku(path: str) -> None:
    """Файл ключа запишется: папка 700 и своя, сам файл (если есть) — обычный и свой, пробная запись с fsync проходит.
    Зовётся ДО любого вызова Azure (Codex r3 [критично]: иначе роли сняты, а файла нет) и ещё раз при записи."""
    papka = os.path.dirname(path)
    try:
        st = os.lstat(papka)
    except OSError:
        raise Otkaz('нет папки для ключа сторожа — не сохраняю; ничего не менял') from None
    if stat.S_ISLNK(st.st_mode) or stat.S_IMODE(st.st_mode) != 0o700 or st.st_uid != os.getuid():
        raise Otkaz('папка ключа не закрыта (нужно 700 и владелец — учётка сторожа) — не сохраняю')
    for p in (path, path + '.tmp'):
        with contextlib.suppress(FileNotFoundError):
            s = os.lstat(p)
            if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid():
                raise Otkaz('файл ключа сторожа — не обычный или чужой — не сохраняю')
    proba = path + '.proba'
    with contextlib.suppress(FileNotFoundError):
        os.unlink(proba)  # остаток прошлой пробы (обрыв) — свой файл в своей папке 700
    try:
        fd = os.open(proba, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, b'proba\n')
            os.fsync(fd)
        finally:
            os.close(fd)
        os.unlink(proba)
    except OSError as e:
        raise Otkaz(f'в папку ключа не пишется ({e.strerror}) — не сохраняю') from None


def zapisat_klyuch(path: str, uz: dict, gruppy: list[str], sejchas: datetime) -> None:
    proverit_papku(path)
    tekst = ''.join(f'{k}={v}\n' for k, v in [
        ('AZURE_TENANT_ID', uz['tenant']), ('AZURE_CLIENT_ID', uz['client']), ('AZURE_CLIENT_SECRET', uz['secret']),
        ('AZURE_SUBSCRIPTION_ID', uz['sub']), ('AZURE_RESOURCE_GROUP', ','.join(gruppy)),
        ('AZURE_COST_SCOPE', 'subscription' if uz['rashody'] == 'подписка' else 'group'),
        ('AZURE_READ_SCOPE', 'subscription' if uz.get('vidit') == 'подписка' else 'group'),
        ('AZURE_KEY_CREATED', sejchas.strftime('%Y-%m-%dT%H:%M:%SZ')),
        ('AZURE_KEY_EXPIRES', uz['srok'].strftime('%Y-%m-%dT%H:%M:%SZ') if uz.get('srok') else '')])
    tmp = path + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(tekst)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    dfd = os.open(os.path.dirname(path), os.O_RDONLY)  # переименование — на диск (Codex r3: fsync папки)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def chitat_pole(path: str, imya: str) -> str | None:
    """Одно НЕсекретное поле своего файла ключа (AZURE_CLIENT_ID, AZURE_KEY_EXPIRES); секрет отсюда не читается."""
    if imya == 'AZURE_CLIENT_SECRET':
        raise ValueError('секрет не читаем')
    try:
        for line in open(path, encoding='utf-8'):
            if line.startswith(imya + '='):
                return line.split('=', 1)[1].strip() or None
    except OSError:
        return None
    return None


def uzkij_iz_fajla(path: str) -> dict | None:
    """Узкий ключ сторожа из своего файла — только внутри процесса бота (учётка remlab-guard), наружу не отдаётся."""
    try:
        pary = dict(line.rstrip('\n').split('=', 1) for line in open(path, encoding='utf-8') if '=' in line)
    except OSError:
        return None
    if not all(pary.get(k) for k in ('AZURE_TENANT_ID', 'AZURE_CLIENT_ID', 'AZURE_CLIENT_SECRET', 'AZURE_SUBSCRIPTION_ID')):
        return None
    return {'tenant': pary['AZURE_TENANT_ID'], 'client': pary['AZURE_CLIENT_ID'], 'secret': pary['AZURE_CLIENT_SECRET'],
            'sub': pary['AZURE_SUBSCRIPTION_ID'], 'cost': pary.get('AZURE_COST_SCOPE', 'group'), 'read': pary.get('AZURE_READ_SCOPE', 'group')}


def srok_klyucha(path: str) -> datetime | None:
    v = chitat_pole(path, 'AZURE_KEY_EXPIRES')
    try:
        return datetime.strptime(v, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc) if v else None
    except ValueError:
        return None


# ── Telegram ────────────────────────────────────────────────────────────────────────────────────────────────────────
class Bot:
    def __init__(self, token: str, net=http, spat=time.sleep, zhurnal=None, klyuch_file=KLYUCH_FILE, gruppy=None, sejchas=None,
                 kontroller_file=None, kontroller_uid=None):
        self._token = token
        self.net, self.spat = net, spat
        self.log = zhurnal or Zhurnal(None)
        self.klyuch_file = klyuch_file
        self.kontroller_file, self.kontroller_uid = kontroller_file, kontroller_uid
        self.gruppy = gruppy or GRUPPY
        self.sejchas = sejchas or (lambda: datetime.now(timezone.utc))
        self._sekrety: list[str] = [token]

    def tg(self, metod: str, **params) -> tuple[int, dict]:
        body = skryt(json.dumps(params, ensure_ascii=False), self._sekrety).encode()
        return self.net('POST', f'https://api.telegram.org/bot{self._token}/{metod}', {'Content-Type': 'application/json'}, body)

    def _zhurnal(self, sobytie: str, **kw) -> None:
        with contextlib.suppress(Exception):  # журнал не роняет ответ владельцу
            self.log(sobytie, **kw)

    def otvet(self, tekst: str, **kw) -> bool:
        """Ответ владельцу; не падает. Не дошёл (код Telegram или сеть) — строка в журнал и один повтор (Codex r3 §3)."""
        for i in range(2):
            try:
                st, d = self.tg('sendMessage', chat_id=VLADELEC, text=skryt(tekst, self._sekrety), **kw)
                if st == 200 and d.get('ok', True):
                    return True
                self._zhurnal('tg_ne_otpravil', kod=str(st))
            except Exception as e:  # noqa: BLE001
                self._zhurnal('tg_ne_otpravil', kod=type(e).__name__)
            if i == 0:
                self.spat(5)
        return False

    def _zabyt(self, *sekrety) -> None:
        """Секреты операции — из памяти бота сразу после неё (Codex r3 §4); токен бота остаётся."""
        self._sekrety = [s for s in self._sekrety if s == self._token or s not in sekrety]

    def menyu(self):
        komandy = [{'command': 'zapushcheno', 'description': KNOPKA_ZAPUSHCHENO}, {'command': 'klyuch', 'description': KNOPKA},
                   {'command': 'status', 'description': 'Сторож: есть ли ключ, до какого числа'}]
        self.tg('setMyCommands', commands=komandy, scope={'type': 'chat', 'chat_id': VLADELEC})
        self.tg('setChatMenuButton', chat_id=VLADELEC, menu_button={'type': 'commands'})

    def klaviatura(self) -> dict:
        return {'keyboard': [[{'text': KNOPKA_ZAPUSHCHENO}], [{'text': KNOPKA}, {'text': '/status'}]],
                'resize_keyboard': True, 'is_persistent': True}

    def zapushcheno(self) -> str:
        """Кнопка «Что запущено»: узким ключом сторожа, только чтение (Resource Graph + Cost Management)."""
        uz = uzkij_iz_fajla(self.klyuch_file)
        if not uz:
            return f'Ключа у сторожа нет — смотреть нечем. Нажмите «{KNOPKA}».'
        self._sekrety.append(uz['secret'])
        az = Azure(uz['tenant'], uz['client'], uz['secret'], self.net, self.spat)
        sub = uz['sub']
        oblast = f'/subscriptions/{sub}' if uz['cost'] == 'subscription' else f'/subscriptions/{sub}/resourceGroups/{self.gruppy[0]}'
        try:
            return skryt(CZ.chto_zapushcheno(az, sub, 'подписка' if uz['read'] == 'subscription' else 'группы RemLab', oblast,
                                             self.sejchas()), self._sekrety)
        except (Otkaz, CZ.NeChitaetsya) as e:
            return skryt('❗ Не смог посмотреть: ' + str(e), self._sekrety)
        except Exception as e:  # noqa: BLE001
            self._zhurnal('sboj', kod=type(e).__name__, shag='zapushcheno')
            return '❗ Не смог посмотреть: сбой связи с Azure, попробуйте через минуту.'
        finally:
            self._zabyt(uz['secret'])
            uz = az = None

    def obrabotat(self, upd: dict) -> None:
        m = upd.get('message') or upd.get('edited_message')
        if not m:
            return
        ot, chat = (m.get('from') or {}).get('id'), m.get('chat') or {}
        if ot != VLADELEC or chat.get('id') != VLADELEC or chat.get('type') != 'private' or m.get('forward_origin') or m.get('forward_from'):
            self.log('chuzhoj', from_id=ot, chat_type=chat.get('type'))  # тишина: ни ответа, ни текста в журнале
            return
        tekst = m.get('text') or m.get('caption') or ''
        if tekst.strip() in ('/start', '/menu', '/klyuch', KNOPKA):
            self.menyu()
            self.otvet('Вставьте ключ Azure одним сообщением — как его выдал Azure (JSON или строки AZURE_…). '
                       'Сообщение я сразу удалю. Если ключ может создавать приложения — сделаю из него отдельный узкий ключ сторожа, '
                       f'а ваш не сохраню. Если это ключ «{IMYA_NA_MESTE}» из портала — сужу его самого (останутся только права сторожа) '
                       'и сохраню у сторожа уже узким.',
                       reply_markup=self.klaviatura())
            return
        if tekst.strip() in ('/zapushcheno', KNOPKA_ZAPUSHCHENO):
            self.otvet(self.zapushcheno(), reply_markup=self.klaviatura())
            return
        if tekst.strip() == '/status':
            self.otvet(self.status(), reply_markup=self.klaviatura())
            return
        if pohozh_na_klyuch(tekst):
            self.prinyat_klyuch(m, tekst)
            return
        self.otvet(f'Не понял. Нажмите «{KNOPKA}».', reply_markup=self.klaviatura())

    def prinyat_klyuch(self, m: dict, tekst: str) -> None:
        # 1. удалить сообщение с ключом — ДО любого другого шага; не удалилось — ключ НЕ принимаем (Codex r3 §4)
        try:
            st, d = self.tg('deleteMessage', chat_id=VLADELEC, message_id=m.get('message_id'))
            udaleno = st == 200 and bool(d.get('ok'))
        except Exception:  # noqa: BLE001 — сеть: сообщение могло остаться
            udaleno = False
        self._zhurnal('udalil' if udaleno else 'ne_udalil', msg=m.get('message_id'))
        if not udaleno:
            self.otvet('❗ Не смог удалить ваше сообщение с ключом — ключ НЕ принимаю, в Azure ничего не делал. Удалите сообщение '
                       'в чате сами (долгое нажатие → Удалить) и вставьте ключ ещё раз.')
            return
        sekrety: list[str] = []
        az = None
        itog = ''
        try:
            isxodnyj = razobrat(tekst)
            sekrety.append(isxodnyj['secret'])
            self._sekrety.append(isxodnyj['secret'])
            # 2. всё, что проверяется без Azure, — до первого вызова Azure: папка ключа пишется, контроллер закреплён (Codex r3)
            proverit_papku(self.klyuch_file)
            kontroller = zakreplennyj_kontroller(isxodnyj['tenant'], self.kontroller_file, self.kontroller_uid)
            self.otvet('⏳ Ключ получил, проверяю и делаю узкий ключ для сторожа — до 10 минут.')
            az = Azure(isxodnyj['tenant'], isxodnyj['client'], isxodnyj['secret'], self.net, self.spat)
            sub = vybrat_podpisku(az, isxodnyj['sub'])
            prezhnij = chitat_pole(self.klyuch_file, 'AZURE_CLIENT_ID')
            try:
                uz = sozdat_uzkij(az, sub, self.gruppy, self.sejchas(), prezhnij, kontroller)
            except NetGraph:  # (а) создавать приложения нельзя — сузить сам этот ключ (директор 22.12, ❓8)
                if az.zapisi:  # в (б) уже что-то записали в Graph — на (а) не переходим вслепую
                    raise
                uz = suzit_na_meste(az, sub, self.gruppy, kontroller)
                uz['srok'] = isxodnyj['srok']
            sekrety.append(uz['secret'])
            self._sekrety.append(uz['secret'])
            try:
                proverit_uzkij(uz, self.gruppy, self.net, self.spat)
                zapisat_klyuch(self.klyuch_file, uz, self.gruppy, self.sejchas())
            except Exception:
                if uz['sposob'] == 'novyj':
                    otozvat(az, uz['app'], [uz['novyj_klyuch']])  # новый секрет не сохранён — отозвать, прежний ключ сторожа цел
                raise
            # ── ключ записан: дальше ничто не превращает успех в «не подошёл» ──
            otozvano = otozvat(az, uz['app'], uz['stare']) if uz['app'] else 0
            srok = uz['srok'].strftime('%d.%m.%Y') if uz.get('srok') else None
            self._zhurnal('prinyat', sub=sub[:8], srok=uz['srok'].strftime('%Y-%m-%d') if uz.get('srok') else '', gruppy=','.join(self.gruppy),
                          prichina=uz['rashody'], shag=uz['sposob'], kod=f'otozvano {otozvano}/{len(uz["stare"])}')
            umeet = (f'видит группу {", ".join(self.gruppy)}, читает расходы ({uz["rashody"]}), может гасить и удалять машины, '
                     f'снять роль может только Contributor у «{RG.KONTROLLER}»')
            napomnyu = (f'Ключ действует до {srok} — за {NAPOMNIT_ZA} дней напомню.' if srok else
                        'Срок ключа я не знаю — пришлите его ещё раз со строкой expires=ГГГГ-ММ-ДД (колонка Expires в портале), и я напомню заранее.')
            if uz['sposob'] == 'na_meste':
                snyal = (f'снял с него {" и ".join(uz["snyato"])}, ' if uz['snyato'] else '')
                itog = (f'✅ Принят, работает. Ваш ключ «{IMYA_NA_MESTE}» я сузил: {snyal}теперь он {umeet}. '
                        f'Сторож включится сам в течение минуты. {napomnyu}')
            else:
                itog = (f'✅ Принят, работает. Сторож получил свой узкий ключ «{IMYA_UZKOGO}»: {umeet}. '
                        f'Сторож включится сам в течение минуты. {napomnyu} Ваш ключ я не сохранил.')
        except Otkaz as e:
            self._zhurnal('ne_podoshel', prichina=skryt(str(e), self._sekrety), kod=f'zapisej {len(az.zapisi) if az else 0}')
            itog = '❗ Не подошёл: ' + str(e) + '. ' + chto_v_azure(az)
        except Exception as e:  # noqa: BLE001 — любой сбой: без тела и без ключа
            self._zhurnal('sboj', kod=type(e).__name__)
            itog = '❗ Не вышло: сбой связи с Azure или Telegram. ' + chto_v_azure(az) + ' Попробуйте ещё раз через несколько минут.'
        finally:
            if itog:
                self.otvet(itog)
            self._zabyt(*sekrety)  # исходный и узкий секреты — из памяти бота
            isxodnyj = uz = az = None
            tekst = ''

    def status(self) -> str:
        srok = srok_klyucha(self.klyuch_file)
        if not srok and chitat_pole(self.klyuch_file, 'AZURE_CLIENT_ID'):
            return 'Ключ сторожа есть, срок не известен (ключ из портала: App registrations → remlab-guard → Certificates & secrets → Expires).'
        if not srok:
            return f'Ключа у сторожа нет. Нажмите «{KNOPKA}» и вставьте ключ Azure.'
        dni = (srok - self.sejchas()).days
        return f'Ключ сторожа есть, действует до {srok.strftime("%d.%m.%Y")} (осталось {dni} дн.).'

    def napominanie(self, state: dict) -> None:
        """Раз в сутки: ключ сторожа кончается через ≤ 30 дн. → одно сообщение владельцу."""
        srok = srok_klyucha(self.klyuch_file)
        segodnya = self.sejchas().strftime('%Y-%m-%d')
        if srok and (srok - self.sejchas()).days <= NAPOMNIT_ZA and state.get('napomnil') != segodnya:
            self.otvet(f'❗ Ключ сторожа кончается {srok.strftime("%d.%m.%Y")}. Нажмите «{KNOPKA}» и вставьте ключ Azure — сделаю новый.')
            state['napomnil'] = segodnya

    def opros(self, state: dict, sohranit=None) -> None:
        st, d = self.tg('getUpdates', offset=state.get('offset', 0), timeout=50, allowed_updates=['message', 'edited_message'])
        if st != 200 or not d.get('ok'):
            self._zhurnal('tg_oshibka', kod=str(st))
            self.spat(15)
            return
        for upd in d.get('result', []):
            state['offset'] = upd['update_id'] + 1
            if sohranit:
                sohranit(state)  # отметка «взято» — ДО обработки: перезапуск посреди шагов не повторит то же сообщение (Codex r3 §3)
            self.obrabotat(upd)
        self.napominanie(state)


def zamok(path: str) -> int:
    """Один бот за раз (Codex r3 §3: два экземпляра — гонка шагов в Azure): замок файла, держится до конца процесса."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise Otkaz('бот уже запущен (замок занят) — второй не запускаю') from None
    return fd


def sohranit_sostoyanie(statef: str, state: dict) -> None:
    tmp = statef + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(state, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, statef)


def proba() -> int:
    """Без сети: файлы на месте и закрыты."""
    ploho = []
    for path, nado in ((TOKEN_FILE, 0o600), (os.path.dirname(KLYUCH_FILE), 0o700), (STATE_DIR, 0o700)):
        try:
            s = os.stat(path)
            if stat.S_IMODE(s.st_mode) & 0o077:
                ploho.append(f'{path}: права {oct(stat.S_IMODE(s.st_mode))}, нужно {oct(nado)}')
            if s.st_uid != os.getuid():
                ploho.append(f'{path}: владелец не эта учётка')
        except OSError as e:
            ploho.append(f'{path}: {e.strerror}')
    for path in (os.path.dirname(KONTROLLER_FILE), KONTROLLER_FILE):  # id контроллера — файл root, запись только у root
        try:
            s = os.lstat(path)
            if stat.S_ISLNK(s.st_mode) or s.st_uid != KORNEVOJ_UID or stat.S_IMODE(s.st_mode) & 0o022:
                ploho.append(f'{path}: нужен владелец root и запись только у root')
        except OSError as e:
            ploho.append(f'{path}: {e.strerror}')
    print('проба: ' + ('всё закрыто и на месте' if not ploho else '; '.join(ploho)))
    return 1 if ploho else 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if '--proba' in argv:
        return proba()
    try:
        zamok(os.path.join(STATE_DIR, 'bot.lock'))
    except Otkaz as e:
        sys.stderr.write(str(e) + '\n')
        return 1
    token = open(TOKEN_FILE, encoding='utf-8').read().strip()
    statef = os.path.join(STATE_DIR, 'bot-state.json')
    state = json.load(open(statef)) if os.path.exists(statef) else {}
    bot = Bot(token, zhurnal=Zhurnal(os.path.join(STATE_DIR, 'bot.log')))
    with contextlib.suppress(Exception):
        bot.menyu()
    while True:
        try:
            bot.opros(state, sohranit=lambda s: sohranit_sostoyanie(statef, s))
            sohranit_sostoyanie(statef, state)
        except Exception as e:  # noqa: BLE001 — сеть Telegram: строка в журнал без тела, пауза, дальше (не трассировка в journal)
            bot._zhurnal('sboj', kod=type(e).__name__, shag='opros')
            bot.spat(15)


if __name__ == '__main__':
    sys.exit(main())
