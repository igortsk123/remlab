"""П11т «толщина стены не из своих» (T-v98-kod-b; владелец TG 2312, Fable 98в § «Проверка кодом»): замер толщины по листу, кластеры, справка «подозрение: мебель».
Синтетика (лист рисуется OpenCV), $0, без сети и чужих папок; временное — TemporaryDirectory (убирается).
Запуск: python tools/floorplan/etazhi/test_p11t_tolshchina.py (нужны numpy, pillow, opencv, shapely).
Модуль tolshchina.py:
  • заштрихованная пара кромок → «стена» своей толщины, ось на кромке — та же толщина; залитая стена; шкаф (две тонкие линии без заливки) → «шкаф»;
  • кусок под проёмом ответа не мерится; полоса у края картинки не мерится; кластеры 30/12 — две своих;
  • пометки: шкаф, сдвиг (стена ответа мимо полосы стены листа), пусто (на листе стены нет); балкон не метится; наружная/внутренняя «как свои» — не метятся;
  • годность листа: сбитая привязка (все стены разом мимо) → пометок нет; −контроли.
Хук сторожа (with_p11t, with_walls): p11t.enabled ВЫКЛ — побайтно как правила без ключа p11t; ВКЛ — только справка «П11т», звонки/класс/префикс исхода те же;
нет привязки / не тот лист / сбой — статус с причиной, справки нет, сторож не падает; walls-thick.csv пишется рядом с walls.csv."""
import csv
import json
import os
import sys
import tempfile
import types

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for _name in ('nc_eval', 'neutral_names', 'words_on_sheet', 'vetka_a_eval', 'vetka_a_cmp_bd'):      # модули чужих папок: в CI их нет, этим проверкам они не нужны
    sys.modules.setdefault(_name, types.ModuleType(_name))
os.environ['SB_RULES'] = HERE + '/storozh_rules.json'      # правила — свои, из репо
os.environ['LABELS_SRC'] = 'labels5'
import storozh as S  # noqa: E402
import tolshchina as T  # noqa: E402

fails = []
n = 0


def check(name, ok, info=''):
    global n
    n += 1
    print(('OK    ' if ok else 'КРАСНЫЙ ') + name + ((' — ' + str(info)) if info else ''))
    if not ok:
        fails.append(name)


def dump(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, default=str)


CFG = S.RULES['p11t']
SC, TX, TY = 1.5, 80.0, 80.0                     # px/см и сдвиг синтетической привязки
TF = {'s': SC, 'tx': TX, 'ty': TY, 'rot_deg': 0.0, 'rot_center': None, 'flipy': False}
W_PX, H_PX = int(TX * 2 + 960 * SC), int(TY * 2 + 600 * SC)


def P(x, y):
    return int(round(TX + x * SC)), int(round(TY + y * SC))


def solid(img, x0, y0, x1, y1, val=90):
    """залитая полоса стены (см) с тёмной кромкой"""
    cv2.rectangle(img, P(x0, y0), P(x1, y1), val, -1)
    cv2.rectangle(img, P(x0, y0), P(x1, y1), 20, 2)


def hatched_v(img, x0, x1, y0, y1):
    """вертикальная стена: две тонкие кромки x0, x1 и косая штриховка между ними"""
    cv2.line(img, P(x0, y0), P(x0, y1), 20, 2)
    cv2.line(img, P(x1, y0), P(x1, y1), 20, 2)
    a, b = P(x0, y0)[0] + 2, P(x1, y0)[0] - 2
    for yy in range(P(0, y0)[1], P(0, y1)[1], 6):
        cv2.line(img, (a, yy), (b, min(yy + (b - a), P(0, y1)[1])), 120, 1)


