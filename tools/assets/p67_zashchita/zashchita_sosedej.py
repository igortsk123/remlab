#!/usr/bin/env python3
"""zashchita_sosedej.py — Z3485 (Z-A07, r3, 31.12.2026): один шаг «защита соседей» по маскам деталей паспорта p7.
Объединяет (не копируя) проверки: «ткань не на металле/дереве» (tkan_ne_na_metall.py, Z2304), форму/хеш треугольников (gate_nanesenie.py, Z1997/Z2183) и контрольное пересжатие.
План Астры: astra-5/otvet.md §2 R05, R22, §8.2. Номеров товаров в коде нет (только в тестах). Живые файлы и страницу не трогает: читает Было/Стало и паспорт, пишет только в --out.

Что нового относительно Z2304 (дыры, найденные в коде):
  1. класс детали — из ПАСПОРТА p7 (материал → семейство), а не из f5; защищена любая деталь, чьё семейство не совпадает с семейством этапа (--etap), в т. ч. unknown и geometry_mismatch;
  2. статус «мало» больше не прячет защищаемую деталь: зона оценки — тексели, где нет ни одной РАЗРЕШЁННОЙ детали (стыки с разрешённой деталью не считаются, но выводятся числом `stik_tekselej`);
     деталь без оцениваемых текселей — `malo_obyazat`, итог модели UNKNOWN, не «чисто»; заметно изменённая мелочь (>= MALO_FAIL_MIN текселей, доля > MALO_FAIL_DOLYA) — FAIL;
  3. форма: хеш треугольников/вершин до/после через gate_nanesenie.geom (строже габарита 0,1 % из R05: любое движение вершин — FAIL); нельзя сверить — UNKNOWN;
  4. итог модели: FAIL | UNKNOWN | OK; OK только когда ВСЕ защищаемые детали оценены и чисты и оценена хотя бы одна.
  5. (Z4308, Астра №11 «ножки чистые») кайма KAJMA_PX = 2 px вокруг разрешённых деталей не оценивается (шов атласа и сглаживание ΔE заходят на соседа на 1–2 px);
     всё, что изменено дальше каймы на защищаемой детали (металл, дерево, пластик, остальное не-ткань), считается; число текселей каймы выводится (`kajma_tekselej`).
     Код проверки `tkan_ne_na_metall.py` лежит в репо рядом (tools/assets/p67_tkan/), один источник.
Пороги — рабочие, старт; под результат не менять (в правилах проекта их нет): доля изменённых текселей ≤ 1 % за вычетом шума контрольного пересжатия."""
import csv
import hashlib
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
VERS = hashlib.sha256(open(os.path.abspath(__file__), 'rb').read()).hexdigest()[:16]

DOLYA_MAX = 0.01          # доля изменённых текселей защищаемой детали (за вычетом шума) — выше FAIL
MIN_TEKSELEJ = 200        # меньше оцениваемых текселей — деталь «мало»
MALO_FAIL_MIN = 20        # у «мало»: от стольких текселей уже можно сказать «изменена»…
OBSHCHIJ_MAX = 0.5        # доля общих с разрешённой деталью текселей, выше которой «ok» не ставим (UNKNOWN: общий UV)
MALO_FAIL_DOLYA = 0.5    # …если изменено больше этой доли — FAIL, не «мало»
KAJMA_PX = 2             # кайма вокруг разрешённых деталей, px: не оценивается (Z4308)

ETAPY = {'tkan': 'fabric', 'derevo': 'wood', 'metall': 'metal', 'zerkalo': 'mirror', 'steklo': 'glass', 'kozha': 'leather'}
PREF = (('wood', 'wood'), ('panel', 'wood'), ('chrome', 'metal'), ('black_metal', 'metal'), ('metal', 'metal'), ('mirror', 'mirror'), ('glass', 'glass'),
        ('leather', 'leather'), ('eco_leather', 'leather'), ('fabric', 'fabric'), ('velour', 'fabric'), ('boucle', 'fabric'), ('rogozhka', 'fabric'), ('chenille', 'fabric'))


def semejstvo(material):
    """материал паспорта → семейство (fabric | wood | metal | mirror | glass | leather) или None (unknown). Панели — семейство дерева (плитные материалы)."""
    m = str(material or '')
    for p, s in PREF:
        if m.startswith(p):
            return s
    return None


