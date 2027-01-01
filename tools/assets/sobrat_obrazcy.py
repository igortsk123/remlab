"""Z3473 (p21): собрать образцы букле и шенилла, проверить, записать карты и паспорт-v2 (копию паспорта Z3403 с добавленными образцами).
python -I -B sobrat_obrazcy.py <паспорт Z3403 .json> <выход>
Паспорт Z3403 только читается. Карты (albedo, normal, rough PNG) — в <выход>/karty/, предпросмотр кадра вблизи — <выход>/kadry/, паспорт-v2 — <выход>/passport-biblioteki-materialov-v2.json."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import generator_tkani as G  # noqa: E402
from PIL import Image  # noqa: E402

# итог просмотра плоского кадра вблизи (p21, 31.12): букле, шенилл, велюр — мягкая правдоподобная фактура; мех — после четырёх попыток (v1…v3 «лапша») v4 = короткий кудрявый плотный ворс типа «тедди»; длинношёрстный не покрыт
GLAZA = {'букле': 'prinyato', 'шенилл': 'prinyato', 'велюр': 'prinyato', 'мех': 'prinyato'}

SEMENA = {'moloko': 21, 'svetlo-seryj': 22, 'temnyj': 23}


def main():
    src, out = sys.argv[1], sys.argv[2]
    pas = json.load(open(src, encoding='utf-8'))
    os.makedirs(os.path.join(out, 'kadry'), exist_ok=True)
    novye = []
    tsv = ['id\tklass\tnejtral\tstatus\tzerno_sko_L\tnizkie_chastoty\tshum\tshov\tprichiny']
    for kl, lat in (('букле', 'boucle'), ('шенилл', 'chenille'), ('велюр', 'velour'), ('мех', 'fur')):
        for nj in ('moloko', 'svetlo-seryj', 'temnyj'):
            imya = 'gen_%s_%s' % (lat, nj)
            o = G.sobrat(kl, seed=SEMENA[nj], nejtral=nj)
            ok, m, pr = G.proverit(o)
            p = G.pasport_obraztsa(o, ok, m, pr, imya, glaza=GLAZA[kl])
            novye.append(p)
            G.zapisat(o, os.path.join(out, 'karty'), imya)
            k = G.predprosmotr(o, 1024)
            for az, im in zip((0, 90), k):
                Image.fromarray(im).resize((640, 640), Image.LANCZOS).save(os.path.join(out, 'kadry', '%s-svet%d.png' % (imya, az)))
            tsv.append('\t'.join([imya, kl, nj, p['status'], str(m['zerno_sko_L']), str(m['dolya_nizkih_chastot']), str(m['dolya_shuma']), str(m['shov']), '; '.join(pr)]))
            print(tsv[-1], flush=True)
    chisl = {kl: sum(1 for p in novye if p['klass'] == kl and p['status'] == 'GODEN') for kl in G.KLASSY}
    pas2 = dict(pas)
    pas2['versiya'] = pas['versiya'] + '+z3473-1'
    pas2['obrazcy'] = list(pas['obrazcy']) + novye
    prof = dict(pas.get('profili', {}))
    if 'шенилл' in prof:
        prof['шенилл'] = dict(prof['шенилл'], obrazcov_v_biblioteke=len([p for p in novye if p['klass'] == 'шенилл']),
                              status='ЕСТЬ_ОБРАЗЦЫ_ПРОЦЕДУРНЫЕ' if chisl['шенилл'] else 'NET_OBRAZCOV',
                              kak_zapolnit='образцы построены процедурно (generator_tkani.py z3473-1); проверка кадром на модели — этап II (proverka_kadrami=ne_vypolnena)')
    prof['букле'] = {'klass': 'букле', 'obrazcov_v_biblioteke': len([p for p in novye if p['klass'] == 'букле']),
                     'status': 'ЕСТЬ_ОБРАЗЦЫ_ПРОЦЕДУРНЫЕ' if chisl['букле'] else 'NET_OBRAZCOV',
                     'opisanie': 'мягкие завитки и разомкнутые петли толстой нити по всей поверхности', 'trebovaniya': {'metallic': 0.0, 'roughness': [0.7, 1.0], 'zerno_sko_L_min': G.ZERNO_MIN['букле'], 'krupnyj_risunok': False},
                     'istochnik_trebovanij': 'Z3403 ZERNO_MIN; Астра §R08/R09'}
    pas2['profili'] = prof
    json.dump(pas2, open(os.path.join(out, 'passport-biblioteki-materialov-v2.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    open(os.path.join(out, 'obrazcy-z3473.tsv'), 'w', encoding='utf-8').write('\n'.join(tsv) + '\n')
    print('goden', chisl, 'obrazcov v passporte', len(pas2['obrazcy']))


if __name__ == '__main__':
    main()
