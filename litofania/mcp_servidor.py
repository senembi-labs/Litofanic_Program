"""Servidor MCP local (stdio) do Litofania Senembi, para o Claude Desktop.

O Claude chama as ferramentas com o caminho do arquivo no PC; o cálculo roda aqui e volta só um resumo
curto (medidas, trocas de filamento, arquivos). A imagem do cliente não sai do computador.

    LitofaniaSenembi-mcp.exe            (o Claude Desktop inicia sozinho; ver LEIAME)
"""
from __future__ import annotations

import base64
import json
import os
import sys
import traceback

from . import NOME_APP, __version__

VERSOES_PROTOCOLO = ("2025-06-18", "2025-03-26", "2024-11-05")

OPCOES = ["Destaque alto", "Destaque", "Relevo", "Mostrar a base", "Ignorar"]

FERRAMENTAS = [
    {
        "name": "placa_logo_analisar",
        "description": (
            "Abre um logo (PNG/JPG/WEBP) do PC, remove o fundo e separa em partes (linhas de texto e desenho). "
            "Devolve as partes com id, nome, opção sugerida e posição em % da imagem. Use antes de "
            "placa_logo_gerar para decidir a opção de cada parte. Não grava nada."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "caminho": {"type": "string", "description": "Caminho do logo no PC"},
                "fundo": {"type": "string", "description": "auto (padrão), alfa ou cor #rrggbb a remover"},
                "tolerancia": {"type": "number", "description": "Tolerância da cor do fundo (padrão 30)"},
                "mostrar_imagem": {"type": "boolean",
                                   "description": "Devolver uma miniatura com as partes numeradas (gasta mais tokens)"},
            },
            "required": ["caminho"],
        },
    },
    {
        "name": "placa_logo_gerar",
        "description": (
            "Gera a placa de logo (relevo em 2 ou 3 cores por altura, troca de filamento em Z 4,0 e 5,6) e o "
            "suporte a 60°, confere as malhas e grava os STL (peça única, por cor, suporte), a prévia PNG e o "
            "info JSON numa pasta. Devolve medidas, volumes, alturas de troca e arquivos. Com so_conferir=true "
            "calcula e não grava."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "caminho": {"type": "string", "description": "Caminho do logo no PC"},
                "nome": {"type": "string", "description": "Nome da peça (pasta e arquivos). Padrão: nome do arquivo"},
                "pasta": {"type": "string",
                          "description": "Onde criar a pasta da peça. Padrão: Documentos\\Placas de logo"},
                "opcoes": {"type": "object", "additionalProperties": {"type": "string", "enum": OPCOES},
                           "description": "Opção por parte: chave = id (ou nome) da parte de placa_logo_analisar"},
                "juntar": {"type": "array", "items": {"type": "array", "items": {"type": "integer"}},
                           "description": "Grupos de ids para juntar numa parte só"},
                "largura": {"type": "number", "description": "mm (padrão 240)"},
                "altura": {"type": "number", "description": "mm; 0 = automática pela proporção (padrão)"},
                "cores": {"type": "integer", "enum": [2, 3]},
                "gerar_suporte": {"type": "boolean"},
                "margem": {"type": "number"}, "margem_inferior": {"type": "number"},
                "raio_canto": {"type": "number"}, "folga": {"type": "number"},
                "texto_extra": {"type": "string", "description": "Linha de texto abaixo do logo"},
                "texto_altura": {"type": "number", "description": "Altura das letras do texto extra (mm)"},
                "texto_fonte": {"type": "string", "description": "Arquivo .ttf (padrão arialbd.ttf)"},
                "texto_opcao": {"type": "string", "enum": OPCOES},
                "fundo": {"type": "string"}, "tolerancia": {"type": "number"},
                "exportar_unica": {"type": "boolean"}, "exportar_por_cor": {"type": "boolean"},
                "so_conferir": {"type": "boolean", "description": "Só calcula e confere, sem gravar"},
                "so_placa_se_suporte_falhar": {"type": "boolean"},
                "sobrescrever": {"type": "boolean", "description": "Substituir arquivos que já existem"},
                "mostrar_imagem": {"type": "boolean", "description": "Devolver a prévia de frente (gasta tokens)"},
            },
            "required": ["caminho"],
        },
    },
    {
        "name": "litofania_gerar",
        "description": (
            "Gera a litofania de uma foto (foto inteira, recorte central na proporção), com base, refletor e "
            "tampa sob medida na luminária curva. Grava na pasta e devolve o resumo."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "caminho": {"type": "string", "description": "Caminho da foto no PC"},
                "nome": {"type": "string"},
                "pasta": {"type": "string", "description": "Padrão: Documentos\\Litofanias"},
                "formato": {"type": "string", "enum": ["curva", "plana", "cilindro", "esfera"]},
                "largura": {"type": "number"}, "altura": {"type": "number"},
                "diametro": {"type": "number", "description": "Cilindro e esfera: diâmetro externo, mm"},
                "furo_base": {"type": "number", "description": "Esfera: abertura de baixo, mm"},
                "abertura_graus": {"type": "number"},
                "base": {"type": "boolean"}, "refletor": {"type": "boolean"}, "tampa": {"type": "boolean"},
                "sobrescrever": {"type": "boolean"},
            },
            "required": ["caminho"],
        },
    },
]


