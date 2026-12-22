"""Leitura da foto, recorte e mapa de espessura."""
from __future__ import annotations

import io
from dataclasses import asdict, dataclass

import cv2
import numpy as np
from PIL import Image, ImageOps

from .parametros import Parametros

FORMATOS_ACEITOS = (".jpg", ".jpeg", ".png", ".webp")


class ErroImagem(Exception):
    pass


_TRANSPOSICOES = {
    2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


def abrir_bytes(dados: bytes) -> tuple[np.ndarray, np.ndarray]:
    """Decodifica a foto. Devolve (cinza uint8 HxW, rgb uint8 HxWx3).

    Usa o Pillow a partir dos bytes (o caminho é lido pelo Python), então nomes com acento
    e espaço funcionam no Windows. Respeita a rotação EXIF e compõe transparência sobre branco.
    """
    try:
        im = Image.open(io.BytesIO(dados))
        im.load()
    except Exception as exc:  # noqa: BLE001
        raise ErroImagem(f"Não consegui ler a imagem ({exc}).") from exc
    orientacao = 1
    try:
        orientacao = int(im.getexif().get(0x0112, 1))
    except Exception:  # noqa: BLE001
        pass
    tem_alfa = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
    im = ImageOps.exif_transpose(im)
    if not tem_alfa:
        # Cinza decodificado pelo OpenCV, como no script original (no JPEG ele usa o canal Y direto,
        # o que dá diferenças de até ~20 níveis em relação a RGB->cinza). A rotação EXIF é aplicada aqui.
        cv = cv2.imdecode(np.frombuffer(dados, np.uint8), cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION)
        if cv is not None and cv.shape == (im.height, im.width)[:: (1 if orientacao < 5 else -1)]:
            metodo = _TRANSPOSICOES.get(orientacao)
            if metodo is not None:
                cv = np.asarray(Image.fromarray(cv).transpose(metodo))
            rgb = np.asarray(im.convert("RGB"), dtype=np.uint8).copy()
            return np.ascontiguousarray(cv), rgb
    if tem_alfa:
        im = im.convert("RGBA")
        fundo = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(fundo, im)
    if im.mode in ("I;16", "I;16B", "I;16L", "I"):
        a = np.asarray(im, dtype=np.float64)
        a = np.clip(a / max(a.max(), 1) * 255, 0, 255).astype(np.uint8)
        im = Image.fromarray(a, "L")
    rgb = np.asarray(im.convert("RGB"), dtype=np.uint8).copy()
    if im.mode == "L":
        cinza = np.asarray(im, dtype=np.uint8).copy()
    else:
        # mesma fórmula do OpenCV (BT.601), usada pelo script original
        cinza = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    return cinza, rgb


def abrir_arquivo(caminho: str) -> tuple[bytes, np.ndarray, np.ndarray]:
    with open(caminho, "rb") as f:
        dados = f.read()
    cinza, rgb = abrir_bytes(dados)
    return dados, cinza, rgb


@dataclass
class Recorte:
    """Retângulo do recorte em pixels da foto (já rotacionada pelo EXIF).

    A proporção h/w é sempre a da área útil da peça.
    x0, y0: canto superior esquerdo; w, h: tamanho (pixels; centros de pixel de x0 a x0+w-1).
    """
    x0: float
    y0: float
    w: float
    h: float

    def para_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def de_dict(cls, d: dict) -> "Recorte":
        return cls(float(d["x0"]), float(d["y0"]), float(d["w"]), float(d["h"]))


def recorte_maximo(larg_img: int, alt_img: int, proporcao: float) -> Recorte:
    """Maior recorte centrado com a proporção travada (igual ao script original quando cabe a largura toda)."""
    h = round(larg_img * proporcao)
    if h <= alt_img:
        w = float(larg_img)
    else:
        h = alt_img
        w = alt_img / proporcao
    return Recorte((larg_img - w) / 2, float((alt_img - h) // 2), float(w), float(h))


def ajustar_recorte(r: Recorte, larg_img: int, alt_img: int, proporcao: float) -> Recorte:
    """Corrige proporção e mantém o recorte dentro da foto."""
    w = max(8.0, float(r.w))
    h = w * proporcao
    lim = recorte_maximo(larg_img, alt_img, proporcao)
    if w > lim.w + 1e-6 or h > alt_img + 1e-6:
        w, h = lim.w, lim.h
    else:
        h = w * proporcao
    cx, cy = r.x0 + r.w / 2, r.y0 + r.h / 2
    x0 = min(max(cx - w / 2, 0.0), larg_img - w)
    y0 = min(max(cy - h / 2, 0.0), alt_img - h)
    return Recorte(x0, y0, w, h)


def aplicar_ajustes(cinza: np.ndarray, p: Parametros) -> np.ndarray:
    """Brilho, contraste e gama por tabela (uint8 -> uint8). Neutro = imagem intacta."""
    if p.ajustes_neutros():
        return cinza
    v = np.arange(256, dtype=np.float64) / 255.0
    v = (v - 0.5) * p.contraste + 0.5 + p.brilho
    v = np.clip(v, 0.0, 1.0) ** (1.0 / p.gama)
    lut = np.clip(np.round(v * 255.0), 0, 255).astype(np.uint8)
    return cv2.LUT(cinza, lut)


@dataclass
class MapaEspessura:
    T: np.ndarray            # (ny, nx) espessura em mm; linha 0 = base da peça (z = 0)
    janela: np.ndarray       # (ny, nx) bool, área útil
    passo: float
    avisos: list[str]
    percentis: tuple[float, float]


def mapa_espessura(cinza: np.ndarray, recorte: Recorte, p: Parametros) -> MapaEspessura:
    """Foto -> espessura, exatamente como no script original (passos 1 a 5 do pedido)."""
    avisos: list[str] = []
    img = aplicar_ajustes(cinza, p)
    s0, s1, z0, z1 = p.janela
    nx, ny = p.grade
    S = np.arange(nx) * p.passo
    Z = np.arange(ny) * p.passo
    # s da esquerda (0) para a direita (W): coluna da foto cresce junto (sem espelhar)
    mapx = (recorte.x0 + (S - s0) / (s1 - s0) * (recorte.w - 1)).astype(np.float32)[None, :].repeat(ny, 0)
    # z de baixo para cima: linha da foto decresce (topo da foto no topo da peça)
    mapy = (recorte.y0 + (z1 - Z) / (z1 - z0) * (recorte.h - 1)).astype(np.float32)[:, None].repeat(nx, 1)
    sigma = 0.5 * recorte.w / (s1 - s0) * p.passo
    suave = cv2.GaussianBlur(img, (0, 0), sigma) if sigma > 0 else img
    g = cv2.remap(suave, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    win = (S[None, :] >= s0) & (S[None, :] <= s1) & (Z[:, None] >= z0) & (Z[:, None] <= z1)
    lo, hi = float(np.percentile(g[win], 1)), float(np.percentile(g[win], 99))
    if hi - lo < 1e-3:
        avisos.append("A foto tem um tom só na área recortada: usei o brilho absoluto, sem normalizar.")
        L = np.clip(g / 255.0, 0, 1)
    else:
        L = np.clip((g - lo) / (hi - lo), 0, 1)
    T = p.t_min + (1 - L) * (p.t_max - p.t_min)
    T[~win] = p.t_moldura
    precisa_w, precisa_h = p.pixels_necessarios()
    if recorte.w < precisa_w * 0.98 or recorte.h < precisa_h * 0.98:
        avisos.append(
            f"O recorte tem {recorte.w:.0f} × {recorte.h:.0f} pixels; para o passo de {p.passo:g} mm "
            f"o ideal é pelo menos {precisa_w} × {precisa_h}. A peça vai sair menos nítida.")
    return MapaEspessura(T, win, p.passo, avisos, (lo, hi))


def transmissao(T: np.ndarray, p: Parametros) -> np.ndarray:
    """Simulação de luz: exp(-k (T - T_min)), 0..1."""
    # float32, como no script original (a prévia sai idêntica byte a byte)
    return np.exp(-p.k_luz * (T.astype(np.float32) - p.t_min))


def previa_luz_bgr(T: np.ndarray, p: Parametros) -> np.ndarray:
    """Prévia com a luz acesa, vista de fora (linha 0 = topo). BGR uint8, tom quente."""
    tr = transmissao(T, p)
    prev = (np.flipud(tr) * 255).astype(np.uint8)
    return cv2.merge([(prev * .75).astype(np.uint8), (prev * .92).astype(np.uint8), prev])
