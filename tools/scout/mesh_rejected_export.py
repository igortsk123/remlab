#!/usr/bin/env python3
"""Выгрузка «забракованные модели» для каталога конфигуратора — ТОЛЬКО ЧТЕНИЕ базы (Z232, Z224 §3 Б, слово владельца 840).

`tools/flat3d/build-catalogue.mjs` отбирает мебель по индексу прода, а индекс накопительный: модель, забракованная человеком после
выкладки, из него не уходит. Список «не пускать» — тот же запрос, что у демо (`room_bindings.rejected_sql`: брак человека ∪ действующий
`owner_reject` ∪ жёсткий карантин), чтобы условие не жило в двух копиях.

  ~/venvs/scout/bin/python tools/scout/mesh_rejected_export.py [--out data/flat3d/mesh-rejected.json]

КТО И КОГДА ЗАПУСКАЕТ (Z389): вручную, тот, кто пересобирает каталог, — ПЕРЕД каждым `node tools/flat3d/build-catalogue.mjs` (файл
живёт сутки). Автоматически его никто не запускает (ни CI, ни deploy.sh, ни cron — git grep), поэтому без этого шага сборка встаёт.

Пишет `data/flat3d/mesh-rejected.json`: {generatedAt (UTC, с временем), count, ids[]}. Сборка каталога читает его и ОСТАНАВЛИВАЕТСЯ, если
файла нет, он старше суток или битый (Astra): без свежего списка каталог не собирается. Пустой список не пишем — это сбой запроса,
не «браков нет». Файл — выход сборки, в git не лежит (`.gitignore`). В базу не пишет.
"""
import json
import os
import sys
import tempfile
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(os.path.dirname(HERE))
DEFAULT_OUT = os.path.join(ROOT, 'data', 'flat3d', 'mesh-rejected.json')
MIN_IDS = 1   # пустой ответ — сбой запроса: живых забракованных сотни, ноль значит «не прочитали»


def payload(ids, now=None) -> dict:
    """Тело файла: отсортированные уникальные mesh_id + время выгрузки (UTC, секунды)."""
    ids = sorted({str(i) for i in ids if i})
    if len(ids) < MIN_IDS:
        raise ValueError('список забракованных моделей пуст — запрос не отработал, файл не пишу')
    now = now or datetime.now(timezone.utc)
    return {'_about': 'Забракованные модели (брак человека, отказ владельца, жёсткий карантин). Пишет tools/scout/mesh_rejected_export.py — '
                      'руками не править; build-catalogue.mjs стоп, если файла нет или он старше суток.',
            'generatedAt': now.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'count': len(ids), 'ids': ids}


def write(path, ids, now=None) -> dict:
    """Атомарно пишет файл (временный рядом + переименование): сбой посреди записи не оставит битый список."""
    body = payload(ids, now)
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.mesh-rejected-', suffix='.tmp', dir=os.path.dirname(path) or '.')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.write('\n')
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return body


def main(argv) -> int:
    out = argv[argv.index('--out') + 1] if '--out' in argv else DEFAULT_OUT
    import room_bindings as RB
    try:
        ids = RB.rejected_ids()
        body = write(out, ids)
    except Exception as e:  # noqa: BLE001 — любой сбой = старый файл остаётся, сборка каталога сама увидит возраст
        print(f'выгрузка забракованных не удалась: {e}', file=sys.stderr)
        return 1
    print(f"забракованных моделей: {body['count']} → {out} ({body['generatedAt']})")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
