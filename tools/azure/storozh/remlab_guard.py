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
import math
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
IZVESTNYE = VYCHISLITELNYE | {'blob', 'acr', 'servicebus', 'monitor', 'keyvault', 'disk', 'sshkey', 'ca_env', 'set', 'docint', 'postgres', 'funkcii', 'funkcii_plan', 'law', 'vm_dochernij'}
GPU_KLASS = {'Standard_NC24ads_A100_v4': 'a100', 'Standard_NC48ads_A100_v4': 'a100', 'Standard_NV18ads_A10_v5': 'a10',
             'Standard_NV36ads_A10_v5': 'a10', 'Standard_NC4as_T4_v3': 't4'}
VCPU = {'Standard_NC24ads_A100_v4': 24, 'Standard_NC48ads_A100_v4': 48, 'Standard_NV18ads_A10_v5': 18, 'Standard_NV36ads_A10_v5': 36,
        'Standard_NC4as_T4_v3': 4, 'Standard_D8as_v5': 8, 'Standard_D4as_v5': 4,
        'Standard_D16as_v5': 16, 'Standard_D32as_v5': 32}      # D16/D32 — размеры remlab-cpu1 (Z165): без них «размер не из списка» освободил бы её
RAZMERY = set(VCPU)
# Пределы сторожа по ресурсам (§3а, §5) — кроме тех, что в файле порогов (parallel, zhizn_ch и денежные).
PROSTOJ_MIN, PROSTOJ_CPU, PROSTOJ_SET_MB = 20, 5, 1
PROSROCHKA_MIN = 10                                                   # запас после метки remlab-do: таймер удаления может чуть опоздать
HRANILISHCHE = {'blob_hot_gb': 1000, 'blob_cool_gb': 3000, 'acr_gb': 200, 'trafik_gb_sutki': 50}
AZURE_NE_CHITAETSYA_MIN = 15
KONTROLLER_PULS_S = 600                                                      # пульс файла заказов старше — «контроллер молчит» (писатель раз в минуту; запас на задержку таймера, разбор Astra 25.12)
ZAKAZY_STAR_S = 300                                                          # пульс файла заказов старше — К3 «не обновляется» (гасить видеокарты — только с KONTROLLER_PULS_S)
ZAKAZ_LGOTA_MIN = 10                                                         # молодой ресурс не «не из заказов»: заказ мог появиться между двумя записями файла (гонка создания)
ZAKAZ_MASSA = 3                                                              # столько и больше «не из заказов» за тик — похоже на сбой файла, а не на утечку: не гасим, ❗

# Сервисы плана с потолком по счёту (директор 25.12, ❓57): метка remlab-servis «<номер>:<имя>»; расход месяца сервиса (Cost Management) ≥ potolki[potolok] →
# действие над ресурсами с этим номером. Данные и секреты не стираем: Storage — закрыть доступ, PostgreSQL — остановить (Azure включит сам через 7 дней —
# сторож остановит снова), Key Vault, реестр образов и очередь — только ❗ (владелец 26.12, TG 5924, 402); остальные три — удалить (журналы пересоздаются; решение по ним — шаг 2.9б).
# Тот же список номеров — azure_storozh.TIPY_NOMERA / DEJSTVIE_NOMERA (тест сверяет), потолки — файл порогов и «Сервисы» бота.
SERVISY_STOROZHA = {
    4: dict(imya='Document Intelligence', potolok='docint', glagol='не трогать, ❗', tipy={'docint'}),
    5: dict(imya='Blob Hot', potolok='blob', glagol='закрыть доступ', tipy={'blob'}),
    6: dict(imya='Blob Cool', potolok='kopii', glagol='закрыть доступ', tipy={'blob'}),
    7: dict(imya='Container Registry', potolok='acr', glagol='не трогать, ❗', tipy={'acr'}),
    8: dict(imya='Service Bus', potolok='ochered', glagol='не трогать, ❗', tipy={'servicebus'}),
    9: dict(imya='Log Analytics', potolok='monitor', glagol='не трогать, ❗', tipy={'law'}),
    10: dict(imya='Key Vault', potolok='sejf', glagol='не трогать, ❗', tipy={'keyvault'}),
    11: dict(imya='Functions', potolok='funkcii', glagol='остановить приложение', tipy={'funkcii', 'funkcii_plan'}),
    12: dict(imya='PostgreSQL', potolok='postgres', glagol='выключить', tipy={'postgres'}),
}
TIPY_SERVISOV = {t_ for sp in SERVISY_STOROZHA.values() for t_ in sp['tipy']}

# CPU-машина Azure (Z154, владелец TG 6418/6420/6422): метка remlab-servis «2:…», размер не видеокарта — работает ПОСТОЯННО, платится кредитами; срок жизни «≤ N ч», «нет в заказах контроллера»
# и «простой» к ней не применяются. Её сдерживает суточный потолок по размеру машины (`CPU_RAZMERY`: D16 → 20 долл./день, D32 → 40, D8 → 10) — при превышении только ❗, гасить её сторож не вправе (решение владельца).
POSTOYANNYJ_NOMER = 2
# Суточный потолок сервиса, долл.: свой для CPU и базы (слово владельца TG 6442: 1,5/день), у остальных — месячный потолок из файла порогов ÷ 30 × SUTKI_ZAPAS (запас на неровный расход).
SUTKI_FIKS = {12: 1.5}            # база (слово владельца TG 6442); у CPU-машины (№ 2) потолок — по её ФАКТИЧЕСКОМУ размеру, таблица ниже
SUTKI_ZAPAS = 3

# CPU-машина remlab-cpu1: цена часа обычной (не Spot) D-серии AS v5 в Sweden Central, долл. — ОДНА таблица на сторожа и на скрипт CPU-машины (`azure_z154_cpu.py` читает её отсюда).
# Размер меняется «Z165» (D8 → D16 → D32 → D16): числа в коде больше не правят, а дописывают строку сюда. Потолок в сутки = 24 ч работы + прочее (диск, адрес,
# CPU_PRIBAVKA ≈ 0,6 долл.), вверх до 5 долл.: D8 → 10, D16 → 20 (владелец TG 6677), D32 → 40 (TG 6804). Размера нет в таблице (или не прочитан) — берём САМЫЙ ДОРОГОЙ
# известный: сторож не недосчитает расход, лишнее ❗ лучше молчания (тот же принцип, что «нет цены машины → максимум класса», `tsena_dlya_scheta`).
CPU_RAZMERY = {'Standard_D8as_v5': 0.368, 'Standard_D16as_v5': 0.736, 'Standard_D32as_v5': 1.472}
CPU_PRIBAVKA = 0.6
CPU_SHAG_POTOLKA = 5
CPU_NEDEL_V_DNYAH = 6.5       # недельный потолок = суточный × 6,5 (20 → 130, как у владельца Z165)


def cpu_cena_chasa(razmer):
    """Цена часа CPU-машины данного размера; размера нет в таблице — самая дорогая известная."""
    return CPU_RAZMERY.get(razmer, max(CPU_RAZMERY.values()))


def cpu_predel_sutki(razmer):
    """Суточный потолок CPU-машины, долл.: (24 ч × цена часа + прочее), вверх до кратного 5."""
    return float(math.ceil((24 * cpu_cena_chasa(razmer) + CPU_PRIBAVKA) / CPU_SHAG_POTOLKA) * CPU_SHAG_POTOLKA)


def cpu_predel_nedeli(razmer):
    return round(cpu_predel_sutki(razmer) * CPU_NEDEL_V_DNYAH, 1)


def postoyannaya(r):
    return r.get('tip') == 'vm' and r.get('nomer') == POSTOYANNYJ_NOMER and r.get('sku') not in GPU_KLASS


def potolok_sutok(n, porogi, razmer=None):
    if n == POSTOYANNYJ_NOMER:
        return cpu_predel_sutki(razmer)
    if n in SUTKI_FIKS:
        return SUTKI_FIKS[n]
    sp = SERVISY_STOROZHA.get(n)
    m = (porogi.get('potolki') or {}).get(sp['potolok']) if sp else None
    return m / 30 * SUTKI_ZAPAS if isinstance(m, (int, float)) and not isinstance(m, bool) and m > 0 else None


def sutki_nad_potolkom(snimok, porogi):
    """[(ресурс, № сервиса, расход за сегодня, суточный потолок)] — ресурсы сервиса плана (и постоянной CPU-машины), чей расход за сутки по СВЕЖЕМУ чтению уже ≥ потолка. Нет чтения или нет данных за сутки — пусто."""
    ss = snimok.get('servisy_schet')
    if not (ss and ss.get('ok')):
        return []
    sutki = {int(k): float(v) for k, v in (ss.get('sutki') or {}).items() if str(k).lstrip('-').isdigit()}
    out = []
    for r in snimok.get('resursy', []):
        n = r.get('nomer')
        sp = SERVISY_STOROZHA.get(n)
        if not (postoyannaya(r) or (sp and r['tip'] in sp['tipy'])):
            continue
        potolok = potolok_sutok(n, porogi, r.get('sku'))
        if potolok is not None and sutki.get(n, 0.0) >= potolok:
            out.append((r, n, sutki[n], potolok))
    return out


SUTKI_GPU_PO_UMOLCHANIYU = 30          # нет ключа sutki_gpu в живом файле порогов (файл записан до Z151) — слово владельца 30.12; копия kontroller/porogi.NOVYE_S_UMOLCHANIEM (тест держит согласие)


def sutki_gpu_nad_predelom(snimok, porogi):
    """[(ресурс, расход за сегодня, предел)] — работающие видеокарты (VM из GPU_KLASS), если расход сервиса № 1 «видеокарты» по СВЕЖЕМУ чтению счёта Azure за сегодняшнюю дату UTC
    уже ≥ порога `sutki_gpu` (Z151-s2, слово владельца 30.12: «видеокарты 30 долл. в сутки, сторож останавливает сверх»). Нет чтения, нет данных за сутки, порог не число — пусто.
    Расход «за сегодня по UTC», не скользящие 24 часа, и счёт опаздывает на часы, поэтому число занижено, а не завышено: предел сработает с опозданием, но не раньше срока."""
    ss = snimok.get('servisy_schet')
    predel = porogi.get('sutki_gpu', SUTKI_GPU_PO_UMOLCHANIYU)
    if not (ss and ss.get('ok')) or isinstance(predel, bool) or not isinstance(predel, (int, float)) or predel <= 0:
        return []
    sutki = {int(k): float(v) for k, v in (ss.get('sutki') or {}).items() if str(k).lstrip('-').isdigit()}    # ключи — числа; после JSON (кэш) — строки
    rashod = sutki.get(1, 0.0)
    if rashod < predel:
        return []
    return [(r, rashod, predel) for r in snimok.get('resursy', []) if r.get('tip') == 'vm' and r.get('rabotaet') and r.get('sku') in GPU_KLASS]


