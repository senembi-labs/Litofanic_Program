"""0.6.0: formatos Cilindro (sem refletor) e Esfera (globo)."""
import json
import math
import os

import manifold3d as m3
import numpy as np
import pytest

from litofania.nucleo import suporte as sup
from litofania.nucleo.exportar import exportar
from litofania.nucleo.imagem import abrir_arquivo, mapa_espessura, recorte_maximo
from litofania.nucleo.malha import gerar_malha, malha_reduzida, verificar
from litofania.nucleo.parametros import CILINDRO, ESFERA, Parametros

IMG = os.path.join(os.path.dirname(__file__), "dados", "imagem_teste.png")


@pytest.fixture(scope="module")
def cinza():
    return abrir_arquivo(IMG)[1]


def _malha(cinza, p):
    m = mapa_espessura(cinza, recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao), p)
    return gerar_malha(m.T, p), m


@pytest.mark.parametrize("p", [
    Parametros(formato=CILINDRO, passo=0.5),
    Parametros(formato=CILINDRO, passo=0.4, diametro=70, altura=120, usar_faixa=False),
    Parametros(formato=ESFERA, passo=0.5),
    Parametros(formato=ESFERA, passo=0.4, diametro=120, furo_base=40, usar_faixa=False),
])
def test_malha_fechada_um_corpo_face_interna_lisa(cinza, p):
    assert p.erros() == []
    malha, _ = _malha(cinza, p)
    ver = verificar(malha, p)
    assert ver.ok, ver.problemas
    assert len(malha.F) == p.n_triangulos
    man = m3.Manifold(m3.Mesh(malha.V.astype(np.float32), malha.F.astype(np.uint32)))
    assert man.status() == m3.Error.NoError and len(man.decompose()) == 1
    assert man.volume() == pytest.approx(ver.volume_mm3, rel=1e-4)
    assert malha.V[:, 2].min() == pytest.approx(0, abs=1e-9)


def test_cilindro_medidas(cinza):
    p = Parametros(formato=CILINDRO, passo=0.5, diametro=80, altura=100)
    malha, _ = _malha(cinza, p)
    ext = malha.V.max(0) - malha.V.min(0)
    assert np.allclose(ext, [80, 80, 100], atol=0.05)
    assert p.area_util == pytest.approx((math.pi * 80, 100 - 9 - 2 - 2))


def test_esfera_base_plana_e_altura(cinza):
    p = Parametros(formato=ESFERA, passo=0.5, diametro=100, furo_base=60)
    malha, _ = _malha(cinza, p)
    V = malha.V
    assert V[:, 2].max() == pytest.approx(p.altura_esfera, abs=0.05)
    assert np.all(np.hypot(V[:, 0], V[:, 1]) <= 50 + 1e-6)
    na_mesa = V[np.abs(V[:, 2]) < 1e-9]
    r = np.hypot(na_mesa[:, 0], na_mesa[:, 1])
    # anel da base: de metade da abertura (face interna) até a face externa no plano
    assert r.min() == pytest.approx(30, abs=1e-6)
    assert r.max() == pytest.approx(math.sqrt(50 ** 2 - (46 * math.sin(p.lat_base)) ** 2), abs=1e-3)
    assert p.avisos_formato() == []                          # 60 mm: sem balanço acima de 45°
    assert Parametros(formato=ESFERA, furo_base=40).avisos_formato()


def test_imagem_na_frente_sem_espelhar(cinza):
    """Coluna da esquerda da foto fica à esquerda de quem olha de −Y (x menor)."""
    p = Parametros(formato=CILINDRO, passo=0.5)
    nx, ny = p.grade
    T = np.full((ny, nx), p.t_moldura)
    T[ny // 2, int(nx * 0.45)] = p.t_min                      # um pouco à esquerda do meio = frente
    malha = gerar_malha(T, p)
    n = len(malha.V) // 2
    ro = np.hypot(malha.V[:n, 0], malha.V[:n, 1])
    v = malha.V[np.argmin(ro)]
    assert v[1] < 0 and v[0] < 0


@pytest.mark.parametrize("mud,trecho", [
    ({"furo_base": 3}, "abertura de baixo"),
    ({"furo_base": 95}, "abertura de baixo"),
    ({"diametro": 6}, "raio"),
])
def test_erros_esfera(mud, trecho):
    p = Parametros(formato=ESFERA, **mud)
    assert any(trecho in e for e in p.erros()), p.erros()


def test_exporta_sem_suporte(cinza, tmp_path):
    for fmt in (CILINDRO, ESFERA):
        p = Parametros(formato=fmt, passo=0.6)
        pasta = tmp_path / fmt
        res = exportar(cinza, recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao), p, str(pasta), "g")
        nomes = sorted(os.listdir(pasta))
        assert nomes == ["info_g.json", "litofania_g.stl", "previa_luz_g.png"]
        info = json.load(open(pasta / "info_g.json", encoding="utf-8"))
        assert info["formato"] == {"cilindro": "Cilindro", "esfera": "Esfera (globo)"}[fmt]
        assert "suporte" not in info and res.info["verificacao"]["aprovada"]
        assert not sup.algum_suporte(p)


def test_previa_3d_reduzida(cinza):
    for fmt in (CILINDRO, ESFERA):
        p = Parametros(formato=fmt, passo=0.5)
        _, m = _malha(cinza, p)
        r = malha_reduzida(m.T, p, 80)
        assert 0 < len(r.F) < 40000


def test_projeto_antigo_abre_com_padroes():
    d = Parametros().para_dict()
    for k in ("diametro", "furo_base"):
        d.pop(k)
    p = Parametros.de_dict(d)
    assert (p.diametro, p.furo_base) == (100.0, 60.0)


@pytest.mark.parametrize("kw", [
    {"passo": 0.3},                                     # 100 / 0,3 não é inteiro: antes saía 99,9 mm
    {"formato": "plana", "passo": 0.3},
    {"largura": 135, "altura": 90, "passo": 0.4},
    {"largura": 137, "passo": 0.35},
    {"formato": CILINDRO, "passo": 0.3},
])
def test_passo_que_nao_divide_a_medida(cinza, kw):
    p = Parametros(**kw)
    malha, _ = _malha(cinza, p)
    ver = verificar(malha, p)
    assert ver.ok, ver.problemas


def test_passo_que_divide_usa_k_vezes_passo():
    s, z = Parametros().eixos()
    assert np.array_equal(s, np.arange(751) * 0.2) and np.array_equal(z, np.arange(501) * 0.2)
