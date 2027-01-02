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
Режим `otmetki` (Z4508) — отметки «исправлено конвейером» (stage.json OK и sha модели на карточке = output_sha256) и «принято вами» (реестр принятых, sha совпадает), счётчики и фильтры страницы:
  python3 na_stranicu_67.py --rezhim otmetki --tekushchaya <папка страницы> --stage-papka <папка с stage.json> [--prinyato prinyato.json] --out <новая папка>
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


# ───────────── Z4508: отметки «исправлено конвейером» и «принято вами», счётчики и фильтры страницы 67 (копия, не прод) ─────────────
# Старый флаг data-izm считал и подмены 29–31.12 (до конвейера). Теперь у каждой карточки два отдельных флага:
#   data-konv="1" — «исправлено конвейером»: есть stage.json со статусом OK, product_id = товар, и output_sha256 = sha256 той модели, что на карточке СЕЙЧАС (файл на странице есть);
#   data-prin="1" — «принято вами»: товар есть в реестре принятых, и sha256 принятой модели = sha256 модели на карточке СЕЙЧАС (после новой подмены отметка снимается сама).
# data-izm не трогаем (история): «Старые подмены» = data-izm=1 и не «исправлено конвейером».
ETAP_OK = 'OK'
BD_RE = re.compile(r'\s*<span class="bd bd-(?:konv|prin)"[^>]*>.*?</span>', re.S)
SUM_RE = re.compile(r'<div class="sum">.*?</div>', re.S)
CSS_OTMETOK = ('  .bd.bd-konv { background: #dff3e3; border-color: #7cb88a; color: #1d5a2b; } '
               '.bd.bd-prin { background: #dbeafe; border-color: #7aa2d8; color: #1c3f77; }\n')
ZAMENY_STRANICY = (        # (что на странице сейчас, что ставим) — каждый фрагмент обязан встретиться ровно один раз, иначе отказ: страница устроена иначе
    ('"izm": "Только изменённые"', '"konv": "Исправлено конвейером", "prin": "Принято вами", "star": "Старые подмены (до конвейера)"'),
    ('const nIzm = secs.filter(x => x.dataset.izm === "1").length;',
     'const nKonv = secs.filter(x => x.dataset.konv === "1").length; const nPrin = secs.filter(x => x.dataset.prin === "1").length; '
     'const nStar = secs.filter(x => x.dataset.izm === "1" && x.dataset.konv !== "1").length;'),
    ("""'<div class="crow izc"><b>Изменено ' + nIzm + ' из ' + nVse + '</b></div>'""",
     """'<div class="crow izc"><b>Исправлено конвейером ' + nKonv + ' из ' + nVse + '</b> · <b>Принято вами ' + nPrin + '</b></div>'"""),
    ('btn("izm", "mode", nIzm)', 'btn("konv", "mode", nKonv) + btn("prin", "mode", nPrin) + btn("star", "mode", nStar)'),
    ('(st.mode === "izm" && x.dataset.izm === "1")',
     '(st.mode === "konv" && x.dataset.konv === "1") || (st.mode === "prin" && x.dataset.prin === "1") || (st.mode === "star" && x.dataset.izm === "1" && x.dataset.konv !== "1")'),
)


def sha_modeli_kartochki(tek, sek):
    """-> (путь модели на карточке сейчас или None, sha256 или None, причина). Живой формат — data-nw, Было/Стало/Проба — new из data-pe."""
    mv = re.search(r'<model-viewer\b[^>]*>', sek)
    if not mv:
        return None, None, 'в карточке нет модели'
    nw = NW_RE.search(mv.group(0))
    if nw:
        put = bez_zaprosa(nw.group(1))
    else:
        pe, _ = chitat_pe(sek)
        if not pe or not isinstance(pe.get('new'), list) or not pe['new']:
            return None, None, 'у карточки нет ни data-nw, ни data-pe'
        put = bez_zaprosa(pe['new'][0])
    if not bezopasen(put):
        return put, None, 'небезопасный путь модели'
    f = os.path.join(tek, put)
    if not os.path.isfile(f):
        return put, None, 'файла модели нет на странице'
    return put, sha256_file(f), ''


