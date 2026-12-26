#!/usr/bin/env python3
"""Проба Clore одним заказом (директор 13.12): on-demand 1×RTX 5090 → вход по ssh → nvidia-smi / диск / docker-образ → cancel_order. ПО УМОЛЧАНИЮ — СУХО: сервер выбран, тело заказа показано, ничего не арендовано.

  python3 clore_proba.py                       # сухо: выбор сервера и тело заказа (ключ не печатается)
  python3 clore_proba.py --zakazat DA --potolok 1.0   # платно: только со словом директора «да» и деньгами на счёте
  python3 clore_proba.py --otmena <order_id>   # снять заказ (аварийно)

Защиты: баланс USD-Blockchain проверяется ДО заказа (пусто → отказ без вызова create_order); потолок денег (цена/24 × прошедшие секунды ≥ --potolok → cancel); сторож «молчит» — нет
статуса running за --zhdu-running мин или нет входа по ssh за --zhdu-ssh мин после running → cancel; всегда cancel_order в finally (и при Ctrl-C), затем проверка по my_orders.
Образ: по умолчанию наш ghcr (digest) — он ЧАСТНЫЙ, а полей логина в реестр у create_order в документации нет: попытка идёт «как есть» (`--extra` — JSON дополнительных полей заказа,
если Clore подскажет имя); не скачался за --zhdu-ssh → отказ ЧЕСТНО «образ не скачан», деньги = минуты аренды. Запасной путь для к4 — `--obraz nvidia/cuda:12.8.1-cudnn-devel-ubuntu22.04`
(публичный) и доставка кода по ssh (WanGP и так ставится на прогреве, боевой образ нужен только для растеризатора к3)."""
import argparse
import json
import os
import shlex
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import clore_api as CA  # noqa: E402
import clore_driver as D  # noqa: E402

OBRAZ = 'ghcr.io/igortsk123/mesh-pixal3d-trial@sha256:3d554a2a9c63ab1482cae907b4f52c34347452ca67cb51efb83e5dd14950e204'
KLYUCH_SSH = '~/.ssh/clore_ed25519'
PORTY = {'22': 'tcp', '8000': 'http'}


def telo_zakaza(server: dict, obraz: str, pub: str, chasy: int, extra: dict | None = None) -> dict:
    """Тело create_order без секретов (публичная часть ssh-ключа — не секрет). required_price = цена сервера в сутки: подорожает до старта — заказ не пойдёт."""
    cena = CA.cena_v_sutki(server)
    body = {'renting_server': server['id'], 'type': 'on-demand', 'currency': 'USD-Blockchain', 'image': obraz, 'ports': dict(PORTY),
            'env': {'NVIDIA_VISIBLE_DEVICES': 'all'}, 'ssh_key': pub, 'autossh_entrypoint': True, 'rental_hours': chasy, 'required_price': cena}
    body.update(extra or {})
    return body


def stoimost(cena_sutki: float, sekund: float) -> float:
    """USD за `sekund` аренды при цене `cena_sutki` USD/сутки."""
    return cena_sutki / 24.0 * (sekund / 3600.0)


