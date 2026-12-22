# Litofania Senembi — programa de Windows (versão 0.1.1)

Transforma uma foto em litofania pronta para imprimir (STL binário, mm). Funciona sem internet:
as fotos dos clientes não saem do computador.

## Tela

```
┌ Abrir foto │ Abrir projeto │ Salvar projeto │ Exportar │ Sobre ───────────────────────────────┐
│ FOTO + RECORTE                │ [Luz acesa (simulação)] [3D]  │ Formato: Luminária curva ▾     │
│ arraste a foto para cá;       │                               │ Medidas (editáveis)            │
│ arrastar move o recorte,      │  prévia com a luz acesa       │ Ajustes: brilho, contraste,    │
│ roda do mouse dá zoom;        │  ou peça 3D (arrastar gira)   │   gama, k da simulação         │
│ proporção travada na área útil│                               │ Estado: área útil, medidas,    │
│ Zoom ───●───── [Foto inteira] │                               │   triângulos, MB, avisos       │
│                               │                               │ [ Exportar… ]                  │
└───────────────────────────────┴───────────────────────────────┴────────────────────────────────┘
```

## Como usar

1. Arraste a foto (JPG, PNG ou WEBP) para a janela ou clique em **Abrir foto**. A rotação EXIF é respeitada
   e a transparência vira fundo branco.
2. Escolha o formato: **Luminária curva** (padrão) ou **Placa plana**.
3. Posicione o recorte: arraste para mover, use a roda do mouse ou a barra de zoom. **Foto inteira** volta ao
   maior recorte. O texto em verde/laranja mostra se o recorte tem pixels suficientes (≈ 730 × 435 no padrão).
4. Ajuste brilho, contraste e gama, se precisar.
5. Confira as prévias. A de luz é uma **simulação** (k = 1,6/mm é estimativa, não medida no seu filamento).
   A 3D usa uma malha reduzida tirada do mesmo mapa de espessura do STL.
6. **Exportar…**: dê um nome e escolha onde criar a pasta. O programa monta a malha, confere (fechada,
   normais para fora, medidas, raio interno liso) e só grava se passar. Pergunta antes de sobrescrever
   e pode ser cancelado.
7. **Salvar projeto** grava um `.litofania` com a foto embutida, o recorte e os parâmetros.

### Pasta exportada

- `litofania_<nome>.stl`
- `base_led_meia_lua.stl` e `painel_refletor.stl` (só na luminária curva com encaixe padrão)
- `previa_luz_<nome>.png`
- `info_<nome>.json` (medidas, volume, recorte, parâmetros, verificação, avisos)

Se o comprimento, a abertura, a espessura da moldura ou a faixa inferior mudarem, base e painel não são
copiados (a peça pode não encaixar). Se só a altura mudar, são copiados com aviso de que o painel tem 100 mm.

## Geometria

Igual ao script `referencia/litofania_curva_led.py`: mesmos vértices, mesmos 1.505.000 triângulos e a
mesma prévia de luz, byte a byte, para a imagem de teste e para um JPEG colorido.
Relevo do lado de fora (face convexa), face interna lisa com raio R_int, imagem sem espelhar, peça em pé
apoiada em Z = 0, quem olha fica em −Y.

## Código

```
litofania/nucleo/   cálculo, sem interface (testável sozinho)
  parametros.py     medidas, valores padrão, validação, dimensões esperadas
  imagem.py         leitura da foto (EXIF, alfa, acentos), recorte, ajustes, mapa de espessura, prévia de luz
  malha.py          malha fechada (curva e plana), STL binário, verificação, malha reduzida da prévia
  exportar.py       pasta de saída, base/painel, info.json
  projeto.py        arquivo .litofania (ZIP com projeto.json + foto)
litofania/ui/       interface PySide6
testes/             testes automáticos (pytest) + imagem de teste e resultado esperado
ferramentas/        comparar_com_script.py: roda o script original e compara com o programa
referencia/         script original (só para comparação)
instalador/         script do Inno Setup
```

Rodar pelo código-fonte: `pip install -r requirements.txt` e `python iniciar.py`.
Sem janela (conferência): `LitofaniaSenembi.exe --exportar foto.png pasta_saida`.

## Gerar o instalador (Windows 10/11, 64 bits)

1. Instale o Python 3.12 de 64 bits (python.org, marcar "Add to PATH") e o Inno Setup 6 (jrsoftware.org).
2. Dê dois cliques em `gerar_instalador.bat`. Ele cria um `.venv`, instala as dependências, roda os testes,
   gera `dist\LitofaniaSenembi\` com o PyInstaller, confere o .exe com a imagem de teste e, com o Inno Setup
   instalado, gera `dist\LitofaniaSenembi-<versão>-instalador.exe`.
3. O instalador não pede administrador (instala para o usuário), cria atalho e pode associar `.litofania`.

Também há `.github/workflows/windows.yml` para gerar o instalador no GitHub Actions (manual ou por tag `v*`).

## Atualização automática

Como o Pizza 3D: ao abrir, o programa consulta a última release de `senembi-labs/Litofanic_Program`.
Se houver versão mais nova, pergunta, baixa o `…-instalador.exe`, roda em modo silencioso e reabre.
Nada além dessa consulta sai do computador; sem internet ela falha em silêncio. Pode ser desligada
no botão **Atualizações**.

Para publicar uma versão: suba `__version__` em `litofania/__init__.py`, escreva `notas/<versão>.md`
e envie (push) para o `main` ou um ramo `claude/…`. O workflow do Windows roda os testes, gera o instalador e,
se ainda não existir release `v<versão>`, publica a release com ele e cria a tag (autorizado pelo Felipe em 22/12/2026); os programas instalados recebem o aviso na próxima abertura.

## Licenças

Ver `LICENCAS.md`.
