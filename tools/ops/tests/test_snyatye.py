"""Снятые правила /try не возвращаются тихо (T-20261130-r2-uchet-pravil-try; совет 122 § 2): учёт — `tools/scout/rules/snyatye.json`.
Один тест на все снятые правила: ни ключа в файле правил, ни функции, ни слова, ни текста справки, ни файла снятого правила.
−контроль: тот же поиск на копии с подложенным следом — красный (поиск не пустой). Заменил test_p11t_tolshchina.py (убран git rm; П11т — строка в snyatye.json).
Синтетика, $0, без сети; временное — tmp_path. Запуск: `python -m pytest tools/ops/tests/test_snyatye.py -q -p no:cacheprovider`."""
from __future__ import annotations

import ast
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SNYATYE = ROOT / 'tools' / 'scout' / 'rules' / 'snyatye.json'


def _keys(x) -> set:
    """Все ключи JSON на любой глубине."""
    out = set()
    if isinstance(x, dict):
        for k, v in x.items():
            out.add(k)
            out |= _keys(v)
    elif isinstance(x, list):
        for v in x:
            out |= _keys(v)
    return out


def sledy(root: Path, p: dict) -> list:
    """→ [след снятого правила p в дереве root]; пусто — следов нет."""
    out = []
    for x in p.get('klyuchi') or []:
        f = root / x['fajl']
        if not f.exists():
            out.append('нет файла правил %s (проверка ключа ослепла)' % x['fajl'])
            continue
        txt = f.read_text(encoding='utf-8')
        if x['klyuch'] in _keys(json.loads(txt)) or x['klyuch'].lower() in txt.lower():
            out.append('ключ %s в %s' % (x['klyuch'], x['fajl']))
    for x in p.get('funkcii') or []:
        f = root / x['fajl']
        if not f.exists():
            out.append('нет файла %s (проверка функций ослепла)' % x['fajl'])
            continue
        defs = {n.name for n in ast.walk(ast.parse(f.read_text(encoding='utf-8')))
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
        out += ['функция %s в %s' % (nm, x['fajl']) for nm in x['imena'] if nm in defs]
    for x in p.get('slova') or []:
        f = root / x['fajl']
        txt = f.read_text(encoding='utf-8').lower() if f.exists() else ''
        out += ['слово «%s» в %s' % (w, x['fajl']) for w in x['slova'] if w.lower() in txt]
    for x in p.get('spravka') or []:
        f = root / x['fajl']
        txt = f.read_text(encoding='utf-8') if f.exists() else ''
        out += ['текст справки «%s» в %s' % (t, x['fajl']) for t in x['tekst'] if t in txt]
    out += ['файл %s снова есть' % f for f in p.get('fajly_net') or [] if (root / f).exists()]
    return out


def _pravila() -> list:
    return json.loads(SNYATYE.read_text(encoding='utf-8'))['pravila']


def test_uchet_ne_pustoj_i_polya_na_meste():
    pr = _pravila()
    assert pr, 'snyatye.json пуст — тест ничего не проверяет'
    for p in pr:
        assert p.get('id') and p.get('snyato') and p.get('pochemu'), p
        assert any(p.get(k) for k in ('klyuchi', 'funkcii', 'slova', 'spravka', 'fajly_net')), 'у %s нет ни одного следа для проверки' % p['id']


@pytest.mark.parametrize('p', _pravila(), ids=lambda p: p['id'])
def test_snyatoe_pravilo_bez_sledov(p):
    assert sledy(ROOT, p) == [], 'снятое правило %s вернулось: %s' % (p['id'], sledy(ROOT, p))


def _kopiya(tmp: Path, p: dict) -> Path:
    """Копия только тех файлов, что упомянуты у правила."""
    files = {x['fajl'] for k in ('klyuchi', 'funkcii', 'slova', 'spravka') for x in p.get(k) or []}
    for rel in files:
        (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp / rel)
    return tmp


@pytest.mark.parametrize('p', _pravila(), ids=lambda p: p['id'])
def test_minus_kontrol_podlozhennyj_sled_lovitsya(tmp_path, p):
    """Каждый вид следа подкладываем по одному — поиск обязан его увидеть (иначе «следов нет» ничего не стоит)."""
    root = _kopiya(tmp_path, p)
    assert sledy(root, p) == []
    vidy = 0
    for x in p.get('klyuchi') or []:
        f = root / x['fajl']
        orig = f.read_text(encoding='utf-8')
        d = json.loads(orig)
        d[x['klyuch']] = {'enabled': True}
        f.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        assert any(x['klyuch'] in s for s in sledy(root, p))
        f.write_text(orig, encoding='utf-8')
        vidy += 1
    for x in p.get('funkcii') or []:
        f = root / x['fajl']
        orig = f.read_text(encoding='utf-8')
        f.write_text(orig + '\n\ndef %s():\n    return None\n' % x['imena'][0], encoding='utf-8')
        assert any('функция ' + x['imena'][0] in s for s in sledy(root, p))
        f.write_text(orig, encoding='utf-8')
        vidy += 1
    for x in p.get('slova') or []:
        f = root / x['fajl']
        orig = f.read_text(encoding='utf-8')
        f.write_text(orig + '\n# %s\n' % x['slova'][-1].upper(), encoding='utf-8')
        assert any(x['slova'][-1] in s for s in sledy(root, p))
        f.write_text(orig, encoding='utf-8')
        vidy += 1
    for x in p.get('spravka') or []:
        f = root / x['fajl']
        orig = f.read_text(encoding='utf-8')
        f.write_text(orig + '\nSPRAVKA = %r\n' % x['tekst'][0], encoding='utf-8')
        assert any('справки' in s for s in sledy(root, p))
        f.write_text(orig, encoding='utf-8')
        vidy += 1
    for rel in p.get('fajly_net') or []:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text('# подложено\n', encoding='utf-8')
        assert any(rel in s for s in sledy(root, p))
        vidy += 1
    assert vidy > 0
