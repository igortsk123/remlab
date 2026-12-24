"""Вставка в окно: свой буфер tmux на каждую отправку и замок на панель (24.12, советник AD2 A16, Astra-2 шаг 6): два параллельных текста не вставляют друг друга. tmux — подставной."""
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools' / 'direktor'))
import puls  # noqa: E402

FAKE = '''#!/bin/sh
case "$1" in
  list-panes) echo "%7" ;;
  capture-pane) echo "❯ " ;;
  load-buffer) shift; [ "$1" = -b ] && b="$2"; echo "load $b" >> "$FAKE_LOG"; /bin/sleep 0.4; cat > "$FAKE_DIR/$b" ;;
  paste-buffer) shift; while [ $# -gt 0 ]; do [ "$1" = -b ] && b="$2"; shift; done; echo "paste $b $(cat "$FAKE_DIR/$b")" >> "$FAKE_LOG" ;;
  send-keys) ;;
esac
'''


@pytest.fixture
def tmux(tmp_path, monkeypatch):
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    (bin_ / 'tmux').write_text(FAKE, encoding='utf-8')
    (bin_ / 'tmux').chmod(0o755)
    (bin_ / 'sleep').write_text('#!/bin/sh\n', encoding='utf-8')
    (bin_ / 'sleep').chmod(0o755)
    log = tmp_path / 'tmux.log'
    log.write_text('', encoding='utf-8')
    monkeypatch.setenv('PATH', f'{bin_}{os.pathsep}{os.environ["PATH"]}')
    monkeypatch.setenv('FAKE_LOG', str(log))
    monkeypatch.setenv('FAKE_DIR', str(tmp_path))
    return log


def _vstavit(tekst):
    return subprocess.run(['bash', '-c', puls.skript('%7', 'stroka', shapka='', po_id=True)], input=tekst, capture_output=True, encoding='utf-8')


def test_буфер_свой_на_каждую_отправку_не_общий_remlab_puls(tmux):
    assert _vstavit('первый').returncode == 0 and _vstavit('второй').returncode == 0
    rows = [r.split() for r in tmux.read_text(encoding='utf-8').splitlines()]
    imena = [r[1] for r in rows if r[0] == 'load']
    assert len(imena) == 2 and imena[0] != imena[1] and all(i.startswith('remlab-puls-') and i != 'remlab-puls' for i in imena)


def test_два_параллельных_текста_в_одно_окно_не_перемешиваются(tmux):
    itog = []
    nit = [threading.Thread(target=lambda t=t: itog.append(_vstavit(t).returncode)) for t in ('текст-А', 'текст-Б')]
    [x.start() for x in nit]
    [x.join() for x in nit]
    assert itog == [0, 0]
    rows = [r.split(None, 2) for r in tmux.read_text(encoding='utf-8').splitlines()]
    assert [r[0] for r in rows] == ['load', 'paste', 'load', 'paste']                          # вставка целиком, потом следующая (замок на панель)
    assert rows[1][2] != rows[3][2] and {rows[1][2], rows[3][2]} == {'текст-А', 'текст-Б'}          # каждая вставила СВОЙ текст
