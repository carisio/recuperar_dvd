#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Extrai faixas de vídeo de um DVD FINALIZADO no Windows e gera arquivos MP4.

Exemplo:
    python extrair_dvd_finalizado.py --drive D: --arquivo video_extraido.mp4

Os segmentos VTS_nn_1.VOB, VTS_nn_2.VOB etc. são concatenados byte a byte,
na ordem, antes de serem decodificados. Isso evita descontinuidades introduzidas
pelo demuxer concat ao tratar segmentos MPEG-PS de DVDs.

Requer FFmpeg instalado e disponível no PATH.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

VTS_RE = re.compile(r"^VTS_(\d{2})_(\d+)\.VOB$", re.IGNORECASE)


def localizar_arquivos(raiz: Path, incluir_vro: bool = False):
    extensoes = {".vob"}
    if incluir_vro:
        extensoes.add(".vro")

    encontrados = []
    for pasta_atual, diretorios, arquivos in os.walk(raiz):
        diretorios[:] = [
            d for d in diretorios
            if d.lower() not in {"system volume information", "$recycle.bin"}
        ]
        for nome in arquivos:
            caminho = Path(pasta_atual) / nome
            if caminho.suffix.lower() not in extensoes:
                continue
            try:
                if caminho.is_file() and caminho.stat().st_size > 0:
                    encontrados.append(caminho)
            except OSError:
                print(f"Aviso: não foi possível acessar {caminho}")

    return sorted(encontrados, key=lambda p: str(p).lower())


def organizar_faixas(arquivos):
    grupos_vts = {}
    individuais = []

    for arquivo in arquivos:
        if arquivo.name.upper() == "VIDEO_TS.VOB":
            continue

        match = VTS_RE.match(arquivo.name)
        if match:
            numero_vts = int(match.group(1))
            numero_segmento = int(match.group(2))
            if numero_segmento == 0:
                continue
            chave = (str(arquivo.parent).lower(), numero_vts)
            grupos_vts.setdefault(chave, []).append((numero_segmento, arquivo))
        else:
            individuais.append(arquivo)

    faixas = []
    for segmentos in grupos_vts.values():
        segmentos.sort(key=lambda item: item[0])
        faixas.append([arquivo for _, arquivo in segmentos])

    for arquivo in individuais:
        faixas.append([arquivo])

    faixas.sort(key=lambda grupo: str(grupo[0]).lower())
    return faixas


def nome_saida(destino: Path, nome_base: str, indice: int, total: int):
    base = Path(nome_base)
    if base.suffix.lower() != ".mp4":
        base = base.with_suffix(".mp4")

    nome = base.name if total == 1 else f"{base.stem}_{indice}{base.suffix}"
    return destino / nome


def concatenar_vobs(faixa, arquivo_temporario: Path):
    """Concatena os VOBs byte a byte, preservando o fluxo MPEG-PS original."""
    with arquivo_temporario.open("wb") as saida:
        for origem in faixa:
            print(f"  Adicionando segmento: {origem.name}")
            with origem.open("rb") as entrada:
                shutil.copyfileobj(entrada, saida, length=8 * 1024 * 1024)


def converter_faixa(faixa, saida: Path, ffmpeg: str, todos_audios: bool):
    saida.parent.mkdir(parents=True, exist_ok=True)

    if saida.exists():
        raise FileExistsError(
            f"O arquivo de destino já existe; não será sobrescrito: {saida}"
        )

    # O temporário fica na pasta de destino para evitar consumir espaço
    # inesperadamente na unidade temporária do Windows.
    with tempfile.TemporaryDirectory(prefix="_dvd_tmp_", dir=str(saida.parent)) as temp:
        arquivo_vob = Path(temp) / "faixa_concatenada.vob"
        concatenar_vobs(faixa, arquivo_vob)

        comando = [
            ffmpeg,
            "-hide_banner",
            "-y",
            "-fflags", "+discardcorrupt",
            "-err_detect", "ignore_err",
            "-analyzeduration", "100M",
            "-probesize", "100M",
            "-i", str(arquivo_vob),
            "-map", "0:v:0",
        ]

        if todos_audios:
            comando += ["-map", "0:a?"]
        else:
            # Evita tentar decodificar todas as trilhas de áudio do DVD.
            # Por padrão, utiliza somente a primeira trilha encontrada.
            comando += ["-map", "0:a:0?"]

        comando += [
            "-c:v", "libx264",
            "-crf", "18",
            "-preset", "medium",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(saida),
        ]

        resultado = subprocess.run(comando)
        if resultado.returncode != 0 or not saida.exists() or saida.stat().st_size == 0:
            if saida.exists():
                saida.unlink()
            raise RuntimeError(
                f"FFmpeg falhou ao gerar {saida.name} "
                f"(código {resultado.returncode})."
            )


