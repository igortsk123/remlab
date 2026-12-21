#!/usr/bin/env python3
"""Тесты НАБОРА SALAD (kit_driver.py, kit_worker.py) БЕЗ сети, денег и GPU + СТОРОЖ ВСЕГО РЕПОЗИТОРИЯ (T-20261121-178/2).
Запуск: python3 tools/scout/salad/tests_kit.py

Сторож: (1) каждый воркер с HTTP-сервером (`tools/scout/**/worker*.py`, `*_worker.py`) идёт через `kit_worker` (сервер на `::`) или слушает `::` своим сокетом; (2) каждый драйвер платных проб
(зовёт `BR.stop_and_verify(`) импортирует `kit_driver`. Исключения — только в `kit-allow.txt`, строка `worker|driver <путь>  # причина`. Новая проба или воркер мимо набора роняют тест (уроки 724, 748, 754, 755…)."""
from __future__ import annotations

import ast
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, HERE)
sys.path.append(SCOUT)
import remlab_tmp  # noqa: E402  временное теста — на диске, папка убирается при выходе (T-20261107-13)
remlab_tmp.use('tests_kit')
import kit_driver as KD  # noqa: E402
import kit_worker as KW  # noqa: E402

FAILS: list[str] = []


def ok(cond, msg):
    print(('ok   ' if cond else 'FAIL ') + msg)
    if not cond:
        FAILS.append(msg)


# ================================================================ ДРАЙВЕР
# --- образ: digest и размер
D = 'sha256:' + 'a' * 64
ok(KD.check_image('ghcr.io/o/n:tag')[0] is False and 'digest' in KD.check_image('ghcr.io/o/n:tag')[1], 'образ по тегу — отказ (ADR-0137)')
ok(KD.check_image('')[0] is False, 'пустой образ — отказ')
GIB = 2 ** 30


def getter_for(layers_gib, index=False, arch='amd64'):
    """Образ с меткой действующей печати рецепта (Z103/1: без метки — отказ всегда, проверка размера — отдельно)."""
    seal = json.load(open(KD.RECIPE_PATH, encoding='utf-8'))['_seal']

    def get(path, headers):
        if '/blobs/' in path:
            return {'config': {'Labels': {KD.RECIPE_LABEL: seal}}}
        if index and '/manifests/' + D in path:
            return {'manifests': [{'platform': {'os': 'linux', 'architecture': 'arm64'}, 'digest': 'sha256:b' * 1}, {'platform': {'os': 'linux', 'architecture': arch}, 'digest': 'sha256:' + 'c' * 64}]}
        return {'config': {'size': 1000, 'digest': 'sha256:' + 'e' * 64}, 'layers': [{'size': int(g * GIB)} for g in layers_gib]}
    return get


r = KD.check_image(f'ghcr.io/o/n@{D}', None, getter=getter_for([2.0, 4.8]), recipe_mode='warn')
ok(r[0] and abs(r[2] - 6.8) < 0.01, f'образ 6,8 ГиБ по digest годится ({r[1]})')
r = KD.check_image(f'ghcr.io/o/n@{D}', None, getter=getter_for([20, 12]), recipe_mode='warn')
ok(r[0] and r[2] == 32.0, 'образ 32 ГиБ — годится (предел 35, как у Salad и в ADR-0137)')
r = KD.check_image(f'ghcr.io/o/n@{D}', None, getter=getter_for([20, 16]))
ok(not r[0] and '35' in r[1] and r[2] == 36.0, 'образ 36 ГиБ — отказ с причиной (больше 35)')
r = KD.check_image(f'ghcr.io/o/n@{D}', None, getter=getter_for([1, 2], index=True), recipe_mode='warn')
ok(r[0] and r[2] == 3.0, 'мультиархитектурный индекс: берём linux/amd64')
r = KD.check_image(f'ghcr.io/o/n@{D}', None, getter=getter_for([1, 2], index=True, arch='s390x'))
ok(not r[0] and 'amd64' in r[1], 'в индексе нет amd64 — отказ')


def boom(path, headers):
    raise OSError('нет сети')


r = KD.check_image(f'ghcr.io/o/n@{D}', None, getter=boom)
ok(not r[0] and 'не прочитан' in r[1], 'манифест не прочитан — НЕ запускаем (платное без проверки размера нельзя)')
ok(KD.split_image(f'ghcr.io/igortsk123/mesh-x@{D}') == ('ghcr.io', 'igortsk123/mesh-x', D), 'разбор имени образа: реестр, репозиторий, digest')

# --- рецепт образа: метка remlab.recipe (T-20261212-14)
SEAL = json.load(open(KD.RECIPE_PATH, encoding='utf-8'))['_seal']


def labelled(label, gib=2.0, broken=False):
    def get(path, headers):
        if '/blobs/' in path:
            if broken:
                raise OSError('нет сети')
            return {'config': {'Labels': {KD.RECIPE_LABEL: label} if label else None}}
        return {'config': {'size': 1000, 'digest': 'sha256:' + 'd' * 64}, 'layers': [{'size': int(gib * GIB)}]}
    return get


def recipe(getter, mode):
    return KD.check_image(f'ghcr.io/o/n@{D}', None, getter=getter, recipe_mode=mode)


r = recipe(labelled(SEAL), 'refuse')
ok(r[0] and 'совпала' in r[1], 'метка = печати рецепта — годится и при отказе')
for name, getter, word in (('старая печать', labelled('0' * 64), 'старая'), ('больше 33 ГиБ', labelled(SEAL, gib=34), '33')):
    refused, warned = recipe(getter, 'refuse'), recipe(getter, 'warn')
    ok(not refused[0] and word in refused[1], f'{name}: при refuse — отказ')
    ok(warned[0] and word in warned[1] and 'ПРЕДУПРЕЖДЕНИЕ' in warned[1], f'{name}: при warn — запуск с предупреждением')
for name, getter, word in (('нет метки', labelled(None), 'нет метки'), ('метка не читается', labelled(SEAL, broken=True), 'не прочитал')):
    for mode in ('refuse', 'warn'):                                  # Z103/1 (владелец TG 3914): печати нет вовсе — отказ при любом режиме
        r = recipe(getter, mode)
        ok(not r[0] and word in r[1], f'{name}: при {mode} — отказ (печати нет — платно не запускаем)')

# --- Z103/1: старые образы без метки — только по замороженному списку; список только убавляют
LEGACY = json.load(open(os.path.join(os.path.dirname(KD.RECIPE_PATH), 'salad-groups.json'), encoding='utf-8'))['image_recipe']['starye_bez_metki']
LEGACY_FROZEN = {
    'sha256:86ea0ac4', 'sha256:b6a74675', 'sha256:bb42eb56', 'sha256:f9a9ad6d', 'sha256:38990c38', 'sha256:3d554a2a',
    'sha256:a87e59f4', 'sha256:cc1e0088', 'sha256:ebb06d87', 'sha256:0b7c855d', 'sha256:d7beac21'}
ok(len(LEGACY) <= 11 and {x.split('@')[-1][:15] for x in LEGACY} <= LEGACY_FROZEN,
   f'старые без метки: только из замороженных 11, новых не добавлять (есть {len(LEGACY)})')
if LEGACY:
    _leg = LEGACY[0]
    _r = KD.check_image(f'ghcr.io/o/n@{_leg}', None, getter=labelled(None), recipe_mode='warn')
    ok(_r[0] and 'ПРЕДУПРЕЖДЕНИЕ' in _r[1] and 'starye_bez_metki' in _r[1], f'образ из списка старых без метки — при warn запуск с предупреждением ({_r[1][:80]})')
    ok(not KD.check_image(f'ghcr.io/o/n@{_leg}', None, getter=labelled(None), recipe_mode='refuse')[0], 'образ из списка старых — при refuse отказ')

