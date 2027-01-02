"""Мост «принятый человеком файл к1 → склад → реестр мешей» (Z203, a12 №7 для a5; проект a9 Z197/Z200).

Правила (все — общие, не «товар такой-то»):
  * «принято» — ТОЛЬКО решение человека (директор|владелец) на ИТОГОВЫЙ файл (`itog.sha_glb`); оценки программы (цвет, форма) не бракуют — идут в предупреждения;
  * файл на диске целый: sha256 = `itog.sha_glb`, заголовок GLB верный;
  * размеры — из карточки магазина (паспорт к1 их не даёт: у шкафа Ш/Г там перепутаны);
  * хеш фото — текущего фото магазина, но только если вырезка сделана с него (адрес известен и совпал; не записан — предупреждение);
  * у к1 свой `pipeline` (`k1v1`): тот же ключ ревизии, что у боевой Hunyuan (`v1`), молча затёр бы её;
  * мост НИЧЕГО не пишет в базу: даже «записать на склад» — только по явному вызову, а сухой прогон не пишет ничего.
"""
from __future__ import annotations

import hashlib
import json
import os

from tools.scout.konveyer import most_reestr as M

NOMER = '112923:555'
SHA_FOTO = 'ab' * 32            # текущее фото магазина (product_photo_current.source_sha)
ADRES = 'https://cdn0.divan.ru/img/v1/AAA/rs:fit:800:600:1:1:ce:0:0/g:ce:0:0/bg:ffffff/q:85/czM6Ly9kaXZhbi9wcm9kdWN0LzU4MDIzODgucG5n.jpg'
ADRES_ORIGINAL = 'https://cdn0.divan.ru/img/v1/AAA/czM6Ly9kaXZhbi9wcm9kdWN0LzU4MDIzODgucG5n.png'
KARTOCHKA = {'w_cm': 80.0, 'd_cm': 41.0, 'h_cm': 82.0, 'cat_role': 'комод', 'image_url_hd': ADRES, 'mesh_required': True}
FOTO = {'url': ADRES, 'sha': SHA_FOTO}
CHELOVEK_OK = {'vid': 'ok', 'kto': 'директор', 'pochemu': 'годен, как на фото', 'stroka': {'itog': 'годен', 'kto': 'директор'}}


def _glb(n: int = 200) -> bytes:
    """Минимальный GLB по заголовку: магия, версия 2, длина = размеру файла."""
    return b'glTF' + (2).to_bytes(4, 'little') + (12 + n).to_bytes(4, 'little') + b'\x07' * n


def _papka(tmp_path, nomer=NOMER, itog='gotovo', put='odno', foto_url=None, glb=None, shagi_dop=()):
    d = tmp_path / 'k1' / nomer.replace(':', '_')
    d.mkdir(parents=True)
    data = _glb() if glb is None else glb
    (d / 'glb.glb').write_bytes(data)
    sha = hashlib.sha256(data).hexdigest()
    vhod = {'foto': ['c' * 64], 'maska': 'c' * 64, 'istochnik': 'vyrezki-mcp', 'razmery': {'sh': 60.0, 'g': 177.0, 'v': 220.0, 'istochnik': 'карточка'}}
    if foto_url:
        vhod['foto_url'] = foto_url
    pas = {'skhema': 1, 'nomer': nomer, 'versiya_koda': 'd2da3deb4670', 'vhod': vhod, 'put': {'put': put},
           'gen': {'seed': 42, 'graf_sha': 'd4a0' * 16, 'vetka': 'pixal3d-tex/comfy'},
           'shagi': [{'imya': 'gen', 'status': 'proshla', 'vyhod': {'glb_syroy': ['glb_syroy.glb', 'e' * 64]}},
                     {'imya': 'upak', 'status': 'proshla', 'vyhod': {'glb': ['glb.glb', sha]}}, *shagi_dop],
           'itog': {'status': itog, 'prichina': '' if itog == 'gotovo' else 'цвет не прошёл', 'sha_glb': sha}}
    (d / 'pasport.json').write_text(json.dumps(pas, ensure_ascii=False), encoding='utf-8')
    return str(d), pas, data, sha


def _naiti(otvet):
    return lambda klyuch, nomer, puti: otvet


def _reshit(tmp_path, kart=KARTOCHKA, foto=FOTO, naiti=CHELOVEK_OK, **kw):
    papka, pas, data, sha = _papka(tmp_path, **kw)
    return M.reshit(papka, pas, kart, foto, naiti=_naiti(naiti)), papka, pas, data, sha


# ───────────── «принято» — только слово человека на итоговый файл ─────────────
def test_prinyato_chelovekom_dayot_zapis(tmp_path):
    r, papka, pas, data, sha = _reshit(tmp_path, foto_url=ADRES_ORIGINAL)
    assert r['prinyato'] is True and r['prichiny'] == []
    z = r['zapis']
    assert z['sku'] == NOMER and z['pipeline_version'] == 'k1v1' and z['origin'] == 'konveyer-k1' and z['status'] == 'accepted'
    assert z['glb_sha256'] == sha and z['seed'] == 42 and z['role'] == 'комод'
    assert z['input']['input_hash'] == SHA_FOTO[:16]            # хеш текущего фото магазина — по нему привязка сверяет «то же фото»
    assert z['input']['cutout_sha256'] == 'c' * 64                # а хеш вырезки к1 — отдельно, ничего не теряем
    assert z['input']['dims_cm'] == {'w': 80.0, 'd': 41.0, 'h': 82.0}
    assert z['input']['foto_osnovanie'] == 'adres'
    assert z['reshenie'] == {'kto': 'директор', 'pochemu': 'годен, как на фото'}
    assert z['istochnik']['pasport'].endswith('pasport.json') and z['istochnik']['versiya_koda'] == 'd2da3deb4670'