class ErroFerramenta(Exception):
    pass


def _texto(s: str) -> dict:
    return {"type": "text", "text": s}


def _imagem_png(bgr, lado_max=700) -> dict:
    import cv2
    h, w = bgr.shape[:2]
    f = min(1.0, lado_max / max(h, w))
    if f < 1:
        bgr = cv2.resize(bgr, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".png", bgr)
    return {"type": "image", "data": base64.b64encode(buf.tobytes()).decode("ascii"), "mimeType": "image/png"}


def _caminho(a: dict, chave="caminho") -> str:
    c = os.path.expanduser(str(a.get(chave, "")).strip().strip('"'))
    if not c or not os.path.isfile(c):
        raise ErroFerramenta(f"Arquivo não encontrado: {c or '(vazio)'}")
    return c


# ------------------------------------------------------------ placa de logo
_cache = {}


def _analise(caminho: str, fundo: str, tol: float):
    from .nucleo import placa_logo as pl
    chave = (os.path.abspath(caminho), os.path.getmtime(caminho), fundo, tol)
    if chave not in _cache:
        _cache.clear()
        fundo_arg = None if fundo == "alfa" else fundo
        dados, img, sil, rot, partes = pl.analisar_arquivo(caminho, fundo_arg, tol)
        _cache[chave] = (img, sil, rot, partes)
    img, sil, rot, partes = _cache[chave]
    return img, sil, rot.copy(), [pl.Parte(**p.para_dict()) for p in partes]


