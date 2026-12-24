"""«Что запущено» — кнопка бота @RemLab_Azure_bot (владелец TG 4643, 4646–4648): всё, что в подписке стоит денег, одним взглядом.

Только чтение, узкий ключ сторожа: один запрос Resource Graph по ВСЕЙ подписке и всем регионам (+ дочитка того, чего в Resource Graph
нет: запуски Container Apps Jobs, пулы Batch, развёртывания OpenAI, время старта VM из Activity Log) и два запроса Cost Management
(расход сегодня по сервисам и с начала месяца по ресурсам). Каждый тип ресурса — в один из разрядов:
  rabotaet  — считает деньги по часам, пока работает (VM, GPU, AKS, ACI, Batch, ML, базы, App Service…);
  lezhit    — лежит и стоит за месяц, пока существует (хранилища, диски, снимки, публичные IP, реестры…);
  spit      — существует, но сейчас не считает (освобождённая VM, Container App на нуле, Job без запуска, остановленная база);
  besplatno — сеть, удостоверения, правила — денег не стоит;
  neznakom  — тип, которого нет в списках: показываем отдельно и НЕ называем «всё остановлено» без оговорки.
«Всё остановлено ✅» — только когда нет ни одного `rabotaet` (и нет незнакомых, иначе «вычисления остановлены, незнакомых N»).
Неизвестное состояние вычислительного ресурса считается «работает» — ошибка в сторону тревоги, не в сторону тишины.
"""
from __future__ import annotations

import re
import urllib.parse
from datetime import datetime, timedelta, timezone

ARM = 'https://management.azure.com'
ARG_PUT = '/providers/Microsoft.ResourceGraph/resources?api-version=2022-10-01'
ZAPROS = """resources
| extend razmer = tostring(coalesce(properties.hardwareProfile.vmSize, sku.name)),
         tir = tostring(sku.tier),
         sost = tolower(tostring(coalesce(properties.extended.instanceView.powerState.code, properties.powerState.code,
                properties.instanceView.state, properties.runningStatus, properties.state, properties.status,
                properties.properties.state, properties.diskState))),
         kolvo = toint(coalesce(sku.capacity, properties.agentPoolProfiles[0]['count'])),
         min_repl = toint(properties.template.scale.minReplicas),
         gb = toint(properties.diskSizeGB),
         sozdan = tostring(coalesce(properties.timeCreated, properties.creationTime)),
         start = tostring(tags['remlab-start']),
         vid = tolower(tostring(kind)),
         dostup = tolower(tostring(properties.accessTier)),
         zadanie = tostring(tags['job'])
| project id, name, type = tolower(type), resourceGroup, location, razmer, tir, sost, kolvo, min_repl, gb, sozdan, start, vid, dostup, zadanie"""

GPU_PREFIKSY = ('standard_n',)  # NC, ND, NV, NG — все GPU-серии Azure начинаются на N

