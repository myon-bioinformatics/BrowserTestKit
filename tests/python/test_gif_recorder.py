"""Unit tests for btklib.gif_recorder (transferred from PySaiyanWeBoo under RFP)."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import io
import subprocess
import time
from unittest.mock import MagicMock, patch

import pytest

from btklib import gif_recorder as gr

JST_RUN = datetime(2026, 11, 8, 20, 34, 12, tzinfo=timezone(timedelta(hours=9)))


def _fixture_png(width: int, height: int, color: tuple[int, int, int], *, rectangles=(), alpha: int = 255) -> bytes:
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (width, height), (*color, alpha))
    draw = ImageDraw.Draw(img)
    for box, fill in rectangles:
        draw.rectangle([box[0], box[1], box[2] - 1, box[3] - 1], fill=(*fill, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _gif_png(color, mark=None, size=(64, 48)):
    if isinstance(color, str):
        color = {"black": (0, 0, 0), "white": (255, 255, 255)}[color]
    rectangles = [((8, 8, 24, 24), mark)] if mark else []
    return _fixture_png(*size, color, rectangles=rectangles)


def test_output_names_support_png_stills_and_git_commit(tmp_path):
    assert gr.gif_targets(tmp_path, ["top"], prefix="p-", suffix="-dark", ext=".png") == {"top": tmp_path / "p-top-dark.png"}
    assert gr.gif_targets_from(f"{tmp_path} --suffix=-x --git-commit", ["top"], revision="abc1234", ext=".png") == {
        "top": tmp_path / "top-x-abc1234.png"}
    for bad in ("png", ".PNG", "", ".toolongext"):
        with pytest.raises(ValueError):
            gr.gif_targets(tmp_path, ["top"], ext=bad)
    with pytest.raises(ValueError, match="needs a git checkout"):
        gr.gif_targets(tmp_path, ["top"], run_details=["git-commit"], root=tmp_path, force=True)


def test_recorders_name_files_with_a_prefix_a_suffix_and_run_details_in_order(tmp_path):
    plain = gr.gif_targets(tmp_path / "new", ["school-pick", "school-keys"])
    assert plain == {"school-pick": tmp_path / "new/school-pick.gif", "school-keys": tmp_path / "new/school-keys.gif"} and (tmp_path / "new").is_dir()
    assert gr.gif_targets(tmp_path, ["school-pick"], prefix="ci-", suffix="-chrome") == {"school-pick": tmp_path / "ci-school-pick-chrome.gif"}
    both = gr.gif_targets(tmp_path, ["school-pick", "school-keys"], prefix="ci-", suffix="-chrome", run_details=["timestamp", "git-commit"],
                          now=JST_RUN, revision="288cbed")
    assert both == {"school-pick": tmp_path / "ci-school-pick-chrome-20261108T113412Z-288cbed.gif",
                    "school-keys": tmp_path / "ci-school-keys-chrome-20261108T113412Z-288cbed.gif"}
    swapped = gr.gif_targets(tmp_path, ["school-pick"], suffix="-chrome", run_details=["git-commit", "timestamp"], now=JST_RUN, revision="288cbed")
    assert swapped["school-pick"].name == "school-pick-chrome-288cbed-20261108T113412Z.gif"
    assert gr.run_timestamp(JST_RUN) == "20261108T113412Z"
    assert gr.run_timestamp(JST_RUN) < gr.run_timestamp(JST_RUN + timedelta(seconds=1))
    with pytest.raises(ValueError, match="time zone"):
        gr.run_timestamp(datetime(2026, 11, 8, 20, 34, 12))
    (tmp_path / "school-pick-20261108T113412Z.gif").write_bytes(b"GIF89a")
    with pytest.raises(FileExistsError, match="--timestamp"):
        gr.gif_targets(tmp_path, ["school-pick"], run_details=["timestamp"], now=JST_RUN)
    assert gr.gif_targets(tmp_path, ["school-pick"], run_details=["timestamp"], now=JST_RUN, force=True)["school-pick"].name == "school-pick-20261108T113412Z.gif"
    for bad in ({"prefix": "a/b"}, {"suffix": "a b"}):
        with pytest.raises(argparse.ArgumentTypeError):
            gr.gif_targets(tmp_path, ["x"], **bad)
    with pytest.raises(ValueError, match="distinct"):
        gr.gif_targets(tmp_path, ["x", "x"])
    for bad in (["timestamp", "timestamp"], ["commit"]):
        with pytest.raises(ValueError, match="run_details"):
            gr.gif_targets(tmp_path, ["x"], run_details=bad)


def test_recorders_read_the_commit_from_git(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    git("init", "-q")
    (tmp_path / "page.txt").write_text("one\n", encoding="utf-8")
    git("add", "page.txt")
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "one")
    head = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "--short=7", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert gr.checkout_commit(tmp_path) == head and len(head) == 7
    (tmp_path / "untracked.txt").write_text("x", encoding="utf-8")
    assert gr.checkout_commit(tmp_path) == head
    (tmp_path / "page.txt").write_text("two\n", encoding="utf-8")
    assert gr.checkout_commit(tmp_path) == head + "-dirty"
    with pytest.raises(ValueError, match="--git-commit needs a git checkout"):
        gr.checkout_commit(tmp_path / "missing")


def test_recorder_setting_string_is_parsed_by_the_same_argparse_rules(tmp_path):
    target = gr.gif_targets_from(f"{tmp_path} --prefix ci- --suffix=-chromium --timestamp --git-commit", ["component-table"],
                                 now=JST_RUN, revision="288cbed")["component-table"]
    assert target == tmp_path / "ci-component-table-chromium-20261108T113412Z-288cbed.gif"
    swapped = gr.gif_targets_from(f"{tmp_path} --git-commit --suffix=-chromium --timestamp --git-commit --prefix ci-", ["component-table"],
                                  now=JST_RUN, revision="288cbed")["component-table"]
    assert swapped.name == "ci-component-table-chromium-288cbed-20261108T113412Z.gif"
    assert gr.gif_targets_from(f"'{tmp_path / 'a dir'}'", ["component-table"])["component-table"] == tmp_path / "a dir/component-table.gif"
    for spec, message in ((f"{tmp_path} --time", "unrecognized"), (f"{tmp_path} --timestamp=yes", "ignored explicit argument"),
                          (f"{tmp_path} --prefix a/b", "letters"), (f"{tmp_path} --suffix -chrome", "expected one argument"),
                          ("", "required: out"), (f"{tmp_path} --number", "unrecognized"), (f"{tmp_path} --commit", "unrecognized"),
                          (f"{tmp_path} --git", "unrecognized")):
        with pytest.raises(argparse.ArgumentError, match=message):
            gr.gif_targets_from(spec, ["x"])


def test_launch_chromium_respects_chrome_env_and_extra(monkeypatch):
    pw = MagicMock()
    monkeypatch.delenv("PSWB_CHROME", raising=False)
    gr.launch_chromium(pw, extra=("--disable-gpu",))
    pw.chromium.launch.assert_called_with(args=["--disable-gpu"])

    pw.chromium.launch.reset_mock()
    monkeypatch.setenv("PSWB_CHROME", "/opt/chrome")
    gr.launch_chromium(pw, extra=("--disable-gpu",))
    pw.chromium.launch.assert_called_with(executable_path="/opt/chrome", args=["--no-sandbox", "--disable-gpu"])

    pw.chromium.launch.reset_mock()
    gr.launch_chromium(pw, chrome="/custom/chrome")
    pw.chromium.launch.assert_called_with(executable_path="/custom/chrome", args=["--no-sandbox"])


def test_frame_order_validation():
    assert gr._frame_order(4) == [0, 1, 2, 3]
    assert gr._frame_order(4, "reverse") == [3, 2, 1, 0]
    assert gr._frame_order(4, "pingpong") == [0, 1, 2, 3, 2, 1]
    assert [gr._frame_order(n, "pingpong") for n in (0, 1, 2, 3)] == [[], [0], [0, 1], [0, 1, 2, 1]]
    for bad in ((-1, "forward"), (True, "forward"), (3, "sideways")):
        with pytest.raises(ValueError):
            gr._frame_order(*bad)


def test_gif_keeps_real_timing_and_decodes_to_the_same_pictures():
    pytest.importorskip("PIL")
    from PIL import Image, ImageChops
    shots = [(10.0, _gif_png((13, 17, 23))), (10.003, _gif_png((13, 17, 23), (255, 0, 0))), (10.5, _gif_png((13, 17, 23), (0, 255, 0))), (11.0, _gif_png((0, 0, 255)))]
    gif = gr.encode_gif(shots, tail_ms=700)
    image = Image.open(io.BytesIO(gif))
    assert gif[:6] == b"GIF89a" and image.n_frames == 4 and image.info["loop"] == 0
    delays = []
    for index in range(image.n_frames):
        image.seek(index)
        delays.append(image.info["duration"])
    assert delays == [20, 500, 500, 700]
    for index, (_, png) in enumerate(shots):
        image.seek(index)
        assert ImageChops.difference(image.convert("RGB"), Image.open(io.BytesIO(png)).convert("RGB")).getbbox() is None


def test_gif_plays_the_shots_backwards_or_there_and_back_with_their_own_gaps():
    pytest.importorskip("PIL")
    from PIL import Image
    colours = [(200, 0, 0), (0, 200, 0), (0, 0, 200), (200, 200, 0)]
    shots = [(t, _gif_png(c)) for t, c in zip((0.0, 0.1, 0.4, 1.0), colours)]

    def played(order):
        image = Image.open(io.BytesIO(gr.encode_gif(shots, tail_ms=900, order=order)))
        seen = []
        for index in range(image.n_frames):
            image.seek(index)
            seen.append((colours.index(image.convert("RGB").getpixel((1, 1))), image.info["duration"]))
        return seen
    assert played("forward") == [(0, 100), (1, 300), (2, 600), (3, 900)]
    assert played("reverse") == [(3, 600), (2, 300), (1, 100), (0, 900)]
    assert played("pingpong") == [(0, 100), (1, 300), (2, 600), (3, 900), (2, 300), (1, 100)]
    one = Image.open(io.BytesIO(gr.encode_gif(shots[:1], tail_ms=900, order="pingpong")))
    assert one.n_frames == 1 and one.info["duration"] == 900
    with pytest.raises(ValueError):
        gr.encode_gif(shots, order="sideways")


def test_gif_merges_still_frames_and_can_shrink():
    pytest.importorskip("PIL")
    from PIL import Image
    shots = [(0.0, _gif_png("black")), (0.1, _gif_png("black")), (0.2, _gif_png("black")), (0.3, _gif_png("white"))]
    image = Image.open(io.BytesIO(gr.encode_gif(shots, width=32)))
    assert image.size == (32, 24) and image.n_frames == 2


@pytest.mark.parametrize("order", ["forward", "reverse", "pingpong"])
def test_gif_reuses_identical_png_preparation_without_changing_the_timeline(order):
    pytest.importorskip("PIL")
    from PIL import Image
    a, b, c = (_gif_png(color) for color in ((200, 0, 0), (0, 200, 0), (0, 0, 200)))
    shots = [(0.0, a), (0.1, a), (0.2, b), (0.4, c), (0.7, a)]
    expected = gr.encode_gif([(t, bytearray(png)) for t, png in shots], width=32, order=order)
    with patch.object(Image, "open", wraps=Image.open) as opened:
        actual = gr.encode_gif(shots, width=32, order=order)
    assert opened.call_count == 3
    assert actual == expected


def test_a_still_picture_zooms_in_and_back_out_for_each_anchor():
    pytest.importorskip("PIL")
    from PIL import Image
    png = _fixture_png(40, 40, (0, 0, 255), rectangles=[((0, 20, 20, 40), (255, 0, 0)), ((20, 0, 40, 20), (0, 255, 0))])
    shots = gr.zoom_shots(png, anchors=["↙️", (1, 0)], factor=2, steps=4)
    assert len(shots) == 1 + 2 * 4 * 2
    frames = [Image.open(io.BytesIO(shot)).convert("RGB") for _, shot in shots]
    assert frames[0].tobytes() == frames[8].tobytes() == frames[16].tobytes() == Image.open(io.BytesIO(png)).convert("RGB").tobytes()
    assert frames[4].getpixel((20, 20)) == (255, 0, 0) and frames[12].getpixel((20, 20)) == (0, 255, 0)
    assert [frames[i].tobytes() for i in (1, 2, 3)] == [frames[i].tobytes() for i in (7, 6, 5)]
    gaps = [round((b - a) * 1000) for (a, _), (b, _) in zip(shots, shots[1:])]
    assert gaps == [460, 60, 60, 60, 460, 60, 60, 60] * 2
    image = Image.open(io.BytesIO(gr.encode_gif(shots, tail_ms=460)))
    assert image.n_frames == 17 and image.size == (40, 40)
    clear = _fixture_png(2, 2, (0, 0, 0), alpha=0)
    assert Image.open(io.BytesIO(gr.zoom_shots(clear, steps=2, background=(1, 2, 3))[0][1])).convert("RGB").getpixel((0, 0)) == (1, 2, 3)
    for bad in ({"factor": 1}, {"factor": True}, {"factor": 65}, {"steps": 1}, {"steps": 2.0}, {"anchors": []}, {"anchors": ["nowhere"]},
                {"anchors": [(0, 2)]}, {"anchors": "center"}, {"background": (0, 0)}, {"frame_ms": 5}, {"hold_ms": -1}):
        with pytest.raises(ValueError):
            gr.zoom_shots(png, **bad)
    with pytest.raises(ValueError, match="32000000"):
        gr.zoom_shots(_fixture_png(800, 800, (0, 0, 0)), steps=120)


def test_gif_zoom_goes_in_toward_the_anchor_and_stays_on_the_real_clock():
    pytest.importorskip("PIL")
    from PIL import Image

    class Page:
        def screenshot(self, type):
            return _fixture_png(40, 40, (0, 0, 255), rectangles=[((0, 20, 20, 40), (255, 0, 0))])

    camera = gr.GifCamera(Page())
    camera.zoom(anchor=(0, 1), factor=2, steps=4, hold_ms=300)
    assert len(camera.shots) == 4
    times = [t for t, _ in camera.shots]
    assert times == sorted(times) and round((times[-1] - times[-2]) * 1000) == 60 and round((times[1] - times[0]) * 1000) == 60
    frames = [Image.open(io.BytesIO(png)).convert("RGB") for _, png in camera.shots]
    assert frames[3].getpixel((20, 20)) == (255, 0, 0)
    assert time.monotonic() >= times[-1] + 0.3
    for anchor in ("↙️", "↙", "bottom-left", (0, 1)):
        camera = gr.GifCamera(Page())
        camera.zoom(anchor=anchor, factor=2, steps=2, hold_ms=20)
        assert Image.open(io.BytesIO(camera.shots[-1][1])).convert("RGB").getpixel((20, 20)) == (255, 0, 0), anchor
    with pytest.raises(ValueError):
        gr.GifCamera(Page()).zoom(anchor="x")