def test_bez_resheniya_cheloveka_ne_prinyato_i_ne_brak(tmp_path):
    r = _reshit(tmp_path, naiti=None)[0]
    assert r['prinyato'] is False and r['prichiny'] == ['net_resheniya_cheloveka']
    assert r['zapis'] is None and not any('brak' in p for p in r['prichiny'])      # «нет слова» — не «брак»: бракует только человек


def test_chelovek_skazal_brak_ili_proverka_ne_prinyato(tmp_path):
    for vid in ('brak', 'proverka', '?'):
        r = _reshit(tmp_path / vid, naiti={**CHELOVEK_OK, 'vid': vid})[0]
        assert r['prinyato'] is False and r['prichiny'] == ['chelovek_ne_prinyal:' + vid]


def test_reshil_ne_chelovek_ne_prinyato(tmp_path):
    r = _reshit(tmp_path, naiti={**CHELOVEK_OK, 'kto': 'программа'})[0]
    assert r['prinyato'] is False and r['prichiny'] == ['reshil_ne_chelovek:программа']


def test_reshenie_sprashivaetsya_o_konkretnom_itogovom_fajle(tmp_path):
    papka, pas, data, sha = _papka(tmp_path)
    videl = []
    M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=lambda k, n, puti: videl.append((k, n, [os.path.basename(p) for p in puti])) or CHELOVEK_OK)
    assert videl == [('k1', NOMER, ['glb.glb'])]                    # о форме или сырой модели решение не переносится


def test_programma_ne_brakuet_cvet_i_forma_tolko_predupr(tmp_path):
    dop = [{'imya': 'cvet', 'status': 'ne_proshla', 'vyhod': {}}, {'imya': 'forma', 'status': 'ne_provereno', 'vyhod': {}}]
    r = _reshit(tmp_path, foto_url=ADRES_ORIGINAL, shagi_dop=dop)[0]
    assert r['prinyato'] is True
    assert 'shag_cvet:ne_proshla' in r['predupr'] and 'shag_forma:ne_provereno' in r['predupr']


# ───────────── файл ─────────────
def test_itog_ne_gotovo_net_fajla_prinyatogo(tmp_path):
    r = _reshit(tmp_path, itog='ne_gotovo')[0]
    assert r['prinyato'] is False and r['prichiny'][0].startswith('net_gotovogo_fajla')


def test_fajl_podmenen_posle_gotovo(tmp_path):
    papka, pas, data, sha = _papka(tmp_path)
    (tmp_path / 'k1' / NOMER.replace(':', '_') / 'glb.glb').write_bytes(_glb(300))
    r = M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=_naiti(CHELOVEK_OK))
    assert r['prinyato'] is False and r['prichiny'][0].startswith('net_gotovogo_fajla')


def test_ne_glb_ne_prinyato(tmp_path):
    r = _reshit(tmp_path, glb=b'not a glb at all' * 20)[0]
    assert r['prinyato'] is False and 'fajl_ne_glb' in r['prichiny']


def test_ne_odno_foto_ne_prinyato(tmp_path):
    r = _reshit(tmp_path, put='mv')[0]
    assert r['prinyato'] is False and 'ne_odno_foto' in r['prichiny']


# ───────────── размеры — только из карточки ─────────────
def test_razmery_ne_iz_pasporta(tmp_path):
    z = _reshit(tmp_path, foto_url=ADRES_ORIGINAL)[0]['zapis']
    assert z['input']['dims_cm'] == {'w': 80.0, 'd': 41.0, 'h': 82.0}      # в паспорте 60×177×220 — не берём


def test_net_kartochki(tmp_path):
    r = _reshit(tmp_path, kart=None)[0]
    assert r['prinyato'] is False and r['prichiny'] == ['net_kartochki']


def test_net_razmera_v_kartochke(tmp_path):
    for k in ('w_cm', 'd_cm', 'h_cm'):
        r = _reshit(tmp_path / k, kart={**KARTOCHKA, k: None})[0]
        assert r['prinyato'] is False and r['prichiny'] == ['net_razmerov_kartochki:' + k[0]]


# ───────────── фото ─────────────
def test_net_foto_magazina(tmp_path):
    r = _reshit(tmp_path, foto=None)[0]
    assert r['prinyato'] is False and r['prichiny'] == ['net_foto_magazina']


def test_foto_izmenilos_adres_vyrezki_ne_tot(tmp_path):
    r = _reshit(tmp_path, foto_url='https://cdn0.divan.ru/img/v1/BBB/other-picture.png')[0]
    assert r['prinyato'] is False and r['prichiny'] == ['foto_izmenilos']


def test_adres_vyrezki_ne_zapisan_prinyato_s_predupr(tmp_path):
    r = _reshit(tmp_path)[0]
    assert r['prinyato'] is True and 'foto_adres_ne_zapisan' in r['predupr']
    assert r['zapis']['input']['foto_osnovanie'] == 'po_dogovoru_image_url_hd'


def test_adres_sravnivaetsya_po_imeni_kartinki():
    assert M.adres_odin(ADRES, ADRES_ORIGINAL)                       # ужатая копия и оригинал — одна картинка
    assert M.adres_odin('https://a/x/y%20z.jpeg?v=1', 'https://b/q/y z.png')
    assert not M.adres_odin(ADRES, 'https://cdn0.divan.ru/img/v1/AAA/other.png')
    assert not M.adres_odin('', ADRES) and not M.adres_odin(None, None)


# ───────────── склад на диске (не база) ─────────────
def test_na_sklad_kladet_fajl_i_manifest_kak_u_hunyuan(tmp_path):
    r, papka, pas, data, sha = _reshit(tmp_path, foto_url=ADRES_ORIGINAL)
    sklad = tmp_path / 'sklad'
    kuda = M.na_sklad(str(sklad), r['zapis'], os.path.join(papka, 'glb.glb'))
    assert kuda == str(sklad / NOMER.replace(':', '_') / ('k1-' + sha[:12]))
    assert open(os.path.join(kuda, 'model.glb'), 'rb').read() == data
    assert open(os.path.join(kuda, 'sha256.txt')).read().split()[0] == sha
    man = json.load(open(os.path.join(kuda, 'manifest.json'), encoding='utf-8'))
    assert man['sku'] == NOMER and man['job_id'] == 'k1-' + sha[:12] and man['seed'] == 42
    assert man['input']['input_hash'] == SHA_FOTO[:16] and man['input']['dims_cm']['h'] == 82.0
    assert man['registry_pipeline'] == 'k1v1' and man['registry_origin'] == 'konveyer-k1' and man['registry_status'] == 'accepted'
    assert man['glb_sha256'] == sha