BESPLATNO = {
    'microsoft.network/networkinterfaces', 'microsoft.network/virtualnetworks', 'microsoft.network/networksecuritygroups',
    'microsoft.network/routetables', 'microsoft.network/networkwatchers', 'microsoft.network/privatednszones',
    'microsoft.network/privatednszones/virtualnetworklinks', 'microsoft.network/applicationsecuritygroups',
    'microsoft.managedidentity/userassignedidentities', 'microsoft.insights/actiongroups', 'microsoft.insights/metricalerts',
    'microsoft.insights/activitylogalerts', 'microsoft.insights/scheduledqueryrules', 'microsoft.portal/dashboards',
    'microsoft.devtestlab/schedules', 'microsoft.app/managedenvironments', 'microsoft.keyvault/vaults',
    'microsoft.compute/sshpublickeys', 'microsoft.compute/availabilitysets', 'microsoft.compute/proximityplacementgroups',
    'microsoft.web/sites', 'microsoft.web/sites/slots', 'microsoft.sql/servers', 'microsoft.alertsmanagement/smartdetectoralertrules',
    'microsoft.resources/templatespecs', 'microsoft.authorization/policyassignments', 'microsoft.compute/galleries',
    'microsoft.compute/galleries/images', 'microsoft.machinelearningservices/workspaces', 'microsoft.cognitiveservices/accounts',
    'microsoft.batch/batchaccounts', 'microsoft.app/jobs',  # последние три: их «работает» — в дочитке (развёртывания, пулы, запуски)
}
LEZHIT = {
    'microsoft.storage/storageaccounts': 'хранилище', 'microsoft.compute/disks': 'диск', 'microsoft.compute/snapshots': 'снимок',
    'microsoft.compute/images': 'образ', 'microsoft.compute/galleries/images/versions': 'образ в галерее',
    'microsoft.network/publicipaddresses': 'публичный IP', 'microsoft.containerregistry/registries': 'реестр образов',
    'microsoft.servicebus/namespaces': 'очередь Service Bus', 'microsoft.operationalinsights/workspaces': 'журналы Log Analytics',
    'microsoft.insights/components': 'Application Insights', 'microsoft.network/loadbalancers': 'балансировщик',
    'microsoft.network/dnszones': 'DNS-зона', 'microsoft.recoveryservices/vaults': 'бэкапы',
}
RABOTAET = {  # тип → (подпись, состояния «спит»; пусто — считает всегда, пока существует)
    'microsoft.compute/virtualmachines': ('VM', {'powerstate/deallocated', 'powerstate/deallocating'}),
    'microsoft.compute/virtualmachinescalesets': ('набор VM', set()),
    'microsoft.containerservice/managedclusters': ('AKS', {'stopped'}),
    'microsoft.containerinstance/containergroups': ('ACI', {'stopped', 'succeeded', 'failed', 'terminated'}),
    'microsoft.app/containerapps': ('Container App', set()),
    'microsoft.machinelearningservices/workspaces/computes': ('ML-машина', {'stopped', 'deallocated'}),
    'microsoft.machinelearningservices/workspaces/onlineendpoints': ('ML-развёртывание', set()),
    'microsoft.web/serverfarms': ('App Service план', set()),
    'microsoft.sql/servers/databases': ('база SQL', {'paused', 'offline'}),
    'microsoft.dbforpostgresql/flexibleservers': ('база Postgres', {'stopped', 'disabled'}),
    'microsoft.dbformysql/flexibleservers': ('база MySQL', {'stopped', 'disabled'}),
    'microsoft.documentdb/databaseaccounts': ('Cosmos DB', set()),
    'microsoft.cache/redis': ('Redis', set()),
    'microsoft.network/natgateways': ('NAT-шлюз', set()),
    'microsoft.network/applicationgateways': ('App Gateway', {'stopped'}),
    'microsoft.network/azurefirewalls': ('Firewall', set()),
    'microsoft.network/bastionhosts': ('Bastion', set()),
    'microsoft.network/virtualnetworkgateways': ('VPN-шлюз', set()),
    'microsoft.databricks/workspaces': ('Databricks', set()),
    'microsoft.synapse/workspaces': ('Synapse', set()),
    'microsoft.kusto/clusters': ('Data Explorer', {'stopped'}),
    'microsoft.hdinsight/clusters': ('HDInsight', set()),
}


def gpu(razmer: str) -> bool:
    return (razmer or '').lower().startswith(GPU_PREFIKSY)


def razryad(r: dict) -> str:
    t, sost = r.get('type', ''), (r.get('sost') or '').lower()
    if t in BESPLATNO:
        return 'besplatno'
    if t in LEZHIT:
        return 'lezhit'
    if t in RABOTAET:
        spit = RABOTAET[t][1]
        if t == 'microsoft.compute/virtualmachinescalesets':
            return 'rabotaet' if (r.get('kolvo') or 0) > 0 else 'spit'
        if t == 'microsoft.app/containerapps':  # на нуле реплик не считает
            return 'rabotaet' if sost == 'running' and (r.get('min_repl') or 0) > 0 else 'spit'
        if t == 'microsoft.web/serverfarms' and (r.get('tir') or '').lower() in ('free', 'shared', 'dynamic', 'flexconsumption'):
            return 'spit'
        return 'spit' if sost in spit else 'rabotaet'  # нет состояния → «работает»: ошибка в сторону тревоги
    return 'neznakom'


