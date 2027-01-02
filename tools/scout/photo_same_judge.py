#!/usr/bin/env python3
"""photo_same_judge — «фото магазина сменилось, а товар тот же вид?» для готовности мешей (Z4615; признаки и пороги — Z4604).

ЗАЧЕМ. Хеш фото в ключе ревизии модели перестаёт совпадать, когда магазин подменил картинку под тем же адресом (тень, пере-съёмка, другой хост): модель годна, но
`mesh_ready.ready_sql` и `mesh_bind.enforce_ready_invariant` считают её «по старому фото» (554 товара, Z4604). Здесь — бесплатная проверка «тот же вид?» по двум картинкам
и вердикт на ПАРУ хешей; читает вердикты `mesh_ready.photo_match_sql` (таблица `photo_same_verdict`, db/init/107), ТОЛЬКО при включённом рубильнике
`rules/mesh-ready.json:photo_same_verdict.on` (ВЫКЛ). Пороги — в том же файле правил, не в коде.

ПРИЗНАКИ (как в Z4604, на кадре 128×96 «вписать на белое»): `de` — ΔE (Lab) среднего цвета предмета (не белое, крупные связные области); `ncc` — корреляция серого;
`iou` — пересечение силуэтов (по рамке предмета), `aspekt` — отношение сторон рамок (меньшее/большее). ВЕРДИКТ: same — (осторожно) de < de_same_max И ncc ≥ ncc_min, либо (обычно)
de < de_obychno_max, и в обоих режимах iou ≥ iou_same_min И aspekt ≥ aspekt_same_min;
colour — de ≥ de_colour_min И iou ≥ iou_colour_min (форма та же, цвет не тот: «нужна перекраска», модель НЕ годна); other — iou < iou_other_max (другой товар, НЕ годна);
иначе вердикта нет — ждёт глаза человека (пары не пишем). Бесплатно надёжно ловится «цвет не изменился»; «другой фасад при том же цвете» и локальную смену цвета
(сиденье стула) — нет (Z4604 § 4): поэтому включение — только после показа владельцу.

  python tools/scout/photo_same_judge.py --selftest                        # без сети и базы
  python tools/scout/photo_same_judge.py --pary СПИСОК.tsv СТАРЫЕ/ НОВЫЕ/  # таблица вердиктов по парам файлов (sku, old_sha16, new_sha; файлы <sku с _>.png|.jpg)
  … --sql                                                                  # + ТЕКСТ insert для psql (этот скрипт в базу НЕ пишет; человек-вердикт не перезаписывается)
"""
from __future__ import annotations

import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'rules', 'mesh-ready.json')
W, H = 128, 96
DEFAULT = {'rezhim': 'ostorozhno', 'de_same_max': 5.0, 'ncc_min': 0.9, 'de_obychno_max': 12.0, 'de_colour_min': 12.0,
           'iou_same_min': 0.8, 'aspekt_same_min': 0.85, 'iou_colour_min': 0.85, 'iou_other_max': 0.7}


def porogi(rules: dict | None = None) -> dict:
    """Пороги из `mesh-ready.json:photo_same_verdict` (не число/нет поля — умолчание из этого файла)."""
    if rules is None:
        try:
            rules = json.load(open(RULES, encoding='utf-8'))
        except (OSError, ValueError):
            rules = {}
    blok = (rules.get('photo_same_verdict') if 'photo_same_verdict' in rules else rules) or {}
    out = dict(DEFAULT)
    for k, v in DEFAULT.items():
        x = blok.get(k)
        if isinstance(v, str):
            if x in ('ostorozhno', 'obychno'):
                out[k] = x
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            out[k] = float(x)
    return out


