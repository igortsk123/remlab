"""Модели 3D — только товарам из отобранных подкатегорий фида (T-20261208-26, владелец TG 4781/4783/4785).

Владелец убрал из пробы 3D три пледа и две полки одной доской и велел брать только конкретные подкатегории. Список —
`category_map.MESH_SUBCATS`. Ключи подкатегорий ниже — из каталога 08.12, не выдуманные.

  1) Пять примеров владельца не берутся.
  2) Обычные стеллажи и мебель берутся.
  3) Подкатегории с мусором (антресоли вместо стеллажей, ширмы, фурнитура, распродажа, текстиль) не берутся.
  4) Незнакомая подкатегория не берётся и попадает в журнал строкой.
  5) Все три заказа новых моделей спрашивают список: очередь (`products`), предметы наборов (`set_item_pick`), свои меши
     вариантов (`own_jobs`).
  6) Список не противоречит канону ролей: в нём только роли с мешем.
    python tools/scout/tests/test_mesh_subcats.py"""
import contextlib
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import asset_strategy as AS  # noqa: E402
import category_map as CM  # noqa: E402
import mesh_priority as MPR  # noqa: E402

fails = 0
total = 0


def check(name, cond, extra=''):
    global fails, total
    total += 1
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    fails += 0 if cond else 1


# 1) примеры владельца: (товар, магазин, categoryId, роль)
for name, mid, cid, role in (
        ('112923:15835987462966842541 полка Дальберг Юна 120x1.6', 112923, 411, 'полка'),
        ('112923:16531474628486684497 полка Барк 120x3', 112923, 411, 'полка'),
        ('93965:5100780710378582302 плед Эльбрус', 93965, 521, 'плед'),
        ('112923:10042456397354378947 плед Нескучный', 112923, 3746, 'плед'),
        ('112923:3101051752355277096 плед Теплое Сердце', 112923, 3746, 'плед')):
    check(f'не берётся: {name}', CM.mesh_subcat(mid, cid, role) == CM.MESH_NOT_PICKED, CM.mesh_subcat(mid, cid, role))

# 2) обычное берётся
for mid, cid, role in ((112923, 409, 'стеллаж'), (112923, 2295, 'витрина'), (112923, 15, 'комод'), (112923, 2, 'диван'),
                       (112923, 42, 'шкаф'), (99272, 7357, 'кашпо'), (114667, 63, 'пуф'), (93965, 965, 'кресло')):
    check(f'берётся: {mid}:{cid} {role}', CM.mesh_subcat(mid, cid, role) is None, CM.mesh_subcat(mid, cid, role))

# 2б) ответы владельца TG 4220: подушки — да; светильники tvoydom 7025 — да; распродажа — без дублей основных разделов
for why, mid, cid, role in (('подушки divan.ru', 112923, 3748, 'подушка'), ('подушки tvoydom', 99272, 7270, 'подушка'),
                            ('настенно-потолочные: люстра', 99272, 7025, 'люстра'), ('настенно-потолочные: бра', 99272, 7025, 'бра'),
                            ('распродажа: диван', 112923, 334, 'диван'), ('распродажа: пуф', 112923, 334, 'пуф')):
    check(f'берётся (TG 4220): {why}', CM.mesh_subcat(mid, cid, role) is None, CM.mesh_subcat(mid, cid, role))
check('распродажа: дубль основного раздела — не берётся, уникальный — берётся',
      CM.mesh_subcat(112923, 334, 'диван', True) == CM.MESH_DUP_MAIN and CM.mesh_subcat(112923, 334, 'диван', False) is None)
check('признак дубля касается только распродажи', CM.mesh_subcat(112923, 2, 'диван', True) is None)
check('выражение базы: то же название в другой подкатегории того же магазина',
      all(s in CM.sale_dup_sql('p') for s in ('p.shop_mid=112923', 'p.category_id=334', 'q.category_id<>p.category_id', 'lower(q.name)=lower(p.name)')))

