"""alert.sh: внутреннее — директору в журнал, владельцу в Telegram — только своё (Z102, владелец TG 3856/3857). БЕЗ сети.
В папке случая — копия alert.sh и alert-routes.txt, подмена `curl` пишет вызовы в файл; .env.alert есть (токен фиктивный).
- по каждой строке `director` из alert-routes.txt: сообщение НЕ идёт в curl, строка уходит в журнал директора, код 0, в alert-sent.log — «DIR ok»;
- сообщения владельцу (сайт, деньги Salad, каталог, диск сервера, заявки) — в curl как раньше;
- маршрут по НАЧАЛУ текста: дайджест каталога, где внутри есть «WARN:disk_», владельцу;
- ALERT_TO=director — внутреннее без строки в маршрутах; журнал не пишется (путь — файл вместо папки) — сообщение идёт в Telegram, не теряется;
- журнал дописывается, а не затирается; многострочный текст — одной строкой.
    python3 tools/scout/tests/test_alert_routes.py"""
import os
import shutil
import subprocess
import sys
import tempfile
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_alert_routes')

SCOUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
BASE = tempfile.mkdtemp(prefix='alert-routes-')
fails = 0
FAKE_CURL = '#!/bin/bash\nprintf \'%s\\n\' "$*" >> "$FAKE_DIR/calls"\nprintf \'{"ok":true}\\n200\'\n'

INTERNAL = [
    '❗ CI красный: e2e (3): Run pnpm e2e · коммит fd941bb5 · с 18.12 17:15 по Лондону (прогонов подряд 1). Выкладка стоит, пока красный.',
    '✅ CI снова зелёный · коммит b3ad242e (красный был 50 мин).',
    '❗ WARN:disk_stop: свободно 17 ГБ, логи растут 0.4 ГБ/ч → до стопа ≈ 4 ч',
    'WARN:disk_grow: ~/remlab-logs вырос на 20 ГБ за 24 ч',
    '❗ диск pakardev: свободно 14.9 ГБ на / — меньше порога 15 ГБ.',
    '❗ перенос логов на HDD: не обработано 6 — T-20261216-hoff-z12',
    'Туры после выкладки демо: tour_reissue: туров 631 · перевыпущено 626 · отказ 5',
    '⚠️ правила: просрочено 2, вне реестра: новых 0',
    'Меши: окно дешёвого тарифа открылось, а конвейер не работает — batch-группы НЕ подняты.',
    "Пульс мешей: за сутки ok 0, из кэша 0, повторы 0; работает нод 0",
    # Z102 (22.12): сводка DEV о ночном прогоне каталога — директору (владельцу — одно сообщение от прод-сторожа); WARN внутри на маршрут не влияет
    'remlab каталог 2026-12-18: прогон С ОШИБКАМИ, 18:28 UTC\nWARN:disk_grow: внутри дайджеста — не маршрут\nFAIL: stock_check',
    'remlab каталог 2026-12-21: прогон ок, 10:55 UTC',
    'remlab каталог 2026-12-21: прогон с предупреждениями, 17:58 UTC',
    # Z102 (26.12, живая проверка rab2): тексты ДОСЛОВНО из alert-sent.log за 02–26.12
    '❗ CI всё ещё красный 2,3 ч: scout-render: Run python tools/scout/tests/test_rule_switch_guard.py · коммит e881f6b3 · с 02.12 12:08 по Лондону.',
    'Машина рендера выключена: 20 мин без заказов (автостоп). Сегодня потрачено $0.19.',
    'Render machine stopped: 20 min idle (auto-stop). Spent today $0.19.',
    '❗ Машина рендера пропала (статус Salad: stopped). Пробую включить заново (1 из 2).',
    '❗ Машина рендера пропала (статус Salad: stopped). Пробую включить заново (2 из 2).',
    '❗ Render machine disappeared (Salad status: stopped). Restarting (1 of 2).',
    'remlab: долгие тесты этажей упали (rc=3), лог — tools/scout/nightly.log',
]
OWNER_SALAD = 'Остановил забытую платную машину Salad: программа, которая её запускала, умерла, а машина осталась. Платить за неё перестали — от вас ничего не нужно.'
OWNER = [
    # владельцу: каталог — ОДНО сообщение от прод-сторожа (без имён шагов); фид и ссылка — одно сообщение раз в сутки; stock_check — без номеров
    'Каталог не обновился полностью за 2026-12-21: часть обновления не прошла. Разбирает директор — от вас ничего не нужно.\nWARN:disk_grow внутри — не маршрут',
    'Фид магазина Гдеслона не обновляется уже 51 дн. Цены и наличие у их товаров устарели. Нужна новая ссылка в кабинете Гдеслона — это ваше решение.',
    'Каталог: проверка наличия временно пропустила 3 магазина — у них разом «нет в наличии» стало слишком много.',
    '🔴 Копия базы сайта вне сервера не обновлялась 2 дн. подряд — причина: сервер не ответил. Разбирает директор.',
    'Диск сервера сайта занят на 82% (порог 80%), свободно 7 ГБ. С прошлого напоминания не растёт: свободно по-прежнему 7 ГБ.',
    'Меши: приёмник результатов не в порядке с 21.12 11:00 — приёмник недоступен',
    '❗ Сторож рендер-машины: контроллер не отмечался больше 10 мин — погасил render-4090',
    OWNER_SALAD,
    # ± контроль (Z102, 26.12): рядом по смыслу, но владельцу ДОЛЖНО идти — итог серии, «не прогрелась», потолок, предел работы, «готова»
    '❗ Машина рендера пропала и не поднялась за 2 попытки — выключаю, рендер идёт на запасном CPU.',
    '❗ Машина рендера не прогрелась за 25 мин — выключаю, чтобы не платить зря. Рендер идёт на CPU. Причина: машина не дошла до готовности (статус Salad: stopped).',
    '❗ Машина рендера выключена: дневной потолок $2.00 (потрачено $2.01).',
    'Машина рендера выключена: проработала подряд 240 мин (предел). Включить снова — /render_on.',
    'Машина рендера выключена (остановка подтверждена). Сегодня потрачено $0.19.',
    'CI красный у соседнего проекта: не наш маршрут',
    'remlab: ночные тесты прошли',
    '✅ Машина рендера готова, фото считается ~15–30 с',
    'Заявка #5: клиент подключил Телеграм ✓',
]


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if not cond and extra else ''))
    fails += 0 if cond else 1


