#!/usr/bin/env python3
"""
Recuperador de vídeos de DVDs não finalizados (Windows).

Lê diretamente os setores do drive óptico via SCSI Pass-Through Direct
(IOCTL_SCSI_PASS_THROUGH_DIRECT), localiza faixas com fluxo de vídeo
MPEG-2/VOB (assinatura 00 00 01 BA) e salva os vídeos recuperados na
pasta atual onde o script está sendo executado.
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

# --- Constantes Win32 / SCSI ---
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
DRIVE_CDROM = 5

IOCTL_SCSI_PASS_THROUGH_DIRECT = 0x4D014
SCSI_IOCTL_DATA_IN = 1
SECTOR_SIZE = 2048
CHUNK_SECTORS = 32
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


def scsi_read_command(handle, cdb_bytes, data_len, timeout_sec=30):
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
        err = ctypes.get_last_error()
        return None, f"IOCTL falhou (erro Win32 {err})"

    if req.sptd.ScsiStatus != 0:
        sk = req.ucSenseBuf[2] & 0x0F
        asc = req.ucSenseBuf[12]
        ascq = req.ucSenseBuf[13]
        return None, f"SCSI status={req.sptd.ScsiStatus} SK={sk:X} ASC={asc:02X} ASCQ={ascq:02X}"

    return bytes(data_buf), None


def read_sectors(handle, lba, count):
    """Lê `count` setores a partir de `lba` usando SCSI READ(10)."""
    cdb = [
        0x28, 0,
        (lba >> 24) & 0xFF, (lba >> 16) & 0xFF, (lba >> 8) & 0xFF, lba & 0xFF,
        0,
        (count >> 8) & 0xFF, count & 0xFF,
        0,
    ]
    return scsi_read_command(handle, cdb, count * SECTOR_SIZE)


def get_disc_tracks(handle):
    """Consulta READ DISC INFORMATION (0x51) e READ TRACK INFORMATION (0x52)."""
    disc_info, err = scsi_read_command(handle, [0x51, 0, 0, 0, 0, 0, 0, 0, 34, 0], 34)
    if disc_info is None:
        return None, err

    disc_status = disc_info[2] & 0x03
    first_track = disc_info[5] | (disc_info[10] << 8)
    last_track = disc_info[6] | (disc_info[11] << 8)

    tracks = []
    for t in range(1, max(last_track, 1) + 10):
        cdb = [0x52, 0x01, 0, 0, 0, t & 0xFF, 0, 0, 36, 0]
        ti, terr = scsi_read_command(handle, cdb, 36)
        if ti is None:
            break
        track_num = ti[2] | (ti[32] << 8)
        blank = (ti[6] >> 6) & 1
        start_lba = struct.unpack(">I", ti[8:12])[0]
        track_size = struct.unpack(">I", ti[24:28])[0]
        last_rec = struct.unpack(">I", ti[28:32])[0]
        tracks.append({
            "track": track_num,
            "blank": bool(blank),
            "start_lba": start_lba,
            "size": track_size,
            "last_rec": last_rec,
        })

    return {"status": disc_status, "tracks": tracks}, None


def parse_vts_ifo_duration(ifo_bytes):
    """Extrai duração aproximada do primeiro PGC de um arquivo VTS_01_0.IFO."""
    try:
        pgcit_sec = struct.unpack(">I", ifo_bytes[0xCC:0xD0])[0]
        pgcit_off = pgcit_sec * SECTOR_SIZE
        if pgcit_off == 0 or pgcit_off + 16 > len(ifo_bytes):
            return None
        pgc_rel = struct.unpack(">I", ifo_bytes[pgcit_off + 12:pgcit_off + 16])[0]
        pgc = pgcit_off + pgc_rel
        if pgc + 7 >= len(ifo_bytes):
            return None
        progs = ifo_bytes[pgc + 2]
        cells = ifo_bytes[pgc + 3]
        h, m, s = ifo_bytes[pgc + 4], ifo_bytes[pgc + 5], ifo_bytes[pgc + 6]
        return f"{h:02X}:{m:02X}:{s:02X} ({progs} capítulos, {cells} células)"
    except Exception:
        return None


def next_output_path(base_dir, prefix="video_recuperado", ext=".mp4"):
    """Gera um nome de arquivo único na pasta atual para não sobrescrever vídeos anteriores."""
    idx = 1
    while True:
        candidate = os.path.join(base_dir, f"{prefix}_{idx}{ext}")
        if not os.path.exists(candidate):
            return candidate
        idx += 1


def find_ffmpeg():
    """Localiza o executável `ffmpeg` no PATH."""
    return shutil.which("ffmpeg")


def convert_mpg_to_mp4(mpg_path, mp4_path, reencode=False):
    """Converte um arquivo MPEG-2 (.mpg) para .mp4 usando ffmpeg."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False, "ffmpeg não encontrado no PATH (instale com: winget install Gyan.FFmpeg)"

    cmd = [ffmpeg, "-y", "-fflags", "+genpts", "-i", mpg_path]
    if reencode:
        cmd += ["-c:v", "libx264", "-crf", "18", "-preset", "medium", "-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-c", "copy"]
    cmd += ["-movflags", "+faststart", mp4_path]

    proc = subprocess.run(cmd)
    if proc.returncode != 0 or not os.path.exists(mp4_path):
        return False, f"ffmpeg retornou código {proc.returncode}"
    return True, None


