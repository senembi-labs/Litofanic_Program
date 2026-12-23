"""Exportação: pasta com a litofania, o suporte sob medida (base, refletor, tampa), a prévia e o info."""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import unicodedata
from dataclasses import dataclass, field

import cv2
import numpy as np

from .. import __version__
from . import suporte as sup
from .imagem import MapaEspessura, Recorte, mapa_espessura, previa_luz_bgr
from .malha import gerar_malha, gravar_stl, verificar
from .parametros import CURVA, Parametros

PECAS_SUPORTE = ("base", "refletor", "tampa")


def nome_seguro(nome: str) -> str:
    """Nome de arquivo válido no Windows (mantém acentos, troca caracteres proibidos)."""
    nome = unicodedata.normalize("NFC", nome).strip()
    nome = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nome)
    nome = re.sub(r"\s+", "_", nome).strip("._")
    return nome[:80] or "foto"


def pecas_marcadas(p: Parametros) -> list[str]:
    if p.formato != CURVA or sup.motivo_desativado(p):
        return []
    return [n for n in PECAS_SUPORTE if getattr(p, f"sup_{n}")]


def arquivos_saida(nome: str, p: Parametros) -> list[str]:
    n = nome_seguro(nome)
    arqs = [f"litofania_{n}.stl", f"previa_luz_{n}.png", f"info_{n}.json"]
    if not sup.erros_suporte(p):
        arqs += [f"{peca}_{n}.stl" for peca in pecas_marcadas(p)]
    return arqs


def gravar_png(caminho: str, img: np.ndarray) -> None:
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise IOError("Falha ao codificar a prévia em PNG.")
    with open(caminho, "wb") as f:   # open() do Python aceita acentos no Windows
        f.write(buf.tobytes())


class ErroExportacao(Exception):
    pass


@dataclass
class Resultado:
    pasta: str
    arquivos: list[str]
    info: dict
    avisos: list[str]
    suporte_gravado: bool = False
    problemas_suporte: list[str] = field(default_factory=list)


