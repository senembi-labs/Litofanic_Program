# Litofania Senembi — programa de Windows (versão 0.4.0)

Transforma uma foto em litofania pronta para imprimir (STL binário, mm) e, desde a 0.3.0, um logo em
**placa de logo** de 2 ou 3 cores com suporte. Funciona sem internet: as fotos e os logos dos clientes não
saem do computador. A janela tem duas abas no alto: **Litofania** e **Placa de logo**.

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
- `base_<nome>.stl`, `refletor_<nome>.stl` e `tampa_<nome>.stl` (luminária curva, conforme as caixas marcadas)
- `previa_luz_<nome>.png`
- `info_<nome>.json` (medidas, volume, recorte, parâmetros, verificação, avisos)

### Suporte sob medida (desde 0.2.0)

Na Luminária curva, o grupo **Suporte** calcula base (oca, LED, rasgos, saída do cabo), refletor e tampa
(meia-lua com janela fina) a partir das medidas da litofania. Peças em posição de impressão, sem suporte:
base em pé, refletor deitado, tampa com a janela na mesa (para montar, girar 180° em torno de Y).
Antes de gravar: cada peça fechada e com um corpo só, nenhuma invade outra na montagem (< 0,5 mm³).
O suporte é recusado, com o motivo, quando o LED não cabe, o encaixe da base passa a faixa inferior, a base
é baixa demais para o cabo ou a abertura sai de 60° a 180°; a litofania é exportada mesmo assim.
Avisos: faixa do topo da imagem coberta pela tampa (sombreada na prévia e no recorte) e risco de tombar
(ângulo < 10°, estimativa pelo centro de massa com o mesmo material em todas as peças).
Código: `litofania/nucleo/suporte.py`.

### Furo do botão liga/desliga e "Gerar modelo de negócio" (desde 0.5.0)

Em Suporte › Avançado, **Furo para o botão liga/desliga** (desmarcada por padrão) abre na base o furo de um
botão de gangorra com moldura 21 × 15: entra por trás, do lado direito, o mais perto possível da ponta.
Furo 19,2 × 13,2 com chapa de 1,6 mm para as travas e alívio por baixo do rasgo da litofania (parede da
frente de 2 mm). Recusado quando a base é mais baixa que encaixe + 18 mm ou quando o botão bateria no LED.

O botão **Gerar modelo de negócio** (acima de "Exportar…") aplica as medidas do produto 100112 Luminária de
Litofania (imagem 135 × 90, base com botão, refletor e tampa; constante em `litofania/nucleo/modelos.py`)
e exporta as 4 peças. Brilho, contraste, gama, k e o recorte ficam como estavam; se a proporção da área útil
mudar mais de 0,1 %, ele aplica as medidas, ajusta o recorte e pede para conferir antes do próximo clique.
Tudo ou nada: se qualquer peça falhar, nenhum arquivo é gravado. O info recebe `modelo_de_negocio`.

### Cilindro e Esfera (desde 0.6.0)

- **Cilindro**: tubo de 360° sem refletor (diâmetro externo e altura). A imagem dá a volta inteira, com a
  emenda atrás; moldura só em cima e faixa lisa embaixo (opcional). Face interna lisa.
- **Esfera (globo)**: a foto vira um mapa (largura = longitude, 360°; altura = latitude, da abertura de baixo
  até o polo), como um mapa-múndi. Aberta embaixo (padrão 60 mm, por onde entra a luz), apoiada num anel
  plano; polo fechado com a moldura. Com abertura menor, a parte de baixo passa de 45° de balanço e o
  programa avisa para ativar suporte no fatiador nessa faixa.
- Os dois não têm base/refletor/tampa: o grupo Suporte só existe na Luminária curva.

## Placa de logo (desde 0.3.0)

Painel de mesa com o logo em relevo, impresso em 2 ou 3 cores trocando o filamento por altura, e um suporte
separado inclinado a 60°. Pedido: `PROMPT_placa_de_logo_easy_litofanic.md` (Drive, 110206); geometria igual a
`referencia/placa_logo.py`, reescrita só com manifold3d (Clipper2) e OpenCV em `litofania/nucleo/placa_logo.py`.

Fluxo (desde 0.4.0): **1. Placa** (largura × altura fixas, cores, suporte) → **2. Textos** → **3. Logo** (opcional).

1. Confira largura e altura da placa (padrão 240 × 100), 3 ou 2 cores e "Gerar suporte". Em Avançado:
   margens (7 / 9,5), raio, folga do rasgo, alturas dos níveis (aviso se não forem múltiplas de 0,16 e 0,20),
   mesa (260 × 260, só aviso) e engrossar texto pequeno (letras até 4 mm).
2. **+ Texto**: cada texto tem fonte, negrito, altura das letras (altura da tinta da linha, em mm), opção
   (Destaque alto 7,2 / Destaque 6,4 / Relevo 5,6) e posição. Na aba **Placa**, arraste para mover; o
   quadrado verde do canto ou a roda do mouse mudam o tamanho; setas movem 0,5 mm (Shift: 5 mm); Delete
   apaga; guia azul no centro. A faixa de baixo (encaixe no suporte) não pode ter relevo.
