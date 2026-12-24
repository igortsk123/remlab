"""azure_storozh — Azure-часть сторожа денег (Z113, k6; план `plan-storozh-boevoj.md`). Лежит РЯДОМ с remlab_guard.py (/opt/remlab-guard, root, 644).

Что делает:
  • читает Azure (ARM, Monitor, цены) ключом сторожа и собирает тот же `snimok`, что раньше читался из файла (`remlab_guard.tik`);
  • в боевом режиме исполняет решения лестницы: освободить VM, остановить job, удалить развёртывание OpenAI, снять Contributor у контроллера.
Режимы (файл `/etc/remlab-guard.d/rezhim`, пишет только root): `proba` — сюда не заходим (сеть и ключ не нужны), `chitat` — только чтение:
`Azure.zapis` в нём отказывает, ЕДИНСТВЕННЫЙ POST — токен; `boevoj` — читает и действует.
Только стандартная библиотека, ни нейросетей, ни наших пакетов. Секрет ключа нигде не печатается и не попадает в ошибки: наружу идут
только числовой код ответа и `error.code` Azure (короткая латиница).
Всё, на что сторож действует, — внутри группы (`/subscriptions/<sub>/resourceGroups/<grupa>/providers/…`) и только из СВЕЖЕГО чтения.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ARM = 'https://management.azure.com'
LOGIN = 'https://login.microsoftonline.com'
PRICES = 'https://prices.azure.com/api/retail/prices'
API = dict(res='2021-04-01', vm='2024-03-01', disk='2023-04-02', job='2024-03-01', oai='2023-05-01', metrics='2018-01-01', authz='2022-04-01')
GUID = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
CONTRIBUTOR = 'b24988ac-6180-42a0-ab88-20f7382dd24c'
TIPY = {'microsoft.compute/virtualmachines': 'vm', 'microsoft.app/jobs': 'ca_job', 'microsoft.cognitiveservices/accounts': 'openai',
        'microsoft.compute/virtualmachinescalesets': 'vmss', 'microsoft.storage/storageaccounts': 'blob',
        'microsoft.containerregistry/registries': 'acr', 'microsoft.servicebus/namespaces': 'servicebus',
        'microsoft.keyvault/vaults': 'keyvault', 'microsoft.compute/disks': 'disk', 'microsoft.compute/sshpublickeys': 'sshkey',
        'microsoft.app/managedenvironments': 'ca_env', 'microsoft.network/publicipaddresses': 'publichnyj_ip'}
PREFIKSY_TIPOV = (('microsoft.insights/', 'monitor'), ('microsoft.operationalinsights/', 'monitor'), ('microsoft.network/', 'set'))
VYCHISLITELNYE = ('vm', 'vmss', 'ca_job', 'openai')


class Oshibka(Exception):
    """Сообщение — только безопасное: этап, числовой код, error.code. Ни тела ответа, ни ключа."""


def _kod(d):
    e = d.get('error') if isinstance(d, dict) else None
    k = e.get('code') if isinstance(e, dict) else e
    return k if isinstance(k, str) and re.fullmatch(r'[A-Za-z0-9_.\-]{1,60}', k) else ''


def http_urllib(method, url, zagolovki, telo, taimaut=15):
    if not url.startswith((ARM + '/', LOGIN + '/', PRICES)):
        raise Oshibka('адрес вне списка')
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=telo, method=method, headers=zagolovki), timeout=taimaut) as o:
            st, b = o.status, o.read(4_000_000)
    except urllib.error.HTTPError as e:
        st, b = e.code, e.read(200_000)
    except (urllib.error.URLError, OSError, TimeoutError):
        raise Oshibka('сеть') from None
    try:
        return st, json.loads(b or b'{}')
    except ValueError:
        return st, {}


class Azure:
    def __init__(self, tenant, client, secret, http=http_urllib, rezhim='chitat'):
        if not re.fullmatch(GUID, str(tenant).lower()) or not re.fullmatch(GUID, str(client).lower()) or not secret:
            raise Oshibka('нет tenant/client/secret ключа сторожа')
        self._t, self._c, self._s, self.http, self.rezhim, self._tok = tenant, client, secret, http, rezhim, None

    def _token(self):
        if not self._tok:
            telo = urllib.parse.urlencode(dict(grant_type='client_credentials', client_id=self._c, client_secret=self._s, scope=ARM + '/.default')).encode()
            st, d = self.http('POST', f'{LOGIN}/{self._t}/oauth2/v2.0/token', {'Content-Type': 'application/x-www-form-urlencoded'}, telo)
            if st != 200 or not isinstance(d, dict) or not d.get('access_token'):
                raise Oshibka(f'токен: {st} {_kod(d)}'.strip())
            self._tok = d['access_token']
        return {'Authorization': 'Bearer ' + self._tok}

    def _url(self, put):
        return put if put.startswith(ARM + '/') else ARM + put

    def get(self, put):
        st, d = self.http('GET', self._url(put), self._token(), None)
        if st != 200 or not isinstance(d, dict):
            raise Oshibka(f'чтение {st} {_kod(d)}'.strip())
        return d

    def get_vse(self, put, maks=20):
        out, url = [], put
        for _ in range(maks):
            d = self.get(url)
            out += d.get('value') or []
            url = d.get('nextLink') or d.get('@odata.nextLink')
            if not url:
                return out
            if not url.startswith(ARM + '/'):
                raise Oshibka('nextLink вне Azure')
        raise Oshibka('слишком много страниц')

    def zapis(self, method, put, telo=None):
        """POST/DELETE ресурса группы. Только в боевом режиме (в `chitat` — отказ ДО сети). Возвращает числовой код."""
        if self.rezhim != 'boevoj':
            raise Oshibka('запись не в боевом режиме')
        if method not in ('POST', 'DELETE'):
            raise Oshibka('метод')
        st, _ = self.http(method, self._url(put), self._token(), b'' if telo is None else telo)   # POST без тела Azure может отклонить (411): шлём пустое
        return st


def iz_okruzheniya(env, rezhim, http=None):
    """Azure-клиент и подписка из окружения службы (EnvironmentFile юнита: AZURE_TENANT_ID, AZURE_CLIENT_ID, AZURE_CLIENT_SECRET, AZURE_SUBSCRIPTION_ID)."""
    sub = str(env.get('AZURE_SUBSCRIPTION_ID', '')).lower()
    if not re.fullmatch(GUID, sub):
        raise Oshibka('нет AZURE_SUBSCRIPTION_ID')
    return Azure(env.get('AZURE_TENANT_ID', ''), env.get('AZURE_CLIENT_ID', ''), env.get('AZURE_CLIENT_SECRET', ''), http or http_urllib, rezhim), sub


# ── чтение ──────────────────────────────────────────────────────────────────────────────────────
def _tip(typ):
    typ = str(typ).lower()
    if typ in TIPY:
        return TIPY[typ]
    return next((v for p, v in PREFIKSY_TIPOV if typ.startswith(p)), 'drugoe:' + typ)


def _metriki(az, id_, now):
    """Простой: CPU и сеть по минутам за 25 мин. Мало точек (метрики запаздывают) — поля не даём: не «простой»."""
    t = lambda d: d.strftime('%Y-%m-%dT%H:%M:%SZ')  # noqa: E731
    q = urllib.parse.urlencode({'api-version': API['metrics'], 'metricnames': 'Percentage CPU,Network In Total,Network Out Total',
                                'timespan': f'{t(now - timedelta(minutes=25))}/{t(now)}', 'interval': 'PT1M', 'aggregation': 'Average,Total'})
    d = az.get(f'{id_}/providers/microsoft.insights/metrics?{q}')
    po = {m['name']['value']: ((m.get('timeseries') or [{}])[0].get('data') or []) for m in d.get('value', [])}
    cpu = [p['average'] for p in po.get('Percentage CPU', []) if p.get('average') is not None]
    vh = {p['timeStamp']: p.get('total') for p in po.get('Network In Total', [])}
    iskh = {p['timeStamp']: p.get('total') for p in po.get('Network Out Total', [])}
    seti = [(vh.get(k) or 0) + (iskh.get(k) or 0) for k in sorted(set(vh) | set(iskh)) if vh.get(k) is not None or iskh.get(k) is not None]
    if len(cpu) < 15 or len(seti) < 15:
        return {}
    return dict(cpu_pct=max(cpu[-20:]), set_mb_min=max(seti[-20:]) / 1e6)


def _gib(s):
    m = re.fullmatch(r'\s*([0-9.]+)\s*(Gi|G|Mi|M)?\s*', str(s))
    return 0.0 if not m else float(m.group(1)) * {'Gi': 1, 'G': 1, 'Mi': 1 / 1024, 'M': 1 / 1024, None: 1}[m.group(2)]


def _snimok(az, sub, grupa, now, videl):
    oblast = f'/subscriptions/{sub}/resourceGroups/{grupa}'
    novoe, resursy, now_s = {}, [], now.isoformat()
    for x in az.get_vse(f"{oblast}/resources?api-version={API['res']}"):
        id_ = str(x['id'])
        if not id_.lower().startswith(oblast.lower() + '/providers/'):
            continue                                         # чужое из ответа не берём
        tip = _tip(x['type'])
        r = dict(id=id_, tip=tip, teg_job=(x.get('tags') or {}).get('job'), teg_servis=(x.get('tags') or {}).get('remlab-servis'),
                 teg_do=(x.get('tags') or {}).get('remlab-do'),
                 rabotaet=False, loc=x.get('location'))
        if tip == 'vm':
            d = az.get(f"{id_}?api-version={API['vm']}&$expand=instanceView")
            p, st = d.get('properties', {}), [s for s in (d.get('properties', {}).get('instanceView', {}).get('statuses') or [])]
            r.update(sku=p.get('hardwareProfile', {}).get('vmSize'), spot=p.get('priority') == 'Spot')
            zap = [s for s in st if s.get('code') == 'PowerState/running']
            r['rabotaet'] = bool(zap)
            if zap:
                novoe[id_] = zap[0].get('time') or videl.get(id_) or now_s
                r['nachalo'] = novoe[id_]
                r.update(_metriki(az, id_, now))
        elif tip == 'vmss':
            d = az.get(f"{id_}?api-version={API['vm']}")
            r['rabotaet'] = int((d.get('sku') or {}).get('capacity') or 0) > 0
            r['teg_job'] = None                              # контроллер наборов не создаёт: любой — неизвестный вычислительный
            if r['rabotaet']:
                novoe[id_] = videl.get(id_) or now_s
                r['nachalo'] = novoe[id_]
        elif tip == 'ca_job':
            ex = [e for e in az.get_vse(f"{id_}/executions?api-version={API['job']}") if (e.get('properties') or {}).get('status') == 'Running']
            r['rabotaet'] = bool(ex)
            cont = (az.get(f"{id_}?api-version={API['job']}").get('properties', {}).get('template', {}).get('containers') or [])
            r.update(vcpu=sum(float((c.get('resources') or {}).get('cpu') or 0) for c in cont),
                     gib=sum(_gib((c.get('resources') or {}).get('memory')) for c in cont))
            if ex:
                novoe[id_] = min(str(e['properties'].get('startTime') or videl.get(id_) or now_s) for e in ex)
                r['nachalo'] = novoe[id_]
        elif tip == 'openai':
            razv = az.get_vse(f"{id_}/deployments?api-version={API['oai']}")
            r.update(razv=[str(z['id']) for z in razv], rabotaet=bool(razv),
                     razv_info=[dict(imya=str(z.get('name') or str(z['id']).rsplit('/', 1)[-1]), model=((z.get('properties') or {}).get('model') or {}).get('name'),
                                     versiya=((z.get('properties') or {}).get('model') or {}).get('version'), sku=(z.get('sku') or {}).get('name'),
                                     tpm_k=(z.get('sku') or {}).get('capacity')) for z in razv])        # что вернуть, если сторож снимет по счёту
            if razv:
                novoe[id_] = videl.get(id_) or now_s
                r['nachalo'] = novoe[id_]
        resursy.append(r)
    diski = sum(float((d.get('properties') or {}).get('diskSizeGB') or 0)
                for d in az.get_vse(f"{oblast}/providers/Microsoft.Compute/disks?api-version={API['disk']}"))
    return dict(azure_ok=True, resursy=resursy, hranilishche=dict(diski_gb=diski)), novoe


def snimok(az, sub, grupa, now, videl):
    """Свежее чтение группы → (snimok, videl). Любая ошибка (ARM, Monitor, формат ответа) — `azure_ok: False` с безопасным кодом."""
    try:
        return _snimok(az, sub, grupa, now, videl or {})
    except Oshibka as e:
        return dict(azure_ok=False, oshibka=str(e)), videl or {}
    except (KeyError, ValueError, TypeError, AttributeError):
        return dict(azure_ok=False, oshibka='формат ответа'), videl or {}


def ceny_zhivye(http, snimok_, kesh, now):
    """Цены VM из публичных Retail Prices для размеров/регионов из снимка; кэш на сутки (kesh = {'ts','ceny'}). Нет цены — ключа нет."""
    if kesh and kesh.get('ts') and (now - datetime.fromisoformat(kesh['ts'])).total_seconds() < 86400 and kesh.get('ceny') is not None:
        return kesh
    ceny = dict((kesh or {}).get('ceny') or {})
    for sku, loc in sorted({(r.get('sku'), r.get('loc')) for r in snimok_.get('resursy', []) if r['tip'] == 'vm' and r.get('sku') and r.get('loc')}):
        flt = f"serviceName eq 'Virtual Machines' and armRegionName eq '{loc}' and armSkuName eq '{sku}' and priceType eq 'Consumption'"
        try:
            st, d = http('GET', PRICES + '?' + urllib.parse.urlencode({'$filter': flt}), {}, None)
        except Oshibka:
            continue
        for it in (d.get('Items') or []) if st == 200 and isinstance(d, dict) else []:
            nm, pr = str(it.get('skuName', '')), str(it.get('productName', ''))
            if it.get('currencyCode') != 'USD' or 'Windows' in pr or 'Low Priority' in nm or not isinstance(it.get('retailPrice'), (int, float)):
                continue
            ceny[f"{sku}|{'spot' if 'Spot' in nm else 'obych'}"] = it['retailPrice']
    return dict(ts=now.isoformat(), ceny=ceny)


SCHET_KESH_S, SCHET_POVTOR_S = 120, 60     # метрики Azure Monitor запаздывают на минуту: читаем не чаще раза в 2 минуты; сбой — повтор через минуту
# Цены Global Standard, долл. за 1 млн токенов: (вход, выход, вход длинного контекста, выход длинного контекста), публичный прайс (r4, 24.12).
# Свои — в файле цен сторожа: {"gpt_1m": {"модель": [вход, выход]}} (длинная = короткая) или [вход, выход, вход_длинный, выход_длинный].
# Метрики Azure Monitor дают сумму токенов за интервал, а не размер каждого запроса: ступень запроса (вход > 200 тыс. — длинная) неизвестна →
# считаем по длинной (решение директора 24.12, ❓44: недосчёт опаснее для потолка владельца). Модель не из таблицы — цена самой дорогой модели.
CENY_GPT_1M = {'gpt-6.3-astra': (8.0, 40.0, 16.0, 60.0), 'gpt-6-luna': (0.1, 0.5, 0.2, 0.75)}
STUPEN_NEIZVESTNA = 2        # индекс цены входа в кортеже: 2 = длинная ступень (выход — следующий)


def _ceny_gpt(ceny_gpt):
    tab = dict(CENY_GPT_1M)
    for k, v in (ceny_gpt or {}).items():
        if isinstance(v, (list, tuple)) and len(v) in (2, 4) and all(isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 for x in v):
            tab[str(k)] = tuple(float(x) for x in (v if len(v) == 4 else (v[0], v[1], v[0], v[1])))
    return tab


def _tokeny_po_razv(az, uchetka_id, ot, do, shag):
    """Метрики токенов учётки по развёртываниям за [ot, do): {имя развёртывания: [вход, выход]}. Только чтение (Azure Monitor)."""
    t = lambda d: d.strftime('%Y-%m-%dT%H:%M:%SZ')  # noqa: E731
    q = urllib.parse.urlencode({'api-version': API['metrics'], 'metricnames': 'ProcessedPromptTokens,GeneratedTokens', 'aggregation': 'Total',
                                'timespan': f'{t(ot)}/{t(do)}', 'interval': shag, '$filter': "ModelDeploymentName eq '*'"}, quote_via=urllib.parse.quote)
    out = {}
    for m in az.get(f'{uchetka_id}/providers/microsoft.insights/metrics?{q}').get('value') or []:
        k = {'processedprompttokens': 0, 'generatedtokens': 1}.get(str((m.get('name') or {}).get('value', '')).lower())
        if k is None:
            continue
        for ts in m.get('timeseries') or []:
            imya = next((str(v.get('value')) for v in ts.get('metadatavalues') or [] if str((v.get('name') or {}).get('value', '')).lower() == 'modeldeploymentname'), None)
            if imya is None:
                raise Oshibka('метрики без имени развёртывания')
            out.setdefault(imya, [0.0, 0.0])[k] += sum(float(p.get('total') or 0) for p in ts.get('data') or [])
    return out


def schet_gpt(az, uchetki, now, ceny_gpt=None):
    """Расход GPT по токенам из метрик Azure Monitor × цена модели, долл. (Cost Management опаздывает на часы и отвечает в фунтах — не годится как быстрый предел).
    uchetki — ресурсы-учётки снимка (id, razv_info: имя развёртывания → модель). Возвращает {'ok','oshibka','sutki','mesyac','valyuta','po_razv','bez_ceny','na'}.
    «Сутки» — скользящие 24 часа; «месяц» — с 1-го числа 00:00 UTC. Ступень запроса неизвестна → длинная цена. Развёртывание, которого нет в снимке (удалено недавно), — по имени, иначе по самой дорогой цене."""
    now = now.astimezone(timezone.utc)
    start_mes = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    out = dict(ok=False, oshibka='', sutki=0.0, mesyac=0.0, valyuta='USD', po_razv={}, bez_ceny=[], na=now.isoformat())
    for klyuch, ot, shag in (('sutki', now - timedelta(hours=24), 'PT1H'), ('mesyac', start_mes, 'P1D')):
        itogo, po_razv, bez_ceny = raskhod_gpt_okno(az, uchetki, ot, now, shag, ceny_gpt)
        out[klyuch] = itogo
        for imya, s in po_razv.items():
            out['po_razv'].setdefault(imya, {'sutki': 0.0, 'mesyac': 0.0})[klyuch] += s
        out['bez_ceny'] += [x for x in bez_ceny if x not in out['bez_ceny']]
    out['ok'] = True
    return out


def raskhod_gpt_okno(az, uchetki, ot, do, shag, ceny_gpt=None):
    """Расход GPT в долларах за окно [ot, do) по токенам × цена модели (ступень неизвестна → длинная): (итого, {развёртывание: долл.}, [без цены]).
    Один источник цен и ступени для потолка сторожа и для экрана «Сервисы» бота. Только чтение."""
    ceny = _ceny_gpt(ceny_gpt)
    i = STUPEN_NEIZVESTNA
    dorogo = (0.0, 0.0, max(v[i] for v in ceny.values()), max(v[i + 1] for v in ceny.values()))   # индексы как у таблицы; i == 2
    itogo, po_razv, bez_ceny = 0.0, {}, []
    for u in uchetki:
        model = {str(z.get('imya')): z.get('model') for z in u.get('razv_info') or []}
        for imya, (vh, vy) in _tokeny_po_razv(az, u['id'], ot, do, shag).items():
            c = (ceny.get(model.get(imya) or '') or ceny.get(imya)
                 or next((v for k, v in ceny.items() if k.split('-')[-1].lower() in imya.lower()), None))      # «test-…-luna» → цена luna
            if c is None:
                c = dorogo
                if imya not in bez_ceny:
                    bez_ceny.append(imya)
            s = (vh * c[i] + vy * c[i + 1]) / 1e6
            itogo += s
            po_razv[imya] = po_razv.get(imya, 0.0) + s
    return itogo, po_razv, bez_ceny


def schet_gpt_zhivoj(az, uchetki, kesh, now, ceny_gpt=None):
    """Кэш чтения расхода GPT: свежий — как есть, иначе читаем; сбой Azure — ok=False и повтор через минуту. Возвращает {'ts', 'data'}."""
    if kesh and kesh.get('ts') and kesh.get('data') is not None and (now - datetime.fromisoformat(kesh['ts'])).total_seconds() < SCHET_KESH_S:
        return kesh
    try:
        return dict(ts=now.isoformat(), data=schet_gpt(az, uchetki, now, ceny_gpt))
    except Oshibka as e:
        return dict(ts=(now - timedelta(seconds=SCHET_KESH_S - SCHET_POVTOR_S)).isoformat(),
                    data=dict(ok=False, oshibka=f'расход GPT не читается: {e}', sutki=0.0, mesyac=0.0, valyuta='USD', po_razv={}, bez_ceny=[], na=now.isoformat()))


# ── действия ────────────────────────────────────────────────────────────────────────────────────
def kontroller_id(put):
    try:
        for s in open(put, encoding='utf-8'):
            if s.startswith('KONTROLLER_OBJECT_ID='):
                v = s.split('=', 1)[1].strip().lower()
                return v if re.fullmatch(GUID, v) else None
    except OSError:
        return None
    return None


class Ispolnitel:
    PAUZA_S, MAKS_POPYTOK = 90, 3

    def __init__(self, az, sub, grupa, oid):
        self.az, self.oblast, self.oid = az, f'/subscriptions/{sub}/resourceGroups/{grupa}', oid

    def svoj(self, id_):
        i = str(id_).lower()
        return i.startswith(self.oblast.lower() + '/providers/') and '..' not in i and '?' not in i

    def _gasit(self, r, udalit):
        i, tip = r['id'], r['tip']
        if tip in ('vm', 'vmss'):
            return self.az.zapis('DELETE', f"{i}?api-version={API['vm']}") if udalit and tip == 'vm' else self.az.zapis('POST', f"{i}/deallocate?api-version={API['vm']}")
        if tip == 'ca_job':
            return self.az.zapis('POST', f"{i}/stop?api-version={API['job']}")
        sts = [self.az.zapis('DELETE', f"{d}?api-version={API['oai']}") for d in r.get('razv', []) if d.lower().startswith(i.lower() + '/deployments/') and self.svoj(d)]
        return next((s for s in sts if s not in (200, 202, 204, 404)), sts[0] if sts else 204)

    def snyat_rol(self):
        """Удалить назначение Contributor контроллера НА ГРУППЕ. Возвращает (снято, вне_группы). Чужие роли и назначения выше группы не трогает."""
        oid = self.oid
        flt = urllib.parse.urlencode({'$filter': f"principalId eq '{oid}'", 'api-version': API['authz']})
        snyato = vne = 0
        for a in self.az.get_vse(f'{self.oblast}/providers/Microsoft.Authorization/roleAssignments?{flt}'):
            p = a.get('properties') or {}
            if str(p.get('principalId', '')).lower() != oid or not str(p.get('roleDefinitionId', '')).lower().endswith('/roledefinitions/' + CONTRIBUTOR):
                continue
            if str(p.get('scope', '')).lower() != self.oblast.lower() or not re.fullmatch(
                    re.escape(self.oblast.lower()) + r'/providers/microsoft\.authorization/roleassignments/' + GUID, str(a.get('id', '')).lower()):
                vne += 1
                continue
            st = self.az.zapis('DELETE', f"{a['id']}?api-version={API['authz']}")
            if st not in (200, 204, 404):
                raise Oshibka(f'снять роль: {st}')
            snyato += 1
        return snyato, vne

    def primenit(self, snimok_, novye, rol, now, gas, rol_sdelano):
        """Один проход действий → (строки журнала, gas, rol_sdelano). Повторы — по состоянию `gas` (ресурс → попытки), а не по новым срабатываниям."""
        stroki = []
        res = {r['id']: r for r in snimok_.get('resursy', []) if r['tip'] in VYCHISLITELNYE and self.svoj(r['id'])}
        rabotayut = {i for i, r in res.items() if r.get('rabotaet')}
        udalit_vse = bool(rol) and str(rol.get('prichina', '')).startswith('денежный предел')
        cel = {}
        for n in novye:
            if str(n['deistvie']).startswith(('освободить', 'остановить')):
                for i in (rabotayut if n['resurs'] == 'все вычислительные' else [n['resurs']] if n['resurs'] in rabotayut else []):
                    cel[i] = False
        if rol:
            cel.update({i: udalit_vse for i in rabotayut})
        for i, ud in cel.items():
            g = gas.setdefault(i, dict(popytok=0, ts=None, trevoga=False, udalit=False))
            g['udalit'] = g['udalit'] or ud
        for i in (list(gas) if snimok_.get('azure_ok') else []):   # чтение не удалось — ресурсов не знаем: очередь не трогаем, снимаем только роль
            g, r = gas[i], res.get(i)
            imya = i.rsplit('/', 1)[-1]
            if not r or not r.get('rabotaet'):
                if g['popytok']:
                    stroki.append(f'остановлено: {imya}')
                del gas[i]
            elif g['popytok'] >= self.MAKS_POPYTOK:
                if not g['trevoga'] and (now - datetime.fromisoformat(g['ts'])).total_seconds() >= self.PAUZA_S:
                    g['trevoga'] = True
                    stroki.append(f'❗ не гаснет после {g["popytok"]} попыток: {imya}')
            elif not g['ts'] or (now - datetime.fromisoformat(g['ts'])).total_seconds() >= self.PAUZA_S:
                g['popytok'] += 1
                g['ts'] = now.isoformat()
                try:
                    st = self._gasit(r, g['udalit'])
                    stroki.append(f"{'удаляю' if g['udalit'] else 'гашу'}: {imya} — принято {st}" if st in (200, 202, 204, 404) else f'❗ не удалось {imya}: код {st}')
                except Oshibka as e:
                    stroki.append(f'❗ не удалось {imya}: {e}')
        if rol and not rol_sdelano:
            try:
                if not self.oid:
                    raise Oshibka('нет id контроллера в kontroller.conf')
                snyato, vne = self.snyat_rol()
                rol_sdelano = True
                stroki.append(f'роль Contributor у remlab-controller снята ({snyato})' + (f'; ❗ ещё {vne} вне группы — снять не могу' if vne else ''))
            except Oshibka as e:
                stroki.append(f'❗ роль не снята: {e}')
        return stroki, gas, rol_sdelano
