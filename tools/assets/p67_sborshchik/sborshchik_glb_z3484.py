"""Z3484 (Z-A06, c4): ЕДИНЫЙ СБОРЩИК GLB (план Астры §4.1 S11, §4.2, §4.4; правило R23).

Что делает: берёт ОДНУ входную модель (последняя допустимая версия) и СЛОИ исполнителей (цвет, пятна, ткань, дерево, металл/зеркало), наложенные на ту же
картинку (атлас), и собирает из них один GLB. Картинка входа декодируется один раз, слои накладываются на числа (без пересжатия между шагами), потом ОДНО
итоговое кодирование с общим бюджетом веса (≤ +5 % к базе Z3401 и ≤ 5 МБ — пороги только в vorota_vesa.py). Геометрия не перекодируется (байт в байт).

Слой исполнителя — папка с двумя файлами (формат — `integrator_kontrakt.md`, раздел «Слои для сборщика»):
  sloj.json  {stage, product_id, base_sha256, tip, [materialy: {"<индекс материала>": {"metallicFactor": …}}], [razresheno_materialy: [индексы]]}
  sloj.npz   rgb (H,W,3 uint8), alfa (H,W uint8: где слой пишет и насколько), razresheno (H,W bool: что исполнителю разрешено по защитным маскам паспорта)
Правила, которые держит код (а не доверие к исполнителю):
  • слой сделан на ТОМ ЖЕ входе (base_sha256 = sha256 входа) — иначе «СТАРЫЙ_СЛОЙ»;
  • запись вне разрешённой маски = 0 пикселей (иначе «ЗАПИСЬ_ВНЕ_РАЗРЕШЕНИЯ»); разрешения нет — запрещено всё;
  • два слоя одного ранга не пишут в одну точку («КОНФЛИКТ_СЛОЁВ»); слои разных рангов (цвет → пятна → нанесение) накладываются по рангу, не по порядку подачи,
    поэтому порядок независимых слоёв результат не меняет; одинаковые параметры материала двумя слоями с разными значениями — «КОНФЛИКТ_МАТЕРИАЛА»;
  • соседи: точки вне слоёв (с каймой) в итоге сравниваются с КОНТРОЛЬНОЙ версией (тот же вход без слоёв, те же параметры кодека): p99 ΔE00 ≤ порога;
  • качество пересжатия — тот же критерий, что в Z3427 (медиана ΔE00 сверх пола кодека, p95); вес — ворота v2; не прошло — файла нет, причина названа;
  • слоёв нет (или ни один ничего не пишет) — вход возвращается без изменения, байт в байт («KEEP»).
Номеров товаров в коде нет (только в тестах). Пороги — `sborshchik_z3484.json` (только соседи, ранги, ключи материалов) и ves_v_dopusk_c4.py (качество), vorota_vesa.py (вес)."""
import argparse
import hashlib
import io
import itertools  # noqa: F401  (для тестов перестановок)
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import ves_v_dopusk_c4 as W  # noqa: E402  (кодек, поиск quality, меры потерь, предел веса)
import vorota_vesa as V  # noqa: E402
import vorota_vesa_stranica_v2 as VW  # noqa: E402

KONFIG = os.path.join(HERE, 'sborshchik_z3484.json')


def sha(b):
    return hashlib.sha256(b).hexdigest()


def prochitat_konfig(put=KONFIG):
    k = json.load(open(put, encoding='utf-8'))
    k['_sha256'] = sha(open(put, 'rb').read())
    return k


# ───────────────────────── слои ─────────────────────────

class OshibkaSloya(Exception):
    def __init__(self, status, prichina):
        Exception.__init__(self, prichina)
        self.status, self.prichina = status, prichina


