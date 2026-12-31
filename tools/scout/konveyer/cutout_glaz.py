"""Z2807 · правило «стекло/зеркало» для поставщика вырезки cpu1 (план v2 `T-20261231-z2515x/plan-v2.md` § 2, проба Z2790, признак Z2691).

Полная BiRefNet на ядрах (cpu1) принимает прозрачное и зеркальное за фон — стекло «пропадает». Поэтому ДО отправки на cpu1 каждая карточка проходит чистую функцию
`trebuet_glaza(карточка)`; она не ходит ни в сеть, ни в базу и ничего не режет, только говорит:
  'net'  — уровень А: на cpu1 НЕ режем (витрина, ваза, зеркало, прозрачный/хрустальный/акриловый/стеклянный абажур или посуда без «опал/матов») — остаётся fal / глаз человека;
  'glaz' — уровень Б: режем, но результат нужен человеку на листе (`glaz_flag` в `photo_assessment.metrics`): опаловый/матовый абажур, тонкий каркас
           (вешалка, гардеробная система, торшер), ЛДСП с зеркалом (шкаф-купе, туалетный стол — зеркальный шкаф НЕ «net»: он режется);
  None   — обычный товар.
Режим `rules/cutout-provider.json: glass_like`: "net" (по умолчанию: А не режем, Б режем с меткой), "glaz" (А и Б режем, у всех метка), "выкл" (проверки нет; только осознанно).
"""
from __future__ import annotations

import re

NET_ROLES = frozenset({'витрина', 'ваза', 'зеркало', 'зеркало в ванную'})
SVET_ROLES = frozenset({'люстра', 'бра', 'лампа', 'торшер', 'светильник', 'абажур', 'посуда', 'графин', 'бокал', 'стакан', 'кувшин'})
GLAZ_ROLES = frozenset({'вешалка', 'гардеробная система', 'торшер'})
ZERKALO_ROLES = frozenset({'шкаф-купе', 'шкаф', 'туалетный столик', 'туалетный стол', 'трюмо'})
RX_PROZRACHNOE = re.compile(r'прозрачн|хрусталь|акрил|стекл')
RX_OPAL = re.compile(r'опал|матов')
RX_ZERKALO = re.compile(r'зеркал')


def _roli(role: str) -> str:
    return re.sub(r'\s+', ' ', (role or '').strip().lower())


def trebuet_glaza(kartochka: dict) -> str | None:
    """Карточка `{'role', 'name', 'material'}` (нужна только роль; названия и материала может не быть) → 'net' | 'glaz' | None. Чистая функция.
    Роль света/посуды без названия и материала — 'glaz' (не знаем, из чего абажур: режем, но человеку на лист), не 'net' и не молчаливое None."""
    role = _roli(kartochka.get('role', ''))
    tekst = f"{kartochka.get('name') or ''} {kartochka.get('material') or ''}".lower()
    if role in NET_ROLES or role.startswith('зеркало'):
        return 'net'
    if role in SVET_ROLES:
        if not tekst.strip():
            return 'glaz'
        if RX_PROZRACHNOE.search(tekst) and not RX_OPAL.search(tekst):
            return 'net'
        if RX_OPAL.search(tekst) or role in GLAZ_ROLES:
            return 'glaz'
        return None
    if role in GLAZ_ROLES:
        return 'glaz'
    if role in ZERKALO_ROLES and RX_ZERKALO.search(tekst):
        return 'glaz'
    return None


def uroven(kartochka: dict, rezhim: str) -> str | None:
    """Что делать с карточкой при режиме `glass_like`: 'net' — на cpu1 не отправлять; 'glaz' — резать и пометить; None — резать как обычно."""
    if rezhim == 'выкл':
        return None
    r = trebuet_glaza(kartochka)
    if r == 'net' and rezhim == 'glaz':
        return 'glaz'
    return r
