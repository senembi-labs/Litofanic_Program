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
from .parametros import CURVA, ESFERA, NOMES_FORMATO, Parametros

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


def _gravar_atomico(malha, caminho, nome, cb, adiar: list | None = None):
    """Grava em .parcial e troca pelo nome final. Com `adiar`, só grava o .parcial e guarda o par
    (parcial, final) na lista, para trocar tudo de uma vez no fim (exportação tudo ou nada)."""
    tmp = caminho + ".parcial"
    try:
        gravar_stl(malha, tmp, nome, cb)
        if adiar is None:
            os.replace(tmp, caminho)
        else:
            adiar.append((tmp, caminho))
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def _descartar(pendentes: list):
    for tmp, _ in pendentes:
        try:
            os.remove(tmp)
        except OSError:
            pass


def exportar(cinza: np.ndarray, recorte: Recorte, p: Parametros, pasta: str, nome: str,
             foto_origem: str = "", progresso=lambda f, msg: None, cancelado=lambda: False,
             modelo_de_negocio: str = "") -> Resultado:
    """Gera, verifica e grava. Litofania reprovada: nada é gravado.
    Suporte reprovado ou impossível: a litofania é gravada e o suporte não, com o motivo.
    Com `modelo_de_negocio` (botão "Gerar modelo de negócio"): tudo ou nada. Se qualquer peça falhar,
    nenhum arquivo é gravado."""
    tudo_ou_nada = bool(modelo_de_negocio)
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
    if tudo_ou_nada:
        faltam = [x for x in ("base", "refletor", "tampa") if x not in marcadas]
        if faltam:
            problemas_sup.append("O modelo de negócio exige base, refletor e tampa (faltou: "
                                 + ", ".join(faltam) + ").")
        if problemas_sup:
            raise ErroExportacao("Nenhum arquivo foi gravado: o modelo de negócio só sai com as 4 peças "
                                 "aprovadas.\n- " + "\n- ".join(problemas_sup))

    os.makedirs(pasta, exist_ok=True)
    caminho_stl = os.path.join(pasta, f"litofania_{n}.stl")
    progresso(0.35, "Gravando a litofania…")

    def cb_lito(f):
        checar()
        progresso(0.35 + 0.45 * f, "Gravando a litofania…")
    pendentes: list | None = [] if tudo_ou_nada else None
    try:
        _gravar_atomico(malha, caminho_stl, n, cb_lito, pendentes)
        arquivos = [caminho_stl]

        gravou_sup = False
        if pecas is not None and not problemas_sup:
            for i, nome_peca in enumerate(marcadas):
                checar()
                progresso(0.82 + 0.03 * i, f"Gravando {nome_peca}…")
                caminho = os.path.join(pasta, f"{nome_peca}_{n}.stl")
                _gravar_atomico(sup.malha_de(getattr(pecas, nome_peca)), caminho, f"{nome_peca} {n}", None,
                                pendentes)
                arquivos.append(caminho)
            gravou_sup = True
    except BaseException:
        if pendentes:
            _descartar(pendentes)
        raise

    progresso(0.92, "Gravando a prévia…")
    caminho_prev = os.path.join(pasta, f"previa_luz_{n}.png")
    try:
        if pendentes is None:
            gravar_png(caminho_prev, previa_luz_bgr(mapa.T, p))
        else:
            gravar_png(caminho_prev + ".parcial.png", previa_luz_bgr(mapa.T, p))
            pendentes.append((caminho_prev + ".parcial.png", caminho_prev))
    except BaseException:
        if pendentes:
            _descartar(pendentes)
        raise
    arquivos.append(caminho_prev)

    avisos = list(mapa.avisos) + p.avisos_formato()
    if problemas_sup:
        avisos.append("O suporte NÃO foi gravado:\n  - " + "\n  - ".join(problemas_sup))
    if ver_sup is not None:
        avisos += ver_sup.avisos

    info = {
        "programa": f"Litofania Senembi {__version__}",
        "gerado_em": _dt.datetime.now().isoformat(timespec="seconds"),
        "foto": os.path.basename(foto_origem) if foto_origem else "",
        "formato": NOMES_FORMATO.get(p.formato, p.formato),
        "parametros": p.para_dict(),
        "medidas": {
            "dimensoes_mm": [round(v, 2) for v in ver.dimensoes_mm],
            "volume_cm3": round(ver.volume_mm3 / 1000, 2),
            "area_util_mm": [round(v, 2) for v in p.area_util],
            "triangulos": int(len(malha.F)),
            "tamanho_stl_bytes": 84 + 50 * int(len(malha.F)),
            **({"raio_externo_mm": round(p.raio_externo, 2), "raio_interno_mm": round(p.raio_interno, 2)}
               if p.formato == CURVA or p.fechado else {}),
            **({"altura_mm": round(p.altura_esfera, 2), "abertura_de_baixo_mm": round(p.furo_base, 2)}
               if p.formato == ESFERA else {}),
        },
        "recorte_px": {k: round(v, 2) for k, v in recorte.para_dict().items()},
        "foto_px": [int(cinza.shape[1]), int(cinza.shape[0])],
        "percentis_1_99": [round(v, 2) for v in mapa.percentis],
        "verificacao": ver.para_dict(),
        "avisos": avisos,
        "simulacao_luz": f"exp(-k·(T - T_min)), k = {p.k_luz:g}/mm (estimativa, não medida)",
    }
    if modelo_de_negocio:
        info["modelo_de_negocio"] = modelo_de_negocio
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
            "interruptor_x_mm": sup.posicao_interruptor(p) if p.sup_interruptor else None,
            "verificacao": ver_sup.para_dict() if ver_sup else None,
            "problemas": problemas_sup,
            "posicao_de_impressao": "base em pé; refletor deitado; tampa com a janela na mesa "
                                    "(para montar, girar a tampa 180° em torno de Y)",
        }
    caminho_info = os.path.join(pasta, f"info_{n}.json")
    try:
        destino = caminho_info if pendentes is None else caminho_info + ".parcial"
        with open(destino, "w", encoding="utf-8") as f:
            json.dump(info, f, indent=2, ensure_ascii=False)
        if pendentes is not None:
            pendentes.append((destino, caminho_info))
            checar()
            for tmp, final in pendentes:      # tudo aprovado e gravado: troca todos os nomes de uma vez
                os.replace(tmp, final)
            pendentes.clear()
    except BaseException:
        if pendentes:
            _descartar(pendentes)
        raise
    arquivos.append(caminho_info)
    progresso(1.0, "Pronto.")
    return Resultado(pasta, arquivos, info, avisos, gravou_sup, problemas_sup)
