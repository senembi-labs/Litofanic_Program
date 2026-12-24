"""Servidor MCP local e configuração do Claude Desktop."""
import json
import os

import pytest

from litofania import claude_desktop as cd
from litofania import mcp_servidor as mcp

LOGO = os.path.join(os.path.dirname(__file__), "dados", "logo", "seu_logo_arte.png")


def chamar(nome, args, i=1):
    r = mcp.responder({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": nome, "arguments": args}})
    return r["result"]


def test_inicializacao_e_lista():
    r = mcp.responder({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-03-26", "capabilities": {}}})
    assert r["result"]["protocolVersion"] == "2025-03-26"
    assert mcp.responder({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    nomes = {t["name"] for t in mcp.responder({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]}
    assert nomes == {"placa_logo_analisar", "placa_logo_gerar", "litofania_gerar"}
    assert "error" in mcp.responder({"jsonrpc": "2.0", "id": 3, "method": "xyz"})


def test_analisar_e_gerar_com_resposta_curta(tmp_path):
    r = chamar("placa_logo_analisar", {"caminho": LOGO})
    assert not r["isError"] and len(r["content"]) == 1
    texto = r["content"][0]["text"]
    assert "Destaque alto" in texto and len(texto) < 800
    r = chamar("placa_logo_gerar", {"caminho": LOGO, "pasta": str(tmp_path / "São"), "nome": "Seu Logo",
                                    "margem_inferior": 9.7, "opcoes": {"1": "Relevo"}})
    assert not r["isError"], r
    texto = r["content"][0]["text"]
    assert "Z 4,0 e 5,6" in texto and "85,17" in texto and len(texto) < 1200
    assert (tmp_path / "São" / "Seu_Logo" / "placa_Seu_Logo.stl").exists()
    # de novo sem sobrescrever: recusa
    r = chamar("placa_logo_gerar", {"caminho": LOGO, "pasta": str(tmp_path / "São"), "nome": "Seu Logo"})
    assert r["isError"] and "sobrescrever" in r["content"][0]["text"]


def test_so_conferir_nao_grava_e_imagem_opcional(tmp_path):
    r = chamar("placa_logo_gerar", {"caminho": LOGO, "pasta": str(tmp_path), "so_conferir": True, "cores": 2,
                                    "mostrar_imagem": True})
    assert not r["isError"]
    assert "Z 4,0 mm" in r["content"][0]["text"]
    assert r["content"][1]["type"] == "image"
    assert not list(tmp_path.iterdir())


def test_erros_viram_resposta(tmp_path):
    r = chamar("placa_logo_gerar", {"caminho": str(tmp_path / "nao_existe.png")})
    assert r["isError"] and "não encontrado" in r["content"][0]["text"]
    r = chamar("placa_logo_gerar", {"caminho": LOGO, "so_conferir": True, "margem_inferior": 8})
    assert r["isError"] and "margem inferior" in r["content"][0]["text"]
    r = chamar("placa_logo_gerar", {"caminho": LOGO, "so_conferir": True, "opcoes": {"99": "Relevo"}})
    assert r["isError"]


def test_config_do_claude_desktop_preserva_o_resto(tmp_path):
    arq = tmp_path / "Claude" / "claude_desktop_config.json"
    arq.parent.mkdir()
    arq.write_text(json.dumps({"mcpServers": {"outro": {"command": "x"}}, "tema": "escuro"}), encoding="utf-8")
    assert not cd.esta_configurado(str(arq))
    cd.adicionar(str(arq))
    d = json.loads(arq.read_text(encoding="utf-8"))
    assert d["tema"] == "escuro" and d["mcpServers"]["outro"] == {"command": "x"}
    assert d["mcpServers"][cd.NOME_SERVIDOR] == cd.comando_mcp()
    assert (tmp_path / "Claude" / "claude_desktop_config.json.bak").exists()
    assert cd.esta_configurado(str(arq))


def test_config_invalida_nao_e_tocada(tmp_path):
    arq = tmp_path / "claude_desktop_config.json"
    arq.write_text("{ quebrado", encoding="utf-8")
    with pytest.raises(ValueError):
        cd.adicionar(str(arq))
    assert arq.read_text(encoding="utf-8") == "{ quebrado"