def _miniatura_partes(img, sil, rot, partes):
    import cv2
    import numpy as np
    bgr = img[:, :, :3].copy()
    bgr[~sil] = (bgr[~sil] * 0.25).astype(np.uint8)
    cores = [(60, 200, 110), (240, 180, 40), (60, 120, 240), (200, 80, 200), (40, 200, 230), (120, 120, 255)]
    esc = max(1, round(max(img.shape[:2]) / 700))
    for k, pt in enumerate(partes):
        m = (rot == pt.id).astype(np.uint8)
        if not m.any():
            continue
        cnts, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cor = cores[k % len(cores)]
        cv2.drawContours(bgr, cnts, -1, cor, 2 * esc)
        ys, xs = np.where(m)
        cv2.putText(bgr, str(pt.id), (int(xs.min()), max(12 * esc, int(ys.min()) - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8 * esc, cor, 2 * esc)
    return bgr


def placa_logo_analisar(a: dict) -> list:
    from .nucleo import placa_logo as pl
    caminho = _caminho(a)
    fundo = a.get("fundo") or "auto"
    img, sil, rot, partes = _analise(caminho, fundo, float(a.get("tolerancia") or pl.DIST_FUNDO))
    H, W = sil.shape
    if not sil.any():
        raise ErroFerramenta("Nada sobrou depois de remover o fundo. Tente fundo='alfa' ou outra cor/tolerância.")
    removido = int(((~sil) & (img[:, :, 3] > 127)).sum())
    p = pl.ParametrosPlaca()
    ppm = pl.px_por_mm_aprox(sil, p)
    linhas = [f"Logo {os.path.basename(caminho)}: {W}×{H} px, "
              f"{'com' if pl.tem_transparencia(img) else 'sem'} transparência; "
              f"{ppm:.1f} px/mm em {p.largura:g} mm"
              + (" (pouco: <5 px/mm deixa contornos ondulados)" if ppm < 5 else "")]
    if removido and not pl.tem_transparencia(img):
        linhas.append(f"Fundo removido pela cor das bordas: {100 * removido / (H * W):.0f}% da imagem.")
    linhas.append("Partes (id | nome | opção sugerida | caixa x0,y0,x1,y1 em % | área %):")
    for d in pl.descrever_partes(rot, partes, sil):
        cx = ",".join(f"{float(v):g}" for v in d["caixa_pct"])
        linhas.append(f"{d['id']} | {d['nome']} | {d['opcao']} | {cx} | {float(d['area_pct']):g}")
    linhas.append("Opções: " + ", ".join(OPCOES) + ". Mande em placa_logo_gerar só as que mudam.")
    out = [_texto("\n".join(linhas))]
    if a.get("mostrar_imagem"):
        out.append(_imagem_png(_miniatura_partes(img, sil, rot, partes)))
    return out


def placa_logo_gerar(a: dict) -> list:
    from .nucleo import placa_logo as pl
    caminho = _caminho(a)
    fundo = a.get("fundo") or "auto"
    tol = float(a.get("tolerancia") or pl.DIST_FUNDO)
    img, sil, rot, partes = _analise(caminho, fundo, tol)
    for grupo in a.get("juntar") or []:
        partes = pl.juntar(rot, partes, [int(i) for i in grupo])
    por_id = {str(p.id): p for p in partes}
    por_nome = {p.nome.lower(): p for p in partes}
    for chave, opcao in (a.get("opcoes") or {}).items():
        pt = por_id.get(str(chave)) or por_nome.get(str(chave).lower())
        if pt is None:
            raise ErroFerramenta(f"Parte '{chave}' não existe. Ids: {', '.join(por_id)}")
        if opcao not in pl.OPCOES_TELA:
            raise ErroFerramenta(f"Opção '{opcao}' inválida. Use: {', '.join(OPCOES)}")
        pt.nivel = pl.OPCOES_TELA[opcao]
    p = pl.ParametrosPlaca(fundo=fundo, tolerancia_fundo=tol)
    for k in ("largura", "altura", "margem", "margem_inferior", "raio_canto", "folga", "texto_altura"):
        if a.get(k) is not None:
            setattr(p, k, float(a[k]))
    for k in ("cores",):
        if a.get(k) is not None:
            p.cores = int(a[k])
    for k in ("gerar_suporte", "exportar_unica", "exportar_por_cor"):
        if a.get(k) is not None:
            setattr(p, k, bool(a[k]))
    if a.get("texto_extra"):
        p.texto_extra = str(a["texto_extra"])
        p.texto_fonte = a.get("texto_fonte") or "arialbd.ttf"
        h = int(round(p.texto_altura * pl.px_por_mm_aprox(sil & (rot > 0), p)))
        m = pl.mascara_texto_pillow(p.texto_extra, p.texto_fonte, max(6, h))
        img, rot, sil = pl.anexar_texto(img, rot, sil, m)
        partes.append(pl.Parte(pl.ID_TEXTO_EXTRA, "Texto extra",
                                pl.OPCOES_TELA.get(a.get("texto_opcao") or "Relevo", "low")))
    try:
        res = pl.calcular(img, sil, rot, partes, p)
    except pl.ErroPlaca as exc:
        raise ErroFerramenta(str(exc)) from exc
    linhas = [pl.resumo_texto(res).replace(".", ",")]
    linhas += [f"PROBLEMA: {x}" for x in res.problemas + res.problemas_suporte]
    linhas += [f"Aviso: {x}" for x in res.avisos]
    if not a.get("so_conferir") and res.ok:
        nome = a.get("nome") or os.path.splitext(os.path.basename(caminho))[0]
        base = os.path.expanduser(a.get("pasta") or pl.pasta_padrao())
        pasta = os.path.join(base, pl.nome_seguro_pasta(nome))
        com_sup = res.suporte is not None and not res.problemas_suporte
        existentes = [f for f in pl.arquivos_placa(nome, p, com_sup) if os.path.exists(os.path.join(pasta, f))]
        if existentes and not a.get("sobrescrever"):
            raise ErroFerramenta(f"Já existem arquivos em {pasta}: {', '.join(existentes)}. "
                                 "Use sobrescrever=true ou outro nome.")
        try:
            r = pl.exportar_placa(res, pasta, nome, p, so_placa=bool(a.get("so_placa_se_suporte_falhar")),
                                  origem=caminho)
        except pl.ErroPlaca as exc:
            raise ErroFerramenta(str(exc)) from exc
        linhas.append(f"Gravado em {pasta}: " + ", ".join(r.arquivos))
    elif a.get("so_conferir"):
        linhas.append("Só conferido, nada gravado.")
    else:
        linhas.append("Nada gravado por causa dos problemas acima.")
    out = [_texto("\n".join(linhas))]
    if a.get("mostrar_imagem"):
        out.append(_imagem_png(pl.previa_frente(res.contornos, p, 4)))
    return out


# ------------------------------------------------------------ litofania
def litofania_gerar(a: dict) -> list:
    from .nucleo.exportar import ErroExportacao, exportar, nome_seguro
    from .nucleo.imagem import abrir_arquivo, recorte_maximo
    from .nucleo.parametros import Parametros
    caminho = _caminho(a)
    p = Parametros()
    for k in ("formato", "largura", "altura", "abertura_graus", "diametro", "furo_base"):
        if a.get(k) is not None:
            setattr(p, k, a[k] if k == "formato" else float(a[k]))
    for k, campo in (("base", "sup_base"), ("refletor", "sup_refletor"), ("tampa", "sup_tampa")):
        if a.get(k) is not None:
            setattr(p, campo, bool(a[k]))
    if p.erros():
        raise ErroFerramenta(" ".join(p.erros()))
    _, cinza, _ = abrir_arquivo(caminho)
    r = recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao)
    nome = a.get("nome") or os.path.splitext(os.path.basename(caminho))[0]
    base = os.path.expanduser(a.get("pasta") or os.path.join(os.path.expanduser("~"), "Documents", "Litofanias"))
    pasta = os.path.join(base, nome_seguro(nome))
    from .nucleo.exportar import arquivos_saida
    existentes = [f for f in arquivos_saida(nome, p) if os.path.exists(os.path.join(pasta, f))]
    if existentes and not a.get("sobrescrever"):
        raise ErroFerramenta(f"Já existem arquivos em {pasta}: {', '.join(existentes)}. Use sobrescrever=true.")
    try:
        res = exportar(cinza, r, p, pasta, nome, caminho)
    except ErroExportacao as exc:
        raise ErroFerramenta(str(exc)) from exc
    v = res.info["verificacao"]
    linhas = [f"Litofania {' × '.join(f'{x:.2f}' for x in v['dimensoes_mm'])} mm, {v['volume_cm3']:.2f} cm³, "
              f"malha fechada: {'sim' if v['aprovada'] else 'NÃO'}"]
    if res.suporte_gravado:
        linhas.append(f"Base/refletor/tampa gravados; altura montada {res.info['suporte']['altura_montada_mm']:.1f} mm")
    linhas += [f"Aviso: {x}" for x in res.avisos]
    linhas.append(f"Gravado em {pasta}: " + ", ".join(os.path.basename(x) for x in res.arquivos))
    return [_texto("\n".join(linhas))]


ACOES = {"placa_logo_analisar": placa_logo_analisar, "placa_logo_gerar": placa_logo_gerar,
         "litofania_gerar": litofania_gerar}


# ------------------------------------------------------------ JSON-RPC
def responder(msg: dict) -> dict | None:
    mid = msg.get("id")
    metodo = msg.get("method", "")
    if mid is None:            # notificação (initialized, cancelled…)
        return None
    try:
        if metodo == "initialize":
            pedida = (msg.get("params") or {}).get("protocolVersion")
            versao = pedida if pedida in VERSOES_PROTOCOLO else VERSOES_PROTOCOLO[0]
            res = {"protocolVersion": versao, "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "litofania-senembi", "title": NOME_APP, "version": __version__},
                   "instructions": ("Ferramentas locais do Litofania Senembi. Os arquivos ficam no PC: passe o "
                                    "caminho. Para placa de logo, chame placa_logo_analisar, decida as opções das "
                                    "partes (maior texto em Destaque alto, resto em Relevo) e chame "
                                    "placa_logo_gerar. As respostas já são curtas; não peça imagem sem precisar.")}
        elif metodo == "ping":
            res = {}
        elif metodo == "tools/list":
            res = {"tools": FERRAMENTAS}
        elif metodo == "tools/call":
            params = msg.get("params") or {}
            nome = params.get("name")
            if nome not in ACOES:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Ferramenta {nome}?"}}
            try:
                res = {"content": ACOES[nome](params.get("arguments") or {}), "isError": False}
            except ErroFerramenta as exc:
                res = {"content": [_texto(str(exc))], "isError": True}
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc(file=sys.stderr)
                res = {"content": [_texto(f"Erro inesperado: {exc!r}")], "isError": True}
        elif metodo in ("resources/list", "prompts/list"):
            res = {metodo.split("/")[0]: []}
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Método {metodo}?"}}
        return {"jsonrpc": "2.0", "id": mid, "result": res}
    except Exception as exc:  # noqa: BLE001
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": repr(exc)}}


def main():
    entrada = sys.stdin.buffer
    saida = sys.stdout.buffer
    for linha in entrada:
        linha = linha.strip()
        if not linha:
            continue
        try:
            msg = json.loads(linha.decode("utf-8"))
        except ValueError:
            r = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON inválido"}}
        else:
            if isinstance(msg, list):
                r = [x for x in (responder(m) for m in msg) if x is not None] or None
            else:
                r = responder(msg)
        if r is not None:
            saida.write(json.dumps(r, ensure_ascii=False).encode("utf-8") + b"\n")
            saida.flush()


if __name__ == "__main__":
    main()
