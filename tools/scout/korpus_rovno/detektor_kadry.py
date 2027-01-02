"""Z2374 (c4): детектор «новая протяжённая граница цвета» на кадрах «после» против «до» (карта после − до, ΔE00 > GRANICA_DE там, где в «до» ≤ GRANICA_DE).
Запуск (cpu1, из папки kod; рядом korpus_rovno.py и a13_labde.py): python3 -B detektor_kadry.py <папка кадров> <выход.tsv> nNN [nNN ...]
Кадры: nNN-do-<вид>.png и nNN-posle-<вид>.png (вид: pk1..3, tel1..3). Фон (белый и в «до», и в «после») из проверки исключён.
Итог по модели: FAIL, если на любом кадре самая длинная связная новая граница ≥ GRANICA_DLINA пикселей; нет кадров — UNKNOWN."""
import csv
import json
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import korpus_rovno as K  # noqa: E402
import fasad_celikom as FC  # noqa: E402
import maski_granej as MG  # noqa: E402
import ostavlennyj_kusok as OK  # noqa: E402
import zashchita as Z  # noqa: E402
from cvet import de00  # noqa: E402

VIDY = list(Z.VIDY)
POKRYTIE_MIN = 0.8      # Z4337: маска деталей, закрывающая тела меньше этой доли, — «неполная»: меньшие области лежат вне деталей (метка 0), правило «целая деталь» почти не действует; число рабочее, решает ведущая


def fon(a):
    return (a > 250).all(-1)


def na_belom(put):
    """Кадр → RGB на БЕЛОМ фоне: прозрачные пиксели RGBA (фон кадров тура, альфа 0 и цвет 0,0,0) становятся белыми.
    Для второй проверки (Z3923): без этого фон считался телом, и проверка сравнивала изделие с чёрным фоном (ΔE00 ≈ 65).
    Путь границ 30 px (Z3866) читает кадры по-старому (convert('RGB')) — его числа не менялись."""
    im = Image.open(put).convert('RGBA')
    fon_b = Image.new('RGBA', im.size, (255, 255, 255, 255))
    return np.asarray(Image.alpha_composite(fon_b, im).convert('RGB'))


def sostoyanie_maski(papka, nid, vid, razmer):
    """Z4337: маска деталей вида — `<nid>-detali-<вид>.png` (режим L или P, значение пикселя = метка детали, 0 — нет детали) и `<nid>-detali.json` ({"roli": {"метка": "роль детали паспорта"}}).
    → dict(sost 'est' | 'net' | 'ne_podoshla', prichina, det (массив меток (h, w) или None), roli ({метка: роль} или None)).
    net — файлов нет; ne_podoshla — файлы есть, но JSON не читается или размер маски не равен размеру кадра (маска снята не с этого кадра). Ошибкой не падаем: правило «целая деталь» тогда не действует (как до Z4337), но это ВИДНО в строке «маска деталей»."""
    p_png, p_json = '%s/%s-detali-%s.png' % (papka, nid, vid), '%s/%s-detali.json' % (papka, nid)
    if not (os.path.exists(p_png) and os.path.exists(p_json)):
        return dict(sost='net', prichina='нет файлов %s-detali-%s.png и %s-detali.json' % (nid, vid, nid), det=None, roli=None)
    try:
        with open(p_json, encoding='utf-8') as f:
            js = json.load(f)
            roli = {int(k): str(v) for k, v in js['roli'].items()}
        iou = (js.get('silhuet_iou') or {}).get(vid)      # Z4439: маска по граням пишет, насколько силуэт её рендера совпал с кадром «до»; нет числа (старые маски) — не проверяем
        a = np.asarray(Image.open(p_png))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return dict(sost='ne_podoshla', prichina='файлы маски не читаются (png или json)', det=None, roli=None)
    if a.ndim != 2 or a.shape != tuple(razmer):
        return dict(sost='ne_podoshla', prichina='размер маски %s не равен размеру кадра %s' % ('x'.join(str(x) for x in a.shape), 'x'.join(str(x) for x in razmer)), det=None, roli=None)
    if iou is not None and float(iou) < MG.SILHUET_IOU_MIN:
        return dict(sost='ne_podoshla', prichina='силуэт маски не совпал с кадром «до» (IoU %.2f < %.2f): маска снята не с этого кадра' % (float(iou), MG.SILHUET_IOU_MIN), det=None, roli=None)
    return dict(sost='est', prichina='', det=a.astype(np.int32), roli=roli)


def maska_detalej(papka, nid, vid, razmer):
    """→ (массив меток (h, w), {метка: роль}) или None (см. `sostoyanie_maski`)."""
    s = sostoyanie_maski(papka, nid, vid, razmer)
    return None if s['sost'] != 'est' else (s['det'], s['roli'])


def pokrytie_tela(det, telo):
    """Z4337: доля видимого тела кадра, закрытая деталями маски (метка > 0). Мало — маска не описывает тело, правило «целая деталь» почти не сработает."""
    n = int(telo.sum())
    return 0.0 if n == 0 else float(((det > 0) & telo).sum()) / n


