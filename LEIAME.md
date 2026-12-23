# Litofania Senembi — programa de Windows (versão 0.2.0)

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
