"""azure_storozh — Azure-часть сторожа денег (Z113, k6; план `plan-storozh-boevoj.md`). Лежит РЯДОМ с remlab_guard.py (/opt/remlab-guard, root, 644).

Что делает:
  • читает Azure (ARM, Monitor, цены) ключом сторожа и собирает тот же `snimok`, что раньше читался из файла (`remlab_guard.tik`);
  • в боевом режиме исполняет решения лестницы: освободить VM, остановить job, удалить развёртывание OpenAI, снять Contributor у контроллера;
  • потолки сервисов плана (12 сервисов, директор 25.12, ❓57): расход месяца по Cost Management против `potolki[…]`; при превышении — Storage:
    закрыть публичный и ключевой доступ (данные целы, `PATCH`), PostgreSQL: остановить (Azure сам включает через 7 дней — сторож остановит снова),
    Key Vault: только ❗, Container Registry / Service Bus / Log Analytics / Functions / Document Intelligence: удалить. Данные и секреты
    сторож не стирает: права на удаление хранилища, сейфа и базы у его ключа нет вовсе (`PRAVA_DEJSTVIJ`).
Режимы (файл `/etc/remlab-guard.d/rezhim`, пишет только root): `proba` — сюда не заходим (сеть и ключ не нужны), `chitat` — только чтение:
`Azure.zapis` в нём отказывает, POST — токен и чтение расходов (`Azure.zapros_chtenie`, только Cost Management); `boevoj` — читает и действует.
Только стандартная библиотека, ни нейросетей, ни наших пакетов. Секрет ключа нигде не печатается и не попадает в ошибки: наружу идут
только числовой код ответа и `error.code` Azure (короткая латиница).
Всё, на что сторож действует, — внутри группы (`/subscriptions/<sub>/resourceGroups/<grupa>/providers/…`) и только из СВЕЖЕГО чтения.
"""
import contextlib
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

ARM = 'https://management.azure.com'
LOGIN = 'https://login.microsoftonline.com'
PRICES = 'https://prices.azure.com/api/retail/prices'
API = dict(res='2021-04-01', vm='2024-03-01', disk='2023-04-02', job='2024-03-01', oai='2023-05-01', metrics='2018-01-01', authz='2022-04-01',
           sa='2023-05-01', pg='2022-12-01', sb='2022-10-01-preview', acr='2023-07-01', law='2022-10-01', web='2022-09-01', cs='2024-10-01', cost='2023-03-01')
GUID = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
CONTRIBUTOR = 'b24988ac-6180-42a0-ab88-20f7382dd24c'
TIPY = {'microsoft.compute/virtualmachines': 'vm', 'microsoft.app/jobs': 'ca_job', 'microsoft.cognitiveservices/accounts': 'openai',
        'microsoft.compute/virtualmachinescalesets': 'vmss', 'microsoft.storage/storageaccounts': 'blob',
        'microsoft.containerregistry/registries': 'acr', 'microsoft.servicebus/namespaces': 'servicebus',
        'microsoft.keyvault/vaults': 'keyvault', 'microsoft.compute/disks': 'disk', 'microsoft.compute/sshpublickeys': 'sshkey',
        'microsoft.app/managedenvironments': 'ca_env', 'microsoft.network/publicipaddresses': 'publichnyj_ip',
        'microsoft.dbforpostgresql/flexibleservers': 'postgres', 'microsoft.web/sites': 'funkcii', 'microsoft.web/serverfarms': 'funkcii_plan',
        'microsoft.operationalinsights/workspaces': 'law'}
PREFIKSY_TIPOV = (('microsoft.insights/', 'monitor'), ('microsoft.operationalinsights/', 'monitor'), ('microsoft.network/', 'set'),
                  ('microsoft.compute/virtualmachines/', 'vm_dochernij'))   # расширения и runCommands самой VM (r4, 25.12: живой журнал сторожа считал их «неизвестным ресурсом» → тревога +1 в счётчик трёх)
VYCHISLITELNYE = ('vm', 'vmss', 'ca_job', 'openai')
# Сервисы плана (метка remlab-servis = «<номер>:<имя>», её ставит vklyuchenie-12.py): номер → какие типы ресурсов допустимы под этим номером.
# Тот же список — remlab_guard.SERVISY_STOROZHA (тест сверяет). Тип не сходится с номером — ничего не трогаем, только ❗.
TIPY_NOMERA = {4: {'docint'}, 5: {'blob'}, 6: {'blob'}, 7: {'acr'}, 8: {'servicebus'}, 9: {'law'}, 10: {'keyvault'}, 11: {'funkcii', 'funkcii_plan'}, 12: {'postgres'}}
TIPY_SERVISOV = {t_ for v in TIPY_NOMERA.values() for t_ in v}
# что делает сторож при потолке (по номеру): закрыть доступ, остановить; удалять не умеет ничего (владелец 26.12, TG 5924, 402); остальные — только ❗
DEJSTVIE_NOMERA = {4: 'не трогать, ❗', 5: 'закрыть доступ', 6: 'закрыть доступ', 7: 'не трогать, ❗', 8: 'не трогать, ❗', 9: 'не трогать, ❗', 10: 'не трогать, ❗', 11: 'остановить приложение', 12: 'выключить'}
ZAKRYT_DOSTUP = {'publicNetworkAccess': 'Disabled', 'allowBlobPublicAccess': False, 'allowSharedKeyAccess': False}


class Oshibka(Exception):
    """Сообщение — только безопасное: этап, числовой код, error.code. Ни тела ответа, ни ключа."""


class Oshibka429(Oshibka):
    """Azure ответил «слишком часто» (429). pauza_s — сколько он просит подождать (Retry-After и заголовки x-ms-ratelimit-…-retry-after), секунды, или None."""
    def __init__(self, soobshchenie, pauza_s=None):
        super().__init__(soobshchenie)
        self.pauza_s = pauza_s