def read(p):
    return open(p, encoding='utf-8').read() if os.path.exists(p) else ''


def run(case, text, dirlog=None, **env):
    d = os.path.join(BASE, case)
    os.makedirs(os.path.join(d, 'bin'))
    for f in ('alert.sh', 'alert-routes.txt'):
        shutil.copy(os.path.join(SCOUT, f), d)
    open(os.path.join(d, '.env.alert'), 'w').write('TG_BOT_TOKEN=FAKE:token\nTG_CHAT_ID=1\n')
    c = os.path.join(d, 'bin', 'curl')
    open(c, 'w').write(FAKE_CURL)
    os.chmod(c, 0o755)
    log = dirlog or os.path.join(d, 'trevogi', 'direktora.log')
    e = {'PATH': os.path.join(d, 'bin') + ':/usr/bin:/bin', 'FAKE_DIR': d, 'HOME': d, 'ALERT_DIRECTOR_LOG': log, **env}
    r = subprocess.run(['bash', os.path.join(d, 'alert.sh'), text], env=e, capture_output=True, text=True, timeout=60)
    return r.returncode, read(os.path.join(d, 'calls')), read(log) if os.path.isfile(log) else '', read(os.path.join(d, 'alert-sent.log')), d


for i, t in enumerate(INTERNAL):
    rc, calls, dlog, sent, _ = run(f'int{i}', t)
    check(f'внутреннее {i}: код 0, Telegram не звали, строка в журнале директора, «DIR ok»',
          rc == 0 and calls == '' and t.split('\n')[0] in dlog and 'DIR ok' in sent and 'TG ok' not in sent, (rc, calls, dlog))
for i, t in enumerate(OWNER):
    rc, calls, dlog, sent, _ = run(f'own{i}', t)
    check(f'владельцу {i}: ушло в Telegram, журнал директора пуст', rc == 0 and calls != '' and dlog == '' and 'TG ok' in sent, (rc, calls, dlog))

rc, calls, dlog, sent, _ = run('allto', 'любой текст без строки в маршрутах', ALERT_TO='director')
check('ALERT_TO=director: в журнал, не в Telegram', rc == 0 and calls == '' and 'любой текст' in dlog)

