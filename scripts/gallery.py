"""Gallery tooling for Agent Toast desktop mate characters.

    python scripts/gallery.py validate            check every characters/<id>/
    python scripts/gallery.py index               rebuild index.json
    python scripts/gallery.py import --issue N    turn submission issue N into characters/N/
                       [--model-out F]            (body from $ISSUE_BODY; a 3D model goes to F)
    python scripts/gallery.py preview --issue N --out F --report R --image-url U
                                                  check issue N and draw its preview

The app reads index.json and the images straight from this repo, and holds
them to the same rules checked here: mood file names only, at most 8MB per
image, bytes that really are the format the extension says. A character's id
is the number of the issue it was submitted in.

A 3D character is a `.vrm` model. Its folder holds only the manifest (with
the model's size and SHA-256) and a card image drawn by renderer/; the model
itself is an asset of the `models` release, `<id>.vrm`, so tens of MB never
enter the git history.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import struct
import sys
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent

MOODS = ["idle", "working", "done", "ask", "error", "pet", "poke"]
EXTS = ["webp", "png", "gif"]
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_ZIP_BYTES = 64 * 1024 * 1024
MAX_SIDE = 4096
MANIFEST = "manifest.json"
MODEL_EXT = ".vrm"
MAX_MODEL_BYTES = 60 * 1024 * 1024
RENDERER = ROOT / "renderer"
KIND_SPRITE, KIND_VRM = "sprite", "vrm"
# Card image of a 3D character, the only file next to its manifest
CARD_FILE = "preview.webp"
SHA256 = re.compile(r"[0-9a-f]{64}")

# Issue form dropdown values start with the licence id, then a description.
LICENSES = ["CC0-1.0", "CC-BY-4.0", "CC-BY-NC-4.0", "gallery-only"]

# Headings of the issue form fields (.github/ISSUE_TEMPLATE/character.yml).
FIELD_NAME = "캐릭터 이름 / Name"
FIELD_AUTHOR = "작가 / Author"
FIELD_DESCRIPTION = "소개 / Description"
FIELD_LICENSE = "라이선스 / License"
FIELD_ZIP = "캐릭터 zip / Character zip"

# Below this share of transparent border pixels, the background is taken as
# painted in: the app finds the character's outline by its alpha channel.
MIN_TRANSPARENT_BORDER = 0.9

ATTACHMENT = re.compile(
    r"https://github\.com/(?:user-attachments/files|[\w.-]+/[\w.-]+/files)/\d+/[^\s)\]]+?\.zip"
)


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # What the form says (name, author, license): what the gallery will show
    submission: dict | None = None
    # What a 3D model says about itself (`vrm_meta`), for the maintainer
    model: dict | None = None

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)


def is_mood_file(name: str) -> bool:
    stem, dot, ext = name.partition(".")
    return bool(dot) and stem in MOODS and ext in EXTS


def mood_order(name: str) -> tuple[int, int]:
    stem, _, ext = name.partition(".")
    return MOODS.index(stem), EXTS.index(ext)


def has_signature(name: str, data: bytes) -> bool:
    ext = name.rpartition(".")[2]
    if ext == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if ext == "webp":
        return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def check_image(
    name: str, data: bytes, report: Report, clear_border: bool = True
) -> tuple[int, int] | None:
    """Checks one mood image and returns its size, or None when unusable.
    `clear_border` is off for a 3D card, whose feet stand on its bottom edge."""
    from PIL import Image  # only the checks need Pillow; `index` runs without it

    if len(data) > MAX_FILE_BYTES:
        report.error(f"`{name}` is larger than 8MB")
        return None
    if not has_signature(name, data):
        report.error(f"`{name}` is not a real {name.rpartition('.')[2]} image")
        return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            if width > MAX_SIDE or height > MAX_SIDE:
                report.error(f"`{name}` is {width}x{height}; at most {MAX_SIDE}px per side")
                return None
            rgba = image.convert("RGBA")
    except Exception as e:  # noqa: BLE001 - any decoder failure means a broken file
        report.error(f"`{name}` cannot be read as an image ({e})")
        return None
    if not clear_border:
        return width, height

    alpha = rgba.getchannel("A")
    border = (
        [alpha.getpixel((x, 0)) for x in range(width)]
        + [alpha.getpixel((x, height - 1)) for x in range(width)]
        + [alpha.getpixel((0, y)) for y in range(height)]
        + [alpha.getpixel((width - 1, y)) for y in range(height)]
    )
    clear = sum(1 for a in border if a < 16) / len(border)
    if clear < MIN_TRANSPARENT_BORDER:
        report.error(f"`{name}` has no transparent background")
        return None
    return width, height


def read_manifest(path: Path, report: Report) -> dict | None:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        report.error(f"`{MANIFEST}` cannot be read ({e})")
        return None
    if not isinstance(manifest, dict):
        report.error(f"`{MANIFEST}` must be an object")
        return None
    check_manifest(manifest, report)
    return manifest


def check_manifest(manifest: dict, report: Report) -> None:
    name = manifest.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 40:
        report.error("name must be 1 to 40 characters")
    author = manifest.get("author")
    if not isinstance(author, str) or not author.strip() or len(author) > 40:
        report.error("author must be 1 to 40 characters")
    description = manifest.get("description", "")
    if not isinstance(description, str) or len(description) > 200:
        report.error("description must be at most 200 characters")
    if manifest.get("license") not in LICENSES:
        report.error(f"license must be one of {', '.join(LICENSES)}")
    if manifest.get("kind", KIND_SPRITE) not in (KIND_SPRITE, KIND_VRM):
        report.error(f"kind must be `{KIND_SPRITE}` or `{KIND_VRM}`")


def vrm_meta(model: bytes) -> dict | None:
    """What a VRM model says about itself: title, authors, licence and whether
    it may be redistributed. None when the bytes are not a VRM model.

    VRM 1.0 (`VRMC_vrm`) has `allowRedistribution`, false unless set. VRM 0.x
    (`VRM`) has a licence name, one of which is `Redistribution_Prohibited`."""
    if len(model) < 20 or model[:4] != b"glTF":
        return None
    length, chunk = struct.unpack_from("<I4s", model, 12)
    if chunk != b"JSON":
        return None
    try:
        extensions = json.loads(model[20 : 20 + length]).get("extensions") or {}
    except ValueError:
        return None
    if isinstance(extensions.get("VRMC_vrm"), dict):
        meta = extensions["VRMC_vrm"].get("meta") or {}
        authors = meta.get("authors") or []
        return {
            "title": str(meta.get("name", "")),
            "authors": [str(a) for a in authors] if isinstance(authors, list) else [str(authors)],
            "license": str(meta.get("licenseUrl", "")),
            "redistribution": meta.get("allowRedistribution") is True,
        }
    if isinstance(extensions.get("VRM"), dict):
        meta = extensions["VRM"].get("meta") or {}
        name = str(meta.get("licenseName", ""))
        other = str(meta.get("otherLicenseUrl", ""))
        return {
            "title": str(meta.get("title", "")),
            "authors": [str(meta["author"])] if meta.get("author") else [],
            "license": f"{name} {other}".strip(),
            "redistribution": name != "Redistribution_Prohibited",
        }
    return None


def check_model(model: bytes, report: Report) -> dict | None:
    """Refuses a model that is not VRM or whose own licence forbids passing it
    on, and keeps what it says about itself for the maintainer."""
    meta = vrm_meta(model)
    if meta is None:
        report.error("the model is not a VRM file")
        return None
    report.model = meta
    if not meta["redistribution"]:
        report.error("the model's own license does not allow redistribution")
    return meta


def author_differs(meta: dict, author: str) -> bool:
    """True when the submitted author is none of the model's own authors.
    Case and spacing are ignored. Licences are not compared: a VRM 1.0 model
    names the VRM licence URL and spells its terms out field by field, which
    maps onto none of the gallery's choices."""
    def key(s: str) -> str:
        return "".join(s.split()).casefold()

    return key(author) not in {key(a) for a in meta["authors"]}


