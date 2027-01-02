#!/usr/bin/env python3
"""Входные кадры для зрячего судьи по всем текущим моделям (Z4438, решение Астры №14 §3; потребитель — Z4408, окно r23).

ЧТО ДЕЛАЕТ (один скрипт на все товары, номера товаров берутся из данных, в коде их нет):
  вход    (pakardev, лёгкое)  — берёт «Было» = последнюю допустимую версию из manifest-67-baza.tsv (колонка 14: вход интегратора)
                                и фото товара из manifest-67.json, сверяет sha16 из таблицы с файлом, кладёт копии в папку входа + vhod.json (sha256 обоих файлов).
  снять   (cpu1, тяжёлое)     — по vhod.json рисует 6 видов 768×768 (спереди, справа, сзади, слева, сверху, снизу) ОДНОЙ камерой, светом и масштабом
                                (условия кадров этапа 08: data/flat3d/material-recipes.json#frame_render; меняется только азимут и наклон), склеивает
                                «Фото | Было» и пишет index.json (товар → пути, sha256 GLB и фото, sha256 каждого кадра, статус, причины).
  проверить (лёгкое)          — строго разбирает index.json (`razobrat_indeks`): чего нет / не совпало по sha256 — отказ с причиной, не «починка».
Вид на товар: <товар>/<вид>.png (модель, 768×768, белый фон), <товар>/polosa-<вид>.png («Фото | Было», 1536×768, для судьи), <товар>/list.png (фото + 6 видов, 4×2).
Формат согласован с окном r23 (`kadry.py`: те же шесть видов и углы, белые квадраты 768, PNG вместо JPEG — без потерь для судьи)."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
KOREN = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
RECEPTY = os.path.join(KOREN, 'data', 'flat3d', 'material-recipes.json')
RENDER_JS = os.path.join(KOREN, 'tools', 'assets', 'render_frames.js')

KADR_PX = 768
VERSIYA = 1
# шесть видов — те же углы, что rules.json:vidy у окна r23 (азимут, наклон от вертикали); «сзади» и «снизу» обязательны (слово Астры №14)
VIDY = (
    {'id': 'front', 'theta': 0, 'polar': 75, 'ru': 'спереди'},
    {'id': 'right', 'theta': 90, 'polar': 75, 'ru': 'справа'},
    {'id': 'back', 'theta': 180, 'polar': 75, 'ru': 'сзади'},
    {'id': 'left', 'theta': 270, 'polar': 75, 'ru': 'слева'},
    {'id': 'top', 'theta': 0, 'polar': 15, 'ru': 'сверху'},
    {'id': 'bottom', 'theta': 0, 'polar': 165, 'ru': 'снизу'},
)
VIDY_OBYAZATELNYE = ('back', 'bottom')
KOLONKA_VHOD = 13                                   # manifest-67-baza.tsv, колонка 14: «источник:байт:sha16:путь» последней допустимой версии
SHA16_RX = re.compile(r'^[0-9a-f]{16}$')
SHA256_RX = re.compile(r'^[0-9a-f]{64}$')
STATUSY = ('ok', 'chast', 'net')


class KadryError(ValueError):
    """Вход или индекс не по формату / не совпал с файлами."""


# ── вход ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def sha256_fajla(put: str) -> str:
    h = hashlib.sha256()
    with open(put, 'rb') as f:
        for kusok in iter(lambda: f.read(1 << 20), b''):
            h.update(kusok)
    return h.hexdigest()


def razobrat_kolonku(yachejka: str) -> dict:
    """«источник:байт:sha16:путь» → {istochnik, bajt, sha16, put}. Режем справа: в имени источника бывают «:» («podmena:podmena.tsv…»), в пути — нет."""
    chasti = yachejka.rsplit(':', 3)
    if len(chasti) != 4 or not chasti[0] or not chasti[1].isdigit() or not SHA16_RX.match(chasti[2]) or not chasti[3].startswith('/'):
        raise KadryError(f'колонка входа не «источник:байт:sha16:путь»: {yachejka[:80]!r}')
    return {'istochnik': chasti[0], 'bajt': int(chasti[1]), 'sha16': chasti[2], 'put': chasti[3]}


def chitat_tablicu(put_tsv: str) -> dict[int, dict]:
    """manifest-67-baza.tsv → {n: разобранная колонка входа}. Строки без числового n (шапка) пропускаются."""
    res: dict[int, dict] = {}
    with open(put_tsv, encoding='utf-8', newline='') as f:
        for row in csv.reader(f, delimiter='\t'):
            if not row or not row[0].isdigit():
                continue
            if len(row) <= KOLONKA_VHOD:
                raise KadryError(f'строка {row[0]}: колонок {len(row)}, нужна {KOLONKA_VHOD + 1}')
            n = int(row[0])
            if n in res:
                raise KadryError(f'номер {n} встречается дважды')
            res[n] = razobrat_kolonku(row[KOLONKA_VHOD])
    if not res:
        raise KadryError('в таблице нет ни одной строки с номером')
    return res


def chitat_foto(put_json: str, stadiya: str = 'foto_magazina') -> dict[int, dict]:
    """manifest-67.json → {n: {nazvanie, foto}}; фото — последняя версия стадии `stadiya`."""
    with open(put_json, encoding='utf-8') as f:
        man = json.load(f)
    res: dict[int, dict] = {}
    for x in man:
        ph = [v for v in x.get('versii', []) if v.get('stage') == stadiya]
        if not ph:
            continue
        res[int(x['n'])] = {'nazvanie': x.get('nazvanie', ''), 'foto': ph[-1]['path'], 'foto_sha256': ph[-1].get('sha256', '')}
    return res


def sobrat_vhod(put_tsv: str, put_json: str) -> tuple[list[dict], list[str]]:
    """→ (товары по номеру, замечания). Нет файла GLB/фото или sha16 не сошёлся — товар НЕ входит в список, замечание с причиной."""
    tabl, foto = chitat_tablicu(put_tsv), chitat_foto(put_json)
    tovary, zamechaniya = [], []
    for n in sorted(tabl):
        t, f = tabl[n], foto.get(n)
        if not os.path.isfile(t['put']):
            zamechaniya.append(f'{n}: нет файла Было {t["put"]}')
            continue
        if f is None or not os.path.isfile(f['foto']):
            zamechaniya.append(f'{n}: нет фото товара')
            continue
        sha = sha256_fajla(t['put'])
        if not sha.startswith(t['sha16']):
            zamechaniya.append(f'{n}: sha16 таблицы {t["sha16"]} ≠ файла {sha[:16]}')
            continue
        if f['foto_sha256'] and sha256_fajla(f['foto']) != f['foto_sha256']:
            zamechaniya.append(f'{n}: sha256 фото не совпал с манифестом')
            continue
        tovary.append({'n': n, 'nazvanie': f['nazvanie'], 'glb_src': t['put'], 'glb_sha256': sha, 'istochnik': t['istochnik'], 'foto_src': f['foto'],
                       'foto_sha256': sha256_fajla(f['foto'])})
    return tovary, zamechaniya


def imya(n: int) -> str:
    return f'n{n:02d}'


def polozhit_vhod(tovary: list[dict], papka: str) -> str:
    """Копии GLB/фото в папку входа + vhod.json (относительные пути). Возвращает путь vhod.json."""
    os.makedirs(os.path.join(papka, 'glb'), exist_ok=True)
    os.makedirs(os.path.join(papka, 'foto'), exist_ok=True)
    zapisi = []
    for t in tovary:
        ext = os.path.splitext(t['foto_src'])[1].lower() or '.png'
        glb, foto = f'glb/{imya(t["n"])}.glb', f'foto/{imya(t["n"])}{ext}'
        shutil.copyfile(t['glb_src'], os.path.join(papka, glb))
        shutil.copyfile(t['foto_src'], os.path.join(papka, foto))
        zapisi.append({'n': t['n'], 'nazvanie': t['nazvanie'], 'glb': glb, 'glb_sha256': t['glb_sha256'], 'foto': foto, 'foto_sha256': t['foto_sha256'],
                       'istochnik': t['istochnik']})
    put = os.path.join(papka, 'vhod.json')
    with open(put, 'w', encoding='utf-8') as f:
        json.dump({'versiya': VERSIYA, 'tovary': zapisi}, f, ensure_ascii=False, indent=1)
    return put


def razobrat_vhod(tekst: str) -> list[dict]:
    """vhod.json → список товаров. Лишнего/недостающего нет, sha256 — 64 hex, номера разные; иначе KadryError."""
    try:
        d = json.loads(tekst)
    except ValueError as e:
        raise KadryError(f'vhod.json не json: {e}') from e
    if not isinstance(d, dict) or d.get('versiya') != VERSIYA or not isinstance(d.get('tovary'), list) or not d['tovary']:
        raise KadryError('vhod.json: нужен {versiya:1, tovary:[…непустой…]}')
    nuzhny = {'n', 'nazvanie', 'glb', 'glb_sha256', 'foto', 'foto_sha256', 'istochnik'}
    videli = set()
    for t in d['tovary']:
        if not isinstance(t, dict) or set(t) != nuzhny:
            raise KadryError(f'vhod.json: поля товара не те: {sorted(t) if isinstance(t, dict) else t!r}')
        if not isinstance(t['n'], int) or isinstance(t['n'], bool) or t['n'] in videli:
            raise KadryError(f'vhod.json: номер не целый или повторён: {t["n"]!r}')
        videli.add(t['n'])
        for k in ('glb_sha256', 'foto_sha256'):
            if not isinstance(t[k], str) or not SHA256_RX.match(t[k]):
                raise KadryError(f'vhod.json: {k} товара {t["n"]} не sha256')
        for k in ('glb', 'foto'):
            if not isinstance(t[k], str) or t[k].startswith('/') or '..' in t[k].split('/'):
                raise KadryError(f'vhod.json: путь {k} товара {t["n"]} не относительный внутри папки входа')
    return d['tovary']


# ── условия кадров и spec для render_frames.js ───────────────────────────────────────────────────────────────────────
def usloviya(put_receptov: str = RECEPTY) -> dict:
    """Условия съёмки этапа 08 (те же у «как сейчас» и «с материалом»): свет, библиотеки, радиус камеры, аргументы chromium; размер окна — 768×768."""
    with open(put_receptov, encoding='utf-8') as f:
        fr = json.load(f)['frame_render']
    u = {'radius': fr['camera']['radius'], 'light': dict(fr['light']), 'viewer': dict(fr['viewer']),
         'libs': {k: v for k, v in fr['libs'].items() if not k.startswith('_')}, 'chromium_args': list(fr['chromium_args'])}
    u['viewer'].update(width=KADR_PX, height=KADR_PX)
    return u


def orbit(u: dict, vid: dict) -> str:
    return f"{int(vid['theta'])}deg {int(vid['polar'])}deg {u['radius']}"


def build_spec(u: dict, out: str, glbs: list[tuple[str, str]], vid: dict) -> dict:
    """spec для render_frames.js: по одному окну на GLB (метка, путь), одна камера (orbit вида), фон белый."""
    return {'out': out, 'orbit': orbit(u, vid), 'light': u['light'], 'viewer': u['viewer'], 'libs': u['libs'], 'chromium_args': u['chromium_args'],
            'views': [{'tag': t, 'glb': g, 'transparent': False} for t, g in glbs]}


# ── индекс ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def sobrat_indeks(tovary: list[dict], u: dict) -> dict:
    """Пустой индекс (без кадров) для списка товаров входа: потом `snyat` заполняет по каждому товару вид → png/sha256."""
    return {'versiya': VERSIYA, 'kadr_px': KADR_PX, 'vidy': [v['id'] for v in VIDY], 'vidy_obyazatelnye': list(VIDY_OBYAZATELNYE),
            'usloviya': {'radius': u['radius'], 'light': u['light'], 'viewer': u['viewer']}, 'tovary': []}


def razobrat_indeks(tekst: str, koren: str | None = None) -> list[dict]:
    """index.json → список товаров. Строго: версия, размер кадра, шесть видов, статус по фактическим кадрам (ok = все шесть, chast = есть пропуски,
    net = ни одного), причины для не-ok, sha256 — 64 hex, номера разные. `koren` задан — ещё и файлы на месте и sha256 кадров совпали."""
    try:
        d = json.loads(tekst)
    except ValueError as e:
        raise KadryError(f'index.json не json: {e}') from e
    if not isinstance(d, dict) or d.get('versiya') != VERSIYA or d.get('kadr_px') != KADR_PX:
        raise KadryError('index.json: версия или размер кадра не те')
    ids = [v['id'] for v in VIDY]
    if d.get('vidy') != ids or d.get('vidy_obyazatelnye') != list(VIDY_OBYAZATELNYE):
        raise KadryError('index.json: набор видов не совпадает с шестью видами')
    tovary = d.get('tovary')
    if not isinstance(tovary, list) or not tovary:
        raise KadryError('index.json: нет товаров')
    videli = set()
    for t in tovary:
        nuzhny = {'n', 'nazvanie', 'glb_sha256', 'foto', 'foto_sha256', 'vidy', 'polosy', 'list', 'status', 'prichiny'}
        if not isinstance(t, dict) or set(t) != nuzhny:
            raise KadryError(f'index.json: поля товара не те: {sorted(t) if isinstance(t, dict) else t!r}')
        n = t['n']
        if not isinstance(n, int) or isinstance(n, bool) or n in videli:
            raise KadryError(f'index.json: номер не целый или повторён: {n!r}')
        videli.add(n)
        for k in ('glb_sha256', 'foto_sha256'):
            if not isinstance(t[k], str) or not SHA256_RX.match(t[k]):
                raise KadryError(f'товар {n}: {k} не sha256')
        if t['status'] not in STATUSY or not isinstance(t['prichiny'], list):
            raise KadryError(f'товар {n}: статус {t["status"]!r} не из {STATUSY} или причины не список')
        if not isinstance(t['vidy'], dict) or not set(t['vidy']) <= set(ids):
            raise KadryError(f'товар {n}: в vidy лишние виды')
        for vid, z in t['vidy'].items():
            if not isinstance(z, dict) or set(z) != {'png', 'sha256'} or not SHA256_RX.match(str(z['sha256'])):
                raise KadryError(f'товар {n}, вид {vid}: нужно {{png, sha256}}')
        est = len(t['vidy'])
        nado = 'ok' if est == len(ids) else ('net' if est == 0 else 'chast')
        if t['status'] != nado:
            raise KadryError(f'товар {n}: статус {t["status"]!r}, а кадров {est} из {len(ids)} — должно быть {nado!r}')
        if t['status'] != 'ok' and not t['prichiny']:
            raise KadryError(f'товар {n}: статус {t["status"]!r} без причины')
        if t['status'] == 'ok' and (set(t['polosy']) != set(ids) or not t['list']):
            raise KadryError(f'товар {n}: «ok» без полос «Фото | Было» по всем видам или без листа')
        if koren is not None:
            for vid, z in t['vidy'].items():
                p = os.path.join(koren, z['png'])
                if not os.path.isfile(p):
                    raise KadryError(f'товар {n}, вид {vid}: нет файла {z["png"]}')
                if sha256_fajla(p) != z['sha256']:
                    raise KadryError(f'товар {n}, вид {vid}: sha256 файла не совпал с индексом')
    return tovary


# ── съёмка (cpu1) ────────────────────────────────────────────────────────────────────────────────────────────────────
def panel(im, px: int):
    """Вписать картинку в белый квадрат px×px (как у кадров r23)."""
    from PIL import Image
    if im.mode in ('RGBA', 'LA', 'PA') or 'transparency' in im.info:       # прозрачный фон фото товара — на белый, иначе после convert('RGB') он чёрный
        im = im.convert('RGBA')
        pod = Image.new('RGBA', im.size, (255, 255, 255, 255))
        pod.alpha_composite(im)
        im = pod
    im = im.convert('RGB')
    k = px / max(im.width, im.height)
    im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))))
    bg = Image.new('RGB', (px, px), 'white')
    bg.paste(im, ((px - im.width) // 2, (px - im.height) // 2))
    return bg


def polosa(foto, kadr, px: int = KADR_PX):
    from PIL import Image
    lst = Image.new('RGB', (px * 2, px), 'white')
    lst.paste(panel(foto, px), (0, 0))
    lst.paste(panel(kadr, px), (px, 0))
    return lst


def list_tovara(foto, kadry: dict, px: int = KADR_PX):
    """Лист 4×2: первая ячейка — фото, дальше виды по порядку VIDY; нет кадра — пустая ячейка."""
    from PIL import Image
    lst = Image.new('RGB', (px * 4, px * 2), 'white')
    yachejki = [foto] + [kadry.get(v['id']) for v in VIDY]
    for i, im in enumerate(yachejki):
        if im is not None:
            lst.paste(panel(im, px), ((i % 4) * px, (i // 4) * px))
    return lst


def snyat_porciyu(u: dict, vid: dict, porciya: list[tuple[str, str]], rabota: str, node: str = 'node', tajm: int = 900) -> tuple[dict, dict]:
    """Один вид, несколько товаров: запуск render_frames.js. → ({метка: путь png}, {метка: [причины]}); причины — только у тех, чьего кадра нет."""
    out = os.path.join(rabota, f'{vid["id"]}-{porciya[0][0]}')
    os.makedirs(out, exist_ok=True)
    put_spec = os.path.join(out, 'spec.json')
    with open(put_spec, 'w', encoding='utf-8') as f:
        json.dump(build_spec(u, out, porciya, vid), f)
    try:
        r = subprocess.run([node, RENDER_JS, put_spec], cwd=KOREN, capture_output=True, text=True, timeout=tajm)
        konec = f'rc={r.returncode}: {(r.stderr or r.stdout)[-160:].strip()}'
    except subprocess.TimeoutExpired:
        konec = f'не уложилась в {tajm} с'
    res, zam = {}, {}
    for tag, _ in porciya:
        p = os.path.join(out, f'{tag}.png')
        if os.path.isfile(p):
            res[tag] = p
        else:
            zam[tag] = [f'{vid["id"]}: кадра нет (render_frames.js {konec})']
    return res, zam


def snyat(papka_vhoda: str, papka_vyhoda: str, porciya: int = 4, tolko: list[int] | None = None, node: str = 'node') -> dict:
    """Все товары входа → кадры, полосы, листы, index.json. Возврат — индекс (dict). Нет кадра/модель не открылась — статус chast/net с причиной."""
    from PIL import Image
    with open(os.path.join(papka_vhoda, 'vhod.json'), encoding='utf-8') as f:
        tovary = razobrat_vhod(f.read())
    if tolko:
        tovary = [t for t in tovary if t['n'] in set(tolko)]
        if not tovary:
            raise KadryError('--tolko: ни одного товара из входа')
    u = usloviya()
    indeks = sobrat_indeks(tovary, u)
    os.makedirs(papka_vyhoda, exist_ok=True)
    rabota = tempfile.mkdtemp(prefix='kadry67-', dir=papka_vyhoda)
    zapisi = {}
    glbs = []
    for t in tovary:
        put = os.path.join(papka_vhoda, t['glb'])
        pr = []
        if not os.path.isfile(put):
            pr.append('нет файла Было во входе')
        elif sha256_fajla(put) != t['glb_sha256']:
            pr.append('sha256 Было во входе не совпал с vhod.json')
        zapisi[t['n']] = {'n': t['n'], 'nazvanie': t['nazvanie'], 'glb_sha256': t['glb_sha256'], 'foto': t['foto'], 'foto_sha256': t['foto_sha256'],
                          'vidy': {}, 'polosy': {}, 'list': '', 'status': 'net', 'prichiny': pr}
        if not pr:
            glbs.append((imya(t['n']), put))
    po_tegu = {imya(t['n']): t['n'] for t in tovary}
    kartinki: dict[int, dict] = {t['n']: {} for t in tovary}
    for vid in VIDY:
        for i in range(0, len(glbs), porciya):
            res, zam = snyat_porciyu(u, vid, glbs[i:i + porciya], rabota, node)
            for tag, p in res.items():
                kartinki[po_tegu[tag]][vid['id']] = p
            for tag, prichiny in zam.items():
                zapisi[po_tegu[tag]]['prichiny'].extend(prichiny)
    for t in tovary:
        n, z = t['n'], zapisi[t['n']]
        papka = os.path.join(papka_vyhoda, imya(n))
        os.makedirs(papka, exist_ok=True)
        foto = Image.open(os.path.join(papka_vhoda, t['foto']))
        if sha256_fajla(os.path.join(papka_vhoda, t['foto'])) != t['foto_sha256']:
            z['prichiny'].append('sha256 фото во входе не совпал')
        kadry = {}
        for vid in VIDY:
            p = kartinki[n].get(vid['id'])
            if not p:
                continue
            im = Image.open(p).convert('RGB')
            if im.size != (KADR_PX, KADR_PX):
                z['prichiny'].append(f'{vid["id"]}: размер {im.size}, нужно {KADR_PX}×{KADR_PX}')
                continue
            kadry[vid['id']] = im
            dst = os.path.join(papka, f'{vid["id"]}.png')
            im.save(dst, 'PNG')
            z['vidy'][vid['id']] = {'png': f'{imya(n)}/{vid["id"]}.png', 'sha256': sha256_fajla(dst)}
            polosa(foto, im).save(os.path.join(papka, f'polosa-{vid["id"]}.png'), 'PNG')
            z['polosy'][vid['id']] = f'{imya(n)}/polosa-{vid["id"]}.png'
        list_tovara(foto, kadry).save(os.path.join(papka, 'list.png'), 'PNG')
        z['list'] = f'{imya(n)}/list.png'
        est = len(z['vidy'])
        z['status'] = 'ok' if est == len(VIDY) else ('net' if est == 0 else 'chast')
        if z['status'] != 'ok' and not z['prichiny']:
            z['prichiny'].append('кадры не получены')
        if z['status'] == 'ok':
            z['prichiny'] = []
    indeks['tovary'] = [zapisi[t['n']] for t in tovary]
    with open(os.path.join(papka_vyhoda, 'index.json'), 'w', encoding='utf-8') as f:
        json.dump(indeks, f, ensure_ascii=False, indent=1)
    return indeks


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    s = ap.add_subparsers(dest='cmd', required=True)
    a = s.add_parser('vhod', help='собрать вход (лёгкое, pakardev): копии GLB и фото + vhod.json')
    a.add_argument('--tablica', required=True, help='manifest-67-baza.tsv')
    a.add_argument('--manifest', required=True, help='manifest-67.json')
    a.add_argument('--papka', required=True)
    b = s.add_parser('snyat', help='снять кадры (cpu1)')
    b.add_argument('--vhod', required=True)
    b.add_argument('--vyhod', required=True)
    b.add_argument('--porciya', type=int, default=4)
    b.add_argument('--tolko', type=int, nargs='*')
    c = s.add_parser('proverit', help='строго разобрать index.json и сверить sha256 кадров')
    c.add_argument('--vyhod', required=True)
    a_ = ap.parse_args(argv)
    try:
        if a_.cmd == 'vhod':
            tovary, zam = sobrat_vhod(a_.tablica, a_.manifest)
            put = polozhit_vhod(tovary, a_.papka)
            print(f'вход: {len(tovary)} товаров → {put}')
            for z in zam:
                print('ЗАМЕЧАНИЕ:', z)
            return 0 if not zam else 1
        if a_.cmd == 'snyat':
            idx = snyat(a_.vhod, a_.vyhod, a_.porciya, a_.tolko)
            ploho = [t for t in idx['tovary'] if t['status'] != 'ok']
            print(f'снято: {len(idx["tovary"])} товаров, полных {len(idx["tovary"]) - len(ploho)}, неполных {len(ploho)}')
            for t in ploho:
                print('НЕПОЛНО', t['n'], t['status'], '; '.join(t['prichiny'])[:200])
            return 0 if not ploho else 1
        with open(os.path.join(a_.vyhod, 'index.json'), encoding='utf-8') as f:
            tov = razobrat_indeks(f.read(), a_.vyhod)
        print(f'индекс разобран: {len(tov)} товаров, все файлы на месте, sha256 совпали')
        return 0
    except (KadryError, OSError) as e:
        print('ОТКАЗ:', e, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
