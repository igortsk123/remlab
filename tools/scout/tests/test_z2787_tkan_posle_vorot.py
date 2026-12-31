"""Z2787 (по Z2415): разметка ткани ПОСЛЕ ворот допуска в сборке /demo. Ворота `demo_dopusk.apply` меняют товар в строке набора, а
место и цвет ткани остаются от прежнего товара — `look_guard` их снимал, строка «мягкое» оставалась в цене без 3D, ворота `priced_3d`
отказывали (витрина не выкладывалась с 20.12). Рубильник `FLAT215_TEXTILE_AFTER_GATE` (по умолчанию ВЫКЛ): включён — ткань таких
вариантов размечается заново до `look_guard`. Без сети и базы: комната — геометрия `flat215.json`, строки — синтетика.
    ~/venvs/scout/bin/python tools/scout/tests/test_z2787_tkan_posle_vorot.py"""
import ast
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_z2787_tkan_posle_vorot')
import flat215_demo as F  # noqa: E402
import textile_abstract as TX  # noqa: E402

fails = 0


def ok(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    fails += 0 if cond else 1


ON, OFF = {F.TEXTILE_AFTER_GATE_ENV: '1'}, {}
geo = json.load(open(os.path.join(HERE, '..', 'flat215.json'), encoding='utf-8'))['rooms'][0]
sofa = {'role': 'диван', 'x': 166, 'y': 280, 'rot': 180, 'w': 162, 'd': 90, 'h': 80}
items = [sofa, {'role': 'журнальный столик', 'x': 166, 'y': 180, 'rot': 0, 'w': 80, 'd': 50, 'h': 45}]


def variant(vid, decor):
    return {'id': vid, 'room_id': 'living', 'items': copy.deepcopy(items), 'decor': decor}


def marked(sid, name):
    """Строка ткани так, как её размечает первый проход (до ворот): место и цвет — для товара `sid`."""
    row = {'role': 'плед', 'sku': {'name': name, 'sid': sid}}
    TX.annotate([row], items, geo, 'first-pass', 270)
    return row


# 1) «после ворот»: ворота заменили товар в строке (как `demo_dopusk.substitute`: копия строки + новый sku) — место и цвет прежние
old = marked('old_1', 'Плед терракотовый')


def stale_row():
    """Строка после замены товара воротами: место и цвет прежнего товара, sku — новый."""
    r = copy.deepcopy(old)
    r['sku'] = {'name': 'Плед Лаурен серый', 'sid': 'new_2'}
    return r


swapped = stale_row()
fresh = marked('keep_3', 'Плед бежевый')
data = {'room': geo, 'rooms_geo': {'living': geo}, 'variants': [variant('set1', [swapped]), variant('set4', [fresh])]}
ok('исходное: у заменённой строки look.of — прежний товар', swapped['look']['of'] == 'old_1' and swapped['sku']['sid'] == 'new_2', swapped)
ok('без разметки заново сторож снимает место и цвет (как до правки)',
   len(TX.look_guard(copy.deepcopy(data)['variants'])) == 1)
stale = TX.stale_look_variants(data['variants'])
ok('чужой цвет находит ровно заменённый вариант', [v['id'] for v in stale] == ['set1'], [v['id'] for v in stale])

# 2) рубильник ВЫКЛ — ничего не меняет и ничего не пишет (сборка байт в байт прежняя)
before = json.dumps(data, ensure_ascii=False, sort_keys=True)
ok('выкл: пустой журнал, данные те же', F.textile_after_gate(data, OFF) == [] and json.dumps(data, ensure_ascii=False, sort_keys=True) == before)
ok('выкл: значение не «1» — тоже выкл', F.textile_after_gate(data, {F.TEXTILE_AFTER_GATE_ENV: '0'}) == []
   and json.dumps(data, ensure_ascii=False, sort_keys=True) == before)

# 3) рубильник ВКЛ — заменённая строка размечена по новому товару, сторож её не трогает; чужой вариант не тронут
fresh_before = json.dumps(data['variants'][1], ensure_ascii=False, sort_keys=True)
lines = F.textile_after_gate(data, ON)
row = data['variants'][0]['decor'][0]
ok('вкл: строка журнала про вариант set1', len(lines) == 1 and 'set1' in lines[0], lines)
ok('вкл: look.of — новый товар, цвет по его названию', row['look']['of'] == 'new_2' and row['look']['hex'] == TX.look_of(row['sku'])['hex'], row.get('look'))
ok('вкл: место на диване есть', (row.get('place') or {}).get('kind') == 'throw' and str(row['place'].get('parent')).startswith('seating.sofa'), row.get('place'))
ok('вкл: look_guard после разметки ничего не снимает', TX.look_guard(data['variants']) == [] and 'place' in row)
ok('вкл: вариант без замены не тронут', json.dumps(data['variants'][1], ensure_ascii=False, sort_keys=True) == fresh_before)
ok('вкл: второй вызов — пусто (нечего размечать заново)', F.textile_after_gate(data, ON) == [])

# 4) сторож по-прежнему снимает чужой цвет, если заново разметить нельзя (нет носителя — дивана нет): строка остаётся только в списке
nosofa = {'room': geo, 'rooms_geo': {'living': geo}, 'variants': [dict(variant('set7', [stale_row()]), items=[items[1]])]}
F.textile_after_gate(nosofa, ON)
ok('вкл, места нет: чужой цвет не остаётся — сторож снимает', len(TX.look_guard(nosofa['variants'])) == 1
   and 'place' not in nosofa['variants'][0]['decor'][0])

# 5) тип комнаты без разметки ткани — не падаем, строка WARN, данные не тронуты
odd = {'room': geo, 'rooms_geo': {'hall-1': dict(geo, kind='hall')}, 'variants': [dict(variant('hall-1-x', [stale_row()]), room_id='hall-1')]}
o_before = json.dumps(odd, ensure_ascii=False, sort_keys=True)
o_lines = F.textile_after_gate(odd, ON)
ok('вкл, тип без разметки: WARN, данные те же', len(o_lines) == 1 and o_lines[0].startswith('WARN:textile_after_gate')
   and json.dumps(odd, ensure_ascii=False, sort_keys=True) == o_before, o_lines)

# 6) ПОРЯДОК ШАГОВ В СБОРКЕ: ворота допуска → разметка заново → сторож цвета → запись данных; рубильник читается из окружения
SRC = open(os.path.join(HERE, '..', 'flat215_demo.py'), encoding='utf-8').read()
FUNCS = {f.name: ast.get_source_segment(SRC, f) for f in ast.parse(SRC).body if isinstance(f, ast.FunctionDef)}
m = FUNCS['main']
i_gate, i_again, i_guard, i_write = m.index('_DOP.apply('), m.index('textile_after_gate('), m.index('_TXG.look_guard('), m.index("'demo-data.json'), data")
ok('main: ворота допуска → разметка заново → look_guard → запись данных', i_gate < i_again < i_guard < i_write, (i_gate, i_again, i_guard, i_write))
ok('main: разметка заново — только вместе с воротами (внутри того же if)', m.index('if _BP.same(OUT, _BP.DEMO_OUT_DEFAULT):') < i_gate < i_again < m.index('data[\'variant_aliases\']'))
ok('main: первая разметка ткани прежняя (один вызов в build, до замены)', FUNCS['build'].count('_TX.annotate(') == 1)
ok('рубильник по умолчанию выкл: читается как «== 1», по умолчанию не задан', "!= '1'" in FUNCS['textile_after_gate'] and F.TEXTILE_AFTER_GATE_ENV not in os.environ)

print('ИТОГ:', 'всё OK' if not fails else f'{fails} FAIL')
sys.exit(1 if fails else 0)
