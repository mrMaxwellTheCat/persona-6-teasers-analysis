#!/usr/bin/env -S uv run --script
# /// script
# dependencies = ["numpy", "cupy-cuda13x[ctk]"]
# ///
"""Asistente: baja un vídeo de YouTube (entero o un tramo), guarda cada fotograma como AVIF y quita los repetidos.

Pasos: vídeo, descarga, fotogramas, medir parecidos, elegir similitud y aplicar. Te pregunta los datos en cada
uno y enseña el progreso. Antes de borrar nada muestra cuántos fotogramas se quedan y cuántos se descartan
según la similitud que elijas, y lo descartado va a la papelera (gio trash), así que se puede deshacer.

Todo el trabajo pesado va en la GPU y con prioridad mínima: NVDEC decodifica, tonemap_opencl pasa el HDR10
a SDR, NVENC codifica cada fotograma como un AVIF independiente y CuPy compara y promedia.

Uso: ./frames-wizard.py
"""
import curses
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from collections import deque
from pathlib import Path

import cupy as cp
import numpy as np

# Dos fotogramas se fusionan si la diferencia media de su peor bloque, en niveles de 0 a 255, no pasa de:
# - la distancia elegida, en bloques de 16 px: así no se pierde un detalle pequeño (un icono, un borde que se mueve 1 px);
# - la distancia * COARSE_RATIO en bloques de 240 px: así no se funde un paso de un fundido, que cambia poco en toda la imagen.
# Medido en un tráiler 4K: el ruido de compresión llega a 4.5 fino y 1.41 grueso; el cambio real más pequeño
# visto da 10.2 fino, y los fundidos, más de 4 grueso. FINE es el valor inicial de la pantalla.
FINE, COARSE_RATIO = 5.0, 0.3
# shortcut: cada fotograma se mide solo contra los WINDOW siguientes, así que un grupo no pasa de WINDOW + 1
# fotogramas; subirlo si con distancias altas quieres grupos más largos.
WINDOW = 8
STAGES = 6
TONEMAP = ("format=p010,hwupload,tonemap_opencl=tonemap=hable:transfer=bt709:matrix=bt709:primaries=bt709:"
           "range=pc:format=nv12,hwdownload,format=nv12")

os.nice(19)
subprocess.run(["ionice", "-c3", "-p", str(os.getpid())], check=True)  # ffmpeg, yt-dlp y gio lo heredan

# ---------------------------------------------------------------- interfaz
TTY = sys.stdout.isatty()
paint = lambda code, text: f"\033[{code}m{text}\033[0m" if TTY else text
step_no = 0


def stage(name):
    global step_no
    step_no += 1
    print(("\033[2J\033[H" if TTY else "") + paint("1;34", f"\n▸ Paso {step_no}/{STAGES} · {name}") + "\n")


def say(text):
    print(f"  {text}")


def note(text):
    print(paint("2", f"  {text}"))


def ask(prompt, default=""):
    hint = paint("2", f" [{default}]") if default else ""
    return input(f"  {paint('1', prompt)}{hint} ").strip() or default


def confirm(prompt, default=True):
    answer = ask(f"{prompt} ({'S/n' if default else 's/N'})").lower()
    return default if not answer else answer[0] in "sy"


def bar(done, total, label=""):
    filled = 40 * done // max(total, 1)
    print(f"\r  [{'█' * filled}{'·' * (40 - filled)}] {done}/{total} {label}", end="", flush=True)


