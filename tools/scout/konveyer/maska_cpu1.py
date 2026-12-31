"""Z2807 · ПОСТАВЩИК ВЫРЕЗКИ «cpu1» для `cutout_sync` (`provider: "cpu1"` в `rules/cutout-provider.json`; план v2 `T-20261231-z2515x/plan-v2.md`, проба Z2790: IoU медиана 0,997
на 11 настоящих кадрах, 18–24 с на кадр). РУБИЛЬНИК ВЫКЛЮЧЕН: по умолчанию `provider = "fal"`, этот модуль ничего не запускает и не трогает.

ФОРМА. pakardev сама качает фото (`fetch`: cpu1 в магазины не ходит), сверяет sha256 с карточкой и кладёт пачку (≤ `foto_v_pachke`, ~1,5 МБ) в tar на stdin команды
`na-azure`-пути (`tools/ops/azure_run.py --azure`, копия кода на cpu1 по SHA). На cpu1 `uzel` читает tar, сверяет sha256 каждого кадра с именем, считает маску
`cutout_one.mask_cpu` (BiRefNet, float32, закреплённая ревизия) и печатает в stdout строки `CPU1 {json}`: sha256, размер кадра, PNG-маска (L, base64), ОТПЕЧАТОК ВЕСОВ
(ревизия + sha256 каждого файла снимка в кэше HF). pakardev принимает пачку, только если отпечаток = `rules/cutout-provider.json: otpechatok`; иначе вся пачка отвергнута и
ставится stop-файл (снимает человек). Чужой размер/хеш у одного кадра — отказ этого кадра.

FAIL-CLOSED. cpu1 недоступна (код 125/126), ответа нет, отпечаток не закреплён или не тот, stop-файл, режим выключен → кадр НЕ вырезан и НЕ уходит молча в fal («ждёт следующего дня»,
`WARN:cutout:` в журнал). «Недоступна» = масок нет вовсе, а не 10 отказов подряд (урок Z1648: ложный стоп 30.12 18:38): отказ кадров считается только по КАДРАМ, на которые cpu1 ответила.
`zapas_fal` в правилах — задел: пока код его не читает (жёстко false), fal не используется никогда.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
REPO = os.path.abspath(os.path.join(SCOUT, '..', '..'))
for _p in (HERE, SCOUT, os.path.join(SCOUT, 'salad')):
    if _p not in sys.path:
        sys.path.append(_p)

RULES = os.path.join(SCOUT, 'rules', 'cutout-provider.json')
PY_CPU1 = '/home/remlab/venvs/scout/bin/python'
PREFIKS = 'CPU1 '
RC_NEDOSTUPNA = (125, 126)
GRANICY = {'foto_v_pachke': 50, 'protsessov': 2, 'potoki': 8, 'timeout_shaga_min': 90}       # жёстко: правило может быть только строже
UMOLCHANIYA = {'provider': 'fal', 'glass_like': 'net', 'zapas_fal': False, 'otpechatok': '', 'otkazov_podryad_max': 10,
               'stop_file': '~/scout-scenes/cutout-cpu1.stop', **GRANICY}
RAZRESHENNYE = {'provider': ('fal', 'cpu1'), 'glass_like': ('net', 'glaz', 'выкл')}
MASKI: dict[str, bytes] = {}        # sha256 фото → PNG маски (L), принятая в этом прогоне
GLAZ_FLAG: dict[str, str] = {}      # sha256 фото → 'glaz': вырезка нужна человеку на листе (`cutout_sync.one` кладёт `glaz_flag` в metrics)


class MaskaNeDoshla(RuntimeError):
    """Для этого кадра маски cpu1 нет — отказ одного кадра."""


class Stop(RuntimeError):
    """Остановить ВЕСЬ прогон (stop-файл, режим выключен): `cutout_sync` превращает в `FatalBackend`."""


def pravila(put: str | None = None) -> dict:
    """Нет файла, битый JSON, чужой тип/значение, граница мягче кода, `zapas_fal=true` → всё по умолчанию, то есть ВЫКЛЮЧЕНО (`provider = fal`)."""
    try:
        r = json.load(open(put or os.environ.get('CUTOUT_PROVIDER_RULES') or RULES, encoding='utf-8'))
        p = {k: (r[k] if k in r else v) for k, v in UMOLCHANIYA.items()}
        assert all(type(p[k]) is type(v) for k, v in UMOLCHANIYA.items())      # bool не подменяет int и наоборот
        assert all(p[k] in RAZRESHENNYE[k] for k in RAZRESHENNYE)
        assert all(0 < p[k] <= GRANICY[k] for k in GRANICY) and p['otkazov_podryad_max'] > 0
        assert p['zapas_fal'] is False
        return p
    except Exception:  # noqa: BLE001 — fail-closed
        return dict(UMOLCHANIYA)


def vklyucheno(p: dict) -> bool:
    return p['provider'] == 'cpu1' and os.environ.get('CUTOUT_CPU1') != '0'


def _put(p: dict) -> str:
    return os.path.expanduser(p['stop_file'])


def stop_est(p: dict) -> bool:
    return os.path.exists(_put(p))


def stop_postavit(p: dict, prichina: str) -> None:
    os.makedirs(os.path.dirname(_put(p)), exist_ok=True)
    open(_put(p), 'w', encoding='utf-8').write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {prichina}\n')


# ---------- pakardev: пачка ----------

def paket_tar(kadry: dict[str, bytes]) -> bytes:
    """tar на stdin узла: `<sha256>.img` = байты кадра."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode='w') as t:
        for s, raw in kadry.items():
            ti = tarfile.TarInfo(s + '.img')
            ti.size = len(raw)
            t.addfile(ti, io.BytesIO(raw))
    return buf.getvalue()