def _pauza_iz_zagolovkov(zagolovki):
    """Наибольшая пауза в секундах из Retry-After и x-ms-ratelimit-…-retry-after (Cost Management отдаёт их отдельно по сущности/клиенту/арендатору); нет числа — None."""
    luchshaya = None
    for imya, znach in (zagolovki.items() if hasattr(zagolovki, 'items') else []):
        if str(imya).lower().endswith('retry-after'):
            try:
                n = int(float(str(znach).strip()))
            except ValueError:
                continue                                  # Retry-After может быть датой — её не разбираем, живём по своей лесенке пауз
            if 0 <= n <= 7 * 86400 and (luchshaya is None or n > luchshaya):
                luchshaya = n
    return luchshaya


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
        pauza = _pauza_iz_zagolovkov(e.headers) if st == 429 else None
    except (urllib.error.URLError, OSError, TimeoutError):
        raise Oshibka('сеть') from None
    else:
        pauza = None
    try:
        d = json.loads(b or b'{}')
    except ValueError:
        d = {}
    if pauza is not None:                                 # просьба подождать едет к вызывающему внутри ответа; тело Azure дальше не показывается
        d = dict(d if isinstance(d, dict) else {}, _retry_after=pauza)
    return st, d


# ── курс фунта (счёт Azure приходит в фунтах): ЕЦБ раз в сутки, запасное значение при сбое ──────────────────────────────────────────────
KURS_ECB_URL = 'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml'
KURS_ZAPAS = 1.34              # доллары за фунт, если ЕЦБ недоступен и своего курса нет (директор 25.12, ❓101)
KURS_KESH_S, KURS_STARYJ_S, KURS_POVTOR_S = 86400, 7 * 86400, 3600     # свежий кэш — сутки; при сбое годен 7 суток; повтор запроса при сбое — раз в час
KURS_MIN, KURS_MAX = 0.5, 3.0   # коридор, как у kurs_gbp в файле порогов
KURS_NADBAVKA = 1.05           # прошлый курс старше 7 суток берём с запасом +5 % и зовём «оценка»: лучше чуть переоценить расход, чем недооценить (владелец 26.12, TG 5924, п. 404)


def tekst_urllib(url, taimaut=10):
    """Текст страницы ЕЦБ (только этот адрес, до 200 КБ, без ключей); сбой — Oshibka."""
    if url != KURS_ECB_URL:
        raise Oshibka('адрес вне списка')
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'remlab-guard'}), timeout=taimaut) as o:
            if o.status != 200:
                raise Oshibka(f'ЕЦБ: HTTP {o.status}')
            return o.read(200_000).decode('utf-8', 'replace')
    except (urllib.error.URLError, OSError, TimeoutError):
        raise Oshibka('сеть') from None


def kurs_iz_ecb(tekst):
    """(доллары за фунт, дата ГГГГ-ММ-ДД) из eurofxref-daily.xml: USD за евро ÷ GBP за евро. Негодное — Oshibka."""
    def stavka(valyuta):
        m = re.search(r"currency=['\"]" + valyuta + r"['\"]\s+rate=['\"]([0-9.]+)['\"]", tekst)
        return float(m.group(1)) if m else None
    usd, gbp = stavka('USD'), stavka('GBP')
    d = re.search(r"time=['\"](\d{4}-\d{2}-\d{2})['\"]", tekst)
    if not usd or not gbp or not d or not KURS_MIN <= usd / gbp <= KURS_MAX:
        raise Oshibka('ЕЦБ: курс не разобран')
    return round(usd / gbp, 4), d.group(1)


def _kurs_kesh(fajl):
    """(годный кэш курса или None, время последней неудачной попытки или None)."""
    try:
        k = json.load(open(fajl, encoding='utf-8'))
    except (OSError, ValueError):
        return None, None
    if not isinstance(k, dict):
        return None, None
    pop = k.get('popytka') if isinstance(k.get('popytka'), str) else None
    try:
        datetime.fromisoformat(k['ts'])
        godnyj = isinstance(k.get('kurs'), (int, float)) and not isinstance(k.get('kurs'), bool) and KURS_MIN <= k['kurs'] <= KURS_MAX
    except (KeyError, ValueError, TypeError):
        godnyj = False
    return (k if godnyj else None), pop


def _kurs_zapisat(fajl, zapis):
    with contextlib.suppress(OSError):
        tmp = fajl + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write(json.dumps(zapis))
        os.replace(tmp, fajl)