def seconds(text):
    """'3:36:45', '36:45' o '45' a segundos; ValueError si no es una hora válida."""
    parts = text.split(":")
    if not 1 <= len(parts) <= 3 or not all(re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
        raise ValueError(text)
    total = 0.0
    for p in parts:
        total = total * 60 + float(p)
    return total


assert seconds("3:36:45") == 13005 and seconds("1:05") == 65 and seconds("7.5") == 7.5
hms = lambda s: f"{int(s // 3600)}h{int(s % 3600 // 60):02d}m{int(s % 60):02d}s"


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout


# ---------------------------------------------------------------- 1. vídeo
stage("Vídeo")
say("Pega la URL de YouTube o la ruta de un vídeo que ya tengas.")
while True:
    source = ask("URL o archivo:")
    local = Path(source).expanduser()
    if local.is_file():
        video, url = local.resolve(), None
        break
    try:
        title, duration, resolution, drange = run(["yt-dlp", "-f", "bv*+ba/b", "--print",
                                                   "%(title)s\n%(duration)s\n%(resolution)s\n%(dynamic_range)s",
                                                   source]).splitlines()[-4:]
        url = source
        break
    except (subprocess.CalledProcessError, ValueError):
        say(paint("33", "⚠ No es un archivo ni una URL que yt-dlp entienda. Prueba otra vez."))

section = None
if url:
    say("")
    say(f"{paint('1', title)}")
    note(f"{hms(float(duration))} · {resolution} · {drange}")
    say("")
    dest = Path(ask("Carpeta de destino:", str(Path.cwd()))).expanduser()
    note("Para bajar solo un tramo, escribe las horas como 3:36:45. Enter deja el vídeo entero.")
    while True:
        start, end = ask("Desde:", "principio"), ask("Hasta:", "final")
        try:
            a = 0.0 if start == "principio" else seconds(start)
            b = float(duration) if end == "final" else seconds(end)
            if not 0 <= a < b <= float(duration) + 1:
                raise ValueError
            break
        except ValueError:
            say(paint("33", f"⚠ Tramo no válido: el inicio va antes del final y los dos dentro de {hms(float(duration))}."))
    if (a, b) != (0.0, float(duration)):
        section = (start if start != "principio" else "0", end if end != "final" else "inf", a, b)

    # ------------------------------------------------------------ 2. descarga
    stage("Descarga")
    note("Si el archivo ya está en la carpeta, yt-dlp no lo vuelve a bajar.")
    with tempfile.NamedTemporaryFile("r", suffix=".txt") as pathfile:
        cmd = ["yt-dlp", "-f", "bv*+ba/b", "--merge-output-format", "mkv", "-P", str(dest),
               "--print-to-file", "after_move:filepath", pathfile.name]
        if section:
            # Sin recodificar: el corte cae en el keyframe más cercano y el vídeo puede empezar un poco antes o después.
            cmd += ["--download-sections", f"*{section[0]}-{section[1]}",
                    "-o", f"%(title)s [%(id)s] {hms(section[2])}-{hms(section[3])}.%(ext)s"]
        subprocess.run(cmd + [url], check=True)
        video = Path(pathfile.read().splitlines()[-1])
    say(paint("32", f"✓ {video.name}"))
else:
    stage("Descarga")
    note("Es un archivo local: no hay nada que bajar.")

# ---------------------------------------------------------------- 3. fotogramas
stage("Fotogramas")


def probe(entries, *extra):
    return run(["ffprobe", "-v", "error", *extra, "-select_streams", "v:0", "-show_entries", entries,
                "-of", "default=nw=1:nk=1", str(video)]).split()


codec, w, h, pix_fmt, transfer = probe("stream=codec_name,width,height,pix_fmt,color_transfer")
w, h = int(w), int(h)
# Flags de paquete en vez de pict_type: no hay que decodificar el vídeo. En AV1 el orden de paquetes es el de
# presentación y cada I-frame es keyframe; los fotogramas se numeran en ese orden.
flags = probe("packet=flags")
if transfer == "arib-std-b67":
    sys.exit("Vídeo HDR HLG: este asistente solo pasa a SDR el HDR10 (PQ).")
hdr = transfer == "smpte2084"
# shortcut: el HDR10 se pasa a SDR de rango completo y el SDR se deja como viene, suponiendo BT.709 de rango limitado,
# que es lo que da YouTube; un SDR con otra matriz o rango saldría con los colores etiquetados mal.
DECODE = ["ffmpeg", "-v", "error",
          *(["-init_hw_device", "opencl=ocl:0.0", "-filter_hw_device", "ocl"] if hdr else []),
          "-hwaccel", "cuda", *(["-c:v", "av1"] if codec == "av1" else []),  # el AV1 nativo admite NVDEC; libdav1d no
          "-i", str(video), "-map", "0:v:0", "-vf", TONEMAP if hdr else "format=nv12", "-fps_mode", "passthrough"]
TAGS = ["-color_range", "pc" if hdr else "tv", "-colorspace", "bt709", "-color_trc", "bt709", "-color_primaries", "bt709"]
ysize, cw, ch = w * h, (w + 1) // 2 * 2, (h + 1) // 2

say(f"{video.name}")
note(f"{len(flags)} fotogramas · {w}x{h} · {codec} · {'HDR10, se pasa a SDR' if hdr else 'SDR'}")
say("")
folder = video.with_name(video.stem + "_frames_avif")
existing = sorted(folder.glob("[0-9]" * 6 + ".avif"))
if existing and confirm(f"Ya hay {len(existing)} fotogramas en {folder.name}. ¿Los reutilizo?"):
    note("Se reutilizan; no se extrae nada.")
    qp = None
else:
    note("Calidad del AVIF: QP más bajo es más calidad y más tamaño. 40 da 55-57 dB de PSNR (casi sin pérdida).")
    while not (qp := ask("QP (0-255):", "40")).isdigit() or not 0 <= int(qp) <= 255:
        say(paint("33", "⚠ Tiene que ser un número entre 0 y 255."))


def encode(qp):
    """NVENC: cada fotograma como IDR (no acepta GOP 1, por eso GOP 2 y keyframe forzado) y un AVIF por keyframe."""
    return ["-c:v", "av1_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "constqp", "-qp", str(qp), "-g", "2", "-bf", "0",
            "-force_key_frames", "expr:1", "-forced-idr", "1", *TAGS, "-f", "segment", "-segment_format", "avif",
            "-segment_time", "0.0001", "-reset_timestamps", "1", "-segment_start_number", "1"]


if qp is not None:
    folder.mkdir(exist_ok=True)
    say("")
    with subprocess.Popen([*DECODE, *encode(qp), "-progress", "pipe:1", "-nostats", str(folder / "%06d.avif")],
                          stdout=subprocess.PIPE, text=True) as ff:
        for line in ff.stdout:
            if line.startswith("frame="):
                bar(int(line[6:]), len(flags), "fotogramas")
    print()
    if ff.returncode:
        sys.exit(f"ffmpeg terminó con código {ff.returncode}")
    say(paint("32", f"✓ Fotogramas en {folder}"))
    qp_used = qp
else:
    qp_used = "40"  # shortcut: los promedios de fotogramas reutilizados salen con QP 40; preguntar si se reutilizan a menudo

frames = sorted(folder.glob("[0-9]" * 6 + ".avif"))
if not frames:
    sys.exit(f"No hay fotogramas NNNNNN.avif en {folder}")
assert len(flags) >= int(frames[-1].stem), f"El vídeo tiene {len(flags)} fotogramas y la carpeta llega a {frames[-1].name}"
is_i = lambda f: "K" in flags[int(f.stem) - 1]

# ---------------------------------------------------------------- 4. medir parecidos
stage("Medir parecidos")
total_frames = len(frames)
by_hash = {}
for k, f in enumerate(frames, 1):
    by_hash.setdefault(hashlib.blake2b(f.read_bytes()).digest(), []).append(f)
    bar(k, total_frames, "duplicados exactos")
print()
dups = []
for group in by_hash.values():
    keep = next((f for f in group if is_i(f)), group[0])
    dups += [f for f in group if f is not keep]
frames = [f for f in frames if f not in set(dups)]


def video_frames():
    """Fotogramas NV12 en la GPU, numerados desde 1: los originales, sin la pérdida del AVIF."""
    with subprocess.Popen([*DECODE, "-f", "rawvideo", "-"], stdout=subprocess.PIPE) as ff:
        buf, n = np.empty(ysize + cw * ch, np.uint8), 0
        while got := ff.stdout.readinto(buf):
            n += 1
            assert got == buf.size, f"Fotograma {n} cortado: {got} de {buf.size} bytes"
            yield n, cp.asarray(buf)
        ff.stdout.close()
    assert ff.returncode == 0, f"ffmpeg terminó con código {ff.returncode}"


def block_max(diff, block):
    hb, wb = diff.shape[0] // block, diff.shape[1] // block
    return diff[:hb * block, :wb * block].reshape(hb, block, wb, block).mean((1, 3)).max()


def distances(a, b):
    """Peor bloque fino (16 px) y grueso (240 px) entre dos fotogramas NV12."""
    diff = cp.abs(a.astype(cp.float32) - b.astype(cp.float32))
    luma = diff[:ysize].reshape(h, w)
    chroma = diff[ysize:].reshape(ch, cw // 2, 2)
    # El croma va a media resolución: su bloque es la mitad para cubrir la misma zona de la imagen.
    worst = lambda block: float(max(block_max(luma, block), block_max(chroma[..., 0], block // 2),
                                    block_max(chroma[..., 1], block // 2)))
    return worst(16), worst(240)


def plan(metrics, fine):
    """Grupos de índices consecutivos. metrics[i][d - 1] = distancias entre el fotograma i y el i + d."""
    groups = []
    for j in range(len(metrics)):
        # Se compara con el primero del grupo, no con el anterior: así un movimiento lento no se acumula.
        first = groups[-1][0] if groups else None
        if first is not None and j - first <= len(metrics[first]):
            fine_d, coarse_d = metrics[first][j - first - 1]
        else:
            fine_d = coarse_d = float("inf")
        if fine_d <= fine and coarse_d <= fine * COARSE_RATIO:
            groups[-1].append(j)
        else:
            groups.append([j])
    return groups


# El fotograma 2 se parece al 1 pero no al 0, que es el primero del grupo: empieza un grupo nuevo.
assert plan([[(1, 0), (9, 0)], [(1, 0)], []], 5) == [[0, 1], [2]]
# Fino dentro del límite pero grueso por encima (2 > 5 * 0.3): es un fundido y no se fusiona.
assert plan([[(1, 2)], []], 5) == [[0], [1]]

index = {int(f.stem): i for i, f in enumerate(frames)}
metrics, window = [[] for _ in frames], deque(maxlen=WINDOW)
for n, img in video_frames():
    if (j := index.get(n)) is not None:
        for i, prev in window:
            metrics[i].append(distances(prev, img))
        window.append((j, img))
    bar(n, len(flags), "fotogramas medidos en la GPU")
print()


# ---------------------------------------------------------------- 5. elegir similitud
def summary(fine):
    groups = plan(metrics, fine)
    fused = [g for g in groups if len(g) > 1]
    with_i = [g for g in fused if any(is_i(frames[j]) for j in g)]
    averaged = [g for g in fused if g not in with_i]
    gone = lambda gs: sum(len(g) - 1 for g in gs)
    return groups, [
        f"Distancia máxima: {fine:.1f} (bloques de 16 px; {fine * COARSE_RATIO:.2f} en bloques de 240 px)",
        "Referencia: hasta 4.5 es ruido de compresión; desde 10 ya funde movimiento real.",
        "",
        f"Se mantienen {len(groups)} de {total_frames} fotogramas. Se descartan {total_frames - len(groups)}:",
        f"  {len(dups)} duplicados exactos",
        f"  {gone(averaged)} fundidos en {len(averaged)} promedios",
        f"  {gone(with_i)} junto a un I-frame, que se conserva",
    ]


def choose(scr, fine):
    curses.curs_set(0)
    while True:
        _, lines = summary(fine)
        scr.erase()
        header = [f"▸ Paso {step_no}/{STAGES} · Elegir similitud", ""]
        for y, line in enumerate(header + lines + ["", "←/→ ±0.5   ↑/↓ ±5   Enter aplica   q sale sin tocar nada"]):
            scr.addnstr(y, 0, line, scr.getmaxyx()[1] - 1, curses.A_BOLD if y == 0 else 0)
        key = scr.getch()
        if key in (10, 13, curses.KEY_ENTER):
            return fine
        if key == ord("q"):
            return None
        fine = max(0.0, fine + {curses.KEY_RIGHT: 0.5, curses.KEY_LEFT: -0.5, curses.KEY_UP: 5, curses.KEY_DOWN: -5}.get(key, 0))


step_no += 1
fine = curses.wrapper(choose, FINE)
if fine is None:
    sys.exit("Cancelado: no se ha tocado ningún fotograma.")
groups, lines = summary(fine)

# ---------------------------------------------------------------- 6. aplicar
stage("Aplicar")
for line in lines[:1] + lines[3:]:
    say(line)
say("")
# Primero se codifican todos los promedios en un solo ffmpeg; los originales solo se tocan si acaba bien.
averaged = [g for g in groups if len(g) > 1 and not any(is_i(frames[j]) for j in g)]
to_average = {j: g for g in averaged for j in g}
made = []
if averaged:
    tmp = Path(tempfile.mkdtemp(dir=folder))  # en la misma carpeta, para que rename no copie entre discos
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "nv12", "-s", f"{w}x{h}", "-r", "60",
                            "-i", "-", *encode(qp_used), str(tmp / "%06d.avif")], stdin=subprocess.PIPE)
    total, done = None, 0
    for n, img in video_frames():
        bar(done, len(averaged), "promedios en la GPU")
        if (g := to_average.get(index.get(n))) is None:
            continue
        total = img.astype(cp.float32) if index[n] == g[0] else total + img
        if index[n] == g[-1]:
            enc.stdin.write(cp.rint(total / len(g)).astype(cp.uint8).get().tobytes())
            done += 1
    enc.stdin.close()
    bar(done, len(averaged), "promedios en la GPU")
    print()
    assert enc.wait() == 0, f"ffmpeg terminó con código {enc.returncode}; no se ha tocado ningún fotograma"
    made = sorted(tmp.glob("*.avif"))
    assert len(made) == len(averaged), f"Salieron {len(made)} promedios de {len(averaged)}; no se ha tocado ningún fotograma"

if dups:
    subprocess.run(["gio", "trash", *map(str, dups)], check=True)
averaged_files = iter(made)
fused = [g for g in groups if len(g) > 1]
for k, g in enumerate(fused, 1):
    files = [frames[j] for j in g]
    keep = next((f for f in files if is_i(f)), None)
    subprocess.run(["gio", "trash", *map(str, (f for f in files if f != keep))], check=True)
    if not keep:
        next(averaged_files).rename(files[0])
    bar(k, len(fused), "grupos aplicados")
print()
if made:
    tmp.rmdir()

say("")
say(paint("32", f"✓ Listo. Quedan {len(groups)} de {total_frames} fotogramas en:"))
say(str(folder))
note("Lo descartado está en la papelera: gio trash --list para verlo, o restáuralo desde Dolphin.")
