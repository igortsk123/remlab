#!/usr/bin/env python3
"""CLORE ВТОРОЙ ПЛОЩАДКОЙ МАШИНЫ ФОТО (план render-salad-clore-01, часть 1): руки для чистых правил `clore_rules.lease`.

Зовут `render_machine.py tick` (раз в минуту) и `off`. Выключатель `render_machine.clore.enabled` по умолчанию выкл: выключен и заказов нет — ни одного
обращения к Clore. Заказ пишется в состояние ДО `create_order` (упали посередине — найдём и снимем), номер берётся из `my_orders` (ответ заказа его не несёт).
Образ машины рендера закрытый, а входить в реестр Clore не умеет: берём открытый базовый (`clore.image`), а код и `clore_boot.sh` (пакеты, Blender с
официального сайта по sha256) кладём по ssh. Воркер — с `JOB_FILE=job-clore.json` и своей отметкой `ready_name(метка)`.
Токен приёмника уходит на машину только во входе ssh — не в аргументах и не на диск.
"""
import json
import os
import shlex
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', 'clore'))
import clore_api as CA  # noqa: E402
import clore_driver as D  # noqa: E402
import clore_proba as CP  # noqa: E402
import clore_rules as R  # noqa: E402

# что кладём на машину: тот же состав, что стадии code + worker в Dockerfile.render
FILES = (('render_worker.py', '/app/render_worker.py'), ('jobs_proto.py', '/app/jobs_proto.py'), ('machine_agent.py', '/app/machine_agent.py'),
         ('ready_probe.py', '/app/ready_probe.py'), ('../cycles_probe/render_cycles.py', '/app/render_cycles.py'),
         ('../../../data/flat3d/wall-art.json', '/data/flat3d/wall-art.json'), ('clore_boot.sh', '/app/boot.sh'))
LEDGER = 'render-orders.jsonl'


