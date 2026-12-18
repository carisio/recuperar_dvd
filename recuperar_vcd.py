#!/usr/bin/env python3
"""
Recuperador de vídeos de VCD / SVCD (Video CD) finalizados no Windows.

Em VCDs, os vídeos não ficam como .mp4/.mpg/.vob, e sim como arquivos .DAT
(formato RIFF/CDXA, setores Mode 2 Form 2 de 2352 bytes) dentro da pasta
MPEGAV (ex: AVSEQ01.DAT). Este script localiza os arquivos de vídeo, remove
o encapsulamento RIFF/CDXA e converte para .mp4 usando ffmpeg.
"""

import argparse
import ctypes
from ctypes import wintypes
import os
import shutil
import struct
import subprocess
import sys
import time

DRIVE_CDROM = 5
CDXA_HEADER_SIZE = 44
SECTOR_RAW_SIZE = 2352
SECTOR_HEADER_SIZE = 24  # 12 sync + 4 header + 8 subheader
SECTOR_DATA_SIZE = 2324  # payload MPEG-1/2 útil em Mode 2 Form 2
SECTOR_SYNC = b"\x00" + b"\xff" * 10 + b"\x00"

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetLogicalDriveStringsW.argtypes = [wintypes.DWORD, wintypes.LPWSTR]
kernel32.GetLogicalDriveStringsW.restype = wintypes.DWORD
kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
kernel32.GetDriveTypeW.restype = wintypes.UINT


def list_cdrom_drives():
    """Retorna uma lista de letras de drives ópticos disponíveis (ex: ['D:', 'E:'])."""
    buf = ctypes.create_unicode_buffer(256)
    length = kernel32.GetLogicalDriveStringsW(256, buf)
    if not length:
        return []
    drives = [d for d in buf.value.split("\x00") if d]
    return [d.rstrip("\\") for d in drives if kernel32.GetDriveTypeW(d) == DRIVE_CDROM]


def find_ffmpeg():
    """Localiza o executável `ffmpeg` no PATH."""
    return shutil.which("ffmpeg")


def find_vcd_videos(drive_letter, include_segments=False):
    """Localiza arquivos de vídeo em pastas típicas de VCD/SVCD (MPEGAV, MPEG2, SEGMENT)."""
    root = drive_letter.rstrip("\\") + "\\"
    folders = ["MPEGAV", "MPEG2"]
    if include_segments:
        folders.append("SEGMENT")

    found = []
    if not os.path.isdir(root):
        return found

    # Busca case-insensitive pelas pastas alvo
    existing = {name.upper(): os.path.join(root, name) for name in os.listdir(root)}
    for folder in folders:
        folder_path = existing.get(folder)
        if not folder_path or not os.path.isdir(folder_path):
            continue
        for name in sorted(os.listdir(folder_path)):
            upper = name.upper()
            if upper.endswith((".DAT", ".MPG", ".MPEG")):
                full_path = os.path.join(folder_path, name)
                if os.path.isfile(full_path):
                    found.append(full_path)
    return found


def is_riff_cdxa(header):
    """Verifica se o arquivo começa com cabeçalho RIFF/CDXA."""
    return len(header) >= 12 and header[0:4] == b"RIFF" and header[8:12] == b"CDXA"


