"""prepush_check.ci_units: шаг с `continue-on-error: true` — не гейт (slow, «проверит CI»); обычный шаг — как было.
Причина (28.12, Z172-n3): `bash tools/ops/obraz-predka.sh "$IMAGE" "$BEFORE_SHA" "$TARGET_SHA"` по замыслу даёт код 1 («собираем»), CI это терпит, а prepush
гонял команду как есть и останавливал пуш. Запуск: python -m pytest tools/ops/tests/test_prepush_coe.py -q -p no:cacheprovider"""
from __future__ import annotations

import os
import sys
import textwrap

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import prepush_check as P  # noqa: E402

CI = textwrap.dedent("""\
    jobs:
      a:
        steps:
          - name: терпимый
            continue-on-error: true
            run: bash tools/ops/x-terpimyj.sh "$A" "$B"
          - name: терпимый, но строкой-выражением
            continue-on-error: ${{ matrix.x }}
            run: bash tools/ops/x-vyrazhenie.sh
          - name: обычный
            run: bash tools/ops/x-obychnyj.sh
    """)


def test_terpimyj_shag_peredaetsya_ci_a_obychnyj_ostaetsya(tmp_path):
    (tmp_path / 'ci.yml').write_text(CI, encoding='utf-8')
    tools = tmp_path / 'tools' / 'ops'
    tools.mkdir(parents=True)
    for n in ('x-terpimyj.sh', 'x-vyrazhenie.sh', 'x-obychnyj.sh'):
        (tools / n).write_text('#!/usr/bin/env bash\nexit 1\n', encoding='utf-8')
    u = {x['cmd'].split()[1].rsplit('/', 1)[1]: x for x in P.ci_units(str(tmp_path / 'ci.yml'), str(tmp_path))}
    assert u['x-terpimyj.sh']['slow'] is True, 'continue-on-error: true — шаг не гейт, prepush его не гоняет'
    assert u['x-vyrazhenie.sh']['slow'] is False, 'выражение вместо true — как обычный шаг (терпимость не доказана)'
    assert u['x-obychnyj.sh']['slow'] is False, 'обычный шаг гоняется как раньше'
