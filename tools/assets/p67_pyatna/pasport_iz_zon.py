"""Z3190: ВРЕМЕННЫЙ паспорт-заглушка для проб, пока нет паспортов p7 (Z3199): цветовые зоны атласа → детали с uv_mask. Материал деталей НЕ угадывается:
его задаёт вызывающий (--material), в evidence стоит пометка «заглушка p21». Настоящий выбор материала — только из паспорта p7.
  python3 -I -B pasport_iz_zon.py nNN вход.glb папка --material rogozhka [--zon-ne-trogat z0,z3]"""
import json
import os
import sys

import cv2

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zerno_ostrova as Z  # noqa: E402


def main():
    nid, glb, papka = sys.argv[1:4]
    material = sys.argv[sys.argv.index('--material') + 1] if '--material' in sys.argv else 'fabric'
    ne = sys.argv[sys.argv.index('--zon-ne-trogat') + 1].split(',') if '--zon-ne-trogat' in sys.argv else []
    os.makedirs(papka, exist_ok=True)
    a, own, T, zam = Z.maski_modeli(glb, nid, os.environ.get('W', '/mnt/a2/n41k/n60'))
    parts = []
    for did, m in sorted(own.items()):
        for zn, zm in Z.zony(a, m).items():
            pid = '%s_%s' % (did, zn)
            p = os.path.join(papka, '%s-%s.png' % (nid, pid))
            cv2.imwrite(p, zm.astype('uint8') * 255)
            kl = 'ne_trogat' if zn in ne else 'pravit'
            parts.append({'part_id': pid, 'role': 'цветовая зона атласа', 'material': 'chrome' if kl == 'ne_trogat' else material, 'evidence': ['заглушка p21: зона по цвету, материал задан вызывающим'],
                          'texture_required': kl == 'pravit', 'texture_source': 'keep', 'tone_source': 'keep', 'protected_from': [], 'status': 'zaglushka', 'uv_mask': p})
    json.dump({'product_id': nid, 'input_sha256': Z.sha16(glb), 'pack_sha256': '', 'rules_version': 'zaglushka-p21', 'parts': parts}, open(os.path.join(papka, '%s.parts.json' % nid), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('деталей', len(parts))


if __name__ == '__main__':
    main()