def sheet():
    img = np.full((H_PX, W_PX), 250, np.uint8)
    solid(img, -15, -15, 815, 15)                  # наружные 30 см, оси по середине
    solid(img, -15, 585, 815, 615)
    solid(img, -15, -15, 15, 615)
    solid(img, 785, -15, 815, 615)
    hatched_v(img, 294, 306, 15, 585)              # I1 — штриховка 12 см
    solid(img, 306, 294, 500, 306)                 # I2 — залитая 12 см с дверным проёмом 500…590
    solid(img, 590, 294, 785, 306)
    solid(img, 144, 15, 156, 294)                  # I3 — залитая 12 см; ответ проведёт её в 25 см правее
    cv2.line(img, P(600, 320), P(600, 585), 20, 2)  # шкаф: две тонкие линии 60 см, между ними пусто
    cv2.line(img, P(660, 320), P(660, 585), 20, 2)
    cv2.line(img, P(600, 320), P(660, 320), 20, 2)
    return img


def wall(wid, a, b, kind='interior'):
    return {'id': wid, 'from': [a[0] / 100.0, a[1] / 100.0], 'to': [b[0] / 100.0, b[1] / 100.0], 'thickness': 0.12, 'kind': kind}


def plan(defects=True):
    ws = [wall('e1', (0, 0), (800, 0), 'exterior'), wall('e2', (800, 0), (800, 600), 'exterior'), wall('e3', (800, 600), (0, 600), 'exterior'),
          wall('e4', (0, 600), (0, 0), 'exterior'),
          wall('i1', (294, 0), (294, 600)),                     # ось на левой кромке штриховки
          wall('i2', (300, 300), (800, 300)),
          wall('b1', (950, 100), (950, 400), 'exterior')]       # балкон: на листе пусто, но балкон не метится
    ws += [wall('i3', (175, 0), (175, 300))] if defects else [wall('i3', (150, 0), (150, 300))]
    if defects:
        ws += [wall('sh', (600, 330), (600, 585)), wall('pu', (0, 450), (300, 450))]
    rooms = [{'id': 'r1', 'name': 'Комната', 'polygon': [[0, 0], [3, 0], [3, 6], [0, 6]]},
             {'id': 'r2', 'name': 'Кухня', 'polygon': [[3, 0], [8, 0], [8, 3], [3, 3]]},
             {'id': 'r3', 'name': 'Спальня', 'polygon': [[3, 3], [8, 3], [8, 6], [3, 6]]},
             {'id': 'bal', 'name': 'Балкон', 'polygon': [[8, 1], [9.5, 1], [9.5, 4], [8, 4]]}]
    ops = [{'id': 'd1', 'wall': 'i2', 'type': 'door', 'offset': 2.0, 'width': 0.9}]
    return {'units': 'm', 'levels': [{'id': 'L1', 'rooms': rooms, 'walls': ws, 'openings': ops}]}


G = sheet()
PL = plan()
sp = T.spravka(PL, G, TF, CFG)
by = {r['стена']: r for r in sp['стены']}
fl = {x['стена']: x['почему'] for x in sp['мебель']}

# замер
t = {k: by[k]['толщина_см'] for k in by}
check('T1 наружные залитые 30 см: толщина 26–34', all(t[k] is not None and 26 <= t[k] <= 34 for k in ('e1', 'e2', 'e3', 'e4')), {k: t[k] for k in ('e1', 'e2', 'e3', 'e4')})
check('T2 штриховка 12 см, ось на кромке: «стена» 10–15 см (пара кромок, не тонкая линия)', t['i1'] is not None and 10 <= t['i1'] <= 15 and by['i1']['вид'] == 'стена', (t['i1'], by['i1']['вид']))
check('T3 залитая 12 см с проёмом: толщина 10–15, куски под дверью не мерились', t['i2'] is not None and 10 <= t['i2'] <= 15 and by['i2']['под_проёмом'] >= 1, (t['i2'], by['i2']['под_проёмом']))
check('T4 две тонкие линии 60 см без заливки → «шкаф» 55–65 см', by['sh']['вид'] == 'шкаф' and 55 <= (t['sh'] or 0) <= 65, (by['sh']['вид'], t['sh']))
check('T5 стена над пустым местом не измерена (толщины нет), доля пустых кусков ≥ 0,7', t['pu'] is None and (by['pu']['пусто_доля'] or 0) >= 0.7, by['pu']['пусто_доля'])
check('T6 сдвиг: ось в 25 см от залитой 12 см → сдвиг 15–23 см', by['i3']['сдвиг_см'] is not None and 15 <= by['i3']['сдвиг_см'] <= 23, by['i3']['сдвиг_см'])
check('T7 −контроль сдвига: стены по своей полосе без сдвига (e1…e4, i1, i2)', all(by[k]['сдвиг_см'] is None or by[k]['сдвиг_см'] < CFG['shift_min_cm'] for k in ('e1', 'e2', 'e3', 'e4', 'i1', 'i2')))

