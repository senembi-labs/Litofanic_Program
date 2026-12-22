"""Compara a peça do programa com a do script original (referencia/litofania_curva_led.py).

Uso (precisa de requirements-dev.txt):  python ferramentas/comparar_com_script.py FOTO [LINHA_INICIAL]
Roda o script original numa pasta temporária, gera a mesma peça pelo programa e compara
vértices, número de triângulos, volume, dimensões e a prévia de luz.
"""
import os
import subprocess
import sys
import tempfile

import cv2
import numpy as np

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from litofania.nucleo.exportar import exportar  # noqa: E402
from litofania.nucleo.imagem import Recorte, abrir_arquivo, recorte_maximo  # noqa: E402
from litofania.nucleo.malha import ler_stl_binario  # noqa: E402
from litofania.nucleo.parametros import Parametros  # noqa: E402


def main(foto, linha=None):
    tmp = tempfile.mkdtemp()
    ref = os.path.join(tmp, "script")
    cmd = [sys.executable, os.path.join(RAIZ, "referencia", "litofania_curva_led.py"), foto, ref]
    if linha is not None:
        cmd.append(str(linha))
    subprocess.run(cmd, check=False, capture_output=True)   # a figura de montagem no fim pode falhar; os STL já saíram
    p = Parametros()
    _, cinza, _ = abrir_arquivo(foto)
    r = recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao)
    if linha is not None:
        r = Recorte(0.0, float(linha), float(cinza.shape[1]), float(round(cinza.shape[1] * p.proporcao)))
    res = exportar(cinza, r, p, os.path.join(tmp, "programa"), "x")
    a = ler_stl_binario(os.path.join(res.pasta, "litofania_x.stl")).reshape(-1, 3)
    b = ler_stl_binario(os.path.join(ref, "litofania_curva_150x100.stl")).reshape(-1, 3)
    ua, ub = np.unique(a, axis=0), np.unique(b, axis=0)
    print("triângulos:", len(a) // 3, "x", len(b) // 3)
    print("vértices:", len(ua), "x", len(ub), "| iguais:", np.array_equal(ua, ub))
    if len(ua) == len(ub):
        print("maior diferença de vértice (mm):", float(np.abs(ua.astype(float) - ub).max()))
    print("dimensões:", a.max(0) - a.min(0), "x", b.max(0) - b.min(0))
    pa = cv2.imread(os.path.join(res.pasta, "previa_luz_x.png"))
    pb = cv2.imread(os.path.join(ref, "previa_luz.png"))
    print("prévia igual:", pa is not None and pb is not None and np.array_equal(pa, pb))
    print("pasta:", tmp)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else None)