def kurs_gbp_zhivoj(fajl, now, zapas=None, fetch=None):
    """Курс «доллары за фунт» → dict(kurs, istochnik, data): 'ecb' (свежий, не старше суток), 'kesh' (ЕЦБ не ответил, прошлый курс не старше 7 суток),
    'ocenka' (ЕЦБ молчит больше 7 суток: последний известный курс +5 %, всегда «оценка»), 'zapas' (курса не было вообще: свой курс из файла порогов — параметр zapas, иначе KURS_ZAPAS). Кэш — файл fajl рядом с базой сторожа (общий у сторожа и бота, одна учётка);
    после сбоя ЕЦБ не спрашиваем чаще раза в час. Ошибка записи кэша ничего не ломает. fajl=None — без сети, только запасное значение."""
    k, pop = _kurs_kesh(fajl) if fajl else (None, None)
    vozrast = (now - datetime.fromisoformat(k['ts'])).total_seconds() if k else None
    if k and 0 <= vozrast < KURS_KESH_S:
        return dict(kurs=k['kurs'], istochnik='ecb', data=k.get('data'))
    try:
        pora = not pop or (now - datetime.fromisoformat(pop)).total_seconds() >= KURS_POVTOR_S
    except ValueError:
        pora = True
    if fajl and pora:
        try:
            kurs, data = kurs_iz_ecb((fetch or tekst_urllib)(KURS_ECB_URL))
            _kurs_zapisat(fajl, dict(ts=now.isoformat(), kurs=kurs, data=data))
            return dict(kurs=kurs, istochnik='ecb', data=data)
        except Oshibka:
            _kurs_zapisat(fajl, dict(k or {}, ts=(k or {}).get('ts', now.isoformat()), popytka=now.isoformat()))
    if k and 0 <= vozrast < KURS_STARYJ_S:
        return dict(kurs=k['kurs'], istochnik='kesh', data=k.get('data'))
    if k:                                                                    # курс когда-то был, но старый: не 1,34 с потолка, а последний известный с запасом
        return dict(kurs=min(round(k['kurs'] * KURS_NADBAVKA, 4), KURS_MAX), istochnik='ocenka', data=k.get('data'))
    ok = isinstance(zapas, (int, float)) and not isinstance(zapas, bool) and KURS_MIN <= zapas <= KURS_MAX
    return dict(kurs=float(zapas) if ok else KURS_ZAPAS, istochnik='zapas', data=None)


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

    def zapros_chtenie(self, put, telo):
        """Чтение, которое Azure отдаёт только POST'ом: запрос расходов Cost Management ГРУППЫ. Работает в любом режиме (ничего не меняет); другого пути нет."""
        if not re.fullmatch(r'/subscriptions/[0-9a-f\-]{36}/resourceGroups/[A-Za-z0-9_.\-]{1,90}/providers/Microsoft\.CostManagement/query\?api-version=[0-9\-]{10}', str(put)) or not isinstance(telo, dict):
            raise Oshibka('метод')
        st, d = self.http('POST', self._url(put), dict(self._token(), **{'Content-Type': 'application/json'}), json.dumps(telo).encode())
        if st == 429:
            p = d.get('_retry_after') if isinstance(d, dict) else None
            raise Oshibka429(f'чтение {st} {_kod(d)}'.strip(), p if isinstance(p, int) and not isinstance(p, bool) else None)
        if st != 200 or not isinstance(d, dict):
            raise Oshibka(f'чтение {st} {_kod(d)}'.strip())
        return d

    def zapis(self, method, put, telo=None):
        """POST/DELETE ресурса группы; PATCH — только закрыть доступ хранилища. Только в боевом режиме (в `chitat` — отказ ДО сети). Возвращает числовой код."""
        if self.rezhim != 'boevoj':
            raise Oshibka('запись не в боевом режиме')
        if method not in ('POST', 'DELETE', 'PATCH'):
            raise Oshibka('метод')
        if method == 'PATCH' and not re.fullmatch(r'/subscriptions/[0-9a-f\-]{36}/resourceGroups/[A-Za-z0-9_.\-]{1,90}/providers/Microsoft\.Storage/storageAccounts/[a-z0-9]{3,24}\?api-version=[0-9\-]{10}',
                                                   str(put), re.I):
            raise Oshibka('метод')
        zag = self._token()
        if method == 'PATCH':
            zag = dict(zag, **{'Content-Type': 'application/json'})
        st, _ = self.http(method, self._url(put), zag, b'' if telo is None else telo)   # POST без тела Azure может отклонить (411): шлём пустое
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
        if tip == 'openai' and str(x.get('kind') or '').lower() in ('formrecognizer', 'documentintelligence'):
            tip = 'docint'                                   # Document Intelligence — не OpenAI: развёртываний нет, свой потолок
        r = dict(id=id_, tip=tip, nomer=nomer_metki((x.get('tags') or {}).get('remlab-servis')), teg_job=(x.get('tags') or {}).get('job'), teg_servis=(x.get('tags') or {}).get('remlab-servis'),
                 zashchita=any(str(k_).lower() == 'remlab-zashchita' for k_ in (x.get('tags') or {})),     # Z182-n3: метка «не гасить никогда» (прод-сайт и всё, что владелец защитил)
                 teg_do=(x.get('tags') or {}).get('remlab-do'),
                 rabotaet=False, loc=x.get('location'))
        if tip == 'vm':
            d = az.get(f"{id_}?api-version={API['vm']}&$expand=instanceView")
            p, st = d.get('properties', {}), [s for s in (d.get('properties', {}).get('instanceView', {}).get('statuses') or [])]
            r.update(sku=p.get('hardwareProfile', {}).get('vmSize'), spot=p.get('priority') == 'Spot')
            zap = [s for s in st if s.get('code') == 'PowerState/running']
            r['rabotaet'] = bool(zap)
            # «остановлена», но не освобождена (PowerState/stopped): вычислительные часы Azure продолжает брать как у работающей; платить перестаёт только освобождённая (deallocated) — круг 1 Astra, п. 5
            r['platit'] = bool(zap) or any(s.get('code') == 'PowerState/stopped' for s in st)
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
        if tip in TIPY_SERVISOV:                             # сервис плана: что вернуть и «ещё работает ли»; читаем только свои (с номером)
            r['info'] = dict(imya=str(x.get('name') or id_.rsplit('/', 1)[-1]), kind=x.get('kind'), sku=x.get('sku'), tegi=dict(x.get('tags') or {}))
            r['aktivno'] = True
            if tip == 'blob' and r['nomer'] in (5, 6):
                p = az.get(f"{id_}?api-version={API['sa']}").get('properties') or {}
                r['dostup'] = {k: p.get(k) for k in ZAKRYT_DOSTUP}
                r['aktivno'] = r['dostup'] != ZAKRYT_DOSTUP     # не задано = по умолчанию открыто
            elif tip == 'postgres' and r['nomer'] == 12:
                r['sostoyanie'] = str((az.get(f"{id_}?api-version={API['pg']}").get('properties') or {}).get('state') or '').lower()
                r['aktivno'] = r['sostoyanie'] not in ('stopped', 'disabled')    # состояния нет — считаем «работает»
            elif tip == 'funkcii' and r['nomer'] == 11:
                r['sostoyanie'] = str((az.get(f"{id_}?api-version={API['web']}").get('properties') or {}).get('state') or '').lower()
                r['aktivno'] = r['sostoyanie'] != 'stopped'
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


CENY_POVTOR_S = 600      # нет цены нового размера — повторный запрос не чаще раза в 10 минут (Retail Prices — публичный, без ключа)


