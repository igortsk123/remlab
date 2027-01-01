#!/usr/bin/env python3
"""tkan_22.py — Z4292: этап 3 «Ткань» — таблица товаров с обивкой (`tkan-22.tsv`), ОДИН источник для исполнителя ткани (Z3987).

По каждому товару, у которого КАРТОЧКА называет обивку:
  материал обивки — из карточки (характеристики обивки → название → описание; ADR-0587 — не по фото), дословная цитата и поле;
  тип ткани (рогожа, букле, велюр, шенилл, экокожа, мех, лён, флок, вельвет, кожа…);
  плитка библиотеки тканей (biblioteka_materialov_v2.vybrat: только образец GODEN нужного класса) — есть / нет, id и размер повтора плитки (см);
  масштаб плетения — сколько повторов плитки укладывается на реальном размере обивки (см: габариты карточки, иначе каталога — источник в колонке razmer_istochnik; plaus = оценка каталога) — по обеим большим сторонам; граница 2…400 по большей стороне, иначе UNKNOWN.
Нет плитки нужного типа — строка «плитки нет» + причина (статусы образцов этого класса в библиотеке) и общий список «чего нет в библиотеке» (`--nehvataet`).
UNKNOWN — только с причиной (колонка `prichina`). Ничего не выдумывается: нет карточки, нет слова о типе, нет габаритов — так и пишем.
Только ЧТЕНИЕ: карточки, паспорт библиотеки. Платного нет.

Запуск: python3 -I -B tools/assets/p67_tkan/tkan_22.py --kartochki <kartochki-67.json> [--kartochki <ещё json>] --manifest <manifest-67.json>
        --biblioteka <passport-biblioteki-materialov-v3-kadry.json> --out tools/assets/p67_tkan/tkan-22.tsv
Номеров товаров в коде нет (номер берётся из манифеста)."""
import argparse
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))   # tools/assets: biblioteka_materialov_v2

import biblioteka_materialov_v2 as BM  # noqa: E402

GRANICA_MIN, GRANICA_MAX = 2.0, 400.0   # повторов плитки на стороне: границы (как в Z4293): вне — UNKNOWN

# тип по слову в тексте карточки (порядок = приоритет при нескольких словах в ОДНОМ поле — берём самое конкретное)
TIPY = (
    ('букле', r'букл[еэ]'),
    ('шенилл', r'шенилл'),
    ('велюр', r'велюр|велур|микровелюр'),
    ('вельвет', r'вельвет|бархат'),
    ('рогожа', r'рогожк|рогожа|рогожн'),
    ('экокожа', r'экокож|эко-кож|искусственн\w* кож|кожзам|кожзаменител'),
    ('кожа', r'натуральн\w* кож|\bкожа\b|\bкожей\b'),
    ('мех', r'\bмех\b|\bмехов|шерпа|искусственн\w* мех'),
    ('лён', r'\bлён|\bлен\b|\bльня|\bлина\b'),
    ('флок', r'\bфлок'),
    ('жаккард', r'жаккард'),
    ('ткань', r'\bткан|текстил'),          # общее слово без названия типа — тип НЕ назван
)
# характеристики, которые говорят про ОБИВКУ (именно их читаем первыми); «Техническая ткань» (файбертекс под обивкой) и цвет — нет
POLE_OBIVKI = re.compile(r'обивк|ткань 1|материал сиденья|материал изголовья|материал мягк|мягкая часть', re.I)
POLE_NE = re.compile(r'техническ|цвет|наполнител|ножек|опор|каркас|корпус|фасад|столешниц|ручек|колесик|крестовин|подлокотник|наименование', re.I)
GABARIT = {'длина': 'dl', 'ширина': 'sh', 'глубина': 'sh', 'высота': 'vy'}


def tip_v_tekste(t):
    """(тип, слово) по тексту или (None, None). Сначала конкретные типы; общее «ткань» — только если конкретного нет."""
    t = (t or '').lower()
    obshchij = None
    for nm, rx in TIPY:
        m = re.search(rx, t)
        if m:
            if nm == 'ткань':
                obshchij = ('ткань', m.group(0))
                continue
            return nm, m.group(0)
    return obshchij if obshchij else (None, None)