3. **Abrir logo** (PNG, JPG, WEBP), ou deixe **Sem logo**. O logo entra encaixado acima dos textos e se
   move/redimensiona como os textos (nunca distorce). Na aba **Partes do logo**:
   - Fundo: automático (transparência; sem ela, a cor das bordas, inclusive dentro das letras), só
     transparência, ou cor escolhida clicando na imagem, com tolerância. Em rosa: o que foi removido.
   - Partes: sugestão por linha de texto e por cor. Opções: Destaque alto, Destaque, Relevo, Mostrar a base
     (recorta o relevo em volta, qualquer forma) e Ignorar. Juntar, Dividir (retângulo), Por cor, Renomear,
     Sugerir de novo; roda = zoom, botão direito = mover.
4. Abas **Frente** e **3D** (montada no suporte): feitas dos mesmos contornos do STL.
5. **Exportar STL…**: já vem com a pasta padrão `Documentos\Placas de logo`; troque a pasta e o nome na hora.

Pasta exportada: `placa_<nome>.stl`, `suporte_<nome>.stl`, `por_cor/placa_<nome>_cor1_base.stl`,
`_cor2.stl`, `_cor3.stl` (só com 3 cores; mesma origem, cores 2 e 3 na altura em que ficam na placa),
`previa_<nome>.png`, `info_<nome>.json`. Sem 3MF. Antes de gravar: placa e suporte fechados com um corpo só,
arquivos por cor fechados, soma dos volumes por cor = volume da placa (±0,1%), placa montada sem invadir o
suporte (< 0,5 mm³). Recusa: nenhuma parte com relevo, margem inferior < 9 mm; sem suporte estável até 160 mm
de profundidade pergunta se exporta só a placa. Avisos: mesa, parte que perdeu > 10% da área, < 5 px/mm.

**Salvar projeto** na aba grava um `.placalogo` (versão 2: medidas, textos e logo com posição; o logo e as
partes só se houver logo). Projetos da 0.3.0 abrem convertidos.

## Usar pelo Claude (MCP local)

O programa instala também `LitofaniaSenembi-mcp.exe`, um servidor MCP local (stdio). Botão **Claude (MCP)** →
**Adicionar ao Claude Desktop** acrescenta a entrada `litofania-senembi` em
`%APPDATA%\Claude\claude_desktop_config.json` (cópia do anterior em `.bak`); depois feche e abra o Claude
Desktop. Ferramentas:

- `placa_logo_analisar(caminho)`: remove o fundo, separa as partes e devolve uma lista curta
  (id, nome, opção sugerida, posição em %). `mostrar_imagem=true` devolve uma miniatura numerada.
- `placa_logo_gerar(caminho, opcoes={id: opção}, largura, altura, cores, texto_extra, pasta, nome, …)`:
  calcula, confere e grava; devolve medidas, volumes, trocas de filamento e arquivos (~10 linhas).
  `so_conferir=true` não grava.
- `litofania_gerar(caminho, formato, largura, altura, …)`: litofania + base/refletor/tampa.

O cálculo roda no PC; só o caminho, as escolhas e o resumo passam pela conversa. Sugestão de instrução para
o projeto **MasterPrinted 3D** no Claude:

> Para placa de logo, use as ferramentas do litofania-senembi: chame placa_logo_analisar com o caminho do
> arquivo, escolha as opções (maior texto em Destaque alto, desenho e slogan em Relevo, salvo pedido
> diferente) e chame placa_logo_gerar. Não peça imagem sem necessidade. Responda só com as medidas, as
> trocas de filamento e a pasta.

## Geometria

Igual ao script `referencia/litofania_curva_led.py`: mesmos vértices, mesmos 1.505.000 triângulos e a
mesma prévia de luz, byte a byte, para a imagem de teste e para um JPEG colorido.
Relevo do lado de fora (face convexa), face interna lisa com raio R_int, imagem sem espelhar, peça em pé
apoiada em Z = 0, quem olha fica em −Y.

## Código

- `litofania/nucleo/placa_logo.py`, `litofania/ui/aba_placa.py`: placa de logo (0.3.0).
- `litofania/mcp_servidor.py`, `litofania/claude_desktop.py`, `mcp_iniciar.py`: servidor MCP (0.3.0).

```
litofania/nucleo/   cálculo, sem interface (testável sozinho)
  parametros.py     medidas, valores padrão, validação, dimensões esperadas
  imagem.py         leitura da foto (EXIF, alfa, acentos), recorte, ajustes, mapa de espessura, prévia de luz
  malha.py          malha fechada (curva e plana), STL binário, verificação, malha reduzida da prévia
  suporte.py        base, refletor e tampa sob medida, limites, interferência, tombamento
  exportar.py       pasta de saída, info.json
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
