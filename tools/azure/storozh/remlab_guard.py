#!/usr/bin/env python3
"""remlab-guard — сторож денег Azure, ПРОБНЫЙ режим (план azure-01 §3а; Z113).

Только код: без нейросети, без наших библиотек (одна стандартная библиотека Python) — в бою лежит одним файлом в /opt/remlab-guard.
Раз в минуту (`tik`): снимок ресурсов группы RemLab + цены → расход «на сейчас» (накопительно, по минутам аренды) → лестница:
что погасить, счётчик срабатываний за скользящие 24 ч, третье — снять роль контроллера; денежный предел — роль сразу.
Пишет пульс (контроллер без свежего пульса заявки отказывает) и журнал тревог.

Шаг 0 — проба: снимок, цены, заказы контроллера — из файлов (поддельный Azure), действия только записываются «сделал бы».
В Azure не ходит, ключей не читает (структурный тест).
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone

REZHIM = 'proba'
VYCHISLITELNYE = {'vm', 'vmss', 'ca_job', 'openai'}              # их сторож останавливает; прочее — только ❗
IZVESTNYE = VYCHISLITELNYE | {'blob', 'acr', 'servicebus', 'monitor', 'keyvault', 'disk', 'sshkey', 'ca_env', 'set'}
GPU_KLASS = {'Standard_NC24ads_A100_v4': 'a100', 'Standard_NC48ads_A100_v4': 'a100', 'Standard_NV18ads_A10_v5': 'a10',
             'Standard_NV36ads_A10_v5': 'a10', 'Standard_NC4as_T4_v3': 't4'}
VCPU = {'Standard_NC24ads_A100_v4': 24, 'Standard_NC48ads_A100_v4': 48, 'Standard_NV18ads_A10_v5': 18, 'Standard_NV36ads_A10_v5': 36,
        'Standard_NC4as_T4_v3': 4, 'Standard_D8as_v5': 8, 'Standard_D4as_v5': 4}
RAZMERY = set(VCPU)
# Пределы сторожа по ресурсам (§3а, §5) — кроме тех, что в файле порогов (parallel, zhizn_ch и денежные).
PROSTOJ_MIN, PROSTOJ_CPU, PROSTOJ_SET_MB = 20, 5, 1
PROSROCHKA_MIN = 10                                                   # запас после метки remlab-do: таймер удаления может чуть опоздать
HRANILISHCHE = {'blob_hot_gb': 1000, 'blob_cool_gb': 3000, 'acr_gb': 200, 'trafik_gb_sutki': 50}
AZURE_NE_CHITAETSYA_MIN = 15
KONTROLLER_PULS_S = 120

# Права ключа сторожа в Azure (Z113, директор 22.12: ОДИН источник) — бот @RemLab_Azure_bot строит по ним роль сторожа на группе RemLab.
# Действие сторожа → права Azure; роль = чтение + объединение. Новое действие сторожа — строкой сюда; роль обновится при новой вставке ключа.
PRAVA_CHTENIYA = [
    'Microsoft.Resources/subscriptions/resourceGroups/read', 'Microsoft.Resources/subscriptions/resourceGroups/resources/read',
    'Microsoft.Compute/virtualMachines/read', 'Microsoft.Compute/virtualMachines/instanceView/read', 'Microsoft.Compute/disks/read',
    'Microsoft.Compute/virtualMachineScaleSets/read', 'Microsoft.App/jobs/read', 'Microsoft.App/jobs/executions/read',
    'Microsoft.CognitiveServices/accounts/read', 'Microsoft.CognitiveServices/accounts/deployments/read',
    'Microsoft.Insights/metrics/read', 'Microsoft.Insights/eventtypes/values/read',
    'Microsoft.Authorization/roleAssignments/read',   # бот сверяет, что у ключа сторожа нет лишних ролей; сторож находит назначение контроллера
]
PRAVA_DEJSTVIJ = {
    'osvobodit_vm': ['Microsoft.Compute/virtualMachines/deallocate/action', 'Microsoft.Compute/virtualMachines/powerOff/action',
                     'Microsoft.Compute/virtualMachineScaleSets/deallocate/action'],
    'udalit_vm_s_diskami': ['Microsoft.Compute/virtualMachines/delete', 'Microsoft.Compute/disks/delete',
                            'Microsoft.Compute/virtualMachineScaleSets/delete'],          # денежный предел: «удалить VM с дисками»
    'ostanovit_ca_job': ['Microsoft.App/jobs/stop/action'],
    'udalit_openai': ['Microsoft.CognitiveServices/accounts/deployments/delete'],       # денежный предел: «удалить развёртывания OpenAI»
    # машины контроллер создаёт без публичных IP, диск и сетевая карта — deleteOption: Delete (k6, azure-01; директор 22.12):
    # публичный IP сторож только ВИДИТ (появился — тревога), удалять не может
    'uvidet_publichnyj_ip': ['Microsoft.Network/publicIPAddresses/read'],
    # снять Contributor у контроллера (третье срабатывание, денежный предел). Только с условием на назначении роли
    # (бот, ABAC): удалить можно лишь назначение роли CONTRIBUTOR у KONTROLLER — чужие роли ключ снять не может.
    'snyat_rol_kontrollera': ['Microsoft.Authorization/roleAssignments/delete'],
}
ROL_DEJSTVIYA = PRAVA_CHTENIYA + sorted({p for v in PRAVA_DEJSTVIJ.values() for p in v})
CONTRIBUTOR = 'b24988ac-6180-42a0-ab88-20f7382dd24c'   # встроенная роль Contributor — её сторож снимает у контроллера
KONTROLLER = 'remlab-controller'                       # имя приложения контроллера в Entra ID

SUFFIKS_BOEVOJ = '|boevoj'                             # ключ срабатывания, сделанного в боевом режиме (запись чтения/пробы — без суффикса)

SHEMA = '''
CREATE TABLE IF NOT EXISTS rashod(ts TEXT NOT NULL, summa REAL NOT NULL, resurs TEXT, chto TEXT);
CREATE TABLE IF NOT EXISTS srabatyvaniya(ts TEXT NOT NULL, klyuch TEXT NOT NULL UNIQUE, resurs TEXT, prichina TEXT, deistvie TEXT, schet INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sostoyanie(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vvod(ts TEXT NOT NULL, vid TEXT NOT NULL, znachenie TEXT NOT NULL);
'''


def utc(s):
    d = datetime.fromisoformat(str(s).replace('Z', '+00:00'))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def otpechatok(p):
    """Тот же отпечаток, что у контроллера (porogi.otpechatok): sha256 канонического JSON."""
    return hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def otkryt(put):
    os.makedirs(os.path.dirname(os.path.abspath(put)), exist_ok=True)
    c = sqlite3.connect(put, timeout=30, isolation_level=None)
    c.executescript(SHEMA)
    return c


def sost(c, k, default=None):
    r = c.execute('SELECT v FROM sostoyanie WHERE k=?', (k,)).fetchone()
    return json.loads(r[0]) if r else default


def sost_zapisat(c, k, v):
    c.execute('INSERT OR REPLACE INTO sostoyanie VALUES (?,?)', (k, json.dumps(v, ensure_ascii=False)))


def summa(c, s_ts):
    return c.execute('SELECT coalesce(sum(summa),0) FROM rashod WHERE ts > ?', (s_ts.isoformat(),)).fetchone()[0]


def stoimost_chasa(r, ceny):
    """Цена часа вычислительного ресурса; None — цены нет (такой ресурс сторож считает неизвестным по цене и гасит)."""
    if r['tip'] == 'vm':
        return ceny.get(f"{r.get('sku')}|{'spot' if r.get('spot') else 'obych'}")
    if r['tip'] == 'ca_job':
        pv, pg = ceny.get('ca_vcpu_s'), ceny.get('ca_gib_s')
        return None if pv is None or pg is None else (r.get('vcpu', 0) * pv + r.get('gib', 0) * pg) * 3600
    return 0.0


def nakopit(c, now, snimok, ceny):
    """Расход «на сейчас» с прошлого тика: минуты аренды × цена, хранилище × цена за ГБ-месяц, трафик, токены GPT."""
    proshlyj = sost(c, 'tik_ts')
    sost_zapisat(c, 'tik_ts', now.isoformat())
    if not proshlyj:
        return 0.0
    t0 = utc(proshlyj)
    if now <= t0:
        return 0.0
    vsego = 0.0
    for r in snimok.get('resursy', []):
        if r['tip'] in ('vm', 'ca_job') and r.get('rabotaet'):
            p = stoimost_chasa(r, ceny)
            if p is None:
                p = ceny.get('neizvestnaya_chas', 10.0)     # нет цены — считаем дорого, чтобы не пропустить
            a = max(t0, utc(r['nachalo'])) if r.get('nachalo') else t0
            while a < now:                                  # пропуск тиков — по часовым кускам, не одной строкой «за последний час»
                b = min(now, a + timedelta(hours=1))
                s = p * (b - a).total_seconds() / 3600
                if s:
                    c.execute('INSERT INTO rashod VALUES (?,?,?,?)', (b.isoformat(), s, r['id'], 'аренда'))
                    vsego += s
                a = b
    dt_mes = (now - t0).total_seconds() / (30 * 86400)
    h = snimok.get('hranilishche', {})
    s = (h.get('blob_hot_gb', 0) * ceny.get('blob_hot_gb_mes', 0) + h.get('blob_cool_gb', 0) * ceny.get('blob_cool_gb_mes', 0)
         + h.get('acr_gb', 0) * ceny.get('acr_gb_mes', 0) + h.get('diski_gb', 0) * ceny.get('disk_gb_mes', 0)) * dt_mes
    s += snimok.get('trafik_gb', 0) * ceny.get('trafik_gb', 0)
    s += snimok.get('gpt_vhod_1k', 0) * ceny.get('gpt_vhod_1k', 0) + snimok.get('gpt_vyhod_1k', 0) * ceny.get('gpt_vyhod_1k', 0)
    if s:
        c.execute('INSERT INTO rashod VALUES (?,?,?,?)', (now.isoformat(), s, None, 'хранилище, трафик, GPT'))
        vsego += s
    return vsego


def nachalo_mesyaca(start, now):
    k = max(0, int((now - start).total_seconds() // (30 * 86400)))
    return start + timedelta(days=30 * k)


def lestnica(c, now, snimok, ceny, porogi, zakazy):
    """Все срабатывания тика: [(ключ, ресурс, причина, действие, счёт +1/0)]. Ключ — ресурс+запуск+причина: одно и то же не считается дважды."""
    out = []
    res = snimok.get('resursy', [])
    vm = [r for r in res if r['tip'] == 'vm' and r.get('rabotaet')]
    teg = set(zakazy.get('teg_job', [])) if zakazy else set()

    def dob(r, prichina, deistvie, schet=1):
        out.append((f"{r.get('id')}@{r.get('nachalo', '')}#{prichina.split(':')[0]}", r.get('id'), prichina, deistvie, schet))

    teg_vm = {r.get('teg_job') for r in res if r['tip'] == 'vm' and r.get('teg_job')}      # метки машин, которые ещё есть в группе

    def svoj(r):
        """Известный ресурс: вычислительный — с меткой job; учётка OpenAI — с меткой remlab-servis=gpt (r4, 24.12: job на ней нет);
        публичный IP — с меткой job (раннер CI на время жизни: IP ставит тот же лист создания, что и VM)."""
        if r['tip'] == 'openai':
            return bool(r.get('teg_job')) or r.get('teg_servis') == 'gpt'
        if r['tip'] == 'publichnyj_ip':
            return bool(r.get('teg_job'))
        return r['tip'] in IZVESTNYE and not (r['tip'] in VYCHISLITELNYE and not r.get('teg_job'))

    for r in res:                                                            # неизвестный ресурс
        if not svoj(r):
            dob(r, f"неизвестный ресурс: {r['tip']}, тег {'remlab-servis' if r['tip'] == 'openai' else 'job'} "
                   f"{'есть' if r.get('teg_job') or (r['tip'] == 'openai' and r.get('teg_servis')) else 'нет'}",
                'остановить' if r['tip'] in VYCHISLITELNYE else 'не трогать, ❗')
        elif (r['tip'] == 'publichnyj_ip' and zakazy is not None and r['teg_job'] not in teg and r['teg_job'] not in teg_vm):
            dob(r, 'осиротевший публичный IP: метка job есть, а заказа и машины с ней нет', 'не трогать, ❗', 0)   # не растрата — счёт не растёт
    gs = snimok.get('gpt_schet')                                             # боевой потолок GPT по токенам (владелец через r4, ❓90)
    if gs and gs.get('ok'):
        pauza = sost(c, 'gpt_pauza_do')
        potolok_m = (porogi.get('potolki') or {}).get('gpt')
        pr = []
        if porogi.get('gpt_sutki') is not None and gs['sutki'] >= porogi['gpt_sutki'] and not (pauza and now < utc(pauza)):
            pr.append(f"сутки {gs['sutki']:.2f} долл. ≥ {porogi['gpt_sutki']}")
        if potolok_m is not None and gs['mesyac'] >= potolok_m:            # месячный потолок паузой не снимается — только поднять порог (владелец)
            pr.append(f"месяц {gs['mesyac']:.2f} долл. ≥ {potolok_m}")
        for r in res:
            if r['tip'] == 'openai' and r.get('teg_servis') == 'gpt' and r.get('rabotaet') and pr:
                dob(r, 'GPT по токенам: ' + '; '.join(pr), 'остановить', 0)   # снять развёртывания учётки; счёт не растёт — это не ошибка контроллера
    for r in res:                                                            # срок жизни метки вышел, а ресурс жив: удаление не прошло (политика, сбой)
        if r.get('teg_job') and r.get('teg_do'):
            try:
                prosrochen = utc(r['teg_do']) + timedelta(minutes=PROSROCHKA_MIN) < now
                prichina = f"срок жизни remlab-do вышел ({r['teg_do']}), а ресурс жив: удаление не прошло"
            except ValueError:
                prosrochen, prichina = True, f"метка срока remlab-do не читается ({str(r['teg_do'])[:30]})"
            if prosrochen:
                dob(r, prichina, 'не трогать, ❗', 0)                          # владельцу; счёт не растёт — это не растрата контроллера
    for r in vm + [r for r in res if r['tip'] == 'ca_job' and r.get('rabotaet')]:
        nach = utc(r['nachalo']) if r.get('nachalo') else now
        zhizn = porogi['zhizn_ch']['ci_ca' if r['tip'] == 'ca_job' else ('ci_vm' if str(r.get('teg_job', '')).startswith('ci-') else 'vm')]
        if (now - nach).total_seconds() > zhizn * 3600:
            dob(r, f'живёт дольше {zhizn} ч', 'освободить')
        if r.get('teg_job') and zakazy is not None and r['teg_job'] not in teg:
            dob(r, 'нет в заказах контроллера', 'освободить')
        if stoimost_chasa(r, ceny) is None:
            dob(r, f"нет цены {r.get('sku') or r['tip']}", 'освободить')
    for r in vm:
        if r.get('sku') not in RAZMERY:
            dob(r, f"размер {r.get('sku')} не из списка", 'освободить')
        nach = utc(r['nachalo']) if r.get('nachalo') else now
        if ((now - nach).total_seconds() >= PROSTOJ_MIN * 60 and r.get('cpu_pct', 100) < PROSTOJ_CPU
                and r.get('set_mb_min', 100) < PROSTOJ_SET_MB):
            dob(r, f'простой ≥ {PROSTOJ_MIN} мин', 'освободить')
    lim = porogi['parallel']                                                 # лишние машины — новейшие
    po_nach = sorted(vm, key=lambda r: r.get('nachalo', ''))
    for klass, n in (('a100', lim['a100']), ('a10', lim['a10'])):
        for r in [r for r in po_nach if GPU_KLASS.get(r.get('sku')) == klass][n:]:
            dob(r, f'{klass.upper()} больше {n}', 'освободить')
    for r in [r for r in po_nach if r.get('sku') in GPU_KLASS][lim['gpu']:]:
        dob(r, f"видеокарт больше {lim['gpu']}", 'освободить')
    for r in po_nach[lim['vm']:]:
        dob(r, f"машин больше {lim['vm']}", 'освободить')
    yadra = 0
    for r in po_nach:
        yadra += VCPU.get(r.get('sku'), 0)
        if yadra > lim['vcpu']:
            dob(r, f"ядер больше {lim['vcpu']}", 'освободить')
    h = dict(snimok.get('hranilishche', {}), trafik_gb_sutki=snimok.get('trafik_gb_sutki', 0))
    for k, gran in HRANILISHCHE.items():
        if h.get(k, 0) > gran:
            dob(dict(id=k, nachalo=now.date().isoformat()), f'{k}: {h[k]} > {gran}', 'не удалять: закрыть публичный доступ, ❗')
    zak_puls = zakazy and zakazy.get('puls_ts') and (now - utc(zakazy['puls_ts'])).total_seconds() <= KONTROLLER_PULS_S
    if not zak_puls:
        for r in vm:
            if r.get('sku') in GPU_KLASS:
                dob(r, 'контроллер молчит, видеокарта работает', 'освободить')
    chas, sutki = summa(c, now - timedelta(hours=1)), summa(c, now - timedelta(days=1))
    if chas > porogi['chas'] or sutki > porogi['sutki_myagko']:
        dorogie = sorted(vm + [r for r in res if r['tip'] == 'ca_job' and r.get('rabotaet')], key=lambda r: -(stoimost_chasa(r, ceny) or 1e9))
        for r in dorogie[:1] or [dict(id='все вычислительные', nachalo=now.date().isoformat())]:
            dob(dict(r, nachalo=now.strftime('%Y-%m-%dT%H')), f'расход выше нормы: час {chas:.2f}, сутки {sutki:.2f}', 'освободить виновника')
    return out


def denezhnyj_predel(c, now, snimok, porogi, sroki):
    """Причины снять роль СРАЗУ (не в счётчик). Пусто — предела нет."""
    pr = []
    sutki = summa(c, now - timedelta(days=1))
    if sutki > porogi['sutki_zhestko']:
        pr.append(f'сутки {sutki:.2f} > {porogi["sutki_zhestko"]}')
    if sroki:
        mes = summa(c, nachalo_mesyaca(utc(sroki['start']), now))
        if mes >= porogi['avariya']:
            pr.append(f'месяц {mes:.2f} ≥ {porogi["avariya"]}')
        if (utc(sroki['konec']) - now).total_seconds() < porogi['srok_stop_dnej'] * 86400 and not sroki.get('prodlenie'):
            pr.append('до конца кредита меньше 2 дней, продления нет')
    platnye = any(r.get('rabotaet') for r in snimok.get('resursy', []) if r['tip'] in VYCHISLITELNYE) if snimok.get('azure_ok') else None
    posl_ok = sost(c, 'azure_ok_ts')
    if not snimok.get('azure_ok') and posl_ok and (now - utc(posl_ok)).total_seconds() > AZURE_NE_CHITAETSYA_MIN * 60 and sost(c, 'byli_platnye', False):
        pr.append(f'Azure не читается > {AZURE_NE_CHITAETSYA_MIN} мин при платных ресурсах')
    if platnye is not None:
        sost_zapisat(c, 'byli_platnye', platnye)
    return pr


PREFIKS = {'proba': '[проба: сделал бы] ', 'chitat': '[чтение: сделал бы] ', 'boevoj': ''}


def prichina_ru(oshibka):
    """Причина «Azure не читается» простыми словами (в бот и в пульс). Вход — безопасная строка azure_storozh.Oshibka: этап, числовой
    код, error.code Azure; ни ключа, ни тела ответа в ней нет. Неизвестное — как есть (обрезано), чтобы не потерять сигнал."""
    s = str(oshibka or '').strip()
    m = re.fullmatch(r'токен: ([0-9]{3})\s*(\S*)', s)
    if m:
        kod, kl = int(m.group(1)), m.group(2)
        if kl in ('invalid_client', 'unauthorized_client') or kod == 401:
            return f'Azure не принял ключ сторожа: секрет отозван, удалён или просрочен ({s})'
        if kod == 429 or kod >= 500:
            return f'Azure временно не отвечает на вход ({s})'
        return f'вход ключом не удался: проверьте ID приложения и ID каталога ({s})'
    m = re.fullmatch(r'чтение ([0-9]{3})\s*(\S*)', s)
    if m:
        kod = int(m.group(1))
        if kod == 403:
            return f'у ключа сторожа сняли права: Azure отвечает «нет доступа» ({s})'
        if kod == 401:
            return f'Azure отклонил вход ключа во время чтения ({s})'
        if kod == 404:
            return f'группа или ресурс не найдены — проверьте, что группа RemLab на месте ({s})'
        if kod == 429 or kod >= 500:
            return f'Azure временно не отвечает ({s})'
    if s == 'сеть':
        return 'нет связи с Azure (сеть)'
    if s.startswith('нет tenant/client/secret') or s.startswith('нет AZURE_SUBSCRIPTION_ID'):
        return 'ключа сторожа нет или он записан не целиком — вставьте его в боте'
    return s[:120]


def tik(c, now, snimok, ceny, porogi, zakazy, puls_put, zhurnal_put, rezhim=None):
    """Один проход. Возвращает итог; пишет пульс и журнал тревог. Не в боевом режиме действия только записываются («сделал бы»)."""
    rezhim = rezhim or REZHIM
    c.execute('BEGIN IMMEDIATE')
    try:
        azure_ok = bool(snimok.get('azure_ok'))
        if azure_ok:
            sost_zapisat(c, 'azure_ok_ts', now.isoformat())
            nakopit(c, now, snimok, ceny)
        vozvrat = None                                       # Azure снова читается: сказать владельцу, сколько не читался (в пробе не считаем — там Azure не читают вовсе)
        if rezhim != 'proba':
            ne_ok = sost(c, 'azure_ne_ok_s')
            if azure_ok and ne_ok:
                vozvrat = max(0, int((now - utc(ne_ok)).total_seconds() // 60))
                sost_zapisat(c, 'azure_ne_ok_s', None)
            elif not azure_ok and not ne_ok:
                sost_zapisat(c, 'azure_ne_ok_s', now.isoformat())
        sroki = None
        r = c.execute("SELECT znachenie FROM vvod WHERE vid='sroki' ORDER BY ts DESC, rowid DESC LIMIT 1").fetchone()
        if r:
            sroki = json.loads(r[0])
        novye, stroki = [], []
        rol_snyata = sost(c, 'rol_snyata')
        predel = denezhnyj_predel(c, now, snimok, porogi, sroki)
        if predel and not rol_snyata:
            rol_snyata = dict(ts=now.isoformat(), prichina='денежный предел: ' + '; '.join(predel))
            sost_zapisat(c, 'rol_snyata', rol_snyata)
            stroki.append(f"снять Contributor у remlab-controller СРАЗУ ({'; '.join(predel)}); удалить VM с дисками и развёртывания OpenAI, остальное вычислительное остановить; данные не трогать")
        if azure_ok:
            uchteno = set()                                  # одно действие над ресурсом за проход = одно срабатывание, причины — все
            for kl, res, pr, de, sc in lestnica(c, now, snimok, ceny, porogi, zakazy):
                sc = 0 if res in uchteno else sc
                # Запись «сделал бы» (чтение) и запись «сделал» (боевой) — разные: иначе срабатывание, увиденное в режиме чтения,
                # молча гасит то же срабатывание в боевом (проверка 24.12: чтение → боевой не снимал). Боевой заменяет запись чтения, счёт не удваивается.
                if rezhim == 'boevoj':
                    c.execute('DELETE FROM srabatyvaniya WHERE klyuch=?', (kl,))
                    kl = kl + SUFFIKS_BOEVOJ
                elif c.execute('SELECT 1 FROM srabatyvaniya WHERE klyuch=?', (kl + SUFFIKS_BOEVOJ,)).fetchone():
                    continue                                 # уже сделано в боевом — чтение второй записи не пишет
                if c.execute('INSERT OR IGNORE INTO srabatyvaniya VALUES (?,?,?,?,?,?)', (now.isoformat(), kl, res, pr, de, sc)).rowcount:
                    uchteno.add(res)
                    novye.append(dict(resurs=res, prichina=pr, deistvie=de))
                    stroki.append(f'{de}: {res} — {pr} (+{sc})')
            for n in [n for n in novye if n['prichina'].startswith('GPT по токенам')]:
                imya = n['resurs'].rsplit('/', 1)[-1]
                stroki.append(f"❗ GPT: {n['prichina'].split(': ', 1)[1]} — {'снимаю' if rezhim == 'boevoj' else 'сняла бы'} развёртывания учётки {imya}; "
                              f"вернуть: remlab_guard vernut-gpt (печатает, что и как вернуть)")
                if rezhim == 'boevoj':                       # что именно сняли — для возврата (имя, модель, версия, размещение, ёмкость)
                    r_ = next((x for x in snimok.get('resursy', []) if x.get('id') == n['resurs']), {})
                    sn = sost(c, 'gpt_snyato', [])
                    sn.append(dict(ts=now.isoformat(), resurs=n['resurs'], prichina=n['prichina'], razv=r_.get('razv_info', [])))
                    sost_zapisat(c, 'gpt_snyato', sn)
            gs_ = snimok.get('gpt_schet')
            if gs_ and not gs_.get('ok'):                    # потолок по токенам не работает: сказать, не чаще раза в 6 ч
                posl = sost(c, 'gpt_schet_oshibka_ts')
                if not posl or (now - utc(posl)).total_seconds() >= 6 * 3600:
                    sost_zapisat(c, 'gpt_schet_oshibka_ts', now.isoformat())
                    stroki.append(f"❗ потолок GPT по токенам сейчас не работает: {gs_.get('oshibka') or 'причина не названа'}")
        schetchik = c.execute('SELECT coalesce(sum(schet),0) FROM srabatyvaniya WHERE ts > ? AND ts > ?',
                              ((now - timedelta(days=1)).isoformat(), sost(c, 'schetchik_sbros', ''))).fetchone()[0]
        if schetchik >= 3 and not rol_snyata:
            rol_snyata = dict(ts=now.isoformat(), prichina=f'третье срабатывание за 24 ч ({schetchik})')
            sost_zapisat(c, 'rol_snyata', rol_snyata)
            stroki.append('снять Contributor у remlab-controller (третье срабатывание за 24 ч); погасить всё вычислительное; вернуть может только владелец')
        c.execute('COMMIT')
    except BaseException:
        c.execute('ROLLBACK')
        raise
    puls = dict(ts=now.isoformat(), rezhim=rezhim, azure_ok=azure_ok, porogi_sha=otpechatok(porogi), schetchik=schetchik,
                rol_snyata=bool(rol_snyata), chas=round(summa(c, now - timedelta(hours=1)), 4), sutki=round(summa(c, now - timedelta(days=1)), 4))
    if not azure_ok:
        prichina = prichina_ru(snimok.get('oshibka')) if snimok.get('oshibka') else ''
        stroki.append('Azure не читается' + (f': {prichina}' if prichina else ''))
        if prichina:
            puls['prichina'] = prichina                      # бот показывает её в «Сторож» и «Состояние»
    elif vozvrat is not None:
        stroki.append(f'Azure снова читается (не читался {vozvrat} мин)')
    if schetchik == 2 and novye:
        stroki.append('счётчик 2 из 3 — осталась одна попытка')
    zhurnal_dopisat(zhurnal_put, now, rezhim, stroki)
    with open(puls_put + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(puls, f, ensure_ascii=False)
    os.replace(puls_put + '.tmp', puls_put)
    return dict(puls, novye=novye, stroki=stroki, rol=rol_snyata)


def zhurnal_dopisat(zhurnal_put, now, rezhim, stroki, prefiks=True):
    """Строки тревог в alerts.log (построчный JSON). Только имена ресурсов, числа и причины — ни ключей, ни тел ответов Azure."""
    if stroki:
        with open(zhurnal_put, 'a', encoding='utf-8') as f:
            for s in stroki:
                f.write(json.dumps(dict(ts=now.isoformat(), rezhim=rezhim, stroka=(PREFIKS.get(rezhim, '') if prefiks else '') + s),
                                   ensure_ascii=False) + '\n')


def outbox_dopisat(papka, now, stroki, maks=200):
    """Тревоги владельцу: по файлу на строку в `outbox` (его отправляет бот под той же учёткой; сторож в Telegram не ходит и токена не знает)."""
    if not papka or not stroki:
        return
    os.makedirs(papka, exist_ok=True)
    for f in os.listdir(papka):                          # бот читает, но удалить не может (папка сторожа): старше суток убираем сами
        p = os.path.join(papka, f)
        if f.endswith('.json') and time.time() - os.path.getmtime(p) > 86400:
            os.unlink(p)
    esche = maks - len(os.listdir(papka))
    for k, s in enumerate(stroki[:max(esche, 0)]):
        put = os.path.join(papka, f"{now.strftime('%Y%m%dT%H%M%S')}-{k:02d}.json")
        with open(put + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(dict(ts=now.isoformat(), tekst=s), f, ensure_ascii=False)
        os.replace(put + '.tmp', put)


def chitat_rezhim(put):
    """proba | chitat | boevoj из файла root; нет файла, пусто, мусор — proba (безопаснее всего: сеть и ключ не нужны)."""
    try:
        with open(put, encoding='utf-8') as f:
            v = f.read(32).strip()
    except OSError:
        return 'proba'
    return v if v in ('chitat', 'boevoj') else 'proba'


def chitat(put, default=None):
    if not put:
        return default
    try:
        with open(put, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def azure_tik(c, x, now, http=None):
    """chitat/boevoj: свежее чтение Azure → тик → (боевой) действия. Возвращает (итог тика, строки действий). Ключ — из окружения службы."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import azure_storozh as AZ          # рядом, root: под `python3 -I` каталога скрипта в sys.path нет
    rezhim = chitat_rezhim(x.rezhim_fajl)
    az, sub = None, None
    try:
        az, sub = AZ.iz_okruzheniya(os.environ, rezhim, http)    # ключ — из окружения службы (EnvironmentFile), здесь его не называем
        snimok, videl = AZ.snimok(az, sub, x.grupa, now, sost(c, 'videl', {}))
    except AZ.Oshibka as e:
        snimok, videl = dict(azure_ok=False, oshibka=str(e)), sost(c, 'videl', {})
    if snimok.get('azure_ok'):
        sost_zapisat(c, 'videl', videl)
    ceny = chitat(x.ceny, {})
    if snimok.get('azure_ok'):                        # цены: файл — основа, живые Retail Prices дополняют (кэш на сутки)
        kesh = AZ.ceny_zhivye(http or AZ.http_urllib, snimok, sost(c, 'ceny_kesh'), now)
        sost_zapisat(c, 'ceny_kesh', kesh)
        ceny = dict(kesh['ceny'], **ceny)
    if snimok.get('azure_ok') and az and any(r_['tip'] == 'openai' and r_.get('teg_servis') == 'gpt' for r_ in snimok.get('resursy', [])):
        uch = [r_ for r_ in snimok.get('resursy', []) if r_['tip'] == 'openai' and r_.get('teg_servis') == 'gpt']
        kesh = AZ.schet_gpt_zhivoj(az, uch, sost(c, 'gpt_schet_kesh'), now, (ceny or {}).get('gpt_1m'))   # только чтение (метрики Azure Monitor); кэш 2 мин
        sost_zapisat(c, 'gpt_schet_kesh', kesh)
        snimok['gpt_schet'] = kesh['data']
    r = tik(c, now, snimok, ceny, chitat(x.porogi), chitat(x.zakazy), x.puls, x.zhurnal, rezhim)
    deistviya = []
    if rezhim == 'boevoj':
        isp = AZ.Ispolnitel(az, sub, x.grupa, AZ.kontroller_id(x.kontroller_fajl)) if az else None
        if isp:
            deistviya, gas, sdelano = isp.primenit(snimok, r['novye'], r['rol'], now, sost(c, 'gas', {}), sost(c, 'rol_sdelano', False))
            sost_zapisat(c, 'gas', gas)
            sost_zapisat(c, 'rol_sdelano', sdelano)
            zhurnal_dopisat(x.zhurnal, now, rezhim, deistviya)
    vse = list(r['stroki']) + deistviya                 # владельцу — всё, но «Azure не читается» не чаще раза в 30 минут (иначе бот засыпает чат)
    if any(s.startswith('Azure не читается') for s in vse):
        posl = sost(c, 'outbox_azure_ts')
        if posl and (now - utc(posl)).total_seconds() < 1800:
            vse = [s for s in vse if not s.startswith('Azure не читается')]
        else:
            sost_zapisat(c, 'outbox_azure_ts', now.isoformat())
    outbox_dopisat(x.outbox, now, [PREFIKS.get(rezhim, '') + s for s in vse])
    return dict(r, deistviya=deistviya, rezhim=rezhim)