def etapy_ok(papka):
    """-> {товар: [{'etap', 'output_sha256', 'put'}]} по всем stage.json со статусом OK под папкой (обход вглубь); битые и чужие — в список пропусков"""
    est, propushcheno = {}, []
    for koren, _d, fajly in sorted(os.walk(papka)):
        if 'stage.json' not in fajly:
            continue
        put = os.path.join(koren, 'stage.json')
        try:
            with open(put, encoding='utf-8') as f:
                st = json.load(f)
        except (OSError, ValueError) as e:
            propushcheno.append('%s: не читается (%s)' % (put, e))
            continue
        if not isinstance(st, dict) or st.get('status') != ETAP_OK or not st.get('product_id') or not st.get('output_sha256'):
            continue
        est.setdefault(str(st['product_id']), []).append({'etap': str(st.get('stage') or ''), 'output_sha256': str(st['output_sha256']), 'put': put})
    return est, propushcheno


def chitat_prinyato(put):
    """реестр принятых: {"n6": {"sha256": "<модель, которую принял владелец>", "kto": "...", "kogda": "...", "istochnik": "..."}}; нет файла = реестр пуст"""
    if not put:
        return {}
    with open(put, encoding='utf-8') as f:
        d = json.load(f)
    if not isinstance(d, dict) or any(not isinstance(v, dict) or not v.get('sha256') for v in d.values()):
        raise ValueError('реестр принятых %s: нужен объект {"nNN": {"sha256": …}}' % put)
    return d


def _flag(sek, imya, znachenie):
    m = re.match(r'<section\b[^>]*>', sek)
    tag = m.group(0)
    if re.search(r'\sdata-%s="[^"]*"' % imya, tag):
        novyj = re.sub(r'(\sdata-%s=")[^"]*(")' % imya, r'\g<1>%s\g<2>' % znachenie, tag, count=1)
    else:
        novyj = tag[:-1] + ' data-%s="%s">' % (imya, znachenie)
    return novyj + sek[m.end():]


def otmetit_kartochku(sek, konv, prin):
    """флаги и значки карточки; прежние значки (этой же работы) снимаются — повторный запуск даёт то же самое"""
    sek = _flag(_flag(sek, 'konv', '1' if konv else '0'), 'prin', '1' if prin else '0')
    sek = BD_RE.sub('', sek)
    znachki = ''
    if konv:
        znachki += ' <span class="bd bd-konv" title="%s">исправлено конвейером</span>' % HTML.escape('этап: ' + ', '.join(e['etap'] or '?' for e in konv), quote=True)
    if prin:
        znachki += ' <span class="bd bd-prin" title="%s">принято вами</span>' % HTML.escape(
            ' · '.join(str(prin.get(k)) for k in ('kto', 'kogda', 'istochnik') if prin.get(k)) or 'реестр принятых', quote=True)
    i = sek.find('</h2>')
    return sek[:i] + znachki + sek[i:] if znachki and i >= 0 else sek


def stroka_sum(vsego, konv, prin, star):
    return '<div class="sum">%d моделей: исправлено конвейером %d, принято вами %d, остальные — прежние (старых подмен до конвейера: %d)</div>' % (vsego, konv, prin, star)


