#!/usr/bin/env python3
"""Z195 п.4: слово типа из «Тип/Вид» магазина для товаров «только по категории» — ПРЕДЛОЖЕНИЕ, только чтение.

«Только по категории» (Z195, z195_klassifikaciya.verdict) — в названии нет слова типа, а в «Тип/Вид/Тип товара» магазина
оно либо отсутствует, либо не из списка семей. Здесь для таких товаров, где у магазина слово типа ЕСТЬ, говорим, что оно значит
для роли, которую дала категория:
  подтверждает         — слово магазина называет тот же товар, что и роль (Цветы → растение, Очаг → камин);
  другая_вещь          — слово магазина называет ДРУГУЮ вещь или деталь (Абажур у «лампы», Колёса у «кашпо», Ширма у «стеллажа»);
                         человеку: роль, вероятно, неверна;
  признак              — слово не тип, а признак или родовое («Декор», «напольная», «прямой»): типа не даёт;
  не_из_таблицы        — слово есть, таблица его не знает: человеку (таблицу дополняет человек).
Ничего не пишет ни в БД, ни в каталог, сети нет. Роль меняет только решение человека (правило «бракует только человек»).
Нет слова типа у магазина (hoff, mdm-complect и др. не отдают «Тип») — предлагать нечего: такие считаются отдельно.

  python3 tools/scout/z195_tip_magazina.py --csv products-tip.csv --out DIR      # products-tip.csv — выгрузка Z195
  python3 tools/scout/z195_tip_magazina.py --selftest
"""
import argparse
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import z195_klassifikaciya as Z  # noqa: E402

# основы слов магазина (нижний регистр, «е» вместо «ё»), которые подтверждают роль. Дополняет человек: неизвестное → «не_из_таблицы».
PODTV = {
    'растение': ('цвет', 'дерев', 'лиан', 'ветв', 'сухоцвет', 'композиц', 'гирлянд', 'раст', 'куст', 'трав'),
    'камин': ('очаг', 'электрокамин', 'обрамлен', 'портал', 'камин'),
    'ваза': ('ваз', 'кувшин', 'бутыл'),
    'плед': ('плед', 'накидк', 'покрыв'),
    'шторы': ('штор', 'вуал', 'тюл', 'занавес'),
    'статуэтка': ('статуэт', 'фигур', 'подсвечник', 'лошад', 'овощ', 'фрукт', 'коралл', 'банан', 'тыкв', 'краб', 'осьминог', 'лев',
                  'поросят', 'сфер', 'скульптур'),
    'шкаф': ('шкаф',),
    'гардеробная система': ('гардеробн',),
    'стеллаж': ('стеллаж', 'этажерк'),
    'обувница': ('обувниц',),
    'диван': ('диван', 'софа'),
    'лампа': ('лампа', 'светильник', 'ночник'),
    'торшер': ('торшер',),
    'люстра': ('люстр',),
    'кашпо': ('кашпо', 'горшок', 'плошк'),
    'подушка': ('подушк',),
    'ковёр': ('ковер', 'ковр', 'дорожк'),
    'картина': ('картин', 'постер', 'панно'),
}
# слово магазина называет другую вещь или деталь — человеку проверить роль
DRUGAYA = ('абажур', 'мачт', 'колес', 'колёс', 'крепеж', 'кронштейн', 'ширм', 'держател', 'пресс', 'календар', 'конфетниц', 'копилк',
           'комфортер', 'набор', 'запчаст', 'фурнитур', 'ножк', 'подставк')
# не тип, а признак/родовое слово
PRIZNAK = ('декор', 'напольн', 'настенн', 'настольн', 'подвесн', 'прям', 'угловой', 'угловая', 'искусственн')

ORDER = ('другая_вещь', 'другая_роль', 'подтверждает', 'не_из_таблицы', 'признак')
RESHENIE = {
    'подтверждает': 'тип подтверждён словом магазина — роль не менять',
    'другая_вещь': 'проверить человеком: слово магазина называет другую вещь или деталь',
    'другая_роль': 'проверить человеком: слово магазина называет другую роль каталога (см. предложенная роль)',
    'не_из_таблицы': 'проверить человеком: слово магазина таблице не известно',
    'признак': 'слово магазина не тип (признак/родовое) — типа не даёт',
}


def _n(s):
    return Z.norm(s)


def _has(w, stems):
    """Основа с начала слова (не из середины: «Квазимодо» — не «ваза»)."""
    return any(re.search(r'(?<![а-я])' + re.escape(s), w) for s in stems)


def tip_tokens(params_tip):
    """Уникальные значения «Тип/Вид/…» магазина, по порядку, без повторов (у tvoydom значения дублируются)."""
    try:
        d = json.loads(params_tip or '{}')
    except ValueError:
        return []
    out, seen = [], set()
    for k, v in d.items():
        if _n(k) not in Z.TIP_KEYS:
            continue
        for part in str(v).split('|'):
            p = part.strip()
            if p and _n(p) not in seen:
                seen.add(_n(p))
                out.append(p)
    return out


def inaya_rol(role, word):
    """Другая роль нашего каталога, чьё слово называет магазин (Гардеробная при роли «шкаф» → «гардеробная система»); нет — ''."""
    w = _n(word)
    for r, stems in PODTV.items():
        if r != role and _has(w, stems):
            return r
    return ''


