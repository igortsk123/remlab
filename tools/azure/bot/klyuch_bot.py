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
     первой записи в Azure (папка ключа, контроллер, роли ключа — прямые, одна подписка, без прав в каталоге; роли читаются на
     подписке, а нет там права чтения — по каждой видимой группе подписки, `roli_vhoda`); новая роль и её условие перечитываются
     свежим входом ДО снятия широких; сбой посреди — честный ответ, что уже изменено, по журналу записей (Codex r3, r4, 22.12);
     обрыв процесса посреди — стадия в bot-state.json, после перезапуска бот доудаляет сообщение и говорит, что было сделано;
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
import copy
import json
import math
import os
import re
import secrets
import stat
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import date, datetime, timedelta, timezone

_ZDES = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ZDES)
if not os.path.exists(os.path.join(_ZDES, 'remlab_guard.py')):  # в /opt/remlab-guard — рядом; в репозитории — tools/azure/storozh
    sys.path.insert(1, os.path.join(os.path.dirname(_ZDES), 'storozh'))
if not os.path.exists(os.path.join(_ZDES, 'porogi.py')):  # пороги: рядом в /opt/remlab-guard; в репозитории — tools/azure/kontroller
    sys.path.insert(2, os.path.join(os.path.dirname(_ZDES), 'kontroller'))
import chto_zapushcheno as CZ  # noqa: E402 — рядом в /opt/remlab-guard
import porogi as P  # noqa: E402 — коридор и отпечаток порогов: один источник с контроллером
import remlab_guard as RG  # noqa: E402 — права роли сторожа: один источник со сторожем (директор 22.12, ❓10)
import azure_storozh as AZ  # noqa: E402 — расчёт GPT по токенам: один источник цен и ступени со сторожем
import servisy_ekran as SE  # noqa: E402 — тексты и кнопки экрана «Сервисы» (схема d1 § 4а)
import trevogi_ekran as TE  # noqa: E402 — тревоги и экран «🔔 Тревоги» (схема d1 § 6)
import snimok_raskhoda as SR  # noqa: E402 — Z182: снимок расхода раз в час (его пишет сторож-читатель, бот только читает файл)
import statistika_ekran as ST  # noqa: E402 — Z182: экран «📊 Статистика» из снимка

VLADELEC = 95903801
KNOPKA = '🔑 Вставить данные Azure'
KNOPKA_STARAYA = '🔑 Ключ Azure'  # надпись прежней клавиатуры у владельца в чате — ещё понимаем
KNOPKA_STATUS = '📊 Состояние'
KNOPKA_STOP = '⛔ Остановить всё'
KNOPKA_POMOSHCH = 'ℹ️ Помощь'
PULS_FILE = os.environ.get('GUARD_PULS', '/var/lib/remlab-guard/puls.json')          # пульс сторожа (его пишет remlab_guard.py --puls)
# файл порогов: общий со сторожем и контроллером (оба только читают); пишет ТОЛЬКО бот по кнопке «✅ Подтвердить» владельца — поэтому папка
# `/etc/remlab-guard-porogi` принадлежит remlab-guard (755, файл 644): директор, рабочие и контроллер его не меняют (владелец TG 4440)
POROGI_FILE = os.environ.get('GUARD_POROGI', '/etc/remlab-guard-porogi/porogi.json')
POROGI_ZHURNAL = os.environ.get('GUARD_POROGI_LOG', '/var/lib/remlab-guard/porogi-pravki.log')  # кто что менял: «было → стало» (JSON по строке)
OUTBOX = os.environ.get('GUARD_OUTBOX', '/var/log/remlab-guard/outbox')               # тревоги сторожа владельцу: по файлу JSON {ts, tekst}
MASTER_ZHIVET_S = 900     # мастер ввода данных: 15 минут молчания — начать заново
STOP_ZHIVET_S = 300       # подтверждение «Остановить всё» действует 5 минут и один раз
POROG_ZHIVET_S = 120      # подтверждение смены порога — 2 минуты и один раз (владелец, d1 ❓1)
POROG_VVOD_S = 300        # после кнопки порога ждём число 5 минут
POROG_PRAVOK_V_SUTKI = 5  # план azure-01 §3а: не больше 5 правок порогов в сутки
POROG_ZADERZHKA_S = 900   # ослабление порога (больше трат) применяется через 15 минут после «✅ Подтвердить»; ужесточение — сразу (план §3а, директор 24.12)
# пороги, у которых БОЛЬШЕ = строже (запас, доля на запаздывание счёта, сколько дней кредита должно хватать); у остальных больше = больше трат/свободы
STROGIE_KOGDA_BOLSHE = frozenset({'rezerv', 'zapazdyvanie_dolya', 'balans_blok_dnej', 'balans_avariya_dnej', 'srok_stop_dnej'})
TOKEN_FILE = os.environ.get('GUARD_BOT_TOKEN', '/etc/remlab-guard/bot.token')
KLYUCH_FILE = os.environ.get('GUARD_ENV', '/etc/remlab-guard/guard.env')
STATE_DIR = os.environ.get('GUARD_STATE', '/var/lib/remlab-guard')
GRUPPY = [g for g in os.environ.get('GUARD_GROUPS', 'RemLab').split(',') if g]
# id входа remlab-controller — ЗАКРЕПЛЁН в файле root (Codex r3: не по имени в Graph и не «единственный Contributor»); папка и файл — root, запись только у root
KONTROLLER_FILE = os.environ.get('GUARD_KONTROLLER', '/etc/remlab-guard.d/kontroller.conf')
KORNEVOJ_UID = 0
DOLGO_S, SHAG_S = 600, 10  # роли расходятся по Azure: ждём до 10 мин, проба раз в 10 с, каждый раз свежим входом (новый токен)
OBYCHNYJ_UCHASTNIK = 'b79fbf4d-3ef9-4689-8143-76b194e85509'  # wids «участник каталога» — не роль администратора
VERNUT = ('Azure portal → Resource groups → RemLab → Access control (IAM) → Add → Add role assignment → '
          '{rol} → Members: remlab-guard → Review + assign')
IMYA_UZKOGO = 'remlab-guard-auto'
SROK_DNEJ = 365
NAPOMNIT_ZA = 14                       # К5: ключ сторожа — напоминание за 14 дней и раньше, раз в сутки (совет 25.12; прежние 30 — шум)
ZHURNAL_TREVOG_BAJT = 512 * 1024  # сколько хвоста журнала тревог читает экран «за 7 дней»

ARM = 'https://management.azure.com'
GRAPH = 'https://graph.microsoft.com/v1.0'
LOGIN = 'https://login.microsoftonline.com'
COST_READER = '72fafb9e-0641-4937-9268-a91bfd8191a3'  # встроенная роль Cost Management Reader
READER = 'acdd72a7-3385-48ef-bd42-f6fdba7d9c94'  # встроенная роль Reader — только чтение, для «Что запущено» по всей подписке
KNOPKA_ZAPUSHCHENO = '🟢 Что запущено'
KNOPKA_STORAZH = '🛡 Сторож'
KNOPKA_TREVOGI = '🔔 Тревоги'
KNOPKA_POROGI = '💰 Пороги денег'    # то же слово в меню, на карточке GPT и в схеме d1 § 5
KNOPKA_PROVERKA = '🔍 Проверить ключ'
KNOPKA_SERVISY = '🧾 Сервисы'
KNOPKA_STATISTIKA = '📊 Статистика'   # Z182 (владелец, тема №6, 28.12): сервисы сегодня/вчера/7 дней, расчётный расход, «по состоянию на ЧЧ:ММ»; только файл снимка
KNOPKA_STUPEN = '📈 Ступень Microsoft'   # прежняя «Статистика» (Z172, TG 7399): порог «1,3 долл. в день» по видам сервисов — теперь внутри «Ещё»
KNOPKA_STOP_SERVISA = '⛔ Остановить сервис'   # Z182: выбрать сервис и остановить его; «Остановить всё» — красной кнопкой внутри
KNOPKA_ESCHE = '⋯ Ещё'   # ключ, сторож, тревоги, проверка ключа, ступень Microsoft, помощь
SNIMOK_FAJL = SR.SNIMOK_FAJL
SALAD_FAJL_NAME = 'salad-clore.json'   # Z163-n1: итог счётчика и ворот Salad/Clore (раз в 10 минут); копия лежит рядом с den_servis.json (STUPEN_PAPKA), её кладёт remlab-dannye-bota
SALAD_POVTOR_S = 2 * 3600            # одно и то же ❗ про Salad — не чаще раза в 2 часа; прошло в норму — сбрасывается
ZHURNAL_RASHODA = os.environ.get('GUARD_ZHURNAL_RASHODA', '/home/pakar/remlab-logs/T-20261222-azure/rashod-azure.tsv')   # GPT за сегодня — точно по нашим вызовам
STUPEN_PAPKA = os.environ.get('REMLAB_STUPEN_DIR') or os.path.expanduser('~/.local/state/remlab-stupen')   # den_servis.json — расход по дням и сервисам (только чтение)
ZAPUSHCHENO_KESH_S = 300
ZAPUSHCHENO_KESH_FAJL = os.path.join(STATE_DIR, 'zapushcheno-kesh.json')   # последнее удачное чтение расхода за сегодня (если Azure ответит 429)   # экран «Что запущено» и его «Подробнее» — из одного чтения, не чаще раза в 5 минут (Cost Management ограничивает частоту)
SERVISY_KESH_S = 900  # счёт Azure по сервисам — не чаще раза в 15 минут (схема d1): Cost Management ограничивает частоту, а данные и так опаздывают
KOMANDY = ('/servisy', KNOPKA_SERVISY, '/statistika', KNOPKA_STATISTIKA, '/stupen', KNOPKA_STUPEN, '/ostanovit', KNOPKA_STOP_SERVISA, '/esche', KNOPKA_ESCHE, '/start', '/menu', '/klyuch', KNOPKA, KNOPKA_STARAYA, '/zapushcheno', KNOPKA_ZAPUSHCHENO, '/status', KNOPKA_STATUS,
           '/stop', KNOPKA_STOP, '/help', KNOPKA_POMOSHCH, '/cancel', '/storozh', KNOPKA_STORAZH, '/trevogi', KNOPKA_TREVOGI,
           '/porogi', KNOPKA_POROGI, '/proverka', KNOPKA_PROVERKA)
# журнал тревог сторожа (построчный JSON {ts, rezhim, stroka}): после установки боевого кода — /var/log/remlab-guard (755/644), в пробе — папка состояния
PRIVET_TEKST = ('Сторож Azure\n'
                'Здесь вы отдаёте сторожу ключ от Azure, смотрите, что запущено и сколько потрачено, и можете всё остановить одной кнопкой. '
                'Все сообщения с ключом я сразу удаляю из чата.\n\nВыберите кнопку:')
CENY_FAJL = '/etc/remlab-guard.d/ceny.json'  # цены сторожа (ключ gpt_1m); нет файла — цены по умолчанию из azure_storozh
ZHIVYE_KESH_S = 60  # список ресурсов, провайдеры, токены GPT — читаются дёшево, но не на каждое нажатие подряд
ZHURNAL_TREVOG = [os.environ.get('GUARD_ALERTS', '/var/log/remlab-guard/alerts.log'), '/var/lib/remlab-guard/alerts.log']
try:
    from zoneinfo import ZoneInfo
    _LONDON = ZoneInfo('Europe/London')
except Exception:  # noqa: BLE001 — нет базы часовых поясов: время в тревогах покажем по UTC
    _LONDON = None
REZHIMY = {'proba': 'пробный — только записывает, что сделал бы',
           'chitat': 'чтение — смотрит Azure, ничего не гасит, записывает, что сделал бы',
           'boevoj': 'боевой — гасит машины и снимает право у контроллера'}
ZASHCHITA_NE_BOEVAYA = ('⚠️ Защита деньгами: сторож пока только смотрит и записывает — ничего не выключает и права не снимает. '
                        'Если расход вырастет, остановить его некому, пока директор не включит боевой режим.')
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


class NeVidnoRolej(Otkaz):
    """Список ролей (или групп подписки) не прочитался; `kod` — код ответа Azure: 401/403/429/5xx в ожидании — повторить (Codex r4 №2)."""

    def __init__(self, tekst: str, kod: int):
        super().__init__(tekst)
        self.kod = kod


class NeZapisalSostoyanie(Otkaz):
    """Журнал стадии (bot-state.json) не записался — дальше в Azure не пишем (Codex r4-2 №4)."""

    def __init__(self):
        super().__init__('не смог записать состояние бота на диск (полон или сбой) — дальше в Azure не пошёл')


def prehodyashchij(kod: int) -> bool:
    """Ответ Azure, который проходит сам: права ещё расходятся (401/403), перегрузка (408/429), сбой у Azure (5xx)."""
    return kod in (401, 403, 408, 429) or kod >= 500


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


_NET_ZNACHENIYA = object()


class Zhurnal:
    """Строка на событие: время, событие, разрешённые поля. Текст сообщений и ключи сюда не попадают по построению."""
    POLYA = {'from_id', 'chat_type', 'shag', 'kod', 'prichina', 'sub', 'srok', 'gruppy', 'msg', 'itog'}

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


TOKEN_V_TEKSTE = re.compile(r'[A-Za-z0-9~._\-]{20,}')   # та же длина, что у SEKRET (20–128): секрет бота и детектор не расходятся (Codex r8)
GUID_OTDELNYJ = re.compile(r'(?<![A-Za-z0-9~._\-])' + GUID_V_TEKSTE.pattern + r'(?![A-Za-z0-9~._\-])')  # GUID внутри длинной строки не вырезаем


def pohozh_na_sekret_v_tekste(tekst: str) -> bool:
    """В тексте есть длинная строка вида секрета (20+ знаков без пробелов, не GUID): удаляем сообщение даже с пояснением или в кавычках.
    Чтобы не удалять обычное (имена юнитов `remlab-guard-bot.service`, `Microsoft.Authorization`), строка должна быть «секретной»: есть буква и
    (цифра или «~»), либо она от 32 знаков. Платой остаются имена с цифрами и полные SHA — бот их удалит и скажет почему (план теста, п. 8а)."""
    for t in TOKEN_V_TEKSTE.findall(GUID_OTDELNYJ.sub(' ', tekst)):
        if len(t) >= 32 or (re.search(r'[A-Za-z]', t) and re.search(r'[0-9~]', t)):
            return True
    return False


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
    if not k['secret'] or not SEKRET.match(k['secret']) or not pohozh_na_sekret_v_tekste(k['secret']):
        raise Otkaz('формат: нет секрета (password/clientSecret)')  # принимаем только то, что детектор удалит в пересланном виде (круг 9)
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
        # что этот вход уже менял в Azure — для честного ответа после сбоя (Codex r3 §3, r4 №4): каждая попытка записи — ДО вызова
        # {chto: словами, itog: ok | uzhe (409 «уже есть», 404 на снятии) | net | ? (ответа нет — могло пройти), snyatie: имя снимаемой широкой роли}; без секретов
        self.zapisi: list[dict] = []
        self.snyato: list[str] = []      # широкие роли, снятые с ключа (ответ получен)
        self.snimayu = ''                # широкая роль, которую снимаю сейчас
        self.pri_zapisi = None           # журнал стадии бота (Codex r4 №3): зовётся до и после каждой записи
        self.uborka = False              # идёт отзыв ненужного секрета: без журнала можно (r4-2 №4)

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
        z = None
        if method in ('PUT', 'DELETE', 'PATCH') or (method == 'POST' and base == GRAPH):
            z = {'chto': vid_zapisi(method, base, path, body, self.snimayu), 'itog': '?',
                 'snyatie': self.snimayu if method == 'DELETE' else ''}
            self.zapisi.append(z)
            self._v_zhurnal()
        st, d = self.net(method, base + path, h, json.dumps(body).encode() if body is not None else None)
        if z is not None:
            est = (st == 409 and kod_oshibki(d) == 'RoleAssignmentExists') or (st == 404 and method == 'DELETE')  # уже так
            # 5xx — Azure мог принять запись и не ответить: «неизвестно», не «не сделано» (Codex r5)
            z['itog'] = 'ok' if st < 300 else 'uzhe' if est else '?' if st >= 500 else 'net'
            self._v_zhurnal()
        return st, d

    def _v_zhurnal(self) -> None:
        """Журнал стадии — до и после каждой записи. Не записался — исключение: следующей записи в Azure не будет
        (fail-closed, Codex r4-2 №4); что уже сделано, владельцу скажет ответ по `self.zapisi` в памяти."""
        if self.pri_zapisi:
            try:
                self.pri_zapisi([dict(z) for z in self.zapisi])
            except Exception as e:  # noqa: BLE001
                if not self.uborka:  # отзыв ненужного секрета — уборка: идёт и без журнала (меньше выданного — безопаснее)
                    raise NeZapisalSostoyanie() from e


def vid_zapisi(method: str, base: str, path: str, body: dict | None, snimayu: str = '') -> str:
    """Запись в Azure словами владельца — что именно меняется (Codex r4 №4: Graph ≠ роль, попытка ≠ сделано)."""
    p = path.split('?')[0]
    if base == GRAPH:
        for konec, slova in (('/addPassword', 'выдан новый секрет приложения сторожа'), ('/removePassword', 'отозван секрет приложения сторожа'),
                             ('/servicePrincipals', 'создан вход приложения сторожа'), ('/applications', f'создано приложение «{IMYA_UZKOGO}»')):
            if p.endswith(konec):
                return slova
    elif '/roleDefinitions/' in p:
        return 'записано определение роли сторожа'
    elif '/roleAssignments/' in p and method == 'PUT':
        rol = str(((body or {}).get('properties') or {}).get('roleDefinitionId', '')).rsplit('/', 1)[-1].lower()
        return 'назначена роль чтения' if rol in (COST_READER, READER) else 'назначена роль сторожа'
    elif '/roleAssignments/' in p and method == 'DELETE':
        return f'снята роль {snimayu}' if snimayu else 'снято назначение роли'
    return method + ' ' + p.rsplit('/providers/', 1)[-1][:60]


def izmeneno(zapisi: list[dict]) -> bool:
    """Что-то в Azure изменено или могло измениться (отказ 4xx — не изменение)."""
    return any(z['itog'] in ('ok', '?') for z in zapisi)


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


def _vse_stranicy(az: Azure, path: str, chto: str) -> list[dict]:
    """GET списка ARM со всеми страницами (nextLink). Не 200 — NeVidnoRolej с кодом (решает вызывающий: повтор или отказ)."""
    out: list[dict] = []
    for _ in range(100):
        st, d = az.zapros('GET', ARM, path)
        if st != 200:
            raise NeVidnoRolej(f'ключ не видит {chto} (код {kod_oshibki(d) or st})', st)
        out += d.get('value', [])
        dalshe = str(d.get('nextLink') or '')
        if not dalshe.startswith(ARM + '/'):
            return out
        path = dalshe[len(ARM):]
    raise NeVidnoRolej(f'ключ не видит {chto} (слишком много страниц)', 500)


def _spisok_rolej(az: Azure, oblast: str, flt: str) -> list[dict]:
    out = []
    for a in _vse_stranicy(az, f'{oblast}/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01&$filter='
                           + urllib.parse.quote(flt), 'роли'):
        p = a.get('properties', {})
        out.append({'id': a.get('id', ''), 'rol': p.get('roleDefinitionId', '').rsplit('/', 1)[-1].lower(), 'scope': p.get('scope', ''),
                    'uslovie': p.get('condition') or '', 'versiya': str(p.get('conditionVersion') or ''),
                    'principal': str(p.get('principalId', '')).lower(), 'tip': p.get('principalType', '')})
    return out


def roli_vhoda(az: Azure, sub: str, gruppy: list[str], principal: str) -> list[dict]:
    """Роли входа в подписке, какие этот ключ может увидеть (Codex r3; r4 №1, №6). Список ролей на области требует права
    `roleAssignments/read` НА ЭТОЙ области, а у ключа (а) на подписке только Cost Management Reader — поэтому:
      • прямые: `principalId eq` на подписке (на, выше и ниже неё); подписка не отдаёт (403) — то же на КАЖДОЙ видимой группе
        подписки (на, выше и ниже группы: сама группа, подписка, группа управления, ресурсы в группе);
      • через группы Entra: `assignedTo` на подписке (если читается), на каждой видимой группе и на каждом её ресурсе
        (`{группа}/resources`; r4-2: `assignedTo` ресурсы ниже области не показывает).
    Группы RemLab ключ обязан видеть и читать их роли — иначе отказ. Чужая группа, где роли не читаются (403), пропускается:
    ключ, у которого там Contributor, Owner, UAA или Reader, роли там читает (в этих ролях есть `*/read`). Остаётся не видна
    только роль без права чтения ролей (своя роль с одной записью) — на группе вне RemLab или на ресурсе такой группы,
    и роль на вложенном ресурсе (подсеть, диск внутри набора), которого нет в списке ресурсов группы.
    У каждой роли — чей principalId и его тип: групповое назначение снимать нельзя."""
    podpiska = f'/subscriptions/{sub}'
    vse = [str(g.get('name', '')) for g in _vse_stranicy(az, f'{podpiska}/resourcegroups?api-version=2021-04-01', 'группы подписки')]
    nashi = {g.lower() for g in gruppy}
    net = [g for g in gruppy if g.lower() not in {v.lower() for v in vse}]
    if net:
        raise NeVidnoRolej(f'ключ не видит группу «{net[0]}» в списке групп подписки', 403)
    out: dict[str, dict] = {}
    try:
        for r in _spisok_rolej(az, podpiska, f"principalId eq '{principal}'"):
            out[r['id']] = r
        for r in _spisok_rolej(az, podpiska, f"assignedTo('{principal}')"):
            out[r['id']] = r
        na_podpiske = True
    except NeVidnoRolej as e:
        if e.kod != 403:
            raise
        na_podpiske = False  # роли на подписке не читаются — по группам
    for g in vse:
        oblast = f'{podpiska}/resourceGroups/{g}'
        try:
            if not na_podpiske:
                for r in _spisok_rolej(az, oblast, f"principalId eq '{principal}'"):
                    out[r['id']] = r
            for r in _spisok_rolej(az, oblast, f"assignedTo('{principal}')"):
                out[r['id']] = r
            # через группы Entra на РЕСУРСАХ группы: `assignedTo` — «на области и выше», ресурсы ниже группы он не покажет (Codex r4-2 §1)
            for res in _vse_stranicy(az, f'{oblast}/resources?api-version=2021-04-01', f'ресурсы группы «{g}»'):
                rid = str(res.get('id', ''))
                if rid.lower().startswith(oblast.lower() + '/providers/'):
                    try:
                        for r in _spisok_rolej(az, rid, f"assignedTo('{principal}')"):
                            out[r['id']] = r
                    except NeVidnoRolej as e:
                        # чужая группа: роли ОДНОГО ресурса не читаются (403) — остальные ресурсы группы всё равно проверяем (Codex r5 В6);
                        # группа RemLab — любой отказ фатален
                        if e.kod != 403 or g.lower() in nashi:
                            raise
        except NeVidnoRolej as e:
            if e.kod != 403 or g.lower() in nashi:
                raise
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


def zakreplennyj_klient(path: str | None = None) -> str | None:
    """ОБЯЗАТЕЛЬНО (с r7): `GUARD_CLIENT_ID=` в том же файле root — ID приложения `remlab-guard`, ЕДИНСТВЕННОГО, которое бот сужает на месте (Codex r5:
    без него годится любое приложение с Contributor + UAA на RemLab). Файл уже проверен `zakreplennyj_kontroller` (владелец, права). Нет — None."""
    try:
        for line in open(path or KONTROLLER_FILE, encoding='utf-8'):
            if line.startswith('GUARD_CLIENT_ID='):
                v = line.split('=', 1)[1].strip().lower()
                return v if GUID.match(v) else 'nevernyj'
    except OSError:
        return 'nevernyj'  # файл не прочитался — отказ, не «проверка выключена» (Codex r6)
    return None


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
        try:
            st, d = chk.zapros('GET', ARM, f'/subscriptions/{sub}/resourceGroups/{gruppy[0]}/providers/Microsoft.Authorization/'
                                           f'roleDefinitions/{rol_id}?api-version=2022-04-01')
        except OSError:
            prichina = 'сбой связи с Azure при перечитке роли'
            continue
        if st == 404:
            prichina = 'роль сторожа ещё не видна в Azure'
            continue
        if prehodyashchij(st):  # права и роль расходятся по Azure, перегрузка — ждём (Codex r4 №2)
            prichina = f'роль сторожа не читается (код {kod_oshibki(d) or st})'
            continue
        if st != 200:
            raise Otkaz(f'роль сторожа не читается (код {kod_oshibki(d) or st}) — широкие роли не снимал')
        pr = d.get('properties') or {}
        perm = pr.get('permissions') or []
        if (len(perm) != 1 or sorted(perm[0].get('actions') or []) != sorted(DEJSTVIYA)
                or any(perm[0].get(k) for k in ('notActions', 'dataActions', 'notDataActions'))
                or {s.lower() for s in pr.get('assignableScopes') or []} != oblasti):
            raise Otkaz('роль сторожа в Azure не такая, как я записал (права или области) — широкие роли не снимал')
        try:
            svoi = [r for r in roli_vhoda(chk, sub, gruppy, principal) if r['rol'] == rol_id.lower()]
        except NeVidnoRolej as e:
            if not prehodyashchij(e.kod):
                raise Otkaz(f'{e} — широкие роли не снимал') from None
            prichina = str(e)
            continue
        except OSError:
            prichina = 'сбой связи с Azure при чтении ролей'
            continue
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
    if ya == str(kontroller).lower():  # вставлен ключ самого контроллера: сужение сняло бы с него Contributor (Codex r4-2 §1)
        raise Otkaz(f'это ключ «{RG.KONTROLLER}», а не «{IMYA_NA_MESTE}» — его не сужаю; ничего не менял')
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
        st, d = az.zapros('DELETE', ARM, f"{r['id']}?api-version=2022-04-01")  # обрыв — исключение: snimayu остаётся «могло сняться»
        imya, az.snimayu = az.snimayu, ''
        if st not in (200, 204, 404):  # ответ есть — роль точно НЕ снята
            raise Otkaz(f'снять с ключа {imya} не смог (код {kod_oshibki(d) or st})')
        az.snyato.append(imya)
    return {'tenant': az.tenant, 'client': az.client, 'secret': az._secret, 'sub': sub, 'srok': None,
            'principal': ya, 'rol': rol_id, 'rashody': shirina['rashody'], 'vidit': shirina['vidit'], 'kontroller': kontroller,
            'app': None, 'novyj_klyuch': None, 'stare': [], 'sposob': 'na_meste', 'snyato': list(az.snyato)}


