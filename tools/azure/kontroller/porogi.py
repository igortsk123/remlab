"""Пороги контроллера Azure (план azure-01 §5 и §2а) — числа по умолчанию, коридор и проверка файла порогов.

Шаг 0: только чтение и проверка. Менять пороги будет владелец через бота сторожа (❓276); здесь — тот же набор чисел и тот же отпечаток,
чтобы контроллер видел, что сторож считает по тем же порогам (отпечаток в пульсе сторожа).
"""
import copy
import hashlib
import json
from datetime import date

# Размеры, что разрешены Policy (§1 п. 7, §2а). H100 нет без отдельного «да».
SKU = {
    'Standard_NC24ads_A100_v4': dict(klass='a100', vcpu=24, servis='gpu'),
    'Standard_NC48ads_A100_v4': dict(klass='a100', vcpu=48, servis='gpu'),
    'Standard_NV18ads_A10_v5': dict(klass='a10', vcpu=18, servis='gpu'),
    'Standard_NV36ads_A10_v5': dict(klass='a10', vcpu=36, servis='gpu'),
    'Standard_NC4as_T4_v3': dict(klass='t4', vcpu=4, servis='gpu'),
    'Standard_D8as_v5': dict(klass='cpu', vcpu=8, servis='cpu'),
    'Standard_D4as_v5': dict(klass='cpu', vcpu=4, servis='cpu'),
}
# Вид заявки → какие размеры можно и на какой сервис записывать траты.
VIDY = {
    'gpu_vm': dict(sku={k for k, v in SKU.items() if v['servis'] == 'gpu'}, servis='gpu'),
    'cpu_vm': dict(sku={'Standard_D8as_v5'}, servis='cpu'),
    'ci_vm': dict(sku={'Standard_D4as_v5', 'Standard_D8as_v5'}, servis='ci'),   # раннер Б: сборка образа на VM Spot (§2а)
    'ci_ca': dict(sku=set(), servis='ci'),                                      # раннер А: Container Apps job, цена за vCPU-с и ГиБ-с
    'gpt': dict(sku=set(), servis='gpt'),                                       # резерв максимальной цены пачки до запроса
}

PO_UMOLCHANIYU = {
    'mesyac': 2000,                       # потолок первого месяца (❓250)
    'preduprezhdeniya': [1400, 1600, 1800],
    'blok_novyh': 1800,                   # расчётно за месяц — новые дорогие задачи стоп
    'avariya': 1900,                      # сторож снимает права; контроллер — новые заявки нет
    'rezerv': 120,                        # запас кредита, который не трогаем (200 − 80 на раннеры, ❓272)
    'zapazdyvanie_dolya': 0.10,           # +10 % на запаздывание счёта
    'sutki_myagko': 75, 'sutki_zhestko': 110, 'chas': 10,
    'gpt_sutki': 20,
    'sutki_gpu': 30,                      # Z151-s1: видеокарты за сутки, долл. (владелец: «видеокарты 30 в сутки»); исполняет сторож в Z151-s2, число правит владелец кнопкой бота
    'potolki': {'gpu': 750, 'gpu_a100': 600, 'gpu_a10': 150, 'cpu': 300, 'gpt': 450, 'docint': 30, 'blob': 120, 'kopii': 40,
                'acr': 30, 'ochered': 20, 'monitor': 80, 'sejf': 5, 'funkcii': 10, 'postgres': 60, 'ci': 80, 'diski': 125},
    'parallel': {'gpu': 2, 'a100': 1, 'a10': 1, 'vm': 4, 'vcpu': 80, 'ci_ca': 4, 'ci_vm': 1},
    'zhizn_ch': {'vm': 6, 'ci_vm': 3, 'ci_ca': 1.5},
    'ci_ca_maks': {'vcpu': 4, 'gib': 8},
    'spot_maks': {'Standard_NC24ads_A100_v4': 1.20},
    'balans_blok_dnej': 3, 'balans_avariya_dnej': 7,
    'storozh_puls_s': 120, 'schet_molchit_min': 30, 'ceny_maks_ch': 24,
    'srok_stop_dnej': 2,
}

# Ключи, добавленные ПОСЛЕ того, как живой файл порогов был записан (Z151, приёмка a16 31.12): файл без такого ключа ГОДЕН (старый файл, выкладка в любом порядке), значение —
# умолчание отсюда; есть — проверяется по коридору. Ключ появляется в файле, когда владелец правит его кнопкой бота. Сторож в /opt автономен — держит копию числа (согласие держит тест).
NOVYE_S_UMOLCHANIEM = {'sutki_gpu': 30}

