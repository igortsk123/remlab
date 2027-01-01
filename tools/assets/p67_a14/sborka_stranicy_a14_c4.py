"""Z3852 (Z-A14, c4): сборщик пакета страницы z167-n60-vse67 по итоговым протоколам интегратора (Z3405).
Берёт ТЕКУЩУЮ страницу (локальная копия папки: index.html, f/, m/, p/ …), итоговые протоколы интегратора (<корень>/nN/itog-protokol.json)
и манифест базы веса (manifest-67-baza.tsv, Z3401). Собирает НОВУЮ отдельную папку: новая модель встаёт в карточку ТОЛЬКО если
  • протокол товара PASS и обязательный этап проверок OK;  • файл-выход на месте, его sha256 = записанному;  • цепочка хешей этапов сходится;
  • вес ПЕРЕСЧИТАН здесь по тем же воротам (vorota_vesa_stranica_v2.proverit_baza: ≤ +5 % к базе и ≤ 5 МБ), а не взят из протокола на веру;
  • модель и правда изменилась (sha отличается от той, что на странице).
Иначе в карточке остаётся то, что на странице сейчас (прежние принятые исправления сохраняются), причина пишется в paket.json.
Ничего не публикует: пишет только в --out (новая или пустая папка, не внутри и не поверх текущей страницы); публикует v2 по Z-A15.
Резерв и откат: index-prezhnyaya.html (прежняя страница), прежние модели остаются в m/ под своими именами, otkat.tsv и OTKAT.md.
Проверка пакета после сборки: верное число карточек, в каждой ровно одна модель, файл на месте, вес каждой показанной модели в воротах,
файл = записи в paket.json. Есть проблема — код возврата 1 (пакет всё равно записан, в paket.json status = PROBLEMY).
Номеров товаров в коде нет (они берутся из страницы и протоколов); подписи этапов — в a14_podpisi.json.

Запуск:  python3 sborka_stranicy_a14_c4.py --tekushchaya <папка страницы> --protokoly <корень протоколов> --manifest manifest-67-baza.tsv --out <новая папка> [--konfig a14_podpisi.json]
Платного 0, сеть не нужна, модели не разбирает (только размер и хеш)."""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vorota_vesa_stranica_v2 as VV  # noqa: E402

KART_RE = re.compile(r'(<section class="pair" id="[pb](\d+)")(.*?)(</section>)', re.S)
MV_RE = re.compile(r'<model-viewer\b[^>]*>')
PLAN_RE = re.compile(r'<p class="plan">.*?</p>', re.S)
ATTR_RE = re.compile(r'(?:src|href|data-src|data-nw|data-prev)="([^"#?]+)')


def atribut(tag, imya):
    """значение атрибута тега без «?v=…» (путь) или None"""
    m = re.search(r'\s%s="([^"?]*)(?:\?[^"]*)?"' % re.escape(imya), tag)
    return m.group(1) if m else None


def podmenit_atribut(tag, imya, znachenie):
    return re.sub(r'(\s%s=")[^"]*(")' % re.escape(imya), lambda m: m.group(1) + znachenie + m.group(2), tag, count=1)
STAT_PASS = 'PASS'


def sha256_file(put):
    h = hashlib.sha256()
    with open(put, 'rb') as f:
        for blok in iter(lambda: f.read(1 << 20), b''):
            h.update(blok)
    return h.hexdigest()


def chitat_konfig(put):
    with open(put, encoding='utf-8') as f:
        c = json.load(f)
    for k in ('versiya', 'ozhidaemo_kartochek', 'etap_proverki', 'prefiks', 'suffiks', 'obshchaya_podpis', 'bez_izmenenij', 'podpisi'):
        if k not in c:
            raise ValueError('в конфиге подписей нет поля %s' % k)
    if not isinstance(c['podpisi'], dict) or not isinstance(c['ozhidaemo_kartochek'], int) or c['ozhidaemo_kartochek'] < 1:
        raise ValueError('конфиг подписей: podpisi — объект, ozhidaemo_kartochek — целое > 0')
    return c


def chitat_protokoly(koren):
    """-> ({n: протокол}, [ошибки чтения]); берёт только папки вида nNN с itog-protokol.json"""
    res, err = {}, []
    if not os.path.isdir(koren):
        return res, ['нет папки протоколов %s' % koren]
    for imya in sorted(os.listdir(koren)):
        m = re.fullmatch(r'n(\d+)', imya)
        f = os.path.join(koren, imya, 'itog-protokol.json')
        if not m or not os.path.isfile(f):
            continue
        try:
            with open(f, encoding='utf-8') as fh:
                p = json.load(fh)
        except ValueError as e:
            err.append('%s: протокол не читается (%s)' % (imya, e))
            continue
        if not isinstance(p, dict):
            err.append('%s: протокол — не объект' % imya)
            continue
        res[int(m.group(1))] = p
    return res, err