def ssh_cmd(connection: dict, cmd: str, key: str = KLYUCH_SSH, timeout: int = 40) -> tuple:
    """(rc, текст). Адрес и порт 22 берутся из connection заказа; хост-ключ принимаем при первом входе."""
    ssh = (connection or {}).get('ssh') or ''
    parts = shlex.split(ssh) if ssh else []
    host = next((p for p in parts if '@' in p), None)
    port = parts[parts.index('-p') + 1] if '-p' in parts else '22'
    if not host:
        return 255, 'нет адреса ssh в заказе'
    try:
        r = subprocess.run(['ssh', '-i', os.path.expanduser(key), '-p', port, '-o', 'StrictHostKeyChecking=accept-new', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', host, cmd],
                           capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, 'ssh: таймаут'


def najti_zakaz(orders: list, order_id):
    return next((o for o in orders if str(o.get('id', o.get('order_id'))) == str(order_id)), None)


def svoy_zakaz(c: CA.Clore, bylo: set, server_id, t0: float, sleep, raz: int = 6):
    """Номер только что созданного заказа. Ответ `create_order` его не несёт (14.12: проба ждала номер из ответа и свой заказ не сняла бы до конца аренды) —
    ищем в `my_orders` среди НОВЫХ (не из `bylo`: на той же учётке заказывают конвейеры) по серверу и времени."""
    for _ in range(raz):
        try:
            oid = D.moy_zakaz([o for o in c.my_orders() if o.get('id') not in bylo], server_id, t0)
        except CA.CloreError:
            oid = None
        if oid is not None:
            return oid
        sleep(5)
    return None


def predel_min() -> float:
    """Сколько ждать новую машину от заказа, мин — то же число, что у боевого драйвера (rules/clore.json)."""
    return D.nastrojki()['zagruzka_max_min']


def proba(c: CA.Clore, server: dict, body: dict, potolok: float, zhdu_running_min: float, zhdu_ssh_min: float, say=print, ssh=ssh_cmd, clock=time.time, sleep=time.sleep) -> dict:
    """Платная часть. Возвращает итог {itog, order_id, minut, dollary_ocenka, nvidia_smi, ...}. cancel_order — всегда."""
    cena = CA.cena_v_sutki(server)
    itog = {'itog': 'ne_nachat', 'order_id': None, 'minut': 0.0, 'dollary_ocenka': 0.0}
    t0 = clock()
    oid, bylo = None, None
    try:
        bylo = {o.get('id') for o in c.my_orders()}
        d = c.create_order(body)
        oid = d.get('order_id') or d.get('id') or svoy_zakaz(c, bylo, server['id'], t0, sleep)
        itog['order_id'] = oid
        if oid is None:
            itog['itog'] = 'nomer_zakaza_ne_nayden'
            return itog
        say(f'заказ создан: order_id {oid}, цена {cena} USD/сутки ({cena / 24:.3f} USD/ч)')
        # 1) ждём running
        o = None
        while True:
            o = najti_zakaz(c.my_orders(), oid)
            st = (o or {}).get('status')
            itog['minut'] = (clock() - t0) / 60
            itog['dollary_ocenka'] = round(stoimost(cena, clock() - t0), 4)
            if st == 'running' or (o or {}).get('connection'):
                break
            if itog['minut'] >= zhdu_running_min:
                itog['itog'] = 'molchit_net_running'
                return itog
            if itog['dollary_ocenka'] >= potolok:
                itog['itog'] = 'potolok_deneg'
                return itog
            sleep(20)
        say(f'running за {itog["minut"]:.1f} мин, connection есть')
        # 2) вход по ssh, пока не скачался образ — ssh может быть недоступен
        while True:
            rc, out = ssh((o or {}).get('connection') or {}, 'nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader; df -BG --output=avail / | tail -1; echo ok')
            itog['minut'] = (clock() - t0) / 60
            itog['dollary_ocenka'] = round(stoimost(cena, clock() - t0), 4)
            if rc == 0 and out.rstrip().endswith('ok'):
                itog['itog'] = 'vhod_ok'
                itog['nvidia_smi'] = out
                say('ssh работает:\n' + out)
                return itog
            if (clock() - t0) / 60 >= zhdu_ssh_min:
                itog['itog'] = 'molchit_net_ssh'
                itog['poslednij_otvet'] = out[:300]
                return itog
            if itog['dollary_ocenka'] >= potolok:
                itog['itog'] = 'potolok_deneg'
                return itog
            sleep(30)
    finally:
        if oid is None and bylo is not None:                  # заказ мог создаться, а ответ или список — не дойти: ищем ещё раз перед выходом
            oid = itog['order_id'] = svoy_zakaz(c, bylo, server['id'], t0, sleep, raz=3)
            if oid is None:
                say('❗ номер заказа не найден в my_orders — проверить список и снять вручную: --otmena <order_id>')
        if oid is not None:
            try:
                c.cancel_order(oid, prichina='proba_svoj_zakaz')
                itog['otmenen'] = True
                left = najti_zakaz(c.my_orders(), oid)
                itog['posle_otmeny_status'] = (left or {}).get('status', 'нет в активных')
            except CA.CloreError as e:
                itog['otmenen'] = False
                itog['oshibka_otmeny'] = str(e)[:200]
                say(f'❗ cancel_order не прошёл: {e} — снять вручную: --otmena {oid}')
            itog['minut'] = round((clock() - t0) / 60, 2)
            itog['dollary_ocenka'] = round(stoimost(cena, clock() - t0), 4)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--zakazat', default='', help='«DA» — арендовать (только со словом директора и деньгами на счёте)')
    ap.add_argument('--otmena', default='', help='order_id — снять заказ')
    ap.add_argument('--obraz', default=OBRAZ)
    ap.add_argument('--gpu', default=None, help='по умолчанию — karta из rules/clore.json')
    ap.add_argument('--chasy', type=int, default=2)
    ap.add_argument('--potolok', type=float, default=1.0, help='USD, цена/24 × время')
    ap.add_argument('--zhdu-running', type=float, default=None, help='мин от заказа до статуса running; по умолчанию — предел из rules/clore.json')
    ap.add_argument('--zhdu-ssh', type=float, default=None, help='мин от заказа до входа по ssh; по умолчанию — предел из rules/clore.json')
    ap.add_argument('--extra', default='', help='JSON дополнительных полей create_order (поля логина реестра, если Clore назовёт)')
    ap.add_argument('--server', type=int, default=0, help='принудительно id сервера (иначе — самый дешёвый подходящий)')
    a = ap.parse_args(argv)
    c = CA.Clore(CA.chitat_klyuch())
    if a.otmena:
        try:
            print(c.cancel_order(a.otmena))
        except CA.CloreError as e:
            print(f'❗ {e}')
            return 2
        return 0
    servers = c.marketplace()
    n = D.nastrojki()
    ok = CA.podhodyat(servers, a.gpu or n['karta'], disk_min=n['disk_min_gb'], ram_min=n['ram_min_gb'], mrl_min=int(n['mrl_min_ch']))   # чёрный список отсеивается там же; --server — по явному слову
    ok = CA.bez_karantina(ok)
    if a.server:
        ok = [s for s in servers if s['id'] == a.server and not s.get('rented')]
    if not ok:
        print('подходящих серверов нет')
        return 2
    s = ok[0]
    pub = open(os.path.expanduser(KLYUCH_SSH + '.pub'), encoding='utf-8').read().strip()
    body = telo_zakaza(s, a.obraz, pub, a.chasy, json.loads(a.extra) if a.extra else None)
    cena = CA.cena_v_sutki(s)
    print(f'подходящих {len(ok)}; выбран id {s["id"]}: {cena} USD/сутки = {cena / 24:.3f} USD/ч; диск {CA.disk_gb(s):.0f} ГБ, канал вниз {s["specs"]["net"].get("down")} Мбит, '
          f'надёжность {s.get("reliability")}, оценок {(s.get("rating") or {}).get("cnt")}, страна {(s["specs"]["net"] or {}).get("cc")}, аренда до {s.get("mrl")} ч')
    show = {k: (v if k != 'ssh_key' else v.split()[0] + ' …' + v.split()[-1]) for k, v in body.items()}
    print('тело create_order:', json.dumps(show, ensure_ascii=False))
    print(f'потолок {a.potolok} USD ≈ {a.potolok / (cena / 24) * 60:.0f} мин аренды этой машины')
    if a.zakazat != 'DA':
        print('СУХО: ничего не арендовано (платно — флаг --zakazat DA)')
        return 0
    bal = c.wallets().get('USD-Blockchain') or 0
    if bal < a.potolok:
        print(f'отказ: баланс USD-Blockchain {bal} < потолок {a.potolok} — create_order не вызываю')
        return 3
    itog = proba(c, s, body, a.potolok, a.zhdu_running or predel_min(), a.zhdu_ssh or predel_min())
    print(json.dumps(itog, ensure_ascii=False, indent=1))
    return 0 if itog['itog'] == 'vhod_ok' and itog.get('otmenen') else 1


if __name__ == '__main__':
    sys.exit(main())