def ceny_zhivye(http, snimok_, kesh, now):
    """Цены VM из публичных Retail Prices для размеров/регионов из снимка; кэш на сутки (kesh = {'ts','ceny','popytki','sboj'}). Нет цены — ключа нет.
    Нужный ВИД цены (spot для spot-машины, обычная для остальных), которого нет в свежем кэше, дочитывается сразу, а не через сутки: иначе сторож гасил бы свою же
    первую машину «нет цены» (живой журнал 25.12 03:09 и 03:51: D8as_v5 → 3 срабатывания → «снять роль контроллера»). Нет цены — повтор раз в 10 минут.
    sboj — когда запрос цен ПРОВАЛИЛСЯ (сеть, не 200): первое время провала по ключу «размер|вид»; сторож не считает такую машину «без цены» в течение льготы
    (Astra, круг 1: временный сбой сайта цен не должен сразу гасить машину). Пустой ответ без сбоя (размера в прайсе нет) — не сбой, льготы нет."""
    svezhij = bool(kesh and kesh.get('ts') and kesh.get('ceny') is not None and (now - datetime.fromisoformat(kesh['ts'])).total_seconds() < 86400)
    ceny = {k: v for k, v in ((kesh or {}).get('ceny') or {}).items() if k.count('|') == 2}      # ключ «размер|регион|вид»; старые «размер|вид» (без региона, цена могла быть чужой) отбрасываем
    popytki = dict((kesh or {}).get('popytki') or {})
    sboj = dict((kesh or {}).get('sboj') or {})
    nuzhno = sorted({(r['sku'], r['loc'], 'spot' if r.get('spot') else 'obych') for r in snimok_.get('resursy', [])
                     if r['tip'] == 'vm' and r.get('sku') and r.get('loc')})
    if svezhij:
        def net_tseny(sku, loc, vid):
            if f'{sku}|{loc}|{vid}' in ceny:
                return False
            t = popytki.get(f'{sku}|{loc}')
            return not t or (now - datetime.fromisoformat(t)).total_seconds() >= CENY_POVTOR_S
        nuzhno = [x for x in nuzhno if net_tseny(*x)]
        if not nuzhno:
            return kesh
    for sku, loc in sorted({(x[0], x[1]) for x in nuzhno}):
        popytki[f'{sku}|{loc}'] = now.isoformat()
        vidy = sorted({x[2] for x in nuzhno if x[:2] == (sku, loc)})
        flt = f"serviceName eq 'Virtual Machines' and armRegionName eq '{loc}' and armSkuName eq '{sku}' and priceType eq 'Consumption'"
        try:
            st, d = http('GET', PRICES + '?' + urllib.parse.urlencode({'$filter': flt}), {}, None)
        except Oshibka:
            st, d = 0, None
        if st != 200 or not isinstance(d, dict):
            for v in vidy:
                sboj.setdefault(f'{sku}|{loc}|{v}', now.isoformat())
            continue
        for it in d.get('Items') or []:
            nm, pr = str(it.get('skuName', '')), str(it.get('productName', ''))
            if it.get('currencyCode') != 'USD' or 'Windows' in pr or 'Low Priority' in nm or not isinstance(it.get('retailPrice'), (int, float)):
                continue
            ceny[f"{sku}|{loc}|{'spot' if 'Spot' in nm else 'obych'}"] = it['retailPrice']
        for v in vidy:
            sboj.pop(f'{sku}|{loc}|{v}', None)
    return dict(ts=kesh['ts'] if svezhij else now.isoformat(), ceny=ceny, popytki=popytki, sboj=sboj)


SCHET_KESH_S, SCHET_POVTOR_S = 120, 60     # метрики Azure Monitor запаздывают на минуту: читаем не чаще раза в 2 минуты; сбой — повтор через минуту
# Цены GPT Global Standard, долл. за 1 млн токенов, КОРОТКИЙ контекст: (вход, чтение из кэша, запись в кэш, выход).
# Откуда: вход и выход — публичный прайс Azure (r4, 24.12); кэш — по счёту Azure за 24.12, где три счётчика: ввод, запись в кэш, чтение из кэша
# (чтение = 0,05 × вход, запись = 1,25 × вход). Проверка на сутках 24.12: токены Azure Monitor × эти цены = 2,75 долл., счёт Azure = 2,68 долл.
# Старая формула считала весь вход (в том числе кэш) по цене длинного контекста 16 долл. — 13,21 долл. за те же сутки (❓128, слово владельца 25.12 TG 5660).
# НЕ УЧТЕНО: цена длинного контекста (запрос с входом > 200 тыс. токенов). В счёте за 24.12 счётчиков длинного контекста нет, хотя запросы по 280–335 тыс.
# были; метрики дают сумму за интервал, размера запроса не видно. Если длинная цена всё же берётся, наш расчёт окажется ниже счёта — это поймает суточная
# сверка со счётом Azure (решение директора 25.12, ❓134), а не эта формула. Цены кэша luna — по тем же долям, что у astra (в счёте их ещё не было).
# Свои цены — файл цен сторожа: {"gpt_1m": {"модель": [вход, выход]}} (кэш — по долям 0,05 и 1,25) или [вход, чтение, запись, выход] (чтение ≤ вход ≤ запись).
# Метрики Azure Monitor дают суммы по развёртыванию: вход (всего), из него чтение кэша и запись в кэш, выход; новый вход = вход − чтение − запись.
# Модель не из таблицы — самая дорогая цена класса по каждому столбцу (запас, не «нет цены → не считать»).
KESH_CHTENIE_DOLYA, KESH_ZAPIS_DOLYA = 0.05, 1.25
CENY_GPT_1M = {'gpt-6.3-astra': (8.0, 0.4, 10.0, 40.0), 'gpt-6-luna': (0.1, 0.005, 0.125, 0.5)}
METRIKI_GPT = {'processedprompttokens': 0, 'generatedtokens': 1, 'azureopenaicontexttokenscached': 2, 'azureopenaicontexttokenscachedwrite': 3}


def _ceny_gpt(ceny_gpt):
    tab = dict(CENY_GPT_1M)
    for k, v in (ceny_gpt or {}).items():
        if not (isinstance(v, (list, tuple)) and len(v) in (2, 4) and all(isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 for x in v)):
            continue
        v = [float(x) for x in v]
        c = (v[0], v[0] * KESH_CHTENIE_DOLYA, v[0] * KESH_ZAPIS_DOLYA, v[1]) if len(v) == 2 else tuple(v)
        if c[1] <= c[0] <= c[2]:                          # чтение ≤ вход ≤ запись; старый формат «вход, выход, вход_длинный, выход_длинный» сюда не проходит — берём таблицу по умолчанию
            tab[str(k)] = c
    return tab


def dollary_tokenov(c, vhod_vsego, vyhod, kesh_chtenie=0, kesh_zapis=0):
    """Доллары за токены по четырём ценам Azure c = (вход, чтение кэша, запись в кэш, выход) за 1 млн: новый вход = весь вход − чтение − запись (не меньше 0).
    Единственное место формулы: сторож (метрики Azure Monitor) и учёт запросов советника (astra_rashod.py) считают одним кодом."""
    novyj = max(0.0, vhod_vsego - kesh_chtenie - kesh_zapis)
    return (novyj * c[0] + kesh_chtenie * c[1] + kesh_zapis * c[2] + vyhod * c[3]) / 1e6