def zapusk_cpu1(tar: bytes, p: dict) -> tuple[int, str]:
    """Пачка на cpu1 через `tools/ops/azure_run.py --azure` (то же, что `na-azure`), tar — в stdin; → (код, stdout). 125/126 — cpu1 недоступна/отказ (на pakardev не считаем)."""
    ops = os.path.join(REPO, 'tools', 'ops')
    if ops not in sys.path:
        sys.path.append(ops)
    import azure_run as AR
    okno = os.environ.get('REMLAB_OKNO') or os.path.basename(REPO)
    t = int(p['timeout_shaga_min']) * 60
    try:
        kor = AR.dostavit(okno, REPO)                  # копия кода на cpu1 по SHA; отказ окна/папки — Otkaz (126), cpu1 не ответила — RuntimeError (125)
    except AR.Otkaz as x:
        print(f'maska_cpu1: azure_run отказал — {x}', file=sys.stderr)
        return 126, ''
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as x:
        print(f'maska_cpu1: cpu1 недоступна — {x}', file=sys.stderr)
        return 125, ''
    # tar идёт в stdin самой команды: через `azure_run --azure` нельзя — его подготовительные ssh съедают stdin
    cmd = f'timeout -k 10s {t}s {PY_CPU1} -B tools/scout/konveyer/maska_cpu1.py uzel --protsessov {int(p["protsessov"])} --potoki {int(p["potoki"])}'
    try:
        r = subprocess.run(AR.CPU1 + [AR.komanda_cpu1(cmd, kor)], input=tar, stdout=subprocess.PIPE, check=False, timeout=t + 120)    # stderr — в журнал ночи как есть
        return r.returncode, r.stdout.decode('utf-8', 'replace')
    except (OSError, subprocess.TimeoutExpired):
        return 125, ''
    finally:
        AR.snyat_kopiyu(okno, kor)                     # диск cpu1 не копит копии (Z2298)


def razobrat(vyvod: str) -> list[dict]:
    """Строки `CPU1 {json}` из stdout узла; прочее (журнал ssh, предупреждения) и битый JSON пропускаются."""
    out = []
    for ln in (vyvod or '').splitlines():
        if not ln.startswith(PREFIKS):
            continue
        try:
            d = json.loads(ln[len(PREFIKS):])
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def prinyat(otvety: list[dict], poslano: dict[str, tuple[int, int]], p: dict) -> tuple[dict[str, bytes], list[str], str]:
    """Ответы узла по пачке → (принятые маски {sha: PNG}, хеши кадров, на которые узел ответил отказом, причина отвержения ВСЕЙ пачки или '').
    Вся пачка отвергается, если у ОК-ответа отпечаток весов не равен закреплённому (веса не те). Кадр отвергается, если sha не из пачки, размер маски/кадра не тот или PNG не L."""
    from PIL import Image
    gotovo: dict[str, bytes] = {}
    otkazy: list[str] = []
    for d in otvety:
        s = d.get('sha256')
        if d.get('tip') != 'maska' or s not in poslano:
            continue
        if d.get('itog') != 'ok':
            otkazy.append(s)
            continue
        if d.get('otpechatok') != p['otpechatok']:
            return {}, [], f'отпечаток весов {str(d.get("otpechatok"))[:12]}… не равен закреплённому {p["otpechatok"][:12]}… — пачка отвергнута'
        try:
            png = base64.b64decode(d['png'], validate=True)
            with Image.open(io.BytesIO(png)) as m:
                m.load()
                assert m.mode == 'L' and m.size == poslano[s] and [d.get('w'), d.get('h')] == list(poslano[s])
        except Exception:  # noqa: BLE001 — битый/чужой ответ по кадру = отказ кадра
            otkazy.append(s)
            continue
        gotovo[s] = png
    return gotovo, otkazy, ''


