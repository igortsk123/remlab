#!/usr/bin/env python3
"""Точечная пересборка: считаем солвером ТОЛЬКО сцены изменившихся комплектов.

ЗАЧЕМ. После автозамены товара пересчитывать все 272 сцены незачем — поменялся один комплект.
Но и «пересчитать что-нибудь» нельзя: отчёт приёмки един, и если часть сцен посчитана старым
составом, а часть новым, глобальные пороги проверяются по франкенштейну.

Поэтому радиус берётся ОТ ПРИЧИНЫ, а не «на глаз»:
  * товар выбыл из продажи        → все комплекты, где он стоял;
  * поменялся слот одного комплекта → только этот комплект;
  * изменились габариты            → все сцены этого комплекта;
  * изменилось только фото         → раскладку НЕ трогаем вовсе (меш/рендер — другой конвейер);
  * изменились правила солвера     → точечный режим ЗАПРЕЩЁН, нужен полный экзамен (урок 297:
    `acceptance_run` резюмирует по существующему jsonl, и отчёт после правок кода обязателен
    к удалению — иначе экзамен загрязнён сценами старого движка).

Комплект опознаётся стабильным `set_id`, но сцены пока названы по НОМЕРУ (`setN-base`), поэтому
перед пересчётом сверяем карту «номер → id»: уехала — значит пересчитали бы не то, и мы
останавливаемся, а не делаем вид, что всё хорошо.

  ~/venvs/scout/bin/python resolve_affected.py            # показать план пересчёта
  ~/venvs/scout/bin/python resolve_affected.py --run      # пересчитать и слить отчёт
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

SETS = os.path.join(HERE, 'sets3.json')
SCENES = os.path.join(HERE, 'acceptance-scenes.json')
REPORT_JL = os.path.join(HERE, 'acceptance-report-zoned.jsonl')
PY = os.path.expanduser('~/venvs/scout/bin/python')
# Приёмка 76 А (P1): сцена, которой бюджет шага не дал новой записи, не должна пропадать из отчёта.
PENDING = os.path.join(HERE, 'acceptance-dropped-old.jsonl')   # прежние записи убранных сцен — пока не пришли новые
SKIPPED = os.path.join(HERE, 'acceptance-skipped.json')        # сцены без новой записи — в список следующего дня


def _scene_of(line: str):
    try:
        return json.loads(line).get('scene')
    except Exception:  # noqa: BLE001 — битая строка отчёта не должна ронять пересчёт
        return None


def load_skipped() -> list[str]:
    try:
        return [s for s in json.load(open(SKIPPED, encoding='utf-8')) if isinstance(s, str)]
    except (OSError, ValueError):
        return []


def affected_scene_ids(hours: int = 24) -> tuple[list[str], list[str]]:
    """(сцены к пересчёту, предупреждения). К заменам за `hours` добавляются сцены, которым вчера не хватило бюджета шага."""
    warn = []
    from heal_policy import affected_sets
    from set_identity import check, index_map
    sets = json.load(open(SETS))
    problems = check(sets)
    if problems:
        warn += problems
    changed = set(affected_sets(hours))
    nums = {n for n, sid in index_map(sets).items() if sid in changed} if changed else set()
    left = set(load_skipped())
    scenes = [sc['id'] for sc in json.load(open(SCENES)) if sc.get('set') in nums or sc['id'] in left]
    return scenes, warn


def drop_from_report(scene_ids: set[str]) -> int:
    """Убрать пересчитываемые сцены из кэша отчёта — иначе прогон их «подхватит готовыми».
    Прежние записи не теряются: уходят в PENDING и возвращаются, если новой записи не пришло (restore_missing)."""
    if not os.path.exists(REPORT_JL):
        return 0
    kept, old = [], []
    for line in open(REPORT_JL, encoding='utf-8'):
        line = line.rstrip('\n')
        if _scene_of(line) in scene_ids:
            old.append(line)
        else:
            kept.append(line)
    if old:
        open(PENDING, 'a', encoding='utf-8').write('\n'.join(old) + '\n')     # сперва копия, потом правка отчёта
        open(REPORT_JL + '.bak-partial', 'w', encoding='utf-8').write('\n'.join(kept) + '\n')
        os.replace(REPORT_JL + '.bak-partial', REPORT_JL)
    return len(old)


def restore_missing(scene_ids: set[str]) -> list[str]:
    """После прогона (и при старте — за оборвавшимся прошлым): сцены без новой записи получают прежнюю обратно,
    их номера пишутся в SKIPPED (следующий день их пересчитает). Сцена с новой записью — прежняя стирается окончательно."""
    have = set()
    if os.path.exists(REPORT_JL):
        have = {s for s in (_scene_of(l) for l in open(REPORT_JL, encoding='utf-8')) if s}
    old = []
    if os.path.exists(PENDING):
        old = [l.rstrip('\n') for l in open(PENDING, encoding='utf-8') if l.strip()]
    missing = sorted({s for s in scene_ids if s not in have} | {s for s in (_scene_of(l) for l in old) if s and s not in have})
    back = [l for l in old if _scene_of(l) in missing]
    if back:
        with open(REPORT_JL, 'a', encoding='utf-8') as f:
            f.write('\n'.join(back) + '\n')
    if os.path.exists(PENDING):
        os.replace(PENDING, PENDING + '.done')        # разобран; .done перезапишется следующим разом
    json.dump(missing, open(SKIPPED, 'w', encoding='utf-8'), ensure_ascii=False)
    return missing


def main() -> int:
    hours = int(os.environ.get('RESOLVE_HOURS', '24'))
    if '--run' in sys.argv and os.path.exists(PENDING):
        # прошлый прогон оборвался (убит/упал) до возврата записей — вернуть их до всего остального
        print('прошлый прогон не довёл возврат записей; возвращаю:', restore_missing(set()))
    scenes, warn = affected_scene_ids(hours)
    for w in warn:
        print('  ⚠', w)
    if warn:
        # Сдвиг номеров означает, что сцены `setN-*` указывают не на те комплекты. Пересчёт в
        # такой ситуации даёт уверенно неверный результат — это хуже, чем не пересчитать.
        print('пересчёт остановлен: идентичность комплектов нарушена, сперва разобраться')
        return 1
    if not scenes:
        print(f'за {hours} ч замен не было — пересчитывать нечего')
        return 0
    print(f'изменившихся сцен: {len(scenes)} из 272')
    for s in scenes[:12]:
        print('  ', s)
    if '--run' not in sys.argv:
        print('это был показ; пересчитать — ключом --run')
        return 0
    dropped = drop_from_report(set(scenes))
    print(f'из кэша отчёта убрано записей: {dropped}')
    import acceptance_limits as AL
    # общий бюджет шага (rules/acceptance-limits.json): после него acceptance_run новые сцены не берёт — SKIPPED, не TIMEOUT (приёмка 75 Б-2)
    env = {**os.environ, 'ACC_SCENES': ','.join(scenes), 'ACC_BUDGET_S': str(AL.step_budget())}
    r = subprocess.run([PY, os.path.join(HERE, 'acceptance_run.py'), 'zoned'], env=env)
    left = restore_missing(set(scenes))     # без новой записи (бюджет, сбой) — прежняя запись назад, сцена в список следующего дня
    if left:
        print(f'без новой записи {len(left)} сцен (прежние записи возвращены, завтра пересчёт): ' + ', '.join(left[:12]))
    if r.returncode != 0:
        print('прогон сцен завершился с ошибкой — отчёт мог остаться неполным')
        return r.returncode
    # Пороги проверяются на ОБЪЕДИНЁННОМ отчёте: точечный пересчёт не отменяет глобальных
    # требований, а сам по себе о них ничего не знает.
    print('пересчитано; глобальные пороги проверять на объединённом отчёте '
          '(acceptance_analyze.py)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
