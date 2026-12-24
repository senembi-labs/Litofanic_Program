"""Placa de logo: os casos de referencia/test_placa_logo.py e os critérios de aceite do pedido de 23/12/2026."""
import io
import json
import os

import cv2
import numpy as np
import pytest
from PIL import Image

from litofania.nucleo import placa_logo as pl
from litofania.nucleo.malha import ler_stl_binario

DADOS = os.path.join(os.path.dirname(__file__), "dados", "logo")


def config(nome, **kw):
    with open(os.path.join(DADOS, nome + ".json"), encoding="utf-8") as f:
        return {**json.load(f), **kw}


def imagem(nome):
    with open(os.path.join(DADOS, nome), "rb") as f:
        return pl.carregar_logo(f.read())


def pela_config(cfg, img=None):
    pl.checar_config(cfg)
    img = imagem(cfg["png"]) if img is None else img
    sil = pl.silhueta_de_config(img, cfg)
    rot, partes = pl.partes_de_config(cfg, img, sil)
    return pl.calcular(img, sil, rot, partes, pl.parametros_de_config(cfg), pl.furos_de_config(cfg),
                       cfg.get("engrenagens", ()))


def desenho(larg, alt):
    """Moldura retangular com um bloco dentro, sobre fundo transparente (igual à referência)."""
    img = np.zeros((alt + 40, larg + 40, 4), np.uint8)
    cv2.rectangle(img, (20, 20), (19 + larg, 19 + alt), (0, 0, 200, 255), 30)
    img[:20], img[alt + 20:], img[:, :20], img[:, larg + 20:] = 0, 0, 0, 0
    cv2.rectangle(img, (larg // 3, alt // 3), (larg // 2, alt // 2), (0, 0, 200, 255), -1)
    return img


def malha_fechada(caminho):
    tri = ler_stl_binario(caminho).reshape(-1, 3)
    _, inv = np.unique(np.round(tri, 5), axis=0, return_inverse=True)
    F = inv.reshape(-1, 3)
    e = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    _, cont = np.unique(e, axis=0, return_counts=True)
    return bool((cont == 2).all())


@pytest.fixture(scope="module")
def senembi():
    return pela_config(config("senembi"))


@pytest.fixture(scope="module")
def seu_logo():
    return pela_config(config("seu_logo"))


# ------------------------------------------------------------ tabela de aceite
@pytest.mark.parametrize("nome,mm,cm3", [("senembi", [240, 99.14, 7.2], 105.32),
                                         ("seu_logo", [240, 85.17, 7.2], 89.32)])
def test_exemplos(request, nome, mm, cm3):
    r = request.getfixturevalue(nome)
    assert r.ok and not r.problemas_suporte
    assert r.info["pecas"]["placa"]["mm"] == pytest.approx(mm, abs=.05)
    assert r.info["pecas"]["placa"]["cm3"] == pytest.approx(cm3, rel=.01)
    assert r.info["pecas"]["suporte"]["mm"] == pytest.approx([200, 60, 12.08], abs=.05)
    assert r.info["trocas_Z_mm"] == [4.0, 5.6]
    assert set(r.por_cor) == {"cor1_base", "cor2", "cor3"}
    assert min(r.tombamento.values()) >= 10
    assert r.info["suporte"]["interferencia_mm3"] < 0.5


def test_exportacao_com_acento(tmp_path, seu_logo):
    p = pl.parametros_de_config(config("seu_logo"))
    pasta = tmp_path / "Ação e Família" / "Seu Logo"
    r = pl.exportar_placa(seu_logo, str(pasta), "Seu Logo ç", p)
    n = "Seu_Logo_ç"
    esperado = {f"placa_{n}.stl", f"suporte_{n}.stl", f"por_cor/placa_{n}_cor1_base.stl",
                f"por_cor/placa_{n}_cor2.stl", f"por_cor/placa_{n}_cor3.stl", f"previa_{n}.png", f"info_{n}.json"}
    assert set(r.arquivos) == esperado
    for a in esperado:
        assert (pasta / a).exists()
        if a.endswith(".stl"):
            assert malha_fechada(str(pasta / a)), a
    # por cor: mesma origem, cores 2 e 3 na altura em que ficam na placa
    caixas = {k: ler_stl_binario(str(pasta / "por_cor" / f"placa_{n}_{k}.stl")).reshape(-1, 3)
              for k in ("cor1_base", "cor2", "cor3")}
    assert caixas["cor1_base"][:, 2].min() == pytest.approx(0, abs=1e-4)
    assert caixas["cor2"][:, 2].min() == pytest.approx(4.0, abs=1e-4)
    assert caixas["cor3"][:, 2].min() == pytest.approx(5.6, abs=1e-4)
    assert caixas["cor3"][:, 2].max() == pytest.approx(7.2, abs=1e-4)
    unica = ler_stl_binario(str(pasta / f"placa_{n}.stl")).reshape(-1, 3)
    assert unica[:, :2].min(0) == pytest.approx(caixas["cor1_base"][:, :2].min(0), abs=1e-3)
    info = json.loads((pasta / f"info_{n}.json").read_text(encoding="utf-8"))
    assert info["aprovada"] and info["trocas_Z_mm"] == [4.0, 5.6]
    assert sum(info["cm3_por_cor"].values()) == pytest.approx(info["pecas"]["placa"]["cm3"], rel=1e-3)
    assert not list(pasta.rglob("*.parcial"))


def test_so_peca_unica_ou_so_por_cor(tmp_path, seu_logo):
    p = pl.parametros_de_config(config("seu_logo"))
    p.exportar_por_cor = False
    r = pl.exportar_placa(seu_logo, str(tmp_path / "a"), "x", p)
    assert not any(a.startswith("por_cor") for a in r.arquivos)
    p.exportar_por_cor, p.exportar_unica = True, False
    r = pl.exportar_placa(seu_logo, str(tmp_path / "b"), "x", p)
    assert "placa_x.stl" not in r.arquivos and "por_cor/placa_x_cor2.stl" in r.arquivos


def test_fundo_liso_escuro_igual_ao_transparente(seu_logo):
    img = imagem("seu_logo_arte.png").astype(np.float32)
    a = img[:, :, 3:] / 255
    liso = np.dstack([(img[:, :, :3] * a + 20 * (1 - a)).astype(np.uint8), np.full(img.shape[:2], 255, np.uint8)])
    assert not pl.tem_transparencia(liso)
    r = pela_config(config("seu_logo", fundo="auto"), liso)
    assert r.info["pecas"]["placa"]["mm"] == pytest.approx([240, 85.17, 7.2], abs=.3)
    assert r.info["pecas"]["placa"]["cm3"] == pytest.approx(89.32, rel=.01)
    # e pelo caminho da tela (sugestão automática, sem JSON)
    sil = pl.silhueta(liso, "auto")
    rot, partes = pl.sugerir_partes(liso, sil)
    r2 = pl.calcular(liso, sil, rot, partes, pl.ParametrosPlaca(margem_inferior=9.7))
    assert r2.info["pecas"]["placa"]["cm3"] == pytest.approx(89.32, rel=.02)


def test_duas_cores_200x200():
    img = desenho(800, 960)
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    for pt in partes:
        pt.nivel = "top"          # com 2 cores tudo vai para 5,6 mm
    r = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca(cores=2, largura=200, altura=200))
    assert r.ok
    assert r.info["pecas"]["placa"]["mm"] == pytest.approx([200, 200, 5.6], abs=.05)
    assert r.info["trocas_Z_mm"] == [4.0]
    assert set(r.por_cor) == {"cor1_base", "cor2"}


def test_altura_fixa_nao_distorce():
    img = desenho(900, 300)
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    r = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca(largura=200, altura=200))
    W, H = r.contornos.W, r.contornos.H
    b = r.contornos.low.bounds()
    larg, alt = b[2] - b[0], b[3] - b[1]
    assert (W, H) == (200, 200)
    assert larg / alt == pytest.approx(900 / 300, rel=.01)          # proporção do desenho mantida
    assert (b[0] + b[2]) / 2 == pytest.approx(100, abs=.1)          # centralizado


