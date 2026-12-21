"""Шаг gen конвейера 3 (T-20261212-18), одной командой по списку как к1: `run.py --shagi shagi-k3.json`.

Внутри шага, пачкой (`run_paket`):
  1) форма Hunyuan 2.1 — готовая из `dop['k3_formy_hy']` (`<магазин_хеш>*.glb`), иначе один запуск `trellis_trial.py --model hunyuan21` на все товары без формы;
  2) поза по фото (`shape_align.py`) → швы фасада кодом a1 (`fasad_shvy.py`; «не резали» — форма без изменений);
  3) постановка a1 (`postanovka.postanovka`, ровно: низ, поворот, перёд) — одна на все конвейеры;
  4) доворот под камеру фото и порог совмещения 0,90 (`poza.pod_kameru`; ниже — брак `sovmeshchenie`: в покраску не идёт (TG 5602), но модель остаётся —
     ровная форма без краски с пометкой брака (TG 5625/5646));
  5) покраска графом владельца ComfyUI-Trellis2 (`comfy-vbmv`) для всех годных;
  6) обратный доворот в комнатную позу (`poza.v_komnatu`) → `glb_syroy`. Дальше общие forma → cvet → upak → list (TG 5585–5587).
Зеркала, картины — моделью кодом (`kodom.py`), без машины. Шаги 1 и 5 делятся на `dop['k3_paket']['grupp']` машин параллельно, шаг 2–4 — на `dop['k3_yader']` процессов.
Повтор не платит дважды: форма Hunyuan, довёрнутая и покрашенная берутся из папки прогона; `dop['k3_forma'][номер]` и `dop['k3_glb'][номер]` — готовые со стороны;
`dop['k3_forma_godna'][номер]` = sha_glb этой готовой формы — директор посмотрел и велел красить, мерка совмещения не бракует."""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from tools.scout.konveyer import kodom as KD
from tools.scout.konveyer import kontrakt as K
from tools.scout.konveyer import pamyat as PM
from tools.scout.konveyer import pasport as P
from tools.scout.konveyer import poza as Z
from tools.scout.konveyer import shag_gen as G
from tools.scout.konveyer import shag_put as PUT

GRUPP = 3                     # машин параллельно на шаг (план konveyer-75-vse-01 § 4)
YADER = 4                     # процессов позы и постановки на наших ядрах
DOLYA_FORM = 0.45             # доля остатка денег на формы, остальное — покраска
MAX_MIN = '180'
BEZ_KRASKI_PREDEL = 2       # оплаченных заданий покраски без модели на одну форму и зерно — дальше сам не плачу
ZHDET_PREDEL = 3              # «не дошёл» у ждущего машину — только когда ожиданий подряд не меньше стольких…
ZHDET_MIN_S = 3 * 3600        # …И с первого прошло не меньше этого: часовой провал Salad не списывает всех ждущих разом (otvet-29 п.3)
SEED_FORMY = 42
SEED_KRASKI = 43
ZERNO_GRAFA = 12345           # seed узла покраски в `comfy_vbmv_graph` воркера; переделка на зерне 43+N обязана вернуть tex_seed = 12345+N
KARTA_PAINT = 'RTX 5090 (32 GB)'
IMAGE_PAINT = G.IMAGE
ENV_PAINT = ('PIXTEX_SHAPE_FROM=comfy-vbmv', 'PIXTEX_COMFY_QUANT=int8')
GRAF = 'visualbruno/ComfyUI-Trellis2@4c117c3 MeshTexturing with Pixal3D'


def _dop(kontekst) -> dict:
    return getattr(kontekst, 'dop', None) or {}


def _put(kontekst, klyuch, nomer) -> str | None:
    p = (_dop(kontekst).get(klyuch) or {}).get(nomer)
    return os.path.expanduser(p) if p else None


def vneshnij_vhod(tovar, kontekst):
    """Что извне входит в хеш входа gen: модель и форма из dop, решение «форма годна», `k3_zhdat_snova` (вернуть «не дошёл: машин не было»).
    Ключ k3_zhdat_snova не удалять: удаление = платный повтор gen (вход снова сменится); второй повтор — новой датой."""
    out = {}
    for imya, p in (('sha', _put(kontekst, 'k3_glb', tovar.nomer)), ('forma', _put(kontekst, 'k3_forma', tovar.nomer))):
        out[imya] = K.sha_fayla(p) if p and os.path.isfile(p) else 'net'
    godna = (_dop(kontekst).get('k3_forma_godna') or {}).get(tovar.nomer)
    if godna:                                      # ключ только когда задан — иначе сменились бы ключи всех товаров к3
        out['godna'] = godna
    snova = (_dop(kontekst).get('k3_zhdat_snova') or {}).get(tovar.nomer)
    if snova:                                      # вернуть «не дошёл: машин не было» — только этому товару; без ключа хеши прежние
        out['snova'] = snova
    verh = (_dop(kontekst).get('k3_verh_zanovo') or {}).get(tovar.nomer)
    if verh:                                       # позу считали со сменой «верха» (модель легла) — пересчитать этот товар; ключ не удалять, как k3_zhdat_snova
        out['verh'] = verh
    return out


def _verh_smenyon(papka: str) -> bool:
    """Прошлая поза перевернула «верх» формы (старое правило): готовую довёрнутую форму из кэша не берём."""
    try:
        with open(os.path.join(papka, 'align.json'), encoding='utf-8') as f:
            return bool(json.load(f).get('up_deg'))
    except (OSError, ValueError, AttributeError):
        return False


def _godna(kontekst, nomer: str, forma: str) -> bool:
    """Решение директора действует только на тот самый файл формы: sha_glb (≥ 12 знаков) совпал."""
    sha = str((_dop(kontekst).get('k3_forma_godna') or {}).get(nomer) or '').lower()
    return len(sha) >= 12 and K.sha_fayla(forma).startswith(sha)


def _zapusk(kontekst):
    return _dop(kontekst).get('zapusk') or G.zapusk_po_umolchaniyu


def _env() -> dict:
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    env.pop('TMPDIR', None)
    return env


def _otkaz(status, prichina, **kw):
    return K.Rezultat(status=status, prichina=prichina, **kw)


# ---------- 1. форма ----------
def _variant(tovar) -> tuple[int, str]:
    """→ (зерно формы, метка попытки). Первая попытка — (42, ''); переделка (`povtor.py`: зерно +N или другое главное фото) — своя метка: прежнюю форму не берём."""
    p = PUT.popytka_tovara(tovar)
    seed = SEED_FORMY + p['seed']
    return seed, (f'z{seed}f{p["foto"]}' if (p['seed'] or p['foto']) else '')


