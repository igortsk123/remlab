"""Листы и обзоры для глаза: по товару один jpg «фото | модель: перед, 3/4, бок, зад, др. бок, верх» с подписью, плюс обзорные картинки по 7 товаров (T-20261213-k1prov).

Ничего не считает и не меняет: читает паспорта и модели, рисует готовым `tools/assets/sides_sheet.py` с правилами листа `list.rules_for_list` («перед» строго спереди). 0 долл.
Полный лист товара (комната, стыки, «было → стало») — это `list.py`; здесь — быстрый просмотр пачки любого конвейера.

Запуск из корня репозитория, тяжёлое (Chromium) — под heavy-slot:
  tools/ops/heavy-slot.sh listy --prio 1 --min-gb 3 --cores 2 --timeout 900 -- \\
    nice -n 5 ~/venvs/scout/bin/python -m tools.scout.konveyer.list_glaz --spisok spisok.txt --koren <прогон> [--koren <запасной>] --vyhod <папка>
  или без списка — папки товаров прямо аргументами: … list_glaz <прогон>/<магазин>_<хеш> … --vyhod <папка>
`spisok.txt`: строка на товар «магазин:хеш<TAB>название» (название можно не писать); номер листа = место в списке. Товар берётся из первого `--koren`, где есть его паспорт.
`--foto <папка>` — исходные фото `<магазин>_<хеш>-o.*` / `<магазин>_<хеш>.*`; без неё на листе вырезка из паспорта (`rgba.png`).
`--konvejer k2` — конвейер, который дальше не берёт файл, поставленный при браке (как на странице конвейеров). Если playwright не находится: `NODE_PATH=…/node_modules/.pnpm/playwright@*/node_modules`.
Код выхода: 0 — нарисованы все, 1 — кого-то нет (каждый назван строкой «ПРОПУЩЕН»).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import tempfile

from . import list as L
from . import pasport as P

PACHKA = 7          # товаров на один запуск браузера и на одну обзорную картинку: ход виден, отказ не теряет всю пачку
YACHEEK_OBZORA = 4  # в обзоре: фото, перед, 3/4, бок
SHIRINA_OBZORA = 1120
# какой файл паспорта показывать: дальний по конвейеру раньше; `glb` — для моделей кодом, у которых других нет
PORYADOK = (('glb_cvet', 'покрашена по цвету'), ('glb_forma', 'поставлена (форма прошла)'), ('glb_postavlen', 'размер и поворот поставлены, форма не принята'),
            ('glb_syroy', 'СЫРАЯ: не поставлена'), ('glb', 'готовый файл'))


def tovary_iz_spiska(spisok: str, korni: list) -> list:
    """[(номер, название, папка или None)] в порядке списка."""
    out = []
    with open(spisok, encoding='utf-8') as f:
        for stroka in f:
            chasti = stroka.strip().split(None, 1)
            if not chasti or chasti[0].startswith('#'):
                continue
            nomer = chasti[0]
            papka = next((p for p in (os.path.join(k, nomer.replace(':', '_', 1)) for k in korni) if os.path.isfile(os.path.join(p, 'pasport.json'))), None)
            out.append((nomer, chasti[1] if len(chasti) > 1 else '', papka))
    return out


def tovar_iz_papki(papka: str) -> tuple:
    try:
        with open(os.path.join(papka, 'pasport.json'), encoding='utf-8') as f:
            return json.load(f)['nomer'], '', papka
    except (OSError, ValueError, KeyError):
        return os.path.basename(papka.rstrip('/')), '', None


def model(pasport, beret: bool = True) -> tuple:
    """(путь, ключ, слово) модели для листа или (None, None, None)."""
    fayly = pasport.fayly()
    zapas = os.path.join(pasport.papka, 'glb_syroy.glb')          # сырая лежит в папке, даже если шаг её не записал
    for klyuch, slovo in PORYADOK:
        if klyuch == 'glb_postavlen' and not beret:
            continue
        put = fayly.get(klyuch) or (zapas if klyuch == 'glb_syroy' else None)
        if put and os.path.isfile(put):
            return put, klyuch, slovo
    return None, None, None


def foto(papka: str, nomer: str, papka_foto: str | None) -> tuple:
    if papka_foto:
        n = nomer.replace(':', '_', 1)
        naideno = sorted(glob.glob(os.path.join(papka_foto, n + '-o.*'))) or sorted(glob.glob(os.path.join(papka_foto, n + '.*')))
        if naideno:
            return naideno[0], 'исходное'
    vyrezka = os.path.join(papka, 'rgba.png')
    return (vyrezka, 'вырезка') if os.path.isfile(vyrezka) else (None, 'нет')


def izmerit(glb: str) -> list | None:
    """Габарит файла модели, м (Ш, В, Г; ось Y вверх): отрисовщик его не возвращает. Не прочиталось — None («не измерено»), не брак."""
    try:
        import trimesh  # noqa: PLC0415
        lo, hi = trimesh.load(glb, force="scene").bounds
        return [float(v) for v in hi - lo]
    except Exception:  # noqa: BLE001
        return None


def podpisi(nom: int, t: dict, gabarit: list | None) -> list:
    d = t['pasport'].d
    shagi = t['pasport'].zapisi()
    forma, cvet = shagi.get('forma') or {}, shagi.get('cvet') or {}
    raz = (d.get('vhod') or {}).get('razmery') or {}
    mod = 'не измерено' if not gabarit else 'Ш {} × В {} × Г {}'.format(*(round(v * 100) for v in gabarit))
    karta = 'Ш {} × В {} × Г {}'.format(*(f'{raz[k]:g}' if isinstance(raz.get(k), (int, float)) else '—' for k in ('sh', 'v', 'g')))
    imya = f'{t["nazvanie"]} · ' if t['nazvanie'] else ''
    return [f'{nom}. {imya}{t["nomer"]} · модель: {t["slovo"]} ({t["klyuch"]}) · фото: {t["kakoe_foto"]}',
            f'Размер, см — модель: {mod} · карточка: {karta}',
            f'Форма: {forma.get("status", "нет записи")}. {str(forma.get("prichina") or "")[:420]}',
            f'Цвет: {cvet.get("status", "нет записи")}. {str(cvet.get("prichina") or "")[:200]}']


def stroka_obzora(syroy, nom: int, yachejka: int):
    """Из нарисованного ряда — «фото | перед | 3/4 | бок» с номером товара."""
    from PIL import ImageDraw  # noqa: PLC0415
    shirina = min(syroy.width, YACHEEK_OBZORA * yachejka)
    row = syroy.crop((0, 0, shirina, syroy.height)).resize((SHIRINA_OBZORA, round(syroy.height * SHIRINA_OBZORA / shirina)))
    d = ImageDraw.Draw(row)
    d.rectangle([0, 0, 60, 14], fill='yellow')
    d.text((4, 2), str(nom), fill='black')
    return row


def sdelat(tovary: list, vyhod: str, papka_foto: str | None = None, beret: bool = True, svet: str = 'fit', batch=None, rules: dict | None = None) -> dict:
    """tovary — [(номер, название, папка)]. → {listy: [пути], obzory: [пути], propushcheny: [(место, номер, причина)]}. `batch` и `rules` — подмена для тестов."""
    from PIL import Image  # noqa: PLC0415
    import sides_sheet as SS  # noqa: PLC0415 — путь к tools/assets добавляет list.py
    batch = batch or SS.batch
    sh = L.rules_for_list(SS.load_rules(rules))
    res = {'listy': [], 'obzory': [], 'propushcheny': []}
    gotovy = []
    for nom, (nomer, nazvanie, papka) in enumerate(tovary, 1):
        if not papka:
            res['propushcheny'].append((nom, nomer, 'нет паспорта'))
            continue
        try:
            pasport = P.Pasport.otkryt(papka, nomer)
        except (OSError, ValueError, KeyError) as e:             # KontraktError — тоже ValueError
            res['propushcheny'].append((nom, nomer, f'паспорт не читается: {str(e)[:120]}'))
            continue
        glb, klyuch, slovo = model(pasport, beret)
        if not glb:
            res['propushcheny'].append((nom, nomer, 'модели нет'))
            continue
        put_foto, kakoe = foto(papka, nomer, papka_foto)
        gotovy.append({'id': f'{nom:02d}', 'nom': nom, 'nomer': nomer, 'nazvanie': nazvanie, 'pasport': pasport, 'glb': glb, 'klyuch': klyuch,
                       'slovo': slovo, 'foto': put_foto, 'kakoe_foto': kakoe})
    os.makedirs(vyhod, exist_ok=True)
    stroki = []
    with tempfile.TemporaryDirectory(prefix='list-glaz-') as tmp:
        for i in range(0, len(gotovy), PACHKA):
            pachka = gotovy[i:i + PACHKA]
            otvet = batch([{'id': t['id'], 'glb': t['glb'], 'photo': t['foto'], 'az': 0.0} for t in pachka], tmp, rules=sh, light=svet)
            for t in pachka:
                png = os.path.join(tmp, t['id'] + '.png')
                rep = otvet.get(t['id']) or {}
                if not rep.get('ok') or not os.path.isfile(png):
                    res['propushcheny'].append((t['nom'], t['nomer'], f'не нарисован: {rep.get("notes")}'))
                    continue
                img = Image.open(png).convert('RGB')
                stroki.append(stroka_obzora(img, t['nom'], sh['size']))
                for tekst in reversed(podpisi(t['nom'], t, rep.get('gabarit') or izmerit(t['glb']))):
                    img = L.podpisat(img, tekst, sh['font'])
                dst = os.path.join(vyhod, f'{t["id"]}-{t["nomer"].replace(":", "_", 1)}.jpg')
                img.save(dst, 'JPEG', quality=L.JPEG_Q)
                res['listy'].append(dst)
                print(dst, flush=True)
    for k in range(0, len(stroki), PACHKA):
        chast = stroki[k:k + PACHKA]
        obzor = Image.new('RGB', (SHIRINA_OBZORA, sum(r.height for r in chast)), 'white')
        y = 0
        for r in chast:
            obzor.paste(r, (0, y))
            y += r.height
        res['obzory'].append(os.path.join(vyhod, f'obzor-{k // PACHKA + 1}.jpg'))
        obzor.save(res['obzory'][-1], 'JPEG', quality=85)
    res['propushcheny'].sort()
    return res


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('papki', nargs='*', help='папки товаров (вместо --spisok)')
    ap.add_argument('--spisok')
    ap.add_argument('--koren', action='append', default=[], help='папка прогона; можно несколько, берётся первая с паспортом')
    ap.add_argument('--foto')
    ap.add_argument('--vyhod', required=True)
    ap.add_argument('--konvejer', default='k1')
    ap.add_argument('--svet', choices=('fit', 'site'), default='fit', help='fit — ровный свет по форме и цвету, site — как видит покупатель')
    a = ap.parse_args(argv)
    if bool(a.spisok) == bool(a.papki) or (a.spisok and not a.koren):
        ap.error('нужно одно из двух: --spisok вместе с --koren ИЛИ папки товаров аргументами')
    tovary = tovary_iz_spiska(a.spisok, a.koren) if a.spisok else [tovar_iz_papki(p) for p in a.papki]
    beret = True
    if a.konvejer != 'k1':
        from . import stranica_konvejerov as S  # noqa: PLC0415 — то же правило, что у страницы
        beret = S.beret_postavlennuyu(a.konvejer)
    res = sdelat(tovary, a.vyhod, a.foto, beret, a.svet)
    for nom, nomer, pochemu in res['propushcheny']:
        print(f'ПРОПУЩЕН {nom}. {nomer}: {pochemu}', flush=True)
    print(f'нарисовано {len(res["listy"])} из {len(tovary)}; обзоров {len(res["obzory"])}')
    return 0 if len(res['listy']) == len(tovary) else 1


if __name__ == '__main__':
    sys.exit(main())
