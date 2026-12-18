#!/usr/bin/env python3
"""
Recuperador de vídeos de VCD / SVCD (Video CD) finalizados no Windows.

Em VCDs, os vídeos ficam como arquivos .DAT (RIFF/CDXA, setores Mode 2 Form 2
de 2352 bytes) na pasta MPEGAV (ex: AVSEQ01.DAT). Quando o driver do Windows
bloqueia a leitura direta ([Errno 13] Permission denied) ou há setores arranhados,
este script faz fallback automático para leitura direta via SCSI READ CD (0xBE)
e converte o vídeo para .mp4 (H.264 + AAC) usando ffmpeg.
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

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
DRIVE_CDROM = 5

IOCTL_SCSI_PASS_THROUGH_DIRECT = 0x4D014
SCSI_IOCTL_DATA_IN = 1

CDXA_HEADER_SIZE = 44
SECTOR_RAW_SIZE = 2352
SECTOR_HEADER_SIZE = 24  # 12 sync + 4 header + 8 subheader
SECTOR_DATA_SIZE = 2324  # payload MPEG-1/2 útil em Mode 2 Form 2
SECTOR_SYNC = b"\x00" + b"\xff" * 10 + b"\x00"
RAW_CHUNK_SECTORS = 16
MAX_RETRIES = 1

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]
kernel32.CreateFileW.restype = wintypes.HANDLE

kernel32.DeviceIoControl.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
    ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
]
kernel32.DeviceIoControl.restype = wintypes.BOOL

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

kernel32.GetLogicalDriveStringsW.argtypes = [wintypes.DWORD, wintypes.LPWSTR]
kernel32.GetLogicalDriveStringsW.restype = wintypes.DWORD

kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
kernel32.GetDriveTypeW.restype = wintypes.UINT


class ScsiPassThroughDirect(ctypes.Structure):
    _fields_ = [
        ("Length", ctypes.c_ushort),
        ("ScsiStatus", ctypes.c_ubyte),
        ("PathId", ctypes.c_ubyte),
        ("TargetId", ctypes.c_ubyte),
        ("Lun", ctypes.c_ubyte),
        ("CdbLength", ctypes.c_ubyte),
        ("SenseInfoLength", ctypes.c_ubyte),
        ("DataIn", ctypes.c_ubyte),
        ("DataTransferLength", ctypes.c_uint32),
        ("TimeOutValue", ctypes.c_uint32),
        ("DataBuffer", ctypes.c_void_p),
        ("SenseInfoOffset", ctypes.c_uint32),
        ("Cdb", ctypes.c_ubyte * 16),
    ]


class SptdWithSense(ctypes.Structure):
    _fields_ = [
        ("sptd", ScsiPassThroughDirect),
        ("Filler", ctypes.c_uint32),
        ("ucSenseBuf", ctypes.c_ubyte * 32),
    ]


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


def scsi_read_command(handle, cdb_bytes, data_len, timeout_sec=3):
    """Executa um comando SCSI de leitura via IOCTL_SCSI_PASS_THROUGH_DIRECT."""
    data_buf = (ctypes.c_ubyte * data_len)()
    req = SptdWithSense()
    req.sptd.Length = ctypes.sizeof(ScsiPassThroughDirect)
    req.sptd.CdbLength = len(cdb_bytes)
    req.sptd.SenseInfoLength = 32
    req.sptd.DataIn = SCSI_IOCTL_DATA_IN
    req.sptd.DataTransferLength = data_len
    req.sptd.TimeOutValue = timeout_sec
    req.sptd.DataBuffer = ctypes.addressof(data_buf)
    req.sptd.SenseInfoOffset = SptdWithSense.ucSenseBuf.offset

    for i, b in enumerate(cdb_bytes):
        req.sptd.Cdb[i] = b

    returned = wintypes.DWORD(0)
    ok = kernel32.DeviceIoControl(
        handle,
        IOCTL_SCSI_PASS_THROUGH_DIRECT,
        ctypes.byref(req),
        ctypes.sizeof(req),
        ctypes.byref(req),
        ctypes.sizeof(req),
        ctypes.byref(returned),
        None,
    )
    if not ok:
        return None, f"IOCTL falhou (Win32 {ctypes.get_last_error()})"

    if req.sptd.ScsiStatus != 0:
        sk = req.ucSenseBuf[2] & 0x0F
        asc = req.ucSenseBuf[12]
        ascq = req.ucSenseBuf[13]
        return None, f"SCSI status={req.sptd.ScsiStatus} SK={sk:X} ASC={asc:02X} ASCQ={ascq:02X}"

    return bytes(data_buf), None


def configure_fast_error_recovery(handle, retry_count=1):
    """
    Configura Mode Page 0x01 (Read Error Recovery) para reduzir as retentativas
    internas do firmware do drive (de ~30 para 1), evitando travamentos de 10s
    por setor arranhado.
    """
    buf = (ctypes.c_ubyte * 24)()
    req = SptdWithSense()
    req.sptd.Length = ctypes.sizeof(ScsiPassThroughDirect)
    req.sptd.CdbLength = 10
    req.sptd.SenseInfoLength = 32
    req.sptd.DataIn = SCSI_IOCTL_DATA_IN
    req.sptd.DataTransferLength = 24
    req.sptd.TimeOutValue = 10
    req.sptd.DataBuffer = ctypes.addressof(buf)
    req.sptd.SenseInfoOffset = SptdWithSense.ucSenseBuf.offset
    for i, b in enumerate([0x5A, 0, 0x01, 0, 0, 0, 0, 0, 24, 0]):
        req.sptd.Cdb[i] = b
    ret = wintypes.DWORD(0)
    ok = kernel32.DeviceIoControl(
        handle, IOCTL_SCSI_PASS_THROUGH_DIRECT,
        ctypes.byref(req), ctypes.sizeof(req),
        ctypes.byref(req), ctypes.sizeof(req),
        ctypes.byref(ret), None,
    )
    if not ok or req.sptd.ScsiStatus != 0:
        return False

    sel = bytearray(bytes(buf)[:20])
    sel[0] = 0
    sel[1] = 0
    sel[8] &= 0x7F
    sel[10] = 0x20  # TB = 1 (Transfer Block)
    sel[11] = max(0, min(255, retry_count))

    sbuf = (ctypes.c_ubyte * 20)(*sel)
    req2 = SptdWithSense()
    req2.sptd.Length = ctypes.sizeof(ScsiPassThroughDirect)
    req2.sptd.CdbLength = 10
    req2.sptd.SenseInfoLength = 32
    req2.sptd.DataIn = 0  # DATA_OUT
    req2.sptd.DataTransferLength = 20
    req2.sptd.TimeOutValue = 10
    req2.sptd.DataBuffer = ctypes.addressof(sbuf)
    req2.sptd.SenseInfoOffset = SptdWithSense.ucSenseBuf.offset
    for i, b in enumerate([0x55, 0x10, 0, 0, 0, 0, 0, 0, 20, 0]):
        req2.sptd.Cdb[i] = b
    ok2 = kernel32.DeviceIoControl(
        handle, IOCTL_SCSI_PASS_THROUGH_DIRECT,
        ctypes.byref(req2), ctypes.sizeof(req2),
        ctypes.byref(req2), ctypes.sizeof(req2),
        ctypes.byref(ret), None,
    )
    return bool(ok2 and req2.sptd.ScsiStatus == 0)


def read_cd_raw(handle, lba, count):
    """Lê `count` setores brutos (2352 bytes) a partir de `lba` via SCSI READ CD (0xBE)."""
    cdb = [
        0xBE, 0,
        (lba >> 24) & 0xFF, (lba >> 16) & 0xFF, (lba >> 8) & 0xFF, lba & 0xFF,
        (count >> 16) & 0xFF, (count >> 8) & 0xFF, count & 0xFF,
        0xF8,  # Sync + Header + Subheader + User Data + EDC/ECC
        0, 0,
    ]
    return scsi_read_command(handle, cdb, count * SECTOR_RAW_SIZE)


def get_vcd_toc_tracks(drive_letter):
    """Lê a TOC do CD via SCSI READ TOC (0x43) e retorna faixas de vídeo (Track >= 2)."""
    dev_path = f"\\\\.\\{drive_letter.rstrip(':\\')}:"
    handle = kernel32.CreateFileW(
        dev_path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
        None, OPEN_EXISTING, 0, None,
    )
    if handle == INVALID_HANDLE_VALUE:
        raise OSError(f"Não foi possível abrir {dev_path} (Win32 {ctypes.get_last_error()}).")

    try:
        toc, err = scsi_read_command(handle, [0x43, 0, 0, 0, 0, 0, 0, 0x03, 0x24, 0], 0x324)
        if toc is None:
            raise RuntimeError(f"READ TOC falhou: {err}")

        tlen, first, last = struct.unpack(">HBB", toc[:4])
        entries = []
        for i in range(4, min(len(toc), tlen + 2), 8):
            tno = toc[i + 2]
            lba = struct.unpack(">I", toc[i + 4:i + 8])[0]
            entries.append((tno, lba))

        video_tracks = []
        for idx, (tno, start_lba) in enumerate(entries):
            if tno < 2 or tno == 170:
                continue
            next_lba = entries[idx + 1][1] if idx + 1 < len(entries) else start_lba
            if next_lba > start_lba:
                video_tracks.append((tno, start_lba, next_lba - 1))
        return video_tracks
    finally:
        kernel32.CloseHandle(handle)


def extract_raw_cd_track_to_mpg(drive_letter, start_lba, end_lba, dst_mpg_path, max_retries=MAX_RETRIES):
    """Lê uma faixa Mode 2 Form 2 diretamente via SCSI READ CD (0xBE) com retry por setor."""
    dev_path = f"\\\\.\\{drive_letter.rstrip(':\\')}:"
    handle = kernel32.CreateFileW(
        dev_path, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
        None, OPEN_EXISTING, 0, None,
    )
    if handle == INVALID_HANDLE_VALUE:
        raise OSError(f"Não foi possível abrir {dev_path} (Win32 {ctypes.get_last_error()}).")

    total = end_lba - start_lba + 1
    cur = start_lba
    bad_sectors = 0
    written_bytes = 0
    start_time = time.time()
    last_print = 0.0
    consecutive_bad_blocks = 0

    try:
        configure_fast_error_recovery(handle, retry_count=1)
        with open(dst_mpg_path, "wb") as fout:
            while cur <= end_lba:
                # Se vários blocos seguidos falharem, acelera pulando blocos de 64 setores até achar área legível
                step = 64 if consecutive_bad_blocks >= 2 else RAW_CHUNK_SECTORS
                chunk = min(step, end_lba - cur + 1)
                raw, _ = read_cd_raw(handle, cur, chunk)
                if raw is not None:
                    consecutive_bad_blocks = 0
                    buf = bytearray()
                    for i in range(chunk):
                        off = i * SECTOR_RAW_SIZE
                        sec = raw[off:off + SECTOR_RAW_SIZE]
                        if sec[:12] == SECTOR_SYNC:
                            buf.extend(sec[SECTOR_HEADER_SIZE:SECTOR_HEADER_SIZE + SECTOR_DATA_SIZE])
                    if buf:
                        fout.write(buf)
                        written_bytes += len(buf)
                elif consecutive_bad_blocks >= 2:
                    # Área muito danificada: pula o bloco inteiro sem perder tempo setor a setor
                    bad_sectors += chunk
                    fout.write(b"\x00" * (chunk * SECTOR_DATA_SIZE))
                    written_bytes += chunk * SECTOR_DATA_SIZE
                else:
                    # Fallback setor a setor; se 3 setores seguidos falharem, pula o resto do bloco
                    buf = bytearray()
                    seq_err = 0
                    block_had_good = False
                    for off in range(chunk):
                        if seq_err >= 3:
                            rem = chunk - off
                            bad_sectors += rem
                            buf.extend(b"\x00" * (rem * SECTOR_DATA_SIZE))
                            break
                        sraw = None
                        for _ in range(max_retries):
                            sraw, _ = read_cd_raw(handle, cur + off, 1)
                            if sraw is not None:
                                break
                        if sraw is not None and sraw[:12] == SECTOR_SYNC:
                            seq_err = 0
                            block_had_good = True
                            buf.extend(sraw[SECTOR_HEADER_SIZE:SECTOR_HEADER_SIZE + SECTOR_DATA_SIZE])
                        else:
                            seq_err += 1
                            bad_sectors += 1
                            buf.extend(b"\x00" * SECTOR_DATA_SIZE)
                    if buf:
                        fout.write(buf)
                        written_bytes += len(buf)
                    consecutive_bad_blocks = 0 if block_had_good else (consecutive_bad_blocks + 1)

                cur += chunk
                now = time.time()
                if now - last_print >= 1.0 or cur > end_lba:
                    done = cur - start_lba
                    pct = done * 100.0 / total
                    mb = written_bytes / (1024 * 1024)
                    mbps = mb / max(0.1, now - start_time)
                    sys.stdout.write(
                        f"\r  Extraindo (SCSI): {pct:5.1f}% | {mb:6.1f} MB | {mbps:4.2f} MB/s | erros={bad_sectors}"
                    )
                    sys.stdout.flush()
                    last_print = now
        print()
    finally:
        kernel32.CloseHandle(handle)

    return written_bytes, bad_sectors


def find_vcd_videos(drive_letter, include_segments=False):
    """Localiza arquivos de vídeo em pastas típicas de VCD/SVCD (MPEGAV, MPEG2, SEGMENT)."""
    root = drive_letter.rstrip("\\") + "\\"
    folders = ["MPEGAV", "MPEG2"]
    if include_segments:
        folders.append("SEGMENT")

    found = []
    if not os.path.isdir(root):
        return found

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
    Lê um arquivo .DAT (RIFF/CDXA) pelo sistema de arquivos do Windows,
    remove o cabeçalho RIFF e cabeçalhos/EDC dos setores de 2352 bytes.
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
        batch_sectors = 256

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
                    out_buf.extend(sector[SECTOR_HEADER_SIZE:SECTOR_HEADER_SIZE + SECTOR_DATA_SIZE])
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


def finalize_output(tmp_mpg, out_path, reencode):
    """Converte o .tmp.mpg extraído para o formato final (.mp4 ou .mpg)."""
    stem, ext = os.path.splitext(out_path)
    if ext.lower() == ".mpg":
        os.replace(tmp_mpg, out_path)
        print(f"Concluído: {out_path}")
        return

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


def recover_vcd(drive_letter, output_dir, custom_file=None, reencode=True, include_segments=False, force_raw=False, max_retries=MAX_RETRIES):
    """Localiza e recupera todos os vídeos de um VCD/SVCD, usando SCSI direto se o Windows bloquear."""
    videos = [] if force_raw else find_vcd_videos(drive_letter, include_segments=include_segments)

    if videos:
        print(f"Drive {drive_letter} | {len(videos)} arquivo(s) de vídeo encontrado(s):")
        for v in videos:
            mb = os.path.getsize(v) / (1024 * 1024)
            print(f"  - {v} ({mb:.1f} MB)")

        toc_tracks = None
        for idx, src in enumerate(videos, start=1):
            out_path = resolve_output_path(output_dir, custom_file, idx)
            stem, _ = os.path.splitext(out_path)
            tmp_mpg = f"{stem}.tmp.mpg"

            print(f"\n[{idx}/{len(videos)}] Extraindo {os.path.basename(src)} -> {out_path}")
            try:
                written, skipped = extract_cdxa_to_mpg(src, tmp_mpg)
                print(f"  MPEG puro extraído: {written / (1024 * 1024):.1f} MB (fora de sync: {skipped})")
                finalize_output(tmp_mpg, out_path, reencode)
            except (PermissionError, OSError) as exc:
                print(f"  Leitura via Windows bloqueada ({exc}). Alternando para leitura direta SCSI READ CD...")
                if os.path.exists(tmp_mpg):
                    os.remove(tmp_mpg)
                if toc_tracks is None:
                    toc_tracks = get_vcd_toc_tracks(drive_letter)
                if idx - 1 < len(toc_tracks):
                    tno, start_lba, end_lba = toc_tracks[idx - 1]
                    print(f"  Lendo Track {tno} (LBA {start_lba}..{end_lba}) via SCSI...")
                    written, bad = extract_raw_cd_track_to_mpg(drive_letter, start_lba, end_lba, tmp_mpg, max_retries=max_retries)
                    print(f"  MPEG puro extraído: {written / (1024 * 1024):.1f} MB (setores com erro: {bad})")
                    finalize_output(tmp_mpg, out_path, reencode)
                else:
                    print(f"  Track correspondente não encontrada na TOC para {src}.")
        return

    # Fallback completo quando a pasta MPEGAV não está acessível ou --raw foi usado
    print(f"Buscando faixas de vídeo diretamente na TOC de {drive_letter} via SCSI...")
    toc_tracks = get_vcd_toc_tracks(drive_letter)
    if not toc_tracks:
        print(f"Nenhuma faixa de vídeo encontrada em {drive_letter}.")
        return

    for idx, (tno, start_lba, end_lba) in enumerate(toc_tracks, start=1):
        out_path = resolve_output_path(output_dir, custom_file, idx)
        stem, _ = os.path.splitext(out_path)
        tmp_mpg = f"{stem}.tmp.mpg"
        print(f"\n[{idx}/{len(toc_tracks)}] Extraindo Track {tno} (LBA {start_lba}..{end_lba}) -> {out_path}")
        written, bad = extract_raw_cd_track_to_mpg(drive_letter, start_lba, end_lba, tmp_mpg, max_retries=max_retries)
        print(f"  MPEG puro extraído: {written / (1024 * 1024):.1f} MB (setores com erro: {bad})")
        finalize_output(tmp_mpg, out_path, reencode)


def main():
    parser = argparse.ArgumentParser(description="Recupera vídeos (.DAT) de VCD/SVCD no Windows (com fallback SCSI direto).")
    parser.add_argument("--drive", help="Letra do drive óptico (ex: D: ou E:). Se omitido, detecta automaticamente.")
    parser.add_argument("--arquivo", help="Nome ou caminho do arquivo de saída (ex: meu_video.mp4).")
    parser.add_argument("--reencode", action="store_true", help="(Padrão) Recodifica para H.264/AAC para compatibilidade total.")
    parser.add_argument("--copiar", action="store_true", help="Faz apenas remux rápido (-c copy) mantendo MPEG-1/MP2.")
    parser.add_argument("--incluir-segmentos", action="store_true", help="Inclui arquivos da pasta SEGMENT (menus/imagens paradas).")
    parser.add_argument("--raw", action="store_true", help="Força leitura direta das faixas via SCSI READ CD sem passar pelo sistema de arquivos.")
    parser.add_argument("--tentativas", type=int, default=MAX_RETRIES, help="Tentativas por setor em caso de erro de leitura (padrão: 1).")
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
            force_raw=args.raw,
            max_retries=max(1, args.tentativas),
        )
    except Exception as exc:
        print(f"\nErro: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
