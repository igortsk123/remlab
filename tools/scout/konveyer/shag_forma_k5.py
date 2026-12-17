"""Шаг «forma_t2» конвейера 5 (T-20261213-k5, владелец TG 2656): форма по фото — TRELLIS.2, отдельно от покраски.

Тот же образ и драйвер, что у покраски к3: шаблон ComfyUI-Trellis2 целиком, вариант `official` (ветка TRELLIS.2) + `x2` (только форма, текстура не считается).
Берём сетку после DecimateMesh (`<задание>.sdecim.glb`) и кладём в `<прогон>/k5-forma/<метка попытки>/<товар>.glb` — дальше её читает `shag_gen_k5`.
Драйверу пути С нужен файл формы на товар, а шаблон его не читает — даём куб-пустышку."""
from __future__ import annotations

import glob
import json
import os
import shutil

from tools.scout.konveyer import kodom as KD
from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import shag_gen as G
from tools.scout.konveyer import shag_gen_k3 as K3
from tools.scout.konveyer import shag_put as PUT

ENV_FORMA = ('PIXTEX_SHAPE_FROM=comfy', 'PIXTEX_COMFY_QUANT=int8')
ENV_FORMA += tuple(x for x in os.environ.get('K5_FORMA_ENV', '').split() if x)   # ПРОБА Венды (17.12): K5_FORMA_ENV='PIXTEX_COMFY_UP=1024' — подъём формы ниже 1536; без переменной — как было
ENV_PEREDACHA = ('PIXTEX_FORMA_TOLKO_ITOG=1',)   # что качать с машины, а не что считать: в хеш входа не входит, готовые формы не пересчитываются
VARIANT = 'official'


def _token(tovar) -> str:
    """Вариант задания: переделка формы (`seed_formy_plus`) сдвигает зерно шаблона (`d<N>`)."""
    seed = PUT.popytka_tovara(tovar)['seed']
    return VARIANT + (f'+d{seed}' if seed else '') + '+x2'


def put_formy(tovar, kontekst) -> str:
    """Где лежит форма TRELLIS.2 этого товара и этой попытки — один адрес для шага формы и шага покраски."""
    return os.path.join(kontekst.papka_progona, 'k5-forma', K3._variant(tovar)[1], tovar.nomer.replace(':', '_', 1) + '.glb')


def vneshnij_vhod(tovar, kontekst):
    return {'variant': _token(tovar), 'image': K3._dop(kontekst).get('k3_image') or K3.IMAGE_PAINT, 'env': list(ENV_FORMA)}


def _metka(x: dict, kontekst) -> str:
    return K.sha_dannyh({'rgba': K.sha_fayla(x['rgba']), **vneshnij_vhod(x['tovar'], kontekst)})


def _cela(dst: str) -> bool:
    """Файл формы на месте и тот же, что скачан. Пропал или испорчен — кладём назад из скачанного оригинала (тот же файл, бесплатно)."""
    try:
        with open(dst + '.vhod.json', encoding='utf-8') as f:
            o = json.load(f)
    except (OSError, ValueError):
        return False
    iz = str(o.get('iz') or '')
    original = K.sha_fayla(iz) if os.path.isfile(iz) else None
    sha = o.get('sha') or original                                # старые отметки без sha — сверяем с оригиналом
    if os.path.isfile(dst) and (sha is None or K.sha_fayla(dst) == sha):
        return True
    if original is None or original != sha:
        return False
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(iz, dst)
    return True


def _gotovaya(dst: str, metka: str) -> bool:
    try:
        with open(dst + '.vhod.json', encoding='utf-8') as f:
            svoya = json.load(f)['metka'] == metka
    except (OSError, ValueError, KeyError):
        return False
    return svoya and _cela(dst)


def dop_vhod(tovar, kontekst):
    """Уже посчитанная форма пропала и из оригинала не вернулась → другой хеш входа, шаг идёт снова (и у старых паспортов, где файл не объявлен выходом).
    Форма на месте или ещё не считалась — в хеш не входит ничего: готовые товары не пересчитываются."""
    if getattr(tovar, 'papka', None) and KD.est(tovar):
        return None
    dst = put_formy(tovar, kontekst)
    return {'forma_propala': True} if os.path.isfile(dst + '.vhod.json') and not _cela(dst) else None


def _pustyshki(papka: str, pachka: list) -> str:
    """Куб на товар под именем, по которому драйвер ищет форму (`find_shape`)."""
    import trimesh
    os.makedirs(papka, exist_ok=True)
    for x in pachka:
        trimesh.creation.box((1.0, 1.0, 1.0)).export(os.path.join(papka, f'{x["k"]}-1024-42-0.clean.glb'))
    return papka


def _proshla(x: dict, dst: str) -> K.Rezultat:
    d = round(x['dollary'], 4)
    return K.Rezultat(status='proshla', dollary=d, vyhod={'forma_t2': dst}, chisla={'dollary': d, 'sha_forma_t2': K.sha_fayla(dst)[:16]})


