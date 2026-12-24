"""Скрипты директора в git (tools/direktor/bin, T-20261217-ai-director-2 п. 9): все на месте, исполняемые, синтаксис цел.
Python — компиляция без запуска (импорт obhod-shablon лезет в сеть и tmux), bash — `bash -n`."""
import os
import py_compile
import subprocess

import pytest

BIN = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'bin')
SKRIPTY = ['svodka-zadachi', 'zhurnal-strazh', 'obhod-strazh-remlab', 'obhod-rabochie-remlab',
           'push-direktora.sh', 'obhod-shablon', 'obhod-problema', 'zadacha', 'zadacha-ustanovka', 'limity-plan-chas', 'sbor-storozh', 'pamyat-noch']


@pytest.mark.parametrize('imya', SKRIPTY)
def test_skript_na_meste_i_ispolnyaemyj(imya):
    p = os.path.join(BIN, imya)
    assert os.path.isfile(p), f'нет {imya}'
    assert os.access(p, os.X_OK), f'{imya} без бита исполнения'


@pytest.mark.parametrize('imya', SKRIPTY)
def test_sintaksis(imya, tmp_path):
    p = os.path.join(BIN, imya)
    with open(p, encoding='utf-8') as f:
        pervaya = f.readline()
    if 'python' in pervaya:
        py_compile.compile(p, cfile=str(tmp_path / 'x.pyc'), doraise=True)
    else:
        assert 'bash' in pervaya, f'{imya}: неизвестный интерпретатор {pervaya!r}'
        r = subprocess.run(['bash', '-n', p], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_spisok_polnyj():
    lishnie = sorted(set(os.listdir(BIN)) - set(SKRIPTY) - {'README.md', '__pycache__'})
    assert not lishnie, f'новый скрипт в tools/direktor/bin — добавить в SKRIPTY и README: {lishnie}'
