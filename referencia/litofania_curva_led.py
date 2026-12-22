"""Litofania curva (meia-lua vista de cima) 150 x 100 mm + base oca com LED + painel refletor.

Uso: python litofania_curva_led.py foto.jpg saida/ [linha_inicial_do_recorte]
Libs: numpy, opencv, trimesh, manifold3d, shapely, matplotlib.
Convenção: quem olha fica em -Y; Z é a altura.
"""
import json
import math
import os
import sys

import cv2
import manifold3d as m3
import numpy as np
import trimesh
from shapely.geometry import Point, Polygon, box

# ---------- litofania ----------
W, H = 150.0, 100.0        # comprimento do arco (face externa) x altura
ARC_DEG = 120.0            # abertura da curva
STRIP = 9.0                # faixa inferior lisa (8 mm entram no rasgo)
BORDER = 2.0               # moldura lateral/superior
T_FRAME = 4.0
T_MIN, T_MAX = 0.8, 3.0    # claro = fino, escuro = grosso
STEP = 0.2
RELEVO_FORA = True        # relevo/desenho do lado de FORA (convexo), face interna lisa
ESPELHAR = False          # com relevo para fora, vista de fora já fica correta

# ---------- base ----------
CLR = 0.15                 # folga por lado nos rasgos (mesma do painel de logo; validar com cupom)
SLOT_DEPTH = 8.0
BASE_H = 22.0
FLOOR = 2.0
WALL = 3.0
P_T = 3.0                  # espessura do painel refletor
P_H = 100.0

R_OUT = W / math.radians(ARC_DEG)
R_IN = R_OUT - T_FRAME
HALF = math.radians(ARC_DEG) / 2


def to_m(mesh):
    return m3.Manifold(m3.Mesh(vert_properties=np.asarray(mesh.vertices, np.float32),
                               tri_verts=np.asarray(mesh.faces, np.uint32)))


def from_m(man):
    mm = man.to_mesh()
    return trimesh.Trimesh(mm.vert_properties[:, :3], mm.tri_verts, process=True)


def heightfield(T, step):
    ny, nx = T.shape
    X, Y = np.meshgrid(np.arange(nx) * step, np.arange(ny) * step)
    V = np.vstack([np.column_stack([X.ravel(), Y.ravel(), T.ravel()]),
                   np.column_stack([X.ravel(), Y.ravel(), np.zeros(X.size)])])
    N = nx * ny
    idx = np.arange(N).reshape(ny, nx)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel()
    F = [np.column_stack([a, b, c]), np.column_stack([a, c, d]),
         np.column_stack([a + N, c + N, b + N]), np.column_stack([a + N, d + N, c + N])]
    ring = np.concatenate([idx[0, :], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]])
    r1 = np.roll(ring, -1)
    F += [np.column_stack([ring, ring + N, r1]), np.column_stack([r1, ring + N, r1 + N])]
    return trimesh.Trimesh(V, np.vstack(F), process=False)


def extrude(poly, z0, h):
    return trimesh.creation.extrude_polygon(poly, h).apply_translation((0, 0, z0))


def yz_prism(pts, x0, length):
    """prisma com perfil no plano YZ, de x0 a x0+length"""
    perm = np.array([[0, 0, 1, 0], [1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 0, 1]], float)
    return extrude(Polygon(pts), x0, length).apply_transform(perm)


def annulus_sector(r0, r1, half, n=240):
    th = np.linspace(-half, half, n)
    outer = [(r1 * math.sin(t), -r1 * math.cos(t)) for t in th]
    inner = [(r0 * math.sin(t), -r0 * math.cos(t)) for t in th[::-1]]
    return Polygon(outer + inner)