def tip_iz_kartochki(karta):
    """→ dict(tip, pole, citata, prichina). Порядок: характеристики обивки → название → описание/категория. Два разных конкретных типа в РАЗНЫХ характеристиках — спор (UNKNOWN)."""
    if not karta:
        return dict(tip=None, pole='', citata='', prichina='нет карточки товара')
    params = karta.get('params') or {}
    najdeno = []   # (pole, tip, citata)
    for k, v in params.items():
        if POLE_OBIVKI.search(k) and not POLE_NE.search(k):
            tp, slovo = tip_v_tekste('%s' % v)
            if tp:
                najdeno.append(('характеристика «%s»' % k, tp, '%s: %s' % (k, v)))
    konkretnye = {tp for _, tp, _ in najdeno if tp != 'ткань'}
    if len(konkretnye) > 1:
        return dict(tip=None, pole=najdeno[0][0], citata=' | '.join(c for _, _, c in najdeno),
                    prichina='в карточке два разных типа обивки: %s' % ', '.join(sorted(konkretnye)))
    if konkretnye:
        pole, tp, cit = next(x for x in najdeno if x[1] != 'ткань')
        return dict(tip=tp, pole=pole, citata=cit, prichina='')
    for pole, tekst in (('название', karta.get('name') or karta.get('nazvanie')), ('описание', karta.get('description')), ('категория', karta.get('category_path'))):
        tp, slovo = tip_v_tekste(tekst)
        if tp and tp != 'ткань':
            return dict(tip=tp, pole=pole, citata=str(tekst)[:120], prichina='')
    if najdeno:   # есть обивка «ткань», а какая — не названо
        pole, tp, cit = najdeno[0]
        return dict(tip='ткань', pole=pole, citata=cit, prichina='в карточке обивка названа общим словом «ткань», тип (рогожа, велюр, букле…) не назван')
    return dict(tip=None, pole='', citata='', prichina='в карточке нет слова об обивке')


def _santimetry(tekst):
    m = re.search(r'([\d]+(?:[.,]\d+)?)\s*(мм|см|м)\b', str(tekst).lower().replace(' ', ' '))
    if not m:
        return None
    x = float(m.group(1).replace(',', '.'))
    return x * {'мм': 0.1, 'см': 1.0, 'м': 100.0}[m.group(2)]


def gabarity_sm(karta):
    """{'dl','sh','vy'} в см из «Размеры: … габаритная» карточки; чего нет — не включено."""
    r = {}
    for k, v in ((karta or {}).get('params') or {}).items():
        kl = k.lower()
        if kl.startswith('размеры') and 'габарит' in kl:
            for slovo, kod in GABARIT.items():
                if slovo in kl:
                    x = _santimetry(v)
                    if x:
                        r[kod] = x
    return r


def razmer_obivki(gab):
    """две БОЛЬШИЕ стороны габарита (см) — поверхность, которую видно и красят; меньше двух размеров — None."""
    v = sorted(gab.values(), reverse=True)
    return (v[0], v[1]) if len(v) >= 2 else None


def plitka(biblioteka, tip):
    """(id, sm, '', {}) — образец GODEN этого класса; иначе (None, None, причина, {статус: сколько})."""
    try:
        kl = BM.klass(tip)
    except ValueError:
        return None, None, 'класс «%s» в библиотеке не заведён — образцов нет совсем' % tip, {}
    try:
        o = BM.vybrat(biblioteka, 'tkan', kl)
    except BM.NetObraztsa as e:
        st = {}
        for x in biblioteka['obrazcy']:
            if x['kategoriya'] == 'tkan' and x['klass'] == kl:
                st[x['status']] = st.get(x['status'], 0) + 1
        return None, None, str(e), st
    sm = (o.get('masshtab') or {}).get('sm')
    return o['id'], sm, '' if sm else 'у образца %s размер повтора в см не указан' % o['id'], {}


def stroka(pid, karta, biblioteka, tablica=None):
    """одна строка таблицы; status OK | UNKNOWN | NET_PLITKI; UNKNOWN и NET_PLITKI всегда с prichina"""
    t = tip_iz_kartochki(karta)
    r = dict(pid=pid, nazvanie=(karta or {}).get('name') or '', tip=t['tip'] or '', pole=t['pole'], citata=t['citata'],
             plitka_est='', plitka_id='', plitka_sm='', razmer_istochnik='', razmer_a_sm='', razmer_b_sm='', povtorov_a='', povtorov_b='', status='', prichina='')
    if not t['tip'] or t['tip'] == 'ткань':
        r['status'], r['prichina'] = 'UNKNOWN', t['prichina']
        return r
    pid_pl, sm, pr, st = plitka(biblioteka, t['tip'])
    if not pid_pl:
        r.update(plitka_est='нет', status='NET_PLITKI', prichina=pr + ('; в библиотеке этого класса: %s' % ', '.join('%s %d' % x for x in sorted(st.items())) if st else ''))
        return r
    r.update(plitka_est='да', plitka_id=pid_pl)
    if not sm:
        r['status'], r['prichina'] = 'UNKNOWN', pr
        return r
    r['plitka_sm'] = '%g' % sm
    gab = gabarity_sm(karta)
    r['razmer_istochnik'] = 'карточка' if len(gab) >= 2 else ''
    if len(gab) < 2 and tablica:
        gab = dict(tablica[0])
        r['razmer_istochnik'] = tablica[1]
    ab = razmer_obivki(gab)
    if not ab:
        r['status'], r['prichina'] = 'UNKNOWN', 'в карточке нет двух габаритов (длина, ширина, высота) — размер обивки в см не известен'
        return r
    a, b = ab[0] / sm, ab[1] / sm
    r.update(razmer_a_sm='%g' % ab[0], razmer_b_sm='%g' % ab[1], povtorov_a='%.1f' % a, povtorov_b='%.1f' % b)
    if not GRANICA_MIN <= a <= GRANICA_MAX:    # граница — по БОЛЬШЕЙ стороне: у пуфа меньшая сторона может быть и меньше двух повторов
        r['status'], r['prichina'] = 'UNKNOWN', 'повторов плитки по большей стороне %.1f (× %.1f) вне границ %g…%g' % (a, b, GRANICA_MIN, GRANICA_MAX)
        return r
    r['status'] = 'OK'
    return r


