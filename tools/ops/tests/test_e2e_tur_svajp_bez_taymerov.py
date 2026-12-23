"""Z76 п. 8 (23.12): красный CI на e2e `tur-svajp` — ожидание таймерами и много событий ввода на медленном раннере (починка 9bc813e96: ожидание по кадрам страницы).
Сам e2e в ops-job не бежит (Playwright), поэтому здесь — страж по тексту: спек не возвращается к паузам по таймеру и держит запас времени для CI.
Запуск: python3 -m pytest tools/ops/tests/test_e2e_tur_svajp_bez_taymerov.py -q -p no:cacheprovider"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / 'e2e' / 'tur-svajp.spec.ts'


def kod():
    t = SPEC.read_text(encoding='utf-8')
    return re.sub(r'//[^\n]*', '', t)           # комментарии про прежнюю «waitForTimeout» не считаются


def test_spec_bez_pauz_po_taymeru():
    assert not re.search(r'waitForTimeout\s*\(', kod()), 'ожидание таймером на раннере то мало, то много: ждать по кадрам страницы (requestAnimationFrame) или по условию'
    assert not re.search(r'new Promise\([^)]*setTimeout', kod()), 'пауза через setTimeout — то же, что waitForTimeout'


def test_spec_ozhidaet_po_kadram_stranitsy():
    assert 'requestAnimationFrame' in kod(), 'ожидание по кадрам страницы пропало (9bc813e96)'


def test_spec_derzhit_zapas_vremeni_dlya_ci():
    m = re.findall(r'process\.env\.CI\s*\?\s*([\d_]+)\s*:\s*([\d_]+)', kod())
    assert m, 'предел времени для CI пропал'
    for ci_s, lokalno_s in m:
        ci, lokalno = int(ci_s.replace("_", "")), int(lokalno_s.replace("_", ""))
        assert ci >= 180_000 and ci > lokalno, (ci, lokalno)
