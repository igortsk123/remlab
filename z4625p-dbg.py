import sys, itertools
sys.path.insert(0, "tools/scout/korpus_rovno"); sys.path.insert(0, "tools/scout/korpus_rovno/tests")
import numpy as np
import test_gruppa_malaya as T
Z = T.Z
a = T.srgb255_to_lab(np.array([20, 60, 160])); b = T.srgb255_to_lab(np.array([200, 30, 30]))
celi = [T.SERYJ_KAR, a, b]
for i in (0, 1, 2):
    print(i, [round(float(T.de00(celi[i][None, :], celi[j][None, :])[0]), 1) for j in range(3)])
doli = [0.92, 0.04, 0.04]
for perm in itertools.permutations(range(3)):
    r = T.resh([doli[k] for k in perm], [celi[k] for k in perm])
    print(perm, r["ostayutsya"], list(r["vyvedeny"]), len(r["bad"]), len(r["bad_do"]))