KOLONKI = ['pid', 'nazvanie', 'tip', 'pole', 'citata', 'plitka_est', 'plitka_id', 'plitka_sm', 'razmer_istochnik', 'razmer_a_sm', 'razmer_b_sm', 'povtorov_a', 'povtorov_b', 'status', 'prichina']


def obivka_est(karta):
    """в карточке названа обивка (тип или хотя бы общая «ткань» в характеристике обивки) — товар идёт в таблицу"""
    t = tip_iz_kartochki(karta)
    return bool(t['tip'])


def nayti_kartochku(kartochki, polnyj_id):
    k = kartochki.get(polnyj_id)
    if k:
        return k
    for v in kartochki.values():
        if v and '%s_%s' % (v.get('shop_mid'), v.get('external_id')) == polnyj_id:
            return v
    return None


def gabarity_iz_tablicy(put):
    """{nNN: ({'dl','sh','vy'} см, источник)} из таблицы каталога; источник: каталог:<dims_source> (param — из карточки каталога, plaus — оценка по правдоподобию)"""
    r = {}
    for x in csv.DictReader(open(put, encoding='utf-8'), delimiter='\t'):
        g = {}
        for kod, kol in (('dl', 'w_cm'), ('sh', 'd_cm'), ('vy', 'h_cm')):
            try:
                v = float(str(x.get(kol) or '').replace(',', '.'))
            except ValueError:
                continue
            if v > 0:
                g[kod] = v
        if len(g) >= 2:
            r[x['n']] = (g, 'каталог:%s' % (x.get('dims_source') or '?').split(':')[0])
    return r


def sobrat(manifest, kartochki, biblioteka, tablica=None):
    rows = []
    for m in manifest:
        k = nayti_kartochku(kartochki, m['polnyj_id'])
        if k and obivka_est(k):
            rows.append(stroka('n%d' % m['n'], k, biblioteka, (tablica or {}).get('n%d' % m['n'])))
    return rows


def nehvataet(rows):
    """чего нет в библиотеке: тип → сколько товаров"""
    r = {}
    for x in rows:
        if x['status'] == 'NET_PLITKI':
            r[x['tip']] = r.get(x['tip'], 0) + 1
    return r


def zapisat(rows, put):
    with open(put, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=KOLONKI, delimiter='\t', lineterminator='\n')
        w.writeheader()
        for r in rows:
            w.writerow({k: str(r[k]).replace('\t', ' ').replace('\n', ' ') for k in KOLONKI})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--kartochki', action='append', required=True, help='json {id: карточка}; можно несколько (первый рабочий выигрывает)')
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--biblioteka', required=True)
    ap.add_argument('--tablica', help='tsv каталога (n, w_cm, d_cm, h_cm, dims_source): габариты, если в карточке их нет')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    kar = {}
    for p in a.kartochki:
        for k, v in json.load(open(p, encoding='utf-8')).items():
            if not kar.get(k):
                kar[k] = v
    man = json.load(open(a.manifest, encoding='utf-8'))
    bib = json.load(open(a.biblioteka, encoding='utf-8'))
    rows = sobrat(man, kar, bib, gabarity_iz_tablicy(a.tablica) if a.tablica else None)
    zapisat(rows, a.out)
    st = {}
    for r in rows:
        st[r['status']] = st.get(r['status'], 0) + 1
    print('товаров с обивкой в карточке: %d; статусы: %s' % (len(rows), st))
    print('чего нет в библиотеке (тип → товаров): %s' % nehvataet(rows))
    return 0


if __name__ == '__main__':
    sys.exit(main())
