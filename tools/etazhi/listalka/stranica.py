#!/usr/bin/env python3
"""Листалка туров этажей «лист за листом» (владелец TG 3910/4244): слева фото листа, справа НАШ план с мебелью — ВЕКТОРОМ (SVG вставлен в страницу, чёткий при
зуме), стрелки/свайп/← →, номер листа в адресе (#e015). Один генератор на любую сборку (v8, v10, …): каталог сборки — параметрами.

  python3 tools/etazhi/listalka/stranica.py --itogi <build/itogi> --nabor <nabor.tsv> --svg <папка SVG> --site <папка страницы> [--zhurnal <zhurnal.tsv>] [--metka v10]

  --itogi    папка `<лист>.json` итогов сборки (поля ok, rooms, items, mesh, box, ploskie; у отказа — otkaz)
  --nabor    nabor.tsv: заголовок, затем `лист<TAB>sha<TAB>…<TAB>путь к фото листа` (имя — первое поле, путь — последнее)
  --svg      папка `<лист>.svg` — планы тура, снятые `svgplan.mjs` с живых страниц туров (нет файла — у листа «плана нет», не картинка)
  --site     куда писать: index.html, img/<лист>-list.jpg, plan/<лист>.svg; туры `t/` кладёт сборка (страница только ссылается на `t/?p=<лист>`)
  --zhurnal  zhurnal.tsv чтения (причина, если тура нет); без него — по otkaz из итога
  --metka    подпись сборки в шапке (необязательно)
Выкладка на сайт — `tools/publish-test-dir.sh <имя> <site>` по слову директора; генератор ничего не выкладывает.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import time
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent


def sheet_jpg(src: Path, dst: Path, side: int = 1400) -> bool:
    if not src.is_file():
        return False
    if dst.is_file() and dst.stat().st_mtime >= src.stat().st_mtime:
        return True
    im = Image.open(src).convert('RGB')
    im.thumbnail((side, side))
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, quality=82, optimize=True)
    return True


def why_no_tour(name: str, itog: dict | None, zhurnal: Path | None) -> str:
    if itog and itog.get('otkaz'):
        s = str(itog['otkaz'])
        return 'тур не собрался: ' + ('нет комнат в ответе' if 'no_rooms' in s else s[:160])
    lines = []
    if zhurnal and zhurnal.is_file():
        lines = [x for x in zhurnal.read_text(encoding='utf-8').splitlines() if x.split('\t')[1:2] == [name]]
    if lines and 'read_timeout' in lines[-1]:
        return 'не прочитано — чтение не уложилось, листу ставится повтор'
    if lines:
        return 'нейросеть не дала план: ' + ' · '.join(lines[-1].split('\t')[1:])[:160]
    return 'не прочитано — лист ещё в очереди'


def build(itogi: Path, nabor: Path, svg_dir: Path, site: Path, zhurnal: Path | None = None, metka: str = '') -> dict:
    rows_in = [x.split('\t') for x in nabor.read_text(encoding='utf-8').splitlines()[1:] if x.strip()]
    (site / 'plan').mkdir(parents=True, exist_ok=True)
    rows, tury, vsego, modeli, korobki, kovry, vektor = [], 0, 0, 0, 0, 0, 0
    for f in sorted(rows_in, key=lambda r: r[0]):
        name, src = f[0], f[-1]
        p = itogi / f'{name}.json'
        x = json.loads(p.read_text(encoding='utf-8')) if p.is_file() else None
        row = {'n': name.split('-')[0], 'name': name, 'ok': False}
        sheet_jpg(Path(src), site / 'img' / f'{name}-list.jpg')
        if x and x.get('ok'):
            tury += 1
            vsego, modeli, korobki = vsego + x['items'], modeli + x['mesh'], korobki + x['box']
            kv = x.get('ploskie') or 0
            kovry += kv
            sv = svg_dir / f'{name}.svg'
            if sv.is_file():
                shutil.copyfile(sv, site / 'plan' / sv.name)
                vektor += 1
            row.update(ok=True, rooms=x['rooms'], items=x['items'], mesh=x['mesh'], box=x['box'], kovry=kv, plan=sv.is_file())
        else:
            row['why'] = why_no_tour(name, x, zhurnal)
        rows.append(row)
    stamp = subprocess.run(['date', '+%d.%m %H:%M'], capture_output=True, text=True, env={'TZ': 'Europe/London'}).stdout.strip() or time.strftime('%d.%m %H:%M')
    lead = f'{metka + ": " if metka else ""}туров {tury} из {len(rows)} · мебели {vsego}: моделей {modeli}, коробок {korobki}, ковров с фото {kovry} · планов-векторов {vektor}.'
    page = (HERE / 'listalka.html').read_text(encoding='utf-8').replace('__DATA__', json.dumps(rows, ensure_ascii=False)) \
        .replace('__STAMP__', stamp).replace('__LEAD__', lead)
    (site / 'index.html').write_text(page, encoding='utf-8')
    return {'listov': len(rows), 'tury': tury, 'vektor': vektor, 'mebeli': vsego}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--itogi', required=True)
    ap.add_argument('--nabor', required=True)
    ap.add_argument('--svg', required=True)
    ap.add_argument('--site', required=True)
    ap.add_argument('--zhurnal')
    ap.add_argument('--metka', default='')
    a = ap.parse_args()
    r = build(Path(a.itogi), Path(a.nabor), Path(a.svg), Path(a.site), Path(a.zhurnal) if a.zhurnal else None, a.metka)
    print('листов', r['listov'], 'туров', r['tury'], 'векторных планов', r['vektor'], 'мебели', r['mebeli'])


if __name__ == '__main__':
    main()