def stroka_maski(nid, sostoyaniya, pokrytiya, pokrytiya_rol=None):
    """Z4337: строка «маска деталей» по товару. sostoyaniya — {вид: dict из sostoyanie_maski}; pokrytiya — {вид: доля тела в деталях} для видов с маской.
    Итог: «есть» (маска на всех измеренных видах и закрывает не меньше POKRYTIE_MIN тела), «неполная» (на всех видах есть, но закрывает тела меньше POKRYTIE_MIN хотя бы на одном), «нет» (ни на одном файлов нет),
    «не подошла» (файлы есть, но ни на одном виде не подошли), «частично» (маска лишь на части видов).
    Примечание всегда говорит, действовало ли правило «целая деталь», и по видам — почему нет.
    Z4439: pokrytiya_rol — {вид: доля тела в деталях С РОЛЬЮ паспорта} (маска по граням закрывает тело почти целиком сегментами, а роль паспорта есть лишь у части граней): вторая цифра
    в примечании, чтобы «закрывает 100 %» не читалось как «паспорт описал всё тело»."""
    if not sostoyaniya:
        return [nid, 'маска деталей', 'нет кадров', '', '', 'кадров нет — маску не проверяли']
    est = [v for v in VIDY if sostoyaniya.get(v, {}).get('sost') == 'est']
    net = [v for v in VIDY if sostoyaniya.get(v, {}).get('sost') == 'net']
    ne_p = [v for v in VIDY if sostoyaniya.get(v, {}).get('sost') == 'ne_podoshla']
    izm = len(est) + len(net) + len(ne_p)
    malo = [v for v in est if pokrytiya.get(v, 0.0) < POKRYTIE_MIN]
    if len(est) == izm:
        itog = 'неполная' if malo else 'есть'
    elif not est:
        itog = 'нет' if not ne_p else 'не подошла'
    else:
        itog = 'частично'
    chasti = []
    if est:
        chasti.append('маска есть на видах %s, закрывает деталями %s' % (','.join(est), ', '.join('%s %.0f %%' % (v, 100 * pokrytiya.get(v, 0.0)) for v in est)))
        if pokrytiya_rol:
            chasti.append('из них с ролью паспорта: %s' % ', '.join('%s %.0f %%' % (v, 100 * pokrytiya_rol.get(v, 0.0)) for v in est))
    for v in net + ne_p:
        chasti.append('%s: %s' % (v, sostoyaniya[v]['prichina']))
    if itog == 'есть':
        d = 'правило «целая деталь» действовало на всех измеренных видах (%d)' % izm
    elif itog == 'неполная':
        d = 'маска деталей закрывает тела меньше %.0f %% на видах %s: меньшие области лежат вне деталей, правило «целая деталь» почти не действует — нужна маска деталей, совпадающая с кадром' % (100 * POKRYTIE_MIN, ','.join(malo))
    elif est:
        d = 'правило «целая деталь» действовало лишь на видах %s из %d' % (','.join(est), izm)
    else:
        d = 'правило «целая деталь» НЕ действовало (без маски деталей пятно считается как до Z4337)'
    return [nid, 'маска деталей', itog, '', '', d + '. ' + '; '.join(chasti)]


