#!/usr/bin/env python3
"""Проверка «сплющивание» (T-20261212-01; брак ночи 11→12.12: генератор сплющил модель по одной оси против размеров карточки).

Мера — та же, что у шага «форма» (`shag_forma`, порог `rastyazhka_peredelka` = 20 %), но отдельная от него и лёгкая: читает только сырой GLB
(`glb_syroy`) и карточку Ш×В×Г, ничего не пишет, ничего не масштабирует, не зовёт forma_check/фото/сеть. Нужна, потому что у шага «форма» растяжка
считается внутри `mesh_rovno_razmer.apply` и до неё дело доходит не всегда (отказ раньше — «дыра», «низ неясен»; у части товаров ночи в паспорте
«нет входа» вовсе), а владельцу и директору нужен ответ «какая ось сплющена и на сколько» по ЛЮБОЙ готовой сырой модели и по папке прогона.

Мера. Модель выравнивается как у шага «форма» (низ горизонтален, поворот в плане по граням — `mesh_rovno_razmer.plan`), габарит Ш×В×Г модели сравнивается
с карточкой: s = карточка / модель по осям, отклонение оси = s_i / среднее геометрическое(s) − 1. Знак «+»: по этой оси модель короче карточки
(СПЛЮЩЕНА — её надо растянуть); «−»: длиннее (РАЗДУТА). Общий масштаб (единицы нейросети) в меру не входит — только пропорции. Горизонтали сопоставляются
по лучшему из двух порядков (Ш↔Г): законная карточка с Ш < Г не даёт ложной «перестановки»; если прямой порядок хуже обратного — в числах `osi_pereputany`.
Флаг брака — наибольшее |отклонение| > порога (по умолчанию 20 %, один источник с шагом «форма»: `shag_forma.DEFAULTS`).

Ограничение (честно). Мера знает только габарит: перекос, клин и развал модели при верных габаритах она не видит (196107 и 576403 глазом — «клин»/«развал»
сырой формы; это ловят сторожа углов и forma_check, не этот).

Статус — как у шагов (`kontrakt.STATUSY`): proshla · ne_proshla («splyushchivanie: …» + числа) · ne_provereno (нет карточки / файл не читается) ·
ne_primenyaetsya (ковёр, картина, зеркало — плоскость с фото).

    python3 tools/scout/konveyer/splyushch.py <glb> --cm Ш В Г [--role роль] [--porog 0.2]          один файл
    python3 tools/scout/konveyer/splyushch.py --papka <папка прогона> [--json отчёт.json]            все товары: <папка>/*/{glb_syroy.glb,pasport.json}
    python3 tools/scout/konveyer/splyushch.py --selftest
Выход: 0 — брака нет; 2 — есть флаги или не проверено. Деньги 0 долл., сеть не нужна."""
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(SCOUT))
for _p in (ROOT, os.path.join(SCOUT, 'salad', 'trellis'), SCOUT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import shag_forma as SF  # noqa: E402

PROSHLA, NE_PROSHLA, NE_PROVERENO, NE_PRIMENYAETSYA = K.STATUSY
POROG = SF.DEFAULTS['rastyazhka_peredelka']            # один источник порога с шагом «форма»
PLOSKIE = SF.DEFAULTS['ploskie_roli']
OSI = ('Ш', 'В', 'Г')


def _otkloneniya(size_xyz, card_whd):
    """size_xyz — габарит выровненной модели по осям мира (x, y, z), card_whd — [Ш, В, Г] карточки (те же единицы). → (отклонения Ш, В, Г, порядок, расхождение).
    Порядок 'pryamo' — Ш↔x, Г↔z; 'obratno' — Ш↔z, Г↔x; берётся лучший по сумме |ln|."""
    x, y, z = [max(float(a), 1e-9) for a in size_xyz]
    w, h, d = [float(a) for a in card_whd]
    res = {}
    for imya, model in (('pryamo', (x, y, z)), ('obratno', (z, y, x))):
        s = np.array([w / model[0], h / model[1], d / model[2]])
        r = s / float(np.exp(np.log(s).mean()))
        res[imya] = (float(np.abs(np.log(r)).sum()), r)
    imya = min(res, key=lambda k: res[k][0])
    return res[imya][1] - 1.0, imya, res['pryamo'][0], res[imya][0]


def izmerit(v, card_whd_cm, role='', faces=None, porog=POROG):
    """Вершины сырой модели (метры, y вверх) + карточка [Ш, В, Г] см → {'status','prichina','chisla'} как у шага конвейера. Файлов не пишет."""
    chisla = {'karta_sm': [float(a) for a in card_whd_cm] if card_whd_cm else None, 'rol': role, 'porog_pct': round(100 * porog, 1)}
    if any(w in (role or '').lower() for w in PLOSKIE):
        return {'status': NE_PRIMENYAETSYA, 'prichina': 'ковёр/картина/зеркало: плоскость с фото', 'chisla': chisla}
    if not card_whd_cm or len(card_whd_cm) != 3 or not all(card_whd_cm):
        return {'status': NE_PROVERENO, 'prichina': 'нет карточки Ш×В×Г — мерить нечем', 'chisla': chisla}
    import mesh_rovno_razmer as RR
    v = np.asarray(v, float)
    chisla['syroj_sm'] = [round(float(a) * 100, 1) for a in v.max(0) - v.min(0)]
    # Выравнивание — то же, что у шага «форма» (низ → плоскость, поворот в плане); отказ plan не важен, пока он оставил габарит
    # (rep['габарит_ровный_см'] пишется до проверки растяжки и перестановки). Нет — габарит как есть, метка метода.
    _M, _shift, rep, _why = RR.plan(v, card_whd_cm, role, force_level=True, stretch_limit=1e9, f=faces)
    size = rep.get('габарит_ровный_см')
    if size:
        size = [a / 100.0 for a in size]
        chisla['metod'] = 'vyrovneno'
    else:
        size = list(v.max(0) - v.min(0))
        chisla['metod'] = 'bbox'
        chisla['metod_prichina'] = str(_why)[:120]
    chisla['ravnyj_sm'] = [round(a * 100, 1) for a in size]
    dev, poryadok, dev_pryamo, dev_best = _otkloneniya(size, card_whd_cm)
    chisla['otklonenie_pct'] = [round(100 * float(a), 1) for a in dev]            # Ш, В, Г: + сплющена (короче карточки), − раздута
    chisla['poryadok_osej'] = poryadok
    chisla['osi_pereputany'] = bool(poryadok == 'obratno' and dev_pryamo > 0.45 and dev_best < 0.7 * dev_pryamo)
    i = int(np.argmax(np.abs(dev)))
    chisla['os'] = OSI[i]
    chisla['max_pct'] = round(100 * abs(float(dev[i])), 1)
    sign_plus = [OSI[j] for j in range(3) if dev[j] > porog]
    sign_minus = [OSI[j] for j in range(3) if dev[j] < -porog]
    chisla['splyushchena_po'] = sign_plus
    chisla['razduta_po'] = sign_minus
    if abs(float(dev[i])) > porog:
        kak = 'сплющена' if dev[i] > 0 else 'раздута'
        tekst = ', '.join('%s %+g %%' % (OSI[j], chisla['otklonenie_pct'][j]) for j in range(3))
        return {'status': NE_PROSHLA, 'prichina': (f'splyushchivanie: по оси {OSI[i]} модель {kak} на {chisla["max_pct"]:g} % > {100 * porog:g} % против карточки '
                                                  f'(Ш/В/Г: {tekst}); форма переделывается, размер её не маскирует'), 'chisla': chisla}
    return {'status': PROSHLA, 'prichina': '', 'chisla': chisla}


def izmerit_glb(glb, card_whd_cm, role='', porog=POROG):
    """Файл glb_syroy (любая упаковка, прежние неравные масштабы узлов снимаются как у шага «форма») → то же, что `izmerit`. Не читается — ne_provereno."""
    import mesh_rovno_razmer as RR
    import mesh_c_pose as P
    import remlab_tmp
    with remlab_tmp.tmpdir('splyushch-') as work:
        try:
            flat, cut = RR.flatten(glb, work)
            v, faces = P.load(flat)
        except Exception as e:  # noqa: BLE001
            return {'status': NE_PROVERENO, 'prichina': f'сырой файл не прочитан: {type(e).__name__}: {str(e)[:160]}',
                    'chisla': {'karta_sm': list(card_whd_cm) if card_whd_cm else None, 'rol': role}}
        res = izmerit(v, card_whd_cm, role, faces, porog)
        res['chisla']['masshtabov_snyato'] = cut
        return res


def karta_iz_pasporta(papka):
    """[Ш, В, Г] из `pasport.json` (vhod.razmery {sh, g, v}) — как `shag_forma._pasport_razmery`; нет — None."""
    try:
        with open(os.path.join(papka, 'pasport.json'), encoding='utf-8') as f:
            p = json.load(f)
        r = (p.get('vhod') or {}).get('razmery') or {}
        sh, v, g = r.get('sh'), r.get('v'), r.get('g')
        return ([float(sh), float(v), float(g)] if sh and v and g else None), p.get('nomer') or os.path.basename(papka)
    except (OSError, ValueError, TypeError):
        return None, os.path.basename(papka)


def po_papke(papka, karty=None, porog=POROG):
    """Папка прогона: подпапки `<номер>/glb_syroy.glb` + `pasport.json`. karty — {имя папки или номер: [Ш, В, Г]} поверх паспорта (поправка карточки). → список строк."""
    out = []
    for imya in sorted(os.listdir(papka)):
        sub = os.path.join(papka, imya)
        glb = os.path.join(sub, 'glb_syroy.glb')
        if not os.path.isfile(glb):
            continue
        card, nomer = karta_iz_pasporta(sub)
        card = (karty or {}).get(imya) or (karty or {}).get(nomer) or card
        res = izmerit_glb(glb, card, '', porog)
        res['nomer'] = nomer
        res['papka'] = imya
        out.append(res)
    return out


def _stroka(r):
    c = r['chisla']
    return '%-34s %-14s %s  %s' % (r.get('nomer') or r.get('papka') or '', r['status'], c.get('otklonenie_pct', ''), r['prichina'][:150])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('glb', nargs='?')
    ap.add_argument('--cm', nargs=3, type=float, metavar=('Ш', 'В', 'Г'))
    ap.add_argument('--role', default='')
    ap.add_argument('--porog', type=float, default=POROG)
    ap.add_argument('--papka')
    ap.add_argument('--karty', help='json {папка или номер: [Ш, В, Г]} — поправка карточек поверх паспорта')
    ap.add_argument('--json', help='куда записать отчёт')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.papka:
        karty = json.load(open(a.karty, encoding='utf-8')) if a.karty else None
        rows = po_papke(a.papka, karty, a.porog)
    elif a.glb and a.cm:
        r = izmerit_glb(a.glb, a.cm, a.role, a.porog)
        r['nomer'] = os.path.basename(os.path.dirname(os.path.abspath(a.glb)))
        rows = [r]
    else:
        ap.error('нужен --papka или <glb> --cm Ш В Г')
    for r in rows:
        print(_stroka(r))
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
    return 0 if rows and all(r['status'] in (PROSHLA, NE_PRIMENYAETSYA) for r in rows) else 2


def selftest():
    import mesh_c_pose as MP
    ok = True

    def chk(name, cond):
        nonlocal ok
        print(('ok   ' if cond else 'FAIL ') + name)
        ok = ok and bool(cond)
    v, f = MP._box([1.0, 0.5, 0.4])                                              # Ш 100 В 50 Г 40 см
    chk('точно по карточке — proshla', izmerit(v, [100, 50, 40], faces=f)['status'] == PROSHLA)
    chk('равный масштаб (модель в 3 раза меньше) — proshla', izmerit(v / 3.0, [100, 50, 40], faces=f)['status'] == PROSHLA)
    r = izmerit(v, [100, 100, 40], faces=f)                                      # высота вдвое меньше карточки: сплющена по В
    chk('сплющена по высоте — ne_proshla, ось В, знак +', r['status'] == NE_PROSHLA and r['chisla']['os'] == 'В' and r['chisla']['otklonenie_pct'][1] > 0)
    r = izmerit(v, [100, 50, 20], faces=f)                                       # глубина вдвое больше карточки: раздута по Г
    chk('раздута по глубине — ne_proshla, ось Г, знак −', r['status'] == NE_PROSHLA and r['chisla']['os'] == 'Г' and r['chisla']['otklonenie_pct'][2] < 0)
    chk('ровно на пороге (+/−10 %) — proshla', izmerit(v, [100, 55, 40], faces=f)['status'] == PROSHLA)
    chk('Ш < Г в карточке (законно) — без перестановки', not izmerit(MP._box([0.4, 0.5, 1.0])[0], [40, 50, 100], faces=f)['chisla']['osi_pereputany'])
    chk('нет карточки — ne_provereno', izmerit(v, None)['status'] == NE_PROVERENO)
    chk('ковёр — ne_primenyaetsya', izmerit(v, [100, 50, 40], 'ковёр')['status'] == NE_PRIMENYAETSYA)
    chk('порог из шага «форма» (один источник)', POROG == SF.DEFAULTS['rastyazhka_peredelka'])
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
