# Recuperação de vídeos de DVDs

Este repositório contém quatro scripts Python para recuperar vídeos de DVDs e VCDs/SVCDs finalizados e não finalizados (incompletos), além de converter arquivos MPEG-2 para o formato MP4.

Os scripts oferecem duas formas de recuperação:

- **DVDs não finalizados:** recupera os dados diretamente dos setores físicos do disco, utilizando comandos SCSI no Windows.
- **DVDs finalizados:** localiza os arquivos de vídeo VOB no sistema de arquivos do DVD e os converte para MP4.
- **VCDs/SVCDs finalizados:** localiza arquivos de vídeo nas pastas `MPEGAV` e `MPEG2`, extrai o fluxo MPEG dos arquivos `.DAT` (quando estão encapsulados em RIFF/CDXA) e os converte para MP4.

Um quarto script permite converter arquivos MPEG-2 (`.mpg`) para MP4, individualmente ou em lote.

## Origem do projeto

O código inicial foi gerado pelo Gemini 3.8 Flash (AntiGravity). Eu tinha vários VHS antigos que foram convertidos para DVDs. Por algum motivo, nenhum DVD estava sendo reconhecido pelo Windows (indicava apenas um arquivo `desktop.ini`).

O Gemini identificou que o disco não havia sido finalizado (ou fechado), o que impedia o Windows de reconhecer normalmente os dados gravados.

A partir desse diagnóstico, foi solicitado ao Gemini que gerasse um script capaz de tentar recuperar vídeos diretamente de outros DVDs. Posteriormente, foram criados scripts para converter os arquivos MPEG-2 recuperados e para extrair vídeos de DVDs finalizados.

## 1. Requisitos

