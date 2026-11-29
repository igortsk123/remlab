#!/usr/bin/env python3
"""Ссылка на объявление etagi → поля объявления (срез С2 /try, план `try-skvoznoy-02`, слово владельца на код — TG 2034). Бэкенд, экрана нет.

  python tools/floorplan/try_ssylka.py --url https://kazan.etagi.com/realty/14434035/ [--url …] [--plan-out ПАПКА] [--out result.json]
  python tools/floorplan/try_ssylka.py --html сохранённая_страница.html[.gz] [--url …]      # без сети: только разбор

Как читаем (один источник истины — сбор «Этажи»):
· страницу берём так же, как сбор (`ru_collect_svezhie2h.py`): `ssh <русский сервер проекта> "curl -sL … URL"` → stdout; на сервере ничего не пишем;
· разбор — `etagi_obyavlenie.py` (parse_listing сбора + parse_page/dlya_llm из `obyavlenie.py`, буква в букву; сверку с живым сбором держит тест);
· блок узнаём по ОБОИМ видам капчи: «Security check» и русская «Проверка безопасности» (id=captcha-title, урок 1129); заглушку не разбираем и не храним.
Вежливость к сайту: СВОЙ слот (сбор не тормозим и не трогаем): ≥ 5 с между любыми двумя запросами этого модуля и ≥ 6 с на одном сервере (как у сбора),
блокировка/состояние — файл-замок в `TRY_SSYLKA_STATE` (по умолчанию ~/.cache/try-ssylka), поэтому несколько процессов вместе не частят. Капча → этот сервер
отдыхает 30 мин (`TRY_SSYLKA_PAUSE_MIN`), ответ «captcha» сразу, БЕЗ повтора. Запрос человека идёт перед сбором только в смысле «сразу, в своём слоте»: очереди сбора он не ждёт.
Чужая ссылка (cian/avito/не карточка) не читается: статус `foreign`, слова для человека — в `message`. В командную строку сервера попадает только ссылка, собранная
из проверенных города и номера (`https://<город>.etagi.com/realty/<N>/`), не строка пользователя.

Загрузка /try (TG 2089) — `prepare_input(url, file_path, work_dir)`: файл ИЛИ ссылка, или оба; три случая link_only / file_and_link / file_only и контракт выхода — в её докстроке;
CLI: `--file F [--url U] --work-dir D` (код выхода 0 ok · 4 файл не найден · 5 нужен файл/ввод).

Результат read_url (dict): status ok | foreign | captcha | paused | fail | ne_obyavlenie; при ok — `listing` (как listing.json сбора), `obyavlenie` (как поле сбора:
комнаты, площади, кухня, этаж, адрес, …), `plan` {url,w,h} (самая большая схема листа), `fields` — плоская выжимка для экрана.
Код выхода CLI: 0 ok · 2 foreign · 3 captcha/paused · 4 fail/ne_obyavlenie. Платного нет ($0), агента и шлюза нет."""
from __future__ import annotations

import argparse
import fcntl
import gzip
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import etagi_obyavlenie as eo  # noqa: E402

GAP_ALL = 5.0                      # с между любыми двумя запросами модуля (свой слот)
GAP_SERVER = 6.0                   # с на одном сервере (как GAP сбора)
PAUSE_MIN = 30.0                   # отдых сервера после капчи / 3 отказов подряд
CURL_MAX_S = 25
PAGE_MIN = 5000                    # страница короче — не страница (сбор: cached(url, hp, 5000))
PLAN_MIN = 3000                    # картинка плана короче — не картинка (сбор: psz < 3000)
MAX_BYTES = 6_000_000
SERVERS_DEFAULT = {'a': '193.160.208.41', 'b': 'root@153.80.247.164'}      # как SERVERS в obyavlenie.py; ssh-ключи — те же, что у сбора
FOREIGN_MSG = 'эту ссылку не читаем, впишите размеры'
URL_RE = re.compile(r'^https?://([a-z][a-z0-9-]{1,30})\.etagi\.com/realty/(\d{5,10})/?(?:[?#].*)?$', re.I)
PLAN_URL_RE = re.compile(r'^https://[A-Za-z0-9.-]{3,80}/[A-Za-z0-9/._%-]{3,300}$')