def verdikt(pr: dict, por: dict | None = None) -> tuple[str | None, str]:
    """Признаки {'de','ncc','iou'} (de None — на фото нет предмета) → (вердикт same|colour|other|None, причина словами)."""
    p = por or porogi()
    de, ncc, iou = pr.get('de'), pr.get('ncc'), pr.get('iou')
    if de is None or ncc is None or iou is None:
        return None, 'на одном из фото не нашли предмет — ждёт глаза'
    asp = pr.get('aspekt')
    if iou >= p['iou_same_min'] and asp is not None and asp >= p['aspekt_same_min']:   # нет отношения сторон — как «не то же» (закрыто)
        if p['rezhim'] == 'obychno':
            if de < p['de_obychno_max']:
                return 'same', f'цвет предмета тот же (ΔE {de:.1f} < {p["de_obychno_max"]:g}), силуэт {iou:.2f}'
        elif de < p['de_same_max'] and ncc >= p['ncc_min']:
            return 'same', f'цвет тот же (ΔE {de:.1f} < {p["de_same_max"]:g}), корреляция {ncc:.2f} ≥ {p["ncc_min"]:g}, силуэт {iou:.2f}'
    if iou < p['iou_other_max']:
        return 'other', f'силуэт не совпал ({iou:.2f} < {p["iou_other_max"]:g}) — другой товар'
    if de >= p['de_colour_min'] and iou >= p['iou_colour_min']:
        return 'colour', f'форма та же (силуэт {iou:.2f}), цвет другой (ΔE {de:.1f}) — нужна перекраска'
    return None, f'пограничное (ΔE {de:.1f}, корреляция {ncc:.2f}, силуэт {iou:.2f}) — ждёт глаза'


# ------------------------------------------------------------------------------------------------------------------------------------ признаки по двум картинкам
def _rgb(im):
    from PIL import Image
    if im.mode in ('RGBA', 'LA', 'P'):
        im = im.convert('RGBA')
        bg = Image.new('RGBA', im.size, (255, 255, 255, 255))
        bg.alpha_composite(im)
        im = bg
    return im.convert('RGB')


