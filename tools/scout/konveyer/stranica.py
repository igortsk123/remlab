"""Страница прогона конвейера — только из паспортов (`konveyer-dorabotka-02.md` § 4.5, T-20261212-11).

    python3 -m tools.scout.konveyer.stranica --progon <папка прогона> [--progon …] --vyhod <папка страницы>
        [--kartochki <json номер: {role, name, params}>] [--spisok <номера>] [--vyrezki <папка>] [--kadry]

Группа и надпись товара — функция `razobrat(паспорт, роль)`: статусы, причины, коды, числа и попытки паспорта. Журналов, заметок и ручных подписей сборщик не читает.
Вне паспорта берётся только то, что не меняет вывод: название и тип товара (`--kartochki`, вход прогона), фото (`--vyrezki`), список номеров (`--spisok`: товар
без паспорта не пропадает молча). Модели и кадры — файлы из папок паспортов (зеркала тоже: что отдал конвейер, то и видно).
Вердикта глазом в паспорте нет, поэтому слова «годен» на странице нет: «прошли все проверки — ждут приёмки глазом».
"""
import argparse
import collections
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

from . import kontrakt as K

HERE = os.path.dirname(os.path.abspath(__file__))
SLIM = os.path.abspath(os.path.join(HERE, '..', '..', 'assets', 'glb_slim.py'))
LIM = 5 * 1024 * 1024          # модель на странице ≤5 МБ (P-040; тот же предел, что у glb_slim)
VIEWS = (1, 2, 3, 6)           # нижний ряд листа («свет сайта»): 0 фото, 1 перед, 2 три четверти, 3 бок, 4 зад, 5 другой бок, 6 верх
MODELI = ('glb', 'glb_cvet', 'glb_forma', 'glb_syroy')
FAJL_MODELI = {'glb': 'glb.glb', 'glb_cvet': 'glb_cvet.glb', 'glb_forma': 'glb_forma.glb', 'glb_syroy': 'glb_syroy.glb'}
MODEL_SLOVAMI = {'glb': 'готовая, прошла все шаги и сжата', 'glb_cvet': 'после шага «цвет»', 'glb_forma': 'после шага «форма»',
                 'glb_syroy': 'сырая, форму не принимали'}
SHAG_RU = {'put': 'вход и фото', 'gen': 'генерация', 'forma': 'форма', 'cvet': 'цвет', 'upak': 'сжатие', 'list': 'кадры'}
KOD_FORMY = {
    'proporcii': 'пропорции не сходятся с карточкой',
    'dyra': 'в модели дыра там, где на фото предмет',
    'visyashchaya_nozhka': 'ножка повисла в воздухе',
    'povorot_v_plane': 'модель повёрнута',
    'neverna_glubina': 'глубина не как в карточке',
    'trapeciya': 'корпус сходится клином (трапеция)',
    'naklon': 'стойки или низ наклонены',
    'perekos': 'углы косые',
    'lishnij_kusok': 'лишний кусок у модели',
    'net_polki': 'пропали полки, ниши или спинка',
    'forma_drugoe': 'форма не похожа на предмет',
}
ISHODY_MASHINY = {  # исходы платной машины (`salad/kit_driver.py`), словами
    'pull_slow': 'платная машина слишком долго скачивала программу модели',
    'download_stalled': 'скачивание на платной машине встало',
    'no_machine': 'свободной платной машины не нашлось',
    'no_start': 'платная машина не поднялась',
    'no_health': 'платная машина не поднялась',
    'warm_failed': 'платная машина не прогрелась',
    'not_ready': 'платная машина не успела подготовиться',
}
RYCHAGI = {  # что меняли при повторе (`povtor.py`), словами
    'mv': 'по нескольким фото', 'drugoe_foto': 'другое фото', 'sleduyushchee_foto': 'следующее фото', 'zerno_plus1': 'другое зерно генерации',
    'zerno_tekstury': 'другая раскраска', 'pereschet_chastej': 'пересчёт цвета по частям', 'povtor_koda': 'повторный расчёт',
    'stupen_upak': 'другая степень сжатия', 'povtor_zadaniya': 'повтор задания',
}
GRUPPY = (  # порядок на странице; (ключ, заголовок, пояснение)
    ('gotovo', 'Прошли все проверки — ждут приёмки глазом', 'Машинные проверки пройдены. Годен или нет — решает приёмка глазом, в паспорте её ещё нет.'),
    ('forma', 'Форма — брак', 'Модель есть, но её форма не как у предмета.'),
    ('forma_glaz', 'Форма под вопросом', 'Машина не смогла решить, нужен глаз.'),
    ('cvet', 'Цвет не как на фото', 'Форма прошла, цвет модели не сошёлся с фото.'),
    ('razmery', 'В карточке не хватает размера', 'Нужны все три: ширина, высота, глубина. Допишут размер — товар пойдёт дальше.'),
    ('netfoto', 'Нет подходящего фото', 'Ни один кадр карточки не годится для модели.'),
    ('netvhoda', 'Фото без фона не подготовлено', 'Модель не из чего строить, пока фото не вырезано.'),
    ('mv', 'Нужна модель по нескольким фото', 'У товара несколько фото; по одному фото модель не подменяем.'),
    ('gen', 'Платная машина не дала модель', 'К самому товару претензий нет — нужен повтор.'),
    ('vrabote', 'Проверки не закончены', 'Товар не доведён до конца: ещё ни годен, ни брак.'),
    ('prochee', 'Остановились по другой причине', ''),
    ('ne3d', 'Не 3D — ковры и картины', 'Так решено: в 3D их не делаем.'),
    ('zerkalo', 'Зеркала', 'Делаются кодом, а не генерацией по фото.'),
)


