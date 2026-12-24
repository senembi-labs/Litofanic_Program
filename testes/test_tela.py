"""A janela abre (sem tela) e a aba Placa de logo calcula um logo de ponta a ponta."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

LOGO = os.path.join(os.path.dirname(__file__), "dados", "logo", "seu_logo_arte.png")


@pytest.fixture(scope="module")
def app():
    from PySide6.QtCore import QSettings
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    QSettings("Senembi", "Litofania").setValue("verificar_atualizacoes", False)
    return a


def test_aba_placa_calcula(app):
    from litofania.ui.janela import JanelaPrincipal
    j = JanelaPrincipal()
    j.modos.setCurrentWidget(j.placa)
    assert j.a_abrir.text() == "Abrir logo"
    a = j.placa
    a._novo_texto()
    a.e_texto.setText("Adega do Zé")
    a._editou_texto()
    assert [e.tipo for e in a.elementos] == ["texto"]
    a.abrir_arquivo(LOGO)
    assert [e.tipo for e in a.elementos] == ["texto", "logo"]
    t = time.time()
    while time.time() - t < 60 and (j.placa.res is None or j.placa._timer.isActive()):
        app.processEvents()
        time.sleep(0.02)
    assert j.placa.res is not None and j.placa.res.ok
    assert "Trocar filamento em Z 4,0 e 5,6" in j.placa.l_estado.text()
    assert j.placa.b_exportar.isEnabled()
    j.modos.setCurrentIndex(0)
    assert j.a_abrir.text() == "Abrir foto"
    j.close()
