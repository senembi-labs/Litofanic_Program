"""Modelos de negócio: conjuntos fixos de medidas de produtos vendidos (botão "Gerar modelo de negócio").

Separados da interface e dos padrões de Parametros: "Voltar às medidas padrão" continua 150 × 100 sem furo.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from .parametros import CURVA, Parametros


@dataclass(frozen=True)
class ModeloNegocio:
    codigo: str
    nome: str
    medidas: dict          # campos de Parametros (medidas e suporte); ajustes da foto não entram

    @property
    def rotulo(self) -> str:
        return f"{self.codigo} {self.nome}"

    def aplicar(self, p: Parametros) -> Parametros:
        """Parametros com as medidas do produto; brilho, contraste, gama e k ficam como estavam."""
        return replace(p, **self.medidas)


MODELO_100112 = ModeloNegocio(
    codigo="100112",
    nome="Luminária de Litofania 135 × 90",
    medidas={
        "formato": CURVA,
        "largura": 135.0, "altura": 90.0, "abertura_graus": 120.0,
        "t_min": 0.72, "t_max": 2.7, "t_moldura": 3.6,
        "borda": 1.8, "usar_faixa": True, "faixa_inferior": 8.1, "moldura_inferior": 1.8,
        "passo": 0.18,
        "sup_base": True, "sup_refletor": True, "sup_tampa": True, "sup_interruptor": True,
        "sup_altura_base": 26.0, "sup_encaixe_base": 7.2, "sup_encaixe_tampa": 3.6,
        "sup_parede": 2.7, "sup_esp_refletor": 2.7,
        "sup_led": 20.0, "sup_folga": 0.15, "sup_janela": 0.8,
        "sup_cabo_larg": 12.0, "sup_cabo_alt": 6.0,
    },
)

DICA_100112 = "Luminária 100112: imagem de 135 × 90 mm, base com botão, refletor e tampa"


def mesma_proporcao(a: Parametros, b: Parametros, tolerancia: float = 0.001) -> bool:
    """True se a proporção da área útil muda até 0,1 % (aí o recorte é mantido)."""
    return abs(b.proporcao / a.proporcao - 1) <= tolerancia