# Пороги, что лежат в файле (набор ключей проверяется строго, поэтому убрать их нельзя), но НЕ исполняются ни контроллером, ни сторожем: на экране бота их нет
# (совет 25.12, шаг 4: «порог без исполнения — исполнять или убрать с экрана»). Исполнили — вычеркнуть отсюда; структурный тест держит список честным.
# balans_avariya_dnej — «авария, если кредита хватит меньше N дней»: расчёта «хватит» нет (есть только «баланс не обновляли» — balans_blok_dnej);
# potolki.diski — диски отдельным потолком не считаются (их расход идёт в «Прочее» экрана «Что запущено» без потолка).
NE_ISPOLNYAETSYA = frozenset({'balans_avariya_dnej', 'potolki.diski'})

# Коридор (§3а, защита 4): выше — только правкой кода по слову владельца. Ниже нуля и ноль — нельзя.
KORIDOR = {'mesyac': 2000, 'blok_novyh': 2000, 'avariya': 2000, 'rezerv': 2000, 'zapazdyvanie_dolya': 1, 'sutki_myagko': 150,
           'sutki_zhestko': 150, 'chas': 50, 'gpt_sutki': 100, 'sutki_gpu': 100, 'balans_blok_dnej': 30, 'balans_avariya_dnej': 30,
           'storozh_puls_s': 600, 'schet_molchit_min': 240, 'ceny_maks_ch': 72, 'srok_stop_dnej': 30}
KORIDOR_VLOZH = {'potolki': 2000, 'parallel': 100, 'zhizn_ch': 24, 'ci_ca_maks': 16, 'spot_maks': 10}
# Необязательные ключи (файл годен и без них; есть — проверяются по коридору). kurs_gbp — доллары за фунт для экрана «Сервисы» бота (счёт Azure приходит в
# фунтах); пишет директор/владелец, из бота не меняется; нет ключа — суммы в фунтах не показываются (Z113 ❓46, директор 24.12).
# kredit_ostatok + kredit_data — остаток кредита Azure в долларах «как в портале» и дата (ГГГГ-ММ-ДД), на которую он записан: владелец присылает боту
# («💳 Остаток кредита»), бот пишет сюда с подтверждением и записью в историю правок (Z113 ❓53, директор 25.12). Оба ключа — вместе или ни одного.
# kredit_rezerv — резерв кредита, ниже которого бот напоминает (К5), долларов. Нет ключа — KREDIT_REZERV_PO_UMOLCHANIYU (120, как было); по слову владельца
# 26.12 (TG 5924, 405) резерв будет 500 от остатка (остаток = 5000 − расход с 21.12), поставит директор после включения счёта остатка. Число — только из файла порогов.
NEOBYAZATELNYE = {'kurs_gbp': (0.5, 3), 'kredit_ostatok': (0, 1_000_000), 'kredit_rezerv': (1, 100_000)}
KREDIT_REZERV_PO_UMOLCHANIYU = 120
KREDIT_DATA = 'kredit_data'
# kurs_data — дата (ГГГГ-ММ-ДД), на которую записан kurs_gbp; ставит тот, кто правит курс (раз в месяц, Z113 ❓58, директор 25.12). Только вместе с kurs_gbp;
# kurs_gbp без даты тоже годен (файлы, записанные до этого ключа).
KURS_DATA = 'kurs_data'
# kredit_konec — дата (ГГГГ-ММ-ДД), когда кончается кредит Azure; ставит директор по слову владельца (Z113 ❓55, 25.12); бот напоминает ⏰ за 30/14/7/3/1 день,
# в день конца и один раз после. Ключ необязателен и не связан с остатком кредита.
KREDIT_KONEC = 'kredit_konec'
# servisy_vkl — переключатели сервисов (совет 25.12, шаг 5): {имя сервиса: true/false}. Нет ключа или сервиса в нём — сервис ВКЛЮЧЁН. Выключенный: контроллер
# его не заказывает (отказ «сервис выключен владельцем»), сторож выключает то, что всё же появилось (то же действие, что при потолке). Имена — ключи `potolki`
# (gpu, cpu, gpt, ci, docint, blob, kopii, acr, ochered, monitor, sejf, funkcii, postgres). Включить обратно бот применяет через 15 минут (как ослабление порога).
SERVISY_VKL = 'servisy_vkl'
# boevoj_ostanovka — Z182-n3 (владелец, ❓472 «да»): true — сторож БОЕВОЙ только для остановки выключенного владельцем сервиса (`servisy_vkl`), даже когда файл режима /etc/remlab-guard.d/rezhim
# говорит «chitat»: сервисы плана №4–12 и CPU-машина. Остальное (видеокарты, GPT, лестница тревог, роль контроллера) по-прежнему только в полном боевом режиме. Нет ключа или не true — не боевой.
# Откат — false (или удалить ключ). cpu_vo_progon — true: CPU-машину можно остановить, даже когда на ней идёт прогон (ставит владелец кнопкой «Всё равно остановить»).
BOEVOJ_OSTANOVKA = 'boevoj_ostanovka'
CPU_VO_PROGON = 'cpu_vo_progon'
SERVISY_IMENA = frozenset(k for k in PO_UMOLCHANIYU['potolki'] if k not in ('gpu_a100', 'gpu_a10', 'diski'))
DOP_KLYUCHI = frozenset(NEOBYAZATELNYE) | {KREDIT_DATA, KURS_DATA, KREDIT_KONEC, SERVISY_VKL, BOEVOJ_OSTANOVKA, CPU_VO_PROGON}


