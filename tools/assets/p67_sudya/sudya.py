#!/usr/bin/env python3
"""Зрячий судья (Z4408, решение Астры №14): строгий json, два независимых вызова, потолок расхода, решение о подмене, метрики калибровки.

ЧТО ДЕЛАЕТ. Модель со зрением (gpt-6-luna в нашем Azure) смотрит кадры «Фото | Было» (ДО) или «Фото | Было | Стало» (ПОСЛЕ) и отвечает json по схеме.
Код: (1) строго разбирает ответ (`razobrat`: лишние поля, неизвестные классы, тяжесть вне 0..3, рамка вне кадра — отказ, не «починка»);
(2) считает ответ потолку расхода (`Potolok`: журнал jsonl, отказ ДО отправки, когда оценка не влезает);
(3) два вызова (второй — с обратным порядком панелей) сводит в одно решение (`reshenie_podmeny`: подмена только если оба «лучше», нет новых дефектов, числовые защиты прошли);
(4) считает меры доверия (`metriki`): полнота жалоб, ложные тревоги, повтор двух вызовов.
НИЧЕГО МОЛЧА НЕ «ЧИНИТСЯ»: ответ не по схеме = UNKNOWN (предыдущая версия сохраняется), не угадывание. Ключи не читаются и не печатаются здесь — только через `klient`.
"""
from __future__ import annotations

import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'rules.json')

KLASSY = ('color', 'spots', 'fabric', 'wood', 'body', 'chrome_mirror')
VIDY = ('front', 'right', 'back', 'left', 'top', 'bottom')
FAZY = ('before', 'after')
VERDIKTY = {'before': ('repair', 'ok', 'unknown'), 'after': ('better', 'same', 'worse', 'unknown')}


class SudyaError(ValueError):
    """Ответ не по схеме / правила не читаются."""


class PotolokPreodolen(RuntimeError):
    """Вызов не отправлен: расход не влезает в потолок (Астра №14 §4)."""


def rules(path: str | None = None) -> dict:
    with open(path or RULES, encoding='utf-8') as f:
        r = json.load(f)
    if not isinstance(r, dict):
        raise SudyaError('rules.json: ожидался объект')
    return r


def schema(faza: str) -> dict:
    """JSON Schema ответа (strict: все поля обязательны, лишних нет). Передаётся модели как response_format; разбор `razobrat` проверяет то же сам."""
    if faza not in FAZY:
        raise SudyaError(f'фаза {faza!r}: нужно before|after')
    defekt = {
        'type': 'object', 'additionalProperties': False,
        'required': ['class', 'part', 'view', 'bbox', 'severity_before', 'severity_after', 'new', 'repair'],
        'properties': {
            'class': {'type': 'string', 'enum': list(KLASSY)},
            'part': {'type': 'string'},
            'view': {'type': 'string', 'enum': list(VIDY)},
            'bbox': {'type': 'array', 'items': {'type': 'number'}},
            'severity_before': {'type': 'integer', 'enum': [0, 1, 2, 3]},
            'severity_after': {'type': ['integer', 'null'], 'enum': [0, 1, 2, 3, None]},
            'new': {'type': ['boolean', 'null']},
            'repair': {'type': 'boolean'},
        },
    }
    return {
        'type': 'object', 'additionalProperties': False,
        'required': ['model', 'phase', 'defects', 'verdict', 'replace'],
        'properties': {
            'model': {'type': 'string'},
            'phase': {'type': 'string', 'enum': [faza]},
            'defects': {'type': 'array', 'items': defekt},
            'verdict': {'type': 'string', 'enum': list(VERDIKTY[faza])},
            'replace': {'type': ['boolean', 'null']},
        },
    }


def _int03(v, name):
    if isinstance(v, bool) or not isinstance(v, int) or v not in (0, 1, 2, 3):
        raise SudyaError(f'{name}: нужно целое 0..3, пришло {v!r}')
    return v