# Права ключа сторожа в Azure (Z113, директор 22.12: ОДИН источник) — бот @RemLab_Azure_bot строит по ним роль сторожа на группе RemLab.
# Действие сторожа → права Azure; роль = чтение + объединение. Новое действие сторожа — строкой сюда; роль обновится при новой вставке ключа.
PRAVA_CHTENIYA = [
    'Microsoft.Resources/subscriptions/resourceGroups/read', 'Microsoft.Resources/subscriptions/resourceGroups/resources/read',
    'Microsoft.Compute/virtualMachines/read', 'Microsoft.Compute/virtualMachines/instanceView/read', 'Microsoft.Compute/disks/read',
    'Microsoft.Compute/virtualMachineScaleSets/read', 'Microsoft.App/jobs/read', 'Microsoft.App/jobs/executions/read',
    'Microsoft.CognitiveServices/accounts/read', 'Microsoft.CognitiveServices/accounts/deployments/read',
    'Microsoft.Insights/metrics/read', 'Microsoft.Insights/eventtypes/values/read',
    'Microsoft.Storage/storageAccounts/read', 'Microsoft.KeyVault/vaults/read', 'Microsoft.ServiceBus/namespaces/read',     # сервисы плана (директор 25.12, ❓57)
    'Microsoft.ContainerRegistry/registries/read', 'Microsoft.OperationalInsights/workspaces/read', 'Microsoft.DBforPostgreSQL/flexibleServers/read',
    'Microsoft.Web/sites/read', 'Microsoft.Web/serverfarms/read',
    'Microsoft.Authorization/roleAssignments/read',   # бот сверяет, что у ключа сторожа нет лишних ролей; сторож находит назначение контроллера
]
PRAVA_DEJSTVIJ = {
    'osvobodit_vm': ['Microsoft.Compute/virtualMachines/deallocate/action', 'Microsoft.Compute/virtualMachines/powerOff/action',
                     'Microsoft.Compute/virtualMachineScaleSets/deallocate/action'],
    # прав УДАЛЯТЬ машины, наборы машин и диски у сторожа нет вовсе (владелец 26.12, TG 5924, 402: при денежной аварии машины только выключать;
    # раньше здесь было `udalit_vm_s_diskami`) — тест: ни одного `.../delete` у компьютерных ресурсов
    'ostanovit_ca_job': ['Microsoft.App/jobs/stop/action'],
    'udalit_openai': ['Microsoft.CognitiveServices/accounts/deployments/delete'],       # денежный предел: «удалить развёртывания OpenAI»
    # машины контроллер создаёт без публичных IP, диск и сетевая карта — deleteOption: Delete (k6, azure-01; директор 22.12):
    # публичный IP сторож только ВИДИТ (появился — тревога), удалять не может
    'uvidet_publichnyj_ip': ['Microsoft.Network/publicIPAddresses/read'],
    # снять Contributor у контроллера (третье срабатывание, денежный предел). Только с условием на назначении роли
    # (бот, ABAC): удалить можно лишь назначение роли CONTRIBUTOR у KONTROLLER — чужие роли ключ снять не может.
    'snyat_rol_kontrollera': ['Microsoft.Authorization/roleAssignments/delete'],
    # потолки сервисов плана (❓57): данные и секреты не стираем — права удалить хранилище, сейф и базу у ключа НЕТ вовсе (тест)
    'zakryt_dostup_hranilishcha': ['Microsoft.Storage/storageAccounts/write'],           # закрыть публичный и ключевой доступ (PATCH); данные целы
    'ostanovit_postgres': ['Microsoft.DBforPostgreSQL/flexibleServers/stop/action'],
    'ostanovit_funkcii': ['Microsoft.Web/sites/stop/action'],               # Functions — остановить, не удалять (владелец 26.12, TG 5924, 402); удалять сторож не может ничего
}
ROL_DEJSTVIYA = PRAVA_CHTENIYA + sorted({p for v in PRAVA_DEJSTVIJ.values() for p in v})
CONTRIBUTOR = 'b24988ac-6180-42a0-ab88-20f7382dd24c'   # встроенная роль Contributor — её сторож снимает у контроллера
KONTROLLER = 'remlab-controller'                       # имя приложения контроллера в Entra ID

# «Ограниченный контроль» (Z113 2.3, P0-2): какой счёт не читается ≥ 30 мин → какие группы заказов контроллер временно не пускает (новые дорогие операции этой группы — отказ).
# Токены GPT не читаются → только GPT; расход сервисов, цены машин или заказы контроллера не читаются → машины и CI (gpu, cpu, ci), GPT они не касаются.
GRUPPY_OGRANICHENIYA = {'gpt_schet': ('gpt',), 'servisy_schet': ('gpu', 'cpu', 'ci'), 'ceny_schet': ('gpu', 'cpu', 'ci'), 'zakazy_schet': ('gpu', 'cpu', 'ci')}


def SHUM(now, podryad):
    """Разброс пауз после сбоя чтения счёта, 0…1: из времени попытки и номера сбоя подряд — одинаков при том же входе (тесты), а у разных сторожей и ботов, пробующих в разные секунды, разный (Z113 2.3)."""
    return int(hashlib.sha256(f'{now.isoformat()}|{podryad}'.encode()).hexdigest()[:6], 16) / 0xFFFFFF


SUFFIKS_BOEVOJ = '|boevoj'                             # ключ срабатывания, сделанного в боевом режиме (запись чтения/пробы — без суффикса)

SHEMA = '''
CREATE TABLE IF NOT EXISTS rashod(ts TEXT NOT NULL, summa REAL NOT NULL, resurs TEXT, chto TEXT);
CREATE TABLE IF NOT EXISTS srabatyvaniya(ts TEXT NOT NULL, klyuch TEXT NOT NULL UNIQUE, resurs TEXT, prichina TEXT, deistvie TEXT, schet INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS incidenty(ik TEXT NOT NULL, vid TEXT NOT NULL, otkryt TEXT NOT NULL, posl TEXT NOT NULL, PRIMARY KEY(ik, vid));
CREATE TABLE IF NOT EXISTS sostoyanie(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vvod(ts TEXT NOT NULL, vid TEXT NOT NULL, znachenie TEXT NOT NULL);
'''


OKNO_INCIDENTA_MIN = 30       # инцидент (ресурс + причина) открыт, пока причина видна; закрывается, когда её не видно больше этого окна (тики идут раз в 1–2 мин; сбой чтения Azure дольше окна закрывает инцидент — вернувшись, он считается заново) (Z113 2.2, P0-1)


def incident_prodolzhaetsya(c, now, res, prichina, rezhim):
    """Один инцидент = один ресурс + одна причина, пока она видна без перерыва больше окна; повтор внутри окна — тот же инцидент (счёт не растёт, в чат не пишем),
    а смена часа/дня на границе периода его не режет. Боевой и пробный инциденты раздельны. Возвращает True, если инцидент уже открыт и продолжается."""
    ik = f"{res}|{str(prichina).split(':')[0]}"
    vid = 'boevoj' if rezhim == 'boevoj' else 'proba'
    r = c.execute('SELECT posl FROM incidenty WHERE ik=? AND vid=?', (ik, vid)).fetchone()
    if r and 0 <= (now - utc(r[0])).total_seconds() <= OKNO_INCIDENTA_MIN * 60:
        c.execute('UPDATE incidenty SET posl=? WHERE ik=? AND vid=?', (now.isoformat(), ik, vid))
        return True
    c.execute('INSERT OR REPLACE INTO incidenty VALUES (?,?,?,?)', (ik, vid, now.isoformat(), now.isoformat()))
    return False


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


CHTO_GPT = 'GPT'                                       # метка строки расхода в таблице rashod: токены GPT (учёт предохранителя)


def summa_gpt(c, s_ts):
    return c.execute('SELECT coalesce(sum(summa),0) FROM rashod WHERE ts > ? AND chto = ?', (s_ts.isoformat(), CHTO_GPT)).fetchone()[0]


def gpt_prirashchenie(c, gs, now):
    """Сколько долларов GPT прибавилось с прошлого чтения Azure Monitor (месяц нарастающим итогом). Первое чтение — 0 (историю до сторожа не считаем); чтение не удалось — 0.
    Новый месяц — только когда СМЕНИЛСЯ номер месяца (UTC, как у месячного итога Azure Monitor): тогда прибавка — весь новый итог. Итог упал, а месяц тот же (Azure поправил
    данные назад) — 0, а не «весь итог заново»: иначе предохранитель принял бы поправку за расход (rab2, 25.12)."""
    if not (gs and gs.get('ok')):
        return 0.0
    mes = now.astimezone(timezone.utc).strftime('%Y-%m')
    prev = sost(c, 'gpt_pred', None)
    sost_zapisat(c, 'gpt_pred', dict(mesyac=gs['mesyac'], mes=mes))         # то же чтение из кэша даёт ту же сумму — прибавка 0, второй раз не считается
    if not prev:
        return 0.0
    if prev.get('mes', mes) != mes:                                         # записи прежнего формата (без номера месяца) — тот же месяц: иначе один раз прирост «весь итог» (rab2 А2)
        return float(gs['mesyac'])
    return max(0.0, gs['mesyac'] - prev['mesyac'])


def stoimost_chasa(r, ceny):
    """Цена часа вычислительного ресурса; None — цены нет (такой ресурс сторож считает неизвестным по цене и гасит)."""
    if r['tip'] == 'vm':
        vid = 'spot' if r.get('spot') else 'obych'
        p = ceny.get(f"{r.get('sku')}|{r.get('loc')}|{vid}", ceny.get(f"{r.get('sku')}|{vid}"))      # живая цена региона; затем цена из файла «размер|вид»
        return p if isinstance(p, (int, float)) and not isinstance(p, bool) and p > 0 else None    # ноль/не число — цены нет (платная машина не бывает бесплатной)
    if r['tip'] == 'ca_job':
        pv, pg = ceny.get('ca_vcpu_s'), ceny.get('ca_gib_s')
        return None if pv is None or pg is None else (r.get('vcpu', 0) * pv + r.get('gib', 0) * pg) * 3600
    return 0.0


def tsena_dlya_scheta(r, ceny):
    """(цена часа, откуда) для расчёта предохранителя. Известная — «est». Неизвестной не бывает: нет живой цены и нет в файле → САМАЯ ДОРОГАЯ из известных цен
    того же класса (видеокарты / обычные машины, тот же вид spot/обычная), «maks»; в этом классе нет вообще ни одной — запасное `neizvestnaya_chas` (10 долл./ч).
    Решение владельца 25.12 (TG 5577/5578, совет шаг 4): отсутствие цены не повод ни гасить, ни молчать — расход считается с запасом, а владелец узнаёт К3."""
    p = stoimost_chasa(r, ceny)
    if p is not None:
        return p, 'est'
    if r.get('tip') == 'vm':
        vid = 'spot' if r.get('spot') else 'obych'
        gpu = r.get('sku') in GPU_KLASS
        izv = [v for k, v in ceny.items() if isinstance(k, str) and k.endswith('|' + vid) and k.count('|') >= 1 and isinstance(v, (int, float)) and not isinstance(v, bool)
               and v > 0 and ((k.split('|')[0] in GPU_KLASS) == gpu)]
        if izv:
            return float(max(izv)), 'maks'
    return float(ceny.get('neizvestnaya_chas', 10.0)), 'maks'


def bez_ceny(snimok, ceny, now):
    """Работающие машины и задачи сборки без цены (кроме льготы при временном сбое сайта цен) — подписи для К3, без денег."""
    out = []
    for r in snimok.get('resursy', []):
        if r.get('tip') in ('vm', 'ca_job') and r.get('rabotaet') and stoimost_chasa(r, ceny) is None and not vremennyj_sboj_cen(r, ceny, now):
            out.append(str(r.get('sku') or r['tip']))
    return sorted(set(out))