def model_meta_lines(meta: dict) -> list[str]:
    """The model's own meta, folded: a reference, not what the gallery shows."""
    return [
        "<details><summary>모델 파일에 적힌 정보 (참고) / Model meta</summary>",
        "",
        f"- 제목 / Title: {meta['title'] or '-'}",
        f"- 작가 / Authors: {', '.join(meta['authors']) or '-'}",
        f"- 라이선스 / License: {meta['license'] or '-'}",
        "",
        "</details>",
    ]


def validate_character(folder: Path) -> Report:
    report = Report()
    if not folder.name.isdigit():
        report.error(f"folder `{folder.name}` must be the submission issue number")
    manifest = None
    if not (folder / MANIFEST).is_file():
        report.error(f"`{MANIFEST}` is missing")
    else:
        manifest = read_manifest(folder / MANIFEST, report)
    if manifest and manifest.get("kind") == KIND_VRM:
        validate_model_folder(folder, manifest, report)
        return report

    images = []
    for path in sorted(folder.iterdir()):
        if path.name == MANIFEST:
            continue
        if not path.is_file() or not is_mood_file(path.name):
            report.error(f"`{path.name}` is not a mood image ({', '.join(MOODS)})")
            continue
        images.append(path)
    if not any(p.name.startswith("idle.") for p in images):
        report.error("`idle` image is missing")

    sizes = {}
    for path in images:
        size = check_image(path.name, path.read_bytes(), report)
        if size:
            sizes[path.name] = size
    idle = next((sizes[n] for n in sorted(sizes, key=mood_order) if n.startswith("idle.")), None)
    for name, size in sizes.items():
        if idle and size != idle:
            report.warn(f"`{name}` is {size[0]}x{size[1]} but idle is {idle[0]}x{idle[1]}")
    return report


