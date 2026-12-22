"""AD2 = комплект (T-20261217-ai-director-2; директор 21:49: «ровно по комплекту, без своих упрощений»).
Схема и хранилище — те же байты, что закрепляют проверки комплекта (stage10/check_dispatch.py, stage13-14/check13.py);
director.py, bulletin.py, profile.json — копии stage04/13–14; dispatcher.py — stage10 (e3669b7f…) с патчем 13–14 ровно один раз.
Правка этих файлов здесь — уход от комплекта: менять только новой версией комплекта и тем же коммитом — хеши ниже.
Единственная правка комплекта — resources.py: вызовы `proverka.vhod_order/posle_order/vhod_claim` (разрешено директором 21.12, Z109); с доработки-10 — ещё `proverka.pered_vzyatiem` перед `s.claim`, а db/001.sql несёт блок защиты платных целей (разрешено директором 22.12)."""
import hashlib
import os

AD2 = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'direktor', 'ad2'))
HESHI = {
    'db/001.sql': '4e52e80fcd8ae9f2354b7f4b5e64c25c9e1333eb4ddbea3c2078534fea3c9404',   # check_dispatch, check13
    'db/store.py': '1ffb408be1ce73336f0f750d2d102c5c85a80bbb24fdb41a4476c84d2630fc1e',  # check_dispatch, check13
    'director.py': '62ba1b00a570426b2e4f1f5e73e7bcf560c99109cb881808386050891bc5e570',
    'bulletin.py': '362e3b58bcc9990d12a3fa265cb99e55e398ea473fe8c8268bd0a1064413355b',
    'profile.json': '9db872f0a0997713841d176981b30a7240c06ce9f62d6454b9562f2117a8bf66',
    'resources.py': 'c7ac7a4c2b1fe45ac21b8c61aef2d2b926591a0c1ba134231d523e0e9721d121',  # доработка-10: + proverka.pered_vzyatiem перед s.claim (было d115059d…);  # stage11 + проверка «можно ли» внутри order/claim (Z109, слово директора TG 4093 «❓29 да»; было a29c8a71…); доработка-4: внешний парк в проверку, review резерва и машин не держит (было 5c0538fe…)
    'check_z44.py': '54775a3b0199f670b176fbc7e0419338485776b842f2fb81cc9d0a622a281760',  # stage05-06
    'dispatcher.py': '2f04e89505079ef1935b556210eee45873e8017742e1fca847fdb9b536ab44d0',  # stage10 e3669b7f… + dispatcher.patch
}


def test_faily_komplekta_bez_pravok():
    for put, h in HESHI.items():
        with open(os.path.join(AD2, put), 'rb') as f:
            assert hashlib.sha256(f.read()).hexdigest() == h, f'{put} отличается от комплекта'


def test_patch_13_14_rovno_odin_raz():
    with open(os.path.join(AD2, 'dispatcher.py'), encoding='utf-8') as f:
        t = f.read()
    assert t.count('def release(c,t,now,*,freeze=s.freeze):') == 1 and t.count('    freeze(c,t,rid,TARGET)') == 1
    assert 's.freeze(c,t,rid,TARGET)' not in t


def test_sqlite_dlya_komplekta():
    """CI ops: setup-python на ubuntu-24.04 даёт системную SQLite 3.45.1 — после sqlite_vybor должна быть ≥ 3.51.3 (sqlean.py)."""
    import subprocess
    import sys
    kod = ("import sys; sys.path.insert(0, %r); import sqlite_vybor; v = sys.modules[\"sqlite3\"].sqlite_version_info; "
           "print(v); assert v >= (3, 51, 3) or v in [(3, 44, 6), (3, 50, 7)], v") % AD2
    r = subprocess.run([sys.executable, "-c", kod], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr + r.stdout


def test_sqlite_vybor_podmenyaet_staruyu():
    import subprocess
    import sys
    kod = ("import sys, types, sqlite3; sqlite3.sqlite_version_info = (3, 45, 1); f = types.ModuleType(\"sqlean\"); "
           "f.sqlite_version_info = (3, 55, 0); sys.modules[\"sqlean\"] = f; sys.path.insert(0, %r); import sqlite_vybor; "
           "assert sys.modules[\"sqlite3\"] is f") % AD2
    r = subprocess.run([sys.executable, "-c", kod], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