# --- Z103/1: флаг докачки на ноде (*_FETCH) — отказ ДО денег
ok(KD.fetch_flags({'env': {'PIXTEX_K6_FETCH': '1', 'X_FETCH': '0', 'HF_HUB_OFFLINE': '1'}}) == ['PIXTEX_K6_FETCH'], 'флаг докачки в env: включённый — найден, «0» — нет')
ok(KD.fetch_flags({'command': ['bash', '-c', 'env PIXTEX_D3D_FETCH=1 python3 /app/w.py']}) == ['PIXTEX_D3D_FETCH'], 'флаг докачки в команде')
ok(KD.fetch_flags({'env': {'A': 'b'}, 'command': ['python3', 'w.py']}) == [], 'без флагов — пусто')
_body = {'container': {'environment_variables': {'PIXTEX_K6_FETCH': '1'}, 'command': ['python3', 'w.py']}}
ok('PIXTEX_K6_FETCH' in KD.group_fetch_refusal(_body) and 'Р2' in KD.group_fetch_refusal(_body), 'тело группы с флагом докачки — причина отказа')
ok(KD.group_fetch_refusal({'container': {'command': ['x' * 3000 + ' Z_FETCH=1']}}) == '', 'исходник воркера в команде (длинная строка) не разбирается')
_seen = []
_r = KD.api_retry(type('M', (), {})(), '', 'POST', _body, 'trial-fetch', say_fn=lambda *a: _seen.append(a), sleep=lambda s: None)
ok(_r[0] == KD.CEILING_REFUSED and 'PIXTEX_K6_FETCH' in str(_r[1]), f'api_retry: группу с флагом докачки не создаёт ({_r[0]})')
_c, _resp, _info = KD.post_job(None, '/generate', {'env': {'PIXTEX_K6_FETCH': '1'}}, '/job/1', say_fn=lambda *a: None)
ok(_c == 400 and _resp.get('fetch_refused') and _info is None, 'post_job: задание с флагом докачки не уходит на ноду')
import tempfile as _tf  # noqa: E402
with _tf.TemporaryDirectory() as _d:                                    # исключение — только записью советника в ЗАПЕЧАТАННОМ рецепте
    _p = os.path.join(_d, 'r.json')
    _txt = open(KD.RECIPE_PATH, encoding='utf-8').read()
    _rec = json.loads(_txt)
    _rec['isklyucheniya_seti'] = [{'flag': 'PIXTEX_K6_FETCH', 'pochemu': 'проба', 'sovetnik': 'otvet-0'}]
    json.dump(_rec, open(_p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    ok(KD.net_exception_flags(_p) == set(), 'исключение, вписанное руками без печати, — не действует')
    import importlib.util as _iu
    _sp = _iu.spec_from_file_location('conveyor_seal', os.path.join(os.path.dirname(os.path.abspath(KD.__file__)), '..', '..', 'ops', 'conveyor_seal.py'))
    _seal = _iu.module_from_spec(_sp)
    _sp.loader.exec_module(_seal)
    _seal.dump_sealed(_rec, _p)
    ok(KD.net_exception_flags(_p) == {'PIXTEX_K6_FETCH'}, 'исключение в запечатанном рецепте с pochemu и sovetnik — действует')
import tempfile as _tf  # noqa: E402
with _tf.TemporaryDirectory() as _d:                        # прежняя печать из _godnye (совет 302 P2) — не «старая»
    _r = dict(json.load(open(KD.RECIPE_PATH, encoding='utf-8')), _godnye=['1' * 64])
    _p = os.path.join(_d, 'r.json')
    json.dump(_r, open(_p, 'w', encoding='utf-8'), ensure_ascii=False)
    _old, KD.RECIPE_PATH = KD.RECIPE_PATH, _p
    try:
        ok(recipe(labelled('1' * 64), 'refuse')[0], 'печать из _godnye — годится')
        ok(not recipe(labelled('2' * 64), 'refuse')[0], 'печать не из списка — старая, отказ')
    finally:
        KD.RECIPE_PATH = _old
ok(not recipe(labelled(None), 'refuze')[0], 'опечатка в режиме не выключает замок: всё, что не warn, — отказ')
ok(KD.salad_rules('image_recipe').get('mode') in ('warn', 'refuse'), 'режим замка задан в rules/salad-groups.json')

# --- heavy-slot --prio 2
with tempfile.TemporaryDirectory() as proc:
    def holder(pid, args):
        os.makedirs(os.path.join(proc, str(pid)), exist_ok=True)
        open(os.path.join(proc, str(pid), 'cmdline'), 'wb').write(b'\0'.join(a.encode() for a in args) + b'\0')

    holder(111, ['python3', 'heavy_slot.py', 't', '--prio', '2', '--cores', '1', '--', 'x'])
    holder(222, ['python3', 'heavy_slot.py', 't', '--prio', '1', '--', 'x'])
    holder(333, ['python3', 'heavy_slot.py', 't', '--cores', '1', '--', 'x'])
    holder(444, ['python3', 'heavy_slot.py', 't', '--prio=2', '--', 'x'])

    def slot(env):
        try:
            KD.require_slot(2, env, proc)
            return None
        except KD.SlotRefused as exc:
            return str(exc)

    ok(slot({'HEAVY_SLOT_HELD': '111'}) is None, 'слот: под heavy-slot --prio 2 — можно')
    ok(slot({'HEAVY_SLOT_HELD': '444'}) is None, 'слот: --prio=2 — можно')
    ok('приоритетом' in (slot({'HEAVY_SLOT_HELD': '222'}) or ''), 'слот: --prio 1 — отказ')
    ok('приоритетом' in (slot({'HEAVY_SLOT_HELD': '333'}) or ''), 'слот: без --prio — отказ')
    ok('HEAVY_SLOT_HELD' in (slot({}) or ''), 'слот: вне heavy-slot — отказ')
    ok('no-slot' in (slot({'HEAVY_SLOT_HELD': '111', 'HEAVY_SLOT_NOSLOT': '9'}) or ''), 'слот: --no-slot (мимо очереди) — отказ')
    ok('не найден' in (slot({'HEAVY_SLOT_HELD': '999'}) or ''), 'слот: держатель не найден (чужое окружение) — отказ')


# --- общие фейки Salad
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class FakeMG:
    API = 'https://x/projects/p/containers'

    def __init__(self, script=None, listed_after=0):
        self.script, self.calls, self.created, self.listed_after = list(script or []), [], False, listed_after

    def api(self, path, method='GET', body=None):
        self.calls.append((method, path))
        if self.script and self.script[0][0] == (method, path):
            return self.script.pop(0)[1]
        if method == 'POST' and path == '':
            self.created = True
            return 201, {}
        if method == 'GET' and path.startswith('/'):
            return (200, {'current_state': {'status': 'stopped'}}) if self.created else (404, {})
        return 202, {}


class FakeBR:
    def __init__(self):
        self.stopped = 0

    def group_state(self, name):
        return 200, 'stopped', 1

    def stop_and_verify(self, name):
        self.stopped += 1
        return True


# --- api_retry
clk = Clock()
mg = FakeMG([(('POST', ''), (504, {})), (('POST', ''), (201, {}))])
code, _, n = KD.api_retry(mg, '', 'POST', {'a': 1}, 'g', lambda *a: None, clk.sleep)
ok(code == 201 and n == 1, 'api_retry: 504 → повтор → 201')
mg = FakeMG([(('POST', ''), (504, {}))])
mg.created = True                                              # группа уже есть, хотя ответ 504
code, _, n = KD.api_retry(mg, '', 'POST', {'a': 1}, 'g', lambda *a: None, clk.sleep)
ok(code == 201 and n == 0 and mg.calls.count(('POST', '')) == 1, 'api_retry: 504, но группа уже создана — не создаём второй раз')
mg = FakeMG([(('POST', '/g/start'), (503, {}))] * 9)
code, _, n = KD.api_retry(mg, '/g/start', 'POST', None, 'g', lambda *a: None, clk.sleep, {'retries': 3, 'status_codes': [503], 'pauses_s': [1]})
ok(code == 503 and n == 3, 'api_retry: сбой не уходит — после лимита отдаём код')


# --- T-20261123-03/1: 504/503/обрыв на create и start (ночь 22→23.11: 504 → повтор → 400 name_conflict, машина без присмотра)
class LagMG:
    """Salad с отставанием списка: после create группа видна по имени только через `lag` запросов GET; create поверх существующей — 400 name_conflict.
    `posts` — ответы на POST создания по порядку (None = «вызови настоящее создание»), `created_on` — какие по счёту POST реально создали группу (504 мог создать)."""
    API = 'https://x/projects/p/containers'

    def __init__(self, posts, created_on=(), lag=0, starts=(), state='stopped'):
        self.posts, self.created_on, self.lag, self.starts, self.state = list(posts), set(created_on), lag, list(starts), state
        self.calls, self.n_post, self.exists, self.gets_since = [], 0, False, 0

    def api(self, path, method='GET', body=None):
        self.calls.append((method, path))
        if method == 'POST' and path == '':
            self.n_post += 1
            if self.exists:
                return 400, {'type': 'name_conflict', 'title': 'Bad Request', 'status': 400}
            if self.n_post in self.created_on:
                self.exists, self.gets_since = True, 0
            r = self.posts.pop(0) if self.posts else (201, {})
            if r[0] < 300:
                self.exists, self.gets_since = True, 0
            return r
        if method == 'POST':
            r = self.starts.pop(0) if self.starts else (202, {})
            return r
        if method == 'GET' and path.startswith('/'):
            if not self.exists:
                return 404, {}
            self.gets_since += 1
            return (200, {'current_state': {'status': self.state}}) if self.gets_since > self.lag else (404, {})
        return 200, {}

    def posts_made(self):
        return self.calls.count(('POST', ''))


def logged(rules=None, mg=None, path='', method='POST', body=None):
    said, slept, cnt = [], [], {}
    clk_ = Clock()

    def sl(s):
        slept.append(s)
        clk_.sleep(s)
    code, resp, n = KD.api_retry(mg, path, method, {'a': 1} if body is None and path == '' else body, 'g', lambda *a: said.append(' '.join(str(x) for x in a)), sl, rules, cnt)
    return code, resp, n, cnt, said, slept


# 504 → поиск по имени находит группу → подхват, второго create нет
mg = LagMG([(504, {})], created_on=(1,))
code, _, n, cnt, said, slept = logged(mg=mg)
ok(code == 201 and mg.posts_made() == 1 and cnt.get('adopted_after_504') == 1 and not cnt.get('retries_create'), '504 на create → GET по имени нашёл → подхват, второй create НЕ вызван; adopted_after_504=1')
ok(any('подхватываю' in s for s in said), 'подхват записан строкой в журнал')
# 504, группа появилась в списке не сразу (отставание) — ещё проба поиска, всё равно подхват
mg = LagMG([(504, {})], created_on=(1,), lag=2)
code, _, n, cnt, said, slept = logged(mg=mg)
ok(code == 201 and mg.posts_made() == 1 and cnt.get('adopted_after_504') == 1, '504 + список отстаёт на 2 запроса → поиск повторяется, группа подхвачена, второго create нет')
# 504 → группы нет → ровно один повтор create
mg = LagMG([(504, {}), (201, {})])
code, _, n, cnt, said, slept = logged(mg=mg)
ok(code == 201 and mg.posts_made() == 2 and n == 1 and cnt.get('retries_create') == 1 and not cnt.get('adopted_after_504'), '504 → GET пусто → один повтор create → 201; retries_create=1')
ok(any('повтор 1' in s for s in said), 'повтор create записан строкой в журнал')
# 504 дважды и группы нет → один повтор, дальше отказ (не бесконечно)
mg = LagMG([(504, {}), (504, {}), (504, {})])
code, _, n, cnt, said, slept = logged(mg=mg)
ok(code == 504 and mg.posts_made() == 2 and cnt.get('retries_create') == 1, '504, 504 и группы нет → ровно один повтор, затем отказ 504')
# ночной сбой: 504 создал группу, список отстаёт дольше проб поиска → повтор → 400 name_conflict → ищем снова → подхват
mg = LagMG([(504, {})], created_on=(1,), lag=3)
code, _, n, cnt, said, slept = logged(mg=mg)
ok(code == 201 and mg.posts_made() == 2 and cnt.get('retries_create') == 1 and cnt.get('adopted_after_504') == 1, 'ночь 22→23.11: 504 создал группу, GET не видел, повтор → name_conflict → поиск → подхват (а не create_http_400)')
# name_conflict без предшествующего 504 — чужая/старая группа: НЕ подхватываем
mg = LagMG([(400, {'type': 'name_conflict'})])
code, _, n, cnt, said, slept = logged(mg=mg)
ok(code == 400 and n == 0 and not cnt and mg.posts_made() == 1, 'name_conflict без 504 — отказ без подхвата и повторов')
# 503 → пауза из правил → повтор → успех
mg = LagMG([(503, {}), (201, {})])
code, _, n, cnt, said, slept = logged(mg=mg)
ok(code == 201 and mg.posts_made() == 2 and cnt.get('retries_create') == 1 and slept[:1] == [float(KD.api_rules()['pauses_s'][0])], '503 на create → пауза из rules/salad-groups.json → один повтор → 201')
# 503 дважды → понятный отказ, группы нет
clk, mg, br = Clock(), LagMG([(503, {'x': 1}), (503, {'x': 1}), (503, {'x': 1})]), FakeBR()
summ: dict = {}
good, t_start, why = KD.create_and_start(mg, br, 'g', {}, lambda *a: None, clk.sleep, clk, wait_s=300, counters=summ)
ok(not good and why == 'create_http_503' and mg.posts_made() == 2 and ('POST', '/g/start') not in mg.calls and br.stopped == 0 and summ.get('retries_create') == 1, '503 дважды → отказ create_http_503, группы нет, /start не зовём, гасить нечего')
# 400/401 — без повторов
for bad in (400, 401, 403):
    mg = LagMG([(bad, {'e': 1})])
    code, _, n, cnt, said, slept = logged(mg=mg)
    ok(code == bad and n == 0 and mg.posts_made() == 1 and not cnt and not slept, f'{bad} на create — без повторов и пауз')
# обрыв/таймаут сокета: MG.api бросает исключение → код 599, поиск по имени, подхват
class BrokenMG(LagMG):
    def api(self, path, method='GET', body=None):
        if method == 'POST' and path == '' and not self.exists:
            self.exists = True
            self.calls.append((method, path))
            self.n_post += 1
            raise TimeoutError('timed out')
        return super().api(path, method, body)


mg = BrokenMG([])
code, _, n, cnt, said, slept = logged(mg=mg)
ok(code == 201 and mg.posts_made() == 1 and cnt.get('adopted_after_504') == 1, 'таймаут ответа на create (исключение сокета) → не падаем, ищем группу → подхват')
class DeadMG(LagMG):
    def api(self, path, method='GET', body=None):
        self.calls.append((method, path))
        raise OSError('no route')


mg = DeadMG([])
code, _, n, cnt, said, slept = logged(mg=mg)
ok(code == KD.NO_ANSWER and code >= 300 and cnt.get('retries_create') == 1, 'нет связи совсем → код 599 (≥300: не «успех»), один повтор, без исключения наружу')
# старт: 503 → один повтор → 202; 504 на старте при уже идущей группе → подхват
mg = LagMG([], starts=[(503, {}), (202, {})])
mg.exists = True
code, _, n, cnt, said, slept = logged(mg=mg, path='/g/start', body=None)
ok(code == 202 and n == 1 and cnt.get('retries_start') == 1, '503 на старте → один повтор → 202; retries_start=1')
mg = LagMG([], starts=[(504, {})], state='deploying')
mg.exists = True
code, _, n, cnt, said, slept = logged(mg=mg, path='/g/start', body=None)
ok(code == 202 and mg.calls.count(('POST', '/g/start')) == 1 and cnt.get('adopted_after_504') == 1, '504 на старте, группа уже deploying → подхват, второй /start не шлём')
# сирота: create отказал (504, 504), но группа к проверке уже видна → гасим с проверкой, а не «stop_verified: true» вслепую
class LateMG(LagMG):
    """Группа становится видна только после трёх проб поиска за вторым 504 (на 4-й GET — это уже проверка сирот)."""
    late_gets = 0

    def api(self, path, method='GET', body=None):
        if method == 'GET' and path.startswith('/') and self.n_post >= 2:
            self.late_gets += 1
            if self.late_gets > 3:
                self.exists = True
                self.gets_since = 99
        return super().api(path, method, body)


clk, mg, br = Clock(), LateMG([(504, {}), (504, {})]), FakeBR()
summ = {}
good, t_start, why = KD.create_and_start(mg, br, 'g', {}, lambda *a: None, clk.sleep, clk, wait_s=300, counters=summ)
ok(not good and why.startswith('create_http_') and br.stopped == 1 and summ.get('orphans_stopped') == 1 and summ.get('orphan_stop_verified') is True, 'create отказал, но группа появилась → гасим с проверкой (сирот нет), orphans_stopped=1')
# правила — данные, а не числа в коде
r_ = KD.api_rules()
ok(all(k in KD.salad_rules('api_retry') for k in ('retries', 'status_codes', 'pauses_s', 'timeout_codes', 'lookup_pauses_s', 'timeout_retries')) and r_['retries'] == 1 and 504 in r_['timeout_codes'], 'правила повтора лежат в rules/salad-groups.json → api_retry (1 повтор, 504 — через поиск по имени)')
# счётчики итога
ok(all(k in KD.API_COUNTERS for k in ('retries_create', 'adopted_after_504')), 'счётчики итога retries_create и adopted_after_504 заведены в API_COUNTERS (summary + строка ИТОГ)')

# --- create_and_start
clk, mg, br = Clock(), FakeMG([(('POST', '/g/start'), (400, {}))] * 3 + [(('POST', '/g/start'), (202, {}))]), FakeBR()
good, t_start, why = KD.create_and_start(mg, br, 'g', {}, lambda *a: None, clk.sleep, clk, wait_s=2400)
ok(good and mg.calls.count(('POST', '/g/start')) == 4, 'старт: HTTP 400 на большой образ — ждём и повторяем, потом 202 (e022e305)')
clk, mg, br = Clock(), FakeMG([(('POST', '/g/start'), (400, {}))] * 999), FakeBR()
good, t_start, why = KD.create_and_start(mg, br, 'g', {}, lambda *a: None, clk.sleep, clk, wait_s=300)
ok(not good and why == 'start_http_400', 'старт: 400 дольше потолка ожидания — отказ start_http_400')
clk, mg, br = Clock(), FakeMG([(('POST', ''), (500, {'e': 1}))]), FakeBR()
good, t_start, why = KD.create_and_start(mg, br, 'g', {}, lambda *a: None, clk.sleep, clk, wait_s=300)
ok(not good and why == 'create_http_500' and ('POST', '/g/start') not in mg.calls, 'создание: 500 — группа не создана, /start не зовём (урок 755)')


class NeverStopped(FakeBR):
    def group_state(self, name):
        return 200, 'pending', 1


clk, mg, br = Clock(), FakeMG(), NeverStopped()
good, t_start, why = KD.create_and_start(mg, br, 'g', {}, lambda *a: None, clk.sleep, clk, wait_s=120)
ok(not good and why == 'create_wait_timeout', 'образ не готовится дольше потолка — отказ, /start не зовём')

# --- Watch: чистые решения
w = KD.Watch(t_start=0, price=0.6, probe_cap=1.0, cap=4.0, max_min=120, running_min=30, start_min=20, health_min=8, ready_min=30, stall_min=5)
ins_run = [{'state': 'running', 'started': False}]
ok(w.money_time(100, []) == (None, ''), 'Watch: нода ещё не выдана — ждём')
ok(w.money_time(31 * 60, [])[0] == 'no_machine', 'Watch: 30 мин без ноды — no_machine')
w = KD.Watch(0, 0.6, 1.0, 4.0)
w.money_time(60, ins_run)
ok(w.run_since == 60 and w.events[0][0] == 'to_first_running_s', 'Watch: running отмечен')
ok(w.health(60 + 21 * 60, ins_run, 503, {})[0] == 'no_start', 'Watch: 20 мин running, контейнер не запущен — no_start')
w.money_time(200, [{'state': 'running', 'started': True}])
ok(w.started_since == 200, 'Watch: started отмечен')
ok(w.health(200 + 9 * 60, ins_run, 503, {})[0] == 'no_health', 'Watch: 8 мин после started без /health — no_health')
w2 = KD.Watch(0, 0.6, 1.0, 4.0)
w2.money_time(10, ins_run)
ok(w2.money_time(10 + int(1.0 / 0.6 * 3600), ins_run)[0] == 'probe_cap', 'Watch: потолок пробы $1 — probe_cap')
w2.first_done = True
ok(w2.money_time(10 + int(1.0 / 0.6 * 3600), ins_run)[0] is None and w2.cap_now() == 4.0, 'Watch: после первого успеха действует общий потолок')
w3 = KD.Watch(0, 0.6, 9, 9, stall_min=5, stall_gb=0.05)
w3.money_time(0, [{'state': 'running', 'started': True}])
res = None
for i in range(40):
    res = w3.health(i * 10.0, ins_run, 200, {'phase': 'weights', 'root_gb': 1.0})
    if res[0]:
        break
ok(res[0] == 'download_stalled', 'Watch: докачка не растёт 5 мин — download_stalled')
w4 = KD.Watch(0, 0.6, 9, 9)
ok(w4.health(5, ins_run, 200, {'phase': 'broken', 'error': 'no kernel image'})[0] == 'warm_failed', 'Watch: воркер сломан — warm_failed')
ok(w4.health(6, ins_run, 200, {'phase': 'ready'})[1] == 'ready' and w4.ready_at == 6, 'Watch: ready отмечен')
w5 = KD.Watch(0, 0.6, 9, 9, ready_min=30)
w5.money_time(0, ins_run)
w5.health(1, ins_run, 200, {'phase': 'loading'})
ok(w5.health(31 * 60, ins_run, 200, {'phase': 'loading'})[0] == 'not_ready', 'Watch: 30 мин без готовности — not_ready')

# --- докачка весов
ok(KD.weights_slow([(0, 0), (600, 0.3)], 300, 0.5) == 0.3 / 10 * 1 or KD.weights_slow([(0, 0), (600, 0.3)], 300, 0.5) is not None, 'докачка: медленная — возвращает скорость')
ok(KD.weights_slow([(0, 0), (600, 20.0)], 300, 0.5) is None, 'докачка: быстрая — None')
ok(KD.weights_stalled([(i * 10.0, 3.0) for i in range(40)], 300, 0.05) and not KD.weights_stalled([(i * 10.0, i * 0.5) for i in range(40)], 300, 0.05), 'докачка: stalled = рост меньше порога')

# --- учёт денег
with tempfile.TemporaryDirectory() as tmp:
    p = os.path.join(tmp, 'sub', 'ledger.jsonl')
    ok(KD.ledger_append({'group': 'a', 'cost_usd_est': 0.2}, p) is None and KD.ledger_append({'group': 'b', 'cost_usd_est': 0.3}, p) is None, 'учёт: две строки записаны')
    ok(len(open(p).read().splitlines()) == 2 and abs(KD.ledger_total('', p) - 0.5) < 1e-9, 'учёт: сумма расходов')
    ok(KD.ledger_total('2999-01-01', p) == 0.0, 'учёт: окно по дате')
    ok(KD.ledger_window(86400, p) == (2, 0.5) and KD.ledger_line(86400, p) == 'пробы Salad за сутки: 2 шт ≈ $0.50', 'учёт: сводка за сутки для общего отчёта')
    ok(KD.ledger_window(86400, p, now=time.time() + 3 * 86400) == (0, 0.0) and KD.ledger_window(1, os.path.join(tmp, 'нет.jsonl')) == (0, 0.0), 'учёт: старше окна и нет файла — ноль')
    os.environ['SALAD_PROBE_LEDGER'] = '/proc/nope/x.jsonl'
    ok('учёт не записан' in (KD.ledger_append({'a': 1}) or ''), 'учёт: ошибка записи видна, а не глотается')
    del os.environ['SALAD_PROBE_LEDGER']

# --- тело группы
rd, st = KD.probes(8000)
ok(st['failure_threshold'] <= 20 and rd['http']['path'] == '/health', 'пробы: /health, failure_threshold ≤ 20 (иначе HTTP 400)')
ok(st['period_seconds'] == 10, 'стартовая проба: период 10 с (рецепт Hunyuan/TRELLIS.2 fast, урок 802), не 60')

# --- сверка архитектуры CUDA образа с картой до группы (урок 742)
ok(KD.card_arch('RTX 5090 (32 GB)') == '12.0' and KD.card_arch('RTX 4090 (24 GB)') == '8.9' and KD.card_arch('RTX 3090 (24 GB)') == '8.6' and KD.card_arch('Quadro Q') is None, 'карта → архитектура: 5090=12.0, 4090=8.9, 3090=8.6, незнакомая — None')
ok(KD.arch_refusal('RTX 5090 (32 GB)', ('12.0',)) == '' and KD.arch_refusal('RTX 5090 (32 GB)', ()) == '' and KD.arch_refusal('Quadro Q', ('8.9',)) == '', 'сверка: подходит / модель не заявила / карта незнакомая — без отказа')
ok('no kernel image' in KD.arch_refusal('RTX 5090 (32 GB)', ('8.9',)) and 'no kernel image' in KD.arch_refusal('RTX 3090 (24 GB)', ('8.9', '12.0')), 'сверка: образ под 8.9 на 5090/3090 — отказ ДО создания группы (урок 742)')
body = KD.group_body('g', 'img@sha256:x', 'low', 'cls', 8000, {'HF_TOKEN': 'S1', 'KIT_WORKER_Z': 'zzzz'}, {'basic': {'password': 'S2'}}, ['python'], work_type='ultratex')
ok(body['container']['resources']['gpu_classes'] == ['cls'] and body['autostart_policy'] is False and body['restart_policy'] == 'never' and body['replicas'] == 1, 'группа: 1 нода, без автостарта и перезапуска')
import contextlib  # noqa: E402
import io  # noqa: E402
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    KD.safe_print(body)
ok('S1' not in buf.getvalue() and 'S2' not in buf.getvalue() and 'zzzz' not in buf.getvalue(), 'печать тела: секреты и код воркера скрыты')

# ================================================================ ВОРКЕР
class Ping(KW.KitHandler):
    def handle_get(self, path):
        if path == '/x':
            self.send_json(200, {'x': 1})
            return True
        return False


def http(url, method='GET'):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method=method), timeout=5) as r:
            return r.status, json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        return e.code, {}
    except Exception:                                          # noqa: BLE001
        return None, {}