def validate_model_folder(folder: Path, manifest: dict, report: Report) -> None:
    """A 3D character folder: the manifest naming its model, and the card image."""
    for path in sorted(folder.iterdir()):
        if path.name not in (MANIFEST, CARD_FILE) or not path.is_file():
            report.error(f"`{path.name}` does not belong in a 3D character folder")
    card = folder / CARD_FILE
    if not card.is_file():
        report.error(f"`{CARD_FILE}` is missing")
    else:
        check_image(CARD_FILE, card.read_bytes(), report, clear_border=False)
    model = manifest.get("model")
    size = model.get("size") if isinstance(model, dict) else None
    digest = model.get("sha256") if isinstance(model, dict) else None
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_MODEL_BYTES:
        report.error("model.size must be the model's size in bytes")
    if not isinstance(digest, str) or not SHA256.fullmatch(digest):
        report.error("model.sha256 must be the model's lowercase SHA-256")


def character_folders(root: Path) -> list[Path]:
    characters = root / "characters"
    if not characters.is_dir():
        return []
    return sorted((p for p in characters.iterdir() if p.is_dir()), key=lambda p: p.name)


def build_index(root: Path) -> dict:
    entries = []
    for folder in character_folders(root):
        if not folder.name.isdigit():
            continue
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
        entry = {
            "id": folder.name,
            "name": manifest["name"],
            "author": manifest["author"],
            "description": manifest.get("description", ""),
            "license": manifest["license"],
            "kind": manifest.get("kind", KIND_SPRITE),
        }
        if entry["kind"] == KIND_VRM:
            entry["preview"] = CARD_FILE
            entry["model"] = {"size": manifest["model"]["size"], "sha256": manifest["model"]["sha256"]}
        else:
            entry["files"] = sorted(
                (p.name for p in folder.iterdir() if is_mood_file(p.name)), key=mood_order
            )
        entries.append(entry)
    # Newest submission first
    entries.sort(key=lambda e: int(e["id"]), reverse=True)
    return {"characters": entries}


def parse_issue(body: str) -> dict[str, str]:
    """Field heading → value of an issue form body. Empty fields are left out."""
    fields: dict[str, str] = {}
    heading = None
    lines: list[str] = []
    for line in body.replace("\r\n", "\n").split("\n"):
        if line.startswith("### "):
            if heading is not None:
                fields[heading] = "\n".join(lines).strip()
            heading, lines = line[4:].strip(), []
        else:
            lines.append(line)
    if heading is not None:
        fields[heading] = "\n".join(lines).strip()
    return {k: v for k, v in fields.items() if v and v != "_No response_"}


def license_of(value: str) -> str | None:
    token = value.split()[0] if value.split() else ""
    return token if token in LICENSES else None


