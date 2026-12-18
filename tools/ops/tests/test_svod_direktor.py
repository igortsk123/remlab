"""Свод памяти remlab — один исполнитель (tools/direktor/bin/pamyat-noch, блок svod-direktor; T-20261217-ai-director-2 §2 п. 7).
17.12 remlab сводили две машины (algor 02:30, pakardev 03:30). Блок вырезается из скрипта и гоняется в bash с подставным kto.py:
директор algor → на algor свод, на pakardev пропуск со строкой; директор не определён — пропуск со строкой; другие проекты — как были."""
import os
import re
import subprocess

import pytest

SKRIPT = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'bin', 'pamyat-noch')
with open(SKRIPT, encoding='utf-8') as _f:
    BLOK = re.search(r'  # >>> svod-direktor.*?  # <<< svod-direktor\n', _f.read(), re.S)[0]

ALGOR = 'print("algor")\n'
NET = 'import sys; sys.exit(1)\n'


def progon(tmp_path, proekt, mashina, kto):
    d = tmp_path / proekt / 'tools' / 'direktor'
    d.mkdir(parents=True)
    (d / 'kto.py').write_text(kto, encoding='utf-8')
    sh = ('z() { echo "Z:$*"; }\nmashina=' + mashina + '\nfor papka in ' + str(tmp_path / proekt) +
          '; do\n  proekt=$(basename "$papka")\n' + BLOK + '  echo SVOD:$proekt\ndone\n')
    return subprocess.run(['bash', '-c', sh], capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize('proekt,mashina,kto,ozhid', [
    ('remlab', 'algor', ALGOR, 'SVOD:remlab'),
    ('remlab', 'pakardev', ALGOR, 'Z:remlab: свод не здесь — директор algor'),
    ('remlab', 'algor', NET, 'Z:remlab: свод не здесь — директор не определён'),
    ('tamara', 'pakardev', ALGOR, 'SVOD:tamara'),
])
def test_odin_ispolnitel_svoda(tmp_path, proekt, mashina, kto, ozhid):
    assert progon(tmp_path, proekt, mashina, kto) == ozhid
