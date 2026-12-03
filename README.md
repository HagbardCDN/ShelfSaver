# ShelfSaver

ShelfSaver watches the video folders you choose and shrinks the files that are worth
shrinking by converting them to H.265 on your graphics card (NVIDIA, AMD or Intel). It checks every new file
(length, tracks, plays from start to finish, meaningfully smaller) before it replaces the
original, and it never removes anything you did not agree to. A file that only has soundtracks
removed just has to come out smaller, since nothing else in it changes.

You use it from a web page, and it runs on:

- **Windows 11**: see [Install on Windows](#install-on-windows).
- **Linux** (Debian and Ubuntu), as a service: see [Install as a service](#install-as-a-service-debian-and-ubuntu).
- **Docker**, including Unraid: the image is `ghcr.io/jasonadams1301-web/shelfsaver`, see
  [Docker](#docker-unraid-or-any-linux-host).

Windows is where it has run longest. Linux and Docker are newer and have had less real-world use.

**This app is dumb on purpose.** There are no advanced settings and no secret menu of encoder
knobs. I just wanted to free up some disk space without earning a degree in video compression.
If you came for the fancy version, this isn't it, and I'm thrilled about that.

## Screenshots

These show a fresh install with nothing converted yet, and the folder names are made up.

**Home**

![The home page, with space saved, libraries and history](screenshots/home.png)

**Library**

![A library page, with its stats and history](screenshots/library.png)

**Queue**

![The queue page, with nothing waiting](screenshots/queue.png)

**Settings**

![The settings page, with the scratch disk and holding folder](screenshots/settings.png)

## What it does

- Treats each folder you add as a library, and picks up new files as they arrive.
- Decides for each video whether converting it is worthwhile, and skips the rest.
- Has one setting for how hard to compress: Low, Medium or High.
- Shows each library's space saved, plus every file's old and new size and format, and the
  soundtracks and subtitles found in it.
- Builds new files on a scratch disk you choose, and swaps them in once they pass the checks.
  The last check plays the new file all the way through. A file that only had soundtracks
  removed skips decoding its picture: its video is compared with the original's instead, which
  proves it unchanged and takes about as long as reading the file. **Check new files on the
  graphics card** in Settings plays converted files through on the card, which is much faster for
  large 4K files; a file the card finds a problem with is checked again on the CPU.
- Runs 24/7 unless you add blackout times, when no new files start.
- Converts one file at a time, or up to four at once if you raise **Files converted at once** in
  Settings. Each file needs its own room on the scratch disk and shares the graphics card, so more
  at once only helps a card with encoding power to spare. Lowering it lets files already under way
  finish.
  Each library can also have its own lower limit in its Options, so for example big movies run one
  at a time while TV episodes use the other slots.
- Can keep replaced originals in a holding folder until you clear them.
- Can remove soundtracks that aren't in your default language (English unless you change it),
  except on dubbed movies. This is off unless you turn it on.
- Can remove commentary soundtracks: tracks the file marks, or titles, as commentary, such as a
  director's commentary. The main soundtrack is never removed, so a file whose audio is all
  commentary is left as it is. This is off unless you turn it on for a library.
- Can shrink H.265 files that are far bigger than they need to be. It tests a short sample first
  and only converts when the file would come out at least 25% smaller. HDR files are left as
  they are. This is off unless you turn it on for a library.
- Never converts Dolby Vision video, since converting would lose the Dolby Vision picture. The
  soundtrack and commentary options above still apply to these files: the video is copied over
  untouched, and the new file must still have its Dolby Vision information before it replaces
  the original.
- Shows drive health on Windows (Settings, then Drive health): what Windows reports for every
  disk behind your libraries and scratch disk, including each disk in a Storage Spaces array, with
  temperature, hours and errors where the disk provides them. It checks every hour and warns on
  Home when Windows rates a disk or storage array as not healthy. It never changes anything on a
  disk, and it doesn't pause conversions. Not available on Linux or in Docker.
- Offers logs and status over a read-only MCP connection.
- Can update itself from Settings, either to releases only or also to test versions from the
  `dev` branch (see [Branches, test versions and version numbers](#branches-test-versions-and-version-numbers)).

## Install on Windows

You need Windows 11, an NVIDIA, AMD or Intel graphics card and an internet connection.
ShelfSaver uses whichever one works (see [Which graphics card is used](#which-graphics-card-is-used)).

1. Download or copy this folder to the PC.
2. Open PowerShell as administrator (right-click PowerShell, choose "Run as administrator").
3. Run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
   ```

The script installs Python and FFmpeg if they are missing, puts the program in
`C:\Program Files\ShelfSaver`, sets it to start with the PC, opens its port on
Domain, Private and Public networks, and prints the web address (port 8642) at the end.

Your settings, history and login live in `C:\ProgramData\ShelfSaver`. Only administrators
can open that folder.

To update, get the newer copy of this folder and run the same command again. The new version
is built first, then swapped in; if anything goes wrong the old version is put back. Your data
is left alone. Run setup from a folder outside `C:\Program Files\ShelfSaver`.

Or update from inside ShelfSaver: on **Settings**, press **Check for updates**. If a newer
release is out, its notes are shown with an **Update** button. Pressing it finishes the file
being converted, downloads the release from GitHub and runs the same setup in the background;
the page comes back on the new version a minute or two later, or tells you why it didn't.
ShelfSaver only contacts GitHub when you press one of those buttons. A pause you set stays in
place through the update. On Linux and Docker, Check for updates tells you a new version is out
and how to update.

## Uninstall on Windows

In PowerShell as administrator:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Uninstall
```

This stops ShelfSaver and removes the startup task, the firewall rule and the program folder.
Your settings and history are kept. To delete those too, add `-RemoveData`. Your video
libraries, holding folders and scratch disks are never touched.

## Running on Linux and Docker

ShelfSaver runs on Linux as a service (installer below), by hand, or in Docker. Converting
needs either an NVIDIA card (NVENC, the default) or an Intel GPU (Quick Sync, see below) with a
matching FFmpeg. The test suite and an end-to-end check of the real app have been run on Debian
and Ubuntu; NVENC has run on Linux through the 12 GPU tests (RTX 5070 Ti, FFmpeg 7.1.5 inside the
image), Quick Sync on Linux on an Intel UHD 770.

**FFmpeg version matters for HDR.** FFmpeg 6.1 (the one in Ubuntu 24.04) silently drops the HDR10
mastering and light-level metadata when encoding with `hevc_nvenc`; 7.1.5, 8.0.1 and 9.0.2 keep it.
Use 7.1 or newer. The Docker image does.

### Install as a service (Debian and Ubuntu)

From this folder:

```bash
sudo ./scripts/install.sh --media /srv/media
```

The script installs FFmpeg and Python if they are missing, puts the program in `/opt/shelfsaver`,
keeps settings, history and the login in `/var/lib/shelfsaver`, and sets ShelfSaver up as a systemd
service. The service starts at boot, restarts itself if it stops, and runs as the owner of the media
folder (never as root), so converted files keep their owner. The script also checks that a graphics
card can convert (ShelfSaver itself picks which one each time it starts), opens port 8642 if ufw or
firewalld is running, and prints the web address at the end.

To update, get the newer copy of this folder and run the same command again. You can leave out
`--media` this time: the folders already set are kept. The new version is built first, then
swapped in. If it doesn't start, the old version and its settings are put back.

| Option | What it does |
|---|---|
| `--media DIR` | Folder your libraries are in (repeat for several). Needed the first time. |
| `--scratch DIR` | Folder a scratch disk may be in (repeat for several). Needed before you can choose a scratch disk in Settings. |
| `--user NAME` | Account to run as. Default: the owner of the first media folder. |
| `--encoder nvenc\|qsv` | Check only this encoder, and always use it (written into the settings). Without it, ShelfSaver picks whichever works. |
| `--uninstall` | Remove the service, the firewall rule and the program. Settings and history are kept. |
| `--remove-data` | With `--uninstall`: also delete the settings, history and login. |

- **Logs:** `journalctl -u shelfsaver -f`, plus `/var/lib/shelfsaver/logs/shelfsaver.log`, which the
  web page shows.
- **Drivers:** the script doesn't install GPU drivers. For NVIDIA, install the NVIDIA driver. For
  Intel, see "Intel Quick Sync" below.
- **The account needs write access to the top folder of the drive** your libraries are on, because
  ShelfSaver keeps its `incoming` and `holding` folders there.
- **What has been run:** Ubuntu 26.04 (under WSL) with an RTX 4060 Ti. Each of these was run:
  - install, then a real NVENC conversion swapped in with the owner kept;
  - start at boot;
  - update;
  - a broken update rolled back to the old version with byte-identical settings;
  - uninstall, with and without `--remove-data`.

  It has not been run on Debian or with Intel Quick Sync yet.
- Your video libraries, holding folders and scratch disks are never touched by the script.

### Run it by hand

Install FFmpeg and Python 3.10 or newer, then from this folder:

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
SHELFSAVER_DATA=/var/lib/shelfsaver SHELFSAVER_MEDIA_ROOTS=/media SHELFSAVER_SCRATCH_ROOTS=/scratch .venv/bin/python -m shelfsaver
```

| Setting | What it does |
|---|---|
| `SHELFSAVER_MEDIA_ROOTS` | Folders libraries may be in (separate several with `:`). **Required on Linux.** |
| `SHELFSAVER_SCRATCH_ROOTS` | Folders the scratch disk may be in. Required before a scratch disk can be chosen. |
| `SHELFSAVER_DATA` | Where settings, history and the login are kept. Default `~/.local/share/ShelfSaver`. |
| `SHELFSAVER_PORT` | Web page port. Default 8642. |
| `SHELFSAVER_HOST` | Network address the web page listens on. Default `0.0.0.0` (every network). Use `127.0.0.1` to allow only this machine, e.g. behind a reverse proxy on the same machine. |
| `SHELFSAVER_TRUSTED_PROXIES` | Reverse proxies whose `X-Forwarded-For` / `X-Forwarded-Proto` headers are believed (comma-separated addresses or networks, or `*`). Default: none. See "Security notes" below. |
| `SHELFSAVER_ENCODER` | `auto` (default: whichever works, see [Which graphics card is used](#which-graphics-card-is-used)), or `nvenc`, `qsv`, `vaapi` (AMD on Linux) or `amf` (AMD on Windows) to always use that one. |
| `SHELFSAVER_QSV_DEVICE` | Quick Sync only. Linux: the render node, default `/dev/dri/renderD128`. Windows: the DirectX adapter number, only needed if the PC has more than one GPU. |
| `SHELFSAVER_VAAPI_DEVICE` | AMD on Linux only: the render node, default `/dev/dri/renderD128`. Only needed with more than one GPU. |

The same names can go in `config.json` in the data folder as `media_roots`, `scratch_roots`,
`port`, `host`, `trusted_proxies`, `encoder`, `qsv_device` and `vaapi_device`; the environment
wins if both are set.

### Docker (Unraid, or any Linux host)

The image is published as `ghcr.io/jasonadams1301-web/shelfsaver` (`latest`, or a version such as
`0.6.2`). It has FFmpeg 7.1 (`hevc_nvenc`, `hevc_qsv` and `hevc_vaapi`), Intel's media driver,
Mesa's driver for AMD cards and ShelfSaver, and is about 950 MB, almost all of it FFmpeg's
libraries. Each release publishes a new
image, and the latest release is rebuilt every week to pick up Debian's security fixes.

```bash
# Intel Quick Sync or AMD (ShelfSaver finds which):
docker run -d --name shelfsaver -p 8642:8642 --device /dev/dri \
  -e PUID=99 -e PGID=100 \
  -v /path/to/appdata:/config -v /path/to/media:/media -v /path/to/scratch:/scratch \
  ghcr.io/jasonadams1301-web/shelfsaver:latest
# NVIDIA (needs the NVIDIA Container Toolkit):
docker run -d --name shelfsaver -p 8642:8642 --gpus all -e PUID=99 -e PGID=100 \
  -v /path/to/appdata:/config -v /path/to/media:/media -v /path/to/scratch:/scratch \
  ghcr.io/jasonadams1301-web/shelfsaver:latest
```

To build the image yourself instead, run `docker build -t shelfsaver .` in this folder and use
`shelfsaver` as the image name. To update, pull the image again and recreate the container; your
settings and history in `/config` are kept.

The folders you mount must be writable by the user in `PUID` / `PGID`. If they are not, ShelfSaver
cannot use them (Settings says "ShelfSaver can't write to that scratch folder", for example). On
Unraid the shares already belong to nobody / users (99 / 100).

| Setting | What it does |
|---|---|
| `/config` | Settings, history, login and the log. Keep it on persistent storage. |
| `/media` | Where the libraries are (`SHELFSAVER_MEDIA_ROOTS` already points here). |
| `/scratch` | The work disk each new file is built on (`SHELFSAVER_SCRATCH_ROOTS` already points here). Choose it in Settings: nothing is converted until a scratch disk is set. A fast disk is best. |
| `PUID` / `PGID` | The user and group ShelfSaver runs as. Default 99 / 100 (Unraid's nobody / users). Use the owner of your library so nothing else loses access to converted files. Where ShelfSaver is allowed to (it needs to run as root, or already as that owner), converted files and the `ShelfSaver/incoming` and `ShelfSaver/holding` folders it creates are given the owner, group and permissions of the library's folder; if it is refused, one warning goes to the log and the work carries on. Folders that already exist are never changed. Every library on a drive shares these two folders, so they follow the first library that needed them: keep one owner per drive. |
| `UMASK` | Permissions for files the container itself creates. Default 022. Converted files copy the original's permissions instead. |

- The container starts as root only to fix the ownership of `/config` and to join the group that
  owns the GPU device (read from the device, since its number differs between hosts), then drops to
  `PUID:PGID`. Starting it with Docker's `user:` option instead also works.
- Logs go to the container's output (`docker logs`) and also to the log file the web page reads.
- `docker stop` shuts down in order and exits 0. The health check asks `/healthz`, which
  also proves the database can be read, so a hung app is noticed and not only a closed port.
- **Intel's non-free media driver:** the image includes `intel-media-va-driver-non-free` (needed for
  Quick Sync) under Intel's licence. The licence text is in the image at
  `/usr/share/doc/intel-media-va-driver-non-free/copyright`.
- **Unraid:** `docker/shelfsaver-unraid.xml` is a template; copy it to
  `/boot/config/plugins/dockerMan/templates-user/`. It uses the published image. For Intel or AMD
  keep the `/dev/dri` device. For NVIDIA add `--runtime=nvidia` to Extra Parameters and remove the
  `/dev/dri` device. The Encoder setting defaults to `auto`; a container made from an older
  template keeps the value it was saved with (`qsv`), so change it to `auto` (or `vaapi`) after
  moving to an AMD card.
- **What has been run** (the image started the normal way, as 99:100, then driven through its own
  web API: one library per quality level, a synthetic H.264 file in each, converted, verified and
  swapped in by ShelfSaver itself):
  - *Quick Sync*, a Linux server with an Intel UHD 770 (`--device /dev/dri`): all three levels converted
    to H.265, played start to finish, and kept the original's owner and permissions. The health
    check reported healthy and `docker stop` exited 0.
  - *NVIDIA*, RTX 5070 Ti through the NVIDIA Container Toolkit (`--gpus all`) under WSL2: the same
    result. The 12 NVENC tests also pass inside the container.
  - Not run: a real Unraid install from the template, or an NVIDIA GPU on a native Linux host (WSL2
    exposes the GPU through `/dev/dxg`, not `/dev/nvidia*`). On Windows, use the Windows install
    rather than Docker.

### Which graphics card is used

Unless you set one, ShelfSaver picks the encoder itself each time it starts. On Windows it tries
NVIDIA, then AMD, then Intel; on Linux and in Docker NVIDIA, then Intel, then AMD (Intel's Linux
driver also answers AMD's route, so Intel goes first to keep Quick Sync on Intel machines). It
uses the first that can really encode (a one-frame test). A new graphics card therefore needs no
settings change. If none works yet (for example a driver still
loading after an update), the home page says "No graphics card encoder found" and ShelfSaver
looks again every minute; nothing is marked as failed. Between files it also moves back up to a
better card that has started working, so a slow NVIDIA driver after a reboot doesn't leave it on
the CPU's built-in graphics.

To always use one, set `SHELFSAVER_ENCODER` (or `"encoder"` in `config.json`) to `nvenc`, `qsv`,
`vaapi` or `amf`. Do that on a PC with two kinds of graphics where the order above picks the
wrong one, for example a Linux PC with Intel built-in graphics and a Radeon card.

### AMD (AMF, Windows)

Used automatically on a Windows PC with an AMD Radeon card (`hevc_amf`, in the full FFmpeg build
the installer uses).

- **The Low / Medium / High numbers were measured on an RX 9070 XT** (QP 23, 25 and 28), matched
  to NVENC's picture quality on the same clips. At the same quality the Radeon made noticeably
  smaller files. Tested on Windows: 8-bit, 10-bit, HDR10 with its metadata, deinterlacing, MP4,
  and a whole file through the worker. Older Radeon cards will work too, but their encoders are
  older and may look a little softer at the same level.
- **A PC with Ryzen built-in graphics and a Radeon card** may convert on the built-in graphics,
  which is slower. Choosing the card is not offered yet.
- **The GPU tile on the home page shows a dash** for AMD, as for Intel.

### AMD (VAAPI, Linux and Docker)

Used automatically on Linux with an AMD Radeon card and no NVIDIA or Intel GPU (`hevc_vaapi`,
through Mesa's open-source driver). This is a different driver from Windows, so its quality
levels are measured separately.

- **Needs** Mesa's VAAPI driver (`mesa-va-drivers` on Debian and Ubuntu; already in the Docker
  image) and access to the card's render node (in Docker: `--device /dev/dri`).
- **The Low / Medium / High numbers are provisional** until they are measured on an RX 9000
  series card under Linux. Older Radeon cards will work too, but may look a little softer at the
  same level.
- **Only AMD cards are picked this way.** Intel's Linux driver answers VAAPI too, so "auto" uses
  VAAPI only when the card reports AMD's vendor id; an Intel machine stays on Quick Sync (and if
  Quick Sync can't start, install Intel's packages listed below rather than use VAAPI).
- **A PC with Intel built-in graphics and a Radeon card** picks Intel; set
  `SHELFSAVER_ENCODER=vaapi` to use the Radeon card (and `SHELFSAVER_VAAPI_DEVICE` if it isn't
  `/dev/dri/renderD128`).
- **The GPU tile on the home page shows a dash**, as for Intel.

### Intel Quick Sync (QSV)

Used automatically when there is no NVIDIA card (and, on Windows, no AMD card), or set
`SHELFSAVER_ENCODER=qsv`. Needs an
Intel GPU and an FFmpeg built with `hevc_qsv`.

- **Linux:** FFmpeg needs Intel's media driver and the oneVPL runtime (on Debian:
  `intel-media-va-driver-non-free libvpl2 libmfx-gen1.2`; the driver is in the non-free
  component). ShelfSaver must be able to open the render node, so in Docker pass the device in
  (`--device /dev/dri/renderD128`).
- **Windows:** uses D3D11, selected automatically. Checked on an Intel Arc Pro B70 in a PC that
  also has an AMD card: the Intel GPU was found on its own, so `SHELFSAVER_QSV_DEVICE` is only
  needed to choose between two Intel GPUs. On a PC that also has an NVIDIA or AMD card, add
  `"encoder": "qsv"` to `C:\ProgramData\ShelfSaver\config.json` to use the Intel GPU instead,
  then restart ShelfSaver.
- **Checked on Windows (Intel Arc Pro B70):** ShelfSaver's own command and checks passed on 8-bit
  MKV and MP4 (`hvc1` tag), interlaced (deinterlaced) and 10-bit HDR10 sources, with the HDR10
  colour tags, mastering display and light level data kept. The full test suite also passed there.
- **Checked on Linux (Intel UHD 770):** ShelfSaver itself scanned, converted, verified and replaced
  an 8-bit MKV. The 10-bit, MP4 (`hvc1` tag, HDR colour tags) and deinterlace cases were run as the
  same ffmpeg commands directly, not yet through ShelfSaver's own conversion.
- **Quality numbers were measured.** Low/Medium/High map to Quick Sync quality 17/19/21 (lower is a
  better picture and a bigger file). On 12 clips from 6 H.264 TV episodes (streaming-quality
  sources), that came out at about 65% / 47% / 36% of the original size, with VMAF scores of
  92.6 / 91.7 / 90.8 (VMAF compares the new file to the original: 100 is identical, around 90 is very good).
  Quick Sync's scale is not NVENC's: 17 looks like NVENC's Medium (26) and 21 looks like its High (30).
  Savings depend a lot on the picture: a grainy source can shrink little or not at all, and is then
  skipped. Use `scripts/make_compare_clips.py --encoder qsv` on your own files to check.
- **The GPU tile on the home page shows a dash** for Quick Sync: Intel offers no simple reading that
  doesn't need extra permissions, and a made-up number would mislead.

Things that differ from Windows, and why:

- **Folders must be named up front.** On Windows you pick a drive. A Linux machine has one big
  folder tree, and the folder picker would otherwise let anyone who signs in browse all of it.
  Libraries and the picker are limited to the media roots (symlinks are followed, so a link
  inside a root cannot lead outside it).
- **A library can't be the top of a mounted volume.** ShelfSaver keeps its `incoming` and
  `holding` folders at the top of the volume a library is on, so replacing a file is a single
  rename on one filesystem and can never be cut off halfway. In Docker, map a parent folder
  (such as your whole media share to `/media`) and add libraries inside it.
- **Nothing is ever overwritten.** Linux's rename silently replaces an existing file, unlike
  Windows. ShelfSaver asks the kernel to refuse instead (`renameat2` with `RENAME_NOREPLACE`)
  and falls back to checking first on filesystems that can't.
- **Files in use.** Linux lets a file be replaced while another program has it open, so a
  replaced file is never "waiting, in use" the way it can be on Windows.
- **Stopping.** `SIGTERM` (what `docker stop` and systemd send) stops the worker in order.
  If ShelfSaver is killed outright (`kill -9`), ffmpeg is not tied to it as it is on Windows, and
  may finish on its own into the scratch folder. It never writes to a library.
- **No HTTPS yet.** The web page is plain HTTP on every network interface, as on Windows, so the
  password and session cookie cross your network unencrypted. Keep it on a trusted network or put
  it behind a reverse proxy that adds HTTPS. To listen on one address only, set
  `SHELFSAVER_HOST` (see the settings table).
- **Logs.** Logs go to `logs/shelfsaver.log` in the data folder, not to the terminal.
- **Unraid.** Tested on Unraid's share layer: file identity survives renames and the no-replace
  rename works, which the replace step depends on.

## Security notes

ShelfSaver has a password (set on first visit), allows 5 failed logins a minute per address and
signs the browser in with a cookie that JavaScript cannot read. For anything beyond a trusted home
network:

- **Use HTTPS in front of it** (a reverse proxy). The page itself speaks plain HTTP, so a password
  typed on an untrusted network can be read. Over HTTPS the sign-in cookie is marked `Secure`
  automatically, so the browser never sends it over plain HTTP.
- **Tell it which proxy to believe** with `SHELFSAVER_TRUSTED_PROXIES` (the proxy's address as
  ShelfSaver sees it; in Docker often the network's gateway such as `172.17.0.1`). Without it the
  `X-Forwarded-*` headers are ignored, so behind a proxy the cookie is not marked `Secure` and the
  login limit sees the proxy's address, shared by every visitor, instead of each visitor's. Do not
  use `*` unless only the proxy can reach ShelfSaver's port.
- **Set the password before exposing the port.** The first person to open the page chooses the
  password, so until you have, anyone who can reach the port can claim the install.
- A request that changes something (pause, resume, retry, ignore, add a library, change a
  setting) is refused when the browser says it came from another web page, even one served from
  another port on the same machine. Scripts and `curl` are not affected.
- The database file (`shelfsaver.db`, which holds the MCP token) is made readable by its owner
  only, whatever the `UMASK` is.
- Every page and answer carries a Content-Security-Policy (the browser only runs ShelfSaver's own
  script and refuses to be framed), `X-Content-Type-Options`, `X-Frame-Options` and
  `Referrer-Policy`. API answers are marked not to be cached, because one contains the MCP token.
- `GET /healthz` answers `{"ok": true}` without a login, for health checks and uptime monitors.
  It returns 503 if the database cannot be read and reveals nothing else.

## Stopping ShelfSaver

ShelfSaver restarts itself if it is stopped (and checks every few minutes), so ending the task in
Task Manager will not keep it stopped. To stop it until you want it back, in PowerShell as
administrator:

```powershell
Disable-ScheduledTask -TaskName ShelfSaver
Stop-ScheduledTask -TaskName ShelfSaver
```

To turn it back on: `Enable-ScheduledTask -TaskName ShelfSaver` then `Start-ScheduledTask -TaskName ShelfSaver`.

## Compare Low, Medium and High

This tool makes short clips from one of your files at each setting. The installer puts it at
`C:\Program Files\ShelfSaver\scripts\make_compare_clips.py`. Run it from PowerShell as administrator:

```powershell
& "C:\Program Files\ShelfSaver\venv\Scripts\python.exe" "C:\Program Files\ShelfSaver\scripts\make_compare_clips.py" --source "D:\Media\Movies\Example.mkv" --start 600 --seconds 30 --out "D:\Clips"
```

(From a development copy of this folder, `scripts\make_compare_clips.py` works the same way.)

This writes `Example Original.mkv`, `Example Low.mkv`, `Example Medium.mkv` and
`Example High.mkv` into the output folder and prints how big each one is. The output folder
must not be inside the folder of the source video. The source is never changed.

## Development

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
```

Tests marked `gpu` need a working hardware encoder; they use whichever one this machine has
(NVIDIA, AMD or Intel) and are skipped if there is none. The tests also run on Linux
(`python -m pytest -m "not gpu"`, with `ffmpeg` and `git` installed); the few that check
Windows-only behaviour, such as exclusive file locks, are skipped there and marked in the code.

### Branches, test versions and version numbers

New features go to the `dev` branch first. When `dev` has been tried and is good, it is merged
into `main` and released.

- **Releases** are made from `main`, with a GitHub release tagged like `v0.8.4`. Their version is
  plain: `0.8.4`. Publishing one builds the Docker image as `:0.8.4` and `:latest`.
- **Test versions** are whatever is on `dev`. Their version is the release they lead up to, plus a
  build number: `0.8.4.dev1`, `0.8.4.dev2` and so on. Every push to `dev` raises the build number,
  so each test version is newer than the one before. A push to `dev` also builds the Docker image
  as `:dev`. No GitHub release is needed for a test version.
- Versions sort as `0.8.3` < `0.8.4.dev1` < `0.8.4.dev2` < `0.8.4` < `0.8.5.dev1`. A test version
  comes before the release it leads up to.

**Getting test versions.** In Settings, under Updates, tick **Get test versions from the dev
branch**. Check for updates then offers the newest of the latest release and the `dev` branch.
On Windows, Update installs it the same way as a release. Docker users are told to pull `:dev`.
When the release a test version led up to comes out, the server is offered that release. If you
untick the box, you stay on the test version you have until the next release, which is offered as
usual. Nothing is ever downgraded.

**Releasing.** Merge `dev` into `main`, change the version on `main` from `0.8.4.devN` to `0.8.4`,
and publish a GitHub release tagged `v0.8.4`. Then set `dev` to `0.8.5.dev1` for the next round.

## Licence

Apache License 2.0. See `LICENSE`.
