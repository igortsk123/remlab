"""Фото со страницы товара для магазина с мёртвыми адресами (T-20261209-01, владелец TG 4981 «1. ок»). Всё на синтетике: сети и базы нет.

  1) 404 на `image_url_hd` + живая страница + живое новое фото → замена (`replace`) на адрес со страницы (первое фото).
  2) Живой `image_url_hd` не трогаем (`kept`) и страницу не запрашиваем; «не смог проверить» (5xx/сеть/403) и 200-не-картинка — отказ, адрес прежний.
  3) Товар с мешем/моделью — `held`, сети нет совсем; в SQL записи есть то же условие (compare-and-set + нет меша), меняется одно поле.
  4) Отказы с причиной: страница 404, нет разметки, нет Product, чужой sku, нет фото, тот же адрес, новое фото мертво/не картинка.
  5) Вежливость: ≤ rate_per_s запросов/с (часы подменены), повтор с паузой при сбое, свой User-Agent без личных данных.
  6) Кэш ответов: повторный прогон — 0 запросов; «не смог проверить» в кэш не пишется.
  7) Общее правило: в коде нет имени магазина и ID товара; магазин — в rules/page-photo.json; битые правила — шаг ничего не делает.
  8) Прогон `run`: лимит считается по товарам без меша, меш-товары всегда в отчёте; без `--apply` база не пишется.
  9) load3 по-прежнему держит непустой HD (замена живёт здесь, не в SQL загрузки).
 10) T-20261209-02 Ш2: страница из параметра ссылки товара (только свой хост), группа вариантов, фото не меньше `min_px` (читается по заголовку).
    python tools/scout/tests/test_page_photo.py"""
import ast
import json
import os
import re
import sys
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
SCOUT = os.path.abspath(os.path.join(HERE, '..'))
sys.path.insert(0, SCOUT)
import remlab_tmp  # noqa: E402
remlab_tmp.use('test_page_photo')
import page_photo as PP  # noqa: E402

fails = 0


def check(name, cond, extra=''):
    global fails
    print(('OK   ' if cond else 'FAIL ') + name + (f' — {extra}' if extra and not cond else ''))
    fails += 0 if cond else 1


JPEG = b'\xff\xd8\xff\xe0' + b'0' * 64
RULES = PP.load_rules()
RULE = PP.shop_rule(RULES, 'tvoydom.ru')
SHOP = 'https://shop.example/catalog/{article}/'
OLD, NEW1, NEW2 = 'https://shop.example/photos/1.jpg', 'https://cdn.example/dam/aaa/1', 'https://cdn.example/dam/bbb/2'
TRULE = {'page_url': SHOP, 'image_index': 0, 'require_sku_match': True}


def ld(sku='A1', images=(NEW1, NEW2), typ='Product'):
    blk = json.dumps({'@type': typ, 'sku': sku, 'image': list(images)})
    return f'<html><script type="application/ld+json">{{"@type":"Organization"}}</script><script type="application/ld+json">{blk}</script></html>'.encode()


class Net:
    """Подмена сети: таблица url → (status, body) или список ответов подряд; считает запросы."""

    def __init__(self, table):
        self.table, self.calls, self.headers = table, [], []

    def __call__(self, url, headers, timeout, max_bytes):
        self.calls.append(url)
        self.headers.append(headers)
        v = self.table.get(url, (404, b''))
        if isinstance(v, list):
            v = v.pop(0) if len(v) > 1 else v[0]
        return v[0], v[1][:max_bytes]


class Clock:
    def __init__(self):
        self.t, self.sleeps = 0.0, []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def fetcher(net, rules=None, cache=None, clock=None):
    clock = clock or Clock()
    return PP.Fetcher(rules or {**RULES, 'retry_pause_s': 5}, cache, opener=net, sleep=clock.sleep, clock=clock.now, now=clock.now), clock


def row(**kw):
    return {'shop_mid': 1, 'external_id': 'e1', 'article': 'A1', 'image_url_hd': OLD, 'held': False, **kw}


PAGE = SHOP.format(article='A1')

