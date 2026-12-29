#!/usr/bin/env python3
"""Вызывальщик чтения, контракт «прочитай лист» (Z195-Э1, план vyzyvalshchik-01, владелец TG 540).

ОДНО место, где решается: читать лист по подписке, ждать свободную учётку или идти на API Vercel. Сроки — по режиму задания, а не по настроению воркера:
  online и человек /try — ждёт свободную подписку 1 мин, ещё 1 мин, потом API;
  queue (партнёр «за сутки») — только подписки до 23-го часа; с 23-го часа ОДНА попытка по API; с 24 ч — отказ с возвратом (его делает сервер);
  «дом не отвечает» — онлайн/человек сразу на API; queue — по своему правилу (до 23 ч API не платим, подписок без дома нет — ждёт).
Потолок «не больше 2 переходов на API на задание» (rules/api-opus.json, `perehodov_na_zadanie`) действует на ВСЕ переходы; у queue — один переход.
Ответ API Vercel 429 — лимит шлюза, а не подписки: сюда не относится (`api_opus`, `try_etazhi.prichina_ozhidaniya`).

Функция чистая: время и число переходов приходят параметрами, ни сети, ни журналов, ни денег. Режим и время приёма задания воркер получает от сервера (`vyzov` в ответе claim,
`lib/trial/vyzyvalshchik.ts`) и кладёт в окружение чтения: TRIAL_JOB_SPEED, TRIAL_JOB_CREATED, TRIAL_JOB_STARTED (секунды Unix по часам воркера, пересчитаны от возраста без сдвига часов).
Нет TRIAL_JOB_SPEED (воркер без API партнёров, старый путь) — как было: нет учётки → сразу API.

Решение: {'put': 'podpiska' | 'api' | 'zhdat' | 'otkaz', 'kod': 'srok' | 'potolok' (у otkaz), 'zhdat_s': сколько ждать до следующей проверки | None, 'prichina': текст}.
  podpiska — учётка есть, читать по подписке;  api — идти на API (платно);  zhdat — учётки нет, API нельзя ещё: вернуть задание в очередь на zhdat_s секунд;
  otkaz — API нельзя совсем (потолок переходов, срок задания вышел): честный отказ.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES = HERE / 'rules' / 'vyzyvalshchik.json'

ONLINE, QUEUE = 'online', 'queue'


def rules() -> dict:
    """Сроки — rules/vyzyvalshchik.json; потолок переходов на задание — единственное место `rules/api-opus.json` (`perehodov_na_zadanie`), здесь не дублируется."""
    r = json.loads(RULES.read_text(encoding='utf-8'))
    r.setdefault('perehodov_na_zadanie', json.loads((HERE / 'rules' / 'api-opus.json').read_text(encoding='utf-8')).get('perehodov_na_zadanie', 2))
    return r


def rezhim(speed) -> str:
    """queue — только режим «за сутки»; всё прочее (online, человек /try, пусто) — online: пока API партнёров выключен, у задания режима нет, и оно ведёт себя как человек."""
    return QUEUE if str(speed or '').strip().lower() == QUEUE else ONLINE


def _chislo(v) -> float | None:
    try:
        return None if v is None or v == '' else float(v)
    except (TypeError, ValueError):
        return None


def zadanie_iz_okruzheniya(env=os.environ) -> dict | None:
    """Режим и время приёма задания из окружения чтения. None — воркер их не передал (старый путь: нет учётки → сразу API)."""
    speed = env.get('TRIAL_JOB_SPEED')
    if speed is None or str(speed).strip() == '':
        return None
    return {'partner_speed': speed, 'created_at': _chislo(env.get('TRIAL_JOB_CREATED')), 'started_at': _chislo(env.get('TRIAL_JOB_STARTED'))}


def okruzhenie(vyzov, now: float | None = None) -> dict:
    """Окружение чтения из блока `vyzov` ответа claim (сервер, `lib/trial/vyzyvalshchik.ts`): режим задания и время приёма по часам воркера (сервер присылает ВОЗРАСТ в секундах,
    а не время: сдвиг часов воркера срок не ломает). Блока нет (API партнёров выключен — ответ как на origin/main) — пусто: чтение идёт по-старому."""
    if not isinstance(vyzov, dict) or not str(vyzov.get('speed') or '').strip():
        return {}
    now = time.time() if now is None else now
    out = {'TRIAL_JOB_SPEED': str(vyzov['speed'])}
    age = _chislo(vyzov.get('ageSec'))
    if age is not None:
        out['TRIAL_JOB_CREATED'] = '%.1f' % (now - age)
    st = _chislo(vyzov.get('startedAgoSec'))
    if st is not None:
        out['TRIAL_JOB_STARTED'] = '%.1f' % (now - st)
    return out


def reshit(job: dict, net_uchetki: bool, now: float | None = None, perehodov: int = 0, dom_molchit: bool = False, cfg: dict | None = None,
           faza: str | None = None, fazy: tuple = ()) -> dict:
    """Решение по одному чтению листа. job: partner_speed (online|queue|человек/пусто), created_at (секунды Unix; нет — возраст неизвестен, считается 0),
    started_at (не меняет срок — начатое определяет приоритет очереди на сервере; здесь нужно только для журнала).
    perehodov — сколько переходов на API у задания уже есть (все, потолок `perehodov_na_zadanie`); faza и fazy — текущая фаза и фазы, где переход уже был:
    у queue на одну фазу одна попытка по API (фаз две — таблица комнат и сборка, потолок 2 их покрывает)."""
    cfg = cfg or rules()
    now = time.time() if now is None else now
    mode = rezhim(job.get('partner_speed'))
    created = _chislo(job.get('created_at'))
    age = max(0.0, now - created) if created is not None else 0.0
    online_s = float(cfg['online_do_api_s'])                 # 1 мин + 1 мин
    q_api_s, q_otkaz_s = float(cfg['queue_api_s']), float(cfg['queue_otkaz_s'])
    cap = int(cfg.get('perehodov_na_zadanie', 2))
    if mode == QUEUE and age >= q_otkaz_s:
        return {'put': 'otkaz', 'kod': 'srok', 'zhdat_s': None, 'prichina': 'queue: прошло %d ч — отказ с возвратом (решает сервер)' % int(q_otkaz_s // 3600)}
    if not net_uchetki:
        return {'put': 'podpiska', 'zhdat_s': None, 'prichina': 'есть свободная учётка'}
    # учётки нет: можно ли платить?
    if mode == QUEUE:
        if (faza in fazy) if faza else perehodov >= 1:       # одна принудительная попытка на фазу уже была: дальше подписка до срока 24 ч
            return {'put': 'zhdat', 'zhdat_s': _cherez(cfg, mode, age, 1), 'prichina': 'queue: единственная попытка по API на эту фазу уже использована'}
        if age < q_api_s:
            return {'put': 'zhdat', 'zhdat_s': _cherez(cfg, mode, age, 0), 'prichina': 'queue: до 23-го часа только подписка (прошло %d мин)' % int(age // 60)}
    else:
        if not dom_molchit and age < online_s:
            return {'put': 'zhdat', 'zhdat_s': _cherez(cfg, mode, age, perehodov), 'prichina': 'online: ждём свободную учётку, прошло %d с из %d' % (int(age), int(online_s))}
    if perehodov >= cap:
        return {'put': 'otkaz', 'kod': 'potolok', 'zhdat_s': None, 'prichina': 'потолок: на это задание уже %d перехода(ов) на API, дальше не платим (потолок %d)' % (perehodov, cap)}
    if mode == QUEUE:
        why = 'queue: 23-й час — единственная попытка по API'
    else:
        why = 'дом не отвечает — сразу API' if dom_molchit else 'online: ждали %d с — учётки нет' % int(age)
    return {'put': 'api', 'zhdat_s': None, 'prichina': why}


def _cherez(cfg: dict, mode: str, age: float, perehodov: int) -> int:
    """Через сколько секунд проверить снова: не позже следующей границы срока (2 мин у online; 23 ч и 24 ч у queue) и не реже `povtor_zhdat_s` (минута), без нуля."""
    step = int(cfg['povtor_zhdat_s'])                       # online: 60 с; queue: «повтор» 30 мин (в сервере то же число)
    if mode == QUEUE:
        step = int(cfg['queue_povtor_s'])
        granicy = [float(cfg['queue_otkaz_s'])] + ([float(cfg['queue_api_s'])] if perehodov < 1 else [])
    else:
        granicy = [float(cfg['online_do_api_s'])]
    levye = [g - age for g in granicy if g > age]
    return max(1, int(min([step] + levye) + 0.999))


def povtor_s(env=os.environ, now: float | None = None, default: int = 1800) -> int:
    """Через сколько секунд вернуть ждущее задание в очередь (для `waiting_capacity`). Нет данных задания — как было (default)."""
    job = zadanie_iz_okruzheniya(env)
    if job is None:
        return default
    try:
        import api_opus
        n = api_opus.perehodov_zadaniya(env.get('TRIAL_OPUS_ZADANIE') or '', env) if env.get('TRIAL_OPUS_ZADANIE') else 0
    except Exception:  # noqa: BLE001
        n = 0
    cfg = rules()
    t = time.time() if now is None else now
    created = job.get('created_at')
    age = max(0.0, t - created) if created is not None else 0.0
    return _cherez(cfg, rezhim(job['partner_speed']), age, n)