def razobrat(text, faza: str, model: str | None = None) -> dict:
    """Строгий разбор ответа судьи. Возвращает тот же dict (проверенный); любое отклонение от схемы → SudyaError.
    ДО: severity_after и replace обязаны быть null, new — null. ПОСЛЕ: severity_after — 0..3, new — true/false, replace — bool."""
    if faza not in FAZY:
        raise SudyaError(f'фаза {faza!r}: нужно before|after')
    try:
        d = json.loads(text) if isinstance(text, (str, bytes)) else text
    except ValueError as e:
        raise SudyaError(f'не json: {e}') from None
    if not isinstance(d, dict):
        raise SudyaError('ответ — не объект')
    lishnie = set(d) - {'model', 'phase', 'defects', 'verdict', 'replace'}
    net = {'model', 'phase', 'defects', 'verdict', 'replace'} - set(d)
    if lishnie or net:
        raise SudyaError(f'поля ответа: лишние {sorted(lishnie)}, нет {sorted(net)}')
    if not isinstance(d['model'], str) or not d['model']:
        raise SudyaError('model: нужна непустая строка')
    if model is not None and d['model'] != model:
        raise SudyaError(f'model: ждали {model!r}, пришло {d["model"]!r}')
    if d['phase'] != faza:
        raise SudyaError(f'phase: ждали {faza!r}, пришло {d["phase"]!r}')
    if d['verdict'] not in VERDIKTY[faza]:
        raise SudyaError(f'verdict {d["verdict"]!r}: допустимо {VERDIKTY[faza]}')
    if not isinstance(d['defects'], list):
        raise SudyaError('defects: нужен список')
    for i, x in enumerate(d['defects']):
        if not isinstance(x, dict):
            raise SudyaError(f'defects[{i}]: не объект')
        keys = {'class', 'part', 'view', 'bbox', 'severity_before', 'severity_after', 'new', 'repair'}
        if set(x) != keys:
            raise SudyaError(f'defects[{i}]: поля лишние {sorted(set(x) - keys)}, нет {sorted(keys - set(x))}')
        if x['class'] not in KLASSY:
            raise SudyaError(f'defects[{i}].class {x["class"]!r}: допустимо {KLASSY}')
        if not isinstance(x['part'], str) or not x['part'].strip():
            raise SudyaError(f'defects[{i}].part: нужна непустая строка')
        if x['view'] not in VIDY:
            raise SudyaError(f'defects[{i}].view {x["view"]!r}: допустимо {VIDY}')
        bb = x['bbox']
        if (not isinstance(bb, list) or len(bb) != 4 or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in bb)
                or not all(0 <= v <= 1 for v in bb) or not (bb[0] < bb[2] and bb[1] < bb[3])):
            raise SudyaError(f'defects[{i}].bbox {bb!r}: нужно [x0,y0,x1,y1] в долях кадра, x0<x1, y0<y1')
        _int03(x['severity_before'], f'defects[{i}].severity_before')
        if not isinstance(x['repair'], bool):
            raise SudyaError(f'defects[{i}].repair: нужен bool')
        if faza == 'before':
            if x['severity_after'] is not None or x['new'] is not None:
                raise SudyaError(f'defects[{i}]: ДО — severity_after и new обязаны быть null')
        else:
            _int03(x['severity_after'], f'defects[{i}].severity_after')
            if not isinstance(x['new'], bool):
                raise SudyaError(f'defects[{i}].new: ПОСЛЕ — нужен bool')
    if faza == 'before':
        if d['replace'] is not None:
            raise SudyaError('replace: ДО — обязан быть null')
    else:
        if not isinstance(d['replace'], bool):
            raise SudyaError('replace: ПОСЛЕ — нужен bool')
        if d['replace'] and d['verdict'] != 'better':
            raise SudyaError('replace=true при verdict≠better')
    return d