# ---- 1. 404 → замена
net = Net({OLD: (404, b''), PAGE: (200, ld()), NEW1: (200, JPEG)})
f, _ = fetcher(net)
d = PP.decide(row(), TRULE, f, RULES)
check('404 + страница + живое фото → replace на первое фото страницы', d['status'] == 'replace' and d['new_hd'] == NEW1 and d['old_hd'] == OLD, d)
check('порядок запросов: адрес HD → страница → новое фото', net.calls == [OLD, PAGE, NEW1], net.calls)
net = Net({OLD: (410, b''), PAGE: (200, ld()), NEW2: (200, JPEG)})
f, _ = fetcher(net)
d = PP.decide(row(), {**TRULE, 'image_index': 1}, f, RULES)
check('410 тоже мёртв; image_index берёт нужное фото', d['status'] == 'replace' and d['new_hd'] == NEW2, d)

# ---- 2. живой не трогаем
net = Net({OLD: (200, JPEG)})
f, _ = fetcher(net)
d = PP.decide(row(), TRULE, f, RULES)
check('живой HD — kept, страницу не запрашивали', d['status'] == 'kept' and net.calls == [OLD], (d, net.calls))
for code, name in ((503, '5xx'), (403, '403'), (None, 'сеть')):
    net = Net({OLD: (code, b'')})
    f, _ = fetcher(net)
    d = PP.decide(row(), TRULE, f, RULES)
    check(f'HD «{name}» — отказ hd_probe_unknown, адрес не меняется', d['status'] == 'refused' and d['reason'] == 'hd_probe_unknown' and d['new_hd'] == '' and net.calls.count(PAGE) == 0, d)
net = Net({OLD: (200, b'<html>not found</html>')})
f, _ = fetcher(net)
d = PP.decide(row(), TRULE, f, RULES)
check('200 с HTML вместо картинки — отказ, не «мёртв»', d['reason'] == 'hd_probe_not_picture' and d['status'] == 'refused', d)

# ---- 3. меш — не трогаем, сети нет
net = Net({})
f, _ = fetcher(net)
d = PP.decide(row(held=True), TRULE, f, RULES)
check('товар с мешем — held, ни одного запроса', d['status'] == 'held' and not net.calls, (d, net.calls))
sql = PP.update_sql([{'shop_mid': 1, 'external_id': 'e1', 'old_hd': OLD, 'new_hd': NEW1}])
check('SQL записи: одно поле, compare-and-set, меш-товар отсекается', 'set image_url_hd = n.new_hd' in sql and 'p.image_url_hd = n.old_hd' in sql
      and 'asset_revisions' in sql and 'p.mesh_uri is not null' in sql and 'p.mesh_status is not null' in sql and sql.count(' set ') == 1, sql)
check('в SQL записи нет удаления (drop — только у временной таблицы «on commit drop»)',
      not re.search(r'\b(delete|drop|truncate)\b', sql.replace('on commit drop', ''), re.I), sql)
check('SQL записи: одна транзакция', sql.startswith('begin;') and sql.rstrip().endswith('commit;'), sql)
check('revert возвращает прежний адрес только если стоит новый', "set image_url_hd = '" + OLD + "'" in PP.revert_sql([{'shop_mid': 1, 'external_id': 'e1', 'old_hd': OLD, 'new_hd': NEW1}])
      and "image_url_hd = '" + NEW1 + "';" in PP.revert_sql([{'shop_mid': 1, 'external_id': 'e1', 'old_hd': OLD, 'new_hd': NEW1}]))
check('активный каталог — через витрину catalog_ready (в наличии + стиль + размеры)', 'catalog_ready' in PP.select_sql('s', 'active', 'x') and 'top_style' in PP.select_sql('s', 'active', 'x')
      and '"размеры_есть"' in PP.select_sql('s', 'active', 'x'))
check('кавычки в адресе не ломают SQL', PP.lit("a'b") == "'a''b'")

# ---- 4. отказы с причиной
def refusal(page, new=None, **kw):
    t = {OLD: (404, b''), PAGE: page}
    if new is not None:
        t.update(new)
    f, _ = fetcher(Net(t))
    return PP.decide(row(**kw), TRULE, f, RULES)