state, stop = KW.State(), threading.Event()
wd = KW.Watchdog(1e9, 1e9)
with tempfile.TemporaryDirectory() as root:
    open(os.path.join(root, 'w.bin'), 'wb').write(b'0' * 2 ** 20)
    H = Ping.bind(state, wd, stop, 'v-test', root_dir=root, health_extra=lambda: {'extra': 7}, engine='E')
    ok(H.engine == 'E', 'bind: дополнительные атрибуты класса')
    srv = KW.make_server(0, H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if socket.has_ipv6:
        c6, h6 = http(f'http://[::1]:{port}/health')
        ok(c6 == 200 and h6['phase'] == 'weights' and h6['version'] == 'v-test' and h6['extra'] == 7, 'воркер отвечает по IPv6 (::1): /health с фазой, версией, расширением')
    c4, h4 = http(f'http://127.0.0.1:{port}/health')
    ok(c4 == 200 and h4['root_gb'] is not None and 'cuda' in h4 and h4['root_gb'] > 0, 'и по IPv4; в /health root_gb (ход докачки) и cuda')
    ok(http(f'http://127.0.0.1:{port}/x') == (200, {'x': 1}) and http(f'http://127.0.0.1:{port}/nope')[0] == 404, 'пути модели через handle_get, чужие — 404')
    ok(http(f'http://127.0.0.1:{port}/shutdown', 'POST')[0] == 200 and stop.wait(3), '/shutdown выставляет остановку')      # ответ уходит ДО stop.set() (процесс не должен умереть, не отдав 200) — ждём флаг, а не читаем сразу (плавающий тест под нагрузкой, 21.11)
    srv.shutdown()
    srv.server_close()
ok(KW.make_server(0, Ping, host='0.0.0.0').address_family == socket.AF_INET, 'явный 0.0.0.0 остаётся IPv4 (только для тестов)')


# --- ход задания в /health
class OutOfMemoryError(RuntimeError):                          # как torch.OutOfMemoryError: распознаём по имени класса, torch не нужен
    pass


ok(KW.fatal_cuda(RuntimeError('CUDA out of memory. Tried to allocate 2.00 GiB')) and KW.fatal_cuda(OutOfMemoryError('x')) and KW.fatal_cuda(RuntimeError('!handles_.at(i) INTERNAL ASSERT FAILED at CUDACachingAllocator.cpp:432')),
   'fatal_cuda (урок 744): CUDA OOM и INTERNAL ASSERT аллокатора — фатально (аллокатор испорчен), воркер broken и драйвер гасит ноду')
ok(not KW.fatal_cuda(ValueError('что-то другое')) and not KW.fatal_cuda(RuntimeError('out of memory in the cache of regex')), 'fatal_cuda: посторонняя ошибка и «out of memory» без CUDA — не фатально')
sj = KW.State()
ok(sj.job_view() is None, 'ход задания: заданий нет — job = None')
sj.begin_job('j1')
sj.step('te')
sj.step('te')                                                  # тот же шаг повторно — не плодит записей
sj.step('dit')
v = sj.job_view()
ok(v['id'] == 'j1' and v['step'] == 'dit' and [d[0] for d in v['done']] == ['старт', 'te'] and v['elapsed_s'] >= 0, f'ход задания: шаг и пройденные шаги ({v})')
ok('cores_now' in v, 'ход задания: поле cores_now есть (ядра CPU процесса, None до первого интервала)')
sj._cpu = (time.time() - 10.0, sum(os.times()[:2]) - 5.0)       # 10 с назад процесс имел на 5 с CPU меньше → ≈0,5 ядра + то, что реально жгли с тех пор
v2 = sj.job_view()
ok(isinstance(v2['cores_now'], float) and 0.4 <= v2['cores_now'] <= 8.0, f'ход задания: cores_now = CPU-секунды процесса / секунды интервала ({v2["cores_now"]})')
sj.end_job()
ok(sj.job_view() is None, 'ход задания: после конца — None')
with tempfile.TemporaryDirectory() as root2:
    sj2 = KW.State()
    sj2.begin_job('j2')
    sj2.step('vae')
    srv2 = KW.make_server(0, Ping.bind(sj2, KW.Watchdog(1e9, 1e9), threading.Event(), 'v', root_dir=root2))
    threading.Thread(target=srv2.serve_forever, daemon=True).start()
    c, h = http(f'http://127.0.0.1:{srv2.server_address[1]}/health')
    ok(c == 200 and h['job']['step'] == 'vae' and h['job']['id'] == 'j2', '/health отдаёт ход задания (шаг, время)')
    srv2.shutdown()
    srv2.server_close()
# сторож простоя: /health (проба платформы, опрос драйвера) НЕ считается работой, иной GET — считается (T-34: иначе IDLE_S не срабатывал никогда)
clk = [1000.0]
wd3 = KW.Watchdog(1e9, 60, now=lambda: clk[0])
with tempfile.TemporaryDirectory() as root3:
    srv3 = KW.make_server(0, Ping.bind(KW.State(), wd3, threading.Event(), 'v', root_dir=root3))
    threading.Thread(target=srv3.serve_forever, daemon=True).start()
    clk[0] = 1030.0
    http(f'http://127.0.0.1:{srv3.server_address[1]}/health')
    ok(wd3.last_activity == 1000.0, 'сторож простоя: GET /health не сбрасывает простой')
    http(f'http://127.0.0.1:{srv3.server_address[1]}/nope')
    ok(wd3.last_activity == 1030.0, 'сторож простоя: другой GET сбрасывает простой')
    clk[0] = 1089.0
    ok(wd3.verdict(True, False) is None, 'сторож простоя: 59 с без работы — ещё не стоп')
    clk[0] = 1091.0
    ok(wd3.verdict(True, False) is not None, 'сторож простоя: 61 с без работы (одни /health) — стоп')
    srv3.shutdown()
    srv3.server_close()


# --- прогрев
class Denied(RuntimeError):
    code = 'WEIGHTS_DENIED'


s1 = KW.State()
KW.run_warm(s1, KW.Watchdog(1e9, 1e9), [('weights', lambda: None), ('loading', lambda: None)], selftest=False)
ok(s1.phase == 'ready' and not s1.error, 'прогрев: шаги прошли → ready')
phases = []
s2 = KW.State()
KW.run_warm(s2, KW.Watchdog(1e9, 1e9), [('weights', lambda: phases.append(s2.phase)), ('loading', lambda: phases.append(s2.phase))], selftest=False)
ok(phases == ['weights', 'loading'], 'прогрев: фазы идут по порядку (в /health виден ход)')


def deny():
    raise Denied('403 FLUX.2')


s3 = KW.State()
KW.run_warm(s3, KW.Watchdog(1e9, 1e9), [('weights', deny)], selftest=False)
ok(s3.phase == 'broken' and s3.error.startswith('WEIGHTS_DENIED: '), 'прогрев: исключение с кодом → broken и «КОД: текст» в error')
s4 = KW.State()
KW.run_warm(s4, KW.Watchdog(1e9, 1e9), [('loading', lambda: 1 / 0)], selftest=False)
ok(s4.phase == 'broken' and 'ZeroDivisionError' in s4.error, 'прогрев: любое исключение → broken с типом ошибки')
ok(KW.fatal_cuda(RuntimeError('CUDA error: an illegal memory access')) and KW.fatal_cuda(RuntimeError('no kernel image is available')) and not KW.fatal_cuda(ValueError('plain')),
   'fatal_cuda: ядра/память CUDA — фатально, прочее нет')
KW.gpu_selftest()
ok(True, 'gpu_selftest без torch/CUDA — пропуск без ошибки')

# --- автостоп
t = [0.0]
w = KW.Watchdog(100, 30, now=lambda: t[0])
t[0] = 50
ok(w.verdict(False, False) is None, 'автостоп: не готов — простой не считаем')
ok(w.verdict(True, False) is not None and 'простой' in w.verdict(True, False), 'автостоп: простой после готовности')
ok(w.verdict(True, True) is None, 'автостоп: занят — не гасим')
t[0] = 101
ok('предел жизни' in (w.verdict(True, True) or ''), 'автостоп: предел жизни — всегда')

# --- serve: полный круг на свободном порту
s5, stop5 = KW.State(), threading.Event()
sock = socket.socket()
sock.bind(('', 0))
free = sock.getsockname()[1]
sock.close()
wd5 = KW.Watchdog(max_lifetime_s=3, idle_s=1)
box = {}
th = threading.Thread(target=lambda: box.setdefault('rc', KW.serve(Ping.bind(s5, wd5, stop5, 'v'), s5, wd5, stop5, [('weights', lambda: time.sleep(0.2))], port=free, poll_s=0.1)), daemon=True)
th.start()
time.sleep(0.6)
c, h = http(f'http://127.0.0.1:{free}/health')
ok(c == 200 and h['phase'] in ('weights', 'ready'), f'serve: сервер отвечает во время прогрева ({h.get("phase")})')
th.join(8)
ok(box.get('rc') == 0 and not th.is_alive(), 'serve: автостоп по простою — процесс завершается сам')

# --- доставка кода в env: модуль набора + модель; запускается как на Salad
with tempfile.TemporaryDirectory() as tmp:
    main_py = os.path.join(tmp, 'm.py')
    open(main_py, 'w', encoding='utf-8').write("import kit_worker as KW\nprint('MAIN', __name__, KW.make_server.__name__, KW.__name__)\n")
    cmd, z = KW.bundle(main_py)
    ok(cmd[:3] == ['python', '-u', '-c'] and len(cmd[3]) < 1000, f'bundle: команда python -u -c, элемент {len(cmd[3])} знаков (< 1000, лимит Salad)')
    out = subprocess.run([sys.executable] + cmd[1:], env={**os.environ, 'KIT_WORKER_Z': z}, cwd=tmp, capture_output=True, text=True, timeout=30)
    ok(out.stdout.strip() == 'MAIN __main__ make_server kit_worker', f'bundle: код едет в env и выполняется ({out.stdout.strip()!r} {out.stderr[-120:]})')

# ================================================================ ЖИВОЙ ХОД ЗАДАНИЯ (урок b1 21.11, P3-SAM: 15 мин молчания)
_st = KW.State()
_st.begin_job('j1')
_st.step('prep', 'первая строка')
_st.note('  строка лога модели  ')
_jv = _st.job_view()
ok(_jv['step'] == 'prep' and _jv['line'] == 'строка лога модели' and 'gpu_util' in _jv and 'gpu_mem_mb' in _jv and _jv['step_s'] >= 0 and _jv['done'][0][0] == 'старт',
   'ход задания: шаг, секунды шага, последняя строка, GPU % и память в job_view')
_st.step('prep', 'вторая')
ok(_st.job_view()['line'] == 'вторая' and len(_st.job_view()['done']) == 1, 'строка обновляется без смены шага; шаг не дублируется')
_st.note('x' * 500)
ok(len(_st.job_view()['line']) == 160, 'строка лога обрезается до 160 знаков (health не раздуваем)')
_st.end_job()
ok(_st.job_view() is None, 'нет задания — нет хода')
_st.step('мимо')
ok(_st.job is None, 'step/note вне задания молча игнорируются')

class _R:
    stdout = '87, 23456\n'
ok(KW.gpu_util_mem(lambda *a, **k: _R()) == (87.0, 23456.0), 'gpu_util_mem разбирает nvidia-smi')
ok(KW.gpu_util_mem(lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError())) == (None, None), 'нет nvidia-smi — (None, None), не падаем')