def klass_slova(role, word):
    w = _n(word)
    if _has(w, DRUGAYA):
        return 'другая_вещь'
    if _has(w, PODTV.get(role, ())):
        return 'подтверждает'
    if inaya_rol(role, word):
        return 'другая_роль'
    if _has(w, PRIZNAK):
        return 'признак'
    return 'не_из_таблицы'


def predlozhenie(role, params_tip):
    """→ None (у магазина слова типа нет) или (решение, слово, все_слова, предложенная_роль). Решение — по худшему слову:
    другая_вещь/другая_роль важнее всего; потом «подтверждает» (одно подтверждающее слово при признаках достаточно);
    потом не_из_таблицы; потом признак. Роль предлагается только при «другая_роль»; меняет роль человек."""
    toks = tip_tokens(params_tip)
    if not toks:
        return None
    by = [(klass_slova(role, t), t) for t in toks]
    for kl in ORDER:
        for k, t in by:
            if k == kl:
                return kl, t, ' | '.join(toks), (inaya_rol(role, t) if kl == 'другая_роль' else '')
    return None


def main_report(csv_path, out):
    os.makedirs(out, exist_ok=True)
    rows = Z.read_csv(csv_path)
    act = [r for r in rows if r['in_stock'] == 't' and r['status'] != 'archived']
    only = [r for r in act if Z.verdict(r['cat_role'], r['name'], r['params_tip'])[0] == 'только_категория']
    res, bez = [], collections.Counter()
    for r in only:
        p = predlozhenie(r['cat_role'], r['params_tip'])
        if p is None:
            bez[r['shop']] += 1
        else:
            res.append((r, p))
    res.sort(key=lambda x: (ORDER.index(x[1][0]), x[0]['shop'], x[0]['cat_role'], x[1][1]))
    Z.write_tsv(os.path.join(out, 'p4-predlozhenie.tsv'),
                ['sku', 'магазин', 'роль по категории', 'решение', 'слово магазина', 'предложенная роль', 'все слова магазина', 'название'],
                [(r['shop_mid'] + ':' + r['external_id'], r['shop'], r['cat_role'], RESHENIE[p[0]], p[1], p[3], p[2], r['name'][:90])
                 for r, p in res])
    sv = {'активных_в_наличии': len(act), 'только_категория': len(only), 'у_магазина_есть_слово_типа': len(res),
          'у_магазина_слова_типа_нет': sum(bez.values()), 'нет_слова_по_магазинам': dict(bez.most_common()),
          'по_решению': dict(collections.Counter(p[0] for _, p in res)),
          'по_решению_и_магазину': {k: dict(v) for k, v in
                                    ((kl, collections.Counter(r['shop'] for r, p in res if p[0] == kl)) for kl in ORDER) if v}}
    with open(os.path.join(out, 'p4-svodka.json'), 'w', encoding='utf-8') as f:
        json.dump(sv, f, ensure_ascii=False, indent=1, sort_keys=True)
    print(json.dumps(sv, ensure_ascii=False, indent=1, sort_keys=True))
    return 0


def selftest():
    bad = 0

    def chk(label, got, want):
        nonlocal bad
        if got != want:
            bad += 1
            print('ОШИБКА', label, got, want)
    t = json.dumps
    chk('цветы=растение', predlozhenie('растение', t({'Тип': 'Цветы'}))[0], 'подтверждает')
    chk('абажур у лампы', predlozhenie('лампа', t({'Тип товара': 'Абажур'}))[0], 'другая_вещь')
    chk('ширма у стеллажа', predlozhenie('стеллаж', t({'Вид': 'Ширма'}))[0], 'другая_вещь')
    chk('декор = признак', predlozhenie('статуэтка', t({'Тип': 'Декор'}))[0], 'признак')
    chk('нет слова', predlozhenie('диван', t({'Назначение': 'Для дома'})), None)
    chk('пусто', predlozhenie('диван', ''), None)
    chk('битый json', predlozhenie('диван', '{'), None)
    chk('неизвестное', predlozhenie('диван', t({'Тип': 'Квазимодо'}))[0], 'не_из_таблицы')
    chk('дубли tvoydom', tip_tokens(t({'Тип': 'Декор | Декор', 'Вид': 'Декор'})), ['Декор'])
    chk('худшее слово', predlozhenie('статуэтка', t({'Тип': 'Овощи | Декор | Копилка'}))[0], 'другая_вещь')
    chk('подтверждает при признаке', predlozhenie('статуэтка', t({'Тип': 'Лошадь | Декор'}))[:2], ('подтверждает', 'Лошадь'))
    chk('гардеробная при шкафе → другая роль', predlozhenie('шкаф', t({'Тип': 'гардеробная'}))[0::3], ('другая_роль', 'гардеробная система'))
    chk('напольная у обувницы = признак', predlozhenie('обувница', t({'Тип': 'напольная'}))[0], 'признак')
    print('z195_tip_magazina selftest:', 'OK' if not bad else f'{bad} ошибок')
    return 1 if bad else 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--csv')
    ap.add_argument('--out')
    ap.add_argument('--selftest', action='store_true')
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if not (a.csv and a.out):
        ap.error('нужны --csv и --out')
    sys.exit(main_report(a.csv, a.out))
