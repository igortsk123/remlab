#!/usr/bin/env python3
"""Clore.ai как вторая площадка машин для пробы формы/краски (T-20261213-clore-driver; владелец TG 5941/5949, совет 330 §2–§4).

Замер ведёт ТОТ ЖЕ `trellis_trial.run()` — он не менялся. Здесь только то, что он ждёт от площадки Salad:
  • `CloreMG.api(путь, метод, тело)` — «создать» (тело запоминаем, денег нет), «/start» (create_order — отсюда идут деньги), «GET /имя»;
  • `CloreBR.group_state / instances / stop_and_verify` — из `my_orders`, ssh и `cancel_order`;
  • `gw_factory` — тот же `Gateway`, но к `127.0.0.1` через ssh-туннель (`-L …:8000`).
Свежий код воркера и его окружение едут на машину по ssh (файлом и через stdin, не в заказе: у Clore env — ≤30 переменных по ≤1536 знаков,
а код ≈120 КБ); в заказе — только `ports {"22":"tcp"}` и `NVIDIA_VISIBLE_DEVICES`. Ключ Salad на чужую машину НЕ уходит.

Из конвейера: ключ `ploshchadka: clore` в `shagi*.json` (или `--dop`) — шаг зовёт `clore_driver.py trial <те же ключи, что у trellis_trial.py>`.
Образ — тот же, что на Salad: вход по ssh ставит сам Clore (`autossh_entrypoint`), переменные образа воркеру отдаём из окружения процесса 1.

Свои ворота Clore (владелец TG 5968; предел машин Salad не касается): не больше `mashin` машин на основу; «3 заказа подряд без работы → стоп» убрано (владелец TG 6656): серия перебирает машины, пока работа не сделана.
Потолка денег НЕТ (владелец TG 6165: предел — баланс кошелька): машину снимают только «не развернулась», «мертва», «нет хода» и молчащий драйвер; `--cap 0` — ничего не заказывать.
Кроме явно заданного (пробы): `--potolok-serii` или `run.py --potolok` (среда CLORE_POTOLOK_SERII) — сумма по заказам серии ≥ потолка: новых не берём,
живую снимаем (14.12: проба на 0,2 долл. истратила 0,393 — `--cap` у Clore деньги не держит).
Числа (предел развёртывания, цена, рейтинг, вход, часы аренды) — `tools/scout/rules/clore.json`, перечитываются на каждой проверке (TG 6060).
Машину берём из подходящих самую дешёвую; из белого списка (`belyj-spisok.txt` и `.tsv`) — первыми и без отсева по рейтингу и входу;
списки лежат в папке состояния (`~/remlab-logs/clore`): `.tsv` белого (быстро развернулась), чёрный и карантин пишет драйвер (и сторож), `.txt` белого — люди.
Чёрный и карантин (владелец TG 5717, 20.12; `uchest_sboy`, фразы — `chernyj_prichiny` в настройках): в чёрный (`chernyj-spisok.txt`, прежние записи — `.tsv`; не берём никогда) —
только не поднявшаяся за общий предел `zagruzka_max_min` и по слову директора/владельца; любая другая проблема машины — в карантин (`karantin-spisok.txt`, бессрочно),
такую берём, лишь когда чистых под отбор нет; новая проблема машины из карантина — в чёрный. Прежние строки чёрного разносит `clore_driver.py perenos --proba|--zapisat`.
Не развернулась машина — `zapusk_seriya` снимает её и берёт другую (TG 5970).

Срок отклика по входу (T-20261216-clore-pull): образ известного размера на машине с известным входом должен откликнуться за расчёт × `zagruzka_koef` + `zagruzka_zapas_min`
(от `zagruzka_min_min` до `zagruzka_verh_min`, `srok_po_vhodu_s`); не успела — снимаем, сервер в карантин (срок короче общего), берём следующую (владелец TG 6656).
Сторожа (сигнал `run()` — `a.cap = 0`, причина — в `summary.stopped_by`): контейнер ни разу не откликнулся по ssh за предел из настроек от заказа (TG 2543: 30 мин;
статус Clore не в счёт); откликавшаяся машина молчит 5 мин; 30 мин без хода.
Машина без работы гаснет сама (TG 6241): держимая — только пока есть работа, свободной дольше `prostoj_max_min` заказ снимает сторож
(умер и он — `clore_driver.py prostoj` из `salad/idle_guard.sh`, cron).
Если умрёт сам драйвер — отдельный процесс `clore_driver.py storozh <состояние>` снимает заказ (пульс протух 10 мин, машина не поднялась);
и сверху `rental_hours` заказа — `arenda_max_ch` часов.
"""
from __future__ import annotations

import contextlib
import fcntl
import glob
import json
import math
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
SALAD = os.path.normpath(os.path.join(HERE, '..', 'salad'))
for _p in (HERE, SALAD, os.path.join(SALAD, 'trellis')):
    if _p not in sys.path:
        sys.path.append(_p)
import clore_api as CA  # noqa: E402
from clore_api import vhod_mbit  # noqa: E402
import env_predel as EP  # noqa: E402 — код воркера частями из тела Salad и сторож размера переменных (Z99 к6)

PORTY = {'22': 'tcp'}                                  # воркер ходит только через ssh-туннель, порт 8000 наружу не открываем
KLYUCH_SSH = '~/.ssh/clore_ed25519'
PAPKA = '~/remlab-logs/clore'
PARALLEL_ZAKAZ_PO_UMOLCHANIYU = 3                      # владелец TG 6782/4654: по умолчанию заказываем 3 машины сразу, поднялась первая — остальные снимаем; потолка денег на поиск нет (он только у проб: --potolok)
KOMISSIYA_USD = 0.10                                   # разовая за создание on-demand заказа, прожившего > 10 мин (совет 330 §4)
BEZ_POTOLKA = 1e6                                      # что отдаём run() вместо --cap: по деньгам он машину не гасит (`cost >= a.cap`)
NASTROJKI = os.path.normpath(os.path.join(HERE, '..', 'rules', 'clore.json'))      # предел развёртывания, цена, рейтинг, вход, часы аренды — только там
KLYUCHI_NASTROEK = ('zagruzka_max_min', 'arenda_max_ch', 'cena_max_h', 'reyting_min', 'otzyvov_min', 'vhod_min_mbit', 'belyj_do_min', 'cuda_min', 'drayver_min', 'disk_min_gb', 'ram_min_gb', 'mrl_min_ch', 'prostoj_max_min')
CHERNYJ, BELYJ = CA.CHERNYE_FAYLY[0], CA.BELYE_FAYLY[1]      # сюда пишет драйвер
SROK_PO_VHODU = {'zagruzka_koef': 1.0, 'zagruzka_zapas_min': 2.0, 'zagruzka_min_min': 5.0, 'zagruzka_verh_min': 10.0}   # запасные значения; боевые — rules/clore.json
CHASTI_ZAGRUZKA_MIN = 9                                        # образ частей не встал за столько — берём другую; комиссия Clore — за заказ дольше 10 мин
SREDA_ZHURNALA_POTOLKA = 'CLORE_POTOLOK_ZHURNAL'                  # сюда пишем траты каждой машины — конвейер вычитает их до паспортов
SREDA_TOLKO_BELYE = 'CLORE_TOLKO_BELYE'             # среда запуска «1» — в ЭТОМ прогоне берём только белые (rules/clore.json не правим: его боевое значение включает только владелец)
SREDA_POTOLKA, PRICHINA_POTOLOK = 'CLORE_POTOLOK_SERII', 'potolok_deneg'   # явный потолок денег серии (пробы) и причина снятия по нему
BEZ_NOMERA_S = 600.0                                   # состояние без номера заказа старше — брошенное
ZAMENYAEM = ('obraz_ne_zagruzilsya', 'mashina_mertva', 'zakaza_net', 'zakaz_ne_poyavilsya', 'drayver_karty', 'vesa_ne_skachany')      # не развернулась/пропала/не та карта — берём другую
# причины снятия, которые считаются проблемой МАШИНЫ (чёрный/карантин); карта (`drayver_karty`) учитывается там, где проверена.
# Не машина: потолок денег, занятый :8000 (образ), не прошедшая установка (общий скрипт), молчащий драйвер, отказ площадки в заказе
SBOI_MASHINY = {'obraz_ne_zagruzilsya': '', 'mashina_mertva': 'машина замолчала', 'zakaza_net': 'заказ пропал из my_orders (Clore снял или не исполнил)',
                'zakaz_ne_poyavilsya': 'заказ отправлен, но не появился', 'net_hoda_30_min': 'нет хода 30 мин',
                'vesa_ne_skachany': 'веса к6 не скачаны за предел или sha256/проверка на машине не сошлись (k6-clore)'}      # карантин, не чёрный список (ответ советника 310 п. 5)
POTOLOK_UCHET_DOLYA = 0.5      # снята по потолку денег, образ не скачан, а прошло ≥ этой доли предела развёртывания — в карантин (иначе её возьмёт следующий заказ и снова потратит срок)
KARTA_SMI = 'nvidia-smi --query-gpu=name,driver_version --format=csv,noheader'
RASHOD_KAZHDYE_S = 3600                                # расход строкой раз в час (владелец TG 6165: потолка нет — видно, куда идут деньги)
RASHOD = 'rashod.tsv'
BEZ_PREDELA_MIN = 10 ** 7                              # предела времени прогона на Clore нет (TG 5910): пока идёт работа, снимаем только мёртвую / без хода
KARTA_SBOEV_MAX = 3                                    # nvidia-smi не отвечает разумно столько раз подряд — машина негодна
MERTVA_S = 300.0
BEZ_HODA_S = 1800.0
PROBA_SSH_S = 20.0                                     # не чаще: run() опрашивает каждые несколько секунд
PULS_S = 30.0
PULS_PROTUH_S = 600.0
PROSTOJ_ZAPAS_S = 600.0                                 # простой до снятия, если настройки не читаются; боевое число — rules/clore.json
ENV_MAX_N, ENV_MAX_ODNA, ENV_MAX_VSEGO = 30, 1536, 12288      # пределы env в create_order (docs.clore.ai)
NE_NUZHNY = ('TRIAL_WORKER_Z', 'NVIDIA_DRIVER_CAPABILITIES', 'DEPLOYMENT_EPOCH')      # из env тела Salad (по началу имени: и части TRIAL_WORKER_Z0…, ZN): код едет файлом, остальное — служебное Salad


class CloreOtkaz(Exception):
    pass


def say(*a) -> None:
    print(time.strftime('%H:%M:%S', time.gmtime()), 'clore:', *a, flush=True)


_NAST_PROSHLYE: dict = {}


def model_karty(karta: str) -> str:
    """«1x NVIDIA GeForce RTX 5090» → «NVIDIA GeForce RTX 5090» (так карту называет nvidia-smi)."""
    return re.sub(r'^\s*\d+x\s+', '', karta).strip()


def _baza(b) -> dict | None:
    """`chasti_baza`: пусто — части идут своим образом; задано не полностью — ошибка настроек, а не тихий возврат к тяжёлому образу."""
    if not b:
        return None
    return {**b, 'obraz': str(b['obraz']), 'skript': str(b['skript']), **{k: float(b[k]) for k in ('obraz_gib', 'vesa_gib', 'ustanovka_max_min')}}


def _prichiny(p) -> dict:
    """`chernyj_prichiny`: за что чёрный список (остальное — карантин). Пустая фраза совпала бы с любой строкой — отказ."""
    spiski = {k: p[k] for k in ('za_predel', 'po_slovu')}
    if not all(isinstance(v, list) and v and all(isinstance(x, str) and x.strip() for x in v) for v in spiski.values()):
        raise ValueError('chernyj_prichiny: za_predel и po_slovu — непустые списки фраз')
    if not isinstance(p['povtor'], str) or not p['povtor'].strip():
        raise ValueError('chernyj_prichiny: povtor — непустая строка')
    return {**spiski, 'povtor': p['povtor']}


def _k6_clore(b) -> dict | None:
    """`k6_clore` (образ k6-clore без весов): скачка при старте — не дольше 15 мин (ответ советника 310 п. 5); пусто — такой образ не запускаем, а не тихо как обычный."""
    if not b:
        return None
    d = {**b, 'skript': str(b['skript']), **{k: float(b[k]) for k in ('vesa_gib', 'ustanovka_max_min', 'vhod_min_mbit')}}
    if d['vhod_min_mbit'] <= 0:
        raise ValueError('k6_clore.vhod_min_mbit — положительное число: веса 22,6 ГиБ должны укладываться в предел установки')
    if not 0 < d['ustanovka_max_min'] <= 15:
        raise ValueError('k6_clore.ustanovka_max_min — от 0 до 15 мин (предел скачки весов, ответ советника 310)')
    return d


def nastrojki() -> dict:
    """Числа Clore из `NASTROJKI`; читается КАЖДЫЙ раз. Файл в эту секунду не читается (его правят) — действуют прежние значения этого процесса."""
    try:
        with open(NASTROJKI, encoding='utf-8') as f:
            d = json.load(f)
        tolko = d.get('tolko_belye', True)                                   # по умолчанию ТОЛЬКО белые (владелец TG 6732); снять можно лишь явным false в rules/clore.json — а create_order всё равно пустит только белый (clore_api.ne_belyj)
        if not isinstance(tolko, bool):                                      # "true" строкой не должно молча снять ограничение
            raise ValueError('tolko_belye — только true или false')
        tolko = tolko or os.environ.get(SREDA_TOLKO_BELYE) == '1'            # среда только ужесточает: снять «только белые» она не может
        karta = d['karta']
        if not isinstance(karta, str) or not model_karty(karta):
            raise ValueError('karta — строка как в marketplace: «1x NVIDIA GeForce RTX 5090»')
        d = {**{k: float(d[k]) for k in KLYUCHI_NASTROEK}, 'tolko_belye': tolko, 'karta': karta,
             'chasti_zagruzka_max_min': float(d.get('chasti_zagruzka_max_min', CHASTI_ZAGRUZKA_MIN)), 'chasti_baza': _baza(d.get('chasti_baza')), 'k6_clore': _k6_clore(d.get('k6_clore')),
             'parallel_zakaz': max(1, int(d.get('parallel_zakaz', PARALLEL_ZAKAZ_PO_UMOLCHANIYU))), 'chernyj_prichiny': _prichiny(d['chernyj_prichiny']),
             **{k: float(d.get(k, v)) for k, v in SROK_PO_VHODU.items()}}
    except (OSError, ValueError, KeyError, TypeError) as e:
        if not _NAST_PROSHLYE:
            raise CloreOtkaz(f'настройки Clore не читаются: {NASTROJKI}: {type(e).__name__}') from e
        say(f'❗ настройки Clore не читаются ({type(e).__name__}) — действуют прежние')
        return dict(_NAST_PROSHLYE)
    _NAST_PROSHLYE.clear()
    _NAST_PROSHLYE.update(d)
    return d


# ——— чёрный, карантин и белый списки машин: «сервер <tab> …», пишет драйвер ———
def chitat_spisok(papka: str, imya: str) -> dict:
    """{номер сервера: остальные поля строки}. Строки с # и без номера — пропуск."""
    out: dict = {}
    try:
        with open(os.path.join(papka, imya), encoding='utf-8') as f:
            for stroka in f:
                polya = stroka.rstrip('\n').split('\t')
                if polya[0].strip().isdigit():
                    out[int(polya[0])] = polya[1:]
    except OSError:
        pass
    return out


def data_london() -> str:
    return datetime.now(ZoneInfo('Europe/London')).strftime('%d.%m %H:%M')


