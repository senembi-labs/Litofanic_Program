"""Atualização automática pelas releases do GitHub (mesmo modelo do Pizza 3D).

Ao abrir, o programa consulta a última release pública de REPO. Se a versão for mais nova,
pergunta se quer atualizar, baixa o instalador (…-instalador.exe), confere o tamanho, roda o
instalador em modo silencioso e fecha; o instalador reabre o programa no fim.

Só uma consulta de leitura sai do computador (nenhuma foto, nenhum dado do usuário).
Sem internet, a consulta falha em silêncio e o programa segue normal.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from dataclasses import dataclass

from . import __version__

REPO = "senembi-labs/Litofanic_Program"
URL_ULTIMA = f"https://api.github.com/repos/{REPO}/releases/latest"
AGENTE = f"LitofaniaSenembi/{__version__}"


@dataclass
class NovaVersao:
    versao: str
    url: str
    tamanho: int
    notas: str
    pagina: str


def versao_tupla(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v.split("-")[0].split("+")[0])
    return tuple(int(n) for n in nums[:3]) + (0,) * (3 - min(3, len(nums)))


def eh_mais_nova(remota: str, atual: str = __version__) -> bool:
    return versao_tupla(remota) > versao_tupla(atual)


def interpretar_release(dados: dict, atual: str = __version__) -> NovaVersao | None:
    """Release do GitHub -> NovaVersao, se houver instalador e a versão for mais nova."""
    if dados.get("draft") or dados.get("prerelease"):
        return None
    tag = str(dados.get("tag_name", ""))
    if not tag or not eh_mais_nova(tag, atual):
        return None
    for a in dados.get("assets", []):
        nome = str(a.get("name", ""))
        if nome.lower().endswith("-instalador.exe"):
            return NovaVersao(tag.lstrip("vV"), a["browser_download_url"], int(a.get("size", 0)),
                              str(dados.get("body") or "").strip(), str(dados.get("html_url", "")))
    return None


def verificar(timeout: float = 6.0) -> NovaVersao | None:
    req = urllib.request.Request(URL_ULTIMA, headers={"User-Agent": AGENTE,
                                                      "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return interpretar_release(json.loads(r.read().decode("utf-8")))


def baixar(nova: NovaVersao, progresso=lambda f: None, cancelado=lambda: False) -> str:
    """Baixa o instalador para uma pasta temporária e devolve o caminho."""
    pasta = tempfile.mkdtemp(prefix="litofania-atualizacao-")
    destino = os.path.join(pasta, f"LitofaniaSenembi-{nova.versao}-instalador.exe")
    req = urllib.request.Request(nova.url, headers={"User-Agent": AGENTE})
    lido = 0
    with urllib.request.urlopen(req, timeout=30) as r, open(destino, "wb") as f:
        total = int(r.headers.get("Content-Length") or nova.tamanho or 0)
        while True:
            if cancelado():
                raise InterruptedError
            bloco = r.read(256 * 1024)
            if not bloco:
                break
            f.write(bloco)
            lido += len(bloco)
            if total:
                progresso(lido / total)
    if nova.tamanho and lido != nova.tamanho:
        os.remove(destino)
        raise IOError(f"Download incompleto ({lido} de {nova.tamanho} bytes).")
    return destino


def pode_instalar_sozinho() -> bool:
    """Só o programa instalado (executável do PyInstaller no Windows) se substitui."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def rodar_instalador(caminho: str) -> None:
    """Roda o instalador do Inno Setup em modo silencioso; ele fecha e reabre o programa."""
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen([caminho, "/SILENT", "/SP-", "/NOCANCEL", "/CLOSEAPPLICATIONS", "/NORESTART"],
                     close_fds=True, creationflags=flags)
