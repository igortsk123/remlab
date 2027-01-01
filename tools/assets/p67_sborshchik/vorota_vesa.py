"""Z2303 (c4): ВОРОТА ВЕСА для сборщика страницы z167-n60-vse67 — слово владельца TG 1551.
Подмена модели на странице допускается, только если новая модель не тяжелее 5 МБ и не тяжелее прежней более чем на 5 процентов.
Запуск: python3 vorota_vesa.py <новый.glb> <прежний.glb>   → код 0 «ОК», код 1 «НЕЛЬЗЯ: причина», код 2 — неверный вызов.
Из кода: proverit(novyj, prezhnij) -> (ok, prichina). Ничего не пишет и не меняет; номеров товаров в коде нет."""
import os
import sys

# ── пороги — ТОЛЬКО здесь (слово владельца TG 1551, 31.12.2026)
MAKS_BAYT = 5 * 1024 * 1024    # «не больше 5 МБ» = 5 242 880 байт, как tools/scout/rules/rt-weight.json (П-4, TG 2671); сверка — тест
MAKS_PRIROST_PROC = 5          # «не больше +5 процентов к прежней»; граница включена, счёт целыми числами


def _razmer(put):
    """-> размер файла в байтах или None, если файла нет."""
    return os.path.getsize(put) if put and os.path.isfile(put) else None


def _mb(b):
    return ('%.2f' % (b / (1024 * 1024))).replace('.', ',') + ' МБ'


def proverit(novyj, prezhnij):
    """-> (True, 'ОК: …') или (False, причина). Сравнивает размеры файлов; сами модели не читает."""
    n, p = _razmer(novyj), _razmer(prezhnij)
    if n is None:
        return False, 'нет новой модели (файл не найден: %s)' % novyj
    if n == 0:
        return False, 'новая модель — пустой файл'
    if n > MAKS_BAYT:
        return False, 'новая модель %s — больше %s' % (_mb(n), _mb(MAKS_BAYT))
    if p is None:
        return False, 'нет прежней модели — сравнить не с чем (файл не найден: %s)' % prezhnij
    if p == 0:
        return False, 'прежняя модель — пустой файл, сравнить не с чем'
    if n * 100 > p * (100 + MAKS_PRIROST_PROC):
        return False, 'новая модель на %s %% тяжелее прежней (%d Б против %d Б), допустимо не больше +%d %%' % (('%.1f' % ((n - p) * 100 / p)).replace('.', ','), n, p, MAKS_PRIROST_PROC)
    return True, 'ОК: новая %d Б (%s), прежняя %d Б, разница %s %%' % (n, _mb(n), p, ('%+.1f' % ((n - p) * 100 / p)).replace('.', ','))


def main(argv):
    if len(argv) != 3:
        print('Нужно два файла: vorota_vesa.py <новый.glb> <прежний.glb>')
        return 2
    ok, prichina = proverit(argv[1], argv[2])
    print(prichina if ok else 'НЕЛЬЗЯ: ' + prichina)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