def main():
    parser = argparse.ArgumentParser(
        description="Extrai faixas de vídeo de um DVD finalizado para MP4."
    )
    parser.add_argument(
        "--drive", required=True,
        help="Letra da unidade de DVD (ex.: D: ou E:)."
    )
    parser.add_argument(
        "--arquivo", default="video_extraido.mp4",
        help="Nome-base do MP4 (padrão: video_extraido.mp4). "
             "Com várias faixas, acrescenta _1, _2 etc."
    )
    parser.add_argument(
        "--saida", default=".",
        help="Pasta de destino (padrão: pasta em que o script é executado)."
    )
    parser.add_argument(
        "--incluir-vro", action="store_true",
        help="Inclui também arquivos .VRO (DVD-VR)."
    )
    parser.add_argument(
        "--todos-audios", action="store_true",
        help="Inclui todas as trilhas de áudio. Por padrão, usa apenas a primeira."
    )
    args = parser.parse_args()

    if os.name != "nt":
        print("Este script foi projetado para Windows.")
        sys.exit(1)

    letra = args.drive.strip().rstrip("\\/")
    if len(letra) == 1:
        letra += ":"
    if len(letra) != 2 or letra[1] != ":":
        parser.error("Informe a unidade no formato D: ou E:.")

    nome_base = Path(args.arquivo).name
    if not nome_base or nome_base in {".", ".."}:
        parser.error("Informe um nome de arquivo válido em --arquivo.")

    raiz = Path(letra + "\\")
    if not raiz.exists():
        print(f"Drive não encontrado ou inacessível: {raiz}")
        sys.exit(1)

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        print("FFmpeg não encontrado no PATH. Instale-o antes de executar.")
        print("No Windows, uma opção é: winget install Gyan.FFmpeg")
        sys.exit(1)

    destino = Path(args.saida).expanduser().resolve()
    print(f"DVD: {raiz}")
    print(f"Destino: {destino}")
    print("Procurando arquivos de vídeo...")

    arquivos = localizar_arquivos(raiz, incluir_vro=args.incluir_vro)
    faixas = organizar_faixas(arquivos)

    if not faixas:
        print("Nenhuma faixa de vídeo foi encontrada.")
        print("Verifique se o DVD está acessível e contém arquivos VOB/VRO.")
        sys.exit(2)

    print(f"\nEncontradas {len(faixas)} faixa(s):")
    for indice, faixa in enumerate(faixas, start=1):
        tamanho = sum(p.stat().st_size for p in faixa)
        print(
            f"  Faixa {indice}: {len(faixa)} segmento(s), "
            f"{tamanho / (1024 ** 3):.2f} GB"
        )
        for arquivo in faixa:
            print(f"    - {arquivo.relative_to(raiz)}")

    destino.mkdir(parents=True, exist_ok=True)

    try:
        for indice, faixa in enumerate(faixas, start=1):
            saida = nome_saida(destino, nome_base, indice, len(faixas))
            print(f"\nGerando {saida.name}...")
            converter_faixa(faixa, saida, ffmpeg, args.todos_audios)
            tamanho_final = saida.stat().st_size
            print(
                f"Concluído: {saida} "
                f"({tamanho_final / (1024 ** 2):.1f} MB)"
            )
    except (OSError, RuntimeError) as exc:
        print(f"\nErro durante a extração: {exc}")
        sys.exit(1)

    print("\nExtração concluída.")
    print(f"Arquivos gerados: {len(faixas)}")
    print(f"Pasta de destino: {destino}")


if __name__ == "__main__":
    main()
