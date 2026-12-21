"""Pod-комплект сета — кресло 3 + кресло 4 + столик 2 — АТОМАРЕН (Q5 свода №13; владелец №181: «пара визави без стола — зачем»).

ЗАЧЕМ. Лечение (`sets_incremental.heal`) снимает pod целиком, если выбыл любой его член. Контракты (`--enforce-contracts`) этого
не делали: у фото семи столиков Glasar (магазин 99272, CDN gdeslon) пришёл 404 → ворота слота отвергли «столик 2» → он снят
по одному, без замены (честный `coverage_gap: столик 2`), а пара кресел 3/4 осталась без стола в 31 сете. Сторож банка
`services/planner-solver/tests/test_bank_coverage.py::test_second_pod_pair_is_one_sku_from_25m2` стал красным, prepush не пускал ветки.

Здесь — одно общее правило: pod либо целый (оба кресла одного SKU и столик с тем же `pod_key`), либо его нет совсем и записан
явный gap. Чистая функция без БД и сети: её зовут и контракты, и отдельный шаг `--normalize-pods`.
"""
POD_ROLES = ('кресло 3', 'кресло 4', 'столик 2')
# тот же текст, что пишет heal при снятии pod; сторож банка узнаёт gap по подстроке «кресло 3/4» или «quiet_pod»
POD_GAP = 'coverage_gap: pod-комплект (кресло 3/4 + столик 2) — член выбыл, замены нет'
POD_MIN_M2 = 25      # с этой площади банк обязан держать pod или явный gap (Q5)


def _sku(it: dict) -> str:
    return f"{it.get('mid')}:{it.get('eid')}"


def _has_pod_gap(s: dict) -> bool:
    return any('quiet_pod' in str(g) or 'кресло 3/4' in str(g) for g in (s.get('gaps') or []))


def pod_complete(items: dict) -> bool:
    """Все три роли на месте, оба кресла — один SKU, у кресла и столика один `pod_key`."""
    if not all(r in items for r in POD_ROLES):
        return False
    c3, c4, t2 = items['кресло 3'], items['кресло 4'], items['столик 2']
    return _sku(c3) == _sku(c4) and bool(c3.get('pod_key')) and c3.get('pod_key') == t2.get('pod_key') == c4.get('pod_key')


def normalize_pods(sets: list) -> list:
    """Приводит банк (в памяти) к инварианту pod. Возвращает записи для журнала и отчёта:
    {'n': номер сета с 1, 'set_id', 'removed': [(роль, 'mid:eid'), …], 'gap_added': bool}. Ничего не пишет на диск.

    1) pod неполный (нет члена / пара разных SKU / pod_key не сходится) → снять ВСЕХ оставшихся членов, записать gap
       (сет помечается `_relayout_pending`: состав мебели изменился, раскладку пересчитает солвер);
    2) pod нет совсем, сет ≥ 25 м² с диваном и gap о pod нет → записать gap (состав не меняется)."""
    out = []
    for n, s in enumerate(sets, 1):
        items = s.get('items')
        if not isinstance(items, dict):
            continue
        present = [r for r in POD_ROLES if r in items]
        rec = None
        if present and not pod_complete(items):
            removed = [(r, _sku(items[r])) for r in present]
            for r in present:
                items.pop(r, None)
            for k in ('pod_delta_price', 'pod_floor_fp'):
                if k in s:
                    s[k] = 0 if k == 'pod_delta_price' else 0.0
            s['_relayout_pending'] = True
            rec = {'n': n, 'set_id': s.get('set_id'), 'removed': removed, 'gap_added': False}
        elif not present and (s.get('m2') or 0) >= POD_MIN_M2 and 'диван' in items and not _has_pod_gap(s):
            rec = {'n': n, 'set_id': s.get('set_id'), 'removed': [], 'gap_added': False}
        if rec is None:
            continue
        if not _has_pod_gap(s):
            s.setdefault('gaps', []).append(POD_GAP)
            rec['gap_added'] = True
        if rec['removed'] or rec['gap_added']:
            out.append(rec)
    return out


def main(argv: list) -> int:
    """Разовая и аварийная починка банка: `python3 pod_atomic.py [--bank <sets3.json>] [--apply]`.
    Без --apply только печатает, что снимет. С --apply: копия `<банк>.bak-pods` рядом, запись в журнал set_changes
    (reason contract_fail, как у contracts), банк пишется тем же `json.dump`, что у sets_incremental.
    Постоянная защита — вызов `normalize_pods` в конце `sets_incremental.enforce_contracts` (ночной шаг sets_contracts)."""
    import json
    import os
    import shutil
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    path = argv[argv.index('--bank') + 1] if '--bank' in argv else os.path.join(here, 'sets3.json')
    apply = '--apply' in argv
    sets = json.load(open(path, encoding='utf-8'))
    recs = normalize_pods(sets)
    for r in recs:
        what = f"снят pod {[x[0] for x in r['removed']]} ({', '.join(sorted({x[1] for x in r['removed']}))})" if r['removed'] else 'нет pod — записан gap'
        print(f"  сет {r['n']} ({r['set_id']}): {what}")
    print(f'приведено к целому: {len(recs)} (со снятием {sum(1 for r in recs if r["removed"])}, только gap {sum(1 for r in recs if not r["removed"])})')
    if not (apply and recs):
        print('запись не делалась' if recs else 'банк в порядке')
        return 0
    no_id = [r['n'] for r in recs if not r['set_id']]
    if no_id:
        print(f'СТОП: у сетов {no_id} нет set_id — журнал не к чему привязать; банк не тронут')
        return 1
    sys.path.insert(0, here)
    from heal_policy import record
    shutil.copy(path, path + '.bak-pods')
    for r in recs:
        for role, sku in r['removed']:
            record(r['set_id'], role, sku, None, 'contract_fail')
    json.dump(sets, open(path, 'w'), ensure_ascii=False)
    print(f'{path} обновлён (копия {path}.bak-pods), в журнал: {sum(len(r["removed"]) for r in recs)} записей')
    return 0


if __name__ == '__main__':
    import sys
    raise SystemExit(main(sys.argv[1:]))
