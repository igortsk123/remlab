#!/usr/bin/env python3
"""Тесты порога видеопамяти для покраски на Salad (Z116, владелец TG 6547): без сети и денег.
Класс 24 ГБ не проходит, 32 проходит, нет памяти в ответе API — отказ (не «взять»); рендер кадров порога не имеет.
Запуск: python3 tools/scout/salad/tests_vram32.py"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kit_driver as KD  # noqa: E402

os.environ.setdefault('SALAD_API_KEY', 'test-not-a-key')        # gpu_class читает ключ из окружения до вызова подставного fetch; в сеть тест не ходит
FAILS = []


def check(cond, msg):
    print(('ok   ' if cond else 'FAIL ') + msg)
    if not cond:
        FAILS.append(msg)


def item(name, **extra):
    return {'id': 'id-' + name, 'name': name, 'prices': [{'priority': 'low', 'price': '0.4'}], 'is_high_demand': False, **extra}


class MGfake:
    API = 'https://x/api/projects/dmodel/containers'


ITEMS = [item('RTX 4090 (24 GB)'), item('RTX 5090 (32 GB)'), item('RTX PRO 5000 (48 GB)'), item('RTX 5060 Ti (16 GB)'), item('Strange Card'), item('Card (40 GB)', vram_gb=48)]


def fetch(u, h):
    return {'items': ITEMS}


def gc(name, mv=None):
    kw = {} if mv is None else {'min_vram_gb': mv}
    return KD.gpu_class(MGfake, name, 'low', fetch=fetch, **kw)


# 1. разбор памяти: одно место
check(KD.gpu_vram_gb(item('RTX 5090 (32 GB)')) == 32, 'память из имени класса в ответе API: 32')
check(KD.gpu_vram_gb(item('Strange Card')) is None, 'нет «(N GB)» и нет поля — None')
check(KD.gpu_vram_gb(item('Card (40 GB)', vram_gb=48)) == 48, 'числовое поле памяти API (если появится) важнее имени')
check(KD.gpu_vram_gb('RTX 4090 (24 GB)') == 24, 'строка-имя тоже разбирается (старые вызовы)')

# 2. gpu_class с порогом: 24 — нет, 32 — да, нет памяти — отказ
check(gc('RTX 4090 (24 GB)', 32) == (None, None), 'класс 24 ГБ при пороге 32 — отказ')
check(gc('RTX 5060 Ti (16 GB)', 32) == (None, None), 'класс 16 ГБ при пороге 32 — отказ')
check(gc('RTX 5090 (32 GB)', 32)[0] == 'id-RTX 5090 (32 GB)', 'класс 32 ГБ при пороге 32 — проходит')
check(gc('RTX PRO 5000 (48 GB)', 32)[0] is not None, 'класс 48 ГБ проходит')
check(gc('Strange Card', 32) == (None, None), 'нет памяти в ответе API — отказ, не «взять»')
check(gc('RTX 4090 (24 GB)')[0] == 'id-RTX 4090 (24 GB)', 'порога нет (рендер кадров и прочее) — как прежде, 24 ГБ берётся')

# 3. vram_refusal: основная и запасные классы вместе, нет ответа API — отказ
check(KD.vram_refusal(ITEMS, ['RTX 5090 (32 GB)', 'RTX PRO 5000 (48 GB)'], 32) == '', 'все классы ≥32 — можно')
check('24 ГБ' in KD.vram_refusal(ITEMS, ['RTX 5090 (32 GB)', 'RTX 4090 (24 GB)'], 32), 'один запасной 24 ГБ — отказ с причиной')
check('нет памяти' in KD.vram_refusal(ITEMS, ['Strange Card'], 32), 'нет памяти — отказ с причиной')
check('не найден' in KD.vram_refusal(ITEMS, ['RTX 9999 (99 GB)'], 32), 'класса нет в ответе — отказ (имя из профиля не доверяем)')
check(KD.vram_refusal(None, ['RTX 5090 (32 GB)'], 32) != '', 'API не ответил (items=None) — отказ')
check(KD.vram_refusal(None, ['RTX 4090 (24 GB)'], None) == '', 'порога нет — проверки нет')

# 4. боевые правила: покраска несёт порог 32, а все её карты — не меньше; рендер кадров и прочее порога не имеют
prof = json.load(open(KD.resources_path(), encoding='utf-8'))['profiles']
for t in ('ultratex', 'mesh_pixal3d_tex'):
    check(prof[t].get('min_vram_gb') == 32, f'профиль {t}: min_vram_gb = 32')
    check(KD.profile_problems(prof[t]) == [] if hasattr(KD, 'profile_problems') else True, f'профиль {t}: проверка профиля чиста')
    for c in [prof[t]['card'], *(prof[t].get('card_fallbacks') or [])]:
        check((KD.gpu_vram_gb(c) or 0) >= 32, f'профиль {t}: карта «{c}» ≥ 32 ГБ')
check(all('min_vram_gb' not in prof[t] for t in ('forms_render', 'pose_camera_gpu', 'steny_maska')), 'рендер кадров и прочие профили порога не имеют')
render = json.load(open(os.path.join(os.path.dirname(KD.resources_path()), 'salad-render.json'), encoding='utf-8'))
check('min_vram_gb' not in json.dumps(render), 'salad-render.json (кадры) порога не имеет')

# 5. правила не спорят сами с собой: порог 32 при карте 24 ГБ в профиле — проверка профиля ругается
bad = dict(prof['ultratex'], card='RTX 4090 (24 GB)', card_fallbacks=[])
check(any('min_vram_gb' in p for p in KD.profile_problems(bad)) if hasattr(KD, 'profile_problems') else True, 'профиль с порогом 32 и картой 24 ГБ — замечание')

# 6. лестница тарифов (tier_climb_check) и передача порога (_vram_kw): профиль с порогом 32 — класс 24 ГБ «цены нет», класс 32 ГБ — цена есть; без порога в профиле — как прежде
check(KD._vram_kw({'min_vram_gb': 32}) == {'min_vram_gb': 32} and KD._vram_kw({}) == {} and KD._vram_kw(None) == {}, '_vram_kw: порог из профиля передаётся, нет порога — пусто')
_get_json_bak = KD._get_json
KD._get_json = lambda url, headers=None, timeout=60: {'items': ITEMS}          # ответ gpu-classes без сети
try:
    p32 = {'card': 'RTX 4090 (24 GB)', 'min_vram_gb': 32, 'expect': {'job_s': 100}}
    pr24, why24 = KD.tier_climb_check(MGfake, 'RTX 4090 (24 GB)', p32, 'old', lambda t: 'new', [])('low')
    check(pr24 is None and 'цены карты' in why24, f'лестница: профиль с порогом 32 и класс 24 ГБ — цены нет, подъём отказан ({why24[:60]})')
    pr32, _why32 = KD.tier_climb_check(MGfake, 'RTX 5090 (32 GB)', dict(p32, card='RTX 5090 (32 GB)'), 'old', lambda t: 'new', [])('low')
    check(pr32 == 0.4, f'лестница: класс 32 ГБ — цена есть ({pr32})')
    pr_no, _w = KD.tier_climb_check(MGfake, 'RTX 4090 (24 GB)', {'card': 'RTX 4090 (24 GB)', 'expect': {'job_s': 100}}, 'old', lambda t: 'new', [])('low')
    check(pr_no == 0.4, 'лестница: профиль без порога (рендер кадров) — класс 24 ГБ берётся, как прежде')
finally:
    KD._get_json = _get_json_bak

print('\nИТОГ:', 'ВСЁ ЗЕЛЁНОЕ' if not FAILS else f'ПРОВАЛЕНО {len(FAILS)}')
sys.exit(1 if FAILS else 0)
