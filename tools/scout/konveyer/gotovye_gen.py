"""Защита от повторной оплаты gen по готовым файлам соседних прогонов пакета (Z102, рабочий 5; из обёртки `T-20261222-k6-clore/gotovye_gen.py`, 23.12, пакет 12).

Товар, у которого в этом же пакете уже лежит посчитанный файл задания `<k>-1024-42-0-tex.glb` (`<paket>/progon-*/gen-paket/out-*`), идёт в новый запуск
с `gen_gotovye` — шаг gen берёт готовое без машины и денег.

Дефект 24.12 (рабочий 7, проба Марти-2): файл искался ТОЛЬКО по имени — проба с другим окружением воркера (`gen_worker_env`, варианты 50 и off) получила модель
варианта 20 без машины. Теперь файл соседа годится, только если ПАСПОРТ товара в том соседнем прогоне говорит то же, что новый заказ:
• образ (`gen.vesa`), ветка (`gen.vetka`), зерно формы (вариант заказа: `gen_tex_align` + зерно переделки) и окружение воркера (`gen.env`) — совпадают с действующими настройками (настройки шага к6 + `--dop`, `--dop` главнее);
• модель посчитана в этом прогоне (не «взято уже посчитанное» — такой паспорт описывает чужой заказ), и `gen.istochnik` лежит в этой же папке `out-*`;
• паспорт старого прогона без `gen.env`: годится только если окружение стандартное (`PIXTEX_SHAPE_FROM` из ветки + `PIXTEX_COMFY_QUANT=int8`, ничего больше) — иначе не знаем;
• нет паспорта, нет `gen` — не берём.
Не применяется при `dop.proba`, `--potolok` > 0 (проба — всегда свой заказ), `gen_vid`, `gen_bez_zashchity`. Сомнение = платим заново (дороже на центы, чем чужая модель в паспорте)."""
import glob
import json
import os
import re

from tools.scout.konveyer import shag_gen as G

MIN_BAJT = 1_000_000          # glb с текстурой 4096² — десятки МБ; меньше мегабайта — обрезок, не берём
STANDART_ENV = {'PIXTEX_COMFY_QUANT': 'int8'}      # окружение прогонов без `gen.env` в паспорте: ветка + int8, больше ничего


def _glb_ok(p: str) -> bool:
    try:
        if os.path.getsize(p) < MIN_BAJT:
            return False
        with open(p, 'rb') as f:
            return f.read(4) == b'glTF'
    except OSError:
        return False


def deistvuyushchij(dop: dict, osnova: dict | None = None) -> dict:
    """Настройки, по которым пойдёт заказ: настройки шага (к6 по умолчанию) под `--dop` (значения из dop главнее)."""
    if osnova is None:
        from tools.scout.konveyer import shag_gen_k6 as K6
        osnova = K6.NASTROJKI
    return {**osnova, **dop}


def trebuemoe_zerno(papka: str, k: str) -> tuple[int, int]:
    """(`seed_formy_plus`, `seed_tekstury_plus`) товара в ЭТОМ прогоне: `parametry` последней записи `popytki` его паспорта (как `run.tekushchaya_popytka`); нет паспорта — первая генерация (0, 0)."""
    try:
        with open(os.path.join(papka, k, 'pasport.json'), encoding='utf-8') as f:
            pop = json.load(f).get('popytki') or []
    except (OSError, ValueError, AttributeError):
        return 0, 0
    for p in reversed(pop):
        if isinstance(p, dict) and isinstance(p.get('parametry'), dict):
            par = p['parametry']
            try:
                return int(par.get('seed_formy_plus') or 0), int(par.get('seed_tekstury_plus') or 0)
            except (TypeError, ValueError):
                return 0, 0
    return 0, 0


def imya_fajla(k: str, variant: str = 'fit') -> 're.Pattern':
    """Имя готового файла: базовое `<k>-1024-42-0(-tex).glb`; другой вариант зерна формы (`fit+d<N>`: `gen_tex_align` заказа и/или переделка) — `…-0-tex-fit-dN.glb` (на машине `-fit-dN` дописывает вариант текстуры)."""
    d = '(-tex)?' + re.escape(G.sufiks_varianta(variant))
    return re.compile(rf'^{re.escape(k)}-1024-{G.SEED}-0{d}\.glb$')


