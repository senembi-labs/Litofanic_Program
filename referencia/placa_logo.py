"""Placa de mesa com logo em relevo (2 ou 3 cores por altura) + suporte inclinado.

Uso: python placa_logo.py config.json <pasta_saida>
Libs: numpy, opencv-python-headless, shapely, trimesh, manifold3d, mapbox_earcut.
Medidas em mm. Placa: X = largura, Y = altura do desenho, Z = espessura, relevo em +Z.

Config (ver exemplos/):
  png, nome, largura (240), altura (opcional: placa fixa, logo centralizado), cores (3 ou 2),
  margem (7), margem_inferior (9.5), raio_canto (5),
  fundo: ausente = usa a transparência; "auto" = tira a cor das bordas; [r, g, b] = tira essa cor
  elementos: nome, nivel (low/mid/top), fonte (alfa/cor), caixa [x0, y0, x1, y1] em px,
             cores/outras_cores (só fonte "cor"), detalhe_min, area_min, engrossar, sulco
  furos: circulos que mostram a base; engrenagens: detalhe opcional
Cada pixel pertence ao primeiro elemento cuja caixa o contém.
"""
import json
import math
import os
import sys

import cv2
import manifold3d as mf
import numpy as np
import trimesh
from shapely import affinity
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

Z = {"base": 4.0, "low": 5.6, "mid": 6.4, "top": 7.2}   # topo de cada nível
UPS = 3             # superamostragem da máscara
DETALHE_MIN = 0.45  # some o que for mais fino que isso
AREA_MIN = 0.8      # mm²: some ilha menor que isso
SIMPL = 0.035
DIST_FUNDO = 30     # distância em Lab (8 bits) para um pixel deixar de ser fundo

# suporte
ANGULO = 60.0
FOLGA = 0.15        # por lado
ENCAIXE = 8.0
FUNDO_MIN = 3.0
RASGO_Y = 16.0      # da frente do suporte até o rasgo
PROF_MIN, PROF_MAX, PROF_PASSO = 60.0, 160.0, 5.0
TOMBA_MIN = 10.0    # graus
CHEIO_PLACA, CHEIO_SUPORTE = .45, .35   # fração de material impresso: estimativa, depende do fatiamento


def polys(g):
    return [p for p in getattr(g, "geoms", [g]) if isinstance(p, Polygon) and not p.is_empty]


def to_m(m):
    return mf.Manifold(mf.Mesh(vert_properties=np.asarray(m.vertices, np.float32),
                               tri_verts=np.asarray(m.faces, np.uint32)))


def from_m(man):
    r = man.to_mesh()
    # process=False: com True a malha deixa de ser fechada
    return trimesh.Trimesh(np.asarray(r.vert_properties)[:, :3], np.asarray(r.tri_verts), process=False)


def ext(g, z0, z1):
    parts = [to_m(trimesh.creation.extrude_polygon(p, z1 - z0).apply_translation((0, 0, z0))) for p in polys(g)]
    return mf.Manifold.batch_boolean(parts, mf.OpType.Add) if parts else mf.Manifold()


def ler_imagem(path):
    """BGRA. imdecode em vez de imread: imread falha no Windows com acento no caminho."""
    img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError("Não consegui abrir a imagem.")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 3:
        img = np.dstack([img, np.full(img.shape[:2], 255, np.uint8)])
    return img


def lab(bgr):
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)


def lab_de(rgb):
    return lab(np.uint8([[rgb[::-1]]]))[0, 0]


def silhueta(img, fundo=None, limiar_alfa=127):
    m = img[:, :, 3] > limiar_alfa
    if fundo is not None:
        if fundo == "auto":
            b = np.concatenate([img[0], img[-1], img[:, 0], img[:, -1]])[:, :3]
            fundo = np.median(b, axis=0)[::-1].astype(np.uint8).tolist()
        m &= np.sqrt(((lab(img[:, :, :3]) - lab_de(fundo)) ** 2).sum(2)) > DIST_FUNDO
    return m


def cor_mais_proxima(img, refs):
    L = lab(img[:, :, :3])
    d = np.stack([((L - lab_de(c)) ** 2).sum(2) for c in refs])
    return d.argmin(0)