def nuzhna_peredelka(resp: dict, remont_ot: int = 2) -> bool | None:
    """ДО: «переделка нужна да/нет» — есть дефект тяжестью ≥ remont_ot. unknown → None (не решено, а не «нет»)."""
    if resp['verdict'] == 'unknown':
        return None
    return any(x['severity_before'] >= remont_ot for x in resp['defects'])


def reshenie_podmeny(a: dict, b: dict, chisla_proshli: bool, cel: tuple | None = None) -> tuple[bool, str]:
    """ПОСЛЕ, два вызова → (подменять?, причина). Астра №14 §1: подмена, когда ОБА подтвердили улучшение целевой детали, новых дефектов и ухудшений нет,
    обязательные числовые защиты пройдены. Расхождение или unknown — сохранить предыдущую версию. cel=(class, part_подстрока) — целевая деталь (если задана, у неё
    в обоих ответах severity_after < severity_before и она не «new»)."""
    if not chisla_proshli:
        return False, 'числовые защиты не пройдены — судья их не отменяет'
    for n, r in (('1', a), ('2', b)):
        if r['phase'] != 'after':
            return False, f'вызов {n}: не фаза after'
        if r['verdict'] == 'unknown':
            return False, f'вызов {n}: unknown — сохраняем прежнюю'
        if r['verdict'] != 'better':
            return False, f'вызов {n}: {r["verdict"]} — не «лучше»'
        if r['replace'] is not True:
            return False, f'вызов {n}: replace≠true'
        for x in r['defects']:
            if x['new'] or x['severity_after'] > x['severity_before']:
                return False, f'вызов {n}: новый или худший дефект {x["class"]}/{x["part"]}/{x["view"]}'
        if cel:
            kl, chast = cel
            tcel = [x for x in r['defects'] if x['class'] == kl and chast.lower() in x['part'].lower()]
            if not tcel or not all(x['severity_after'] < x['severity_before'] for x in tcel):
                return False, f'вызов {n}: целевая деталь {kl}/{chast} не подтверждена как улучшенная'
    return True, 'оба вызова: лучше, новых дефектов нет, защиты прошли'


def sovpadenie(a: dict, b: dict) -> bool:
    """Два независимых вызова пришли к одному решению: ДО — одно «переделка да/нет» (unknown совпадает только с unknown); ПОСЛЕ — один verdict."""
    if a['phase'] != b['phase']:
        return False
    if a['phase'] == 'after':
        return a['verdict'] == b['verdict']
    return nuzhna_peredelka(a) == nuzhna_peredelka(b)


# ---- потолок расхода --------------------------------------------------------------------------------------------------------------------------------------

class Potolok:
    """Журнал расхода jsonl + отказ ДО отправки. Один объект = один потолок (ключ правил: do_67 / posle_popytka / do_plus_posle_67).
    Счёт — по журналу на диске, поэтому переживает перезапуск и считается общим для всех прогонов с тем же файлом и меткой `gruppa`."""

    def __init__(self, put: str, gruppa: str, limit_usd: float, ceny: dict):
        if limit_usd is None or limit_usd <= 0:
            raise SudyaError('потолок должен быть > 0')
        if ceny.get('input_per_1m') is None or ceny.get('output_per_1m') is None:
            raise SudyaError('нет тарифа — цену не выдумываем')
        self.put, self.gruppa, self.limit, self.ceny = put, gruppa, float(limit_usd), ceny

    def potracheno(self) -> float:
        s = 0.0
        try:
            with open(self.put, encoding='utf-8') as f:
                for ln in f:
                    try:
                        z = json.loads(ln)
                    except ValueError:
                        continue
                    if z.get('gruppa') == self.gruppa:
                        s += float(z.get('usd') or 0)
        except OSError:
            pass
        return round(s, 6)

    def cena(self, usage: dict) -> float:
        pt = int(usage.get('prompt_tokens') or usage.get('input_tokens') or 0)
        ct = int(usage.get('completion_tokens') or usage.get('output_tokens') or 0)
        return round(pt / 1e6 * float(self.ceny['input_per_1m']) + ct / 1e6 * float(self.ceny['output_per_1m']), 6)

    def proverit(self, ocenka_usd: float) -> None:
        """До отправки: уже потрачено + оценка этого вызова не должны превысить потолок."""
        sp = self.potracheno()
        if sp + ocenka_usd > self.limit + 1e-12:
            raise PotolokPreodolen(f'потолок {self.limit:.2f} долл. ({self.gruppa}): потрачено {sp:.4f} + оценка вызова {ocenka_usd:.4f} — вызов не отправлен')

    def zapisat(self, usage: dict, **meta) -> float:
        usd = self.cena(usage)
        os.makedirs(os.path.dirname(os.path.abspath(self.put)), exist_ok=True)
        with open(self.put, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'t': int(time.time()), 'gruppa': self.gruppa, 'usd': usd, 'usage': {k: usage.get(k) for k in ('prompt_tokens', 'completion_tokens')}, **meta},
                               ensure_ascii=False) + '\n')
        return usd


