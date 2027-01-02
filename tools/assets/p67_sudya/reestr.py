#!/usr/bin/env python3
"""Реестр жалоб владельца (Z3884, reestr_zhalob_3d.tsv) → единицы калибровки зрячего судьи (Z4408).

Единица проверки — товар × деталь × дефект (Астра №14 §2). Класс дефекта берётся из `rules.json:klass_po_pravilu` по правилу жалобы; правило без класса
(например, вес файла R23 — зрением не виден) в калибровку не входит, причина сохраняется («не размечено»), а не молча отбрасывается.
Номера товаров берутся из колонки `tovar` как есть (токены вида «n17»); строки вроде «все 67» без конкретного товара не разворачиваются — их товар не известен."""
from __future__ import annotations

import csv
import re

TOVAR = re.compile(r'\bn\d{1,3}\b')


def razobrat(put: str, klass_po_pravilu: dict) -> tuple[list[dict], list[dict]]:
    """→ (жалобы для калибровки, пропущенные с причиной). Жалоба: {id, tg, tovary, klass, detal, pravilo, status}."""
    zh, propusk = [], []
    with open(put, encoding='utf-8', newline='') as f:
        for row in csv.DictReader(f, delimiter='\t'):
            zid = (row.get('id') or '').strip()
            if not zid:
                continue
            pr = (row.get('pravilo') or '').strip()
            tov = sorted(set(TOVAR.findall(row.get('tovar') or '')), key=lambda s: int(s[1:]))
            kl = klass_po_pravilu.get(pr)
            if pr not in klass_po_pravilu:
                propusk.append({'id': zid, 'prichina': f'правило {pr or "—"} не размечено по классам'})
            elif kl is None:
                propusk.append({'id': zid, 'prichina': f'правило {pr}: зрением не ловится (не визуальная мера)'})
            elif not tov:
                propusk.append({'id': zid, 'prichina': 'в колонке tovar нет номеров товаров'})
            else:
                zh.append({'id': zid, 'tg': (row.get('tg') or '').strip(), 'tovary': tov, 'klass': kl, 'detal': (row.get('detal') or '').strip(),
                           'pravilo': pr, 'status': (row.get('status') or '').strip(), 'staryj_fajl': (row.get('staryj_fajl') or '').strip()})
    return zh, propusk


def tovary(zhaloby: list[dict]) -> list[str]:
    return sorted({t for z in zhaloby for t in z['tovary']}, key=lambda s: int(s[1:]))
