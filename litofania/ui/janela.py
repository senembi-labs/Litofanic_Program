"""Janela principal."""
from __future__ import annotations

import os
import threading

import numpy as np
from PySide6.QtCore import QObject, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QKeySequence
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMessageBox, QProgressDialog,
                               QPushButton, QScrollArea, QSlider, QSplitter, QTabWidget, QToolBar, QToolButton,
                               QVBoxLayout, QWidget)

from .. import NOME_APP, __version__
from .. import atualizador
from ..nucleo import modelos
from ..nucleo import projeto as projeto_mod
from ..nucleo import suporte as sup
from ..nucleo.exportar import ErroExportacao, arquivos_saida, exportar, nome_seguro, pecas_marcadas
from ..nucleo.imagem import (FORMATOS_ACEITOS, ErroImagem, Recorte, abrir_bytes, ajustar_recorte,
                             aplicar_ajustes, mapa_espessura, previa_luz_bgr, recorte_maximo)
from ..nucleo.malha import malha_reduzida
from ..nucleo.parametros import CILINDRO, CURVA, ESFERA, NOMES_FORMATO, PLANA, Parametros
from . import aba_placa
from .aba_placa import AbaPlaca, DialogoSalvarEm
from .widgets import ImagemWidget, RecorteWidget, Vista3D, qimage_bgr, qimage_rgb


class TrabalhoExportar(QObject):
    progresso = Signal(int, str)
    terminou = Signal(object)
    falhou = Signal(str)

    def __init__(self, args, kwargs=None):
        super().__init__()
        self.args = args
        self.kwargs = kwargs or {}
        self.cancelar = False

    def rodar(self):
        try:
            res = exportar(*self.args, progresso=lambda f, m: self.progresso.emit(int(f * 1000), m),
                           cancelado=lambda: self.cancelar, **self.kwargs)
            self.terminou.emit(res)
        except InterruptedError:
            self.falhou.emit("__cancelado__")
        except ErroExportacao as exc:
            self.falhou.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            self.falhou.emit(f"Erro inesperado: {exc!r}")


class SinaisAtualizacao(QObject):
    encontrada = Signal(object, bool)      # NovaVersao | None, manual
    erro = Signal(str, bool)
    baixou = Signal(str)
    progresso = Signal(int)
    falhou_download = Signal(str)


def pasta_padrao_litofanias() -> str:
    base = os.path.join(os.path.expanduser("~"), "Documents")
    if not os.path.isdir(base):
        base = os.path.expanduser("~")
    return os.path.join(base, "Litofanias")


def _spin(minimo, maximo, passo, casas, sufixo):
    s = QDoubleSpinBox()
    s.setRange(minimo, maximo)
    s.setSingleStep(passo)
    s.setDecimals(casas)
    s.setSuffix(sufixo)
    s.setKeyboardTracking(False)
    return s