def extract_images(data: bytes, report: Report) -> dict[str, bytes]:
    """Mood images in a submitted zip, by file name. Only the base name of each
    entry is looked at, so no entry can reach outside the target folder, and
    anything that is not a mood image (OS junk, notes) is skipped."""
    images: dict[str, bytes] = {}
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        report.error("the attachment is not a zip file")
        return images
    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = PurePosixPath(info.filename.replace("\\", "/")).name
            if not is_mood_file(name):
                continue
            if name in images:
                report.error(f"the zip holds `{name}` more than once")
                continue
            if info.file_size > MAX_FILE_BYTES:
                report.error(f"`{name}` is larger than 8MB")
                continue
            with archive.open(info) as entry:
                images[name] = entry.read(MAX_FILE_BYTES + 1)
    if not images:
        report.error("the zip holds no mood images (idle.png, working.png, ...)")
    return images


def _entries(data: bytes) -> list[zipfile.ZipInfo]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return [i for i in archive.infolist() if not i.is_dir()]
    except zipfile.BadZipFile:
        return []


def _base_name(info: zipfile.ZipInfo) -> str:
    return PurePosixPath(info.filename.replace("\\", "/")).name


def has_model(data: bytes) -> bool:
    """Whether a submitted zip is a 3D character: it holds a `.vrm`."""
    return any(_base_name(i).lower().endswith(MODEL_EXT) for i in _entries(data))


def extract_model(data: bytes, report: Report) -> bytes | None:
    """The model of a 3D submission. The first `.vrm` by name wins, as in the
    app's character folder; motion files are not part of a shared character."""
    infos = sorted(
        (i for i in _entries(data) if _base_name(i).lower().endswith(MODEL_EXT)),
        key=_base_name,
    )
    if not infos:
        report.error(f"the zip holds no `{MODEL_EXT}` model")
        return None
    if len(infos) > 1:
        report.warn(f"the zip holds {len(infos)} models; only `{_base_name(infos[0])}` is used")
    if any(_base_name(i).lower().endswith(".vrma") for i in _entries(data)):
        report.warn("motion files (`.vrma`) are not shared with the character and were left out")
    if infos[0].file_size > MAX_MODEL_BYTES:
        report.error(f"`{_base_name(infos[0])}` is larger than {MAX_MODEL_BYTES // 1024 // 1024}MB")
        return None
    with zipfile.ZipFile(io.BytesIO(data)) as archive, archive.open(infos[0]) as entry:
        return entry.read(MAX_MODEL_BYTES + 1)


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "agent-toast-mates"})
    # The workflow token opens the attachments of a public repo. A private
    # repo's attachments open only for a person's token, not this one
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        # Not forwarded on redirect: the file itself is served from signed
        # storage URLs that reject an extra Authorization header
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(MAX_ZIP_BYTES + 1)
    if len(data) > MAX_ZIP_BYTES:
        raise ValueError("the zip is larger than 64MB")
    return data


def fetch_submission(body: str, fetch=download) -> tuple[Report, dict, bytes | None]:
    """Reads the form fields of a submission issue and downloads its zip.
    Returns the report, the manifest to write and the zip (None when missing)."""
    report = Report()
    fields = parse_issue(body)
    manifest = {
        "name": fields.get(FIELD_NAME, "").strip(),
        "author": fields.get(FIELD_AUTHOR, "").strip(),
        "description": fields.get(FIELD_DESCRIPTION, "").strip(),
        "license": license_of(fields.get(FIELD_LICENSE, "")),
    }
    report.submission = manifest
    data = None
    match = ATTACHMENT.search(fields.get(FIELD_ZIP, ""))
    if not match:
        report.error("no zip attachment found in the form")
    else:
        try:
            data = fetch(match.group(0))
        except Exception as e:  # noqa: BLE001 - reported to the submitter
            report.error(f"the zip could not be downloaded ({e})")
    return report, manifest, data


def write_character(target: Path, manifest: dict, images: dict[str, bytes], report: Report) -> bool:
    """Writes a character folder and checks it with the same rules as `validate`.
    The folder is removed again when it fails them."""
    target.mkdir(parents=True)
    for name, data in images.items():
        (target / name).write_bytes(data)
    (target / MANIFEST).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    checked = validate_character(target)
    report.errors += checked.errors
    report.warnings += checked.warnings
    if checked.errors:
        for path in target.iterdir():
            path.unlink()
        target.rmdir()
        return False
    return True