- Windows com unidade óptica (DVD).
- Python 3.
- [FFmpeg](https://ffmpeg.org/) instalado e disponível no PATH.

Para instalar o FFmpeg no Windows, pode-se utilizar:

```powershell
winget install Gyan.FFmpeg
```

## 2. Recuperação de vídeos de DVDs não finalizados

### `recuperar_dvd.py`

Script para recuperar vídeos de DVDs não finalizados (incompletos), lendo diretamente os setores da mídia por meio de comandos SCSI (SCSI Pass-Through Direct).

O programa identifica as faixas do disco, procura fluxos de vídeo MPEG-2/VOB e extrai os dados encontrados.

**Principais características:**

- Detecta automaticamente unidades ópticas ou permite especificar a unidade.
- Consulta as informações das faixas do DVD.
- Identifica faixas que contêm fluxos de vídeo MPEG-2/VOB.
- Recupera os dados diretamente dos setores do disco.
- Utiliza leitura em blocos de 32 setores para melhorar o desempenho.
- Tenta reler individualmente os setores quando uma leitura em bloco falha.
- Substitui por zeros os setores que não podem ser recuperados.
- Exibe o progresso da recuperação, a velocidade de leitura e a quantidade de setores com erro.
- Converte o arquivo recuperado para MP4 utilizando FFmpeg.

### Utilização

Para recuperar os vídeos do DVD na unidade D:, salvando o resultado como `video.mp4`:

```powershell
python recuperar_dvd.py --drive D: --arquivo video.mp4
```

O programa também pode ser executado sem especificar a unidade, caso em que utilizará automaticamente a primeira unidade óptica detectada.

### Parâmetros

| Parâmetro | Descrição |
|---|---|
| `--drive` | Letra da unidade óptica (ex.: `D:` ou `E:`). Opcional. |
| `--arquivo` | Nome ou caminho do arquivo de saída. Opcional. |
| `--reencode` | Recodifica o vídeo para H.264 e o áudio para AAC ao gerar o MP4. |

Por padrão, a conversão utiliza `-c copy` no FFmpeg, preservando os fluxos originais sem recodificação.

Se a conversão para MP4 falhar, o arquivo MPEG-2 bruto é preservado como `.mpg`.

## 3. Extração de vídeos de DVDs finalizados

### `extrair_dvd_finalizado.py`

Script para extrair vídeos de DVDs finalizados, utilizando os arquivos VOB disponíveis no sistema de arquivos da mídia.

Diferentemente do script `recuperar_dvd.py`, não realiza leitura direta dos setores físicos do disco. Utiliza o acesso convencional do Windows à unidade óptica.

**Principais características:**

- Localiza automaticamente os arquivos VOB no DVD, inclusive em subpastas.
- Agrupa os segmentos VOB de um mesmo conjunto VTS.
- Ignora arquivos de menu do DVD.
- Concatena os segmentos VOB byte a byte antes da conversão.
- Converte os vídeos para MP4 utilizando FFmpeg.
- Utiliza H.264 para vídeo e AAC para áudio.
- Por padrão, inclui apenas a primeira trilha de áudio encontrada.
- Permite incluir todas as trilhas de áudio com `--todos-audios`.
- Tenta tolerar erros de leitura e decodificação, descartando dados corrompidos quando possível.
- Permite definir o nome dos arquivos de saída.
- Salva os vídeos na pasta em que o script é executado, por padrão.
- Não sobrescreve arquivos existentes.
- Permite incluir arquivos `.VRO`, utilizados em DVDs no formato DVD-VR.

### Utilização

Para extrair os vídeos de um DVD na unidade D::

```powershell
python extrair_dvd_finalizado.py --drive D:
```

Para definir o nome dos arquivos de saída:

```powershell
python extrair_dvd_finalizado.py --drive D: --arquivo video_extraido.mp4
```

O nome dos arquivos gerados depende da quantidade de conjuntos de vídeo encontrados.

Se houver apenas um conjunto:

```text
video_extraido.mp4
```

Se houver mais de um conjunto:

```text
video_extraido_1.mp4
video_extraido_2.mp4
video_extraido_3.mp4
```

Por padrão, os arquivos são salvos na mesma pasta em que o script é executado. Não é criada uma subpasta automaticamente.

Também é possível especificar outra pasta de destino utilizando `--saida`:

```powershell
python extrair_dvd_finalizado.py --drive D: --arquivo video_extraido.mp4 --saida "C:\Videos"
```

Para incluir arquivos `.VRO`:

```powershell
python extrair_dvd_finalizado.py --drive D: --incluir-vro
```

Por padrão, o script utiliza apenas a primeira trilha de áudio encontrada. Para incluir todas as trilhas:

```powershell
python extrair_dvd_finalizado.py --drive D: --todos-audios
```

### Parâmetros

| Parâmetro | Descrição |
|---|---|
| `--drive` | Letra da unidade óptica (ex.: `D:` ou `E:`). Obrigatório. |
| `--arquivo` | Nome-base dos arquivos MP4 gerados. Opcional. Padrão: `video_extraido.mp4`. |
| `--saida` | Pasta de destino. Opcional. Padrão: pasta de execução do script. |
| `--incluir-vro` | Inclui arquivos `.VRO` na extração. |
| `--todos-audios` | Inclui todas as trilhas de áudio encontradas. Por padrão, utiliza apenas a primeira. |

### Processo de extração e conversão

O script executa as seguintes etapas:

1. Localiza os arquivos VOB no DVD.
2. Agrupa os segmentos que pertencem ao mesmo conjunto VTS.
3. Concatena os segmentos de cada conjunto byte a byte, preservando a sequência original do fluxo MPEG-PS.
4. Executa o FFmpeg para converter o vídeo concatenado em MP4.
5. Remove automaticamente o arquivo temporário após o processamento.

A concatenação direta dos arquivos VOB evita possíveis descontinuidades introduzidas pelo mecanismo de concatenação do FFmpeg ao tratar segmentos MPEG-PS de DVDs.

A conversão utiliza as seguintes configurações:

- Vídeo: H.264 (`libx264`).
- Qualidade: CRF 18.
- Preset: `medium`.
- Áudio: AAC.
- Bitrate de áudio: 192 kbps.
- Por padrão, apenas a primeira trilha de áudio é convertida.

O FFmpeg também é executado com opções que permitem descartar pacotes corrompidos e continuar a decodificação quando possível. Isso pode ajudar a produzir um vídeo mesmo quando existem erros na mídia ou nos arquivos de origem.

**Atenção ao espaço em disco:** durante a conversão, o script cria um arquivo VOB temporário com a concatenação dos segmentos. Esse arquivo fica em uma pasta temporária dentro da pasta de destino e é removido automaticamente ao final do processamento. Portanto, é necessário ter espaço livre adicional aproximadamente equivalente ao tamanho total dos VOBs que serão processados, além do espaço necessário para o MP4.

**Observação sobre a identificação das faixas:** o agrupamento considera os conjuntos VTS identificados pelos nomes dos arquivos (por exemplo, `VTS_01_1.VOB`, `VTS_01_2.VOB`). Cada conjunto é tratado como uma faixa de vídeo. Essa identificação não corresponde necessariamente aos títulos ou capítulos definidos na estrutura de navegação do DVD.

## 4. Recuperação de vídeos de VCDs/SVCDs finalizados

### `recuperar_vcd.py`

Script para recuperar vídeos de Video CDs (VCDs) e Super Video CDs (SVCDs) finalizados, utilizando os arquivos disponíveis no sistema de arquivos da mídia.

Em VCDs, os vídeos normalmente ficam em arquivos `.DAT` na pasta `MPEGAV`. Esses arquivos podem utilizar o encapsulamento RIFF/CDXA, que contém setores Mode 2 Form 2. O script remove esse encapsulamento e extrai o fluxo MPEG. Em SVCDs, também procura arquivos MPEG diretamente na pasta `MPEG2`.

**Principais características:**

- Detecta automaticamente unidades ópticas ou permite especificar a unidade.
- Procura arquivos `.DAT`, `.MPG` e `.MPEG` nas pastas `MPEGAV` e `MPEG2`.
- Identifica arquivos com cabeçalho RIFF/CDXA e extrai o conteúdo MPEG dos setores de 2352 bytes.
- Verifica a sincronização dos setores e contabiliza os setores fora de sincronismo.
- Copia diretamente os arquivos que já contêm um fluxo MPEG, sem tentar extrair setores CDXA.
- Permite incluir arquivos da pasta `SEGMENT`, que pode conter menus e imagens paradas.
- Converte os vídeos extraídos para MP4 utilizando FFmpeg, com recodificação para H.264/AAC por padrão.
- Permite realizar apenas remux, sem recodificação.
- Se a conversão para MP4 falhar, preserva o fluxo MPEG extraído como `.mpg`.
- Salva os arquivos na pasta em que o script é executado, por padrão, e evita sobrescrever arquivos existentes por meio de numeração automática.

### Utilização

Para recuperar os vídeos de um VCD/SVCD na unidade D::

```powershell
python recuperar_vcd.py --drive D:
```

Se a unidade não for informada, o script detecta as unidades ópticas disponíveis e utiliza a primeira encontrada.

Para definir o nome do arquivo de saída:

```powershell
python recuperar_vcd.py --drive D: --arquivo video.mp4
```

Se houver mais de um vídeo, o nome informado será usado no primeiro arquivo e os seguintes receberão numeração. Por exemplo:

```text
video.mp4
video_2.mp4
video_3.mp4
```

Para incluir também os arquivos da pasta `SEGMENT`:

```powershell
python recuperar_vcd.py --drive D: --incluir-segmentos
```

### Parâmetros

| Parâmetro | Descrição |
|---|---|
| `--drive` | Letra da unidade óptica (ex.: `D:` ou `E:`). Opcional. Se omitido, utiliza a primeira unidade óptica detectada. |
| `--arquivo` | Nome ou caminho do arquivo de saída. Opcional. Se houver vários vídeos, os seguintes recebem sufixos numéricos. |
| `--reencode` | Recodifica o vídeo para H.264 e o áudio para AAC. É o comportamento padrão. |
| `--copiar` | Faz apenas remux (`-c copy`), sem recodificar os fluxos de áudio e vídeo. |
| `--incluir-segmentos` | Inclui arquivos encontrados na pasta `SEGMENT`. |

### Processo de extração e conversão

Para cada arquivo localizado, o script:

1. Verifica se o arquivo possui cabeçalho RIFF/CDXA.
2. Se for RIFF/CDXA, localiza o bloco `data`, percorre os setores de 2352 bytes e extrai o payload MPEG de cada setor sincronizado.
3. Se não for RIFF/CDXA, copia o conteúdo diretamente para um arquivo MPEG temporário.
4. Por padrão, utiliza o FFmpeg para gerar um MP4 com vídeo H.264 (`libx264`, CRF 18, preset `medium`) e áudio AAC (192 kbps).
5. Remove o arquivo temporário após uma conversão bem-sucedida.

Com `--copiar`, o FFmpeg utiliza `-c copy`, preservando os codecs originais. Essa opção é mais rápida, mas a compatibilidade do MP4 depende dos codecs de origem; por exemplo, alguns players do Windows não reproduzem áudio MP2 dentro de MP4.

Se a conversão para MP4 falhar, o arquivo MPEG extraído é preservado com a extensão `.mpg`. Também é possível informar `.mpg` em `--arquivo` para salvar diretamente o fluxo extraído, sem conversão para MP4.

**Observação:** o script trabalha com os arquivos acessíveis pelo sistema de arquivos do Windows. Ele não realiza leitura direta dos setores físicos do disco por comandos SCSI e, portanto, destina-se a VCDs/SVCDs finalizados e reconhecidos pelo Windows.

## 5. Conversão de arquivos MPEG-2 para MP4

### `converter_mpg_mp4.py`

Script independente para converter arquivos `.mpg` em `.mp4` utilizando FFmpeg.

Pode ser utilizado para converter arquivos recuperados pelo primeiro script ou quaisquer outros arquivos MPEG-2 compatíveis com o FFmpeg.

**Principais características:**

- Converte arquivos individualmente ou todos os arquivos `.mpg` de uma pasta.
- Permite definir o nome do arquivo de saída.
- Oferece conversão rápida sem recodificação (remux).
- Oferece recodificação para H.264 e AAC, visando maior compatibilidade com celulares, televisores e players.
- Permite apagar o arquivo original após uma conversão bem-sucedida.

### Utilização

Para converter um arquivo MPEG-2 para MP4, com recodificação:

```powershell
python converter_mpg_mp4.py video.mpg --arquivo video.mp4 --reencode
```

Para converter sem recodificação:

```powershell
python converter_mpg_mp4.py video.mpg --arquivo video.mp4
```

Também é possível converter todos os arquivos `.mpg` de uma pasta:

```powershell
python converter_mpg_mp4.py "C:\Videos"
```

Nesse caso, cada arquivo MP4 terá o mesmo nome do arquivo original.

### Parâmetros

| Parâmetro | Descrição |
|---|---|
| `entrada` | Arquivo `.mpg` ou pasta contendo arquivos `.mpg`. Obrigatório. |
| `--arquivo` ou `-o` | Nome ou caminho do arquivo MP4 de saída. Disponível apenas para entrada de um único arquivo. |
| `--reencode` | Recodifica o vídeo para H.264 e o áudio para AAC. |
| `--apagar-origem` | Apaga o arquivo `.mpg` original após a conversão bem-sucedida. |

### Modos de conversão

**Sem `--reencode`:**

Utiliza `-c copy` para copiar os fluxos de áudio e vídeo diretamente para o contêiner MP4.

- Conversão rápida.
- Não introduz perda adicional de qualidade por recodificação.
- Mantém os codecs originais.
- A compatibilidade depende dos codecs utilizados no arquivo de origem e do player.

**Com `--reencode`:**

Utiliza as seguintes configurações:

- Vídeo: H.264 (`libx264`).
- Qualidade: CRF 18.
- Preset: `medium`.
- Áudio: AAC.
- Bitrate de áudio: 192 kbps.

A recodificação demora mais, mas oferece maior compatibilidade com dispositivos e players modernos.

## 6. Fluxo de trabalho recomendado

A escolha do script depende do estado do DVD.

**DVD não finalizado (incompleto)**

Utilize `recuperar_dvd.py`, que realiza a leitura direta dos setores físicos da mídia por meio de comandos SCSI.

```powershell
python recuperar_dvd.py --drive D: --arquivo video.mp4
```

O script lê o DVD, recupera os dados e tenta gerar o MP4. Caso a conversão falhe, preserva o arquivo bruto em MPEG-2.

**DVD finalizado**

Utilize `extrair_dvd_finalizado.py`, que localiza os arquivos VOB, concatena seus segmentos e os converte para MP4.

```powershell
python extrair_dvd_finalizado.py --drive D: --arquivo video.mp4
```

Se quiser incluir todas as trilhas de áudio, acrescente `--todos-audios`:

```powershell
python extrair_dvd_finalizado.py --drive D: --arquivo video.mp4 --todos-audios
```

**VCD/SVCD finalizado**

Utilize `recuperar_vcd.py`, que localiza os arquivos nas pastas `MPEGAV` e `MPEG2`, extrai o fluxo MPEG quando necessário e gera os arquivos MP4.

```powershell
python recuperar_vcd.py --drive D:
```

Para incluir também os arquivos da pasta `SEGMENT`, acrescente `--incluir-segmentos`.

**Conversão de arquivos MPEG-2 existentes**

Caso já tenha arquivos `.mpg` e queira convertê-los separadamente, utilize `converter_mpg_mp4.py`.

```powershell
python converter_mpg_mp4.py video.mpg --arquivo video.mp4 --reencode
```

## 7. Observações

- Os scripts de recuperação e extração foram desenvolvidos especificamente para Windows.
- O script `recuperar_vcd.py` também foi desenvolvido para Windows e utiliza as APIs Win32 para detectar unidades ópticas.
- O script `recuperar_dvd.py` utiliza APIs Win32 e comandos SCSI para acessar diretamente os setores físicos do disco.
- A recuperação de DVDs não finalizados depende das condições físicas da mídia e da capacidade de leitura da unidade óptica.
- Setores ilegíveis podem resultar em trechos com dados zerados no arquivo recuperado.
- A quantidade de setores com erro é informada ao final da extração.
- O script `extrair_dvd_finalizado.py` pressupõe que o Windows consiga acessar o sistema de arquivos do DVD.
- A extração de DVDs finalizados depende da disponibilidade e integridade dos arquivos VOB na mídia.
- As opções de tolerância a erros do FFmpeg podem ajudar a contornar trechos corrompidos, mas não garantem a recuperação integral de vídeos danificados.
- Erros na mídia podem resultar em quadros com artefatos, perda de imagem ou falhas de áudio.
- A concatenação dos VOBs exige espaço temporário adicional na pasta de destino.
- A identificação dos conjuntos VTS não garante a separação exata de cada título ou capítulo da estrutura de navegação do DVD.
- Recomenda-se manter os arquivos MPEG-2 originais até verificar que os vídeos convertidos estão íntegros e reproduzem corretamente.
- A opção `--apagar-origem` do conversor deve ser utilizada somente depois de verificar o resultado da conversão.