def test_placa_alta_ganha_suporte_mais_fundo():
    img = desenho(900, 900)
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    r = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca())
    assert r.info["pecas"]["placa"]["mm"][:2] == pytest.approx([240, 242.5], abs=.05)
    assert r.profundidade > 60
    assert min(r.tombamento.values()) >= 10


@pytest.mark.parametrize("kw", [dict(margem_inferior=8), dict(cores=2), dict(elementos=[])])
def test_recusa_config(kw):
    with pytest.raises(ValueError):
        pl.checar_config(config("seu_logo", **kw))


def test_recusas_da_tela(tmp_path):
    img = imagem("seu_logo_arte.png")
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    with pytest.raises(pl.ErroPlaca, match="margem inferior"):
        pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca(margem_inferior=8))
    sem_relevo = [pl.Parte(pt.id, pt.nome, "base" if i == 0 else "ignorar") for i, pt in enumerate(partes)]
    with pytest.raises(pl.ErroPlaca, match="relevo"):
        pl.calcular(img, sil, rot, sem_relevo, pl.ParametrosPlaca())
    assert not list(tmp_path.iterdir())


def test_sem_suporte_estavel_exporta_so_a_placa(tmp_path, monkeypatch):
    img = desenho(900, 900)
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    monkeypatch.setattr(pl, "PROF_MAX", 60.0)
    r = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca())
    assert r.ok and r.problemas_suporte and r.suporte is None
    with pytest.raises(pl.ErroPlaca):
        pl.exportar_placa(r, str(tmp_path / "x"), "x", pl.ParametrosPlaca())
    assert not (tmp_path / "x").exists()
    e = pl.exportar_placa(r, str(tmp_path / "y"), "x", pl.ParametrosPlaca(), so_placa=True)
    assert "suporte_x.stl" not in e.arquivos and "placa_x.stl" in e.arquivos