def tsepochka_shoditsya(p):
    """хеши соседних этапов сходятся, последний выход = выходу товара; -> (ok, почему)"""
    ets = [e for e in (p.get('etapy') or []) if e.get('vhod_sha256') and e.get('vyhod_sha256')]
    for a, b in zip(ets, ets[1:]):
        if a['vyhod_sha256'] != b['vhod_sha256']:
            return False, 'цепочка хешей разорвана между %s и %s' % (a.get('etap'), b.get('etap'))
    if ets and ets[-1]['vyhod_sha256'] != p.get('vyhod_sha256'):
        return False, 'выход последнего этапа %s не равен выходу товара' % ets[-1].get('etap')
    return True, ''


def put_vyhoda(p, koren, n):
    v = p.get('vyhod')
    if not v:
        return None
    return v if os.path.isabs(v) else os.path.join(koren, 'n%d' % n, v)


def podpis(p, cfg):
    """человеческая подпись: этапы, которые реально изменили модель (статус OK и выход ≠ входу)"""
    chast = []
    for e in p.get('etapy') or []:
        if e.get('status') == 'OK' and e.get('vhod_sha256') and e.get('vyhod_sha256') and e['vhod_sha256'] != e['vyhod_sha256']:
            t = cfg['podpisi'].get(e.get('etap'), cfg['obshchaya_podpis'])
            if t not in chast:
                chast.append(t)
    if not chast:
        return cfg['bez_izmenenij']
    return cfg['prefiks'] + ', '.join(chast) + cfg['suffiks']


def reshit_kartochku(n, p, koren, cfg, baza_bajt, tek_put, bylo_mery=None, znaki=None):
    """-> dict: novaya (bool), prichina, put (новый файл или None), sha256, bajt, ves (статус ворот для нового)
    bylo_mery — {'nNN': {ключ меры: число}} меры принятой владельцем модели (Z4273): задано — подмена только если по каждой мере новая не хуже «Было»; None — защита выключена"""
    def net(prichina):
        return {'novaya': False, 'prichina': prichina, 'put': None, 'sha256': None, 'bajt': None, 'ves': None}
    if p is None:
        return net('нет итогового протокола')
    if p.get('product_id') != 'n%d' % n:
        return net('протокол чужого товара: %s' % p.get('product_id'))
    if p.get('status') != STAT_PASS:
        return net('протокол: %s — %s' % (p.get('status'), (p.get('prichina') or 'причина не названа')[:300]))
    pr = [e for e in (p.get('etapy') or []) if e.get('etap') == cfg['etap_proverki']]
    if not pr or pr[-1].get('status') != 'OK':
        return net('этап проверок %s не OK' % cfg['etap_proverki'])
    put = put_vyhoda(p, koren, n)
    if not put or not os.path.isfile(put):
        return net('файл-выход протокола не найден: %s' % put)
    sha = sha256_file(put)
    if sha != p.get('vyhod_sha256'):
        return net('хеш файла-выхода не равен записанному в протоколе')
    ok, why = tsepochka_shoditsya(p)
    if not ok:
        return net(why)
    bajt = os.path.getsize(put)
    st, pv = VV.proverit_baza(bajt, baza_bajt)
    if st != 'ОК':
        return {'novaya': False, 'prichina': 'вес: %s — %s' % (st, pv), 'put': put, 'sha256': sha, 'bajt': bajt, 'ves': st}
    if tek_put and os.path.isfile(tek_put) and sha256_file(tek_put) == sha:
        return {'novaya': False, 'prichina': 'без изменений: выход протокола равен модели на странице', 'put': put, 'sha256': sha, 'bajt': bajt, 'ves': st}
    nh = None
    if bylo_mery is not None:
        import zamechaniya_vladelca as ZV      # Z4273: «принятое не хуже» — меры и направления из реестра замечаний
        nh = ZV.reshenie_po_protokolu(bylo_mery.get('n%02d' % n), p, znaki or {})
        if not nh['podmena']:
            return {'novaya': False, 'prichina': 'не хуже «Было»: подмена запрещена, остаётся принятая модель — ' + '; '.join(nh['prichiny'])[:700],
                    'put': put, 'sha256': sha, 'bajt': bajt, 'ves': st, 'ne_huzhe': nh}
    return {'novaya': True, 'prichina': '', 'put': put, 'sha256': sha, 'bajt': bajt, 'ves': st, 'ne_huzhe': nh}


