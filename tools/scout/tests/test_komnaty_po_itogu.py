"""Z365 (план Z364 a5w2): комнаты (room_catalog, hall_catalog) пропускают магазины, которые load3 сегодня записал в load3-itog.json как partial/karantin.
Рубильник `komnaty_po_itogu` (rules/karantin-pravila.json) ВЫКЛЮЧЕН по умолчанию: выключен — комнаты работают как раньше (мутант: проверка «выкл → прежнее» красная, если
рубильник игнорируется). Без базы и сети: sql/collect и пр. подменены, run() обеих комнат идёт целиком, смотрим собранные запросы.
    ~/venvs/scout/bin/python tools/scout/tests/test_komnaty_po_itogu.py"""
import json
import os
import sys
import tempfile
import time

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))  # tools/scout — помощник временного
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_komnaty_po_itogu')

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.join(HERE, '..')
sys.path.insert(0, SCOUT)
import karantin as K  # noqa: E402
import room_catalog as RC  # noqa: E402
import hall_catalog as HC  # noqa: E402

fails = 0
TMP = tempfile.mkdtemp(prefix='komnaty-itog-')
TODAY = time.strftime('%Y-%m-%d')


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if not cond and extra else ''))
    fails += 0 if cond else 1


def wr(name, obj):
    p = os.path.join(TMP, name)
    with open(p, 'w', encoding='utf-8') as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))
    return p


def rules(on):
    return K._merge(K.DEFAULTS, {'komnaty_po_itogu': {'vklyucheno': on}})


def itog(data=TODAY, karantin=None, chast=None):
    return {'versiya': 1, 'data': data, 'karantin': karantin if karantin is not None else [], 'chastichnye': chast if chast is not None else []}


ON, OFF = rules(True), rules(False)
PART = [{'mid': 112923, 'acc': 95, 'prev': 100, 'dolya': 0.95}]
POV = [{'mid': 5, 'acc': 0, 'prev': 100, 'dolya': 0.0, 'rezhim': 'povrezhdennyj'}]

# ------------------------------------------------------------------------------------------------------------------ karantin.magaziny_pod_zashchitoj
check('рубильник в самом файле правил репозитория выключен', json.load(open(os.path.join(SCOUT, 'rules', 'karantin-pravila.json'), encoding='utf-8'))['komnaty_po_itogu']['vklyucheno'] is False
      and K.DEFAULTS['komnaty_po_itogu']['vklyucheno'] is False and K.komnaty_po_itogu_vklyucheno() is False)
check('включает только настоящее true («true» строкой, 1 → выключено; блок-строка → выключено; нет файла → выключено)',
      K.komnaty_po_itogu_vklyucheno(K.load_rules(wr('t.json', {'komnaty_po_itogu': {'vklyucheno': True}}))) is True
      and not K.komnaty_po_itogu_vklyucheno(K.load_rules(wr('s.json', {'komnaty_po_itogu': {'vklyucheno': 'true'}})))
      and not K.komnaty_po_itogu_vklyucheno(K.load_rules(wr('i.json', {'komnaty_po_itogu': {'vklyucheno': 1}})))
      and not K.komnaty_po_itogu_vklyucheno(K.load_rules(wr('b.json', {'komnaty_po_itogu': 'вкл'})))
      and not K.komnaty_po_itogu_vklyucheno(K.load_rules(os.path.join(TMP, 'net.json'))))
check('выкл → пусто даже при частичном/повреждённом магазине в сегодняшнем итоге', K.magaziny_pod_zashchitoj(itog(karantin=POV, chast=PART), TODAY, OFF) == set())
check('вкл + свежий итог → mid из chastichnye И karantin', K.magaziny_pod_zashchitoj(itog(karantin=POV, chast=PART), TODAY, ON) == {5, 112923})
check('вчерашний/чужой итог (data ≠ сегодня, нет data) → пусто', K.magaziny_pod_zashchitoj(itog(data='2026-12-29', chast=PART), TODAY, ON) == set()
      and K.magaziny_pod_zashchitoj({'chastichnye': PART}, TODAY, ON) == set())
