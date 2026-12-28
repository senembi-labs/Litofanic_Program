"""Suporte da luminária curva, calculado a partir das medidas da litofania: base, refletor e tampa.

Convenção igual à da litofania: origem no eixo do arco, quem olha fica em −Y, Z é a altura, mm.

Cotas de partida (pedido de 23/12/2026):
    meio    = abertura / 2
    R_ext   = arco / abertura (rad);  R_int = R_ext − moldura;  R_cav = R_int − folga − 2
    y_ref   = −R_int·cos(meio) + 1,5          face da frente do refletor
    x_ref   = R_ext·sen(meio)                 meia largura do refletor
    y_fundo = y_ref + esp_refletor + folga + parede
    y_cav   = y_ref − folga − 2               fundo da cavidade
    prof    = R_cav + y_cav                   profundidade da cavidade
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import manifold3d as m3
import numpy as np

from .malha import Malha
from .parametros import CURVA, Parametros

TAMPA_TETO = 3.7          # espessura do teto da tampa (da mesa até o começo dos rasgos), mm
PISO_BASE = 2.0           # fundo da cavidade da base, mm
Z_CABO = 3.0              # a saída do cabo começa a 3 mm da mesa
PAREDE_CAV = 2.0          # parede entre cavidade e rasgos, mm
FECHAR_RASGOS = 0.4       # une os rasgos quando a parede entre eles < 0,8 mm
RAIO_CANTO = 2.0          # arredondamento dos cantos do contorno externo
LIMITE_TOMBAR_GRAUS = 10.0
SEG_CIRCULO = 1024        # mesma resolução do script original (buffer 256 por quadrante)
SEG_CIRCULO_PREVIA = 160
LIMITE_INTERFERENCIA_MM3 = 0.5

# Botão liga/desliga (gangorra de painel, moldura 21 × 15), entra por trás da base no lado +X (0.4.3)
INT_CORPO = (17.4, 12.7, 15.0)     # largura (X), altura (Z), profundidade (Y) do corpo
INT_TERMINAIS = (14.0, 5.0, 22.0)  # largura, altura, profundidade final (começam a 15 mm)
INT_FURO = (9.6, 3.0, 16.2)        # meia largura do furo, Z inferior, Z superior (furo 19,2 × 13,2)
INT_TRAVA = 11.5                   # meia largura do rebaixo das travas
INT_PLACA = 1.6                    # chapa que sobra para as travas
INT_ALIVIO = (9.5, 2.0)            # meia largura e Z inferior do alívio
INT_Z_CENTRO = 9.6
INT_MARGEM = 0.5
INT_PAREDE_FRENTE = 2.0
INT_PASSO = 0.5
INT_ALTURA_MIN = 18.0              # altura da base ≥ encaixe + 18


# ------------------------------------------------------------ cotas
@dataclass
class Cotas:
    meio: float
    r_ext: float
    r_int: float
    r_cav: float
    r_fora: float          # raio do contorno externo
    y_ref: float
    x_ref: float
    y_fundo: float
    y_cav: float
    prof: float
    z_lito: float          # Z em que litofania e refletor começam (montado)
    altura_total: float


def cotas(p: Parametros) -> Cotas:
    meio = math.radians(p.abertura_graus) / 2
    r_ext = p.raio_externo
    r_int = r_ext - p.t_moldura
    r_cav = r_int - p.sup_folga - PAREDE_CAV
    y_ref = -r_int * math.cos(meio) + 1.5
    x_ref = r_ext * math.sin(meio)
    y_fundo = y_ref + p.sup_esp_refletor + p.sup_folga + p.sup_parede
    y_cav = y_ref - p.sup_folga - PAREDE_CAV
    z_lito = p.sup_altura_base - p.sup_encaixe_base
    return Cotas(meio, r_ext, r_int, r_cav, r_ext + p.sup_folga + p.sup_parede, y_ref, x_ref, y_fundo, y_cav,
                 r_cav + y_cav, z_lito, z_lito + p.altura + TAMPA_TETO)


def posicao_interruptor(p: Parametros) -> float | None:
    """X do centro do botão, o mais perto possível da ponta; None se não couber."""
    c = cotas(p)
    r_al = c.r_fora - INT_PAREDE_FRENTE
    limites = []
    for larg, prof in ((INT_CORPO[0], INT_CORPO[2]), (INT_TERMINAIS[0], INT_TERMINAIS[2])):
        y = c.y_fundo - prof - INT_MARGEM
        if y <= -r_al:
            return None
        limites.append(math.sqrt(r_al ** 2 - y ** 2) - larg / 2 - INT_MARGEM)
    x = math.floor(min(limites) / INT_PASSO + 1e-9) * INT_PASSO
    return x if x > 0 else None


def folga_led(p: Parametros) -> float:
    """Parede que sobra ao lado do assento do LED (precisa ser ≥ 1 mm)."""
    c = cotas(p)
    return PAREDE_CAV - max(0.0, (p.sup_led + 1) / 2 - c.prof / 2)


def faixa_coberta_pela_tampa(p: Parametros) -> float:
    """Quanto do topo da IMAGEM fica escondido dentro da tampa (mm)."""
    return max(0.0, p.sup_encaixe_tampa - p.borda)


def algum_suporte(p: Parametros) -> bool:
    return p.formato == CURVA and (p.sup_base or p.sup_refletor or p.sup_tampa)


def motivo_desativado(p: Parametros) -> str:
    """Grupo Suporte desativado (não é erro): explica por quê."""
    if p.formato != CURVA:
        return "O suporte só existe na Luminária curva."
    if p.faixa_inferior <= 0:
        return "Sem faixa inferior lisa não há onde encaixar a litofania na base."
    return ""


def erros_suporte(p: Parametros) -> list[str]:
    """Impede exportar o SUPORTE (a litofania continua liberada)."""
    e: list[str] = []
    if p.erros():
        return e
    if not (60 <= p.abertura_graus <= 180):
        e.append(f"O suporte só é gerado com abertura entre 60° e 180° (está em {p.abertura_graus:g}°).")
        return e
    for nome, v in (("folga", p.sup_folga), ("parede externa", p.sup_parede), ("espessura do refletor",
                    p.sup_esp_refletor), ("janela da tampa", p.sup_janela), ("diâmetro do LED", p.sup_led),
                    ("encaixe da base", p.sup_encaixe_base), ("encaixe da tampa", p.sup_encaixe_tampa),
                    ("largura do cabo", p.sup_cabo_larg), ("altura do cabo", p.sup_cabo_alt)):
        if v <= 0:
            e.append(f"O campo {nome} precisa ser maior que zero.")
    if e:
        return e
    if p.sup_janela >= TAMPA_TETO:
        e.append(f"A janela da tampa precisa ser mais fina que o teto da tampa ({TAMPA_TETO:g} mm).")
    if p.sup_encaixe_base > p.faixa_inferior:
        e.append(f"O encaixe da base ({p.sup_encaixe_base:g} mm) é maior que a faixa inferior "
                 f"({p.faixa_inferior:g} mm): cobriria a imagem.")
    minimo = p.sup_encaixe_base + p.sup_cabo_alt + 4
    if p.sup_altura_base < minimo:
        e.append(f"A altura da base ({p.sup_altura_base:g} mm) precisa ser de pelo menos {minimo:g} mm "
                 "(encaixe + altura do cabo + 4).")
    c = cotas(p)
    if c.r_cav <= 3 or c.prof <= 3:
        e.append("O arco é pequeno demais: não sobra cavidade para o LED dentro da base.")
    elif folga_led(p) < 1:
        e.append(f"O LED de {p.sup_led:g} mm não cabe: a cavidade tem {c.prof:.1f} mm de profundidade "
                 f"e o assento precisa de {p.sup_led + 1:g} mm com pelo menos 1 mm de parede "
                 f"(sobrariam {folga_led(p):.2f} mm). Aumente o arco ou use um LED menor.")
    if p.sup_cabo_larg >= 2 * c.r_cav:
        e.append("A saída do cabo é mais larga que a cavidade.")
    if p.sup_interruptor and p.sup_base:
        if p.sup_altura_base < p.sup_encaixe_base + INT_ALTURA_MIN:
            e.append(f"Com o furo do botão, a altura da base ({p.sup_altura_base:g} mm) precisa ser de pelo "
                     f"menos {p.sup_encaixe_base + INT_ALTURA_MIN:g} mm (encaixe + {INT_ALTURA_MIN:g}).")
        x = posicao_interruptor(p)
        if x is None:
            e.append("O botão liga/desliga não cabe na base: o arco é pequeno demais.")
        elif x - INT_CORPO[0] / 2 < (p.sup_led + 1) / 2:
            e.append(f"O botão liga/desliga bateria no LED: o corpo começa em X = {x - INT_CORPO[0] / 2:.1f} mm "
                     f"e o assento do LED vai até {(p.sup_led + 1) / 2:g} mm. Aumente o arco ou use um LED menor.")
    return e


# ------------------------------------------------------------ contornos 2D
def _circulo(r: float, n: int, cx: float = 0.0, cy: float = 0.0) -> m3.CrossSection:
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    return m3.CrossSection([np.column_stack([cx + r * np.cos(t), cy + r * np.sin(t)])])


def _caixa(x0, y0, x1, y1) -> m3.CrossSection:
    return m3.CrossSection([np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float)])


def _setor_anel(r0: float, r1: float, meio: float, n: int = 240) -> m3.CrossSection:
    th = np.linspace(-meio, meio, n)
    fora = np.column_stack([r1 * np.sin(th), -r1 * np.cos(th)])
    dentro = np.column_stack([r0 * np.sin(th[::-1]), -r0 * np.cos(th[::-1])])
    return m3.CrossSection([np.vstack([fora, dentro])])


@dataclass
class Contornos:
    externo: m3.CrossSection
    rasgos: m3.CrossSection
    rasgo_lito: m3.CrossSection
    rasgo_ref: m3.CrossSection
    cavidade: m3.CrossSection
    assento_led: m3.CrossSection
    cabo: m3.CrossSection
    int_furo: m3.CrossSection | None = None
    int_travas: m3.CrossSection | None = None
    int_alivio: m3.CrossSection | None = None


def contornos(p: Parametros, seg: int = SEG_CIRCULO) -> Contornos:
    c = cotas(p)
    f = p.sup_folga
    externo = _circulo(c.r_fora, seg) ^ _caixa(-500, -500, 500, c.y_fundo)
    externo = externo.offset(-RAIO_CANTO, m3.JoinType.Round, quality=64).offset(RAIO_CANTO, m3.JoinType.Round,
                                                                                quality=64)
    rasgo_lito = _setor_anel(c.r_int - f, c.r_ext + f, c.meio + math.radians(1.0))
    rasgo_ref = _caixa(-(c.x_ref + f), c.y_ref - f, c.x_ref + f, c.y_ref + p.sup_esp_refletor + f)
    rasgos = (rasgo_lito + rasgo_ref).offset(FECHAR_RASGOS, m3.JoinType.Round, quality=64) \
        .offset(-FECHAR_RASGOS, m3.JoinType.Round, quality=64)
    cavidade = _circulo(c.r_cav, seg) ^ _caixa(-500, -500, 500, c.y_cav)
    assento = _circulo((p.sup_led + 1) / 2, 128, 0.0, c.y_cav - c.prof / 2)
    w = p.sup_cabo_larg / 2
    cabo = _caixa(-w, c.y_cav - p.sup_cabo_larg, w, c.y_fundo + 1)
    k = Contornos(externo, rasgos, rasgo_lito, rasgo_ref, cavidade, assento, cabo)
    x = posicao_interruptor(p) if p.sup_interruptor else None
    if x is not None:
        hw = INT_FURO[0]
        k.int_furo = _caixa(x - hw, c.y_cav - 1, x + hw, c.y_fundo + 1)
        k.int_travas = _caixa(x - INT_TRAVA, c.y_cav - 1, x + INT_TRAVA, c.y_fundo - INT_PLACA)
        k.int_alivio = _circulo(c.r_fora - INT_PAREDE_FRENTE, seg) ^ _caixa(x - INT_ALIVIO[0], -500,
                                                                            x + INT_ALIVIO[0], c.y_cav)
    return k


def _ext(cs: m3.CrossSection, z0: float, h: float) -> m3.Manifold:
    return cs.extrude(h).translate((0, 0, z0))


# ------------------------------------------------------------ peças
@dataclass
class Pecas:
    """Peças em posição MONTADA (para conferir interferências) e de IMPRESSÃO (para exportar)."""
    base: m3.Manifold | None
    refletor: m3.Manifold | None
    tampa: m3.Manifold | None
    base_montada: m3.Manifold | None
    refletor_montado: m3.Manifold | None
    tampa_montada: m3.Manifold | None
    cotas: Cotas


def gerar_pecas(p: Parametros, seg: int = SEG_CIRCULO, todas: bool = False) -> Pecas:
    c = cotas(p)
    k = contornos(p, seg)
    hb = p.sup_altura_base
    base = refl = tampa = None
    base_m = refl_m = tampa_m = None
    if p.sup_base or todas:
        base = _ext(k.externo, 0, hb)
        base -= _ext(k.rasgos, hb - p.sup_encaixe_base, p.sup_encaixe_base + 1)
        base -= _ext(k.cavidade + k.assento_led, PISO_BASE, hb)
        base -= _ext(k.cabo, Z_CABO, p.sup_cabo_alt)
        if k.int_furo is not None:
            z0, z1 = INT_FURO[1], INT_FURO[2]
            base -= _ext(k.int_furo + k.int_travas, z0, z1 - z0)
            base -= _ext(k.int_alivio, INT_ALIVIO[1], z1 - INT_ALIVIO[1])
        base_m = base
    if p.sup_refletor or todas:
        placa = _caixa(-c.x_ref, c.y_ref, c.x_ref, c.y_ref + p.sup_esp_refletor)
        refl_m = _ext(placa, c.z_lito, p.altura)
        # impressão: deitado (X = largura, Y = altura, Z = espessura)
        refl = _caixa(-c.x_ref, 0, c.x_ref, p.altura).extrude(p.sup_esp_refletor)
        bb = refl.bounding_box()
        refl = refl.translate((-bb[0], 0, 0))
    if p.sup_tampa or todas:
        ht = TAMPA_TETO + p.sup_encaixe_tampa
        tampa = _ext(k.externo, 0, ht)
        tampa -= _ext(k.rasgos, TAMPA_TETO, ht)
        tampa -= _ext(k.cavidade, p.sup_janela, ht)
        # montada: gira 180° em torno de Y e encaixa no topo da litofania
        tampa_m = tampa.rotate((0, 180, 0)).translate((0, 0, c.altura_total))
    return Pecas(base, refl, tampa, base_m, refl_m, tampa_m, c)


def volumes_interruptor(p: Parametros) -> dict[str, m3.Manifold]:
    """Corpo e terminais do botão na posição montada (para conferir interferência)."""
    x = posicao_interruptor(p)
    if not p.sup_interruptor or x is None:
        return {}
    c = cotas(p)
    out = {}
    for nome, (larg, alt, p0, p1) in (("botao", (INT_CORPO[0], INT_CORPO[1], 0.0, INT_CORPO[2])),
                                      ("terminais", (INT_TERMINAIS[0], INT_TERMINAIS[1], INT_CORPO[2],
                                                     INT_TERMINAIS[2]))):
        cs = _caixa(x - larg / 2, c.y_fundo - p1, x + larg / 2, c.y_fundo - p0)
        out[nome] = _ext(cs, INT_Z_CENTRO - alt / 2, alt)
    return out


def volume_led(p: Parametros, c: Cotas) -> m3.Manifold:
    """Placa do LED deitada no assento (2 mm de espessura, folgada para cima)."""
    return _ext(_circulo(p.sup_led / 2, 128, 0.0, c.y_cav - c.prof / 2), PISO_BASE, 2.0)


def envelope_litofania(p: Parametros, c: Cotas) -> m3.Manifold:
    """Sólido que contém a litofania montada (setor R_int..R_ext, altura toda). Conservador para interferência."""
    return _ext(_setor_anel(c.r_int, c.r_ext, c.meio, 720), c.z_lito, p.altura)


# ------------------------------------------------------------ verificação
@dataclass
class VerificacaoSuporte:
    ok: bool
    pecas: dict
    interferencias_mm3: dict
    tombamento_graus: dict
    centro_massa_mm: list
    problemas: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)

    def para_dict(self) -> dict:
        return {"aprovado": self.ok, "pecas": self.pecas, "interferencias_mm3": self.interferencias_mm3,
                "centro_de_massa_montado_mm": self.centro_massa_mm,
                "angulo_de_tombamento_graus": self.tombamento_graus,
                "problemas": self.problemas, "avisos": self.avisos}


def _dims(man: m3.Manifold) -> list[float]:
    b = man.bounding_box()
    return [round(b[3] - b[0], 3), round(b[4] - b[1], 3), round(b[5] - b[2], 3)]


def _centroide(man: m3.Manifold) -> tuple[float, np.ndarray]:
    mm = man.to_mesh()
    V = np.asarray(mm.vert_properties[:, :3], float)
    F = np.asarray(mm.tri_verts, np.int64)
    a, b, cc = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    vol6 = np.einsum("ij,ij->i", a, np.cross(b, cc))
    vol = vol6.sum() / 6
    cen = ((a + b + cc) * vol6[:, None]).sum(0) / (24 * vol) if vol else np.zeros(3)
    return float(vol), cen


def centroide_malha(malha: Malha) -> tuple[float, np.ndarray]:
    V, F = malha.V, malha.F
    a, b, cc = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    vol6 = np.einsum("ij,ij->i", a, np.cross(b, cc))
    vol = vol6.sum() / 6
    return float(vol), ((a + b + cc) * vol6[:, None]).sum(0) / (24 * vol)


def verificar_suporte(p: Parametros, pc: Pecas, litofania: Malha | None = None) -> VerificacaoSuporte:
    """Malhas fechadas, um corpo só, apoiadas em Z = 0, sem interferência na montagem, tombamento."""
    problemas, avisos, info = [], [], {}
    c = pc.cotas
    for nome, peca in (("base", pc.base), ("refletor", pc.refletor), ("tampa", pc.tampa)):
        if peca is None:
            continue
        st = peca.status()
        corpos = len(peca.decompose())
        vol = peca.volume()
        b = peca.bounding_box()
        info[nome] = {"dimensoes_mm": _dims(peca), "volume_cm3": round(vol / 1000, 3), "corpos": corpos,
                      "triangulos": peca.num_tri(), "fechada": st == m3.Error.NoError and vol > 0}
        if st != m3.Error.NoError or vol <= 0:
            problemas.append(f"A {nome} não é uma malha fechada ({st}).")
        if corpos != 1:
            problemas.append(f"A {nome} saiu em {corpos} corpos separados (deveria ser um só).")
        if abs(b[2]) > 1e-6:
            problemas.append(f"A {nome} não está apoiada em Z = 0.")

    lito = envelope_litofania(p, c)
    montadas = {"litofania": lito, "base": pc.base_montada, "refletor": pc.refletor_montado,
                "tampa": pc.tampa_montada}
    inter = {}
    nomes = [n for n, v in montadas.items() if v is not None]
    for i, a in enumerate(nomes):
        for b in nomes[i + 1:]:
            v = (montadas[a] ^ montadas[b]).volume()
            inter[f"{a}_{b}"] = round(v, 4)
            if v >= LIMITE_INTERFERENCIA_MM3:
                problemas.append(f"A {a} invade a {b} na montagem ({v:.2f} mm³).")
    if pc.base_montada is not None:
        led = volume_led(p, c)
        for nome, vol in volumes_interruptor(p).items():
            for alvo, man in (("base", pc.base_montada), ("led", led)):
                v = (vol ^ man).volume()
                inter[f"{nome}_{alvo}"] = round(v, 4)
                if v >= LIMITE_INTERFERENCIA_MM3:
                    oque = "o corpo do botão" if nome == "botao" else "os terminais do botão"
                    problemas.append(f"Na montagem, {oque} invade{'m' if nome == 'terminais' else ''} "
                                     f"{'a base' if alvo == 'base' else 'o LED'} ({v:.2f} mm³).")

    # centro de massa do conjunto montado (mesmo material em todas as peças)
    massas = []
    if litofania is not None:
        vl, cl = centroide_malha(litofania)
        massas.append((vl, cl + np.array([0, 0, c.z_lito])))
    else:
        massas.append(_centroide(lito))
    for peca in (pc.base_montada, pc.refletor_montado, pc.tampa_montada):
        if peca is not None:
            massas.append(_centroide(peca))
    vt = sum(v for v, _ in massas)
    cm = sum(v * cc for v, cc in massas) / vt
    tomb = {}
    if pc.base_montada is not None:
        y_frente = -c.r_fora
        frente = math.degrees(math.atan2(cm[1] - y_frente, cm[2]))
        tras = math.degrees(math.atan2(c.y_fundo - cm[1], cm[2]))
        tomb = {"para_frente": round(frente, 1), "para_tras": round(tras, 1)}
        if min(frente, tras) < LIMITE_TOMBAR_GRAUS:
            lado = "para a frente" if frente < tras else "para trás"
            avisos.append(f"A luminária pode tombar {lado}: o ângulo de tombamento é {min(frente, tras):.1f}° "
                          f"(estimativa; abaixo de {LIMITE_TOMBAR_GRAUS:g}° é arriscado).")
    cob = faixa_coberta_pela_tampa(p)
    if pc.tampa is not None and cob > 0:
        avisos.append(f"A tampa cobre {cob:.1f} mm do topo da imagem (faixa sombreada na prévia).")
    return VerificacaoSuporte(not problemas, info, inter, tomb, [round(float(v), 2) for v in cm], problemas, avisos)


def resumo_medidas(p: Parametros) -> dict:
    """Medidas analíticas de cada peça (para a tela, sem gerar malhas)."""
    c = cotas(p)
    # largura do contorno externo: corda na altura y_fundo (aprox., sem o arredondamento dos cantos)
    pecas = gerar_pecas(p, SEG_CIRCULO_PREVIA, todas=True)
    return {"base": _dims(pecas.base), "refletor": _dims(pecas.refletor), "tampa": _dims(pecas.tampa),
            "altura_montada": round(c.altura_total, 2)}


def malha_de(man: m3.Manifold) -> Malha:
    mm = man.to_mesh()
    return Malha(np.asarray(mm.vert_properties[:, :3], float), np.asarray(mm.tri_verts, np.int64))
