#!/usr/bin/env python3
"""ЕДИНЫЙ КОНТРОЛЬ ПЛАТНЫХ ВЫЗОВОВ конвейера товаров (Z184, направление №7; ответ Astra 28.12: «единое разрешение на все платные дороги не доказано»).

Одно решение перед КАЖДОЙ платной отправкой: `check(step, план_usd, key=…)` → разрешено или отказ с причиной. Порядок проверок:
  0. `stop_all`      — в `rules/paid-steps.json` ключ `stop_all` не `false` (Z512): ОБЩИЙ рубильник всех платных каналов. Его же читают через `stop_all()` ворота Salad
                      (`salad_ceiling.admit`), заказ Clore (`Clore.call create_order`) и создание пода RunPod: включили — ни одной новой платной машины и запроса. Выключен по умолчанию.
  1. `kill_switch`   — есть файл `openai.off` (тот же, что смотрит `refresh_daily.sh`): ничего платного.
  2. `step_unknown` / `step_not_allowed` — шаг не внесён в `rules/paid-steps.json` или в нём `allowed=false`: БЕЗ РАЗРЕШЕНИЯ — 0 платных запросов.
     Новый платный шаг сначала вносится в реестр (код + слово владельца в `owner_word`), потом работает.
  3. `duplicate_send` — тот же `key` уже отправляли сегодня (повторная отправка той же партии после обрыва не платится дважды).
  4. `daily_cap`    — потрачено сегодня + партия > дневного лимита (`openai_prices.json: daily_cap_usd`, владелец 17.08: не более 5 долл. на все модели).
  5. `step_cap`     — потрачено шагом сегодня + партия > `cap_usd_day` шага (если задан).

Решает чистая `decide` (без файлов и сети — на ней тесты); `check` читает реестр, журнал расхода и журнал отправок. Вызывает её `openai_budget.allow` —
то место, через которое уже идут все платные шаги конвейера товаров (`enrich`, `style_score`, `judge`, `pack_qty`, `orient`, `bedroom_*`, `improve_probe`, …).
Каналы со своими воротами остаются со своими (Salad — `salad/salad_ceiling.py` и `money_guard.py`; Clore — свой драйвер): здесь они записаны в реестре как `own_gate`,
а тест `test_paid_control.py` не даёт появиться новому платному вызову без ворот или записи в реестре.

Платных запросов эта проверка не делает и не разрешает сама: она только отказывает.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import env_keys  # noqa: E402

RULES = os.path.join(HERE, 'rules', 'paid-steps.json')
KILL_FILE = env_keys.shared('openai.off', HERE)
SENT_LOG = env_keys.shared('paid-sent.jsonl', HERE)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str          # ok | stop_all | kill_switch | step_unknown | step_not_allowed | duplicate_send | daily_cap | step_cap
    detail: str = ''


def step_of(note: str = '', step: str | None = None) -> str:
    """Шаг — явный `step`, иначе первое слово примечания вызова (`'style_score …'` → `style_score`): так зовут шаги все нынешние вызывающие."""
    if step:
        return step
    w = (note or '').strip().split(' ')[0]
    return w


def decide(step: str, plan_usd: float, *, rules: dict, kill: bool = False, spent_today: float = 0.0, daily_cap: float = 5.0,
           step_spent_today: float = 0.0, key: str | None = None, sent_keys=frozenset()) -> Decision:
    """Чистое решение. Порядок проверок — в докстринге модуля; первая сработавшая и есть причина отказа."""
    if rules.get('stop_all', False) is not False:                          # любое значение, кроме false (true, «да», 1), — стоп; ключа нет — не стоп
        return Decision(False, 'stop_all', 'общий рубильник rules/paid-steps.json: stop_all — платное выключено на всех каналах')
    if kill:
        return Decision(False, 'kill_switch', 'файл openai.off: платные шаги выключены')
    reg = (rules.get('steps') or {}).get(step)
    if reg is None:
        return Decision(False, 'step_unknown', f'шаг «{step}» не внесён в rules/paid-steps.json — без разрешения платного нет')
    if not reg.get('allowed'):
        return Decision(False, 'step_not_allowed', f'шаг «{step}» в реестре с allowed=false ({reg.get("owner_word") or "слова владельца нет"})')
    if key is not None and key in sent_keys:
        return Decision(False, 'duplicate_send', f'партия {key} уже отправлялась сегодня')
    if spent_today + plan_usd > daily_cap:
        return Decision(False, 'daily_cap', f'потрачено {spent_today:.2f} + партия {plan_usd:.2f} > дневной лимит {daily_cap:.2f}')
    cap = reg.get('cap_usd_day')
    if cap is not None and step_spent_today + plan_usd > float(cap):
        return Decision(False, 'step_cap', f'шаг «{step}»: {step_spent_today:.2f} + {plan_usd:.2f} > {float(cap):.2f} в день')
    return Decision(True, 'ok')


def load_rules(path: str | None = None) -> dict:
    try:
        return json.load(open(path or RULES, encoding='utf-8'))
    except Exception:  # noqa: BLE001 — нет или сломан реестр: пустой реестр = ни один шаг не разрешён (отказ, а не «можно всё»)
        return {'steps': {}}


def stop_all(path: str | None = None) -> str:
    """Общий рубильник для каналов со своими воротами (Salad, Clore, RunPod): причина отказа или '' (можно). Не читается реестр или в нём `stop_all` не `false` — стоп (деньги: «не знаю» = отказ);
    ключа нет — не стоп (старая копия реестра). Платного не делает и не разрешает сама."""
    try:
        v = json.load(open(path or RULES, encoding='utf-8')).get('stop_all', False)
    except Exception as e:  # noqa: BLE001
        return f'общий рубильник платного: реестр rules/paid-steps.json не прочитан ({type(e).__name__}) — стоп'
    return '' if v is False else 'общий рубильник платного (rules/paid-steps.json: stop_all) включён — новых платных машин и запросов нет'


def sent_today(path: str | None = None) -> set[str]:
    path = path or SENT_LOG
    today = time.strftime('%Y-%m-%d')
    out: set[str] = set()
    if os.path.exists(path):
        for ln in open(path, encoding='utf-8'):
            try:
                r = json.loads(ln)
            except Exception:  # noqa: BLE001
                continue
            if r.get('ts', '')[:10] == today and r.get('key'):
                out.discard(r['key']) if r.get('forget') else out.add(r['key'])
    return out


def mark_sent(key: str | None, step: str, usd: float, path: str | None = None) -> None:
    """Партия ушла (или вот-вот уйдёт): повторная с тем же ключом сегодня откажет."""
    if not key:
        return
    with open(path or SENT_LOG, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'ts': time.strftime('%Y-%m-%d %H:%M'), 'key': key, 'step': step, 'usd': round(usd, 6)}, ensure_ascii=False) + '\n')


def partiya_key(step: str, model: str, ids, extra: str = '', rules: dict | None = None) -> str | None:
    """Z475: ключ партии = шаг:sha256(шаг|модель|extra|отсортированные id входа)[:16]. Рубильник `duplicate_key.enabled` в paid-steps.json ВЫКЛ или шага нет в его `steps` —
    None (ключ не передаётся, поведение как было). Тот же вход сегодня второй раз не пройдёт (`duplicate_send`)."""
    cfg = (rules if rules is not None else load_rules()).get('duplicate_key') or {}
    if not cfg.get('enabled') or step not in (cfg.get('steps') or ()):
        return None
    blob = '|'.join([step, model, extra, *sorted(str(i) for i in ids)])
    return f'{step}:{hashlib.sha256(blob.encode()).hexdigest()[:16]}'


def forget(key: str | None, path: str | None = None) -> None:
    """Партия оборвалась ДО первого платного запроса (ключ записан при разрешении): снять ключ, повтор сегодня пройдёт. Журнал только дописывается (строка `forget`)."""
    if key:
        with open(path or SENT_LOG, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'ts': time.strftime('%Y-%m-%d %H:%M'), 'key': key, 'forget': True}, ensure_ascii=False) + '\n')


def check(step: str, plan_usd: float, *, key: str | None = None, spent_today: float = 0.0, daily_cap: float = 5.0,
          step_spent_today: float = 0.0, rules_path: str | None = None, kill_path: str | None = None, sent_path: str | None = None,
          record: bool = True) -> Decision:
    """`decide` с файлами: реестр, `openai.off`, журнал отправок. Разрешено и есть `key` — ключ записывается (повтор сегодня откажет)."""
    d = decide(step, plan_usd, rules=load_rules(rules_path), kill=os.path.exists(kill_path or KILL_FILE), spent_today=spent_today, daily_cap=daily_cap,
               step_spent_today=step_spent_today, key=key, sent_keys=sent_today(sent_path) if key else frozenset())
    if d.allowed and record:
        mark_sent(key, step, plan_usd, sent_path)
    return d


if __name__ == '__main__':
    r = load_rules()
    print('реестр платных шагов (rules/paid-steps.json):')
    for k, v in sorted((r.get('steps') or {}).items()):
        print(f"  {k:<16} allowed={v.get('allowed')} cap_usd_day={v.get('cap_usd_day')} {v.get('kind', '')}")
    print('kill-switch openai.off:', 'ЕСТЬ — платное выключено' if os.path.exists(KILL_FILE) else 'нет')