SBOJ_CEN_LGOTA_S = 900      # сайт цен не ответил (сеть, не 200): машину без цены не гасим 15 минут; расход за это время считается по «неизвестной» цене (дорого)


def vremennyj_sboj_cen(r, ceny, now):
    """True — запрос цен для размера этой VM провалился меньше SBOJ_CEN_LGOTA_S назад (метка sboj в кэше цен); пустой прайс размера — не сбой."""
    if r.get('tip') != 'vm':
        return False
    t = (ceny.get('sboj') or {}).get(f"{r.get('sku')}|{r.get('loc')}|{'spot' if r.get('spot') else 'obych'}")
    try:
        return bool(t) and (now - utc(t)).total_seconds() < SBOJ_CEN_LGOTA_S
    except ValueError:
        return False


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
        if r['tip'] in ('vm', 'ca_job') and (r.get('rabotaet') or r.get('platit')):      # platit: остановлена, но не освобождена — счёт идёт как у работающей
            p = tsena_dlya_scheta(r, ceny)[0]               # нет цены — самая дорогая цена класса (запас, чтобы не пропустить)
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
    if s:
        c.execute('INSERT INTO rashod VALUES (?,?,?,?)', (now.isoformat(), s, None, 'хранилище, трафик'))
        vsego += s
    g = snimok.get('gpt_dollary', 0)                 # GPT: приращение расхода по токенам между двумя чтениями Azure Monitor (круг 1 Astra, п. 2); отдельная строка — по ней ищем виновника
    if g > 0:
        c.execute('INSERT INTO rashod VALUES (?,?,?,?)', (now.isoformat(), g, None, CHTO_GPT))
        vsego += g
    return vsego


