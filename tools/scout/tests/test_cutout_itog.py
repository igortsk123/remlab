"""Честный итог ночного шага вырезки (Z4399): лимит 0 + очередь → честная строка и DIGEST:!; очередь пуста → «актуальны»; лимит больше очереди → как было.
    python tools/scout/tests/test_cutout_itog.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.join(HERE, '..')
sys.path.insert(0, SCOUT)
import cutout_itog as CI  # noqa: E402

fails = 0


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if not cond and extra else ''))
    fails += 0 if cond else 1


def q(v):
    return "'" + str(v) + "'"


ACT = 'вырезки актуальны — считать нечего'

# 1. лимит 0 и есть ждущие — честная строка и DIGEST:!, слова «актуальны» нет
r = CI.itog(0, 256, 69, 0)
check('лимит 0 + очередь: две строки', len(r) == 2, str(r))
check('лимит 0: честная строка с лимитом, числом ждущих и спросом', r[0] == 'вырезка выключена лимитом 0: ждут 256, из них в спросе мешей 69', r[0])
check('лимит 0: вторая строка — DIGEST:! с числами', r[1].startswith('DIGEST:!') and '256' in r[1] and '69' in r[1] and 'лимитом 0' in r[1], r[1])
check('лимит 0: «актуальны — считать нечего» не пишем', not any(ACT in x for x in r))
check('лимит 0: первая строка не DIGEST и не WARN (журнал, не шапка)', not r[0].startswith(('DIGEST', 'WARN')))
check('лимит 0 и в спросе 0 — цифра 0 печатается, не пропадает', 'в спросе мешей 0' in CI.itog(0, 5, 0, 0)[0])
check('спрос неизвестен — фразы про спрос нет', 'в спросе' not in CI.itog(0, 5, None, 0)[0])

# 2. очередь пуста — «актуальны»
check('пусто при лимите 0: актуальны', CI.itog(0, 0, 0, 0) == [ACT])
check('пусто при лимите 400: актуальны', CI.itog(400, 0, 0, 0) == [ACT])
check('счёт не удался, лимит 400, ничего не нашли: актуальны', CI.itog(400, None, None, 0) == [ACT])

# 3. лимит больше очереди / равен — как сейчас (ничего не добавляем)
check('лимит 400, взято 10, ждут 10 — тихо', CI.itog(400, 10, 3, 10) == [])
check('лимит равен очереди — тихо', CI.itog(10, 10, 1, 10) == [])

# 4. лимит меньше очереди — информационная строка (без «!»: не пугать каждое утро)
r = CI.itog(400, 1500, 200, 400)
check('лимит 400, ждут 1500, взято 400: остаётся 1100', 'ждут ещё 1100' in r[0] and 'взято 400' in r[0], str(r))
check('лимит меньше очереди: DIGEST без «!»', len(r) == 2 and r[1].startswith('DIGEST:') and not r[1].startswith('DIGEST:!'), str(r))
check('граница: ждут на единицу больше взятого — строка есть', len(CI.itog(5, 6, 0, 5)) == 2)

# 5. счёт не удался при лимите 0 — не лжём «актуальны»
r = CI.itog(0, None, None, 0)
check('лимит 0 + счёт не удался: WARN, не «актуальны»', len(r) == 1 and r[0].startswith('WARN:cutout:') and ACT not in r[0], str(r))
check('взято что-то и счёт не удался — тихо', CI.itog(400, None, None, 7) == [])

# 6. запрос ждущих: те же условия, что у todo, без лимита; версия оценщика экранируется
s = CI.sql_ozhidayut('a1', q)
check('запрос: версия оценщика передана', "a.assessor_version = 'a1'" in s, s)
check('запрос: без limit', 'limit' not in s.lower(), s)
check('запрос: только фото с хешем', 'c.source_sha is not null' in s)
check('запрос: «в спросе» = mesh_demand wanted', "d.status = 'wanted'" in s and 'mesh_demand' in s)
check('запрос: отсутствие оценки той же версии', 'not exists' in s and 'photo_assessment' in s)

# 7. разбор ответа db()
check('разбор: две цифры', CI.razobrat([['256', '69']]) == (256, 69))
check('разбор: пустой ответ — None', CI.razobrat([]) is None)
check('разбор: мусор — None', CI.razobrat([['x', 'y']]) is None)
check('разбор: одна колонка — None', CI.razobrat([['5']]) is None)

# 7б. когда считать ждущих (заглушка базы): взято меньше лимита — запрос не нужен; ничего не взято / упёрлись в лимит — нужен; сбой — WARN и (None, None)
import contextlib  # noqa: E402
import io  # noqa: E402

calls = []


def db_ok(sql):
    calls.append(sql)
    return [['256', '69']]


def db_boom(sql):
    raise RuntimeError('psql: нет контейнера')


calls.clear()
check('считать не надо: взято 5 из 400 — ждут 5, запроса нет', CI.ozhidayut(5, 400, 'a1', db_ok, q) == (5, None) and not calls)
calls.clear()
check('ничего не взято при лимите 0 — запрос, ждут 256 из них 69 в спросе', CI.ozhidayut(0, 0, 'a1', db_ok, q) == (256, 69) and len(calls) == 1)
calls.clear()
check('упёрлись в лимит (взято = лимит) — запрос', CI.ozhidayut(400, 400, 'a1', db_ok, q) == (256, 69) and len(calls) == 1)
calls.clear()
check('ничего не взято при лимите 400 — запрос (проверка, что правда пусто)', CI.ozhidayut(0, 400, 'a1', db_ok, q) == (256, 69) and len(calls) == 1)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rb = CI.ozhidayut(0, 0, 'a1', db_boom, q)
check('сбой базы — (None, None) и WARN, ночь не падает', rb == (None, None) and buf.getvalue().startswith('WARN:cutout:') and 'RuntimeError' in buf.getvalue(), buf.getvalue())
check('мусор в ответе базы — (None, None)', CI.ozhidayut(0, 0, 'a1', lambda s: [['x']], q) == (None, None))

# 8. cutout_sync.main действительно вызывает итог (модуль тянет torch — в CI не импортируется, проверяем текстом)
src = open(os.path.join(SCOUT, 'cutout_sync.py'), encoding='utf-8').read()
check('cutout_sync импортирует cutout_itog', 'import cutout_itog' in src)
check('cutout_sync: итог зовётся в обеих ветках (пусто и после прогона)', src.count('CI.itog(DAILY_MAX, zhdut, v_sprose, n_vzyato)') == 2, str(src.count('CI.itog(')))
check('cutout_sync: ждущих считает CI.ozhidayut с лимитом и версией оценщика', 'CI.ozhidayut(n_vzyato, DAILY_MAX, PRE.ASSESSOR_VERSION, db, q)' in src)
check('cutout_sync: после прогона итог — в безусловной ветке else (не elif/if)', '\n    else:\n        for s in CI.itog(DAILY_MAX, zhdut, v_sprose, n_vzyato):' in src)
check('cutout_sync: в пустом прогоне итог — в ветке else «нет маски в работе нет»', '        else:       # Z4399' in src and "            print('масок нет — вырезка ждёт следующего прогона')" in src)
MARK = '# Комнаты — после гостиной, своим лимитом'
check('cutout_sync: итог до ветки комнат — не после', MARK in src and src.index('CI.ozhidayut(') < src.index(MARK) and src.rindex('CI.itog(') < src.index(MARK))
check('прежняя ложная строка осталась только как ветка итога, а не безусловно', src.count("'вырезки актуальны — считать нечего' if not vse") == 0)

print('\nпровалов:', fails)
sys.exit(1 if fails else 0)