check('страница 404 — page_gone', refusal((404, b''))['reason'] == 'page_gone')
check('страница 500 — page_error (после повторов)', refusal((500, b''))['reason'].startswith('page_error'))
check('нет JSON-LD — no_jsonld', refusal((200, b'<html>x</html>'))['reason'] == 'no_jsonld')
check('нет Product — no_product', refusal((200, ld(typ='BreadcrumbList')))['reason'] == 'no_product')
check('чужой sku — sku_mismatch (не берём фото чужого товара)', refusal((200, ld(sku='OTHER')))['reason'] == 'sku_mismatch')
check('нет фото — no_image', refusal((200, ld(images=())))['reason'] == 'no_image')
check('нет артикула — no_article', refusal((200, ld()), article='')['reason'] == 'no_article')
check('тот же адрес — same_address', refusal((200, ld(images=(OLD,))))['reason'] == 'same_address')
check('новое фото 404 — new_image_dead', refusal((200, ld()), {NEW1: (404, b'')})['reason'] == 'new_image_dead')
check('новое фото не картинка — new_image_not_picture', refusal((200, ld()), {NEW1: (200, b'<html>')})['reason'] == 'new_image_not_picture')
check('новое фото 503 — new_image_unknown', refusal((200, ld()), {NEW1: (503, b'')})['reason'] == 'new_image_unknown')
check('пустой HD — skipped, ничего не запрашиваем', refusal((200, ld()), image_url_hd='')['status'] == 'skipped')
imgs, why = PP.product_images(PP.page_blocks('<script type="application/ld+json">{"@graph":[{"@type":["Thing","Product"],"sku":9,"image":{"url":"//cdn.example/x/1"}}]}</script>'.encode()), '9', 'https://s/p/')
check('разбор: @graph, @type списком, sku числом, image-объект, адрес «//»', imgs == ['https://cdn.example/x/1'] and not why, (imgs, why))

# ---- 5. вежливость
net = Net({OLD: (404, b''), PAGE: (200, ld()), NEW1: (200, JPEG)})
f, clock = fetcher(net)
PP.decide(row(), TRULE, f, RULES)
PP.decide(row(external_id='e2'), TRULE, f, RULES)   # второй товар — те же адреса, но кэша нет (cache=None) → 3 запроса подряд
stamps = []
net2 = Net({OLD: (404, b''), PAGE: (200, ld()), NEW1: (200, JPEG)})
clock2 = Clock()
f2 = PP.Fetcher({**RULES, 'rate_per_s': 2}, None, opener=lambda u, h, t, m: (stamps.append(clock2.t), net2(u, h, t, m))[1], sleep=clock2.sleep, clock=clock2.now, now=clock2.now)
PP.decide(row(), TRULE, f2, RULES)
PP.decide(row(), TRULE, f2, RULES)
gaps = [round(b - a, 3) for a, b in zip(stamps, stamps[1:])]
check('между запросами ≥ 0,5 с при rate_per_s=2 (≤2 запроса/с)', len(stamps) == 6 and min(gaps) >= 0.5, gaps)
net = Net({OLD: [(503, b''), (503, b''), (200, JPEG)]})
f, clock = fetcher(net)
d = PP.decide(row(), TRULE, f, RULES)
check('сбой → повтор с паузой; на третьем ответе адрес жив', d['status'] == 'kept' and net.calls.count(OLD) == 3 and clock.sleeps.count(5) == 2, (d, net.calls, clock.sleeps))
net = Net({OLD: (503, b'')})
f, clock = fetcher(net)
PP.decide(row(), TRULE, f, RULES)
check('повторов не больше retries', net.calls.count(OLD) == 1 + RULES['retries'], net.calls)
check('свой User-Agent без личных данных', all(h['User-Agent'] == RULES['user_agent'] for h in net.headers)
      and '@' not in RULES['user_agent'] and 'Mozilla' not in RULES['user_agent'] and 'remlab' in RULES['user_agent'], RULES['user_agent'])
