"""Placa de logo: painel de mesa com o logo em relevo, 2 ou 3 cores por altura, e suporte inclinado a 60°.

Reescrita de referencia/placa_logo.py (pedido de 23/12/2026) só com manifold3d (CrossSection = Clipper2)
e OpenCV, as mesmas bibliotecas que o app Android vai usar. Sem shapely/trimesh.

Medidas em mm. Placa: X = largura, Y = altura do desenho, Z = espessura, relevo em +Z.
Não é litofania: cada parte do logo recebe uma altura fixa, e a altura define a cor (troca por camada).

As partes vêm de um MAPA DE RÓTULOS (um inteiro por pixel da imagem) + a lista de partes com o nível de cada
uma. A tela monta esse mapa (sugestão automática + correções); a configuração da referência (caixas em px)
também é aceita, para os testes de aceite.
"""
from __future__ import annotations

import io
import json
import math
import os
from dataclasses import asdict, dataclass, field

import cv2
import manifold3d as m3
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

# ------------------------------------------------------------ constantes (iguais à referência)
NIVEIS = ("top", "mid", "low")
UPS = 3                 # superamostragem da máscara
DETALHE_MIN = 0.45      # some o que for mais fino que isso (mm)
AREA_MIN = 0.8          # mm²: some ilha menor que isso
FINO_DETALHE, FINO_AREA, FINO_ENGROSSAR = 0.15, 0.1, 0.2   # texto pequeno
LETRA_PEQUENA_MM = 4.0
SIMPL = 0.035
DIST_FUNDO = 30.0       # distância Lab (8 bits) para um pixel deixar de ser fundo
LADO_MAX_PX = 3000      # imagens maiores são reduzidas antes do cálculo

ANGULO = 60.0
ENCAIXE = 8.0
FUNDO_MIN = 3.0
RASGO_Y = 16.0
PROF_MIN, PROF_MAX, PROF_PASSO = 60.0, 160.0, 5.0
TOMBA_MIN = 10.0
CHEIO_PLACA, CHEIO_SUPORTE = .45, .35   # fração de material impresso (estimativa)
Q_REDONDO = 64          # segmentos por volta nos arredondamentos (shapely: 16 por quadrante)
LIMITE_INTERFERENCIA_MM3 = 0.5

OPCOES_TELA = {          # opção na tela -> nível no gerador
    "Destaque alto": "top", "Destaque": "mid", "Relevo": "low", "Mostrar a base": "base", "Ignorar": "ignorar"}
NIVEL_PARA_OPCAO = {v: k for k, v in OPCOES_TELA.items()}


class ErroPlaca(Exception):
    pass


# ------------------------------------------------------------ parâmetros
@dataclass
class ParametrosPlaca:
    largura: float = 240.0
    altura: float = 0.0              # 0 = automática pela proporção do logo
    cores: int = 3                   # 3 ou 2
    margem: float = 7.0
    margem_inferior: float = 9.5
    raio_canto: float = 5.0
    gerar_suporte: bool = True
    folga: float = 0.15              # do rasgo do suporte, por lado
    z_base: float = 4.0
    z_low: float = 5.6
    z_mid: float = 6.4
    z_top: float = 7.2
    mesa_x: float = 260.0
    mesa_y: float = 260.0
    texto_fino_auto: bool = True     # limites menores e traço engrossado em letras de até ~4 mm
    fundo: str = "auto"              # "auto" (transparência, ou cor das bordas se não houver) | "#rrggbb"
    tolerancia_fundo: float = DIST_FUNDO
    texto_extra: str = ""
    texto_fonte: str = "Arial"       # família (tela) ou arquivo .ttf (MCP)
    texto_negrito: bool = True
    texto_altura: float = 6.0        # mm, altura das letras maiúsculas (aprox.)
    cor1: str = "#1e1e1e"            # cores de tela (só prévia)
    cor2: str = "#6ec83c"
    cor3: str = "#f5f5f5"
    exportar_unica: bool = True
    exportar_por_cor: bool = True

    def z(self) -> dict:
        return {"base": self.z_base, "low": self.z_low, "mid": self.z_mid, "top": self.z_top}

    def trocas(self) -> list[float]:
        return [self.z_base] if self.cores == 2 else [self.z_base, self.z_low]

    def para_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def de_dict(cls, d: dict) -> "ParametrosPlaca":
        nomes = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in nomes})

    def erros(self) -> list[str]:
        e = []
        if self.largura <= 2 * self.margem + 10:
            e.append("A largura é pequena demais para as margens.")
        if self.altura and self.altura <= self.margem + self.margem_inferior + 5:
            e.append("A altura fixa é pequena demais para as margens.")
        if self.margem_inferior < ENCAIXE + 1:
            e.append(f"A margem inferior precisa ter pelo menos {ENCAIXE + 1:g} mm, para o relevo não bater "
                     "no suporte.")
        if self.cores not in (2, 3):
            e.append("O número de cores precisa ser 2 ou 3.")
        if not (0 < self.z_base < self.z_low < self.z_mid < self.z_top):
            e.append("As alturas precisam crescer: base < relevo < destaque < destaque alto.")
        if self.raio_canto < 0 or self.margem < 0 or self.folga < 0:
            e.append("Raio, margem e folga não podem ser negativos.")
        return e

    def avisos_alturas(self) -> list[str]:
        av = []
        for nome, v in (("base", self.z_base), ("relevo", self.z_low), ("destaque", self.z_mid),
                        ("destaque alto", self.z_top)):
            for cam in (0.16, 0.20):
                if abs(v / cam - round(v / cam)) > 1e-6:
                    av.append(f"A altura de {nome} ({v:g} mm) não é múltipla de {cam:.2f} mm.")
        return av


@dataclass
class Parte:
    id: int
    nome: str
    nivel: str = "low"           # top | mid | low | base | ignorar
    detalhe_min: float | None = None
    area_min: float | None = None
    engrossar: float = 0.0
    sulco: float = 0.0
    fino: bool | None = None     # None = decide sozinho (texto pequeno)

    def para_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def de_dict(cls, d: dict) -> "Parte":
        nomes = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in nomes})


# ------------------------------------------------------------ imagem
def carregar_logo(dados: bytes) -> np.ndarray:
    """BGRA uint8, rotação EXIF aplicada, reduzida para no máximo LADO_MAX_PX no lado maior."""
    im = Image.open(io.BytesIO(dados))
    im.load()
    im = ImageOps.exif_transpose(im)
    im = im.convert("RGBA")
    a = np.asarray(im, np.uint8)
    bgra = np.ascontiguousarray(a[:, :, [2, 1, 0, 3]])
    lado = max(bgra.shape[:2])
    if lado > LADO_MAX_PX:
        f = LADO_MAX_PX / lado
        bgra = cv2.resize(bgra, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    return bgra


def _lab(bgr):
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)


def _lab_de(rgb):
    return _lab(np.uint8([[list(rgb)[::-1]]]))[0, 0]


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def tem_transparencia(img: np.ndarray) -> bool:
    return bool((img[:, :, 3] < 250).mean() > 0.01)


def cor_das_bordas(img: np.ndarray) -> tuple[int, int, int]:
    b = np.concatenate([img[0], img[-1], img[:, 0], img[:, -1]])[:, :3]
    return tuple(int(v) for v in np.median(b, axis=0)[::-1])


def silhueta(img: np.ndarray, fundo, tolerancia: float = DIST_FUNDO, limiar_alfa: int = 127) -> np.ndarray:
    """fundo: None = só a transparência; 'auto' = transparência se houver, senão cor das bordas; [r,g,b] = essa cor."""
    m = img[:, :, 3] > limiar_alfa
    if fundo == "auto":
        if tem_transparencia(img):
            return m
        fundo = cor_das_bordas(img)
    elif isinstance(fundo, str) and fundo.startswith("#"):
        fundo = hex_rgb(fundo)
    if fundo is not None:
        m &= np.sqrt(((_lab(img[:, :, :3]) - _lab_de(fundo)) ** 2).sum(2)) > tolerancia
    return m


def cor_mais_proxima(img, refs):
    L = _lab(img[:, :, :3])
    d = np.stack([((L - _lab_de(c)) ** 2).sum(2) for c in refs])
    return d.argmin(0)


