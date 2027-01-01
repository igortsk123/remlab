"""Z3427 (c4): ужать картинку (AVIF) в GLB страницы, чтобы модель уложилась в допуск веса владельца (TG 1551): не больше +5 % к БАЗЕ (манифест Z3401) и не больше 5 МБ.
Общий код, номеров товаров нет. Геометрия, UV, остальные байты файла не меняются — меняется только картинка в bufferView 0 (как `Glb` из n60_glb_zamena.py, который здесь только импортируется).
Порядок: файл уже в допуске → не трогаем. Иначе для нескольких масштабов картинки (1,0 → 0,75) бинарным поиском берём наибольшее quality, при котором файл ≤ предел (минус запас), и меряем потерю
против исходной картинки: ΔE00 (медиана, p95, p99) по всем текселям, размер кодека. Выбираем кандидата с наименьшей медианой ΔE00. «Без видимой потери» = медиана ≤ DE_MED_MAKS и p95 ≤ DE_P95_MAKS
(пороги — здесь, одно место; ΔE00 ≈ 1 — на пределе заметности глазом). Не прошёл — статус ПОТЕРЯ_ВИДНА: файл кладётся как кандидат с пометкой, но выкладывать его нельзя (решает человек).
Статусы: УЖЕ_В_ДОПУСКЕ · СЖАТО_БЕЗ_ПОТЕРИ · ПОТЕРЯ_ВИДНА · НЕВОЗМОЖНО (даже минимальная картинка не укладывает, или структура файла не та) · НЕТ_БАЗЫ.
Запуск (тяжёлое — на cpu1, nice 19): python3 ves_v_dopusk_c4.py --glb <файл> --baza <байт> --out <папка внутри p67/> [--imya nNN] | --manifest <manifest-67-baza.tsv> --pid nNN. Исходный файл не меняется."""
import argparse
import hashlib
import io
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import vorota_vesa as V  # noqa: E402  (пороги веса — только там)
import vorota_vesa_stranica_v2 as VW  # noqa: E402

# пороги качества — ТОЛЬКО здесь
DE_MED_MAKS = 1.0          # медиана ΔE00 против исходной картинки СВЕРХ «пола» кодека (см. _pol)
DE_P95_MAKS = 3.0          # 95-й перцентиль ΔE00
ZAPAS_PROC = 0.05          # запас под предел, чтобы не лежать впритык (процент от предела)
SHKALY = (1.0, 0.92, 0.85, 0.75, 0.65, 0.5)
SPEEDY = (4, 1)            # скорость кодека: медленнее — меньше файл при том же quality (4 как у Glb.fit)
Q_OT, Q_DO = 92, 30