_jv = {'id': 'j', 'step': 's1', 'gpu_util': 0.0, 'line': 'тишина'}
_sl = KD.JobStall(4)
ok(_sl.step(0, _jv) is None and _sl.step(239, _jv) is None and 'зависло' in (_sl.step(241, _jv) or '') and 'тишина' in (_sl.step(300, _jv) or ''),
   'JobStall: шаг тот же и GPU 0 % > 4 мин — стоп, в причине последняя строка')
_sl = KD.JobStall(4)
_sl.step(0, _jv)
_sl.step(200, {**_jv, 'gpu_util': 60.0})
ok(_sl.step(300, _jv) is None and _sl.step(530, _jv) is None and _sl.step(541, _jv) is not None, 'JobStall: всплеск GPU сбрасывает счёт; 4 мин считаются заново и подряд')
_sl = KD.JobStall(4)
_sl.step(0, _jv)
ok(_sl.step(400, {**_jv, 'step': 's2'}) is None and _sl.step(600, {**_jv, 'step': 's2'}) is None and _sl.step(650, {**_jv, 'step': 's2'}) is not None, 'JobStall: смена шага — счёт заново')
_sl = KD.JobStall(4)
ok(all(_sl.step(t, {**_jv, 'gpu_util': None}) is None for t in (0, 500, 5000)), 'JobStall: GPU неизвестен — не гасим (None ≠ 0 %)')
ok(KD.JobStall(0).step(10 ** 6, _jv) is None and KD.JobStall(4).step(10 ** 6, None) is None, 'JobStall: порог 0 — выключен; задания нет — молчим')
ok(not KD.progress_problems('state.begin_job(j)\nengine.on_step = state.step') and len(KD.progress_problems('print(1)')) == 2, 'progress_problems: begin_job + step обязательны')
ok(len(KD.progress_problems('state.begin_job(j)')) == 1, 'progress_problems: begin_job без шагов — ловится')