def sosed_podhodit(out_papka: str, k: str, dop_ef: dict, variant: str = 'fit', fajl: str = '') -> str:
    """'' — файл товара `k` из `out_papka` можно брать; иначе причина отказа (для журнала). `variant` — вариант зерна формы нового заказа (`shag_gen.variant_zakaza`)."""
    progon = os.path.dirname(os.path.dirname(os.path.abspath(out_papka)))        # <progon>/gen-paket/out-*
    try:
        with open(os.path.join(progon, k, 'pasport.json'), encoding='utf-8') as f:
            pas = json.load(f)
    except (OSError, ValueError):
        return 'нет паспорта товара в соседнем прогоне'
    gen = pas.get('gen') if isinstance(pas, dict) else None
    if not isinstance(gen, dict):
        return 'в паспорте нет gen'
    if any('взято' in str(x) for x in (pas.get('popytki') or [])):
        return 'в соседнем прогоне модель сама взята у другого — паспорт описывает чужой заказ'
    zhdyom = G.SEED if variant == 'fit' else f'{G.SEED}:{variant}'                 # как пишет шаг: `seed` или `seed:вариант`
    if str(gen.get('seed')) != str(zhdyom):
        return f'паспорт описывает другое зерно ({gen.get("seed")}), нужно {zhdyom}'
    ist = gen.get('istochnik')
    if ist:                                                                       # у «взятого» файла паспорт показывает на источник; у платного — нет
        if os.path.abspath(str(ist)) != os.path.abspath(fajl or str(ist)) and os.path.dirname(os.path.abspath(str(ist))) != os.path.abspath(out_papka):
            return 'паспорт указывает на другой файл'
    else:                                                                         # платный заход: машина `gen.gruppa` = `…-<id>`, папка `out-<id>`
        id_ = os.path.basename(os.path.abspath(out_papka))[len('out-'):]
        gruppa = str(gen.get('gruppa') or '')
        if not id_ or not (gruppa == id_ or gruppa.endswith('-' + id_)):                # `…-x`, а не `…-yx` для out-x
            return 'паспорт не привязан к этой папке (gen.gruppa)'
    if gen.get('vesa') != (dop_ef.get('gen_image') or G.IMAGE):
        return 'другой образ'
    vetka = G._vetka(dop_ef, 'odno')
    if gen.get('vetka') != vetka:
        return 'другая ветка'
    env = dict(dop_ef.get('gen_worker_env') or {})
    if 'env' in gen:
        if dict(gen.get('env') or {}) != env:
            return 'другое окружение воркера (gen_worker_env)'
    elif env != {'PIXTEX_SHAPE_FROM': vetka.split('/', 1)[-1], **STANDART_ENV}:
        return 'паспорт без env, а окружение нового заказа нестандартное — не знаем, та ли модель'
    return ''


def najti(papka: str, spisok: list, dop: dict, osnova: dict | None = None) -> tuple[list, dict, dict]:
    """→ (папки для `gen_gotovye`, {товар: путь файла}, {товар: [причины отказа соседям]}). Только соседи ТОГО ЖЕ пакета (те же фото)."""
    if dop.get('gen_vid') or dop.get('proba') is True or dop.get('gen_bez_zashchity'):
        return [], {}, {}
    ef = deistvuyushchij(dop, osnova)
    paket = os.path.dirname(os.path.abspath(papka))
    papki, nashli, otkazy = [], {}, {}
    for n in spisok:
        k = n.replace(':', '_', 1)
        seed_f, seed_t = trebuemoe_zerno(papka, k)
        if seed_t:                                                                # другое зерно текстуры — другое имя и другая модель, готового не берём
            otkazy.setdefault(n, []).append('зерно текстуры (seed_tekstury_plus) — считается заново')
            continue
        variant = G.variant_zakaza(ef, seed_f)                                   # gen_tex_align заказа + зерно переделки
        imya = imya_fajla(k, variant)
        for d in sorted(glob.glob(os.path.join(paket, '*', 'gen-paket', 'out-*'))):
            for p in sorted(glob.glob(os.path.join(d, '*.glb'))):
                if not (imya.match(os.path.basename(p)) and _glb_ok(p)):
                    continue
                pr = sosed_podhodit(d, k, ef, variant, p)
                if pr:
                    otkazy.setdefault(n, []).append(f'{d}: {pr}')
                    continue
                nashli[n] = p
                if d not in papki:
                    papki.append(d)
                break
            if n in nashli:
                break
    return papki, nashli, otkazy


def _potolok_bolshe_nulya(argv: list) -> bool:
    try:
        return float(argv[argv.index('--potolok') + 1]) > 0
    except (ValueError, IndexError):
        return False


def primenit(argv: list, log=print, osnova: dict | None = None) -> list:
    """Подменяет `--dop` в argv копией с `gen_gotovye`; пишет в журнал по строке на пропущенный товар (причина) и на каждый отказ соседу. Нечего пропускать — argv как был."""
    try:
        i_dop, i_pap, i_sp = argv.index('--dop'), argv.index('--papka'), argv.index('--spisok')
        papka, dop_put, sp_put = argv[i_pap + 1], argv[i_dop + 1], argv[i_sp + 1]
        with open(dop_put, encoding='utf-8') as f:
            dop = json.load(f)
        with open(sp_put, encoding='utf-8') as f:
            spisok = [s.strip() for s in f if s.strip()]
    except (ValueError, IndexError, OSError):
        return argv                                    # нестандартный запуск — защита молчит, прогон идёт как шёл
    if _potolok_bolshe_nulya(argv):
        log('   защита gen: проба (--potolok > 0) — готовые модели соседей не подставляю')
        return argv
    papki, nashli, otkazy = najti(papka, spisok, dop, osnova)
    for n, prichiny in sorted(otkazy.items()):
        for pr in prichiny:
            log(f'   защита gen: {n} — сосед не годится ({pr})')
    if not nashli:
        return argv
    for n, p in nashli.items():
        log(f'   защита gen: {n} — пропуск оплаты gen, готовая модель уже есть ({p}), деньги 0.00')
    dop['gen_gotovye'] = sorted(set(list(dop.get('gen_gotovye') or []) + papki))
    os.makedirs(papka, exist_ok=True)
    novyj = os.path.join(papka, 'dop-s-gotovymi.json')
    with open(novyj, 'w', encoding='utf-8') as f:
        json.dump(dop, f, ensure_ascii=False, indent=1)
    res = list(argv)
    res[i_dop + 1] = novyj
    return res