def ocenka_vyzova(r: dict, kadrov: int) -> float:
    """Оценка цены одного вызова ДО отправки (по rules.ocenka_vyzova и тарифу)."""
    o, p = r['ocenka_vyzova'], r['prices']
    vhod = kadrov * o['vhod_tokenov_na_kadr'] + o['vhod_tokenov_tekst']
    return round(vhod / 1e6 * float(p['input_per_1m']) + o['vyhod_tokenov'] / 1e6 * float(p['output_per_1m']), 6)


# ---- вызов (клиент подаётся снаружи: в тестах — заглушка, вживую — klient.chat) -------------------------------------------------------------------------------

def sobrat_soobshchenie(r: dict, faza: str, kadry_b64: list[tuple[str, str]]) -> list:
    """messages для chat: текст-задание + кадры (подпись, base64 jpeg). Порядок панелей внутри кадра (ФОТО | БЫЛО | СТАЛО или зеркальный) задаёт тот, кто склеил кадры
    (`kadry.sklejka` + `kadry.podpis`); подпись обязана соответствовать порядку."""
    parts = [{'type': 'text', 'text': r['prompt_do'] if faza == 'before' else r['prompt_posle']}]
    for podpis, b64 in kadry_b64:
        parts.append({'type': 'text', 'text': podpis})
        parts.append({'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + b64, 'detail': 'high'}})
    return [{'role': 'user', 'content': parts}]


def sudit(chat, r: dict, potolok: Potolok, faza: str, tovar: str, kadry_b64: list[tuple[str, str]], zerkalo: bool = False, meta: dict | None = None) -> tuple[dict, float]:
    """Один вызов судьи: потолок → chat → разбор. chat(messages, response_format) → полный ответ API. Возвращает (проверенный ответ, цена вызова).
    Ответ не по схеме → SudyaError, а расход ВСЁ РАВНО записан (деньги ушли)."""
    potolok.proverit(ocenka_vyzova(r, len(kadry_b64)))
    msgs = sobrat_soobshchenie(r, faza, kadry_b64)
    rf = {'type': 'json_schema', 'json_schema': {'name': f'sudya_{faza}', 'strict': True, 'schema': schema(faza)}}
    out = chat(msgs, rf)
    usd = potolok.zapisat(out.get('usage') or {}, faza=faza, tovar=tovar, zerkalo=bool(zerkalo), **(meta or {}))
    try:
        txt = out['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError):
        raise SudyaError('в ответе API нет choices[0].message.content') from None
    return razobrat(txt, faza, model=tovar), usd


def dva_vyzova(chat, r: dict, potolok: Potolok, faza: str, tovar: str, kadry_b64: list[tuple[str, str]], kadry_zerkalo: list[tuple[str, str]],
               meta: dict | None = None) -> dict:
    """Два независимых вызова: второй — с зеркальным набором кадров (Астра №14 §3: порядок сравниваемых рендеров поменян, подписи соответствуют; кадры обязан подать
    вызывающий — одинаковый набор недопустим). Сбой одного (не по схеме) → его ответ None и причина; решение о подмене в таком случае — «нет»."""
    if kadry_zerkalo == kadry_b64:
        raise SudyaError('второй вызов должен идти с другим порядком панелей, а не с тем же набором')
    res = {'tovar': tovar, 'faza': faza, 'otvety': [], 'oshibki': [], 'usd': 0.0}
    for z, kadry in ((False, kadry_b64), (True, kadry_zerkalo)):
        try:
            o, usd = sudit(chat, r, potolok, faza, tovar, kadry, zerkalo=z, meta=meta)
            res['otvety'].append(o)
            res['usd'] = round(res['usd'] + usd, 6)
        except SudyaError as e:
            res['otvety'].append(None)
            res['oshibki'].append(str(e)[:300])
    a, b = res['otvety']
    res['sovpalo'] = bool(a and b and sovpadenie(a, b))
    return res


# ---- меры доверия ----------------------------------------------------------------------------------------------------------------------------------------------

def metriki(zhaloby: list[dict], otvety: dict, chistye: list[str], porogi: dict) -> dict:
    """Калибровка (Астра №14 §2). Единица проверки — товар × деталь × дефект.
    zhaloby — [{id, tovary:[...], klass, detal}] (из реестра); otvety — {tovar: [ответ_1, ответ_2]} (ДО; None = сбой разбора);
    chistye — подтверждённо чистые товары (могут быть пусты → ложные тревоги не считаются: None, а не 0).
    Найдена жалоба, если хотя бы в одном из двух ответов по товару есть дефект того же класса тяжестью ≥1 (часть детали сверяется отдельно: `detal_sovpala`)."""
    naideno, vsego, podrobno = 0, 0, []
    for z in zhaloby:
        for t in z['tovary']:
            rs = [x for x in (otvety.get(t) or []) if x]
            if not rs:
                podrobno.append({'id': z['id'], 'tovar': t, 'klass': z['klass'], 'najdeno': None, 'prichina': 'нет ответа судьи'})
                continue
            vsego += 1
            hit = [d for x in rs for d in x['defects'] if d['class'] == z['klass'] and d['severity_before'] >= 1]
            chast = any(any(w for w in z['detal'].lower().split() if len(w) > 3 and w.strip('(),') in d['part'].lower()) for d in hit)
            naideno += bool(hit)
            podrobno.append({'id': z['id'], 'tovar': t, 'klass': z['klass'], 'najdeno': bool(hit), 'detal_sovpala': chast})
    polnota = round(naideno / vsego, 4) if vsego else None
    lozhnye = None
    if chistye:
        signal = 0
        uchteno = 0
        for t in chistye:
            rs = [x for x in (otvety.get(t) or []) if x]
            if not rs:
                continue
            uchteno += 1
            signal += any(nuzhna_peredelka(x) for x in rs)
        lozhnye = round(signal / uchteno, 4) if uchteno else None
    par = [(a, b) for a, b in (v for v in otvety.values() if len(v) == 2) if a and b]
    povtor = round(sum(sovpadenie(a, b) for a, b in par) / len(par), 4) if par else None
    prohod = {
        'polnota': None if polnota is None else polnota >= porogi['polnota_zhalob_min'],
        'povtor': None if povtor is None else povtor >= porogi['sovpadenie_dvuh_vyzovov_min'],
        'lozhnye': None if lozhnye is None else lozhnye <= porogi['lozhnye_trevogi_max'],
    }
    return {'polnota_zhalob': polnota, 'zhalob_proverennyh': vsego, 'zhalob_najdeno': naideno, 'lozhnye_trevogi': lozhnye,
            'chistyh_uchteno': len(chistye), 'povtor_dvuh_vyzovov': povtor, 'par': len(par), 'porogi': prohod, 'podrobno': podrobno}