# ================================================================ СТОРОЖ РЕПОЗИТОРИЯ
SERVES = re.compile(r'ThreadingHTTPServer\(|[^A-Za-z]HTTPServer\(|uvicorn\.run\(|KW\.serve\(|make_server\(')
KIT_IMPORT = re.compile(r'^\s*(import kit_worker|from kit_worker import)', re.M)
DRIVER_CALL = re.compile(r'\bBR\.stop_and_verify\(')
DRIVER_IMPORT = re.compile(r'^\s*(import kit_driver|from kit_driver import)', re.M)


def worker_problems(text: str) -> list[str]:
    if not SERVES.search(text):
        return []
    if re.search(r'class\s+_DualStackServer\b', text) and 'IPV6_V6ONLY' in text and 'def make_server' in text:
        return []                                               # сам kit_worker
    if KIT_IMPORT.search(text) or re.search(r"import kit_worker as \w+", text):
        if re.search(r"HTTPServer\(\s*\(\s*['\"](0\.0\.0\.0)?['\"]", text):
            return ['набор подключён, но сервер всё равно привязан к 0.0.0.0']
        return []
    if 'AF_INET6' in text and re.search(r"bind\(\s*\(\s*['\"]::['\"]", text):
        return []                                               # свой сокет на `::` (worker_sg.py)
    if 'AF_INET6' in text and 'IPV6_V6ONLY' in text and re.search(r"Server\(\s*\(\s*['\"]::['\"]", text):
        return []                                               # свой класс сервера с address_family=AF_INET6, V6ONLY=0 и привязкой к `::` (worker_trellis.py: DualStackServer)
    return ['воркер не через kit_worker и не на `::`: шлюз и пробы Salad ходят по IPv6 (урок 724/754)']


def driver_problems(text: str) -> list[str]:
    if not DRIVER_CALL.search(text):
        return []
    return [] if DRIVER_IMPORT.search(text) else ['драйвер платных проб не импортирует kit_driver (деньги, сторожа, учёт, слот — только из набора)']


def files(pred) -> list[str]:
    out = []
    for dp, dn, fn in os.walk(SCOUT):
        dn[:] = [d for d in dn if d not in ('node_modules', '__pycache__', '.git')]
        for f in fn:
            if f.endswith('.py') and pred(f):
                out.append(os.path.join(dp, f))
    return sorted(out)


def allow() -> dict:
    res = {}
    p = os.path.join(HERE, 'kit-allow.txt')
    if os.path.exists(p):
        for line in open(p, encoding='utf-8'):
            line = line.strip()
            if line and not line.startswith('#'):
                head, _, why = line.partition('#')
                kind, _, path = head.strip().partition(' ')
                res[(kind, path.strip())] = why.strip()
    return res


# сам сторож — на примерах
ok(worker_problems("srv = ThreadingHTTPServer(('0.0.0.0', P), H)"), 'сторож воркеров: 0.0.0.0 ловится')
ok(not worker_problems("import kit_worker as KW\nsrv = KW.make_server(P, H)"), 'сторож воркеров: через kit_worker проходит')
ok(worker_problems("import kit_worker as KW\nsrv = ThreadingHTTPServer(('0.0.0.0', P), H)"), 'сторож воркеров: набор есть, но 0.0.0.0 рядом — ловится')
ok(not worker_problems("sock = socket.socket(socket.AF_INET6)\nsock.bind(('::', P))\nuvicorn.run(app, fd=1)"), 'сторож воркеров: свой сокет на `::` проходит')
ok(not worker_problems('print(1)'), 'сторож воркеров: файл без сервера не трогаем')
ok(driver_problems('import bench_run as BR\nBR.stop_and_verify(n)'), 'сторож драйверов: проба без kit_driver — ловится')
ok(not driver_problems('import kit_driver as KD\nimport bench_run as BR\nBR.stop_and_verify(n)'), 'сторож драйверов: с kit_driver проходит')
ok(not driver_problems('x = 1'), 'сторож драйверов: не драйвер — не трогаем')

al = allow()
n_w = n_d = 0
rel = lambda p: os.path.relpath(p, os.path.join(SCOUT, '..', '..')).replace(os.sep, '/')  # noqa: E731
for path in files(lambda f: (f.startswith('worker') or f.endswith('_worker.py')) and not f.startswith(('test', 'tests'))):
    text = open(path, encoding='utf-8').read()
    if not SERVES.search(text):
        continue
    n_w += 1
    if ('worker', rel(path)) in al:
        ok(True, f'{rel(path)}: в списке исключений — {al[("worker", rel(path))]}')
        continue
    pr = worker_problems(text)
    ok(not pr, f'воркер {rel(path)}: через набор/`::`' if not pr else f'воркер {rel(path)}: {"; ".join(pr)}')
for path in files(lambda f: not f.startswith(('test', 'tests', 'kit_')) and f != 'bench_run.py'):
    text = open(path, encoding='utf-8').read()
    if not DRIVER_CALL.search(text):
        continue
    n_d += 1
    if ('driver', rel(path)) in al:
        ok(True, f'{rel(path)}: в списке исключений — {al[("driver", rel(path))]}')
        continue
    pr = driver_problems(text)
    ok(not pr, f'драйвер {rel(path)}: через kit_driver' if not pr else f'драйвер {rel(path)}: {"; ".join(pr)}')
ok(n_w > 0, f'найдено воркеров с HTTP-сервером: {n_w}')
ok(n_d > 0, f'найдено драйверов платных проб: {n_d}')


def spec_problems(text: str) -> list[str]:
    """Проба, собирающая `KD.Spec(`, обязана указать `worker_file=` (код воркера → проверка хода задания до группы); пропуск — только `allow_no_worker_check` в тестах."""
    if not re.search(r'\bKD\.Spec\(|kit_driver\.Spec\(', text):
        return []
    return [] if 'worker_file' in text else ['KD.Spec без worker_file: ход задания до платного запуска не проверить (урок b1)']


ok(worker_problems("class DualStackServer(ThreadingHTTPServer):\n    address_family = socket.AF_INET6\n    def server_bind(self):\n        self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)\ndef make_server(p):\n    return DualStackServer(('::', p), H)\n") == []
   and worker_problems("srv = ThreadingHTTPServer(('0.0.0.0', 8000), H)\n") and worker_problems("def make_server(p):\n    return S(('::', p), H)\n"),
   'сторож воркера: свой сервер с AF_INET6 + IPV6_V6ONLY + привязкой к `::` проходит; 0.0.0.0 и `::` без AF_INET6/V6ONLY — нет')
ok(spec_problems('return KD.Spec(prefix="x", worker_file=WF)') == [] and spec_problems('return KD.Spec(prefix="x")') and spec_problems('x = 1') == [], 'сторож Spec: worker_file обязателен')
for path in files(lambda f: not f.startswith(('test', 'tests', 'kit_')) and f != 'bench_run.py'):
    text = open(path, encoding='utf-8').read()
    pr = spec_problems(text)
    if pr:
        ok(False, f'проба {rel(path)}: {"; ".join(pr)}')


# T-178/2: общий вход «отправить задание» — таймаут по размеру тела; POST без ответа (-1) не отказ, а вопрос воркеру
class _GW:
    def __init__(self, post_codes, saw):
        self.post_codes, self.saw, self.calls = list(post_codes), saw, []

    def call(self, method, path, body=None, timeout=60, raw=False):
        self.calls.append((method, path, timeout))
        if method == 'POST':
            return self.post_codes.pop(0), {}
        return (200 if self.saw else 404), {}