check('итога нет / битый JSON / не словарь → пусто, не падает', K.magaziny_pod_zashchitoj(None, TODAY, ON, os.path.join(TMP, 'net-itog.json')) == set()
      and K.magaziny_pod_zashchitoj(None, TODAY, ON, wr('bit.json', '{не json')) == set() and K.magaziny_pod_zashchitoj(None, TODAY, ON, wr('sp.json', '[1]')) == set())
check('поля не списки / мусор в элементах → пусто или только годное', K.magaziny_pod_zashchitoj(itog(karantin='x', chast={'mid': 1}), TODAY, ON) == set()
      and K.magaziny_pod_zashchitoj(itog(chast=[None, 7, {'mid': None}, {'mid': 'abc'}, {'mid': True}, {'нет': 1}, {'mid': '9'}]), TODAY, ON) == {9})
check('итог читается из файла по умолчанию (ITOG_PATH), правила — не из аргументов: любой сбой правил → пусто', K.magaziny_pod_zashchitoj(itog(chast=PART), TODAY, {'komnaty_po_itogu': None}) == set())

# ------------------------------------------------------------------------------------------------------------------ run() комнат целиком, база подменена
SHOP, OTHER = 112923, 777
SEEN = [SHOP, OTHER]


def offers_of(n_shop, n_other):
    out = []
    for mid, n in ((SHOP, n_shop), (OTHER, n_other)):
        for i in range(n):
            out.append({'mid': mid, 'eid': f'{mid}-{i}', 'br_role': 'bed', 'shop': 's', 'name': 'n', 'brand': 'b', 'url': 'u', 'pic': 'p', 'pic_hd': 'p', 'price': 1,
                        'params': {}, 'br_kids': False, 'hall_role': 'x'})
    return out


class Fake:
    """Подмена sql(): прошлые ok-прогоны 100 и 100 офферов; запросы собираются в self.q."""
    def __init__(self):
        self.q = []

    def __call__(self, text):
        self.q.append(text)
        if 'distinct on (shop_mid)' in text:
            return [[str(SHOP), '100'], [str(OTHER), '100']]
        if text.strip() == 'select now()':
            return [['2026-12-30 05:00:00']]
        return []


def dims(offers, R):
    for o in offers:
        o['_d'] = {'w': 1, 'd': 1, 'h': 1, 'sw': None, 'sl': None, 'ok': True, 'note': ''}
    return offers


def kind(mod, fake, n_shop):
    """Прогон run() с n_shop офферами магазина SHOP (из 100 прошлых) и 100 у OTHER → (все запросы записи одной строкой)."""
    if mod is RC:
        saved = {k: getattr(RC, k) for k in ('sql', 'rules', 'collect', 'kids_store_on', 'with_dims', 'guarded', 'guard_line', 'report')}
        RC.sql, RC.rules = fake, lambda: {'shrink_ratio': 0.7, 'missing_hide_after': 1}
        RC.collect, RC.kids_store_on, RC.with_dims = (lambda R: (offers_of(n_shop, 100), SEEN)), (lambda R: False), dims
        RC.guarded, RC.guard_line, RC.report = (lambda o, R: (o, [])), (lambda g: ''), (lambda *a, **k: 0)
        try:
            RC.run()
        finally:
            for k, v in saved.items():
                setattr(RC, k, v)
    else:
        saved_h = {k: getattr(HC, k) for k in ('rules', 'with_dims', 'rows_of', 'report')}
        saved_c = {k: getattr(RC, k) for k in ('sql', 'collect', 'guarded', 'guard_line')}
        HC.rules, HC.with_dims, HC.rows_of, HC.report = (lambda: {'shrink_ratio': 0.7, 'missing_hide_after': 1}), dims, (lambda keep: [f"('{o['mid']}')" for o in keep]), (lambda *a, **k: 0)
        RC.sql, RC.collect = fake, (lambda R: (offers_of(n_shop, 100), SEEN))
        RC.guarded, RC.guard_line = (lambda o, R: (o, [])), (lambda g: '')
        try:
            HC.run()
        finally:
            for k, v in saved_h.items():
                setattr(HC, k, v)
            for k, v in saved_c.items():
                setattr(RC, k, v)
    return '\n'.join(fake.q)


