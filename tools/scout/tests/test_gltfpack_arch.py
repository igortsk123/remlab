#!/usr/bin/env python3
"""Установщик gltfpack: на arm64 нельзя брать x86-64 бинарь релиза (Deploy prod 16.12: «Exec format error», кадры остались на старой версии).
Здесь — выбор способа по архитектуре и закреплённые суммы; саму сборку под arm64 проверяет CI `draft-image`."""
import importlib.util
import os
import re
import sys

p = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'ops', 'ustanovit_gltfpack.py')
spec = importlib.util.spec_from_file_location('ustanovit_gltfpack', p)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

bad = []
for mach, want in (('x86_64', 'zip'), ('AMD64', 'zip'), ('aarch64', 'src'), ('arm64', 'src'), ('armv7l', 'src')):
    if m.kak(mach) != want:
        bad.append(f'{mach}: ждали {want}, получили {m.kak(mach)}')
for name in ('SHA256', 'SRC_SHA256'):
    if not re.fullmatch(r'[0-9a-f]{64}', getattr(m, name)):
        bad.append(f'{name} — не sha256')
if m.VERSION[1:] not in m.SRC_URL or m.VERSION not in m.URL:
    bad.append('версия в адресах не совпадает с VERSION')

# скачивание: два таймаута подряд — третья попытка берёт; три — ошибка наружу; не сетевая ошибка не повторяется
пауз = []
сбоев = [2]


def _два_сбоя():
    if сбоев[0]:
        сбоев[0] -= 1
        raise TimeoutError('timed out')
    return b'ok'


if m._s_povtorami(_два_сбоя, 3, 7, пауз.append) != b'ok' or пауз != [7, 7]:
    bad.append(f'повтор: два таймаута → третья попытка, паузы [7, 7]; получили {пауз}')
пауз.clear()
try:
    m._s_povtorami(lambda: (_ for _ in ()).throw(TimeoutError('t')), 3, 7, пауз.append)
    bad.append('повтор: три таймаута — ждали ошибку наружу')
except TimeoutError:
    if пауз != [7, 7]:
        bad.append(f'повтор: после третьего сбоя пауз быть не должно (две до него); получили {пауз}')
try:
    m._s_povtorami(lambda: (_ for _ in ()).throw(ValueError('v')), 3, 7, пауз.append)
    bad.append('повтор: ValueError не сетевая — должна уходить сразу')
except ValueError:
    pass
if m.TAJMAUT_S < 300 or m.POPYTOK != 3:
    bad.append('повтор: таймаут ≥ 300 с и 3 попытки')
if bad:
    print('FAIL:', *bad, sep='\n  ')
    sys.exit(1)
print('ok: gltfpack — x86-64 готовый, остальное из исходников; суммы на месте')
