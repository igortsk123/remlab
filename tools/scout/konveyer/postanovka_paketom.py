"""Постановка пачкой (Z116-n7, 27.12): готовые GLB со стороны (покраска ночи, ручные прогоны) — через шаг конвейера «forma» графа
(по умолчанию shagi-k6t.json: tools.scout.konveyer.shag_forma_post — низ, поворот в плане, перёд к камере фото, размер по карточке). Тот же код и тот же
`dop`, что у прогона; своего не придумывает. Выход — <out>/<id>/glb_forma.glb + rezultat.json (Rezultat шага + sha входа и выхода): это отметка
«прошёл шаг постановки», без неё tools/ops/demo_modeli_page.py --pokraska страницу не соберёт.

Защита машины (27.12 09:33–10:00 pakardev не пускал по ssh: три копии по ~2,2 ГБ при заявке 2,0 — подкачка 13,8 из 14 ГБ):
• ОДИН поток на машину — замок `~/.local/state/remlab/postanovka-paketom.lock`; вторая копия отказывает сразу (код 3), частей/потоков нет;
• перед КАЖДОЙ моделью — свободная память (MemAvailable) не ниже `--min-svobodno` (2 ГБ); меньше — ждёт, пишет раз в 5 мин;
• весь прогон — под heavy-slot с заявкой шага из графа (`pamyat_gb`), 2 ядра;
• на pakardev не стартует вовсе (код 4; владелец 27.12, TG 6641/6645/6646: тяжёлые прогоны — на Azure remlab-cpu1).
Вход — TSV: id, glb, фото (rgba; рядом с фото — pasport.json товара с размерами карточки). Товар с готовым rezultat.json того же входа — пропуск.
Старые файлы не трогает. Запуск: python3 -m tools.scout.konveyer.postanovka_paketom --vhod spisok.tsv --out papka [--tolko id,id]."""
import argparse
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


def odin(r, out, cfg, kt, imya_grafa, vk, run_shaga, K):
    """Один товар через шаг forma. → запись rezultat.json или None (пропуск: тот же вход уже поставлен)."""
    iid, glb, foto = r[0], r[1], r[2]
    d = os.path.join(out, iid)
    os.makedirs(d, exist_ok=True)
    rj = os.path.join(d, 'rezultat.json')
    s_vh = sha(glb)
    if os.path.isfile(rj) and json.load(open(rj, encoding='utf-8')).get('sha_vhoda') == s_vh:
        return None
    pasp = os.path.join(os.path.dirname(foto), 'pasport.json')
    if os.path.isfile(pasp) and not os.path.isfile(os.path.join(d, 'pasport.json')):
        shutil.copyfile(pasp, os.path.join(d, 'pasport.json'))      # карточка размеров — как у прогона: vhod.razmery паспорта товара
    nomer = iid.replace('_', ':', 1)
    sh = cfg['shagi']['forma']
    tv = K.Tovar(nomer, d, {'glb_syroy': glb, 'rgba': foto}, razresheno=frozenset(sh['vhod']))
    t0 = time.time()
    try:
        rez = run_shaga(tv, kt)
    except Exception as e:  # noqa: BLE001
        rez = K.Rezultat(status='ne_provereno', prichina=f'шаг упал: {type(e).__name__}: {str(e)[:200]}')
    vyh = (rez.vyhod or {}).get('glb_forma')
    z = dict(id=iid, nomer=nomer, shag='forma', modul=sh['modul'], graf=imya_grafa, versiya_koda=vk, vhod=glb, sha_vhoda=s_vh, foto=foto,
             status=rez.status, prichina=rez.prichina, chisla=rez.chisla, vyhod=vyh,
             sha_vyhoda=sha(vyh) if vyh and os.path.isfile(vyh) else None, vremya_s=round(time.time() - t0, 1))
    json.dump(z, open(rj, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    return z


def progon(stroki, out, cfg, imya_grafa, vk, run_shaga, K, min_gb=MIN_SVOBODNO_GB, svobodno=svobodno_gb, spat=time.sleep, say=print):
    kt = K.Kontekst(papka_progona=out, versiya_koda=vk, dop=dict(cfg.get('dop') or {}))
    gotovo = 0
    for i, r in enumerate(stroki):
        zhdat_pamyat(min_gb, svobodno=svobodno, spat=spat, say=say)      # перед КАЖДОЙ моделью, не раз на прогон
        z = odin(r, out, cfg, kt, imya_grafa, vk, run_shaga, K)
        if z is None:
            continue
        gotovo += 1
        pov = (z['chisla'] or {}).get('povernuto_postanovkoj')
        say(f"{time.strftime('%H:%M:%S')} {i + 1}/{len(stroki)} {z['id']} {z['status']} повёрнуто={pov} {z['vremya_s']} с · {(z['prichina'] or '')[:140]}")
    return gotovo


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    a.add_argument('--vhod', required=True)
    a.add_argument('--out', required=True)
    a.add_argument('--graf', default='shagi-k6t.json')
    a.add_argument('--tolko', default='')
    a.add_argument('--min-svobodno', type=float, default=MIN_SVOBODNO_GB)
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
        cfg = graf(x.graf)
        tolko = set(filter(None, x.tolko.split(',')))
        stroki = [r for r in stroki_vhoda(x.vhod) if not tolko or r[0] in tolko]
        vk = subprocess.run(['git', '-C', KOREN, 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout.strip()
        os.makedirs(x.out, exist_ok=True)
        sys.path[:0] = [KOREN, os.path.join(KOREN, 'tools', 'ops')]
        from tools.scout.konveyer import kontrakt as K
        from tools.scout.konveyer import shag_forma_post as SFP
        import heavy_slot as HS
        gb = float(cfg['shagi']['forma'].get('pamyat_gb') or 0) or MIN_SVOBODNO_GB
        with HS.heavy_slot(f'postanovka-paketom-{os.getpid()}', min_gb=gb, cores=2, say=print):
            n = progon(stroki, x.out, cfg, x.graf, vk, SFP.run, K, min_gb=x.min_svobodno, say=lambda s: print(s, flush=True))
        print(f'поставлено {n} из {len(stroki)} (остальные — уже были)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
