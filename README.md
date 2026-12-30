# iPod Nano Loader (6th Generation)

Cross-platform toolkit (Linux & macOS) for preparing, downloading, tagging, verifying, and managing music libraries for an **Apple iPod Nano 6th Generation**.

## Platform Support

| Feature | Linux | macOS (Apple Silicon / Intel) |
| :--- | :--- | :--- |
| Music library download (`yt-dlp` / Spotify metadata) | Yes | Yes |
| iPod-safe AAC 256k 44.1 kHz LC encoding (`ffmpeg`) | Yes | Yes |
| Apple Music / Deezer cover fetching & album verification | Yes | Yes |
| Auto-detect mounted iPod & safe eject | Yes (`udisksctl` / `umount`) | Yes (`/Volumes` + `diskutil eject`) |
| Direct `iTunesCDB` signing & sync (`libgpod` + `libhashab`) | Yes | **Not supported natively** (see below) |

### Note for macOS users

Homebrew does not ship `libgpod` or `libhashab` (and `libhashab` has no native Apple Silicon `.dylib` required to sign `iTunesCDB` for the Nano 6G). On macOS, use this app to download, encode, verify, and tag your `.m4a` library, then sync the resulting folders to your iPod via **Finder / Apple Music**.

## Setup (Any User)

### 1. System dependencies

- **Linux (Arch / CachyOS):** `ffmpeg`, `yt-dlp`, `libgpod`, `libhashab-git` (AUR), `glib2`, `pkg-config`
- **macOS:** `brew install ffmpeg yt-dlp`

### 2. Python environment

```bash
cd herramienta
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configuration

Copy the template (optional — defaults auto-detect `~/Music` or `~/Música` and standard mount directories):

```bash
cp config.example.json config.json
```

For Spotify API metadata lookups, prefer environment variables instead of storing secrets in `config.json`:

```bash
export SPOTIFY_CLIENT_ID="your_id"
export SPOTIFY_CLIENT_SECRET="your_secret"
```

### 4. Run

```bash
python3 main.py
```

## License

Licensed under the [MIT License](LICENSE). Attribution to Axel Adolfo Morales Caro (`@AXLAAF`) is required in copies or substantial portions of the software.
