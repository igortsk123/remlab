"""Z113 (шаг 10 совета, ❓117): писатель файла заказов контроллера и его связка со сторожем. Без файла боевой сторож выключал бы любую видеокарту
(«контроллер молчит») — здесь проверено, что с файлом заказанная машина живёт, а чужая и просроченная — нет."""
import json
import os
import stat
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'azure', 'kontroller'))
from test_azure_storozh_boevoj import G, OBL, T0, s, vmid  # noqa: E402,F401

import kontroller as K  # noqa: E402
import zakazy as Z  # noqa: E402

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)


def baza(tmp_path):
    return K.otkryt(str(tmp_path / 'k.sqlite'))


def zayavka(c, zadacha, razreshil=1, ts=NOW, zakryta=None):
    c.execute('INSERT INTO zayavki(ts, vid, sku, spot, chasy, zadacha, servis, klass, vcpu, rezerv, razreshil_by, prichiny, imitaciya, zakryta_ts, fakt) '
              'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (ts.isoformat(), 'cpu_vm', 'Standard_D8as_v5', 0, 1, zadacha, 'cpu', 'cpu', 8, 1.0, razreshil, '[]', 1,
                                                          zakryta.isoformat() if zakryta else None, None))


def test_sostav_zakazov_otkrytye_i_nedavno_zakrytye_otkazannye_i_pustye_net(tmp_path):
    c = baza(tmp_path)
    zayavka(c, 'ci-101')                                                                    # открыта
    zayavka(c, 'ci-101')                                                                    # две заявки на одну задачу — один заказ
    zayavka(c, 'Z113-proba', zakryta=NOW - timedelta(minutes=10))                           # закрыта 10 минут назад — ещё держим (машина удаляется)
    zayavka(c, 'staraya', zakryta=NOW - timedelta(minutes=31))                              # закрыта давно — заказа нет
    zayavka(c, 'otkaz', razreshil=0)                                                        # отказ — не заказ
    zayavka(c, '')                                                                          # без задачи сопоставить нечего
    zayavka(c, None)
    zayavka(c, '  Z7  ')
    d = Z.sostavit(c, NOW)
    assert d['teg_job'] == ['  Z7  ', 'Z113-proba', 'ci-101'] and d['puls_ts'] == NOW.isoformat() and d['zayavok'] == 6


def test_zapis_atomarna_prava_0644_i_bez_musora_ryadom(tmp_path):
    put = tmp_path / 'zakazy.json'
    Z.zapisat(str(put), dict(puls_ts='x', teg_job=['a'], zayavok=1))
    assert json.loads(put.read_text()) == dict(puls_ts='x', teg_job=['a'], zayavok=1)
    assert stat.S_IMODE(os.stat(put).st_mode) == 0o644                                      # сторож — другой пользователь, ему нужно читать
    Z.zapisat(str(put), dict(puls_ts='y', teg_job=[], zayavok=0))
    assert json.loads(put.read_text())['puls_ts'] == 'y' and os.listdir(tmp_path) == ['zakazy.json']


def test_zapis_ne_ostavlyaet_vremennogo_pri_oshibke(tmp_path):
    with pytest.raises(TypeError):
        Z.zapisat(str(tmp_path / 'z.json'), dict(bad=object()))
    assert os.listdir(tmp_path) == []


def test_main_proba_ne_pishet_a_main_pishet_i_tretij_zapusk_obnovlyaet_puls(tmp_path, capsys):
    c = baza(tmp_path)
    zayavka(c, 'ci-1')
    c.close()
    put = tmp_path / 'out' / 'zakazy.json'
    os.makedirs(put.parent)
    arg = ['--baza', str(tmp_path / 'k.sqlite'), '--put', str(put)]
    assert Z.main(arg + ['--sejchas', NOW.isoformat(), '--proba']) == 0 and not put.exists()
    assert Z.main(arg + ['--sejchas', NOW.isoformat()]) == 0 and json.loads(put.read_text())['puls_ts'] == NOW.isoformat()
    Z.main(arg + ['--sejchas', (NOW + timedelta(minutes=1)).isoformat()])
    assert json.loads(put.read_text())['puls_ts'] == (NOW + timedelta(minutes=1)).isoformat() and json.loads(put.read_text())['teg_job'] == ['ci-1']