def _vpisat(im):
    from PIL import Image
    s = min(W / im.width, H / im.height)
    r = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
    c = Image.new('RGB', (W, H), (255, 255, 255))
    c.paste(r, ((W - r.width) // 2, (H - r.height) // 2))
    return c


def _maska(rgb):
    import cv2
    import numpy as np
    m = ((255 - rgb.astype(np.int16)).max(axis=2) > 18).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    if n <= 1:
        return m.astype(bool)
    keep = np.zeros_like(m, dtype=bool)
    for i in range(1, n):
        if st[i, cv2.CC_STAT_AREA] >= 0.02 * m.sum():
            keep |= lab == i
    return keep


def _silu(m):
    """Силуэт, вписанный в рамку предмета 64×64, и отношение сторон рамки (ширина/высота; 0 — предмета нет)."""
    import cv2
    import numpy as np
    ys, xs = np.where(m)
    if len(ys) == 0:
        return np.zeros((64, 64), bool), 0.0
    c = m[ys.min():ys.max() + 1, xs.min():xs.max() + 1].astype(np.uint8) * 255
    return cv2.resize(c, (64, 64), interpolation=cv2.INTER_AREA) > 127, c.shape[1] / c.shape[0]


def _ncc(a, b):
    import numpy as np
    a = a.astype(np.float32).flatten()
    b = b.astype(np.float32).flatten()
    a -= a.mean()
    b -= b.mean()
    den = np.linalg.norm(a) * np.linalg.norm(b)
    return float(a @ b / den) if den > 1e-6 else 0.0


def priznaki(staroe, novoe) -> dict:
    """Две картинки PIL (старое — по которому сделана модель, новое — текущее) → {'de','ncc','iou'}; de = None, если предмета на фото нет."""
    import cv2
    import numpy as np
    a = np.array(_vpisat(_rgb(staroe)))
    b = np.array(_vpisat(_rgb(novoe)))
    ga, gb = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY), cv2.cvtColor(b, cv2.COLOR_RGB2GRAY)
    ma, mb = _maska(a), _maska(b)
    (sa, aa), (sb, ab) = _silu(ma), _silu(mb)
    iou = float((sa & sb).sum() / max((sa | sb).sum(), 1))
    aspekt = round(min(aa, ab) / max(aa, ab), 3) if aa and ab else 0.0   # IoU считается по рамке предмета, вытянутое против квадратного он не видит — отношение сторон видит
    de = None
    if ma.sum() >= 50 and mb.sum() >= 50:
        la = cv2.cvtColor(a, cv2.COLOR_RGB2LAB).astype(np.float32)[ma].mean(axis=0)
        lb = cv2.cvtColor(b, cv2.COLOR_RGB2LAB).astype(np.float32)[mb].mean(axis=0)
        de = round(float(np.linalg.norm(la - lb)), 2)
    return {'de': de, 'ncc': round(_ncc(ga, gb), 4), 'iou': round(iou, 4), 'aspekt': aspekt}


# ------------------------------------------------------------------------------------------------------------------------------------ текст записи (в базу не пишем)
def _q(s) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def sql_vstavka(stroki: list[dict]) -> str:
    """[{sku, old_sha16, new_sha, verdict, de, ncc, iou}] → ТЕКСТ транзакции для psql (запускает человек). Вердикт человека (`judged_by='human'`) не перезаписывается;
    повтор той же пары обновляет признаки кода."""
    out = ['begin;']
    for r in stroki:
        num = lambda x: 'null' if x is None else repr(float(x))  # noqa: E731
        out.append("insert into photo_same_verdict (sku, old_sha16, new_sha, verdict, de, ncc, iou, judged_by, rules_note) values "
                   f"({_q(r['sku'])}, {_q(r['old_sha16'])}, {_q(r['new_sha'])}, {_q(r['verdict'])}, {num(r.get('de'))}, {num(r.get('ncc'))}, {num(r.get('iou'))}, 'code', {_q(r.get('why', ''))}) "
                   "on conflict (sku, old_sha16, new_sha) do update set verdict = excluded.verdict, de = excluded.de, ncc = excluded.ncc, iou = excluded.iou, "
                   "rules_note = excluded.rules_note, judged_at = now() where photo_same_verdict.judged_by = 'code';")
    out.append('commit;')
    return '\n'.join(out) + '\n'


def _najti(papka: str, sku: str):
    base = sku.replace(':', '_')
    for ext in ('.png', '.jpg', '.jpeg', '.webp'):
        p = os.path.join(papka, base + ext)
        if os.path.exists(p):
            return p
    return None


def main(argv: list[str]) -> int:
    if '--selftest' in argv:
        return selftest()
    if '--pary' in argv:
        from PIL import Image
        i = argv.index('--pary')
        spisok, starye, novye = argv[i + 1:i + 4]
        por = porogi()
        vse, zapis = [], []
        for r in csv.DictReader(open(spisok, encoding='utf-8'), delimiter='\t'):
            ps, pn = _najti(starye, r['sku']), _najti(novye, r['sku'])
            if not ps or not pn:
                print(f"{r['sku']}\tнет файла ({'старого' if not ps else 'нового'})\t-", flush=True)   # фото 404 и подобное — вердикта нет, как было
                continue
            try:
                pr = priznaki(Image.open(ps), Image.open(pn))
            except Exception as e:  # noqa: BLE001
                print(f"{r['sku']}\tошибка {type(e).__name__}\t-", flush=True)
                continue
            v, why = verdikt(pr, por)
            print(f"{r['sku']}\t{v or 'ждёт глаза'}\tde={pr['de']} ncc={pr['ncc']} iou={pr['iou']}\t{why}", flush=True)
            vse.append(v)
            if v and r.get('old_sha16') and r.get('new_sha'):
                zapis.append(dict(pr, sku=r['sku'], old_sha16=r['old_sha16'], new_sha=r['new_sha'], verdict=v, why=why))
        print(f"итого пар {len(vse)}: " + ', '.join(f"{k} {vse.count(k)}" for k in ('same', 'colour', 'other', None)), flush=True)
        if '--sql' in argv:
            print(sql_vstavka(zapis))
        return 0
    print(__doc__)
    return 2


def selftest() -> int:
    """Без сети и базы: пороги из файла правил, вердикты по границам, тест записи."""
    bad = 0

    def ok(name, cond):
        nonlocal bad
        print(('OK   ' if cond else 'FAIL ') + name)
        bad += 0 if cond else 1
    p = porogi()
    ok('пороги файла правил читаются', p['de_same_max'] == 5.0 and p['ncc_min'] == 0.9 and p['rezhim'] == 'ostorozhno')
    ok('та же картинка → same', verdikt({'de': 1.2, 'ncc': 0.99, 'iou': 0.98, 'aspekt': 0.99}, p)[0] == 'same')
    ok('ΔE на границе 5 → не same', verdikt({'de': 5.0, 'ncc': 0.99, 'iou': 0.98, 'aspekt': 0.99}, p)[0] is None)
    ok('цвет другой при той же форме → colour', verdikt({'de': 40, 'ncc': 0.8, 'iou': 0.95}, p)[0] == 'colour')
    ok('силуэт другой → other', verdikt({'de': 30, 'ncc': 0.3, 'iou': 0.5}, p)[0] == 'other')
    ok('нет предмета на фото → вердикта нет', verdikt({'de': None, 'ncc': 0.1, 'iou': 0.0}, p)[0] is None)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