# ── чтение ──────────────────────────────────────────────────────────────────────────────────────────────────────────
class NeChitaetsya(Exception):
    pass


def resursy(az, sub: str) -> list[dict]:
    """Resource Graph по всей подписке, все регионы; страницы по 1000."""
    vse, skip = [], None
    for _ in range(50):
        opcii = {'resultFormat': 'objectArray', '$top': 1000}
        if skip:
            opcii['$skipToken'] = skip
        st, d = az.zapros('POST', ARM, ARG_PUT, {'subscriptions': [sub], 'query': ZAPROS, 'options': opcii})
        if st != 200:
            raise NeChitaetsya(f'Resource Graph не ответил (код {st})')
        vse += [dict(x) for x in d.get('data') or []]
        skip = d.get('$skipToken')
        if not skip:
            return vse
    return vse


def dochitat(az, rs: list[dict], sub: str, sejchas: datetime) -> list[dict]:
    """Чего нет в Resource Graph: запуски Jobs, узлы Batch, развёртывания OpenAI/ML (PTU), время старта работающих VM. Только GET."""
    dop = []
    for r in rs:
        t = r.get('type')
        if t == 'microsoft.app/jobs':
            st, d = az.zapros('GET', ARM, f"{r['id']}/executions?api-version=2024-03-01")
            idut = [e for e in (d.get('value') or []) if (e.get('properties') or {}).get('status') in ('Running', 'Processing')] if st == 200 else None
            if idut is None or idut:
                dop.append(dict(r, type='~job', podp='запуск Container Apps Job', kolvo=len(idut or []), sost='running' if idut else 'neizvestno'))
        elif t == 'microsoft.batch/batchaccounts':
            st, d = az.zapros('GET', ARM, f"{r['id']}/pools?api-version=2024-07-01")
            for p in (d.get('value') or []) if st == 200 else [{'name': '?', 'properties': {'currentDedicatedNodes': -1}}]:
                pr = p.get('properties') or {}
                n = (pr.get('currentDedicatedNodes') or 0) + (pr.get('currentLowPriorityNodes') or 0)
                if n:
                    dop.append(dict(r, type='~batch', podp='пул Batch', name=f"{r['name']}/{p.get('name')}", razmer=pr.get('vmSize', ''),
                                    kolvo=n, sost='running' if n > 0 else 'neizvestno'))
        elif t == 'microsoft.cognitiveservices/accounts':
            st, d = az.zapros('GET', ARM, f"{r['id']}/deployments?api-version=2024-10-01")
            for dep in (d.get('value') or []) if st == 200 else []:
                sku = ((dep.get('sku') or {}).get('name') or '')
                platno_chas = 'provisioned' in sku.lower()  # PTU — по часам; Standard/GlobalStandard — по токенам
                dop.append(dict(r, type='~openai', podp='OpenAI ' + ('PTU, по часам' if platno_chas else 'по запросам'),
                                name=f"{r['name']}/{dep.get('name')}", razmer=sku, sost='running' if platno_chas else 'po_zaprosam'))
            if st != 200:
                dop.append(dict(r, type='~openai', podp='OpenAI — развёртывания не читаются', sost='neizvestno'))
    for r in rs:
        if r.get('type') == 'microsoft.compute/virtualmachines' and razryad(r) == 'rabotaet':
            r['s'] = vremya_starta(az, r, sejchas)
    return dop