def zagruzit_sloj(papka, vhod_sha, razmer, konf, chislo_materialov):
    """-> dict слоя; бросает OshibkaSloya. razmer = (h, w) картинки входа."""
    import numpy as np
    pj, pn = os.path.join(papka, 'sloj.json'), os.path.join(papka, 'sloj.npz')
    if not (os.path.isfile(pj) and os.path.isfile(pn)):
        raise OshibkaSloya('ОШИБКА_СЛОЯ', '%s: нет sloj.json или sloj.npz' % papka)
    m = json.load(open(pj, encoding='utf-8'))
    for k in ('stage', 'product_id', 'base_sha256', 'tip'):
        if not m.get(k):
            raise OshibkaSloya('ОШИБКА_СЛОЯ', '%s: в sloj.json нет поля %s' % (papka, k))
    if m['tip'] not in konf['rangi']:
        raise OshibkaSloya('ОШИБКА_СЛОЯ', '%s: неизвестный тип слоя «%s» (известны: %s)' % (m['stage'], m['tip'], ', '.join(sorted(konf['rangi']))))
    if m['base_sha256'] != vhod_sha:
        raise OshibkaSloya('СТАРЫЙ_СЛОЙ', '%s: слой сделан не на этом входе (base_sha256 %s…, вход %s…)' % (m['stage'], m['base_sha256'][:12], vhod_sha[:12]))
    z = np.load(pn, allow_pickle=False)
    for k in ('rgb', 'alfa', 'razresheno'):
        if k not in z.files:
            raise OshibkaSloya('ОШИБКА_СЛОЯ', '%s: в sloj.npz нет массива %s' % (m['stage'], k))
    rgb, alfa, raz = z['rgb'], z['alfa'], z['razresheno']
    h, w = razmer
    if rgb.shape != (h, w, 3) or rgb.dtype != np.uint8 or alfa.shape != (h, w) or alfa.dtype != np.uint8 or raz.shape != (h, w) or raz.dtype != np.bool_:
        raise OshibkaSloya('ОШИБКА_СЛОЯ', '%s: формат массивов не тот (нужны rgb %dx%dx3 uint8, alfa %dx%d uint8, razresheno %dx%d bool; пришло %s %s %s)' % (
            m['stage'], h, w, h, w, h, w, rgb.shape, alfa.shape, raz.shape))
    vne = int(((alfa > 0) & ~raz).sum())
    if vne:
        raise OshibkaSloya('ЗАПИСЬ_ВНЕ_РАЗРЕШЕНИЯ', '%s: слой пишет %d точек вне разрешённой маски' % (m['stage'], vne))
    mat = m.get('materialy') or {}
    razr_mat = {str(i) for i in (m.get('razresheno_materialy') or [])}
    for i, patch in mat.items():
        if not str(i).isdigit() or int(i) >= chislo_materialov:
            raise OshibkaSloya('ОШИБКА_СЛОЯ', '%s: материала %s в модели нет' % (m['stage'], i))
        if str(i) not in razr_mat:
            raise OshibkaSloya('ЗАПИСЬ_ВНЕ_РАЗРЕШЕНИЯ', '%s: правка материала %s, которого нет в razresheno_materialy' % (m['stage'], i))
        for kl, zn in patch.items():
            if kl not in konf['materialy_klyuchi']:
                raise OshibkaSloya('ЗАПИСЬ_ВНЕ_РАЗРЕШЕНИЯ', '%s: ключ материала «%s» сборщик не правит (можно: %s)' % (m['stage'], kl, ', '.join(konf['materialy_klyuchi'])))
            chisla = zn if isinstance(zn, list) else [zn]
            if (kl == 'baseColorFactor' and len(chisla) != 4) or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x <= 1 for x in chisla):
                raise OshibkaSloya('ОШИБКА_СЛОЯ', '%s: значение %s материала %s вне 0..1 или не той длины' % (m['stage'], kl, i))
    return {'stage': m['stage'], 'tip': m['tip'], 'rang': konf['rangi'][m['tip']], 'rgb': rgb, 'alfa': alfa, 'materialy': mat,
            'pikselej': int((alfa > 0).sum()), 'sha256_json': sha(open(pj, 'rb').read())}


def proverit_konflikty(sloi):
    """Слои одного ранга не пишут в одну точку; один параметр материала — одно значение. Бросает OshibkaSloya."""
    import numpy as np
    imena = [s['stage'] for s in sloi]
    for im in set(imena):
        if imena.count(im) > 1:
            raise OshibkaSloya('ДУБЛЬ_СЛОЯ', 'слой «%s» подан дважды' % im)
    po_rangam = {}
    for s in sloi:
        po_rangam.setdefault(s['rang'], []).append(s)
    for rang, gruppa in sorted(po_rangam.items()):
        for a, b in itertools.combinations(gruppa, 2):
            n = int(((a['alfa'] > 0) & (b['alfa'] > 0)).sum())
            if n:
                raise OshibkaSloya('КОНФЛИКТ_СЛОЁВ', 'слои «%s» и «%s» (ранг %d) пишут в одни и те же %d точек — несовместимые записи в одну поверхность' % (a['stage'], b['stage'], rang, n))
    zanyato = {}
    for s in sloi:
        for i, patch in s['materialy'].items():
            for kl, zn in patch.items():
                kluch = (str(i), kl)
                if kluch in zanyato and zanyato[kluch][1] != zn:
                    raise OshibkaSloya('КОНФЛИКТ_МАТЕРИАЛА', 'слои «%s» и «%s» по-разному задают %s материала %s' % (zanyato[kluch][0], s['stage'], kl, i))
                zanyato.setdefault(kluch, (s['stage'], zn))
    return np