def otmetit_stranicu(tek, stage_papka, prinyato_put, out):
    """-> paket (dict). В out — только index.html (страница старого или нового формата) и paket-otmetok.json; ничего не публикует. ValueError — отказ до записи."""
    o, t = os.path.realpath(out), os.path.realpath(tek)
    if o == t or o.startswith(t + os.sep) or t.startswith(o + os.sep):
        raise ValueError('папка результата совпадает с текущей страницей или вложена в неё / содержит её')
    if os.path.exists(out) and (not os.path.isdir(out) or os.listdir(out)):
        raise ValueError('папка результата %s уже существует и не пуста' % out)
    with open(os.path.join(tek, 'index.html'), encoding='utf-8') as f:
        html = f.read()
    est, propushcheno = etapy_ok(stage_papka)
    reestr = chitat_prinyato(prinyato_put)
    sekcii = list(re.finditer(r'<section class="pair"[^>]*\bid="[pb](\d+)"[^>]*>.*?</section>', html, re.S))
    if not sekcii:
        raise ValueError('на странице нет карточек')
    novyj, kon, karty, net_fajla, prinyato_ne_to = [], 0, {}, [], []
    for m in sekcii:
        tovar = 'n%d' % int(m.group(1))
        put, sha, pr = sha_modeli_kartochki(tek, m.group(0))
        if sha is None:
            net_fajla.append('%s: %s' % (tovar, pr))
        konv = [e for e in est.get(tovar, []) if sha and e['output_sha256'] == sha]
        r = reestr.get(tovar)
        prin = r if (r and sha and str(r['sha256']) == sha) else None
        if r and not prin:
            prinyato_ne_to.append('%s: в реестре принята другая модель (%s…), на карточке %s' % (tovar, str(r['sha256'])[:12], (sha or 'нет файла')[:12] + ('…' if sha else '')))
        novyj.append(otmetit_kartochku(m.group(0), konv, prin))
        karty[tovar] = {'konv': bool(konv), 'prin': bool(prin), 'etapy': [e['etap'] for e in konv], 'model': put, 'sha256': sha}
    chast, poz = [], 0
    for m, n in zip(sekcii, novyj):
        chast.append(html[poz:m.start()])
        chast.append(n)
        poz = m.end()
    chast.append(html[poz:])
    novaya = ''.join(chast)
    if 'const nKonv' not in novaya:                       # страница ещё со старым счётчиком — переписываем её скрипт (ровно по одному вхождению)
        for staroe, novoe in ZAMENY_STRANICY:
            if novaya.count(staroe) != 1:
                raise ValueError('на странице нет ожидаемого места скрипта (%d вхождений, нужно 1): %s' % (novaya.count(staroe), staroe[:70]))
            novaya = novaya.replace(staroe, novoe, 1)
    if '.bd-konv' not in novaya:
        if novaya.count('</style>') < 1:
            raise ValueError('на странице нет <style>')
        novaya = novaya.replace('</style>', CSS_OTMETOK + '</style>', 1)
    n_konv, n_prin = sum(1 for v in karty.values() if v['konv']), sum(1 for v in karty.values() if v['prin'])
    n_star = sum(1 for m, v in zip(sekcii, karty.values()) if 'data-izm="1"' in re.match(r'<section\b[^>]*>', m.group(0)).group(0) and not v['konv'])
    if len(SUM_RE.findall(novaya)) != 1:
        raise ValueError('на странице нет одной строки «N моделей: …» (class="sum")')
    novaya = SUM_RE.sub(lambda _m: stroka_sum(len(karty), n_konv, n_prin, n_star), novaya, count=1)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, 'index.html'), 'w', encoding='utf-8', newline='') as f:
        f.write(novaya)
    paket = {'rezhim': 'otmetki', 'vsego': len(karty), 'ispravleno_konvejerom': n_konv, 'prinyato_vami': n_prin, 'starye_podmeny': n_star, 'kartochki': karty,
             'net_fajla_modeli': net_fajla, 'prinyato_drugoe': prinyato_ne_to, 'stage_propushcheno': propushcheno, 'tek_index_sha256': sha256_file(os.path.join(tek, 'index.html'))}
    paket['problemy'] = proverit_otmetki(tek, out, paket)
    paket['status'] = 'PROBLEMY' if paket['problemy'] else 'OK'
    with open(os.path.join(out, 'paket-otmetok.json'), 'w', encoding='utf-8', newline='') as f:
        json.dump(paket, f, ensure_ascii=False, indent=1, sort_keys=True)
    return paket


def _bez_otmetok(sek):
    sek = BD_RE.sub('', sek)
    return re.sub(r'\sdata-(?:konv|prin)="[^"]*"', '', sek)


