"""Z2374 (c4) · ровный цвет корпусной: прогон на cpu1, по одной модели.
Запуск: python3 run_korpus.py <корень R> <nNN> [nNN ...]
R содержит: kod/ (N41-модули, cvet_po_chastyam_v2, korpus_rovno, vorota_vesa, metall_rovno), baza/nNN.glb (модель со страницы = база),
  prev/nNN.glb (прежняя со страницы), bylo/nNN.glb, paki/pack-nNN/{detali,cvet-detalej}.json, f5-vybor-v3.tsv, f3-sam2-imena.tsv.
Выход R/vyhod: glb/nNN.glb (годные), rab/nNN.glb (все собранные), tsv/nNN-chasti.tsv, itog.tsv, atlas-do/posle PNG для кадров не пишутся (кадры — по GLB).
Номеров товаров в коде нет."""
import csv
import io
import json
import os
import subprocess
import sys
import time

import numpy as np
from PIL import Image

R = sys.argv[1]
sys.path.insert(0, os.path.join(R, 'kod'))
sys.path.insert(0, os.environ.get('N60_DIR') or '/mnt/a2/n41k/n60')
os.environ['N41_DIR'] = os.path.join(R, 'kod')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # Z3866: пакет tools/scout/korpus_rovno первым — korpus_rovno, steny, zashchita, cvet берутся из git, не из R/kod
import cvet_po_chastyam_v2 as C  # noqa: E402
import etap4_cvet as E4  # noqa: E402
import etap7_svetlota as E7  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # модули N41 выше сами ставят R/kod первым в путь — пакет снова первый, иначе подхватится старый korpus_rovno из R/kod
import cvet as S  # noqa: E402  (lab_to_lin, lin_to_srgb255, …)
import korpus_rovno as K  # noqa: E402
import fasad_celikom as FC  # noqa: E402
import steny as ST  # noqa: E402
import zashchita as Z  # noqa: E402
import metall_rovno as M  # noqa: E402
import vorota_vesa as V  # noqa: E402
from cvet import de00 as DE00  # noqa: E402
from n60_glb_zamena import Glb  # noqa: E402

for _m in (K, ST, Z, S, FC):   # какие файлы реально подхвачены (пакет из git, а не старые копии в R/kod)
    print('модуль %s ← %s' % (_m.__name__, _m.__file__), file=sys.stderr)
    if os.path.dirname(os.path.abspath(_m.__file__)) != os.path.dirname(os.path.abspath(__file__)):
        raise SystemExit('модуль %s взят не из пакета: %s' % (_m.__name__, _m.__file__))
MALAYA_PR = Z.pravila_maloj()   # Z4625: малая деталь не гасит группу — правила в gruppa_malaya_pravila.json
FC_PR = FC.pravila()   # Z4567: правила «фасад целиком»
ROLI_NE_VYVODIT = set(Z.FURNITURA_ROLI) | set(FC_PR['pokrytie']['roli']) | set(MALAYA_PR['roli_ne_vyvodit'])   # фасад (проверка покрытия идёт по записанным деталям) и фурнитура — никогда

SPEED = 4
SHAPKA_CH = ['id', 'chast', 'klass', 'rol', 'vid', 'tekselov', 'svoi_dolya', 'smezh_ostatok', 'cel_rgb', 'cel_gruppy_rgb', 'reshenie', 'dE00_do', 'dE00_posle', 'razbros_p90', 'dE00_foto', 'fasad_celikom', 'prichina']
SHAPKA = ['id', 'status', 'zalito_detalej', 'deyst_vsego', 'bylo_bajt', 'stalo_bajt', 'ves_k_baze_proc', 'vorota', 'sosedi_preshenie', 'razbros_p90_max', 'zapreshchennyh_zapisej', 'krishka_izmeneno', 'prichina', 'vremya']


def f5_chitat(path, nid):
    out = {}
    with open(path, encoding='utf-8') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            if r.get('id') == nid:
                out[r['chast']] = (r.get('tip_klass'), r.get('istochnik'))
    return out


def f3_chitat(path, nid):
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding='utf-8') as f:
        for r in csv.DictReader(f, delimiter='\t'):
            if r.get('id') == nid:
                out[r['chast']] = r.get('prichina') or ''
    return out


def pikseli_foto(zap):
    p = str((zap or {}).get('pochemu') or '')
    i = p.rfind('пикселей')
    try:
        return float(p[i + len('пикселей'):].split()[0]) if i >= 0 else 1.0
    except (ValueError, IndexError):
        return 1.0