def vremya_starta(az, r: dict, sejchas: datetime) -> str | None:
    """Последний успешный старт/создание VM из Activity Log (7 дн.); нет — метка remlab-start, потом время создания."""
    if r.get('start'):
        return r['start']
    ot = (sejchas - timedelta(days=7)).strftime('%Y-%m-%dT%H:%M:%SZ')
    flt = urllib.parse.quote(f"eventTimestamp ge '{ot}' and resourceUri eq '{r['id']}'")
    sub = r['id'].split('/')[2]
    st, d = az.zapros('GET', ARM, f'/subscriptions/{sub}/providers/Microsoft.Insights/eventtypes/management/values'
                                  f'?api-version=2015-04-01&$filter={flt}&$select=operationName,eventTimestamp,status')
    if st == 200:
        starty = sorted(e['eventTimestamp'] for e in d.get('value') or []
                        if (e.get('status') or {}).get('value') == 'Succeeded'
                        and (e.get('operationName') or {}).get('value', '').lower() in ('microsoft.compute/virtualmachines/start/action',
                                                                                         'microsoft.compute/virtualmachines/write'))
        if starty:
            return starty[-1]
    return r.get('sozdan') or None


def rashody(az, oblast: str, sejchas: datetime) -> dict:
    """Cost Management (только чтение): сегодня по сервисам, с начала месяца всего и по ресурсам. Данные Azure опаздывают до суток."""
    def q(grupp):
        return az.zapros('POST', ARM, f'{oblast}/providers/Microsoft.CostManagement/query?api-version=2023-03-01',
                         {'type': 'ActualCost', 'timeframe': 'MonthToDate', 'dataset': {
                             'granularity': 'Daily', 'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}},
                             'grouping': [{'type': 'Dimension', 'name': grupp}]}})
    segodnya = int(sejchas.strftime('%Y%m%d'))
    out = {'segodnya': {}, 'mesyac': 0.0, 'po_resursam': {}, 'valyuta': 'USD', 'oshibka': None}
    for grupp in ('ServiceName', 'ResourceId'):
        st, d = q(grupp)
        if st != 200:
            out['oshibka'] = f'расходы не читаются (код {st})'
            return out
        cols = [c['name'] for c in (d.get('properties') or {}).get('columns') or []]
        for row in (d.get('properties') or {}).get('rows') or []:
            z = dict(zip(cols, row))
            cena = float(z.get('Cost') or z.get('PreTaxCost') or 0)
            out['valyuta'] = z.get('Currency') or out['valyuta']
            if grupp == 'ServiceName':
                out['mesyac'] += cena
                if int(z.get('UsageDate') or 0) == segodnya:
                    out['segodnya'][z.get('ServiceName') or '?'] = out['segodnya'].get(z.get('ServiceName') or '?', 0) + cena
            else:
                k = (z.get('ResourceId') or '').lower()
                out['po_resursam'][k] = out['po_resursam'].get(k, 0) + cena
    return out


# ── сборка ответа ───────────────────────────────────────────────────────────────────────────────────────────────────
def chasov(s: str | None, sejchas: datetime) -> str:
    if not s:
        return 'с неизвестного времени'
    try:
        t = datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError:
        return 'с неизвестного времени'
    h = (sejchas - t).total_seconds() / 3600
    return f'{h:.0f} ч' if h >= 1 else f'{h * 60:.0f} мин'


def dolly(x: float) -> str:
    return f'{x:.2f}'.rstrip('0').rstrip('.') if x < 100 else f'{x:.0f}'