def _gotovaya_forma_hy(kontekst, k: str, var: str = '') -> str | None:
    """Форма Hunyuan из прежнего запуска этого прогона или из `dop['k3_formy_hy']` — второй раз не платим."""
    mesta = [os.path.join(kontekst.papka_progona, 'k3-forma', var, 'out-*', k + '-*.glb')]
    d = None if var else _dop(kontekst).get('k3_formy_hy')
    if d:
        mesta.append(os.path.join(os.path.expanduser(d), '**', k + '*.glb'))
    for m in mesta:
        hits = sorted(glob.glob(m, recursive=True), key=os.path.getmtime)
        if hits:
            return hits[-1]
    return None


def _porcii(spisok: list, grupp: int) -> list:
    """Поровну на `grupp` машин; меньше 4 товаров на прогрев не делим."""
    n = max(1, min(grupp, len(spisok) // 4))
    return [spisok[i::n] for i in range(n)] if spisok else []


def _po_mashinam(kontekst, spisok: list, odna, grupp: int | None = None) -> float:
    """`odna(номер_пачки, пачка)` на каждой машине параллельно. → потрачено, долл."""
    porcii = _porcii(spisok, grupp or int((_dop(kontekst).get('k3_paket') or {}).get('grupp', GRUPP)))

    def bez_padeniya(i_p):
        try:
            return odna(*i_p)
        except Exception:  # noqa: BLE001 — сбой одной машины не роняет остальные; товары без файла станут ne_provereno
            return 0.0
    with ThreadPoolExecutor(max_workers=max(1, len(porcii))) as ex:
        return sum(ex.map(bez_padeniya, list(enumerate(porcii))))


def _stage(root: str, tovary: list) -> str:
    """Папка входа драйвера: вырезки и строки товаров (роль, название)."""
    os.makedirs(root, exist_ok=True)
    rows = {}
    for x in tovary:
        shutil.copyfile(x['rgba'], os.path.join(root, x['k'] + '.rgba.png'))
        rows[x['nomer']] = x['row']
    with open(os.path.join(root, 'inputs.json'), 'w', encoding='utf-8') as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    return root


def _obhod_vorot(kontekst, tovary: list) -> list:
    """Обход ворот «несколько фото», принятый шагом put (`obhod` из --dop): драйвер проверяет ворота сам и без ключа отказывает всей пачке. Только товары этой пачки."""
    obhod = {G.VG.norm(a): p for a, p in (_dop(kontekst).get('obhod') or {}).items()}
    nomera = [G.VG.norm(x['nomer']) for x in tovary]
    return [v for n in nomera if n in obhod for v in ('--views-bypass', f'{n}={obhod[n]}')]


def _drajver(kontekst, root: str, suf: str, klyuchi: list, tovary: list, potolok: float, out: str, clore: bool = False) -> float:
    """Один запуск `trellis_trial.py` (или того же на Clore) на пачку + гашение машины в любом случае. → потрачено по сводкам, долл."""
    py = _dop(kontekst).get('gen_python') or sys.executable
    obshchie = [py, '-u', *(G.drajver_trellis(_dop(kontekst)) if clore else [G.TRELLIS]), *klyuchi]
    # `k3_novye_gruppy` (T-20261220-salad-noch): готовой группы с ресурсами профиля нет (профиль сменился) или машин надо больше, чем готовых групп, — драйвер создаёт свою
    # (без --reuse он создаёт новую). По умолчанию — как прежде: только готовая stopped-группа (новые группы Salad часами pending, 12.12)
    novye = not clore and bool(_dop(kontekst).get('k3_novye_gruppy'))
    cmd = [*obshchie, '--skus', *[x['nomer'] for x in tovary], '--suffix', suf, '--cap', f'{K.cap_drajveru(potolok):.2f}', *([] if novye else ['--reuse']), '--out', out, '--apply', *_obhod_vorot(kontekst, tovary),
           *([] if clore else G.ozhidanie_mashiny(_dop(kontekst)))]
    log = os.path.join(root, f'salad-{suf}.log')
    zapusk = _zapusk(kontekst)
    try:
        zapusk(cmd, log, _env(), G.TRELLIS_DIR)
    except Exception:  # noqa: BLE001 — гашение всё равно
        pass
    finally:
        vzyatye = [['--reuse', g] for g in sorted(_vzyatye(log, out))]
        for hvost in ([[]] if clore or (novye and not vzyatye) else vzyatye):      # Clore и своя новая группа: гашение по суффиксу запуска
            for _ in range(G.STOP_TRIES):
                try:
                    if zapusk([*obshchie, '--stop-only', '--suffix', suf, *hvost], log, _env(), G.TRELLIS_DIR) == 0:
                        break
                except Exception:  # noqa: BLE001
                    pass
    return round(sum(float(s.get('cost_usd_est') or 0) for s in G._svodki(out)), 4)


def _vzyatye(log: str, out: str) -> set:
    """Группы, взятые ЭТИМ запуском (по сводке и строке замка в его журнале). Гасить можно только их: прочие имена в журнале — чужие живые прогоны."""
    imena = {s['group'] for s in G._svodki(out) if s.get('reused') and s.get('group')}
    try:
        with open(log, encoding='utf-8', errors='replace') as f:
            imena.update(re.findall(r'готовая группа (\S+): взята под замок', f.read()))
    except OSError:
        pass
    return imena


def _formy_hy(kontekst, tovary: list, ostatok: float) -> float:
    """Дописывает `x['hy']` (сырая форма) всем, у кого её можно взять или сгенерировать; `x['dollary']` — доля расхода. → потрачено."""
    nado = []
    for x in tovary:
        x['hy'] = _gotovaya_forma_hy(kontekst, x['k'], x['var'])
        if not x['hy']:
            nado.append(x)
    if not nado:
        return 0.0
    G.tolko_low(_dop(kontekst), 'k3_tier_formy')                  # до потоков машин: там отказ потерялся бы
    vsego_nado = len(nado)

    def odna(i, pachka):
        seed, root = pachka[0]['seed'], os.path.join(kontekst.papka_progona, 'k3-forma', pachka[0]['var'])
        suf = G._suffix(pachka[0]['k'], 10 + i)
        stage, out = _stage(os.path.join(root, f'vhod-{suf}'), pachka), os.path.join(root, f'out-{suf}')
        potolok = ostatok * DOLYA_FORM * len(pachka) / vsego_nado if vsego_nado > 3 else ostatok
        if potolok <= 0:
            for x in pachka:
                x['net_deneg'] = True
            return 0.0
        vsego = _drajver(kontekst, root, suf, ['--model', 'hunyuan21', '--hy-shape-only', '--inputs', stage, '--plan', '1024:1', '--seed', str(seed), '--max-min', MAX_MIN],
                         pachka, potolok, out)
        otkazy = G._otkazy(out)
        for x in pachka:
            if x['nomer'] in otkazy:
                x['otkaz_drajvera'] = otkazy[x['nomer']]
            else:
                x['dollary'] += vsego / sum(y['nomer'] not in otkazy for y in pachka)
            hits = sorted(glob.glob(os.path.join(out, x['k'] + '-*.glb')))
            x['hy'] = hits[-1] if hits else None
        return vsego
    # зерно задаётся на запуск драйвера — переделки идут своими пачками
    return sum(_po_mashinam(kontekst, [x for x in nado if x['var'] == v], odna) for v in sorted({x['var'] for x in nado}))


# ---------- 2–4. поза, швы, постановка, доворот ----------
def _pered_otvernut(*povoroty) -> bool:
    """Перёд Hunyuan — ось +Z сырой формы (сторона, с которой снято фото). True — после поворотов `povoroty` (по порядку) он смотрит от камеры.

    Силуэт корпуса спереди и сзади одинаков: поза по фото и постановка решают 180° наугад, и фасад с ящиками уезжал назад (Дигарс, 12.12)."""
    import numpy as np
    d = np.array([0.0, 0.0, 1.0])
    for m in povoroty:
        d = np.asarray(m, dtype=np.float64)[:3, :3] @ d
    return bool(d[2] < -0.5 * np.linalg.norm(d))


def _na_180(V):
    """Вершины, повёрнутые на 180° вокруг вертикали через центр габарита."""
    c = (V.min(axis=0) + V.max(axis=0)) / 2.0
    W = V.copy()
    W[:, 0], W[:, 2] = 2 * c[0] - V[:, 0], 2 * c[2] - V[:, 2]
    return W


def _povernut_fayl(glb: str) -> None:
    import numpy as np
    import trimesh
    m = trimesh.load(glb, force='mesh', process=False)
    trimesh.Trimesh(vertices=_na_180(np.asarray(m.vertices)), faces=m.faces, process=False).export(glb)


def _kod(kontekst, cmd: list, log: str) -> int:
    try:
        rc = _zapusk(kontekst)(cmd, log, _env(), G.TRELLIS_DIR)
    except Exception:  # noqa: BLE001
        return -1
    if rc == PM.RC_ZHDET:                    # не запускали: это не «позы нет» и не «швы не резали» — товар ждёт, в покраску не идёт
        raise PM.ZhdetResursa(f'{os.path.basename(cmd[1])} не запускался (журнал k3/k3.log)')
    return rc


def _bez_plity(x: dict, rol: str, papka: str) -> None:
    """Плита-подложка генератора под мягкой/корпусной мебелью — срезается до позы и швов; сырая форма остаётся на месте, дальше идёт `x['hy']` без плиты."""
    import plate_strip as PLS
    pravila = PLS.load_rules()
    if not any(rol.lower().startswith(r) for r in pravila['merged']['roles']):
        return
    P, _ = Z._libs()
    put = os.path.join(papka, x['k'] + '.bez_plity.glb')
    with tempfile.TemporaryDirectory(prefix='plita-') as work:
        _, V, T = Z.chitat(x['hy'], work)
    V, T, rep = PLS.cut_merged_plate(V, T, pravila)
    if not rep['cut']:
        return
    if not os.path.isfile(put) or os.path.getmtime(put) < os.path.getmtime(x['hy']):
        P._glb(put, V, T)
    x['hy'], x['plita'] = put, rep
    with open(os.path.join(papka, 'k3.log'), 'a', encoding='utf-8') as f:
        f.write(f'плита-подложка срезана: {json.dumps(rep, ensure_ascii=False)}\n')


def _ustavit(kontekst, x: dict):
    """Сырая форма → довёрнутая под камеру (`x['forma']`) или готовый отказ `Rezultat`."""
    from tools.scout.konveyer import postanovka as PS
    from tools.scout.konveyer import shag_forma as F
    papka = os.path.join(x['tovar'].papka, 'k3', x['var'])
    os.makedirs(papka, exist_ok=True)
    kar = F.kartochka(x['tovar'], kontekst)
    try:
        _bez_plity(x, kar['role'], papka)
    except Exception:  # noqa: BLE001 — срез не вышел: идём с сырой формой, постановка плиту забракует сама
        _sled_v_zhurnal(x)
    gotovaya = os.path.join(papka, f'{x["k"]}-1024-{SEED_KRASKI}-0.clean.glb')
    if os.path.isfile(gotovaya) and os.path.isfile(gotovaya + '.poza.json') and os.path.getmtime(gotovaya) >= os.path.getmtime(x['hy']) and not _verh_smenyon(papka):
        x['forma'], x['shvy'] = gotovaya, 'из прошлого запуска'
        return _po_staroj_merke(x)
    log = os.path.join(papka, 'k3.log')
    py = _dop(kontekst).get('gen_python') or sys.executable
    aligned = os.path.join(papka, x['k'] + '.aligned.glb')
    rc = _kod(kontekst, [py, os.path.join(G.TRELLIS_DIR, 'shape_align.py'), '--mesh', x['hy'], '--photo', x['rgba'], '--out', aligned,
                         '--pose', os.path.join(papka, 'align.json'), '--min-iou', '0.5'], log)
    if rc != 0 or not os.path.isfile(aligned):
        d = round(x.get('dollary', 0.0), 4)
        return _model_bez_kraski(x, _otkaz('ne_proshla', f'поза формы по фото не найдена (shape_align rc={rc}, журнал k3/k3.log)', chisla={'dollary': d}, dollary=d))
    try:
        with open(os.path.join(papka, 'align.json'), encoding='utf-8') as f:
            povorot_pozy = json.load(f)['R']
    except (OSError, ValueError, KeyError):
        povorot_pozy = None
    if povorot_pozy is not None and _pered_otvernut(povorot_pozy):               # поза по фото взяла зад — разворачиваем до швов: прорези режутся со стороны камеры
        _povernut_fayl(aligned)
        povorot_pozy = [[-v for v in povorot_pozy[0]], povorot_pozy[1], [-v for v in povorot_pozy[2]]]
    kar['v_kadre_kamery'] = True                    # сетка довёрнута под камеру фото: постановка не разворачивает перёд и меряет силуэт по итоговому телу
    shvy, shvy_json = os.path.join(papka, x['k'] + '.shvy.glb'), os.path.join(papka, 'shvy.json')
    cmd = [py, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fasad_shvy.py'), '--mesh', aligned, '--photo', x['rgba'], '--out', shvy, '--json', shvy_json]
    rc = _kod(kontekst, cmd + (['--rol', kar['role']] if kar['role'] else []), log)
    x['shvy'] = 'прорезаны' if rc == 0 and os.path.isfile(shvy) else ('не резали' if rc == 3 else f'не проверено (rc={rc})')
    osnova = shvy if x['shvy'] == 'прорезаны' else aligned
    kar.setdefault('params', None)
    kar['params'] = kar['params'] or (F._fake_params(kar['card_cm']) if kar.get('card_cm') else {})
    h = PS.postanovka(osnova, x['rgba'], kar)
    rovno = os.path.join(papka, x['k'] + '.rovno.glb')
    P, _ = Z._libs()
    if h.get('telo') is not None:
        P._glb(rovno, h['telo'][0], h['telo'][1])
    else:                                                                       # низ не определён: форма генератора и так стоит ровно — не теряем товар
        shutil.copyfile(x['hy'], rovno)
        x['postanovka'] = 'не поставлена, форма как от генератора: ' + '; '.join(h.get('ne_provereno') or ['нет тела'])[:200]
    if h['status'] == 'brak':
        return _brak_postanovki(x, rovno, '; '.join(f'{p["kod"]}: {p["tekst"]}' for p in h['prichiny'])[:300])
    forma = os.path.join(papka, f'{x["k"]}-1024-{SEED_KRASKI}-0.clean.glb')
    if _dop(kontekst).get('k5_poza_v2'):                                        # К5.2 P1: поза в камере графа без совмещения рамок (`poza_v2.py`, выключатель `rules/k5-2.json: poza_v2`)
        from tools.scout.konveyer import poza_v2 as V2
        V2.pod_kameru_v2(rovno, x['rgba'], forma)
    else:
        Z.pod_kameru(rovno, x['rgba'], forma)
    x['forma'] = forma
    return None


def _pasport_bez_kraski(fayl: str, pochemu: str, seed: int = SEED_FORMY) -> dict:
    return {'gen': {'graf_sha': GRAF, 'vesa': 'tencent/Hunyuan3D-2.1', 'vetka': f'hunyuan-forma без покраски ({pochemu})', 'seed': seed, 'kamera': 'net', 'gpu': '',
                    'zapros_sha': K.sha_dannyh({'forma': K.sha_fayla(fayl)})}}


def _brak_postanovki(x: dict, rovno: str, prichina: str):
    """Постановка сказала «брак»: в покраску не идёт, модель — форма без краски с пометкой."""
    d = round(x.get('dollary', 0.0), 4)
    dst = x['tovar'].novyj_put('glb_syroy')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(rovno, dst)
    return _otkaz('ne_proshla', prichina, chisla={'shvy': x.get('shvy', ''), 'dollary': d}, dollary=d, vyhod={'glb_syroy': dst}, pasport=_pasport_bez_kraski(dst, 'брак постановки', x['seed']))


def _po_staroj_merke(x: dict):
    """Готовая форма из прошлого запуска или со стороны: померена по старой мерке и вердикт по новой другой → `ne_provereno`, без перекраски."""
    try:
        smena = Z.peremerit(x['forma'], x['rgba'])
    except Exception as e:  # noqa: BLE001 — не перемерили (нет вырезки, битый файл): не красим и пачку не роняем
        _sled_v_zhurnal(x)
        return _otkaz('ne_provereno', f'поза по старой мерке: перемерить не вышло ({type(e).__name__}: {str(e)[:100]})')
    return _otkaz('ne_provereno', f'поза по старой мерке: {smena}') if smena else None


def _dopusk(kontekst, x: dict) -> None:
    """Совмещение с допуском края по роли товара (стул, кресло) — один раз в `.poza.json` формы, до ворот `_porog`. Сбой — ворота без допуска, как раньше."""
    from tools.scout.konveyer import shag_forma as F
    try:
        Z.iou_dopusk(x['forma'], x.get('rgba') or x['tovar'].fayl('rgba'), F.kartochka(x['tovar'], kontekst)['role'])
    except Exception:  # noqa: BLE001 — допуск лишь смягчает мерку: не вышел — мерка без него
        _sled_v_zhurnal(x)


def _porog(forma: str):
    with open(forma + '.poza.json', encoding='utf-8') as f:
        poza = json.load(f)
    chisla = {'iou_sovmeshcheniya': poza['iou'], 'iou_porog': Z.IOU_MIN, 'iou_rovnoj_formy': poza.get('iou_rovno'), 'azimut_kamery': poza['az'], 'vysota_kamery': poza['el']}
    if poza.get('fov_kadra'):
        chisla.update(ugol_kamery_kadra=poza['fov_kadra'], iou_bez_perspektivy=poza['iou_bez_perspektivy'])
    if poza.get('v2'):                                                          # К5.2: ворота поза v2 — align_ok / align_review (идёт в покраску, глазом) / align_failed (с причиной)
        chisla.update(iou_graf=poza['iou_graf'], iou_graf_so_sdvigom=poza.get('iou_graf_so_sdvigom'), vorota_pozy=poza['vorota'], razmer_k_foto=poza.get('razmer_k_foto'),
                      sdvig_vyrezki_px=poza.get('sdvig_vyrezki_px'), orientaciya_grafa=(poza.get('orient') or {}).get('vybor_grafa'), orientaciya_verna=(poza.get('orient') or {}).get('verna'))
        if poza['vorota'] == 'align_failed':
            return chisla, _otkaz('ne_proshla', f'align_failed: {poza["vorota_prichina"]}', chisla=chisla)
        if poza['vorota'] == 'align_review':
            chisla['align_review'] = poza['vorota_prichina']
        return chisla, None
    if poza.get('kamera_ne_ocenena'):
        return chisla, _otkaz('ne_provereno', f'камера не оценена: лучший угол {poza["fov_kadra"]} — край списка, совмещение к краю растёт', chisla=chisla)
    if poza.get('zerkalo'):
        a, b = (u['az'] for u in poza['zerkalo_ugly'])
        chisla['zerkalo'] = f'глаз: зеркало? поворот {a}° или {b}° — по контуру не различить'
    if poza.get('na_poroge'):
        chisla['na_poroge'] = 'совмещение прошло меньше чем на пункт — посмотреть глазом'
    if poza['iou'] < Z.IOU_MIN and poza.get('iou_dopusk') is not None and Z.dopusk_kraya(poza.get('dopusk_rol')) > 0:
        chisla.update(iou_s_dopuskom=poza['iou_dopusk'], dopusk_kraya=poza.get('dopusk_dolya'), dopusk_rol=poza.get('dopusk_rol'))
        if poza['iou_dopusk'] >= Z.IOU_MIN:                                     # тонкий каркас (стул, кресло): форма верна, мерку режут ножки — rules/pozy.json poza_dopusk_kraya
            chisla['dopusk_proshel'] = f'совмещение {poza["iou"] * 100:.0f} % < {Z.IOU_MIN * 100:.0f} %, с допуском края {poza["iou_dopusk"] * 100:.0f} % — тонкий каркас ({poza.get("dopusk_rol")})'
            return chisla, None
    if poza['iou'] < Z.IOU_MIN:
        return chisla, _otkaz('ne_proshla', f'совмещение формы с фото: IoU {poza["iou"] * 100:.0f} % < {Z.IOU_MIN * 100:.0f} %', chisla=chisla)
    return chisla, None


def _syraya_kopiya(x: dict) -> str | None:
    """Пишет в папку товара `glb_syroy.glb` — довёрнутая форма в комнатной позе, иначе сама форма, иначе сырая форма генератора; нет формы — None."""
    iz = next((f for f in (x.get('forma'), x.get('hy')) if f and os.path.isfile(f)), None)
    if not iz:
        return None
    dst = x['tovar'].novyj_put('glb_syroy')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        v_komnate = os.path.isfile(iz + '.poza.json') and Z.v_komnatu(iz, iz, dst)['ok']
    except Exception:  # noqa: BLE001 — не вернулась в комнату — отдаём как есть
        v_komnate = False
    if not v_komnate:
        shutil.copyfile(iz, dst)
    return dst


def _model_bez_kraski(x: dict, rez):
    """К отказу или сбою прикладывает модель без краски (`glb_syroy`)."""
    if rez.status == 'ne_provereno':                                  # договор: у непроверенного файлов нет
        return rez
    try:
        dst = _syraya_kopiya(x)
        if not dst:
            return rez
        rez.vyhod = {'glb_syroy': dst}
        rez.pasport = _pasport_bez_kraski(dst, 'без покраски', x['seed'])
        rez.prichina += '; модель без краски'
    except Exception as e:  # noqa: BLE001 — пометка важнее модели
        rez.prichina += f'; модель без краски не записана: {str(e)[:80]}'
    return rez


def _ne_doshel(x: dict, pochemu: str):
    """Сбой кода или машины после получения формы: брак «не дошёл: …» с моделью без краски (у `ne_provereno` файла быть не может — договор)."""
    d = round(x.get('dollary', 0.0), 4)
    return _model_bez_kraski(x, _otkaz('ne_proshla', f'не дошёл: {pochemu}', chisla={'dollary': d}, dollary=d))


def _brak_s_modelyu(x: dict):
    """Брак по совмещению: в покраску не идёт, но модель остаётся — ровная форма без краски (`glb_syroy`) с пометкой."""
    chisla, brak = _porog(x['forma'])
    d = round(x.get('dollary', 0.0), 4)
    brak.dollary = d
    brak.chisla = {**chisla, 'dollary': d}
    return _model_bez_kraski(x, brak)


# ---------- 5. покраска ----------
def _prezhnyaya_kraska(x: dict) -> str | None:
    """Покрашенная из прошлого запуска — только если форма с тех пор не менялась."""
    p = os.path.join(x['tovar'].papka, 'k3', x['k'] + '.pokr.glb')
    try:
        with open(p + '.json', encoding='utf-8') as f:
            o = json.load(f)
        svoya = o['forma_sha'] == K.sha_fayla(x['forma']) and o.get('seed', SEED_KRASKI) == x.get('seed_kraski', SEED_KRASKI)
        return p if os.path.isfile(p) and svoya else None
    except (OSError, ValueError, KeyError):
        return None


def _zapomnit_krasku(x: dict) -> None:
    p = os.path.join(x['tovar'].papka, 'k3', x['k'] + '.pokr.glb')
    os.makedirs(os.path.dirname(p), exist_ok=True)
    shutil.copyfile(x['pokr'], p)
    with open(p + '.json', 'w', encoding='utf-8') as f:
        json.dump({'forma_sha': K.sha_fayla(x['forma']), 'seed': x.get('seed_kraski', SEED_KRASKI)}, f)


def _metka_bez_sdviga(x: dict) -> str:
    return os.path.join(x['tovar'].papka, 'k3', x['k'] + '.bez-sdviga.json')


def _zerno_ne_to(x: dict, svodki: list) -> str | None:
    """Переделка «другое зерно текстуры»: воркер не назвал зерно или назвал не то (образ без сдвига) → причина словами, и отметка на диске, чтобы за это зерно не платить снова."""
    sdvig = x.get('seed_kraski', SEED_KRASKI) - SEED_KRASKI
    if not sdvig:
        return None
    gotovye = [j for s in svodki for j in s.get('jobs') or [] if j.get('sku') == x['nomer'] and j.get('status') == 'done']
    otvet = (gotovye[-1].get('metrics') or {}).get('tex_seed') if gotovye else None
    if otvet == ZERNO_GRAFA + sdvig:
        return None
    pochemu = f'образ без сдвига зерна: просили зерно графа {ZERNO_GRAFA + sdvig}, воркер назвал {otvet if otvet is not None else "ничего"}'
    p = _metka_bez_sdviga(x)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump({'forma_sha': K.sha_fayla(x['forma']), 'seed': x['seed_kraski'], 'pochemu': pochemu}, f)
    return pochemu


def _uzhe_bez_sdviga(x: dict) -> str | None:
    """За эту форму и это зерно уже заплачено, а сдвига не было → та же причина без нового запуска."""
    try:
        with open(_metka_bez_sdviga(x), encoding='utf-8') as f:
            o = json.load(f)
        return o['pochemu'] if o['forma_sha'] == K.sha_fayla(x['forma']) and o['seed'] == x.get('seed_kraski', SEED_KRASKI) else None
    except (OSError, ValueError, KeyError):
        return None


def _zadanie_otrabotalo(svodki: list, nomer: str) -> bool:
    """Задание покраски этого товара дошло до машины и кончилось (упало, либо группа доработала без файла). Нет сводки (драйвер снят) или задание не запускалось — нет."""
    for s in svodki:
        status = ((s.get('by_sku') or {}).get(nomer) or {}).get('status')
        if status in ('failed', 'done') or (status != 'not_run' and s.get('stopped_by') == 'done'):
            return True
    return False


def _otkaz_zapuska(suf: str, s_nomera: int):
    """Почему запуск этой пачки не пустили (код 75: слот, диск, чужой слот); None — запускали. Список отказов общий для потоков машин — свой ищем по суффиксу."""
    return next((p for cmd, p in PM.OTKAZY[s_nomera:] if suf in cmd and '--stop-only' not in cmd), None)


def _metka_bez_kraski(x: dict) -> str:
    return os.path.join(x['tovar'].papka, 'k3', x['k'] + '.bez-kraski.json')


def _bez_kraski(kontekst, x: dict) -> tuple:
    """→ (сколько оплаченных заданий этой формы и зерна кончились без модели, отметка). Новая дата в `k3_krasit_snova` начинает счёт заново."""
    snova = (_dop(kontekst).get('k3_krasit_snova') or {}).get(x['nomer'])
    try:
        with open(_metka_bez_kraski(x), encoding='utf-8') as f:
            o = json.load(f)
        if o['forma_sha'] == K.sha_fayla(x['forma']) and o['seed'] == x.get('seed_kraski', SEED_KRASKI) and (not snova or o.get('snova') == snova):
            return int(o['raz']), o
    except (OSError, ValueError, KeyError):
        pass
    return 0, {'snova': snova}


def _zhdet_kraski(kontekst, x: dict) -> K.Rezultat:
    """Задание покраски отработало (или уже отрабатывало), а модели нет: это не брак товара (директор 15.12) — «ждёт покраски».
    Платных заданий на одну форму и зерно — не больше BEZ_KRASKI_PREDEL, дальше только по дате в `k3_krasit_snova`."""
    raz, o = _bez_kraski(kontekst, x)
    if not x.get('ne_plachu'):                                        # задание было в этом запуске — записать
        raz += 1
        p = _metka_bez_kraski(x)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            json.dump({'forma_sha': K.sha_fayla(x['forma']), 'seed': x.get('seed_kraski', SEED_KRASKI), 'raz': raz, 'snova': o.get('snova'), 'upalo': x.get('upalo')}, f)
    upalo = x.get('upalo') or o.get('upalo')
    dalshe = (f'сам больше не плачу; вернуть — в dop.json пачки "k3_krasit_snova": {{"{x["nomer"]}": "дата"}}' if raz >= BEZ_KRASKI_PREDEL
              else 'следующий запуск попробует ещё раз')
    try:                                          # договор не даёт ne_provereno файлов в результате, а страница берёт `glb_syroy.glb` из папки товара: форма видна с пометкой «покраски нет» (TG 2944–2949)
        _syraya_kopiya(x)
    except Exception:  # noqa: BLE001 — показ формы важен, но не важнее честного ответа шага
        pass
    d = round(x.get('dollary', 0.0), 4)
    return K.ne_provereno(f'gen к3: ждёт покраски — задание отработало, покраска не вернула модель{f" ({upalo})" if upalo else ""}, {raz}-й раз на эту форму '
                          f'(журнал k3-kraska); {dalshe}', chisla={'dollary': d, 'bez_kraski_raz': raz, 'upalo': upalo or '', 'ne_plachu': raz >= BEZ_KRASKI_PREDEL}, dollary=d)


def _krasit(kontekst, tovary: list, ostatok: float) -> None:
    """Дописывает `x['pokr']` (покрашенный GLB): пачки по машинам параллельно; на Clore (`ploshchadka`) — не больше `clore_mashin` машин.
    `x['zhdet']` — краски нет, потому что машина задание не выполнила: это ожидание ресурса, а не отказ товара."""
    clore = G.na_clore(_dop(kontekst))
    nado = []
    for x in tovary:
        x['pokr'] = _prezhnyaya_kraska(x)
        if not x['pokr']:
            x['bez_sdviga'] = _uzhe_bez_sdviga(x)
            x['ne_plachu'] = _bez_kraski(kontekst, x)[0] >= BEZ_KRASKI_PREDEL
            if not x['bez_sdviga'] and not x['ne_plachu']:
                nado.append(x)
    root = os.path.join(kontekst.papka_progona, 'k3-kraska')
    if nado:
        G.tolko_low(_dop(kontekst), 'k3_tier_kraski')

    def odna(i, pachka):
        for x in pachka:
            x['zhdet'] = True                       # остаётся, если пачка упала по дороге к машине
        suf = G._suffix(pachka[0]['k'], 50 + i)
        metka = K.sha_dannyh({x['nomer']: K.sha_fayla(x['forma']) for x in pachka})[:8]      # другая форма — другая папка: прежняя краска под неё не подставится
        zerno = pachka[0].get('seed_kraski', SEED_KRASKI)
        if zerno != SEED_KRASKI:
            metka += f'-s{zerno}'
        stage, out = _stage(os.path.join(root, f'vhod-{suf}'), pachka), os.path.join(root, f'out-{suf}-{metka}')
        formy = os.path.join(stage, 'forma-k3')
        os.makedirs(formy, exist_ok=True)
        for x in pachka:
            shutil.copyfile(x['forma'], os.path.join(formy, f'{x["k"]}-1024-42-0.clean.glb'))   # имя по правилу драйвера (find_shape), зерно в нём всегда 42
        potolok = max(ostatok, 0.0) * len(pachka) / len(nado)
        if clore:
            potolok = G.potolok_clore(potolok, max(ostatok, 0.0) / len(_porcii(nado, G.clore_mashin(_dop(kontekst)))), kontekst.clore_platno)   # заказы разом — в пределах остатка
        ploshchadka = 'clore' if clore else 'salad'
        klyuchi = ['--model', 'pixal3d-tex', '--image', _dop(kontekst).get('k3_image') or G.obraz_ploshchadki(ploshchadka, 'pixal3d-tex', IMAGE_PAINT), '--seed', str(zerno), '--texture', '2048', '--gpu', KARTA_PAINT,
                   '--inputs', stage, '--shape-dir', formy, '--job-timeout', '25', '--max-min', MAX_MIN, '--ready-min', '45']
        for e in ENV_PAINT:
            klyuchi += ['--worker-env', e]
        klyuchi += G.env_ploshchadki(ploshchadka)
        bylo = len(PM.OTKAZY)
        vsego = _drajver(kontekst, root, suf, klyuchi, pachka, potolok, out, **({'clore': True} if clore else {}))
        otkaz = _otkaz_zapuska(suf, bylo)
        svodki, otkazy = G._svodki(out), G._otkazy(out)
        dolya = vsego / max(1, sum(x['nomer'] not in otkazy for x in pachka))
        for x in pachka:
            if x['nomer'] in otkazy:                      # драйвер товар не взял: это не ожидание машины и не деньги
                x['otkaz_drajvera'], x['zhdet'], x['pokr'] = otkazy[x['nomer']], False, None
                continue
            x['zhdet'] = not _zadanie_otrabotalo(svodki, x['nomer'])
            x['upalo'] = next((z['fail_class'] for s in svodki if (z := (s.get('by_sku') or {}).get(x['nomer']) or {}).get('fail_class')), None)
            x['otkaz'] = otkaz if x['zhdet'] else None
            x['net_mashiny'] = x['zhdet'] and any(s.get('stopped_by') == 'no_machine' for s in svodki)
            x['dollary'] += dolya
            if clore:
                x['dollary_clore'] = x.get('dollary_clore', 0.0) + dolya
            hits = sorted(glob.glob(os.path.join(out, x['k'] + '-*.glb')))
            x['pokr'] = hits[-1] if hits else None
            if x['pokr']:
                x['bez_sdviga'] = _zerno_ne_to(x, svodki)
                if x['bez_sdviga']:
                    x['pokr'] = None                          # краска та же, что в прошлой попытке: в кэш переделки не кладём
                else:
                    _zapomnit_krasku(x)
        return vsego
    for z in sorted({x.get('seed_kraski', SEED_KRASKI) for x in nado}):     # зерно задаётся на запуск драйвера — переделки идут своими пачками
        _po_mashinam(kontekst, [x for x in nado if x.get('seed_kraski', SEED_KRASKI) == z], odna, G.clore_mashin(_dop(kontekst)) if clore else None)


# ---------- 6. в комнату ----------
def _v_komnatu(x: dict):
    chisla, brak = _porog(x['forma'])
    if brak and not x.get('godna'):
        return _brak_s_modelyu(x)
    if x.get('godna'):
        chisla['reshil'] = ('решил директор: форма годна, красим' + (f' (мерка: {brak.prichina})' if brak else ''))[:400]
    tovar = x['tovar']
    dst = tovar.novyj_put('glb_syroy')
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    r = Z.v_komnatu(x['pokr'], x['forma'], dst)
    if not r['ok']:
        d = round(x.get('dollary', 0.0), 4)
        return _model_bez_kraski(x, _otkaz('ne_proshla', 'возврат в комнату: ' + r['prichina'], chisla={**chisla, 'dollary': d}, dollary=d))
    d = round(x.get('dollary', 0.0), 4)
    chisla.update(nevyazka_osej=r['nevyazka'], sha_glb_syroy=K.sha_fayla(dst)[:16], dollary=d, shvy=x.get('shvy', ''))
    if x.get('postanovka'):
        chisla['postanovka'] = x['postanovka']
    gen = {'graf_sha': GRAF, 'vesa': 'TencentARC/Pixal3D', 'vetka': 'hunyuan-forma + pixal3d-mv-texturing', 'seed': 12345, 'kamera': 'mv-config', 'gpu': KARTA_PAINT,
           'zapros_sha': K.sha_dannyh({'glb': K.sha_fayla(x['pokr']), 'forma': K.sha_fayla(x['forma'])})}
    return K.Rezultat(status='proshla', vyhod={'glb_syroy': dst}, pasport={'gen': gen}, chisla=chisla, dollary=d)


bez_mashiny = KD.est                                                            # run.py: таким товарам ни --suho, ни потолок денег не помеха


def _podgotovit(t, kontekst):
    """Вход товара для машины или готовый `Rezultat` (модель кодом, нет входа, брак по совмещению)."""
    if getattr(t, 'papka', None) and KD.est(t):                                  # зеркало, картина: модель кодом, машина не нужна
        return KD.model(t, kontekst)
    nomer, k = t.nomer, t.nomer.replace(':', '_', 1)
    forma, pokr = _put(kontekst, 'k3_forma', nomer), _put(kontekst, 'k3_glb', nomer)
    seed, var = _variant(t)
    x = {'tovar': t, 'nomer': nomer, 'k': k, 'dollary': 0.0, 'forma': None, 'pokr': None, 'seed': seed, 'var': var,
         'seed_kraski': SEED_KRASKI + PUT.popytka_tovara(t).get('seed_tex', 0)}
    if var:                                                                     # переделка: заранее заготовленные форма и краска первой попытки не годятся
        forma = pokr = None
    if x['seed_kraski'] != SEED_KRASKI:                                        # другое зерно текстуры: форма та же, готовая краска не годится
        pokr = None
    if forma and os.path.isfile(forma + '.poza.json'):
        x['forma'] = forma
        x['godna'] = _godna(kontekst, nomer, forma)
        _dopusk(kontekst, x)
        if _porog(forma)[1] and not x['godna']:
            return _brak_s_modelyu(x)
        if pokr and os.path.isfile(pokr):
            x['pokr'] = pokr
            try:
                x['rgba'] = t.fayl('rgba')
            except K.NetFayla as e:
                return K.ne_provereno(f'gen к3: нет вырезки — позу формы со стороны перемерить нечем: {str(e)[:150]}')
            return x if x['godna'] else (_po_staroj_merke(x) or x)               # готовая краска не повод пропустить мерку
    try:
        x['rgba'] = t.fayl('rgba')
        with open(os.path.join(_dop(kontekst).get('vyrezki') or '', 'inputs.json'), encoding='utf-8') as f:
            x['row'] = PUT.stroka_popytki(t, json.load(f)[nomer], x['rgba'])
    except (K.NetFayla, OSError, ValueError, KeyError) as e:
        return K.ne_provereno(f'gen к3: нет вырезки или строки товара в inputs.json: {str(e)[:150]}')
    if os.path.isfile(x['rgba']) and x['row'].get('input_png_sha256') not in (None, K.sha_fayla(x['rgba'])):
        return K.ne_provereno('gen к3: вырезка шага put не та, на которую выписана метка в inputs.json (к3 берёт один кадр — нужен obhod в --dop)')
    if x['forma'] and os.path.isfile(x['rgba']):                                 # форма со стороны — та же проверка мерки, что у своего кэша
        return x if x.get('godna') else (_po_staroj_merke(x) or x)
    return x


def _sled_v_zhurnal(x: dict) -> None:
    """Полный след ошибки — в k3.log товара: в паспорт идёт только строка, и место падения терялось."""
    try:
        papka = os.path.join(x['tovar'].papka, 'k3', x['var'])
        os.makedirs(papka, exist_ok=True)
        with open(os.path.join(papka, 'k3.log'), 'a', encoding='utf-8') as f:
            f.write(traceback.format_exc())
    except (OSError, AttributeError, KeyError):
        pass


def _odna_poza(kontekst, x: dict):
    try:
        if not x['hy']:
            pochemu = ('потолок денег конвейера — форма на Salad не заказана (число — rules/konvejery-75.json)' if x.get('net_deneg')
                       else 'форма Hunyuan не получена (журнал k3-forma)')
            return K.ne_provereno(f'gen к3: {pochemu}', dollary=round(x['dollary'], 4))
        otkaz = _ustavit(kontekst, x)
        if otkaz is None:
            _dopusk(kontekst, x)
        if otkaz is None and _porog(x['forma'])[1]:
            return _brak_s_modelyu(x)
        return otkaz
    except Exception as e:  # noqa: BLE001 — сбой одного товара не роняет пачку
        _sled_v_zhurnal(x)
        return _ne_doshel(x, f'gen к3: {type(e).__name__}: {str(e)[:180]}')


def _zhdal(tovar) -> tuple:
    """→ (сколько ожиданий машины подряд, время первого) по записи gen паспорта. Любой другой итог, в том числе «не дошёл», начинает счёт заново."""
    z = P.Pasport.otkryt(tovar.papka, tovar.nomer).zapis('gen') or {}
    ch = (z.get('chisla') or {}) if z.get('status') == 'ne_provereno' else {}
    return int(ch.get('zhdet_raz') or 0), int(ch.get('zhdet_s') or 0)


def _bez_mashiny(x: dict, tovar) -> K.Rezultat:
    """Машина задание не выполнила: ждём; долго и много раз — «не дошёл» со способом вернуть."""
    d = round(x.get('dollary', 0.0), 4)
    raz, s = _zhdal(tovar)
    teper = int(time.time())
    raz, s = raz + 1, s or teper
    if raz >= ZHDET_PREDEL and teper - s >= ZHDET_MIN_S:
        r = _ne_doshel(x, f'машин не было: {raz} раз подряд за {(teper - s) // 3600} ч, сам больше не прошу; вернуть — в dop.json пачки '
                          f'"k3_zhdat_snova": {{"{x["nomer"]}": "дата"}}; ключ k3_zhdat_snova не удалять: удаление = платный повтор gen; второй повтор — новой датой')
    else:
        r = K.ne_provereno(f'gen к3: ждёт ресурса ({raz}-й раз подряд) — машина задание покраски не выполнила (нет машины или драйвер снят), это не брак (журнал k3-kraska)',
                           chisla={'dollary': d}, dollary=d)
    if x.get('net_mashiny'):                       # те же слова, что у остальных конвейеров: по ним видно «нет машины» (замена на Clore, «ждёт ресурса»)
        r.prichina = f'{r.prichina}; группа остановлена: no_machine'
    r.chisla = {**r.chisla, 'zhdet_raz': raz, 'zhdet_s': s}
    return r


def _ne_pustili(x: dict, tovar) -> K.Rezultat:
    """Запуск не пустили — машину не заказывали: «ждёт ресурса», счёт «машин не было» переписан из прежней записи без роста и без сброса."""
    raz, s = _zhdal(tovar)
    d = round(x.get('dollary', 0.0), 4)
    r = PM.zhdet(f'покраска не запускалась — {x["otkaz"]}')
    r.chisla, r.dollary = {'dollary': d, 'zhdet_raz': raz, 'zhdet_s': s}, d
    return r


def _otkaz_drajvera(x: dict) -> K.Rezultat:
    d = round(x.get('dollary', 0.0), 4)
    return K.ne_provereno(f'gen к3: otkaz_drajvera: {x["otkaz_drajvera"]}', chisla={'dollary': d, 'prichina_kod': 'otkaz_drajvera'}, dollary=d)


def run_paket(tovary: list, kontekst: K.Kontekst) -> dict:
    """→ {номер: Rezultat}. Сбой машины или кода — `ne_provereno` с причиной (это не брак товара)."""
    rez, novye, krasit, gotovye = {}, [], [], []
    try:
        G.na_clore(_dop(kontekst))                     # опечатка в площадке — отказ до платных форм
    except ValueError as e:
        return {t.nomer: _otkaz('ne_provereno', str(e)) for t in tovary}
    for t in tovary:
        x = _podgotovit(t, kontekst)
        if isinstance(x, K.Rezultat):
            rez[t.nomer] = x
        elif x['pokr']:
            gotovye.append(x)
        else:
            (krasit if x['forma'] else novye).append(x)
    ostatok = max(kontekst.ostatok(), 0.0) if (novye or krasit) else 0.0
    if novye:
        ostatok -= _formy_hy(kontekst, novye, ostatok)
        for x in [x for x in novye if x.get('otkaz_drajvera')]:
            rez[x['nomer']] = _otkaz_drajvera(x)
        novye = [x for x in novye if not x.get('otkaz_drajvera')]
        with ThreadPoolExecutor(max_workers=max(1, int(_dop(kontekst).get('k3_yader', YADER)))) as ex:
            for x, otkaz in zip(novye, ex.map(lambda x: _odna_poza(kontekst, x), novye)):
                if otkaz:
                    rez[x['nomer']] = otkaz
                else:
                    krasit.append(x)
    if krasit:
        _krasit(kontekst, krasit, ostatok)
    for x in krasit:
        if x.get('otkaz_drajvera'):
            rez[x['nomer']] = _otkaz_drajvera(x)
        elif x.get('bez_sdviga'):
            d = round(x.get('dollary', 0.0), 4)
            rez[x['nomer']] = K.ne_provereno(f'gen к3: {x["bez_sdviga"]}; повторно за это зерно не плачу', chisla={'dollary': d}, dollary=d)
        elif not x.get('pokr') and x.get('otkaz'):
            rez[x['nomer']] = _ne_pustili(x, next(t for t in tovary if t.nomer == x['nomer']))
        elif not x.get('pokr') and x.get('zhdet'):
            d = round(x.get('dollary', 0.0), 4)
            rez[x['nomer']] = _bez_mashiny(x, next(t for t in tovary if t.nomer == x['nomer']))
        elif not x.get('pokr'):
            rez[x['nomer']] = _zhdet_kraski(kontekst, x)
        else:
            gotovye.append(x)
    for x in gotovye:
        try:
            rez[x['nomer']] = _v_komnatu(x)
        except Exception as e:  # noqa: BLE001
            rez[x['nomer']] = _ne_doshel(x, f'gen к3: возврат в комнату: {type(e).__name__}: {str(e)[:180]}')
    for x in krasit:
        rez[x['nomer']].dollary_clore = min(round(x.get('dollary_clore', 0.0), 4), rez[x['nomer']].dollary)
    return rez


def run(tovar, kontekst):
    return run_paket([tovar], kontekst)[tovar.nomer]
