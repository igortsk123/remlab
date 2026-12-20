#!/usr/bin/env python3
"""Внешний сторож директора remlab — на СЕРВЕРЕ сайта (аудит 16 п. 4): другой дом, другая сеть, свой выход в Telegram.

ЗАЧЕМ. Страж обходов живёт на той же машине, что и директор, и пишет в то же окно: 19.12 около 11:30 пропали сеть и машина — сутки
молчали и обходы, и страж. Здесь — независимая сторона: pakardev раз в 5 минут присылает отметку (`tools/direktor/ad2/otmetka.py`:
последний обход и последняя ДОСТАВЛЕННАЯ сводка из базы AD2), сторож сверяет её с расписанием и пишет владельцу сам, минуя сессию.

ЧТО ПРОВЕРЯЕТ (таймер `remlab-direktor-deadman`, раз в 5 минут):
  svyaz   отметки нет дольше 30 мин (ночью 60): машина или интернет дома не отвечают;
  baza    отметка пришла, но база не прочиталась или не в рабочем режиме;
  obhod   днём 07:02–20:00 по Лондону пропущено 2 слота обхода подряд (слот — каждые 15 мин, на работу 10 мин);
  svodka  обходы идут, а сводка не доставлена 3 слота подряд.
Сообщение — при появлении беды, через час, дальше раз в 3 ч (ночью только svyaz, без звука), и одно «снова на связи». Telegram не принял —
попытка повторится на следующей проверке. Объявленная пауза (`otmetka.py pauza`) — молчит, но не дольше 12 ч. Каждая проверка — строка
в журнал: ожидаемый слот, что есть, вердикт, номер отправленного сообщения.

  /opt/remlab/scripts/direktor-deadman.py          обычный заход
  DRY=1 /opt/remlab/scripts/direktor-deadman.py    решение без Telegram и без записи состояния
Установка — infra/server/direktor/README.md. Имитатор отключения — tools/ops/tests/test_ad2_vneshnij.py.
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

PAPKA = os.environ.get('AD2_DEADMAN_DIR', '/opt/remlab/ad2')
TG_ENV = os.environ.get('AD2_DEADMAN_ENV', '/opt/remlab/catalog-watchdog/.env')
LONDON = ZoneInfo('Europe/London')
UTC = timezone.utc
SVYAZ_MIN, SVYAZ_NOCH_MIN = 30, 60
NA_RABOTU_MIN = 10
OBHOD_SLOTOV, SVODKA_SLOTOV = 2, 3
PAUZA_MAX_CH = 12
POVTOR_MIN, POVTOR_DALSHE_MIN = 60, 180
ZHURNAL_STROK = 5000


def t(x):
    return datetime.fromisoformat(x.replace('Z', '+00:00')) if x else None


def den(now):
    return 7 <= now.astimezone(LONDON).hour < 20


def sloty(now):
    """Слоты обхода сегодняшнего дня (07:02, 07:17 … 19:47 по Лондону), на работу по которым уже вышло время."""
    utro = now.astimezone(LONDON).replace(hour=7, minute=2, second=0, microsecond=0)
    vse = [(utro + timedelta(minutes=15 * n)).astimezone(UTC) for n in range(52)]
    return [x for x in vse if x + timedelta(minutes=NA_RABOTU_MIN) <= now]


def reshit(ot, now):
    """(отметка | None, сейчас) → dict(verdikt, s — с какого времени, propushcheno, ozhidalsya). Чистая функция."""
    proshlo = sloty(now)
    baz = dict(ozhidalsya=proshlo[-1].isoformat() if proshlo else None, cikl=ot and ot.get('cikl'), vypusk=ot and ot.get('vypusk'),
               propushcheno=0, s=None)
    kogda = t(ot['vremya']) if ot else None
    pauza = t(ot.get('pauza_do')) if ot else None
    if pauza and now < min(pauza, kogda + timedelta(hours=PAUZA_MAX_CH)):
        return dict(baz, verdikt='pauza')
    if not ot or now - kogda > timedelta(minutes=SVYAZ_MIN if den(now) else SVYAZ_NOCH_MIN):
        return dict(baz, verdikt='svyaz', s=ot and ot['vremya'])
    if ot.get('oshibka') or ot.get('rezhim') != 'active':
        return dict(baz, verdikt='baza', s=ot['vremya'], chto=ot.get('oshibka') or f"режим {ot.get('rezhim')}")
    if den(now):
        for verdikt, pole, predel in (('obhod', 'cikl', OBHOD_SLOTOV), ('svodka', 'vypusk', SVODKA_SLOTOV)):
            posl = t(ot.get(pole))
            net = [x for x in sloty(kogda) if posl is None or x > posl]   # судим на час отметки: позже неё сторож обходов не знает
            if len(net) >= predel:
                return dict(baz, verdikt=verdikt, s=ot.get(pole), propushcheno=len(net))
    return dict(baz, verdikt='ok')


def tekst(r):
    s = t(r['s']).astimezone(LONDON).strftime('%d.%m %H:%M') if r['s'] else 'самого начала'
    return {
        'svyaz': f'🔴 Директор remlab: связи нет с {s}. Сервер сайта не получает отметку — дома не отвечает компьютер или интернет. '
                 'Обходы и раздача задач стоят. Проверьте питание и сеть.',
        'baza': f"🔴 Директор remlab: компьютер на связи, но база обхода не работает ({r.get('chto', '')[:120]}). Сводки не выходят.",
        'obhod': f"🟠 Директор remlab: компьютер на связи, а обходов нет с {s} — пропущено {r['propushcheno']}. "
                 'Похоже, остановилась сессия директора. Напишите боту «сделай обход».',
        'svodka': f"🟠 Директор remlab: обходы идут, а сводка вам не доставлена с {s} — пропущено {r['propushcheno']}.",
    }[r['verdikt']]


def shag(sost, r, now):
    """(прошлое состояние, решение, сейчас) → (сообщение | None, без звука?, новое состояние ПОСЛЕ удачной отправки)."""
    v = r['verdikt']
    if v == 'pauza':
        return None, False, sost
    if v == 'ok':
        if sost.get('verdikt'):
            s = t(sost['s_nami']).astimezone(LONDON)
            return f'🟢 Директор remlab снова на связи: обходы и сводки идут. Тревога была с {s:%d.%m %H:%M}.', not den(now), {}
        return None, False, {}
    noch = not den(now)
    if noch and v != 'svyaz':
        return None, False, sost
    raz = sost.get('raz', 0) if sost.get('verdikt') == v else 0
    novoe = dict(verdikt=v, s_nami=sost.get('s_nami') or now.isoformat(), opoveshcheno=now.isoformat(), raz=raz + 1)
    if raz and now - t(sost['opoveshcheno']) < timedelta(minutes=POVTOR_MIN if raz == 1 and not noch else POVTOR_DALSHE_MIN):
        return None, False, sost
    return tekst(r), noch, novoe


def chitat(imya):
    try:
        with open(os.path.join(PAPKA, imya), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def pisat(imya, d):
    p = os.path.join(PAPKA, imya)
    with open(p + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(p + '.tmp', p)


def tg(text, bez_zvuka):
    """→ номер сообщения; не доставлено — исключение (состояние не меняется, повтор на следующей проверке)."""
    env = {}
    with open(TG_ENV, encoding='utf-8') as f:
        for ln in f:
            if '=' in ln and not ln.startswith('#'):
                k, v = ln.strip().split('=', 1)
                env[k] = v.strip().strip('"').strip("'")
    data = urllib.parse.urlencode({'chat_id': env['TG_CHAT_ID'], 'text': text, 'disable_notification': str(bool(bez_zvuka)).lower()}).encode()
    with urllib.request.urlopen(f"https://api.telegram.org/bot{env['TG_BOT_TOKEN']}/sendMessage", data=data, timeout=20) as r:
        return json.load(r)['result']['message_id']


def zhurnal(z):
    p = os.path.join(PAPKA, 'zhurnal.jsonl')
    with open(p, 'a', encoding='utf-8') as f:
        f.write(json.dumps(z, ensure_ascii=False) + '\n')
    with open(p, encoding='utf-8') as f:
        stroki = f.readlines()
    if len(stroki) > ZHURNAL_STROK + 500:
        with open(p + '.tmp', 'w', encoding='utf-8') as f:
            f.writelines(stroki[-ZHURNAL_STROK:])
        os.replace(p + '.tmp', p)


def main(now=None, otpravit=tg):
    now = now or datetime.now(UTC)
    ot = chitat('otmetka.json')
    r = reshit(ot, now)
    sost = chitat('sostoyanie.json') or {}
    msg, tiho, novoe = shag(sost, r, now)
    z = dict(vremya=now.isoformat(timespec='seconds'), otmetka=ot and ot.get('vremya'), **r)
    if os.environ.get('DRY'):
        print(json.dumps(dict(z, soobshchenie=msg), ensure_ascii=False))
        return 0
    rc = 0
    if msg:
        try:
            z['tg'] = otpravit(msg, tiho)
            pisat('sostoyanie.json', novoe)
        except Exception as e:  # noqa: BLE001 — токен в тексте ошибки не печатать: только вид; повтор — на следующей проверке
            z['tg_sboj'] = type(e).__name__
            rc = 1
    elif novoe != sost:
        pisat('sostoyanie.json', novoe)
    zhurnal(z)
    print(json.dumps(z, ensure_ascii=False))
    return rc


if __name__ == '__main__':
    sys.exit(main())
