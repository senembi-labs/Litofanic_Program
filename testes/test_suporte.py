"""Suporte sob medida (base, refletor, tampa): tabela de aceite do pedido de 23/12/2026 e limites."""
import hashlib
import json
import os

import numpy as np
import pytest

from litofania.nucleo import projeto, suporte as sup
from litofania.nucleo.exportar import exportar
from litofania.nucleo.imagem import abrir_arquivo, abrir_bytes, recorte_maximo
from litofania.nucleo.malha import ler_stl_binario
from litofania.nucleo.parametros import PLANA, Parametros

DADOS = os.path.join(os.path.dirname(__file__), "dados")


def _dims_stl(caminho):
    v = ler_stl_binario(caminho).reshape(-1, 3).astype(float)
    return v.max(0) - v.min(0), v[:, 2].min()


@pytest.mark.parametrize("arco,alt,base,refl,tampa,total", [
    (150, 100, (138.20, 48.61, 22), (124.05, 100, 3), (138.20, 48.61, 7.7), 117.7),
    (120, 120, (113.09, 41.45, 22), (99.24, 120, 3), (113.09, 41.45, 7.7), 137.7),
    (149, 95, (137.36, 48.37, 22), (123.22, 95, 3), (137.36, 48.37, 7.7), 112.7),
    (102, 80, (97.94, 37.15, 22), (84.35, 80, 3), (97.94, 37.15, 7.7), 97.7),
])
def test_tabela_de_aceite(arco, alt, base, refl, tampa, total):
    p = Parametros(largura=arco, altura=alt)
    assert sup.erros_suporte(p) == []
    pc = sup.gerar_pecas(p)
    v = sup.verificar_suporte(p, pc)
    assert v.ok, v.problemas
    for nome, esp in (("base", base), ("refletor", refl), ("tampa", tampa)):
        assert np.allclose(v.pecas[nome]["dimensoes_mm"], esp, atol=0.05), (nome, v.pecas[nome])
        assert v.pecas[nome]["corpos"] == 1 and v.pecas[nome]["fechada"]
    assert pc.cotas.altura_total == pytest.approx(total, abs=0.05)
    assert all(x < sup.LIMITE_INTERFERENCIA_MM3 for x in v.interferencias_mm3.values())


@pytest.mark.parametrize("ang", [90, 150, 180])
def test_outras_aberturas_fechadas_e_sem_interferencia(ang):
    p = Parametros(abertura_graus=ang)
    assert sup.erros_suporte(p) == []
    v = sup.verificar_suporte(p, sup.gerar_pecas(p))
    assert v.ok, v.problemas
    assert all(x["corpos"] == 1 and x["fechada"] for x in v.pecas.values())


def test_arco_80_recusa_suporte_mas_exporta_litofania(tmp_path):
    p = Parametros(largura=80, passo=0.5)
    err = sup.erros_suporte(p)
    assert err and "não cabe" in err[0] and "profundidade" in err[0]
    cinza = np.tile(np.linspace(0, 255, 400).astype(np.uint8), (300, 1))
    res = exportar(cinza, recorte_maximo(400, 300, p.proporcao), p, str(tmp_path), "x")
    nomes = sorted(os.listdir(tmp_path))
    assert "litofania_x.stl" in nomes and not any(n.startswith(("base_", "tampa_", "refletor_")) for n in nomes)
    assert not res.suporte_gravado and res.info["suporte"]["problemas"]


@pytest.mark.parametrize("mud,trecho", [
    (dict(sup_encaixe_base=10), "faixa inferior"),
    (dict(sup_altura_base=17), "pelo menos 18"),
    (dict(abertura_graus=200), "entre 60° e 180°"),
    (dict(abertura_graus=50), "entre 60° e 180°"),
])
def test_limites(mud, trecho):
    assert any(trecho in e for e in sup.erros_suporte(Parametros(**mud)))


def test_avisos_tampa_e_tombamento():
    p = Parametros()
    assert sup.faixa_coberta_pela_tampa(p) == pytest.approx(2.0)
    v = sup.verificar_suporte(p, sup.gerar_pecas(p))
    assert any("cobre 2.0 mm" in a for a in v.avisos)
    assert v.tombamento_graus["para_frente"] > 10 and v.tombamento_graus["para_tras"] > 10
    # base estreita e litofania alta: deve avisar que tomba
    q = Parametros(largura=110, altura=300, sup_parede=1.0)
    vq = sup.verificar_suporte(q, sup.gerar_pecas(q))
    assert any("tombar" in a for a in vq.avisos)