def cena_zaprosa(model, vhod_vsego, kesh_chtenie, vyhod, kesh_zapis=None, ceny_gpt=None):
    """Доллары за один запрос по счёту Azure (учёт советника и скриптов: Codex CLI даёт только вход всего / из кэша / выход, а записи кэша не видно).
    kesh_zapis не дан — всё, что не прочитано из кэша, считаем записью в кэш (по счёту 24.12 так и вышло: 226 тыс. записи, нового ввода 0): верхняя оценка, не нижняя.
    Длинный контекст не учитывается (❓134, ❓44). Модель не из таблицы — самая дорогая цена по столбцам."""
    tab = _ceny_gpt(ceny_gpt)
    c = tab.get(model) or next((v for k, v in tab.items() if k.split('-')[-1].lower() in str(model).lower()), None) or tuple(max(v[i] for v in tab.values()) for i in range(4))
    if kesh_zapis is None:
        kesh_zapis = max(0, vhod_vsego - kesh_chtenie)
    return dollary_tokenov(c, vhod_vsego, vyhod, kesh_chtenie, kesh_zapis)


def _tokeny_po_razv(az, uchetka_id, ot, do, shag):
    """Метрики токенов учётки по развёртываниям за [ot, do): {имя развёртывания: [вход всего, выход, чтение кэша, запись в кэш]}. Только чтение (Azure Monitor)."""
    t = lambda d: d.strftime('%Y-%m-%dT%H:%M:%SZ')  # noqa: E731
    q = urllib.parse.urlencode({'api-version': API['metrics'], 'metricnames': 'ProcessedPromptTokens,GeneratedTokens,AzureOpenAIContextTokensCached,AzureOpenAIContextTokensCachedWrite', 'aggregation': 'Total',
                                'timespan': f'{t(ot)}/{t(do)}', 'interval': shag, '$filter': "ModelDeploymentName eq '*'"}, quote_via=urllib.parse.quote)
    out = {}
    for m in az.get(f'{uchetka_id}/providers/microsoft.insights/metrics?{q}').get('value') or []:
        k = METRIKI_GPT.get(str((m.get('name') or {}).get('value', '')).lower())
        if k is None:
            continue
        for ts in m.get('timeseries') or []:
            imya = next((str(v.get('value')) for v in ts.get('metadatavalues') or [] if str((v.get('name') or {}).get('value', '')).lower() == 'modeldeploymentname'), None)
            if imya is None:
                raise Oshibka('метрики без имени развёртывания')
            out.setdefault(imya, [0.0, 0.0, 0.0, 0.0])[k] += sum(float(p.get('total') or 0) for p in ts.get('data') or [])
    return out


def schet_gpt(az, uchetki, now, ceny_gpt=None):
    """Расход GPT по токенам из метрик Azure Monitor × цена модели, долл. (Cost Management опаздывает на часы и отвечает в фунтах — не годится как быстрый предел).
    uchetki — ресурсы-учётки снимка (id, razv_info: имя развёртывания → модель). Возвращает {'ok','oshibka','sutki','mesyac','valyuta','po_razv','bez_ceny','na'}.
    «Сутки» — скользящие 24 часа; «месяц» — с 1-го числа 00:00 UTC. Цена короткого контекста (длинный не учтён, см. CENY_GPT_1M). Развёртывание, которого нет в снимке (удалено недавно), — по имени, иначе по самой дорогой цене."""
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
    """Расход GPT в долларах за окно [ot, do) по токенам Azure Monitor × цена модели, как у счёта Azure: новый вход, чтение кэша, запись в кэш, выход (короткий контекст;
    длинный не учтён — см. комментарий у CENY_GPT_1M): (итого, {развёртывание: долл.}, [без цены]). Один источник цен для потолка сторожа и для экрана «Сервисы» бота. Только чтение."""
    ceny = _ceny_gpt(ceny_gpt)
    dorogo = tuple(max(v[j] for v in ceny.values()) for j in range(4))
    itogo, po_razv, bez_ceny = 0.0, {}, []
    for u in uchetki:
        model = {str(z.get('imya')): z.get('model') for z in u.get('razv_info') or []}
        for imya, (vh, vy, kch, kz) in _tokeny_po_razv(az, u['id'], ot, do, shag).items():
            c = (ceny.get(model.get(imya) or '') or ceny.get(imya)
                 or next((v for k, v in ceny.items() if k.split('-')[-1].lower() in imya.lower()), None))      # «test-…-luna» → цена luna
            if c is None:
                c = dorogo
                if imya not in bez_ceny:
                    bez_ceny.append(imya)
            s = dollary_tokenov(c, vh, vy, kch, kz)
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


def nomer_metki(teg):
    """Номер сервиса из метки remlab-servis «<номер>:<имя>» (vklyuchenie-12.py); не такая метка (в т. ч. «gpt») — None."""
    m = re.fullmatch(r'(\d{1,2}):[A-Za-z0-9._\-]{1,64}', str(teg or ''))
    return int(m.group(1)) if m else None


def nomer_servisa(sluzhba, schetchik):
    """Какому сервису плана принадлежит строка Cost Management (ServiceName + Meter); не узнали — 0. Копия `chto_zapushcheno.nomer_servisa` бота (тест сверяет)."""
    s, m = (sluzhba or '').strip().lower(), (schetchik or '').strip().lower()
    if s == 'virtual machines':
        return 1 if re.match(r'n[cdv][0-9]', m) else 2 if re.match(r'd[0-9]', m) else 0
    if 'openai' in s or 'foundry' in s or (s == 'cognitive services' and 'openai' in m):
        return 3
    if 'document intelligence' in s or 'form recognizer' in s or (s == 'cognitive services' and ('document' in m or 'form' in m)):
        return 4
    if s == 'storage':
        if 'disk' in m or 'snapshot' in m or re.match(r'[pes][0-9]+\b', m):
            return 0
        return 6 if re.search(r'cool|cold|archive', m) else 5
    for nomer, chast in ((7, 'container registry'), (8, 'service bus'), (10, 'key vault'), (12, 'postgresql'), (13, 'container apps')):
        if chast in s:
            return nomer
    if 'monitor' in s or 'log analytics' in s or 'insight' in s:
        return 9
    if 'functions' in s:
        return 11
    return 0


