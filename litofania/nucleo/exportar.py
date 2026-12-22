"""Exportação: pasta com litofania, base/painel (quando se aplicam), prévia e info."""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass, field

import cv2
import numpy as np

from .. import __version__
from .imagem import MapaEspessura, Recorte, mapa_espessura, previa_luz_bgr
from .malha import gerar_malha, gravar_stl, verificar
from .parametros import CURVA, PADRAO, Parametros


def pasta_recursos() -> str:
    base = getattr(sys, "_MEIPASS", None)  # PyInstaller
    if base:
        return os.path.join(base, "litofania", "recursos")
    return os.path.join(os.path.dirname(os.path.dirname(__file__)), "recursos")


ARQ_BASE = "base_led_meia_lua.stl"
ARQ_PAINEL = "painel_refletor.stl"


@dataclass
class PecasFixas:
    copiar_base: bool
    copiar_painel: bool
    avisos: list[str] = field(default_factory=list)


def pecas_fixas(p: Parametros) -> PecasFixas:
    """Decide se a base e o painel fixos servem para as medidas atuais."""
    if p.formato != CURVA:
        return PecasFixas(False, False, [])
    def dif(a, b):
        return abs(a - b) > 1e-6
    mudou_encaixe = [nome for nome, a, b in (
        ("comprimento", p.largura, PADRAO.largura),
        ("abertura", p.abertura_graus, PADRAO.abertura_graus),
        ("espessura da moldura", p.t_moldura, PADRAO.t_moldura),
        ("faixa inferior", p.faixa_inferior, PADRAO.faixa_inferior),
    ) if dif(a, b)]
    if mudou_encaixe:
        return PecasFixas(False, False, [
            "Base e painel NÃO foram copiados: com " + ", ".join(mudou_encaixe)
            + " diferente do padrão, a litofania pode não encaixar na base fixa."])
    if dif(p.altura, PADRAO.altura):
        return PecasFixas(True, True, [
            f"A altura mudou para {p.altura:g} mm: a base encaixa, mas o painel refletor continua com 100 mm."])
    return PecasFixas(True, True, [])


def nome_seguro(nome: str) -> str:
    """Nome de arquivo válido no Windows (mantém acentos, troca caracteres proibidos)."""
    nome = unicodedata.normalize("NFC", nome).strip()
    nome = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nome)
    nome = re.sub(r"\s+", "_", nome).strip("._")
    return nome[:80] or "foto"


def arquivos_saida(nome: str, p: Parametros) -> list[str]:
    n = nome_seguro(nome)
    arqs = [f"litofania_{n}.stl", f"previa_luz_{n}.png", f"info_{n}.json"]
    pf = pecas_fixas(p)
    if pf.copiar_base:
        arqs.append(ARQ_BASE)
    if pf.copiar_painel:
        arqs.append(ARQ_PAINEL)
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


def exportar(cinza: np.ndarray, recorte: Recorte, p: Parametros, pasta: str, nome: str,
             foto_origem: str = "", progresso=lambda f, msg: None, cancelado=lambda: False) -> Resultado:
    """Gera, verifica e grava. Se a verificação falhar, nada é gravado."""
    erros = p.erros()
    if erros:
        raise ErroExportacao("Medidas inválidas:\n- " + "\n- ".join(erros))
    n = nome_seguro(nome)
    progresso(0.02, "Calculando o mapa de espessura…")
    mapa: MapaEspessura = mapa_espessura(cinza, recorte, p)
    if cancelado():
        raise InterruptedError
    progresso(0.10, "Montando a malha…")
    malha = gerar_malha(mapa.T, p, cancelado)
    if cancelado():
        raise InterruptedError
    progresso(0.25, "Conferindo a malha…")
    ver = verificar(malha, p)
    if cancelado():
        raise InterruptedError
    if not ver.ok:
        raise ErroExportacao("A peça não passou na verificação e não foi gravada:\n- " + "\n- ".join(ver.problemas))

    os.makedirs(pasta, exist_ok=True)
    pf = pecas_fixas(p)
    caminho_stl = os.path.join(pasta, f"litofania_{n}.stl")
    tmp = caminho_stl + ".parcial"
    progresso(0.35, "Gravando o STL…")
    def cb(f):
        if cancelado():
            raise InterruptedError
        progresso(0.35 + 0.55 * f, "Gravando o STL…")

    try:
        gravar_stl(malha, tmp, n, cb)
        os.replace(tmp, caminho_stl)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
    arquivos = [caminho_stl]
    progresso(0.92, "Gravando a prévia e as peças fixas…")
    caminho_prev = os.path.join(pasta, f"previa_luz_{n}.png")
    gravar_png(caminho_prev, previa_luz_bgr(mapa.T, p))
    arquivos.append(caminho_prev)
    rec = pasta_recursos()
    for copiar, arq in ((pf.copiar_base, ARQ_BASE), (pf.copiar_painel, ARQ_PAINEL)):
        if copiar:
            destino = os.path.join(pasta, arq)
            shutil.copyfile(os.path.join(rec, arq), destino)
            arquivos.append(destino)

    avisos = list(mapa.avisos) + list(pf.avisos)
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
        "pecas_fixas": {"base": pf.copiar_base, "painel": pf.copiar_painel},
        "avisos": avisos,
        "simulacao_luz": f"exp(-k·(T - T_min)), k = {p.k_luz:g}/mm (estimativa, não medida)",
    }
    caminho_info = os.path.join(pasta, f"info_{n}.json")
    with open(caminho_info, "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2, ensure_ascii=False)
    arquivos.append(caminho_info)
    progresso(1.0, "Pronto.")
    return Resultado(pasta, arquivos, info, avisos)
