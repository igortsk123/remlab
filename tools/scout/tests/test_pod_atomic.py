"""Pod-комплект сета атомарен (Z99, 21.12; Q5 свода №13, владелец №181 «пара визави без стола — зачем»).
Чистая функция `pod_atomic.normalize_pods`, без БД и сети; банк — фикстура в памяти. Те же условия, что у сторожа банка
`services/planner-solver/tests/test_bank_coverage.py::test_second_pod_pair_is_one_sku_from_25m2` (его правило продублировано здесь
нарочно: тест живёт в CI, где живого `sets3.json` нет).
    python3 tools/scout/tests/test_pod_atomic.py"""
import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import pod_atomic as pa  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name)
    fails += 0 if cond else 1


def it(eid, **kw):
    return dict({'mid': 1, 'eid': eid, 'name': eid}, **kw)


def good(i, m2=26):
    pk = f'q{i}|s{i}'
    return {'set_id': f'set-{i}', 'm2': m2, 'pod_delta_price': 900, 'pod_floor_fp': 1.2, 'items': {
        'диван': it('d'), 'столик': it('t'), 'кресло': it('k'), 'кресло 2': it('k'),
        'кресло 3': it(f'q{i}', pod_key=pk), 'кресло 4': it(f'q{i}', pod_key=pk), 'столик 2': it(f's{i}', pod_key=pk)}}


def violations(sets):
    """Условие сторожа банка, сжато: с 25 м² и диваном — целый pod (одна пара SKU + столик с тем же pod_key) или явный gap."""
    bad = []
    for i, s in enumerate(sets, 1):
        x = s['items']
        if (s.get('m2') or 0) < 25 or 'диван' not in x:
            continue
        if 'кресло 3' in x and 'кресло 4' in x:
            if x['кресло 3']['eid'] != x['кресло 4']['eid'] or 'столик 2' not in x \
                    or x['столик 2'].get('pod_key') != x['кресло 3'].get('pod_key'):
                bad.append(i)
        elif not any('quiet_pod' in str(g) or 'кресло 3/4' in str(g) for g in (s.get('gaps') or [])):
            bad.append(i)
    return bad


# целый pod не трогаем
bank = [good(1), good(2)]
ref = copy.deepcopy(bank)
check('целый pod: записей нет, банк не изменился', pa.normalize_pods(bank) == [] and bank == ref and violations(bank) == [])

# столика 2 нет, пара осталась — снимаем пару, пишем gap (случай 31 сета на 21.12)
bank = [good(1)]
del bank[0]['items']['столик 2']
check('нет столика 2: до правки — нарушение', violations(bank) == [1])
recs = pa.normalize_pods(bank)
x = bank[0]['items']
check('нет столика 2: пара кресел 3/4 снята вместе', 'кресло 3' not in x and 'кресло 4' not in x)
check('нет столика 2: основная пара кресел и ядро целы', all(r in x for r in ('диван', 'столик', 'кресло', 'кресло 2')))
check('нет столика 2: gap записан, нарушений нет', pa.POD_GAP in bank[0]['gaps'] and violations(bank) == [])
check('нет столика 2: запись — какие SKU сняты', recs[0]['removed'] == [('кресло 3', '1:q1'), ('кресло 4', '1:q1')] and recs[0]['gap_added'])
check('нет столика 2: цена и площадь pod обнулены, раскладка — на пересчёт',
      bank[0]['pod_delta_price'] == 0 and bank[0]['pod_floor_fp'] == 0.0 and bank[0]['_relayout_pending'] is True)

# нет пары, столик остался — столик тоже снимаем (pod не бывает наполовину)
bank = [good(1)]
del bank[0]['items']['кресло 3'], bank[0]['items']['кресло 4']
pa.normalize_pods(bank)
check('нет пары: оставшийся столик 2 снят, gap записан', 'столик 2' not in bank[0]['items'] and violations(bank) == [])

# пара из разных SKU
bank = [good(1)]
bank[0]['items']['кресло 4'] = it('other', pod_key='q1|s1')
pa.normalize_pods(bank)
check('пара из разных SKU: pod снят целиком', violations(bank) == [] and not any(r in bank[0]['items'] for r in pa.POD_ROLES))

# pod_key столика не сходится с парой
bank = [good(1)]
bank[0]['items']['столик 2']['pod_key'] = 'чужой'
pa.normalize_pods(bank)
check('pod_key не сходится: pod снят целиком', violations(bank) == [] and not any(r in bank[0]['items'] for r in pa.POD_ROLES))

# pod нет совсем, gap нет, ≥ 25 м² — только gap, состав не меняется (случай 2 сетов на 21.12)
bank = [good(1)]
for r in pa.POD_ROLES:
    del bank[0]['items'][r]
items_before = copy.deepcopy(bank[0]['items'])
recs = pa.normalize_pods(bank)
check('нет pod и нет gap: записан gap, состав не менялся, раскладку не трогаем',
      violations(bank) == [] and bank[0]['items'] == items_before and '_relayout_pending' not in bank[0]
      and recs[0]['removed'] == [] and recs[0]['gap_added'])

# маленькая комната — pod не требуется
bank = [good(1, m2=18)]
for r in pa.POD_ROLES:
    del bank[0]['items'][r]
check('меньше 25 м²: pod не требуется, банк не тронут', pa.normalize_pods(bank) == [] and 'gaps' not in bank[0])

# явный gap quiet_pod принимается как есть
bank = [good(1)]
for r in pa.POD_ROLES:
    del bank[0]['items'][r]
bank[0]['gaps'] = ['coverage_gap: quiet_pod — нет малой поверхности (столик 2)']
check('есть gap quiet_pod: банк не тронут', pa.normalize_pods(bank) == [] and len(bank[0]['gaps']) == 1)

# идемпотентность и повторный gap не дублируется
bank = [good(1), good(2)]
del bank[0]['items']['столик 2']
pa.normalize_pods(bank)
check('второй прогон ничего не меняет', pa.normalize_pods(bank) == [] and bank[0]['gaps'].count(pa.POD_GAP) == 1)

# отрицательный контроль самого условия: испорченный банк ловится
bank = [good(1), good(2)]
del bank[1]['items']['столик 2']
check('контроль: условие сторожа ловит испорченный банк (сет 2) и пропускает целый', violations(bank) == [2])

# сет без items / без дивана — не трогаем
bank = [{'set_id': 'x', 'm2': 30, 'items': {}}, {'set_id': 'y', 'm2': 30, 'items': {'столик': it('t')}}]
check('пустые и бездиванные сеты не трогаем', pa.normalize_pods(bank) == [])

print('итог:', 'FAIL' if fails else 'OK')
sys.exit(1 if fails else 0)