def parse_url(url):
    """(город, номер, каноническая ссылка) или None, если это не карточка объявления etagi."""
    m = URL_RE.match((url or '').strip())
    if not m:
        return None
    city, oid = m.group(1).lower(), m.group(2)
    return city, oid, 'https://%s.etagi.com/realty/%s/' % (city, oid)


def _servers_from_env():
    raw = os.environ.get('TRY_SSYLKA_SERVERS', '').strip()
    if not raw:
        return dict(SERVERS_DEFAULT)
    out = {}
    for part in raw.split(','):
        nm, _, host = part.partition('=')
        if nm.strip() and host.strip():
            out[nm.strip()] = host.strip()
    return out or dict(SERVERS_DEFAULT)


class Slot:
    """Очередь запросов модуля: общий замок + состояние (последний запрос, отдых серверов) в файле. Зависимости — через параметры, для теста без сети."""

    def __init__(self, state_dir=None, servers=None, clock=time.time, sleep=time.sleep, runner=subprocess.run, pause_min=None):
        self.dir = Path(state_dir or os.environ.get('TRY_SSYLKA_STATE') or '~/.cache/try-ssylka').expanduser()
        self.servers = servers or _servers_from_env()
        self.clock, self.sleep, self.runner = clock, sleep, runner
        self.pause_s = 60.0 * float(pause_min if pause_min is not None else os.environ.get('TRY_SSYLKA_PAUSE_MIN', PAUSE_MIN))

    def _load(self):
        try:
            return json.loads((self.dir / 'state.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return {}

    def _save(self, st):
        tmp = self.dir / ('state.json.tmp-%d' % os.getpid())
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, self.dir / 'state.json')

    def request(self, url, kind='page'):
        """Один запрос через сервер из слота. → {'status': 'ok'|'captcha'|'paused'|'fail', 'data': bytes, 'server': имя, 'retry_in': с (при paused)}.
        Без повтора: любой отказ возвращается сразу."""
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.dir / '.lock', 'a+') as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                return self._request_locked(url, kind)
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)

    def _request_locked(self, url, kind):
        st = self._load()
        sv = st.setdefault('servers', {})
        now = self.clock()
        live = [n for n in self.servers if sv.get(n, {}).get('paused_until', 0) <= now]
        if not live:
            nxt = min(sv.get(n, {}).get('paused_until', 0) for n in self.servers)
            return {'status': 'paused', 'data': b'', 'server': None, 'retry_in': max(0.0, nxt - now)}
        name = min(live, key=lambda n: sv.get(n, {}).get('last', 0))        # дольше всех отдыхавший
        wait = max(st.get('last_all', 0) + GAP_ALL, sv.get(name, {}).get('last', 0) + GAP_SERVER) - self.clock()
        if wait > 0:
            self.sleep(wait)
        cmd = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', self.servers[name], "curl -sL --max-time %d -A '%s' '%s'" % (CURL_MAX_S, eo.UA, url)]
        try:
            r = self.runner(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=CURL_MAX_S + 25)
            data = r.stdout[:MAX_BYTES] if r.returncode == 0 else b''
        except (OSError, subprocess.SubprocessError):
            data = b''
        t = self.clock()
        st['last_all'] = t
        rec = sv.setdefault(name, {})
        rec['last'] = t
        floor = PAGE_MIN if kind == 'page' else PLAN_MIN
        status = 'ok'
        if 0 < len(data) < eo.BLOCK_MAX and eo.is_blocked_bytes(data):
            status, data = 'captcha', b''
            rec['paused_until'] = t + self.pause_s
            rec['fails'] = 0
        elif len(data) < floor:
            status, data = 'fail', b''
            rec['fails'] = rec.get('fails', 0) + 1
            if rec['fails'] >= 3:
                rec['paused_until'] = t + self.pause_s
                rec['fails'] = 0
        else:
            rec['fails'] = 0
        self._save(st)
        return {'status': status, 'data': data, 'server': name, 'retry_in': 0.0}


def decode_page(data):
    if data[:2] == b'\x1f\x8b':
        data = gzip.decompress(data)
    return data.decode('utf-8', errors='ignore')