def _bez_povtorov(spisok) -> list[str]:
    return list(dict.fromkeys(spisok))


def vernut(roli: list[str]) -> str:
    """Как вернуть владельцу снятые роли — каждую, что снята или могла сняться (Codex r4 №5: не только UAA)."""
    return '; потом '.join(VERNUT.format(rol=r) for r in _bez_povtorov(roli))


def chto_v_azure(zapisi: 'list[dict] | None', klyuch_zapisan: bool = False) -> str:
    """Честно, что уже сделано в Azure к моменту сбоя — по журналу записей входа (Codex r3 §3, r4 №4): что сделано (ответ есть),
    что без ответа (могло пройти), что уже было так до бота (409 «уже назначена», 404 на снятии — r4-2), отказы — не изменения;
    Graph (приложение, вход, секрет) и роли — своими словами. `klyuch_zapisan` — файл ключа сторожа уже записан (r4-2 №3)."""
    zapisi = zapisi or []
    sdelano = _bez_povtorov(z['chto'] for z in zapisi if z['itog'] == 'ok' and not z.get('snyatie'))
    neyasno = _bez_povtorov(z['chto'] for z in zapisi if z['itog'] == '?' and not z.get('snyatie'))
    uzhe = _bez_povtorov(z['chto'] for z in zapisi if z['itog'] == 'uzhe' and not z.get('snyatie'))
    snyato = _bez_povtorov(z['snyatie'] for z in zapisi if z.get('snyatie') and z['itog'] in ('ok', 'uzhe'))
    mogli = _bez_povtorov(z['snyatie'] for z in zapisi if z.get('snyatie') and z['itog'] == '?')
    if klyuch_zapisan:
        return ('Ключ сторожа к этому моменту уже записан — проверьте /status.'
                + (' В Azure перед этим: ' + '; '.join(sdelano + [f'снята роль {r}' for r in snyato]) + '.' if sdelano or snyato else ''))
    if uzhe and not (sdelano or neyasno or snyato or mogli):
        return 'Уже было так до меня: ' + '; '.join(uzhe) + '. Больше в Azure ничего не менял, у сторожа ничего не сохранено.'
    if not (sdelano or neyasno or snyato or mogli):
        return 'В Azure ничего не менял, у сторожа ничего не сохранено.'
    t = []
    if sdelano:
        t.append('В Azure уже сделано: ' + '; '.join(sdelano) + '.')
    if uzhe:
        t.append('Уже было так до меня: ' + '; '.join(uzhe) + '.')
    if neyasno:
        t.append('Без ответа Azure (могло пройти): ' + '; '.join(neyasno) + '.')
    if not snyato and not mogli:
        t.append('Сам ваш ключ не трогал — он работает как раньше. У сторожа ничего не сохранено; '
                 'вставьте ключ ещё раз — продолжу с того же места.')
        return ' '.join(t)
    oborval = f'; на снятии {" и ".join(mogli)} ответа не дождался — могло и сняться' if mogli else ''
    t.append(f'С ключа снято: {" и ".join(snyato) if snyato else "пока ничего"}{oborval}. У сторожа ключ ещё НЕ записан.')
    t.append('Вставьте тот же ключ ещё раз через 5 минут — проверю и допишу. Если и тогда не выйдет, вернуть как было: '
             + vernut(snyato + mogli) + '.')
    return ' '.join(t)


NET_PRAVA_GRAPH = ('у ключа нет права создавать ключи: нужно разрешение Microsoft Graph «Application.ReadWrite.OwnedBy» '
                   '(тип Application) с согласием администратора')


def najti_ili_sozdat_app(az: Azure, prezhnij_client: str | None) -> dict:
    """Своё приложение сторожа: прежнее (по appId из файла ключа) → по имени → новое. Повторная вставка ключа не плодит приложений."""
    if prezhnij_client:
        st, d = az.zapros('GET', GRAPH, f"/applications(appId='{prezhnij_client}')")
        if st == 200:
            if d.get('displayName') != IMYA_UZKOGO:  # круг 9: ID из файла — не наше приложение (напр. закреплённое «remlab-guard» после пути (а))
                raise Otkaz(f'в файле ключа записано приложение не «{IMYA_UZKOGO}» — не трогаю его пароли; ничего не менял')
            return d
    flt = urllib.parse.quote(f"displayName eq '{IMYA_UZKOGO}'")
    st, d = az.zapros('GET', GRAPH, f'/applications?$filter={flt}')
    if st == 200 and len(d.get('value') or []) > 1:  # два приложения с одним именем: выбрать «первое» — значит отозвать секреты не того (Codex r5)
        raise Otkaz(f'в каталоге несколько приложений «{IMYA_UZKOGO}» — не знаю, какое моё; ничего не менял')
    if st == 200 and d.get('value'):
        # приложение с таким именем есть, а прежнего ключа с его ID нет: бот его не создавал — менять его пароли и роли нельзя (Codex r8 [критично])
        raise Otkaz(f'в каталоге уже есть приложение «{IMYA_UZKOGO}», которое бот не создавал — не трогаю его пароли. '
                    'Удалите это приложение в портале (Microsoft Entra ID → App registrations) и вставьте ключ ещё раз; ничего не менял')
    if st not in (200, 403):  # 403 — с правом OwnedBy список чужих не читается: создаём своё
        raise Otkaz(f'Microsoft Graph не ответил (код {kod_oshibki(d) or st})')
    st, app = az.zapros('POST', GRAPH, '/applications', {'displayName': IMYA_UZKOGO, 'signInAudience': 'AzureADMyOrg',
                                                         'notes': 'Z113: ключ сторожа денег, создал @RemLab_Azure_bot'})
    if st == 403:  # отказ — приложение не создано (в журнале записей: itog «net», не изменение)
        raise NetGraph(NET_PRAVA_GRAPH)
    if st not in (200, 201):
        raise Otkaz(f'приложение для сторожа не создалось (код {kod_oshibki(app) or st})')
    return app


def otozvat(az: Azure, app_id: str, klyuchi: list) -> int:
    """Отозвать секреты своего приложения; сбой — не беда (старый секрет кончится сам), считаем отозванные."""
    n = 0
    az.uborka = True
    try:
        for k in klyuchi:
            try:
                st, _ = az.zapros('POST', GRAPH, f'/applications/{app_id}/removePassword', {'keyId': k})
                n += st in (200, 204)
            except Exception:  # noqa: BLE001
                pass
    finally:
        az.uborka = False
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
        except OSError:
            prichina = 'сбой связи с Azure при входе узким ключом'
            continue
        # всё чтение — с повтором: 401/403/429/5xx и обрыв связи проходят сами, пока права расходятся (Codex r4 №2)
        try:
            vidit = True
            for g in gruppy:
                st, d = az.zapros('GET', ARM, f'/subscriptions/{sub}/resourceGroups/{g}?api-version=2021-04-01')
                if prehodyashchij(st):
                    prichina = (f'узкий ключ не видит группу «{g}» (код {kod_oshibki(d) or st}) — права ещё расходятся, '
                                'вставьте ключ ещё раз через 5 мин')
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
            if prehodyashchij(st):
                prichina = f'узкий ключ не читает расходы (код {kod_oshibki(d) or st})'
                continue
            if st != 200:
                raise Otkaz(f'узкий ключ не читает расходы (код {kod_oshibki(d) or st})')
            roli = roli_vhoda(az, sub, gruppy, uz['principal'])
        except NeVidnoRolej as e:
            if not prehodyashchij(e.kod):
                raise Otkaz('узкий ' + str(e)) from None
            prichina = 'узкий ' + str(e)
            continue
        except OSError:
            prichina = 'сбой связи с Azure при проверке узкого ключа'
            continue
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


class FajlZamenyon(Exception):
    """`os.replace` прошёл — файл ключа уже новый, — но запись на диск не подтверждена (fsync папки). Секрет из этого файла отзывать
    нельзя: старый файл уже заменён (Codex r5 [критично] №2)."""


def zapisat_klyuch(path: str, uz: dict, gruppy: list[str], sejchas: datetime, opid: str = '') -> None:
    proverit_papku(path)
    tekst = ''.join(f'{k}={v}\n' for k, v in [
        ('AZURE_TENANT_ID', uz['tenant']), ('AZURE_CLIENT_ID', uz['client']), ('AZURE_CLIENT_SECRET', uz['secret']),
        ('AZURE_SUBSCRIPTION_ID', uz['sub']), ('AZURE_RESOURCE_GROUP', ','.join(gruppy)),
        ('AZURE_COST_SCOPE', 'subscription' if uz['rashody'] == 'подписка' else 'group'),
        ('AZURE_READ_SCOPE', 'subscription' if uz.get('vidit') == 'подписка' else 'group'),
        ('AZURE_KEY_CREATED', sejchas.strftime('%Y-%m-%dT%H:%M:%SZ')),
        ('AZURE_KEY_EXPIRES', uz['srok'].strftime('%Y-%m-%dT%H:%M:%SZ') if uz.get('srok') else ''),
        ('AZURE_KEY_OPID', opid)])  # случайный несекретный номер записи: по нему после обрыва видно, ЭТА ли запись лежит в файле (r5 №4)
    tmp = path + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(tekst)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    try:
        dfd = os.open(os.path.dirname(path), os.O_RDONLY)  # переименование — на диск (Codex r3: fsync папки)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError as e:  # файл уже заменён: это не «не записано» (Codex r5 №2)
        raise FajlZamenyon(str(e.strerror)) from None


def otpechatok(path: str) -> list | None:
    """Несекретный отпечаток файла ключа (inode, mtime_ns, размер): запись через os.replace меняет inode. Нет файла — None."""
    try:
        s = os.stat(path)
    except OSError:
        return None
    return [s.st_ino, s.st_mtime_ns, s.st_size]


# ── пороги: что можно менять и как записать (владелец TG 4440: «пороги меняет только владелец — через бота») ──────────────────────
# подпись порога словами и единица; порядок — как показываем. Остальные (preduprezhdeniya) из бота не меняются — правкой файла по слову владельца.
PODPISI_POROGOV = {
    'mesyac': ('Период кредита (30 дней): потолок', 'долл.'), 'blok_novyh': ('Период кредита (30 дней): новые дорогие задачи стоп (расчёт)', 'долл.'),
    'avariya': ('Период кредита (30 дней): сторож снимает право', 'долл.'), 'rezerv': ('Запас кредита, который не трогаем', 'долл.'),
    'zapazdyvanie_dolya': ('Запас на запаздывание счёта (доля)', ''), 'sutki_myagko': ('Сутки: гасится самая дорогая машина', 'долл.'),
    'sutki_zhestko': ('Сутки: право снимается сразу', 'долл.'), 'chas': ('Час: гасится самая дорогая машина', 'долл.'),
    'gpt_sutki': ('GPT за сутки (по ценам Azure)', 'долл.'), 'sutki_gpu': ('Видеокарты за сутки', 'долл.'), 'balans_blok_dnej': ('Остаток кредита не обновляли дольше — новые стоп', 'дн.'),
    'storozh_puls_s': ('Пульс сторожа: молчит дольше — отказ', 'с'),
    'schet_molchit_min': ('Счёт Azure молчит дольше', 'мин'), 'ceny_maks_ch': ('Цена старше — отказ', 'ч'),
    'srok_stop_dnej': ('До конца срока кредита меньше — стоп', 'дн.'),
    'potolki.gpu': ('Потолок: видеокарты', 'долл.'), 'potolki.gpu_a100': ('Потолок: A100', 'долл.'), 'potolki.gpu_a10': ('Потолок: A10', 'долл.'),
    'potolki.cpu': ('Потолок: обычные машины', 'долл.'), 'potolki.gpt': ('Потолок: GPT', 'долл.'), 'potolki.docint': ('Потолок: разбор документов', 'долл.'),
    'potolki.blob': ('Потолок: хранилище Blob', 'долл.'), 'potolki.kopii': ('Потолок: копии', 'долл.'), 'potolki.acr': ('Потолок: реестр образов', 'долл.'),
    'potolki.ochered': ('Потолок: очереди', 'долл.'), 'potolki.monitor': ('Потолок: мониторинг', 'долл.'), 'potolki.sejf': ('Потолок: сейф ключей', 'долл.'),
    'potolki.funkcii': ('Потолок: функции', 'долл.'), 'potolki.postgres': ('Потолок: база Postgres', 'долл.'), 'potolki.ci': ('Потолок: сборки', 'долл.'),
    'parallel.vm': ('Одновременно: машин', 'шт.'), 'parallel.gpu': ('Одновременно: видеокарт', 'шт.'), 'parallel.a100': ('Одновременно: A100', 'шт.'),
    'parallel.a10': ('Одновременно: A10', 'шт.'), 'parallel.vcpu': ('Одновременно: ядер', 'шт.'), 'parallel.ci_ca': ('Одновременно: задач сборки', 'шт.'),
    'parallel.ci_vm': ('Одновременно: сборочных машин', 'шт.'),
    'zhizn_ch.vm': ('Сколько живёт машина', 'ч'), 'zhizn_ch.ci_vm': ('Сколько живёт сборочная машина', 'ч'), 'zhizn_ch.ci_ca': ('Сколько живёт задача сборки', 'ч'),
    'ci_ca_maks.vcpu': ('Задача сборки: ядер не больше', 'шт.'), 'ci_ca_maks.gib': ('Задача сборки: памяти не больше', 'ГиБ'),
    'spot_maks.Standard_NC24ads_A100_v4': ('Цена A100 Spot не выше', 'долл./ч'),
}
# Z182 «⛔ Остановить сервис»: переключатель сервиса — `servisy_vkl.<имя>` в файле порогов (true/false). Идёт тем же путём, что число порога: «было → станет» →
# «✅ Подтвердить» (2 минуты, один раз) → запись; остановить — сразу, включить обратно — через 15 минут (ослабление). Имена — `porogi.SERVISY_IMENA`.
SERVIS_PREFIKS = 'servisy_vkl.'
SV_CB = 'sv:'   # кнопка сервиса на экране «Остановить сервис»
NAZVANIYA_PEREKLYUCHATELEJ = {'gpu': 'Видеокарты', 'cpu': 'Обычные машины', 'gpt': 'GPT', 'ci': 'Сборки', 'docint': 'Разбор документов', 'blob': 'Хранилище Blob',
                              'kopii': 'Копии', 'acr': 'Реестр образов', 'ochered': 'Очереди', 'monitor': 'Мониторинг', 'sejf': 'Сейф ключей',
                              'funkcii': 'Функции', 'postgres': 'База Postgres'}
for _k, _n in NAZVANIYA_PEREKLYUCHATELEJ.items():
    PODPISI_POROGOV[SERVIS_PREFIKS + _k] = (f'Сервис «{_n}»', '')
# Z182-n3: два флага файла порогов (true/false) — меняются тем же путём «было → станет → ✅ Подтвердить», но сразу (и включить, и откатить): ужесточение и откат, не ослабление.
FLAGI = {'boevoj_ostanovka': 'Боевая остановка сервисов', 'cpu_vo_progon': 'Остановка CPU-машины во время прогона'}
FL_CB = 'fl:'   # кнопки флагов на экране «Остановить сервис»
for _k, _n in FLAGI.items():
    PODPISI_POROGOV[_k] = (_n, '')


def eto_pereklyuchatel(imya: str) -> bool:
    """Не число, а переключатель (true/false): выключатель сервиса `servisy_vkl.<имя>` или флаг боевой остановки."""
    return imya.startswith(SERVIS_PREFIKS) or imya in FLAGI
# кнопки экрана «Пороги денег» (схема d1 § 5: по одной на порог, с текущим числом); прочие пороги — по имени через /set (тот же коридор и то же подтверждение)
KNOPKI_POROGOV = ['mesyac', 'sutki_myagko', 'sutki_zhestko', 'chas', 'gpt_sutki', 'sutki_gpu', 'parallel.gpu']
KNOPKI_POROGOV_TEKST = {'mesyac': 'Месяц', 'sutki_myagko': 'Сутки', 'sutki_zhestko': 'Сутки, всё стоп', 'chas': 'Час', 'gpt_sutki': 'GPT за сутки',
                        'sutki_gpu': 'Видеокарты за сутки', 'parallel.gpu': 'Видеокарты сразу'}
# как порог называется во фразах («Порог «сутки» теперь …», история правок); нет в словаре — подпись из PODPISI_POROGOV
IMENA_V_TEKSTE = {'mesyac': 'месяц', 'sutki_myagko': 'сутки', 'sutki_zhestko': 'сутки, всё стоп', 'chas': 'час', 'gpt_sutki': 'GPT за сутки',
                  'sutki_gpu': 'видеокарты за сутки', 'parallel.gpu': 'видеокарты', 'avariya': 'авария месяца', 'parallel.vm': 'машин сразу', 'parallel.vcpu': 'ядер сразу', 'zhizn_ch.vm': 'жизнь машины'}
# «90 долл. в сутки»: к какому промежутку относится число (нет в словаре — без добавки)
SUFFIKS_POROGOV = {'mesyac': ' в месяц', 'avariya': ' в месяц', 'sutki_myagko': ' в сутки', 'sutki_zhestko': ' в сутки', 'chas': ' в час', 'gpt_sutki': ' за 24 часа', 'sutki_gpu': ' за 24 часа'}
POROG_ISTORIYA_STROK = 20  # «📜 История правок» — последние 20, новые сверху
KNOPKA_KREDIT = '💳 Остаток кредита'
KREDIT_STARSHE_DNEJ = 366   # дата остатка старше года — скорее опечатка
IMYA_KREDITA = 'kredit'     # в журнале правок: не порог, поэтому в предел «5 правок в сутки» не входит


# пороги, которые считаются штуками, секундами, минутами и часами цены — только целые (2,5 машины или 90,5 секунды бессмысленны и сторож/контроллер их не ждут);
# деньги, доли, дни, часы жизни машины и ядра/память задачи сборки (бывает 0,5 ядра) — дробные допустимы
CELYE_POROGI = frozenset({'parallel.vm', 'parallel.gpu', 'parallel.a100', 'parallel.a10', 'parallel.vcpu', 'parallel.ci_ca', 'parallel.ci_vm',
                          'storozh_puls_s', 'schet_molchit_min', 'ceny_maks_ch'})


def ne_celoe(imya: str, x) -> bool:
    """Порог только целый, а число дробное (или не число/булево)?"""
    return imya in CELYE_POROGI and (isinstance(x, bool) or not isinstance(x, int))


def oslablyaet(imya: str, bylo, stalo) -> bool:
    """Смена делает сторожа мягче (разрешает больше трат / дольше молчать)? Тогда она ждёт 15 минут; ужесточение применяется сразу."""
    if imya in FLAGI:                                                   # флаги боевой остановки: и включение, и откат вступают сразу (включить = ужесточить, не ослабить)
        return False
    if isinstance(bylo, bool) or isinstance(stalo, bool):               # переключатель сервиса (servisy_vkl.<имя>): включить = ослабить, выключить = ужесточить
        return bool(stalo) and not bool(bylo)
    return (stalo > bylo) != (imya in STROGIE_KOGDA_BOLSHE)


def poluchit_porog(p: dict, imya: str):
    if imya in FLAGI:                              # нет ключа — флаг выключен
        return p.get(imya) is True
    if imya.startswith(SERVIS_PREFIKS):            # нет ключа `servisy_vkl` или сервиса в нём — сервис включён (как у контроллера и сторожа)
        return P.servis_vklyuchen(p, imya[len(SERVIS_PREFIKS):])
    if imya in P.NOVYE_S_UMOLCHANIEM:                # ключ добавлен позже живого файла: нет в файле — умолчание (как у контроллера и сторожа)
        return P.porog(p, imya)
    uzel = p
    for chast in imya.split('.'):
        uzel = uzel[chast]
    return uzel


def postavit_porog(p: dict, imya: str, znachenie) -> None:
    if imya in FLAGI:
        p[imya] = znachenie
        return
    chasti = imya.split('.')
    uzel = p
    for chast in chasti[:-1]:
        uzel = uzel.setdefault(chast, {}) if imya.startswith(SERVIS_PREFIKS) else uzel[chast]
    uzel[chasti[-1]] = znachenie


def predel_porog(imya: str):
    """Верхний край коридора порога (нижний — всегда больше нуля) — из `porogi.KORIDOR`."""
    return P.KORIDOR[imya] if imya in P.KORIDOR else P.KORIDOR_VLOZH[imya.split('.')[0]]


def diapazon_porog(imya: str) -> str:
    """Что можно прислать: целое — «от 1 до N», дробное — «больше 0, не больше N» (ноль и ниже порогом быть не могут — `porogi.KORIDOR`)."""
    if imya in CELYE_POROGI:
        return f'от 1 до {pokazat_chislo(predel_porog(imya))}'
    return f'больше 0, не больше {pokazat_chislo(predel_porog(imya))}'


def chislo_iz_teksta(t: str):
    """«8», «7,5», «0.1» → число (целое, если целое). Не число, бесконечность, NaN, булево — None."""
    s = t.strip().replace(',', '.')
    if not re.fullmatch(r'[0-9]+(\.[0-9]+)?', s):  # только ASCII-цифры: \d в Python принимает и арабские, и другие цифры Unicode
        return None
    x = float(s)
    if not math.isfinite(x):
        return None
    return int(x) if x == int(x) else x


def den_kredita(x) -> str:
    """1682 → «1 682», 1234.5 → «1 234,50» (копейки — только если они есть)."""
    s = f'{float(x):,.2f}'.replace(',', ' ').replace('.', ',')
    return s[:-3] if s.endswith(',00') else s


def data_kredita(d, segodnya=None) -> str:
    """22.12 (год — только если не нынешний)."""
    return d.strftime('%d.%m') if segodnya is None or d.year == segodnya.year else d.strftime('%d.%m.%Y')


def razobrat_kredit(tekst: str, segodnya):
    """«1234,50 22.12» → (1234.5, date(…)) или текст ошибки. Дата: 22.12, 22.12.26, 22.12.2026, 2026-12-22; без года — нынешний (или прошлый, если вышло в будущее)."""
    chasti = tekst.strip().replace('\u00a0', ' ').split()
    if len(chasti) < 2:
        return 'Нужны два числа: остаток и дата, например 1234,50 22.12'
    suma = ''.join(chasti[:-1]).replace(',', '.')
    if not re.fullmatch(r'[0-9]+(\.[0-9]{1,2})?', suma):
        return 'Остаток — число, например 1234,50 (копейки через запятую)'
    x = float(suma)
    if x > P.NEOBYAZATELNYE['kredit_ostatok'][1]:
        return 'Остаток слишком большой — проверьте число'
    sd = chasti[-1]
    try:
        if m := re.fullmatch(r'([0-9]{1,2})\.([0-9]{1,2})(?:\.([0-9]{2}|[0-9]{4}))?', sd):
            dd, mm, gg = int(m.group(1)), int(m.group(2)), m.group(3)
            if gg:
                d = date(int(gg) + (2000 if len(gg) == 2 else 0), mm, dd)
            else:
                d = date(segodnya.year, mm, dd)
                if d > segodnya:
                    d = date(segodnya.year - 1, mm, dd)
        elif re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', sd):
            d = date.fromisoformat(sd)
        else:
            return 'Дата — как в портале: 22.12 или 22.12.2026'
    except ValueError:
        return 'Такой даты нет — пришлите, например, 22.12'
    if d > segodnya:
        return 'Дата в будущем — пришлите дату, на которую остаток показан в портале'
    if (segodnya - d).days > KREDIT_STARSHE_DNEJ:
        return 'Дата старше года — проверьте'
    return x, d


def pokazat_chislo(x) -> str:
    if isinstance(x, bool):                        # переключатель сервиса (Z182)
        return 'включён' if x else 'остановлен'
    return str(int(x)) if isinstance(x, float) and x == int(x) else str(x)


def zapisat_porogi(path: str, p: dict) -> None:
    """Файл порогов — атомарно: временный файл в той же папке → fsync → os.replace → fsync папки. Права 644: читают сторож и контроллер."""
    tekst = json.dumps(p, ensure_ascii=False, sort_keys=True)
    tmp = path + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(tekst)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    with contextlib.suppress(OSError):
        dfd = os.open(os.path.dirname(path) or '.', os.O_RDONLY)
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