def test_na_sklad_povtor_bez_izmeneniya_i_bez_podmeny(tmp_path):
    r, papka, pas, data, sha = _reshit(tmp_path, foto_url=ADRES_ORIGINAL)
    sklad = str(tmp_path / 'sklad')
    a = M.na_sklad(sklad, r['zapis'], os.path.join(papka, 'glb.glb'))
    b = M.na_sklad(sklad, r['zapis'], os.path.join(papka, 'glb.glb'))
    assert a == b
    open(os.path.join(a, 'model.glb'), 'wb').write(b'broken')        # на складе файл испорчен — молча не затираем
    try:
        M.na_sklad(sklad, r['zapis'], os.path.join(papka, 'glb.glb'))
    except ValueError as e:
        assert 'sha' in str(e)
    else:
        raise AssertionError('испорченный файл на складе перезаписан молча')


def test_na_sklad_ne_kopiruet_esli_sha_fajla_ne_ta(tmp_path):
    r, papka, pas, data, sha = _reshit(tmp_path, foto_url=ADRES_ORIGINAL)
    drugoj = tmp_path / 'drugoj.glb'
    drugoj.write_bytes(_glb(999))
    try:
        M.na_sklad(str(tmp_path / 'sklad'), r['zapis'], str(drugoj))
    except ValueError:
        assert not (tmp_path / 'sklad').exists()
    else:
        raise AssertionError('положили не тот файл, который принял человек')


def test_suhoj_progon_nichego_ne_pishet(tmp_path):
    papka, pas, data, sha = _papka(tmp_path)
    do = sorted(os.listdir(tmp_path))
    strok = M.tablica([M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=_naiti(CHELOVEK_OK))])
    assert strok and NOMER in strok[0] and sorted(os.listdir(tmp_path)) == do


def test_tablica_pokazyvaet_prichinu_otkaza(tmp_path):
    papka, pas, data, sha = _papka(tmp_path)
    t = '\n'.join(M.tablica([M.reshit(papka, pas, None, FOTO, naiti=_naiti(None))]))
    assert 'net_resheniya_cheloveka' in t and 'net_kartochki' in t and 'не принято' in t


def test_modul_ne_pishet_v_bazu():
    """Мост даёт файлы на диске; в БД их вносит `ingest_registry` отдельным шагом и по слову директора."""
    src = open(M.__file__, encoding='utf-8').read().lower()
    for zapret in ('insert into', 'update ', 'delete from', 'drop table', 'commit;'):
        assert zapret not in src
    assert 'begin read only' in src      # чтение карточки и фото — только так


# ───────────── реестр: к1 не затирает боевую Hunyuan ─────────────
def test_ingest_registry_chitaet_sklad_k1_so_svoim_pipeline(tmp_path):
    from tools.scout.salad import ingest_registry as IR
    r, papka, pas, data, sha = _reshit(tmp_path, foto_url=ADRES_ORIGINAL)
    sklad = str(tmp_path / 'sklad')
    M.na_sklad(sklad, r['zapis'], os.path.join(papka, 'glb.glb'))
    gens, no_model, neob = IR.scan(sklad, {})
    assert len(gens) == 1 and not no_model and not neob
    g = gens[0]
    assert g['pipeline'] == 'k1v1' and g['origin'] == 'konveyer-k1' and g['status'] == 'accepted'
    assert g['revision_key'] == f'{NOMER}|{SHA_FOTO[:16]}|k1v1'
    assert g['generation_key'] == f'{NOMER}|{SHA_FOTO[:16]}|k1v1|42|{sha[:8]}'
    assert g['glb_sha'] == sha[:16]
    sql = IR.build_sql(gens, [])
    assert "'k1v1'" in sql and "'konveyer-k1'" in sql and "'accepted'" in sql
    assert "'v1'" not in sql                                       # ни поколение, ни ревизия не получают ключ боевой Hunyuan


def test_ingest_registry_hunyuan_ne_izmenilsya(tmp_path):
    from tools.scout.salad import ingest_registry as IR
    d = tmp_path / '112923_1' / 'abc'
    d.mkdir(parents=True)
    (d / 'model.glb').write_bytes(_glb())
    (d / 'manifest.json').write_text(json.dumps({'sku': '112923:1', 'job_id': 'abc', 'pipeline_version': 'v2', 'seed': 0, 'input': {'input_hash': 'f' * 16}}), encoding='utf-8')
    g = IR.scan(str(tmp_path), {})[0][0]
    assert g['pipeline'] == 'v1' and g['origin'] == 'salad-pilot' and g['status'] == 'generated'     # `pipeline_version: v2` в манифесте Hunyuan — не ключ реестра
    sql = IR.build_sql([g], [])
    assert "'salad-pilot'" in sql and "'generated'" in sql and 'k1v1' not in sql


def test_ingest_registry_dopolnitelnyj_sklad_po_umolchaniyu_vyklyuchen():
    from tools.scout.salad import ingest_registry as IR
    assert IR.dop_sklady({}) == []
    assert IR.dop_sklady({'INGEST_SRC_EXTRA': ''}) == []
    assert IR.dop_sklady({'INGEST_SRC_EXTRA': '/a/b:/c'}) == ['/a/b', '/c']


