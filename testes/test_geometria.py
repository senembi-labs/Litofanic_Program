"""Testes automáticos da geometria e dos casos-limite do pedido.

Rodar:  python -m pytest -q testes
"""
import io
import json
import math
import os

import cv2
import numpy as np
import pytest
from PIL import Image, ImageOps

from litofania.nucleo import projeto
from litofania.nucleo.exportar import ErroExportacao, exportar, pecas_fixas
from litofania.nucleo.imagem import abrir_arquivo, abrir_bytes, mapa_espessura, previa_luz_bgr, recorte_maximo
from litofania.nucleo.malha import gerar_malha, ler_stl_binario, verificar
from litofania.nucleo.parametros import CURVA, PLANA, Parametros

DADOS = os.path.join(os.path.dirname(__file__), "dados")
IMG_TESTE = os.path.join(DADOS, "imagem_teste.png")


def _png(arr, modo=None) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(arr, modo).save(buf, "PNG")
    return buf.getvalue()


def _gerar(cinza, p=None, recorte=None):
    p = p or Parametros()
    r = recorte or recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao)
    mapa = mapa_espessura(cinza, r, p)
    return p, mapa, gerar_malha(mapa.T, p)


@pytest.fixture(scope="module")
def exportado(tmp_path_factory):
    pasta = tmp_path_factory.mktemp("aceite")
    _, cinza, _ = abrir_arquivo(IMG_TESTE)
    p = Parametros()
    res = exportar(cinza, recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao), p, str(pasta), "teste")
    return res, cinza


# ---------------- aceite (tabela do pedido) ----------------
def test_aceite_dimensoes_volume_raios(exportado):
    res, _ = exportado
    tri = ler_stl_binario(os.path.join(res.pasta, "litofania_teste.stl")).astype(np.float64)
    ext = tri.reshape(-1, 3).max(0) - tri.reshape(-1, 3).min(0)
    assert np.allclose(ext, [124.05, 37.81, 100.00], atol=0.05)
    assert tri.reshape(-1, 3)[:, 2].min() == pytest.approx(0, abs=1e-6)
    v = res.info["verificacao"]
    assert v["aprovada"] and v["malha_fechada"] and v["orientacao_consistente"]
    vol = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6 / 1000
    assert vol == pytest.approx(28.71, rel=0.01)
    assert v["raio_face_interna_mm"] == [67.62, 67.62]
    assert v["raio_externo_max_mm"] == pytest.approx(71.62, abs=0.005)
    assert len(tri) == 1_505_000


def test_aceite_previa_igual_a_esperada(exportado):
    res, _ = exportado
    feita = cv2.imdecode(np.fromfile(os.path.join(res.pasta, "previa_luz_teste.png"), np.uint8), cv2.IMREAD_COLOR)
    esperada = cv2.imread(os.path.join(DADOS, "previa_luz_esperada.png"))
    assert np.array_equal(feita, esperada)


def test_aceite_bate_com_info_do_script(exportado):
    res, _ = exportado
    with open(os.path.join(DADOS, "info_esperado.json"), encoding="utf-8") as f:
        esp = json.load(f)
    assert res.info["medidas"]["dimensoes_mm"] == esp["litofania_mm"]
    assert res.info["medidas"]["volume_cm3"] == esp["litofania_cm3"]
    assert res.info["medidas"]["raio_externo_mm"] == esp["raio_externo_mm"]


def test_aceite_copia_base_e_painel(exportado):
    res, _ = exportado
    nomes = sorted(os.path.basename(a) for a in res.arquivos)
    assert nomes == ["base_led_meia_lua.stl", "info_teste.json", "litofania_teste.stl",
                     "painel_refletor.stl", "previa_luz_teste.png"]


def test_stl_normais_para_fora(exportado):
    res, _ = exportado
    tri = ler_stl_binario(os.path.join(res.pasta, "litofania_teste.stl")).astype(np.float64)
    vol = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()
    assert vol > 0


# ---------------- orientação: relevo fora, sem espelhar ----------------
def _meio_a_meio():
    a = np.full((435, 730), 255, np.uint8)
    a[:, :365] = 0            # metade ESQUERDA da foto escura (=> grossa)
    return a


