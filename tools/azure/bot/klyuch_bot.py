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
  5. проверяет узкий ключ вызовами ТОЛЬКО на чтение (группа, расходы, список его ролей — ничего лишнего, условие на месте);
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
        try:
            chast = self.token(ARM).split('.')[1]
            oid = json.loads(base64.urlsafe_b64decode(chast + '=' * (-len(chast) % 4))).get('oid', '')
        except (IndexError, ValueError):
            oid = ''
        if not GUID.match(oid):
            raise Otkaz('не понял, чей это ключ (в токене Azure нет oid)')
        return oid

    def zapros(self, method: str, base: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        scope = ARM if base == ARM else 'https://graph.microsoft.com'
        h = {'Authorization': 'Bearer ' + self.token(scope), 'Content-Type': 'application/json'}
        return self.net(method, base + path, h, json.dumps(body).encode() if body is not None else None)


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


def sozdat_uzkij(az: Azure, sub: str, gruppy: list[str], sejchas: datetime, prezhnij_client: str | None = None) -> dict:
    """Из исходного ключа — узкий ключ сторожа. Возвращает {tenant, client, secret, sub, srok}. Исходный ключ дальше не нужен."""
    for g in gruppy:
        st, d = az.zapros('GET', ARM, f'/subscriptions/{sub}/resourceGroups/{g}?api-version=2021-04-01')
        if st == 404:
            raise Otkaz(f'в подписке нет группы ресурсов «{g}»')
        if st != 200:
            raise Otkaz(f'ключ не видит группу «{g}» (код {kod_oshibki(d) or st})')
    app = najti_ili_sozdat_app(az, prezhnij_client)
    kontroller = najti_kontroller(az, sub, gruppy, krome=(az.oid(),))  # до первой записи в ARM: не нашли — ролей не раздавали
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
    rol_id, shirina = dat_roli_storozha(az, sub, gruppy, sp['id'], kontroller)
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
        if st not in (200, 201, 409):  # 409 RoleAssignmentExists — уже есть, это норма при повторе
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
        if st in (200, 201, 409):
            shirina[imya] = 'подписка'
            continue
        if st != 403:
            raise Otkaz(f'роль чтения не назначена (код {kod_oshibki(d) or st})')
        shirina[imya] = 'группы RemLab'
        for o in oblasti:
            st, d = naznachit(az, o, rd + rol, principal)
            if st not in (200, 201, 409):
                raise Otkaz(f'роль чтения не назначена (код {kod_oshibki(d) or st})')
    return rol_id, shirina


def roli_vhoda(az: Azure, sub: str, gruppy: list[str], principal: str) -> list[dict]:
    """Роли входа, действующие на группах RemLab (и унаследованные с подписки): [{id, rol, scope, uslovie}]."""
    flt = urllib.parse.quote(f"assignedTo('{principal}')")
    out = {}
    for g in gruppy:
        st, d = az.zapros('GET', ARM, f'/subscriptions/{sub}/resourceGroups/{g}/providers/Microsoft.Authorization/roleAssignments'
                                      f'?api-version=2022-04-01&$filter={flt}')
        if st != 200:
            raise Otkaz(f'ключ не видит свои роли (код {kod_oshibki(d) or st})')
        for a in d.get('value', []):
            p = a.get('properties', {})
            out[a.get('id', '')] = {'id': a.get('id', ''), 'rol': p.get('roleDefinitionId', '').rsplit('/', 1)[-1],
                                    'scope': p.get('scope', ''), 'uslovie': p.get('condition') or ''}
    return list(out.values())


def najti_kontroller(az: Azure, sub: str, gruppy: list[str], krome: tuple = ()) -> str:
    """Id входа `remlab-controller`: по имени через Graph; нет права — единственное приложение с Contributor на группе (кроме своих)."""
    st, d = az.zapros('GET', GRAPH, '/servicePrincipals?$filter=' + urllib.parse.quote(f"displayName eq '{RG.KONTROLLER}'"))
    if st == 200:
        v = [s.get('id') for s in d.get('value', []) if GUID.match(str(s.get('id', '')))]
        if len(v) == 1:
            return v[0]
        if len(v) > 1:
            raise Otkaz(f'в каталоге несколько приложений «{RG.KONTROLLER}» — не знаю, у какого снимать роль')
    kandidaty = set()
    flt = urllib.parse.quote('atScope()')
    for g in gruppy:
        st, d = az.zapros('GET', ARM, f'/subscriptions/{sub}/resourceGroups/{g}/providers/Microsoft.Authorization/roleAssignments'
                                      f'?api-version=2022-04-01&$filter={flt}')
        if st != 200:
            raise Otkaz(f'ключ не видит роли в группе «{g}» (код {kod_oshibki(d) or st})')
        for a in d.get('value', []):
            p = a.get('properties', {})
            if (p.get('roleDefinitionId', '').rsplit('/', 1)[-1] == CONTRIBUTOR and p.get('principalType') == 'ServicePrincipal'
                    and p.get('principalId') not in krome):
                kandidaty.add(p.get('principalId'))
    if len(kandidaty) == 1:
        return kandidaty.pop()
    raise Otkaz(f'не нашёл «{RG.KONTROLLER}» однозначно (приложений с Contributor на RemLab: {len(kandidaty)}) — '
                'без него сторожу нечего снимать')


def suzit_na_meste(az: Azure, sub: str, gruppy: list[str]) -> dict:
    """(а) Ключ владельца `remlab-guard` (Contributor + UAA на RemLab) сделать узким: роль сторожа с условием, чтение,
    потом снять Contributor и UAA (UAA — последним: им и снимаем). Всё проверяется ДО первой записи; повтор — с того же места."""
    ya = az.oid()
    roli = roli_vhoda(az, sub, gruppy, ya)
    rol_id = guid_dlya('rol', sub)
    dopustimo = {CONTRIBUTOR, UAA, COST_READER, READER, rol_id}
    chuzhie = [r for r in roli if r['rol'] not in dopustimo]
    if chuzhie:
        raise Otkaz(f'у ключа есть роли кроме Contributor, User Access Administrator и чтения ({len(chuzhie)}) — '
                    'сужать его на месте не буду; ничего не менял')
    grp = {f'/subscriptions/{sub}/resourceGroups/{g}'.lower() for g in gruppy}
    shirokie = [r for r in roli if r['rol'] in SHIROKIE]
    vyshe = [r for r in shirokie if r['scope'].lower() not in grp]
    if vyshe:
        raise Otkaz(f'роль {SHIROKIE[vyshe[0]["rol"]]} у ключа дана на всю подписку — снять её отсюда нельзя; ничего не менял')
    svoya = [r for r in roli if r['rol'] == rol_id]
    if svoya and not shirokie:  # уже сужен (повторная вставка): ничего не пишем, только проверка и запись файла
        kontroller = next((g for g in GUID_V_TEKSTE.findall(svoya[0]['uslovie']) if g != CONTRIBUTOR), '')
        na_podpiske = {r['rol'] for r in roli if r['scope'].lower() == f'/subscriptions/{sub}'.lower()}
        shirina = {k: 'подписка' if rol in na_podpiske else 'группы RemLab' for k, rol in (('rashody', COST_READER), ('vidit', READER))}
        return {'tenant': az.tenant, 'client': az.client, 'secret': az._secret, 'sub': sub, 'srok': None,
                'principal': ya, 'rol': rol_id, 'rashody': shirina['rashody'], 'vidit': shirina['vidit'], 'kontroller': kontroller,
                'app': None, 'novyj_klyuch': None, 'stare': [], 'sposob': 'na_meste', 'snyato': []}
    if not any(r['rol'] == UAA for r in shirokie):
        raise Otkaz(NET_PRAVA_GRAPH + '; сузить этот ключ на месте тоже нельзя — ' + NET_PRAV_ROLI)
    kontroller = najti_kontroller(az, sub, gruppy, krome=(ya,))
    _, shirina = dat_roli_storozha(az, sub, gruppy, ya, kontroller, est=roli)
    snyato = []
    for r in sorted(shirokie, key=lambda r: r['rol'] == UAA):  # UAA — последним
        st, d = az.zapros('DELETE', ARM, f"{r['id']}?api-version=2022-04-01")
        if st not in (200, 204, 404):
            ostalos = ', '.join(SHIROKIE[x['rol']] for x in shirokie if SHIROKIE[x['rol']] not in snyato)
            raise Otkaz(f'роль сторожа дана, но снять с ключа не смог: {ostalos} (код {kod_oshibki(d) or st}). '
                        'Вставьте ключ ещё раз — продолжу с этого места')
        snyato.append(SHIROKIE[r['rol']])
    return {'tenant': az.tenant, 'client': az.client, 'secret': az._secret, 'sub': sub, 'srok': None,
            'principal': ya, 'rol': rol_id, 'rashody': shirina['rashody'], 'vidit': shirina['vidit'], 'kontroller': kontroller,
            'app': None, 'novyj_klyuch': None, 'stare': [], 'sposob': 'na_meste', 'snyato': snyato}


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


def proverit_uzkij(uz: dict, gruppy: list[str], net=http, spat=time.sleep) -> None:
    """Только чтение: войти узким ключом, увидеть группу, прочитать расходы, убедиться, что лишних ролей нет."""
    az = Azure(uz['tenant'], uz['client'], uz['secret'], net, spat)
    az.token(ARM, popytok=9)
    sub = uz['sub']
    for g in gruppy:
        for i in range(18):  # роли расходятся по Azure до 3 мин
            st, d = az.zapros('GET', ARM, f'/subscriptions/{sub}/resourceGroups/{g}?api-version=2021-04-01')
            if st == 200 or st not in (401, 403):
                break
            spat(10)
        if st != 200:
            raise Otkaz(f'узкий ключ не видит группу «{g}» (код {kod_oshibki(d) or st}) — права ещё расходятся, вставьте ключ ещё раз через 5 мин')
    oblast = f'/subscriptions/{sub}' if uz['rashody'] == 'подписка' else f'/subscriptions/{sub}/resourceGroups/{gruppy[0]}'
    st, d = az.zapros('POST', ARM, f'{oblast}/providers/Microsoft.CostManagement/query?api-version=2023-03-01',
                      {'type': 'ActualCost', 'timeframe': 'MonthToDate', 'dataset': {'granularity': 'None',
                       'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}}}})
    if st != 200:
        raise Otkaz(f'узкий ключ не читает расходы (код {kod_oshibki(d) or st})')
    try:
        roli = roli_vhoda(az, sub, gruppy, uz['principal'])  # список в группе включает и унаследованные с подписки
    except Otkaz as e:
        raise Otkaz('узкий ' + str(e))
    lishnie = [r for r in roli if r['rol'] not in {uz['rol'], COST_READER, READER}]
    if lishnie:
        raise Otkaz(f'у ключа сторожа лишние роли ({len(lishnie)}) — не сохраняю')
    nado = uslovie_snyatiya(uz['kontroller']) if uz.get('kontroller') else None
    if any(r['rol'] == uz['rol'] and (not nado or prostoe(r['uslovie']) != prostoe(nado)) for r in roli):
        raise Otkaz('на роли сторожа нет условия «снимать только Contributor у ' + RG.KONTROLLER + '» — не сохраняю')


# ── файл ключа ──────────────────────────────────────────────────────────────────────────────────────────────────────
def zapisat_klyuch(path: str, uz: dict, gruppy: list[str], sejchas: datetime) -> None:
    papka = os.path.dirname(path)
    st = os.stat(papka)
    if stat.S_IMODE(st.st_mode) != 0o700 or st.st_uid != os.getuid():
        raise Otkaz('папка ключа не закрыта (нужно 700 и владелец — учётка сторожа) — не сохраняю')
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
    def __init__(self, token: str, net=http, spat=time.sleep, zhurnal=None, klyuch_file=KLYUCH_FILE, gruppy=None, sejchas=None):
        self._token = token
        self.net, self.spat = net, spat
        self.log = zhurnal or Zhurnal(None)
        self.klyuch_file = klyuch_file
        self.gruppy = gruppy or GRUPPY
        self.sejchas = sejchas or (lambda: datetime.now(timezone.utc))
        self._sekrety: list[str] = [token]

    def tg(self, metod: str, **params) -> tuple[int, dict]:
        body = skryt(json.dumps(params, ensure_ascii=False), self._sekrety).encode()
        return self.net('POST', f'https://api.telegram.org/bot{self._token}/{metod}', {'Content-Type': 'application/json'}, body)

    def otvet(self, tekst: str, **kw):
        self.tg('sendMessage', chat_id=VLADELEC, text=skryt(tekst, self._sekrety), **kw)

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
            return CZ.chto_zapushcheno(az, sub, 'подписка' if uz['read'] == 'subscription' else 'группы RemLab', oblast, self.sejchas())
        except (Otkaz, CZ.NeChitaetsya) as e:
            return '❗ Не смог посмотреть: ' + str(e)
        except Exception as e:  # noqa: BLE001
            self.log('sboj', kod=type(e).__name__, shag='zapushcheno')
            return '❗ Не смог посмотреть: сбой связи с Azure, попробуйте через минуту.'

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
                       'Сообщение я сразу удалю, ключ дальше не храню: сделаю из него отдельный узкий ключ только для сторожа.',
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
        # 1. удалить сообщение с ключом — ДО любого другого шага
        st, d = self.tg('deleteMessage', chat_id=VLADELEC, message_id=m.get('message_id'))
        udaleno = st == 200 and d.get('ok')
        self.log('udalil' if udaleno else 'ne_udalil', msg=m.get('message_id'))
        if not udaleno:
            self.otvet('❗ Не смог удалить ваше сообщение с ключом — удалите его в чате сами (долгое нажатие → Удалить).')
        isxodnyj = None
        try:
            isxodnyj = razobrat(tekst)
            self._sekrety.append(isxodnyj['secret'])
            self.otvet('⏳ Ключ получил, проверяю и делаю узкий ключ для сторожа — до 3 минут.')
            az = Azure(isxodnyj['tenant'], isxodnyj['client'], isxodnyj['secret'], self.net, self.spat)
            sub = vybrat_podpisku(az, isxodnyj['sub'])
            prezhnij = chitat_pole(self.klyuch_file, 'AZURE_CLIENT_ID')
            try:
                uz = sozdat_uzkij(az, sub, self.gruppy, self.sejchas(), prezhnij)
            except NetGraph:  # (а) создавать приложения нельзя — сузить сам этот ключ (директор 22.12, ❓8)
                uz = suzit_na_meste(az, sub, self.gruppy)
                uz['srok'] = isxodnyj['srok']
            self._sekrety.append(uz['secret'])
            try:
                proverit_uzkij(uz, self.gruppy, self.net, self.spat)
                zapisat_klyuch(self.klyuch_file, uz, self.gruppy, self.sejchas())
            except Exception:
                if uz['sposob'] == 'novyj':
                    otozvat(az, uz['app'], [uz['novyj_klyuch']])  # новый секрет не сохранён — отозвать, прежний ключ сторожа цел
                raise
            otozvano = otozvat(az, uz['app'], uz['stare']) if uz['app'] else 0
            srok = uz['srok'].strftime('%d.%m.%Y') if uz.get('srok') else None
            self.log('prinyat', sub=sub[:8], srok=uz['srok'].strftime('%Y-%m-%d') if uz.get('srok') else '', gruppy=','.join(self.gruppy),
                     prichina=uz['rashody'], shag=uz['sposob'], kod=f'otozvano {otozvano}/{len(uz["stare"])}')
            umeet = (f'видит группу {", ".join(self.gruppy)}, читает расходы ({uz["rashody"]}), может гасить и удалять машины, '
                     f'снять роль может только Contributor у «{RG.KONTROLLER}»')
            napomnyu = (f'Ключ действует до {srok} — за {NAPOMNIT_ZA} дней напомню.' if srok else
                        'Срок ключа я не знаю — пришлите его ещё раз со строкой expires=ГГГГ-ММ-ДД (колонка Expires в портале), и я напомню заранее.')
            if uz['sposob'] == 'na_meste':
                snyal = (f'снял с него {" и ".join(uz["snyato"])}, ' if uz['snyato'] else '')
                self.otvet(f'✅ Принят, работает. Ваш ключ «{IMYA_NA_MESTE}» я сузил: {snyal}теперь он {umeet}. '
                           f'Сторож включится сам в течение минуты. {napomnyu}')
            else:
                self.otvet(f'✅ Принят, работает. Сторож получил свой узкий ключ «{IMYA_UZKOGO}»: {umeet}. '
                           f'Сторож включится сам в течение минуты. {napomnyu} Ваш ключ я не сохранил.')
        except Otkaz as e:
            self.log('ne_podoshel', prichina=skryt(str(e), self._sekrety))
            self.otvet('❗ Не подошёл: ' + str(e) + '. Ничего не сохранено.')
        except Exception as e:  # noqa: BLE001 — любой сбой: без тела и без ключа
            self.log('sboj', kod=type(e).__name__)
            self.otvet('❗ Не подошёл: сбой связи с Azure или Telegram, попробуйте ещё раз через несколько минут. Ничего не сохранено.')
        finally:
            isxodnyj = None  # исходный ключ — только в памяти на время шагов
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

    def opros(self, state: dict) -> None:
        st, d = self.tg('getUpdates', offset=state.get('offset', 0), timeout=50, allowed_updates=['message', 'edited_message'])
        if st != 200 or not d.get('ok'):
            self.log('tg_oshibka', kod=str(st))
            self.spat(15)
            return
        for upd in d.get('result', []):
            state['offset'] = upd['update_id'] + 1
            self.obrabotat(upd)
        self.napominanie(state)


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
    print('проба: ' + ('всё закрыто и на месте' if not ploho else '; '.join(ploho)))
    return 1 if ploho else 0


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if '--proba' in argv:
        return proba()
    token = open(TOKEN_FILE, encoding='utf-8').read().strip()
    statef = os.path.join(STATE_DIR, 'bot-state.json')
    state = json.load(open(statef)) if os.path.exists(statef) else {}
    bot = Bot(token, zhurnal=Zhurnal(os.path.join(STATE_DIR, 'bot.log')))
    bot.menyu()
    while True:
        bot.opros(state)
        tmp = statef + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(state, f)
        os.replace(tmp, statef)


if __name__ == '__main__':
    sys.exit(main())