def trim_trailing_non_vob(filepath):
    """Remove setores finais de BUP/padding após o último pack MPEG-2 (00 00 01 BA)."""
    file_size = os.path.getsize(filepath)
    total_sectors = file_size // SECTOR_SIZE
    scan_start = max(0, total_sectors - 1024)
    last_vob_sector = -1

    with open(filepath, "rb") as f:
        f.seek(scan_start * SECTOR_SIZE)
        for sec in range(scan_start, total_sectors):
            data = f.read(SECTOR_SIZE)
            if len(data) == SECTOR_SIZE and data[:4] == b"\x00\x00\x01\xBA":
                last_vob_sector = sec

    if last_vob_sector >= 0 and last_vob_sector + 1 < total_sectors:
        new_size = (last_vob_sector + 1) * SECTOR_SIZE
        with open(filepath, "r+b") as f:
            f.truncate(new_size)
        return new_size
    return file_size


def rip_track_to_file(handle, start_lba, end_lba, out_path):
    """Extrai os setores [start_lba..end_lba] para `out_path` com retry por setor."""
    total = end_lba - start_lba + 1
    cur = start_lba
    bad_sectors = 0
    zero_sector = b"\x00" * SECTOR_SIZE
    start_time = time.time()
    last_print = 0.0

    with open(out_path, "wb") as out_f:
        while cur <= end_lba:
            chunk = min(CHUNK_SECTORS, end_lba - cur + 1)
            data, _ = read_sectors(handle, cur, chunk)
            if data is not None:
                out_f.write(data)
                cur += chunk
            else:
                for offset in range(chunk):
                    sdata = None
                    for _ in range(MAX_RETRIES):
                        sdata, _ = read_sectors(handle, cur + offset, 1)
                        if sdata is not None:
                            break
                    if sdata is not None:
                        out_f.write(sdata)
                    else:
                        bad_sectors += 1
                        out_f.write(zero_sector)
                cur += chunk

            now = time.time()
            if now - last_print >= 1.0 or cur > end_lba:
                done = cur - start_lba
                pct = done * 100.0 / total
                mb = done * SECTOR_SIZE / (1024 * 1024)
                elapsed = max(0.1, now - start_time)
                mbps = mb / elapsed
                sys.stdout.write(
                    f"\r  Progresso: {pct:5.1f}% | {mb:7.1f} MB | {mbps:4.2f} MB/s | erros={bad_sectors}"
                )
                sys.stdout.flush()
                last_print = now

    print()
    return bad_sectors


def resolve_output_path(base_dir, custom_file, track_index):
    """Define o caminho de saída usando `--arquivo` (quando informado) ou numeração automática."""
    if custom_file:
        path = custom_file if os.path.isabs(custom_file) else os.path.join(base_dir, custom_file)
        stem, ext = os.path.splitext(path)
        if not ext:
            ext = ".mp4"
        if track_index > 1:
            path = f"{stem}_{track_index}{ext}"
        else:
            path = f"{stem}{ext}"
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        return path
    return next_output_path(base_dir)


