#!/usr/bin/env python3
"""Фазы гейта «сеты только с мешами» (ADR-0131; п.42, владелец TG 6354, 17.12.2026) — без базы.

Первая ступень — `shadow` по умолчанию: только отчёт покрытия, НИЧЕГО не режет. Опечатка в `MESH_GATE_PHASE` жёсткую фазу не включает.
Цифры покрытия — чистая функция `coverage_numbers` на выдуманных сетах.

  python3 tools/scout/tests/test_mesh_ready_phase.py
"""
from __future__ import annotations

import os
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_mesh_ready_phase')

SCOUT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SCOUT)

import mesh_ready as MR  # noqa: E402

bad = 0


def ok(name, cond, extra=''):
    global bad
    print(('  ✓ ' if cond else '  ✗ ') + name + (f' — {extra}' if extra and not cond else ''))
    bad += 0 if cond else 1


def faza(v):
    if v is None:
        os.environ.pop('MESH_GATE_PHASE', None)
    else:
        os.environ['MESH_GATE_PHASE'] = v


# --- 1. фазы
faza(None)
ok('по умолчанию — shadow, не режет', MR.gate_phase() == 'shadow' and MR.gate_active() is False)
for v in ('off', 'shadow'):
    faza(v)
    ok(f'{v}: не режет', MR.gate_active() is False)
for v in ('hard_new', 'rolling', 'full'):
    faza(v)
    ok(f'{v}: режет', MR.gate_phase() == v and MR.gate_active() is True)
for v in ('hard-new', 'HARD_NEW', '', 'hard'):
    faza(v)
    ok(f'опечатка «{v}» → shadow, жёсткая не включается', MR.gate_phase() == 'shadow' and MR.gate_active() is False)

# --- 2. потребители гейта не режут на первой ступени, даже когда меша нет
faza(None)
MR.mesh_ready = lambda sku, consumer=None: False             # меша нет ни у кого
import slot_contract as SC  # noqa: E402
ok('slot_contract.mesh_ok: shadow — пропускает', SC.mesh_ok('1:x') is True)
faza('hard_new')
ok('slot_contract.mesh_ok: hard_new — режет без меша', SC.mesh_ok('1:x') is False)
faza(None)

# --- 3. цифры покрытия
SETS = [
    {'items': {'диван 1': {'mid': 1, 'eid': 'a'}, 'кресло 1': {'mid': 1, 'eid': 'b'}}},     # оба с мешем → полностью
    {'items': {'диван 1': {'mid': 1, 'eid': 'a'}, 'люстра 1': {'mid': 1, 'eid': 'c'}}},     # диван есть, люстры нет → частично
    {'items': {'люстра 1': {'mid': 1, 'eid': 'c'}, 'торшер 1': {'mid': 1, 'eid': 'd'}}},    # ни одного
    {'items': {}},                                                                           # пустой — ни к чему не относится
]
c = MR.coverage_numbers(SETS, lambda k: k in ('1:a', '1:b'))
ok('сетов: всего 4, полностью 1, частично 1, ни одного 1', c['sets'] == {'vsego': 4, 'polnostyu': 1, 'chastichno': 1, 'ni_odnogo': 1}, str(c['sets']))
ok('hard_new не собрала бы 2 (частично + ни одного); пустой не считается', c['otrezala_by_hard_new'] == 2)
ok('товары: 4 разных, с мешем 2', c['sku'] == {'vsego': 4, 'gotovo': 2}, str(c['sku']))
ok('ячейки: 6, с мешем 3', c['slotov'] == {'vsego': 6, 'gotovo': 3}, str(c['slotov']))
ok('люстра: 2 ячейки, 0 с мешем, нет меша в 2 сетах', c['roli']['люстра'] == {'slotov': 2, 'gotovo': 0, 'sku': 1, 'sku_gotovo': 0, 'setov_bez_mesha': 2}, str(c['roli']['люстра']))
ok('диван: 2 ячейки, обе с мешем', c['roli']['диван']['gotovo'] == 2 and c['roli']['диван']['setov_bez_mesha'] == 0)

print('ИТОГ:', 'всё ок' if not bad else f'ошибок {bad}')
sys.exit(1 if bad else 0)
