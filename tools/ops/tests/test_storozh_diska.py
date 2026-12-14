"""Сторож диска для директора (logs_archive.storozh_check): мало места на / или пропал ночной таймер архива → одна строка директору."""
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'direktor'))
import logs_archive as la  # noqa: E402
import puls  # noqa: E402

PRAVILA = {'direktor_free_lt_gb': 20, 'direktor_timer': 'x.timer', 'direktor_every_h': 3}
CHAS = 3600


class Mir:
    """Подменные диск, таймер и окно директора."""

    def __init__(self, monkeypatch, tmp_path):
        self.free, self.timer, self.err, self.ushlo, self.zhurnal = 40.0, '', '', [], []
        monkeypatch.setenv('LOGS_STOROZH_STATE', str(tmp_path / 'storozh.json'))
        monkeypatch.setattr(la, 'free_gb', lambda p: self.free)
        monkeypatch.setattr(la, 'timer_state', lambda unit, run=None: self.timer)
        monkeypatch.setattr(la, 'send_direktoru', self.send)
        monkeypatch.setattr(la, 'alert', lambda text, tg=True: self.zhurnal.append((text, tg)) or True)

    def send(self, line):
        if not self.err:
            self.ushlo.append(line)
        return self.err


@pytest.fixture
def mir(monkeypatch, tmp_path):
    return Mir(monkeypatch, tmp_path)


def test_vsyo_v_poryadke_molchit(mir):
    assert la.storozh_check(PRAVILA, stop_gb=15, now=0) == '' and mir.ushlo == []


def test_malo_mesta_i_nizhe_stopa(mir):
    mir.free = 19.0
    la.storozh_check(PRAVILA, stop_gb=15, now=0)
    assert mir.ushlo == ['диск pakardev: на / свободно 19.0 ГБ (меньше 20)']
    mir.free = 14.0                                   # переход ниже стопа — новая причина, уходит сразу
    la.storozh_check(PRAVILA, stop_gb=15, now=CHAS)
    assert len(mir.ushlo) == 2 and 'ниже 15 ГБ — старты прогонов закрыты' in mir.ushlo[1]


def test_taimer_propal_pri_dostatochnom_meste(mir):
    mir.timer = 'пропал (юнит не найден)'
    la.storozh_check(PRAVILA, stop_gb=15, now=0)
    assert mir.ushlo == ['диск pakardev: ночной таймер архива x.timer пропал (юнит не найден)']


def test_povtor_ne_chashche_every_h_i_snova_posle_propazhi(mir):
    mir.free = 19.0
    for t in (0, CHAS, 2 * CHAS):
        la.storozh_check(PRAVILA, now=t)
    assert len(mir.ushlo) == 1
    la.storozh_check(PRAVILA, now=3 * CHAS)
    assert len(mir.ushlo) == 2
    mir.free = 40.0
    la.storozh_check(PRAVILA, now=4 * CHAS)
    mir.free = 19.0
    la.storozh_check(PRAVILA, now=4 * CHAS + 60)      # причина пропадала — вернулась, строка сразу
    assert len(mir.ushlo) == 3


def test_ne_ushla_povtoryaetsya_i_v_zhurnale(mir):
    mir.free, mir.err = 19.0, 'в окне открыт выбор или запрос разрешения'
    out = la.storozh_check(PRAVILA, now=0)
    assert out.startswith('❗') and mir.zhurnal and mir.zhurnal[0][1] is False
    mir.err = ''
    la.storozh_check(PRAVILA, now=60)
    assert len(mir.ushlo) == 1


def test_bez_klyuchej_vyklyucheno(mir):
    mir.free, mir.timer = 1.0, 'пропал (юнит не найден)'
    assert la.storozh_check({'direktor_free_lt_gb': None, 'direktor_timer': None}) == '' and mir.ushlo == []


@pytest.mark.parametrize('stdout,kod,zhdem', [
    ('LoadState=loaded\nActiveState=active\n', 0, ''),
    ('LoadState=not-found\nActiveState=inactive\n', 0, 'пропал (юнит не найден)'),
    ('LoadState=not-found\nActiveState=failed\n', 0, 'пропал (юнит не найден)'),
    ('LoadState=loaded\nActiveState=inactive\n', 0, 'не активен (inactive)'),
    ('', 1, 'состояние не узнать (systemctl код 1)'),
])
def test_timer_state(stdout, kod, zhdem):
    assert la.timer_state('x.timer', run=lambda *a, **k: subprocess.CompletedProcess(a, kod, stdout, '')) == zhdem


def test_timer_state_net_systemctl():
    def net(*a, **k):
        raise FileNotFoundError('systemctl')
    assert la.timer_state('x.timer', run=net) == 'состояние не узнать (FileNotFoundError)'


@pytest.mark.parametrize('flagi,strok', [(['--apply', '--digest', '--if-low', '--growth'], 1), (['--if-low'], 0), ([], 0)])
def test_main_tolko_chasovoj_zapusk(mir, monkeypatch, tmp_path, capsys, flagi, strok):
    """Места на перенос хватает («не нужен»), таймера нет — строка всё равно уходит; сухой запуск не пишет."""
    src = tmp_path / 'src'
    src.mkdir()
    rules = tmp_path / 'rules.json'
    rules.write_text(json.dumps({'start_min_free_gb': 15, 'archive': dict(PRAVILA, src=str(src), dst=str(tmp_path / 'dst'), adaptive=[{'free_lt_gb': 20, 'days': 1}])}))
    monkeypatch.setenv('LOGS_ARCHIVE_RULES', str(rules))
    monkeypatch.setenv('LOGS_ARCHIVE_REPO', str(tmp_path))
    monkeypatch.setenv('LOGS_ARCHIVE_LOCK', str(tmp_path / 'lock'))
    mir.timer = 'пропал (юнит не найден)'
    assert la.main(flagi) == 0
    assert len(mir.ushlo) == strok


def test_boevye_pravila_i_stroka_v_okno(monkeypatch, tmp_path):
    """Боевой dev-disk.json включает сторожа на таймер, файл которого есть в репозитории; строка уходит функцией пульса."""
    monkeypatch.delenv('LOGS_ARCHIVE_RULES', raising=False)
    r = la.rules()
    assert r['direktor_free_lt_gb'] == 20
    assert os.path.isfile(os.path.join(la.ROOT, 'infra', 'server', 'dev-disk', r['direktor_timer']))
    plan = tmp_path / 'plan.md'
    plan.write_text(f'{puls.KTO.METKA} common\n', encoding='utf-8')
    vyzovy = []

    def run(cmd, **k):
        vyzovy.append((cmd, k['input']))
        return subprocess.CompletedProcess(cmd, 0, '', '')

    assert puls.stroka_direktoru('диск pakardev: проба', plan=str(plan), run=run) == ''
    cmd, tekst = vyzovy[0]
    assert tekst == 'диск pakardev: проба' and 'common:tg-remlab' in cmd[-1] and '[конвейер] ' in cmd[-1]