def proverit(p):
    """Список ошибок файла порогов (пусто — годен). Лишний или пропущенный ключ — ошибка: молча по умолчанию не считаем."""
    osh = []
    esli = set(p) - DOP_KLYUCHI
    if not (set(PO_UMOLCHANIYU) - set(NOVYE_S_UMOLCHANIEM) <= esli <= set(PO_UMOLCHANIYU)):
        osh.append(f'ключи: лишние {sorted(esli - set(PO_UMOLCHANIYU))}, нет {sorted(set(PO_UMOLCHANIYU) - set(NOVYE_S_UMOLCHANIEM) - esli)}')
        return osh
    if ('kredit_ostatok' in p) != (KREDIT_DATA in p):
        osh.append('kredit_ostatok и kredit_data — только вместе')
    elif KREDIT_DATA in p and kredit(p) is None:
        osh.append(f'{KREDIT_DATA}={p[KREDIT_DATA]!r}: нужна дата ГГГГ-ММ-ДД, 2026–2100')
    if KREDIT_KONEC in p and kredit_konec(p) is None:
        osh.append(f'{KREDIT_KONEC}={p[KREDIT_KONEC]!r}: нужна дата ГГГГ-ММ-ДД, 2026–2100')
    if SERVISY_VKL in p:
        v = p[SERVISY_VKL]
        if not isinstance(v, dict) or set(v) - SERVISY_IMENA or not all(isinstance(x, bool) for x in v.values()):
            osh.append(f'{SERVISY_VKL}: нужен словарь {{имя сервиса: true/false}}, имена из {sorted(SERVISY_IMENA)}')
    for fl in (BOEVOJ_OSTANOVKA, CPU_VO_PROGON):
        if fl in p and not isinstance(p[fl], bool):
            osh.append(f'{fl}: нужно true или false')
    if KURS_DATA in p and 'kurs_gbp' not in p:
        osh.append('kurs_data — только вместе с kurs_gbp')
    elif KURS_DATA in p and kurs_data(p) is None:
        osh.append(f'{KURS_DATA}={p[KURS_DATA]!r}: нужна дата ГГГГ-ММ-ДД, 2026–2100')
    for k, (nizhe, vyshe) in NEOBYAZATELNYE.items():
        if k in p and (isinstance(p[k], bool) or not isinstance(p[k], (int, float)) or not nizhe <= p[k] <= vyshe):
            osh.append(f'{k}={p[k]!r} вне [{nizhe}, {vyshe}]')
    for k, gran in KORIDOR.items():
        if k not in p and k in NOVYE_S_UMOLCHANIEM:
            continue                                                      # старый файл без нового ключа — годен, берём умолчание
        v = p[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= gran:
            osh.append(f'{k}={v!r} вне (0, {gran}]')
    for k, gran in KORIDOR_VLOZH.items():
        if not isinstance(p[k], dict) or set(p[k]) != set(PO_UMOLCHANIYU[k]):
            osh.append(f'{k}: другой состав ключей')
            continue
        for kk, v in p[k].items():
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= gran:
                osh.append(f'{k}.{kk}={v!r} вне (0, {gran}]')
    pr = p['preduprezhdeniya']
    if not (isinstance(pr, list) and pr and all(isinstance(x, (int, float)) and 0 < x <= p['mesyac'] for x in pr) and pr == sorted(pr)):
        osh.append('preduprezhdeniya: по возрастанию, в пределах месяца')
    if not osh and not (p['blok_novyh'] <= p['avariya'] <= p['mesyac']):
        osh.append('нужно blok_novyh ≤ avariya ≤ mesyac')
    if not osh and p['sutki_myagko'] > p['sutki_zhestko']:
        osh.append('нужно sutki_myagko ≤ sutki_zhestko')
    return osh


def zagruzit(put):
    """Пороги из файла (JSON). Пути нет, файла нет, файл негоден — исключение: зашитые числа никому не отдаём, работать по «каким-то» порогам нельзя
    (Z113 2.1, P0-3, ТЗ владельца TG 5910). Общая для бота, сторожа и контроллера: пустой путь — ValueError, нет файла — FileNotFoundError."""
    if not put:
        raise ValueError('путь к файлу порогов обязателен')
    with open(put, encoding='utf-8') as f:
        p = json.load(f)
    osh = proverit(p)
    if osh:
        raise ValueError('пороги негодны: ' + '; '.join(osh))
    return p


def porog(p, k):
    """Верхний порог по имени: из файла, а у ключа из NOVYE_S_UMOLCHANIEM, которого в старом файле нет, — умолчание. Остальные ключи обязательны (KeyError, как раньше)."""
    if k in NOVYE_S_UMOLCHANIEM and k not in p:
        return NOVYE_S_UMOLCHANIEM[k]
    return p[k]


def servis_vklyuchen(p, imya):
    """Сервис включён? Нет ключа `servisy_vkl`, нет сервиса в нём или значение не true/false — включён: выключает только явное false владельца."""
    v = (p or {}).get(SERVISY_VKL)
    return not (isinstance(v, dict) and v.get(imya) is False)


def boevoj_ostanovka(p):
    """Боевая остановка выключенных сервисов включена? Только явное true: нет ключа, мусор, 1, «true» — нет."""
    return (p or {}).get(BOEVOJ_OSTANOVKA) is True


def cpu_vo_progon(p):
    """Владелец разрешил остановить CPU-машину во время прогона? Только явное true."""
    return (p or {}).get(CPU_VO_PROGON) is True


def kredit(p):
    """(остаток в долларах, дата) из файла порогов или None (нет ключей или негодны — остатка нет)."""
    p = p or {}
    v, d = p.get('kredit_ostatok'), p.get(KREDIT_DATA)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not isinstance(d, str) or len(d) != 10:
        return None
    try:
        dt = date.fromisoformat(d)
    except ValueError:
        return None
    return (v, dt) if 2026 <= dt.year <= 2100 else None


def _data(p, klyuch):
    d = (p or {}).get(klyuch)
    if not isinstance(d, str) or len(d) != 10:
        return None
    try:
        dt = date.fromisoformat(d)
    except ValueError:
        return None
    return dt if 2026 <= dt.year <= 2100 else None


def kredit_rezerv(p):
    """Резерв кредита для напоминания К5 (долларов): из файла порогов (`kredit_rezerv`), нет ключа или он негоден — 120, как было до этого ключа."""
    v = (p or {}).get('kredit_rezerv')
    lo, hi = NEOBYAZATELNYE['kredit_rezerv']
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else KREDIT_REZERV_PO_UMOLCHANIYU


def kredit_konec(p):
    """Дата конца кредита Azure (date) из файла порогов или None (нет ключа или негодна)."""
    return _data(p, KREDIT_KONEC)


def kurs_data(p):
    """Дата курса фунта (date) из файла порогов или None (нет ключа или негодна)."""
    d = (p or {}).get(KURS_DATA)
    if not isinstance(d, str) or len(d) != 10:
        return None
    try:
        dt = date.fromisoformat(d)
    except ValueError:
        return None
    return dt if 2026 <= dt.year <= 2100 else None


def kurs_gbp(p):
    """Доллары за фунт из файла порогов или None (ключа нет — курса нет)."""
    v = (p or {}).get('kurs_gbp')
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def otpechatok(p):
    """Отпечаток порогов — тот же у контроллера и сторожа; в пульсе сторожа другой → заявки отказаны."""
    return hashlib.sha256(json.dumps(p, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