# ------------------------------------------------------------ tela: sugestão e edição das partes
@pytest.mark.parametrize("arq,maior,n_partes", [("logo_senembi.png", (590, 395, 1300, 505), 4),
                                                ("seu_logo_arte.png", (1045, 0, 2975, 678), 3)])
def test_sugestao_maior_texto_em_destaque(arq, maior, n_partes):
    img = imagem(arq)
    sil = pl.silhueta(img, "auto")
    rot, partes = pl.sugerir_partes(img, sil)
    tops = [pt for pt in partes if pt.nivel == "top"]
    assert len(tops) == 1 and all(pt.nivel == "low" for pt in partes if pt is not tops[0])
    x0, y0, x1, y1 = maior
    m = rot == tops[0].id
    assert m[y0:y1, x0:x1].sum() / m.sum() > 0.97
    assert len(partes) >= n_partes


@pytest.mark.parametrize("arq,cfg,cm3", [("logo_senembi.png", "senembi", 105.32),
                                         ("seu_logo_arte.png", "seu_logo", 89.32)])
def test_so_pela_tela_chega_perto_da_referencia(arq, cfg, cm3):
    c = config(cfg)
    img = imagem(arq)
    sil = pl.silhueta(img, "auto")
    rot, partes = pl.sugerir_partes(img, sil)
    r = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca(margem_inferior=c["margem_inferior"]))
    assert r.ok
    ref = pela_config(c).info["pecas"]["placa"]["mm"]
    assert r.info["pecas"]["placa"]["mm"] == pytest.approx(ref, abs=.05)
    assert r.info["pecas"]["placa"]["cm3"] == pytest.approx(cm3, rel=.02)


def test_juntar_dividir_separar():
    img = imagem("seu_logo_arte.png")
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    total = (rot > 0).sum()
    ids = [pt.id for pt in partes]
    partes = pl.juntar(rot, partes, ids[:2])
    assert len(partes) == len(ids) - 1 and (rot > 0).sum() == total
    alvo = partes[0].id
    partes = pl.dividir_retangulo(rot, partes, alvo, (0, 0, 500, 1000))
    assert len(partes) == len(ids) and (rot > 0).sum() == total
    novo = partes[-1].id
    assert (rot[:, :500] == novo).any() and not (rot[:, 500:] == novo).any()
    antes = len(partes)
    partes = pl.separar_por_cor(rot, img, partes, partes[0].id)     # ícone azul + texto cinza
    assert len(partes) >= antes and (rot > 0).sum() == total


def test_mostrar_a_base_recorta_qualquer_forma():
    img = desenho(600, 400)
    sil = pl.silhueta(img, None)
    rot = np.zeros(sil.shape, np.int32)
    rot[sil] = 1
    rot[160:260, 200:320][sil[160:260, 200:320]] = 2        # o bloco do meio
    partes = [pl.Parte(1, "moldura", "low"), pl.Parte(2, "bloco", "base")]
    com = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca(gerar_suporte=False))
    partes[1].nivel = "ignorar"
    sem = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca(gerar_suporte=False))
    assert com.contornos.low.area() == pytest.approx(sem.contornos.low.area(), rel=.01)
    assert com.info["pecas"]["placa"]["mm"][:2] == pytest.approx(sem.info["pecas"]["placa"]["mm"][:2], abs=.01)
    partes[1].nivel = "low"
    cheio = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca(gerar_suporte=False))
    assert cheio.contornos.low.area() > com.contornos.low.area() + 100