def test_placa_plana_e_sem_faixa_nao_geram_suporte(tmp_path):
    assert sup.motivo_desativado(Parametros(formato=PLANA))
    assert "faixa" in sup.motivo_desativado(Parametros(faixa_inferior=0))


def test_caixas_desmarcadas(tmp_path):
    p = Parametros(passo=0.5, sup_tampa=False, sup_refletor=False)
    cinza = np.tile(np.linspace(0, 255, 400).astype(np.uint8), (300, 1))
    exportar(cinza, recorte_maximo(400, 300, p.proporcao), p, str(tmp_path), "x")
    assert sorted(os.listdir(tmp_path)) == ["base_x.stl", "info_x.json", "litofania_x.stl", "previa_luz_x.png"]


def test_pecas_exportadas_em_posicao_de_impressao(tmp_path):
    p = Parametros(passo=0.5)
    cinza = np.tile(np.linspace(0, 255, 400).astype(np.uint8), (300, 1))
    exportar(cinza, recorte_maximo(400, 300, p.proporcao), p, str(tmp_path), "x")
    for nome, esp in (("base", (138.20, 48.61, 22)), ("refletor", (124.05, 100, 3)), ("tampa", (138.20, 48.61, 7.7))):
        d, zmin = _dims_stl(os.path.join(tmp_path, f"{nome}_x.stl"))
        assert np.allclose(d, esp, atol=0.05) and abs(zmin) < 1e-6
    info = json.load(open(os.path.join(tmp_path, "info_x.json"), encoding="utf-8"))
    assert info["suporte"]["verificacao"]["aprovado"]


def test_litofania_identica_a_versao_0_1(tmp_path):
    """O STL da litofania tem o mesmo hash que a 0.1.x gerava (registrado em testes/dados)."""
    _, cinza, _ = abrir_arquivo(os.path.join(DADOS, "imagem_teste.png"))
    p = Parametros()
    exportar(cinza, recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao), p, str(tmp_path), "t")
    with open(os.path.join(tmp_path, "litofania_t.stl"), "rb") as f:
        f.seek(84)
        h = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.join(DADOS, "litofania_0.1_sha256.txt")) as f:
        assert h == f.read().strip()


def test_projeto_0_1_abre_com_padroes(tmp_path):
    import zipfile
    caminho = tmp_path / "antigo.litofania"
    antigo = {k: v for k, v in Parametros(largura=140).para_dict().items() if not k.startswith("sup_")}
    with zipfile.ZipFile(caminho, "w") as z:
        z.writestr("projeto.json", json.dumps({"formato_arquivo": 1, "foto_nome": "f.png", "nome_saida": "f",
                                               "recorte": {"x0": 0, "y0": 0, "w": 10, "h": 6},
                                               "parametros": antigo}))
        z.writestr("foto.png", open(os.path.join(DADOS, "imagem_teste.png"), "rb").read())
    pr = projeto.abrir(str(caminho))
    assert pr.parametros.largura == 140 and pr.parametros.sup_led == 20 and pr.parametros.sup_tampa


def test_projeto_salvo_reabre_com_as_mesmas_pecas(tmp_path):
    p = Parametros(largura=130, sup_led=16, sup_folga=0.2, sup_encaixe_tampa=3)
    dados = open(os.path.join(DADOS, "imagem_teste.png"), "rb").read()
    cinza, _ = abrir_bytes(dados)
    r = recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao)
    projeto.salvar(str(tmp_path / "p.litofania"), projeto.Projeto(dados, "f.png", r, p, "f"))
    q = projeto.abrir(str(tmp_path / "p.litofania")).parametros
    assert q == p
    a, b = sup.gerar_pecas(p), sup.gerar_pecas(q)
    for n in ("base", "refletor", "tampa"):
        ma, mb = sup.malha_de(getattr(a, n)), sup.malha_de(getattr(b, n))
        assert np.array_equal(ma.V, mb.V) and np.array_equal(ma.F, mb.F)
