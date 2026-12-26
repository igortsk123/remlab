#!/usr/bin/env python3
"""ПРАВИЛА ГОНКИ Salad/Clore, АРЕНДЫ И ЗАХВАТА ЗАДАНИЙ (план render-salad-clore-01, часть 1; директор 14.12).

Только чистые функции: без сети, дисков и часов — всё приходит аргументами, числа — `rules/salad-groups.json:render_machine.clore`.
Деньги тратит тот, кто исполняет действия; выключатель `enabled` по умолчанию выкл.

`lease(state, obs, rules, now)` → (новое состояние, действия):
  ('order', tag)                  заказать машину на Clore (гонка с Salad)
  ('stop_salad', причина)         Clore готов первым — Salad гасим
  ('cancel', tag, причина, учёт)  снять заказ Clore; `учёт` — строка для render-orders.jsonl
  ('extend', tag, часов, было)    продлить идущий заказ до `часов` (set_order_auto_renew, без перезапуска машины)
  ('say', текст)                  почему не заказали
Гонка: обе площадки поднимаем сразу; победитель — кто раньше готов (`winner_of`), решается один раз и держится в `state['race']`, проигравшего гасим.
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
        if o.get('ready_at') and now - o.get('seen_at', o['ready_at']) <= stale_s and now < o['ordered_at'] + paid_s(o, rules):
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


def paid_s(order: dict, rules: dict) -> float:
    """Сколько секунд заказа Clore оплачено/разрешено сейчас (`rental_hours` при заказе, потом растёт продлением `extend`)."""
    return float(order.get('paid_h') or rules['rental_hours']) * 3600


def _hold_until(rules: dict, obs: dict) -> float | None:
    """Желаемый конец аренды «последний заказ человека + lease_after_order_min» (TG 5724); None — правило выключено или заказов не было."""
    hold = rules.get('lease_after_order_min')
    last = obs.get('last_order_at') or 0
    return last + hold * 60 if hold and last else None


def _cancel(acts: list, order: dict, why: str, rules: dict, now: float) -> None:
    minutes = (now - order['ordered_at']) / 60
    price = order.get('price_h') or rules['price_max_h']
    ready = order.get('ready_at')
    acts.append(('cancel', order['tag'], why, {'t': now, 'platform': 'clore', 'tag': order['tag'], 'why': why, 'minutes': round(minutes, 1),
                                               'ready_s': round(ready - order['ordered_at']) if ready else None,
                                               'usd': cost_usd(rules, minutes, price)}))


def winner_of(cands: list, tie_s: float = 60.0) -> str | None:
    """Победитель гонки из [{'who': 'salad'|tag, 'seen': когда впервые увидели готовой, 'mark': время отметки готовности на приёмнике}]: раньше увиденный;
    если увидели в одну минуту (отметка раз в минуту) — у кого раньше отметка. Порядок проверки площадок не значит ничего (Codex 26.12)."""
    if not cands:
        return None
    first = min(c['seen'] for c in cands)
    near = [c for c in cands if c['seen'] - first < tie_s]
    return min(near, key=lambda c: (c.get('mark') or c['seen'], c['seen']))['who']


def lease(state: dict, obs: dict, rules: dict, now: float) -> tuple[dict, list]:
    """state: {'seq', 'orders': [{'tag', 'ordered_at', 'ready_at', 'lease_until', 'price_h'?, 'paid_h'?}], 'race': {'winner', 'at'}, 'fails': int}.
    obs: {'waiting': есть несданный заказ человека, 'busy': Clore сейчас считает, 'last_order_at': время последнего заказа человека,
    'salad_ready': bool, 'salad_seen'/'salad_mark': когда Salad впервые увидели готовым / его отметка, 'ready': [tag заказов Clore со свежей готовностью],
    'marks': {tag: время отметки}, 'stuck': число неснятых заказов, 'wallet_usd': float|None, 'spent_hour_usd', 'spent_day_usd'}."""
    s = copy.deepcopy(state or {})
    s.setdefault('seq', 0)
    orders, acts, race = s.pop('orders', []), [], s.pop('race', None)
    enabled = rules.get('enabled') is True
    if not enabled or obs['spent_day_usd'] >= rules['day_cap_usd']:
        for o in orders:
            _cancel(acts, o, 'disabled' if not enabled else 'cap_day', rules, now)
        return {**s, 'orders': []}, acts
    if not obs['waiting']:
        s['fails'] = 0                                                         # новая волна ожидания — попытки считаем заново
        s.pop('refused', None)

    # победитель гонки решается ОДИН раз (по времени готовности) и держится, пока он жив
    tags = {o['tag']: o for o in orders}
    ready_tags = set(obs['ready']) | {o['tag'] for o in orders if o.get('ready_at')}
    if race and not ((race['winner'] == 'salad' and obs['salad_ready']) or race['winner'] in ready_tags):
        race = None
    if race is None:
        cands = [{'who': 'salad', 'seen': obs.get('salad_seen') or now, 'mark': obs.get('salad_mark')}] if obs['salad_ready'] else []
        live_now = [t for t in ready_tags if t in tags and tags[t].get('ready_at')]
        # готовый заказ Clore, когда живой уже есть, — это ЗАМЕНА (старая машина кончается), а не участник гонки
        cands += [{'who': t, 'seen': tags[t].get('ready_at') or now, 'mark': (obs.get('marks') or {}).get(t)} for t in (live_now or ready_tags) if t in tags]
        who = winner_of(cands)
        race = {'winner': who, 'at': now} if who else None
    recent = now - (obs.get('last_order_at') or 0) <= rules['extend_window_min'] * 60
    keep = []
    for o in orders:
        paid = paid_s(o, rules)
        if not o.get('ready_at'):
            if race and race['winner'] != o['tag'] and not (race['winner'] in tags and tags[race['winner']].get('ready_at')):
                _cancel(acts, o, 'race_lost', rules, now)             # (победил живой Clore — поднимающийся рядом это его замена, ему не мешаем)
                continue
            if o['tag'] in obs['ready']:
                o.update(ready_at=now, lease_until=min(_hold_until(rules, obs) or now + rules['lease_min'] * 60, o['ordered_at'] + paid))
                acts.append(('stop_salad', 'race_lost'))                       # Salad мог ещё только поднимать ноду — желаемое «выкл» в любом случае
                for old in [k for k in keep if k.get('ready_at')]:             # замена готова — прежнюю машину снимаем
                    _cancel(acts, old, 'replaced', rules, now)
                    keep.remove(old)
            elif not obs['waiting'] and not (recent and any(k.get('ready_at') for k in orders)):
                _cancel(acts, o, 'no_waiter', rules, now)                      # ждать нечего: заказ человека кончился — поднимающуюся машину снимаем сразу
                continue
            elif now - o['ordered_at'] >= rules['boot_max_min'] * 60:
                _cancel(acts, o, 'boot_timeout', rules, now)
                s['fails'] = s.get('fails', 0) + 1
                continue
        elif now >= o['ordered_at'] + paid:                                    # Clore закроет заказ сам — дальше оплаченного не держим
            _cancel(acts, o, 'rental_end', rules, now)
            continue
        elif rules.get('lease_after_order_min'):
            # TG 5724: конец = ПОСЛЕДНИЙ заказ человека + час; каждый новый заказ сдвигает его, продлевая тот же заказ Clore без перезапуска машины (`extend`);
            # час без заказов — гасим. Идущий кадр не обрываем: конец сдвигается на `extend_min`, но не дальше оплаченного (директор, ❓37).
            want = _hold_until(rules, obs) or 0
            if want > o['lease_until']:
                need_h = max(1, -(-int(want - o['ordered_at']) // 3600))
                if need_h * 3600 > paid and need_h <= rules['max_rental_h']:
                    extra = (need_h - paid / 3600) * (o.get('price_h') or rules['price_max_h'])
                    if obs['spent_hour_usd'] + extra > rules['hour_cap_usd']:
                        acts.append(('say', 'Clore: продлевать нельзя — потолок в час'))
                    else:
                        acts.append(('extend', o['tag'], need_h, paid / 3600))
                        o['paid_h'], paid = need_h, need_h * 3600
                o['lease_until'] = min(want, o['ordered_at'] + paid)
            if now >= o['lease_until']:
                if not obs['busy']:
                    _cancel(acts, o, 'idle', rules, now)
                    continue
                o['lease_until'] = min(now + rules['extend_min'] * 60, o['ordered_at'] + paid)
        elif now >= o['lease_until']:
            extra = rules['extend_min'] * (o.get('price_h') or rules['price_max_h']) / 60
            if not (obs['busy'] or recent):
                _cancel(acts, o, 'idle', rules, now)
                continue
            if not obs['busy'] and obs['spent_hour_usd'] + extra > rules['hour_cap_usd']:
                _cancel(acts, o, 'cap_hour', rules, now)
                continue
            o['lease_until'] = min(now + rules['extend_min'] * 60, o['ordered_at'] + paid)
        keep.append(o)

    if race and race['winner'] != 'salad' and obs['salad_ready'] and not any(a[0] == 'stop_salad' for a in acts):
        acts.append(('stop_salad', 'race_lost'))                               # проигравший ещё готов — гасим каждую отметку, пока не погас
    booting = any(not o.get('ready_at') for o in keep)
    fresh_enough = any(o.get('ready_at') and now < o['ordered_at'] + paid_s(o, rules) - rules['replace_before_min'] * 60 for o in keep)
    ending = any(o.get('ready_at') for o in keep) and not fresh_enough      # машина есть, но ей скоро конец
    wanted = obs['waiting'] or (ending and recent)
    if wanted and not booting and not fresh_enough and (ending or not obs['salad_ready']):
        hold_min = rules.get('lease_after_order_min') or rules['lease_min']
        need = cost_usd(rules, hold_min, rules['price_max_h'])                 # ставим на полный час удержания, а не на первые минуты
        wallet = obs.get('wallet_usd')
        if obs.get('stuck'):
            acts.append(('say', 'Clore не заказываем: есть неснятый заказ'))
        elif s.get('fails', 0) >= rules.get('max_attempts', 2):
            acts.append(('say', 'Clore не заказываем: попытки этого заказа кончились'))
            s['refused'] = {'at': now, 'why': 'attempts'}
        elif wallet is None or wallet < rules['min_wallet_usd']:
            acts.append(('say', 'Clore не заказываем: кошелёк ниже порога или неизвестен'))
            s['refused'] = {'at': now, 'why': 'wallet'}
        elif obs['spent_hour_usd'] + need > rules['hour_cap_usd']:
            acts.append(('say', 'Clore не заказываем: потолок в час'))
            s['refused'] = {'at': now, 'why': 'cap_hour'}
        elif obs['spent_day_usd'] + need > rules['day_cap_usd']:
            acts.append(('say', 'Clore не заказываем: потолок в день'))
            s['refused'] = {'at': now, 'why': 'cap_day'}
        else:
            s['seq'] += 1
            tag = f"render-{int(now)}-{s['seq']}"
            keep.append({'tag': tag, 'ordered_at': now, 'ready_at': None, 'lease_until': None, 'paid_h': rules['rental_hours']})
            acts.append(('order', tag))
            s.pop('refused', None)
    return {**s, 'orders': keep, **({'race': race} if race else {})}, acts


def assign(jobs: dict, live: list, now: float) -> dict:
    """jobs: {номер: {'machine': None|'salad'|'clore', 'done': bool, 'since': когда заказ принят}}; live — готовые площадки, победитель первым.
    Возвращает только изменения. Площадку сняли, а результата нет — задание уходит живой; живых нет — `None` (ждёт, потолок ожидания у исполнителя).
    На процессоре фото не считаем никогда (владелец 18.12, TG 7257)."""
    out = {}
    for jid, j in jobs.items():
        cur = j.get('machine')
        if j.get('done') or cur in live:
            continue
        new = live[0] if live else None
        if new != cur:
            out[jid] = new
    return out
