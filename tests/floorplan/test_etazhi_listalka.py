"""Листалка туров этажей (tools/etazhi/listalka, владелец TG 4244): справа НАШ план ВЕКТОРОМ (SVG, а не снимок-картинка), генератор берёт каталог сборки
параметрами (v8, v10 — одной командой). Синтетика: итоги, набор, SVG, фото листа — во временной папке; сети и браузера нет."""
import importlib.util
import json
import re
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('listalka_stranica', ROOT / 'tools' / 'etazhi' / 'listalka' / 'stranica.py')
S = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(S)  # type: ignore[union-attr]

SVG = '<svg viewBox="0 0 10 8" xmlns="http://www.w3.org/2000/svg"><rect x="1" y="1" width="3" height="2" data-tr-furn="1"/></svg>'


def sbor(tmp: Path, svg_for: set[str]) -> dict:
    itogi, svg, sheets = tmp / 'itogi', tmp / 'svg', tmp / 'sheets'
    for d in (itogi, svg, sheets):
        d.mkdir()
    rows = ['name\tsha256\tbyl\tsource']
    for name in ('e001-aaaa1111', 'e002-bbbb2222', 'e003-cccc3333'):
        Image.new('RGB', (40, 30), (200, 190, 180)).save(sheets / f'{name}.jpg')
        rows.append(f'{name}\tsha\t0\t{sheets / (name + ".jpg")}')
    (tmp / 'nabor.tsv').write_text('\n'.join(rows) + '\n', encoding='utf-8')
    (itogi / 'e001-aaaa1111.json').write_text(json.dumps({'ok': True, 'rooms': 3, 'items': 12, 'mesh': 9, 'box': 3, 'ploskie': 1}), encoding='utf-8')
    (itogi / 'e002-bbbb2222.json').write_text(json.dumps({'ok': True, 'rooms': 2, 'items': 5, 'mesh': 5, 'box': 0}), encoding='utf-8')
    (itogi / 'e003-cccc3333.json').write_text(json.dumps({'ok': False, 'otkaz': 'no_rooms'}), encoding='utf-8')
    for n in svg_for:
        (svg / f'{n}.svg').write_text(SVG, encoding='utf-8')
    return {'itogi': itogi, 'nabor': tmp / 'nabor.tsv', 'svg_dir': svg, 'site': tmp / 'site'}


def rows_of(site: Path) -> list[dict]:
    m = re.search(r'const L=(\[.*?\]);\n', (site / 'index.html').read_text(encoding='utf-8'), re.S)
    assert m
    return json.loads(m.group(1))


def test_plan_vektorom_svg_a_ne_snimok(tmp_path):
    kw = sbor(tmp_path, {'e001-aaaa1111', 'e002-bbbb2222'})
    r = S.build(**kw, metka='v10')
    assert r == {'listov': 3, 'tury': 2, 'vektor': 2, 'mebeli': 17}
    site = kw['site']
    assert (site / 'plan' / 'e001-aaaa1111.svg').read_text(encoding='utf-8') == SVG          # план — тот же SVG, без перерисовки
    assert (site / 'img' / 'e001-aaaa1111-list.jpg').is_file()                                # фото листа — картинка (это и есть снимок листа)
    assert not list((site / 'img').glob('*-plan.jpg'))                                        # снимка плана больше нет
    html = (site / 'index.html').read_text(encoding='utf-8')
    assert '-plan.jpg' not in html and "fetch('plan/'" in html and 'v10:' in html             # страница вставляет SVG, а не <img> плана
    rows = rows_of(site)
    assert [x['plan'] for x in rows if x['ok']] == [True, True] and rows[2]['ok'] is False and 'нет комнат' in rows[2]['why']


def test_нет_svg_у_листа_плана_нет_а_не_картинка(tmp_path):
    kw = sbor(tmp_path, {'e001-aaaa1111'})
    S.build(**kw)
    rows = rows_of(kw['site'])
    assert rows[0]['plan'] is True and rows[1]['ok'] is True and rows[1]['plan'] is False    # e002: тур есть, SVG нет — «плана нет», не растровая подмена
    assert not (kw['site'] / 'plan' / 'e002-bbbb2222.svg').exists()


def test_шаблон_зум_и_перетаскивание_в_рамке():
    t = (ROOT / 'tools' / 'etazhi' / 'listalka' / 'listalka.html').read_text(encoding='utf-8')
    for need in ("addEventListener('wheel'", "addEventListener('pointermove'", 'data-a="full"', 'data-a="in"', "setAttribute('viewBox'", 'pinch'):
        assert need in t, need
    assert '__DATA__' in t and '__STAMP__' in t and '__LEAD__' in t