SERVISY_KESH_S, SERVISY_POVTOR_S = 1800, 120     # расход по счёту опаздывает на часы: читаем не чаще раза в 30 минут; после сбоя первая пауза 2 минуты, дальше вдвое дольше (см. schet_servisov_zhivoj)
SERVISY_POVTOR_429_S = 300                        # «слишком часто» (429): первая пауза 5 минут, дальше вдвое дольше — или сколько просит Azure (Retry-After), если дольше
SERVISY_PAUZA_MAX_S = 3600                        # лесенка пауз не длиннее часа; просьба Azure подождать дольше — по ней, но не больше SERVISY_STARYJ_S
SERVISY_STARYJ_S = 6 * 3600                       # последнее удачное чтение моложе 6 часов — потолки считаются по нему и «не работают» никому не говорим; старше — тогда уже скажем


def _kurs_scheta(valyuty, kurs_gbp):
    """Во сколько умножить сумму счёта, чтобы получить доллары: доллары — 1, фунты — курс, другая валюта, несколько валют или нет курса — Oshibka."""
    if len(valyuty) > 1:
        raise Oshibka('в счёте несколько валют')
    v = next(iter(valyuty), 'USD')
    k = 1.0 if v == 'USD' else kurs_gbp if v == 'GBP' and isinstance(kurs_gbp, (int, float)) and not isinstance(kurs_gbp, bool) and kurs_gbp > 0 else None
    if k is None:
        raise Oshibka(f'счёт Azure в валюте {v[:3]}, а курса для неё нет (kurs_gbp в файле порогов)')
    return k


def _chislo(x):
    """Число из ответа Azure или None (нет колонки, пусто, не число)."""
    try:
        return None if x is None or isinstance(x, bool) else float(x)
    except (TypeError, ValueError):
        return None


def _zapros_stoimosti(az, put, telo):
    """Запрос Cost Management с колонкой CostUSD (доллары по курсу дня самого Azure; на нашей подписке 24.12 — 1,311 против 1,2775 у ЕЦБ). Azure отказал (кроме «слишком часто», 429) —
    тот же запрос без неё: тогда доллары считаются по курсу из файла порогов, как раньше."""
    telo_usd = json.loads(json.dumps(telo))
    telo_usd['dataset']['aggregation']['totalCostUSD'] = {'name': 'CostUSD', 'function': 'Sum'}
    try:
        return az.zapros_chtenie(put, telo_usd)
    except Oshibka as e:
        if ' 429' in f' {e}':
            raise
        return az.zapros_chtenie(put, telo)


def _dollary_ryadov(ryady, valyuty, kurs_gbp):
    """[(ключ, сумма в валюте счёта, доллары от Azure или None)] → [(ключ, доллары)]. Доллары от Azure (CostUSD) берём как есть; нет их — по курсу из файла порогов (`_kurs_scheta`)."""
    k = None
    out = []
    for kl, cena, usd in ryady:
        if usd is None:
            if k is None:
                k = _kurs_scheta(valyuty, kurs_gbp)
            usd = cena * k
        out.append((kl, usd))
    return out


def schet_servisov(az, oblast, now, kurs_gbp=None):
    """Расход группы с 1-го числа месяца по сервисам плана, долл. (Cost Management, только чтение; один запрос). Возвращает
    {'ok','oshibka','mesyac': {№: долл.},'valyuta','na'}. Валюта — из ответа: доллары как есть, фунты × курс из файла порогов, иначе ошибка (суммы с потолком не сравниваем)."""
    now = now.astimezone(timezone.utc)
    mes_s = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    d = _zapros_stoimosti(az, f"{oblast}/providers/Microsoft.CostManagement/query?api-version={API['cost']}",
                          {'type': 'ActualCost', 'timeframe': 'Custom',
                           'timePeriod': {'from': mes_s.strftime('%Y-%m-%dT00:00:00Z'), 'to': now.strftime('%Y-%m-%dT23:59:59Z')},
                           'dataset': {'granularity': 'Daily', 'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}},
                                       'grouping': [{'type': 'Dimension', 'name': 'ServiceName'}, {'type': 'Dimension', 'name': 'Meter'}]}})
    sv = d.get('properties') or {}
    if sv.get('nextLink'):
        raise Oshibka('расход не помещается в один ответ')     # неполная сумма недосчитала бы потолок — лучше сказать, что не читается
    cols = [str(c.get('name')) for c in sv.get('columns') or []]
    stroki, dni, valyuty = [], [], set()
    for row in sv.get('rows') or []:
        z = dict(zip(cols, row))
        try:
            cena = float(z.get('Cost') if z.get('Cost') is not None else z.get('PreTaxCost') or 0)
            den = datetime.strptime(str(int(z.get('UsageDate') or 0)), '%Y%m%d').replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        if den >= mes_s:
            valyuty.add(str(z.get('Currency') or 'USD').strip().upper())
            stroki.append((nomer_servisa(z.get('ServiceName'), z.get('Meter')), cena, _chislo(z.get('CostUSD'))))
            dni.append(den.date())
    mesyac, sutki = {}, {}
    for (n, usd), den in zip(_dollary_ryadov(stroki, valyuty, kurs_gbp), dni):
        mesyac[n] = mesyac.get(n, 0.0) + usd
        if den == now.date():                                  # «сутки» — сегодняшняя дата UTC; счёт опаздывает на часы, поэтому число занижено, а не завышено (Z154)
            sutki[n] = sutki.get(n, 0.0) + usd
    return dict(ok=True, oshibka='', mesyac=mesyac, sutki=sutki, valyuta='USD', na=now.isoformat())


def _servisy_dannye(kesh, now):
    """Что отдать сторожу из кэша прямо сейчас: последнее удачное чтение, пока оно моложе SERVISY_STARYJ_S (ok=True, vozrast_s — сколько ему), иначе ok=False с последней причиной."""
    ok_data, ok_ts = kesh.get('ok_data'), kesh.get('ok_ts')
    try:
        vozrast = (now - datetime.fromisoformat(ok_ts)).total_seconds() if ok_ts else None
    except ValueError:
        vozrast = None
    if ok_data and vozrast is not None and 0 <= vozrast < SERVISY_STARYJ_S:
        return dict(ok_data, vozrast_s=int(vozrast))
    return dict(ok=False, oshibka=kesh.get('oshibka') or 'расход по сервисам не читается', mesyac={}, valyuta='USD', na=now.isoformat())


SERVISY_SHUM = 0.2                               # разброс пауз после сбоя: до +20 % сверху, чтобы несколько сторожей/ботов не ломились в Azure в одну секунду (Z113 2.3); вниз не уменьшаем — «Retry-After» соблюдён


