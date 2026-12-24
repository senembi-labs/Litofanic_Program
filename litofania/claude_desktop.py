"""Liga o servidor MCP do programa ao Claude Desktop (edita claude_desktop_config.json, com cópia de segurança)."""
from __future__ import annotations

import glob
import json
import os
import shutil
import sys

NOME_SERVIDOR = "litofania-senembi"


def comando_mcp() -> dict:
    if getattr(sys, "frozen", False):
        exe = os.path.join(os.path.dirname(sys.executable), "LitofaniaSenembi-mcp.exe")
        return {"command": exe, "args": []}
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return {"command": sys.executable, "args": [os.path.join(raiz, "mcp_iniciar.py")]}


def caminhos_config() -> list[str]:
    """Onde o Claude Desktop guarda a configuração (instalação normal e a da Microsoft Store)."""
    out = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        out.append(os.path.join(appdata, "Claude", "claude_desktop_config.json"))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        out += glob.glob(os.path.join(local, "Packages", "*Claude*", "LocalCache", "Roaming", "Claude",
                                      "claude_desktop_config.json"))
    if sys.platform == "darwin":
        out.append(os.path.expanduser("~/Library/Application Support/Claude/claude_desktop_config.json"))
    return out


def caminho_config() -> str | None:
    cands = caminhos_config()
    for c in cands:
        if os.path.isdir(os.path.dirname(c)):
            return c
    return cands[0] if cands else None


def trecho_json() -> str:
    return json.dumps({"mcpServers": {NOME_SERVIDOR: comando_mcp()}}, indent=2, ensure_ascii=False)


def esta_configurado(caminho: str | None = None) -> bool:
    caminho = caminho or caminho_config()
    try:
        with open(caminho, encoding="utf-8") as f:
            atual = json.load(f).get("mcpServers", {}).get(NOME_SERVIDOR)
        return atual == comando_mcp()
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def adicionar(caminho: str | None = None) -> str:
    """Acrescenta (ou atualiza) só a entrada deste programa; o resto do arquivo fica igual."""
    caminho = caminho or caminho_config()
    if not caminho:
        raise OSError("Não achei a pasta de configuração do Claude Desktop.")
    dados = {}
    if os.path.exists(caminho):
        with open(caminho, encoding="utf-8") as f:
            texto = f.read()
        if texto.strip():
            dados = json.loads(texto)          # JSON inválido: erro, não mexe no arquivo
        shutil.copy2(caminho, caminho + ".bak")
    if not isinstance(dados, dict):
        raise ValueError("O arquivo de configuração do Claude Desktop não é um objeto JSON.")
    dados.setdefault("mcpServers", {})[NOME_SERVIDOR] = comando_mcp()
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    tmp = caminho + ".parcial"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, indent=2, ensure_ascii=False)
    os.replace(tmp, caminho)
    return caminho
