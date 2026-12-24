"""Aba "Placa de logo": logo em relevo de 2 ou 3 cores por altura, com suporte a 60°."""
from __future__ import annotations

import os
import threading

import numpy as np
from PySide6.QtCore import QObject, QPointF, QRectF, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFontComboBox, QFormLayout, QGroupBox, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QProgressDialog, QPushButton, QScrollArea, QSplitter, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

from .. import NOME_APP
from ..nucleo import placa_logo as pl
from ..nucleo.exportar import nome_seguro
from ..nucleo.suporte import malha_de
from .widgets import ImagemWidget, Vista3D, qimage_bgr

EXT_PROJETO = ".placalogo"
FORMATOS_LOGO = "Imagens (*.png *.jpg *.jpeg *.webp *.bmp)"
COR_NIVEL = {"top": None, "mid": None, "low": None, "base": QColor(230, 70, 70), "ignorar": QColor(120, 120, 120)}


def _spin(minimo, maximo, passo, casas, sufixo):
    s = QDoubleSpinBox()
    s.setRange(minimo, maximo)
    s.setSingleStep(passo)
    s.setDecimals(casas)
    s.setSuffix(sufixo)
    s.setKeyboardTracking(False)
    return s


def mascara_texto_qt(texto: str, familia: str, negrito: bool, h_px: int) -> np.ndarray:
    def desenhar(t, tam):
        f = QFont(familia)
        f.setPixelSize(max(4, int(tam)))
        f.setBold(negrito)
        fm = QFontMetrics(f)
        w, h = fm.horizontalAdvance(t) + 8, fm.height() + 8
        img = QImage(max(1, w), max(1, h), QImage.Format.Format_Grayscale8)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255))
        p.drawText(4, 4 + fm.ascent(), t)
        p.end()
        a = np.frombuffer(img.constBits(), np.uint8).reshape(h, img.bytesPerLine())[:, :w]
        return a > 127
    return pl.mascara_com_altura(desenhar, texto, h_px)


def subdividir(malha, lado_max: float, max_iter: int = 7):
    """Divide em 4 os triângulos com aresta maior que lado_max (a vista 3D ordena por triângulo e erra
    com triângulos enormes, como o topo da placa)."""
    from ..nucleo.malha import Malha
    V, F = malha.V, malha.F
    for _ in range(max_iter):
        a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
        lado = np.maximum.reduce([np.linalg.norm(a - b, axis=1), np.linalg.norm(b - c, axis=1),
                                  np.linalg.norm(c - a, axis=1)])
        grande = lado > lado_max
        if not grande.any():
            break
        G = F[grande]
        n0 = len(V)
        k = len(G)
        mab = (V[G[:, 0]] + V[G[:, 1]]) / 2
        mbc = (V[G[:, 1]] + V[G[:, 2]]) / 2
        mca = (V[G[:, 2]] + V[G[:, 0]]) / 2
        V = np.vstack([V, mab, mbc, mca])
        iab, ibc, ica = np.arange(n0, n0 + k), np.arange(n0 + k, n0 + 2 * k), np.arange(n0 + 2 * k, n0 + 3 * k)
        novos = np.vstack([np.column_stack([G[:, 0], iab, ica]), np.column_stack([iab, G[:, 1], ibc]),
                           np.column_stack([ica, ibc, G[:, 2]]), np.column_stack([iab, ibc, ica])])
        F = np.vstack([F[~grande], novos])
        if len(F) > 400000:
            break
    return Malha(V, F)