g_ = _GW([202], False)
c_, r_, i_ = KD.post_job(g_, '/generate', {'job_id': 'j', 'image_b64': 'x' * (2 * 2 ** 20)}, '/job/j', say_fn=lambda *a: None)
ok(c_ == 202 and i_ is None and len(g_.calls) == 1 and 150 <= g_.calls[0][2] <= 160, 'post_job: ответ есть → отдаём как есть, таймаут POST растёт с телом (2 МБ → ≈150 с), без лишних запросов')
g_ = _GW([-1], True)
c_, r_, i_ = KD.post_job(g_, '/generate', {'job_id': 'j', 'image_b64': 'x'}, '/job/j', say_fn=lambda *a: None)
ok(c_ == 202 and i_['worker_saw_job'] is True and [x[0] for x in g_.calls] == ['POST', 'GET'], 'post_job: POST без ответа, воркер задание видит → принято (202), повтор не нужен')
g_ = _GW([-1], False)
c_, r_, i_ = KD.post_job(g_, '/generate', {'job_id': 'j', 'image_b64': 'x'}, '/job/j', say_fn=lambda *a: None)
ok(c_ == -1 and i_['worker_saw_job'] is False and i_['timeout_s'] == 90, 'post_job: воркер задание не видит → -1 остаётся (повтор решает драйвер), в сведениях таймаут')
g_ = _GW([504], False)
c_, r_, i_ = KD.post_job(g_, '/generate', {'job_id': 'j', 'image_b64': 'x'}, '/job/j', say_fn=lambda *a: None, sleep=lambda s: (_ for _ in ()).throw(AssertionError('504: пауз нет')))
ok(c_ == 504 and i_ and i_['code'] == 504 and i_['worker_saw_job'] is False and [x[0] for x in g_.calls] == ['POST', 'GET'], 'post_job: 504 (шлюз мог принять) → прежний путь: спросили воркера, не видит — код в сведениях, повтор решает драйвер, без пауз и повторов POST')
g_ = _GW([503], True)
c_, r_, i_ = KD.post_job(g_, '/generate', {'job_id': 'j', 'image_b64': 'x'}, '/job/j', say_fn=lambda *a: None)
ok(c_ == 202 and i_['worker_saw_job'] is True and len(g_.calls) == 2, 'post_job: 503, но воркер задание видит → принято (без пауз)')


# T-20261123-04/1: 502/503 шлюза сразу после «нода готова» — не отказ задания: пауза → /health → повтор POST (правила: gateway_post.gateway_wait)
class _GW2:
    """Шлюз: ответы на POST по порядку; /health — по списку (последний повторяется); вопрос воркеру `/job/..` — 200, если `saw_after` POST уже было."""
    def __init__(self, posts, health=(200,), saw_after=None):
        self.posts, self.health, self.saw_after, self.calls, self.counters = list(posts), list(health), saw_after, [], {}
        self.n_post = 0

    def call(self, method, path, body=None, timeout=60, raw=False):
        self.calls.append((method, path))
        if method == 'POST':
            self.n_post += 1
            return (self.posts.pop(0) if self.posts else 503), {}
        if path == '/health':
            return (self.health.pop(0) if len(self.health) > 1 else self.health[0]), {}
        return (200 if self.saw_after is not None and self.n_post >= self.saw_after else 404), {}


def post503(gw, **kw):
    slept, said = [], []
    c, r, i = KD.post_job(gw, '/generate', {'job_id': 'j', 'image_b64': 'x'}, '/job/j', say_fn=lambda *a: said.append(' '.join(str(x) for x in a)), sleep=slept.append, **kw)
    return c, i, slept, said


WAIT = KD.gateway_post_rules()['gateway_wait']
ok(sum(WAIT['pauses_s']) <= 180 and set(WAIT['codes']) == {502, 503, 524} and WAIT['health_path'] == '/health', f'rules/salad-groups.json: gateway_post.gateway_wait — паузы в сумме ≤ 3 мин ({sum(WAIT["pauses_s"])} с), коды 502/503/524 (524 — шлюз не дождался ответа на крупное тело, T-220/1 23.11; 504 и −1 по-прежнему не сюда)')
g_ = _GW2([503, 503, 202])
c_, i_, sl_, sd_ = post503(g_)
ok(c_ == 202 and i_['worker_saw_job'] is True and i_['retries_post'] == 2 and g_.counters.get('retries_post') == 2 and sl_ == [float(x) for x in WAIT['pauses_s'][:2]] and g_.n_post == 3,
   '503→503→202: два повтора с паузами из правил, принято; retries_post=2 в счётчике итога')
ok(sum('[retries_post]' in s for s in sd_) == 2, 'каждый повтор POST — строка в журнал')
g_ = _GW2([503] * 20)
c_, i_, sl_, sd_ = post503(g_)
ok(c_ == 503 and i_['reason'] == 'gateway_503' and i_['worker_saw_job'] is False and g_.n_post == 1 + len(WAIT['pauses_s']) and sum(sl_) == sum(WAIT['pauses_s']) and g_.counters['retries_post'] == len(WAIT['pauses_s']),
   '503 до исчерпания при /health 200 → отказ этого задания: код 503, reason=gateway_503, повторов столько, сколько пауз, ждали ≤ 3 мин')
g_ = _GW2([503] * 20, health=(503,))
c_, i_, sl_, sd_ = post503(g_)
ok(c_ == 503 and 'reason' not in i_ and g_.n_post == 1 and g_.counters == {}, '/health ноды не 200 всё время → POST не шлём вслепую, причины gateway_503 нет (нода мертва — другой путь)')
g_ = _GW2([503, 202], health=(503, 503, 200))
c_, i_, sl_, sd_ = post503(g_)
ok(c_ == 202 and g_.n_post == 2 and len(sl_) == 3, '/health сначала 503 — ждём следующую паузу без POST; как только 200 — повтор POST → 202')
g_ = _GW2([503])
orig_call = g_.call


def saw_second(method, path, body=None, timeout=60, raw=False):
    r_ = orig_call(method, path, body, timeout, raw)
    if method == 'GET' and path == '/job/j' and len([x for x in g_.calls if x == ('GET', '/job/j')]) >= 2:
        return 200, {}                                             # через паузу воркер уже держит задание (первый POST дошёл)
    return r_


g_.call = saw_second
c_, i_, sl_, sd_ = post503(g_)
ok(c_ == 202 and g_.n_post == 1 and i_['worker_saw_job'] is True, '503, после паузы воркер задание держит (первый POST дошёл) → принято, второго POST нет')
g_ = _GW2([503, 409])
c_, i_, sl_, sd_ = post503(g_)
ok(c_ == 202 and i_['worker_saw_job'] is True, 'повтор вернул 409 (воркер уже держит job_id) → принято')
g_ = _GW2([503, 400])
c_, i_, sl_, sd_ = post503(g_)
ok(c_ == 400 and 'reason' not in i_ and g_.n_post == 2, '503, а повтор — настоящий 400 воркера: отдаём 400, дальше не повторяем')
g_ = _GW2([502, 202])
c_, i_, sl_, sd_ = post503(g_)
ok(c_ == 202 and g_.counters.get('retries_post') == 1, '502 шлюза — так же, как 503')
g_ = _GW2([400])
c_, i_, sl_, sd_ = post503(g_)
ok(c_ == 400 and i_ is None and sl_ == [] and g_.n_post == 1, '400 с первого раза — без повторов и пауз')
g_ = _GW2([-1])
c_, i_, sl_, sd_ = post503(g_)
ok(c_ == -1 and i_['worker_saw_job'] is False and sl_ == [] and g_.n_post == 1 and not g_.counters, 'таймаут ответа (−1): прежний путь — вопрос воркеру, без пауз и повторов POST')
ok('retries_post' in KD.API_COUNTERS, 'retries_post заведён в счётчики итога (summary + строка ИТОГ)')
g_ = _GW([400], False)
c_, r_, i_ = KD.post_job(g_, '/generate', {'job_id': 'j', 'image_b64': 'x'}, '/job/j', say_fn=lambda *a: None)
ok(c_ == 400 and i_ is None and len(g_.calls) == 1, 'post_job: 400 и прочие ответы воркера — как есть, без повтора')
g_ = _GW([500], False)
c_, r_, i_ = KD.post_job(g_, '/generate', {'job_id': 'j', 'image_b64': 'x'}, '/job/j', say_fn=lambda *a: None, rules={'retry_http': [500]})
ok(c_ == 500 and i_ and i_['worker_saw_job'] is False, 'post_job: список кодов берётся из rules (retry_http), не из кода')
ok('retry_http' in KD.gateway_post_rules() and 503 in KD.gateway_post_rules()['retry_http'], 'rules/salad-groups.json: gateway_post.retry_http задан')
_pr = KD.salad_rules('pull_guard')
ok(_pr and KD.PULL_AFTER_S == _pr['after_s'] and KD.PULL_WINDOW_S == _pr['window_s'] and KD.PULL_MAX_CULLS == _pr['max_culls'] and KD.PULL_SLOW_FACTOR == _pr['slow_factor'],
   'сторож докачки: числа берутся из rules/salad-groups.json → pull_guard, не из кода')
_obs = [(float(t), 0.01 + t / 60.0 * 0.001) for t in range(0, 900, 60)]               # T-178 22.11: 1 % → 2 % за 15 мин (≈0,1 %/мин)
ok(KD.pull_verdict(_obs, max_total_min=KD.max_total_for_image(22.46)) is not None, 'pull_verdict: образ 22,5 ГиБ, темп 0,1 %/мин на 15-й минуте → медленно (пересадка)')
_good = [(float(t), 0.05 * t / 60.0) for t in range(0, 900, 60)]                       # нормальная нода: 5 %/мин (22 ГиБ за ≈20 мин, допуск 55)
ok(KD.pull_verdict(_good, max_total_min=KD.max_total_for_image(22.46)) is None, 'pull_verdict: нормальный темп (5 %/мин, прогноз ≈20 мин при допуске 55) — не трогаем')
class _Rl:
    n = 0
_rl, _sl = [], []
_pg = KD.PullGuard('g', take_slot=lambda: (_sl.append(1) or 1), realloc=lambda g, i, w: (_rl.append((g, i)) or True), say_fn=lambda *a: None)
_pg.configure(22.46)
_moved = [_pg.step(float(t), [{'id': 'inst-1', 'state': 'downloading', 'pulling_progress': 0.01 + t / 60.0 * 0.001}]) for t in range(0, 900, 60)]
ok(any(_moved) and _rl == [('g', 'inst-1')] and _pg.culls == 1, 'PullGuard: темп 0,1 %/мин → пересадка этого экземпляра (без новой группы), ровно одна')
ok(KD.post_timeout_s(0) == 90 and KD.post_timeout_s(500 * 2 ** 20) == 300 and KD.post_timeout_s(10 ** 9, 45) == 45
   and KD.post_timeout_s(2 ** 20, rules={'base_s': 10, 'per_mb_s': 5, 'max_s': 100}) == 15, 'post_timeout_s: формула, потолок max_s, override и правила из rules')