# ------------------------------------------------------------ contornos (CrossSection)
def _area_assinada(p: np.ndarray) -> float:
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _ccw(p: np.ndarray) -> np.ndarray:
    return p if _area_assinada(p) >= 0 else p[::-1]


def _uniao(lista) -> m3.CrossSection:
    lista = [c for c in lista if c is not None and not c.is_empty()]
    if not lista:
        return m3.CrossSection()
    return m3.CrossSection.batch_boolean(lista, m3.OpType.Add)


def _off(cs: m3.CrossSection, d: float, q: int = Q_REDONDO) -> m3.CrossSection:
    if d == 0 or cs.is_empty():
        return cs
    return cs.offset(d, m3.JoinType.Round, quality=q)


def mascara_para_contorno(mask: np.ndarray, s: float, Hpx: int) -> m3.CrossSection:
    """Máscara em px -> contornos em mm (superamostragem UPS, y para cima)."""
    if not mask.any():
        return m3.CrossSection()
    ys, xs = np.where(mask)
    y0, y1, x0, x1 = max(ys.min() - 2, 0), ys.max() + 3, max(xs.min() - 2, 0), xs.max() + 3
    sub = mask[y0:y1, x0:x1].astype(np.float32)
    f = cv2.resize(sub, None, fx=UPS, fy=UPS, interpolation=cv2.INTER_CUBIC) > 0.5
    cnts, hier = cv2.findContours(f.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is None:
        return m3.CrossSection()
    su, HU = s / UPS, Hpx * UPS
    ox, oy = x0 * UPS, y0 * UPS

    def tf(c):
        c = c[:, 0, :].astype(np.float64)
        return np.column_stack([(c[:, 0] + ox + .5) * su, (HU - (c[:, 1] + oy + .5)) * su])
    pecas = []
    for i, c in enumerate(cnts):
        if hier[0][i][3] != -1 or len(c) < 4:
            continue
        fora = m3.CrossSection([_ccw(tf(c))])
        furos, j = [], hier[0][i][2]
        while j != -1:
            if len(cnts[j]) >= 4:
                furos.append(m3.CrossSection([_ccw(tf(cnts[j]))]))
            j = hier[0][j][0]
        pecas.append(fora - _uniao(furos) if furos else fora)
    return _uniao(pecas)


def limpar(g: m3.CrossSection, det: float, area: float) -> m3.CrossSection:
    """Tira traços mais finos que det e ilhas/furos menores que area (mesma regra da referência)."""
    g = _off(_off(g, -det / 2), det / 2)
    out = []
    for peca in g.decompose():
        if peca.area() < area:
            continue
        polys = [np.asarray(p, float) for p in peca.to_polygons()]
        areas = [_area_assinada(p) for p in polys]
        fora = [p for p, a in zip(polys, areas) if a > 0]
        furos = [p for p, a in zip(polys, areas) if a < 0 and -a >= area]
        cs = _uniao([m3.CrossSection([p]) for p in fora])
        if furos:
            cs = cs - _uniao([m3.CrossSection([p[::-1]]) for p in furos])
        out.append(cs)
    return _uniao(out).simplify(SIMPL)


def _retangulo_arredondado(W, H, r, q=128) -> m3.CrossSection:
    caixa = m3.CrossSection([np.array([[0, 0], [W, 0], [W, H], [0, H]], float)])
    return _off(_off(caixa, -r, q), r, q) if r > 0 else caixa


def _circulo(cx, cy, r, n=192) -> m3.CrossSection:
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    return m3.CrossSection([np.column_stack([cx + r * np.cos(t), cy + r * np.sin(t)])])


def _engrenagem(cx, cy, r, dentes) -> m3.CrossSection:
    n = dentes * 4
    pts = np.array([((r if i % 4 in (0, 1) else r * .72) * math.cos(2 * math.pi * i / n),
                     (r if i % 4 in (0, 1) else r * .72) * math.sin(2 * math.pi * i / n)) for i in range(n)])
    g = m3.CrossSection([_ccw(pts)]) - _circulo(0, 0, r * .32, 48)
    return g.translate((cx, cy))


def altura_tipica_letra_px(mask: np.ndarray) -> float:
    """Mediana da altura dos componentes conectados (≈ altura das letras)."""
    n, _, st, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    if n <= 1:
        return 0.0
    hs = st[1:, cv2.CC_STAT_HEIGHT]
    areas = st[1:, cv2.CC_STAT_AREA]
    hs = hs[areas >= max(4, areas.max() * 0.02)]
    return float(np.median(hs)) if len(hs) else 0.0


# ------------------------------------------------------------ texto extra
ID_TEXTO_EXTRA = 65000


def px_por_mm_aprox(sil: np.ndarray, p: ParametrosPlaca) -> float:
    ys, xs = np.where(sil)
    if not len(xs):
        return 10.0
    return (xs.max() - xs.min() + 1) / max(1.0, p.largura - 2 * p.margem)


def mascara_com_altura(desenhar, texto: str, h_px: int) -> np.ndarray:
    """desenhar(texto, tamanho_px) -> máscara. Ajusta o tamanho para a tinta ter h_px de altura."""
    m = desenhar(texto, max(4, h_px))
    yy = np.where(m.any(1))[0]
    if len(yy) and yy.max() - yy.min() + 1 != h_px:
        m = desenhar(texto, max(4, int(round(h_px * h_px / (yy.max() - yy.min() + 1)))))
    return m


def mascara_texto_pillow(texto: str, fonte: str, h_px: int) -> np.ndarray:
    return mascara_com_altura(lambda t, s: _texto_pillow(t, fonte, s), texto, h_px)


def _texto_pillow(texto: str, fonte: str, h_px: int) -> np.ndarray:
    """Texto -> máscara (bool). Fonte: caminho .ttf ou nome de arquivo em C:\\Windows\\Fonts."""
    f = None
    for cand in (fonte, os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts", fonte), "DejaVuSans-Bold.ttf"):
        try:
            f = ImageFont.truetype(cand, h_px)
            break
        except OSError:
            continue
    if f is None:
        f = ImageFont.load_default(h_px)
    caixa = f.getbbox(texto)
    tw, th = caixa[2] - caixa[0] + 4, caixa[3] - caixa[1] + 4
    tela = Image.new("L", (max(1, tw), max(1, th)), 0)
    ImageDraw.Draw(tela).text((2 - caixa[0], 2 - caixa[1]), texto, fill=255, font=f)
    return np.asarray(tela) > 127


def anexar_texto(img: np.ndarray, rotulos: np.ndarray, sil: np.ndarray, mascara: np.ndarray,
                 id_parte: int = ID_TEXTO_EXTRA):
    """Acrescenta a linha de texto (máscara já desenhada) centrada abaixo do logo. Devolve cópias ampliadas."""
    ys, xs = np.where((rotulos > 0) & sil)
    if not len(ys) or not mascara.any():
        return img, rotulos, sil
    yy, xx = np.where(mascara)
    t = mascara[yy.min():yy.max() + 1, xx.min():xx.max() + 1]
    th, tw = t.shape
    gap = max(2, int(round(0.6 * th)))
    H, W = sil.shape
    novo_h = max(H, ys.max() + 1 + gap + th + 4)
    novo_w = max(W, tw + 4)
    dx = (novo_w - W) // 2

    def ampliar(a):
        out = np.zeros((novo_h, novo_w) + a.shape[2:], a.dtype)
        out[:H, dx:dx + W] = a
        return out
    img2, rot2, sil2 = ampliar(img), ampliar(rotulos), ampliar(sil)
    cx = dx + (xs.min() + xs.max()) // 2
    y0 = ys.max() + 1 + gap
    x0 = int(min(max(0, cx - tw // 2), novo_w - tw))
    alvo = (slice(y0, y0 + th), slice(x0, x0 + tw))
    rot2[alvo][t] = id_parte
    sil2[alvo] |= t
    img2[alvo][t] = (40, 40, 40, 255)
    return img2, rot2, sil2


# ------------------------------------------------------------ contornos da placa
@dataclass
class Contornos:
    placa: m3.CrossSection
    low: m3.CrossSection
    mid: m3.CrossSection
    top: m3.CrossSection
    W: float
    H: float
    escala: float                   # mm por px
    perdidos: list = field(default_factory=list)   # partes que perderam > 10% da área
    caixas_perdidas: list = field(default_factory=list)
    fora: list = field(default_factory=list)       # avisos de posição (fluxo com elementos)


def contornos(img: np.ndarray, sil: np.ndarray, rotulos: np.ndarray, partes: list[Parte], p: ParametrosPlaca,
              furos_circ=(), engrenagens=(), cancelado=lambda: False) -> Contornos:
    """Placa e regiões de cada nível, em mm. É também a fonte da prévia."""
    erros = p.erros()
    if erros:
        raise ErroPlaca(" ".join(erros))
    Hpx, Wpx = sil.shape
    W, marg, mb = p.largura, p.margem, p.margem_inferior
    usadas = [pt for pt in partes if pt.nivel != "ignorar"]
    com_relevo = [pt for pt in usadas if pt.nivel in NIVEIS]
    mascaras = {pt.id: (rotulos == pt.id) & sil for pt in usadas}
    if not com_relevo or not any(mascaras[pt.id].any() for pt in com_relevo):
        raise ErroPlaca("Nenhuma parte do logo tem relevo: escolha Relevo, Destaque ou Destaque alto em pelo "
                        "menos uma parte.")
    tudo = np.any([mascaras[pt.id] for pt in usadas], axis=0)
    ys, xs = np.where(tudo)
    ax0, ax1, ay0, ay1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    s = (W - 2 * marg) / (ax1 - ax0)
    if p.altura:
        H = float(p.altura)
        s = min(s, (H - mb - marg) / (ay1 - ay0))
    else:
        H = round(mb + (ay1 - ay0) * s + marg, 2)
    dx = (W - (ax1 - ax0) * s) / 2 - ax0 * s
    dy = mb + ((H - mb - marg) - (ay1 - ay0) * s) / 2 - (Hpx - ay1) * s

    def ponto(c):
        return c[0] * s + dx, (Hpx - c[1]) * s + dy

    lv = {"low": [], "mid": [], "top": []}
    furos, perdidos, caixas = [], [], []
    _regioes_logo(sil, rotulos, usadas, p, s, dx, dy, lv, furos, perdidos, caixas, cancelado)
    for e in engrenagens:
        nivel = "low" if p.cores == 2 else e.get("nivel", "top")
        lv[nivel].append(_engrenagem(*ponto(e["centro_px"]), e["raio_px"] * s, e.get("dentes", 8)))
    for f in furos_circ:
        furos.append(_circulo(*ponto(f["centro_px"]), f["raio_px"] * s, 192))
    return _montar_niveis(W, H, p, lv, furos, s, perdidos, caixas)


def _limites(fino: bool, pt: "Parte | None" = None):
    det = pt.detalhe_min if pt is not None and pt.detalhe_min is not None else (FINO_DETALHE if fino else DETALHE_MIN)
    area = pt.area_min if pt is not None and pt.area_min is not None else (FINO_AREA if fino else AREA_MIN)
    eng = (pt.engrossar if pt is not None else 0.0) or \
        (FINO_ENGROSSAR if fino and (pt is None or pt.detalhe_min is None) else 0.0)
    return det, area, eng


def _regioes_logo(sil, rotulos, usadas, p, s, dx, dy, lv, furos, perdidos, caixas, cancelado=lambda: False):
    Hpx = sil.shape[0]
    for pt in usadas:
        if cancelado():
            raise InterruptedError
        m = (rotulos == pt.id) & sil
        if not m.any():
            continue
        fino = pt.fino
        if fino is None:
            fino = p.texto_fino_auto and 0 < altura_tipica_letra_px(m) * s <= LETRA_PEQUENA_MM
        det, area, eng = _limites(fino, pt)
        g = limpar(mascara_para_contorno(m, s, Hpx), det, area)
        if eng:
            g = _off(g, eng)
        if pt.sulco:
            g = _off(g, -pt.sulco / 2)
        px = m.sum() * s * s
        if pt.nivel in NIVEIS and px and g.area() < .9 * px:
            perdidos.append(dict(parte=pt.nome, area_perdida_pct=round(100 * (1 - g.area() / px), 1)))
            yy, xx = np.where(m)
            caixas.append([int(xx.min()), int(yy.min()), int(xx.max()) + 1, int(yy.max()) + 1])
        g = g.translate((dx, dy))
        if pt.nivel == "base":
            furos.append(g)
            continue
        lv["low" if p.cores == 2 else pt.nivel].append(g)   # com 2 cores todo o relevo vai para low


def _montar_niveis(W, H, p, lv, furos, s, perdidos, caixas) -> Contornos:
    furo = _uniao(furos)
    placa = _retangulo_arredondado(W, H, p.raio_canto)
    reg = {k: (_uniao(v) ^ placa) for k, v in lv.items()}
    alto = reg["mid"] + reg["top"]
    # todo mid/top tem low embaixo; "Mostrar a base" só não apaga o que é mid/top
    low = (reg["low"] - furo) + alto
    mid = reg["mid"] - reg["top"]
    return Contornos(placa, low, mid, reg["top"], W, H, s, perdidos, caixas)


# ------------------------------------------------------------ fluxo novo: placa fixa + elementos posicionados
PPM_TEXTO = 20.0          # px por mm ao desenhar texto


@dataclass
class Elemento:
    """Texto ou logo sobre a placa. x, y = centro da caixa da tinta, em mm (origem no canto inferior
    esquerdo da placa, Y para cima)."""
    id: int
    tipo: str = "texto"           # "texto" | "logo"
    x: float = 120.0
    y: float = 50.0
    largura: float = 100.0        # logo: largura da caixa das partes usadas (mm)
    texto: str = ""
    fonte: str = "Arial"
    negrito: bool = True
    altura_letra: float = 8.0     # texto: altura da tinta da linha (mm)
    nivel: str = "top"            # texto: top | mid | low

    def para_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def de_dict(cls, d: dict) -> "Elemento":
        nomes = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in nomes})


def desenhar_texto_pillow(texto: str, fonte: str, negrito: bool, h_px: int) -> np.ndarray:
    if negrito and not os.path.splitext(fonte)[1]:
        fonte_arq = {"arial": "arialbd.ttf"}.get(fonte.lower(), fonte)
    else:
        fonte_arq = fonte if os.path.splitext(fonte)[1] else fonte.lower().replace(" ", "") + ".ttf"
    return mascara_texto_pillow(texto, fonte_arq, h_px)


def mascara_do_texto(el: Elemento, desenhar) -> np.ndarray:
    """Máscara recortada na tinta, a PPM_TEXTO px/mm."""
    m = desenhar(el.texto, el.fonte, el.negrito, max(4, int(round(el.altura_letra * PPM_TEXTO))))
    if not m.any():
        return m[:0, :0]
    yy, xx = np.where(m)
    return m[yy.min():yy.max() + 1, xx.min():xx.max() + 1]


def caixa_logo_px(sil, rotulos, partes):
    """(x0, y0, x1, y1) em px das partes usadas (sem Ignorar), ou None."""
    ids = [pt.id for pt in partes if pt.nivel != "ignorar"]
    m = np.isin(rotulos, ids) & sil
    if not m.any():
        return None
    ys, xs = np.where(m)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def area_util(p: ParametrosPlaca):
    """(x0, y0, x1, y1) em mm onde o relevo pode ficar."""
    return p.margem, p.margem_inferior, p.largura - p.margem, p.altura - p.margem


def encaixar_logo(el: Elemento, caixa_px, p: ParametrosPlaca, area=None) -> Elemento:
    """Maior tamanho que cabe na área (padrão: área útil), centralizado nela."""
    x0, y0, x1, y1 = area or area_util(p)
    bw, bh = caixa_px[2] - caixa_px[0], caixa_px[3] - caixa_px[1]
    esc = min((x1 - x0) / bw, (y1 - y0) / bh)
    el.largura = round(bw * esc, 2)
    el.x, el.y = round((x0 + x1) / 2, 2), round((y0 + y1) / 2, 2)
    return el


def altura_automatica(caixa_px, p: ParametrosPlaca) -> float:
    """Altura que a placa teria no fluxo antigo (logo na largura útil)."""
    bw, bh = caixa_px[2] - caixa_px[0], caixa_px[3] - caixa_px[1]
    return round(p.margem_inferior + bh * (p.largura - 2 * p.margem) / bw + p.margem, 2)


def contornos_layout(p: ParametrosPlaca, elementos: list[Elemento], logo=None, desenhar_texto=None,
                     cancelado=lambda: False) -> Contornos:
    """logo = (img, sil, rotulos, partes) ou None. desenhar_texto(texto, fonte, negrito, h_px) -> máscara."""
    erros = p.erros()
    if not p.altura or p.altura <= 0:
        erros.append("Defina a altura da placa.")
    if erros:
        raise ErroPlaca(" ".join(erros))
    desenhar_texto = desenhar_texto or desenhar_texto_pillow
    W, H = float(p.largura), float(p.altura)
    lv = {"low": [], "mid": [], "top": []}
    furos, perdidos, caixas = [], [], []
    escala = 1 / PPM_TEXTO
    placa = _retangulo_arredondado(W, H, p.raio_canto)
    ignorados = []
    for el in elementos:
        if cancelado():
            raise InterruptedError
        antes = {k: len(v) for k, v in lv.items()}
        n_furos = len(furos)
        if el.tipo == "logo":
            if logo is None:
                continue
            img, sil, rot, partes = logo
            usadas = [pt for pt in partes if pt.nivel != "ignorar"]
            cx = caixa_logo_px(sil, rot, partes)
            if cx is None or el.largura <= 0:
                continue
            s = el.largura / (cx[2] - cx[0])
            Hpx = sil.shape[0]
            dx = el.x - (cx[0] + cx[2]) / 2 * s
            dy = el.y - (Hpx - (cx[1] + cx[3]) / 2) * s
            _regioes_logo(sil, rot, usadas, p, s, dx, dy, lv, furos, perdidos, caixas, cancelado)
            escala = s
        elif el.tipo == "texto" and el.texto.strip() and el.altura_letra > 0:
            m = mascara_do_texto(el, desenhar_texto)
            if not m.size:
                continue
            s = 1 / PPM_TEXTO
            fino = p.texto_fino_auto and el.altura_letra <= LETRA_PEQUENA_MM
            det, area, eng = _limites(fino)
            g = limpar(mascara_para_contorno(m, s, m.shape[0]), det, area)
            if eng:
                g = _off(g, eng)
            px = m.sum() * s * s
            if el.nivel in NIVEIS and px and g.area() < .9 * px:
                perdidos.append(dict(parte=f"Texto \"{el.texto}\"",
                                     area_perdida_pct=round(100 * (1 - g.area() / px), 1)))
            g = g.translate((el.x - m.shape[1] * s / 2, el.y - m.shape[0] * s / 2))
            nivel = el.nivel if el.nivel in NIVEIS else "low"
            lv["low" if p.cores == 2 else nivel].append(g)
        # elemento inteiro fora da placa: ignora (senão sobra um nível vazio e o arquivo por cor quebra)
        novos = [g for k, v in lv.items() for g in v[antes[k]:]]
        if novos and (_uniao(novos) ^ placa).area() < AREA_MIN:
            for k in lv:
                del lv[k][antes[k]:]
            del furos[n_furos:]
            ignorados.append("O logo" if el.tipo == "logo" else f"O texto \"{el.texto.strip()}\"")
    if all(_uniao(v).is_empty() for v in lv.values()):
        if ignorados:
            raise ErroPlaca(" e ".join(ignorados) + (" está" if len(ignorados) == 1 else " estão")
                            + " fora da placa: arraste para dentro ou ajuste X e Y.")
        raise ErroPlaca("A placa não tem relevo: escreva um texto ou abra um logo com pelo menos uma parte em "
                        "Relevo, Destaque ou Destaque alto.")
    c = _montar_niveis(W, H, p, lv, furos, escala, perdidos, caixas)
    tudo = _uniao([_uniao(v) for v in lv.values()])
    b = tudo.bounds()
    x0, y0, x1, y1 = area_util(p)
    fora = [f"{n} está fora da placa e foi ignorado." for n in ignorados]
    if b[0] < -1e-6 or b[1] < -1e-6 or b[2] > W + 1e-6 or b[3] > H + 1e-6:
        fora.append("Parte do relevo passa da borda da placa e foi cortada.")
    elif b[0] < x0 - .05 or b[2] > x1 + .05 or b[3] > y1 + .05:
        fora.append("O relevo entra nas margens da placa.")
    c.fora = fora
    return c


# ------------------------------------------------------------ sólidos
def _ext(cs: m3.CrossSection, z0: float, z1: float) -> m3.Manifold:
    if cs.is_empty():
        return m3.Manifold()
    return cs.extrude(z1 - z0).translate((0, 0, z0))


def placa_unica(c: Contornos, p: ParametrosPlaca, sobrepoe=.01) -> m3.Manifold:
    z = p.z()
    return _ext(c.placa, 0, z["base"]) + _ext(c.low, z["base"] - sobrepoe, z["low"]) + \
        _ext(c.mid, z["low"] - sobrepoe, z["mid"]) + _ext(c.top, z["low"] - sobrepoe, z["top"])


def placa_por_cor(c: Contornos, p: ParametrosPlaca) -> dict:
    """Um corpo por cor, na mesma origem: as faces se tocam e não se sobrepõem."""
    z = p.z()
    out = {"cor1_base": _ext(c.placa, 0, z["base"]), "cor2": _ext(c.low, z["base"], z["low"])}
    alto = _ext(c.mid, z["low"], z["mid"]) + _ext(c.top, z["low"], z["top"])
    if alto.volume() > 0:
        out["cor3"] = alto
    return out


def suporte(W: float, prof: float, p: ParametrosPlaca):
    """Suporte apoiado em Z = 0, frente em Y = 0. Devolve a peça e o ponto de apoio da placa (Y, Z)."""
    a = math.radians(ANGULO)
    u, t = np.array([math.cos(a), math.sin(a)]), np.array([math.sin(a), -math.cos(a)])
    w = p.z_base + 2 * p.folga
    p0 = np.array([RASGO_Y, FUNDO_MIN + w * math.cos(a)])
    h = p0[1] + ENCAIXE * u[1]
    L = W - 40
    perfil = m3.CrossSection([_ccw(np.array([(0, 0), (prof, 0), (prof, h - 1), (prof - 1, h), (3, h), (0, h - 3)],
                                            float))])
    rasgo = m3.CrossSection([_ccw(np.array([p0, p0 + w * t, p0 + w * t + 60 * u, p0 + 60 * u], float))])
    corpo = (perfil - rasgo).extrude(L)
    # perfil (Y, Z) extrudado em X: (a, b, c) -> (c, a, b)
    corpo = corpo.transform(np.array([[0, 0, 1, 0], [1, 0, 0, 0], [0, 1, 0, 0]], float))
    corpo ^= _ext(_retangulo_arredondado(L, prof, 4), -1, h + 1)
    return corpo, p0 + p.folga * t


def montar(placa: m3.Manifold, sup: m3.Manifold, apoio, p: ParametrosPlaca):
    pm = placa.translate((0, 0, -p.z_base)).rotate((ANGULO, 0, 0)).translate((0, float(apoio[0]), float(apoio[1])))
    return pm, sup.translate((20, 0, 0))


def _centro_massa(man: m3.Manifold) -> tuple[float, np.ndarray]:
    mm = man.to_mesh()
    V = np.asarray(mm.vert_properties[:, :3], float)
    F = np.asarray(mm.tri_verts, np.int64)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    v6 = np.einsum("ij,ij->i", a, np.cross(b, c))
    vol = v6.sum() / 6
    return float(vol), ((a + b + c) * v6[:, None]).sum(0) / (24 * vol)


def centro_conjunto(placa_m, sup_m) -> np.ndarray:
    (vp, cp), (vs, cs) = _centro_massa(placa_m), _centro_massa(sup_m)
    wp, ws = vp * CHEIO_PLACA, vs * CHEIO_SUPORTE
    return (wp * cp + ws * cs) / (wp + ws)


def suporte_estavel(placa: m3.Manifold, W: float, p: ParametrosPlaca, cancelado=lambda: False):
    """Aumenta a profundidade de 5 em 5 mm até o conjunto precisar de TOMBA_MIN graus para tombar."""
    prof = PROF_MIN
    while prof <= PROF_MAX + 1e-9:
        if cancelado():
            raise InterruptedError
        sup, apoio = suporte(W, prof, p)
        mont = montar(placa, sup, apoio, p)
        cm = centro_conjunto(*mont)
        tomba = dict(frente=round(math.degrees(math.atan2(cm[1], cm[2])), 1),
                     tras=round(math.degrees(math.atan2(prof - cm[1], cm[2])), 1))
        if min(tomba.values()) >= TOMBA_MIN:
            return sup, mont, prof, tomba
        prof += PROF_PASSO
    return None


def montagem_previa(res: "ResultadoPlaca", p: ParametrosPlaca, simplificar: float = 0.12) -> list:
    """[(nome, Manifold)] da placa por cor (contornos simplificados, para a vista 3D) montada no suporte."""
    c = res.contornos
    cs = Contornos(c.placa, c.low.simplify(simplificar), c.mid.simplify(simplificar), c.top.simplify(simplificar),
                   c.W, c.H, c.escala)
    pecas = placa_por_cor(cs, p)
    if p.cores == 2 or "cor3" not in pecas:
        pecas.pop("cor3", None)
    out = []
    apoio = None
    if res.suporte is not None:
        _, apoio = suporte(c.W, res.profundidade, p)
    for nome, man in pecas.items():
        if apoio is not None:
            man = man.translate((0, 0, -p.z_base)).rotate((ANGULO, 0, 0)).translate((0, float(apoio[0]),
                                                                                    float(apoio[1])))
        out.append((nome, man))
    if res.suporte is not None:
        out.append(("suporte", res.suporte.translate((20, 0, 0))))
    return out


# ------------------------------------------------------------ prévia de frente
def previa_frente(c: Contornos, p: ParametrosPlaca, k: float = 6.0) -> np.ndarray:
    """BGR. Desenhada dos MESMOS contornos do STL (detalhe que não imprime some daqui também)."""
    cv = np.full((int(c.H * k) + 20, int(c.W * k) + 20, 3), 255, np.uint8)

    def f(r):
        r = np.asarray(r, float)
        return np.column_stack([r[:, 0] * k + 10, cv.shape[0] - (r[:, 1] * k + 10)]).round().astype(np.int32)
    cores = [hex_rgb(p.cor1), hex_rgb(p.cor2), hex_rgb(p.cor3)]
    camadas = [(c.placa, cores[0]), (c.low, cores[1])]
    if p.cores == 3:
        camadas += [(c.mid, cores[2]), (c.top, cores[2])]
    for g, rgb in camadas:
        polys = [f(r) for r in g.to_polygons() if len(r) >= 3]
        if polys:
            cv2.fillPoly(cv, polys, rgb[::-1], lineType=cv2.LINE_AA)
    return cv


# ------------------------------------------------------------ cálculo completo + verificação
@dataclass
class ResultadoPlaca:
    contornos: Contornos
    unica: m3.Manifold
    por_cor: dict
    suporte: m3.Manifold | None
    montagem: tuple | None
    profundidade: float | None
    tombamento: dict | None
    info: dict
    problemas: list
    avisos: list
    problemas_suporte: list

    @property
    def ok(self) -> bool:
        return not self.problemas


def _dims(man: m3.Manifold) -> list[float]:
    b = man.bounding_box()
    return [round(b[3] - b[0], 2), round(b[4] - b[1], 2), round(b[5] - b[2], 2)]


def calcular(img, sil, rotulos, partes, p: ParametrosPlaca, furos_circ=(), engrenagens=(),
             progresso=lambda f, m: None, cancelado=lambda: False, elementos=None,
             desenhar_texto=None) -> ResultadoPlaca:
    """elementos=None: fluxo antigo (logo encaixado sozinho, usado pelo MCP e pelos exemplos de referência).
    Com elementos: placa de tamanho fixo e textos/logo posicionados (img/sil/rotulos/partes = None sem logo)."""
    progresso(0.05, "Vetorizando…")
    if elementos is None:
        c = contornos(img, sil, rotulos, partes, p, furos_circ, engrenagens, cancelado)
    else:
        logo = (img, sil, rotulos, partes) if img is not None else None
        c = contornos_layout(p, elementos, logo, desenhar_texto, cancelado)
    progresso(0.45, "Montando a placa…")
    unica = placa_unica(c, p)
    cor = placa_por_cor(c, p)
    problemas, avisos, prob_sup = [], [], []
    sup = mont = prof = tomba = None
    if p.gerar_suporte:
        progresso(0.6, "Calculando o suporte…")
        r = suporte_estavel(unica, c.W, p, cancelado)
        if r is None:
            prob_sup.append(f"Não existe suporte estável com até {PROF_MAX:g} mm de profundidade. "
                            "Exporte só a placa ou reduza a altura.")
        else:
            sup, mont, prof, tomba = r
    progresso(0.8, "Conferindo…")
    pecas = {"placa": unica}
    if sup is not None:
        pecas["suporte"] = sup
    info_pecas = {}
    for nome, m in pecas.items():
        corpos = len(m.decompose())
        fechada = m.status() == m3.Error.NoError and m.volume() > 0
        info_pecas[nome] = dict(mm=_dims(m), cm3=round(m.volume() / 1000, 2), fechada=fechada, corpos=corpos)
        if not fechada:
            problemas.append(f"A {nome} não é uma malha fechada.")
        if corpos != 1:
            problemas.append(f"A {nome} saiu em {corpos} corpos (deveria ser um só).")
    vc = {k: v.volume() for k, v in cor.items()}
    for k, v in cor.items():
        if v.status() != m3.Error.NoError or v.volume() <= 0:
            problemas.append(f"O arquivo por cor {k} não é uma malha fechada.")
    if abs(sum(vc.values()) - unica.volume()) > 1e-3 * unica.volume():
        problemas.append(f"A soma dos volumes por cor ({sum(vc.values()) / 1000:.3f} cm³) difere da placa "
                         f"({unica.volume() / 1000:.3f} cm³) em mais de 0,1%.")
    mm = unica.to_mesh()
    V = np.asarray(mm.vert_properties[:, :3])
    rel = V[V[:, 2] > p.z_base + .05]
    relevo_y = float(rel[:, 1].min()) if len(rel) else float("nan")
    if len(rel) and relevo_y < ENCAIXE + 1 - 1e-6:
        problemas.append(f"O relevo começa a {relevo_y:.2f} mm da borda de baixo e bateria no suporte "
                         f"(mínimo {ENCAIXE + 1:g} mm).")
    inter = None
    if mont is not None:
        inter = (mont[0] ^ mont[1]).volume()
        if inter >= LIMITE_INTERFERENCIA_MM3:
            prob_sup.append(f"A placa montada invade o suporte ({inter:.2f} mm³).")
    # avisos
    W, H = c.W, c.H
    cabe = (W <= p.mesa_x and H <= p.mesa_y) or (W <= p.mesa_y and H <= p.mesa_x)
    if not cabe:
        avisos.append(f"A placa de {W:g} × {H:.1f} mm não cabe na mesa de {p.mesa_x:g} × {p.mesa_y:g} mm.")
    if sup is not None:
        bs = sup.bounding_box()
        sx, sy = bs[3] - bs[0], bs[4] - bs[1]
        if not ((sx <= p.mesa_x and sy <= p.mesa_y) or (sx <= p.mesa_y and sy <= p.mesa_x)):
            avisos.append("O suporte não cabe na mesa.")
    for pd in c.perdidos:
        avisos.append(f"A parte \"{pd['parte']}\" perdeu {pd['area_perdida_pct']:g}% da área na limpeza "
                      "(traços finos demais): engrosse ou aumente a peça.")
    avisos += c.fora
    ppm = 1 / c.escala
    if ppm < 5:
        avisos.append(f"A imagem tem só {ppm:.1f} pixels por milímetro (menos de 5 deixa os contornos "
                      "ondulados). Peça o logo em resolução maior.")
    avisos += p.avisos_alturas()
    info = dict(
        cores=p.cores, trocas_Z_mm=p.trocas(),
        pecas=info_pecas,
        cm3_por_cor={k: round(v / 1000, 3) for k, v in vc.items()},
        relevo_comeca_em_mm=round(relevo_y, 2), escala_mm_px=round(c.escala, 5),
        pixels_por_mm=round(ppm, 2),
        detalhes_perdidos=c.perdidos,
        suporte=dict(angulo=ANGULO, folga_por_lado=p.folga, encaixe=ENCAIXE, profundidade=prof,
                     tombamento_graus=tomba, interferencia_mm3=None if inter is None else round(inter, 3),
                     problemas=prob_sup) if p.gerar_suporte else None,
        parametros=p.para_dict(),
        partes=[pt.para_dict() for pt in (partes or [])],
        elementos=None if elementos is None else [e.para_dict() for e in elementos],
    )
    progresso(0.9, "Pronto para gravar.")
    return ResultadoPlaca(c, unica, cor, sup, mont, prof, tomba, info, problemas, avisos, prob_sup)


# ------------------------------------------------------------ configuração da referência
def partes_de_config(cfg: dict, img: np.ndarray, sil: np.ndarray):
    """Caixas da referência -> mapa de rótulos (cada pixel vai para o primeiro elemento cuja caixa o contém)."""
    rot = np.zeros(sil.shape, np.int32)
    livre = sil.copy()
    partes = []
    for i, e in enumerate(cfg["elementos"], start=1):
        x0, y0, x1, y1 = e["caixa"]
        m = np.zeros_like(sil)
        m[y0:y1, x0:x1] = livre[y0:y1, x0:x1]
        if e.get("fonte", "alfa") == "cor":
            m &= cor_mais_proxima(img, e["cores"] + e.get("outras_cores", [])) < len(e["cores"])
        livre &= ~m
        rot[m] = i
        partes.append(Parte(i, e["nome"], e["nivel"], e.get("detalhe_min", DETALHE_MIN),
                            e.get("area_min", AREA_MIN), e.get("engrossar", 0.0), e.get("sulco", 0.0), False))
    return rot, partes


def parametros_de_config(cfg: dict) -> ParametrosPlaca:
    p = ParametrosPlaca(largura=cfg.get("largura", 240.0), altura=cfg.get("altura") or 0.0,
                        cores=cfg.get("cores", 3), margem=cfg.get("margem", 7.0),
                        margem_inferior=cfg.get("margem_inferior", 9.5), raio_canto=cfg.get("raio_canto", 5.0))
    cp = cfg.get("cores_previa")
    if cp:
        p.cor1, p.cor2, p.cor3 = ("#%02x%02x%02x" % tuple(c) for c in cp)
    return p


def fundo_de_config(cfg: dict):
    f = cfg.get("fundo")
    if f is None:
        return None
    if f == "auto":
        return "auto_cor"
    return list(f)


def silhueta_de_config(img, cfg):
    f = cfg.get("fundo")
    if f is None:
        return silhueta(img, None, limiar_alfa=cfg.get("limiar_alfa", 127))
    if f == "auto":
        return silhueta(img, cor_das_bordas(img), limiar_alfa=cfg.get("limiar_alfa", 127))
    return silhueta(img, f, limiar_alfa=cfg.get("limiar_alfa", 127))


def furos_de_config(cfg: dict) -> list[dict]:
    return [f for f in cfg.get("furos", []) if f.get("tipo", "circulo") == "circulo"]


def checar_config(cfg: dict) -> None:
    """Mesmas recusas da referência (ValueError)."""
    if not cfg.get("elementos"):
        raise ValueError("Nenhum elemento na configuração.")
    if cfg.get("cores", 3) == 2 and any(e["nivel"] != "low" for e in cfg["elementos"]):
        raise ValueError("Com 2 cores, todos os elementos precisam ser 'low'.")
    if cfg.get("margem_inferior", 9.5) < ENCAIXE + 1:
        raise ValueError("Margem inferior menor que 9 mm: o relevo bateria no suporte.")


# ------------------------------------------------------------ sugestão automática das partes
def _kmeans_cores(img: np.ndarray, sil: np.ndarray, kmax: int = 3) -> np.ndarray:
    """Agrupa os pixels do logo por cor (Lab). Devolve o índice do grupo por pixel (-1 fora do logo)."""
    grupo = np.full(sil.shape, -1, np.int32)
    if not sil.any():
        return grupo
    L = _lab(img[:, :, :3])
    # ignora a borda antisserrilhada (mistura com o fundo) para achar os centros
    miolo = cv2.erode(sil.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    if miolo.sum() < 50:
        miolo = sil
    amostra = L[miolo]
    if len(amostra) > 60000:
        amostra = amostra[np.random.default_rng(1).choice(len(amostra), 60000, replace=False)]
    melhor = np.mean(amostra, 0, keepdims=True)
    cv2.setRNGSeed(1)              # mesma sugestão sempre (MCP e testes)
    crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5)
    for k in range(2, kmax + 1):
        _, lab_k, centros = cv2.kmeans(amostra.astype(np.float32), k, None, crit, 3, cv2.KMEANS_PP_CENTERS)
        frac = np.bincount(lab_k.ravel(), minlength=k) / len(lab_k)
        dist = min(np.linalg.norm(centros[i] - centros[j]) for i in range(k) for j in range(i + 1, k))
        if dist < 25 or frac.min() < 0.01:
            break
        melhor = centros
    d = np.stack([((L - c) ** 2).sum(2) for c in melhor])
    g = d.argmin(0).astype(np.int32)
    grupo[sil] = g[sil]
    return grupo


class _Uniao:
    def __init__(self, n):
        self.pai = list(range(n))

    def raiz(self, i):
        while self.pai[i] != i:
            self.pai[i] = self.pai[self.pai[i]]
            i = self.pai[i]
        return i

    def unir(self, i, j):
        self.pai[self.raiz(i)] = self.raiz(j)


def _agrupar(sil: np.ndarray, img: np.ndarray | None = None):
    """Componentes conectados da silhueta -> grupos (linha de texto ou desenho). Letras só se juntam
    numa linha se tiverem a mesma cor (cor = a da maioria dos pixels de cada componente).
    Devolve (mapa de componentes, lista de grupos [lista de componentes], lista 'é texto')."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(sil.astype(np.uint8), connectivity=8)
    m = n - 1
    if m <= 0:
        return lab, [], []
    cor = np.zeros(m, np.int64)
    if img is not None:
        gcor = _kmeans_cores(img, sil)
        miolo = cv2.erode(sil.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        sel = miolo & (gcor >= 0)
        if sel.any():
            nc = gcor.max() + 1
            cont = np.zeros((n, nc), np.int64)
            np.add.at(cont, (lab[sel], gcor[sel]), 1)
            sel2 = gcor >= 0
            cont2 = np.zeros((n, nc), np.int64)
            np.add.at(cont2, (lab[sel2], gcor[sel2]), 1)
            cont = np.where(cont.sum(1, keepdims=True) > 0, cont, cont2)
            cor = cont[1:].argmax(1)
    x, y, w, h, a = (st[1:, i].astype(float) for i in range(5))
    total = a.sum()
    poeira = a < max(3, 2e-4 * total)
    u = _Uniao(m)
    idx = [i for i in range(m) if not poeira[i]]
    # 1) letras da mesma linha: altura parecida, alinhadas na vertical, perto na horizontal
    ordem = sorted(idx, key=lambda i: x[i])
    for k, i in enumerate(ordem):
        for j in ordem[k + 1:]:
            gap = x[j] - (x[i] + w[i])
            if gap > 2.0 * max(h[i], h[j]):
                if x[j] - (x[i] + w[i]) > 2.0 * h.max():
                    break
                continue
            if max(h[i], h[j]) > 2.0 * min(h[i], h[j]) or cor[i] != cor[j]:
                continue
            sob = min(y[i] + h[i], y[j] + h[j]) - max(y[i], y[j])
            if sob >= 0.5 * min(h[i], h[j]):
                u.unir(i, j)

    def grupos_atuais():
        g = {}
        for i in idx:
            g.setdefault(u.raiz(i), []).append(i)
        return list(g.values())

    def caixa(mem):
        return (min(x[i] for i in mem), min(y[i] for i in mem),
                max(x[i] + w[i] for i in mem), max(y[i] + h[i] for i in mem))

    def eh_texto(mem):
        x0, y0, x1, y1 = caixa(mem)
        return len(mem) >= 3 and (x1 - x0) > 1.5 * (y1 - y0)
    # 2) traços na faixa de uma linha de texto (ex.: linhas dos lados de "T-LABS") entram na linha
    gs = grupos_atuais()
    textos = [g for g in gs if eh_texto(g)]
    for g in gs:
        if eh_texto(g):
            continue
        gx0, gy0, gx1, gy1 = caixa(g)
        cy = (gy0 + gy1) / 2
        for t in textos:
            tx0, ty0, tx1, ty1 = caixa(t)
            ht = ty1 - ty0
            gap = max(tx0 - gx1, gx0 - tx1, 0)
            if ty0 <= cy <= ty1 and (gy1 - gy0) <= 1.2 * ht and gap <= 3 * ht and cor[g[0]] == cor[t[0]]:
                u.unir(g[0], t[0])
                break
    # 3) pedaços pequenos soltos vão para o grupo mais próximo
    gs = grupos_atuais()
    sx0, sy0, sx1, sy1 = caixa(idx)
    diag = math.hypot(sx1 - sx0, sy1 - sy0)
    area_g = {id(g): sum(a[i] for i in g) for g in gs}
    for g in sorted(gs, key=lambda g: area_g[id(g)]):
        if area_g[id(g)] >= 0.02 * total or eh_texto(g):
            continue
        gx0, gy0, gx1, gy1 = caixa(g)
        melhor, dmin = None, 0.04 * diag
        for o in gs:
            if o is g or u.raiz(o[0]) == u.raiz(g[0]):
                continue
            ox0, oy0, ox1, oy1 = caixa(o)
            d = math.hypot(max(ox0 - gx1, gx0 - ox1, 0), max(oy0 - gy1, gy0 - oy1, 0))
            if d < dmin:
                melhor, dmin = o, d
        if melhor is not None:
            u.unir(g[0], melhor[0])
    gs = grupos_atuais()
    # 4) poeira: grupo mais próximo pelo centro
    if gs:
        cxs = np.array([[(caixa(g)[0] + caixa(g)[2]) / 2, (caixa(g)[1] + caixa(g)[3]) / 2] for g in gs])
        for i in range(m):
            if poeira[i]:
                c = np.array([x[i] + w[i] / 2, y[i] + h[i] / 2])
                k = int(np.argmin(((cxs - c) ** 2).sum(1)))
                gs[k].append(i)
    return lab, gs, [eh_texto([i for i in g if not poeira[i]]) for g in gs]


def sugerir_partes(img: np.ndarray, sil: np.ndarray) -> tuple[np.ndarray, list[Parte]]:
    """Separa o logo por linha de texto e por cor. Sugestão: maior linha de texto em Destaque alto;
    desenho, linhas menores e slogan em Relevo."""
    lab, grupos, texto = _agrupar(sil, img)
    rot = np.zeros(sil.shape, np.int32)
    if not grupos:
        return rot, []
    lut = np.zeros(lab.max() + 1, np.int32)
    info = []
    for k, g in enumerate(grupos, start=1):
        lut[np.array(g) + 1] = k
    tmp = lut[lab]
    for k, g in enumerate(grupos, start=1):
        m = tmp == k
        ys, xs = np.where(m)
        info.append(dict(m=m, texto=texto[k - 1] and (xs.max() - xs.min()) > 1.5 * (ys.max() - ys.min()),
                         y=ys.min(), x=xs.min(), w=xs.max() - xs.min() + 1,
                         letra=altura_tipica_letra_px(m), area=len(ys)))
    final = info
    final.sort(key=lambda d: (d["y"], d["x"]))
    textos = [d for d in final if d["texto"]]
    maior = max(textos, key=lambda d: d["letra"] * d["w"]) if textos else None
    partes, nt, nd = [], 0, 0
    for i, d in enumerate(final, start=1):
        rot[d["m"]] = i
        if d["texto"]:
            nt += 1
            nome = f"Texto {nt}"
        else:
            nd += 1
            nome = "Desenho" if nd == 1 else f"Desenho {nd}"
        partes.append(Parte(i, nome, "top" if d is maior else "low"))
    return rot, partes


# ------------------------------------------------------------ edição das partes
def proximo_id(partes: list[Parte]) -> int:
    return max((p.id for p in partes), default=0) + 1


def juntar(rot: np.ndarray, partes: list[Parte], ids: list[int]) -> list[Parte]:
    ids = sorted(set(ids))
    if len(ids) < 2:
        return partes
    alvo = ids[0]
    for i in ids[1:]:
        rot[rot == i] = alvo
    return [p for p in partes if p.id not in ids[1:]]


def dividir_retangulo(rot: np.ndarray, partes: list[Parte], parte_id: int, caixa) -> list[Parte]:
    """O que está dentro do retângulo (x0, y0, x1, y1 em px) vira uma parte nova, com o mesmo nível."""
    x0, y0, x1, y1 = (int(round(v)) for v in caixa)
    x0, x1 = sorted((max(0, x0), min(rot.shape[1], x1)))
    y0, y1 = sorted((max(0, y0), min(rot.shape[0], y1)))
    sub = rot[y0:y1, x0:x1]
    sel = sub == parte_id
    if not sel.any() or sel.sum() == (rot == parte_id).sum():
        return partes
    base = next(p for p in partes if p.id == parte_id)
    novo = proximo_id(partes)
    sub[sel] = novo
    return partes + [Parte(novo, base.nome + " (parte)", base.nivel)]


def separar_por_cor(rot: np.ndarray, img: np.ndarray, partes: list[Parte], parte_id: int) -> list[Parte]:
    m = rot == parte_id
    g = _kmeans_cores(img, m)
    n = g.max() + 1
    if n < 2:
        return partes
    base = next(p for p in partes if p.id == parte_id)
    tam = [(g == k).sum() for k in range(n)]
    ordem = np.argsort(tam)[::-1]
    out = list(partes)
    for k in ordem[1:]:
        novo = proximo_id(out)
        rot[g == k] = novo
        out.append(Parte(novo, f"{base.nome} (cor {len(out) - len(partes) + 1})", base.nivel))
    return out


def parte_em(rot: np.ndarray, x: float, y: float, raio: int = 6) -> int:
    """Id da parte sob o ponto (ou a mais próxima num raio pequeno); 0 = nenhuma."""
    H, W = rot.shape
    xi, yi = int(x), int(y)
    if 0 <= xi < W and 0 <= yi < H and rot[yi, xi]:
        return int(rot[yi, xi])
    y0, y1, x0, x1 = max(0, yi - raio), min(H, yi + raio + 1), max(0, xi - raio), min(W, xi + raio + 1)
    if y0 >= y1 or x0 >= x1:
        return 0
    sub = rot[y0:y1, x0:x1]
    ys, xs = np.nonzero(sub)
    if not len(ys):
        return 0
    k = np.argmin((ys + y0 - yi) ** 2 + (xs + x0 - xi) ** 2)
    return int(sub[ys[k], xs[k]])


# ------------------------------------------------------------ exportação
def pasta_padrao() -> str:
    base = os.path.join(os.path.expanduser("~"), "Documents")
    if not os.path.isdir(base):
        base = os.path.expanduser("~")
    return os.path.join(base, "Placas de logo")


def arquivos_placa(nome: str, p: ParametrosPlaca, com_suporte: bool) -> list[str]:
    from .exportar import nome_seguro
    n = nome_seguro(nome)
    arqs = []
    if p.exportar_unica:
        arqs.append(f"placa_{n}.stl")
    if com_suporte:
        arqs.append(f"suporte_{n}.stl")
    if p.exportar_por_cor:
        arqs += [f"por_cor/placa_{n}_cor1_base.stl", f"por_cor/placa_{n}_cor2.stl"]
        if p.cores == 3:
            arqs.append(f"por_cor/placa_{n}_cor3.stl")
    return arqs + [f"previa_{n}.png", f"info_{n}.json"]


@dataclass
class ResultadoExportacao:
    pasta: str
    arquivos: list
    info: dict
    avisos: list
    suporte_gravado: bool


def exportar_placa(res: ResultadoPlaca, pasta_destino: str, nome: str, p: ParametrosPlaca,
                   so_placa: bool = False, origem: str = "", progresso=lambda f, m: None,
                   cancelado=lambda: False) -> ResultadoExportacao:
    """Grava <pasta_destino>/<arquivos>. Se a verificação falhou, nada é gravado.
    so_placa=True aceita exportar sem suporte quando não existe suporte estável."""
    import datetime as _dt
    from .. import __version__
    from .exportar import _gravar_atomico, gravar_png, nome_seguro
    from .suporte import malha_de
    if res.problemas:
        raise ErroPlaca("Nada foi gravado: " + " ".join(res.problemas))
    if res.problemas_suporte and not so_placa:
        raise ErroPlaca(" ".join(res.problemas_suporte) + " Use \"Exportar só a placa\".")
    if not (p.exportar_unica or p.exportar_por_cor):
        raise ErroPlaca("Marque pelo menos uma forma de exportar (peça única ou por cor).")
    n = nome_seguro(nome)
    com_sup = res.suporte is not None and not res.problemas_suporte
    tarefas = []
    if p.exportar_unica:
        tarefas.append((f"placa_{n}.stl", res.unica))
    if com_sup:
        tarefas.append((f"suporte_{n}.stl", res.suporte))
    if p.exportar_por_cor:
        for k, man in res.por_cor.items():
            tarefas.append((os.path.join("por_cor", f"placa_{n}_{k}.stl"), man))
    os.makedirs(pasta_destino, exist_ok=True)
    if p.exportar_por_cor:
        os.makedirs(os.path.join(pasta_destino, "por_cor"), exist_ok=True)
    gravados = []
    for i, (rel, man) in enumerate(tarefas):
        if cancelado():
            raise InterruptedError
        progresso(0.9 + 0.08 * i / max(1, len(tarefas)), f"Gravando {rel}…")
        _gravar_atomico(malha_de(man), os.path.join(pasta_destino, rel), os.path.basename(rel), None)
        gravados.append(rel.replace(os.sep, "/"))
    gravar_png(os.path.join(pasta_destino, f"previa_{n}.png"), previa_frente(res.contornos, p))
    gravados.append(f"previa_{n}.png")
    info = dict(res.info)
    info.update(programa=f"Litofania Senembi {__version__}", tipo="placa_de_logo", nome=nome,
                logo_origem=os.path.basename(origem), data=_dt.datetime.now().isoformat(timespec="seconds"),
                arquivos=gravados + [f"info_{n}.json"], aprovada=True,
                suporte_gravado=com_sup)
    caminho_info = os.path.join(pasta_destino, f"info_{n}.json")
    with open(caminho_info + ".parcial", "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)
    os.replace(caminho_info + ".parcial", caminho_info)
    gravados.append(f"info_{n}.json")
    progresso(1.0, "Pronto.")
    return ResultadoExportacao(pasta_destino, gravados, info, res.avisos, com_sup)


def resumo_texto(res: ResultadoPlaca) -> str:
    i = res.info
    pl = i["pecas"]["placa"]
    linhas = [f"Placa: {pl['mm'][0]:g} × {pl['mm'][1]:g} × {pl['mm'][2]:g} mm, {pl['cm3']:g} cm³",
              "Trocar filamento em Z " + " e ".join(f"{z:.1f}".replace(".", ",") for z in i["trocas_Z_mm"]) + " mm"]
    if "suporte" in i["pecas"]:
        s = i["pecas"]["suporte"]
        t = i["suporte"]["tombamento_graus"]
        linhas.append(f"Suporte: {s['mm'][0]:g} × {s['mm'][1]:g} × {s['mm'][2]:g} mm, {s['cm3']:g} cm³ "
                      f"(tomba com {min(t.values()):g}°)")
    linhas.append("Por cor: " + ", ".join(f"{k} {v:g} cm³" for k, v in i["cm3_por_cor"].items()))
    return "\n".join(linhas)


# ------------------------------------------------------------ projeto (.placalogo)
VERSAO_PROJETO = 2       # 2: placa de tamanho fixo com elementos (textos e logo opcional)


@dataclass
class ProjetoPlaca:
    logo_bytes: bytes | None
    logo_nome: str
    rotulos: np.ndarray | None   # int32, mesmo tamanho da imagem carregada (já reduzida)
    partes: list
    parametros: ParametrosPlaca
    nome_saida: str = ""
    pasta_saida: str = ""
    elementos: list | None = None    # None = projeto da versão 1 (logo encaixado sozinho)


def salvar_projeto(caminho: str, pr: ProjetoPlaca) -> None:
    import zipfile
    meta = dict(versao=VERSAO_PROJETO, tipo="placa_de_logo", logo_nome=pr.logo_nome if pr.logo_bytes else "",
                nome_saida=pr.nome_saida, pasta_saida=pr.pasta_saida,
                partes=[pt.para_dict() for pt in pr.partes] if pr.logo_bytes else [],
                parametros=pr.parametros.para_dict(),
                elementos=[e.para_dict() for e in (pr.elementos or [])])
    png = None
    if pr.logo_bytes:
        if pr.rotulos.max() > 65535:
            raise ErroPlaca("Partes demais para salvar.")
        png = cv2.imencode(".png", pr.rotulos.astype(np.uint16))[1]
    tmp = caminho + ".parcial"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("projeto.json", json.dumps(meta, ensure_ascii=False, indent=2))
        if pr.logo_bytes:
            z.writestr("logo" + (os.path.splitext(pr.logo_nome)[1] or ".png"), pr.logo_bytes)
            z.writestr("partes.png", png.tobytes())
    os.replace(tmp, caminho)


def abrir_projeto(caminho: str) -> ProjetoPlaca:
    import zipfile
    with zipfile.ZipFile(caminho) as z:
        meta = json.loads(z.read("projeto.json").decode("utf-8"))
        nomes = [n for n in z.namelist() if n.startswith("logo")]
        logo = z.read(nomes[0]) if nomes else None
        rot = None
        if logo is not None and "partes.png" in z.namelist():
            rot = cv2.imdecode(np.frombuffer(z.read("partes.png"), np.uint8), cv2.IMREAD_UNCHANGED).astype(np.int32)
    elementos = None
    if meta.get("versao", 1) >= 2:
        elementos = [Elemento.de_dict(d) for d in meta.get("elementos", [])]
    return ProjetoPlaca(logo, meta.get("logo_nome", nomes[0] if nomes else ""), rot,
                        [Parte.de_dict(d) for d in meta.get("partes", [])],
                        ParametrosPlaca.de_dict(meta.get("parametros", {})),
                        meta.get("nome_saida", ""), meta.get("pasta_saida", ""), elementos)


def converter_v1(p: ParametrosPlaca, sil, rotulos, partes, mascara_texto=None) -> list:
    """Projeto da versão 1 -> elementos: o logo encaixado como antes (altura automática vira fixa) e o
    texto extra vira um elemento texto abaixo do logo. Altera p.altura quando era automática."""
    els = []
    cx = caixa_logo_px(sil, rotulos, partes) if sil is not None else None
    if cx is not None:
        if not p.altura:
            p.altura = altura_automatica(cx, p)
        els.append(encaixar_logo(Elemento(1, "logo"), cx, p))
    elif not p.altura:
        p.altura = 100.0
    if p.texto_extra:
        alt = p.texto_altura
        if els:
            lg = els[0]
            bw, bh = cx[2] - cx[0], cx[3] - cx[1]
            h_logo = lg.largura * bh / bw
            p.altura = round(p.altura + 1.6 * alt, 2)
            lg.y += 1.6 * alt
            y = lg.y - h_logo / 2 - 0.6 * alt - alt / 2
        else:
            y = p.margem_inferior + alt / 2
        els.append(Elemento(2, "texto", p.largura / 2, round(y, 2), texto=p.texto_extra, fonte=p.texto_fonte,
                            negrito=p.texto_negrito, altura_letra=alt, nivel="low"))
        p.texto_extra = ""
    return els


# ------------------------------------------------------------ uso sem tela (MCP / linha de comando)
def analisar_arquivo(caminho: str, fundo: str = "auto", tolerancia: float = DIST_FUNDO):
    with open(caminho, "rb") as f:
        dados = f.read()
    img = carregar_logo(dados)
    sil = silhueta(img, fundo, tolerancia)
    rot, partes = sugerir_partes(img, sil)
    return dados, img, sil, rot, partes


def descrever_partes(rot: np.ndarray, partes: list[Parte], sil: np.ndarray) -> list[dict]:
    H, W = rot.shape
    out = []
    for pt in partes:
        ys, xs = np.where(rot == pt.id)
        if not len(ys):
            continue
        out.append(dict(id=pt.id, nome=pt.nome, opcao=NIVEL_PARA_OPCAO.get(pt.nivel, pt.nivel),
                        caixa_pct=[round(100 * xs.min() / W, 1), round(100 * ys.min() / H, 1),
                                   round(100 * (xs.max() + 1) / W, 1), round(100 * (ys.max() + 1) / H, 1)],
                        area_pct=round(100 * len(ys) / max(1, sil.sum()), 1)))
    return out


def nome_seguro_pasta(nome: str) -> str:
    from .exportar import nome_seguro
    return nome_seguro(nome)
