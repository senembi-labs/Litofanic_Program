"""Widgets de desenho: recorte sobre a foto, imagem ajustada e vista 3D leve."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ..nucleo.imagem import Recorte, ajustar_recorte
from ..nucleo.malha import Malha

FUNDO = QColor("#1c1d1b")
LIMA = QColor("#a6d83c")


def qimage_rgb(rgb: np.ndarray) -> QImage:
    h, w, _ = rgb.shape
    rgb = np.ascontiguousarray(rgb)
    return QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


def qimage_bgr(bgr: np.ndarray) -> QImage:
    return qimage_rgb(bgr[:, :, ::-1])


class RecorteWidget(QWidget):
    """Foto com o retângulo de recorte. Arrastar move, roda do mouse dá zoom (proporção travada)."""
    recorteMudou = Signal()
    arquivoSolto = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(360, 260)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.img: QImage | None = None
        self.tam = (0, 0)
        self.recorte: Recorte | None = None
        self.proporcao = 87 / 146
        self.fracao_coberta = 0.0   # parte de cima do recorte que a tampa esconde (0..1)
        self._arrasto = None

    # ----- dados -----
    def definir_foto(self, rgb: np.ndarray, recorte: Recorte, proporcao: float):
        self.img = qimage_rgb(rgb)
        self.tam = (rgb.shape[1], rgb.shape[0])
        self.proporcao = proporcao
        self.recorte = recorte
        self.update()

    def definir_recorte(self, r: Recorte):
        self.recorte = ajustar_recorte(r, *self.tam, self.proporcao)
        self.update()
        self.recorteMudou.emit()

    def zoom(self) -> float:
        """1 = maior recorte possível; 2 = metade da largura, etc."""
        if not self.recorte:
            return 1.0
        from ..nucleo.imagem import recorte_maximo
        return recorte_maximo(*self.tam, self.proporcao).w / self.recorte.w

    def aplicar_zoom(self, z: float, centro_img: tuple[float, float] | None = None):
        if not self.recorte:
            return
        from ..nucleo.imagem import recorte_maximo
        z = min(max(z, 1.0), 20.0)
        r = self.recorte
        w = recorte_maximo(*self.tam, self.proporcao).w / z
        h = w * self.proporcao
        cx, cy = centro_img if centro_img else (r.x0 + r.w / 2, r.y0 + r.h / 2)
        # mantém o ponto sob o cursor no mesmo lugar relativo
        fx = (cx - r.x0) / r.w if r.w else 0.5
        fy = (cy - r.y0) / r.h if r.h else 0.5
        self.definir_recorte(Recorte(cx - fx * w, cy - fy * h, w, h))

    # ----- geometria de tela -----
    def _escala(self):
        w, h = self.tam
        if not w:
            return 1.0, 0.0, 0.0
        e = min(self.width() / w, self.height() / h)
        return e, (self.width() - w * e) / 2, (self.height() - h * e) / 2

    def _para_img(self, pos: QPointF):
        e, ox, oy = self._escala()
        return (pos.x() - ox) / e, (pos.y() - oy) / e

    # ----- pintura -----
    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), FUNDO)
        if self.img is None:
            p.setPen(QColor("#9a9a92"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       "Arraste a foto para cá\nou clique em “Abrir foto”\n\nJPG, PNG ou WEBP")
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        e, ox, oy = self._escala()
        alvo = QRectF(ox, oy, self.tam[0] * e, self.tam[1] * e)
        p.drawImage(alvo, self.img)
        if self.recorte:
            r = self.recorte
            rr = QRectF(ox + r.x0 * e, oy + r.y0 * e, r.w * e, r.h * e)
            caminho = QPainterPath()
            caminho.addRect(alvo)
            dentro = QPainterPath()
            dentro.addRect(rr)
            p.fillPath(caminho.subtracted(dentro), QColor(0, 0, 0, 150))
            if self.fracao_coberta > 0:
                faixa = QRectF(rr.left(), rr.top(), rr.width(), rr.height() * self.fracao_coberta)
                p.fillRect(faixa, QBrush(QColor(224, 120, 40, 150), Qt.BrushStyle.SolidPattern))
                p.fillRect(faixa, QBrush(QColor(0, 0, 0, 120), Qt.BrushStyle.BDiagPattern))
            p.setPen(QPen(LIMA, 2))
            p.drawRect(rr)
            p.setPen(QPen(QColor(166, 216, 60, 90), 1, Qt.PenStyle.DashLine))
            for i in (1, 2):
                p.drawLine(QPointF(rr.left() + rr.width() * i / 3, rr.top()),
                           QPointF(rr.left() + rr.width() * i / 3, rr.bottom()))
                p.drawLine(QPointF(rr.left(), rr.top() + rr.height() * i / 3),
                           QPointF(rr.right(), rr.top() + rr.height() * i / 3))

    # ----- mouse -----
    def mousePressEvent(self, ev):
        if self.recorte and ev.button() == Qt.MouseButton.LeftButton:
            self._arrasto = (self._para_img(ev.position()), (self.recorte.x0, self.recorte.y0))
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, ev):
        if self._arrasto and self.recorte:
            (x0, y0), (rx, ry) = self._arrasto
            x, y = self._para_img(ev.position())
            r = self.recorte
            self.definir_recorte(Recorte(rx + x - x0, ry + y - y0, r.w, r.h))
        elif self.recorte:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseReleaseEvent(self, ev):
        self._arrasto = None
        self.setCursor(Qt.CursorShape.OpenHandCursor if self.recorte else Qt.CursorShape.ArrowCursor)

    def wheelEvent(self, ev):
        if not self.recorte:
            return
        fator = 1.1 ** (ev.angleDelta().y() / 120)
        self.aplicar_zoom(self.zoom() * fator, self._para_img(ev.position()))

    # ----- arrastar arquivo -----
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        urls = ev.mimeData().urls()
        if urls:
            self.arquivoSolto.emit(urls[0].toLocalFile())


class ImagemWidget(QWidget):
    """Mostra uma imagem inteira, centrada, mantendo a proporção."""

    def __init__(self, texto_vazio: str = "", parent=None):
        super().__init__(parent)
        self.img: QImage | None = None
        self.texto_vazio = texto_vazio
        self.legenda = ""
        self.setMinimumSize(240, 160)

    def definir(self, img: QImage | None, legenda: str = ""):
        self.img = img
        self.legenda = legenda
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0e0e0d"))
        if self.img is None:
            p.setPen(QColor("#9a9a92"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.texto_vazio)
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        margem = 24 if self.legenda else 8
        w, h = self.img.width(), self.img.height()
        e = min((self.width() - 16) / w, (self.height() - margem - 8) / h)
        alvo = QRectF((self.width() - w * e) / 2, max(8.0, (self.height() - margem - h * e) / 2), w * e, h * e)
        p.drawImage(alvo, self.img)
        if self.legenda:
            p.setPen(QColor("#c8c8bf"))
            p.drawText(QRectF(0, self.height() - margem, self.width(), margem),
                       Qt.AlignmentFlag.AlignCenter, self.legenda)


class Vista3D(QWidget):
    """Prévia 3D em software (QPainter, algoritmo do pintor). Arrastar gira, roda dá zoom."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(240, 200)
        self.malhas: list[tuple[Malha, QColor]] = []
        self.yaw, self.pitch, self.dist = -25.0, 15.0, 1.0
        self._ult = None
        self._centro = np.zeros(3)
        self._raio = 1.0

    def definir(self, malhas):
        """malhas: Malha, None ou lista de (Malha, QColor)."""
        if malhas is None:
            malhas = []
        elif isinstance(malhas, Malha):
            malhas = [(malhas, QColor(244, 239, 230))]
        self.malhas = malhas
        if malhas:
            V = np.vstack([m.V for m, _ in malhas])
            lo, hi = V.min(0), V.max(0)
            self._centro = (lo + hi) / 2
            self._raio = float(np.linalg.norm(hi - lo) / 2) or 1.0
        self.update()

    def mousePressEvent(self, ev):
        self._ult = ev.position()

    def mouseMoveEvent(self, ev):
        if self._ult is not None:
            d = ev.position() - self._ult
            self._ult = ev.position()
            self.yaw += d.x() * 0.5
            self.pitch = max(-89.0, min(89.0, self.pitch + d.y() * 0.5))
            self.update()

    def mouseReleaseEvent(self, ev):
        self._ult = None

    def wheelEvent(self, ev):
        self.dist = max(0.3, min(4.0, self.dist * 0.9 ** (ev.angleDelta().y() / 120)))
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#26272a"))
        p.setPen(QColor("#9a9a92"))
        p.drawText(QRectF(8, 4, self.width() - 16, 20), Qt.AlignmentFlag.AlignLeft,
                   "Vista de fora (−Y). Arraste para girar, roda para zoom.")
        if not self.malhas:
            return
        a, b = math.radians(self.yaw), math.radians(self.pitch)
        Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        Rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
        R = (Rx @ Rz).T
        tris, cores_idx, paletas = [], [], []
        for k, (malha, cor) in enumerate(self.malhas):
            P = (malha.V - self._centro) @ R      # x tela = X, profundidade = Y, y tela = -Z
            tris.append(P[malha.F])
            cores_idx.append(np.full(len(malha.F), k))
            paletas.append([QColor(int(cor.red() * j / 31), int(cor.green() * j / 31), int(cor.blue() * j / 31))
                            for j in range(32)])
        tri = np.concatenate(tris)
        qual = np.concatenate(cores_idx)
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        frente = n[:, 1] < 0             # normal virada para a câmera (que está em -Y)
        tri, n, qual = tri[frente], n[frente], qual[frente]
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        luz = np.array([-0.35, -0.8, 0.5])
        luz /= np.linalg.norm(luz)
        s = np.clip(n @ luz, 0, 1) * 0.75 + 0.25
        ordem = np.argsort(-tri[:, :, 1].mean(1))   # mais longe primeiro
        e = min(self.width(), self.height()) / (2.3 * self._raio * self.dist)
        cx, cy = self.width() / 2, self.height() / 2 + 8
        xs = cx + tri[:, :, 0] * e
        ys = cy - tri[:, :, 2] * e
        niveis = np.clip((s * 31).astype(int), 0, 31)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.setPen(Qt.PenStyle.NoPen)
        for i in ordem:
            p.setBrush(QBrush(paletas[qual[i]][niveis[i]]))
            p.drawPolygon(QPolygonF([QPointF(xs[i, 0], ys[i, 0]), QPointF(xs[i, 1], ys[i, 1]),
                                     QPointF(xs[i, 2], ys[i, 2])]))