# --- T-178/3: сторож медленной сборки весов на running-ноде (замер 22.11: здоровая ≈7,5 ГБ/мин, медленная ≈0,95)
ws = KD.Watch(0, 0.6, 9, 9, slow_window_s=180, slow_gb_min=2.0)
ws.money_time(0, ins_run)
_r = [ws.health(float(t), ins_run, 200, {'phase': 'weights', 'root_gb': t * 0.95 / 60}) for t in range(0, 241, 30)]
ok(_r[-1][0] == 'weights_slow' and all(r[0] is None for r in _r[:5]), 'Watch: 0,95 ГБ/мин за 3 мин → weights_slow (раньше окна — нет)')
wf = KD.Watch(0, 0.6, 9, 9, slow_window_s=180, slow_gb_min=2.0)
wf.money_time(0, ins_run)
ok(all(wf.health(float(t), ins_run, 200, {'phase': 'weights', 'root_gb': t * 7.5 / 60})[0] is None for t in range(0, 241, 30)), 'Watch: 7,5 ГБ/мин — здоровая нода не трогается')
wo = KD.Watch(0, 0.6, 9, 9)
wo.money_time(0, ins_run)
ok(all(wo.health(float(t), ins_run, 200, {'phase': 'weights', 'root_gb': 1.0 + t * 0.0001})[0] in (None, 'download_stalled') for t in range(0, 100, 30)), 'Watch: slow_window_s=0 — сторож выключен (другие драйверы не меняются)')
_rl2 = []
_g2 = KD.PullGuard('g', take_slot=lambda: 1, realloc=lambda g, i, w: _rl2.append((g, i)) or True)
_wc = KD.Watch(0, 0.6, 9, 9, slow_window_s=180)
_wc.money_time(0, ins_run)
_c0 = _wc.cost(600.0)
ok(KD.weights_cull(_wc, _g2, 600.0, [{'id': 'iid-run', 'state': 'running'}], 'медленно', say_fn=lambda *x: None) and _rl2 == [('g', 'iid-run')] and _g2.culls == 1
   and abs(_wc.banked - _c0) < 1e-9 and _wc.run_since is None and _wc.gb_hist == [] and _wc.last_cull == 600.0, 'weights_cull: пересадка running-ноды, деньги в banked, отсчёты заново')
_wc.money_time(700.0, [{'state': 'running'}])
ok(abs(_wc.cost(700.0) - (_c0 + 0.0)) < 1e-9 and _wc.cost(760.0) > _c0, 'banked: цена = потраченное + новая нода от её running')
_g2.culls = _g2.max_culls
ok(not KD.weights_cull(_wc, _g2, 800.0, [{'id': 'x', 'state': 'running'}], 'медленно', say_fn=lambda *x: None) and not KD.weights_cull(_wc, None, 800.0, [], 'м', say_fn=lambda *x: None),
   'weights_cull: бюджет пересадок исчерпан или сторожа нет — False (драйвер гасит группу)')

# --- T-178/3 (22.11, t178a): Salad перезапустил прогретую ноду — не «отказы заданий», а новая нода; прерванное задание возвращается в очередь
wl = KD.Watch(0, 0.6, 9, 9)
wl.money_time(0, ins_run)
wl.health(5, ins_run, 200, {'phase': 'ready'})
wl.first_done = True
_c1 = wl.cost(1000.0)
_pend, _cur = ['b', 'c'], {'key': 'a'}
_dl = [{'id': 'i1', 'state': 'downloading'}]
_o, _r, _act = KD.node_lost_step(wl, 1000.0, ins_run, 0, _cur, _pend, 3, 0)
ok(_act is None and _o == 0, 'нода running — ничего не делаем')
_o, _r, _act = KD.node_lost_step(wl, 1010.0, _dl, 0, _cur, _pend, 3, 0)
ok(_act == 'wait' and _o == 1 and _pend == ['b', 'c'] and wl.ready_at == 5, 'нет running один раз — ждём (сбой одного запроса не считаем потерей)')
_o, _r, _act = KD.node_lost_step(wl, 1020.0, _dl, _o, _cur, _pend, 3, _r)
_o, _r, _act = KD.node_lost_step(wl, 1030.0, _dl, _o, _cur, _pend, 3, _r)
ok(_act == 'restart' and _r == 1 and _pend == ['a', 'b', 'c'] and wl.ready_at is None and wl.run_since is None and abs(wl.banked - wl.cost(1030.0)) < 1e-9 and wl.banked > 0
   and wl.last_cull == 1030.0 and wl.first_done, 'три наблюдения без running → перезапуск: задание a первым в очереди, деньги в banked, отсчёты заново, first_done сохранён')
_w2 = KD.Watch(0, 0.6, 9, 9)
_w2.money_time(0, ins_run)
_w2.health(5, ins_run, 200, {'phase': 'ready'})
ok(KD.node_lost_step(_w2, 1030.0, _dl, 5, None, [], 3, 3)[2] == 'stop', 'перезапусков больше лимита — stop (node_lost)')
_w3 = KD.Watch(0, 0.6, 9, 9)
ok(KD.node_lost_step(_w3, 30.0, _dl, 9, None, [], 3, 0)[2] is None, 'нода ещё не была готова — потерей не считаем (там свои сторожа)')

# ---------------------------------------------------------------- T-186/1: профиль ресурсов Salad по типу работы + сторож «мимо профиля»
PROFS = KD.load_profiles()
ok(len(PROFS) >= 5 and {'trellis_shape', 'ultratex', 'forms_render', 'pose_camera', 'parts_segment'} <= set(PROFS), f'профили на месте: {sorted(PROFS)}')
for wt, pr in PROFS.items():
    bad = KD.profile_problems(pr)
    ok(not bad, f'профиль «{wt}»: поля, тариф из allowed_tiers, basis честный' + (f' — {bad}' if bad else ''))
    ok(pr['tier'] == 'low' and 'tier_fallback' not in pr, f'профиль «{wt}»: старт на low, выше — только общей лестницей')
    ok(KD.basis_text(pr) == 'по оценке' or 'замер' in KD.basis_text(pr), f'профиль «{wt}»: откуда числа — {KD.basis_text(pr)}')
_good = dict(PROFS['ultratex'])
ok(KD.profile_problems({k: v for k, v in _good.items() if k != 'basis'}), 'профиль без basis — негоден')
ok(KD.profile_problems(dict(_good, basis='measured')), 'basis=measured без measured.date/log — негоден')
ok(not KD.profile_problems(dict(_good, basis='measured', measured={'date': '2026-11-22', 'log': 't178-forms-1122'})), 'basis=measured с датой и логом — годен')
ok(KD.profile_problems(dict(_good, basis='estimate', basis_note='')), 'basis=estimate без пояснения, что не мерили — негоден')
ok(all(KD.profile_problems(dict(_good, tier=t)) for t in ('batch', 'medium', 'high')), 'в профиле старт только с нижней ступени: batch/medium/high — негоден')
ok(KD.allowed_tiers() == ['low'], f'разрешённые тарифы = ступени tier_ladder, batch нет ({KD.allowed_tiers()})')
_r_batch, _r_med, _r_high = KD.tier_refusal(_good, 'batch'), KD.tier_refusal(_good, 'medium'), KD.tier_refusal(_good, 'high')
ok(_r_batch and _r_med and _r_high and not KD.tier_refusal(_good, 'low'), 'тариф руками: low проходит, batch/medium/high — отказ (TG 5947)')
ok('запрещён (владелец TG 5947' in _r_batch and 'только low' in _r_batch and '«batch»' in _r_batch, f'строка отказа batch ({_r_batch})')
_tp = os.path.join(tempfile.mkdtemp(), 'res.json')                                   # список — в правилах, не в коде: с ["low","medium"] medium проходит, с пустым — отказ всем
json.dump({'tier_ladder': ['low', 'medium', 'batch']}, open(_tp, 'w'))
ok(not KD.tier_forbidden('medium', _tp) and KD.tier_forbidden('batch', _tp), 'разрешённые тарифы берутся из файла правил, не из кода; batch в лестницу не входит даже из файла')
json.dump({}, open(_tp, 'w'))
ok(KD.tier_forbidden('low', _tp) and KD.tier_forbidden('low', _tp + '.нет'), 'нет списка tier_ladder / нет файла — отказ всем (fail closed)')
_pb = KD.resource_profile('trellis_shape')
try:                                                                               # сухой вызов: тело группы на batch-тарифе — отказ ДО создания (сети нет)
    KD.group_body('kit-dry-batch', 'img', 'batch', 'cls', 8080, {}, {}, work_type='trellis_shape')
    ok(False, 'group_body на batch должен отказать')
except KD.ProfileRefused as e:
    ok('запрещён (владелец TG 5947' in str(e), f'group_body(tier=batch) → ProfileRefused до создания группы ({e})')
ok(KD.card_refusal(_good, 'RTX 3050 Laptop (4 GB)') and not KD.card_refusal(_good, _good['card']), 'карта вне профиля — отказ')
_r = KD.profile_resources(PROFS['ultratex'])
ok(_r == {'cpu': 8, 'memory': 49152, 'storage_amount': 80 * 2 ** 30, 'shm_size': 2048}, f'ultratex: 8 vCPU / 48 ГБ / 80 ГиБ диска ({_r})')
ok(KD.profile_resources(PROFS['ultratex'], 'diag')['storage_amount'] == 20 * 2 ** 30, 'ultratex diag: диск 20 ГиБ из варианта профиля')
for _bad_call, _frag in ((lambda: KD.group_body('g', 'i', 'low', 'c', 8000, {}, {}, work_type=''), 'не указан тип'), (lambda: KD.group_body('g', 'i', 'low', 'c', 8000, {}, {}, work_type='x-нет'), 'нет профиля'),
                         (lambda: KD.group_body('g', 'i', 'low', 'c', 8000, {}, {}, work_type='ultratex', resources={'cpu': 1}), 'мимо профиля'),
                         (lambda: KD.group_body('g', 'i', 'batch', 'c', 8000, {}, {}, work_type='ultratex'), 'запрещён'),
                         (lambda: KD.group_body('g', 'i', 'low', 'c', 8000, {}, {}, work_type='ultratex', card='RTX 3050 Laptop (4 GB)'), 'вне профиля')):
    try:
        _bad_call()
        _got = ''
    except KD.ProfileRefused as _e:
        _got = str(_e)
    ok(_frag in _got, f'group_body реальным профилем: «{_frag}» → отказ')

SALAD_API = re.compile(r'\bgpu_classes\b|\bstorage_amount\b|container-groups')


def profile_bypass(text: str) -> list[str]:
    """Вызов `group_body(` без `work_type=` или со своими `resources=` — мимо профиля ресурсов."""
    out = []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, 'id', None)
            if name == 'group_body':
                kws = {k.arg for k in n.keywords}
                if 'work_type' not in kws:
                    out.append(f'строка {n.lineno}: group_body без work_type — группа мимо профиля ресурсов')
                if 'resources' in kws:
                    out.append(f'строка {n.lineno}: group_body со своими resources — числа только из rules/salad-resources.json')
    return out


def api_bypass(text: str) -> list[str]:
    """Файл сам собирает ресурсы/классы групп Salad (gpu_classes, storage_amount, container-groups) мимо `kit_driver.group_body(work_type=…)`."""
    return ['сам собирает ресурсы/классы группы Salad (gpu_classes/storage_amount/container-groups) мимо профиля — зови KD.group_body(work_type=…) или внеси в kit-allow.txt с причиной'] if SALAD_API.search(text) else []