def otchet(rs: list[dict], dop: list[dict], r: dict, sejchas: datetime, vidit: str) -> str:
    rab, lezh, neznak = [], [], []
    for x in rs:
        k = razryad(x)
        if k == 'rabotaet':
            if not x.get('sost') and RABOTAET.get(x['type'], ('', set()))[1]:  # у типа есть «спит», а состояние не пришло
                x = dict(x, sost='neizvestno')
            rab.append(x)
        elif k == 'lezhit':
            lezh.append(x)
        elif k == 'neznakom':
            neznak.append(x)
    rab += [x for x in dop if x['sost'] in ('running', 'neizvestno')]
    po_zapr = [x for x in dop if x['sost'] == 'po_zaprosam']
    gpu_ = [x for x in rab if gpu(x.get('razmer', ''))]
    prochie = [x for x in rab if not gpu(x.get('razmer', ''))]

    def stroka(x):
        podp = x.get('podp') or RABOTAET.get(x['type'], (x['type'],))[0]
        chto = f" {x['razmer']}" if x.get('razmer') else ''
        skolko = f" ×{x['kolvo']}" if (x.get('kolvo') or 0) > 1 else ''
        kogda = f", {chasov(x.get('s'), sejchas)}" if x['type'] == 'microsoft.compute/virtualmachines' else ''
        neizv = ' (состояние не читается — считаю работающим)' if x.get('sost') == 'neizvestno' else ''
        return f"• {podp}{chto}{skolko} — {x['name']}, группа {x.get('resourceGroup', '?')}, {x.get('location', '?')}{kogda}{neizv}"

    s = []
    if not rab:
        s.append('Всё остановлено ✅' if not neznak else f'Вычисления остановлены ✅ (незнакомых ресурсов: {len(neznak)} — ниже)')
    else:
        s.append(f'Работает: {len(rab)}' + (f', из них GPU: {len(gpu_)}' if gpu_ else ''))
    if gpu_:
        s += ['', '🔥 GPU:'] + [stroka(x) for x in gpu_]
    if prochie:
        s += ['', 'Считают по часам:'] + [stroka(x) for x in prochie]
    if po_zapr:
        s += ['', 'Ждут запросов (платим только за токены):'] + [f"• {x['podp']} — {x['name']}" for x in po_zapr]
    if lezh:
        s += ['', 'Лежит (платим, пока существует):']
        dni = max(sejchas.day, 1)
        for x in lezh:
            mes = r['po_resursam'].get(x['id'].lower())
            cena = f'стоит около {dolly(mes / dni * 30)} долл./мес' if mes is not None else 'цена не видна'
            bez = ' без машины' if x['type'] == 'microsoft.compute/disks' and (x.get('sost') or '') == 'unattached' else ''
            gb = f" {x['gb']} ГБ" if x.get('gb') else ''
            s.append(f"• {LEZHIT[x['type']]}{bez}{gb} — {x['name']}, {cena}")
    if neznak:
        s += ['', 'Незнакомые типы (проверить, стоят ли денег):'] + [f"• {x['type']} — {x['name']}, группа {x.get('resourceGroup', '?')}" for x in neznak]
    s.append('')
    if r.get('oshibka'):
        s.append('Расход: ' + r['oshibka'])
    else:
        seg = sum(r['segodnya'].values())
        s.append(f"Расход сегодня: {dolly(seg)} долл., с начала месяца: {dolly(r['mesyac'])} долл. (Azure показывает с задержкой до суток)")
        for imya, c in sorted(r['segodnya'].items(), key=lambda kv: -kv[1])[:8]:
            if c >= 0.005:
                s.append(f'• {imya}: {dolly(c)} долл.')
    if vidit != 'подписка':
        s.append('❗ Ключ сторожа видит только группу RemLab, не всю подписку — прочие группы не показаны.')
    return '\n'.join(s)


def chto_zapushcheno(az, sub: str, vidit: str, oblast_rashodov: str, sejchas: datetime) -> str:
    rs = resursy(az, sub)
    dop = dochitat(az, rs, sub, sejchas)
    return otchet(rs, dop, rashody(az, oblast_rashodov, sejchas), sejchas, vidit)


