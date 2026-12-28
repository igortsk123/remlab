"""Постановка пачкой (Z116-n7, 27.12): готовые GLB со стороны (покраска ночи, ручные прогоны) — через шаг конвейера «forma» графа
(по умолчанию shagi-k6t.json: tools.scout.konveyer.shag_forma_post — низ, поворот в плане, перёд к камере фото, размер по карточке). Тот же код и тот же
`dop`, что у прогона; своего не придумывает. Выход — <out>/<id>/glb_forma.glb + rezultat.json (Rezultat шага + sha входа и выхода): это отметка
«прошёл шаг постановки», без неё tools/ops/demo_modeli_page.py --pokraska страницу не соберёт.

Защита машины (27.12 09:33–10:00 pakardev не пускал по ssh: три копии по ~2,2 ГБ при заявке 2,0 — подкачка 13,8 из 14 ГБ):
• ОДНА копия на машину — замок `~/.local/state/remlab/postanovka-paketom.lock`; вторая копия отказывает сразу (код 3), частей нет;
  внутри копии — `--potoki N` процессов (по умолчанию 1; не больше ядер/2 и свободной памяти / заявку шага) — один раздатчик, товар не считается дважды;
• перед КАЖДОЙ моделью — свободная память (MemAvailable) не ниже `--min-svobodno` (2 ГБ) и заявки шага; меньше — ждёт, пишет раз в 5 мин;
• весь прогон — под heavy-slot: заявка шага из графа (`pamyat_gb`) × потоки, 2 ядра × потоки;
• на pakardev не стартует вовсе (код 4; владелец 27.12, TG 6641/6645/6646: тяжёлые прогоны — на Azure remlab-cpu1).
Переживает остановку машины (Azure 16/64, директор 27.12): rezultat.json пишется атомарно (tmp → rename) последним, после выхода шага;
при новом запуске — готовые того же входа пропускаются, недописанный/битый rezultat.json считается не сделанным, товар считается заново.
Вход — TSV: id, glb, фото (rgba; рядом с фото — pasport.json товара с размерами карточки). Старые файлы не трогает.
Запуск: python3 -m tools.scout.konveyer.postanovka_paketom --vhod spisok.tsv --out papka [--potoki N] [--tolko id,id]."""
import argparse
import concurrent.futures as CF
import fcntl
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time

KOREN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
ZAMOK = os.path.expanduser('~/.local/state/remlab/postanovka-paketom.lock')
MODUL = 'tools.scout.konveyer.shag_forma_post'
MIN_SVOBODNO_GB = 2.0
ZAPRET_MASHIN = frozenset({'pakardev'})       # здесь директор, боты и рабочие — пачкой не грузить (TG 6641/6645/6646)


class Zanyato(Exception):
    """Постановка пачкой уже идёт на этой машине — второй поток не запускаем."""


def zapret_mashiny(imya=None):
    """'' — на этой машине можно; иначе причина отказа."""
    imya = (imya if imya is not None else socket.gethostname()).split('.')[0].lower()
    return f'постановка пачкой на {imya} запрещена (владелец TG 6641/6645/6646) — запускать на Azure remlab-cpu1' if imya in ZAPRET_MASHIN else ''


def zamok(put=None):
    """Один поток на машину: держать файл открытым до конца прогона. Занят — Zanyato."""
    put = put or ZAMOK
    os.makedirs(os.path.dirname(put), exist_ok=True)
    f = open(put, 'a+')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        raise Zanyato(f'постановка пачкой уже идёт на этой машине ({put}) — второй поток не запускаю') from None
    f.seek(0)
    f.truncate()
    f.write(f'{os.getpid()}\n')
    f.flush()
    return f


def svobodno_gb(meminfo='/proc/meminfo'):
    for s in open(meminfo, encoding='ascii'):
        if s.startswith('MemAvailable:'):
            return int(s.split()[1]) / 1024 / 1024
    return 0.0


def zhdat_pamyat(min_gb, svobodno=svobodno_gb, spat=time.sleep, say=print, shag_s=30.0, pisat_s=300.0):
    """Ждать, пока свободной памяти не станет ≥ min_gb. → сколько секунд ждали."""
    zhdali, napisal = 0.0, -pisat_s
    while (gb := svobodno()) < min_gb:
        if zhdali - napisal >= pisat_s:
            say(f"{time.strftime('%H:%M:%S')} жду память: свободно {gb:.1f} ГБ < {min_gb:g} ГБ")
            napisal = zhdali
        spat(shag_s)
        zhdali += shag_s
    return zhdali


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def stroki_vhoda(put):
    return [s.rstrip('\n').split('\t') for s in open(put, encoding='utf-8') if s.strip() and not s.startswith('#')]


