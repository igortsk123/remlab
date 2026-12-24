"""Пульс директора `tools/direktor/puls.py` и его таймеры `infra/server/direktor/` (T-20261213-pravila/4). tmux — подставной.
Запуск: `python -m pytest tools/ops/tests/test_puls.py -q -p no:cacheprovider` (job ops берёт папку целиком)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools' / 'direktor'))
import kto  # noqa: E402
import puls  # noqa: E402

UNITS = ROOT / 'infra' / 'server' / 'direktor'
FAKE_TMUX = '''#!/bin/sh
echo "$1" >> "$FAKE_LOG"
case "$1" in
  list-panes) echo "$FAKE_OKNO" ;;
  display-message) echo "%7" ;;
  capture-pane) echo "$FAKE_EKRAN" ;;
  load-buffer) cat > "$FAKE_LOG.buf" ;;
  send-keys) shift; echo "keys: $*" >> "$FAKE_LOG" ;;
esac
'''


@pytest.fixture
def tmux(tmp_path, monkeypatch):
    """Подставные tmux и sleep в PATH; возвращает функцию «запустить скрипт окна»."""
    bin_ = tmp_path / 'bin'
    bin_.mkdir()
    for name, body in (('tmux', FAKE_TMUX), ('sleep', '#!/bin/sh\n')):
        (bin_ / name).write_text(body, encoding='utf-8')
        (bin_ / name).chmod(0o755)
    log = tmp_path / 'tmux.log'
    monkeypatch.setenv('PATH', f'{bin_}{os.pathsep}{os.environ["PATH"]}')
    monkeypatch.setenv('FAKE_LOG', str(log))

    def go(vid, ekran='❯ ', okno='common:tg-remlab', est='common:tg-remlab', proba=False, text='строка 1\nстрока 2'):
        log.write_text('', encoding='utf-8')
        monkeypatch.setenv('FAKE_EKRAN', ekran)
        monkeypatch.setenv('FAKE_OKNO', est)
        r = subprocess.run(['bash', '-c', puls.skript(okno, vid, proba)], input=text, capture_output=True, encoding='utf-8')
        buf = Path(f'{log}.buf')
        return r.returncode, log.read_text(encoding='utf-8'), buf.read_text(encoding='utf-8') if buf.exists() else ''
    return go


def test_vstavka_tselikom_i_enter(tmux):
    rc, log, buf = tmux('obhod')
    assert rc == 0 and buf == 'строка 1\nстрока 2'
    rows = log.split('\n')
    assert [r.split(':')[0] for r in rows if r] == ['list-panes', 'display-message', 'capture-pane', 'capture-pane', 'load-buffer', 'send-keys', 'keys', 'paste-buffer', 'send-keys', 'keys']
    assert 'пульс с pakardev · дневной обход' in log and rows[-2].endswith('Enter')


@pytest.mark.parametrize('ekran,kod', [('Do you want to proceed?\n Esc to cancel', 3), ('Press up to edit queued messages', 5)])
def test_ne_pechataet_v_vybor_i_vtorym_v_ochered(tmux, ekran, kod):
    rc, log, _ = tmux('obhod', ekran=ekran)
    assert rc == kod and 'send-keys' not in log and 'paste-buffer' not in log


def test_utro_vstayot_v_ochered_a_ne_propadaet(tmux):
    rc, log, _ = tmux('utro', ekran='Press up to edit queued messages')
    assert rc == 0 and 'paste-buffer' in log


def test_net_okna_i_proba(tmux):
    assert tmux('noch', est='common:other')[0] == 4
    rc, log, buf = tmux('obhod', proba=True)
    assert rc == 0 and 'send-keys' not in log and buf == ''


def plan(tmp_path, mashina):
    p = tmp_path / 'plan.md'
    p.write_text(f'Директор: {mashina} с 13.12 11:45\n', encoding='utf-8')
    return str(p)


@pytest.mark.parametrize('mashina', list(kto.MASHINY))
def test_mashina_iz_shapki(tmp_path, capsys, mashina):
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, 0, '', '')

    assert puls.main(['obhod', '--plan', plan(tmp_path, mashina)], run=run) == 0
    cmd, kw = calls[0]
    host, okno = kto.MASHINY[mashina].ssh, kto.MASHINY[mashina].okno
    assert (cmd[0] == 'bash') if host is None else (cmd[0] == 'ssh' and cmd[-2] == host and '-n' not in cmd)
    assert okno in cmd[-1] and kw['input'] == puls.tekst('obhod') and mashina in capsys.readouterr().out


def test_kody_i_dve_stroki(tmp_path, capsys):
    def run_kod(k):
        return lambda cmd, **kw: subprocess.CompletedProcess(cmd, k, '', 'boom')

    p = plan(tmp_path, 'common')
    assert puls.main(['obhod', '--plan', p], run=run_kod(5)) == 0
    for k, word in ((3, 'выбор'), (4, 'окна нет'), (255, 'boom')):
        assert puls.main(['obhod', '--plan', p], run=run_kod(k)) == 1
        assert word in capsys.readouterr().out
    Path(p).write_text('Директор: common\nДиректор: algor\n', encoding='utf-8')
    assert puls.main(['obhod', '--plan', p], run=lambda *a, **k: pytest.fail('не должно слать')) == 1


def test_teksty_bez_privyazki_k_mashine():
    for vid in puls.VIDY:
        t = puls.tekst(vid)
        assert '/home/common' not in t and '/home/algor' not in t, vid
        assert 'Esc to cancel' not in t and 'edit queued messages' not in t, vid      # иначе пульс принял бы свой текст на экране за выбор/очередь
    d = puls.tekst('obhod')                     # по этим меткам хук сводки (obhod-napominanie) узнаёт промпт
    assert d.startswith('[обход директора') and 'день' in d[:60] and '[утренняя сводка' in puls.tekst('utro')
    assert '[обход директора' not in puls.tekst('noch')


def test_taymery():
    service = (UNITS / 'remlab-direktor-puls@.service').read_text(encoding='utf-8')
    assert 'tools/direktor/puls.py %i' in service
    raspisanie = {'obhod': '07..20:02/15:00', 'noch': '00..06,21..23:04/15:00', 'utro': '07:04:00', 'pamyat': '08,12,16,20:27:00'}
    assert set(raspisanie) == set(puls.VIDY)
    for vid, kogda in raspisanie.items():
        t = (UNITS / f'remlab-direktor-puls-{vid}.timer').read_text(encoding='utf-8')
        assert f'OnCalendar=*-*-* {kogda} Europe/London\n' in t and f'Unit=remlab-direktor-puls@{vid}.service\n' in t and 'Persistent=false' in t