def test_curva_relevo_fora_e_sem_espelhar():
    p, mapa, m = _gerar(_meio_a_meio())
    n = len(m.V) // 2
    topo, fundo = m.V[:n], m.V[n:]
    r_topo = np.hypot(topo[:, 0], topo[:, 1])
    # face interna lisa (raio constante) => relevo do lado de fora
    assert np.allclose(np.hypot(fundo[:, 0], fundo[:, 1]), p.raio_interno)
    z = topo[:, 2]
    meio = (z > 30) & (z < 80)
    esq = meio & (topo[:, 0] < -20) & (topo[:, 0] > -55)   # fora da moldura       # quem olha de fora (−Y) vê −X à esquerda
    dir_ = meio & (topo[:, 0] > 20) & (topo[:, 0] < 55)
    assert np.allclose(r_topo[esq] - p.raio_interno, p.t_max, atol=1e-3)
    assert np.allclose(r_topo[dir_] - p.raio_interno, p.t_min, atol=1e-3)
    # o relevo cresce para fora: o lado de fora é −Y (y negativo no centro)
    centro = meio & (np.abs(topo[:, 0]) < 1)
    assert np.all(topo[centro, 1] < 0)


def test_plana_relevo_na_frente_costas_lisas():
    p = Parametros(formato=PLANA)
    _, mapa, m = _gerar(_meio_a_meio(), p)
    v = verificar(m, p)
    assert v.ok, v.problemas
    assert np.allclose(v.dimensoes_mm, [150, 4, 100], atol=1e-6)
    n = len(m.V) // 2
    topo = m.V[:n]
    meio = (topo[:, 2] > 30) & (topo[:, 2] < 80)
    assert np.allclose(-topo[meio & (topo[:, 0] > 5) & (topo[:, 0] < 50), 1], p.t_max, atol=1e-3)
    assert np.allclose(-topo[meio & (topo[:, 0] > 100) & (topo[:, 0] < 145), 1], p.t_min, atol=1e-3)
    assert np.allclose(m.V[n:, 1], 0)


def test_plana_sem_faixa():
    p = Parametros(formato=PLANA, usar_faixa=False)
    assert p.janela == (2.0, 148.0, 2.0, 98.0)
    _, _, m = _gerar(_meio_a_meio(), p)
    assert verificar(m, p).ok


def test_previa_mesmo_mapa_e_mesma_orientacao():
    p, mapa, _ = _gerar(_meio_a_meio())
    prev = previa_luz_bgr(mapa.T, p)
    lin = prev.shape[0] // 2
    assert prev[lin, 100, 2] < prev[lin, -100, 2]   # esquerda escura, direita clara


# ---------------- curvas com outras medidas ----------------
@pytest.mark.parametrize("ang,larg,alt", [(90, 120, 80), (180, 200, 100), (240, 220, 90)])
def test_curvas_outras_medidas(ang, larg, alt):
    p = Parametros(abertura_graus=ang, largura=larg, altura=alt, passo=0.5)
    _, _, m = _gerar(_meio_a_meio(), p)
    v = verificar(m, p)
    assert v.ok, v.problemas


# ---------------- situações da lista ----------------
def test_caminho_com_acento_e_espaco(tmp_path):
    pasta = tmp_path / "Fotos" / "João e Família"
    pasta.mkdir(parents=True)
    arq = pasta / "foto de família ção.png"
    arq.write_bytes(_png(_meio_a_meio()))
    _, cinza, _ = abrir_arquivo(str(arq))
    p = Parametros(passo=0.5)
    res = exportar(cinza, recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao), p,
                   str(pasta / "saída"), "João e Família")
    assert os.path.exists(os.path.join(res.pasta, "litofania_João_e_Família.stl"))


def test_foto_de_um_tom_so():
    p, mapa, m = _gerar(np.full((435, 730), 128, np.uint8))
    assert np.isfinite(mapa.T).all()
    assert any("tom só" in a for a in mapa.avisos)
    assert verificar(m, p).ok


def test_png_transparente_vira_branco():
    rgba = np.zeros((50, 80, 4), np.uint8)    # preto totalmente transparente
    cinza, rgb = abrir_bytes(_png(rgba, "RGBA"))
    assert cinza.min() == 255 and rgb.min() == 255


@pytest.mark.parametrize("orient", [1, 2, 3, 4, 5, 6, 7, 8])
def test_rotacao_exif_todas(orient):
    a = np.full((40, 100, 3), 255, np.uint8)
    a[:, :10] = 0                      # coluna escura à esquerda
    a[:5, :] = 90                      # faixa cinza em cima
    im = Image.fromarray(a)
    exif = Image.Exif()
    exif[0x0112] = orient
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif.tobytes(), quality=95)
    cinza, rgb = abrir_bytes(buf.getvalue())
    esperado = np.asarray(ImageOps.exif_transpose(Image.open(io.BytesIO(buf.getvalue()))).convert("L"))
    assert cinza.shape == esperado.shape == rgb.shape[:2]
    assert np.abs(cinza.astype(int) - esperado).mean() < 2   # mesma rotação (só difere a decodificação)