def graf(imya):
    cfg = json.load(open(os.path.join(KOREN, 'tools/scout/konveyer', imya), encoding='utf-8'))
    if cfg['shagi']['forma']['modul'] != MODUL:
        raise SystemExit(f'в {imya} шаг forma — {cfg["shagi"]["forma"]["modul"]}, ждали {MODUL}')
    return cfg


GLAVNYJ_VYHOD = {'forma': 'glb_forma', 'cvet': 'glb_cvet', 'upak': 'glb'}      # что шаг отдаёт следующему (договор kontrakt.py)
SHAGI_PO_PORYADKU = ('forma', 'cvet', 'upak')


def put_rezultata(d, shag):
    """forma — rezultat.json (отметка постановки, Z116-n7); остальные — rezultat-<шаг>.json."""
    return os.path.join(d, 'rezultat.json' if shag == 'forma' else f'rezultat-{shag}.json')


def zapustit_shag(shag, cfg, run_shaga):
    if callable(run_shaga) and shag == 'forma':
        return run_shaga
    if isinstance(run_shaga, dict) and shag in run_shaga:
        return run_shaga[shag]
    import importlib
    return importlib.import_module(cfg['shagi'][shag]['modul']).run


def odin(r, out, cfg, kt, imya_grafa, vk, run_shaga, K, shagi=('forma',)):
    """Один товар через шаги графа по порядку (forma → cvet → upak): вход шага — выход предыдущего, как в run.py.
    → список новых записей шагов или None (всё уже сделано на тех же входах). Шаг не отдал файл дальше — цепочка обрывается (как конвейер)."""
    iid, glb, foto = r[0], r[1], r[2]
    d = os.path.join(out, iid)
    os.makedirs(d, exist_ok=True)
    pasp = os.path.join(os.path.dirname(foto), 'pasport.json')
    if os.path.isfile(pasp) and not os.path.isfile(os.path.join(d, 'pasport.json')):
        shutil.copyfile(pasp, os.path.join(d, 'pasport.json'))      # карточка размеров — как у прогона: vhod.razmery паспорта товара
    nomer = iid.replace('_', ':', 1)
    fayly, novye = {'glb_syroy': glb, 'rgba': foto}, []
    for shag in shagi:
        sh = cfg['shagi'][shag]
        glavnyj = next((v for v in sh['vhod'] if v.startswith('glb')), None)
        if any(v not in fayly for v in sh['vhod']):
            break                                                  # предыдущий шаг файла не отдал
        rj = put_rezultata(d, shag)
        vs = None if sh.get('versiya') is None else str(sh['versiya'])     # версия шага графа: сменилась — шаг заново (Z167-n2: upak v2 — нормали, 4096/q92)
        s_vh = sha(fayly[glavnyj])
        if gotov(rj, s_vh, vs):
            z = json.load(open(rj, encoding='utf-8'))
            if not z.get('vyhod') or os.path.isfile(z['vyhod']):
                fayly.update({k: v for k, v in (z.get('vyhod_vse') or {GLAVNYJ_VYHOD[shag]: z.get('vyhod')}).items() if v and os.path.isfile(v)})
                continue
            # выход записан, а файла по этому пути нет (запись перенесли с другой машины) — шаг заново, а не молчаливый обрыв цепочки
        tv = K.Tovar(nomer, d, dict(fayly), razresheno=frozenset(sh['vhod']))
        t0 = time.time()
        try:
            rez = zapustit_shag(shag, cfg, run_shaga)(tv, kt)
        except Exception as e:  # noqa: BLE001
            rez = K.Rezultat(status='ne_provereno', prichina=f'шаг упал: {type(e).__name__}: {str(e)[:200]}')
        vse = {k: v for k, v in (rez.vyhod or {}).items() if v and os.path.isfile(v)}
        vyh = vse.get(GLAVNYJ_VYHOD[shag])
        z = dict(id=iid, nomer=nomer, shag=shag, modul=sh['modul'], graf=imya_grafa, versiya_koda=vk, versiya_shaga=vs, vhod=fayly[glavnyj], sha_vhoda=s_vh, foto=foto,
                 status=rez.status, prichina=rez.prichina, chisla=rez.chisla, vyhod=vyh, vyhod_vse=vse,
                 sha_vyhoda=sha(vyh) if vyh else None, vremya_s=round(time.time() - t0, 1))
        zapisat_atomno(rj, z)
        novye.append(z)
        fayly.update(vse)
    return novye or None


