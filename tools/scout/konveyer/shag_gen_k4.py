"""Шаг `gen` конвейера 4 — форма Hunyuan3D 2.1 → покраска Pixal3D в программе WanGP на Salad (план `konveyer4-wangp-01`, владелец TG 5498/5538/5631).

Тонкая обвязка над `salad/trellis/trellis_trial.py --model wangp`, как `shag_gen` над своими драйверами; общее (пачки, деньги, причины отказа) взято оттуда.
Вход — `rgba` шага put; из файла пути «несколько фото» берётся только первое фото (форма Hunyuan 2.1 берёт одно; обход ворот пишется с причиной).
Выход — `glb_syroy` (покрашенная), форма отдельно в `gen.forma_glb`; покраски нет, а форма есть — брак «не дошёл: покраска» и `glb_syroy` = форма. Сетка в СВОЁМ кадре Hunyuan (не в кадре камеры фото): перёд ±45° к камере не прижимать.

Новые группы Salad не создаются: берётся названная остановленная (`dop["gen_gruppy"]`), образ тот же, меняются только окружение и команда; WanGP ставится на прогреве (`--reuse`).
Приёмка первой модели — только общие ворота (`run.py --vorota`, `vorota.py`, З20): своей паузы у шага нет.

`kontekst.dop`: `vyrezki` (обязательно), `mv_vhody`, `gen_image` (образ по digest), `gen_gruppy` (список имён групп), `gen_max_min` (300), `gen_python`, `zapusk`, `gen_stop_pauza_s`."""
import json
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from . import kodom as KD
from . import kontrakt as K
from . import shag_gen as G
from . import shag_put as PUT

IMAGE = G.IMAGE   # образ к1; WanGP ставится на прогреве
MODEL = 'wangp'
SEED = 42
MAX_MIN = 300              # один запуск: 75 товаров по две стадии на одной машине
ODNO_FOTO = 'конвейер 4: форма Hunyuan3D 2.1 берёт одно фото (план konveyer4-wangp-01)'


def _image(dop: dict) -> str:
    return dop.get('gen_image') or IMAGE


def _obraz_zapuska(dop: dict) -> str:
    """Образ, который заказываем на машине. В ключ gen он НЕ входит (в ключе `_image`): смена не пересчитывает готовое за деньги — torch, WanGP и веса
    ставит `boot_wangp` на прогреве. Берётся из файла площадки (`obrazy.wangp`: на Clore — малая основа), если `gen_image` не задан явно."""
    return dop.get('gen_image') or G.obraz_ploshchadki('clore' if G.na_clore(dop) else 'salad', MODEL, IMAGE)


def vneshnij_vhod(tovar: K.Tovar, kontekst: K.Kontekst) -> dict:
    return {'model': MODEL, 'image': _image(kontekst.dop or {}), 'obhod': G.obhod_iz_pasporta(tovar)}


def _podgotovit(tovar: K.Tovar, kontekst: K.Kontekst):
    """Всё до запуска: вход и строка товара с меткой происхождения. → словарь задания или готовый `Rezultat` (отказ без трат)."""
    if KD.est(tovar):                                                           # зеркало, картина: модель кодом, машина не нужна
        return KD.model(tovar, kontekst)
    dop = kontekst.dop or {}
    nomer, k = tovar.nomer, tovar.nomer.replace(':', '_', 1)
    if not _image(dop):
        return K.ne_provereno('образ не задан (kontekst.dop["gen_image"])')
    if not G.na_clore(dop) and not dop.get('gen_gruppy'):
        return K.ne_provereno('не названа остановленная группа Salad (kontekst.dop["gen_gruppy"]) — новые группы не создаём')
    try:
        rgba = tovar.fayl('rgba')
    except K.NetFayla as e:
        return K.ne_provereno(str(e))
    probe = os.path.join(tovar.papka, 'gen', 'vhod-probe')
    os.makedirs(probe, exist_ok=True)
    shutil.copyfile(rgba, os.path.join(probe, k + '.rgba.png'))
    n_foto, jnote = G.VG.job_photos(nomer, probe)
    if n_foto < 1:
        return K.ne_provereno(f'во входе нет фото: {jnote}')
    papka = dop.get('mv_vhody') if n_foto >= 2 else dop.get('vyrezki')          # у файла «несколько фото» метка происхождения своя
    try:
        with open(os.path.join(papka or '', 'inputs.json'), encoding='utf-8') as f:
            row = json.load(f).get(nomer)
    except (OSError, ValueError):
        row = None
    if not row:
        return K.ne_provereno('нет строки товара в inputs.json вырезок (драйверу нужны роль и метка происхождения)')
    row = PUT.stroka_popytki(tovar, row, rgba)
    pop = PUT.popytka_tovara(tovar)
    return {'tovar': tovar, 'nomer': nomer, 'k': k, 'rgba': rgba, 'row': row, 'n_foto': n_foto, 'seed': SEED + int(pop['seed']) + int(pop['seed_tex']), 'popytka': pop,
            'obhod': G.obhod_iz_pasporta(tovar) or ODNO_FOTO}


