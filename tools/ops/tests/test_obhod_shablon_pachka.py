"""«Пачка 75» шаблона обхода `~/.local/bin/obhod-shablon`: число берётся из общего счётчика `tools/scout/konveyer/pachka_gotovo.py` (тот же у `obhod-problema`) —
значки «ГОДЕН» страницы конвейеров. Было 14.12: «4 из 75» по статусу самого свежего паспорта и «9 из 75» из файла от 11.12 (верно было 37).
  python -m pytest tools/ops/tests/test_obhod_shablon_pachka.py -q
Нет шаблона на машине (CI) или счётчик в него ещё не поставлен — тесты пропускаются. Проверить копию до установки: OBHOD_SHABLON=<путь>."""
import importlib.machinery
import importlib.util
import os
import time

import pytest

SHABLON = os.environ.get('OBHOD_SHABLON') or os.path.expanduser('~/.local/bin/obhod-shablon')
if not os.path.exists(SHABLON):
    pytest.skip('нет obhod-shablon на этой машине', allow_module_level=True)

_ld = importlib.machinery.SourceFileLoader('obhod_shablon_p', SHABLON)
OS = importlib.util.module_from_spec(importlib.util.spec_from_loader('obhod_shablon_p', _ld))
_ld.exec_module(OS)
if not hasattr(OS, 'PACHKA_GOTOVO'):
    pytest.skip('общий счётчик в obhod-shablon ещё не поставлен', allow_module_level=True)

SCHETCHIK = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'scout', 'konveyer', 'pachka_gotovo.py')


@pytest.fixture
def stranica(tmp_path, monkeypatch):
    """Маленькая страница конвейеров: два товара, годен один (по к2)."""
    p = tmp_path / 'index.html'
    stroka = lambda n, v: f'<div class=row data-n="{n}" data-v="{v}"></div>'  # noqa: E731
    p.write_text(f'<section data-k=k1>{stroka("1:100", "brak")}{stroka("1:200", "zhdet_dir")}</section>'
                 f'<section data-k=k2>{stroka("1:100", "ok")}{stroka("1:200", "brak")}</section>', encoding='utf-8')
    monkeypatch.setenv('SCHET_STRANICY', str(p))
    monkeypatch.setattr(OS, 'PACHKA_GOTOVO', SCHETCHIK)
    return p


def test_chislo_iz_stranicy_konvejerov(stranica):
    s = OS.stroki_pachka()
    assert len(s) == 1 and 'годных товаров 1 из 2' in s[0]


def test_net_schetchika_ili_stranicy_ne_vydumyvaet_chislo(stranica, monkeypatch, tmp_path):
    monkeypatch.setenv('SCHET_STRANICY', str(tmp_path / 'net.html'))
    assert 'не посчитана' in OS.stroki_pachka()[0]
    monkeypatch.setattr(OS, 'PACHKA_GOTOVO', str(tmp_path / 'net.py'))
    assert 'не посчитана' in OS.stroki_pachka()[0]


def test_istochniki_pokazyvaet_vozrast_stranicy(stranica):
    t = time.time() - 7 * 60
    os.utime(stranica, (t, t))
    pr = [r for r in OS.istochniki('', {}, time.time()) if r[0].startswith('Пачка 75')][0]
    assert pr[1].endswith('index.html') and 6 < pr[2] < 9
