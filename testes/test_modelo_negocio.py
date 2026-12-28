"""0.4.3: botão "Gerar modelo de negócio" (produto 100112) e furo do botão liga/desliga na base."""
import hashlib
import json
import os

import numpy as np
import pytest

from litofania.nucleo import exportar as exp_mod
from litofania.nucleo import modelos
from litofania.nucleo import projeto as projeto_mod
from litofania.nucleo import suporte as sup
from litofania.nucleo.exportar import ErroExportacao, exportar
from litofania.nucleo.imagem import abrir_arquivo, abrir_bytes, recorte_maximo
from litofania.nucleo.malha import ler_stl_binario
from litofania.nucleo.parametros import PADRAO, Parametros

DADOS = os.path.join(os.path.dirname(__file__), "dados")
IMG = os.path.join(DADOS, "imagem_teste.png")
M = modelos.MODELO_100112


def produto(**mud) -> Parametros:
    p = M.aplicar(Parametros())
    for k, v in mud.items():
        setattr(p, k, v)
    return p


def test_constante_separada_dos_padroes():
    assert Parametros().sup_interruptor is False
    assert PADRAO.largura == 150 and PADRAO.altura == 100
    p = M.aplicar(Parametros(brilho=0.3, contraste=1.4, gama=0.8, k_luz=2.0))
    assert (p.brilho, p.contraste, p.gama, p.k_luz) == (0.3, 1.4, 0.8, 2.0)
    assert (p.largura, p.altura, p.passo, p.sup_altura_base, p.sup_interruptor) == (135, 90, 0.18, 26, True)
    assert not p.erros()
    # a área útil do produto tem a mesma proporção da padrão: o recorte não muda
    assert modelos.mesma_proporcao(Parametros(), p)


def test_posicao_do_botao():
    assert sup.posicao_interruptor(produto()) == 38.5


def test_aceite_pecas_com_furo():
    p = produto()
    assert sup.erros_suporte(p) == []
    pc = sup.gerar_pecas(p)
    esperado = {"base": ([124.35, 43.93, 26.00], 46.82), "refletor": ([111.64, 90.00, 2.70], 27.13),
                "tampa": ([124.35, 43.93, 7.30], 13.70)}
    for nome, (dims, vol) in esperado.items():
        peca = getattr(pc, nome)
        assert np.allclose(sup._dims(peca), dims, atol=0.05), nome
        assert peca.volume() / 1000 == pytest.approx(vol, rel=0.01), nome
    assert pc.cotas.altura_total == pytest.approx(112.5, abs=0.05)
    ver = sup.verificar_suporte(p, pc)
    assert ver.ok, ver.problemas
    for k in ("botao_base", "botao_led", "terminais_base", "terminais_led"):
        assert ver.interferencias_mm3[k] < sup.LIMITE_INTERFERENCIA_MM3
    assert all(v < sup.LIMITE_INTERFERENCIA_MM3 for v in ver.interferencias_mm3.values())
    assert ver.pecas["base"]["corpos"] == 1


def test_sem_caixa_a_base_fica_igual():
    for p in (Parametros(), produto(sup_interruptor=False)):
        a = sup.gerar_pecas(p).base.to_mesh()
        q = Parametros(**p.para_dict())
        b = sup.gerar_pecas(q).base.to_mesh()
        assert np.array_equal(a.vert_properties, b.vert_properties)
    # 150 × 100 sem furo continua com o volume da 0.4.2
    assert sup.gerar_pecas(Parametros()).base.volume() / 1000 == pytest.approx(
        sup.gerar_pecas(Parametros(sup_interruptor=False)).base.volume() / 1000)


def test_caixa_sozinha_em_outro_tamanho():
    p = Parametros(sup_interruptor=True, sup_altura_base=26)   # 150 × 100
    assert sup.erros_suporte(p) == []
    pc = sup.gerar_pecas(p)
    ver = sup.verificar_suporte(p, pc)
    assert ver.ok, ver.problemas
    assert pc.base.volume() < sup.gerar_pecas(Parametros(sup_altura_base=26)).base.volume()


@pytest.mark.parametrize("mud,trecho", [
    ({"sup_altura_base": 25}, "encaixe + 18"),
    ({"sup_led": 10, "largura": 80}, "bateria no LED"),
    ({"largura": 40}, "não cabe na base"),
])
def test_recusas_do_botao(mud, trecho):
    p = produto(**mud)
    erros = sup.erros_suporte(p)
    assert any(trecho in e for e in erros), erros


def _cinza():
    _, cinza, _ = abrir_arquivo(IMG)
    return cinza