# ── «Сервисы» (владелец TG 5267): расход по каждому из сервисов плана azure-01 § 2 ────────────────────────────────────────────────────────
# (№, коротко, название, зачем, ключ потолка в файле порогов potolki, что взамен, когда кредит кончится). № 0 — «прочее»: диски, трафик, сеть и всё, что не узнали.
SERVISY = (
    (1, 'GPU-машины', 'GPU-машины Spot (A100, A10)', 'форма и покраска мешей, что Salad не берёт', 'gpu',
     'Salad как сегодня; тяжёлое — Clore по слову владельца'),
    (2, 'CPU-машины', 'CPU-машины Spot (D8as)', 'пакеты, что душат pakardev: проверки наличия, сжатие .glb, разбор фидов', 'cpu',
     'pakardev в heavy-slot, ночью; дольше'),
    (3, 'Azure OpenAI', 'Azure OpenAI (GPT)', 'обогащение товаров, сверка листов этажей, эмбеддинги', 'gpt', 'Vercel-шлюз как сегодня, платим картой'),
    (4, 'Чтение листов', 'Document Intelligence', 'первичный разбор листов этажей до GPT (кандидат, после пилота)', 'docint',
     'лист читает GPT или Opus целиком'),
    (5, 'Blob Hot', 'Blob Hot', 'результаты и входы заданий Azure, зеркало lite-мешей', 'blob', 'диск pakardev и exit-fi'),
    (6, 'Blob Cool/Archive', 'Blob Cool и Archive', 'вторая копия: бэкапы, дампы БД, оригиналы мешей', 'kopii', 'HDD pakardev и копия на другой нашей машине'),
    (7, 'Реестр образов', 'Container Registry', 'образы GPU для Azure-машин', 'acr', 'ghcr (основной и сегодня)'),
    (8, 'Очередь', 'Service Bus', 'очередь заданий Azure-машин, повтор, мёртвая очередь', 'ochered', 'Salad Job Queue и файловая очередь pakardev'),
    (9, 'Мониторинг', 'Azure Monitor и Log Analytics', 'метрики для сторожа, журналы машин и заданий', 'monitor', 'журналы на pakardev, render-guard'),
    (10, 'Сейф ключей', 'Key Vault', 'ключи контроллера вместо файла (секрет сторожа сюда не кладём)', 'sejf', '.env вне Git, как сегодня'),
    (11, 'Functions', 'Azure Functions', 'ночная сверка Blob и pakardev, разбор событий', 'funkcii', 'cron на pakardev или exit-fi'),
    (12, 'PostgreSQL', 'PostgreSQL Flexible', 'проверка бэкапа: раз в неделю поднять копию каталога из дампа', 'postgres', 'наш postgres на exit-fi, проверка на pakardev'),
    (13, 'Раннеры CI', 'Раннеры CI (Container Apps)', 'проверки и сборки образов на своих машинах (раздел 2а плана)', 'ci', 'раннеры GitHub, как сегодня'),
    (0, 'Прочее', 'Диски, трафик, сеть и прочее', 'всё, что не разнесено по сервисам выше', 'diski', '—'),
)
PO_NOMERU = {s[0]: s for s in SERVISY}


def nomer_servisa(sluzhba: str | None, schetchik: str | None) -> int:
    """Какому сервису плана принадлежит строка Cost Management (ServiceName + Meter). Не узнали — 0 («прочее»): лучше показать отдельно, чем угадать.
    Разбивка внутри Virtual Machines и Storage — по названию счётчика Azure, приблизительная (раннеры на VM Spot считаются вместе с CPU-машинами)."""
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