# кластеры
own = sp['свои']
check('T8 свои группы — две: перегородки 10–16 см и наружные 26–34 см (кромка рисунка 2 px добавляет 1–2 см)',
      len(own) == 2 and 10 <= own[0][0] <= own[0][1] <= 16 and 26 <= own[1][0] <= own[1][1] <= 34, own)
cl = T.clusters([{'стена': 'a', 'толщина_см': 30.0, 'длина_см': 1000, 'вид': 'стена'}, {'стена': 'b', 'толщина_см': 12.0, 'длина_см': 800, 'вид': 'стена'},
                 {'стена': 'c', 'толщина_см': 21.0, 'длина_см': 100, 'вид': 'стена'}], CFG)
check('T9 кластеры: группа 21 см (5 % длины) не своя — своих ≤ 2, каждая ≥ 20 %', cl['свои'] == [(12.0, 12.0), (30.0, 30.0)] and len(cl['группы']) == 3, cl['свои'])

# пометки
check('T10 помечены ровно шкаф, сдвиг, пусто: sh, i3, pu', set(fl) == {'sh', 'i3', 'pu'}, sorted(fl))
check('T11 тексты пометок: «шкаф», «проведена в … см от полосы», «нет стены»', 'шкаф' in fl.get('sh', '') and 'от полосы стены листа' in fl.get('i3', '') and 'нет стены' in fl.get('pu', ''), fl)
check('T12 балкон над пустым местом не помечен (правило — о полосе внутри квартиры)', 'b1' not in fl and 'b1' in T.outdoor_walls(PL, CFG))
check('T13 лист годен: привязка точная', sp['лист_годен'] is True, sp['привязка'])
sp0 = T.spravka(plan(defects=False), G, TF, CFG)
check('T14 −контроль: ответ по стенам листа (без шкафа/сдвига/пустоты) → пометок нет', sp0['мебель'] == [] and sp0['лист_годен'], sp0['мебель'])
TFb = dict(TF, tx=TX + 30 * SC, ty=TY + 30 * SC)
spb = T.spravka(plan(defects=False), G, TFb, CFG)
check('T15 привязка сбита (все стены на 30 см мимо) → лист не годен, пометок нет', spb['лист_годен'] is False and spb['мебель'] == [], (spb['привязка'], spb['мебель']))
TFe = dict(TF, ty=10.0)
rows_e = {r['стена']: r for r in T.measure(plan(defects=False), G, TFe, CFG)}
check('T16 стена у края картинки (ось ± near_cm за краем) — куски не мерятся', rows_e['e1']['у_края'] >= 1 and rows_e['e1']['толщина_см'] is None, (rows_e['e1']['у_края'], rows_e['e1']['толщина_см']))
note_cfg = dict(CFG, off_own_flag=True)
rows3 = [{'стена': 'a', 'толщина_см': 30.0, 'длина_см': 1000, 'вид': 'стена', 'вид_стены': 'interior', 'сдвиг_см': None, 'снаружи_полоса_см': None, 'кусков': 5},
         {'стена': 'b', 'толщина_см': 12.0, 'длина_см': 900, 'вид': 'стена', 'вид_стены': 'interior', 'сдвиг_см': None, 'снаружи_полоса_см': None, 'кусков': 5},
         {'стена': 'c', 'толщина_см': 21.0, 'длина_см': 100, 'вид': 'стена', 'вид_стены': 'interior', 'сдвиг_см': None, 'снаружи_полоса_см': None, 'кусков': 2}]