def komanda(dop: dict, stage: str, skus: list, out: str, suf: str, potolok: float, seed: int, gruppa: str, obhod: dict | None = None) -> tuple[list, list]:
    """→ (запуск, гашение той же группы)."""
    py = dop.get('gen_python') or sys.executable
    obshchie = ['--model', MODEL, '--image', _obraz_zapuska(dop), *G.env_ploshchadki('clore' if G.na_clore(dop) else 'salad')]
    reuse = [] if G.na_clore(dop) else ['--reuse', gruppa]
    skript = G.drajver_trellis(dop)
    start = [py, '-u', *skript, *obshchie, '--inputs', stage, '--skus', *skus, '--seed', str(seed), '--job-timeout', '15', '--cap', f'{K.cap_drajveru(potolok):.2f}',
             '--max-min', str(int(dop.get('gen_max_min', MAX_MIN))), '--ready-min', '45', '--suffix', suf, '--out', out, *reuse, *([] if G.na_clore(dop) else G.ozhidanie_mashiny(dop)), '--apply']
    for nom, prichina in (obhod or {}).items():
        start += ['--views-bypass', f'{G.VG.norm(nom)}={prichina}']
    stop = [py, '-u', *skript, *obshchie, '--stop-only', '--suffix', suf, *reuse]
    return start, stop


