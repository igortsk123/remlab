"""Шаг forma не теряет модель, о которой уже есть слово человека (директор 16.12, стул 127484: пересчёт переписал `glb_forma_glazom.glb`, «годен» остался без файла).
Решённая человеком модель (itogi, kto директор/владелец, по sha) перед записью откладывается в `prezhnyaya-model/<N>/` и пишется в журнал. Без сети и настоящих моделей."""
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))
for p in (ROOT, os.path.join(ROOT, 'tools', 'scout'), os.path.join(ROOT, 'tools', 'scout', 'konveyer')):
    sys.path.insert(0, p)
from tools.scout.konveyer import kontrakt as K  # noqa: E402
from tools.scout.konveyer import reshenie_cheloveka as RC  # noqa: E402
from tools.scout.konveyer import shag_forma as F  # noqa: E402

N = '112923:2222222222222222'
STARAYA, NOVAYA = b'staraya-model' * 40, b'novaya-model' * 50


def nastrojka(tmp_path, *stroki):
    (tmp_path / 'itogi.jsonl').write_text(''.join(json.dumps(z, ensure_ascii=False) + '\n' for z in stroki), encoding='utf-8')
    n = {'shtatnaya': str(tmp_path / 'stranica'), 'konvejery': [{'klyuch': 'k1', 'itogi': [str(tmp_path / 'itogi.jsonl')]}]}
    (tmp_path / 'konvejery.json').write_text(json.dumps(n), encoding='utf-8')
    return str(tmp_path / 'konvejery.json')


def tovar_s_faylom(tmp_path, imya, chto):
    papka = tmp_path / 'tovar'
    papka.mkdir(exist_ok=True)
    (papka / imya).write_bytes(chto)
    return types.SimpleNamespace(nomer=N, papka=str(papka), fayly={}), str(papka / imya)


def kontekst():
    return types.SimpleNamespace(dop={'put_shagov': '/x/shagi.json'})


def test_reshennaya_model_otkladyvaetsya_i_pishetsya_v_zhurnal(tmp_path, monkeypatch):
    tovar, put = tovar_s_faylom(tmp_path, 'glb_forma_glazom.glb', STARAYA)
    monkeypatch.setattr(RC.SK, 'NASTROJKA', nastrojka(tmp_path, {'nomer': N, 'itog': 'годен', 'kto': 'директор', 'sha_glb': RC._sha(put), 'glb': put}))
    [zapis] = F.sohranit_reshennye(tovar, kontekst())
    kopiya = os.path.join(tovar.papka, 'prezhnyaya-model', '1', 'glb_forma_glazom.glb')
    assert zapis['kto'] == 'директор' and zapis['vid'] == 'ok' and zapis['sha'] == RC._sha(put) and zapis['papka'] == 'prezhnyaya-model/1'
    assert open(kopiya, 'rb').read() == STARAYA and not os.path.exists(kopiya + '.chast')
    zhurnal = open(os.path.join(tovar.papka, 'prezhnyaya-model', 'zhurnal.txt'), encoding='utf-8').read()
    assert RC._sha(put) in zhurnal and 'директор' in zhurnal and zhurnal.count('\n') == 1
    assert F.sohranit_reshennye(tovar, kontekst()) == []                 # тот же sha — повтор копий не плодит
    assert sorted(os.listdir(os.path.join(tovar.papka, 'prezhnyaya-model'))) == ['1', 'zhurnal.txt']


def test_bez_slova_cheloveka_i_chuzhoe_slovo_ne_otkladyvayutsya(tmp_path, monkeypatch):
    tovar, put = tovar_s_faylom(tmp_path, 'glb_postavlen.glb', STARAYA)
    # решение о другой модели, строка программы вместо человека и «на проверке» — не повод откладывать
    monkeypatch.setattr(RC.SK, 'NASTROJKA', nastrojka(tmp_path, {'nomer': N, 'itog': 'годен', 'kto': 'директор', 'sha_glb': 'f' * 12},
                                                       {'nomer': N, 'itog': 'годен', 'kto': 'программа', 'sha_glb': RC._sha(put)}))
    assert F.sohranit_reshennye(tovar, kontekst()) == []
    assert not os.path.exists(os.path.join(tovar.papka, 'prezhnyaya-model'))


def test_run_formy_ne_perepisyvaet_reshennuyu_model_bez_sleda(tmp_path, monkeypatch):
    '''Через настоящий `run`: форма пишет кандидат на то же место — прежний файл с решением к этому времени уже лежит в prezhnyaya-model.'''
    tovar, put = tovar_s_faylom(tmp_path, 'glb_forma_glazom.glb', STARAYA)
    tovar = K.Tovar(nomer=N, papka=tovar.papka, fayly={'glb_syroy': put, 'rgba': put})
    monkeypatch.setattr(RC.SK, 'NASTROJKA', nastrojka(tmp_path, {'nomer': N, 'itog': 'годен', 'kto': 'владелец', 'sha_glb': RC._sha(put), 'glb': put}))
    import tools.scout.konveyer.kodom as KD
    monkeypatch.setattr(KD, 'est', lambda t: False)
    monkeypatch.setattr(F, '_rules', lambda k: {'ploskie_roli': ()})
    monkeypatch.setattr(F, 'kartochka', lambda t, k: {'role': 'стул', 'card_cm': [60, 80, 60]})

    def vypolnit(src, rgba, dst, kar, R, force_level=False, hran=None):
        with open(os.path.join(os.path.dirname(dst), 'glb_forma_glazom.glb'), 'wb') as f:       # как настоящая форма: кандидат глазу — на то же имя
            f.write(NOVAYA)
        return F.NE_PROVERENO, 'глазом: углы', {'glazom': ['углы']}
    monkeypatch.setattr(F, 'vypolnit', vypolnit)
    monkeypatch.setattr(F, 'postavlennyj', lambda *a, **k: None)
    for imya in ('vertikal_korpusa', 'proverka_naklona', 'proverka_sverhu', 'proverka_krivo', 'proverka_reek'):
        monkeypatch.setattr(F, imya, lambda *a, **k: None)
    monkeypatch.setattr(F.K, 'otmetit_net_klyucha', lambda *a, **k: None)
    rez = F.run(tovar, kontekst())
    assert open(put, 'rb').read() == NOVAYA                                                      # пересчёт файл переписал, как и раньше
    kopiya = os.path.join(tovar.papka, 'prezhnyaya-model', '1', 'glb_forma_glazom.glb')
    assert open(kopiya, 'rb').read() == STARAYA                                                  # а прежний цел
    assert rez.chisla['prezhnyaya_model'][0]['kto'] == 'владелец' and rez.status == K.STATUSY[2]