def fit_q(g, pic, cap, q_lo=22, q_hi=92):
    best = None
    lo, hi = q_lo, q_hi
    while lo <= hi:
        mid = (lo + hi) // 2
        bio = io.BytesIO()
        pic.save(bio, 'AVIF', quality=mid, speed=SPEED)
        gl = g.build(bio.getvalue())
        if len(gl) <= cap:
            best = (mid, bio.getvalue(), gl)
            lo = mid + 1
        else:
            hi = mid - 1
    if best is None:
        raise RuntimeError('не уложился в потолок %d даже при quality=%d' % (cap, q_lo))
    return best


def odna(nid):
    n = int(nid[1:])
    baza = os.path.join(R, 'baza', nid + '.glb')
    prev = os.path.join(R, 'prev', nid + '.glb')
    pak_dir = os.path.join(R, 'paki', 'pack-n%d' % n)
    V_ = os.path.join(R, 'vyhod')
    for d in ('glb', 'rab', 'tsv', 'geom'):
        os.makedirs(os.path.join(V_, d), exist_ok=True)
    geom = os.path.join(V_, 'geom', nid + '.glb')
    if not os.path.exists(geom):
        subprocess.run([sys.executable, '-B', os.path.join(R, 'kod', 'a13_sohr_prep.py'), os.path.join(R, 'bylo', nid + '.glb'), geom], check=True, capture_output=True)
    itog = {'id': nid, 'status': 'UNKNOWN', 'zalito_detalej': 0, 'deyst_vsego': 0, 'bylo_bajt': os.path.getsize(baza), 'stalo_bajt': '', 'ves_k_baze_proc': '', 'vorota': '',
            'sosedi_preshenie': '', 'razbros_p90_max': '', 'prichina': '', 'vremya': time.strftime('%Y-%m-%dT%H:%MZ', time.gmtime())}
    pak = json.load(open(os.path.join(pak_dir, 'detali.json'), encoding='utf-8'))
    try:
        cvj = json.load(open(os.path.join(pak_dir, 'cvet-detalej.json'), encoding='utf-8')).get('detali', {})
    except OSError:
        cvj = {}
    f5 = f5_chitat(os.path.join(R, 'f5-vybor-v3.tsv'), nid)
    f3 = f3_chitat(os.path.join(R, 'f3-sam2-imena.tsv'), nid)
    detali = C.grani_detalej(pak)
    F = int(pak['granej_modeli'])
    meta = {d['id']: d for d in pak['detali']}
    rows = []
    for did, fc in detali:
        m = meta.get(did, {})
        rows.append({'id': nid, 'chast': did, 'klass': (f5.get(did) or ('', ''))[0], 'rol': m.get('rol'), 'vid': m.get('vid'), 'tekselov': 0, 'svoi_dolya': '', 'cel_rgb': '',
                     'cel_gruppy_rgb': '', 'smezh_ostatok': '', 'reshenie': '', 'dE00_do': '', 'dE00_posle': '', 'razbros_p90': '', 'prichina': '', '_cel': None, '_px': 1.0, '_med': None})
    g, binb = E7.chitat_glb(geom)
    mat = E7.glavnaya_chast(E7.chasti(g, binb))
    if mat is None or E4.glyanec(g, mat):
        itog['prichina'] = 'нет геометрии или глянец'
        return itog, rows
    img_i, tc, fac = E7.tekstura_materiala(g, mat)
    if img_i is None:
        itog['prichina'] = 'нет текстуры цвета'
        return itog, rows
    fac3 = np.clip(fac[:3], 1e-3, 1.0)
    uv, mats = C.uv_po_granyam(g, binb, tc)
    if len(uv) != F:
        itog['prichina'] = 'граней GLB %d ≠ пак %d' % (len(uv), F)
        return itog, rows
    raw, mime = C.atlas_iz_stalo(baza, mat)
    im = Image.open(io.BytesIO(raw)).convert('RGB')
    a_bylo = Image.open(io.BytesIO(E7.bv_bytes(g, binb, g['images'][img_i]['bufferView']))).convert('RGB')
    if a_bylo.size != im.size:
        itog['prichina'] = 'атлас базы %s ≠ Было %s' % (im.size, a_bylo.size)
        return itog, rows
    kor = C.strukt_atlasa(im, a_bylo)
    if kor < C.ATLAS_STRUKT_MIN:
        itog['prichina'] = 'атлас базы не как у Было (корреляция %.2f)' % kor
        return itog, rows
    arr = np.asarray(im).copy()
    w, h = im.size
    masks, excl, cover = C.maski_detalej(uv, mats == mat, detali, w, h)
    # --- Z3866 (3) крышка: острова атласа, где вверх смотрит ≥ 50 % площади в UV, — по ВСЕМ граням модели; пишем туда 0 текселей (всегда, не по переменной)
    tri = ST.poz_granej(g, binb)
    if len(tri) != F:
        itog['prichina'] = 'граней по геометрии %d ≠ пак %d (без геометрии крышку не защитить — модель не трогаем)' % (len(tri), F)
        return itog, rows
    st_vse = ST.steny(tri, np.arange(F))
    kr_gr = ST.ostrova_kryshki(uv, st_vse['verh'])
    krm = E7.maska_uv([uv[kr_gr]], w, h) if len(kr_gr) else np.zeros((h, w), bool)
    print('крышка: граней вверх %d (cos≥%.2f, край ≤%.2f), граней в островах крышки %d, текселей %d' % (len(st_vse['verh']), ST.NORM_COS, ST.KRAJ_DOLYA, len(kr_gr), int(krm.sum())), file=sys.stderr)
    _ny = (lambda a, b, c: np.cross(b - a, c - a))(tri[:, 0], tri[:, 1], tri[:, 2])
    _ny = _ny / np.maximum(np.linalg.norm(_ny, axis=1, keepdims=True), 1e-12)
    print('  диагностика: граней %d, нормаль вверх cos≥0.95: %d, ≥0.7: %d; габарит по y %.3f…%.3f' % (len(tri), int((_ny[:, 1] >= 0.95).sum()), int((_ny[:, 1] >= 0.7).sum()), tri[:, :, 1].min(), tri[:, :, 1].max()), file=sys.stderr)
    # --- Z3866 (1) фурнитура (роль/класс) + кайма 2 px и крышка — общая защита: не пишем, не считаем «своим»
    zash = Z.maska_zashchity(masks, [r['rol'] for r in rows], [r['klass'] for r in rows], (h, w), krm)
    for i in range(len(rows)):
        excl[i] = excl[i] & ~zash
    if os.environ.get('Z_STENA') or os.environ.get('Z_STENY'):   # Z2640 (отладка): красить только одну стенку детали (по геометрии), остальное — как в базе
        zch = set((os.environ.get('Z_CHASTI') or '').split(','))
        for i, (did, fc) in enumerate(detali):
            if did not in zch:
                continue
            fc = fc[(fc >= 0) & (fc < F)]
            st = ST.steny(tri, fc)
            vse_uv = E7.maska_uv([uv[fc]], w, h)
            for k, gr in st.items():
                if len(gr) == 0:
                    print('стенка %s: граней 0' % k, file=sys.stderr)
                    continue
                drugie = np.setdiff1d(fc, gr)
                wm = E7.maska_uv([uv[gr]], w, h) & ~(E7.maska_uv([uv[drugie]], w, h) if len(drugie) else np.zeros((h, w), bool)) & excl[i]
                if wm.sum() == 0:
                    print('стенка %s: граней %d, своих текселей 0' % (k, len(gr)), file=sys.stderr)
                    continue
                pix = C.lab_chasti(arr, wm, fac3)
                med = np.median(pix, axis=0)
                p90 = float(np.percentile(DE00(pix, np.broadcast_to(med, pix.shape)), 90))
                print('стенка %s: граней %d, своих текселей %d, медиана Lab %s, разброс p90 ΔE00 %.2f' % (k, len(gr), int(wm.sum()), np.round(med, 1), p90), file=sys.stderr)
                if os.environ.get('Z_STENA') == k:
                    excl[i] = wm
                    masks[i] = wm.copy()
            if os.environ.get('Z_STENA') == 'bez-kryshki':
                wm = excl[i] & ~krm
                if len(st['verh']):
                    wm &= ~E7.maska_uv([uv[st['verh']]], w, h)
                print('без островов крышки: своих текселей %d из %d (крышки внутри детали %d)' % (int(wm.sum()), int(excl[i].sum()), int((excl[i] & krm).sum())), file=sys.stderr)
                excl[i] = wm
                masks[i] = wm.copy()
            if os.environ.get('Z_STENA') == 'bez-verha' and len(st['verh']):   # вся деталь, кроме текселей крышки (грани, смотрящие вверх): у крышки свои лоскуты и стыки с соседними деталями
                wm = excl[i] & ~E7.maska_uv([uv[st['verh']]], w, h)
                print('без крышки: своих текселей %d из %d' % (int(wm.sum()), int(excl[i].sum())), file=sys.stderr)
                excl[i] = wm
                masks[i] = wm.copy()
        if os.environ.get('Z_STENY'):
            itog['status'] = 'steny'
            itog['prichina'] = 'только разбор стенок'
            return itog, rows
    naznach = np.zeros(F, bool)
    for _d, fc in detali:
        naznach[fc[(fc >= 0) & (fc < F)]] = True
    neprin = np.where(~naznach & (mats == mat))[0]
    ostatok = (E7.maska_uv([uv[neprin]], w, h) & (cover == 0)) if len(neprin) else np.zeros((h, w), bool)
    ostatok &= ~zash

    def lab_fn(x):
        return E7.lab_tekselov(x, fac3)

    # --- шаг 1: каждая деталь сама по себе
    vid_ok = {}
    for i, r in enumerate(rows):
        own = excl[i]
        allm = int(masks[i].sum())
        r['tekselov'] = int(own.sum())
        r['svoi_dolya'] = '%.3f' % (own.sum() / max(allm, 1))
        cel, pr = C.cvet_s_foto(cvj.get(r['chast']))
        r['_px'] = pikseli_foto(cvj.get(r['chast']))
        if cel is not None:
            r['cel_rgb'] = ','.join('%d' % x for x in (cvj[r['chast']].get('rgb_modeli') or []))
        r['_cel'] = cel
        if os.environ.get('Z_CHASTI') and r['chast'] not in os.environ['Z_CHASTI'].split(','):   # Z2640: только названные детали, остальные не трогаем
            r['reshenie'] = 'не_трогаем'
            r['prichina'] = 'вне задачи (Z_CHASTI=%s)' % os.environ['Z_CHASTI']
            continue
        if Z.zashchishchena(r['rol'], r['klass']):   # Z3866 (1): фурнитура — независимо от площади и цвета
            r['reshenie'] = 'не_трогаем'
            r['prichina'] = 'фурнитура (роль «%s», класс «%s») — защищена' % (r['rol'] or '—', r['klass'] or '—')
            continue
        if r['klass'] not in K.KLASS_ROVNO + K.KLASS_TON:
            r['reshenie'] = 'не_трогаем'
            r['prichina'] = 'класс «%s» не для этого шага' % (r['klass'] or '—')
            continue
        if cel is None:
            r['reshenie'] = 'UNKNOWN'
            r['prichina'] = pr
            continue
        pf3 = f3.get(r['chast'], '')
        if 'склеила' in pf3:
            r['reshenie'] = 'UNKNOWN'
            r['prichina'] = 'f3: деталь не целая — ' + pf3[:70]
            continue
        if own.sum() == 0:
            r['reshenie'] = 'UNKNOWN'
            r['prichina'] = 'деталь не занимает атлас'
            continue
        pix = C.lab_chasti(arr, own, fac3)
        pr2 = K.proverka_chasti(pix, float(own.sum()) / max(allm, 1), DE00)
        if pr2:
            r['reshenie'] = 'UNKNOWN'
            r['prichina'] = pr2
            continue
        r['_med'] = np.median(pix, axis=0)
        sm = K.smezhnyj_ostatok(own, ostatok, lambda m: E7.lab_tekselov(arr[m], fac3), r['_med'], DE00)
        r['smezh_ostatok'] = '%.3f' % sm
        if os.environ.get('Z_PROD') == 'vkl':   # Z3866 (3): «продолжение детали» по решению Астры №7 ВЫКЛЮЧЕНО (включается только для сравнения «было→стало»)
            r['_prod'] = K.prodolzhenie_ostatka(own, ostatok, lambda m: E7.lab_tekselov(arr[m], fac3), r['_med'], DE00)   # Z2551: неотнесённая поверхность того же цвета, касается детали
        r['_vyb'] = K.vybros_maska(own, E7.lab_tekselov(arr[own], fac3), r['_med'], DE00)   # Z2551: мелкие детали другого цвета внутри детали остаются из «Было»
        vid_ok[i] = True
    # --- шаг 2: группы одной роли и вида — вместе или никак
    plan = {}
    for key, idx in K.gruppy(rows).items():
        znach = [i for i in idx if rows[i]['tekselov'] >= K.GRUPPA_MIN_TEKS and rows[i]['klass'] in K.KLASS_ROVNO + K.KLASS_TON]
        if not znach:
            continue
        # Z3866 (2): общий цвет группы — только при подтверждённой однотонности КАЖДОЙ значимой детали (vid_ok[i] — True только у прошедших proverka_chasti)
        plohie = [] if Z.gruppa_razreshena([vid_ok.get(i) for i in znach]) else [i for i in znach if i not in vid_ok]
        if plohie:
            for i in idx:
                if i in vid_ok:
                    rows[i]['reshenie'] = 'группа_не_трогается'
                    rows[i]['prichina'] = 'деталь %s той же роли (%s/%s) не прошла: %s' % (rows[plohie[0]]['chast'], key[0], key[1], rows[plohie[0]]['prichina'][:70])
            continue
        chleny = [i for i in idx if i in vid_ok]
        # Z3866 (3): итог сверяем с фото — цель группы не дальше DE_MAX от цвета детали на фото (медиана детали допустима только в этих пределах); Z4625: малая деталь, далёкая от остальных, выводится из группы
        rg = Z.reshit_gruppu([rows[i]['tekselov'] for i in chleny], [rows[i]['_px'] for i in chleny], [rows[i]['_med'] for i in chleny], [rows[i]['_cel'] for i in chleny], DE00, MALAYA_PR,
                             mediana=os.environ.get('Z_CEL') == 'mediana',   # Z2640: цель — основной тон самой детали (медиана её текселей в базе), а не цвет с фото: цвет страницы не меняем, убираем только швы
                             mozhno_vyvodit=not ({rows[i]['rol'] for i in chleny} & ROLI_NE_VYVODIT))
        cg = rg['cg']
        if rg['bad_do']:   # Z4625: отказ группы по цвету — доли членов в протокол (видно, почему малая деталь выведена или осталась)
            print('группа %s/%s — цветовой отказ: тексели %s, пиксели фото %s, выведено %d' % (key[0], key[1], [rows[i]['tekselov'] for i in chleny], [round(float(rows[i]['_px']), 1) for i in chleny], len(rg['vyvedeny'])), file=sys.stderr)
        for i in chleny:
            okf, def_ = Z.sverka_s_foto(cg, rows[i]['_cel'], DE00)
            rows[i]['dE00_foto'] = '' if def_ is None else '%.2f' % def_
        res = [(chleny[k], rs, de) for k, rs, de in rg['res']]
        bad = [(chleny[k], rs, de) for k, rs, de in rg['bad']]
        for k, v in rg['vyvedeny'].items():   # Z4625: малая деталь — со своей причиной в протоколе, не «группа_не_трогается»; её тексели не пишет никто (вне плана)
            r = rows[chleny[k]]
            r['reshenie'] = 'не_трогаем'
            r['prichina'] = 'малая деталь выведена из группы %s/%s: %.1f %% текселей и %.1f %% пикселей фото группы (порог < %.0f %%), ΔE00 до цели остальных %.1f (предел %.0f)%s; группа правится по остальным' % (
                key[0], key[1], 100 * v['dolya'], 100 * v['dolya_px'], 100 * MALAYA_PR['dolya_tekselov_max'], v['de_med'], K.DE_MAX,
                '' if v['de_foto'] is None else ', цель с фото дальше от цели остальных на %.1f' % v['de_foto'])
            r['dE00_do'] = '%.2f' % v['de_med']
            r['cel_gruppy_rgb'] = ','.join('%d' % x for x in np.rint(S.lin_to_srgb255(np.clip(S.lab_to_lin(cg[None, :]), 0, 1)))[0])
            print('малая деталь выведена из группы %s/%s: %s (%s)' % (key[0], key[1], r['chast'], r['prichina'][:160]), file=sys.stderr)
        for i, rs, de in res:
            rows[i]['dE00_do'] = '%.2f' % de
            rows[i]['cel_gruppy_rgb'] = ','.join('%d' % x for x in np.rint(S.lin_to_srgb255(np.clip(S.lab_to_lin(cg[None, :]), 0, 1)))[0])
        if bad:
            for i, rs, de in res:
                rows[i]['reshenie'] = 'группа_не_трогается'
                rows[i]['prichina'] = 'деталь %s: %s' % (rows[bad[0][0]]['chast'], bad[0][1])
            continue
        for i, rs, de in res:
            if rs == 'v_norme':
                rows[i]['reshenie'] = 'в_норме'
                rows[i]['prichina'] = 'ΔE00 к цели группы %.1f < %.0f' % (de, K.DE_MIN)
                continue
            if rows[i]['klass'] in K.KLASS_ROVNO:
                rgb8, klip = K.ploskij_teksel(cg, fac3, S.lab_to_lin, S.lin_to_srgb255)
                if klip:
                    rows[i]['reshenie'] = 'группа_не_трогается'
                    rows[i]['prichina'] = 'цвет вне гаммы текстуры'
                    continue
                plan[i] = ('rovno', rgb8, cg)
                rows[i]['reshenie'] = 'ровный'
            else:
                delta = cg - rows[i]['_med']
                sample = E7.vybrat_teksely(arr[excl[i]])
                _, klip = E4.sdvig_vektor(sample, fac3, delta)
                if klip > K.KLIP_MAX:
                    rows[i]['reshenie'] = 'не_трогаем'
                    rows[i]['prichina'] = 'сдвиг тона упирается в гамму (%.1f %%)' % (100 * klip)
                    continue
                plan[i] = ('ton', delta, cg)
                rows[i]['reshenie'] = 'тон_с_фактурой'
    itog['deyst_vsego'] = len(plan)
    # --- запись
    zanyato = np.zeros((h, w), bool)
    mws = {}
    for i, (rezhim, val, cg) in plan.items():
        mw = K.maska_zapisi(excl[i], masks[i], cover, zanyato, zash)   # Z3866: фурнитура, её кайма 2 px и крышка — не пишем никогда
        prod = rows[i].get('_prod')
        if prod is not None and prod.any():      # только при Z_PROD=vkl (по умолчанию продолжение выключено)
            mw |= prod & ~zanyato & ~zash
        vyb = rows[i].get('_vyb')
        if vyb is not None and vyb.any():
            mw &= ~vyb                          # Z2551: мелкие детали другого цвета не трогаем (доп. детектор заглушек, ΔE00 > 15, ≤ 30 000 текселей, кайма 2 px)
            rows[i]['prichina'] = 'сохранено из «Было» мелких деталей другого цвета: %d текселей' % int((vyb & excl[i]).sum())
        mws[i] = mw
        zanyato |= mw

    def postroit(ostavit):
        """атлас «после» без кусков из ostavit (они остаются из «Было»)"""
        out = arr.copy()
        for (i, c), m in kuski.items():
            if (i, c) in ostavit:
                continue
            rezhim, val, cg = plan[i]
            if rezhim == 'rovno':
                out[m] = val
            else:
                out[m], _ = E4.sdvig_vektor(arr[m], fac3, val)
        return out
    # --- Z3866 (2): шов ящика, вариант (б): кусок записи, у которого появилась новая граница ≥ 30 текселей, остаётся исходным лицом; круг повторяется
    kuski = {}
    for i, mw in mws.items():
        lab_, n_ = Z.komponenty(mw)
        for c in range(1, n_ + 1):
            kuski[(i, c)] = lab_ == c
    pokr = (cover > 0) | ostatok   # настоящая поверхность модели в атласе; пустое поле атласа в швах не считаем
    ostavit, shov_dl, soshlos = Z.otsev_po_shvu(arr, postroit, kuski, DE00, ignor=~pokr)
    for (i, c), m in kuski.items():
        if (i, c) in ostavit:
            rows[i]['prichina'] = ((rows[i]['prichina'] + '; ') if rows[i]['prichina'] else '') + 'шов: кусок %d текселей оставлен из «Было» (исходное лицо)' % int(m.sum())
    if not soshlos:
        for i in plan:
            rows[i]['reshenie'] = 'не_трогаем'
            rows[i]['prichina'] = 'шов не устранён за %d кругов — запись детали снята' % Z.MAKS_KRUGOV
        plan = {}
    new = postroit(ostavit) if plan else arr.copy()
    izm = np.zeros((h, w), bool)
    for (i, c), m in kuski.items():
        if (i, c) not in ostavit and plan:
            izm |= m
    otbrosheny = []
    for i in list(plan):
        if all((i, c) in ostavit for (j, c) in kuski if j == i):
            rows[i]['reshenie'] = 'не_трогаем'   # все куски детали отброшены швом — деталь осталась прежней
            otbrosheny.append(i)
            del plan[i]
    # --- Z4567: «фасад целиком или FAIL»: на фасаде кусок из «Было» не остаётся — своя поверхность детали записана целиком (острова атласа), иначе модель не сдаётся
    fc_pr = FC_PR
    fc_plohoe = []
    for i in plan:
        if rows[i]['rol'] not in fc_pr['pokrytie']['roli']:
            continue
        svoya = (excl[i] & ~rows[i]['_vyb']) if rows[i].get('_vyb') is not None else excl[i].copy()
        zap = np.zeros((h, w), bool)
        for (j, c), m in kuski.items():
            if j == i and (j, c) not in ostavit:
                zap |= m
        rez = FC.pokrytie_detali(svoya, zap, fc_pr)
        rows[i]['fasad_celikom'] = 'нечего проверять' if rez['ok'] is None else ('покрытие %.1f %%, кусков из «Было» %d, островов не покрыто %d' % (100 * rez['pokrytie'], len(rez['kuski']), len(rez['ostrova'])))
        print('фасад целиком: деталь %s — %s' % (rows[i]['chast'], rows[i]['fasad_celikom']), file=sys.stderr)
        _sp = ', '.join('%d%s' % (int(m.sum()), '*' if (j, c) in ostavit else '') for (j, c), m in kuski.items() if j == i)
        print('фасад целиком (куски записи детали %s, * — оставлен швом): %s; своей поверхности %d, вне записи %d' % (rows[i]['chast'], _sp[:400], int(svoya.sum()), int((svoya & ~zap).sum())), file=sys.stderr)
        if rez['ok'] is False:
            fc_plohoe.append('фасад не выровнен целиком, деталь %s: %s' % (rows[i]['chast'], rez['prichina']))
        gr = (rows[i]['rol'], rows[i]['vid'])
        for j in otbrosheny:   # другая деталь той же группы (роль и вид) целиком осталась из «Было» — половина фасада нового цвета, половина старого
            if (rows[j]['rol'], rows[j]['vid']) == gr:
                fc_plohoe.append('фасад не выровнен целиком: деталь %s той же группы %s/%s осталась прежней (шов), а деталь %s записана' % (rows[j]['chast'], gr[0], gr[1], rows[i]['chast']))
    if fc_plohoe:
        itog.update(status='otkaz', prichina='; '.join(sorted(set(fc_plohoe)))[:600])
        return itog, rows
    itog['deyst_vsego'] = len(plan)
    # --- Z3866 (1)(3): запрещённых записей 0 — ни в фурнитуре, ни в крышке; иначе модель не сдаётся
    zapr = Z.izmeneno_tekselov(arr, new, zash)
    krm_izm = Z.izmeneno_tekselov(arr, new, krm)
    itog['zapreshchennyh_zapisej'] = zapr
    itog['krishka_izmeneno'] = krm_izm
    print('проверка: изменено текселей в защите (фурнитура+кайма+крышка) %d, в островах крышки %d (оба должны быть 0); всего записано %d' % (zapr, krm_izm, int(izm.sum())), file=sys.stderr)
    if zapr or krm_izm:
        itog.update(status='otkaz', prichina='запрещённые записи: защита %d, крышка %d текселей — модель не сдаётся' % (zapr, krm_izm))
        return itog, rows
    if not plan:
        itog.update(status='nechego', prichina='ни одна деталь не прошла правила — оставлена прежняя модель (%s)' % '; '.join(sorted({(r['prichina'] or r['reshenie'])[:60] for r in rows})[:3]))
        return itog, rows
    cap = min(int(itog['bylo_bajt'] * (100 + M.VES_PROC) / 100), V.MAKS_BAYT)
    gb = Glb(open(baza, 'rb').read())
    q, avif, glb = fit_q(gb, Image.fromarray(new), cap)
    tmp = os.path.join(V_, 'rab', nid + '.glb')
    open(tmp, 'wb').write(glb)
    itog['stalo_bajt'] = len(glb)
    itog['ves_k_baze_proc'] = '%+.1f' % ((len(glb) - itog['bylo_bajt']) * 100.0 / itog['bylo_bajt'])
    ok, why = V.proverit(tmp, baza)
    vor = ['ok' if ok else 'ОТКАЗ к базе: ' + why]
    if os.path.exists(prev):
        ok2, why2 = V.proverit(tmp, prev)
        ok = ok and ok2
        vor.append('к прежней: ' + ('ok' if ok2 else 'ОТКАЗ: ' + why2))
    itog['vorota'] = '; '.join(vor)
    # атлас «после» — перечитанный из файла; шум — база, пропущенная через то же сжатие
    a_posle = np.array(Image.open(io.BytesIO(avif)).convert('RGB'))
    bio = io.BytesIO()
    Image.fromarray(arr).save(bio, 'AVIF', quality=q, speed=SPEED)
    a_kontrol = np.array(Image.open(io.BytesIO(bio.getvalue())).convert('RGB'))
    d, k, prev_s = M.sosedi(arr, a_posle, a_kontrol, izm)
    itog['sosedi_preshenie'] = '%.4f' % prev_s
    rmax = 0.0
    plohoe = []
    for i, (rezhim, val, cg) in plan.items():
        m_own = (excl[i] & ~rows[i]["_vyb"] if rows[i].get("_vyb") is not None else excl[i])
        m_own = m_own & ~np.any([kuski[k] for k in kuski if k[0] == i and k in ostavit], axis=0) if any(k[0] == i and k in ostavit for k in kuski) else m_own   # куски, оставленные швом, в итог детали не входят
        pix_p = C.lab_chasti(a_posle, m_own, fac3)
        rows[i]['dE00_posle'] = '%.2f' % float(DE00(np.median(pix_p, axis=0)[None, :], cg[None, :])[0])
        okf, def_ = Z.sverka_s_foto(np.median(pix_p, axis=0), rows[i]['_cel'], DE00)   # Z3866 (3): итог сверяем с фото
        rows[i]['dE00_foto'] = '' if def_ is None else '%.2f' % def_
        if okf is False:
            plohoe.append('деталь %s: итог далеко от фото ΔE00 %.1f > %.0f' % (rows[i]['chast'], def_, Z.FOTO_DE_MAX))
        if rezhim == 'ton' and not Z.volokno_vidno(C.lab_chasti(arr, m_own, fac3)[:, 0], pix_p[:, 0]):   # Z3866 (3): дерево ровно не заливаем — рисунок волокна остаётся
            plohoe.append('деталь %s: рисунок дерева пропал (σ светлоты после < %.0f %% до)' % (rows[i]['chast'], 100 * Z.VOLOKNO_STD_MIN))
        if rezhim == 'rovno':
            rp = K.razbros_p90(a_posle, (excl[i] & ~rows[i]["_vyb"] if rows[i].get("_vyb") is not None else excl[i]), DE00, lab_fn)
            rows[i]['razbros_p90'] = '%.2f' % rp
            rmax = max(rmax, rp)
    itog['razbros_p90_max'] = '%.2f' % rmax
    # --- Z4567 (2): нетронутые детали не изменились сверх шума кодека; у деталей «тон с фактурой» рисунок и ось волокна те же, что в «Было»
    izm_vse = np.zeros((h, w), bool)
    for m in mws.values():
        izm_vse |= m
    netr = {}
    for j, r in enumerate(rows):
        if j not in plan:
            mj = excl[j] & ~izm_vse & ~zash
            if mj.any():
                netr[r['chast']] = mj
    for imya, rz in FC.sosedi_detalej(netr, a_posle, a_kontrol, lab_fn, DE00, fc_pr).items():
        if rz['ok'] is False:
            plohoe.append('деталь %s не тронута, но изменилась: %.2f %% текселей сверх шума кодека (p99 ΔE00 %.1f)' % (imya, 100 * rz['dolya'], rz['de_p99']))
    for i, (rezhim, val, cg) in plan.items():
        if rezhim != 'ton':
            continue
        m_vol = excl[i] & ~rows[i]['_vyb'] if rows[i].get('_vyb') is not None else excl[i]
        L0 = np.zeros((h, w), np.float32)
        L1 = np.zeros((h, w), np.float32)
        L0[m_vol] = lab_fn(arr[m_vol])[:, 0]
        L1[m_vol] = lab_fn(a_posle[m_vol])[:, 0]
        vz = FC.volokno(L0, L1, m_vol, fc_pr)
        rows[i]['fasad_celikom'] = ('волокно: σ после/до %s, корреляция %s, ось %s°' % (vz['otnoshenie'], vz['korrelyaciya'], vz['ugol'])) if vz['ok'] is not None else ('волокно не мерили: ' + vz['prichina'])
        if vz['ok'] is False:
            plohoe.append('деталь %s: %s' % (rows[i]['chast'], vz['prichina']))
    if not ok:
        plohoe.append('вес: ' + itog['vorota'])
    if prev_s > M.SOSEDI_MAX:
        plohoe.append('соседи: изменено %.2f %% сверх шума' % (100 * prev_s))
    if rmax > K.RAZBROS_P90_MAX:
        plohoe.append('разброс на ровном после сжатия p90 %.2f > %.1f' % (rmax, K.RAZBROS_P90_MAX))
    itog['zalito_detalej'] = sum(rows[i]['reshenie'] in ('ровный', 'тон_с_фактурой') for i in plan)
    if plohoe:
        itog.update(status='otkaz', prichina='; '.join(plohoe))
    else:
        itog.update(status='sobrano', prichina='AVIF q%d; ждёт детектора пятен на кадрах' % q)
        os.replace(tmp, os.path.join(V_, 'glb', nid + '.glb'))
    return itog, rows


