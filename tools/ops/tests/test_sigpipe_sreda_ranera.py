"""Z76 п. 8 (23.12): красный CI «Broken pipe» на раннере GitHub (tour-reissue, 2737f4cbc; починка f46e6bacc) — защита держит В СРЕДЕ РАННЕРА.
Раннер GitHub на .NET запускает шаги с игнорируемыми SIGPIPE и SIGINT (наследуют bash и дети): `printf … | head -1` не убивается трубой, а печатает «write error: Broken pipe».
Локально это не видно — самопроверка зелёная и без игнора. Здесь: (1) самопроверка `tour-reissue-selftest.sh` целиком под игнором сигналов, как на раннере → все случаи прошли;
(2) мутация: в копии скрипта возвращена прежняя строка с трубой → самопроверка краснеет именно на случае «SIGPIPE игнорируется».
Запуск: python3 -m pytest tools/ops/tests/test_sigpipe_sreda_ranera.py -q -p no:cacheprovider"""
import os
import shutil
import signal
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[3]
NOVAYA = "first=${warns%%$'\\n'*}; first=${first#WARN:tour_reissue: }; first=${first//$'\\t'/ }"
STARAYA = "first=$(printf '%s\\n' \"$warns\" | head -1 | sed 's/^WARN:tour_reissue: //' | tr '\\t' ' ')"


def kak_na_ranere():
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def selftest(papka_ops: Path, ranner: bool):
    return subprocess.run(['bash', str(papka_ops / 'tour-reissue-selftest.sh')], capture_output=True, text=True, timeout=300,
                          preexec_fn=kak_na_ranere if ranner else None,
                          env={k: v for k, v in os.environ.items() if not k.startswith('PYTEST_')})   # шаг CI — не под pytest (иначе защита «под тестом» отказывает фоновому проходу)


def kopiya_ops(kuda: Path) -> Path:
    """Дерево-двойник: копия одной tools/ops (её скрипт мутируем), всё остальное — ссылками на настоящее (самопроверка ходит и в соседние папки от ROOT)."""
    for p in ROOT.iterdir():
        if p.name not in ('tools', '.git', 'node_modules'):
            (kuda / p.name).symlink_to(p)
    (kuda / 'tools').mkdir()
    for p in (ROOT / 'tools').iterdir():
        if p.name != 'ops':
            (kuda / 'tools' / p.name).symlink_to(p)
    dst = kuda / 'tools' / 'ops'
    shutil.copytree(ROOT / 'tools' / 'ops', dst, ignore=shutil.ignore_patterns('tests', '__pycache__', 'node_modules'))
    return dst


def test_novaya_stroka_v_skripte_est():
    assert NOVAYA in (ROOT / 'tools/ops/tour-reissue.sh').read_text(encoding='utf-8'), 'строка без трубы пропала — тест мутации ничего бы не проверил'


@pytest.mark.vneshnee_nastoyashchee   # самопроверка запускает проход в фоне через настоящий setsid (локально, без сети); заглушка conftest его бы остановила
def test_samoproverka_tour_reissue_zelyonaya_pri_ignore_sigpipe_kak_na_ranere(tmp_path):
    r = selftest(kopiya_ops(tmp_path), ranner=True)
    assert r.returncode == 0 and 'все случаи прошли' in r.stdout and 'write error' not in r.stdout, r.stdout[-1500:] + r.stderr[-500:]


@pytest.mark.vneshnee_nastoyashchee
def test_mutatsiya_prezhnyaya_truba_krasnit_samoproverku_tolko_na_sluchae_sigpipe(tmp_path):
    ops = kopiya_ops(tmp_path)
    f = ops / 'tour-reissue.sh'
    t = f.read_text(encoding='utf-8')
    assert NOVAYA in t
    f.write_text(t.replace(NOVAYA, STARAYA), encoding='utf-8')
    r = selftest(ops, ranner=True)
    assert r.returncode != 0 and 'FAIL большой отчёт (SIGPIPE игнорируется, как в CI)' in r.stdout, 'мутация не поймана:\n' + r.stdout[-1500:]
    assert 'write error: Broken pipe' in r.stdout, 'ошибка записи в трубу должна быть видна в выводе — иначе ловится не тем, чем нужно'