def zashchishchennye(pasport, etap):
    """{ключ маски (id детали пака, '' — остаток пака): dict(zashch: bool, semejstvo, material, status, part_id)}.
    Разрешена (zashch=False) только деталь со status=planned, чьё семейство = семейство этапа; все остальные — защищены (unknown, geometry_mismatch — тоже)."""
    etapy = [e for e in str(etap).split(',') if e]
    for e in etapy:
        if e not in ETAPY:
            raise ValueError('неизвестный этап %r (есть: %s)' % (e, ', '.join(sorted(ETAPY))))
    if not etapy:
        raise ValueError('этап не задан')
    sem_etapa = set(ETAPY[e] for e in etapy)       # несколько этапов через запятую — итоговая модель после нескольких шагов
    pretend = {}      # ключ маски -> [детали паспорта, которым он принадлежит]: общий pack_id у двух деталей — обычное дело (ткань и хром на одной грани)
    for d in pasport.get('parts', []):
        keys = list(d.get('pack_ids') or [])
        if d.get('part_id') == 'ostatok' and not keys:
            keys = ['']
        for k in keys:
            pretend.setdefault(k, []).append(d)
    out = {}
    for k, ds in pretend.items():
        # общий ключ: решает ПЕРЕСЕЧЕНИЕ по приоритету материалов (mirror > glass > chrome > black_metal > metal > прочее > ткань, как в паспорте p7);
        # итог не зависит от порядка деталей в паспорте (сортировка по приоритету, затем по part_id и материалу)
        d = sorted(ds, key=lambda x: (_rang(x.get('material')), str(x.get('part_id')), str(x.get('material'))))[0]
        sem = semejstvo(d.get('material'))
        razresh = d.get('status') == 'planned' and sem in sem_etapa
        out[k] = dict(zashch=not razresh, semejstvo=sem, material=d.get('material'), status=d.get('status'), part_id=d.get('part_id'),
                      v_pasporte=True, obshchij=len(ds) > 1)
    return out


RANG_PRIORITET = ('mirror', 'glass', 'chrome', 'black_metal', 'metal')        # старше — сильнее; всё прочее (дерево, кожа, unknown) — ниже металла, ткань — ниже всего


def _rang(material):
    m = str(material or '')
    for i, p in enumerate(RANG_PRIORITET):
        if m.startswith(p):
            return i
    return len(RANG_PRIORITET) + (1 if semejstvo(m) == 'fabric' else 0)


def rasshirit(mask, px):
    """маска, расширенная на px пикселей во все стороны (по шагу 3×3, как расстояние Чебышёва); px=0 — как есть"""
    m = mask.copy()
    for _ in range(int(px)):
        p = np.pad(m, 1)
        m = (p[:-2, :-2] | p[:-2, 1:-1] | p[:-2, 2:] | p[1:-1, :-2] | p[1:-1, 1:-1] | p[1:-1, 2:] | p[2:, :-2] | p[2:, 1:-1] | p[2:, 2:])
    return m


