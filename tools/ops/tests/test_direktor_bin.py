"""Скрипты директора в git (tools/direktor/bin, T-20261217-ai-director-2 п. 9): все на месте, исполняемые, синтаксис цел.
Python — компиляция без запуска (импорт obhod-shablon лезет в сеть и tmux), bash — `bash -n`."""
import os
import py_compile
import subprocess

import pytest

BIN = os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'bin')
SKRIPTY = ['svodka-zadachi', 'zhurnal-strazh', 'obhod-strazh-remlab', 'obhod-rabochie-remlab', 'ochered-rabochih',
           'push-direktora.sh', 'obhod-shablon', 'obhod-problema', 'zadacha', 'zadacha-ustanovka', 'limity-plan-chas', 'sbor-storozh', 'pamyat-noch', 'tg-patch-gruppa', 'hod-zapis', 'vydacha-vkl', 'zalivka-zamok']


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


# ── Z161б: ff основной копии в хвосте push-direktora.sh не молчит ──
# 25.12 21:49–27.12 `git merge --ff-only` отказывал из-за несохранённых правок памяти, ошибка шла только в push-chain-*.log, основная копия отстала на 221 коммит.
# Хвост между метками прогоняется на настоящих git-репозиториях во временной папке (origin ← основная копия ← «другая» копия с новым коммитом).
NACHALO = '# --- ff основной копии (Z161б) ---'
KONEC = '# --- конец ff основной копии ---'


def _hvost():
    with open(os.path.join(BIN, 'push-direktora.sh'), encoding='utf-8') as f:
        t = f.read()
    assert NACHALO in t and KONEC in t, 'метки хвоста ff пропали из push-direktora.sh'
    return t[t.index(NACHALO):t.index(KONEC) + len(KONEC)]


def _git(cwd, *a):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t',
               GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    r = subprocess.run(['git', '-C', str(cwd), *a], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout


def _stend(tmp_path, gryaznaya):
    """origin + основная копия (osn) + новый коммит в origin, меняющий a.txt. gryaznaya: в osn несохранённая правка a.txt (мешает ff)."""
    origin, osn, drugaya = tmp_path / 'origin.git', tmp_path / 'osn', tmp_path / 'drugaya'
    subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(origin)], check=True)
    subprocess.run(['git', 'clone', '-q', str(origin), str(osn)], check=True, capture_output=True)
    (osn / 'a.txt').write_text('1\n')
    _git(osn, 'add', '.')
    _git(osn, 'commit', '-q', '-m', 'первый')
    _git(osn, 'push', '-q', 'origin', 'HEAD:main')
    subprocess.run(['git', 'clone', '-q', str(origin), str(drugaya)], check=True, capture_output=True)
    (drugaya / 'a.txt').write_text('2\n')
    _git(drugaya, 'commit', '-q', '-am', 'второй')
    _git(drugaya, 'push', '-q', 'origin', 'HEAD:main')
    if gryaznaya:
        (osn / 'a.txt').write_text('чужая несохранённая правка\n')
    return osn


def _prognat(tmp_path, osn):
    hod = tmp_path / 'hod.txt'
    skript = tmp_path / 'hvost.sh'
    skript.write_text('#!/bin/bash\n' + _hvost() + '\n', encoding='utf-8')
    env = dict(os.environ, OSN_KOPIYA=str(osn), HOD_FF=str(hod), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
    r = subprocess.run(['bash', str(skript)], capture_output=True, text=True, env=env)
    return r, (hod.read_text(encoding='utf-8') if hod.exists() else '')


def test_ff_otkaz_pishet_v_hod_i_kod_vozvrata_prezhnij(tmp_path):
    osn = _stend(tmp_path, gryaznaya=True)
    r, hod = _prognat(tmp_path, osn)
    assert r.returncode == 0, 'код возврата прежний: пуш уже ушёл, очередь любой другой код читает как «push не прошёл»'
    assert '❗ основная копия' in hod and 'позади на 1 коммит' in hod and 'a.txt' in hod, hod
    assert '❗ основная копия' in r.stderr
    assert _git(osn, 'show', 'HEAD:a.txt') == '1\n', 'копия не должна сдвинуться при отказе'


def test_ff_udalsya_hod_pust(tmp_path):
    osn = _stend(tmp_path, gryaznaya=False)
    r, hod = _prognat(tmp_path, osn)
    assert r.returncode == 0 and hod == ''
    assert 'второй' in r.stdout
    assert _git(osn, 'show', 'HEAD:a.txt') == '2\n'


def test_ff_hvost_ne_molchit_pri_oshibke_fetch(tmp_path):
    osn = _stend(tmp_path, gryaznaya=False)
    _git(osn, 'remote', 'set-url', 'origin', str(tmp_path / 'net-takogo.git'))
    r, hod = _prognat(tmp_path, osn)
    assert r.returncode == 0 and '❗ основная копия' in hod and 'позади на' in hod, hod