# 3) не берётся
for why, mid, cid, role in (
        ('антресоли под «Стеллажи»', 114082, 60, 'стеллаж'),
        ('ширмы под «Шкафы и стеллажи»', 99272, 6985, 'стеллаж'),
        ('кронштейны фурнитурного магазина', 96431, 3411, 'стеллаж'),
        ('плед в распродаже', 112923, 334, 'плед'),
        ('торшер в «Настенно-потолочных» (роль не отобрана)', 99272, 7025, 'торшер'),
        ('чужая роль в отобранной подкатегории', 112923, 30, 'стул')):
    check(f'не берётся: {why}', CM.mesh_subcat(mid, cid, role) == CM.MESH_NOT_PICKED, CM.mesh_subcat(mid, cid, role))

# 4) новая подкатегория
check('незнакомая подкатегория — отказ', CM.mesh_subcat(112923, 999999, 'стеллаж') == CM.MESH_NEW_SUBCAT)
check('товар без подкатегории — отказ', CM.mesh_subcat(112923, '', 'стеллаж') == CM.MESH_NEW_SUBCAT)
lines = CM.mesh_subcat_journal([('112923:a', '999999', 'стеллаж', CM.MESH_NEW_SUBCAT),
                                ('112923:b', '999999', 'стеллаж', CM.MESH_NEW_SUBCAT),
                                ('112923:c', '411', 'полка', CM.MESH_NOT_PICKED)])
check('журнал: итог и одна строка на новую подкатегорию',
      len(lines) == 2 and lines[0].endswith(': 3') and lines[1].startswith(CM.MESH_NEW_SUBCAT)
      and '112923:999999' in lines[1] and 'товаров 2' in lines[1], lines)
check('журнал: отказов нет — строк нет', CM.mesh_subcat_journal([]) == [])


# 5) заказы моделей
def run(fn):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        res = fn()
    return res, buf.getvalue()


ITEMS = (('112923:ok', '409', 'стеллаж'), ('112923:doska', '411', 'полка'), ('112923:new', '999999', 'стеллаж'),
         ('112923:uniq', '334', 'диван'), ('112923:dup', '334', 'диван'))
DUP = {'112923:dup'}          # то же название есть в основном разделе (признак из `category_map.sale_dup_sql`)
real_db = MPR.db
try:
    MPR.db = lambda q: [[sku, role, 'none', 'u', '80', '30', '180', '0', sku, cid, 'true' if sku in DUP else 'false'] for sku, cid, role in ITEMS]
    got, out = run(MPR.products)
    check('очередь (products): только из отобранной подкатегории, дубль распродажи отсеян, уникальный из распродажи — берётся',
          sorted(got) == ['112923:ok', '112923:uniq'], sorted(got))
    check('очередь: новая подкатегория названа в журнале', f'{CM.MESH_NEW_SUBCAT}: 112923:999999' in out, out)

    MPR.db = lambda q: [[sku, role, 'u', 'x', '80', '30', '180', '0', cid, 'true' if sku in DUP else 'false'] for sku, cid, role in ITEMS]
    got, out = run(lambda: MPR.own_jobs([i[0] for i in ITEMS]))
    check('свои меши вариантов (own_jobs): только из отобранной, без дубля распродажи', sorted(got) == ['112923:ok', '112923:uniq'], sorted(got))
    check('свои меши: отказ по списку не выдаётся за «нет фото»', 'нет фото или габарита' not in out, out)
finally:
    MPR.db = real_db

cards = {sku: (role, 'u', 'x', '80', '30', '180', '0', sku, 't', cid, 'true' if sku in DUP else 'false') for sku, cid, role in ITEMS}
got, out = run(lambda: MPR.set_item_pick({i[0]: 1 for i in ITEMS}, cards, set(), lambda r: True))
check('предметы наборов (set_item_pick): только из отобранной, без дубля распродажи',
      sorted(j['sku'] for j in got) == ['112923:ok', '112923:uniq'], got)

# 6) список ↔ канон ролей
bad = sorted({r for roles in CM.MESH_SUBCATS.values() for r in roles if AS.strategy(r) != 'hunyuan3d'})
check('в списке только роли с мешем по канону', not bad, bad)
check('плед и полка не отобраны нигде', not any({'плед', 'полка'} & set(r) for r in CM.MESH_SUBCATS.values()))

print(f'{total - fails} passed, {fails} failed')
sys.exit(1 if fails else 0)
