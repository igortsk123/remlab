#!/usr/bin/env python3
"""ПРАВИЛА ГОНКИ Salad/Clore, АРЕНДЫ И ЗАХВАТА ЗАДАНИЙ (план render-salad-clore-01, часть 1; директор 14.12).

Только чистые функции: без сети, дисков и часов — всё приходит аргументами, числа — `rules/salad-groups.json:render_machine.clore`.
Деньги тратит тот, кто исполняет действия; выключатель `enabled` по умолчанию выкл.

`lease(state, obs, rules, now)` → (новое состояние, действия):
  ('order', tag)                  заказать машину на Clore (гонка с Salad)
  ('stop_salad', причина)         Clore готов первым — Salad гасим
  ('cancel', tag, причина, учёт)  снять заказ Clore; `учёт` — строка для render-orders.jsonl
  ('say', текст)                  почему не заказали
`assign(jobs, live, now, wake_max_s)` → {номер задания: кому его теперь отдать}. Решает только DEV — двух хозяев у задания нет; исполнитель отдаёт
Clore файлом `job-clore.json` (запечённый воркер Salad его не видит), а переезд — это отмена и новое задание с новым номером.
"""
import copy

OFF = {'enabled': False}
# чьё задание: Salad берёт `job.json`; воркер на Clore запускается с `JOB_FILE` и видит только свой файл — двух хозяев у задания нет
JOB_FILES = {'salad': 'job.json', 'clore': 'job-clore.json'}


def live(state: dict, rules: dict, now: float, stale_s: float) -> dict | None:
    """Запись заказа Clore, чья машина готова СЕЙЧАС (была готова, отметка не протухла, аренда не кончилась), или None; выключено — None."""
    if rules.get('enabled') is not True:
        return None
    for o in (state or {}).get('orders') or []:
        if o.get('ready_at') and now - o.get('seen_at', o['ready_at']) <= stale_s and now < o['ordered_at'] + rules['rental_hours'] * 3600:
            return o
    return None


def booting(state: dict, rules: dict) -> dict | None:
    """Заказанная и ещё не готовая машина Clore (её стоит дождаться) или None."""
    if rules.get('enabled') is not True:
        return None
    return next((o for o in (state or {}).get('orders') or [] if not o.get('ready_at')), None)


def cost_usd(rules: dict, minutes: float, price_h: float) -> float:
    """Минуты по цене карты плюс разовая плата Clore за заказ, проживший дольше `fee_after_min`."""
    return round(minutes * price_h / 60 + (rules['fee_usd'] if minutes > rules['fee_after_min'] else 0), 4)


def _cancel(acts: list, order: dict, why: str, rules: dict, now: float) -> None:
    minutes = (now - order['ordered_at']) / 60
    price = order.get('price_h') or rules['price_max_h']
    ready = order.get('ready_at')
    acts.append(('cancel', order['tag'], why, {'t': now, 'platform': 'clore', 'tag': order['tag'], 'why': why, 'minutes': round(minutes, 1),
                                               'ready_s': round(ready - order['ordered_at']) if ready else None,
                                               'usd': cost_usd(rules, minutes, price)}))


def lease(state: dict, obs: dict, rules: dict, now: float) -> tuple[dict, list]:
    """state: {'seq': int, 'orders': [{'tag', 'ordered_at', 'ready_at', 'lease_until', 'price_h'?}]}.
    obs: {'waiting': есть несданный заказ человека, 'busy': Clore сейчас считает, 'last_order_at': время последнего заказа человека,
    'salad_ready': bool, 'ready': [tag заказов Clore со свежей готовностью], 'wallet_usd': float|None, 'spent_hour_usd', 'spent_day_usd'}."""
    s = copy.deepcopy(state or {})
    s.setdefault('seq', 0)
    orders, acts = s.pop('orders', []), []
    enabled = rules.get('enabled') is True
    if not enabled or obs['spent_day_usd'] >= rules['day_cap_usd']:
        for o in orders:
            _cancel(acts, o, 'disabled' if not enabled else 'cap_day', rules, now)
        return {**s, 'orders': []}, acts

    rental, recent = rules['rental_hours'] * 3600, now - (obs.get('last_order_at') or 0) <= rules['extend_window_min'] * 60
    keep = []
    for o in orders:
        if not o.get('ready_at'):
            if obs['salad_ready']:
                _cancel(acts, o, 'race_lost', rules, now)
                continue
            if o['tag'] in obs['ready']:
                o.update(ready_at=now, lease_until=now + rules['lease_min'] * 60)
                acts.append(('stop_salad', 'race_lost'))
                for old in [k for k in keep if k.get('ready_at')]:             # замена готова — прежнюю машину снимаем
                    _cancel(acts, old, 'replaced', rules, now)
                    keep.remove(old)
            elif now - o['ordered_at'] >= rules['boot_max_min'] * 60:
                _cancel(acts, o, 'boot_timeout', rules, now)
                continue
        elif now >= o['ordered_at'] + rental:                                  # Clore закроет заказ сам — дальше предела не продлеваем
            _cancel(acts, o, 'rental_end', rules, now)
            continue
        elif now >= o['lease_until']:
            extra = rules['extend_min'] * (o.get('price_h') or rules['price_max_h']) / 60
            if not (obs['busy'] or recent):
                _cancel(acts, o, 'idle', rules, now)
                continue
            if not obs['busy'] and obs['spent_hour_usd'] + extra > rules['hour_cap_usd']:
                _cancel(acts, o, 'cap_hour', rules, now)
                continue
            o['lease_until'] = min(now + rules['extend_min'] * 60, o['ordered_at'] + rental)
        keep.append(o)

    booting = any(not o.get('ready_at') for o in keep)
    fresh_enough = any(o.get('ready_at') and now < o['ordered_at'] + rental - rules['replace_before_min'] * 60 for o in keep)
    ending = any(o.get('ready_at') for o in keep) and not fresh_enough      # машина есть, но ей скоро конец
    wanted = obs['waiting'] or (ending and recent)
    if wanted and not booting and not fresh_enough and (ending or not obs['salad_ready']):
        need = cost_usd(rules, rules['lease_min'], rules['price_max_h'])
        wallet = obs.get('wallet_usd')
        if wallet is None or wallet < rules['min_wallet_usd']:
            acts.append(('say', 'Clore не заказываем: кошелёк ниже порога или неизвестен'))
        elif obs['spent_hour_usd'] + need > rules['hour_cap_usd']:
            acts.append(('say', 'Clore не заказываем: потолок в час'))
        elif obs['spent_day_usd'] + need > rules['day_cap_usd']:
            acts.append(('say', 'Clore не заказываем: потолок в день'))
        else:
            s['seq'] += 1
            tag = f"render-{int(now)}-{s['seq']}"
            keep.append({'tag': tag, 'ordered_at': now, 'ready_at': None, 'lease_until': None})
            acts.append(('order', tag))
    return {**s, 'orders': keep}, acts


def assign(jobs: dict, live: list, now: float, wake_max_s: float) -> dict:
    """jobs: {номер: {'machine': None|'salad'|'clore'|'cpu', 'done': bool, 'since': когда заказ принят}}; live — готовые площадки, победитель первым.
    Возвращает только изменения. Площадку сняли, а результата нет — задание уходит живой; никого нет дольше `wake_max_s` — на наш CPU."""
    out = {}
    for jid, j in jobs.items():
        cur = j.get('machine')
        if j.get('done') or cur == 'cpu' or cur in live:
            continue
        new = live[0] if live else ('cpu' if now - j['since'] >= wake_max_s else None)
        if new != cur:
            out[jid] = new
    return out