# ───────────── ч.5 (ревью Z208): отзыв, номер паспорта, пустой адрес, пути, сбой по номеру, второй файл ─────────────
def _na_sklade(tmp_path):
    r, papka, pas, data, sha = _reshit(tmp_path, foto_url=ADRES_ORIGINAL)
    sklad = str(tmp_path / 'sklad')
    return M.na_sklad(sklad, r['zapis'], os.path.join(papka, 'glb.glb')), sklad, r, papka, sha


def test_otzyv_brak_i_proverka_snimayut_accepted_a_ok_ostavlyaet(tmp_path):
    kuda, sklad, r, papka, sha = _na_sklade(tmp_path)
    assert M.kandidaty_otzyva(sklad, _naiti(CHELOVEK_OK)) == []                         # слово «годен» человека живо — ничего не меняется
    for otvet, status in (({**CHELOVEK_OK, 'vid': 'brak'}, 'owner_reject'), ({**CHELOVEK_OK, 'vid': 'proverka'}, 'replace_needed'),
                          ({**CHELOVEK_OK, 'kto': 'программа'}, 'replace_needed'), (None, 'replace_needed')):
        k = M.kandidaty_otzyva(sklad, _naiti(otvet))
        assert [(x['sku'], x['status']) for x in k] == [(NOMER, status)]
    assert json.load(open(os.path.join(kuda, 'manifest.json'), encoding='utf-8'))['registry_status'] == 'accepted'      # сам расчёт ничего не пишет


def test_otozvat_pishet_status_v_manifest_i_ne_udalyaet_fajl(tmp_path):
    from tools.scout.salad import ingest_registry as IR
    kuda, sklad, r, papka, sha = _na_sklade(tmp_path)
    M.otozvat(sklad, _naiti({**CHELOVEK_OK, 'vid': 'brak', 'pochemu': 'кривой'}))
    man = json.load(open(os.path.join(kuda, 'manifest.json'), encoding='utf-8'))
    assert man['registry_status'] == 'owner_reject' and 'кривой' in man['otzyv'] and os.path.isfile(os.path.join(kuda, 'model.glb'))
    assert IR.scan(sklad, {})[0][0]['status'] == 'owner_reject'                          # реестр увидит отзыв
    assert M.otozvat(sklad, _naiti({**CHELOVEK_OK, 'vid': 'brak'})) == []                # повтор: уже не accepted — второй раз не трогаем


def test_reestr_accepted_iz_manifesta_blokiruyut_tolko_chelovecheskie_statusy():
    """Z314 п.2 (просмотр a9): `accepted` моста к1 задерживают ТОЛЬКО owner_reject/replace_needed того же поколения; machine-статусы (failed/generated/stale) — нет."""
    from tools.scout.salad import ingest_registry as IR
    assert IR.revision_status('replace_needed', 'g1', 'g1', 'accepted', 'konveyer-k1') == 'replace_needed'
    assert IR.revision_status('owner_reject', 'g1', 'g1', 'accepted', 'konveyer-k1') == 'owner_reject'
    for es in ('failed', 'generated', 'stale'):
        assert IR.revision_status(es, 'g1', 'g1', 'accepted', 'konveyer-k1') == 'accepted', es       # принятие человеком не зависает на машинном статусе
    assert IR.revision_status('replace_needed', 'g1', 'g2', 'accepted', 'konveyer-k1') == 'accepted'   # новая модель — чистый лист
    assert IR.revision_status('failed', 'g1', 'g1', 'accepted', 'salad-pilot') == 'accepted'            # прочие происхождения — как раньше
    assert IR.revision_status('generated', 'g1', 'g1', 'generated') == 'generated'
    up = IR._revision_upsert('r', 's', 'h', None, 'accepted', {}, None, None)
    assert "like 'konveyer-%'" not in up and "'owner_reject','replace_needed'" in up


def test_nomer_pasporta_dolzhen_sovpast_s_argumentom(tmp_path):
    papka, pas, data, sha = _papka(tmp_path, foto_url=ADRES_ORIGINAL)
    r = M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=_naiti(CHELOVEK_OK), nomer_arg='112923:999')
    assert r['prinyato'] is False and r['prichiny'][0].startswith('nomer_pasporta_ne_sovpadaet') and '112923:999' in r['prichiny'][0]
    assert M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=_naiti(CHELOVEK_OK), nomer_arg=NOMER)['prinyato'] is True


def test_net_image_url_hd_ne_tiho(tmp_path):
    r = _reshit(tmp_path, kart={**KARTOCHKA, 'image_url_hd': None})[0]                   # адрес вырезки не записан, главной картинки карточки нет
    assert r['prinyato'] is True and 'net_image_url_hd_foto_ne_sverena' in r['predupr'] and 'foto_adres_ne_zapisan' in r['predupr']
    assert 'net_image_url_hd_foto_ne_sverena' in '\n'.join(M.tablica([r]))


def test_sklad_konstanta_bez_tildy_i_dop_sklady_absolyutnye(monkeypatch):
    from tools.scout.salad import ingest_registry as IR
    assert not M.SKLAD.startswith('~') and os.path.isabs(M.SKLAD)
    assert IR.dop_sklady({'INGEST_SRC_EXTRA': '~/x:rel/p:/a'}) == [os.path.expanduser('~/x'), '/a']


def test_vtoroj_prinyatyj_fajl_togo_zhe_tovara_vytesnyaet_pervyj(tmp_path):
    kuda1, sklad, r1, papka1, sha1 = _na_sklade(tmp_path / 'a')
    d = tmp_path / 'b'
    d.mkdir()
    r2, papka2, pas2, data2, sha2 = _reshit(d, foto_url=ADRES_ORIGINAL, glb=_glb(300))
    kuda2 = M.na_sklad(sklad, r2['zapis'], os.path.join(papka2, 'glb.glb'))
    assert kuda1 != kuda2
    assert M.vytesnit(sklad, r2['zapis']) == [kuda1]
    man1 = json.load(open(os.path.join(kuda1, 'manifest.json'), encoding='utf-8'))
    man2 = json.load(open(os.path.join(kuda2, 'manifest.json'), encoding='utf-8'))
    assert man1['registry_status'] == 'replace_needed' and man2['registry_status'] == 'accepted'
    assert M.vytesnit(sklad, r2['zapis']) == []


