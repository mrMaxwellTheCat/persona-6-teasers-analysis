"""Generación de mosaicos WebP 4x4 etiquetados y exportación PNG de candidatos."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from p6_pipeline.models import (
    MOSAIC_COLS,
    MOSAIC_ROWS,
    MOSAIC_TILE_H,
    MOSAIC_TILE_W,
    SCHEMA_VERSION,
    PreconditionError,
)
from p6_pipeline.state import read_json, write_json_atomic
from p6_pipeline.trash import trash_paths

FONT_CANDIDATES = (
    "/usr/share/fonts/adwaita-sans-fonts/AdwaitaSans-Regular.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


def _load_label_font(size: int = 18) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def export_candidate_png(prepared_image: Path, out_png: Path) -> Path:
    """Decodifica un fotograma preparado (AVIF/imagen) a PNG sin pérdida de forma atómica."""
    if out_png.is_file() and out_png.stat().st_size > 0:
        return out_png
    out_png.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_png.with_name(out_png.name + ".tmp")
    with Image.open(prepared_image) as im:
        rgb = im.convert("RGB")
        rgb.save(tmp_path, format="PNG")
    os.replace(tmp_path, out_png)
    return out_png


def build_mosaics(
    source_dir: Path,
    repo_root: Path,
    cols: int = MOSAIC_COLS,
    rows: int = MOSAIC_ROWS,
    tile_w: int = MOSAIC_TILE_W,
    tile_h: int = MOSAIC_TILE_H,
    force: bool = False,
    on_progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Construye mosaicos WebP etiquetados y mosaics_index.json a partir de prepared/."""
    manifest = read_json(source_dir / "frames_manifest.json")
    if manifest is None:
        raise PreconditionError("Falta frames_manifest.json; ejecuta primero la preparación.")

    prepared_dir = source_dir / "prepared"
    kept = [
        e
        for e in manifest.get("frames", [])
        if e.get("disposition") == "kept" and (prepared_dir / f"{e['frame_id']}.avif").is_file()
    ]
    if not kept:
        raise PreconditionError("No hay fotogramas preparados en prepared/ para construir mosaicos.")

    mosaics_dir = source_dir / "mosaics"
    mosaics_dir.mkdir(parents=True, exist_ok=True)
    index_path = mosaics_dir / "mosaics_index.json"

    if force:
        existing = sorted(mosaics_dir.glob("*.webp"))
        if existing:
            trash_paths(existing)
    elif index_path.is_file():
        existing_idx = read_json(index_path)
        if existing_idx and all(
            (mosaics_dir / Path(m["path"]).name).is_file() for m in existing_idx.get("mosaics", [])
        ):
            return existing_idx

    per_sheet = cols * rows
    total_sheets = (len(kept) + per_sheet - 1) // per_sheet
    font = _load_label_font(18)
    sheets: list[dict[str, Any]] = []

    for sheet_idx in range(total_sheets):
        chunk = kept[sheet_idx * per_sheet : (sheet_idx + 1) * per_sheet]
        canvas = Image.new("RGB", (cols * tile_w, rows * tile_h), (15, 20, 25))
        draw = ImageDraw.Draw(canvas)

        for pos, entry in enumerate(chunk):
            r, c = divmod(pos, cols)
            x0, y0 = c * tile_w, r * tile_h
            frame_path = prepared_dir / f"{entry['frame_id']}.avif"
            with Image.open(frame_path) as im:
                rgb = im.convert("RGB")
                rgb.thumbnail((tile_w, tile_h), Image.Resampling.LANCZOS)
                ox = x0 + (tile_w - rgb.width) // 2
                oy = y0 + (tile_h - rgb.height) // 2
                canvas.paste(rgb, (ox, oy))

            label = f"#{entry['frame_id']} · {entry['source_timestamp_hms']}"
            bbox = draw.textbbox((0, 0), label, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            draw.rectangle([x0 + 6, y0 + 6, x0 + 18 + tw, y0 + 14 + th], fill=(10, 12, 16))
            draw.text((x0 + 12, y0 + 9), label, fill=(245, 250, 255), font=font)

        mosaic_id = f"mosaic-{sheet_idx + 1:03d}"
        out_path = mosaics_dir / f"{mosaic_id}.webp"
        tmp_path = out_path.with_name(out_path.name + ".tmp")
        canvas.save(tmp_path, format="WEBP", quality=88, method=4)
        os.replace(tmp_path, out_path)

        rel_path = str(out_path.relative_to(repo_root))
        sheets.append(
            {
                "mosaic_id": mosaic_id,
                "path": rel_path,
                "frame_ids": [e["frame_id"] for e in chunk],
            }
        )
        if on_progress is not None:
            on_progress(sheet_idx + 1, total_sheets)

    index = {
        "schema_version": SCHEMA_VERSION,
        "event_slug": manifest["event_slug"],
        "source_key": manifest["source_key"],
        "grid_cols": cols,
        "grid_rows": rows,
        "tile_width": tile_w,
        "tile_height": tile_h,
        "mosaics": sheets,
    }
    write_json_atomic(index_path, index)
    return index