def main(argv=None, http=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--baza', required=True)
    ap.add_argument('--porogi', required=True, help='тот же файл порогов, что у контроллера')
    ap.add_argument('--puls', required=True)
    ap.add_argument('--zhurnal', required=True, help='alerts.log — построчный JSON')
    ap.add_argument('--sejchas')
    sub = ap.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('tik')
    a.add_argument('--snimok', help='проба: снимок ресурсов (поддельный Azure)')
    a.add_argument('--ceny', required=True)
    a.add_argument('--zakazy', help='пульс и заказы контроллера (teg_job, puls_ts)')
    a.add_argument('--azure', action='store_true', help='режим из --rezhim-fajl: proba — как раньше (файлы), chitat/boevoj — настоящий Azure')
    a.add_argument('--rezhim-fajl', default='/etc/remlab-guard.d/rezhim')
    a.add_argument('--kontroller-fajl', default='/etc/remlab-guard.d/kontroller.conf')
    a.add_argument('--grupa', default='RemLab')
    a.add_argument('--outbox', help='папка тревог владельцу (их отправляет бот)')
    a = sub.add_parser('vvod')
    a.add_argument('vid', choices=['sroki'])
    a.add_argument('json')
    sub.add_parser('vernut-rol', help='владелец вернул роль в портале: обнулить счётчик')
    a = sub.add_parser('vernut-gpt', help='после снятия GPT по потолку: печатает, что вернуть, и ставит паузу суточного порога')
    a.add_argument('--do', help='до какого времени не срабатывать по СУТОЧНОМУ порогу (ISO, UTC); по умолчанию — до начала суток через одни после сегодняшних')
    x = ap.parse_args(argv)
    now = utc(x.sejchas) if x.sejchas else datetime.now(timezone.utc).replace(microsecond=0)
    porogi = chitat(x.porogi)
    if not isinstance(porogi, dict):
        print('пороги не читаются', file=sys.stderr)
        return 2
    with closing(otkryt(x.baza)) as c:
        if x.cmd == 'vvod':
            z = json.loads(x.json)
            assert utc(z['start']) < utc(z['konec'])
            c.execute('INSERT INTO vvod VALUES (?,?,?)', (now.isoformat(), x.vid, json.dumps(z, ensure_ascii=False)))
            return 0
        if x.cmd == 'vernut-rol':
            sost_zapisat(c, 'rol_snyata', None)
            sost_zapisat(c, 'schetchik_sbros', now.isoformat())
            sost_zapisat(c, 'rol_sdelano', False)
            return 0
        if x.cmd == 'vernut-gpt':
            snyato = sost(c, 'gpt_snyato', [])
            do = utc(x.do) if x.do else datetime.combine(now.astimezone(timezone.utc).date() + timedelta(days=2), datetime.min.time(), tzinfo=timezone.utc)
            sost_zapisat(c, 'gpt_pauza_do', do.isoformat())
            sost_zapisat(c, 'gpt_snyato', [])
            print(json.dumps(dict(pauza_sutochnogo_poroga_do=do.isoformat(), snyato=snyato, kak_vernut=(
                'сторож развёртывания сам не создаёт (у его ключа нет права записи): создайте их заново по списку «snyato» (лист r4 '
                'sozdat-openai.sh: OAI_MODEL=<модель> OAI_DEPL=<имя> OAI_TPM_K=<тыс. токенов в минуту> bash sozdat-openai.sh sozdat --da; '
                'версии: astra 2026-12-11, luna 2026-09-22; или портал Azure). Месячный порог паузой не снимается: если месячный расход ≥ порога, сначала поднимите потолок gpt '
                'в файле порогов (бот, экран «Пороги»).')), ensure_ascii=False))
            return 0
        if x.azure and chitat_rezhim(x.rezhim_fajl) != 'proba':
            r = azure_tik(c, x, now, http)
        else:
            snimok = chitat(x.snimok, dict(azure_ok=False))
            r = tik(c, now, snimok, chitat(x.ceny, {}), porogi, chitat(x.zakazy), x.puls, x.zhurnal)
        print(json.dumps(r, ensure_ascii=False))
        return 0


if __name__ == '__main__':
    sys.exit(main())
