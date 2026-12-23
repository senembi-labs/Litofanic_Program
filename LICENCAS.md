# Licenças das bibliotecas

O programa pode ser vendido com estas bibliotecas. Nenhuma delas obriga a abrir o código do Litofania Senembi,
desde que as condições abaixo sejam cumpridas.

| Biblioteca | Uso | Licença | O que exige |
|---|---|---|---|
| Qt for Python (PySide6-Essentials) e Qt 6 | interface | LGPL v3 | Manter as DLLs do Qt/PySide6 como arquivos separados e substituíveis (o PyInstaller em modo pasta já faz isso), incluir o aviso da LGPL e dizer onde obter o código do Qt. Não modificar o Qt, ou publicar as modificações. |
| NumPy | cálculo | BSD 3 cláusulas | Manter o aviso de copyright. |
| OpenCV (opencv-python-headless) | suavização, reamostragem, PNG | Apache 2.0 (OpenCV 4.5+) e MIT (empacotamento). A wheel traz FFmpeg (LGPL 2.1) como DLL separada, não usado pelo programa | Manter os avisos (arquivo NOTICE/LICENSE). |
| Pillow | leitura de JPG/PNG/WEBP e EXIF | MIT-CMU (HPND) | Manter o aviso de copyright. |
| manifold3d (desde 0.2.0) | operações de sólidos do suporte (base, refletor, tampa) | Apache 2.0 (inclui Clipper2, licença Boost 1.0) | Manter os avisos (LICENSE/NOTICE). |
| PyInstaller | gerar o .exe | GPL 2 com exceção do bootloader | Nada para o programa gerado: a exceção permite distribuir o .exe com qualquer licença. |
| Inno Setup | gerar o instalador | licença própria, gratuita, permite uso comercial | Nada. |

Os textos completos das licenças ficam dentro da pasta instalada (`_internal\...\LICENSE*`), copiados pelo PyInstaller.
Antes de vender, vale uma revisão jurídica rápida, principalmente do aviso da LGPL na tela "Sobre" e no instalador.

O script original (`referencia/litofania_curva_led.py`) usa também trimesh (MIT), shapely (BSD) e matplotlib
(licença PSF). O programa NÃO usa essas três; elas só servem para a
ferramenta de comparação em `ferramentas/`.
