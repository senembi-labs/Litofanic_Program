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


IMG = os.path.join(os.path.dirname(__file__), "dados", "imagem_teste.png")


def _janela_com_foto(monkeypatch, aceitar: bool, tmp_path):
    from litofania.ui import janela as jm
    j = jm.JanelaPrincipal()
    j.abrir_arquivo(IMG)
    chamadas = {"exportar": [], "avisos": []}
    monkeypatch.setattr(jm.DialogoSalvarEm, "exec",
                        lambda self: jm.DialogoSalvarEm.DialogCode.Accepted if aceitar
                        else jm.DialogoSalvarEm.DialogCode.Rejected)
    monkeypatch.setattr(jm.DialogoSalvarEm, "pasta_final", lambda self: str(tmp_path))
    monkeypatch.setattr(jm.QMessageBox, "information", lambda *a, **k: chamadas["avisos"].append(a))
    monkeypatch.setattr(jm.JanelaPrincipal, "_iniciar_exportacao",
                        lambda self, pasta, modelo="": chamadas["exportar"].append((pasta, modelo)))
    return j, chamadas


def test_modelo_negocio_cancelar_nao_muda_nada(app, monkeypatch, tmp_path):
    j, ch = _janela_com_foto(monkeypatch, False, tmp_path)
    assert j.b_modelo.isEnabled() and j.b_modelo.toolTip().startswith("Luminária 100112")
    antes, rec = j._parametros_da_tela(), j.recorte_w.recorte.para_dict()
    j.gerar_modelo_negocio()
    assert j._parametros_da_tela() == antes and j.recorte_w.recorte.para_dict() == rec
    assert ch["exportar"] == []
    j.close()


def test_modelo_negocio_aplica_e_exporta(app, monkeypatch, tmp_path):
    j, ch = _janela_com_foto(monkeypatch, True, tmp_path)
    j.s_brilho.setValue(0.2)
    j.s_k.setValue(2.0)
    rec = j.recorte_w.recorte.para_dict()
    j.gerar_modelo_negocio()
    p = j._parametros_da_tela()
    assert (p.largura, p.altura, p.passo, p.sup_altura_base, p.sup_interruptor) == (135, 90, 0.18, 26, True)
    assert (p.brilho, p.k_luz) == (0.2, 2.0)
    assert j.c_interruptor.isChecked()
    assert j.recorte_w.recorte.para_dict() == rec          # mesma proporção: recorte intacto
    assert ch["exportar"] == [(str(tmp_path), "100112 Luminária de Litofania 135 × 90")]
    j._medidas_padrao()
    p = j._parametros_da_tela()
    assert (p.largura, p.altura, p.sup_interruptor) == (150, 100, False)
    j.close()


def test_modelo_negocio_proporcao_diferente_pede_conferir(app, monkeypatch, tmp_path):
    j, ch = _janela_com_foto(monkeypatch, True, tmp_path)
    j.s_borda.setValue(10)          # muda a proporção da área útil
    j.gerar_modelo_negocio()
    assert ch["exportar"] == [] and len(ch["avisos"]) == 1
    assert j._parametros_da_tela().largura == 135
    j.gerar_modelo_negocio()        # segundo clique exporta
    assert len(ch["exportar"]) == 1
    j.close()


def test_medidas_invalidas_nao_desligam_o_botao(app, monkeypatch, tmp_path):
    j, _ = _janela_com_foto(monkeypatch, True, tmp_path)
    j.s_tmin.setValue(3.5)
    assert j._parametros_da_tela().erros()
    assert j.b_modelo.isEnabled() and not j.b_exportar.isEnabled()
    j.close()