def import_submission(
    root: Path, issue: int, body: str, fetch=download, render=None, model_out: Path | None = None
) -> tuple[Report, dict | None]:
    """Writes submission `issue` to characters/<issue>/. Returns the report and
    the manifest written; nothing is written when the submission has errors.
    A 3D submission's model is written to `model_out`, for the workflow to
    upload as a release asset."""
    report, manifest, data = fetch_submission(body, fetch)
    target = root / "characters" / str(issue)
    if target.exists():
        report.error(f"`characters/{issue}` already exists")
    if data is None or report.errors:
        return report, None
    if not has_model(data):
        images = extract_images(data, report)
        if report.errors or not write_character(target, manifest, images, report):
            return report, None
        return report, manifest

    model = extract_model(data, report)
    if model is None or check_model(model, report) is None or report.errors:
        return report, None
    try:
        card = draw_card((render or render_model)(model, still=True))
    except Exception as e:  # noqa: BLE001 - reported to the submitter
        report.error(f"the model could not be drawn ({e})")
        return report, None
    manifest = {
        **manifest,
        "kind": KIND_VRM,
        "model": {"size": len(model), "sha256": hashlib.sha256(model).hexdigest()},
    }
    if not write_character(target, manifest, {CARD_FILE: card}, report):
        return report, None
    if model_out:
        model_out.write_bytes(model)
    return report, manifest


# Preview posted on a submission issue: one cell per mood on a checkerboard,
# so a background that is not really transparent shows at a glance. Drawn at
# twice the size GitHub shows it, for a sharp image on high-DPI screens.
CELL_W, CELL_H, GAP, LABEL_H, CHECKER = 200, 300, 20, 44, 14
PREVIEW_STEP_MS = 67  # about 15fps
PREVIEW_MAX_MS = 6000
PREVIEW_MARKER = "<!-- agent-toast-preview -->"


def _cell_frames(data: bytes) -> list[tuple[object, int]] | None:
    """Frames of one mood image fitted into a cell, with their durations in ms."""
    from PIL import Image, ImageSequence

    try:
        image = Image.open(io.BytesIO(data))
        frames = []
        for frame in ImageSequence.Iterator(image):
            fitted = frame.convert("RGBA")
            fitted.thumbnail((CELL_W, CELL_H))
            frames.append((fitted, max(20, int(frame.info.get("duration") or 100))))
        return frames or None
    except Exception:  # noqa: BLE001 - an unreadable image is drawn as missing
        return None


def _frame_at(frames: list[tuple[object, int]], t: int):
    t %= sum(d for _, d in frames)
    for image, duration in frames:
        if t < duration:
            return image
        t -= duration
    return frames[-1][0]


def image_cells(images: dict[str, bytes]) -> dict[str, list]:
    """Cell frames of a 2D character: each mood's own image, animated or not."""
    by_mood: dict[str, list] = {}
    for name in sorted(images, key=mood_order):
        mood = name.partition(".")[0]
        if mood not in by_mood:
            frames = _cell_frames(images[name])
            if frames:
                by_mood[mood] = frames
    return by_mood


def model_cells(strips: list) -> dict[str, list]:
    """Cell frames of a 3D character from the renderer's strips: one strip per
    frame, holding one cell per mood in MOODS order."""
    by_mood: dict[str, list] = {mood: [] for mood in MOODS}
    for strip in strips:
        width = strip.width // len(MOODS)
        for k, mood in enumerate(MOODS):
            cell = strip.crop((k * width, 0, (k + 1) * width, strip.height))
            cell.thumbnail((CELL_W, CELL_H))
            by_mood[mood].append((cell, PREVIEW_STEP_MS))
    return {mood: frames for mood, frames in by_mood.items() if frames}


def render_model(model: bytes, still: bool = False) -> list:
    """Draws the model with renderer/ in headless Chrome and returns its frames:
    the mood animation, or with `still` the one idle frame of the card."""
    import subprocess
    import tempfile

    from PIL import Image

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "model.vrm"
        path.write_bytes(model)
        frames = Path(tmp) / "frames"
        done = subprocess.run(
            ["node", str(RENDERER / "render.mjs"), str(path), str(frames)]
            + (["--still"] if still else []),
            capture_output=True, text=True, timeout=600,
        )
        if done.returncode != 0:
            reason = (done.stderr.strip().splitlines() or ["the renderer failed"])[0]
            raise RuntimeError(reason[:300])
        strips = []
        for png in sorted(frames.glob("*.png")):
            with Image.open(png) as image:
                strips.append(image.convert("RGBA"))
        if not strips:
            raise RuntimeError("the renderer drew nothing")
        return strips