def main():
    V_ = os.path.join(R, 'vyhod')
    os.makedirs(V_ + '/tsv', exist_ok=True)
    itogi = []
    for nid in sys.argv[2:]:
        t0 = time.time()
        try:
            it, rows = odna(nid)
        except Exception as e:  # noqa: BLE001 — честно: ошибка = UNKNOWN с причиной
            it, rows = {'id': nid, 'status': 'UNKNOWN', 'prichina': K.prichina_oshibki(e)}, []
        with open('%s/tsv/%s-chasti.tsv' % (V_, nid), 'w', encoding='utf-8', newline='') as f:
            wr = csv.writer(f, delimiter='\t')
            wr.writerow(SHAPKA_CH)
            for r in rows:
                wr.writerow([r.get(c, '') for c in SHAPKA_CH])
        itogi.append(it)
        print(nid, it['status'], 'деталей', it.get('zalito_detalej'), 'вес', it.get('ves_k_baze_proc'), it.get('vorota'), '| соседи', it.get('sosedi_preshenie'), '| разброс', it.get('razbros_p90_max'), '|', it.get('prichina'), '%.0f c' % (time.time() - t0), flush=True)
    with open(V_ + '/itog.tsv', 'a', encoding='utf-8', newline='') as f:
        wr = csv.writer(f, delimiter='\t')
        if f.tell() == 0:
            wr.writerow(SHAPKA)
        for it in itogi:
            wr.writerow([it.get(c, '') for c in SHAPKA])


if __name__ == '__main__':
    main()
