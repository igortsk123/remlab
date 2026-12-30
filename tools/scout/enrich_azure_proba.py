#!/usr/bin/env python3
"""ПРОБА канала Azure для обогащения (Z1646, правки Z1661, Z1667). НЕ ЗАПУСКАТЬ без слова директора: это платные вызовы Azure (10 товаров = 10 вызовов, ≈ 3 цента; режим `--para` — 20) и чтение базы.

РЕЖИМЫ (Z1667, находка Z1665: боевой путь Azure делает ОДИН вызов на товар — `enrich.run_sync` → `ask` → `ask_azure(vision=True)`: текст и фото в одном запросе, в журнале «ask+vision»; пара «текст + фото» и слияние
`slit` — только пакетный режим, где Azure не подключён):
  • по умолчанию и `--odin-vyzov` — ОДИН вызов на товар через `enrich.ask_azure(…, vision=True)` (та же функция, что в боевом `run_sync`, не копия логики); ответ — целый, без слияния; бюджет `allow(1 × n)`, расход n вызовов;
    учёт расхода ведёт сама `ask_azure` (канал azure, «ask+vision»). `enrich.ask` не годится: при выключенном рубильнике `vklyucheno` он ушёл бы на шлюз/OpenAI, а проба только Azure;
  • `--para` — прежний режим Z1661: ДВА вызова (текст, затем фото) и слияние `enrich.slit`; `allow(2 × n)`. Оба флага сразу — отказ.

ПАРНЫЙ РЕЖИМ (`--para`) ИДЁТ ПУТЁМ `enrich.py --vision` пакетного вида: на товар ДВА вызова — ТЕКСТ (`body_for(vision=False)`: роль, функция) и ФОТО (`body_for(vision=True)`: стиль, масса, цвет и др. по `VISION_FIELDS`) —
и слияние ровно как при записи (`enrich.slit`, то же место, что в `save`). Сверяется слитый ответ с прежним ответом модели (`payload->'model'`, он тоже слитый). Один текстовый вызов против слитого
ответа сравнивать нельзя: стиль и массу из фото он не воспроизведёт при любой модели (находка Z1660).

СВЕРКА ПО ПОЛЯМ (порог «модель та же» — не меньше 8 из 10, т.е. 80 % обработанных, по КАЖДОМУ полю):
  • role, functional_subtype — точное совпадение;
  • style — НАБОР стилей высшей пригодности («высокая»; нет таких — высший из имеющихся): совпало, если общих не меньше половины большего набора; `style_strength` — отдельный столбец, в порог не входит;
  • visual_mass — три слова «лёгкая < средняя < тяжёлая», проценты неприменимы: совпало, если то же или соседняя ступень (аналог допуска ±30 %).
Колонки: ключ, название, по каждому полю «было / стало / совпало», стиль-характер, число различающихся стилей, токены вход/выход (оба вызова), цена по тарифу Azure (пусто — тариф не внесён).
Последние строки с «#» — итог: совпадения по полям, вердикт, пропуски с причинами, токены и расход.

КАКИЕ ТОВАРЫ. `--keys файл` — список ключей «магазин:товар» по строке (комментарии «#» и пустые строки можно); без него — 10 по хэшу ключа (прежний выбор; он набирал мёртвые фото — для настоящей пробы нужен `--keys`).
ПЕРЕД ВЫЗОВОМ — проверка, что фото живое (запрос первых 1024 байт: 200/206, `image/*`, тело не пустое) и что оно легло в запрос; мёртвое → строка-пропуск с причиной, вызовов нет, расход не растёт.

В БАЗУ НИЧЕГО НЕ ПИШЕТ (ни payload, ни версии): только читает прежние ответы и пишет файл `--out`. Расход пишется в журнал openai-spend.jsonl отдельным каналом `azure` (по записи на вызов).
Потолок: `openai_budget.allow` считает 1 вызов на товар (`--para` — 2) по типовому запросу из rules/enrich-azure.json (вход 11 300 / выход 500 токенов — по журналу); потолок дня 0 → отказ ДО базы и ДО вызовов.

Условия запуска: ключи в env_keys (AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY), развёртывание `gpt-5.6-luna` существует, потолок дня Azure в правилах > 0. Рубильник `vklyucheno` пробе не нужен и им не меняется.

  ~/venvs/scout/bin/python enrich_azure_proba.py --run --keys keys.txt [--out azure-proba.tsv] [--odin-vyzov | --para]      # без --run ничего не делает; без --keys — --n 10 по хэшу
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

POLYA = ('role', 'functional_subtype', 'style', 'visual_mass')
MASSA = ('лёгкая', 'средняя', 'тяжёлая')
DOLYA_POROGA = 0.8      # «модель та же»: ≥ 8 из 10 по каждому полю
KLYUCH = re.compile(r'^\d{1,9}:[\w.\-]{1,64}$')


def _ball(v) -> int:
    return {'высокая': 3, 'средняя': 2, 'низкая': 1}.get(str(v), 0)


def nabor_stilej(m: dict) -> frozenset:
    """Набор стилей высшей пригодности товара (по таблице `styles`); пусто — нет таблицы/все нулевые."""
    s = {k: _ball(v) for k, v in (m.get('styles') or {}).items()}
    top = max(s.values(), default=0)
    return frozenset(k for k, v in s.items() if v == top and top > 0)


def _stil(m: dict) -> str:
    return ','.join(sorted(nabor_stilej(m))) + f'|{m.get("style_strength")}'


def _massa_ok(a, b) -> bool:
    if a == b:
        return True
    return a in MASSA and b in MASSA and abs(MASSA.index(a) - MASSA.index(b)) == 1


def _stil_ok(a: frozenset, b: frozenset) -> bool:
    if not a and not b:
        return True
    return bool(a and b) and len(a & b) * 2 >= max(len(a), len(b))


def sravnit(old: dict, new: dict) -> dict:
    """{поле: (было, стало, совпало)} для role / functional_subtype / style / visual_mass (допуски — в шапке файла) + style_strength (совпало, вне порога) + style_raznyh (стилей с разной пригодностью)."""
    out = {f: (old.get(f), new.get(f), old.get(f) == new.get(f)) for f in ('role', 'functional_subtype')}
    out['visual_mass'] = (old.get('visual_mass'), new.get('visual_mass'), _massa_ok(old.get('visual_mass'), new.get('visual_mass')))
    out['style'] = (_stil(old), _stil(new), _stil_ok(nabor_stilej(old), nabor_stilej(new)))
    so, sn = old.get('styles') or {}, new.get('styles') or {}
    out['style_raznyh'] = len([k for k in set(so) | set(sn) if so.get(k) != sn.get(k)])
    out['style_strength'] = old.get('style_strength') == new.get('style_strength')
    return out


def shapka() -> str:
    cols = ['key', 'name']
    for f in POLYA:
        cols += [f + '_bylo', f + '_stalo', f + '_sovpalo']
    return '\t'.join(cols + ['style_strength_sovpalo', 'styles_raznyh', 'tokens_in', 'tokens_out', 'cena_usd'])


def stroka(r: dict) -> str:
    c = [r['key'], str(r['name'])[:60].replace('\t', ' ')]
    if r.get('propusk'):
        return '\t'.join(c + ['ПРОПУСК: ' + r['propusk'].replace('\t', ' ')])
    s = r['s']
    for f in POLYA:
        b, n, eq = s[f]
        c += [str(b), str(n), '1' if eq else '0']
    u = r['usage'] or {}
    c += ['1' if s['style_strength'] else '0', str(s['style_raznyh']), str(int(u.get('prompt_tokens') or 0)), str(int(u.get('completion_tokens') or 0)),
          '' if r['cena'] is None else f'{r["cena"]:.6f}']
    return '\t'.join(c)


def itog(rows: list[dict], rezhim: str | None = None) -> list[str]:
    ok = [r for r in rows if not r.get('propusk')]
    pr = [r for r in rows if r.get('propusk')]
    n = len(ok)
    need = math.ceil(DOLYA_POROGA * n)
    out = [f'# товаров обработано: {n}, вызовов: {sum(r.get("vyzovov", 2) for r in ok)}, пропущено: {len(pr)}']
    if rezhim:
        out.insert(0, '# режим: ' + {'odin': 'ОДИН вызов на товар (как боевой run_sync / ask_azure, vision)', 'para': 'ПАРА вызовов на товар (текст + фото, слияние slit)'}[rezhim])
    chet = {}
    for f in POLYA:
        chet[f] = sum(1 for r in ok if r['s'][f][2])
        out.append(f'# совпало {f}: {chet[f]} из {n}')
    out.append(f'# совпало style_strength (вне порога): {sum(1 for r in ok if r["s"]["style_strength"])} из {n}')
    if n:
        te = all(chet[f] >= need for f in POLYA)
        out.append(f'# порог «модель та же»: не меньше {need} из {n} по КАЖДОМУ полю — ' + ('ВЫПОЛНЕН' if te else 'НЕ выполнен') + (' (товаров меньше 10 — вывод слабый)' if n < 10 else ''))
    else:
        out.append('# порог не посчитан: ни одного товара не обработано')
    for r in pr:
        out.append(f'# пропуск {r["key"]}: {r["propusk"]}')
    tin = sum(int((r['usage'] or {}).get('prompt_tokens') or 0) for r in ok)
    tout = sum(int((r['usage'] or {}).get('completion_tokens') or 0) for r in ok)
    rashod = 'тариф Azure не внесён в rules/enrich-azure.json — цена не посчитана' if any(r['cena'] is None for r in ok) else f'${sum(r["cena"] for r in ok):.4f}'
    out.append(f'# токены: вход {tin}, выход {tout}; расход по тарифу Azure: {rashod}')
    return out



def foto_zhivoe(url: str, urlopen=None, timeout: int = 20) -> tuple[bool, str]:
    """Фото живое: первые 1024 байта отдаются (200/206), тип `image/*`, тело не пустое. → (да/нет, причина). Платного вызова нет — обычный GET магазина."""
    if not url:
        return False, 'нет адреса фото'
    u = 'https:' + url if url.startswith('//') else url      # как боевой путь (golden_label._image_b64): фиды дают адрес без схемы («//imgng.gdeslon.ru/…») — Z1664, первый запуск упал на нём до вызовов
    try:
        req = urllib.request.Request(u, headers={'Range': 'bytes=0-1023', 'User-Agent': 'remlab-proba'})
        with (urlopen or urllib.request.urlopen)(req, timeout=timeout) as r:
            kod = getattr(r, 'status', None) or r.getcode()
            tip = (r.headers.get('Content-Type') or '').lower()
            telo = r.read(1024)
    except urllib.error.HTTPError as e:
        return False, f'фото не открывается: HTTP {e.code}'
    except Exception as e:  # noqa: BLE001 — нет сети/таймаут/мусорный адрес: товар пропускаем, проба идёт
        return False, f'фото не открывается: {type(e).__name__}'
    if kod not in (200, 206):
        return False, f'фото не открывается: HTTP {kod}'
    if not tip.startswith('image/'):
        return False, f'по адресу не картинка ({tip or "тип не указан"})'
    if not telo:
        return False, 'пустое тело фото'
    return True, ''


def _otvet(r: dict) -> dict:
    msg = r['choices'][0]['message']
    return json.loads(msg['content']) if not msg.get('refusal') else {}


def _summa(a: dict | None, b: dict | None) -> dict:
    return {k: int((a or {}).get(k) or 0) + int((b or {}).get(k) or 0) for k in ('prompt_tokens', 'completion_tokens')}


def _ask_boevoj(it: dict, body: dict, usage_out: list):
    """Один вызов боевой функцией `enrich.ask_azure` (vision, готовое тело; usage — наружу; расход в журнал пишет она сама)."""
    import enrich as E
    return E.ask_azure(it, E.MODEL, True, usage_out=usage_out, body=body)


def proba(items: list[dict], starye: dict, chat, cena_fn, path: str, zhivoe=None, propuski: list | None = None, rezhim: str = 'odin', ask=None) -> list[dict]:
    """Ядро пробы (без базы и без сети — их подаёт вызывающий): items — товары для промпта, starye — {«mid:eid»: прежний (слитый) model-ответ}, chat(messages, **extra) → ответ API (с usage; нужен только
    режиму 'para'), cena_fn(usage) → цена | None, zhivoe(url) → (да/нет, причина) | None (не проверять), propuski — [(ключ, причина)] товаров, отброшенных ещё до пробы (нет в базе/пуле).
    rezhim 'odin' (по умолчанию, как боевой run_sync): на товар ОДИН вызов `ask(it, body, usage_out)` (по умолчанию — `enrich.ask_azure(vision=True)`), ответ целый, без слияния; None (отказ модели, не JSON,
    сбой карточки) — строка-пропуск. rezhim 'para': ДВА вызова (текст, затем фото) через chat и слияние `enrich.slit`, как в `save`. Мёртвое фото или фото, не легшее в запрос, — строка-пропуск, вызовов нет.
    Сбой ВЫЗОВА целиком (AzureFatal) — исключение наружу (проба останавливается, молча не пропускаем). Пишет tsv в path, возвращает строки (включая пропуски)."""
    import enrich as E
    if rezhim not in ('odin', 'para'):
        raise ValueError(f'режим пробы «{rezhim}» не odin/para')
    ask = ask or _ask_boevoj
    rows = [dict(key=k, name='', propusk=why) for k, why in (propuski or [])]
    for it in items:
        key = f'{it["mid"]}:{it["eid"]}'
        if zhivoe is not None:
            ok, why = zhivoe(it.get('img'))
            if not ok:
                rows.append(dict(key=key, name=it.get('name'), propusk=why))
                continue
        bv = E.body_for(it, E.MODEL, True)
        if not isinstance(bv['messages'][-1]['content'], list):      # фото не легло в запрос (не скачалось) — «вызов по фото» без фото боевой путь не делает
            rows.append(dict(key=key, name=it.get('name'), propusk='фото не легло в запрос (не скачалось)'))
            continue
        if rezhim == 'odin':
            usage_out: list = []
            new = ask(it, bv, usage_out)      # тело — то самое, что проверено выше: шлём ровно его
            if not new:
                rows.append(dict(key=key, name=it.get('name'), propusk='Azure не дал ответа по карточке (отказ модели, не JSON или сбой после повторов — см. stderr)'))
                continue
            usage = usage_out[0] if usage_out else None
            rows.append(dict(key=key, name=it.get('name'), s=sravnit(starye[key], new), usage=usage, cena=cena_fn(usage) if usage else None, vyzovov=1))
            continue
        bt = E.body_for(it, E.MODEL, False)
        extra = lambda b: {k: v for k, v in b.items() if k not in ('model', 'messages')}      # noqa: E731
        rt = chat(bt['messages'], **extra(bt))
        rv = chat(bv['messages'], **extra(bv))
        new = E.slit(_otvet(rt), _otvet(rv))
        usage = _summa(rt.get('usage'), rv.get('usage'))
        ceny = [cena_fn(rt.get('usage')), cena_fn(rv.get('usage'))]
        rows.append(dict(key=key, name=it.get('name'), s=sravnit(starye[key], new), usage=usage, cena=None if None in ceny else sum(ceny), vyzovov=2))
    with open(path, 'w', encoding='utf-8') as f:
        f.write(shapka() + '\n')
        for r in rows:
            f.write(stroka(r) + '\n')
        f.write('\n'.join(itog(rows, rezhim)) + '\n')
    return rows


def chitat_klyuchi(path: str) -> list[str]:
    """Файл ключей «магазин:товар» по строке (пустые и «#» пропускаются). Строка не по формату — ValueError (в запрос к базе идут только проверенные ключи)."""
    out = []
    for ln in open(path, encoding='utf-8'):
        k = ln.split('#', 1)[0].strip()
        if not k:
            continue
        if not KLYUCH.match(k):
            raise ValueError(f'ключ «{k[:40]}» не вида магазин:товар')
        if k not in out:
            out.append(k)
    return out


def vybrat(n: int, keys: list[str] | None = None):
    """Из базы (только чтение): обогащённые luna товары — по списку keys (в его порядке) или n штук по хэшу ключа. → ({«mid:eid»: model-ответ}, товары для промпта из пула, [(ключ, причина)] отброшенных)."""
    import enrich as E
    from rules0 import pool
    if keys:
        for k in keys:
            if not KLYUCH.match(k):
                raise ValueError(f'ключ «{k[:40]}» не вида магазин:товар')
        pary = ','.join("({},'{}')".format(*k.split(':', 1)) for k in keys)
        zapros = f"""select shop_mid, external_id, payload->'model' from product_enrichment
                     where payload is not null and model_name='{E.MODEL}' and enrichment_status='current' and (shop_mid, external_id) in ({pary})"""
    else:
        zapros = f"""select shop_mid, external_id, payload->'model' from product_enrichment
                     where payload is not null and model_name='{E.MODEL}' and enrichment_status='current'
                     order by md5(shop_mid::text || ':' || external_id) limit {int(n)}"""
    starye = {}
    for line in E.sql(zapros).strip().split('\n'):
        f = line.split('\x1f')
        if len(f) >= 3 and f[2]:
            starye[f'{f[0]}:{f[1]}'] = json.loads(f[2])
    po_klyuchu = {f'{it["mid"]}:{it["eid"]}': it for it in pool() if f'{it["mid"]}:{it["eid"]}' in starye}
    propuski = []
    for k in (keys or []):
        if k not in starye:
            propuski.append((k, 'нет прежнего ответа luna (current) в базе'))
        elif k not in po_klyuchu:
            propuski.append((k, 'нет в пуле (не в наличии/снят/не в категориях)'))
    porjadok = keys or list(starye)
    return starye, [po_klyuchu[k] for k in porjadok if k in po_klyuchu], propuski


def main(argv: list[str]) -> int:
    if '--run' not in argv:
        print(__doc__)
        return 2
    if '--para' in argv and '--odin-vyzov' in argv:
        print('--para и --odin-vyzov вместе нельзя: выберите один режим (по умолчанию — один вызов)')
        return 2
    rezhim = 'para' if '--para' in argv else 'odin'
    n = int(argv[argv.index('--n') + 1]) if '--n' in argv else 10
    out = argv[argv.index('--out') + 1] if '--out' in argv else 'azure-proba.tsv'
    keys = chitat_klyuchi(argv[argv.index('--keys') + 1]) if '--keys' in argv else None
    if keys is not None:
        if not keys:
            print('в файле --keys нет ни одного ключа')
            return 2
        n = len(keys)
    import azure_channel as AZ
    import openai_budget as OB
    if not OB.allow(AZ.MODEL, (2 if rezhim == 'para' else 1) * n, note='enrich proba-azure', channel='azure'):      # один вызов на товар (как боевой путь) или пара «текст + фото»
        return 3
    starye, items, propuski = vybrat(n, keys)
    for k, why in propuski:
        print(f'ПРОПУСК {k}: {why}')

    def chat(messages, **extra):
        r = AZ.chat(messages, **extra)
        OB.log_spend(AZ.MODEL, r.get('usage'), 1, 'proba-azure', channel='azure')
        return r

    rows = proba(items, starye, chat, AZ.cena, out, zhivoe=foto_zhivoe, propuski=propuski, rezhim=rezhim)
    print('\n'.join(itog(rows, rezhim)))
    print(f'таблица: {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