def test_main_sboj_odnogo_nomera_ne_preryvaet_ostalnyh(tmp_path, monkeypatch, capsys):
    papka, pas, data, sha = _papka(tmp_path, foto_url=ADRES_ORIGINAL)
    monkeypatch.setattr(M, 'iz_bazy', lambda nomera: ({NOMER: KARTOCHKA}, {NOMER: FOTO}))
    monkeypatch.setattr(M, 'RC', type('RC', (), {'naiti': staticmethod(lambda *a, **k: CHELOVEK_OK), '_nastrojka': staticmethod(lambda: {})}))

    def pasporta(nomer, n=None):
        if nomer == '112923:1':
            raise OSError('диск не читается')
        return [os.path.join(papka, 'pasport.json')]
    monkeypatch.setattr(M, 'pasporta', pasporta)
    monkeypatch.setattr(M, 'SKLAD', str(tmp_path / 'pusto'))                          # настоящий склад в тесте не читаем
    assert M.main(['--nomer', '112923:1', '--nomer', NOMER]) == 0
    t = capsys.readouterr().out
    assert 'oshibka_nomera: OSError' in t and 'ПРИНЯТО' in t                         # первый упал — причина в итоге, второй обработан


# ───────────── привязка: кто главнее на одно и то же фото ─────────────
def _rev(pipeline, status='generated', key=None):
    return {'revision_key': key or f'x|ph|{pipeline}', 'sha16': 'ph', 'pipeline': pipeline, 'status': status,
            'origin': 'konveyer-k1' if pipeline.startswith(('k', 'z')) else 'salad-pilot'}


def test_pick_revision_ne_po_alfavitu():
    from tools.scout import room_bindings as RB
    for revs in ([_rev('v1'), _rev('z9', 'accepted')], [_rev('z9', 'accepted'), _rev('v1')]):
        assert RB.pick_revision(revs, lambda r: True)[0]['pipeline'] == 'v1'     # `z9` > `v1` по алфавиту, но конвейер к1 младше боевой Hunyuan


def test_gallery_src_po_umolchaniyu_tolko_hunyuan_i_kavychki():
    from tools.scout import mesh_publish as MP
    h = MP.gallery_src({})
    assert h.endswith('hunyuan21/v2') and MP.gallery_src({'INGEST_SRC_EXTRA': ''}) == h
    assert MP.gallery_src({'INGEST_SRC_EXTRA': '/a b/k1:rel'}) == h + "':/a b/k1'"


def test_pick_revision_boevaya_hunyuan_glavnee_k1():
    from tools.scout import room_bindings as RB
    for revs in ([_rev('v1'), _rev('k1v1', 'accepted')], [_rev('k1v1', 'accepted'), _rev('v1')]):
        rev, had = RB.pick_revision(revs, lambda r: True)
        assert rev['pipeline'] == 'v1' and had                     # порядок списка на выбор не влияет, и не «по алфавиту»


def test_pick_revision_k1_beret_kogda_hunyuan_net_ili_ne_to_foto():
    from tools.scout import room_bindings as RB
    rev, _ = RB.pick_revision([_rev('k1v1', 'accepted')], lambda r: True)
    assert rev['pipeline'] == 'k1v1'
    rev, _ = RB.pick_revision([_rev('v1'), _rev('k1v1', 'accepted')], lambda r: r['pipeline'] == 'k1v1')   # фото Hunyuan устарело
    assert rev['pipeline'] == 'k1v1'


# ───────────── ориентация: склад к1 виден orient_worker только по выключателю ─────────────
def test_orient_worker_dop_sklad_po_umolchaniyu_vyklyuchen():
    import pytest
    pytest.importorskip('numpy')                                           # orient_worker тянет mesh_front (numpy); в job без него — пропуск
    from tools.scout import orient_worker as OW
    assert OW.extra_sklady({}) == [] and OW.extra_sklady({'INGEST_SRC_EXTRA': ''}) == []
    assert OW.extra_sklady({'INGEST_SRC_EXTRA': '/a:/b'}) == ['/a', '/b']


def test_orient_worker_vidit_sklad_k1_tolko_s_vyklyuchatelem(tmp_path, monkeypatch):
    import pytest
    pytest.importorskip('numpy')
    from tools.scout import orient_worker as OW
    r, papka, pas, data, sha = _reshit(tmp_path, foto_url=ADRES_ORIGINAL)
    sklad = str(tmp_path / 'sklad')
    kuda = M.na_sklad(sklad, r['zapis'], os.path.join(papka, 'glb.glb'))
    monkeypatch.setattr(OW, 'SCENE_DIR', str(tmp_path / 'pusto'))         # боевых складов на этой «машине» нет
    monkeypatch.delenv('INGEST_SRC_EXTRA', raising=False)
    assert OW.all_meshes() == []                                           # выкл: ничего не меняется
    monkeypatch.setenv('INGEST_SRC_EXTRA', sklad)
    assert OW.all_meshes() == [os.path.join(kuda, 'model.glb')]
    assert OW.sku_of_glb(OW.all_meshes()[0]) == NOMER                      # товар — по раскладке `<товар>/<задание>/model.glb`, как у Hunyuan


def test_pick_revision_ne_menyaet_vybor_sredi_boevyh():
    from tools.scout import room_bindings as RB
    rev, _ = RB.pick_revision([_rev('v1'), _rev('v2')], lambda r: True)
    assert rev['pipeline'] == 'v2'                                 # как и было: старшая версия конвейера
    rev, _ = RB.pick_revision([_rev('v2', 'owner_reject'), _rev('v1')], lambda r: True)
    assert rev['pipeline'] == 'v1'                                 # годный статус главнее версии


