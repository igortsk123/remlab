"""Z3484: два теста на мутации приёмки p21 (P1, P4) к сверке входа с манифестом — отдельным файлом, чтобы test_sborshchik_z3484.py остался байт в байт.
P1: sha сверяется по всем 16 знакам, а не по первым 8. P4: --pid без цифр — это товар 0 («нет товара»), а не «1» и не любой другой.
Запуск: python -I -B tools/assets/p67_sborshchik/test_manifest_vhod_p21.py (numpy, pillow с AVIF). Номера товаров — только здесь."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
import sborshchik_glb_z3484 as S  # noqa: E402
import test_sborshchik_z3484 as T  # noqa: E402  (фикстуры: вход, папка, конфиг, готовые слои)


def _manifest_t1(d, znach_1, baza):
    """Манифест с единственным товаром 1 (колонки n, baza_bajt и колонка последней допустимой версии)."""
    p = os.path.join(d, 'manifest-p21.tsv')
    open(p, 'w', encoding='utf-8').write('\t'.join(['n', 'baza_bajt', S.KOLONKA_POSLEDNYAYA]) + '\n' + '\t'.join(['1', str(baza), znach_1]) + '\n')
    return p


def test_p1_sha_sveryaetsya_po_vsem_16_znakam():
    data = T.vhod()
    d = T.papka()
    nastoyashij = S.sha(data)[:16]
    hvost_chuzhoj = nastoyashij[:8] + ('0' if nastoyashij[8] != '0' else '1') + nastoyashij[9:]      # первые 8 знаков те же, девятый другой
    assert hvost_chuzhoj[:8] == nastoyashij[:8] and hvost_chuzhoj != nastoyashij
    znach = 'gotovo1230:%d:%s:/x/n16.glb' % (len(data), hvost_chuzhoj)                              # размер тот же, sha отличается только в хвосте
    p = T._manifest(d, znach)
    assert 'не последняя допустимая версия' in S.svesti_vhod_s_manifestom(data, p, 16)
    znach_verno = 'gotovo1230:%d:%s:/x/n16.glb' % (len(data), nastoyashij)
    assert S.svesti_vhod_s_manifestom(data, T._manifest(d, znach_verno), 16) is None                # контроль: целый sha проходит


def test_p4_pid_bez_cifr_eto_tovar_0_a_ne_tovar_1():
    data = T.vhod()
    d = T.papka()
    staroe = S.HERE
    S.HERE = d                                                                        # выход — внутри «p67/» этого теста
    try:
        glbp = os.path.join(d, 'vhod.glb')
        open(glbp, 'wb').write(data)
        konf_p = os.path.join(d, 'konf.json')
        json.dump({k: v for k, v in T.KONF.items() if not k.startswith('_')}, open(konf_p, 'w', encoding='utf-8'), ensure_ascii=False)
        verno_dlya_1 = 'gotovo1230:%d:%s:%s' % (len(data), S.sha(data)[:16], glbp)                  # товар 1 в манифесте — ровно этот вход
        man = _manifest_t1(d, verno_dlya_1, len(data) * T.BAZA_MN)
        assert S.svesti_vhod_s_manifestom(data, man, 1) is None                                    # контроль: для товара 1 вход «тот»
        for pid in ('nXY', 'abc', ''):
            out = os.path.join(d, 'out-' + (pid or 'pusto'))
            rc = S.main(['--glb', glbp, '--manifest', man, '--pid', pid, '--out', out, '--imya', 'x', '--konfig', konf_p])
            rep = json.load(open(os.path.join(out, 'x-sborka.json'), encoding='utf-8'))
            assert rc == 1 and rep['status'] == 'ВХОД_НЕ_ПОСЛЕДНИЙ' and 'нет товара 0' in rep['prichina'], (pid, rc, rep.get('status'), rep.get('prichina'))
            assert not os.path.exists(os.path.join(out, 'x.glb'))
    finally:
        S.HERE = staroe


if __name__ == '__main__':
    k = 0
    for nm, f in sorted(globals().items()):
        if nm.startswith('test_p') and callable(f):
            f()
            print('ok', nm)
            k += 1
    print('# тестов', k)