def nachalo_mesyaca(start, now):
    k = max(0, int((now - start).total_seconds() // (30 * 86400)))
    return start + timedelta(days=30 * k)


def servisy_nad_potolkom(snimok, porogi):
    """[(ресурс, № сервиса, расход месяца, потолок)] — ресурсы с меткой сервиса плана, чей сервис по СВЕЖЕМУ чтению расхода уже ≥ потолка. Нет чтения — пусто."""
    ss = snimok.get('servisy_schet')
    if not (ss and ss.get('ok')):
        return []
    mesyac = {int(k): float(v) for k, v in (ss.get('mesyac') or {}).items() if str(k).lstrip('-').isdigit()}    # ключи — числа; после JSON (кэш) — строки
    out = []
    for r in snimok.get('resursy', []):
        sp = SERVISY_STOROZHA.get(r.get('nomer'))
        if not sp or r['tip'] not in sp['tipy']:
            continue
        potolok = (porogi.get('potolki') or {}).get(sp['potolok'])
        if isinstance(potolok, (int, float)) and not isinstance(potolok, bool) and mesyac.get(r['nomer'], 0.0) >= potolok:
            out.append((r, r['nomer'], mesyac.get(r['nomer'], 0.0), potolok))
    return out


PREDUPR_DOLYA = 0.9                                   # ❓375: за 90 % месячного лимита сервиса — одно предупреждение на сервис в месяц (К5)


def predupr_90(c, now, snimok, porogi):
    """[Stroka К5] — сервисы, чей расход календарного месяца по счёту Azure дошёл до 90 % лимита, но ещё не до лимита (дошёл — сторож уже действует, К1). Одно сообщение на сервис
    в месяц (состояние `p90`: сервис → «ГГГГ-ММ»); сервис, выключенный владельцем, молчит. Без денег и сумм: сообщение — «что скоро выключится», считает не бот (слово владельца 25.12, TG 5578)."""
    mes = now.strftime('%Y-%m')
    sk = sost(c, 'p90', {})
    out = []

    def proverit(imya, kluch, rashod, potolok):
        if not (isinstance(potolok, (int, float)) and not isinstance(potolok, bool) and potolok > 0) or sk.get(kluch) == mes:
            return
        if PREDUPR_DOLYA * potolok <= rashod < potolok:
            sk[kluch] = mes
            out.append(Stroka(f'Сервис «{imya}»: израсходовано 90 % месячного лимита. При 100 % сторож остановит его до начала следующего месяца — поднять лимит можно в разделе «Пороги денег».', 'К5'))

    gs = snimok.get('gpt_schet')
    if gs and gs.get('ok') and servis_vklyuchen(porogi, 'gpt'):
        proverit('GPT', 'gpt', float(gs.get('mesyac') or 0), (porogi.get('potolki') or {}).get('gpt'))
    ss = snimok.get('servisy_schet')
    if ss and ss.get('ok'):
        mesyac = {int(k): float(v) for k, v in (ss.get('mesyac') or {}).items() if str(k).lstrip('-').isdigit()}
        for n, sp in SERVISY_STOROZHA.items():
            if servis_vklyuchen(porogi, sp['potolok']):
                proverit(sp['imya'], str(n), mesyac.get(n, 0.0), (porogi.get('potolki') or {}).get(sp['potolok']))
    sost_zapisat(c, 'p90', sk)
    return out


PREDUPR_SUTKI_DOLYA = 0.8                             # Z151-s4, слово владельца 30.12: ❗ при 80 % суточного потолка (видеокарты, cpu1) — одно предупреждение в сутки на сервис (К5)


def predupr_80_sutki(c, now, snimok, porogi):
    """[Stroka К5] — видеокарты (предел `sutki_gpu` из файла порогов) и постоянная CPU-машина (потолок по размеру), чей расход за СЕГОДНЯ (UTC) по счёту Azure дошёл до 80 %, но ещё не до 100 %
    (дошёл — сторож уже действует: видеокарты освобождает, у CPU пишет ❗ о потолке). Одно сообщение на сервис в сутки (состояние `p80`: сервис → «ГГГГ-ММ-ДД»); нет чтения счёта или суток — молчим.
    Без сумм расхода: счёт опаздывает на часы, число занижено — называем долю и предел, а не «сколько потрачено»."""
    den = now.strftime('%Y-%m-%d')
    sk = sost(c, 'p80', {})
    ss = snimok.get('servisy_schet')
    out = []
    if not (ss and ss.get('ok')):
        return out
    sutki = {int(k): float(v) for k, v in (ss.get('sutki') or {}).items() if str(k).lstrip('-').isdigit()}

    def proverit(kluch, rashod, potolok, tekst):
        if not (isinstance(potolok, (int, float)) and not isinstance(potolok, bool) and potolok > 0) or sk.get(kluch) == den:
            return
        if PREDUPR_SUTKI_DOLYA * potolok <= rashod < potolok:
            sk[kluch] = den
            out.append(Stroka(tekst, 'К5'))

    gpu_predel = porogi.get('sutki_gpu', SUTKI_GPU_PO_UMOLCHANIYU)
    if any(r.get('tip') == 'vm' and r.get('rabotaet') and r.get('sku') in GPU_KLASS for r in snimok.get('resursy', [])):
        proverit('gpu', sutki.get(1, 0.0), gpu_predel,
                 f'❗ Видеокарты: за сегодня израсходовано 80 % суточного предела ({gpu_predel:g} долл.) — при 100 % сторож остановит их все, даже посреди прогона. '
                 'Поднять предел можно в разделе «Пороги денег».' if isinstance(gpu_predel, (int, float)) and not isinstance(gpu_predel, bool) else '')
    for r in snimok.get('resursy', []):
        if postoyannaya(r) and r.get('rabotaet'):
            potolok = potolok_sutok(POSTOYANNYJ_NOMER, porogi, r.get('sku'))
            proverit('cpu', sutki.get(POSTOYANNYJ_NOMER, 0.0), potolok,
                     f'❗ CPU-машина «{r["id"].rsplit("/", 1)[-1]}»: за сегодня израсходовано 80 % суточного потолка ({potolok:g} долл.). Машина работает постоянно и сама не выключится — '
                     'при 100 % сторож только сообщит.')
            break
    sost_zapisat(c, 'p80', sk)
    return out


def razmer_cpu_smenilsya(c, now, snimok):
    """[Stroka К5] — постоянная CPU-машина (метка 2) сменила размер (D16 → D32 и т. п.): одно ❗ на смену, БЕЗ гашения (владелец TG 6418–6422: cpu1 работает постоянно, при деньгах — только ❗).
    Зачем: Z182-n11 — D8 → D16 → D32 → D16 27–28.12 прошли без единой тревоги. Первое чтение размера только запоминается (при установке сторожа тревоги нет). Состояние — ключ `cpu_razmer`:
    id машины → последний виденный размер. Чтение Azure не удалось (нет машины в снимке) — состояние не трогаем."""
    zapomneno = sost(c, 'cpu_razmer', {})
    novoe = dict(zapomneno)
    out = []
    for r in snimok.get('resursy', []):
        if not postoyannaya(r) or not r.get('sku'):
            continue
        sku, bylo = r['sku'], zapomneno.get(r['id'])
        novoe[r['id']] = sku
        if bylo and bylo != sku:
            korotko = lambda x: str(x).replace('Standard_', '')
            den = lambda x: f'{24 * cpu_cena_chasa(x):.2f}'.replace('.', ',')
            out.append(Stroka(f"❗ Размер машины «{r['id'].rsplit('/', 1)[-1]}» сменился: {korotko(bylo)} → {korotko(sku)}. Круглые сутки это {den(bylo)} → {den(sku)} долл., "
                              f"суточный потолок {cpu_predel_sutki(bylo):g} → {cpu_predel_sutki(sku):g}. Машина не выключена — сторож только сообщает; сверьте со словом владельца.", 'К5'))
    if novoe != zapomneno:
        sost_zapisat(c, 'cpu_razmer', novoe)
    return out


def servis_vklyuchen(porogi, imya):
    """Сервис включён? Копия `kontroller/porogi.servis_vklyuchen` (сторож в /opt автономен, его файлы не импортируют пакет контроллера); согласие держит тест."""
    v = (porogi or {}).get('servisy_vkl')
    return not (isinstance(v, dict) and v.get(imya) is False)


def boevoj_ostanovka(porogi):
    """Копия `kontroller/porogi.boevoj_ostanovka` (сторож в /opt автономен; согласие держит тест): только явное true."""
    return (porogi or {}).get('boevoj_ostanovka') is True


def cpu_vo_progon(porogi):
    return (porogi or {}).get('cpu_vo_progon') is True


def zashchishchen(r):
    """Ресурс, который сторож не гасит НИКОГДА (владелец 28.12, ❓472): метка `remlab-zashchita` на ресурсе (так помечают прод-сайт и всё защищённое) или метка сервиса prod…/sajt….
    Закреплённая машина Salad — не ресурс Azure: этот код её не видит и не касается."""
    return bool(r.get('zashchita')) or str(r.get('teg_servis') or '').lower().startswith(('prod', 'sajt', 'site'))


def servisy_vykl(snimok, porogi):
    """[(ресурс, № сервиса)] — ресурсы с меткой сервиса плана, который владелец ВЫКЛЮЧИЛ (`servisy_vkl`). Чтение счёта не нужно: ресурса быть не должно вообще."""
    out = []
    for r in snimok.get('resursy', []):
        sp = SERVISY_STOROZHA.get(r.get('nomer'))
        if sp and r['tip'] in sp['tipy'] and not servis_vklyuchen(porogi, sp['potolok']):
            out.append((r, r['nomer']))
    return out


def zakazy_zhiv(zakazy, now):
    """Файл заказов обновляется: пульс не старше ZAKAZY_STAR_S (писатель раз в минуту). Не читается дата или пульс из будущего — не живой."""
    try:
        vozrast = (now - utc(zakazy['puls_ts'])).total_seconds()
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    return -60 <= vozrast <= ZAKAZY_STAR_S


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
    for r, nm, mes, potolok in servisy_nad_potolkom(snimok, porogi):           # потолок сервиса плана по счёту Azure (месяц)
        sp = SERVISY_STOROZHA[nm]
        dob(dict(r, nachalo=now.strftime('%Y-%m')), f"потолок сервиса «{sp['imya']}»: месяц {mes:.2f} долл. ≥ {potolok}", sp['glagol'], 0)
    for r, nm, sut, potolok_s in sutki_nad_potolkom(snimok, porogi):          # суточный потолок сервиса (Z154); CPU-машина — только ❗
        imya_, glagol_ = (SERVISY_STOROZHA[nm]['imya'], SERVISY_STOROZHA[nm]['glagol']) if nm in SERVISY_STOROZHA else ('CPU-машина', 'не трогать, ❗')
        dob(dict(r, nachalo=now.strftime('%Y-%m-%d')), f"суточный потолок сервиса «{imya_}»: сутки {sut:.2f} долл. ≥ {potolok_s:g}", glagol_, 0)
    for r, rashod_, predel_ in sutki_gpu_nad_predelom(snimok, porogi):        # суточный предел видеокарт (Z151-s2): освободить все работающие видеокарты; день в ключе — одна запись на сутки
        dob(dict(r, nachalo=now.strftime('%Y-%m-%d')), f'суточный предел видеокарт: сутки {rashod_:.2f} долл. ≥ {predel_:g}', 'освободить', 0)
    for r, nm in servisy_vykl(snimok, porogi):                                # сервис выключен владельцем, а ресурс есть (шаг 5 совета): то же действие, что при потолке
        dob(dict(r, nachalo=''), f"сервис «{SERVISY_STOROZHA[nm]['imya']}» выключен владельцем", SERVISY_STOROZHA[nm]['glagol'], 0)
    if not servis_vklyuchen(porogi, 'gpt'):
        for r in res:
            if r['tip'] == 'openai' and r.get('teg_servis') == 'gpt' and r.get('rabotaet'):
                dob(r, 'GPT по токенам: сервис «GPT» выключен владельцем', 'остановить', 0)
    for r in res:                                                            # метка remlab-servis не сходится с типом ресурса: не трогаем, только ❗ (раз)
        nm = r.get('nomer')
        if r['tip'] in TIPY_SERVISOV and nm is not None and r['tip'] not in (SERVISY_STOROZHA.get(nm) or {}).get('tipy', ()):
            dob(dict(r, nachalo=''), f"метка remlab-servis={str(r.get('teg_servis'))[:40]} не сходится с типом {r['tip']}", 'не трогать, ❗', 0)
    for r in res:                                                            # срок жизни метки вышел, а ресурс жив: удаление не прошло (политика, сбой)
        if r.get('teg_job') and r.get('teg_do'):
            try:
                prosrochen = utc(r['teg_do']) + timedelta(minutes=PROSROCHKA_MIN) < now
                prichina = f"срок жизни remlab-do вышел ({r['teg_do']}), а ресурс жив: удаление не прошло"
            except ValueError:
                prosrochen, prichina = True, f"метка срока remlab-do не читается ({str(r['teg_do'])[:30]})"
            if prosrochen:
                dob(r, prichina, 'не трогать, ❗', 0)                          # владельцу; счёт не растёт — это не растрата контроллера
    vych = [r for r in vm if not postoyannaya(r)] + [r for r in res if r['tip'] == 'ca_job' and r.get('rabotaet')]

    def bez_zakaza(r):                                                       # метка job есть, заказа нет, и ресурс не моложе льготы (иначе — гонка записи файла)
        if not (r.get('teg_job') and zakazy is not None and r['teg_job'] not in teg):
            return False
        return not (r.get('nachalo') and (now - utc(r['nachalo'])).total_seconds() < ZAKAZ_LGOTA_MIN * 60)
    massa = sum(1 for r in vych if bez_zakaza(r)) >= ZAKAZ_MASSA
    for r in vych:
        nach = utc(r['nachalo']) if r.get('nachalo') else now
        zhizn = porogi['zhizn_ch']['ci_ca' if r['tip'] == 'ca_job' else ('ci_vm' if str(r.get('teg_job', '')).startswith('ci-') else 'vm')]
        if (now - nach).total_seconds() > zhizn * 3600:
            dob(r, f'живёт дольше {zhizn} ч', 'освободить')
        if bez_zakaza(r):
            if massa:                                                        # сразу несколько — ошибка выгрузки вероятнее утечки; срок жизни и пределы всё равно действуют
                dob(r, f'нет в заказах контроллера (сразу {ZAKAZ_MASSA} и более — не гашу, проверьте файл заказов)', 'не трогать, ❗', 0)
            else:
                dob(r, 'нет в заказах контроллера', 'освободить')
        if stoimost_chasa(r, ceny) is None and not vremennyj_sboj_cen(r, ceny, now):
            dob(r, f"нет цены {r.get('sku') or r['tip']}", 'в журнал', 0)     # владелец 25.12 (TG 5577): «нет цены» — не повод ни гасить, ни писать в чат; только строка в журнал
    for r in vm:
        if r.get('sku') not in RAZMERY:
            dob(r, f"размер {r.get('sku')} не из списка", 'освободить')
        nach = utc(r['nachalo']) if r.get('nachalo') else now
        if (not postoyannaya(r) and (now - nach).total_seconds() >= PROSTOJ_MIN * 60 and r.get('cpu_pct', 100) < PROSTOJ_CPU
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
    for r in res:                                                            # круг 1 Astra п. 5 / ❓136: остановлена, но не освобождена — Azure берёт деньги; только в журнал (раз в 6 часов), не освобождаем
        if r['tip'] == 'vm' and r.get('platit') and not r.get('rabotaet'):
            dob(dict(r, nachalo=''), 'остановлена, но не освобождена — Azure берёт за неё деньги как за работающую', 'в журнал', 0)
    zak_puls = zakazy and zakazy.get('puls_ts') and (now - utc(zakazy['puls_ts'])).total_seconds() <= KONTROLLER_PULS_S
    if not zak_puls:
        for r in vm:
            if r.get('sku') in GPU_KLASS:
                dob(r, 'контроллер молчит, видеокарта работает', 'освободить')
    chas, sutki = summa(c, now - timedelta(hours=1)), summa(c, now - timedelta(days=1))
    if chas > porogi['chas'] or sutki > porogi['sutki_myagko']:
        gpt_chas, gpt_sutki = summa_gpt(c, now - timedelta(hours=1)), summa_gpt(c, now - timedelta(days=1))
        gpt_uch = [r for r in res if r['tip'] == 'openai' and r.get('teg_servis') == 'gpt' and r.get('rabotaet')]
        gpt_vinovat = bool(gpt_uch) and ((chas > porogi['chas'] and gpt_chas * 2 >= chas) or (sutki > porogi['sutki_myagko'] and gpt_sutki * 2 >= sutki))
        if gpt_vinovat:                                                  # больше половины траты — токены GPT: гасим развёртывания, а не чужую машину (в чат — без денег)
            for r in gpt_uch:
                dob(r, 'GPT по токенам: расход выше нормы (предохранитель)', 'остановить', 0)
        else:
            dorogie = sorted(vm + [r for r in res if r['tip'] == 'ca_job' and r.get('rabotaet')], key=lambda r: -tsena_dlya_scheta(r, ceny)[0])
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
OSTANOVKI_LOG = 'ostanovki.log'      # Z182-n3: рядом с alerts.log (папка читается всем): строка JSON на КАЖДУЮ остановку, её переносит в ХОД пользовательская служба pakar
UZKIJ_MAKS_POPYTOK, UZKIJ_PAUZA_S, UZKIJ_PREDUPR_S = 3, 90, 6 * 3600


def ostanovka_zapisat(zhurnal_put, now, servis, resurs, chto, prichina):
    """Одна строка на каждую настоящую остановку: время, сервис, ресурс (только имя), что сделано и почему. Ни ключей, ни тел ответов Azure. Нельзя записать — молча: остановка важнее журнала (её видно в alerts.log и в чате)."""
    try:
        put = os.path.join(os.path.dirname(os.path.abspath(zhurnal_put)), OSTANOVKI_LOG)
        fd = os.open(put, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        with os.fdopen(fd, 'a', encoding='utf-8') as f:
            f.write(json.dumps(dict(ts=now.isoformat(), servis=servis, resurs=str(resurs).rsplit('/', 1)[-1][:80], chto=chto, prichina=prichina), ensure_ascii=False) + '\n')
    except OSError:
        pass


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


class Stroka(str):
    """Строка тика с меткой важности (совет 25.12, шаг 2). k — какое из критичных К1…К6 это: К1 выключил/удалил, К2 снял права у контроллера,
    К3 защита не работает, К4 хотел, но не смог; None — только в «Историю» (alerts.log), владельцу в чат не идёт. Голая строка — не строка тика:
    её нельзя выдать, не решив, критично ли она (тест `test_ni_odnoj_stroki_bez_metki`)."""
    k = None

    def __new__(cls, text, k=None):
        o = super().__new__(cls, text)
        o.k = k
        return o


def metka_deistviya(s):
    """Итог действия исполнителя (azure_storozh.Ispolnitel) → строка с меткой: остановлено/гашу/удаляю — К1, роль снята — К2, не удалось/роль не снята — К4."""
    if isinstance(s, Stroka):
        return s
    if s.startswith(('остановлено:', 'гашу:', 'удаляю:')):
        return Stroka(s, None)                               # итог К1 виден в той же строке-намерении «выключил …» (её бот рисует с причиной); отдельной строкой не дублируем
    if s.startswith('роль Contributor'):
        return Stroka(s, 'К2')
    if s.startswith(('❗ не удалось', '❗ не гаснет', '❗ роль не снята')):
        return Stroka(s, 'К4')
    return Stroka(s, None)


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
        ne_min = None                                        # сколько минут подряд Azure не читается (для решения «писать ли в чат»: короткие сбои сети — только в журнал)
        if rezhim != 'proba':
            ne_ok = sost(c, 'azure_ne_ok_s')
            if azure_ok and ne_ok:
                vozvrat = max(0, int((now - utc(ne_ok)).total_seconds() // 60))
                ne_min = vozvrat
                sost_zapisat(c, 'azure_ne_ok_s', None)
            elif not azure_ok and not ne_ok:
                sost_zapisat(c, 'azure_ne_ok_s', now.isoformat())
                ne_min = 0
            elif not azure_ok:
                ne_min = max(0, int((now - utc(ne_ok)).total_seconds() // 60))
        sroki = None
        r = c.execute("SELECT znachenie FROM vvod WHERE vid='sroki' ORDER BY ts DESC, rowid DESC LIMIT 1").fetchone()
        if r:
            sroki = json.loads(r[0])
        ogranichen = {}                                      # группа заказов → почему контроль ограничен (в пульс; контроллер на этом отказывает новым дорогим операциям группы)
        novye, stroki, tihie = [], [], []                    # tihie — только в журнал (alerts.log), владельцу в чат не уходят
        kl_rol = 'rol_snyata' if rezhim == 'boevoj' else 'rol_snyata_ch'   # запись «снять права», увиденная в чтении/пробе, живёт отдельно и в боевом режиме не действует (25.12, шаг 0 совета)
        rol_snyata = sost(c, kl_rol)
        predel = denezhnyj_predel(c, now, snimok, porogi, sroki)
        if predel and not rol_snyata:
            rol_snyata = dict(ts=now.isoformat(), prichina='денежный предел: ' + '; '.join(predel))
            sost_zapisat(c, kl_rol, rol_snyata)
            stroki.append(Stroka(f"снять Contributor у remlab-controller СРАЗУ ({'; '.join(predel)}); выключить VM (машины и диски остаются) и снять развёртывания OpenAI, остальное вычислительное остановить; данные не трогать", 'К2'))
        if azure_ok:
            stroki.extend(predupr_90(c, now, snimok, porogi))
            stroki.extend(predupr_80_sutki(c, now, snimok, porogi))   # Z151-s4: ❗ на 80 % суточного предела видеокарт и потолка cpu1, раз в сутки на сервис (К5)
            stroki.extend(razmer_cpu_smenilsya(c, now, snimok))      # Z182-n11: смена размера cpu1 — ❗ (К5), без гашения
            uchteno = set()                                  # одно действие над ресурсом за проход = одно срабатывание, причины — все
            for kl, res, pr, de, sc in lestnica(c, now, snimok, ceny, porogi, zakazy):
                if de == 'в журнал':                         # не срабатывание: ни счётчика, ни действия, ни чата; в журнал — раз в 6 часов на ресурс
                    vidno = sost(c, 'v_zhurnal', {})
                    if not vidno.get(res) or (now - utc(vidno[res])).total_seconds() >= 6 * 3600:
                        vidno[res] = now.isoformat()
                        sost_zapisat(c, 'v_zhurnal', vidno)
                        tihie.append(Stroka(f'{pr}: {res.rsplit("/", 1)[-1]} — расход считается по счёту Azure; ничего не выключено'))
                    continue
                if incident_prodolzhaetsya(c, now, res, pr, rezhim):
                    continue                                 # тот же инцидент: не новое срабатывание (Z113 2.2)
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
                    stroki.append(Stroka(f'{de}: {res} — {pr} (+{sc})', 'К4' if de.startswith(('не трогать', 'не удалять')) else 'К1'))
            for n in [n for n in novye if n['prichina'].startswith('GPT по токенам')]:
                imya = n['resurs'].rsplit('/', 1)[-1]
                stroki.append(Stroka(f"❗ GPT: {n['prichina'].split(': ', 1)[1]} — {'снимаю' if rezhim == 'boevoj' else 'сняла бы'} развёртывания учётки {imya}; "
                                     f"вернуть: remlab_guard vernut-gpt (печатает, что и как вернуть)", 'К1'))
                if rezhim == 'boevoj':                       # что именно сняли — для возврата (имя, модель, версия, размещение, ёмкость)
                    r_ = next((x for x in snimok.get('resursy', []) if x.get('id') == n['resurs']), {})
                    sn = sost(c, 'gpt_snyato', [])
                    sn.append(dict(ts=now.isoformat(), resurs=n['resurs'], prichina=n['prichina'], razv=r_.get('razv_info', [])))
                    sost_zapisat(c, 'gpt_snyato', sn)
            bc_ = bez_ceny(snimok, ceny, now)
            schety_ = dict(gpt_schet=snimok.get('gpt_schet'), servisy_schet=snimok.get('servisy_schet'), zakazy_schet=snimok.get('zakazy_schet'),
                           ceny_schet=dict(ok=not bc_, oshibka=f"{', '.join(bc_[:3])} — расход считается по самой дорогой цене такого класса"))
            for kluch_, nazv_, glag_ in (('gpt_schet', 'потолок GPT по токенам', ('работает', 'работал')), ('servisy_schet', 'потолки сервисов по счёту Azure', ('работают', 'работали')),
                                         ('ceny_schet', 'цены размеров машин', ('известны', 'были известны')), ('zakazy_schet', 'заказы контроллера', ('читаются', 'читались'))):
                d_ = schety_.get(kluch_)                     # К3: не работает ≥ 30 мин — сказать (раз в 6 ч); снова работает — одно «снова работает», если об этом говорили
                if not d_:
                    continue
                nach_ = sost(c, kluch_ + '_ne_ok_s')
                skazano_ = sost(c, kluch_ + '_oshibka_ts')
                if not d_.get('ok'):
                    if not nach_:
                        nach_ = now.isoformat()
                        sost_zapisat(c, kluch_ + '_ne_ok_s', nach_)
                    minut_ = int((now - utc(nach_)).total_seconds() // 60)
                    if minut_ >= (K3_GPT_MIN if kluch_ == 'gpt_schet' else K3_MIN):
                        for gr_ in GRUPPY_OGRANICHENIYA[kluch_]:
                            ogranichen.setdefault(gr_, f"{nazv_} не {glag_[0]} уже {minut_} мин")
                    povtor_ = kluch_ != 'servisy_schet' and skazano_ and (now - utc(skazano_)).total_seconds() >= 6 * 3600   # расход по сервисам — одно сообщение, без повторов, пока не вернётся (владелец 26.12, TG 5738)
                    if minut_ >= (K3_GPT_MIN if kluch_ == 'gpt_schet' else K3_MIN) and (not skazano_ or povtor_):
                        sost_zapisat(c, kluch_ + '_oshibka_ts', now.isoformat())
                        stroki.append(Stroka(f"❗ {nazv_} не {glag_[0]} уже {minut_} мин: {d_.get('oshibka') or 'причина не названа'}", 'К3'))
                elif nach_:
                    minut_ = int((now - utc(nach_)).total_seconds() // 60)
                    sost_zapisat(c, kluch_ + '_ne_ok_s', None)
                    if skazano_:
                        sost_zapisat(c, kluch_ + '_oshibka_ts', None)
                        stroki.append(Stroka(f'{nazv_} снова {glag_[0]} (не {glag_[1]} {minut_} мин)', 'К3'))
                elif skazano_:                               # след старого сообщения без начала поломки (26.12: «сказано в 07:01», а поломки нет): тихо стереть, иначе новая поломка молчала бы вечно
                    sost_zapisat(c, kluch_ + '_oshibka_ts', None)
        zast_ = zastryavshie_rezervy(GPT_REZERVY, now)
        skaz_ = {x for x in str(sost(c, 'gpt_rezerv_skazano', '') or '').split(',') if x}
        nov_ = [x for x in zast_ if x[0] not in skaz_]
        if nov_:
            if nov_[0][0] == '!файл':
                stroki.append(Stroka('❗ файл резервов GPT не читается — ворота закрыты по умолчанию, проверить gpt-rezervy.json', 'К3'))
            else:
                stroki.append(Stroka(f"❗ резерв GPT открыт больше {GPT_REZERV_MIN} мин: {len(nov_)} запр. на {sum(x[2] for x in nov_):.2f} долл. (самый старый {max(x[1] for x in nov_)} мин) — "
                                     f"запрос завис или не закрыт; деньги держатся, пока резерв не закрыт; если запрос не уходил — освободить командой otpustit", 'К3'))
        if {x[0] for x in zast_} != skaz_:
            sost_zapisat(c, 'gpt_rezerv_skazano', ','.join(sorted(x[0] for x in zast_)))
        schetchik = c.execute('SELECT coalesce(sum(schet),0) FROM srabatyvaniya WHERE ts > ? AND ts > ? AND klyuch LIKE ?',     # в боевом — только сделанное в боевом; записи чтения
                              ((now - timedelta(days=1)).isoformat(), sost(c, 'schetchik_sbros', ''),         # и пробы права не снимают (шаг 0 совета)
                               '%' + SUFFIKS_BOEVOJ if rezhim == 'boevoj' else '%')).fetchone()[0]
        if schetchik >= 3 and not rol_snyata:
            rol_snyata = dict(ts=now.isoformat(), prichina=f'третье срабатывание за 24 ч ({schetchik})')
            sost_zapisat(c, kl_rol, rol_snyata)
            stroki.append(Stroka('снять Contributor у remlab-controller (третье срабатывание за 24 ч); погасить всё вычислительное; вернуть может только владелец', 'К2'))
        c.execute('COMMIT')
    except BaseException:
        c.execute('ROLLBACK')
        raise
    puls = dict(gpt_rezerv_zastryal=len(zast_), ogranichen=ogranichen, ts=now.isoformat(), rezhim=rezhim, azure_ok=azure_ok, porogi_sha=otpechatok(porogi), schetchik=schetchik,
                rol_snyata=bool(rol_snyata), chas=round(summa(c, now - timedelta(hours=1)), 4), sutki=round(summa(c, now - timedelta(days=1)), 4))
    if not azure_ok:
        prichina = prichina_ru(snimok.get('oshibka')) if snimok.get('oshibka') else ''
        stroki.append(Stroka('Azure не читается' + (f': {prichina}' if prichina else ''), 'К3'))
        if prichina:
            puls['prichina'] = prichina                      # бот показывает её в «Сторож» и «Состояние»
    elif vozvrat is not None:
        stroki.append(Stroka(f'Azure снова читается (не читался {vozvrat} мин)', 'К3'))
    if schetchik == 2 and novye:
        stroki.append(Stroka('счётчик 2 из 3 — осталась одна попытка'))
    zhurnal_dopisat(zhurnal_put, now, rezhim, stroki + tihie)
    with open(puls_put + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(puls, f, ensure_ascii=False)
    os.replace(puls_put + '.tmp', puls_put)
    return dict(puls, novye=novye, stroki=stroki, rol=rol_snyata, ne_chitaetsya_min=ne_min, tihie=tihie)


def zhurnal_dopisat(zhurnal_put, now, rezhim, stroki, prefiks=True):
    """Строки тревог в alerts.log (построчный JSON). Только имена ресурсов, числа и причины — ни ключей, ни тел ответов Azure."""
    if stroki:
        with open(zhurnal_put, 'a', encoding='utf-8') as f:
            for s in stroki:
                f.write(json.dumps(dict(ts=now.isoformat(), rezhim=rezhim, stroka=(PREFIKS.get(rezhim, '') if prefiks else '') + s),
                                   ensure_ascii=False) + '\n')


GPT_REZERVY = os.environ.get('GUARD_GPT_REZERVY') or '/home/pakar/remlab-logs/T-20261222-azure/gpt-rezervy.json'   # резервы ворот GPT (пишет gpt_vorota.py)
GPT_REZERV_MIN = 30                                   # открытый резерв ворот старше — запрос завис или не закрыт: ❗ (r5, ❓85, 26.12; деньги держатся, пока резерв не закрыт)


def zastryavshie_rezervy(put, now, minut=GPT_REZERV_MIN):
    """Открытые резервы ворот GPT старше `minut` минут: [(номер, возраст мин, сумма)]. Нет файла — пусто; испорченный файл — одна запись «!файл» (молчать нельзя)."""
    try:
        d = json.load(open(put, encoding='utf-8'))
        if not isinstance(d, dict) or any(not isinstance(v, dict) for v in d.values()):
            raise ValueError
        out = []
        for k, v in d.items():
            if v.get('status') == 'otkryt':
                v_min = int((now - utc(v['ts'])).total_seconds() // 60)
                if v_min >= minut:
                    out.append((str(k), v_min, float(v.get('summa', 0))))
        return sorted(out)
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError):
        return [('!файл', 0, 0.0)]


K3_GPT_MIN = 10                                       # лимит GPT не работает при работающем GPT — в чат с 10-й минуты (деньги по токенам растут быстро)
K3_MIN = 30                                           # «защита не работает» (К3) идёт в чат с 30-й минуты; отозванный ключ и снятые права — сразу
SBOJ_VREMENNYJ = ('нет связи', 'временно не отвечает')   # слова prichina_ru для сбоев, которые проходят сами

K1_PODTV_MIN = 15                                     # «выключил» не подтверждено чтением Azure за столько минут — К4 «не подтвердилось» вместо К1
K2_PODTV_MIN = 30                                     # «остановил всё» — машин может быть много, удаление дольше
VSE_VYCHISL = 'все вычислительные'
VSE_KLYUCH = '__vse__'                                # «остановить всё и снять право» (денежный предел, третье срабатывание): К2 после подтверждения
_NAMERENIE_K1 = re.compile(r'^(?:освободить виновника|освободить|остановить приложение|остановить|закрыть доступ|выключить|удалить): (.+?) — ')
_GPT_K1 = re.compile(r'^❗ GPT: .* развёртывания учётки (\S+?);')


def kluch_podtverzhdeniya(s):
    """К какому ресурсу относится строка-намерение: имя ресурса (последний отрезок id), VSE_VYCHISL, VSE_KLYUCH; None — не наша строка."""
    k = getattr(s, 'k', None)
    if k == 'К2' and str(s).startswith('снять Contributor у remlab-controller'):
        return VSE_KLYUCH
    if k != 'К1':
        return None
    m = _NAMERENIE_K1.match(s) or _GPT_K1.match(s)
    return m.group(1).rsplit('/', 1)[-1] if m else None


def k1_podtverzhdenie(c, now, namereniya, deistviya, snimok, vychisl, gas_pusto, rol_sdelano):
    """К1/К2 — только по подтверждённому результату (совет 25.12, шаг 1; разбор Astra: «выключил» нельзя писать до исполнения).
    Строка-намерение К1/К2 (боевой режим) в чат НЕ идёт: она ждёт в `k1_zhdet` (в журнал alerts.log её уже записал tik). Каждый проход, пока Azure читается:
      • ресурса нет или он не работает/не активен в СВЕЖЕМ снимке (проход позже того, где решили) — Azure подтвердил: строка уходит в чат с меткой К1;
      • «все вычислительные» — когда очередь `gas` пуста; К2 «остановил всё и снял право» — когда очередь пуста и роль снята;
      • не подтвердилось за K1_PODTV_MIN (K2_PODTV_MIN) минут — К4 «не удалось …: Azure не подтвердил», запись снимается (К4 «не удалось» из исполнителя запись не снимает:
        повтор через минуту может получиться — тогда придёт К1; если за это время К4 уже было — второй раз о том же не пишем).
    Чтение Azure не удалось — ничего не подтверждаем и не отменяем (пустой снимок не значит «выключено»). Возвращает (строки для чата без намерений, подтверждённые К1/К2, К4)."""
    zhdet = sost(c, 'k1_zhdet', {})
    ostalnye, podtv, nepodtv = [], [], []
    for s in namereniya:
        key = kluch_podtverzhdeniya(s)
        if key is None:
            ostalnye.append(s)
            continue
        z = zhdet.setdefault(key, dict(ts=now.isoformat(), k=getattr(s, 'k', 'К1'), stroki=[], neudacha=False))
        if str(s) not in z['stroki']:
            z['stroki'].append(str(s))
    for d in deistviya:                                    # исполнитель сказал «не удалось»/«не гаснет» — К4 уже в чате; ждём дальше, но второй раз не пишем
        m = re.match(r'❗ не удалось (.+?):', d) or re.match(r'❗ не гаснет после [0-9]+ попыток: (.+)$', d)
        if m and m.group(1) in zhdet:
            zhdet[m.group(1)]['neudacha'] = True
    if snimok.get('azure_ok'):
        res = {r_['id'].rsplit('/', 1)[-1].lower(): r_ for r_ in snimok.get('resursy', [])}
        for key in list(zhdet):
            z = zhdet[key]
            if utc(z['ts']) >= now:
                continue                                   # решение принято в этом проходе: снимок был до действия
            if key == VSE_KLYUCH:
                gotovo = gas_pusto and rol_sdelano
            elif key == VSE_VYCHISL:
                gotovo = gas_pusto
            else:
                r_ = res.get(key.lower())
                gotovo = r_ is None or (not r_.get('rabotaet') if r_['tip'] in vychisl else not r_.get('aktivno'))
            if gotovo:
                podtv += [Stroka(t, z['k']) for t in z['stroki']]
                del zhdet[key]
            elif (now - utc(z['ts'])).total_seconds() >= 60 * (K2_PODTV_MIN if key == VSE_KLYUCH else K1_PODTV_MIN):
                if not z['neudacha']:
                    imya = 'всё вычислительное' if key == VSE_KLYUCH else VSE_VYCHISL if key == VSE_VYCHISL else key
                    nepodtv.append(Stroka(f"❗ не удалось {imya}: Azure не подтвердил остановку за {K2_PODTV_MIN if key == VSE_KLYUCH else K1_PODTV_MIN} мин", 'К4'))
                del zhdet[key]
    sost_zapisat(c, 'k1_zhdet', zhdet)
    return ostalnye, podtv, nepodtv


def dlya_chata(stroki, ne_chitaetsya_min, rezhim='boevoj'):
    """Что из строк тика уходит владельцу в чат — только критичное (владелец 25.12, TG 5575/5580; совет, шаг 2): строка с меткой К1…К4 (сделал / не смог).
    В режиме чтения «сделал бы» ничего не сделано — идёт только К3 (защита не работает: Azure не читается, потолки не считаются) — иначе тишина
    при мёртвой защите выглядела бы как «всё хорошо». К3 «Azure не читается» из-за сбоя, который проходит сам, — с 30-й минуты; отозванный ключ — сразу.
    Остальное (без метки, «счётчик 2 из 3», короткий сбой, «снова читается» после него) — в журнал alerts.log: туда пишет tik до этого фильтра."""
    out = []
    for s in stroki:
        k = getattr(s, 'k', None)
        if not k:
            continue
        if k not in ('К3', 'К5', 'К6') and rezhim != 'boevoj':
            continue
        if (s.startswith('Azure не читается') and (ne_chitaetsya_min is None or ne_chitaetsya_min < K3_MIN)
                and any(m in s for m in SBOJ_VREMENNYJ)):
            continue                                         # короткий сбой сети или сервера Azure — в журнал; отозванный ключ и снятые права — сразу
        m = re.fullmatch(r'Azure снова читается \(не читался ([0-9]+) мин\)', s)
        if m and int(m.group(1)) < K3_MIN:
            continue
        out.append(s)
    return out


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


def outbox_zhdet_min(papka, fajl_sostoyaniya, now):
    """Сколько минут самая старая тревога из outbox лежит недоставленной (бот помнит доставленные в bot-state.json; сторож — тот же пользователь и читает его).
    Нет папки или тревог — None (нечего проверять); состояние нечитаемо — недоставленными считаются все (страж К6 скажет, если затянется)."""
    try:
        imena = sorted(f for f in os.listdir(papka or '') if re.fullmatch(r'[0-9]{8}T[0-9]{6}-[0-9]{2}\.json', f))
    except OSError:
        return None
    if not imena:
        return None
    try:
        with open(fajl_sostoyaniya, encoding='utf-8') as f:
            poslano = set(json.load(f).get('outbox_poslano') or [])
    except (OSError, ValueError, AttributeError):
        poslano = set()
    for f in imena:
        if f not in poslano:
            return max(0, int((now - datetime.strptime(f[:15], '%Y%m%dT%H%M%S').replace(tzinfo=timezone.utc)).total_seconds() // 60))
    return None


def puls_dopolnit(puls_put, **polya):
    """Добавить поля в уже записанный пульс (читается всем; страж К6 берёт отсюда «тревога не дошла»). Не вышло — молча: пульс важнее."""
    try:
        with open(puls_put, encoding='utf-8') as f:
            d = json.load(f)
        d.update(polya)
        with open(puls_put + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(puls_put + '.tmp', puls_put)
    except (OSError, ValueError, AttributeError):
        pass


POROGI_ETC = '/etc/remlab-guard.d/porogi.json'          # путь порогов у всех читателей (сторож, контроллер, ворота GPT, сводка) — на машине это ССЫЛКА
POROGI_CEL = '/etc/remlab-guard-porogi/porogi.json'     # куда она ведёт: там пишет бот (ReadWritePaths юнита) — единственное место правки порогов
POROGI_POVTOR_S = 6 * 3600                              # пока ссылка не цела — напоминать раз в 6 часов


def porogi_ssylka_ne_cela(put, cel=None):
    """Z181 (директор 28.12): `sed -i` по ссылке порогов превращает её в обычный файл — бот пишет в одну копию, сторож и контроллер читают другую
    («из 30» при 100, cpu 600 против 800). None — всё как задумано (put — символическая ссылка на cel); иначе причина текстом."""
    cel = cel or POROGI_CEL
    if not os.path.lexists(put):
        return 'файла нет'
    if not os.path.islink(put):
        return 'это обычный файл, а не ссылка (его могли переписать командой sed -i)'
    if os.path.realpath(put) != os.path.realpath(cel):
        return f'ссылка ведёт не туда: {os.path.realpath(put)}'
    return None


def ssylka_porogov_stroki(c, now, put):
    """К3 «защита не та, что задумана»: ссылка порогов не цела → одна ❗-строка (потом раз в 6 ч), когда починят — одно «снова ссылка». Проверяется ТОЛЬКО боевой
    путь POROGI_ETC (пробы и тесты читают другие файлы). Состояние — ключ `porogi_ssylka_ts` (когда сказали последний раз)."""
    if os.path.abspath(put) != POROGI_ETC:
        return []
    prichina = porogi_ssylka_ne_cela(put)
    skazano = sost(c, 'porogi_ssylka_ts')
    if prichina:
        if skazano and (now - utc(skazano)).total_seconds() < POROGI_POVTOR_S:
            return []
        sost_zapisat(c, 'porogi_ssylka_ts', now.isoformat())
        return [Stroka(f'❗ файл порогов {put}: {prichina}; должна быть ссылка на {POROGI_CEL}, пороги правятся ТОЛЬКО там или кнопкой в боте '
                       f'(иначе сторож, контроллер и бот видят разные числа)', 'К3')]
    if skazano:
        sost_zapisat(c, 'porogi_ssylka_ts', None)
        return [Stroka(f'файл порогов {put} снова ссылка на {POROGI_CEL}', 'К3')]
    return []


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


SVERKA_CHAS_UTC = 12            # сверка идёт после 12:00 UTC: счёт Azure за день дописывается к утру
SVERKA_DNEJ_NAZAD = 2           # сверяем день «позавчера» (UTC): вчерашний в счёте ещё неполный, ложная тревога «наш расчёт выше»
SVERKA_POROG = 0.10             # расхождение больше 10 % — К3 владельцу (слово владельца 25.12, ❓132)
SVERKA_MIN_USD = 0.10           # и больше этой суммы: на копейках проценты — шум (при суточной сумме около 3 долл. 10 % — это 0,30)
SVERKA_POVTOR_S = 1800          # Azure не прочитался — повтор не чаще раза в 30 минут


def sverka_sutok(c, AZ, az, oblast, uch, now, kurs_fn, ceny_gpt):
    """Раз в сутки сверяет расход GPT: наш расчёт (метрики Azure Monitor × цены сторожа) со счётом Azure за закрытый день (слово владельца 25.12, TG 5660:
    «мы должны сами уметь считать расход»). Возвращает (строки в журнал «История» — с цифрами, строки владельцу — К3 БЕЗ денег: бот ничего не считает, TG 5578).
    Сошлось (разница ≤ 10 % или ≤ 0,10 долл.) — только «История». Не сошлось — К3 «защита не работает»: потолок GPT считается неверно. Азур не прочитался — «История»,
    повтор через 30 минут. День один раз за сутки: после результата до следующей даты не читаем."""
    if now.hour < SVERKA_CHAS_UTC or not uch:
        return [], []
    den = (now - timedelta(days=SVERKA_DNEJ_NAZAD)).date()
    sv = sost(c, 'sverka_gpt', {})
    if sv.get('den') == den.isoformat():
        return [], []
    if sv.get('popytka_ts') and (now - utc(sv['popytka_ts'])).total_seconds() < SVERKA_POVTOR_S:
        return [], []
    sv['popytka_ts'] = now.isoformat()
    sost_zapisat(c, 'sverka_gpt', sv)
    ot = datetime(den.year, den.month, den.day, tzinfo=timezone.utc)
    try:
        nash, _, _ = AZ.raskhod_gpt_okno(az, uch, ot, ot + timedelta(days=1), 'PT1H', ceny_gpt)
        schet = AZ.schet_gpt_za_den(az, oblast, den, kurs_fn())
    except AZ.Oshibka as e:
        return [Stroka(f'сверка GPT за {den.isoformat()} не удалась: {e}; повтор через 30 минут')], []
    razn = abs(nash - schet)
    otn = razn / max(schet, 1e-9)                       # в долях счёта: счёт Azure — настоящие деньги, наш расчёт сверяем с ним
    ne_soshlos = razn > SVERKA_MIN_USD and otn > SVERKA_POROG
    sost_zapisat(c, 'sverka_gpt', dict(den=den.isoformat(), nash=round(nash, 4), schet=round(schet, 4), ne_soshlos=ne_soshlos, ts=now.isoformat()))
    zh = Stroka(f'сверка GPT за {den.isoformat()}: расчёт сторожа {nash:.2f} долл., счёт Azure {schet:.2f} долл. — '
                f'{"НЕ СХОДИТСЯ" if ne_soshlos else "сходится"} (разница {otn * 100:.0f} %, предел {SVERKA_POROG * 100:.0f} %)')
    if not ne_soshlos:
        return [zh], []
    return [zh], [Stroka(f'Защита не работает: расчёт расхода GPT не сходится со счётом Azure за {den.strftime("%d.%m")} — потолок GPT может быть неточным', 'К3')]


def uzkie_ostanovki(c, x, now, snimok, porogi, isp):
    """Z182-n3. Узкий боевой режим (`boevoj_ostanovka` в файле порогов при режиме chitat): сторож останавливает ТОЛЬКО то, что владелец выключил кнопкой «⛔ Остановить сервис»
    (`servisy_vkl`): сервисы плана №4–12 (то же действие, что при потолке) и CPU-машину (освободить, не удалять). Видеокарты, GPT, лестница, роль контроллера — не здесь.
    Не гасит никогда: ресурс с меткой защиты (прод-сайт); CPU-машину, пока на ней идёт прогон (загрузка процессора за 20 минут ≥ порога простоя или метрик нет), — только после
    `cpu_vo_progon` (его ставит владелец кнопкой «Всё равно остановить»). Закреплённая Salad — не Azure, сюда не попадает. Возвращает (строки владельцу, прогон_ждёт: dict|None)."""
    stroki, zhdet, celi = [], None, []
    for r_, nm in servisy_vykl(snimok, porogi):
        if SERVISY_STOROZHA[nm]['glagol'] == 'не трогать, ❗':
            continue
        if zashchishchen(r_):
            continue                                                    # защищённое не гасим и в цели не берём (строка о защите — ниже, раз в 6 часов)
        celi.append(dict(id=r_['id']))
    zash = [r_ for r_, nm in servisy_vykl(snimok, porogi) if zashchishchen(r_)] + [r_ for r_ in snimok.get('resursy', []) if postoyannaya(r_) and r_.get('rabotaet') and zashchishchen(r_)
                                                                                    and not servis_vklyuchen(porogi, 'cpu')]
    zs = sost(c, 'uzkij_zashchita', {})
    for r_ in zash:
        if not zs.get(r_['id']) or (now - utc(zs[r_['id']])).total_seconds() >= UZKIJ_PREDUPR_S:
            zs[r_['id']] = now.isoformat()
            stroki.append(Stroka(f"⛔ {r_['id'].rsplit('/', 1)[-1]}: сервис выключен, но у ресурса метка защиты — не останавливаю никогда.", 'К3'))
    sost_zapisat(c, 'uzkij_zashchita', zs)
    gas = sost(c, 'gas_servisy_uzk', {})
    st_s, gas, snyato = isp.primenit_servisy(snimok, celi, now, gas)
    sost_zapisat(c, 'gas_servisy_uzk', gas)
    for sn_ in snyato:
        nm_ = sn_.get('nomer')
        imya_ = SERVISY_STOROZHA[nm_]['imya'] if nm_ in SERVISY_STOROZHA else str(sn_.get('tip'))
        ostanovka_zapisat(x.zhurnal, now, imya_, sn_['resurs'], sn_['chto'], 'выключатель владельца в боте')
        stroki.append(Stroka(f"⛔ Остановка по вашей кнопке: {imya_} — {sn_['resurs'].rsplit('/', 1)[-1]} ({sn_['chto']}). Данные и диски не удаляются.", 'К1'))
    stroki += [Stroka(s_, 'К4' if s_.startswith('❗ не удалось') or s_.startswith('❗ не гаснет') else None) for s_ in st_s if s_.startswith('❗')]
    if not servis_vklyuchen(porogi, 'cpu'):
        cs = sost(c, 'cpu_ost', {})
        for r_ in snimok.get('resursy', []):
            if not (postoyannaya(r_) and r_.get('rabotaet') and snimok.get('azure_ok')) or zashchishchen(r_):
                continue
            imya_ = r_['id'].rsplit('/', 1)[-1]
            cp = r_.get('cpu_pct')
            zanyata = cp is None or cp >= PROSTOJ_CPU                      # метрик нет — не знаем, что там: считаем занятой (безопаснее)
            g = cs.setdefault(r_['id'], {})
            if zanyata and not cpu_vo_progon(porogi):
                zhdet = dict(resurs=imya_, cpu_pct=cp)
                if not g.get('predupr') or (now - utc(g['predupr'])).total_seconds() >= UZKIJ_PREDUPR_S:
                    g['predupr'] = now.isoformat()
                    stroki.append(Stroka(f"❗ {imya_}: вы остановили CPU-машину, но на ней идёт прогон (процессор до {'?' if cp is None else f'{cp:.0f}'} % за 20 минут). "
                                         'Не останавливаю без вашего слова — в «⛔ Остановить сервис» есть кнопка «Всё равно остановить».', 'К3'))
                continue
            if g.get('popytok', 0) >= UZKIJ_MAKS_POPYTOK or (g.get('ts') and (now - utc(g['ts'])).total_seconds() < UZKIJ_PAUZA_S):
                continue
            g['popytok'] = g.get('popytok', 0) + 1
            g['ts'] = now.isoformat()
            try:
                kod = isp.ostanovit_cpu(r_)
            except Exception as e:  # noqa: BLE001 — запись не вышла: строка К4, повторим через 90 с (до трёх попыток)
                stroki.append(Stroka(f'❗ не удалось остановить {imya_}: {str(e)[:80]}', 'К4'))
                continue
            if kod in (200, 201, 202, 204, 404):
                ostanovka_zapisat(x.zhurnal, now, 'CPU-машина', r_['id'], 'освобождаю (deallocate)', 'выключатель владельца в боте' + (', вопреки прогону' if zanyata else ''))
                stroki.append(Stroka(f"⛔ Остановка по вашей кнопке: CPU-машина {imya_} освобождена (диск остаётся){' — вопреки идущему прогону, как вы разрешили' if zanyata else ''}.", 'К1'))
            else:
                stroki.append(Stroka(f'❗ не удалось остановить {imya_}: код {kod}', 'К4'))
        sost_zapisat(c, 'cpu_ost', {k_: v_ for k_, v_ in cs.items() if any(r2['id'] == k_ and r2.get('rabotaet') for r2 in snimok.get('resursy', []))})   # остановилась — запись снимается
    return stroki, zhdet


def azure_tik(c, x, now, http=None, kurs_fetch=None):
    """chitat/boevoj: свежее чтение Azure → тик → (боевой) действия. Возвращает (итог тика, строки действий). Ключ — из окружения службы."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import azure_storozh as AZ          # рядом, root: под `python3 -I` каталога скрипта в sys.path нет

    def _bez_seti(az_mod):              # поддельный Azure в тестах: курс ЕЦБ без сети, значит — запасной
        def f(url):
            raise az_mod.Oshibka('нет сети (тест)')
        return f
    rezhim = chitat_rezhim(x.rezhim_fajl)
    uzkij = rezhim == 'chitat' and boevoj_ostanovka(chitat(x.porogi))      # Z182-n3: «боевая остановка» флагом в файле порогов; клиенту Azure разрешена запись, но зовёт её только uzkie_ostanovki
    az, sub = None, None
    try:
        az, sub = AZ.iz_okruzheniya(os.environ, 'boevoj' if uzkij else rezhim, http)    # ключ — из окружения службы (EnvironmentFile), здесь его не называем
        snimok, videl = AZ.snimok(az, sub, x.grupa, now, sost(c, 'videl', {}))
    except AZ.Oshibka as e:
        snimok, videl = dict(azure_ok=False, oshibka=str(e)), sost(c, 'videl', {})
    if snimok.get('azure_ok'):
        sost_zapisat(c, 'videl', videl)
    ceny = chitat(x.ceny, {})
    if snimok.get('azure_ok'):                        # цены: файл — основа, живые Retail Prices дополняют (кэш на сутки)
        kesh = AZ.ceny_zhivye(http or AZ.http_urllib, snimok, sost(c, 'ceny_kesh'), now)
        sost_zapisat(c, 'ceny_kesh', kesh)
        zhivye = {k: v for k, v in kesh['ceny'].items() if f"{k.split('|')[0]}|{k.split('|')[-1]}" not in ceny}   # цена из файла «размер|вид» главнее живой любого региона
        ceny = dict(zhivye, **ceny)
        ceny['sboj'] = kesh.get('sboj') or {}             # не число: только метки провалов запроса цен, читает vremennyj_sboj_cen
    uch = [r_ for r_ in snimok.get('resursy', []) if r_['tip'] == 'openai'] if snimok.get('azure_ok') else []     # ВСЕ учётки OpenAI группы, не только с меткой: запрос мимо обёртки на немеченой учётке виден за 5 минут (круг 1 Astra, п. 3)
    if az and uch:
        kesh = AZ.schet_gpt_zhivoj(az, uch, sost(c, 'gpt_schet_kesh'), now, (ceny or {}).get('gpt_1m'))   # только чтение (метрики Azure Monitor); кэш 2 мин
        sost_zapisat(c, 'gpt_schet_kesh', kesh)
        snimok['gpt_schet'] = kesh['data']
        snimok['gpt_dollary'] = gpt_prirashchenie(c, kesh['data'], now)           # предохранитель «час/сутки» видит и токены GPT
    porogi_ = chitat(x.porogi)

    def kurs_zhivoj():                                    # курс в файле порогов — запасной; живой — ЕЦБ раз в сутки (общий кэш с ботом)
        svoj = porogi_.get('kurs_gbp') if isinstance(porogi_, dict) else None
        return AZ.kurs_gbp_zhivoj(os.path.join(os.path.dirname(os.path.abspath(x.baza)), 'kurs-ecb.json'), now, svoj,
                                  kurs_fetch or (AZ.tekst_urllib if http is None else _bez_seti(AZ)))['kurs']
    if snimok.get('azure_ok') and az and any(r_.get('nomer') in SERVISY_STOROZHA and r_['tip'] in SERVISY_STOROZHA[r_['nomer']]['tipy'] for r_ in snimok.get('resursy', [])):
        kesh = AZ.schet_servisov_zhivoj(az, f'/subscriptions/{sub}/resourceGroups/{x.grupa}', sost(c, 'servisy_schet_kesh'), now,
                                        kurs_zhivoj(), shum=SHUM)                                                   # только чтение (Cost Management); кэш 15 мин; пауза после сбоя — с разбросом
        sost_zapisat(c, 'servisy_schet_kesh', kesh)
        snimok['servisy_schet'] = kesh['data']
    sv_zhurnal, sv_chat = [], []
    if az and uch:                                            # суточная сверка расхода GPT со счётом Azure (свой учёт, слово владельца 25.12)
        sv_zhurnal, sv_chat = sverka_sutok(c, AZ, az, f'/subscriptions/{sub}/resourceGroups/{x.grupa}', uch, now, kurs_zhivoj, (ceny or {}).get('gpt_1m'))
    sv_chat = list(sv_chat) + ssylka_porogov_stroki(c, now, x.porogi)     # Z181: ссылка порогов не цела — ❗ в чат (К3) и в alerts.log
    zakazy_ = chitat(x.zakazy)
    if x.zakazy:                                            # файл заказов подключён, а не читается — защита «не из заказов контроллера» не работает: К3 (шаг 10 совета)
        snimok['zakazy_schet'] = dict(ok=isinstance(zakazy_, dict) and zakazy_zhiv(zakazy_, now),
                                      oshibka='файл заказов не читается или не обновляется; защита «ресурс не из заказов контроллера» не работает')
    r = tik(c, now, snimok, ceny, porogi_, zakazy_, x.puls, x.zhurnal, rezhim)
    deistviya = []
    gas_pusto, rol_ok = False, False
    if rezhim == 'boevoj':
        isp = AZ.Ispolnitel(az, sub, x.grupa, AZ.kontroller_id(x.kontroller_fajl)) if az else None
        if isp:
            deistviya, gas, sdelano = isp.primenit(snimok, r['novye'], r['rol'], now, sost(c, 'gas', {}), sost(c, 'rol_sdelano', False))
            sost_zapisat(c, 'gas', gas)
            sost_zapisat(c, 'rol_sdelano', sdelano)
            gas_pusto, rol_ok = not gas, bool(sdelano)
            ss_ = snimok.get('servisy_schet')
            vykl_ = [dict(id=r_['id']) for r_, nm in servisy_vykl(snimok, porogi_) if SERVISY_STOROZHA[nm]['glagol'] != 'не трогать, ❗']   # выключены владельцем — счёт не нужен
            if (ss_ or {}).get('ok') or (ss_ is None and sost(c, 'gas_servisy', {})) or vykl_:    # потолки сервисов: только по свежему чтению расхода (сбой чтения — очередь стоит как есть);
                # сервисов с меткой в группе уже нет (всё удалено) — очередь разбираем: «остановлено», запись снимается. Key Vault — лишь ❗ (его пишет лестница)
                celi = [dict(id=r_['id']) for r_, nm, _, _ in servisy_nad_potolkom(snimok, porogi_) if SERVISY_STOROZHA[nm]['glagol'] != 'не трогать, ❗'] + vykl_
                if not (ss_ or {}).get('ok'):                                  # счёт не читается: очередь по потолкам стоит как есть — её цели не теряем
                    celi += [dict(id=i_) for i_ in sost(c, 'gas_servisy', {}) if i_ not in {x_['id'] for x_ in celi}]
                st_s, gas_s, snyato = isp.primenit_servisy(snimok, celi, now, sost(c, 'gas_servisy', {}))
                sost_zapisat(c, 'gas_servisy', gas_s)
                if snyato:
                    sost_zapisat(c, 'servisy_snyato', (sost(c, 'servisy_snyato', []) + snyato)[-200:])
                deistviya = deistviya + st_s
            zhurnal_dopisat(x.zhurnal, now, rezhim, deistviya)
    uzkie, progon_zhdet = [], None
    if uzkij and az and snimok.get('azure_ok'):
        isp = AZ.Ispolnitel(az, sub, x.grupa, AZ.kontroller_id(x.kontroller_fajl))
        uzkie, progon_zhdet = uzkie_ostanovki(c, x, now, snimok, porogi_, isp)
        if uzkie:
            zhurnal_dopisat(x.zhurnal, now, 'boevoj', [str(s_) for s_ in uzkie], prefiks=False)
    deistviya = [metka_deistviya(d) for d in deistviya]
    stroki_tika, podtv, nepodtv = r['stroki'], [], []
    if rezhim == 'boevoj':                                 # К1/К2 — только по подтверждённому чтением Azure результату (совет 25.12, шаг 1)
        stroki_tika, podtv, nepodtv = k1_podtverzhdenie(c, now, r['stroki'], deistviya, snimok, AZ.VYCHISLITELNYE, gas_pusto, rol_ok)
    neudachi = [d for d in deistviya if d.startswith('❗ не удалось ')]
    namereniya = [x for x in stroki_tika if not any(f"{d[len('❗ не удалось '):].split(':', 1)[0]}" in x for d in neudachi)]   # хотел, но не смог (К4) — «выключил» не пишем
    if nepodtv or sv_zhurnal or sv_chat:
        zhurnal_dopisat(x.zhurnal, now, rezhim, nepodtv + sv_zhurnal + sv_chat)
    vse = dlya_chata(namereniya + deistviya + podtv + nepodtv + sv_chat, r.get('ne_chitaetsya_min'), rezhim)   # владельцу — только проблема (владелец 25.12, TG 5575): остальное — в журнал
    if any(s.startswith('Azure не читается') for s in vse):
        posl = sost(c, 'outbox_azure_ts')
        if posl and (now - utc(posl)).total_seconds() < 1800:
            vse = [s for s in vse if not s.startswith('Azure не читается')]
        else:
            sost_zapisat(c, 'outbox_azure_ts', now.isoformat())
    vse = [Stroka(('' if s.k == 'К5' else PREFIKS.get(rezhim, '')) + s, s.k) for s in vse] + [s_ for s_ in uzkie if s_.k]      # остановки по кнопке — без «[чтение: сделал бы]»: они настоящие
    outbox_dopisat(x.outbox, now, vse)
    puls_dopolnit(x.puls, ostanovki='boevye' if uzkij else 'net', progon_zhdet=progon_zhdet)
    puls_dopolnit(x.puls, outbox_zhdet_min=outbox_zhdet_min(x.outbox, os.path.join(os.path.dirname(os.path.abspath(x.baza)), 'bot-state.json'), now))
    return dict(r, deistviya=deistviya, rezhim=rezhim)


def main(argv=None, http=None, kurs_fetch=None):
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
    sub.add_parser('ochistit-ochered', help='перед боевым режимом: сбросить очередь «гасить» (gas, gas_servisy) от прежних срабатываний; печатает, что в ней было')
    sub.add_parser('vernut-servisy', help='после потолка сервиса: печатает, что сторож закрыл, выключил или удалил, и как вернуть; список обнуляет')
    a = sub.add_parser('vernut-gpt', help='после снятия GPT по потолку: печатает, что вернуть, и ставит паузу суточного порога')
    a.add_argument('--do', help='до какого времени не срабатывать по СУТОЧНОМУ порогу (ISO, UTC); по умолчанию — до начала суток через одни после сегодняшних')
    x = ap.parse_args(argv)
    if getattr(x, 'cmd', None) == 'tik' and not x.zakazy:                      # путь к файлу заказов можно дать и переменной юнита (drop-in `Environment=`), не трогая ExecStart
        x.zakazy = os.environ.get('REMLAB_ZAKAZY') or None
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
            sost_zapisat(c, 'rol_snyata_ch', None)
            sost_zapisat(c, 'schetchik_sbros', now.isoformat())
            sost_zapisat(c, 'rol_sdelano', False)
            return 0
        if x.cmd == 'ochistit-ochered':
            # Очередь гашения живёт, пока ресурс активен, и повторяет действие, даже когда причины уже нет (25.12: хвост ночной пробы по GPT — после возврата развёртываний
            # боевой режим снял бы их снова). Чистим явно, перед включением боевого режима.
            bylo = dict(gas=sost(c, 'gas', {}), gas_servisy=sost(c, 'gas_servisy', {}))
            sost_zapisat(c, 'gas', {})
            sost_zapisat(c, 'gas_servisy', {})
            print(json.dumps(dict(bylo=sorted(bylo['gas'].keys()) + sorted(bylo['gas_servisy'].keys())), ensure_ascii=False))
            return 0
        if x.cmd == 'vernut-servisy':
            snyato = sost(c, 'servisy_snyato', [])
            sost_zapisat(c, 'servisy_snyato', [])
            print(json.dumps(dict(snyato=snyato, kak_vernut=(
                'закрытое хранилище: портал → хранилище → «Сеть» (публичный доступ) и «Конфигурация» (ключи доступа) → включить; остановленную базу — «Запустить»; '
                'удалённое пересоздайте листом vklyuchenie-12.py sozdat <сервис> --da (параметры — в списке «snyato»). Месячный потолок паузой не снимается: пока расход сервиса '
                'за месяц ≥ потолка, сторож закроет, остановит или удалит снова — сначала поднимите потолок сервиса в файле порогов (бот, экран «Пороги денег»).')), ensure_ascii=False))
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
            r = azure_tik(c, x, now, http, kurs_fetch)
        else:
            snimok = chitat(x.snimok, dict(azure_ok=False))
            r = tik(c, now, snimok, chitat(x.ceny, {}), porogi, chitat(x.zakazy), x.puls, x.zhurnal)
        print(json.dumps(r, ensure_ascii=False))
        return 0


if __name__ == '__main__':
    sys.exit(main())
