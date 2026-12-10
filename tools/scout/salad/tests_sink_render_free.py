#!/usr/bin/env python3
"""Резерв свободного места приёмника для РЕНДЕРА (T-20261210-p-demofoto). БЕЗ сети и Salad.

10.12 свободно было 3,7 ГБ при резерве 5: приёмник отвечал 507 даже на `ready.json` в 300 байт, машина рендера не «прогревалась»,
кнопка «Сделать фото» не давала кадр. Стенд закрепляет:
  1) меш (крупный файл, не раздаваемый префикс) при свободных 3,7 ГБ — по-прежнему 507 (защита сервера не ослаблена);
  2) метка машины (малый файл, `rendermachine`) при тех же 3,7 ГБ — принимается;
  3) раздаваемые префиксы и ассеты (кадры, пакет сцены) при 3,7 ГБ — принимаются;
  4) ниже своего резерва рендера (1,5 ГБ) отказ есть и у них — диск не добиваем до нуля;
  5) проба готовности (/health, /ready: 0 байт) судит по мерке мешей: при 3,7 ГБ «не готов».

Запуск: python tools/scout/salad/tests_sink_render_free.py
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.append(os.path.join(HERE, '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('tests_sink_render_free')

os.environ['MESH_ROOT'] = tempfile.mkdtemp(prefix='sink-renderfree-')
os.environ['MESH_SINK_TOKEN'] = 'tok-test'
os.environ.pop('MESH_MIN_FREE_GB', None)               # боевые значения по умолчанию: 5 и 1,5
os.environ.pop('MESH_MIN_FREE_RENDER_GB', None)
import receiver as R  # noqa: E402

FAILS: list = []


def check(cond: bool, what: str) -> None:
    print(('  ✓ ' if cond else '  ✗ ') + what)
    if not cond:
        FAILS.append(what)


def with_free(gb: float):
    R.free_gb = lambda: gb


KB, MB = 1024, 2 ** 20

print('боевые значения')
check(R.MIN_FREE_GB == 5.0 and R.MIN_FREE_RENDER_GB == 1.5, f'резерв мешей {R.MIN_FREE_GB:g}, резерв рендера {R.MIN_FREE_RENDER_GB:g} ГБ')

print('свободно 3,7 ГБ (как 10.12)')
with_free(3.7)
check(R._would_refuse(50 * MB) != '', 'меш 50 МБ — 507 (защита мешей на месте)')
check(R._would_refuse(2 * MB) != '', 'не раздаваемый префикс, 2 МБ — 507 (малым считается только ≤ 64 КБ)')
check(R._would_refuse(300) == '', 'метка машины 300 байт (ready.json) — принимается')
check(R._would_refuse(64 * KB) == '', 'малый файл ровно 64 КБ — принимается')
check(R._would_refuse(64 * KB + 1) != '', 'малый файл 64 КБ + 1 байт — уже 507')
check(R._would_refuse(250 * KB, served=True) == '', 'кадр заказа в renderjobs (250 КБ) — принимается')
check(R._would_refuse(60 * MB, served=True) == '', 'пакет сцены в renderjobs (60 МБ) — принимается')
check(R._would_refuse(8 * MB, asset=True) == '', 'ассет в renderassets — принимается')
check(R._would_refuse() != '', 'проба готовности (0 байт): «не готов» — мерка мешей прежняя')

print('свободно 1,2 ГБ — ниже резерва рендера')
with_free(1.2)
check(R._would_refuse(300) != '', 'метка 300 байт — 507 (диск не добиваем)')
check(R._would_refuse(250 * KB, served=True) != '', 'кадр в renderjobs — 507')
check(R._would_refuse(8 * MB, asset=True) != '', 'ассет — 507')

print('свободно 6 ГБ — всё как раньше')
with_free(6.0)
check(R._would_refuse(50 * MB) == '' and R._would_refuse() == '', 'меш принимается, проба готова')

print('общий резерв ниже рендерного — действует общий')
R.MIN_FREE_GB = 0.5
check(R.min_free_for(300) == 0.5 and R.min_free_for(10 * MB, served=True) == 0.5, 'min(общий, рендерный)')

print('ИТОГ:', 'FAIL ' + str(len(FAILS)) if FAILS else 'OK')
sys.exit(1 if FAILS else 0)