def chitat_json(put: str):
    try:
        with open(put, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def chitat_kartochki(fajly: list[str] | None) -> dict:
    """Названия и типы товаров из входов прогона (`{номер: {…}}` или dop с ключом kartochki); несколько файлов дополняют друг друга."""
    out = {}
    for put in fajly or []:
        d = chitat_json(put)
        if not isinstance(d, dict):
            raise SystemExit(f'не читается {put}')
        for k, v in (d.get('kartochki') or d).items():
            if isinstance(v, dict):
                out.setdefault(k, {}).update({a: b for a, b in v.items() if b})
    return out


def chitat_progony(progony: list[str]) -> tuple[dict, list[str]]:
    """→ ({номер: [(папка товара, паспорт), …] от старого к свежему}, [нечитаемые паспорта])."""
    vse, bitye = {}, []
    for sub in progony:
        for p in glob.glob(os.path.join(sub, '*', 'pasport.json')):
            d = chitat_json(p)
            if not isinstance(d, dict) or not d.get('nomer') or not isinstance(d.get('shagi'), list):
                bitye.append(p)
                continue
            vse.setdefault(d['nomer'], []).append((os.path.getmtime(p), os.path.dirname(p), d))
    return {k: [(papka, d) for _, papka, d in sorted(v, key=lambda x: (x[0], x[1]))] for k, v in vse.items()}, bitye


def shag_stop(d: dict) -> dict:
    """Первый шаг, на котором товар остановился (или пусто)."""
    return next((z for z in d['shagi'] if z.get('status') not in ('proshla', 'ne_primenyaetsya')), {})


def otkazy_formy(d: dict) -> list[dict]:
    return [p['otkaz'] for p in d.get('popytki') or [] if (p.get('otkaz') or {}).get('shag') == 'forma']


def doshel(d: dict) -> bool:
    """Прогон по товару дал результат: решение (готово / отказ) или хотя бы модель (шаг gen пройден)."""
    return d['itog']['status'] in ('gotovo', 'ne_gotovo') or any(z.get('imya') == 'gen' and z.get('status') == 'proshla' for z in d['shagi'])


def vybrat_pasport(spisok: list) -> tuple[str, dict, bool]:
    """Свежий паспорт; но свежий повтор, не дошедший из-за машины или оборванный, не стирает прежний результат. → (папка, паспорт, показан_прежний)."""
    papka, d = spisok[-1]
    if d['itog']['status'] == 'ne_provereno' and shag_stop(d).get('imya') in ('gen', None) and not doshel(d):
        for p2, d2 in reversed(spisok[:-1]):
            if doshel(d2):
                return p2, d2, True
    return papka, d, False


def chistaya(s, n: int = 200) -> str:
    """Причина без путей машины и не длиннее n знаков."""
    s = re.sub(r'(/[\w.\-]+){2,}/', '…/', str(s or ''))
    return s if len(s) <= n else s[:n - 1] + '…'


def nadpis_generacii(pr: str) -> str:
    m = re.search(r'не закончилось за (\d+) мин', pr)
    if m:
        return f'платная машина не закончила за {m.group(1)} мин'
    if 'не оставил сводки' in pr:
        return 'запуск на платной машине сорвался'
    if 'no_health' in pr:
        return 'платная машина не поднялась'
    if 'нужна машина' in pr:
        return 'платную машину ещё не запускали'
    if 'потолок' in pr:
        return 'не запускали: кончился лимит денег на запуск'
    m = re.search(r'форма не получена: ([a-z_]+)', pr)
    if m:
        return ISHODY_MASHINY.get(m.group(1), 'платная машина не дала модель')
    if 'форма не получена' in pr:
        return 'платная машина не дала модель, причина в прогоне не записана'
    return 'генерация не прошла: ' + chistaya(pr.split('; лог')[0], 140)


def nadpis_formy(kod_ili_tekst: str) -> str:
    return KOD_FORMY.get(kod_ili_tekst, chistaya(kod_ili_tekst, 140))


def kody_formy(z: dict) -> list[str]:
    ch = z.get('chisla') or {}
    kody = list(ch.get('prichiny_kody') or []) or ([ch['prichina_kod']] if ch.get('prichina_kod') else [])
    if not kody:
        m = re.match(r'([a-z_]+):', str(z.get('prichina') or ''))
        kody = [m.group(1) if m else str(z.get('prichina') or 'forma_drugoe')]
    return kody


def razobrat(d: dict, rol: str = '') -> tuple[str, str]:
    """Паспорт → (группа, надпись). Всё решает паспорт; `rol` — тип товара из входа прогона, нужен только чтобы отличить зеркало."""
    z = shag_stop(d)
    pr = str(z.get('prichina') or d['itog'].get('prichina') or '')
    if rol == 'зеркало' or any(s.get('status') == 'ne_primenyaetsya' and 'зеркало' in str(s.get('prichina')) for s in d['shagi']):
        est = any((s.get('vyhod') or {}).get(m) for s in d['shagi'] for m in MODELI)
        return 'zerkalo', 'зеркало делается кодом' + ('' if est else '; в этом прогоне модели нет')
    if d['itog']['status'] == 'gotovo':
        return 'gotovo', 'все машинные проверки пройдены, ждёт приёмки глазом'
    if 'тип не 3D' in pr:
        m = re.search(r'роль «([^»]+)»', pr)
        return 'ne3d', f'{m.group(1) if m else "такой товар"}: в 3D не делаем'
    otk = otkazy_formy(d)
    if otk and not (z.get('imya') == 'forma' and z.get('status') == 'ne_proshla'):
        povtor = nadpis_generacii(pr) if z.get('imya') == 'gen' else f'остановился на шаге «{SHAG_RU.get(z.get("imya"), z.get("imya"))}»'
        return 'forma', f'{nadpis_formy(otk[-1].get("kod") or "forma_drugoe")}; повтор: {povtor}'
    if 'нет размеров' in pr:
        m = re.search(r'известно (\d) из (\d)', pr)
        return 'razmery', f'в карточке не хватает размера: известно {m.group(1)} из {m.group(2)}' if m else 'в карточке нет размеров'
    if 'нет пригодного фото' in pr:
        return 'netfoto', 'ни один кадр карточки не подошёл'
    if 'нет вырезки' in pr:
        return 'netvhoda', 'фото товара без фона не подготовлено'
    if 'не проверены глазом' in pr:
        return 'mv', 'фото несколько, их ещё не проверили глазом'
    if 'в задании одно фото' in pr:
        m = re.search(r'пригодных ракурсов (\d+)', pr)
        return 'mv', f'подходящих фото {m.group(1) if m else "несколько"}, а вход для модели по нескольким фото не собран'
    if re.search(r'драйвер mv|нужен вход mv|входа mv нет', pr):
        return 'mv', 'модель по нескольким фото ещё не подключена'
    imya, st = z.get('imya'), z.get('status')
    if not imya:
        posl = d['shagi'][-1].get('imya') if d['shagi'] else None
        return 'vrabote', f'пройден шаг «{SHAG_RU.get(posl, posl)}», дальше ещё не проверяли' if posl else 'ещё не проверяли'
    if imya == 'gen':
        return 'gen', nadpis_generacii(pr)
    if imya == 'forma':
        if st == 'ne_proshla':
            return 'forma', '; '.join(dict.fromkeys(nadpis_formy(k) for k in kody_formy(z)))
        return 'forma_glaz', 'проверить не смогли: ' + chistaya(pr.replace('форма не проверена: ', '').replace('углы: глазом: ', ''), 160)
    if imya == 'cvet' and st == 'ne_proshla':
        return 'cvet', 'цвет модели не сходится с фото'
    gde = SHAG_RU.get(imya, imya or 'итог')
    return 'prochee', f'остановился на шаге «{gde}»: {chistaya(pr, 160)}'


def popytki_slovami(d: dict) -> list[str]:
    """Попытки словами; одинаковые — один раз с «×N»."""
    res = []
    for p in d.get('popytki') or []:
        o, t = p.get('otkaz'), str(p.get('prichina') or '')
        if o:
            chto = f'«{nadpis_formy(o.get("kod") or "forma_drugoe")}»' if o.get('shag') == 'forma' else f'на шаге «{SHAG_RU.get(o.get("shag"), o.get("shag"))}»'
            res.append(f'после отказа {chto} — {RYCHAGI.get(o.get("rychag"), "повтор")}')
        elif t.startswith('odno: '):
            res.append('генерация по одному фото')
        elif t.startswith('ступень'):
            res.append('сжатие текстур')
        elif t:
            res.append(chistaya(t, 100))
    return [f'{x} ×{n}' if n > 1 else x for x, n in collections.Counter(res).items()]


def fajly_pasporta(papka: str, d: dict) -> dict:
    """Выходы шагов, записанные в паспорт и лежащие на диске с тем же sha → {имя: путь}."""
    out = {}
    for z in d['shagi']:
        for imya, v in (z.get('vyhod') or {}).items():
            put = os.path.join(papka, v[0])
            if os.path.isfile(put) and K.sha_fayla(put) == v[1]:
                out[imya] = put
    return out


def model_tovara(spisok: list) -> tuple[str, str, str] | None:
    """Лучшая модель по всем прогонам товара → (вид, путь, папка). Сперва записанные в паспортах (чем дальше шаг, тем лучше; свежее), потом файл в папке товара:
    переделка снимает запись первой попытки из паспорта, а файл остаётся — «модель есть» это факт (§ 6, 5065/5066)."""
    zap = [(papka, fajly_pasporta(papka, d)) for papka, d in reversed(spisok)]
    for vid in MODELI:
        for papka, f in zap:
            if vid in f:
                return vid, f[vid], papka
    for vid in MODELI:
        for papka, _ in reversed(spisok):
            put = os.path.join(papka, FAJL_MODELI[vid])
            if os.path.isfile(put) and os.path.getsize(put) > 5000:
                return vid, put, papka
    return None


def legkaya_kopiya(src: str, dst: str) -> tuple[bool, str]:
    """Копия ≤5 МБ для просмотра на странице; маленький файл — как есть."""
    if os.path.getsize(src) <= LIM:
        shutil.copyfile(src, dst)
        return True, ''
    with tempfile.TemporaryDirectory(prefix='slim-') as td:
        out = os.path.join(td, 'm.glb')
        r = subprocess.run([sys.executable, SLIM, src, out], capture_output=True, text=True, timeout=900,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', SLIM_TMP=out))
        if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) <= LIM:
            shutil.copyfile(out, dst)
            return True, ''
        return False, chistaya((r.stdout + r.stderr).strip()[-200:], 160)


def vyrezat_kadry(list_put: str, dst: str) -> None:
    from PIL import Image
    im = Image.open(list_put).convert('RGB')
    im = im.crop((0, im.height // 2, im.width, im.height))
    pw = im.width / 7
    chasti = [im.crop((round(pw * i), 0, round(pw * (i + 1)), im.height)) for i in VIEWS]
    out = Image.new('RGB', (sum(c.width for c in chasti), im.height), 'white')
    x = 0
    for c in chasti:
        out.paste(c, (x, 0))
        x += c.width
    if out.width > 1800:
        out = out.resize((1800, round(out.height * 1800 / out.width)))
    out.save(dst, 'JPEG', quality=88)


def risovat_kadry(glb: str, foto: str | None, dst: str) -> None:
    """Кадры тем же кодом, что шаг «list» (Chromium — звать под heavy-slot)."""
    from .list import sdelat_list
    with tempfile.TemporaryDirectory(prefix='str-list-') as td:
        try:
            r = sdelat_list(glb, foto, td)
        except Exception as e:  # noqa: BLE001  (один товар без кадров не должен ронять всю страницу: модель всё равно крутится)
            r = {'status': 'ne_provereno', 'prichina': f'{type(e).__name__}: {str(e)[:200]}'}
        if r['status'] == 'proshla':
            vyrezat_kadry(r['vyhod']['list'][0], dst)
        else:
            print('кадры не нарисованы:', glb, r['prichina'], flush=True)


def foto_tovara(nomer: str, spisok: list, vyrezki: str | None) -> str | None:
    for papka, _ in reversed(spisok):
        p = os.path.join(papka, 'rgba.png')
        if os.path.isfile(p):
            return p
    p = os.path.join(vyrezki, nomer.replace(':', '_', 1) + '.rgba.png') if vyrezki else ''
    return p if os.path.isfile(p) else None


def foto_jpg(src: str, dst: str, storona: int = 360) -> None:
    from PIL import Image
    im = Image.open(src)
    bg = Image.new('RGB', im.size, (235, 235, 235))
    if im.mode == 'RGBA':
        bg.paste(im, mask=im.split()[3])
    else:
        bg = im.convert('RGB')
    bg.thumbnail((storona, storona))
    bg.save(dst, 'JPEG', quality=88)


def usd(x: float) -> str:
    return f'{x:.3f}'.replace('.', ',')


def potracheno(vse: dict) -> float:
    """Расход по паспортам; один и тот же платный заход, перенесённый в другой прогон, считается раз (номер, группа машин, пакет, сумма)."""
    zahody = {}
    for k, spisok in vse.items():
        for _, d in spisok:
            g = d.get('gen') or {}
            x = d.get('dollary_vsego') or 0
            zahody[(k, g.get('gruppa'), g.get('paket'), round(x, 4))] = x
    return sum(zahody.values())


def esc(s) -> str:
    return html.escape(str(s))


def chisla_formy(d: dict) -> str:
    z = next((z for z in d['shagi'] if z.get('imya') == 'forma' and z.get('status') == 'ne_proshla'), None)
    ch = (z or {}).get('chisla') or {}
    if not (ch.get('karta_sm') and ch.get('syroj_sm')):
        return ''
    sm = lambda v: '×'.join(f'{x:g}' for x in v)  # noqa: E731
    return f'карточка Ш×В×Г {sm(ch["karta_sm"])} см, модель {sm(ch["syroj_sm"])} см'


def razmery_kartochki(kart: dict) -> str:
    p = kart.get('params') or {}
    est = [f'{re.sub(r"^Размеры: | габаритная$", "", k).lower()} {v}' for k, v in p.items() if v and re.search(r'длина|ширина|глубина|высота', k, re.I)]
    return 'в карточке есть — ' + '; '.join(est[:6]) if est else ''


def blok_modeli(nomer: str, spisok: list, out: str, foto: str | None, kadry: bool) -> str:
    m = model_tovara(spisok)
    if not m:
        return ''
    vid, src, papka = m
    baza = f'{nomer.replace(":", "_", 1)}-{K.sha_fayla(src)[:12]}'
    os.makedirs(os.path.join(out, 'modeli'), exist_ok=True)
    jpg = f'modeli/{baza}-kadry.jpg'
    if not os.path.exists(os.path.join(out, jpg)):
        lj = os.path.join(papka, 'list.jpg')
        if vid == 'glb' and os.path.exists(lj):
            vyrezat_kadry(lj, os.path.join(out, jpg))
        elif kadry:
            risovat_kadry(src, foto, os.path.join(out, jpg))
    h = ''
    if os.path.exists(os.path.join(out, jpg)):
        h += f'<a class=td href="{jpg}"><img src="{jpg}" alt="модель: спереди, три четверти, сбоку, сверху" loading=lazy></a>'
    glb = f'modeli/{baza}.glb'
    ok, msg = (True, '') if os.path.exists(os.path.join(out, glb)) else legkaya_kopiya(src, os.path.join(out, glb))
    if not ok:
        return h + f'<div class=s>Модель есть ({MODEL_SLOVAMI[vid]}), но сжать до 5 МБ не вышло: {esc(msg)}</div>'
    mb = os.path.getsize(os.path.join(out, glb)) / 1e6
    return (h + f'<div class=mvbox data-src="{glb}"><button class=mvgo type=button>▶ Крутить модель</button></div>'
            f'<div class=s>Модель: {MODEL_SLOVAMI[vid]} · <a href="view.html?m={glb}">в отдельном окне</a> · {mb:.1f} МБ</div>')


def stroka(nomer: str, gruppa: str, nadpis: str, spisok: list, d: dict, povtor: bool, kart: dict, out: str, vyrezki: str | None, kadry: bool) -> str:
    kd = nomer.replace(':', '_', 1)
    foto = foto_tovara(nomer, spisok, vyrezki)
    pic = ''
    if foto:
        foto_jpg(foto, os.path.join(out, f'{kd}-foto.jpg'))
        pic = f'<img class=foto src="{kd}-foto.jpg" alt="фото товара" loading=lazy>'
    dop = []
    if povtor:
        dop.append('свежий повтор не дошёл, показан прежний результат')
    if gruppa == 'forma':
        dop.append(chisla_formy(d))
    if gruppa == 'razmery':
        dop.append(razmery_kartochki(kart))
    pop = popytki_slovami(d)
    if pop and gruppa not in ('gotovo', 'ne3d'):
        dop.append('пробовали: ' + '; '.join(pop))
    cls = 's' if gruppa in ('gotovo', 'ne3d', 'zerkalo') else 'r'
    cena = max((x.get('dollary_vsego') or 0 for _, x in spisok), default=0)
    return (f'<div class=row data-g={gruppa}><div class=h><b>{esc(kart.get("name") or nomer)}</b><span class=id>{esc(kart.get("role") or "")} · …{nomer[-6:]}</span></div>'
            f'<div class={cls}>{esc(nadpis)}</div>' + ''.join(f'<div class=s>{esc(x)}</div>' for x in dop if x)
            + f'<div class=pair>{pic}{blok_modeli(nomer, spisok, out, foto, kadry) if gruppa != "ne3d" else ""}</div>'
            + (f'<div class=s>стоило: {usd(cena)} долл.</div>' if cena else '') + '</div>')


CSS = ('body{font:15px/1.4 system-ui,sans-serif;margin:auto;padding:12px;background:#fafafa;color:#222;max-width:1200px}'
       'h1{font-size:22px;margin:4px 0 8px}h2{font-size:18px;margin:26px 0 4px;border-top:2px solid #999;padding-top:10px}'
       '.big{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0}.n{background:#eee;border-radius:8px;padding:6px 12px;font-weight:600;font-size:17px}.n.ok{background:#dfd}'
       '.help{color:#555;font-size:13px;margin:2px 0 8px}.row{background:#fff;border:1px solid #ddd;border-radius:8px;padding:8px 10px;margin:6px 0;overflow-wrap:anywhere}'
       '.h{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}.id{color:#777;font-size:12px}.r{color:#a00;margin:3px 0}.s{color:#444;font-size:13px;margin:3px 0}'
       '.pair{display:flex;gap:8px;align-items:flex-start;flex-wrap:wrap}.pair>.s{flex-basis:100%}img{max-width:100%;height:auto;border-radius:4px}.foto{width:180px}'
       '.td{flex:1;min-width:240px;max-width:760px}.mvbox{flex-basis:100%}.mvgo{font:inherit;padding:10px 14px;border:1px solid #888;border-radius:8px;background:#eef;'
       'min-height:44px;width:100%;max-width:420px}.mvbox model-viewer{width:100%;height:380px;background:#f1f1f1;border-radius:8px}.mvoff{font:inherit;padding:6px 10px;margin-top:4px}'
       '@media(max-width:480px){body{font-size:14px;padding:8px}.foto{width:100px}.n{font-size:15px}.mvbox model-viewer{height:340px}}')
VIEWER = ('<script>self.ModelViewerElement={meshoptDecoderLocation:"https://cdn.jsdelivr.net/npm/meshoptimizer@0.20.0/meshopt_decoder.js"};</script>'  # урок 1278/1290
          '<script type="module" src="https://remont-lab.online/vendor/model-viewer.min.js"></script>')
ATTRS = 'camera-controls touch-action="pan-y" exposure="0.9" tone-mapping="neutral" environment-image="neutral" shadow-intensity="0.6" alt="3D-модель"'
JS = ('<script>document.querySelectorAll(".mvbox").forEach(function(b){b.dataset.btn=b.innerHTML});'
      'function mvoff(b){b.classList.remove("on");b.innerHTML=b.dataset.btn}'
      'document.addEventListener("click",function(e){var o=e.target.closest(".mvoff");if(o){mvoff(o.closest(".mvbox"));return}'
      'var g=e.target.closest(".mvgo");if(!g)return;var b=g.closest(".mvbox");document.querySelectorAll(".mvbox.on").forEach(mvoff);'
      'b.classList.add("on");b.innerHTML=\'<model-viewer src="\'+b.dataset.src+\'" ' + ATTRS + '></model-viewer>'
      '<div class=s>Крутите пальцем или мышью. <button class=mvoff type=button>закрыть</button></div>\'});</script>')
HEAD = '<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
VIEW_HTML = (HEAD + '<title>Модель</title>' + VIEWER + '<style>html,body{margin:0;height:100%;font:15px system-ui,sans-serif}'
             'model-viewer{width:100%;height:calc(100% - 44px);background:#f1f1f1}a{display:block;padding:12px}</style></head><body><a href="./">← к итогу</a>'
             '<model-viewer id=m ' + ATTRS + '></model-viewer><script>var p=new URLSearchParams(location.search).get("m");'
             'if(p&&/^modeli\\/[\\w.-]+\\.glb$/.test(p))document.getElementById("m").src=p;</script></body></html>')


def sobrat(progony: list[str], out: str, kartochki: dict | None = None, spisok: list[str] | None = None, vyrezki: str | None = None, kadry: bool = False) -> dict:
    """Собирает `out/index.html` и `out/view.html`. → {'n', 'gruppy': {ключ: число}, 'potracheno', 'bitye'}."""
    kartochki = kartochki or {}
    vse, bitye = chitat_progony(progony)
    nomera = list(dict.fromkeys(list(spisok or []) + sorted(vse)))
    os.makedirs(out, exist_ok=True)
    gr = {g: [] for g, _, _ in GRUPPY}
    otkaz = 0
    for k in nomera:
        kart = kartochki.get(k) or {}
        if k not in vse:
            gr['prochee'].append(f'<div class=row data-g=prochee><b>{esc(kart.get("name") or k)}</b><div class=r>паспорта нет — товар не обрабатывали</div></div>')
            continue
        papka, d, povtor = vybrat_pasport(vse[k])
        g, nadpis = razobrat(d, kart.get('role') or '')
        if g == 'gen' and model_tovara(vse[k]):                       # «машина не дала модель» при лежащей модели прежней попытки — неправда
            g, nadpis = 'vrabote', f'модель есть от прежней попытки, её не проверяли; повтор: {nadpis}'
        otkaz += d['itog']['status'] == 'ne_gotovo' and g not in ('ne3d', 'zerkalo')
        gr[g].append(stroka(k, g, nadpis, vse[k], d, povtor, kart, out, vyrezki, kadry))
    n = len(nomera)
    kol = {g: len(v) for g, v in gr.items()}
    proshli, zerk, ne3d = kol['gotovo'], kol['zerkalo'], kol['ne3d']
    rashod = potracheno(vse)
    now = datetime.now(ZoneInfo('Europe/London')).strftime('%d.%m %H:%M')
    head = (f'<h1>Итог по {n} товарам</h1><div class=big><span class="n ok">прошли все проверки: {proshli}</span><span class=n>отказ: {otkaz}</span>'
            f'<span class=n>не обработано: {n - proshli - otkaz - zerk - ne3d}</span><span class=n>не 3D: {ne3d}</span><span class=n>зеркала: {zerk}</span></div>'
            f'<div class=s>Потрачено по паспортам: <b>{usd(rashod)} долл.</b> · собрано {now} (Лондон).</div>'
            + ('<div class=s><a href="foto.html">Чего не хватает в фото товаров →</a></div>' if os.path.exists(os.path.join(out, 'foto.html')) else '')
            + (f'<div class=r>Не прочитано паспортов: {len(bitye)}</div>' if bitye else ''))
    body = ''.join(f'<section id={g}><h2>{esc(t)} — {kol[g]}</h2><p class=help>{esc(h)}</p>{"".join(gr[g])}</section>' for g, t, h in GRUPPY if gr[g])
    with open(os.path.join(out, 'index.html'), 'w', encoding='utf-8') as f:
        f.write(f'{HEAD}<title>Итог по {n} товарам</title><style>{CSS}</style></head><body>{head}{body}{VIEWER}{JS}</body></html>')
    with open(os.path.join(out, 'view.html'), 'w', encoding='utf-8') as f:
        f.write(VIEW_HTML)
    return {'n': n, 'gruppy': {g: c for g, c in kol.items() if c}, 'potracheno': rashod, 'bitye': bitye}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='Страница прогона конвейера из паспортов')
    ap.add_argument('--progon', action='append', required=True, help='папка прогона (можно несколько)')
    ap.add_argument('--vyhod', required=True, help='папка страницы')
    ap.add_argument('--kartochki', action='append', help='json {номер: {role, name, params}} или dop прогона с ключом kartochki (можно несколько)')
    ap.add_argument('--spisok', help='файл номеров, по одному в строке')
    ap.add_argument('--vyrezki', help='папка фото товаров без фона (для тех, у кого в паспорте фото нет)')
    ap.add_argument('--kadry', action='store_true', help='дорисовать кадры моделей без листа (Chromium, под heavy-slot)')
    a = ap.parse_args(argv)
    spisok = K.chitat_spisok(a.spisok) if a.spisok else None
    res = sobrat(a.progon, a.vyhod, chitat_kartochki(a.kartochki), spisok, a.vyrezki, a.kadry)
    print(json.dumps(res, ensure_ascii=False))
    return 1 if res['bitye'] or not res['n'] else 0


if __name__ == '__main__':
    sys.exit(main())
