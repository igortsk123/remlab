"""Z4458: путь «поправленная модель → страница z167-n60-vse67». Один товар: на вход — папка текущей страницы, товар, GLB «Стало» и stage.json этапа;
на выход — НОВАЯ папка (копия для проверки, НЕ прод) со страницей, где у карточки товара «Стало» = эта модель, а переключатель «Было / Стало / Проба» остаётся.

Проверки ДО записи (любая красная — отказ, папка не создаётся):
  • stage.json: status OK, product_id = товар, output_sha256 = sha256 GLB «Стало» (модель и протокол — одно и то же, не на веру);
  • вес GLB «Стало» ≤ 5 МБ (жёсткий порог P-040, число — vorota_vesa.MAKS_BAYT); рост к «Было» > +5 % — НЕ отказ, а пометка «вес +N %» (слово владельца TG 2322/2324);
  • на странице есть карточка товара с тремя версиями в data-pe (was/new/proba) и файл «Было» на месте.
Предупреждения (не отказ): вход этапа (input_sha256) не равен «Стало», которое сейчас на странице, — цепочка идёт не от показанной модели.
После сборки страница проверяется по своему index.html: «Стало» в data-pe и data-src = новая модель, файл на месте, его sha256 = протоколу; «Было» и «Проба» не тронуты.
Режим `polnaya` (по умолчанию) — вся страница, неизменённые файлы — жёсткие ссылки (диск не растёт), `odna` — только карточка этого товара (лёгкая, для кадров).
Режим `zhivaya` (Z4490) — живая страница /test/z167-n60-vse67/ старого формата: у карточки data-nw, data-prev и ссылка «показать прежнюю версию» (переключателя Было/Стало/Проба нет).
Новая модель встаёт под прежним именем m/<товар>.glb, то, что было на странице, — в m/prev-<товар>.glb; в --out только изменённые файлы (index.html + два glb + paket-stalo.json).
Ничего не публикует и не пишет вне --out. Запуск:
  python3 na_stranicu_67.py --tekushchaya <папка страницы> --tovar n42 --stalo <файл.glb> --stage <stage.json> --out <новая папка> [--rezhim odna]
Платного 0, сеть не нужна, модель не разбирает (размер и хеш). Номеров товаров в коде нет."""
import argparse
import hashlib
import html as HTML
import json
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'p67_a14'))
import vorota_vesa as V  # noqa: E402

VERSII = ('was', 'new', 'proba')
PE_RE = re.compile(r'(<model-viewer\b[^>]*?\sdata-pe=")([^"]*)(")')
SLEDY_SVOI = ('index.html', 'paket-stalo.json')      # Z4490: файлы этой подмены — не берём из прежней страницы (жёсткая ссылка пустила бы запись в чужой файл, а paket описывал бы прежний товар)
IMYA_ETAPA = {'cvet': 'Цвет', 'tkan': 'Ткань', 'derevo': 'Дерево', 'pyatna': 'Пятна и зерно', 'korpus': 'Ровный корпус', 'metall': 'Металл и зеркала',
              'zashita': 'Защита хрома и стекла', 'proverki': 'Сверка с правилами'}
KLASS_STATUSA = {'OK': 'ok', 'KEEP': 'keep', 'UNKNOWN': 'unk', 'FAIL': 'fail'}
HVOST_PLAN = 'На вашу оценку. Влияние на соседние детали ещё не проверено'      # подпись владельцу (TG 1450/1495), как была на странице
PLAN_RE = re.compile(r'<p class="plan">(.*?)</p>', re.S)
AVT_RE = re.compile(r'<div class="avt avt-\w+">.*?</details></div>', re.S)
Z4458_RE = re.compile(r'<p><b>Z4458:</b>.*?</p>', re.S)
FAJLY_RE = re.compile(r'<p><b>Файлы:</b>.*?</p>', re.S)
VES_RE = re.compile(r'<p><b>Вес .*?</b></p>', re.S)