def otnositelnyj_bezopasen(s):
    return bool(s) and not s.startswith('/') and not re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', s) and '..' not in s.split('/')


def vyhod_dopustim(out, tek):
    """out — новая или пустая папка; не совпадает с текущей страницей и не внутри неё (папка вокруг страницы непуста и отсекается проверкой «не пуста»)"""
    o, t = os.path.realpath(out), os.path.realpath(tek)
    if o == t or o.startswith(t + os.sep):
        return False, 'папка пакета %s совпадает с текущей страницей или вложена в неё' % out
    if os.path.exists(out) and (not os.path.isdir(out) or os.listdir(out)):
        return False, 'папка пакета %s уже существует и не пуста' % out
    return True, ''


def sobrat(tek, koren, manifest, out, cfg, bylo_mery=None, znaki=None):
    """-> paket (dict). Пишет в out. Исключение ValueError — отказ до записи."""
    ok, why = vyhod_dopustim(out, tek)
    if not ok:
        raise ValueError(why)
    html_put = os.path.join(tek, 'index.html')
    if not os.path.isfile(html_put):
        raise ValueError('нет %s' % html_put)
    with open(html_put, encoding='utf-8') as f:
        html = f.read()
    man = VV.prochitat_manifest(manifest)
    prot, oshibki_chteniya = chitat_protokoly(koren)
    problemy, predupr, reshenia, kopii = [], [], {}, {}

    def kartochka(mo):
        nach, ns, telo, konec = mo.group(1), mo.group(2), mo.group(3), mo.group(4)
        n = int(ns)
        mv = MV_RE.search(telo)
        otn = atribut(mv.group(0), 'data-src') if mv else None
        if not otn:
            problemy.append('карточка %d: нет модели (model-viewer data-src)' % n)
            return mo.group(0)
        if not otnositelnyj_bezopasen(otn):
            problemy.append('карточка %d: небезопасный путь модели %s' % (n, otn))
            return mo.group(0)
        nw = atribut(mv.group(0), 'data-nw')
        tek_put = os.path.join(tek, otn)
        baza = (man.get(n) or {}).get('baza_bajt')
        r = reshit_kartochku(n, prot.get(n), koren, cfg, baza, tek_put, bylo_mery, znaki)
        if r['novaya'] and nw is not None and nw != otn:
            r = {'novaya': False, 'prichina': 'на странице по умолчанию показана не «новая» модель (data-nw ≠ data-src) — не трогаю', 'put': None, 'sha256': None, 'bajt': None, 'ves': None}
        zapis = {'n': n, 'novaya': r['novaya'], 'prichina': r['prichina'], 'bylo_fajl': otn, 'bylo_bajt': os.path.getsize(tek_put) if os.path.isfile(tek_put) else None,
                 'bylo_sha256': sha256_file(tek_put) if os.path.isfile(tek_put) else None, 'baza_bajt': baza}
        if r.get('ne_huzhe') is not None:
            zapis['ne_huzhe'] = r['ne_huzhe']
        if not os.path.isfile(tek_put):
            problemy.append('карточка %d: файла модели %s нет в текущей странице' % (n, otn))
        else:
            st, pv = VV.proverit_baza(zapis['bylo_bajt'], baza)
            zapis['bylo_ves'] = st
        izm_attr = re.search(r'data-izm="([01])"', telo.split('>', 1)[0])
        if r['novaya']:
            imya = 'm/n%d-%s.glb' % (n, r['sha256'][:8])
            kopii[imya] = r['put']
            zapis.update({'pokazano_fajl': imya, 'pokazano_bajt': r['bajt'], 'pokazano_sha256': r['sha256'], 'pokazano_ves': r['ves']})
            baza16 = ((man.get(n) or {}).get('strok') or {}).get('baza_sha16', '')
            izm = '1' if r['sha256'][:16] != baza16 else '0'
            zapis['izm'] = izm
            tag = podmenit_atribut(mv.group(0), 'data-src', imya)
            if nw is not None:
                tag = podmenit_atribut(tag, 'data-nw', imya)      # «прежняя версия» (data-prev) остаётся как была
            novoe = telo.replace(mv.group(0), tag, 1)
            golova, khvost = novoe.split('>', 1)
            if izm_attr:
                golova = re.sub(r'data-izm="[01]"', 'data-izm="%s"' % izm, golova, count=1)
            else:
                golova += ' data-izm="%s"' % izm
            novoe = golova + '>' + khvost
            plan = '<p class="plan">%s</p>' % podpis(prot[n], cfg)
            zapis['podpis'] = podpis(prot[n], cfg)
            if PLAN_RE.search(novoe):
                novoe = PLAN_RE.sub(lambda m: plan, novoe, count=1)
            elif '<details' in novoe:
                novoe = novoe.replace('<details', plan + '<details', 1)
            else:
                novoe += plan
            stroka = '<p><b>Пакет Z-A14:</b> модель заменена на %s · вес %d Б против базы %s Б · проверено кодом, принимает только человек</p>' % (imya, r['bajt'], baza)
            if '</details>' in novoe:
                novoe = novoe.replace('</details>', stroka + '</details>', 1)
            reshenia[n] = zapis
            return nach + novoe + konec
        zapis.update({'pokazano_fajl': otn, 'pokazano_bajt': zapis['bylo_bajt'], 'pokazano_sha256': zapis['bylo_sha256'], 'pokazano_ves': zapis.get('bylo_ves'),
                      'izm': izm_attr.group(1) if izm_attr else None})
        reshenia[n] = zapis
        return mo.group(0)

    novyj_html = KART_RE.sub(kartochka, html)
    lishnie = sorted(n for n in prot if n not in reshenia)
    if lishnie:
        predupr.append('протоколы товаров, которых нет на странице: %s' % ', '.join('n%d' % n for n in lishnie))
    for e in oshibki_chteniya:
        problemy.append(e)
    ozhid = cfg['ozhidaemo_kartochek']
    if len(reshenia) != ozhid:
        problemy.append('карточек на странице %d, ожидалось %d' % (len(reshenia), ozhid))
    for n, z in sorted(reshenia.items()):
        s = ((man.get(n) or {}).get('strok') or {})
        if z.get('bylo_sha256') and s.get('sha16_сейчас') and not z['bylo_sha256'].startswith(s['sha16_сейчас']):
            predupr.append('карточка %d: файл на странице не совпадает с манифестом (страница менялась после манифеста)' % n)
    os.makedirs(out, exist_ok=True)
    # файлы страницы: всё, на что ссылаются прежняя и новая страницы (без m/ новых), плюс новые модели
    for h in (html, novyj_html):
        for otn in ATTR_RE.findall(h):
            if not otnositelnyj_bezopasen(otn) or re.match(r'^(https?:|data:|mailto:)', otn):
                continue
            src = os.path.join(tek, otn)
            dst = os.path.join(out, otn)
            if os.path.isfile(src) and not os.path.exists(dst):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(src, dst)
            elif not os.path.isfile(src) and not otn.startswith('m/n') and otn not in kopii:
                predupr.append('ссылка %s ведёт на отсутствующий файл текущей страницы' % otn)
    for imya, put in kopii.items():
        dst = os.path.join(out, imya)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(put, dst)
    with open(os.path.join(out, 'index.html'), 'w', encoding='utf-8', newline='') as f:
        f.write(novyj_html)
    with open(os.path.join(out, 'index-prezhnyaya.html'), 'w', encoding='utf-8', newline='') as f:
        f.write(html)
    izmenennye = sorted(n for n, z in reshenia.items() if z['novaya'])
    paket = {'versiya': cfg['versiya'], 'kartochek': len(reshenia), 'izmeneno': len(izmenennye), 'ostavleno': len(reshenia) - len(izmenennye),
             'kartochki': {'n%d' % n: z for n, z in sorted(reshenia.items())}, 'problemy': problemy, 'preduprezhdeniya': predupr,
             'lishnie_protokoly': ['n%d' % n for n in lishnie]}
    with open(os.path.join(out, 'otkat.tsv'), 'w', encoding='utf-8', newline='') as f:
        f.write('n\tpokazano_sejchas\tvernut_na\n')
        for n in izmenennye:
            z = reshenia[n]
            f.write('n%d\t%s\t%s\n' % (n, z['pokazano_fajl'], z['bylo_fajl']))
    with open(os.path.join(out, 'OTKAT.md'), 'w', encoding='utf-8', newline='') as f:
        f.write('# Откат пакета страницы\n\nПрежняя страница — `index-prezhnyaya.html` в этой же папке (все её модели остались в `m/` под прежними именами). '
                'Откат целиком: положить `index-prezhnyaya.html` на место `index.html`. Откат одной карточки: в `index.html` вернуть `data-src` из таблицы `otkat.tsv` '
                '(колонка vernut_na) и `data-izm`/подпись как в прежней странице. Изменено карточек: %d из %d.\n' % (len(izmenennye), len(reshenia)))
    proverka = proverit_paket(out, cfg, man, paket)
    paket['problemy'] += proverka
    paket['status'] = 'PROBLEMY' if paket['problemy'] else 'OK'
    with open(os.path.join(out, 'paket.json'), 'w', encoding='utf-8', newline='') as f:
        json.dump(paket, f, ensure_ascii=False, indent=1, sort_keys=True)
    with open(os.path.join(out, 'paket.tsv'), 'w', encoding='utf-8', newline='') as f:
        f.write('n\tizmeneno\tpokazano_fajl\tpokazano_bajt\tves\tprichina\n')
        for n, z in sorted(reshenia.items()):
            f.write('n%d\t%s\t%s\t%s\t%s\t%s\n' % (n, 'da' if z['novaya'] else 'net', z.get('pokazano_fajl'), z.get('pokazano_bajt'), z.get('pokazano_ves'), (z['prichina'] or '').replace('\t', ' ').replace('\n', ' ')))
    return paket