# ── связка: сторож читает этот файл ───────────────────────────────────────────────────────────────────────────────────────────────────────

def gpu_vm(s, tag):
    s.fa.vm('gpu1', tag=tag, sku='Standard_NC24ads_A100_v4', spot=False, cpu=90.0, minut=10)


def napisat(put, teg, now):
    put.write_text(json.dumps(dict(puls_ts=now.isoformat(), teg_job=teg, zayavok=len(teg))))


def test_storozh_s_faylom_zakazov_zakazannaya_videokarta_zhivet_a_chuzhaya_net(s, tmp_path):
    put = tmp_path / 'zakazy.json'
    gpu_vm(s, 'ci-9')
    napisat(put, ['ci-9'], T0)
    s.tik('boevoj', T0, zakazy=put)
    assert s.fa.zapisi() == [] and s.fa.vms[vmid('gpu1')]['run'] is True                   # заказ есть, пульс свежий — не трогаем
    napisat(put, ['drugoj'], T0 + timedelta(minutes=1))
    s.tik('boevoj', T0 + timedelta(minutes=1), zakazy=put)
    assert s.fa.zapisi() and any('нет в заказах контроллера' in z for z in s.zhurnal()), s.zhurnal()     # заказа нет — освободить


def test_storozh_staryj_puls_zakazov_videokarta_osvobozhdaetsya(s, tmp_path):
    put = tmp_path / 'zakazy.json'
    gpu_vm(s, 'ci-9')
    napisat(put, ['ci-9'], T0 - timedelta(minutes=15))                                      # писатель встал: пульс старше 10 минут
    s.tik('boevoj', T0, zakazy=put)
    assert s.fa.zapisi() and any('контроллер молчит' in z for z in s.zhurnal()), s.zhurnal()


def test_bez_fajla_zakazov_videokarta_osvobozhdaetsya_vot_pochemu_pisatel_obyazatelen(s):
    gpu_vm(s, 'ci-9')
    s.tik('boevoj', T0)
    assert s.fa.zapisi() and any('контроллер молчит' in z for z in s.zhurnal()), s.zhurnal()


def test_put_k_zakazam_iz_peremennoj_yunita(s, tmp_path, monkeypatch):
    """Юнит даёт путь переменной REMLAB_ZAKAZY (drop-in без правки ExecStart): файл подхватывается, а без него К3 «не читаются» не появляется."""
    put = tmp_path / 'zakazy.json'
    gpu_vm(s, 'ci-9')
    napisat(put, ['ci-9'], T0)
    monkeypatch.setenv('REMLAB_ZAKAZY', str(put))
    s.tik('boevoj', T0)
    assert s.fa.zapisi() == [] and s.fa.vms[vmid('gpu1')]['run'] is True
    monkeypatch.setenv('REMLAB_ZAKAZY', str(tmp_path / 'net-takogo.json'))
    for k in (1, 20, 35):
        s.tik('boevoj', T0 + timedelta(minutes=k))
    assert any('заказы контроллера не читаются' in t for t in s.outbox())


def test_net_bazy_kontrollera_pustye_zakazy_svezhij_puls_i_baza_ne_sozdaetsya(tmp_path):
    put = tmp_path / "zakazy.json"
    assert Z.main(["--baza", str(tmp_path / "net" / "k.sqlite"), "--put", str(put), "--sejchas", NOW.isoformat()]) == 0
    assert json.loads(put.read_text()) == dict(puls_ts=NOW.isoformat(), teg_job=[], zayavok=0) and not (tmp_path / "net").exists()


# ── разбор Astra 25.12 (НЕ ГОТОВ): гонка, база пропала, массовое «нет в заказах», медленный писатель ──────────────────────────────────────────