def gotov(rj, s_vh, versiya=None):
    """Есть целый rezultat.json того же входа. Недописанный/битый (машину остановили на записи) — не готов: считаем заново.
    Запись без версии (до 27.12) годится к версии графа, но не к версии с ключами запуска («2+ключ=…», `--dop`)."""
    try:
        z = json.load(open(rj, encoding='utf-8'))
        bez = None if versiya and '+' in versiya else versiya
        return z.get('sha_vhoda') == s_vh and (versiya is None or z.get('versiya_shaga', bez) == versiya)
    except (OSError, ValueError, AttributeError):
        return False


def zapisat_atomno(put, z):
    tmp = f'{put}.{os.getpid()}.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(z, f, ensure_ascii=False, indent=1, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, put)


def odin_boevoj(r, out, cfg, kt, imya_grafa, vk, shagi=('forma',)):
    """Для процесса пула: боевые шаги графа (импорт в самом процессе)."""
    sys.path[:0] = [KOREN, os.path.join(KOREN, 'tools', 'ops')]
    from tools.scout.konveyer import kontrakt as K
    return odin(r, out, cfg, kt, imya_grafa, vk, None, K, shagi=shagi)


def razobrat_dop(pary):
    """`--dop ключ=значение` → {ключ: значение}; значение — JSON (true, 35, [..]), иначе строка."""
    out = {}
    for p in pary or ():
        k, est, v = str(p).partition('=')
        if not est or not k.strip():
            raise ValueError(f'--dop {p!r}: нужно ключ=значение')
        try:
            out[k.strip()] = json.loads(v)
        except ValueError:
            out[k.strip()] = v
    return out


def s_dop(cfg, dop):
    """dop запуска поверх dop графа. Шаг, чьё имя — начало ключа (cvet_ne_provereno_dalshe → cvet), получает версию «<версия>+ключ=значение»:
    его прежняя запись не годится — шаг заново; остальные шаги — как были (их записи годятся)."""
    if not dop:
        return cfg
    import copy
    cfg = copy.deepcopy(cfg)
    cfg['dop'] = {**(cfg.get('dop') or {}), **dop}
    for imya, sh in cfg['shagi'].items():
        svoi = sorted(f'{k}={json.dumps(v, ensure_ascii=False)}' for k, v in dop.items() if k.startswith(imya + '_'))
        if svoi:
            sh['versiya'] = '+'.join([str(sh.get('versiya') or '0')] + svoi)
    return cfg


