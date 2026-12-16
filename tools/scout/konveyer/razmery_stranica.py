#!/usr/bin/env python3
"""СТРАНИЦА ТОВАРА МАГАЗИНА — последний источник недостающего размера (канва владельца TG 5667, директор 13.12, З5; все конвейеры).

Порядок источников — в `razmery_istochniki.py` (вторая таблица → MCP → страница). Здесь код САМ читает страницу, а не ждёт чужой файл:
  1. адрес — ссылка товара в каталоге (`products.url`/`room_catalog.url`, партнёрский редирект): настоящая страница — в параметре `goto`;
  2. на странице ищем только то, что магазин пишет прямо: «Габариты (ШхГхВ) 143x40x45 см» (подписи осей читаем по буквам Ш/Г/В, любой порядок);
     у divan.ru — «Размеры: Длина 217 см х Ширина 221 см» (звенья «Подпись N см» через «х» в любом порядке: Длина/Ширина/Глубина/Высота; у кровати длина — глубина, у остального — ширина: `razmery_istochniki.krovat`)
     высоту — из той же строки («… х Высота 76 см», «Длина х Высота х Глубина», «Ширина х Высота х Глубина»; «Размеры (ДхШхВ) …» без двоеточия — чужой блок страницы, не берём), а нет её там — одиночную «Высота изголовья: 95 см» (список вариантов не берём; высоту
     спального места из «Спальное место: …» не берём);
  3. страницы нет (404 — товар снят) или цифр нет — товар «ждёт размера», НИЧЕГО не подставляем (владелец TG 5053): типичных и «похожих» значений здесь нет;
  4. сеть не ответила — это «не прочитали», а не «размера нет»: попадает в `ne_prochitali`, прогон это видит.
Найденное кладётся в `dop["razmery_stranicy"][номер]` = {sh, g, v, istochnik: 'страница магазина <адрес>'}: уже известную меру `razmery_istochniki.dobrat` не перебивает.
Без numpy/PIL; сеть и база передаются снаружи (`fetch`, `db`) — тесты без сети."""
from __future__ import annotations

import html
import http.cookiejar
import re
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlparse

OSI = ('sh', 'g', 'v')
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36'
_X = r'[xXхХ×*]'
_CH = r'(\d+(?:[.,]\d+)?)'
_BUKVA = {'ш': 'sh', 'г': 'g', 'в': 'v'}
_PODPIS = {'Ширина': 'sh', 'Глубина': 'g', 'Высота': 'v'}
_ZVENO = r'(Длина|Ширина|Глубина|Высота)\s*' + _CH + r'\s*см'


def adres_stranicy(ssylka: str) -> str:
    """Партнёрская ссылка → настоящий адрес страницы магазина (`goto`); обычная ссылка — как есть; не http(s) — пусто."""
    u = str(ssylka or '').strip()
    u = (parse_qs(urlparse(u).query).get('goto') or [''])[0] or u
    p = urlparse(u)
    if p.scheme not in ('http', 'https') or not p.hostname:
        return ''
    host = p.hostname.lower()
    return f'{p.scheme}://{host}{p.path}' + (f'?{p.query}' if p.query and 'goto' not in u else '')


def tekst_stranicy(razmetka: str) -> str:
    s = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', str(razmetka or ''), flags=re.S | re.I)
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s))).strip()


def _f(x) -> float:
    return float(str(x).replace(',', '.'))