def build_result(html, canon, city, oid, server=None, fetched_at=None):
    """Страница → результат. Листинг собираем так же, как сбор (`add`: info = extra + url/kind/title/rooms/square_total/plan_url/plan_size), поле — parse_page."""
    # шум \x00 в описании (защита сайта от копирования) чистит сам parse_page сбора (strip_ctrl, вшит в etagi_obyavlenie.py) — здесь своей чистки нет, источник истины один
    d = eo.parse_listing(html.replace('\\u002F', '/'))
    lay = max(d['layouts'], key=lambda x: x['w'] * x['h']) if d['layouts'] else None
    kind = 'новостройка' if d['newcomplex'] not in (None, 'null') else 'вторичка'
    info = {'floor': d['floor'], 'floors': d['floors'], 'newcomplex': d['newcomplex'], 'url_kvartira': canon, 'url': canon, 'kind_guess': kind, 'title': d['title'],
            'rooms': d['rooms'], 'square_total': d['square_total'] or d['square'], 'plan_url': lay['url'] if lay else None, 'plan_size': [lay['w'], lay['h']] if lay else None}
    ob = eo.parse_page(html, info)
    ob['fetched_at'] = fetched_at or time.strftime('%Y-%m-%d', time.gmtime())
    res = {'url': canon, 'city': city, 'id': oid, 'server': server, 'listing': info, 'obyavlenie': ob, 'plan': ({'url': lay['url'], 'w': lay['w'], 'h': lay['h']} if lay else None)}
    if ob.get('tip') == 'zhk-stranitsa':
        res['status'] = 'ne_obyavlenie'
        res['message'] = 'это страница ЖК, а не объявления — впишите размеры'
        return res
    res['status'] = 'ok'
    res['fields'] = fields_of(ob, info, res['plan'])
    return res


def fields_of(ob, info, plan):
    """Плоская выжимка для экрана Э1/Э2: то, что нужно таблице и подсказке (комнаты, площади, кухня, этаж, адрес, картинка плана).
    Откуда число (владелец TG 2357: описание главнее листа, характеристики карточки — ниже, «их человек просто тыкает»): `kitchen_area`,
    `total_area` — характеристики; `rooms_areas`, `kitchen_area_description` — текст описания; `living_area` — по `living_area_source`. Всё — в `istochnik`."""
    return {'rooms': info.get('rooms'), 'rooms_text': ob.get('rooms_text'), 'total_area': ob.get('total_area'), 'living_area': ob.get('living_area'),
            'kitchen_area': ob.get('kitchen_area'), 'kitchen_area_description': ob.get('kitchen_area_description'), 'rooms_areas': ob.get('rooms_areas'),
            'istochnik': {'total_area': 'характеристики', 'kitchen_area': 'характеристики', 'living_area': ob.get('living_area_source'),
                          'rooms_areas': 'описание', 'kitchen_area_description': 'описание'},
            'floor': ob.get('floor'), 'floors': ob.get('floors'),
            'address': ob.get('address'), 'plan_url': plan['url'] if plan else None, 'plan_w': plan['w'] if plan else None, 'plan_h': plan['h'] if plan else None,
            'dlya_llm': ob.get('dlya_llm')}


def read_url(url, slot=None, plan_out=None, save_html=None):
    """Главный вход: ссылка → результат (см. шапку). plan_out — ПАПКА для картинки плана (<город>-<номер>.<расш.>; ещё один запрос в том же слоте);
    save_html — ПАПКА для сырой страницы (<город>-<номер>.html.gz; без запроса, для разбора позже)."""
    p = parse_url(url)
    if not p:
        return {'status': 'foreign', 'url': url, 'message': FOREIGN_MSG}
    city, oid, canon = p
    slot = slot or Slot()
    t0 = time.time()
    r = slot.request(canon, 'page')
    if r['status'] != 'ok':
        out = {'status': r['status'], 'url': canon, 'city': city, 'id': oid, 'server': r['server']}
        if r['status'] == 'paused':
            out['retry_in'] = round(r['retry_in'])
        out['message'] = {'captcha': 'сайт просит проверку — подождите и вставьте ссылку позже или впишите размеры', 'paused': 'сайт недавно просил проверку — подождите',
                          'fail': 'страница не скачалась — впишите размеры'}[r['status']]
        return out
    if save_html:
        Path(save_html).mkdir(parents=True, exist_ok=True)
        (Path(save_html) / ('%s-%s.html.gz' % (city, oid))).write_bytes(gzip.compress(r['data'], 6))
    res = build_result(decode_page(r['data']), canon, city, oid, r['server'])
    res['took_s'] = round(time.time() - t0, 1)
    if plan_out and res['status'] == 'ok' and res['plan']:
        ext = os.path.splitext(res['plan']['url'])[1].lower() or '.jpg'
        res['plan_file'] = fetch_plan(res['plan']['url'], os.path.join(plan_out, '%s-%s%s' % (city, oid, ext)), slot)
    return res