# ───────────── Z337: профиль к5.1 — выключен по умолчанию, свой ключ/pipeline/origin/склад ─────────────
def _k1_obratno():
    M.profil('k1')


def test_profil_k51_vyklyuchen_bez_rubilnika(monkeypatch):
    import pytest
    monkeypatch.delenv('MOST_K51', raising=False)
    with pytest.raises(ValueError):
        M.profil('k51')
    assert (M.KLYUCH, M.PIPELINE, M.ORIGIN) == ('k1', 'k1v1', 'konveyer-k1')      # ничего не сдвинулось
    assert M.main(['--konveyer', 'k51', '--nomer', NOMER]) == 2                    # CLI отказывает до чтения базы


def test_profil_k51_s_rubilnikom_svoj_klyuch_i_sklad(tmp_path, monkeypatch):
    monkeypatch.setenv('MOST_K51', '1')
    try:
        M.profil('k51')
        videl = []
        papka, pas, data, sha = _papka(tmp_path, foto_url=ADRES_ORIGINAL)
        r = M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=lambda k, n, p: videl.append(k) or CHELOVEK_OK)
        assert videl == ['k51'] and r['prinyato'] is True
        z = r['zapis']
        assert z['pipeline_version'] == 'k51v1' and z['origin'] == 'konveyer-k51' and z['istochnik']['konveyer'] == 'k51'
        man = M.manifest(z)
        assert (man['registry_pipeline'], man['registry_origin'], man['registry_status']) == ('k51v1', 'konveyer-k51', 'accepted')
        assert M.SKLAD.endswith('/prinyato/k51') and not M.SKLAD.endswith('/prinyato/k1')
        assert z['job_id'].startswith('k1-')                                       # `orient_k1.sklad_modeli` берёт папки склада по `k1-*`: у к5.1 то же имя задания, склад свой
        assert M.ORIGIN.startswith('konveyer-')                                    # orient_k1, mesh_bind и ch10 берут `konveyer-%`: к5.1 они видят
    finally:
        _k1_obratno()
    assert (M.KLYUCH, M.PIPELINE, M.ORIGIN) == ('k1', 'k1v1', 'konveyer-k1') and M.SKLAD.endswith('/prinyato/k1')


# ───────────── Z453: профиль к2 (K07, «одно фото») — выключен по умолчанию, свой ключ/pipeline/origin/склад ─────────────
def test_profil_k2_vyklyuchen_bez_rubilnika(monkeypatch):
    import pytest
    monkeypatch.delenv('MOST_K2', raising=False)
    monkeypatch.setenv('MOST_K51', '1')                                            # рубильник к5.1 НЕ открывает к2
    with pytest.raises(ValueError) as e:
        M.profil('k2')
    assert 'MOST_K2=1' in str(e.value)
    assert (M.KLYUCH, M.PIPELINE, M.ORIGIN) == ('k1', 'k1v1', 'konveyer-k1')      # ничего не сдвинулось
    assert M.main(['--konveyer', 'k2', '--nomer', NOMER]) == 2                     # CLI отказывает до чтения базы
    monkeypatch.delenv('MOST_K51')
    monkeypatch.setenv('MOST_K2', '1')
    with pytest.raises(ValueError):                                                # и наоборот: MOST_K2 не открывает к5.1
        M.profil('k51')


def test_profil_k2_s_rubilnikom_svoj_klyuch_i_sklad(tmp_path, monkeypatch):
    monkeypatch.setenv('MOST_K2', '1')
    try:
        M.profil('k2')
        videl = []
        papka, pas, data, sha = _papka(tmp_path, foto_url=ADRES_ORIGINAL)
        r = M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=lambda k, n, p: videl.append(k) or CHELOVEK_OK)
        assert videl == ['k2'] and r['prinyato'] is True
        z = r['zapis']
        assert z['pipeline_version'] == 'k2v1' and z['origin'] == 'konveyer-k2' and z['istochnik']['konveyer'] == 'k2'
        man = M.manifest(z)
        assert (man['registry_pipeline'], man['registry_origin'], man['registry_status']) == ('k2v1', 'konveyer-k2', 'accepted')
        assert M.SKLAD.endswith('/prinyato/k2') and not M.SKLAD.endswith('/prinyato/k1') and not M.SKLAD.endswith('/prinyato/k51')
        assert M.ORIGIN.startswith('konveyer-')                                    # orient_k1, mesh_bind и ch10 берут `konveyer-%`: к2 они видят
        r2 = M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=lambda k, n, p: None)     # без слова человека — отказ и в к2
        assert r2['prinyato'] is False and 'net_resheniya_cheloveka' in r2['prichiny']
    finally:
        _k1_obratno()
    assert (M.KLYUCH, M.PIPELINE, M.ORIGIN) == ('k1', 'k1v1', 'konveyer-k1') and M.SKLAD.endswith('/prinyato/k1')


def test_profil_k2_nastoyashchij_pasport_k07(monkeypatch):
    """Настоящий паспорт к2 (K07, комод 112923:10588882839817258224, шаг upak прошёл, итог «не готово»): мост его читает и отказывает по существу; только чтение. Нет файла (CI) — пропуск."""
    import pytest
    p = os.path.expanduser('~/remlab-logs/T-20261212-12/k2/partiya/g1n/112923_10588882839817258224/pasport.json')
    if not os.path.isfile(p):
        pytest.skip('паспорт K07 есть только на машинах с логами конвейера')
    monkeypatch.setenv('MOST_K2', '1')
    pas = json.load(open(p, encoding='utf-8'))
    try:
        M.profil('k2')
        r = M.reshit(os.path.dirname(p), pas, KARTOCHKA, FOTO, naiti=lambda k, n, pp: None)
    finally:
        _k1_obratno()
    assert r['nomer'] == '112923:10588882839817258224' and r['prinyato'] is False
    assert 'ne_odno_foto' not in r['prichiny']                                     # путь «одно фото» мост у к2 узнаёт
    assert any(x.startswith('net_gotovogo_fajla') for x in r['prichiny'])          # итог паспорта — «не готово» (брак формы): мост отказывает по существу, не по роли профиля
    assert r['zapis'] is None and r['glb'] is None                                 # ничего к записи не готово