def ocenit(izm, masks, zash, izm_kontrol=None, dolya_max=DOLYA_MAX, min_t=MIN_TEKSELEJ, kajma=KAJMA_PX):
    """izm — bool-карта «изменено» до/после; masks — {ключ: bool-маска детали}; zash — результат zashchishchennye; izm_kontrol — та же карта «Было против пересжатого Было» (шум).
    Зона защищаемой детали = её маска минус тексели, где есть любая РАЗРЕШЁННАЯ деталь, минус кайма kajma px вокруг разрешённых (Z4308). → строки по деталям."""
    razresh = np.zeros(izm.shape, bool)
    for k, z in zash.items():
        if not z['zashch'] and k in masks:
            razresh |= masks[k]
    razresh_k = rasshirit(razresh, kajma)      # разрешённые + кайма
    zash = dict(zash)
    for k in masks:
        if k not in zash:      # ключ маски, которого нет в паспорте: деталь модели без записи — ЗАЩИЩЕНА, любое изменение (> допуска) — FAIL (дыра p20: раньше не оценивалась)
            zash[k] = dict(zashch=True, semejstvo=None, material=None, status='net_v_pasporte', part_id=None, v_pasporte=False, obshchij=False)
    rows = []
    for k in sorted(zash):
        z = zash[k]
        m = masks.get(k)
        row = dict(id=k, part_id=z['part_id'], material=z['material'], semejstvo=z['semejstvo'], zashch=z['zashch'], v_pasporte=z.get('v_pasporte', True), obshchij_klyuch=z.get('obshchij', False))
        if m is None:
            row.update(status='netu_maski' if z['zashch'] else 'razresheno', tekselej=0, stik_tekselej=0, izm_chistaya=None)
            rows.append(row)
            continue
        zona = m & ~razresh_k
        n = int(zona.sum())
        stik = int((m & razresh).sum())
        kajma_t = int((m & razresh_k & ~razresh).sum())
        if not z['zashch']:
            row.update(status='razresheno', tekselej=n, stik_tekselej=stik, izm_chistaya=None)
            rows.append(row)
            continue
        dol = float((izm & zona).sum()) / n if n else None
        kd = (float((izm_kontrol & zona).sum()) / n if n else 0.0) if izm_kontrol is not None else 0.0
        chist = None if dol is None else max(0.0, dol - kd)
        if n == 0:
            st = 'malo_obyazat'
        elif n < min_t:
            st = 'FAIL' if (n >= MALO_FAIL_MIN and chist > MALO_FAIL_DOLYA) else 'malo_obyazat'
        else:
            st = 'FAIL' if chist > dolya_max else 'ok'
        if st == 'ok' and stik > OBSHCHIJ_MAX * (stik + n + kajma_t):
            st = 'obshchij_uv'       # большая часть детали делит тексели с разрешённой: изменение там не отличить от законного (S05) — не «ok»
        row.update(status=st, tekselej=n, stik_tekselej=stik, kajma_tekselej=kajma_t, izm_dolya=dol, kontrol_dolya=kd, izm_chistaya=chist)
        rows.append(row)
    return rows


PRICHINA_NE = {'netu_maski': 'нет маски (%d, %d)', 'malo_obyazat': 'мало своих текселей (%d, стыков %d)',
               'obshchij_uv': 'общий UV с разрешённой деталью (своих текселей %d, общих %d)'}


def itog(rows, forma=None):
    """forma — dict(status: ok|FAIL|UNKNOWN, prichina) или None (не сверялась = UNKNOWN). → (status OK|FAIL|UNKNOWN, причины[])."""
    pr = []
    fail = [r for r in rows if r['status'] == 'FAIL']
    zash = [r for r in rows if r['zashch']]
    ne = [r for r in zash if r['status'] in ('malo_obyazat', 'netu_maski', 'obshchij_uv')]
    ok = [r for r in zash if r['status'] == 'ok']
    for r in fail:
        pr.append('деталь %s (%s) изменена: %.1f %% текселей' % (r['id'] or 'остаток', r['material'] or 'нет в паспорте', 100 * (r['izm_chistaya'] or 0)))
    if forma is None:
        pr.append('форма не сверена')
    elif forma['status'] == 'FAIL':
        pr.append('форма: %s' % forma['prichina'])
    elif forma['status'] == 'UNKNOWN':
        pr.append('форма не сверена: %s' % forma['prichina'])
    if fail or (forma and forma['status'] == 'FAIL'):
        return 'FAIL', pr
    for r in ne:
        pr.append('защищаемая деталь %s (%s) не оценена: %s' % (r['id'] or 'остаток', r['material'] or 'нет в паспорте', PRICHINA_NE[r['status']] % (r['tekselej'], r['stik_tekselej'])))
    if ne or not ok or forma is None or forma['status'] != 'ok':
        if not ok and not ne:
            pr.append('нет ни одной оценённой защищаемой детали')
        return 'UNKNOWN', pr
    return 'OK', pr


# ───────────────────────── ввод-вывод (cpu1) ─────────────────────────
def _tkan():
    sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'p67_tkan'))      # один источник — в репо (Z4308), не /mnt/a2
    import tkan_ne_na_metall as T
    return T


def atlas_glb(T, path):
    """основная картинка GLB → RGB uint8; у файла, где картинка не в bufferView 0 (после gltfpack), — через gate_nanesenie.kartinka_osnovnaya"""
    try:
        return T.atlas(path)
    except AssertionError:
        sys.path.insert(0, os.environ.get('GATE_KOD') or HERE)
        import gate_nanesenie as G
        im = G.kartinka_osnovnaya(open(path, 'rb').read())
        if im is None:
            raise ValueError('в GLB нет картинки baseColor')
        return np.array(im)


