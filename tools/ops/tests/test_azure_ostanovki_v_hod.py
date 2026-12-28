"""Z182-n3: перенос строк журнала остановок сторожа в ХОД директору. Файлы — во временной папке; настоящий ХОД и журнал не трогаются."""
import importlib.util
import json
import os

KORNI = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
PUT = os.path.join(KORNI, 'tools', 'azure', 'ostanovki_v_hod.py')


def zagruzit(tmp_path, monkeypatch):
    for k, v in (('OSTANOVKI_LOG', 'ost.log'), ('OSTANOVKI_HOD', 'hod.txt'), ('OSTANOVKI_STATE', 'pozitsiya')):
        monkeypatch.setenv(k, str(tmp_path / v))
    spec = importlib.util.spec_from_file_location('ostanovki_v_hod_t', PUT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def zapis(servis='PostgreSQL', resurs='remlab-pg-uk', chto='выключаю', prichina='выключатель владельца в боте', ts='2026-12-28T20:30:00+00:00'):
    return json.dumps(dict(ts=ts, servis=servis, resurs=resurs, chto=chto, prichina=prichina), ensure_ascii=False) + '\n'


def hod(tmp_path):
    p = tmp_path / 'hod.txt'
    return p.read_text(encoding='utf-8') if p.exists() else ''


def test_novaya_ostanovka_idet_v_hod_odin_raz(tmp_path, monkeypatch):
    m = zagruzit(tmp_path, monkeypatch)
    assert m.main() == 0 and hod(tmp_path) == ''                                        # журнала нет — тихо
    (tmp_path / 'ost.log').write_text(zapis())
    assert m.main() == 0
    t = hod(tmp_path)
    assert t.startswith('[20:30] сторож-расходов ⛔ ОСТАНОВКА: PostgreSQL, remlab-pg-uk — выключаю; причина: выключатель владельца в боте.') and 'boevoj_ostanovka=false' in t
    assert t.count('\n') == 1
    m.main()
    assert hod(tmp_path).count('\n') == 1                                               # повторно не переносит


def test_dopisannoe_idet_dalshe_nedopisannaya_stroka_zhdet(tmp_path, monkeypatch):
    m = zagruzit(tmp_path, monkeypatch)
    lg = tmp_path / 'ost.log'
    lg.write_text(zapis() + zapis(servis='CPU-машина', resurs='remlab-cpu1', chto='освобождаю (deallocate)')[:-30])      # вторая строка оборвана
    m.main()
    assert hod(tmp_path).count('\n') == 1
    lg.write_text(zapis() + zapis(servis='CPU-машина', resurs='remlab-cpu1', chto='освобождаю (deallocate)'))
    m.main()
    t = hod(tmp_path)
    assert t.count('\n') == 2 and 'CPU-машина, remlab-cpu1 — освобождаю (deallocate)' in t


def test_zhurnal_stal_koroche_chitaem_snachala_i_musor_propuskaetsya(tmp_path, monkeypatch):
    m = zagruzit(tmp_path, monkeypatch)
    lg = tmp_path / 'ost.log'
    lg.write_text(zapis() + zapis())
    m.main()
    lg.write_text('не json\n' + zapis(servis='Функции', resurs='remlab-fn'))            # ротация: журнал новый и короче
    m.main()
    t = hod(tmp_path)
    assert t.count('\n') == 3 and 'Функции, remlab-fn' in t


def test_stroka_odna_bez_perevodov_i_obrezana(tmp_path, monkeypatch):
    m = zagruzit(tmp_path, monkeypatch)
    s = m.stroka_hoda(dict(ts='2026-12-28T20:30:00+00:00', servis='A\nB', resurs='r' * 900, chto='x', prichina='y'))
    assert s.count('\n') == 1 and s.endswith('\n') and len(s) <= m.MAKS_STROKA + 1
    assert m.stroka_hoda('мусор') is None and m.stroka_hoda(None) is None


def test_pozitsiya_ne_dvigaetsya_esli_hod_ne_zapisalsya(tmp_path, monkeypatch):
    m = zagruzit(tmp_path, monkeypatch)
    (tmp_path / 'ost.log').write_text(zapis())
    monkeypatch.setattr(m, 'HOD', str(tmp_path / 'net-papki' / 'hod.txt'))                # писать некуда
    try:
        m.main()
    except OSError:
        pass
    assert m.pozitsiya() == 0                                                              # остановка не потеряна: перенесём на следующем проходе


def test_v_skripte_net_udaleniya_i_klyuchej():
    src = open(PUT, encoding='utf-8').read()
    for zapret in ('os.remove', 'unlink', 'rmtree', 'urlopen', 'requests', 'subprocess', 'TOKEN', 'SECRET', 'environ.get(\'AZURE'):
        assert zapret not in src, zapret
