"""Z4458: путь «поправленная модель → страница z167-n60-vse67». Один товар: на вход — папка текущей страницы, товар, GLB «Стало» и stage.json этапа;
на выход — НОВАЯ папка (копия для проверки, НЕ прод) со страницей, где у карточки товара «Стало» = эта модель, а переключатель «Было / Стало / Проба» остаётся.

Проверки ДО записи (любая красная — отказ, папка не создаётся):
  • stage.json: status OK, product_id = товар, output_sha256 = sha256 GLB «Стало» (модель и протокол — одно и то же, не на веру);
  • вес GLB «Стало» ≤ 5 МБ (жёсткий порог P-040, число — vorota_vesa.MAKS_BAYT); рост к «Было» > +5 % — НЕ отказ, а пометка «вес +N %» (слово владельца TG 2322/2324);
  • на странице есть карточка товара с тремя версиями в data-pe (was/new/proba) и файл «Было» на месте.
Предупреждения (не отказ): вход этапа (input_sha256) не равен «Стало», которое сейчас на странице, — цепочка идёт не от показанной модели.
После сборки страница проверяется по своему index.html: «Стало» в data-pe и data-src = новая модель, файл на месте, его sha256 = протоколу; «Было» и «Проба» не тронуты.
Режим `polnaya` (по умолчанию) — вся страница, неизменённые файлы — жёсткие ссылки (диск не растёт), `odna` — только карточка этого товара (лёгкая, для кадров).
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

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'p67_a14'))
import vorota_vesa as V  # noqa: E402

VERSII = ('was', 'new', 'proba')
PE_RE = re.compile(r'(<model-viewer\b[^>]*?\sdata-pe=")([^"]*)(")')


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
    sv.update({'stalo_sha256': sha, 'stalo_bajt': bajt, 'stage_output_sha256': st.get('output_sha256'), 'stage_input_sha256': st.get('input_sha256'), 'stage': st.get('stage')})
    if not st.get('output_sha256') or sha != st['output_sha256']:
        osh.append('sha256 «Стало» %s… не равен output_sha256 протокола %s…' % (sha[:12], str(st.get('output_sha256'))[:12]))
    if bajt == 0:
        osh.append('файл «Стало» пустой')
    if bajt > V.MAKS_BAYT:
        osh.append('вес %s МБ больше жёсткого порога %s МБ (P-040)' % (mb(bajt), mb(V.MAKS_BAYT)))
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
    novaya = novaya.replace('</section>', pometka + '</section>') if novaya.endswith('</section>') else novaya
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
                if r != 'index.html':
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
    shutil.copyfile(stalo, dst)
    with open(os.path.join(out, 'index.html'), 'w', encoding='utf-8', newline='') as f:
        f.write(novyj_html)
    paket = {'tovar': tovar, 'rezhim': rezhim, 'stalo_fajl': imya, 'preduprezhdeniya': pre, 'svedeniya': sv, 'problemy': proverit_stranicu(out, tovar, sv)}
    paket['status'] = 'PROBLEMY' if paket['problemy'] else 'OK'
    with open(os.path.join(out, 'paket-stalo.json'), 'w', encoding='utf-8', newline='') as f:
        json.dump(paket, f, ensure_ascii=False, indent=1, sort_keys=True)
    return paket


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
    return pr


def main(argv=None):
    ap = argparse.ArgumentParser(description='Z4458: «Стало» одного товара на страницу z167-n60-vse67 (копия для проверки, не прод)')
    ap.add_argument('--tekushchaya', required=True)
    ap.add_argument('--tovar', required=True)
    ap.add_argument('--stalo', required=True)
    ap.add_argument('--stage', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--rezhim', default='polnaya', choices=('polnaya', 'odna'))
    a = ap.parse_args(argv)
    try:
        p = sobrat(a.tekushchaya, a.tovar, a.stalo, a.stage, a.out, a.rezhim)
    except (ValueError, OSError) as e:
        print('ОТКАЗ: %s' % e)
        return 2
    print('%s · %s · «Стало» %s · вес %s МБ · статус %s' % (p['tovar'], p['rezhim'], p['stalo_fajl'], mb(p['svedeniya']['stalo_bajt']), p['status']))
    for s in p['problemy']:
        print('ПРОБЛЕМА:', s)
    for s in p['preduprezhdeniya']:
        print('предупреждение:', s)
    return 1 if p['problemy'] else 0


if __name__ == '__main__':
    sys.exit(main())