def run_paket(tovary: list, kontekst: K.Kontekst) -> dict:
    """→ {номер: Rezultat}. Сбой машины или кода — `ne_provereno` с причиной (это не брак товара)."""
    dop = K3._dop(kontekst)
    try:
        clore = G.na_clore(dop)
    except ValueError as e:
        return {t.nomer: K.ne_provereno(str(e)) for t in tovary}
    rez, nado = {}, []
    for t in tovary:
        if getattr(t, 'papka', None) and KD.est(t):
            rez[t.nomer] = K.ne_primenyaetsya('модель строит код — форма по фото не нужна')
            continue
        x = {'tovar': t, 'nomer': t.nomer, 'k': t.nomer.replace(':', '_', 1), 'dollary': 0.0, 'tok': _token(t)}
        try:
            x['rgba'] = t.fayl('rgba')
            with open(os.path.join(dop.get('vyrezki') or '', 'inputs.json'), encoding='utf-8') as f:
                x['row'] = PUT.stroka_popytki(t, json.load(f)[t.nomer], x['rgba'])
            x['metka'] = _metka(x, kontekst)
        except (K.NetFayla, OSError, ValueError, KeyError) as e:
            rez[t.nomer] = K.ne_provereno(f'форма к5: нет вырезки или строки товара в inputs.json: {str(e)[:150]}')
            continue
        x['dst'] = put_formy(t, kontekst)
        if _gotovaya(x['dst'], x['metka']):
            rez[t.nomer] = _proshla(x, x['dst'])
        else:
            nado.append(x)
    if not nado:
        return rez
    ostatok = max(kontekst.ostatok(), 0.0)
    root = os.path.join(kontekst.papka_progona, 'k5-forma-zapusk')

    def odna(i, pachka):
        suf = G._suffix(pachka[0]['k'], 70 + i) + ('c' if clore else '')   # «c»: заход на Clore в ту же минуту не читает папку Salad
        stage, out = K3._stage(os.path.join(root, f'vhod-{suf}'), pachka), os.path.join(root, f'out-{suf}')
        formy = _pustyshki(os.path.join(stage, 'forma-pustyshka'), pachka)
        potolok = ostatok * len(pachka) / len(nado)          # предела на товар нет (TG 6234)
        if clore:
            potolok = G.potolok_clore(potolok, ostatok / len(K3._porcii(nado, G.clore_mashin(dop))))
        klyuchi = ['--model', 'pixal3d-tex', '--image', dop.get('k3_image') or K3.IMAGE_PAINT, '--tex-align', pachka[0]['tok'], '--gpu', K3.KARTA_PAINT,
                   '--inputs', stage, '--shape-dir', formy, '--job-timeout', '25', '--max-min', K3.MAX_MIN, '--ready-min', '45']
        for e in ENV_FORMA + ENV_PEREDACHA:
            klyuchi += ['--worker-env', e]
        vsego = K3._drajver(kontekst, root, suf, klyuchi, pachka, potolok, out, **({'clore': True} if clore else {}))
        net_mashiny = not clore and any(sv.get('stopped_by') == 'no_machine' for sv in G._svodki(out))
        for x in pachka:
            x['dollary'] += vsego / len(pachka)
            x['net_mashiny'] = net_mashiny
            if clore:
                x['dollary_clore'] = x.get('dollary_clore', 0.0) + vsego / len(pachka)
            hits = sorted(glob.glob(os.path.join(out, x['k'] + '*.sdecim.glb')), key=os.path.getmtime)
            if hits:
                os.makedirs(os.path.dirname(x['dst']), exist_ok=True)
                shutil.copyfile(hits[-1], x['dst'])
                with open(x['dst'] + '.vhod.json', 'w', encoding='utf-8') as f:
                    json.dump({'metka': x['metka'], 'iz': hits[-1], 'sha': K.sha_fayla(x['dst'])}, f, ensure_ascii=False)
                x['est'] = True
        return vsego

    for tok in sorted({x['tok'] for x in nado}):          # зерно формы задаётся на запуск драйвера — переделки идут своими пачками
        K3._po_mashinam(kontekst, [x for x in nado if x['tok'] == tok], odna, G.clore_mashin(dop) if clore else None)
    for x in nado:
        if x.get('est'):
            rez[x['nomer']] = _proshla(x, x['dst'])
        else:
            d = round(x['dollary'], 4)
            pr = 'форма к5: TRELLIS.2 не вернул сетку (журнал k5-forma-zapusk)'
            if x.get('net_mashiny'):                   # по этим словам run.py переводит пачку на Clore
                pr += '; группа остановлена: no_machine'
            rez[x['nomer']] = K.ne_provereno(pr, dollary=d, chisla={'dollary': d})
        rez[x['nomer']].dollary_clore = min(round(x.get('dollary_clore', 0.0), 4), rez[x['nomer']].dollary)
    return rez


def run(tovar, kontekst):
    return run_paket([tovar], kontekst)[tovar.nomer]


bez_mashiny = KD.est                                      # run.py: таким товарам ни --suho, ни потолок денег не помеха