def proverit_paket(out, cfg, man, paket):
    """проверка собранной папки по её же index.html; -> список проблем"""
    pr = []
    with open(os.path.join(out, 'index.html'), encoding='utf-8') as f:
        h = f.read()
    kart = KART_RE.findall(h)
    if len(kart) != cfg['ozhidaemo_kartochek']:
        pr.append('в собранной странице карточек %d, ожидалось %d' % (len(kart), cfg['ozhidaemo_kartochek']))
    videli = set()
    for _, ns, telo, _ in kart:
        n = int(ns)
        if n in videli:
            pr.append('карточка %d повторяется' % n)
        videli.add(n)
        if len(re.findall(r'<model-viewer', telo)) != 1:
            pr.append('карточка %d: моделей не одна' % n)
            continue
        tag = MV_RE.search(telo).group(0)
        put = atribut(tag, 'data-src')
        if not put or not otnositelnyj_bezopasen(put):
            pr.append('карточка %d: нет безопасного пути модели' % n)
            continue
        f = os.path.join(out, put)
        if not os.path.isfile(f):
            pr.append('карточка %d: файла %s нет в пакете' % (n, put))
            continue
        nw, prev = atribut(tag, 'data-nw'), atribut(tag, 'data-prev')
        if nw is not None and nw != put:
            pr.append('карточка %d: data-nw не равен показываемой модели' % n)
        if prev is not None and not (otnositelnyj_bezopasen(prev) and os.path.isfile(os.path.join(out, prev))):
            pr.append('карточка %d: файла «прежней версии» %s нет в пакете' % (n, prev))
        z = (paket['kartochki'].get('n%d' % n) or {})
        if z.get('pokazano_fajl') != put or z.get('pokazano_sha256') != sha256_file(f):
            pr.append('карточка %d: показанный файл не равен записи в paket.json' % n)
        st, pv = VV.proverit_baza(os.path.getsize(f), (man.get(n) or {}).get('baza_bajt'))
        if st != 'ОК':
            pr.append('карточка %d: модель не проходит ворота веса (%s)' % (n, pv))
    return pr


