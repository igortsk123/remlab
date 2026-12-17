"""Тревоги сторожей — в окно директора по `kto.py`, не жёстко на router (T-20261217-ai-director-2 B п.7).
`limity-plan-chas` и `sbor-storozh` (tools/direktor/bin) до 17.12 слали в common@192.168.0.195 — после переезда директора на algor
(15.12) их строки уходили не туда. Проверяем: адрес из строки «Директор:» плана, метка строки, пустой заголовок без лишних клавиш,
директор не определён → ничего не шлёт. tmux и ssh — подставные (run), сеть не нужна.
Запуск: `python -m pytest tools/ops/tests/test_trevogi_kto.py -q -p no:cacheprovider` (job ops берёт папку целиком)."""
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
DIREKTOR = ROOT / 'tools' / 'direktor'
BIN = DIREKTOR / 'bin'
sys.path.insert(0, str(DIREKTOR))
import kto  # noqa: E402
import puls  # noqa: E402
import stroka  # noqa: E402

ROUTER = 'common@192.168.0.195'


def plan(tmp_path, mashina):
    p = tmp_path / 'plan-zadach.md'
    p.write_text(f'# план\nДиректор: {mashina} (проверка)\n', encoding='utf-8')
    return str(p)


def zapis():
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, 0, '', '')
    return calls, run


@pytest.mark.parametrize('mashina', ['algor', 'pakardev', 'common'])
def test_stroka_k_direktoru_iz_plana(tmp_path, mashina):
    calls, run = zapis()
    assert stroka.main(['--plan', plan(tmp_path, mashina), '--shapka', '[limity-plan] ', 'algor 97 % пусто'], run=run) == 0
    cmd, kw = calls[0]
    host, okno = kto.MASHINY[mashina].ssh, kto.MASHINY[mashina].okno
    assert (cmd[0] == 'bash') if host is None else (cmd[0] == 'ssh' and cmd[-2] == host)
    assert okno in cmd[-1] and "'[limity-plan] '" in cmd[-1]
    assert kw['input'] == 'algor 97 % пусто'


def test_ne_opredelen_nichego_ne_shlyot(tmp_path, capsys):
    p = tmp_path / 'plan-zadach.md'
    p.write_text('Директор: common\nДиректор: algor\n', encoding='utf-8')
    assert stroka.main(['--plan', str(p), 'x'], run=lambda *a, **k: pytest.fail('не должно слать')) == 1
    assert 'не определён' in capsys.readouterr().err


def test_proba_tolko_adres(tmp_path, capsys):
    assert stroka.main(['--plan', plan(tmp_path, 'algor'), '--proba', 'x'], run=lambda *a, **k: pytest.fail('проба не шлёт')) == 0
    assert 'algor' in capsys.readouterr().out


def test_pustaya_shapka_bez_klavish():
    s = puls.skript('tg-remlab:claude', 'stroka', shapka='')
    assert 'send-keys -t "$p" -l' not in s and 'paste-buffer' in s
    assert 'send-keys -t "$p" -l' in puls.skript('tg-remlab:claude', 'stroka', shapka='[конвейер] ')
    assert '[пульс с pakardev' in puls.skript('x:y', 'obhod')


def test_limity_plan_chas(tmp_path):
    zaglushka = tmp_path / 'limity_plan.py'
    zaglushka.write_text("print('algor 98 % — снять рабочих')\n", encoding='utf-8')
    env = dict(os.environ, REMLAB_REPO=str(ROOT), LIMITY_PLAN_PY=str(zaglushka), STROKA_PROBA='1',
               DIREKTOR_PLAN=plan(tmp_path, 'algor'), HOME=str(tmp_path))
    r = subprocess.run(['bash', str(BIN / 'limity-plan-chas')], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert 'директор algor' in r.stdout and kto.MASHINY['algor'].okno in r.stdout
    zaglushka.write_text('', encoding='utf-8')            # тревог нет — молчит
    r = subprocess.run(['bash', str(BIN / 'limity-plan-chas')], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout == ''


def test_sbor_storozh_cherez_kto(tmp_path, monkeypatch):
    monkeypatch.setenv('REMLAB_REPO', str(ROOT))
    loader = importlib.machinery.SourceFileLoader('sbor_storozh_t', str(BIN / 'sbor-storozh'))
    spec = importlib.util.spec_from_loader('sbor_storozh_t', loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    calls, run = zapis()
    assert m.otpravit('[сторож сбора → директор] 21:40 · a: пуст', plan=plan(tmp_path, 'algor'), run=run) == ''
    cmd, kw = calls[0]
    assert cmd[0] == 'ssh' and cmd[-2] == kto.MASHINY['algor'].ssh and kto.MASHINY['algor'].okno in cmd[-1]
    assert kw['input'].startswith('[сторож сбора')


def test_net_zhyostkogo_routera():
    for imya in ('limity-plan-chas', 'sbor-storozh'):
        kod = [s for s in (BIN / imya).read_text(encoding='utf-8').splitlines() if not s.lstrip().startswith('#')]
        tekst = '\n'.join(kod).split('"""')
        bez_doc = ''.join(tekst[::2])           # строки документации — история, не адрес
        assert ROUTER not in bez_doc and 'common:tg-remlab' not in bez_doc, imya