# ------------------------------------------------------------ imagem com as partes
class PartesWidget(QWidget):
    """Logo com as partes coloridas pelo nível. Clique seleciona (Ctrl soma), roda dá zoom no cursor,
    arrastar com o botão direito/do meio move. Modos: dividir com retângulo e escolher a cor do fundo."""
    retanguloDividir = Signal(QRectF)        # em px da imagem
    corEscolhida = Signal(int, int, int)
    arquivoSolto = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.img_q: QImage | None = None
        self.sobre_q: QImage | None = None
        self.tam = (1, 1)
        self.zoom, self.centro = 1.0, QPointF(0, 0)
        self.modo = "selecionar"            # selecionar | dividir | cor
        self._arrasto = None
        self._ret = None

    def definir(self, img_q: QImage | None, sobre_q: QImage | None, manter_vista: bool = True):
        novo = img_q is not None and (img_q.width(), img_q.height()) != self.tam
        self.img_q, self.sobre_q = img_q, sobre_q
        if img_q is not None:
            self.tam = (img_q.width(), img_q.height())
            if novo or not manter_vista:
                self.zoom, self.centro = 1.0, QPointF(self.tam[0] / 2, self.tam[1] / 2)
        self.update()

    def _escala(self):
        w, h = self.tam
        return min((self.width() - 16) / w, (self.height() - 16) / h) * self.zoom

    def _para_img(self, pos: QPointF) -> QPointF:
        e = self._escala()
        return QPointF((pos.x() - self.width() / 2) / e + self.centro.x(),
                       (pos.y() - self.height() / 2) / e + self.centro.y())

    def _para_tela(self, x, y) -> QPointF:
        e = self._escala()
        return QPointF((x - self.centro.x()) * e + self.width() / 2, (y - self.centro.y()) * e + self.height() / 2)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0e0e0d"))
        if self.img_q is None:
            p.setPen(QColor("#9a9a92"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       "Abra o logo do cliente (PNG, JPG ou WEBP)\nou arraste o arquivo para cá.")
            return
        a = self._para_tela(0, 0)
        b = self._para_tela(*self.tam)
        alvo = QRectF(a, b)
        # xadrez = fundo removido
        p.save()
        p.setClipRect(alvo)
        t = 12
        for yy in range(int(alvo.top()), int(alvo.bottom()) + t, t):
            for xx in range(int(alvo.left()), int(alvo.right()) + t, t):
                p.fillRect(xx, yy, t, t, QColor("#3a3a3a") if ((xx // t + yy // t) % 2) else QColor("#2b2b2b"))
        p.restore()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self._escala() < 1)
        p.drawImage(alvo, self.img_q)
        if self.sobre_q is not None:
            p.drawImage(alvo, self.sobre_q)
        if self._ret is not None:
            p.setPen(QPen(QColor(166, 216, 60), 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(self._para_tela(self._ret[0].x(), self._ret[0].y()),
                              self._para_tela(self._ret[1].x(), self._ret[1].y())).normalized())
        dica = {"selecionar": "Clique numa parte para selecionar (Ctrl soma). Roda = zoom, botão direito = mover.",
                "dividir": "Desenhe um retângulo sobre o pedaço que vai virar uma parte nova.",
                "cor": "Clique na cor do fundo que deve ser removida."}[self.modo]
        p.setPen(QColor("#c8c8bf"))
        p.drawText(QRectF(8, self.height() - 22, self.width() - 16, 20), Qt.AlignmentFlag.AlignLeft, dica)

    def mousePressEvent(self, ev):
        if self.img_q is None:
            return
        if ev.button() in (Qt.MouseButton.RightButton, Qt.MouseButton.MiddleButton):
            self._arrasto = ev.position()
            return
        pi = self._para_img(ev.position())
        if self.modo == "dividir":
            self._ret = [pi, pi]
        elif self.modo == "cor":
            self.corEscolhida.emit(int(pi.x()), int(pi.y()), 0)
        else:
            somar = bool(ev.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
            self.cliquePonto(pi, somar)

    def cliquePonto(self, pi: QPointF, somar: bool):
        pass   # ligado pela aba (precisa do mapa de rótulos)

    def mouseMoveEvent(self, ev):
        if self._arrasto is not None:
            d = ev.position() - self._arrasto
            self._arrasto = ev.position()
            e = self._escala()
            self.centro -= QPointF(d.x() / e, d.y() / e)
            self.update()
        elif self._ret is not None:
            self._ret[1] = self._para_img(ev.position())
            self.update()

    def mouseReleaseEvent(self, ev):
        if self._arrasto is not None:
            self._arrasto = None
            return
        if self._ret is not None:
            r = QRectF(self._ret[0], self._ret[1]).normalized()
            self._ret = None
            self.update()
            if r.width() > 2 and r.height() > 2:
                self.retanguloDividir.emit(r)

    def wheelEvent(self, ev):
        if self.img_q is None:
            return
        antes = self._para_img(ev.position())
        self.zoom = max(1.0, min(30.0, self.zoom * 1.15 ** (ev.angleDelta().y() / 120)))
        depois = self._para_img(ev.position())
        self.centro += antes - depois
        self.update()

    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        urls = ev.mimeData().urls()
        if urls:
            self.arquivoSolto.emit(urls[0].toLocalFile())


# ------------------------------------------------------------ diálogo de exportação (nome + pasta)
class DialogoSalvarEm(QDialog):
    """Nome da peça + onde criar a pasta. Já vem com uma pasta padrão; dá para trocar e renomear."""

    def __init__(self, parent, titulo: str, nome: str, pasta_base: str, extra: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(titulo)
        self.setMinimumWidth(560)
        f = QFormLayout(self)
        self.e_nome = QLineEdit(nome)
        f.addRow("Nome (vai na pasta e nos arquivos)", self.e_nome)
        linha = QHBoxLayout()
        self.e_pasta = QLineEdit(pasta_base)
        b = QPushButton("Trocar…")
        b.clicked.connect(self._trocar)
        linha.addWidget(self.e_pasta, 1)
        linha.addWidget(b)
        f.addRow("Criar a pasta em", linha)
        self.l_final = QLabel()
        self.l_final.setWordWrap(True)
        self.l_final.setStyleSheet("color:#9a9a92")
        f.addRow("Vai ficar em", self.l_final)
        if extra is not None:
            f.addRow(extra)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._aceitar)
        bb.rejected.connect(self.reject)
        f.addRow(bb)
        self.e_nome.textChanged.connect(self._atualizar)
        self.e_pasta.textChanged.connect(self._atualizar)
        self._atualizar()

    def _trocar(self):
        d = QFileDialog.getExistingDirectory(self, "Escolha onde criar a pasta", self.e_pasta.text())
        if d:
            self.e_pasta.setText(d)

    def _atualizar(self):
        self.l_final.setText(self.pasta_final())

    def nome(self) -> str:
        return self.e_nome.text().strip()

    def pasta_final(self) -> str:
        return os.path.join(self.e_pasta.text().strip(), nome_seguro(self.nome() or "logo"))

    def _aceitar(self):
        if not self.nome():
            QMessageBox.warning(self, self.windowTitle(), "Escreva um nome.")
            return
        if not self.e_pasta.text().strip():
            QMessageBox.warning(self, self.windowTitle(), "Escolha a pasta.")
            return
        self.accept()


# ------------------------------------------------------------ cálculo em segundo plano
class _Sinais(QObject):
    pronto = Signal(int, object)      # geração, ResultadoPlaca
    erro = Signal(int, str)
    progresso = Signal(int, str)


class TrabalhoExportarPlaca(QObject):
    progresso = Signal(int, str)
    terminou = Signal(object)
    falhou = Signal(str)

    def __init__(self, args, kw):
        super().__init__()
        self.args, self.kw = args, kw
        self.cancelar = False

    def rodar(self):
        try:
            res = pl.exportar_placa(*self.args, **self.kw,
                                    progresso=lambda f, m: self.progresso.emit(int(f * 1000), m),
                                    cancelado=lambda: self.cancelar)
            self.terminou.emit(res)
        except InterruptedError:
            self.falhou.emit("__cancelado__")
        except pl.ErroPlaca as exc:
            self.falhou.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.falhou.emit(f"Erro inesperado: {exc!r}")


# ------------------------------------------------------------ a aba
class AbaPlaca(QWidget):
    estadoMudou = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.config = QSettings("Senembi", "Litofania")
        self.p = pl.ParametrosPlaca()
        self.logo_bytes: bytes | None = None
        self.logo_nome = ""
        self.logo_caminho = ""
        self.img = None            # BGRA (já reduzida)
        self.sil = None
        self.rot = None
        self.partes: list[pl.Parte] = []
        self.res: pl.ResultadoPlaca | None = None
        self.erro_calculo = ""
        self.nome_saida = ""
        self.pasta_saida = ""
        self.caminho_projeto = ""
        self._geracao = 0
        self._cancelar_calculo = None
        self._carregando = False
        self._sinais = _Sinais()
        self._sinais.pronto.connect(self._calculou)
        self._sinais.erro.connect(self._erro_calculo)
        self._sinais.progresso.connect(lambda g, m: self.l_estado.setText(m) if g == self._geracao else None)
        self._montar()
        self._timer = QTimer(self, singleShot=True, interval=350)
        self._timer.timeout.connect(self._calcular)
        self._ler_parametros_na_tela()
        self._atualizar_estado()

    # ------------------------------------------------------------ montagem
    def _montar(self):
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        divisor = QSplitter(Qt.Orientation.Horizontal)
        lay.addWidget(divisor)

        self.abas = QTabWidget()
        self.partes_w = PartesWidget()
        self.partes_w.cliquePonto = self._clique_ponto
        self.partes_w.retanguloDividir.connect(self._dividir_ret)
        self.partes_w.corEscolhida.connect(self._cor_fundo_escolhida)
        self.partes_w.arquivoSolto.connect(self.abrir_arquivo)
        self.frente_w = ImagemWidget("A vista de frente aparece depois de abrir o logo.")
        self.vista3d = Vista3D()
        self.abas.addTab(self.partes_w, "Partes")
        self.abas.addTab(self.frente_w, "Frente")
        self.abas.addTab(self.vista3d, "3D")
        divisor.addWidget(self.abas)

        dir_ = QWidget()
        ld = QVBoxLayout(dir_)
        ld.setContentsMargins(6, 6, 6, 6)

        # logo
        linha = QHBoxLayout()
        self.l_logo = QLabel("Nenhum logo aberto.")
        self.l_logo.setWordWrap(True)
        b = QPushButton("Abrir logo…")
        b.clicked.connect(self.abrir_logo_dialogo)
        self.b_trocar = b
        linha.addWidget(self.l_logo, 1)
        linha.addWidget(b)
        ld.addLayout(linha)

        # fundo
        g = QGroupBox("Fundo")
        f = QFormLayout(g)
        self.c_fundo = QComboBox()
        self.c_fundo.addItem("Automático (transparência ou cor das bordas)", "auto")
        self.c_fundo.addItem("Só a transparência", "alfa")
        self.c_fundo.addItem("Cor escolhida", "cor")
        f.addRow("Remover", self.c_fundo)
        linha = QHBoxLayout()
        self.b_cor_fundo = QPushButton("Escolher na imagem")
        self.b_cor_fundo.setCheckable(True)
        self.b_cor_fundo.toggled.connect(lambda v: self._modo("cor" if v else "selecionar"))
        self.l_cor_fundo = QLabel("")
        self.l_cor_fundo.setMinimumWidth(60)
        linha.addWidget(self.b_cor_fundo)
        linha.addWidget(self.l_cor_fundo, 1)
        f.addRow("Cor do fundo", linha)
        self.s_tol = _spin(2, 150, 2, 0, "")
        f.addRow("Tolerância", self.s_tol)
        self.c_removido = QCheckBox("Mostrar o que foi removido")
        self.c_removido.setChecked(True)
        self.c_removido.toggled.connect(self._redesenhar_partes)
        f.addRow(self.c_removido)
        self.c_fundo.currentIndexChanged.connect(self._mudou_fundo)
        self.s_tol.valueChanged.connect(self._mudou_fundo)
        ld.addWidget(g)

        # partes
        g = QGroupBox("Partes do logo")
        lv = QVBoxLayout(g)
        self.lista = QListWidget()
        self.lista.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.lista.setMinimumHeight(130)
        self.lista.itemSelectionChanged.connect(self._selecao_mudou)
        lv.addWidget(self.lista)
        f = QFormLayout()
        self.c_opcao = QComboBox()
        for txt in pl.OPCOES_TELA:
            self.c_opcao.addItem(txt, pl.OPCOES_TELA[txt])
        self.c_opcao.activated.connect(self._mudou_opcao)
        f.addRow("Opção da seleção", self.c_opcao)
        lv.addLayout(f)
        grade = QHBoxLayout()
        for txt, fn, dica in (("Juntar", self._juntar, "Junta as partes selecionadas numa só"),
                              ("Dividir", None, "Desenhe um retângulo: o que estiver dentro vira uma parte nova"),
                              ("Por cor", self._separar_cor, "Separa a parte selecionada pelas cores"),
                              ("Renomear", self._renomear, ""),
                              ("Sugerir", self._sugerir, "Refaz a separação automática (perde as correções)")):
            bt = QToolButton()
            bt.setText(txt)
            bt.setToolTip(dica)
            if fn is None:
                bt.setCheckable(True)
                bt.toggled.connect(lambda v: self._modo("dividir" if v else "selecionar"))
                self.b_dividir = bt
            else:
                bt.clicked.connect(fn)
            grade.addWidget(bt)
        lv.addLayout(grade)
        self.c_fino = QCheckBox("Texto pequeno: engrossar automaticamente (letras até 4 mm)")
        self.c_fino.toggled.connect(self._mudou_parametro)
        lv.addWidget(self.c_fino)
        ld.addWidget(g)

        # texto extra
        g = QGroupBox("Texto extra (opcional)")
        f = QFormLayout(g)
        self.e_texto = QLineEdit()
        self.e_texto.setPlaceholderText("Linha abaixo do logo, ex.: nome da empresa")
        self.e_texto.editingFinished.connect(self._mudou_parametro)
        f.addRow("Texto", self.e_texto)
        self.c_fonte = QFontComboBox()
        self.c_fonte.currentFontChanged.connect(lambda _: self._mudou_parametro())
        f.addRow("Fonte", self.c_fonte)
        linha = QHBoxLayout()
        self.s_texto_alt = _spin(2, 60, 0.5, 1, " mm")
        self.c_negrito = QCheckBox("Negrito")
        self.s_texto_alt.valueChanged.connect(self._mudou_parametro)
        self.c_negrito.toggled.connect(self._mudou_parametro)
        linha.addWidget(self.s_texto_alt)
        linha.addWidget(self.c_negrito)
        f.addRow("Altura das letras", linha)
        ld.addWidget(g)

        # medidas
        g = QGroupBox("Medidas")
        f = QFormLayout(g)
        self.s_largura = _spin(40, 600, 5, 1, " mm")
        self.s_altura = _spin(0, 600, 5, 1, " mm")
        self.s_altura.setSpecialValueText("automática")
        self.c_cores = QComboBox()
        self.c_cores.addItem("3 cores", 3)
        self.c_cores.addItem("2 cores", 2)
        self.c_suporte = QCheckBox("Gerar suporte (60°)")
        f.addRow("Largura da placa", self.s_largura)
        f.addRow("Altura da placa", self.s_altura)
        f.addRow("Número de cores", self.c_cores)
        f.addRow(self.c_suporte)
        self.b_avancado = QToolButton()
        self.b_avancado.setText("▸ Avançado")
        self.b_avancado.setCheckable(True)
        self.b_avancado.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        f.addRow(self.b_avancado)
        self.w_avancado = QWidget()
        fa = QFormLayout(self.w_avancado)
        fa.setContentsMargins(0, 0, 0, 0)
        self.s_margem = _spin(0, 50, 0.5, 2, " mm")
        self.s_margem_inf = _spin(0, 60, 0.5, 2, " mm")
        self.s_raio = _spin(0, 50, 0.5, 2, " mm")
        self.s_folga = _spin(0, 1, 0.05, 2, " mm")
        self.s_zb = _spin(0.4, 20, 0.08, 2, " mm")
        self.s_zl = _spin(0.4, 20, 0.08, 2, " mm")
        self.s_zm = _spin(0.4, 20, 0.08, 2, " mm")
        self.s_zt = _spin(0.4, 20, 0.08, 2, " mm")
        self.s_mesa_x = _spin(50, 1000, 10, 0, " mm")
        self.s_mesa_y = _spin(50, 1000, 10, 0, " mm")
        fa.addRow("Margem lateral e superior", self.s_margem)
        fa.addRow("Margem inferior sem relevo", self.s_margem_inf)
        fa.addRow("Raio dos cantos", self.s_raio)
        fa.addRow("Folga do rasgo, por lado", self.s_folga)
        fa.addRow("Base (cor 1) até", self.s_zb)
        fa.addRow("Relevo (cor 2) até", self.s_zl)
        fa.addRow("Destaque (cor 3) até", self.s_zm)
        fa.addRow("Destaque alto (cor 3) até", self.s_zt)
        linha = QHBoxLayout()
        linha.addWidget(self.s_mesa_x)
        linha.addWidget(QLabel("×"))
        linha.addWidget(self.s_mesa_y)
        fa.addRow("Mesa da impressora", linha)
        self.w_avancado.setVisible(False)
        self.b_avancado.toggled.connect(lambda v: (self.w_avancado.setVisible(v),
                                                   self.b_avancado.setText("▾ Avançado" if v else "▸ Avançado")))
        f.addRow(self.w_avancado)
        linha = QHBoxLayout()
        self.b_cores_tela = []
        for i in range(3):
            bt = QPushButton(f"Cor {i + 1}")
            bt.clicked.connect(lambda _=False, k=i: self._escolher_cor_tela(k))
            self.b_cores_tela.append(bt)
            linha.addWidget(bt)
        f.addRow("Cores na tela", linha)
        ld.addWidget(g)
        for s in (self.s_largura, self.s_altura, self.s_margem, self.s_margem_inf, self.s_raio, self.s_folga,
                  self.s_zb, self.s_zl, self.s_zm, self.s_zt, self.s_mesa_x, self.s_mesa_y):
            s.valueChanged.connect(self._mudou_parametro)
        self.c_cores.currentIndexChanged.connect(self._mudou_parametro)
        self.c_suporte.toggled.connect(self._mudou_parametro)

        g = QGroupBox("Exportar")
        lv = QVBoxLayout(g)
        self.c_unica = QCheckBox("Placa em peça única (troca de filamento por altura)")
        self.c_por_cor = QCheckBox("Arquivos por cor (mesma origem)")
        self.c_unica.toggled.connect(self._mudou_parametro)
        self.c_por_cor.toggled.connect(self._mudou_parametro)
        lv.addWidget(self.c_unica)
        lv.addWidget(self.c_por_cor)
        ld.addWidget(g)

        self.l_estado = QLabel("")
        self.l_estado.setWordWrap(True)
        self.l_estado.setTextFormat(Qt.TextFormat.RichText)
        ld.addWidget(self.l_estado)
        ld.addStretch(1)
        self.b_exportar = QPushButton("Exportar STL…")
        self.b_exportar.setMinimumHeight(36)
        self.b_exportar.clicked.connect(self.exportar_dialogo)
        ld.addWidget(self.b_exportar)

        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(dir_)
        area.setMinimumWidth(370)
        divisor.addWidget(area)
        divisor.setSizes([900, 400])

    # ------------------------------------------------------------ parâmetros <-> tela
    def _ler_parametros_na_tela(self):
        self._carregando = True
        p = self.p
        self.s_largura.setValue(p.largura)
        self.s_altura.setValue(p.altura)
        self.c_cores.setCurrentIndex(0 if p.cores == 3 else 1)
        self.c_suporte.setChecked(p.gerar_suporte)
        self.s_margem.setValue(p.margem)
        self.s_margem_inf.setValue(p.margem_inferior)
        self.s_raio.setValue(p.raio_canto)
        self.s_folga.setValue(p.folga)
        self.s_zb.setValue(p.z_base)
        self.s_zl.setValue(p.z_low)
        self.s_zm.setValue(p.z_mid)
        self.s_zt.setValue(p.z_top)
        self.s_mesa_x.setValue(p.mesa_x)
        self.s_mesa_y.setValue(p.mesa_y)
        self.c_fino.setChecked(p.texto_fino_auto)
        self.e_texto.setText(p.texto_extra)
        self.c_fonte.setCurrentFont(QFont(p.texto_fonte))
        self.s_texto_alt.setValue(p.texto_altura)
        self.c_negrito.setChecked(p.texto_negrito)
        self.c_unica.setChecked(p.exportar_unica)
        self.c_por_cor.setChecked(p.exportar_por_cor)
        self.s_tol.setValue(p.tolerancia_fundo)
        if p.fundo == "auto":
            self.c_fundo.setCurrentIndex(0)
        elif p.fundo == "alfa":
            self.c_fundo.setCurrentIndex(1)
        else:
            self.c_fundo.setCurrentIndex(2)
        self._pintar_botoes_cor()
        self._carregando = False

    def _parametros_da_tela(self) -> pl.ParametrosPlaca:
        d = self.p.para_dict()
        d.update(largura=self.s_largura.value(), altura=self.s_altura.value(), cores=self.c_cores.currentData(),
                 gerar_suporte=self.c_suporte.isChecked(), margem=self.s_margem.value(),
                 margem_inferior=self.s_margem_inf.value(), raio_canto=self.s_raio.value(),
                 folga=self.s_folga.value(), z_base=self.s_zb.value(), z_low=self.s_zl.value(),
                 z_mid=self.s_zm.value(), z_top=self.s_zt.value(), mesa_x=self.s_mesa_x.value(),
                 mesa_y=self.s_mesa_y.value(), texto_fino_auto=self.c_fino.isChecked(),
                 texto_extra=self.e_texto.text().strip(), texto_fonte=self.c_fonte.currentFont().family(),
                 texto_altura=self.s_texto_alt.value(), texto_negrito=self.c_negrito.isChecked(),
                 exportar_unica=self.c_unica.isChecked(), exportar_por_cor=self.c_por_cor.isChecked(),
                 tolerancia_fundo=self.s_tol.value())
        return pl.ParametrosPlaca.de_dict(d)

    def _pintar_botoes_cor(self):
        for bt, cor in zip(self.b_cores_tela, (self.p.cor1, self.p.cor2, self.p.cor3)):
            c = QColor(cor)
            txt = "#000" if c.lightness() > 140 else "#fff"
            bt.setStyleSheet(f"background:{cor}; color:{txt}")
        self.b_cores_tela[2].setEnabled(self.p.cores == 3)
        if self.p.fundo.startswith("#"):
            self.l_cor_fundo.setStyleSheet(f"background:{self.p.fundo}; border:1px solid #888")
            self.l_cor_fundo.setText("")
        else:
            self.l_cor_fundo.setStyleSheet("")
            self.l_cor_fundo.setText("")

    def _escolher_cor_tela(self, k):
        atual = QColor((self.p.cor1, self.p.cor2, self.p.cor3)[k])
        c = QColorDialog.getColor(atual, self, f"Cor {k + 1} na tela (não muda o STL)")
        if c.isValid():
            setattr(self.p, f"cor{k + 1}", c.name())
            self._pintar_botoes_cor()
            self._redesenhar_partes()
            self._mostrar_resultado()

    def _mudou_parametro(self, *_):
        if self._carregando:
            return
        self.p = self._parametros_da_tela()
        self._pintar_botoes_cor()
        self._agendar()

    # ------------------------------------------------------------ logo e fundo
    def abrir_logo_dialogo(self):
        caminho, _ = QFileDialog.getOpenFileName(self, "Abrir logo", self.config.value("pasta_logos", ""),
                                                 FORMATOS_LOGO)
        if caminho:
            self.abrir_arquivo(caminho)

    def abrir_arquivo(self, caminho: str):
        if caminho.lower().endswith(EXT_PROJETO):
            self.abrir_projeto(caminho)
            return
        try:
            with open(caminho, "rb") as f:
                dados = f.read()
            self._carregar_logo(dados, os.path.basename(caminho))
            self.logo_caminho = caminho
            self.caminho_projeto = ""
            self.nome_saida = os.path.splitext(os.path.basename(caminho))[0]
            self.config.setValue("pasta_logos", os.path.dirname(caminho))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, NOME_APP, f"Não consegui abrir o logo:\n{exc}")

    def _carregar_logo(self, dados: bytes, nome: str, rot=None, partes=None):
        img = pl.carregar_logo(dados)
        self.logo_bytes, self.logo_nome, self.img = dados, nome, img
        self._calcular_silhueta()
        if rot is not None and rot.shape == self.sil.shape:
            self.rot, self.partes = rot, partes
        else:
            self.rot, self.partes = pl.sugerir_partes(self.img, self.sil)
        H, W = img.shape[:2]
        transp = "com transparência" if pl.tem_transparencia(img) else "sem transparência"
        self.l_logo.setText(f"<b>{nome}</b><br>{W} × {H} px, {transp}")
        self.b_trocar.setText("Trocar logo…")
        self.partes_w.definir(self._qimage_logo(), None, manter_vista=False)
        self._preencher_lista()
        self._redesenhar_partes()
        self._agendar()

    def _qimage_logo(self) -> QImage:
        a = np.ascontiguousarray(self.img[:, :, [2, 1, 0, 3]])
        h, w, _ = a.shape
        return QImage(a.data, w, h, 4 * w, QImage.Format.Format_RGBA8888).copy()

    def _fundo_atual(self):
        modo = self.c_fundo.currentData()
        if modo == "alfa":
            return None
        if modo == "cor":
            return self.p.fundo if self.p.fundo.startswith("#") else "auto"
        return "auto"

    def _calcular_silhueta(self):
        self.sil = pl.silhueta(self.img, self._fundo_atual(), self.p.tolerancia_fundo)
        if self.c_fundo.currentData() == "auto" and not pl.tem_transparencia(self.img):
            r, g, b = pl.cor_das_bordas(self.img)
            self.l_cor_fundo.setStyleSheet(f"background:#{r:02x}{g:02x}{b:02x}; border:1px solid #888")

    def _mudou_fundo(self, *_):
        if self._carregando:
            return
        self.p = self._parametros_da_tela()
        modo = self.c_fundo.currentData()
        if modo == "alfa":
            self.p.fundo = "alfa"
        elif modo == "auto":
            self.p.fundo = "auto"
        if self.img is None:
            return
        antes = self.sil
        self._calcular_silhueta()
        if antes is None or not np.array_equal(antes, self.sil):
            # mantém as partes onde ainda há logo; pixels novos vão para a parte mais próxima ou sugestão nova
            if self.rot is not None and (self.sil & (self.rot == 0)).sum() > 0.02 * max(1, self.sil.sum()):
                self.rot, self.partes = pl.sugerir_partes(self.img, self.sil)
                self._preencher_lista()
        self._redesenhar_partes()
        self._agendar()

    def _cor_fundo_escolhida(self, x, y, _):
        self.b_cor_fundo.setChecked(False)
        if self.img is None or not (0 <= x < self.img.shape[1] and 0 <= y < self.img.shape[0]):
            return
        b, g, r, _a = (int(v) for v in self.img[y, x])
        self.p.fundo = f"#{r:02x}{g:02x}{b:02x}"
        self._carregando = True
        self.c_fundo.setCurrentIndex(2)
        self._carregando = False
        self._pintar_botoes_cor()
        self._mudou_fundo()

    def _modo(self, modo: str):
        self.partes_w.modo = modo
        if modo != "dividir" and getattr(self, "b_dividir", None) and self.b_dividir.isChecked():
            self.b_dividir.setChecked(False)
        if modo != "cor" and self.b_cor_fundo.isChecked():
            self.b_cor_fundo.setChecked(False)
        if modo != "selecionar":
            self.abas.setCurrentWidget(self.partes_w)
        self.partes_w.update()

    # ------------------------------------------------------------ partes
    def _cor_nivel(self, nivel: str) -> QColor:
        if nivel == "top":
            return QColor(self.p.cor3 if self.p.cores == 3 else self.p.cor2)
        if nivel == "mid":
            c = QColor(self.p.cor3 if self.p.cores == 3 else self.p.cor2)
            return c.darker(130) if self.p.cores == 3 else c
        if nivel == "low":
            return QColor(self.p.cor2)
        return COR_NIVEL[nivel]

    def _redesenhar_partes(self):
        if self.img is None or self.rot is None:
            self.partes_w.definir(None, None)
            return
        H, W = self.rot.shape
        sobre = np.zeros((H, W, 4), np.uint8)
        sel = set(self._ids_selecionados())
        for pt in self.partes:
            m = self.rot == pt.id
            if not m.any():
                continue
            c = self._cor_nivel(pt.nivel)
            alfa = 150 if pt.nivel != "ignorar" else 170
            sobre[m] = (c.red(), c.green(), c.blue(), alfa)
            if pt.id in sel:
                borda = m & ~np.pad(m, 1)[2:, 1:-1] | m & ~np.pad(m, 1)[:-2, 1:-1] | \
                    m & ~np.pad(m, 1)[1:-1, 2:] | m & ~np.pad(m, 1)[1:-1, :-2]
                k = max(1, int(round(max(H, W) / 600)))
                if k > 1:
                    import cv2
                    borda = cv2.dilate(borda.astype(np.uint8), np.ones((k, k), np.uint8)).astype(bool)
                sobre[borda] = (166, 216, 60, 255)
        if self.c_removido.isChecked():
            removido = (~self.sil) & (self.img[:, :, 3] > 127)
            sobre[removido] = (255, 0, 200, 90)
        else:
            sobre[~self.sil] = (0, 0, 0, 255)
        q = QImage(np.ascontiguousarray(sobre).data, W, H, 4 * W, QImage.Format.Format_RGBA8888).copy()
        self.partes_w.definir(self._qimage_logo(), q)

    def _preencher_lista(self):
        self.lista.blockSignals(True)
        self.lista.clear()
        for pt in self.partes:
            if pt.id == pl.ID_TEXTO_EXTRA and not self.p.texto_extra:
                continue
            it = QListWidgetItem(f"{pt.nome} — {pl.NIVEL_PARA_OPCAO.get(pt.nivel, pt.nivel)}")
            it.setData(Qt.ItemDataRole.UserRole, pt.id)
            c = self._cor_nivel(pt.nivel)
            it.setForeground(c if c.lightness() > 60 else QColor("#bbbbbb"))
            self.lista.addItem(it)
        self.lista.blockSignals(False)
        self._selecao_mudou()

    def _ids_selecionados(self) -> list[int]:
        return [it.data(Qt.ItemDataRole.UserRole) for it in self.lista.selectedItems()]

    def _selecionar(self, ids, somar=False):
        self.lista.blockSignals(True)
        if not somar:
            self.lista.clearSelection()
        for i in range(self.lista.count()):
            it = self.lista.item(i)
            if it.data(Qt.ItemDataRole.UserRole) in ids:
                it.setSelected(not it.isSelected() if somar else True)
                self.lista.scrollToItem(it)
        self.lista.blockSignals(False)
        self._selecao_mudou()

    def _selecao_mudou(self):
        ids = self._ids_selecionados()
        niveis = {pt.nivel for pt in self.partes if pt.id in ids}
        self.c_opcao.setEnabled(bool(ids))
        if len(niveis) == 1:
            self.c_opcao.setCurrentIndex(self.c_opcao.findData(niveis.pop()))
        self._redesenhar_partes()

    def _clique_ponto(self, pi: QPointF, somar: bool):
        if self.rot is None:
            return
        raio = max(3, int(6 / max(0.2, self.partes_w._escala())))
        pid = pl.parte_em(self.rot, pi.x(), pi.y(), raio)
        if pid:
            self._selecionar([pid], somar)
        elif not somar:
            self._selecionar([])

    def _mudou_opcao(self, _=None):
        nivel = self.c_opcao.currentData()
        ids = self._ids_selecionados()
        for pt in self.partes:
            if pt.id in ids:
                pt.nivel = nivel
        self._atualizar_itens()
        self._agendar()

    def _atualizar_itens(self):
        ids = self._ids_selecionados()
        self._preencher_lista()
        self._selecionar(ids)

    def _juntar(self):
        ids = self._ids_selecionados()
        if len(ids) < 2:
            QMessageBox.information(self, "Juntar", "Selecione duas ou mais partes (Ctrl + clique).")
            return
        self.partes = pl.juntar(self.rot, self.partes, ids)
        self._preencher_lista()
        self._selecionar([min(ids)])
        self._agendar()

    def _dividir_ret(self, r: QRectF):
        self.b_dividir.setChecked(False)
        ids = self._ids_selecionados()
        alvo = ids if ids else sorted({int(v) for v in np.unique(self.rot[max(0, int(r.top())):int(r.bottom()),
                                                                           max(0, int(r.left())):int(r.right())])
                                       if v})
        antes = {pt.id for pt in self.partes}
        for pid in alvo:
            self.partes = pl.dividir_retangulo(self.rot, self.partes, pid, (r.left(), r.top(), r.right(), r.bottom()))
        novos = [pt.id for pt in self.partes if pt.id not in antes]
        self._preencher_lista()
        self._selecionar(novos)
        self._agendar()

    def _separar_cor(self):
        ids = self._ids_selecionados()
        if len(ids) != 1:
            QMessageBox.information(self, "Separar por cor", "Selecione uma parte.")
            return
        antes = {pt.id for pt in self.partes}
        self.partes = pl.separar_por_cor(self.rot, self.img, self.partes, ids[0])
        novos = [pt.id for pt in self.partes if pt.id not in antes]
        if not novos:
            QMessageBox.information(self, "Separar por cor", "Essa parte tem uma cor só.")
            return
        self._preencher_lista()
        self._selecionar(ids + novos)
        self._agendar()

    def _renomear(self):
        ids = self._ids_selecionados()
        if len(ids) != 1:
            return
        pt = next(p for p in self.partes if p.id == ids[0])
        nome, ok = QInputDialog.getText(self, "Renomear", "Nome da parte:", text=pt.nome)
        if ok and nome.strip():
            pt.nome = nome.strip()
            self._atualizar_itens()

    def _sugerir(self):
        if self.img is None:
            return
        if QMessageBox.question(self, "Sugerir de novo",
                                "Refazer a separação automática? As correções feitas nas partes se perdem.") \
                != QMessageBox.StandardButton.Yes:
            return
        self.rot, self.partes = pl.sugerir_partes(self.img, self.sil)
        self._preencher_lista()
        self._agendar()

    # ------------------------------------------------------------ cálculo
    def _entrada_calculo(self):
        """img, sil, rot, partes com o texto extra já anexado."""
        img, sil, rot = self.img, self.sil, self.rot
        partes = [pl.Parte(**pt.para_dict()) for pt in self.partes]
        if self.p.texto_extra:
            h = int(round(self.p.texto_altura * pl.px_por_mm_aprox(sil & (rot > 0), self.p)))
            m = mascara_texto_qt(self.p.texto_extra, self.p.texto_fonte, self.p.texto_negrito, max(6, h))
            img, rot, sil = pl.anexar_texto(img, rot, sil, m)
            if not any(pt.id == pl.ID_TEXTO_EXTRA for pt in partes):
                pt = pl.Parte(pl.ID_TEXTO_EXTRA, "Texto extra", "low")
                partes.append(pt)
                self.partes.append(pl.Parte(**pt.para_dict()))
                self._preencher_lista()
        return img, sil.copy(), rot.copy(), partes

    def _agendar(self):
        if self.img is not None:
            self._timer.start()
        self._atualizar_estado()

    def _calcular(self):
        if self.img is None:
            return
        if self._cancelar_calculo is not None:
            self._cancelar_calculo[0] = True
        self._geracao += 1
        g = self._geracao
        cancel = [False]
        self._cancelar_calculo = cancel
        p = pl.ParametrosPlaca.de_dict(self.p.para_dict())
        try:
            entrada = self._entrada_calculo()
        except Exception as exc:  # noqa: BLE001
            self._erro_calculo(g, str(exc))
            return
        self.l_estado.setText("Calculando…")

        def tarefa():
            try:
                res = pl.calcular(*entrada, p, progresso=lambda f, m: self._sinais.progresso.emit(g, m),
                                  cancelado=lambda: cancel[0])
                res.malhas_previa = [(n, subdividir(malha_de(m), 6.0 if n in ("cor1_base", "suporte") else 3.0))
                                     for n, m in pl.montagem_previa(res, p)]
                res.previa_bgr = pl.previa_frente(res.contornos, p)
                self._sinais.pronto.emit(g, res)
            except InterruptedError:
                pass
            except pl.ErroPlaca as exc:
                self._sinais.erro.emit(g, str(exc))
            except Exception as exc:  # noqa: BLE001
                self._sinais.erro.emit(g, f"Erro inesperado: {exc!r}")
        threading.Thread(target=tarefa, daemon=True).start()

    def _calculou(self, g, res):
        if g != self._geracao:
            return
        self.res, self.erro_calculo = res, ""
        self._mostrar_resultado()
        self._atualizar_estado()

    def _erro_calculo(self, g, msg):
        if g != self._geracao:
            return
        self.res, self.erro_calculo = None, msg
        self.frente_w.definir(None)
        self.vista3d.definir(None)
        self._atualizar_estado()

    def _mostrar_resultado(self):
        res = self.res
        if res is None:
            return
        p = self.p
        self.frente_w.definir(qimage_bgr(pl.previa_frente(res.contornos, p)),
                              f"{res.contornos.W:g} × {res.contornos.H:.2f} mm")
        cores = {"cor1_base": QColor(p.cor1), "cor2": QColor(p.cor2), "cor3": QColor(p.cor3),
                 "suporte": QColor(p.cor1).lighter(160)}
        self.vista3d.definir([(m, cores[n]) for n, m in res.malhas_previa])

    def _atualizar_estado(self):
        ok = self.img is not None and self.res is not None and self.res.ok and not self.p.erros()
        self.b_exportar.setEnabled(ok)
        if self.img is None:
            self.l_estado.setText("Abra o logo do cliente para começar.")
            self.estadoMudou.emit()
            return
        linhas = []
        erros = self.p.erros()
        if erros:
            linhas += [f"<span style='color:#ff6b6b'>{e}</span>" for e in erros]
        elif self.erro_calculo:
            linhas.append(f"<span style='color:#ff6b6b'>{self.erro_calculo}</span>")
        elif self.res is not None:
            r = self.res
            i = r.info
            pl_ = i["pecas"]["placa"]
            trocas = " e ".join(f"{z:.1f}".replace(".", ",") for z in i["trocas_Z_mm"])
            linhas.append(f"<span style='font-size:13pt; color:#a6d83c'><b>Trocar filamento em Z {trocas} mm</b>"
                          "</span>")
            linhas.append(f"Placa: {pl_['mm'][0]:g} × {pl_['mm'][1]:.2f} × {pl_['mm'][2]:g} mm, "
                          f"{pl_['cm3']:.2f} cm³")
            linhas.append("Por cor: " + ", ".join(f"{k.replace('_base', '')} {v:.2f} cm³"
                                                  for k, v in i["cm3_por_cor"].items()))
            if "suporte" in i["pecas"]:
                s = i["pecas"]["suporte"]
                t = r.tombamento
                linhas.append(f"Suporte: {s['mm'][0]:g} × {s['mm'][1]:g} × {s['mm'][2]:g} mm, {s['cm3']:.2f} cm³, "
                              f"profundidade {r.profundidade:g} mm (tomba com {min(t.values()):g}°)")
            linhas += [f"<span style='color:#ff6b6b'>{e}</span>" for e in r.problemas + r.problemas_suporte]
            linhas += [f"<span style='color:#f0a040'>{a}</span>" for a in r.avisos]
        self.l_estado.setText("<br>".join(linhas))
        self.estadoMudou.emit()

    # ------------------------------------------------------------ exportação
    def exportar_dialogo(self):
        if self.res is None or not self.res.ok:
            return
        so_placa = False
        if self.res.problemas_suporte:
            r = QMessageBox.question(self, "Suporte", "\n".join(self.res.problemas_suporte)
                                     + "\n\nExportar só a placa, sem o suporte?")
            if r != QMessageBox.StandardButton.Yes:
                return
            so_placa = True
        base = self.config.value("pasta_placas", "") or pl.pasta_padrao()
        dlg = DialogoSalvarEm(self, "Exportar placa de logo", self.nome_saida or "logo", base)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        self.nome_saida = dlg.nome()
        self.config.setValue("pasta_placas", dlg.e_pasta.text().strip())
        pasta = dlg.pasta_final()
        com_sup = self.res.suporte is not None and not self.res.problemas_suporte
        existentes = [a for a in pl.arquivos_placa(self.nome_saida, self.p, com_sup)
                      if os.path.exists(os.path.join(pasta, a))]
        if existentes:
            r = QMessageBox.question(self, "Sobrescrever?", "Estes arquivos já existem e serão substituídos:\n\n"
                                     + "\n".join(existentes) + f"\n\nPasta: {pasta}")
            if r != QMessageBox.StandardButton.Yes:
                return
        self._dlg = QProgressDialog("Gravando…", "Cancelar", 0, 1000, self)
        self._dlg.setWindowTitle("Exportar")
        self._dlg.setWindowModality(Qt.WindowModality.WindowModal)
        self._dlg.setMinimumDuration(0)
        self._dlg.setAutoClose(False)
        self._dlg.setAutoReset(False)
        self._thread = QThread(self)
        self._trab = TrabalhoExportarPlaca((self.res, pasta, self.nome_saida, pl.ParametrosPlaca(**self.p.para_dict())),
                                           dict(so_placa=so_placa, origem=self.logo_nome))
        self._trab.moveToThread(self._thread)
        self._thread.started.connect(self._trab.rodar)
        self._trab.progresso.connect(self._progresso)
        self._trab.terminou.connect(self._exportou)
        self._trab.falhou.connect(self._falhou)
        self._dlg.canceled.connect(lambda: setattr(self._trab, "cancelar", True))
        self._thread.start()

    def _progresso(self, v, msg):
        self._dlg.setValue(v)
        self._dlg.setLabelText(msg)

    def _encerrar(self):
        self._thread.quit()
        self._thread.wait()
        self._dlg.close()

    def _exportou(self, res):
        self._encerrar()
        msg = f"Placa exportada em:\n{res.pasta}\n\n" + "\n".join(res.arquivos) + "\n\n" + pl.resumo_texto(self.res)
        if res.avisos:
            msg += "\n\nAvisos:\n- " + "\n- ".join(res.avisos)
        QMessageBox.information(self, "Exportado", msg)

    def _falhou(self, msg):
        self._encerrar()
        if msg == "__cancelado__":
            return
        QMessageBox.critical(self, "Não exportado", msg)

    # ------------------------------------------------------------ projeto
    def salvar_projeto(self, como: bool = True):
        if self.img is None:
            return
        caminho = self.caminho_projeto
        if como or not caminho:
            sug = caminho or os.path.join(self.config.value("pasta_projetos", "") or pl.pasta_padrao(),
                                          nome_seguro(self.nome_saida or "logo") + EXT_PROJETO)
            caminho, _ = QFileDialog.getSaveFileName(self, "Salvar projeto da placa", sug,
                                                     f"Projeto de placa de logo (*{EXT_PROJETO})")
            if not caminho:
                return
            if not caminho.lower().endswith(EXT_PROJETO):
                caminho += EXT_PROJETO
        try:
            pl.salvar_projeto(caminho, pl.ProjetoPlaca(self.logo_bytes, self.logo_nome, self.rot,
                                                       self.partes, self.p, self.nome_saida, ""))
            self.caminho_projeto = caminho
            self.config.setValue("pasta_projetos", os.path.dirname(caminho))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, NOME_APP, f"Não consegui salvar:\n{exc}")

    def abrir_projeto(self, caminho: str):
        try:
            pr = pl.abrir_projeto(caminho)
            self.p = pr.parametros
            self._ler_parametros_na_tela()
            self._carregar_logo(pr.logo_bytes, pr.logo_nome, pr.rotulos, pr.partes)
            self.nome_saida = pr.nome_saida or os.path.splitext(pr.logo_nome)[0]
            self.caminho_projeto = caminho
            self.config.setValue("pasta_projetos", os.path.dirname(caminho))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, NOME_APP, f"Não consegui abrir o projeto:\n{exc}")
