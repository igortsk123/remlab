"""Шаг конвейера «зеркало кодом»: список номеров товаров → GLB зеркала + журнал на каждый товар (готов / отказ с причиной / ошибка).

Конвейер 75 зовёт ОДНУ команду по типу «зеркало» (рамка и стекло строятся кодом `mirror_plane.py`, нейросеть не участвует; платного нет, свои ядра):

    python tools/scout/mirror_step.py --out <папка> <sku> [<sku> …]
    python tools/scout/mirror_step.py --out <папка> --list номера.txt        (по номеру на строку; # — комментарий)
    python tools/scout/mirror_step.py --selftest                            (без БД и сети)

Номер — `<магазин>:<внешний id>` (`112923:12504151862916647424`); подчёркивание вместо двоеточия тоже принимается (`112923_1250…`).
Данные берутся из каталога: имя/роль/параметры — `products`, вырезка — `product_photo_current.source_sha` → `<кэш вырезок>/<sha>.png`
(кэш по умолчанию `~/scout-scenes/cutouts`, или `--cutouts`), принятая оценщиком (`photo_assessment.verdict = ok`).

В `<папка>` на КАЖДЫЙ номер: `<магазин>_<id>-mirror.json` — журнал товара — и, если статус «готов», `<магазин>_<id>-mirror.glb` (≤ 5 МБ, метры, лицом к +Z);
сводка — `mirror-journal.json` (список журналов) и строка на товар в stdout: `номер ⇥ статус ⇥ путь к GLB или причина`.
Статусы: `готов`; `отказ` — зеркало не выдаём, причины в `причина` (нет отверстия рамы, мало стекла, пропорция карточки спорит с фото, «ступенька» на контуре,
контур не повторяет фото, роль не «зеркало», фото не принято оценщиком); `ошибка` — нет карточки/вырезки/габаритов или сбой (товар обработать нельзя).
Код возврата: 0 — все номера разобраны (готов/отказ), 3 — есть «ошибка». Ничего не удаляет: повторный запуск перезаписывает только свои файлы этой папки."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mirror_plane as MP  # noqa: E402

ROLE = 'зеркало'
CUTOUT_CACHE = os.path.expanduser(os.environ.get('CUTOUT_CACHE', '~/scout-scenes/cutouts'))


def norm_sku(s: str) -> str:
    """`112923_1250…` → `112923:1250…` (внешний id товара не содержит `:`; магазин — до первого разделителя)."""
    s = s.strip()
    return s if ':' in s else s.replace('_', ':', 1)


def file_stem(sku: str) -> str:
    return sku.replace(':', '_')


def load_cards(skus: list[str]) -> dict[str, dict]:
    """Карточки из каталога: {sku: {role, name, params, sha, verdict}}; нет товара — ключа нет."""
    from mesh_queue import db, q
    out = {}
    for sku in skus:
        m, e = sku.split(':', 1)
        r = db(f"select p.name, coalesce(p.cat_role,''), coalesce(p.params::text,'{{}}') from products p where p.shop_mid={q(m)} and p.external_id={q(e)}")
        if not r:
            continue
        params = json.loads(r[0][2]) if r[0][2].startswith('{') else {}
        sha = (db(f"select source_sha from product_photo_current where sku={q(sku)}") or [['']])[0][0]
        verdict = (db(f"select verdict from photo_assessment where source_sha={q(sha)}") or [['']])[0][0] if sha else ''
        out[sku] = {'role': r[0][1], 'name': r[0][0], 'params': params, 'sha': sha, 'verdict': verdict}
    return out


def one(sku: str, card: dict | None, out_dir: str, cutouts: str) -> dict:
    """Один товар → журнал. Все отказы и ошибки — в журнале с причиной, исключение наружу не выходит."""
    j = {'sku': sku}
    try:
        if not card:
            return {**j, 'статус': 'ошибка', 'причина': ['товара нет в каталоге']}
        j['name'] = card.get('name')
        if (card.get('role') or '').strip() != ROLE:
            return {**j, 'статус': 'отказ', 'причина': [f'роль «{card.get("role") or ""}», не «{ROLE}» — этот шаг только для зеркал']}
        if card.get('verdict') != 'ok':
            return {**j, 'статус': 'отказ', 'причина': [f'фото не принято оценщиком (verdict «{card.get("verdict") or "нет оценки"}») — вырезке верить нельзя']}
        photo = os.path.join(cutouts, f'{card.get("sha")}.png') if card.get('sha') else ''
        if not photo or not os.path.exists(photo):
            return {**j, 'статус': 'ошибка', 'причина': [f'нет вырезки {photo or "(у товара нет текущего фото)"}']}
        dims = MP.parse_card_dims(card.get('params') or {}, card.get('name') or '')
        if not dims:
            return {**j, 'статус': 'ошибка', 'причина': ['в карточке нет габаритов (ширина/высота)']}
        dims = (dims[0], dims[1], MP.sane_depth(*dims))
        os.makedirs(out_dir, exist_ok=True)
        glb = os.path.join(out_dir, file_stem(sku) + '-mirror.glb')
        p = card.get('params') or {}
        metal = 'метал' in str(p.get('Материал рамы', '') + p.get('Материал', '')).lower()
        r = MP.build(photo, glb, *dims, metal=metal, strict=True, colors=MP.card_color_text(p, card.get('name') or ''))
        r.update(j)
        if r['статус'] == 'готов':
            r['glb'] = glb
        return r
    except Exception as e:                                    # один сбой не должен ронять пачку
        return {**j, 'статус': 'ошибка', 'причина': [f'{type(e).__name__}: {str(e)[:300]}']}


def run(skus: list[str], out_dir: str, cutouts: str | None = None, loader=None) -> list[dict]:
    skus = [norm_sku(s) for s in skus if s.strip() and not s.strip().startswith('#')]
    skus = list(dict.fromkeys(skus))                          # без повторов, порядок сохранён
    cutouts = cutouts or CUTOUT_CACHE
    cards = (loader or load_cards)(skus)
    os.makedirs(out_dir, exist_ok=True)
    res = []
    for sku in skus:
        j = one(sku, cards.get(sku), out_dir, cutouts)
        glb = os.path.join(out_dir, file_stem(sku) + '-mirror.glb')
        if j['статус'] != 'готов' and os.path.exists(glb):        # прежний GLB этого товара рядом с отказом выглядел бы годным — убираем с имени, не удаляя
            n, old = 0, glb + '.old'
            while os.path.exists(old):
                n += 1
                old = f'{glb}.old{n}'
            os.replace(glb, old)
            j['прежний_glb'] = old
        with open(os.path.join(out_dir, file_stem(sku) + '-mirror.json'), 'w', encoding='utf-8') as f:
            json.dump(j, f, ensure_ascii=False, indent=1)
        res.append(j)
    journal = []                                                   # сводка — из журналов товаров папки, а не только этого запуска (иначе прежние пропадают)
    for name in sorted(os.listdir(out_dir)):
        if name.endswith('-mirror.json'):
            with open(os.path.join(out_dir, name), encoding='utf-8') as f:
                journal.append(json.load(f))
    with open(os.path.join(out_dir, 'mirror-journal.json'), 'w', encoding='utf-8') as f:
        json.dump(journal, f, ensure_ascii=False, indent=1)
    return res


def selftest() -> bool:
    import remlab_tmp  # временное селфтеста — на диске, не в /tmp (T-20261107-13)
    remlab_tmp.use('mirror_step-selftest')
    import tempfile
    import cv2
    import numpy as np
    from PIL import Image
    ok = []

    def check(n, c):
        ok.append(bool(c))
        print(('ok   ' if c else 'FAIL ') + n)

    with tempfile.TemporaryDirectory() as td:
        cut = os.path.join(td, 'cut')
        os.makedirs(cut)

        def png(name, hole=True):
            im = np.zeros((600, 400, 4), np.uint8)
            cv2.rectangle(im, (2, 2), (397, 597), (70, 40, 20, 255), -1)
            if hole:
                cv2.rectangle(im, (30, 30), (369, 569), (225, 230, 235, 255), -1)
            Image.fromarray(im).save(os.path.join(cut, name + '.png'))
        png('shaA')
        png('shaB', hole=False)
        png('shaC')
        card = lambda role, sha, verdict='ok', params=None, name='Зеркало настенное Тест 50x75': {'role': role, 'name': name, 'params': params if params is not None else {}, 'sha': sha, 'verdict': verdict}   # noqa: E731
        cards = {'1:good': card('зеркало', 'shaA'), '1:nohole': card('зеркало', 'shaB'), '1:rug': card('ковёр', 'shaA'), '1:badphoto': card('зеркало', 'shaC', verdict='bad'),
                 '1:nocut': card('зеркало', 'shaZ'), '1:nodims': card('зеркало', 'shaA', name='Зеркало Тест')}
        out = os.path.join(td, 'out')
        res = run(['1:good', '1_nohole', '1:rug', '1:badphoto', '1:nocut', '1:nodims', '1:ghost', '1:good', '# комментарий'], out, cut, loader=lambda s: cards)
        by = {r['sku']: r for r in res}
        check(f'7 номеров, повтор и комментарий не считаются ({len(res)})', len(res) == 7 and set(by) == {'1:good', '1:nohole', '1:rug', '1:badphoto', '1:nocut', '1:nodims', '1:ghost'})
        g = by['1:good']
        check(f'годный товар → готов, GLB есть и ≤ 5 МБ ({g["статус"]}, {g.get("МБ")} МБ)', g['статус'] == 'готов' and os.path.exists(g['glb']) and g['МБ'] <= 5)
        check('журнал на каждый товар и сводка — файлы', all(os.path.exists(os.path.join(out, f'{s.replace(":", "_")}-mirror.json')) for s in by) and os.path.exists(os.path.join(out, 'mirror-journal.json')))
        check('− контроль: рама без отверстия → отказ с причиной, GLB нет', by['1:nohole']['статус'] == 'отказ' and any('отверстие' in x for x in by['1:nohole']['причина'])
              and not os.path.exists(os.path.join(out, '1_nohole-mirror.glb')))
        check('− контроль: роль «ковёр» → отказ «не зеркало», GLB нет', by['1:rug']['статус'] == 'отказ' and not os.path.exists(os.path.join(out, '1_rug-mirror.glb')))
        check('− контроль: фото не принято оценщиком → отказ', by['1:badphoto']['статус'] == 'отказ' and 'оценщиком' in by['1:badphoto']['причина'][0])
        check('нет вырезки / габаритов / товара → «ошибка» с причиной', all(by[k]['статус'] == 'ошибка' and by[k]['причина'] for k in ('1:nocut', '1:nodims', '1:ghost')))
        check('номер с подчёркиванием принят как с двоеточием', norm_sku('112923_125') == '112923:125' and norm_sku('112923:125') == '112923:125')
        # повторный запуск в ту же папку: товар был «готов», теперь отказ → прежний GLB переименован в .old (не удалён), журнал — отказ
        cards2 = dict(cards)
        cards2['1:good'] = card('зеркало', 'shaB')                  # фото сменилось на раму без отверстия
        glb_good = os.path.join(out, '1_good-mirror.glb')
        had = os.path.exists(glb_good)
        res2 = run(['1:good'], out, cut, loader=lambda s: cards2)
        check(f'повтор: «готов» → «отказ»: -mirror.glb убран, лежит .old ({had}; {os.path.exists(glb_good)}; {os.path.exists(glb_good + ".old")})',
              had and res2[0]['статус'] == 'отказ' and not os.path.exists(glb_good) and os.path.exists(glb_good + '.old') and res2[0].get('прежний_glb') == glb_good + '.old')
        out_b = os.path.join(td, 'out_b')
        run(['1:good'], out_b, cut, loader=lambda s: cards)
        rb = run(['1:good'], out_b, cut, loader=lambda s: cards)
        check('− контроль: повтор готового (фото прежнее) → GLB на месте, .old не плодится', rb[0]['статус'] == 'готов' and os.path.exists(os.path.join(out_b, '1_good-mirror.glb')) and not os.path.exists(os.path.join(out_b, '1_good-mirror.glb.old')))
        # сводка: запуск на один товар не стирает прежних
        journal = json.load(open(os.path.join(out, 'mirror-journal.json'), encoding='utf-8'))
        check(f'сводка собрана из журналов папки: после запуска на один номер остались все 7 ({len(journal)})', len(journal) == 7 and {x['sku'] for x in journal} == set(by))
        check('сводка: «1:good» — свежий статус (отказ), не прежний', next(x for x in journal if x['sku'] == '1:good')['статус'] == 'отказ')
    print('ИТОГ', sum(ok), 'из', len(ok))
    return all(ok)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('skus', nargs='*', help='номера товаров <магазин>:<id>')
    ap.add_argument('--list', help='файл с номерами, по одному на строку')
    ap.add_argument('--out', help='папка результата (GLB и журналы)')
    ap.add_argument('--cutouts', help=f'кэш вырезок (по умолчанию {CUTOUT_CACHE})')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        return 0 if selftest() else 1
    skus = list(a.skus)
    if a.list:
        skus += open(a.list, encoding='utf-8').read().split('\n')
    if not a.out or not [s for s in skus if s.strip() and not s.strip().startswith('#')]:
        ap.error('нужны --out и хотя бы один номер')
    res = run(skus, a.out, a.cutouts)
    for r in res:
        print(f'{r["sku"]}\t{r["статус"]}\t{r.get("glb") or "; ".join(r.get("причина") or [])}')
    n = {s: sum(r['статус'] == s for r in res) for s in ('готов', 'отказ', 'ошибка')}
    print(f'итого {len(res)}: готов {n["готов"]}, отказ {n["отказ"]}, ошибка {n["ошибка"]}', file=sys.stderr)
    return 3 if n['ошибка'] else 0


if __name__ == '__main__':
    sys.exit(main())