def uchetki_openai(az, sub: str) -> dict:
    """Учётки Azure OpenAI подписки и их развёртывания — два чтения GET (меню «Сервисы», сервис 3). Метка remlab-servis=gpt — как её ставит
    лист создания учётки (r4, 24.12); сторож по ней отличает свою учётку от чужой. Ошибка чтения → {'ok': False, 'oshibka': простыми словами}."""
    st, d = az.zapros('GET', ARM, f'/subscriptions/{sub}/providers/Microsoft.CognitiveServices/accounts?api-version=2024-10-01')
    if st != 200:
        return dict(ok=False, oshibka=f'учётки OpenAI не читаются (код {st})')
    uchetki = []
    for a in d.get('value') or []:
        if str(a.get('kind') or '').lower() != 'openai':
            continue
        st2, dd = az.zapros('GET', ARM, f"{a['id']}/deployments?api-version=2024-10-01")
        if st2 != 200:
            return dict(ok=False, oshibka=f'развёртывания учётки {a.get("name", "?")} не читаются (код {st2})')
        razv = [dict(imya=str(x.get('name') or '?'), sku=str((x.get('sku') or {}).get('name') or ''), tpm=(x.get('sku') or {}).get('capacity'),
                     model=str(((x.get('properties') or {}).get('model') or {}).get('name') or ''))
                for x in dd.get('value') or []]
        uchetki.append(dict(id=str(a.get('id') or ''), imya=str(a.get('name') or '?'), region=str(a.get('location') or ''), razv=razv,
                            metka_gpt=(a.get('tags') or {}).get('remlab-servis') == 'gpt'))
    return dict(ok=True, oshibka='', uchetki=uchetki)


def rashody_po_servisam(az, oblast: str, sejchas: datetime) -> dict:
    """Cost Management (только чтение, ОДИН запрос): расход по дням с начала месяца (и вчера, если вчера в прошлом месяце) по сервисам и счётчикам.
    Возвращает {'ok', 'oshibka', 'valyuta', 'na', 'servisy': {№: {'segodnya', 'vchera', 'mesyac'}}, 'drugie': {ServiceName: месяц}, 'itogo': месяц}.
    Сервиса нет в словаре — в данных Azure его нет: «нет данных», не 0. Данные Azure опаздывают до суток; «сегодня» неполное."""
    segodnya = sejchas.astimezone(timezone.utc).date()
    vchera = segodnya - timedelta(days=1)
    mesyac_s = segodnya.replace(day=1)
    ot = min(mesyac_s, vchera)
    out = {'ok': False, 'oshibka': None, 'valyuta': 'USD', 'na': sejchas.isoformat(), 'servisy': {}, 'drugie': {}, 'itogo': 0.0, 'nepolno': False}
    st, d = az.zapros('POST', ARM, f'{oblast}/providers/Microsoft.CostManagement/query?api-version=2023-03-01',
                      {'type': 'ActualCost', 'timeframe': 'Custom',
                       'timePeriod': {'from': f'{ot.isoformat()}T00:00:00Z', 'to': f'{segodnya.isoformat()}T23:59:59Z'},
                       'dataset': {'granularity': 'Daily', 'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}},
                                   'grouping': [{'type': 'Dimension', 'name': 'ServiceName'}, {'type': 'Dimension', 'name': 'Meter'}]}})
    if st != 200:
        out['oshibka'] = f'расходы не читаются (код {st})'
        return out
    svojstva = d.get('properties') or {}
    cols = [c['name'] for c in svojstva.get('columns') or []]
    out['nepolno'] = bool(svojstva.get('nextLink'))
    valyuty: set = set()
    for row in svojstva.get('rows') or []:
        z = dict(zip(cols, row))
        try:
            cena = float(z.get('Cost') or z.get('PreTaxCost') or 0)
            den = datetime.strptime(str(int(z.get('UsageDate') or 0)), '%Y%m%d').date()
        except (TypeError, ValueError):
            continue
        valyuty.add(str(z.get('Currency') or '').strip().upper() or None)
        n = nomer_servisa(z.get('ServiceName'), z.get('Meter'))
        # None = «в данных Azure строк за этот период нет» (не 0): сумма появляется только когда строка была
        a = out['servisy'].setdefault(n, {'segodnya': None, 'vchera': None, 'mesyac': None})
        if den == segodnya:
            a['segodnya'] = (a['segodnya'] or 0.0) + cena
        if den == vchera:
            a['vchera'] = (a['vchera'] or 0.0) + cena
        if den >= mesyac_s:
            a['mesyac'] = (a['mesyac'] or 0.0) + cena
            out['itogo'] += cena
            if n == 0:
                imya = (z.get('ServiceName') or '?')
                out['drugie'][imya] = out['drugie'].get(imya, 0.0) + cena
    # валюта — из ответа Azure (колонка Currency); одна → её код; нет колонки или разные → None («валюта не определена»), суммы не складываем с потолком
    out['valyuta'] = next(iter(valyuty)) if len(valyuty) == 1 else None if valyuty else 'USD'
    out['ok'] = True
    return out


