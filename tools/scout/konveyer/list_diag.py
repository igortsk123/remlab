"""Лист диагностики «куда пропадают стыки» (T-20261212-08, TG 5124/5126): на товар — фото и по трём этапам формы (сырая сетка до Remesh · после Remesh 768 · после упрощения 700 тыс.)
для каждого сглаживания (m20/m3/m0): карта глубины фасада (светлее — ближе, щели тёмные) и число швов по автопроверке «прорези» (proreza).
Файлы — из папки задания драйвера: `<задание>-m<N>.sraw.glb / .sremesh.glb / .sdecim.glb`. Бесплатно, на процессоре (venv scout, pakardev).
    python tools/scout/konveyer/list_diag.py ПАПКА_ТОВАРА НОМЕР_ТОВАРА "Ш,В,Г см" роль --out лист.jpg [--m 20,3,0]
Пишет также таблицу строк (стадия → швы гор/верт, статус) в stdout и `<out>.tsv`."""
import argparse
import glob
import os
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import proreza as PR  # noqa: E402

ETAPY = (('sraw', 'сырая (до Remesh)'), ('sremesh', 'после Remesh 768'), ('sdecim', 'после упрощения'))
VYSOTA = 340


def najti(papka, m, etap):
    g = sorted(glob.glob(os.path.join(papka, f'*-m{m}.{etap}.glb')))
    return g[-1] if g else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('papka')
    ap.add_argument('sku')
    ap.add_argument('karta')
    ap.add_argument('rol')
    ap.add_argument('--out', required=True)
    ap.add_argument('--m', default='20,3,0')
    ap.add_argument('--vyrezki', default=os.path.expanduser('~/remlab-logs/T-20261211-konveyer/suho75/vyrezki'))
    a = ap.parse_args(argv)
    karta = [float(x) for x in a.karta.split(',')]
    ms = [int(x) for x in a.m.split(',')]
    tmp = tempfile.mkdtemp(prefix='listdiag-', dir=os.environ.get('TMPDIR') or None)
    plitki, tsv = [], []
    foto = Image.open(os.path.join(a.vyrezki, a.sku.replace(':', '_') + '.rgba.png')).convert('RGBA')
    bg = Image.new('RGB', foto.size, 'white')
    bg.paste(foto, mask=foto.getchannel('A'))
    bg.thumbnail((VYSOTA, VYSOTA))
    for r, m in enumerate(ms):
        ryad = []
        for e, nm in ETAPY:
            f = najti(a.papka, m, e)
            if not f:
                ryad.append((nm, None, 'нет файла'))
                continue
            png = os.path.join(tmp, f'{m}-{e}.png')
            res = PR.izmerit_glb(f, a.rol, png=png, karta_sm=karta)
            c = res.get('chisla', {})
            txt = f"швов {c.get('gor_shvov', '-')}/{c.get('vert_shvov', '-')} (слабых {c.get('slabyh_vsego', '-')}) {res['status']}"
            ryad.append((nm, png if os.path.exists(png) else None, txt))
            tsv.append(f"m{m}\t{e}\t{os.path.basename(f)}\t{os.path.getsize(f) // 1024} КБ\t{c.get('gor_shvov', '-')}\t{c.get('vert_shvov', '-')}\t{c.get('slabyh_vsego', '-')}\t{res['status']}")
        plitki.append((m, ryad))
    lh, sh = 16, 14
    w_t = 0
    kadry = {}
    for m, ryad in plitki:
        for i, (nm, png, txt) in enumerate(ryad):
            if png:
                im = Image.open(png).convert('L')
                k = VYSOTA / im.height
                im = im.resize((max(1, int(im.width * k)), VYSOTA))
                kadry[(m, i)] = im
                w_t = max(w_t, im.width)
    w_t = max(w_t, 200)
    W = bg.width + 8 + (w_t + 8) * len(ETAPY)
    H = (VYSOTA + lh * 2 + sh) * len(ms)
    sheet = Image.new('RGB', (W, H), 'white')
    d = ImageDraw.Draw(sheet)
    try:
        d.font = ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', 13)     # кириллица: шрифт по умолчанию её не рисует
    except OSError:
        pass
    for r, (m, ryad) in enumerate(plitki):
        y0 = r * (VYSOTA + lh * 2 + sh)
        if r == 0:
            sheet.paste(bg, (0, y0 + lh))
            d.text((2, y0 + 2), 'фото (вход)', fill=(0, 0, 0))
        for i, (nm, png, txt) in enumerate(ryad):
            x0 = bg.width + 8 + i * (w_t + 8)
            d.rectangle((x0, y0, x0 + w_t, y0 + lh - 1), fill=(255, 255, 200))
            d.text((x0 + 3, y0 + 2), f'сглаживание {m} · {nm}', fill=(0, 0, 0))
            if (m, i) in kadry:
                sheet.paste(kadry[(m, i)], (x0, y0 + lh))
            d.text((x0 + 3, y0 + lh + VYSOTA + 2), txt, fill=(160, 0, 0) if 'ne_proshla' in txt else (0, 90, 0))
    sheet.save(a.out, quality=88)
    open(a.out + '.tsv', 'w', encoding='utf-8').write('\n'.join(tsv) + '\n')
    print('\n'.join(tsv))
    return 0


if __name__ == '__main__':
    sys.exit(main())