check('картинку не качаем целиком: Range и максимум 2 КБ', 'Range' in net.headers[0] and net.headers[0]['Range'] == 'bytes=0-2047', net.headers[0])

# ---- 6. кэш
cache = os.path.join(os.environ.get('TMPDIR') or '.', 'cache-test')
net = Net({OLD: (404, b''), PAGE: (200, ld()), NEW1: (200, JPEG)})
f, _ = fetcher(net, cache=cache)
PP.decide(row(), TRULE, f, RULES)
n1 = len(net.calls)
net_b = Net({})
f_b, _ = fetcher(net_b, cache=cache)
d = PP.decide(row(), TRULE, f_b, RULES)
check('второй прогон из кэша: 0 запросов, тот же результат', n1 == 3 and not net_b.calls and d['status'] == 'replace' and f_b.hits == 3, (n1, net_b.calls, d))
cache2 = os.path.join(os.environ.get('TMPDIR') or '.', 'cache-test2')
net = Net({OLD: (503, b'')})
f, _ = fetcher(net, cache=cache2)
PP.decide(row(), TRULE, f, RULES)
net_c = Net({OLD: (200, JPEG)})
f_c, _ = fetcher(net_c, cache=cache2)
d = PP.decide(row(), TRULE, f_c, RULES)
check('«не смог проверить» в кэш не пишется — следующий прогон спросит снова', d['status'] == 'kept' and net_c.calls == [OLD], (d, net_c.calls))
f_old, clock_old = fetcher(Net({OLD: (404, b''), PAGE: (200, ld()), NEW1: (200, JPEG)}), cache=cache)
clock_old.t = 15 * 86400
check('кэш старше cache_ttl_days не берётся', f_old._cached('img', OLD) is None)

# ---- 7. общее правило
check('правила: магазин и страница заданы в json', RULE is not None and '{article}' in RULE['page_url'] and RULE.get('image_source') == 'jsonld_product_image', RULE)
src = open(os.path.join(SCOUT, 'page_photo.py'), encoding='utf-8').read()
tree = ast.parse(src)
doc_nodes = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
             and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], 'value', None), ast.Constant) and isinstance(n.body[0].value.value, str)}
lits = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_nodes]
check('в коде (вне пояснений) нет имени магазина', not any('tvoydom' in s.lower() or 'tvoi-dom' in s.lower() for s in lits), [s for s in lits if 'tvoydom' in s.lower()])
check('в коде нет ID товаров (10 цифр подряд)', not re.search(r'\b\d{10,}\b', '\n'.join(lits)))
bad = os.path.join(os.environ.get('TMPDIR') or '.', 'bad-rules.json')
open(bad, 'w', encoding='utf-8').write('{не json')
check('битые правила — магазинов нет, шаг не запускается', PP.shop_rule(PP.load_rules(bad), 'tvoydom.ru') is None)
check('чужой магазин без правила — нет правила', PP.shop_rule(RULES, 'other.example') is None)
check('самопроверка модуля проходит', PP.selftest() == 0)

# ---- 8. прогон run
rows = [row(external_id=f'h{i}', article=f'H{i}', held=True) for i in range(3)] + [row(external_id=f'f{i}', article=f'F{i}') for i in range(5)]
table = {OLD: (404, b''), NEW1: (200, JPEG)}
for i in range(5):
    table[SHOP.format(article=f'F{i}')] = (200, ld(sku=f'F{i}'))