ok(profile_bypass('KD.group_body(n, i, t, c, 8000, e, a, work_type="x")') == [] and profile_bypass('KD.group_body(n, i, t, c, 8000, e, a)') and profile_bypass('group_body(n, i, t, c, 8000, e, a, work_type="x", resources={})'),
   'сторож профиля: group_body без work_type и со своими resources ловится')
ok(api_bypass("r = {'gpu_classes': [c]}") and api_bypass("requests.post(U + '/container-groups', json=b)") and not api_bypass('x = 1'), 'сторож профиля: самодельное тело группы / POST container-groups ловится')
_al = allow()
_n_gb = _n_api = 0
for path in files(lambda f: not f.startswith(('test', 'tests')) and f != 'kit_driver.py'):
    text = open(path, encoding='utf-8').read()
    pr = profile_bypass(text)
    if 'group_body' in text:
        _n_gb += 1
        ok(not pr, f'{rel(path)}: group_body только с work_type' if not pr else f'{rel(path)}: {"; ".join(pr)}')
    pr = api_bypass(text)
    if pr:
        if ('salad-api', rel(path)) in _al:
            ok(True, f'{rel(path)}: в списке исключений — {_al[("salad-api", rel(path))]}')
        else:
            ok(False, f'{rel(path)}: {"; ".join(pr)}')
        _n_api += 1
ok(_n_gb >= 2, f'драйверов с group_body найдено: {_n_gb}')

# воркер: пики и скорости диска в /health (профиль уточняется после каждого прогона)
_dt = KW.disk_speed_test(tempfile.mkdtemp(), 8)
ok(_dt.get('write_mb_s', 0) > 0 and _dt.get('read_mb_s', 0) > 0, f'замер диска на старте: запись/чтение МБ/с ({_dt})')
_st = KW.State()
_rv = _st.resources_view(1.0, '')
ok({'peak_rss_gb', 'peak_vram_gb', 'disk_free_gb', 'disk_mb_s', 'weights_gb_min'} <= set(_rv) and (_rv['peak_rss_gb'] or 0) > 0 and (_rv['disk_free_gb'] or 0) > 0,
   f'/health отдаёт peak_rss_gb, peak_vram_gb, disk_free_gb, disk_mb_s, weights_gb_min ({_rv})')
_st.disk_test = {'write_mb_s': 123.4, 'read_mb_s': 200.0}
_st.peak_gpu_mb = 20480.0
_st._w_hist = [(time.time() - 60, 1.0)]
_st.phase = 'weights'
_rv2 = _st.resources_view(7.0, '')
ok(_rv2['disk_mb_s'] == 123.4 and _rv2['peak_vram_gb'] == 20.0 and _rv2['weights_gb_min'] is not None and _rv2['weights_gb_min'] > 0, f'пик VRAM из nvidia-smi, скорость диска и докачки видны ({_rv2})')

# resource_profile.py --suggest: расхождения профиль ↔ замер (профиль правит человек, скрипт только печатает)
import resource_profile as RP  # noqa: E402
_sum = {'work_type': 'ultratex', 'last_health': {'body': {'peak_rss_gb': 44.0, 'peak_vram_gb': 25.2, 'disk_free_gb': 40.0, 'disk_mb_s': 310.0, 'disk_read_mb_s': 900.0, 'weights_gb_min': 0.95}},
        'jobs': {'k': {'status': 'done', 'wall_s': 341}}, 'disk_culls': 1, 'disk_slow_rates': [0.95]}
_sg = RP.suggest(_sum)
ok(any('RAM' in x and 'не влезает' in x for x in _sg), 'suggest: пик RAM 44 ГБ с запасом не влезает в 48 → поднять memory_mb')
ok(any('НИЖЕ нормы' in x for x in _sg) and any('пересаживал 1' in x for x in _sg) and any('среднее 341' in x for x in _sg), 'suggest: медленная докачка, пересадка и время задания видны')
ok(any('по оценке' in x for x in _sg), 'suggest: напоминает, что основание профиля — «по оценке»')
ok(any('не пришёл' in x for x in RP.suggest({'work_type': 'ultratex', 'last_health': {'body': {}}})), 'suggest: нет замера — так и говорит')
_sl = RP.suggest({'work_type': 'trellis_shape', 'last_health': {'body': {'peak_rss_gb': 30.2, 'peak_vram_gb': 11.6}}, 'jobs': [{'status': 'done', 'seconds': 200.0}, {'status': 'failed', 'seconds': 300.0}, {'status': 'done', 'seconds': 100.0}]})
ok(any('среднее 150' in x and 'n=2' in x for x in _sl), 'suggest: итог trellis_trial (jobs — список, время в seconds) тоже читается')

# --- T-186/1 × T-178/3: два сторожа медленных весов — не вместе
import types as _types
_ns = _types.SimpleNamespace
ok(KD.disk_guard_wanted(_ns()) and KD.disk_guard_wanted(_ns(disk_guard=True, slow_window_s=0)) and not KD.disk_guard_wanted(_ns(slow_window_s=180)) and not KD.disk_guard_wanted(_ns(disk_guard=False)),
   'DiskGuard включён по умолчанию; явный --slow-window-min или a.disk_guard=False выключают его (работает один из двух сторожей)')

# --- T-186/2: повтор тяжёлого задания на большой карте — признак OOM, карта повтора, правило в профиле
ok(KD.is_oom_error('RuntimeError: CUDA driver error: out of memory') and KD.is_oom_error('CUDA out of memory. Tried to allocate 2.00 GiB')
   and KD.is_oom_error('RuntimeError: !handles_.at(i) INTERNAL ASSERT FAILED at "/pytorch/c10/cuda/CUDACachingAllocator.cpp":432'), 'is_oom_error: out of memory и сбой аллокатора CUDA — память карты')
ok(not KD.is_oom_error('RuntimeError: нет входа') and not KD.is_oom_error(None) and not KD.is_oom_error('HTTP 503'), 'is_oom_error: прочие ошибки — не память (повтор на большой карте им не поможет)')
_tp = KD.resource_profile('trellis_shape')
ok(KD.retry_card(_tp, 'RTX 5060 Ti (16 GB)') == 'RTX 5090 (32 GB)' and KD.retry_card(_tp, 'RTX 5090 (32 GB)') is None and KD.retry_card(_tp, 'RTX 4090 (24 GB)') is None
   and KD.retry_card(KD.resource_profile('ultratex'), 'RTX 5090 (32 GB)') is None, 'retry_card: с малой карты — на первую большую; с большой и без правила — повтора нет')
ok(not KD.profile_problems(_tp) and KD.profile_problems(dict(_tp, card_rule={'small': 'X', 'large': ['RTX 5090 (32 GB)']})) and KD.profile_problems(dict(_tp, card_rule={'small': 'RTX 5060 Ti (16 GB)', 'large': []})),
   'card_rule: малая и большие карты — из карт профиля, large не пуст')


# --- T-178 (22.11): порог скорости докачки образа (ГиБ/мин) и сторож тишины ---------------------------------------------------------------------------------------
print('\n== порог скорости докачки, сторож тишины ==')
_IMG = 20.88                                                                     # образ UltraTex, ГиБ
_mr = 0.8 / _IMG                                                                 # порог 0,8 ГиБ/мин в долях образа
_slow = [(t_ * 60.0, min(0.99, 0.6 * t_ / _IMG)) for t_ in range(0, 11)]           # 0,6 ГиБ/мин: за 10 мин 29 % образа
_mt = KD.max_total_for_image(_IMG)
ok(KD.pull_verdict(_slow, max_total_min=999.0) is None, 'без порога скорости 0,6 ГиБ/мин укладывается в допуск по времени (так нода и простояла 33 мин)')
_why = KD.pull_verdict(_slow, max_total_min=999.0, min_rate=_mr, image_gib=_IMG)
ok(_why is not None and 'ГиБ/мин' in _why and 'медленная' in _why, f'с порогом 0,8 ГиБ/мин темп 0,6 ГиБ/мин → пересадка ({_why})')
_fast = [(t_, min(0.99, (1.5 * t_ / 60.0) / _IMG)) for t_ in range(0, 660, 60)]  # 1,5 ГиБ/мин — здоровая нода
ok(KD.pull_verdict(_fast, max_total_min=_mt, min_rate=_mr, image_gib=_IMG) is None, 'здоровая нода 1,5 ГиБ/мин порог не трогает')
_near = [(t_, min(0.99, 0.80 + 0.2 * (t_ / 600.0))) for t_ in range(0, 660, 60)]
ok(KD.pull_verdict(_near, max_total_min=_mt, min_rate=_mr, image_gib=_IMG) is None, 'почти докачавшую (до конца < min_eta) не пересаживаем даже при низком темпе')
ok(KD.pull_verdict([(0.0, 0.0), (60.0, 0.01)], max_total_min=_mt, min_rate=_mr, image_gib=_IMG) is None, 'мало наблюдений/окно <2 мин — не судим')
_g = KD.PullGuard('t', take_slot=lambda: 1, realloc=lambda g_, i_, w_: True, say_fn=lambda *a_, **k_: None, max_total_min=999.0, min_rate=_mr, image_gib=_IMG)
ok(_g.verdict_kw.get('min_rate') == _mr, 'PullGuard пробрасывает min_rate в вердикт')
_gc = KD.PullGuard('t', say_fn=lambda *a_, **k_: None)
_gc.configure(_IMG)
ok(KD.PULL_MIN_GIB_MIN > 0 and abs(_gc.verdict_kw.get('min_rate', 0) - KD.PULL_MIN_GIB_MIN / _IMG) < 1e-9, 'configure(image_gib): порог из rules/salad-groups.json → доля образа в минуту')

_sg = KD.SilenceGuard(10, 0.0)
ok(_sg.step(0.0, 0, None, 0) is None, 'тишина: старт без хода — тревоги нет')
ok(_sg.step(20 * 60.0, 0, None, 0) is None, 'до готовности ноды допуск ×2,5 (25 мин): на 20-й минуте тихо')
_q = _sg.step(26 * 60.0, 0, None, 0)
ok(_q is not None and 25 < _q < 27, f'до готовности ноды >25 мин без хода — тревога ({_q})')
ok(_sg.step(30 * 60.0, 0, None, 0) is None, 'повтор тревоги не чаще, чем через допуск (не спамим каждую минуту)')
ok(_sg.step(31 * 60.0, 0, 123.0, 0) is None, 'нода стала готова — это ход, отсчёт заново')
ok(_sg.step(40 * 60.0, 0, 123.0, 0) is None, 'после готовности допуск 10 мин: на 9-й минуте тихо')
ok(_sg.step(42 * 60.0, 0, 123.0, 0) is not None, 'после готовности >10 мин без готового задания — тревога')
ok(_sg.step(43 * 60.0, 1, 123.0, 0) is None, 'готовое задание — ход, сброс')
ok(_sg.step(60 * 60.0, 1, 123.0, 1) is None, 'перезапуск ноды — тоже ход (там свои сообщения и сторожа)')
_off = KD.SilenceGuard(0, 0.0)
ok(_off.step(10 ** 6, 0, None, 0) is None, 'silence_min=0 — сторож выключен')

print('\nИТОГ:', 'ВСЁ ЗЕЛЁНОЕ' if not FAILS else f'ПРОВАЛОВ: {len(FAILS)}')
sys.exit(1 if FAILS else 0)