SNYATO = 'snyato-spisok.txt'                                           # журнал: кого и почему сняли с чёрного/карантина после подъёма (`snyat_so_spiskov`); замок и отбор его не читают
ZAGOLOVKI = {SNYATO: '# сервер\tкогда\tснята: поднялась <дата> заказ N; из какого списка: прежняя запись\tзаказ\n',
             CHERNYJ: '# сервер\tкогда\tпочему\tзаказ — эти серверы не брать\n',
             CA.KARANTIN_FAYL: '# сервер\tкогда\tпочему\tзаказ — карантин: берём, только если чистых под отбор нет\n'}


def _dopisat(papka: str, imya: str, server_id: int, pochemu: str, zakaz) -> None:
    """Строка «сервер, когда, почему, заказ» в конец списка; вызывать под `zamok`."""
    path = os.path.join(papka, imya)
    novyj = not os.path.exists(path)
    with open(path, 'a', encoding='utf-8') as f:
        f.write((ZAGOLOVKI[imya] if novyj else '') + f'{server_id}\t{data_london()}\t{" ".join(str(pochemu).split())}' + ('' if zakaz is None else f'\t{zakaz}') + '\n')


def nomer_v_stroke(stroka: str) -> int | None:
    m = re.match(r'\s*(\d+)\b', stroka)
    return int(m[1]) if m else None


def _perepisat(path: str, stroki: list) -> None:
    tmp = f'{path}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(''.join(s + '\n' for s in stroki))
    os.replace(tmp, path)


def v_chernyj(papka: str, server_id: int, pochemu: str, zakaz=None) -> None:
    with zamok(papka):
        if server_id not in CA.chernyj_spisok(papka):
            _dopisat(papka, CHERNYJ, server_id, pochemu, zakaz)


def uchest_sboy(papka: str, server_id: int, pochemu: str, zakaz=None, *, za_predel: bool = False) -> str:
    """Один сбой машины (владелец TG 5717): не поднялась за общий предел (`za_predel`) — в чёрный; иначе в карантин; машина из карантина с НОВЫМ сбоем — в чёрный.
    Тот же заказ второй раз (увидели и драйвер, и сторож) повтором не считается. Возвращает, куда записали: 'chernyj' | 'karantin' | '' (уже учтён)."""
    povtor = nastrojki()['chernyj_prichiny']['povtor']
    with zamok(papka):
        if server_id in CA.chernyj_spisok(papka):
            return ''
        prezhnyaya = CA.karantin_spisok(papka).get(server_id)
        if prezhnyaya is not None:
            polya = prezhnyaya.split('\t')
            tot_zhe = zakaz is not None and len(polya) > 2 and polya[2] == str(zakaz)
            if tot_zhe and not za_predel:
                return ''
            _dopisat(papka, CHERNYJ, server_id, pochemu if tot_zhe else povtor + pochemu, zakaz)          # сперва в чёрный: обрыв между записями машину не теряет
            path = os.path.join(papka, CA.KARANTIN_FAYL)
            with open(path, encoding='utf-8', errors='replace') as f:
                _perepisat(path, [s for s in f.read().splitlines() if nomer_v_stroke(s) != server_id])
            return 'chernyj'
        imya = CHERNYJ if za_predel else CA.KARANTIN_FAYL
        _dopisat(papka, imya, server_id, pochemu, zakaz)
        return 'chernyj' if za_predel else 'karantin'


def za_chto_chernyj(prichina: str) -> bool:
    """Оставляет ли строка прежнего чёрного списка машину в чёрном: по слову, повтор после карантина или не поднялась за общий предел (минуты ≥ `zagruzka_max_min`)."""
    n = nastrojki()
    p, t = n['chernyj_prichiny'], prichina.strip().lower()
    if t.startswith(p['povtor'].strip().lower()) or any(t.startswith(f.lower()) for f in p['po_slovu']):
        return True
    minuty = (re.search(re.escape(f.lower()) + r'\s*(\d+(?:\.\d+)?)\s*мин', t) for f in p['za_predel'])
    return any(m and float(m[1]) >= n['zagruzka_max_min'] for m in minuty)


def perenos(papka: str, zapisat: bool, say_fn=print) -> int:
    """Разовый перенос прежнего чёрного списка по новому правилу: в чёрном остаётся только `za_chto_chernyj`, остальные строки — в карантин как есть.
    Берёт ОБА файла (`.txt` и `.tsv`): строка, оставшаяся в `.tsv`, держала бы машину в чёрном. `zapisat=False` — только печать.
    Прежние файлы не удаляются: копия `.txt` и сам `.tsv` уходят в `<папка списков>/../_k-ubore/`."""
    papka = os.path.abspath(os.path.expanduser(papka))
    with zamok(papka):
        kommentarii, prochie, po_serveram = [], [], {}
        for imya in CA.CHERNYE_FAYLY:                                         # .txt первым — его строка главнее
            try:
                with open(os.path.join(papka, imya), encoding='utf-8', errors='replace') as f:
                    stroki = f.read().splitlines()
            except FileNotFoundError:
                continue
            for s in stroki:
                sid = nomer_v_stroke(s)
                if sid is not None:
                    po_serveram.setdefault(sid, []).append(s)
                elif imya == CHERNYJ:
                    (kommentarii if s.startswith('#') else prochie).append(s)
        v_chernom, v_karantin = [], []
        uzhe = CA.karantin_spisok(papka)
        for sid, stroki in po_serveram.items():
            godnye = []
            for s in stroki:
                polya = s.split('\t')
                prichina = polya[2] if len(polya) > 2 else re.sub(r'^\s*\d+\b[ \t,;:]*(\d\d\.\d\d \d\d:\d\d)?[ \t,;:]*', '', s)      # строка, набранная руками без табов
                if za_chto_chernyj(prichina):
                    godnye.append(s)
            (v_chernom if godnye else v_karantin).append((sid, (godnye or stroki)[0]))
        say_fn(f'перенос чёрного списка в {papka}: машин {len(po_serveram)} → в чёрном остаётся {len(v_chernom)}, в карантин {len(v_karantin)}')
        for imya_spiska, spisok in (('чёрный', v_chernom), ('карантин', v_karantin)):
            for _sid, s in spisok:
                say_fn(f'{imya_spiska}: ' + s.replace('\t', ' | '))
        if not zapisat:
            say_fn('проба: ничего не записано')
            return 0
        if not v_karantin:
            say_fn('переносить нечего — файлы не трогаю')
            return 0
        arhiv = os.path.join(os.path.dirname(papka), '_k-ubore')
        os.makedirs(arhiv, exist_ok=True)
        metka = f'do-perenosa-{datetime.now(ZoneInfo("Europe/London")):%Y%m%d-%H%M%S}'
        txt, tsv = (os.path.join(papka, f) for f in CA.CHERNYE_FAYLY)
        kar = os.path.join(papka, CA.KARANTIN_FAYL)
        try:
            with open(kar, encoding='utf-8', errors='replace') as f:
                bylo = f.read().splitlines()
        except FileNotFoundError:
            bylo = [ZAGOLOVKI[CA.KARANTIN_FAYL].rstrip('\n')]
        if os.path.exists(txt):
            shutil.copy2(txt, os.path.join(arhiv, f'{CA.CHERNYE_FAYLY[0]}.{metka}'))
        _perepisat(kar, bylo + [s for sid, s in v_karantin if sid not in uzhe])      # сперва карантин: пока чёрный прежний, машины из выбора не выпадают
        _perepisat(txt, kommentarii + prochie + [s for _sid, s in v_chernom])
        if os.path.exists(tsv):
            shutil.move(tsv, os.path.join(arhiv, f'{CA.CHERNYE_FAYLY[1]}.{metka}'))   # _k-ubore на другом диске: os.replace падает EXDEV (20.12)
        say_fn(f'записано; прежние файлы — в {arhiv} (*.{metka})')
    return 0


def srok_po_vhodu_s(server: dict, obraz_gib: float | None, n: dict | None = None) -> float | None:
    """За сколько секунд от заказа машина обязана откликнуться по ssh, если образ скачивается по её входу (меньшее из медианы замеров и свежего):
    расчёт × `zagruzka_koef` + `zagruzka_zapas_min` (старт контейнера), не короче `zagruzka_min_min` и не длиннее `zagruzka_verh_min` (заказ дольше 10 мин — комиссия Clore).
    Журналы 15 развёртываний 13–16.12: образ 22 ГиБ при входе 286–468 Мбит/с откликался за 2–7 мин (≤0,86 от расчёта), не откликнувшиеся — не откликались никогда (9, 30, 31 мин).
    None — размер или вход неизвестны, либо `zagruzka_koef` ≤ 0 (правило выключено): остаётся общий предел."""
    n = n or nastrojki()
    if n['zagruzka_koef'] <= 0:
        return None
    t = vremya_zagruzki_s(obraz_gib, vhod_mbit(server)['vhod'])
    if t is None:
        return None
    return min(n['zagruzka_verh_min'] * 60.0, max(n['zagruzka_min_min'] * 60.0, n['zagruzka_koef'] * t + n['zagruzka_zapas_min'] * 60.0))


def snyat_so_spiskov(papka: str, server_id: int, zakaz=None) -> list:
    """Машина поднялась и карта проверена — она доказала, что рабочая: снимаем с чёрного (оба файла) и карантина, иначе замок `Clore.ne_belyj` откажет в её же повторном заказе
    (владелец TG 6732, директор 27.12: 124009 и 118273 висели в чёрном/карантине с ghcr-времён, а сами подняли заказы). Перед правкой — копия `.bak-snyato-<дата>`; причина не теряется:
    строка «снята: поднялась <дата> заказ N; из <файл>: <прежняя запись>» идёт в `snyato-spisok.txt` СНАЧАЛА (обрыв посередине машину не теряет). Возвращает имена файлов, откуда сняли."""
    with zamok(papka):
        nashli = []
        for imya in (*CA.CHERNYE_FAYLY, CA.KARANTIN_FAYL):
            path = os.path.join(papka, imya)
            try:
                with open(path, encoding='utf-8', errors='replace') as f:
                    stroki = f.read().splitlines()
            except OSError:
                continue
            chuzhie = [s for s in stroki if nomer_v_stroke(s) != server_id]
            if len(chuzhie) != len(stroki):
                nashli.append((imya, path, stroki, chuzhie, [s for s in stroki if nomer_v_stroke(s) == server_id]))
        for imya, path, stroki, chuzhie, svoi in nashli:
            _dopisat(papka, SNYATO, server_id, f'снята: поднялась {data_london()} заказ {zakaz}; из {imya}: {" | ".join(" ".join(s.split()) for s in svoi)}', zakaz)
            shutil.copy2(path, f'{path}.bak-snyato-{datetime.now(ZoneInfo("Europe/London")).strftime("%d%m-%H%M%S")}')
            _perepisat(path, chuzhie)
        return [n[0] for n in nashli]


def v_belyj(papka: str, server_id: int, minut: float) -> None:
    """Одна строка на сервер — с последним замером развёртывания."""
    with zamok(papka):
        path = os.path.join(papka, BELYJ)
        try:
            with open(path, encoding='utf-8') as f:
                stroki = [s for s in f.read().splitlines() if s.split('\t')[0].strip() != str(server_id)]
        except OSError:
            stroki = ['# сервер\tминут развёртывания\tкогда — эти серверы брать первыми']
        with open(path, 'w', encoding='utf-8') as f:
            f.write('\n'.join([*stroki, f'{server_id}\t{minut:.1f}\t{data_london()}']) + '\n')


# ——— выбор машины и тело заказа ———
def vremya_zagruzki_s(obraz_gib: float | None, down_mbit: float | None) -> float | None:
    if not obraz_gib or not down_mbit:
        return None
    return obraz_gib * 2 ** 30 * 8 / (down_mbit * 1e6)


def opisanie(server: dict, belye: dict) -> str:
    r, v = server.get('rating') or {}, vhod_mbit(server)
    c = CA.cena_v_sutki(server)
    return (f'машина {server.get("id")}: {f"{c / 24:.3f} долл/ч" if c else "цены нет"}, рейтинг {float(r.get("avg") or 0):.1f}×{r.get("cnt")}, '
            f'вход {v["vhod"]:.0f} Мбит/с (медиана {v["mediana"]:.0f}, свежий {v["svezhiy"]:.0f})' + (', из белого списка' if server.get('id') in belye else ''))


SREDA_KARTA, SREDA_TOLKO_IDS, SREDA_ZAGRUZKA_MIN = 'CLORE_KARTA', 'CLORE_TOLKO_IDS', 'CLORE_ZAGRUZKA_MAX_MIN'    # среда запуска; не заданы — всё как раньше


def tolko_id_sredy() -> set | None:
    """`CLORE_TOLKO_IDS` — целые через запятую; не задана — None (без ограничения). Кривое значение — ошибка: это деньги."""
    s = os.environ.get(SREDA_TOLKO_IDS, '').strip()
    if not s:
        return None
    try:
        return {int(x) for x in s.split(',') if x.strip()}
    except ValueError:
        raise ValueError(f'{SREDA_TOLKO_IDS}={s!r}: нужны номера серверов через запятую') from None


def zagruzka_max_min_sredy() -> float | None:
    """`CLORE_ZAGRUZKA_MAX_MIN` — свой предел развёртывания, мин (короче общего); не задана — None."""
    s = os.environ.get(SREDA_ZAGRUZKA_MIN, '').strip()
    if not s:
        return None
    v = float(s)
    if not 5 <= v <= 120:
        raise ValueError(f'{SREDA_ZAGRUZKA_MIN}={s!r}: от 5 до 120 минут')
    return v


def vybrat_servery(servers: list, n: int, cena_max_h: float | None = None, gpu: str | None = None, papka: str = PAPKA, *, obraz_gib: float | None = None,
                   za_min: float | None = None, vhod_min_mbit: float | None = None, tolko_belye: bool | None = None) -> list:
    """До `n` лучших свободных серверов (владелец TG 6782: «по 3 одновременно»): отсев `clore_api.podhodyat`; карта, диск, память, срок аренды, рейтинг и вход — из настроек;
    цена ≤ `cena_max_h`, не в чёрном списке; машины из карантина — только когда чистых не осталось ни одной (`clore_api.bez_karantina`, после всех фильтров). Порядок: белый список первым, дальше самый дешёвый (при равной цене — быстрее вход). Скорость по расчёту образа не отсеивает (TG 6086).
    `tolko_belye` в настройках — берём только белые. `vhod_min_mbit` — свой порог входа сверх общего (образ k6-clore: веса качает установка за 15 мин; берётся большее из двух)."""
    nast, papka = nastrojki(), os.path.expanduser(papka)
    cena_max_h = nast['cena_max_h'] if cena_max_h is None else cena_max_h
    belye = CA.belyj_spisok(papka)
    gpu = gpu or os.environ.get(SREDA_KARTA) or None            # CLORE_KARTA='1x NVIDIA GeForce RTX 4090' — карта ЭТОГО прогона вместо `karta` настроек (слово владельца TG 6399: пробуем и 4090; настройки не правим)
    ids = tolko_id_sredy()
    if ids is not None:                                         # CLORE_TOLKO_IDS='118275,90937' — в ЭТОМ прогоне только эти серверы: «по машине на драйвер», N драйверов сразу (владелец TG 6399)
        servers = [s for s in servers if s.get('id') in ids]
    if os.environ.get('CLORE_VHOD_MIN'):                          # CLORE_VHOD_MIN=<Мбит/с> — свой порог входа вместо порога образа (k6-clore 330 отсёк машину с 329); не задана — порог образа как раньше
        vhod_min_mbit = float(os.environ['CLORE_VHOD_MIN'])
    ok = [s for s in CA.podhodyat(servers, gpu=gpu or nast['karta'], disk_min=nast['disk_min_gb'], ram_min=nast['ram_min_gb'], mrl_min=int(nast['mrl_min_ch']), down_min=max(nast['vhod_min_mbit'], vhod_min_mbit or 0.0), ocenok=int(nast['otzyvov_min']), reyting_min=nast['reyting_min'], cuda_min=nast['cuda_min'], papka=papka, belye_lyubaya_karta=gpu is None)
          if CA.cena_v_sutki(s) / 24.0 <= cena_max_h and (not (nast['tolko_belye'] if tolko_belye is None else tolko_belye) or s.get('id') in belye) and uspeet_skachat(s, obraz_gib, za_min)]
    if (nast['tolko_belye'] if tolko_belye is None else tolko_belye):      # только белые: карантин — исключение без запасного входа (Codex 26.12)
        ok = [s for s in ok if s.get('id') not in CA.karantin_spisok(papka)]
        return sorted(ok, key=lambda s: (CA.cena_v_sutki(s), -vhod_mbit(s)['vhod']))[:max(1, n)]
    otobrany = sorted(CA.bez_karantina(ok, papka), key=lambda s: (s.get('id') not in belye, CA.cena_v_sutki(s), -vhod_mbit(s)['vhod']))
    tolko_belye_svobodnye = [s for s in otobrany if s.get('id') in belye]      # директор 26.12 (TG 5781): свободная белая есть — заказ только на неё, чужих рядом не берём
    return (tolko_belye_svobodnye or otobrany)[:max(1, n)]