def main():
    papka, vyhod = sys.argv[1], sys.argv[2]
    fc_pr = FC.pravila()
    strok = []
    for nid in sys.argv[3:]:
        vsego = 0
        dliny = {}   # вид → самая длинная новая граница; нет вида / размеры разные — вида в словаре нет → ворота дадут UNKNOWN (Z3866: ворота — zashchita.vidy_vorota, порог 30 на каждом из 6 видов)
        pyatno_strok = []
        furn, furn_strok = {}, []   # вид → результат `furnitura_smenena` (Z4337); строки — отдельно от ворот корпуса, итог не решают
        maski, pokrytiya, pokrytiya_rol = {}, {}, {}   # вид → состояние маски деталей (Z4337: правило «целая деталь» не выключается молча) и доля тела в деталях
        fc_kadr, fc_strok = {}, []   # Z4567: вид → второй рубеж «пятно внутри детали фасада» (fasad_celikom.pyatno_kadra, пороги — json); независим от первой проверки пятна
        pyatna = {}  # вид → результат второй проверки «оставленный кусок» (Z3923, Астра №9 п.1: ostavlennyj_kusok.pyatna_kadra); нет кадра — вида нет → UNKNOWN
        for v in VIDY:
            p0, p1 = '%s/%s-do-%s.png' % (papka, nid, v), '%s/%s-posle-%s.png' % (papka, nid, v)
            if not (os.path.exists(p0) and os.path.exists(p1)):
                strok.append([nid, v, 'UNKNOWN', '', '', 'нет кадра'])
                continue
            a0 = np.asarray(Image.open(p0).convert('RGB'))
            a1 = np.asarray(Image.open(p1).convert('RGB'))
            if a0.shape != a1.shape:
                strok.append([nid, v, 'UNKNOWN', '', '', 'размеры кадров разные'])
                continue
            izm = float((np.abs(a0.astype(int) - a1.astype(int)).sum(-1) > 12).mean())
            dl, vs = K.granica_pyatna(a0, a1, de00, ignor=fon(a0) & fon(a1))
            dliny[v] = int(dl)
            strok.append([nid, v, 'ok' if dl < Z.SHOV_DLINA else 'FAIL', dl, vs, 'кадр изменился на %.1f %% пикселей' % (100 * izm)])
            vsego += vs
            b0, b1 = na_belom(p0), na_belom(p1)
            maski[v] = sostoyanie_maski(papka, nid, v, b0.shape[:2])      # Z4337: маска деталей вида (необязательна); без неё «целая деталь» не исключается, и это пишется строкой «маска деталей»
            det_v = None if maski[v]['sost'] != 'est' else (maski[v]['det'], maski[v]['roli'])
            if det_v is not None:
                telo_v = ~fon(b0) & ~fon(b1)
                pokrytiya[v] = pokrytie_tela(det_v[0], telo_v)
                pokrytiya_rol[v] = MG.dolya_v_detalyah(det_v[0], telo_v, det_v[1])[1]
            pk = OK.pyatna_kadra(b0, b1, de00, ignor=fon(b0) & fon(b1), detali=None if det_v is None else det_v[0])
            pyatna[v] = pk
            if det_v is not None:
                fk = FC.pyatno_kadra(b0, b1, det_v[0], det_v[1], de00, fc_pr)
                fc_kadr[v] = fk
                fc_strok.append([nid, v + ' пятно-2', fk['itog'], '', max([q['ploshchad'] for q in fk['pyatna']] or [0]), fk['primechanie']])
            if det_v is not None:
                fu = OK.furnitura_smenena(b0, b1, de00, det_v[0], det_v[1])
                if fu['smenena'] is not None:
                    furn[v] = fu
                    furn_strok.append([nid, v + ' фурнитура', 'цвет сменён' if fu['smenena'] else 'цела', '', '', '; '.join('метка %d: %d px, ΔE00 %s' % (d['metka'], d['px'], d['de']) for d in fu['detali'])])
            pyatno_strok.append([nid, v + ' пятно', pk['itog'], '', pk['ploshchad'], 'ΔE00 %s, прирост %s, ширина перехода %s px, площадь меньшей области %d px (колонка «новых пикселей»), изменено %d px, пар %d. %s' % ('—' if pk['de'] is None else pk['de'], '—' if pk.get('priros') is None else pk['priros'], '—' if pk.get('shirina') is None else pk['shirina'], pk['ploshchad'], pk['izmeneno'], pk['par'], pk['primechanie'])])
        vorota, plohie = Z.vidy_vorota(dliny)
        v_py, plohie_py, neizv_py = OK.vidy_pyatno(pyatna)
        strok.extend(pyatno_strok)
        strok.extend(fc_strok)
        v_fc, plohie_fc = FC.itog_vidov(fc_kadr, fc_pr)
        str_maski = stroka_maski(nid, maski, pokrytiya, pokrytiya_rol)
        strok.append(str_maski)
        strok.append([nid, 'ИТОГ границы 30 px', {'ok': 'chisto'}.get(vorota, vorota), '', vsego, ','.join(plohie)])
        strok.append([nid, 'ИТОГ пятно', {'ok': 'chisto'}.get(v_py, v_py), '', '', 'пятно: %s; без данных: %s; маска деталей: %s' % (','.join(plohie_py) or '-', ','.join(neizv_py) or '-', str_maski[2])])
        if furn_strok:      # Z4337: отдельная строка для этапа «Хром/фурнитура»; на ИТОГ корпуса не влияет
            strok.extend(furn_strok)
            smeneno = [v for v in VIDY if furn.get(v, {}).get('smenena')]
            strok.append([nid, 'фурнитура: цвет сменён' if smeneno else 'фурнитура: цела', 'смена' if smeneno else 'chisto', '', '', 'виды со сменой цвета: %s; измерено видов: %d' % (','.join(smeneno) or '-', len(furn))])
        strok.append([nid, 'ИТОГ пятно-2 (внутри детали)', {'ok': 'chisto'}.get(v_fc, v_fc), '', '', 'пятно внутри детали фасада: %s; измерено видов: %d (без маски деталей вида второй рубеж не считается — итог тогда решают остальные проверки)' % (','.join(plohie_fc) or '-', sum(1 for r in fc_kadr.values() if r['itog'] != 'UNKNOWN'))])
        itog = OK.itog_vorot(vorota, v_py, *(['FAIL'] if v_fc == 'FAIL' else []))      # Z4567: пятно-2 только ужесточает (FAIL); «нет данных» итог не понижает
        strok.append([nid, 'ИТОГ', {'ok': 'chisto'}.get(itog, itog), '', vsego, ','.join(plohie + plohie_py + plohie_fc)])
    with open(vyhod, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, delimiter='\t')
        w.writerow(['id', 'kadr', 'itog', 'samaya_dlinnaya_granica_px', 'novyh_pikselej', 'primechanie'])
        w.writerows(strok)
    for s in strok:
        print('\t'.join(str(x) for x in s))


if __name__ == '__main__':
    main()
