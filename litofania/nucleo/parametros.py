"""Parâmetros da peça, valores padrão e validação."""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, fields

CURVA = "curva"
PLANA = "plana"
CILINDRO = "cilindro"      # 0.6.0: tubo de 360°, sem refletor
ESFERA = "esfera"          # 0.6.0: globo, foto como mapa (longitude × latitude), aberto embaixo
FORMATOS = (CURVA, PLANA, CILINDRO, ESFERA)
FECHADOS = (CILINDRO, ESFERA)
NOMES_FORMATO = {CURVA: "Luminária curva", PLANA: "Placa plana", CILINDRO: "Cilindro", ESFERA: "Esfera (globo)"}


@dataclass
class Parametros:
    formato: str = CURVA
    largura: float = 150.0          # W: comprimento do arco na face externa (curva) ou largura (plana), mm
    altura: float = 100.0           # H, mm
    abertura_graus: float = 120.0   # só curva
    t_min: float = 0.8              # espessura no ponto mais claro, mm
    t_max: float = 3.0              # espessura no ponto mais escuro, mm
    t_moldura: float = 4.0          # espessura da moldura e da faixa inferior, mm
    borda: float = 2.0              # largura da moldura nas laterais e em cima, mm
    usar_faixa: bool = True         # faixa inferior lisa (sempre ligada na curva)
    faixa_inferior: float = 9.0     # mm (8 mm entram no rasgo da base)
    moldura_inferior: float = 2.0   # moldura entre a faixa inferior e a imagem, mm
    passo: float = 0.2              # passo da malha, mm
    k_luz: float = 1.6              # coeficiente da simulação de luz, 1/mm (estimativa)
    brilho: float = 0.0             # -1 .. 1
    contraste: float = 1.0          # 0.1 .. 3
    gama: float = 1.0               # 0.2 .. 5
    # ----- suporte da luminária curva (0.2.0); projetos 0.1.x abrem com estes padrões -----
    sup_base: bool = True
    sup_refletor: bool = True
    sup_tampa: bool = True
    sup_led: float = 20.0           # diâmetro da placa do LED, mm
    sup_folga: float = 0.15         # folga dos encaixes, por lado, mm
    sup_altura_base: float = 22.0
    sup_encaixe_base: float = 8.0   # quanto da litofania entra na base
    sup_encaixe_tampa: float = 4.0  # quanto da litofania entra na tampa
    sup_janela: float = 0.8         # espessura da janela da tampa
    sup_parede: float = 3.0         # parede externa
    sup_esp_refletor: float = 3.0
    sup_cabo_larg: float = 12.0
    sup_cabo_alt: float = 6.0
    # ----- 0.4.3: furo para o botão liga/desliga na base; projetos antigos abrem sem o furo -----
    sup_interruptor: bool = False
    # ----- 0.6.0: cilindro e esfera -----
    diametro: float = 100.0         # diâmetro externo (na moldura), mm
    furo_base: float = 60.0         # esfera: diâmetro da abertura de baixo, na face interna, mm

    # ----- grandezas derivadas -----
    # ----- comprimentos da peça desenrolada (s ao longo da largura, z ao longo da altura) -----
    @property
    def fechado(self) -> bool:
        return self.formato in FECHADOS

    @property
    def comp_s(self) -> float:
        """Comprimento na direção da largura: arco/largura, ou a volta inteira (π·D) no cilindro e na esfera."""
        return math.pi * self.diametro if self.fechado else self.largura

    @property
    def lat_base(self) -> float:
        """Esfera: latitude (rad, negativa) da borda da abertura de baixo, na face interna."""
        ri = self.raio_interno
        if ri <= 0:
            return -math.pi / 2
        return -math.acos(max(-1.0, min(1.0, self.furo_base / (2 * ri))))

    @property
    def lat_base_externa(self) -> float:
        """Esfera: latitude em que a face EXTERNA encontra o plano da abertura (a base fica plana)."""
        return math.asin(max(-1.0, min(1.0, self.raio_interno * math.sin(self.lat_base) / self.raio_externo)))

    @property
    def comp_z(self) -> float:
        """Comprimento na direção da altura: altura, ou o meridiano externo da base até o polo na esfera."""
        if self.formato == ESFERA:
            return self.raio_externo * (math.pi / 2 - self.lat_base_externa)
        return self.altura

    @property
    def faixa_efetiva(self) -> float:
        if self.formato == CURVA or self.usar_faixa:
            return self.faixa_inferior
        return 0.0

    @property
    def janela(self) -> tuple[float, float, float, float]:
        """Área útil da imagem (s0, s1, z0, z1) em mm, no plano da peça desenrolada."""
        z0 = self.faixa_efetiva + (self.moldura_inferior if self.faixa_efetiva > 0 else self.borda)
        if self.fechado:     # a imagem dá a volta inteira: sem moldura nas laterais
            return 0.0, self.comp_s, z0, self.comp_z - self.borda
        return self.borda, self.largura - self.borda, z0, self.altura - self.borda

    @property
    def area_util(self) -> tuple[float, float]:
        s0, s1, z0, z1 = self.janela
        return s1 - s0, z1 - z0

    @property
    def proporcao(self) -> float:
        """altura / largura da área útil (trava do recorte)."""
        w, h = self.area_util
        return h / w

    @property
    def raio_externo(self) -> float:
        if self.fechado:
            return self.diametro / 2
        return self.largura / math.radians(self.abertura_graus)

    @property
    def raio_interno(self) -> float:
        return self.raio_externo - self.t_moldura

    @property
    def grade(self) -> tuple[int, int]:
        """(nx, ny) número de pontos da malha."""
        return int(round(self.comp_s / self.passo)) + 1, int(round(self.comp_z / self.passo)) + 1

    def eixos(self):
        """Coordenadas (s, z) das colunas e linhas da grade, em mm.

        Quando a medida é múltipla do passo, k·passo (igual às versões anteriores, STL idêntico). Quando não é
        (ex.: 100 mm com passo 0,3), as linhas são espaçadas por igual para fechar a medida exata; antes saía
        99,9 mm e a exportação era recusada."""
        import numpy as np
        nx, ny = self.grade

        def eixo(n, comp):
            if abs((n - 1) * self.passo - comp) < 1e-9:
                return np.arange(n) * self.passo
            return np.linspace(0.0, comp, n)
        return eixo(nx, self.comp_s), eixo(ny, self.comp_z)

    @property
    def n_triangulos(self) -> int:
        nx, ny = self.grade
        if self.formato == CILINDRO:
            return 4 * (nx - 1) * ny          # duas superfícies + anéis de cima e de baixo
        if self.formato == ESFERA:
            return 4 * (nx - 1) * (ny - 2) + 2 * (nx - 1) + 2 * (nx - 1)   # superfícies + polos + anel
        return 4 * (nx - 1) * (ny - 1) + 4 * ((nx - 1) + (ny - 1))

    @property
    def tamanho_stl_bytes(self) -> int:
        return 84 + 50 * self.n_triangulos

    def pixels_necessarios(self) -> tuple[int, int]:
        w, h = self.area_util
        return int(math.ceil(w / self.passo)), int(math.ceil(h / self.passo))

    def dimensoes_esperadas(self) -> tuple[float, float, float]:
        """X x Y x Z da peça exportada, calculados analiticamente."""
        if self.formato == PLANA:
            return self.largura, self.t_moldura, self.altura
        if self.formato == CILINDRO:
            return self.diametro, self.diametro, self.altura
        if self.formato == ESFERA:   # X e Y: no máximo D (o relevo fica para dentro da moldura)
            return self.diametro, self.diametro, self.altura_esfera
        ro, ri = self.raio_externo, self.raio_interno
        half = math.radians(self.abertura_graus) / 2
        x = 2 * ro * math.sin(half) if half <= math.pi / 2 else 2 * ro
        y_min = -ro
        y_max = -ri * math.cos(half) if half <= math.pi / 2 else -ro * math.cos(half)
        return x, y_max - y_min, self.altura

    @property
    def altura_esfera(self) -> float:
        """Altura da esfera apoiada na mesa: do plano da abertura até o polo."""
        return self.raio_externo - self.raio_interno * math.sin(self.lat_base)

    def avisos_formato(self) -> list[str]:
        """Avisos que não impedem exportar (impressão)."""
        if self.formato != ESFERA or self.erros():
            return []
        le = math.degrees(self.lat_base_externa)
        if le >= -45:
            return []
        zc = self.raio_externo * math.sin(math.radians(-45))
        furo45 = 2 * math.sqrt(max(self.raio_interno ** 2 - zc ** 2, 0))
        return [f"A parte de baixo da esfera (de −45° até {le:.0f}° de latitude) tem balanço maior que 45°: "
                f"ative suporte no fatiador só nessa faixa, ou aumente a abertura de baixo para "
                f"{math.ceil(furo45)} mm para imprimir sem suporte."]

    # ----- persistência -----
    def para_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def de_dict(cls, d: dict) -> "Parametros":
        nomes = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in nomes})

    def ajustes_neutros(self) -> bool:
        return self.brilho == 0.0 and self.contraste == 1.0 and self.gama == 1.0

    # ----- validação -----
    def erros(self) -> list[str]:
        """Medidas impossíveis. Lista vazia = pode gerar."""
        e: list[str] = []
        if self.formato not in FORMATOS:
            e.append("Formato desconhecido.")
        if self.formato == ESFERA:
            if self.diametro <= 0:
                e.append("O diâmetro precisa ser maior que zero.")
        elif self.largura <= 0 or self.altura <= 0 or (self.fechado and self.diametro <= 0):
            e.append("Largura e altura precisam ser maiores que zero." if not self.fechado
                     else "Diâmetro e altura precisam ser maiores que zero.")
        if self.fechado and self.diametro > 0 and self.raio_interno <= 1:
            e.append("A moldura é mais grossa que o raio: aumente o diâmetro.")
        if self.formato == ESFERA and self.raio_interno > 1:
            if not (5 <= self.furo_base <= 1.9 * self.raio_interno):
                e.append(f"A abertura de baixo precisa ficar entre 5 e {1.9 * self.raio_interno:.0f} mm "
                         "(é por onde entra a luz e a esfera se apoia).")
        if self.t_min <= 0:
            e.append("A espessura mínima (ponto mais claro) precisa ser maior que zero.")
        if self.t_min >= self.t_max:
            e.append("A espessura mínima precisa ser menor que a máxima (claro = fino, escuro = grosso).")
        if self.t_max > self.t_moldura:
            e.append("A espessura máxima não pode passar a da moldura: o relevo ficaria acima da moldura.")
        if self.borda < 0 or self.moldura_inferior < 0 or self.faixa_inferior < 0:
            e.append("Moldura e faixa inferior não podem ser negativas.")
        if not (0.05 <= self.passo <= 1.0):
            e.append("O passo da malha precisa ficar entre 0,05 e 1 mm.")
        w, h = self.area_util
        if w <= 1 or h <= 1:
            e.append("A moldura e a faixa inferior ocupam a peça toda: não sobra área para a imagem.")
        if self.formato == CURVA:
            if not (10 <= self.abertura_graus <= 300):
                e.append("A abertura do arco precisa ficar entre 10° e 300°.")
            elif self.raio_interno <= 1:
                e.append("A moldura é mais grossa que o raio do arco: aumente o comprimento ou reduza a abertura.")
        if not (0 < self.k_luz <= 20):
            e.append("O k da simulação de luz precisa ficar entre 0 e 20 por mm.")
        if not (0.1 <= self.contraste <= 5) or not (0.1 <= self.gama <= 10) or not (-1 <= self.brilho <= 1):
            e.append("Ajuste de imagem fora da faixa (brilho -1 a 1, contraste 0,1 a 5, gama 0,1 a 10).")
        return e


# Medidas com que a base e o painel fixos foram projetados.
PADRAO = Parametros()
