"""«Пачка 75» шаблона обхода `~/.local/bin/obhod-shablon`: число берётся из общего счётчика `tools/scout/konveyer/pachka_gotovo.py` (тот же у `obhod-problema`) —
значки «ГОДЕН» страницы конвейеров. Было 14.12: «4 из 75» по статусу самого свежего паспорта и «9 из 75» из файла от 11.12 (верно было 37).
  python -m pytest tools/ops/tests/test_obhod_shablon_pachka.py -q
Договор счётчика проверяется всегда; сам шаблон — когда он есть на машине и счётчик в него поставлен (иначе эти тесты пропущены). Проверить копию до установки:
OBHOD_SHABLON=<путь>."""
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import time

import pytest

SCHETCHIK = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'scout', 'konveyer', 'pachka_gotovo.py')
SHABLON = os.environ.get('OBHOD_SHABLON') or os.path.expanduser('~/.local/bin/obhod-shablon')


def _zagruzit():
    if not os.path.exists(SHABLON):
        return None
    ld = importlib.machinery.SourceFileLoader('obhod_shablon_p', SHABLON)
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader('obhod_shablon_p', ld))
    ld.exec_module(m)
    return m if hasattr(m, 'PACHKA_GOTOVO') else None


OS = _zagruzit()
shablon = pytest.mark.skipif(OS is None, reason='нет obhod-shablon или общий счётчик в него ещё не поставлен')


def _stranica(tmp_path):
    """Маленькая страница конвейеров: два товара, годен один (по к2)."""
    p = tmp_path / 'index.html'
    stroka = lambda n, v: f'<div class=row data-n="{n}" data-v="{v}"></div>'  # noqa: E731
    p.write_text(f'<section data-k=k1>{stroka("1:100", "brak")}{stroka("1:200", "zhdet_dir")}</section>'
                 f'<section data-k=k2>{stroka("1:100", "ok")}{stroka("1:200", "brak")}</section>', encoding='utf-8')
    return p


@pytest.fixture
def stranica(tmp_path, monkeypatch):
    p = _stranica(tmp_path)
    monkeypatch.setenv('SCHET_STRANICY', str(p))
    monkeypatch.setattr(OS, 'PACHKA_GOTOVO', SCHETCHIK)
    return p


def test_dogovor_schetchika_s_shablonom(tmp_path):
    """Шаблон зовёт файл системным python с -I и берёт строку из вывода; путь к странице — из окружения."""
    zvat = lambda put: subprocess.run([sys.executable, '-I', SCHETCHIK], capture_output=True, text=True, timeout=60,  # noqa: E731
                                      env={**os.environ, 'SCHET_STRANICY': str(put)}).stdout.strip()
    assert zvat(_stranica(tmp_path)).startswith('Пачка 75: годных товаров 1 из 2 ')
    assert zvat(tmp_path / 'net.html').startswith('Пачка 75: не посчитана')


@shablon
def test_chislo_iz_stranicy_konvejerov(stranica):
    s = OS.stroki_pachka()
    assert len(s) == 1 and 'годных товаров 1 из 2' in s[0]


@shablon
def test_net_schetchika_ili_stranicy_ne_vydumyvaet_chislo(stranica, monkeypatch, tmp_path):
    monkeypatch.setenv('SCHET_STRANICY', str(tmp_path / 'net.html'))
    assert 'не посчитана' in OS.stroki_pachka()[0]
    monkeypatch.setattr(OS, 'PACHKA_GOTOVO', str(tmp_path / 'net.py'))
    assert 'не посчитана' in OS.stroki_pachka()[0]


@shablon
def test_istochniki_pokazyvaet_vozrast_stranicy(stranica):
    t = time.time() - 7 * 60
    os.utime(stranica, (t, t))
    pr = [r for r in OS.istochniki('', {}, time.time()) if r[0].startswith('Пачка 75')][0]
    assert pr[1].endswith('index.html') and 6 < pr[2] < 9