cl3 = T.clusters(rows3, CFG)
f_off, n_off = T.flags(rows3, cl3, CFG)
f_on, _ = T.flags(rows3, cl3, note_cfg)
check('T17 «толщина не как у своих»: off_own_flag выкл → только «на заметку»; вкл → пометка (переключатель работает)',
      [x['стена'] for x in f_off] == [] and [x['стена'] for x in n_off] == ['c'] and [x['стена'] for x in f_on] == ['c'], (f_off, n_off, f_on))
check('T18 пороги — в правилах (json), не в коде: все ключи, что читает модуль, есть в storozh_rules.json p11t',
      all(k in CFG for k in ('edge_rel', 'fill_rel', 'fill_grad', 'fill_abs', 'shkaf_cm', 'near_cm', 'gap_abs_cm', 'gap_rel', 'own_min_share', 'max_own',
                             'shift_min_cm', 'empty_share', 'min_on_band', 'off_own_flag', 'balcony_words')))


# хук сторожа
def res0():
    return {'лист': 'x', 'вар': 'b', 'модель': 'opus', 'класс': 'с подписями'}


BASE_INFO = [('П4', 'сумма комнат вне полосы (синтетика)')]


def rules_with(**kv):
    r = json.loads(json.dumps(S.RULES))
    r['p11t'].update(kv)
    return r


def with_rules(r, fn):
    old = S.RULES
    S.RULES = r
    try:
        return fn()
    finally:
        S.RULES = old


FIT = {'scale_px_per_unit_cm': SC, 'shift_px': [TX, TY], 'rot_deg': 0.0, 'flipy': False, 'sheet_px': [W_PX, H_PX]}
check('H1 в правилах репо p11t есть и ВЫКЛ по умолчанию', S.RULES.get('p11t', {}).get('enabled') is False)

