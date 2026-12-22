"""Projeto salvo (.litofania): um ZIP com projeto.json e a foto original embutida.

A foto vai junto para que o projeto reabra igual mesmo se a foto original for movida ou apagada.
"""
from __future__ import annotations

import json
import os
import zipfile
from dataclasses import dataclass

from .. import __version__
from .imagem import Recorte
from .parametros import Parametros

EXTENSAO = ".litofania"
VERSAO_FORMATO = 1


@dataclass
class Projeto:
    foto_bytes: bytes
    foto_nome: str
    recorte: Recorte
    parametros: Parametros
    nome_saida: str = ""


def salvar(caminho: str, proj: Projeto) -> None:
    dados = {
        "formato_arquivo": VERSAO_FORMATO,
        "programa": f"Litofania Senembi {__version__}",
        "foto_nome": proj.foto_nome,
        "nome_saida": proj.nome_saida,
        "recorte": proj.recorte.para_dict(),
        "parametros": proj.parametros.para_dict(),
    }
    ext = os.path.splitext(proj.foto_nome)[1].lower() or ".img"
    tmp = caminho + ".parcial"
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("projeto.json", json.dumps(dados, indent=2, ensure_ascii=False))
        z.writestr("foto" + ext, proj.foto_bytes)
    os.replace(tmp, caminho)


def abrir(caminho: str) -> Projeto:
    with zipfile.ZipFile(caminho) as z:
        dados = json.loads(z.read("projeto.json").decode("utf-8"))
        nome_foto = next(n for n in z.namelist() if n.startswith("foto"))
        foto = z.read(nome_foto)
    if int(dados.get("formato_arquivo", 1)) > VERSAO_FORMATO:
        raise ValueError("Este projeto foi salvo por uma versão mais nova do programa.")
    return Projeto(foto, dados.get("foto_nome", nome_foto), Recorte.de_dict(dados["recorte"]),
                   Parametros.de_dict(dados["parametros"]), dados.get("nome_saida", ""))