class Hands:
    """Всё, что ходит в сеть: API Clore и ssh на арендованную машину."""

    def __init__(self, state_dir: str, client=None, ssh=D.SSH, pub: str | None = None, clock=time.time, sleep=time.sleep):
        self.state_dir, self._client, self.ssh, self._pub, self.clock, self.sleep = state_dir, client, ssh, pub, clock, sleep

    @property
    def client(self):
        if self._client is None:
            self._client = CA.Clore(CA.chitat_klyuch())
        return self._client

    def wallet(self) -> float | None:
        try:
            return float(self.client.wallets().get('USD-Blockchain') or 0)
        except (CA.CloreError, OSError, ValueError):
            return None

    def choose(self, cr: dict) -> dict | None:
        return D.vybrat_server(self.client.marketplace(), cena_max_h=cr['price_max_h'], gpu=cr['gpu'], tolko_belye=cr.get('tolko_belye'))   # tolko_belye: true — только белый список (TG 5721)

    def order_ids(self) -> list:
        return [o.get('id') for o in self.client.my_orders()]

    def create(self, rec: dict, server: dict, image: str, hours: int) -> object:
        """→ номер заказа или None (создан ли — неизвестно: запись остаётся, номер доищет `find`)."""
        pub = self._pub if self._pub is not None else open(os.path.expanduser(D.KLYUCH_SSH + '.pub'), encoding='utf-8').read().strip()
        was = set(rec.get('was') or ())
        body = D.telo_zakaza(server, image, hours, pub)
        body['env']['NVIDIA_DRIVER_CAPABILITIES'] = 'all'     # без `graphics` не примонтируется OptiX
        d = self.client.create_order(body)
        return d.get('order_id') or d.get('id') or CP.svoy_zakaz(self.client, was, server['id'], rec['t0'], self.sleep)

    def find(self, rec: dict) -> dict | None:
        orders, was = self.client.my_orders(), set(rec.get('was') or ())      # `was` — заказы до нашего: на учётке заказывают и конвейеры
        oid = rec.get('order_id') or D.moy_zakaz([o for o in orders if o.get('id') not in was], rec.get('server'), rec.get('t0') or 0.0)
        return next((o for o in orders if o.get('id') == oid), None)

    def extend(self, rec: dict, hours: int) -> str:
        """'' — заказ продлён до `hours` часов всего (машина не перезапускается); иначе причина. Без номера не трогаем."""
        if not rec.get('order_id'):
            return 'номер заказа неизвестен'
        try:
            self.client.set_order_hours(rec['order_id'], hours)
        except (CA.CloreError, OSError) as e:
            return str(e)[:160]
        return ''

    def cancel(self, rec: dict) -> str:
        """'' — снят (или такого заказа нет); иначе причина, по которой снять не удалось. Без номера не снимаем (otvet-51): «новый заказ на том же
        сервере» может быть чужим — конвейеры заказывают с той же учётки."""
        try:
            o = self.find(rec)
        except (CA.CloreError, OSError) as e:
            return f'my_orders: {str(e)[:120]}'
        if o is None:
            return ''
        if not rec.get('order_id'):
            return f"номер неизвестен, а на сервере {rec.get('server')} есть новый заказ {o.get('id')} — вслепую не снимаю, проверь на clore.ai"
        return D.snyat_zakaz(self.client, o['id'], 'render_svoj_zakaz')

    def start_worker(self, rec: dict, env: dict) -> str:
        """'' — установка и воркер запущены (или уже были); иначе причина (машина ещё грузится — повторим на следующей отметке)."""
        o = self.find(rec)
        addr = D.adres(o)
        if not addr:
            return 'нет адреса'
        box = self.ssh(addr[0], addr[1], os.path.join(self.state_dir, f"known_hosts-{rec['tag']}"))
        rc, out = box.run('nvidia-smi -L > /dev/null && mkdir -p /app /data/flat3d && if test -e /app/started; then echo UZHE; fi', timeout=30)
        if rc != 0:
            return f'ssh rc={rc}: {out.strip()[-120:]}'
        if 'UZHE' in out:                                     # запуск уже был, а состояние его не запомнило
            return ''
        for name, dst in FILES:
            with open(os.path.join(HERE, name), 'rb') as f:
                rc, out = box.run(f'cat > {dst}', stdin=f.read(), timeout=60)
            if rc != 0:
                return f'файл {name} не доехал (rc={rc})'
        script = ''.join(f'export {k}={shlex.quote(str(v))}\n' for k, v in env.items())
        # в фон — только установку: `a && b && c &` уводит всю цепочку в подоболочку, и та держит канал ssh открытым (проба 14.12: rc=124)
        script += 'cd /app && touch started || exit 1\nsetsid nohup bash boot.sh > /root/boot.log 2>&1 < /dev/null &\n'
        rc, out = box.run('bash -s', stdin=script.encode(), timeout=30)
        return '' if rc == 0 else f'запуск установки rc={rc}'


def ready_name(tag: str) -> str:
    """Отметка готовности машины. Начинается с `controller`: при малом месте приёмник берёт только метки `ready.json` / `controller*.json`
    (`receiver.is_machine_mark`), остальному 507 (проба 14.12). Сторож сервера видит в ней «группу», которой в Salad нет, и ничего не делает."""
    return f'controller-ready-{tag}.json'


def ledger_rows(state_dir: str) -> list:
    try:
        with open(os.path.join(state_dir, LEDGER), encoding='utf-8') as f:
            return [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError):
        return []


