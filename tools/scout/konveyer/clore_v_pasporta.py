#!/usr/bin/env python3
"""Переходник «готовые модели к4 с Clore → штатные паспорта конвейера» БЕЗ пересчёта (директор 13.12, владелец TG 5677: пачка — код main).

Пачку к4 на арендованной машине Clore гонит `clore_paket.py` (вне репо): форма → покраска, файлы `<k>-forma-<seed>-0.glb` и `<k>-kraska-<seed>-0.glb` в папке пачки
и строка на товар в `itogi.jsonl`. Здесь они становятся «ответом драйвера» для ШТАТНОГО шага `gen` к4 (`shag_gen_k4._zapustit`): тот сам кладёт `glb_syroy`, поле паспорта `gen`
(graf_sha, vesa, vetka, seed, gpu, zapros_sha, деньги, время), «не дошёл» при форме без краски и т.д. Своей логики паспорта здесь нет — только подмена запуска Salad (`dop["zapusk"]`).

  • `Zapusk` — вызываемый «драйвер» (как у `shag_gen.zapusk_po_umolchaniyu`: cmd, log, env, cwd → код возврата): `--stop-only` ничего не делает; запуск копирует из папки пачки файлы
    ТОЛЬКО с тем seed, который просит штатный шаг (42 + seed_formy_plus + seed_tekstury_plus из паспорта): нет файла с таким seed — товара «нет» (шаг честно скажет ne_provereno), не подставляем;
    пишет `summary-clore.json` (group, card, cost_usd_est, jobs) — деньги из секунд товара × цена часа (+ равная доля накладных: образ, прогрев, комиссия).
  • `python -m tools.scout.konveyer.clore_v_pasporta --paket <папка пачки> [--cena-chasa 0.5] [--nakladnye 0.16] <те же ключи, что у run.py>` — штатный `run.main` с подменой `chitat_dop`:
    в dop добавляются `zapusk`, `gen_gruppy` (`clore-<id машины>`), `gen_image`; остальное (шаги, --dop файл, --potolok) — как у run.py. Дальше шаги после gen (forma, shvy, chasti, cvet, upak, list) идут обычным путём.
Платного запуска и сети нет."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

DEFAULT_CENA_CHASA = 0.50                      # долл./ч заказа Clore на 100450 (12 долл./сутки ÷ 24)
DEFAULT_SEKUND = 83.0                          # если у товара нет строки в itogi.jsonl (замер первого комода 13.12: от POST формы до готового GLB у нас)
CARD = 'RTX 5090 (32 GB)'


def _prochitat_itogi(paket: str) -> dict:
    """{sku: строка} из `<папка пачки>/itogi.jsonl` (последняя строка по товару главнее); нет файла — пусто."""
    res = {}
    try:
        with open(os.path.join(paket, 'itogi.jsonl'), encoding='utf-8') as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    try:
                        d = json.loads(ln)
                    except ValueError:
                        continue
                    if d.get('sku'):
                        res[str(d['sku'])] = d
    except OSError:
        pass
    return res


class Zapusk:
    """Подмена `dop["zapusk"]`: ответ «драйвера» собирается из готовых файлов пачки Clore. `komandy` — что просил штатный шаг (для тестов и журнала)."""

    def __init__(self, paket: str, cena_chasa: float = DEFAULT_CENA_CHASA, nakladnye: float = 0.0, mashina: str = 'clore'):
        self.paket, self.cena_chasa, self.nakladnye, self.mashina = paket, float(cena_chasa), float(nakladnye), mashina
        self.komandy: list = []

    def __call__(self, cmd, log, env=None, cwd=None) -> int:
        cmd = list(cmd)
        self.komandy.append(cmd)
        os.makedirs(os.path.dirname(log), exist_ok=True)
        if '--stop-only' in cmd:
            return 0
        out = cmd[cmd.index('--out') + 1]
        skus = cmd[cmd.index('--skus') + 1:cmd.index('--seed')]
        seed = cmd[cmd.index('--seed') + 1]
        itogi = _prochitat_itogi(self.paket)
        os.makedirs(out, exist_ok=True)
        jobs, vsego = [], 0.0
        dolya = self.nakladnye / max(1, len(skus))
        for sku in skus:
            k = sku.replace(':', '_', 1)
            est = []
            for stadiya in ('forma', 'kraska'):
                src = os.path.join(self.paket, f'{k}-{stadiya}-{seed}-0.glb')
                if os.path.isfile(src):
                    shutil.copyfile(src, os.path.join(out, os.path.basename(src)))
                    est.append(stadiya)
            if not est:
                continue                                                      # файлов с этим seed нет — как «ничего не пришло» у драйвера: товар честно ne_provereno
            sek = float((itogi.get(sku) or {}).get('_wall_s') or DEFAULT_SEKUND)
            cost = round(sek * self.cena_chasa / 3600.0 + dolya, 4)
            vsego += cost
            jobs.append({'sku': sku, 'job_id': f'{k}-clore', 'cost_usd_est': cost, 'seconds': sek, 'stadii': est})
        svodka = {'group': f'clore-{self.mashina}', 'card': CARD, 'cost_usd_est': round(vsego, 4), 'stopped_by': 'done', 'jobs': jobs,
                  'istochnik': 'clore_v_pasporta: готовые файлы пачки, платного запуска нет', 'paket': self.paket}
        with open(os.path.join(out, 'summary-clore.json'), 'w', encoding='utf-8') as f:
            json.dump(svodka, f, ensure_ascii=False, indent=1)
        with open(log, 'a', encoding='utf-8') as f:
            f.write(f'clore_v_pasporta: {len(jobs)} из {len(skus)} товаров найдено в {self.paket}, seed {seed}\n')
        return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--paket', required=True, help='папка пачки Clore (GLB + itogi.jsonl)')
    ap.add_argument('--cena-chasa', type=float, default=DEFAULT_CENA_CHASA)
    ap.add_argument('--nakladnye', type=float, default=0.0, help='накладные заказа Clore (комиссия, образ, прогрев), долл. — делятся между товарами пачки поровну')
    ap.add_argument('--mashina', default='100450')
    a, rest = ap.parse_known_args(argv)
    from tools.scout.konveyer import run as RUN
    from tools.scout.konveyer import shag_gen as G
    zapusk = Zapusk(a.paket, a.cena_chasa, a.nakladnye, a.mashina)
    orig = RUN.chitat_dop

    def chitat_dop(put):
        dop = orig(put)
        dop['zapusk'] = zapusk
        dop.setdefault('gen_gruppy', [f'clore-{a.mashina}'])
        dop.setdefault('gen_image', G.IMAGE)
        return dop
    RUN.chitat_dop = chitat_dop
    return RUN.main([x for x in rest if x != '--'])


if __name__ == '__main__':
    sys.exit(main())