def poryadok(sloi):
    """Детерминированный порядок наложения: ранг, потом имя этапа — НЕ порядок подачи."""
    return sorted(sloi, key=lambda s: (s['rang'], s['stage']))


def nalozhit(base, sloi_po_poryadku):
    """base (H,W,3 uint8) -> новая картинка. Точки с alfa=0 не меняются ни на бит."""
    import numpy as np
    out = base.copy()
    for s in sloi_po_poryadku:
        sel = s['alfa'] > 0
        if not sel.any():
            continue
        a = s['alfa'][sel].astype(np.uint16)[:, None]
        out[sel] = ((out[sel].astype(np.uint16) * (255 - a) + s['rgb'][sel].astype(np.uint16) * a + 127) // 255).astype(np.uint8)
    return out


def maska_s_kajmoj(sloi, razmer, blok):
    """Точки слоёв + кайма в целый блок (кодек работает блоками): True там, где результат может отличаться от контроля законно."""
    import numpy as np
    h, w = razmer
    zan = np.zeros((h, w), dtype=bool)
    for s in sloi:
        zan |= s['alfa'] > 0
    hb, wb = -(-h // blok), -(-w // blok)
    pad = np.zeros((hb * blok, wb * blok), dtype=bool)
    pad[:h, :w] = zan
    b = pad.reshape(hb, blok, wb, blok).any(axis=(1, 3))
    bp = np.pad(b, 1)
    d = np.zeros_like(b)
    for dy in (0, 1, 2):
        for dx in (0, 1, 2):
            d |= bp[dy:dy + hb, dx:dx + wb]
    return np.kron(d, np.ones((blok, blok), dtype=bool))[:h, :w]


# ───────────────────────── сборка ─────────────────────────

def _primenit_materialy(js, sloi):
    """Правит только указанные ключи указанных материалов; остальные записи JSON не трогает."""
    izmeneno = []
    for s in sloi:
        for i, patch in s['materialy'].items():
            pbr = js['materials'][int(i)].setdefault('pbrMetallicRoughness', {})
            for kl, zn in patch.items():
                pbr[kl] = zn
                izmeneno.append({'material': int(i), 'klyuch': kl, 'sloj': s['stage']})
    return izmeneno


def _ves(bajt, baza):
    st, pr = VW.proverit_baza(bajt, baza)
    return {'status': st, 'prichina': pr}


def _dek(avif, razmer):
    import numpy as np
    from PIL import Image
    d = Image.open(io.BytesIO(avif)).convert('RGB')
    if d.size != (razmer[1], razmer[0]):
        d = d.resize((razmer[1], razmer[0]), Image.LANCZOS)
    return np.array(d)


def _sosedi(dek_itog, dek_kontrol, vne_mask, lab):
    import numpy as np
    idx = np.flatnonzero(vne_mask.reshape(-1))
    if len(idx) == 0:
        return {'tochek': 0, 'de00_mediana': 0.0, 'de00_p99': 0.0}
    sh = max(1, len(idx) // 400000)
    idx = idx[::sh]
    a = lab.rgb2lab(dek_itog.reshape(-1, 3)[idx].reshape(-1, 1, 3)).reshape(-1, 3)
    b = lab.rgb2lab(dek_kontrol.reshape(-1, 3)[idx].reshape(-1, 1, 3)).reshape(-1, 3)
    de = lab.de00_arr(a, b)
    return {'tochek': int(len(de)), 'de00_mediana': round(float(np.median(de)), 3), 'de00_p99': round(float(np.percentile(de, 99)), 3)}


def _geometriya_ta_zhe(data, gl_bajty, razresheno_json_menyat):
    """Сверка независимым читателем (базовый Glb, не подменный класс): геометрия байт в байт, JSON вне картинки и названных материалов равен."""
    from n60_glb_zamena import Glb
    G0, G1 = Glb(data), Glb(gl_bajty)
    if G1.rest != G0.rest:
        return False, 'геометрия (байты после картинки) изменилась'
    a, b = json.loads(json.dumps(G0.js)), json.loads(json.dumps(G1.js))
    for k in ('bufferViews', 'buffers') + tuple(razresheno_json_menyat):
        a.pop(k, None)
        b.pop(k, None)
    if a != b:
        return False, 'JSON модели изменился вне картинки и разрешённых материалов'
    return True, None


def sobrat(data, papki_sloev, baza, konf=None, glb_cls=None, lab=None, shkaly=W.SHKALY, speedy=W.SPEEDY, de_med=None, de_p95=None):
    """data — байты входного GLB; papki_sloev — список папок слоёв. -> (отчёт, байты нового GLB | None)."""
    import numpy as np
    from PIL import Image
    konf = konf or prochitat_konfig()
    de_med = W.DE_MED_MAKS if de_med is None else de_med
    de_p95 = W.DE_P95_MAKS if de_p95 is None else de_p95
    vhod_sha = sha(data)
    rep = {'versiya': konf['versiya'], 'konfig_sha256': konf['_sha256'], 'vhod_sha256': vhod_sha, 'bajt_bylo': len(data), 'baza': baza, 'kodirovanij_itogovyh': 1,
           'dekodirovanij_vhoda': 1, 'sloi': [], 'konflikty': []}
    if not baza:
        rep['status'], rep['prichina'] = 'НЕТ_БАЗЫ', 'в манифесте нет базы веса — R23 проверить нельзя'
        return rep, None
    if glb_cls is None:
        import n60_glb_zamena as Z
        glb_cls = Z.Glb
    if lab is None:
        import n60_lab_dovodka as lab
    try:
        G = glb_cls(data)
        img = G.image()
    except Exception as ex:  # noqa: BLE001
        rep['status'], rep['prichina'] = 'ОШИБКА_ФОРМАТА', 'структура файла не та (картинка не в bufferView 0): %s: %s' % (type(ex).__name__, str(ex)[:100])
        return rep, None
    base = np.array(img)
    razmer = base.shape[:2]
    n_mat = len(G.js.get('materials', []))
    try:
        sloi = [zagruzit_sloj(p, vhod_sha, razmer, konf, n_mat) for p in papki_sloev]
        proverit_konflikty(sloi)
    except OshibkaSloya as ex:
        rep['status'], rep['prichina'] = ex.status, ex.prichina
        return rep, None
    rabochie = [s for s in sloi if s['pikselej'] or s['materialy']]
    rep['sloi'] = [{'stage': s['stage'], 'tip': s['tip'], 'rang': s['rang'], 'pikselej': s['pikselej'], 'materialy': sorted(s['materialy']), 'sha256_json': s['sha256_json']} for s in poryadok(sloi)]
    if not rabochie:
        rep['status'], rep['prichina'] = 'KEEP', 'ни один слой ничего не пишет — вход возвращён без изменения, байт в байт'
        rep['bajt_stalo'], rep['sha256_stalo'] = len(data), vhod_sha
        rep['ves'] = _ves(len(data), baza)
        return rep, data
    sloi = poryadok(rabochie)
    rep['poryadok'] = [s['stage'] for s in sloi]
    lim = W.predel(baza)
    cap = lim - int(math.ceil(lim * W.ZAPAS_PROC / 100))
    rep['predel'], rep['cel_bajt'] = lim, cap
    itog = nalozhit(base, sloi)
    izm = int((itog != base).any(axis=2).sum())
    rep['izmeneno_pikselej'] = izm
    G.js = json.loads(json.dumps(G.js))
    rep['materialy_izmeneno'] = _primenit_materialy(G.js, sloi)
    vne = ~maska_s_kajmoj(sloi, razmer, konf['kayma_blok'])
    rep['vne_slojov_pikselej'] = int(vne.sum())
    img_itog = Image.fromarray(itog)
    img_kontrol = img
    rep['pol'] = W._pol(img_itog, lab)
    rep['kartinka'] = {'w': razmer[1], 'h': razmer[0], 'bajt': len(G.img_bytes), 'geometriya_bajt': len(data) - len(G.img_bytes)}
    kand = []
    for k in shkaly:
        pic = img_itog if k == 1.0 else img_itog.resize((max(8, int(razmer[1] * k)), max(8, int(razmer[0] * k))), Image.LANCZOS)
        ctrl = img_kontrol if k == 1.0 else img_kontrol.resize(pic.size, Image.LANCZOS)
        proshel = False
        for sp in speedy:
            r = W._poisk(G, pic, cap, sp)
            if r is None:
                kand.append({'masshtab': k, 'speed': sp, 'status': 'не влезает даже при quality=%d' % W.Q_DO})
                continue
            q, av, gl = r
            m = W._poteri(itog, _dek(av, razmer), lab)
            sos = _sosedi(_dek(av, razmer), _dek(W._avif(ctrl, q, sp), razmer), vne, lab)
            kq = m['de00_mediana'] - rep['pol']['de00_mediana'] <= de_med and m['de00_p95'] <= de_p95
            ks = sos['de00_p99'] <= konf['sosedi_p99_maks']
            kand.append(dict(m, masshtab=k, speed=sp, quality=q, bajt=len(gl), obraz_bajt=len(av), sosedi=sos, kachestvo_ok=bool(kq), sosedi_ok=bool(ks), _glb=gl, status='ok'))
            proshel = proshel or (kq and ks)
        if proshel:
            break
    rep['kandidaty'] = [{k: v for k, v in c.items() if k != '_glb'} for c in kand]
    gotovye = [c for c in kand if c['status'] == 'ok']
    if not gotovye:
        rep['status'], rep['prichina'] = 'ВЕС_НЕ_ВЛЕЗАЕТ', 'ни один масштаб не укладывает файл в предел %d Б: геометрия %d Б, картинка при quality=%d — минимум' % (cap, rep['kartinka']['geometriya_bajt'], W.Q_DO)
        return rep, None
    dobrye = [c for c in gotovye if c['kachestvo_ok'] and c['sosedi_ok']]
    luchshij = min(dobrye or gotovye, key=lambda c: (c['de00_mediana'], -c['masshtab'], c['speed']))
    rep['vybrano'] = {k: v for k, v in luchshij.items() if k != '_glb'}
    if not dobrye:
        if not luchshij['sosedi_ok']:
            rep['status'] = 'СОСЕДИ_ИЗМЕНИЛИСЬ'
            rep['prichina'] = 'лучший кандидат: соседи (вне слоёв) отличаются от контроля, p99 ΔE00 %.2f > %.1f — слои «потекли» в чужие детали или пересжатие их испортило' % (luchshij['sosedi']['de00_p99'], konf['sosedi_p99_maks'])
        else:
            rep['status'] = 'ПОТЕРЯ_ВИДНА'
            rep['prichina'] = 'лучший кандидат: медиана ΔE00 сверх пола %.2f (порог %.1f), p95 %.2f (порог %.1f) — картинка заметно хуже' % (
                luchshij['de00_mediana'] - rep['pol']['de00_mediana'], de_med, luchshij['de00_p95'], de_p95)
        return rep, None
    gl = luchshij['_glb']
    rep['bajt_stalo'], rep['sha256_stalo'] = len(gl), sha(gl)
    rep['ves'] = _ves(len(gl), baza)
    ok_geom, pr = _geometriya_ta_zhe(data, gl, ('materials',) if rep['materialy_izmeneno'] else ())
    rep['geometriya_ta_zhe'] = ok_geom
    if rep['materialy_izmeneno'] and ok_geom:
        # правились только названные ключи названных материалов
        from n60_glb_zamena import Glb as _Glb
        j0, j1 = json.loads(json.dumps(_Glb(data).js)), _Glb(gl).js
        razresheno = {(m['material'], m['klyuch']) for m in rep['materialy_izmeneno']}
        for i, (a, b) in enumerate(zip(j0.get('materials', []), j1.get('materials', []))):
            for kl in set((a.get('pbrMetallicRoughness') or {})) | set((b.get('pbrMetallicRoughness') or {})):
                if (a.get('pbrMetallicRoughness') or {}).get(kl) != (b.get('pbrMetallicRoughness') or {}).get(kl) and (i, kl) not in razresheno:
                    ok_geom, pr = False, 'материал %d: изменён ключ %s без слоя' % (i, kl)
            a2, b2 = dict(a), dict(b)
            a2.pop('pbrMetallicRoughness', None)
            b2.pop('pbrMetallicRoughness', None)
            if a2 != b2:
                ok_geom, pr = False, 'материал %d: изменено лишнее' % i
    if not ok_geom:
        rep['status'], rep['prichina'] = 'ГЕОМЕТРИЯ_ИЗМЕНИЛАСЬ', pr
        return rep, None
    if rep['ves']['status'] != 'ОК':
        rep['status'], rep['prichina'] = 'ВЕС_НЕ_ПРОШЁЛ', 'ворота веса v2: %s' % rep['ves'].get('prichina', rep['ves']['status'])
        return rep, None
    rep['status'] = 'СОБРАНО'
    rep['prichina'] = '%d слоёв (%s) → один GLB: %d Б, масштаб %.2f, quality %d; соседи p99 ΔE00 %.2f ≤ %.1f; вес %s' % (
        len(sloi), ', '.join(s['stage'] for s in sloi), len(gl), luchshij['masshtab'], luchshij['quality'], luchshij['sosedi']['de00_p99'], konf['sosedi_p99_maks'], rep['ves']['status'])
    return rep, gl


KOLONKA_POSLEDNYAYA = 'последняя_допустимая_версия_(источник:байт:sha16:путь)'      # колонка 14 manifest-67-baza.tsv (Z3401)


def svesti_vhod_s_manifestom(data, manifest, n):
    """Вход обязан быть «последней допустимой версией» товара из манифеста (решение директора 31.12, ❓50): совпали и число байт, и первые 16 знаков sha256.
    -> None, если вход тот; иначе строка-причина. Нет строки товара, пустая колонка или её формат не тот — тоже причина (молча не пропускаем)."""
    strok = VW.prochitat_manifest(manifest).get(n)
    if strok is None:
        return 'в манифесте нет товара %d — вход сверить не с чем' % n
    znach = (strok['strok'].get(KOLONKA_POSLEDNYAYA) or '').strip()
    chasti = znach.split(':', 3)
    if len(chasti) != 4 or not chasti[1].isdigit() or not re.fullmatch(r'[0-9a-f]{16}', chasti[2]):
        return 'в манифесте у товара %d нет последней допустимой версии в виде «источник:байт:sha16:путь» (там «%s»)' % (n, znach[:60])
    if len(data) != int(chasti[1]) or sha(data)[:16] != chasti[2]:
        return 'вход — не последняя допустимая версия: в манифесте %s %s Б sha %s…, пришло %d Б sha %s…' % (chasti[0], chasti[1], chasti[2], len(data), sha(data)[:16])
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description='Z3484: единый сборщик GLB из слоёв исполнителей')
    ap.add_argument('--glb', required=True, help='входная модель (последняя допустимая версия из манифеста)')
    ap.add_argument('--sloi', nargs='*', default=[], help='папки слоёв (sloj.json + sloj.npz)')
    ap.add_argument('--baza', type=int)
    ap.add_argument('--manifest')
    ap.add_argument('--pid')
    ap.add_argument('--out', required=True)
    ap.add_argument('--imya')
    ap.add_argument('--konfig', default=KONFIG)
    a = ap.parse_args(argv)
    baza = a.baza
    n = None
    if a.manifest:
        n = int(''.join(c for c in (a.pid or '') if c.isdigit()) or 0)
        baza = VW.prochitat_manifest(a.manifest).get(n, {}).get('baza_bajt')
    imya = a.imya or os.path.splitext(os.path.basename(a.glb))[0]
    import cepochka_z2017 as CZ
    if not CZ.vyhod_dopustim(a.out, HERE):
        print('ОТКАЗ: выход %s вне p67/ или в живой папке' % a.out)
        return 2
    os.makedirs(a.out, exist_ok=True)
    data = open(a.glb, 'rb').read()
    pr = svesti_vhod_s_manifestom(data, a.manifest, n) if a.manifest else None          # манифест задан — вход обязан быть его последней допустимой версией
    if pr:
        rep = {'versiya': prochitat_konfig(a.konfig)['versiya'], 'vhod_sha256': sha(data), 'bajt_bylo': len(data), 'baza': baza, 'sloi': [], 'konflikty': [],
               'status': 'ВХОД_НЕ_ПОСЛЕДНИЙ', 'prichina': pr, 'vhod': a.glb}
        json.dump(rep, open(os.path.join(a.out, '%s-sborka.json' % imya), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('%s\t%s\t%s' % (imya, rep['status'], pr))
        return 1
    rep, gl = sobrat(data, a.sloi, baza, prochitat_konfig(a.konfig))
    rep['vhod'] = a.glb
    rep['vhod_sverono_s_manifestom'] = bool(a.manifest)
    if gl is not None and rep['status'] == 'СОБРАНО':
        open(os.path.join(a.out, '%s.glb' % imya), 'wb').write(gl)
    json.dump(rep, open(os.path.join(a.out, '%s-sborka.json' % imya), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('%s\t%s\t%s' % (imya, rep['status'], rep.get('prichina', '')))
    return 0 if rep['status'] in ('СОБРАНО', 'KEEP') else 1


if __name__ == '__main__':
    sys.exit(main())