def recover_dvd(drive_letter, output_dir, custom_file=None, reencode=False):
    """Inspeciona o DVD no drive informado e recupera todas as faixas de vídeo."""
    dev_path = f"\\\\.\\{drive_letter.rstrip(':\\')}:"
    handle = kernel32.CreateFileW(
        dev_path,
        GENERIC_READ | GENERIC_WRITE,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        None,
        OPEN_EXISTING,
        0,
        None,
    )
    if handle == INVALID_HANDLE_VALUE:
        err = ctypes.get_last_error()
        raise OSError(f"Não foi possível abrir {dev_path} (erro Win32 {err}).")

    try:
        info, err = get_disc_tracks(handle)
        if info is None:
            raise RuntimeError(f"Erro ao consultar disco em {drive_letter}: {err}")

        status_map = {0: "Vazio", 1: "Não finalizado (incompleto)", 2: "Finalizado"}
        print(f"Drive {drive_letter} | Status do disco: {status_map.get(info['status'], info['status'])}")

        video_tracks = []
        for tr in info["tracks"]:
            if tr["blank"] or tr["size"] == 0:
                print(f"  Track {tr['track']}: vazia/reservada (LBA {tr['start_lba']}, {tr['size']} setores)")
                continue

            end_lba = tr["last_rec"] if tr["last_rec"] >= tr["start_lba"] else (tr["start_lba"] + tr["size"] - 1)
            head, _ = read_sectors(handle, tr["start_lba"], 1)
            if head is None:
                print(f"  Track {tr['track']}: ilegível no início (LBA {tr['start_lba']})")
                continue

            if head.startswith(b"DVDVIDEO-VTS"):
                ifo_data, _ = read_sectors(handle, tr["start_lba"], min(32, end_lba - tr["start_lba"] + 1))
                dur = parse_vts_ifo_duration(ifo_data) if ifo_data else None
                print(f"  Track {tr['track']}: metadados DVDVIDEO-VTS" + (f" -> {dur}" if dur else ""))
            elif head[:4] == b"\x00\x00\x01\xBA":
                mb = (end_lba - tr["start_lba"] + 1) * SECTOR_SIZE / (1024 * 1024)
                print(f"  Track {tr['track']}: VÍDEO MPEG-2/VOB encontrado! (LBA {tr['start_lba']}..{end_lba}, ~{mb:.1f} MB)")
                video_tracks.append((tr["track"], tr["start_lba"], end_lba))
            else:
                # Verifica os primeiros setores caso haja cabeçalho antes do primeiro pack VOB
                found_vob = False
                for probe in range(tr["start_lba"], min(tr["start_lba"] + 64, end_lba + 1)):
                    sec, _ = read_sectors(handle, probe, 1)
                    if sec and sec[:4] == b"\x00\x00\x01\xBA":
                        mb = (end_lba - probe + 1) * SECTOR_SIZE / (1024 * 1024)
                        print(f"  Track {tr['track']}: VÍDEO encontrado em LBA {probe}..{end_lba} (~{mb:.1f} MB)")
                        video_tracks.append((tr["track"], probe, end_lba))
                        found_vob = True
                        break
                if not found_vob:
                    print(f"  Track {tr['track']}: dados desconhecidos (LBA {tr['start_lba']}..{end_lba})")

        if not video_tracks:
            print("\nNenhuma faixa de vídeo MPEG-2/VOB foi encontrada neste disco.")
            return

        for idx, (track_num, start_lba, end_lba) in enumerate(video_tracks, start=1):
            out_path = resolve_output_path(output_dir, custom_file, idx)
            stem, ext = os.path.splitext(out_path)
            tmp_mpg = f"{stem}.tmp.mpg"
            print(f"\nExtraindo Track {track_num} -> {out_path}")
            bad = rip_track_to_file(handle, start_lba, end_lba, tmp_mpg)
            trim_trailing_non_vob(tmp_mpg)

            if ext.lower() == ".mpg":
                os.replace(tmp_mpg, out_path)
                final_size = os.path.getsize(out_path)
                gb = final_size / (1024 ** 3)
                print(f"Concluído: {os.path.basename(out_path)} ({final_size:,} bytes / {gb:.2f} GB, setores com erro: {bad})")
            else:
                print("Convertendo para MP4 com ffmpeg...")
                ok, conv_err = convert_mpg_to_mp4(tmp_mpg, out_path, reencode=reencode)
                if ok:
                    os.remove(tmp_mpg)
                    final_size = os.path.getsize(out_path)
                    gb = final_size / (1024 ** 3)
                    print(f"Concluído: {os.path.basename(out_path)} ({final_size:,} bytes / {gb:.2f} GB, setores com erro: {bad})")
                else:
                    fallback_mpg = f"{stem}.mpg"
                    os.replace(tmp_mpg, fallback_mpg)
                    print(f"Aviso: conversão para MP4 falhou ({conv_err}).")
                    print(f"Vídeo bruto preservado em: {fallback_mpg} (setores com erro: {bad})")
    finally:
        kernel32.CloseHandle(handle)


def main():
    parser = argparse.ArgumentParser(description="Recupera vídeos de DVDs não finalizados no Windows.")
    parser.add_argument("--drive", help="Letra do drive de DVD (ex: D: ou E:). Se omitido, detecta automaticamente.")
    parser.add_argument("--arquivo", help="Nome ou caminho do arquivo de saída (ex: meu_video.mp4).")
    parser.add_argument("--reencode", action="store_true", help="Recodifica para H.264/AAC ao gerar MP4 (mais lento, compatibilidade máxima).")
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
            print("Nenhum drive de DVD/CD encontrado no sistema.")
            sys.exit(1)
        drive = drives[0]
        if len(drives) > 1:
            print(f"Drives ópticos detectados: {', '.join(drives)}. Usando {drive} (use --drive para escolher outro).")

    try:
        recover_dvd(drive, output_dir, custom_file=args.arquivo, reencode=args.reencode)
    except Exception as exc:
        print(f"\nErro: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
