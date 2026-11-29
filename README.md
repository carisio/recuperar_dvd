# Recuperação de vídeos de DVDs não finalizados

Este repositório contém dois scripts Python para recuperar vídeos de DVDs não finalizados (incompletos) e convertê-los para o formato MP4.

O primeiro script recupera os dados diretamente dos setores do DVD, utilizando comandos SCSI no Windows. O segundo permite converter os arquivos MPEG-2 recuperados para MP4, individualmente ou em lote.

## Origem do projeto

O código foi gerado pelo Gemini 3.8 Flash (AntiGravity). Eu tinha vários VHS antigos que foram convertidos para DVDs. Por algum motivo, nenhum DVD estava sendo reconhecido pelo Windows (indicava apenas um arquivo desktop.ini).

O Gemini identificou que o disco não havia sido finalizado (ou fechado), o que impedia o Windows de reconhecer normalmente os dados gravados.

A partir desse diagnóstico, foi solicitado ao Gemini que gerasse um script capaz de tentar recuperar vídeos diretamente de outros DVDs.
Depois, foi criado um segundo script para converter os arquivos MPEG-2 recuperados em MP4.

## 1. Requisitos

- Windows com unidade óptica (DVD).
- Python 3.
- [FFmpeg](https://ffmpeg.org/) instalado e disponível no PATH.

Para instalar o FFmpeg no Windows, pode-se utilizar:

```powershell
winget install Gyan.FFmpeg
```

## 2. Recuperação de vídeos de DVDs

### `recuperar_dvd.py`

Script para recuperar vídeos de DVDs não finalizados (incompletos), lendo diretamente os setores da mídia por meio de comandos SCSI (*SCSI Pass-Through Direct*).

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

## 3. Conversão de arquivos MPEG-2 para MP4

### `converter_mpg_mp4.py`

Script independente para converter arquivos `.mpg` em `.mp4` utilizando FFmpeg.

Pode ser utilizado para converter arquivos recuperados pelo primeiro script ou quaisquer outros arquivos MPEG-2 compatíveis com o FFmpeg.

**Principais características:**

- Converte arquivos individualmente ou todos os arquivos `.mpg` de uma pasta.
- Permite definir o nome do arquivo de saída.
- Oferece conversão rápida sem recodificação (*remux*).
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

- Vídeo: H.264 (libx264).
- Qualidade: CRF 18.
- Preset: medium.
- Áudio: AAC.
- Bitrate de áudio: 192 kbps.

A recodificação demora mais, mas oferece maior compatibilidade com dispositivos e players modernos.

## 4. Fluxo de trabalho recomendado

** Recuperação do DVD**

```powershell
python recuperar_dvd.py --drive D: --arquivo video.mp4
```

O script lê o DVD, recupera os dados e tenta gerar o MP4. Caso a conversão falhe, preserva o arquivo bruto em MPEG-2.

** Conversão para MP4**

Se for necessário converter posteriormente o arquivo MPEG-2 recuperado:

```powershell
python converter_mpg_mp4.py video.mpg --arquivo video.mp4 --reencode
```

O segundo script realiza a recodificação para H.264/AAC.

## 5. Observações

- O script `recuperar_dvd.py` foi desenvolvido especificamente para Windows, pois utiliza APIs Win32 e comandos SCSI.
- A recuperação depende das condições físicas da mídia e da capacidade de leitura da unidade óptica.
- Setores ilegíveis podem resultar em trechos com dados zerados no arquivo recuperado.
- A quantidade de setores com erro é informada ao final da extração.
- Recomenda-se manter os arquivos MPEG-2 originais até verificar que os vídeos convertidos estão íntegros e reproduzem corretamente.
- A opção `--apagar-origem` do conversor deve ser utilizada somente depois de verificar o resultado da conversão.