# Z102 (22.12): тексты с номерами/хешами шлёт КОД с ALERT_TO=director (маршрутом по началу их не узнать) — владельцу они не уходят
for i, t in enumerate(['remlab: stock_check — магазины в карантине [109882, 114082, 114667] (всплеск отрицательных, вердикты не применены)',
                       'remlab: протухшие фиды — 4255a3608faf (yml_date 2026-11-01 14:07, 1224 ч). Владельцу ушло одно сообщение.',
                       'remlab: ссылки выгрузок не отдаются 2+ дня:4255a3608faf — нужна новая ссылка в кабинете Гдеслона',
                       '🔴 бэкап прод-базы не скопирован на DEV: сервер не ответил (rsync --list-only) (первая осечка)']):
    rc, calls, dlog, sent, _ = run(f'env{i}', t, ALERT_TO='director')
    check(f'код с ALERT_TO=director {i}: в журнал директора с номерами, не в Telegram',
          rc == 0 and calls == '' and t in dlog and 'DIR ok' in sent, (rc, calls, dlog))
rc, calls, dlog, sent, _ = run('env-no', 'remlab: stock_check — магазины в карантине [1]')
check('тот же текст БЕЗ ALERT_TO — владельцу (маршрута по началу нет): значит код обязан ставить ALERT_TO', rc == 0 and calls != '' and dlog == '')

d0 = os.path.join(BASE, 'multi_log')
os.makedirs(d0)
lg = os.path.join(d0, 'd.log')
open(lg, 'w').write('старая строка\n')
rc, calls, dlog, sent, _ = run('multi', '✅ CI снова зелёный · раз\nвторая строка', dirlog=lg)
check('журнал дописывается, многострочный текст — одной строкой',
      dlog.startswith('старая строка\n') and dlog.count('\n') == 2 and 'раз / вторая строка' in dlog, dlog)

bad = os.path.join(BASE, 'file_not_dir')
open(bad, 'w').write('x')
rc, calls, dlog, sent, d = run('nolog', '✅ CI снова зелёный · журнал не пишется', dirlog=os.path.join(bad, 'x.log'))
check('журнал директора не пишется — сообщение идёт в Telegram, не теряется',
      rc == 0 and calls != '' and 'TG ok' in sent and 'журнал директора не пишется' in read(os.path.join(d, 'refresh-alert.log')), (rc, calls))

# Z102 (26.12): маршрут привязан к НАСТОЯЩИМ текстам кода, а не только к образцам из журнала — поменяют слова в render_machine / idle_guard, а маршрут не узнает
sys.path.insert(0, os.path.join(SCOUT, 'render_gpu'))
import render_machine as RM  # noqa: E402
for lang in ('ru', 'en'):
    fmt = dict(min=20, spent=0.19, cap=2.0, st='stopped', n=1, max=2, why='машина не дошла до готовности')
    for k, to_dir in (('stop_idle', True), ('lost', True), ('gave_up', False), ('stop_warmup', False), ('stop_cap', False), ('stop_maxrun', False), ('warm', False)):
        t = RM.tr(k, lang, **fmt)
        rc, calls, dlog, sent, _ = run(f'rm-{k}-{lang}', t)
        check(f'render_machine «{k}» ({lang}): ' + ('директору' if to_dir else 'владельцу'),
              rc == 0 and ((calls == '' and t in dlog) if to_dir else (calls != '' and dlog == '')), (rc, calls, dlog))
guard = open(os.path.join(SCOUT, 'salad', 'idle_guard.sh'), encoding='utf-8').read()
salad_ln = [ln for ln in guard.splitlines() if 'Остановил забытую платную машину Salad' in ln]
check('idle_guard: владельцу — слова образца про забытую машину Salad, без группы и кодов (подробности $ORPHANS — только в журнале)',
      len(salad_ln) == 1 and OWNER_SALAD in salad_ln[0] and '$ORPHANS' not in salad_ln[0].split('#')[0], salad_ln)
rc, calls, dlog, sent, _ = run('salad-new', OWNER_SALAD)
check('текст idle_guard — владельцу (не маршрут директору)', rc == 0 and calls != '' and dlog == '')
print('ИТОГ:', 'зелёно' if not fails else f'{fails} FAIL')
if not fails:
    shutil.rmtree(BASE, ignore_errors=True)
else:
    print('папки случаев:', BASE)
sys.exit(1 if fails else 0)