def test_texto_extra_vira_parte_e_aumenta_a_altura():
    img = imagem("seu_logo_arte.png")
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    p = pl.ParametrosPlaca()
    base = pl.calcular(img, sil, rot, partes, p)
    h = int(6 * pl.px_por_mm_aprox(sil, p))
    m = pl.mascara_texto_pillow("Ação & Família", "DejaVuSans-Bold.ttf", h)
    img2, rot2, sil2 = pl.anexar_texto(img, rot, sil, m)
    r = pl.calcular(img2, sil2, rot2, partes + [pl.Parte(pl.ID_TEXTO_EXTRA, "Texto extra", "low")], p)
    assert r.contornos.H > base.contornos.H + 5


def test_avisos_pixels_e_alturas():
    img = imagem("logo_senembi.png")       # 4,6 px/mm em 240 mm
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    r = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca(z_low=5.5))
    assert any("pixels por milímetro" in a for a in r.avisos)
    assert any("5.5 mm" in a and "0.16" in a for a in r.avisos)
    assert not pl.ParametrosPlaca().avisos_alturas()


def test_mesa_pequena_so_avisa():
    img = imagem("seu_logo_arte.png")
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    r = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca(mesa_x=220, mesa_y=220))
    assert r.ok and any("não cabe na mesa" in a for a in r.avisos)


def test_exif_e_imagem_grande():
    a = np.zeros((400, 3600, 3), np.uint8)
    a[100:300, 200:3400] = 255
    im = Image.fromarray(a)
    exif = Image.Exif()
    exif[0x0112] = 6                       # girar 90°
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif)
    out = pl.carregar_logo(buf.getvalue())
    assert max(out.shape[:2]) <= pl.LADO_MAX_PX
    assert out.shape[0] > out.shape[1]     # ficou em pé


def test_projeto_guarda_partes_e_medidas(tmp_path):
    with open(os.path.join(DADOS, "seu_logo_arte.png"), "rb") as f:
        dados = f.read()
    img = pl.carregar_logo(dados)
    sil = pl.silhueta(img, "auto")
    rot, partes = pl.sugerir_partes(img, sil)
    partes[0].nivel, partes[0].nome = "mid", "Ícone"
    p = pl.ParametrosPlaca(largura=200, cores=3, texto_extra="Ação")
    caminho = str(tmp_path / "Projeto ç.placalogo")
    pl.salvar_projeto(caminho, pl.ProjetoPlaca(dados, "seu logo.png", rot, partes, p, "Saída"))
    pr = pl.abrir_projeto(caminho)
    assert pr.logo_bytes == dados and np.array_equal(pr.rotulos, rot)
    assert pr.partes[0].nome == "Ícone" and pr.partes[0].nivel == "mid"
    assert pr.parametros == p and pr.nome_saida == "Saída"


# ------------------------------------------------------------ fluxo novo (0.4.0): placa fixa + textos + logo opcional
def test_placa_so_com_texto():
    p = pl.ParametrosPlaca(altura=100)
    els = [pl.Elemento(1, "texto", 120, 60, texto="Adega do Zé", fonte="DejaVuSans-Bold.ttf", altura_letra=20,
                       nivel="top"),
           pl.Elemento(2, "texto", 120, 25, texto="desde 1998", fonte="DejaVuSans.ttf", altura_letra=8, nivel="low")]
    r = pl.calcular(None, None, None, None, p, elementos=els)
    assert r.ok and r.info["pecas"]["placa"]["mm"] == pytest.approx([240, 100, 7.2], abs=.01)
    b = r.contornos.top.bounds()
    assert b[3] - b[1] == pytest.approx(20, abs=.6)                  # altura da tinta = altura_letra
    assert (b[0] + b[2]) / 2 == pytest.approx(120, abs=.3) and (b[1] + b[3]) / 2 == pytest.approx(60, abs=.3)
    assert set(r.por_cor) == {"cor1_base", "cor2", "cor3"}
    assert r.info["elementos"][0]["texto"] == "Adega do Zé"


def test_logo_posicionado_e_redimensionado():
    img = imagem("seu_logo_arte.png")
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    p = pl.ParametrosPlaca(largura=200, altura=150)
    cx = pl.caixa_logo_px(sil, rot, partes)
    lg = pl.Elemento(1, "logo", x=90, y=80, largura=120)
    r = pl.calcular(img, sil, rot, partes, p, elementos=[lg])
    b = r.contornos.low.bounds()
    assert b[2] - b[0] == pytest.approx(120, abs=.5)
    assert b[3] - b[1] == pytest.approx(120 * (cx[3] - cx[1]) / (cx[2] - cx[0]), abs=.5)   # sem distorcer
    assert ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) == pytest.approx((90, 80), abs=.5)
    assert r.info["pecas"]["placa"]["mm"][:2] == pytest.approx([200, 150], abs=.01)


