import hashlib
import io
import json
import struct
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import gallery  # noqa: E402


def sprite(fmt: str = "PNG", opaque: bool = False, size=(48, 72)) -> bytes:
    """A character-like image: a filled body in the middle of a clear canvas."""
    image = Image.new("RGBA", size, (255, 255, 255, 255 if opaque else 0))
    for x in range(size[0] // 4, size[0] * 3 // 4):
        for y in range(size[1] // 4, size[1] - 4):
            image.putpixel((x, y), (200, 120, 40, 255))
    out = io.BytesIO()
    image.save(out, fmt)
    return out.getvalue()


def zip_of(entries: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return out.getvalue()


def issue_body(zip_url="https://github.com/user-attachments/files/123/nyang.zip", **over) -> str:
    fields = {
        gallery.FIELD_NAME: "냥이",
        gallery.FIELD_AUTHOR: "tester",
        gallery.FIELD_DESCRIPTION: "_No response_",
        gallery.FIELD_LICENSE: "CC-BY-4.0 · 출처 표시 / Attribution",
        gallery.FIELD_ZIP: f"[nyang.zip]({zip_url})",
    }
    fields.update(over)
    return "\n\n".join(f"### {k}\n\n{v}" for k, v in fields.items())


class GalleryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def submit(self, entries: dict[str, bytes], issue=42, **over):
        return gallery.import_submission(
            self.root, issue, issue_body(**over), fetch=lambda url: zip_of(entries)
        )

    def test_a_submission_becomes_a_character_folder(self):
        report, manifest = self.submit(
            {"냥이/idle.png": sprite(), "냥이/done.png": sprite(), "냥이/notes.txt": b"hi"}
        )
        self.assertEqual(report.errors, [])
        folder = self.root / "characters/42"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["done.png", "idle.png", "manifest.json"])
        self.assertEqual(
            manifest,
            {"name": "냥이", "author": "tester", "description": "", "license": "CC-BY-4.0"},
        )

    def test_zip_entries_cannot_reach_outside_the_folder(self):
        report, _ = self.submit({"../../idle.png": sprite(), "../evil/done.png": sprite()})
        self.assertEqual(report.errors, [])
        self.assertTrue((self.root / "characters/42/idle.png").is_file())
        self.assertFalse((self.root / "evil").exists())

    def test_a_painted_background_is_refused_and_nothing_is_written(self):
        report, manifest = self.submit({"idle.png": sprite(opaque=True)})
        self.assertIsNone(manifest)
        self.assertTrue(any("transparent" in e for e in report.errors))
        self.assertFalse((self.root / "characters/42").exists())

    def test_a_fake_image_is_refused(self):
        report, _ = self.submit({"idle.png": b"<html>not an image</html>"})
        self.assertTrue(any("not a real png" in e for e in report.errors))

    def test_idle_is_required(self):
        report, _ = self.submit({"done.png": sprite()})
        self.assertTrue(any("idle" in e for e in report.errors))

    def test_a_licence_must_be_chosen_from_the_list(self):
        report, _ = self.submit({"idle.png": sprite()}, **{gallery.FIELD_LICENSE: "MIT"})
        self.assertTrue(any("license" in e for e in report.errors))

    def test_the_form_must_carry_a_zip(self):
        report, _ = self.submit({"idle.png": sprite()}, **{gallery.FIELD_ZIP: "forgot"})
        self.assertTrue(any("no zip attachment" in e for e in report.errors))

    def test_an_existing_character_is_never_overwritten(self):
        self.submit({"idle.png": sprite()})
        report, _ = self.submit({"idle.png": sprite()})
        self.assertTrue(any("already exists" in e for e in report.errors))

    def test_webp_and_gif_with_transparency_pass(self):
        report, _ = self.submit({"idle.webp": sprite("WEBP"), "done.gif": sprite("GIF")})
        self.assertEqual(report.errors, [])

    def test_a_canvas_differing_from_idle_is_only_a_warning(self):
        report, manifest = self.submit({"idle.png": sprite(), "done.png": sprite(size=(64, 64))})
        self.assertIsNotNone(manifest)
        self.assertTrue(any("done.png" in w for w in report.warnings))

    def test_the_index_lists_newest_first_with_files_in_mood_order(self):
        self.submit({"idle.png": sprite(), "poke.png": sprite(), "done.png": sprite()}, issue=7)
        self.submit({"idle.webp": sprite("WEBP")}, issue=12)
        index = gallery.build_index(self.root)
        self.assertEqual([c["id"] for c in index["characters"]], ["12", "7"])
        self.assertEqual(index["characters"][1]["files"], ["idle.png", "done.png", "poke.png"])
        self.assertEqual(index["characters"][1]["license"], "CC-BY-4.0")

    def test_validate_flags_stray_files_and_bad_folder_names(self):
        folder = self.root / "characters/nyang"
        folder.mkdir(parents=True)
        (folder / "idle.png").write_bytes(sprite())
        (folder / "readme.txt").write_text("x")
        (folder / "manifest.json").write_text(
            json.dumps({"name": "a", "author": "b", "license": "CC0-1.0"})
        )
        errors = gallery.validate_character(folder).errors
        self.assertTrue(any("issue number" in e for e in errors))
        self.assertTrue(any("readme.txt" in e for e in errors))

    def test_issue_bodies_parse_by_heading(self):
        fields = gallery.parse_issue(issue_body())
        self.assertEqual(fields[gallery.FIELD_NAME], "냥이")
        self.assertNotIn(gallery.FIELD_DESCRIPTION, fields)


def animated_gif(frames=4) -> bytes:
    images = [Image.open(io.BytesIO(sprite())).convert("RGBA") for _ in range(frames)]
    for i, image in enumerate(images):
        image.putpixel((0, i), (255, 0, 0, 255))  # differ, so frames are not merged
    out = io.BytesIO()
    images[0].save(out, "GIF", save_all=True, append_images=images[1:], duration=100, loop=0, disposal=2)
    return out.getvalue()


class PreviewTest(unittest.TestCase):
    def preview(self, entries: dict[str, bytes], **over):
        return gallery.preview_submission(42, issue_body(**over), fetch=lambda url: zip_of(entries))

    def test_still_images_give_a_single_frame_webp(self):
        report, image = self.preview({"idle.png": sprite(), "done.webp": sprite("WEBP")})
        self.assertEqual(report.errors, [])
        with Image.open(io.BytesIO(image)) as webp:
            self.assertEqual(webp.format, "WEBP")
            self.assertEqual(getattr(webp, "n_frames", 1), 1)
            # one cell per mood, whether or not the mood has an image
            self.assertEqual(webp.width, gallery.GAP + len(gallery.MOODS) * (gallery.CELL_W + gallery.GAP))

    def test_an_animated_mood_animates_the_preview(self):
        _, image = self.preview({"idle.png": sprite(), "working.gif": animated_gif()})
        with Image.open(io.BytesIO(image)) as webp:
            self.assertGreater(webp.n_frames, 1)

    def test_problems_are_reported_but_the_preview_is_still_drawn(self):
        report, image = self.preview({"idle.png": sprite(opaque=True)}, **{gallery.FIELD_LICENSE: "MIT"})
        self.assertTrue(any("transparent" in e for e in report.errors))
        self.assertTrue(any("license" in e for e in report.errors))
        self.assertIsNotNone(image)

    def test_no_zip_means_no_preview(self):
        report, image = self.preview({}, **{gallery.FIELD_ZIP: "forgot"})
        self.assertIsNone(image)
        text = gallery.render_preview_report(report, None)
        self.assertIn("no zip attachment", text)
        self.assertNotIn("![preview]", text)

    def test_the_comment_carries_its_marker_and_image(self):
        report, _ = self.preview({"idle.png": sprite()})
        text = gallery.render_preview_report(report, "https://example.com/42.webp")
        self.assertTrue(text.startswith(gallery.PREVIEW_MARKER))
        self.assertIn("![preview](https://example.com/42.webp)", text)
        self.assertIn("Passed", text)


def vrm(version=1, redistribution=True, title="mochi") -> bytes:
    """A GLB holding just the VRM meta the checks read."""
    if version == 1:
        meta = {"name": title, "authors": ["toaster"], "licenseUrl": "https://vrm.dev/licenses/1.0/"}
        if redistribution is not None:
            meta["allowRedistribution"] = redistribution
        doc = {"extensions": {"VRMC_vrm": {"meta": meta}}}
    else:
        name = "CC0" if redistribution else "Redistribution_Prohibited"
        doc = {"extensions": {"VRM": {"meta": {"title": title, "author": "toaster", "licenseName": name}}}}
    chunk = json.dumps(doc).encode()
    chunk += b" " * (-len(chunk) % 4)
    return b"glTF" + struct.pack("<II", 2, 20 + len(chunk)) + struct.pack("<I", len(chunk)) + b"JSON" + chunk


def fake_strips(frames=3, cells=len(gallery.MOODS), w=gallery.CELL_W, h=gallery.CELL_H):
    """What the renderer hands back: per frame, one transparent cell per mood."""
    strips = []
    for i in range(frames):
        strip = Image.new("RGBA", (w * cells, h), (0, 0, 0, 0))
        for k in range(cells):
            for x in range(20):
                strip.putpixel((k * w + w // 2 + x - 10, h // 3 + i), (200, 120, 40, 255))
        strips.append(strip)
    return strips


def fake_render(model, still=False):
    return fake_strips(1, 1, 400, 600) if still else fake_strips()


class ModelPreviewTest(unittest.TestCase):
    def preview(self, entries: dict[str, bytes], render=fake_render, **over):
        return gallery.preview_submission(
            42, issue_body(**over), fetch=lambda url: zip_of(entries), render=render
        )

    def test_a_model_is_drawn_into_an_animated_sheet(self):
        seen = []
        report, image = self.preview(
            {"mochi/mochi.vrm": vrm()}, render=lambda m: seen.append(m) or fake_strips()
        )
        self.assertEqual(seen, [vrm()])
        self.assertEqual(report.errors, [])
        self.assertEqual(report.model["authors"], ["toaster"])
        with Image.open(io.BytesIO(image)) as webp:
            self.assertEqual(webp.n_frames, 3)
            self.assertEqual(webp.width, gallery.GAP + len(gallery.MOODS) * (gallery.CELL_W + gallery.GAP))

    def test_the_comment_leads_with_the_submission_and_folds_the_model_meta(self):
        report, _ = self.preview({"x.vrm": vrm()})
        text = gallery.render_preview_report(report, None)
        self.assertIn("**냥이** · 작가 tester · CC-BY-4.0", text)
        self.assertIn("<details><summary>모델 파일에 적힌 정보 (참고)", text)
        self.assertIn("- 작가 / Authors: toaster", text)
        self.assertLess(text.index("작가 tester"), text.index("<details>"))

    def test_an_author_other_than_the_models_own_is_flagged(self):
        report, _ = self.preview({"x.vrm": vrm()})
        self.assertIn("⚠", gallery.render_preview_report(report, None))
        self.assertEqual(report.errors, [])

    def test_the_models_own_author_is_matched_ignoring_case_and_spacing(self):
        for model in (vrm(), vrm(0)):
            report, _ = self.preview({"x.vrm": model}, **{gallery.FIELD_AUTHOR: " Toast er"})
            self.assertNotIn("⚠", gallery.render_preview_report(report, None))

    def test_a_2d_preview_has_no_model_meta(self):
        report, _ = gallery.preview_submission(
            42, issue_body(), fetch=lambda url: zip_of({"idle.png": sprite()})
        )
        text = gallery.render_preview_report(report, None)
        self.assertIn("**냥이** · 작가 tester", text)
        self.assertNotIn("<details>", text)
        self.assertNotIn("⚠", text)

    def test_motion_files_and_extra_models_only_warn(self):
        report, _ = self.preview({"b.vrm": vrm(), "a.vrm": vrm(), "idle.vrma": b"m"})
        self.assertEqual(report.errors, [])
        self.assertTrue(any("only `a.vrm`" in w for w in report.warnings))
        self.assertTrue(any(".vrma" in w for w in report.warnings))

    def test_a_render_failure_is_reported(self):
        def broken(model):
            raise RuntimeError("WebGL is not available")

        report, image = self.preview({"x.vrm": vrm()}, render=broken)
        self.assertIsNone(image)
        self.assertTrue(any("WebGL" in e for e in report.errors))

    def test_something_that_is_not_vrm_is_refused_before_drawing(self):
        report, image = self.preview({"x.vrm": b"junk"}, render=lambda m: self.fail("drawn"))
        self.assertIsNone(image)
        self.assertTrue(any("not a VRM" in e for e in report.errors))

    def test_a_model_that_forbids_redistribution_is_refused(self):
        for model in (vrm(redistribution=False), vrm(redistribution=None), vrm(0, False)):
            report, _ = self.preview({"x.vrm": model})
            self.assertTrue(any("redistribution" in e for e in report.errors), model)
        report, _ = self.preview({"x.vrm": vrm(0, True)})
        self.assertEqual(report.errors, [])

    def test_the_form_fields_are_still_checked(self):
        report, _ = self.preview({"x.vrm": vrm()}, **{gallery.FIELD_LICENSE: "MIT"})
        self.assertTrue(any("license" in e for e in report.errors))


class ModelImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def submit(self, model: bytes, issue=42):
        return gallery.import_submission(
            self.root, issue, issue_body(), fetch=lambda url: zip_of({"mochi/mochi.vrm": model}),
            render=fake_render, model_out=self.root / "model.vrm",
        )

    def test_a_model_becomes_a_manifest_and_a_card_and_the_model_goes_aside(self):
        model = vrm()
        report, manifest = self.submit(model)
        self.assertEqual(report.errors, [])
        folder = self.root / "characters/42"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["manifest.json", "preview.webp"])
        self.assertEqual(manifest["kind"], "vrm")
        self.assertEqual(manifest["model"]["size"], len(model))
        self.assertEqual(manifest["model"]["sha256"], hashlib.sha256(model).hexdigest())
        self.assertEqual((self.root / "model.vrm").read_bytes(), model)
        self.assertEqual(gallery.validate_character(folder).errors, [])

    def test_the_index_lists_both_kinds(self):
        self.submit(vrm(), issue=8)
        folder = self.root / "characters/7"
        folder.mkdir(parents=True)
        (folder / "idle.png").write_bytes(sprite())
        (folder / "manifest.json").write_text(
            json.dumps({"name": "a", "author": "b", "license": "CC0-1.0"})
        )
        model, sprite_entry = gallery.build_index(self.root)["characters"]
        self.assertEqual(model["kind"], "vrm")
        self.assertEqual(model["preview"], "preview.webp")
        self.assertEqual(set(model["model"]), {"size", "sha256"})
        self.assertNotIn("files", model)
        self.assertEqual(sprite_entry["kind"], "sprite")
        self.assertEqual(sprite_entry["files"], ["idle.png"])

    def test_a_model_that_forbids_redistribution_writes_nothing(self):
        report, manifest = self.submit(vrm(redistribution=False))
        self.assertIsNone(manifest)
        self.assertFalse((self.root / "characters/42").exists())
        self.assertFalse((self.root / "model.vrm").exists())

    def test_a_model_folder_holds_nothing_else(self):
        self.submit(vrm())
        folder = self.root / "characters/42"
        (folder / "mochi.vrm").write_bytes(vrm())
        errors = gallery.validate_character(folder).errors
        self.assertTrue(any("mochi.vrm" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
