"""Бесплатная доделка «бракует только человек» для уже записанных паспортов (Z116, директор 25.12; правило «готовое не пересчитывать, доделка — отдельным бесплатным шагом»).

Пометка (`kontrakt.v_pometku`: polosa glazom) ставится в момент записи шага. Если ключ `pometka_vmesto_braka_s` появился в порядке шагов ПОСЛЕ расчёта, прежние отказы
остаются браком: вход и код шага те же → шаг не пересчитывается (`run.py --skolko-peresschet` = 0). Здесь те же записи проводятся через тот же `K.v_pometku`, затем — итог
(`Pasport.zapisat_itog`, как в run.py). Шаги не зовутся, файлы и деньги не трогаются, вход шагов не меняется. Шаги до `pometka_vmesto_braka_s` (размеры, постановка) — как были.
Повторный запуск ничего не меняет. Товар, который сейчас считает другой прогон, не трогаем: замок товара берём ДО чтения паспорта, занятый → `propushcheno`,
остальные — до конца, рядом с паспортом ничего не остаётся (приёмка r11 25.12). В stdout — только JSON отчёта, строки лога — в stderr.

    python3 -m tools.scout.konveyer.run --primenit-pometki --papka <папка прогона> --shagi tools/scout/konveyer/shagi-k6t.json"""
import glob
import json
import os

from . import kontrakt as K
from . import pasport as P
from . import zamok as ZM

ZANYAT = 'товар сейчас считает другой прогон — не трогаю'


def v_zapisi(cfg: dict, z: dict) -> bool:
    """Запись шага паспорта → пометка, если её дал бы `K.v_pometku` при записи. True — запись изменена."""
    rez = K.Rezultat(z['status'], prichina=z.get('prichina', ''), chisla=dict(z.get('chisla') or {}))
    if not K.v_pometku(z['imya'], rez, cfg):
        return False
    z['chisla'] = rez.chisla
    return True


def primenit(papka: str, cfg: dict, log=print) -> dict:
    """По всем паспортам папки прогона. → {'tovarov': N, 'izmeneno': {номер: {'shagi': [...], 'bylo': итог, 'stalo': итог}}, 'propushcheno': {номер: почему}}."""
    otchet = {'tovarov': 0, 'izmeneno': {}, 'propushcheno': {}}
    if not cfg.get(K.POMETKA_S):
        return otchet
    for put in sorted(glob.glob(os.path.join(papka, '*', P.IMYA_FAYLA_PASPORTA))):
        otchet['tovarov'] += 1
        with open(put, encoding='utf-8') as f:
            d = json.load(f)
        nomer = d.get('nomer', '')
        with ZM.tovar(os.path.dirname(put)) as moy:                 # замок — до чтения и записи, как у движка (run.py, Sostoyanie): занятый товар не трогаем вовсе
            if not moy:
                otchet['propushcheno'][nomer] = ZANYAT
                log(f'   {nomer}: {ZANYAT}')
                continue
            try:
                pas = P.Pasport.otkryt(os.path.dirname(put), nomer, d.get('versiya_koda') or 'neizvestno')
            except K.KontraktError as e:
                otchet['propushcheno'][nomer] = str(e)[:200]
                continue
            pas.bez_otkaza = True                                   # как у движка: чужая запись — пометка `konflikt`, а не исключение; остальные товары досчитываются
            shagi = [z['imya'] for z in pas.d['shagi'] if v_zapisi(cfg, z)]
            if not shagi:
                continue
            bylo = (pas.d.get('itog') or {}).get('status')
            itog = pas.zapisat_itog(cfg['obyazatelnye'])
            if pas.tolko_chtenie:                                   # паспорт переписал другой процесс между чтением и записью — его версия цела, наша рядом
                otchet['propushcheno'][nomer] = str(pas.konflikt or 'только чтение')[:200]
                continue
        otchet['izmeneno'][nomer] = {'shagi': shagi, 'bylo': bylo, 'stalo': itog['status']}
        log(f'   {nomer}: пометка вместо брака ({", ".join(shagi)}): итог {bylo} → {itog["status"]}')
    return otchet