def _gravar_atomico(malha, caminho, nome, cb):
    tmp = caminho + ".parcial"
    try:
        gravar_stl(malha, tmp, nome, cb)
        os.replace(tmp, caminho)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def exportar(cinza: np.ndarray, recorte: Recorte, p: Parametros, pasta: str, nome: str,
             foto_origem: str = "", progresso=lambda f, msg: None, cancelado=lambda: False) -> Resultado:
    """Gera, verifica e grava. Litofania reprovada: nada é gravado.
    Suporte reprovado ou impossível: a litofania é gravada e o suporte não, com o motivo."""
    erros = p.erros()
    if erros:
        raise ErroExportacao("Medidas inválidas:\n- " + "\n- ".join(erros))

    def checar():
        if cancelado():
            raise InterruptedError

    n = nome_seguro(nome)
    progresso(0.02, "Calculando o mapa de espessura…")
    mapa: MapaEspessura = mapa_espessura(cinza, recorte, p)
    checar()
    progresso(0.08, "Montando a malha…")
    malha = gerar_malha(mapa.T, p, cancelado)
    checar()
    progresso(0.18, "Conferindo a malha…")
    ver = verificar(malha, p)
    checar()
    if not ver.ok:
        raise ErroExportacao("A peça não passou na verificação e não foi gravada:\n- " + "\n- ".join(ver.problemas))

    # ---------- suporte (calculado antes de gravar, para não gravar nada pela metade) ----------
    marcadas = pecas_marcadas(p)
    problemas_sup: list[str] = []
    ver_sup = None
    pecas = None
    if p.formato == CURVA and sup.motivo_desativado(p):
        problemas_sup.append(sup.motivo_desativado(p))
    elif marcadas:
        problemas_sup = sup.erros_suporte(p)
        if not problemas_sup:
            progresso(0.24, "Calculando base, refletor e tampa…")
            pecas = sup.gerar_pecas(p)
            checar()
            progresso(0.30, "Conferindo o suporte…")
            ver_sup = sup.verificar_suporte(p, pecas, malha)
            problemas_sup = list(ver_sup.problemas)
            checar()

    os.makedirs(pasta, exist_ok=True)
    caminho_stl = os.path.join(pasta, f"litofania_{n}.stl")
    progresso(0.35, "Gravando a litofania…")

    def cb_lito(f):
        checar()
        progresso(0.35 + 0.45 * f, "Gravando a litofania…")
    _gravar_atomico(malha, caminho_stl, n, cb_lito)
    arquivos = [caminho_stl]

    gravou_sup = False
    if pecas is not None and not problemas_sup:
        for i, nome_peca in enumerate(marcadas):
            checar()
            progresso(0.82 + 0.03 * i, f"Gravando {nome_peca}…")
            caminho = os.path.join(pasta, f"{nome_peca}_{n}.stl")
            _gravar_atomico(sup.malha_de(getattr(pecas, nome_peca)), caminho, f"{nome_peca} {n}", None)
            arquivos.append(caminho)
        gravou_sup = True

    progresso(0.92, "Gravando a prévia…")
    caminho_prev = os.path.join(pasta, f"previa_luz_{n}.png")
    gravar_png(caminho_prev, previa_luz_bgr(mapa.T, p))
    arquivos.append(caminho_prev)

    avisos = list(mapa.avisos)
    if problemas_sup:
        avisos.append("O suporte NÃO foi gravado:\n  - " + "\n  - ".join(problemas_sup))
    if ver_sup is not None:
        avisos += ver_sup.avisos

    info = {
        "programa": f"Litofania Senembi {__version__}",
        "gerado_em": _dt.datetime.now().isoformat(timespec="seconds"),
        "foto": os.path.basename(foto_origem) if foto_origem else "",
        "formato": "Luminária curva" if p.formato == CURVA else "Placa plana",
        "parametros": p.para_dict(),
        "medidas": {
            "dimensoes_mm": [round(v, 2) for v in ver.dimensoes_mm],
            "volume_cm3": round(ver.volume_mm3 / 1000, 2),
            "area_util_mm": [round(v, 2) for v in p.area_util],
            "triangulos": int(len(malha.F)),
            "tamanho_stl_bytes": 84 + 50 * int(len(malha.F)),
            **({"raio_externo_mm": round(p.raio_externo, 2), "raio_interno_mm": round(p.raio_interno, 2)}
               if p.formato == CURVA else {}),
        },
        "recorte_px": {k: round(v, 2) for k, v in recorte.para_dict().items()},
        "foto_px": [int(cinza.shape[1]), int(cinza.shape[0])],
        "percentis_1_99": [round(v, 2) for v in mapa.percentis],
        "verificacao": ver.para_dict(),
        "avisos": avisos,
        "simulacao_luz": f"exp(-k·(T - T_min)), k = {p.k_luz:g}/mm (estimativa, não medida)",
    }
    if p.formato == CURVA:
        c = sup.cotas(p)
        info["suporte"] = {
            "pecas_pedidas": marcadas,
            "gravado": gravou_sup,
            "parametros": {k: v for k, v in p.para_dict().items() if k.startswith("sup_")},
            "altura_montada_mm": round(c.altura_total, 2),
            "faixa_da_imagem_coberta_pela_tampa_mm": round(sup.faixa_coberta_pela_tampa(p), 2),
            "cotas_mm": {k: round(getattr(c, k), 3) for k in ("r_ext", "r_int", "r_cav", "y_ref", "x_ref",
                                                             "y_fundo", "y_cav", "prof", "z_lito")},
            "verificacao": ver_sup.para_dict() if ver_sup else None,
            "problemas": problemas_sup,
            "posicao_de_impressao": "base em pé; refletor deitado; tampa com a janela na mesa "
                                    "(para montar, girar a tampa 180° em torno de Y)",
        }
    caminho_info = os.path.join(pasta, f"info_{n}.json")
    with open(caminho_info, "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2, ensure_ascii=False)
    arquivos.append(caminho_info)
    progresso(1.0, "Pronto.")
    return Resultado(pasta, arquivos, info, avisos, gravou_sup, problemas_sup)