def perekodirovat(rgb, cap, q_from=56, q_to=22, step=2):
    """картинка → AVIF с наибольшим quality, при котором ≤ cap байт (как Glb.fit при нанесении; cap — размер прежнего файла) → (RGB, q)"""
    import io
    from PIL import Image
    pic = Image.fromarray(rgb)
    for q in range(q_from, q_to - 1, -step):
        bio = io.BytesIO()
        pic.save(bio, 'AVIF', quality=q, speed=4)
        if bio.tell() <= cap or q - step < q_to:
            return np.array(Image.open(io.BytesIO(bio.getvalue())).convert('RGB')), q


def proverit_paru(W, nid, bylo, stalo, pasport_put, etap, kontrol=True):
    """одна пара GLB (Было → Стало) по паспорту и этапу. → dict(status, prichiny, rows, izmereniya)"""
    T = _tkan()
    pas = json.load(open(pasport_put, encoding='utf-8'))
    zash = zashchishchennye(pas, etap)
    a0, a1 = atlas_glb(T, bylo), atlas_glb(T, stalo)
    if a0.shape != a1.shape:
        return dict(status='UNKNOWN', prichiny=['размер картинки разный %s и %s' % (a0.shape, a1.shape)], rows=[], izmereniya={})
    g, det, zam = T.geometriya_i_detali(W, nid)
    if g is None:
        return dict(status='UNKNOWN', prichiny=['нет масок деталей: %s' % zam], rows=[], izmereniya={})
    UV, F = g
    h, w = a0.shape[:2]
    masks, cover = T.maski_detalej(UV[F] * np.array([w, h]), det, (h, w))
    izm = T.izmennye(a0, a1)
    izk = None
    qk = None
    if kontrol:
        try:
            kon, qk = T.kontrol_shuma(bylo, os.path.getsize(bylo))
        except AssertionError:      # картинка не в bufferView 0 (файл страницы после gltfpack) — то же сжатие по картинке
            kon, qk = perekodirovat(a0, os.path.getsize(bylo))
        izk = T.izmennye(a0, kon)
    rows = ocenit(izm, masks, zash, izk)
    forma = forma_glb(bylo, stalo)
    st, pr = itog(rows, forma)
    return dict(status=st, prichiny=pr, rows=rows, forma=forma,
                izmereniya=dict(zametka_masok=zam, shum_avif_q=qk, izm_vsego=float(izm.mean()), shum_vsego=None if izk is None else float(izk.mean()), etap=etap, vers_koda=VERS))


def forma_glb(bylo, stalo):
    """хеш треугольников и габарит через gate_nanesenie (Z1997); нет модуля или сбой — UNKNOWN с причиной"""
    try:
        sys.path.insert(0, os.environ.get('GATE_KOD') or HERE)
        import gate_nanesenie as G
        g0, g1 = G.geom(open(bylo, 'rb').read()), G.geom(open(stalo, 'rb').read())
    except Exception as e:  # noqa: BLE001
        return dict(status='UNKNOWN', prichina='%s: %s' % (type(e).__name__, str(e)[:120]))
    if g0 != g1:
        return dict(status='FAIL', prichina='хеш треугольников/вершин изменился (Было %s… ≠ Стало %s…)' % (g0[0][:12], g1[0][:12]))
    return dict(status='ok', prichina='')