def mids_in_update(text):
    for ln in text.split('\n'):
        for part in ln.split("update room_catalog set missing_runs = missing_runs + 1")[1:]:
            return part.split('shop_mid in (')[1].split(')')[0]
    return ''


saved_rules, saved_itog = K.RULES_PATH, K.ITOG_PATH
K.ITOG_PATH = wr('load3-itog.json', itog(chast=PART))          # сегодняшний итог: магазин SHOP частичный (95 из 100 = 0,95 — выше порога 0,9, свой порог комнат его не ловит)
for room, mod in (('спальня', RC), ('прихожая', HC)):
    room_name = mod.ROOM
    K.RULES_PATH = wr('off.json', {'komnaty_po_itogu': {'vklyucheno': False}})
    t_off = kind(mod, Fake(), 95)
    check(f'{room}: рубильник ВЫКЛ → магазин 95/100 берётся как раньше: пишется, пропавшие скрываются, verdict ok', f"{SHOP}, 95, 'ok'" in t_off and str(SHOP) in mids_in_update(t_off) and "'itog'" not in t_off, t_off[-300:])
    K.RULES_PATH = wr('on.json', {'komnaty_po_itogu': {'vklyucheno': True}})
    t_on = kind(mod, Fake(), 95)
    check(f'{room}: рубильник ВКЛ + магазин в сегодняшнем итоге → товары не пишутся, пропавшие не скрываются, verdict itog', str(SHOP) not in mids_in_update(t_on)
          and f"{SHOP}, 95, 'itog'" in t_on and f"{SHOP}, 95, 'ok'" not in t_on and f"'{SHOP}-" not in t_on, t_on[-300:])
    check(f'{room}: рубильник ВКЛ — чужой магазин в итоге не назван → работает как раньше (скрытие, verdict ok)', str(OTHER) in mids_in_update(t_on) and f"{OTHER}, 100, 'ok'" in t_on)
    K.ITOG_PATH = wr('itog-vchera.json', itog(data='2026-12-29', chast=PART))
    t_old = kind(mod, Fake(), 95)
    check(f'{room}: рубильник ВКЛ, но итог вчерашний → как раньше', f"{SHOP}, 95, 'ok'" in t_old and "'itog'" not in t_old)
    K.ITOG_PATH = wr('load3-itog.json', itog(chast=PART))
    t_shr = kind(mod, Fake(), 50)
    check(f'{room}: порог комнат (50 из 100) срабатывает по-прежнему — verdict shrunk, а не itog, даже при рубильнике ВКЛ и магазине в итоге', f"{SHOP}, 50, 'shrunk'" in t_shr and "'itog'" not in t_shr)
    check(f'{room}: «itog» не попадает в базу «прошлого ok»: запрос базы читает только verdict=\'ok\'', "verdict='ok'" in t_on and "verdict='itog'" not in t_on.split('insert')[0])
K.RULES_PATH, K.ITOG_PATH = saved_rules, saved_itog

# ------------------------------------------------------------------------------------------------------------------ исходники
rsrc = open(os.path.join(SCOUT, 'room_catalog.py'), encoding='utf-8').read()
hsrc = open(os.path.join(SCOUT, 'hall_catalog.py'), encoding='utf-8').read()
check('обе комнаты зовут KAR.magaziny_pod_zashchitoj и пишут verdict itog', 'KAR.magaziny_pod_zashchitoj()' in rsrc and 'C.KAR.magaziny_pod_zashchitoj()' in hsrc and "'itog'" in rsrc and "'itog'" in hsrc)

print('FAIL' if fails else 'OK')
sys.exit(1 if fails else 0)