# ───────────── Z4435: профиль к5 (конвейер 5, решения человека под ключом k5) — выключен по умолчанию, вес — по rt-weight.json ─────────────
def _pravilo_vesa(tmp_path, monkeypatch, maks):
    p = tmp_path / 'rt-weight.json'
    p.write_text(json.dumps({'max_bytes': maks}), encoding='utf-8')
    monkeypatch.setenv('RT_WEIGHT_RULES', str(p))


def test_profil_k5_vyklyuchen_bez_rubilnika_i_chuzhie_ego_ne_otkryvayut(monkeypatch):
    import pytest
    monkeypatch.delenv('MOST_K5', raising=False)
    monkeypatch.setenv('MOST_K51', '1')
    monkeypatch.setenv('MOST_K2', '1')                                             # рубильники к5.1 и к2 к5 не открывают
    with pytest.raises(ValueError) as e:
        M.profil('k5')
    assert 'MOST_K5=1' in str(e.value)
    assert (M.KLYUCH, M.PIPELINE, M.ORIGIN, M.IMYA) == ('k1', 'k1v1', 'konveyer-k1', 'k1')      # ничего не сдвинулось
    assert M.main(['--konveyer', 'k5', '--nomer', NOMER]) == 2                     # CLI отказывает до чтения базы
    monkeypatch.delenv('MOST_K51')
    monkeypatch.delenv('MOST_K2')
    monkeypatch.setenv('MOST_K5', '1')
    for drugoj in ('k51', 'k2'):                                                    # и наоборот: MOST_K5 не открывает к5.1 и к2
        with pytest.raises(ValueError):
            M.profil(drugoj)


def test_profil_k5_s_rubilnikom_svoj_klyuch_sklad_i_prinyat_legkij_fajl(tmp_path, monkeypatch):
    monkeypatch.setenv('MOST_K5', '1')
    try:
        M.profil('k5')
        videl = []
        papka, pas, data, sha = _papka(tmp_path, foto_url=ADRES_ORIGINAL)
        r = M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=lambda k, n, p: videl.append(k) or CHELOVEK_OK)
        assert videl == ['k5'] and r['prinyato'] is True                           # решение человека спрошено под ключом k5
        z = r['zapis']
        assert z['pipeline_version'] == 'k5v1' and z['origin'] == 'konveyer-k5' and z['istochnik']['konveyer'] == 'k5'
        man = M.manifest(z)
        assert (man['registry_pipeline'], man['registry_origin'], man['registry_status']) == ('k5v1', 'konveyer-k5', 'accepted')
        assert M.SKLAD.endswith('/prinyato/k5') and not M.SKLAD.endswith(('/prinyato/k1', '/prinyato/k51', '/prinyato/k2'))
        assert M.ORIGIN.startswith('konveyer-')                                    # orient_k1, mesh_bind и ch10 берут `konveyer-%`
    finally:
        _k1_obratno()
    assert (M.KLYUCH, M.PIPELINE, M.ORIGIN, M.IMYA) == ('k1', 'k1v1', 'konveyer-k1', 'k1') and M.SKLAD.endswith('/prinyato/k1')


def test_profil_k5_tyazhelee_potolka_otkaz_s_prichinoj_a_potolok_iz_json(tmp_path, monkeypatch):
    monkeypatch.setenv('MOST_K5', '1')
    _pravilo_vesa(tmp_path, monkeypatch, 1000)                                     # потолок из правила, не из кода: 1000 байт
    try:
        M.profil('k5')
        papka, pas, data, sha = _papka(tmp_path / 'tyazhelyj', foto_url=ADRES_ORIGINAL, glb=_glb(2000))
        r = M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=_naiti(CHELOVEK_OK))
        assert r['prinyato'] is False and r['zapis'] is None
        assert any(x.startswith('model_tyazhelee_potolka') and 'P-040' in x for x in r['prichiny']), r['prichiny']
        papka2, pas2, _, _ = _papka(tmp_path / 'legkij', foto_url=ADRES_ORIGINAL, glb=_glb(500))
        assert M.reshit(papka2, pas2, KARTOCHKA, FOTO, naiti=_naiti(CHELOVEK_OK))['prinyato'] is True
        rovno = 1000 - 12                                                          # размер файла = заголовок 12 + тело: rovno потолок — проходит
        papka3, pas3, _, _ = _papka(tmp_path / 'rovno', foto_url=ADRES_ORIGINAL, glb=_glb(rovno))
        assert os.path.getsize(os.path.join(papka3, 'glb.glb')) == 1000
        assert M.reshit(papka3, pas3, KARTOCHKA, FOTO, naiti=_naiti(CHELOVEK_OK))['prinyato'] is True
        papka4, pas4, _, _ = _papka(tmp_path / 'na-bajt', foto_url=ADRES_ORIGINAL, glb=_glb(rovno + 1))
        assert M.reshit(papka4, pas4, KARTOCHKA, FOTO, naiti=_naiti(CHELOVEK_OK))['prinyato'] is False
    finally:
        _k1_obratno()


def test_potolok_vesa_mosta_tot_zhe_chto_u_rt_weight_json():
    staroe = os.environ.pop('RT_WEIGHT_RULES', None)
    try:
        real = json.load(open(M.RT_WEIGHT, encoding='utf-8'))['max_bytes']
        assert M.maks_bajt() == real == 5 * 1024 * 1024                            # P-040: 5 МБ; число живёт в одном json
    finally:
        if staroe is not None:
            os.environ['RT_WEIGHT_RULES'] = staroe
    src = open(M.__file__, encoding='utf-8').read()
    assert '5242880' not in src and '5 * 1024' not in src                          # второго числа в коде моста нет