def razmery_iz_teksta(tekst: str, krovat: bool = False) -> dict:
    """{sh, g, v} из того, что магазин пишет прямо; чего нет — ключа нет. Ничего не выводим и не округляем."""
    t = str(tekst or '')
    res: dict = {}
    for m in re.finditer(r'Габариты\s*\(\s*([ШГВшгв])\s*' + _X + r'\s*([ШГВшгв])\s*' + _X + r'\s*([ШГВшгв])\s*\)\s*' + _CH + r'\s*' + _X + r'\s*' + _CH + r'\s*' + _X + r'\s*' + _CH + r'\s*см', t):
        osi = [_BUKVA[b.lower()] for b in m.group(1, 2, 3)]
        if sorted(osi) != sorted(OSI):
            continue                                              # подписи осей не ШГВ — не угадываем
        res = {o: _f(v) for o, v in zip(osi, m.group(4, 5, 6)) if _f(v) > 0}
        break
    if len(res) < 3:
        for m in re.finditer(r'Размеры:\s*(' + _ZVENO + r'(?:\s*' + _X + r'\s*' + _ZVENO + r'){1,2})', t):
            zvenya = re.findall(_ZVENO, m.group(1))
            if re.match(r'\s*' + _CH + r'\s*см', t[m.end():]) and zvenya[-1][0] == 'Высота':
                zvenya = zvenya[:-1]                              # «Высота 76 см 90 см» — список вариантов, не высота
            nazv = [p for p, _ in zvenya]
            if len(set(nazv)) != len(nazv) or len(zvenya) < 2 or {'Длина', 'Ширина', 'Глубина'} <= set(nazv):
                continue                                          # подпись дважды или три горизонтали — не наша строка, не угадываем
            osi: dict = {}
            for podpis, v in zvenya:
                if podpis == 'Длина':                             # «Длина» — глубина только у кровати, у остального ширина
                    o = 'g' if krovat else 'sh'
                elif podpis == 'Ширина' and 'Длина' in nazv:     # рядом с «Длиной» «Ширина» — вторая горизонталь (у не-кровати глубина)
                    o = 'sh' if krovat else 'g'
                else:
                    o = _PODPIS[podpis]
                osi[o] = _f(v)
            if len(osi) != len(zvenya):
                continue                                          # две подписи на одну ось (кровать: «Длина» + «Глубина») — не угадываем
            for o, v in osi.items():
                if o not in res and v > 0:
                    res[o] = v
            break
        m = re.search(r'Высота изголовья:\s*' + _CH + r'\s*см(?!\s*' + _CH + r'\s*см)', t)                      # одно значение; «95 см 110 см 130 см» — варианты, не берём
        if m and 'v' not in res and _f(m.group(1)) > 0:
            res['v'] = _f(m.group(1))
    return res


PRIZNAKI_KAPCHI = ('captchaImageExpireSeconds', 'captchaInputDisabledAtLastsExpireSeconds')   # заглушка Variti на ormatek.com
MAX_PEREHODOV = 3           # переходов по редиректу за одну страницу


def _sajt(url: str) -> str:
    """Имя сайта без «www.» и порта: переход «ormatek.com → www.ormatek.com» — тот же сайт, на чужой — нет."""
    h = (urlparse(url).hostname or '').lower()
    return h[4:] if h.startswith('www.') else h


