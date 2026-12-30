"""Z497 · РЕЖИМ «ФОТО → МАСКА» НА SALAD для `cutout_sync` (`CUTOUT_BACKEND=salad`; слово владельца TG 1221: «на Salad», fal не пополняем; план — Z495).

ФОРМА. Не по одному фото, а пакетом на ОДНУ машину Salad (тариф low): `cutout_sync.main` отдаёт сюда список «хеш фото, адрес» → `zadanie` пишет задание
для `tools/ops/salad_recount.py` (тот же образ и контрольное задание, что у `vyrezka_salad`) → узел (`uzel`) качает фото, сверяет sha256, считает маску BiRefNet на видеокарте
(fp32, TF32 выключен; веса сверяются с отпечатком закреплённой ревизии — `vyrezka_salad.na_karte`), кладёт `<хеш>.png` (альфа, режим L, размер фото) и `<хеш>.json` →
`svesti` принимает только маски с нужным отпечатком весов → `cutout_sync.mask_salad` отдаёт RGBA (цвета фото + альфа), как `mask_fal`. Дальше всё как у fal: цепочка, кэш вырезок
`<хеш>.png`, запись в `photo_assessment` (только метка `backend` = salad).

ВЫКЛЮЧЕНО по умолчанию (`rules/maska-salad.json`: `vklyucheno=false`; `MASKA_SALAD=0` гасит и при true). Реальный запуск — только `MASKA_SALAD_APPLY=1` и `obraz` (по digest): без них
`zapusk_recount` — сухой прогон `salad_recount` (бесплатно). Деньги: одна машина, потолок на шаг и на слот (жёсткие границы кода ниже: правило их превысить не может), нет машины
`net_mashiny_min` мин → стоп, `otkazov_podryad_max` отказов фото подряд ОТ ЗАПУЩЕННОГО УЗЛА → stop-файл (снимает только человек), stop-файл — стоп на любом шаге.
Фото, которое узел не обрабатывал (не запускался, запуск отклонён сторожем, нет машины — нет `<хеш>.json` в ответе), отказом не считается: пометка и причина в счётчике
(`ne_zapuskalsya`, `prichina_ne_zapuska`), stop-файла нет (Z1648: ложный стоп Z1637 30.12 18:38 — сторож отказал до запуска узла, а код принял это за 10 отказов фото).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.dirname(HERE)
REPO = os.path.abspath(os.path.join(SCOUT, '..', '..'))
for _p in (REPO, SCOUT, os.path.join(SCOUT, 'salad'), HERE):   # REPO — для `tools.scout.…` в na_uzle: на узле запуск файлом из чужой папки (Z1649)
    if _p not in sys.path:
        sys.path.append(_p)

RULES = os.path.join(SCOUT, 'rules', 'maska-salad.json')
KOD_NA_UZLE = '/opt/maska-kod'
KOD_PUTI = ('tools/scout', ':(exclude)tools/scout/tests', ':(exclude)tools/scout/runpod', ':(exclude)tools/scout/flat215-demo')
GRANICY = {'mashin': 1, 'potolok_shag_usd': 0.5, 'potolok_slot_usd': 1.0, 'net_mashiny_min': 30}       # жёстко: правило может быть только строже
UMOLCHANIYA = {'vklyucheno': False, 'tarif': 'low', 'obraz': '', 'foto_v_zadanii': 50, 'foto_za_zapusk': 400, 'timeout_min': 45, 'otkazov_podryad_max': 10,
               'stop_file': '~/scout-scenes/maska-salad.stop', 'schetchik_file': '~/scout-scenes/maska-salad-schetchik.json', **GRANICY}
MASKI: dict[str, str] = {}          # sha256 байтов фото → путь к принятой маске (в памяти одного прогона)


class MaskaNeDoshla(RuntimeError):
    """Для этого фото маски Salad нет (машина не дала, узел отказал, веса не те) — отказ одного фото, как сбой fal."""


class Stop(RuntimeError):
    """Остановить ВЕСЬ прогон (stop-файл, лимиты, режим выключен): `cutout_sync` превращает в `FatalBackend`."""


def pravila(put: str | None = None) -> dict:
    """Правила режима; нет файла, битый JSON, чужой тип, значение мягче границы кода → всё по умолчанию, то есть ВЫКЛЮЧЕНО."""
    try:
        r = json.load(open(put or os.environ.get('MASKA_SALAD_RULES') or RULES, encoding='utf-8'))
        p = {k: (r[k] if k in r else v) for k, v in UMOLCHANIYA.items()}
        assert all(isinstance(p[k], type(v)) or (isinstance(v, float) and isinstance(p[k], int)) for k, v in UMOLCHANIYA.items())
        assert p['mashin'] == 1 and p['tarif'] == 'low'
        assert all(0 < p[k] <= GRANICY[k] for k in GRANICY)
        return p
    except Exception:  # noqa: BLE001 — fail-closed
        return dict(UMOLCHANIYA)


def vklyucheno(p: dict) -> bool:
    return p['vklyucheno'] is True and os.environ.get('MASKA_SALAD') != '0'


def _put(p: dict, k: str) -> str:
    return os.path.expanduser(p[k])


def stop_est(p: dict) -> bool:
    return os.path.exists(_put(p, 'stop_file'))


def stop_postavit(p: dict, prichina: str) -> None:
    os.makedirs(os.path.dirname(_put(p, 'stop_file')), exist_ok=True)
    open(_put(p, 'stop_file'), 'w', encoding='utf-8').write(f'{time.strftime("%Y-%m-%d %H:%M:%S")} {prichina}\n')


def schetchik(p: dict) -> dict:
    try:
        return json.load(open(_put(p, 'schetchik_file'), encoding='utf-8'))
    except (OSError, ValueError):
        return {'podryad': 0, 'vsego_otkazov': 0, 'slot': '', 'potracheno_verh': 0.0}


def uchest(p: dict, itogi: list, slot: str, cap: float, prichina: str = '') -> dict:
    """Счётчик отказов и верхняя оценка трат слота. Подряд ≥ `otkazov_podryad_max` → stop-файл.
    `itogi`: True — маска принята; False — отказ фото ОТ ЗАПУЩЕННОГО УЗЛА (фото не скачалось, sha не тот, веса не те); None — узел это фото не обработал
    (не запускался, запуск отклонён сторожем, нет машины): в счёт отказов подряд НЕ идёт и серию не обрывает (Z1648, ложный стоп Z1637 30.12 18:38).
    Такие фото пишутся отдельно (`ne_zapuskalsya`) с причиной последнего раза (`prichina_ne_zapuska`)."""
    s = schetchik(p)
    if s.get('slot') != slot:
        s.update(slot=slot, potracheno_verh=0.0)
    for ok in itogi:
        if ok is None:
            s['ne_zapuskalsya'] = s.get('ne_zapuskalsya', 0) + 1
            continue
        s['podryad'] = 0 if ok else s['podryad'] + 1
        s['vsego_otkazov'] += (not ok)
    if prichina:
        s['prichina_ne_zapuska'] = prichina
    s['potracheno_verh'] = round(s['potracheno_verh'] + cap, 4)
    os.makedirs(os.path.dirname(_put(p, 'schetchik_file')), exist_ok=True)
    json.dump(s, open(_put(p, 'schetchik_file'), 'w', encoding='utf-8'))
    if s['podryad'] >= p['otkazov_podryad_max']:
        stop_postavit(p, f'{s["podryad"]} отказов фото подряд')
    return s


def zadanie(fotki: list[tuple[str, str]], papka: str, sha: str, p: dict, kontrol=None) -> dict:
    """Задание для `salad_recount`: `fotki` = [(sha256 фото, адрес)]. Пишет `papka/spec.json`, контрольное задание готовит `kontrol(папка)` (по умолчанию `na_uzle.kontrol`)."""
    if kontrol is None:
        from konveyer import na_uzle as NU
        kontrol = NU.kontrol
    k = os.path.join(papka, 'kontrol')
    kontrol(k)
    jobs = [{'id': 'kontrol', 'data': None, 'outputs': [k], 'args': {'chto': 'kontrol', 'kuda': k}}]
    po = p['foto_v_zadanii']
    for i in range(0, len(fotki), po):
        kuda = os.path.join(papka, 'maski', f'm{i // po:04d}')
        jobs.append({'id': f'm{i // po:04d}', 'files': [], 'outputs': [kuda], 'args': {'chto': 'maska', 'kuda': '-'}, 'weight': 10 * len(fotki[i:i + po]),
                     'data': {'sha': sha, 'gpu': True, 'kuda': kuda, 'fotki': [{'sha256': s, 'url': u} for s, u in fotki[i:i + po]]}})
    spec = {'sha': sha, 'code_paths': list(KOD_PUTI), 'code_dir': KOD_NA_UZLE, 'control': 'kontrol', 'procs': 1, 'timeout_s': p['timeout_min'] * 60,
            'env': {'HF_HUB_OFFLINE': '0', 'THREADS': '8', 'OMP_NUM_THREADS': '8'},
            'cmd': ['python', '-B', f'{KOD_NA_UZLE}/tools/scout/konveyer/maska_salad.py', '{chto}', '{data}', '{kuda}'], 'jobs': jobs}
    os.makedirs(papka, exist_ok=True)
    json.dump(spec, open(os.path.join(papka, 'spec.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return spec


def zapusk_recount(spec_put: str, out: str, p: dict, cap: float) -> int:
    """Одна группа, тариф low, потолок `cap`; без `MASKA_SALAD_APPLY=1` и `obraz` — сухой прогон (бесплатно). → код выхода `salad_recount`."""
    argv = [sys.executable, os.path.join(REPO, 'tools', 'ops', 'salad_recount.py'), 'run', '--spec', spec_put, '--out', out, '--groups', '1', '--cap', str(cap),
            '--work-type', 'vyrezka_gpu', '--max-min', str(p['timeout_min']), '--silent-min', str(p['net_mashiny_min'])]
    if os.environ.get('MASKA_SALAD_APPLY') == '1' and p['obraz']:
        argv += ['--image', p['obraz'], '--apply']
    return subprocess.run(argv, check=False).returncode


def svesti(out: str, ozhidaemyj: str) -> int:
    """Принять маски из выхода `salad_recount` (`out/<…>/<хеш>.json` + `<хеш>.png`): только `itog=ok`, отпечаток весов = закреплённому, маска — L. → сколько принято."""
    from PIL import Image
    n = 0
    for kor, _d, fajly in os.walk(out):
        for f in fajly:
            if not f.endswith('.json') or f in ('spec.json', 'kontrol.json'):
                continue
            try:
                r = json.load(open(os.path.join(kor, f), encoding='utf-8'))
                png = os.path.join(kor, f[:-5] + '.png')
                if r.get('itog') != 'ok' or r.get('otpechatok') != ozhidaemyj:
                    continue
                with Image.open(png) as m:
                    m.load()
                    assert m.mode == 'L'
                MASKI[r['sha256']] = png
                n += 1
            except Exception:  # noqa: BLE001 — битый файл узла = нет маски, не падение
                continue
    return n


def otvety_uzla(out: str) -> set[str]:
    """Хеши фото, по которым УЗЕЛ оставил ответ (`<хеш>.json` с полем sha256; любой итог, и отказ тоже). Нет ответа = узел фото не обрабатывал."""
    est: set[str] = set()
    for kor, _d, fajly in os.walk(out):
        for f in fajly:
            if not f.endswith('.json') or f in ('spec.json', 'kontrol.json'):
                continue
            try:
                s = json.load(open(os.path.join(kor, f), encoding='utf-8')).get('sha256')
            except Exception:  # noqa: BLE001 — битый файл = ответа нет
                continue
            if isinstance(s, str) and s:
                est.add(s)
    return est


def podgotovit(jobs: list, papka: str, sha: str, ozhidaemyj: str, zapusk=None, p: dict | None = None, slot: str = '', kontrol=None) -> tuple[list, str | None]:
    """Пакет масок до вырезки. `jobs` — работы `cutout_sync` (sku, роль, адрес, sha). → (работы, у которых маска есть; причина остановки или None).
    Выключено / stop-файл / нет денег слота → ([], причина), ничего не запускается."""
    p = p or pravila()
    if not vklyucheno(p):
        return [], 'режим Salad выключен (rules/maska-salad.json: vklyucheno=false)'
    if stop_est(p):
        return [], f'stop-файл {_put(p, "stop_file")} — снимает человек'
    cap = p['potolok_shag_usd']
    if schetchik(p).get('slot') == slot and schetchik(p)['potracheno_verh'] + cap > p['potolok_slot_usd']:
        return [], f'потолок слота {p["potolok_slot_usd"]} долл. исчерпан (верхняя оценка трат)'
    uniq = list(dict.fromkeys((j[3], j[2]) for j in jobs))[:p['foto_za_zapusk']]
    zadanie(uniq, papka, sha, p, kontrol)
    kod = (zapusk or zapusk_recount)(os.path.join(papka, 'spec.json'), os.path.join(papka, 'otvet'), p, cap)
    svesti(os.path.join(papka, 'otvet'), ozhidaemyj)
    otvetil = otvety_uzla(os.path.join(papka, 'otvet'))
    itogi = [True if s_ in MASKI else (False if s_ in otvetil else None) for s_, _u in uniq]     # None — узел фото не брал: не отказ фото
    ne_bral = sum(i is None for i in itogi)
    why_ne = f'узел не запускался или не ответил по {ne_bral} из {len(uniq)} фото (код {kod}: запуск отклонён сторожем, нет машины или сбой до узла) — в отказы фото не считаю, stop-файл не ставлю' if ne_bral else ''
    s = uchest(p, itogi, slot, cap, why_ne)
    gotovye = [j for j in jobs if j[3] in MASKI]
    if gotovye:
        return gotovye, None
    if itogi and ne_bral == len(itogi):
        return [], f'масок Salad нет: {why_ne}'
    return [], f'масок Salad нет (код {kod}, отказов подряд {s["podryad"]})' + (f'; {why_ne}' if why_ne else '')


def maska(raw: bytes):
    """`BACKENDS['salad']`: RGBA — цвета фото и альфа маски Salad (как у `mask_fal`). Нет маски → `MaskaNeDoshla`; stop-файл → `Stop`."""
    from PIL import Image
    p = pravila()
    if stop_est(p):
        raise Stop(f'stop-файл {_put(p, "stop_file")}')
    put = MASKI.get(hashlib.sha256(raw).hexdigest())
    if not put:
        raise MaskaNeDoshla('маски Salad для этого фото нет')
    src = Image.open(io.BytesIO(raw)).convert('RGB')
    alpha = Image.open(put).convert('L')
    if alpha.size != src.size:
        alpha = alpha.resize(src.size, Image.LANCZOS)
    out = src.convert('RGBA')
    out.putalpha(alpha)
    return out


# ---------- на узле ----------

def uzel(data_put: str) -> int:
    """Узел: поставить пакеты, поднять BiRefNet на карте (веса сверяются), по каждому фото — скачать, сверить sha256, посчитать, записать `<хеш>.png` + `<хеш>.json`."""
    import vyrezka_salad as VS
    from PIL import Image
    d = json.load(open(data_put, encoding='utf-8'))
    ust = VS.postavit(True)
    import cutout_one as CO1
    VS.na_karte()
    os.makedirs(d['kuda'], exist_ok=True)
    for f in d['fotki']:
        t0, r = time.time(), {'sha256': f['sha256'], 'itog': 'sboj'}
        try:
            raw = urllib.request.urlopen(urllib.request.Request(f['url'], headers={'User-Agent': 'remlab-maska/1.0'}), timeout=60).read()
            if hashlib.sha256(raw).hexdigest() != f['sha256']:
                r['itog'] = 'moved'
            else:
                out, istochnik, otpechatok = CO1.mask_net(Image.open(io.BytesIO(raw)).convert('RGB'))
                out.getchannel('A').save(os.path.join(d['kuda'], f['sha256'] + '.png'))
                r.update(itog='ok', otpechatok=otpechatok, istochnik=istochnik)
        except Exception as e:  # noqa: BLE001 — сбой одного фото не роняет остальные
            r['pochemu'] = f'{type(e).__name__}: {str(e)[:160]}'
        r['sek'], r['ustanovka_s'] = round(time.time() - t0, 2), ust
        json.dump(r, open(os.path.join(d['kuda'], f['sha256'] + '.json'), 'w', encoding='utf-8'), ensure_ascii=False)
        print(f['sha256'][:8], r['itog'], r['sek'], 'с', flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if a and a[0] == 'maska':                       # на узле: maska <data.json> -
        return uzel(a[1])
    if a and a[0] == 'kontrol':                     # на узле: kontrol <data.json> <куда>
        from konveyer import na_uzle as NU
        NU.kontrol(a[2])
        return 0
    print(__doc__.split('\n')[0])
    return 2


if __name__ == '__main__':
    sys.exit(main())