def test_exporta_as_4_pecas_tudo_ou_nada(tmp_path):
    p = produto()
    cinza = _cinza()
    r = recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao)
    res = exportar(cinza, r, p, str(tmp_path), "cliente", modelo_de_negocio=M.rotulo)
    nomes = sorted(os.path.basename(a) for a in res.arquivos)
    assert nomes == sorted(["litofania_cliente.stl", "base_cliente.stl", "refletor_cliente.stl",
                            "tampa_cliente.stl", "previa_luz_cliente.png", "info_cliente.json"])
    assert sorted(os.listdir(tmp_path)) == nomes          # nada de .parcial sobrando
    info = json.load(open(tmp_path / "info_cliente.json", encoding="utf-8"))
    assert info["modelo_de_negocio"] == "100112 Luminária de Litofania 135 × 90"
    assert info["suporte"]["interruptor_x_mm"] == 38.5
    assert np.allclose(info["medidas"]["dimensoes_mm"], [111.64, 34.03, 90.00], atol=0.05)
    assert info["medidas"]["volume_cm3"] == pytest.approx(20.96, rel=0.01)
    tri = ler_stl_binario(str(tmp_path / "base_cliente.stl"))
    assert tri.reshape(-1, 3)[:, 2].min() == pytest.approx(0, abs=1e-4)


def test_exportacao_normal_nao_tem_modelo(tmp_path):
    p = Parametros(passo=0.5)
    cinza = _cinza()
    res = exportar(cinza, recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao), p, str(tmp_path), "n")
    assert "modelo_de_negocio" not in res.info


def test_falha_no_suporte_nao_grava_nada(tmp_path, monkeypatch):
    p = produto(passo=0.5)
    cinza = _cinza()
    r = recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao)
    original = sup.verificar_suporte

    def reprovar(*a, **k):
        v = original(*a, **k)
        v.problemas.append("falha forçada")
        return v
    monkeypatch.setattr(sup, "verificar_suporte", reprovar)
    with pytest.raises(ErroExportacao, match="Nenhum arquivo foi gravado"):
        exportar(cinza, r, p, str(tmp_path / "x"), "c", modelo_de_negocio=M.rotulo)
    assert not os.path.exists(tmp_path / "x") or os.listdir(tmp_path / "x") == []


def test_falha_ao_gravar_a_tampa_apaga_tudo(tmp_path, monkeypatch):
    p = produto(passo=0.5)
    cinza = _cinza()
    r = recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao)
    original = exp_mod.gravar_stl

    def gravar(malha, caminho, *a, **k):
        if "tampa_" in os.path.basename(caminho):
            raise OSError("disco cheio (forçado)")
        return original(malha, caminho, *a, **k)
    monkeypatch.setattr(exp_mod, "gravar_stl", gravar)
    with pytest.raises(OSError):
        exportar(cinza, r, p, str(tmp_path), "c", modelo_de_negocio=M.rotulo)
    assert os.listdir(tmp_path) == []


def test_cancelar_no_meio_apaga_tudo(tmp_path):
    p = produto(passo=0.5)
    cinza = _cinza()
    r = recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao)
    msgs = []

    def cancelado():
        return any("refletor" in m for m in msgs)
    with pytest.raises(InterruptedError):
        exportar(cinza, r, p, str(tmp_path), "c", progresso=lambda f, m: msgs.append(m), cancelado=cancelado,
                 modelo_de_negocio=M.rotulo)
    assert os.listdir(tmp_path) == []


def test_projeto_guarda_o_furo_e_antigo_abre_sem(tmp_path):
    dados = open(IMG, "rb").read()
    cinza, _ = abrir_bytes(dados)
    p = produto(passo=0.5)
    r = recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao)
    caminho = str(tmp_path / "p.litofania")
    projeto_mod.salvar(caminho, projeto_mod.Projeto(dados, "imagem_teste.png", r, p, "c"))
    pr = projeto_mod.abrir(caminho)
    assert pr.parametros == p and pr.parametros.sup_interruptor
    a = exportar(cinza, r, p, str(tmp_path / "a"), "c", modelo_de_negocio=M.rotulo)
    b = exportar(abrir_bytes(pr.foto_bytes)[0], pr.recorte, pr.parametros,
                 str(tmp_path / "b"), "c", modelo_de_negocio=M.rotulo)
    for nome in ("litofania_c.stl", "base_c.stl", "refletor_c.stl", "tampa_c.stl"):
        h = [hashlib.sha256(open(os.path.join(x.pasta, nome), "rb").read()[80:]).hexdigest() for x in (a, b)]
        assert h[0] == h[1], nome
    d = p.para_dict()
    d.pop("sup_interruptor")
    assert Parametros.de_dict(d).sup_interruptor is False