def vm_ci(s, imya, tag, minut):
    s.fa.vm(imya, tag=tag, sku='Standard_D8as_v5', spot=False, cpu=90.0, minut=minut)


def test_molodaya_mashina_bez_zakaza_zhivet_lgotu_potom_osvobozhdaetsya(s, tmp_path):
    put = tmp_path / "zakazy.json"
    vm_ci(s, "ci1", "ci-novaya", 3)                                                         # заказ мог появиться после последней записи файла (гонка создания)
    napisat(put, ["drugoj"], T0)
    s.tik("boevoj", T0, zakazy=put)
    assert s.fa.zapisi() == [], s.zhurnal()
    napisat(put, ["drugoj"], T0 + timedelta(minutes=9))                                     # машине уже 12 минут, заказа так и нет
    s.tik("boevoj", T0 + timedelta(minutes=9), zakazy=put)
    assert s.fa.zapisi() and any("нет в заказах контроллера" in z for z in s.zhurnal()), s.zhurnal()


def test_massovoe_net_v_zakazah_ne_gasim_a_pishem_trevogu(s, tmp_path):
    put = tmp_path / "zakazy.json"
    for i in range(3):
        vm_ci(s, f"ci{i}", f"ci-{i}", 30)
    napisat(put, [], T0)                                                                     # пустой файл при трёх работающих машинах — сбой выгрузки вероятнее утечки
    s.tik("boevoj", T0, zakazy=put)
    assert s.fa.zapisi() == [] and all(s.fa.vms[vmid(f"ci{i}")]["run"] for i in range(3)), s.zhurnal()
    assert any("не гашу, проверьте файл заказов" in z for z in s.zhurnal()), s.zhurnal()


def test_dve_bez_zakaza_osvobozhdayutsya_kak_ran_she(s, tmp_path):
    put = tmp_path / "zakazy.json"
    for i in range(2):
        vm_ci(s, f"ci{i}", f"ci-{i}", 30)
    napisat(put, [], T0)
    s.tik("boevoj", T0, zakazy=put)
    assert s.fa.zapisi() and s.zhurnal(), "две лишние машины по-прежнему освобождаются"


def test_pisatel_ne_pishet_esli_baza_byla_i_propala(tmp_path, capsys):
    c = baza(tmp_path)
    zayavka(c, "ci-1")
    c.close()
    put = tmp_path / "zakazy.json"
    arg = ["--baza", str(tmp_path / "k.sqlite"), "--put", str(put)]
    assert Z.main(arg + ["--sejchas", NOW.isoformat()]) == 0 and (tmp_path / "zakazy.json.baza-byla").exists()
    os.rename(tmp_path / "k.sqlite", tmp_path / "k.propala")
    rc = Z.main(arg + ["--sejchas", (NOW + timedelta(minutes=1)).isoformat()])
    assert rc == 3 and json.loads(put.read_text())["puls_ts"] == NOW.isoformat() and json.loads(put.read_text())["teg_job"] == ["ci-1"]   # файл прежний: пульс стареет


def test_zakazy_zhiv_pulse_starshe_5_minut_k3_a_gasit_videokartu_tolko_posle_10(s, tmp_path):
    put = tmp_path / "zakazy.json"
    vm_ci(s, "ci1", "ci-9", 30)
    s.fa.vm("gpu1", tag="ci-9", sku="Standard_NC24ads_A100_v4", spot=False, cpu=90.0, minut=30)
    napisat(put, ["ci-9"], T0 - timedelta(minutes=7))                                       # писатель отстал на 7 минут: тревога, но видеокарту пока не трогаем
    for k in (0, 31):
        napisat(put, ["ci-9"], T0 + timedelta(minutes=k) - timedelta(minutes=7))
        s.tik("boevoj", T0 + timedelta(minutes=k), zakazy=put)
    assert s.fa.vms[vmid("gpu1")]["run"] is True, s.zhurnal()
    assert any("заказы контроллера не читаются" in t for t in s.outbox()), s.outbox()