def sha256_faila(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def bylo_iz_manifesta(manifest, pid):
    """«Было» для сверки = последняя допустимая версия из манифеста Z3401 (колонка `последняя_допустимая_версия_(источник:байт:sha16:путь)`), её путь и sha16.
    → (путь, sha16, None) или (None, None, причина). Хеш файла сверяет вызывающий: не совпал — UNKNOWN."""
    if not manifest or not os.path.isfile(manifest):
        return None, None, 'манифеста нет (%s)' % manifest
    try:
        n = int(str(pid).lstrip('nN'))
    except ValueError:
        return None, None, 'номер товара не разобран: %r' % pid
    with open(manifest, encoding='utf-8', newline='') as f:
        rd = csv.DictReader(f, delimiter='\t')
        kol = next((c for c in (rd.fieldnames or []) if c.startswith('последняя_допустимая_версия')), None)
        if kol is None or 'n' not in (rd.fieldnames or []):
            return None, None, 'в манифесте нет колонки последней допустимой версии'
        for r in rd:
            if str(r.get('n', '')).strip().isdigit() and int(r['n']) == n:
                v = (r.get(kol) or '').strip()
                p = v.split(':', 3)
                if len(p) != 4 or not p[3]:
                    return None, None, 'в манифесте у товара нет последней допустимой версии (%r)' % v[:60]
                return p[3], p[2], None
    return None, None, 'товара нет в манифесте'


def etap_iz_argumentov(etap, stage):
    """--etap (семейства через запятую) или --stage (имя этапа интегратора: tkan, derevo, metall, zerkalo, …); нет обоих — None"""
    return (etap or stage or None)


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description='Защита соседей (Z3485); вызов по контракту интегратора: --pid --in --pasport --out --attempt (+ --etap или --stage)')
    ap.add_argument('--pid', required=True)
    ap.add_argument('--in', dest='vhod', required=True, help='проверяемый GLB (Стало): его sha256 — input_sha256 в stage.json')
    ap.add_argument('--pasport', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--attempt', type=int, default=1)
    ap.add_argument('--etap', help='этап(ы) через запятую: %s' % ','.join(sorted(ETAPY)))
    ap.add_argument('--stage', help='имя этапа интегратора (как --etap, если оно из списка семейств)')
    ap.add_argument('--bylo', help='«Было» — GLB до этапа; нет — последняя допустимая версия из манифеста Z3401')
    ap.add_argument('--manifest', default=os.path.join(HERE, 'manifest-67-baza.tsv'))
    ap.add_argument('--w', default='/mnt/a2/n41k/n60')
    ap.add_argument('--bez-kontrolya', action='store_true')
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    bylo, prichiny_vhoda = a.bylo, []
    if not bylo:
        bylo, sha16, why = bylo_iz_manifesta(a.manifest, a.pid)
        if bylo is None:
            prichiny_vhoda.append('«Было» не задано: %s' % why)
        elif not os.path.isfile(bylo) or sha256_faila(bylo)[:16] != sha16:
            prichiny_vhoda.append('«Было» из манифеста не совпало по sha16 или нет файла (%s)' % bylo)
            bylo = None
    etap = etap_iz_argumentov(a.etap, a.stage)
    if not etap:
        prichiny_vhoda.append('этап не задан (--etap или --stage): без него нельзя решить, что разрешено менять')
    if prichiny_vhoda or not os.path.isfile(a.vhod):
        if not os.path.isfile(a.vhod):
            prichiny_vhoda.append('нет файла --in: %s' % a.vhod)
        r = dict(status='UNKNOWN', prichiny=prichiny_vhoda, rows=[], izmereniya={})
    else:
        try:
            r = proverit_paru(a.w, a.pid, bylo, a.vhod, a.pasport, etap, kontrol=not a.bez_kontrolya)
        except Exception as e:  # noqa: BLE001 — любая ошибка = UNKNOWN с причиной, не «чисто»
            import traceback
            gde = [x.strip() for x in traceback.format_exc().splitlines() if x.strip().startswith('File')][-1:]
            r = dict(status='UNKNOWN', prichiny=['ошибка: %s: %s %s' % (type(e).__name__, e, ' '.join(gde)[-160:])], rows=[], izmereniya={})
    os.makedirs(a.out, exist_ok=True)
    sha_in = sha256_faila(a.vhod) if os.path.isfile(a.vhod) else None
    doc = dict(stage='zashchita_sosedej', product_id=a.pid, input_sha256=sha_in, bylo=bylo, bylo_sha256=sha256_faila(bylo) if bylo and os.path.isfile(bylo) else None,
               status=r['status'], izmereniya=r.get('izmereniya', {}), prichina='; '.join(r['prichiny']), detali=r['rows'], forma=r.get('forma'), vers_koda=VERS)
    json.dump(doc, open(os.path.join(a.out, 'zashchita.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    # stage.json — контракт интегратора (integrator_kontrakt.md): input_sha256 = sha256 файла --in; проверочный шаг файла не выпускает: output_glb = --in, тот же хеш
    stage = dict(stage='zashchita_sosedej', product_id=a.pid, input_sha256=sha_in, status=r['status'], output_glb=os.path.abspath(a.vhod),
                 output_sha256=sha_in, izmereniya=dict(r.get('izmereniya', {}), detalej=len(r['rows']), attempt=a.attempt, bylo_sha256=doc['bylo_sha256']), prichina=doc['prichina'])
    json.dump(stage, open(os.path.join(a.out, 'stage.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    print(a.pid, r['status'], '; '.join(r['prichiny'])[:300])
    return 0       # контракт: 0 — исполнитель отработал, итог в status (не 0 интегратор считает «ОШИБКА» и повторяет)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