class JanelaPrincipal(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{NOME_APP} {__version__}")
        self.resize(1360, 820)
        self.config = QSettings("Senembi", "Litofania")
        self.p = Parametros()
        self.foto_bytes: bytes | None = None
        self.foto_nome = ""
        self.foto_caminho = ""
        self.cinza: np.ndarray | None = None
        self.rgb: np.ndarray | None = None
        self.nome_saida = ""
        self.caminho_projeto = ""
        self._thread: QThread | None = None
        self._carregando = False
        self._manter_recorte = False
        self._modelo_pendente: str | None = None

        self._montar_acoes()
        self._montar_tela()
        self._timer = QTimer(self, singleShot=True, interval=200)
        self._timer.timeout.connect(self.atualizar_previas)
        self._ler_parametros_na_tela()
        self._atualizar_estado()
        self.modos.setCurrentIndex(min(1, max(0, self.config.value("modo", 0, type=int))))
        self._acoes_do_modo()

        self._sinais = SinaisAtualizacao()
        self._sinais.encontrada.connect(self._atualizacao_encontrada)
        self._sinais.erro.connect(self._atualizacao_erro)
        self._sinais.baixou.connect(self._atualizacao_baixada)
        self._sinais.progresso.connect(lambda v: self._dlg_atual.setValue(v) if self._dlg_atual else None)
        self._sinais.falhou_download.connect(self._atualizacao_falhou)
        self._dlg_atual = None
        self._cancelar_download = False
        if self.a_auto.isChecked():
            QTimer.singleShot(1500, lambda: self.verificar_atualizacao(manual=False))

    # ------------------------------------------------------------ montagem
    def _montar_acoes(self):
        tb = QToolBar("Arquivo")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(tb)
        def acao(txt, atalho, fn):
            a = QAction(txt, self)
            if atalho:
                a.setShortcut(atalho)
            a.triggered.connect(fn)
            tb.addAction(a)
            return a
        self.a_abrir = acao("Abrir foto", QKeySequence.StandardKey.Open,
                            lambda: self.placa.abrir_logo_dialogo() if self._na_placa() else self.abrir_foto_dialogo())
        acao("Abrir projeto", "Ctrl+Shift+O", self.abrir_projeto_dialogo)
        self.a_salvar = acao("Salvar projeto", QKeySequence.StandardKey.Save,
                             lambda: self.placa.salvar_projeto() if self._na_placa() else self.salvar_projeto())
        tb.addSeparator()
        self.a_exportar = acao("Exportar", "Ctrl+E",
                               lambda: self.placa.exportar_dialogo() if self._na_placa() else self.exportar_dialogo())
        tb.addSeparator()
        acao("Claude (MCP)", None, self.configurar_claude)
        acao("Atualizações", None, lambda: self.verificar_atualizacao(manual=True))
        self.a_auto = QAction("Procurar atualizações ao abrir", self, checkable=True)
        self.a_auto.setChecked(self.config.value("verificar_atualizacoes", True, type=bool))
        self.a_auto.toggled.connect(lambda v: self.config.setValue("verificar_atualizacoes", v))
        acao("Sobre", None, self.sobre)

    def _montar_tela(self):
        divisor = QSplitter(Qt.Orientation.Horizontal)
        # esquerda: foto + recorte
        esq = QWidget()
        le = QVBoxLayout(esq)
        le.setContentsMargins(6, 6, 6, 6)
        self.recorte_w = RecorteWidget()
        self.recorte_w.recorteMudou.connect(self._agendar)
        self.recorte_w.arquivoSolto.connect(self.abrir_arquivo)
        le.addWidget(self.recorte_w, 1)
        linha = QHBoxLayout()
        linha.addWidget(QLabel("Zoom do recorte"))
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setRange(100, 800)
        self.zoom.valueChanged.connect(lambda v: self.recorte_w.aplicar_zoom(v / 100) if not self._carregando else None)
        self.recorte_w.recorteMudou.connect(self._sincronizar_zoom)
        linha.addWidget(self.zoom, 1)
        b = QPushButton("Foto inteira")
        b.clicked.connect(self._recorte_maximo)
        linha.addWidget(b)
        le.addLayout(linha)
        self.info_foto = QLabel("")
        self.info_foto.setWordWrap(True)
        le.addWidget(self.info_foto)
        divisor.addWidget(esq)

        # meio: prévias
        self.abas = QTabWidget()
        self.previa_luz = ImagemWidget("A prévia aparece depois de abrir a foto.")
        self.vista3d = Vista3D()
        aba3d = QWidget()
        l3 = QVBoxLayout(aba3d)
        l3.setContentsMargins(0, 0, 0, 0)
        self.modo3d = QComboBox()
        self.modo3d.addItem("Conjunto montado", "montado")
        self.modo3d.addItem("Só a litofania", "lito")
        self.modo3d.addItem("Vista explodida", "explodido")
        self.modo3d.currentIndexChanged.connect(lambda _: self._agendar())
        l3.addWidget(self.modo3d)
        l3.addWidget(self.vista3d, 1)
        self.aba3d = aba3d
        self.abas.addTab(self.previa_luz, "Luz acesa (simulação)")
        self.abas.addTab(aba3d, "3D")
        self.abas.currentChanged.connect(lambda _: self._agendar())
        divisor.addWidget(self.abas)

        # direita: parâmetros
        dir_ = QWidget()
        ld = QVBoxLayout(dir_)
        ld.setContentsMargins(6, 6, 6, 6)
        self.formato = QComboBox()
        for fmt in (CURVA, PLANA, CILINDRO, ESFERA):
            self.formato.addItem(NOMES_FORMATO[fmt], fmt)
        self.formato.currentIndexChanged.connect(self._mudou_formato)
        f0 = QFormLayout()
        f0.addRow("Formato", self.formato)
        ld.addLayout(f0)

        g = QGroupBox("Medidas")
        f = QFormLayout(g)
        self.s_largura = _spin(20, 600, 1, 2, " mm")
        self.s_altura = _spin(20, 600, 1, 2, " mm")
        self.s_abertura = _spin(10, 300, 5, 1, "°")
        self.s_tmin = _spin(0.2, 10, 0.1, 2, " mm")
        self.s_tmax = _spin(0.3, 20, 0.1, 2, " mm")
        self.s_tmold = _spin(0.3, 20, 0.1, 2, " mm")
        self.s_borda = _spin(0, 50, 0.5, 2, " mm")
        self.c_faixa = QCheckBox("Faixa inferior lisa")
        self.s_faixa = _spin(0, 60, 0.5, 2, " mm")
        self.s_mold_inf = _spin(0, 50, 0.5, 2, " mm")
        self.s_passo = _spin(0.05, 1.0, 0.05, 2, " mm")
        self.s_diametro = _spin(20, 400, 1, 2, " mm")
        self.s_furo = _spin(5, 380, 1, 2, " mm")
        self.s_furo.setToolTip("Por onde entra a luz; a esfera fica apoiada nessa borda.")
        self.l_largura = QLabel("Comprimento do arco")
        self.l_borda = QLabel("Moldura (laterais e topo)")
        self.l_abertura = QLabel("Abertura do arco")
        f.addRow(self.l_largura, self.s_largura)
        f.addRow("Diâmetro externo", self.s_diametro)
        f.addRow("Altura", self.s_altura)
        f.addRow("Abertura de baixo", self.s_furo)
        f.addRow(self.l_abertura, self.s_abertura)
        f.addRow("Espessura no claro", self.s_tmin)
        f.addRow("Espessura no escuro", self.s_tmax)
        f.addRow("Espessura da moldura", self.s_tmold)
        f.addRow(self.l_borda, self.s_borda)
        f.addRow(self.c_faixa)
        f.addRow("Faixa inferior", self.s_faixa)
        f.addRow("Moldura acima da faixa", self.s_mold_inf)
        f.addRow("Passo da malha", self.s_passo)
        b = QPushButton("Voltar às medidas padrão")
        b.clicked.connect(self._medidas_padrao)
        f.addRow(b)
        self.f_medidas = f
        ld.addWidget(g)

        g2 = QGroupBox("Ajustes da foto")
        f2 = QFormLayout(g2)
        self.s_brilho = _spin(-1, 1, 0.02, 2, "")
        self.s_contraste = _spin(0.1, 5, 0.05, 2, "")
        self.s_gama = _spin(0.1, 10, 0.05, 2, "")
        self.s_k = _spin(0.05, 20, 0.1, 2, " /mm")
        f2.addRow("Brilho", self.s_brilho)
        f2.addRow("Contraste", self.s_contraste)
        f2.addRow("Gama", self.s_gama)
        f2.addRow("k da simulação de luz", self.s_k)
        b2 = QPushButton("Zerar ajustes")
        b2.clicked.connect(self._zerar_ajustes)
        f2.addRow(b2)
        ld.addWidget(g2)

        # ---- suporte (luminária curva) ----
        self.g_sup = QGroupBox("Suporte (base, refletor e tampa sob medida)")
        lsup = QVBoxLayout(self.g_sup)
        linha_c = QHBoxLayout()
        self.c_base = QCheckBox("Base")
        self.c_refl = QCheckBox("Refletor")
        self.c_tampa = QCheckBox("Tampa")
        for c in (self.c_base, self.c_refl, self.c_tampa):
            linha_c.addWidget(c)
        lsup.addLayout(linha_c)
        self.l_sup_motivo = QLabel("")
        self.l_sup_motivo.setWordWrap(True)
        self.l_sup_motivo.setStyleSheet("color:#e0a040")
        lsup.addWidget(self.l_sup_motivo)
        fs = QFormLayout()
        self.s_led = _spin(3, 100, 1, 1, " mm")
        self.s_folga = _spin(0, 1, 0.05, 2, " mm")
        self.s_enc_tampa = _spin(0.5, 30, 0.5, 2, " mm")
        fs.addRow("Diâmetro da placa do LED", self.s_led)
        fs.addRow("Folga dos encaixes, por lado", self.s_folga)
        fs.addRow("Encaixe da tampa", self.s_enc_tampa)
        lsup.addLayout(fs)
        self.b_avancado = QToolButton()
        self.b_avancado.setText("▸ Avançado")
        self.b_avancado.setCheckable(True)
        self.b_avancado.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.b_avancado.setStyleSheet("QToolButton{border:none}")
        lsup.addWidget(self.b_avancado)
        self.w_avancado = QWidget()
        fa = QFormLayout(self.w_avancado)
        fa.setContentsMargins(0, 0, 0, 0)
        self.s_alt_base = _spin(5, 100, 0.5, 2, " mm")
        self.s_enc_base = _spin(0.5, 50, 0.5, 2, " mm")
        self.s_janela = _spin(0.2, 3.6, 0.1, 2, " mm")
        self.s_parede = _spin(0.5, 20, 0.5, 2, " mm")
        self.s_esp_refl = _spin(0.5, 20, 0.5, 2, " mm")
        self.s_cabo_l = _spin(1, 60, 0.5, 2, " mm")
        self.s_cabo_a = _spin(1, 40, 0.5, 2, " mm")
        fa.addRow("Altura da base", self.s_alt_base)
        fa.addRow("Encaixe da litofania na base", self.s_enc_base)
        fa.addRow("Janela da tampa", self.s_janela)
        fa.addRow("Parede externa", self.s_parede)
        fa.addRow("Espessura do refletor", self.s_esp_refl)
        fa.addRow("Saída do cabo, largura", self.s_cabo_l)
        fa.addRow("Saída do cabo, altura", self.s_cabo_a)
        self.c_interruptor = QCheckBox("Furo para o botão liga/desliga")
        self.c_interruptor.setToolTip("Botão de gangorra com moldura de 21 × 15 mm, entrando por trás da base, "
                                      "do lado direito, o mais perto possível da ponta.")
        fa.addRow(self.c_interruptor)
        self.w_avancado.setVisible(False)
        self.b_avancado.toggled.connect(lambda v: (self.w_avancado.setVisible(v),
                                                   self.b_avancado.setText(("▾" if v else "▸") + " Avançado")))
        lsup.addWidget(self.w_avancado)
        ld.addWidget(self.g_sup)

        self.estado = QLabel("")
        self.estado.setWordWrap(True)
        self.estado.setTextFormat(Qt.TextFormat.RichText)
        ld.addWidget(self.estado)
        ld.addStretch(1)
        self.b_modelo = QPushButton("Gerar modelo de negócio")
        self.b_modelo.setMinimumHeight(36)
        self.b_modelo.setToolTip(modelos.DICA_100112)
        self.b_modelo.setEnabled(False)
        self.b_modelo.clicked.connect(self.gerar_modelo_negocio)
        ld.addWidget(self.b_modelo)
        self.b_exportar = QPushButton("Exportar…")
        self.b_exportar.setMinimumHeight(36)
        self.b_exportar.clicked.connect(self.exportar_dialogo)
        ld.addWidget(self.b_exportar)

        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(dir_)
        area.setMinimumWidth(330)
        divisor.addWidget(area)
        divisor.setSizes([560, 470, 330])
        self.modos = QTabWidget()
        self.modos.setDocumentMode(True)
        self.modos.addTab(divisor, "Litofania")
        self.placa = AbaPlaca()
        self.modos.addTab(self.placa, "Placa de logo")
        self.modos.currentChanged.connect(self._mudou_modo)
        self.placa.estadoMudou.connect(self._acoes_do_modo)
        self.setCentralWidget(self.modos)

        for s in (self.s_largura, self.s_altura, self.s_abertura, self.s_tmin, self.s_tmax, self.s_tmold,
                  self.s_borda, self.s_faixa, self.s_mold_inf, self.s_passo, self.s_brilho, self.s_contraste,
                  self.s_gama, self.s_k, self.s_diametro, self.s_furo, *self._spins_suporte().values()):
            s.valueChanged.connect(self._mudou_parametro)
        for c in (self.c_faixa, self.c_base, self.c_refl, self.c_tampa, self.c_interruptor):
            c.toggled.connect(self._mudou_parametro)
        self.setAcceptDrops(True)

    # ------------------------------------------------------------ modos (Litofania | Placa de logo)
    def _na_placa(self) -> bool:
        return self.modos.currentWidget() is self.placa

    def _mudou_modo(self, _=None):
        self.config.setValue("modo", self.modos.currentIndex())
        self._acoes_do_modo()

    def _acoes_do_modo(self):
        if not hasattr(self, "a_abrir"):
            return
        if self._na_placa():
            self.a_abrir.setText("Abrir logo")
            self.a_exportar.setEnabled(self.placa.b_exportar.isEnabled())
            self.a_salvar.setEnabled(self.placa.tem_conteudo())
        else:
            self.a_abrir.setText("Abrir foto")
            pode = self.cinza is not None and not self.p.erros()
            self.a_exportar.setEnabled(pode)
            self.a_salvar.setEnabled(self.cinza is not None)

    # ------------------------------------------------------------ parâmetros <-> tela
    def _spins_suporte(self) -> dict:
        return {"sup_led": self.s_led, "sup_folga": self.s_folga, "sup_encaixe_tampa": self.s_enc_tampa,
                "sup_altura_base": self.s_alt_base, "sup_encaixe_base": self.s_enc_base,
                "sup_janela": self.s_janela, "sup_parede": self.s_parede, "sup_esp_refletor": self.s_esp_refl,
                "sup_cabo_larg": self.s_cabo_l, "sup_cabo_alt": self.s_cabo_a}

    def _ler_parametros_na_tela(self):
        self._carregando = True
        p = self.p
        self.formato.setCurrentIndex(max(0, self.formato.findData(p.formato)))
        for s, v in ((self.s_largura, p.largura), (self.s_altura, p.altura), (self.s_abertura, p.abertura_graus),
                     (self.s_tmin, p.t_min), (self.s_tmax, p.t_max), (self.s_tmold, p.t_moldura),
                     (self.s_borda, p.borda), (self.s_faixa, p.faixa_inferior),
                     (self.s_mold_inf, p.moldura_inferior), (self.s_passo, p.passo),
                     (self.s_brilho, p.brilho), (self.s_contraste, p.contraste), (self.s_gama, p.gama),
                     (self.s_k, p.k_luz), (self.s_diametro, p.diametro), (self.s_furo, p.furo_base)):
            s.setValue(v)
        self.c_faixa.setChecked(p.usar_faixa)
        for k, sp in self._spins_suporte().items():
            sp.setValue(getattr(p, k))
        self.c_base.setChecked(p.sup_base)
        self.c_refl.setChecked(p.sup_refletor)
        self.c_tampa.setChecked(p.sup_tampa)
        self.c_interruptor.setChecked(p.sup_interruptor)
        self._carregando = False
        self._ajustar_visibilidade()

    def _parametros_da_tela(self) -> Parametros:
        return Parametros(
            formato=self.formato.currentData(), largura=self.s_largura.value(), altura=self.s_altura.value(),
            abertura_graus=self.s_abertura.value(), t_min=self.s_tmin.value(), t_max=self.s_tmax.value(),
            t_moldura=self.s_tmold.value(), borda=self.s_borda.value(), usar_faixa=self.c_faixa.isChecked(),
            faixa_inferior=self.s_faixa.value(), moldura_inferior=self.s_mold_inf.value(),
            passo=self.s_passo.value(), k_luz=self.s_k.value(), brilho=self.s_brilho.value(),
            contraste=self.s_contraste.value(), gama=self.s_gama.value(),
            diametro=self.s_diametro.value(), furo_base=self.s_furo.value(),
            sup_base=self.c_base.isChecked(), sup_refletor=self.c_refl.isChecked(), sup_tampa=self.c_tampa.isChecked(),
            sup_interruptor=self.c_interruptor.isChecked(),
            **{k: sp.value() for k, sp in self._spins_suporte().items()})

    def _ajustar_visibilidade(self):
        fmt = self.formato.currentData()
        curva = fmt == CURVA
        fechado = fmt in (CILINDRO, ESFERA)
        self.s_abertura.setEnabled(curva)
        self.l_largura.setText("Comprimento do arco" if curva else "Largura")
        f = self.f_medidas
        f.setRowVisible(self.s_largura, not fechado)
        f.setRowVisible(self.s_abertura, not fechado)
        f.setRowVisible(self.s_diametro, fechado)
        f.setRowVisible(self.s_altura, fmt != ESFERA)
        f.setRowVisible(self.s_furo, fmt == ESFERA)
        self.l_borda.setText({CILINDRO: "Moldura do topo", ESFERA: "Moldura em volta do polo"}.get(
            fmt, "Moldura (laterais e topo)"))
        self.c_faixa.setText("Faixa lisa na abertura" if fmt == ESFERA else "Faixa inferior lisa")
        self.c_faixa.setVisible(not curva)
        faixa = curva or self.c_faixa.isChecked()
        self.s_faixa.setEnabled(faixa)
        self.s_mold_inf.setEnabled(faixa)
        self.g_sup.setVisible(curva)
        motivo = sup.motivo_desativado(self._parametros_da_tela()) if curva else ""
        self.l_sup_motivo.setText(motivo)
        self.l_sup_motivo.setVisible(bool(motivo))
        for w in self.g_sup.findChildren(QWidget):
            if w is not self.l_sup_motivo:
                w.setEnabled(not motivo)
        self.modo3d.setEnabled(curva)

    def _mudou_formato(self):
        if not self._carregando:
            self._ajustar_visibilidade()
            self._mudou_parametro()

    def _mudou_parametro(self):
        if self._carregando:
            return
        self._ajustar_visibilidade()
        antigo = self.p.proporcao
        self.p = self._parametros_da_tela()
        if self.cinza is not None and self.recorte_w.recorte and self.p.area_util[0] > 1 and self.p.area_util[1] > 1:
            if abs(self.p.proporcao - antigo) > 1e-9:
                self.recorte_w.proporcao = self.p.proporcao
                if not self._manter_recorte:
                    self.recorte_w.definir_recorte(self.recorte_w.recorte)
        self._atualizar_estado()
        self._agendar()

    def _medidas_padrao(self):
        aj = {k: getattr(self.p, k) for k in ("brilho", "contraste", "gama", "k_luz")}
        self.p = Parametros(formato=self.p.formato, **aj)
        self._ler_parametros_na_tela()
        self._mudou_parametro()

    def _zerar_ajustes(self):
        self._carregando = True
        self.s_brilho.setValue(0)
        self.s_contraste.setValue(1)
        self.s_gama.setValue(1)
        self._carregando = False
        self._mudou_parametro()

    # ------------------------------------------------------------ foto
    def abrir_foto_dialogo(self):
        pasta = self.config.value("pasta_fotos", "")
        caminho, _ = QFileDialog.getOpenFileName(self, "Abrir foto", pasta,
                                                 "Fotos (*.jpg *.jpeg *.png *.webp);;Todos os arquivos (*)")
        if caminho:
            self.config.setValue("pasta_fotos", os.path.dirname(caminho))
            self.abrir_arquivo(caminho)

    def abrir_arquivo(self, caminho: str):
        if caminho.lower().endswith(aba_placa.EXT_PROJETO):
            self.modos.setCurrentWidget(self.placa)
            self.placa.abrir_projeto(caminho)
            return
        if caminho.lower().endswith(projeto_mod.EXTENSAO):
            self.modos.setCurrentIndex(0)
            self.abrir_projeto(caminho)
            return
        if self._na_placa():
            self.placa.abrir_arquivo(caminho)
            return
        if not caminho.lower().endswith(FORMATOS_ACEITOS):
            QMessageBox.warning(self, NOME_APP, "Formato não suportado. Use JPG, PNG ou WEBP.")
            return
        try:
            with open(caminho, "rb") as f:
                dados = f.read()
            self._carregar_foto(dados, os.path.basename(caminho), None)
            self.foto_caminho = caminho
            self.caminho_projeto = ""
            self.nome_saida = os.path.splitext(os.path.basename(caminho))[0]
        except (OSError, ErroImagem) as exc:
            QMessageBox.critical(self, NOME_APP, f"Não consegui abrir a foto:\n{exc}")

    def _carregar_foto(self, dados: bytes, nome: str, recorte: Recorte | None):
        cinza, rgb = abrir_bytes(dados)
        self.foto_bytes, self.foto_nome, self.cinza, self.rgb = dados, nome, cinza, rgb
        h, w = cinza.shape
        r = recorte or recorte_maximo(w, h, self.p.proporcao)
        self.recorte_w.definir_foto(rgb, ajustar_recorte(r, w, h, self.p.proporcao), self.p.proporcao)
        self.info_foto.setText(f"{nome} — {w} × {h} pixels")
        self._sincronizar_zoom()
        self._atualizar_estado()
        self.atualizar_previas()

    def _recorte_maximo(self):
        if self.cinza is not None:
            h, w = self.cinza.shape
            self.recorte_w.definir_recorte(recorte_maximo(w, h, self.p.proporcao))

    def _sincronizar_zoom(self):
        self._carregando = True
        self.zoom.setValue(int(round(self.recorte_w.zoom() * 100)))
        self._carregando = False

    # ------------------------------------------------------------ prévias e estado
    def _agendar(self):
        self._atualizar_estado()
        self._timer.start()

    def atualizar_previas(self):
        if self.cinza is None or not self.recorte_w.recorte or self.p.erros():
            return
        mapa = mapa_espessura(self.cinza, self.recorte_w.recorte, self.p)
        self._avisos_mapa = mapa.avisos
        self._calcular_suporte_previa()
        prev = previa_luz_bgr(mapa.T, self.p)
        legenda = "Simulação: exp(−k·(T − Tmín)), k estimado, não medido no seu filamento"
        cob = self._tampa_cobre()
        if cob > 0:
            # faixa do topo escondida dentro da tampa (só na tela; o PNG exportado não leva)
            linhas = int(round(self.p.sup_encaixe_tampa / self.p.passo))
            prev = prev.copy()
            topo = prev[:linhas].astype(np.float32)
            laranja = np.array([40, 120, 224], np.float32)
            prev[:linhas] = (topo * 0.45 + laranja * 0.55).astype(np.uint8)
            prev[:linhas, ::12] = (prev[:linhas, ::12] * 0.5).astype(np.uint8)
            legenda += f"\nFaixa laranja: {cob:.1f} mm do topo da imagem ficam dentro da tampa"
        self.previa_luz.definir(qimage_bgr(prev), legenda)
        if self.abas.currentWidget() is self.aba3d:
            self.vista3d.definir(self._cena_3d(mapa.T))
        self._atualizar_estado()

    def _tampa_cobre(self) -> float:
        p = self.p
        if p.formato != CURVA or not p.sup_tampa or sup.motivo_desativado(p) or sup.erros_suporte(p):
            return 0.0
        return sup.faixa_coberta_pela_tampa(p)

    def _calcular_suporte_previa(self):
        """Peças leves para a tela + medidas e avisos (mesmas fórmulas da exportação)."""
        p = self.p
        self._sup_prev = None
        self._sup_ver = None
        if p.formato != CURVA or p.erros() or sup.motivo_desativado(p) or sup.erros_suporte(p):
            return
        try:
            self._sup_prev = sup.gerar_pecas(p, sup.SEG_CIRCULO_PREVIA, todas=True)
            if pecas_marcadas(p):
                q = Parametros(**p.para_dict())
                pecas = sup.gerar_pecas(q, sup.SEG_CIRCULO_PREVIA)
                self._sup_ver = sup.verificar_suporte(q, pecas)
        except Exception:  # noqa: BLE001
            self._sup_prev = None

    def _cena_3d(self, T):
        p = self.p
        lito = malha_reduzida(T, p, 100)
        modo = self.modo3d.currentData() if p.formato == CURVA else "lito"
        pc = self._sup_prev
        if modo == "lito" or pc is None:
            return lito
        c = pc.cotas
        expl = modo == "explodido"
        cena = [(type(lito)(lito.V + [0, 0, c.z_lito + (12 if expl else 0)], lito.F), QColor(244, 239, 230))]
        for nome, peca, cor, desl in (("base", pc.base_montada, QColor(176, 130, 96), (0, 0, -20)),
                                      ("refletor", pc.refletor_montado, QColor(205, 205, 205), (0, 45, 12)),
                                      ("tampa", pc.tampa_montada, QColor(176, 130, 96), (0, 0, 45))):
            if peca is None or not getattr(p, f"sup_{nome}"):
                continue
            m = sup.malha_de(peca)
            if expl:
                m = type(m)(m.V + np.array(desl, float), m.F)
            cena.append((m, cor))
        return cena

    def _atualizar_estado(self):
        p = self.p
        linhas = []
        erros = p.erros()
        if erros:
            linhas += [f"<span style='color:#e0574a'>✖ {e}</span>" for e in erros]
        else:
            w, h = p.area_util
            linhas.append(f"Área útil da imagem: <b>{w:.1f} × {h:.1f} mm</b>")
            x, y, z = p.dimensoes_esperadas()
            ate = "até " if p.formato == ESFERA else ""
            linhas.append(f"Peça: {ate}{x:.2f} × {y:.2f} × {z:.2f} mm (X × Y × Z)")
            if p.formato in (CURVA, CILINDRO, ESFERA):
                linhas.append(f"Raio externo {p.raio_externo:.2f} mm, interno {p.raio_interno:.2f} mm")
            if p.fechado:
                linhas.append("A imagem dá a volta inteira; a emenda fica atrás.")
            for a in p.avisos_formato():
                linhas.append(f"<span style='color:#e0a040'>⚠ {a}</span>")
            mb = p.tamanho_stl_bytes / 1e6
            linhas.append(f"Malha: {p.n_triangulos:,} triângulos, STL ≈ {mb:.0f} MB".replace(",", "."))
            pw, ph = p.pixels_necessarios()
            r = self.recorte_w.recorte
            if r is not None:
                cor = "#e0a040" if (r.w < pw * 0.98 or r.h < ph * 0.98) else "#9fc85a"
                linhas.append(f"<span style='color:{cor}'>Recorte: {r.w:.0f} × {r.h:.0f} px "
                              f"(ideal ≥ {pw} × {ph})</span>")
            linhas += self._linhas_suporte()
            for a in getattr(self, "_avisos_mapa", []):
                if not a.startswith("O recorte tem"):
                    linhas.append(f"<span style='color:#e0a040'>⚠ {a}</span>")
        self.estado.setText("<br>".join(linhas))
        cob = self._tampa_cobre() if not erros else 0.0
        self.recorte_w.fracao_coberta = cob / p.area_util[1] if cob > 0 else 0.0
        self.recorte_w.update()
        pode = self.cinza is not None and not erros
        self.b_exportar.setEnabled(pode)
        self.b_modelo.setEnabled(self.cinza is not None)
        self._acoes_do_modo()

    def _linhas_suporte(self) -> list[str]:
        p = self.p
        if p.formato != CURVA:
            return []
        motivo = sup.motivo_desativado(p)
        if motivo:
            return [f"<span style='color:#e0a040'>Suporte desativado: {motivo}</span>"]
        marcadas = pecas_marcadas(p)
        if not marcadas:
            return ["Suporte: nenhuma peça marcada."]
        erros = sup.erros_suporte(p)
        if erros:
            return [f"<span style='color:#e0574a'>✖ Suporte não será gerado: {e}</span>" for e in erros] + \
                ["<span style='color:#9a9a92'>A litofania continua podendo ser exportada.</span>"]
        linhas = ["<b>Suporte</b>"]
        pc = getattr(self, "_sup_prev", None)
        if pc is not None:
            for nome, peca in (("Base", pc.base), ("Refletor", pc.refletor), ("Tampa", pc.tampa)):
                if nome.lower() in marcadas and peca is not None:
                    b = peca.bounding_box()
                    linhas.append(f"{nome}: {b[3] - b[0]:.2f} × {b[4] - b[1]:.2f} × {b[5] - b[2]:.2f} mm")
            linhas.append(f"Altura montada: <b>{pc.cotas.altura_total:.1f} mm</b>")
        ver = getattr(self, "_sup_ver", None)
        if ver is not None:
            for prob in ver.problemas:
                linhas.append(f"<span style='color:#e0574a'>✖ {prob}</span>")
            for a in ver.avisos:
                linhas.append(f"<span style='color:#e0a040'>⚠ {a}</span>")
        return linhas

    # ------------------------------------------------------------ projeto
    def salvar_projeto(self):
        if self.cinza is None:
            return
        sugestao = self.caminho_projeto or os.path.join(
            self.config.value("pasta_projetos", ""), nome_seguro(self.nome_saida or "projeto") + projeto_mod.EXTENSAO)
        caminho, _ = QFileDialog.getSaveFileName(self, "Salvar projeto", sugestao,
                                                 f"Projeto de litofania (*{projeto_mod.EXTENSAO})")
        if not caminho:
            return
        if not caminho.lower().endswith(projeto_mod.EXTENSAO):
            caminho += projeto_mod.EXTENSAO
        try:
            projeto_mod.salvar(caminho, projeto_mod.Projeto(self.foto_bytes, self.foto_nome, self.recorte_w.recorte,
                                                            self.p, self.nome_saida))
            self.caminho_projeto = caminho
            self.config.setValue("pasta_projetos", os.path.dirname(caminho))
            self.statusBar().showMessage(f"Projeto salvo em {caminho}", 6000)
        except OSError as exc:
            QMessageBox.critical(self, NOME_APP, f"Não consegui salvar o projeto:\n{exc}")

    def abrir_projeto_dialogo(self):
        caminho, _ = QFileDialog.getOpenFileName(self, "Abrir projeto", self.config.value("pasta_projetos", ""),
                                                 f"Projetos (*{projeto_mod.EXTENSAO} *{aba_placa.EXT_PROJETO});;"
                                                 f"Projeto de litofania (*{projeto_mod.EXTENSAO});;"
                                                 f"Projeto de placa de logo (*{aba_placa.EXT_PROJETO})")
        if caminho:
            self.abrir_arquivo(caminho)

    def abrir_projeto(self, caminho: str):
        try:
            pr = projeto_mod.abrir(caminho)
            self.p = pr.parametros
            self._ler_parametros_na_tela()
            self._carregar_foto(pr.foto_bytes, pr.foto_nome, pr.recorte)
            self.nome_saida = pr.nome_saida or os.path.splitext(pr.foto_nome)[0]
            self.caminho_projeto = caminho
            self.foto_caminho = ""
            self.config.setValue("pasta_projetos", os.path.dirname(caminho))
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, NOME_APP, f"Não consegui abrir o projeto:\n{exc}")

    # ------------------------------------------------------------ exportação
    def exportar_dialogo(self):
        if self.cinza is None or self.p.erros():
            return
        base = self.config.value("pasta_saida", "") or pasta_padrao_litofanias()
        dlg = DialogoSalvarEm(self, "Exportar litofania", self.nome_saida or "foto", base)
        if dlg.exec() != DialogoSalvarEm.DialogCode.Accepted:
            return
        self.nome_saida = dlg.nome()
        self.config.setValue("pasta_saida", dlg.e_pasta.text().strip())
        pasta = dlg.pasta_final()
        existentes = [a for a in arquivos_saida(self.nome_saida, self.p) if os.path.exists(os.path.join(pasta, a))]
        if existentes:
            r = QMessageBox.question(self, "Sobrescrever?",
                                     "Estes arquivos já existem e serão substituídos:\n\n" + "\n".join(existentes)
                                     + f"\n\nPasta: {pasta}")
            if r != QMessageBox.StandardButton.Yes:
                return
        self._iniciar_exportacao(pasta)

    # ------------------------------------------------------------ modelo de negócio (0.4.3)
    def _aplicar_medidas(self, novo: Parametros, manter_recorte: bool):
        """Aplica um conjunto inteiro de medidas de uma vez, como "Voltar às medidas padrão"."""
        self.p = novo
        self._ler_parametros_na_tela()
        self._manter_recorte = manter_recorte
        try:
            self._mudou_parametro()
        finally:
            self._manter_recorte = False

    def _perguntar_sobrescrever(self, pasta: str, p: Parametros) -> bool:
        existentes = [a for a in arquivos_saida(self.nome_saida, p) if os.path.exists(os.path.join(pasta, a))]
        if not existentes:
            return True
        r = QMessageBox.question(self, "Sobrescrever?",
                                 "Estes arquivos já existem e serão substituídos:\n\n" + "\n".join(existentes)
                                 + f"\n\nPasta: {pasta}")
        return r == QMessageBox.StandardButton.Yes

    def gerar_modelo_negocio(self):
        """Aplica as medidas do produto 100112 e exporta as 4 peças (tudo ou nada)."""
        if self.cinza is None:
            return
        modelo = modelos.MODELO_100112
        novo = modelo.aplicar(self.p)
        pend = self._modelo_pendente
        self._modelo_pendente = None
        if pend is not None and self.p == novo:
            pasta = pend          # segundo clique depois de conferir o recorte: exporta direto
        else:
            base = self.config.value("pasta_saida", "") or pasta_padrao_litofanias()
            dlg = DialogoSalvarEm(self, f"Gerar modelo de negócio {modelo.codigo}", self.nome_saida or "foto",
                                  base)
            if dlg.exec() != DialogoSalvarEm.DialogCode.Accepted:
                return            # cancelar não muda nada
            self.nome_saida = dlg.nome()
            self.config.setValue("pasta_saida", dlg.e_pasta.text().strip())
            pasta = dlg.pasta_final()
            if not modelos.mesma_proporcao(self.p, novo):
                self._aplicar_medidas(novo, manter_recorte=False)
                self._modelo_pendente = pasta
                QMessageBox.information(
                    self, "Confira o recorte",
                    f"As medidas do produto {modelo.codigo} foram aplicadas e a proporção da imagem mudou, "
                    "então o recorte foi ajustado.\n\nConfira o recorte na foto e clique de novo em "
                    "\"Gerar modelo de negócio\" para exportar.")
                return
            self._aplicar_medidas(novo, manter_recorte=True)
        if not self._perguntar_sobrescrever(pasta, self.p):
            return
        self._iniciar_exportacao(pasta, modelo.rotulo)

    def _iniciar_exportacao(self, pasta: str, modelo_de_negocio: str = ""):
        mb = self.p.tamanho_stl_bytes / 1e6
        self._dlg = QProgressDialog(f"Gerando a peça (STL ≈ {mb:.0f} MB)…", "Cancelar", 0, 1000, self)
        self._dlg.setWindowTitle("Exportar")
        self._dlg.setWindowModality(Qt.WindowModality.WindowModal)
        self._dlg.setMinimumDuration(0)
        self._dlg.setAutoClose(False)
        self._dlg.setAutoReset(False)
        self._dlg.setValue(0)
        args = (self.cinza, Recorte(**self.recorte_w.recorte.para_dict()), Parametros(**self.p.para_dict()),
                pasta, self.nome_saida, self.foto_nome)
        self._thread = QThread(self)
        self._trab = TrabalhoExportar(args, {"modelo_de_negocio": modelo_de_negocio} if modelo_de_negocio else None)
        self._trab.moveToThread(self._thread)
        self._thread.started.connect(self._trab.rodar)
        self._trab.progresso.connect(self._progresso)   # método do QObject da janela => chamada na thread da UI
        self._trab.terminou.connect(self._exportou)
        self._trab.falhou.connect(self._falhou)
        self._dlg.canceled.connect(lambda: setattr(self._trab, "cancelar", True))
        self._thread.start()

    def _progresso(self, v: int, msg: str):
        self._dlg.setValue(v)
        self._dlg.setLabelText(msg)

    def _encerrar_thread(self):
        self._thread.quit()
        self._thread.wait()
        self._dlg.close()

    def _exportou(self, res):
        self._encerrar_thread()
        v = res.info["verificacao"]
        msg = (f"Peça exportada em:\n{res.pasta}\n\n"
               + "\n".join(os.path.basename(a) for a in res.arquivos)
               + f"\n\nDimensões: {' × '.join(f'{x:.2f}' for x in v['dimensoes_mm'])} mm"
               + f"\nVolume: {v['volume_cm3']:.2f} cm³\nMalha fechada: sim")
        if res.suporte_gravado:
            msg += f"\nAltura montada: {res.info['suporte']['altura_montada_mm']:.1f} mm"
        if res.avisos:
            msg += "\n\nAvisos:\n- " + "\n- ".join(res.avisos)
        QMessageBox.information(self, "Exportado", msg)

    def _falhou(self, msg: str):
        self._encerrar_thread()
        if msg == "__cancelado__":
            self.statusBar().showMessage("Exportação cancelada. Nada foi gravado.", 6000)
            return
        QMessageBox.critical(self, "Não exportado", msg)

    # ------------------------------------------------------------ atualização
    def verificar_atualizacao(self, manual: bool):
        def tarefa():
            try:
                self._sinais.encontrada.emit(atualizador.verificar(), manual)
            except Exception as exc:  # noqa: BLE001  (sem internet, GitHub fora etc.)
                self._sinais.erro.emit(str(exc), manual)
        threading.Thread(target=tarefa, daemon=True).start()

    def _atualizacao_erro(self, msg: str, manual: bool):
        if manual:
            QMessageBox.warning(self, "Atualizações", f"Não consegui consultar as atualizações.\n\n{msg}")

    def _atualizacao_encontrada(self, nova, manual: bool):
        if nova is None:
            if manual:
                caixa = QMessageBox(self)
                caixa.setWindowTitle("Atualizações")
                caixa.setText(f"Você já está na versão mais recente ({__version__}).")
                auto = QCheckBox("Procurar atualizações ao abrir o programa")
                auto.setChecked(self.a_auto.isChecked())
                auto.toggled.connect(self.a_auto.setChecked)
                caixa.setCheckBox(auto)
                caixa.exec()
            return
        texto = (f"<b>Nova versão disponível: {nova.versao}</b> (você tem a {__version__}).<br><br>"
                 + (nova.notas.replace("\n", "<br>")[:1500] + "<br><br>" if nova.notas else "")
                 + ("Baixar e instalar agora? O programa fecha e reabre sozinho. "
                    "Salve o projeto antes, se precisar." if atualizador.pode_instalar_sozinho()
                    else f"Baixe o instalador em:<br>{nova.pagina}"))
        if not atualizador.pode_instalar_sozinho():
            QMessageBox.information(self, "Atualização", texto)
            return
        r = QMessageBox.question(self, "Atualização", texto)
        if r != QMessageBox.StandardButton.Yes:
            return
        self._cancelar_download = False
        self._dlg_atual = QProgressDialog(f"Baixando a versão {nova.versao}…", "Cancelar", 0, 1000, self)
        self._dlg_atual.setWindowTitle("Atualização")
        self._dlg_atual.setWindowModality(Qt.WindowModality.WindowModal)
        self._dlg_atual.setMinimumDuration(0)
        self._dlg_atual.setAutoClose(False)
        self._dlg_atual.setAutoReset(False)
        self._dlg_atual.canceled.connect(lambda: setattr(self, "_cancelar_download", True))

        def tarefa():
            try:
                caminho = atualizador.baixar(nova, lambda f: self._sinais.progresso.emit(int(f * 1000)),
                                             lambda: self._cancelar_download)
                self._sinais.baixou.emit(caminho)
            except InterruptedError:
                self._sinais.falhou_download.emit("")
            except Exception as exc:  # noqa: BLE001
                self._sinais.falhou_download.emit(str(exc))
        threading.Thread(target=tarefa, daemon=True).start()

    def _atualizacao_falhou(self, msg: str):
        if self._dlg_atual:
            self._dlg_atual.close()
            self._dlg_atual = None
        if msg:
            QMessageBox.warning(self, "Atualização", f"O download falhou:\n{msg}")

    def _atualizacao_baixada(self, caminho: str):
        if self._dlg_atual:
            self._dlg_atual.close()
            self._dlg_atual = None
        try:
            atualizador.rodar_instalador(caminho)
        except OSError as exc:
            QMessageBox.warning(self, "Atualização", f"Não consegui abrir o instalador:\n{exc}")
            return
        from PySide6.QtWidgets import QApplication
        QApplication.quit()

    # ------------------------------------------------------------ Claude Desktop (MCP)
    def configurar_claude(self):
        from .. import claude_desktop as cd
        caminho = cd.caminho_config()
        ja = caminho and cd.esta_configurado(caminho)
        caixa = QMessageBox(self)
        caixa.setWindowTitle("Usar pelo Claude (MCP)")
        caixa.setTextFormat(Qt.TextFormat.RichText)
        caixa.setText(
            "O programa traz um servidor MCP local. No <b>Claude Desktop</b>, as conversas (por exemplo, no "
            "projeto MasterPrinted 3D) passam a ter as ferramentas <i>placa_logo_analisar</i>, "
            "<i>placa_logo_gerar</i> e <i>litofania_gerar</i>.<br><br>"
            "O Claude manda só o caminho do arquivo e as escolhas; o cálculo roda aqui e volta um resumo curto "
            "(medidas, trocas de filamento, arquivos). A imagem do cliente não sai do computador.<br><br>"
            + ("<b>Já está configurado.</b>" if ja else
               "Clique em <b>Adicionar ao Claude Desktop</b> e depois feche e abra o Claude Desktop.")
            + f"<br><br>Arquivo: {caminho or '(não encontrado)'}")
        caixa.setDetailedText(cd.trecho_json())
        b_add = caixa.addButton("Adicionar ao Claude Desktop", QMessageBox.ButtonRole.AcceptRole)
        b_copiar = caixa.addButton("Copiar configuração", QMessageBox.ButtonRole.ActionRole)
        caixa.addButton(QMessageBox.StandardButton.Close)
        caixa.exec()
        if caixa.clickedButton() is b_copiar:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(cd.trecho_json())
            self.statusBar().showMessage("Configuração copiada.", 5000)
        elif caixa.clickedButton() is b_add:
            try:
                arq = cd.adicionar(caminho)
                QMessageBox.information(self, "Claude (MCP)",
                                        f"Pronto. Feche o Claude Desktop (inclusive na bandeja) e abra de novo.\n\n"
                                        f"Arquivo: {arq}\nCópia do anterior: {arq}.bak")
            except Exception as exc:  # noqa: BLE001
                QMessageBox.critical(self, "Claude (MCP)", f"Não consegui alterar a configuração:\n{exc}\n\n"
                                     "Use \"Copiar configuração\" e cole no arquivo à mão.")

    # ------------------------------------------------------------ outros
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        urls = ev.mimeData().urls()
        if urls:
            self.abrir_arquivo(urls[0].toLocalFile())

    def sobre(self):
        QMessageBox.about(self, f"Sobre o {NOME_APP}",
                          f"<b>{NOME_APP} {__version__}</b><br>Senembi T-Labs<br><br>"
                          "Transforma uma foto em litofania (STL) e um logo em placa de 2 ou 3 cores "
                          "com suporte, para impressão 3D.<br>"
                          "Funciona sem internet: as fotos não saem do computador. A única consulta à "
                          "internet é a busca de atualizações (só leitura, pode ser desligada).<br><br>"
                          "Bibliotecas: Qt for Python/PySide6 (LGPLv3), NumPy (BSD), OpenCV (Apache 2.0), "
                          "Pillow (MIT-CMU), manifold3d (Apache 2.0).")
