"""Ponto de entrada.

    LitofaniaSenembi.exe [foto_ou_projeto]          abre a janela
    LitofaniaSenembi.exe --exportar FOTO PASTA      gera sem janela (medidas padrão, foto inteira),
                                                    usado para conferir o instalador
"""
import json
import os
import sys


def exportar_sem_janela(foto: str, pasta: str) -> int:
    from .nucleo.exportar import exportar
    from .nucleo.imagem import abrir_arquivo, recorte_maximo
    from .nucleo.parametros import Parametros

    p = Parametros()
    _, cinza, _ = abrir_arquivo(foto)
    r = recorte_maximo(cinza.shape[1], cinza.shape[0], p.proporcao)
    nome = os.path.splitext(os.path.basename(foto))[0]
    res = exportar(cinza, r, p, pasta, nome, foto)
    if sys.stdout:
        print(json.dumps(res.info["verificacao"], indent=2, ensure_ascii=False))
    return 0 if res.info["verificacao"]["aprovada"] else 1


def main():
    if len(sys.argv) >= 4 and sys.argv[1] == "--exportar":
        sys.exit(exportar_sem_janela(sys.argv[2], sys.argv[3]))

    from PySide6.QtWidgets import QApplication

    from . import NOME_APP
    from .ui.janela import JanelaPrincipal

    app = QApplication(sys.argv)
    app.setApplicationName(NOME_APP)
    app.setOrganizationName("Senembi")
    app.setStyle("Fusion")
    from PySide6.QtGui import QIcon
    icone = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recursos", "icone.png")
    if os.path.exists(icone):
        app.setWindowIcon(QIcon(icone))
    j = JanelaPrincipal()
    j.show()
    if len(sys.argv) > 1:
        j.abrir_arquivo(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