net = Net(table)
rules_run = {**RULES, 'shops': {'shop.example': TRULE}}
out = os.path.join(os.environ.get('TMPDIR') or '.', 'out-run')
applied = []
PP.apply = lambda reps, d: applied.append(len(reps)) or len(reps)
s = PP.run('shop.example', 'active', 2, 's', out, False, None, rules=rules_run, rows=rows, opener=net)
check('лимит — по товарам без меша; меш-товары (3) всегда в отчёте и не тронуты', s['обработано'] == 2 and s['с_мешем_не_тронуты'] == 3 and s['к_замене'] == 2, s)
check('без --apply база не пишется', not applied and s['записано'] is None, (applied, s))
lines = [json.loads(x) for x in open(os.path.join(out, 'report.jsonl'), encoding='utf-8')]
check('отчёт: строка на товар, 3 held + 2 replace', sorted(d['status'] for d in lines) == ['held'] * 3 + ['replace'] * 2, lines)
check('сеть для held не тронута', all(not c.endswith('/H0/') for c in net.calls) and not any('H' in c.split('/')[-2] for c in net.calls if c.startswith(SHOP.split('{')[0])), net.calls)
s = PP.run('shop.example', 'active', 0, 's', out + '2', True, None, rules=rules_run, rows=rows, opener=Net(table))
check('--apply: в запись идут только замены (5), не held', applied == [5] and s['записано'] == 5, (applied, s))
try:
    PP.run('other.example', 'active', 1, 's', out + '3', False, None, rules=rules_run, rows=[], opener=Net({}))
    check('магазин вне правил — остановка', False)
except SystemExit:
    check('магазин вне правил — остановка', True)

# ---- 10. страница по ссылке товара (page_url_param), группа вариантов, минимальный размер (T-20261209-02 Ш2)
def jpg(w, h):
    return b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00' + b'\xff\xc0\x00\x11\x08' + h.to_bytes(2, 'big') + w.to_bytes(2, 'big') + b'\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01' + b'0' * 40


def png(w, h):
    return b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR' + w.to_bytes(4, 'big') + h.to_bytes(4, 'big') + b'\x08\x02\x00\x00\x00' + b'0' * 20


def webp_x(w, h):
    return b'RIFF\x00\x00\x00\x00WEBPVP8X\x0a\x00\x00\x00\x00\x00\x00\x00' + (w - 1).to_bytes(3, 'little') + (h - 1).to_bytes(3, 'little') + b'0' * 20


def avif(w, h):
    return b'\x00\x00\x00\x1cftypavif\x00\x00\x00\x00avifmif1' + b'0' * 30 + b'\x00\x00\x00\x14ispe\x00\x00\x00\x00' + w.to_bytes(4, 'big') + h.to_bytes(4, 'big')


check('размер по заголовку: jpeg/png/webp/avif', (PP.image_dims(jpg(1200, 800)), PP.image_dims(png(900, 700)), PP.image_dims(webp_x(1267, 839)), PP.image_dims(avif(1268, 840)))
      == ((1200, 800), (900, 700), (1267, 839), (1268, 840)), (PP.image_dims(jpg(1200, 800)), PP.image_dims(png(900, 700)), PP.image_dims(webp_x(1267, 839)), PP.image_dims(avif(1268, 840))))
check('размер: мусор и пустое — None, без падения', PP.image_dims(b'') is None and PP.image_dims(b'\xff\xd8\xff\xe0') is None and PP.image_dims(b'<html>') is None)

HOST = 'www.shop.example'
PPAGE = f'https://{HOST}/product/p1'
PURL = 'https://partner.example/cm/ab/?mid=1&goto=' + urllib.parse.quote(PPAGE, safe='') + '&erid=zz'
PRULE = {'page_url_param': 'goto', 'page_host': HOST, 'image_index': 0, 'require_sku_match': True, 'min_px': [800, 600]}
rr = row(url=PURL)
net = Net({OLD: (404, b''), PPAGE: (200, ld()), NEW1: (200, jpg(1200, 900))})
f, _ = fetcher(net)
d = PP.decide(rr, PRULE, f, RULES)
check('страница из параметра ссылки товара; фото ≥ min_px → replace', d['status'] == 'replace' and d['new_hd'] == NEW1 and PPAGE in net.calls, (d, net.calls))
for bad, name in (('https://partner.example/cm/?goto=' + urllib.parse.quote('https://evil.example/product/p1', safe=''), 'чужой хост'),
                  ('https://partner.example/cm/?mid=1', 'нет параметра'), ('', 'нет ссылки'),
                  ('https://partner.example/cm/?goto=' + urllib.parse.quote('ftp://' + HOST + '/p', safe=''), 'не http')):
    net = Net({OLD: (404, b'')})
    f, _ = fetcher(net)
    d = PP.decide(row(url=bad), PRULE, f, RULES)
    check(f'ссылка товара: {name} — отказ no_page_url, страницу не запрашиваем', d['status'] == 'refused' and d['reason'] == 'no_page_url' and net.calls == [OLD], (d, net.calls))