def vybrat_server(servers: list, cena_max_h: float | None = None, gpu: str | None = None, papka: str = PAPKA, *, obraz_gib: float | None = None,
                  za_min: float | None = None, vhod_min_mbit: float | None = None, tolko_belye: bool | None = None) -> dict | None:
    """Лучший один сервер — первый из `vybrat_servery` (по умолчанию только белые — настройка `tolko_belye`, владелец TG 6732). `tolko_belye` — своё значение вместо общей настройки (фото-машина: только белый список)."""
    return next(iter(vybrat_servery(servers, 1, cena_max_h, gpu, papka, obraz_gib=obraz_gib, za_min=za_min, vhod_min_mbit=vhod_min_mbit, tolko_belye=tolko_belye)), None)


def uspeet_skachat(server: dict, obraz_gib: float | None, za_min: float | None) -> bool:
    """По замеру входа Clore образ скачается за `za_min`. Замер бывает старым и завышен — настоящая защита всё равно предел развёртывания."""
    if not obraz_gib or not za_min:
        return True
    t = vremya_zagruzki_s(obraz_gib, vhod_mbit(server)['vhod'])
    return t is not None and t <= za_min * 60.0


def net_mashiny() -> str:
    return 'подходящей машины нет' + (' — нет белой (настройка tolko_belye: берём только белый список, чужих не заказываем; владелец TG 6732)' if nastrojki()['tolko_belye'] else '')


def proverit_env(env: dict) -> None:
    dlinnye = [k for k, v in env.items() if len(str(v)) > ENV_MAX_ODNA]
    vsego = sum(len(k) + len(str(v)) for k, v in env.items())
    if len(env) > ENV_MAX_N or dlinnye or vsego > ENV_MAX_VSEGO:
        raise CloreOtkaz(f'env заказа вне пределов Clore: переменных {len(env)}, длинные {dlinnye}, всего {vsego} знаков')


def telo_zakaza(server: dict, obraz: str, chasy: int, pub: str = '') -> dict:
    env = {'NVIDIA_VISIBLE_DEVICES': 'all'}
    proverit_env(env)
    body = {'renting_server': server['id'], 'type': 'on-demand', 'currency': 'USD-Blockchain', 'image': obraz, 'ports': dict(PORTY), 'env': env,
            'autossh_entrypoint': True, 'rental_hours': chasy, 'required_price': CA.cena_v_sutki(server)}
    if pub:
        body['ssh_key'] = pub
    return body


def adres(order: dict | None) -> tuple[str, str] | None:
    """(хост, внешний порт ssh) из заказа: pub_cluster[0] + tcp_ports вида «22:2804»."""
    host = ((order or {}).get('pub_cluster') or [''])[0]
    port = next((p.split(':', 1)[1] for p in ((order or {}).get('tcp_ports') or []) if p.split(':', 1)[0] == '22' and ':' in p), '')
    return (host, port) if host and port else None


# ——— ssh ———
def svobodnyy_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class SSH:
    def __init__(self, host: str, port: str, known_hosts: str, key: str = KLYUCH_SSH):
        self.base = ['ssh', '-i', os.path.expanduser(key), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'StrictHostKeyChecking=accept-new',
                     '-o', f'UserKnownHostsFile={known_hosts}', '-p', str(port)]          # свой файл на заказ: тот же адрес у следующей аренды — другой ключ
        self.cel = f'root@{host}'

    def run(self, cmd: str, stdin: bytes | None = None, timeout: int = 120) -> tuple[int, str]:
        try:
            r = subprocess.run(self.base + [self.cel, cmd], input=stdin if stdin is not None else b'', capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            return 124, 'ssh: таймаут'
        except OSError as e:
            return 127, f'ssh: {type(e).__name__}'
        return r.returncode, (r.stdout + r.stderr).decode('utf-8', 'replace')

    def tunnel(self, lport: int):
        return subprocess.Popen(self.base + ['-N', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=3', '-o', 'ExitOnForwardFailure=yes',
                                             '-L', f'127.0.0.1:{lport}:127.0.0.1:8000', self.cel], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ——— что едет на машину ———
def razobrat_komandu(command: list | None) -> tuple[str, str]:
    """Команда тела Salad (`trellis_trial.worker_command`) → (подготовка перед воркером, чем запускать python)."""
    if not command:
        raise CloreOtkaz('в теле нет команды с кодом воркера (образ-образец без своего кода) — на Clore так не запускаем')
    if command[:2] == ['bash', '-c']:
        pre, tail = command[2].rsplit('\nexec ', 1)
        return pre, tail.split(' -u ')[0]
    return '', command[0]


# в сессии ssh нет переменных образа (PATH, пути весов, ключи pip), а воркер на них рассчитывает — берём их у процесса 1 контейнера
OKRUZHENIE_OBRAZA = ('while IFS= read -r -d \'\' kv; do case "$kv" in HOME=*|HOSTNAME=*|PWD=*|SHLVL=*|TERM=*|_=*) ;; *=*) export "$kv" ;; esac; '
                     'done < /proc/1/environ\n')
# системный python образа на Clore «externally managed» (проба 13.12): pip не ставит — свой venv поверх пакетов системы
SVOY_VENV = ('if [ -f "$(python3 -c \'import sysconfig; print(sysconfig.get_path("stdlib"))\')/EXTERNALLY-MANAGED" ] '
             '&& python3 -c \'import sys; sys.exit(sys.prefix != sys.base_prefix)\'; then\n'
             '  python3 -m venv --system-site-packages /opt/w/v0 || { apt-get update -qq && apt-get install -y -qq python3-venv && python3 -m venv --system-site-packages /opt/w/v0; }\n'
             '  export PATH=/opt/w/v0/bin:$PATH\nfi\n')


def paket(telo_salad: dict) -> tuple[bytes, str, str]:
    """(исходник воркера, env.sh, start.sh) из тела группы Salad: ровно то, что запустил бы Salad, включая список весов mv и pip-пины."""
    import kit_driver as KD
    bad = KD.group_fetch_refusal(telo_salad, 'заказ Clore')
    if bad:                                                          # Z103/1: тот же сторож, что у Salad — флаг докачки на ноде не уходит и на Clore
        raise CloreOtkaz(bad)
    c = telo_salad['container']
    env = dict(c.get('environment_variables') or {})
    komanda = c.get('command') or []
    if 'KIT_WORKER_Z' in env and komanda[1:-1] == ['-u', '-c']:      # общий набор (`kit_worker.bundle`): код — в env, команда — загрузчик его же
        src, pre, python = komanda[-1].encode(), '', komanda[0]
    elif EP.est(env, 'TRIAL_WORKER_Z'):
        src = EP.skleit(env, 'TRIAL_WORKER_Z')
        pre, python = razobrat_komandu(komanda)
    else:
        raise CloreOtkaz('в теле нет кода воркера (TRIAL_WORKER_Z0…/ZN или KIT_WORKER_Z)')
    v_ssh = {k: v for k, v in env.items() if not k.startswith(NE_NUZHNY)}
    bad = EP.otkaz_env(v_ssh)                                         # env.sh экспортирует их на машине: длинная — и воркер не стартует (E2BIG); отказ ДО заказа
    if bad:
        raise CloreOtkaz(bad)
    env_sh = ''.join(f'export {k}={shlex.quote(str(v))}\n' for k, v in v_ssh.items())
    start_sh = ('cd /opt/w || exit 1\n' + OKRUZHENIE_OBRAZA + '. ./env.sh\nmkdir -p "${HF_HOME:-/data/hf}" "${OUT_DIR:-/data/out}"\n' + SVOY_VENV
                + (pre + '\n' if pre else '') + f'exec {python} -u /opt/w/worker.py\n')
    return src, env_sh, start_sh


# установка на открытом базовом образе (`chasti_baza`): в фоне и один раз; `&` — только у setsid, иначе ssh держит канал открытым
PRICHINA_VESA = 'vesa_ne_skachany'                      # образ k6-clore: веса за 15 мин не скачались/не сошлись по sha256/полная проверка на машине не прошла
PRICHINA_USTANOVKA = 'ustanovka_ne_proshla'                # не в ZAMENYAEM: скрипт общий, на другой машине упадёт так же
USTANOVKA_PUSK = ('if [ -f /opt/w/ustanovka.pid ]; then exit 0; fi; setsid nohup bash /opt/w/ustanovka.sh > /opt/w/ustanovka.log 2>&1 < /dev/null '
                  '& echo $! > /opt/w/ustanovka.pid')
USTANOVKA_SOSTOYANIE = ('cd /opt/w || exit 1; if [ -f ustanovka.ok ]; then echo ok; elif kill -0 "$(cat ustanovka.pid)" 2>/dev/null; then echo idet; else echo sboy; fi; '
                        'grep "^ZAMER " ustanovka.log; tail -n 4 ustanovka.log')

K6_CLORE_METKA = 'remlab.tolko_clore'


def metka_obraza(image: str, auth: dict | None, metka: str = K6_CLORE_METKA, getter=None) -> str | None:
    """Метка из config-блоба образа (реестр, бесплатно): '1' — образ k6-clore (без весов), '' — метки нет. Не прочитали — None: образ не запускаем (как у kit_driver.check_image);
    иначе k6-clore пошёл бы обычным запуском без скачки весов — воркер офлайн упал бы на платной машине, а машину заподозрили бы зря (проверка советника 23.12, п. А)."""
    import kit_driver as KD
    try:
        host, repo, ref = KD.split_image(image)
        get = getter or KD.registry_getter(host, repo, auth)
        return str(KD.image_labels(get, repo, KD.image_manifest(get, repo, ref)).get(metka, ''))
    except Exception:  # noqa: BLE001
        return None


def baza_k6_clore(image: str, auth: dict | None, gib: float | None, n_k6: dict | None, getter=None, say_fn=None) -> tuple:
    """Образ k6-clore или обычный? → (baza | None, ГиБ для отбора по входу, код возврата | None). Метку не прочитали или образ k6-clore без настройки `k6_clore` — не запускаем (код 2)."""
    say_fn = say_fn or say
    metka = metka_obraza(image, auth, getter=getter)
    if metka is None:
        say_fn(f'метку {K6_CLORE_METKA} образа не прочитал — не знаю, нужна ли скачка весов; без неё не запускаю')
        return None, gib, 2
    if metka != '1':
        return None, gib, None
    if not n_k6:
        say_fn('образ k6-clore (метка remlab.tolko_clore), а в rules/clore.json нет k6_clore — без скачки весов не запускаю')
        return None, gib, 2
    return {**n_k6, 'obraz': image, 'obraz_gib': gib, 'fajly': 'k6'}, (gib or 0.0) + n_k6['vesa_gib'], None      # машине качать и образ, и веса — по этому отбираем вход


def k6_fajly(telo_salad: dict) -> list:
    """Файлы образа k6-clore, которые драйвер кладёт на машину по ssh ДО скачки весов (в образе их нет, ответ советника 310 п. 2): скрипт скачки, список весов с sha256 (один источник —
    worker_trellis.k6_vesa_sha), проверка образа и код воркера (проверка его импортирует). → [(путь на машине, байты)].
    Режим — PIXTEX_SHAPE_FROM задания (нет — k6): k6t (Z116, форма TRELLIS.2) качает свои веса; режим кладётся файлом k6_rezhim для проверки образа на машине."""
    src, _, _ = paket(telo_salad)
    rezhim = str(((telo_salad.get('container') or {}).get('environment_variables') or {}).get('PIXTEX_SHAPE_FROM') or 'k6')
    trellis = os.path.join(SALAD, 'trellis')
    if trellis not in sys.path:
        sys.path.append(trellis)
    import worker_trellis
    if rezhim not in worker_trellis.K6_REZHIMY:
        raise CloreOtkaz(f'образ k6-clore — только режимы {", ".join(worker_trellis.K6_REZHIMY)}, а у задания PIXTEX_SHAPE_FROM={rezhim}')
    chitat = lambda *p: open(os.path.join(HERE, *p), 'rb').read()
    return [('/opt/w/k6_vesa_pri_starte.py', chitat('k6_vesa_pri_starte.py')), ('/opt/w/k6_image_check.py', chitat('..', 'salad', 'trellis', 'k6_image_check.py')),
            ('/opt/w/vesa.json', json.dumps(worker_trellis.k6_vesa_sha(rezhim)).encode()), ('/opt/w/k6_rezhim', rezhim.encode()), ('/opt/w/worker_trellis.py', src)]


PORT_SVOBODEN = ('python3 -c "import socket; s=socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind((\'0.0.0.0\', 8000))"')
# прежний воркер гасим группой процессов (setsid: pid = группа); его задания и результаты отодвигаем — иначе новое задание с тем же именем вернёт старый ответ
SMENA_VORKERA = ('if [ -f /opt/w/pid ]; then P=$(cat /opt/w/pid); kill -TERM -$P 2>/dev/null; '
                 f'for i in $(seq 30); do {PORT_SVOBODEN} 2>/dev/null && break; sleep 1; done; kill -KILL -$P 2>/dev/null; sleep 1; fi; '
                 's=$(date +%s); for d in /tmp/trial_jobs /tmp/trial-out /data/out /tmp/trial_state.json; do if [ -e "$d" ]; then mv "$d" "$d.$s"; fi; done; ')


def komanda_starta(metka: str, smenit: bool = False) -> str:
    """Запуск один раз: повтор после обрыва ssh видит свою метку; чужой слушатель на :8000 (старый воркер из образа) — отказ, а не тихий старый код.
    `smenit` — машина держалась после прошлого прогона: сперва погасить его воркер."""
    m = shlex.quote(metka)
    return (f'if [ "$(cat /opt/w/metka 2>/dev/null)" = {m} ]; then echo uzhe; exit 0; fi; ' + (SMENA_VORKERA if smenit else '')
            + f'{PORT_SVOBODEN} || exit 98; '
            f'echo {m} > /opt/w/metka; setsid nohup bash /opt/w/start.sh > /var/log/clore-worker.log 2>&1 < /dev/null & echo $! > /opt/w/pid; echo ok')


# ——— состояние на диске и сторож-процесс ———
def zapisat_json(path: str, d: dict) -> None:
    tmp = f'{path}.{os.getpid()}.tmp'                  # пишут и драйвер, и сторож
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def tronut(path: str) -> None:
    with open(path, 'a', encoding='utf-8'):
        os.utime(path, None)


def zapustit_storozha(path: str) -> None:
    with open(path + '.storozh.log', 'ab') as log:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), 'storozh', path], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