def extract_cdxa_to_mpg(src_path, dst_mpg_path):
    """
    Lê um arquivo .DAT (RIFF/CDXA) de VCD, remove o cabeçalho RIFF e os
    cabeçalhos/EDC de cada setor de 2352 bytes e grava o fluxo MPEG puro.
    Caso não seja RIFF/CDXA, faz cópia direta.
    """
    total_size = os.path.getsize(src_path)
    start_time = time.time()
    last_print = 0.0
    read_bytes = 0
    written_bytes = 0
    skipped_sectors = 0

    with open(src_path, "rb") as fin, open(dst_mpg_path, "wb") as fout:
        head = fin.read(CDXA_HEADER_SIZE)
        if not is_riff_cdxa(head):
            # Arquivo já é MPEG puro (ex: SVCD MPEG2\*.MPG)
            fout.write(head)
            read_bytes = len(head)
            written_bytes = len(head)
            while True:
                chunk = fin.read(1024 * 1024)
                if not chunk:
                    break
                fout.write(chunk)
                read_bytes += len(chunk)
                written_bytes += len(chunk)
                now = time.time()
                if now - last_print >= 1.0:
                    pct = read_bytes * 100.0 / max(1, total_size)
                    mb = read_bytes / (1024 * 1024)
                    mbps = mb / max(0.1, now - start_time)
                    sys.stdout.write(f"\r  Copiando: {pct:5.1f}% | {mb:6.1f} MB | {mbps:4.2f} MB/s")
                    sys.stdout.flush()
                    last_print = now
            print()
            return written_bytes, 0

        # Encontra o offset exato do chunk 'data' dentro do RIFF (padrão é 44 bytes)
        pos = 12
        data_offset = CDXA_HEADER_SIZE
        fin.seek(pos)
        while pos < 256:
            chunk_hdr = fin.read(8)
            if len(chunk_hdr) < 8:
                break
            cid = chunk_hdr[0:4]
            csize = struct.unpack("<I", chunk_hdr[4:8])[0]
            if cid == b"data":
                data_offset = pos + 8
                break
            pos += 8 + csize + (csize & 1)
            fin.seek(pos)

        fin.seek(data_offset)
        read_bytes = data_offset
        batch_sectors = 256  # ~600 KB por leitura

        while True:
            raw = fin.read(SECTOR_RAW_SIZE * batch_sectors)
            if not raw:
                break
            read_bytes += len(raw)

            out_buf = bytearray()
            n_full = len(raw) // SECTOR_RAW_SIZE
            for i in range(n_full):
                off = i * SECTOR_RAW_SIZE
                sector = raw[off:off + SECTOR_RAW_SIZE]
                if sector[:12] == SECTOR_SYNC:
                    payload = sector[SECTOR_HEADER_SIZE:SECTOR_HEADER_SIZE + SECTOR_DATA_SIZE]
                    # Ignora setores de preenchimento (submode Form 2 sem dados úteis? mantemos se houver conteúdo)
                    out_buf.extend(payload)
                else:
                    skipped_sectors += 1

            if out_buf:
                fout.write(out_buf)
                written_bytes += len(out_buf)

            now = time.time()
            if now - last_print >= 1.0:
                pct = read_bytes * 100.0 / max(1, total_size)
                mb = read_bytes / (1024 * 1024)
                mbps = mb / max(0.1, now - start_time)
                sys.stdout.write(
                    f"\r  Extraindo: {pct:5.1f}% | {mb:6.1f} MB | {mbps:4.2f} MB/s | fora_sync={skipped_sectors}"
                )
                sys.stdout.flush()
                last_print = now

    sys.stdout.write(
        f"\r  Extraindo: 100.0% | {total_size / (1024 * 1024):6.1f} MB | fora_sync={skipped_sectors}\n"
    )
    sys.stdout.flush()
    return written_bytes, skipped_sectors