def main(photo, outdir, row0=None):
    os.makedirs(outdir, exist_ok=True)
    img = cv2.imread(photo, cv2.IMREAD_GRAYSCALE)
    h_img, w_img = img.shape
    wx0, wx1, wy0, wy1 = BORDER, W - BORDER, STRIP + BORDER, H - BORDER
    crop_h = int(round(w_img * (wy1 - wy0) / (wx1 - wx0)))
    if row0 is None:
        row0 = (h_img - crop_h) // 2
    nx, ny = int(round(W / STEP)) + 1, int(round(H / STEP)) + 1
    S, Yh = np.arange(nx) * STEP, np.arange(ny) * STEP
    Sx = (W - S) if ESPELHAR else S
    mapx = ((Sx - wx0) / (wx1 - wx0) * (w_img - 1)).astype(np.float32)[None, :].repeat(ny, 0)
    mapy = (row0 + (wy1 - Yh) / (wy1 - wy0) * (crop_h - 1)).astype(np.float32)[:, None].repeat(nx, 1)
    small = cv2.GaussianBlur(img, (0, 0), 0.5 * w_img / (wx1 - wx0) * STEP)
    g = cv2.remap(small, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    win = (S[None, :] >= wx0) & (S[None, :] <= wx1) & (Yh[:, None] >= wy0) & (Yh[:, None] <= wy1)
    lo, hi = np.percentile(g[win], 1), np.percentile(g[win], 99)
    L = np.clip((g - lo) / (hi - lo), 0, 1)
    T = T_MIN + (1 - L) * (T_MAX - T_MIN)
    T[~win] = T_FRAME

    # dobra: RELEVO_FORA -> z=0 é a face interna (lisa) e o relevo cresce para fora
    hf = heightfield(T, STEP)
    s, y, z = hf.vertices.T
    th = (s - W / 2) / R_OUT
    r = (R_IN + z) if RELEVO_FORA else (R_OUT - z)
    litho = trimesh.Trimesh(np.column_stack([r * np.sin(th), -r * np.cos(th), y]), hf.faces, process=True)
    if litho.volume < 0:
        litho.invert()
    litho.apply_translation((0, 0, BASE_H - SLOT_DEPTH))   # posição montada
    litho_print = litho.copy().apply_translation((0, 0, -(BASE_H - SLOT_DEPTH)))

    # ---------- painel refletor ----------
    end_in_y = -R_IN * math.cos(HALF)                    # y da ponta interna da litofania
    p_front = end_in_y + 1.5                              # face da frente do painel (atrás das pontas)
    p_half = R_OUT * math.sin(HALF)                       # painel cobre até a ponta externa
    panel_poly = box(-p_half, p_front, p_half, p_front + P_T)
    panel = extrude(panel_poly, BASE_H - SLOT_DEPTH, P_H)

    # ---------- base ----------
    back_y = p_front + P_T + CLR + WALL
    r_base = R_OUT + CLR + WALL
    plan = Point(0, 0).buffer(r_base, 256).intersection(box(-200, -200, 200, back_y)).buffer(-2).buffer(2)
    base = to_m(extrude(plan, 0, BASE_H))
    slot_l = annulus_sector(R_IN - CLR, R_OUT + CLR, HALF + math.radians(1.0))
    base -= to_m(extrude(slot_l, BASE_H - SLOT_DEPTH, SLOT_DEPTH + 1))
    slot_p = box(-p_half - CLR, p_front - CLR, p_half + CLR, p_front + P_T + CLR)
    base -= to_m(extrude(slot_p, BASE_H - SLOT_DEPTH, SLOT_DEPTH + 1))
    cav_back = p_front - CLR - 2.0
    cavity = Point(0, 0).buffer(R_IN - CLR - 2.0, 256).intersection(box(-200, -200, 200, cav_back))
    base -= to_m(extrude(cavity, FLOOR, BASE_H))
    cw = cavity.bounds[2] - cavity.bounds[0]
    # rampa a 45° no fundo da cavidade: a fita de LED cola nela e ilumina a litofania
    ramp = to_m(yz_prism([(cav_back, FLOOR), (cav_back, FLOOR + 10), (cav_back - 10, FLOOR)], -cw / 2, cw)) ^ \
        to_m(extrude(cavity, 0, BASE_H))
    base += ramp
    # saída do cabo (12 x 6 mm) atravessando a parede de trás, abaixo do rasgo do painel
    base -= to_m(extrude(box(-6, cav_back - 12, 6, back_y + 1), FLOOR + 1, 6))
    base_m = from_m(base)

    lit_m, pan_m = to_m(litho), to_m(panel)
    inter = {"litofania_base": (lit_m ^ base).volume(), "painel_base": (pan_m ^ base).volume(),
             "litofania_painel": (lit_m ^ pan_m).volume()}

    litho_print.export(os.path.join(outdir, "litofania_curva_150x100.stl"))
    base_m.export(os.path.join(outdir, "base_led_meia_lua.stl"))
    trimesh.Trimesh(*[(m := extrude(panel_poly, 0, P_H)).vertices, m.faces]).export(
        os.path.join(outdir, "painel_refletor.stl"))

    info = {
        "raio_externo_mm": round(R_OUT, 2), "abertura_graus": ARC_DEG,
        "litofania_mm": [round(float(v), 2) for v in litho_print.extents],
        "litofania_cm3": round(litho_print.volume / 1000, 2), "litofania_fechada": bool(litho_print.is_watertight),
        "base_mm": [round(float(v), 2) for v in base_m.extents], "base_cm3": round(base_m.volume / 1000, 2),
        "base_fechada": bool(base_m.is_watertight),
        "painel_mm": [round(2 * p_half, 2), P_T, P_H],
        "cavidade_led_mm": {"largura": round(cw, 1), "profundidade": round(cavity.bounds[3] - cavity.bounds[1], 1),
                            "altura": BASE_H - FLOOR},
        "rampa_led": "45°, face de ~14 mm, ao longo do fundo da cavidade",
        "saida_cabo_mm": [12, 6],
        "interferencias_mm3": {k: round(v, 3) for k, v in inter.items()},
        "altura_montada_mm": round(BASE_H - SLOT_DEPTH + H, 1),
        "recorte_foto_linhas": [row0, row0 + crop_h],
    }
    json.dump(info, open(os.path.join(outdir, "info.json"), "w"), indent=2, ensure_ascii=False)

    # prévia da luz atravessando (vista de fora)
    tr = np.exp(-1.6 * (T - T_MIN))
    prev = (np.flipud(tr) * 255).astype(np.uint8)
    if ESPELHAR:
        prev = np.fliplr(prev)   # prévia = como se vê com a luz acesa
    cv2.imwrite(os.path.join(outdir, "previa_luz.png"),
                cv2.merge([(prev * .75).astype(np.uint8), (prev * .92).astype(np.uint8), prev]))

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(13, 5.5))
    ax = fig.add_subplot(121, projection="3d")
    for mesh, col in ((base_m, "#8a5a3c"), (from_m(pan_m), "#d9d9d9"), (litho, "#f4efe6")):
        mm = mesh.simplify_quadric_decimation(face_count=15000) if len(mesh.faces) > 30000 else mesh
        ax.plot_trisurf(mm.vertices[:, 0], mm.vertices[:, 1], mm.faces, mm.vertices[:, 2], color=col,
                        linewidth=0, shade=True)
    ax.set_box_aspect((150, 80, 115)); ax.view_init(20, -70); ax.set_axis_off()
    ax.set_title("Montagem: litofania curva + painel + base com LED")
    ax2 = fig.add_subplot(122)
    ax2.fill(*plan.exterior.xy, color="#c8a888", label="base")
    ax2.fill(*slot_l.exterior.xy, color="#555", label="rasgo litofania")
    ax2.fill(*slot_p.exterior.xy, color="#999", label="rasgo painel")
    ax2.fill(*cavity.exterior.xy, color="#ffd54a", alpha=.8, label="cavidade LED")
    ax2.fill([-cw / 2, cw / 2, cw / 2, -cw / 2], [cav_back - 10, cav_back - 10, cav_back, cav_back],
             color="#e08a00", alpha=.6, label="rampa 45°")
    ax2.fill([-6, 6, 6, -6], [cav_back - 12, cav_back - 12, back_y, back_y], color="#3a7bd5", alpha=.6,
             label="saída do cabo")
    ax2.set_aspect("equal"); ax2.legend(fontsize=7, loc="lower right"); ax2.set_title("Base vista de cima (mm); frente = embaixo")
    fig.tight_layout(); fig.savefig(os.path.join(outdir, "previa_montagem.png"), dpi=110)
    print(json.dumps(info, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else None)