def proverit_otmetki(tek, out, paket):
    """проверка собранного по его index.html: флаги и счётчики = paket; карточки без отметок и вся страница вне скрипта/стиля/строки «sum» не изменились; в скрипте нет старого «Изменено N»"""
    pr = []
    try:
        h_tek = open(os.path.join(tek, 'index.html'), encoding='utf-8').read()
        h_new = open(os.path.join(out, 'index.html'), encoding='utf-8').read()
    except OSError as e:
        return ['не читается собранное: %s' % e]
    ks = r'<section class="pair"[^>]*\bid="[pb](\d+)"[^>]*>.*?</section>'
    a, b = list(re.finditer(ks, h_tek, re.S)), list(re.finditer(ks, h_new, re.S))
    if len(a) != len(b) or len(b) != paket['vsego']:
        return ['число карточек изменилось: было %d, стало %d' % (len(a), len(b))]
    for x, y in zip(a, b):
        tovar = 'n%d' % int(y.group(1))
        tag = re.match(r'<section\b[^>]*>', y.group(0)).group(0)
        for imya, klyuch in (('konv', 'konv'), ('prin', 'prin')):
            ozhid = '1' if paket['kartochki'][tovar][klyuch] else '0'
            if 'data-%s="%s"' % (imya, ozhid) not in tag:
                pr.append('%s: флаг data-%s не %s' % (tovar, imya, ozhid))
        if ('bd-konv' in y.group(0)) != paket['kartochki'][tovar]['konv'] or ('bd-prin' in y.group(0)) != paket['kartochki'][tovar]['prin']:
            pr.append('%s: значок не по флагу' % tovar)
        if _bez_otmetok(x.group(0)) != _bez_otmetok(y.group(0)):
            pr.append('%s: карточка изменилась не только отметками' % tovar)
    if sum(1 for y in b if 'data-konv="1"' in y.group(0)[:y.group(0).find('>') + 1]) != paket['ispravleno_konvejerom']:
        pr.append('число карточек с data-konv=1 не равно счётчику')
    if sum(1 for y in b if 'data-prin="1"' in y.group(0)[:y.group(0).find('>') + 1]) != paket['prinyato_vami']:
        pr.append('число карточек с data-prin=1 не равно счётчику')
    if 'nIzm' in h_new:
        pr.append('в скрипте страницы остался старый счётчик nIzm')
    if h_new.count(stroka_sum(paket['vsego'], paket['ispravleno_konvejerom'], paket['prinyato_vami'], paket['starye_podmeny'])) != 1:
        pr.append('строка «N моделей: …» страницы не по счётчикам')
    ostatok = lambda h, ss: ''.join(h[p:q] for p, q in zip([0] + [m.end() for m in ss], [m.start() for m in ss] + [len(h)]))      # noqa: E731
    sr_tek, sr_new = ostatok(h_tek, a), ostatok(h_new, b)
    sr_tek, sr_new = SUM_RE.sub('', sr_tek), SUM_RE.sub('', sr_new)
    for staroe, novoe in ZAMENY_STRANICY:
        sr_tek = sr_tek.replace(staroe, novoe, 1)
    sr_tek = sr_tek.replace('</style>', CSS_OTMETOK + '</style>', 1) if '.bd-konv' not in sr_tek else sr_tek
    if sr_tek != sr_new:
        pr.append('страница вне карточек изменилась не только скриптом счётчиков, стилем значков и строкой «sum»')
    return pr


def main(argv=None):
    ap = argparse.ArgumentParser(description='Z4458: «Стало» одного товара на страницу z167-n60-vse67 (копия для проверки, не прод)')
    ap.add_argument('--tekushchaya', required=True)
    ap.add_argument('--tovar')
    ap.add_argument('--stalo')
    ap.add_argument('--stage')
    ap.add_argument('--stage-papka', help='otmetki (Z4508): папка с stage.json этапов (обход вглубь)')
    ap.add_argument('--prinyato', help='otmetki (Z4508): реестр принятых — json {"nNN": {"sha256": …, "kto", "kogda", "istochnik"}}; нет — пуст')
    ap.add_argument('--out', required=True)
    ap.add_argument('--rezhim', default='polnaya', choices=('polnaya', 'odna', 'zhivaya', 'otmetki'),
                    help='zhivaya — живая страница старого формата (data-nw/data-prev): в --out только изменённые файлы для заливки (Z4490)')
    ap.add_argument('--versiya', default=None, help='для zhivaya: число после ?v= (по умолчанию — время)')
    a = ap.parse_args(argv)
    if a.rezhim == 'otmetki':
        if not a.stage_papka:
            ap.error('otmetki: нужна --stage-papka')
    elif not (a.tovar and a.stalo and a.stage):
        ap.error('нужны --tovar, --stalo и --stage')
    try:
        if a.rezhim == 'otmetki':
            p = otmetit_stranicu(a.tekushchaya, a.stage_papka, a.prinyato, a.out)
            print('страница %d · исправлено конвейером %d · принято вами %d · старых подмен %d · статус %s' % (p['vsego'], p['ispravleno_konvejerom'], p['prinyato_vami'], p['starye_podmeny'], p['status']))
            for s_ in p['problemy'] + ['нет файла модели: ' + x for x in p['net_fajla_modeli']] + ['принято другое: ' + x for x in p['prinyato_drugoe']]:
                print('ПРОБЛЕМА/пометка:', s_)
            return 1 if p['problemy'] else 0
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