def fetch_plan(plan_url, out_path, slot):
    """Картинка плана (cdn) в файл; возвращает путь или строку-причину отказа с «!» в начале."""
    if not PLAN_URL_RE.match(plan_url or ''):
        return '!ссылка на план не из белого вида'
    r = slot.request(plan_url, 'plan')
    if r['status'] != 'ok':
        return '!' + r['status']
    if not is_raster(r['data']):                              # svg застройщика, html-ошибка и т.п. листом не станут (сбор: новостройки с svg отдельно)
        return '!не растровая картинка'
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_bytes(r['data'])
    return str(out_path)


def is_raster(data):
    """jpeg / png / webp по первым байтам (расширению из ссылки не верим)."""
    return data[:3] == b'\xff\xd8\xff' or data[:8] == b'\x89PNG\r\n\x1a\n' or (data[:4] == b'RIFF' and data[8:12] == b'WEBP')


def _sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def prepare_input(url=None, file_path=None, work_dir=None, slot=None):
    """Загрузка /try (слово владельца TG 2089): хотя бы одно из двух — файл ИЛИ ссылка etagi, или оба. Три случая + «ничего»:
      · link_only     — только ссылка: картинка плана из объявления становится ЛИСТОМ (`sheet.source = listing_plan`), поля объявления — `listing_fields`;
      · file_and_link — лист из ФАЙЛА (`sheet.source = file`), поля из объявления, картинка объявления — только справкой в фактуру (`faktura.role = spravka`), читатель листа её не видит;
      · file_only     — как раньше: ссылки нет, запроса к сайту нет, `listing_fields` = None;
      · nothing       — ни того, ни другого: status `need_input`.
    Ссылка не прочиталась (капча/отказ/чужая/нет схемы): при файле лист всё равно из файла (`status ok`, причина — в `link` и `warnings`); без файла `status = need_file`
    (`message` — слова для человека; `listing_fields` отдаём, если страница прочиталась, — экран может предзаполнить таблицу). Выход-контракт (dict):
      case, status (ok | need_file | need_input | file_missing), message, warnings[], sheet {path, source, sha256} | None, listing_fields (= res['fields']) | None,
      link {status, message, url, server, took_s} | None, faktura {role, url, fetched_at, server, listing, obyavlenie, plan, plan_file, plan_sha256} | None.
    work_dir нужен, когда есть ссылка (сюда ложится картинка плана: <work_dir>/listing-plan/<город>-<номер>.<расш.>)."""
    url = (url or '').strip() or None
    out = {'case': None, 'status': 'ok', 'message': None, 'warnings': [], 'sheet': None, 'listing_fields': None, 'link': None, 'faktura': None}
    if file_path and not Path(file_path).is_file():
        out.update(case='file_only' if not url else 'file_and_link', status='file_missing', message='файл не найден')
        return out
    out['case'] = 'file_and_link' if (file_path and url) else 'link_only' if url else 'file_only' if file_path else 'nothing'
    if file_path:
        out['sheet'] = {'path': str(file_path), 'source': 'file', 'sha256': _sha256(file_path)}
    if not url:
        if not file_path:
            out.update(status='need_input', message='загрузите файл или вставьте ссылку etagi')
        return out
    if not work_dir:
        raise ValueError('work_dir нужен, когда есть ссылка')
    res = read_url(url, slot, plan_out=os.path.join(str(work_dir), 'listing-plan'))
    out['link'] = {k: res.get(k) for k in ('status', 'message', 'url', 'server', 'took_s')}
    plan_file = res.get('plan_file')
    plan_ok = bool(plan_file) and not str(plan_file).startswith('!')
    if res['status'] == 'ok':
        out['listing_fields'] = res['fields']
        out['faktura'] = {'role': 'spravka' if file_path else 'sheet', 'url': res['url'], 'fetched_at': res['obyavlenie'].get('fetched_at'), 'server': res.get('server'),
                          'listing': res['listing'], 'obyavlenie': res['obyavlenie'], 'plan': res['plan'], 'plan_file': plan_file if plan_ok else None,
                          'plan_sha256': _sha256(plan_file) if plan_ok else None}
        if not res['plan']:
            why = 'в объявлении нет схемы планировки'
        elif not plan_ok:
            why = 'схема из объявления не скачалась (%s)' % str(plan_file).lstrip('!')
        else:
            why = None
    else:
        why = res.get('message') or 'ссылка не прочиталась'
    if file_path:
        if why:
            out['warnings'].append('ссылка: %s — лист из файла, поля объявления не взяты' % why if res['status'] != 'ok' else 'ссылка: %s' % why)
        return out
    if why:                                                   # только ссылка и листа нет
        out.update(status='need_file', message='%s — загрузите файл' % why)
        return out
    out['sheet'] = {'path': plan_file, 'source': 'listing_plan', 'sha256': out['faktura']['plan_sha256']}
    return out