def mask_to_geom(mask, s, H):
    f = cv2.resize(mask.astype(np.float32), None, fx=UPS, fy=UPS, interpolation=cv2.INTER_CUBIC) > 0.5
    cnts, hier = cv2.findContours(f.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is None:
        return Polygon()
    su, HU = s / UPS, H * UPS
    tf = lambda c: [((p[0][0] + .5) * su, (HU - (p[0][1] + .5)) * su) for p in c]
    out = []
    for i, c in enumerate(cnts):
        if hier[0][i][3] != -1 or len(c) < 4:
            continue
        holes, j = [], hier[0][i][2]
        while j != -1:
            if len(cnts[j]) >= 4:
                holes.append(tf(cnts[j]))
            j = hier[0][j][0]
        out.append(Polygon(tf(c), holes).buffer(0))
    return unary_union(out)


def limpar(g, det, area):
    g = g.buffer(-det / 2, join_style=1).buffer(det / 2, join_style=1)
    out = [Polygon(p.exterior, [h for h in p.interiors if Polygon(h).area >= area]) for p in polys(g) if p.area >= area]
    return unary_union(out).simplify(SIMPL, preserve_topology=True)


def engrenagem(cx, cy, r, dentes):
    n = dentes * 4
    pts = [((r if i % 4 in (0, 1) else r * .72) * math.cos(2 * math.pi * i / n),
            (r if i % 4 in (0, 1) else r * .72) * math.sin(2 * math.pi * i / n)) for i in range(n)]
    return affinity.translate(Polygon(pts).buffer(0).difference(Point(0, 0).buffer(r * .32)), cx, cy)


def contornos(cfg, pasta="."):
    """Placa e regiões de cada nível, já em mm. É também a fonte da prévia."""
    W, marg, mb = cfg.get("largura", 240.0), cfg.get("margem", 7.0), cfg.get("margem_inferior", 9.5)
    if mb < ENCAIXE + 1:
        raise ValueError(f"A margem inferior precisa ter pelo menos {ENCAIXE + 1:g} mm, para o relevo não bater no suporte.")
    img = ler_imagem(os.path.join(pasta, cfg["png"]))
    alfa = silhueta(img, cfg.get("fundo"), cfg.get("limiar_alfa", 127))
    Hpx, Wpx = alfa.shape
    livre, raw = alfa.copy(), []
    for e in cfg["elementos"]:
        if cfg.get("cores", 3) == 2 and e["nivel"] != "low":
            raise ValueError("Com 2 cores, todo o relevo usa o nível low.")
        x0, y0, x1, y1 = e["caixa"]
        m = np.zeros_like(alfa)
        m[y0:y1, x0:x1] = livre[y0:y1, x0:x1]
        if e.get("fonte", "alfa") == "cor":
            m &= cor_mais_proxima(img, e["cores"] + e.get("outras_cores", [])) < len(e["cores"])
        livre &= ~m
        raw.append(m)
    tudo = np.any(raw, axis=0) if raw else np.zeros_like(alfa)
    if not tudo.any():
        raise ValueError("Nenhuma parte do logo foi selecionada.")
    ys, xs = np.where(tudo)
    ax0, ax1, ay0, ay1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    s = (W - 2 * marg) / (ax1 - ax0)
    if cfg.get("altura"):
        H = float(cfg["altura"])
        s = min(s, (H - mb - marg) / (ay1 - ay0))
    else:
        H = round(mb + (ay1 - ay0) * s + marg, 2)
    dx = (W - (ax1 - ax0) * s) / 2 - ax0 * s
    dy = mb + ((H - mb - marg) - (ay1 - ay0) * s) / 2 - (Hpx - ay1) * s
    por = lambda g: affinity.translate(g, dx, dy)
    ponto = lambda c: (c[0] * s + dx, (Hpx - c[1]) * s + dy)

    lv, perdidos = {"low": [], "mid": [], "top": []}, []
    for e, m in zip(cfg["elementos"], raw):
        g = limpar(mask_to_geom(m, s, Hpx), e.get("detalhe_min", DETALHE_MIN), e.get("area_min", AREA_MIN))
        if e.get("engrossar"):
            g = g.buffer(e["engrossar"], join_style=1)
        if e.get("sulco"):
            g = g.buffer(-e["sulco"] / 2, join_style=1)
        px = m.sum() * s * s
        if px and g.area < .9 * px:
            perdidos.append(dict(elemento=e["nome"], area_perdida_pct=round(100 * (1 - g.area / px), 1)))
        lv[e["nivel"]].append(por(g))
    for g in cfg.get("engrenagens", []):
        lv[g.get("nivel", "top")].append(engrenagem(*ponto(g["centro_px"]), g["raio_px"] * s, g.get("dentes", 8)))
    furos = unary_union([Point(*ponto(f["centro_px"])).buffer(f["raio_px"] * s, 48) for f in cfg.get("furos", [])])
    r = cfg.get("raio_canto", 5.0)
    placa = box(0, 0, W, H).buffer(-r).buffer(r, 32)
    lv = {k: unary_union(v).intersection(placa).buffer(0) if v else Polygon() for k, v in lv.items()}
    alto = unary_union([lv["mid"], lv["top"]])
    # todo mid/top tem low embaixo; o furo só não apaga o que é mid/top (ex.: engrenagem no olho)
    lv["low"] = unary_union([lv["low"].difference(furos), alto]).buffer(0)
    lv["mid"] = lv["mid"].difference(lv["top"]).buffer(0)
    return dict(placa=placa, W=W, H=H, escala=s, perdidos=perdidos, **lv)


def placa_unica(c, sobrepoe=.01):
    return ext(c["placa"], 0, Z["base"]) + ext(c["low"], Z["base"] - sobrepoe, Z["low"]) + \
        ext(c["mid"], Z["low"] - sobrepoe, Z["mid"]) + ext(c["top"], Z["low"] - sobrepoe, Z["top"])


def placa_por_cor(c):
    """Um corpo por cor, na mesma origem: as faces se tocam e não se sobrepõem."""
    out = {"cor1_base": ext(c["placa"], 0, Z["base"]), "cor2": ext(c["low"], Z["base"], Z["low"])}
    alto = ext(c["mid"], Z["low"], Z["mid"]) + ext(c["top"], Z["low"], Z["top"])
    if alto.volume() > 0:
        out["cor3"] = alto
    return out


def suporte(W, prof):
    """Suporte apoiado em Z = 0, frente em Y = 0. Devolve a peça e o ponto de apoio da placa."""
    a = math.radians(ANGULO)
    u, t = np.array([math.cos(a), math.sin(a)]), np.array([math.sin(a), -math.cos(a)])
    w = Z["base"] + 2 * FOLGA
    p0 = np.array([RASGO_Y, FUNDO_MIN + w * math.cos(a)])
    h = p0[1] + ENCAIXE * u[1]
    L = W - 40
    perfil = Polygon([(0, 0), (prof, 0), (prof, h - 1), (prof - 1, h), (3, h), (0, h - 3)])
    rasgo = Polygon([p0, p0 + w * t, p0 + w * t + 60 * u, p0 + 60 * u])
    # perfil (Y, Z) extrudado em X: ciclo de eixos (x, y, z) -> (z, x, y)
    corpo = to_m(trimesh.creation.extrude_polygon(perfil.difference(rasgo), L)
                 .apply_transform([[0, 0, 1, 0], [1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 1]]))
    corpo ^= ext(box(0, 0, L, prof).buffer(-4).buffer(4, 32), -1, h + 1)
    return corpo, p0 + FOLGA * t


def montar(placa, sup, apoio, W):
    p = placa.translate((0, 0, -Z["base"])).rotate((ANGULO, 0, 0)).translate((0, *apoio))
    return p, sup.translate((20, 0, 0))


def centro(ms):
    v = np.array([m.volume() for m in ms]) * [CHEIO_PLACA, CHEIO_SUPORTE]
    return (v[:, None] * np.array([from_m(m).center_mass for m in ms])).sum(0) / v.sum()


def suporte_estavel(placa, W):
    """Aumenta a profundidade até o conjunto precisar de TOMBA_MIN graus para tombar."""
    prof = PROF_MIN
    while prof <= PROF_MAX:
        sup, apoio = suporte(W, prof)
        mont = montar(placa, sup, apoio, W)
        cm = centro(mont)
        tomba = dict(frente=round(math.degrees(math.atan2(cm[1], cm[2])), 1),
                     tras=round(math.degrees(math.atan2(prof - cm[1], cm[2])), 1))
        if min(tomba.values()) >= TOMBA_MIN:
            return sup, mont, prof, tomba
        prof += PROF_PASSO
    raise ValueError("Não achei um suporte estável para essa placa.")


def previa(c, path, cores):
    k = 6
    cv = np.full((int(c["H"] * k) + 20, int(c["W"] * k) + 20, 3), 255, np.uint8)
    f = lambda r: np.array([[x * k + 10, cv.shape[0] - (y * k + 10)] for x, y in r.coords], np.int32)
    for g, rgb in ((c["placa"], cores[0]), (c["low"], cores[1]), (c["mid"], cores[2]), (c["top"], cores[2])):
        for p in polys(g):
            cv2.fillPoly(cv, [f(p.exterior)] + [f(r) for r in p.interiors], rgb[::-1])
    cv2.imencode(".png", cv)[1].tofile(path)


def gerar(cfg, saida, pasta="."):
    c = contornos(cfg, pasta)
    nome, n = cfg.get("nome", "placa"), cfg.get("cores", 3)
    unica, cor = placa_unica(c), placa_por_cor(c)
    sup, mont, prof, tomba = suporte_estavel(unica, c["W"])
    mu, ms = from_m(unica), from_m(sup)
    pecas = {f"placa_{nome}": mu, f"suporte_{nome}": ms}
    rel = mu.vertices[mu.vertices[:, 2] > Z["base"] + .05]
    vc = {k: v.volume() for k, v in cor.items()}
    inter = (mont[0] ^ mont[1]).volume()
    info = dict(cores=n, trocas_Z_mm=[Z["base"]] if n == 2 else [Z["base"], Z["low"]],
                pecas={k: dict(mm=np.round(m.extents, 2).tolist(), cm3=round(m.volume / 1000, 2),
                               fechada=bool(m.is_watertight), corpos=int(m.body_count)) for k, m in pecas.items()},
                cm3_por_cor={k: round(v / 1000, 2) for k, v in vc.items()},
                relevo_comeca_em_mm=round(float(rel[:, 1].min()), 2), escala_mm_px=round(c["escala"], 5),
                detalhes_perdidos=c["perdidos"],
                suporte=dict(angulo=ANGULO, folga_por_lado=FOLGA, encaixe=ENCAIXE, profundidade=prof),
                interferencia_mm3=round(inter, 3), tombamento_graus=tomba)
    ok = all(m.is_watertight and m.body_count == 1 for m in pecas.values()) and inter < .5 and \
        all(from_m(m).is_watertight for m in cor.values()) and \
        abs(sum(vc.values()) - mu.volume) < 1e-3 * mu.volume and rel[:, 1].min() >= ENCAIXE + 1
    info["aprovada"] = bool(ok)
    if not ok:
        raise RuntimeError("Peças reprovadas na verificação: " + json.dumps(info, ensure_ascii=False))
    os.makedirs(os.path.join(saida, "por_cor"), exist_ok=True)
    for k, m in pecas.items():
        m.export(os.path.join(saida, k + ".stl"))
    for k, m in cor.items():
        from_m(m).export(os.path.join(saida, "por_cor", f"placa_{nome}_{k}.stl"))
    previa(c, os.path.join(saida, f"previa_{nome}.png"),
           cfg.get("cores_previa", [[30, 30, 30], [90, 200, 60], [245, 245, 245]]))
    with open(os.path.join(saida, f"info_{nome}.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2, ensure_ascii=False)
    return info


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as f:
        config = json.load(f)
    print(json.dumps(gerar(config, sys.argv[2], os.path.dirname(os.path.abspath(sys.argv[1]))),
                     indent=2, ensure_ascii=False))