def schet_servisov_zhivoj(az, oblast, kesh, now, kurs_gbp=None, shum=None):
    """Кэш чтения расхода по сервисам (Cost Management ограничивает частоту — «слишком часто» 429). Читаем не чаще раза в SERVISY_KESH_S; до срока `sled` в Azure не ходим вовсе.
    Сбой: пауза до следующей попытки растёт вдвое (429 — от 5 минут, прочее — от 2; не дольше часа; 429 с Retry-After — не раньше, чем просит Azure); между попытками отдаём последнее
    удачное чтение, пока оно моложе 6 часов (ok=True, vozrast_s) — «потолки не работают» тогда не бывает; старше — ok=False с причиной. Возвращает {'ts','sled','data', …}; хранится целиком."""
    kesh = kesh if isinstance(kesh, dict) else {}
    if kesh.get('ts') and kesh.get('data') is not None and 'ok_data' not in kesh and (kesh['data'] or {}).get('ok'):    # кэш прежнего вида: удачное чтение лежало в data
        kesh = dict(kesh, ok_data=kesh['data'], ok_ts=kesh['ts'], sled=(datetime.fromisoformat(kesh['ts']) + timedelta(seconds=SERVISY_KESH_S)).isoformat())
    try:
        pora = not kesh.get('sled') or now >= datetime.fromisoformat(kesh['sled'])
    except ValueError:
        pora = True
    if not pora and kesh.get('data') is not None:
        return dict(kesh, data=_servisy_dannye(kesh, now))
    try:
        d = schet_servisov(az, oblast, now, kurs_gbp)
        return dict(ts=now.isoformat(), sled=(now + timedelta(seconds=SERVISY_KESH_S)).isoformat(), podryad=0, oshibka='', ok_data=d, ok_ts=now.isoformat(), data=d)
    except Oshibka as e:
        podryad = int(kesh.get('podryad') or 0) + 1
        osnova = SERVISY_POVTOR_429_S if isinstance(e, Oshibka429) else SERVISY_POVTOR_S
        pauza = min(osnova * 2 ** (podryad - 1), SERVISY_PAUZA_MAX_S)
        if isinstance(e, Oshibka429) and e.pauza_s:
            pauza = max(pauza, min(e.pauza_s, SERVISY_STARYJ_S))
        if shum is not None:                                                 # shum(now, podryad) — число 0…1; без него (тесты, ручной запуск) пауза точная
            pauza = pauza * (1 + SERVISY_SHUM * min(max(float(shum(now, podryad)), 0.0), 1.0))
        novyj = dict(ts=now.isoformat(), sled=(now + timedelta(seconds=pauza)).isoformat(), podryad=podryad,
                     oshibka=f'расход по сервисам не читается: {e}', ok_data=kesh.get('ok_data'), ok_ts=kesh.get('ok_ts'))
        novyj['data'] = _servisy_dannye(novyj, now)
        return novyj