def convert_mpg_to_mp4(mpg_path, mp4_path, reencode=True):
    """Converte o arquivo MPEG extraído para .mp4 usando ffmpeg."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False, "ffmpeg não encontrado no PATH (instale com: winget install Gyan.FFmpeg)"

    cmd = [ffmpeg, "-y", "-fflags", "+genpts", "-i", mpg_path]
    if reencode:
        cmd += ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-c", "copy"]
    cmd += ["-movflags", "+faststart", mp4_path]

    proc = subprocess.run(cmd)
    if proc.returncode != 0 or not os.path.exists(mp4_path):
        return False, f"ffmpeg retornou código {proc.returncode}"
    return True, None


def next_output_path(base_dir, prefix="vcd_recuperado", ext=".mp4"):
    """Gera um nome único na pasta atual para não sobrescrever vídeos anteriores."""
    idx = 1
    while True:
        candidate = os.path.join(base_dir, f"{prefix}_{idx}{ext}")
        if not os.path.exists(candidate):
            return candidate
        idx += 1


def resolve_output_path(base_dir, custom_file, index):
    """Define o caminho de saída usando `--arquivo` (quando informado) ou numeração automática."""
    if custom_file:
        path = custom_file if os.path.isabs(custom_file) else os.path.join(base_dir, custom_file)
        stem, ext = os.path.splitext(path)
        if not ext:
            ext = ".mp4"
        if index > 1:
            path = f"{stem}_{index}{ext}"
        else:
            path = f"{stem}{ext}"
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        return path
    return next_output_path(base_dir)


def recover_vcd(drive_letter, output_dir, custom_file=None, reencode=True, include_segments=False):
    """Localiza e recupera todos os vídeos de um VCD/SVCD no drive informado."""
    videos = find_vcd_videos(drive_letter, include_segments=include_segments)
    if not videos:
        print(f"Nenhum vídeo de VCD/SVCD encontrado em {drive_letter}\\ (pastas MPEGAV/MPEG2).")
        return

    print(f"Drive {drive_letter} | {len(videos)} arquivo(s) de vídeo encontrado(s):")
    for v in videos:
        mb = os.path.getsize(v) / (1024 * 1024)
        print(f"  - {v} ({mb:.1f} MB)")

    for idx, src in enumerate(videos, start=1):
        out_path = resolve_output_path(output_dir, custom_file, idx)
        stem, ext = os.path.splitext(out_path)
        tmp_mpg = f"{stem}.tmp.mpg"

        print(f"\n[{idx}/{len(videos)}] Extraindo {os.path.basename(src)} -> {out_path}")
        try:
            written, skipped = extract_cdxa_to_mpg(src, tmp_mpg)
        except Exception as exc:
            print(f"  Erro ao ler {src}: {exc}")
            if os.path.exists(tmp_mpg):
                os.remove(tmp_mpg)
            continue

        print(f"  MPEG puro extraído: {written / (1024 * 1024):.1f} MB (setores fora de sync: {skipped})")

        if ext.lower() == ".mpg":
            os.replace(tmp_mpg, out_path)
            print(f"Concluído: {out_path}")
            continue

        print("  Convertendo para MP4 com ffmpeg...")
        ok, err = convert_mpg_to_mp4(tmp_mpg, out_path, reencode=reencode)
        if ok:
            os.remove(tmp_mpg)
            mb = os.path.getsize(out_path) / (1024 * 1024)
            print(f"Concluído: {os.path.basename(out_path)} ({mb:.1f} MB)")
        else:
            fallback_mpg = f"{stem}.mpg"
            os.replace(tmp_mpg, fallback_mpg)
            print(f"Aviso: conversão para MP4 falhou ({err}).")
            print(f"Vídeo bruto preservado em: {fallback_mpg}")


def main():
    parser = argparse.ArgumentParser(description="Recupera vídeos (.DAT) de VCD/SVCD finalizados no Windows.")
    parser.add_argument("--drive", help="Letra do drive óptico (ex: D: ou E:). Se omitido, detecta automaticamente.")
    parser.add_argument("--arquivo", help="Nome ou caminho do arquivo de saída (ex: meu_video.mp4).")
    parser.add_argument("--reencode", action="store_true", help="(Padrão) Recodifica para H.264/AAC para compatibilidade total com players do Windows, TVs e celulares.")
    parser.add_argument("--copiar", action="store_true", help="Faz apenas remux rápido (-c copy) mantendo MPEG-1/MP2 (alguns players do Windows não reproduzem som MP2 em MP4).")
    parser.add_argument("--incluir-segmentos", action="store_true", help="Inclui arquivos da pasta SEGMENT (menus/imagens paradas).")
    args = parser.parse_args()

    output_dir = os.getcwd()
    print(f"Pasta de destino: {output_dir}")

    if args.drive:
        drive = args.drive.rstrip("\\")
        if not drive.endswith(":"):
            drive += ":"
    else:
        drives = list_cdrom_drives()
        if not drives:
            print("Nenhum drive de CD/DVD encontrado no sistema.")
            sys.exit(1)
        drive = drives[0]
        if len(drives) > 1:
            print(f"Drives ópticos detectados: {', '.join(drives)}. Usando {drive} (use --drive para escolher outro).")

    try:
        recover_vcd(
            drive,
            output_dir,
            custom_file=args.arquivo,
            reencode=not args.copiar,
            include_segments=args.incluir_segmentos,
        )
    except Exception as exc:
        print(f"\nErro: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
