#!/usr/bin/env python3
"""ПРЕЖНИЙ (до v3) промпт чтения листа = общая часть + разделы стран. Один файл-источник раздела на страну (`strany/<код>.md`); PROMPT-do-v3.md хранится уже собранным
(его берут как есть снимок, второй проход и раннеры). Раздел начинается строкой «<Страна> floor plan conventions (mandatory)» и идёт в конце файла.
  python3 sobrat.py [ru uk …]      — пересобрать PROMPT-do-v3.md (по умолчанию ru)
  python3 sobrat.py --check [ru …] — ничего не писать; rc=1, если PROMPT-do-v3.md разошёлся с файлами стран"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPT = HERE.parent / 'etazhi' / 'PROMPT-do-v3.md'   # T-20261207-32: PROMPT.md — цельный текст владельца v3, сборщик стран его не трогает
ZAGOLOVOK = re.compile(r'^[^\n]+ floor plan conventions \(mandatory\)$', re.M)
PO_UMOLCHANIYU = ('ru',)


def sobrat(prompt: str, strany=PO_UMOLCHANIYU) -> str:
    """Общая часть `prompt` (всё до первого раздела страны) + разделы `strany` по порядку, через пустую строку."""
    m = ZAGOLOVOK.search(prompt)
    obshchaya = (prompt[:m.start()] if m else prompt).rstrip('\n')
    razdely = [(HERE / f'{k}.md').read_text(encoding='utf-8').rstrip('\n') for k in strany]
    return '\n\n'.join([obshchaya] + razdely) + '\n'


def main(argv):
    check = '--check' in argv
    strany = [a for a in argv if a != '--check'] or list(PO_UMOLCHANIYU)
    bylo = PROMPT.read_text(encoding='utf-8')
    stalo = sobrat(bylo, strany)
    if check:
        print('совпадает' if bylo == stalo else 'РАЗОШЛОСЬ: PROMPT-do-v3.md не равен общей части + ' + ', '.join(strany))
        return 0 if bylo == stalo else 1
    PROMPT.write_text(stalo, encoding='utf-8')
    print(f'PROMPT-do-v3.md собран: {", ".join(strany)}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
