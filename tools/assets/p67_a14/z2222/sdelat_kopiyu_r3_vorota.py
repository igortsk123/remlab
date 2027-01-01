# Z2303 (c4): ВОРОТА ВЕСА в генератор сборщика. Берёт ГОТОВЫЙ stranica_modeli67_v2_r3.py (его делает sdelat_kopiyu_r3.py, файлы r3 не правятся),
# вставляет перед подписями подмен вызов p67/vorota_vesa.py и пишет СВОЮ копию stranica_modeli67_v2_r3_vorota.py рядом.
# Порядок для сборщика: 1) python3 sdelat_kopiyu_r3.py  2) python3 sdelat_kopiyu_r3_vorota.py  3) запускать stranica_modeli67_v2_r3_vorota.py (те же аргументы).
# Подмена, не прошедшая ворота (новая > 5 МБ или тяжелее прежней более чем на 5 %, слово владельца TG 1551), из PODMENA убирается — на странице остаётся прежняя модель;
# строка на каждую — в <OUT>/vorota-vesa.tsv. Прежняя = <OUT>/m/prev-nNN.glb (копия модели страницы ДО подмены; нет файла — ворота откажут «нет прежней»). Лёгкий (<1 с).
import os

D = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(D, 'stranica_modeli67_v2_r3.py')
OUTF = os.path.join(D, 'stranica_modeli67_v2_r3_vorota.py')
ANCHOR = "for _n in list(PODMENA):\n    if _n in C7_STATUS:"
BLOK_VOROTA = '''# ── Z2303 (c4): ВОРОТА ВЕСА (слово владельца TG 1551): подмена — только если новая ≤ 5 МБ и не тяжелее прежней более чем на 5 %. Прежняя = OUT/m/prev-nNN.glb.
sys.path.insert(0, '/home/pakar/igor/remlab/z163-tmp/n41/p67')
import vorota_vesa as _VV
_VOROTA = []
for _n in sorted(PODMENA):
    _ok, _why = _VV.proverit(PODMENA[_n], OUT + 'm/prev-n%02d.glb' % _n)
    _VOROTA.append(('n%02d' % _n, 'пропущена' if _ok else 'ОТКАЗ', _why))
    if not _ok:
        print('ВОРОТА ВЕСА: n%02d не подменяю — %s' % (_n, _why))
        del PODMENA[_n]
        PODMENA_TXT.pop(_n, None)
        MET_FAKT.pop(_n, None)
os.makedirs(OUT, exist_ok=True)
with open(OUT + 'vorota-vesa.tsv', 'w', encoding='utf-8') as _f:
    _f.write('n\\titog\\tprichina\\n' + ''.join('\\t'.join(_r) + '\\n' for _r in _VOROTA))
print('ВОРОТА ВЕСА: проверено %d, пропущено %d, отказ %d' % (len(_VOROTA), sum(1 for _r in _VOROTA if _r[1] == 'пропущена'), sum(1 for _r in _VOROTA if _r[1] == 'ОТКАЗ')))
'''


def sdelat():
    s = open(SRC, encoding='utf-8').read()
    assert s.count(ANCHOR) == 1, 'в stranica_modeli67_v2_r3.py не нашла место вставки (изменился блок сборщика) — ворота не вставлены'
    assert 'vorota_vesa' not in s, 'ворота уже вставлены'
    s = s.replace(ANCHOR, BLOK_VOROTA + ANCHOR)
    open(OUTF, 'w', encoding='utf-8').write(s)
    return len(s)


if __name__ == '__main__':
    print('готово', sdelat())