def predel_potokov(gb_shaga, yader=None, svobodno=svobodno_gb):
    """Сколько процессов можно: шаг берёт 2 ядра и gb_shaga памяти."""
    yader = yader or os.cpu_count() or 1
    return max(1, min(yader // 2, int(svobodno() // max(gb_shaga, 0.1))))


def progon(stroki, out, cfg, imya_grafa, vk, run_shaga, K, min_gb=MIN_SVOBODNO_GB, svobodno=svobodno_gb, spat=time.sleep, say=print,
           potoki=1, pul=None, shagi=('forma',)):
    """potoki=1 — по одной в этом процессе; >1 — пул процессов (pul — для тестов: свой исполнитель, тогда шаг — run_shaga)."""
    kt = K.Kontekst(papka_progona=out, versiya_koda=vk, dop=dict(cfg.get('dop') or {}))
    gotovo, n = 0, len(stroki)

    def otchet(i, zz):
        for z in zz:
            pov = (z['chisla'] or {}).get('povernuto_postanovkoj')
            say(f"{time.strftime('%H:%M:%S')} {i + 1}/{n} {z['id']} {z['shag']} {z['status']} повёрнуто={pov} {z['vremya_s']} с · {(z['prichina'] or '')[:140]}")

    if potoki <= 1:
        for i, r in enumerate(stroki):
            zhdat_pamyat(min_gb, svobodno=svobodno, spat=spat, say=say)      # перед КАЖДОЙ моделью, не раз на прогон
            z = odin(r, out, cfg, kt, imya_grafa, vk, run_shaga, K, shagi=shagi)
            if z is not None:
                gotovo += 1
                otchet(i, z)
        return gotovo
    svoj = pul is None
    if svoj:
        import multiprocessing
        pul, fn = CF.ProcessPoolExecutor(potoki, mp_context=multiprocessing.get_context('spawn')), odin_boevoj
    else:
        def fn(*a):
            return odin(*a, run_shaga, K, shagi=shagi)
    v_rabote = {}
    try:
        for i, r in enumerate(stroki):
            while len(v_rabote) >= potoki:
                gotovye, _ = CF.wait(v_rabote, return_when=CF.FIRST_COMPLETED)
                for f in gotovye:
                    j = v_rabote.pop(f)
                    if (z := f.result()) is not None:
                        gotovo += 1
                        otchet(j, z)
            zhdat_pamyat(min_gb, svobodno=svobodno, spat=spat, say=say)      # перед КАЖДОЙ моделью, не раз на прогон
            v_rabote[pul.submit(fn, r, out, cfg, kt, imya_grafa, vk, shagi) if svoj else pul.submit(fn, r, out, cfg, kt, imya_grafa, vk)] = i
        for f in CF.as_completed(list(v_rabote)):
            if (z := f.result()) is not None:
                gotovo += 1
                otchet(v_rabote[f], z)
    finally:
        if svoj:
            pul.shutdown(wait=True)
    return gotovo


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--vhod', required=True)
    a.add_argument('--out', required=True)
    a.add_argument('--graf', default='shagi-k6t.json')
    a.add_argument('--tolko', default='')
    a.add_argument('--min-svobodno', type=float, default=MIN_SVOBODNO_GB)
    a.add_argument('--potoki', type=int, default=1)
    a.add_argument('--shagi', default='forma', help='шаги графа по порядку, через запятую: forma | forma,cvet,upak')
    a.add_argument('--dop', action='append', default=[], help='ключ=значение поверх dop графа (напр. cvet_ne_provereno_dalshe=true); шаг с тем же началом имени — заново')
    x = a.parse_args(argv)
    if (pr := zapret_mashiny()):
        print('ОТКАЗ:', pr, file=sys.stderr)
        return 4
    try:
        zf = zamok()
    except Zanyato as e:
        print('ОТКАЗ:', e, file=sys.stderr)
        return 3
    with zf:
        try:
            cfg = s_dop(graf(x.graf), razobrat_dop(x.dop))
        except ValueError as e:
            print('ОТКАЗ:', e, file=sys.stderr)
            return 2
        shagi = tuple(s for s in SHAGI_PO_PORYADKU if s in x.shagi.split(','))
        if shagi != SHAGI_PO_PORYADKU[:len(shagi)] or not shagi or set(x.shagi.split(',')) - set(shagi):       # подряд с forma, без пропуска
            print(f'ОТКАЗ: шаги {x.shagi!r} — только по порядку графа, с forma: {",".join(SHAGI_PO_PORYADKU)}', file=sys.stderr)
            return 2
        tolko = set(filter(None, x.tolko.split(',')))
        stroki = [r for r in stroki_vhoda(x.vhod) if not tolko or r[0] in tolko]
        vk = subprocess.run(['git', '-C', KOREN, 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout.strip()
        os.makedirs(x.out, exist_ok=True)
        sys.path[:0] = [KOREN, os.path.join(KOREN, 'tools', 'ops')]
        from tools.scout.konveyer import kontrakt as K
        from tools.scout.konveyer import pamyat as PM
        import heavy_slot as HS
        gb = max(PM.gb_shaga(cfg['shagi'][s]) for s in shagi) or MIN_SVOBODNO_GB
        p = max(1, min(x.potoki, predel_potokov(gb)))
        if p < x.potoki:
            print(f'потоков {p} вместо {x.potoki}: ядер {os.cpu_count()}, свободно {svobodno_gb():.1f} ГБ, шаг {gb:g} ГБ', flush=True)
        with HS.heavy_slot(f'postanovka-paketom-{os.getpid()}', min_gb=gb * p, cores=2 * p, say=print):
            n = progon(stroki, x.out, cfg, x.graf, vk, None, K, min_gb=max(x.min_svobodno, gb if p > 1 else 0),
                       say=lambda s: print(s, flush=True), potoki=p, shagi=shagi)
        print(f'посчитано {n} из {len(stroki)} (остальные — уже были), шаги {",".join(shagi)}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
