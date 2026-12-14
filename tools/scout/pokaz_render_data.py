"""Данные страницы показа для фото по кнопке (T-20261214, TG 3365/3418): комнаты и товары страницы → `~/scout-scenes/pokaz-demo/pokaz-data.json`.

Служба принимает заказ с `set: "pokaz"` и сверяет расстановку с этим файлом. Картинки товаров на странице записаны адресами сайта
(`/demo/img/…`, `/test/…/dimg/…`), а рендер читает их из каталога витрины как `img/<имя>`: пути переписываются, недостающие файлы скачиваются.
Запуск после пересборки страницы показа:  python3 tools/scout/pokaz_render_data.py <данные страницы: t/d/<план>.json>
"""
import json
import os
import sys
import urllib.request

SITE = os.environ.get('POKAZ_SITE') or 'https://remont-lab.online'
DEMO_DIR = os.environ.get('DEMO_LOCAL_DIR') or os.path.expanduser('~/scout-scenes/flat215-demo')
OUT = os.environ.get('POKAZ_DATA_FILE') or os.path.expanduser('~/scout-scenes/pokaz-demo/pokaz-data.json')


def local_img(url: str) -> str:
    """`/любой/путь/имя.jpg` → `img/имя.jpg`; чужой адрес и уже локальный путь — как есть."""
    if not url.startswith('/') or url.startswith('//'):
        return url
    return 'img/' + url.rsplit('/', 1)[-1]


def rewrite(o, need: dict):
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            if k in ('img', 'img_art') and isinstance(v, str):
                out[k] = local_img(v)
                if out[k] != v:
                    need[out[k]] = v
            else:
                out[k] = rewrite(v, need)
        return out
    if isinstance(o, list):
        return [rewrite(x, need) for x in o]
    return o


def fetch(url: str) -> bytes:
    req = urllib.request.Request(SITE + url, headers={'User-Agent': 'remlab-render'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def main(src: str) -> int:
    need: dict = {}
    data = rewrite(json.load(open(src, encoding='utf-8')), need)
    got, lost = 0, []
    for rel, url in sorted(need.items()):
        path = os.path.join(DEMO_DIR, rel)
        if os.path.isfile(path):
            continue
        try:
            body = fetch(url)
        except OSError as e:
            lost.append(f'{url}: {e}')
            continue
        with open(path + '.tmp', 'wb') as f:
            f.write(body)
        os.replace(path + '.tmp', path)
        got += 1
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(OUT + '.tmp', OUT)
    print(f'картинок в данных {len(need)}, скачано {got}, не скачалось {len(lost)}; записано {OUT}')
    for line in lost[:5]:
        print('  ' + line)
    return 1 if lost else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