def read_html_file(path, url=None):
    """Без сети: сохранённая страница (.html / .html.gz) → результат."""
    raw = Path(path).read_bytes()
    p = parse_url(url) if url else None
    city, oid, canon = p if p else ('', '', url or '')
    return build_result(decode_page(raw), canon, city, oid, None, fetched_at=time.strftime('%Y-%m-%d', time.gmtime(Path(path).stat().st_mtime)))


EXIT = {'ok': 0, 'foreign': 2, 'captcha': 3, 'paused': 3, 'fail': 4, 'ne_obyavlenie': 4}


def main(argv=None):
    ap = argparse.ArgumentParser(description='ссылка etagi → поля объявления (С2 /try)')
    ap.add_argument('--url', action='append', default=[], help='ссылка на объявление etagi; можно несколько')
    ap.add_argument('--html', help='сохранённая страница (.html/.html.gz): разобрать без сети')
    ap.add_argument('--file', help='загрузка /try (TG 2089): файл листа; вместе с одним --url и --work-dir — режим prepare_input (файл ИЛИ ссылка, или оба)')
    ap.add_argument('--work-dir', help='папка для картинки плана из объявления (режим prepare_input)')
    ap.add_argument('--plan-out', help='папка: класть картинку плана (<город>-<номер>.<расш.>) — ещё один запрос в слоте')
    ap.add_argument('--save-html', help='папка: класть сырую страницу (<город>-<номер>.html.gz) для разбора позже')
    ap.add_argument('--out', help='записать результат в файл (иначе — в stdout)')
    a = ap.parse_args(argv)
    if a.file or (a.work_dir and a.url):
        r = prepare_input(a.url[0] if a.url else None, a.file, a.work_dir)
        txt = json.dumps(r, ensure_ascii=False, indent=1)
        if a.out:
            Path(a.out).write_text(txt, encoding='utf-8')
        else:
            print(txt)
        return {'ok': 0, 'file_missing': 4}.get(r['status'], 5)
    if a.html:
        res = [read_html_file(a.html, a.url[0] if a.url else None)]
    elif a.url:
        slot = Slot()
        res = []
        for u in a.url:
            res.append(read_url(u, slot, a.plan_out, a.save_html))
    else:
        ap.error('нужен --url или --html')
    out = res[0] if len(res) == 1 else res
    txt = json.dumps(out, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).write_text(txt, encoding='utf-8')
    else:
        print(txt)
    return max(EXIT.get(r['status'], 4) for r in res)


if __name__ == '__main__':
    sys.exit(main())