with tempfile.TemporaryDirectory(prefix='p11t-') as tmp:
    os.makedirs(os.path.join(tmp, 'plans', 'лист-1'))
    cv2.imwrite(os.path.join(tmp, 'plans', 'лист-1', 'plan.png'), G)
    od = os.path.join(tmp, 'overlay')
    os.makedirs(od)
    with open(os.path.join(od, 'walls.csv'), 'w', encoding='utf-8') as f:
        f.write('стена,длина_px,класс\ne1,1200,на линии\n')
    json.dump(FIT, open(os.path.join(od, 'fit.json'), 'w', encoding='utf-8'))
    old_plans = S.PLANS
    S.PLANS = os.path.join(tmp, 'plans')
    try:
        no_key = json.loads(json.dumps(S.RULES))
        no_key.pop('p11t')
        ov_off = S.with_walls({'на_линии': 0.9}, od)
        ov_ref = with_rules(no_key, lambda: S.with_walls({'на_линии': 0.9}, od))
        check('H2 выкл: with_walls как у правил без ключа p11t (fit не подложен)', dump(ov_off) == dump(ov_ref) and 'fit' not in ov_off)
        res = res0()
        snap = dump(res)
        got = S.with_p11t(res, list(BASE_INFO), 'лист-1', PL, ov_off)
        check('H3 выкл: with_p11t возвращает справку как есть и не трогает res', got == BASE_INFO and dump(res) == snap)
        off = S.finish(res0(), [], list(got), 'легло')
        ref = with_rules(no_key, lambda: S.finish(res0(), [], list(BASE_INFO), 'легло'))
        check('H4 выкл: исход побайтно такой же, как у правил БЕЗ ключа p11t', dump(off) == dump(ref), off['исход'][:80])
        check('H5 выкл: walls-thick.csv не пишется', not os.path.exists(os.path.join(od, 'walls-thick.csv')))

        on_rules = rules_with(enabled=True)
        ov_on = with_rules(on_rules, lambda: S.with_walls({'на_линии': 0.9}, od))
        check('H6 вкл: with_walls кладёт привязку fit.json и папку наложения', ov_on.get('fit') == FIT and ov_on.get('каталог_наложения') == od and ov_on.get('стены') == ov_off.get('стены'))
        res_on = res0()
        info_on = with_rules(on_rules, lambda: S.with_p11t(res_on, list(BASE_INFO), 'лист-1', PL, ov_on))
        added = [x for x in info_on if x[0] == 'П11т']
        check('H7 вкл: справка «П11т» одна, текст «подозрение: мебель — …» с тремя стенами, прежняя справка на месте',
              len(added) == 1 and info_on[:1] == BASE_INFO and added[0][1].startswith('подозрение: мебель — ') and all(w + ':' in added[0][1] for w in ('sh', 'i3', 'pu')),
              added[0][1][:160] if added else '')
        ts = res_on.get('толщина_стен') or {}
        check('H8 вкл: в res «толщина_стен» — посчитано, свои группы, стены с толщиной; guard.json сериализуется без default',
              ts.get('статус') == 'посчитано' and len(ts.get('свои') or []) == 2 and len(ts.get('стены') or []) == len(sp['стены']) and bool(json.dumps(res_on, ensure_ascii=False)))
        on = S.finish(res_on, [], list(info_on), 'легло')
        check('H9 вкл: звонки, класс, префикс исхода те же; справка = прежняя + «П11т»',
              on['звонки'] == off['звонки'] and on['класс'] == off['класс'] and on['исход'].split(' · справка')[0] == off['исход'].split(' · справка')[0]
              and on['справка'] == off['справка'] + ['П11т'], on['исход'][:100])
        check('H10 вкл ≠ выкл (сравнение чувствительно)', dump(on) != dump(off))
        wt = os.path.join(od, 'walls-thick.csv')
        rows_csv = list(csv.DictReader(open(wt, encoding='utf-8'))) if os.path.exists(wt) else []
        check('H11 вкл: walls-thick.csv рядом с walls.csv — строка на стену, пометка у шкафа', len(rows_csv) == len(sp['стены']) and
              any(r['стена'] == 'sh' and r['пометка'].startswith('мебель:') for r in rows_csv), len(rows_csv))

        res_nf = res0()
        info_nf = with_rules(on_rules, lambda: S.with_p11t(res_nf, list(BASE_INFO), 'лист-1', PL, {'на_линии': 0.9}))
        check('H12 вкл без привязки (fit.json нет): справки нет, статус «не посчитано: нет привязки»', info_nf == BASE_INFO and res_nf['толщина_стен']['статус'].startswith('не посчитано: нет привязки'))
        res_ns = res0()
        info_ns = with_rules(on_rules, lambda: S.with_p11t(res_ns, list(BASE_INFO), 'нет-листа', PL, ov_on))
        check('H13 вкл без листа: справки нет, статус «не посчитано: нет листа»', info_ns == BASE_INFO and res_ns['толщина_стен']['статус'].startswith('не посчитано: нет листа'))
        res_sz = res0()
        info_sz = with_rules(on_rules, lambda: S.with_p11t(res_sz, list(BASE_INFO), 'лист-1', PL, dict(ov_on, fit=dict(FIT, sheet_px=[W_PX + 10, H_PX]))))
        check('H14 вкл, лист другого размера, чем у привязки: справки нет, «не посчитано: лист … не тот»', info_sz == BASE_INFO and 'не тот' in res_sz['толщина_стен']['статус'])
        bad_rules = json.loads(json.dumps(on_rules))
        bad_rules['p11t'].pop('near_cm')
        res_er = res0()
        info_er = with_rules(bad_rules, lambda: S.with_p11t(res_er, list(BASE_INFO), 'лист-1', PL, ov_on))
        check('H15 вкл, сбой счёта (нет порога в правилах): сторож не падает, справки нет, статус «сбой: …»', info_er == BASE_INFO and res_er['толщина_стен']['статус'].startswith('сбой: KeyError'))
        res_ok = res0()
        info_ok = with_rules(on_rules, lambda: S.with_p11t(res_ok, list(BASE_INFO), 'лист-1', plan(defects=False), ov_on))
        check('H16 −контроль: ответ по стенам листа → справки «П11т» нет (хук не метит всё подряд)', info_ok == BASE_INFO and res_ok['толщина_стен']['статус'] == 'посчитано')
    finally:
        S.PLANS = old_plans

print('\nпроверок %d, красных %d' % (n, len(fails)))
sys.exit(1 if fails else 0)