def draw_card(frames: list) -> bytes:
    """The gallery card of a 3D character: the still idle frame, transparent."""
    out = io.BytesIO()
    frames[0].save(out, "WEBP", quality=90)
    return out.getvalue()


def draw_sheet(by_mood: dict[str, list]) -> bytes:
    """The preview as WebP: animated when any cell is, a single frame otherwise."""
    from PIL import Image, ImageDraw, ImageFont

    checker = Image.new("RGB", (CELL_W, CELL_H), "#ffffff")
    draw = ImageDraw.Draw(checker)
    for y in range(0, CELL_H, CHECKER):
        for x in range(0, CELL_W, CHECKER):
            if (x // CHECKER + y // CHECKER) % 2:
                draw.rectangle([x, y, x + CHECKER - 1, y + CHECKER - 1], fill="#e6e8eb")
    empty = Image.new("RGB", (CELL_W, CELL_H), "#f6f8fa")
    font = ImageFont.load_default(size=18)
    small = ImageFont.load_default(size=15)
    ImageDraw.Draw(empty).text((CELL_W / 2, CELL_H / 2), "uses idle", fill="#8c959f", font=small, anchor="mm")
    corners = Image.new("L", (CELL_W, CELL_H), 0)
    ImageDraw.Draw(corners).rounded_rectangle([0, 0, CELL_W - 1, CELL_H - 1], 12, fill=255)

    def sheet(t: int):
        out = Image.new("RGB", (GAP + len(MOODS) * (CELL_W + GAP), GAP + CELL_H + LABEL_H), "white")
        text = ImageDraw.Draw(out)
        for i, mood in enumerate(MOODS):
            x = GAP + i * (CELL_W + GAP)
            frames = by_mood.get(mood)
            if frames:
                cell = checker.copy()
                image = _frame_at(frames, t)
                # Feet on the floor, like the mate window draws a smaller mood image
                cell.paste(image, ((CELL_W - image.width) // 2, CELL_H - image.height), image)
            else:
                cell = empty
            out.paste(cell, (x, GAP), corners)
            color = "#57606a" if frames else "#afb8c1"
            text.text((x + CELL_W / 2, GAP + CELL_H + LABEL_H / 2), mood, fill=color, font=font, anchor="mm")
        return out

    animated = [f for f in by_mood.values() if len(f) > 1]
    length = min(PREVIEW_MAX_MS, max((sum(d for _, d in f) for f in animated), default=0))
    out = io.BytesIO()
    if not animated:
        sheet(0).save(out, "WEBP", quality=85)
    else:
        frames = [sheet(t) for t in range(0, length, PREVIEW_STEP_MS)]
        frames[0].save(
            out, "WEBP", save_all=True, append_images=frames[1:],
            duration=PREVIEW_STEP_MS, loop=0, quality=80,
        )
    return out.getvalue()


def render_preview(images: dict[str, bytes]) -> bytes | None:
    """The preview of a 2D character, or None when no image could be read."""
    by_mood = image_cells(images)
    return draw_sheet(by_mood) if by_mood else None


def preview_submission(
    issue: int, body: str, fetch=download, render=render_model
) -> tuple[Report, bytes | None]:
    """Checks submission `issue` the way the import will and draws its preview.
    Nothing is written to the repo."""
    import tempfile

    report, manifest, data = fetch_submission(body, fetch)
    if data is None:
        return report, None

    if has_model(data):
        check_manifest(manifest, report)
        model = extract_model(data, report)
        if model is None or check_model(model, report) is None:
            return report, None
        try:
            image = draw_sheet(model_cells(render(model)))
        except Exception as e:  # noqa: BLE001 - reported to the submitter
            report.error(f"the model could not be drawn ({e})")
            return report, None
        return report, image

    images = extract_images(data, report)
    if images:
        with tempfile.TemporaryDirectory() as tmp:
            write_character(Path(tmp) / str(issue), manifest, images, report)
    return report, render_preview(images) if images else None


def render_preview_report(report: Report, image_url: str | None) -> str:
    lines = [PREVIEW_MARKER, "### 미리보기 / Preview", ""]
    if image_url:
        lines += [f"![preview]({image_url})", ""]
    sub = report.submission
    if sub:
        # What the gallery card will show, ahead of anything the model says
        lines += [f"**{sub['name'] or '-'}** · 작가 {sub['author'] or '-'} · {sub['license'] or '-'}", ""]
    if report.errors:
        lines.append("**고쳐야 할 문제 / Problems to fix**")
        lines += [f"- {e}" for e in report.errors]
        lines.append("")
        lines.append("이슈를 수정해 zip을 다시 올리면 다시 확인합니다. / Edit the issue with a new zip to check again.")
    else:
        lines.append("자동 검사를 통과했습니다. 메인테이너의 확인을 기다려 주세요. / Passed the automatic checks; a maintainer will review it.")
    if report.model and sub and author_differs(report.model, sub["author"]):
        lines.append("")
        lines.append("> ⚠ 모델 파일에 적힌 작가가 제출한 작가와 다릅니다. 승인 전에 모델의 출처를 확인해 주세요.")
        lines.append("> The model's own author differs from the submitted one.")
    if report.warnings:
        lines.append("")
        lines.append("**참고 / Warnings**")
        lines += [f"- {w}" for w in report.warnings]
    if report.model:
        lines.append("")
        lines += model_meta_lines(report.model)
    return "\n".join(lines) + "\n"


def render_report(report: Report, issue: int, manifest: dict | None, root: Path) -> str:
    """The comment the import leaves on the submission issue."""
    lines = []
    if report.errors:
        lines.append(f"Could not import #{issue}:")
        lines += [f"- {e}" for e in report.errors]
    else:
        lines.append("갤러리에 등록했습니다. / Added to the gallery.")
        lines.append("")
        lines.append(f"Character **{manifest['name']}** by {manifest['author']} ({manifest['license']})")
        lines.append("")
        if manifest.get("kind") == KIND_VRM:
            size = manifest["model"]["size"] / 1024 / 1024
            lines.append(f"3D model, {size:.1f}MB, uploaded as the `{issue}.vrm` asset of the `models` release")
        else:
            folder = root / "characters" / str(issue)
            files = sorted((p.name for p in folder.iterdir() if is_mood_file(p.name)), key=mood_order)
            lines.append("Files: " + ", ".join(f"`{f}`" for f in files))
    if report.warnings:
        lines.append("")
        lines.append("Warnings:")
        lines += [f"- {w}" for w in report.warnings]
    if report.model:
        lines.append("")
        lines += model_meta_lines(report.model)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate")
    sub.add_parser("index")
    imp = sub.add_parser("import")
    imp.add_argument("--issue", type=int, required=True)
    imp.add_argument("--report", type=Path, help="write a Markdown report here")
    imp.add_argument("--model-out", type=Path, help="write a 3D submission's model here")
    pre = sub.add_parser("preview")
    pre.add_argument("--issue", type=int, required=True)
    pre.add_argument("--out", type=Path, required=True, help="write the WebP preview here")
    pre.add_argument("--report", type=Path, required=True, help="write the issue comment here")
    pre.add_argument("--image-url", required=True, help="where the preview will be served from")
    args = parser.parse_args(argv)

    if args.command == "preview":
        # Problems in the submission go to the comment; the exit code stays 0
        report, image = preview_submission(args.issue, os.environ.get("ISSUE_BODY", ""))
        if image:
            args.out.write_bytes(image)
        text = render_preview_report(report, args.image_url if image else None)
        args.report.write_text(text, encoding="utf-8")
        print(text)
        return 0

    if args.command == "validate":
        failed = False
        for folder in character_folders(ROOT):
            report = validate_character(folder)
            for w in report.warnings:
                print(f"warning: characters/{folder.name}: {w}")
            for e in report.errors:
                print(f"error: characters/{folder.name}: {e}")
            failed |= bool(report.errors)
        return 1 if failed else 0

    if args.command == "index":
        text = json.dumps(build_index(ROOT), ensure_ascii=False, indent=2) + "\n"
        (ROOT / "index.json").write_text(text, encoding="utf-8")
        return 0

    report, manifest = import_submission(
        ROOT, args.issue, os.environ.get("ISSUE_BODY", ""), model_out=args.model_out
    )
    text = render_report(report, args.issue, manifest, ROOT)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    print(text)
    if manifest and os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"name={manifest['name'].replace(chr(10), ' ')}\n")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