def moy_zakaz(orders: list, server_id, t0: float):
    return next((o.get('id') for o in orders if o.get('si') == server_id and (o.get('ct') or 0) >= t0 - 60), None)


PRICHINA_STOROZHA = {'net_raboty': 'prostoj', 'obraz_ne_zagruzilsya': 'ne_podnyalas'}      # решение сторожа → причина отмены из правил (CA.PRICHINY_DRAJVERA)


def snyat_zakaz(c, oid, prichina) -> str:
    """'' — заказ снят (или уже был снят: order_not_active); иначе текст ошибки. `prichina` — из CA.PRICHINY_DRAJVERA (Z156), иначе клиент откажет."""
    try:
        c.cancel_order(oid, prichina=prichina)
    except CA.CloreError as e:
        if 'order_not_active' not in str(e):
            return str(e)[:200]
    except OSError as e:                              # URLError/таймаут: не знаем — повторить
        return f'нет ответа: {type(e).__name__}'
    return ''


# ——— свои ворота Clore (владелец TG 5968) ———
@contextlib.contextmanager
def zamok(papka: str):
    os.makedirs(papka, exist_ok=True)
    with open(os.path.join(papka, 'vorota.lock'), 'a', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def chitat_json(path: str, inache: dict) -> dict:
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return inache


def proverit_vorota(papka: str, osnova: str, orders: list, now: float, mashin: int = 1) -> None:
    """Не больше `mashin` машин на основу (конвейер: к4 — 1, к3 — до 3, владелец TG 5995). Вызывать под `zamok`.
    Состояния, чьих заказов уже нет, помечаются снятыми."""
    zhivye = {o.get('id') for o in orders}
    zanyato: list = []
    for p in glob.glob(os.path.join(papka, 'zakaz-*.json')):
        st = chitat_json(p, {})
        if not st or st.get('snyat') or st.get('osnova') != osnova:
            continue
        oid = st.get('order_id') or moy_zakaz(orders, st.get('server'), st.get('t0') or 0.0)
        if oid in zhivye or (oid is None and now - (st.get('t0') or 0.0) < BEZ_NOMERA_S):
            zanyato.append(f'{oid or "без номера"} {os.path.basename(p)}')
            continue
        zapisat_json(p, {**st, 'snyat': True})
    if len(zanyato) >= mashin:
        raise CloreOtkaz(f'машины «{osnova}» заняты: {len(zanyato)} из {mashin} (заказы: {"; ".join(zanyato)})')


def predel_storozha(st: dict) -> float:
    """Предел развёртывания, с, — по нынешним настройкам; не читаются — по записи драйвера. Свой предел заказа (`zagruzka_svoj` в записи, Z116 CLORE_ZAGRUZKA_MAX_MIN) главнее общего."""
    if st.get('zagruzka_svoj'):
        return float(st['zagruzka_max_s'])
    try:
        return nastrojki()['zagruzka_max_min'] * 60.0
    except CloreOtkaz as e:
        say('сторож:', str(e)[:150])
        return st['zagruzka_max_s']


def prostoj_s() -> float:
    """Сколько секунд держимая машина может стоять без работы, — из настроек на каждой проверке."""
    try:
        return nastrojki()['prostoj_max_min'] * 60.0
    except CloreOtkaz as e:
        say('сторож:', str(e)[:150])
        return PROSTOJ_ZAPAS_S


def reshenie_storozha(st: dict, now: float, puls_vozrast_s: float) -> str:
    if st.get('derzhat') and st.get('zagruzhen'):                    # держим (TG 2656), но только ПОКА есть работа (TG 6241)
        if st.get('svobodna'):                                       # прогон отпустил машину, следующий не взял
            bez_raboty = now - (st.get('svobodna_s') or now - puls_vozrast_s)
        else:                                                        # пульс свежий — драйвер работает; протух — прогона нет
            bez_raboty = puls_vozrast_s if puls_vozrast_s >= PULS_PROTUH_S else 0.0
        return 'net_raboty' if bez_raboty >= prostoj_s() else ''
    if not st.get('zagruzhen') and now - st['t0'] >= predel_storozha(st) + MERTVA_S:      # первым снимает драйвер; здесь — с запасом
        return 'obraz_ne_zagruzilsya'
    if puls_vozrast_s >= PULS_PROTUH_S:
        return 'drayver_molchit'
    return ''


def puls_vozrast(path: str, st: dict, clock) -> float:
    try:
        return clock() - os.path.getmtime(path + '.puls')
    except OSError:
        return clock() - (st.get('t0') or 0.0)


def snyat_bez_raboty(path: str, c, clock=time.time) -> bool | None:
    """Заказ, по которому работы нет: True — снят (или его уже нет), False — снять не вышло, None — не трогаем (пока ждали замок, работа появилась)."""
    papka = os.path.dirname(os.path.abspath(path))
    with zamok(papka):                                               # тем же замком машину берёт следующий прогон (`vzyat_derzhimuyu`)
        st = chitat_json(path, {})
        why = '' if not st or st.get('snyat') else reshenie_storozha(st, clock(), puls_vozrast(path, st, clock))
        if not why:
            return None
        try:
            orders = c.my_orders()
            oid = st.get('order_id') or moy_zakaz(orders, st.get('server'), st.get('t0') or 0.0)
            if oid is None or not any(o.get('id') == oid for o in orders):
                if oid is None and clock() - (st.get('t0') or 0.0) < BEZ_NOMERA_S:   # список мог отстать
                    return None
                zapisat_json(path, {**st, 'snyat': True})
                return True
            err = snyat_zakaz(c, oid, PRICHINA_STOROZHA.get(why, why))
            if err or any(o.get('id') == oid for o in c.my_orders()):
                say(f'❗ {why}: заказ {oid} не снят: {err or "всё ещё в my_orders"}')
                return False
        except (CA.CloreError, OSError) as e:
            say(f'❗ {why}: снятие не подтверждено:', str(e)[:150])
            return False
        zapisat_json(path, {**st, 'order_id': oid, 'snyat': True})
    stroka_snyatiya(papka, st, oid, clock, 'снят: нет работы' if why == 'net_raboty' else f'снят: {why}')
    return True


def stroka_snyatiya(papka: str, st: dict, oid, clock, sobytie: str) -> None:
    minut = (clock() - st['t0']) / 60
    usd = st.get('cena_h', 0.0) * minut / 60 + KOMISSIYA_USD
    say(f'машина {st.get("server")} «{st.get("osnova")}», заказ {oid} {sobytie}: {minut:.0f} мин, ≈{usd:.3f} долл.')
    try:
        with zamok(papka), open(os.path.join(papka, RASHOD), 'a', encoding='utf-8') as f:
            f.write(f'{data_london()}\t{st.get("osnova")}\t{st.get("server")}\t{oid}\t{minut:.0f}\t{usd:.3f}\t{sobytie}\n')
    except OSError as e:
        say('rashod.tsv не записан:', type(e).__name__)


def snyat_prostaivayushchie(papka: str, klient, clock=time.time) -> int:
    """Команда `prostoj` (cron, `salad/idle_guard.sh`): то же решение, что у сторожа заказа, — на случай, если сторож умер (перезагрузка). 1 — снять не вышло."""
    rc, c = 0, None
    for p in sorted(glob.glob(os.path.join(papka, 'zakaz-*.json'))):
        st = chitat_json(p, {})
        if not st or st.get('snyat') or not reshenie_storozha(st, clock(), puls_vozrast(p, st, clock)):
            continue
        try:
            c = c or klient()
        except CA.CloreError as e:
            say('❗ простаивающую машину не снять:', str(e)[:150])
            return 1
        if snyat_bez_raboty(p, c, clock) is False:
            rc = 1
    return rc


def storozh(path: str, c, clock=time.time, sleep=time.sleep) -> int:
    """Независимый от драйвера процесс: выходит, когда драйвер подтвердил снятие или сам снял заказ."""
    net = 0
    ne_na_svyazi = None
    orders: list = []
    while True:
        with open(path, encoding='utf-8') as f:
            st = json.load(f)
        if st.get('snyat'):
            return 0
        oid = st.get('order_id')
        try:
            orders = c.my_orders()
            oid = oid or moy_zakaz(orders, st['server'], st['t0'])
            net = net + 1 if oid and not any(o.get('id') == oid for o in orders) else 0
        except (CA.CloreError, OSError) as e:
            say('сторож: my_orders не прочитан:', str(e)[:100])
        if net >= 3:
            say(f'сторож: заказа {oid} в my_orders нет — снимать нечего')
            return 0
        why = reshenie_storozha(st, clock(), puls_vozrast(path, st, clock))
        if st.get('derzhat') and st.get('zagruzhen'):                  # держимую снимаем только мёртвую: Clore сам пишет «не на связи» дольше MERTVA_S
            o = next((o for o in orders if o.get('id') == oid), None)
            ne_na_svyazi = (clock() if ne_na_svyazi is None else ne_na_svyazi) if o and o.get('online') is False else None
            if ne_na_svyazi is not None and clock() - ne_na_svyazi >= MERTVA_S:      # учёт сбоя — ниже, после снятия
                why = 'mashina_mertva'
        if why == 'net_raboty':
            if snyat_bez_raboty(path, c, clock):
                return 0
            sleep(PULS_S)
            continue
        if why and oid:
            err = snyat_zakaz(c, oid, PRICHINA_STOROZHA.get(why, why))
            say(f'сторож: {why} → заказ {oid} ' + (f'❗ НЕ снят: {err}' if err else 'снят'))
            if not err:
                zapisat_json(path, {**st, 'order_id': oid, 'snyat': True})
                if why in SBOI_MASHINY:                        # молчащий драйвер и простой — не вина машины
                    za_predel = why == 'obraz_ne_zagruzilsya'
                    try:
                        chto = f'{nastrojki()["chernyj_prichiny"]["za_predel"][0]} {predel_storozha(st) / 60:.0f} мин' if za_predel else SBOI_MASHINY[why]
                        uchest_sboy(os.path.dirname(os.path.abspath(path)), st['server'], f'{chto} (снял сторож)', oid, za_predel=za_predel)
                    except (CloreOtkaz, OSError) as e:
                        say('❗ сторож: сбой машины не записан:', str(e)[:150])
                return 0
        elif why and clock() - st['t0'] > PULS_PROTUH_S:
            say(f'сторож: {why}, заказа в my_orders нет — выхожу')
            return 0
        sleep(PULS_S)


# ——— почему машина не поднялась (владелец TG ❓71): Clore лога pull не отдаёт — копим то, что отдаёт: адрес ssh, mon_container, online, ответ ssh ———
def novaya_diag() -> dict:
    return {'videli': 0, 'mon_max': 0, 'port': False, 'online_net': 0, 'ssh_rc': None, 'ssh_tekst': '', 'ssh_prob': 0}


def nablyudat(d: dict, o: dict | None) -> None:
    """Запомнить, что Clore показал по заказу в этот опрос."""
    if not o:
        return
    d['videli'] += 1
    d['mon_max'] = max(d['mon_max'], int(o.get('mon_container') or 0))
    d['port'] = d['port'] or adres(o) is not None
    d['online_net'] += o.get('online') is False


def zapomnit_ssh(d: dict, rc: int, tekst: str) -> None:
    d['ssh_rc'], d['ssh_tekst'], d['ssh_prob'] = rc, ' '.join(str(tekst).split())[-120:], d['ssh_prob'] + 1


def diagnoz(d: dict, minut: float) -> str:
    """Одна строка: что видно по заказу (не стартовал контейнер / ошибка ssh / нет порта / не на связи). Лога pull у Clore нет — выводим по признакам."""
    if not d['videli']:
        return 'заказ в my_orders не был виден'
    if d['ssh_rc'] == 0:
        return 'ssh отвечал'
    if not d['port']:
        chto = f'Clore за {minut:.0f} мин не выдал адрес ssh: контейнер не создан (pull образа не начался или не закончился)'
    else:
        t = d['ssh_tekst'].lower()
        if not d['ssh_prob']:
            chto = 'адрес ssh выдан, проб ssh не было'
        elif 'refused' in t:
            chto = 'порт ssh выдан, но sshd не слушает: контейнер не запущен (образ качается или не стартует)'
        elif 'reset' in t or 'kex_exchange' in t or 'closed by' in t:
            chto = 'порт ssh проброшен, но контейнер не отвечает на обмен ключами: не запущен (pull не завершён)'
        elif d['ssh_rc'] == 124 or 'timed out' in t or 'timeout' in t or 'таймаут' in t:
            chto = 'порт ssh выдан, не отвечает (таймаут): машина или её сеть не ответили'
        elif 'permission denied' in t:
            chto = 'ssh отвечает, но ключ не принят'
        else:
            chto = f'ssh не прошёл (код {d["ssh_rc"]}): {d["ssh_tekst"][:80]}'
    chto += '; контейнер по данным Clore ' + ('ни разу не стартовал (mon_container=0)' if not d['mon_max'] else f'стартовал (mon_container до {d["mon_max"]})')
    return chto + (f'; не на связи по Clore {d["online_net"]} опросов' if d['online_net'] else '')


def zapisat_rashod(papka: str, osnova: str, server_id, oid, minut: float, usd: float, sobytie: str) -> None:
    try:
        with zamok(papka), open(os.path.join(papka, RASHOD), 'a', encoding='utf-8') as f:
            f.write(f'{data_london()}\t{osnova}\t{server_id}\t{oid}\t{minut:.0f}\t{usd:.3f}\t{sobytie}\n')
    except OSError as e:
        say('rashod.tsv не записан:', type(e).__name__)


# ——— машина: один заказ ———
class CloreMashina:
    def __init__(self, c, server: dict, obraz: str, cap_usd: float, name: str, *, ssh_factory=SSH, papka: str = PAPKA, osnova: str = '', mashin: int = 1,
                 storozh_start=zapustit_storozha, gateway_cls=None, clock=time.time, sleep=time.sleep, pub: str = '', say_fn=say, puls: bool = True,
                 derzhat: bool = False, prezhniy: dict | None = None, karta: str = '', predel_usd: float | None = None, zagruzka_max_min: float | None = None,
                 baza: dict | None = None, obraz_gib: float | None = None, sosedi_servery: list | None = None):
        self.sosedi_servery = list(sosedi_servery or [])                    # «по 3 одновременно» (TG 6782): ещё серверы, заказываемые вместе с основным
        self.sosedi: list = []                                              # записи соседних заказов (и уступившей основной): server, oid, t0, path, ssh, diag, snyat…
        self.sosedi_zakazany, self.sosedi_t, self.dop_usd = False, None, 0.0   # dop_usd — траты уже снятых соседей
        self.diag = novaya_diag()
        self.obraz_gib = obraz_gib                                         # сколько машине качать: по её входу считается срок отклика (`srok_po_vhodu_s`)
        self.baza = baza                                                   # открытый базовый образ и скрипт установки по ssh (rules/clore.json `chasti_baza`)
        self.ustanovleno, self.ustanovka_idet, self.ust_t, self.zamery = False, False, None, []
        self.c, self.server, self.obraz, self.name, self.say = c, server, obraz, name, say_fn
        self.karta = karta                                                  # пусто — `karta` из настроек
        self.predel_usd = predel_usd                                        # остаток явного потолка серии, долл.; None — потолка нет (TG 6165)
        self.zagruzka_max_min = zagruzka_max_min                            # свой предел развёртывания (главнее общего, длиннее или короче); None — общий
        self.osnova, self.mashin = osnova or obraz, max(1, int(mashin))      # ворота: конвейер (без него — образ) и сколько машин ему можно
        if not prezhniy and not CA.cena_v_sutki(server):
            raise CloreOtkaz(f'сервер {server.get("id")}: нет цены в долларах')
        self.cena_h = prezhniy['cena_h'] if prezhniy else CA.cena_v_sutki(server) / 24.0   # цена держимого заказа — с аренды
        if cap_usd <= 0:
            raise CloreOtkaz('--cap 0: платное не заказываю')
        self.sboy_uchten = False
        self.chasy = max(1, min(int(nastrojki()['arenda_max_ch']), int(server.get('mrl') or 10 ** 6)))
        self.ssh_factory, self.storozh_start, self.gateway_cls = ssh_factory, storozh_start, gateway_cls
        self.clock, self.sleep, self.pub, self.nado_puls = clock, sleep, pub, puls
        self.papka = os.path.expanduser(papka)
        self.path = os.path.join(self.papka, f'zakaz-{name}.json')       # на каждый заказ — свой файл (имя дополняется временем)
        self.otkaz_ploshchadki = self.sdelano = False
        self.telo_salad = None
        self.oid = self.t0 = self.t1 = self.ssh = self.tunnel = None
        self.otpravlen = self.snyat_ok = self.gotov = self.vorker = False
        self.prichina = ''
        self.lport = 0
        self.molchit_s = self.proba_t = self.hod_t = None
        self.net = 0
        self.karta_ok = False
        self.karta_sboy, self.minut_vhoda = 0, 0.0
        self.rashod_t = None
        self.metki: dict = {}
        self._puls_stop = threading.Event()
        # держимая машина (TG 2656)
        self.derzhat = derzhat or bool(prezhniy)
        self.prikreplen, self.ostavlena, self.nadzor_est = bool(prezhniy), False, False
        self.metka, self.uchteno, self.t_zhdem = name, 0.0, None
        self.known_hosts = os.path.join(self.papka, f'known_hosts-{name}')
        if prezhniy:
            self.path, self.known_hosts = prezhniy['path'], prezhniy['known_hosts']
            self.oid, self.t0, self.otpravlen = prezhniy['order_id'], prezhniy['t0'], True
            self.uchteno = prezhniy.get('uchteno_usd', 0.0)          # что уже отнесено на прошлые прогоны
            self.rashod_t = self.t_zhdem = clock()
            self.metka = f'{name}-{int(clock())}'                    # новая метка — новый воркер с новым env

    def stoimost_progona(self) -> float:
        """Деньги этого прогона: у держимой машины — с конца прошлого (простой между ними тоже здесь)."""
        return max(0.0, self.trata() - self.uchteno)

    def potolok_ne_derzhit(self) -> bool:
        """Под явным потолком держим, только пока остаток покрывает простой до сторожа: сторож про потолок не знает."""
        return self.predel_usd is not None and self.predel_usd - self.stoimost_progona() <= self.cena_h * prostoj_s() / 3600.0

    def _nadzor(self) -> None:
        """Пульс драйвера и независимый сторож."""
        self.nadzor_est = True
        tronut(self.path + '.puls')
        self.storozh_start(self.path)
        self._puls_stop = threading.Event()
        if self.nado_puls:
            threading.Thread(target=self._puls, args=(self._puls_stop, self.path), name='clore-puls', daemon=True).start()

    def ostavit(self) -> bool:
        """Прогон кончился, машину не снимаем: заказ и состояние остаются следующему прогону того же конвейера."""
        if not self.ostavlena:
            self.zakryt_tunnel()
            self._puls_stop.set()
            self.t1, self.ostavlena = self.clock(), True
            self.zapisat()
            self.say(f'машину ДЕРЖИМ: сервер {self.server["id"]}, заказ {self.oid}, {self.cena_h:.3f} долл/ч, траты ≈{self.trata():.3f} долл; аренда ≤{self.chasy} ч от заказа, '
                     f'без работы {prostoj_s() / 60:.0f} мин — снимет сторож. Снять сейчас: clore_driver.py snyat {self.osnova}')
            self.stroka_rashoda('держим')
        return True

    # — пределы: по нынешним настройкам, не по запомненным при запуске —
    @property
    def predel_s(self) -> float:
        n = nastrojki()
        obshchiy = n['zagruzka_max_min']
        po_vhodu = srok_po_vhodu_s(self.server, self.obraz_gib, n)
        return min((self.zagruzka_max_min or obshchiy) * 60.0, po_vhodu if po_vhodu is not None else 1e12)      # свой предел (если задан) главнее общего — в обе стороны (Z116: холодные машины, 75 мин)

    # — деньги и состояние —
    def vremya_usd(self) -> float:
        return 0.0 if self.t0 is None else self.cena_h * ((self.t1 if self.t1 is not None else self.clock()) - self.t0) / 3600.0

    def trata_zakaza(self) -> float:
        return 0.0 if self.t0 is None else self.vremya_usd() + KOMISSIYA_USD

    def trata(self) -> float:
        """Заказ этой машины + уже снятые соседние заказы той же группы («по 3»)."""
        return self.trata_zakaza() + self.dop_usd

    def stroka_rashoda(self, sobytie: str) -> None:
        """Строка расхода в журнал прогона и в общий `rashod.tsv`; не записалась — машине это не помеха."""
        minut = 0.0 if self.t0 is None else ((self.t1 if self.t1 is not None else self.clock()) - self.t0) / 60
        self.say(f'расход: машина {self.server["id"]} «{self.osnova}», заказ {self.oid}: {minut:.0f} мин × {self.cena_h:.3f} долл/ч = {self.trata_zakaza():.3f} долл. с комиссией ({sobytie})'
                 + (f'; соседние заказы группы ≈{self.dop_usd:.3f} долл.' if self.dop_usd else ''))
        try:
            path = os.path.join(self.papka, RASHOD)
            with zamok(self.papka):
                novyj = not os.path.exists(path)
                with open(path, 'a', encoding='utf-8') as f:
                    f.write(('# когда\tконвейер\tсервер\tзаказ\tминут\tдолл (нарастающим по заказу)\tсобытие\n' if novyj else '')
                            + f'{data_london()}\t{self.osnova}\t{self.server["id"]}\t{self.oid}\t{minut:.0f}\t{self.trata_zakaza():.3f}\t{sobytie}\n')
        except OSError as e:
            self.say('rashod.tsv не записан:', type(e).__name__)

    def status(self) -> str:
        return 'running' if self.otpravlen and not (self.snyat_ok or self.ostavlena or (self.prikreplen and not self.nadzor_est)) else 'stopped'

    def zapisat(self) -> None:
        zapisat_json(self.path, {'name': self.name, 'osnova': self.osnova, 'order_id': self.oid, 'server': self.server['id'], 'cena_h': self.cena_h, 't0': self.t0,
                                 'zagruzka_max_s': self.predel_s, 'zagruzka_svoj': bool(self.zagruzka_max_min), 'zagruzhen': self.gotov or self.prikreplen, 'snyat': self.snyat_ok,
                                 'derzhat': self.derzhat, 'svobodna': self.ostavlena, 'svobodna_s': self.t1 if self.ostavlena else None, 'obraz': self.obraz, 'server_karta': self.server, 'chasy': self.chasy,
                                 'known_hosts': self.known_hosts, 'uchteno_usd': self.trata() if self.ostavlena else self.uchteno,
                                 'diagnoz': '' if self.gotov or self.prikreplen or self.t0 is None else self.diagnoz_tekst()})

    def diagnoz_tekst(self) -> str:
        return diagnoz(self.diag, 0.0 if self.t0 is None else ((self.t1 if self.t1 is not None else self.clock()) - self.t0) / 60)

    def _puls(self, stop: threading.Event, path: str) -> None:
        while not stop.wait(PULS_S):
            tronut(self.path + '.puls')                                    # путь может смениться: поднялась соседняя машина
            for s in self.sosedi:
                if not s['snyat']:
                    tronut(s['path'] + '.puls')

    # — «по 3 одновременно» (владелец TG 6782): соседние заказы; поднялась первая — остальные снимаем сразу —
    def _zapis_json(self, s: dict) -> None:
        zapisat_json(s['path'], {'name': self.name, 'osnova': self.osnova, 'order_id': s['oid'], 'server': s['server']['id'], 'cena_h': s['cena_h'], 't0': s['t0'],
                                 'zagruzka_max_s': self.predel_s, 'zagruzka_svoj': bool(self.zagruzka_max_min), 'zagruzhen': False, 'snyat': s['snyat'], 'derzhat': False, 'svobodna': False, 'svobodna_s': None,
                                 'obraz': self.obraz, 'server_karta': s['server'], 'chasy': s['chasy'], 'known_hosts': s['known_hosts'], 'uchteno_usd': 0.0,
                                 'sosed': True, 'diagnoz': s.get('diagnoz', '')})

    def _tekushchaya(self) -> dict:
        return {'server': self.server, 'oid': self.oid, 'cena_h': self.cena_h, 't0': self.t0, 'path': self.path, 'known_hosts': self.known_hosts, 'ssh': self.ssh,
                'diag': self.diag, 'snyat': False, 'uchten': self.sboy_uchten, 'chasy': self.chasy, 'prichina': '', 'usd': 0.0}

    def _zakazat_sosedej(self) -> None:
        """Заказы остальных серверов группы: у каждого свой файл состояния и сторож (драйвер умрёт — сторож снимет). Отказ площадки основной машине не мешает."""
        for srv in self.sosedi_servery:
            t = self.clock()
            chasy = max(1, min(int(nastrojki()['arenda_max_ch']), int(srv.get('mrl') or 10 ** 6)))
            s = {'server': srv, 'oid': None, 'cena_h': CA.cena_v_sutki(srv) / 24.0, 't0': t, 'ssh': None, 'diag': novaya_diag(), 'snyat': False, 'uchten': False, 'chasy': chasy,
                 'path': os.path.join(self.papka, f'zakaz-{self.name}-{int(t)}-s{srv["id"]}.json'), 'known_hosts': os.path.join(self.papka, f'known_hosts-{self.name}-s{srv["id"]}'),
                 'prichina': '', 'usd': 0.0}
            if not s['cena_h']:
                continue
            self.sosedi.append(s)
            self._zapis_json(s)
            tronut(s['path'] + '.puls')
            self.storozh_start(s['path'])
            try:
                self.c.create_order({**telo_zakaza(srv, self.obraz, chasy, self.pub)})
            except CA.CloreError as e:
                s['snyat'], s['prichina'] = True, f'площадка отказала в заказе: {str(e)[:80]}'
                self._zapis_json(s)
                self.say(f'сосед {srv["id"]}: заказ не создан —', str(e)[:100])
                continue
            except OSError:                                         # обрыв после отправки: заказ мог создаться — найдём в my_orders
                pass
            self.say(f'сосед по группе: сервер {srv["id"]}, {s["cena_h"]:.3f} долл/ч — поднимется первой, эта работает, остальные снимаю сразу')
        try:
            orders = self.c.my_orders()
        except CA.CloreError:
            orders = []
        for s in self.sosedi:
            if not s['snyat'] and s['oid'] is None:
                s['oid'] = moy_zakaz(orders, s['server']['id'], s['t0'])
                self._zapis_json(s)

    def _snyat_sosedej(self, pochemu: str) -> bool:
        """Снять заказы соседей (и уступившей основной). True — все подтверждённо сняты; не вышло — повторит следующий опрос."""
        vse = True
        for s in self.sosedi:
            if s['snyat']:
                continue
            try:
                if s['oid'] is None:
                    s['oid'] = moy_zakaz(self.c.my_orders(), s['server']['id'], s['t0'])
                if s['oid'] is None:
                    if self.clock() - s['t0'] < 120:                        # список мог отстать
                        vse = False
                        continue
                else:
                    err = snyat_zakaz(self.c, s['oid'], 'sosed_gruppy')
                    if err or any(o.get('id') == s['oid'] for o in self.c.my_orders()):
                        self.say(f'❗ сосед {s["server"]["id"]}: cancel_order {s["oid"]} не прошёл: {err or "всё ещё в my_orders"}')
                        vse = False
                        continue
            except (CA.CloreError, OSError) as e:
                self.say(f'❗ сосед {s["server"]["id"]}: снятие не подтверждено:', str(e)[:120])
                vse = False
                continue
            t1 = self.clock()
            minut = (t1 - s['t0']) / 60
            s['snyat'], s['prichina'] = True, s['prichina'] or pochemu
            s['usd'] = s['cena_h'] * (t1 - s['t0']) / 3600.0 + (KOMISSIYA_USD if t1 - s['t0'] > 600 else 0.0)      # комиссия — за заказ, прожившего > 10 мин
            s['diagnoz'] = diagnoz(s['diag'], minut)
            self.dop_usd += s['usd']
            self._zapis_json(s)
            self.say(f'сосед {s["server"]["id"]} (заказ {s["oid"]}) снят: {s["prichina"]}; {minut:.0f} мин × {s["cena_h"]:.3f} долл/ч = {s["usd"]:.3f} долл.; диагностика: {s["diagnoz"]}')
            zapisat_rashod(self.papka, self.osnova, s['server']['id'], s['oid'], minut, s['usd'], f'снят: {s["prichina"]}; диагностика: {s["diagnoz"]}')
        return vse

    def _sosedi_shag(self, t: float) -> dict | None:
        """Раз в `PROBA_SSH_S` — опросить соседей; вернуть первого, кто ответил по ssh."""
        if self.sosedi_t is not None and t - self.sosedi_t < PROBA_SSH_S:
            return None
        self.sosedi_t = t
        zhivye = [s for s in self.sosedi if not s['snyat']]
        if not zhivye:
            return None
        try:
            orders = self.c.my_orders()
        except CA.CloreError as e:
            self.say('my_orders (соседи) не прочитан:', str(e)[:100])
            return None
        for s in zhivye:
            tronut(s['path'] + '.puls')
            if s['oid'] is None:
                s['oid'] = moy_zakaz(orders, s['server']['id'], s['t0'])
                if s['oid'] is not None:
                    self._zapis_json(s)
            o = next((x for x in orders if x.get('id') == s['oid']), None) if s['oid'] is not None else None
            if o is None:
                if s['oid'] is not None:                                    # был виден и пропал: площадка сняла сама
                    s['snyat'], s['prichina'] = True, 'заказ пропал из my_orders (Clore снял или не исполнил)'
                    s['diagnoz'] = diagnoz(s['diag'], (t - s['t0']) / 60)
                    self._zapis_json(s)
                    self.say(f'сосед {s["server"]["id"]}: {s["prichina"]}; диагностика: {s["diagnoz"]}')
                    s['uchten'] = True
                    uchest_sboy(self.papka, s['server']['id'], f'{s["prichina"]}; {s["diagnoz"]}', s['oid'])
                continue
            nablyudat(s['diag'], o)
            a = adres(o)
            if o.get('online') is False or a is None:
                continue
            if s['ssh'] is None:
                s['ssh'] = self.ssh_factory(a[0], a[1], s['known_hosts'])
            rc, txt = s['ssh'].run('true', timeout=20)
            zapomnit_ssh(s['diag'], rc, txt)
            if rc == 0:
                return s
        return None

    def _podmena(self, s: dict) -> None:
        """Соседняя машина ответила раньше основной: работаем на ней, основную и остальных снимаем."""
        stary = self._tekushchaya()
        stary['prichina'] = f'другая машина ({s["server"]["id"]}) поднялась раньше'
        stary['uchten'] = True                                             # не провал: ни в чёрный, ни в карантин не пишем
        self.sosedi.remove(s)
        self.sosedi.append(stary)
        self.zakryt_tunnel()
        self.server, self.oid, self.cena_h, self.t0, self.path, self.known_hosts, self.ssh, self.diag, self.chasy = (
            s['server'], s['oid'], s['cena_h'], s['t0'], s['path'], s['known_hosts'], s['ssh'], s['diag'], s['chasy'])
        self.sboy_uchten, self.proba_t, self.molchit_s, self.net, self.rashod_t = False, None, None, 0, None
        self.zapisat()
        tronut(self.path + '.puls')
        self.say(f'соседняя машина {self.server["id"]} (заказ {self.oid}) ответила раньше основной {stary["server"]["id"]} — работаем на ней, остальных снимаю')
        self._snyat_sosedej(stary['prichina'])

    def _ne_podnyalas(self, server: dict, diag: dict, oid) -> None:
        """Машина не откликнулась за предел этого прогона: общий `zagruzka_max_min` — в чёрный, предел короче (по входу, образ частей) — в карантин."""
        n = nastrojki()
        minut = self.predel_s / 60
        uchest_sboy(self.papka, server['id'], f'{n["chernyj_prichiny"]["za_predel"][0]} {minut:.1f} мин (вход {vhod_mbit(server)["vhod"]:.0f} Мбит/с); {diagnoz(diag, minut)}',
                    oid, za_predel=minut >= n['zagruzka_max_min'])

    def _ne_podnyalis_sosedi(self) -> None:
        """Группа не поднялась за срок — учитываем всех, у кого свой провал (не уступившие)."""
        for s in self.sosedi:
            if s['snyat'] or s['uchten']:
                continue
            s['uchten'] = True
            self._ne_podnyalas(s['server'], s['diag'], s['oid'])

    def _uchest_prichinu(self) -> None:
        """Прогон решил снять машину из-за неё самой (`SBOI_MASHINY`) — записать один раз."""
        if self.sboy_uchten or self.prichina not in SBOI_MASHINY:
            return
        if self.prichina == 'zakaza_net':                       # заказ сняли мы сами (сторож, команда) или кончилась аренда — не машина
            if chitat_json(self.path, {}).get('snyat') or self.clock() - self.t0 >= self.chasy * 3600.0 - MERTVA_S:
                return
        self.sboy_uchten = True
        if self.prichina == 'obraz_ne_zagruzilsya':
            self._ne_podnyalas(self.server, self.diag, self.oid)
            self._ne_podnyalis_sosedi()
        else:
            uchest_sboy(self.papka, self.server['id'], f'{SBOI_MASHINY[self.prichina]}; {self.diagnoz_tekst()}', self.oid)

    def _uchest_potolok(self) -> None:
        """Сняли по потолку денег, когда образ так и не скачался, а срок почти вышел: машина уже показала себя (g2a 26.12: 122040 снята на 34-й минуте и не записана,
        g2b заказал её снова и потерял ещё 45 мин). Потолок — не вина машины, поэтому в карантин (запасной вариант), не в чёрный; новый сбой оттуда — в чёрный."""
        if self.prichina != PRICHINA_POTOLOK or self.sboy_uchten or self.gotov or self.prikreplen or self.t0 is None or not self.predel_s:
            return
        minut = (self.t1 - self.t0) / 60
        if minut * 60 < POTOLOK_UCHET_DOLYA * self.predel_s:
            return
        self.sboy_uchten = True
        uchest_sboy(self.papka, self.server['id'], f'снята по потолку денег на {minut:.0f}-й мин из {self.predel_s / 60:.0f}, образ не скачан (вход {vhod_mbit(self.server)["vhod"]:.0f} Мбит/с); {self.diagnoz_tekst()}', self.oid)

    # — создать / найти / снять —
    def najti(self, proby: int = 1):
        for i in range(proby):
            self.oid = moy_zakaz(self.c.my_orders(), self.server['id'], self.t0)
            if self.oid is not None:
                self.zapisat()
                break
            if i + 1 < proby:
                self.sleep(3)
        return self.oid

    def sozdat(self) -> None:
        """create_order не больше одного раза, пока не ясно, что прошлый отвергнут; номер заказа — из my_orders (create_order отвечает только {code: 0})."""
        if self.snyat_ok:
            raise CloreOtkaz('заказ уже снят — для новой работы нужна новая машина')
        if not self.otpravlen:
            paket(self.telo_salad)                                      # нет кода воркера — отказ ДО денег
            body = telo_zakaza(self.server, self.obraz, self.chasy, self.pub)
            with zamok(self.papka):
                proverit_vorota(self.papka, self.osnova, self.c.my_orders(), self.clock(), self.mashin)
                self.t0, self.otpravlen = self.clock(), True
                self.path = os.path.join(self.papka, f'zakaz-{self.name}-{int(self.t0)}.json')
                self.zapisat()                                          # сторож и ворота видят аренду раньше, чем пришёл ответ
            self._nadzor()
            try:
                self.c.create_order(body)
            except CA.CloreError:                                       # сервер ответил отказом: заказа нет (обрыв связи — другое исключение, заказ МОГ создаться)
                zapisat_json(self.path, {'snyat': True})
                self.otpravlen, self.t0, self.otkaz_ploshchadki = False, None, True
                self._puls_stop.set()
                raise
            self.otkaz_ploshchadki = False
            self.say(f'заказ отправлен: сервер {self.server["id"]}, {self.cena_h:.3f} долл/ч, аренда ≤{self.chasy} ч, развёртывание ≤{self.predel_s / 60:.0f} мин от заказа')
        if self.oid is None and self.najti(6) is None:
            raise CloreOtkaz('заказ отправлен, но номера в my_orders нет')
        if self.sosedi_servery and not self.sosedi_zakazany:
            self.sosedi_zakazany = True
            self._zakazat_sosedej()
        if self.ostavlena:                                        # run() остановил и снова запустил ту же машину
            self.ostavlena, self.nadzor_est, self.t1 = False, False, None
        if not self.nadzor_est:                                     # держимая: сторож мог не пережить перезагрузку
            paket(self.telo_salad)
            self._nadzor()
            self.zapisat()
            self.say(f'берём держимую машину: сервер {self.server["id"]}, заказ {self.oid}, {self.cena_h:.3f} долл/ч, на прошлых прогонах ≈{self.uchteno:.3f} долл.')

    def zakaz(self) -> dict | None:
        return next((o for o in self.c.my_orders() if o.get('id') == self.oid), None)

    def zakryt_tunnel(self) -> None:
        if self.tunnel is not None and self.tunnel.poll() is None:
            self.tunnel.terminate()
        self.tunnel = None

    def _prichina_otmeny(self) -> str:
        """Правило драйвера, по которому снимается основной заказ (CA.PRICHINY_DRAJVERA)."""
        if self.prichina in (PRICHINA_POTOLOK, 'mashina_mertva'):
            return self.prichina
        if not (self.gotov or self.prikreplen) or self.prichina in ZAMENYAEM:
            return 'ne_podnyalas'
        return 'srok_derzhaniya' if self.derzhat else 'konec_progona'

    def snyat(self) -> bool:
        """True — подтверждено: заказа в my_orders нет (или машину держим: `ostavit`)."""
        if not self.otpravlen or self.snyat_ok:
            return True
        if self.derzhat and (self.gotov or self.prikreplen) and self.prichina not in ZAMENYAEM:      # мёртвую снимаем и при «держать»
            if not self.potolok_ne_derzhit():
                return self.ostavit()
            self.prichina = self.prichina or PRICHINA_POTOLOK       # потолок денег сильнее «держать» (TG 2671)
        self.zakryt_tunnel()
        sosedi_snyaty = self._snyat_sosedej('группа снята') if self.sosedi else True
        try:
            if self.oid is None and self.najti(3) is None:
                if self.clock() - self.t0 < 120:                          # список мог отстать — вызывающий повторит
                    return False
            else:
                err = snyat_zakaz(self.c, self.oid, self._prichina_otmeny())
                if err:
                    self.say(f'❗ cancel_order {self.oid} не прошёл: {err}')
                    return False
                if self.zakaz() is not None:
                    return False
        except (CA.CloreError, OSError) as e:
            self.say('❗ снятие не подтверждено:', str(e)[:150])
            return False
        if not sosedi_snyaty:                                            # основной снят, соседи ещё нет — вызывающий повторит
            return False
        self.snyat_ok, self.t1 = True, self.clock()
        self._puls_stop.set()
        self._uchest_potolok()
        self.zapisat()
        self.say(f'заказ {self.oid} снят, траты ≈{self.trata():.3f} долл')
        self.stroka_rashoda('снят' + (f': {self.prichina}' if self.prichina else '') + ('' if self.gotov or self.prikreplen else f'; диагностика: {self.diagnoz_tekst()}'))
        return True

    # — вход на машину —
    def ustanovit(self) -> bool:
        """Открытый базовый образ: пакеты, код и веса ставит скрипт по ssh в фоне. True — стоит; пока идёт — `ustanovka_idet` (машина не «молчит»)."""
        if self.ustanovleno:
            return True
        if self.ust_t is None:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', self.baza['skript']), 'rb') as f:
                skript = f.read()
            fajly = [(f'umask 077; cat > {dst}', data) for dst, data in k6_fajly(self.telo_salad)] if self.baza.get('fajly') == 'k6' else []
            for cmd, data in (('mkdir -p /opt/w', None), *fajly, ('cat > /opt/w/ustanovka.sh', skript), (USTANOVKA_PUSK, None)):
                if self.ssh.run(cmd, stdin=data)[0] != 0:
                    return False
            self.ust_t = self.clock()
            self.say('установка на открытом базовом образе пошла:', self.baza['obraz'])
        rc, out = self.ssh.run(USTANOVKA_SOSTOYANIE, timeout=40)
        stroki = out.strip().splitlines()
        if rc != 0 or not stroki:
            return False
        for s in stroki[1:]:
            if s.startswith('ZAMER ') and s not in self.zamery:
                self.zamery.append(s)
                self.say('установка:', s[6:])
        if stroki[0] == 'ok':
            self.ustanovleno, self.hod_t = True, self.clock()          # счётчик «нет хода» — с готовой машины
            self.say(f'установка готова: {(self.clock() - self.ust_t) / 60:.1f} мин')
            return True
        if stroki[0] == 'sboy' or self.clock() - self.ust_t >= float(self.baza['ustanovka_max_min']) * 60.0:
            self.prichina = self.prichina or (PRICHINA_VESA if self.baza.get('fajly') == 'k6' else PRICHINA_USTANOVKA)      # k6-clore: скачка/проверка веса — вина машины (карантин)
            self.say('установка не вышла:', ' | '.join(stroki[-4:])[:600])
            return False
        self.ustanovka_idet = True
        return False

    def razvernut(self) -> None:
        src, env_sh, start_sh = paket(self.telo_salad)
        if self.baza:                                                  # то, что в своём образе задано ENV; значения группы — ниже и главнее
            env_sh = ''.join(f'export {k}={shlex.quote(str(v))}\n' for k, v in (self.baza.get('env') or {}).items()) + env_sh
        for cmd, data in (('mkdir -p /opt/w', None), ('umask 077; cat > /opt/w/worker.py', src), ('umask 077; cat > /opt/w/env.sh', env_sh.encode()),
                          ('umask 077; cat > /opt/w/start.sh', start_sh.encode()), (komanda_starta(self.metka, smenit=self.prikreplen), None)):
            rc, out = self.ssh.run(cmd, stdin=data)
            if rc == 98:
                self.prichina = 'port_8000_zanyat'
                raise CloreOtkaz('на :8000 уже кто-то слушает (старый воркер из образа?)')
            if rc != 0:
                raise OSError(f'ssh rc {rc}: {out[-200:]}')
        self.vorker = True
        self.say(f'воркер запущен: код {len(src)} байт по ssh')

    def proverit_kartu(self) -> bool:
        """Драйвер карты — по nvidia-smi самой машины (TG 2479): карта не из настроек `karta` или драйвер старше `drayver_min` — снять, в чёрный список, взять другую."""
        rc, out = self.ssh.run(KARTA_SMI, timeout=40)
        if rc in (124, 255):                              # ssh не дошёл — это не приговор карте
            return False
        m = re.search(r'^([^,\n]+),\s*(\d+)\.', out, re.M) if rc == 0 else None
        n = nastrojki()
        minimum = int(n['drayver_min'])
        if m and model_karty(self.karta or n['karta']) in m[1] and int(m[2]) >= minimum:
            return True
        self.karta_sboy += 1
        if not m and self.karta_sboy < KARTA_SBOEV_MAX:
            return False
        chto = f'{m[1].strip()}, драйвер {m[2]} (нужен ≥{minimum})' if m else f'nvidia-smi не отвечает: rc {rc} {out.strip()[-120:]}'
        chto = ' '.join(chto.split())
        self.say('карта не годится:', chto)
        self.prichina = self.prichina or 'drayver_karty'
        uchest_sboy(self.papka, self.server['id'], chto, self.oid)
        return False

    def svyaz(self, o: dict) -> bool:
        self.ustanovka_idet = False
        if o.get('online') is False:
            return False
        if self.tunnel is not None and self.tunnel.poll() is None:
            return True
        self.tunnel = None
        a = adres(o)
        if a is None:
            return False
        if self.ssh is None:
            self.ssh = self.ssh_factory(a[0], a[1], self.known_hosts)
        rc, txt = self.ssh.run('true', timeout=30)
        zapomnit_ssh(self.diag, rc, txt)
        if rc != 0:
            return False
        if not self.gotov:
            self.gotov, self.hod_t = True, self.clock()
            self.zapisat()
            self.minut_vhoda = (self.clock() - self.t0) / 60
            self.say(f'машина отвечает по ssh: {self.minut_vhoda:.1f} мин от создания' + (' (держимая)' if self.prikreplen else ''))
        if not self.karta_ok:
            if not self.proverit_kartu():
                return False
            self.karta_ok = True
            try:
                snyato = snyat_so_spiskov(self.papka, self.server['id'], self.oid)
            except OSError as e:                                          # списки не вышло поправить — подъём из-за этого не рвём
                snyato = []
                self.say(f'не смог снять машину {self.server["id"]} с чёрного/карантина: {e}')
            if snyato:
                self.say(f'машина {self.server["id"]} поднялась — снята с {", ".join(snyato)} (причина в {SNYATO})')
            if not self.prikreplen and self.minut_vhoda <= nastrojki()['belyj_do_min']:
                v_belyj(self.papka, self.server['id'], self.minut_vhoda)
        try:
            if not self.vorker:
                if self.baza and not self.ustanovit():
                    return False
                self.razvernut()
        except (OSError, CloreOtkaz) as e:
            self.say('развёртывание не вышло:', str(e)[:200])
            return False
        self.lport = self.lport or svobodnyy_port()
        self.tunnel = self.ssh.tunnel(self.lport)
        self.sleep(1)
        return self.tunnel.poll() is None

    def shag(self) -> str | None:
        """Один опрос: 'running' (воркер запущен, туннель открыт) · 'downloading' (ждём) · None (машины нет). Причина снятия — в `prichina`."""
        sostoyanie = self._opros()
        self._uchest_prichinu()
        return sostoyanie

    def _opros(self) -> str | None:
        if not self.otpravlen or self.snyat_ok or self.ostavlena:
            return None
        t = self.clock()
        if self.predel_usd is not None and self.stoimost_progona() >= self.predel_usd:
            self.prichina = self.prichina or PRICHINA_POTOLOK        # не из ZAMENYAEM: другую машину не берём
        if self.rashod_t is None:
            self.rashod_t = self.t0
        if t - self.rashod_t >= RASHOD_KAZHDYE_S:
            self.rashod_t = t
            self.stroka_rashoda('идёт')
        try:
            if self.oid is None and self.najti() is None:
                o = {}
                if t - self.t0 >= 120:                        # обрыв на create_order, и заказ так и не появился
                    self.prichina = self.prichina or 'zakaz_ne_poyavilsya'
            else:
                o = self.zakaz()
        except CA.CloreError as e:
            self.say('my_orders не прочитан:', str(e)[:100])
            return 'running' if self.tunnel is not None else 'downloading'
        if o is None:
            self.net += 1
            if self.net >= 3:
                self.prichina = self.prichina or 'zakaza_net'
            return None
        self.net = 0
        nablyudat(self.diag, o)
        est = False
        if self.tunnel is not None and self.tunnel.poll() is None and o.get('online') is not False:
            est = True
        elif self.tunnel is not None or self.proba_t is None or t - self.proba_t >= PROBA_SSH_S:      # упавший туннель поднимаем сразу
            self.proba_t = t
            est = self.svyaz(o)
        if self.sosedi:                                  # «по 3 одновременно» (TG 6782): первая поднявшаяся работает, остальные — снять сразу
            if self.gotov:
                self._snyat_sosedej('другая машина группы поднялась первой')
            elif not est and not self.prikreplen:
                pobeditel = self._sosedi_shag(t)
                if pobeditel is not None:
                    self._podmena(pobeditel)
                    return 'downloading'
        if est or self.ustanovka_idet:                  # идёт установка по ssh — машина отвечает, просто воркера ещё нет
            self.molchit_s = None
        else:
            if not self.gotov:      # контейнер ещё ни разу не откликнулся: статусу Clore не верим (TG 2453, 2477) — ждём весь предел от заказа
                self.molchit_s = None
                if self.prikreplen:                  # держимая уже поднималась: молчит — мертва (в карантин, не в чёрный)
                    if t - self.t_zhdem >= MERTVA_S:
                        self.prichina = self.prichina or 'mashina_mertva'
                elif t - self.t0 >= self.predel_s:
                    self.prichina = self.prichina or 'obraz_ne_zagruzilsya'                # учёт (чёрный/карантин) — `_uchest_prichinu`
            else:
                self.molchit_s = t if self.molchit_s is None else self.molchit_s
                if t - self.molchit_s >= MERTVA_S:
                    self.prichina = self.prichina or 'mashina_mertva'
        if self.gotov and t - self.hod_t >= BEZ_HODA_S:
            self.prichina = self.prichina or 'net_hoda_30_min'
        return 'running' if est else 'downloading'

    def otmetit_hod(self, vid: str, mark) -> None:
        if self.metki.get(vid) != mark:
            self.metki[vid] = mark
            self.hod_t = self.clock()

    def gw_factory(self, base: str, key: str):
        """`base` и `key` от run() — Salad; на Clore идём в свой конец туннеля и ключ Salad не передаём."""
        cls = self.gateway_cls
        if cls is None:
            import trellis_trial as TT
            cls = TT.Gateway
        return HodGateway(cls(f'http://127.0.0.1:{self.lport}', 'clore'), self)


class HodGateway:
    """Шлюз + отметка «есть ход»: фаза и докачка весов, состояние задания, принятое задание, скачанный результат."""

    def __init__(self, inner, m: CloreMashina):
        self.inner, self.m = inner, m

    def call(self, method: str, path: str, body: dict | None = None, timeout: int = 60, raw: bool = False):
        code, d = self.inner.call(method, path, body, timeout, raw)
        if 200 <= code < 300:
            if path == '/health' and isinstance(d, dict):
                self.m.otmetit_hod('health', (d.get('phase'), (d.get('progress') or {}).get('hf_gb'), d.get('warm')))
            elif path.startswith('/job/') and isinstance(d, dict):
                self.m.otmetit_hod('job', (path, d.get('status'), d.get('stage'), d.get('step')))
            elif path in ('/generate', '/run') or path.startswith(('/glb/', '/file/')):
                self.m.otmetit_hod('rezultat', (method, path, self.m.clock()))
        return code, d


# ——— то, что run() ждёт вместо migrate_groups и bench_run ———
class CloreMG:
    API = CA.API
    svoy_predel = True                                 # `kit_driver.api_retry`: ворота машин Salad не спрашивать — свои (`proverit_vorota`)

    def __init__(self, m: CloreMashina, base_mg, stop_serii=None, tarif: tuple | None = None):
        self.m, self.base, self.stop_serii, self.sozdana = m, base_mg, stop_serii, False
        if tarif:                                          # (карта профиля, тариф) — `kit_driver.gpu_class` берёт цену отсюда, а не у Salad
            karta, tier = tarif
            self.gpu_items = lambda: [{'name': karta, 'id': 'clore', 'prices': [{'priority': tier, 'price': m.cena_h}]}]

    @property
    def predel_do_running_s(self) -> float:
        """Сколько `trellis_trial` ждёт running, с: предел развёртывания этого заказа (`zagruzka_svoj` или общий, `predel_s`) + 10 мин, не меньше часа — раньше срабатывает предел заказа, а не вшитый час прогона."""
        return max(3600.0, float(self.m.predel_s) + 600.0)

    def env_from_file(self) -> None:
        self.base.env_from_file()
        os.environ.setdefault('SALAD_API_KEY', 'clore-bez-klyucha')      # run() читает переменную; на Clore она никуда не уходит

    def ghcr_auth(self):
        """Только для чтения манифеста образа здесь же; в заказ Clore не кладётся."""
        try:
            return self.base.ghcr_auth()
        except (OSError, KeyError, ValueError):
            return None

    def api(self, path: str, method: str = 'GET', body: dict | None = None):
        if path == '':
            if method == 'GET':
                return 200, {'items': []}
            self.m.telo_salad, self.sozdana = body, True
            return 201, {}
        name = path.strip('/').split('/')[0]
        if name != self.m.name or not self.sozdana:
            return 404, {}
        if method == 'POST' and path.endswith('/start'):
            why = self.stop_serii() if self.stop_serii else ''
            if why:                                    # штатный «стоп серии» действует и на Clore
                return 400, {'detail': why}
            try:
                self.m.sozdat()
            except (CA.CloreError, CloreOtkaz) as e:
                say('заказ не создан:', str(e)[:200])
                return 400, {'detail': str(e)[:200]}
            return 202, {}
        if method == 'POST' and path.endswith('/stop'):
            return (202 if self.m.snyat() else 500), {}
        if method == 'GET':
            return 200, {'current_state': {'status': self.m.status()}, 'networking': {'dns': 'clore-tunnel'}, 'replicas': 1}
        return 400, {'detail': 'Clore: такого запроса нет'}


class CloreBR:
    def __init__(self, m: CloreMashina, a):
        self.m, self.a = m, a

    def group_state(self, name: str):
        return 200, self.m.status(), {}

    def instances(self, name: str):
        bylo = self.m.prichina
        st = self.m.shag()
        if self.m.prichina and not bylo:
            self.m.say(f'!! снимаю машину: {self.m.prichina} (траты ≈{self.m.trata():.3f} долл)' + ('' if self.m.gotov or self.m.prikreplen else f'; диагностика: {self.m.diagnoz_tekst()}'))
        if self.m.prichina:
            self.a.cap = 0.0                   # run() проверяет `cost >= a.cap` сразу после этого опроса — выходит и гасит
        return 200, [] if st is None else [{'id': f'clore-{self.m.oid}', 'machine_id': f'clore-{self.m.server["id"]}', 'state': st,
                                            'diag': '' if self.m.gotov or self.m.prikreplen else self.m.diagnoz_tekst()}]      # прогресса pull у Clore нет — вместо «образ 0 %» признаки

    def stop_and_verify(self, name: str, timeout_s: int = 300) -> bool:
        return self.m.snyat()


class BezSalad:
    """Вместо `PullGuard` Salad (он пересаживает машины через API Salad): загрузку образа сторожит `CloreMashina.shag`."""

    def __init__(self, m: CloreMashina):
        self.m, self.culls = m, 0

    @property
    def verdict_kw(self) -> dict:
        return {'max_total_min': self.m.predel_s / 60.0}

    def configure(self, image_gib) -> None:
        pass

    def step(self, t: float, ins: list) -> bool:
        return False

    @property
    def give_up(self) -> str:
        return f'Clore: {self.m.prichina}' if self.m.prichina else ''


def _progon_nabora(a, m: CloreMashina, base_mg, spec, image_gib=None, **run_kw) -> int:
    """Проба общего набора (`kit_driver`: «части») на машине Clore — тот же цикл, что на Salad. Заказ снимается при любом исходе."""
    import kit_driver as KD
    prof = KD.resource_profile(spec.work_type)
    a.probe_cap = a.cap                                    # до первого задания — тот же потолок (по деньгам машину не гасим)
    a.reuse, a.tier_fallback, a.disk_guard = None, False, False      # группы, лестница тарифов и пересадка по диску — про Salad
    mg = CloreMG(m, base_mg, KD.series_stop_reason, tarif=(prof['card'], a.tier))
    run_kw = {k: v for k, v in run_kw.items() if v is not None}
    return KD._run_probe_once(a, mg, CloreBR(m, a), spec, gw_factory=m.gw_factory, sleep=m.sleep, clock=m.clock, pull_guard=lambda name: BezSalad(m),
                              ledger=lambda rec: None, **run_kw)          # деньги Clore пишет свой rashod.tsv


def zapusk(a, m: CloreMashina, base_mg, spec=None, **run_kw) -> int:
    """`spec` задан — проба общего набора; без него — `trellis_trial.run()` на машине Clore. `a` — те же аргументы, что у пробы на Salad. Заказ снимается при любом исходе, кроме «держать» (`m.derzhat`)."""
    a.max_min = BEZ_PREDELA_MIN                            # `--max-min` у `run()` — про аренду Salad; здесь каким бы ключ ни пришёл, не применяется
    import kit_driver as KD
    import trellis_trial as TT
    prof = KD.resource_profile(spec.work_type if spec else TT.WORK_TYPES.get(a.model, ''))
    if name_of(a) != m.name:
        raise CloreOtkaz(f'имя машины {m.name} ≠ имя прогона {name_of(a)}')
    bylo_card, bylo_ceny, cap = dict(TT.CARD), dict(TT.LIVE_PRICES), a.cap
    a.cap = BEZ_POTOLKA if cap > 0 else 0.0
    TT.CARD.update(class_name=prof['card'], class_id='clore')                  # карта из профиля = «своя»: за классами Salad не ходим
    a.gpu_fetch = lambda: [{'name': prof['card'], 'id': 'clore', 'prices': [{'priority': a.tier, 'price': m.cena_h}]}]
    a.card = a.gpu = a.reuse = None
    a.tier_fallback = False                                                    # лестница тарифов — про Salad
    mg = CloreMG(m, base_mg, KD.series_stop_reason)
    out = None
    try:
        if spec:
            rc = _progon_nabora(a, m, base_mg, spec, **run_kw)
        else:
            rc = TT.run(a, mg, CloreBR(m, a), gw_factory=m.gw_factory, sleep=m.sleep, clock=m.clock, pull_guard=lambda name: BezSalad(m),
                        driver_gate=lambda name, bad: KD.DriverGate(name, bad, max_culls=0), **run_kw)      # негодный драйвер — гасим, не «пересаживаем»
        out = a.out
    finally:
        if not KD.stop_until_verified(m.snyat, m.name, say, m.sleep, m.clock):
            say(f'❗ заказ {m.oid} на Clore НЕ подтверждён снятым — проверить в кабинете')
        TT.CARD.clear()
        TT.CARD.update(bylo_card)
        TT.LIVE_PRICES.clear()
        TT.LIVE_PRICES.update(bylo_ceny)
        a.cap = cap
    sp = os.path.join(out, f'summary-{m.name}.json') if out else ''
    if sp and m.t0 is not None and os.path.exists(sp):                        # деньги Clore идут с создания заказа, а не с running — в сводку настоящие
        with open(sp, encoding='utf-8') as f:
            d = json.load(f)
        d.update(ploshchadka='clore', order_id=m.oid, server=m.server['id'], cap_usd=cap, cost_usd_est=round(m.stoimost_progona(), 3),
                 stop_verified=m.snyat_ok or m.ostavlena, derzhim=m.ostavlena)
        zadaniya = d.get('jobs') or []                                        # у набора — словарь «ключ → итог», у trellis — список
        if any(j.get('status') == 'done' for j in (zadaniya.values() if isinstance(zadaniya, dict) else zadaniya)):
            m.sdelano = True
        if m.prichina:
            d['stopped_by'] = m.prichina
            rc = 1
        zapisat_json(sp, d)
    return rc


def potolok_serii_zadan(znachenie_klyucha: float | None) -> float | None:
    """Явный потолок денег серии: ключ `--potolok-serii` или среда (ставит `konveyer/run.py --potolok`). Не задан — None: пачки идут без потолка (TG 6165).
    Нечисло — исключение: молча без потолка не заказываем."""
    if znachenie_klyucha is not None:
        return znachenie_klyucha
    s = os.environ.get(SREDA_POTOLKA, '').strip()
    return float(s) if s else None


def zapusk_seriya(a, c, base_mg, obraz_gib: float, cena_max_h: float | None = None, *, mashina_kw: dict | None = None, potolok_serii: float | None = None,
                  zagruzka_max_min: float | None = None, baza: dict | None = None, parallel_zakaz: int | None = None, **run_kw) -> int:
    """Замер с заменой машины (владелец TG 5968/5970): не развернулась — снять и взять другую, пока не найдётся (владелец TG 6656; белые первыми). Потолка денег по умолчанию нет (TG 6165);
    задан явно (`potolok_serii_zadan`) — сумма по заказам серии ≥ потолка: новых не заказываем, живую машину снимаем (TG 2671, перерасход пробы 14.12).
    Замена — только пока ничего не сделано и прошлый заказ ПОДТВЕРЖДЁННО снят."""
    potolok = potolok_serii_zadan(potolok_serii)
    zagruzka_max_min = zagruzka_max_min or zagruzka_max_min_sredy()
    papka = os.path.expanduser((mashina_kw or {}).get('papka') or PAPKA)
    probovali: set = set()
    popytki: list = []
    rc = 1
    kw_m = dict(mashina_kw or {})
    if potolok is not None:
        kw_m['mashin'] = 1             # остаток у машины один на всех: вторую параллельную (и при зависшем снятии первой) под потолком не берём
    par = 1 if (potolok is not None or kw_m.get('derzhat')) else (nastrojki()['parallel_zakaz'] if parallel_zakaz is None else max(1, int(parallel_zakaz)))   # под потолком и у держимых — по одной
    while True:                            # конец — работа сделана, машин по отбору не осталось (`probovali` растёт каждый круг), потолок или отказ, не лечимый заменой
        potracheno = sum(p['usd'] for p in popytki)
        ostatok = None if potolok is None else potolok - potracheno
        if ostatok is not None and ostatok <= KOMISSIYA_USD:               # одна комиссия заказа уже не влезает
            say(f'потолок серии {potolok:g} долл. исчерпан (потрачено {potracheno:.3f}) — новую машину не заказываю')
            break
        prezhniy = None
        sosedi: list = []
        if kw_m.get('derzhat'):
            prezhniy = vzyat_derzhimuyu(papka, kw_m.get('osnova') or a.image, baza['obraz'] if baza else a.image, c, kw_m.get('clock', time.time))
        if prezhniy:
            server = prezhniy['server_karta']
        else:
            servery = vybrat_servery([s for s in c.marketplace() if s.get('id') not in probovali], par, cena_max_h, gpu=kw_m.get('karta') or None, papka=papka,
                                     obraz_gib=obraz_gib, za_min=zagruzka_max_min, vhod_min_mbit=(baza or {}).get('vhod_min_mbit'))
            if not servery:
                say(net_mashiny())
                break
            server, sosedi = servery[0], servery[1:]
            belye = CA.belyj_spisok(papka)
            say(opisanie(server, belye))
            if server['id'] in CA.karantin_spisok(papka):
                say('❗ чистых машин под отбор нет — берём из карантина:', CA.karantin_spisok(papka)[server['id']][:150])
            for s in sosedi:
                say('вместе с ней (по 3 одновременно):', opisanie(s, belye))
        probovali.add(server['id'])
        probovali.update(s['id'] for s in sosedi)
        try:
            if baza:
                kw_m.setdefault('osnova', a.image)                          # ворота и держимая — по конвейеру, а не по общему базовому образу
            m = CloreMashina(c, server, baza['obraz'] if baza else a.image, a.cap, name_of(a), prezhniy=prezhniy, predel_usd=ostatok,
                             zagruzka_max_min=zagruzka_max_min, baza=baza, obraz_gib=obraz_gib, sosedi_servery=sosedi, **kw_m)
        except CloreOtkaz as e:
            say('новую машину не беру:', str(e))
            break
        try:
            rc = zapusk(a, m, base_mg, image_gib=obraz_gib, **run_kw)
        finally:
            v_zhurnal_potolka(m.stoimost_progona())
        popytki.append({'server': m.server['id'], 'order_id': m.oid, 'usd': round(m.stoimost_progona(), 3), 'prichina': m.prichina,
                        **({'diagnoz': m.diagnoz_tekst()} if m.t0 is not None and not (m.gotov or m.prikreplen) else {}),
                        **({'sosedi': [{'server': s['server']['id'], 'order_id': s['oid'], 'usd': round(s['usd'], 3), 'prichina': s['prichina'], 'diagnoz': s.get('diagnoz', '')}
                                       for s in m.sosedi]} if m.sosedi else {})})
        nezachem = m.sdelano or (m.otpravlen and not m.snyat_ok) or not (m.prichina in ZAMENYAEM or m.otkaz_ploshchadki)
        if nezachem:
            break
        say(f'машина {server["id"]} не пошла ({m.prichina or "площадка отказала в заказе"}) — беру другую')
    a.popytki = popytki
    sp = os.path.join(a.out or '', f'summary-{name_of(a)}.json')
    if popytki and os.path.exists(sp):                                     # сводку каждая замена переписывает — конвейер должен видеть траты всех машин
        with open(sp, encoding='utf-8') as f:
            d = json.load(f)
        d.update(cost_usd_est=round(sum(p['usd'] for p in popytki), 3), popytki_clore=popytki)
        zapisat_json(sp, d)
    say('серия:', json.dumps(popytki, ensure_ascii=False))
    return rc


def v_zhurnal_potolka(usd: float) -> None:
    put = os.environ.get(SREDA_ZHURNALA_POTOLKA)
    if not put or usd <= 0:
        return
    try:
        with open(put, 'a', encoding='utf-8') as f:
            f.write(f'{usd:.3f}\n')
    except OSError as e:
        say('траты в журнал потолка не записаны:', type(e).__name__)


def vzyat_derzhimuyu(papka: str, osnova: str, obraz: str, c, clock=time.time) -> dict | None:
    """Свободная держимая машина этого конвейера с тем же образом (занята — пока свеж пульс чужого прогона). Берём под замком; `path` — её файл состояния."""
    with zamok(papka):
        zhivye = None
        for p in sorted(glob.glob(os.path.join(papka, 'zakaz-*.json'))):
            st = chitat_json(p, {})
            if not st.get('derzhat') or st.get('snyat') or not st.get('zagruzhen') or st.get('osnova') != osnova or st.get('obraz') != obraz:
                continue
            zhivye = {o.get('id') for o in c.my_orders()} if zhivye is None else zhivye
            if st.get('order_id') not in zhivye:                     # аренда кончилась или сняли в кабинете
                zapisat_json(p, {**st, 'snyat': True})
                continue
            try:
                molchit = clock() - os.path.getmtime(p + '.puls')
            except OSError:
                molchit = PULS_PROTUH_S
            if not st.get('svobodna') and molchit < PULS_PROTUH_S:
                continue
            zapisat_json(p, {**st, 'svobodna': False, 'svobodna_s': None})
            tronut(p + '.puls')
            return {**st, 'path': p}
    return None


def snyat_derzhimye(osnova: str, papka: str, klient, clock=time.time) -> int:
    """Команда `snyat <конвейер>` — ТОЛЬКО по слову директора: снять держимые машины конвейера. 0 — подтверждено (или держимых нет)."""
    rc, bylo, c = 0, 0, None
    for p in sorted(glob.glob(os.path.join(papka, 'zakaz-*.json'))):
        st = chitat_json(p, {})
        if not st.get('derzhat') or st.get('snyat') or st.get('osnova') != osnova:
            continue
        bylo += 1
        try:
            c = c or klient()
            oid = st.get('order_id') or moy_zakaz(c.my_orders(), st.get('server'), st.get('t0') or 0.0)
            err = snyat_zakaz(c, oid, 'komanda_direktora') if oid is not None else 'номера заказа нет'
            if err or any(o.get('id') == oid for o in c.my_orders()):
                say(f'❗ заказ {oid} не снят: {err or "всё ещё в my_orders"}')
                rc = 1
                continue
        except (CA.CloreError, OSError) as e:
            say('❗ снятие не подтверждено:', str(e)[:150])
            rc = 1
            continue
        zapisat_json(p, {**st, 'snyat': True})
        minut = (clock() - st['t0']) / 60
        usd = st.get('cena_h', 0.0) * minut / 60 + KOMISSIYA_USD
        say(f'держимая машина {st.get("server")} «{osnova}», заказ {oid} снята по команде: {minut:.0f} мин, ≈{usd:.3f} долл.')
        try:
            with zamok(papka), open(os.path.join(papka, RASHOD), 'a', encoding='utf-8') as f:
                f.write(f'{data_london()}\t{osnova}\t{st.get("server")}\t{oid}\t{minut:.0f}\t{usd:.3f}\tснят по команде\n')
        except OSError as e:
            say('rashod.tsv не записан:', type(e).__name__)
    if not bylo:
        say(f'держимых машин «{osnova}» нет')
    return rc


def name_of(a) -> str:
    return getattr(a, 'imya_progona', None) or f'trial-{a.model}-{a.suffix}'


# ——— из конвейера: `trial` с ключами trellis_trial.py ———
def znachenie(argv: list, klyuch: str, inache: str) -> str:
    return argv[argv.index(klyuch) + 1] if klyuch in argv[:-1] else inache


def snyat_po_imeni(name: str, papka: str, klient, clock=time.time) -> int:
    """`--stop-only`: снять всё, что числится за прогоном. 0 — подтверждено (или снимать нечего). `klient()` зовётся, только если есть что снимать."""
    rc, c = 0, None
    for p in sorted(glob.glob(os.path.join(papka, f'zakaz-{name}-*.json'))):
        st = chitat_json(p, {})
        if not st or st.get('snyat'):
            continue
        if st.get('derzhat') and st.get('zagruzhen'):               # гашение прогона держимую не трогает; драйвер этого прогона уже кончил
            zapisat_json(p, {**st, 'svobodna': True, 'svobodna_s': st.get('svobodna_s') or clock()})
            continue
        try:
            c = c or klient()
            oid = st.get('order_id') or moy_zakaz(c.my_orders(), st.get('server'), st.get('t0') or 0.0)
            if oid is None:
                if clock() - (st.get('t0') or 0.0) < BEZ_NOMERA_S:          # список мог отстать — вызывающий повторит
                    rc = 1
                    continue
            else:
                err = snyat_zakaz(c, oid, 'gashenie_progona')
                if err or any(o.get('id') == oid for o in c.my_orders()):
                    say(f'❗ заказ {oid} не снят: {err or "всё ещё в my_orders"}')
                    rc = 1
                    continue
        except (CA.CloreError, OSError) as e:
            say('❗ снятие не подтверждено:', str(e)[:150])
            rc = 1
            continue
        zapisat_json(p, {**st, 'order_id': oid, 'snyat': True})
    return rc


def trial(argv: list, *, klient=None, mashina_kw: dict | None = None, **run_kw) -> int:
    """Ключи — те же, что у `trellis_trial.py` (их разбирает и проверяет его же `main`), а перед ними свои: `--cena-max-h`, `--konvejer`, `--mashin`, `--derzhat 1`.
    Замер — `zapusk_seriya`."""
    klient = klient or (lambda: CA.Clore(CA.chitat_klyuch()))
    svoi = {'--cena-max-h': '', '--konvejer': '', '--mashin': '1', '--derzhat': '', '--potolok-serii': ''}
    while argv[:1] and argv[0] in svoi:
        svoi[argv[0]], argv = argv[1], argv[2:]
    cena_max_h = float(svoi['--cena-max-h']) if svoi['--cena-max-h'] else None       # нет ключа — из настроек, каждый выбор заново
    papka = (mashina_kw or {}).get('papka') or os.path.expanduser(PAPKA)
    if '--stop-only' in argv:                                               # гашение у trellis_trial — про группы Salad
        return snyat_po_imeni(f"trial-{znachenie(argv, '--model', 'trellis2')}-{znachenie(argv, '--suffix', '')}", papka, klient)
    import kit_driver as KD
    import trellis_trial as TT

    def zamer(a, MG, BR, image_check=None, **kw) -> int:
        if not a.image:
            say('нужен --image: образ-образец (hunyuan21) на Clore не запускаем')
            return 2
        MG.env_from_file()
        if image_check is None or image_check is KD.check_image:           # `trellis_trial.main` подаёт проверку Salad: она режет образ k6-clore (метка remlab.tolko_clore) до заказа — у Clore своя
            image_check = lambda im, au: KD.check_image(im, au, dlya='clore')  # noqa: E731
        ok, why, gib = image_check(a.image, MG.ghcr_auth())
        if not ok:
            say(why)
            return 2
        baza, gib, rc = baza_k6_clore(a.image, MG.ghcr_auth(), gib, nastrojki().get('k6_clore'))      # образ k6-clore: весов в нём нет — скачивает скрипт
        if rc:
            return rc
        derzhat = svoi['--derzhat'] == '1'
        if derzhat and not svoi['--konvejer']:
            say('--derzhat 1 только с --konvejer: по нему следующий прогон находит машину')
            return 2
        c = klient()
        if not a.apply:
            s = vybrat_server(c.marketplace(), cena_max_h, papka=papka, vhod_min_mbit=(baza or {}).get('vhod_min_mbit'))
            say('сухо: ' + (f'взяли бы: {opisanie(s, CA.belyj_spisok(os.path.expanduser(papka)))}' if s else net_mashiny()) + ', ничего не арендовано')
            return 0
        kw_m = dict(mashina_kw or {})
        kw_m.update(osnova=svoi['--konvejer'], mashin=int(svoi['--mashin']), derzhat=derzhat)
        if not kw_m.get('pub'):
            with open(os.path.expanduser(KLYUCH_SSH + '.pub'), encoding='utf-8') as f:
                kw_m['pub'] = f.read().strip()
        return zapusk_seriya(a, c, MG, gib, cena_max_h, mashina_kw=kw_m, potolok_serii=float(svoi['--potolok-serii']) if svoi['--potolok-serii'] else None,
                             image_check=image_check, baza=baza, **kw, **run_kw)

    bylo_run, bylo_argv = TT.run_auto, sys.argv
    TT.run_auto, sys.argv = zamer, ['clore_driver.py trial', *argv]
    try:
        return TT.main()
    finally:
        TT.run_auto, sys.argv = bylo_run, bylo_argv


def parts(argv: list, *, klient=None, mashina_kw: dict | None = None, **run_kw) -> int:
    """Шаг «части» на Clore: ключи — те же, что у `salad/parts/parts_trial.py` (разбирает их его же `main`). Карта — из профиля `parts_segment`, а не из
    настроек: образ частей не поддерживает RTX 5090."""
    klient = klient or (lambda: CA.Clore(CA.chitat_klyuch()))
    papka = os.path.expanduser((mashina_kw or {}).get('papka') or PAPKA)
    potolok_serii = None
    if argv[:1] == ['--potolok-serii']:                                    # свой ключ драйвера — до ключей parts_trial
        potolok_serii, argv = float(argv[1]), argv[2:]
    if '--stop-only' in argv:
        return snyat_po_imeni(f"trial-parts-{znachenie(argv, '--model', 'partllm')}-{znachenie(argv, '--suffix', '')}", papka, klient)
    import kit_driver as KD
    if os.path.join(SALAD, 'parts') not in sys.path:
        sys.path.append(os.path.join(SALAD, 'parts'))
    import parts_trial as PT

    def zamer(a, MG, BR, spec, pull_guard=None) -> int:
        MG.env_from_file()
        baza = nastrojki().get('chasti_baza') or None          # открытый образ + установка по ssh; пусто — тот же образ, что на Salad
        if baza:
            gib = float(baza['obraz_gib']) + float(baza['vesa_gib'])          # скачать машине надо и образ, и веса — по этому отбираем вход
        else:
            ok, why, gib = (run_kw.get('image_check') or KD.check_image)(a.image, MG.ghcr_auth())
            if not ok:
                say(why)
                return 2
        karta = '1x NVIDIA GeForce ' + KD.resource_profile(spec.work_type)['card'].split(' (')[0]
        c = klient()
        za_min = nastrojki()['chasti_zagruzka_max_min']
        if not a.apply:
            s = vybrat_server(c.marketplace(), gpu=karta, papka=papka, obraz_gib=gib, za_min=za_min)
            say('сухо: ' + (f'взяли бы: {opisanie(s, CA.belyj_spisok(papka))}' if s else net_mashiny()) + ', ничего не арендовано')
            return 0
        kw_m = dict(mashina_kw or {})
        kw_m['karta'] = karta
        if not kw_m.get('pub'):
            with open(os.path.expanduser(KLYUCH_SSH + '.pub'), encoding='utf-8') as f:
                kw_m['pub'] = f.read().strip()
        a.imya_progona = f'{spec.prefix}-{a.suffix}'
        return zapusk_seriya(a, c, MG, gib, mashina_kw=kw_m, potolok_serii=potolok_serii, zagruzka_max_min=za_min, baza=baza, spec=spec, **run_kw)

    return PT.main(argv, probe=zamer)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['parts']:
        return parts(argv[1:])
    if len(argv) == 2 and argv[0] == 'storozh':
        return storozh(argv[1], CA.Clore(CA.chitat_klyuch()))
    if argv[:1] == ['trial']:
        return trial(argv[1:])
    if len(argv) == 2 and argv[0] == 'snyat':
        return snyat_derzhimye(argv[1], os.path.expanduser(PAPKA), lambda: CA.Clore(CA.chitat_klyuch()))
    if argv == ['prostoj']:
        return snyat_prostaivayushchie(os.path.expanduser(PAPKA), lambda: CA.Clore(CA.chitat_klyuch()))
    if argv in (['perenos', '--proba'], ['perenos', '--zapisat']):          # без ключа режима не пишем
        return perenos(PAPKA, argv[1] == '--zapisat')
    print('запуск: clore_driver.py trial <ключи trellis_trial.py> | parts <ключи parts_trial.py> | storozh <файл состояния> | snyat <конвейер> | prostoj | perenos --proba|--zapisat', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
