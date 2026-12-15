#!/usr/bin/env python3
"""Резерв свободного места приёмника для РЕНДЕРА (T-20261210-p-demofoto; сужено по приёмке 66 P2). БЕЗ внешней сети и Salad.

10.12 свободно было 3,7 ГБ при резерве 5: приёмник отвечал 507 даже на `ready.json` в 300 байт, машина рендера не «прогревалась»,
кнопка «Сделать фото» не давала кадр. Низкий резерв (1,5 ГБ) получает ТОЛЬКО рендер: раздаваемые префиксы, ассеты и метки машины
(`ready.json`, `controller*.json` малого размера в префиксе `rendermachine`). Всё остальное — в том числе малые json МЕШЕЙ — резерв 5 ГБ.
Стенд закрепляет:
  1) меш (крупный файл) и малый json меша при 3 ГБ свободных — 507 (защита сервера не ослаблена; приёмка 66: малые файлы мешей шли по низкому резерву);
  2) метка машины `rendermachine/ready.json` и `controller*.json` при 3 ГБ — принимается; то же имя в префиксе меша, другое имя в `rendermachine`
     и метка больше 64 КБ — 507 (резерв выбирает префикс+имя+размер, а не что-то одно);
  3) раздаваемые префиксы и ассеты (кадры, пакет сцены) при 3 ГБ — принимаются;
  4) ниже своего резерва рендера (1,5 ГБ) отказ есть и у них — диск не добиваем до нуля;
  5) проба готовности (/health, /ready: 0 байт) судит по мерке мешей: при 3 ГБ «не готов»;
  6) то же — настоящими PUT по HTTP (do_PUT: префикс, имя и размер доходят до выбора резерва).

Запуск: python tools/scout/salad/tests_sink_render_free.py
"""
import os
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.append(os.path.join(HERE, '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_sink_render_free')

os.environ['MESH_ROOT'] = tempfile.mkdtemp(prefix='sink-renderfree-')
os.environ['MESH_SINK_TOKEN'] = 'tok-test'
os.environ.pop('MESH_MIN_FREE_GB', None)               # боевые значения по умолчанию: 5 и 1,5
os.environ.pop('MESH_MIN_FREE_RENDER_GB', None)
os.environ.pop('MESH_MACHINE_PREFIXES', None)
import receiver as R  # noqa: E402

FAILS: list = []


def check(cond: bool, what: str) -> None:
    print(('  ✓ ' if cond else '  ✗ ') + what)
    if not cond:
        FAILS.append(what)


def with_free(gb: float):
    R.free_gb = lambda: gb


KB, MB = 1024, 2 ** 20
MARK = dict(mark=True)

print('боевые значения')
check(R.MIN_FREE_GB == 5.0 and R.MIN_FREE_RENDER_GB == 1.5, f'резерв мешей {R.MIN_FREE_GB:g}, резерв рендера {R.MIN_FREE_RENDER_GB:g} ГБ')
check(R.MACHINE_PREFIXES == ('rendermachine',), f'префикс рендер-машины по умолчанию {R.MACHINE_PREFIXES}')

print('что считается меткой машины')
check(R.is_machine_mark('rendermachine', 'ready.json', 300), 'rendermachine/ready.json 300 байт — метка')
check(R.is_machine_mark('rendermachine', 'controller.json', 300) and R.is_machine_mark('rendermachine', 'controller-render-4090m14.json', 300), 'controller*.json — метка')
check(not R.is_machine_mark('mesh-7/abc', 'ready.json', 300), 'ready.json в префиксе меша — не метка')
check(not R.is_machine_mark('mesh-7/abc', 'meta.json', 300), 'малый json меша — не метка')
check(not R.is_machine_mark('rendermachine', 'notes.json', 300), 'другое имя в rendermachine — не метка')
check(not R.is_machine_mark('rendermachine', 'ready.json', 64 * KB + 1) and not R.is_machine_mark('rendermachine', 'ready.json', 0), 'больше 64 КБ или пустой — не метка')
check(not R.is_machine_mark('rendermachine-x', 'ready.json', 300), 'префикс сравнивается по сегменту целиком (rendermachine-x — чужой)')

print('свободно 3 ГБ (между 1,5 и 5)')
with_free(3.0)
check(R._would_refuse(50 * MB) != '', 'меш 50 МБ — 507 (защита мешей на месте)')
check(R._would_refuse(300) != '', 'малый json меша (300 байт, не метка) — 507 (приёмка 66 P2)')
check(R._would_refuse(64 * KB) != '', 'малый файл 64 КБ, не метка — 507')
check(R._would_refuse(300, **MARK) == '', 'метка машины 300 байт — принимается')
check(R._would_refuse(64 * KB, **MARK) == '', 'метка ровно 64 КБ — принимается')
check(R._would_refuse(250 * KB, served=True) == '', 'кадр заказа в renderjobs (250 КБ) — принимается')
check(R._would_refuse(60 * MB, served=True) == '', 'пакет сцены в renderjobs (60 МБ) — принимается')
check(R._would_refuse(8 * MB, asset=True) == '', 'ассет в renderassets — принимается')
check(R._would_refuse() != '', 'проба готовности (0 байт): «не готов» — мерка мешей прежняя')

print('свободно 1,2 ГБ — ниже резерва рендера')
with_free(1.2)
check(R._would_refuse(300, **MARK) != '', 'метка 300 байт — 507 (диск не добиваем)')
check(R._would_refuse(250 * KB, served=True) != '', 'кадр в renderjobs — 507')
check(R._would_refuse(8 * MB, asset=True) != '', 'ассет — 507')

print('свободно 6 ГБ — всё как раньше')
with_free(6.0)
check(R._would_refuse(50 * MB) == '' and R._would_refuse(300) == '' and R._would_refuse() == '', 'меш и малый json принимаются, проба готова')

print('общий резерв ниже рендерного — действует общий')
R.MIN_FREE_GB = 0.5
check(R.min_free_for(300, mark=True) == 0.5 and R.min_free_for(10 * MB, served=True) == 0.5, 'min(общий, рендерный)')
R.MIN_FREE_GB = 5.0

print('каталог мешей дорос до 8 ГБ (MAX_DIR_GB), свободно 10 ГБ — метку машины потолок мешей не касается (приёмка 67, P2)')
import json  # noqa: E402
import time  # noqa: E402
with_free(10.0)
R._SIZE.update(bytes=int(8 * 2 ** 30), reserved=0, inited=True, at=time.time())      # dir_gb() = 8,0 ГБ: предел 8 достигнут
check(R.dir_gb() >= R.MAX_DIR_GB, f'стенд: каталог мешей {R.dir_gb():.1f} ГБ ≥ предела {R.MAX_DIR_GB:g}')
check(R._would_refuse(300, **MARK) == '', 'метка машины 300 байт при каталоге 8 ГБ и 10 ГБ свободных — принимается')
check(R._would_refuse(64 * KB, **MARK) == '', 'метка 64 КБ при каталоге 8 ГБ — принимается')
check(R._would_refuse(50 * MB) != '' and R._would_refuse(300) != '', 'меш и малый json меша при каталоге 8 ГБ — по-прежнему 507 (потолок мешей на месте)')

print('префикс машины: salad-groups.json (render_machine.sink_prefix) ↔ MESH_MACHINE_PREFIXES приёмника')
_groups = json.load(open(os.path.join(HERE, '..', 'rules', 'salad-groups.json'), encoding='utf-8'))
_sp = _groups['render_machine']['sink_prefix'].strip('/')
check(_sp in R.MACHINE_PREFIXES, f'sink_prefix «{_sp}» входит в MESH_MACHINE_PREFIXES приёмника {R.MACHINE_PREFIXES}')
check(R.is_machine_mark(_sp, 'ready.json', 300), f'ready.json в префиксе из salad-groups.json («{_sp}») приёмник считает меткой')

print('настоящие PUT по HTTP, свободно 3 ГБ')
with_free(3.0)
srv = ThreadingHTTPServer(('127.0.0.1', 0), R.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f'http://127.0.0.1:{srv.server_address[1]}'


def put(path: str, body: bytes) -> int:
    req = urllib.request.Request(base + '/staging/' + path, data=body, method='PUT', headers={'Authorization': 'Bearer tok-test'})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            r.read()
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


try:
    c = put('rendermachine/ready.json', b'{"ready": true}')
    check(200 <= c < 300, f'PUT rendermachine/ready.json → {c} (метка машины принята)')
    c = put('rendermachine/controller-g1.json', b'{"alive": 1}')
    check(200 <= c < 300, f'PUT rendermachine/controller-g1.json → {c}')
    staging = os.path.join(os.environ['MESH_ROOT'], 'rendermachine', '.staging')
    marks = ['controller-g1.json', 'ready.json']
    for name in ('ready-proba.json', 'notes.json'):               # не метки: 507, а отметки контроллера и машины остаются (14.12: сносились все)
        c = put(f'rendermachine/{name}', b'{"n": 1}')
        check(c == 507, f'PUT rendermachine/{name} (не метка) → {c}, ждём 507')
        have = sorted(os.listdir(staging)) if os.path.isdir(staging) else []
        check(have == marks, f'после отказа на {name} отметки на месте: {have}')
    os.makedirs(os.path.join(os.environ['MESH_ROOT'], 'mesh-888', '.staging'), exist_ok=True)
    with open(os.path.join(os.environ['MESH_ROOT'], 'mesh-888', '.staging', 'part.bin'), 'wb') as f:
        f.write(b'x' * 10)
    c = put('mesh-888/meta.json', b'{"n": 1}')
    check(c == 507 and not os.path.exists(os.path.join(os.environ['MESH_ROOT'], 'mesh-888', '.staging')),
          f'контроль: у меша отказ по-прежнему убирает недокачанный комплект ({c})')
    c = put('mesh-777/meta.json', b'{"n": 1}')
    check(c == 507, f'PUT mesh-777/meta.json (малый json меша) → {c}, ждём 507')
    c = put('mesh-777/ready.json', b'{"ready": true}')
    check(c == 507, f'PUT mesh-777/ready.json (то же имя, префикс меша) → {c}, ждём 507')
    c = put('rendermachine/notes.json', b'{}')
    check(c == 507, f'PUT rendermachine/notes.json (чужое имя) → {c}, ждём 507')
    c = put('renderjobs/job1/result.json', b'{"ok": 1}')
    check(200 <= c < 300, f'PUT renderjobs/job1/result.json → {c} (раздаваемый префикс принят)')

    # приёмка 67, P2: каталог мешей 8 ГБ, свободно 10 ГБ
    with_free(10.0)
    R._SIZE.update(bytes=int(8 * 2 ** 30), reserved=0, inited=True, at=time.time())
    c = put('rendermachine/ready.json', b'{"ready": true, "at": 2}')
    check(200 <= c < 300, f'PUT rendermachine/ready.json при каталоге 8 ГБ, свободно 10 → {c} (метка принята)')
    c = put('mesh-778/model.glb', b'x' * 1024)
    check(c == 507, f'PUT mesh-778/model.glb при каталоге 8 ГБ → {c}, ждём 507 (меш — отказ)')
    # отказ по МЕСТУ метку машины не стирает .staging; отказ меша — стирает, как раньше
    _stg = R.safe('rendermachine', '.staging')
    os.makedirs(_stg, exist_ok=True)
    _probe = os.path.join(_stg, 'probe-keep.json')
    open(_probe, 'w').write('{}')
    with_free(1.0)                                                      # ниже резерва рендера (1,5): отказ по месту
    c = put('rendermachine/ready.json', b'{"ready": true, "at": 3}')
    check(c == 507, f'PUT rendermachine/ready.json при 1 ГБ свободных → {c}, ждём 507')
    check(os.path.isdir(_stg) and os.path.exists(_probe), 'отказ по месту метке машины НЕ стирает rendermachine/.staging')
    _mst = R.safe('mesh-779', '.staging')
    os.makedirs(_mst, exist_ok=True)
    open(os.path.join(_mst, 'part1.bin'), 'w').write('x')
    c = put('mesh-779/model.glb', b'x' * 1024)
    check(c == 507 and not os.path.exists(_mst), f'отказ меша (→ {c}) по-прежнему стирает его .staging (прежнее поведение)')
finally:
    srv.shutdown()

print('ИТОГ:', 'FAIL ' + str(len(FAILS)) if FAILS else 'OK')
sys.exit(1 if FAILS else 0)
