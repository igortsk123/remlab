"""План v3 № 5 «Normal/AO» (T-20261212-08, совет 296 п. 2): карты нормалей и затенения Comfy-шаблон уже кладёт в GLB (ApplyTextureToMesh 210), а теряются они на НАШЕЙ упаковке для сайта:
`runtime_mesh.optimise` оставляет карты материала только при метке `remlab_stage=08-material` в GLB (rt-weight.json:material.stage_mark), у Comfy-GLB метки нет. 0 генераций, 0 долл.
Здесь — перепаковка тем же `runtime_mesh.build_light` (лестница веса ≤ 5 МБ, P-040), но с правилом БЕЗ требования метки (`stage_mark` убран ≡ `drop_mr=False`): что в итоге — размер, какие карты остались, их сторона.
Боевое правило и код упаковки не меняются. Выход — копии `<имя>.keep.glb` (с картами) и `<имя>.drop.glb` (как сейчас) в --out, строки в stdout.
    python tools/scout/konveyer/repack_karty.py --out ПАПКА glb [glb ...]"""
import argparse
import copy
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'assets'))

import runtime_mesh as RM  # noqa: E402


def karty(path):
    js, _b = RM.parse_glb(open(path, 'rb').read())
    got = {}
    for m in js.get('materials', []):
        pbr = m.get('pbrMetallicRoughness', {})
        for nm, d in (('base', pbr.get('baseColorTexture')), ('mr', pbr.get('metallicRoughnessTexture')), ('normal', m.get('normalTexture')), ('ao', m.get('occlusionTexture'))):
            if d is not None:
                got[nm] = got.get(nm, 0) + 1
    return got, len(js.get('images', []))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('glb', nargs='+')
    ap.add_argument('--out', required=True)
    a = ap.parse_args(argv)
    os.makedirs(a.out, exist_ok=True)
    rule = RM.weight_rule()
    rule_keep = copy.deepcopy(rule)
    rule_keep.setdefault('material', {})['keep'] = True
    rule_keep['material'].pop('stage_mark', None)                 # без требования метки этапа 08 (≡ drop_mr=False)
    size, quality = int(rule['texture']['size']), int(rule.get('quality', 82))
    print('файл\tисходник_МБ\tкак\tитог_МБ\tкарты\tкартинок\tступень')
    for g in a.glb:
        g = os.path.expanduser(g)
        base = os.path.basename(g)[:-4]
        src = open(g, 'rb').read()
        sk, si = karty(g)
        for kak, rl in (('drop (как сейчас)', rule), ('keep (drop_mr=False)', rule_keep)):
            dst = os.path.join(a.out, f"{base}.{'keep' if rl is rule_keep else 'drop'}.glb")
            res = RM.build_light(src, dst, size, quality, 0.0, True, rl)
            if os.path.exists(dst):
                kk, ni = karty(dst)
                print(f"{base[:48]}\t{len(src) / 1048576:.1f}\t{kak}\t{os.path.getsize(dst) / 1048576:.2f}\t{kk}\t{ni}\t{(res.get('tried') or [{}])[-1].get('step')} ok={res['ok']}", flush=True)
            else:
                print(f"{base[:48]}\t{len(src) / 1048576:.1f}\t{kak}\tнет файла (kind={res.get('kind')}, проб: {res.get('probs')})\t-\t-\t{(res.get('tried') or [{}])[-1]}", flush=True)
        print(f"  в исходнике карты: {sk}, картинок {si}", flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
