#!/usr/bin/env python3
"""Сверка образцов УПД (Z139) с официальной схемой ФНС 5.03.

Образцы — `tests/fixtures/upd/*.xml` (их собирает `lib/partner/upd/xml.ts`, тест vitest сравнивает файл с образцом байт в байт).
Схема — `docs/upd-fns-503/ON_NSCHFDOPPR_1_997_01_05_03_05.xsd` (ФНС, действует с 01.01.2026; источник — `docs/upd-fns-503/README.md`).
Запуск: python3 -I tools/ops/upd_xsd_check.py [файл.xml ...]; без аргументов — все образцы. Код 0 — все по схеме; 1 — есть ошибки; 2 — нет lxml, схемы или образцов.
Контрольный образец (`--net-prochih`): проверка, что сам контроль работает — заведомо плохой файл обязан не пройти.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
XSD = ROOT / "docs/upd-fns-503/ON_NSCHFDOPPR_1_997_01_05_03_05.xsd"
OBRAZCY = ROOT / "tests/fixtures/upd"


def main(argv: list[str]) -> int:
    try:
        from lxml import etree
    except ImportError:
        print("нет lxml: pip install lxml (в CI — requirements-ci-gate.txt)")
        return 2
    if not XSD.is_file():
        print(f"нет схемы {XSD}")
        return 2
    kontrol = "--net-prochih" in argv
    fajly = [Path(a) for a in argv if not a.startswith("--")] or sorted(OBRAZCY.glob("*.xml"))
    if not fajly:
        print(f"нет образцов в {OBRAZCY}")
        return 2
    skhema = etree.XMLSchema(etree.parse(str(XSD)))
    plokhie = 0
    for f in fajly:
        doc = etree.parse(str(f))
        ok = skhema.validate(doc)
        if ok:
            print(f"OK   {f.name}")
            continue
        plokhie += 1
        print(f"FAIL {f.name}")
        for e in list(skhema.error_log)[:8]:
            print(f"     строка {e.line}: {e.message}")
    if kontrol:
        # контроль контроля: в образце ломаем обязательный атрибут — схема обязана отказать
        doc = etree.parse(str(fajly[0]))
        doc.getroot().attrib.pop("ВерсФорм", None)
        if skhema.validate(doc):
            print("КОНТРОЛЬ НЕ РАБОТАЕТ: файл без «ВерсФорм» прошёл")
            return 1
        print("контроль: файл без «ВерсФорм» схемой отвергнут")
    return 1 if plokhie else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
