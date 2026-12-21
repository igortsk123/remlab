#!/usr/bin/env python3
"""Тревога сторожа приёмника — не на каждом тике (Z102, владелец TG 3856/3857). БЕЗ сети и Salad.

`sink_keeper.sh` (крон */15) слал «приёмник красный» на каждом тике: 3019 сообщений с 24.09, ≈ 68 в сутки. Стенд закрепляет
`sink_health.keeper_alert`: красное впервые — ОДНО сообщение; следующие тики до суток — тишина; через сутки — напоминание;
зелёный сбрасывает (следующее красное — снова «впервые»); не ушло — состояние не пишется (повтор на следующем тике);
текст — простыми словами: с какого времени, что не так, что дальше (без JSON и «dir 0.0»).

Запуск: python tools/scout/salad/tests_sink_keeper_alert.py
"""
import os
import sys
import tempfile
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_sink_keeper_alert')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sink_health as SH  # noqa: E402

fails = 0


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if not cond and extra else ''))
    fails += 0 if cond else 1


d = tempfile.mkdtemp(prefix='sink-keeper-alert-')
st = os.path.join(d, 'state.json')
sent = []


def send(text):
    sent.append(text)
    return True


RED = {'ok': False, 'why': 'приёмник недоступен (URLError: timed out)', 'dir': 0.0, 'tight': True}
GREEN = {'ok': True, 'why': '', 'dir': 1.0, 'tight': False}
T0 = 1_700_000_000.0
H = 3600.0

check('красное впервые → first, одно сообщение', SH.keeper_alert(RED, T0, st, send) == 'first' and len(sent) == 1, sent)
txt = sent[0]
check('текст простыми словами: причина, что значит, «раз в сутки»; без JSON и «dir 0.0»',
      'приёмник недоступен (URLError: timed out)' in txt and 'раз в сутки' in txt and 'конвейера сейчас нет' in txt
      and '{' not in txt and 'dir' not in txt and 'tight' not in txt, txt)
for k in range(1, 96):  # 95 тиков по 15 мин ≈ 23.7 ч
    r = SH.keeper_alert(RED, T0 + k * 900, st, send)
    if r != 'quiet':
        check(f'тик {k} внутри суток — quiet', False, r)
        break
else:
    check('95 тиков по 15 мин внутри суток — тишина (раньше 95 сообщений)', len(sent) == 1, len(sent))
check('через сутки — одно напоминание «всё ещё», «уже 1 сут.»',
      SH.keeper_alert(RED, T0 + 24 * H + 60, st, send) == 'again' and len(sent) == 2 and 'всё ещё' in sent[1] and 'уже 1 сут.' in sent[1], sent[1:])
check('сразу после напоминания — снова тишина', SH.keeper_alert(RED, T0 + 24 * H + 960, st, send) == 'quiet' and len(sent) == 2)
check('через трое суток напоминание «уже 3 сут.» (since сохраняется)',
      SH.keeper_alert(RED, T0 + 72 * H + 60, st, send) == 'again' and 'уже 3 сут.' in sent[-1], sent[-1])
check('зелёный сбрасывает состояние → clear, файла нет', SH.keeper_alert(GREEN, T0 + 80 * H, st, send) == 'clear' and not os.path.exists(st))
check('зелёный без тревоги → none', SH.keeper_alert(GREEN, T0 + 81 * H, st, send) == 'none')
n = len(sent)
check('следующее красное — снова «впервые»', SH.keeper_alert(RED, T0 + 90 * H, st, send) == 'first' and len(sent) == n + 1)
os.unlink(st)
check('не ушло → fail, состояние не пишется, следующий тик повторит',
      SH.keeper_alert(RED, T0, st, lambda t: False) == 'fail' and not os.path.exists(st)
      and SH.keeper_alert(RED, T0 + 900, st, send) == 'first')
open(st, 'w').write('{битый')
check('битое состояние — как «впервые» (не падаем)', SH.keeper_alert(RED, T0, st, send) == 'first')
check('пустая причина — текст не пустой', 'причина не названа' in SH.keeper_alert_text('', T0, T0, False))

print('ИТОГ:', 'зелёно' if not fails else f'{fails} FAIL')
sys.exit(1 if fails else 0)