def test_elemento_fora_da_placa_avisa_e_corta():
    p = pl.ParametrosPlaca(altura=80)
    els = [pl.Elemento(1, "texto", 230, 40, texto="BORDA", fonte="DejaVuSans-Bold.ttf", altura_letra=15)]
    r = pl.calcular(None, None, None, None, p, elementos=els)
    assert r.ok and any("borda" in a for a in r.avisos)
    assert r.contornos.top.bounds()[2] <= 240 + 1e-6


def test_texto_inteiro_fora_da_placa_e_ignorado():
    # achado no teste da 0.4.0: o texto todo fora deixava o nível vazio e o arquivo por cor "não fechado"
    p = pl.ParametrosPlaca(altura=100)
    dentro = pl.Elemento(1, "texto", 120, 60, texto="Adega", fonte="DejaVuSans-Bold.ttf", altura_letra=15)
    fora = pl.Elemento(2, "texto", 120, -20, texto="desde 1980", fonte="DejaVuSans.ttf", altura_letra=8,
                       nivel="low")
    r = pl.calcular(None, None, None, None, pl.ParametrosPlaca(altura=100, cores=3), elementos=[dentro, fora])
    assert r.ok, r.problemas
    assert any('"desde 1980" está fora da placa' in a for a in r.avisos)
    so = pl.calcular(None, None, None, None, p, elementos=[pl.Elemento(**dentro.para_dict())])
    assert r.contornos.low.area() == pytest.approx(so.contornos.low.area(), rel=1e-6)
    with pytest.raises(pl.ErroPlaca, match="fora da placa"):
        pl.calcular(None, None, None, None, p, elementos=[fora])


def test_texto_na_faixa_do_suporte_e_recusado():
    p = pl.ParametrosPlaca(altura=80)
    els = [pl.Elemento(1, "texto", 120, 6, texto="baixo", fonte="DejaVuSans-Bold.ttf", altura_letra=6)]
    r = pl.calcular(None, None, None, None, p, elementos=els)
    assert not r.ok and any("bateria no suporte" in x for x in r.problemas)


def test_sem_texto_nem_logo_e_recusado():
    with pytest.raises(pl.ErroPlaca, match="não tem relevo"):
        pl.calcular(None, None, None, None, pl.ParametrosPlaca(altura=80),
                    elementos=[pl.Elemento(1, "texto", 120, 40, texto="  ")])


def test_projeto_v2_sem_logo(tmp_path):
    p = pl.ParametrosPlaca(altura=120, cores=2)
    els = [pl.Elemento(1, "texto", 100, 50, texto="Ação", altura_letra=10, nivel="low")]
    c = str(tmp_path / "só texto.placalogo")
    pl.salvar_projeto(c, pl.ProjetoPlaca(None, "", None, [], p, "x", "", els))
    pr = pl.abrir_projeto(c)
    assert pr.logo_bytes is None and pr.elementos == els and pr.parametros == p


def test_projeto_v1_converte_para_elementos():
    img = imagem("seu_logo_arte.png")
    sil = pl.silhueta(img, None)
    rot, partes = pl.sugerir_partes(img, sil)
    antigo = pl.calcular(img, sil, rot, partes, pl.ParametrosPlaca())        # fluxo 0.3.0
    p = pl.ParametrosPlaca()
    els = pl.converter_v1(p, sil, rot, partes)
    novo = pl.calcular(img, sil, rot, partes, p, elementos=els)
    assert p.altura == pytest.approx(antigo.contornos.H, abs=.01)
    assert novo.info["pecas"]["placa"]["cm3"] == pytest.approx(antigo.info["pecas"]["placa"]["cm3"], rel=1e-3)
    p2 = pl.ParametrosPlaca(texto_extra="Ação", texto_fonte="DejaVuSans-Bold.ttf")
    els2 = pl.converter_v1(p2, sil, rot, partes)
    assert [e.tipo for e in els2] == ["logo", "texto"] and p2.altura > p.altura and not p2.texto_extra
    r = pl.calcular(img, sil, rot, partes, p2, elementos=els2)
    assert r.ok