def predel(baza):
    """Наибольший допустимый размер файла: +MAKS_PRIROST_PROC % к базе (целыми числами, как proverit_baza) и не больше MAKS_BAYT."""
    return min(baza * (100 + V.MAKS_PRIROST_PROC) // 100, V.MAKS_BAYT)


def _avif(pic, q, speed):
    bio = io.BytesIO()
    pic.save(bio, 'AVIF', quality=q, speed=speed)
    return bio.getvalue()


def _poisk(G, pic, cap, speed):
    """Наибольшее quality в [Q_DO, Q_OT], при котором файл ≤ cap. -> (q, avif, glb) | None. Бинарный поиск (размер почти монотонен по q)."""
    lo, hi, best = Q_DO, Q_OT, None
    a = _avif(pic, lo, speed)
    g = G.build(a)
    if len(g) > cap:
        return None
    best = (lo, a, g)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        a = _avif(pic, mid, speed)
        g = G.build(a)
        if len(g) <= cap:
            best, lo = (mid, a, g), mid
        else:
            hi = mid - 1
    return best


def _poteri(orig_rgb, dek_rgb, lab):
    import numpy as np
    n = orig_rgb.shape[0] * orig_rgb.shape[1]
    sh = max(1, n // 400000)                                # до ~400 тыс. точек: ровная выборка по всей картинке
    a = lab.rgb2lab(orig_rgb).reshape(-1, 3)[::sh]
    b = lab.rgb2lab(dek_rgb).reshape(-1, 3)[::sh]
    de = lab.de00_arr(a, b)
    return {'de00_mediana': round(float(np.median(de)), 3), 'de00_p95': round(float(np.percentile(de, 95)), 3), 'de00_p99': round(float(np.percentile(de, 99)), 3),
            'tochek': int(len(de))}


def _pol(img, lab):
    """Пол метрики: ΔE00 от пересжатия того же куска (до 1024x1024 из середины) при quality=100 — систематический сдвиг цвета кодека (для n65-подобных тёмных нейтральных тканей ≈1,4 при любом quality, это не потеря от сжатия)."""
    import numpy as np
    w, h = img.size
    s = min(1024, w, h)
    x0, y0 = (w - s) // 2, (h - s) // 2
    kus = img.crop((x0, y0, x0 + s, y0 + s))
    dek = _avif_dek(kus, 100, 8)
    return _poteri(np.array(kus), dek, lab)


def _avif_dek(pic, q, speed):
    import numpy as np  # noqa: F401
    from PIL import Image
    return np.array(Image.open(io.BytesIO(_avif(pic, q, speed))).convert('RGB'))


def sozhat(data, baza, glb_cls=None, lab=None, shkaly=SHKALY, de_med=None, de_p95=None, speedy=SPEEDY):
    """data — байты GLB. -> (отчёт-словарь, байты нового GLB | None)."""
    from PIL import Image
    import numpy as np
    de_med = DE_MED_MAKS if de_med is None else de_med
    de_p95 = DE_P95_MAKS if de_p95 is None else de_p95
    rep = {'bajt_bylo': len(data), 'baza': baza, 'sha256_bylo': hashlib.sha256(data).hexdigest()}
    if not baza:
        rep['status'], rep['prichina'] = 'НЕТ_БАЗЫ', 'в манифесте нет базы веса'
        return rep, None
    lim = predel(baza)
    cap = lim - int(math.ceil(lim * ZAPAS_PROC / 100))
    rep['predel'], rep['cel_bajt'] = lim, cap
    if len(data) <= lim:
        rep['status'], rep['prichina'] = 'УЖЕ_В_ДОПУСКЕ', 'файл %d Б ≤ предела %d Б — не трогаю' % (len(data), lim)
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
        rep['status'], rep['prichina'] = 'НЕВОЗМОЖНО', 'структура файла не та (картинка не в bufferView 0): %s: %s' % (type(ex).__name__, str(ex)[:100])
        return rep, None
    orig = np.array(img)
    rep['pol'] = _pol(img, lab)
    rep['kartinka'] = {'w': img.size[0], 'h': img.size[1], 'bajt': len(G.img_bytes), 'geometriya_bajt': len(data) - len(G.img_bytes)}
    kand = []
    for k in shkaly:
        pic = img if k == 1.0 else img.resize((max(8, int(img.size[0] * k)), max(8, int(img.size[1] * k))), Image.LANCZOS)
        proshel = False
        for sp in speedy:
            r = _poisk(G, pic, cap, sp)
            if r is None:
                kand.append({'masshtab': k, 'speed': sp, 'status': 'не влезает даже при quality=%d' % Q_DO})
                continue
            q, av, gl = r
            dek = Image.open(io.BytesIO(av)).convert('RGB')
            if k != 1.0:
                dek = dek.resize(img.size, Image.LANCZOS)
            m = _poteri(orig, np.array(dek), lab)
            kand.append(dict(m, masshtab=k, speed=sp, quality=q, bajt=len(gl), obraz_bajt=len(av), _glb=gl, status='ok'))
            proshel = proshel or (m['de00_mediana'] - rep['pol']['de00_mediana'] <= de_med and m['de00_p95'] <= de_p95)
        if proshel:                                          # крупнейший масштаб, давший «без потери», — меньшие не считаем
            break
    rep['kandidaty'] = [{k: v for k, v in c.items() if k != '_glb'} for c in kand]
    gotovye = [c for c in kand if c['status'] == 'ok']
    if not gotovye:
        rep['status'], rep['prichina'] = 'НЕВОЗМОЖНО', 'ни один масштаб не укладывает файл в предел %d Б: геометрия %d Б, картинка при quality=%d — минимум' % (cap, rep['kartinka']['geometriya_bajt'], Q_DO)
        return rep, None
    luchshij = min(gotovye, key=lambda c: (c['de00_mediana'], -c['masshtab'], c['speed']))
    rep['vybrano'] = {k: v for k, v in luchshij.items() if k != '_glb'}
    gl = luchshij['_glb']
    rep['bajt_stalo'], rep['sha256_stalo'] = len(gl), hashlib.sha256(gl).hexdigest()
    rep['ves'] = VW.proverit_baza(len(gl), baza)
    izb = luchshij['de00_mediana'] - rep['pol']['de00_mediana']          # медиана сверх пола кодека
    rep['de00_mediana_sverh_pola'] = round(izb, 3)
    if izb <= de_med and luchshij['de00_p95'] <= de_p95:
        rep['status'] = 'СЖАТО_БЕЗ_ПОТЕРИ'
        rep['prichina'] = 'медиана ΔE00 сверх пола кодека %.2f ≤ %.1f, p95 %.2f ≤ %.1f; масштаб %.2f, quality %d, %d Б' % (izb, de_med, luchshij['de00_p95'], de_p95, luchshij['masshtab'], luchshij['quality'], len(gl))
    else:
        rep['status'] = 'ПОТЕРЯ_ВИДНА'
        rep['prichina'] = 'лучший кандидат: медиана ΔE00 сверх пола кодека %.2f (порог %.1f), p95 %.2f (порог %.1f) — картинка заметно хуже; выкладывать нельзя' % (izb, de_med, luchshij['de00_p95'], de_p95)
    return rep, gl


def main(argv=None):
    ap = argparse.ArgumentParser(description='Z3427: сжать картинку GLB до допуска веса')
    ap.add_argument('--glb', required=False)
    ap.add_argument('--baza', type=int)
    ap.add_argument('--manifest')
    ap.add_argument('--pid')
    ap.add_argument('--out', required=True)
    ap.add_argument('--imya')
    a = ap.parse_args(argv)
    baza = a.baza
    if a.manifest:
        n = int(''.join(c for c in a.pid if c.isdigit()))
        baza = VW.prochitat_manifest(a.manifest).get(n, {}).get('baza_bajt')
    imya = a.imya or (os.path.splitext(os.path.basename(a.glb))[0] if a.glb else None)
    if not a.glb:
        print('нужен --glb')
        return 2
    import cepochka_z2017 as CZ
    if not CZ.vyhod_dopustim(a.out, HERE):
        print('ОТКАЗ: выход %s вне p67/ или в живой папке' % a.out)
        return 2
    os.makedirs(a.out, exist_ok=True)
    data = open(a.glb, 'rb').read()
    rep, gl = sozhat(data, baza)
    rep['vhod'] = a.glb
    if gl:
        open(os.path.join(a.out, '%s.glb' % imya), 'wb').write(gl)
    json.dump(rep, open(os.path.join(a.out, '%s-otchet.json' % imya), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('%s\t%s\t%s' % (imya, rep['status'], rep.get('prichina', '')))
    return 0 if rep['status'] in ('УЖЕ_В_ДОПУСКЕ', 'СЖАТО_БЕЗ_ПОТЕРИ') else 1


if __name__ == '__main__':
    sys.exit(main())
