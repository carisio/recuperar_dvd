#!/usr/bin/env python3
"""
Conversor de arquivos .mpg para .mp4 usando ffmpeg.

Por padrão faz remux rápido sem perda de qualidade (`-c copy`), e oferece
a opção `--reencode` para recodificar para H.264 + AAC (compatibilidade máxima
com celulares, TVs e players nativos do Windows).
"""

import argparse
import os
import shutil
import subprocess
import sys


def find_ffmpeg():
    """Localiza o executável `ffmpeg` no PATH."""
    return shutil.which("ffmpeg")


def convert_file(ffmpeg, src_path, dst_path, reencode=False):
    """Converte um único arquivo `.mpg` para `.mp4`."""
    parent = os.path.dirname(dst_path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    cmd = [ffmpeg, "-y", "-fflags", "+genpts", "-i", src_path]
    if reencode:
        cmd += ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-c", "copy"]
    cmd += ["-movflags", "+faststart", dst_path]

    print(f"Convertendo: {src_path} -> {dst_path}")
    proc = subprocess.run(cmd)
    if proc.returncode != 0 or not os.path.exists(dst_path):
        raise RuntimeError(f"ffmpeg falhou ao converter '{src_path}' (código {proc.returncode}).")

    size_gb = os.path.getsize(dst_path) / (1024 ** 3)
    print(f"Concluído: {dst_path} ({size_gb:.2f} GB)")


def collect_inputs(target):
    """Retorna lista de arquivos `.mpg` a partir de um arquivo ou pasta."""
    if os.path.isfile(target):
        return [target]
    if os.path.isdir(target):
        files = [
            os.path.join(target, name)
            for name in sorted(os.listdir(target))
            if name.lower().endswith(".mpg") and os.path.isfile(os.path.join(target, name))
        ]
        return files
    raise FileNotFoundError(f"Caminho não encontrado: {target}")


def main():
    parser = argparse.ArgumentParser(description="Converte arquivos .mpg para .mp4 usando ffmpeg.")
    parser.add_argument("entrada", help="Arquivo .mpg ou pasta contendo arquivos .mpg.")
    parser.add_argument("--arquivo", "-o", help="Arquivo .mp4 de saída (apenas quando a entrada for um único arquivo).")
    parser.add_argument("--reencode", action="store_true", help="Recodifica vídeo para H.264 e áudio para AAC (mais lento, maior compatibilidade).")
    parser.add_argument("--apagar-origem", action="store_true", help="Apaga o arquivo .mpg original após a conversão bem-sucedida.")
    args = parser.parse_args()

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        print("Erro: ffmpeg não encontrado no PATH.")
        print("Instale no Windows executando: winget install Gyan.FFmpeg")
        sys.exit(1)

    try:
        inputs = collect_inputs(args.entrada)
    except Exception as exc:
        print(f"Erro: {exc}")
        sys.exit(1)

    if not inputs:
        print("Nenhum arquivo .mpg encontrado.")
        sys.exit(1)

    if args.arquivo and len(inputs) > 1:
        print("Erro: --arquivo só pode ser usado ao converter um único arquivo.")
        sys.exit(1)

    for src in inputs:
        if args.arquivo:
            dst = args.arquivo
            if not os.path.splitext(dst)[1]:
                dst += ".mp4"
        else:
            dst = os.path.splitext(src)[0] + ".mp4"

        try:
            convert_file(ffmpeg, src, dst, reencode=args.reencode)
            if args.apagar_origem and os.path.abspath(src) != os.path.abspath(dst):
                os.remove(src)
                print(f"Original removido: {src}")
        except Exception as exc:
            print(f"Erro: {exc}")
            sys.exit(1)


if __name__ == "__main__":
    main()