def schet_gpt_za_den(az, oblast, den, kurs_gbp=None):
    """Расход GPT за один день (UTC, дата `den`) по счёту Azure, долл.: строки сервиса 3 (Azure OpenAI / Foundry Models). Cost Management, только чтение, один запрос.
    Валюта — как у `schet_servisov`. Счёт опаздывает: брать закрытый день, не вчерашний (см. SVERKA_DNEJ_NAZAD в remlab_guard)."""
    s, e = den.strftime('%Y-%m-%dT00:00:00Z'), den.strftime('%Y-%m-%dT23:59:59Z')
    d = _zapros_stoimosti(az, f"{oblast}/providers/Microsoft.CostManagement/query?api-version={API['cost']}",
                          {'type': 'ActualCost', 'timeframe': 'Custom', 'timePeriod': {'from': s, 'to': e},
                           'dataset': {'granularity': 'Daily', 'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}},
                                       'grouping': [{'type': 'Dimension', 'name': 'ServiceName'}, {'type': 'Dimension', 'name': 'Meter'}]}})
    sv = d.get('properties') or {}
    if sv.get('nextLink'):
        raise Oshibka('расход не помещается в один ответ')
    cols = [str(c.get('name')) for c in sv.get('columns') or []]
    ryady, valyuty = [], set()
    for row in sv.get('rows') or []:
        z = dict(zip(cols, row))
        try:
            cena = float(z.get('Cost') if z.get('Cost') is not None else z.get('PreTaxCost') or 0)
            dd = datetime.strptime(str(int(z.get('UsageDate') or 0)), '%Y%m%d').date()
        except (TypeError, ValueError):
            continue
        if dd == den:
            valyuty.add(str(z.get('Currency') or 'USD').strip().upper())
            if nomer_servisa(z.get('ServiceName'), z.get('Meter')) == 3:
                ryady.append((3, cena, _chislo(z.get('CostUSD'))))
    if len(valyuty) > 1 and any(u is None for _, _, u in ryady):
        raise Oshibka('в счёте несколько валют')
    return sum(usd for _, usd in _dollary_ryadov(ryady, valyuty, kurs_gbp)) if ryady else _kurs_scheta(valyuty, kurs_gbp) * 0.0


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

    def _gasit(self, r, udalit=False):
        """Остановить вычислительный ресурс. Машины и наборы машин — только `deallocate`, НИКОГДА не удаление (владелец 26.12, TG 5924, 402):
        диск и сама машина остаются. Параметр `udalit` оставлен ради состояния `gas` в БД сторожа и на машины не действует."""
        i, tip = r['id'], r['tip']
        if tip in ('vm', 'vmss'):
            return self.az.zapis('POST', f"{i}/deallocate?api-version={API['vm']}")
        if tip == 'ca_job':
            return self.az.zapis('POST', f"{i}/stop?api-version={API['job']}")
        sts = [self.az.zapis('DELETE', f"{d}?api-version={API['oai']}") for d in r.get('razv', []) if d.lower().startswith(i.lower() + '/deployments/') and self.svoj(d)]
        return next((s for s in sts if s not in (200, 202, 204, 404)), sts[0] if sts else 204)

    def ostanovit_cpu(self, r):
        """Z182-n3: освободить CPU-машину (deallocate, не удаление; диск остаётся). Только свою машину группы; код ответа Azure или Oshibka."""
        if r.get('tip') != 'vm' or not self.svoj(r['id']):
            raise Oshibka('не своя машина')
        return self.az.zapis('POST', f"{r['id']}/deallocate?api-version={API['vm']}")

    def dejstvie_servisa(self, r):
        """Что сделать с ресурсом сервиса: (слово, метод, адрес, тело) или None. Решает номер метки И тип ресурса; не сошлись — None (ничего не делаем)."""
        nm, i = r.get('nomer'), r['id']
        if nm not in TIPY_NOMERA or r['tip'] not in TIPY_NOMERA[nm] or not self.svoj(i):
            return None
        de = DEJSTVIE_NOMERA[nm]
        if de == 'закрыть доступ':
            return ('закрываю доступ', 'PATCH', f"{i}?api-version={API['sa']}", json.dumps({'properties': ZAKRYT_DOSTUP}).encode())
        if de == 'выключить':
            return ('выключаю', 'POST', f"{i}/stop?api-version={API['pg']}", None)
        if de == 'остановить приложение':
            if r['tip'] != 'funkcii':
                return None                                  # план приложений остановить нельзя: останавливаем приложения
            return ('выключаю', 'POST', f"{i}/stop?api-version={API['web']}", None)
        return None                                          # Key Vault, реестр образов, очередь, Document Intelligence, Log Analytics: только ❗ (его пишет лестница)

    def primenit_servisy(self, snimok_, celi, now, gas):
        """Потолки сервисов: celi — [{id, nomer}] ресурсов, чей сервис превысил месячный потолок (из СВЕЖЕГО чтения). Возвращает (строки журнала, gas, снятое для возврата).
        Повторы по состоянию `gas`: ресурс ещё активен (хранилище открыто, база работает, ресурс есть) — снова, до MAKS_POPYTOK с паузой; сменился месяц/потолок
        поднят — запись снимается. PostgreSQL, который Azure сам включил через 7 дней, остановится заново (цель по-прежнему в celi)."""
        stroki, snyato = [], []
        res = {r['id']: r for r in snimok_.get('resursy', []) if r['tip'] in TIPY_SERVISOV and self.svoj(r['id'])}
        ids = {c['id'] for c in celi}
        for i in ids:
            gas.setdefault(i, dict(popytok=0, ts=None, trevoga=False))
        for i in (list(gas) if snimok_.get('azure_ok') else []):     # чтение не удалось — ресурсов не знаем: ничего не делаем
            g, r = gas[i], res.get(i)
            imya = i.rsplit('/', 1)[-1]
            if i not in ids or not r or not r.get('aktivno'):
                if g['popytok'] and (not r or not r.get('aktivno')):
                    stroki.append(f'остановлено: {imya}')
                del gas[i]
                continue
            plan = r['tip'] == 'funkcii_plan' and any(x['tip'] == 'funkcii' and x.get('nomer') == 11 for x in res.values())
            if plan:
                continue                                              # план приложений удаляется после самих приложений
            if g['popytok'] >= self.MAKS_POPYTOK:
                if not g['trevoga'] and (now - datetime.fromisoformat(g['ts'])).total_seconds() >= self.PAUZA_S:
                    g['trevoga'] = True
                    stroki.append(f'❗ не гаснет после {g["popytok"]} попыток: {imya}')
            elif not g['ts'] or (now - datetime.fromisoformat(g['ts'])).total_seconds() >= self.PAUZA_S:
                d = self.dejstvie_servisa(r)
                if d is None:
                    continue
                g['popytok'] += 1
                g['ts'] = now.isoformat()
                try:
                    st = self.az.zapis(d[1], d[2], d[3])
                except Oshibka as e:
                    stroki.append(f'❗ не удалось {imya}: {e}')
                    continue
                if st in (200, 201, 202, 204, 404):
                    stroki.append(f'{d[0]}: {imya} — принято {st}')
                    snyato.append(dict(ts=now.isoformat(), resurs=i, tip=r['tip'], nomer=r['nomer'], chto=d[0], info=r.get('info'), bylo=r.get('dostup')))
                else:
                    stroki.append(f'❗ не удалось {imya}: код {st}')
        return stroki, gas, snyato

    def snyat_rol(self):
        """Удалить назначение Contributor контроллера НА ГРУППЕ. Возвращает (снято, вне_группы). Чужие роли и назначения выше группы не трогает."""
        oid = self.oid
        flt = urllib.parse.urlencode({'$filter': f"principalId eq '{oid}'", 'api-version': API['authz']})
        snyato = vne = 0

        def nazn():                                          # (назначение, на нашей группе) — только Contributor этого контроллера
            for a in self.az.get_vse(f'{self.oblast}/providers/Microsoft.Authorization/roleAssignments?{flt}'):
                p = a.get('properties') or {}
                if str(p.get('principalId', '')).lower() != oid or not str(p.get('roleDefinitionId', '')).lower().endswith('/roledefinitions/' + CONTRIBUTOR):
                    continue
                yield a, not (str(p.get('scope', '')).lower() != self.oblast.lower() or not re.fullmatch(
                    re.escape(self.oblast.lower()) + r'/providers/microsoft\.authorization/roleassignments/' + GUID, str(a.get('id', '')).lower()))
        for a, na_gruppe in nazn():
            if not na_gruppe:
                vne += 1
                continue
            st = self.az.zapis('DELETE', f"{a['id']}?api-version={API['authz']}")
            if st not in (200, 204, 404):
                raise Oshibka(f'снять роль: {st}')
            snyato += 1
        ostalos = sum(1 for _, na_gruppe in nazn() if na_gruppe)      # К2 — только по подтверждённому: перечитать, что назначений на группе не осталось
        if ostalos:
            raise Oshibka(f'Azure всё ещё показывает {ostalos} назначений Contributor у контроллера на группе; проверю на следующем проходе')
        return snyato, vne

    def primenit(self, snimok_, novye, rol, now, gas, rol_sdelano):
        """Один проход действий → (строки журнала, gas, rol_sdelano). Повторы — по состоянию `gas` (ресурс → попытки), а не по новым срабатываниям."""
        stroki = []
        res = {r['id']: r for r in snimok_.get('resursy', []) if r['tip'] in VYCHISLITELNYE and self.svoj(r['id'])}
        rabotayut = {i for i, r in res.items() if r.get('rabotaet')}
        udalit_vse = False                                   # машины не удаляем даже при денежном пределе (владелец 26.12, TG 5924, 402): только deallocate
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
                    st = self._gasit(r)
                    stroki.append(f"гашу: {imya} — принято {st}" if st in (200, 202, 204, 404) else f'❗ не удалось {imya}: код {st}')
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