def test_rotacao_exif():
    im = Image.fromarray(np.zeros((40, 100, 3), np.uint8))    # 100 de largura, 40 de altura
    exif = Image.Exif()
    exif[0x0112] = 6                                           # girar 90° no sentido horário
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif.tobytes())
    cinza, _ = abrir_bytes(buf.getvalue())
    assert cinza.shape == (100, 40)


def test_webp():
    buf = io.BytesIO()
    Image.fromarray(_meio_a_meio()).save(buf, "WEBP", lossless=True)
    cinza, _ = abrir_bytes(buf.getvalue())
    assert cinza.shape == (435, 730)


def test_pixels_insuficientes_avisa_e_continua():
    p, mapa, m = _gerar(np.tile(np.arange(200, dtype=np.uint8), (120, 1)))
    assert any("ideal" in a for a in mapa.avisos)
    assert verificar(m, p).ok


@pytest.mark.parametrize("mudanca,trecho", [
    (dict(t_min=3.5), "menor que a máxima"),
    (dict(t_max=5.0), "moldura"),
    (dict(passo=0.0), "passo"),
    (dict(borda=80.0), "não sobra área"),
    (dict(abertura_graus=359), "abertura"),
])
def test_medidas_impossiveis(mudanca, trecho, tmp_path):
    p = Parametros(**mudanca)
    assert any(trecho in e for e in p.erros())
    with pytest.raises(ErroExportacao):
        exportar(_meio_a_meio(), recorte_maximo(730, 435, Parametros().proporcao), p, str(tmp_path), "x")
    assert not any(tmp_path.iterdir())


def test_cancelar_nao_deixa_arquivo(tmp_path):
    p = Parametros(passo=0.5)
    cont = {"n": 0}

    def cancelado():
        cont["n"] += 1
        return cont["n"] > 4
    with pytest.raises(InterruptedError):
        exportar(_meio_a_meio(), recorte_maximo(730, 435, p.proporcao), p, str(tmp_path), "x", cancelado=cancelado)
    assert not [f for f in os.listdir(tmp_path) if f.endswith((".stl", ".parcial"))]


# ---------------- base e painel ----------------
def test_pecas_fixas_regras():
    assert pecas_fixas(Parametros()).copiar_base
    pf = pecas_fixas(Parametros(altura=120))
    assert pf.copiar_base and pf.copiar_painel and "100 mm" in pf.avisos[0]
    for mud in (dict(largura=160), dict(abertura_graus=110), dict(t_moldura=4.5), dict(faixa_inferior=10)):
        pf = pecas_fixas(Parametros(**mud))
        assert not pf.copiar_base and not pf.copiar_painel and pf.avisos
    assert not pecas_fixas(Parametros(formato=PLANA)).copiar_base


# ---------------- projeto ----------------
def test_projeto_salvo_e_reaberto_gera_a_mesma_peca(tmp_path):
    with open(IMG_TESTE, "rb") as f:
        dados = f.read()
    cinza, _ = abrir_bytes(dados)
    p = Parametros(brilho=0.1, contraste=1.2, gama=0.9, passo=0.4)
    from litofania.nucleo.imagem import Recorte
    r = Recorte(100.5, 50.25, 900.0, 900.0 * p.proporcao)
    caminho = tmp_path / "Peça da Família.litofania"
    projeto.salvar(str(caminho), projeto.Projeto(dados, "imagem_teste.png", r, p, "família"))
    pr = projeto.abrir(str(caminho))
    c2, _ = abrir_bytes(pr.foto_bytes)
    assert pr.parametros == p and pr.recorte == r and pr.nome_saida == "família"
    a = gerar_malha(mapa_espessura(cinza, r, p).T, p)
    b = gerar_malha(mapa_espessura(c2, pr.recorte, pr.parametros).T, pr.parametros)
    assert np.array_equal(a.V, b.V) and np.array_equal(a.F, b.F)


def test_numero_de_triangulos_estimado():
    p = Parametros()
    assert p.n_triangulos == 1_505_000
    assert p.tamanho_stl_bytes == 75_250_084
