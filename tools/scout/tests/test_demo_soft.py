"""Мягкое комплекта — в списке и в «Улучшить фото», но не в 3D (demo-24, владелец 23.10). Без сети, базы и модели.

Владелец: «они должны быть в списке, но появляться на 3D-модели не должны, а отправляться в GPT должны; нет смысла из них меши
делать». Стенд проверяет:
  1) роли — одно правило канона: `asset_strategy.soft_roles` (стратегия cutout без настольного декора) = экспорт = сцена сервера;
  2) экспорт кладёт мягкое строками варианта без модели (`msid` пуст), лента замен мягкого — без конверта размера и меша;
  3) сцена сервера (`decor_layout`) мягкое не ставит — ни на столешницу, ни в «дорисовать как декор»;
  4) запрос «Улучшить»: мягкое — третьим листом и местом словами, шторы товаром вместо «шторы под стиль», исключение из правила
     «не выдумывать подушки»; без мягкого текст прежний; третий лист реально уходит в модель.
    ~/venvs/scout/bin/python tools/scout/tests/test_demo_soft.py"""
import ast
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'services', 'planner-solver'))   # CI: draft_render держит путь DEV-машины
fails = 0


def check(name, cond, info=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {info}' if info and not cond else ''))
    fails += 0 if cond else 1


import asset_strategy as AS  # noqa: E402
import draft_render as DR  # noqa: E402
import flat215_demo as F  # noqa: E402
import improve_mode as IM  # noqa: E402
import catalog_media as CM  # noqa: E402

# Каталог — без базы (в CI её нет, DEV-база в тест не ходит): товаров теста (mid 1 / eid c, 112923:vigge, …) в живом каталоге нет —
# `media()` отдаёт None и `_price` берёт цену самой карточки; пустой кэш даёт то же самое без обращения к `remlab-devdb` (T-20261119-114)
CM._CACHE = {}

# 1) роли
check('канон: мягкое = cutout без настольных часов', AS.soft_roles() == {'плед', 'подушка', 'покрывало', 'полка', 'шторы'},
      str(AS.soft_roles()))
check('экспорт и сцена сервера — то же правило', set(F.soft_roles()) == AS.soft_roles()
      and all(F.soft_role(r) and DR.soft_role(r) for r in ('подушка', 'подушка 2', 'шторы', 'плед')))
check('ваза, часы, диван — не мягкое', not any(F.soft_role(r) or DR.soft_role(r) for r in ('ваза', 'часы', 'диван', 'кресло 2')))
_UNTIL = set(AS._load().get('soft_until_models') or ())
check('мягкому меш не положен (канон), кроме «мягкое до моделей»', AS.soft_roles() - _UNTIL <= AS.non_mesh_roles()
      and AS.soft_roles() <= F.NOMESH_ROLES | {'полка'})
check('подушка: меш генерируется (ADR-0402), показ /demo пока мягкий (T-20261113-03)',
      _UNTIL == {'подушка'} and AS.strategy('подушка') == 'hunyuan3d' and AS.front('подушка') == 'none'
      and 'подушка' not in AS.non_mesh_roles() and F.soft_role('подушка'))

# 2) экспорт: строка ленты мягкого
keep = (sys.modules.get('img_alive'), F._basis, F._pack_of)
import types  # noqa: E402
sys.modules['img_alive'] = types.SimpleNamespace(alive_now=lambda u: True)
F._basis = lambda mid, eid: 'feed'
F._pack_of = lambda mid, eid, name: 1
try:
    curt = {'mid': 1, 'eid': 'c', 'name': 'Шторы', 'price': 10459, 'w': 260, 'd': None, 'h': 300, 'img': '//i/c.jpg', 'url': 'https://s/c'}
    row = F.set_feed_row('шторы', curt, 'сканди')
    check('лента: шторы без глубины — в ленте (конверта размера нет)', bool(row) and row['price'] == 10459, str(row))
    check('лента: у мягкого нет модели', bool(row) and row['msid'] is None and row.get('soft') is True)
    check('лента: без ссылки в магазин или цены — нет строки',
          F.set_feed_row('шторы', {**curt, 'url': None}, 'сканди') is None
          and F.set_feed_row('подушка', {**curt, 'price': None}, 'сканди') is None)
finally:
    if keep[0] is None:
        sys.modules.pop('img_alive', None)
    else:
        sys.modules['img_alive'] = keep[0]
    F._basis, F._pack_of = keep[1], keep[2]

# 2б) мягкое, у которого каталог снял роль (детская линия «Вигге», правки 23.10): не в ленту, в варианте — замена
import mesh_queue  # noqa: E402
keep_db = mesh_queue.db
asked = []
mesh_queue.db = lambda q: (asked.append(q), [['112923:vigge']])[1]
try:
    bank = [{'items': {'подушка 2': {'mid': 112923, 'eid': 'vigge', 'name': 'Подушка divan.ru Вигге'},
                       'ваза': {'mid': 1, 'eid': 'v', 'name': 'Ваза'}, 'диван': {'mid': 2, 'eid': 's', 'name': 'Диван'}}}]
    lost = F.soft_lost(bank)
    check('без роли в каталоге: спрашиваем только мягкое банка', lost == {'112923:vigge'} and "'112923:vigge'" in asked[0]
          and "'1:v'" not in asked[0] and "'2:s'" not in asked[0], str(asked))
    sys.modules['img_alive'] = types.SimpleNamespace(alive_now=lambda u: True)
    F._basis, F._pack_of = (lambda mid, eid: 'feed'), (lambda mid, eid, name: 1)
    F._SOFT_LOST.clear()
    F._SOFT_LOST.update(lost)
    vig = {'mid': 112923, 'eid': 'vigge', 'name': 'Подушка divan.ru Вигге', 'price': 4490, 'img': '//i/v.jpg', 'url': 'https://s/v'}
    check('лента: мягкое без роли в каталоге — не предлагаем', F.set_feed_row('подушка', vig, 'сканди') is None
          and F.set_feed_row('подушка', {**vig, 'eid': 'ok'}, 'сканди') is not None)
    mesh_queue.db = lambda q: (_ for _ in ()).throw(RuntimeError('нет базы'))
    check('нет базы — пусто: сбой пробы не снимает товары', F.soft_lost(bank) == set())
finally:
    mesh_queue.db = keep_db
    F._SOFT_LOST.clear()
    F._basis, F._pack_of = keep[1], keep[2]
    if keep[0] is None:
        sys.modules.pop('img_alive', None)
    else:
        sys.modules['img_alive'] = keep[0]

SRC = open(os.path.join(HERE, '..', 'flat215_demo.py'), encoding='utf-8').read()
FUNCS = {n.name: ast.get_source_segment(SRC, n) for n in ast.parse(SRC).body if isinstance(n, ast.FunctionDef)}
check('экспорт варианта: мягкое — в список варианта, модель обнулена',
      "soft = soft_role(role)" in FUNCS['set_decor'] and "sk['msid'] = None" in FUNCS['set_decor']
      and "set_decor(items, dims_unknown" in FUNCS['build'])
check('данные: правило ролей уходит странице (rules.soft_roles)',   # один набор правил страницы (T-20261119-98): page_rules() зовёт build
      "'soft_roles': soft_roles()" in FUNCS['page_rules'] and "**page_rules()" in FUNCS['build'])
check('сборка: мягкое без роли в каталоге меняется из ленты сборки, нечем — строка снята; показуемой вазой мягкое не меняем',
      '_SOFT_LOST.update(soft_lost(sets))' in FUNCS['build'] and "p.get('soft') and p.get('sid') not in taken" in FUNCS['build']
      and 'soft_dropped.append' in FUNCS['build'] and "if soft_role(d.get('role')):\n                continue" in FUNCS['build'])

# 3) сцена сервера
pay = {'items': [{'role': 'столик', 'x': 200, 'y': 150, 'rot': 0, 'w': 120, 'd': 60, 'h': 40}],
       'decor': [{'role': 'ваза', 'sku': {'name': 'Ваза', 'w': 15, 'd': 15, 'h': 25}},
                 {'role': 'подушка', 'sku': {'name': 'Подушка', 'w': 45, 'd': 45, 'h': 11}},
                 {'role': 'шторы', 'sku': {'name': 'Шторы', 'w': 260, 'h': 300}}]}
placed, rest = DR.decor_layout(pay)
check('сцена: ваза — на столике', [p['decor']['role'] for p in placed] == ['ваза'])
check('сцена: мягкого нет ни в поставленном, ни в «дорисовать как декор»',
      not any(DR.soft_role(d['role']) for d in rest) and not any(DR.soft_role(p['decor']['role']) for p in placed))

# 4) запрос «Улучшить»
soft = IM.soft_items(pay)
check('запрос: мягкое берётся из списка варианта', [d['role'] for d in soft] == ['подушка', 'шторы'])
sl = IM.soft_list(soft, 1, pay['items'] + [{'role': 'диван'}])
check('место словами: подушка — на диване, шторы — на окне',
      'sofa' in sl[0]['place'] and 'window' in sl[1]['place'] and sl[0]['size_cm'] == '45×45', str(sl))
# ШТОРЫ (T-20261112-113): в модель — длина полотна, ширина на окне — по окну; ширина рулона (260/300 см) не уходит — по ней модель
# растягивала панели по стене за мебель и сужала окно
check('шторы: длина полотна, ширина — по окну, без ширины рулона',
      sl[1].get('length_cm') == 300 and 'size_cm' not in sl[1] and 'window width' in sl[1].get('hung_width', '')
      and '260' not in json.dumps(sl[1], ensure_ascii=False) and 'little past the window frame' in sl[1]['place'], str(sl[1]))
th = IM.soft_list([{'role': 'плед', 'sku': {'name': 'Плед'}}], 1, [{'role': 'кресло'}])
th2 = IM.soft_list([{'role': 'плед', 'sku': {'name': 'Плед'}}], 1, [{'role': 'диван'}])
check('плед — на кресле, без кресла — на подлокотнике дивана', 'armchair' in th[0]['place'] and 'sofa arm' in th2[0]['place'])
p0 = IM.prompt_for('сканди')
p1 = IM.prompt_for('сканди', None, None, None, None, None, sl)
check('без мягкого: две картинки и «шторы под стиль», блока нет',
      p0.startswith('You are given TWO images') and 'DRESS THE WINDOW WITH CURTAINS' in p0 and 'SOFT TEXTILES' not in p0)
check('с мягким: три картинки, блок SOFT TEXTILES со списком', p1.startswith('You are given THREE images')
      and 'SOFT TEXTILES FROM IMAGE 3 — MUST BE ADDED' in p1 and '"item": "cushion"' in p1)
check('с мягким: шторы — товар с листа, не «под стиль»', 'HANG THE CURTAINS FROM IMAGE 3 (#2)' in p1
      and 'DRESS THE WINDOW WITH CURTAINS' not in p1)
check('шторы товаром и «под стиль»: одно правило CURTAINS (окно не сужать, за мебель не вешать) — один раз',
      p1.count(IM.CURTAINS) == 1 and p0.count(IM.CURTAINS) == 1 and 'Never narrow, shift' in IM.CURTAINS
      and 'never hangs behind, over or through furniture' in IM.CURTAINS)
check('с мягким: исключение из «не выдумывать подушки» — в жёстких правилах',
      'EXCEPTION: the cushions and throws listed under SOFT TEXTILES' in p1
      and p1.index('EXCEPTION: the cushions') < p1.index('STYLE GUIDE'))
pd = IM.prompt_for('сканди', [{'role': 'ваза'}], None, None, None, None, IM.soft_list(soft, 2, pay['items']))
check('декор и мягкое вместе: декор — по своим номерам на опору, мягкое — после',
      'Every decor item on IMAGE 3 (#1)' in pd and 'HANG THE CURTAINS FROM IMAGE 3 (#3)' in pd)
# ДЕКОР ПО МЕСТУ (T-113): картины — на стену над диваном, люстра — над зоной отдыха; на столешницу — только остальное, номера как на листе
pa = IM.prompt_for('современный', [{'role': 'ваза'}, {'role': 'люстра'}, {'role': 'картина'}, {'role': 'картина 2'}], None, None, None,
                   None, IM.soft_list(soft, 5, pay['items']))
check('декор по месту: ваза — на столешницу (#1), картины #3, #4 — на стену, люстра #2 — к потолку, шторы — #6',
      'Every decor item on IMAGE 3 (#1) has to appear' in pa and 'WALL ART #3, #4 from IMAGE 3' in pa
      and 'centred above the sofa' in pa and 'never above a window, door or radiator' in pa
      and 'CEILING LAMP #2 from IMAGE 3' in pa and 'above the seating area' in pa and 'HANG THE CURTAINS FROM IMAGE 3 (#6)' in pa, pa[:200])
po = IM.prompt_for('современный', [{'role': 'картина'}])
check('только картина: строки «на столешницу» нет', 'standing ON an existing horizontal' not in po and 'WALL ART #1 from IMAGE 3' in po)
check('контур мебели — в жёстких правилах', 'never enlarge, stretch or widen a product' in pa
      and pa.index('never enlarge, stretch') < pa.index('STYLE GUIDE'))
RSRC = open(os.path.join(HERE, '..', 'draft_render.py'), encoding='utf-8').read()
check('третий лист уходит в модель (был только в тексте)', "built.get('dsheet') is not None and 'IMAGE 3' in prompt" in RSRC)
ISRC = open(os.path.join(HERE, '..', 'improve_mode.py'), encoding='utf-8').read()
check('оба сборщика отдают третий лист и мягкое в промпт',
      # П1.50: номера IMAGE 3 начинаются с n3 (без состава набора n3 = 1 — как прежнее len(decor) + 1)
      ISRC.count("'dsheet': dsheet") == 2 and ISRC.count("soft_list(soft, C['n3'] + len(decor)") == 2)

ASRC = open(os.path.join(HERE, '..', 'scene_artifacts.py'), encoding='utf-8').read()
check('ночная проверка сцены не ищет модель у мягкого', '_AS.soft_roles()' in ASRC)

print('итог:', 'FAIL' if fails else 'OK')
sys.exit(1 if fails else 0)