for body, why, name in ((jpg(640, 480), 'new_image_too_small', '640×480'), (jpg(1200, 500), 'new_image_too_small', 'короткая сторона 500'),
                        (b'\xff\xd8\xff\xe0' + b'0' * 64, 'new_image_size_unknown', 'размер не читается')):
    net = Net({OLD: (404, b''), PPAGE: (200, ld()), NEW1: (200, body)})
    f, _ = fetcher(net)
    d = PP.decide(rr, PRULE, f, RULES)
    check(f'min_px: {name} — отказ {why}, адрес не меняется', d['status'] == 'refused' and d['reason'] == why, d)
net = Net({OLD: (404, b''), PPAGE: (200, ld()), NEW1: (200, jpg(640, 480))})
f, _ = fetcher(net)
d = PP.decide(rr, {k: v for k, v in PRULE.items() if k != 'min_px'}, f, RULES)
check('без min_px размер не смотрим (как у прежнего магазина)', d['status'] == 'replace' and net.calls == [OLD, PPAGE, NEW1], (d, net.calls))
grp = json.dumps({'@type': 'ProductGroup', 'hasVariant': [{'@type': 'Product', 'sku': 'Z9', 'image': ['https://cdn.example/z']}, {'@type': 'Product', 'sku': 'A1', 'image': [NEW1]}]})
ghtml = f'<script type="application/ld+json">{grp}</script>'.encode()
check('группа вариантов: берём вариант с нужным sku', PP.product_images(PP.page_blocks(ghtml), 'A1', PPAGE) == ([NEW1], ''))
check('группа вариантов: чужой sku — sku_mismatch', PP.product_images(PP.page_blocks(ghtml), 'Q', PPAGE)[1] == 'sku_mismatch')
check('сама группа без вариантов — не товар (no_product)', PP.product_images(PP.page_blocks(f'<script type="application/ld+json">{json.dumps({"@type": "ProductGroup"})}</script>'.encode()), 'A1', PPAGE)[1] == 'no_product')
check('правило с параметром ссылки без хоста — правила нет (чужие хосты не ходим)', PP.shop_rule({'shops': {'x': {'page_url_param': 'goto'}}}, 'x') is None
      and PP.shop_rule({'shops': {'x': PRULE}}, 'x') == PRULE)
check('в json есть правило divan.ru с min_px 800×600, у tvoydom min_px нет', RULES['shops']['divan.ru']['min_px'] == [800, 600] and 'min_px' not in RULES['shops']['tvoydom.ru']
      and PP.shop_rule(RULES, 'divan.ru') is not None)
check('select_sql отдаёт ссылку товара (p.url)', 'p.url' in PP.select_sql('s', 'active', 'x'))
_psql, PP.psql = PP.psql, lambda sql, tuples=True: [['7', 'e9', 'A9', OLD, 'false', PURL], ['7', 'e8', 'A8', OLD, 'true', ''], ['bad']]
fr = PP.fetch_rows('s', 'all', 'x')
PP.psql = _psql
check('fetch_rows: 6 столбцов, url, held; кривая строка пропущена', len(fr) == 2 and fr[0]['url'] == PURL and fr[0]['held'] is False and fr[1]['held'] is True, fr)

# ---- 9. load3 держит непустой HD
l3 = open(os.path.join(SCOUT, 'load3.py'), encoding='utf-8').read()
check('load3: непустой image_url_hd не перезаписывается фидом (замена живёт в page_photo)', 'case when p.image_url_hd is not null then p.image_url_hd' in l3)

print('\nИТОГ: ' + ('все проверки пройдены' if not fails else f'провалено: {fails}'))
sys.exit(1 if fails else 0)