def podgotovit(jobs: list, fetch, p: dict | None = None, kartochki=None, zapusk=None, slot: str = '', sejchas=time.time) -> tuple[list, list[str]]:
    """Пакеты масок до вырезки. `jobs` — работы `cutout_sync` `(sku, роль, адрес, sha)`; `fetch(url) → bytes`; `kartochki(skus) → {sku: {'name','material'}}` (нет — только роль).
    → (работы, у которых маска принята и не стекло; строки причин для журнала `WARN:cutout:`). Выключено / stop-файл / нет отпечатка → ([], причина)."""
    from cutout_glaz import trebuet_glaza, uroven
    p = p or pravila()
    why: list[str] = []
    if not vklyucheno(p):
        return [], ['cpu1 выключен (rules/cutout-provider.json: provider=fal)']
    if stop_est(p):
        return [], [f'stop-файл {_put(p)} — снимает человек']
    if not p['otpechatok']:
        return [], ['отпечаток весов не закреплён (rules/cutout-provider.json: otpechatok) — пачка не отправляется']
    kart = (kartochki or (lambda s: {}))([j[0] for j in jobs]) or {}

    def karta(j):
        return {'role': j[1], **(kart.get(j[0]) or {})}
    k_otpravke, k_flag = [], {}
    for j in jobs:                                                                  # стекло — ДО отправки
        u = uroven(karta(j), p['glass_like'])
        if u == 'net':
            why.append(f'glass_like {j[0]} ({j[1]}): стекло/зеркало — на cpu1 не режем (fal или глаз человека)')
            continue
        if u == 'glaz':
            k_flag[j[3]] = 'glaz'
        k_otpravke.append(j)
    uniq = list(dict.fromkeys((j[3], j[2]) for j in k_otpravke))
    konec = sejchas() + p['timeout_shaga_min'] * 60
    podryad, zapusk = 0, zapusk or zapusk_cpu1
    for i in range(0, len(uniq), p['foto_v_pachke']):
        if sejchas() >= konec:
            why.append(f'время шага {p["timeout_shaga_min"]} мин вышло — остальные кадры ждут следующего дня')
            break
        kadry: dict[str, bytes] = {}
        for s, url in uniq[i:i + p['foto_v_pachke']]:
            try:
                raw = fetch(url)
            except Exception as e:  # noqa: BLE001 — фото не скачалось = ждёт следующего дня
                why.append(f'фото {s[:8]} не скачалось ({type(e).__name__})')
                continue
            if hashlib.sha256(raw).hexdigest() == s:
                kadry[s] = raw
            else:
                why.append(f'фото {s[:8]}: байты другие (sha не тот) — на cpu1 не отправляю')
        if not kadry:
            continue
        from PIL import Image
        razmery = {s: Image.open(io.BytesIO(r)).size for s, r in kadry.items()}
        kod, vyvod = zapusk(paket_tar(kadry), p)
        otvety = razobrat(vyvod)
        if kod in RC_NEDOSTUPNA or not any(d.get('tip') == 'maska' for d in otvety):
            why.append(f'cpu1: масок нет (код {kod}: недоступна, отказ запуска или узел не ответил) — в отказы кадров не считаю, fal не зову, остальные кадры ждут')
            break
        gotovo, otkazy, vsya = prinyat(otvety, razmery, p)
        if vsya:
            stop_postavit(p, vsya)
            why.append(f'cpu1: {vsya}; stop-файл поставлен')
            return [], why
        MASKI.update(gotovo)
        podryad = (0 if gotovo else podryad) + len(otkazy)
        if podryad >= p['otkazov_podryad_max']:
            stop_postavit(p, f'{podryad} отказов кадров подряд от cpu1')
            why.append(f'cpu1: {podryad} отказов кадров подряд — stop-файл поставлен')
            break
    gotovye = []
    kart2 = (kartochki or (lambda s: {}))([j[0] for j in k_otpravke if j[3] in MASKI]) or {}       # и ещё раз при получении маски
    for j in k_otpravke:
        if j[3] not in MASKI:
            continue
        u2 = uroven({'role': j[1], **(kart2.get(j[0]) or {})}, p['glass_like'])
        if u2 == 'net':
            MASKI.pop(j[3], None)
            why.append(f'glass_like {j[0]} ({j[1]}): при получении маски карточка — стекло, маска отброшена')
            continue
        if k_flag.get(j[3]) or u2 == 'glaz':
            GLAZ_FLAG[j[3]] = 'glaz'
            why.append(f'glass_like {j[0]} ({j[1]}): режем, результат — человеку на лист (glaz_flag)')
        gotovye.append(j)
    return gotovye, why