def sha256_file(put):
    h = hashlib.sha256()
    with open(put, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def bez_zaprosa(s):
    return s.split('?', 1)[0]


def bezopasen(s):
    return bool(s) and not s.startswith('/') and not re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', s) and '..' not in s.split('/')


def mb(b):
    return ('%.1f' % (b / (1024 * 1024))).replace('.', ',')


def naiti_kartochku(html, tovar):
    """-> (начало, конец, текст секции) карточки товара nNN (id p<N> или b<N>) или None"""
    num = int(re.sub(r'\D', '', tovar))
    m = re.search(r'<section class="pair"[^>]*\bid="[pb]0*%d"[^>]*>.*?</section>' % num, html, re.S)
    return (m.start(), m.end(), m.group(0)) if m else None


def chitat_pe(sekciya):
    """-> (json-словарь версий, строка атрибута как в html) или (None, None)"""
    m = PE_RE.search(sekciya)
    if not m:
        return None, None
    try:
        d = json.loads(HTML.unescape(m.group(2)))
    except ValueError:
        return None, None
    return d, m.group(2)


def proverit_vhod(tek, tovar, stalo, stage_put):
    """-> (oshibki, preduprezhdeniya, svedeniya); ничего не пишет"""
    osh, pre, sv = _protokol(tovar, stalo, stage_put)
    if sv.get('stalo_sha256') is None:
        return osh, pre, sv
    sha, bajt = sv['stalo_sha256'], sv['stalo_bajt']
    st = {'input_sha256': sv.get('stage_input_sha256')}
    return _vhod_stranicy(tek, tovar, osh, pre, sv, sha, bajt, st)


def _protokol(tovar, stalo, stage_put):
    """stage.json и файл «Стало»: статус, товар, sha256, вес 5 МБ -> (oshibki, preduprezhdeniya, svedeniya); ничего не пишет"""
    osh, pre, sv = [], [], {}
    try:
        with open(stage_put, encoding='utf-8') as f:
            st = json.load(f)
    except (OSError, ValueError) as e:
        return ['stage.json не читается: %s' % e], pre, sv
    if not isinstance(st, dict):
        return ['stage.json — не объект'], pre, sv
    if not os.path.isfile(stalo):
        return ['нет файла «Стало»: %s' % stalo], pre, sv
    if st.get('status') != 'OK':
        osh.append('stage.json: статус %s, а не OK — %s' % (st.get('status'), str(st.get('prichina') or 'причина не названа')[:200]))
    if st.get('product_id') != tovar:
        osh.append('stage.json: product_id %s, ожидался %s' % (st.get('product_id'), tovar))
    sha = sha256_file(stalo)
    bajt = os.path.getsize(stalo)
    sv.update({'stalo_sha256': sha, 'stalo_bajt': bajt, 'stage_output_sha256': st.get('output_sha256'), 'stage_input_sha256': st.get('input_sha256'), 'stage': st.get('stage'),
               'stage_status': st.get('status'), 'stage_prichina': str(st.get('prichina') or '')})
    if not st.get('output_sha256') or sha != st['output_sha256']:
        osh.append('sha256 «Стало» %s… не равен output_sha256 протокола %s…' % (sha[:12], str(st.get('output_sha256'))[:12]))
    if bajt == 0:
        osh.append('файл «Стало» пустой')
    if bajt > V.MAKS_BAYT:
        osh.append('вес %s МБ больше жёсткого порога %s МБ (P-040)' % (mb(bajt), mb(V.MAKS_BAYT)))
    return osh, pre, sv


def _vhod_stranicy(tek, tovar, osh, pre, sv, sha, bajt, st):
    """карточка товара страницы (формат Было/Стало/Проба) и сверка с моделью на странице"""
    html_put = os.path.join(tek, 'index.html')
    if not os.path.isfile(html_put):
        osh.append('нет %s' % html_put)
        return osh, pre, sv
    with open(html_put, encoding='utf-8') as f:
        html = f.read()
    k = naiti_kartochku(html, tovar)
    if not k:
        osh.append('на странице нет карточки %s' % tovar)
        return osh, pre, sv
    pe, _ = chitat_pe(k[2])
    if not pe or any(v not in pe or not isinstance(pe[v], list) or len(pe[v]) < 2 for v in VERSII):
        osh.append('у карточки %s нет переключателя Было/Стало/Проба (data-pe с was, new, proba)' % tovar)
        return osh, pre, sv
    put = {v: bez_zaprosa(pe[v][0]) for v in VERSII}
    for v, p in put.items():
        if not bezopasen(p):
            osh.append('небезопасный путь версии %s: %s' % (v, p))
        elif not os.path.isfile(os.path.join(tek, p)):
            osh.append('файла версии %s нет на странице: %s' % (v, p))
    if osh:
        return osh, pre, sv
    bylo = os.path.join(tek, put['was'])
    tek_stalo = os.path.join(tek, put['new'])
    sv.update({'bylo_fajl': put['was'], 'bylo_bajt': os.path.getsize(bylo), 'bylo_sha256': sha256_file(bylo), 'stalo_sejchas_fajl': put['new'], 'stalo_sejchas_sha256': sha256_file(tek_stalo)})
    if st.get('input_sha256') and st['input_sha256'] != sv['stalo_sejchas_sha256']:
        pre.append('вход этапа (%s…) не равен «Стало» на странице (%s…): цепочка идёт не от показанной сейчас модели' % (str(st['input_sha256'])[:12], sv['stalo_sejchas_sha256'][:12]))
    if sha == sv['stalo_sejchas_sha256']:
        pre.append('«Стало» совпадает с тем, что уже на странице — менять нечего')
    if sv['bylo_bajt'] and bajt * 100 > sv['bylo_bajt'] * (100 + V.MAKS_PRIROST_PROC):
        sv['ves_pometka'] = 'вес +%s %% к «Было»' % ('%.1f' % ((bajt - sv['bylo_bajt']) * 100 / sv['bylo_bajt'])).replace('.', ',')
        pre.append(sv['ves_pometka'] + ' (не отказ: жёстко только 5 МБ)')
    return osh, pre, sv


def srez(t, n=400):
    t = re.sub(r'\s+', ' ', str(t or '')).strip()
    return t if len(t) <= n else t[:n - 1] + '…'


def imya_etapa(sv):
    return IMYA_ETAPA.get(sv.get('stage'), str(sv.get('stage') or 'этап'))


def tekst_izmeneno(sv):
    """Z4490: текст «изменено» карточки — из stage.json подменённой модели (этап и причина), а не прежний текст страницы."""
    pr = srez(sv.get('stage_prichina'))
    return 'изменено: %s — %s' % (imya_etapa(sv).lower(), pr) if pr else 'изменено: этап «%s» (%s)' % (imya_etapa(sv), sv.get('stage_status'))


def blok_avtomata(sv):
    """Z4490: строка «что сказал автомат» карточки — по stage.json подменённой модели. Прежний блок описывал прежнюю модель. Годным не называем: прошёл один этап,
    остальные для этой модели не запускались — «не подтверждено». Классы и вёрстка — как у блока страницы (avt-*)."""
    imya, st = imya_etapa(sv), str(sv.get('stage_status') or '')
    kl = KLASS_STATUSA.get(st, 'nok')
    pr = srez(sv.get('stage_prichina')) or 'без пояснения'
    chip = '<span class="avt-b avt-%s" title="%s">%s <i>%s</i></span>' % (kl, HTML.escape(pr, quote=True), HTML.escape(imya), HTML.escape(st))
    li = '<li><span class="avt-b avt-%s"><i>%s</i></span> <b>%s.</b> %s</li>' % (kl, HTML.escape(st), HTML.escape(imya), HTML.escape(pr))
    return ('<div class="avt avt-u"><p class="avt-h"><b>Автомат: не подтверждено — на этой модели пройден только этап «%s» (%s), остальные этапы для неё не запускались.</b></p>'
            '<div class="avt-c">%s</div><details class="avt-d"><summary>что сказал этап</summary><ul>%s</ul></details></div>' % (HTML.escape(imya), HTML.escape(st), chip, li))


def obnovit_kartochku(sek, sv, imya, pometka):
    """Z4490: после подмены «Стало» карточка не противоречит новой модели: текст «изменено», строка автомата, вес и файлы в «для проверяющего» — из stage.json и замеров
    подменённой модели; флаг «изменено» = 1 (фильтр «Только изменённые» и счётчик берут его); строка Z4458 — одна (прежняя заменяется, не дублируется)."""
    sek = Z4458_RE.sub('', sek)
    sek = re.sub(r'data-izm="0"', 'data-izm="1"', sek, count=1)
    m = PLAN_RE.search(sek)
    if m:
        hvost = m.group(1).split(' · ', 1)[1] if ' · ' in m.group(1) else HVOST_PLAN
        sek = sek[:m.start()] + '<p class="plan">%s · %s</p>' % (HTML.escape(tekst_izmeneno(sv)), hvost) + sek[m.end():]
    blok = blok_avtomata(sv)
    if AVT_RE.search(sek):
        sek = AVT_RE.sub(lambda _m: blok, sek, count=1)
    elif '<details class="prov">' in sek:
        sek = sek.replace('<details class="prov">', blok + '<details class="prov">', 1)
    else:
        sek = sek.replace('</section>', blok + '</section>', 1) if sek.endswith('</section>') else sek
    ves = '<p><b>Вес «Стало» %d Б против «Было» %d Б (%s %%)</b> — замер файла, этап «%s»</p>' % (
        sv['stalo_bajt'], sv['bylo_bajt'], ('%+.1f' % ((sv['stalo_bajt'] - sv['bylo_bajt']) * 100 / sv['bylo_bajt'])).replace('.', ',') if sv['bylo_bajt'] else 'нет',
        HTML.escape(imya_etapa(sv)))
    fajly = '<p><b>Файлы:</b> «Стало» — %s (этап %s, sha256 %s…) · «Было» — %s</p>' % (imya, HTML.escape(str(sv.get('stage'))), sv['stalo_sha256'][:12], sv['bylo_fajl'])
    sek = FAJLY_RE.sub(lambda _m: fajly, sek, count=1)
    sek = VES_RE.sub(lambda _m: ves, sek, count=1)
    return sek.replace('</section>', pometka + '</section>') if sek.endswith('</section>') else sek


def svyazat(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def sobrat(tek, tovar, stalo, stage_put, out, rezhim='polnaya'):
    """-> paket (dict); ValueError — отказ до записи"""
    o, t = os.path.realpath(out), os.path.realpath(tek)
    if o == t or o.startswith(t + os.sep) or t.startswith(o + os.sep):
        raise ValueError('папка результата совпадает с текущей страницей или вложена в неё / содержит её')
    if os.path.exists(out) and (not os.path.isdir(out) or os.listdir(out)):
        raise ValueError('папка результата %s уже существует и не пуста' % out)
    if rezhim not in ('polnaya', 'odna'):
        raise ValueError('режим: polnaya или odna')
    osh, pre, sv = proverit_vhod(tek, tovar, stalo, stage_put)
    if osh:
        raise ValueError('; '.join(osh))
    with open(os.path.join(tek, 'index.html'), encoding='utf-8') as f:
        html = f.read()
    nach, kon, sek = naiti_kartochku(html, tovar)
    pe, pe_str = chitat_pe(sek)
    imya = 'm/%s-%s.glb' % (tovar, sv['stalo_sha256'][:8])
    staroe = pe['new'][0]
    pe['new'] = [imya + ('?' + staroe.split('?', 1)[1] if '?' in staroe else ''), 'Стало · %s МБ' % mb(sv['stalo_bajt'])]
    novyj_pe = HTML.escape(json.dumps(pe, ensure_ascii=False), quote=True)
    novaya = sek.replace(pe_str, novyj_pe, 1)
    mv = re.search(r'<model-viewer\b[^>]*>', novaya).group(0)
    src_stary = re.search(r'\sdata-src="([^"]*)"', mv)
    if src_stary and bez_zaprosa(src_stary.group(1)) == bez_zaprosa(staroe):      # по умолчанию показывалось «Стало» — показываем новое
        novaya = novaya.replace(mv, mv.replace(src_stary.group(0), ' data-src="%s"' % pe['new'][0], 1), 1)
    pometka = '<p><b>Z4458:</b> «Стало» заменено на %s (этап %s, sha256 %s…, %s Б)%s · копия для проверки, не прод · принимает только человек</p>' % (
        imya, sv.get('stage'), sv['stalo_sha256'][:12], sv['stalo_bajt'], (' · ' + sv['ves_pometka']) if sv.get('ves_pometka') else '')
    novaya = obnovit_kartochku(novaya, sv, imya, pometka)
    if rezhim == 'odna':
        a = html.find('<main>')
        b = html.rfind('</main>')
        if a < 0 or b < 0:
            raise ValueError('в странице нет <main>…</main>')
        novyj_html = html[:a + len('<main>')] + novaya + html[b:]
    else:
        novyj_html = html[:nach] + novaya + html[kon:]
    os.makedirs(out, exist_ok=True)
    if rezhim == 'polnaya':
        for koren, _dirs, fajly in os.walk(tek):
            for f in fajly:
                s = os.path.join(koren, f)
                r = os.path.relpath(s, tek)
                if r not in SLEDY_SVOI:
                    svyazat(s, os.path.join(out, r))
    else:
        for v in VERSII:
            r = bez_zaprosa(pe[v][0]) if v != 'new' else None
            if r and os.path.isfile(os.path.join(tek, r)):
                svyazat(os.path.join(tek, r), os.path.join(out, r))
        for r in set(re.findall(r'(?:src|href)="((?:f|p)/[^"?#]+)', novaya)):
            if bezopasen(r) and os.path.isfile(os.path.join(tek, r)):
                svyazat(os.path.join(tek, r), os.path.join(out, r))
    dst = os.path.join(out, imya)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.lexists(dst):          # Z4490: тот же файл мог прийти жёсткой ссылкой с прежней страницы — пишем в новый, не в общий
        os.unlink(dst)
    shutil.copyfile(stalo, dst)
    with open(os.path.join(out, 'index.html'), 'w', encoding='utf-8', newline='') as f:
        f.write(novyj_html)
    paket = {'tovar': tovar, 'rezhim': rezhim, 'stalo_fajl': imya, 'preduprezhdeniya': pre, 'svedeniya': sv, 'problemy': proverit_stranicu(out, tovar, sv)}
    paket['status'] = 'PROBLEMY' if paket['problemy'] else 'OK'
    with open(os.path.join(out, 'paket-stalo.json'), 'w', encoding='utf-8', newline='') as f:
        json.dump(paket, f, ensure_ascii=False, indent=1, sort_keys=True)
    return paket


# ───────────── Z4490: живая страница /test/z167-n60-vse67/ — старый формат карточки (data-nw / data-prev, ссылка «показать прежнюю версию»), а не Было/Стало/Проба ─────────────
NW_RE = re.compile(r'\sdata-nw="([^"]*)"')
PREV_RE = re.compile(r'\sdata-prev="([^"]*)"')
SRC_RE = re.compile(r'\sdata-src="([^"]*)"')
SLOVAMI_ETAPA = {'cvet': 'цвет подогнан под фото', 'tkan': 'ткань по фото', 'derevo': 'дерево с рисунком', 'pyatna': 'пятна убраны', 'korpus': 'корпус выровнен',
                 'metall': 'металл и зеркала'}


def tekst_izmeneno_zhivoj(sv):
    return 'изменено: %s' % SLOVAMI_ETAPA.get(sv.get('stage'), 'этап «%s»' % imya_etapa(sv))


def _zhivaya_karta(html, tovar):
    k = naiti_kartochku(html, tovar)
    if not k:
        return None, ['на странице нет карточки %s' % tovar]
    mv = re.search(r'<model-viewer\b[^>]*>', k[2])
    nw, prev = (NW_RE.search(mv.group(0)) if mv else None), (PREV_RE.search(mv.group(0)) if mv else None)
    if not (nw and prev and 'pp(this)' in k[2]):
        return None, ['у карточки %s нет «прежней версии» (data-nw, data-prev, ссылка pp) — не живой формат' % tovar]
    return (k, mv.group(0), nw.group(1), prev.group(1)), []


def proverit_vhod_zhivoj(tek, tovar, stalo, stage_put):
    """-> (oshibki, preduprezhdeniya, svedeniya): протокол/файл/вес — как у proverit_vhod; карточка — живого формата; «Было» для веса — то, что на странице сейчас"""
    osh, pre, sv = _protokol(tovar, stalo, stage_put)
    if sv.get('stalo_sha256') is None:
        return osh, pre, sv
    html_put = os.path.join(tek, 'index.html')
    if not os.path.isfile(html_put):
        return osh + ['нет %s' % html_put], pre, sv
    kk, oshk = _zhivaya_karta(open(html_put, encoding='utf-8').read(), tovar)
    if oshk:
        return osh + oshk, pre, sv
    _k, _mv, nw, prev = kk
    for r in (bez_zaprosa(nw), bez_zaprosa(prev)):
        if not bezopasen(r):
            osh.append('небезопасный путь: %s' % r)
        elif not os.path.isfile(os.path.join(tek, r)):
            osh.append('файла нет на странице: %s' % r)
    if osh:
        return osh, pre, sv
    sejchas = os.path.join(tek, bez_zaprosa(nw))
    sv.update({'bylo_fajl': bez_zaprosa(nw), 'bylo_bajt': os.path.getsize(sejchas), 'bylo_sha256': sha256_file(sejchas), 'stalo_sejchas_fajl': bez_zaprosa(nw),
               'stalo_sejchas_sha256': sha256_file(sejchas), 'prezhnyaya_fajl': bez_zaprosa(prev)})
    if sv['stalo_sha256'] == sv['stalo_sejchas_sha256']:
        pre.append('«Стало» совпадает с тем, что уже на странице — менять нечего')
    st_in = sv.get('stage_input_sha256')
    if st_in and st_in != sv['stalo_sejchas_sha256']:
        pre.append('вход этапа (%s…) не равен модели на странице (%s…): цепочка идёт не от показанной сейчас модели' % (str(st_in)[:12], sv['stalo_sejchas_sha256'][:12]))
    if sv['bylo_bajt'] and sv['stalo_bajt'] * 100 > sv['bylo_bajt'] * (100 + V.MAKS_PRIROST_PROC):
        sv['ves_pometka'] = 'вес +%s %% к модели на странице' % ('%.2f' % ((sv['stalo_bajt'] - sv['bylo_bajt']) * 100 / sv['bylo_bajt'])).replace('.', ',')
        pre.append(sv['ves_pometka'] + ' (не отказ: жёстко только 5 МБ)')
    return osh, pre, sv


def obnovit_kartochku_zhivuyu(sek, tovar, sv, versiya):
    """карточка живого формата после подмены: новая модель в data-nw/data-src, прежняя (то, что было на странице) — в data-prev; текст «изменено», этап и вес — из stage.json и замеров"""
    mv = re.search(r'<model-viewer\b[^>]*>', sek).group(0)
    nw = bez_zaprosa(NW_RE.search(mv).group(1))
    prev = bez_zaprosa(PREV_RE.search(mv).group(1))
    novyj = mv
    novyj = NW_RE.sub(lambda _m: ' data-nw="%s?v=%s"' % (nw, versiya), novyj, count=1)
    novyj = PREV_RE.sub(lambda _m: ' data-prev="%s?v=%s"' % (prev, versiya), novyj, count=1)
    if SRC_RE.search(novyj):
        novyj = SRC_RE.sub(lambda _m: ' data-src="%s?v=%s"' % (nw, versiya), novyj, count=1)
    sek = sek.replace(mv, novyj, 1)
    sek = re.sub(r'data-izm="0"', 'data-izm="1"', sek, count=1)
    m = PLAN_RE.search(sek)
    hvost = m.group(1).split(' · ', 1)[1] if m and ' · ' in m.group(1) else HVOST_PLAN
    plan = '<p class="plan">%s · %s</p>' % (HTML.escape(tekst_izmeneno_zhivoj(sv)), hvost)
    sek = (sek[:m.start()] + plan + sek[m.end():]) if m else sek.replace('<details class="prov">', plan + '<details class="prov">', 1)
    proc = ('%+.2f' % ((sv['stalo_bajt'] - sv['bylo_bajt']) * 100 / sv['bylo_bajt'])).replace('.', ',') if sv['bylo_bajt'] else 'нет'
    fajly = '<p><b>Файлы:</b> сейчас — %s (sha256 %s…) · прежняя версия — %s (sha256 %s…)</p>' % (nw, sv['stalo_sha256'][:12], prev, sv['bylo_sha256'][:12])
    ves = '<p><b>Вес %d Б против %d Б (%s %%); этап «%s» — %s, %s</b></p>' % (
        sv['stalo_bajt'], sv['bylo_bajt'], proc, HTML.escape(imya_etapa(sv)), HTML.escape(str(sv.get('stage_status'))), HTML.escape(srez(sv.get('stage_prichina')) or 'без пояснения'))
    if not FAJLY_RE.search(sek) or not VES_RE.search(sek):
        raise ValueError('в блоке «для проверяющего» карточки нет строк «Файлы» и «Вес» — менять нечего, ручная правка')
    sek = FAJLY_RE.sub(lambda _m: fajly, sek, count=1)
    return VES_RE.sub(lambda _m: ves, sek, count=1)


def sobrat_zhivuyu(tek, tovar, stalo, stage_put, out, versiya=None):
    """-> paket (dict). В out кладём только изменённое: index.html, m/<товар>.glb (новая модель под прежним именем), m/prev-<товар>.glb (то, что было на странице), paket-stalo.json;
    остальные файлы страницы не трогаем и не копируем (их заливать не надо). ValueError — отказ до записи."""
    o, t = os.path.realpath(out), os.path.realpath(tek)
    if o == t or o.startswith(t + os.sep) or t.startswith(o + os.sep):
        raise ValueError('папка результата совпадает с текущей страницей или вложена в неё / содержит её')
    if os.path.exists(out) and (not os.path.isdir(out) or os.listdir(out)):
        raise ValueError('папка результата %s уже существует и не пуста' % out)
    osh, pre, sv = proverit_vhod_zhivoj(tek, tovar, stalo, stage_put)
    if osh:
        raise ValueError('; '.join(osh))
    versiya = str(versiya or int(time.time()))
    with open(os.path.join(tek, 'index.html'), encoding='utf-8') as f:
        html = f.read()
    (nach, kon, sek), _mv, nw, prev = _zhivaya_karta(html, tovar)[0]
    novaya = obnovit_kartochku_zhivuyu(sek, tovar, sv, versiya)
    os.makedirs(os.path.join(out, 'm'), exist_ok=True)
    shutil.copyfile(os.path.join(tek, bez_zaprosa(nw)), os.path.join(out, bez_zaprosa(prev)))      # то, что было на странице, — «прежняя версия»
    shutil.copyfile(stalo, os.path.join(out, bez_zaprosa(nw)))
    with open(os.path.join(out, 'index.html'), 'w', encoding='utf-8', newline='') as f:
        f.write(html[:nach] + novaya + html[kon:])
    paket = {'tovar': tovar, 'rezhim': 'zhivaya', 'versiya': versiya, 'fajly': sorted(['index.html', bez_zaprosa(nw), bez_zaprosa(prev)]), 'preduprezhdeniya': pre, 'svedeniya': sv,
             'tek_index_sha256': sha256_file(os.path.join(tek, 'index.html'))}
    paket['problemy'] = proverit_zhivuyu(tek, out, tovar, sv)
    paket['status'] = 'PROBLEMY' if paket['problemy'] else 'OK'
    with open(os.path.join(out, 'paket-stalo.json'), 'w', encoding='utf-8', newline='') as f:
        json.dump(paket, f, ensure_ascii=False, indent=1, sort_keys=True)
    return paket


def proverit_zhivuyu(tek, out, tovar, sv):
    """проверка собранного: файлы по sha256, прежняя = бывшая на странице, остальные карточки и вся страница вне карточки не изменились, флаг «изменено», текст из stage.json"""
    pr = []
    try:
        h_tek = open(os.path.join(tek, 'index.html'), encoding='utf-8').read()
        h_new = open(os.path.join(out, 'index.html'), encoding='utf-8').read()
        a, b = naiti_kartochku(h_tek, tovar), naiti_kartochku(h_new, tovar)
        kk, _o = _zhivaya_karta(h_new, tovar)
    except (OSError, ValueError) as e:
        return ['не читается собранное: %s' % e]
    if not (a and b and kk):
        return ['карточки %s нет в собранной странице' % tovar]
    if h_tek[:a[0]] != h_new[:b[0]] or h_tek[a[1]:] != h_new[b[1]:]:
        pr.append('страница вне карточки %s изменилась' % tovar)
    _k, mv, nw, prev = kk
    for r, sha, nazv in ((bez_zaprosa(nw), sv['stalo_sha256'], 'новая модель'), (bez_zaprosa(prev), sv['bylo_sha256'], 'прежняя версия')):
        p = os.path.join(out, r)
        if not os.path.isfile(p):
            pr.append('нет файла: %s' % r)
        elif sha256_file(p) != sha:
            pr.append('%s %s: sha256 не тот' % (nazv, r))
    if '?v=' not in nw or '?v=' not in prev or not SRC_RE.search(mv) or bez_zaprosa(SRC_RE.search(mv).group(1)) != bez_zaprosa(nw):
        pr.append('ссылки карточки без версии или data-src не на новую модель')
    if 'data-izm="0"' in re.search(r'<section\b[^>]*>', b[2]).group(0):
        pr.append('карточка не помечена «изменено» (data-izm=0)')
    pl = PLAN_RE.search(b[2])
    if not pl or HTML.escape(tekst_izmeneno_zhivoj(sv)) not in pl.group(1):
        pr.append('текст «изменено» карточки не из stage.json')
    if sv['stalo_sha256'][:12] not in b[2] or str(sv['stalo_bajt']) not in b[2]:
        pr.append('в «для проверяющего» нет sha256 и веса новой модели')
    return pr


def proverit_stranicu(out, tovar, sv):
    """проверка собранной страницы по её index.html; -> список проблем"""
    pr = []
    with open(os.path.join(out, 'index.html'), encoding='utf-8') as f:
        html = f.read()
    k = naiti_kartochku(html, tovar)
    if not k:
        return ['в собранной странице нет карточки %s' % tovar]
    if len(re.findall(r'<model-viewer', k[2])) != 1:
        pr.append('в карточке моделей не одна')
    pe, _ = chitat_pe(k[2])
    if not pe:
        return pr + ['в собранной карточке нет data-pe']
    new = bez_zaprosa(pe['new'][0])
    f = os.path.join(out, new)
    if not os.path.isfile(f):
        pr.append('файла «Стало» %s нет в пакете' % new)
    else:
        if sha256_file(f) != sv['stalo_sha256'] or sha256_file(f) != sv['stage_output_sha256']:
            pr.append('sha256 файла «Стало» в пакете не равен протоколу')
        if os.path.getsize(f) > V.MAKS_BAYT:
            pr.append('файл «Стало» больше 5 МБ')
    mv = re.search(r'<model-viewer\b[^>]*>', k[2]).group(0)
    ds = re.search(r'\sdata-src="([^"]*)"', mv)
    if not ds or bez_zaprosa(ds.group(1)) != new:
        pr.append('data-src карточки не равен «Стало»')
    p = os.path.join(out, bez_zaprosa(pe['was'][0]))
    if not os.path.isfile(p) or sha256_file(p) != sv['bylo_sha256']:
        pr.append('«Было» изменилось или пропало')
    if not os.path.isfile(os.path.join(out, bez_zaprosa(pe['proba'][0]))):
        pr.append('файла «Проба» нет в пакете')
    if len(Z4458_RE.findall(k[2])) != 1:
        pr.append('строка «Z4458: Стало заменено…» в карточке не одна (%d)' % len(Z4458_RE.findall(k[2])))
    pl = PLAN_RE.search(k[2])
    if pl and HTML.escape(tekst_izmeneno(sv)) not in pl.group(1):
        pr.append('текст «изменено» карточки не из stage.json подменённой модели')
    if len(AVT_RE.findall(k[2])) > 1 or (AVT_RE.search(k[2]) and 'avt-%s' % KLASS_STATUSA.get(str(sv.get('stage_status')), 'nok') not in AVT_RE.search(k[2]).group(0)):
        pr.append('строка автомата карточки не по stage.json подменённой модели')
    if 'data-izm="0"' in re.search(r'<section\b[^>]*>', k[2]).group(0):
        pr.append('карточка подменённого товара не помечена «изменено» (data-izm=0)')
    return pr


def main(argv=None):
    ap = argparse.ArgumentParser(description='Z4458: «Стало» одного товара на страницу z167-n60-vse67 (копия для проверки, не прод)')
    ap.add_argument('--tekushchaya', required=True)
    ap.add_argument('--tovar', required=True)
    ap.add_argument('--stalo', required=True)
    ap.add_argument('--stage', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--rezhim', default='polnaya', choices=('polnaya', 'odna', 'zhivaya'),
                    help='zhivaya — живая страница старого формата (data-nw/data-prev): в --out только изменённые файлы для заливки (Z4490)')
    ap.add_argument('--versiya', default=None, help='для zhivaya: число после ?v= (по умолчанию — время)')
    a = ap.parse_args(argv)
    try:
        if a.rezhim == 'zhivaya':
            p = sobrat_zhivuyu(a.tekushchaya, a.tovar, a.stalo, a.stage, a.out, a.versiya)
        else:
            p = sobrat(a.tekushchaya, a.tovar, a.stalo, a.stage, a.out, a.rezhim)
    except (ValueError, OSError) as e:
        print('ОТКАЗ: %s' % e)
        return 2
    print('%s · %s · «Стало» %s · вес %s МБ · статус %s' % (p['tovar'], p['rezhim'], p.get('stalo_fajl') or ', '.join(p['fajly']), mb(p['svedeniya']['stalo_bajt']), p['status']))
    for s in p['problemy']:
        print('ПРОБЛЕМА:', s)
    for s in p['preduprezhdeniya']:
        print('предупреждение:', s)
    return 1 if p['problemy'] else 0


if __name__ == '__main__':
    sys.exit(main())
