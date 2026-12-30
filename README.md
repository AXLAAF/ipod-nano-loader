# iPod Nano Loader (6th Generation)

Linux toolkit and technical guide for managing, repairing, and syncing music libraries on an **Apple iPod Nano 6th Generation** without iTunes.

## What This Solves

- Rebuilds corrupted `iTunesDB` and compressed `iTunesCDB` databases via `libgpod` so the iPod Nano 6G firmware recognizes synced tracks reliably.
- Creates and verifies the required `/iPod_Control/Music/F00`–`F49` folder structure.
- Downloads and converts audio tracks to hardware-friendly **AAC 256 Kbps (`.m4a`)** with embedded cover art and metadata using `yt-dlp` and `ffmpeg`.
- Documents recovery workflows (Disk Mode recovery, ghost-track cleanup, and `SysInfo`/`SysInfoExtended` initialization).

## Repository Structure

- `herramienta/` — Sync scripts and database utilities for Linux.
- `Docs/` — Additional technical documentation and notes.
- `CONTEXTO_IPOD_NANO_6G.md` — Full hardware/firmware troubleshooting guide for Linux (Arch / CachyOS).

## Requirements

- Linux with `libgpod`
- `python3`
- `yt-dlp` and `ffmpeg` (for AAC 256k `.m4a` audio preparation)

## License

Licensed under the [MIT License](LICENSE). Attribution to Axel Adolfo Morales Caro (`@AXLAAF`) is required in copies or substantial portions of the software.