def maska(raw: bytes):
    """`BACKENDS['cpu1']`: RGBA — цвета фото и альфа маски cpu1 (как `mask_fal`). Нет маски → `MaskaNeDoshla`; stop-файл → `Stop`."""
    from PIL import Image
    p = pravila()
    if stop_est(p):
        raise Stop(f'stop-файл {_put(p)}')
    png = MASKI.get(hashlib.sha256(raw).hexdigest())
    if not png:
        raise MaskaNeDoshla('маски cpu1 для этого фото нет')
    src = Image.open(io.BytesIO(raw)).convert('RGB')
    alpha = Image.open(io.BytesIO(png)).convert('L')
    if alpha.size != src.size:
        alpha = alpha.resize(src.size, Image.LANCZOS)
    out = src.convert('RGBA')
    out.putalpha(alpha)
    return out


# ---------- на cpu1 ----------

def otpechatok_vesov() -> str | None:
    """Отпечаток закреплённой ревизии BiRefNet: sha256 каждого файла снимка в кэше HF (веса и код) → `cutout_origin.weights_fingerprint`. Снимка нет → None."""
    import cutout_origin as COR
    hub = os.environ.get('HF_HUB_CACHE') or os.path.join(os.environ.get('HF_HOME') or os.path.expanduser('~/.cache/huggingface'), 'hub')
    d = os.path.join(hub, 'models--' + COR.BIREFNET_REPO.replace('/', '--'), 'snapshots', COR.BIREFNET_REVISION)
    if not os.path.isdir(d):
        return None
    files = {}
    for n in sorted(os.listdir(d)):
        f = os.path.join(d, n)
        if os.path.isfile(f):
            h = hashlib.sha256()
            with open(f, 'rb') as fh:
                for blok in iter(lambda: fh.read(1 << 22), b''):
                    h.update(blok)
            files[n] = h.hexdigest()
    return COR.weights_fingerprint(files) if files else None


def _vyvod(d: dict) -> None:
    print(PREFIKS + json.dumps(d, ensure_ascii=False), flush=True)


def _posch(raw: bytes) -> dict:
    """Один кадр: маска `mask_cpu` → PNG (L). Сбой кадра — `itog=sboj`, остальные идут дальше."""
    t0 = time.time()
    r = {'tip': 'maska', 'sha256': hashlib.sha256(raw).hexdigest(), 'itog': 'sboj'}
    try:
        from PIL import Image
        import cutout_one as CO1
        src = Image.open(io.BytesIO(raw)).convert('RGB')
        buf = io.BytesIO()
        CO1.mask_cpu(src).getchannel('A').save(buf, 'PNG')
        r.update(itog='ok', w=src.width, h=src.height, png=base64.b64encode(buf.getvalue()).decode('ascii'))
    except Exception as e:  # noqa: BLE001
        r['pochemu'] = f'{type(e).__name__}: {str(e)[:160]}'
    r['sek'] = round(time.time() - t0, 2)
    return r


def uzel(potok, protsessov: int = 1, potoki: int = 8) -> int:
    """На cpu1: tar со стандартного ввода → маски. Имя члена `<sha256>.img` должно совпасть с хешем байтов, иначе `itog=moved`."""
    os.environ['THREADS'] = str(potoki)
    otp = otpechatok_vesov()
    if not otp:
        _vyvod({'tip': 'oshibka', 'pochemu': 'снимка весов закреплённой ревизии в кэше HF нет'})
        return 3
    _vyvod({'tip': 'otpechatok', 'otpechatok': otp})
    kadry = []
    with tarfile.open(fileobj=potok, mode='r|') as t:
        for m in t:
            f = t.extractfile(m)
            if f is not None and m.name.endswith('.img'):
                kadry.append((m.name[:-4], f.read()))
    ok = [raw for s, raw in kadry if hashlib.sha256(raw).hexdigest() == s]
    for s, raw in kadry:
        if hashlib.sha256(raw).hexdigest() != s:
            _vyvod({'tip': 'maska', 'sha256': s, 'itog': 'moved'})
    if protsessov > 1 and len(ok) > 1:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=protsessov) as ex:
            rezultaty = ex.map(_posch, ok)
            for r in rezultaty:
                r['otpechatok'] = otp
                _vyvod(r)
    else:
        for raw in ok:
            r = _posch(raw)
            r['otpechatok'] = otp
            _vyvod(r)
    return 0


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)

    def opt(n, d):
        return int(a[a.index(n) + 1]) if n in a else d
    if a and a[0] == 'uzel':
        return uzel(sys.stdin.buffer, opt('--protsessov', 1), opt('--potoki', 8))
    if a and a[0] == 'otpechatok':                  # на cpu1: один раз узнать отпечаток, закрепить в rules/cutout-provider.json
        o = otpechatok_vesov()
        print(o or 'нет снимка весов')
        return 0 if o else 3
    print(__doc__.split('\n')[0])
    return 2


if __name__ == '__main__':
    sys.exit(main())