class _TotZheSajt(urllib.request.HTTPRedirectHandler):
    """Штатный переход по 301/302/303/307/308, но не больше MAX_PEREHODOV и только на тот же сайт."""
    max_redirections = MAX_PEREHODOV

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _sajt(newurl) != _sajt(req.full_url):
            raise urllib.error.HTTPError(req.full_url, code, 'редирект на другой сайт ' + newurl, headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_http(url: str, tmo: float = 40.0):
    """→ текст страницы | None (страницы нет: 404/410 — товар снят). Сбой сети/сервера — исключением OSError.
    Куки хранит на время одного запроса (ormatek.com: 307 на тот же адрес с Set-Cookie, со вторым заходом — 200; без куки urllib крутился по кругу и сдавался «HTTP 307»)."""
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept-Language': 'ru,en;q=0.5'})
    opener = urllib.request.build_opener(_TotZheSajt, urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    try:
        with opener.open(req, timeout=tmo) as r:
            tekst = r.read().decode('utf-8', 'replace')
        if any(m in tekst[:6000] for m in PRIZNAKI_KAPCHI):
            raise OSError(f'магазин показал проверку на бота (капчу), страницу товара не отдал {url}')   # «не прочитали», не «цифр нет»; обходить капчу не пытаемся
        return tekst
    except urllib.error.HTTPError as e:
        if e.code in (404, 410):
            return None
        if e.code in (301, 302, 303, 307, 308):
            raise OSError(f'HTTP {e.code}: редирект не закончился за {MAX_PEREHODOV} переходов на тот же сайт ({e.msg}) {url}') from e
        raise OSError(f'HTTP {e.code} {url}') from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise OSError(f'{type(e).__name__}: {e} {url}') from e


def prochitat(ssylka: str, fetch=None, priznaki: tuple = ()) -> dict:
    """→ {'adres', 'status': 'est'|'net_stranicy'|'net_cifr'|'net_adresa', 'razmery': {sh,g,v}}; сбой сети — OSError наверх."""
    adres = adres_stranicy(ssylka)
    if not adres:
        return {'adres': '', 'status': 'net_adresa', 'razmery': {}}
    razmetka = (fetch or fetch_http)(adres)
    if razmetka is None:
        return {'adres': adres, 'status': 'net_stranicy', 'razmery': {}}
    from . import razmery_istochniki as RI
    rz = razmery_iz_teksta(tekst_stranicy(razmetka), RI.krovat(*(priznaki or ('',)), adres))
    return {'adres': adres, 'status': 'est' if rz else 'net_cifr', 'razmery': rz}


def adresa_tovarov(nomera: list, db=None) -> dict:
    """Номер → ссылка из каталога (`room_catalog`, нет — `products`). Сбой базы — исключением: «не прочитали» не равно «ссылки нет»."""
    spisok = [n for n in nomera if re.fullmatch(r'\d+:\d+', n)]
    if not spisok:
        return {}
    if db is None:
        import dimless as DL
        db = DL.db
    kl = ','.join(f"'{n}'" for n in spisok)
    res: dict = {}
    for tablica in ('room_catalog', 'products'):
        sql = f"select shop_mid::text||':'||external_id::text, url from {tablica} where shop_mid::text||':'||external_id::text in ({kl})"
        for n, u in db(sql):
            if u and n not in res:
                res[n] = str(u)
    return res


def _mer(rz: dict) -> int:
    return sum(1 for o in OSI if float((rz or {}).get(o) or 0) > 0)


def nuzhny(nomera: list, dop: dict, mcp: dict | None = None) -> list:
    """Товары, у которых после второй таблицы и MCP всё ещё меньше трёх мер (и страницы ещё нет в dop)."""
    from . import razmery_istochniki as RI
    karta = dop.get('razmery') or {}
    out = []
    for n in nomera:
        if n in (dop.get('razmery_stranicy') or {}):
            continue
        rz = RI.dobrat(dict(karta.get(n) or {}), n, {**dop, 'razmery_mcp': mcp or {}})
        if _mer(rz) < 3:
            out.append(n)
    return out


def dopolnit(dop: dict, nomera: list, mcp: dict | None = None, fetch=None, adresa: dict | None = None, db=None, say=print) -> dict:
    """Читает страницы магазина тем товарам, чьих мер не хватило, и кладёт найденное в dop['razmery_stranicy'] (готовые записи не трогает).
    → итог {'nashli': {номер: меры}, 'net_stranicy': [...], 'net_cifr': [...], 'net_adresa': [...], 'ne_prochitali': {номер: причина}}."""
    itog: dict = {'nashli': {}, 'net_stranicy': [], 'net_cifr': [], 'net_adresa': [], 'ne_prochitali': {}}
    nado = nuzhny(nomera, dop, mcp)
    if not nado:
        return itog
    adresa = adresa if adresa is not None else adresa_tovarov(nado, db)
    stranicy = dop.setdefault('razmery_stranicy', {})
    for n in nado:
        kart = (dop.get('kartochki') or {}).get(n) or {}
        try:
            r = prochitat(adresa.get(n, ''), fetch, ((dop.get('roli') or {}).get(n) or kart.get('role'), kart.get('name')))
        except OSError as e:
            itog['ne_prochitali'][n] = str(e)[:200]
            say(f'страница магазина {n}: не прочитали ({str(e)[:120]})')
            continue
        if r['status'] != 'est':
            itog[r['status']].append(n)
            say(f'страница магазина {n}: {r["status"]} {r["adres"]}')
            continue
        stranicy[n] = {**r['razmery'], 'istochnik': 'страница магазина ' + r['adres']}
        itog['nashli'][n] = r['razmery']
        say(f'страница магазина {n}: {r["razmery"]} {r["adres"]}')
    return itog
