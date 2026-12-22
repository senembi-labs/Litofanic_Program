from litofania import atualizador as at


def _rel(tag, nomes=("LitofaniaSenembi-9.9.9-instalador.exe",), **extra):
    return {"tag_name": tag, "html_url": "https://x", "body": "notas",
            "assets": [{"name": n, "browser_download_url": "https://x/" + n, "size": 123} for n in nomes], **extra}


def test_comparacao_de_versao():
    assert at.eh_mais_nova("v0.1.2", "0.1.1")
    assert at.eh_mais_nova("v0.10.0", "0.9.9")
    assert at.eh_mais_nova("1.0", "0.9.9")
    assert not at.eh_mais_nova("v0.1.1", "0.1.1")
    assert not at.eh_mais_nova("v0.1.0", "0.1.1")


def test_release_mais_nova_com_instalador():
    n = at.interpretar_release(_rel("v0.2.0"), "0.1.1")
    assert n and n.versao == "0.2.0" and n.url.endswith("-instalador.exe") and n.tamanho == 123


def test_ignora_release_velha_sem_instalador_ou_rascunho():
    assert at.interpretar_release(_rel("v0.1.1"), "0.1.1") is None
    assert at.interpretar_release(_rel("v0.2.0", nomes=("codigo.zip",)), "0.1.1") is None
    assert at.interpretar_release(_rel("v0.2.0", prerelease=True), "0.1.1") is None
    assert at.interpretar_release(_rel("v0.2.0", draft=True), "0.1.1") is None
