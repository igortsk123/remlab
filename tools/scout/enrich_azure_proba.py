#!/usr/bin/env python3
"""ПРОБА канала Azure для обогащения (Z1646). НЕ ЗАПУСКАТЬ без слова директора: это платные вызовы Azure (10 товаров ≈ несколько центов) и чтение базы.

10 УЖЕ обогащённых товаров (model_name gpt-5.6-luna, статус current; выбор детерминированный — по хэшу ключа) → тот же запрос, что в боевом `enrich.body_for`, через канал Azure → таблица tsv.
В БАЗУ НИЧЕГО НЕ ПИШЕТ (ни payload, ни версии): только читает прежние ответы и пишет файл `--out`. Расход пишется в журнал openai-spend.jsonl отдельным каналом `azure`.

Сверка с прежними ответами по полям: роль (`role`), функция (`functional_subtype`), стиль (`styles` — вся таблица пригодности и `style_strength`), масса (`visual_mass`).
Колонки: ключ, название, по каждому полю «было / стало / совпало», токены вход/выход, цена по тарифу Azure (пусто — тариф в rules/enrich-azure.json не внесён).
Последние строки с «#» — итог: совпадения по полям, токены, расход.

Условия запуска: ключи в env_keys (AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY), развёртывание `gpt-5.6-luna` существует, потолок дня Azure в правилах > 0 (иначе `openai_budget.allow` откажет).
Рубильник `vklyucheno` пробе не нужен (проба — осознанный запуск директора) и им не меняется.

  ~/venvs/scout/bin/python enrich_azure_proba.py --run [--n 10] [--out azure-proba.tsv]      # без --run ничего не делает
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

POLYA = ('role', 'functional_subtype', 'visual_mass')      # сравниваются «как есть»
STIL = ('styles', 'style_strength')                        # стиль: вся таблица пригодности + характер


def sravnit(old: dict, new: dict) -> dict:
    """{поле: (было, стало, совпало)} для role / functional_subtype / visual_mass / стиля. Стиль: «было» и «стало» — компактная строка, совпало — вся таблица и характер одинаковы."""
    out = {f: (old.get(f), new.get(f), old.get(f) == new.get(f)) for f in POLYA}
    so, sn = old.get('styles') or {}, new.get('styles') or {}
    raznye = sorted(k for k in set(so) | set(sn) if so.get(k) != sn.get(k))
    out['style'] = (_stil(old), _stil(new), not raznye and old.get('style_strength') == new.get('style_strength'))
    out['style_raznyh'] = len(raznye)
    return out


def _stil(m: dict) -> str:
    s = m.get('styles') or {}
    top = sorted(s.items(), key=lambda kv: (-_ball(kv[1]), kv[0]))[:2]
    return ','.join(f'{k}:{v}' for k, v in top) + f'|{m.get("style_strength")}'


def _ball(v) -> int:
    return {'высокая': 3, 'средняя': 2, 'низкая': 1}.get(str(v), 0)


def shapka() -> str:
    cols = ['key', 'name']
    for f in ('role', 'functional_subtype', 'style', 'visual_mass'):
        cols += [f + '_bylo', f + '_stalo', f + '_sovpalo']
    return '\t'.join(cols + ['styles_raznyh', 'tokens_in', 'tokens_out', 'cena_usd'])


def stroka(key: str, name: str, s: dict, usage: dict, cena: float | None) -> str:
    c = [key, str(name)[:60].replace('\t', ' ')]
    for f in ('role', 'functional_subtype', 'style', 'visual_mass'):
        b, n, eq = s[f]
        c += [str(b), str(n), '1' if eq else '0']
    u = usage or {}
    c += [str(s['style_raznyh']), str(int(u.get('prompt_tokens') or 0)), str(int(u.get('completion_tokens') or 0)), '' if cena is None else f'{cena:.6f}']
    return '\t'.join(c)


def itog(rows: list[dict]) -> list[str]:
    n = len(rows)
    out = [f'# товаров: {n}']
    for f in ('role', 'functional_subtype', 'style', 'visual_mass'):
        out.append(f'# совпало {f}: {sum(1 for r in rows if r["s"][f][2])} из {n}')
    tin = sum(int((r['usage'] or {}).get('prompt_tokens') or 0) for r in rows)
    tout = sum(int((r['usage'] or {}).get('completion_tokens') or 0) for r in rows)
    ceny = [r['cena'] for r in rows]
    rashod = 'тариф Azure не внесён в rules/enrich-azure.json — цена не посчитана' if any(c is None for c in ceny) else f'${sum(ceny):.4f}'
    out.append(f'# токены: вход {tin}, выход {tout}; расход по тарифу Azure: {rashod}')
    return out


def proba(items: list[dict], starye: dict, chat, cena_fn, path: str) -> list[dict]:
    """Ядро пробы (без базы и без сети — их подаёт вызывающий): items — товары для промпта, starye — {«mid:eid»: прежний model-ответ}, chat(messages, **extra) → ответ API (с usage),
    cena_fn(usage) → цена | None. Пишет tsv в path, возвращает строки сверки. Сбой ВЫЗОВА — исключение наружу (проба останавливается, молча не пропускаем)."""
    import enrich as E
    rows = []
    for it in items:
        key = f'{it["mid"]}:{it["eid"]}'
        body = E.body_for(it, E.MODEL, False)
        r = chat(body['messages'], **{k: v for k, v in body.items() if k not in ('model', 'messages')})
        msg = r['choices'][0]['message']
        new = json.loads(msg['content']) if not msg.get('refusal') else {}
        rows.append(dict(key=key, name=it.get('name'), s=sravnit(starye[key], new), usage=r.get('usage'), cena=cena_fn(r.get('usage'))))
    with open(path, 'w', encoding='utf-8') as f:
        f.write(shapka() + '\n')
        for r in rows:
            f.write(stroka(r['key'], r['name'], r['s'], r['usage'], r['cena']) + '\n')
        f.write('\n'.join(itog(rows)) + '\n')
    return rows


def vybrat(n: int):
    """Из базы (только чтение): n обогащённых luna товаров — детерминированно по хэшу ключа → ({«mid:eid»: model-ответ}, товары для промпта из пула)."""
    import enrich as E
    from rules0 import pool
    out = E.sql(f"""select shop_mid, external_id, payload->'model' from product_enrichment
                     where payload is not null and model_name='{E.MODEL}' and enrichment_status='current'
                     order by md5(shop_mid::text || ':' || external_id) limit {int(n)}""")
    starye = {}
    for line in out.strip().split('\n'):
        f = line.split('\x1f')
        if len(f) >= 3 and f[2]:
            starye[f'{f[0]}:{f[1]}'] = json.loads(f[2])
    items = [it for it in pool() if f'{it["mid"]}:{it["eid"]}' in starye]
    return starye, items


def main(argv: list[str]) -> int:
    if '--run' not in argv:
        print(__doc__)
        return 2
    n = int(argv[argv.index('--n') + 1]) if '--n' in argv else 10
    out = argv[argv.index('--out') + 1] if '--out' in argv else 'azure-proba.tsv'
    import azure_channel as AZ
    import openai_budget as OB
    if not OB.allow(AZ.MODEL, n, note='enrich proba-azure', channel='azure'):
        return 3
    starye, items = vybrat(n)
    if len(items) < len(starye):
        print(f'ВНИМАНИЕ: в пуле найдено {len(items)} из {len(starye)} выбранных товаров')

    def chat(messages, **extra):
        r = AZ.chat(messages, **extra)
        OB.log_spend(AZ.MODEL, r.get('usage'), 1, 'proba-azure', channel='azure')
        return r

    rows = proba(items, starye, chat, AZ.cena, out)
    print('\n'.join(itog(rows)))
    print(f'таблица: {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