def zashchishchen(r: dict) -> bool:
    """Ресурс, который «Остановить ВСЁ» не гасит НИКОГДА (владелец 28.12, ❓472; celi-napr6 п.3 «сайт не гасится никогда»): метка `remlab-zashchita` (любое значение) или метка
    `remlab-servis` на prod/sajt/site — то же правило, что у сторожа (`remlab_guard.zashchishchen`). Метки пришли строкой JSON в нижнем регистре (`tegi`); строка есть, но не разбирается —
    считаем защищённым (не гасим то, чего не поняли); поля нет вовсе (старый ответ) — прежнее поведение."""
    if 'tegi' not in r:
        return False
    raw = r.get('tegi')
    if raw in (None, ''):
        return False
    try:
        tegi = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(tegi, dict):
            return True
        return any(str(k).lower() == 'remlab-zashchita' for k in tegi) or str(tegi.get('remlab-servis') or '').lower().startswith(('prod', 'sajt', 'site'))
    except (ValueError, TypeError):
        return True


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
    _zamorozhen = _NET_ZNACHENIYA  # снимок мастера на время одного обновления (opros); вне опроса — читаем состояние

    def __init__(self, token: str, net=http, spat=time.sleep, zhurnal=None, klyuch_file=KLYUCH_FILE, gruppy=None, sejchas=None,
                 kontroller_file=None, kontroller_uid=None, puls_file=None, porogi_file=None, outbox=None, alerts_file=None, porogi_log=None,
                 ceny_file=None, kurs_fajl=None, kurs_fetch=None):
        self._token = token
        self.posl_mid = None
        self.kurs_fajl, self.kurs_fetch = kurs_fajl, kurs_fetch      # kurs_fajl=None — живого курса нет, берём kurs_gbp из файла порогов (как раньше)
        self.ceny_file = ceny_file or CENY_FAJL
        self.outbox = outbox or OUTBOX
        self.alerts_files = [alerts_file] if alerts_file else list(ZHURNAL_TREVOG)
        self.puls_file, self.porogi_file = puls_file or PULS_FILE, porogi_file or POROGI_FILE
        self.porogi_log = porogi_log or POROGI_ZHURNAL
        self._lokal: dict = {}               # master / stop_do, пока состояние опроса не передано (прямой вызов obrabotat)
        self.net, self.spat = net, spat
        self.log = zhurnal or Zhurnal(None)
        self.klyuch_file = klyuch_file
        self.kontroller_file, self.kontroller_uid = kontroller_file, kontroller_uid
        self.gruppy = gruppy or GRUPPY
        self.sejchas = sejchas or (lambda: datetime.now(timezone.utc))
        self._sekrety: list[str] = [token]
        self._sv_kesh: tuple | None = None  # (время, расход по сервисам) — «☁️ Сервисы»
        self._state: dict | None = None      # состояние опроса (offset + v_rabote) и как его сохранить — журнал стадии (Codex r4 №3)
        self._sohranit = None
        self._gotovo = True                  # приём ключа закончен так, что стадию можно стереть (удалено или владелец знает)

    FON = True                       # чтение Azure для «Что запущено» и «Сервисов» — в фоновом потоке; кнопка отвечает сразу (владелец TG 709/768)
    FON_PROGREV_S = 900              # раз в 15 минут фон сам прогревает кеши: нажатие находит готовое, Cost Management не дёргаем чаще
    _SK_LOCK = threading.Lock()      # список секретов правят основной опрос и фоновый поток
    _AZ_LOCK = threading.Lock()      # одно фоновое чтение Azure за раз

    def _etap(self, strogo: bool = True, **kw) -> None:
        """Несекретная стадия приёма ключа — в bot-state.json (`v_rabote`), чтобы после обрыва процесса бот знал, что было.
        Не записалась — `NeZapisalSostoyanie` (дальше в Azure не идём, Codex r4-2 №4); `strogo=False` — только после записи ключа."""
        v = (self._state or {}).get('v_rabote')
        if v is None:
            return
        v.update(kw)
        if self._sohranit:
            try:
                self._sohranit(self._state)
            except Exception as e:  # noqa: BLE001
                if strogo:
                    raise NeZapisalSostoyanie() from e
                self._zhurnal('sboj', kod='sostoyanie', shag=str(kw.get('etap', '')))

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
                if st == 200 and d.get('ok') is True:  # без явного ok=true — не доставлено (Codex r5 №5)
                    mid = (d.get('result') or {}).get('message_id') if isinstance(d.get('result'), dict) else None
                    self.posl_mid = mid if isinstance(mid, int) and not isinstance(mid, bool) else None   # номер отправленного — для правки на месте (К3)
                    return True
                self._zhurnal('tg_ne_otpravil', kod=str(st))
            except Exception as e:  # noqa: BLE001
                self._zhurnal('tg_ne_otpravil', kod=type(e).__name__)
            if i == 0:
                self.spat(5)
        return False

    def pravit_po_nomeru(self, mid: int, tekst: str, markup: dict | None = None) -> bool:
        """Правка уже отправленного сообщения по номеру (editMessageText, HTML), без звука и без нового сообщения. Не вышло — False (вызывающий решает)."""
        try:
            kw = dict(chat_id=VLADELEC, message_id=mid, text=skryt(tekst, self._sekrety), parse_mode='HTML', disable_web_page_preview=True)
            if markup:
                kw['reply_markup'] = markup
            st, d = self.tg('editMessageText', **kw)
            if st == 200 and d.get('ok') is True:
                return True
            if st == 400 and 'message is not modified' in str(d.get('description', '')).lower():
                return True
            self._zhurnal('tg_ne_pravil', kod=str(st))
        except Exception as e:  # noqa: BLE001
            self._zhurnal('tg_ne_pravil', kod=type(e).__name__)
        return False

    def pravit(self, cq: dict, tekst: str, markup: dict | None = None) -> bool:
        """Экран правится на месте (editMessageText, HTML): одно сообщение-меню, чат не растёт (схема d1 § 0). Не вышло (сообщение старое или удалено) —
        тот же экран новым сообщением. «Сообщение не изменилось» — не ошибка."""
        mid = (cq.get('message') or {}).get('message_id')
        if mid:
            try:
                kw = dict(chat_id=VLADELEC, message_id=mid, text=skryt(tekst, self._sekrety), parse_mode='HTML', disable_web_page_preview=True)
                if markup:
                    kw['reply_markup'] = markup
                st, d = self.tg('editMessageText', **kw)
                if st == 200 and d.get('ok') is True:
                    return True
                if st == 400 and 'message is not modified' in str(d.get('description', '')).lower():
                    return True
                self._zhurnal('tg_ne_pravil', kod=str(st))
            except Exception as e:  # noqa: BLE001
                self._zhurnal('tg_ne_pravil', kod=type(e).__name__)
        return self.otvet(tekst, parse_mode='HTML', disable_web_page_preview=True, **({'reply_markup': markup} if markup else {}))

    def udalit(self, msg, uzhe_net: bool = True) -> bool:
        """deleteMessage; True — удалено. `uzhe_net`: «message to delete not found» тоже удалено (повтор после обрыва:
        первый вызов мог дойти до Telegram). При первом удалении так не считаем — не наш ответ."""
        try:
            st, d = self.tg('deleteMessage', chat_id=VLADELEC, message_id=msg)
            # «not found» — только про само сообщение («message to delete not found»), не про чат и не любой 400 (Codex r5 №5)
            return (st == 200 and d.get('ok') is True) or (uzhe_net and st == 400
                                                           and 'message to delete not found' in str(d.get('description', '')).lower())
        except Exception:  # noqa: BLE001 — сеть: сообщение могло остаться
            return False

    def _zabyt(self, *sekrety) -> None:
        """Секреты операции — из памяти бота сразу после неё (Codex r3 §4); токен бота остаётся."""
        with self._SK_LOCK:
            self._sekrety = [s for s in self._sekrety if s == self._token or s not in sekrety]

    def _sekret(self, sekret: str) -> None:
        with self._SK_LOCK:
            self._sekrety.append(sekret)

    def menyu(self):
        komandy = [{'command': 'start', 'description': 'Главное меню с кнопками'},
                   {'command': 'statistika', 'description': KNOPKA_STATISTIKA}, {'command': 'porogi', 'description': KNOPKA_POROGI},
                   {'command': 'ostanovit', 'description': KNOPKA_STOP_SERVISA}, {'command': 'esche', 'description': KNOPKA_ESCHE},
                   {'command': 'help', 'description': KNOPKA_POMOSHCH}, {'command': 'cancel', 'description': 'Отменить ввод данных'}]
        self.tg('setMyCommands', commands=komandy, scope={'type': 'chat', 'chat_id': VLADELEC})
        self.tg('setChatMenuButton', chat_id=VLADELEC, menu_button={'type': 'commands'})

    @staticmethod
    def knopki() -> dict:
        """Главное меню под сообщением (inline): нажатие приходит как callback_query, текст в чате не появляется."""
        return {'inline_keyboard': [[{'text': KNOPKA_STATISTIKA, 'callback_data': 'statistika'}, {'text': KNOPKA_POROGI, 'callback_data': 'porogi'}],
                                    [{'text': KNOPKA_STOP_SERVISA, 'callback_data': 'ostanovit'}],
                                    [{'text': KNOPKA_ESCHE, 'callback_data': 'esche'}]]}

    @staticmethod
    def knopki_esche() -> dict:
        """«⋯ Ещё»: редкое — ключ, сторож, тревоги, проверка ключа, ступень Microsoft, помощь."""
        return {'inline_keyboard': [[{'text': KNOPKA, 'callback_data': 'klyuch'}],
                                    [{'text': KNOPKA_STORAZH, 'callback_data': 'storozh'}, {'text': KNOPKA_TREVOGI, 'callback_data': 'trevogi'}],
                                    [{'text': KNOPKA_PROVERKA, 'callback_data': 'proverka'}, {'text': KNOPKA_STUPEN, 'callback_data': 'stupen'}],
                                    [{'text': KNOPKA_POMOSHCH, 'callback_data': 'help'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}

    @staticmethod
    def knopka_otmeny() -> dict:
        """Под вопросами мастера ввода: отмена одной кнопкой (то же, что /cancel)."""
        return {'inline_keyboard': [[{'text': '✖ Отмена', 'callback_data': 'cancel'}]]}

    # ── небольшое состояние мастера и подтверждения (в bot-state.json, если опрос его передал; без секретов) ──
    def _kv(self, klyuch: str):
        return (self._state if self._state is not None else self._lokal).get(klyuch)

    def _kv_set(self, klyuch: str, znachenie, strogo: bool = False) -> None:
        """`strogo`: не записалось на диск — значение в памяти возвращается как было и исключение идёт наверх (остановка: подтверждение
        расходуется ТОЛЬКО записанным; Codex r6 №2)."""
        hran = self._state if self._state is not None else self._lokal
        if znachenie is None and klyuch not in hran:
            return  # менять нечего — и состояние зря не пишем
        bylo = hran.get(klyuch, _NET_ZNACHENIYA)
        if znachenie is None:
            hran.pop(klyuch, None)
        else:
            hran[klyuch] = znachenie
        if self._state is not None and self._sohranit:
            try:
                self._sohranit(self._state)
            except Exception:  # noqa: BLE001
                if strogo:
                    if bylo is _NET_ZNACHENIYA:
                        hran.pop(klyuch, None)
                    else:
                        hran[klyuch] = bylo
                    raise

    def _master(self) -> dict | None:
        """Живой мастер ввода: не старше 15 минут (чтение, ничего не меняет). Внутри обработки одного обновления — один снимок."""
        if self._zamorozhen is not _NET_ZNACHENIYA:
            return self._zamorozhen
        mst = self._kv('master')
        if mst and self.sejchas().timestamp() - mst.get('ts', 0) <= MASTER_ZHIVET_S:
            return mst
        return None

    def _zapushcheno_dva(self, obnovit: bool = False) -> tuple[str, str]:
        """(экран, «Подробнее») кнопки «Что запущено»: узким ключом сторожа, только чтение (Resource Graph + Cost Management); GPT за сегодня — по журналу
        вызовов, вчера и дни — из таблицы ступени. Одно чтение на оба текста, держим 5 минут."""
        sejchas = self.sejchas()
        k = getattr(self, '_zp_kesh', None)
        if k and not obnovit and 0 <= sejchas.timestamp() - k[0] < ZAPUSHCHENO_KESH_S:
            return k[1], k[2]
        uz = uzkij_iz_fajla(self.klyuch_file)
        if not uz:
            t = f'Ключа у сторожа нет — смотреть нечем. Нажмите «{KNOPKA}».'
            return t, t
        self._sekret(uz['secret'])
        az = Azure(uz['tenant'], uz['client'], uz['secret'], self.net, self.spat)
        sub = uz['sub']
        oblast = f'/subscriptions/{sub}' if uz['cost'] == 'subscription' else f'/subscriptions/{sub}/resourceGroups/{self.gruppy[0]}'
        try:
            london = sejchas.astimezone(_LONDON or timezone.utc)
            tabl = CZ.chitat_tablicu(STUPEN_PAPKA)
            try:
                tv = datetime.fromtimestamp(os.stat(os.path.join(STUPEN_PAPKA, 'den_servis.json')).st_mtime, london.tzinfo).strftime('%H:%M')
            except OSError:
                tv = None
            ekr, podr = CZ.ekran_i_podrobnee(az, sub, 'подписка' if uz['read'] == 'subscription' else 'группы RemLab', oblast, london,
                                             CZ.gpt_za_den(ZHURNAL_RASHODA, london.date()), tabl.get((london.date() - timedelta(days=1)).isoformat()),
                                             ZAPUSHCHENO_KESH_FAJL, tabl, tv)
            ekr, podr = skryt(ekr, self._sekrety), skryt(podr, self._sekrety)
            if '(сейчас не ответил)' not in ekr:       # запасной экран пять минут не держим: следующее нажатие снова спросит Azure
                self._zp_kesh = (sejchas.timestamp(), ekr, podr)
            return ekr, podr
        except (Otkaz, CZ.NeChitaetsya) as e:
            t = skryt('❗ Не смог посмотреть: ' + str(e), self._sekrety)
            return t, t
        except Exception as e:  # noqa: BLE001
            self._zhurnal('sboj', kod=type(e).__name__, shag='zapushcheno')
            t = '❗ Не смог посмотреть: сбой связи с Azure, попробуйте через минуту.'
            return t, t
        finally:
            self._zabyt(uz['secret'])
            uz = az = None

    def zapushcheno(self) -> str:
        """Экран «Что запущено» (текст)."""
        return self._zapushcheno_dva()[0]

    @staticmethod
    def knopki_zapushcheno(podrobno: bool) -> dict:
        if podrobno:
            return {'inline_keyboard': [[{'text': '← Назад', 'callback_data': 'zapushcheno'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}
        return {'inline_keyboard': [[{'text': 'ℹ️ Подробнее', 'callback_data': 'zapushcheno_inf'}, {'text': '🔄 Обновить', 'callback_data': 'zapushcheno_obn'}],
                                    [{'text': KNOPKA_STUPEN, 'callback_data': 'stupen'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}

    @staticmethod
    def knopki_statistiki(podrobno: bool) -> dict:
        if podrobno:
            return {'inline_keyboard': [[{'text': '← Назад', 'callback_data': 'stupen'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}
        return {'inline_keyboard': [[{'text': 'ℹ️ Подробнее', 'callback_data': 'stupen_inf'}, {'text': KNOPKA_ZAPUSHCHENO, 'callback_data': 'zapushcheno'}],
                                    [{'text': '🏠 Меню', 'callback_data': 'menu'}]]}

    def _zapushcheno_holodnoe(self, obnovit: bool) -> bool:
        """Экрану «Что запущено» придётся идти в Azure (до 20 с с повторами): кеша на 5 минут нет или нажато «Обновить»."""
        k = getattr(self, '_zp_kesh', None)
        return bool(obnovit or not k or not 0 <= self.sejchas().timestamp() - k[0] < ZAPUSHCHENO_KESH_S)

    def _fonom(self, chto: str, obnovit: bool = False) -> bool:
        """Прочитать Azure в фоне (`zp` — «Что запущено», `sv` — «Сервисы»); основной опрос не ждёт. Уже идёт чтение этого вида — второе не запускаем.
        Результат — в кеши бота (`_zp_kesh`/`_zp_poslednee`, `_sv_model`); сбой — в журнал, бот живёт. Возвращает True, если поток запущен."""
        potoki = self.__dict__.setdefault('_fon_potoki', {})
        t0 = potoki.get(chto)
        if t0 is not None and t0.is_alive():
            return False

        def rabota():
            with self._AZ_LOCK:
                try:
                    if chto == 'zp':
                        ekr, podr = self._zapushcheno_dva(obnovit)
                        self._zp_poslednee = (self.sejchas().timestamp(), ekr, podr)
                    else:
                        m = self._dannye_ekrana(obnovit)
                        self._sv_model = (self.sejchas().timestamp(), m)
                except Exception as e:  # noqa: BLE001 — фон не должен ронять бота
                    self._zhurnal('sboj', kod=type(e).__name__, shag='fon_' + chto)

        t = threading.Thread(target=rabota, name='azure-fon-' + chto, daemon=True)
        potoki[chto] = t
        t.start()
        return True

    def _progrev_po_vremeni(self) -> None:
        """Раз в `FON_PROGREV_S` (и сразу после запуска) читаем оба экрана в фоне: кнопка находит свежие данные и отвечает за доли секунды."""
        if not self.FON:
            return
        t, last = self.sejchas().timestamp(), self.__dict__.get('_fon_progrev')
        if last is not None and 0 <= t - last < self.FON_PROGREV_S:
            return
        self._fon_progrev = t
        self._fonom('zp', True)
        self._fonom('sv', True)

    def _kogda_dannye(self, ts: float) -> str:
        return datetime.fromtimestamp(ts, _LONDON or timezone.utc).strftime('%H:%M')

    def _fon_primechanie(self, ts: float) -> str:
        return f'\n\n<i>Данные от {self._kogda_dannye(ts)} — обновляю в фоне. Нажмите «🔄 Обновить» через ~20 секунд.</i>'

    def _fon_schitayu(self, cq: dict | None) -> None:
        """Первых данных ещё нет (бот только запущен): сразу отвечаем, не ждём Azure."""
        t, mk = '⏳ <b>Читаю Azure…</b>\nПервые данные будут через ~20 секунд — нажмите «🔄 Обновить». Остальные кнопки работают.', \
            {'inline_keyboard': [[{'text': '🔄 Обновить', 'callback_data': 'zapushcheno_obn'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}
        if cq is None:
            self.otvet(t, parse_mode='HTML', reply_markup=mk)
        else:
            self.pravit(cq, t, mk)

    def schitayu(self, cq: dict) -> None:
        """Ответ на нажатие сразу (владелец TG 709, 29.12: кнопки «не нажимаются или тормозят»): то же сообщение правится на «⏳ Считаю…» до того,
        как бот пойдёт в Azure. Остальные кнопки отвечают после того, как бот закончит (опрос однопоточный) — поэтому говорим об этом."""
        with contextlib.suppress(Exception):
            self.pravit(cq, '⏳ <b>Считаю…</b>\nЧитаю расход и ресурсы в Azure — до 20 секунд. Другие кнопки ответят сразу после этого.',
                        {'inline_keyboard': [[{'text': '🏠 Меню', 'callback_data': 'menu'}]]})

    def pokazat_zapushcheno(self, cq: dict | None, podrobno: bool = False, obnovit: bool = False) -> None:
        """Кнопка — правка того же сообщения, команда /zapushcheno — новое."""
        prim = ''
        if self.FON and self._zapushcheno_holodnoe(obnovit):
            self._fonom('zp', obnovit)                       # читаем в фоне; кнопка отвечает сразу тем, что есть
            k = getattr(self, '_zp_kesh', None) or getattr(self, '_zp_poslednee', None)
            if not k:
                self._fon_schitayu(cq)
                return
            ekr, podr, prim = k[1], k[2], self._fon_primechanie(k[0])
        else:
            if cq is not None and self._zapushcheno_holodnoe(obnovit):
                self.schitayu(cq)
            ekr, podr = self._zapushcheno_dva(obnovit)
        t, mk = CZ.v_html(podr if podrobno else ekr) + prim, self.knopki_zapushcheno(podrobno)
        if cq is None:
            self.otvet(t, parse_mode='HTML', disable_web_page_preview=True, reply_markup=mk)
        else:
            self.pravit(cq, t, mk)

    def pokazat_statistiku(self, cq: dict | None, imya: str | None = None) -> None:
        """«📊 Статистика» (Z182): ТОЛЬКО файл снимка расхода (его раз в час пишет сторож-читатель), в Azure не ходит. `imya` — карточка одного сервиса."""
        sejchas = self.sejchas()
        sn = SR.chitat(SNIMOK_FAJL)
        vnesh = ST.chitat_vnesh(self._salad_fajl())
        if imya is None:
            try:
                mes = CZ.mesyac_blok(CZ.chitat_tablicu(STUPEN_PAPKA))
            except Exception:  # noqa: BLE001 — таблицы нет или не читается: экран всё равно покажем
                mes = ['', '**За месяц — таблицу расхода не прочитал**']
            t, mk = ST.ekran(sn, sejchas, vnesh, mes), ST.knopki(sn)
        else:
            t, mk = (ST.kartochka(sn, imya, sejchas), ST.knopki_kartochki()) if sn else (ST.ekran(None, sejchas, vnesh), ST.knopki(None))
        t = CZ.v_html(skryt(t, self._sekrety))
        if cq is None:
            self.otvet(t, parse_mode='HTML', disable_web_page_preview=True, reply_markup=mk)
        else:
            self.pravit(cq, t, mk)

    @staticmethod
    def _salad_fajl() -> str:
        return os.environ.get('GUARD_SALAD_CLORE') or os.path.join(STUPEN_PAPKA, SALAD_FAJL_NAME)

    def napominanie_salad(self, state: dict) -> None:
        """Z163-n1: ❗ ворот Salad (вторая живая машина, расход за сутки выше порога, остаток, слепота API) — владельцу в этот бот; не чаще раза в 2 часа на вид,
        прошло в норму — сбрасывается. Плюс «счётчик молчит»: файл есть, но старше 40 минут. Бот сам Salad не читает — только файл счётчика; нет файла — молчим."""
        vnesh = ST.chitat_vnesh(self._salad_fajl())
        if not vnesh:
            return
        sejchas = self.sejchas()
        _t, staryj = ST.vnesh_vozrast(vnesh, sejchas)
        aktivnye = {k: v for k, v in (vnesh.get('vorota') or {}).items() if isinstance(v, str)} if not staryj else {}
        if staryj:
            aktivnye['schetchik_molchit'] = (f'❗ Счётчик Salad молчит: последний тик {ST.kogda(_t)} (Лондон). Сколько машин Salad и денег идёт сейчас — не знаю. '
                                             'Скажите директору: таймер remlab-salad-nochnoj на pakardev.')
        bylo = state.setdefault('salad_vorota', {})
        t = sejchas.timestamp()
        for k in list(bylo):
            if k not in aktivnye:
                del bylo[k]
        for k, tekst in aktivnye.items():
            if t - float(bylo.get(k, 0)) >= SALAD_POVTOR_S:
                if self.otvet(skryt(tekst, self._sekrety), reply_markup={'inline_keyboard': [[{'text': KNOPKA_STATISTIKA, 'callback_data': 'statistika'}]]}):
                    bylo[k] = t

    def pokazat_esche(self, cq: dict | None) -> None:
        """«⋯ Ещё»: редкие кнопки одним экраном."""
        t = 'Ещё\nКлюч Azure, сторож, тревоги, проверка ключа, ступень Microsoft, помощь.'
        if cq is None:
            self.otvet(t, reply_markup=self.knopki_esche())
        else:
            self.pravit(cq, t, self.knopki_esche())

    def pokazat_ostanovku(self, cq: dict | None) -> None:
        """«⛔ Остановить сервис»: список сервисов с кнопками (Z182-Г — в следующем шаге) и красная «Остановить всё» с прежним подтверждением."""
        t, mk = self.ekran_ostanovki()
        if cq is None:
            self.otvet(t, reply_markup=mk)
        else:
            self.pravit(cq, t, mk)

    def ekran_ostanovki(self) -> tuple[str, dict]:
        """«⛔ Остановить сервис»: кнопка на каждый сервис (⛔ — остановить, ▶️ — включить обратно) и красная «Остановить ВСЁ» (прежнее подтверждение)."""
        menyu = {'text': '🏠 Меню', 'callback_data': 'menu'}
        vse = {'text': '🔴 Остановить ВСЁ', 'callback_data': 'stop'}
        p, prichina = self._tekushchie_porogi()
        if not p:
            return (f'⛔ <b>Остановить сервис</b>\n❗ Файл порогов не прочитал: {SE.e(prichina)}. Остановить отдельный сервис не смогу — скажите директору. '
                    'Кнопка «Остановить ВСЁ» работает отдельно.'), {'inline_keyboard': [[vse], [menyu]]}
        stoyat = [k for k in NAZVANIYA_PEREKLYUCHATELEJ if not P.servis_vklyuchen(p, k)]
        puls, _svezho = self._puls_svezhij()
        rezhim = (puls or {}).get('rezhim')
        stroki = ['⛔ <b>Остановить сервис</b>',
                  'Нажмите сервис — спрошу подтверждение. Данные и диски не удаляются. Сколько сервис стоит — в «📊 Статистике».',
                  ('Остановлены сейчас: ' + ', '.join(NAZVANIYA_PEREKLYUCHATELEJ[k] for k in stoyat) + ' (▶️ — включить обратно, вступит через 15 минут).') if stoyat
                  else 'Остановленных сервисов нет.']
        boevaya = (puls or {}).get('ostanovki') == 'boevye'
        if boevaya:
            stroki.append('🛡 Боевая остановка ВКЛЮЧЕНА: остановленное здесь сторож выключает по-настоящему (сервисы плана и CPU-машина), в течение минуты. Прод-сайт и закреплённая Salad не гасятся никогда.')
        elif rezhim == 'chitat':
            stroki.append('⚠️ Сторож сейчас только читает: остановка закрывает НОВЫЕ заказы сервиса у контроллера, а то, что уже работает, сторож пока не выключает. Включить боевую остановку — кнопка ниже.')
        elif rezhim is None:
            stroki.append('⚠️ Режим сторожа не вижу — не знаю, выключит ли он то, что уже работает.')
        z = self._ozhidayushchaya()
        if z and str(z.get('imya', '')).startswith(SERVIS_PREFIKS):
            stroki.append(f'⏳ Ждёт 15 минут: {SE.e(PODPISI_POROGOV[z["imya"]][0])} → {pokazat_chislo(z["stalo"])}, вступит в {self._hhmm(z["kogda"])}')
        ryady, ryad = [], []
        for k, n in NAZVANIYA_PEREKLYUCHATELEJ.items():
            ryad.append({'text': (f'▶️ {n}' if k in stoyat else f'⛔ {n}'), 'callback_data': SV_CB + k})
            if len(ryad) == 2:
                ryady.append(ryad)
                ryad = []
        if ryad:
            ryady.append(ryad)
        zhdet = (puls or {}).get('progon_zhdet')
        if isinstance(zhdet, dict) and not P.servis_vklyuchen(p, 'cpu') and not P.cpu_vo_progon(p):
            stroki.append(f'⚠️ CPU-машина {SE.e(str(zhdet.get("resurs", ""))[:40])} остановлена кнопкой, но на ней идёт прогон — сторож её не тронул.')
            ryady.append([{'text': '⚠️ Всё равно остановить CPU', 'callback_data': FL_CB + 'cpu_vo_progon'}])
        ryady.append([{'text': ('↩️ Выключить боевую остановку' if P.boevoj_ostanovka(p) else '🛡 Включить боевую остановку'), 'callback_data': FL_CB + 'boevoj_ostanovka'}])
        ryady.append([vse])
        ryady.append([menyu])
        return '\n'.join(stroki), {'inline_keyboard': ryady}

    def predlozhit_servis(self, sv: str, cq: dict | None) -> None:
        """Кнопка сервиса: включён — предлагаем остановить, остановлен — включить; дальше обычное «было → станет» с подтверждением."""
        if sv not in P.SERVISY_IMENA or sv not in NAZVANIYA_PEREKLYUCHATELEJ:
            self._snyat_chasiki('Такого сервиса нет')
            return
        p, prichina = self._tekushchie_porogi()
        if not p:
            self.otvet(f'❗ Менять нечего: {prichina}. Скажите директору.', reply_markup=self.knopki())
            return
        self._kv_set('porog_vvod', None)
        mid = ((cq or {}).get('message') or {}).get('message_id')
        self.predlozhit_porog(SERVIS_PREFIKS + sv, not P.servis_vklyuchen(p, sv), mid=mid)

    @staticmethod
    def _flag_slovom(x) -> str:
        return 'включено' if x is True else 'выключено'

    @staticmethod
    def _flag_posledstvie(imya: str, novoe) -> str:
        if imya == 'boevoj_ostanovka':
            return ('Сторож в течение минуты начнёт НАСТОЯЩИМИ остановками: то, что вы выключили кнопкой «⛔», будет остановлено (данные и диски не удаляются). Видеокарты, GPT и остальное — по-прежнему только полный боевой режим.'
                    if novoe else 'Сторож снова только читает: выключенные сервисы закрывают лишь новые заказы, работающее не останавливается.')
        return ('Если вы остановили CPU-машину, сторож остановит её даже посреди прогона. Слово сгорает, когда вы включите CPU обратно.' if novoe
                else 'CPU-машину во время прогона сторож не тронет — только когда она простаивает.')

    def predlozhit_flag(self, fl: str, cq: dict | None) -> None:
        """Кнопка флага на экране «Остановить сервис»: «было → станет» с «✅ Подтвердить» (два минуты, один раз) — как у порога."""
        p, prichina = self._tekushchie_porogi()
        if not p:
            self.otvet(f'❗ Менять нечего: {prichina}. Скажите директору.', reply_markup=self.knopki())
            return
        self._kv_set('porog_vvod', None)
        self.predlozhit_porog(fl, not poluchit_porog(p, fl), mid=((cq or {}).get('message') or {}).get('message_id'))

    def _tekst_pravki_servisa(self, podpis: str, novoe, imya: str = '') -> str:
        """Вопрос под кнопкой «⛔ сервис» и флагов: что будет, если подтвердить; честно про режим сторожа."""
        if imya in FLAGI:
            return (f'{"🛡" if novoe else "↩️"} <b>{SE.e(podpis)}: {"включить" if novoe else "выключить"}?</b>\n' + SE.e(self._flag_posledstvie(imya, novoe))
                    + '\nВступит сразу, откатить можно здесь же.')
        if novoe:
            return (f'▶️ <b>Включить: {SE.e(podpis)}?</b>\nСервис снова можно будет заказывать. Это ослабляет защиту, поэтому вступит через 15 минут, '
                    f'в {self._hhmm(self.sejchas().timestamp() + POROG_ZADERZHKA_S)}. До этого можно отменить.')
        puls, _svezho = self._puls_svezhij()
        rezhim = (puls or {}).get('rezhim')
        boevaya = (puls or {}).get('ostanovki') == 'boevye'
        kak = ('Боевая остановка включена: сторож остановит и то, что уже работает, в течение минуты.' if boevaya else
               'Сторож сейчас только читает — он не выключит то, что уже работает; закрою только новые заказы.' if rezhim == 'chitat' else
               'Сторож выключит то, что от него уже работает.' if rezhim else 'Режим сторожа не вижу — не знаю, выключит ли он то, что уже работает.')
        cpu = (' Если на CPU-машине идёт прогон, сторож не остановит её без вашего «Всё равно остановить» — спрошу отдельно.' if imya == SERVIS_PREFIKS + 'cpu' and boevaya else '')
        return (f'⛔ <b>Остановить: {SE.e(podpis)}?</b>\nКонтроллер перестанет принимать заказы этого сервиса. {kak}{cpu} Данные и диски не удаляются. '
                'Остановка вступит сразу; включить обратно можно здесь же — через 15 минут.')

    def pokazat_stupen(self, cq: dict | None, podrobno: bool = False) -> None:
        """«📈 Ступень Microsoft» (прежняя «Статистика», Z172): только чтение таблицы ступени (`den_servis.json`), в Azure не ходит."""
        london = self.sejchas().astimezone(_LONDON or timezone.utc)
        tabl = CZ.chitat_tablicu(STUPEN_PAPKA)
        t = CZ.v_html(CZ.podrobnee_statistiki(tabl) if podrobno else CZ.ekran_statistiki(tabl, london))
        mk = self.knopki_statistiki(podrobno)
        if cq is None:
            self.otvet(t, parse_mode='HTML', disable_web_page_preview=True, reply_markup=mk)
        else:
            self.pravit(cq, t, mk)

    @staticmethod
    def lichno_ot_vladelca(m: dict) -> bool:
        ot, chat = (m.get('from') or {}).get('id'), m.get('chat') or {}
        return ot == VLADELEC and chat.get('id') == VLADELEC and chat.get('type') == 'private'

    @staticmethod
    def ot_vladelca(m: dict) -> bool:
        """Своё сообщение владельца в личном чате (пересланное — не своё: ключ из него не принимаем)."""
        return Bot.lichno_ot_vladelca(m) and not m.get('forward_origin') and not m.get('forward_from')

    def tolko_udalit(self, m: dict) -> bool:
        """Сообщение владельца, которое нельзя принимать как ключ, но в чате ему оставаться нельзя: пересланное с секретом, команда с «хвостом»,
        текст с длинной строкой-секретом внутри (кавычки, «Value: …», пояснение). Только удаление, в Azure не идём (Codex r7 [критично] №1)."""
        tekst = (m.get('text') or m.get('caption') or '').strip()
        if not tekst or not self.lichno_ot_vladelca(m) or tekst in KOMANDY:
            return False
        peresl = bool(m.get('forward_origin') or m.get('forward_from'))
        komanda_s_hvostom = tekst.startswith('/')  # «/klyuch tenant=… password=…» — только удаление, как пересланное (Codex r8)
        return pohozh_na_sekret_v_tekste(tekst) or ((peresl or komanda_s_hvostom) and pohozh_na_klyuch(tekst))

    def udalit_sekretnoe(self, m: dict) -> None:
        mid = m.get('message_id')
        udaleno = self.udalit(mid, uzhe_net=False)
        self._dolg(mid, not udaleno)
        self.otvet('Это сообщение похоже на секрет, поэтому ' + ('я его удалил из чата' if udaleno else
                   'удалить не вышло — удалите его сами (долгое нажатие → Удалить), я буду пробовать ещё') +
                   '. В Azure ничего не отправлял. Чтобы отдать ключ, нажмите «' + KNOPKA + '» и идите по шагам: пересылать ключ и писать его после команды не нужно.',
                   reply_markup=self.knopki())

    def klyuch_li(self, m: dict) -> bool:
        """Это сообщение пойдёт в приём ключа (obrabotat → prinyat_klyuch): секрет на шаге 3 мастера — любое слово не-команда;
        на шагах 1–2 мастера — только если вставлен ключ целиком (со словом secret/password), а голый ID — это ответ мастеру."""
        tekst = m.get('text') or m.get('caption') or ''
        if not self.ot_vladelca(m) or tekst.strip() in KOMANDY or tekst.strip().startswith('/'):
            return False  # команда с «хвостом» никогда не приём ключа: её секрет только удаляется (tolko_udalit)
        mst = self._master()
        if mst and mst.get('shag') == 'secret':
            return bool(tekst.strip()) and not tekst.strip().startswith('/')
        if mst and mst.get('shag') in ('app', 'tenant'):
            return bool(re.search(r'secret|password', tekst, re.I))
        return pohozh_na_klyuch(tekst) or self.golyj_sekret(tekst)

    @staticmethod
    def golyj_sekret(tekst: str) -> bool:
        """Голая строка вида секрета Azure (20–128 знаков без пробелов, не ID): мастер уже закончился/не начат, второе сообщение подряд,
        просроченный мастер — всё равно секрет: сообщение удаляется, в Azure не идём (Codex r6 [критично] №1)."""
        t = tekst.strip()
        return bool(SEKRET.match(t)) and not GUID.match(t) and pohozh_na_sekret_v_tekste(t)

    def otvet_mastera(self, m: dict) -> bool:
        """Сообщение-ответ на шаге 1–2 мастера (ID): оно тоже может оказаться секретом — удаление ставится в долг ДО подтверждения offset."""
        tekst = (m.get('text') or m.get('caption') or '').strip()
        mst = self._master()
        return bool(tekst and self.ot_vladelca(m) and tekst not in KOMANDY and not tekst.startswith('/')
                    and mst and mst.get('shag') in ('app', 'tenant'))

    def privet(self) -> None:
        self.otvet(PRIVET_TEKST, reply_markup=self.knopki())

    def nachat_master(self) -> None:
        self._kv_set('master', {'shag': 'app', 'ts': self.sejchas().timestamp()})
        self.otvet('Шаг 1 из 3. Пришлите ID приложения — в портале Azure: Microsoft Entra ID → App registrations → remlab-guard → '
                   '«Application (client) ID». Это не секрет; сообщение я сразу удалю. Отменить — кнопка ниже или /cancel.',
                   reply_markup=self.knopka_otmeny())

    def shag_id(self, m: dict, tekst: str) -> None:
        """Шаги 1–2 мастера: ID приложения и каталога. Сообщение удаляется сразу (не удалилось — долг удаления, как у ключа)."""
        mid = m.get('message_id')
        udaleno = self.udalit(mid, uzhe_net=False)
        if udaleno:
            self._dolg(mid, False)  # долг записан в opros заранее (вместе с offset) — удалено, долг снят
        else:
            self._dolg(mid, True)
        mst = self._master()
        znach = tekst.strip()
        plokho = '' if udaleno else ' Удалить ваше сообщение не вышло — удалите его сами (долгое нажатие → Удалить).'
        if not mst:
            self.otvet(f'Ввод данных не начат (или прошло больше 15 минут). Нажмите «{KNOPKA}».' + plokho, reply_markup=self.knopki())
            return
        if not GUID.match(znach):
            self.otvet('Это не похоже на ID: нужен набор вида 8-4-4-4-12 символов, например 3f2504e0-4f89-11d3-9a0c-0305e82c3301. '
                       'Пришлите ещё раз или нажмите «Отмена».' + plokho, reply_markup=self.knopka_otmeny())
            return
        if mst['shag'] == 'app':
            self._kv_set('master', {'shag': 'tenant', 'app': znach, 'ts': self.sejchas().timestamp()})
            self.otvet('Шаг 2 из 3. Пришлите ID каталога — «Directory (tenant) ID» на той же странице приложения.' + plokho,
                       reply_markup=self.knopka_otmeny())
        else:
            self._kv_set('master', {'shag': 'secret', 'app': mst['app'], 'tenant': znach, 'ts': self.sejchas().timestamp()})
            self.otvet('Шаг 3 из 3. Пришлите секрет — колонка «Value» (НЕ «Secret ID») у секрета приложения в Certificates & secrets. '
                       'Я удалю сообщение сразу, на экран секрет не вернётся. Отменить — кнопка ниже или /cancel.' + plokho,
                       reply_markup=self.knopka_otmeny())

    def spravka(self) -> str:
        return ('Что здесь делают:\n'
                f'• «{KNOPKA_STATISTIKA}» — какие сервисы работают, сколько потрачено сегодня, вчера и за 7 дней по каждому (расчёт по нашему учёту, «≈»). Данные обновляются раз в час, на экране всегда «по состоянию на …»; кнопка с названием сервиса — расход по дням.\n'
                f'• «{KNOPKA_POROGI}» — на каких числах сторож гасит машины и снимает право. Здесь же меняются: нажмите порог, пришлите число, затем «✅ Подтвердить» (2 минуты, один раз); или /set имя число.\n'
                f'• «{KNOPKA_STOP_SERVISA}» — выбрать сервис и остановить его (с подтверждением); внутри красная кнопка «{KNOPKA_STOP}» — снять у контроллера право создавать новое и погасить машины и задачи (данные не удаляются).\n'
                f'• «{KNOPKA_ESCHE}» — «{KNOPKA}» (бот по шагам спросит ID приложения, ID каталога и секрет; каждое сообщение удаляется сразу), «{KNOPKA_STORAZH}» (жив ли сторож, режим), «{KNOPKA_TREVOGI}» (что сторож делал за 7 дней), «{KNOPKA_PROVERKA}» (войти ключом сторожа и прочитать группу; ничего не меняет), «{KNOPKA_STUPEN}» (сколько сервисов прошли порог 1,3 долл. в день), «{KNOPKA_POMOSHCH}».\n'
                f'Команды для директора (в меню их нет, в Azure ходят сами): /status, /zapushcheno, /servisy.\n\n'
                'Где взять данные: портал Azure → Microsoft Entra ID → App registrations → remlab-guard. '
                'ID приложения и ID каталога — на первой странице; секрет — Certificates & secrets → New client secret → колонка Value '
                '(она видна только сразу после создания). Бот проверяет вход, права и закрытость ключа; всё лишнее у ключа он снимает сам.\n'
                'Чего бот не видит: обычную роль Contributor, выданную другому входу на отдельном ресурсе соседней группы, — такие назначения '
                'смотрите в портале (Access control → Role assignments).')

    def obrabotat(self, upd: dict, klyuch: bool | None = None, udalit_tolko: bool | None = None) -> None:
        """`klyuch` — решение, принятое при отметке offset (opros): классифицируем сообщение ОДИН раз, иначе мастер, истёкший между двумя
        проверками, превращал секрет в «не понял» без удаления (Codex r6 №1)."""
        if upd.get('callback_query'):
            self.nazhatie(upd['callback_query'])
            return
        m = upd.get('message') or upd.get('edited_message')
        if not m:
            return
        if udalit_tolko is None:  # прямой вызов (не из opros): то же решение, что принял бы opros
            udalit_tolko = (not (self.klyuch_li(m) if klyuch is None else klyuch)) and not self.otvet_mastera(m) and self.tolko_udalit(m)
        if udalit_tolko:
            self.udalit_sekretnoe(m)
            return
        if not self.ot_vladelca(m):
            ot, chat = (m.get('from') or {}).get('id'), m.get('chat') or {}
            self.log('chuzhoj', from_id=ot, chat_type=chat.get('type'))  # тишина: ни ответа, ни текста в журнале
            return
        tekst = m.get('text') or m.get('caption') or ''
        t = tekst.strip()
        if t in ('/start', '/menu'):
            self.menyu()
            self._kv_set('master', None)
            self.privet()
            return
        if t in ('/klyuch', KNOPKA, KNOPKA_STARAYA):
            self.menyu()
            self.nachat_master()
            return
        if t == '/cancel':
            self.otmena_vvoda()
            return
        if t in ('/zapushcheno', KNOPKA_ZAPUSHCHENO):
            self.pokazat_zapushcheno(None)
            return
        if t in ('/statistika', KNOPKA_STATISTIKA):
            self.pokazat_statistiku(None)
            return
        if t in ('/stupen', KNOPKA_STUPEN):
            self.pokazat_stupen(None)
            return
        if t in ('/esche', KNOPKA_ESCHE):
            self.pokazat_esche(None)
            return
        if t in ('/ostanovit', KNOPKA_STOP_SERVISA):
            self.pokazat_ostanovku(None)
            return
        if t in ('/status', KNOPKA_STATUS):
            self.otvet(self.sostoyanie(), reply_markup=self.knopki())
            return
        if t in ('/porogi', KNOPKA_POROGI):
            self.pokazat_porogi()
            return
        if t in ('/servisy', KNOPKA_SERVISY):
            self.pokazat_servisy(None)
            return
        if t in ('/trevogi', KNOPKA_TREVOGI):
            self.pokazat_trevogi(None)
            return
        for komanda, knopka, ekran in (('/storozh', KNOPKA_STORAZH, self.storozh), ('/proverka', KNOPKA_PROVERKA, self.proverka)):
            if t in (komanda, knopka):
                self.otvet(ekran(), reply_markup=self.knopki())
                return
        if t in ('/stop', KNOPKA_STOP):
            self.prosit_stop()
            return
        if t == '/set' or t.startswith('/set '):
            self.komanda_set(t)
            return
        if t in ('/help', KNOPKA_POMOSHCH):
            self.otvet(self.spravka(), reply_markup=self.knopki())
            return
        if klyuch is None:
            klyuch = self.klyuch_li(m)
        if not klyuch and self.prinyat_chislo_porogu(t):  # ответ на кнопку порога — число
            return
        if klyuch:
            mst = self._master()
            self._kv_set('master', None)  # любой приём ключа заканчивает мастер (и ключ целиком вместо ID на шагах 1–2)
            golyj = not re.search(r'[{}=:\s]', t)  # голый секрет (в нём нет скобок, «=», «:», пробелов)
            if mst and mst.get('shag') == 'secret' and golyj:  # собираем ключ из шагов мастера
                tekst = json.dumps({'tenant': mst['tenant'], 'appId': mst['app'], 'password': t})
                golyj = False
            self.prinyat_klyuch(m, tekst, golyj_bez_mastera=golyj and self.golyj_sekret(t))
            return
        mst = self._master()
        if mst and mst.get('shag') in ('app', 'tenant'):
            self.shag_id(m, tekst)
            return
        self.otvet(f'Не понял. Нажмите кнопку ниже или /start.', reply_markup=self.knopki())

    def nazhatie(self, cq: dict) -> None:
        """Нажатие кнопки меню. Только владелец в личном чате; остальным — тишина (даже без ответа Telegram)."""
        ot, msg = (cq.get('from') or {}).get('id'), cq.get('message') or {}
        chat = msg.get('chat') or {}
        if not (ot == VLADELEC and chat.get('id') == VLADELEC and chat.get('type') == 'private'):
            self.log('chuzhoj', from_id=ot, chat_type=chat.get('type'))
            return
        d = str(cq.get('data') or '')
        self._cq, self._cq_otvechen = cq, False
        if not d.startswith(('pg_da:', 'pg_net:', 'pg_stop:', 'pg_kda:', 'pg_knet:')):
            self._snyat_chasiki()  # убрать «часики» на кнопке сразу; у подтверждений порогов ответ — со всплывашкой, его даёт сам обработчик
        try:
            self._nazhatie_razbor(cq, d)
        finally:
            self._snyat_chasiki()
            self._cq = None

    def _snyat_chasiki(self, tekst: str | None = None) -> None:
        """Один ответ Telegram на нажатие: пустой («часики» сняты) или со всплывашкой `tekst`; повторный вызов ничего не делает."""
        if getattr(self, '_cq_otvechen', True):
            return
        self._cq_otvechen = True
        with contextlib.suppress(Exception):
            self.tg('answerCallbackQuery', callback_query_id=(self._cq or {}).get('id'), **({'text': tekst} if tekst else {}))

    def _nazhatie_razbor(self, cq: dict, d: str) -> None:
        if d == 'klyuch':
            self.nachat_master()
        elif d == 'status':
            self.otvet(self.sostoyanie(), reply_markup=self.knopki())
        elif d == 'zapushcheno':
            self.pokazat_zapushcheno(cq)
        elif d == 'zapushcheno_inf':
            self.pokazat_zapushcheno(cq, podrobno=True)
        elif d == 'zapushcheno_obn':
            self.pokazat_zapushcheno(cq, obnovit=True)
        elif d == 'statistika':
            self.pokazat_statistiku(cq)
        elif d.startswith(ST.CB_SERVIS):
            self.pokazat_statistiku(cq, d[len(ST.CB_SERVIS):])
        elif d == 'stupen':
            self.pokazat_stupen(cq)
        elif d == 'stupen_inf':
            self.pokazat_stupen(cq, podrobno=True)
        elif d == 'esche':
            self.pokazat_esche(cq)
        elif d == 'ostanovit':
            self.pokazat_ostanovku(cq)
        elif d == 'porogi':
            self.pokazat_porogi(cq)
        elif d == 'pg_ist':
            self.pokazat_istoriyu(cq)
        elif d == 'pg_otm':
            self.porog_otmena_vvoda(cq)
        elif d == 'pg_kr':
            self.vvod_kredita(cq)
        elif d.startswith('pg_kda:'):
            self.kredit_podtverzhden(d.partition(':')[2])
        elif d.startswith('pg_knet:'):
            self.kredit_otmena(d.partition(':')[2])
        elif d == 'servisy':
            self.pokazat_servisy(cq)
        elif d == 'sv_obn':
            self.pokazat_servisy(cq, obnovit=True)
        elif d.startswith('sv:') and d[3:].isdigit() and int(d[3:]) in CZ.PO_NOMERU:
            self.pokazat_servisy(cq, int(d[3:]))
        elif d.startswith('sv_obn:') and d[7:].isdigit() and int(d[7:]) in CZ.PO_NOMERU:
            self.pokazat_servisy(cq, int(d[7:]), obnovit=True)
        elif d == 'sv_ne':
            self.pokazat_servisy(cq, vid='ne')
        elif d.startswith('sv_inf:') and d[7:].isdigit() and int(d[7:]) in CZ.PO_NOMERU:
            self.pokazat_servisy(cq, int(d[7:]), vid='inf')
        elif d == 'menu':
            self.pokazat_menyu(cq)
        elif d.startswith(SV_CB):
            self.predlozhit_servis(d[len(SV_CB):], cq)
        elif d.startswith(FL_CB) and d[len(FL_CB):] in FLAGI:
            self.predlozhit_flag(d[len(FL_CB):], cq)
        elif d.startswith('pg:') and d[3:] in PODPISI_POROGOV and not eto_pereklyuchatel(d[3:]):
            self.vybrat_porog(d[3:])
        elif d.startswith('pg_da:'):
            self.porog_podtverzhden(d.partition(':')[2])
        elif d.startswith('pg_net:'):
            self.porog_otmena(d.partition(':')[2])
        elif d.startswith('pg_stop:'):
            self.porog_otmenit_ozhidayushchuyu(d.partition(':')[2])
        elif d == 'trevogi':
            self.pokazat_trevogi(cq)                                  # кнопка меню: сообщение-меню превращается в экран (на месте)
        elif d.startswith('tr:') and d[3:].isdigit():
            self.pokazat_trevogi(cq, int(d[3:]))                      # «📋 Ещё»
        elif d == 'tr_all':
            self.pokazat_trevogi(None)                                # из самой тревоги — новым сообщением, тревога остаётся
        elif d == 'tr_kak':
            self._ekran(*TE.kak_vernut())
        elif d == 'tr_prov':
            self.proverit_vozvrat(cq)
        elif d in ('storozh', 'proverka'):
            self.otvet(getattr(self, d)(), reply_markup=self.knopki())
        elif d == 'cancel':
            self.otmena_vvoda()
        elif d == 'stop':
            self.prosit_stop()
        elif d.startswith('stop_da'):
            self.stop_podtverzhdeno(d.partition(':')[2])
        elif d.startswith('otmena'):
            zapros, tok = self._kv('stop_do'), d.partition(':')[2]
            if isinstance(zapros, dict) and tok and zapros.get('id') == tok:
                if self._otmenit_stop():
                    self.otvet('Отменил. Ничего не остановлено.', reply_markup=self.knopki())
            else:
                self.otvet('Эта кнопка уже не действует. Ничего не остановлено.', reply_markup=self.knopki())
        elif d == 'help':
            self.otvet(self.spravka(), reply_markup=self.knopki())
        else:
            self.privet()

    def otmena_vvoda(self) -> None:
        """/cancel и кнопка «✖ Отмена»: мастер ввода сброшен, висящий запрос остановки тоже."""
        self._kv_set('master', None)
        self._kv_set('porog_vvod', None)
        self._kv_set('kredit_vvod', None)
        with contextlib.suppress(Exception):
            self._kv_set('kredit_do', None)
            self._kv_set('porog_do', None)
            self._kv_set('porog_zhdet', None, strogo=True)  # /cancel снимает и ждущую 15-минутную смену (отмена — сторона безопасности)
        if self._otmenit_stop():
            self.otvet('Отменил. Ничего не сохранено.', reply_markup=self.knopki())

    def _klyuch_opid(self) -> str:
        return chitat_pole(self.klyuch_file, 'AZURE_KEY_OPID') or ''

    def _otmenit_stop(self) -> bool:
        """Отмена запроса остановки — ТОЛЬКО записанная на диск: иначе после перезапуска старая кнопка «Да» ожила бы (Codex r7 [критично] №2).
        Не записалось — владельцу честно: запрос ещё действует до срока, «Да» не нажимать."""
        try:
            self._kv_set('stop_do', None, strogo=True)
            return True
        except Exception:  # noqa: BLE001
            self._zhurnal('sboj', kod='sostoyanie', shag='otmena')
            self.otvet('❗ Не смог записать отмену. Запрос остановки ещё действует до пяти минут от вопроса — кнопку «Да» не нажимайте; '
                       'отправьте /cancel ещё раз через минуту.', reply_markup=self.knopki())
            return False

    def prosit_stop(self) -> None:
        """Вопрос «Остановить всё?» с ОДНОРАЗОВЫМ номером запроса в кнопках (Codex r6 [критично] №2): старая кнопка новую остановку
        не подтверждает; запрос привязан к текущему ключу сторожа; не записался на диск или вопрос не дошёл — остановки не будет."""
        opid = self._klyuch_opid()  # читаем один раз: проверка и запись в запрос — одно и то же значение (Codex r8)
        if not opid:
            # без номера записи ключа привязать запрос не к чему (два пустых значения «совпали» бы) — Codex r7 №2
            self.otvet(f'Ключа сторожа нет или он без номера записи — останавливать нечем. Нажмите «{KNOPKA}», затем повторите.',
                       reply_markup=self.knopki())
            return
        zapros = {'id': secrets.token_hex(6), 'do': self.sejchas().timestamp() + STOP_ZHIVET_S, 'opid': opid}
        try:
            self._kv_set('stop_do', zapros, strogo=True)
        except Exception:  # noqa: BLE001
            self._zhurnal('sboj', kod='sostoyanie', shag='stop')
            self.otvet('❗ Не смог записать состояние бота — остановку не предлагаю, ничего не сделано. Попробуйте через минуту.',
                       reply_markup=self.knopki())
            return
        dostavleno = self.otvet('⛔ Остановить всё?\nЯ сделаю два шага: (1) сниму у контроллера «remlab-controller» право создавать новое '
                                '(роль Contributor) — вернуть её сможете только вы в портале; (2) выключу все машины и остановлю задачи '
                                'в группе RemLab. Данные и диски не удаляются. Прод-сайт и всё с меткой «remlab-zashchita» не гасится никогда.\nПодтверждение действует 5 минут и работает один раз.',
                                reply_markup={'inline_keyboard': [[{'text': '⛔ Да, остановить', 'callback_data': 'stop_da:' + zapros['id']},
                                                                   {'text': 'Отмена', 'callback_data': 'otmena:' + zapros['id']}]]})
        if not dostavleno:
            self._kv_set('stop_do', None)  # вопроса владелец не видел — подтверждать нечего

    def stop_podtverzhdeno(self, tok: str = '') -> None:
        zapros = self._kv('stop_do')
        if not (isinstance(zapros, dict) and tok and zapros.get('id') == tok):
            self.otvet(f'Эта кнопка уже не действует (запрос другой, использован или отменён). Нажмите «{KNOPKA_STOP}» ещё раз.',
                       reply_markup=self.knopki())
            return
        if self.sejchas().timestamp() > zapros.get('do', 0):
            self._kv_set('stop_do', None)
            self.otvet(f'Подтверждение устарело (прошло больше 5 минут). Нажмите «{KNOPKA_STOP}» ещё раз.', reply_markup=self.knopki())
            return
        if not zapros.get('opid') or zapros.get('opid') != self._klyuch_opid():
            self._kv_set('stop_do', None)
            self.otvet(f'Пока вы думали, ключ сторожа сменился — остановку не делаю. Нажмите «{KNOPKA_STOP}» ещё раз.', reply_markup=self.knopki())
            return
        try:
            self._kv_set('stop_do', None, strogo=True)  # подтверждение расходуется ТОЛЬКО записанным на диск
        except Exception:  # noqa: BLE001
            self._zhurnal('sboj', kod='sostoyanie', shag='stop')
            self.otvet('❗ Не смог записать состояние бота — остановку не выполнял, ничего не изменено. Попробуйте через минуту.',
                       reply_markup=self.knopki())
            return
        self.otvet('⏳ Останавливаю…')
        self.otvet(self.ostanovit_vse(), reply_markup=self.knopki())

    def prinyat_klyuch(self, m: dict, tekst: str, golyj_bez_mastera: bool = False) -> None:
        # 1. удалить сообщение с ключом — ДО любого другого шага; не удалилось — ключ НЕ принимаем (Codex r3 §4)
        udaleno = self.udalit(m.get('message_id'), uzhe_net=False)
        self._zhurnal('udalil' if udaleno else 'ne_udalil', msg=m.get('message_id'))
        try:
            self._etap(etap='udalil' if udaleno else 'ne_udalil')
        except Exception:  # noqa: BLE001 — стадия не записалась: в Azure не идём (Codex r4-2 №4, fail-closed)
            self._zhurnal('sboj', kod='sostoyanie', shag='udalil')
            if not udaleno:
                self._dolg(m.get('message_id'), True)  # ключ остался в чате: долг удаления, даже если стадию записать не вышло (Codex r6 В)
            if self.otvet('❗ Не смог записать состояние бота — ключ НЕ принимаю, в Azure ничего не делал. '
                          + ('' if udaleno else 'Удалите сообщение с ключом в чате сами (долгое нажатие → Удалить). ')
                          + 'Вставьте ключ ещё раз через несколько минут.') or udaleno:
                self._gotovo = True
            return
        if not udaleno:
            # ключ остался в чате: стадию держим, пока не удалим или не скажем владельцу (Codex r4-2 №1) — дальше повтор в opros;
            # и отдельный долг удаления: даже когда владелец знает, бот не бросает сообщение (Codex r5 №1)
            self._dolg(m.get('message_id'), True)
            if self.otvet('❗ Не смог удалить ваше сообщение с ключом — ключ НЕ принимаю, в Azure ничего не делал. Удалите сообщение '
                          'в чате сами (долгое нажатие → Удалить) и вставьте ключ ещё раз.'):
                self._gotovo = True
            return
        self._gotovo = True  # сообщение удалено: дальше любой исход — ответ владельцу в finally
        sekrety: list[str] = []
        az = None
        itog = ''
        bez_fsync = False
        try:
            if golyj_bez_mastera:  # секрет без шагов мастера (мастер не начат, закончился или это второе сообщение подряд): удалён, в Azure не идём
                raise Otkaz(f'это похоже на секрет без шагов: ввод данных не начат или уже закончился. Сообщение удалил. '
                            f'Нажмите «{KNOPKA}» и пройдите шаги (или вставьте ключ целиком одним сообщением)')
            isxodnyj = razobrat(tekst)
            sekrety.append(isxodnyj['secret'])
            self._sekret(isxodnyj['secret'])
            # 2. всё, что проверяется без Azure, — до первого вызова Azure: папка ключа пишется, контроллер закреплён (Codex r3)
            proverit_papku(self.klyuch_file)
            kontroller = zakreplennyj_kontroller(isxodnyj['tenant'], self.kontroller_file, self.kontroller_uid)
            pin = zakreplennyj_klient(self.kontroller_file)  # ОБЯЗАТЕЛЕН (Codex r7): без закреплённого приложения ничего не создаём и не сужаем
            if not (pin and GUID.match(pin)):
                raise Otkaz('в файле владельца не задан GUARD_CLIENT_ID (ID приложения remlab-guard) или он написан неверно — ничего не менял; '
                            'впишите его (инструкция, блок 1) и вставьте ключ ещё раз')
            if pin != isxodnyj['client'].lower():
                raise Otkaz(f'это не то приложение: принимаю ключ только приложения «{IMYA_NA_MESTE}» с закреплённым ID; ничего не менял')
            self.otvet('⏳ Ключ получил, проверяю и делаю узкий ключ для сторожа — до 10 минут.')
            az = Azure(isxodnyj['tenant'], isxodnyj['client'], isxodnyj['secret'], self.net, self.spat)
            az.pri_zapisi = lambda zapisi: self._etap(etap='azure', zapisi=zapisi)  # каждая запись в Azure — в журнал стадии
            sub = vybrat_podpisku(az, isxodnyj['sub'])
            prezhnij = chitat_pole(self.klyuch_file, 'AZURE_CLIENT_ID')
            if prezhnij and prezhnij.lower() == pin:  # после пути (а) в файле лежит закреплённое приложение владельца: это не «наше» (круг 9)
                prezhnij = None
            try:
                uz = sozdat_uzkij(az, sub, self.gruppy, self.sejchas(), prezhnij, kontroller)
            except NetGraph:  # (а) создавать приложения нельзя — сузить сам этот ключ (директор 22.12, ❓8)
                if izmeneno(az.zapisi):  # в (б) уже что-то записали в Graph — на (а) не переходим вслепую
                    raise
                uz = suzit_na_meste(az, sub, self.gruppy, kontroller)
                uz['srok'] = isxodnyj['srok']
            sekrety.append(uz['secret'])
            self._sekret(uz['secret'])
            try:
                proverit_uzkij(uz, self.gruppy, self.net, self.spat)
                # стадия «пишу ключ» с отпечатком файла ДО записи: обрыв между записью и стадией «записан» после перезапуска
                # виден по сменившемуся файлу — не «у сторожа ничего не сохранено» (Codex r4-2 №3)
                opid = uuid.uuid4().hex  # номер записи — и в стадии, и в самом файле (Codex r5 №4): после обрыва видно, ЭТА ли запись в файле
                self._etap(etap='pishu_klyuch', opid=opid, do_zapisi=otpechatok(self.klyuch_file))
                try:
                    zapisat_klyuch(self.klyuch_file, uz, self.gruppy, self.sejchas(), opid)
                except FajlZamenyon:
                    bez_fsync = True  # файл уже новый, на диск не подтверждён: новый секрет НЕ отзываем, старые секреты оставляем
                # `zapisan` — отдельный признак: последующие записи в Azure (отзыв старых секретов) его не сбрасывают (Codex r5 №3)
                self._etap(strogo=False, etap='klyuch_zapisan', zapisan=True)
            except Exception:
                if uz['sposob'] == 'novyj':
                    otozvat(az, uz['app'], [uz['novyj_klyuch']])  # новый секрет не сохранён — отозвать, прежний ключ сторожа цел
                raise
            # ── ключ записан: дальше ничто не превращает успех в «не подошёл» ──
            otozvano = otozvat(az, uz['app'], uz['stare']) if uz['app'] and not bez_fsync else 0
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
            if bez_fsync:
                itog += (' ⚠ Файл ключа записан, но диск не подтвердил запись (fsync папки) — прежние секреты сторожа я НЕ отзывал, '
                         'чтобы он не остался без ключа. Проверьте «Состояние» и вставьте данные ещё раз через несколько минут.')
        except Otkaz as e:
            self._zhurnal('ne_podoshel', prichina=skryt(str(e), self._sekrety), kod=f'zapisej {len(az.zapisi) if az else 0}')
            itog = '❗ Не подошёл: ' + str(e) + '. ' + chto_v_azure(az.zapisi if az else None)
        except Exception as e:  # noqa: BLE001 — любой сбой: без тела и без ключа
            self._zhurnal('sboj', kod=type(e).__name__)
            itog = ('❗ Не вышло: сбой связи с Azure или Telegram. ' + chto_v_azure(az.zapisi if az else None)
                    + ' Попробуйте ещё раз через несколько минут.')
        finally:
            if itog and not self.otvet(itog):
                # сообщение с ключом удалено, а итог владельцу не дошёл: стадию держим вместе с текстом итога (без секретов, прошёл skryt) —
                # повтор при следующем опросе, а не молчание о частично снятых ролях (Codex r5 №6)
                self._gotovo = False
                with contextlib.suppress(Exception):
                    self._etap(strogo=False, etap='itog_ne_doshyol', itog=skryt(itog, self._sekrety))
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

    def _potolki(self) -> tuple[dict | None, str]:
        """Пороги из файла сторожа — те же числа, что у сторожа, после той же проверки. Нет файла или он негоден — (None, причина): зашитых чисел у бота нет,
        показывать «предел 10 долл.» по догадке нельзя (Z113 2.1, P0-3)."""
        return self._tekushchie_porogi()

    def sostoyanie(self) -> str:
        """Кнопка «Состояние»: ключ сторожа, что считает сторож (пульс), деньги за сегодня и месяц с потолками. Только чтение."""
        stroki = ['📊 Состояние', '• Ключ: ' + self.status()]
        por, prichina_porogov = self._potolki()
        if por is None:
            stroki.append(f'❗ Пороги не прочитаны: {prichina_porogov}. Чисел пределов не показываю — зашитых у бота нет; пока так, сторож и контроллер новых заказов не берут.')
        try:
            puls = json.load(open(self.puls_file, encoding='utf-8'))
            ts = datetime.fromisoformat(str(puls['ts']))
            minut = int((self.sejchas() - ts).total_seconds() // 60)
            rezhim = REZHIMY.get(puls.get('rezhim'), 'НЕ ИЗВЕСТЕН')
            sost = self._svyaz(minut)
            stroki.append(f'• Сторож: {sost} (последний пульс {minut} мин назад), режим {rezhim}')
            if puls.get('rezhim') != 'boevoj':
                stroki.append(ZASHCHITA_NE_BOEVAYA)                  # круг 1 Astra, п. 6: в каждой сводке, пока режим не боевой
            stroki.append('• Azure читается' if puls.get('azure_ok') and 0 <= minut <= 10 else '❗ Сторож не читает Azure (или пульс устарел)'
                          + self._prichina_pulsa(puls))
            stroki.append(f'• Сторож насчитал: за час {puls.get("chas", 0)} долл. (предел {por["chas"]}), за сутки {puls.get("sutki", 0)} долл. '
                          f'(мягкий {por["sutki_myagko"]}, жёсткий {por["sutki_zhestko"]})' if por else
                          f'• Сторож насчитал: за час {puls.get("chas", 0)} долл., за сутки {puls.get("sutki", 0)} долл. (пределов нет — пороги не прочитаны)')
            stroki.append('• ' + TE.podpis_schetchika(puls.get('rezhim') != 'boevoj', puls.get('schetchik', 0)) + ('; ❗ право у контроллера уже снято' if puls.get('rol_snyata') else ''))
        except (OSError, ValueError, KeyError, TypeError):
            stroki.append('• Сторож расходов: пульса нет — служба сторожа не запущена (или ещё не записала пульс)')
        uz = uzkij_iz_fajla(self.klyuch_file)
        if uz:
            self._sekret(uz['secret'])
            az = Azure(uz['tenant'], uz['client'], uz['secret'], self.net, self.spat)
            oblast = f'/subscriptions/{uz["sub"]}' if uz['cost'] == 'subscription' else f'/subscriptions/{uz["sub"]}/resourceGroups/{self.gruppy[0]}'
            try:
                r = CZ.rashody(az, oblast, self.sejchas())
                if r.get('oshibka'):
                    stroki.append('• Деньги: ' + str(r['oshibka']))
                else:
                    segodnya = sum(r['segodnya'].values())
                    stroki.append(f'• Деньги по счёту Azure (данные опаздывают до суток): сегодня {segodnya:.2f}, с начала календарного месяца {r["mesyac"]:.2f} '
                                  f'{r.get("valyuta", "USD")}')
                    if por:
                        stroki.append(f'• Пределы сторожа считаются за период кредита (30 дней с его начала, не календарный месяц): '
                                      f'потолок месяца {por["mesyac"]}, аварийный стоп {por["avariya"]} долл.')   # круг 1 Astra, п. 10: два «месяца» не смешиваем
            except Exception as e:  # noqa: BLE001
                self._zhurnal('sboj', kod=type(e).__name__, shag='sostoyanie')
                stroki.append('• Деньги: не смог прочитать (сбой связи с Azure)')
            finally:
                self._zabyt(uz['secret'])
                uz = az = None
        stroki.append(f'Подробный список ресурсов — «{KNOPKA_ZAPUSHCHENO}».')
        return skryt('\n'.join(stroki), self._sekrety)

    @staticmethod
    def _svyaz(minut: int) -> str:
        return ('время пульса впереди часов — не верю пульсу' if minut < -2 else 'на связи' if minut <= 10
                else f'МОЛЧИТ {minut} мин' if minut <= 30 else 'ДАВНО МОЛЧИТ')

    @staticmethod
    def _prichina_pulsa(puls: dict) -> str:
        """Причина «Azure не читается», которую сторож написал словами в пульс (без секретов; бот всё равно прогонит через skryt)."""
        p = puls.get('prichina')
        return f' Причина: {p[:200]}' if isinstance(p, str) and p else ''

    def storozh(self) -> str:
        """Кнопка «Сторож»: жив ли, в каком режиме, читает ли Azure (и если нет — почему), срабатывания за сутки. Только чтение пульса."""
        try:
            puls = json.load(open(self.puls_file, encoding='utf-8'))
            minut = int((self.sejchas() - datetime.fromisoformat(str(puls['ts']))).total_seconds() // 60)
        except (OSError, ValueError, KeyError, TypeError):
            return ('🛡 Сторож\n❗ Пульса нет: служба сторожа не запущена (или ещё не записала пульс). Пока её нет, деньги никто не охраняет. '
                    'Включает службу директор.')
        rezhim = puls.get('rezhim')
        stroki = ['🛡 Сторож', f'• Связь: {self._svyaz(minut)} (последний пульс {minut} мин назад)',
                  f'• Режим: {REZHIMY.get(rezhim, "НЕ ИЗВЕСТЕН")}']
        if rezhim != 'boevoj':
            stroki.append(ZASHCHITA_NE_BOEVAYA)                      # круг 1 Astra, п. 6
        if puls.get('azure_ok') and 0 <= minut <= 10:
            stroki.append('• Azure: читается')
        elif rezhim == 'proba':
            stroki.append('• Azure: не читается — в пробном режиме так и должно быть, сторож туда не ходит')
        else:
            stroki.append('❗ Azure: не читается (или пульс устарел).' + self._prichina_pulsa(puls))
        sha, sha_puls = self._sha_porogov(), puls.get('porogi_sha')
        if sha and isinstance(sha_puls, str) and sha_puls:
            stroki.append('• Пороги: сторож считает по тем же числам, что в файле' if sha == sha_puls else
                          '• Пороги: сторож ещё считает по прежним числам (подхватит новые за минуту; пока контроллер отказывает новым заявкам)')
        stroki.append('• ' + TE.podpis_schetchika(puls.get('rezhim') != 'boevoj', puls.get('schetchik', 0))
                      + ('' if puls.get('rezhim') != 'boevoj' else ' (на третьем у контроллера снимается право создавать машины)'))
        if puls.get('rol_snyata'):
            stroki.append('❗ Право у контроллера уже снято. Вернуть может только владелец: портал Azure → группа RemLab → Access control (IAM) → '
                          'Add role assignment → Contributor → remlab-controller.')
        stroki.append(f'• Насчитал: за час {puls.get("chas", 0)} долл., за сутки {puls.get("sutki", 0)} долл.')
        stroki.append(f'Что сторож говорил — «{KNOPKA_TREVOGI}»; его пороги — «{KNOPKA_POROGI}»; работает ли ключ — «{KNOPKA_PROVERKA}».')
        return skryt('\n'.join(stroki), self._sekrety)

    def _zapisi_trevog(self) -> tuple[list | None, str]:
        """Записи журнала тревог за 7 дней (свежее из существующих журналов; в пробе и после боевой установки они в разных папках).
        (None, 'net') — журнала нет; (None, 'oshibka') — не читается. Только чтение файла."""
        put, vremya = None, -1.0
        for p in self.alerts_files:
            with contextlib.suppress(OSError):
                m = os.stat(p).st_mtime
                if m > vremya:
                    put, vremya = p, m
        if not put:
            return None, 'net'
        try:
            with open(put, 'rb') as f:
                razmer = f.seek(0, 2)
                f.seek(max(0, razmer - ZHURNAL_TREVOG_BAJT))
                syrye = f.read().decode('utf-8', errors='replace')
        except OSError:
            return None, 'oshibka'
        return TE.zapisi_iz_zhurnala(syrye, self.sejchas(), razmer > ZHURNAL_TREVOG_BAJT), ''

    def pokazat_trevogi(self, cq: dict | None, pokazat: int = TE.NA_STRANICE) -> None:
        """«🔔 Тревоги»: за 7 дней, новые сверху, по 10 строк и «📋 Ещё» (схема d1 § 6). Кнопкой меню — правкой на месте, командой — новым сообщением."""
        zapisi, pr = self._zapisi_trevog()
        if zapisi is None:
            tekst = ('🔔 <b>Журнал пуст</b>\nСторож ещё ничего не записал (или служба сторожа не запущена).' if pr == 'net'
                     else '❗ <b>Журнал сторожа не читается</b>\nНет доступа. Скажите директору.')
            markup = {'inline_keyboard': [[{'text': TE.KN_MENYU, 'callback_data': 'menu'}]]}
        else:
            tekst, markup = TE.ekran(zapisi, _LONDON or timezone.utc, pokazat)
        self._ekran(tekst, markup, cq=cq)

    def _stroka_chasa(self, p: dict) -> str:
        """«Час: 0,8 из 10 — выключу виновника»: что сторож насчитал за последний час (пульс не старше 10 минут); нет свежего пульса — только порог."""
        puls, svezho = self._puls_svezhij()
        chas = (puls or {}).get('chas')
        if svezho and isinstance(chas, (int, float)) and not isinstance(chas, bool) and chas >= 0:
            return f'Час: {format(round(chas, 2), "g").replace(".", ",")} из {pokazat_chislo(p["chas"])} — выключу виновника'
        return f'Час: больше {pokazat_chislo(p["chas"])} — выключу виновника'

    def _puls_svezhij(self) -> tuple[dict | None, bool]:
        """Пульс сторожа и «свежий ли он» (не старше 10 минут). Нет файла или он не читается — (None, False)."""
        try:
            with open(self.puls_file, encoding='utf-8') as f:
                puls = json.load(f)
            minut = (self.sejchas() - datetime.fromisoformat(str(puls['ts']))).total_seconds() // 60
        except (OSError, ValueError, KeyError, TypeError):
            return None, False
        return (puls if isinstance(puls, dict) else None), 0 <= minut <= 10

    def proverit_vozvrat(self, cq: dict | None) -> None:
        """«🔄 Проверить» под «Как вернуть запуск»: по пульсу сторожа (право у контроллера снято или нет). Ничего не меняет."""
        puls, svezho = self._puls_svezhij()
        self._ekran(*TE.proverka_vozvrata(puls, svezho), cq=cq)

    # ── «💰 Пороги денег» (схема d1 § 5, 25.12): экран HTML, правка на месте, число → «Было → станет» → «✅ Подтвердить» (2 мин, один раз) ──
    @staticmethod
    def _nazvanie(imya: str) -> str:
        return IMENA_V_TEKSTE.get(imya) or PODPISI_POROGOV[imya][0]

    def _zagolovok(self, imya: str) -> str:
        """Название порога с большой буквы («GPT за сутки» не превращается в «Gpt»)."""
        s = self._nazvanie(imya) if imya in IMENA_V_TEKSTE else PODPISI_POROGOV[imya][0]
        return s[:1].upper() + s[1:]

    def _hhmm(self, ts: float) -> str:
        return datetime.fromtimestamp(ts, _LONDON or timezone.utc).strftime('%H:%M')

    def _kurs_svedeniya(self, p: dict | None) -> dict:
        """Курс фунта и откуда он: ЕЦБ раз в сутки (общий кэш со сторожем) → прошлый курс до 7 суток → последний известный +5 % → kurs_gbp из файла порогов / 1,34, если курса не было вообще.
        Курс есть всегда: «Счёт в фунтах, а курса нет — сумм нет» больше не бывает (Z113 2.3). Без kurs_fajl — без сети, только запасной."""
        return AZ.kurs_gbp_zhivoj(self.kurs_fajl or None, self.sejchas(), P.kurs_gbp(p), self.kurs_fetch if self.kurs_fajl else None)

    def _kurs(self, p: dict | None) -> float:
        return self._kurs_svedeniya(p)['kurs']

    def _rashod_iz_kesha(self, p: dict) -> tuple[float | None, float | None]:
        """(за месяц, за сегодня) в долларах из счёта Azure, который уже прочитан для «Сервисов» (не старше часа). Новых запросов к Azure не делаем:
        нет свежих данных или курса — (None, None), и экран показывает только пороги."""
        kesh, t = getattr(self, '_sv_kesh', None), self.sejchas().timestamp()
        if not kesh or not 0 <= t - kesh[0] < 3600:
            return None, None
        ch = SE.chisla({'rashod': kesh[1], 'kurs': self._kurs(p)})
        return (None, None) if ch['prichina'] else (ch['itogo'], ch['segodnya'])

    def ekran_porogov(self) -> tuple[str, dict]:
        """Текст (HTML) и кнопки экрана порогов: что сторож делает при каких числах, сколько правок сегодня, ждущая правка; кнопка на каждый порог."""
        menyu = {'text': '🏠 Меню', 'callback_data': 'menu'}
        p, prichina = self._tekushchie_porogi()
        if not p:
            return f'💰 <b>Пороги денег</b>\n❗ Файл порогов не прочитал: {SE.e(prichina)}. Скажите директору.', {'inline_keyboard': [[menyu]]}
        ch = pokazat_chislo
        mes, sut = self._rashod_iz_kesha(p)
        gpu, a100 = p['parallel'].get('gpu', '?'), p['parallel'].get('a100', '?')
        mashin = 'машины' if isinstance(gpu, int) and gpu % 10 == 1 and gpu % 100 != 11 else 'машин'
        stroki = [f'💰 <b>Пороги денег</b> · правок сегодня {len(self._pravki_porogov(za_sutki=True))} из {POROG_PRAVOK_V_SUTKI}',
                  f'Месяц: {SE.kr(mes)} из {ch(p["mesyac"])} долл.' if mes is not None else f'Месяц: потолок {ch(p["mesyac"])} долл.',
                  f'  предупрежу на {", ".join(ch(x) for x in p["preduprezhdeniya"])} · на {ch(p["avariya"])} сторож останавливает всё',
                  (f'Сутки: {SE.kr(sut)} из {ch(p["sutki_myagko"])} — выключу виновника · {ch(p["sutki_zhestko"])} — останавливаю всё' if sut is not None else
                   f'Сутки: больше {ch(p["sutki_myagko"])} — выключу виновника · больше {ch(p["sutki_zhestko"])} — останавливаю всё'),
                  self._stroka_chasa(p),
                  f'GPT за 24 часа: больше {ch(p["gpt_sutki"])} — снимаю развёртывания',
                  f'Видеокарты за 24 часа: предел {ch(P.porog(p, "sutki_gpu"))} долл.',
                  f'Видеокарты: не больше {gpu} {mashin} сразу (A100 — {a100})',
                  self._stroka_kredita(p)]
        stroki += [SE.e(t) for t in ST.porogi_stroki(ST.chitat_vnesh(self._salad_fajl()), self.sejchas())]   # Z182-n10: Salad и Clore рядом с Azure
        z = self._ozhidayushchaya()
        if z:
            ed = PODPISI_POROGOV[z['imya']][1]
            stroki.append(f'⏳ Ждёт 15 минут: {self._nazvanie(z["imya"])} {ch(z["bylo"])} → {ch(z["stalo"])} {ed}'.rstrip() + f', вступит в {self._hhmm(z["kogda"])}')
        ryady, ryad = [], []
        for imya in KNOPKI_POROGOV:
            ryad.append({'text': f'✏️ {KNOPKI_POROGOV_TEKST[imya]} · {ch(poluchit_porog(p, imya))}', 'callback_data': 'pg:' + imya})
            if len(ryad) == 2:
                ryady.append(ryad)
                ryad = []
        if ryad:
            ryady.append(ryad)
        ryady.append([{'text': KNOPKA_KREDIT, 'callback_data': 'pg_kr'}])
        if z:
            ryady.append([{'text': '✖️ Отменить правку', 'callback_data': 'pg_stop:' + z['id']}])
        ryady.append([{'text': '📜 История правок', 'callback_data': 'pg_ist'}, menyu])
        return '\n'.join(stroki), {'inline_keyboard': ryady}

    def _ekran(self, tekst: str, markup: dict | None, cq: dict | None = None, mid=None) -> bool:
        """HTML-экран: правка на месте (нажатая кнопка `cq` или сообщение номер `mid`), иначе новое сообщение."""
        if cq is None and mid:
            cq = {'message': {'message_id': mid}}
        if cq is not None:
            return self.pravit(cq, tekst, markup)
        return self.otvet(tekst, parse_mode='HTML', disable_web_page_preview=True, **({'reply_markup': markup} if markup else {}))

    def ekran_istorii(self) -> tuple[str, dict]:
        """«📜 История правок»: последние 20, новые сверху, «чт 24.12 10:58 · сутки 75 → 90 ✅» (в журнал попадают только применённые)."""
        stroki = []
        for z in reversed(self._pravki(POROG_ISTORIYA_STROK)):
            with contextlib.suppress(ValueError, TypeError):
                t = datetime.fromisoformat(str(z['ts']))
                t = (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(_LONDON or timezone.utc)
                imya = z.get('imya')
                if imya == IMYA_KREDITA:
                    stroki.append(f'{SE.DNI[t.weekday()]} {t.strftime("%d.%m %H:%M")} · остаток кредита {SE.e(str(z["stalo"]))} (было {SE.e(str(z["bylo"]))}) ✅')
                    continue
                nazv = self._nazvanie(imya) if imya in PODPISI_POROGOV else str(z.get('podpis', '?'))
                stroki.append(f'{SE.DNI[t.weekday()]} {t.strftime("%d.%m %H:%M")} · {SE.e(nazv)} {pokazat_chislo(z["bylo"])} → {pokazat_chislo(z["stalo"])} ✅')
        tekst = '📜 <b>История правок</b>\n' + ('\n'.join(stroki) if stroki else 'Правок ещё не было')
        return tekst, {'inline_keyboard': [[{'text': '◀️ Назад', 'callback_data': 'porogi'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}

    def pokazat_istoriyu(self, cq: dict | None) -> None:
        tekst, markup = self.ekran_istorii()
        self._ekran(tekst, markup, cq=cq)

    # ── «🧾 Сервисы» (владелец TG 5267; схема дизайнера d1 § 4а, 24.12). Тексты — `servisy_ekran`; здесь только чтение данных Azure ключом сторожа ──
    def _dannye_servisov(self) -> tuple[dict | None, str]:
        """Счёт Azure по сервисам (Cost Management) ключом сторожа, только чтение; кэш 15 минут — Azure ограничивает частоту. Нет данных — (None, причина)."""
        kesh, t = getattr(self, '_sv_kesh', None), self.sejchas().timestamp()
        if kesh and 0 <= t - kesh[0] < SERVISY_KESH_S:
            return kesh[1], ''

        def chitat(az, uz):
            oblast = f'/subscriptions/{uz["sub"]}' if uz['cost'] == 'subscription' else f'/subscriptions/{uz["sub"]}/resourceGroups/{self.gruppy[0]}'
            return CZ.rashody_po_servisam(az, oblast, self.sejchas())
        d, pr = self._klyuchom_storozha('servisy', 'сбой при чтении расходов', chitat)
        if d is None:
            return None, pr
        if not d['ok']:
            return None, d['oshibka']
        self._sv_kesh = (t, d)
        return d, ''

    def _klyuchom_storozha(self, shag: str, sboj: str, chitat) -> tuple[dict | None, str]:
        """Только чтение ключом сторожа: chitat(az, uz) → результат. Нет ключа / не пустил / сеть / сбой — (None, причина простыми словами)."""
        uz = uzkij_iz_fajla(self.klyuch_file)
        if not uz:
            return None, f'ключа у сторожа нет (нажмите «{KNOPKA}»)'
        self._sekret(uz['secret'])
        az = Azure(uz['tenant'], uz['client'], uz['secret'], self.net, self.spat)
        try:
            return chitat(az, uz), ''
        except Otkaz as e:
            return None, skryt('Azure не пустил ключ: ' + str(e), self._sekrety)
        except OSError:
            return None, 'нет связи с Azure (сеть)'
        except Exception as e:  # noqa: BLE001
            self._zhurnal('sboj', kod=type(e).__name__, shag=shag)
            return None, sboj
        finally:
            self._zabyt(uz['secret'])
            uz = az = None

    def _ceny_gpt(self) -> dict | None:
        """Цены GPT сторожа (`ceny.json`, ключ `gpt_1m`): один файл со сторожем; нет или негоден — None (цены по умолчанию из azure_storozh)."""
        try:
            with open(self.ceny_file, encoding='utf-8') as f:
                v = json.load(f)
            return v.get('gpt_1m') if isinstance(v, dict) and isinstance(v.get('gpt_1m'), dict) else None
        except (OSError, ValueError):
            return None

    def _gpt_snyato(self) -> datetime | None:
        """Когда сторож в последний раз снимал развёртывания GPT (запись «❗ GPT: … снимаю» в журнале тревог, не старше 3 суток); нет — None."""
        put, vremya = None, -1.0
        for p in self.alerts_files:
            with contextlib.suppress(OSError):
                mt = os.stat(p).st_mtime
                if mt > vremya:
                    put, vremya = p, mt
        if not put:
            return None
        try:
            with open(put, 'rb') as f:
                razmer = f.seek(0, 2)
                f.seek(max(0, razmer - 65536))
                stroki = f.read().decode('utf-8', errors='replace').splitlines()
        except OSError:
            return None
        sejchas, nashel = self.sejchas(), None
        for s_ in stroki:
            with contextlib.suppress(ValueError, KeyError, TypeError):
                z = json.loads(s_)
                ts = datetime.fromisoformat(str(z['ts']))
                ts = ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
                if '❗ GPT:' in str(z['stroka']) and ' снимаю развёртывания' in str(z['stroka']) and 0 <= (sejchas - ts).total_seconds() < 3 * 86400:
                    nashel = ts
        return nashel

    def _chitat_gpt(self, az, sub: str, now: datetime) -> dict:
        """Учётка OpenAI, её развёртывания и расход по токенам (Azure Monitor): сейчас (час), сутки (скользящие 24 ч) — той же ценой и ступенью, что у потолка сторожа."""
        class Klient:   # у расчёта сторожа клиент с `.get(путь)`; здесь — клиент бота (только GET)
            def get(self_, put):
                st, d = az.zapros('GET', ARM, put)
                if st != 200 or not isinstance(d, dict):
                    raise AZ.Oshibka(f'чтение {st}')
                return d
        u = CZ.uchetki_openai(az, sub)
        if not u['ok']:
            return dict(ok=False, osh=u['oshibka'])
        uch = [x for x in u['uchetki'] if x['metka_gpt']] or u['uchetki']
        if not uch:
            return dict(ok=True, uchetka=None, razv=[], razvernuto=0, sutki=0.0, chas=0.0, po_razv_sutki={}, bez_ceny=[])
        razv = [dict(z, uchetka=x['imya']) for x in uch for z in x['razv']]
        uchetki_az = [dict(id=x['id'], razv_info=[dict(imya=z['imya'], model=z['model']) for z in x['razv']]) for x in uch if x.get('id')]
        ceny = self._ceny_gpt()
        try:
            sutki, po_razv, bez = AZ.raskhod_gpt_okno(Klient(), uchetki_az, now - timedelta(hours=24), now, 'PT1H', ceny)
            chas, _, _ = AZ.raskhod_gpt_okno(Klient(), uchetki_az, now - timedelta(hours=1), now, 'PT1M', ceny)
        except AZ.Oshibka as e:
            return dict(ok=False, osh=skryt(str(e), self._sekrety), uchetka=uch[0]['imya'], razv=razv, razvernuto=len(razv))
        regiony = {'swedencentral': 'Sweden Central', 'uksouth': 'UK South', 'eastus': 'East US', 'eastus2': 'East US 2', 'westeurope': 'West Europe'}
        return dict(ok=True, uchetka=uch[0]['imya'], region=regiony.get(uch[0]['region'], uch[0]['region']), razv=razv, razvernuto=len(razv),
                    sutki=sutki, chas=chas, po_razv_sutki=po_razv, bez_ceny=bez)

    def _chitat_zhivye(self, az, uz) -> dict:
        """Что создано и работает (Resource Graph), какие провайдеры включены, GPT по токенам. Только GET и один POST-запрос Resource Graph на чтение."""
        sub, now = uz['sub'], self.sejchas()
        out = dict(sozdan=None, rabotaet=None, osh_resursov='', provajdery=None, gpt=None)
        try:
            rs = CZ.resursy(az, sub)
            out['sozdan'] = CZ.sozdannost(rs)
            rab: dict = {}
            for r in rs:
                if CZ.razryad(r) == 'rabotaet':
                    for n in CZ.nomera_resursa(r):
                        rab[n] = rab.get(n, 0) + 1
            out['rabotaet'] = rab
        except CZ.NeChitaetsya as e:
            out['osh_resursov'] = str(e)
        out['provajdery'] = CZ.provajdery(az, sub)
        try:
            out['gpt'] = self._chitat_gpt(az, sub, now)
        except (AZ.Oshibka, CZ.NeChitaetsya) as e:
            out['gpt'] = dict(ok=False, osh=skryt(str(e), self._sekrety))
        return out

    def _zhivye_dannye(self, obnovit: bool) -> tuple[dict | None, str]:
        kesh, t = getattr(self, '_zh_kesh', None), self.sejchas().timestamp()
        if not obnovit and kesh and 0 <= t - kesh[0] < ZHIVYE_KESH_S:
            return kesh[1], ''
        d, pr = self._klyuchom_storozha('zhivye', 'сбой при чтении Azure', self._chitat_zhivye)
        if d is None:
            return None, pr
        self._zh_kesh = (t, d)
        return d, ''

    def _dannye_ekrana(self, obnovit: bool = False) -> dict:
        """Всё, что нужно экрану «Сервисы», одним словарём; чего не прочиталось — None (экран пишет «нет данных», не ноль)."""
        london = _LONDON or timezone.utc
        m = dict(vremya=self.sejchas().astimezone(london))
        p, _ = self._tekushchie_porogi()
        ks = self._kurs_svedeniya(p)
        m.update(potolki=(p or {}).get('potolki') or {}, gpt_sutki=(p or {}).get('gpt_sutki'), mesyac_potolok=(p or {}).get('mesyac'), kurs=ks['kurs'],
                 kurs_ocenka=ks['istochnik'] in ('ocenka', 'zapas'))
        kesh, t = getattr(self, '_sv_kesh', None), self.sejchas().timestamp()
        if obnovit and kesh and 0 <= t - kesh[0] < SERVISY_KESH_S:   # счёт Azure не чаще раза в 15 минут: показываем сохранённый и говорим, когда обновим
            m['obnovlenie_scheta'] = datetime.fromtimestamp(kesh[0] + SERVISY_KESH_S, london).strftime('%H:%M')
        m['rashod'], m['rashod_osh'] = self._dannye_servisov()
        zh, pr = self._zhivye_dannye(obnovit)
        if zh is None:
            m.update(sozdan=None, rabotaet=None, provajdery=None, gpt=dict(ok=False, osh=pr), osh_resursov=pr)
            return m
        m.update(sozdan=zh['sozdan'], rabotaet=zh['rabotaet'], provajdery=zh['provajdery'], gpt=zh['gpt'], osh_resursov=zh['osh_resursov'])
        if m['gpt'] and m['gpt'].get('ok') and m['gpt'].get('razvernuto') == 0:
            snyato = self._gpt_snyato()
            if snyato:
                m['gpt']['snyato_v'] = snyato.astimezone(london).strftime('%H:%M')
        return m

    def _servisy_holodnye(self, obnovit: bool) -> bool:
        """Экрану «Сервисы» придётся идти в Azure: нет кеша ресурсов (60 с) или счёта по сервисам (15 мин), либо нажато «Обновить»."""
        t, zh, sv = self.sejchas().timestamp(), getattr(self, '_zh_kesh', None), getattr(self, '_sv_kesh', None)
        zhivye = bool(zh and not obnovit and 0 <= t - zh[0] < ZHIVYE_KESH_S)
        schet = bool(sv and 0 <= t - sv[0] < SERVISY_KESH_S)
        return not (zhivye and schet)

    def pokazat_servisy(self, cq: dict | None, n: int | None = None, obnovit: bool = False, vid: str = '') -> None:
        """Список сервисов, перечень не созданных (vid='ne'), карточка одного или её «Подробнее» (vid='inf'). Нажатие кнопки (`cq`) правит сообщение на месте;
        команда /servisy — новое сообщение."""
        prim = ''
        if self.FON and self._servisy_holodnye(obnovit):
            self._fonom('sv', obnovit)
            k = self.__dict__.get('_sv_model')
            if not k:
                self._fon_schitayu(cq)
                return
            m, prim = k[1], self._fon_primechanie(k[0])
        else:
            if cq is not None and self._servisy_holodnye(obnovit):
                self.schitayu(cq)
            m = self._dannye_ekrana(obnovit)
        if vid == 'ne':
            tekst, markup = SE.spisok_ne_sozdannyh(m)
        elif n is None:
            tekst, markup = SE.spisok(m)
        else:
            tekst, markup = SE.podrobnee(m, n) if vid == 'inf' else SE.kartochka(m, n)
        tekst += prim
        if cq is None:
            self.otvet(tekst, parse_mode='HTML', disable_web_page_preview=True, reply_markup=markup)
        else:
            self.pravit(cq, tekst, markup)

    def pokazat_menyu(self, cq: dict) -> None:
        """«🏠 Меню»: то же сообщение превращается в главное меню."""
        self.pravit(cq, PRIVET_TEKST, self.knopki())

    def pokazat_porogi(self, cq: dict | None = None) -> None:
        """Экран порогов: кнопкой — правкой того же сообщения, командой — новым сообщением."""
        tekst, markup = self.ekran_porogov()
        self._ekran(tekst, markup, cq=cq)

    def porog_otmena_vvoda(self, cq: dict | None) -> None:
        """«✖️ Отмена» под вопросом про число: ввод сброшен, обратно на экран порогов (на месте)."""
        self._kv_set('porog_vvod', None)
        self._kv_set('kredit_vvod', None)
        self.pokazat_porogi(cq)

    def _tekushchie_porogi(self) -> tuple[dict | None, str]:
        """Текущий файл порогов целиком и проверенный; нет или негоден — (None, причина словами): менять то, чего не прочитал, нельзя."""
        try:
            return P.zagruzit(self.porogi_file), ''
        except FileNotFoundError:
            return None, 'файла порогов нет (его кладёт директор при установке)'
        except PermissionError:
            return None, 'нет доступа к файлу порогов'
        except (OSError, ValueError, KeyError, TypeError) as e:
            return None, 'файл порогов негоден: ' + str(e)[:200]

    def _sha_porogov(self) -> str | None:
        p, _ = self._tekushchie_porogi()
        return P.otpechatok(p) if p else None

    def _vr(self, ts) -> str:
        with contextlib.suppress(ValueError, TypeError):
            t = datetime.fromisoformat(str(ts))
            return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(_LONDON or timezone.utc).strftime('%d.%m %H:%M')
        return '?'

    def _pravki(self, skolko: int = 100, za_sutki: bool = False) -> list[dict]:
        """Журнал правок порогов (последние `skolko`, новые последними); нет файла — пусто."""
        out = []
        try:
            with open(self.porogi_log, encoding='utf-8') as f:
                for s in f.readlines()[-200:]:
                    with contextlib.suppress(ValueError, KeyError, TypeError):
                        z = json.loads(s)
                        z['ts'], z['bylo'], z['stalo'], z['podpis']
                        out.append(z)
        except OSError:
            return []
        if za_sutki:
            sejchas = self.sejchas()
            out = [z for z in out if (sejchas - datetime.fromisoformat(z['ts'])).total_seconds() < 86400]
        return out[-skolko:]

    def _pravki_porogov(self, za_sutki: bool = False) -> list[dict]:
        """Правки порогов без записей про остаток кредита: «5 правок в сутки» — предел для порогов, остаток кредита обновлять можно всегда."""
        return [z for z in self._pravki(za_sutki=za_sutki) if z.get('imya') != IMYA_KREDITA]

    def _segodnya(self):
        return self.sejchas().astimezone(_LONDON or timezone.utc).date()

    def _stroka_kredita(self, p: dict) -> str:
        k = P.kredit(p)
        if not k:
            return 'Остаток кредита: не записан — нажмите «' + KNOPKA_KREDIT + '»'
        konec = P.kredit_konec(p)
        return f'Остаток кредита: {den_kredita(k[0])} долл. на {data_kredita(k[1], self._segodnya())}' + (f' · кредит до {konec.strftime("%d.%m.%Y")}' if konec else '')

    def vvod_kredita(self, cq: dict | None) -> None:
        """«💳 Остаток кредита»: то же сообщение превращается в «пришлите остаток и дату»; ответ ждём 5 минут."""
        p, prichina = self._tekushchie_porogi()
        if not p:
            self.otvet(f'Менять нечего: {prichina}. Скажите директору.', reply_markup=self.knopki())
            return
        mid = ((cq or {}).get('message') or {}).get('message_id')
        self._kv_set('master', None)
        self._kv_set('porog_vvod', None)
        self._kv_set('kredit_vvod', {'do': self.sejchas().timestamp() + POROG_VVOD_S, 'mid': mid})
        k = P.kredit(p)
        seichas = f'Сейчас записано: {den_kredita(k[0])} долл. на {data_kredita(k[1], self._segodnya())}.\n' if k else 'Сейчас остаток не записан.\n'
        self._ekran(f'💳 <b>Остаток кредита</b>\n{seichas}Пришлите остаток и дату, как в портале: 1234,50 22.12',
                    {'inline_keyboard': [[{'text': '✖️ Отмена', 'callback_data': 'pg_otm'}]]}, cq=cq)

    def prinyat_kredit(self, tekst: str) -> bool:
        """Ответ на «💳 Остаток кредита»: True — сообщение было ответом (даже если не разобрали — спросим снова)."""
        vvod = self._kv('kredit_vvod')
        if not (isinstance(vvod, dict) and self.sejchas().timestamp() <= vvod.get('do', 0)):
            return False
        r = razobrat_kredit(tekst, self._segodnya())
        if isinstance(r, str):
            self.otvet(r + '. Или нажмите «Отмена».', reply_markup=self.knopka_otmeny())
            return True
        self._kv_set('kredit_vvod', None)
        self.predlozhit_kredit(r[0], r[1], mid=vvod.get('mid'))
        return True

    def predlozhit_kredit(self, summa: float, data, mid=None) -> None:
        """«Было → станет» и «✅ Подтвердить»: файл не трогаем до подтверждения."""
        p, prichina = self._tekushchie_porogi()
        if not p:
            self.otvet(f'❗ Менять нечего: {prichina}. Скажите директору.', reply_markup=self.knopki())
            return
        bylo = P.kredit(p)
        if bylo and abs(bylo[0] - summa) < 0.005 and bylo[1] == data:
            self.otvet('Так и записано. Ничего не меняю.', reply_markup=self.knopki())
            return
        nov = copy.deepcopy(p)
        nov['kredit_ostatok'], nov[P.KREDIT_DATA] = round(summa, 2), data.isoformat()
        osh = P.proverit(nov)
        if osh:
            self.otvet(f'❌ Так нельзя: {"; ".join(osh)[:300]}. Ничего не изменено.', reply_markup=self.knopki())
            return
        zapros = {'id': secrets.token_hex(6), 'do': self.sejchas().timestamp() + POROG_ZHIVET_S, 'summa': round(summa, 2), 'data': data.isoformat(),
                  'sha': P.otpechatok(p)}
        try:
            self._kv_set('kredit_do', zapros, strogo=True)
        except Exception:  # noqa: BLE001
            self._zhurnal('sboj', kod='sostoyanie', shag='kredit')
            self.otvet('❗ Не смог записать состояние бота — запись не предлагаю, ничего не изменено. Попробуйте через минуту.', reply_markup=self.knopki())
            return
        seg = self._segodnya()
        bylo_t = f'{den_kredita(bylo[0])} долл. на {data_kredita(bylo[1], seg)}' if bylo else 'не записан'
        dostavleno = self._ekran(
            f'💳 <b>Остаток кредита</b>\nБыло: {SE.e(bylo_t)}\nСтанет: <b>{den_kredita(summa)} долл. на {data_kredita(data, seg)}</b>\n'
            'Запишу в файл порогов — сторож и контроллер увидят в течение минуты.',
            {'inline_keyboard': [[{'text': '✅ Подтвердить', 'callback_data': 'pg_kda:' + zapros['id']},
                                  {'text': '✖️ Отмена', 'callback_data': 'pg_knet:' + zapros['id']}]]}, mid=mid)
        if not dostavleno:
            self._kv_set('kredit_do', None)

    def kredit_podtverzhden(self, tok: str) -> None:
        """«✅ Подтвердить»: тот же запрос, не истёк (2 минуты), не нажат раньше, файл не менялся → записать атомарно, перечитать, занести в журнал."""
        cq = getattr(self, '_cq', None)
        zapros = self._kv('kredit_do')
        if not (isinstance(zapros, dict) and tok and zapros.get('id') == tok):
            self._ustarelo(cq)
            return
        if self.sejchas().timestamp() > zapros.get('do', 0):
            self._kv_set('kredit_do', None)
            self._ustarelo(cq)
            return
        p, prichina = self._tekushchie_porogi()
        if not p or P.otpechatok(p) != zapros.get('sha'):
            self._kv_set('kredit_do', None)
            self._ustarelo(cq, 'Пока вы думали, пороги изменились — начните заново')
            return
        try:
            self._kv_set('kredit_do', None, strogo=True)  # подтверждение расходуется ТОЛЬКО записанным на диск
        except Exception:  # noqa: BLE001
            self._zhurnal('sboj', kod='sostoyanie', shag='kredit')
            self._snyat_chasiki('Не смог записать состояние бота — ничего не менял. Попробуйте через минуту')
            return
        nov = copy.deepcopy(p)
        nov['kredit_ostatok'], nov[P.KREDIT_DATA] = zapros['summa'], zapros['data']
        if P.proverit(nov):
            self._snyat_chasiki('Не проходит проверку — ничего не менял')
            self.pokazat_porogi(cq)
            return
        try:
            zapisat_porogi(self.porogi_file, nov)
            proverka, _ = self._tekushchie_porogi()
        except OSError as e:
            self._zhurnal('sboj', kod='porogi_zapis', oshibka=str(e.strerror or e)[:80])
            self._snyat_chasiki()
            self.otvet('❗ Не смог записать файл порогов (нет прав на папку или диск) — остаток не записан. Скажите директору.', reply_markup=self.knopki())
            return
        if proverka != nov:
            self._snyat_chasiki()
            self.otvet('❗ Файл порогов записан, но при перечитывании отличается от задуманного. Не трогайте — скажите директору.', reply_markup=self.knopki())
            return
        seg = self._segodnya()
        bylo, stalo = P.kredit(p), P.kredit(nov)
        bylo_t = f'{den_kredita(bylo[0])} долл. на {data_kredita(bylo[1], seg)}' if bylo else 'не записан'
        stalo_t = f'{den_kredita(stalo[0])} долл. на {data_kredita(stalo[1], seg)}'
        with contextlib.suppress(OSError), open(self.porogi_log, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'ts': self.sejchas().isoformat(), 'imya': IMYA_KREDITA, 'podpis': 'остаток кредита', 'bylo': bylo_t, 'stalo': stalo_t,
                                'sha_bylo': P.otpechatok(p)[:8], 'sha_stalo': P.otpechatok(nov)[:8], 'zaderzhka': False}, ensure_ascii=False) + '\n')
        self._zhurnal('kredit', bylo=bylo_t, stalo=stalo_t)
        self._snyat_chasiki()
        self._ekran(f'✅ Записал: {SE.e(stalo_t)} (было: {SE.e(bylo_t)})\nСторож и контроллер увидят в течение минуты.',
                    {'inline_keyboard': [[{'text': KNOPKA_POROGI, 'callback_data': 'porogi'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}, cq=cq)

    def kredit_otmena(self, tok: str) -> None:
        """«✖️ Отмена» под «Было → станет» про остаток кредита: файл не менялся, обратно на экран порогов."""
        cq = getattr(self, '_cq', None)
        zapros = self._kv('kredit_do')
        if isinstance(zapros, dict) and tok and zapros.get('id') == tok:
            with contextlib.suppress(Exception):
                self._kv_set('kredit_do', None, strogo=True)
            self._snyat_chasiki('Отменил — остаток не менялся')
        else:
            self._snyat_chasiki('Эта кнопка уже не действует')
        self.pokazat_porogi(cq)

    def vybrat_porog(self, imya: str) -> None:
        """Кнопка порога: то же сообщение превращается в «сейчас … пришлите число»; число ждём 5 минут."""
        p, prichina = self._tekushchie_porogi()
        if not p or imya not in PODPISI_POROGOV:
            self.otvet(f'Менять нечего: {prichina or "такого порога нет"}. Скажите директору.', reply_markup=self.knopki())
            return
        podpis, ed = PODPISI_POROGOV[imya]
        cq = getattr(self, '_cq', None)
        mid = ((cq or {}).get('message') or {}).get('message_id')
        self._kv_set('master', None)
        self._kv_set('kredit_vvod', None)
        self._kv_set('porog_vvod', {'imya': imya, 'do': self.sejchas().timestamp() + POROG_VVOD_S, 'mid': mid})
        sejchas = f'{pokazat_chislo(poluchit_porog(p, imya))} {ed}'.strip()
        self._ekran(f'✏️ <b>{SE.e(self._zagolovok(imya))} — сейчас {sejchas}</b>\n'
                    f'Пришлите новое число: {diapazon_porog(imya)}.',
                    {'inline_keyboard': [[{'text': '✖️ Отмена', 'callback_data': 'pg_otm'}]]}, cq=cq)

    def prinyat_chislo_porogu(self, tekst: str) -> bool:
        """Число после кнопки порога: True — сообщение было ответом на неё (даже если число плохое)."""
        if self.prinyat_kredit(tekst):
            return True
        vvod = self._kv('porog_vvod')
        if not (isinstance(vvod, dict) and self.sejchas().timestamp() <= vvod.get('do', 0)):
            return False
        x = chislo_iz_teksta(tekst)
        if x is None:
            self.otvet('Это не число. Пришлите число одним сообщением (например 8) или нажмите «Отмена».', reply_markup=self.knopka_otmeny())
            return True
        self._kv_set('porog_vvod', None)
        self.predlozhit_porog(vvod['imya'], x, mid=vvod.get('mid'))
        return True

    def komanda_set(self, t: str) -> None:
        """/set имя число — любой порог по имени (chas, parallel.vm, potolki.gpu …); без аргументов — подсказка со списком имён."""
        chasti = t.split()
        if len(chasti) != 3 or chasti[1] not in PODPISI_POROGOV or eto_pereklyuchatel(chasti[1]) or chislo_iz_teksta(chasti[2]) is None:
            imena = ', '.join(k for k in PODPISI_POROGOV if not eto_pereklyuchatel(k))
            self.otvet('Как менять порог: /set имя число, например /set chas 8. Имена: ' + imena, reply_markup=self.knopki())
            return
        self._kv_set('porog_vvod', None)
        self.predlozhit_porog(chasti[1], chislo_iz_teksta(chasti[2]))

    def predlozhit_porog(self, imya: str, novoe, mid=None) -> None:
        """Проверить смену целиком (коридор, порядок порогов, лимит правок) и показать «было → стало» с кнопкой «✅ Подтвердить». Файл не трогаем."""
        p, prichina = self._tekushchie_porogi()
        if not p:
            self.otvet(f'❗ Менять нечего: {prichina}. Скажите директору.', reply_markup=self.knopki())
            return
        podpis, ed = PODPISI_POROGOV[imya]
        staroe = poluchit_porog(p, imya)
        if isinstance(staroe, int) and isinstance(novoe, float) and novoe == int(novoe):
            novoe = int(novoe)
        if ne_celoe(imya, novoe):
            self.otvet(f'❌ «{podpis}» — только целое число ({ed}); {pokazat_chislo(novoe)} не подходит. Ничего не изменено.', reply_markup=self.knopki())
            return
        servis = eto_pereklyuchatel(imya)
        if novoe == staroe:
            self.otvet((f'{podpis} и так {self._flag_slovom(staroe)}. Ничего не меняю.' if imya in FLAGI else
                        f'{podpis} и так {pokazat_chislo(staroe)}. Ничего не меняю.' if servis else
                        f'«{podpis}» и так {pokazat_chislo(staroe)} {ed}. Ничего не меняю.'.replace('  ', ' ')), reply_markup=self.knopki())
            return
        if oslablyaet(imya, staroe, novoe) and self._ozhidayushchaya():
            self.otvet(f'Одна смена порога уже ждёт своих 15 минут — сперва дождитесь или отмените её в «{KNOPKA_POROGI}». Ужесточить порог можно сразу.',
                       reply_markup=self.knopki())
            return
        if not servis and isinstance(novoe, (int, float)) and novoe > predel_porog(imya):
            self.otvet(f'Можно до {pokazat_chislo(predel_porog(imya))}. Больше — только правкой кода, это решение владельца. Ничего не изменено.', reply_markup=self.knopki())
            return
        nov = copy.deepcopy(p)
        postavit_porog(nov, imya, novoe)
        osh = P.proverit(nov)
        if osh:
            self.otvet(f'❌ Так нельзя: {"; ".join(osh)[:300]}. Ничего не изменено. Коридор зашит в код; выше — только правкой кода по слову владельца.',
                       reply_markup=self.knopki())
            return
        if len(self._pravki_porogov(za_sutki=True)) >= POROG_PRAVOK_V_SUTKI:
            self.otvet(f'Сегодня уже {POROG_PRAVOK_V_SUTKI} правок — следующая завтра. Ничего не изменено.', reply_markup=self.knopki())
            return
        zapros = {'id': secrets.token_hex(6), 'do': self.sejchas().timestamp() + POROG_ZHIVET_S, 'imya': imya, 'bylo': staroe, 'stalo': novoe,
                  'sha': P.otpechatok(p)}
        try:
            self._kv_set('porog_do', zapros, strogo=True)
        except Exception:  # noqa: BLE001
            self._zhurnal('sboj', kod='sostoyanie', shag='porog')
            self.otvet('❗ Не смог записать состояние бота — смену не предлагаю, ничего не изменено. Попробуйте через минуту.', reply_markup=self.knopki())
            return
        zaderzhka = oslablyaet(imya, staroe, novoe)
        strogij = imya in STROGIE_KOGDA_BOLSHE
        if zaderzhka:
            pochemu = (('Это ослабляет защиту, поэтому' if strogij else 'Порог выше — значит, можно тратить больше, поэтому')
                       + f' вступит через 15 минут, в {self._hhmm(self.sejchas().timestamp() + POROG_ZADERZHKA_S)}.\nДо этого можно отменить.')
        else:
            pochemu = 'Это ужесточает защиту — вступит сразу.' if strogij else 'Порог ниже — вступит сразу.'
        stalo = f'{pokazat_chislo(novoe)} {ed}'.strip() + SUFFIKS_POROGOV.get(imya, '')
        nazv = self._zagolovok(imya)
        dostavleno = self._ekran(
            (self._tekst_pravki_servisa(podpis, novoe, imya) if servis else
             f'✏️ <b>{SE.e(nazv)}</b>\nБыло {pokazat_chislo(staroe)} → станет <b>{SE.e(stalo)}</b>{"" if stalo.endswith(".") else "."}\n{pochemu}'),
            {'inline_keyboard': [[{'text': '✅ Подтвердить', 'callback_data': 'pg_da:' + zapros['id']},
                                  {'text': '✖️ Отмена', 'callback_data': 'pg_net:' + zapros['id']}]]}, mid=mid)
        if not dostavleno:
            self._kv_set('porog_do', None)

    def _ustarelo(self, cq: dict | None, tekst: str = 'Подтверждение устарело — начните правку заново') -> None:
        """Старая, использованная или просроченная кнопка: всплывашка, порог не менялся, сообщение возвращается к экрану порогов (кнопка пропадает)."""
        self._snyat_chasiki(tekst)
        self.pokazat_porogi(cq)

    def porog_podtverzhden(self, tok: str) -> None:
        """«✅ Подтвердить»: тот же запрос, не истёк (2 минуты), не нажат раньше, файл за это время не менялся → записать атомарно (или поставить на 15 минут)."""
        cq = getattr(self, '_cq', None)
        zapros = self._kv('porog_do')
        if not (isinstance(zapros, dict) and tok and zapros.get('id') == tok):
            self._ustarelo(cq)
            return
        if self.sejchas().timestamp() > zapros.get('do', 0):
            self._kv_set('porog_do', None)
            self._ustarelo(cq)
            return
        p, prichina = self._tekushchie_porogi()
        if not p or P.otpechatok(p) != zapros.get('sha'):
            self._kv_set('porog_do', None)
            self._ustarelo(cq, 'Пока вы думали, пороги изменились — начните правку заново')
            return
        imya, novoe, bylo = zapros['imya'], zapros['stalo'], zapros['bylo']
        zaderzhka = oslablyaet(imya, bylo, novoe)
        if zaderzhka and self._ozhidayushchaya():
            self._ustarelo(cq, 'Одна правка уже ждёт 15 минут — дождитесь или отмените её. Эту не принял')
            return
        try:
            self._kv_set('porog_do', None, strogo=True)  # подтверждение расходуется ТОЛЬКО записанным на диск
            if zaderzhka:  # ослабление (больше трат) — отдельная защита: применится через 15 минут, пока можно отменить
                zhdet = {'id': secrets.token_hex(6), 'imya': imya, 'bylo': bylo, 'stalo': novoe, 'kogda': self.sejchas().timestamp() + POROG_ZADERZHKA_S}
                self._kv_set('porog_zhdet', zhdet, strogo=True)
        except Exception:  # noqa: BLE001
            self._zhurnal('sboj', kod='sostoyanie', shag='porog')
            self._snyat_chasiki('Не смог записать состояние бота — порог не менял. Попробуйте через минуту')
            return
        self._snyat_chasiki()
        if zaderzhka:
            ed = PODPISI_POROGOV[imya][1]
            self._ekran(f'⏳ <b>Вступит в {self._hhmm(zhdet["kogda"])}</b>\n{SE.e(self._nazvanie(imya))}: {pokazat_chislo(bylo)} → {pokazat_chislo(novoe)} {ed}'.rstrip()
                        + '\nДо этого можно отменить.',
                        {'inline_keyboard': [[{'text': '✖️ Отменить правку', 'callback_data': 'pg_stop:' + zhdet['id']}]]}, cq=cq)
            return
        self._primenit_porog(p, imya, bylo, novoe, cq=cq)

    def _ozhidayushchaya(self) -> dict | None:
        z = self._kv('porog_zhdet')
        return z if isinstance(z, dict) and z.get('imya') in PODPISI_POROGOV else None

    def _primenit_porog(self, p: dict, imya: str, bylo, novoe, posle_ozhidaniya: bool = False, cq: dict | None = None) -> None:
        """Записать порог в файл атомарно, перечитать, сверить, занести в журнал и сказать владельцу «было → стало» и отпечатки."""
        nov = copy.deepcopy(p)
        postavit_porog(nov, imya, novoe)
        if imya == SERVIS_PREFIKS + 'cpu' and novoe is True:               # cpu включили обратно — слово «останавливать и во время прогона» сгорает: в следующий раз спросим заново
            nov.pop('cpu_vo_progon', None)
        if P.proverit(nov) or ne_celoe(imya, novoe):  # коридор мог измениться вместе с кодом — проверяем ещё раз перед записью
            self.otvet('❌ Новое значение не проходит проверку — порог не менял.', reply_markup=self.knopki())
            return
        try:
            zapisat_porogi(self.porogi_file, nov)
            proverka, _ = self._tekushchie_porogi()
        except OSError as e:
            self._zhurnal('sboj', kod='porogi_zapis', oshibka=str(e.strerror or e)[:80])
            self.otvet('❗ Не смог записать файл порогов (нет прав на папку или диск) — порог не изменён. Скажите директору.', reply_markup=self.knopki())
            return
        if proverka != nov:
            self.otvet('❗ Файл порогов записан, но при перечитывании отличается от задуманного. Не трогайте — скажите директору.', reply_markup=self.knopki())
            return
        podpis, ed = PODPISI_POROGOV[imya]
        sha_bylo, sha_stalo = P.otpechatok(p), P.otpechatok(nov)
        with contextlib.suppress(OSError), open(self.porogi_log, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'ts': self.sejchas().isoformat(), 'imya': imya, 'podpis': podpis, 'bylo': bylo, 'stalo': novoe,
                                'sha_bylo': sha_bylo[:8], 'sha_stalo': sha_stalo[:8], 'zaderzhka': posle_ozhidaniya}, ensure_ascii=False) + '\n')
        self._zhurnal('porog', imya=imya, bylo=bylo, stalo=novoe)
        if imya in FLAGI:
            self._ekran(f'✅ {SE.e(podpis)}: теперь {self._flag_slovom(novoe)} (было {self._flag_slovom(bylo)})\n' + self._flag_posledstvie(imya, novoe),
                        {'inline_keyboard': [[{'text': KNOPKA_STOP_SERVISA, 'callback_data': 'ostanovit'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}, cq=cq)
            return
        if imya.startswith(SERVIS_PREFIKS):
            kon = ('Контроллер не примет новых заказов этого сервиса; сторож подхватит в течение минуты.' if not novoe
                   else 'Сервис снова можно заказывать.')
            self._ekran(f'✅ {SE.e(podpis)}: теперь {pokazat_chislo(novoe)} (было {pokazat_chislo(bylo)})'
                        + (' · вступил после 15 минут ожидания' if posle_ozhidaniya else '') + '\n' + kon,
                        {'inline_keyboard': [[{'text': KNOPKA_STOP_SERVISA, 'callback_data': 'ostanovit'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}, cq=cq)
            return
        self._ekran(f'✅ Порог «{SE.e(self._nazvanie(imya))}» теперь {pokazat_chislo(novoe)} {ed}'.rstrip() + f' (было {pokazat_chislo(bylo)})'
                    + (' · вступил после 15 минут ожидания' if posle_ozhidaniya else '') + '\nСторож подхватит в течение минуты.',
                    {'inline_keyboard': [[{'text': KNOPKA_POROGI, 'callback_data': 'porogi'}, {'text': '🏠 Меню', 'callback_data': 'menu'}]]}, cq=cq)

    def primenit_otlozhennye(self) -> None:
        """Каждый опрос: ослабляющая смена, которой исполнилось 15 минут, применяется к ТЕКУЩЕМУ файлу — если порог за это время не менялся
        (иначе не применяем и говорим) и коридор и лимит правок в сутки ещё позволяют."""
        z = self._ozhidayushchaya()
        if not z or self.sejchas().timestamp() < z.get('kogda', 0):
            return
        try:
            self._kv_set('porog_zhdet', None, strogo=True)  # расходуется записанным на диск: после перезапуска второй раз не применится
        except Exception:  # noqa: BLE001 — не записалось: попробуем на следующем опросе
            self._zhurnal('sboj', kod='sostoyanie', shag='porog_zhdet')
            return
        podpis, ed = PODPISI_POROGOV[z['imya']]
        p, prichina = self._tekushchie_porogi()
        if not p:
            self.otvet(f'❗ Смена «{podpis}» не применена: {prichina}. Порог не менялся.', reply_markup=self.knopki())
        elif poluchit_porog(p, z['imya']) != z['bylo']:
            self.otvet(f'Смена «{podpis}» {pokazat_chislo(z["bylo"])} → {pokazat_chislo(z["stalo"])} не применена: за 15 минут порог уже изменился '
                       f'(сейчас {pokazat_chislo(poluchit_porog(p, z["imya"]))} {ed}). Выберите его заново, если нужно.'.replace('  ', ' '), reply_markup=self.knopki())
        elif len(self._pravki_porogov(za_sutki=True)) >= POROG_PRAVOK_V_SUTKI:
            self.otvet(f'Смена «{podpis}» не применена: сегодня уже {POROG_PRAVOK_V_SUTKI} правок порогов (предел за сутки).', reply_markup=self.knopki())
        else:
            self._primenit_porog(p, z['imya'], z['bylo'], z['stalo'], posle_ozhidaniya=True)

    def porog_otmenit_ozhidayushchuyu(self, tok: str) -> None:
        """«✖️ Отменить правку» под ждущей 15-минутной сменой."""
        cq = getattr(self, '_cq', None)
        z = self._ozhidayushchaya()
        if z and tok and z.get('id') == tok:
            try:
                self._kv_set('porog_zhdet', None, strogo=True)
            except Exception:  # noqa: BLE001
                self._snyat_chasiki('Не смог записать отмену — правка может вступить. Нажмите ещё раз через минуту')
                return
            self._snyat_chasiki('Отменил — порог не менялся')
        else:
            self._snyat_chasiki('Эта кнопка уже не действует')
        self.pokazat_porogi(cq)

    def porog_otmena(self, tok: str) -> None:
        """«✖️ Отмена» под «Было → станет»: запрос снят, порог не менялся, обратно на экран порогов."""
        cq = getattr(self, '_cq', None)
        zapros = self._kv('porog_do')
        if isinstance(zapros, dict) and tok and zapros.get('id') == tok:
            with contextlib.suppress(Exception):
                self._kv_set('porog_do', None, strogo=True)
            self._snyat_chasiki('Отменил — порог не менялся')
        else:
            self._snyat_chasiki('Эта кнопка уже не действует')
        self.pokazat_porogi(cq)

    def proverka(self) -> str:
        """Кнопка «Проверить ключ»: прямо сейчас войти ключом сторожа и прочитать группу и расходы. Только чтение, ничего не меняет.
        Нужна и для теста «владелец отозвал права — сторож должен заметить»: покажет, что именно не работает."""
        uz = uzkij_iz_fajla(self.klyuch_file)
        if not uz:
            return f'Ключа у сторожа нет — проверять нечего. Нажмите «{KNOPKA}».'
        self._sekret(uz['secret'])
        az = Azure(uz['tenant'], uz['client'], uz['secret'], self.net, self.spat)
        sub = uz['sub']
        out, plokho = ['🔍 Проверка ключа сторожа (только чтение, ничего не меняю)'], False
        try:
            try:
                az.token(ARM)
                out.append('✅ Вход: Azure ключ принял')
            except Otkaz as e:
                return skryt('\n'.join(out + [f'❌ Вход: {e}', 'Сторож с таким ключом Azure не видит. Вставьте новый ключ — «' + KNOPKA + '».']), self._sekrety)
            except OSError:
                return '\n'.join(out + ['❌ Вход: нет связи с Azure (сеть). Повторите через минуту.'])
            for g in self.gruppy:
                try:
                    st, d = az.zapros('GET', ARM, f'/subscriptions/{sub}/resourceGroups/{g}?api-version=2021-04-01')
                except OSError:
                    out.append(f'❌ Группа «{g}»: нет связи с Azure (сеть)')
                    plokho = True
                    continue
                if st == 200:
                    out.append(f'✅ Группа «{g}» видна')
                else:
                    plokho = True
                    out.append(f'❌ Группа «{g}»: ' + ('у ключа нет доступа — права сняты или ещё не расходятся по Azure' if st in (401, 403)
                                                      else 'такой группы нет' if st == 404 else 'Azure временно не отвечает') + f' (код {kod_oshibki(d) or st})')
            oblast = f'/subscriptions/{sub}' if uz['cost'] == 'subscription' else f'/subscriptions/{sub}/resourceGroups/{self.gruppy[0]}'
            try:
                st, d = az.zapros('POST', ARM, f'{oblast}/providers/Microsoft.CostManagement/query?api-version=2023-03-01',
                                  {'type': 'ActualCost', 'timeframe': 'MonthToDate', 'dataset': {'granularity': 'None',
                                   'aggregation': {'totalCost': {'name': 'Cost', 'function': 'Sum'}}}})
            except OSError:
                st, d = 0, {}
            if st == 200:
                out.append('✅ Расходы читаются')
            else:
                plokho = True
                out.append('❌ Расходы не читаются' + (f' (код {kod_oshibki(d) or st})' if st else ' (нет связи с Azure)'))
        finally:
            self._zabyt(uz['secret'])
            az = None
        out.append('❗ Ключ работает не полностью: сторож не сможет читать или гасить. Верните права в портале (группа RemLab → Access control (IAM)) '
                   f'или вставьте ключ заново — «{KNOPKA}».' if plokho else 'Ключ работает: сторож его видит, группа и расходы читаются.')
        return skryt('\n'.join(out), self._sekrety)

    def ostanovit_vse(self) -> str:
        """«Остановить всё»: (1) снять Contributor у контроллера (новое создавать не сможет), (2) выключить VM и остановить задачи
        в группах RemLab. Ключом сторожа и только его правами (PRAVA_DEJSTVIJ); данные, диски, образы не удаляются. Сбой одного — не стоп остальных."""
        uz = uzkij_iz_fajla(self.klyuch_file)
        if not uz:
            return f'Ключа у сторожа нет — останавливать нечем. Нажмите «{KNOPKA}», затем повторите.'
        self._sekret(uz['secret'])
        az = Azure(uz['tenant'], uz['client'], uz['secret'], self.net, self.spat)
        sub = uz['sub']
        gruppy = {g.lower() for g in self.gruppy}
        itog, plohoe = [], []
        try:
            kontroller = zakreplennyj_kontroller(uz['tenant'], self.kontroller_file, self.kontroller_uid)
            snyato = uzhe = 0
            for g in self.gruppy:
                oblast = f'/subscriptions/{sub}/resourceGroups/{g}'
                try:
                    for r in _spisok_rolej(az, oblast, f"assignedTo('{kontroller}')"):
                        if r['rol'] != CONTRIBUTOR or r['principal'] != str(kontroller).lower():
                            continue
                        if not re.fullmatch(re.escape(oblast.lower()) + r'/providers/microsoft\.authorization/roleassignments/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',
                                            str(r['id']).lower()):
                            plohoe.append(f'назначение у контроллера в «{g}» вернулось с чужим путём — не снимал (проверьте в портале)')
                            continue
                        if r['scope'].lower() != oblast.lower() or r['tip'] != 'ServicePrincipal':
                            # назначение выше группы (подписка) или не прямое — этим ключом не снимаем: снесёт чужое (Codex r6)
                            plohoe.append(f'Contributor у контроллера назначен не прямо на группе «{g}» ({r["scope"] or "область не указана"}) — '
                                          'не снимал; снимите в портале: Access control (IAM) → Role assignments')
                            continue
                        az.snimayu = 'Contributor у контроллера'
                        st, d = az.zapros('DELETE', ARM, f"{r['id']}?api-version=2022-04-01")
                        az.snimayu = ''
                        if st in (200, 204):
                            snyato += 1
                        elif st == 404:
                            uzhe += 1
                        else:
                            plohoe.append(f'не смог снять Contributor у контроллера в «{g}» (код {kod_oshibki(d) or st})')
                except (Otkaz, OSError) as e:
                    plohoe.append(f'роли контроллера в «{g}» не прочитал: {e}')
            itog.append(f'• Право создавать новое у контроллера: снято {snyato}' + (f', уже не было {uzhe}' if uzhe else '')
                        + ('' if snyato or uzhe or plohoe else ' (у контроллера уже нет Contributor в группах)'))
            ostanovleno = {'vm': 0, 'job': 0}
            spali = 0
            zashchishcheno: list[str] = []
            for r in CZ.resursy(az, uz['sub']):
                if str(r.get('resourceGroup', '')).lower() not in gruppy:
                    continue
                t, rid = r.get('type', ''), str(r.get('id', ''))
                if not rid.lower().startswith(f'/subscriptions/{sub}/resourcegroups/{str(r.get("resourceGroup", "")).lower()}/'.lower()):
                    continue  # id не из своей подписки и группы — не трогаем (Codex r6)
                if t in ('microsoft.compute/virtualmachines', 'microsoft.compute/virtualmachinescalesets', 'microsoft.app/jobs') and zashchishchen(r):
                    zashchishcheno.append(str(r.get('name', '?'))[:40])        # прод-сайт и всё с меткой защиты — не гасим никогда, говорим владельцу
                    continue
                if t in ('microsoft.compute/virtualmachines', 'microsoft.compute/virtualmachinescalesets'):
                    if str(r.get('sost') or '').lower() in ('powerstate/deallocated', 'powerstate/deallocating'):
                        spali += 1
                        continue
                    kuda, kak = f'{rid}/deallocate?api-version=2024-03-01', 'vm'
                elif t == 'microsoft.app/jobs':
                    kuda, kak = f'{rid}/stop?api-version=2024-03-01', 'job'
                else:
                    continue
                try:
                    st, d = az.zapros('POST', ARM, kuda)
                    if st in (200, 202, 204):
                        ostanovleno[kak] += 1
                    else:
                        plohoe.append(f'«{r.get("name", "?")}» не остановилась (код {kod_oshibki(d) or st})')
                except Exception:  # noqa: BLE001
                    plohoe.append(f'«{r.get("name", "?")}»: нет ответа — проверьте «{KNOPKA_ZAPUSHCHENO}»')
            itog.append(f'• Запросов на выключение машин принято: {ostanovleno["vm"]}' + (f' (ещё {spali} уже спали)' if spali else '')
                        + f'; запросов на остановку задач принято: {ostanovleno["job"]}')
            if zashchishcheno:
                itog.append('• 🛡 Не гашу, защищено меткой (прод-сайт и всё с «remlab-zashchita»): ' + ', '.join(zashchishcheno[:10]) + (f' и ещё {len(zashchishcheno) - 10}' if len(zashchishcheno) > 10 else ''))
        except (Otkaz, CZ.NeChitaetsya) as e:
            plohoe.append(str(e))
        except Exception as e:  # noqa: BLE001
            self._zhurnal('sboj', kod=type(e).__name__, shag='stop')
            plohoe.append('сбой связи с Azure')
        finally:
            self._zabyt(uz['secret'])
            az.snimayu = ''
        self._zhurnal('stop_vse', itog=' | '.join(itog + plohoe)[:300])
        prinyato = snyato + ostanovleno['vm'] + ostanovleno['job']
        golova = ('❗ Часть запросов не прошла' if prinyato else '❗ Ни один запрос не принят') if plohoe else (
            '✅ Запросы на остановку приняты' if prinyato else 'ℹ️ Останавливать было нечего: запросов не отправлял')
        tekst = golova + '\n' + '\n'.join(itog + [f'• ❗ {p}' for p in plohoe])
        tekst += ((f'\nАзур принял запросы ({prinyato}), но это ещё не значит, что всё остановилось: через 5 минут нажмите «{KNOPKA_ZAPUSHCHENO}» и сверьте. '
                   if prinyato else f'\nСверьте состояние кнопкой «{KNOPKA_ZAPUSHCHENO}». ')
                  + f'Не гашу: Container Apps, AKS и прочее без права у сторожа — смотрите «{KNOPKA_ZAPUSHCHENO}». '
                  'Вернуть контроллеру право может только владелец в портале: группа RemLab → Access control (IAM) → Add role assignment → Contributor.')
        return skryt(tekst, self._sekrety)

    def napominanie(self, state: dict) -> None:
        """Раз в сутки: ключ сторожа кончается через ≤ 30 дн. → одно сообщение владельцу."""
        srok = srok_klyucha(self.klyuch_file)
        segodnya = self.sejchas().strftime('%Y-%m-%d')
        if srok and (srok - self.sejchas()).days <= NAPOMNIT_ZA and state.get('napomnil') != segodnya:
            tekst, markup = TE.napominanie_klyucha(srok, self.sejchas())
            self.otvet(tekst, parse_mode='HTML', disable_web_page_preview=True, reply_markup=markup)
            state['napomnil'] = segodnya

    def predel_sutok(self, state: dict) -> None:
        """❗ раз в сутки, когда расход за сегодня по нашему расчёту (снимок: тарифы × часы, GPT по токенам) ≥ 80 долл. по всем службам (владелец TG 870).
        Только сообщение: платное не останавливается. Снимка нет, он устарел или не за сегодня — молчим (число не выдумываем)."""
        r = ST.segodnya_po_tarifam(SR.chitat(SNIMOK_FAJL), self.sejchas())
        if not r or r[0] < ST.PREDEL_SUTOK_VLADELCU or (state.get('predel_sutok') or {}).get('den') == r[2]:
            return
        if self.otvet(CZ.v_html(skryt(ST.predel_sutok_tekst(r[0], r[1]), self._sekrety)), parse_mode='HTML', disable_web_page_preview=True):
            state['predel_sutok'] = {'den': r[2], 'summa': round(r[0], 1)}

    def napominanie_kredita(self, state: dict) -> None:
        """Конец кредита Azure (`kredit_konec` в файле порогов): ⏰ за 7 дней и раньше КАЖДЫЙ день, пока дату не продлили; после конца — один раз.
        Дату поменяли — начинается заново. Нет файла или ключа — молчим."""
        p, _ = self._tekushchie_porogi()
        konec = P.kredit_konec(p)
        if not konec:
            return
        seichas = self.sejchas()
        porog = TE.porog_kredita((konec - seichas.date()).days)
        if porog is None:
            return
        bylo = state.get('napomnil_kredit') or {}
        segodnya = seichas.strftime('%Y-%m-%d')
        if bylo.get('data') == konec.isoformat() and (bylo.get('den') == segodnya or (porog == -1 and bylo.get('porog') == -1)):
            return                                                  # раз в сутки, пока не продлили; после конца — один раз
        k = P.kredit(p)
        tekst, markup = TE.napominanie_kredita(konec, seichas, f'{den_kredita(k[0])} долл. на {data_kredita(k[1], self._segodnya())}' if k else None)
        self.otvet(tekst, parse_mode='HTML', disable_web_page_preview=True, reply_markup=markup)
        state['napomnil_kredit'] = {'data': konec.isoformat(), 'porog': porog, 'den': segodnya}

    def napominanie_ostatka(self, state: dict) -> None:
        """К5: остаток кредита, который записал владелец (`kredit_ostatok` + дата), не больше резерва (`kredit_rezerv` из файла порогов, нет ключа — 120 долл.) — раз в сутки, пока не обновят запись
        или не пополнят. Бот сам ничего не считает (владелец 25.12, TG 5578): сравнивает записанное число с резервом. Нет записи или файла — молчим."""
        p, _ = self._tekushchie_porogi()
        k = P.kredit(p)
        rezerv = P.kredit_rezerv(p)
        if not k or k[0] > rezerv:
            return
        segodnya = self.sejchas().strftime('%Y-%m-%d')
        if (state.get('napomnil_ostatok') or {}).get('den') == segodnya and (state.get('napomnil_ostatok') or {}).get('data') == k[1].isoformat():
            return
        tekst, markup = TE.napominanie_ostatka(f'{den_kredita(k[0])} долл. на {data_kredita(k[1], self._segodnya())}', den_kredita(rezerv), self.sejchas())
        self.otvet(tekst, parse_mode='HTML', disable_web_page_preview=True, reply_markup=markup)
        state['napomnil_ostatok'] = {'data': k[1].isoformat(), 'den': segodnya}

    def napominanie_kursa(self, state: dict) -> None:
        """Раз в сутки: курс фунта в файле порогов записан больше 40 дней назад (`kurs_data`) → одно сообщение. Нет курса, даты или файла — молчим."""
        p, _ = self._tekushchie_porogi()
        kurs, data, seichas = P.kurs_gbp(p), P.kurs_data(p), self.sejchas()
        segodnya = seichas.strftime('%Y-%m-%d')
        if kurs and data and (seichas.date() - data).days > TE.KURS_STARYJ_DNEJ and state.get('napomnil_kurs') != segodnya:
            tekst, markup = TE.napominanie_kursa(kurs, data, seichas)
            self.otvet(tekst, parse_mode='HTML', disable_web_page_preview=True, reply_markup=markup)
            state['napomnil_kurs'] = segodnya

    def opros(self, state: dict, sohranit=None) -> None:
        with contextlib.suppress(Exception):
            self._progrev_po_vremeni()   # данные Azure — в фоне, чтобы кнопки не ждали (TG 709/768)
        st, d = self.tg('getUpdates', offset=state.get('offset', 0), timeout=50, allowed_updates=['message', 'edited_message', 'callback_query'])
        if st != 200 or not d.get('ok'):
            self._zhurnal('tg_oshibka', kod=str(st))
            self.spat(15)
            return
        self._state, self._sohranit = state, sohranit
        self.dolgi(state, sohranit)  # сообщения с секретом, которые ещё не удалены, — повтор в каждом опросе (Codex r5 №1)
        with contextlib.suppress(Exception):  # тревоги сторожа не должны мешать приёму ключа
            self.trevogi(state, sohranit)
        with contextlib.suppress(Exception):  # ждущая смена порога (15 минут) — тоже не мешает приёму ключа
            self.primenit_otlozhennye()
        for upd in d.get('result', []):
            self._zamorozhen = self._master()  # один снимок мастера на всё обновление: классификация и обработка видят одно и то же (Codex r7 №1)
            try:
                if state.get('v_rabote'):  # прошлый ключ не закрыт (не удалён и владелец не знает) — сперва его (Codex r4-2 №1)
                    self.vosstanovit(state, sohranit)
                predydushchij = state.get('offset', 0)
                state['offset'] = upd['update_id'] + 1
                m = upd.get('message') or upd.get('edited_message') or {}
                klyuch = self.klyuch_li(m)
                tolko = False
                if klyuch:  # ключ: вместе с offset (одной записью) — стадия «взято», id сообщения; без текста (Codex r4 №3)
                    if state.get('v_rabote'):
                        # прошлый всё ещё не закрыт — его стадию не затираем, новый ключ не принимаем. Сообщение нового — ОТДЕЛЬНЫЙ долг
                        # удаления, записанный вместе с offset: offset подтверждён только тогда, когда долг на диске (Codex r5 [критично] №1)
                        mid = m.get('message_id')
                        try:
                            self._dolg(mid, True, strogo=True)
                        except Exception:  # noqa: BLE001 — не записалось: offset назад, Telegram отдаст сообщение снова (_dolg сам откатил своё)
                            state['offset'] = predydushchij
                            raise
                        novoe = self.udalit(mid, uzhe_net=False)
                        if novoe:
                            self._dolg(mid, False)
                        self.otvet('❗ Прошлый ключ ещё не закрыт (жду, пока Telegram примет удаление или мой ответ). Новый ключ не принял'
                                   + (' и его сообщение удалил.' if novoe else ' — его сообщение я буду удалять, пока не получится; '
                                                                               'можете удалить его сами (долгое нажатие → Удалить).'))
                        continue
                    state['v_rabote'] = {'msg': m.get('message_id'), 'etap': 'vzyato', 'zapisi': []}
                    self._gotovo = False
                elif self.otvet_mastera(m) or self.tolko_udalit(m):
                    # ответ на шаге ID (вдруг секрет), пересланное, команда с «хвостом», секрет в тексте: долг удаления — вместе с offset;
                    # не записалось — offset назад (Codex r6 [критично] №1, r7 №1)
                    tolko = not self.otvet_mastera(m)
                    mid = m.get('message_id')
                    try:
                        self._dolg(mid, True, strogo=True)
                    except Exception:  # noqa: BLE001 — _dolg сам откатил добавленное, прежний долг по этому сообщению остаётся
                        state['offset'] = predydushchij
                        raise
                if sohranit:
                    try:
                        sohranit(state)  # отметка «взято» — ДО обработки: перезапуск посреди шагов не повторит то же сообщение (Codex r3 §3)
                    except Exception:  # noqa: BLE001 — не записалась: offset назад и стадии нет, Telegram отдаст сообщение снова
                        state['offset'] = predydushchij
                        if klyuch:
                            state.pop('v_rabote', None)
                        raise
                self.obrabotat(upd, klyuch=klyuch, udalit_tolko=tolko)
                if klyuch and self._gotovo and state.pop('v_rabote', None) is not None and sohranit:  # удалено или владелец знает
                    sohranit(state)
            finally:
                self._zamorozhen = _NET_ZNACHENIYA
        if state.get('v_rabote') and not d.get('result'):  # повтор незакрытого и в тихие минуты
            self.vosstanovit(state, sohranit)
        self.napominanie(state)
        with contextlib.suppress(Exception):  # напоминание про конец кредита не должно мешать приёму ключа (курс фунта теперь из ЕЦБ — напоминание о нём не шлём)
            self.napominanie_kredita(state)
        with contextlib.suppress(Exception):
            self.napominanie_ostatka(state)
        with contextlib.suppress(Exception):  # ❗ ворот Salad ночью — файл счётчика, не Azure и не Salad
            self.napominanie_salad(state)
        with contextlib.suppress(Exception):  # ❗ расход за сегодня ≥ 80 долл. — только сообщение владельцу
            self.predel_sutok(state)

    def _dolg(self, mid, dobavit: bool, strogo: bool = False) -> None:
        """Список `dolg_udalit` в состоянии: сообщения с секретом, удаление которых Telegram ещё не подтвердил. Номера, не тексты."""
        if self._state is None or mid is None:
            return
        spisok = self._state.setdefault('dolg_udalit', [])
        dobavlen = dobavit and mid not in spisok
        if dobavlen:
            spisok.append(mid)
        elif not dobavit and mid in spisok:
            spisok.remove(mid)
        if not spisok:
            self._state.pop('dolg_udalit', None)
        if self._sohranit:
            try:
                self._sohranit(self._state)
            except Exception:  # noqa: BLE001
                if strogo:
                    if dobavlen:  # откат только того, что добавили сейчас: прежний долг по тому же сообщению остаётся (Codex r8)
                        self._state.setdefault('dolg_udalit', [])
                        if mid in self._state['dolg_udalit']:
                            self._state['dolg_udalit'].remove(mid)
                        if not self._state['dolg_udalit']:
                            self._state.pop('dolg_udalit', None)
                    raise

    def trevogi(self, state: dict, sohranit=None) -> None:
        """Тревоги сторожа владельцу: файлы `{ts, tekst}` из папки `outbox` (их пишет remlab_guard.py; сторож в Telegram не ходит).
        Не больше 20 за опрос, по возрастанию имён; доставленные помнятся в состоянии (`outbox_poslano`), Telegram не ответил — повтор
        в следующем опросе (хуже всего — дубль после обрыва между отправкой и записью состояния). Файл удаляет сам сторож (старше суток).
        Текст — через `otvet` (там `skryt`), не длиннее 500 знаков; папка и файлы не ссылки, файл не больше 4 КБ."""
        papka = self.outbox
        if not os.path.isdir(papka) or os.path.islink(papka):
            return
        imena = sorted(f for f in os.listdir(papka) if re.fullmatch(r'[0-9]{8}T[0-9]{6}-[0-9]{2}\.json', f))
        poslano = [f for f in (state.get('outbox_poslano') or []) if f in imena]   # забываем то, чего в папке уже нет
        poslali, partii = 0, []
        for f in imena:
            if f in poslano:
                continue
            if poslali >= 20:
                break
            put = os.path.join(papka, f)
            tekst = ''
            if not os.path.islink(put):
                with contextlib.suppress(OSError, ValueError):
                    with open(put, encoding='utf-8') as fh:
                        t = json.loads(fh.read(4096)).get('tekst')
                    tekst = t.strip()[:500] if isinstance(t, str) else ''
            vid = self._k3_vid(tekst)
            if partii and tekst and vid is None and partii[-1]['vid'] is None and partii[-1]['tik'] == f[:15] and partii[-1]['teksty']:
                partii[-1]['fajly'].append(f)                   # тот же тик, не К3 — в то же сообщение
                partii[-1]['teksty'].append(tekst)
            else:
                partii.append(dict(tik=f[:15], vid=vid, fajly=[f], teksty=[tekst] if tekst else []))
            poslali += 1
        poslali = 0
        for pt in partii:
            if pt['teksty']:
                puls, svezho = self._puls_svezhij()
                schetchik = puls.get('schetchik') if puls and svezho and isinstance(puls.get('schetchik'), int) else None
                chasti = [TE.soobshchenie(t, schetchik) for t in pt['teksty']]
                html_, markup = chasti[0][0], chasti[0][1]
                if len(chasti) > 1:                             # одно сообщение на тик (совет 25.12, шаг 5): блоки через пустую строку, кнопки первого
                    html_ = '\n\n'.join(h for h, _ in chasti)[:4000]
                kl, otkr, zakr = pt['vid'] or (None, False, False)
                k3 = state.get(kl) if kl and isinstance(state.get(kl), dict) else {}
                pravleno = False
                if (otkr or zakr) and isinstance(k3.get('mid'), int) and not isinstance(k3.get('mid'), bool):
                    pravleno = self.pravit_po_nomeru(k3['mid'], html_, markup)
                    if pravleno and zakr:
                        state[kl] = None
                if not pravleno:
                    self.posl_mid = None
                    if not self.otvet(html_, parse_mode='HTML', disable_web_page_preview=True, reply_markup=markup):
                        self._zhurnal('trevoga_ne_ushla', fajl=pt['fajly'][0])
                        break                                       # Telegram не принимает — остальные позже, по порядку
                    if otkr and self.posl_mid:
                        state[kl] = {'mid': self.posl_mid}
                    elif zakr:
                        state[kl] = None
            for f in pt['fajly']:
                poslano.append(f)                               # пустой или битый файл тоже закрываем, иначе будет читаться вечно
                self._zhurnal('trevoga_ushla', fajl=f)
            state['outbox_poslano'] = poslano
            if sohranit:
                with contextlib.suppress(Exception):
                    sohranit(state)
        state['outbox_poslano'] = poslano

    # К3 «защита не работает»: ключ состояния, начало, конец. Одно сообщение на случай: повтор правит его на месте, «снова работает» правит то же (без звука).
    K3_VIDY = (('k3', r'(?:\[[^\]]*\] )?Azure не читается', r'(?:\[[^\]]*\] )?Azure снова читается \(не читался [0-9]+ мин\)'),
               ('k3_gpt', r'(?:\[[^\]]*\] )?❗ потолок GPT по токенам не работает', r'(?:\[[^\]]*\] )?потолок GPT по токенам снова работает'),
               ('k3_servisy', r'(?:\[[^\]]*\] )?❗ потолки сервисов по счёту Azure не работают', r'(?:\[[^\]]*\] )?потолки сервисов по счёту Azure снова работают'),
               ('k3_ceny', r'(?:\[[^\]]*\] )?❗ цены размеров машин не известны', r'(?:\[[^\]]*\] )?цены размеров машин снова известны'),
               ('k3_zakazy', r'(?:\[[^\]]*\] )?❗ заказы контроллера не читаются', r'(?:\[[^\]]*\] )?заказы контроллера снова читаются'))

    def _k3_vid(self, tekst: str):
        for kl, nach, kon in self.K3_VIDY:
            if re.match(nach, tekst):
                return kl, True, False
            if re.match(kon, tekst):
                return kl, False, True
        return None

    def dolgi(self, state: dict, sohranit=None) -> None:
        """Повтор удаления по каждому долгу; «not found» на повторе — удалено. Владельцу — раз в 30 минут, пока что-то не удаляется."""
        spisok = list(state.get('dolg_udalit') or [])
        ostalos = []
        for mid in spisok:
            ok = self.udalit(mid)
            self._zhurnal('udalil' if ok else 'ne_udalil', msg=mid, shag='dolg')
            if not ok:
                ostalos.append(mid)
        if len(ostalos) != len(spisok):
            for mid in spisok:
                if mid not in ostalos:
                    self._dolg(mid, False)
        sejchas = self.sejchas().timestamp()
        if ostalos and sejchas - state.get('dolg_skazal', 0) >= 1800:
            if self.otvet(f'❗ Не могу удалить {len(ostalos)} сообщ. с ключом в чате — удалите их сами (долгое нажатие → Удалить); я продолжу пробовать.'):
                state['dolg_skazal'] = sejchas
                if sohranit:
                    with contextlib.suppress(Exception):
                        sohranit(state)

    def vosstanovit(self, state: dict, sohranit=None) -> None:
        """После обрыва процесса посреди приёма ключа (в состоянии остался `v_rabote`): сообщение с ключом удалить ещё раз
        (если обрыв был до подтверждённого удаления), владельцу — что было сделано в Azure по журналу записей (Codex r4 №3).
        Стадия стирается только после ДОСТАВЛЕННОГО владельцу ответа; не дошёл — повтор при следующем опросе (Codex r4-2 №1).
        Удаление повторяется и для `ne_udalil` (Codex r4-2 №2); «not found» на повторе — удалено (первый вызов мог дойти)."""
        v = state.get('v_rabote')
        if not v:
            return
        if self._state is None:  # старт процесса: состояние ещё не передавали в opros
            self._state, self._sohranit = state, sohranit
        if v.get('etap') in ('vzyato', 'ne_udalil'):  # удаление не подтверждено — пробую ещё раз
            ok = self.udalit(v.get('msg'))
            self._zhurnal('udalil' if ok else 'ne_udalil', msg=v.get('msg'), shag='vosstanovit')
            if ok:
                v['etap'] = 'udalil_potom'
                with contextlib.suppress(Exception):
                    if sohranit:
                        sohranit(state)
            else:
                self._dolg(v.get('msg'), True)  # владельцу скажу, но бросать сообщение с ключом в чате нельзя — долг остаётся
            udal = ('Сообщение с ключом удалил, ключ не принят — вставьте его ещё раз.' if ok else
                    '❗ Сообщение с ключом удалить не смог — удалите его в чате сами (долгое нажатие → Удалить), ключ не принят.')
        elif v.get('etap') == 'udalil_potom':
            udal = 'Сообщение с ключом удалил, ключ не принят — вставьте его ещё раз.'
        else:
            udal = 'Сообщение с ключом было удалено.'
        if v.get('etap') == 'itog_ne_doshyol' and v.get('itog'):  # сообщение удалено, итог владельцу не дошёл — повторяем тот же итог
            if self.otvet('Повторяю итог, который не дошёл: ' + str(v['itog'])):
                state.pop('v_rabote', None)
                if sohranit:
                    sohranit(state)
            return
        # записан ли ключ: устойчивый признак `zapisan` (его не сбрасывают поздние записи Azure — отзыв старых секретов); либо
        # стадия «пишу» и в файле ТОТ ЖЕ номер записи (r5 №3–4); нет номера (старая запись) — по отпечатку файла
        if v.get('opid'):
            v_fajle = chitat_pole(self.klyuch_file, 'AZURE_KEY_OPID') == v['opid']
        else:
            v_fajle = otpechatok(self.klyuch_file) != v.get('do_zapisi')
        zapisan = bool(v.get('zapisan')) or v.get('etap') == 'klyuch_zapisan' or (v.get('etap') == 'pishu_klyuch' and v_fajle)
        sdelano = chto_v_azure(v.get('zapisi'), klyuch_zapisan=zapisan)
        if self.otvet(f'❗ Приём ключа прервался (бот перезапустился или Telegram не ответил). {udal} {sdelano}'):
            state.pop('v_rabote', None)
            if sohranit:
                sohranit(state)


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
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:  # 600 и без UMask службы (Codex r4-2)
        os.fchmod(f.fileno(), 0o600)
        json.dump(state, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, statef)
    dfd = os.open(os.path.dirname(os.path.abspath(statef)), os.O_RDONLY)  # переименование — на диск (Codex r4 №8)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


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
    pin = zakreplennyj_klient(KONTROLLER_FILE)  # без GUARD_CLIENT_ID ключ потом не примется — проба должна это сказать (круг 9)
    if not (pin and GUID.match(pin)):
        ploho.append(f'{KONTROLLER_FILE}: нет GUARD_CLIENT_ID (ID приложения remlab-guard, GUID) или он неверный')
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
    bot = Bot(token, zhurnal=Zhurnal(os.path.join(STATE_DIR, 'bot.log')), kurs_fajl=os.path.join(STATE_DIR, 'kurs-ecb.json'))
    with contextlib.suppress(Exception):
        bot.menyu()

    def sohranit(s):
        sohranit_sostoyanie(statef, s)
    with contextlib.suppress(Exception):
        bot.vosstanovit(state, sohranit)  # прошлый процесс оборвался посреди приёма ключа — доделать удаление и сказать владельцу
    while True:
        try:
            bot.opros(state, sohranit=sohranit)
            sohranit_sostoyanie(statef, state)
        except Exception as e:  # noqa: BLE001 — сеть Telegram: строка в журнал без тела, пауза, дальше (не трассировка в journal)
            bot._zhurnal('sboj', kod=type(e).__name__, shag='opros')
            with contextlib.suppress(Exception):
                bot.vosstanovit(state, sohranit)  # сбой посреди приёма — то же, что после обрыва
            bot.spat(15)


if __name__ == '__main__':
    sys.exit(main())