def main(argv=None):
    ap = argparse.ArgumentParser(description='Z3852 Z-A14: пакет страницы по итоговым протоколам интегратора (ничего не публикует)')
    ap.add_argument('--tekushchaya', required=True)
    ap.add_argument('--protokoly', required=True)
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--konfig', default=os.path.join(HERE, 'a14_podpisi.json'))
    ap.add_argument('--bylo-mery', help='Z4273: json {nNN: {ключ меры: число}} — меры принятой владельцем модели; задан — новая модель не подменяет принятую, если хоть по одной мере хуже')
    a = ap.parse_args(argv)
    try:
        cfg = chitat_konfig(a.konfig)
        bylo_mery = znaki = None
        if a.bylo_mery:
            import zamechaniya_vladelca as ZV
            with open(a.bylo_mery, encoding='utf-8') as fh:
                bylo_mery = json.load(fh)
            znaki = ZV.prochitat_reestr()['znaki_mer']
        else:
            print('защита «не хуже Было» выключена: нет --bylo-mery')
        p = sobrat(a.tekushchaya, a.protokoly, a.manifest, a.out, cfg, bylo_mery, znaki)
    except (ValueError, OSError) as e:
        print('ОТКАЗ: %s' % e)
        return 2
    print('карточек %d · изменено %d · оставлено %d · статус %s' % (p['kartochek'], p['izmeneno'], p['ostavleno'], p['status']))
    for s in p['problemy']:
        print('ПРОБЛЕМА:', s)
    for s in p['preduprezhdeniya']:
        print('предупреждение:', s)
    return 1 if p['problemy'] else 0


if __name__ == '__main__':
    sys.exit(main())