def test_potolok_vesa_bitoe_pravilo_ne_molchit(tmp_path, monkeypatch):
    import pytest
    for bad in ({}, {'max_bytes': 0}, {'max_bytes': '5'}, {'max_bytes': True}):
        _pravilo_vesa(tmp_path, monkeypatch, None)
        (tmp_path / 'rt-weight.json').write_text(json.dumps(bad), encoding='utf-8')
        with pytest.raises(ValueError):
            M.maks_bajt()


def test_vesa_net_u_k1_k51_k2_oni_kak_byli(tmp_path, monkeypatch):
    """Проверка веса — только у профиля к5: тяжёлый файл у к1, к5.1 и к2 принимается, как до Z4435."""
    monkeypatch.setenv('MOST_K51', '1')
    monkeypatch.setenv('MOST_K2', '1')
    _pravilo_vesa(tmp_path, monkeypatch, 1000)
    for imya in ('k1', 'k51', 'k2'):
        try:
            M.profil(imya)
            papka, pas, data, sha = _papka(tmp_path / imya, foto_url=ADRES_ORIGINAL, glb=_glb(2000))
            r = M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=_naiti(CHELOVEK_OK))
            assert r['prinyato'] is True and not any('potolka' in x for x in r['prichiny']), (imya, r['prichiny'])
        finally:
            _k1_obratno()


def test_profil_k5_main_suhoj_progon_nichego_ne_pishet(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('MOST_K5', '1')
    _pravilo_vesa(tmp_path, monkeypatch, 1000)
    papka, pas, data, sha = _papka(tmp_path / 'p', foto_url=ADRES_ORIGINAL, glb=_glb(2000))
    monkeypatch.setattr(M, 'iz_bazy', lambda nomera: ({NOMER: KARTOCHKA}, {NOMER: FOTO}))
    monkeypatch.setattr(M, 'RC', type('RC', (), {'naiti': staticmethod(lambda *a, **k: CHELOVEK_OK), '_nastrojka': staticmethod(lambda: {})}))
    monkeypatch.setattr(M, 'pasporta', lambda nomer, n=None: [os.path.join(papka, 'pasport.json')])
    monkeypatch.setitem(M.PROFILI, 'k5', ('k5', 'k5v1', 'konveyer-k5', str(tmp_path / 'sklad-k5')))      # настоящий склад в тесте не читаем
    do = sorted(os.listdir(tmp_path))
    try:
        assert M.main(['--konveyer', 'k5', '--nomer', NOMER]) == 0
    finally:
        _k1_obratno()
    t = capsys.readouterr().out
    assert 'model_tyazhelee_potolka' in t and 'сухой прогон' in t
    assert sorted(os.listdir(tmp_path)) == do and not (tmp_path / 'sklad-k5').exists()     # ничего не записано


# ───────────── Z4479: мост k5 видит папки прогонов конвейера 5; job_id записи — по конвейеру ─────────────
def _pasport_v(koren, *chasti, nomer=NOMER):
    d = koren.joinpath(*chasti, nomer.replace(':', '_'))
    d.mkdir(parents=True)
    (d / 'pasport.json').write_text('{}', encoding='utf-8')
    return str(d / 'pasport.json')


def test_pasporta_k5_vidyat_proby_sotni_i_pachku_a_suhie_i_chuzhie_net(tmp_path, monkeypatch):
    """Папки прогонов конвейера 5 (проба 10, пачка 110, сотни k5-sotnya*) входят в `progony` ключа k5 в konvejery.json; сухие прогоны и чужие конвейеры — нет."""
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('MOST_K5', '1')
    dor = ('remlab-logs', 'T-20270101-doroga-trellis')
    est = [_pasport_v(tmp_path, *dor, 'proba10'), _pasport_v(tmp_path, *dor, 'proba100'),
           _pasport_v(tmp_path, 'remlab-logs', 'konveyer-75', 'k5-sotnya-c'), _pasport_v(tmp_path, 'remlab-logs', 'konveyer-75', 'k5-sotnya-dobor-n19-c1')]
    net = [_pasport_v(tmp_path, *dor, 'proba10-suho'), _pasport_v(tmp_path, *dor, 'proba100-suho'), _pasport_v(tmp_path, 'remlab-logs', 'konveyer-75', 'k3')]
    try:
        M.profil('k5')
        nashla = M.pasporta(NOMER)
        assert sorted(nashla) == sorted(est), sorted(set(est) ^ set(nashla))
        assert not set(net) & set(nashla)
        M.profil('k1')
        assert not set(M.pasporta(NOMER)) & set(est)                               # к1 этих папок не видит
    finally:
        _k1_obratno()


def test_job_id_po_konveyeru_k5_svoj_prefiks_ostalnye_kak_byli(tmp_path, monkeypatch):
    monkeypatch.setenv('MOST_K51', '1')
    monkeypatch.setenv('MOST_K2', '1')
    monkeypatch.setenv('MOST_K5', '1')
    prefiks = {'k1': 'k1-', 'k51': 'k1-', 'k2': 'k1-', 'k5': 'k5-'}
    for imya, pf in prefiks.items():
        try:
            M.profil(imya)
            papka, pas, data, sha = _papka(tmp_path / imya, foto_url=ADRES_ORIGINAL)
            r = M.reshit(papka, pas, KARTOCHKA, FOTO, naiti=_naiti(CHELOVEK_OK))
            assert r['prinyato'] is True
            assert r['zapis']['job_id'] == pf + sha[:12], (imya, r['zapis']['job_id'])
            assert M.manifest(r['zapis'])['job_id'] == pf + sha[:12]
            kuda = M.na_sklad(str(tmp_path / 'sklad' / imya), r['zapis'], papka + '/glb.glb')
            assert os.path.basename(kuda) == pf + sha[:12]                         # папка на складе названа по префиксу конвейера
        finally:
            _k1_obratno()