def write_row(state_dir: str, row: dict) -> None:
    os.makedirs(state_dir, exist_ok=True)
    with open(os.path.join(state_dir, LEDGER), 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')


def spent(state_dir: str, orders: list, cr: dict, now: float, day_of, stuck: list | None = None) -> tuple[float, float]:
    """(за последний час, за сутки по Лондону): снятые — из журнала, живые — по прожитым минутам, неснятые (`stuck`) — по минутам после неудачного снятия."""
    live_day = sum(R.cost_usd(cr, (now - o['ordered_at']) / 60, o.get('price_h') or cr['price_max_h']) for o in orders)
    # в «час» идёт только последний час жизни заказа (иначе час держания машины съедал бы потолок в час целиком): минуты за час + разовая плата, если взята внутри часа
    live_hour = sum(R.cost_usd(cr, min((now - o['ordered_at']) / 60, 60), o.get('price_h') or cr['price_max_h']) if (now - o['ordered_at']) / 60 <= 60 else
                    min((now - o['ordered_at']) / 60, 60) * (o.get('price_h') or cr['price_max_h']) / 60 for o in orders)
    stuck_cost = sum(max(0.0, now - o.get('stuck_at', now)) / 3600 * (o.get('price_h') or cr['price_max_h']) for o in stuck or ())      # неснятый: платим, пока не снят
    rows = ledger_rows(state_dir)
    hour = sum(r.get('usd', 0) for r in rows if now - r.get('t', 0) <= 3600)
    day = sum(r.get('usd', 0) for r in rows if day_of(r.get('t', 0)) == day_of(now))
    return round(hour + live_hour + stuck_cost, 4), round(day + live_day + stuck_cost, 4)


def needed(cr: dict, box: dict, now: float) -> bool:
    """Есть ли что делать: заказы, несъёмные хвосты или (включено) ждущий заказ человека."""
    s = box.get('clore') or {}
    return bool(s.get('orders') or s.get('stuck')) or (cr.get('enabled') is True and box.get('order_busy_until', 0) > now)


def _drop(hands: Hands, s: dict, rec: dict, io: dict) -> None:
    """Снять заказ; не вышло — в `stuck`, повторяем каждую отметку и зовём человека."""
    why = hands.cancel(rec)
    if why:
        rec.setdefault('stuck_at', io.get('now') or time.time())              # с этого момента заказ платный и не учтён в журнале
        s.setdefault('stuck', []).append(rec)
        if not rec.get('alerted'):                            # проверяем каждую минуту, человека зовём один раз
            rec['alerted'] = True
            io['alert'](f"❗ Clore: заказ {rec.get('order_id') or rec.get('tag')} не снят: {why}")


def tick(hands: Hands, box: dict, cr: dict, now: float, io: dict) -> dict:
    """Одна отметка. `box` — состояние контроллера (читаем), возвращаем новое значение `box['clore']`.
    io: salad_ready bool, image, ready(tag) → dict|None, ready_stale_s, silent_s, env(tag) → dict, stop_salad(), save(s), say(*a), alert(text), day_of(t)."""
    s = json.loads(json.dumps(box.get('clore') or {}))
    io = {**io, 'now': now}
    for rec in s.pop('stuck', []):
        _drop(hands, s, rec, io)

    ready_tags, marks, keep = [], {}, []
    for o in s.get('orders', []):
        if not o.get('order_id'):                             # упали между create_order и записью номера: гадать, чья машина, нельзя
            _drop(hands, s, o, io)
            continue
        if not o.get('started'):
            try:
                why = hands.start_worker(o, io['env'](o['tag']))
            except Exception as e:  # noqa: BLE001 — Salad API (токен приёмника) или Clore не ответили: повторим на следующей отметке
                why = f'{type(e).__name__}: {str(e)[:120]}'
            if why:
                io['say'](f"Clore {o['tag']}: {why}")
            else:
                o['started'] = True
        mark = io['ready'](o['tag']) if o.get('started') else None
        fresh = bool(mark and mark.get('ready') and now - float(mark.get('ts', 0)) <= io['ready_stale_s'])
        if fresh:
            o['seen_at'] = now
            o['caps'] = mark.get('caps')                      # что умеет воркер (jpg, маски) — исполнителю для задания на эту машину
            ready_tags.append(o['tag'])
            marks[o['tag']] = float(mark.get('ts', 0))
        elif o.get('ready_at') and now - o.get('seen_at', o['ready_at']) >= io['silent_s']:   # была готова и замолчала — платить не за что
            write_row(hands.state_dir, {'t': now, 'platform': 'clore', 'tag': o['tag'], 'why': 'silent', 'minutes': round((now - o['ordered_at']) / 60, 1),
                                        'ready_s': None, 'usd': R.cost_usd(cr, (now - o['ordered_at']) / 60, o.get('price_h') or cr['price_max_h'])})
            _drop(hands, s, o, io)
            continue
        keep.append(o)

    waiting = box.get('order_busy_until', 0) > now
    hour, day = spent(hands.state_dir, keep, cr, now, io['day_of'], s.get('stuck'))
    obs = {'waiting': waiting, 'busy': box.get('busy_until', 0) > now, 'last_order_at': box.get('order_at', 0), 'salad_ready': io['salad_ready'],
           'salad_seen': io.get('salad_seen'), 'salad_mark': io.get('salad_mark'), 'marks': marks, 'stuck': len(s.get('stuck') or ()), 'ready': ready_tags, 'wallet_usd': hands.wallet() if waiting or keep else None, 'spent_hour_usd': hour, 'spent_day_usd': day}
    old = {o['tag']: o for o in keep}
    new, acts = R.lease({k: v for k, v in s.items() if k in ('seq', 'race', 'fails', 'refused')} | {'orders': keep}, obs, cr, now)
    for k in ('race', 'refused'):
        s.pop(k, None)
    s.update(new)

    for act in acts:
        if act[0] == 'cancel':
            write_row(hands.state_dir, act[3])
            _drop(hands, s, old[act[1]], io)
        elif act[0] == 'stop_salad':
            io['stop_salad']()
        elif act[0] == 'extend':
            rec = next(o for o in s['orders'] if o['tag'] == act[1])
            why = hands.extend(rec, act[2])
            if why:                                        # не продлилось — оплаченный срок прежний, конец аренды не уходит за него
                rec['paid_h'] = act[3]
                rec['lease_until'] = min(rec['lease_until'], rec['ordered_at'] + act[3] * 3600)
                io['say'](f"Clore {rec['tag']}: продлить не вышло: {why}")
            else:
                io['say'](f"Clore {rec['tag']}: заказ продлён до {act[2]} ч")
        elif act[0] == 'say':
            io['say'](act[1])
        elif act[0] == 'order':
            rec = next(o for o in s['orders'] if o['tag'] == act[1])
            try:
                server = hands.choose(cr)
                if server is None:
                    s['orders'].remove(rec)
                    s['refused'] = {'at': now, 'why': 'no_server'}
                    io['say'](f"Clore: {D.net_mashiny()}")
                    continue
                rec.update(server=server['id'], price_h=round(CA.cena_v_sutki(server) / 24, 4), t0=now, was=hands.order_ids())
                io['save'](s)                                  # запись о намерении — до денег
                rec['order_id'] = hands.create(rec, server, io['image'], int(cr['rental_hours']))
                io['say'](f"Clore: заказ {rec['order_id']} ({rec['tag']}), {rec['price_h']} USD/ч")
            except (CA.CloreError, D.CloreOtkaz, OSError) as e:
                io['say'](f'Clore: заказ не вышел: {str(e)[:160]}')
                s['orders'].remove(rec)
                if rec.get('server') is not None:              # ответ мог не дойти, а заказ создаться — проверяем и снимаем
                    _drop(hands, s, rec, io)
    return s


def off(hands: Hands, box: dict, cr: dict, now: float, io: dict) -> dict:
    """Выключение человеком: снять всё."""
    s = json.loads(json.dumps(box.get('clore') or {}))
    orders = s.pop('orders', [])
    for o in orders:
        minutes = (now - o['ordered_at']) / 60
        write_row(hands.state_dir, {'t': now, 'platform': 'clore', 'tag': o['tag'], 'why': 'off', 'minutes': round(minutes, 1), 'ready_s': None,
                                    'usd': R.cost_usd(cr, minutes, o.get('price_h') or cr['price_max_h'])})
    for rec in s.pop('stuck', []) + orders:
        _drop(hands, s, rec, io)
    s['orders'] = []
    return s
