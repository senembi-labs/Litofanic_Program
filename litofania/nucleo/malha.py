"""Mapa de espessura -> malha fechada (curva ou plana), STL binário e verificação."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .parametros import CURVA, Parametros


@dataclass
class Malha:
    V: np.ndarray   # (n, 3) float64, mm
    F: np.ndarray   # (m, 3) int64, normais para fora (regra da mão direita)


def _faces_campo_altura(nx: int, ny: int) -> np.ndarray:
    """Faces de uma placa: topo (relevo), fundo (z=0) e paredes do contorno. Mesma topologia do script original."""
    N = nx * ny
    idx = np.arange(N).reshape(ny, nx)
    a, b = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel()
    c, d = idx[1:, 1:].ravel(), idx[1:, :-1].ravel()
    F = [np.column_stack([a, b, c]), np.column_stack([a, c, d]),
         np.column_stack([a + N, c + N, b + N]), np.column_stack([a + N, d + N, c + N])]
    anel = np.concatenate([idx[0, :], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]])
    r1 = np.roll(anel, -1)
    F += [np.column_stack([anel, anel + N, r1]), np.column_stack([r1, anel + N, r1 + N])]
    return np.vstack(F).astype(np.int64)


def volume_assinado(V: np.ndarray, F: np.ndarray) -> float:
    v0, v1, v2 = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    return float(np.einsum("ij,ij->i", v0, np.cross(v1, v2)).sum() / 6.0)


def gerar_malha(T: np.ndarray, p: Parametros, cancelado=lambda: False) -> Malha:
    """Dobra o campo de espessura. Relevo do lado de FORA, face de trás/interna lisa, sem espelhar.

    Curva:  R_int = R_ext - T_mold;  θ = (s - W/2)/R_ext;  r = R_int + t;  x = r sen θ;  y = -r cos θ.
    Plana:  x = s;  y = -t (relevo na frente, voltado para -Y);  costas lisas em y = 0.
    Z = altura, peça em pé apoiada em Z = 0. Quem olha fica em -Y.
    """
    ny, nx = T.shape
    S, Zs = np.meshgrid(np.arange(nx) * p.passo, np.arange(ny) * p.passo)
    s = np.concatenate([S.ravel(), S.ravel()])
    z = np.concatenate([Zs.ravel(), Zs.ravel()])
    t = np.concatenate([T.ravel(), np.zeros(T.size)])   # topo = relevo, fundo = face lisa
    if cancelado():
        raise InterruptedError
    if p.formato == CURVA:
        th = (s - p.largura / 2) / p.raio_externo
        r = p.raio_interno + t
        V = np.column_stack([r * np.sin(th), -r * np.cos(th), z])
    else:
        V = np.column_stack([s, -t, z])
    F = _faces_campo_altura(nx, ny)
    if cancelado():
        raise InterruptedError
    if volume_assinado(V, F) < 0:
        F = F[:, [0, 2, 1]]
    return Malha(V, F)


# ---------------- STL ----------------
_DTYPE_STL = np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("attr", "<u2")])


def gravar_stl(malha: Malha, caminho: str, nome: str = "litofania", passo_cb=None) -> int:
    """STL binário em mm. Grava em blocos (permite progresso). Devolve o tamanho em bytes."""
    F, V = malha.F, malha.V
    m = len(F)
    cab = f"{nome} - Litofania Senembi (mm)".encode("ascii", "replace")[:80].ljust(80, b" ")
    bloco = 250_000
    with open(caminho, "wb") as f:
        f.write(cab)
        f.write(np.uint32(m).tobytes())
        for i in range(0, m, bloco):
            Fi = F[i:i + bloco]
            tri = V[Fi]                                   # (k,3,3) float64
            n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            norma = np.linalg.norm(n, axis=1, keepdims=True)
            n = np.divide(n, norma, out=np.zeros_like(n), where=norma > 0)
            rec = np.zeros(len(Fi), dtype=_DTYPE_STL)
            rec["n"] = n
            rec["v"] = tri
            rec.tofile(f)
            if passo_cb:
                passo_cb(min(1.0, (i + bloco) / m))
    return 84 + 50 * m


def ler_stl_binario(caminho: str) -> np.ndarray:
    """Triângulos (m,3,3) float32 de um STL binário (usado nos testes)."""
    with open(caminho, "rb") as f:
        f.seek(80)
        m = int(np.frombuffer(f.read(4), "<u4")[0])
        rec = np.fromfile(f, dtype=_DTYPE_STL, count=m)
    return rec["v"]


# ---------------- verificação ----------------
@dataclass
class Verificacao:
    ok: bool
    fechada: bool
    orientacao_consistente: bool
    triangulos_degenerados: int
    volume_mm3: float
    dimensoes_mm: tuple[float, float, float]
    dimensoes_esperadas_mm: tuple[float, float, float]
    z_min: float
    raio_interno_min_max: tuple[float, float] | None
    raio_externo_max: float | None
    problemas: list[str] = field(default_factory=list)

    def para_dict(self) -> dict:
        d = {
            "aprovada": self.ok,
            "malha_fechada": self.fechada,
            "orientacao_consistente": self.orientacao_consistente,
            "triangulos_degenerados": self.triangulos_degenerados,
            "volume_cm3": round(self.volume_mm3 / 1000, 3),
            "dimensoes_mm": [round(v, 3) for v in self.dimensoes_mm],
            "dimensoes_esperadas_mm": [round(v, 3) for v in self.dimensoes_esperadas_mm],
            "z_min_mm": round(self.z_min, 4),
            "problemas": self.problemas,
        }
        if self.raio_interno_min_max is not None:
            d["raio_face_interna_mm"] = [round(v, 3) for v in self.raio_interno_min_max]
            d["raio_externo_max_mm"] = round(self.raio_externo_max, 3)
        return d


def _arestas_fechadas(F: np.ndarray, n_vert: int) -> tuple[bool, bool]:
    """(fechada, orientação consistente): cada aresta orientada aparece 1 vez e a oposta também 1 vez."""
    a = F[:, [0, 1, 2]].ravel()
    b = F[:, [1, 2, 0]].ravel()
    chave = a.astype(np.int64) * n_vert + b
    chave_ord = np.sort(chave)
    unicas = bool(np.all(chave_ord[1:] != chave_ord[:-1]))
    inv = np.sort(b.astype(np.int64) * n_vert + a)
    pares = bool(np.array_equal(chave_ord, inv))
    # sem duplicatas + toda aresta tem a oposta => variedade fechada com orientação consistente
    und = np.sort(np.minimum(a, b).astype(np.int64) * n_vert + np.maximum(a, b))
    _, cont = np.unique(und, return_counts=True)
    fechada = bool(np.all(cont == 2))
    return fechada, unicas and pares


def verificar(malha: Malha, p: Parametros, tol_mm: float = 0.05) -> Verificacao:
    V, F = malha.V, malha.F
    problemas: list[str] = []
    fechada, consistente = _arestas_fechadas(F, len(V))
    tri = V[F]
    areas = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    degen = int(np.count_nonzero(areas < 1e-10))
    vol = volume_assinado(V, F)
    ext = tuple(float(v) for v in (V.max(0) - V.min(0)))
    esp = p.dimensoes_esperadas()
    zmin = float(V[:, 2].min())
    if not fechada:
        problemas.append("A malha não está fechada (há arestas abertas ou repetidas).")
    if not consistente:
        problemas.append("As normais não estão orientadas de forma consistente.")
    if degen:
        problemas.append(f"Há {degen} triângulos degenerados (área zero).")
    if vol <= 0:
        problemas.append("O volume deu negativo ou zero: normais para dentro.")
    for eixo, a, e in zip("XYZ", ext, esp):
        if abs(a - e) > tol_mm:
            problemas.append(f"Dimensão {eixo} = {a:.2f} mm, esperado {e:.2f} mm.")
    if abs(zmin) > 1e-6:
        problemas.append(f"A peça não está apoiada em Z = 0 (Z mínimo = {zmin:.3f}).")
    r_int = r_ext = None
    if p.formato == CURVA:
        n = len(V) // 2
        r = np.hypot(V[:, 0], V[:, 1])
        r_int = (float(r[n:].min()), float(r[n:].max()))
        r_ext = float(r.max())
        if abs(r_int[0] - p.raio_interno) > 1e-3 or abs(r_int[1] - p.raio_interno) > 1e-3:
            problemas.append("A face interna não ficou lisa (raio variando).")
        if abs(r_ext - p.raio_externo) > 1e-3:
            problemas.append(f"Raio externo máximo = {r_ext:.3f} mm, esperado {p.raio_externo:.3f} mm.")
    else:
        n = len(V) // 2
        if np.abs(V[n:, 1]).max() > 1e-9:
            problemas.append("As costas da placa não ficaram lisas.")
    return Verificacao(not problemas, fechada, consistente, degen, vol, ext, esp, zmin, r_int, r_ext, problemas)


def malha_reduzida(T: np.ndarray, p: Parametros, max_lado: int = 120) -> Malha:
    """Malha leve para a prévia 3D, tirada do MESMO mapa de espessura (só amostrada)."""
    ny, nx = T.shape
    k = max(1, int(math.ceil(max(nx, ny) / max_lado)))
    ix = np.unique(np.r_[np.arange(0, nx, k), nx - 1])
    iy = np.unique(np.r_[np.arange(0, ny, k), ny - 1])
    Tr = T[np.ix_(iy, ix)]
    q = Parametros(**{**p.para_dict()})
    S, Zs = np.meshgrid(ix * p.passo, iy * p.passo)
    s = np.concatenate([S.ravel(), S.ravel()])
    z = np.concatenate([Zs.ravel(), Zs.ravel()])
    t = np.concatenate([Tr.ravel(), np.zeros(Tr.size)])
    if q.formato == CURVA:
        th = (s - q.largura / 2) / q.raio_externo
        r = q.raio_interno + t
        V = np.column_stack([r * np.sin(th), -r * np.cos(th), z])
    else:
        V = np.column_stack([s, -t, z])
    F = _faces_campo_altura(len(ix), len(iy))
    if volume_assinado(V, F) < 0:
        F = F[:, [0, 2, 1]]
    return Malha(V, F)