# ── «Сервисы»: создан ли сервис (по списку ресурсов) и включён ли провайдер в портале (схема d1 § 4а, 24.12) ──────────────────────────────────────
# Провайдер Azure, который владелец включает кнопкой в портале (Subscriptions → Resource providers → Register); «NotRegistered» → в списке «нужна кнопка».
PROVAJDERY = {2: 'microsoft.compute', 3: 'microsoft.cognitiveservices', 4: 'microsoft.cognitiveservices', 5: 'microsoft.storage', 6: 'microsoft.storage',
              7: 'microsoft.containerregistry', 8: 'microsoft.servicebus', 9: 'microsoft.operationalinsights', 10: 'microsoft.keyvault', 11: 'microsoft.web',
              12: 'microsoft.dbforpostgresql', 13: 'microsoft.app'}


def nomera_resursa(r: dict) -> list[int]:
    """К каким сервисам плана относится ресурс (по типу, размеру и меткам): пусто — ни к одному из 13 (диск, сеть и т. п. — «прочее»).
    Откуда берётся «создан»: Resource Graph. Hot и Cool у Blob различаем по уровню доступа аккаунта хранения (на контейнеры Cool/Archive внутри аккаунта
    Resource Graph не смотрит). Раннер CI — машина с меткой job или среда/задание Container Apps."""
    t, razmer, vid = r.get('type', ''), (r.get('razmer') or '').lower(), (r.get('vid') or '').lower()
    if t in ('microsoft.compute/virtualmachines', 'microsoft.compute/virtualmachinescalesets'):
        if gpu(razmer):
            return [1]
        return [13] if r.get('zadanie') else [2] if razmer.startswith('standard_d') else []
    if t == 'microsoft.cognitiveservices/accounts':
        return [3] if vid == 'openai' else [4] if vid in ('formrecognizer', 'documentintelligence') else []
    if t == 'microsoft.storage/storageaccounts':
        return [6] if (r.get('dostup') or '') in ('cool', 'cold') else [5]
    if t == 'microsoft.web/sites':
        return [11] if 'functionapp' in vid else []
    return [n for n, ts in {7: ('microsoft.containerregistry/registries',), 8: ('microsoft.servicebus/namespaces',),
                             9: ('microsoft.operationalinsights/workspaces',), 10: ('microsoft.keyvault/vaults',),
                             12: ('microsoft.dbforpostgresql/flexibleservers',), 13: ('microsoft.app/managedenvironments', 'microsoft.app/jobs')}.items() if t in ts]


def sozdannost(rs: list[dict]) -> dict[int, int]:
    """{№ сервиса: сколько ресурсов создано}; нет ключа — не создан. Сервис 0 («прочее») здесь не считаем."""
    out: dict[int, int] = {}
    for r in rs:
        for n in nomera_resursa(r):
            out[n] = out.get(n, 0) + 1
    return out


def provajdery(az, sub: str) -> dict[str, str] | None:
    """{пространство имён в нижнем регистре: registrationState} по подписке (GET, до 5 страниц); не прочиталось — None (хвост «нужна кнопка» не показываем)."""
    put, out = f'/subscriptions/{sub}/providers?api-version=2021-04-01', {}
    for _ in range(5):
        st, d = az.zapros('GET', ARM, put)
        if st != 200 or not isinstance(d, dict):
            return None
        for p in d.get('value') or []:
            out[str(p.get('namespace') or '').lower()] = str(p.get('registrationState') or '')
        nl = d.get('nextLink')
        if not nl:
            return out
        if not str(nl).startswith(ARM):
            return None
        put = str(nl)[len(ARM):]
    return out
