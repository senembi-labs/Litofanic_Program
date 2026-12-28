"""Mapa de espessura -> malha fechada (curva ou plana), STL binário e verificação."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .parametros import CILINDRO, CURVA, ESFERA, Parametros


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


def _faces_anel(n: int, ny: int, polo: bool) -> np.ndarray:
    """Faces de uma casca fechada na volta (cilindro/esfera).

    Vértices: externos [0, ny·n) e internos [ny·n, 2·ny·n), linha k e coluna i em k·n + i, colunas dando
    a volta. Cilindro (polo=False): anéis de baixo e de cima ligam externo e interno. Esfera (polo=True):
    as linhas vão até ny−1 e depois vêm os 2 vértices do polo (externo, interno); embaixo um anel.
    Orientação ajustada depois pelo sinal do volume (o externo vira para fora, o interno para dentro)."""
    N = ny * n
    idx = np.arange(N).reshape(ny, n)
    a, b = idx[:-1, :].ravel(), np.roll(idx[:-1, :], -1, axis=1).ravel()
    c, d = np.roll(idx[1:, :], -1, axis=1).ravel(), idx[1:, :].ravel()
    F = [np.column_stack([a, b, c]), np.column_stack([a, c, d]),               # externo
         np.column_stack([a + N, c + N, b + N]), np.column_stack([a + N, d + N, c + N])]  # interno
    r0, r1 = idx[0, :], np.roll(idx[0, :], -1)
    F += [np.column_stack([r0, r0 + N, r1]), np.column_stack([r1, r0 + N, r1 + N])]       # anel de baixo
    t0, t1 = idx[-1, :], np.roll(idx[-1, :], -1)
    if polo:
        pe, pi = 2 * N, 2 * N + 1
        F += [np.column_stack([t0, t1, np.full(n, pe)]), np.column_stack([t0 + N, np.full(n, pi), t1 + N])]
    else:
        F += [np.column_stack([t0, t1, t0 + N]), np.column_stack([t1, t1 + N, t0 + N])]   # anel de cima
    return np.vstack(F).astype(np.int64)


def _malha_fechada(T: np.ndarray, fs: np.ndarray, fz: np.ndarray, p: Parametros) -> Malha:
    """Cilindro ou esfera a partir do campo de espessura.

    fs: fração da volta de cada coluna (a última coluna, fs = 1, coincide com a primeira e é descartada).
    fz: cilindro = Z em mm de cada linha; esfera = fração do meridiano (0 = abertura, 1 = polo).
    Relevo para FORA, face interna lisa (raio R_int). Quem olha fica em −Y, a emenda fica atrás (+Y).
    """
    T = T[:, :-1]
    fs = fs[:-1]
    n = len(fs)
    th = (fs - 0.5) * 2 * np.pi                       # θ = 0 na frente (−Y), como na curva
    sen, cos = np.sin(th)[None, :], np.cos(th)[None, :]
    ri = p.raio_interno
    if p.formato == CILINDRO:
        Z = np.repeat(fz[:, None], n, 1)
        ro = ri + T
        ext = np.stack([ro * sen, -ro * cos, Z], -1)
        inn = np.stack([ri * sen + 0 * T, -ri * cos + 0 * T, Z], -1)
        V = np.vstack([ext.reshape(-1, 3), inn.reshape(-1, 3)])
        F = _faces_anel(n, len(fz), polo=False)
    else:
        # face interna: da borda da abertura até o polo; face externa: do ponto em que encontra o plano
        # da abertura até o polo. Mesma fração do meridiano nas duas, relevo na direção da latitude externa.
        li, le = p.lat_base, p.lat_base_externa
        lat_i = (li + fz * (np.pi / 2 - li))[:-1, None]   # a última linha é o polo
        lat_e = (le + fz * (np.pi / 2 - le))[:-1, None]
        ro = ri + T[:-1]
        ext = np.stack([ro * np.cos(lat_e) * sen, -ro * np.cos(lat_e) * cos, ro * np.sin(lat_e) + 0 * sen], -1)
        inn = np.stack([ri * np.cos(lat_i) * sen, -ri * np.cos(lat_i) * cos, ri * np.sin(lat_i) + 0 * sen], -1)
        z_corte = ri * np.sin(li)
        ext[0, :, 2] = z_corte                         # arredondamento: base exatamente plana
        inn[0, :, 2] = z_corte
        polo_e = [0.0, 0.0, ri + float(T[-1].mean())]
        V = np.vstack([ext.reshape(-1, 3), inn.reshape(-1, 3), [polo_e, [0.0, 0.0, ri]]])
        V[:, 2] -= z_corte
        F = _faces_anel(n, len(fz) - 1, polo=True)
    if volume_assinado(V, F) < 0:
        F = F[:, [0, 2, 1]]
    return Malha(V, F)


def gerar_malha(T: np.ndarray, p: Parametros, cancelado=lambda: False) -> Malha:
    """Dobra o campo de espessura. Relevo do lado de FORA, face de trás/interna lisa, sem espelhar.

    Curva:  R_int = R_ext - T_mold;  θ = (s - W/2)/R_ext;  r = R_int + t;  x = r sen θ;  y = -r cos θ.
    Plana:  x = s;  y = -t (relevo na frente, voltado para -Y);  costas lisas em y = 0.
    Z = altura, peça em pé apoiada em Z = 0. Quem olha fica em -Y.
    """
    ny, nx = T.shape
    if p.fechado:
        if cancelado():
            raise InterruptedError
        # linhas espaçadas para fechar a altura exata (não k·passo, que erra quando altura/passo não é inteiro)
        fz = np.linspace(0, p.altura, ny) if p.formato == CILINDRO else np.linspace(0, 1, ny)
        return _malha_fechada(T, np.linspace(0, 1, nx), fz, p)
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
        if p.formato == ESFERA and eixo != "Z":
            if a > e + tol_mm:     # relevo para dentro da moldura: no máximo o diâmetro
                problemas.append(f"Dimensão {eixo} = {a:.2f} mm, maior que o diâmetro {e:.2f} mm.")
            continue
        if abs(a - e) > tol_mm:
            problemas.append(f"Dimensão {eixo} = {a:.2f} mm, esperado {e:.2f} mm.")
    if abs(zmin) > 1e-6:
        problemas.append(f"A peça não está apoiada em Z = 0 (Z mínimo = {zmin:.3f}).")
    r_int = r_ext = None
    if p.formato == CILINDRO:
        n = len(V) // 2
        r = np.hypot(V[n:, 0], V[n:, 1])
        r_int = (float(r.min()), float(r.max()))
        r_ext = float(np.hypot(V[:n, 0], V[:n, 1]).max())
        if r_int[1] - r_int[0] > 1e-3 or abs(r_int[0] - p.raio_interno) > 1e-3:
            problemas.append("A face interna não ficou lisa (raio variando).")
        if r_ext > p.raio_externo + 1e-3:
            problemas.append(f"Raio externo máximo = {r_ext:.3f} mm, maior que {p.raio_externo:.3f} mm.")
    elif p.formato == ESFERA:
        n = (len(V) - 2) // 2
        centro = np.array([0, 0, -p.raio_interno * math.sin(p.lat_base)])
        dist = np.linalg.norm(np.vstack([V[n:2 * n], V[-1:]]) - centro, axis=1)
        r_int = (float(dist.min()), float(dist.max()))
        r_ext = float(np.linalg.norm(V[:n] - centro, axis=1).max())
        if r_int[1] - r_int[0] > 1e-3 or abs(r_int[0] - p.raio_interno) > 1e-3:
            problemas.append("A face interna não ficou lisa (raio variando).")
        if r_ext > p.raio_externo + 1e-3:
            problemas.append(f"Raio externo máximo = {r_ext:.3f} mm, maior que {p.raio_externo:.3f} mm.")
    elif p.formato == CURVA:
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
    if p.fechado:
        fz = iy / (ny - 1) * (p.altura if p.formato == CILINDRO else 1.0)
        return _malha_fechada(Tr, ix / (nx - 1), fz, p)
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