def _zapustit(i: int, spisok: list, kontekst: K.Kontekst, potolok: float, gruppa: str) -> dict:
    """Одна пачка = один запуск драйвера на одной машине + гашение. → {номер: Rezultat}."""
    dop = kontekst.dop or {}
    seed = spisok[0]['seed']
    t0 = time.time()
    root = os.path.join(kontekst.papka_progona, 'gen-paket')
    suf = G._suffix(spisok[0]['k'], i)
    stage, out = os.path.join(root, f'vhod-{suf}'), os.path.join(root, f'out-{suf}')
    os.makedirs(stage, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    rows = {}
    for x in spisok:
        shutil.copyfile(x['rgba'], os.path.join(stage, x['k'] + '.rgba.png'))
        rows[x['nomer']] = x['row']
    with open(os.path.join(stage, 'inputs.json'), 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    nomera = [x['nomer'] for x in spisok]
    cmd, stop_cmd = komanda(dop, stage, nomera, out, suf, potolok, seed, gruppa, obhod={x['nomer']: x['obhod'] for x in spisok})
    zapusk = dop.get('zapusk') or G.zapusk_po_umolchaniyu
    log = os.path.join(root, f'salad-{suf}.log')
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    env.pop('TMPDIR', None)
    rc, oshibka, pogashena = None, '', False
    try:
        rc = zapusk(cmd, log, env, G.TRELLIS_DIR)
    except Exception as e:  # noqa: BLE001 — гашение группы в finally всё равно будет
        oshibka = f'драйвер упал: {type(e).__name__}: {str(e)[:150]}'
    finally:
        pogashena = rc == G.PM.RC_ZHDET                        # слот/диск не пустили команду: группу не брали — названную чужую не гасим
        for popytka in range(0 if pogashena else G.STOP_TRIES):
            try:
                if zapusk(stop_cmd, log, env, G.TRELLIS_DIR) == 0:
                    pogashena = True
                    break
            except Exception:  # noqa: BLE001
                pass
            if popytka + 1 < G.STOP_TRIES:
                time.sleep(float(dop.get('gen_stop_pauza_s', 30)))
    if not pogashena:
        G.PM.ne_pogashena(kontekst, f'gen к4, заход {suf}')
    svodki = G._svodki(out)
    G._stroka_prichin(log, svodki)
    jobs = [j for s in svodki for j in (s.get('jobs') or [])]
    otkazy = G._otkazy(out)
    dollary = G._delit_dengi(round(sum(float(s.get('cost_usd_est') or 0) for s in svodki), 4), jobs, [n for n in nomera if n not in otkazy])
    vremya = round((time.time() - t0) / max(1, len(spisok)), 1)
    group = svodki[0].get('group') if svodki else gruppa
    gpu = next((str(s.get('card')) for s in svodki if s.get('card')), '')
    res = {}
    for x in spisok:
        nomer, k, tovar = x['nomer'], x['k'], x['tovar']
        zapros = K.sha_dannyh({'model': MODEL, 'image': _image(dop), 'rgba': K.sha_fayla(x['rgba']), 'seed': seed})
        gen = {'graf_sha': 'wangp-4fcc5db', 'vesa': _image(dop), 'vetka': 'wangp/hunyuan3d21+pixal3d', 'seed': seed, 'kamera': 'hunyuan', 'gpu': gpu,
               'zapros_sha': zapros, 'gruppa': group, 'pogashena': pogashena, 'paket': len(spisok), 'popytka': x['popytka']}
        if _obraz_zapuska(dop) != _image(dop):
            gen['obraz_zapuska'] = _obraz_zapuska(dop)
        gen['predupr'] = '' if pogashena else f'{G.PM.NE_POGASHENA} — проверить руками'      # '' перекрывает старое предупреждение (паспортные поля сливаются)
        d = dollary.get(nomer, 0.0)
        popytki = ['одно фото: форма Hunyuan3D 2.1, покраска Pixal3D']
        forma = os.path.join(out, f'{k}-forma-{seed}-0.glb')
        if os.path.isfile(forma):
            gen['forma_glb'] = forma
        glb = os.path.join(out, f'{k}-kraska-{seed}-0.glb')
        if not os.path.isfile(glb):
            moi = [j for j in jobs if G._tovar_zadaniya(j, nomer, k)]
            if nomer in otkazy:
                kod, pr = 'otkaz_drajvera', f'otkaz_drajvera: {otkazy[nomer]}'
            else:
                kod, pr = ('drajver_upal', f'drajver_upal: {oshibka}') if oshibka else G._prichina_kod(svodki, moi or jobs, rc, log, nomer)
            status, vyhod, chisla = 'ne_provereno', {}, {'dollary': d, 'prichina_kod': kod}
            if gen.get('forma_glb'):          # З19: форма есть — брак «не дошёл» с моделью без краски, как к3 (у ne_provereno файла быть не может — договор)
                pr = f'не дошёл: покраска — {pr}; модель без краски'
                status, vyhod = 'ne_proshla', {'glb_syroy': tovar.novyj_put('glb_syroy')}
                chisla['kod'] = 'pokraska_ne_doshla'          # без повтора: второе задание = вторая оплата формы
                shutil.copyfile(forma, vyhod['glb_syroy'])
            res[nomer] = K.Rezultat(status=status, vyhod=vyhod, prichina=pr + ('' if pogashena else f'; ❗ {G.PM.NE_POGASHENA}'), dollary=d, vremya_s=vremya,
                                    pasport={'gen': gen}, popytki=popytki, chisla=chisla)
            continue
        dst = tovar.novyj_put('glb_syroy')
        shutil.copyfile(glb, dst)
        res[nomer] = K.Rezultat(status='proshla', vyhod={'glb_syroy': dst}, dollary=d, vremya_s=vremya, pasport={'gen': gen}, popytki=popytki,
                                chisla={'dollary': d, 'sha_glb_syroy': K.sha_fayla(dst)[:16], 'fotografij': 1, 'paket': len(spisok)})
    if not pogashena:
        for r in res.values():
            r.chisla['ne_pogashena'] = True
    if G.na_clore(dop):
        for r in res.values():
            r.dollary_clore = r.dollary
    return res


bez_mashiny = KD.est


def run_paket(tovary: list, kontekst: K.Kontekst) -> dict:
    """Все товары — пачками по числу названных групп (Salad: одна группа — одна машина; Clore: `clore_mashin` машин). Предела на товар нет (TG 6234): пачке — доли остатка прогона."""
    dop = kontekst.dop or {}
    try:
        clore = G.na_clore(dop)
    except ValueError as e:
        return {t.nomer: K.ne_provereno(str(e)) for t in tovary}
    rez, gotovye = {}, []
    for t in tovary:
        x = _podgotovit(t, kontekst)
        if isinstance(x, K.Rezultat):
            rez[t.nomer] = x
        else:
            gotovye.append(x)
    po_zernu: dict = {}
    for x in gotovye:
        po_zernu.setdefault(x['seed'], []).append(x)
    gruppy = ['clore'] * G.clore_mashin(dop) if clore else list(dop.get('gen_gruppy') or [])   # пусто — тогда и готовых заданий нет
    zadaniya = []
    for spisok in po_zernu.values():
        if clore:
            zadaniya += G.porcii_clore(spisok, dop)
            continue
        razmer = -(-len(spisok) // len(gruppy))
        zadaniya += [spisok[n:n + razmer] for n in range(0, len(spisok), razmer)]
    vsego = sum(len(p) for p in zadaniya) or 1
    ostatok = max(kontekst.ostatok(), 0.0)

    def odno(i_p):
        i, p = i_p
        try:
            potolok = ostatok * len(p) / vsego
            return _zapustit(i, p, kontekst, G.potolok_clore(potolok, ostatok / max(1, min(len(gruppy), len(zadaniya))), kontekst.clore_platno) if clore else potolok, gruppy[i % len(gruppy)])
        except Exception as e:  # noqa: BLE001 — сбой одной пачки не роняет остальные
            return {x['nomer']: K.ne_provereno(f'пачка не запущена: {type(e).__name__}: {str(e)[:150]}') for x in p}
    if zadaniya:
        with ThreadPoolExecutor(max_workers=min(len(gruppy), len(zadaniya))) as ex:      # на группу — одна пачка за раз
            for r in ex.map(odno, list(enumerate(zadaniya))):
                rez.update(r)
    return rez


def run(tovar: K.Tovar, kontekst: K.Kontekst) -> K.Rezultat:
    return run_paket([tovar], kontekst)[tovar.nomer]
